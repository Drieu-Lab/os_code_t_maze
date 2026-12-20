"""
phase3_traces_view.py - live Phase 3 within-session metric traces as a Tk panel.

A thin Tk shell around the pure ``phase3_traces.build_traces`` core: a stack of
matplotlib subplots that plot how the session's behavioural measures move from
trial to trial (x = trial number, as in the offline progress dashboard it
mirrors; docs/decisions/0237), so an operator can watch a rat drift toward disengagement (its
rolling inter-trial interval climbing) or a strategy emerge during a run instead
of only reading the latest scalar in the text panel (docs/decisions/0114). It is
the plotted twin of the behavior readout (``behavior_view`` / ``phase3_stats``)
and reads the SAME immutable ``Phase3StateSnapshot`` the trial ribbon does
(docs/decisions/0050).

Pull-mode only: pass a ``state_getter`` and the widget self-polls every
``poll_ms``, redrawing when the published table changes OR when one of its own
controls changes (the snapshot is unchanged then, so the change-gate alone would
miss it).

Controls (the configurable aspects):
  - disengaged-gap line (s): the horizontal ITI threshold; default 45 s, matching
    ``analysis/mode_label.ModeThresholds.disengaged_gap_s``.
  - window (trials): the rolling-window size fed to ``build_traces`` for the rate
    series (accuracy / strategy / bias).
  - ITI window (trials): a SEPARATE rolling-window size for the ITI median, so
    the engagement signal can be smoothed over a shorter span than the rates
    (blank = follow the main window).
  - width (trials) + scrollbar + Latest: a zoomable/scrollable VIEWPORT over
    the shared x-axis (docs/decisions/0116). Width sets the visible window size
    (blank/0 = whole session); the scrollbar pans it; Latest re-pins to the live
    edge. Panning turns OFF auto-follow (follow-unless-zoomed) so the plot stops
    chasing new trials while you inspect an earlier stretch; the viewport arith-
    metic is the pure ``trace_viewport.compute_viewport``. View-only.
  - a two-level show/hide toggle matrix (one row per subplot): the SUBPLOT
    toggle (ITI / accuracy / strategy / alternation / non-stem / bias) drops the
    whole subplot so the
    rest gain height; the per-SERIES toggles beside it hide an individual trace
    within a subplot (and its faded reference line), and that trace also drops
    out of the subplot's legend. Every subplot carries a legend naming its
    visible traces.
  - intervention-block highlight (docs/decisions/0118): each corrective block is
    shaded behind the traces, colour-coded by KIND (debias side-bias / alternation;
    unrewarded probe keeps its teal) with a small colour key on the top subplot.
    The "In-block" toggle overlays the animal's RESPONSE during each block -
    cumulative compliance with the forced arm (on Accuracy) and in-block P(left)
    (on Strategy), one segment per block in the block's colour. The free-choice
    lines still gap over a block by design (those measure uncoerced choice); a
    reference session's blocks are hatched to read as "past".
  - non-stem excursion markers (docs/decisions/0237; "Excursions" toggle): a
    vertical line through every subplot in the gap before the trial the trips
    were credited to - side colour, darker the longer the rat took to start that
    trial, wider with more trips. Trips since the last trial of a running
    session form an OPEN gap whose line keeps darkening (redrawn about once a
    second). The scheduler's alt rate on the Bias subplot is shown only while
    the alternation detector runs; the Alternation subplot's alt rate is
    computed from the trials and is always available.
  - reference (ghost) overlay (docs/decisions/0117): pick a PAST session of the
    same rat and its traces are drawn behind the live ones as faded dashed lines,
    so a run can be compared against an earlier one. The dropdown lists the rat's
    recorded sessions (needs an ``animal_getter``); "None" turns the ghost off. A
    caption flags any run-config differences (cue mapping, generator, tones,
    return-cue, probe) between the reference and the current session. The
    reference is read from disk ONCE on selection (off the poll hot path) and its
    traces are cached, rebuilt only when the window sizes change.
  - shared trial axis (docs/decisions/0338): the viewport, rolling window and
    probe switch live in a ``TrialAxis`` that the Metrics tab also hands to the
    choice raster, so a trial sits at the same x in both. Clicking a plot
    inspects that trial: a cursor line through every plot and a line of facts
    under them (clicking it again, or Clear, removes it). Until then that line
    names the rolling windows.
  - Plot options: shows or hides the Show grid and the Reference row together;
    hiding them changes nothing that is drawn.

Module contract (so the Rig view / a tab can register it like any other module):
    widget() -> the Tk widget to place
    apply(info) -> None   no-op (it reads the snapshot, not serial lines)
    close() -> None       cancel the self-poll
"""

from __future__ import annotations

import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Callable, List, Optional, Tuple

from tmaze.core.phase3.phase3_log import Phase3StateSnapshot
from tmaze.core.phase3.phase3_traces import (
    DEFAULT_DISENGAGED_GAP_S, DEFAULT_MIN_DEN, TraceResult, build_traces)
from tmaze.core.phase3.phase3_stats import DEFAULT_WINDOW
from tmaze.core.phase3.trial_axis import TrialAxis, trial_readout, window_text
from tmaze.core.phase3.phase3_log_reader import (
    SessionConfig, SessionRef, describe_config_mismatch, discover_sessions,
    session_config_from_snapshot, snapshot_from_csv)
from tmaze.ui import metrics_style as ms
from tmaze.ui.trial_ribbon_view import progress_signature

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

# matplotlib is an optional dependency (as in records_manager.py); guard the
# import so importing this module - and experiment_control.py - never crashes
# when it is absent. The panel then shows a one-line "install matplotlib" note.
try:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import Patch
    _MPL_ERR: Optional[str] = None
except Exception as e:  # pragma: no cover - depends on host environment
    FigureCanvasTkAgg = None  # type: ignore
    Figure = None  # type: ignore
    Patch = None  # type: ignore
    _MPL_ERR = f"{type(e).__name__}: {e}"

# Poll cadence: a touch slower than the ribbon's 100 ms since a redraw repaints a
# matplotlib canvas; still well within a trial, and gated so a steady session
# doesn't churn.
POLL_INTERVAL_MS = 250

# While a non-stem gap is still open its marker darkens with time, so redraw at
# least this often even though the snapshot hasn't changed.
OPEN_GAP_REDRAW_S = 1.0

# INTERVENTION block shading + in-block response-line colours, keyed by block
# KIND so the operator can tell a debias (side-bias) block from an alternation
# block at a glance (docs/decisions/0118). The hues are the offline dashboard's
# (docs/decisions/0237); probe blocks keep their own green (``_PROBE_SHADE``).
_BLOCK_KIND_COLORS = {k: ms.rgb(*v) for k, v in ms.BLOCK_KIND_RGB.items()}
_BLOCK_KIND_LABELS = {
    "side_bias": "debias (side-bias)",
    "alternation": "alternation",
    "": "intervention",
}
_PROBE_SHADE = ms.rgb(*ms.PROBE_RGB)

_UNSET = object()

# The subplot groups, in top-to-bottom order: (key, checkbox label).
_GROUPS: Tuple[Tuple[str, str], ...] = (
    ("iti", "ITI"),
    ("accuracy", "Accuracy"),
    ("strategy", "Strategy"),
    ("alternation", "Alternation"),
    ("nonstem", "Non-stem"),
    ("bias", "Bias"),
)

# The plotted line series per subplot key: (TraceResult attr, colour, linewidth,
# legend label, line style). Kept as ONE table so the live lines and the faded
# reference (ghost) lines are drawn from the same definition and can't drift
# apart; the per-subplot decorations (threshold lines, y-limits, legend, probe
# markers) stay in _decorate. See docs/decisions/0114 (series) / 0117 (ghost) /
# 0237 (dashboard colours, alternation + non-stem subplots).
_C = ms.LINE_COLORS
_SERIES: dict = {
    "iti": (("iti_med_s", "#1f77b4", 1.6, "ITI median", "-"),),
    "accuracy": (("accuracy", _C["accuracy"], 2.0, "all", "-"),
                 ("high_acc", _C["high_acc"], 1.2, "HIGH cue", "--"),
                 ("low_acc", _C["low_acc"], 1.2, "LOW cue", "--")),
    "strategy": (("side_bias_left", _C["side_bias_left"], 1.4, "P(left)", "-"),
                 ("switch_rate", _C["switch_rate"], 1.4, "switch", "-"),
                 ("win_stay", "#bcbd22", 1.0, "win-stay", "-"),
                 ("lose_shift", "#e377c2", 1.0, "lose-shift", "-"),
                 ("cue_follow", "#7f7f7f", 1.0, "cue-follow", "-")),
    "alternation": (("alt_rate", _C["alt_rate"], 1.8, "alt rate", "-"),
                    ("lose_switch", _C["lose_switch"], 1.2, "lose-switch", "-"),
                    ("win_switch", _C["win_switch"], 1.2, "win-switch", "-"),
                    ("cue_switch_rate", _C["cue_switch_rate"], 1.0,
                     "cue-switch (schedule)", "-")),
    "nonstem": (("nonstem_cum", _C["nonstem_cum"], 1.6, "all", "-"),
                ("nonstem_cum_left", _C["nonstem_cum_left"], 1.2, "left", "--"),
                ("nonstem_cum_right", _C["nonstem_cum_right"], 1.2, "right", "--")),
    "bias": (("dir_bias", "#111111", 1.6, "dir bias", "-"),
             ("sched_alt_rate", "#ff7f0e", 1.0, "sched alt rate", "-")),
}
# Counts drawn as steps (they only change at a trial), like the dashboard.
_STEP_GROUPS = ("nonstem",)
# Only meaningful while the alternation detector runs (otherwise always blank).
_DETECTOR_ONLY = {("bias", "sched_alt_rate")}


class Phase3TracesView:
    """Tk widget: stacked live trace subplots drawn from a Phase3StateSnapshot."""

    def __init__(self, parent: tk.Misc, *,
                 state_getter: Callable[[], Optional[Phase3StateSnapshot]],
                 animal_getter: Optional[Callable[[], str]] = None,
                 poll_ms: int = POLL_INTERVAL_MS,
                 text: str = "Session metric traces",
                 now_fn: Callable[[], datetime] = datetime.now,
                 axis: Optional[TrialAxis] = None,
                 canvas_height: Optional[int] = None):
        self._state_getter = state_getter
        # Wall clock for an open non-stem gap's darkness (injectable for tests).
        self._now_fn = now_fn
        self._open_gap = False
        self._last_draw_mono = 0.0
        self._alt_on = False               # the alternation detector is enabled
        # Optional: the current rat id, used to list its past sessions for the
        # reference (ghost) overlay. Without it the reference control is hidden.
        self._animal_getter = animal_getter
        self._poll_ms = poll_ms
        self._closed = False
        self._job: Optional[str] = None
        self._sig = _UNSET
        self._dirty = True                 # force the first draw
        self._last_state: Optional[Phase3StateSnapshot] = None

        # Reference (ghost) overlay state (docs/decisions/0117). The chosen past
        # session is read + reconstructed ONCE on selection; its build_traces
        # result is cached and rebuilt only when the window sizes change.
        self._refs: List[SessionRef] = []
        self._ref_snapshot: Optional[Phase3StateSnapshot] = None
        self._ref_config: Optional[SessionConfig] = None
        self._ref_selected: Optional[SessionRef] = None
        self._ref_traces: Optional[TraceResult] = None
        self._ref_cache_key: Optional[Tuple[int, Optional[int]]] = None

        # Interactive viewport (docs/decisions/0116) in trials, plus the rolling
        # window, probe switch and cursor, held by a TrialAxis that the Metrics
        # tab shares with the choice raster (docs/decisions/0338).
        self._axis = axis if axis is not None else TrialAxis()
        self._axis.subscribe(self._mark_dirty, key="traces")
        self._last_trial = 0
        self._scrollbar: Optional[ttk.Scrollbar] = None
        self._readout_var = tk.StringVar(master=parent, value="")

        self._frame = ttk.LabelFrame(parent, text=text)
        tip(self._frame, "phase3.traces")

        if Figure is None:
            ttk.Label(
                self._frame,
                text=("matplotlib is not installed - the trace panel is "
                      f"unavailable.\n({_MPL_ERR})\nInstall it with: "
                      "pip install matplotlib"),
                foreground="#b3261e", justify="left").pack(
                    side=tk.TOP, anchor="w", padx=8, pady=8)
            self._canvas = None
            return

        self._build_controls(self._frame)
        # The Show grid and Reference row, shown or hidden together by the
        # Plot options toggle (docs/decisions/0338).
        self._options = ttk.Frame(self._frame)
        self._options.pack(side=tk.TOP, fill=tk.X)
        self._build_toggle_grid(self._options)
        self._build_reference_bar(self._options)

        # Horizontal scrollbar + Latest button (the viewport's pan controls),
        # pinned under the canvas. Packed BEFORE the canvas so the expanding
        # canvas fills the space above it.
        navbar = ttk.Frame(self._frame)
        navbar.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 4))
        latest = ttk.Button(navbar, text="Latest", width=7,
                            command=self._snap_latest)
        latest.pack(side=tk.RIGHT, padx=(4, 0))
        tip(latest, "phase3.traces.latest")
        self._scrollbar = ttk.Scrollbar(navbar, orient=tk.HORIZONTAL,
                                        command=self._on_scroll)
        self._scrollbar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._scrollbar.set(0.0, 1.0)
        tip(self._scrollbar, "phase3.traces.scroll")

        # The inspected trial's facts, above the scrollbar; a hint until a
        # plot is clicked, so the row never appears or vanishes.
        readout = ttk.Frame(self._frame)
        readout.pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=(0, 2))
        self._clear_btn = ttk.Button(readout, text="Clear", width=6,
                                     command=lambda: self._axis.set_cursor(None))
        self._clear_btn.pack(side=tk.RIGHT, padx=(4, 0))
        self._clear_btn.state(["disabled"])
        tip(self._clear_btn, "phase3.traces.cursor_clear")
        self._readout_lbl = ttk.Label(readout, textvariable=self._readout_var,
                                      font=("TkDefaultFont", 8), anchor="w",
                                      justify="left", wraplength=1200)
        self._readout_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tip(self._readout_lbl, "phase3.traces.cursor")
        readout.bind("<Configure>", lambda e: self._readout_lbl.configure(
            wraplength=max(200, e.width - 80)))

        self._fig = Figure(figsize=(6.6, 6.0), dpi=100)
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
        self._bar = bar

        ttk.Label(bar, text="Disengaged (s):").pack(side=tk.LEFT, padx=(0, 2))
        self._gap_var = tk.StringVar(value=str(int(DEFAULT_DISENGAGED_GAP_S)))
        gap = ttk.Spinbox(bar, from_=1, to=600, increment=5, width=5,
                          textvariable=self._gap_var, command=self._mark_dirty)
        gap.pack(side=tk.LEFT, padx=(0, 10))
        self._gap_var.trace_add("write", self._mark_dirty)
        tip(gap, "phase3.traces.gap")

        ttk.Label(bar, text="Window:").pack(side=tk.LEFT, padx=(0, 2))
        self._win_var = tk.StringVar(value=str(self._axis.window_n))
        win = ttk.Spinbox(bar, from_=2, to=200, increment=1, width=5,
                          textvariable=self._win_var)
        win.pack(side=tk.LEFT, padx=(0, 10))
        self._win_var.trace_add("write", lambda *_a: self._axis.set_window(
            self._int_var(self._win_var, DEFAULT_WINDOW)))
        tip(win, "phase3.traces.window")

        # A separate, usually shorter window for the ITI engagement trace; blank
        # follows the main window.
        ttk.Label(bar, text="ITI window:").pack(side=tk.LEFT, padx=(0, 2))
        self._iti_win_var = tk.StringVar(value="")
        iti_win = ttk.Spinbox(bar, from_=2, to=200, increment=1, width=5,
                              textvariable=self._iti_win_var,
                              command=self._mark_dirty)
        iti_win.pack(side=tk.LEFT, padx=(0, 10))
        self._iti_win_var.trace_add("write", self._mark_dirty)
        tip(iti_win, "phase3.traces.iti_window")

        # Viewport WIDTH (zoom): blank/0 = whole session. Changing it keeps the
        # current follow state (zooming while following stays pinned to the live
        # edge); only PANNING the scrollbar turns follow off. See _on_scroll.
        ttk.Label(bar, text="Width (trials):").pack(side=tk.LEFT, padx=(0, 2))
        self._width_var = tk.StringVar(value="")   # blank = whole session
        width = ttk.Spinbox(bar, from_=0, to=1000, increment=10, width=5,
                            textvariable=self._width_var)
        width.pack(side=tk.LEFT, padx=(0, 10))
        self._width_var.trace_add("write", lambda *_a: self._axis.set_width(
            self._parse_width()))
        tip(width, "phase3.traces.width")

        self._options_shown = tk.BooleanVar(value=True)
        self._options_btn = ttk.Button(bar, text="Hide plot options",
                                       command=self._on_options_button)
        self._options_btn.pack(side=tk.RIGHT, padx=(10, 0))
        tip(self._options_btn, "phase3.traces.options")

    def _on_options_button(self) -> None:
        self._options_shown.set(not self._options_shown.get())
        self._toggle_options()

    def _toggle_options(self) -> None:
        """Show or hide the Show grid and Reference row; what is drawn is
        unchanged either way."""
        if self._options_shown.get():
            self._options.pack(side=tk.TOP, fill=tk.X, after=self._bar)
            self._options_btn.configure(text="Hide plot options")
        else:
            self._options.pack_forget()
            self._options_btn.configure(text="Show plot options")

    def _build_toggle_grid(self, parent: tk.Misc) -> None:
        """Two-level show/hide matrix, one row per subplot: the first column is the
        SUBPLOT toggle (hide the whole subplot; the rest gain height) and the
        following columns are per-SERIES toggles (hide an individual trace within
        that subplot, so the legend and ghost line drop with it). A trailing Probe
        row toggles the unrewarded-probe shading/markers across subplots."""
        grid = ttk.Frame(parent)
        grid.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 2))
        ttk.Label(grid, text="Show:").grid(row=0, column=0, sticky="w",
                                           padx=(0, 6), pady=(0, 1))

        self._show: dict[str, tk.BooleanVar] = {}
        self._show_series: dict[Tuple[str, str], tk.BooleanVar] = {}
        for r, (key, label) in enumerate(_GROUPS, start=1):
            var = tk.BooleanVar(value=True)
            self._show[key] = var
            cb = ttk.Checkbutton(grid, text=label, width=9, variable=var,
                                 command=self._mark_dirty)
            cb.grid(row=r, column=0, sticky="w", padx=(0, 8))
            tip(cb, "phase3.traces.toggle", group=label)
            for c, (attr, _color, _lw, slabel, _ls) in enumerate(_SERIES[key], start=1):
                svar = tk.BooleanVar(value=True)
                self._show_series[(key, attr)] = svar
                text = slabel if slabel else label
                scb = ttk.Checkbutton(grid, text=text, variable=svar,
                                      command=self._mark_dirty)
                scb.grid(row=r, column=c, sticky="w", padx=(0, 6))
                tip(scb, "phase3.traces.series", series=text, group=label)

        # Probe overlay toggle (not a subplot of its own): shades the unrewarded
        # probe spans across every subplot and overlays each block's probe accuracy
        # on the Accuracy subplot. See probe_blocks.py / docs/decisions/0115-probe.
        self._show_probe = tk.BooleanVar(value=self._axis.show_probe)
        pcb = self._probe_cb = ttk.Checkbutton(
            grid, text="Probe", width=9, variable=self._show_probe,
            command=lambda: self._axis.set_show_probe(self._show_probe.get()))
        pcb.grid(row=len(_GROUPS) + 1, column=0, sticky="w", padx=(0, 8),
                 pady=(1, 0))
        tip(pcb, "phase3.traces.toggle", group="Probe")

        # In-block response overlay: the per-block compliance / P(left) lines drawn
        # across each intervention span (the shading + colour key stay regardless).
        self._show_inblock = tk.BooleanVar(value=True)
        icb = ttk.Checkbutton(grid, text="In-block", width=9,
                              variable=self._show_inblock,
                              command=self._mark_dirty)
        icb.grid(row=len(_GROUPS) + 1, column=1, columnspan=2, sticky="w",
                 pady=(1, 0))
        tip(icb, "phase3.traces.inblock")

        # Non-stem excursion markers: vertical lines through every subplot in the
        # gap before the trial the trips were credited to (docs/decisions/0237).
        self._show_ns = tk.BooleanVar(value=True)
        ncb = ttk.Checkbutton(grid, text="Excursions", variable=self._show_ns,
                              command=self._mark_dirty)
        ncb.grid(row=len(_GROUPS) + 1, column=3, columnspan=2, sticky="w",
                 pady=(1, 0))
        tip(ncb, "phase3.traces.excursions")

    def _series_shown(self, key: str, attr: str) -> bool:
        """Whether ``(subplot, series)`` is drawn: its per-series toggle is on
        (default on if - defensively - none is registered), and a detector-only
        series also needs that detector running."""
        if (key, attr) in _DETECTOR_ONLY and not self._alt_on:
            return False
        var = self._show_series.get((key, attr))
        return True if var is None else bool(var.get())

    def _any_series_shown(self, key: str) -> bool:
        """True if at least one LABELLED series in the subplot is toggled on - the
        gate for drawing that subplot's legend (avoids a matplotlib "no labelled
        artists" warning when every trace in the subplot is hidden)."""
        return any(self._series_shown(key, attr)
                   for attr, _c, _lw, label, _ls in _SERIES[key] if label)

    def _build_reference_bar(self, parent: tk.Misc) -> None:
        """Reference (ghost) overlay controls: a session dropdown + refresh + the
        config-mismatch caption. Only shown when an ``animal_getter`` was wired
        (otherwise there's no rat id to list past sessions for)."""
        self._mismatch_var = tk.StringVar(value="")
        if self._animal_getter is None:
            return
        bar = ttk.Frame(parent)
        bar.pack(side=tk.TOP, fill=tk.X, padx=4, pady=(0, 2))

        ttk.Label(bar, text="Reference:").pack(side=tk.LEFT, padx=(0, 2))
        self._ref_var = tk.StringVar(value="None")
        combo = ttk.Combobox(bar, textvariable=self._ref_var, state="readonly",
                             width=22, values=["None"],
                             postcommand=self._refresh_sessions)
        combo.pack(side=tk.LEFT, padx=(0, 4))
        combo.bind("<<ComboboxSelected>>", self._on_reference_selected)
        self._ref_combo = combo
        tip(combo, "phase3.traces.reference")

        refresh = ttk.Button(bar, text="\u21bb", width=3,
                            command=self._refresh_sessions)
        refresh.pack(side=tk.LEFT, padx=(0, 4))
        tip(refresh, "phase3.traces.ref_refresh")

        caption = ttk.Label(bar, textvariable=self._mismatch_var,
                            foreground="#8a6d00", font=("", 8))
        caption.pack(side=tk.LEFT, padx=(6, 0))
        tip(caption, "phase3.traces.mismatch")

    def _refresh_sessions(self) -> None:
        """Re-scan the current rat's recorded sessions into the dropdown (off the
        Tk poll - only on refresh / dropdown open). Keeps the current selection if
        it survived; drops the ghost if the picked session vanished."""
        animal = ""
        try:
            animal = self._animal_getter() if self._animal_getter else ""
        except Exception:
            animal = ""
        try:
            self._refs = discover_sessions(animal)
        except Exception:
            self._refs = []
        self._ref_combo["values"] = ["None"] + [r.label for r in self._refs]
        # If a selection is live but no longer listed, fall back to None.
        if self._ref_selected is not None:
            still = any(r.session_id == self._ref_selected.session_id
                        for r in self._refs)
            if not still:
                self._clear_reference()

    def _on_reference_selected(self, _evt=None) -> None:
        """Load the picked past session once (or clear on 'None') and force a
        redraw. Disk read happens here, never on the poll."""
        idx = self._ref_combo.current()
        if idx <= 0:                       # index 0 == "None"
            self._clear_reference()
            self._dirty = True
            return
        ref = self._refs[idx - 1] if 0 <= idx - 1 < len(self._refs) else None
        if ref is None:
            self._clear_reference()
            self._dirty = True
            return
        loaded = snapshot_from_csv(ref.csv_path)
        if loaded is None:
            self._clear_reference()
            self._mismatch_var.set(f"Reference {ref.label}: could not read file.")
            self._dirty = True
            return
        self._ref_snapshot, self._ref_config = loaded
        self._ref_selected = ref
        self._ref_traces = None            # rebuild against the current windows
        self._ref_cache_key = None
        self._dirty = True

    def _clear_reference(self) -> None:
        self._ref_selected = None
        self._ref_snapshot = None
        self._ref_config = None
        self._ref_traces = None
        self._ref_cache_key = None
        self._mismatch_var.set("")
        if getattr(self, "_ref_var", None) is not None:
            self._ref_var.set("None")

    def _ensure_ghost(self, window_n: int,
                      iti_window_n: Optional[int]) -> Optional[TraceResult]:
        """The reference session's traces, rebuilt via the SAME build_traces as the
        live line and cached; recomputed only when the window sizes change. None
        when no reference is selected."""
        if self._ref_snapshot is None:
            return None
        key = (window_n, iti_window_n)
        if self._ref_traces is None or self._ref_cache_key != key:
            self._ref_traces = build_traces(
                self._ref_snapshot, window_n=window_n,
                iti_window_n=iti_window_n, min_den=DEFAULT_MIN_DEN)
            self._ref_cache_key = key
        return self._ref_traces

    def _update_mismatch_caption(self,
                                 state: Optional[Phase3StateSnapshot]) -> None:
        """Set the caption to the config differences between the current session
        and the reference (quiet when they match, blank when no reference)."""
        if self._ref_selected is None or self._ref_config is None:
            self._mismatch_var.set("")
            return
        label = self._ref_selected.label
        if state is None:
            self._mismatch_var.set(f"Reference: {label}")
            return
        current = session_config_from_snapshot(state)
        diffs = describe_config_mismatch(current, self._ref_config)
        if diffs:
            self._mismatch_var.set(f"Reference {label} differs (now→ref): "
                                   + "; ".join(diffs))
        else:
            self._mismatch_var.set(f"Reference {label}: config matches.")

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
        window_n = self._axis.window_n
        gap_s = float(max(1, self._int_var(self._gap_var, int(DEFAULT_DISENGAGED_GAP_S))))
        # Blank ITI-window entry means "follow the main window" (None); a value
        # gives the ITI median its own, usually shorter, span.
        raw_iti = self._iti_win_var.get().strip()
        try:
            iti_window_n: Optional[int] = max(2, int(float(raw_iti))) if raw_iti else None
        except (TypeError, ValueError):
            iti_window_n = None
        res = build_traces(state, window_n=window_n, iti_window_n=iti_window_n,
                           min_den=DEFAULT_MIN_DEN)
        ghost = self._ensure_ghost(window_n, iti_window_n)
        self._update_mismatch_caption(state)
        self._alt_on = bool(getattr(state, "alt_enabled", False))
        show_ns = self._show_ns.get()
        gaps = res.nonstem_gaps if show_ns else []
        self._open_gap = any(g.open for g in res.nonstem_gaps)

        self._last_trial = res.trial[-1] if res.trial else 0
        self._update_readout(res)
        self._fig.clear()
        visible = [key for key, _ in _GROUPS if self._show[key].get()]
        have_current = len(res) > 0
        have_ghost = ghost is not None and len(ghost) > 0
        if not visible or (not have_current and not have_ghost and not gaps):
            self._axis.report_extent("traces", 0.0)
            if self._scrollbar is not None:
                self._scrollbar.set(0.0, 1.0)
            self._fig.text(0.5, 0.5,
                           "No completed trials yet." if state is not None
                           else "Not armed.",
                           ha="center", va="center", color="#888888")
            self._canvas.draw_idle()
            return

        # Shared x = trial number, as in the offline dashboard and the raster
        # (docs/decisions/0237); the reference is aligned trial for trial.
        xs = [float(t) for t in res.trial]
        ghost_xs = [float(t) for t in ghost.trial] if have_ghost else []
        # Viewport extent spans both sessions (so the full ghost arc can scroll
        # in) and any open non-stem gap past the last completed trial.
        self._axis.report_extent("traces", max(
            [0.0] + xs + ghost_xs + [g.trial - 0.5 for g in gaps]) + 0.5)

        axes = self._fig.subplots(len(visible), 1, sharex=True, squeeze=False)
        axes = [row[0] for row in axes]
        show_inblock = self._show_inblock.get()
        now = self._now_fn()
        for ax, key in zip(axes, visible):
            # Block shading first (zorder 0, behind everything); ghost blocks are
            # hatched so past episodes read distinctly from the live ones.
            if have_ghost:
                self._shade_blocks(ax, ghost, ghost=True)
                self._shade_probes(ax, ghost, ghost=True)
            if have_current:
                self._shade_blocks(ax, res)
                self._shade_probes(ax, res)
            self._draw_nonstem(ax, gaps, now)
            if have_ghost:
                self._draw_ghost(ax, key, ghost, ghost_xs)
            if have_current:
                self._draw_group_lines(ax, key, res, xs)
                if show_inblock:
                    self._draw_inblock(ax, key, res)
            self._decorate(ax, key, gap_s, state, res, have_current)
            if self._axis.cursor is not None:
                ax.axvline(self._axis.cursor, color=ms.CURSOR_COLOR, lw=1.0,
                           ls="--", zorder=4)
        axes[-1].set_xlabel("trial")
        self._draw_block_key(axes[0], res if have_current else None,
                             ghost if have_ghost else None, gaps)

        self._apply_viewport(axes)
        bottom, top = ms.vertical_margins(self._fig)
        self._fig.subplots_adjust(left=ms.PLOT_LEFT, right=ms.PLOT_RIGHT,
                                  top=top, bottom=bottom, hspace=0.25)
        self._canvas.draw_idle()

    def _update_readout(self, res: TraceResult) -> None:
        """The cursor's line of facts, or the rolling windows and a hint while
        none is inspected. A cursor past the last trial (a new session started)
        is cleared."""
        cursor = self._axis.cursor
        if cursor is not None and cursor > max(self._last_trial, 0):
            self._axis.set_cursor(None, skip="traces")
            cursor = None
        if cursor is None:
            text = window_text(res) + " Click any plot to inspect one trial in every plot."
        else:
            text = (trial_readout(res, cursor)
                    or f"Trial {cursor}: not a completed trial.")
        self._readout_var.set(text)
        try:
            self._clear_btn.state(["!disabled" if cursor is not None
                                   else "disabled"])
        except tk.TclError:
            pass

    def _on_click(self, event) -> None:
        """Left click in a plot: inspect the nearest trial in every plot, or
        clear the cursor when that trial is already inspected."""
        if getattr(event, "button", None) != 1 or event.inaxes is None:
            return
        self._axis.click_trial(event.xdata, self._last_trial)

    def _line(self, ax, x_in: List[Optional[float]],
              ys: List[Optional[float]], **kw) -> None:
        """Plot one series, dropping None-x points and rendering None-y as gaps."""
        xs: List[float] = []
        vals: List[float] = []
        for x, y in zip(x_in, ys):
            if x is None:
                continue
            xs.append(x)
            vals.append(float("nan") if y is None else float(y))
        if xs:
            ax.plot(xs, vals, **kw)

    def _draw_group_lines(self, ax, key: str, res: TraceResult,
                          xs: List[Optional[float]]) -> None:
        """Plot the live line series for one subplot (from the shared _SERIES
        table), skipping any series toggled off; the decorations are added by
        _decorate."""
        steps = {"drawstyle": "steps-post"} if key in _STEP_GROUPS else {}
        for attr, color, lw, label, ls in _SERIES[key]:
            if not self._series_shown(key, attr):
                continue
            self._line(ax, xs, getattr(res, attr), color=color, lw=lw,
                       ls=ls, label=label, zorder=2, **steps)

    def _draw_ghost(self, ax, key: str, ref_res: TraceResult,
                    ref_xs: List[Optional[float]]) -> None:
        """Plot the reference session's SAME series behind the live ones - faded,
        dotted, and thinner so they read as "past" - on the reference's own trial
        numbers. No labels (they'd double the legend) and no span shading. Same
        _SERIES table as the live line, so the two can't drift. A series hidden by
        its per-series toggle drops its ghost too. See ADR-0117."""
        steps = {"drawstyle": "steps-post"} if key in _STEP_GROUPS else {}
        for attr, color, lw, _label, _ls in _SERIES[key]:
            if not self._series_shown(key, attr):
                continue
            self._line(ax, ref_xs, getattr(ref_res, attr), color=color,
                       lw=max(0.8, lw * 0.6), ls=":", alpha=0.4, zorder=1,
                       **steps)

    def _draw_nonstem(self, ax, gaps, now: datetime) -> None:
        """One vertical line per non-stem gap at ``trial - 0.5`` (between the
        credited trial and the one before it): side colour, darker the longer the
        rat took to start that trial (an open gap: so far), wider with more trips.
        Rules shared with the raster via metrics_style (docs/decisions/0237)."""
        for g in gaps:
            ax.axvline(g.trial - 0.5, color=ms.nonstem_color(g, now),
                       lw=ms.nonstem_width(g.n), zorder=1.5)

    def _decorate(self, ax, key: str, gap_s: float,
                  state: Optional[Phase3StateSnapshot], res: TraceResult,
                  has_current: bool) -> None:
        """Per-subplot threshold lines, y-limits, legend, and probe markers. The
        legend + probe markers are live-only (skipped when only a ghost is shown).
        The rolling windows are named in the line under the plots."""
        if key == "iti":
            ax.axhline(gap_s, color="#b3261e", lw=1.0, ls="--", alpha=0.8)
            ax.set_ylabel("ITI med (s)", fontsize=8)
            ax.set_ylim(bottom=0)
            self._legend(ax, key, has_current, ncol=1)
        elif key == "accuracy":
            ax.axhline(0.5, color="#999999", lw=0.8, ls=":", alpha=0.7)
            if has_current:
                self._plot_probe_accuracy(ax, res)
            ax.set_ylabel("accuracy", fontsize=8)
            ax.set_ylim(0, 1)
            self._legend(ax, key, has_current, ncol=3)
        elif key == "strategy":
            ax.axhline(0.5, color="#999999", lw=0.8, ls=":", alpha=0.7)
            ax.set_ylabel("strategy", fontsize=8)
            ax.set_ylim(0, 1)
            self._legend(ax, key, has_current, ncol=3)
        elif key == "alternation":
            ax.axhline(0.5, color="#999999", lw=0.8, ls=":", alpha=0.7)
            ax.set_ylabel("alternation", fontsize=8)
            ax.set_ylim(0, 1)
            self._legend(ax, key, has_current, ncol=2)
        elif key == "nonstem":
            ax.set_ylabel("non-stem trips", fontsize=8)
            ax.set_ylim(bottom=0)
            ax.yaxis.get_major_locator().set_params(integer=True)
            self._legend(ax, key, has_current, ncol=3, loc="upper left")
        elif key == "bias":
            ax.axhline(0.0, color="#999999", lw=0.8, ls=":", alpha=0.7)
            self._trigger_lines(ax, state)
            ax.set_ylabel("bias / alt" if self._alt_on else "dir bias", fontsize=8)
            ax.set_ylim(-1.05, 1.05)
            self._legend(ax, key, has_current, ncol=2)
        ax.tick_params(axis="both", labelsize=7)
        ax.grid(True, axis="y", alpha=0.15)

    def _legend(self, ax, key: str, has_current: bool, ncol: int,
                loc: str = "lower right") -> None:
        """Draw the subplot's trace legend, but only for the live session and only
        when at least one labelled series is visible (a ghost-only draw and an
        all-series-hidden subplot get none, which also dodges matplotlib's
        "no labelled artists" warning)."""
        if has_current and self._any_series_shown(key):
            ax.legend(fontsize=6, loc=loc, framealpha=0.5, ncol=ncol)

    def _trigger_lines(self, ax, state: Optional[Phase3StateSnapshot]) -> None:
        """Draw the closed-loop auto-trigger thresholds the snapshot reports, so
        the live bias / alt-rate can be read against the level that fires a
        block. No-op for the balanced generator (thresholds 0 / disabled)."""
        if state is None:
            return
        if getattr(state, "debias_enabled", False) and state.trigger_bias > 0:
            for y in (state.trigger_bias, -state.trigger_bias):
                ax.axhline(y, color="#111111", lw=0.8, ls="--", alpha=0.5)
        if getattr(state, "alt_enabled", False) and state.alt_trigger_rate > 0:
            ax.axhline(state.alt_trigger_rate, color="#ff7f0e", lw=0.8,
                       ls="--", alpha=0.5)

    def _shade_span(self, ax, x0: float, x1: float, color,
                    ghost: bool) -> None:
        """Shade one [x0, x1] trial span in ``color``: a solid low-alpha fill for
        the current session, a hatched outline for a reference (ghost) session so
        past blocks read distinctly from the live ones. See docs/decisions/0118."""
        if ghost:
            ax.axvspan(x0, x1, facecolor="none", edgecolor=color, hatch="////",
                       alpha=0.5, lw=0, zorder=0)
        else:
            ax.axvspan(x0, x1, color=color, alpha=ms.SPAN_ALPHA, lw=0, zorder=0)

    def _shade_blocks(self, ax, res: TraceResult, *, ghost: bool = False) -> None:
        """Shade each intervention block span, coloured by its kind."""
        for span in res.blocks:
            color = _BLOCK_KIND_COLORS.get(span.kind, _BLOCK_KIND_COLORS[""])
            self._shade_span(ax, span.start_trial - 0.5, span.end_trial + 0.5,
                             color, ghost)

    def _shade_probes(self, ax, res: TraceResult, *, ghost: bool = False) -> None:
        """Shade the unrewarded probe spans (green), gated on the Probe toggle."""
        if not self._axis.show_probe:
            return
        for span in res.probe_blocks:
            self._shade_span(ax, span.start_trial - 0.5, span.end_trial + 0.5,
                             _PROBE_SHADE, ghost)

    def _draw_inblock(self, ax, key: str, res: TraceResult) -> None:
        """Overlay the in-block RESPONSE trajectory on the relevant subplot: rolling
        (cumulative-from-block-start) COMPLIANCE with the forced arm on the accuracy
        subplot, and in-block P(left) on the strategy subplot - one segment per
        block, coloured by its kind (so it reads against the same colour key as the
        shading). Current session only; gated on the In-block toggle. See
        docs/decisions/0118."""
        if key == "accuracy":
            attr = "compliance"
        elif key == "strategy":
            attr = "pleft"
        else:
            return
        for span in res.blocks:
            color = _BLOCK_KIND_COLORS.get(span.kind, _BLOCK_KIND_COLORS[""])
            px: List[float] = []
            py: List[float] = []
            for x, y in zip(span.trials, getattr(span, attr)):
                if y is not None:
                    px.append(float(x))
                    py.append(y)
            if px:
                ax.plot(px, py, color=color, lw=1.6, ls="-", marker="o", ms=2.6,
                        alpha=0.95, zorder=3)

    def _draw_block_key(self, ax, res: Optional[TraceResult],
                        ghost: Optional[TraceResult], gaps=()) -> None:
        """A small colour key on the top subplot mapping shade colour -> block kind
        (and marker colour -> non-stem side), for whichever actually appear
        (current or ghost). Added as a SECOND legend so it doesn't replace the
        subplot's trace legend."""
        if Patch is None:
            return
        kinds: List[str] = []
        for r in (res, ghost):
            if r is not None:
                for span in r.blocks:
                    if span.kind not in kinds:
                        kinds.append(span.kind)
        handles = [Patch(facecolor=_BLOCK_KIND_COLORS.get(k, _BLOCK_KIND_COLORS[""]),
                         alpha=0.4, label=_BLOCK_KIND_LABELS.get(k, "intervention"))
                   for k in kinds]
        has_probe = ((res is not None and res.probe_blocks)
                     or (ghost is not None and ghost.probe_blocks))
        if self._axis.show_probe and has_probe:
            handles.append(Patch(facecolor=_PROBE_SHADE, alpha=0.4, label="probe"))
        for side, label in (("LEFT", "non-stem L"), ("RIGHT", "non-stem R"),
                            ("BOTH", "non-stem L+R")):
            if any(g.side == side for g in gaps):
                handles.append(Patch(facecolor=ms.rgb(*ms.NONSTEM_RGB[side]),
                                     label=label))
        if not handles:
            return
        existing = ax.get_legend()          # the subplot's trace legend
        key = ax.legend(handles=handles, fontsize=6, loc="upper left",
                        framealpha=0.5, ncol=len(handles))
        if existing is not None:
            ax.add_artist(existing)         # keep the trace legend too

    def _plot_probe_accuracy(self, ax, res: TraceResult) -> None:
        """Overlay each probe block's accuracy as a diamond at the span midpoint on
        the Accuracy subplot - the latent-knowledge read-out against the reinforced
        line. Gated on the Probe toggle. See docs/decisions/0115-probe."""
        if not self._axis.show_probe:
            return
        xs: List[float] = []
        ys: List[float] = []
        for span in res.probe_blocks:
            if span.accuracy is None:
                continue
            xs.append((span.start_trial + span.end_trial) / 2.0)
            ys.append(span.accuracy)
        if xs:
            ax.plot(xs, ys, marker="D", ls="none", ms=6,
                    color=_PROBE_SHADE, markeredgecolor="#0b5", label="probe")

    # --------------------------------------------------------- viewport (x)
    def _parse_width(self) -> Optional[float]:
        """The width-control value in trials, or None for whole-session
        (blank / 0 / unparseable = fully zoomed out)."""
        raw = self._width_var.get().strip()
        if not raw:
            return None
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None
        return v if v > 0.0 else None

    def _apply_viewport(self, axes) -> None:
        """Drive the shared x-axis (all subplots share x) from the trial axis
        and size the scrollbar thumb to match. Never re-autoscales x, so a manual
        zoom/pan survives the live redraws. See trial_axis.TrialAxis.limits."""
        xlo, xhi, lo, hi = self._axis.limits()
        axes[0].set_xlim(xlo, xhi)
        if self._scrollbar is not None:
            try:
                self._scrollbar.set(lo, hi)
            except tk.TclError:
                pass

    def _on_scroll(self, *args) -> None:
        """ttk.Scrollbar command: pan the shared viewport. Panning turns follow
        off (follow-unless-zoomed); Latest turns it back on."""
        self._axis.scroll(*args)

    def _snap_latest(self) -> None:
        """Latest button: re-pin the viewport to the live edge and resume
        auto-following the newest trials."""
        self._axis.snap_latest()
