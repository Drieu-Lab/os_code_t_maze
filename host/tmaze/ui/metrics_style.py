"""
metrics_style.py - shared colours and excursion-marker rules for the Metrics tab.

Both Metrics-tab panels (``phase3_traces_view`` and ``phase3_choice_raster_view``)
take their colours and their non-stem excursion markers from here, copied from
the offline progress dashboard (``drieu_lab_analysis`` ``progress_dashboard.py``)
so the live tab and the dashboard read alike (docs/decisions/0237). A non-stem
excursion is a trip up a side arm without going up the stem (see
docs/glossary.md, "Excursion event").

No Tk or matplotlib imports: colours are matplotlib-ready ``(r, g, b[, a])``
tuples in 0-1, and the marker rules are plain functions, so this is testable
headlessly (``python -m unittest test_metrics_style``).
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Tuple

from tmaze.core.phase3.phase3_stats import _parse_iso
from tmaze.core.phase3.phase3_traces import NonstemGap

Color = Tuple[float, ...]


def rgb(r: int, g: int, b: int, alpha: Optional[float] = None) -> Color:
    """A 0-255 RGB triple as a matplotlib colour tuple, with optional alpha."""
    base = (r / 255.0, g / 255.0, b / 255.0)
    return base if alpha is None else base + (float(alpha),)


# Intervention block shading by kind; an unlabelled block is a legacy side-bias
# block (the only kind before alternation blocks existed).
BLOCK_KIND_RGB = {
    "side_bias": (229, 115, 115),
    "alternation": (148, 103, 189),
    "": (229, 115, 115),
}
PROBE_RGB = (46, 160, 44)
# One opacity for block and probe spans in every Metrics plot, so a probe run
# reads the same in the traces and the raster (docs/decisions/0338).
SPAN_ALPHA = 0.13
# Shared horizontal margins (figure fractions): the stacked plots are the same
# width, so equal margins put each trial at the same x (docs/decisions/0338).
PLOT_LEFT = 0.08
PLOT_RIGHT = 0.92
# The inspected-trial cursor drawn through every plot.
CURSOR_COLOR = "#1f2328"
# Room under the bottom axis for the trial numbers and above the top one, in
# pixels, so a short canvas does not clip them.
BOTTOM_PX = 34
TOP_PX = 8


def vertical_margins(fig) -> Tuple[float, float]:
    """``(bottom, top)`` figure fractions leaving ``BOTTOM_PX`` / ``TOP_PX``."""
    height = max(1.0, fig.get_figheight() * fig.dpi)
    bottom = min(0.35, BOTTOM_PX / height)
    top = max(bottom + 0.1, 1.0 - TOP_PX / height)
    return bottom, top

# Trace line colours (the dashboard's COLORS table).
LINE_COLORS = {
    "accuracy": "black",
    "high_acc": "#1f77b4",
    "low_acc": "#ff7f0e",
    "switch_rate": "#9467bd",
    "alt_rate": "#6a3d9a",
    "side_bias_left": "#d62728",
    "cue_switch_rate": "#8c564b",
    "lose_switch": "#17becf",
    "win_switch": "#2ca02c",
    "nonstem_cum": "black",
    "nonstem_cum_left": rgb(31, 119, 180),
    "nonstem_cum_right": rgb(255, 127, 14),
}

# Choice raster: green correct / red incorrect; faded inside a block or probe.
CORRECT_COLOR = "#2ca02c"
INCORRECT_COLOR = "#d62728"
FREE_ALPHA = 0.9
CONSTRAINED_ALPHA = 0.3

# Non-stem markers: side colour (LEFT blue / RIGHT orange like the HIGH = left /
# LOW = right cue lines; magenta = both arms in one gap), darker the longer the
# rat took to start the next trial (full at NONSTEM_FULL_S), wider with more trips.
NONSTEM_RGB = {
    "LEFT": (31, 119, 180),
    "RIGHT": (255, 127, 14),
    "BOTH": (227, 119, 194),
    "": (120, 120, 120),
}
NONSTEM_FULL_S = 120.0
NONSTEM_UNKNOWN_ALPHA = 0.6
# The dashboard's widths are plotly pixels; matplotlib line widths are points.
_PX_TO_PT = 0.75


def nonstem_alpha(detour_s: Optional[float]) -> float:
    """Marker opacity: 0.35 at no delay up to 1.0 at ``NONSTEM_FULL_S`` or more;
    0.6 when the delay is unknown."""
    if detour_s is None:
        return NONSTEM_UNKNOWN_ALPHA
    return 0.35 + 0.65 * min(max(detour_s, 0.0) / NONSTEM_FULL_S, 1.0)


def nonstem_width(n: int) -> float:
    """Marker line width in points: 2 px for one trip, +1 px per extra trip up to
    5 px (the dashboard's ``2 + min(n - 1, 3)``)."""
    return (2 + min(max(n, 1) - 1, 3)) * _PX_TO_PT


def gap_detour_s(gap: NonstemGap, now: datetime) -> Optional[float]:
    """Seconds of delay that set a gap's darkness. A closed gap uses its recorded
    detour (first trip to the trial's start). An OPEN gap (trips after the last
    trial of a running session) uses first trip to ``now``, so its marker darkens
    while the rat stays away. Handles stamps with or without a UTC offset."""
    if not gap.open:
        return gap.detour_s
    first = _parse_iso(gap.first_iso)
    if first is None:
        return None
    if first.tzinfo is not None and now.tzinfo is None:
        now = now.astimezone()
    elif first.tzinfo is None and now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    s = (now - first).total_seconds()
    return s if s >= 0 else None


def nonstem_color(gap: NonstemGap, now: datetime) -> Color:
    """The gap's marker colour, side hue at its delay-based opacity."""
    r, g, b = NONSTEM_RGB.get(gap.side, NONSTEM_RGB[""])
    return rgb(r, g, b, nonstem_alpha(gap_detour_s(gap, now)))
