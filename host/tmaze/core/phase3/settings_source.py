"""
settings_source.py - every Phase 3 setting a session will use, with where its
value comes from, for "Settings from: Files" or "Settings from: Tab" (pure
core; docs/decisions/0278).

The Phase 3 tab gets a two-position switch (WP-4M8c), a clean either/or:

  - **Files** (the default): ``host/phase3.json``, with the rat's cued preset
    laid over it and the rat's roster reward and side. On the tab only the
    seed and the "Probe this session" tick stay editable, so every other value
    is recorded with the file it came from (``phase3.json``, ``preset:<name>``,
    ``animals.json``).
  - **Tab**: a complete set of boxes on the tab. The preset and the roster's
    reward and side are not used. A setting the tab has a box for is recorded
    ``tab``; a setting with no box (reward port, minimum reward gap, schedule
    length, ...) still comes from ``phase3.json`` and says so. A "Tab" record
    has no roster rows, and records a microlitre reward typed on the tab as
    ``reward.reward_ul`` (null when the ms box was chosen).

In both positions the probe row is ``tab``: the tick decides, and a preset's
or phase3.json's probe on/off is only the tick's default.

In both positions a row whose setting had no effect, because another setting
the code reads switched it off (e.g. the debias-block numbers when no debias
block runs), carries ``in_effect: false`` (:func:`not_in_effect`;
docs/decisions/0283).

"Tab" values are not checked by the preset checker, so :func:`tab_arm_problem`
gives the refusals Arm shows for them. The caller (the Phase 3 tab) still
sizes a roster or typed volume through the reward calibration, since that
reads a file; this core takes the result.

The rows feed the bundle's ``config/session_settings_used.json``
(docs/decisions/0277). Pure and stdlib-only. Headless tests:
python -m unittest tests.test_settings_source
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional

from tmaze.core.cue_calibration import uncalibrated_tones
from tmaze.core.cue_command import STIM_AM_NOISE, CueStimulus, arm_block_reason
from tmaze.core.phase3.cued_presets import apply_preset
from tmaze.core.phase3.phase3_config import (
    PRESET_KEYS, PROBE_ENABLED_KEY, SOURCE_FILE, SOURCE_ROSTER, SOURCE_TAB,
    TAB_KEYS, config_rows, settings_rows, to_cue_stimulus,
    to_session_cap_config, to_trial_config, validate_phase3_config)
from tmaze.core.phase3.session_cap import (
    SOURCE_CONFIG, SOURCE_DAILY_WATER, SOURCE_REWARD_UL, SessionCapConfig)
from tmaze.core.phase3.trial_sequence import (
    GEN_BALANCED, GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS)
from tmaze.core.reward.reward_volume import VolumeWidth, cannot_size_text
from tmaze.core.session.settings_used import (
    SETTINGS_FROM_FILES, SETTINGS_FROM_TAB, mark_not_in_effect)

SIDE_KEY = "sequence.high_tone_is_left"
# The tab's microlitre reward, recorded beside the valve time it became
# (owner, docs/decisions/0278). Null when the ms box was chosen.
REWARD_UL_KEY = "reward.reward_ul"

# The boxes a "Tab" session is built from, as dotted phase3.json paths: what
# the tab holds today (TAB_KEYS) plus the boxes WP-4M8c adds (everything a
# preset may hold, and the side buttons). The probe tick and the microlitre
# box are passed on their own.
TAB_BOX_KEYS = frozenset(
    (TAB_KEYS | PRESET_KEYS | {SIDE_KEY}) - {PROBE_ENABLED_KEY})
_TAB_RECORDED_KEYS = TAB_BOX_KEYS | {PROBE_ENABLED_KEY, REWARD_UL_KEY}


@dataclass(frozen=True)
class UsedSettings:
    """What one switch position gives: ``settings_from`` ("files" / "tab"),
    the nested ``config`` the session runs with (phase3.json's layout) and
    the ``rows`` for session_settings_used.json."""
    settings_from: str
    config: dict
    rows: List[dict]


def _set_path(config: dict, path: str, value) -> None:
    *parents, leaf = path.split(".")
    node = config
    for part in parents:
        if not isinstance(node.get(part), dict):
            node[part] = {}
        node = node[part]
    node[leaf] = copy.deepcopy(value)


def _with_probe(config: dict, probe_on: bool) -> dict:
    out = copy.deepcopy(config)
    _set_path(out, PROBE_ENABLED_KEY, bool(probe_on))
    return out


_DEBIAS = "sequence.debias_blocks"
_ALTERNATION = "sequence.alternation_blocks"
_PROBE = "sequence.probe_blocks"


def _block(used: dict, path: str) -> dict:
    node = used
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def _leaves(used: dict, path: str, *, but=()) -> set:
    """The dotted paths of the settings in the block at ``path``, except the
    keys in ``but``."""
    return {f"{path}.{k}" for k in _block(used, path) if k not in but}


def not_in_effect(used: dict, *, pulse_source: str = SOURCE_CONFIG) -> set:
    """The settings of ``used`` (the config a session runs with, preset and
    probe tick laid in) that have no effect that session, because another
    setting the code reads switches them off (owner, docs/decisions/0283).
    ``pulse_source`` is where the reward came from (``session_cap``'s
    ``SOURCE_*``). A setting whose own value means "off" (``max_topups`` 0,
    ``alt_veto_rate`` 0, ...) is not listed. Each case follows the code that
    reads the setting, with its defaults for a missing key:

      - the generator (``phase3_config.to_trial_config``): ``balanced`` runs
        neither block; ``debias_blocks`` runs the debias blocks whatever
        their ``enabled`` says and never the alternation blocks;
        ``intervention_blocks`` runs each block whose ``enabled`` is on.
        ``alt_veto_rate`` acts only with both blocks running
        (``intervention_stack``);
      - the sound: AM noise plays no tone pitch, tones no AM rate;
      - the probe tick off: the probe's length and windows;
      - the session limit off: its minutes, and its trial number unless the
        reward was sized from the daily water (which divides by it);
      - the water share at chance, unless the reward was sized from the
        daily water;
      - phase3.json's default ``reward.reward_ul``, when the roster's
        ``reward_ul`` sized the reward.
    """
    off: set = set()
    seq = _block(used, "sequence")
    generator = str(seq.get("generator", GEN_BALANCED))
    debias_on = alternation_on = False
    if generator == GEN_DEBIAS_BLOCKS:
        debias_on = True
        off.add(f"{_DEBIAS}.enabled")
    elif generator == GEN_INTERVENTION_BLOCKS:
        debias_on = bool(_block(used, _DEBIAS).get("enabled", True))
        alternation_on = bool(_block(used, _ALTERNATION).get("enabled", True))
    if not debias_on:
        off |= _leaves(used, _DEBIAS, but=(
            ("enabled",) if generator == GEN_INTERVENTION_BLOCKS else ()))
    if not alternation_on:
        off |= _leaves(used, _ALTERNATION, but=(
            ("enabled",) if generator == GEN_INTERVENTION_BLOCKS else ()))
    if not (debias_on and alternation_on):
        off.add(f"{_DEBIAS}.alt_veto_rate")

    stimulus = str(_block(used, "cue").get("stimulus", CueStimulus().kind))
    if stimulus == STIM_AM_NOISE:
        off |= {"sequence.high_tone_hz", "sequence.low_tone_hz"}
    else:
        off |= {"cue.am_fast_hz", "cue.am_slow_hz"}

    if not bool(_block(used, _PROBE).get("enabled", False)):
        off |= _leaves(used, _PROBE, but=("enabled",))

    from_daily_water = pulse_source == SOURCE_DAILY_WATER
    if not bool(_block(used, "session_cap").get(
            "enabled", SessionCapConfig().enabled)):
        off.add("session_cap.max_minutes")
        if not from_daily_water:
            off.add("session_cap.max_trials")
    if not from_daily_water:
        off.add("session_cap.water_at_chance_fraction")
    if pulse_source == SOURCE_REWARD_UL:
        off.add("reward.reward_ul")
    present = {r["setting"] for r in config_rows(used, lambda _p: "")}
    return off & present


def files_settings(config: dict, *, probe_on: bool, preset_name: str = "",
                   preset: Optional[dict] = None,
                   pulse_ms: Optional[int] = None,
                   pulse_source: str = SOURCE_CONFIG,
                   roster_high_tone_is_left: Optional[bool] = None,
                   reward_ul: Optional[float] = None,
                   daily_water_ml: Optional[float] = None) -> UsedSettings:
    """The settings under "Files": ``config`` (phase3.json as loaded), with
    the rat's preset laid over it, its roster reward and side, and the probe
    tick. ``config`` is not modified.

    ``pulse_ms`` / ``pulse_source`` are the reward the tab sized from the
    roster (source ``animals.json:reward_ul`` / ``:daily_water_ml``); with
    the default source "config" phase3.json's ``reward.pulse_ms`` is used.
    ``roster_high_tone_is_left`` None (a blank cell) keeps phase3.json's
    side (ADR-0186). Check the preset first (``preset_arm_problem``); this
    does not. ``reward_ul`` / ``daily_water_ml`` are the rat's two roster
    cells, recorded as they are (None when blank)."""
    if pulse_source != SOURCE_CONFIG and pulse_ms is None:
        raise ValueError(f"a reward sized from {pulse_source} needs pulse_ms")
    if preset_name and preset is None:
        raise ValueError(f"preset '{preset_name}' was named but not given")
    used = copy.deepcopy(config)
    if pulse_source != SOURCE_CONFIG:
        _set_path(used, "reward.pulse_ms", int(pulse_ms))
    cue_source = SOURCE_CONFIG
    if roster_high_tone_is_left is not None:
        _set_path(used, SIDE_KEY, bool(roster_high_tone_is_left))
        cue_source = SOURCE_ROSTER
    preset_keys: list = []
    if preset_name:
        used, preset_keys = apply_preset(used, preset)
    used = _with_probe(used, probe_on)
    rows = settings_rows(
        used, pulse_source=pulse_source, cue_source=cue_source,
        preset_name=preset_name or None, preset_keys=preset_keys,
        tab_values=False, reward_ul=reward_ul, daily_water_ml=daily_water_ml)
    rows = mark_not_in_effect(rows, not_in_effect(used, pulse_source=pulse_source))
    return UsedSettings(SETTINGS_FROM_FILES, used, rows)


def tab_settings(config: dict, *, tab_values: Mapping[str, object],
                 probe_on: bool,
                 reward_ul: Optional[float] = None) -> UsedSettings:
    """The settings under "Tab": ``config`` (phase3.json as loaded) with
    every box in ``tab_values`` laid over it, plus the probe tick and the
    microlitre box (``reward_ul``, None when the ms box was chosen; the
    caller turns a volume into ``reward.pulse_ms`` before calling).

    ``tab_values`` maps each key of :data:`TAB_BOX_KEYS` to the box's value
    and must hold all of them (the tab is a complete set); a missing or
    extra key raises ``ValueError``. Box rows say ``tab``, the settings with
    no box ``phase3.json``; there are no roster rows (owner,
    docs/decisions/0278). Values are not checked here: see
    :func:`tab_arm_problem`."""
    missing = sorted(TAB_BOX_KEYS - set(tab_values))
    extra = sorted(set(tab_values) - TAB_BOX_KEYS)
    if missing or extra:
        raise ValueError("tab values must be exactly the tab's boxes"
                         + (f"; missing: {', '.join(missing)}" if missing else "")
                         + (f"; not boxes: {', '.join(extra)}" if extra else ""))
    used = copy.deepcopy(config)
    for path, value in tab_values.items():
        _set_path(used, path, value)
    _set_path(used, REWARD_UL_KEY,
              None if reward_ul is None else float(reward_ul))
    used = _with_probe(used, probe_on)
    rows = config_rows(used, lambda path: (
        SOURCE_TAB if path in _TAB_RECORDED_KEYS else SOURCE_FILE))
    rows = mark_not_in_effect(rows, not_in_effect(used))
    return UsedSettings(SETTINGS_FROM_TAB, used, rows)


def _get_path(config: dict, path: str):
    node = config
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return copy.deepcopy(node)


def tab_values_from(used: dict) -> Dict[str, object]:
    """The value of every "Tab" box (:data:`TAB_BOX_KEYS`) in ``used``, e.g.
    the "Files" config, so the tab can show it and "Tab" starts from it
    (owner, docs/decisions/0279). A missing setting is None."""
    return {path: _get_path(used, path) for path in sorted(TAB_BOX_KEYS)}


def defaults_to_save(config: dict, *, tab_values: Mapping[str, object],
                     reward_ul: Optional[float]) -> dict:
    """What "Save to phase3 defaults" writes: ``config`` (phase3.json as
    loaded) with every box in ``tab_values`` laid over it and
    ``reward.reward_ul`` set to ``reward_ul`` (None = the ms box was chosen).
    The seed and the probe tick are not boxes, so they are never written
    (owner, docs/decisions/0279). ``tab_values`` must hold exactly
    :data:`TAB_BOX_KEYS`; raises ``ValueError`` when no side is selected (the
    side is None). Values are not checked here: validate before writing."""
    missing = sorted(TAB_BOX_KEYS - set(tab_values))
    extra = sorted(set(tab_values) - TAB_BOX_KEYS)
    if missing or extra:
        raise ValueError("tab values must be exactly the tab's boxes"
                         + (f"; missing: {', '.join(missing)}" if missing else "")
                         + (f"; not boxes: {', '.join(extra)}" if extra else ""))
    if tab_values[SIDE_KEY] is None:
        raise ValueError(NO_SIDE_TEXT)
    out = copy.deepcopy(config)
    for path, value in tab_values.items():
        _set_path(out, path, value)
    _set_path(out, REWARD_UL_KEY,
              None if reward_ul is None else float(reward_ul))
    return out


def format_probe_windows(windows) -> str:
    """The probe windows as the tab's box shows them: ``[[40, 100], [150,
    200]]`` -> ``"40-100, 150-200"`` ("" for none)."""
    return ", ".join(f"{int(a)}-{int(b)}" for a, b in (windows or []))


def parse_probe_windows(text: str) -> List[List[int]]:
    """The probe windows typed in the tab's box: ``"40-100, 150-200"`` ->
    ``[[40, 100], [150, 200]]``; blank -> ``[]``. Raises ``ValueError`` on a
    part that is not two whole numbers joined by "-". The ranges themselves
    are checked with the rest of the config."""
    out: List[List[int]] = []
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        bits = [b.strip() for b in part.split("-")]
        if len(bits) != 2 or not all(b.isdigit() for b in bits):
            raise ValueError(f"probe window '{part}' is not like 40-100")
        out.append([int(bits[0]), int(bits[1])])
    return out


# A blank roster side leaves both side buttons unselected in "Tab"; Arm and
# Save refuse until one is picked (owner, docs/decisions/0279).
NO_SIDE_TEXT = ("No side is selected: pick FAST/HIGH = LEFT or RIGHT on the "
                "Phase 3 tab.")


def tab_arm_problem(used: dict, *, tone_gains: Dict[int, int],
                    firmware_proto: Optional[int],
                    reward_width: Optional[VolumeWidth] = None,
                    port=None, liquid: str = "") -> str:
    """Why Phase 3 must not arm with the "Tab" settings ``used`` (from
    :func:`tab_settings`), or "" when it may (owner, docs/decisions/0278).

    One plain message for the first of: no side selected (owner,
    docs/decisions/0279); a value the rig cannot use (the same
    checks as phase3.json, which include noise rates within 1-128 Hz and the
    fast rate above the slow one); a tone pitch with no volume entry in
    ``tone_gains`` when the sound is tones; AM noise when the board reports a
    protocol below 11 or has not reported yet; a session limit, when on,
    beyond the schedule length; a microlitre reward that is not above 0 or
    that ``reward_width`` (``width_for_volume`` for ``port`` / ``liquid``)
    cannot size from a measured curve."""
    fix = "Correct it on the Phase 3 tab, or switch Settings from back to Files."
    if _get_path(used, SIDE_KEY) is None:
        return NO_SIDE_TEXT
    reward_ul = _get_path(used, REWARD_UL_KEY)
    if isinstance(reward_ul, (int, float)) and not isinstance(reward_ul, bool) \
            and float(reward_ul) <= 0.0:
        return f"The Phase 3 tab's reward must be above 0 uL. {fix}"
    try:
        validate_phase3_config(used)
        stimulus = to_cue_stimulus(used)
        trials = to_trial_config(used)
        cap = to_session_cap_config(used)
    except (TypeError, ValueError) as exc:
        return f"The Phase 3 tab holds a value the rig cannot use: {exc}. {fix}"
    if not stimulus.is_am:
        missing = uncalibrated_tones([trials.high_tone_hz, trials.low_tone_hz],
                                     tone_gains)
        if missing:
            hz = ", ".join(f"{f} Hz" for f in missing)
            return (f"The Phase 3 tab plays tone(s) {hz} with no volume entry "
                    "in cue_calibration.json, so they would play at full "
                    "volume. Calibrate them (Setup tab, Cue calibration) or "
                    "change the tone pitch.")
    block = arm_block_reason(stimulus, firmware_proto)
    if block:
        wait = (" If the rig is connected, wait a few seconds for the board to "
                "report its protocol, then tick Arm again."
                if firmware_proto is None else "")
        return f"{block}.{wait}"
    if cap.enabled and cap.max_trials > trials.max_trials:
        return (f"The Phase 3 tab sets a trial limit of {cap.max_trials}, "
                f"beyond the schedule length of {trials.max_trials} trials "
                f"(sequence.max_trials in phase3.json). {fix}")
    if reward_ul is not None:
        if reward_width is None:
            raise ValueError("a microlitre reward needs its reward_width")
        refusal = cannot_size_text(reward_width, float(reward_ul), port,
                                   liquid, "reward typed on the Phase 3 tab")
        if refusal:
            return refusal
    return ""
