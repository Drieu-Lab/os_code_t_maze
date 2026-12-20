"""
trial_axis.py - the Metrics tab's one shared trial axis (pure core).

The Metrics tab stacks the session traces above the trial-by-trial choice raster.
Both read ONE ``TrialAxis`` so a trial sits at the same x in every plot: one
viewport width (zoom), one left edge (pan), one follow-latest flag, one rolling
window, one probe-shading switch and one inspected trial (the cursor). Each view
reports its data extent; the axis spans the largest, so a reference session or an
open non-stem gap shifts both plots together. Listeners are told whenever the
shared view changes, and each Tk view redraws on its next poll.

``trial_readout`` turns one trial of a ``TraceResult`` into the cursor's plain
line of facts. It reports what was measured at that trial and never links one
change to another: coincident changes are not evidence of a cause.

The x convention is the traces panel's: trial ``n`` is centred on ``n`` and the
extent is the last trial + 0.5. See docs/decisions/0338 (shared axis, cursor) and
0116 (the follow-unless-zoomed viewport, ``compute_viewport``). Pure stdlib;
headless tests: python -m unittest test_trial_axis.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from tmaze.core.phase3.phase3_stats import DEFAULT_WINDOW, _parse_iso
from tmaze.core.phase3.phase3_traces import TraceResult
from tmaze.core.phase3.trace_viewport import compute_viewport


class TrialAxis:
    """Shared viewport, rolling window, probe switch and cursor for the Metrics
    plots. Runs on the Tk thread; listeners are plain callables."""

    def __init__(self, window_n: int = DEFAULT_WINDOW) -> None:
        self.width: Optional[float] = None      # None = whole session
        self.start = 0.0
        self.follow = True
        self.window_n = max(2, int(window_n))
        self.show_probe = True
        self.cursor: Optional[int] = None
        self._extents: Dict[str, float] = {}
        self._listeners: List[Tuple[Optional[str], Callable[[], None]]] = []

    # ------------------------------------------------------------ listeners
    def subscribe(self, fn: Callable[[], None], key: Optional[str] = None) -> None:
        """Call ``fn`` when the shared view changes. ``key`` names the view, so
        its own extent report does not trigger a second redraw of itself."""
        self._listeners.append((key, fn))

    def _notify(self, skip: Optional[str] = None) -> None:
        for key, fn in list(self._listeners):
            if skip is None or key != skip:
                fn()

    # --------------------------------------------------------------- extent
    @property
    def total(self) -> float:
        return max(self._extents.values(), default=0.0)

    def report_extent(self, key: str, extent: float) -> None:
        """Record one view's data extent; the others redraw if the span grew or
        shrank, so both plots keep the same limits."""
        before = self.total
        self._extents[key] = max(0.0, float(extent))
        if self.total != before:
            self._notify(skip=key)

    def limits(self) -> Tuple[float, float, float, float]:
        """``(xlo, xhi, scroll_lo, scroll_hi)`` for the current intent. While
        following, the resolved left edge is kept so a later pan starts there."""
        xlo, xhi, lo, hi = compute_viewport(self.total, self.width, self.start,
                                            self.follow)
        if self.follow:
            self.start = xlo
        return xlo, xhi, lo, hi

    # ------------------------------------------------------------- controls
    def set_width(self, width: Optional[float]) -> None:
        width = width if width is not None and width > 0.0 else None
        if width != self.width:
            self.width = width
            self._notify()

    def set_window(self, window_n: int) -> None:
        window_n = max(2, int(window_n))
        if window_n != self.window_n:
            self.window_n = window_n
            self._notify()

    def set_show_probe(self, shown: bool) -> None:
        shown = bool(shown)
        if shown != self.show_probe:
            self.show_probe = shown
            self._notify()

    def scroll(self, *args) -> bool:
        """A ``ttk.Scrollbar`` command (``moveto`` fraction or ``scroll`` step).
        Panning is a manual take-over, so it stops following; whole-session
        views have nothing to pan. True when the view moved."""
        total = self.total
        if self.width is None or total <= 0.0 or not args:
            return False
        how = args[0]
        if how == "moveto" and len(args) >= 2:
            try:
                start = float(args[1]) * total
            except (TypeError, ValueError):
                return False
        elif how == "scroll" and len(args) >= 3:
            try:
                number = float(args[1])
            except (TypeError, ValueError):
                return False
            step = self.width if args[2] == "pages" else max(1.0, self.width * 0.1)
            start = self.start + number * step
        else:
            return False
        self.start = min(max(0.0, start), max(0.0, total - self.width))
        self.follow = False
        self._notify()
        return True

    def snap_latest(self) -> None:
        self.follow = True
        self._notify()

    # --------------------------------------------------------------- cursor
    def set_cursor(self, trial: Optional[int], skip: Optional[str] = None) -> None:
        """Inspect ``trial`` (None clears). ``skip`` names a view that is
        already redrawing with the new cursor."""
        trial = int(trial) if trial is not None else None
        if trial != self.cursor:
            self.cursor = trial
            self._notify(skip=skip)

    def click_trial(self, x: Optional[float], last_trial: int) -> None:
        """A click at axis position ``x``: inspect the nearest trial, or clear
        the cursor when that trial is already inspected. Clicks outside the
        recorded trials are ignored."""
        if x is None:
            return
        trial = int(round(float(x)))
        if trial < 1 or trial > last_trial:
            return
        self.set_cursor(None if trial == self.cursor else trial)


# ------------------------------------------------------------------ readout
def _rate(value: Optional[float]) -> str:
    return "-" if value is None else f"{value:.2f}"


def _clock(iso: str) -> str:
    stamp = _parse_iso(iso)
    return stamp.strftime("%H:%M:%S") if stamp is not None else ""


def window_text(res: TraceResult) -> str:
    """The rolling windows behind every rate on the Metrics plots."""
    text = f"Rates: rolling over the last {res.window_n} completed trials"
    if res.iti_window_n != res.window_n:
        text += f"; ITI median over the last {res.iti_window_n}"
    return text + "."


def trial_readout(res: TraceResult, trial: Optional[int]) -> str:
    """One line of facts about ``trial`` in ``res``, or "" when it is not a
    completed trial. Rates name their window; nothing is said about causes."""
    if trial is None or trial not in res.trial:
        return ""
    i = res.trial.index(trial)
    parts = [f"Trial {trial}"]
    cue = res.cue_side[i] if i < len(res.cue_side) else None
    if cue:
        switched = res.cue_switched[i] if i < len(res.cue_switched) else None
        note = {True: " (cue switched)", False: " (cue repeated)"}.get(switched, "")
        parts.append(f"cue {cue}{note}")
    choice = res.choice[i] if i < len(res.choice) else None
    outcome = "correct" if res.correct[i] else "incorrect"
    parts.append(f"chose {choice}, {outcome}" if choice else outcome)
    if res.probe[i]:
        parts.append("probe trial (unrewarded)")
    else:
        kind = next((s.kind for s in res.blocks
                     if s.start_trial <= trial <= s.end_trial), None)
        if kind is not None:
            parts.append(f"{kind.replace('_', ' ') or 'intervention'} block")
    parts.append(f"accuracy {_rate(res.accuracy[i])} (HIGH {_rate(res.high_acc[i])},"
                 f" LOW {_rate(res.low_acc[i])})")
    parts.append(f"P(left) {_rate(res.side_bias_left[i])}")
    parts.append(f"alternation {_rate(res.alt_rate[i])}")
    parts.append(f"cue switch (schedule) {_rate(res.cue_switch_rate[i])}")
    iti = res.iti_med_s[i]
    parts.append("ITI median -" if iti is None else f"ITI median {iti:.1f} s")
    gap = next((g for g in res.nonstem_gaps if g.trial == trial), None)
    if gap is not None:
        when = _clock(gap.first_iso)
        text = (f"{gap.n} non-stem trip{'s' if gap.n != 1 else ''} before it "
                f"({gap.n_left} L, {gap.n_right} R)")
        if when:
            text += f" from {when}"
        if gap.detour_s is not None:
            text += f", {gap.detour_s:.0f} s before its start"
        parts.append(text)
    window = f"rates over the last {res.window_n} trials"
    if res.iti_window_n != res.window_n:
        window += f", ITI over the last {res.iti_window_n}"
    parts.append(window)
    return " \u00b7 ".join(parts)
