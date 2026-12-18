"""Prepare one experimental session, without a screen or a running task.

The named procedure is phase3.json (optionally with a named preset) or the
explicitly selected rules.json profile. Re-read inputs on every preparation.
Only differences belong to a session; never use the last screen as input.
The same plan supplies both controllers and the recording (ADR-0293/0294).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import cache, partial
from hashlib import sha256
from pathlib import Path

from tmaze.core import cue_calibration, rules_defaults, rules_engine, rules_settings, rules_tab
from tmaze.core.phase3 import cued_presets, phase3_config as p3, settings_source
from tmaze.core.records import animals
from tmaze.core.reward import reward_calibration, reward_volume, shaping_limit
from tmaze.core.rig_config import SOLENOID_PORTS
from tmaze.core.session import settings_evidence, settings_used
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES


@dataclass(frozen=True)
class Selection:
    """Phase is a stable profile or preset key. Blank cued uses the roster."""
    animal: str
    task: str
    phase: str = ""
    dry_run_side: bool | None = None


@dataclass(frozen=True)
class SessionEdits:
    """Key edits to SessionPlan.selection, never to text typed in the ID box."""
    selection: Selection
    changes: dict  # setting path -> proposed value


@dataclass(frozen=True)
class SessionPlan:
    """Comparing plans also compares exact inputs, even if two curves give
    the same rounded width. Bytes prevent a caller mutating a nested value.
    The roster is private preparation input, not a file to publish."""
    selection: Selection
    procedure: str
    daily_water_ml: float | None
    roster_sha256: str
    inputs: tuple[tuple[str, bytes], ...]
    _resolved: bytes

    def values(self) -> dict:
        """A fresh copy for a consumer; never mutate the prepared session."""
        return json.loads(self._resolved)


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot prepare without a fresh {path.name}: {exc}") from exc


def _roster(data: bytes, animal: str, *, dry_run=False):
    raw = json.loads(data)
    records = raw.get("animals") if isinstance(raw, dict) else None
    if not isinstance(records, list):
        raise ValueError("Invalid animals.json")
    records = animals.normalize_records(records)
    problems = animals.validate_records(records)
    if problems:
        raise ValueError(f"animals.json: {problems[0]}")
    registry = animals.AnimalRegistry(records)
    name = registry.normalize(animal)
    if dry_run and animal == "000":
        if name is not None:
            raise ValueError("Dummy ID 000 conflicts with a roster entry")
        return animals.AnimalRegistry([{"id": "000"}]), animal
    if not name or registry.is_retired(name):
        raise ValueError(f"Select an active roster animal, got {animal!r}")
    return registry, name


def _assign(block: dict, key: str, value, path: str, changes: dict) -> None:
    """Validate even apparent no-ops (True compares equal to 1 in Python)."""
    old = block[key]
    if type(old) is float or key in ("reward_ul", "max_minutes", "nonstem_reward_prob",
                                    "min_confidence", "am_fast_hz", "am_slow_hz"):
        valid = type(value) in (int, float) and math.isfinite(value)
    else:
        valid = type(value) is type(old)
    if not valid:
        raise ValueError(f"Invalid type for {path}")
    if value == old:
        del changes[path]
    else:
        block[key] = value


def _size(reward, original_ul, *, legacy_ul, liquid, loaded, curves):
    # Compare against the usual procedure, not an intentional session edit.
    if type(original_ul) not in (int, float) or not math.isfinite(original_ul) or original_ul <= 0:
        raise ValueError("Set a protocol reward_ul explicitly; cannot convert a legacy pulse")
    if legacy_ul is not None and legacy_ul != original_ul:
        raise ValueError("Roster reward differs from protocol; resolve the assignment first")
    port = reward["port"]
    if type(port) is not int or not 0 <= port < len(SOLENOID_PORTS):
        raise ValueError(f"Unsupported reward port {port!r}")
    name = SOLENOID_PORTS[port]
    # ``loaded`` is each port's R2 valve, the one the task fires (ADR-0306).
    if reward_calibration.declared_liquid(loaded.get(port)) != liquid:
        raise ValueError(f"Expected {liquid} in {name} R2 (Task tab, Liquids...)")
    curve = curves.get((name, liquid))
    if not curve:
        raise ValueError(reward_volume.unmeasured_curve_text(port, liquid))
    reward["pulse_ms"] = reward_volume.measured_width(reward["reward_ul"], curve)


def _cued(cfg, preset_name, keys, side, changes, size, cue_data, *, family, dry_run_side):
    if dry_run_side is not None:
        cfg["sequence"]["high_tone_is_left"] = dry_run_side
    elif side is not None:
        cfg["sequence"]["high_tone_is_left"] = side
    elif preset_name:
        raise ValueError(f"Set the animal's cue side for {preset_name}")
    original = cfg["reward"]["reward_ul"]
    allowed = (p3.TAB_KEYS | p3.PRESET_KEYS | {"reward.reward_ul"}) - {"reward.pulse_ms"}
    for path, value in list(changes.items()):
        if path not in allowed:
            raise ValueError(f"Not a cued session setting: {path}")
        *parents, key = path.split(".")
        node = cfg
        for parent in parents:
            node = node[parent]
        _assign(node, key, value, path, changes)
    bad = cued_presets.wrong_types(cfg)
    if bad:
        raise ValueError(bad[0])
    size(cfg["reward"], original)
    p3.validate_phase3_config(cfg, strict_keys=True)
    trials = p3.to_trial_config(cfg)
    cap = p3.to_session_cap_config(cfg)
    if cap.enabled and cap.max_trials > trials.max_trials:
        raise ValueError("Trial limit exceeds schedule length")
    tones = () if p3.to_cue_stimulus(cfg).is_am else (trials.high_tone_hz, trials.low_tone_hz)
    levels = cue_calibration.experimental_levels(cue_data, tones)
    if tones:
        # Reversing the physical pitches would reverse the rewarded mapping
        # even though the trial table still says HIGH and LOW (ADR-0294).
        high, low = tones
        if high <= low or levels[str(high)]["commanded_hz"] <= levels[str(low)]["commanded_hz"]:
            raise ValueError("HIGH must be higher than LOW before and after tone calibration")
    if family:
        cued_presets.check_pilot(family, cfg, trials)

    def source(path):
        if path == settings_source.SIDE_KEY and dry_run_side is not None:
            return "dry_run"
        if path == settings_source.SIDE_KEY and side is not None:
            return p3.SOURCE_ROSTER
        return p3.preset_source(preset_name) if path in keys else p3.SOURCE_FILE

    rows = p3.config_rows(cfg, source)
    # The trial builder casts these counts to int. Never report 9.9 and run 9.
    for row in rows:
        field = row["setting"].split(".")[-1]
        if field in ("window", "min_errors", "min_samples", "exit_consecutive",
                     "exit_repeats_per_side", "max_block_len") and type(row["value"]) is not int:
            raise ValueError(f"{row['setting']} must be a whole number")
    return cfg, settings_used.mark_not_in_effect(rows, settings_source.not_in_effect(cfg)), levels


def _check_debias(rule, prefix, changes):
    block = rule.get("debias")
    if block is None:
        return
    mode = block["mode"]
    if mode == rules_tab.DEBIAS_MODE_NONE and prefix + ".mode" in changes:
        if any(prefix + "." + k in changes for k in rules_tab.DEBIAS_NUMBER_BOXES):
            raise ValueError(f"Cannot set {prefix} counts with the cap off")
        # The editor says "none"; the engine treats any nonempty block as on.
        rules_engine.set_rule_debias(rule, mode)
        return
    if mode not in ("fixed", "uniform"):
        raise ValueError(f"Invalid {prefix} mode {mode!r}; use null for no debias cap")
    for key in rules_tab.DEBIAS_NUMBER_BOXES:
        if type(block[key]) is not int:
            raise ValueError(f"{prefix}.{key} must be a whole number")
    # Zero in an active cap withholds even the first reward (ADR-0291).
    for key in (("n",) if mode == "fixed" else ("min", "max")):
        if block[key] < 1:
            raise ValueError(f"{prefix}.{key} must be at least 1; use no cap to disable it")
    if mode == "uniform" and block["min"] > block["max"]:
        raise ValueError(f"{prefix}.min exceeds max")


def shaping_edits(usual, proposed):
    """Translate the full shaping form to just the editable differences.
    Never copy valve times, inactive cap counts or guidance (ADR-0293)."""
    changes = {}
    for field in shaping_limit.LIMIT_FIELDS:
        value = (proposed.get("session_limit") or {}).get(field)
        if value != (usual.get("session_limit") or {}).get(field):
            changes["session_limit." + field] = value
    for before, after in zip(usual["rules"], proposed["rules"], strict=True):
        if before["id"] != after["id"]:
            raise ValueError("Procedure changed; reload the rules")
        prefix = f"rules.{before['id']}."
        for field, _ in rules_tab.edit_fields(before):
            if field != "pulse_ms" and before.get(field) != after.get(field):
                changes[prefix + field] = after[field]
        if before.get("debias") != after.get("debias"):
            mode = rules_tab.debias_mode(after)
            changes[prefix + "debias.mode"] = mode
            for key in rules_tab.active_counts(mode):
                changes[prefix + "debias." + key] = after["debias"][key]
    return changes


def prepared_rewards(plan: SessionPlan):
    """The widths selected by preparation, in engine order. No re-sizing."""
    values = plan.values()
    profile = values["config"]["profiles"][plan.procedure]
    return tuple(rules_engine.ResolvedReward(
        r["id"], r["port"], r["pulse_ms"], "reward_calibration.csv",
        r["reward_ul"], values["liquid"], plan.selection.animal)
        for r in profile["rules"] if r["enabled"])


def time_limit_minutes(plan: SessionPlan) -> float | None:
    """The frozen plan's training-time limit in minutes, read the way each
    task reads it; None when the plan has no time limit (ADR-0317)."""
    config = plan.values()["config"]
    if plan.selection.task == MODE_RULES:
        limit = shaping_limit.parse_session_limit(
            config["profiles"][plan.procedure], plan.procedure)
        return None if limit is None else limit.max_minutes
    cap = p3.to_session_cap_config(config)
    return cap.max_minutes if cap.enabled else None


def reward_ports(plan: SessionPlan) -> tuple[str, ...]:
    """The ports whose R2 valve the prepared task rewards from (ADR-0306)."""
    values = plan.values()
    if plan.selection.task == MODE_RULES:
        ports = {r.port for r in prepared_rewards(plan)}
    else:
        ports = {values["config"]["reward"]["port"]}
    return tuple(SOLENOID_PORTS[p] for p in sorted(ports))


def check_shared_shaping(raw, phase, calibration):
    """Validate the candidate procedure, independent of any session draft,
    roster assignment or physical setup. Use the same strict preparation."""
    profile = raw["profiles"][phase]
    if phase in rules_defaults.PILOT_PROFILES:
        rules_defaults.pilot_guidance(phase, profile)
    liquid = reward_calibration.declared_liquid(profile.get("reward_liquid"))
    declared = {p: liquid for p in range(len(SOLENOID_PORTS))}
    size = partial(_size, liquid=liquid, legacy_ul=None, loaded=declared,
                   curves=reward_calibration.measured_curves(calibration))
    _, rows, _ = _shaping(raw, phase, {}, size)
    for row in rows:
        settings_evidence.check_value(row["setting"], row["value"])


def _shaping(raw, phase, changes, size):
    rules_defaults.check_unknown_keys(raw)
    config = rules_defaults.complete_rules_config(raw)
    config["active_profile"] = phase
    profile = config["profiles"][phase]
    rules = profile["rules"]
    by_id = {rule.get("id"): rule for rule in rules}
    if not rules or len(by_id) != len(rules) or any(
            not isinstance(k, str) or not k or "." in k or k == "active_profile" for k in by_id):
        raise ValueError("Shaping rules need unique names without dots")
    originals = {k: rule.get("reward_ul") for k, rule in by_id.items()}
    for path, value in list(changes.items()):
        if path in ("session_limit.max_minutes", "session_limit.max_rewards"):
            if profile.get("session_limit") is None:
                profile["session_limit"] = {}
            key = path.split(".")[1]
            if isinstance(value, bool):
                raise ValueError(f"Invalid type for {path}")
            if profile["session_limit"].get(key) == value:
                del changes[path]
            else:
                profile["session_limit"][key] = value
            continue
        parts = path.split(".", 2)
        if len(parts) != 3 or parts[0] != "rules" or parts[1] not in by_id:
            raise ValueError(f"Unknown shaping setting: {path}")
        rule, field = by_id[parts[1]], parts[2]
        if field in ("pulse_ms", "debias") or not rules_tab.has_box(rule, field):
            raise ValueError(f"Not a shaping session setting: {path}")
        if field.startswith("debias."):
            if not rule.get("debias"):
                mode = changes.get(f"rules.{parts[1]}.debias.mode")
                if mode not in ("fixed", "uniform"):
                    raise ValueError("Select a debias procedure before changing its parameters")
                rule["debias"] = dict(rules_defaults.DEBIAS_TABLE, mode="none")
            _assign(rule["debias"], field.split(".")[1], value, path, changes)
        else:
            _assign(rule, field, value, path, changes)
    limit = shaping_limit.parse_session_limit(profile, phase)
    if phase in rules_defaults.PILOT_PROFILES:
        rule = rules[0]
        if (rule["enabled"] is not True or rule["credential"] != "choice_via_stem"
                or rule["prime_on"] != "credential" or rule["debias"] is not None
                or rule["first_reward_on"] != "well_arrival"):
            raise ValueError(f"{phase} requires a stem trip, reward at choice without "
                             "withholding and any first reward on well arrival")
    for key, rule in by_id.items():
        _check_debias(rule, f"rules.{key}.debias", changes)
        if type(rule["enabled"]) is not bool:
            raise ValueError(f"Invalid enabled flag for {key}")
        if rule["enabled"]:
            size(rule, originals[key])
    rules_engine.validate_profile_rules(rules, rules_defaults.profile_defaults(config, phase))
    rows = rules_settings.prepared_rows(config, limit.as_dict() if limit else None)
    return config, rows, {}


def prepare(selection: Selection, *, host: Path, roster: Path,
            loaded: dict[int, str], edits: SessionEdits | None = None) -> SessionPlan:
    """Resolve from files and raw port declarations. Refuse unusable inputs;
    never take the dispatcher's normalized liquid or a previous roster."""
    return _prepare(resolve_assignment(selection, roster), host, loaded, edits, _read)


def replay(selection: Selection, *, animal: dict, roster_sha256: str, loaded: dict,
           changes: dict, inputs: dict[str, bytes]) -> SessionPlan:
    """Check a v3 record against supplied copies only (ADR-0292). Never
    substitute this calculation for missing evidence in a report."""
    registry = animals.AnimalRegistry([animal])
    if registry.ids() != [selection.animal]:
        raise ValueError("Recorded animal differs from selection")
    if "dry_run_side" in animal:
        selection = Selection(selection.animal, selection.task, selection.phase,
                              animal["dry_run_side"])
    assignment = selection, registry, roster_sha256
    return _prepare(assignment, Path(), loaded, SessionEdits(selection, changes),
                    lambda path: inputs[path.name])


class InvalidAssignment(ValueError):
    """Cannot keep the draft: its animal or procedure is no longer confirmed."""


def resolve_assignment(selection, roster, *, dry_run=False):
    """Resolve the ID and procedure against one validated roster snapshot."""
    try:
        data = _read(roster)
        registry, animal = _roster(data, selection.animal, dry_run=dry_run)
        if selection.dry_run_side is not None and not (dry_run and selection.animal == "000"):
            raise ValueError("A dry-run side is only for dummy 000")
        phase = selection.phase
        if selection.task == MODE_PHASE3:
            # Even a legacy roster reassignment changes the edit key (ADR-0291).
            phase = phase or registry.task_preset(animal) or ""
        return Selection(animal, selection.task, phase, selection.dry_run_side), registry, sha256(data).hexdigest()
    except (ValueError, AttributeError, KeyError, TypeError, OverflowError, IndexError) as exc:
        raise InvalidAssignment(f"Invalid animal assignment: {exc}") from exc


def prepare_pair(assignment, *, host: Path, loaded: dict[int, str],
                 edits: SessionEdits | None) -> tuple[SessionPlan, SessionPlan]:
    """Compare against the same bytes, even if a file changes between the
    two resolutions. Never keep the cache beyond this refresh (ADR-0291)."""
    selected, _, _ = assignment
    read_once = cache(_read)
    ports = dict(loaded)
    try:
        usual = _prepare(assignment, host, ports, None, read_once)
    except ValueError as exc:
        if edits and edits.selection != selected:
            raise InvalidAssignment(str(exc)) from exc
        raise
    if not edits or not edits.changes or edits.selection != selected:
        return usual, usual
    return usual, _prepare(assignment, host, ports, edits, read_once)


def shared_cued_config(inputs, name):
    """Start a shared edit from the procedure, never an animal or draft."""
    base = p3.config_from_bytes(inputs[p3.SOURCE_FILE], prepare=True)
    p3.validate_phase3_config(base, strict_keys=True)
    if not name:
        return base
    presets = cued_presets.presets_from(json.loads(inputs[cued_presets.PRESETS_FILE_NAME]))
    preset, _, _ = cued_presets.prepared_preset(name, presets)
    return cued_presets.apply_preset(base, preset)[0]


def shared_cued_change(inputs, name, changes):
    """Build a candidate and check every affected assignment before Save.

    A shared edit must not copy inherited settings into a preset. Validate
    from the candidate bytes, independent of what is currently in the rig.
    """
    filename = cued_presets.PRESETS_FILE_NAME if name else p3.SOURCE_FILE
    raw = json.loads(inputs[filename])
    target = raw["presets"][name] if name else raw
    for path, value in changes.items():
        *parents, key = path.split(".")
        node = target
        for parent in parents:
            node = node.setdefault(parent, {})
        node[key] = value
    data = (json.dumps(raw, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()
    candidate = {**inputs, filename: data}
    records = animals.normalize_records(json.loads(inputs["animals.json"])["animals"])
    problems = animals.validate_records(records)
    if problems:
        raise ValueError(f"animals.json: {problems[0]}")
    registry = animals.AnimalRegistry(records)
    affected = []

    def check(procedure, animal):
        cfg = shared_cued_config(candidate, procedure)
        replay(Selection(animal["id"], MODE_PHASE3, procedure), animal=animal,
               roster_sha256="", loaded={cfg["reward"]["port"]: cfg["reward_liquid"]},
               changes={}, inputs=candidate)

    # Validate the procedure itself even if nobody is assigned yet.
    check(name, {"id": "000", "high_tone_is_left": True})
    for animal in registry.ids():
        assigned = registry.task_preset(animal)
        if registry.is_retired(animal) or (name and assigned != name):
            continue
        # A preset can mask every changed field of the base procedure.
        if not name and assigned and (
                shared_cued_config(inputs, assigned) == shared_cued_config(candidate, assigned)):
            continue
        affected.append(animal)
        check(assigned, dict(id=animal, high_tone_is_left=registry.high_tone_is_left(animal),
                             reward_ul=registry.reward_ul(animal)))
    return filename, data, affected


def _prepare(assignment, host, loaded, edits, read_file):
    if any(type(port) is not int or not 0 <= port < len(SOLENOID_PORTS) for port in loaded):
        raise ValueError("Invalid port declaration")
    try:
        return _resolve(assignment, host, loaded, edits, read_file)
    except (AttributeError, KeyError, TypeError, OverflowError, IndexError) as exc:
        raise ValueError(f"Invalid procedure or calibration: {exc}") from exc


def _resolve(assignment, host, loaded, edits, read_file):
    inputs = {}

    def read(name):
        inputs[name] = read_file(host / name)
        return inputs[name]

    selected, registry, roster_sha256 = assignment
    animal = selected.animal
    if selected.dry_run_side is not None and (
            selected.task != MODE_PHASE3 or animal != "000" or type(selected.dry_run_side) is not bool
            or registry.high_tone_is_left(animal) is not None):
        raise ValueError("Invalid dummy cue mapping")
    # Looking up an old alias again could transfer A's edits to B.
    if edits and edits.selection.animal not in registry.ids():
        raise ValueError("Key session edits to the prepared animal ID, not an alias")
    changes = dict(edits.changes) if edits and edits.selection == selected else {}
    daily, legacy = registry.daily_water_ml(animal), registry.reward_ul(animal)
    curves = reward_calibration.measured_curves(read("reward_calibration.csv"))

    size = partial(_size, legacy_ul=legacy, loaded=loaded, curves=curves)

    # Pilot guidance is part of the prepared plan, not a task command.
    # Keep the original file bytes in inputs (docs/decisions/0290).
    pilot = None
    if selected.task == MODE_PHASE3:
        cfg = p3.config_from_bytes(read(p3.SOURCE_FILE), prepare=True)
        p3.validate_phase3_config(cfg, strict_keys=True)
        name = selected.phase
        procedure = name or p3.SOURCE_FILE
        preset = {}
        family = None
        if name:
            presets = cued_presets.presets_from(json.loads(read(cued_presets.PRESETS_FILE_NAME)))
            preset, family, label = cued_presets.prepared_preset(name, presets)
            if family:
                pilot = {"label": label}
        cfg, keys = cued_presets.apply_preset(cfg, preset)
        liquid = reward_calibration.declared_liquid(cfg.get("reward_liquid"))
        config, rows, levels = _cued(cfg, name, keys, registry.high_tone_is_left(animal),
                                     changes, partial(size, liquid=liquid), read("cue_calibration.json"),
                                     family=family, dry_run_side=selected.dry_run_side)
        origin = p3.preset_source(name) if "reward_liquid" in keys else p3.SOURCE_FILE
    elif selected.task == MODE_RULES and selected.phase:
        procedure = selected.phase
        origin = rules_settings.SOURCE_RULES
        raw = json.loads(read(origin))
        profile = raw.get("profiles", {}).get(procedure)
        if not isinstance(profile, dict):
            raise ValueError(f"Unknown shaping procedure {procedure!r}")
        if procedure in rules_defaults.PILOT_PROFILES:
            pilot = {"label": profile["label"],
                     "guidance": rules_defaults.pilot_guidance(procedure, profile)}
        for name in rules_defaults.PILOT_PROFILES:
            if isinstance(raw["profiles"].get(name), dict):
                raw["profiles"][name].pop("guidance", None)
        liquid = reward_calibration.declared_liquid(profile.get("reward_liquid"))
        config, rows, levels = _shaping(raw, procedure, changes, partial(size, liquid=liquid))
    else:
        raise ValueError("Select the cued task or an explicit shaping phase")

    for row in rows:
        path = row["setting"]
        settings_evidence.check_value(path, row["value"])
        if path in changes or (path.endswith(".debias") and path + ".mode" in changes):
            row["source"] = "session"
        if path.endswith(".pulse_ms") and row.get("in_effect", True):
            row["source"] = "reward_calibration.csv"
    rows.extend([
        dict(setting="protocol.reward_liquid", value=liquid, source=origin),
        dict(setting=p3.ROSTER_DAILY_WATER_ML, value=daily, source=p3.SOURCE_ROSTER),
        dict(setting=p3.ROSTER_REWARD_UL, value=legacy, source=p3.SOURCE_ROSTER, in_effect=False),
    ])
    # Only this animal's inputs belong in a recording, not the full roster.
    animal_inputs = dict(id=animal, daily_water_ml=daily, reward_ul=legacy)
    if selected.task == MODE_PHASE3:
        animal_inputs["high_tone_is_left"] = registry.high_tone_is_left(animal)
        if selected.dry_run_side is not None:
            animal_inputs["dry_run_side"] = selected.dry_run_side
    result = dict(config=config, settings=rows, edits=changes, levels=levels,
                  loaded=loaded, liquid=liquid, animal_inputs=animal_inputs)
    if pilot is not None:
        if not isinstance(pilot["label"], str) or not pilot["label"].strip():
            raise ValueError(f"{procedure} requires a nonempty label")
        result.update(pilot)
    return SessionPlan(selected, procedure, daily, roster_sha256, tuple(inputs.items()),
                       json.dumps(result, allow_nan=False).encode())
