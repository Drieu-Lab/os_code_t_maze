"""
reward_volume.py - map a reward solenoid pulse to a calibrated dispensed volume.

The rig dispenses reward by opening a valve for a fixed time; the volume
delivered depends on that pulse width AND on the liquid (viscosity). This module
turns a pulse duration into microliters so the experiment GUI can show a running
total of reward dispensed during a session (used to titrate the daily
water-restriction top-up).

The measured points live in a data file (``host/reward_calibration.csv``, keyed
by ``(port, liquid, pulse_ms)``) read via :mod:`reward_calibration`; this module
does the lookup + interpolation over that table. With a single point for a curve,
volume is assumed proportional to duration (origin-anchored line); with several
points it interpolates linearly. If the file is missing or a curve isn't measured
yet, it falls back gracefully (requested liquid -> water -> the in-code central
bench point) so the GUI never crashes. See docs/decisions/0091 (supersedes 0019)
for why volume is measured directly per liquid and stored in a data file rather
than a single in-code constant, and why the firmware logs each pulse's duration
on the wire (REWARD,CENTER,<dur_ms> / REWARD,<port>,MANUAL,<dur_ms>).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, Optional, Set, Tuple

from tmaze.core.reward.reward_calibration import (
    DEFAULT_REWARD_LIQUID,
    TASK_VALVE,
    default_calibration_path,
    liquid_label,
    measured_curves,
    normalize_liquid,
    normalize_port,
    points_from_lines,
    read_points_counted,
    to_lookup,
)

# Re-exported so existing callers can keep importing it from here.
__all__ = [
    "DEFAULT_REWARD_LIQUID", "DEFAULT_REWARD_PULSE_MS", "PULSE_MS_STEP",
    "reward_volume_ul", "pulse_ms_for_volume", "round_pulse_ms",
    "reload_calibration", "use_prepared_calibration", "calibration_path", "format_volume",
    "has_measured_curve", "VolumeWidth", "width_for_volume",
    "unmeasured_curve_text", "no_positive_width_text", "cannot_size_text",
]

# Pulse widths derived from a target volume are rounded to this step (ms) so a
# per-animal reward reads as a round, re-typeable number (e.g. 350 ms rather than
# 351.4) and matches the granularity the calibration tool measures at
# (docs/decisions/0191).
PULSE_MS_STEP = 5

# In-code fallback used only when no measured curve applies (missing file / an
# un-characterized port+liquid). The 300 ms -> 60 uL point is the original bench
# calibration for the central spout (water) and matches REWARD_PULSE_MS in
# firmware/common/rig_config.h; with one point the lookup assumes volume is
# proportional to duration. Real curves come from host/reward_calibration.csv.
_FALLBACK_CURVE: Dict[int, float] = {300: 60.0}

# Pulse width (ms) assumed for a reward line that carries no trailing duration
# field (e.g. an older, pre-v4 firmware / log). Matches REWARD_PULSE_MS. The host
# parsing is intentionally tolerant so the GUI still runs against an un-reflashed
# Due; see docs/decisions/0019.
DEFAULT_REWARD_PULSE_MS = 300

# Cached calibration table: {(port, liquid): {pulse_ms: volume_ul}}. Loaded lazily
# on first use and re-loadable via reload_calibration() (e.g. after the
# calibration tool rewrites the file, or to point tests at a temp file).
_CALIBRATION: Optional[Dict[Tuple[str, str], Dict[int, float]]] = None
_CALIBRATION_PATH = None  # None -> the default host/reward_calibration.csv
# The (port, liquid) pairs with at least one row that was actually measured
# (n_pulses > 0), read together with _CALIBRATION. A seed row (n_pulses 0) is a
# curve the lookup will use, but not a measurement (docs/decisions/0263).
_MEASURED: Set[Tuple[str, str]] = set()


def reload_calibration(path=None) -> int:
    """(Re)load the calibration table from ``path`` (default: the host CSV).

    Call after the measurement tool rewrites the file, or from a test to point at
    a temporary file. Passing a path makes it the source for subsequent lookups.
    Returns how many data rows of that same read could not be used, which the
    arm-time warning shows (docs/decisions/0266).

    A curve with at least one measured row is built from its measured rows
    only: its seed rows are dropped, so a curve called measured never has an
    unmeasured point shaping it (docs/decisions/0270). A curve of seed rows
    only is kept as it is, for the fallback chain.
    """
    global _CALIBRATION, _CALIBRATION_PATH, _MEASURED
    if path is not None:
        _CALIBRATION_PATH = path
    points, skipped = read_points_counted(calibration_path())
    points = [pt for pt in points if pt.valve == TASK_VALVE]
    _MEASURED = {(pt.port, pt.liquid) for pt in points if pt.n_pulses > 0}
    _CALIBRATION = to_lookup(
        pt for pt in points
        if pt.n_pulses > 0 or (pt.port, pt.liquid) not in _MEASURED)
    return skipped


def use_prepared_calibration(data: bytes) -> None:
    """Use the armed plan's bytes for all pulse estimates (ADR-0293).

    The exclusive task updates this shared lookup only at fresh Arm, never
    at preview. Keep the legacy seed-only fallback for unmeasured manual
    ports; every measured curve comes from the same reader as preparation.
    """
    global _CALIBRATION, _MEASURED
    measured = measured_curves(data)
    points, _ = points_from_lines(data.decode("utf-8").splitlines())
    seeds = to_lookup(p for p in points if p.n_pulses == 0)
    _CALIBRATION = seeds | measured
    _MEASURED = set(measured)


def calibration_path():
    """The file the calibration table is (re)loaded from: the path last given
    to :func:`reload_calibration`, else the host CSV."""
    return _CALIBRATION_PATH or default_calibration_path()


def _calibration() -> Dict[Tuple[str, str], Dict[int, float]]:
    if _CALIBRATION is None:
        reload_calibration()
    return _CALIBRATION or {}


def has_measured_curve(port: str | int, liquid: str) -> bool:
    """True when the table holds measured rows (``n_pulses`` > 0) for exactly
    this ``(port, liquid)``. Unlike the volume lookup there is no fallback to
    water or the in-code point: a caller that must not size a reward on a
    curve that was never measured asks this first (docs/decisions/0263)."""
    _calibration()
    return (normalize_port(port), normalize_liquid(liquid)) in _MEASURED


def _curve_for(port: str, liquid: str) -> Dict[int, float]:
    """The best matching measured curve for ``(port, liquid)``.

    Fallback chain: requested ``(port, liquid)`` -> ``(port, water)`` -> the
    in-code central bench point, so an un-measured liquid or port degrades
    gracefully instead of erroring.
    """
    cal = _calibration()
    for key in ((port, liquid), (port, "water")):
        curve = cal.get(key)
        if curve:
            return curve
    return dict(_FALLBACK_CURVE)


def _interp(curve: Dict[int, float], x: float) -> float:
    """Volume (uL) at pulse width ``x`` (ms) over a ``{ms: uL}`` curve.

    Exact for a measured width; a single point is treated as proportional (line
    through the origin); multiple points inter/extrapolate linearly. Never
    negative.
    """
    if x in curve:
        return max(0.0, float(curve[x]))
    points = sorted(curve.items())
    if not points:
        return 0.0
    if len(points) == 1:
        ms0, ul0 = points[0]
        return max(0.0, ul0 * x / ms0) if ms0 else 0.0

    if x <= points[0][0]:
        (x0, y0), (x1, y1) = points[0], points[1]
    elif x >= points[-1][0]:
        (x0, y0), (x1, y1) = points[-2], points[-1]
    else:
        (x0, y0), (x1, y1) = points[0], points[-1]
        for i in range(len(points) - 1):
            if points[i][0] <= x <= points[i + 1][0]:
                (x0, y0), (x1, y1) = points[i], points[i + 1]
                break

    if x1 == x0:
        return max(0.0, float(y0))
    vol = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return max(0.0, float(vol))


def reward_volume_ul(dur_ms: float | int | None, *, port: str | int,
                     liquid: str) -> float:
    """Dispensed volume (uL) for one reward pulse of ``dur_ms`` ms at ``port``.

    Uses the measured curve for ``(port, liquid)`` (see :func:`_curve_for` for the
    fallback chain). Returns ``0.0`` for a missing or non-positive duration, and
    never a negative volume. ``port``/``liquid`` are normalized, so an index
    (0/1/2) or a free-typed liquid name is accepted. Both are REQUIRED: a silent
    default once made every caller assume 10% sucrose at the center port
    whatever was actually in the line (docs/decisions/0238).
    """
    if dur_ms is None:
        return 0.0
    try:
        x = float(dur_ms)
    except (TypeError, ValueError):
        return 0.0
    if x <= 0.0:
        return 0.0
    curve = _curve_for(normalize_port(port), normalize_liquid(liquid))
    return _interp(curve, x)


def _inverse_interp(curve: Dict[int, float], target_ul: float) -> float:
    """Pulse width (ms) that :func:`_interp` maps to ``target_ul`` - the inverse
    of the same piecewise-linear curve, so ``_interp(curve, x) == target``.

    A single point inverts the proportional line; several points find the
    segment whose volume range brackets the target (extrapolating along the
    first/last segment outside the measured range). Measured curves increase
    monotonically with pulse width, which is what makes the inverse unique; a
    flat segment (equal volumes) returns its left end.
    """
    points = sorted(curve.items())
    if not points:
        return 0.0
    if len(points) == 1:
        ms0, ul0 = points[0]
        return ms0 * target_ul / ul0 if ul0 else 0.0
    if target_ul <= points[0][1]:
        (x0, y0), (x1, y1) = points[0], points[1]
    elif target_ul >= points[-1][1]:
        (x0, y0), (x1, y1) = points[-2], points[-1]
    else:
        (x0, y0), (x1, y1) = points[0], points[-1]
        for i in range(len(points) - 1):
            if points[i][1] <= target_ul <= points[i + 1][1]:
                (x0, y0), (x1, y1) = points[i], points[i + 1]
                break
    if y1 == y0:
        return float(x0)
    return x0 + (x1 - x0) * (target_ul - y0) / (y1 - y0)


def pulse_ms_for_volume(target_ul: float, *, port: str | int,
                        liquid: str) -> float:
    """Pulse width (ms, un-rounded) that dispenses ``target_ul`` at ``port``.

    The inverse of :func:`reward_volume_ul` over the same measured curve and
    fallback chain, so the two round-trip. Returns ``0.0`` for a non-positive
    target and never a negative width. Callers that need a typeable value apply
    :func:`round_pulse_ms` (docs/decisions/0191). ``port``/``liquid`` are
    required, as for :func:`reward_volume_ul` (docs/decisions/0238).
    """
    try:
        ul = float(target_ul)
    except (TypeError, ValueError):
        return 0.0
    if ul <= 0.0:
        return 0.0
    curve = _curve_for(normalize_port(port), normalize_liquid(liquid))
    return max(0.0, _inverse_interp(curve, ul))


def round_pulse_ms(ms: float, step: int = PULSE_MS_STEP) -> int:
    """``ms`` rounded to the nearest ``step`` (floored at ``step`` so a derived
    width is never 0 ms, which the firmware would treat as no reward)."""
    if step <= 0:
        return max(1, int(round(ms)))
    return max(step, int(round(float(ms) / step)) * step)


@dataclass(frozen=True)
class VolumeWidth:
    """A reward volume as a valve time, for a task about to arm it.

    ``pulse_ms`` is rounded to :data:`PULSE_MS_STEP`, or None when the curve
    gives no time above 0 ms for that volume. ``measured`` is
    :func:`has_measured_curve` for the same port and liquid: False means the
    time came from the water curve or the in-code point."""
    pulse_ms: Optional[int]
    measured: bool


def measured_width(target_ul: float, curve: Dict[int, float]) -> int:
    """Use only the plan's own measured points, never the display cache.
    Preserve the established interpolation and 5 ms rounding (ADR-0289)."""
    if type(target_ul) not in (int, float) or not math.isfinite(target_ul) or target_ul <= 0:
        raise ValueError("The procedure needs a positive reward_ul, not a pulse duration")
    points = sorted(curve.items())
    if not points or any(b[1] <= a[1] for a, b in zip(points, points[1:])):
        raise ValueError("A measured, increasing reward calibration is required")
    width = _inverse_interp(curve, target_ul)
    if not math.isfinite(width) or width <= 0:
        raise ValueError("No positive valve time for this reward")
    return round_pulse_ms(width)


def width_for_volume(target_ul: float, *, port: str | int,
                     liquid: str) -> VolumeWidth:
    """The valve time both task tabs arm for ``target_ul`` (docs/decisions/0264).

    A volume that cannot be sized - no measured curve, or ``pulse_ms`` None -
    is refused by both tabs, with :func:`cannot_size_text` (docs/decisions/
    0270)."""
    measured = has_measured_curve(port, liquid)
    ms = pulse_ms_for_volume(target_ul, port=port, liquid=liquid)
    return VolumeWidth(round_pulse_ms(ms) if ms > 0.0 else None, measured)


def unmeasured_curve_text(port: str | int, liquid: str) -> str:
    """The shared words for a volume whose port and liquid have no measured
    curve (:attr:`VolumeWidth.measured` False)."""
    return (f"reward_calibration.csv has no measured curve for "
            f"{liquid_label(normalize_liquid(liquid))} at the "
            f"{normalize_port(port)} port")


def no_positive_width_text(target_ul: float, port: str | int,
                           liquid: str) -> str:
    """The shared words for a volume the curve turns into no time above 0 ms
    (:attr:`VolumeWidth.pulse_ms` None)."""
    return (f"reward_calibration.csv gives no valve time above 0 ms for "
            f"{float(target_ul):g} uL of "
            f"{liquid_label(normalize_liquid(liquid))} at the "
            f"{normalize_port(port)} port")


def cannot_size_text(width: VolumeWidth, target_ul: float, port: str | int,
                     liquid: str, what: str) -> Optional[str]:
    """The refusal both task tabs show when ``width`` cannot be armed, or None
    when it can (docs/decisions/0270). ``what`` names the reward, e.g.
    ``"reward of rule 'prime'"`` or ``"reward for rat 600"``."""
    if not width.measured:
        return (f"{unmeasured_curve_text(port, liquid)}, so the "
                f"{float(target_ul):g} uL {what} cannot be sized. Check the "
                "port's R2 in Liquids... (Task tab) names the liquid in the "
                "line, or measure that liquid with reward_calibrate.")
    if width.pulse_ms is None:
        return (f"{no_positive_width_text(target_ul, port, liquid)}, so the "
                f"{what} cannot be sized. Check that liquid's rows in "
                "reward_calibration.csv, or measure it again with "
                "reward_calibrate.")
    return None


def format_volume(ul: float) -> str:
    """Human-friendly volume string: uL under 1 mL, else mL."""
    if ul < 1000.0:
        return f"{ul:.0f} \u00b5L"
    return f"{ul / 1000.0:.2f} mL"
