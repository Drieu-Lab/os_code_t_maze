"""
cue_calibration.py - per-cue playback calibration (volume + frequency).

A cheap speaker is imperfect in two ways this module corrects, per cue:

  1. VOLUME - its frequency response is not flat, so two cue tones played at the
     SAME amplitude measure at different loudness (dB). The firmware can play each
     cue at a chosen fraction of full amplitude (PROTOCOL v7:
     ``CUE_ON,<kind>,<hz>,<gain>``, gain a percent 0..100; see docs/decisions/0125).
  2. FREQUENCY - the emitted tone sits slightly BELOW the commanded frequency
     (measured with a spectrum app). Modelled as a fixed proportional clock
     offset: if commanding ``C`` Hz is measured at ``E`` Hz and we want target
     ``T`` Hz, the corrected command is ``C_new = round(C * T / E)``. This is
     host-only - the firmware already accepts any ``<hz>`` in [FREQ_HZ_MIN,
     FREQ_HZ_MAX], so we just send a corrected frequency (no reflash, no protocol
     change; see docs/decisions/0148, extends 0125).

A third, separate value is the amplitude-modulated NOISE cue's level
(``noise_gain_pct``; docs/decisions/0222): one percent shared by both modulation
rates, since the two noise cues are the same broadband noise and differ only in
rhythm. It is not keyed by frequency and has no frequency correction.

Both tone corrections are keyed by the TARGET cue frequency (4000 / 8000). Volume can
only ATTENUATE (100 = full, the default); the louder cue is turned down to match
the quieter one and overall level is restored with the speaker's own gain
potentiometer. Frequency correction defaults to identity (command == target).

The measured points live in ``host/cue_calibration.json`` beside the other host
config files (``rig_scale.json`` / ``reward_calibration.csv``): a ``gain_pct``
block (percent keyed by frequency) and a ``commanded_hz`` block (commanded Hz
keyed by target frequency). This module reads/writes that file and does the
lookups. An unset or unknown frequency falls back to 100 % gain / identity
frequency, so a rig that never calibrates behaves exactly as before. Pure stdlib
+ headless-testable (mirrors the reward-volume calibration pattern,
docs/decisions/0091).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from tmaze.core import config_problems
from tmaze.paths import host_dir

# The key this file's read errors are reported under (docs/decisions/0243).
_PROBLEM_NAME = "cue_calibration.json"

__all__ = [
    "SCHEMA_VERSION", "DEFAULT_GAIN_PCT", "GAIN_PCT_MIN", "GAIN_PCT_MAX",
    "FREQ_HZ_MIN", "FREQ_HZ_MAX",
    "clamp_gain_pct", "clamp_freq_hz", "default_calibration_path",
    "load_gains", "load_commanded", "save_gains", "save_commanded",
    "save_calibration", "gain_pct_for", "commanded_hz_for", "reload_calibration",
    "load_noise_gain", "save_noise_gain", "noise_gain_pct", "uncalibrated_tones",
]

# Bump if the on-disk layout changes so an older reader can branch. v2 adds the
# ``commanded_hz`` block alongside v1's ``gain_pct`` (docs/decisions/0148); v3
# adds the scalar ``noise_gain_pct`` for the AM noise cue (docs/decisions/0222).
SCHEMA_VERSION = 3

# Percent of full DAC amplitude. 100 == the firmware's full level (the default
# when no gain is sent); it can only be turned DOWN (see module docstring and
# CUE_GAIN_PCT_* in firmware/common/rig_config.h).
DEFAULT_GAIN_PCT = 100
GAIN_PCT_MIN = 0
GAIN_PCT_MAX = 100

# Allowed commanded-frequency range, mirroring CUE_HZ_MIN / CUE_HZ_MAX in
# firmware/common/rig_config.h; the firmware clamps to the same window.
FREQ_HZ_MIN = 500
FREQ_HZ_MAX = 20000


def clamp_gain_pct(value) -> int:
    """Coerce ``value`` to an int percent within [GAIN_PCT_MIN, GAIN_PCT_MAX].

    Non-numeric / missing input falls back to the full-volume default, so a bad
    cell can never silence a cue or push the DAC past clipping.
    """
    try:
        pct = int(round(float(value)))
    except (TypeError, ValueError):
        return DEFAULT_GAIN_PCT
    return max(GAIN_PCT_MIN, min(GAIN_PCT_MAX, pct))


def clamp_freq_hz(value, default=None) -> Optional[int]:
    """Coerce ``value`` to an int Hz within [FREQ_HZ_MIN, FREQ_HZ_MAX].

    Non-numeric / missing input falls back to ``default`` (itself normalized when
    given, else ``None``), so a bad measured-frequency cell can never command an
    out-of-range or nonsensical tone.
    """
    try:
        hz = int(round(float(value)))
    except (TypeError, ValueError):
        return _norm_hz(default) if default is not None else None
    return max(FREQ_HZ_MIN, min(FREQ_HZ_MAX, hz))


def _norm_hz(hz) -> Optional[int]:
    """Frequency as a positive int (the dict key), or None if not usable."""
    try:
        f = int(round(float(hz)))
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def default_calibration_path() -> Path:
    """Canonical location of the calibration file: ``host/cue_calibration.json``
    (beside the package, like ``rig_scale.json`` / ``reward_calibration.csv``)."""
    return host_dir() / "cue_calibration.json"


def _read_raw(path) -> dict:
    """Load the calibration JSON object from ``path`` (``{}`` if missing).

    A present-but-non-object file raises ``ValueError`` so callers surface it
    rather than silently losing a saved calibration.
    """
    p = Path(path) if path is not None else default_calibration_path()
    try:
        with p.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("cue_calibration.json must be a JSON object")
    return raw


def experimental_levels(data: bytes, tones: tuple[int, ...]) -> dict:
    """The selected cue's levels from this read alone (ADR-0289).

    Empty ``tones`` means AM noise. Never promote a clamped, cached or
    default full-volume value to a measured gain. A frequency correction
    remains optional, independently of volume calibration (ADR-0148).
    """
    raw = json.loads(data.decode("utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Invalid cue_calibration.json")

    def gain(value, label):
        if type(value) is not int or not GAIN_PCT_MIN <= value <= GAIN_PCT_MAX:
            raise ValueError(f"Missing or invalid volume calibration for {label}")
        # Zero is useful on the calibration bench, but a silent command
        # still counts as cue onset in the task (ADR-0290).
        if value == 0:
            raise ValueError(f"{label} is muted (0%); check cue calibration before training")
        return value

    if not tones:
        return {"noise_gain_pct": gain(raw.get("noise_gain_pct"), "AM noise")}
    gains, commands = raw.get("gain_pct", {}), raw.get("commanded_hz", {})
    if not isinstance(gains, dict) or not isinstance(commands, dict):
        raise ValueError("Invalid tone calibration")
    levels = {}
    for hz in tones:
        command = commands.get(str(hz), hz)
        for value in (hz, command):
            if type(value) is not int or not FREQ_HZ_MIN <= value <= FREQ_HZ_MAX:
                raise ValueError(f"Invalid tone frequency {value!r}")
        levels[str(hz)] = {"gain_pct": gain(gains.get(str(hz)), f"{hz} Hz"),
                           "commanded_hz": command}
    if len({level["commanded_hz"] for level in levels.values()}) != len(tones):
        raise ValueError("The two tones must have distinct target and corrected frequencies")
    return levels


def load_gains(path=None) -> Dict[int, int]:
    """Read the ``{frequency_hz: gain_pct}`` map from ``path`` (default: the host
    JSON).

    A missing file returns ``{}`` (everything falls back to 100 %). A present but
    malformed file (not a JSON object, or a bad ``gain_pct`` block) raises
    ``ValueError`` so the caller can surface it rather than silently losing a
    saved balance. Each frequency key is normalized to an int Hz and each gain is
    clamped into range, so the returned map is always usable.
    """
    raw = _read_raw(path)
    block = raw.get("gain_pct", {})
    if not isinstance(block, dict):
        raise ValueError("cue_calibration.json 'gain_pct' must be an object")
    out: Dict[int, int] = {}
    for k, v in block.items():
        hz = _norm_hz(k)
        if hz is not None:
            out[hz] = clamp_gain_pct(v)
    return out


def load_commanded(path=None) -> Dict[int, int]:
    """Read the ``{target_hz: commanded_hz}`` map from ``path`` (default: host JSON).

    A missing file (or absent ``commanded_hz`` block) returns ``{}`` (every cue
    falls back to identity: command == target). A present-but-malformed
    ``commanded_hz`` block raises ``ValueError``. Keys are normalized to int Hz
    and commanded values clamped into [FREQ_HZ_MIN, FREQ_HZ_MAX]; an unusable
    commanded value is dropped so the target-identity fallback applies.
    """
    raw = _read_raw(path)
    block = raw.get("commanded_hz", {})
    if not isinstance(block, dict):
        raise ValueError("cue_calibration.json 'commanded_hz' must be an object")
    out: Dict[int, int] = {}
    for k, v in block.items():
        target = _norm_hz(k)
        cmd = clamp_freq_hz(v)
        if target is not None and cmd is not None:
            out[target] = cmd
    return out


def load_noise_gain(path=None) -> int:
    """Read the AM noise cue's level percent from ``path`` (default: host JSON).

    A missing file or key means full volume (:data:`DEFAULT_GAIN_PCT`); the
    value is clamped into range."""
    raw = _read_raw(path)
    if "noise_gain_pct" not in raw:
        return DEFAULT_GAIN_PCT
    return clamp_gain_pct(raw["noise_gain_pct"])


def save_calibration(path, gains: Dict[int, int],
                     commanded: Dict[int, int],
                     noise_gain: Optional[int] = None) -> None:
    """Write the ``gain_pct`` and ``commanded_hz`` maps and the noise level to
    ``path`` (pretty JSON, schema-versioned).

    Frequencies are normalized/sorted, gains clamped, and commanded values
    clamped into range, so the file is always a valid, round-trippable
    calibration. ``noise_gain`` None keeps the level already on disk.
    """
    p = Path(path) if path is not None else default_calibration_path()
    if noise_gain is None:
        try:
            noise_gain = load_noise_gain(p)
        except (OSError, ValueError):
            noise_gain = DEFAULT_GAIN_PCT

    clean_gain: Dict[str, int] = {}
    for hz, pct in gains.items():
        f = _norm_hz(hz)
        if f is not None:
            clean_gain[str(f)] = clamp_gain_pct(pct)
    ordered_gain = {k: clean_gain[k] for k in sorted(clean_gain, key=int)}

    clean_cmd: Dict[str, int] = {}
    for target, cmd in commanded.items():
        f = _norm_hz(target)
        c = clamp_freq_hz(cmd)
        if f is not None and c is not None:
            clean_cmd[str(f)] = c
    ordered_cmd = {k: clean_cmd[k] for k in sorted(clean_cmd, key=int)}

    obj = {
        "_schema": SCHEMA_VERSION,
        "gain_pct": ordered_gain,
        "commanded_hz": ordered_cmd,
        "noise_gain_pct": clamp_gain_pct(noise_gain),
    }
    with p.open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def save_gains(path, gains: Dict[int, int]) -> None:
    """Write the ``{frequency_hz: gain_pct}`` map, PRESERVING any existing
    ``commanded_hz`` block on disk (so tuning volume never clobbers frequency)."""
    try:
        commanded = load_commanded(path)
    except (OSError, ValueError):
        commanded = {}
    save_calibration(path, gains, commanded)


def save_commanded(path, commanded: Dict[int, int]) -> None:
    """Write the ``{target_hz: commanded_hz}`` map, PRESERVING any existing
    ``gain_pct`` block on disk (so tuning frequency never clobbers volume)."""
    try:
        gains = load_gains(path)
    except (OSError, ValueError):
        gains = {}
    save_calibration(path, gains, commanded)


def save_noise_gain(path, pct: int) -> None:
    """Write the AM noise level, PRESERVING the tone ``gain_pct`` and
    ``commanded_hz`` blocks on disk."""
    try:
        gains = load_gains(path)
    except (OSError, ValueError):
        gains = {}
    try:
        commanded = load_commanded(path)
    except (OSError, ValueError):
        commanded = {}
    save_calibration(path, gains, commanded, noise_gain=pct)


# Cached calibration maps, loaded lazily on first use and re-loadable via
# reload_calibration() (e.g. after the Setup subtab rewrites the file, or to
# point a test at a temp file). Mirrors reward_volume's cache.
_GAINS: Optional[Dict[int, int]] = None
_COMMANDED: Optional[Dict[int, int]] = None
_NOISE_GAIN: Optional[int] = None
_GAINS_PATH = None  # None -> the default host/cue_calibration.json


def reload_calibration(path=None) -> None:
    """(Re)load the calibration maps and noise level from ``path`` (default: the
    host JSON).

    Call after the calibration file is rewritten, or from a test to point at a
    temporary file. Passing a path makes it the source for subsequent lookups. A
    malformed file leaves the previous (or empty) maps in place so a bad save
    can't crash the cue path mid-session, and is reported to
    :mod:`config_problems` (docs/decisions/0243); see :func:`load_error`.
    """
    global _GAINS, _COMMANDED, _NOISE_GAIN, _GAINS_PATH
    if path is not None:
        _GAINS_PATH = path
    src = _GAINS_PATH or default_calibration_path()
    errors = []
    try:
        _GAINS = load_gains(src)
    except (OSError, ValueError) as exc:
        errors.append(exc)
        if _GAINS is None:
            _GAINS = {}
    try:
        _COMMANDED = load_commanded(src)
    except (OSError, ValueError) as exc:
        errors.append(exc)
        if _COMMANDED is None:
            _COMMANDED = {}
    try:
        _NOISE_GAIN = load_noise_gain(src)
    except (OSError, ValueError) as exc:
        errors.append(exc)
        if _NOISE_GAIN is None:
            _NOISE_GAIN = DEFAULT_GAIN_PCT
    if errors:
        exc = errors[0]
        config_problems.report(
            _PROBLEM_NAME, src,
            f"{type(exc).__name__}: {exc} - cues keep the last calibration read "
            "(none at start-up: full volume, uncorrected frequency)")
    else:
        config_problems.resolve(_PROBLEM_NAME)


def load_error() -> Optional[str]:
    """The reported read error of the calibration file, or None when it was
    read cleanly (docs/decisions/0243)."""
    p = config_problems.get(_PROBLEM_NAME)
    return p.error if p is not None else None


def _gains() -> Dict[int, int]:
    if _GAINS is None:
        reload_calibration()
    return _GAINS or {}


def _commanded() -> Dict[int, int]:
    if _COMMANDED is None:
        reload_calibration()
    return _COMMANDED or {}


def tone_gains() -> Dict[int, int]:
    """A copy of the loaded ``{target Hz: gain %}`` map: the tones that have a
    volume entry. Phase 3 refuses a preset tone missing from it
    (docs/decisions/0274, 0275)."""
    return dict(_gains())


def gain_pct_for(hz) -> int:
    """Playback volume percent (0..100) to send for a cue of TARGET frequency ``hz``.

    Falls back to :data:`DEFAULT_GAIN_PCT` (100 %, full volume / no change) for an
    un-calibrated or unusable frequency, so an un-measured tone plays at the
    firmware default.
    """
    f = _norm_hz(hz)
    if f is None:
        return DEFAULT_GAIN_PCT
    return _gains().get(f, DEFAULT_GAIN_PCT)


def commanded_hz_for(target_hz) -> Optional[int]:
    """Commanded frequency (Hz) to send so the speaker EMITS ``target_hz``.

    Returns the calibrated commanded value for the target, or the target itself
    (identity) when un-calibrated - so an un-measured tone is commanded exactly as
    before. An unusable input returns ``None`` (the caller then omits the field).
    """
    f = _norm_hz(target_hz)
    if f is None:
        return None
    return _commanded().get(f, f)


def uncalibrated_tones(hzs, gains: Optional[Dict[int, int]] = None) -> list:
    """The target frequencies in ``hzs`` with no ``gain_pct`` entry (sorted,
    each once), i.e. the tones that would play at the uncalibrated full
    volume. ``gains`` defaults to the loaded calibration. Unusable values are
    skipped. Phase 3 warns on these at arm (docs/decisions/0248)."""
    known = _gains() if gains is None else gains
    return sorted({f for f in (_norm_hz(h) for h in hzs)
                   if f is not None and f not in known})


def noise_gain_pct() -> int:
    """Playback volume percent (0..100) for the AM noise cue (both rates)."""
    if _NOISE_GAIN is None:
        reload_calibration()
    return DEFAULT_GAIN_PCT if _NOISE_GAIN is None else _NOISE_GAIN
