"""
experiment_control.py - extensible experiment-control GUI for the T-maze rig.

Connects to the rig broker (rig_broker.py) via RigClient and hosts a set of
modules in a tabbed notebook. The first module is a live maze illustration
(rig_view.RigView). The Rig view tab has two columns. The left column holds
the schematic and, under it, a scrolling tools column (ScrollPanel): a
"Solenoid test" bar fires R<port><sol>,<ms> commands (the pulse width is
configurable, default MANUAL_PULSE_MS) so you can map each solenoid by watching
which physical valve clicks and which marker flashes in Rig view, the reward
and lick counts, a "Training mode" bar switches the firmware to Free Roam
(locked during a session), and a collapsed "Audio cue test" plays host-driven
tones (CUE_ON / CUE_OFF) through the speakers so they can be checked without
running a trial. The right column holds the camera, then the trial ribbon,
behavior readout and trial controls, with the "Session" panel at the bottom; it
starts/stops recording everything (camera + Phase 3) under one shared session
id + manifest (ADR-0048). The status bar, the Session panel and the camera's
recording rows are packed before the parts that may shrink, so a short window
clips the tools and the preview first (ADR-0329). Both the
tmaze_test and cue-guided-task sketches ack with SOL lines and honor the
per-pulse duration, so the buttons work under either (cue-guided-task fires
non-blocking and in any mode). Future modules (reward control, trial
monitor, ...) drop in by adding an entry to TABS; each module only needs:

    widget() -> a Tk widget to place in its tab
    apply(line: str) -> None  to handle each serial line
    close() -> None           (optional) to release resources on app exit

A TABS entry is (title, [factory, ...]); modules listed together share one tab,
packed left-to-right. An optional third element - a list of sub-tab labels
parallel to the factories - nests those modules as sub-tabs of an inner notebook
instead (the "Setup" tab groups Tracking + Maze state this way; ADR-0053). The
first tab places the live maze schematic
(rig_view.RigView) beside the camera preview/recording (camera_view.CameraView).
The Camera module uses the optional close() hook to stop its threads and finalize
any in-progress recording when the window closes.

NOTE: rig_broker.py must already be running. Use start_rig.bat to launch the
broker and GUIs together, or run "python rig_broker.py" first.

Run from os_code_t_maze/host/:
    python experiment_control.py
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Optional

from tmaze import paths
from tmaze.core import protocol
from tmaze.core import config_problems
from tmaze.core import runtime_errors
from tmaze.core import cue_calibration
from tmaze.core.cue_command import (
    AM_HZ_MAX, AM_HZ_MIN, FAST_LABEL, SLOW_LABEL, am_cue_on, format_rate,
    parse_am_rate)
from tmaze.io.cpu_affinity import pin_off_avoided
from tmaze.io.rig_io import RigClient
from tmaze.ui.rig_view import RigView
from tmaze.ui.cue_calibration_view import phase3_am_rates
from tmaze.ui.camera_view import (CameraView, DEFAULT_OUTPUT_DIR, ORIENTATION,
                         UNDISTORT_ALPHA, CALIBRATION_PATH)
from tmaze.core.session.rig_readouts import water_lines
from tmaze.core.session.session_start import FREEROAM_TOKENS
from tmaze.core.rig_config import load_rig_config, RigConfig
from tmaze.io.rig_process import find_rig_pids, rig_session_id, taskkill
from tmaze.io import single_instance
from tmaze.core.line_router import LineRouter
from tmaze.ui.scroll_panel import ScrollPanel
from tmaze.ui.tooltips import tip

# Markerless tracker + its control tab are optional (need opencv/numpy/pillow);
# guard the imports so the GUI still runs if they're missing.
try:
    from tmaze.vision.tracker import RatTracker
    _TRACKER_ERR = None
except Exception as e:  # pragma: no cover - depends on host environment
    RatTracker = None  # type: ignore
    _TRACKER_ERR = f"{type(e).__name__}: {e}"
try:
    from tmaze.ui.tracker_view import TrackerControlView
except Exception as e:  # pragma: no cover
    TrackerControlView = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Position-based rules engine tab (consumes the tracker + landmarks; actuates
# reward via the broker). Optional; guarded so a missing dep never breaks the
# GUI. See docs/decisions/0023.
try:
    from tmaze.ui.rules_view import RulesControlView
except Exception as e:  # pragma: no cover
    RulesControlView = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Maze-state tab (consumes the tracker; reduces the centroid to a discrete
# per-tick maze state + zone editor). Optional; guarded like the tabs above.
# See docs/decisions/0025.
try:
    from tmaze.ui.maze_state_view import MazeStateControlView
except Exception as e:  # pragma: no cover
    MazeStateControlView = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Cue calibration subtab (Setup): balance HIGH vs LOW speaker loudness AND correct
# the emitted frequency, saved to host/cue_calibration.json (auto-applied to Phase
# 3 + the speaker test). Pure Tk + the broker send; no tracker/camera. See
# docs/decisions/0125 (volume) and 0148 (frequency).
try:
    from tmaze.ui.cue_calibration_view import CueCalibrationView
except Exception:  # pragma: no cover
    CueCalibrationView = None  # type: ignore
# Valves & cues subtab (Setup): the daily line flush and a speaker check, kept
# apart from the Solenoid test's reward width. See docs/decisions/0333.
try:
    from tmaze.ui.valves_cues_view import ValvesCuesView
except Exception:  # pragma: no cover
    ValvesCuesView = None  # type: ignore
# Phase 3 tab: the host-owned cued task (firmware = actuator). Composes the cue
# gate + trial FSM over the shared pipeline; drives CUE_ON,<kind>,<hz> / reward.
# Optional; guarded like the tabs above. See docs/decisions/0046.
try:
    from tmaze.ui.phase3_controller import Phase3ControlView
except Exception as e:  # pragma: no cover
    Phase3ControlView = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Task tab: groups the Rules + Phase 3 controllers under one tab with an
# exclusive selector and the single shared Animal ID field (ADR-0053 phase 4).
# Pure Tk container; guarded like the tabs above. See docs/decisions/0053.
try:
    from tmaze.ui.task_view import TaskControlView
except Exception as e:  # pragma: no cover
    TaskControlView = None  # type: ignore
# Shared reward seam: one RewardDispatcher owns the global rate backstop, the
# pulse/volume record, and the R<port> send for BOTH task controllers (Rules +
# Phase 3), so a reward is handled identically whichever task drove it. Stdlib
# only; guarded like the tabs above. See docs/decisions/0054 (FW-0019).
try:
    from tmaze.core.reward.reward_dispatcher import RewardCancelled, RewardDispatcher
except Exception:  # pragma: no cover
    RewardDispatcher = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Session tab: a thin orchestrator that starts/stops the recorders together and
# writes a shared session manifest (docs/decisions/0048). Needs no tracker (just
# tk + the recorders' public seams), so it is guarded on its own import only.
try:
    from tmaze.ui.session_controller import SessionControlView
except Exception:  # pragma: no cover
    SessionControlView = None  # type: ignore
# Live Phase 2a behavior readout: a read-only tracker consumer in the Rig view's
# right column. Optional; guarded like the tabs above.
# See docs/decisions/0032.
try:
    from tmaze.ui.behavior_view import BehaviorView
except Exception as e:  # pragma: no cover
    BehaviorView = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"
# Trial ribbon (recent / current / upcoming trials): the shared Phase 3 strip,
# shown on the Rig view too so the current trial is visible during a run without
# switching tabs. Reads the published Phase 3 snapshot. Optional; guarded like
# the tabs above. See docs/decisions/0057.
try:
    from tmaze.ui.trial_ribbon_view import TrialRibbonView
except Exception:  # pragma: no cover
    TrialRibbonView = None  # type: ignore
# Trial-control buttons (Skip / +Trials / Pause): the
# operator's steering controls for a live Phase 3 run, in the empty area beside
# the ribbon + live-stats panels on the Rig view. Wired to the live Phase 3
# controller. Optional; guarded like the tabs above. See docs/decisions/0058.
try:
    from tmaze.ui.trial_control_bar import TrialControlBar
except Exception:  # pragma: no cover
    TrialControlBar = None  # type: ignore
# The camera-led Rig view (--layout camera): header, port-signal overlays,
# readouts and the spatial ribbon. Guarded like the tabs above; without them
# the familiar layout is used. See docs/decisions/0330.
try:
    from tmaze.ui.rig_camera_layout import (PortSignals, RigHeader, RigReadouts,
                                            report_once)
    from tmaze.ui.spatial_ribbon_view import SpatialRibbonView
    from tmaze.core.session.port_counts import PortCounts
    _CAMERA_LAYOUT_ERR = None
except Exception as e:  # pragma: no cover
    PortSignals = RigHeader = RigReadouts = SpatialRibbonView = None  # type: ignore
    PortCounts = None  # type: ignore
    _CAMERA_LAYOUT_ERR = f"{type(e).__name__}: {e}"
# Metrics tab: a live session strip above the session traces (ADR-0114) and the
# trial-by-trial choice raster (ADR-0127), both on one trial axis (ADR-0338).
# Reads the published Phase 3 snapshot (pull mode). Optional; guarded like the
# tabs above (matplotlib is guarded inside the plot views). It shares helpers
# with the camera layout, so a failure there is reported rather than silently
# dropping the plots.
try:
    from tmaze.ui.metrics_tab import MetricsSessionStrip, MetricsTab
except Exception as e:  # pragma: no cover
    MetricsTab = MetricsSessionStrip = None  # type: ignore
    print(f"[experiment_control] Metrics tab unavailable: "
          f"{type(e).__name__}: {e}", file=sys.stderr)
# One shared maze-state pipeline (pure stdlib): a single estimator driven on the
# camera tracking worker that fans a RatState stream out to the three tabs above,
# replacing their per-tab estimators. Optional; guarded like the tabs above.
# See docs/decisions/0041.
try:
    from tmaze.vision.maze_pipeline import MazeStatePipeline
    from tmaze.core.maze_state import (
        MazeStateParams, ZoneMap, ZONES_PATH, load_zone_map,
    )
except Exception as e:  # pragma: no cover
    MazeStatePipeline = None  # type: ignore
    MazeStateParams = ZoneMap = None  # type: ignore
    ZONES_PATH = ""  # type: ignore
    load_zone_map = None  # type: ignore
    _TRACKER_ERR = _TRACKER_ERR or f"{type(e).__name__}: {e}"

# ================= CONFIG =================
BROKER_HOST = "127.0.0.1"
BROKER_PORT = 5555

# Audio-cue speaker-test tones. The HIGH/LOW frequencies mirror the Phase 3
# choice tones and the clamp range guards the DAC; all four match
# firmware/common/rig_config.h (TONE_HIGH_HZ / TONE_LOW_HZ / CUE_HZ_MIN /
# CUE_HZ_MAX). DEFAULT_CUE_BURST_MS is a host-side auto-off so a test tone
# doesn't play forever (it plays for the burst, then the host sends CUE_OFF).
CUE_TEST_HIGH_HZ = 8000   # TONE_HIGH_HZ
CUE_TEST_LOW_HZ = 4000    # TONE_LOW_HZ
CUE_HZ_MIN, CUE_HZ_MAX = 500, 20000
DEFAULT_CUE_BURST_MS = 500
# Amplitude-modulated noise tests (CUE_ON,<kind>,<rate>,<gain>,AM; ADR-0221/0222)
# play the FAST / SLOW rates from phase3.json, or a typed rate, at the saved
# noise level. The typed-rate box starts at this value.
DEFAULT_CUE_TEST_AM_HZ = 2

# Firmware pin map (single source of truth) - used to label the lick counters by
# port role. Degrades gracefully if the header can't be parsed. NOTE: trusts
# flashed == source (see rig_config.py) - reflash the Due after editing it.
_RIG_CFG = load_rig_config()
N_LICK = len(_RIG_CFG.lick_pins) if _RIG_CFG.ok and _RIG_CFG.lick_pins else 3

MODE_LABELS = {"FREEROAM": "Free Roam", "FULLTASK": "Full task"}


def mode_readout(mode: str) -> str:
    return f"Mode: {MODE_LABELS.get(mode, mode)}"


# Rig view layouts, chosen once at launch (docs/decisions/0330). Classic is the
# familiar two-column view; camera puts a full-height preview first.
LAYOUT_CLASSIC = "classic"
LAYOUT_CAMERA = "camera"
LAYOUTS = (LAYOUT_CLASSIC, LAYOUT_CAMERA)
# The camera layout keeps at least this much width for the readouts beside
# the preview.
CAMERA_SIDE_MIN_W = 720


def _size_camera_window(root: tk.Tk) -> None:
    # Give Windows a normal size *before* maximizing. Otherwise restoring by
    # dragging the title bar lets each preview image resize its own window
    # when the ribbon moves, which resizes the next image (ADR-0348).
    root.geometry(f"{root.winfo_screenwidth() * 9 // 10}x"
                  f"{root.winfo_screenheight() * 9 // 10}")
    try:
        root.state("zoomed")
    except tk.TclError:
        pass


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="python -m tmaze.ui.experiment_control",
        description="T-maze Experiment Control (normally launched by "
                    "start_rig.bat, after the serial broker).")
    ap.add_argument(
        "--layout", choices=LAYOUTS, default=LAYOUT_CLASSIC,
        help="Rig and Task layout, fixed for the life of the window: 'classic' "
             "(default, the familiar two columns) or 'camera' (full-height "
             "camera, spatial trial ribbon, readouts and Task overview; "
             "diagnostics on demand). See docs/decisions/0330 and 0349.")
    return ap.parse_args(argv)


class RewardTally:
    """Classic ledger readout and separate diagnostic echo count (ADR-0339)."""

    def __init__(self) -> None:
        self.total_var = tk.StringVar()
        self.detail_var = tk.StringVar()
        self.pulses = tk.IntVar()
        self.refresh(None)

    def refresh(self, session) -> None:
        try:
            readout = session.reward_readout() if session is not None else (None, "")
        except Exception as exc:
            runtime_errors.report("reward_readout", exc)
            readout = None, ""
        total, detail = water_lines(*readout)
        self.total_var.set(total)
        self.detail_var.set(detail)

    def add(self) -> None:
        self.pulses.set(self.pulses.get() + 1)

    def reset(self) -> None:
        # A diagnostic reset or mode switch must never erase session water.
        self.pulses.set(0)


class LickTally:
    """Per-port rising-edge lick counts for the current session."""

    def __init__(self, n_lick: int, rig_cfg: RigConfig) -> None:
        self._n = n_lick
        self._rig_cfg = rig_cfg
        self._counts = [0] * n_lick
        self.vars = [tk.StringVar() for _ in range(n_lick)]
        self.reset()

    def _name(self, i: int) -> str:
        role = self._rig_cfg.lick_role(i) if self._rig_cfg.ok else None
        return f"L{i} ({role})" if role else f"L{i}"

    def reset(self) -> None:
        for i in range(self._n):
            self._counts[i] = 0
        self._render()

    def add(self, i: int) -> None:
        if 0 <= i < self._n:
            self._counts[i] += 1
            self._render()

    def _render(self) -> None:
        for i in range(self._n):
            self.vars[i].set(f"{self._name(i)}: {self._counts[i]}")


# How often (ms) the mode bar re-checks whether a session is recording, to grey
# out Free Roam (docs/decisions/0239).
MODE_LOCK_POLL_MS = 500


def mode_switch_allowed(session_active: Callable[[], bool]) -> bool:
    """A MODE switch restarts the Due's session clock without logging a reset,
    so it is refused while a session is recording (docs/decisions/0239)."""
    try:
        return not session_active()
    except Exception:
        return True


# The two links between the Task tab and the Session panel that make the Task
# tab's Procedure list the session mode (docs/decisions/0245, 0332). Kept as
# module-level functions, outside main(), so a headless test can check them:
# with either link missing, every session would be recorded as Phase 3.
def send_task_command(client, session_ref: dict, cmd: str) -> bool:
    """Recheck the same positive permission under the socket lock (ADR-0299)."""
    if cmd in ("CUE_OFF", "CUE,BEAM", "VERSION"):
        return client.send(cmd)
    owner = session_ref.get("session")
    permission = getattr(owner, "command_permission", None)
    permit = permission() if callable(permission) else None

    def permitted():
        if (permit is not None and owner is session_ref.get("session")
                and owner.command_permission() is permit):
            return True
        if cmd.startswith("R"):
            # Distinguish cancellation here from a failed socket write.
            raise RewardCancelled()
        return False

    return client.send(cmd, may_send=permitted)


def session_recording(session_ref: dict) -> bool:
    """Whether the Session panel in ``session_ref["session"]`` is recording.
    The Task tab asks this to lock its Procedure list; the panel is built
    after the Task tab, so it is looked up at call time. False until it exists."""
    session = session_ref.get("session")
    if session is None or not hasattr(session, "is_active"):
        return False
    return bool(session.is_active())


def rules_limit_reached(task_tab) -> Optional[dict]:
    """The Rules tab's session limit once reached in a recording, for the
    Rig-view banner (docs/decisions/0273); None when there is no Rules tab,
    no recording or no limit reached, or the tab raised."""
    rules = getattr(task_tab, "rules", None)
    if rules is None:
        return None
    try:
        return rules.limit_reached()
    except Exception:
        return None


def session_task_wiring(task_tab) -> dict:
    """The Session panel arguments that come from the Task tab: its Rules
    controller, the getter for the selected session mode and the fresh
    procedure choice (docs/decisions/0332). All None when the Task tab (or
    that part of it) wasn't built, which the panel treats as "Phase 3
    sessions only"."""
    return {
        "rules": getattr(task_tab, "rules", None),
        "session_mode": getattr(task_tab, "session_mode", None),
        "procedure_problem": getattr(task_tab, "procedure_problem", None),
        "session_ended": getattr(task_tab, "clear_procedure", None),
    }


def gather_config_inputs(cam, tracker, pipeline, tracker_view) -> dict:
    """Runtime bits for the per-session config snapshot (ADR-0072) that don't
    live in a host/*.json: extra files to copy (lens calibration, .pfs, tracker
    and blocker models, head_net.json) + live values (camera transform and
    settings, tracker / maze params). session_config finds the host/*.json
    itself. Any argument may be None (that part wasn't built), and every read
    is guarded so a snapshot never breaks Session Start."""
    files = {}
    params = {}
    try:
        params["camera"] = {"orientation": ORIENTATION,
                            "undistort_alpha": UNDISTORT_ALPHA}
        # Hash the calibration ACTUALLY loaded into the camera (P5,
        # docs/decisions/0180), so a "Load calibration..." file is what the
        # snapshot records; fall back to the default constant when none is
        # loaded (or the camera isn't up).
        calib_path = None
        if cam is not None:
            try:
                calib_path = cam.current_calibration_path()
            except Exception:
                calib_path = None
        calib_path = calib_path or CALIBRATION_PATH
        if calib_path:
            files["camera_calibration.json"] = calib_path
        # Exposure / gain / frame-rate setting as read off the camera,
        # and the .pfs it loaded, if any (WP-3C4).
        if cam is not None:
            params["camera"]["settings"] = cam.camera_settings()
            pfs = cam.current_pfs_path()
            if pfs and os.path.isfile(pfs):
                files["pfs_" + os.path.basename(pfs)] = pfs
    except Exception:
        pass
    if tracker is not None:
        try:
            params["tracker"] = dataclasses.asdict(tracker.get_params())
        except Exception:
            pass
        # The learned head network's description, when it runs
        # (the sidecar header names the .onnx and its SHA-256).
        try:
            if tracker.get_head() is not None:
                from tmaze.vision.head_live import default_model_path
                hj = os.path.join(os.path.dirname(default_model_path()),
                                  "head_net.json")
                if os.path.isfile(hj):
                    files["head_net.json"] = hj
        except Exception:
            pass
    if pipeline is not None:
        try:
            params["maze_state"] = dataclasses.asdict(pipeline.params)
            # The fast view is the one that fires cues and rewards
            # (ADR-0042); maze_state above is the debounced display one.
            params["maze_state_fast"] = dataclasses.asdict(pipeline.fast_params)
        except Exception:
            pass
    if tracker_view is not None:
        try:
            mp = tracker_view.active_model_path()
            if mp and os.path.isfile(mp):
                files["model_" + os.path.basename(mp)] = mp
            bp = tracker_view.active_blocker_model_path()
            if bp and os.path.isfile(bp):
                files["blocker_model_" + os.path.basename(bp)] = bp
        except Exception:
            pass
    return {"files": files, "params": params}


def build_mode_controls(parent: tk.Misc, client: RigClient,
                        mode_var: tk.StringVar,
                        session_active: Callable[[], bool] = lambda: False,
                        *, task_overview=None) -> None:
    """Training-mode bar: the Free Roam switch + the current mode. The
    deprecated Full task button is gone (firmware/PROTOCOL.md; ADR-0239), and
    Free Roam is locked while a session is recording."""
    mode_frame = ttk.LabelFrame(
        parent, text="Training mode  -  switch the firmware to Free Roam")
    mode_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)

    def blocked() -> bool:
        if mode_switch_allowed(session_active):
            return False
        messagebox.showwarning(
            "Switch training mode",
            "Stop the session first.\n\nSwitching mode restarts the Due's "
            "clock, which would break this session's timing.")
        return True

    def confirm_and_send_free() -> None:
        if blocked():
            return
        confirmed = messagebox.askyesno(
            "Switch training mode",
            "Switch to Free Roam?\n\nThis (re)starts the session on the Due.")
        # A confirmation dialog runs a nested event loop. Recheck at send.
        if confirmed and not blocked():
            client.send("MODE,FREE")

    free_btn = ttk.Button(mode_frame, text="Free Roam",
                          command=confirm_and_send_free)
    free_btn.grid(row=0, column=0, padx=4, pady=4)
    tip(free_btn, "mode.free")
    mode_lbl = ttk.Label(mode_frame, textvariable=mode_var)
    mode_lbl.grid(row=0, column=1, sticky="w", padx=(12, 4), pady=4)
    tip(mode_lbl, "mode.label")
    if task_overview:
        # Both controls report the same firmware message. Clicking either
        # button does not update the mode (ADR-0349).
        task_overview.bind_mode(mode_var, {mode_readout(t) for t in FREEROAM_TOKENS},
                                confirm_and_send_free)

    def refresh_lock() -> None:
        try:
            allowed = mode_switch_allowed(session_active)
            free_btn.configure(state=tk.NORMAL if allowed else tk.DISABLED)
            mode_frame.after(MODE_LOCK_POLL_MS, refresh_lock)
            if task_overview:
                task_overview.lock(not allowed)
        except tk.TclError:
            pass                              # window closed
    refresh_lock()


def shutdown_rig(modules, stop_client: Callable[[], None], *,
                 stop_active_session: Optional[Callable[[], Optional[bool]]] = None,
                 kill_others: Optional[Callable[[], None]] = None) -> bool:
    """Shut the rig down in the one safe order (docs/decisions/0239):

    1. stop a recording session (summary + end anchor while everything runs);
    2. check for outstanding cue silence before closing any modules;
    3. disconnect from the broker - only now, so step 2's commands reach the Due;
    4. kill the other rig processes (Quit rig only).

    If Stop or silence fails, keep everything available for a retry
    (ADR-0287). Only after both succeed are remaining steps best effort."""
    def run(label, fn):
        try:
            return fn() is not False
        except Exception as exc:
            print(f"[experiment_control] shutdown: {label} failed: {exc}",
                  file=sys.stderr, flush=True)
            return False

    if stop_active_session is not None and not run("stop session", stop_active_session):
        return False
    # Closing even the first module may disable the operator's recovery path.
    modules = tuple(modules)
    for module in modules:
        prepare = getattr(module, "prepare_shutdown", None)
        if callable(prepare) and not run("prepare shutdown", prepare):
            return False
    for module in modules:
        closer = getattr(module, "close", None)
        if callable(closer):
            run(type(module).__name__, closer)
    run("broker disconnect", stop_client)
    if kill_others is not None:
        run("kill rig processes", kill_others)
    return True


# Starting width of the Solenoid-test pulse box (also used for drain/rinse):
# Cohort 1's task reward (70 uL of 10% sucrose at the center port, phase3.json),
# so one default reward-spout click is one reward. docs/decisions/0238.
MANUAL_PULSE_MS = 365
# How often (ms) the panel re-reads the toggle, greyed buttons and uL hint.
SOLENOID_POLL_MS = 500


def run_tracking_startup(tracker_view, profile: str) -> None:
    """Apply ``profile``'s optional ``tracking_startup`` block to the Tracking
    tab, or show why it cannot be read (docs/decisions/0335). A profile with
    no block changes nothing."""
    from tmaze.core import tracking_startup
    try:
        prof = paths.active_experimenter_profile()
    except paths.ExperimenterProfileError:
        return                      # the launch check already refused this
    if prof is None:
        return
    try:
        startup = tracking_startup.parse(prof.tracking_startup, profile)
    except tracking_startup.TrackingStartupError as e:
        tracker_view.show_startup_error(profile, str(e))
        return
    if startup is not None:
        try:
            tracker_view.apply_startup(startup, profile)
        except Exception as e:
            tracker_view.show_startup_error(profile, f"{type(e).__name__}: {e}")


class LazyClient:
    """The broker client for a panel built before the client exists: each
    call looks it up then."""

    def __init__(self, getter):
        self._getter = getter

    def send(self, cmd, **kwargs):
        return self._getter().send(cmd, **kwargs)

    def last_send_uncertain(self):
        return self._getter().last_send_uncertain()


def press_solenoid(client, session, port: int, sol: int, ms: int) -> str:
    """One Solenoid-test press; returns the panel's status text ("" = sent).

    With the Session panel built, the press goes through it so it is checked
    against the recording and recorded there (docs/decisions/0084, 0257,
    0307). Before then it is a plain send."""
    if session is not None and hasattr(session, "operator_press"):
        try:
            return session.operator_press(
                port, sol, ms, send=client.send,
                uncertain=getattr(client, "last_send_uncertain", None))
        except Exception as exc:
            runtime_errors.report("manual_pulse", exc, prefix="manual press: ")
            return f"R{port}{sol}: press not recorded ({exc}); check the session"
    try:
        sent = client.send(f"R{port}{sol},{ms}") is not False
    except Exception:
        sent = False
    return "" if sent else (f"R{port}{sol} NOT SENT (broker link down) - "
                            "no pulse, no water counted")


def build_solenoid_panel(parent: tk.Misc, client: RigClient, session=None) -> None:
    """Solenoid mapping helper: fire R<port><sol> and watch Rig view markers.

    ``session`` returns the Session panel (or None before it is built). Every
    press goes through it: during a recording it is the one place a manual
    delivery is checked and recorded (docs/decisions/0084, 0238, 0257, 0307).
    The "Allow uncalibrated reward valves" box is off at every Start and
    Stop; while it is off, an uncalibrated reward valve is greyed out during
    an experimental recording. Drain and rinse are never greyed out. The
    pulse width goes back to one reward (365 ms) at every Start
    (docs/decisions/0333)."""
    sol_frame = ttk.LabelFrame(
        parent,
        text="Solenoid test  -  fire R<port><sol>, watch the valve and its marker")
    sol_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)

    pulse_var = tk.StringVar(value=str(MANUAL_PULSE_MS))
    send_status_var = tk.StringVar(value="")
    allow_var = tk.BooleanVar(value=False)
    hint_var = tk.StringVar(value="")
    buttons = {}
    seen_starts = {"n": None}

    def owner():
        return session() if callable(session) else None

    def pulse_ms() -> int:
        try:
            ms = int(pulse_var.get().strip())
        except ValueError:
            ms = MANUAL_PULSE_MS
        return max(1, min(5000, ms))

    def send_sol(port: int, sol: int) -> None:
        refresh()       # a Start since the last poll resets the width first
        ms = pulse_ms()
        pulse_var.set(str(ms))
        send_status_var.set(press_solenoid(client, owner(), port, sol, ms))
        refresh()

    def set_allow() -> None:
        s = owner()
        if s is not None and hasattr(s, "set_allow_uncalibrated"):
            s.set_allow_uncalibrated(allow_var.get())
        refresh()

    def reset_width_at_start(s) -> None:
        # Back to one reward at every Start, so a priming width left in the
        # box never becomes a rat's manual reward (docs/decisions/0333).
        counter = getattr(s, "start_count", None)
        if counter is None:
            return
        key = (id(s), counter())
        if key != seen_starts["n"] and (seen_starts["n"] is not None or key[1] > 0):
            pulse_var.set(str(MANUAL_PULSE_MS))
        seen_starts["n"] = key

    def refresh() -> None:
        s = owner()
        if s is None or not hasattr(s, "valve_blocked"):
            return
        try:
            reset_width_at_start(s)
            allow_var.set(bool(s.allow_uncalibrated()))
            for (port, sol), btn in buttons.items():
                btn.state(["disabled"] if s.valve_blocked(port, sol) else ["!disabled"])
            hint = s.valve_hint(pulse_ms())
            hint_var.set(f"= {hint}" if hint else "= no calibrated reward valve")
        except Exception:
            pass

    def poll() -> None:
        refresh()
        try:
            sol_frame.after(SOLENOID_POLL_MS, poll)
        except tk.TclError:
            pass

    headers = ("", "reward", "reward", "reward", "drain", "rinse")
    header_tips = (None, "sol.header.reward", "sol.header.reward",
                   "sol.header.reward", "sol.header.drain", "sol.header.rinse")
    for col, text in enumerate(headers):
        hdr = ttk.Label(sol_frame, text=text, font=("TkDefaultFont", 8))
        hdr.grid(row=0, column=col, padx=2, pady=(2, 0))
        if header_tips[col]:
            tip(hdr, header_tips[col])
    port_rows = (("Left", 0), ("Right", 1), ("Center / start", 2))
    for row, (port_name, port) in enumerate(port_rows, start=1):
        ttk.Label(sol_frame, text=f"{port_name} (port {port}):").grid(
            row=row, column=0, sticky="w", padx=(6, 8), pady=2)
        for sol in range(5):
            btn = ttk.Button(sol_frame, text=f"R{port}{sol}", width=5,
                             command=lambda p=port, s=sol: send_sol(p, s))
            btn.grid(row=row, column=sol + 1, padx=2, pady=2)
            tip(btn, "sol.button", port=port, sol=sol)
            if sol < 3:
                buttons[(port, sol)] = btn

    ttk.Label(sol_frame, text="Pulse (ms):").grid(
        row=4, column=0, sticky="e", padx=(6, 8), pady=(6, 4))
    pulse_spin = ttk.Spinbox(sol_frame, from_=1, to=5000, increment=10, width=6,
                             textvariable=pulse_var)
    pulse_spin.grid(row=4, column=1, columnspan=2, sticky="w", pady=(6, 4))
    tip(pulse_spin, "sol.pulse")
    ttk.Label(sol_frame, text="per click (<= 5000)", font=("TkDefaultFont", 8)).grid(
        row=4, column=3, columnspan=3, sticky="w", pady=(6, 4))
    send_status = ttk.Label(sol_frame, textvariable=send_status_var,
                            foreground="#c00000")
    send_status.grid(row=5, column=0, columnspan=6, sticky="w", padx=6, pady=(0, 4))

    def show_send_status(*_args) -> None:
        if send_status_var.get():
            send_status.grid()
        else:
            send_status.grid_remove()

    send_status_var.trace_add("write", show_send_status)
    show_send_status()
    ttk.Label(sol_frame, textvariable=hint_var, font=("TkDefaultFont", 8),
              wraplength=420, justify="left").grid(
        row=6, column=0, columnspan=6, sticky="w", padx=6)
    allow = ttk.Checkbutton(sol_frame, text="Allow uncalibrated reward valves",
                            variable=allow_var, command=set_allow)
    allow.grid(row=7, column=0, columnspan=6, sticky="w", padx=6, pady=(0, 4))
    tip(allow, "sol.allow_uncalibrated")
    poll()


def build_cue_panel(parent: tk.Misc, client: RigClient) -> None:
    """Speaker-test helper: play a host-driven cue tone (CUE_ON / CUE_OFF).

    Mirrors the solenoid test bar but for the audio cues: each button plays a
    tone through the rig speakers so the speakers (and the matching Open Ephys
    tone TTL) can be checked without running a trial. Uses PROTOCOL v6's
    host-supplied tone identity (CUE_ON,<kind>,<hz>), which works in any mode.
    The "AM noise" buttons play the amplitude-modulated noise cue instead
    (ADR-0221): FAST / SLOW at phase3.json's rates (re-read on each press), and
    "Play AM" at the typed rate, all at the saved noise level (ADR-0222).
    """
    cue_frame = ttk.LabelFrame(
        parent,
        text="Audio cue test  -  play a tone through the speakers (CUE_ON / CUE_OFF)")
    cue_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)

    kind_var = tk.StringVar(value="CHOICE")
    burst_var = tk.StringVar(value=str(DEFAULT_CUE_BURST_MS))
    custom_var = tk.StringVar(value=str(CUE_TEST_HIGH_HZ))
    am_custom_var = tk.StringVar(value=str(DEFAULT_CUE_TEST_AM_HZ))
    # One pending auto-off timer id, so a new press (or Stop) cancels the old one
    # instead of leaving a stale CUE_OFF that would cut a fresh tone short.
    pending = {"after_id": None}

    def stop() -> None:
        if pending["after_id"] is not None:
            parent.after_cancel(pending["after_id"])
            pending["after_id"] = None
        client.send("CUE_OFF")

    def play(hz: int) -> None:
        hz = max(CUE_HZ_MIN, min(CUE_HZ_MAX, hz))
        # The firmware no-ops CUE_ON while a tone is already playing, so stop
        # any current/pending tone first, then start the new one. Apply the saved
        # per-cue volume balance AND frequency correction so the test bar previews
        # what Phase 3 will play (the "Cue calibration" Setup subtab is where both
        # are tuned; ADR-0125/0148). Gain is keyed by the TARGET freq.
        stop()
        cf = cue_calibration.commanded_hz_for(hz) or hz
        client.send(f"CUE_ON,{kind_var.get()},{cf},{cue_calibration.gain_pct_for(hz)}")
        schedule_stop()

    def play_am(rate_hz: float) -> None:
        stop()
        client.send(am_cue_on(kind_var.get(), rate_hz,
                              cue_calibration.noise_gain_pct()))
        schedule_stop()

    def play_am_preset(fast: bool) -> None:
        rates = refresh_am_buttons()
        play_am(rates[0] if fast else rates[1])

    def play_am_custom() -> None:
        hz = parse_am_rate(am_custom_var.get(), DEFAULT_CUE_TEST_AM_HZ)
        am_custom_var.set(format_rate(hz))
        play_am(hz)

    def schedule_stop() -> None:
        raw = burst_var.get().strip()
        try:
            ms = int(raw)
        except ValueError:
            ms = DEFAULT_CUE_BURST_MS
        ms = max(1, min(5000, ms))
        burst_var.set(str(ms))
        pending["after_id"] = parent.after(ms, stop)

    def play_custom() -> None:
        raw = custom_var.get().strip()
        try:
            hz = int(raw)
        except ValueError:
            hz = CUE_TEST_HIGH_HZ
        hz = max(CUE_HZ_MIN, min(CUE_HZ_MAX, hz))
        custom_var.set(str(hz))
        play(hz)

    # Row 0: preset tones + Stop.
    high_btn = ttk.Button(cue_frame, text=f"HIGH ({CUE_TEST_HIGH_HZ} Hz)",
                          command=lambda: play(CUE_TEST_HIGH_HZ))
    high_btn.grid(row=0, column=0, padx=4, pady=(4, 2))
    tip(high_btn, "cue.high")
    low_btn = ttk.Button(cue_frame, text=f"LOW ({CUE_TEST_LOW_HZ} Hz)",
                         command=lambda: play(CUE_TEST_LOW_HZ))
    low_btn.grid(row=0, column=1, padx=4, pady=(4, 2))
    tip(low_btn, "cue.low")
    stop_btn = ttk.Button(cue_frame, text="Stop", command=stop)
    stop_btn.grid(row=0, column=2, padx=4, pady=(4, 2))
    tip(stop_btn, "cue.stop")
    am_buttons = []
    for col, fast in ((3, False), (4, True)):
        am_btn = ttk.Button(cue_frame, command=lambda f=fast: play_am_preset(f))
        am_btn.grid(row=0, column=col, padx=4, pady=(4, 2))
        tip(am_btn, "cue.am")
        am_buttons.append(am_btn)

    def refresh_am_buttons():
        fast_hz, slow_hz = phase3_am_rates()
        am_buttons[0].configure(text=f"AM {SLOW_LABEL} {format_rate(slow_hz)} Hz")
        am_buttons[1].configure(text=f"AM {FAST_LABEL} {format_rate(fast_hz)} Hz")
        return fast_hz, slow_hz

    refresh_am_buttons()

    # Row 1: custom frequency.
    ttk.Label(cue_frame, text="Custom (Hz):").grid(
        row=1, column=0, sticky="e", padx=(6, 8), pady=2)
    custom_spin = ttk.Spinbox(cue_frame, from_=CUE_HZ_MIN, to=CUE_HZ_MAX,
                              increment=100, width=7, textvariable=custom_var)
    custom_spin.grid(row=1, column=1, sticky="w", pady=2)
    tip(custom_spin, "cue.custom")
    play_btn = ttk.Button(cue_frame, text="Play", command=play_custom)
    play_btn.grid(row=1, column=2, padx=4, pady=2)
    tip(play_btn, "cue.play")
    am_custom = ttk.Frame(cue_frame)
    am_custom.grid(row=1, column=3, columnspan=2, sticky="w", padx=4, pady=2)
    ttk.Label(am_custom, text="Custom AM (Hz):").pack(side=tk.LEFT, padx=(0, 4))
    am_spin = ttk.Spinbox(am_custom, from_=AM_HZ_MIN, to=AM_HZ_MAX, increment=0.5,
                          width=7, textvariable=am_custom_var)
    am_spin.pack(side=tk.LEFT)
    tip(am_spin, "cue.am_custom")
    am_play_btn = ttk.Button(am_custom, text="Play AM", command=play_am_custom)
    am_play_btn.pack(side=tk.LEFT, padx=4)
    tip(am_play_btn, "cue.am_play")

    # Row 2: cue kind + burst duration (the two shared settings).
    ttk.Label(cue_frame, text="Cue kind:").grid(
        row=2, column=0, sticky="e", padx=(6, 8), pady=(2, 4))
    kind_combo = ttk.Combobox(cue_frame, textvariable=kind_var, width=8,
                              state="readonly", values=("CHOICE", "RETURN"))
    kind_combo.grid(row=2, column=1, sticky="w", pady=(2, 4))
    tip(kind_combo, "cue.kind")
    ttk.Label(cue_frame, text="Burst (ms):").grid(
        row=3, column=0, sticky="e", padx=(6, 8), pady=(2, 4))
    burst_spin = ttk.Spinbox(cue_frame, from_=1, to=5000, increment=50, width=6,
                             textvariable=burst_var)
    burst_spin.grid(row=3, column=1, sticky="w", pady=(2, 4))
    tip(burst_spin, "cue.burst")
    ttk.Label(cue_frame, text="auto-off (<= 5000)", font=("TkDefaultFont", 8)).grid(
        row=3, column=2, sticky="w", pady=(2, 4))


class SessionTallyGate:
    """Session-only counting for the classic pulse and lick diagnostics
    panels (docs/decisions/0336): the tallies reset when Start opens a
    recording and count only until Stop, so a Setup flush or a test pulse
    between sessions is not added. The last session's totals stay up after
    Stop."""

    def __init__(self, session_getter: Callable[[], object], tallies) -> None:
        self._session = session_getter
        self._tallies = tuple(tallies)
        self._seen = None

    def counting(self) -> bool:
        s = self._session()
        if s is None:
            return False
        counter = getattr(s, "start_count", None)
        key = (id(s), counter() if counter is not None else 0)
        if self._seen is not None and key != self._seen:
            for tally in self._tallies:
                tally.reset()
        self._seen = key
        return bool(getattr(s, "is_active", lambda: False)())


def build_reward_panel(parent: tk.Misc, tally: RewardTally) -> None:
    reward_frame = ttk.LabelFrame(
        parent,
        text="Estimated session water  -  Start to Stop")
    reward_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
    ttk.Label(reward_frame, text="Total:").grid(
        row=0, column=0, sticky="e", padx=(6, 4), pady=4)
    reward_total_lbl = ttk.Label(reward_frame, textvariable=tally.total_var,
                                 font=("TkDefaultFont", 10, "bold"))
    reward_total_lbl.grid(row=0, column=1, sticky="w", padx=(0, 16), pady=4)
    tip(reward_total_lbl, "reward.total")
    reward_detail_lbl = ttk.Label(reward_frame, textvariable=tally.detail_var,
                                  font=("TkDefaultFont", 9), justify="left")
    reward_detail_lbl.grid(row=1, column=0, columnspan=5, sticky="w", padx=6, pady=4)
    tip(reward_detail_lbl, "reward.detail")
    ttk.Label(reward_frame, text="Pulse echoes:").grid(row=0, column=2)
    ttk.Label(reward_frame, textvariable=tally.pulses).grid(row=0, column=3, padx=4)
    reward_reset_btn = ttk.Button(reward_frame, text="Reset pulses", command=tally.reset)
    reward_reset_btn.grid(row=0, column=4, sticky="e", padx=4, pady=4)
    tip(reward_reset_btn, "reward.reset")


def build_lick_panel(parent: tk.Misc, tally: LickTally) -> None:
    lick_frame = ttk.LabelFrame(
        parent,
        text="Lick counts  -  rising edges this session, Start to Stop")
    lick_frame.pack(side=tk.TOP, fill=tk.X, padx=4, pady=4)
    for i in range(tally._n):
        lick_lbl = ttk.Label(lick_frame, textvariable=tally.vars[i],
                             font=("TkDefaultFont", 10, "bold"))
        lick_lbl.grid(row=0, column=i, sticky="w", padx=(6, 16), pady=4)
        tip(lick_lbl, "lick.count", index=i)
    lick_reset_btn = ttk.Button(lick_frame, text="Reset", command=tally.reset)
    lick_reset_btn.grid(row=0, column=tally._n, sticky="e", padx=4, pady=4)
    tip(lick_reset_btn, "lick.reset")


def build_collapsed_section(parent: tk.Misc, title: str,
                            tip_key: Optional[str] = None) -> ttk.Frame:
    """A named, initially closed section for a seldom-used tool
    (docs/decisions/0329). Returns the body frame to build the tool in; the
    header button opens and closes it."""
    outer = ttk.Frame(parent)
    outer.pack(side=tk.TOP, fill=tk.X, pady=(4, 0))
    body = ttk.Frame(outer)
    header = ttk.Button(outer)
    header.pack(side=tk.TOP, anchor="w", padx=4)
    if tip_key:
        tip(header, tip_key)

    def show(is_open: bool) -> None:
        header.configure(text=("\u25be " if is_open else "\u25b8 ") + title)
        if is_open:
            body.pack(side=tk.TOP, fill=tk.X)
        else:
            body.pack_forget()

    header.configure(command=lambda: show(not body.winfo_manager()))
    show(False)
    return body


# Red error badge (docs/decisions/0255): how often it re-reads the register, and
# its colours (white on red, readable on the Windows theme).
ERROR_BADGE_POLL_MS = 1000
_ERROR_BADGE_BG = "#c62828"
_ERROR_BADGE_FG = "white"


def build_error_badge(root: tk.Misc, status_label: tk.Misc) -> tk.Label:
    """A red bar just above the status bar while any background part of the rig
    has reported an error (``tmaze.core.runtime_errors``; docs/decisions/0255).
    Hidden when there is nothing to show; click it for the details and a Clear
    button. Clear and Session Start both keep the parts that are still broken.
    Returns the badge label."""
    badge = tk.Label(root, bg=_ERROR_BADGE_BG, fg=_ERROR_BADGE_FG,
                     font=("TkDefaultFont", 10, "bold"), anchor="w",
                     padx=6, pady=2, cursor="hand2")
    shown = {"on": False}

    def refresh() -> None:
        text = runtime_errors.badge_text()
        try:
            if text:
                badge.configure(text=text)
                if not shown["on"]:
                    badge.pack(side=tk.BOTTOM, fill=tk.X, after=status_label)
                    shown["on"] = True
            elif shown["on"]:
                badge.pack_forget()
                shown["on"] = False
        except tk.TclError:
            pass

    def poll() -> None:
        refresh()
        try:
            root.after(ERROR_BADGE_POLL_MS, poll)
        except tk.TclError:
            pass

    def show_details(_event=None) -> None:
        text = runtime_errors.details_text()
        if not text:
            return
        win = tk.Toplevel(root)
        win.title("Experiment Control - rig errors")
        box = tk.Text(win, wrap="word", width=96, height=22)
        box.insert("1.0", text)
        box.configure(state="disabled")
        box.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6, pady=6)
        bar = ttk.Frame(win)
        bar.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(0, 6))

        def clear() -> None:
            runtime_errors.clear(keep_ongoing=True)   # still broken stays red
            win.destroy()
            refresh()

        ttk.Button(bar, text="Clear", command=clear).pack(side=tk.RIGHT)
        ttk.Button(bar, text="Close", command=win.destroy).pack(
            side=tk.RIGHT, padx=(0, 6))

    badge.bind("<Button-1>", show_details)
    poll()
    return badge


CAMERA_PANELS = (("readouts", "Readouts"),
                 ("camera", "Camera & tracking"),
                 ("diagnostics", "Rig diagnostics"),
                 ("behavior", "Behavior detail"))


def task_controller(task, mode: Optional[str] = None):
    """The Task tab's controller for ``mode`` (default the selected mode,
    locked while a session records), or None for a mode without one."""
    from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES
    if task is None:
        return None
    if mode is None:
        mode = task.session_mode()
    if mode == MODE_PHASE3:
        return getattr(task, "phase3", None)
    if mode == MODE_RULES:
        return getattr(task, "rules", None)
    return None


def task_readers(task_getter, session):
    """``(task_mode, progress, limit_hit)`` getters for the chosen procedure,
    shared by the camera-led header and the Metrics strip."""
    def task_mode():
        task = task_getter()
        if task is None:
            return None
        choice = getattr(task, "choice", None)
        if session is not None and choice is not None and choice() is None:
            # Stop clears the choice. Session, not the last screen refresh,
            # knows whether there is still a result to show (ADR-0345).
            return session.header_state().get("mode") or task.session_mode()
        return task.session_mode()

    def progress():
        ctrl = task_controller(task_getter(), task_mode())
        fn = getattr(ctrl, "training_progress", None)
        return fn() if fn is not None else None

    def limit_hit():
        ctrl = task_controller(task_getter(), task_mode())
        fn = getattr(ctrl, "limit_reached", None)
        return fn() if fn is not None else None

    return task_mode, progress, limit_hit


def finish_camera_layout(cam: dict, *, session, camera, add_module,
                         phase3_state, phase3_ribbon_state, task_getter,
                         animal_getter, behavior_getter,
                         session_active, profile: str, quit_rig) -> None:
    """Fill the camera layout's frames (docs/decisions/0330). Every part only
    reads state; session and trial actions go through the same Session panel
    and trial-control callbacks as the classic layout."""
    from tmaze.core.phase3.spatial_ribbon import marked_trials
    from tmaze.core.session.session_meta import MODE_PHASE3

    panels = cam["panels"]
    panel_var = tk.StringVar(value="readouts")

    def show_panel(key: str) -> None:
        for frame in panels.values():
            frame.pack_forget()
        panels[key].pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        panel_var.set(key)

    for key, label in CAMERA_PANELS:
        btn = ttk.Radiobutton(cam["side_bar"], text=label, value=key,
                              variable=panel_var, style="Toolbutton",
                              command=lambda k=key: show_panel(k))
        btn.pack(side=tk.LEFT, padx=(0, 4))
        tip(btn, f"rig.panel.{key}")
    show_panel("readouts")
    cam["show_panel"] = show_panel

    task_mode, progress, limit_hit = task_readers(task_getter, session)

    header = RigHeader(cam["header"], animal_getter=animal_getter,
                       session_getter=lambda: session, progress_getter=progress,
                       limit_getter=limit_hit, camera_getter=lambda: camera,
                       profile=profile, on_quit=quit_rig)
    header.widget().pack(side=tk.TOP, fill=tk.X)
    add_module(header)

    readouts = RigReadouts(panels["readouts"], mode_getter=task_mode,
                           state_getter=phase3_state,
                           behavior_getter=behavior_getter,
                           progress_getter=progress,
                           session_getter=lambda: session)
    readouts.widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
    add_module(readouts)

    if camera is not None:
        center = (_RIG_CFG.lick_index_by_role.get("center") if _RIG_CFG.ok
                  else None)
        signals = PortSignals(camera.widget(), PortCounts(center),
                              session_active=session_active)
        add_module(signals)
        shown = ttk.Checkbutton(
            panels["camera"], text="Center licks / Valve pulses over the preview",
            variable=signals.shown_var,
            command=lambda: signals.set_shown(signals.shown_var.get()))
        shown.pack(side=tk.TOP, anchor="w", padx=6, pady=(6, 0))
        tip(shown, "rig.port_signals")

    def marks():
        if phase3_state() is None:  # never put the last recording's marks on a preview
            return ()
        fn = getattr(session, "marked_trial_indices", None)
        return marked_trials(fn()) if fn is not None else ()

    def place_ribbon(wide: bool) -> None:
        w = ribbon.widget()
        w.pack_forget()
        # Tk keeps an emptied frame at its last size; give the room back.
        for key in ("wide", "compact"):
            cam[key].configure(width=1, height=1)
        if task_mode() != MODE_PHASE3:
            return                      # shaping keeps the full-height frame
        w.pack(in_=cam["wide" if wide else "compact"], side=tk.TOP, fill=tk.X)
        w.lift()

    ribbon = SpatialRibbonView(cam["body"], state_getter=phase3_ribbon_state,
                               marks_getter=marks, on_width=place_ribbon,
                               wide=True)
    add_module(ribbon)
    shown_mode = {"mode": object()}

    def follow_mode() -> None:
        try:
            mode = task_mode()
            if mode != shown_mode["mode"]:
                shown_mode["mode"] = mode
                place_ribbon(ribbon.wide)
        except tk.TclError:
            return
        except Exception as exc:
            report_once("ribbon placement", exc)
        try:
            cam["body"].after(500, follow_mode)
        except tk.TclError:
            pass
    follow_mode()

    slot = getattr(session, "action_slot", None)
    if slot is not None:
        manual = ttk.Button(slot, text="Manual reward",
                            command=lambda: show_panel("diagnostics"))
        manual.pack(side=tk.LEFT, padx=(0, 10))
        tip(manual, "rig.manual_reward")
        make_bar = cam.get("make_ctrl_bar")
        if make_bar is not None:
            make_bar(slot, horizontal=True).widget().pack(side=tk.LEFT)


def select_tab(notebook, title: str) -> None:
    """Bring the top-level tab named ``title`` to the front."""
    for tab_id in notebook.tabs():
        if notebook.tab(tab_id, "text") == title:
            notebook.select(tab_id)


def finish_metrics_tab(metrics, *, session, camera, task_getter, make_ctrl_bar,
                       on_rig_view) -> None:
    """Add the session strip to the Metrics tab (docs/decisions/0338). Its
    Stop, Mark moment and Pause go through the Session panel and the same
    trial-control callbacks as the Rig view."""
    _mode, progress, limit_hit = task_readers(task_getter, session)
    make_pause = None
    if make_ctrl_bar is not None:
        def make_pause(parent):
            return make_ctrl_bar(parent, horizontal=True, keys=("pause",))
    strip = MetricsSessionStrip(
        metrics.strip_slot, session_getter=lambda: session,
        progress_getter=progress, limit_getter=limit_hit,
        camera_getter=lambda: camera, on_rig_view=on_rig_view,
        make_pause=make_pause)
    metrics.add_strip(strip)


def layout_fallback_text(layout: str, camera_error) -> str:
    """Why the requested camera layout is replaced by the classic one, for
    the operator, or "" when it is not."""
    if layout != LAYOUT_CAMERA or camera_error is None:
        return ""
    return (f"The camera layout could not be loaded ({camera_error}), so "
            "this window uses the classic layout. Follow the classic steps "
            "in the runbook, and report the error.")


def _pack_tab_module(widget, title: str, index: int, *, camera_layout: bool) -> None:
    # Camera Task decides whether to stack its cards from the available width
    # (ADR-0349). Give it the whole tab, not the scroll canvas's initial width.
    expand = index > 0 or title == "Metrics" or (camera_layout and title == "Task")
    widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=expand, padx=2, pady=2)


def main(argv=None) -> int:
    args = parse_args(argv)
    # One controlling window per PC, checked before anything is built
    # (docs/decisions/0330). Held until the process ends.
    instance = single_instance.acquire()
    if instance is None:
        refuse = tk.Tk()
        refuse.withdraw()
        messagebox.showerror(
            "Experiment Control unavailable",
            "Another window is open on this PC or exclusive control could not "
            "be verified. Check the rig PC and Remote Desktop sessions before "
            "trying again.", parent=refuse)
        refuse.destroy()
        return 1
    layout = args.layout
    layout_fallback = layout_fallback_text(layout, _CAMERA_LAYOUT_ERR)
    if layout_fallback:
        print(f"[experiment_control] {layout_fallback}", file=sys.stderr)
        layout = LAYOUT_CLASSIC
    camera_layout = layout == LAYOUT_CAMERA
    # Before any thread starts, so the camera, tracker and encoder threads all
    # stay off the faulty CPU core (docs/decisions/0240).
    pin_off_avoided(label="experiment_control")
    root = tk.Tk()
    root._tmaze_instance = instance     # keep the lock referenced
    if camera_layout:
        _size_camera_window(root)
    # Which experimenter's folders and rats this run uses (docs/decisions/0319).
    profile = paths.active_experimenter_profile_name()
    root.title("T-Maze Experiment Control - "
               + (f"experimenter profile {profile}" if profile else "No profile"))

    # Status bar, packed before the notebook so it and the red error badge
    # (packed just after it when shown) keep their rows when the window is
    # shorter than the tabs want; the notebook takes what is left
    # (docs/decisions/0329).
    status_var = tk.StringVar(value="Connecting...")
    status_label = ttk.Label(root, textvariable=status_var, anchor="w")
    status_label.pack(side=tk.BOTTOM, fill=tk.X)

    notebook = ttk.Notebook(root)
    notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

    # One shared RatTracker, injected into the camera (producer: runs process()
    # on its grab thread) and the Tracking tab (controller). The camera reference
    # is captured so the Tracking tab can read still frames / toggle tracking.
    tracker = None
    if RatTracker is not None:
        try:
            tracker = RatTracker()
        except Exception as e:
            print(f"[experiment_control] tracker unavailable: {e}", file=sys.stderr)
            tracker = None
    camera_ref = {}
    # The Task tab + its Phase 3 controller are captured (like the camera) so the
    # Session panel can read the shared animal id and arm/disarm Phase 3 / read
    # its data-file path for the manifest (ADR-0048/0053).
    task_ref = {}
    phase3_ref = {}
    # The shared reward dispatcher is captured (created inside make_task) so the
    # Session panel can push center R2's declared liquid to it as the active
    # liquid for per-fire volume accounting (ADR-0091, ADR-0306).
    dispatcher_ref = {}
    # The Session panel is captured too, so the behavior panel can read its
    # Start/Stop session clock for the Phase 3 session line (ADR-0060).
    session_ref = {}
    # The behavior panel is captured so the Session panel can read its Phase 3
    # locomotor/compliance snapshot for the end-of-session summary (ADR-0071).
    behavior_ref = {}

    # Trial controls and movement collection follow the actual controller.
    # It retains its table after Stop; only Session knows whether that table
    # still belongs on screen (ADRs 0342, 0345).
    def published_phase3():
        p3 = phase3_ref.get("p3")
        return p3.published_state() if p3 is not None else None

    def phase3_state():
        session = session_ref.get("session")
        return session.metrics_state() if session is not None else None

    def phase3_ribbon_state():
        # An invalid preview deliberately returns None; don't substitute the
        # previous animal's table. Fall back only for a tab without previews.
        from tmaze.core.session.session_meta import MODE_PHASE3
        task = task_ref.get("task")
        if task is None or task.session_mode() != MODE_PHASE3:
            return None
        getter = getattr(phase3_ref.get("p3"), "ribbon_state", phase3_state)
        return getter()

    # The current animal id from the Task tab's single shared field (ADR-0053,
    # FW-0005), resolved through the shared holder. Defined here (not only beside
    # the Session panel below) so the Metrics tab can list the rat's past sessions
    # for its reference (ghost) overlay (ADR-0117); null-safe until the Task tab
    # is built.
    def task_animal_id():
        tv = task_ref.get("task")
        return tv.animal_id() if tv is not None else ""

    # One shared maze-state pipeline (a single estimator on the camera tracking
    # worker), consumed by the Maze state / Rules / Behavior tabs instead of a
    # per-tab estimator (ADR-0041). Seed it with a previously drawn zone map so
    # state is available immediately; the Maze state tab owns editing it.
    pipeline = None
    if tracker is not None and MazeStatePipeline is not None:
        zone_map = ZoneMap()
        if load_zone_map is not None and ZONES_PATH and os.path.exists(ZONES_PATH):
            try:
                zone_map = load_zone_map(ZONES_PATH)
            except Exception:
                zone_map = ZoneMap()
        pipeline = MazeStatePipeline(zone_map, MazeStateParams())

    def make_camera(parent, **layout_options):
        # Pass the shared maze pipeline so the Rig view preview can draw zones +
        # the current-zone readout (display-only; the Maze state tab owns editing).
        cam = CameraView(parent, tracker=tracker, pipeline=pipeline,
                         session_recording=lambda: session_recording(session_ref),
                         **layout_options)
        camera_ref["cam"] = cam
        # Drive the shared pipeline from the camera's off-thread track worker so
        # estimation runs once, at frame rate, off the Tk poll (ADR-0040/0041).
        if pipeline is not None:
            cam.subscribe_track(pipeline.on_track)
        return cam

    def make_task(parent):
        # One shared reward dispatcher for both controllers (docs/decisions/0054).
        # The send closure resolves `client` at fire time (created below).
        def task_send(cmd):
            return send_task_command(client, session_ref, cmd)

        dispatcher = (RewardDispatcher(
            task_send, send_stamp=lambda: client.last_write_wall(),
            send_mono_stamp=lambda: client.last_write_mono(),
            send_uncertain=lambda: client.last_send_uncertain())
            if RewardDispatcher is not None else None)
        dispatcher_ref["disp"] = dispatcher

        # The Procedure list is also the session mode, so it is locked
        # while a session records (docs/decisions/0245). The Session panel is
        # built later; resolve it through the shared holder at click time.
        tv = TaskControlView(
            parent, tracker=tracker, camera=camera_ref.get("cam"),
            pipeline=pipeline, send=task_send,
            dispatcher=dispatcher,
            phase3_cls=Phase3ControlView, rules_cls=RulesControlView,
            open_rig=(lambda: select_tab(notebook, "Rig view")) if camera_layout else None,
            session_active=lambda: session_recording(session_ref))
        task_ref["task"] = tv
        # Keep the cross-tab holder pointing at the live Phase 3 controller (the
        # Session panel + behavior readout reach it through here; ADR-0048/0050).
        phase3_ref["p3"] = tv.phase3
        session_ref["task"] = tv
        return tv

    # Registered modules + the single fan-out/reset seam (docs/decisions/0056).
    # Every module is both kept in ``modules`` (for close()) and added to the
    # router, which parses each line once and hands the pre-parsed LineInfo to
    # apply(info), plus fires one mode-changed reset to subscribers (FW-0021/22).
    modules = []
    router = LineRouter()

    def add_module(module) -> None:
        modules.append(module)
        router.add_module(module)

    def open_rig_diagnostics() -> None:
        """Rig view with the full Solenoid and audio cue tests in sight."""
        select_tab(notebook, "Rig view")
        if "show_panel" in cam:
            cam["show_panel"]("diagnostics")

    def stop_active_session() -> bool:
        s = session_ref.get("session")
        if s is not None and hasattr(s, "stop_active_session"):
            return s.stop_active_session()
        return True

    def on_close(kill_others=None) -> bool:
        # Session stop, then module closers (CUE_OFF, recording finalized), and
        # only then the broker link and other rig processes (ADR-0239).
        if not shutdown_rig(modules, client.stop,
                            stop_active_session=stop_active_session,
                            kill_others=kill_others):
            if session_recording(session_ref):
                title = "Stop incomplete"
                action = "Press Stop again before quitting."
            else:
                title = "Quit paused"
                action = ("The cue may still be sounding. Check the broker connection "
                          "and confirm silence before trying to quit again.")
            messagebox.showerror(
                title, f"Keep the rat off the maze. {action} If this persists, leave "
                "the window open and contact the session lead.", parent=root)
            return False
        root.destroy()
        return True

    def quit_rig() -> None:
        """Close every window start_rig.bat opened, then this GUI itself."""
        sid = rig_session_id()
        if sid:
            scope = ("all rig windows started by start_rig.bat\n"
                     "(serial broker, lick tuner, and this control GUI)")
        else:
            scope = ("the running rig windows it can find\n"
                     "(serial broker, lick tuner, and this control GUI)")
        if not messagebox.askyesno(
                "Quit rig",
                f"Close {scope}?\n\nThis stops recording and releases the "
                "serial port and camera."):
            return

        # The broker runs in its own cmd window (/T in taskkill closes it too).
        # Killed LAST, after this GUI's closers have sent CUE_OFF through it.
        def kill_others() -> None:
            me = os.getpid()
            for pid in find_rig_pids(sid):
                if pid != me:
                    taskkill(pid)
        on_close(kill_others)

    # Tab registry: (tab title, [factory(parent) -> module, ...]). Modules listed
    # together share one tab, packed left-to-right. The first tab puts the live
    # maze schematic (RigView) beside the camera preview/recording (CameraView).
    # RigView gets the Phase 3 snapshot getter so it can raise the session-cap
    # banner on the view the operator actually watches (docs/decisions/0190),
    # and the Rules tab's limit for a shaping recording (docs/decisions/0273).
    tabs = [("Rig view",
             [lambda parent: RigView(
                 parent, state_getter=phase3_state,
                 limit_getter=lambda: rules_limit_reached(task_ref.get("task"))),
              make_camera])]
    # Setup tab (ADR-0053 phase 3): the calibration/definition surface done
    # before a run. Tracking (tracker tuning + ROI/landmark editors) and Maze
    # state (zone editor + discrete-state readout) are nested as sub-tabs of one
    # top-level tab (an inner ttk.Notebook), grouping the two still-frame-editing
    # workflows together. Only the sub-views whose deps are present are added.
    setup_subtabs = []
    # The Tracking view is captured (like camera/task) so the Session panel can
    # read the active appearance-model path for the config snapshot (ADR-0072).
    tracker_view_ref = {}
    if tracker is not None and TrackerControlView is not None:
        def make_tracking(parent):
            tvw = TrackerControlView(
                parent, tracker=tracker, camera=camera_ref.get("cam"),
                session_active=lambda: session_recording(session_ref),
                session_start_count=lambda: (session_ref["session"].start_count()
                                             if "session" in session_ref else 0))
            tracker_view_ref["tv"] = tvw
            return tvw
        setup_subtabs.append(("Tracking", make_tracking))
    # Maze state: reduces the tracker centroid to a discrete per-tick maze state
    # (zone + direction + loops) and hosts the zone editor. Read-only consumer of
    # the shared tracker; needs the camera for still-frame editing + preview.
    # See docs/decisions/0025.
    if tracker is not None and MazeStateControlView is not None:
        setup_subtabs.append(("Maze state", lambda parent: MazeStateControlView(
            parent, tracker=tracker, camera=camera_ref.get("cam"),
            pipeline=pipeline)))
    # Cue volume: a pre-run speaker-balance calibration (ADR-0125). Needs only the
    # broker (to play test tones), resolved lazily like make_task since subtab
    # factories run before the client exists; no tracker/camera, so it is offered
    # even when the vision deps are missing.
    if CueCalibrationView is not None:
        setup_subtabs.append(("Cue calibration", lambda parent: CueCalibrationView(
            parent, send=lambda cmd: client.send(cmd))))
    # Valves & cues: the daily line flush and a speaker check, outside the
    # Solenoid test's reward width (docs/decisions/0333). The client is
    # created below, so every press resolves it at click time.
    if ValvesCuesView is not None:
        lazy_client = LazyClient(lambda: client)
        setup_subtabs.append(("Valves & cues", lambda parent: ValvesCuesView(
            parent,
            press=lambda port, sol, ms: press_solenoid(
                lazy_client, session_ref.get("session"), port, sol, ms),
            build_cues=lambda frame: build_cue_panel(frame, lazy_client),
            session=lambda: session_ref.get("session"),
            open_diagnostics=lambda: open_rig_diagnostics())))
    if setup_subtabs:
        labels = [label for label, _ in setup_subtabs]
        factories = [factory for _, factory in setup_subtabs]
        tabs.append(("Setup", factories, labels))
    # Task tab (ADR-0053 phase 4): the host-owned task controllers under ONE tab
    # with an exclusive controller selector and the single shared Animal ID field
    # (the one host-side id source feeding the session manifest; FW-0005). It
    # groups the Rules engine (position-based reward shaping; ADR-0023) and the
    # Phase 3 cued task (host owns the trial sequence, cue identity, scoring, and
    # reward, driving CUE_ON,<kind>,<hz> / R<port> via the broker; ADR-0046). The
    # send closure resolves `client` at call time (created below). Present when
    # the tracker + at least one controller are available.
    if tracker is not None and TaskControlView is not None and (
            Phase3ControlView is not None or RulesControlView is not None):
        tabs.append(("Task", [make_task]))
    # Metrics tab (ADR-0114): live within-session trace plots read from the
    # published Phase 3 snapshot (pull mode, like the Rig-view ribbon), with
    # the trial-by-trial choice raster (ADR-0127) stacked under them on one
    # trial axis and a session strip on top (ADR-0338). Its own top-level tab
    # since the plots need vertical room the Rig view doesn't have; shows
    # "Not armed." until a run starts. The strip is added once the Session
    # panel exists.
    metrics_ref = {}
    ctrl_ref = {}                # make_ctrl_bar, once the trial controls exist
    if MetricsTab is not None:
        def metrics_animal():
            session = session_ref.get("session")
            hs = session.header_state() if session is not None else {}
            return hs.get("animal") or task_animal_id()

        def make_metrics(parent):
            metrics = MetricsTab(parent, state_getter=phase3_state,
                                 animal_getter=metrics_animal)
            metrics_ref["tab"] = metrics
            return metrics
        tabs.append(("Metrics", [make_metrics]))
    # NOTE: the Session control is NOT a tab - it lives at the bottom of the Rig
    # view's right column, under the live behavior readout. It is built after
    # the tab loop (so camera_ref/phase3_ref are populated) and after the broker
    # client exists; see the session wiring below (ADR-0048, 0329).

    # Build modules into tabs. Modules grouped in one tab are packed
    # left-to-right. The Rig view tab gets a small toolbar on top carrying the
    # "Quit rig" button and two columns (docs/decisions/0329): on the LEFT the
    # schematic above a scrolling column of rig/firmware tools (Solenoid test,
    # counts, Training mode, Audio cue test - they belong with Rig view, where
    # you watch the valve markers); on the RIGHT the camera above the live
    # readouts and the Session panel. Each column reserves its essential rows
    # before the part that can shrink, so nothing is clipped at 1080p.
    rig_left_col = None          # Rig view left column (schematic + tools)
    rig_controls_left = root     # tools column; a ScrollPanel in rig_left_col
    rig_controls_right = None    # readouts + Session panel under the camera
    session_slot = None          # bottom of rig_controls_right, reserved first
    # The camera layout's frames (docs/decisions/0330): header line, action
    # bar, the camera column, the side column whose panel buttons switch
    # between readouts, camera controls, rig diagnostics and the behavior
    # panel, and the two places the spatial ribbon can sit.
    cam = {}
    for entry in tabs:
        title, factories = entry[0], entry[1]
        # A third element (parallel sub-tab labels) marks a NESTED group: the
        # factories become sub-tabs of an inner notebook instead of being packed
        # left-to-right (ADR-0053 phase 3, the Setup tab).
        subtitles = entry[2] if len(entry) > 2 else None
        tab = ttk.Frame(notebook)
        notebook.add(tab, text=title)
        if subtitles is not None:
            inner = ttk.Notebook(tab)
            inner.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            for label, factory in zip(subtitles, factories):
                sub = ttk.Frame(inner)
                inner.add(sub, text=label)
                module = factory(sub)
                module.widget().pack(side=tk.LEFT, fill=tk.BOTH, expand=True,
                                     padx=2, pady=2)
                add_module(module)
            continue
        if title == "Rig view" and camera_layout:
            # Packed in priority order: header and action bar keep their rows,
            # then the wide ribbon, and the camera takes what is left.
            cam["header"] = ttk.Frame(tab)
            cam["header"].pack(side=tk.TOP, fill=tk.X, padx=4, pady=(2, 2))
            ttk.Separator(tab).pack(side=tk.TOP, fill=tk.X)
            session_slot = ttk.Frame(tab)
            session_slot.pack(side=tk.BOTTOM, fill=tk.X)
            ttk.Separator(tab).pack(side=tk.BOTTOM, fill=tk.X)
            body = ttk.Frame(tab)
            body.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            cam["body"] = body
            cam["wide"] = ttk.Frame(body)
            cam["wide"].pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=(2, 2))
            upper = ttk.Frame(body)
            upper.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            cam_col = ttk.Frame(upper)
            cam_col.pack(side=tk.LEFT, fill=tk.Y)
            side = ttk.Frame(upper)
            side.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 4))
            cam["side_bar"] = ttk.Frame(side)
            cam["side_bar"].pack(side=tk.TOP, fill=tk.X, pady=(2, 0))
            cam["compact"] = ttk.Frame(side)
            cam["compact"].pack(side=tk.BOTTOM, fill=tk.X, pady=(2, 2))
            area = ttk.Frame(side)
            area.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            cam["panels"] = {k: ttk.Frame(area) for k in (
                "readouts", "camera", "diagnostics", "behavior")}
            diag = ScrollPanel(cam["panels"]["diagnostics"])
            diag.widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            rig_controls_left = diag.inner
            schematic_factory, camera_factory = factories
            module = schematic_factory(diag.inner)
            module.widget().pack(side=tk.TOP, anchor="w", padx=2, pady=2)
            add_module(module)
            module = camera_factory(cam_col, controls_parent=cam["panels"]["camera"],
                                    preview_reserve_w=CAMERA_SIDE_MIN_W + 40,
                                    show_zones=False)
            module.widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True,
                                 padx=2, pady=2)
            add_module(module)
            continue
        if title == "Rig view":
            toolbar = ttk.Frame(tab)
            toolbar.pack(side=tk.TOP, fill=tk.X, padx=2, pady=(2, 0))
            quit_btn = ttk.Button(toolbar, text="Quit rig (close all windows)",
                                  command=quit_rig)
            quit_btn.pack(side=tk.RIGHT)
            tip(quit_btn, "quit.rig")
            rig_left_col = ttk.Frame(tab)
            rig_left_col.pack(side=tk.LEFT, fill=tk.Y)
            right_col = ttk.Frame(tab)
            right_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            # Packed before the camera, and the Session panel's slot before
            # the readouts: when height runs short the camera image gives way
            # first, then the readouts, never Start/Stop.
            rig_controls_right = ttk.Frame(right_col)
            rig_controls_right.pack(side=tk.BOTTOM, fill=tk.X, padx=(8, 4),
                                    pady=4)
            session_slot = ttk.Frame(rig_controls_right)
            session_slot.pack(side=tk.BOTTOM, fill=tk.X)
            # Schematic at the top of the left column, camera in the right.
            for factory, column in zip(factories, (rig_left_col, right_col)):
                module = factory(column)
                module.widget().pack(side=tk.TOP, fill=tk.BOTH,
                                     expand=column is right_col, padx=2, pady=2)
                add_module(module)
            continue
        for i, factory in enumerate(factories):
            module = factory(tab)
            _pack_tab_module(module.widget(), title, i, camera_layout=camera_layout)
            add_module(module)

    build_error_badge(root, status_label)

    # Current training mode, reflected from the firmware's 0,MODE,<name> lines.
    mode_var = tk.StringVar(value="Mode: (unknown)")
    reward_tally = RewardTally()
    lick_tally = LickTally(N_LICK, _RIG_CFG)
    tally_gate = SessionTallyGate(lambda: session_ref.get("session"),
                                  (reward_tally, lick_tally))

    # Connect to the broker (must exist before wiring callbacks).
    client = RigClient(root, host=BROKER_HOST, port=BROKER_PORT)

    # The reward and lick tallies are stateful consumers of a MODE switch, so they
    # subscribe to the ONE reset seam (docs/decisions/0056) alongside the modules
    # that define on_mode_changed - no more per-consumer "if mode: reset" checks.
    router.subscribe_mode(lambda mode: mode_var.set(mode_readout(mode)))
    router.subscribe_mode(lambda mode: reward_tally.reset())
    router.subscribe_mode(lambda mode: lick_tally.reset())

    def on_line(recv_wall: float, recv_mono: float, line: str) -> None:
        # Parse ONCE, then fan the pre-parsed line out. The reward/lick tallies
        # ADD here; their MODE reset (and the mode label) run via the router's
        # mode seam, which fires before modules see the line (FW-0021/0022).
        # Attach the reader-thread receipt stamps (docs/decisions/0175) to the
        # single LineInfo so the serial capture can stamp at receipt, not decision
        # time. classify() leaves them None; only this fan-out sets them.
        info = protocol.classify(line)
        info = dataclasses.replace(
            info, recv_wall=recv_wall, recv_mono=recv_mono)
        if info.lick is not None:
            index, rising = info.lick
            if rising and tally_gate.counting():
                lick_tally.add(index)
        elif info.reward is not None and tally_gate.counting():
            reward_tally.add()  # diagnostic only: MANUAL also echoes task sends
        router.dispatch(info)

    client.on_line_stamped(on_line)
    client.on_status(status_var.set)

    try:
        client.start()
    except Exception as e:
        err = (f"Could not connect to rig broker on {BROKER_HOST}:{BROKER_PORT}: {e}\n\n"
               "Is rig_broker.py running? Try start_rig.bat.")
        print(f"[experiment_control] {err}", file=sys.stderr, flush=True)
        messagebox.showerror("Experiment Control - broker not reachable", err)
        root.destroy()
        return 1

    def session_active() -> bool:
        s = session_ref.get("session")
        return bool(s.is_active()) if s is not None and hasattr(s, "is_active") \
            else False
    # The tools scroll under the schematic. Solenoid test comes first because
    # it gives the hand rewards; the speaker test is seldom used and starts
    # closed (docs/decisions/0329).
    if rig_left_col is not None:
        tools = ScrollPanel(rig_left_col)
        tools.widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        rig_controls_left = tools.inner

    # Operator presses go through the Session panel, the one place a manual
    # delivery is checked and recorded (docs/decisions/0084, 0257, 0307). It
    # is built below, so it is resolved at click time.
    build_solenoid_panel(rig_controls_left, client,
                         session=lambda: session_ref.get("session"))
    build_reward_panel(rig_controls_left, reward_tally)
    build_lick_panel(rig_controls_left, lick_tally)
    build_mode_controls(rig_controls_left, client, mode_var, session_active,
                        task_overview=getattr(task_ref.get("task"), "overview", None))
    build_cue_panel(build_collapsed_section(
        rig_controls_left, "Audio cue test (speaker check)", "cue.section"),
        client)

    # Live Phase 2a behavior readout in the Rig view's right column. It is a
    # read-only consumer of the shared tracker + camera; registered as a module
    # so it gets each serial line (to reset on a MODE switch) and close().
    if (tracker is not None and BehaviorView is not None
            and (rig_controls_right is not None or camera_layout)):
        # The Phase 3 session line is driven by the Session panel's Start/Stop
        # button (ADR-0060); resolve it through the shared holder (the Session
        # panel is built just below), so the behavior panel needn't reach across.
        def session_timing():
            s = session_ref.get("session")
            return s.session_timing() if s is not None else None
        # Split the right column so the operator trial-control buttons can fill the
        # empty area that spans BOTH the ribbon and the live-stats panels
        # (docs/decisions/0058): ribbon + behavior stack in a LEFT sub-column, the
        # button bar sits in a RIGHT sub-column of the same height. The Session
        # panel stays pinned to the bottom of the column (built after this block).
        # The camera layout keeps the full panel (and its accumulation, which
        # the summary reads) behind its own side-panel button.
        if camera_layout:
            upper = None
            left_col = cam["panels"]["behavior"]
        else:
            upper = ttk.Frame(rig_controls_right)
            upper.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
            left_col = ttk.Frame(upper)
            left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        # Trial ribbon at the TOP of the left sub-column (above the behavior
        # readout): the same strip as the Phase 3 tab, so the current/upcoming
        # trials are visible on the default Rig view during a run (docs/decisions/
        # 0057). It self-polls the preview or live table (pull mode) since the Rig view
        # has no Phase 3 poll; registered as a module so its self-poll is cancelled
        # on exit.
        if TrialRibbonView is not None and not camera_layout:
            # Scrollable on the Rig view so the operator can scroll back/forward
            # through the whole plan during a run (auto-follows the current trial
            # until scrolled away). The Phase 3 tab keeps the fixed window next to
            # its own trial list. See docs/decisions/0135.
            ribbon = TrialRibbonView(left_col, state_getter=phase3_ribbon_state,
                                     scrollable=True)
            ribbon.widget().pack(side=tk.TOP, fill=tk.X, padx=4, pady=(4, 0))
            add_module(ribbon)
        behavior = BehaviorView(left_col, tracker=tracker,
                                camera=camera_ref.get("cam"), pipeline=pipeline,
                                phase3_state=phase3_state,
                                phase3_measure=published_phase3,
                                session_timing=session_timing)
        behavior.widget().pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        add_module(behavior)
        # Expose the behavior panel's Phase 3 locomotor snapshot to the Session
        # panel for the end-of-session summary (ADR-0071).
        behavior_ref["behavior"] = behavior
        # Operator trial-control buttons on the RIGHT, wired to the live Phase 3
        # controller through the shared holder (each call null-safe if the Phase 3
        # tab is absent). There is no Restart: Stop, then Start begins again
        # (docs/decisions/0298). Registered as a module so its self-poll is cancelled on exit.
        if TrialControlBar is not None:
            def _p3_call(method_name):
                def call():
                    p3 = phase3_ref.get("p3")
                    fn = getattr(p3, method_name, None) if p3 is not None else None
                    if fn is not None:
                        return fn()
                return call

            def _pausable_task():
                """The task a Pause acts on: a recording Rules Shaping tab,
                else the Phase 3 tab (docs/decisions/0301)."""
                rules = getattr(task_ref.get("task"), "rules", None)
                if rules is not None and rules.pause_available():
                    return rules
                return phase3_ref.get("p3")

            def _toggle_pause():
                task = _pausable_task()
                if task is None:
                    return
                session = session_ref.get("session")
                guard = getattr(session, "toggle_pause", None)
                if callable(guard):
                    guard(task)     # Resume is refused while a fault remains
                else:
                    task.toggle_paused()

            def _paused():
                task = _pausable_task()
                return bool(task.is_paused()) if task is not None else False

            def _rules_pausable():
                rules = getattr(task_ref.get("task"), "rules", None)
                return bool(rules is not None and rules.pause_available())

            controls = {
                "skip": _p3_call("skip_current_trial"),
                "extend": _p3_call("extend_trials"),
                "pause": _toggle_pause,
                # Manual override of the closed-loop debias scheduler (no-op unless
                # the debias_blocks / intervention_blocks generator is active). See
                # debias.py / ADR.
                "debias": _p3_call("toggle_debias_block"),
                # Manual override of the de-alternation block (no-op unless
                # intervention_blocks is active with the alternation child enabled).
                # See alternation.py / intervention_stack.py / ADR.
                "alt": _p3_call("toggle_alternation_block"),
                # Persistent On/Off toggle for unrewarded probe blocks (works under
                # any generator). There is no manual start - probes fire on the
                # correct-choice window trigger (docs/decisions/0134); this turns the
                # trigger off/on mid-session (off also aborts a running block,
                # docs/decisions/0137). See probe_blocks.py.
                "probe": _p3_call("toggle_probe_armed"),
            }
            def make_ctrl_bar(parent, horizontal=False, keys=None):
                bar = TrialControlBar(
                    parent, callbacks=controls, state_getter=published_phase3,
                    paused_getter=_paused, pause_available=_rules_pausable,
                    probe_override_allowed=_p3_call("probe_override_allowed"),
                    horizontal=horizontal, keys=keys)
                add_module(bar)
                return bar
            # The Metrics strip's Pause/Resume (docs/decisions/0338).
            ctrl_ref["make"] = make_ctrl_bar
            if camera_layout:
                # Built into the Session action bar once it exists.
                cam["make_ctrl_bar"] = make_ctrl_bar
            else:
                ctrl_bar = make_ctrl_bar(upper)
                ctrl_bar.widget().pack(side=tk.RIGHT, fill=tk.Y, padx=(4, 4),
                                       pady=4)

    # Session start/stop panel: in the slot reserved at the bottom of the right
    # column, under the behavior readout, so it keeps its rows whatever the
    # window height (docs/decisions/0329). Built here (not as a tab) so
    # camera_ref/phase3_ref + the broker client exist; registered as a module so
    # it gets each serial line (animal-id prefill) + close(). ADR-0048. Falls back
    # to the tools column only if the slot somehow wasn't created.
    if SessionControlView is not None:
        session_parent = (session_slot if session_slot is not None
                          else rig_controls_left)
        # Each session gets its own folder tree under <recordings>/phase3_recordings
        # (ADR-0049). Use the camera's fixed default recordings folder as the base
        # (not the live Output: box), so sessions always land in one place.
        recordings_root = os.path.join(DEFAULT_OUTPUT_DIR, "phase3_recordings")
        # ``task_animal_id`` (the Task tab's shared id field; ADR-0053/FW-0005) is
        # defined at the top of main() so the Metrics tab can share it; the session
        # slugs its value into the session_id + manifest.
        # The behavior panel's Phase 3 locomotor snapshot for the end-of-session
        # summary (ADR-0071); resolved through the shared holder, null-safe if the
        # behavior panel wasn't built (no tracker).
        def behavior_summary():
            b = behavior_ref.get("behavior")
            return b.behavior_summary() if b is not None else None
        def config_inputs():
            return gather_config_inputs(camera_ref.get("cam"), tracker, pipeline,
                                        tracker_view_ref.get("tv"))

        def task_position_text():
            tv = tracker_view_ref.get("tv")
            return tv.task_position_text() if tv is not None else "Task position: unknown"
        # The Task tab's Procedure list decides what Start records - a
        # Phase 3 Cued, Rules Shaping or Free session - and the Rules tab supplies
        # the latter's event file and reward count (docs/decisions/0245). Both
        # are None-safe when the Task tab wasn't built.
        session = SessionControlView(
            session_parent, camera=camera_ref.get("cam"),
            phase3=phase3_ref.get("p3"), send=lambda cmd: client.send(cmd),
            recordings_root=recordings_root, animal_id=task_animal_id,
            behavior_summary=behavior_summary, config_inputs=config_inputs,
            finish_behavior=getattr(behavior_ref.get("behavior"), "finish_phase3", None),
            drain_serial=client.drain_through,
            dispatcher=dispatcher_ref.get("disp"), bar=camera_layout,
            task_position=(task_position_text if "tv" in tracker_view_ref else None),
            **session_task_wiring(task_ref.get("task")))
        rules = getattr(task_ref.get("task"), "rules", None)
        if rules is not None:
            rules.bind_liquid(session.reward_declaration())
        bind_liquids = getattr(task_ref.get("task"), "bind_liquids", None)
        if bind_liquids is not None:
            bind_liquids(session.reward_declaration())
        session.widget().pack(side=tk.BOTTOM, fill=tk.X, padx=4, pady=4)
        add_module(session)
        # Expose the session clock to the behavior panel's Phase 3 line (ADR-0060).
        session_ref["session"] = session

    if camera_layout:
        finish_camera_layout(
            cam, session=session_ref.get("session"),
            camera=camera_ref.get("cam"), add_module=add_module,
            phase3_state=phase3_state, phase3_ribbon_state=phase3_ribbon_state,
            task_getter=lambda: task_ref.get("task"),
            animal_getter=task_animal_id,
            behavior_getter=getattr(behavior_ref.get("behavior"), "display_summary", None),
            session_active=session_active,
            profile=profile or "", quit_rig=quit_rig)

    if "tab" in metrics_ref and session_ref.get("session") is not None:
        finish_metrics_tab(
            metrics_ref["tab"], session=session_ref["session"],
            camera=camera_ref.get("cam"),
            task_getter=lambda: task_ref.get("task"),
            make_ctrl_bar=ctrl_ref.get("make"),
            on_rig_view=lambda: select_tab(notebook, "Rig view"))

    root.protocol("WM_DELETE_WINDOW", on_close)

    # One start-up list of the settings files that could not be read while the
    # window was built, each with what the rig does instead (ADR-0243).
    def warn_config_problems() -> None:
        # Read lazily elsewhere (a noise-cue session may not have read it yet).
        cue_calibration.reload_calibration()
        text = config_problems.summary_text()
        if text:
            messagebox.showwarning(
                "Experiment Control - settings files", text, parent=root)
        if layout_fallback:
            messagebox.showwarning("Experiment Control - layout", layout_fallback,
                                   parent=root)
    root.after(500, warn_config_problems)

    def poll_tallies() -> None:
        # Poll independently of echoes: a sent command may have no echo.
        tally_gate.counting()
        reward_tally.refresh(session_ref.get("session"))
        root.after(500, poll_tallies)
    root.after(500, poll_tallies)

    # The experimenter's optional tracking startup (docs/decisions/0335): run
    # once the window is up; outcomes show on Setup -> Tracking.
    def apply_tracking_startup() -> None:
        tv = tracker_view_ref.get("tv")
        if tv is not None and profile:
            run_tracking_startup(tv, profile)
    root.after(800, apply_tracking_startup)

    while True:
        try:
            root.mainloop()
            break
        except KeyboardInterrupt:
            if on_close():
                break
    return 0


if __name__ == "__main__":
    sys.exit(main())
