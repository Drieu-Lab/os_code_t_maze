"""
behavior_view.py - phase-aware live behavior readout panel for experiment_control.py.

The thin Tk shell around the pure behavior-stats core (behavior_stats.BehaviorStats).
Like the Maze state / Rules tabs, it is a UI-free consumer of the shared maze-state
pipeline (maze_pipeline; ADR-0041): each poll it DRAINS every RatState the shared
worker produced since last poll, turns each into task-semantic events
(task_events.TaskEvents), and folds those - plus the smoothed centroid - into the
Phase 2a training measures, shown both cumulatively and over a rolling window.
Draining (not sampling the latest) is required because the choice/loop events are
one-frame edges that would otherwise be missed between polls.

Phase-aware (docs/decisions/0052). The one panel hosts two switched sub-panels:
the Phase 2a shaping readout above (default), and a Phase 3 cued-task stats panel
shown during Phase 3 and for its final results. The Phase 3 view is driven not by the
local estimator but by the immutable Phase3StateSnapshot the Phase 3 controller
publishes (docs/decisions/0050), resolved each poll through the injected
``phase3_state`` provider and reduced by the pure phase3_stats.compute core. When
there is no live or finished Phase 3 result the panel shows Phase 2a, and the
LabelFrame title tracks the active phase.

The Phase 3 sub-panel also shows a session start/stop/duration line, driven by the
Session panel's Start/Stop button via the injected ``session_timing`` provider
(docs/decisions/0060) - distinct from the Phase 2a session line, which is driven by
this panel's own local Start/Stop button.

It lives in the empty bottom-right of the Rig view tab (beside the solenoid /
reward / lick controls) so the experimenter can watch shaping progress while
hand-rewarding and recording. It is a pure OBSERVER: it never actuates reward.

Distance reuses rules_engine.Scale (rig_scale.json, the Rules tab's "Measure
scale") - the single canonical px<->cm conversion. Depends on tracking being
enabled and zones.json defined; degrades to a quiet "waiting" state otherwise
(distance additionally needs the scale). See docs/decisions/0032 and FW-0007.
"""

from __future__ import annotations

import os
import time
import tkinter as tk
from tkinter import ttk
from typing import Optional

from tmaze.ui.preview import safe_after
from tmaze.ui.tooltips import tip

from tmaze.core.phase3 import phase3_stats
from tmaze.core.behavior_stats import BehaviorStats
from tmaze.core.session.session_timer import SessionTimer
from tmaze.core.task_events import TaskEvents
from tmaze.core.task_position import observed_since
from tmaze.paths import host_dir

try:
    from tmaze.core.rules_engine import Scale, load_scale
except Exception:  # pragma: no cover - rules engine is a pure sibling core
    Scale = None  # type: ignore
    load_scale = None  # type: ignore

_HERE = str(host_dir())   # host/ - the per-rig config lives beside the package (ADR-0083)
SCALE_PATH = os.path.join(_HERE, "rig_scale.json")   # shared with rules_view.py

POLL_INTERVAL_MS = 150   # readout / estimator refresh (~ the Maze state tab rate)

# Sub-panel titles - the LabelFrame text tracks the active phase (ADR-0052).
P2A_TITLE = "Phase 2a behavior  -  live readout"
P3_TITLE = "Phase 3 cued task  -  live stats"


class BehaviorView:
    """Tk module: live Phase 2a training-readout panel (widget/apply/close)."""

    def __init__(self, parent: tk.Misc, tracker=None, camera=None, pipeline=None,
                 phase3_state=None, session_timing=None, phase3_measure=None):
        self._tracker = tracker
        self._camera = camera
        # Shared maze-state pipeline (ADR-0041): consume its RatState stream
        # instead of running a private estimator. Draining every bundle keeps the
        # one-frame choice/loop edges (folded into TaskEvents/BehaviorStats).
        self._pipeline = pipeline
        # Session qualifies the display. Movement collection, including the
        # final drain at Stop, stays on the controller's own run (ADR-0345).
        self._phase3_state = phase3_state
        self._phase3_measure = phase3_measure or phase3_state
        # Cross-panel session-clock provider (docs/decisions/0060): a zero-arg
        # callable returning the Session panel's session_timer.SessionTimerSnapshot
        # (or None). Drives the Phase 3 sub-panel's session line off the Session
        # panel's Start/Stop button (Phase 2a keeps its own local timer/button).
        self._session_timing = session_timing
        self._sub = None
        self.frame = ttk.LabelFrame(parent, text=P2A_TITLE)
        self._closed = False
        self._running = False
        # Which sub-panel is currently packed ("2a" or "3"); _show_phase() only
        # re-packs when this changes, so a steady session doesn't churn widgets.
        self._shown_phase = "2a"

        if tracker is None or pipeline is None:
            ttk.Label(self.frame, padding=16, anchor="center", justify="center",
                      text="Behavior readout unavailable - the tracker core is "
                           "unavailable.").pack(fill=tk.BOTH, expand=True)
            return

        self._sub = pipeline.register()
        self._events = TaskEvents()
        self._stats = BehaviorStats()
        # A second accumulator for the SAME locomotor/compliance measures during a
        # Phase 3 session (docs/decisions/0071): driven automatically whenever a
        # Phase 3 session is running (not this panel's local Start button) and reset
        # on each Phase 3 arm, so behavior_summary() reports the current session.
        # It is what the end-of-session summary reads for the "excursions" group.
        self._p3_stats = BehaviorStats()
        self._p3_events = TaskEvents(recording=True)
        self._p3_active = False
        self._p3_arm = None
        self._finished_through = None
        self._timer = SessionTimer()
        self._scale = Scale() if Scale is not None else None

        self._vars = {k: tk.StringVar(value="-") for k in (
            "status", "session", "compliance", "lr", "nonstem", "run",
            "throughput", "distance")}
        # Phase 3 stat lines (filled from phase3_stats.compute while a Phase 3
        # session is running); the key doubles as the tooltip-key suffix. "session"
        # is the Session-button-driven clock line at the top (docs/decisions/0060).
        # The left column holds the cued-task lines; the right column shows the
        # live locomotor/compliance group from self._p3_stats (docs/decisions/0071).
        self._p3_vars = {k: tk.StringVar(value="-") for k in (
            "session", "trials", "accuracy", "bycue", "bias", "reward",
            "strategy", "dwell",
            # Interventions column (middle): one line each, filled per generator.
            "iv_state", "iv_sidebias", "iv_side_blocks", "iv_alt", "iv_alt_blocks",
            "iv_inblock",
            "compliance", "nonstem", "run", "throughput", "distance")}
        self._window = tk.IntVar(value=self._stats.snapshot().window_n)

        self._build_ui()
        self._reload()          # zones + scale from disk, if present
        self._refresh()
        self._schedule_poll()

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        """No per-line work: this panel is driven by the shared pipeline poll,
        and its MODE-switch reset now runs via on_mode_changed (the shared reset
        seam; docs/decisions/0056)."""

    def on_mode_changed(self, mode: str) -> None:
        """Reset the session counters on a firmware MODE switch (a new session),
        matching the Reward/Lick tallies on this tab."""
        if self._tracker is None:
            return
        self._stats.reset()
        self._stats.mark_gap()
        self._timer.reset()
        self._refresh()

    def behavior_summary(self):
        """The Phase 3 session's locomotor/compliance snapshot
        (behavior_stats.BehaviorSnapshot) for the end-of-session summary
        (docs/decisions/0071), or None if this panel has no accumulator (the
        tracker was unavailable). Read on the Tk thread like the rest of the panel,
        so no locking is needed."""
        p3 = getattr(self, "_p3_stats", None)
        return p3.snapshot() if p3 is not None else None

    def display_summary(self):
        """Hide the preceding run's counts until this panel catches up with Start."""
        state = self._phase3_state() if self._phase3_state else None
        if state is None or state.arm_mono != self._p3_arm:
            return None
        return self.behavior_summary()

    def finish_phase3(self, cutoff: float) -> None:
        """Count queued movement through Stop, before video close (ADR-0287)."""
        if self._sub is None:
            return
        self._measure(cutoff)
        self._finished_through = cutoff
        self._track_phase3_lifecycle(False)

    def close(self) -> None:
        self._closed = True
        if self._sub is not None:
            self._sub.close()

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        pad = dict(padx=6, pady=1)
        # Controls row.
        ctl = ttk.Frame(self.frame)
        ctl.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 2))
        # This panel's own Phase 2a counter, not the session: labelled "count"
        # so it is not mistaken for Start session (docs/decisions/0329).
        self._run_btn = ttk.Button(ctl, text="Start count", command=self._toggle_run)
        self._run_btn.pack(side=tk.LEFT, padx=(0, 4))
        tip(self._run_btn, "behavior.start")
        reset_btn = ttk.Button(ctl, text="Reset count", command=self._reset)
        reset_btn.pack(side=tk.LEFT, padx=4)
        tip(reset_btn, "behavior.reset")
        ttk.Label(ctl, text="Window:").pack(side=tk.LEFT, padx=(12, 2))
        win_spin = ttk.Spinbox(ctl, from_=1, to=100, width=5,
                               textvariable=self._window, command=self._sync_window)
        win_spin.pack(side=tk.LEFT)
        tip(win_spin, "behavior.window")
        reload_btn = ttk.Button(ctl, text="Reload zones/scale", command=self._reload)
        reload_btn.pack(side=tk.LEFT, padx=(12, 0))
        tip(reload_btn, "behavior.reload")

        status_lbl = ttk.Label(self.frame, textvariable=self._vars["status"],
                               foreground="#666666")
        status_lbl.pack(side=tk.TOP, anchor="w", **pad)
        tip(status_lbl, "behavior.status")

        # Two switched sub-panels share the strip (ADR-0052): the Phase 2a readout
        # (default, packed now) and a Phase 3 cued-task stats panel shown while a
        # Phase 3 session is running. _show_phase() packs one and forgets the other.
        self._p2a_box = ttk.Frame(self.frame)
        self._p2a_box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self._p3_box = ttk.Frame(self.frame)

        session_lbl = ttk.Label(self._p2a_box, textvariable=self._vars["session"],
                                anchor="w", font=("TkDefaultFont", 10))
        session_lbl.pack(side=tk.TOP, anchor="w", **pad)
        tip(session_lbl, "behavior.session")

        # Phase 2a measures - one bold value line each. The var key doubles as the
        # tooltip key suffix, except the same-side run (var "run" -> tip "sameside").
        _TIP_KEY = {"run": "sameside"}
        for key in ("compliance", "lr", "nonstem", "run", "throughput", "distance"):
            lbl = ttk.Label(self._p2a_box, textvariable=self._vars[key], anchor="w",
                            font=("TkDefaultFont", 10))
            lbl.pack(side=tk.TOP, anchor="w", **pad)
            tip(lbl, f"behavior.{_TIP_KEY.get(key, key)}")

        # Phase 3 stat lines (filled by _refresh_phase3). THREE columns so the panel
        # uses the empty middle + right space without adding height (docs/decisions/
        # 0052): the cued-task lines on the left (col 0), the closed-loop
        # intervention group in the middle (col 2, ADR-0086/0107), and the live
        # locomotor/compliance group (col 4, docs/decisions/0071) on the right, split
        # by vertical separators. The "session" clock spans the top.
        session3_lbl = ttk.Label(self._p3_box, textvariable=self._p3_vars["session"],
                                 anchor="w", font=("TkDefaultFont", 10))
        session3_lbl.grid(row=0, column=0, columnspan=5, sticky="w", **pad)
        tip(session3_lbl, "behavior.phase3.session")

        for r, key in enumerate(("trials", "accuracy", "bycue", "bias", "reward",
                                 "strategy", "dwell"), start=1):
            lbl = ttk.Label(self._p3_box, textvariable=self._p3_vars[key], anchor="w",
                            font=("TkDefaultFont", 10))
            lbl.grid(row=r, column=0, sticky="w", **pad)
            tip(lbl, f"behavior.phase3.{key}")

        ttk.Separator(self._p3_box, orient="vertical").grid(
            row=1, column=1, rowspan=7, sticky="ns", padx=8, pady=1)

        # Middle column: the closed-loop intervention group (side-bias debias +
        # de-alternation). A static heading distinguishes it; the lines are filled
        # per generator, incl. the auto-trigger gate progress (errors/samples vs the
        # min-count each block needs before its score can fire). See ADR-0086/0107.
        interv_lbl = ttk.Label(self._p3_box, text="Interventions",
                               foreground="#666666", anchor="w")
        interv_lbl.grid(row=1, column=2, sticky="w", **pad)
        tip(interv_lbl, "behavior.phase3.interventions")
        for r, key in enumerate(("iv_state", "iv_sidebias", "iv_side_blocks",
                                 "iv_alt", "iv_alt_blocks", "iv_inblock"), start=2):
            lbl = ttk.Label(self._p3_box, textvariable=self._p3_vars[key], anchor="w",
                            font=("TkDefaultFont", 10))
            lbl.grid(row=r, column=2, sticky="w", **pad)
            tip(lbl, f"behavior.phase3.{key}")

        ttk.Separator(self._p3_box, orient="vertical").grid(
            row=1, column=3, rowspan=7, sticky="ns", padx=8, pady=1)

        # Right column: the locomotor/compliance "excursions" group. A static
        # heading distinguishes these all-excursion counts from the cued trials.
        excursions_lbl = ttk.Label(self._p3_box, text="Excursions",
                                   foreground="#666666", anchor="w")
        excursions_lbl.grid(row=1, column=4, sticky="w", **pad)
        for r, key in enumerate(("compliance", "nonstem", "run", "throughput",
                                 "distance"), start=2):
            lbl = ttk.Label(self._p3_box, textvariable=self._p3_vars[key], anchor="w",
                            font=("TkDefaultFont", 10))
            lbl.grid(row=r, column=4, sticky="w", **pad)
            tip(lbl, f"behavior.phase3.{key}")
        self._p3_box.grid_columnconfigure(4, weight=1)

    # ------------------------------------------------------------- controls
    def _toggle_run(self) -> None:
        self._running = not self._running
        now = time.time()
        if self._running:
            self._stats.mark_gap()   # fresh continuity when (re)starting
            self._timer.start(now)   # wall-clock session span (see docs/decisions/0036)
        else:
            self._timer.stop(now)
        self._run_btn.configure(text="Stop count" if self._running else "Start count")
        self._refresh()

    def _reset(self) -> None:
        self._stats.reset()
        self._stats.mark_gap()
        self._timer.reset()
        self._refresh()

    def _sync_window(self) -> None:
        try:
            n = int(self._window.get())
        except (tk.TclError, ValueError):
            return
        self._stats.set_window(n)
        self._p3_stats.set_window(n)   # keep the Phase 3 accumulator in step
        self._refresh()

    def _reload(self) -> None:
        """(Re)load the px<->cm scale from disk.

        The zone map is now owned by the shared pipeline (edited in the Maze state
        tab), so only the distance scale is reloaded here; zone changes take
        effect immediately via the shared estimator.
        """
        if load_scale is not None and os.path.exists(SCALE_PATH):
            try:
                self._scale = load_scale(SCALE_PATH)
            except Exception:
                pass
        self._refresh()

    # --------------------------------------------------------------- poll
    def _tracking_running(self) -> bool:
        if self._camera is not None:
            try:
                return bool(self._camera.tracking_enabled())
            except Exception:
                return False
        # No camera handle: best-effort - treat a fresh result as "tracking".
        return self._tracker.snapshot_result() is not None

    def _has_zones(self) -> bool:
        try:
            return self._pipeline.zones_valid()
        except Exception:
            return False

    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            self._poll()
        finally:
            safe_after(self.frame, POLL_INTERVAL_MS, self._schedule_poll)

    def _poll(self) -> None:
        self._measure()
        self._refresh()

    def _movement_interval(self, times, bundle):
        """Odd numbers of transitions mean this frame was captured while open."""
        from bisect import bisect_right
        index = bisect_right(times, bundle.mono_ts)
        if index % 2 == 0 or not observed_since(
                bundle.track_result, bundle.mono_ts, times[index - 1]):
            return False
        if index != self._movement_index:
            self._p3_stats.mark_gap()
            self._p3_events.reset()
            self._movement_index = index
        return True

    def _measure(self, cutoff=None) -> None:
        # A Phase 3 session drives the second accumulator automatically (no local
        # Start needed; docs/decisions/0071); detect its Start/Stop edges so the
        # accumulator stays scoped to the current session.
        measuring = self._tracking_running() and self._has_zones()
        # The gate can already have closed before our very first poll.
        # The run's own activation time still identifies its queued observations.
        snap = self._phase3_snapshot(keep_run=True)
        start = snap.arm_mono if snap is not None else None
        times = snap.gate_times if snap is not None else ()
        p3_active = snap is not None and (
            self._finished_through is None or
            (start is not None and start > self._finished_through))
        self._track_phase3_lifecycle(p3_active, start)
        # Drain while idle too. The timestamp check also covers an immediate
        # new Start with no poll between the animals.
        bundles = self._sub.drain() if self._sub is not None else []
        if (measuring and self._running) or p3_active:
            # Drain EVERY RatState the shared worker produced since last poll and
            # fold each in order: the choice/loop edges are one-frame flags, so
            # sampling only the latest would drop trials landing between polls.
            for b in bundles:
                pos = None
                r = b.track_result
                if r is not None:
                    smoothed = getattr(r, "smoothed", None)
                    pos = smoothed if smoothed is not None \
                        else getattr(r, "centroid", None)
                # Feed whichever accumulator(s) are live: the Phase 2a readout
                # (this panel's Start) and/or the Phase 3 session accumulator.
                if measuring and self._running:
                    te = self._events.update(b.state)
                    self._stats.update(te, pos_px=pos, scale=self._scale)
                # A captured invalid observation breaks distance continuity.
                # Gate time, not the state at display refresh, decides admission.
                if (p3_active
                        and (start is None or b.mono_ts >= start)
                        and (cutoff is None or b.mono_ts <= cutoff)
                        and self._movement_interval(times, b)):
                    te = self._p3_events.update(b.state)
                    self._p3_stats.update(te, pos_px=pos, scale=self._scale)
        # Break continuity only after consuming observations through the gap.
        if not measuring and self._running:
            self._stats.mark_gap()

    def _track_phase3_lifecycle(self, active: bool, start=None) -> None:
        """Reset for a new recording, not for a gate reopening in the same run."""
        if active and (not self._p3_active or start != self._p3_arm):
            self._p3_arm = start
            self._movement_index = 0
            self._p3_events.reset()
            self._p3_stats.reset()
        elif not active and self._p3_active:
            self._p3_stats.mark_gap()
        self._p3_active = active

    # --------------------------------------------------------------- render
    def _status_text(self) -> str:
        if not self._running:
            return "count stopped - press Start count"
        if not self._tracking_running():
            return "waiting for tracking (enable it in the Tracking tab)"
        if not self._has_zones():
            return "waiting for zones (draw them in the Maze state tab)"
        return "running"

    def _phase3_snapshot(self, *, display=False, keep_run=False):
        """Keep final results on screen without measuring more movement."""
        getter = self._phase3_measure if keep_run else self._phase3_state
        if getter is None:
            return None
        try:
            snap = getter()
        except Exception:
            return None
        if snap is not None and (snap.armed or (display and snap.finished)
                                 or (keep_run and not snap.finished)):
            return snap
        return None

    def _show_phase(self, phase: str) -> None:
        """Pack the requested sub-panel ("2a"/"3") and forget the other, retitling
        the frame. A no-op when that panel is already shown (avoids re-packing on
        every poll)."""
        if phase == self._shown_phase:
            return
        self._shown_phase = phase
        if phase == "3":
            self._p2a_box.pack_forget()
            self._p3_box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            self.frame.configure(text=P3_TITLE)
        else:
            self._p3_box.pack_forget()
            self._p2a_box.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            self.frame.configure(text=P2A_TITLE)

    def _window_n(self) -> int:
        try:
            return int(self._window.get())
        except (tk.TclError, ValueError):
            return self._stats.snapshot().window_n

    def _refresh(self) -> None:
        if self._tracker is None:
            return
        snap3 = self._phase3_snapshot(display=True)
        if snap3 is not None:
            self._show_phase("3")
            self._refresh_phase3(snap3)
        else:
            self._show_phase("2a")
            self._refresh_phase2a()

    def _refresh_phase3(self, snap3) -> None:
        st = phase3_stats.compute(snap3, window_n=self._window_n())
        n = st.window_n
        self.frame.configure(text="Phase 3 cued task  -  final results"
                             if snap3.finished else P3_TITLE)
        self._vars["status"].set(
            "Phase 3 stopped - final results" if snap3.finished else
            f"Phase 3 session active - trial "
            f"{min(st.current_index + 1, st.total)}/{st.total}"
            "   (stats since Start)")
        self._p3_vars["session"].set(self._p3_session_text())
        self._p3_vars["trials"].set(
            f"Completed: {st.completed}/{st.total}   "
            f"correct {st.correct}  incorrect {st.incorrect}")
        self._p3_vars["accuracy"].set(
            f"Accuracy: {_pct(st.accuracy_cum)}  (last {n}: {_pct(st.accuracy_win)})"
            f"   [{st.oob_correct}/{st.oob_completed}]")
        self._p3_vars["bycue"].set(
            f"By cue: HIGH {_pct(st.high_accuracy)} [{st.high_completed}]   "
            f"LOW {_pct(st.low_accuracy)} [{st.low_completed}]")
        self._p3_vars["bias"].set(
            f"Side bias (chose): {_lr(st.lr_bias)}   "
            f"[{st.left_choices}L/{st.right_choices}R]   dir b={_signed(st.dir_bias)}")
        # Reward rate is uninformative under the reward-incorrect shaping aid (it
        # pins at ~100% by construction), so hide the line entirely then rather
        # than show a misleading figure (docs/decisions/0094).
        if st.reward_incorrect:
            self._p3_vars["reward"].set("")
        else:
            self._p3_vars["reward"].set(
                f"Reward rate: {_pct(st.reward_rate)}   "
                f"[{st.oob_rewarded}/{st.oob_completed}]")
        self._p3_vars["strategy"].set(
            f"Win-stay: {_pct(st.win_stay)}   Lose-shift: {_pct(st.lose_shift)}")
        # Cue-zone dwell: a RELATIVE within-animal cue-on->choice interval (host
        # clock; NOT a reaction time), surfaced for the speedbump before/after
        # comparison (docs/decisions/0108, relates to 0094).
        self._p3_vars["dwell"].set(self._dwell_text(st))
        # Middle column: the closed-loop intervention group (its own helper).
        self._refresh_intervention_column(st)
        # Right column: the live locomotor/compliance group over ALL excursions
        # during the Phase 3 session (denied non-stem trips included), from the
        # session-scoped accumulator (docs/decisions/0071). Same formatting as
        # the Phase 2a panel, via the shared helpers below.
        if snap3.arm_mono != self._p3_arm:
            for key in ("compliance", "nonstem", "run", "throughput", "distance"):
                self._p3_vars[key].set("-")
            return
        loco = self._p3_stats.snapshot()
        n_loco = self._window_n()
        self._p3_vars["compliance"].set(self._compliance_text(loco, n_loco))
        self._p3_vars["nonstem"].set(self._nonstem_text(loco))
        self._p3_vars["run"].set(self._run_text(loco))
        self._p3_vars["throughput"].set(self._throughput_text(loco))
        self._p3_vars["distance"].set(self._distance_text(loco))

    def _refresh_intervention_column(self, st) -> None:
        """Fill the middle Interventions column from the Phase 3 stats.

        Learning measures (left column) are over out-of-block trials; here we
        surface the live closed-loop scheduler: its state, each enabled detector's
        live score vs its trigger AND its auto-trigger GATE PROGRESS (how many
        directional errors / repeat-cued samples are in the window vs the min-count a
        block needs before its score can fire - so a score sitting over threshold
        with no block is explained), the per-kind block tallies, and the in-block
        accuracy. Blank for the balanced (open-loop) generator. See ADR-0086/0107.
        """
        keys = ("iv_state", "iv_sidebias", "iv_side_blocks", "iv_alt",
                "iv_alt_blocks", "iv_inblock")
        if st.generator == "balanced":
            self._p3_vars["iv_state"].set("off (balanced generator)")
            for k in keys[1:]:
                self._p3_vars[k].set("")
            return

        active = f" ({st.active_kind})" if st.active_kind else ""
        self._p3_vars["iv_state"].set(f"State: {st.sched_state}{active}")

        # Side-bias debias detector: live |bias| vs trigger + the error-count gate.
        if st.debias_enabled:
            self._p3_vars["iv_sidebias"].set(
                f"Side-bias b={_signed(st.live_bias)}/{st.trigger_bias:.2f}   "
                f"err {st.debias_window_errors}/{st.debias_min_errors}")
            self._p3_vars["iv_side_blocks"].set(
                f"blocks {st.n_blocks} (ok {st.blocks_success}/"
                f"cap {st.blocks_capped})")
        else:
            self._p3_vars["iv_sidebias"].set("")
            self._p3_vars["iv_side_blocks"].set("")

        # De-alternation detector: live alt_rate vs trigger + the sample-count gate.
        if st.alt_enabled:
            self._p3_vars["iv_alt"].set(
                f"Alt r={st.alt_rate:.2f}/{st.alt_trigger_rate:.2f}   "
                f"samp {st.alt_window_samples}/{st.alt_min_samples}")
            self._p3_vars["iv_alt_blocks"].set(f"alt-blocks {st.n_alt_blocks}")
        else:
            self._p3_vars["iv_alt"].set("")
            self._p3_vars["iv_alt_blocks"].set("")

        self._p3_vars["iv_inblock"].set(
            f"in-block acc {_pct(st.inblock_accuracy)} [{st.inblock_completed}]")

    def _refresh_phase2a(self) -> None:
        snap = self._stats.snapshot()
        n = snap.window_n
        self._vars["status"].set(self._status_text())
        self._vars["session"].set(self._session_text(self._timer.snapshot(time.time())))
        self._vars["compliance"].set(self._compliance_text(snap, n))
        self._vars["lr"].set(
            f"L/R choice: {_lr(snap.lr_cum)}  (last {n}: {_lr(snap.lr_win)})")
        self._vars["nonstem"].set(self._nonstem_text(snap))
        self._vars["run"].set(self._run_text(snap))
        self._vars["throughput"].set(self._throughput_text(snap))
        self._vars["distance"].set(self._distance_text(snap))

    @staticmethod
    def _compliance_text(snap, n) -> str:
        return (f"Stem-gated: {_pct(snap.compliance_cum)}  "
                f"(last {n}: {_pct(snap.compliance_win)})   "
                f"[{snap.stem_choices}/{snap.total_choices}]")

    @staticmethod
    def _nonstem_text(snap) -> str:
        # The denied (non-stem) excursions split by the side the rat committed to
        # - a directional pull on the shortcut trips, distinct from the stem-gated
        # L/R and the cued dir-bias (docs/decisions/0095).
        base = f"Non-stem (denied): {snap.nonstem_choices}"
        if snap.nonstem_choices:
            base += f"   [{snap.nonstem_left}L/{snap.nonstem_right}R]"
        return base

    @staticmethod
    def _dwell_text(st) -> str:
        """The cue-zone dwell line: median + mean seconds + n, or '--' until a
        stamped trial exists. Labeled 'rel.' because it is a RELATIVE host-clock
        interval, not an absolute reaction time (docs/decisions/0108/0094)."""
        med = st.cue_dwell_median_s
        mean = st.cue_dwell_mean_s
        if st.cue_dwell_n == 0 or med is None or mean is None:
            return "Cue dwell (rel.): --"
        return (f"Cue dwell (rel.): med {med:.2f}s  mean {mean:.2f}s  "
                f"[n={st.cue_dwell_n}]")

    @staticmethod
    def _run_text(snap) -> str:
        return (f"Same-side run: {snap.same_side_run_cur}"
                f"{_side(snap.same_side_run_side)}  "
                f"(max {snap.same_side_run_max}"
                f"{_side(snap.same_side_run_max_side)})")

    @staticmethod
    def _throughput_text(snap) -> str:
        # "Stem trips", not "Trials": on the Phase 3 panel this excursion count
        # sits beside the cued "Completed:" trials, and the two are different units
        # (all stem excursions vs scored cued trials) - docs/decisions/0095.
        return f"Stem trips: {snap.stem_choices}   {_rate(snap.trials_per_min)}/min"

    def _distance_text(self, snap) -> str:
        scale_ok = self._scale is not None and self._scale.valid()
        if not (scale_ok or snap.distance_contributed):
            return "Distance: --  (needs scale - set it in the Rules tab)"
        return (f"Distance: {snap.distance_cm / 100.0:.1f} m   "
                f"{_rate(snap.distance_m_per_min)} m/min")

    def _p3_session_text(self) -> str:
        """The Phase 3 session line, driven by the Session panel's Start/Stop
        button (docs/decisions/0060) rather than a local timer. Reuses the same
        formatting as the Phase 2a session line; shows 'not started' when no
        Session panel is wired or none has been started."""
        if self._session_timing is None:
            return "Session: not started"
        try:
            snap = self._session_timing()
        except Exception:
            snap = None
        if snap is None:
            return "Session: not started"
        return self._session_text(snap)

    @staticmethod
    def _session_text(snap) -> str:
        if snap.start_ts is None:
            return "Session: not started"
        start = _clock(snap.start_ts)
        dur = _duration(snap.elapsed_s)
        if snap.running:
            return f"Session: started {start}   -   {dur}"
        return f"Session: {start} - {_clock(snap.stop_ts)}   ({dur})"


def _pct(x: Optional[float]) -> str:
    return "--" if x is None else f"{x * 100:.0f}%"


def _lr(t) -> str:
    return "--" if t is None else f"{t[0] * 100:.0f}/{t[1] * 100:.0f}"


def _rate(x: Optional[float]) -> str:
    return "--" if x is None else f"{x:.1f}"


def _signed(x: Optional[float]) -> str:
    """A signed bias value (b > 0 = left-biased), or '--' when undefined."""
    return "--" if x is None else f"{x:+.2f}"


def _side(side: Optional[str]) -> str:
    return {"left": "L", "right": "R"}.get(side, "")


def _clock(ts: Optional[float]) -> str:
    return "--" if ts is None else time.strftime("%H:%M:%S", time.localtime(ts))


def _duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "--"
    total = int(max(0.0, seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"
