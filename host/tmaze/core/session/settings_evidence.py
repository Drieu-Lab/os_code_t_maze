"""Which settings can a recording actually prove? See docs/decisions/0288.

Only read inside the supplied folder. Never load host settings, complete a
partial record from defaults, or retry a damaged record as an older format.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from tmaze.core import rig_config, rules_defaults
from tmaze.core.phase3 import phase3_config
from tmaze.core.reward import first_reward, reward_dispenser, shaping_limit
from tmaze.core.reward.reward_calibration import declared_liquid
from tmaze.core.session import settings_used
from tmaze.core.session.session_config import sha256_file
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3, MODE_RULES

CONFIG_SUBDIR = "config"
PHASE3_COPY = "phase3.json"

# Recorded paths, not today's defaults. Both row formats included these;
# reward.reward_ul arrived partway through v1 (ADR-0279).
_PHASE3_FIELDS = {
    "reward": "port pulse_ms max_topups reward_incorrect min_interval_ms",
    "cue": "choice_enabled return_enabled require_up_stem min_confidence stimulus am_fast_hz am_slow_hz",
    "sequence": "max_trials block_size max_same_run max_alt_run high_tone_is_left high_tone_hz low_tone_hz generator",
    "sequence.debias_blocks": "enabled window min_errors trigger_bias exit_consecutive max_block_len signal alt_veto_rate",
    "sequence.alternation_blocks": "enabled window min_samples trigger_rate exit_repeats_per_side max_block_len signal",
    "sequence.probe_blocks": "enabled block_len windows",
    "session_cap": "enabled max_trials max_minutes water_at_chance_fraction",
}
_PHASE3_PATHS = {f"{section}.{key}" for section, keys in _PHASE3_FIELDS.items()
                 for key in keys.split()}
_ROSTER = {"animals.reward_ul", "animals.daily_water_ml"}


def _check_phase3(cfg, paths, version):
    required = _PHASE3_PATHS.copy()
    if version == 2:
        required.add("reward.reward_ul")
    if required - paths:
        raise ValueError(f"missing setting {min(required - paths)}")
    extra = paths - required - _ROSTER - {"reward.reward_ul"}
    if extra:
        raise ValueError(f"unexpected setting {min(extra)}")
    # Range checks only. Never use the resolved config as evidence.
    phase3_config.validate_phase3_config(cfg)


def _check_rules(cfg, version):
    rules = {key: rule for key, rule in cfg.get("rules", {}).items()
             if key != "active_profile"}
    if not rules:
        raise ValueError("no shaping rules recorded")
    if "session_limit" in cfg:
        if (shaping_limit.parse_session_limit(cfg) is None
                or set(cfg["session_limit"]) != set(shaping_limit.LIMIT_FIELDS)):
            raise ValueError("incomplete shaping limit")
    # Early v1 listed only fields supplied by the profile and armed rewards.
    # From v2 all template fields, including disabled ones, have rows.
    if version == 2 and not rules_defaults.DEFAULTS_BLOCK.keys() <= cfg.get("defaults", {}).keys():
        raise ValueError("incomplete shaping defaults")
    for key, rule in rules.items():
        if not isinstance(rule, dict):
            raise ValueError(f"invalid rule {key}")
        fields = rules_defaults.RULE_TABLES.get(rule.get("template"))
        if fields is None:
            raise ValueError(f"unknown template for rule {key}")
        if rule["template"] == rules_defaults.WELL_TEMPLATE:
            first_reward.parse_first_reward(rule)
        elif any(k.startswith("first_reward") for k in rule):
            raise ValueError(f"first reward on non-well rule {key}")
        if version == 2:
            if not fields.keys() <= rule.keys():
                raise ValueError(f"incomplete rule {key}")
            debias = rule.get("debias")
            if debias is not None and (not isinstance(debias, dict)
                                       or not rules_defaults.DEBIAS_TABLE.keys() <= debias.keys()):
                raise ValueError(f"incomplete debias settings for rule {key}")
        if rule.get("enabled", True) and not {"reward_ul", "pulse_ms"} <= rule.keys():
            raise ValueError(f"missing armed reward for rule {key}")


def check_value(path, value):
    """Shared by preparation and audit. Never read 'false' as a probe tick."""
    key = path.split(".")[-1]
    if key in ("enabled", "high_tone_is_left", "choice_enabled", "return_enabled",
               "reward_incorrect", "require_up_stem", "rearm_on_exit", "first_reward"):
        valid = isinstance(value, bool)
    elif key in ("pulse_ms", "pulse_ms_field"):
        valid = type(value) is int and value > 0
    elif key == "credential":
        valid = value in reward_dispenser.CREDENTIALS
    elif key == "prime_on":
        valid = value in reward_dispenser.PRIME_MODES
    elif key in ("reward_ul", "daily_water_ml"):
        valid = value is None or (type(value) in (int, float) and math.isfinite(value) and value > 0)
    elif key in ("generator", "signal", "stimulus", "template", "active_profile"):
        valid = isinstance(value, str) and bool(value.strip())
    elif key == "windows":
        valid = isinstance(value, list) and all(
            isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair)
            for pair in value)
    elif key == "port":
        valid = type(value) is int and 0 <= value < len(rig_config.SOLENOID_PORTS)
    elif key in ("max_trials", "max_topups", "first_reward_max_topups",
                 "block_size", "max_same_run", "max_alt_run"):
        valid = type(value) is int and value >= 0
    elif path in _PHASE3_PATHS or path.startswith("defaults."):
        valid = type(value) in (int, float) and math.isfinite(value)
    else:
        valid = not isinstance(value, dict)
    if not valid:
        raise ValueError(f"invalid value for {path}")


def _phase3_source(path, source, origin, version):
    """The first Files writer predated the switch and labelled boxes 'tab'."""
    if path == phase3_config.PROBE_ENABLED_KEY:
        return source == "tab"
    if origin == "tab":
        boxes = phase3_config.TAB_KEYS | phase3_config.PRESET_KEYS | {
            "sequence.high_tone_is_left", "reward.reward_ul"}
        return source == ("tab" if path in boxes else PHASE3_COPY)
    if path in _ROSTER:
        return source == "animals.json"
    if source == "animals.json":
        return path in ("reward.pulse_ms", "sequence.high_tone_is_left")
    if source == "tab":
        return version == 1 and path in phase3_config.TAB_KEYS
    if source.startswith("preset:"):
        return path in phase3_config.PRESET_KEYS and bool(source[7:].strip())
    return source == PHASE3_COPY


def _checked_record(record, sid, mode):
    version = record.get("schema_version")
    origin = record.get("settings_from")
    if type(version) is not int or version not in (1, 2):
        raise ValueError("unsupported settings schema")
    if record.get("session_id") != sid or record.get("session_mode") != mode:
        raise ValueError("settings belong to a different session or task")
    if (record.get("task_label") != settings_used.task_label(mode)
            or not isinstance(record.get("stage"), str) or origin not in ("files", "tab")):
        raise ValueError("invalid settings header")
    rows = record["settings"]
    if mode == MODE_FREE:
        if version != 2 or rows or origin != "files":
            raise ValueError("Free requires an empty settings list")
        return {}

    for row in rows:
        if (not isinstance(row, dict) or not isinstance(row.get("setting"), str)
                or "value" not in row or isinstance(row["value"], dict)):
            raise ValueError("incomplete settings row")
        path, source = row["setting"], row.get("source")
        if not isinstance(source, str):
            raise ValueError(f"missing source for {path}")
        if mode == MODE_PHASE3:
            valid = _phase3_source(path, source, origin, version)
        else:
            valid = source in ("tab", "rules.json") or (origin == "files" and source == "animals.json")
            if path in _ROSTER:
                valid = source == "animals.json"
        if not valid:
            raise ValueError(f"invalid source for {path}")
        if "in_effect" in row and (version != 2 or row["in_effect"] is not False
                                   or path in ("reward.pulse_ms", "sequence.probe_blocks.enabled")):
            raise ValueError(f"invalid in_effect for {path}")
        check_value(path, row["value"])
    cfg = settings_used.rows_to_nested(rows)
    paths = {row["setting"] for row in rows}
    if origin == "files":
        if not _ROSTER <= paths:
            raise ValueError("missing roster settings")
    elif "animals" in cfg:
        raise ValueError("Tab settings cannot include roster rows")
    if mode == MODE_PHASE3:
        _check_phase3(cfg, paths, version)
    elif mode == MODE_RULES:
        _check_rules(cfg, version)
    else:
        raise ValueError("unsupported task settings")
    return cfg


def _optional_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(data, dict):
        raise ValueError(f"invalid {path.name}")
    return data


def read_snapshot(folder: Path) -> dict | None:
    """The index, if saved. Only simple filenames inside config/ are valid."""
    index = _optional_json(folder / CONFIG_SUBDIR / "config_snapshot.json")
    if index is None:
        return None
    if (index.get("session_id") != folder.name or type(index.get("schema_version")) is not int
            or index["schema_version"] != 1
            or not isinstance(index.get("files"), list)):
        raise ValueError("invalid or foreign config snapshot")
    names = set()
    for entry in index["files"]:
        name = entry.get("name") if isinstance(entry, dict) else None
        if (not isinstance(name, str) or not name or "\0" in name or Path(name).name != name
                or name in (".", "..") or name in names or entry.get("filename") not in (None, name)):
            raise ValueError("invalid config snapshot entry")
        names.add(name)
    return index


def _check_copy(path, entries):
    if entries is None:
        return
    entry = entries.get(path.name, {})
    if (entry.get("present") is not True or entry.get("filename") != path.name
            or not entry.get("sha256") or sha256_file(path) != entry["sha256"]):
        raise ValueError(f"{path.name} missing, unverified or changed since Start")


def _check_shaping_manifest(cfg, info, plan=None):
    """Compare only independent evidence. Old sparse rows need not name a
    port. Flat files and unlimited phases have no profile or limit rows.
    Both writers list enabled rewards in rule order (docs/decisions/0289).
    """
    rules = cfg["rules"]
    if not isinstance(info, dict):
        raise ValueError("invalid shaping manifest")
    if "profile" in info and info["profile"] != rules.get("active_profile"):
        raise ValueError("manifest and settings disagree on shaping profile")
    if "session_limit" in info and info["session_limit"] != cfg.get("session_limit"):
        raise ValueError("manifest and settings disagree on shaping limit")
    if "rewards" not in info:
        return
    rewards = info["rewards"]
    ordered = [(k, r) for k, r in rules.items() if k != "active_profile"]
    enabled = [(n, key, rule) for n, (key, rule) in enumerate(ordered)
               if rule.get("enabled", True)]
    if not isinstance(rewards, list) or len(rewards) != len(enabled):
        raise ValueError("manifest and settings disagree on enabled shaping rewards")
    for (n, key, rule), reward in zip(enabled, rewards):
        # Missing, dotted or duplicate ids use the position (rules_settings).
        if not isinstance(reward, dict) or (key != str(n) and reward.get("rule_id") != key):
            raise ValueError(f"manifest and settings disagree on shaping rule {key}")
        for field in ("port", "pulse_ms", "reward_ul"):
            if field in rule and (field not in reward or isinstance(reward[field], bool)
                                  or reward[field] != rule[field]):
                raise ValueError(f"manifest and settings disagree on {key}.{field}")
        if plan is not None:
            for field, expected in (("animal", plan["animal_inputs"]["id"]),
                                    ("liquid", cfg["protocol"]["reward_liquid"]),
                                    ("source", "reward_calibration.csv")):
                if field in reward and reward[field] != expected:
                    raise ValueError(f"manifest and settings disagree on {key}.{field}")


def _check_manifest(cfg, provenance, record):
    """An intact file can still contradict what Start recorded separately."""
    policy = provenance.get("reward_policy") or {}
    for recorded, copied, keys in (
            (provenance.get("session_cap") or {}, cfg.get("session_cap", {}),
             ("enabled", "max_trials", "max_minutes")),
            (provenance.get("cue_mapping") or {}, cfg.get("sequence", {}), ("high_tone_is_left",)),
            (policy, cfg["reward"], ("pulse_ms",))):
        for key in keys:
            if key in recorded and key in copied and recorded[key] != copied[key]:
                raise ValueError(f"manifest and settings disagree on {key}")
    if record and record["schema_version"] == settings_used.PLAN_VERSION:
        mapping = provenance.get("cue_mapping", {})
        source = next(r["source"] for r in record["settings"]
                      if r["setting"] == "sequence.high_tone_is_left")
        if not isinstance(mapping, dict) or mapping.get("source", source) != source:
            raise ValueError("manifest and prepared settings disagree on cue mapping source")
        for key, value in (("reward_ul", cfg["reward"]["reward_ul"]),
                           ("daily_water_ml", cfg["animals"]["daily_water_ml"]),
                           ("source", "reward_calibration.csv")):
            if key in policy and policy[key] != value:
                raise ValueError(f"manifest and prepared reward disagree on {key}")
        preset = provenance.get("cued_preset")
        if preset is not None:
            filename = "phase3_presets.json"
            if (not isinstance(preset, dict) or not record["phase"] or preset.get("name") != record["phase"]
                    or preset.get("used", True) is not True
                    or preset.get("file") != filename
                    or preset.get("sha256") != record["input_sha256"][filename]):
                raise ValueError("manifest and prepared settings disagree on cued preset")
        return
    if "source" not in policy:
        return
    if record is None:
        matches = policy["source"] == cfg["reward"]["pulse_ms_source"]
    else:
        # A typed width is called 'config' even under Tab (ADR-0279).
        source = next(r["source"] for r in record["settings"] if r["setting"] == "reward.pulse_ms")
        matches = policy["source"] in {
            "animals.json": ("animals.json:reward_ul", "animals.json:daily_water_ml"),
            PHASE3_COPY: ("config", "phase3.json:reward_ul"),
            "tab": ("config", "tab:reward_ul"),
        }[source]
    if not matches:
        raise ValueError("manifest and settings disagree on reward source")


def _legacy_copy(path, entries, provenance, *, interrupted, summary_version):
    """ADR-0223 recorded both the field and the resolved pulse. An ordinary
    file, even one indexed as 'rewritten', does not identify this format."""
    # A modern Start can load an old copy verbatim, then fail to build the
    # record before indexing it. Tab did not exist in the old format.
    mapping = provenance.get("cue_mapping") or {}
    policy = provenance.get("reward_policy") or {}
    preset = provenance.get("cued_preset") or {}
    if (mapping.get("source") == "tab" or preset.get("used") is False
            or policy.get("source") in ("tab:reward_ul", "phase3.json:reward_ul", "reward_calibration.csv")):
        raise ValueError(f"missing {settings_used.FILE_NAME}")
    # Both the rebuilt-copy and the separate-record writers used v13
    # (ADR-0288). The same pulse markers can be present in either.
    if summary_version == 13:
        return None
    cfg = _optional_json(path)
    if cfg is None:
        return None
    reward = cfg.get("reward", {})
    if "pulse_ms_source" not in reward and "pulse_ms_field" not in reward:
        return None
    if interrupted:
        # A preset or just the probe tick can differ without changing any
        # of the manifest's limits, side or reward. Do not infer a run from
        # its input file when the recording has no closing summary.
        raise ValueError("incomplete recording: cannot verify historical settings")
    _check_copy(path, entries)
    source = reward.get("pulse_ms_source")
    check_value("reward.pulse_ms_field", reward.get("pulse_ms_field"))
    check_value("reward.pulse_ms", reward.get("pulse_ms"))
    if (source not in ("config", "animals.json:reward_ul", "animals.json:daily_water_ml")
            or (source == "config" and reward["pulse_ms_field"] != reward["pulse_ms"])):
        raise ValueError("invalid legacy reward source")
    _check_manifest(cfg, provenance, None)
    for row in phase3_config.config_rows(cfg, lambda _: ""):
        check_value(row["setting"], row["value"])
    phase3_config.validate_phase3_config(cfg)
    return cfg


def _checked_plan(record, folder, mode, entries):
    # Only v3 needs the preparation code. Older records never run through it.
    from tmaze.core.session import plan_record

    if entries is None:
        raise ValueError("Prepared settings require a config snapshot")
    stamps = record.get("input_sha256")
    if not isinstance(stamps, dict):
        raise ValueError("Missing prepared input fingerprints")
    copies = {}
    for name, stamp in stamps.items():
        # Only read simple names already validated by read_snapshot.
        if (name not in {"rules.json", "reward_calibration.csv", "cue_calibration.json",
                         PHASE3_COPY, "phase3_presets.json"}
                or name not in entries or entries[name].get("sha256") != stamp):
            raise ValueError(f"{name} does not match the prepared input")
        path = folder / CONFIG_SUBDIR / name
        _check_copy(path, entries)
        copies[name] = path.read_bytes()
    return plan_record.verify(record, folder.name, mode, copies)


@dataclass(frozen=True)
class Evidence:
    effective: dict | None
    plan: dict | None = None  # verified v3 only; never infer from a stage label


def read_effective(folder: Path, mode: str, index: dict | None, *, current=False) -> dict | None:
    """Verified settings ({} for Free), None for indeterminate history.
    Raise on damaged evidence or a missing required record. Current Stop
    knows the writer even when it failed before adding an index entry."""
    return read_evidence(folder, mode, index, current=current).effective


def read_evidence(folder: Path, mode: str, index: dict | None, *, current=False) -> Evidence:
    """Same verification for Stop and audit; keep the v3 plan for comparisons."""
    cfg = folder / CONFIG_SUBDIR
    manifest = _optional_json(folder / f"session_{folder.name}.json") or {}
    provenance = manifest.get("provenance") or {}
    meta = _optional_json(cfg / "session_meta.json") or {}
    for labels in (manifest, meta):
        if (labels.get("session_id", folder.name) != folder.name
                or labels.get("session_mode", mode) != mode):
            raise ValueError("bundle labels identify a different session or task")
    entries = None if index is None else {f["name"]: f for f in index["files"]}
    name = settings_used.FILE_NAME
    record = settings_used.read_record(cfg)
    if record is not None:
        _check_copy(cfg / name, entries)
        plan = None
        if record.get("schema_version") == settings_used.PLAN_VERSION:
            used = _checked_plan(record, folder, mode, entries)
            summary = _optional_json(folder / "summary" / f"session_summary_{folder.name}.json") or {}
            for labels, key in ((meta, "reward_type"), (summary, "reward_liquid")):
                if key in labels and declared_liquid(labels[key]) != used["protocol"]["reward_liquid"]:
                    raise ValueError(f"{key} differs from prepared reward liquid")
            for labels in (manifest, meta):
                if "animal" in labels and labels["animal"] != record["animal_inputs"]["id"]:
                    raise ValueError("animal differs from prepared settings")
            plan = record
        else:
            used = _checked_record(record, folder.name, mode)
        if mode == MODE_PHASE3:
            _check_manifest(used, provenance, record)
        elif mode == MODE_RULES and "rules" in provenance:
            _check_shaping_manifest(used, provenance["rules"], plan)
        return Evidence(used, plan)
    if current or mode == MODE_FREE or name in (entries or {}):
        raise ValueError(f"missing {name}")
    # Summary v14 (Free) postdates both task records; the snapshot version
    # did NOT change at the transition. Older unarmed Rules may have no rows.
    summary = _optional_json(folder / "summary" / f"session_summary_{folder.name}.json")
    if summary and summary.get("schema_version", 0) >= 14 and mode in (MODE_PHASE3, MODE_RULES):
        raise ValueError(f"missing {name}")
    if mode == MODE_PHASE3:
        # A standalone historical config may have no surrounding bundle.
        has_session = bool(manifest or meta or summary or (folder / "task").is_dir())
        version = (summary or {}).get("schema_version")
        old_summary = (type(version) is int and 0 < version < 13
                       and summary.get("session_id") == folder.name
                       and summary.get("session_mode", MODE_PHASE3) == MODE_PHASE3)
        return Evidence(_legacy_copy(cfg / PHASE3_COPY, entries, provenance,
                                     interrupted=has_session and not old_summary, summary_version=version))
    return Evidence(None)
