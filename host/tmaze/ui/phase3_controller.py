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

import copy
import json
import math
import os
import random
import time
import tkinter as tk
from dataclasses import dataclass, field, replace
from datetime import datetime
from tkinter import messagebox, ttk
from typing import Callable, Optional, Tuple

from tmaze.core import protocol
from tmaze.core import cue_calibration
from tmaze.core import cue_command
from tmaze.core.cue_command import CueStimulus
from tmaze.core.records import animals, changed_since, stamp_files
from tmaze.core.timeutil import now_iso, receipt_iso
from tmaze.core.cue_gate import CHOICE, RETURN, CueGate, CueParams
from tmaze.core.phase3.alternation import AlternationBlockConfig
from tmaze.core.phase3.debias import DebiasBlockConfig
from tmaze.core import config_problems
from tmaze.core import runtime_errors
from tmaze.core.phase3.phase3_config import (
    DEFAULT_MAX_TOPUPS, LIVE_APPLIED_KEYS, PROBE_ENABLED_KEY, config_changes,
    config_from_bytes, default_config, default_reward_ul, resolve_seed,
    reward_max_topups, reward_min_interval_ms, save_phase3_config,
    to_cue_params, to_cue_stimulus, to_session_cap_config, to_trial_config,
    validate_phase3_config)
from tmaze.core.phase3.settings_source import (
    NO_SIDE_TEXT, SIDE_KEY, UsedSettings, defaults_to_save, files_settings,
    format_probe_windows, parse_probe_windows, tab_arm_problem, tab_settings,
    tab_values_from)
from tmaze.core.phase3 import cued_presets
from tmaze.core.reward import reward_dispatcher
from tmaze.core.reward.reward_dispatcher import DEFAULT_GLOBAL_MIN_INTERVAL_MS
from tmaze.core.phase3.probe_blocks import probe_start_trials
from tmaze.core.phase3 import session_cap
from tmaze.core.phase3.session_cap import SessionCapConfig
from tmaze.core.phase3.trial_sequence import (
    GEN_BALANCED, GEN_DEBIAS_BLOCKS, GEN_INTERVENTION_BLOCKS)
from tmaze.core.phase3.excursion_log import (
    ExcursionLog, OUTCOME_SCORED, classify as classify_excursion)
from tmaze.core.phase3.phase3_log import Phase3Log, Phase3StateSnapshot
from tmaze.core.session import task_summary
from tmaze.core.session import session_start
from tmaze.core.session import settings_switch
from tmaze.core.session import settings_used as settings_used_record
from tmaze.core.session.session_log import clock_snapshot
from tmaze.core.session.session_meta import MODE_PHASE3
from tmaze.core.session.task_interface import StartChecks, collect_parts
from tmaze.core.session.session_notes import (
    AUTO_ALT_END, AUTO_ALT_START, AUTO_BACK, AUTO_CAP_REACHED, AUTO_CONFIG_EDIT,
    AUTO_DEBIAS_END,
    AUTO_DEBIAS_START, AUTO_FIRMWARE_RESET, AUTO_PROBE_DISABLED,
    AUTO_PROBE_ENABLED, AUTO_PROBE_END, AUTO_PROBE_START, AUTO_REPEAT,
    AUTO_RESUME, AUTO_SEND_FAILED, AUTO_SKIP, AUTO_UNCUED)
from tmaze.core import task_gate
from tmaze.core.phase3.phase3_task import (
    ABANDONED, CORRECT, INCORRECT, UNCUED, Phase3Config, Phase3Task)
from tmaze.core.reward.reward_dispenser import WellDispenser
from tmaze.core.reward import arm_inputs
from tmaze.core.reward.reward_calibration import liquid_label, normalize_liquid
from tmaze.core.reward.reward_volume import (
    DEFAULT_REWARD_LIQUID, cannot_size_text, format_volume, reward_volume_ul,
    width_for_volume)
from tmaze.core.rig_config import load_rig_config
from tmaze.paths import host_dir
from tmaze.ui import settings_switch_view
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
SEED_MASK = 0xFFFFFFFF          # normalise a pinned seed to a stable 32-bit range
                                # (the sequence PRNG accepts any int; see ADR-0140)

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

# Versioned config file for the config-driven Phase 3 reward/cue/sequence params
# (FW-0024, ADR-0070); absent -> built-in defaults. Same host/ location + pattern
# as rules.json (docs/decisions/0031).
PHASE3_PATH = os.path.join(str(host_dir()), "phase3.json")

# How this tab is named in the shared "settings file blocks arming" wording
# (core/config_problems.py, docs/decisions/0267). The button reads "Reload
# phase3.json"; the message keeps its earlier "Reload" so Phase 3's text is
# unchanged.
PHASE3_TASK_NAME = "Phase 3"
PHASE3_RELOAD_LABEL = "Reload"

# The name the presets file's stamp is kept under; Start's "changed since
# arm" refusal shows it (docs/decisions/0275).
PRESETS_STAMP = cued_presets.PRESETS_FILE_NAME

# The cue-type buttons' labels, also used by the "set by preset" badge.
_STIM_TEXT = {cue_command.STIM_TONE: "Tone",
              cue_command.STIM_AM_NOISE: "AM noise"}

# The two positions of the "Settings from" switch (docs/decisions/0278,
# 0279), the reward box's two units, and the side buttons' values ("" = no
# side picked, a blank roster side under Tab).
FROM_FILES = settings_used_record.SETTINGS_FROM_FILES
FROM_TAB = settings_used_record.SETTINGS_FROM_TAB
REWARD_BY_UL = "ul"
REWARD_BY_MS = "ms"
SIDE_LEFT = "left"
SIDE_RIGHT = "right"
_SIDE_VALUE = {SIDE_LEFT: True, SIDE_RIGHT: False}
# The reward sources whose width was sized from a volume, so the reward box
# shows the volume (docs/decisions/0191, 0279).
_VOLUME_SOURCES = (session_cap.SOURCE_REWARD_UL, session_cap.SOURCE_DAILY_WATER,
                   session_cap.SOURCE_CONFIG_UL, session_cap.SOURCE_TAB_UL)

# A mid-session edit of a Phase 3 tab field is noted once it has stayed the
# same this long, so typing "150" leaves one note, not three
# (docs/decisions/0243).
CONFIG_EDIT_SETTLE_S = 2.0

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


@dataclass(frozen=True)
class _RewardSizing:
    """The reward for one rat, as sized now or kept from the last arm
    (docs/decisions/0191, 0270). ``source`` "config" = a width in ms
    (phase3.json's, or the tab's Pulse box under Tab). ``animal`` is the
    Animal ID box it was sized for. ``refusal`` is the operator text when a
    volume cannot be sized; ``pulse_ms`` is then phase3.json's width, never
    armed. ``volume_ul`` is the volume the width was sized from, whatever
    its source (None for a width in ms)."""
    pulse_ms: int
    source: str
    daily_water_ml: Optional[float]
    reward_ul: Optional[float]
    liquid: str
    animal: str
    refusal: Optional[str] = None
    volume_ul: Optional[float] = None


@dataclass(frozen=True)
class _ArmedPreset:
    """The cued preset applied at the last tick of Arm (docs/decisions/0275):
    its name, its block from the presets file, the file and its SHA-256 as
    read at that arm. Kept for the run, so a Reload or a paused recording
    cannot put the rat back on phase3.json's values."""
    name: str
    preset: dict
    path: str
    sha256: Optional[str]

    def sets(self, key: str) -> bool:
        return key in cued_presets.preset_values(self.preset)


@dataclass(frozen=True)
class _RunValues:
    """Every Phase 3 value one run uses, from one position of "Settings
    from" (docs/decisions/0278, 0279). Taken at a fresh tick of Arm outside
    a recording and kept until the run ends, so a Restart or a re-tick in
    the recording runs on the same values. Unarmed, the same is worked out
    at each poll as what the next Arm would use. ``problem`` is why Arm
    would refuse these values ("" when it would not)."""
    used: UsedSettings
    sizing: _RewardSizing
    params: CueParams
    trial_config: TrialConfig
    stimulus: CueStimulus
    session_cap: SessionCapConfig
    max_topups: int
    reward_incorrect: bool
    seed: int
    cue_source: str
    cue_overrides: bool
    problem: str = ""

    @property
    def settings_from(self) -> str:
        return self.used.settings_from

    @property
    def high_tone_is_left(self) -> bool:
        return bool(self.used.config["sequence"].get("high_tone_is_left"))


def _with_probe_on(config: dict, probe_on: bool) -> dict:
    """A copy of ``config`` whose ``sequence.probe_blocks.enabled`` is the
    "Probe this session" tick (docs/decisions/0276); ``config`` is not
    modified."""
    seq = dict(config.get("sequence") or {})
    seq["probe_blocks"] = {**(seq.get("probe_blocks") or {}),
                           "enabled": bool(probe_on)}
    return {**config, "sequence": seq}


@dataclass(frozen=True)
class _Phase3Snapshot:
    """Atomic, immutable Tk->thread hand-off (read whole by the actuation thread).

    ``gate_open`` folds armed + firmware-mode + tracking readiness; the rest are
    the tunables the thread needs so it never touches Tk state.
    """
    gate_open: bool = False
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
                 animal_registry=None, animals_path: Optional[str] = None,
                 presets_path: Optional[str] = None):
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
        # Canonical animal registry, for the per-animal cue->side mapping (schema
        # v3, ADR-0186). Loaded lazily+cached on first resolve (best-effort: an
        # absent resources repo yields an empty registry, so the rig falls back to
        # phase3.json). A test may inject one; None means "load the real one".
        self._animal_registry = animal_registry
        # The roster and the reward calibration are re-read each time the Arm
        # box is ticked, and stamped, so Start can refuse a run whose files
        # changed after the trial header was sized from them (ADR-0248). An
        # injected registry is never replaced. ``animals_path`` None = the
        # resources repo's animals.json.
        self._registry_injected = animal_registry is not None
        self._animals_path = animals_path
        self._arm_stamps: dict = {}
        self._was_armed = False
        # The reward sized when Arm was last ticked, kept until it is unticked
        # (docs/decisions/0270); None while unarmed.
        self._armed_reward: Optional[_RewardSizing] = None
        # Per-rat cued presets (docs/decisions/0274, 0275). The presets file is
        # read with the roster when Arm is ticked; the rat's preset is applied
        # then and kept for the run (until the next tick, an untick outside a
        # recording, or the session's end). ``presets_path`` None = the
        # code repo's host/phase3_presets.json.
        self._presets_path = presets_path or cued_presets.default_presets_path()
        self._preset_file: Optional[cued_presets.PresetFile] = None
        self._preset_stamp = None
        self._armed_preset: Optional[_ArmedPreset] = None
        # A preset rat armed under "Settings from: Tab": its preset is not
        # used, but the bundle still names it (with "used": false) and keeps
        # the presets file (owner, docs/decisions/0279).
        self._unused_preset: Optional[_ArmedPreset] = None
        # The preview of the next arm's preset, worked out again when the
        # Animal ID or either file changes (owner, docs/decisions/0275):
        # (what it depends on, text, cue-type badge, the preset as an
        # _ArmedPreset or None, its name or "").
        self._preset_preview: Optional[tuple] = None
        # Every value of the run, taken at a fresh tick of Arm and kept for
        # the whole recording (owner, docs/decisions/0279); None while no
        # run holds them. Same lifetime as ``_armed_probe_on``.
        self._run: Optional[_RunValues] = None
        # What the next Arm would use, worked out once per Tk poll (None
        # outside a poll, so a direct call always reads the boxes as they
        # are).
        self._next_cache: Optional[_RunValues] = None
        self._in_poll = False
        # What the boxes last showed under Files, so the poll only rewrites
        # them when the Files values change.
        self._boxes_shown: Optional[tuple] = None
        # The "Probe this session" tick decides the probe for every rat
        # (owner, docs/decisions/0276). Its value is taken at a fresh arm and
        # kept for the run (a resume or a Restart in the recording keeps it);
        # None while no run holds one. The tick goes back to the rat's default,
        # and the switch to Files, when the Animal ID changes or a session
        # stops, once nothing locks them.
        self._armed_probe_on: Optional[bool] = None
        self._switch_reset = settings_switch.SwitchReset()
        # Set at arm when animals.json / reward_calibration.csv is unreadable.
        self._roster_error = ""
        self._calib_error = ""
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

        # Config-driven reward/cue/sequence params from host/phase3.json (FW-0024,
        # ADR-0070): loaded once here to seed the tab, re-loadable via the Reload
        # button, and persisted (reward + cue) by the Save button. A malformed or
        # mistyped file shows built-in defaults in the tab but blocks arming until
        # it is fixed and reloaded (docs/decisions/0243).
        self._config_path = PHASE3_PATH
        self._config = default_config()
        self._config_error = ""
        # True while a bad Reload during an arm left the last good config in
        # place (docs/decisions/0243).
        self._config_kept = False
        # phase3.json's bytes as last loaded or saved: the bundle's copy
        # (docs/decisions/0277). None while no good file is loaded.
        self._config_bytes: Optional[bytes] = None
        # Mid-session edit watcher (docs/decisions/0243): the tab's config as it
        # was at Start (None outside a session), and the change waiting to settle.
        self._edit_baseline: Optional[dict] = None
        self._edit_pending: Optional[tuple] = None
        self._refusing_arm = False
        # Disk-write failures we could not persist (slot -> failing file name). A
        # failed atomic write of the trial CSV or the excursion log means data is
        # NOT on disk; rather than swallow it (the old silent `except OSError:
        # pass`), record it per-file and surface it loudly in the status line so
        # the operator notices, and clear a slot once its next write succeeds
        # (docs/decisions/0121). Actuation-thread-only, like the log itself.
        self._write_errors: dict = {}
        self._load_config()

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

    def release_for_switch(self) -> bool:
        """Close pre-Start work without treating a switch as a recorded Stop."""
        if not self.prepare_shutdown(switching=True):
            return False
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
        if session_id:
            self._start_edit_watch()
        else:
            self._edit_baseline = None
            self._edit_pending = None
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
        (docs/decisions/0050; mirrors         the _snapshot hand-off, ADR-0043)."""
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

    def toggle_probe_armed(self) -> None:
        """Operator: flip probes on<->off mid-session (docs/decisions/0137). The
        control-bar button is a persistent On/Off toggle live whenever probes were
        built for the run. The flip is resolved on the actuation thread from the
        controller's current armed state, so it stays correct regardless of the
        published snapshot's age."""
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
            base = f"phase3_{protocol.sanitize_animal_id(snap.session_id)}"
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
                              noise_gain_pct=cue_calibration.noise_gain_pct(),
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
            f"phase3_{protocol.sanitize_animal_id(snap.session_id)}.csv")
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

    def _resolve_cue_calibration(self) -> dict:
        """The tones AS PLAYED this run: commanded Hz + gain % for the HIGH and LOW
        tones, resolved from cue_calibration.json (P3, docs/decisions/0182). Sent
        into the trial-log header so the file records the played tones, not just
        the raw calibration snapshot. Falls back to identity/full-volume for an
        un-calibrated tone (the module's own defaults)."""
        cfg = self._seq.cfg
        high_hz, low_hz = cfg.high_tone_hz, cfg.low_tone_hz
        return {
            "high_cmd_hz": cue_calibration.commanded_hz_for(high_hz),
            "high_gain_pct": cue_calibration.gain_pct_for(high_hz),
            "low_cmd_hz": cue_calibration.commanded_hz_for(low_hz),
            "low_gain_pct": cue_calibration.gain_pct_for(low_hz),
        }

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
        if snap.cue_mapping_source in ("animals.json", "tab"):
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

    def _cue_cmd(self, kind: str, label: Optional[str],
                 freq: Optional[int]) -> Optional[str]:
        """The ``CUE_ON`` line for this run's stimulus, or None (no cue to play).

        A tone sends the frequency-corrected command so the speaker EMITS the
        target, with the volume balance keyed to the TARGET freq (ADR-0148 extends
        0125); an AM-noise run sends the label's modulation rate at the shared
        noise level (docs/decisions/0222)."""
        if freq is None:
            return None
        return cue_command.cue_on_command(
            kind, label, self._stimulus,
            tone_commanded_hz=cue_calibration.commanded_hz_for(freq),
            tone_gain_pct=cue_calibration.gain_pct_for(freq),
            noise_gain_pct=cue_calibration.noise_gain_pct())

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
                fire.ms, port=fire.port, liquid=self._reward_liquid())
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

    def _config_unusable(self) -> bool:
        """phase3.json could not be used and no good config is kept in its
        place (docs/decisions/0243)."""
        return bool(self._config_error) and not self._config_kept

    def _gate_block(self) -> Optional[str]:
        """Why the task may not run now, or None when it may: the one list
        behind both the yes/no and the status text, in the order the status
        line names them (docs/decisions/0265)."""
        if not self._enable_var.get():
            return "not armed"
        if self._config_unusable():
            return "phase3.json could not be used - fix it and press Reload"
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
        """The config the run uses (or the next Arm would use), in
        phase3.json's layout: under Files phase3.json with the rat's preset,
        roster reward and side and the probe tick; under Tab the tab's
        boxes (docs/decisions/0278, 0279). Not to be written back."""
        return self._shown_values().used.config

    # ------------------------------------------ "Settings from" + run values
    def _settings_from(self) -> str:
        """The switch as it stands: "files" or "tab" (docs/decisions/0279)."""
        return settings_switch_view.read_position(
            getattr(self, "_settings_from_var", None))

    def _shown_settings_from(self) -> str:
        """The position the run was armed under while a run holds its
        values, else the switch."""
        return self._run.settings_from if self._run is not None \
            else self._settings_from()

    def _shown_values(self) -> _RunValues:
        """The run's values while a run holds them (from a fresh tick of Arm
        until the run ends; owner, docs/decisions/0279), else what the next
        Arm would use now."""
        if self._run is not None:
            return self._run
        return self._next_values()

    def _next_values(self) -> _RunValues:
        """What a fresh tick of Arm would use now, under the switch's
        position. Worked out once per Tk poll."""
        if self._next_cache is not None:
            return self._next_cache
        values = self._build_values(self._settings_from(),
                                    self._next_preset())
        if self._in_poll:
            self._next_cache = values
        return values

    def _next_preset(self) -> Optional["_ArmedPreset"]:
        """The rat's preset as the next Arm would apply it: the previewed
        one (None when the rat has none or it would be refused; Arm reads
        and checks it again)."""
        return self._preset_preview_now()[3]

    def _build_values(self, mode: str,
                      preset: Optional["_ArmedPreset"]) -> _RunValues:
        """The run values for ``mode``. A Tab box the rig cannot read (e.g.
        a blank Pulse box) gives the Files values with that problem, so the
        tab still shows something and Arm refuses."""
        if mode == FROM_TAB:
            try:
                return self._tab_values()
            except ValueError as e:
                files = self._files_values(preset)
                return replace(files, problem=(
                    f"The Phase 3 tab holds a value the rig cannot use: {e}. "
                    "Correct it on the Phase 3 tab, or switch Settings from "
                    "back to Files."))
        return self._files_values(preset)

    def _files_values(self, preset: Optional["_ArmedPreset"]) -> _RunValues:
        """The run values under Files: phase3.json, the rat's preset, its
        roster reward (sized now) and side, and the probe tick
        (docs/decisions/0278)."""
        sizing = self._size_reward(preset)
        side, cue_source, overrides = self._roster_cue_mapping()
        sized = sizing.refusal is None
        used = files_settings(
            self._config, probe_on=self._probe_on(),
            preset_name=preset.name if preset is not None else "",
            preset=preset.preset if preset is not None else None,
            pulse_ms=sizing.pulse_ms if sized else None,
            pulse_source=(sizing.source if sized
                          else session_cap.SOURCE_CONFIG),
            roster_high_tone_is_left=(side if cue_source == "animals.json"
                                      else None),
            reward_ul=sizing.reward_ul, daily_water_ml=sizing.daily_water_ml)
        return self._values_from(used, sizing, cue_source, overrides,
                                 sizing.refusal or "", strict=False)

    def _tab_values(self) -> _RunValues:
        """The run values under Tab: every box on the tab, the probe tick,
        and phase3.json for what has no box; no preset and no roster cells
        (owner, docs/decisions/0278). A microlitre reward is turned into a
        width through the reward calibration. Raises ``ValueError`` when a
        box cannot be read."""
        values = self._tab_box_values()
        port = self.reward_port()
        liquid = normalize_liquid(self._reward_liquid())
        reward_ul, width, refusal = None, None, None
        if self._reward_by() == REWARD_BY_UL:
            reward_ul = self._number(self._reward_ul_var, "Reward (uL)")
            if reward_ul > 0:
                width = width_for_volume(reward_ul, port=port, liquid=liquid)
                refusal = cannot_size_text(width, reward_ul, port, liquid,
                                           "reward typed on the Phase 3 tab")
                if width.pulse_ms is not None and not refusal:
                    values["reward.pulse_ms"] = int(width.pulse_ms)
        used = tab_settings(self._config, tab_values=values,
                            probe_on=self._probe_on(), reward_ul=reward_ul)
        problem = tab_arm_problem(
            used.config, tone_gains=cue_calibration.tone_gains(),
            firmware_proto=self._fw_proto, reward_width=width, port=port,
            liquid=liquid)
        sizing = _RewardSizing(
            int(used.config["reward"]["pulse_ms"]),
            (session_cap.SOURCE_TAB_UL if reward_ul is not None
             else session_cap.SOURCE_CONFIG),
            None, reward_ul, liquid, self._current_animal(),
            refusal=refusal, volume_ul=reward_ul)
        return self._values_from(used, sizing, "tab", False, problem,
                                 strict=True)

    def _values_from(self, used: UsedSettings, sizing: _RewardSizing,
                     cue_source: str, cue_overrides: bool, problem: str, *,
                     strict: bool) -> _RunValues:
        """Turn ``used`` into the values the actuation thread runs with. A
        value that cannot be turned into its setting raises ``ValueError``
        when ``strict`` (the Tab boxes), else falls back to the built-in
        default (phase3.json and the preset are checked on load and at
        arm, so the poll never crashes)."""
        cfg = used.config

        def get(build, default):
            try:
                return build(cfg)
            except (TypeError, ValueError, KeyError) as e:
                if strict:
                    raise ValueError(str(e)) from e
                return default

        return _RunValues(
            used=used, sizing=sizing,
            params=get(to_cue_params, CueParams()),
            trial_config=get(to_trial_config, TrialConfig()),
            stimulus=get(to_cue_stimulus, CueStimulus()),
            session_cap=get(to_session_cap_config, SessionCapConfig()),
            max_topups=get(reward_max_topups, DEFAULT_MAX_TOPUPS),
            reward_incorrect=bool(
                cfg.get("reward", {}).get("reward_incorrect", False)),
            seed=self._seed_box(), cue_source=cue_source,
            cue_overrides=cue_overrides, problem=problem)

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

    def _reward_by(self) -> str:
        var = getattr(self, "_reward_by_var", None)
        return REWARD_BY_UL if var is not None and var.get() == REWARD_BY_UL \
            else REWARD_BY_MS

    def _tab_box_values(self) -> dict:
        """Every Tab box's value, keyed by its phase3.json path (exactly
        ``settings_source.TAB_BOX_KEYS``). Raises ``ValueError`` naming a
        box that does not hold a number. Under the uL unit the Pulse box is
        not read: the width comes from the volume."""
        cfg = self._config
        whole, number = self._whole, self._number
        pulse = (whole(self._pulse_var, "Pulse (ms)")
                 if self._reward_by() == REWARD_BY_MS
                 else int(cfg["reward"]["pulse_ms"]))
        values = {
            "reward.pulse_ms": pulse,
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
            SIDE_KEY: _SIDE_VALUE.get(self._side_var.get()),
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

    def _boxes_editable(self) -> bool:
        """The boxes can be typed in only under Tab, and never while Phase 3
        is armed or a recording runs (owner, docs/decisions/0279)."""
        return settings_switch.boxes_editable(
            self._settings_from(), armed=bool(self._enable_var.get()),
            recording=bool(self._session_id))

    def _show_in_boxes(self, values: _RunValues, *, force: bool = False) -> None:
        """Show ``values`` (the Files values) in the boxes, so the operator
        sees what will run and "Tab" starts from it (owner,
        docs/decisions/0279). Rewrites the boxes only when the values
        changed (or with ``force``)."""
        if not hasattr(self, "_side_var"):
            return
        boxes = tab_values_from(values.used.config)
        sizing = values.sizing
        by_ul = sizing.source in _VOLUME_SOURCES and sizing.volume_ul is not None
        side_source = ("animals.json" if values.cue_source == "animals.json"
                       else "phase3.json")
        sig = (repr(sorted(boxes.items())), by_ul, sizing.volume_ul,
               side_source)
        if not force and sig == self._boxes_shown:
            return
        self._boxes_shown = sig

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

        put(self._pulse_var, boxes["reward.pulse_ms"])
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
        put(self._reward_by_var, REWARD_BY_UL if by_ul else REWARD_BY_MS)
        put(self._reward_ul_var, sizing.volume_ul if by_ul else None)

    def _start_tab_from_files(self) -> None:
        """Fill the boxes with the Files values for this rat, so a flip to
        Tab starts from what Files would run; a rat with no side in the
        roster gets no side selected, so the operator must pick one (owner,
        docs/decisions/0279)."""
        files = self._files_values(self._next_preset())
        self._show_in_boxes(files, force=True)
        if files.cue_source != "animals.json":
            self._side_var.set("")
            self._side_source_var.set("(no side in animals.json: pick one)")
        else:
            self._side_source_var.set("")

    def _on_settings_from_changed(self) -> None:
        """The switch was flipped (only possible while unarmed and no
        recording runs)."""
        self._next_cache = None
        if self._settings_from() == FROM_TAB:
            self._start_tab_from_files()
        else:
            self._boxes_shown = None
            self._show_in_boxes(self._files_values(self._next_preset()))
        self._sync_settings_locks()
        self._refresh_seq_info()

    def _probe_on(self) -> bool:
        """Whether the probe runs: the "Probe this session" tick as taken at
        arm while a run holds it, else the tick as it stands now (the next
        arm's value; docs/decisions/0276)."""
        if self._armed_probe_on is not None:
            return self._armed_probe_on
        var = getattr(self, "_probe_tick_var", None)
        if var is None:
            return False
        try:
            return bool(var.get())
        except tk.TclError:
            return False

    def _probe_tick_locked(self) -> bool:
        """The tick is fixed while Phase 3 is armed and while a recording runs:
        the bundle's record of the settings used is written at Start
        (docs/decisions/0276, 0277)."""
        return settings_switch.switch_locked(
            armed=bool(self._enable_var.get()),
            recording=bool(self._session_id))

    def _probe_default(self) -> bool:
        """The tick's default for the rat in the Animal ID box: its preset's
        probe on/off when the preset sets one, else phase3.json's (owner,
        docs/decisions/0279; was always unticked under 0276)."""
        preset = self._next_preset()
        if preset is not None:
            values = cued_presets.preset_values(preset.preset)
            if PROBE_ENABLED_KEY in values:
                return bool(values[PROBE_ENABLED_KEY])
        probe = self._config.get("sequence", {}).get("probe_blocks") or {}
        return bool(probe.get("enabled", False))

    @property
    def _probe_tick_animal(self) -> Optional[str]:
        """The Animal ID the reset last saw (None: the next ID seen resets)."""
        return self._switch_reset.animal

    @_probe_tick_animal.setter
    def _probe_tick_animal(self, animal: Optional[str]) -> None:
        self._switch_reset.animal = animal

    def _sync_probe_tick(self) -> None:
        """Tk poll: grey the tick out while it is locked, showing the run's
        value; once unlocked, if the Animal ID changed or a session stopped
        meanwhile, put the tick back to the rat's default and the switch
        back to Files, so neither carries over to the next rat (owner,
        docs/decisions/0276, 0279)."""
        var = getattr(self, "_probe_tick_var", None)
        if var is None:
            return
        self._switch_reset.see_animal(self._current_animal())
        locked = self._probe_tick_locked()
        if locked:
            if self._armed_probe_on is not None \
                    and bool(var.get()) != self._armed_probe_on:
                var.set(self._armed_probe_on)
        elif self._switch_reset.take(locked):
            self._preset_preview = None
            self._next_cache = None
            default = self._probe_default()
            if bool(var.get()) != default:
                var.set(default)
                self._preset_preview = None
            if self._settings_from() != FROM_FILES:
                self._settings_from_var.set(FROM_FILES)
            self._boxes_shown = None
            self._next_cache = None
            self._refresh_seq_info()
        state = "disabled" if locked else "normal"
        box = getattr(self, "_probe_tick_box", None)
        if box is not None and str(box.cget("state")) != state:
            box.configure(state=state)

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

    def _current_seed(self) -> int:
        """The run's seed while a run holds its values, else the box's."""
        if self._run is not None:
            return self._run.seed
        return self._seed_box()

    def _seed_box(self) -> int:
        var = getattr(self, "_seed_var", None)     # None while the tab is built
        try:
            return int(var.get()) & SEED_MASK if var is not None else 0
        except (tk.TclError, ValueError):
            return 0

    def _new_seed(self) -> None:
        """Draw a fresh random seed into the field (takes effect on next arm)."""
        self._seed_var.set(str(random.randint(1, SEED_MASK)))

    def _new_seed_after_stop(self) -> None:
        """A session ended: the next arm gets a new trial order, unless
        phase3.json pins the seed (docs/decisions/0285)."""
        if resolve_seed(self._config) is None:
            self._new_seed()

    def _current_pulse_ms(self) -> int:
        """Reward prime pulse width (ms) from the field; falls back to the default
        on a blank/malformed entry, and is floored at 1 ms."""
        try:
            return max(1, int(float(self._pulse_var.get())))
        except (tk.TclError, ValueError):
            return Phase3Config().reward_pulse_ms

    def _current_max_topups(self) -> int:
        """Max lick top-ups the run uses, or the next Arm would use."""
        return self._shown_values().max_topups

    def _box_max_topups(self) -> int:
        """Max lick top-ups from the box; 0 (no top-ups) on a blank/bad entry."""
        try:
            return max(0, int(float(self._topups_var.get())))
        except (tk.TclError, ValueError):
            return 0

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
        """The schedule the run uses, or the next Arm would use: the cue side
        from the roster (ADR-0186) or the side buttons, the generator and
        intervention blocks from phase3.json / the preset or the Tab boxes
        (docs/decisions/0279)."""
        return self._shown_values().trial_config

    # -------------------------------------------------- phase3.json config
    def _load_config(self, *, keep_on_error: bool = False) -> None:
        """(Re)load host/phase3.json into ``self._config``, validating it,
        including a check for keys the code does not know (a typo). A missing,
        malformed or mistyped file records the error in ``self._config_error``,
        which blocks arming, shows on the red warning line and is listed in
        the start-up warning, so the rig never runs a rat on defaults unseen
        (docs/decisions/0243; a missing file since 0271). The tab then shows
        the defaults, or with ``keep_on_error`` (a Reload while armed) keeps
        the last good config so the running arm carries on unchanged
        (``self._config_kept``). Pure read - the caller re-seeds the Tk vars
        (see :meth:`_apply_config_to_vars`)."""
        name = os.path.basename(self._config_path)
        try:
            # A missing file is refused here (load_phase3_config would give
            # defaults, which archived bundles rely on). The bytes read are kept
            # for the bundle's copy (docs/decisions/0277).
            with open(self._config_path, "rb") as fh:
                data = fh.read()
            cfg = config_from_bytes(data, prepare=True)
            validate_phase3_config(cfg, strict_keys=True)
            self._config = cfg
            self._config_bytes = data
            self._config_error = ""
            self._config_kept = False
            config_problems.resolve(name)
        except Exception as e:                # malformed JSON, bad value or typo
            # Keep only a config that was itself good (or already kept).
            self._config_kept = keep_on_error and (
                not self._config_error or self._config_kept)
            if not self._config_kept:
                self._config = default_config()
                self._config_bytes = None
            self._config_error = (
                f"{type(e).__name__}: {e}" if os.path.exists(self._config_path)
                else config_problems.missing_file_text(name))
            config_problems.report(
                name, self._config_path,
                config_problems.will_not_arm_note(self._config_error,
                                                  PHASE3_TASK_NAME))

    def _apply_config_to_vars(self) -> None:
        """Refill the tab from the loaded config (Reload). The seed follows
        the optional-seed policy: a pinned integer is shown; ``null`` draws a
        fresh random seed (as at launch). While no run holds its values the
        boxes show the Files values again (under Tab too, so Tab starts from
        them again; docs/decisions/0279). The probe tick is left as it is
        (owner)."""
        seed = resolve_seed(self._config)
        self._seed_var.set(str(seed) if seed is not None
                           else str(random.randint(1, SEED_MASK)))
        self._next_cache = None
        self._preset_preview = None
        if self._run is None:
            if self._settings_from() == FROM_TAB:
                self._start_tab_from_files()
            else:
                self._show_in_boxes(self._files_values(self._next_preset()),
                                    force=True)
        self._sync_debias_enabled()

    def _collect_live_config(self) -> dict:
        """A copy of the loaded config with the boxes that existed before
        WP-4M8c folded in, for the mid-session edit watcher
        (docs/decisions/0243). Save writes every box through
        ``settings_source.defaults_to_save`` instead (docs/decisions/0279).
        ``self._config`` itself is not changed. Does NOT validate or write -
        callers do that."""
        cfg = copy.deepcopy(self._config)
        try:
            conf = float(self._conf_var.get())
        except (tk.TclError, ValueError):
            conf = 0.0
        cfg["reward"]["pulse_ms"] = self._current_pulse_ms()
        cfg["reward"]["max_topups"] = self._box_max_topups()
        cfg["reward"]["reward_incorrect"] = bool(self._reward_incorrect_var.get())
        cfg["cue"]["choice_enabled"] = bool(self._choice_var.get())
        cfg["cue"]["return_enabled"] = bool(self._return_var.get())
        cfg["cue"]["require_up_stem"] = bool(self._up_stem_var.get())
        cfg["cue"]["min_confidence"] = conf
        cfg["cue"]["stimulus"] = self._stimulus_var.get()
        cfg["sequence"]["generator"] = self._gen_var.get()
        cfg["sequence"].setdefault("debias_blocks", {}).update(
            self._current_debias_dict())
        cfg["sequence"].setdefault("alternation_blocks", {}).update(
            self._current_alternation_dict())
        return cfg

    def _save_settings(self) -> None:
        """"Save to phase3 defaults": write every box on the tab, and the
        reward unit (``reward.reward_ul``, null for ms), to phase3.json
        (owner, docs/decisions/0279). Works under Files and Tab and writes
        what the boxes show, a roster reward or side included. Lists the
        defaults that would change and asks first. Never writes the roster,
        the presets file, the seed or the probe tick.

        Nothing is written while no side is selected, if a box cannot be
        read or the result fails validation, or if the file on disk could
        not be used: saving then would replace the hand-edited schedule with
        the built-in defaults shown in the tab (docs/decisions/0243)."""
        title = "Save to phase3 defaults"
        if self._probe_tick_locked():
            messagebox.showinfo(title, "Nothing saved: untick Arm (and Stop "
                                       "any recording) first.")
            return
        if self._config_error:
            messagebox.showerror(
                title,
                "phase3.json could not be used, so nothing was saved (saving now "
                "would overwrite the file with built-in defaults):\n"
                f"{self._config_error}\n\nFix the file, then press Reload.")
            return
        try:
            values = self._tab_box_values()
            reward_ul = (self._number(self._reward_ul_var, "Reward (uL)")
                         if self._reward_by() == REWARD_BY_UL else None)
            if values[SIDE_KEY] is None:
                raise ValueError(NO_SIDE_TEXT)
            cfg = defaults_to_save(self._config, tab_values=values,
                                   reward_ul=reward_ul)
            validate_phase3_config(cfg, strict_keys=True)
        except Exception as e:
            messagebox.showerror(title, f"Nothing saved:\n{e}")
            return
        changes = config_changes(self._config, cfg)
        if not changes:
            messagebox.showinfo(title, "phase3.json already holds these "
                                       "values; nothing to save.")
            return
        lines = settings_switch.change_lines(changes)
        if not messagebox.askokcancel(
                title,
                f"These phase3.json defaults will change:\n{lines}\n\n"
                "They apply to every rat whose roster and preset leave them "
                "to phase3.json, from the next Arm."):
            return
        try:
            save_phase3_config(self._config_path, cfg)
        except OSError as e:
            messagebox.showerror(title, f"{type(e).__name__}: {e}")
            return
        self._config = cfg
        try:
            with open(self._config_path, "rb") as fh:
                self._config_bytes = fh.read()
        except OSError:
            self._config_bytes = None       # the bundle then copies the disk file
        self._next_cache = None
        self._preset_preview = None
        self._boxes_shown = None
        self._refresh_seq_info()
        messagebox.showinfo(
            title, f"Saved {len(changes)} default(s) to phase3.json. They "
                   "apply from the next Arm.")

    def _reload_settings(self) -> None:
        """Re-read phase3.json from disk into the tab (Reload button), e.g. after
        hand-editing the sequence/tones. Re-seeds the reward/cue/seed vars and the
        read-only sequence readout; applies on the next arm. A file that cannot
        be used while armed leaves the running arm on its last good settings
        (the tab is not re-seeded), notes it in the session, and blocks only
        the next arm until the file is fixed and reloaded (docs/decisions/0243)."""
        self._load_config(keep_on_error=bool(self._enable_var.get()))
        if not self._config_kept:
            self._apply_config_to_vars()
        self._preset_preview = None             # previewed against the new file
        self._refresh_seq_info()
        if self._config_error:
            kept = ""
            if self._config_kept:
                kept = ("\n\nPhase 3 keeps running on the settings it had "
                        "before this Reload, but will not arm again until the "
                        "file is fixed and reloaded.")
                if self._session_id:
                    self._emit_intervention(
                        AUTO_CONFIG_EDIT,
                        f"phase3.json Reload failed ({self._config_error}); "
                        "still running on the previous settings",
                        self._intervention_trial_index(), _now_iso())
            messagebox.showerror("Reload phase3.json",
                                 f"{self._config_error}{kept}")
        else:
            messagebox.showinfo(
                "Reload phase3.json",
                "Reloaded reward/cue/sequence from phase3.json. Applies on the "
                "next arm.")

    def _refresh_seq_info(self) -> None:
        """Update the read-only summary of what the run uses (or the next Arm
        would use), with the reason Arm would refuse it, if any
        (docs/decisions/0275, 0279). Runs on every poll; the label is only
        rewritten when the text changes."""
        if not hasattr(self, "_seq_info_var"):
            return
        values = self._shown_values()
        s = values.used.config["sequence"]
        side = s.get("high_tone_is_left")
        left = "?" if side is None else ("L" if side else "R")
        seed = s.get("seed")
        seed_txt = "random each launch" if seed is None else str(seed)
        # Read-only probe-block summary (params are file-only per ADR-0070, like the
        # tones/seed; the only live control is the Rig-view abort button). A random
        # start trial is drawn in each window at arm from the seed (docs/decisions/
        # 0233; superseding the first-correct-in-window trigger of 0134). The
        # session's drawn start is shown on the next line by _refresh_probe_start.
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
        if values.problem and self._run is None:
            text += f"\n\u26a0 Arm would be refused: {values.problem}"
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
        st = self._state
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
        starts = probe_start_trials(windows, self._current_seed())
        start_txt = ", ".join(f"trial {t}" for t in starts)
        var.set(f"Probe start: {start_txt} (window {win_txt}; preview from seed){pinned}")

    def _sync_stimulus_lock(self) -> None:
        """Tk poll: under Files, label the cue-type buttons when the rat's
        cued preset sets the cue type, for the run or the next Arm
        (docs/decisions/0275). Whether the buttons can be clicked is
        :meth:`_sync_settings_locks`' job."""
        badge = ""
        if self._shown_settings_from() == FROM_FILES:
            if self._run is not None:
                p = self._armed_preset
                if p is not None and p.sets("cue.stimulus"):
                    badge = (f"set by preset '{p.name}': "
                             f"{_STIM_TEXT.get(self._current_stimulus().kind, '?')}")
            elif self._preset_preview is not None:
                badge = self._preset_preview[2]
        var = getattr(self, "_stimulus_badge_var", None)
        if var is not None and var.get() != badge:
            var.set(badge)

    def _sync_settings_locks(self) -> None:
        """Tk poll: under Files only the seed and the probe tick can be
        changed; under Tab every box. While Phase 3 is armed or a recording
        runs, nothing can: not the boxes, the switch, the seed, Save or
        Reload (owner, docs/decisions/0279). The probe tick has its own lock
        (:meth:`_sync_probe_tick`)."""
        if not hasattr(self, "_tab_widgets"):
            return
        locked = self._probe_tick_locked()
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
        by_ul = self._reward_by() == REWARD_BY_UL
        set_state(self._reward_ul_entry, editable and by_ul)
        set_state(self._pulse_spin, editable and not by_ul)
        for w in self._unlocked_widgets:
            set_state(w, not locked)
        self._sync_debias_enabled()

    def _preview_key(self, animal: str) -> tuple:
        """What the preset preview depends on: the Animal ID, when the
        presets file and the roster were last written, and the probe tick."""
        def mtime(path):
            try:
                return os.path.getmtime(path)
            except (OSError, TypeError, ValueError):
                return None
        try:
            roster = (None if self._registry_injected
                      else self._animals_path or animals.animals_json_path())
        except Exception:
            roster = None
        return animal, mtime(self._presets_path), mtime(roster), self._probe_on()

    def _preset_preview_now(self) -> tuple:
        """The preview for the Animal ID in the box, worked out again when
        the ID, the presets file, the roster or the probe tick changed:
        ``(key, text, cue-type badge, preset or None, preset name or "")``."""
        animal = self._current_animal()
        key = self._preview_key(animal)
        if self._preset_preview is None or self._preset_preview[0] != key:
            try:
                text, badge, preset, name = self._preview_preset(animal)
            except Exception as e:           # a preview never breaks the poll
                text, badge, preset, name = (
                    f"Next arm: preset preview failed ({e})", "", None, "")
            self._preset_preview = (key, text, badge, preset, name)
        return self._preset_preview

    def _preview_preset(self, animal: str) -> tuple:
        """``(text, cue-type badge, preset, name)`` previewing the preset the
        next arm would apply for ``animal`` under Files (owner,
        docs/decisions/0275); ``preset`` is None when the rat has none or it
        would be refused. Re-reads the roster (unless one was injected) and
        the presets file, without stamping them; the arm reads them again."""
        reg = (self._animal_registry if self._registry_injected
               else animals.load_registry(self._animals_path))
        name = reg.task_preset(animal) if reg is not None else ""
        if not name:
            return "Next arm: no preset (phase3.json)", "", None, ""
        presets = cued_presets.load_presets(self._presets_path)
        config = self._config
        high_left = reg.high_tone_is_left(animal)
        problem = cued_presets.preset_arm_problem(
            animal=animal, preset_name=name, presets=presets, config=config,
            high_tone_is_left=high_left, tone_gains=cue_calibration.tone_gains())
        if problem:
            return f"\u26a0 Next arm will be refused: {problem}", "", None, name
        preset = presets.presets[name]
        merged, _keys = cued_presets.apply_preset(config, preset)
        merged = _with_probe_on(merged, self._probe_on())
        stimulus = to_cue_stimulus(merged)
        side = (bool(high_left) if high_left is not None
                else bool(config["sequence"].get("high_tone_is_left", True)))
        text = (f"Next arm: preset '{name}': " + cued_presets.describe_settings(
            merged, stimulus=stimulus, high_tone_is_left=side))
        # A reward sized from daily water depends on the preset's trial limit,
        # so say what it will be before Arm (owner, docs/decisions/0275).
        daily = reg.daily_water_ml(animal)
        try:
            ul, source = session_cap.resolve_reward_ul(
                daily, reg.reward_ul(animal), to_session_cap_config(merged),
                default_ul=default_reward_ul(config))
        except ValueError:
            ul, source = None, ""
        if ul is not None and source == session_cap.SOURCE_DAILY_WATER:
            text += (f" \u00b7 reward {format_volume(ul)} (daily water "
                     f"{daily:g} mL under this limit)")
        badge = ""
        if "cue.stimulus" in cued_presets.preset_values(preset):
            badge = (f"will be set by preset '{name}': "
                     f"{_STIM_TEXT.get(stimulus.kind, '?')}")
        armed = _ArmedPreset(name=name, preset=copy.deepcopy(preset),
                             path=presets.path, sha256=None)
        return text, badge, armed, name

    def _refresh_preset_line(self) -> None:
        """Tk poll: the preset line under the cue row (docs/decisions/0275).
        While a run holds its values: the run's preset and the values it
        uses, "none", or under Tab that the preset is not used
        (docs/decisions/0279). Otherwise a preview for the Animal ID in the
        box, worked out again when the ID, the presets file or the roster
        changes."""
        var = getattr(self, "_preset_var", None)
        if var is None:
            return
        armed = bool(self._enable_var.get())
        run = self._run
        if run is not None and run.settings_from == FROM_TAB:
            up = self._unused_preset
            text = (f"Preset '{up.name}' not used (Settings from: Tab)"
                    if up is not None else "Preset: none (Settings from: Tab)")
        elif run is not None:
            p = self._armed_preset
            if p is None:
                text = "Preset: none (phase3.json)"
            else:
                try:
                    values = cued_presets.describe_settings(
                        run.used.config, stimulus=run.stimulus,
                        high_tone_is_left=run.high_tone_is_left)
                except (TypeError, ValueError) as e:
                    values = f"(cannot be shown: {e})"
                how = ("applied at arm" if armed
                       else "kept for this recording; re-tick Arm to resume")
                text = f"Preset '{p.name}' ({how}): {values}"
        else:
            _key, text, _badge, _preset, name = self._preset_preview_now()
            if self._settings_from() == FROM_TAB:
                text = (f"Next arm: preset '{name}' not used (Settings from: "
                        "Tab)" if name
                        else "Next arm: no preset (Settings from: Tab)")
        if var.get() != text:
            var.set(text)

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

    def _refresh_arm_warnings(self) -> None:
        """The red line under the cue row (Tk poll + arm). Names an
        animals.json or reward_calibration.csv that could not be read at the
        last arm, and any cue tone with no gain entry in cue_calibration.json
        (it would play at the uncalibrated full volume; tone runs only, the AM
        noise cue has its own single level). Non-blocking (ADR-0248). Also a
        phase3.json that could not be used (which does block arming) and a
        cue_calibration.json that could not be read (docs/decisions/0243)."""
        if not hasattr(self, "_arm_warn_var"):
            return
        lines = []
        if self._config_error:
            # Rules never keeps settings after a failed Reload (it always
            # unticks), so this variant is Phase 3's own (docs/decisions/0267).
            now = ("Running on the settings from before the Reload; Phase 3 "
                   "will not arm again" if self._config_kept else None)
            lines.append(config_problems.arm_blocked_line(
                os.path.basename(self._config_path), self._config_error,
                PHASE3_TASK_NAME, PHASE3_RELOAD_LABEL, now=now))
        lines += [e for e in (self._roster_error, self._calib_error) if e]
        cue_cal_error = cue_calibration.load_error()
        if cue_cal_error:
            lines.append(
                f"\u26a0 cue_calibration.json could not be read ({cue_cal_error}). "
                "Fix it in Setup or by hand.")
        elif not self._current_stimulus().is_am:
            s = self._effective_config().get("sequence", {})
            missing = cue_calibration.uncalibrated_tones(
                [s.get("high_tone_hz"), s.get("low_tone_hz")])
            if missing:
                hz = " and ".join(f"{f} Hz" for f in missing)
                lines.append(
                    f"\u26a0 No volume calibration for {hz} in "
                    "cue_calibration.json: the tone plays at full volume. "
                    "Calibrate it in Setup.")
        text = "\n".join(lines)
        if text == self._arm_warn_var.get():
            return
        self._arm_warn_var.set(text)
        if lines:
            self._arm_warn.pack(side=tk.TOP, anchor="w", pady=(2, 0))
        else:
            self._arm_warn.pack_forget()

    # -------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        pad = {"padx": 6, "pady": 3}
        root = ttk.Frame(self.frame, padding=8)
        root.pack(fill=tk.BOTH, expand=True)

        # Boxes typed in only under Tab, and widgets locked only while armed
        # or recording (see _sync_settings_locks; docs/decisions/0279).
        self._tab_widgets: list = []
        self._unlocked_widgets: list = []
        arm_row = ttk.Frame(root)
        arm_row.grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        self._enable_var = tk.BooleanVar(value=False)
        arm = ttk.Checkbutton(
            arm_row, text="Arm Phase 3 (host-owned cued task; firmware = actuator)",
            variable=self._enable_var)
        self._enable_var.trace_add("write", self._on_enable_write)
        arm.pack(side=tk.LEFT)
        tip(arm, "phase3.arm")
        # "Settings from": Files (phase3.json + preset + roster) or Tab (the
        # boxes below). Back to Files for each new rat and after Stop.
        self._settings_from_var, radios = settings_switch_view.build_switch(
            arm_row, command=self._on_settings_from_changed,
            tip_key="phase3.settings_from")
        self._unlocked_widgets.extend(radios)

        cue_box = ttk.Frame(root)
        cue_box.grid(row=1, column=0, columnspan=2, sticky="w", **pad)
        cue_row = ttk.Frame(cue_box)
        cue_row.pack(side=tk.TOP, anchor="w")
        # Set at each arm; packed only while there is something to say.
        self._arm_warn_var = tk.StringVar(value="")
        self._arm_warn = ttk.Label(
            cue_box, textvariable=self._arm_warn_var, foreground="#b00",
            wraplength=440, justify="left")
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
        # Shown under Files while a cued preset sets the cue type
        # (docs/decisions/0275).
        self._stimulus_badge_var = tk.StringVar(value="")
        ttk.Label(cue_row, textvariable=self._stimulus_badge_var,
                  foreground="#b06000").pack(side=tk.LEFT, padx=(6, 0))
        # The rat's cued preset: applied at arm, previewed before
        # (docs/decisions/0275).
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
            variable=self._probe_tick_var, command=self._refresh_seq_info)
        self._probe_tick_box.pack(side=tk.TOP, anchor="w", pady=(2, 0))
        tip(self._probe_tick_box, "phase3.probe_tick")

        self._up_stem_var = tk.BooleanVar(
            value=self._config["cue"]["require_up_stem"])
        u = ttk.Checkbutton(root, text="   require up-stem direction",
                            variable=self._up_stem_var)
        u.grid(row=2, column=0, columnspan=2, sticky="w", **pad)
        tip(u, "phase3.up_stem")
        self._tab_widgets.append(u)

        self._return_var = tk.BooleanVar(value=self._config["cue"]["return_enabled"])
        r = ttk.Checkbutton(root, text="Return cue (return arm, fail-safe)",
                            variable=self._return_var)
        r.grid(row=3, column=0, columnspan=2, sticky="w", **pad)
        tip(r, "phase3.return")
        self._tab_widgets.append(r)

        self._reward_incorrect_var = tk.BooleanVar(
            value=self._config["reward"]["reward_incorrect"])
        ri = ttk.Checkbutton(root, text="Reward incorrect choices (shaping)",
                             variable=self._reward_incorrect_var,
                             command=self._refresh_reward_incorrect_warning)
        ri.grid(row=4, column=0, columnspan=2, sticky="w", **pad)
        tip(ri, "phase3.reward_incorrect")
        self._tab_widgets.append(ri)

        self._build_reward_ui(root, row=5)

        ttk.Label(root, text="Min confidence:").grid(
            row=6, column=0, sticky="w", **pad)
        self._conf_var = tk.StringVar(value=str(self._config["cue"]["min_confidence"]))
        conf = ttk.Spinbox(root, from_=0.0, to=1.0, increment=0.05, width=6,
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
        # Optional pinned seed from phase3.json; null -> a fresh random seed each
        # launch (FW-0024/ADR-0070). The "New" button still overrides it live.
        init_seed = resolve_seed(self._config)
        self._seed_var = tk.StringVar(
            value=str(init_seed) if init_seed is not None
            else str(random.randint(1, SEED_MASK)))
        seed = ttk.Entry(seed_row, width=12, textvariable=self._seed_var)
        seed.pack(side=tk.LEFT)
        tip(seed, "phase3.seed")
        newb = ttk.Button(seed_row, text="New", width=5, command=self._new_seed)
        newb.pack(side=tk.LEFT, padx=(4, 0))
        tip(newb, "phase3.new_seed")
        self._unlocked_widgets += [seed, newb]
        ttk.Label(root, text="(applied when you arm)").grid(
            row=8, column=1, sticky="w", padx=6)

        self._build_settings_ui(root, row=9)
        self._show_in_boxes(self._files_values(self._next_preset()),
                            force=True)
        self._sync_settings_locks()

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

        btns = ttk.Frame(root)
        btns.grid(row=row + 1, column=0, columnspan=2, sticky="w", padx=6, pady=3)
        save = ttk.Button(btns, text="Save to phase3 defaults",
                          command=self._save_settings)
        save.pack(side=tk.LEFT)
        tip(save, "phase3.save_settings")
        self._save_btn = save
        reload_btn = ttk.Button(btns, text="Reload phase3.json",
                                command=self._reload_settings)
        reload_btn.pack(side=tk.LEFT, padx=(6, 0))
        tip(reload_btn, "phase3.reload_config")
        self._unlocked_widgets += [save, reload_btn]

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
        for value, text in ((SIDE_LEFT, "LEFT"), (SIDE_RIGHT, "RIGHT")):
            rb = ttk.Radiobutton(side, text=text, value=value,
                                 variable=self._side_var)
            rb.pack(side=tk.LEFT, padx=(4, 0))
            tip(rb, "phase3.side")
            self._tab_widgets.append(rb)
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
        """Reward controls: the correct-choice prime reward as a volume (uL)
        or a valve time (ms) (docs/decisions/0279), the number of lick
        top-ups at the well, and a live dispensed-volume estimate (ADR-0069).
        All apply on the next arm (like the seed)."""
        box = ttk.LabelFrame(root, text="Reward (central well)")
        box.grid(row=row, column=0, columnspan=2, sticky="ew", padx=6, pady=3)

        self._reward_by_var = tk.StringVar(value=REWARD_BY_MS)
        self._reward_ul_var = tk.StringVar(value="")
        by_ul = ttk.Radiobutton(box, text="uL:", value=REWARD_BY_UL,
                                variable=self._reward_by_var,
                                command=self._sync_settings_locks)
        by_ul.grid(row=0, column=0, sticky="w", padx=(6, 0), pady=3)
        tip(by_ul, "phase3.reward_by_ul")
        self._reward_ul_entry = ttk.Entry(box, width=6,
                                          textvariable=self._reward_ul_var)
        self._reward_ul_entry.grid(row=0, column=1, sticky="w", padx=(2, 6),
                                   pady=3)
        tip(self._reward_ul_entry, "phase3.reward_ul")
        by_ms = ttk.Radiobutton(box, text="Pulse (ms):", value=REWARD_BY_MS,
                                variable=self._reward_by_var,
                                command=self._sync_settings_locks)
        by_ms.grid(row=0, column=2, sticky="w", padx=(6, 0), pady=3)
        tip(by_ms, "phase3.reward_by_ms")
        self._tab_widgets += [by_ul, by_ms]
        self._pulse_var = tk.StringVar(value=str(self._config["reward"]["pulse_ms"]))
        pulse = ttk.Spinbox(box, from_=10, to=2000, increment=10, width=7,
                            textvariable=self._pulse_var,
                            command=self._refresh_reward_readout)
        pulse.grid(row=0, column=3, sticky="w", padx=6, pady=3)
        tip(pulse, "phase3.reward_pulse_ms")
        self._pulse_spin = pulse

        ttk.Label(box, text="Max top-ups (licks):").grid(
            row=0, column=4, sticky="w", padx=6, pady=3)
        self._topups_var = tk.StringVar(value=str(self._config["reward"]["max_topups"]))
        topups = ttk.Spinbox(box, from_=0, to=20, increment=1, width=5,
                             textvariable=self._topups_var,
                             command=self._refresh_reward_readout)
        topups.grid(row=0, column=5, sticky="w", padx=6, pady=3)
        tip(topups, "phase3.max_topups")
        self._tab_widgets.append(topups)
        # Under Files, which file the reward came from.
        self._pulse_badge_var = tk.StringVar(value="")
        ttk.Label(box, textvariable=self._pulse_badge_var,
                  foreground="#b06000").grid(
            row=0, column=6, sticky="w", padx=6, pady=3)

        self._reward_vol_var = tk.StringVar(value="")
        ttk.Label(box, textvariable=self._reward_vol_var, foreground="#555").grid(
            row=1, column=0, columnspan=7, sticky="w", padx=6, pady=(0, 3))
        self._refresh_reward_readout()

    def _refresh_reward_readout(self) -> None:
        """Update the calibrated per-trial reward-volume estimate for the
        reward the run uses, or the next Arm would use (ADR-0019/0069), with
        the volume and file it was sized from (docs/decisions/0191, 0279).
        Runs on the Tk thread (spinbox command + poll), so it never touches
        the actuation thread's tallies.

        A volume that cannot be sized shows the refusal instead
        (docs/decisions/0270); while armed, a Reward field that no longer
        names the liquid the reward was sized for is warned about."""
        sizing = self._reward_sizing()
        pulse_ms, source, daily = (sizing.pulse_ms, sizing.source,
                                   sizing.daily_water_ml)
        ul = sizing.volume_ul
        files = self._shown_settings_from() == FROM_FILES
        if sizing.refusal:
            text = f"\u26a0 {sizing.refusal}"
        else:
            per = reward_volume_ul(pulse_ms, port=self.reward_port(),
                                   liquid=sizing.liquid)
            pulses = 1 + self._current_max_topups()
            text = (f"\u2248 {format_volume(per)}/pulse  \u00b7  up to {pulses} "
                    f"pulses/trial = {format_volume(per * pulses)}")
            what = None
            if source == session_cap.SOURCE_DAILY_WATER:
                what = (f"per-animal: daily {daily:g} mL in animals.json "
                        f"-> {ul:g} uL")
            elif source == session_cap.SOURCE_REWARD_UL:
                what = f"per-animal: reward_ul {ul:g} uL in animals.json"
            elif source == session_cap.SOURCE_CONFIG_UL:
                what = f"default reward_ul {ul:g} uL in phase3.json"
            elif source == session_cap.SOURCE_TAB_UL:
                what = f"{ul:g} uL typed on the tab"
            if what:
                text += f"   [{what} -> {pulse_ms} ms]"
                now = normalize_liquid(self._reward_liquid())
                if self._armed_reward is sizing and now != sizing.liquid:
                    text += (f"\n\u26a0 The Reward field now says "
                             f"{liquid_label(now)}, but this reward was sized "
                             f"at arm for {liquid_label(sizing.liquid)}. "
                             "Untick and re-tick Arm outside a recording to "
                             "size it again.")
        if self._armed_reward is not None and self.is_armed():
            other_rat = session_start.phase3_reward_animal_refusal(
                MODE_PHASE3, start_animal=self._current_animal(),
                sized_for=self._armed_reward.animal,
                normalize=self._cue_registry().normalize)
            if other_rat is not None:
                first_line = other_rat.message.split("\n", 1)[0]
                text += (f"\n\u26a0 {first_line} Untick and re-tick Arm "
                         "before Start.")
        if self._reward_vol_var.get() != text:
            self._reward_vol_var.set(text)
        badge = ""
        if files:
            where = ("animals.json" if source in (
                session_cap.SOURCE_REWARD_UL, session_cap.SOURCE_DAILY_WATER)
                else "phase3.json")
            badge = f"from {where}"
            if sizing.refusal:
                badge += " (cannot be sized)"
        if self._pulse_badge_var.get() != badge:
            self._pulse_badge_var.set(badge)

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
        self._in_poll = True
        self._next_cache = None
        try:
            if self._closing and not self._session_id:
                # Quit before Start timed out. Until the worker hands back,
                # only request silence; do not touch its cue or trial state.
                self._request_stop_silence()
            elif self._sealed and not self._session_id and self._cue_off_pending:
                self._retry_cue_off()  # safety only; never stamp the closed file
            self._sync_probe_tick()
            if self._shown_settings_from() == FROM_FILES:
                self._show_in_boxes(self._shown_values())
            self._publish_snapshot()
            self._maybe_ask_version()
            self._refresh_preset_line()
            self._sync_stimulus_lock()
            self._sync_settings_locks()
            self._status_var.set(self._status_text)
            self._refresh_reward_readout()
            self._refresh_arm_warnings()
            self._refresh_seq_info()
            self._refresh_progress()
            self._watch_config_edits()
        except tk.TclError:
            return
        finally:
            self._in_poll = False
            self._next_cache = None
        try:
            self.frame.after(POLL_INTERVAL_MS, self._schedule_poll)
        except tk.TclError:
            return

    def _publish_snapshot(self) -> None:
        """Tk poll: snapshot the gate + tunables the actuation thread needs, so
        the thread never reads Tk state (ADR-0043)."""
        values = self._shown_values()
        pulse_ms, pulse_source, daily_water_ml = self._resolve_reward_pulse()
        self._act_snapshot = _Phase3Snapshot(
            gate_open=self._gate_open(),
            params=self._current_params(),
            seed=self._current_seed(),
            reward_incorrect=values.reward_incorrect,
            reward_pulse_ms=pulse_ms,
            reward_pulse_source=pulse_source,
            daily_water_ml=daily_water_ml,
            max_topups=self._current_max_topups(),
            reward_port=int(self._config["reward"]["port"]),
            reward_min_interval_ms=self._current_reward_min_interval_ms(),
            trial_config=self._current_trial_config(),
            cue_mapping_source=values.cue_source,
            cue_mapping_overrides=values.cue_overrides,
            stimulus=self._current_stimulus(),
            position_source=self._position_source(),
            animal=self._current_animal(),
            session_id=self._session_id,
            session_out_dir=self._session_out_dir,
            session_t0=self._session_t0,
            paused=self._paused,
            session_cap=self._current_session_cap(),
            disarm_count=self._disarm_count)

    def _on_enable_write(self, *_args) -> None:
        """Arm-checkbox trace: count each untick (docs/decisions/0210); on a
        fresh tick outside a recording, re-read the roster and reward
        calibration (ADR-0248) and take every value of the run from the
        switch's position, kept until the run ends: a re-tick or a Restart
        inside the recording runs on the same values (owner,
        docs/decisions/0279).

        A tick is undone with an explanation while phase3.json could not be
        used, so the rig never runs a rat on the built-in defaults
        (docs/decisions/0243), while the rat's preset is refused (0275), while
        a volume cannot be sized from a measured calibration curve (0270), or
        while a Tab value is refused (docs/decisions/0278)."""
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
        if armed and self._config_error:
            self._refuse_arm(config_problems.arm_refusal_text(
                os.path.basename(self._config_path), self._config_error,
                PHASE3_TASK_NAME, PHASE3_RELOAD_LABEL))
            return
        if not armed:
            self._disarm_count += 1
            self._armed_reward = None
            if settings_switch.release_on_untick(bool(self._session_id)):
                # Outside a recording an untick ends the run; inside one it
                # pauses it, and the run keeps its values (docs/decisions/0279),
                # its preset (0275) and its probe tick (0276).
                self._end_run_values()
        else:
            if not self._was_armed:
                fresh = settings_switch.fresh_arm(self._run is not None)
                if self._armed_probe_on is None:
                    # A fresh run takes the tick; a resume in the recording
                    # keeps the run's value (docs/decisions/0276).
                    self._armed_probe_on = self._probe_on()
                self._reload_at_arm()
                mode = self._settings_from() if fresh else self._run.settings_from
                problem = self._apply_preset_at_arm(mode)
                if problem:
                    self._refuse_arm(f"{problem}\n\nPhase 3 was not armed.")
                    return
                if fresh:
                    # After the preset: a reward sized from daily_water_ml uses
                    # the preset's trial limit (docs/decisions/0191, 0275).
                    self._next_cache = None
                    values = self._build_values(mode, self._armed_preset)
                    if values.problem:
                        self._refuse_arm(
                            f"{values.problem}\n\nPhase 3 was not armed.")
                        return
                    self._run = values
                    if mode == FROM_FILES:
                        self._show_in_boxes(values)
                    self._sync_settings_locks()
                    self._refresh_seq_info()
            if self._run is not None:
                self._armed_reward = self._run.sizing
                if not self._was_armed and not self._session_id:
                    # A frame can arrive before the next screen refresh.
                    # Replace the previous animal's settings before reopening
                    # the worker after Stop or a controller switch (ADR-0287).
                    if self._sealed:
                        self._publish_snapshot()
                    self._allow_new_run()
        self._was_armed = armed

    def _end_run_values(self) -> None:
        """The run is over (Stop, or an untick or refusal outside a
        recording): drop what it held, so the next tick takes everything
        afresh."""
        self._armed_preset = None
        self._unused_preset = None
        self._armed_probe_on = None
        self._run = None
        self._next_cache = None

    def _refuse_arm(self, text: str) -> None:
        """Undo a tick of Arm that must not stand, and say why."""
        self._refusing_arm = True
        try:
            self._enable_var.set(False)
        finally:
            self._refusing_arm = False
        if not self._session_id:
            self._end_run_values()          # never armed; a paused run keeps its
        messagebox.showerror("Arm Phase 3", text)

    def _reload_at_arm(self) -> None:
        """Re-read ``animals.json`` (unless a registry was injected) and
        ``reward_calibration.csv``, and stamp both, so the cue mapping and
        reward width this arm publishes come from the files as they are now.
        Runs on the Tk thread, before the next poll publishes the snapshot the
        trial header is written from (ADR-0248).

        Skipped while a recording is running once this tab has read at an arm:
        a mid-recording re-arm resumes the same run (ADR-0210), which must keep
        the files it started with. A roster file that exists but can't be read
        keeps the roster read before and shows a red warning, rather than
        falling back to phase3.json unseen. The read, the rule and the wording
        are shared with the Rules tab (docs/decisions/0264)."""
        if not arm_inputs.should_read_at_arm(
                recording=bool(self._session_id),
                read_at_arm_before=bool(self._arm_stamps)):
            return
        inputs = arm_inputs.read_arm_inputs(
            read_roster=not self._registry_injected,
            roster_path=self._animals_path or None,
            previous_registry=self._animal_registry)
        self._animal_registry = inputs.registry
        self._arm_stamps = inputs.stamps
        notes = arm_inputs.arm_input_notes(
            inputs,
            no_roster_fallback="rewards and cue sides come from phase3.json")
        self._roster_error = notes.roster
        self._calib_error = notes.calibration or notes.skipped_rows
        # The presets file is read with them; its stamp joins the Start check
        # only for a rat that has a preset (owner, docs/decisions/0275).
        self._preset_file = cued_presets.load_presets(self._presets_path)
        self._preset_stamp = stamp_files(
            {PRESETS_STAMP: self._presets_path})[PRESETS_STAMP]
        self._refresh_arm_warnings()

    def _apply_preset_at_arm(self, mode: str = FROM_FILES) -> str:
        """Look up the rat's cued preset and check it (docs/decisions/0274,
        0275): "" and the preset kept for the run (None for a rat without
        one), or the plain refusal text with nothing changed.

        Uses the roster and presets file read at this arm, or, for a re-tick
        inside a recording, those the recording started with. The tone check
        gets the loaded cue_calibration.json gains, and the sound is
        phase3.json's unless the preset sets it. Under Tab (``mode``) the
        preset is not checked or used, but kept as unused so the bundle
        names it and keeps the presets file. That file is not stamped, so
        an edit after Arm does not block Start: it cannot change what the
        run uses (owner, docs/decisions/0279)."""
        reg = self._cue_registry()
        animal = self._current_animal()
        name = reg.task_preset(animal) if reg is not None else ""
        self._unused_preset = None
        if not name:
            self._armed_preset = None
            return ""
        if self._preset_file is None:          # never read at an arm yet
            self._preset_file = cued_presets.load_presets(self._presets_path)
            self._preset_stamp = stamp_files(
                {PRESETS_STAMP: self._presets_path})[PRESETS_STAMP]
        if mode == FROM_TAB:
            self._armed_preset = None
            self._unused_preset = _ArmedPreset(
                name=name,
                preset=copy.deepcopy(self._preset_file.presets.get(name) or {}),
                path=self._preset_file.path, sha256=self._preset_stamp[2])
            return ""
        config = self._config
        problem = cued_presets.preset_arm_problem(
            animal=animal, preset_name=name, presets=self._preset_file,
            config=config,
            high_tone_is_left=(reg.high_tone_is_left(animal)
                               if reg is not None else None),
            tone_gains=cue_calibration.tone_gains())
        if problem:
            return problem
        self._armed_preset = _ArmedPreset(
            name=name, preset=copy.deepcopy(self._preset_file.presets[name]),
            path=self._preset_file.path, sha256=self._preset_stamp[2])
        self._arm_stamps = {**self._arm_stamps, PRESETS_STAMP: self._preset_stamp}
        return ""

    def files_changed_since_arm(self) -> list:
        """Names of the files read at arm that changed on disk since (empty
        when nothing changed or Phase 3 was never armed). Session Start refuses
        to start while this is non-empty (ADR-0248)."""
        return changed_since(self._arm_stamps) if self._arm_stamps else []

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
        return self._cue_registry()

    # ---------------------------------------------------- task interface
    # The rest of what the Session panel asks a task tab
    # (task_interface.SessionTask, docs/decisions/0265). Tk thread.
    mode = MODE_PHASE3

    def start_checks(self) -> StartChecks:
        armed = self._armed_reward if self.is_armed() else None
        return StartChecks(files_changed=list(self.files_changed_since_arm()),
                           rearm_pending=bool(self.rearm_pending()),
                           reward_sized_for=(armed.animal if armed is not None
                                             else None))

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
        self._new_seed_after_stop()
        self._switch_reset.see_stop()
        self._sync_probe_tick()
        self._closing = False

    def stream_paths(self) -> dict:
        return collect_parts(MODE_PHASE3, [
            ("phase3_task", self.current_log_path),
            ("phase3_excursions", self.current_excursion_path)],
            keep_failed=True)

    def manifest_provenance(self) -> dict:
        """The cue mapping (ADR-0186), the session cap (ADR-0190) and the
        reward sizing (ADR-0191) the run is armed under, plus its cued preset
        when it has one, used or not (docs/decisions/0275, 0279; absent
        otherwise)."""
        parts = [("cue_mapping", self.resolved_cue_mapping),
                 ("session_cap", self.resolved_session_cap),
                 ("reward_policy", self.resolved_reward_policy)]
        if self._armed_preset is not None or self._unused_preset is not None:
            parts.append(("cued_preset", self.resolved_cued_preset))
        return collect_parts(MODE_PHASE3, parts)

    def resolved_cued_preset(self) -> Optional[dict]:
        """``{name, file, sha256}`` of the run's cued preset (the file as read
        at arm), or None without one (docs/decisions/0275). A preset rat
        armed under Settings from: Tab adds ``"used": false`` (owner,
        docs/decisions/0279; absent means used) and its sha256 is the file
        as it is now, i.e. the copy Start puts in the bundle, since an edit
        after Arm does not block Start for an unused preset."""
        p = self._armed_preset
        if p is not None:
            return {"name": p.name, "file": os.path.basename(p.path),
                    "sha256": p.sha256}
        p = self._unused_preset
        if p is None:
            return None
        _path, _mtime, digest = stamp_files(
            {PRESETS_STAMP: p.path})[PRESETS_STAMP]
        return {"name": p.name, "file": os.path.basename(p.path),
                "sha256": digest, "used": False}

    def config_copy(self):
        """phase3.json's bytes as the tab loaded (or last saved) them, so an
        edit on disk without Reload cannot make the bundle's copy disagree
        with the run (owner, docs/decisions/0277). None when no good file is
        loaded: the snapshot then copies the file on disk, so the bundle
        shows what was wrong."""
        if self._config_unusable() or self._config_bytes is None:
            return None
        return (task_summary.PHASE3_COPY, self._config_bytes)

    def config_files(self) -> dict:
        """The presets file, copied into the bundle only when the run has a
        cued preset, used or not (owner, docs/decisions/0275, 0279). For a
        used preset Start refused if it changed since arm, so the copy is the
        file the preset was read from; for an unused one the manifest's
        sha256 is taken from the file as copied."""
        p = self._armed_preset or self._unused_preset
        return {} if p is None else {cued_presets.PRESETS_FILE_NAME: p.path}

    def stage_label(self) -> str:
        return "Phase 3"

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
        """Phase 3's reward backstop from the loaded phase3.json
        (docs/decisions/0243); the default if it is malformed (load already
        blocked arming), so the poll never crashes."""
        try:
            return reward_min_interval_ms(self._config)
        except (TypeError, ValueError):
            return DEFAULT_GLOBAL_MIN_INTERVAL_MS

    def _current_session_cap(self) -> SessionCapConfig:
        """The session cap the run is armed under, or the next Arm would use
        (docs/decisions/0190): phase3.json with the rat's preset under Files
        (0275), the limit boxes under Tab (0279); fixed at Arm."""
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

    def _cue_registry(self):
        """The canonical animal registry: loaded on first use, then re-read at
        each arm (ADR-0248). Best-effort: an absent/malformed resources repo
        yields an empty registry (ADR-0075). A registry injected at
        construction is used as-is (tests)."""
        if self._animal_registry is None:
            try:
                self._animal_registry = animals.load_registry(self._animals_path)
            except Exception:
                self._animal_registry = animals.AnimalRegistry()
        return self._animal_registry

    def _roster_cue_mapping(self):
        """Resolve the cue->side mapping for the CURRENT animal from the
        roster (ADR-0186), as Files uses it.

        ``animals.json`` (schema v3) is authoritative when it records a per-animal
        ``high_tone_is_left``; otherwise the rig falls back to ``phase3.json``'s
        value. Returns ``(resolved_value, source, overrides_config)`` where
        ``source`` is ``"animals.json"`` or ``"config"`` and ``overrides_config``
        is True when a per-animal value DISAGREED with phase3.json (so the operator
        can be shown the override). None (unset) is NOT the same as False - only a
        real per-animal bool overrides the config default."""
        config_default = bool(self._config["sequence"].get("high_tone_is_left", True))
        reg = self._cue_registry()
        per_animal = (reg.high_tone_is_left(self._current_animal())
                      if reg is not None else None)
        if per_animal is None:
            return config_default, "config", False
        return per_animal, "animals.json", (per_animal != config_default)

    def _resolve_cue_mapping(self):
        """``(value, source, overrides_config)`` of the cue->side mapping the
        run uses, or the next Arm would use: the roster's or phase3.json's
        under Files (ADR-0186), the side buttons' (source "tab") under Tab
        (docs/decisions/0279)."""
        values = self._shown_values()
        return (values.high_tone_is_left, values.cue_source,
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

    def _size_reward(self, preset: Optional[_ArmedPreset] = None
                     ) -> _RewardSizing:
        """Size the correct-choice prime pulse for the CURRENT animal and the
        liquid in the line under Files, now (docs/decisions/0191), with
        ``preset`` (the rat's cued preset, or None) laid over phase3.json.

        Priority (owner, docs/decisions/0279): the animal's explicit
        ``reward_ul`` in animals.json (v4); else phase3.json's default
        ``reward.reward_ul``; else the animal's ``daily_water_ml`` -> a
        per-reward volume via ``session_cap.reward_ul_for_target`` under the
        session cap; else phase3.json's ``reward.pulse_ms``. A volume becomes
        a width through ``width_for_volume``, the step shaping uses
        (docs/decisions/0264). A volume with no measured curve for this port
        and liquid, or one the curve turns into no time above 0 ms, is not
        sized: the result carries the shared refusal and the tick of Arm is
        undone (docs/decisions/0270). The daily target is kept whichever
        branch sized the reward, for the water-target readout."""
        try:
            config_ms = int(self._config["reward"]["pulse_ms"])
        except (KeyError, TypeError, ValueError):
            config_ms = Phase3Config().reward_pulse_ms
        liquid = normalize_liquid(self._reward_liquid())
        reg = self._cue_registry()
        animal = self._current_animal()
        daily = reg.daily_water_ml(animal) if reg is not None else None
        explicit = reg.reward_ul(animal) if reg is not None else None
        config = _RewardSizing(config_ms, session_cap.SOURCE_CONFIG, daily,
                               explicit, liquid, animal)
        try:
            cfg = (self._config if preset is None
                   else cued_presets.apply_preset(self._config, preset.preset)[0])
            ul, source = session_cap.resolve_reward_ul(
                daily, explicit, to_session_cap_config(cfg),
                default_ul=default_reward_ul(self._config))
        except (TypeError, ValueError):
            return config
        if ul is None:
            return config
        port = self.reward_port()
        width = width_for_volume(ul, port=port, liquid=liquid)
        rat = animal or "(blank Animal ID)"
        refusal = cannot_size_text(width, ul, port, liquid,
                                   f"reward for rat {rat}")
        if refusal:
            return _RewardSizing(config_ms, source, daily, explicit, liquid,
                                 animal, refusal, volume_ul=ul)
        return _RewardSizing(width.pulse_ms, source, daily, explicit, liquid,
                             animal, volume_ul=ul)

    def _reward_sizing(self) -> _RewardSizing:
        """The reward the run uses: the one kept with the run's values
        (sized at the fresh tick of Arm; docs/decisions/0270, 0279), else
        the reward the next Arm would use."""
        return self._shown_values().sizing

    def _resolve_reward_pulse(self):
        """``(pulse_ms, source, daily_water_ml)`` of :meth:`_reward_sizing`,
        published on the Tk poll like the cue mapping. A reward that cannot be
        sized publishes the field's width as "config"; Arm cannot be ticked
        then, so no run uses it."""
        sizing = self._reward_sizing()
        if sizing.refusal:
            return (sizing.pulse_ms, session_cap.SOURCE_CONFIG,
                    sizing.daily_water_ml)
        return sizing.pulse_ms, sizing.source, sizing.daily_water_ml

    def reward_port(self) -> int:
        """The task reward port (firmware index) from the armed config - the
        curve the water figures are read on (docs/decisions/0238)."""
        return int(self._config["reward"]["port"])

    def _reward_liquid(self) -> str:
        """The liquid in the line: the shared dispatcher's active liquid (pushed
        from the Session panel's "Reward" field; ADR-0091), or the default with
        no dispatcher wired (headless/standalone). docs/decisions/0238."""
        if self._dispatcher is not None:
            return self._dispatcher.active_liquid
        return DEFAULT_REWARD_LIQUID

    def resolved_reward_policy(self) -> dict:
        """The reward volume policy the run is armed under (docs/decisions/0191),
        for the manifest provenance: ``{pulse_ms, source, daily_water_ml,
        reward_ul}`` (the last two None when unset). Read on the Tk thread."""
        pulse_ms, source, daily = self._resolve_reward_pulse()
        return {"pulse_ms": int(pulse_ms), "source": source,
                "daily_water_ml": daily,
                "reward_ul": self._reward_sizing().reward_ul}

    def settings_used(self) -> Optional[dict]:
        """The settings this session runs with, each with its source, for the
        bundle's ``config/session_settings_used.json`` (docs/decisions/0277):
        the run's values as taken at the fresh tick of Arm, under Files
        (phase3.json, the rat's preset, roster reward and side, the probe
        tick) or Tab (the boxes; docs/decisions/0278, 0279), plus which of
        the two. host/phase3.json itself is not written.

        Unarmed (no run holds values), what the next Arm would use; if a Tab
        box then holds a value the rig cannot read, the Files values are
        recorded and an ``auto:config_edit`` note says so. None when
        phase3.json could not be used at all. Read on the Tk thread at Start,
        after the session context is set (so the note lands in this
        session's log)."""
        if self._config_unusable():
            return None
        values = self._shown_values()
        if self._run is None and values.settings_from != self._settings_from():
            self._emit_intervention(
                AUTO_CONFIG_EDIT,
                f"Phase 3 tab holds an invalid value ({values.problem}); the "
                "bundle's session_settings_used.json records the Files "
                "values instead",
                self._intervention_trial_index(), _now_iso())
        return {"settings_from": values.settings_from,
                "settings": values.used.rows}

    def _intervention_trial_index(self) -> int:
        """The current trial index for a note raised on the Tk thread (from the
        published snapshot; -1 before the first arm)."""
        state = self._state
        if state is None or state.total == 0:
            return -1
        return int(state.current_index)

    def _start_edit_watch(self) -> None:
        """Take the mid-session edit baseline: the tab's config as it is at
        Start (docs/decisions/0243). None if a field is mid-edit or invalid -
        the next valid poll then becomes the baseline."""
        try:
            self._edit_baseline = self._watched_config()
        except Exception:
            self._edit_baseline = None
        self._edit_pending = None

    def _watched_config(self) -> dict:
        """What the edit watcher compares: under Files the loaded phase3.json
        (the boxes keep showing the run, so a Reload would be hidden behind
        them), under Tab the boxes folded into it (docs/decisions/0279)."""
        if self._shown_settings_from() == FROM_FILES:
            return copy.deepcopy(self._config)
        return self._collect_live_config()

    def _watch_config_edits(self) -> None:
        """Tk poll: note each Phase 3 tab change made during a session as an
        ``auto:config_edit`` entry in the session's note log, once it has held
        for ``CONFIG_EDIT_SETTLE_S`` (docs/decisions/0243). Each line says
        whether the change applies at once (only the minimum reward gap) or
        only at the next Arm outside a recording (docs/decisions/0279), or
        is not used because the run's cued preset sets that value
        (docs/decisions/0275). The tab locks every box during a recording,
        so this mainly catches a Reload. No-op outside a session."""
        if not self._session_id or self._config_unusable():
            return
        try:
            live = self._watched_config()
            validate_phase3_config(live)
        except Exception:
            return                          # a field mid-edit; wait for a value
        if self._edit_baseline is None:
            self._edit_baseline = live
            return
        changes = config_changes(self._edit_baseline, live)
        if not changes:
            self._edit_pending = None
            return
        now = time.monotonic()
        if self._edit_pending is None or self._edit_pending[0] != changes:
            self._edit_pending = (changes, now)
            return
        if now - self._edit_pending[1] < CONFIG_EDIT_SETTLE_S:
            return
        preset = self._armed_preset
        values = (cued_presets.preset_values(preset.preset)
                  if preset is not None else {})
        for key, old, new in changes:
            if key in values:
                # The rat's preset decides this setting (docs/decisions/0275).
                when = (f"not used: preset '{preset.name}' sets it to "
                        f"{values[key]!r}")
            elif key in LIVE_APPLIED_KEYS:
                when = "applied now"
            else:
                when = "applies only at the next Arm outside a recording"
            self._emit_intervention(
                AUTO_CONFIG_EDIT,
                f"Phase 3 {key}: {old!r} -> {new!r} ({when})",
                self._intervention_trial_index(), _now_iso())
        self._edit_baseline = live
        self._edit_pending = None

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
    def _refresh_progress(self) -> None:
        """Redraw the ribbon + planned-trial list from the published snapshot.

        Reads the immutable ``self._state`` (ADR-0050) on the Tk poll - never the
        actuation thread's live table - and guards ``None`` (before the first
        arm). Rebuilds only when the table actually changed (a cheap change
        signature), so a steady session doesn't churn widgets every 100 ms
        (docs/decisions/0051)."""
        state = self._state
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
