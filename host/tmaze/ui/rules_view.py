"""
rules_view.py - "Rules" tab for experiment_control.py.

The thin GUI/host layer over the pure rules engine (rules_engine.py). It is the
SINGLE actuation authority: it loads rules.json + the cm<->px scale calibration
(rig_scale.json), and EXECUTES the engine's action intents (send a reward command,
write a rule-event row). The engine itself never sends or logs. See
docs/decisions/0023.

Actuation runs on a dedicated worker thread (ADR-0043), NOT the Tk poll. The
shared pipeline's FAST view (maze_pipeline, ADR-0042) pushes each frame's low-dwell
RatState inline on the tracking worker; a fast callback enqueues it onto this tab's
own actuation queue. Lick edges from ``apply`` (Tk) are routed onto the SAME queue,
so a single actuation thread drains frames + licks in arrival order and is the only
caller of ``engine.tick`` / ``engine.event`` / ``TaskEvents.update`` - the engine
stays single-threaded with no lock on the hot path. This removes the ~100 ms Tk
poll from the beam->reward path (the low-latency-position goal; extends ADR-0040/
0041). The Tk poll now only publishes an atomic gate snapshot (armed/mode/scale/
task-ready + landmarks + log dir) that the thread reads, and renders status.

Module contract (like the other tabs):
    widget() -> a Tk widget to place in its tab
    apply(line: str) -> None   handle each serial line (mode + lick edges)
    close() -> None            finalize the rule-event log

Recording sessions (docs/decisions/0245). The Session panel can record a Rules
Shaping session. At Start it calls ``set_session_context(id, task_dir)``: the
rule-event log is opened at once as ``task/rules_<id>.csv`` in the session's
bundle (so it exists even if no rule fires) and every reward pulse that reaches
the wire is counted until the context is released at Stop. The Session panel
reads the count (``session_reward_pulses``), the file path
(``current_log_path``) and the settings in force (``resolved_settings``).
Outside a session nothing changes: events go to a loose ``track_logs/`` file,
opened on the first event.

Settings from: Files / Tab (docs/decisions/0281), as on the Phase 3 tab. Under
Files the rules come from rules.json and the reward from the rat's roster
volume; the editor only shows them. Under Tab the editor's boxes run, without
saving. Each fresh tick of Arm takes the values afresh and holds them (the
"run") until an untick outside a recording or the end of the recording; a
re-tick inside a recording resumes the run. The switch, the editor, Save,
Reload and the Phase dropdown are locked while armed or recording, and Start
needs the rules armed.

Safety (this actuates the reward hardware):
  - Disabled by default; explicit "Arm rules" checkbox.
  - The engine is only enabled (evaluated) while ALL hold: armed, a valid scale
    calibration exists, tracking is running, and the firmware is in Free Roam
    (so the firmware's own Full-task reward logic stays the sole authority in
    that mode). When the gate is closed the engine does not run, so no state
    advances and nothing fires.
  - Per-rule cooldown / per-visit count / global rate backstop live in the
    engine; every fire is logged (and also flows to the GUI reward tally via the
    firmware REWARD,...,MANUAL line).

Calibration UI: measure the real distance between pairs of already-placed
landmarks; the global scale is the mean cm/px over all segments, with the
coefficient of variation surfaced so a poor single-scale fit (suggesting a
homography upgrade) is visible. The proximity radius is drawn on the preview so
R can be verified visually while tuning.

Heavy deps (numpy, OpenCV, Pillow) are imported defensively so importing this
module never breaks experiment_control.py.
"""

from __future__ import annotations

import copy
import csv
import json
import os
import threading
import time
import tkinter as tk
from dataclasses import dataclass, field, replace
from tkinter import messagebox, ttk
from typing import Optional

from tmaze.ui.gui_deps import cv2, missing_dependency
from tmaze.ui.preview import PreviewLoop, safe_after
from tmaze.ui.tooltips import tip
from tmaze.io.vision_actuator import VisionActuator

try:
    from tmaze.vision.tracker import draw_overlay as _draw_overlay  # noqa: E402
except Exception:  # pragma: no cover
    _draw_overlay = None  # type: ignore

from tmaze.core.rules_engine import (
    DEBIAS_CREDENTIALS, FIRST_REWARD_REASONS, FIRST_REWARD_SKIPPED,
    FIRST_REWARD_SUBFIELDS, NONSTEM_CREDENTIALS, REASON_FIRST_REWARD,
    RULE_EDIT_FIELDS,
    RULE_FIELD_CHOICES, EngineDefaults, FireReward, LogEvent, RewardSizeError,
    RulesEngine, Scale, apply_rule_rewards,
    describe_rule_rewards, resolve_landmark,
    resolve_rule_rewards, save_rules_config,
    validate_profile_rules,
)
from tmaze.core import rules_defaults, rules_settings, rules_tab
from tmaze.core.records import animals, changed_since, stamp_files
from tmaze.core.reward import arm_inputs, reward_volume, shaping_limit
from tmaze.core.session import session_start, settings_switch, task_summary
from tmaze.ui.settings_switch_view import build_switch, read_position
from tmaze.core.session.bundle_audit import RULES_TASK_STREAM
from tmaze.core.session.session_log import clock_snapshot
from tmaze.core.session.session_meta import MODE_RULES
from tmaze.core.session.task_interface import StartChecks
from tmaze.core.reward.reward_calibration import DEFAULT_REWARD_LIQUID

# Task-event layer (pure stdlib; safe to import). Zone / loop rule templates need
# the task-event context it produces from the shared pipeline's RatState stream.
# The maze-state estimator itself is no longer built here - it is the one shared
# estimator on the tracking worker (maze_pipeline; ADR-0041). See ADR-0026.
from tmaze.paths import host_dir
from tmaze.core import config_problems
from tmaze.core import runtime_errors
from tmaze.core.phase3.bundle_format import RULES_LOG_COLUMNS  # the rule-event log's column row (ADR-0252)
from tmaze.core.reward import reward_dispatcher
from tmaze.core.reward.reward_dispatcher import DEFAULT_GLOBAL_MIN_INTERVAL_MS
from tmaze.core.session.session_notes import (
    AUTO_CAP_REACHED, AUTO_SEND_FAILED, AUTO_WRITE_FAILED)
from tmaze.core.timeutil import now_iso
# Zone map / tracking / Free Roam: the gate checks both task tabs share; Free
# Roam is the only firmware mode we actuate in (docs/decisions/0264).
from tmaze.core import task_gate

try:
    from tmaze.core.task_events import TaskEvents
    _MAZE_STATE_IMPORT_ERROR = None
except Exception as e:  # pragma: no cover
    TaskEvents = None  # type: ignore
    _MAZE_STATE_IMPORT_ERROR = f"{type(e).__name__}: {e}"

# Recordings folder default (mirrors tracker_view): rule-event logs live in a
# subfolder of whatever recordings folder the camera is actually using.
try:
    from tmaze.ui.camera_view import DEFAULT_OUTPUT_DIR as _RECORDINGS_DIR  # noqa: E402
except Exception:  # pragma: no cover
    _RECORDINGS_DIR = "recordings"


# ================================== CONFIG ===================================
_HERE = str(host_dir())   # host/ - the per-rig config lives beside the package (ADR-0083)
RULES_PATH = os.path.join(_HERE, "rules.json")       # versioned example config
SCALE_PATH = os.path.join(_HERE, "rig_scale.json")   # per-rig scale (versioned, ADR-0072)
RULE_LOG_SUBDIR = "track_logs"                        # shared with track logs

POLL_INTERVAL_MS = 100        # gate-snapshot publish + status refresh (Tk)
PREVIEW_INTERVAL_MS = 66      # ~15 fps live preview (only while the tab is visible)
PREVIEW_MAX_W = 640

# The reward line turns this colour when a reward is not the rat's roster
# volume (the profile's default, a typed width, or a roster that could not be
# read); the same orange as the gate line.
REWARD_NOT_ROSTER_COLOUR = "#a05000"

# How this tab is named in the shared "settings file blocks arming" wording
# (core/config_problems.py, docs/decisions/0267).
RULES_TASK_NAME = "the rules"
RULES_RELOAD_LABEL = "Reload rules.json"
REWARD_LINE_IDLE = "Reward: sized when Arm rules is ticked"


def _box_text(value) -> str:
    """A value as an editor box shows it: empty for None."""
    return "" if value is None else str(value)


def _set_state(widget, state: str) -> None:
    """Set a widget's state, only when it differs (the poll calls this ten
    times a second)."""
    try:
        if str(widget.cget("state")) != state:
            widget.configure(state=state)
    except tk.TclError:
        pass


@dataclass(frozen=True)
class _GateSnapshot:
    """Atomic, immutable view of the Tk-owned gate state for the actuation thread.

    Published once per Tk poll (``_publish_gate_snapshot``) and read (whole) by the
    actuation thread, so the thread never touches Tk state or the live engine's
    config. ``gate_open`` folds in arm/mode/tracking/scale/task readiness; the
    thread guards every tick/event on it. ``landmarks`` + ``scale`` feed
    ``engine.tick``; ``needs_task`` decides whether to fold the shared RatState.
    """
    gate_open: bool = False
    needs_task: bool = False
    scale: Optional[Scale] = None
    landmarks: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class _RulesRun:
    """What one arm runs with, fixed at the tick that took it (a fresh arm):
    where it came from ("files" / "tab"), the completed rules the engine was
    built from, the sized rewards and the session limit. A re-tick inside a
    recording keeps it; an untick outside one, or the end of the recording,
    drops it (docs/decisions/0281)."""
    settings_from: str
    built_config: dict
    rewards: tuple
    limit: Optional[shaping_limit.ShapingLimitConfig]


class RulesControlView(VisionActuator):
    """Tk module: the Rules tab - controls + executor for the rules engine.

    Mixes in ``VisionActuator`` for the shared ADR-0043 skeleton (fast-view
    subscription, bounded queue, dedicated actuation thread, atomic snapshot);
    this class adds the engine/scale policy, the gate-edge task reset, and the
    thread-safe rule-event log."""

    def __init__(self, parent: tk.Misc, tracker=None, camera=None, pipeline=None,
                 send=None, dispatcher=None, animal_id=None,
                 animal_registry=None, animals_path=None):
        self._parent = parent
        # The reward is sized from the roster reward_ul of the rat in the
        # Task tab's Animal ID box when "Arm rules" is ticked
        # (docs/decisions/0263). ``animal_id`` is that box's getter; the
        # roster is re-read at each arm unless one is injected (tests).
        self._animal_id = animal_id
        self._animal_registry = animal_registry
        self._registry_injected = animal_registry is not None
        self._animals_path = animals_path
        # What the current arm sized (empty until a successful arm, and after
        # every rebuild of the engine), the rat it was sized for, and the
        # files read for it, stamped so Start can tell they changed.
        self._armed_rewards: list = []
        self._rewards_sized = False
        self._armed_animal: Optional[str] = None
        self._arm_stamps: dict = {}
        self._reward_note = ""
        self._tracker = tracker
        self._camera = camera
        # Shared maze-state pipeline (ADR-0041/0042). This tab consumes the pipeline's
        # FAST view (low-dwell) via a worker-side push callback, and folds each state
        # through its OWN TaskEvents + engine on a dedicated actuation thread (below).
        self._pipeline = pipeline
        self._use_worker_actuation = pipeline is not None
        self._send = send                # callable(str) -> None (RigClient.send)
        # Shared reward seam (reward_dispatcher.RewardDispatcher): owns the global
        # rate backstop, the pulse/volume record, and the R<port> send, shared with
        # the Phase 3 controller so a reward is handled identically whichever task
        # drove it (docs/decisions/0054, FW-0019). None -> legacy direct send.
        self._dispatcher = dispatcher
        # The active profile's reward backstop (set on engine build; ADR-0243).
        self._min_interval_ms = DEFAULT_GLOBAL_MIN_INTERVAL_MS
        self.frame = ttk.Frame(parent)
        self._mode = ""                  # last firmware MODE token
        self._engine: Optional[RulesEngine] = None
        self._scale = Scale()
        self._measurements: list = []    # list of measurement dicts
        self._landmark_options: dict = {}  # combobox label -> landmark dict
        # Profiles (reward-shaping phases) + task-event pipeline. See ADR-0026.
        self._config: dict = {}
        self._profiles: dict = {}        # name -> profile dict
        self._active_profile: str = ""
        self._defaults = None            # engine defaults from the loaded config
        self._task_events = None
        self._gate_was_open = False      # gate rising-edge detector (actuation thread)
        self._log_file = None
        self._log_writer = None
        self._log_idx = 0
        self._log_lock = threading.Lock()   # log is written by Tk + actuation thread
        self._log_path: Optional[str] = None
        # The recording session this tab is bound to (docs/decisions/0245), set
        # by the Session panel between Start and Stop; "" when none. While bound,
        # the log is the session's task/rules_<id>.csv and each reward pulse that
        # reached the wire is added to ``_session_pulses`` as (port, pulse_ms).
        # The list is kept after release so Stop can read it, and cleared on the
        # next bind. Both are guarded by ``_log_lock`` (Tk binds/reads, the
        # actuation thread counts).
        self._session_id = ""
        self._session_pulses: list = []
        # Whether a reward reached the wire in the bound session (it ends the
        # profile's first reward), and how many of its pulses were first-
        # reward pulses, for the summary (docs/decisions/0272). Reset at each
        # bind; same lock.
        self._session_rewarded = False
        self._session_first_pulses = 0
        # The bound recording's session limit (docs/decisions/0273): the
        # active profile's, fixed at bind, counted and checked under the same
        # lock. Kept after release so Stop's summary can read it.
        self._limit = shaping_limit.ShapingLimit()
        # Reward pulses sent while NO session is bound, since the rules were
        # last armed (or the last session ended): water the rat earned that no
        # session counts. At the next bind they move to ``_pre_session_pulses``
        # so Start can tell the operator. Same lock.
        self._unbound_pulses: list = []
        self._pre_session_pulses: list = []
        # Reward commands that did not reach the wire, for the status line;
        # restarts with the count above: at a successful arm and at each bind
        # (docs/decisions/0268). The Session panel's note sink receives an
        # auto:send_failed event for each; it is enqueue-only, so the
        # actuation thread may call it.
        self._send_fails = 0
        self._on_intervention = None
        # A copy of the completed rules the running engine was built from, with
        # the live profile selected (None after a failed load); the session's
        # settings record is built from it (docs/decisions/0280, 0282).
        self._built_config: Optional[dict] = None
        # "Settings from: Files / Tab" (docs/decisions/0281). ``_run`` is what
        # the current arm runs with (None between runs); the switch goes back
        # to Files when the Animal ID changes or a session stops. Under Files
        # the editor shows the loaded rules with the rat's roster volume;
        # ``_files_shown`` is what it last filled in, so the poll refills it
        # only when that changes. ``_preview_roster`` is the roster read for
        # that, kept with its file stamp so it is re-read only on a change.
        self._run: Optional[_RulesRun] = None
        self._switch_reset = settings_switch.SwitchReset()
        self._settings_from_var: Optional[tk.StringVar] = None
        self._switch_radios: list = []
        self._files_shown = None
        self._preview_roster = (None, None)   # ((path, stamp), registry)
        # rules.json's bytes as last loaded or saved: the bundle's copy, so an
        # edit on disk without Reload cannot make it disagree with the run
        # (owner, docs/decisions/0282, as 0277 for phase3.json). None while no
        # good file is loaded.
        self._config_bytes: Optional[bytes] = None
        # Plain mirror of the log-status text: the actuation thread sets this (it
        # must NOT touch the Tk StringVar); the Tk poll copies it into _log_status.
        self._log_status_text = "log: off"
        # Rule-event writes that failed, slot -> file name, shown in front of
        # the log line and on the red badge (docs/decisions/0269): "session"
        # = the session's own file could not be opened (kept until the session
        # is released, since later rows go to a loose file outside the bundle),
        # "loose" = a loose file could not be opened, "row" = a row could not
        # be written (both cleared by the next success). Under ``_log_lock``.
        self._write_errors: dict = {}
        self._log_warn_text = ""
        self._closed = False

        # --- actuation thread (ADR-0043 skeleton, shared via VisionActuator) ---
        # The merged queue carries ("frame", bundle) fast pushes + ("lick", line,
        # now) edges; the gate snapshot is the Tk->thread hand-off; the reset flag
        # lets Tk ask the thread (sole owner of task_events) to clear it on a
        # config change.
        self._init_actuator(thread_name="rules-actuation")
        self._act_snapshot = _GateSnapshot()
        self._log_dir_str = self._log_dir()  # refreshed each Tk poll for the thread
        self._task_reset_pending = False

        missing = self._missing_dependency()
        if tracker is None or missing:
            why = ("the tracker core is unavailable"
                   if tracker is None else f"missing dependency:\n{missing}")
            ttk.Label(self.frame, padding=24, anchor="center", justify="center",
                      text=f"Rules tab unavailable - {why}.").pack(
                fill=tk.BOTH, expand=True)
            return

        self._load_zone_map()
        self._load_rules()
        self._load_scale()
        self._build_ui()
        self._refresh_landmark_options()
        self._render_measurements()
        # Subscribe to the fast view + spawn the actuation thread (VisionActuator).
        # Without a pipeline this is a no-op and the tab degrades to the legacy Tk
        # poll path (proximity-only rules); see _poll.
        self._start_actuation()
        self._schedule_poll()
        self._preview_loop = PreviewLoop(
            self.frame, self._preview, PREVIEW_INTERVAL_MS, PREVIEW_MAX_W,
            source=lambda: self._camera.get_latest_frame() if self._camera else None,
            draw=self._draw_preview, is_closed=lambda: self._closed)
        self._preview_loop.start()

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def apply(self, info) -> None:
        """Track firmware mode (Tk) and ROUTE lick edges to the actuation thread.

        Reads the pre-parsed protocol.LineInfo (docs/decisions/0056). The engine
        must stay single-threaded, so a lick edge is never fed to the engine
        here - the RAW line is enqueued (with its arrival timestamp) onto the
        same queue the fast-view frames use, and the actuation thread calls
        ``engine.event`` in arrival order (ADR-0043)."""
        if info.mode is not None:
            self._mode = info.mode.upper()
            return
        if self._engine is None:
            return
        if info.lick is None or self._withdrawn or self._old_receipt(info):
            return
        if self._use_worker_actuation:
            self._enqueue_act(("lick", info.raw, time.monotonic()))
        else:
            # No pipeline: legacy in-line handling on the Tk thread.
            self._engine.enabled = self._gate_open()
            if self._engine.enabled:
                self._execute(self._engine.event(info.raw, time.monotonic()))

    def is_stopping(self) -> bool:
        """Also read under the socket lock; no widget or log access."""
        return self._closing

    def begin_shutdown(self) -> None:
        """Cancel unsent Rules work before waiting on either tab (ADR-0287)."""
        if not self._session_id and not self._withdrawn:
            self.withdraw_permission(clock_snapshot())

    def release_for_switch(self) -> bool:
        """The new tab may send only once the old worker has handed back."""
        if not self.prepare_shutdown():
            return False
        if self._closing and self._armed_at is not None:
            self._retire_engine()
        self._closing = False  # Rules stays withdrawn until a fresh Arm
        return True

    def prepare_shutdown(self) -> bool:
        """Keep permission closed across retries, including before Start."""
        if self._session_id:
            return False
        self.begin_shutdown()
        if not self._closing:
            return True  # the recording's Stop already finished this worker
        finished = self.finish_pending()
        self.disarm()
        return finished

    def close(self) -> None:
        self._closed = True
        # Stop the actuation thread BEFORE closing the log it writes to.
        self._stop_actuation()
        self._stop_log()
        self._closing = False

    def disarm(self) -> None:
        """Disarm the engine (clear the Arm checkbox). Called by the Task tab's
        exclusive selector when this controller is switched away from, so only
        the visible controller can actuate (docs/decisions/0053), and by the
        Session panel when a Rules Shaping session stops (docs/decisions/0245).
        No-op if the tab is unavailable (no Arm checkbox was built).

        The closed gate is handed to the actuation thread at once rather than
        on the next 100 ms poll: Session Stop keeps the Tk thread busy for up
        to several seconds, during which that poll does not run. Outside a
        recording the run's values are dropped, as for an untick
        (docs/decisions/0281)."""
        var = getattr(self, "_enable_var", None)
        if var is not None:
            try:
                var.set(False)
                self._publish_gate_snapshot()
            except tk.TclError:
                pass
            if settings_switch.release_on_untick(self._recording()):
                self._end_run()

    # ------------------------------------------------- recording-session seam
    # What the Session panel needs to record a Rules Shaping session
    # (docs/decisions/0245): the task interface, task_interface.SessionTask
    # (docs/decisions/0265). All of it is called on the Tk thread.
    mode = MODE_RULES

    def set_session_context(self, session_id: str = "", out_dir: str = "",
                            session_t0: Optional[dict] = None) -> None:
        """Bind the rule-event log to a recording session, or release it.

        With a ``session_id``: close any loose log, open
        ``<out_dir>/rules_<session_id>.csv`` NOW with its header row (so a
        session in which no rule fires still has its file), and start a fresh
        count of reward pulses. The pulses sent before this moment, since the
        rules were armed, are set aside for ``pre_session_reward_pulses``.
        With no arguments: close the session's file and stop counting; the
        count stays readable (``session_reward_pulses``). Only a fresh arm
        can generate further automatic events.

        If the session's file cannot be opened, the next event falls back to a
        loose file, and ``current_log_path`` then names a file outside the
        bundle - which the Session panel does not register. The log line warns
        until the session is released (docs/decisions/0269).

        The armed run's session limit is fixed here for the whole recording,
        its clock started at ``session_t0`` (Session Start;
        docs/decisions/0273, 0281)."""
        limit_cfg = self._limit_to_run() if session_id else None
        t0 = (session_t0 or {}).get("mono")
        with self._log_lock:
            self._close_log_locked()
            self._clear_write_error()
            self._session_id = str(session_id or "")
            if self._session_id:
                self._session_pulses = []
                self._session_rewarded = False
                self._session_first_pulses = 0
                self._limit.start(limit_cfg, float(t0) if t0 is not None
                                  else time.monotonic())
                self._pre_session_pulses = self._unbound_pulses
                self._unbound_pulses = []
                self._send_fails = 0
                self._open_log(os.path.join(
                    out_dir, f"rules_{self._session_id}.csv"))
            else:
                self._unbound_pulses = []
                self._log_status_text = "log: off"

    def is_armed(self) -> bool:
        """Whether the "Arm rules" checkbox is on (False if the tab is
        unavailable). Armed is not the same as firing: the gate also needs
        tracking, Free Roam and a scale / zone map."""
        var = getattr(self, "_enable_var", None)
        if var is None:
            return False
        try:
            return bool(var.get())
        except tk.TclError:
            return False

    def current_log_path(self) -> Optional[str]:
        """The rule-event file being written right now, or None when none is
        open."""
        with self._log_lock:
            return self._log_path if self._log_writer is not None else None

    def session_reward_pulses(self) -> list:
        """``(port, pulse_ms)`` of every rule-fired reward pulse that reached
        the wire while a session was bound - the current session's so far, or
        the last one's after release."""
        with self._log_lock:
            return list(self._session_pulses)

    def pre_session_reward_pulses(self) -> list:
        """``(port, pulse_ms)`` of the reward pulses sent BEFORE the current
        (or last) session was bound, counted from when the rules were last
        armed or the previous session ended. That water is in no session's
        total, so Session Start reports it (docs/decisions/0245)."""
        with self._log_lock:
            return list(self._pre_session_pulses)

    def archived_config(self) -> Optional[dict]:
        """The completed rules the running engine was built from, with
        ``active_profile`` set to the profile in use (what the settings record
        lists). None when nothing was loaded."""
        return copy.deepcopy(self._built_config)

    def active_profile(self) -> tuple:
        """``(key, label)`` of the active profile in rules.json, e.g.
        ``("phase2a", "Phase 2a - stem-gated choice (prime at choice)")``;
        empty strings when the file has no profiles."""
        name = self._active_profile or ""
        prof = self._profiles.get(name) if name else None
        label = str(prof.get("label") or "") if isinstance(prof, dict) else ""
        return name, label

    def resolved_settings(self) -> dict:
        """The Rules settings in force right now, for the session manifest: the
        active profile, the non-stem reward probability the engine is running
        (None when the profile has no "choice" rule, i.e. Phase 2a / 2b), and
        whether the rules are armed. A profile picked in this tab's Phase
        dropdown is not written to rules.json until Save is pressed, so the
        bundle's copy of that file alone would not say which profile the
        session ran under."""
        name, label = self.active_profile()
        armed = self.is_armed()
        return {
            "profile": name or None,
            "label": label or None,
            "nonstem_reward_prob": self._running_nonstem_prob(),
            "armed": armed,
            # Each enabled rule's reward as sized at arm: volume, width and
            # where the volume came from (docs/decisions/0263). Empty when the
            # rules are not armed.
            "rewards": ([r.as_dict() for r in self._armed_rewards]
                        if armed and self._rewards_sized else []),
            # The session limit: the bound recording's (fixed at Start), else
            # the active profile's; None = no limit (docs/decisions/0273).
            "session_limit": self._limit_in_force_dict(),
        }

    def _active_limit_config(self):
        """The active profile's session limit, or None (no profile, no
        block, or a block that cannot be read - refused at load)."""
        prof = self._profiles.get(self._active_profile) if self._profiles else None
        try:
            return shaping_limit.parse_session_limit(prof or {},
                                                     self._active_profile)
        except ValueError:
            return None

    def _limit_to_run(self):
        """The session limit a recording started now would run: the armed
        run's, else the active profile's."""
        if self._run is not None:
            return self._run.limit
        return self._active_limit_config()

    def _limit_in_force_dict(self) -> Optional[dict]:
        with self._log_lock:
            cfg = self._limit.cfg if self._session_id else None
            bound = bool(self._session_id)
        if not bound:
            cfg = self._limit_to_run()
        return cfg.as_dict() if cfg is not None else None

    def armed_animal(self) -> Optional[str]:
        """The Animal ID box as it was when the rules were armed - the rat
        whose roster volume the reward was sized from - or None when the rules
        are not armed. Session Start refuses another rat
        (docs/decisions/0263)."""
        if not self.is_armed() or not self._rewards_sized:
            return None
        return self._armed_animal

    def files_changed_since_arm(self) -> list:
        """Names of the files the reward was sized from at arm (animals.json,
        reward_calibration.csv) that changed on disk since; empty when the
        rules are not armed. Session Start refuses meanwhile, as it does for
        Phase 3 (docs/decisions/0263, 0248)."""
        if not self.is_armed() or not self._arm_stamps:
            return []
        return changed_since(self._arm_stamps)

    def armed_registry(self):
        """The roster copy read at the last arm; Start checks the typed id
        against it (docs/decisions/0265). Before the first arm, the injected
        one, else ``animals.json`` read now (None if that fails)."""
        if self._animal_registry is not None or self._registry_injected:
            return self._animal_registry
        try:
            return animals.load_registry(self._animals_path or None)
        except Exception:
            return None

    def start_checks(self) -> StartChecks:
        return StartChecks(files_changed=list(self.files_changed_since_arm()))

    def on_stop(self) -> Optional[str]:
        """Untick "Arm rules", then close the session's rule-event file and
        stop counting, at the moment Stop is pressed: the rat must not earn
        water after Stop that no session counts (docs/decisions/0245). The
        count stays readable for the summary."""
        was_armed = self.is_armed()
        # All sends are accounted for now. Use the original Stop, not the
        # time a stalled worker finished or the operator pressed Stop again.
        self._poll_limit(final=True)
        try:
            self.disarm()
        finally:
            self._gate_was_open = False
            self.set_session_context()
        return "rules disarmed" if was_armed else None

    def after_stop(self) -> None:
        """Keep final counts but give the next animal fresh rules (ADR-0287)."""
        self._switch_reset.see_stop()
        self._retire_engine()
        self._sync_switch()
        self._closing = False

    def _retire_engine(self) -> None:
        """After hand-off discard pending choices and top-ups, not pulse records."""
        self._gate_was_open = False
        self._run = None
        if not self._load_error:
            self._build_engine_for_active(rebuild_editor=False)

    def stream_paths(self) -> dict:
        return {RULES_TASK_STREAM: self.current_log_path()}

    def manifest_provenance(self) -> dict:
        # A profile picked here is not in rules.json until Save, so the
        # bundle's copy of the file alone would not say (docs/decisions/0245).
        return {"rules": self.resolved_settings()}

    def config_copy(self):
        """rules.json's bytes as the tab last loaded or saved them (owner,
        docs/decisions/0282, as 0277 for phase3.json); what ran, with the
        profile, is in the settings record and the manifest. None when no
        good file is loaded: the snapshot then copies the file on disk."""
        if self._built_config is None or self._config_bytes is None:
            return None
        return ("rules.json", self._config_bytes)

    def config_files(self) -> dict:
        return {}

    def settings_used(self):
        """The shaping settings with their sources, for the bundle's
        ``config/session_settings_used.json`` (docs/decisions/0280), or None
        when rules.json did not load or the rules are not armed with their
        rewards sized. Under "Settings from: Tab" every setting with a box
        has source ``tab`` (docs/decisions/0281)."""
        run = self._run
        if self._built_config is None or run is None or not self.is_armed() \
                or not self._rewards_sized:
            return None
        if run.settings_from == settings_switch.TAB:
            return rules_settings.tab_settings(
                run.built_config, rewards=list(run.rewards),
                limit=self._limit_in_force_dict())
        animal = self._armed_animal or ""
        reg = self._animal_registry
        roster_ul = daily_ml = None
        if reg is not None and animal:
            try:
                roster_ul = reg.reward_ul(animal)
                daily_ml = reg.daily_water_ml(animal)
            except Exception:
                roster_ul = daily_ml = None
        return rules_settings.files_settings(
            run.built_config, rewards=list(run.rewards),
            limit=self._limit_in_force_dict(),
            roster_reward_ul=roster_ul, roster_daily_water_ml=daily_ml)

    def stage_label(self) -> str:
        """"Phase 1" / "Phase 2a" / "Phase 2b" from the active profile's
        label (``session_start.rules_stage``; docs/decisions/0079, 0245)."""
        name, label = "", ""
        try:
            name, label = self.active_profile()
        except Exception:
            pass
        return session_start.rules_stage(label, name)

    def current_trial_index(self) -> Optional[int]:
        return None

    def limit_reached(self) -> Optional[dict]:
        """The recording's session limit once reached, while the recording
        runs; None otherwise (docs/decisions/0273)."""
        with self._log_lock:
            if not self._session_id or self._limit.reached is None:
                return None
            return dict(self._limit.reached)

    def pre_start_rewards(self) -> list:
        return self.pre_session_reward_pulses()

    def summary_inputs(self, ctx) -> dict:
        with self._log_lock:
            first = self._session_first_pulses
            limit = self._limit.summary_block()
        return task_summary.rules_summary_kwargs(
            self.session_reward_pulses(), first_reward_pulses=first,
            session_limit=limit)

    def set_intervention_sink(self, cb) -> None:
        """Attach (or clear) the Session panel's enqueue-only note sink; a
        failed reward send is handed to it (docs/decisions/0268)."""
        self._on_intervention = cb

    def _running_nonstem_prob(self) -> Optional[float]:
        """The non-stem reward probability of the first active "choice" rule,
        read from the rule's own ``status()`` - the value the engine uses - or
        None when no such rule is active."""
        if self._engine is None:
            return None
        for rule in self._engine.rules:
            if getattr(rule, "credential", None) != "choice":
                continue
            try:
                prob = rule.status().get("nonstem_reward_prob")
            except Exception:
                prob = None
            if prob is not None:
                return float(prob)
        return None

    # ---------------------------------------------------------- dependencies
    @staticmethod
    def _missing_dependency() -> Optional[str]:
        return missing_dependency("numpy", "opencv-python", "pillow")

    # -------------------------------------------------------------- loading
    def _load_zone_map(self) -> None:
        """Build this tab's per-consumer task-event layer over the shared pipeline.

        The zone map + estimator are now shared (owned by the Maze state tab via
        maze_pipeline; ADR-0041); this tab only needs its own TaskEvents to fold
        the shared RatState stream into reward-rule credentials.
        """
        self._zone_map_error = None
        if TaskEvents is None or self._pipeline is None:
            self._task_events = None
            self._zone_map_error = _MAZE_STATE_IMPORT_ERROR or "maze_state unavailable"
            return
        try:
            self._task_events = TaskEvents()
        except Exception as e:
            self._task_events = None
            self._zone_map_error = f"{type(e).__name__}: {e}"

    def _reset_state_pipeline(self) -> None:
        """Reset only THIS tab's task-event history so an arming session starts
        fresh. The shared estimator is global and is never reset by a consumer
        (its RatState.history is global physical position; ADR-0041).

        Owned by the ACTUATION thread (ADR-0043): the thread calls this on the
        gate rising edge and when Tk requests a reset. Tk must NOT call it while
        the thread runs - use ``_request_task_reset`` instead."""
        try:
            if self._task_events is not None:
                self._task_events.reset()
        except Exception:
            pass

    def _request_task_reset(self) -> None:
        """Tk-side request to clear task-event history (e.g. on a config change).

        While the actuation thread runs it owns ``task_events``, so we only set a
        flag it picks up before the next fold; before the thread starts (during
        __init__) we reset directly."""
        if self._act_thread is not None and self._act_thread.is_alive():
            self._task_reset_pending = True
        else:
            self._reset_state_pipeline()

    def _load_rules(self) -> None:
        """Load rules.json. Supports either a flat top-level ``rules`` list or a
        ``profiles`` map (reward-shaping phases); the active profile builds the
        engine. See ADR-0026. A key the code does not read refuses the file;
        every rule is then laid over its table of defaults, so the engine,
        the editor, Save and the settings record see complete rules
        (docs/decisions/0282).
        """
        try:
            with open(RULES_PATH, "rb") as fh:
                data = fh.read()
            raw = json.loads(data.decode("utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("rules.json must be a JSON object")
            rules_defaults.check_unknown_keys(raw)
            self._config = rules_defaults.complete_rules_config(raw, legacy_editor=True)
            self._config_bytes = data
            self._defaults = EngineDefaults.from_dict(self._config.get("defaults"))
            self._profiles = rules_defaults.legacy_profiles(self._config)
            # A limit block the rig cannot read refuses arming like any
            # broken rules.json (docs/decisions/0273, 0267).
            shaping_limit.validate_profiles(self._profiles)
            if self._profiles:
                # Pick the configured active profile (or the first defined).
                want = self._config.get("active_profile")
                if want not in self._profiles:
                    want = next(iter(self._profiles))
                self._active_profile = want
            else:
                self._active_profile = ""
            self._load_error = None
            self._build_engine_for_active()
            config_problems.resolve("rules.json")
        except Exception as e:
            # Fall back to an empty engine so the tab still loads; arming is
            # refused until a clean reload (docs/decisions/0267).
            self._engine = RulesEngine([], EngineDefaults())
            self._profiles = {}
            self._active_profile = ""
            self._built_config = None
            self._config_bytes = None
            # A missing file is listed too, in plain words (docs/decisions/0271).
            self._load_error = (
                f"{type(e).__name__}: {e}" if os.path.exists(RULES_PATH)
                else config_problems.missing_file_text("rules.json"))
            config_problems.report(
                "rules.json", RULES_PATH,
                config_problems.will_not_arm_note(self._load_error,
                                                  RULES_TASK_NAME))
            self._set_reward_line(*self._idle_reward_line())
        # The engine is always OFF until the user arms it (and the gate opens).
        self._engine.enabled = False

    def _engine_from(self, config: dict):
        """``(engine, built, defaults)`` for the active profile of ``config``
        (or its top-level rules): a new, disabled engine, a copy of
        ``config`` with ``active_profile`` set (what the settings record
        lists), and the engine defaults. Raises if a rule cannot be built."""
        profiles = config.get("profiles") or {}
        if profiles:
            prof = profiles.get(self._active_profile, {})
            rules = prof.get("rules", [])
            defaults = EngineDefaults.from_dict(rules_defaults.profile_defaults(
                config, self._active_profile))
        else:
            rules = config.get("rules", [])
            defaults = EngineDefaults.from_dict(config.get("defaults"))
        cfg = {"version": config.get("version", 1),
               "enabled": False, "defaults": defaults.__dict__, "rules": rules}
        engine = RulesEngine.from_config(cfg)
        engine.enabled = False
        built = copy.deepcopy(config)
        if profiles:
            built["active_profile"] = self._active_profile
        return engine, built, defaults

    def _install_engine(self, engine, built: dict, defaults) -> None:
        """Make ``engine`` the one the gate runs. ``built`` is kept for the
        settings record (see archived_config), taken at every build so a later
        edit that fails validation or a change to the file on disk is not
        mistaken for what is running."""
        self._engine = engine
        self._built_config = built
        # This profile's reward backstop, passed with each Rules fire. It is no
        # longer pushed into the shared dispatcher, where it also set Phase 3's
        # backstop (docs/decisions/0054, 0243).
        self._min_interval_ms = int(defaults.global_min_interval_ms)
        self._request_task_reset()

    def _build_engine_for_active(self, rebuild_editor: bool = True) -> None:
        """(Re)build the engine from the loaded rules' active profile (or
        top-level rules). ``rebuild_editor`` False keeps the editor's boxes
        (the end of a "Tab" run, whose boxes the operator may arm again)."""
        engine, built, defaults = self._engine_from(self._config)
        self._install_engine(engine, built, defaults)
        # A rebuilt engine has unsized rewards (a volume rule fires 0 ms) until
        # the next arm sizes them (docs/decisions/0263).
        self._rewards_sized = False
        self._armed_rewards = []
        self._set_reward_line(*self._idle_reward_line())
        if rebuild_editor:
            self._rebuild_editor()

    def _apply_fast_dwell(self) -> None:
        """Set the pipeline's FAST-view min_dwell (in camera frames) from the
        spinbox (ADR-0042). Leaves the debounced display view untouched."""
        if self._pipeline is None:
            return
        try:
            n = max(1, int(self._fast_dwell_var.get()))
        except (tk.TclError, ValueError):
            messagebox.showinfo("Fast min dwell", "Enter a whole number of frames.")
            return
        try:
            self._pipeline.set_fast_params(
                replace(self._pipeline.fast_params, min_dwell_ticks=n))
        except Exception as e:
            messagebox.showerror("Fast min dwell", f"{type(e).__name__}: {e}")
            return
        self._fast_dwell_var.set(n)

    # ------------------------------------------------- rules.json field editor
    def _active_rule_dicts(self, config: Optional[dict] = None) -> list:
        """The rule dicts of the active profile (or the flat list) of
        ``config``, by default the loaded rules. They are the objects inside
        that config: never edit the loaded ones in place (Save and a "Tab"
        arm work on a copy, docs/decisions/0281)."""
        config = self._config if config is None else config
        profiles = config.get("profiles") or {}
        if profiles:
            prof = profiles.get(self._active_profile, {})
            return list(prof.get("rules", []))
        return list(config.get("rules", []))

    def _config_from_boxes(self) -> dict:
        """A copy of the loaded rules with the editor's boxes laid over the
        active profile's rules and session limit, with ``active_profile`` set.
        What Save writes and what a "Tab" arm runs. Raises ValueError naming
        a box the rig cannot use; the loaded rules are not modified."""
        config = copy.deepcopy(self._config)
        rules = self._active_rule_dicts(config)
        rows = getattr(self, "_editor_rows", [])
        if len(rows) != len(rules):
            raise ValueError("the editor does not match the loaded rules; "
                             "press Reload rules.json")
        new_rules = [rules_tab.rule_from_boxes(
            row["rule"], {k: v.get() for k, v in row["vars"].items()},
            ({k: v.get() for k, v in row["debias"]["vars"].items()}
             if row.get("debias") else None))
            for row in rows]
        profiles = config.get("profiles") or {}
        if profiles:
            prof = profiles[self._active_profile]
            prof["rules"] = new_rules
            limit_vars = getattr(self, "_limit_vars", None)
            if limit_vars:
                shaping_limit.set_session_limit(
                    prof, limit_vars["max_rewards"].get(),
                    limit_vars["max_minutes"].get(), self._active_profile)
            config["active_profile"] = self._active_profile
        else:
            config["rules"] = new_rules
        return config

    def _check_config(self, config: dict) -> None:
        """Raise when ``config``'s active rules or session limit cannot run:
        the checks a loaded file passes, for Save and a "Tab" arm."""
        validate_profile_rules(
            self._active_rule_dicts(config),
            rules_defaults.profile_defaults(config, self._active_profile or None))
        profiles = config.get("profiles") or {}
        if profiles:
            shaping_limit.parse_session_limit(
                profiles.get(self._active_profile, {}), self._active_profile)

    def _rebuild_editor(self) -> None:
        """(Re)build the field editor for the active profile's rules."""
        body = getattr(self, "_editor_body", None)
        if body is None:      # called during __init__ before the UI is built
            return
        for child in body.winfo_children():
            child.destroy()
        self._editor_rows = []
        self._limit_vars = None
        self._limit_widgets = []
        if self._profiles:
            self._build_limit_editor(body)
        rules = self._active_rule_dicts()
        if not rules:
            ttk.Label(body, text="(no editable rules in this phase)").pack(
                side=tk.TOP, anchor="w", padx=4, pady=2)
        for rule in rules:
            self._build_rule_editor(body, rule)
        # Under either position a rebuilt editor starts from what Files runs
        # (owner, docs/decisions/0281).
        self._show_files_values(force=True)

    # ------------------------------------- Settings from: Files / Tab (0281)
    def _recording(self) -> bool:
        with self._log_lock:
            return bool(self._session_id)

    def _position(self) -> str:
        return read_position(self._settings_from_var)

    def _locked(self) -> bool:
        """The switch, the editor, Save, Reload and the Phase dropdown are
        locked while armed or recording."""
        return settings_switch.switch_locked(armed=self.is_armed(),
                                             recording=self._recording())

    def _boxes_editable(self) -> bool:
        return settings_switch.boxes_editable(
            self._position(), armed=self.is_armed(),
            recording=self._recording())

    def _preview_registry(self):
        """The roster for the Files display before Arm: the injected one,
        else animals.json, re-read only when its file stamp changes (the poll
        asks ten times a second). None when it cannot be read."""
        if self._registry_injected:
            return self._animal_registry
        try:
            path = self._animals_path or animals.animals_json_path()
        except Exception:
            return None
        stamp = stamp_files({arm_inputs.ROSTER_STAMP: path}).get(
            arm_inputs.ROSTER_STAMP)
        cached = self._preview_roster
        if cached[0] is None or cached[0] != (path, stamp):
            try:
                reg = animals.load_registry(path)
            except Exception:
                reg = None
            self._preview_roster = ((path, stamp), reg)
        return self._preview_roster[1]

    def _files_roster_ul(self) -> Optional[float]:
        """The roster volume of the rat in the Animal ID box, or None."""
        animal = self._current_animal()
        reg = self._preview_registry() if animal else None
        if reg is None:
            return None
        try:
            return reg.reward_ul(animal)
        except Exception:
            return None

    def _show_files_values(self, force: bool = False) -> None:
        """Fill the editor with what Files runs: the loaded rules, with the
        rat's roster volume in an enabled rule's reward box, labelled "from
        animals.json". Without ``force``, only when that changed since the
        last fill (the poll calls it under Files)."""
        rows = getattr(self, "_editor_rows", None)
        if rows is None:
            return
        roster_ul = self._files_roster_ul()
        shown = (id(self._config), self._active_profile, roster_ul)
        if not force and shown == self._files_shown:
            return
        self._files_shown = shown
        files = self._position() == settings_switch.FILES
        for row in rows:
            rule = row["rule"]
            values = rules_tab.files_box_values(rule, roster_ul)
            from_roster = (roster_ul is not None
                           and bool(rule.get("enabled", True)))
            for key, var in row["vars"].items():
                value = values.get(key)
                if isinstance(var, tk.BooleanVar):
                    var.set(bool(value))
                elif key == rules_tab.REWARD_UL_FIELD and from_roster:
                    var.set(f"{float(value):g}")
                else:
                    var.set(_box_text(value))
            note = row.get("reward_note")
            if note is not None:
                note.set("from animals.json" if files and from_roster else "")
            db = row.get("debias")
            if db:
                db["vars"]["mode"].set(rules_tab.debias_mode(rule))
                for key, value in rules_tab.debias_numbers(rule).items():
                    db["vars"][key].set(str(value))
            self._sync_editor_enable(row)
        limit_vars = getattr(self, "_limit_vars", None)
        if limit_vars:
            prof = self._profiles.get(self._active_profile, {})
            block = prof.get(shaping_limit.SESSION_LIMIT_KEY)
            block = block if isinstance(block, dict) else {}
            for key, var in limit_vars.items():
                var.set(_box_text(block.get(key)))

    def _clear_reward_notes(self) -> None:
        for row in getattr(self, "_editor_rows", []):
            note = row.get("reward_note")
            if note is not None:
                note.set("")

    def _on_settings_from_changed(self) -> None:
        """A click on Files or Tab. Either way the editor starts from what
        Files runs; under Tab it then takes typing (owner,
        docs/decisions/0281)."""
        if self._locked():
            return
        self._show_files_values(force=True)
        if self._position() == settings_switch.TAB:
            self._clear_reward_notes()
        self._sync_settings_locks()

    def _sync_settings_locks(self) -> None:
        """Grey out what is locked while armed or recording, and the boxes
        unless they take typing (Tab, unlocked)."""
        locked = self._locked()
        state = "disabled" if locked else "normal"
        for w in self._switch_radios:
            _set_state(w, state)
        for name in ("_reload_btn", "_save_rules_btn"):
            w = getattr(self, name, None)
            if w is not None:
                _set_state(w, state)
        cmb = getattr(self, "_profile_cmb", None)
        if cmb is not None:
            _set_state(cmb, "disabled" if locked else "readonly")
        editable = self._boxes_editable()
        for w in getattr(self, "_limit_widgets", []):
            _set_state(w, "normal" if editable else "disabled")
        for row in getattr(self, "_editor_rows", []):
            self._sync_editor_enable(row)

    def _sync_switch(self) -> None:
        """Each poll: reset the switch to Files once the Animal ID changed or
        a session stopped (at the first unlocked moment), keep the Files
        display current, and apply the locks."""
        self._switch_reset.see_animal(self._current_animal())
        locked = self._locked()
        if self._switch_reset.take(locked):
            if self._settings_from_var is not None:
                self._settings_from_var.set(settings_switch.FILES)
            self._show_files_values(force=True)
        elif not locked and self._position() == settings_switch.FILES:
            self._show_files_values()
        self._sync_settings_locks()

    def _end_run(self) -> None:
        """Drop the run's values (an untick outside a recording, or Stop).
        After a "Tab" run the engine goes back to the loaded rules; the
        editor keeps its boxes."""
        run, self._run = self._run, None
        if run is not None and run.settings_from == settings_switch.TAB \
                and not self._load_error:
            self._build_engine_for_active(rebuild_editor=False)

    def _build_limit_editor(self, parent: tk.Misc) -> None:
        """The active profile's session limit (docs/decisions/0273): two
        boxes saved into its ``session_limit`` block; an empty box means no
        limit of that kind."""
        prof = self._profiles.get(self._active_profile, {})
        block = prof.get(shaping_limit.SESSION_LIMIT_KEY)
        block = block if isinstance(block, dict) else {}
        box = ttk.LabelFrame(parent, text="Session limit (empty = none)")
        box.pack(side=tk.TOP, fill=tk.X, padx=2, pady=2)
        self._limit_vars = {}
        for col, key in enumerate(shaping_limit.LIMIT_FIELDS):
            ttk.Label(box, text=key + ":").grid(
                row=0, column=2 * col, sticky="w", padx=(2, 4), pady=1)
            var = tk.StringVar(value=_box_text(block.get(key)))
            entry = ttk.Entry(box, width=6, textvariable=var)
            entry.grid(row=0, column=2 * col + 1, sticky="w", padx=2, pady=1)
            tip(entry, f"rules.editor.limit.{key}")
            self._limit_vars[key] = var
            self._limit_widgets.append(entry)

    def _build_rule_editor(self, parent: tk.Misc, rule: dict) -> None:
        template = rule.get("template", "")
        box = ttk.LabelFrame(parent, text=f"{rule.get('id', '?')}  [{template}]")
        box.pack(side=tk.TOP, fill=tk.X, padx=2, pady=2)
        row: dict = {"rule": rule, "template": template, "vars": {},
                     "widgets": {}, "kinds": {}, "debias": None}
        grid = ttk.Frame(box)
        grid.pack(side=tk.TOP, fill=tk.X, padx=2, pady=2)
        for r, (key, kind) in enumerate(RULE_EDIT_FIELDS.get(template, [])):
            row["kinds"][key] = kind
            ttk.Label(grid, text=key + ":").grid(
                row=r, column=0, sticky="w", padx=(2, 4), pady=1)
            # The rule is complete (rules_defaults, docs/decisions/0282): each
            # box shows the value that runs; a null volume is an empty box.
            value = rule.get(key)
            if kind == "bool":
                var: tk.Variable = tk.BooleanVar(value=bool(value))
                w: tk.Widget = ttk.Checkbutton(grid, variable=var)
                if key == "first_reward":
                    w.configure(
                        command=lambda rw=row: self._sync_editor_enable(rw))
            elif key in RULE_FIELD_CHOICES:
                choices = RULE_FIELD_CHOICES[key]
                var = tk.StringVar(value=str(value))
                w = ttk.Combobox(grid, width=16, state="readonly",
                                 values=choices, textvariable=var)
                if key == "credential":
                    w.bind("<<ComboboxSelected>>",
                           lambda _e, rw=row: self._sync_editor_enable(rw))
            else:
                var = tk.StringVar(value=_box_text(value))
                w = ttk.Entry(grid, width=10, textvariable=var)
            w.grid(row=r, column=1, sticky="w", padx=2, pady=1)
            tip(w, f"rules.editor.field.{key}")
            row["vars"][key] = var
            row["widgets"][key] = w
            if key == rules_tab.REWARD_UL_FIELD:
                row["reward_note"] = tk.StringVar(value="")
                ttk.Label(grid, textvariable=row["reward_note"],
                          foreground="#606060").grid(
                    row=r, column=2, sticky="w", padx=2, pady=1)
        if rules_tab.has_debias_form(rule):
            self._build_debias_editor(box, rule, row)
        self._editor_rows.append(row)
        self._sync_editor_enable(row)

    def _build_debias_editor(self, box: tk.Misc, rule: dict, row: dict) -> None:
        """The optional anti-bias sub-form (well_reward only)."""
        frame = ttk.Frame(box)
        frame.pack(side=tk.TOP, fill=tk.X, padx=2, pady=(0, 2))
        ttk.Label(frame, text="debias:").pack(side=tk.LEFT, padx=(2, 4))
        mvar = tk.StringVar(value=rules_tab.debias_mode(rule))
        mcmb = ttk.Combobox(frame, width=8, state="readonly",
                            values=list(rules_tab.DEBIAS_MODES),
                            textvariable=mvar)
        mcmb.pack(side=tk.LEFT, padx=2)
        mcmb.bind("<<ComboboxSelected>>",
                  lambda _e, rw=row: self._sync_editor_enable(rw))
        widgets = {"mode": mcmb}
        variables = {"mode": mvar}
        for key, value in rules_tab.debias_numbers(rule).items():
            ttk.Label(frame, text=f"{key}:").pack(side=tk.LEFT)
            v = tk.StringVar(value=str(value))
            e = ttk.Entry(frame, width=4, textvariable=v)
            e.pack(side=tk.LEFT, padx=2)
            widgets[key] = e
            variables[key] = v
        tip(frame, "rules.editor.debias")
        row["debias"] = {"vars": variables, "widgets": widgets}

    def _sync_editor_enable(self, row: dict) -> None:
        """Grey out every box unless the editor takes typing (Tab, unlocked;
        docs/decisions/0281), and well fields that don't apply to the
        selected credential."""
        editable = self._boxes_editable()
        cred_var = row["vars"].get("credential")
        cred = cred_var.get() if cred_var is not None else ""
        first_var = row["vars"].get("first_reward")
        first_on = bool(first_var.get()) if first_var is not None else False
        for key, w in row["widgets"].items():
            on = editable
            if key == "nonstem_reward_prob":
                on = on and cred in NONSTEM_CREDENTIALS
            elif key in FIRST_REWARD_SUBFIELDS:
                on = on and first_on
            _set_state(w, ("readonly" if key in RULE_FIELD_CHOICES else "normal")
                       if on else "disabled")
        db = row.get("debias")
        if db:
            applies = editable and cred in DEBIAS_CREDENTIALS
            mode = db["vars"]["mode"].get()
            _set_state(db["widgets"]["mode"],
                       "readonly" if applies else "disabled")
            for key in rules_tab.DEBIAS_NUMBER_BOXES:
                on = applies and ((key == "n" and mode == "fixed")
                                  or (key in ("min", "max") and mode == "uniform"))
                _set_state(db["widgets"][key], "normal" if on else "disabled")

    def _save_rules(self) -> None:
        """"Save to rules.json": write what the editor shows for the active
        phase (under Files that includes the rat's roster volume) into
        rules.json, with the phase selection. Works under Files and Tab;
        lists the values that would change and asks first (owner,
        docs/decisions/0281). Nothing is written, and the loaded rules stay
        as they were, while locked, if a box cannot be read, or if the result
        fails the checks a loaded file passes."""
        title = "Save rules"
        if self._locked():
            messagebox.showinfo(title, "Nothing saved: untick Arm rules (and "
                                       "Stop any recording) first.")
            return
        if self._load_error or self._built_config is None:
            messagebox.showerror(
                title, "rules.json could not be used, so nothing was saved:\n"
                       f"{self._load_error}\n\nFix the file, then press "
                       f"{RULES_RELOAD_LABEL}.")
            return
        if not getattr(self, "_editor_rows", []):
            messagebox.showinfo(title, "No editable rules in this phase.")
            return
        # Save rewrites every profile, including hidden pilots. Compare
        # against the exact file the operator edited, even if another
        # editor saves while the confirmation is open (ADR-0290).
        loaded = self._config_bytes

        def check_current_file():
            try:
                with open(RULES_PATH, "rb") as fh:
                    if loaded is not None and fh.read() == loaded:
                        return
            except OSError as exc:
                raise ValueError(f"Cannot verify rules.json: {exc}. "
                                 f"Press {RULES_RELOAD_LABEL} before saving.") from exc
            raise ValueError(f"rules.json changed since it was loaded. "
                             f"Press {RULES_RELOAD_LABEL}, then reapply your edits.")

        try:
            check_current_file()
            config = self._config_from_boxes()
            self._check_config(config)
            rules_defaults.check_unknown_keys(config)
        except Exception as e:
            messagebox.showerror(title, f"Nothing saved:\n{e}")
            return
        changes = settings_switch.config_changes(self._config, config)
        if not changes:
            messagebox.showinfo(title, "rules.json already holds these "
                                       "values; nothing to save.")
            return
        lines = settings_switch.change_lines(changes)
        if not messagebox.askokcancel(
                title,
                f"These rules.json values will change:\n{lines}\n\n"
                "They apply to every rat from the next Arm under Files."):
            return
        try:
            check_current_file()
            save_rules_config(RULES_PATH, config)
        except Exception as e:
            messagebox.showerror(title, f"{type(e).__name__}: {e}")
            return
        self._config = config
        self._profiles = rules_defaults.legacy_profiles(config)
        try:
            with open(RULES_PATH, "rb") as fh:
                self._config_bytes = fh.read()
        except OSError:
            self._config_bytes = None     # the bundle then copies the disk file
        self._build_engine_for_active()
        messagebox.showinfo(
            title, f"Saved {len(changes)} value(s) to rules.json (phase: "
                   f"{self._active_profile or 'flat'}). They apply from the "
                   "next Arm.")

    def _load_scale(self) -> None:
        if not os.path.exists(SCALE_PATH):
            return
        try:
            with open(SCALE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._scale = Scale.from_dict(data)
            self._measurements = list(data.get("measurements", []))
        except Exception:
            self._scale = Scale()
            self._measurements = []

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        pad = dict(padx=4, pady=2)
        content = ttk.Frame(self.frame)
        content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        controls = ttk.Frame(content)
        controls.pack(side=tk.LEFT, fill=tk.Y, anchor="n")
        viewcol = ttk.Frame(content)
        viewcol.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._preview = ttk.Label(viewcol, anchor="center")
        self._preview.pack(side=tk.TOP, fill=tk.BOTH, expand=True, **pad)

        # Arm + reload.
        top = ttk.LabelFrame(controls, text="Engine (actuates reward - off by default)")
        top.pack(side=tk.TOP, fill=tk.X, **pad)
        self._enable_var = tk.BooleanVar(value=False)
        cb = ttk.Checkbutton(top, text="Arm rules", variable=self._enable_var,
                             command=self._on_enable)
        cb.pack(side=tk.LEFT, padx=4, pady=4)
        tip(cb, "rules.enable")
        self._reload_btn = ttk.Button(top, text=RULES_RELOAD_LABEL,
                                      command=self._reload_rules)
        self._reload_btn.pack(side=tk.LEFT, padx=4)
        tip(self._reload_btn, "rules.reload")
        self._settings_from_var, self._switch_radios = build_switch(
            top, command=self._on_settings_from_changed,
            tip_key="rules.settings_from")
        self._reward_var = tk.StringVar(value=REWARD_LINE_IDLE)
        self._reward_lbl = ttk.Label(controls, textvariable=self._reward_var,
                                     anchor="w", justify="left",
                                     wraplength=300)
        self._reward_lbl.pack(side=tk.TOP, fill=tk.X, **pad)
        tip(self._reward_lbl, "rules.reward")
        self._set_reward_line(*self._idle_reward_line())

        # Reward-shaping phase selector (only when rules.json defines profiles).
        if self._profiles:
            prow = ttk.Frame(controls)
            prow.pack(side=tk.TOP, fill=tk.X, **pad)
            ttk.Label(prow, text="Phase:").pack(side=tk.LEFT, padx=(4, 2))
            self._profile_labels = {
                (p.get("label") or name): name
                for name, p in self._profiles.items()}
            self._profile_var = tk.StringVar()
            self._profile_cmb = ttk.Combobox(
                prow, width=28, state="readonly",
                values=list(self._profile_labels.keys()),
                textvariable=self._profile_var)
            # Preselect the active profile's label.
            for label, name in self._profile_labels.items():
                if name == self._active_profile:
                    self._profile_var.set(label)
                    break
            self._profile_cmb.pack(side=tk.LEFT, padx=2)
            self._profile_cmb.bind("<<ComboboxSelected>>", self._on_profile_change)
            tip(self._profile_cmb, "rules.profile")

        # Fast-view actuation dwell (ADR-0042): how many CAMERA FRAMES a zone must
        # be held before the actuation (fast) view commits it. Lower = snappier
        # reward but more jitter-sensitive; independent of the debounced display
        # view the Maze state / Behavior tabs use. Only meaningful with a pipeline.
        if self._use_worker_actuation:
            fastf = ttk.LabelFrame(controls, text="Actuation latency (fast view)")
            fastf.pack(side=tk.TOP, fill=tk.X, **pad)
            ttk.Label(fastf, text="Fast min dwell (frames):").pack(
                side=tk.LEFT, padx=(4, 2))
            try:
                fd = int(self._pipeline.fast_params.min_dwell_ticks)
            except Exception:
                fd = 1
            self._fast_dwell_var = tk.IntVar(value=fd)
            fast_spin = ttk.Spinbox(
                fastf, from_=1, to=30, increment=1, width=6,
                textvariable=self._fast_dwell_var, command=self._apply_fast_dwell)
            fast_spin.pack(side=tk.LEFT, padx=2)
            tip(fast_spin, "rules.fast_min_dwell")
            fast_apply = ttk.Button(fastf, text="Apply",
                                    command=self._apply_fast_dwell)
            fast_apply.pack(side=tk.LEFT, padx=2)
            tip(fast_apply, "rules.fast_min_dwell")

        # Per-rule field editor: tune the active phase's rule(s) and write the
        # changes back to rules.json. See docs/decisions/0031.
        editor = ttk.LabelFrame(controls, text="Rules editor (active phase)")
        editor.pack(side=tk.TOP, fill=tk.X, **pad)
        self._editor_body = ttk.Frame(editor)
        self._editor_body.pack(side=tk.TOP, fill=tk.X)
        self._save_rules_btn = ttk.Button(editor, text="Save to rules.json",
                                          command=self._save_rules)
        self._save_rules_btn.pack(side=tk.TOP, anchor="w", padx=4, pady=(2, 4))
        tip(self._save_rules_btn, "rules.editor.save")
        self._editor_rows: list = []
        self._rebuild_editor()
        self._sync_settings_locks()

        self._status_var = tk.StringVar(value="rules: idle")
        status_lbl = ttk.Label(controls, textvariable=self._status_var,
                               anchor="w", justify="left", wraplength=300)
        status_lbl.pack(side=tk.TOP, fill=tk.X, **pad)
        tip(status_lbl, "rules.status")

        self._gate_var = tk.StringVar(value="")
        ttk.Label(controls, textvariable=self._gate_var, anchor="w",
                  justify="left", wraplength=300,
                  foreground="#a05000").pack(side=tk.TOP, fill=tk.X, **pad)

        # Scale calibration.
        cal = ttk.LabelFrame(controls, text="Measure scale (cm per px)")
        cal.pack(side=tk.TOP, fill=tk.X, **pad)
        row1 = ttk.Frame(cal)
        row1.pack(side=tk.TOP, fill=tk.X, pady=1)
        ttk.Label(row1, text="A:", width=2).pack(side=tk.LEFT)
        self._cmb_a = ttk.Combobox(row1, width=16, state="readonly")
        self._cmb_a.pack(side=tk.LEFT, padx=2)
        tip(self._cmb_a, "rules.measure.a")
        ttk.Label(row1, text="B:", width=2).pack(side=tk.LEFT)
        self._cmb_b = ttk.Combobox(row1, width=16, state="readonly")
        self._cmb_b.pack(side=tk.LEFT, padx=2)
        tip(self._cmb_b, "rules.measure.b")
        row2 = ttk.Frame(cal)
        row2.pack(side=tk.TOP, fill=tk.X, pady=1)
        ttk.Label(row2, text="Known cm:").pack(side=tk.LEFT, padx=(0, 2))
        self._cm_var = tk.StringVar(value="")
        cm_entry = ttk.Entry(row2, width=8, textvariable=self._cm_var)
        cm_entry.pack(side=tk.LEFT, padx=2)
        tip(cm_entry, "rules.measure.cm")
        add_btn = ttk.Button(row2, text="Add", command=self._add_measurement)
        add_btn.pack(side=tk.LEFT, padx=2)
        tip(add_btn, "rules.measure.add")
        self._meas_list = tk.Listbox(cal, height=4)
        self._meas_list.pack(side=tk.TOP, fill=tk.X, padx=2, pady=2)
        self._stats_var = tk.StringVar(value="scale: (none)")
        stats_lbl = ttk.Label(cal, textvariable=self._stats_var, anchor="w")
        stats_lbl.pack(side=tk.TOP, fill=tk.X, padx=2)
        tip(stats_lbl, "rules.measure.stats")
        calbtns = ttk.Frame(cal)
        calbtns.pack(side=tk.TOP, fill=tk.X, pady=2)
        clear_btn = ttk.Button(calbtns, text="Clear", command=self._clear_measurements)
        clear_btn.pack(side=tk.LEFT, padx=2)
        tip(clear_btn, "rules.measure.clear")
        save_btn = ttk.Button(calbtns, text="Save scale", command=self._save_scale)
        save_btn.pack(side=tk.LEFT, padx=2)
        tip(save_btn, "rules.measure.save")

        self._log_status = tk.StringVar(value="log: off")
        log_lbl = ttk.Label(controls, textvariable=self._log_status, anchor="w")
        log_lbl.pack(side=tk.TOP, fill=tk.X, **pad)
        tip(log_lbl, "rules.log")

    # ---------------------------------------------------------- enable/reload
    def _on_profile_change(self, _evt=None) -> None:
        """Switch the active reward-shaping phase and rebuild the engine. The
        dropdown is locked while armed or recording; the switch stays where
        it is and the editor refills with the new phase's Files values
        (owner, docs/decisions/0281)."""
        if self._locked():
            self._show_active_profile()
            return
        label = self._profile_var.get()
        name = getattr(self, "_profile_labels", {}).get(label)
        if not name or name == self._active_profile:
            return
        self._active_profile = name
        self._build_engine_for_active()
        if self._position() == settings_switch.TAB:
            self._clear_reward_notes()

    def _show_active_profile(self) -> None:
        for label, name in getattr(self, "_profile_labels", {}).items():
            if name == self._active_profile:
                self._profile_var.set(label)
                break

    def _on_enable(self) -> None:
        if not self._enable_var.get():
            if settings_switch.release_on_untick(self._recording()):
                self._end_run()
            return
        if self._closing:
            self._enable_var.set(False)
            messagebox.showinfo("Arm rules", "Stop incomplete. Finish Stop before arming again.")
            return
        if not settings_switch.fresh_arm(self._run is not None):
            # A re-tick inside a recording resumes the run: same rules,
            # rewards and limit, nothing re-read (docs/decisions/0281).
            with self._log_lock:
                self._unbound_pulses = []
                self._send_fails = 0
            return
        if self._load_error:
            # No rules to arm: refuse, as Phase 3 does for phase3.json, so
            # Start and the bundle never take the box as "armed"
            # (docs/decisions/0267).
            self._enable_var.set(False)
            self._set_reward_line(*self._idle_reward_line())
            messagebox.showerror(
                "Arm rules",
                config_problems.arm_refusal_text(
                    "rules.json", self._load_error, RULES_TASK_NAME,
                    RULES_RELOAD_LABEL))
            return
        position = self._position()
        if position == settings_switch.TAB:
            try:
                config = self._config_from_boxes()
                self._check_config(config)
                engine, built, defaults = self._engine_from(config)
            except Exception as e:
                self._enable_var.set(False)
                messagebox.showerror(
                    "Arm rules",
                    f"The Rules tab holds a value the rig cannot use:\n{e}\n\n"
                    "Correct it, or switch Settings from back to Files. The "
                    "rules were not armed.")
                return
        else:
            config = None
            engine, built, defaults = self._engine, self._built_config, None
        if self._needs_scale(engine) and not self._scale.valid():
            messagebox.showinfo(
                "Arm rules",
                "No scale calibration yet. Measure the cm/px scale (below) so "
                "the engine can convert rule radii to pixels.")
            self._enable_var.set(False)
            return
        if self._needs_task(engine) and not self._task_ready():
            messagebox.showinfo(
                "Arm rules",
                "This phase needs a maze zone map (zones.json) and the maze-state "
                "estimator. Define the zones in the Tracking tab first.")
            self._enable_var.set(False)
            return
        tab = position == settings_switch.TAB
        rules = self._active_rule_dicts(config)
        if not self._size_rewards_at_arm(engine, rules, tab=tab):
            self._enable_var.set(False)
            return
        if tab:
            self._install_engine(engine, built, defaults)
        prof = (built.get("profiles") or {}).get(self._active_profile)
        try:
            limit = shaping_limit.parse_session_limit(prof or {},
                                                      self._active_profile)
        except ValueError:
            limit = None
        self._run = _RulesRun(settings_from=position, built_config=built,
                              rewards=tuple(self._armed_rewards), limit=limit)
        self._allow_new_run()
        # Only an arm that succeeds starts a fresh count of the rewards given
        # outside a session (see pre_session_reward_pulses): a refused tick
        # must not drop rewards Start has not reported yet
        # (docs/decisions/0267).
        with self._log_lock:
            self._unbound_pulses = []
            self._send_fails = 0

    # ------------------------------------------- reward size at arm (0263)
    def _current_animal(self) -> str:
        """The Animal ID box (Task tab), or "" with no getter wired."""
        if self._animal_id is None:
            return ""
        try:
            return str(self._animal_id() or "").strip()
        except Exception:
            return ""

    def _reward_liquid(self) -> str:
        """The liquid in the line: the shared dispatcher's active liquid,
        pushed from the Session panel's "Reward" field (as Phase 3 reads it)."""
        if self._dispatcher is not None:
            return self._dispatcher.active_liquid
        return DEFAULT_REWARD_LIQUID

    def _reload_reward_inputs(self, *, tab: bool = False) -> None:
        """Re-read animals.json (unless a roster was injected) and
        reward_calibration.csv, and stamp both, so this arm sizes the reward
        from the files as they are now and Start can tell if they change.
        A roster that exists but can't be read keeps the one read before,
        with a note in the wording both tabs share (docs/decisions/0248,
        0264), as do calibration rows that could not be used (0266). Under
        "Settings from: Tab" (``tab``) the note says the typed reward is
        used, since a Tab arm never uses the roster's (0281)."""
        inputs = arm_inputs.read_arm_inputs(
            read_roster=not self._registry_injected,
            roster_path=self._animals_path or None,
            previous_registry=self._animal_registry)
        self._animal_registry = inputs.registry
        self._arm_stamps = inputs.stamps
        notes = arm_inputs.arm_input_notes(
            inputs, no_roster_fallback=(
                "the reward typed on the Rules tab is used" if tab
                else "the profile's reward is used"))
        self._reward_note = "\n".join(
            n for n in (notes.roster, notes.calibration, notes.skipped_rows)
            if n)

    def _size_rewards_at_arm(self, engine, rules: list, *,
                             tab: bool = False) -> bool:
        """Size every enabled rule of ``rules`` (the rules ``engine`` was
        built from) for the rat in the Animal ID box: its roster reward_ul,
        else the rule's reward_ul, else the typed pulse_ms, a volume converted
        through the measured calibration for the liquid in the line
        (docs/decisions/0263). Under "Settings from: Tab" (``tab``) the roster
        is not used: the reward box is what runs (docs/decisions/0281).
        False, with a message, when it cannot be sized; the caller then
        unticks Arm.

        While a recording runs the files are not re-read: a re-arm inside a
        session keeps the roster and curve the session started with."""
        if arm_inputs.should_read_at_arm(
                recording=bool(self._session_id),
                read_at_arm_before=bool(self._arm_stamps)):
            self._reload_reward_inputs(tab=tab)
        animal = self._current_animal()
        reg = self._animal_registry
        roster_ul = None
        label = animal
        if reg is not None and animal:
            try:
                roster_ul = reg.reward_ul(animal)
                label = reg.normalize(animal) or animal
            except Exception:
                roster_ul = None
        if tab:
            roster_ul = None
        try:
            rewards = resolve_rule_rewards(
                rules, liquid=self._reward_liquid(),
                roster_ul=roster_ul, animal=label)
            apply_rule_rewards(engine, rewards)
        except RewardSizeError as e:
            self._rewards_sized = False
            self._armed_rewards = []
            self._set_reward_line(f"Reward not sized: {e}", False)
            messagebox.showerror(
                "Arm rules", f"{e}\n\nThe rules were not armed.")
            return False
        self._armed_rewards = rewards
        self._armed_animal = animal
        self._rewards_sized = True
        text, from_roster = describe_rule_rewards(rewards, typed=tab)
        if self._reward_note:
            text += f"\n{self._reward_note}"
        self._set_reward_line(text, from_roster and not self._reward_note)
        for r in rewards:
            self._log_event(LogEvent("reward_sized", r.rule_id, {
                "port": r.port, "pulse_ms": r.pulse_ms,
                "reward_ul": r.reward_ul, "source": r.source,
                "liquid": r.liquid, "animal": r.animal}), session_only=True)
        return True

    def _idle_reward_line(self):
        """``(text, plain)`` for the reward line before an arm: the lasting
        warning while rules.json could not be used (docs/decisions/0267),
        else the usual hint."""
        if self._load_error:
            return (config_problems.arm_blocked_line(
                "rules.json", self._load_error, RULES_TASK_NAME,
                RULES_RELOAD_LABEL), False)
        return (REWARD_LINE_IDLE, True)

    def _set_reward_line(self, text: str, plain: bool) -> None:
        """Show the reward line under the Arm box: plain when every reward is
        the rat's roster volume, orange otherwise."""
        var = getattr(self, "_reward_var", None)
        if var is None:
            return
        try:
            var.set(text)
            self._reward_lbl.configure(
                foreground=("" if plain else REWARD_NOT_ROSTER_COLOUR))
        except tk.TclError:
            pass

    def _reload_rules(self) -> None:
        """Re-read rules.json (Reload button; locked while armed or
        recording). The editor refills with the file's values; the switch
        stays where it is (owner, docs/decisions/0281)."""
        if self._locked():
            messagebox.showinfo("Reload rules", "Untick Arm rules (and Stop "
                                                "any recording) first.")
            return
        self._load_zone_map()
        self._load_rules()
        if self._position() == settings_switch.TAB:
            self._clear_reward_notes()
        # Refresh the phase dropdown to match the reloaded file.
        if getattr(self, "_profile_cmb", None) is not None:
            self._profile_labels = {
                (p.get("label") or name): name
                for name, p in self._profiles.items()}
            self._profile_cmb["values"] = list(self._profile_labels.keys())
            self._show_active_profile()
        if self._load_error:
            messagebox.showerror("Reload rules", self._load_error)
        else:
            profile = f" (phase: {self._active_profile})" if self._active_profile else ""
            messagebox.showinfo(
                "Reload rules",
                f"Loaded {len(self._engine.rules)} rule(s) from rules.json{profile}.")

    # ------------------------------------------------------------- gating
    def _tracking_running(self) -> bool:
        try:
            return self._camera is not None and self._camera.tracking_enabled()
        except Exception:
            return False

    def _needs_scale(self, engine=None) -> bool:
        """True if any rule of ``engine`` (default: the running one) measures
        cm distances (needs a valid Scale)."""
        engine = self._engine if engine is None else engine
        if engine is None:
            return False
        return any(getattr(r, "needs_scale", False) for r in engine.rules)

    def _needs_task(self, engine=None) -> bool:
        """True if any rule of ``engine`` (default: the running one) needs the
        zone/task-event context."""
        engine = self._engine if engine is None else engine
        if engine is None:
            return False
        return any(getattr(r, "needs_task", False) for r in engine.rules)

    def _task_ready(self) -> bool:
        return bool(self._pipeline is not None and self._task_events is not None
                    and self._pipeline.zones_valid())

    def _shared_gate_block(self) -> Optional[str]:
        """The zone map / tracking / Free Roam checks both task tabs make
        (docs/decisions/0264); the zone map only when a rule uses zones."""
        return task_gate.shared_block_reason(
            zone_map_needed=self._needs_task(),
            zone_map_ok=self._task_ready(),
            tracking_on=self._tracking_running(),
            firmware_mode=self._mode)

    def _gate_block(self) -> Optional[str]:
        """Why the engine may not actuate now, or None when it may: the one
        list behind both the yes/no and the status text (docs/decisions/0265).
        "" = "Arm rules" is not ticked, which the status line leaves blank."""
        if not self._enable_var.get():
            return ""
        if self._limit_stopped():
            return "session cap reached - remove rat, Stop session"
        if self._engine is None or not self._engine.rules:
            return "no rules loaded"
        if not self._rewards_sized:
            return "reward not sized - untick and re-tick Arm rules"
        if self._needs_scale() and not self._scale.valid():
            return "no scale calibration"
        return self._shared_gate_block()

    def _gate_open(self) -> bool:
        """All conditions that must hold before the engine may actuate."""
        return self._gate_block() is None

    def _gate_reason(self) -> str:
        block = self._gate_block()
        if block is None:
            return "ARMED: firing enabled"
        return task_gate.gated_text(block) if block else ""

    # ------------------------------------------------------------- executor
    def _execute(self, actions) -> None:
        for a in actions:
            if isinstance(a, FireReward):
                self._dispatch_reward(a)
            elif isinstance(a, LogEvent):
                self._log_event(a)

    def _dispatch_reward(self, fire: FireReward) -> None:
        """Route a FireReward through the shared dispatcher, then log the outcome.

        The dispatcher owns the global rate backstop + the R<port> send (ADR-0054);
        the reason/suppressed LogEvent that the engine used to pair with each fire
        is now derived from the returned record, so the rule-event CSV is unchanged
        in shape (plus a volume_ul detail). A bare reward-spout fire (sol=1) is
        echoed by the firmware as REWARD,<port>,MANUAL,<ms>, so the GUI tally still
        counts it. See PROTOCOL.md / ADR-0007/0019.

        Once the recording's session limit is reached only the last reward's
        lick top-ups are sent; the first other reward is logged ``suppressed``
        with reason ``session_limit`` and the rules stop (docs/decisions/0273)."""
        if self._withdrawn:
            return
        owed = self._first_reward_owed()
        self._poll_limit()
        if self._limit_refuses(fire.reason):
            self._log_event(LogEvent("suppressed", fire.rule_id,
                                     {"reason": shaping_limit.SUPPRESSED_REASON,
                                      "intended": fire.reason,
                                      "port": fire.port}))
            self._after_reward(fire, False, owed)
            return
        try:
            self._send_reward(fire, owed)
        finally:
            self._poll_limit()

    def _send_reward(self, fire: FireReward, owed: bool) -> None:
        if self._dispatcher is None:
            # Legacy fallback (no shared dispatcher wired): send directly, no
            # backstop/volume record. A send that returns False or raises did
            # not reach the wire (RigClient.send), so it is not counted for the
            # session and is reported like a dispatcher send failure.
            if self._send is None or self._withdrawn:
                return
            try:
                sent = self._send(f"R{fire.port}1,{fire.ms}") is not False
            except Exception:
                sent = False
            if sent:
                self._count_session_pulse(fire.port, fire.ms, fire.reason)
            else:
                self._note_reward_send_failed(fire)
            self._after_reward(fire, sent, owed)
            return
        rec = self._dispatcher.fire(fire.port, fire.ms, reason=fire.reason,
                                    rule_id=fire.rule_id,
                                    min_interval_ms=self._min_interval_ms,
                                    may_send=self._may_send)
        if rec.suppressed_reason == "stopped":
            return
        if rec.fired:
            # Counted for the recording session and logged in one step, so a
            # Stop landing in between can't count a pulse the session's file
            # doesn't hold (docs/decisions/0245).
            self._log_event(LogEvent(rec.reason, rec.rule_id,
                                     {"port": rec.port, "pulse_ms": rec.pulse_ms,
                                      "volume_ul": round(rec.volume_ul, 2)}),
                            session_pulse=(rec.port, rec.pulse_ms))
        else:
            self._log_event(LogEvent("suppressed", rec.rule_id,
                                     {"reason": rec.suppressed_reason,
                                      "intended": rec.reason, "port": rec.port}))
            if rec.suppressed_reason == "send_failed":
                self._note_reward_send_failed(fire)
        self._after_reward(fire, rec.fired, owed)

    # ------------------------------------------- session limit (0273)
    def _limit_refuses(self, reason: str) -> bool:
        """True when the recording's session limit refuses a reward of
        ``reason`` (refusing one that is not a top-up stops the rules)."""
        with self._log_lock:
            return bool(self._session_id) and self._limit.refuses(reason)

    def _limit_stopped(self) -> bool:
        """True while a recording runs whose rules the limit has stopped."""
        with self._log_lock:
            return bool(self._session_id) and self._limit.stopped

    def _poll_limit(self, *, final: bool = False) -> None:
        """Check the recording's session limit now (Tk poll and actuation
        thread). The first time it is reached: one ``session_limit_reached``
        row in the session's file and one ``auto:cap_reached`` note. Never
        raises: it runs on the actuation thread."""
        with self._log_lock:
            now = time.monotonic()
            cutoff = self._stop_at
            if not self._session_id or (cutoff is not None and not final):
                return
            hit = (self._limit.check(cutoff["mono"], cutoff["iso"]) if cutoff
                   else self._limit.check(now, now_iso()))
            pulses = list(self._session_pulses) if hit else []
        if hit is None:
            return
        earned = 0.0
        try:
            liquid = self._reward_liquid()
            earned = sum(reward_volume.reward_volume_ul(ms, port=port,
                                                        liquid=liquid)
                         for port, ms in pulses)
        except Exception:
            pass
        self._log_event(LogEvent("session_limit_reached", "", dict(hit)),
                        session_only=True, stamp=cutoff)
        self._emit_note(AUTO_CAP_REACHED,
                        shaping_limit.reached_note_text(hit, earned), stamp=cutoff)

    def _limit_status(self) -> str:
        """The limit on the status line while recording: the countdown, or
        what fired; "" with no limit."""
        with self._log_lock:
            if not self._session_id:
                return ""
            hit = self._limit.reached
            now = self._stop_at["mono"] if self._stop_at else time.monotonic()
            countdown = self._limit.countdown(now)
        if hit:
            return (f"CAP REACHED ({shaping_limit.limit_text(hit)}) - "
                    "remove rat, Stop session")
        return countdown

    # ------------------------------------------- first reward (0272)
    def _first_reward_owed(self) -> bool:
        """The first reward of a profile that has one is owed while a session
        records and no reward has reached the wire in it yet (only rewards
        sent after Start count; docs/decisions/0272)."""
        with self._log_lock:
            return bool(self._session_id) and not self._session_rewarded

    def _after_reward(self, fire: FireReward, delivered: bool,
                      owed_before: bool) -> None:
        """Tell the engine how a reward went (actuation thread). A blocked
        first reward stays owed for the next arrival; a delivered reward of
        any kind ends the first reward at once, so no stale "owed" reaches
        the next tick; an earned reward delivered first leaves a
        ``first_reward_skipped`` row."""
        engine = self._engine
        if engine is None:
            return
        if fire.reason == REASON_FIRST_REWARD:
            engine.first_reward_delivered(fire.rule_id, delivered)
        if not (delivered and owed_before):
            return
        engine.set_first_reward_allowed(False)
        if fire.reason not in FIRST_REWARD_REASONS and \
                engine.has_first_reward():
            self._log_event(LogEvent(FIRST_REWARD_SKIPPED, fire.rule_id,
                                     {"reason": "earned_first",
                                      "earned": fire.reason}),
                            session_only=True)

    def _note_reward_send_failed(self, fire: FireReward) -> None:
        """A reward command did not reach the wire: nothing was counted, so
        raise the error badge, add one to the status-line counter and hand the
        Session panel an ``auto:send_failed`` note, as Phase 3 does
        (docs/decisions/0268, 0238, 0255). Never raises: it runs on the
        actuation thread."""
        with self._log_lock:
            self._send_fails += 1
        runtime_errors.report(
            "rules_reward_send",
            reward_dispatcher.send_failed_badge_text(
                fire.reason, fire.port, fire.ms))
        self._emit_note(AUTO_SEND_FAILED,
                        reward_dispatcher.send_failed_note_text(
                            fire.reason, fire.port, fire.ms))

    def _emit_note(self, tag: str, text: str, *, stamp=None) -> None:
        """Hand one ``auto:`` note to the Session panel's enqueue-only sink;
        nothing without a sink, and a raising sink is ignored, so a note never
        disturbs the actuation thread (docs/decisions/0268)."""
        cb = self._on_intervention
        if cb is None:
            return
        try:
            cb({"tag": tag, "text": text, "trial_index": None,
                "iso": stamp["iso"] if stamp else now_iso(),
                "mono": stamp["mono"] if stamp else time.monotonic()})
        except Exception:
            pass

    # ------------------------------------------------- actuation thread (2b)
    def _process_act_item(self, item, snap) -> None:
        """Sole caller of engine.tick/event + TaskEvents.update (ADR-0043). Called
        by the shared VisionActuator loop with the atomic gate snapshot; drains
        frames + licks in arrival order so the engine stays single-threaded."""
        engine = self._engine
        if engine is None or self._withdrawn:
            return
        # Owed only while the gate is open, so a reopen re-checks where the
        # rat is (docs/decisions/0272).
        engine.set_first_reward_allowed(
            snap.gate_open and self._first_reward_owed())
        kind = item[0]
        if kind == "frame":
            bundle = item[1]
            # Pending Tk-requested reset (config change) + gate rising edge both
            # clear this consumer's task history before folding the next frame.
            if self._task_reset_pending:
                self._task_reset_pending = False
                self._reset_state_pipeline()
            if snap.gate_open and not self._gate_was_open:
                self._reset_state_pipeline()
            self._gate_was_open = snap.gate_open
            engine.enabled = snap.gate_open
            if not snap.gate_open:
                return
            task = None
            if snap.needs_task and self._task_events is not None:
                task = self._task_events.update(bundle.state)
            actions = engine.tick(bundle.track_result, list(snap.landmarks),
                                  snap.scale, bundle.mono_ts, task=task)
            self._execute(actions)
        elif kind == "lick":
            _, line, now = item
            engine.enabled = snap.gate_open
            if not snap.gate_open:
                return
            self._execute(engine.event(line, now))

    def _publish_gate_snapshot(self) -> None:
        """Tk poll: snapshot the gate + inputs the actuation thread needs, so the
        thread never reads Tk state or the live engine config (ADR-0043)."""
        try:
            landmarks = self._tracker.get_landmarks()
        except Exception:
            landmarks = []
        self._log_dir_str = self._log_dir()
        self._act_snapshot = _GateSnapshot(
            gate_open=self._gate_open(),
            needs_task=self._needs_task(),
            scale=self._scale,
            landmarks=tuple(landmarks or ()))

    # ----------------------------------------------------- rule-event log
    def _log_dir(self) -> str:
        base = _RECORDINGS_DIR
        if self._camera is not None:
            try:
                base = self._camera.get_output_dir()
            except Exception:
                pass
        return os.path.join(base, RULE_LOG_SUBDIR)

    def _ensure_log(self) -> None:
        """Open the loose rule-event log lazily. Called under ``_log_lock`` from
        either the actuation thread (on the first fire) or Tk (nonstem-prob
        edit). A no-op while a log is open - including a recording session's
        own file, opened at Start by ``set_session_context``."""
        if self._log_writer is not None:
            return
        # Use the dir snapshotted on the Tk poll (camera.get_output_dir is a
        # Tk-side read); the actuation thread must not touch it directly.
        log_dir = self._log_dir_str or self._log_dir()
        self._open_log(os.path.join(
            log_dir, f"rules_{time.strftime('%Y%m%d_%H%M%S')}.csv"),
            loose=True)

    def _open_log(self, path: str, loose: bool = False) -> None:
        """Open ``path`` as the rule-event log and write its header row. Called
        under ``_log_lock``. The header is flushed so the file is never empty
        on disk, even if no event follows. ``loose`` = a ``track_logs/`` file,
        not the session's own. A failure is recorded for the log line and the
        red badge (docs/decisions/0269)."""
        name = os.path.basename(path)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self._log_file = open(path, "w", newline="")
            self._log_writer = csv.writer(self._log_file)
            self._log_writer.writerow(list(RULES_LOG_COLUMNS))
            self._log_file.flush()
        except Exception as e:
            self._close_log_locked()
            self._log_status_text = "log: off"
            self._write_failed("loose" if loose else "session", name, e)
            return
        self._clear_write_error("loose")
        self._log_idx = 0
        self._log_path = path
        # Bound to a session but writing a loose file: the session's own file
        # could not be opened, so these rows are not in the bundle. A note says
        # where they are, as the screen forgets it at Stop.
        outside = loose and self._session_id
        self._log_status_text = (f"log: {name} (loose, not in the bundle)"
                                 if outside else f"log: {name}")
        if outside:
            self._emit_note(
                AUTO_WRITE_FAILED,
                f"rule events go to the loose file {RULE_LOG_SUBDIR}/{name}, "
                "not to the bundle")

    def _write_failed(self, slot: str, name: str, exc: Exception) -> None:
        """Record a failed rule-event write. Called under ``_log_lock``."""
        self._write_errors[slot] = name
        self._refresh_log_warn_locked()
        runtime_errors.report("rules_log_file", exc, prefix=f"{name}: ",
                              kind=runtime_errors.KIND_WRITE)

    def _clear_write_error(self, slot: Optional[str] = None) -> None:
        """Forget one failed write (or all with no ``slot``). Called under
        ``_log_lock``."""
        if slot is None:
            self._write_errors.clear()
        else:
            self._write_errors.pop(slot, None)
        self._refresh_log_warn_locked()

    def _refresh_log_warn_locked(self) -> None:
        # A ready-made text, so the Tk poll reads it without taking the lock
        # a writing thread may hold through a slow disk.
        self._log_warn_text = runtime_errors.disk_write_warning(
            self._write_errors.values())

    def _log_status_line(self) -> str:
        """The log line: a loud prefix while a write has failed, then the
        file in use. Reads two plain strings; no lock."""
        return self._log_warn_text + self._log_status_text

    def _count_pulse_locked(self, port, ms, reason: str = "") -> None:
        """Add one reward pulse that reached the wire to the bound session's
        count, or - with no session bound - to the pulses sent outside a
        session (docs/decisions/0245). A pulse in the session also marks it
        rewarded, and a first-reward pulse is counted apart for the summary
        (docs/decisions/0272), and the session limit counts it if it is a
        reward the limit counts (docs/decisions/0273). Called under
        ``_log_lock``."""
        pulse = (int(port), float(ms))
        if self._session_id:
            self._session_pulses.append(pulse)
            self._session_rewarded = True
            if reason in FIRST_REWARD_REASONS:
                self._session_first_pulses += 1
            self._limit.note_reward(reason)
        else:
            self._unbound_pulses.append(pulse)

    def _count_session_pulse(self, port, ms, reason: str = "") -> None:
        """``_count_pulse_locked`` for the no-dispatcher path, which writes no
        log row."""
        with self._log_lock:
            self._count_pulse_locked(port, ms, reason)

    def _log_event(self, ev: LogEvent, session_pulse=None,
                   session_only: bool = False, *, stamp=None) -> None:
        # Under the lock: callable from both the actuation thread (fires) and Tk
        # (the reward_sized rows at arm), so writes never interleave.
        # ``session_pulse`` is the (port, pulse_ms) of a reward that reached the
        # wire; it is counted under the same lock as its row is written.
        # ``session_only`` rows are dropped unless a session is bound.
        with self._log_lock:
            if session_only and not self._session_id:
                return
            if session_pulse is not None:
                self._count_pulse_locked(*session_pulse, reason=ev.name)
            self._ensure_log()
            if self._log_writer is None:
                return
            detail = dict(ev.detail or {})
            port = detail.pop("port", "")
            pulse = detail.pop("pulse_ms", "")
            try:
                wall = stamp["wall"] if stamp else time.time()
                self._log_writer.writerow([
                    self._log_idx, f"{wall:.6f}", self._mode, ev.name,
                    ev.rule_id, port, pulse,
                    json.dumps(detail) if detail else ""])
                self._log_file.flush()
                self._log_idx += 1
            except Exception as e:
                self._write_failed(
                    "row", os.path.basename(self._log_path or "rules"), e)
            else:
                if self._write_errors:
                    self._clear_write_error("row")

    def _stop_log(self) -> None:
        with self._log_lock:
            self._close_log_locked()

    def _close_log_locked(self) -> None:
        """Close the open rule-event log, if any. Called under ``_log_lock``."""
        if self._log_file is not None:
            try:
                self._log_file.close()
            except Exception:
                pass
        self._log_file = self._log_writer = None
        self._log_path = None

    # --------------------------------------------------- scale calibration
    def _frame_size(self):
        """Current full-frame (w, h) from the tracker result or camera frame."""
        try:
            res = self._tracker.snapshot_result()
            if res is not None and res.frame_size and res.frame_size[0]:
                return tuple(res.frame_size)
        except Exception:
            pass
        if self._camera is not None:
            try:
                frame = self._camera.get_latest_frame()
                if frame is not None:
                    h, w = frame.shape[:2]
                    return (w, h)
            except Exception:
                pass
        return None

    def _refresh_landmark_options(self) -> None:
        self._landmark_options = {}
        try:
            landmarks = self._tracker.get_landmarks()
        except Exception:
            landmarks = []
        labels = []
        for lm in landmarks:
            label = lm.get("label") or f"{lm.get('kind')}{lm.get('index')}"
            self._landmark_options[label] = lm
            labels.append(label)
        try:
            self._cmb_a["values"] = labels
            self._cmb_b["values"] = labels
        except Exception:
            pass

    def _add_measurement(self) -> None:
        self._refresh_landmark_options()
        la = self._cmb_a.get()
        lb = self._cmb_b.get()
        if not la or not lb or la == lb:
            messagebox.showinfo("Add measurement",
                                "Pick two different placed landmarks.")
            return
        try:
            known_cm = float(self._cm_var.get())
            if known_cm <= 0:
                raise ValueError
        except ValueError:
            messagebox.showinfo("Add measurement", "Enter a positive cm value.")
            return
        fs = self._frame_size()
        if fs is None:
            messagebox.showinfo("Add measurement",
                                "No camera frame yet (need the frame size).")
            return
        a = self._landmark_options[la]
        b = self._landmark_options[lb]
        w, h = fs
        px = ((float(a["x"]) - float(b["x"])) * w) ** 2 \
            + ((float(a["y"]) - float(b["y"])) * h) ** 2
        px = px ** 0.5
        if px <= 0:
            messagebox.showinfo("Add measurement",
                                "The two landmarks are at the same pixel.")
            return
        self._measurements.append({
            "a": {"kind": a.get("kind"), "index": a.get("index")},
            "b": {"kind": b.get("kind"), "index": b.get("index")},
            "a_label": la, "b_label": lb,
            "ax": float(a["x"]), "ay": float(a["y"]),
            "bx": float(b["x"]), "by": float(b["y"]),
            "known_cm": known_cm, "px": px, "cm_per_px": known_cm / px,
            "frame_size": [w, h],
        })
        self._cm_var.set("")
        self._recompute_scale()
        self._render_measurements()

    def _clear_measurements(self) -> None:
        self._measurements = []
        self._recompute_scale()
        self._render_measurements()

    def _recompute_scale(self) -> None:
        vals = [m["cm_per_px"] for m in self._measurements if m.get("cm_per_px")]
        # Preserve an existing homography (an accuracy upgrade layered on top).
        H = self._scale.homography if isinstance(self._scale, Scale) else None
        if not vals:
            self._scale = Scale(cm_per_px=None, homography=H)
            return
        mean = sum(vals) / len(vals)
        self._scale = Scale(cm_per_px=mean, homography=H)

    def _scale_stats(self):
        vals = [m["cm_per_px"] for m in self._measurements if m.get("cm_per_px")]
        n = len(vals)
        if n == 0:
            return None
        mean = sum(vals) / n
        if n >= 2:
            var = sum((v - mean) ** 2 for v in vals) / (n - 1)
            std = var ** 0.5
        else:
            std = 0.0
        cv = (std / mean) if mean else 0.0
        return {"mean": mean, "std": std, "cv": cv, "n": n}

    def _render_measurements(self) -> None:
        try:
            self._meas_list.delete(0, tk.END)
        except Exception:
            return
        for m in self._measurements:
            self._meas_list.insert(
                tk.END,
                f"{m.get('a_label', '?')}-{m.get('b_label', '?')}: "
                f"{m['known_cm']:.1f} cm / {m['px']:.0f} px = "
                f"{m['cm_per_px']:.4f} cm/px")
        stats = self._scale_stats()
        if stats is None:
            self._stats_var.set("scale: (none - add a measurement)")
        else:
            self._stats_var.set(
                f"scale: {stats['mean']:.4f} cm/px  "
                f"(CV {stats['cv'] * 100:.1f}%, n={stats['n']})")

    def _save_scale(self) -> None:
        stats = self._scale_stats()
        if stats is None:
            messagebox.showinfo("Save scale", "Add at least one measurement.")
            return
        fs = self._frame_size()
        data = {
            "version": 1,
            "frame_size": list(fs) if fs else None,
            "cm_per_px": stats["mean"],
            "measurements": self._measurements,
            "stats": stats,
            "homography": self._scale.homography,
        }
        try:
            with open(SCALE_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            messagebox.showinfo(
                "Save scale",
                f"Saved {os.path.basename(SCALE_PATH)} "
                f"({stats['mean']:.4f} cm/px, CV {stats['cv'] * 100:.1f}%).")
        except Exception as e:
            messagebox.showerror("Save scale", f"{type(e).__name__}: {e}")

    # --------------------------------------------------------- poll + preview
    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            self._poll()
        finally:
            safe_after(self.frame, POLL_INTERVAL_MS, self._schedule_poll)

    def _poll(self) -> None:
        if self._engine is None:
            return
        # Hand the actuation thread a fresh, atomic gate snapshot; mirror the
        # thread-set log status into the Tk label. Actuation itself runs on the
        # worker thread now (ADR-0043) - not here.
        # The time side of the session limit fires here when no reward is
        # due (docs/decisions/0273).
        self._poll_limit()
        self._publish_gate_snapshot()
        self._sync_switch()
        self._log_status.set(self._log_status_line())
        if not self._use_worker_actuation:
            # Legacy fallback (no pipeline): proximity-only rules tick on the Tk
            # poll off the freshest tracker result; task rules need the pipeline.
            gate = not self._withdrawn and self._gate_open()
            self._engine.enabled = gate
            if gate and not self._gate_was_open:
                self._reset_state_pipeline()
            self._gate_was_open = gate
            if gate and not self._needs_task():
                try:
                    res = self._tracker.snapshot_result()
                    self._execute(self._engine.tick(
                        res, self._tracker.get_landmarks(), self._scale,
                        time.monotonic(), task=None))
                except Exception:
                    pass
        # Status line: per-rule state + gate reason.
        parts = []
        for st in self._engine.status():
            armed = " ARMED" if st.get("armed") else ""
            cred = f" [{st['credential']}]" if st.get("credential") else ""
            parts.append(f"{st['id']}{cred}: {st['state']}{armed} "
                         f"(top-ups {st['topups']}/{st['max_topups']}, "
                         f"fires {st['fires']})")
        status = "  |  ".join(parts) if parts else "rules: none loaded"
        if self._sealed and not self._recording():
            status = ("Rules stopped - final reward pulses sent: "
                      f"{len(self.session_reward_pulses())}")
        # Sends that never reached the wire (docs/decisions/0268); the
        # auto:send_failed notes carry the detail.
        fails = reward_dispatcher.send_fail_count_text(self._send_fails)
        extra = "  ".join(t for t in (fails, self._limit_status()) if t)
        self._status_var.set(f"{status}  {extra}" if extra else status)
        self._gate_var.set(self._gate_reason())

    def _draw_preview(self, disp, scale: float) -> None:
        # Recover the full-frame size from the scaled preview: the zone/landmark
        # drawing takes normalized coords times the original (w, h), so
        # disp_size / scale reproduces it to sub-pixel accuracy.
        h, w = disp.shape[0] / scale, disp.shape[1] / scale
        result = self._tracker.snapshot_result() if self._tracking_running() else None
        if _draw_overlay is not None:
            _draw_overlay(disp, scale, self._tracker, result)
        self._draw_zones(disp, scale, (w, h))

    def _draw_zone_polys(self, img, scale: float, frame_size) -> None:
        """Outline the maze zones + well on the preview (task/loop phases)."""
        zm = self._pipeline.zone_map if self._pipeline is not None else None
        if zm is None or not zm.valid():
            return
        w, h = frame_size

        def to_px(pt):
            return (int(pt[0] * w * scale), int(pt[1] * h * scale))

        for z in zm.zones:
            poly = z.polygon
            if len(poly) < 2:
                continue
            for i in range(len(poly)):
                cv2.line(img, to_px(poly[i]), to_px(poly[(i + 1) % len(poly)]),
                         (120, 180, 120), 1, cv2.LINE_AA)
            cv2.putText(img, z.name, to_px(poly[0]), cv2.FONT_HERSHEY_SIMPLEX,
                        0.35, (120, 200, 120), 1, cv2.LINE_AA)
        if zm.well and len(zm.well) >= 2:
            for i in range(len(zm.well)):
                cv2.line(img, to_px(zm.well[i]), to_px(zm.well[(i + 1) % len(zm.well)]),
                         (0, 215, 255), 2, cv2.LINE_AA)

    def _draw_zones(self, img, scale: float, frame_size) -> None:
        """Draw the maze zones (task phases) + each legacy rule's proximity circle."""
        if self._needs_task():
            self._draw_zone_polys(img, scale, frame_size)
        if self._engine is None or not self._scale.valid():
            return
        try:
            landmarks = self._tracker.get_landmarks()
        except Exception:
            return
        for rule in self._engine.rules:
            if not getattr(rule, "enabled", True):
                continue
            ref = getattr(rule, "landmark", None)
            radius_cm = getattr(rule, "radius_cm", None)
            if ref is None or radius_cm is None:
                continue
            lm_px = resolve_landmark(landmarks, ref, frame_size)
            r_px_full = self._scale.cm_to_px(radius_cm)
            if lm_px is None or r_px_full is None:
                continue
            cx, cy = int(lm_px[0] * scale), int(lm_px[1] * scale)
            r = int(r_px_full * scale)
            primed = getattr(rule, "state", "") == "PRIMED"
            color = (0, 215, 255) if primed else (0, 165, 255)  # amber/orange
            cv2.circle(img, (cx, cy), max(1, r), color, 2)
            cv2.putText(img, f"{getattr(rule, 'id', '')} R={radius_cm:g}cm",
                        (cx + 6, cy - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, color,
                        1, cv2.LINE_AA)
