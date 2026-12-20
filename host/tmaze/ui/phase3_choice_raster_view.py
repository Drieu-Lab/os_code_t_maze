"""
phase3_choice_raster_view.py - live Phase 3 trial-by-trial choice raster (Tk panel).

A companion to ``phase3_traces_view`` on the Metrics tab (docs/decisions/0127): a
single matplotlib axis that shows the session TRIAL BY TRIAL, one vertical bar per
completed trial along a trial-number x-axis, so an operator can read the raw
sequence of choices and outcomes at a glance (the rolling rates next to it smooth
that away). It reads the SAME immutable ``Phase3StateSnapshot`` the traces panel
and the trial ribbon do (docs/decisions/0050), through the same pure
``phase3_traces.build_traces`` reduction, so the raster and the rolling-accuracy
line drawn over it can't disagree with the traces panel.

Encoding - the offline progress dashboard's trial-sequence panel, so the two read
alike (docs/decisions/0237, replacing the ADR-0127 colours):
  - bar SIGN = choice side: RIGHT points up (+1), LEFT points down (-1).
  - bar COLOUR = outcome: green = correct, red = incorrect.
  - bar OPACITY = free choice or not: solid (0.9) for a free trial, faded (0.3)
    inside an intervention block or a probe (where "correct" means complied /
    is unrewarded); the block or probe span is also shaded behind the bars.
  - a CUE LANE above/below the bars: a triangle on the side the choice cue
    pointed to (up = RIGHT, down = LEFT), FILLED when the cue switched side from
    the previous trial, HOLLOW when it repeated, grey when there is no usable
    previous trial.
  - non-stem excursion markers ("Excursions" toggle): the same vertical lines as
    the traces panel, from ``metrics_style``; an open gap keeps darkening.
  - a rolling-ACCURACY line (black, as on the dashboard) is overlaid on a twin
    right axis (0-1, with a dashed 0.5 reference), reusing ``build_traces``'
    windowed accuracy - a twin axis (rather than mapping accuracy onto the signed
    bar scale) so the 0-1 accuracy reads honestly and doesn't masquerade as a
    signed measure. Its label names the rolling window.

Long sessions get a trial-window VIEWPORT (a "Width (trials)" zoom + a horizontal
scrollbar + a "Latest" button), follow-unless-panned like the traces panel
(docs/decisions/0116). The viewport, rolling window, probe shading switch and
inspected trial live in a ``TrialAxis`` (docs/decisions/0338). On the Metrics tab
the traces panel owns those controls and hands its axis here with
``axis_controls=False``, so the raster lines up trial for trial under the traces,
uses the same window and probe shading, and a click in either plot inspects the
same trial in both. Built alone it keeps its own controls.

Pull-mode only: pass a ``state_getter`` and the widget self-polls, redrawing when
the published table changes OR when one of its own controls changes.

Module contract (so a tab can register it like any other module):
    widget() -> the Tk widget to place
    apply(info) -> None   no-op (it reads the snapshot, not serial lines)
    close() -> None       cancel the self-poll
"""

from __future__ import annotations

import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Callable, List, Optional

from tmaze.core.phase3.phase3_log import Phase3StateSnapshot
from tmaze.core.phase3.phase3_traces import (
    DEFAULT_MIN_DEN, TraceResult, build_traces)
from tmaze.core.phase3.phase3_stats import (
    DEFAULT_WINDOW, LEFT_LABEL, RIGHT_LABEL)
from tmaze.core.phase3.trial_axis import TrialAxis
from tmaze.ui import metrics_style as ms
from tmaze.ui.trial_ribbon_view import progress_signature

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

# matplotlib is an optional dependency (as in phase3_traces_view.py); guard the
# import so importing this module - and experiment_control.py - never crashes when
# it is absent. The panel then shows a one-line "install matplotlib" note.
try:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    from matplotlib.colors import to_rgba
    _MPL_ERR: Optional[str] = None
except Exception as e:  # pragma: no cover - depends on host environment
    FigureCanvasTkAgg = None  # type: ignore
    Figure = None  # type: ignore
    to_rgba = None  # type: ignore
    _MPL_ERR = f"{type(e).__name__}: {e}"

# Poll cadence: matches the traces panel (a redraw repaints a matplotlib canvas).
POLL_INTERVAL_MS = 250

# Redraw an open non-stem gap this often so its marker darkens (as the traces).
OPEN_GAP_REDRAW_S = 1.0

# Encoding constants: the dashboard's trial-sequence panel (docs/decisions/0237).
_ACC_COLOR = ms.LINE_COLORS["accuracy"]
_BAR_W = 0.8
_CUE_Y = 1.35                   # cue-lane triangles sit just past the bar tips
_CUE_KNOWN = "#444444"
_CUE_UNKNOWN = "#bbbbbb"

_UNSET = object()


class Phase3ChoiceRasterView:
    """Tk widget: a live trial-by-trial choice raster from a Phase3StateSnapshot."""

    def __init__(self, parent: tk.Misc, *,
                 state_getter: Callable[[], Optional[Phase3StateSnapshot]],
                 poll_ms: int = POLL_INTERVAL_MS,
                 text: str = "Trial-by-trial choices",
                 now_fn: Callable[[], datetime] = datetime.now,
                 axis: Optional[TrialAxis] = None,
                 axis_controls: bool = True,
                 canvas_height: Optional[int] = None):
        self._state_getter = state_getter
        # Wall clock for an open non-stem gap's darkness (injectable for tests).
        self._now_fn = now_fn
        self._open_gap = False
        self._last_draw_mono = 0.0
        self._poll_ms = poll_ms
        self._closed = False
        self._job: Optional[str] = None
        self._sig = _UNSET
        self._dirty = True                 # force the first draw
        self._last_state: Optional[Phase3StateSnapshot] = None

        # Trial-window viewport (docs/decisions/0116), rolling window, probe
        # switch and cursor: shared with the traces panel on the Metrics tab
        # (docs/decisions/0338), or private when built alone.
        self._axis = axis if axis is not None else TrialAxis()
        self._axis.subscribe(self._mark_dirty, key="raster")
        self._axis_controls = axis_controls
        self._last_trial = 0
        self._scrollbar: Optional[ttk.Scrollbar] = None

        self._frame = ttk.LabelFrame(parent, text=text)
        tip(self._frame, "phase3.raster")

        if Figure is None:
            ttk.Label(
                self._frame,
                text=("matplotlib is not installed - the choice raster is "
                      f"unavailable.\n({_MPL_ERR})\nInstall it with: "
                      "pip install matplotlib"),
                foreground="#b3261e", justify="left").pack(
                    side=tk.TOP, anchor="w", padx=8, pady=8)
            self._canvas = None
            return

        self._build_controls(self._frame)

        if axis_controls:
            # Horizontal scrollbar + Latest button (the viewport's pan controls),
            # pinned under the canvas (packed BEFORE the canvas so it fills above).
            navbar = ttk.Frame(self._frame)
            navbar.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))
            latest = ttk.Button(navbar, text="Latest", width=7,
                                command=self._snap_latest)
            latest.pack(side=tk.RIGHT, padx=(4, 0))
            tip(latest, "phase3.raster.latest")
            self._scrollbar = ttk.Scrollbar(navbar, orient=tk.HORIZONTAL,
                                            command=self._on_scroll)
            self._scrollbar.pack(side=tk.LEFT, fill=tk.X, expand=True)
            self._scrollbar.set(0.0, 1.0)
            tip(self._scrollbar, "phase3.raster.scroll")

        self._fig = Figure(figsize=(5.2, 6.0), dpi=100)
        self._canvas = FigureCanvasTkAgg(self._fig, master=self._frame)
        widget = self._canvas.get_tk_widget()
        if canvas_height is not None:
            widget.configure(height=canvas_height)
        widget.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=4, pady=(0, 4))
        self._canvas.mpl_connect("button_press_event", self._on_click)
        # The margins are pixel-based, so a new canvas size needs a redraw.
        self._canvas.mpl_connect("resize_event", self._mark_dirty)
        self._schedule_poll()

    # ------------------------------------------------------- module contract
    def widget(self) -> tk.Widget:
        return self._frame

    def apply(self, _info) -> None:
        return None

    def close(self) -> None:
        self._closed = True
        if self._job is not None:
            try:
                self._frame.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    # ------------------------------------------------------------- controls
    def _mark_dirty(self, *_a) -> None:
        """Force the next poll to redraw (a control changed; the snapshot didn't,
        so the change-gate alone would miss it)."""
        self._dirty = True

    def _build_controls(self, parent: tk.Misc) -> None:
        bar = ttk.Frame(parent)
        bar.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)

        if self._axis_controls:
            ttk.Label(bar, text="Window:").pack(side=tk.LEFT, padx=(0, 2))
            self._win_var = tk.StringVar(value=str(self._axis.window_n))
            win = ttk.Spinbox(bar, from_=2, to=200, increment=1, width=5,
                              textvariable=self._win_var)
            win.pack(side=tk.LEFT, padx=(0, 10))
            self._win_var.trace_add("write", lambda *_a: self._axis.set_window(
                self._int_var(self._win_var, DEFAULT_WINDOW)))
            tip(win, "phase3.raster.window")

            # Viewport WIDTH (zoom) in TRIALS: blank/0 = whole session.
            ttk.Label(bar, text="Width (trials):").pack(side=tk.LEFT, padx=(0, 2))
            self._width_var = tk.StringVar(value="")   # blank = whole session
            width = ttk.Spinbox(bar, from_=0, to=2000, increment=10, width=6,
                                textvariable=self._width_var)
            width.pack(side=tk.LEFT, padx=(0, 10))
            self._width_var.trace_add("write", lambda *_a: self._axis.set_width(
                self._parse_width()))
            tip(width, "phase3.raster.width")

        self._show_acc = tk.BooleanVar(value=True)
        acc = ttk.Checkbutton(bar, text="Rolling accuracy",
                              variable=self._show_acc, command=self._mark_dirty)
        acc.pack(side=tk.LEFT, padx=(0, 4))
        tip(acc, "phase3.raster.accuracy")

        self._show_cue = tk.BooleanVar(value=True)
        cue = ttk.Checkbutton(bar, text="Cue lane", variable=self._show_cue,
                              command=self._mark_dirty)
        cue.pack(side=tk.LEFT, padx=(0, 4))
        tip(cue, "phase3.raster.cue")

        self._show_ns = tk.BooleanVar(value=True)
        ns = ttk.Checkbutton(bar, text="Excursions", variable=self._show_ns,
                             command=self._mark_dirty)
        ns.pack(side=tk.LEFT, padx=(0, 4))
        tip(ns, "phase3.traces.excursions")

    def _int_var(self, var: tk.StringVar, default: int) -> int:
        try:
            return int(float(var.get()))
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------ self-poll
    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            state = self._state_getter()
            # The shared ribbon signature ignores excursions (docs/decisions/
            # 0236), so a non-stem trip needs its own term to trigger a redraw.
            sig = (progress_signature(state),
                   len(state.excursions) if state is not None else 0)
            if (self._open_gap and self._show_ns.get()
                    and time.monotonic() - self._last_draw_mono >= OPEN_GAP_REDRAW_S):
                self._dirty = True
            if sig != self._sig or self._dirty:
                self._sig = sig
                self._dirty = False
                self._last_state = state
                self._last_draw_mono = time.monotonic()
                self._redraw(state)
        except tk.TclError:
            return
        try:
            self._job = self._frame.after(self._poll_ms, self._schedule_poll)
        except tk.TclError:
            self._job = None

    # ---------------------------------------------------------------- draw
    def _redraw(self, state: Optional[Phase3StateSnapshot]) -> None:
        if self._canvas is None:
            return
        res = build_traces(state, window_n=self._axis.window_n,
                           min_den=DEFAULT_MIN_DEN)
        gaps = res.nonstem_gaps if self._show_ns.get() else []
        self._open_gap = any(g.open for g in res.nonstem_gaps)
        self._last_trial = res.trial[-1] if res.trial else 0

        self._fig.clear()
        if len(res) == 0 and not gaps:
            self._axis.report_extent("raster", 0.0)
            if self._scrollbar is not None:
                self._scrollbar.set(0.0, 1.0)
            self._fig.text(0.5, 0.5,
                           "No completed trials yet." if state is not None
                           else "Not armed.",
                           ha="center", va="center", color="#888888")
            self._canvas.draw_idle()
            return

        ax = self._fig.subplots(1, 1)
        # Extent covers an open non-stem gap past the last completed trial; the
        # same convention as the traces (last trial + 0.5).
        self._axis.report_extent("raster", max(
            [0.0] + [float(t) for t in res.trial[-1:]]
            + [g.trial - 0.5 for g in gaps]) + 0.5)

        self._shade(ax, res)
        now = self._now_fn()
        for g in gaps:
            ax.axvline(g.trial - 0.5, color=ms.nonstem_color(g, now),
                       lw=ms.nonstem_width(g.n), zorder=1.5)
        self._draw_bars(ax, res)
        if self._show_cue.get():
            self._draw_cue_lane(ax, res)
        self._decorate(ax)
        if self._axis.cursor is not None:
            ax.axvline(self._axis.cursor, color=ms.CURSOR_COLOR, lw=1.0,
                       ls="--", zorder=4)
        if self._show_acc.get():
            self._draw_accuracy(ax, res)

        self._apply_viewport(ax)
        bottom, top = ms.vertical_margins(self._fig)
        self._fig.subplots_adjust(left=ms.PLOT_LEFT, right=ms.PLOT_RIGHT,
                                  top=top, bottom=bottom)
        self._canvas.draw_idle()

    def _shade(self, ax, res: TraceResult) -> None:
        """Shade intervention blocks (by kind) and probe runs behind the bars, as
        the dashboard's trial-sequence panel does; probe runs follow the shared
        Probe switch (docs/decisions/0338)."""
        for span in res.blocks:
            r, g, b = ms.BLOCK_KIND_RGB.get(span.kind, ms.BLOCK_KIND_RGB[""])
            ax.axvspan(span.start_trial - 0.5, span.end_trial + 0.5,
                       color=ms.rgb(r, g, b, ms.SPAN_ALPHA), lw=0, zorder=0)
        if not self._axis.show_probe:
            return
        for span in res.probe_blocks:
            ax.axvspan(span.start_trial - 0.5, span.end_trial + 0.5,
                       color=ms.rgb(*ms.PROBE_RGB, ms.SPAN_ALPHA), lw=0, zorder=0)

    def _draw_bars(self, ax, res: TraceResult) -> None:
        """One vertical bar per completed trial: up = RIGHT, down = LEFT, green =
        correct, red = incorrect, faded inside a block or probe. Batched into a
        single ``bar`` call with per-bar colours (baked-in alpha) so a long
        session still draws cheaply."""
        xs: List[int] = []
        heights: List[float] = []
        faces = []
        for i, trial in enumerate(res.trial):
            side = res.choice[i]
            if side not in (LEFT_LABEL, RIGHT_LABEL):
                continue                    # unusable side -> nothing to point
            base = ms.CORRECT_COLOR if res.correct[i] else ms.INCORRECT_COLOR
            alpha = ms.FREE_ALPHA if res.oob[i] else ms.CONSTRAINED_ALPHA
            xs.append(trial)
            heights.append(1.0 if side == RIGHT_LABEL else -1.0)
            faces.append(to_rgba(base, alpha))
        if xs:
            ax.bar(xs, heights, width=_BAR_W, color=faces, lw=0, zorder=2)

    def _draw_cue_lane(self, ax, res: TraceResult) -> None:
        """A triangle per trial on the side the cue pointed to: filled = the cue
        switched side from the previous trial, hollow = repeated, grey = no usable
        previous trial."""
        groups: dict = {}
        for i, trial in enumerate(res.trial):
            side = res.cue_side[i]
            if side not in (LEFT_LABEL, RIGHT_LABEL):
                continue
            sw = res.cue_switched[i]
            key = (side, sw is True, sw is None)
            groups.setdefault(key, []).append(trial)
        for (side, filled, unknown), xs in groups.items():
            color = _CUE_UNKNOWN if unknown else _CUE_KNOWN
            y = _CUE_Y if side == RIGHT_LABEL else -_CUE_Y
            ax.scatter(xs, [y] * len(xs), s=22, lw=1.0,
                       marker="^" if side == RIGHT_LABEL else "v",
                       facecolors=color if filled else "none",
                       edgecolors=color, zorder=3)

    def _decorate(self, ax) -> None:
        ax.axhline(0.0, color="#999999", lw=0.8, alpha=0.7)
        ax.set_ylim(-1.6, 1.6)
        ax.set_yticks([-1.0, 1.0])
        ax.set_yticklabels(["LEFT", "RIGHT"], fontsize=7)
        ax.set_ylabel("choice", fontsize=8)
        ax.set_xlabel("trial", fontsize=8)
        ax.tick_params(axis="both", labelsize=7)
        ax.grid(True, axis="y", alpha=0.15)

    def _draw_accuracy(self, ax, res: TraceResult) -> None:
        """Overlay the rolling accuracy (0-1) on a twin right axis, with a dashed
        0.5 reference. Its own axis keeps the 0-1 rate honest rather than mapping
        it onto the signed bar scale (docs/decisions/0127)."""
        xs: List[int] = []
        ys: List[float] = []
        for i, trial in enumerate(res.trial):
            a = res.accuracy[i]
            if a is not None:
                xs.append(trial)
                ys.append(a)
        ax2 = ax.twinx()
        ax2.set_ylim(0, 1)
        ax2.axhline(0.5, color="#999999", lw=0.8, ls=":", alpha=0.7)
        if xs:
            ax2.plot(xs, ys, color=_ACC_COLOR, lw=1.6, label="rolling accuracy",
                     zorder=3)
        ax2.set_ylabel(f"rolling accuracy\nlast {res.window_n} trials",
                       fontsize=8, color=_ACC_COLOR)
        ax2.tick_params(axis="y", labelsize=7, labelcolor=_ACC_COLOR)
        # The twin shares x with the base axis, so the viewport (set on ``ax``)
        # governs both.

    # --------------------------------------------------------- viewport (x)
    def _parse_width(self) -> Optional[float]:
        """The width-control value in TRIALS, or None for whole-session
        (blank / 0 / unparseable = fully zoomed out)."""
        raw = self._width_var.get().strip()
        if not raw:
            return None
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None
        return v if v > 0.0 else None

    def _apply_viewport(self, ax) -> None:
        """Drive the x-axis from the trial axis and size the scrollbar thumb.
        Never re-autoscales x, so a manual zoom/pan survives the live redraws.
        The limits are the traces panel's, so the two line up trial for trial."""
        xlo, xhi, lo, hi = self._axis.limits()
        ax.set_xlim(xlo, xhi)
        if self._scrollbar is not None:
            try:
                self._scrollbar.set(lo, hi)
            except tk.TclError:
                pass

    def _on_scroll(self, *args) -> None:
        """ttk.Scrollbar command: pan the viewport. Panning turns follow off
        (follow-unless-panned); Latest turns it back on."""
        self._axis.scroll(*args)

    def _snap_latest(self) -> None:
        """Latest button: re-pin the viewport to the live edge and resume
        auto-following the newest trials."""
        self._axis.snap_latest()

    def _on_click(self, event) -> None:
        """Left click on the raster: inspect the nearest trial in every Metrics
        plot, or clear the cursor when that trial is already inspected."""
        if getattr(event, "button", None) != 1 or event.inaxes is None:
            return
        self._axis.click_trial(event.xdata, self._last_trial)
