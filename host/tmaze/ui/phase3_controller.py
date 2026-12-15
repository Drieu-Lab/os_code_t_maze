"""
phase3_controller.py - "Phase 3" tab for experiment_control.py.

The thin host shell for the INITIAL host-owned Phase 3 (see docs/decisions/0046):
the whole cued two-alternative task runs on the host, with the firmware reduced
to a real-time actuator (tone synthesis, the reward valve, the Open Ephys TTLs).
It composes two pure cores over the shared maze-state pipeline's FAST view:

  - cue_gate.CueGate  - WHEN the cue sounds (positional, reused from the Cue tab).
  - phase3_task.Phase3Task over trial_sequence.TrialSequence - WHAT tone each
    trial uses, choice scoring, reward, and trial advancement, driven off the
    task-semantic TaskEventFrame stream (task_events.py), not raw beams.

and turns their decisions into firmware commands:
  - cue onset -> ``CUE_ON,CHOICE,<hz>`` / ``CUE_ON,RETURN,<hz>`` (host supplies the
    tone identity, since the firmware trial FSM is off; PROTOCOL v6), offset ->
    ``CUE_OFF``. The RETURN identity is now a balanced hi/lo schedule generated
    per physical arm from the seed and looked up by the arm the rat enters (not a
    random per-onset pick); see docs/decisions/0047.
  - a rewarded choice -> ``R<port>1,<ms>`` at the central well.

It also writes a per-session data file (host/data/phase3_<animal>_<ts>.csv): the
planned Nx3 cue matrix is written on arm and each trial's choice/outcome/reward
and event timestamps are filled in as it resolves. The pure ``phase3_log.Phase3Log``
core owns the table + CSV rendering; this shell only detects the events (from the
gate/task decisions it already computes, plus center-well lick lines snooped in
``apply()`` and routed to the actuation thread) and writes the file atomically.
See docs/decisions/0047.

Threading (mirrors the Cue/Rules tabs, ADR-0043): the pipeline's fast callback
runs inline on the tracking worker and only ENQUEUES the bundle; a dedicated
actuation thread drains the queue and is the SOLE caller of CueGate.step /
TaskEvents.update / Phase3Task.update / self._send, keeping the vision->tone/
reward path off the ~100 ms Tk poll. The Tk poll only publishes an atomic
snapshot (armed + firmware mode + tracking + tunables + seed) and renders status.

DAC authority handshake (as the Cue tab): on the gate's rising edge send
``CUE,VISION`` (host owns the DAC) and build a fresh sequence + task from the
seed; on the falling edge send ``CUE_OFF`` then ``CUE,BEAM``.

Module contract (like the other tabs):
    widget() -> a Tk widget to place in its tab
    apply(line: str) -> None   handle each serial line (mode + CUE echo)
    close() -> None            stop the thread and silence the tone

Safety (this drives reward + the DAC): OFF by default behind an explicit "Arm"
checkbox; the gate additionally requires the firmware to be in Free Roam (the FSM
is off, so the host is the sole task authority) and tracking + a zone map. When
the gate closes the tone is cut and firmware autonomy is restored.
"""

from __future__ import annotations

import json
import math
import os
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
import tkinter as tk
from dataclasses import dataclass, field, replace
from datetime import datetime
from tkinter import messagebox, ttk
from typing import Callable, Optional

from tmaze.core import protocol
from tmaze.core.session import session_plan, session_preview
from tmaze.ui.session_preview_view import PreviewPanel, cued_summary
from tmaze.core import cue_command
from tmaze.core.cue_command import CueStimulus
from tmaze.core.records import animals
from tmaze.core.timeutil import now_iso, receipt_iso
from tmaze.core.cue_gate import CHOICE, RETURN, CueGate, CueParams
from tmaze.core.phase3.alternation import AlternationBlockConfig
from tmaze.core.phase3.debias import DebiasBlockConfig
from tmaze.core import config_problems, runtime_errors
from tmaze.core.phase3.phase3_config import (
    DEFAULT_MAX_TOPUPS, PROBE_ENABLED_KEY, config_from_bytes, default_config,
    reward_min_interval_ms, to_cue_params, to_cue_stimulus,
    to_session_cap_config, to_trial_config)
from tmaze.core.phase3.settings_source import (
    SIDE_KEY, format_probe_windows, parse_probe_windows, tab_values_from)
from tmaze.core.phase3 import cued_presets
from tmaze.core.reward import reward_dispatcher
from tmaze.core.reward.reward_dispatcher import DEFAULT_GLOBAL_MIN_INTERVAL_MS
from tmaze.core.phase3 import session_cap
from tmaze.core.phase3.session_cap import SessionCapConfig
from tmaze.core.phase3.trial_sequence import (
    GEN_BALANCED, GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS)
from tmaze.core.phase3.excursion_log import (
    ExcursionLog, OUTCOME_SCORED, classify as classify_excursion)
from tmaze.core.phase3.phase3_log import Phase3Log, Phase3StateSnapshot
from tmaze.core.session import task_summary
from tmaze.core.session.session_log import clock_snapshot
from tmaze.core.session.session_meta import MODE_PHASE3
from tmaze.core.session.task_interface import StartChecks, collect_parts
from tmaze.core.session.session_notes import (
    AUTO_ALT_END, AUTO_ALT_START, AUTO_BACK, AUTO_CAP_REACHED,
    AUTO_DEBIAS_END,
    AUTO_DEBIAS_START, AUTO_FIRMWARE_RESET, AUTO_PROBE_DISABLED,
    AUTO_PROBE_ENABLED, AUTO_PROBE_END, AUTO_PROBE_START, AUTO_REPEAT,
    AUTO_RESUME, AUTO_SEND_FAILED, AUTO_SKIP, AUTO_UNCUED)
from tmaze.core import task_gate
from tmaze.core.phase3.phase3_task import (
    ABANDONED, CORRECT, INCORRECT, UNCUED, Phase3Config, Phase3Task)
from tmaze.core.reward.reward_dispenser import WellDispenser
from tmaze.core.reward.reward_volume import (
    format_volume, reward_volume_ul, use_prepared_calibration)
from tmaze.core.rig_config import load_rig_config
from tmaze.paths import host_dir
from tmaze.ui.trial_ribbon_view import (
    _ARM_SHORT, _CELL_CURRENT_BG, _UNSET, TrialRibbonView,
    progress_signature)
from tmaze.core.phase3.trial_sequence import LEFT, RIGHT, TrialConfig, TrialSequence
from tmaze.io.vision_actuator import VisionActuator

try:
    from tmaze.core.task_events import TaskEvents
except Exception:  # pragma: no cover
    TaskEvents = None  # type: ignore

try:
    from tmaze.ui.tooltips import tip
except Exception:  # pragma: no cover
    def tip(*_a, **_k):  # type: ignore
        return None

POLL_INTERVAL_MS = 100          # snapshot publish + status refresh (Tk)
VERSION_QUERY_INTERVAL_S = 5.0  # re-ask VERSION while an AM run waits on the board

# Reward top-ups at the central well after the correct-choice prime (ADR-0069),
# delivered via the SAME shared WellDispenser the reward-shaping phases use
# (ADR-0068). The default top-up count is owned by phase3_config
# (DEFAULT_MAX_TOPUPS), the single source the config file + the tab start from.
# Within-visit lick spacing for a top-up (ms). 0 leans on the lick debounce + the
# shared dispatcher's global rate backstop (ADR-0054) to space fires; the debounce
# rejects electrical bounce / bursts on the lick line.
PHASE3_TOPUP_COOLDOWN_MS = 0
PHASE3_LICK_DEBOUNCE_MS = 150

# SOL echoes that can stamp a trial's reward_cmd_fw_ms: the reward spouts R1-R3
# (columns 0-2 of SOLENOID_TABLE in firmware/common/rig_config.h). Columns 3/4 are
# the drain and rinse, which never carry reward (docs/decisions/0256).
REWARD_SOLS = (0, 1, 2)

# Preparation requires fresh originals. There is no fallback run (ADR-0294).
PHASE3_PATH = os.path.join(str(host_dir()), "phase3.json")
PHASE3_TASK_NAME = "Phase 3"
PHASE3_RELOAD_LABEL = "Reload"

# The name the presets file's stamp is kept under; Start's "changed since
# arm" refusal shows it (docs/decisions/0275).
PRESETS_STAMP = cued_presets.PRESETS_FILE_NAME

# The cue-type buttons' labels, also used by the "set by preset" badge.
_STIM_TEXT = {cue_command.STIM_TONE: "Tone",
              cue_command.STIM_AM_NOISE: "AM noise"}

SIDE_LEFT = "left"
SIDE_RIGHT = "right"
_SIDE_VALUE = {SIDE_LEFT: True, SIDE_RIGHT: False}
# Phase 3 writes its trial + excursion CSVs ONLY into a live session's task/
# folder (docs/decisions/0049); when armed WITHOUT a session it keeps the planned
# matrix in memory until Start binds a folder (Increment 4b, docs/decisions/0177)
# - so there is no host/data orphan and no such module-level fallback dir.

# Physical return arm ("left"/"right", from CueGate) -> trial_sequence side int,
# to look up that arm's planned return cue (see docs/decisions/0047).
_SIDE_OF_ARM = {"left": LEFT, "right": RIGHT}

# In-tab progress visualization (docs/decisions/0051). The trial ribbon strip
# itself (cells + colours) now lives in trial_ribbon_view.TrialRibbonView so it
# can be shared with the Rig view (docs/decisions/0057); this tab keeps only the
# scrollable planned-trial list below it (which reuses the ribbon's shared
# short-labels / highlight colour, imported above).
SEQ_LIST_ROWS = 8               # visible rows of the scrollable planned-trial list

# The error-badge entry for each data file this tab writes (docs/decisions/0269).
_WRITE_ERROR_SOURCE = {"task": "phase3_trial_file",
                       "excursions": "phase3_excursion_file"}


def _now_iso() -> str:
    """Host wall-clock stamp for a logged event (offset-aware, ms resolution;
    docs/decisions/0182)."""
    return now_iso()


def _trial_basename(session_id):
    """Match the bundle name, including spaces in a canonical ID (ADR-0294).

    Keep manual callers from supplying a path instead of one name.
    """
    if any(c in session_id for c in '/\\:*?"<>|'):
        session_id = protocol.sanitize_animal_id(session_id)
    return f"phase3_{session_id}"


@dataclass(frozen=True)
class _RunValues:
    """Controller adapters only. No second choice of settings (ADR-0294)."""
    config: dict
    animal: str
    params: CueParams
    trial_config: TrialConfig
    stimulus: CueStimulus
    session_cap: SessionCapConfig
    seed: int
    cue_source: str
    cue_overrides: bool
    levels: dict
    liquid: str
    daily_water_ml: Optional[float]

    @classmethod
    def from_preview(cls, shown):
        plan = shown.proposed
        values = plan.values()
        cfg = values["config"]
        side = next(r for r in values["settings"] if r["setting"] == SIDE_KEY)
        base = config_from_bytes(dict(plan.inputs)["phase3.json"])
        overrides = side["value"] != base["sequence"]["high_tone_is_left"]
        return cls(cfg, plan.selection.animal, to_cue_params(cfg), to_trial_config(cfg),
                   to_cue_stimulus(cfg), to_session_cap_config(cfg), shown.schedule.state.seed,
                   side["source"], overrides, values["levels"], values["liquid"], plan.daily_water_ml)


@dataclass(frozen=True)
class _Phase3Snapshot:
    """Atomic, immutable Tk->thread hand-off (read whole by the actuation thread).

    ``gate_open`` folds armed + firmware-mode + tracking readiness; the rest are
    the tunables the thread needs so it never touches Tk state.
    """
    gate_open: bool = False
    levels: dict = field(default_factory=dict)
    liquid: str = ""
    params: CueParams = field(default_factory=CueParams)
    seed: int = 0
    reward_incorrect: bool = False
    # Reward dispensing (ADR-0069): the correct-choice prime pulse width and the
    # number of lick-triggered top-ups allowed at the well after it. Applied on
    # arm (like the seed / reward_incorrect), so a mid-session edit takes effect on
    # the next arm.
    reward_pulse_ms: int = 500
    max_topups: int = DEFAULT_MAX_TOPUPS
    reward_port: int = 2
    # Phase 3's own reward backstop from phase3.json (docs/decisions/0243),
    # passed with each fire so the Rules tab's setting no longer decides it.
    reward_min_interval_ms: int = DEFAULT_GLOBAL_MIN_INTERVAL_MS
    # Where ``reward_pulse_ms`` came from (docs/decisions/0191): "config" (the
    # tab field / phase3.json), "animals.json:reward_ul" (an explicit per-animal
    # volume, which wins) or "animals.json:daily_water_ml" (derived from the
    # animal's daily target under the session cap). ``daily_water_ml`` is the
    # target itself (None when the animal has none) for the water-target readout,
    # whichever source sized the reward.
    reward_pulse_source: str = session_cap.SOURCE_CONFIG
    daily_water_ml: Optional[float] = None
    # Resolved schedule/tone config from phase3.json (FW-0024/ADR-0070); the
    # sequence is built from this on arm instead of the hardcoded default.
    trial_config: TrialConfig = field(default_factory=TrialConfig)
    # Where the resolved cue->side mapping came from (ADR-0186): "config"
    # (phase3.json) or "animals.json"; ``cue_mapping_overrides`` is True when a
    # per-animal value disagreed with phase3.json (surfaced to the operator).
    cue_mapping_source: str = "config"
    cue_mapping_overrides: bool = False
    # Tone or AM noise for this session (docs/decisions/0222); fixed at arm.
    stimulus: CueStimulus = field(default_factory=CueStimulus)
    # Which point the task uses as the rat's position, "com" or "dlc_head"
    # (the Tracking tab switch; docs/decisions/0230).
    position_source: str = "com"
    animal: str = ""
    session_id: str = ""
    session_out_dir: str = ""
    # Canonical session anchor (manifest t0 = host wall+mono+iso at Start Session),
    # handed down from the Session controller so the Phase 3 header can self-anchor
    # to the one instant every stream shares (docs/decisions/0124). None before
    # Start Session / on a manual arm.
    session_t0: Optional[dict] = None
    # Operator "pause cues" toggle (Rig-view button; docs/decisions/0058). When
    # set, the actuation thread silences any tone and freezes trial progress
    # without disarming (the gate stays open).
    paused: bool = False
    # Session cap (docs/decisions/0190): N scored trials or M minutes since
    # Session Start, whichever first, then a soft stop. Resolved from phase3.json
    # on the Tk poll like the other tunables.
    session_cap: SessionCapConfig = field(default_factory=SessionCapConfig)
    # How many times the operator has unticked the Arm checkbox (counted on the Tk
    # side by a variable trace, so an untick while tracking is off and no frames
    # flow is still seen). A gate rising edge whose count differs from the one the
    # run was armed/resumed with is an operator re-arm, not a flicker
    # (docs/decisions/0210).
    disarm_count: int = 0


class Phase3ControlView(VisionActuator):
    """Tk module: the Phase 3 tab - host-owned cued task, firmware as actuator.

    Mixes in ``VisionActuator`` for the shared ADR-0043 skeleton (fast-view
    subscription, bounded queue, dedicated actuation thread, atomic snapshot);
    this class adds the cue-gate / task policy, the DAC-authority handshake, and
    the per-session data log."""

    def __init__(self, parent: tk.Misc, camera=None, pipeline=None, send=None,
                 dispatcher=None,
                 animal_id: Optional[Callable[[], str]] = None,
                 roster_path=None):
        self._parent = parent
        self._camera = camera
        self._pipeline = pipeline
        self._send = send                 # callable(str) -> None (RigClient.send)
        # Shared reward seam (reward_dispatcher.RewardDispatcher): the ONE place a
        # reward is gated (global rate backstop), recorded (pulse/volume), and sent
        # (R<port>), shared with the Rules engine so a Phase 3 reward is handled
        # identically to a rules reward (docs/decisions/0054, FW-0019). None -> a
        # direct send fallback (no backstop) so the tab still works standalone.
        self._dispatcher = dispatcher
        # The single host-side animal-id source (the Task tab's shared field;
        # docs/decisions/0053). None -> no id (manual arms fall back to "unknown").
        self._animal_id = animal_id
        self._host = Path(PHASE3_PATH).parent
        self._roster_path = Path(roster_path or animals.animals_json_path())
        self._preview = session_preview.SessionPreview(
            host=self._host, roster=self._roster_path, dry_run=True)
        self._selection = self._token = self._prepared = None
        self._run = self._next = None
        self._animal_registry = self._liquid_var = None
        self._editing = self._shared = None
        self._dirty = self._filling = False
        self._stamp = None
        self._was_armed = False
        # Auto-event sink (docs/decisions/0111): a thread-safe callable(event: dict)
        # the Session controller attaches (set_intervention_sink) to receive an
        # operator-intervention record whenever a trial-control override fires on
        # this actuation thread (debias / de-alternation edges, Back / Skip /
        # Repeat). Enqueue-only on the callee's side; None when unattached (a manual
        # arm, or a standalone tab) -> the events are simply not recorded.
        self._on_intervention: Optional[Callable[[dict], None]] = None
        self.frame = ttk.Frame(parent)
        self._mode = ""                   # last firmware MODE token
        # Last firmware session-clock ms seen on ANY line, tracked on the serial-
        # reader thread to detect a mid-session Due reboot: a fresh PROTO handshake
        # after we've seen a running clock (>0) is a firmware reset (S8,
        # docs/decisions/0184). None until the first timed line arrives.
        self._last_fw_ms: Optional[int] = None
        # Firmware serial protocol from the ``0,PROTO`` handshake or a VERSION
        # reply (reader thread writes, Tk reads a plain int). An AM-noise session
        # will not arm until this is known and new enough (docs/decisions/0222).
        self._fw_proto: Optional[int] = None
        self._version_asked_mono = 0.0
        self._closed = False

        # State owned by the actuation thread.
        self._gate = CueGate()
        self._task: Optional[Phase3Task] = None
        self._seq: Optional[TrialSequence] = None
        self._task_events = TaskEvents() if TaskEvents is not None else None
        self._gate_was_open = False
        self._last_fw_cue = ""            # last firmware CUE echo (for status)
        # The armed run's cue stimulus (docs/decisions/0222), fixed at arm.
        self._stimulus = CueStimulus()
        # Trial index awaiting a firmware-clock echo (docs/decisions/0165): set on
        # the actuation thread when the CHOICE cue / prime reward is COMMANDED, then
        # bound to the trial's *_fw_ms cell when the firmware CUE,ON / SOL,REWARD
        # echo comes back (routed from the serial thread via _enqueue_act). First
        # echo wins, then cleared. Actuation-thread state; init here so an echo that
        # arrives before a session is armed is a harmless no-op.
        self._pending_cue_ack_index: Optional[int] = None
        self._pending_return_cue_ack_index: Optional[int] = None
        self._pending_reward_ack_index: Optional[int] = None
        # Session data log (plan matrix + live outcomes; ADR-0047), and the state
        # needed to fill it: which cue is sounding (to route the CUE_OFF edge) and
        # the file path. All touched only by the actuation thread. The trial-start
        # edge is no longer tracked here - it reads task_events.departed_hub_via_stem
        # (FW-0027), so the HUB->stem departure is computed once, in the pure core.
        self._log: Optional[Phase3Log] = None
        self._log_path: Optional[str] = None
        # Timestamped per-excursion event log (ADR-0109): one row per outbound trip
        # (stem + non-stem), written beside the trial CSV in the session task/
        # folder. Same actuation-thread-only ownership + atomic write as _log.
        self._excursion_log: Optional[ExcursionLog] = None
        self._excursion_path: Optional[str] = None
        # The choice-cue-on stamp of the CURRENT outbound trip (set when the choice
        # cue sounds, a prior frame), so a scored stem excursion can carry the
        # relative cue-zone dwell (choice_time - cue_on; ADR-0108). Per-trip: it is
        # cleared on each (re)arm / silence-and-rearm.
        self._choice_cue_on_iso: Optional[str] = None
        # Shared session id when armed via the Session controller (docs/decisions/
        # 0048); "" on a manual arm. Set on the Tk thread, snapshotted to the thread.
        self._session_id = ""
        # Session output dir (the session's task/ folder; docs/decisions/0049); ""
        # -> the default host/data/ location for a manual arm.
        self._session_out_dir = ""
        # Canonical session anchor (manifest t0) once Start Session hands it down
        # via set_session_context; stamped into the log header on rebind (ADR-0124).
        self._session_t0: Optional[dict] = None
        self._active_cue: Optional[str] = None
        # A CUE_OFF that did not reach the wire (docs/decisions/0238): None, or
        # ``(trial_index, log_stop)`` of the stop still owed. While set, the tone
        # may still be playing, so _active_cue stays flagged and every frame
        # resends CUE_OFF BEFORE any new cue - the firmware ignores CUE_ON while a
        # tone plays. Actuation-thread only, like _active_cue.
        self._cue_off_pending: Optional[tuple] = None
        self._stop_silenced_iso = None  # first successful Stop silence, across retries
        self._quit_pending = False  # a failed Quit is for recovery only, not a new run
        # Operator controls (Rig-view buttons; docs/decisions/0058). ``_paused`` is
        # a plain Tk-thread bool (button + poll both run on the Tk thread) folded
        # into the atomic snapshot for the actuation thread. ``_restart_count``
        # tags each restart's data file so a restart never clobbers the prior run.
        self._paused = False
        self._restart_count = 0
        # Session cap state (docs/decisions/0190). ``_cap_reached`` is None while
        # running; once a limit is met it holds ``{reason, iso, trial_index,
        # completed, elapsed_s}`` and the actuation thread behaves as if paused
        # (no cue, no reward). Stop disarms and keeps the final cap result
        # for the summary. The next arm starts fresh (ADR-0287).
        # ``_cap_base_done`` is the scored count at Start, so the trial
        # limit counts from Start, not Arm. During a run only the actuation
        # thread writes the cap state - the Start anchor is taken by
        # the rebind command, not on the Tk thread - and read by the cap check
        # directly, never through a snapshot copy that could still hold the
        # previous run's start (docs/decisions/0262). The Tk status poll reads it.
        self._cap_reached: Optional[dict] = None
        # What the trial limit counts: NORMAL scored trials only (correct or
        # incorrect, ``not dec.probe``). The whole unrewarded probe block (trigger +
        # forced trials) runs ON TOP of the limit, so the rat always gets
        # ``max_trials`` chances at reward (docs/decisions/0205).
        self._cap_scored = 0
        self._cap_base_done = 0
        self._cap_anchored = False
        self._cap_t0: Optional[dict] = None
        # How many times a mid-session gate REOPEN was resumed rather than treated
        # as a fresh arm (docs/decisions/0120). Surfaced in the status line so the
        # operator knows a tracking flicker did not restart / overwrite the run;
        # reset on every real (re)arm.
        self._reopen_resumes = 0
        # Operator re-arm detection (docs/decisions/0210). ``_disarm_count`` is
        # Tk-written (the Arm checkbox trace); the other three are actuation-thread
        # state: the count and the plan settings the live run was armed (or last
        # resumed) with, and whether a resume left changed settings unapplied.
        self._disarm_count = 0
        self._armed_disarm_count = 0
        self._armed_settings: Optional[tuple] = None
        self._unapplied_settings = False
        # The center-well lick channel (reward-collection lick), from the shared
        # rig-config pin map (ADR-0021/0022); None if unavailable -> no lick times.
        self._center_lick = load_rig_config().lick_index_by_role.get("center")
        # Shared reward dispenser (ADR-0068): owns the correct-choice prime + the
        # lick top-up mechanics at the central well, driven with prime_on=
        # "credential" so the pulse fires the instant a choice is scored (out at
        # the choice arm, as today) and licks at the well top up. Built on arm from
        # the snapshot's reward knobs; None until then. Its FireReward intents are
        # routed through the shared dispatcher (rate backstop + volume record).
        self._well: Optional[WellDispenser] = None
        # The trial the current prime was logged against, so a later top-up lick
        # (which lands after the trial has advanced) is attributed to the right row.
        self._reward_trial_index: Optional[int] = None
        # Live tallies (thread-written, Tk-read for status).
        self._correct = 0
        self._incorrect = 0
        # UNCUED trips this run (a choice committed with no cue that trip;
        # docs/decisions/0171) - shown in the status line so the operator sees the
        # rig failing to cue. The authoritative cumulative count is the log
        # snapshot (live + archived); this mirrors it for the live readout.
        self._uncued = 0
        # Cue commands that did NOT reach the wire this run (docs/decisions/0173):
        # the send reported failure, so no cue onset was logged and (for CHOICE) the
        # trip scores UNCUED. Shown in the status line so a dropped cue is visible.
        self._send_fails = 0
        # Mid-session firmware reboots detected + survived this run (S8,
        # docs/decisions/0184); shown in the status line, counted from a real arm.
        self._fw_resets = 0
        # Unrewarded probe-trial tallies (probe_blocks.py): scored probe trials and
        # of those how many were correct, for the conditional status segment.
        self._probe_done = 0
        self._probe_correct = 0
        self._reward_count = 0
        self._reward_ul = 0.0            # session dispensed volume (prime + top-ups)
        self._reward_pulses = 0          # ...and its pulse count
        # Water of the runs a Restart ended during the current recording, so the
        # cap note, the water target and the summary count the whole recording
        # (owner, 2026-12-09; docs/decisions/0262): ``(session_id, runs, ul,
        # pulses)``, replaced whole so the Tk thread can read it at Stop.
        self._earlier_runs: tuple = ("", 0, 0.0, 0)
        self._active_seed = 0
        # Latest immutable table snapshot for cross-tab readers (the stats panel +
        # trial ribbon; docs/decisions/0050). Published by the actuation thread via
        # atomic reference assignment, read by published_state(); no lock needed
        # (mirrors the _snapshot Tk<->thread hand-off, ADR-0043). None until armed.
        self._state: Optional[Phase3StateSnapshot] = None

        # Widget construction only; a failed preparation never runs defaults.
        self._config_path = PHASE3_PATH
        self._config = default_config()
        self._report_base_problem()
        self._refusing_arm = False
        # Disk-write failures we could not persist (slot -> failing file name). A
        # failed atomic write of the trial CSV or the excursion log means data is
        # NOT on disk; rather than swallow it (the old silent `except OSError:
        # pass`), record it per-file and surface it loudly in the status line so
        # the operator notices, and clear a slot once its next write succeeds
        # (docs/decisions/0121). Actuation-thread-only, like the log itself.
        self._write_errors: dict = {}

        # --- actuation thread (ADR-0043 skeleton, shared via VisionActuator) ---
        self._init_actuator(thread_name="phase3-actuation")
        self._act_snapshot = _Phase3Snapshot()
        self._status_text = "phase 3: off"
        # Change-signature of the last progress render (ribbon + planned-trial
        # list), so the Tk poll only rebuilds those widgets when the published
        # table actually changes, not every 100 ms (docs/decisions/0051). Starts
        # as a sentinel so the first poll always draws (None is a valid signature).
        self._progress_sig = _UNSET

        if pipeline is None or TaskEvents is None:
            reason = ("the maze-state pipeline (tracker) is not available"
                      if pipeline is None else "task_events is unavailable")
            ttk.Label(self.frame, padding=24, anchor="center", justify="center",
                      text=f"Phase 3 tab unavailable - {reason}.").pack(
                fill=tk.BOTH, expand=True)
            return

        self._build_ui()
        # Subscribe to the fast view + spawn the actuation thread (VisionActuator).
        self._start_actuation()
        self._schedule_poll()

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def set_intervention_sink(
            self, cb: Optional[Callable[[dict], None]]) -> None:
        """Attach (or clear) the auto-event sink the Session controller drains
        (docs/decisions/0111). ``cb`` MUST be thread-safe / enqueue-only: it is
        called on this tab's actuation thread. Set on the Tk thread before a run,
        mirroring the other injected seams (animal_id/dispatcher)."""
        self._on_intervention = cb

    def apply(self, info) -> None:
        """Track the firmware mode (Tk) and reflect CUE echoes for status.

        Reads the pre-parsed protocol.LineInfo (docs/decisions/0056). Also snoop
        center-well lick edges (the reward-collection lick) and hand them to the
        actuation thread. Tk delivers receipts and takes over the stopped
        log only after the worker has finished (ADR-0287)."""
        if self._old_receipt(info) and info.mode is None and info.version is None:
            return
        # A fresh PROTO handshake after we've already seen a running firmware clock
        # means the Due rebooted mid-session (S8, docs/decisions/0184). Hand it to
        # the actuation thread (sole actuator) to re-assert CUE,VISION + log it;
        # carry the last ms seen before the reset. Guard on _last_fw_ms > 0 so the
        # INITIAL startup handshake (clock still 0) is not mistaken for a reset.
        if protocol.is_boot_handshake(info.raw):
            self._fw_proto = protocol.proto_version_from(info.parsed)
            if self._last_fw_ms is not None and self._last_fw_ms > 0:
                self._enqueue_act(("firmware_reset", self._last_fw_ms, _now_iso()))
            self._last_fw_ms = 0
            return
        if info.parsed is not None:
            self._last_fw_ms = info.parsed.ms
        if info.version is not None:
            self._fw_proto = info.version[0]
            return
        if info.mode is not None:
            self._mode = info.mode.upper()
            return
        if info.cue is not None:
            state, kind, freq = info.cue
            seed = protocol.cue_seed_from(info.parsed)
            am = " AM" if seed is not None else ""
            self._last_fw_cue = (f"fw: {kind} @ {freq} Hz{am}" if state == "ON"
                                 else "fw: off")
            # The firmware's cue-on echo carries the cue onset on the firmware
            # clock; route its ms to the actuation thread (sole log writer) to
            # stamp the trial's choice_cue_on_fw_ms (docs/decisions/0165) or
            # return_cue_on_fw_ms (docs/decisions/0166), plus the AM noise seed
            # (docs/decisions/0222).
            if state == "ON" and info.parsed is not None:
                if kind == CHOICE:
                    self._enqueue_act(("cue_ack", info.parsed.ms, seed))
                elif kind == RETURN:
                    self._enqueue_act(("return_cue_ack", info.parsed.ms, seed))
            return
        # A solenoid / reward echo carries the reward pulse on the firmware clock
        # (docs/decisions/0165); route its ms to stamp the trial's reward_cmd_fw_ms.
        # A drain/rinse SOL echo is not a reward and must not stamp it (ADR-0256).
        reward_sol = info.sol is not None and info.sol[1] in REWARD_SOLS
        if (info.reward is not None or reward_sol) and info.parsed is not None:
            self._enqueue_act(("reward_ack", info.parsed.ms))
            return
        lick = info.lick
        if lick is not None and self._center_lick is not None:
            index, rising = lick
            if rising and index == self._center_lick:
                fw_ms = info.parsed.ms if info.parsed is not None else None
                # Log the same instant as serial, even when Tk receives the
                # batch at Stop. Leave the live dispenser clock unchanged.
                wall = getattr(info, "recv_wall", None)
                iso = receipt_iso(wall) if wall is not None else _now_iso()
                self._enqueue_act(("lick", iso, fw_ms, time.monotonic()))

    def is_stopping(self) -> bool:
        """Socket-safe check, including Quit between Arm and Start (ADR-0287)."""
        return self._closing or self._quit_pending

    def release_for_switch(self, *, review=False) -> bool:
        """Close pre-Start work without treating a switch as a recorded Stop."""
        if not self.prepare_shutdown(switching=True):
            return False
        if hasattr(self, "_enable_var"):
            self.disarm()
            if review:
                self._refresh_preview()  # keep the draw and still-applicable edits
            else:
                self._reset_draft()
        self._quit_pending = False  # the old worker stays sealed until Arm
        return True

    def prepare_shutdown(self, *, switching=False) -> bool:
        """Keep the broker and Tk retries alive until silence is sent (ADR-0287)."""
        self._quit_pending = True
        if self._session_id:
            return False  # the recording must finish first
        # Until Arm is retired, a cue may also be playing before Start.
        # Stop that worker's run once, just as for a recording.
        if self._armed_at is not None and not self._withdrawn:
            self.withdraw_permission(clock_snapshot())
        if self._closing:
            if not self.finish_pending():
                self._enable_var.set(False)  # cannot Start while Quit waits
                return False
            self.on_stop()
            if switching:
                self._closing = False  # no new seed or settings reset on a switch
            else:
                self.after_stop()
        if self._cue_off_pending and not self._cue_off():
            return False
        # Rules may still be finishing a send. Don't admit a new Arm while
        # the shared shutdown can still pause on that worker.
        return True

    def close(self) -> None:
        self._closed = True
        # Stop the actuation thread + unsubscribe (VisionActuator) before the
        # best-effort DAC restore below.
        self._stop_actuation()
        # Quit can follow Stop without another poll. Restoring beam control
        # does not silence an existing tone. Retry before broker disconnect,
        # without stamping a closed trial file (ADR-0287).
        if self._gate_was_open or self._cue_off_pending or self._active_cue:
            if not self._cue_off() and self._cue_off_pending:
                self._cue_off()
        if self._gate_was_open:
            self._send_cmd("CUE,BEAM")
        self._quit_pending = False

    # ----------------------------------------------- Session controller seams
    def is_armed(self) -> bool:
        """Whether the "Arm Phase 3" checkbox is on. The Session controller now
        REQUIRES Phase 3 to be armed before a session can start (it no longer arms
        Phase 3 itself); see docs/decisions/0060. False if the tab is unavailable
        (no ``_enable_var``)."""
        if not hasattr(self, "_enable_var"):
            return False
        try:
            return bool(self._enable_var.get())
        except tk.TclError:
            return False

    def set_session_context(self, session_id: str = "", out_dir: str = "",
                            session_t0: Optional[dict] = None) -> None:
        """Record the coordinated session's id + output folder WITHOUT arming.

        The Session controller calls this on Start once it has confirmed Phase 3 is
        already armed (docs/decisions/0060), and again with no arguments on Stop to
        RELEASE the context. The ``session_id`` is threaded into the data-file name
        + header so it correlates with the video + manifest, and ``out_dir`` is the
        session's ``task/`` folder the data file is written into (docs/decisions/
        0049). ``session_t0`` is the manifest anchor (host wall+mono+iso at Start
        Session) stamped into the header on rebind so the file self-anchors to the
        one shared instant (docs/decisions/0124). Unlike the old ``arm()`` this does
        NOT flip the Arm checkbox.

        Because the gate is already open by now, no rising edge will re-run
        ``_arm_session``, so this also asks the actuation thread to re-point an
        already-open data file at the new session (docs/decisions/0066). No-op if
        the tab is unavailable (no pipeline)."""
        if not hasattr(self, "_enable_var"):
            return
        self._session_id = session_id or ""
        self._session_out_dir = out_dir or ""
        self._session_t0 = session_t0
        if not session_id:
            self._log_path = self._excursion_path = None
        # Publish the new context BEFORE asking for the rebind: the Tk poll would
        # otherwise be up to POLL_INTERVAL_MS behind, and the thread would rebind
        # using the PREVIOUS session's snapshot.
        try:
            self._publish_snapshot()
        except tk.TclError:
            return
        if session_id:
            self._enqueue_act(("cmd", "rebind"))

    def arm(self, session_id: str = "", out_dir: str = "") -> None:
        """Arm Phase 3, recording an optional coordinated ``session_id`` / ``out_dir``
        (see docs/decisions/0048, 0060).

        Records the shared ``session_id`` (threaded into the data-file name +
        header so it correlates with the video + manifest) and, optionally, the
        session's ``out_dir`` (its ``task/`` folder, docs/decisions/0049) that the
        data file is written into; then flips the Arm checkbox. The task still
        starts only once the gate opens (Free Roam + tracking + a valid zone map),
        exactly as a manual arm. No-op if the tab is unavailable (no pipeline).

        Note: the Session controller no longer calls this - it requires Phase 3 to
        be armed first and only sets the session context (set_session_context);
        this remains for a direct/programmatic arm. See docs/decisions/0060.
        """
        if not hasattr(self, "_enable_var"):
            return
        self._session_id = session_id or ""
        self._session_out_dir = out_dir or ""
        self._enable_var.set(True)

    def disarm(self) -> None:
        """Disarm Phase 3. No-op if tab unavailable.

        Switching away also retires the final display. Session Stop itself
        keeps the final results available (ADR-0287)."""
        if not hasattr(self, "_enable_var"):
            return
        self._enable_var.set(False)
        if self._state is not None and self._state.finished:
            self._state = None
            self._status_text = "phase 3: off"
            self._clear_cap_anchor()  # Stop handed the run back to Tk
        else:
            self._enqueue_act(("cmd", "cap_clear"))
        self._session_id = ""
        self._session_out_dir = ""
        self._session_t0 = None

    def current_log_path(self) -> Optional[str]:
        """Path of the in-progress session data file, or None until the gate
        opens and a session starts. Used by the Session controller's manifest."""
        return self._log_path

    def published_state(self) -> Optional[Phase3StateSnapshot]:
        """Latest immutable Phase 3 table snapshot for cross-tab readers (the
        stats panel + trial ribbon), or None until a session is armed. Thread-safe:
        the actuation thread publishes a fresh immutable snapshot by atomic
        reference assignment; this getter just returns the current reference
        (docs/decisions/0050; mirrors the _snapshot hand-off, ADR-0043)."""
        return self._state

    # ------------------------------------------------ operator button seams
    # The Rig-view trial-control buttons (docs/decisions/0058) call these from the
    # Tk thread. Skip/Repeat/Back/Extend/Restart enqueue a command the actuation
    # thread applies (it is the sole task-state mutator); Pause is a Tk-thread bool
    # folded into the snapshot. All are no-ops when the tab is unavailable.
    def skip_current_trial(self) -> None:
        """Abandon the current trial, stop the cues, advance to the next (pending
        the rat's return to the hub)."""
        self._enqueue_act(("cmd", "skip"))

    def repeat_current_trial(self) -> None:
        """Abandon the current trial and re-run the SAME trial (don't advance)."""
        self._enqueue_act(("cmd", "repeat"))

    def step_back_trial(self) -> None:
        """Step back one trial (undo an accidental advance) and clear its row."""
        self._enqueue_act(("cmd", "back"))

    def extend_trials(self) -> None:
        """Append one balanced block of trials to the live plan (docs/decisions/0059)."""
        self._enqueue_act(("cmd", "extend"))

    def restart_session(self, fresh_cap: bool = False) -> None:
        """Regenerate the session from the seed at trial 1 into a fresh data file.

        During a recording ``fresh_cap`` is the operator's choice for the session
        limit: True starts a fresh budget, trials and minutes, from the Restart;
        False (the default, which cannot add water) keeps counting the current
        one (docs/decisions/0262)."""
        self._enqueue_act(("cmd", "restart" if fresh_cap else "restart_keep_cap"))

    def restart_asks_about_cap(self) -> bool:
        """Whether a Restart now must ask the operator about the session limit:
        a recording is running and the limit is on (docs/decisions/0262).
        Outside a recording the next Start takes a fresh limit anyway."""
        return bool(self._session_id) and bool(self._current_session_cap().enabled)

    def set_paused(self, paused: bool) -> None:
        """Mute/unmute the cues (freezes trial progress without disarming)."""
        if not self._withdrawn:
            self._paused = bool(paused)

    def toggle_paused(self) -> bool:
        """Flip the pause state; return the new value (for the toggle button)."""
        self.set_paused(not self._paused)
        return self._paused

    def is_paused(self) -> bool:
        return self._paused

    def cap_reached(self) -> Optional[dict]:
        """The session-cap hit for the current run (docs/decisions/0190) as
        ``{reason, iso, trial_index, completed, elapsed_s}``, or None while the
        cap has not fired. Read on the Tk thread by the Session controller at Stop
        so the summary records WHICH limit ended the session."""
        hit = self._cap_reached
        return dict(hit) if hit else None

    # The debias corrective-block override (Rig-view / control-bar button). These
    # only do anything under the "debias_blocks" generator; they enqueue a command
    # the actuation thread applies (it owns the task), taking effect on the NEXT
    # committed trial (the current trial's side is already fixed). See debias.py.
    def start_debias_block(self) -> None:
        """Operator: force a corrective block to start (side inferred from bias)."""
        self._enqueue_act(("cmd", "debias_start"))

    def end_debias_block(self) -> None:
        """Operator: end the current corrective block early."""
        self._enqueue_act(("cmd", "debias_end"))

    def toggle_debias_block(self) -> None:
        """Flip between a side-bias corrective block and normal trials, based on the
        currently published scheduler state. Under "intervention_blocks" a block of
        a DIFFERENT kind (alternation) is left to its own toggle: end here only when
        a side-bias block is the one running."""
        st = self._state
        active = getattr(st, "active_kind", "") if st is not None else ""
        if (st is not None and st.debias_state == "INTERVENTION"
                and active in ("side_bias", "")):
            self.end_debias_block()
        else:
            self.start_debias_block()

    # The de-alternation corrective-block override (second Rig-view button). Only
    # meaningful under the "intervention_blocks" generator with the alternation
    # child enabled; enqueued like the debias override (applied on the next
    # committed trial). See alternation.py / intervention_stack.py.
    def start_alternation_block(self) -> None:
        """Operator: force a de-alternation block to start (forces the last choice)."""
        self._enqueue_act(("cmd", "alt_start"))

    def end_alternation_block(self) -> None:
        """Operator: end the current de-alternation block early."""
        self._enqueue_act(("cmd", "alt_end"))

    def toggle_alternation_block(self) -> None:
        """Flip a de-alternation block on/off from the published scheduler state."""
        st = self._state
        active = getattr(st, "active_kind", "") if st is not None else ""
        if active == "alternation":
            self.end_alternation_block()
        else:
            self.start_alternation_block()

    def debias_active(self) -> bool:
        """Whether a closed-loop generator is in effect this session (so the
        control bar can enable/disable its toggle)."""
        st = self._state
        return st is not None and st.generator != "balanced"

    # The unrewarded probe-block controls (Rig-view / control-bar button). There is
    # NO manual start: a probe fires automatically on the correct-choice window
    # trigger (probe_blocks.py / docs/decisions/0134). The operator can DISABLE
    # probes mid-session so no window fires (docs/decisions/0137) and re-enable them;
    # a disable also aborts any running block. This works under ANY generator (probes
    # are orthogonal to the closed-loop stack). Enqueued like the other overrides and
    # applied on the actuation thread.
    def end_probe_block(self) -> None:
        """Operator: end a running probe block early (abort)."""
        self._enqueue_act(("cmd", "probe_end"))

    def probe_override_allowed(self) -> bool:
        """Before Start only the preview can change the probe choice (ADR-0295)."""
        return bool(self._session_id) and not self._withdrawn

    def toggle_probe_armed(self) -> None:
        """Flip probes mid-recording only, even if the button hasn't refreshed."""
        if self.probe_override_allowed():
            self._enqueue_act(("cmd", "probe_toggle"))

    # --------------------------------------------------------------- thread
    def _process_act_item(self, item, snap) -> None:
        """Sole caller of CueGate.step / TaskEvents.update / Phase3Task.update /
        self._send (ADR-0043). Called by the shared VisionActuator loop with the
        atomic snapshot; splits frames from routed center-well lick edges."""
        # While finishing, retain received evidence and Start's pending
        # file binding, never replay frames or edits as new trials (ADR-0287).
        if self._withdrawn and (not self._session_id or item[0] == "frame"
                                or (item[0] == "cmd" and item[1] != "rebind")):
            return
        if (self._state is not None and self._state.finished
                and item[0] != "frame" and item != ("cmd", "version")):
            # A fresh Arm may need VERSION to open the gate for noise cues.
            # Nothing else should edit the previous table before that frame.
            return
        if item[0] == "lick":
            self._process_lick(item[1], item[2], item[3])
        elif item[0] == "cmd":
            self._process_command(item[1], snap)
        elif item[0] == "cue_ack":
            self._process_cue_ack(item[1], item[2] if len(item) > 2 else None)
        elif item[0] == "return_cue_ack":
            self._process_return_cue_ack(item[1], item[2] if len(item) > 2 else None)
        elif item[0] == "reward_ack":
            self._process_reward_ack(item[1])
        elif item[0] == "firmware_reset":
            self._process_firmware_reset(item[1], item[2])
        else:
            self._process_frame(item[1], snap)

    def _arm_session(self, snap: _Phase3Snapshot, *, restart_index: int = 0,
                     keep_cap: bool = False) -> None:
        """Rising-edge setup: fresh sequence + task from the seed; take the DAC.

        ``restart_index`` > 0 means this is an operator Restart (docs/decisions/
        0058), not a gate rising edge: it tags the data-file name (``_r<n>``) so the
        aborted run's file is preserved. A normal arm (index 0) resets the counter."""
        if restart_index == 0:
            self._restart_count = 0
        self._gate.reset()
        if self._task_events is not None:
            self._task_events.reset()
        # Sequence + tones come from phase3.json (resolved into the snapshot;
        # FW-0024/ADR-0070) instead of the hardcoded default.
        self._seq = TrialSequence(snap.trial_config, seed=snap.seed)
        cfg = Phase3Config(reward_incorrect=snap.reward_incorrect,
                           reward_port=snap.reward_port,
                           reward_pulse_ms=snap.reward_pulse_ms)
        self._task = Phase3Task(self._seq, cfg)
        # Fresh dispenser for this run: prime fires at the scored choice
        # (prime_on="credential") and licks at the central well top up, up to
        # snap.max_topups (ADR-0068/0069). The port is the central reward port,
        # which is also the center-well lick index (ADR-0022), so on_lick matches.
        self._well = WellDispenser(
            {"port": cfg.reward_port, "pulse_ms": cfg.reward_pulse_ms,
             "max_topups": snap.max_topups,
             "lick_debounce_ms": PHASE3_LICK_DEBOUNCE_MS, "prime_on": "credential"},
            default_topup_cooldown_ms=PHASE3_TOPUP_COOLDOWN_MS, rule_id="phase3")
        self._reward_trial_index = None
        self._stimulus = snap.stimulus
        self._levels = snap.levels
        self._run_liquid = snap.liquid
        self._active_seed = snap.seed
        self._armed_disarm_count = snap.disarm_count
        self._armed_settings = self._plan_settings(snap)
        self._unapplied_settings = False
        self._carry_restart_water(snap, restart=bool(restart_index))
        self._correct = self._incorrect = self._reward_count = 0
        self._uncued = 0
        self._send_fails = 0
        self._probe_done = self._probe_correct = 0
        self._reopen_resumes = 0             # a fresh run: no reopens yet
        self._fw_resets = 0                  # ...nor firmware reboots (ADR-0184)
        self._reward_ul = 0.0
        self._reward_pulses = 0
        self._active_cue = None
        # A CUE_OFF still owed from the previous run keeps retrying (the tone may
        # still be sounding), but its stop stamp belongs to the old run's table.
        if self._cue_off_pending is not None:
            self._cue_off_pending = (self._cue_off_pending[0], False)
        self._pending_cue_ack_index = None
        self._pending_return_cue_ack_index = None
        self._pending_reward_ack_index = None
        # A fresh run starts with a fresh cap budget (docs/decisions/0198, 0262).
        # Its anchor is normally taken at the first Session Start; a run that
        # begins inside a recording is anchored here instead.
        self._anchor_cap_for_new_run(snap, restart=bool(restart_index),
                                     keep=keep_cap)
        # Start a fresh session data file: the planned matrix is written now, then
        # each trial's outcome is filled in as it resolves (ADR-0047). When armed
        # via the Session controller the shared session_id names the file (so the
        # video + Phase 3 file share the stamp) and is stamped into the header;
        # otherwise fall back to <animal>_<stamp> (docs/decisions/0048).
        animal = snap.animal or "unknown"
        if snap.session_id:
            base = _trial_basename(snap.session_id)
        else:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = f"phase3_{protocol.sanitize_animal_id(animal)}_{stamp}"
        if restart_index:
            base = f"{base}_r{restart_index}"
        self._log = Phase3Log(self._seq, animal=animal, session_start_iso=_now_iso(),
                              reward_incorrect=snap.reward_incorrect,
                              reward_pulse_ms=snap.reward_pulse_ms,
                              max_topups=snap.max_topups,
                              session_id=snap.session_id,
                              session_t0=snap.session_t0,
                              return_enabled=snap.params.return_enabled,
                              cue_calibration=self._resolve_cue_calibration(),
                              high_tone_is_left_source=snap.cue_mapping_source,
                              session_cap=snap.session_cap,
                              reward_pulse_source=snap.reward_pulse_source,
                              daily_water_ml=snap.daily_water_ml,
                              stimulus=snap.stimulus,
                              noise_gain_pct=self._levels.get("noise_gain_pct"),
                              position_source=snap.position_source)
        # Bind + write into the session's task/ folder ONLY when armed via a
        # session (docs/decisions/0049). When armed WITHOUT one (the ADR-0060
        # arm-before-Start order, or a standalone tab), keep the planned matrix IN
        # MEMORY: _log_path stays None so _write_log is a no-op and no host/data
        # orphan is created. The Start rebind (_rebind_session_output) binds the
        # real path and does the first write, which renders the WHOLE table - so
        # any trials run between arm and Start are preserved (docs/decisions/0066,
        # 0177 Increment 4b).
        if snap.session_out_dir:
            self._log_path = os.path.join(snap.session_out_dir, f"{base}.csv")
            self._write_log()
        else:
            self._log_path = None            # in memory until a session exists
        # Fresh excursion-event log alongside the trial CSV (ADR-0109), named in
        # lockstep with the trial file (so a restart's _r<n> tag carries over).
        self._excursion_log = ExcursionLog(
            animal=animal, session_id=snap.session_id, session_start_iso=_now_iso(),
            session_t0=snap.session_t0)
        self._excursion_path = self._excursion_path_for(self._log_path)
        self._choice_cue_on_iso = None
        if self._excursion_path is not None:
            self._write_excursion_log()
        self._publish_state(armed=True)      # expose the fresh plan to other tabs
        self._send_cmd("CUE,VISION")         # host owns the DAC; suppress auto-tone

    # ------------------------------------------------- operator button commands
    def _process_command(self, name: str, snap: _Phase3Snapshot) -> None:
        """Apply one Rig-view trial-control command (docs/decisions/0058).

        Runs on the actuation thread like every other core call, so it is the sole
        mutator of the task state. Skip/Repeat/Back cut any sounding tone and clear
        the per-trip cue/gate state, so the (new) current trial is "pending start"
        - its choice cue only re-arms once the rat is back at the hub and heads up
        the stem again."""
        if name == "extend":
            self._extend_trials(snap)
            return
        if name in ("restart", "restart_keep_cap"):
            self._restart_session(snap, keep_cap=name == "restart_keep_cap")
            return
        if name == "rebind":
            # A new recording has none of the old one's runs.
            self._earlier_runs = ("", 0, 0.0, 0)
            self._take_cap_anchor(snap)
            self._rebind_session_output(snap)
            return
        if name == "cap_clear":
            self._clear_cap_anchor()
            return
        if name == "version":
            self._send_cmd("VERSION")
            return
        if self._task is None or self._seq is None or self._log is None:
            return
        idx = self._task.index
        iso = _now_iso()
        if name in ("debias_start", "debias_end", "alt_start", "alt_end"):
            # Operator override of the closed-loop scheduler (debias.py /
            # alternation.py). Latched on the task, applied on the next committed
            # trial; publish so the panel/control-bar reflect the request promptly.
            if name == "debias_start":
                self._task.force_debias_block(None)
                self._emit_intervention(AUTO_DEBIAS_START,
                                        "debias block started", idx, iso)
            elif name == "debias_end":
                self._task.end_debias_block()
                self._emit_intervention(AUTO_DEBIAS_END,
                                        "debias block ended", idx, iso)
            elif name == "alt_start":
                self._task.force_alternation_block()
                self._emit_intervention(AUTO_ALT_START,
                                        "de-alternation block started", idx, iso)
            else:
                self._task.end_alternation_block()
                self._emit_intervention(AUTO_ALT_END,
                                        "de-alternation block ended", idx, iso)
            self._publish_state(armed=snap.gate_open)
            return
        if name == "probe_end":
            # Operator aborts a running unrewarded probe block (probe_blocks.py).
            # There is no manual start (the trigger is automatic - docs/decisions/
            # 0134); publish so the control bar/readout drop the PROBE tag promptly.
            self._task.end_probe_block()
            self._emit_intervention(AUTO_PROBE_END, "probe block aborted", idx, iso)
            self._publish_state(armed=snap.gate_open)
            return
        if name == "probe_toggle":
            # Operator flips probes on<->off mid-session (docs/decisions/0137):
            # DISABLE stops any further correct-choice window from firing AND aborts a
            # running block; ENABLE re-arms the remaining windows. Resolve the flip
            # from the CURRENT armed state (not the possibly-stale snapshot), record
            # it on the timeline (so it is recoverable from the saved notes/summary -
            # the archived config can't show a mid-session disable), then publish so
            # the toggle label / [PROBE OFF] tag update promptly.
            was_armed = (bool(getattr(self._seq, "probe_armed", False))
                         if self._seq is not None else False)
            self._task.set_probe_armed(not was_armed)
            if was_armed:
                self._emit_intervention(
                    AUTO_PROBE_DISABLED,
                    "probe blocks disabled (no window will fire)", idx, iso)
            else:
                self._emit_intervention(
                    AUTO_PROBE_ENABLED, "probe blocks re-enabled", idx, iso)
            self._publish_state(armed=snap.gate_open)
            return
        if name == "skip":
            self._log_call(lambda: self._log.trial_abandoned(idx, iso))
            self._task.abandon_current()
            self._emit_intervention(AUTO_SKIP, "trial skipped (abandoned)",
                                    idx, iso)
        elif name == "repeat":
            self._supersede_trial(idx, "repeat", AUTO_REPEAT,
                                  "trial repeated", iso)
            self._task.repeat_current()
        elif name == "back":
            new_idx = self._task.step_back()
            self._supersede_trial(new_idx, "back", AUTO_BACK,
                                  "stepped back a trial", iso)
        else:
            return
        self._silence_and_rearm()
        self._write_log()
        self._publish_state(armed=snap.gate_open)

    def _emit_intervention(self, tag: str, text: str, trial_index: int,
                           iso: str, *, extra: Optional[dict] = None) -> None:
        """Hand one operator-intervention event to the attached sink (the Session
        controller's note-log drain; docs/decisions/0111). Runs on the actuation
        thread, so it only builds the event + calls the enqueue-only sink; a
        missing sink (manual arm / standalone) or a raising sink is swallowed so a
        note never disturbs the task. ``extra`` merges in event-specific fields the
        sink may act on beyond the note (e.g. firmware_reset's ``last_fw_ms`` that
        the Session controller records in the manifest; docs/decisions/0184)."""
        cb = self._on_intervention
        if cb is None:
            return
        event = {
            "tag": tag,
            "text": text,
            "iso": iso,
            "mono": time.monotonic(),
            "trial_index": trial_index,
        }
        if extra:
            event.update(extra)
        try:
            cb(event)
        except Exception:
            pass

    def _note_send_failed(self, kind: str, trial_index: int, iso: str) -> None:
        """Record that a ``kind`` ("CHOICE"/"RETURN") cue command did not reach the
        wire (docs/decisions/0173): bump the run counter for the status line and
        emit an ``auto:send_failed`` timeline note, so a dropped cue is visible and
        distinguishable from the animal simply not being cued by position."""
        self._send_fails += 1
        runtime_errors.report("phase3_cue_send",
                              f"{kind} cue not sent (trial {trial_index + 1})")
        self._emit_intervention(
            AUTO_SEND_FAILED,
            f"{kind} cue send failed (not on the wire) - no cue this trip",
            trial_index, iso)

    def _cue_off(self, trial_index: Optional[int] = None,
                 iso: Optional[str] = None, *, log_stop: bool = False) -> bool:
        """Send ``CUE_OFF`` and return whether it reached the wire.

        On success the cue is cleared and, with ``log_stop``, its stop stamp is
        logged at ``iso``. On failure the tone may still be sounding, so
        ``_active_cue`` stays flagged and ``_cue_off_pending`` makes every frame
        resend it before any new cue (``_retry_cue_off``); the stop stamp is
        then logged when the retry succeeds. One ``auto:send_failed`` note per
        failure episode (docs/decisions/0238). With no cue flagged the command is
        a belt-and-braces silence and a failure needs no retry. ``trial_index`` /
        ``iso`` default to the current trial and now."""
        if trial_index is None:
            trial_index = self._task.index if self._task is not None else 0
        # Stop can have silenced the tone before the worker released its log.
        # Consume that success once, without re-sending or moving its stamp.
        # For an unrecorded run also silence after the worker finishes.
        # A standalone sender may already have accepted the cue.
        sent_at = self._stop_silenced_iso if self._withdrawn and self._session_id else None
        if sent_at is not None or self._send_cmd("CUE_OFF"):
            iso = sent_at or iso or _now_iso()
            if log_stop:
                if self._active_cue == CHOICE:
                    self._log_call(lambda: self._log.choice_cue_stopped(
                        trial_index, iso))
                elif self._active_cue == RETURN:
                    self._log_call(lambda: self._log.return_cue_stopped(
                        trial_index, iso))
            self._active_cue = None
            self._cue_off_pending = None
            return True
        if self._active_cue is None:
            return False
        iso = iso or _now_iso()
        if self._cue_off_pending is None:
            self._send_fails += 1
            runtime_errors.report(
                "phase3_cue_send",
                f"CUE_OFF not sent ({self._active_cue} cue may still be sounding)")
            self._emit_intervention(
                AUTO_SEND_FAILED,
                f"CUE_OFF send failed (not on the wire) - {self._active_cue} "
                "cue may still be sounding; retrying",
                trial_index, iso)
            self._cue_off_pending = (trial_index, log_stop)
        elif log_stop:
            self._cue_off_pending = (self._cue_off_pending[0], True)
        return False

    def _retry_cue_off(self) -> bool:
        """Resend a CUE_OFF that failed earlier (docs/decisions/0238); True when
        this retry got through and logged an owed stop stamp (so the caller
        persists the table). A no-op returning False when nothing is owed."""
        if self._cue_off_pending is None:
            return False
        idx, log_stop = self._cue_off_pending
        return self._cue_off(idx, log_stop=log_stop) and log_stop

    def _supersede_trial(self, index: int, edit: str, tag: str, text: str,
                         iso: str) -> None:
        """Archive-not-erase a trial edit (Repeat / Back): preserve the animal's
        real attempt (docs/decisions/0119) and reconcile the live tallies.

        The pure log keeps the real attempt as a superseded row and opens a fresh
        one; here we un-count only the ACCURACY tallies for a preserved scored
        attempt (correct/incorrect + probe), never the reward count/volume - the
        prime + top-ups were physically dispensed and the rat drank them, so they
        stay in the session's water total. In a closed-loop run the scheduler has
        already consumed the outcome and has no single-step undo (FW-0044), so we
        flag on the operator note that re-running a scored trial may perturb the
        auto-schedule."""
        result = self._log.supersede_trial(index, edit) if self._log else None
        if result is not None:
            if result.outcome == CORRECT:
                self._correct = max(0, self._correct - 1)
            elif result.outcome == INCORRECT:
                self._incorrect = max(0, self._incorrect - 1)
            if not result.probe_block and result.outcome in (CORRECT, INCORRECT):
                self._cap_scored = max(0, self._cap_scored - 1)
            if result.probe and result.outcome in (CORRECT, INCORRECT):
                self._probe_done = max(0, self._probe_done - 1)
                if result.outcome == CORRECT:
                    self._probe_correct = max(0, self._probe_correct - 1)
            if (self._seq is not None and getattr(self._seq, "is_debias", False)
                    and result.outcome in (CORRECT, INCORRECT)):
                text += " - auto-schedule may be affected (scored trial re-run)"
        self._emit_intervention(tag, text, index, iso)

    def _silence_and_rearm(self) -> None:
        """Cut any sounding tone and reset the per-trip cue/gate state, so the next
        trial's cue waits for a fresh up-the-stem excursion from the hub."""
        self._cue_off()
        if self._cue_off_pending is not None:
            # Keep retrying the silence, but the owed stop stamp belonged to the
            # interrupted attempt; it must not land on the re-run row.
            self._cue_off_pending = (self._cue_off_pending[0], False)
        self._choice_cue_on_iso = None
        self._pending_cue_ack_index = None
        self._pending_return_cue_ack_index = None
        self._gate.reset()
        # Drop any pending credential prime + open well visit, so an interrupted
        # trial can't carry a stale top-up window into the next one (ADR-0069).
        if self._well is not None:
            self._well.reset()
        self._reward_trial_index = None
        self._pending_reward_ack_index = None

    def _extend_trials(self, snap: _Phase3Snapshot) -> None:
        """Append one balanced block of trials to the live plan (docs/decisions/
        0059), for when the rat runs past the planned count. Append-only: the
        already-run trials are untouched, and a task that had completed resumes."""
        if self._seq is None or self._log is None:
            return
        self._seq.extend()                   # one block_size block
        self._log.extend_to(self._seq)
        self._write_log()
        self._publish_state(armed=snap.gate_open)

    def _rebind_session_output(self, snap: _Phase3Snapshot) -> None:
        """Re-point an already-open data file at the session that now owns it.

        ADR-0060 has the operator arm Phase 3 *before* Start Session, so the gate is
        already open when the session mints its folder and no rising edge fires to
        re-run ``_arm_session``. Without this, ``_log_path`` keeps whatever the last
        arm chose - the ``host/data/`` fallback on the first arm, or a previous
        (already stopped) session's ``task/`` folder - so the session's own ``task/``
        stayed empty and its manifest recorded another session's file. Start now
        re-points the path and the header's session id; since ``_write_log`` renders
        the WHOLE table, the session's file is complete from its first write,
        including any trials run between arming and Start. See docs/decisions/0066.

        No-op before the first arm (the gate then binds the right folder itself) and
        on the Stop release, which clears the context rather than moving the file.
        """
        if self._log is None or not snap.session_id or not snap.session_out_dir:
            return
        # The position switch locks once recording starts at Start, so take its
        # value now in case it changed after arming (docs/decisions/0230).
        source_changed = self._log.position_source != snap.position_source
        self._log.position_source = snap.position_source
        # The session's task/ folder starts empty, so this run takes the plain name
        # and the restart counter restarts with it: a later Restart appends _r1
        # without clobbering this file, exactly as ADR-0058 intends.
        new_path = os.path.join(
            snap.session_out_dir,
            _trial_basename(snap.session_id) + ".csv")
        if new_path == self._log_path:
            # Path already correct (unusual in the ADR-0060 flow). Still stamp the
            # canonical anchor if it only just arrived, then re-render (ADR-0124).
            if snap.session_t0 and self._log.session_t0 != snap.session_t0:
                self._log.session_t0 = snap.session_t0
                self._write_log()
            elif source_changed:
                self._write_log()
            self._stamp_excursion_t0(snap.session_t0)
            return
        self._restart_count = 0
        self._log.session_id = snap.session_id   # the header's correlation id
        # Stamp the canonical session anchor now that Start Session has captured it,
        # so the header self-anchors to the one shared instant (docs/decisions/0124).
        if snap.session_t0:
            self._log.session_t0 = snap.session_t0
        self._log_path = new_path
        self._write_log()
        # Re-point the excursion log at the session that now owns it too, keeping
        # any rows appended between arm and Start (ADR-0109; mirrors _log rebind).
        if self._excursion_log is not None:
            self._excursion_log.session_id = snap.session_id
            if snap.session_t0:
                self._excursion_log.session_t0 = snap.session_t0
            self._excursion_path = self._excursion_path_for(new_path)
            self._write_excursion_log()
        self._publish_state(armed=snap.gate_open)

    def _stamp_excursion_t0(self, session_t0: Optional[dict]) -> None:
        """Give the excursion file the same canonical anchor as the trial CSV
        once Start has captured it (docs/decisions/0124, 0239)."""
        log = self._excursion_log
        if log is None or not session_t0 or log.session_t0 == session_t0:
            return
        log.session_t0 = session_t0
        self._write_excursion_log()

    def _restart_session(self, snap: _Phase3Snapshot, *,
                         keep_cap: bool = False) -> None:
        """Regenerate the session from the seed at trial 1 into a FRESH data file
        (the aborted run's file is preserved via the ``_r<n>`` tag; docs/decisions/
        0058). No-op unless a session has been armed at least once. ``keep_cap``:
        the operator chose to keep counting the session limit (ADR-0262)."""
        if self._log is None:
            return
        self._restart_count += 1
        self._silence_and_rearm()
        self._arm_session(snap, restart_index=self._restart_count,
                          keep_cap=keep_cap)

    def _is_session_reopen(self, snap) -> bool:
        """Whether a gate RISING edge is a mid-session reopen (tracking toggled or
        a brief firmware mode change) rather than the first arm of a run.

        True when a session is already armed AND the snapshot's session context
        matches the one the live log was armed with, so the SAME session is still
        active (docs/decisions/0120). A different (or absent) ``session_id`` -
        e.g. a new coordinated session, or a re-arm after Stop cleared the context
        - is a genuinely new run and re-arms.

        An operator untick/retick of the Arm checkbox (``disarm_count`` moved since
        the run was armed/resumed) re-arms fresh when NOT recording, so a new seed
        or changed settings take effect; during a recording it still resumes, to
        protect the session's data file (docs/decisions/0210)."""
        if self._log is None or snap.session_id != self._log.session_id:
            return False
        operator_rearm = snap.disarm_count != self._armed_disarm_count
        return not (operator_rearm and not snap.session_id)

    @staticmethod
    def _plan_settings(snap: _Phase3Snapshot) -> tuple:
        """The settings a run applies only at arm (sequence + reward), compared on a
        resume to tell the operator when an edit was not applied (ADR-0210)."""
        return (snap.seed, snap.trial_config, snap.reward_incorrect,
                snap.reward_pulse_ms, snap.max_topups, snap.stimulus)

    def _resume_after_reopen(self, snap) -> None:
        """Resume the SAME session after a gate reopen instead of re-arming it
        (FW-0026, docs/decisions/0120): keep the task, sequence, trial index, and
        data file exactly as they were - only reclaim DAC authority and clear stale
        per-trip cue/gate/well state so no leftover tone sounds and the next trial
        waits for a fresh hub->stem run. Surfaced (status line + an ``auto:resume``
        note) so the operator knows the flicker was not treated as a new run."""
        if self._task_events is not None:
            self._task_events.reset()
        self._silence_and_rearm()            # CUE_OFF + per-trip cue/gate/well reset
        self._send_cmd("CUE,VISION")         # host re-owns the DAC (suppress auto-tone)
        self._reopen_resumes += 1
        self._armed_disarm_count = snap.disarm_count
        idx = self._task.index if self._task is not None else 0
        text = "tracking reopened mid-session - resumed (data preserved)"
        if self._plan_settings(snap) != self._armed_settings:
            # Seed / sequence / reward / cue-type edits only apply at arm (ADR-0210).
            self._unapplied_settings = True
            text += ("; seed/sequence/reward/cue-type settings changed while "
                     "disarmed were NOT applied - use Restart to apply them")
        self._emit_intervention(AUTO_RESUME, text, idx, _now_iso())
        self._publish_state(armed=True)

    def _process_firmware_reset(self, last_fw_ms, iso: str) -> None:
        """Survive a mid-session Due reboot (S8, docs/decisions/0184).

        The serial reader saw a fresh ``PROTO`` handshake after the firmware clock
        was already running, so the board rebooted (power glitch / watchdog / stray
        reset) and lost its state - including ``cueSourceVision``, which a reboot
        clears back to firmware-driven beam tones. If we were driving Phase 3 cues
        (gate open), re-take the DAC (``CUE,VISION``) and clear stale per-trip
        cue/gate/well state so no leftover tone sounds and the next trial waits for a
        fresh hub->stem run - the same reclaim the reopen path does, minus the
        sequence rebuild (the task, trial index, and data file are untouched, so the
        run continues). Always logged: a note on the timeline AND a manifest
        ``firmware_resets`` entry (carrying ``last_fw_ms`` so an offline reader can
        split the firmware ms timeline at the reboot, since its clock restarts at 0).
        """
        self._fw_resets += 1
        if self._gate_was_open and not self._withdrawn:
            self._silence_and_rearm()        # CUE_OFF + per-trip cue/gate/well reset
            self._send_cmd("CUE,VISION")     # host re-owns the DAC (a reboot cleared it)
            note = ("firmware reset detected mid-session - re-asserted CUE,VISION "
                    "(run preserved)")
        else:
            note = ("firmware reset detected mid-session - no active cue drive "
                    "(firmware autonomy already in effect)")
        idx = self._task.index if self._task is not None else 0
        self._emit_intervention(AUTO_FIRMWARE_RESET, note, idx, iso,
                                extra={"last_fw_ms": last_fw_ms})
        self._publish_state(armed=self._gate_was_open)

    def _process_frame(self, bundle, snap) -> None:
        # Gate edges own the DAC-authority handshake + a clean session (re)start.
        if snap.gate_open and not self._gate_was_open:
            # A mid-session reopen resumes (no data loss); a first/new arm re-arms.
            if self._is_session_reopen(snap):
                self._resume_after_reopen(snap)
            else:
                self._arm_session(snap)
        elif not snap.gate_open and self._gate_was_open:
            closed = getattr(bundle, "mono_ts", None)
            if closed is None:
                closed = time.monotonic()
            self._cue_off()
            self._send_cmd("CUE,BEAM")       # restore firmware autonomy
            self._gate.reset()
            self._publish_state(armed=False, closed=closed)
        elif snap.gate_open and self._log is not None \
                and snap.disarm_count != self._armed_disarm_count:
            # Untick + re-tick inside one Tk poll: the gate never looked closed,
            # so there was no rising edge. Not recording, it is the operator's
            # re-arm, applied now; recording, it resumes like any mid-recording
            # re-arm (ADR-0210). See docs/decisions/0262.
            if snap.session_id:
                self._armed_disarm_count = snap.disarm_count
            else:
                self._silence_and_rearm()
                self._arm_session(snap)
        self._gate_was_open = snap.gate_open

        # A CUE_OFF that failed on an earlier frame is resent FIRST, whatever the
        # arm/pause state, so a stuck tone is silenced before any new cue (the
        # firmware ignores CUE_ON while a tone plays; docs/decisions/0238).
        if self._retry_cue_off():
            self._write_log()
            self._publish_state(armed=snap.gate_open)

        if self._withdrawn:
            return
        if not snap.gate_open or self._task is None or self._seq is None:
            self._publish_status(snap)
            return

        # The cue gate reads the Return-cue checkbox live every frame, so the
        # ribbon / planned-trials flag (display only) must follow it too, or a
        # mid-run toggle shows return cues that never play (docs/decisions/0210).
        if self._log is not None \
                and self._log.return_enabled != snap.params.return_enabled:
            self._log.return_enabled = snap.params.return_enabled
            self._publish_state(armed=True)

        # Operator "pause cues" (docs/decisions/0058): silence any tone and freeze
        # trial progress without disarming. The early return skips folding frames
        # into task_events, so the next trial-start edge (departed_hub_via_stem)
        # and cue only fire from a fresh hub->stem run after resume; resetting the
        # gate keeps the cue re-arm consistent with that.
        # The session cap has fired (docs/decisions/0190): a SOFT stop - same
        # silence/freeze as pause, but not operator-clearable; it lifts only on a
        # fresh arm / Restart / the next Session Start. The operator removes the rat
        # and clicks Stop as usual (the recording is not auto-closed, ADR-0060).
        if snap.paused or self._cap_reached is not None:
            if self._active_cue is not None:
                self._cue_off()
            self._gate.reset()
            self._publish_status(snap)
            return

        st = bundle.state
        # Fold task-semantic context first (so a choice/return this tick is seen).
        task_frame = self._task_events.update(st) if self._task_events else None

        # The trial in progress this tick (captured BEFORE task.update may advance
        # it), and one wall-clock stamp shared by every event logged this tick.
        idx = self._task.index
        iso = _now_iso()
        changed = False

        # Trial start = the rat's first hub->stem departure of a trial, taken from
        # the shared task-event edge (task_events.departed_hub_via_stem) so the
        # HUB->CENTRAL_STEM departure is computed once, in the pure core (FW-0027).
        # The edge is true only on a valid tick, and the log keeps only the first
        # stamp per trial, so a poke-and-retreat re-entry is ignored. ADR-0047.
        if task_frame is not None and task_frame.departed_hub_via_stem:
            # The trial's side is committed by now (every frame's task.update commits
            # the current trial), so record its realized correct side + debias
            # context alongside the start stamp (no-op for the balanced generator).
            self._log_call(lambda: self._log.trial_started(idx, iso))
            self._log_call(lambda: self._log.set_decision(idx))
            # Scope the choice-cue-on stamp to THIS trip: clear it at the trial-start
            # edge (runs just before the cue block below, which re-sets it if the
            # cue fires this trip), so a commit with no cue this lap reads as UNCUED
            # (docs/decisions/0171) instead of inheriting an earlier trip's onset -
            # and the cue-zone dwell (ADR-0108) stays scoped to the current trip.
            self._choice_cue_on_iso = None
            changed = True

        # WHEN: the positional cue gate. Host supplies identity via ,<hz> (v6).
        # Each cue carries a shared task-event credential describing where in the
        # lap the animal is: RETURN needs a stem-out excursion so it marks only a
        # genuine inbound leg (docs/decisions/0061), and CHOICE needs this trip to
        # have DEPARTED the hub up the stem, so a lap run backwards is silent
        # crossing the stem on its way home (docs/decisions/0067).
        self._gate.set_params(snap.params)
        outbound = task_frame.outbound_used_stem if task_frame is not None else False
        # Feed the cue gate the SHARED trial credential (task_events.trial_trip;
        # docs/decisions/0168), the same one the scorer + reward read, so all three
        # agree on what a trial is. It equals left_hub_via_stem today.
        on_leg = task_frame.trial_trip if task_frame is not None else False
        # off_track (docs/decisions/0170) releases a tone the rat would otherwise
        # hold by perching in a polygon gap (the estimator keeps the last zone).
        d = self._gate.step(st.zone, st.direction, st.confidence, st.valid,
                            outbound, on_leg, st.off_track)
        if d.started == CHOICE:
            freq = self._task.current_choice_freq()
            # No valid trial identity (plan exhausted / index out of range) => start
            # NO cue. Auto-extend normally keeps identity valid, but this is the
            # belt-and-suspenders guard: a bare "CUE_ON,CHOICE" makes the firmware
            # play its full-volume LOW-tone fallback (cueFor(-1)) with no calibrated
            # gain, so a completed session would blast a wrong cue on every
            # excursion (docs/decisions/0150).
            cmd = self._cue_cmd("CHOICE", self._seq.choice_cue(idx), freq)
            if cmd is not None:
                # Never start a cue while a CUE_OFF is still owed: the old tone
                # may be sounding and the firmware would ignore this CUE_ON
                # (docs/decisions/0238).
                sent = self._cue_off_pending is None and self._send_cmd(cmd)
                # Record the cue as sounding ONLY when the command reached the wire
                # (docs/decisions/0173). A dropped send stamps nothing: no onset row,
                # no firmware-ack wait, and _choice_cue_on_iso stays None so the trip
                # scores UNCUED (docs/decisions/0171) - honest end to end. The gate
                # has latched "in cue", so it will not re-fire this trip; the tone
                # simply does not play.
                if sent:
                    self._active_cue = CHOICE
                    # Await the firmware CUE,ON echo to stamp this trial's cue onset
                    # on the firmware clock (docs/decisions/0165).
                    self._pending_cue_ack_index = idx
                    # Remember this trip's cue-on stamp so a scored excursion can
                    # carry the relative cue-zone dwell (ADR-0108/0109).
                    self._choice_cue_on_iso = iso
                    self._log_call(lambda: self._log.choice_cue_started(idx, iso))
                elif not self._withdrawn:
                    self._note_send_failed("CHOICE", idx, iso)
                changed = True
        elif d.started == RETURN:
            # Identity now comes from this arm's planned return schedule, looked up
            # by the PHYSICAL return arm the rat entered (ADR-0047).
            side = _SIDE_OF_ARM.get(d.return_arm)
            freq = self._seq.return_freq(side, idx) if side is not None else None
            cue = self._seq.return_cue(side, idx) if side is not None else None
            # Same guard as CHOICE: no valid return identity => start no cue rather
            # than a full-volume bare "CUE_ON,RETURN" (docs/decisions/0150).
            cmd = self._cue_cmd("RETURN", cue, freq)
            if cmd is not None:
                sent = self._cue_off_pending is None and self._send_cmd(cmd)
                # Same rule as CHOICE (docs/decisions/0173): log the return cue only
                # when it reached the wire; a dropped send records nothing and just
                # notes the failure.
                if sent:
                    self._active_cue = RETURN
                    # Await the firmware CUE,ON return echo to stamp this trial's
                    # return-cue onset on the firmware clock (docs/decisions/0166).
                    self._pending_return_cue_ack_index = idx
                    self._log_call(lambda: self._log.return_cue_started(
                        idx, d.return_arm or "", cue, iso))
                elif not self._withdrawn:
                    self._note_send_failed("RETURN", idx, iso)
                changed = True
        elif d.stopped:
            # The stop stamp is logged only once CUE_OFF reaches the wire; a
            # failed send keeps the cue flagged and retries (docs/decisions/0238).
            had_cue = self._active_cue in (CHOICE, RETURN)
            if self._cue_off(idx, iso, log_stop=True) and had_cue:
                changed = True

        # WHAT/score: fold the task frame -> reward + advancement.
        if task_frame is not None:
            # Whether the CHOICE cue actually SOUNDED this trip (the per-trip onset
            # stamp, cleared at the hub). A commit with no cue is scored UNCUED and
            # the planned trial re-runs, not consumed (docs/decisions/0171).
            dec = self._task.update(task_frame,
                                    self._choice_cue_on_iso is not None)
            if dec.choice_side is not None and dec.outcome is not None:
                self._log_call(lambda: self._log.choice_scored(
                    dec.trial_index, dec.choice_side, dec.outcome, iso))
                # Refresh the realized side + debias context for the scored trial
                # (its bias/state were fixed when it was committed; no-op balanced).
                self._log_call(lambda: self._log.set_decision(dec.trial_index))
                changed = True
            if dec.reward:
                # Prime the correct-choice pulse at the well via the shared
                # dispenser (fires here, out at the choice, as before; ADR-0068/
                # 0069). Only count + log when it actually fired: the shared
                # backstop may drop one too soon after the last (ADR-0054).
                fired = self._well.prime_at_credential(task_frame.now) \
                    if self._well is not None else None
                if fired is not None and self._dispatch_fire(fired):
                    self._reward_count += 1
                    self._reward_trial_index = dec.trial_index
                    # Await the firmware SOL/REWARD echo to stamp this trial's
                    # reward on the firmware clock (docs/decisions/0165).
                    self._pending_reward_ack_index = dec.trial_index
                    # Record the RAW prime width for the per-trial reward magnitude
                    # (ADR-0110); bind locals so the deferred call captures values.
                    ti, prime_ms = dec.trial_index, fired.ms
                    self._log_call(
                        lambda: self._log.reward_fired(ti, iso, prime_ms))
                    changed = True
            # Advance the well-visit lifecycle every tick so licks can top up on
            # arrival (credential mode fires nothing here; ADR-0068).
            if self._well is not None:
                self._well.visit_tick(task_frame, credit_pending=False)
            if dec.advanced:
                self._log_call(lambda: self._log.trial_ended(dec.trial_index, iso))
                changed = True
            if dec.uncued_cleared:
                # The uncued trip is spent but the trial did NOT advance: archive
                # the uncued attempt (preserved in the CSV via the ADR-0119 path)
                # and clear the live row so the SAME planned trial re-runs
                # (docs/decisions/0171); mark it on the timeline.
                self._log_call(lambda: self._log.supersede_trial(
                    dec.trial_index, "uncued"))
                self._emit_intervention(
                    AUTO_UNCUED, "uncued trip (no cue this trip) - trial re-run",
                    dec.trial_index, iso)
                changed = True
            if dec.outcome == CORRECT:
                self._correct += 1
            elif dec.outcome == INCORRECT:
                self._incorrect += 1
            elif dec.outcome == UNCUED:
                self._uncued += 1
            # The session cap counts NORMAL scored trials only; ``dec.probe`` is set
            # for the whole unrewarded probe block, trigger included (ADR-0205).
            if dec.outcome in (CORRECT, INCORRECT) and not dec.probe:
                self._cap_scored += 1
            # A correct-choice PROBE just fired on THIS trial (docs/decisions/0134):
            # note where it landed in the session log (the trigger is automatic, so
            # this is the only START marker). Gate on the SCORING edge
            # (``dec.outcome`` set) like the probe tally below: ``probe_trigger`` is a
            # LEVEL read from the trial's meta (it stays set for the trigger trial
            # until the return lap advances the index), so an ungated emit would post
            # an identical note on every tick between the choice and the rat's return.
            if dec.probe_trigger and dec.outcome in (CORRECT, INCORRECT):
                self._emit_intervention(AUTO_PROBE_START,
                                        "probe block triggered (correct choice)",
                                        idx, iso)
            # Tally scored PROBE trials separately for the status readout (they are
            # still counted in _correct/_incorrect above - the session accuracy is
            # over all scored trials; the probe segment is an extra breakdown). The
            # always-correct trigger trial is EXCLUDED so it can't inflate the latent
            # probe accuracy (docs/decisions/0134).
            if dec.probe and not dec.probe_trigger \
                    and dec.outcome in (CORRECT, INCORRECT):
                self._probe_done += 1
                if dec.outcome == CORRECT:
                    self._probe_correct += 1
            # One excursion-log row per outbound trip (stem + non-stem), on the
            # once-per-excursion choice_committed edge (ADR-0109). Done after the
            # score fold so the row carries this tick's decision (ADR-0239) and a
            # scored trip's choice_time is available for the cue-zone dwell.
            self._append_excursion(task_frame, dec.outcome, idx, iso)

        # Session cap (docs/decisions/0190): evaluated only at a TRIAL BOUNDARY -
        # no cue sounding, no scored choice awaiting its return lap, and the rat
        # not out on a genuine trial trip - so a trial in flight when the clock
        # runs out always finishes (the rat heard the cue; withholding its reward
        # would be an unearned punishment). The trial limit is naturally met on the
        # advance that completes the Nth trial. Only counts once a session has been
        # started (needs the cap anchor); a manual/unrecorded arm is uncapped.
        # The anchor
        # is the run's own, not the snapshot's copy, which on the frame of a
        # re-arm still holds the previous rat's Start (docs/decisions/0262).
        # The actuation queue drops items when full, so a recording whose
        # rebind was lost takes its Start anchor here instead.
        if snap.session_id and not self._cap_anchored:
            self._take_cap_anchor(snap)
        if self._cap_reached is None and snap.session_cap.enabled \
                and self._cap_t0 and task_frame is not None \
                and self._active_cue is None \
                and not self._task.awaiting_return \
                and not task_frame.trial_trip:
            completed = self._cap_scored - self._cap_base_done
            elapsed_s = self._session_elapsed_s(snap)
            status = session_cap.evaluate(completed, elapsed_s, snap.session_cap)
            if status.reached:
                self._on_cap_reached(status, completed, elapsed_s, idx, iso, snap)
                changed = True

        # Auto-extend the plan one balanced block AHEAD so a rat that outpaces the
        # planned trial count keeps running with correct cue identity / calibrated
        # volume / scoring / reward, instead of hitting a degenerate "complete"
        # state (the plan runs out; docs/decisions/0150, extends 0059). One extend
        # per boundary: appending a block grows len(seq) by block_size, so this is
        # immediately false again and won't re-fire until the animal advances a
        # whole block later. Keeping the plan exactly one step ahead also caps the
        # trailing empty planned rows in the CSV at block_size - 1 (same footprint
        # as today's fixed plan).
        # Skipped once the cap has fired: no further trial will be cued.
        if self._seq is not None and self._cap_reached is None \
                and self._task.index >= len(self._seq) - 1:
            self._extend_trials(snap)

        if changed:
            # Finalize the CURRENT trial's decision before we align + publish the
            # display. On the frame a trial advances, task.update() commits the OLD
            # index and only then increments, so the new current trial is not yet
            # committed - refresh_provisional would then render it from its
            # pre-commit provisional reading (blank sched_state = looks NORMAL, and
            # the next cell walks the spine instead of the forced side), so the
            # ribbon showed the current intervention trial as NORMAL. This is the
            # same commit _ensure_committed would make one frame later, with no new
            # animal evidence in between (docs/decisions/0152; ADR-0096). Idempotent
            # and a no-op for the balanced generator.
            if self._seq is not None:
                self._seq.commit(self._task.index)
            # Re-align the display cues of the current + upcoming (not-yet-run)
            # trials to the sequence's current knowledge, so a corrective block that
            # shifts the counterbalanced spine doesn't leave the ribbon showing stale
            # cues for later trials (docs/decisions/0096). No-op for balanced.
            self._log_call(lambda: self._log.refresh_provisional(self._task.index))
            self._write_log()
            self._publish_state(armed=True)
        self._publish_status(snap)

    def _carry_restart_water(self, snap: _Phase3Snapshot, *, restart: bool) -> None:
        """At the arm of a new run: a Restart during a recording adds the ended
        run's water to the recording's earlier runs; any other arm forgets them
        (docs/decisions/0262)."""
        if not (restart and snap.session_id and self._log is not None):
            self._earlier_runs = ("", 0, 0.0, 0)
            return
        sid, runs, ul, pulses = self._earlier_runs
        if sid != snap.session_id:
            runs, ul, pulses = 0, 0.0, 0
        self._earlier_runs = (snap.session_id, runs + 1, ul + self._reward_ul,
                              pulses + self._reward_pulses)

    def _earlier_runs_for(self, session_id: str) -> Optional[dict]:
        """The earlier runs' water if they belong to ``session_id``, else None."""
        sid, runs, ul, pulses = self._earlier_runs
        if not session_id or sid != session_id or not runs:
            return None
        return {"runs": runs, "ul": round(ul, 1), "pulses": pulses}

    def _recording_water_ul(self, session_id: str) -> float:
        """Task water of the whole recording: this run plus the runs a Restart
        ended in it (docs/decisions/0262)."""
        earlier = self._earlier_runs_for(session_id)
        return self._reward_ul + (earlier["ul"] if earlier else 0.0)

    def restart_water(self) -> Optional[dict]:
        """``{runs, ul, pulses}`` of the runs a Restart ended during the current
        recording, or None; the Session controller adds it to the summary at
        Stop (docs/decisions/0262)."""
        return self._earlier_runs_for(self._session_id)

    def _clear_cap_anchor(self) -> None:
        """Forget the cap budget: no anchor, nothing counted, not reached."""
        self._cap_reached = None
        self._cap_scored = 0
        self._cap_base_done = 0
        self._cap_anchored = False
        self._cap_t0 = None

    def _take_cap_anchor(self, snap: _Phase3Snapshot) -> None:
        """Session Start (the rebind command): anchor the cap budget at this
        Start unless a frame already took it. Trials run between arm
        and Start don't count (the base is the scored count now).
        Actuation thread only (docs/decisions/0262)."""
        if not snap.session_id or self._cap_anchored:
            return
        self._cap_base_done = self._cap_scored
        self._cap_t0 = snap.session_t0
        self._cap_anchored = True
        self._cap_reached = None

    def _anchor_cap_for_new_run(self, snap: _Phase3Snapshot, *,
                                restart: bool, keep: bool = False) -> None:
        """A fresh run's cap budget (docs/decisions/0262).

        Not recording: no anchor yet; the next Session Start takes it. Recording
        and the run began after Start (tracking came on late): the clock runs
        from this recording's Start and trials count from this run's first.
        Recording and the operator pressed Restart, they choose in a pop-up
        (owner, 2026-12-09): ``keep`` carries the current budget on unchanged
        (same clock, trials so far still count, a limit already hit stays hit);
        otherwise a fresh budget, trials and minutes, from the Restart."""
        if restart and keep and snap.session_id and self._cap_anchored:
            return
        self._clear_cap_anchor()
        if not snap.session_id:
            return
        if restart:
            self._cap_t0 = {"mono": time.monotonic(), "iso": _now_iso()}
        else:
            self._cap_t0 = snap.session_t0
        self._cap_anchored = self._cap_t0 is not None

    def _session_elapsed_s(self, snap: _Phase3Snapshot) -> float:
        """Seconds since the cap anchor - the FIRST Start after an arm, or a
        Restart during a recording - from that anchor's monotonic clock
        (docs/decisions/0124/0198/0262); 0.0 with no anchor (unrecorded arm).
        Reads the run's own ``_cap_t0``, never a snapshot copy, which can still
        hold the previous run's start on the frame of a re-arm. ``snap`` is
        unused; kept so tests can substitute a clock."""
        t0 = self._cap_t0 or {}
        mono = t0.get("mono")
        if mono is None:
            return 0.0
        try:
            # A frame already in progress may reach its limit check while
            # Stop waits for it. Waiting time is not training (ADR-0287).
            now = time.monotonic()
            cutoff = self._stop_at
            if cutoff is not None:
                now = min(now, cutoff["mono"])
            return max(0.0, now - float(mono))
        except (TypeError, ValueError):
            return 0.0

    def _on_cap_reached(self, status, completed: int, elapsed_s: float,
                        trial_index: int, iso: str, snap: _Phase3Snapshot) -> None:
        """The session cap just fired (docs/decisions/0190): record it, silence
        the rig, and post the auto-note that tells the operator what the rat
        earned. From the next tick ``_process_frame`` takes the frozen branch."""
        cap = snap.session_cap
        self._cap_reached = {
            "reason": status.reason, "iso": iso, "trial_index": trial_index,
            "completed": int(completed), "elapsed_s": round(float(elapsed_s), 1),
            "max_trials": cap.max_trials, "max_minutes": cap.max_minutes,
        }
        if self._active_cue is not None:
            self._cue_off(trial_index, iso)
        self._gate.reset()
        limit = (f"{cap.max_trials} normal trials"
                 if status.reason == session_cap.REASON_TRIALS
                 else f"{session_cap.mmss(cap.max_minutes * 60.0)} min")
        earned_ul = self._recording_water_ul(snap.session_id)
        text = (f"session cap reached ({limit}): {completed} normal trials in "
                f"{session_cap.mmss(elapsed_s)} - earned "
                f"{format_volume(earned_ul)} - remove rat, Stop session")
        target = session_cap.water_target_summary(snap.daily_water_ml, earned_ul)
        if target:
            text += f" - {session_cap.format_water_target(target)}"
        self._emit_intervention(AUTO_CAP_REACHED, text, trial_index, iso,
                                extra={"cap": dict(self._cap_reached),
                                       "water_target": target})

    def _process_lick(self, iso: str, fw_ms, mono: float) -> None:
        """A center-well lick from the serial thread: record its time in the data
        log (ADR-0047) AND feed the shared dispenser so a lick while camping at
        the well tops up the reward, up to max_topups (ADR-0068/0069)."""
        changed = False
        if self._log is not None and self._log.lick(iso, fw_ms):
            changed = True
        if not self._withdrawn and self._well is not None and self._center_lick is not None:
            res = self._well.on_lick(self._center_lick, mono, credit_pending=False)
            for fire in res.actions:
                if self._dispatch_fire(fire):
                    self._reward_count += 1
                    if self._reward_trial_index is not None:
                        # Record the RAW top-up width too (ADR-0110); bind locals so
                        # the deferred call captures this pulse's values.
                        ti, topup_ms = self._reward_trial_index, fire.ms
                        self._log_call(
                            lambda: self._log.topup_fired(ti, topup_ms))
                    changed = True
        if changed:
            self._write_log()
            self._publish_state(armed=self._gate_was_open)

    def _process_cue_ack(self, fw_ms, seed=None) -> None:
        """Bind a firmware CHOICE cue-on echo's ms (and AM noise seed) to the
        pending trial's choice_cue_on_fw_ms (docs/decisions/0165, 0222). First echo
        wins (the pending index is cleared once bound); an echo with no pending cue
        is ignored."""
        idx = self._pending_cue_ack_index
        if idx is None:
            return
        self._pending_cue_ack_index = None
        if self._log is not None:
            self._log.cue_acked(idx, fw_ms, seed)
            self._write_log()

    def _process_return_cue_ack(self, fw_ms, seed=None) -> None:
        """Bind a firmware RETURN cue-on echo's ms to the pending trial's
        return_cue_on_fw_ms (docs/decisions/0166). First echo wins; an echo with no
        pending return cue is ignored (e.g. the return cue is disabled)."""
        idx = self._pending_return_cue_ack_index
        if idx is None:
            return
        self._pending_return_cue_ack_index = None
        if self._log is not None:
            self._log.return_cue_acked(idx, fw_ms, seed)
            self._write_log()

    def _process_reward_ack(self, fw_ms) -> None:
        """Bind the first firmware SOL/REWARD echo after a prime to the pending
        trial's reward_cmd_fw_ms (docs/decisions/0165). First echo wins, so a
        later lick top-up echo does not overwrite the prime's firmware time; an
        echo with no pending prime is ignored."""
        idx = self._pending_reward_ack_index
        if idx is None:
            return
        self._pending_reward_ack_index = None
        if self._log is not None:
            self._log.reward_acked(idx, fw_ms)
            self._write_log()

    def _log_call(self, fn) -> None:
        """Run a log mutation only if a session log exists (defensive; the log is
        created on arm and the frame path already checks the task exists)."""
        if self._log is not None:
            fn()

    def _publish_state(self, *, armed: bool, closed: Optional[float] = None) -> None:
        """Publish an immutable freeze of the table for cross-tab readers (P0,
        docs/decisions/0050). Called by the actuation thread whenever the table
        changes (and on arm/disarm), so readers on the Tk thread always see a
        consistent snapshot without touching the live rows."""
        log = self._log
        if log is None:
            self._state = None
            return
        idx = self._task.index if self._task is not None else 0
        # Pass the ADR-0190 cap record (a plain dict, copied) so the Rig-view
        # banner can alert off the published snapshot (docs/decisions/0190/0192).
        # The final readout keeps the table but not the "Stop" banner.
        cap = (dict(self._cap_reached)
               if (self._cap_reached and self._session_id) else None)
        ex = self._excursion_log.rows if self._excursion_log is not None else ()
        # Preserve the first closure instant across later log publications.
        if not armed and closed is None and self._state is not None:
            closed = self._state.gate_closed_mono
        self._state = log.snapshot(idx, armed=armed, cap_reached=cap,
                                   excursions=ex, arm_mono=self._armed_at,
                                   gate_closed_mono=closed)

    def _record_write_result(self, slot: str, path: Optional[str],
                             exc: Optional[OSError]) -> None:
        """Track a persist attempt for a data-file ``slot`` ("task" / "excursions";
        docs/decisions/0121). A failure records the file name so the status line
        can warn that data is NOT on disk; a success clears that slot so a
        transient hiccup that recovers stops warning. Per-slot so a persistently
        failing file isn't masked by the other file writing fine."""
        if exc is None:
            self._write_errors.pop(slot, None)
        else:
            name = os.path.basename(path) if path else slot
            self._write_errors[slot] = name
            # The red badge too, so the Session panel notes it as
            # auto:write_failed (docs/decisions/0269, 0255).
            runtime_errors.report(_WRITE_ERROR_SOURCE.get(slot, slot), exc,
                                  prefix=f"{name}: ",
                                  kind=runtime_errors.KIND_WRITE)


    def _write_log(self) -> None:
        """Atomically persist the whole table (temp file + os.replace), so a crash
        never leaves a half-written CSV. Cheap for a few hundred rows.

        The temp file is flushed AND fsync'd before the rename (docs/decisions/0174)
        so "crash-safe" means the bytes are on the physical disk, not merely
        un-torn in the OS cache. A write failure is NOT swallowed: it is recorded
        and surfaced in the status line (docs/decisions/0121), because a silently
        dropped write means the session's data is not on disk."""
        if self._log is None or self._log_path is None:
            return
        try:
            os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
            tmp = self._log_path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as fh:
                fh.write(self._log.render_csv())
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._log_path)
        except OSError as exc:
            self._record_write_result("task", self._log_path, exc)
        else:
            self._record_write_result("task", self._log_path, None)

    # ------------------------------------------------ excursion event log (A/0109)
    @staticmethod
    def _excursion_path_for(log_path: Optional[str]) -> Optional[str]:
        """The excursion-log path that pairs with a trial-CSV path: the same name
        with an ``_excursions`` suffix, so a restart's ``_r<n>`` tag carries over."""
        if not log_path:
            return None
        base = log_path[:-4] if log_path.endswith(".csv") else log_path
        return f"{base}_excursions.csv"

    def current_excursion_path(self) -> Optional[str]:
        """Path of the in-progress excursion-event file, or None until a session
        starts. Used by the Session controller's manifest (ADR-0109)."""
        return self._excursion_path

    def _append_excursion(self, task_frame, outcome: Optional[str], idx: int,
                          iso: str) -> None:
        """Append one outbound-excursion row on the choice_committed edge and
        persist the log (ADR-0109). ``outcome`` is this tick's
        ``Phase3Decision.outcome``; ``classify_excursion`` turns it and the
        route into ``type``/``outcome``/``linked_trial`` so the row agrees with
        the trial table (docs/decisions/0239). A scored trip also carries the
        relative cue-zone dwell (choice_time - cue_on; ADR-0108)."""
        if self._excursion_log is None or task_frame is None:
            return
        side = task_frame.choice_committed
        if side is None:                 # not a commit edge this tick
            return
        kind, result, linked = classify_excursion(
            bool(task_frame.outbound_used_stem), outcome, idx)
        cue_dwell = self._cue_dwell_for(iso) if result == OUTCOME_SCORED else None
        sched_state, bias = self._decision_context(idx)
        self._excursion_log.append(
            iso=iso, mono=getattr(task_frame, "now", None),
            type=kind, side=side, outcome=result,
            linked_trial=linked, sched_state=sched_state, bias=bias,
            cue_dwell_s=cue_dwell)
        self._write_excursion_log()
        # A non-stem trip leaves the trial table unchanged, so nothing else would
        # republish; the Metrics tab needs it to mark the trip (ADR-0236).
        self._publish_state(armed=True)

    def _cue_dwell_for(self, choice_iso: str) -> Optional[float]:
        """This trip's relative cue-zone dwell = choice_time - choice_cue_on, in
        seconds, or None if either stamp is missing/unparseable or the interval is
        negative (a clock anomaly). Host-clock, not a reaction time (ADR-0108)."""
        on = self._parse_iso(self._choice_cue_on_iso)
        choice = self._parse_iso(choice_iso)
        if on is None or choice is None:
            return None
        dwell = (choice - on).total_seconds()
        return dwell if dwell >= 0.0 else None

    @staticmethod
    def _parse_iso(iso: Optional[str]):
        if not iso:
            return None
        try:
            return datetime.fromisoformat(iso)
        except (TypeError, ValueError):
            return None

    def _decision_context(self, idx: int):
        """The closed-loop scheduler state + directional bias at trial ``idx``
        (blank for the balanced generator), for the excursion row."""
        seq = self._seq
        if seq is None or not getattr(seq, "is_debias", False):
            return None, None
        try:
            m = seq.trial_meta(idx)
        except Exception:
            return None, None
        return m.get("sched_state"), m.get("bias")

    def _write_excursion_log(self) -> None:
        """Atomically persist the excursion event log (temp file + os.replace),
        the same crash-safe write as :meth:`_write_log` - flushed + fsync'd before
        the rename (docs/decisions/0174)."""
        if self._excursion_log is None or self._excursion_path is None:
            return
        try:
            os.makedirs(os.path.dirname(self._excursion_path), exist_ok=True)
            tmp = self._excursion_path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="") as fh:
                fh.write(self._excursion_log.render_csv())
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self._excursion_path)
        except OSError as exc:
            self._record_write_result("excursions", self._excursion_path, exc)
        else:
            self._record_write_result("excursions", self._excursion_path, None)

    def _write_warn(self) -> str:
        """A loud status-line prefix when a data file could not be written to disk
        (docs/decisions/0121), else "". Named files so the operator knows what is
        at risk; shown in every state since a failure may outlast the run."""
        return runtime_errors.disk_write_warning(self._write_errors.values())

    def _publish_status(self, snap: _Phase3Snapshot) -> None:
        warn = self._write_warn()
        if not snap.gate_open:
            self._status_text = warn + task_gate.gated_text(self._gate_reason())
            return
        # Armed but no session owns a folder yet: the task runs and the plan is
        # held in memory, but nothing is on disk until Start binds task/ (Increment
        # 4b, docs/decisions/0177). Say so loudly so a run isn't mistaken for one
        # that is being recorded.
        rec = "" if self._log_path is not None else "NOT RECORDING - start a session  "
        if snap.paused:
            self._status_text = (
                warn + rec + "PAUSED  (cues muted; still armed - press Resume)")
            return
        n = len(self._seq) if self._seq is not None else 0
        idx = self._task.index if self._task is not None else 0
        done = self._correct + self._incorrect
        acc = (100.0 * self._correct / done) if done else 0.0
        # Session cap hit (docs/decisions/0190): say so loudly and stop here - the
        # rat is no longer being cued; the operator removes it and clicks Stop.
        hit = self._cap_reached
        if hit is not None:
            limit = (f"{hit['max_trials']} normal trials"
                     if hit["reason"] == session_cap.REASON_TRIALS
                     else f"{session_cap.mmss(hit['max_minutes'] * 60.0)} min")
            self._status_text = (
                warn + rec +
                f"CAP REACHED ({limit}) - {hit['completed']} normal trials in "
                f"{session_cap.mmss(hit['elapsed_s'])}  "
                f"correct:{self._correct}/{done} ({acc:.0f}%)  "
                f"rewards:{self._reward_count} ({format_volume(self._reward_ul)})  "
                "- remove rat, Stop session")
            return
        extra = f"  drops:{self._act_drops}" if self._act_drops else ""
        # Live cap countdown once a session has been Started (docs/decisions/0190):
        # NORMAL scored trials since the (first) Start / limit (probe trials run on
        # top; ADR-0205), elapsed / limit.
        if snap.session_cap.enabled and self._cap_t0:
            extra += "  " + session_cap.format_countdown(
                snap.session_cap, self._cap_scored - self._cap_base_done,
                self._session_elapsed_s(snap))
        # UNCUED trips (a commit with no cue this trip; docs/decisions/0171) never
        # scored/rewarded - show the count when any occurred so the operator sees
        # the rig failing to cue the animal (the trial re-runs, not advances).
        if self._uncued:
            extra += f"  uncued:{self._uncued}"
        # Cue sends that never reached the wire (docs/decisions/0173): a real fault
        # (broker/socket down) worth showing so a silent rig isn't mistaken for a
        # well-behaved one - the matching auto:send_failed notes carry the detail.
        if self._send_fails:
            extra += "  " + reward_dispatcher.send_fail_count_text(
                self._send_fails)
        # A mid-session tracking flicker was resumed, not restarted (ADR-0120):
        # show the count so the operator knows the run survived the reopen.
        if self._reopen_resumes:
            extra += f"  resumes:{self._reopen_resumes}"
        if self._unapplied_settings:
            extra += "  !! settings changed while disarmed NOT applied - Restart to apply"
        # Mid-session Due reboots the host caught and re-asserted through (ADR-0184):
        # show the count so a survived reset isn't invisible (the matching
        # auto:firmware_reset notes + manifest carry the detail).
        if self._fw_resets:
            extra += f"  fw_reset:{self._fw_resets}"
        # Per-animal cue->side mapping (ADR-0186): when animals.json set this
        # animal's mapping, show it - with a "!" when it DISAGREED with phase3.json
        # - so the operator sees which convention the rig is actually running under.
        if snap.cue_mapping_source in ("animals.json", "dry_run"):
            side = "L" if snap.trial_config.high_tone_is_left else "R"
            flag = "!" if snap.cue_mapping_overrides else ""
            hi = "FAST" if self._stimulus.is_am else "H"
            extra += f"  cue:{hi}->{side}({snap.cue_mapping_source}{flag})"
        # A reward sized from a volume (ADR-0191, docs/decisions/0279): show
        # the width the run armed with and the file (or the tab) it came from.
        if snap.reward_pulse_source != session_cap.SOURCE_CONFIG:
            where = snap.reward_pulse_source.split(":", 1)[0]
            extra += f"  reward:{snap.reward_pulse_ms}ms({where})"
        # Conditional probe segment: only after the first scored probe BLOCK trial
        # (so a normal session's status line is unchanged), plus a live PROBE tag
        # while a probe block is running and a [PROBE OFF] tag when the operator has
        # disabled probes mid-session (docs/decisions/0134/0137).
        probe = ""
        st = self._state
        probe_state = getattr(st, "probe_state", "NORMAL") if st is not None else "NORMAL"
        probe_enabled = bool(getattr(st, "probe_enabled", False)) if st is not None else False
        probe_armed = bool(getattr(st, "probe_armed", True)) if st is not None else True
        if self._probe_done:
            ppct = 100.0 * self._probe_correct / self._probe_done
            probe = f"  probe:{self._probe_correct}/{self._probe_done} ({ppct:.0f}%)"
        if probe_state == "ACTIVE":
            probe += "  [PROBE ACTIVE]"
        elif probe_enabled and not probe_armed:
            probe += "  [PROBE OFF]"
        self._status_text = (
            warn + rec +
            f"ARMED  seed:{self._active_seed}  trial:{min(idx + 1, n)}/{n}  "
            f"correct:{self._correct}/{done} ({acc:.0f}%)  "
            f"rewards:{self._reward_count} ({format_volume(self._reward_ul)}){probe}  "
            f"{self._last_fw_cue}{extra}")

    def _resolve_cue_calibration(self):
        header = {}
        if not self._stimulus.is_am:
            cfg = self._seq.cfg
            for key, hz in (("high", cfg.high_tone_hz), ("low", cfg.low_tone_hz)):
                tone = self._levels[str(hz)]
                header[key + "_cmd_hz"] = tone["commanded_hz"]
                header[key + "_gain_pct"] = tone["gain_pct"]
        return header

    def _cue_cmd(self, kind: str, label: Optional[str],
                 freq: Optional[int]) -> Optional[str]:
        """The ``CUE_ON`` line for this run's stimulus, or None (no cue to play).

        A tone sends the frequency-corrected command so the speaker EMITS the
        target, with the volume balance keyed to the TARGET freq (ADR-0148 extends
        0125); an AM-noise run sends the label's modulation rate at the shared
        noise level (docs/decisions/0222)."""
        if freq is None:
            return None
        tone = {} if self._stimulus.is_am else self._levels[str(freq)]
        return cue_command.cue_on_command(
            kind, label, self._stimulus, tone_commanded_hz=tone.get("commanded_hz"),
            tone_gain_pct=tone.get("gain_pct"), noise_gain_pct=self._levels.get("noise_gain_pct"))

    def _send_cmd(self, cmd: str) -> bool:
        """Send one command to the broker; return whether it reached the wire.

        False when no send is wired (``_send is None``), the injected send reported
        failure (``RigClient.send`` returns a bool; docs/decisions/0173), or it
        raised. Callers that log a command as done - the cue-onset stamps - gate
        that logging on this return so the trial CSV never records a cue that did
        not actually play."""
        if self._send is None or (self._withdrawn and cmd not in ("CUE_OFF", "CUE,BEAM")):
            return False
        try:
            return bool(self._send(cmd))
        except Exception:
            return False

    def _dispatch_fire(self, fire) -> bool:
        """Route a dispenser ``FireReward`` (prime or top-up) through the shared
        dispatcher; return whether it actually fired (the global backstop may
        suppress it) and accumulate the dispensed volume. Falls back to a direct
        R<port> send (no backstop; fired only if the send reached the wire) if no
        dispatcher is wired. ADR-0054/0068/0238."""
        if self._withdrawn:
            return False
        if self._dispatcher is None:
            if not self._send_cmd(f"R{fire.port}1,{fire.ms}"):
                self._note_reward_send_failed(fire)
                return False
            self._reward_ul += reward_volume_ul(
                fire.ms, port=fire.port, liquid=self._run_liquid)
            self._reward_pulses += 1
            return True
        rec = self._dispatcher.fire(
            fire.port, fire.ms, reason=f"phase3_{fire.reason}", rule_id="phase3",
            min_interval_ms=self._act_snapshot.reward_min_interval_ms,
            may_send=self._may_send)
        if rec.fired:
            self._reward_ul += rec.volume_ul
            self._reward_pulses += 1
        elif rec.suppressed_reason == "send_failed":
            self._note_reward_send_failed(fire)
        return rec.fired

    def _note_reward_send_failed(self, fire) -> None:
        """A reward command did not reach the wire (docs/decisions/0238): nothing
        is counted, so bump the status-line counter and leave an
        ``auto:send_failed`` note saying why this trial has no reward."""
        self._send_fails += 1
        runtime_errors.report(
            "phase3_reward_send",
            reward_dispatcher.send_failed_badge_text(
                fire.reason, fire.port, fire.ms))
        self._emit_intervention(
            AUTO_SEND_FAILED,
            reward_dispatcher.send_failed_note_text(
                fire.reason, fire.port, fire.ms),
            self._task.index if self._task is not None else 0, _now_iso())

    # ---------------------------------------------------------------- gating
    def _tracking_running(self) -> bool:
        try:
            return self._camera is not None and self._camera.tracking_enabled()
        except Exception:
            return False

    def _position_source(self) -> str:
        get = getattr(self._camera, "task_position_mode", None)
        try:
            return get() if callable(get) else "com"
        except Exception:
            return "com"

    def _shared_gate_block(self) -> Optional[str]:
        """The zone map / tracking / Free Roam checks both task tabs make
        (docs/decisions/0264). Phase 3 always needs the zone map. Free Roam is
        the firmware posture for host-owned Phase 3: the trial FSM is off, so
        the host is the sole task authority (docs/decisions/0046)."""
        return task_gate.shared_block_reason(
            zone_map_needed=True,
            zone_map_ok=(self._pipeline is not None
                         and self._pipeline.zones_valid()),
            tracking_on=self._tracking_running(),
            firmware_mode=self._mode)

    def _gate_block(self) -> Optional[str]:
        """Why the task may not run now, or None when it may: the one list
        behind both the yes/no and the status text, in the order the status
        line names them (docs/decisions/0265)."""
        if not self._enable_var.get():
            return "not armed"
        if self._run is None:
            return "no prepared procedure"
        return self._stimulus_block() or self._shared_gate_block()

    def _gate_open(self) -> bool:
        return self._gate_block() is None

    def _stimulus_block(self) -> Optional[str]:
        """Why the chosen cue stimulus can't play on this board, else None
        (an AM-noise run needs firmware protocol 11+; docs/decisions/0222)."""
        return cue_command.arm_block_reason(self._current_stimulus(), self._fw_proto)

    def _gate_reason(self) -> str:
        return self._gate_block() or "ready"

    def _current_params(self) -> CueParams:
        return self._shown_values().params

    def _effective_config(self) -> dict:
        return self._shown_values().config

    def _shown_values(self):
        return self._run or self._next

    def _current_seed(self):
        return self._shown_values().seed

    def _new_seed(self):
        if not self._locked() and self._preview.current and not self._shared:
            self._preview.new_seed(self._preview.current)
            self._refresh_preview()

    @staticmethod
    def _number(var, label: str) -> float:
        try:
            value = float(str(var.get()).strip())
        except (tk.TclError, ValueError):
            raise ValueError(f"{label} is not a number") from None
        if not math.isfinite(value):
            raise ValueError(f"{label} is not a number")
        return value

    @classmethod
    def _whole(cls, var, label: str) -> int:
        value = cls._number(var, label)
        if value != int(value):
            raise ValueError(f"{label} is not a whole number")
        return int(value)

    def _tab_box_values(self) -> dict:
        """Only operator inputs. Never copy a computed width or roster side."""
        whole, number = self._whole, self._number
        values = {
            PROBE_ENABLED_KEY: bool(self._probe_tick_var.get()),
            "reward.reward_ul": number(self._reward_ul_var, "Reward (µL)"),
            "reward.max_topups": whole(self._topups_var, "Max top-ups"),
            "reward.reward_incorrect": bool(self._reward_incorrect_var.get()),
            "cue.choice_enabled": bool(self._choice_var.get()),
            "cue.return_enabled": bool(self._return_var.get()),
            "cue.require_up_stem": bool(self._up_stem_var.get()),
            "cue.min_confidence": number(self._conf_var, "Min confidence"),
            "cue.stimulus": self._stimulus_var.get(),
            "cue.am_fast_hz": number(self._am_fast_var, "Noise fast (Hz)"),
            "cue.am_slow_hz": number(self._am_slow_var, "Noise slow (Hz)"),
            "sequence.high_tone_hz": whole(self._high_hz_var, "Tone high (Hz)"),
            "sequence.low_tone_hz": whole(self._low_hz_var, "Tone low (Hz)"),
            "sequence.generator": self._gen_var.get(),
            "sequence.probe_blocks.windows": parse_probe_windows(
                self._probe_windows_var.get()),
            "sequence.probe_blocks.block_len": whole(
                self._probe_len_var, "Probe length"),
            "session_cap.enabled": bool(self._cap_on_var.get()),
            "session_cap.max_trials": whole(self._cap_trials_var,
                                            "Limit (trials)"),
            "session_cap.max_minutes": number(self._cap_minutes_var,
                                              "Limit (minutes)"),
        }
        for key, value in self._current_debias_dict(strict=True).items():
            values[f"sequence.debias_blocks.{key}"] = value
        for key, value in self._current_alternation_dict(strict=True).items():
            values[f"sequence.alternation_blocks.{key}"] = value
        return values


    def _show_config(self, cfg, side_source):
        self._filling = True
        try:
            self._fill_boxes(cfg, side_source)
        finally:
            self._filling = False
        self._dirty = False

    def _fill_boxes(self, cfg, side_source):
        boxes = tab_values_from(cfg)

        def put(var, value):
            # Short form only when it reads back as the same number, so a
            # flip to Tab keeps e.g. a calculated volume exactly.
            if isinstance(value, float):
                text = f"{value:g}" if float(f"{value:g}") == value \
                    else repr(value)
            else:
                text = "" if value is None else str(value)
            if isinstance(value, bool):
                text = value
            if var.get() != text:
                var.set(text)

        put(self._reward_ul_var, cfg["reward"]["reward_ul"])
        put(self._probe_tick_var, cfg["sequence"]["probe_blocks"]["enabled"])
        put(self._topups_var, boxes["reward.max_topups"])
        put(self._reward_incorrect_var, bool(boxes["reward.reward_incorrect"]))
        put(self._choice_var, bool(boxes["cue.choice_enabled"]))
        put(self._return_var, bool(boxes["cue.return_enabled"]))
        put(self._up_stem_var, bool(boxes["cue.require_up_stem"]))
        put(self._conf_var, boxes["cue.min_confidence"])
        put(self._stimulus_var, boxes["cue.stimulus"] or cue_command.STIM_TONE)
        put(self._am_fast_var, boxes["cue.am_fast_hz"])
        put(self._am_slow_var, boxes["cue.am_slow_hz"])
        put(self._high_hz_var, boxes["sequence.high_tone_hz"])
        put(self._low_hz_var, boxes["sequence.low_tone_hz"])
        put(self._side_var, SIDE_LEFT if boxes[SIDE_KEY] else SIDE_RIGHT)
        self._side_source_var.set(f"(from {side_source})")
        put(self._gen_var, boxes["sequence.generator"] or GEN_BALANCED)
        put(self._probe_windows_var, format_probe_windows(
            boxes["sequence.probe_blocks.windows"]))
        put(self._probe_len_var, boxes["sequence.probe_blocks.block_len"])
        put(self._cap_on_var, bool(boxes["session_cap.enabled"]))
        put(self._cap_trials_var, boxes["session_cap.max_trials"])
        put(self._cap_minutes_var, boxes["session_cap.max_minutes"])
        for prefix, names in (
                ("sequence.debias_blocks.", self._debias_vars()),
                ("sequence.alternation_blocks.", self._alternation_vars())):
            for key, var in names.items():
                value = boxes[prefix + key]
                put(var, bool(value) if key == "enabled" else value)

    def _current_stimulus(self) -> CueStimulus:
        """The cue stimulus the run uses, or the next Arm would use
        (docs/decisions/0222, 0275, 0279)."""
        return self._shown_values().stimulus

    def _maybe_ask_version(self) -> None:
        """Tk poll: when an AM-noise run is chosen but the board's protocol is
        still unknown (no ``0,PROTO`` seen since the host connected), ask it with
        ``VERSION`` every few seconds so the arm block can lift on its own."""
        if self._fw_proto is not None or not self._current_stimulus().is_am:
            return
        now = time.monotonic()
        if now - self._version_asked_mono < VERSION_QUERY_INTERVAL_S:
            return
        self._version_asked_mono = now
        self._enqueue_act(("cmd", "version"))


    def _current_max_topups(self) -> int:
        """Max lick top-ups the run uses, or the next Arm would use."""
        return self._effective_config()["reward"]["max_topups"]

    # ---------------------------------------------- debias (closed-loop) fields
    def _debias_vars(self) -> dict:
        return {"enabled": self._db_enabled_var,
                "window": self._db_window_var,
                "min_errors": self._db_min_errors_var,
                "trigger_bias": self._db_trigger_var,
                "exit_consecutive": self._db_exit_var,
                "max_block_len": self._db_cap_var,
                "alt_veto_rate": self._db_alt_veto_var}

    def _alternation_vars(self) -> dict:
        return {"enabled": self._alt_enabled_var,
                "window": self._alt_window_var,
                "min_samples": self._alt_min_samples_var,
                "trigger_rate": self._alt_trigger_var,
                "exit_repeats_per_side": self._alt_exit_repeats_var,
                "max_block_len": self._alt_cap_var}

    @classmethod
    def _parsers(cls, strict: bool):
        """``(whole, number)`` box readers: with ``strict`` a box that is
        not a number raises ``ValueError`` naming it (the Tab boxes), else
        it gives the default."""
        def _i(var, default, label=""):
            if strict:
                return cls._whole(var, label)
            try:
                return int(float(var.get()))
            except (tk.TclError, ValueError):
                return default

        def _f(var, default, label=""):
            if strict:
                return cls._number(var, label)
            try:
                return float(var.get())
            except (tk.TclError, ValueError):
                return default
        return _i, _f

    def _current_debias_dict(self, strict: bool = False) -> dict:
        """The debias-block params from the GUI fields (safe parse, defaults on a
        blank/bad entry, or with ``strict`` a ``ValueError``). Range-checking is
        left to ``to_trial_config`` so a bad combo (e.g. min_errors > window) is
        reported, not silently clamped."""
        db = DebiasBlockConfig()
        _i, _f = self._parsers(strict)

        return {"enabled": bool(self._db_enabled_var.get()),
                "window": _i(self._db_window_var, db.window,
                             "Debias window"),
                "min_errors": _i(self._db_min_errors_var, db.min_errors,
                                 "Debias min errors"),
                "trigger_bias": _f(self._db_trigger_var, db.trigger_bias,
                                   "Debias trigger |bias|"),
                "exit_consecutive": _i(self._db_exit_var, db.exit_consecutive,
                                       "Debias exit"),
                "max_block_len": _i(self._db_cap_var, db.max_block_len,
                                    "Debias max block length"),
                "alt_veto_rate": _f(self._db_alt_veto_var, db.alt_veto_rate,
                                    "Debias alt veto rate")}

    def _current_alternation_dict(self, strict: bool = False) -> dict:
        """The de-alternation-block params from the GUI fields (safe parse, or
        with ``strict`` a ``ValueError``; range checking is left to
        ``to_trial_config`` so a bad combo is reported)."""
        al = AlternationBlockConfig()
        _i, _f = self._parsers(strict)
        return {"enabled": bool(self._alt_enabled_var.get()),
                "window": _i(self._alt_window_var, al.window,
                             "De-alternation window"),
                "min_samples": _i(self._alt_min_samples_var, al.min_samples,
                                  "De-alternation min samples"),
                "trigger_rate": _f(self._alt_trigger_var, al.trigger_rate,
                                   "De-alternation trigger rate"),
                "exit_repeats_per_side": _i(
                    self._alt_exit_repeats_var, al.exit_repeats_per_side,
                    "De-alternation exit repeats"),
                "max_block_len": _i(self._alt_cap_var, al.max_block_len,
                                    "De-alternation max block length")}

    def _current_trial_config(self) -> TrialConfig:
        """The schedule prepared for this run."""
        return self._shown_values().trial_config

    # -------------------------------------------------- prepared session (ADR-0294)
    def _report_base_problem(self):
        """Keep the launch warning even before an animal or liquid is entered."""
        path = Path(self._config_path)
        try:
            session_plan.shared_cued_config({path.name: path.read_bytes()}, "")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            error = (config_problems.missing_file_text(path.name)
                     if isinstance(exc, FileNotFoundError) else str(exc))
            config_problems.report(path.name, path, config_problems.will_not_arm_note(
                error, PHASE3_TASK_NAME))
        else:
            config_problems.resolve(path.name)

    def bind_liquid(self, variable):
        self._liquid_var = variable
        variable.trace_add("write", self._liquid_changed)
        self._refresh_preview()

    def _liquid_changed(self, *_):
        if self._session_id:
            return
        if self.is_armed():
            self._enable_var.set(False)
        self._refresh_preview()

    def _locked(self):
        return bool(self._run or self._session_id or self._closing)

    def _boxes_editable(self):
        return bool(self._editing and not self._locked())

    def _selection_now(self):
        animal = self._current_animal()
        side = _SIDE_VALUE.get(self._dummy_side_var.get()) if animal == "000" else None
        return session_plan.Selection(animal, MODE_PHASE3, self._procedure_var.get(), side)

    def selection_changed(self, *_):
        """Every ID/selector event counts, even A -> B -> A inside a poll."""
        if not hasattr(self, "_panel") or self._session_id or self._filling:
            return
        if self._selection_now() != self._selection:
            if self.is_armed():
                self._enable_var.set(False)
            self._refresh_preview()

    def _reset_draft(self):
        self._preview.stop()
        self._token = self._shared = self._editing = self._next = None
        self._dirty = False
        self._stamp = None
        self._refresh_preview()

    def _edit_session(self):
        if not self._locked() and self._token and self._shared is None:
            self._editing = "session"
            self._pages.select(1)
            self._sync_settings_locks()

    def _field_changed(self, *_):
        if not self._filling and not self._locked():
            self._dirty = True

    def _undo(self, shown, path):
        if not self._locked() and shown and path and self._shared is None:
            if self._dirty:
                self._refresh_preview()
                shown = self._preview.current
                if not shown:
                    return
            self._preview.undo(shown, path)
            self._dirty = False
            self._refresh_preview()

    def _reset_edits(self):
        if self._locked():
            return
        if self._token:
            self._preview.reset(self._token)
        else:
            self._preview.stop()
        self._token = None
        self._reload_settings()

    def _reload_settings(self):
        if not self._locked():
            self._report_base_problem()
            if self._shared:
                self._next = None  # redraw even on Cancel or a no-op Save
            self._shared = self._editing = None
            self._dirty = False
            self._stamp = None
            self._refresh_preview()

    def _differences(self, cfg):
        usual = tab_values_from(cfg)
        usual[PROBE_ENABLED_KEY] = cfg["sequence"]["probe_blocks"]["enabled"]
        usual["reward.reward_ul"] = cfg["reward"]["reward_ul"]
        return {k: v for k, v in self._tab_box_values().items() if v != usual[k]}

    def _paths(self):
        return {"animals.json": self._roster_path, **{name: self._host / name for name in (
            "phase3.json", PRESETS_STAMP, "cue_calibration.json", "reward_calibration.csv")}}

    def _file_stamp(self):
        def stamp(path):
            try:
                stat = path.stat()
                return stat.st_mtime_ns, stat.st_size
            except OSError:
                return None
        return tuple(map(stamp, self._paths().values()))

    def _clear_animal_choices(self):
        """Reset both controls together, without preparing an intermediate selection."""
        self._filling = True
        try:
            self._procedure_var.set("")
            self._dummy_side_var.set("")
        finally:
            self._filling = False

    def _refresh_preview(self):
        """Poll for file changes, but always read fresh bytes on Arm."""
        if not hasattr(self, "_panel") or self._locked():
            return
        # An explicit key outranks the roster. Never carry it (or the
        # dummy side) to another ID, even between two polls (ADR-0294).
        if self._selection and self._current_animal() != self._selection.animal:
            self._clear_animal_choices()
        selection = self._selection_now()
        if selection != self._selection:
            self._preview.select(selection)
            self._selection = selection
            self._token = self._editing = self._shared = None
            self._dirty = False
        if self._shared:
            return
        stamp = self._file_stamp()
        if stamp != self._stamp:
            if self._stamp is not None:
                self._report_base_problem()
            presets = cued_presets.load_presets(str(self._host / PRESETS_STAMP))
            self._procedure_box.configure(values=("", *presets.presets))
            self._stamp = stamp
        previous = self._token
        preserve_text = self._dirty and previous is not None

        def read_edits():
            changes = self._differences(previous.usual.values()["config"])
            self._preview.edit(previous, changes, replace=True)
            self._dirty = False

        try:
            if self._liquid_var is None:
                raise ValueError("Declare the loaded liquid in Session")
            shown = self._preview.refresh(loaded={2: self._liquid_var.get()},
                                          read_edits=read_edits if preserve_text else None)
        except ValueError as exc:
            self._next = None
            if isinstance(exc, session_plan.InvalidAssignment):
                self._editing = self._token = None
                self._dirty = False
                if selection.phase or selection.dry_run_side is not None or preserve_text:
                    # Same text, different or missing animal. Retry once with
                    # the blank selector; never retry a bad procedure itself.
                    self._clear_animal_choices()
                    return self._refresh_preview()
            self._preview.current = None
            self._problem = str(exc)
            self._panel.show(None, self._problem)
            self._preset_var.set(self._problem)
            self._seq_info_var.set("")
            self._probe_start_var.set("")
            self._seed_var.set("")
            self._sync_settings_locks()
            self._refresh_progress()
            return
        self._problem = ""
        if self._token is not shown or not self._next:
            self._next = _RunValues.from_preview(shown)
            plan = shown.proposed
            if previous and previous.proposed.selection != plan.selection:
                self._editing = None
            self._token = shown
            values = plan.values()
            reward = values["config"]["reward"]
            label = f" · {values['label']}" if "label" in values else ""
            text = (f"{plan.selection.animal} · {plan.procedure}{label} · "
                    f"{reward['reward_ul']:g} µL {values['liquid']} at center port "
                    f"({reward['pulse_ms']} ms)")
            if plan.daily_water_ml is not None:
                text += f" · daily {plan.daily_water_ml:g} mL"
            self._preset_var.set(text)
            self._panel.show(shown, cued_summary(shown))
        self._seed_var.set(str(self._next.seed))
        if not preserve_text or self._editing != "session" or previous.usual != shown.usual:
            self._show_config(self._next.config, self._next.cue_source)
        self._sync_settings_locks()
        self._refresh_seq_info()
        self._refresh_progress()

    def _edit_shared(self):
        if self._locked() or self._shared:
            return
        self._refresh_preview()
        if not self._next:
            messagebox.showerror("Shared procedure", self._problem)
            return
        name = self._token.proposed.selection.phase
        try:
            inputs = {k: p.read_bytes() for k, p in self._paths().items()}
            cfg = session_plan.shared_cued_config(inputs, name)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            messagebox.showerror("Shared procedure", str(exc))
            return
        self._editing = "shared"
        self._shared = name, inputs, cfg
        self._show_config(cfg, "procedure")
        notice = f"Editing shared {name or 'phase3.json'} — Save shared or Reload to cancel"
        self._panel.show(None, notice)
        self._preset_var.set(notice)
        self._seed_var.set("")
        self._seq_info_var.set("")
        self._probe_start_var.set("")
        self._sync_settings_locks()
        self._refresh_progress()

    def _save_settings(self):
        if self._locked() or not self._shared:
            return
        editor = self._shared
        name, inputs, cfg = editor
        paths = self._paths()

        def check():
            if self._locked() or self._shared is not editor or self._selection_now() != self._selection:
                raise ValueError("Selection changed; reopen the shared procedure")
            for key, path in paths.items():
                if path.read_bytes() != inputs[key]:
                    raise ValueError(f"{key} changed; Reload before editing")

        try:
            check()
            changes = self._differences(cfg)
            if not changes:
                self._reload_settings()
                return
            key, data, affected = session_plan.shared_cued_change(inputs, name, changes)
            old = tab_values_from(cfg)
            old.update({PROBE_ENABLED_KEY: cfg["sequence"]["probe_blocks"]["enabled"],
                        "reward.reward_ul": cfg["reward"]["reward_ul"]})
            lines = [f"{k}: {old[k]} → {v}" for k, v in changes.items()]
            if not messagebox.askokcancel("Save shared procedure?",
                    f"{name or key} — affects assignments: {', '.join(affected) or 'none'}"
                    "\nAlso applies when selected explicitly.\n" + "\n".join(lines)):
                return
            with NamedTemporaryFile(dir=self._host, delete=False) as temporary:
                temporary.write(data)
            tmp = Path(temporary.name)
            try:
                check()  # The confirmation runs a nested Tk event loop.
                tmp.replace(paths[key])
            finally:
                tmp.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            messagebox.showerror("Shared procedure not saved", str(exc))
            return
        self._reload_settings()

    def _refresh_seq_info(self) -> None:
        """Update the read-only summary of what the run uses (or the next Arm
        would use), with the reason Arm would refuse it, if any
        (docs/decisions/0275, 0279). Runs on every poll; the label is only
        rewritten when the text changes."""
        if not self._shown_values() or self._shared or not hasattr(self, "_seq_info_var"):
            return
        values = self._shown_values()
        s = values.config["sequence"]
        side = s.get("high_tone_is_left")
        left = "?" if side is None else ("L" if side else "R")
        seed_txt = str(values.seed)
        pb = s.get("probe_blocks", {})
        if pb.get("enabled", False):
            windows = pb.get("windows", []) or []
            win_txt = (",".join(f"{int(w[0])}-{int(w[1])}" for w in windows)
                       if windows else "no windows")
            probe_txt = f" \u00b7 probe {int(pb.get('block_len', 10))}, start drawn in {win_txt}"
        else:
            probe_txt = " \u00b7 probe off"
        # Read-only session cap (file-only like the schedule params; ADR-0190).
        cap = self._current_session_cap()
        if cap.enabled:
            cap_txt = (f" \u00b7 cap {cap.max_trials} normal trials / "
                       f"{cap.max_minutes:g} min")
        else:
            cap_txt = " \u00b7 cap off"
        # In an AM-noise run HIGH plays as the FAST rate (docs/decisions/0222).
        st = self._current_stimulus()
        if st.is_am:
            cue_txt = (f"AM noise {cue_command.format_rate(st.am_fast_hz)}/"
                       f"{cue_command.format_rate(st.am_slow_hz)} Hz "
                       f"({cue_command.FAST_LABEL}={left})")
        else:
            cue_txt = f"tones {s['high_tone_hz']}/{s['low_tone_hz']} Hz (HIGH={left})"
        text = (
            f"trials {s['max_trials']} \u00b7 block {s['block_size']} \u00b7 "
            f"max-run {s['max_same_run']} \u00b7 {cue_txt} \u00b7 seed {seed_txt}"
            f"{probe_txt}{cap_txt} \u00b7 reward gap "
            f"{self._current_reward_min_interval_ms()} ms")
        if self._seq_info_var.get() != text:
            self._seq_info_var.set(text)
        self._refresh_probe_start()

    def _refresh_probe_start(self) -> None:
        """Update the Task tab's probe-start line (docs/decisions/0233): before
        arming, preview the start drawn from the Seed field; once armed, read the
        published snapshot's drawn start and whether the probe is waiting, has
        fired, or was disabled."""
        var = getattr(self, "_probe_start_var", None)
        if var is None:
            return
        s = self._effective_config().get("sequence", {})
        pb = s.get("probe_blocks", {})
        if not pb.get("enabled", False):
            var.set("Probe: off (Probe this session is not ticked)")
            return
        raw_win = pb.get("windows", []) or []
        try:
            windows = [(int(w[0]), int(w[1])) for w in raw_win if 1 <= int(w[0]) <= int(w[1])]
        except Exception:
            windows = []
        if not windows:
            var.set("Probe: enabled, but no windows configured")
            return
        win_txt = ", ".join(f"{a}-{b}" for a, b in windows)
        pinned = ( "  [seed pinned in phase3.json - same start every session]"
                   if s.get("seed") is not None else "")
        st = self.ribbon_state()
        if st is not None and st.armed and getattr(st, "probe_enabled", False):
            if not getattr(st, "probe_armed", True):
                var.set("Probe: disabled by operator")
                return
            starts = tuple(getattr(st, "probe_start_trials", ()) or ())
            fired = tuple(getattr(st, "probe_fired_trials", ()) or ())
            parts = []
            for start, f in zip(starts, fired):
                if f:
                    parts.append(f"fired at trial {f} (scheduled {start})")
                else:
                    parts.append(
                        f"trial {start} - waiting for first correct normal trial >= {start}")
            if parts:
                var.set("Probe start: " + "; ".join(parts) + pinned)
                return
        starts = self._token.schedule.state.probe_start_trials
        start_txt = ", ".join(f"trial {t}" for t in starts)
        var.set(f"Probe threshold: {start_txt} (window {win_txt}; first correct at or after){pinned}")

    def _sync_settings_locks(self) -> None:
        locked = self._locked()
        shared = self._shared is not None
        editable = self._boxes_editable()

        def set_state(widget, on, on_state="normal"):
            state = on_state if on else "disabled"
            try:
                if str(widget.cget("state")) != state:
                    widget.configure(state=state)
            except tk.TclError:
                pass

        for w in self._tab_widgets:
            set_state(w, editable)
        set_state(self._gen_combo, editable, "readonly")
        set_state(self._procedure_box, not locked, "readonly")
        set_state(self._dummy_box, not locked and self._current_animal() == "000", "readonly")
        set_state(self._probe_tick_box, not locked and bool(self._token))
        set_state(self._save_btn, not locked and shared)
        set_state(self._edit_shared_btn, not locked and not shared)
        set_state(self._reload_btn, not locked)
        set_state(self._new_btn, not locked and not shared and bool(self._next))
        self._panel.lock(locked or shared)
        self._sync_debias_enabled()


    def _sync_debias_enabled(self) -> None:
        """Enable each intervention's controls to match the generator + its enable
        checkbox (they are inert for the balanced schedule).

        The side-bias debias spinboxes are live under ``debias_blocks`` always, and
        under ``intervention_blocks`` only when its enable box is ticked; the
        alternation spinboxes are live only under ``intervention_blocks`` with its
        box ticked; the two enable checkboxes themselves are live only under
        ``intervention_blocks``. Also refreshes the reward-incorrect warning."""
        if not hasattr(self, "_debias_spinboxes"):
            return
        gen = self._gen_var.get()
        editable = self._boxes_editable()
        is_interv = editable and gen == GEN_INTERVENTION_BLOCKS
        db_on = editable and (gen == GEN_DEBIAS_BLOCKS or (
            is_interv and bool(self._db_enabled_var.get())))
        alt_on = is_interv and bool(self._alt_enabled_var.get())

        def _set(widgets, on):
            state = "normal" if on else "disabled"
            for w in widgets:
                try:
                    if str(w.cget("state")) != state:
                        w.configure(state=state)
                except tk.TclError:
                    pass

        _set(self._debias_spinboxes, db_on)
        _set(getattr(self, "_alt_spinboxes", []), alt_on)
        _set(getattr(self, "_intervention_checks", []), is_interv)
        self._refresh_reward_incorrect_warning()

    def _refresh_reward_incorrect_warning(self) -> None:
        """Show a light caution when a closed-loop generator is selected while the
        reward-incorrect shaping aid is on: rewarding every choice defeats an
        intervention block (the animal earns reward whether or not it complies).
        Non-blocking - just a visible note (the operator confirmed they don't use
        the aid; FW-0036)."""
        if not hasattr(self, "_reward_incorrect_warn_var"):
            return
        closed_loop = self._gen_var.get() in (
            GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS)
        on = closed_loop and bool(self._reward_incorrect_var.get())
        self._reward_incorrect_warn_var.set(
            "\u26a0 Reward-incorrect is ON: it rewards every choice, so an "
            "intervention block can't push the animal. Turn it off for the block "
            "to work." if on else "")


    # -------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 3}
        self._pages = pages = ttk.Notebook(self.frame)
        pages.pack(fill=tk.BOTH, expand=True)
        root, details = ttk.Frame(pages), ttk.Frame(pages)
        pages.add(root, text="Procedure and preview")
        pages.add(details, text="Settings and sources")

        self._tab_widgets: list = []

        arm_row = ttk.Frame(root)
        arm_row.grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self._enable_var = tk.BooleanVar(value=False)
        arm = ttk.Checkbutton(
            arm_row, text="Arm Phase 3",
            variable=self._enable_var)
        self._enable_var.trace_add("write", self._on_enable_write)
        arm.pack(side=tk.LEFT)
        tip(arm, "phase3.arm")

        self._procedure_var = tk.StringVar()
        self._dummy_side_var = tk.StringVar()
        ttk.Label(arm_row, text="Procedure (blank = roster):").pack(side="left")
        self._procedure_box = ttk.Combobox(arm_row, textvariable=self._procedure_var, width=24)
        self._procedure_box.pack(side="left")
        self._procedure_var.trace_add("write", self.selection_changed)
        cue_box = ttk.Frame(root)
        cue_box.grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        cue_row = ttk.Frame(details)
        cue_row.grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        dummy = ttk.Frame(cue_box)
        dummy.pack(anchor="w")
        ttk.Label(dummy, text="000 dry run only: FAST/HIGH =").pack(side="left")
        self._dummy_box = ttk.Combobox(dummy, values=("", SIDE_LEFT, SIDE_RIGHT),
                                       textvariable=self._dummy_side_var, width=7)
        self._dummy_box.pack(side="left")
        self._dummy_side_var.trace_add("write", self.selection_changed)
        self._choice_var = tk.BooleanVar(value=self._config["cue"]["choice_enabled"])
        c = ttk.Checkbutton(cue_row, text="Choice cue (central stem, up-stem)",
                            variable=self._choice_var)
        c.pack(side=tk.LEFT)
        tip(c, "phase3.choice")
        self._tab_widgets.append(c)
        # Session cue type (docs/decisions/0222): tones or AM noise, for both the
        # choice and return cues.
        ttk.Label(cue_row, text="    Cue type:").pack(side=tk.LEFT)
        self._stimulus_var = tk.StringVar(
            value=self._config["cue"].get("stimulus", cue_command.STIM_TONE))
        self._stimulus_radios = []
        for value, text in _STIM_TEXT.items():
            rb = ttk.Radiobutton(cue_row, text=text, value=value,
                                 variable=self._stimulus_var,
                                 command=self._refresh_seq_info)
            rb.pack(side=tk.LEFT, padx=(4, 0))
            tip(rb, "phase3.cue_stimulus")
            self._stimulus_radios.append(rb)
            self._tab_widgets.append(rb)
        self._preset_var = tk.StringVar(value="")
        self._preset_label = ttk.Label(
            cue_box, textvariable=self._preset_var, foreground="#0b5d69",
            wraplength=440, justify="left")
        self._preset_label.pack(side=tk.TOP, anchor="w", pady=(2, 0))
        tip(self._preset_label, "phase3.cued_preset")
        # Probe on or off for this session, every rat; its default is the
        # rat's preset or phase3.json (owner, docs/decisions/0276, 0279).
        # Locked by _sync_probe_tick.
        probe = self._config["sequence"].get("probe_blocks") or {}
        self._probe_tick_var = tk.BooleanVar(
            value=bool(probe.get("enabled", False)))
        self._probe_tick_box = ttk.Checkbutton(
            cue_box, text="Probe this session",
            variable=self._probe_tick_var, command=self._refresh_preview)
        self._probe_tick_box.pack(side=tk.TOP, anchor="w", pady=(2, 0))
        tip(self._probe_tick_box, "phase3.probe_tick")

        self._up_stem_var = tk.BooleanVar(
            value=self._config["cue"]["require_up_stem"])
        u = ttk.Checkbutton(details, text="   require up-stem direction",
                            variable=self._up_stem_var)
        u.grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        tip(u, "phase3.up_stem")
        self._tab_widgets.append(u)

        self._return_var = tk.BooleanVar(value=self._config["cue"]["return_enabled"])
        r = ttk.Checkbutton(details, text="Return cue (return arm, fail-safe)",
                            variable=self._return_var)
        r.grid(row=3, column=0, columnspan=2, sticky="w", **pad)
        tip(r, "phase3.return")
        self._tab_widgets.append(r)

        self._reward_incorrect_var = tk.BooleanVar(
            value=self._config["reward"]["reward_incorrect"])
        ri = ttk.Checkbutton(details, text="Reward incorrect choices (shaping)",
                             variable=self._reward_incorrect_var,
                             command=self._refresh_reward_incorrect_warning)
        ri.grid(row=4, column=0, columnspan=2, sticky="w", **pad)
        tip(ri, "phase3.reward_incorrect")
        self._tab_widgets.append(ri)

        self._build_reward_ui(details, row=5)

        ttk.Label(details, text="Min confidence:").grid(
            row=6, column=0, sticky="w", **pad)
        self._conf_var = tk.StringVar(value=str(self._config["cue"]["min_confidence"]))
        conf = ttk.Spinbox(details, from_=0.0, to=1.0, increment=0.05, width=6,
                           textvariable=self._conf_var)
        conf.grid(row=6, column=1, sticky="w", **pad)
        tip(conf, "phase3.min_confidence")
        self._tab_widgets.append(conf)

        # NOTE: the animal id is no longer entered here - it comes from the Task
        # tab's single shared Animal ID field via the injected ``animal_id``
        # provider (docs/decisions/0053, FW-0005).
        ttk.Label(root, text="Sequence seed:").grid(
            row=7, column=0, sticky="w", **pad)
        seed_row = ttk.Frame(root)
        seed_row.grid(row=7, column=1, sticky="w", **pad)
        self._seed_var = tk.StringVar()
        seed = ttk.Entry(seed_row, textvariable=self._seed_var, state="readonly", width=12)
        seed.pack(side=tk.LEFT)
        tip(seed, "phase3.seed")
        newb = ttk.Button(seed_row, text="New", width=5, command=self._new_seed)
        self._new_btn = newb
        newb.pack(side=tk.LEFT, padx=(4, 0))
        tip(newb, "phase3.new_seed")

        self._panel = PreviewPanel(root, edit=self._edit_session, undo=self._undo,
                                   reset=self._reset_edits)
        self._panel.grid(row=8, column=0, columnspan=2, sticky="ew")
        self._build_settings_ui(details, row=7)
        actions = ttk.Frame(details)
        actions.grid(row=0, column=0, columnspan=2, sticky="w")
        self._edit_shared_btn = ttk.Button(actions, text="Edit shared procedure", command=self._edit_shared)
        self._save_btn = ttk.Button(actions, text="Save shared", command=self._save_settings)
        self._reload_btn = ttk.Button(actions, text=PHASE3_RELOAD_LABEL, command=self._reload_settings)
        for button in (self._edit_shared_btn, self._save_btn, self._reload_btn):
            button.pack(side="left")
        ttk.Label(details, textvariable=self._preset_var, wraplength=540).grid(
            row=8, column=0, columnspan=2, sticky="w")
        for variable in (self._reward_ul_var, self._topups_var, self._reward_incorrect_var,
                         self._choice_var, self._return_var, self._up_stem_var, self._conf_var,
                         self._stimulus_var, self._am_fast_var, self._am_slow_var,
                         self._high_hz_var, self._low_hz_var, self._gen_var, self._probe_tick_var,
                         self._probe_windows_var, self._probe_len_var, self._cap_on_var,
                         self._cap_trials_var, self._cap_minutes_var, *self._debias_vars().values(),
                         *self._alternation_vars().values()):
            variable.trace_add("write", self._field_changed)

        ttk.Separator(root, orient="horizontal").grid(
            row=11, column=0, columnspan=2, sticky="ew", pady=(8, 4))

        self._status_var = tk.StringVar(value="phase 3: off")
        ttk.Label(root, textvariable=self._status_var, anchor="w",
                  wraplength=460, justify="left").grid(
            row=12, column=0, columnspan=2, sticky="w", **pad)

        # In-tab progress visualization (docs/decisions/0051): a compact ribbon of
        # the current trial + neighbours, and a scrollable list of all N planned
        # trials with the current one highlighted. Both are read-only views of the
        # published table snapshot (self._state), refreshed on the Tk poll.
        self._build_progress_ui(root, row=13)

    def _build_settings_ui(self, root: ttk.Frame, *, row: int) -> None:
        """A read-only summary of what the run uses, the cue sound / side /
        probe / limit boxes, the generator and intervention boxes, and the
        Save / Reload buttons (docs/decisions/0279). The schedule length,
        block size and run length stay file-only."""
        box = ttk.LabelFrame(root, text="Sequence, cue sounds, probe and limit")
        box.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=3)
        box.columnconfigure(0, weight=1)
        self._seq_info_var = tk.StringVar(value="")
        ttk.Label(box, textvariable=self._seq_info_var, foreground="#555",
                  wraplength=440, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=6, pady=(3, 1))
        self._probe_start_var = tk.StringVar(value="")
        ttk.Label(box, textvariable=self._probe_start_var, foreground="#0b5d69",
                  wraplength=440, justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", padx=6, pady=(0, 3))
        tip(box, "phase3.sequence_config")
        self._build_sound_ui(box, row=2)
        self._build_debias_ui(box, row=3)
        self._refresh_seq_info()


    def _build_sound_ui(self, parent: ttk.Frame, *, row: int) -> None:
        """The boxes WP-4M8c adds: noise rates, tone pitches, the side
        buttons, the probe windows and length, and the session limit
        (docs/decisions/0279). Filled from the Files values by
        :meth:`_show_in_boxes`."""
        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, columnspan=2, sticky="w", padx=6,
                   pady=(2, 2))
        self._am_fast_var = tk.StringVar()
        self._am_slow_var = tk.StringVar()
        self._high_hz_var = tk.StringVar()
        self._low_hz_var = tk.StringVar()
        self._side_var = tk.StringVar()
        self._side_source_var = tk.StringVar()
        self._probe_windows_var = tk.StringVar()
        self._probe_len_var = tk.StringVar()
        self._cap_on_var = tk.BooleanVar(value=False)
        self._cap_trials_var = tk.StringVar()
        self._cap_minutes_var = tk.StringVar()

        def entry(r, c, label, var, key, width=7):
            ttk.Label(frame, text=label).grid(row=r, column=c, sticky="w",
                                              padx=(0, 4), pady=2)
            e = ttk.Entry(frame, width=width, textvariable=var)
            e.grid(row=r, column=c + 1, sticky="w", padx=(0, 12), pady=2)
            tip(e, key)
            self._tab_widgets.append(e)

        entry(0, 0, "Noise fast (Hz):", self._am_fast_var, "phase3.am_fast_hz")
        entry(0, 2, "Noise slow (Hz):", self._am_slow_var, "phase3.am_slow_hz")
        entry(1, 0, "Tone high (Hz):", self._high_hz_var, "phase3.high_tone_hz")
        entry(1, 2, "Tone low (Hz):", self._low_hz_var, "phase3.low_tone_hz")

        side = ttk.Frame(frame)
        side.grid(row=2, column=0, columnspan=4, sticky="w", pady=2)
        ttk.Label(side, text="FAST/HIGH =").pack(side=tk.LEFT)
        ttk.Label(side, textvariable=self._side_var).pack(side=tk.LEFT)
        ttk.Label(side, textvariable=self._side_source_var,
                  foreground="#555").pack(side=tk.LEFT, padx=(6, 0))

        entry(3, 0, "Probe windows:", self._probe_windows_var,
              "phase3.probe_windows", width=14)
        entry(3, 2, "Probe length:", self._probe_len_var,
              "phase3.probe_block_len")

        limit = ttk.Frame(frame)
        limit.grid(row=4, column=0, columnspan=4, sticky="w", pady=2)
        on = ttk.Checkbutton(limit, text="Session limit:",
                             variable=self._cap_on_var)
        on.pack(side=tk.LEFT)
        tip(on, "phase3.cap_enabled")
        self._tab_widgets.append(on)
        for var, text, key in ((self._cap_trials_var, "trials",
                                "phase3.cap_max_trials"),
                               (self._cap_minutes_var, "minutes",
                                "phase3.cap_max_minutes")):
            e = ttk.Entry(limit, width=6, textvariable=var)
            e.pack(side=tk.LEFT, padx=(6, 2))
            tip(e, key)
            self._tab_widgets.append(e)
            ttk.Label(limit, text=text).pack(side=tk.LEFT)

    def _build_spin_grid(self, parent: ttk.Frame, spinspec) -> list:
        """Lay a list of ``(label, var, tooltip, lo, hi, step, is_float)`` knobs out
        in a compact 2-column spinbox grid; return the created Spinbox widgets (so
        the caller can enable/disable them as a group)."""
        boxes = []
        for i, (label, var, tkey, lo, hi, step, is_float) in enumerate(spinspec):
            r = i // 2
            c = (i % 2) * 2
            ttk.Label(parent, text=label).grid(
                row=r, column=c, sticky="w", padx=(0, 4), pady=2)
            sb = ttk.Spinbox(parent, from_=lo, to=hi, increment=step, width=7,
                             textvariable=var,
                             format=("%.2f" if is_float else "%.0f"))
            sb.grid(row=r, column=c + 1, sticky="w", padx=(0, 12), pady=2)
            tip(sb, tkey)
            boxes.append(sb)
        return boxes

    def _build_debias_ui(self, parent: ttk.Frame, *, row: int) -> None:
        """The GUI-editable slice of the otherwise file-only ``sequence`` section:
        the trial-sequence generator + the closed-loop intervention-block params
        (ADR-0070 carve-out; see debias.py / alternation.py). The generator dropdown
        picks ``balanced`` (counterbalanced, unchanged), ``debias_blocks``
        (counterbalanced + side-bias corrective blocks), or ``intervention_blocks``
        (counterbalanced + the two ENABLED interventions run concurrently, one active
        at a time). The two enable checkboxes + the per-block spinboxes are live only
        where they apply, and only under Settings from: Tab. All apply on the
        NEXT arm (like the seed) and are saved to phase3.json by Save to
        phase3 defaults."""
        s = self._config["sequence"]
        dc = DebiasBlockConfig()
        ac = AlternationBlockConfig()
        db = s.get("debias_blocks", {})
        al = s.get("alternation_blocks", {})

        frame = ttk.Frame(parent)
        frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=(2, 4))
        frame.columnconfigure(0, weight=1)

        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="w")
        ttk.Label(top, text="Generator:").grid(
            row=0, column=0, sticky="w", padx=(0, 4), pady=2)
        self._gen_var = tk.StringVar(value=s.get("generator", GEN_BALANCED))
        gen = ttk.Combobox(top, width=18, state="readonly",
                           textvariable=self._gen_var,
                           values=(GEN_BALANCED, GEN_DEBIAS_BLOCKS,
                                   GEN_INTERVENTION_BLOCKS))
        gen.grid(row=0, column=1, sticky="w", pady=2)
        gen.bind("<<ComboboxSelected>>", lambda _e: self._sync_debias_enabled())
        tip(gen, "phase3.generator")
        self._gen_combo = gen

        # The two intervention enable checkboxes (live only under
        # intervention_blocks; each maps 1:1 onto a stack child).
        self._db_enabled_var = tk.BooleanVar(value=bool(db.get("enabled", True)))
        self._alt_enabled_var = tk.BooleanVar(value=bool(al.get("enabled", True)))
        checks = ttk.Frame(frame)
        checks.grid(row=1, column=0, sticky="w", pady=(2, 0))
        dbc = ttk.Checkbutton(checks, text="Side-bias debias",
                              variable=self._db_enabled_var,
                              command=self._sync_debias_enabled)
        dbc.grid(row=0, column=0, sticky="w", padx=(0, 12))
        tip(dbc, "phase3.debias_enabled")
        altc = ttk.Checkbutton(checks, text="De-alternation",
                               variable=self._alt_enabled_var,
                               command=self._sync_debias_enabled)
        altc.grid(row=0, column=1, sticky="w")
        tip(altc, "phase3.alt_enabled")
        self._intervention_checks = [dbc, altc]

        # Side-bias debias knobs.
        self._db_window_var = tk.StringVar(value=str(db.get("window", dc.window)))
        self._db_min_errors_var = tk.StringVar(
            value=str(db.get("min_errors", dc.min_errors)))
        self._db_trigger_var = tk.StringVar(
            value=str(db.get("trigger_bias", dc.trigger_bias)))
        self._db_exit_var = tk.StringVar(
            value=str(db.get("exit_consecutive", dc.exit_consecutive)))
        self._db_cap_var = tk.StringVar(
            value=str(db.get("max_block_len", dc.max_block_len)))
        self._db_alt_veto_var = tk.StringVar(
            value=str(db.get("alt_veto_rate", dc.alt_veto_rate)))
        db_box = ttk.LabelFrame(frame, text="Side-bias debias block")
        db_box.grid(row=2, column=0, sticky="ew", pady=(4, 2))
        self._debias_spinboxes = self._build_spin_grid(db_box, (
            ("Window (trials):", self._db_window_var, "phase3.debias_window",
             1, 500, 1, False),
            ("Min errors:", self._db_min_errors_var, "phase3.debias_min_errors",
             1, 500, 1, False),
            ("Trigger |bias|:", self._db_trigger_var, "phase3.debias_trigger_bias",
             0.0, 1.0, 0.05, True),
            ("Exit (consec. correct):", self._db_exit_var,
             "phase3.debias_exit_consecutive", 1, 20, 1, False),
            ("Max block length:", self._db_cap_var, "phase3.debias_max_block_len",
             1, 200, 1, False),
            ("Alt veto rate:", self._db_alt_veto_var, "phase3.debias_alt_veto_rate",
             0.0, 1.0, 0.05, True),
        ))

        # De-alternation knobs.
        self._alt_window_var = tk.StringVar(value=str(al.get("window", ac.window)))
        self._alt_min_samples_var = tk.StringVar(
            value=str(al.get("min_samples", ac.min_samples)))
        self._alt_trigger_var = tk.StringVar(
            value=str(al.get("trigger_rate", ac.trigger_rate)))
        self._alt_exit_repeats_var = tk.StringVar(
            value=str(al.get("exit_repeats_per_side", ac.exit_repeats_per_side)))
        self._alt_cap_var = tk.StringVar(
            value=str(al.get("max_block_len", ac.max_block_len)))
        al_box = ttk.LabelFrame(frame, text="De-alternation block")
        al_box.grid(row=3, column=0, sticky="ew", pady=(4, 2))
        self._alt_spinboxes = self._build_spin_grid(al_box, (
            ("Window (trials):", self._alt_window_var, "phase3.alt_window",
             1, 500, 1, False),
            ("Min samples:", self._alt_min_samples_var, "phase3.alt_min_samples",
             1, 500, 1, False),
            ("Trigger rate:", self._alt_trigger_var, "phase3.alt_trigger_rate",
             0.0, 1.0, 0.05, True),
            ("Exit repeats/side:", self._alt_exit_repeats_var,
             "phase3.alt_exit_repeats_per_side", 1, 200, 1, False),
            ("Max block length:", self._alt_cap_var, "phase3.alt_max_block_len",
             1, 200, 1, False),
        ))

        # Non-blocking caution: the reward-incorrect shaping aid defeats any block.
        self._reward_incorrect_warn_var = tk.StringVar(value="")
        ttk.Label(frame, textvariable=self._reward_incorrect_warn_var,
                  foreground="#b00", wraplength=440, justify="left").grid(
            row=4, column=0, sticky="w", pady=(2, 0))
        self._sync_debias_enabled()

    def _build_reward_ui(self, root: ttk.Frame, *, row: int) -> None:
        box = ttk.LabelFrame(root, text="Reward")
        box.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=3)
        ttk.Label(box, text="µL:").grid(row=0, column=0)
        self._reward_ul_var = tk.StringVar()
        self._reward_ul_entry = ttk.Entry(box, width=6,
                                          textvariable=self._reward_ul_var)
        self._reward_ul_entry.grid(row=0, column=1, sticky="w", padx=(2, 6),
                                   pady=3)
        tip(self._reward_ul_entry, "phase3.reward_ul")
        self._tab_widgets.append(self._reward_ul_entry)

        ttk.Label(box, text="Max top-ups (licks):").grid(
            row=0, column=4, sticky="w", padx=6, pady=3)
        self._topups_var = tk.StringVar(value=str(self._config["reward"]["max_topups"]))
        topups = ttk.Spinbox(box, from_=0, to=20, increment=1, width=5,
                             textvariable=self._topups_var)
        topups.grid(row=0, column=5, sticky="w", padx=6, pady=3)
        tip(topups, "phase3.max_topups")
        self._tab_widgets.append(topups)

    def _build_progress_ui(self, root: ttk.Frame, *, row: int) -> None:
        """Build the trial ribbon + scrollable planned-trial list (ADR-0051).

        The ribbon is the shared TrialRibbonView widget (docs/decisions/0057);
        this tab drives it in push mode (its own Tk poll calls render()), so it
        also rebuilds the planned-trial list on the same change signature."""
        self._ribbon = TrialRibbonView(root)
        self._ribbon.widget().grid(row=row, column=0, columnspan=2, sticky="ew",
                                   padx=6, pady=(8, 3))

        seq = ttk.LabelFrame(root, text="Planned trials")
        seq.grid(row=row + 1, column=0, columnspan=2, sticky="nsew",
                 padx=6, pady=3)
        seq.rowconfigure(0, weight=1)
        seq.columnconfigure(0, weight=1)
        tip(seq, "phase3.sequence")
        self._seq_list = tk.Listbox(
            seq, height=SEQ_LIST_ROWS, activestyle="none", exportselection=False,
            font=("TkFixedFont", 9), borderwidth=0, highlightthickness=0)
        self._seq_list.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(seq, orient="vertical", command=self._seq_list.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self._seq_list.configure(yscrollcommand=bar.set)
        # Let the planned-trial list take the slack when the tab is tall.
        root.rowconfigure(row + 1, weight=1)
        root.columnconfigure(0, weight=1)

    # ------------------------------------------------------------- Tk poll
    def _schedule_poll(self) -> None:
        if self._closed:
            return
        try:
            if self._closing and not self._session_id:
                # Quit before Start timed out. Until the worker hands back,
                # only request silence; do not touch its cue or trial state.
                self._request_stop_silence()
            elif self._sealed and not self._session_id and self._cue_off_pending:
                self._retry_cue_off()  # safety only; never stamp the closed file
            if not self._locked() and (self._dirty or self._selection != self._selection_now()
                                      or self._stamp != self._file_stamp()):
                self._refresh_preview()
            self._publish_snapshot()
            if self._shown_values():
                self._maybe_ask_version()
            self._sync_settings_locks()
            self._status_var.set(self._status_text)
            self._refresh_seq_info()
            self._refresh_progress()
        except tk.TclError:
            return
        try:
            self.frame.after(POLL_INTERVAL_MS, self._schedule_poll)
        except tk.TclError:
            return

    def _publish_snapshot(self) -> None:
        """Tk poll: snapshot the gate + tunables the actuation thread needs, so
        the thread never reads Tk state (ADR-0043)."""
        if self._run is None:
            self._act_snapshot = replace(self._act_snapshot, gate_open=False,
                                         disarm_count=self._disarm_count)
            return
        values = self._run
        pulse_ms, pulse_source, daily_water_ml = self._resolve_reward_pulse()
        self._act_snapshot = _Phase3Snapshot(
            gate_open=self._gate_open(),
            params=self._current_params(),
            seed=self._current_seed(),
            levels=values.levels, liquid=values.liquid,
            reward_incorrect=values.config["reward"]["reward_incorrect"],
            reward_pulse_ms=pulse_ms,
            reward_pulse_source=pulse_source,
            daily_water_ml=daily_water_ml,
            max_topups=self._current_max_topups(),
            reward_port=self.reward_port(),
            reward_min_interval_ms=self._current_reward_min_interval_ms(),
            trial_config=self._current_trial_config(),
            cue_mapping_source=values.cue_source,
            cue_mapping_overrides=values.cue_overrides,
            stimulus=self._current_stimulus(),
            position_source=self._position_source(),
            animal=values.animal,
            session_id=self._session_id,
            session_out_dir=self._session_out_dir,
            session_t0=self._session_t0,
            paused=self._paused,
            session_cap=self._current_session_cap(),
            disarm_count=self._disarm_count)

    def _on_enable_write(self, *_args) -> None:
        try:
            armed = bool(self._enable_var.get())
        except tk.TclError:
            return
        if self._refusing_arm:
            return                          # our own untick below; never armed
        if armed and self._quit_pending:
            self._refuse_arm("Quit paused. Confirm silence and retry Quit before training.")
            return
        if armed and self._closing:
            self._refuse_arm("Stop incomplete. Finish Stop before arming again.")
            return
        if armed and self._sealed and self._cue_off_pending:
            # The stopped run still belongs to Tk. Don't hand it back to
            # frame-driven retries: tracking may be off indefinitely.
            if not self._cue_off():
                self._refuse_arm("CUE_OFF not sent. Check sound and the broker "
                                 "connection before arming again.")
                return
        if not armed:
            self._disarm_count += 1
            if not self._session_id:
                self._end_run_values()
            self._publish_snapshot()
        elif not self._was_armed:
            if self._run is None:
                self._refresh_preview()
                if self._shared or not self._next:
                    self._refuse_arm("Finish the shared edit" if self._shared else self._problem)
                    return
                shown = self._preview.current
                plan = shown.proposed
                try:
                    data = self._roster_path.read_bytes()
                    if sha256(data).hexdigest() != plan.roster_sha256:
                        raise ValueError("Roster changed. Review the preview again.")
                    self._animal_registry = animals.AnimalRegistry(
                        animals.normalize_records(json.loads(data)["animals"]))
                    use_prepared_calibration(dict(plan.inputs)["reward_calibration.csv"])
                except (OSError, ValueError) as exc:
                    self._refuse_arm(str(exc))
                    return
                self._prepared, self._run = shown, self._next
            problem = self._stimulus_block()
            if problem:
                self._refuse_arm(problem)
                return
            self._publish_snapshot()
            if not self._session_id:
                self._allow_new_run()
        self._was_armed = armed
        self._sync_settings_locks()

    def _end_run_values(self):
        self._run = self._prepared = None

    def _refuse_arm(self, text):
        self._refusing_arm = True
        try:
            self._enable_var.set(False)
        finally:
            self._refusing_arm = False
        if not self._session_id:
            self._end_run_values()
        self._was_armed = False
        self._publish_snapshot()
        messagebox.showerror(f"Arm {PHASE3_TASK_NAME}", text)

    def files_changed_since_arm(self):
        if not self._prepared:
            return []
        plan = self._prepared.proposed
        paths = self._paths()
        changed = []
        for name, data in (*plan.inputs, ("animals.json", None)):
            try:
                current = paths[name].read_bytes()
                if name == "animals.json":
                    if sha256(current).hexdigest() == plan.roster_sha256:
                        continue
                elif current == data:
                    continue
            except OSError:
                pass
            changed.append(name)
        return changed

    def armed_animal(self) -> Optional[str]:
        """The animal id of the run Start would take over (its trial file's
        ``animal=``), or None when Arm is unticked or no run exists yet.

        Gate open or closed does not matter: Start re-points the existing run
        at the new session either way, and a gate that opens afterwards
        resumes it (``_is_session_reopen``). Read from the published snapshot,
        so it is safe on the Tk thread. Session Start refuses a different rat
        (docs/decisions/0261)."""
        state = self._state
        if state is None or not self.is_armed():
            return None
        return state.animal

    def rearm_pending(self) -> bool:
        """True when the operator unticked Arm since the current run was armed
        and has ticked it again, but the fresh run has not begun - it begins on
        the next frame with the gate open (Free Roam + tracking). Session Start
        refuses meanwhile, so the recording never takes over the previous run
        and its session-limit state (docs/decisions/0262). Safe on the Tk
        thread: two ints compared, one written by each thread."""
        return (self.is_armed() and self._log is not None
                and self._disarm_count != self._armed_disarm_count)

    def armed_registry(self):
        """The animal registry this tab resolves the cue mapping and reward
        from, read at the last arm. Session Start uses it to check the typed id,
        so both agree on the roster (ADR-0248)."""
        return self._animal_registry

    # ---------------------------------------------------- task interface
    # The rest of what the Session panel asks a task tab
    # (task_interface.SessionTask, docs/decisions/0265). Tk thread.
    mode = MODE_PHASE3

    def start_checks(self) -> StartChecks:
        return StartChecks(files_changed=self.files_changed_since_arm(),
                           rearm_pending=bool(self.rearm_pending()),
                           prepared=self._prepared if self.is_armed() else None,
                           reward_sized_for=self._run.animal if self._run and self.is_armed() else None)

    def preview_matches(self, shown) -> bool:
        return (self._prepared is shown and not self._stimulus_block()
                and self._preview.matches_start(
                    shown, self._selection_now(), {2: self._liquid_var.get()}))

    def withdraw_permission(self, cutoff: dict) -> None:
        self._stop_silenced_iso = None
        super().withdraw_permission(cutoff)
        # Silence before the serial/behavior drains or a potentially stalled
        # worker. Only the worker owns the trial log until finish_pending.
        self._request_stop_silence()

    def _request_stop_silence(self) -> None:
        if self._stop_silenced_iso is None and self._send_cmd("CUE_OFF"):
            self._stop_silenced_iso = _now_iso()

    def finish_pending(self) -> bool:
        if not super().finish_pending():
            self._request_stop_silence()
            return False
        # The worker has released the log. Record the earlier success or
        # retry a failed send, independently of widget updates or on_stop.
        had_cue = self._active_cue is not None
        if self._gate_was_open or had_cue or self._cue_off_pending:
            if self._cue_off_pending:
                changed = self._retry_cue_off()
            else:
                changed = self._cue_off(log_stop=had_cue) and had_cue
            if changed:
                self._write_log()
            self._send_cmd("CUE,BEAM")
        self._gate_was_open = False
        # Start's rebind can be dropped when the frame queue is full. A
        # short recording may have no subsequent frame to recover it.
        if self._log is not None and self._log_path is None and self._session_id:
            self._rebind_session_output(self._act_snapshot)
        return True

    def on_stop(self) -> Optional[str]:
        """Disarm and freeze the results after the worker hands back the run."""
        self._enable_var.set(False)
        self._paused = False
        self._well = None
        self._pending_cue_ack_index = self._pending_return_cue_ack_index = None
        self._pending_reward_ack_index = None
        self._publish_state(armed=False)
        if self._state is not None:
            self._state = replace(self._state, finished=True, cap_reached=None)
        self._status_text = self._write_warn() + "Phase 3 stopped - final results"
        if self._cue_off_pending:
            self._cue_off_pending = (self._cue_off_pending[0], False)
            return "CUE_OFF not sent - check sound and broker connection"
        return "Phase 3 stopped"

    def after_stop(self) -> None:
        """Release writers and prepare fresh defaults before the next click."""
        self.set_session_context()
        self._end_run_values()
        self._closing = False
        self._reset_draft()

    def stream_paths(self) -> dict:
        return collect_parts(MODE_PHASE3, [
            ("phase3_task", self.current_log_path),
            ("phase3_excursions", self.current_excursion_path)],
            keep_failed=True)

    def manifest_provenance(self):
        parts = [("cue_mapping", self.resolved_cue_mapping),
                 ("session_cap", self.resolved_session_cap),
                 ("reward_policy", self.resolved_reward_policy)]
        if self._prepared and self._prepared.proposed.selection.phase:
            parts.append(("cued_preset", self.resolved_cued_preset))
        return collect_parts(MODE_PHASE3, parts)

    def resolved_cued_preset(self) -> Optional[dict]:
        if not self._prepared or not self._prepared.proposed.selection.phase:
            return None
        plan = self._prepared.proposed
        return dict(name=plan.selection.phase, file=PRESETS_STAMP,
                    sha256=sha256(dict(plan.inputs)[PRESETS_STAMP]).hexdigest())

    def config_copy(self):
        # The v3 writer takes the original bytes through StartChecks.
        return None

    def config_files(self):
        return {}

    def stage_label(self):
        return PHASE3_TASK_NAME

    def current_trial_index(self) -> Optional[int]:
        snap = self.published_state()
        return snap.current_index if snap is not None and not snap.finished else None

    def limit_reached(self) -> Optional[dict]:
        return self.cap_reached()

    def pre_start_rewards(self) -> list:
        return []

    def _session_cap_block(self) -> dict:
        """The summary's ``session_cap`` block: the armed cap plus the limit
        that fired, or None when the operator stopped first (ADR-0190)."""
        block = dict(self.resolved_session_cap())
        block["reached"] = self.cap_reached()
        return block

    def summary_inputs(self, ctx) -> dict:
        parts = collect_parts(MODE_PHASE3, [
            ("snapshot", self.published_state),
            ("session_cap", self._session_cap_block),
            ("water_target", self.water_target),
            ("restart_water", self.restart_water),
            ("reward_port", self.reward_port)], keep_failed=True)
        port = parts["reward_port"]
        return task_summary.phase3_summary_kwargs(
            snapshot=parts["snapshot"], t0_iso=ctx.t0_iso,
            locomotor=ctx.locomotor(),
            params=task_summary.task_params_from_bundle(ctx.session_dir, current=True),
            reward_port=task_summary.CENTER_PORT if port is None else port,
            session_cap=parts["session_cap"],
            water_target=parts["water_target"],
            restart_water=parts["restart_water"])

    def _current_reward_min_interval_ms(self) -> int:
        return reward_min_interval_ms(self._effective_config())

    def _current_session_cap(self) -> SessionCapConfig:
        """The prepared limit, fixed at Arm (ADR-0294)."""
        return self._shown_values().session_cap

    def _current_animal(self) -> str:
        """Current animal id from the Task tab's shared field (docs/decisions/
        0053); "" when no provider is wired."""
        if self._animal_id is None:
            return ""
        try:
            return self._animal_id().strip()
        except Exception:
            return ""


    def _resolve_cue_mapping(self):
        """Prepared cue side, its source and whether it overrides the procedure."""
        values = self._shown_values()
        return (values.config["sequence"]["high_tone_is_left"], values.cue_source,
                values.cue_overrides)

    def resolved_cue_mapping(self) -> dict:
        """The resolved cue->side mapping + its source, for the session manifest's
        provenance block (ADR-0186/0180). Read on the Tk thread at Session Start."""
        value, source, _overrides = self._resolve_cue_mapping()
        return {"high_tone_is_left": value, "source": source}

    def resolved_session_cap(self) -> dict:
        """The session cap the run is armed under (docs/decisions/0190), for the
        manifest provenance + summary: ``{enabled, max_trials, max_minutes}``.
        Read on the Tk thread at Start / Stop."""
        cap = self._current_session_cap()
        return {"enabled": bool(cap.enabled), "max_trials": int(cap.max_trials),
                "max_minutes": float(cap.max_minutes)}

    def _resolve_reward_pulse(self):
        values = self._shown_values()
        return values.config["reward"]["pulse_ms"], "reward_calibration.csv", values.daily_water_ml

    def reward_port(self) -> int:
        return self._effective_config()["reward"]["port"]

    def resolved_reward_policy(self):
        ms, source, daily = self._resolve_reward_pulse()
        return dict(pulse_ms=ms, source=source, daily_water_ml=daily,
                    reward_ul=self._effective_config()["reward"]["reward_ul"])

    def settings_used(self):
        if self._prepared:
            return dict(settings_from="plan", settings=self._prepared.proposed.values()["settings"])
        return None

    def water_target(self) -> Optional[dict]:
        """Earned task water (this run's prime + top-up pulses since arm, plus
        any runs a Restart ended in this recording; docs/decisions/0262) vs the
        current animal's daily target (docs/decisions/0191), or None when it has
        no recorded target. Read on the Tk thread at Stop for the summary, not
        from the last snapshot. While armed the target is the one kept with
        the reward at the tick of Arm, so it belongs to the rat the reward was
        sized for; Start refuses a box that names another rat
        (docs/decisions/0270)."""
        _ms, _source, daily = self._resolve_reward_pulse()
        return session_cap.water_target_summary(
            daily, self._recording_water_ul(self._session_id))

    # -------------------------------------------------- progress visualization
    def ribbon_state(self):
        """Preview never becomes live scoring or final-session evidence."""
        if self._run and self._state and not self._state.finished and not self.rearm_pending():
            return self._state
        if self._next and not self._shared:
            return self._token.schedule.state
        return None

    def _refresh_progress(self) -> None:
        """Redraw the ribbon + planned-trial list from the published snapshot.

        Uses the preview or the published running state (ADR-0294), never the
        actuation thread's live table. Rebuilds only when the table changed (a cheap change
        signature), so a steady session doesn't churn widgets every 100 ms
        (docs/decisions/0051)."""
        state = self.ribbon_state()
        sig = progress_signature(state)
        if sig == self._progress_sig:
            return
        self._progress_sig = sig
        self._ribbon.render(state)
        self._rebuild_sequence(state)

    def _rebuild_sequence(self, state: Optional[Phase3StateSnapshot]) -> None:
        lb = self._seq_list
        lb.delete(0, tk.END)
        if state is None or state.total == 0:
            lb.insert(tk.END, "  (not armed)")
            return
        current = max(0, min(state.current_index, state.total - 1))
        for row in state.rows:
            lb.insert(tk.END, self._seq_line(row, current, state.return_enabled,
                                             state.stimulus))
        if 0 <= current < lb.size():
            lb.itemconfig(current, background=_CELL_CURRENT_BG)
            lb.see(current)                  # keep the current trial in view

    @staticmethod
    def _seq_line(row, current: int, return_enabled: bool = True,
                  stimulus: Optional[CueStimulus] = None) -> str:
        """One monospace planned-trial row for the scrollable list. ``row`` is a
        phase3_log.Phase3RowView; ``correct_arm`` is the arm the choice cue maps
        to (identity checked in test_phase3_ribbon). The return-cue segment is
        dropped when ``return_enabled`` is False (nothing is actually cued). An
        AM-noise ``stimulus`` shows FAST/SLOW for HIGH/LOW (docs/decisions/0222)."""
        st = stimulus if stimulus is not None else CueStimulus()
        mark = ">" if (row.trial - 1) == current else " "
        arm = _ARM_SHORT.get(row.correct_arm, "?")
        if row.outcome == ABANDONED:
            result = "skipped"
        elif row.outcome == UNCUED:
            result = "uncued"
        elif row.outcome is not None:
            chosen = _ARM_SHORT.get(row.chosen_arm, "?")
            result = f"chose {chosen} {'OK' if row.outcome == CORRECT else 'X'}"
        else:
            result = ""
        # Tag an unrewarded probe trial (probe_blocks.py); probes are inserted at
        # runtime, so they only appear once committed (docs/decisions/0115-probe).
        tag = " PROBE" if row.probe == "1" else ""
        if return_enabled:
            left = cue_command.letter_cue_label(row.return_cue_left, st)
            right = cue_command.letter_cue_label(row.return_cue_right, st)
            ret = f"ret L:{left} R:{right}"
        else:
            ret = ""
        choice = cue_command.short_cue_label(row.choice_cue, st)
        return (f"{mark}{row.trial:>4}  {choice:<4}->{arm}  "
                f"{ret}{tag}   {result}")
