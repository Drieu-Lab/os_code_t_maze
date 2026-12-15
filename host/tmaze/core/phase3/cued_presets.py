"""
cued_presets.py - per-rat cued presets for the Phase 3 task (pure core).

Two cohorts run the cued task on the same days with different sounds, probe
window and session limit, but share one ``host/phase3.json``. A *preset* is a
small named block of those settings in ``host/phase3_presets.json``; a rat's
``task_preset`` cell in ``animals.json`` (v6) names one. When Phase 3 is armed
for that rat, the preset is laid over the loaded phase3.json settings in memory
for that session only; phase3.json itself is never edited. A rat with a blank
cell runs on phase3.json exactly as before (docs/decisions/0274).

A preset uses phase3.json's own nested layout and may hold only the keys in
:data:`PRESET_KEYS`. Its probe on/off is only the default of the Phase 3 tab's
"Probe this session" tick, which decides (docs/decisions/0276, 0278). Reward
size and the cue->side mapping stay per rat in
``animals.json``; any other key is refused. The experimenter names presets
freely (e.g. one per rat); the file ships with two templates to copy.

This core reads the file, lays a preset over a config and says why a preset
cannot be armed. Applying it at arm, showing it and recording it are the Phase 3
controller's job (WP-4M5b).

Pure and stdlib-only (json). Headless tests: python -m unittest
tests.test_cued_presets.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from tmaze.core.cue_calibration import uncalibrated_tones
from tmaze.core.cue_command import FAST_LABEL, CueStimulus, format_rate
from tmaze.core.phase3.phase3_config import (
    PRESET_KEYS, to_cue_stimulus, to_session_cap_config, to_trial_config,
    validate_phase3_config)
from tmaze.paths import host_dir

PRESETS_FILE_NAME = "phase3_presets.json"
PRESETS_SCHEMA_VERSION = 1

# Procedure keys are stable across label edits (docs/decisions/0290).
PILOT_STIMULI = {"pilot_auditory_tones": "tone", "pilot_auditory_am": "am_noise"}

# PRESET_KEYS (the settings a preset may hold, as dotted phase3.json paths)
# lives in phase3_config, whose archive-key list is built from it
# (docs/decisions/0274, 0275).

# The JSON type each allowed key must have. Stricter than phase3.json's loader,
# which converts loosely ("false" -> on, true -> 1 trial, 8000.9 -> 8000 Hz):
# this file is hand-edited and a wrong limit costs water (ADR-0274).
_TEXT, _BOOL, _WHOLE, _NUMBER, _WINDOWS = (
    "text", "true or false", "a whole number", "a number",
    "a list of [start, end] whole-number pairs")
_KEY_TYPES = {
    "cue.stimulus": _TEXT,
    "cue.am_fast_hz": _NUMBER, "cue.am_slow_hz": _NUMBER,
    "sequence.high_tone_hz": _WHOLE, "sequence.low_tone_hz": _WHOLE,
    "sequence.probe_blocks.windows": _WINDOWS,
    "sequence.probe_blocks.block_len": _WHOLE,
    "sequence.probe_blocks.enabled": _BOOL,
    "session_cap.enabled": _BOOL, "session_cap.max_trials": _WHOLE,
    "session_cap.max_minutes": _NUMBER,
}

# Documentation keys allowed anywhere in the file and inside a preset.
_DOC_KEYS = frozenset({"_schema", "_note"})
_TOP_LEVEL_KEYS = frozenset({"schema_version", "presets"}) | _DOC_KEYS


def default_presets_path() -> str:
    """``host/phase3_presets.json`` in this code checkout."""
    return os.path.join(str(host_dir()), PRESETS_FILE_NAME)


@dataclass(frozen=True)
class PresetFile:
    """The presets file as read. ``problem`` is "" when the file read cleanly
    or is absent (``exists`` False); otherwise it says why it could not be
    used, and ``presets`` is empty. Only a rat that names a preset is
    affected by either."""
    path: str
    exists: bool = False
    presets: Dict[str, dict] = field(default_factory=dict)
    problem: str = ""


def load_presets(path: Optional[str] = None) -> PresetFile:
    """Read the presets file; never raises. Absent -> no presets, no problem.
    Unreadable JSON, a wrong shape or an unknown top-level key -> a problem
    string. A preset's own keys and values are checked at arm
    (:func:`preset_arm_problem`), so one bad preset does not stop the others."""
    p = path or default_presets_path()
    if not os.path.exists(p):
        return PresetFile(path=p)
    try:
        with open(p, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        return PresetFile(path=p, exists=True,
                          problem=f"it could not be read ({exc})")
    return presets_from(raw, p)


def presets_from(raw: dict, p: str = PRESETS_FILE_NAME) -> PresetFile:
    """Check the exact copy retained by preparation, without reopening it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("presets"), dict):
        return PresetFile(path=p, exists=True,
                          problem="it has no 'presets' block")
    unknown = sorted(k for k in raw if k not in _TOP_LEVEL_KEYS)
    if unknown:
        return PresetFile(path=p, exists=True,
                          problem="unknown top-level key(s): " + ", ".join(unknown))
    not_blocks = sorted(n for n, v in raw["presets"].items()
                        if not isinstance(v, dict))
    if not_blocks:
        return PresetFile(path=p, exists=True,
                          problem="preset(s) not written as a {...} block: "
                                  + ", ".join(not_blocks))
    return PresetFile(path=p, exists=True, presets=dict(raw["presets"]))


def preset_values(preset: dict) -> Dict[str, object]:
    """The preset's settings as ``{dotted_path: value}``, documentation keys
    left out. A dict is descended into; anything else (a number, text, the
    probe's list of windows) is a value."""
    out: Dict[str, object] = {}

    def walk(block: dict, prefix: str) -> None:
        for key, val in block.items():
            if key in _DOC_KEYS:
                continue
            path = f"{prefix}{key}"
            if isinstance(val, dict):
                walk(val, f"{path}.")
            else:
                out[path] = val

    walk(preset or {}, "")
    return out


def disallowed_keys(preset: dict) -> List[str]:
    """The preset's dotted keys that are not in :data:`PRESET_KEYS`, sorted."""
    return sorted(k for k in preset_values(preset) if k not in PRESET_KEYS)


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _has_type(value, kind: str) -> bool:
    if kind == _TEXT:
        return isinstance(value, str)
    if kind == _BOOL:
        return isinstance(value, bool)
    if kind == _WHOLE:
        return _whole(value)
    if kind == _NUMBER:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, list) and all(
        isinstance(w, list) and len(w) == 2 and all(_whole(x) for x in w)
        for w in value)


def wrong_types(preset: dict) -> List[str]:
    """``"<key> must be <type> (got <value>)"`` for each allowed key whose
    value has the wrong JSON type, sorted. Keys not on the list are
    :func:`disallowed_keys`' job."""
    out = []
    for key, val in sorted(preset_values(preset).items()):
        kind = _KEY_TYPES.get(key)
        if kind is not None and not _has_type(val, kind):
            out.append(f"{key} must be {kind} (got {json.dumps(val)})")
    return out


def apply_preset(config: dict, preset: dict) -> Tuple[dict, List[str]]:
    """A copy of ``config`` with the preset's values laid over it, and the
    sorted dotted keys the preset set. ``config`` is not modified. Check the
    preset first (:func:`preset_arm_problem`); this does not."""
    out = copy.deepcopy(config)
    values = preset_values(preset)
    for path, val in values.items():
        *parents, leaf = path.split(".")
        node = out
        for part in parents:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        node[leaf] = copy.deepcopy(val)
    return out, sorted(values)


def preset_problem(name: str, preset: dict, path: str, *, preparing=False) -> str:
    """Check the named differences before validating the resulting plan."""
    label = f"Preset '{name}' in {path}"
    allowed = PRESET_KEYS
    if name in PILOT_STIMULI:
        if not preparing:
            return f"{label} needs session preparation, not legacy Arm."
        # Never inherit e.g. Cohort 1's slow rate or probe-off default
        # because a key disappeared from a hand-edited pilot.
        allowed = allowed | {"reward.max_topups"}
        required = {"reward.reward_ul", "reward.port", "reward_liquid", "reward.max_topups",
                    "cue.stimulus",
                    "sequence.probe_blocks.windows", "sequence.probe_blocks.block_len",
                    "sequence.probe_blocks.enabled", "session_cap.enabled",
                    "session_cap.max_trials", "session_cap.max_minutes"}
        if PILOT_STIMULI[name] == "tone":
            required.update(("sequence.high_tone_hz", "sequence.low_tone_hz"))
        else:
            required.update(("cue.am_fast_hz", "cue.am_slow_hz"))
        if missing := required - preset_values(preset).keys():
            return f"{label} is missing {sorted(missing)}."
    if preparing:
        # A lasting reward difference belongs to a named procedure (ADR-0289).
        # Old Arm must still refuse these: it cannot apply them correctly.
        allowed = allowed | {"reward.reward_ul", "reward.port", "reward_liquid"}
    bad = sorted(set(preset_values(preset)) - allowed)
    if bad:
        return (f"{label} holds key(s) a preset may not hold: {', '.join(bad)}. "
                f"Allowed: {', '.join(sorted(allowed))}.")
    typed = wrong_types(preset)
    if typed:
        return f"{label} has a value of the wrong type: {'; '.join(typed)}."
    return ""


def prepared_preset(name, presets):
    """Return settings, pilot family and display label separately (ADR-0294).

    A variant is a complete copy, not a live link to a mutable parent.
    The two original procedures cannot opt out of their own checks.
    """
    if presets.problem or name not in presets.presets:
        raise ValueError(presets.problem or f"Unknown cued procedure {name!r}")
    settings = dict(presets.presets[name])
    family = name if name in PILOT_STIMULI else None
    if "pilot_type" in settings:
        variant = settings.pop("pilot_type")
        if variant not in PILOT_STIMULI or (family and family != variant):
            raise ValueError(f"Invalid pilot_type for {name}")
        family = variant
    label = settings.pop("label", None) if family else None
    if family and (not isinstance(label, str) or not label.strip()):
        raise ValueError(f"{name} requires a nonempty label")
    problem = preset_problem(family or name, settings, presets.path, preparing=True)
    if problem:
        raise ValueError(problem)
    return settings, family, label


def check_pilot(name, config, trials):
    """Check the combined procedure, including inherited and session values.
    The general schedule engine still supports multiple windows (ADR-0290)."""
    cue = config["cue"]
    if cue["stimulus"] != PILOT_STIMULI[name]:
        raise ValueError(f"{name} requires cue.stimulus = {PILOT_STIMULI[name]}")
    if cue["choice_enabled"] is not True or cue["return_enabled"] is not False:
        raise ValueError(f"{name} requires the choice cue on and return cue off")
    if config["reward"]["reward_incorrect"] is not False:
        raise ValueError(f"{name} requires reward_incorrect off")
    if trials.debias is not None or trials.alternation is not None:
        raise ValueError(f"{name} cannot run corrective intervention blocks")
    if len(config["sequence"]["probe_blocks"]["windows"]) != 1:
        raise ValueError(f"{name} requires exactly one probe window, even when switched off")


def preset_arm_problem(*, animal: str, preset_name: str, presets: PresetFile,
                       config: dict, high_tone_is_left: Optional[bool],
                       tone_gains: Dict[int, int]) -> str:
    """Why Phase 3 must not arm ``animal`` with its preset, or "" when it may.

    Always "" for a blank ``preset_name``: a rat without a preset runs on
    ``config`` (phase3.json) as before, whatever state the presets file is in.
    Otherwise one plain message naming the file and the cell to fix, for: a
    presets file that cannot be read; a name not in the file; a key a preset
    may not hold; a value of the wrong JSON type; an invalid phase3.json
    (named as such, not blamed on the preset); a value the rig cannot use (the
    same checks as phase3.json); a tone with no volume entry in ``tone_gains``
    when the sound is tones (both pitches the session plays); a trial limit,
    when the limit is on, beyond the schedule length; and a blank
    ``high_tone_is_left`` (docs/decisions/0274)."""
    name = (preset_name or "").strip()
    if not name:
        return ""
    rat = animal or "(blank Animal ID)"
    cell = f"Rat {rat}'s task_preset cell in animals.json names preset '{name}'"
    where = presets.path
    if presets.problem:
        return (f"{cell}, but {where} cannot be used: {presets.problem}. "
                "Fix the file or clear the cell.")
    if not presets.exists:
        return (f"{cell}, but {where} does not exist. Restore the file or "
                "clear the cell.")
    preset = presets.presets.get(name)
    if preset is None:
        known = ", ".join(sorted(presets.presets)) or "none"
        return (f"{cell}, which is not in {where} (presets there: {known}). "
                "Fix the cell or add the preset.")
    label = f"Preset '{name}' in {where}"
    problem = preset_problem(name, preset, where)
    if problem:
        return problem
    try:
        validate_phase3_config(config)
    except (TypeError, ValueError) as exc:
        return (f"phase3.json itself is invalid ({exc}), so preset '{name}' "
                "cannot be checked. Fix phase3.json and Reload.")
    merged, _keys = apply_preset(config, preset)
    try:
        validate_phase3_config(merged)
        stimulus = to_cue_stimulus(merged)
        trials = to_trial_config(merged)
        cap = to_session_cap_config(merged)
    except (TypeError, ValueError) as exc:
        return f"{label} gives a value the rig cannot use: {exc}."
    if not stimulus.is_am:
        missing = uncalibrated_tones([trials.high_tone_hz, trials.low_tone_hz],
                                     tone_gains)
        if missing:
            hz = ", ".join(f"{f} Hz" for f in missing)
            return (f"{label} plays tone(s) {hz} with no volume entry in "
                    "cue_calibration.json, so they would play at full volume. "
                    "Calibrate them (Setup tab, Cue calibration) or change the "
                    "preset.")
    if cap.enabled and cap.max_trials > trials.max_trials:
        return (f"{label} sets a trial limit of {cap.max_trials}, beyond the "
                f"schedule length of {trials.max_trials} trials "
                "(sequence.max_trials in phase3.json).")
    if high_tone_is_left is None:
        return (f"Rat {rat} has preset '{name}' but a blank high_tone_is_left "
                "cell in animals.json. Set which side the HIGH / FAST sound "
                "means in the Roster before arming.")
    return ""


def describe_settings(config: dict, *, stimulus: CueStimulus,
                      high_tone_is_left: bool) -> str:
    """One line of what a preset sets, for the Phase 3 tab: the sound and
    which side it means ("FAST = LEFT" for noise, "HIGH = LEFT" for tones),
    the probe and the session limit, read from ``config`` (phase3.json with
    the preset laid over it; docs/decisions/0275). Raises like the
    phase3_config readers on an invalid config."""
    side = "LEFT" if high_tone_is_left else "RIGHT"
    trials = to_trial_config(config)
    cap = to_session_cap_config(config)
    if stimulus.is_am:
        sound = (f"AM noise {format_rate(stimulus.am_fast_hz)}/"
                 f"{format_rate(stimulus.am_slow_hz)} Hz, {FAST_LABEL} = {side}")
    else:
        sound = (f"tones {trials.high_tone_hz}/{trials.low_tone_hz} Hz, "
                 f"HIGH = {side}")
    probe = trials.probe
    if probe is not None and probe.enabled:
        windows = ", ".join(f"{a}-{b}" for a, b in probe.windows) or "no window"
        probe_txt = f"probe {probe.block_len} trials, start in {windows}"
    else:
        probe_txt = "probe off"
    cap_txt = (f"limit {cap.max_trials} trials / {cap.max_minutes:g} min"
               if cap.enabled else "no session limit")
    return " \u00b7 ".join((sound, probe_txt, cap_txt))
