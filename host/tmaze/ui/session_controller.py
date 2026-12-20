"""
session_controller.py - the "Session" panel for experiment_control.py.

A thin orchestrator that turns "start recording everything for this session" into
one action and writes a single manifest tying the session's streams together (see
docs/decisions/0048). It owns no task logic: it composes the existing recorders
via their public seams. It lives in the Rig view tab's bottom strip - in the
right column, under the live behavior readout (filling the dead space there so it
doesn't lengthen the window) - rendered as a titled panel like the other
rig/firmware controls.

On Start it creates a per-session folder tree under the recordings root
(``<root>/<session_id>/``) and gathers everything this session produces into it
(see docs/decisions/0049):

    <session_id>/
        session_<session_id>.json     the manifest (correlation index)
        video/   <session_id>.<mkv|mp4> + sidecar .csv (+ _background.png,
                 + _dlc_head.csv when the DLC-Live preview is on; ADR-0224,
                 + _camera_stats.json written when the camera closes)
        task/    phase3_<session_id>.csv   (a Rules Shaping session:
                 rules_<session_id>.csv, the rule-event log - see below)
        serial/  serial_<session_id>.csv    (complete raw serial - see below)
        config/  the definitions that shaped the run (zones/ROI/landmarks/scale,
                 phase3.json/rules.json, lens calibration, active model) + a
                 runtime_params.json + config_snapshot.json index - so the
                 session is reproducible even after the live host/*.json are
                 re-drawn (docs/decisions/0072)
        summary/ session_summary_<session_id>.{json,txt}  (behavioral summary,
                 written on Stop - docs/decisions/0071)

The panel records two kinds of session, chosen by the Task tab's Controller
selector (docs/decisions/0245): **Phase 3 Cued**, described below, and **Rules
Shaping** (the Phase 1 / 2a / 2b reward rules). A Rules Shaping session does not
need Phase 3: Start requires a validated plan and the firmware to
be in Free Roam (the only mode the rules give reward in; docs/decisions/0281),
labels the bundle ``session_mode: "rules"`` with the stage taken from the active
Rules profile, has the Rules tab write its event log into ``task/`` (manifest
stream ``rules_task``), and on Stop reports the rule-fired reward water in the
summary's ``estimated_water``. Nothing of Phase 3 (stats, cap, water target, cue
mapping) is written into such a bundle. The mode is fixed from Start to Stop.

A third choice, **Free Recording** (docs/decisions/0284), records camera,
serial and settings with no task. Start requires Free Roam.
The bundle is labelled ``session_mode: "free"``
with stage "Free", and the summary holds only the hand-given water.

Any kind can be a **Bench / Test Run** (the yellow switch; docs/decisions/
0254): the bundle is then written under ``bench_tests/`` beside the recordings
root (a folder no records tool scans), labelled ``test: true``, and Start asks
no weight. With an Animal ID the roster knows, Start asks first. The switch is
off at every launch and locked while a session records.

Beside it, **Save session bundle** (forced on for experiments) and **Record
video** (needs a saved bundle; docs/decisions/0316). An unsaved bench test
runs in a temporary folder that is removed when it ends, with no video.
Turning video off and on during a saved session only adds or ends video
segments: same id, plan, clock and task file. Every completed session puts
the three back to Experimental, saving, video on, with a notice if that
changed anything.

Start alone activates the selected task (ADR-0299). Stop leaves the
final results visible but read-only (ADR-0287).
The button's Start/Stop times also drive the
Phase 3 stats panel's session clock (exposed via ``session_timing``).

On Start the panel installs the validated plan on the idle worker,
confirms the required recordings, then releases it (ADR-0297). In detail:
  - mints a ``session_id`` (``<animal>_<stamp>``) and captures ``t0`` in the three
    host clocks (wall/mono/iso, via session_log.clock_snapshot);
  - starts the camera recording into ``video/`` (``camera.start_recording(id, out_dir)``)
    and hands Phase 3 the session id + ``task/`` folder so its data file correlates
    with the video and manifest. No running task changes destinations;
  - opens a per-session raw-serial file in ``serial/`` holding the **complete**
    verbatim stream: while the session is active it appends EVERY line it sees via
    ``apply()`` (body-beam + all lick edges, reward/solenoid acks, cue echoes,
    MODE/handshake, heartbeat), stamped with the host RECEIPT wall clock
    (docs/decisions/0175) in the ``rig_logger`` column format. This is the bundle's
    own full serial log (docs/decisions/0178, superseding the ADR-0049 filtered
    subset); the ``session_serial`` predicate is kept only as a reader-side helper
    for consumers that want the old sensor/central view;
  - calls ``mark_session_start`` - the single fiducial seam - which today writes
    the host-t0 anchor into the manifest and (best-effort) sends ``PING`` so a
    ``PONG`` lands in the serial log as a coarse shared marker. This is where a
    future firmware ``SYNC`` (Open Ephys TTL + camera LED barcode) attaches for
    sub-ms sync, with no other change (docs/future-work.md FW-0018);
  - writes the manifest atomically and keeps it updated as each stream's file path
    resolves and again on Stop (with the end anchor).

On Stop the task first loses permission to act. Finish events already received,
silence the task, close video and serial capture, publish the summary and
release the recording paths before another run (docs/decisions/0287).

The animal id is no longer entered here: it comes from the Task tab's single
shared Animal ID field via the injected ``animal_id`` getter (docs/decisions/
0053, FW-0005), so the session manifest and the Phase 3 log always agree. We
still record the last id seen on the ``ANIMAL`` handshake as a fallback for when
the field is empty.

Module contract (like the other modules):
    widget() -> a Tk widget to place in the Rig view bottom strip
    apply(line: str) -> None   record the animal-id fallback + append filtered
                               serial lines
    close() -> None            stop an active session cleanly on app exit
    session_timing() -> SessionTimerSnapshot   Start/Stop wall-clock span, read by
                               the Phase 3 stats panel (docs/decisions/0060)
"""

from __future__ import annotations

import copy
import dataclasses
import os
import queue
import re
import shutil
import tempfile
import time
import tkinter as tk
from contextlib import nullcontext
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Any, Callable, Optional

from tmaze.core import disk_space
from tmaze.core.records import animal_state
from tmaze.core.records import animals
from tmaze.core.records import daily_log
from tmaze.core.records import note_tags
from tmaze.core.records import today_water
from tmaze.core import protocol
from tmaze.core import runtime_errors
from tmaze.core.reward import deliveries
from tmaze.core.reward import reward_accounting
from tmaze.core.reward import reward_calibration
from tmaze.core.reward import reward_volume
from tmaze.core.reward import valve_liquids
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.session import fault_policy
from tmaze.core.session import plan_record
from tmaze.core.session import recording_choices
from tmaze.core.session import recording_layout
from tmaze.core.session import session_plan
from tmaze.core.session import manual_pulse_log
from tmaze.core.session import session_config
from tmaze.core.session import session_meta
from tmaze.core.session import session_notes
from tmaze.core.session import session_registry
from tmaze.core.session import session_start
from tmaze.core.session import session_summary
from tmaze.core.session import settings_used
from tmaze.core.session import task_interface
from tmaze.core.session import task_summary
from tmaze.core.session import tracking_log
from tmaze.core import provenance
from tmaze.core.timeutil import now_iso, receipt_iso
from tmaze.ui.rig_note_dialog import open_rig_note_dialog
from tmaze.ui.tooltips import tip
from tmaze.ui.valve_liquids_view import LiquidDeclarations
from tmaze.core.session.session_log import (SessionManifest, bundle_relative,
                                            clock_snapshot, path_within_session)
from tmaze.core.session.session_serial import capture_filename
from tmaze.core.session.session_timer import SessionTimer
from tmaze import paths
from tmaze.paths import host_dir, phase3_recordings_root

# Fallback recordings root if experiment_control doesn't pass one; normally the
# GUI passes <camera default>/phase3_recordings (see docs/decisions/0049).
# Single-sourced from tmaze.paths so this fallback and the rig's real output
# agree (env-overridable via TMAZE_RECORDINGS_DIR; see docs/decisions/0088).
DEFAULT_RECORDINGS_ROOT = str(phase3_recordings_root())
# Bench / test runs are written beside the recordings root, in a folder no
# records tool scans, and labelled ``test`` (docs/decisions/0254).
BENCH_TESTS_SUBDIR = "bench_tests"
# The dry-run animal id (docs/operator-runbook.md "Bench and test sessions").
DRY_RUN_ANIMAL = "000"
_BENCH_BG = "#FFD800"
_NOTICE_BG = "#9FD3FF"
# An unsaved bench test runs in a fresh folder under the system temporary
# directory, removed when it ends; never under a recordings root (ADR-0316).
UNSAVED_PREFIX = "tmaze_unsaved_bench_"

# Per-session subfolders (one per stream family).
VIDEO_SUBDIR = "video"
TASK_SUBDIR = "task"
SERIAL_SUBDIR = "serial"
# End-of-session behavioral summary (JSON + text) folder (docs/decisions/0071).
SUMMARY_SUBDIR = "summary"
# Per-session config snapshot (geometry/task/calibration + runtime params) folder
# so the run is reproducible after the live host/*.json change (docs/decisions/0072).
CONFIG_SUBDIR = task_summary.CONFIG_SUBDIR

# Operator note streams (docs/decisions/0074). The per-session note log lives in
# the summary/ folder as JSON Lines and is registered under this manifest key;
# the user-defined tag vocabulary persists next to the other host/*.json config.
NOTES_STREAM_KEY = "notes_events"
NOTE_TAGS_PATH = os.path.join(str(host_dir()), "note_tags.json")

# Pre-session animal-state stream (docs/decisions/0077). Written into the bundle's
# config/ folder at Start as its OWN manifest stream (not via config_snapshot),
# following the notes-stream precedent.
ANIMAL_STATE_STREAM_KEY = "animal_state"
ANIMAL_STATE_FILENAME = "animal_state.json"

# Sticky per-session metadata (docs/decisions/0079). The per-session record is
# written into the bundle's config/ folder at Start as its own manifest stream
# (like animal_state). host/session_meta.json holds the committed trainer/reward
# defaults and is only read; the values last used are remembered in the
# git-ignored host/rig_prefs.json (docs/decisions/0243).
SESSION_META_STREAM_KEY = "session_meta"
SESSION_META_FILENAME = "session_meta.json"
# Every Solenoid-test press sent during the recording, in task/ (docs/decisions/0257).
MANUAL_PULSES_STREAM_KEY = manual_pulse_log.STREAM_KEY
# Every tracker result of the session, video or not (docs/decisions/0314, 0315).
TRACKING_STREAM_KEY = recording_layout.TRACKING_STREAM
# Every valve command of the recording, task and manual, in task/ (ADR-0307).
DELIVERIES_STREAM_KEY = deliveries.STREAM_KEY
# The operator's reward-spout valve (SOLENOID_TABLE column of R2): its presses
# are the summary's manual_water, matching the firmware's REWARD echo.
MANUAL_REWARD_SOL = reward_calibration.VALVES.index(reward_calibration.TASK_VALVE)
# Bundle files whose failure stops manual reward until fixed (ADR-0307).
_MANUAL_RECORD_SLOTS = ("serial", "manual_pulses", "deliveries")
# The write-error slot of each record file -> its fault_policy source name.
_SLOT_SOURCE = {"serial": "serial_file", "manual_pulses": "manual_pulse",
                "deliveries": "deliveries_file"}
FREE_SPACE_CHECK_S = 5.0
# The liquid in each reward valve, locked at Start, in config/ (ADR-0306).
VALVE_LIQUIDS_STREAM_KEY = valve_liquids.STREAM_KEY
SESSION_META_DEFAULTS_PATH = os.path.join(str(host_dir()), "session_meta.json")
# Sub-stage choices offered as the (optional) Stage override; blank keeps the
# auto-derived phase. Free-text is still allowed via the combobox.
STAGE_OVERRIDE_CHOICES = ("", "Habituation", "Shaping", "Reversal", "Probe")

# How often (ms) to re-check each recorder for its resolved output path while a
# session is active. The camera path resolves immediately; the Phase 3 file only
# once its gate opens (Free Roam + tracking + a zone map), so we poll for it.
RESOLVE_INTERVAL_MS = 500

# How often (ms) to re-measure free space on the recordings drive for the Session
# panel's disk readout. Slow on purpose - disk space drifts over minutes, not
# frames - and it runs even when no session is active so the operator sees a
# low-space warning before pressing Start (docs/decisions/0151). The warning
# threshold itself is operator-configurable and persisted (paths.low_disk_warn_gb).
DISK_POLL_INTERVAL_MS = 30000
# Fast poll that mirrors the ADR-0190 session cap onto the Start/Stop button
# (docs/decisions/0190): the operator watching the Rig view is told WHERE to
# click. Cheap - it only reconfigures the button on a state change.
CAP_ALERT_POLL_MS = 500

# Foreground colors for the disk readout: red when at/below the warning threshold,
# muted grey otherwise - matching the Records Manager welfare-flag palette.
_DISK_FG_LOW = "#9C0006"
_DISK_FG_OK = "#555"

# Map a recorded video extension to the codec label recorded in the manifest.
_CODEC_BY_EXT = {".mkv": "ffv1", ".mp4": "h264"}

# Files the camera writes beside the video (``<video base><suffix>``), listed in
# the manifest once they exist on disk (docs/decisions/0249).
_CAMERA_COMPANIONS = (
    ("camera_background", "_background.png"),
    ("dlc_head", "_dlc_head.csv"),
    ("camera_stats", "_camera_stats.json"),
)
# The companions a manifest video segment names (docs/decisions/0314).
_SEGMENT_COMPANIONS = tuple(c for c in _CAMERA_COMPANIONS if c[0] in ("camera_stats", "dlc_head"))

# Returned by the pre-session weight prompt (or an injected ``ask_weight``) when
# the operator declines to start without a weight: Start stops before anything
# is created or timed (docs/decisions/0239). ``None`` still means "start, no
# weight".
ABORT_START = object()
STALE_START = object()  # refusal already shown between the two weight questions

# ttk style of the Start/Stop session button (docs/decisions/0329).
SESSION_BUTTON_STYLE = "Session.TButton"


def _hms(iso: Optional[str]) -> str:
    """Time-of-day (HH:MM:SS) from an ISO stamp for the notes list; the raw value
    if it can't be parsed."""
    if not iso:
        return "--:--:--"
    try:
        return datetime.fromisoformat(iso).strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return str(iso)


def _reserve_session_folder(folder: str) -> None:
    """Claim a new destination before any writer opens (docs/decisions/0286).

    Creation itself decides who owns the folder, even for simultaneous Starts.
    Never reuse or remove a partial recording, including on a subfolder error.
    """
    os.makedirs(folder, exist_ok=False)
    for name in (VIDEO_SUBDIR, TASK_SUBDIR, SERIAL_SUBDIR, SUMMARY_SUBDIR, CONFIG_SUBDIR):
        os.mkdir(os.path.join(folder, name))


def _discard_unsaved(root: Optional[str]) -> bool:
    """Remove an unsaved bench test's temporary folder (docs/decisions/0316).

    Only a folder this program created directly under the system temporary
    directory with ``UNSAVED_PREFIX`` is ever removed; anything else is left
    alone and reported as not removed. True when nothing is left."""
    if not root:
        return True
    real = os.path.realpath(root)
    if (os.path.normcase(os.path.dirname(real))
            != os.path.normcase(os.path.realpath(tempfile.gettempdir()))
            or not os.path.basename(real).startswith(UNSAVED_PREFIX)):
        return False
    shutil.rmtree(real, ignore_errors=True)
    return not os.path.exists(real)


class SessionControlView:
    """Tk module: the Session panel - one-click start/stop + a shared manifest
    and a per-session folder tree (docs/decisions/0048, 0049)."""

    def __init__(self, parent: tk.Misc, camera=None, phase3=None, send=None,
                 recordings_root: Optional[str] = None,
                 animal_id: Optional[Callable[[], str]] = None,
                 behavior_summary: Optional[Callable[[], Any]] = None,
                 config_inputs: Optional[Callable[[], dict]] = None,
                 ask_weight: Optional[Callable[[str], Optional[float]]] = None,
                 dispatcher=None, rules=None,
                 session_mode: Optional[Callable[[], str]] = None,
                 drain_serial: Optional[Callable[[float], None]] = None,
                 finish_behavior: Optional[Callable[[float], None]] = None,
                 confirm: Optional[Callable[[str, str], bool]] = None,
                 bar: bool = False,
                 procedure_problem: Optional[Callable[[], Optional[str]]] = None,
                 session_ended: Optional[Callable[[], None]] = None,
                 task_position: Optional[Callable[[], str]] = None):
        self._parent = parent
        # The camera-led Rig view arranges this panel as its bottom action bar
        # (docs/decisions/0330); same widgets and callbacks, other grid cells.
        self._bar = bar
        self.action_slot: Optional[ttk.Frame] = None
        self._camera = camera
        self._phase3 = phase3
        # Rules Shaping sessions (docs/decisions/0245). ``rules`` is the Rules
        # tab (rules_view.RulesControlView); ``session_mode`` returns the kind
        # of session Start should record ("phase3" / "rules" / "free" - the
        # Task tab's Procedure list). Without the getter every session is
        # a Phase 3 one, as before. ``confirm`` asks a yes/no question (title,
        # message) -> bool; it defaults to the operator dialog and a headless
        # caller / test injects its own answer, like ``ask_weight``.
        self._rules = rules
        self._session_mode_getter = session_mode
        # The Task tab's fresh procedure choice (docs/decisions/0332): why
        # Start cannot run yet (None = chosen), and the hook that clears the
        # choice once a session has stopped. Without them, no such check.
        self._procedure_problem = procedure_problem
        self._session_ended = session_ended
        # What the task uses for the rat's position (head or centre of mass),
        # shown beside Stage so it is seen before Start locks it
        # (docs/decisions/0335). None = no readout.
        self._task_position = task_position
        self._task_position_var = tk.StringVar(value="")
        self._start_blocked = False
        self._confirm = confirm
        self._drain_serial = drain_serial
        self._finish_behavior = finish_behavior
        self._stopping_at = None
        self._stop_note = None
        # What a Free Recording answers in place of a task tab
        # (docs/decisions/0284).
        self._free_task = task_interface.FreeTask()
        # The kind of session being recorded, fixed from Start to Stop.
        self._mode = session_meta.MODE_PHASE3
        # Last firmware MODE token seen on the serial stream ("" until one is):
        # a Rules Shaping session may only start in Free Roam.
        self._firmware_mode = ""
        self._send = send                 # callable(str) -> None (RigClient.send)
        # Shared reward dispatcher (reward_dispatcher.RewardDispatcher). Center
        # R2's declared liquid (ADR-0306) is pushed here as the active liquid so
        # per-fire volume accounting picks the matching calibration curve
        # (docs/decisions/0091). None -> the declaration is only recorded.
        self._dispatcher = dispatcher
        self._recordings_root = recordings_root or DEFAULT_RECORDINGS_ROOT
        # The recording choices of the session being recorded, fixed at Start
        # (docs/decisions/0316), and the temporary folder of an unsaved one.
        self._session_bench = False
        self._session_choices = recording_choices.DEFAULTS
        # ADR-0342: Stop resets the controls, not the result they describe.
        self._closed_header: Optional[dict] = None
        self._session_animal_input = ""
        self._session_trainer = ""
        self._unsaved_root: Optional[str] = None
        # The Phase 3 sessions recorded since the program opened, as their Stop
        # left them, and the current session's date and built summary: a later
        # Start for the same rat that day names them (docs/decisions/0285).
        self._earlier_sessions: list = []
        self._session_date: Optional[str] = None
        self._last_summary = None
        self._today_water_text = ""
        # Provider of the runtime bits the config snapshot can't read from a file:
        # ``{"files": {name: path}, "params": {...}}`` - extra files to copy (lens
        # calibration, active model) + live scalars (camera transform, tracker /
        # maze params). None -> the snapshot captures only the host/*.json files
        # (docs/decisions/0072).
        self._config_inputs = config_inputs
        # Provider of the behavior panel's Phase 3 locomotor/compliance snapshot
        # (behavior_stats.BehaviorSnapshot) for the end-of-session summary written
        # on Stop (docs/decisions/0071); None -> the summary omits that group.
        self._behavior_summary = behavior_summary
        # The single host-side animal-id source (the Task tab's shared field;
        # docs/decisions/0053). None -> rely on the ANIMAL-handshake fallback.
        self._animal_id = animal_id
        # How Start asks for the pre-session weight when the daily table has no row
        # (takes the animal id, returns grams or None to skip). Defaults to the
        # operator-facing modal; a headless caller/test injects a non-interactive
        # one so Start never blocks on a dialog (docs/decisions/0083).
        self._ask_weight = ask_weight
        # A titled panel matching the other Rig-view bottom-strip controls
        # (Training mode / Solenoid test / ...), placed in the right column under
        # the behavior readout; see docs/decisions/0048.
        self.frame = (ttk.Frame(parent) if bar else ttk.LabelFrame(
            parent,
            text=("Session  -  start/stop recording everything "
                  "(camera + task) under one id")))
        self._closed = False

        self._active = False
        self._failed_start_task = None  # pending handoff; never a recorded Stop
        # Background errors during the session (docs/decisions/0255): the
        # register position at Start, the parts already noted this session, and
        # the Due's dropped-line count since Start.
        self._err_mark = 0
        self._err_noted: set = set()
        self._txdrop = runtime_errors.TxDropWatch()
        # Wall-clock span of the Start->Stop session, surfaced to the Phase 3 stats
        # panel as its session clock (docs/decisions/0060). Reused pure core.
        self._session_timer = SessionTimer()
        self._session_id = ""
        self._session_dir: Optional[str] = None
        self._video_dir: Optional[str] = None
        self._manifest: Optional[SessionManifest] = None
        self._tracking_on = False      # this session's tracking file is open
        self._manifest_path: Optional[str] = None
        self._session_tags: Optional[session_meta.SessionTags] = None
        self._resolve_after: Optional[str] = None
        # Disk-space readout (docs/decisions/0151): a StringVar for the label text,
        # the label widget (so the poll can repaint its color), and the pending
        # after() id so close() can cancel the standalone poll loop.
        self._disk_var = tk.StringVar(value="Disk: ...")
        self._disk_label: Optional[ttk.Label] = None
        self._disk_after: Optional[str] = None
        # Session-cap alert on the Start/Stop button (docs/decisions/0190): the
        # after() id for the fast poll, and whether the button is currently in its
        # red "cap reached" state (so the poll only reconfigures on a change).
        self._cap_after: Optional[str] = None
        self._cap_btn_alert = False
        self._learned_animal = ""         # last animal id seen on the serial stream
        # Last firmware serial protocol version seen on the 0,PROTO handshake.
        # Recorded into the bundle as provenance - it fixes the S/L state
        # polarity convention (proto >= 8 corrected; see docs/decisions/0164).
        self._firmware_proto: Optional[int] = None
        # Firmware build identity from the VERSION reply (protocol v9,
        # docs/decisions/0193): the git short SHA compiled in + the build stamp,
        # so the bundle records which firmware BUILD produced it. The host requests
        # VERSION at Session Start (after PING); both stay None until a reply is
        # seen (pre-v9 firmware never sends one).
        self._firmware_git_sha: Optional[str] = None
        self._firmware_build: Optional[str] = None
        # The active session's config/format.json, so a firmware version that
        # arrives after Start can be filled in (docs/decisions/0200).
        self._format_path: Optional[str] = None
        # Canonical animal-id list (resources repo), loaded best-effort once so
        # Session Start can normalize/validate the entered id (docs/decisions/0075).
        # An empty (unavailable) registry when the resources repo is absent.
        self._animals = animals.load_registry()
        # Open handle for the per-session filtered serial file (None when idle).
        self._serial_file = None
        self._serial_path: Optional[str] = None
        # (port, pulse width ms, uL or None) of each sent Solenoid-test R2 press
        # during a recording, totalled into the summary's manual_water on Stop;
        # uL None = an uncalibrated valve. Collected at the press (operator_press)
        # rather than from the wire, because task and operator R2 fires echo
        # identically (docs/decisions/0084, 0307). Sent R1/R3 presses are only
        # counted. Both reset at each Start.
        self._operator_pulses: list = []
        self._operator_other_valves = 0
        # The same presses, every valve, with their firmware echo time, written
        # to task/manual_pulses_<id>.csv (docs/decisions/0257). None when idle.
        self._pulse_log: Optional[manual_pulse_log.ManualPulseLog] = None
        self._pulse_path: Optional[str] = None
        # Every valve command of the recording and the evidence for each, in
        # task/deliveries_<id>.csv; the shared dispatcher holds the same ledger
        # from Start to Stop (docs/decisions/0307). Manual presses go through
        # the dispatcher too, or a local one headless.
        self._ledger: Optional[deliveries.DeliveryLedger] = None
        self._deliveries_path: Optional[str] = None
        self._deliveries_written = -1
        # The closed ledger, classified at Stop for the summary's water
        # (docs/decisions/0309); None when the recording had no ledger.
        self._closed_account: Optional[reward_accounting.RewardAccount] = None
        self._closed_record: Optional[dict] = None
        self._local_valves = RewardDispatcher(None)
        # Whether the operator may press an uncalibrated reward valve during an
        # experimental recording; off at every Start and Stop (ADR-0307).
        self._allow_uncalibrated = False
        # Recordings started so far; the Solenoid test puts its width back to
        # one reward when this changes (docs/decisions/0333).
        self._start_count = 0
        self._idle_book_key = None
        self._idle_book: Optional[deliveries.ValveBook] = None
        # Operator notes for the current session as timestamped, editable entries
        # (docs/decisions/0074). The log buffers entries even before Start (so a
        # note jotted while setting up is not lost); on Start it is bound to a
        # summary/notes_<id>.jsonl file, rewritten atomically on every change, and
        # folded from disk into the summary on Stop.
        self._notelog = session_notes.NoteLog()
        self._notes_path: Optional[str] = None
        # Quiet confirmation of the latest Mark moment / Ctrl+Shift+N stamp,
        # cleared with the note log (docs/decisions/0329).
        self._mark_var = tk.StringVar(value="")
        # Per-file write-failure tracking (docs/decisions/0174), the session-shell
        # twin of Phase 3's ADR-0121 surface: a slot ("manifest"/"serial"/"summary"
        # /"notes"/"animal_state"/"session_meta") maps to the basename of a bundle
        # file whose last atomic write FAILED, so the status line can warn - by
        # name - that data is not on disk, instead of the old silent ``pass``.
        self._write_errors: dict = {}
        # Fault handling for the running session (docs/decisions/0318); all
        # reset at Start. ``_faults`` holds the latched loss of a behavioural
        # record; ``_video_wanted`` is "video is meant to be saving now", False
        # after a deliberate video-off.
        self._faults: Optional[fault_policy.SessionFaults] = None
        self._video_wanted = False
        self._video_lost_since_pause = False
        # Number of the segment the camera stopped by itself whose close
        # result nobody has asked for yet (ADR-0321); None when there is none.
        self._close_unclaimed: Optional[int] = None
        self._video_err_base: dict = {}
        self._fault_kinds: set = set()
        self._fault_pause_kind = ""
        self._fault_started_mono = 0.0
        self._plan_minutes: Optional[float] = None
        self._paused_s = 0.0
        self._paused_since: Optional[float] = None
        self._free_bytes: Optional[int] = None
        self._free_checked_mono = 0.0
        self._tracking_seen_on: Optional[bool] = None
        # The base status text (without the write-failure prefix) so the periodic
        # poll can re-render the warning over it without losing the live message.
        self._status_base: str = ""
        # User-defined intervention-tag vocabulary, persisted across sessions in
        # host/note_tags.json (docs/decisions/0074).
        self._tag_vocab = note_tags.load_tags(NOTE_TAGS_PATH)
        # The open notes popup (Toplevel), if any, so a second click focuses the
        # existing one instead of stacking duplicates.
        self._notes_win: Optional[tk.Toplevel] = None
        # Auto-event seam (docs/decisions/0111): Phase 3's trial-control overrides
        # (debias / de-alternation block edges, Skip) fire on its
        # ACTUATION thread, so they hand us intervention events through this
        # thread-safe queue rather than touching the note log directly. We drain it
        # on the Tk-thread session poll (_resolve_paths) and fold each into the note
        # log as an ``auto:`` NoteEntry. Manual rewards are noted at the press on
        # the Tk thread (operator_press), so they don't go through this queue.
        self._intervention_q: "queue.Queue[dict]" = queue.Queue()
        for tab in (self._phase3, self._rules):
            if tab is not None:
                self._ask(tab, tab.set_intervention_sink, None,
                          self._on_intervention_event)

        # A profile supplies the initial Trainer, not an ownership constraint
        # on attribution. Shared launches retain the sticky default (ADR-0342).
        meta_defaults = session_meta.resolve_defaults(
            paths.read_prefs(),
            session_meta.load_defaults(SESSION_META_DEFAULTS_PATH))
        self._trainer_var = tk.StringVar(
            value=paths.active_experimenter_profile_name() or meta_defaults.trainer)
        # Which liquid is in each reward valve (ADR-0306). Center R2 starts
        # from the remembered Reward choice until a grid has been saved.
        self._liquids = LiquidDeclarations(valve_liquids.from_prefs(
            paths.read_prefs(), meta_defaults.reward_type))
        self._prepared_liquid = None
        self._stage_var = tk.StringVar(value=self._derive_stage())
        self._stage_override_var = tk.StringVar(value="")
        # The stage written into this session's session_meta.json, repeated in
        # its session_settings_used.json (docs/decisions/0277).
        self._session_stage = ""
        # Read-only readout of the session mode (docs/decisions/0245); it and
        # the stage follow the Task tab's selector on the fast poll below.
        self._mode_var = tk.StringVar(value="")
        # The Bench / Test Run switch (docs/decisions/0254). Off at every
        # launch and never saved, so a forgotten switch can't outlive the day.
        self._bench_var = tk.BooleanVar(value=False)
        self._bench_cb: Optional[tk.Checkbutton] = None
        self._bench_banner: Optional[tk.Label] = None
        # Save session bundle and Record video (docs/decisions/0316), and the
        # notice shown after a session returned them to the defaults.
        self._save_var = tk.BooleanVar(value=True)
        self._video_var = tk.BooleanVar(value=True)
        self._save_cb: Optional[ttk.Checkbutton] = None
        self._video_cb: Optional[ttk.Checkbutton] = None
        self._reset_notice = ""
        # What the boxes showed after the last idle refresh, for after_change.
        self._idle_choices = recording_choices.DEFAULTS
        # Keep the dispatcher's active liquid in sync with center R2, live
        # and from the restored grid (docs/decisions/0091, 0306).
        self._liquids.add_listener(self._apply_active_liquid)
        self._apply_active_liquid()
        if hasattr(self._phase3, "bind_liquid"):
            # An empty or ambiguous declaration must reach preparation as-is,
            # not as the dispatcher's default liquid (ADR-0289).
            self._phase3.bind_liquid(self.reward_declaration())

        self._build_ui()
        # Standalone slow poll of the recordings drive's free space; runs whether
        # or not a session is active (docs/decisions/0151).
        self._schedule_disk_poll()
        # Fast poll mirroring the ADR-0190 session cap onto the Stop button so an
        # operator watching the Rig view is told to Stop (docs/decisions/0190).
        self._schedule_cap_poll()

    # ------------------------------------------------------------ module API
    def widget(self) -> tk.Widget:
        return self.frame

    def session_timing(self):
        """Immutable Start/Stop wall-clock span (session_timer.SessionTimerSnapshot)
        for the Phase 3 stats panel's session clock (docs/decisions/0060). Runs on
        the Tk thread like the rest of this panel, so no locking is needed."""
        return self._session_timer.snapshot(time.time())

    def is_active(self) -> bool:
        """Whether a session is recording (the mode bar locks Free Roam while
        it is; docs/decisions/0239)."""
        return self._active

    def marked_trial_indices(self) -> list:
        """0-based trial indices of the operator's notes (not automatic
        events) in the note log, for the ribbon's mark dots
        (docs/decisions/0330)."""
        return [e.trial_index for e in self._notelog.entries()
                if not e.is_auto() and e.trial_index is not None]

    def _show_last_session(self) -> bool:
        """Leave results up after Stop, never under a new animal or procedure."""
        if self._active or self._closed_header is None:
            return False
        if (self._animal_text() or self._learned_animal).strip() != self._session_animal_input:
            return False
        # Standalone panels have a mode getter but no procedure selector.
        return (self._unchosen() if self._procedure_problem is not None
                else self._selected_mode() == self._mode)

    def metrics_state(self):
        """Only this session's published cued results, never a preview (ADR-0342).

        A snapshot carries the task's activation instant, not the bundle ID.
        Activation follows the recording's t0, even before the first trial.
        """
        if (self._mode != session_meta.MODE_PHASE3 or self._manifest is None
                or not (self._active or self._show_last_session())):
            return None
        state = self._phase3.published_state()
        if (state is None or state.arm_mono is None
                or state.arm_mono < self._manifest.t0["mono"]):
            return None
        if self._active and not self.is_stopping() and state.finished:
            return None
        if not self._active and (
                not state.finished or state.arm_mono > self._manifest.t_end["mono"]):
            return None
        return state

    def header_state(self) -> dict:
        """Tk-thread readout only. Never latch a fault or change permission."""
        if self._active:
            if self._closed_header is not None:
                # Files closed, but after_stop still needs a retry. Stop stays
                # enabled; a badge dismissal cannot erase a writer failure.
                return dict(self._closed_header, active=True, stopping=True, files_closed=True)
            return self._recording_header(closed=False)
        if self._show_last_session():
            return dict(self._closed_header)
        choices = self._selected_choices()
        return {"active": False, "stopping": self.is_stopping(),
                "session_id": "", "mode": "" if self._unchosen() else self._selected_mode(),
                "trainer": self._trainer_var.get().strip(), "stage": self._stage_var.get(),
                "bench": choices.bench, "save": choices.save, "video": choices.video,
                "start_ts": None, "stop_ts": None, "paused": False, "faults": []}

    def _recording_header(self, *, closed: bool) -> dict:
        """Frozen identity, current writers and coverage history (ADR-0342)."""
        paused = False
        if not closed:
            try:
                paused = bool(self._session_task().is_paused())
            except Exception:
                paused = False
        failing = self._failing_sources()
        faults = set() if closed else set(self._fault_kinds)
        if ((self._faults and self._faults.halted)
                or failing & fault_policy.RECORD_SOURCES):
            faults.add(fault_policy.RECORD_LOST)
        segments = self._video_segments()
        video = bool(segments) if closed else self._video_wanted
        writer_error = bool(segments and failing & fault_policy.VIDEO_SOURCES)
        video_gap = writer_error or any(
            seg.get("ended_by") == "lost" or seg.get("close_incomplete") for seg in segments)
        stopping = not closed and self.is_stopping()
        if not closed:
            if video and (not self._video_open() or not self._owned_video() or writer_error):
                faults.add(fault_policy.VIDEO_LOST)
            else:
                # A retry can open a new segment before the next fault poll.
                faults.discard(fault_policy.VIDEO_LOST)
        timing = self.session_timing()
        return {"active": not closed, "stopping": stopping,
                "session_id": self._session_id, "mode": self._mode,
                "animal": self._manifest.animal, "trainer": self._session_trainer,
                "stage": self._session_stage, "bench": self._session_choices.bench,
                "save": self._session_choices.save, "save_error": bool(self._write_errors),
                "video": video, "video_gap": video_gap,
                "start_ts": timing.start_ts, "stop_ts": timing.stop_ts,
                "paused": paused, "faults": sorted(faults)}

    def command_permission(self):
        """Check the selected run at the socket, without touching widgets."""
        if not self._active or self.is_stopping() or self._mode == session_meta.MODE_FREE:
            return None
        if self._record_lost():
            return None     # a behavioural record is lost: no more automatic action
        return self._session_task().command_permission()

    def _record_lost(self) -> bool:
        """Whether a behavioural record has stopped saving in this session,
        checked against the failures known NOW rather than at the last poll
        (design section 9). Safe at the socket hand-off: no widget access."""
        faults = self._faults
        return faults is not None and faults.latch_record_loss(self._failing_sources())

    def is_stopping(self) -> bool:
        """Also read at the broker hand-off; no widget access here.

        Quit can be stopping either task before any recording exists.
        Keep the socket check closed until both workers hand back.
        """
        return (self._stopping_at is not None or self._failed_start_task is not None
                or task_interface.shutdown_pending(self._phase3, self._rules))

    def stop_active_session(self) -> bool:
        """Stop a recording session, if any, the way the Stop button does. The
        rig's shutdown calls this BEFORE the other modules close, so the summary
        and end anchor are written while the camera and Phase 3 still run
        (docs/decisions/0239). False means leave them open for a Stop retry."""
        if self._active:
            self._stop_session()
        return not self._active and self._finish_failed_start()

    # The Metrics tab's session strip (docs/decisions/0338) acts through these,
    # so its Stop and Mark moment are the Session panel's own.
    def request_stop(self) -> None:
        """Stop the recording session exactly as the Stop button does. Never
        starts one: Start stays on the Session panel."""
        if self._active:
            self._stop_session()

    def mark_moment(self) -> None:
        """The Mark moment button."""
        self._on_quick_stamp()

    def status_text(self) -> str:
        """The panel's status line, including refusals and fault messages."""
        try:
            return self._status_var.get()
        except tk.TclError:
            return ""

    def mark_text(self) -> str:
        """The last Mark moment confirmation shown beside the notes buttons."""
        try:
            return self._mark_var.get()
        except tk.TclError:
            return ""

    def apply(self, info) -> None:
        """Two jobs per serial line: (1) record handshake provenance - the last
        animal id seen on the ``ANIMAL`` handshake as a fallback (the Task tab's
        field is the primary source now; docs/decisions/0053) and the firmware
        serial protocol version from ``0,PROTO,<n>`` (stamped into the bundle to
        fix the S/L polarity convention; docs/decisions/0164) - and (2) while a
        session is active,
        append the SENSOR + CENTRAL-PORT lines to this session's filtered serial
        file (docs/decisions/0049). Reads the pre-parsed protocol.LineInfo
        (docs/decisions/0056). Runs on the Tk thread (the sole writer of that
        file), so no locking is needed.

        Note: reward water is NOT collected from the wire here. The firmware
        echoes both task and operator fires as REWARD,MANUAL (they are the same
        R<port>1,<ms> command), so the wire cannot attribute them; operator feeds
        are collected at their source instead (operator_press,
        docs/decisions/0084). Valve echoes only go to the delivery ledger, which
        credits each to the one command it can belong to (docs/decisions/0307)."""
        # The next Free or Rules Start needs the current board mode even
        # when this line is outside the recording (including a Stop retry).
        fw_mode = getattr(info, "mode", None)
        if fw_mode is not None:
            self._firmware_mode = str(fw_mode).upper()
        stamp = getattr(info, "recv_mono", None)
        if self.is_stopping() and self._manifest is not None and self._manifest.t_end:
            return  # retrying only the release of an already written bundle
        if self._active and stamp is not None:
            if self._stopping_at and stamp > self._stopping_at["mono"]:
                return
            if self._manifest is not None and stamp < self._manifest.t0["mono"]:
                return  # a delayed receipt from before this recording
        if info.animal:
            self._learned_animal = info.animal
        proto = protocol.proto_version_from(info.parsed)
        if proto is not None:
            self._firmware_proto = proto
        # VERSION reply (proto v9): record the firmware build identity for provenance.
        ver = protocol.version_info_from(info.parsed)
        if ver is not None:
            vproto, vsha, vbuild = ver
            if self._firmware_proto is None:
                self._firmware_proto = vproto
            self._firmware_git_sha = vsha
            self._firmware_build = vbuild
            # The reply lands a few ms after the VERSION we send at Start, i.e.
            # after the manifest's provenance was already collected/written; fold
            # it in and rewrite so the persisted manifest carries the build id.
            self._backfill_firmware_provenance()
        if proto is not None or ver is not None:
            self._backfill_format_manifest()
        # The Due's dropped-line count arrives after each STATUS the broker sends
        # on a quiet port; a rise during the session means lines were lost
        # (docs/decisions/0247, 0255). Counts between sessions are fed too, so
        # the last one before Start is the baseline.
        dropped = protocol.tx_dropped_from(info.parsed)
        if dropped is not None:
            rise = self._txdrop.feed(dropped)
            if rise and self._active:
                runtime_errors.report(
                    "firmware_txdrop",
                    f"{rise} more serial lines dropped by the Due "
                    f"({self._txdrop.dropped_since_reset} since Start)")
        # Capture the COMPLETE verbatim stream between Start and Stop into the
        # bundle (docs/decisions/0178): every line the session sees, not the old
        # sensor + central-port subset. The full stream keeps the cue echoes,
        # MODE/handshake and heartbeat an offline reader needs and costs only ~KB
        # per session over the filtered set. Stamped at host receipt (ADR-0175).
        if self._active and self._serial_file is not None and info.raw:
            self._write_serial(info.raw, recv_wall=info.recv_wall)
        if self._active and (info.sol is not None or info.reward is not None):
            self._valve_echo(info)
        elif self._active and self._ledger is not None \
                and getattr(info, "recv_wall", None) is not None:
            self._ledger.expire(info.recv_wall)

    def reward_declaration(self) -> LiquidDeclarations:
        """The valve grid shared with the preparation screens (ADR-0293, 0306)."""
        return self._liquids

    def _center_liquid(self) -> str:
        return self._liquids.get().center_label()

    def _apply_active_liquid(self, *_args) -> None:
        """Push center R2's liquid to the shared dispatcher so per-fire volume
        accounting uses the matching calibration curve (docs/decisions/0091).

        Called on every grid change and on Start. An empty valve falls back
        safely in reward_volume. A no-op with no dispatcher wired
        (headless/standalone)."""
        if self._dispatcher is None:
            return
        try:
            self._dispatcher.set_active_liquid(self._prepared_liquid or self._center_liquid())
        except Exception:
            pass

    # ------------------------------------------- manual valve presses (0307)
    @property
    def _valves(self):
        """The shared dispatcher, or a local one with no task (headless)."""
        return self._dispatcher if self._dispatcher is not None else self._local_valves

    def allow_uncalibrated(self) -> bool:
        return self._allow_uncalibrated

    def set_allow_uncalibrated(self, allow: bool) -> None:
        """The Solenoid-test toggle; it lasts until the next Start or Stop."""
        self._allow_uncalibrated = bool(allow)

    def start_count(self) -> int:
        """How many recordings Start has opened in this window."""
        return self._start_count

    def _experimental(self) -> bool:
        """A recording of a rat (any mode but a bench run)."""
        return self._active and not self._session_bench

    def _book(self) -> Optional[deliveries.ValveBook]:
        """The recording's frozen valve book, else one for the current grid
        and calibration file (for the panel's hint between recordings)."""
        if self._ledger is not None:
            return self._ledger.book
        path = reward_calibration.default_calibration_path()
        try:
            key = (self._liquids.get(), os.path.getmtime(path))
        except OSError:
            key = (self._liquids.get(), None)
        if key != self._idle_book_key:
            try:
                data = path.read_bytes() if key[1] is not None else None
            except OSError:
                data = None
            self._idle_book_key = key
            self._idle_book = deliveries.ValveBook(key[0], data)
        return self._idle_book

    def valve_blocked(self, port: int, sol: int) -> bool:
        """Whether the Solenoid-test button R<port><sol> is greyed out: an
        uncalibrated reward valve during an experimental recording, unless
        the operator allowed it. Drain and rinse are never blocked."""
        if not deliveries.is_reward_valve(sol) or not self._experimental() \
                or self._allow_uncalibrated:
            return False
        book = self._book()
        return not (book is not None and book.calibrated(port, sol))

    def valve_hint(self, ms: float) -> str:
        """What ``ms`` gives on each calibrated valve, for the pulse box."""
        try:
            book = self._book()
            return book.hint(ms) if book is not None else ""
        except Exception:
            return ""

    def _manual_refusal(self, port: int, sol: int) -> str:
        """Why a press may not be sent now, or "" (Tk thread and socket hand-off)."""
        name = f"R{port}{sol}"
        if self.is_stopping():
            return "NOT SENT - Stop incomplete. Finish Stop first."
        if not self._active or not deliveries.is_reward_valve(sol):
            return ""
        if self.valve_blocked(port, sol):
            return (f"{name} NOT SENT - uncalibrated valve during a recording; tick "
                    "'Allow uncalibrated reward valves' to use it (volume unknown)")
        if self._record_lost():
            return (f"{name} NOT SENT - a behavioural record stopped saving; no "
                    "reward in this session. Stop, then Start a new session.")
        failed = sorted(self._write_errors[s] for s in _MANUAL_RECORD_SLOTS
                        if s in self._write_errors)
        if failed:
            return (f"{name} NOT SENT - recording failed ({', '.join(failed)}); "
                    "no manual reward until it is fixed")
        return ""

    def reward_readout(self) -> tuple[Optional[reward_accounting.RewardAccount], str]:
        """Tk view of the ledger and, after Stop, its animal (ADR-0339).

        Keep the final estimate until Start, identified by the recording,
        even when the operator is already preparing another animal.
        """
        ledger = self._ledger
        if ledger is None:
            if self._active or self._manifest is None:
                return None, ""
            return self._closed_account, self._manifest.animal
        # Both layouts poll. Reclassify only when the ledger changes, and
        # never carry totals across Start even if the row counts match.
        key = self._start_count, ledger.version
        if getattr(self, "_readout_key", None) != key:
            rows = ledger.try_snapshot()
            if rows is None:
                return None, ""
            self._readout_account = reward_accounting.account(rows)
            self._readout_key = key
        return self._readout_account, ""

    def operator_press(self, port: int, sol: int, ms: int, *,
                       send: Callable[..., bool],
                       uncertain: Optional[Callable[[], bool]] = None) -> str:
        """One Solenoid-test press of R<port><sol> for ``ms``: check it, send it
        and, during a recording, record it (docs/decisions/0084, 0257, 0307).
        Returns the panel's status text, "" for a sent calibrated press.

        ``send(cmd, may_send=...)`` is the rig client's send; permission is
        rechecked under the socket lock, so Stop or a recording failure that
        lands in between still refuses it. Manual presses are allowed during a
        Pause. A write that failed part-way may have opened the valve: it is
        recorded as uncertain, counted as no water and never retried."""
        port, sol, ms = int(port), int(sol), int(ms)
        name = f"R{port}{sol}"
        refusal = self._manual_refusal(port, sol)
        if refusal:
            return refusal
        sid = self._session_id
        active = self._active

        def may_send() -> bool:
            return (self._active == active and self._session_id == sid
                    and not self._manual_refusal(port, sol))

        outcome, row = self._valves.manual(port, sol, ms, send=send,
                                           may_send=may_send, uncertain=uncertain)
        if outcome == deliveries.STOPPED:
            return self._manual_refusal(port, sol) or f"{name} NOT SENT"
        if active and self._pulse_log is not None:
            self._record_press(port, sol, ms, outcome, row)
        if outcome == deliveries.FAILED:
            return f"{name} NOT SENT (broker link down) - no pulse, no water counted"
        if outcome == deliveries.UNCERTAIN:
            return (f"{name} UNCERTAIN - write failed part-way, the valve may have "
                    "opened; not retried, no water counted")
        if deliveries.is_reward_valve(sol) and row is not None and not row.calibrated:
            return f"{name} sent - uncalibrated valve: liquid and volume unknown"
        return ""

    def _record_press(self, port, sol, ms, outcome, row) -> None:
        """Add one press to the manual-pulse file, manual_water and the notes."""
        calibrated = bool(row is not None and row.calibrated)
        ul = row.ul if row is not None else None
        liquid = row.liquid if row is not None else None
        counted = sol == MANUAL_REWARD_SOL and outcome == deliveries.SENT
        trial = self._current_trial_index()
        press = self._pulse_log.add(
            host_iso=self._now_iso(), port=port, sol=sol, pulse_ms=ms,
            counted=counted, ul=ul, trial=trial + 1 if trial is not None else None,
            liquid=liquid, calibrated=calibrated, outcome=outcome,
            delivery=row.delivery if row is not None else None)
        if row is not None:
            log = self._pulse_log

            def acked(r, press=press.press, log=log):
                if self._pulse_log is log and log.acked(press, r.fw_ms):
                    self._write_pulse_log()
            row.on_ack = acked
        self._write_pulse_log()
        self._write_deliveries()
        if not deliveries.is_reward_valve(sol) or outcome == deliveries.FAILED:
            return
        if counted:
            self._operator_pulses.append((port, float(ms), ul if calibrated else None))
        elif outcome == deliveries.SENT:
            self._operator_other_valves += 1
        if outcome == deliveries.UNCERTAIN:
            what = "write failed part-way, the valve may have opened; no water counted"
        elif calibrated and ul is not None:
            what = f"{ul:.0f} uL {reward_calibration.liquid_label(liquid)}"
        else:
            what = "uncalibrated valve, liquid and volume unknown"
        self._add_auto_note(session_notes.AUTO_MANUAL_REWARD,
                            f"manual reward R{port}{sol} {float(ms):.0f} ms "
                            f"(port {port}; {what})")

    def _valve_echo(self, info) -> None:
        """Hand a ``SOL`` or ``REWARD,<port>,MANUAL`` echo to the delivery
        ledger (docs/decisions/0307)."""
        if self._ledger is None or info.parsed is None or info.parsed.ms is None:
            return
        fields = info.parsed.fields
        if info.sol is not None:
            port, sol = info.sol
            dur = fields[2].strip() if len(fields) > 2 else ""
            dur_ms = int(dur) if dur.isdigit() else None
        else:
            manual, dur_ms = info.reward
            first = fields[0].strip() if fields else ""
            if not manual or not first.isdigit():
                return
            port, sol = int(first), MANUAL_REWARD_SOL
        self._ledger.echo(port, sol, dur_ms, info.parsed.ms,
                          getattr(info, "recv_wall", None))
        self._write_deliveries()

    def _write_deliveries(self, *, force: bool = False) -> None:
        """Rewrite task/deliveries_<id>.csv when the ledger changed (Tk thread)."""
        ledger, path = self._ledger, self._deliveries_path
        if ledger is None or path is None:
            return
        if not force and ledger.version == self._deliveries_written:
            return
        version = ledger.version
        try:
            self._atomic_write(path, ledger.render())
        except OSError as exc:
            self._record_write_result("deliveries", path, exc)
        else:
            self._deliveries_written = version
            self._record_write_result("deliveries", path, None)

    def _open_deliveries(self, task_dir: str, config_dir: str, prepared) -> None:
        """Freeze the valve book and bind a fresh ledger to the dispatcher."""
        data = dict(prepared.proposed.inputs).get("reward_calibration.csv") \
            if prepared else None
        if data is None:
            for path in (os.path.join(config_dir, "reward_calibration.csv"),
                         reward_calibration.default_calibration_path()):
                try:
                    with open(path, "rb") as fh:
                        data = fh.read()
                    break
                except OSError:
                    continue
        book = deliveries.ValveBook(self._liquids.get(), data)
        self._ledger = deliveries.DeliveryLedger(self._session_id, book)
        self._deliveries_path = os.path.join(
            task_dir, deliveries.filename(self._session_id))
        self._deliveries_written = -1
        self._write_deliveries(force=True)
        self._set_stream_path(DELIVERIES_STREAM_KEY, self._deliveries_path)
        self._valves.set_ledger(self._ledger)

    def _close_deliveries(self) -> None:
        """At Stop (or a failed Start): nothing more is owed an echo. Keeps
        what the ledger held and whether that reached disk for the summary's
        ``delivery_record`` (docs/decisions/0313)."""
        self._closed_account = None
        self._closed_record = None
        if self._ledger is not None:
            self._valves.set_ledger(None)
            self._ledger.finish()
            self._write_deliveries(force=True)
            rows = self._ledger.rows()
            self._closed_account = reward_accounting.account(rows)
            self._closed_record = session_summary.delivery_record_block(
                rows, saved="deliveries" not in self._write_errors,
                task_from_ledger=self._dispatcher is not None)
        self._ledger = None
        self._deliveries_path = None

    def _write_pulse_log(self) -> None:
        if self._pulse_log is None or self._pulse_path is None:
            return
        try:
            self._atomic_write(self._pulse_path, self._pulse_log.render())
        except OSError as exc:
            self._record_write_result("manual_pulses", self._pulse_path, exc)
        else:
            self._record_write_result("manual_pulses", self._pulse_path, None)

    def close(self) -> None:
        if not self.stop_active_session():
            return
        self._closed = True
        if self._resolve_after is not None:
            try:
                self.frame.after_cancel(self._resolve_after)
            except tk.TclError:
                pass
            self._resolve_after = None
        if self._disk_after is not None:
            try:
                self.frame.after_cancel(self._disk_after)
            except tk.TclError:
                pass
            self._disk_after = None
        if self._cap_after is not None:
            try:
                self.frame.after_cancel(self._cap_after)
            except tk.TclError:
                pass
            self._cap_after = None
        self._close_serial()

    # -------------------------------------------------------- disk-space UI
    def _recordings_drive_path(self) -> str:
        """The nearest EXISTING folder at/above the recordings root, so
        ``shutil.disk_usage`` can measure the drive even before the session tree
        is created. Walks up parents; falls back to the drive root."""
        path = self._recordings_root
        while path and not os.path.isdir(path):
            parent = os.path.dirname(path)
            if not parent or parent == path:
                break
            path = parent
        return path or os.path.abspath(os.sep)

    def _update_disk_free(self) -> None:
        """Measure free space on the recordings drive and paint the readout red
        below the operator's threshold (docs/decisions/0151). Best-effort: any
        measurement error shows as "unknown" rather than crashing the panel."""
        try:
            free_bytes: Optional[int] = shutil.disk_usage(
                self._recordings_drive_path()).free
        except OSError:
            free_bytes = None
        status = disk_space.disk_status(free_bytes, paths.low_disk_warn_gb())
        self._disk_var.set(status.text)
        if self._disk_label is not None:
            try:
                self._disk_label.config(
                    foreground=_DISK_FG_LOW if status.is_low else _DISK_FG_OK)
            except tk.TclError:
                pass

    def _schedule_disk_poll(self) -> None:
        """Self-rescheduling slow poll of the recordings drive's free space; runs
        regardless of session state until the panel is closed."""
        if self._closed:
            return
        try:
            self._update_disk_free()
        finally:
            try:
                self._disk_after = self.frame.after(
                    DISK_POLL_INTERVAL_MS, self._schedule_disk_poll)
            except tk.TclError:
                self._disk_after = None

    def _schedule_cap_poll(self) -> None:
        """Self-rescheduling fast poll that mirrors the ADR-0190 session cap onto
        the Start/Stop button (docs/decisions/0190). Runs until the panel closes."""
        if self._closed:
            return
        try:
            self._update_cap_alert()
            self._update_start_ready()
            self._refresh_mode_readout()
            # Faults first: a pause must withdraw task permission before any
            # note is saved, since a write can block on a failing drive
            # (ADR-0321).
            try:
                self._poll_faults()
            except Exception as exc:        # never break the poll chain
                runtime_errors.report("session_faults", exc)
            self._note_new_rig_errors()
        finally:
            try:
                self._cap_after = self.frame.after(
                    CAP_ALERT_POLL_MS, self._schedule_cap_poll)
            except tk.TclError:
                self._cap_after = None

    def _note_new_rig_errors(self) -> None:
        """While recording, add one session note for each background part that
        first reported an error since Start (docs/decisions/0255): a failed file
        write as ``auto:write_failed``, anything else as ``auto:rig_error``. The
        red badge in Experiment Control shows the running counts."""
        if not self._active:
            return
        for err in runtime_errors.new_since(self._err_mark):
            if err.source in self._err_noted:
                continue
            self._err_noted.add(err.source)
            tag = (session_notes.AUTO_WRITE_FAILED
                   if err.kind == runtime_errors.KIND_WRITE
                   else session_notes.AUTO_RIG_ERROR)
            try:
                self._add_auto_note(tag, f"{err.source}: {err.first_text}")
            except Exception:
                pass

    def _note_task_data_missing(self, mode: str) -> None:
        """Note on the session that the summary has no task data because the
        task tab's summary answer raised (docs/decisions/0265); the error
        itself is noted first."""
        self._note_new_rig_errors()
        try:
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                session_start.task_data_missing_text(mode))
        except Exception:
            pass

    def _update_cap_alert(self) -> None:
        """Turn the Start/Stop button red + loud while a session is active AND
        its limit has fired - the Phase 3 cap (docs/decisions/0190) or a Rules
        Shaping profile's session limit (docs/decisions/0273); restore it
        otherwise. Only reconfigures on a state change (idempotent per tick).
        The Rig-view banner does the same; this points at the button to
        click. Asks the recorded task's ``limit_reached`` (docs/decisions/0265)."""
        task = self._session_task()
        capped = bool(self._active
                      and self._ask(task, task.limit_reached, None))
        if capped == self._cap_btn_alert:
            return
        self._cap_btn_alert = capped
        try:
            if capped:
                self._start_btn.configure(
                    text="STOP SESSION - cap reached", style="Cap.TButton")
            else:
                # Back to the normal label for the current phase + default style.
                self._start_btn.configure(
                    text="Stop session" if self._active else "Start session",
                    style=SESSION_BUTTON_STYLE)
        except tk.TclError:
            pass

    def _missing_procedure(self) -> Optional[str]:
        """Why the next Start has no procedure, or None (docs/decisions/0332)."""
        if self._procedure_problem is None:
            return None
        try:
            return self._procedure_problem()
        except Exception as exc:
            return f"The Task tab's procedure choice could not be read: {exc}"

    def _unchosen(self) -> bool:
        """Idle with no procedure chosen for the next Start."""
        return not self._active and self._missing_procedure() is not None

    def _update_start_ready(self) -> None:
        """Disable Start, never Stop, while no procedure is chosen."""
        blocked = self._unchosen()
        if blocked == self._start_blocked:
            return
        self._start_blocked = blocked
        try:
            self._start_btn.state(["disabled" if blocked else "!disabled"])
        except tk.TclError:
            pass

    # ------------------------------------------------------- session mode
    # Which kind of session this panel records (docs/decisions/0245).
    def _selected_mode(self) -> str:
        """The mode the NEXT Start would record: the Task tab's Procedure
        list, through the injected getter. Phase 3 without a getter, or
        for anything that is not a mode this panel can record."""
        if self._session_mode_getter is None:
            return session_meta.MODE_PHASE3
        try:
            mode = self._session_mode_getter()
        except Exception:
            return session_meta.MODE_PHASE3
        return (mode if mode in (session_meta.MODE_PHASE3,
                                 session_meta.MODE_RULES,
                                 session_meta.MODE_FREE)
                else session_meta.MODE_PHASE3)

    def _display_mode(self) -> str:
        """The mode to show and act on right now: the recording session's own
        mode while one is active, else what the next Start would record."""
        return self._mode if self._active else self._selected_mode()

    def _refresh_mode_readout(self) -> None:
        """Keep the read-only Mode readout and the auto-derived Stage in step
        with the Task tab's selector and the active Rules profile. Both are
        left alone while a session records: its mode and stage were fixed at
        Start. Only touches a variable whose text changed."""
        try:
            mode = self._display_mode()
            unchosen = self._unchosen()
            text = (("Mode: no procedure chosen" if unchosen
                     else f"Mode: {session_start.session_mode_label(mode)}")
                    + recording_choices.mode_suffix(self._display_choices()))
            if self._mode_var.get() != text:
                self._mode_var.set(text)
            if self._task_position is not None:
                try:
                    pos = self._task_position()
                except Exception:
                    pos = "Task position: unknown"
                if ((self._active or self.is_stopping())
                        and not pos.endswith(" - locked until Stop")):
                    pos += " - locked until Stop"
                if self._task_position_var.get() != pos:
                    self._task_position_var.set(pos)
            if not self._active:
                stage = "" if unchosen else self._derive_stage(mode)
                if self._stage_var.get() != stage:
                    self._stage_var.set(stage)
        except tk.TclError:
            pass

    # ------------------------------------------------- bench / test run
    def _display_bench(self) -> bool:
        """Whether the session being recorded is a bench run, else whether the
        next Start would be one (docs/decisions/0254)."""
        return self._display_choices().bench

    def _selected_choices(self) -> recording_choices.Choices:
        """What the next Start would record (docs/decisions/0316)."""
        try:
            return recording_choices.resolve(
                self._bench_var.get(), self._save_var.get(), self._video_var.get())
        except tk.TclError:
            return recording_choices.DEFAULTS

    def _display_choices(self) -> recording_choices.Choices:
        """The recording session's own choices while one is active."""
        return self._session_choices if self._active else self._selected_choices()

    def _bench_root(self) -> str:
        """The folder bench runs are written to: ``bench_tests`` beside the
        recordings root, which no records tool scans (docs/decisions/0254).
        Derived each time, so it follows a Storage-dialog folder change."""
        parent = os.path.dirname(os.path.normpath(self._recordings_root))
        return os.path.join(parent, BENCH_TESTS_SUBDIR)

    def _on_choice_changed(self) -> None:
        """A recording box was clicked while idle: the boxes now show what the
        next Start records, so the post-session notice no longer applies."""
        if not self._active:
            self._reset_notice = ""
            try:
                new = recording_choices.after_change(
                    self._idle_choices, self._bench_var.get(),
                    self._save_var.get(), self._video_var.get())
                self._video_var.set(new.video)
            except tk.TclError:
                pass
        self._refresh_bench_banner()

    def _refresh_bench_banner(self) -> None:
        """Show the bench label (or the post-session notice) and keep the three
        recording boxes consistent: experiments save, video needs saving, type
        and saving are locked while a session records (docs/decisions/0316)."""
        if not self._active:
            selected = self._selected_choices()
            try:
                if self._save_var.get() != selected.save:
                    self._save_var.set(selected.save)
                if self._video_var.get() != selected.video:
                    self._video_var.set(selected.video)
            except tk.TclError:
                pass
            self._idle_choices = selected
        shown = self._display_choices()
        try:
            if self._bench_banner is not None:
                text = recording_choices.banner(shown)
                colour = _BENCH_BG
                if not text and not self._active and self._reset_notice:
                    text, colour = self._reset_notice, _NOTICE_BG
                if text:
                    self._bench_banner.configure(text=text, bg=colour)
                    self._bench_banner.grid(row=4, column=0, columnspan=4,
                                            sticky="we", padx=6, pady=(0, 4))
                else:
                    self._bench_banner.grid_remove()
            if self._bench_cb is not None:
                self._bench_cb.configure(
                    state="disabled" if self._active else "normal")
            if self._save_cb is not None:
                self._save_cb.configure(state="normal" if recording_choices.can_edit_save(
                    shown, self._active) else "disabled")
            if self._video_cb is not None:
                self._video_cb.configure(state="normal" if recording_choices.can_edit_video(
                    shown, self._active, self.is_stopping()) else "disabled")
        except tk.TclError:
            pass
        self._refresh_mode_readout()

    def _reset_choices(self, finished: recording_choices.Choices) -> None:
        """After a completed session: back to Experimental, saving, video on,
        with a visible notice when that changed anything (docs/decisions/0316)."""
        defaults = recording_choices.DEFAULTS
        try:
            self._bench_var.set(defaults.bench)
            self._save_var.set(defaults.save)
            self._video_var.set(defaults.video)
        except tk.TclError:
            pass
        self._reset_notice = recording_choices.reset_notice(finished)

    def _confirm_bench_run(self, raw_animal: str, save: bool = True) -> bool:
        """With the switch on and an Animal ID the roster knows (retired rats
        included), ask before recording: a real session saved as a bench run
        is missing from the records and the water total (docs/decisions/0254);
        an unsaved one leaves nothing at all (ADR-0316). Other ids (``000``,
        blank, unknown) start without asking."""
        canonical = (self._current_registry().normalize(raw_animal)
                     if raw_animal else None)
        if canonical is None:
            return True
        title = "Session - Bench / Test Run"
        kept = ("it is saved to bench_tests and left out of the records, "
                "the water total and DLC." if save else
                "NOTHING is saved - no bundle, no video and no record of "
                "any water given - and nothing is kept after Stop.")
        message = (f"Bench / Test Run is ticked, but the Animal ID is rat "
                   f"{canonical}.\n\n"
                   f"This run will NOT count as a session for rat {canonical}: "
                   f"{kept}\n\nStart the bench run?\n"
                   "(No = don't start; nothing is recorded. Untick Bench / "
                   "Test Run for a real session.)")
        if self._confirm is not None:
            return bool(self._confirm(title, message))
        try:
            return bool(messagebox.askyesno(title, message, parent=self.frame,
                                            default=messagebox.NO))
        except tk.TclError:
            return False

    def _confirm_no_profile(self, message: str) -> bool:
        """Ask the no-profile question (docs/decisions/0319); default No."""
        title = "Session - no experimenter profile"
        if self._confirm is not None:
            return bool(self._confirm(title, message))
        try:
            return bool(messagebox.askyesno(title, message, parent=self.frame,
                                            default=messagebox.NO))
        except tk.TclError:
            return False

    # ------------------------------------------------------- task tab
    # What the panel asks the task tab is one written list,
    # task_interface.SessionTask (docs/decisions/0265).
    def _task(self, mode: str):
        """The task tab that records sessions of ``mode`` - the Phase 3 or
        the Rules tab - or the stand-in that answers for a tab not there. A
        Free Recording runs no task tab (docs/decisions/0284)."""
        if mode == session_meta.MODE_FREE:
            return self._free_task
        tab = self._rules if mode == session_meta.MODE_RULES else self._phase3
        return task_interface.NoTask(mode) if tab is None else tab

    def _session_task(self):
        """The task tab of the session being recorded (or just stopped)."""
        return self._task(self._mode)

    def _report_task_error(self, task, exc: BaseException, what: str) -> None:
        """An error inside a task tab's answer: on the red badge under the
        tab's source, then into a session note by the usual error poll."""
        runtime_errors.report(
            task_interface.TASK_ERROR_SOURCE.get(task.mode, task.mode), exc,
            prefix=f"{what}: ")

    def _ask(self, task, call, default, *args, **kwargs):
        """``call(*args, **kwargs)`` - one of ``task``'s answers - or
        ``default`` when it raises, after reporting the error, so Start and
        Stop finish (docs/decisions/0265)."""
        try:
            return call(*args, **kwargs)
        except Exception as exc:
            self._report_task_error(task, exc, getattr(call, "__name__", "?"))
            return default

    @staticmethod
    def _task_error_counts() -> dict:
        """``{source: count}`` of the task tabs' badge entries now."""
        sources = set(task_interface.TASK_ERROR_SOURCE.values())
        return {e.source: e.count for e in runtime_errors.entries()
                if e.source in sources}

    def _bind_task(self, task, task_dir: str,
                   session_t0: Optional[dict] = None) -> None:
        """Require the actual files in this folder, not just a queued bind."""
        try:
            task.set_session_context(self._session_id, out_dir=task_dir,
                                     session_t0=session_t0)
        except Exception as exc:
            self._report_task_error(task, exc, "set_session_context")
            raise
        files = task.stream_paths()
        required = (("rules_task",) if task.mode == session_meta.MODE_RULES else
                    ("phase3_task", "phase3_excursions"))
        for name in required:
            path = files.get(name)
            if not path or not path_within_session(path, task_dir) or not os.path.isfile(path):
                raise OSError(f"Missing {name} file in {task_dir}")
            self._set_stream_path(name, path)

    def _show_refusal(self, refusal) -> None:
        self._status_var.set(refusal.status)
        messagebox.showwarning(refusal.title, refusal.message)

    def _open_storage_dialog(self) -> None:
        """Popup to view/change the recordings base folder AND the low-disk
        warning threshold, both persisted in rig_prefs.json (docs/decisions/0151).
        A folder change is refused mid-session (bundles are being written); a
        threshold change is always allowed."""
        dlg = tk.Toplevel(self.frame)
        dlg.title("Storage")
        dlg.transient(self.frame.winfo_toplevel())

        # Current base folder is the single source of truth (paths.camera_output_dir);
        # session bundles live under <base>/phase3_recordings (ADR-0088/0049).
        base_var = tk.StringVar(value=str(paths.camera_output_dir()))
        warn_var = tk.StringVar(value=f"{paths.low_disk_warn_gb():g}")

        pad = {"padx": 8, "pady": 4}
        frm = ttk.Frame(dlg)
        frm.pack(fill="both", expand=True)

        # Under an experimenter profile its file owns the folder
        # (docs/decisions/0319); only the warning threshold can change here.
        profile = paths.active_experimenter_profile_name()
        ttk.Label(frm, text="Recordings folder (base):" if not profile else
                  f"Recordings folder (base), from experimenter profile "
                  f"{profile}:").grid(
            row=0, column=0, columnspan=3, sticky="w", **pad)
        ttk.Entry(frm, textvariable=base_var, width=48,
                  state="readonly" if profile else "normal").grid(
            row=1, column=0, columnspan=2, sticky="we", padx=8)

        def _browse() -> None:
            chosen = filedialog.askdirectory(
                parent=dlg, initialdir=base_var.get() or None,
                title="Choose recordings base folder")
            if chosen:
                base_var.set(chosen)

        ttk.Button(frm, text="Browse...", command=_browse,
                   state="disabled" if profile else "normal").grid(
            row=1, column=2, padx=(4, 8))
        ttk.Label(frm, text="Session bundles are written under "
                            "<folder>\\phase3_recordings; Bench / Test Runs "
                            "under <folder>\\bench_tests.",
                  font=("TkDefaultFont", 8), foreground="#777").grid(
            row=2, column=0, columnspan=3, sticky="w", **pad)

        ttk.Separator(frm, orient="horizontal").grid(
            row=3, column=0, columnspan=3, sticky="we", padx=8, pady=(2, 2))

        ttk.Label(frm, text="Warn when free space below (GB):").grid(
            row=4, column=0, sticky="w", **pad)
        ttk.Entry(frm, textvariable=warn_var, width=8).grid(
            row=4, column=1, sticky="w", padx=(0, 8))

        note = ("A folder change applies to the NEXT session (this session keeps "
                "writing where it started) and fully to camera/tools on the next "
                "launch." if not profile else
                f"To change the folder, edit host/experimenter_profiles/"
                f"{profile}.json and restart from the shortcut.")
        ttk.Label(frm, text=note, font=("TkDefaultFont", 8), foreground="#777",
                  wraplength=380, justify="left").grid(
            row=5, column=0, columnspan=3, sticky="w", **pad)

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=3, sticky="e", **pad)

        def _save() -> None:
            # Threshold first (always allowed, even mid-session).
            raw = warn_var.get().strip()
            try:
                warn_gb = float(raw)
                if warn_gb <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showwarning(
                    "Storage", "Enter a positive number of GB for the warning "
                    "threshold.", parent=dlg)
                return
            paths.set_low_disk_warn_gb(warn_gb)

            # Folder change: only if it actually changed, and never mid-session.
            new_base = base_var.get().strip()
            old_base = str(paths.camera_output_dir())
            if new_base and not profile and os.path.normcase(os.path.normpath(new_base)) != \
                    os.path.normcase(os.path.normpath(old_base)):
                if self._active:
                    messagebox.showwarning(
                        "Storage", "Can't change the recordings folder while a "
                        "session is running. The warning threshold was saved.",
                        parent=dlg)
                    self._update_disk_free()
                    dlg.destroy()
                    return
                paths.set_recordings_base(new_base)
                # Point the live panel at the new base so the NEXT session and the
                # disk readout use it immediately, without a restart.
                self._recordings_root = os.path.join(new_base, "phase3_recordings")
            self._update_disk_free()
            dlg.destroy()

        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(
            side="right", padx=(4, 0))
        ttk.Button(btns, text="Save", command=_save).pack(side="right")

        frm.columnconfigure(0, weight=1)
        dlg.bind("<Escape>", lambda _e: dlg.destroy())
        try:
            dlg.grab_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        """Compact Start/Stop control with a status line below, sized to sit in
        the Rig view bottom strip beside Training mode. The animal id comes from
        the Task tab's single shared field (docs/decisions/0053), not here. Start
        validates the selected preview before creating any files (ADR-0299)."""
        root = self.frame

        # Start/Stop is the one session control, so it is drawn larger and bold
        # to stand apart from the panel's other buttons (docs/decisions/0329).
        # A red variant is used only while the ADR-0190 session cap has fired
        # (docs/decisions/0190). The reliable signal is the button TEXT; the
        # colour is best-effort (some Windows ttk themes ignore button fill), so
        # both are set together in _update_cap_alert.
        try:
            style = ttk.Style(root)
            style.configure(SESSION_BUTTON_STYLE,
                            font=("TkDefaultFont", 11, "bold"), padding=(10, 4))
            style.configure(
                "Cap.TButton", foreground="#b00020",
                font=("TkDefaultFont", 11, "bold"), padding=(10, 4))
        except tk.TclError:
            pass
        self._start_btn = ttk.Button(root, text="Start session",
                                     style=SESSION_BUTTON_STYLE,
                                     command=self._on_toggle)
        self._start_btn.grid(row=0, column=0, sticky="w", padx=6, pady=4)
        id_hint = ttk.Label(root, text="(animal id from the Task tab)",
                            font=("TkDefaultFont", 8))
        id_hint.grid(row=0, column=1, sticky="w", padx=(4, 6), pady=4)
        # A popup for operator notes rather than an inline box: the Rig view is
        # already at the monitor's full height, so the notes UI must add no rows
        # (docs/decisions/0073/0074). Notes are timestamped entries folded into
        # the summary on Stop; the button label shows the running count.
        notes_box = ttk.Frame(root)
        notes_box.grid(row=0, column=2, sticky="e", padx=(4, 6), pady=4)
        # One click stamps an empty note, exactly like Ctrl+Shift+N (which needs
        # keyboard focus in this window, unreliable over Remote Desktop); the
        # text can be filled in later in Notes... (docs/decisions/0074, 0329).
        mark_btn = ttk.Button(notes_box, text="Mark moment",
                              command=self._on_quick_stamp)
        mark_btn.pack(side="left", padx=(0, 4))
        tip(mark_btn, "session.mark")
        self._notes_btn = ttk.Button(notes_box, text="Notes...", width=10,
                                     command=self._open_notes_dialog)
        self._notes_btn.pack(side="left")
        # Rig-wide notes (the rig / all rats, not this session; ADR-0235) go to
        # the resources repo's rig log, beside the session Notes button.
        ttk.Button(notes_box, text="Rig note...", width=10,
                   command=self._open_rig_note_dialog).pack(side="left",
                                                            padx=(4, 0))
        ttk.Label(notes_box, textvariable=self._mark_var, width=24,
                  font=("TkDefaultFont", 8)).pack(side="left", padx=(6, 0))

        self._status_var = tk.StringVar(value="session: off")
        status_lbl = ttk.Label(root, textvariable=self._status_var, anchor="w",
                               wraplength=360, justify="left")
        status_lbl.grid(
            row=1, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))

        # Sticky metadata row (trainer + auto-derived stage with an optional
        # sub-stage override), kept to a single grid row so the full-height
        # Rig view gains minimal height (docs/decisions/0079). The small
        # widgets pack inside a sub-frame; the trainer persists across
        # sessions, stage is re-derived each time.
        meta = ttk.Frame(root)
        meta.grid(row=2, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))
        ttk.Label(meta, text="Trainer",
                  font=("TkDefaultFont", 8)).pack(side="left")
        ttk.Entry(meta, textvariable=self._trainer_var, width=8).pack(
            side="left", padx=(2, 8))
        # The reward liquids are declared per valve on the Task tab (ADR-0306).
        ttk.Label(meta, text="Stage",
                  font=("TkDefaultFont", 8)).pack(side="left")
        ttk.Label(meta, textvariable=self._stage_var,
                  font=("TkDefaultFont", 8, "italic")).pack(
            side="left", padx=(2, 2))
        ttk.Combobox(meta, textvariable=self._stage_override_var,
                     values=STAGE_OVERRIDE_CHOICES, width=11).pack(
            side="left", padx=(2, 0))
        if self._task_position is not None:
            pos_lbl = ttk.Label(meta, textvariable=self._task_position_var,
                                font=("TkDefaultFont", 8, "bold"))
            pos_lbl.pack(side="left", padx=(12, 0))
            tip(pos_lbl, "session.task_position")

        # Free-space readout for the recordings drive + a Storage... popup to
        # change where bundles are saved and the low-space warning threshold. Kept
        # to one grid row so the full-height Rig view gains minimal height
        # (docs/decisions/0073/0079/0151). The label color flips to red below the
        # threshold; the poll (started in __init__) keeps both current.
        storage = ttk.Frame(root)
        storage.grid(row=3, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))
        self._disk_label = ttk.Label(storage, textvariable=self._disk_var,
                                     font=("TkDefaultFont", 8))
        self._disk_label.pack(side="left")
        ttk.Button(storage, text="Storage...", width=10,
                   command=self._open_storage_dialog).pack(side="left", padx=(8, 0))
        # Read-only session mode (docs/decisions/0245): what Start will record,
        # chosen with the Task tab's Procedure list. Shares this row so
        # the panel gains no height.
        ttk.Label(storage, textvariable=self._mode_var,
                  font=("TkDefaultFont", 8, "bold")).pack(side="left",
                                                          padx=(12, 0))
        # Bench / Test Run switch (docs/decisions/0254): a classic Tk widget,
        # because Windows ttk themes ignore background colours. The banner row
        # below appears only while it is ticked.
        self._bench_cb = tk.Checkbutton(
            storage, text="Bench / Test Run", variable=self._bench_var,
            command=self._on_choice_changed, bg=_BENCH_BG,
            activebackground=_BENCH_BG, font=("TkDefaultFont", 8, "bold"))
        self._bench_cb.pack(side="left", padx=(12, 0))
        # Save session bundle (bench only) and Record video, live during a
        # saved session (docs/decisions/0316).
        self._save_cb = ttk.Checkbutton(
            storage, text="Save bundle", variable=self._save_var,
            command=self._on_choice_changed)
        self._save_cb.pack(side="left", padx=(6, 0))
        self._video_cb = ttk.Checkbutton(
            storage, text="Record video", variable=self._video_var,
            command=self._on_video_toggle)
        self._video_cb.pack(side="left", padx=(6, 0))
        self._bench_banner = tk.Label(
            root, bg=_BENCH_BG, font=("TkDefaultFont", 9, "bold"),
            anchor="w", justify="left", wraplength=360, text="")
        if self._bar:
            # Action bar: notes on the left, the status in the stretch, then
            # the owner's slot (manual reward, trial controls) and Start/Stop at
            # the right edge; the sticky settings fill the row below. The
            # header shows the animal, so the id hint is dropped.
            id_hint.grid_remove()
            notes_box.grid(row=0, column=0, sticky="w", padx=6, pady=4)
            status_lbl.configure(wraplength=560)
            status_lbl.grid(row=0, column=1, columnspan=1, sticky="w",
                            padx=6, pady=4)
            self.action_slot = ttk.Frame(root)
            self.action_slot.grid(row=0, column=2, sticky="e", padx=4, pady=4)
            self._start_btn.grid(row=0, column=3, sticky="e", padx=6, pady=4)
            meta.grid(row=1, column=0, columnspan=1, sticky="w", padx=6,
                      pady=(0, 4))
            storage.grid(row=1, column=1, columnspan=3, sticky="w", padx=6,
                         pady=(0, 4))
            self._bench_banner.configure(wraplength=1200)
            root.columnconfigure(1, weight=1)
        self._refresh_bench_banner()
        self._refresh_mode_readout()
        self._update_disk_free()

        # Quick-stamp hotkey: mark the moment on the shared timeline without
        # opening the dialog (text can be filled in later). Bound on the toplevel
        # so it fires from anywhere in the app, matching the *_view.py shells'
        # bind() usage (docs/decisions/0074).
        try:
            self.frame.winfo_toplevel().bind(
                "<Control-Shift-N>", self._on_quick_stamp)
        except tk.TclError:
            pass
        self._refresh_notes_button()

    # ------------------------------------------------------------- notes
    # The note log + tag vocabulary are pure cores (session_notes / note_tags,
    # docs/decisions/0074); this shell owns the Tk popup, the timestamps, and the
    # atomic file write. Entries survive an unclean end because every change is
    # flushed to disk immediately (see _persist_notes) and the summary re-reads
    # from disk on Stop (see _write_session_summary).

    def _now_iso(self) -> str:
        # Offset-aware host wall-clock stamp (docs/decisions/0182).
        return now_iso()

    # -------------------------------------------------- write-failure surface
    def _record_write_result(self, slot: str, path: Optional[str],
                             exc: Optional[OSError], *, note: bool = True) -> None:
        """Track an atomic-write attempt for a bundle ``slot`` (docs/decisions/0174),
        the session-shell twin of Phase 3's ADR-0121 surface. A failure records the
        file name so the status line warns it is NOT on disk (was a silent
        ``pass``); a success clears the slot so a transient hiccup that recovers
        stops warning. On a NEW failure (``note`` True) it also appends an
        ``auto:write_failed`` timeline note IN-MEMORY - not force-persisted, so a
        failing NOTES write can't recurse; it reaches disk on the next healthy
        write and folds into the summary regardless. ``serial`` is recorded on the
        serial reader thread, so it passes ``note=False`` (the note log is
        Tk-thread-owned) and relies on the status warning alone."""
        if exc is None:
            self._write_errors.pop(slot, None)
            return
        new_failure = slot not in self._write_errors
        name = os.path.basename(path) if path else slot
        self._write_errors[slot] = name
        if note and new_failure:
            try:
                self._notelog.add_auto(
                    session_notes.AUTO_WRITE_FAILED,
                    f"{slot} write failed ({name}) - not on disk",
                    iso=self._now_iso(), mono=time.monotonic(),
                    trial_index=self._current_trial_index())
            except Exception:
                pass

    def _write_warn(self) -> str:
        """A loud status-line prefix when a bundle file could not be written to
        disk (docs/decisions/0174), else "". Names the files so the operator knows
        what is at risk; shown while the failure persists since it may outlast the
        run - mirrors Phase 3's ``_write_warn``."""
        return runtime_errors.disk_write_warning(self._write_errors.values())

    def _set_status(self, text: str) -> None:
        """Set the session status line, remembering ``text`` as the base and
        prepending any active write-failure warning (docs/decisions/0174) so the
        warning rides over whatever the live message is."""
        self._status_base = text
        try:
            self._status_var.set(self._write_warn() + text)
        except tk.TclError:
            pass

    def _current_trial_index(self) -> Optional[int]:
        """The 0-based Phase 3 trial in progress right now, or None when no Phase
        3 controller/snapshot is available - stamped onto a new note so it lands
        on the shared behavior/video/neural timeline (docs/decisions/0048/0074).
        None in Rules Shaping mode, which has no trials (docs/decisions/0245)."""
        task = self._task(self._display_mode())
        return self._ask(task, task.current_trial_index, None)

    def _add_note(self, text: str, *, tag: Optional[str] = None,
                  count: int = 1):
        """Stamp and append one note entry (iso + monotonic clock + current trial
        index), persist the log to disk, and refresh the button/list. Returns the
        entry. ``text`` may be empty for a bare quick-stamp."""
        entry = self._notelog.add(
            text, iso=self._now_iso(), mono=time.monotonic(),
            trial_index=self._current_trial_index(), tag=tag, count=count)
        self._persist_notes()
        self._refresh_notes_button()
        return entry

    def _add_auto_note(self, tag: str, text: str, *, iso: Optional[str] = None,
                       mono: Optional[float] = None,
                       trial_index: Optional[int] = None):
        """Append one machine-emitted auto event to the note log (source="auto" +
        an ``auto:`` tag), persist, and refresh - the auto counterpart of
        :meth:`_add_note` (docs/decisions/0111). Stamps default to the current Tk
        clocks / trial when a caller (the manual-reward Tk seam) doesn't supply
        them; the actuation-thread seam supplies the event's own stamps."""
        entry = self._notelog.add_auto(
            tag, text,
            iso=iso if iso is not None else self._now_iso(),
            mono=mono if mono is not None else time.monotonic(),
            trial_index=(trial_index if trial_index is not None
                         else self._current_trial_index()))
        self._persist_notes()
        self._refresh_notes_button()
        return entry

    def _on_intervention_event(self, event: dict) -> None:
        """Thread-safe sink handed to Phase 3 (docs/decisions/0111). Called on the
        ACTUATION thread, so it only enqueues; the Tk-thread poll drains it. Never
        touch Tk / the note log here."""
        try:
            self._intervention_q.put_nowait(event)
        except Exception:
            pass

    def _discard_interventions(self) -> None:
        """Empty the tab-note queue without noting anything (session Start;
        docs/decisions/0268)."""
        while True:
            try:
                self._intervention_q.get_nowait()
            except queue.Empty:
                return

    def _drain_interventions(self) -> None:
        """Fold any queued Phase 3 intervention events into the note log as auto
        entries (docs/decisions/0111). Runs on the Tk thread from _resolve_paths,
        so it is the sole note-log writer alongside the operator's own notes."""
        while True:
            try:
                event = self._intervention_q.get_nowait()
            except queue.Empty:
                break
            tag = event.get("tag")
            if not tag:
                continue
            self._add_auto_note(
                tag, str(event.get("text", "")),
                iso=event.get("iso"), mono=event.get("mono"),
                trial_index=event.get("trial_index"))
            # A firmware reset also lands in the manifest so an offline reader can
            # split the firmware ms timeline at the reboot (docs/decisions/0184).
            if (tag == session_notes.AUTO_FIRMWARE_RESET
                    and self._manifest is not None):
                self._manifest.add_firmware_reset(
                    str(event.get("iso") or ""), event.get("last_fw_ms"))
                self._write_manifest()

    def _persist_notes(self) -> None:
        """Atomically rewrite the whole notes JSONL file (docs/decisions/0074).

        No-op until the log is bound to a session file on Start; entries jotted
        before then stay buffered in memory and are flushed at bind time. A whole-
        file rewrite (over append-only ops) keeps the record consistent under
        edits/deletes. Best-effort: a write failure must never break note-taking."""
        if self._notes_path is None:
            return
        try:
            self._atomic_write(self._notes_path, self._notelog.render_jsonl())
        except OSError as exc:
            # Record (not swallow) so the status line warns the notes file is not
            # on disk (docs/decisions/0174). note=False: _record_write_result would
            # otherwise append a note here and re-enter note handling while the
            # notes write is the very thing failing.
            self._record_write_result("notes", self._notes_path, exc, note=False)
        else:
            self._record_write_result("notes", self._notes_path, None)

    def _refresh_notes_button(self) -> None:
        """Show the running entry count on the Notes button (quiet feedback that
        a stamp landed, without stealing the session status line)."""
        try:
            n = len(self._notelog)
            self._notes_btn.configure(
                text=f"Notes ({n})..." if n else "Notes...")
            if not n:
                self._mark_var.set("")
        except tk.TclError:
            pass

    def _on_quick_stamp(self, _event=None) -> str:
        """Mark moment button / Ctrl+Shift+N: append an immediately-timestamped,
        empty entry (fill in the text later), bump the count and show the
        stamp's time (and trial, as in the Notes dialog) beside the buttons.
        Returns "break" so the key isn't also handled elsewhere."""
        entry = self._add_note("")
        trial = session_notes.trial_label(entry.trial_index)
        self._mark_var.set(f"Marked {_hms(entry.iso)}"
                           + (f" \u00b7 {trial}" if trial else ""))
        if self._notes_win is not None:
            self._refresh_notes_list()
        return "break"

    def _open_rig_note_dialog(self) -> None:
        """Open the quick rig-note popup (docs/decisions/0235). A note written
        while a session runs is also marked on that session's timeline as an
        ``auto:rig_note`` entry naming the note id."""
        session_id = self._session_id if self._active else None

        def saved(note) -> None:
            # During a session the Notes button's count is the feedback; the
            # status line keeps showing the ACTIVE session.
            if self._active and session_id == self._session_id:
                self._add_auto_note(
                    session_notes.AUTO_RIG_NOTE,
                    f"{note.id} [{note.category}] {note.text}")
            elif not self._active:
                self._set_status(f"rig note saved ({note.id})")

        open_rig_note_dialog(self.frame,
                             default_operator=self._trainer_var.get().strip(),
                             session_id=session_id, on_saved=saved)

    def _open_notes_dialog(self) -> None:
        """Open (or re-focus) the session-notes popup (docs/decisions/0074).

        Keeps the notes UI off the full-height Rig view. The popup has: a compose
        box + "Stamp note" (append a timestamped entry), one-click tag buttons
        from the user vocabulary (+ "Manage tags..."), and a list of the entries
        so far with Edit / Delete. Closing with non-empty compose text autosaves
        it (no silent discard). Notes can be jotted any time - before or during a
        session - and are folded into the summary on Stop."""
        if self._notes_win is not None:
            try:
                self._notes_win.deiconify()
                self._notes_win.lift()
                self._notes_win.focus_set()
                self._refresh_notes_list()
                return
            except tk.TclError:
                self._notes_win = None

        win = tk.Toplevel(self.frame)
        win.title("Session notes / interventions")
        win.transient(self.frame.winfo_toplevel())
        self._notes_win = win

        ttk.Label(win, text="Note (Ctrl+Shift+N stamps one from anywhere):").pack(
            anchor="w", padx=8, pady=(8, 2))
        compose = tk.Text(win, width=64, height=3, wrap="word")
        compose.pack(fill=tk.X, padx=8, pady=2)
        compose.focus_set()
        self._notes_compose = compose

        def _stamp() -> None:
            txt = compose.get("1.0", "end-1c").strip()
            self._add_note(txt)
            compose.delete("1.0", "end")
            self._refresh_notes_list()
            compose.focus_set()

        ttk.Button(win, text="Stamp note", command=_stamp).pack(
            anchor="w", padx=8, pady=(0, 4))

        # One-click tag row (event tag -> stamped entry; counter tag -> stamped
        # +1 entry) + the vocabulary manager.
        tagbar = ttk.Frame(win)
        tagbar.pack(fill=tk.X, padx=8, pady=(0, 4))
        self._notes_tagbar = tagbar
        self._build_tag_buttons()

        ttk.Separator(win, orient="horizontal").pack(fill=tk.X, padx=8, pady=4)
        ttk.Label(win, text="Entries this session:").pack(
            anchor="w", padx=8, pady=(0, 2))

        listwrap = ttk.Frame(win)
        listwrap.pack(fill=tk.BOTH, expand=True, padx=8, pady=2)
        cols = ("time", "trial", "tag", "text")
        tree = ttk.Treeview(listwrap, columns=cols, show="headings", height=8)
        for col, head, width in (("time", "Time", 90), ("trial", "Trial", 50),
                                 ("tag", "Tag", 120), ("text", "Text", 320)):
            tree.heading(col, text=head)
            tree.column(col, width=width,
                        anchor="w" if col == "text" else "center")
        vsb = ttk.Scrollbar(listwrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        listwrap.rowconfigure(0, weight=1)
        listwrap.columnconfigure(0, weight=1)
        self._notes_tree = tree

        rowbtns = ttk.Frame(win)
        rowbtns.pack(fill=tk.X, padx=8, pady=(2, 8))
        ttk.Button(rowbtns, text="Edit...",
                   command=self._edit_selected_note).pack(side=tk.LEFT)
        ttk.Button(rowbtns, text="Delete",
                   command=self._delete_selected_note).pack(
            side=tk.LEFT, padx=(6, 0))
        ttk.Button(rowbtns, text="Manage tags...",
                   command=self._open_tag_manager).pack(side=tk.RIGHT)
        tree.bind("<Double-1>", lambda _e: self._edit_selected_note())

        def _close() -> None:
            # Footgun fix (docs/decisions/0074): don't silently discard typed-but-
            # unstamped text - autosave it as a final entry.
            try:
                leftover = compose.get("1.0", "end-1c").strip()
            except tk.TclError:
                leftover = ""
            if leftover:
                self._add_note(leftover)
            self._notes_win = None
            self._notes_tree = None
            self._notes_compose = None
            self._notes_tagbar = None
            try:
                win.destroy()
            except tk.TclError:
                pass

        win.protocol("WM_DELETE_WINDOW", _close)
        self._refresh_notes_list()

    def _build_tag_buttons(self) -> None:
        """(Re)build the one-click tag buttons from the current vocabulary."""
        bar = getattr(self, "_notes_tagbar", None)
        if bar is None:
            return
        for child in bar.winfo_children():
            child.destroy()
        names = self._tag_vocab.names()
        if not names:
            ttk.Label(bar, text="(no tags yet - use Manage tags...)",
                      font=("TkDefaultFont", 8)).pack(side=tk.LEFT)
            return
        ttk.Label(bar, text="Tags:").pack(side=tk.LEFT, padx=(0, 4))
        for name in names:
            counter = self._tag_vocab.is_counter(name)
            label = f"{name} +1" if counter else name
            ttk.Button(bar, text=label, width=max(6, len(label) + 2),
                       command=lambda n=name: self._apply_tag(n)).pack(
                side=tk.LEFT, padx=2)

    def _apply_tag(self, name: str) -> None:
        """Append a stamped entry labeled with ``name`` (a counter tag records a
        +1 event; the summary tallies presses per tag). Refreshes the list."""
        self._add_note("", tag=name, count=1)
        if self._notes_win is not None:
            self._refresh_notes_list()

    def _refresh_notes_list(self) -> None:
        """Repopulate the entry Treeview from the log (ids kept in the item id)."""
        tree = getattr(self, "_notes_tree", None)
        if tree is None:
            return
        try:
            tree.delete(*tree.get_children())
        except tk.TclError:
            return
        for e in self._notelog.entries():
            n = session_notes.trial_number(e.trial_index)
            trial = "" if n is None else str(n)
            tag = e.tag or ""
            txt = e.text or ("(stamp)" if not e.tag else "")
            if e.edited_iso:
                txt += "  (edited)"
            tree.insert("", "end", iid=str(e.id),
                        values=(_hms(e.iso), trial, tag, txt))

    def _selected_note_id(self) -> Optional[int]:
        tree = getattr(self, "_notes_tree", None)
        if tree is None:
            return None
        sel = tree.selection()
        if not sel:
            return None
        try:
            return int(sel[0])
        except ValueError:
            return None

    def _edit_selected_note(self) -> None:
        """Edit the selected entry's text in a small dialog, preserving its
        original timestamps and flagging it edited (docs/decisions/0074)."""
        entry_id = self._selected_note_id()
        if entry_id is None:
            return
        entry = next((e for e in self._notelog.entries() if e.id == entry_id),
                     None)
        if entry is None:
            return

        dlg = tk.Toplevel(self._notes_win or self.frame)
        dlg.title("Edit note")
        dlg.transient(self._notes_win or self.frame.winfo_toplevel())
        ttk.Label(dlg, text="Note text (original timestamp is kept):").pack(
            anchor="w", padx=8, pady=(8, 2))
        box = tk.Text(dlg, width=60, height=4, wrap="word")
        box.insert("1.0", entry.text)
        box.pack(fill=tk.BOTH, expand=True, padx=8, pady=2)
        box.focus_set()

        def _apply() -> None:
            self._notelog.edit(entry_id, box.get("1.0", "end-1c").strip(),
                               edited_iso=self._now_iso())
            self._persist_notes()
            self._refresh_notes_list()
            try:
                dlg.destroy()
            except tk.TclError:
                pass

        btns = ttk.Frame(dlg)
        btns.pack(fill=tk.X, padx=8, pady=(2, 8))
        ttk.Button(btns, text="Save", command=_apply).pack(side=tk.LEFT)
        ttk.Button(btns, text="Cancel", command=dlg.destroy).pack(
            side=tk.LEFT, padx=(6, 0))

    def _delete_selected_note(self) -> None:
        entry_id = self._selected_note_id()
        if entry_id is None:
            return
        if self._notelog.delete(entry_id):
            self._persist_notes()
            self._refresh_notes_button()
            self._refresh_notes_list()

    def _open_tag_manager(self) -> None:
        """Add / rename / delete the user-defined tag vocabulary, persisted across
        sessions to host/note_tags.json (docs/decisions/0074)."""
        dlg = tk.Toplevel(self._notes_win or self.frame)
        dlg.title("Manage note tags")
        dlg.transient(self._notes_win or self.frame.winfo_toplevel())

        lst = tk.Listbox(dlg, width=40, height=8)
        lst.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=8, pady=8)

        def _reload_list() -> None:
            lst.delete(0, "end")
            for name in self._tag_vocab.names():
                suffix = "  (counter)" if self._tag_vocab.is_counter(name) else ""
                lst.insert("end", f"{name}{suffix}")

        def _selected_name() -> Optional[str]:
            sel = lst.curselection()
            if not sel:
                return None
            return self._tag_vocab.names()[sel[0]]

        def _save_vocab() -> None:
            try:
                note_tags.save_tags(NOTE_TAGS_PATH, self._tag_vocab)
            except OSError:
                pass
            self._build_tag_buttons()

        name_var = tk.StringVar()
        counter_var = tk.BooleanVar(value=False)
        ttk.Entry(dlg, textvariable=name_var, width=28).grid(
            row=1, column=0, sticky="w", padx=8, pady=2)
        ttk.Checkbutton(dlg, text="counter (+N)", variable=counter_var).grid(
            row=1, column=1, sticky="w", padx=2)

        def _add() -> None:
            try:
                self._tag_vocab.add(name_var.get(), counter=counter_var.get())
            except ValueError as exc:
                messagebox.showwarning("Tag", str(exc), parent=dlg)
                return
            name_var.set("")
            counter_var.set(False)
            _save_vocab()
            _reload_list()

        def _rename() -> None:
            old = _selected_name()
            if old is None:
                return
            new = name_var.get().strip()
            if not new:
                return
            try:
                self._tag_vocab.rename(old, new)
            except (KeyError, ValueError) as exc:
                messagebox.showwarning("Tag", str(exc), parent=dlg)
                return
            name_var.set("")
            _save_vocab()
            _reload_list()

        def _delete() -> None:
            name = _selected_name()
            if name is None:
                return
            self._tag_vocab.delete(name)
            _save_vocab()
            _reload_list()

        ttk.Button(dlg, text="Add", command=_add).grid(
            row=1, column=2, sticky="w", padx=2)
        btns = ttk.Frame(dlg)
        btns.grid(row=2, column=0, columnspan=3, sticky="w", padx=8, pady=(2, 8))
        ttk.Button(btns, text="Rename to entry", command=_rename).pack(
            side=tk.LEFT)
        ttk.Button(btns, text="Delete selected", command=_delete).pack(
            side=tk.LEFT, padx=(6, 0))
        ttk.Button(btns, text="Close", command=dlg.destroy).pack(
            side=tk.LEFT, padx=(6, 0))
        dlg.columnconfigure(0, weight=1)
        dlg.rowconfigure(0, weight=1)
        _reload_list()

    # ------------------------------------------------------- start/stop
    def _animal_text(self) -> str:
        """Current animal id from the Task tab's shared field (docs/decisions/
        0053); "" when no getter is wired or it errors."""
        if self._animal_id is None:
            return ""
        try:
            return (self._animal_id() or "").strip()
        except Exception:
            return ""

    def _on_toggle(self) -> None:
        if self._active:
            self._stop_session()
        else:
            self._start_session()

    def _resolve_animal_id(self, raw: str) -> "tuple[str, Optional[str]]":
        """Normalize the entered animal id against the canonical registry.

        Returns ``(id_for_session, warning_or_None)``: the canonical id when the
        entry is recognized; otherwise the sanitized slug (the old behaviour) plus
        a short non-blocking warning so a typo is caught at capture time. When the
        registry is unavailable (resources repo absent) it can't validate, so it
        just sanitizes without warning. See docs/decisions/0075.

        Use the selected preview roster, including aliases added since launch."""
        registry = self._current_registry()
        canonical = registry.normalize(raw) if raw else None
        if canonical is not None:
            if registry.is_retired(canonical):
                return canonical, (f"{canonical} is marked retired in "
                                   "animals.json")
            return canonical, None
        slug = protocol.sanitize_animal_id(raw)
        if not raw:
            return slug, "no animal id set (Task tab)"
        if registry.available:
            return slug, f"animal id {raw!r} not in registry (using {slug!r})"
        return slug, None

    def _current_registry(self, mode: Optional[str] = None):
        """Use the current task roster, or the panel roster for Free."""
        task = self._task(mode or self._display_mode())
        reg = self._ask(task, task.preview_registry, None)
        return self._animals if reg is None else reg

    def _collect_pre_session_state(self, animal: str, date: str, *, ask: bool,
                                   recheck):
        """Look up today's husbandry row and, if it has no weight, ask for one -
        BEFORE Start mints the session, starts its clock or touches disk, so the
        prompt can't push ``t0`` ahead of the video and a declined Start leaves
        nothing behind (docs/decisions/0239).

        Returns ``(table, row, weight)`` for :meth:`_write_animal_state`, or
        :data:`ABORT_START` if the operator declined or :data:`STALE_START`
        if the question no longer applies. ``row`` is set
        only when today's row has a weight; ``weight`` is the typed value or None
        (skip). ``ask`` False never prompts: a bench run weighs no rat
        (docs/decisions/0254)."""
        # Use the same roster that resolved the Start animal. Keep this
        # snapshot for the weight, prior baseline and water-off time (ADR-0344).
        table = daily_log.load(normalize=self._current_registry().normalize)
        conflict = table.conflict(animal, date)
        if conflict and ask:
            self._show_refusal(session_start.Refusal(
                "Start blocked: check daily records", "Check daily records",
                f"{conflict}\n\nStart was not recorded. Check the records and try again."))
            return STALE_START
        row = table.for_date(animal, date)
        # Only prefill from the daily table when today's row actually has a
        # weight; a present-but-weightless row falls through to the Start weight
        # dialog rather than freezing an empty pre_session_weight (#4).
        if daily_log.row_has_weight(row):
            return table, row, None
        if not ask:
            return table, None, None
        weight = self._ask_pre_session_weight(animal, recheck)
        if weight is STALE_START or weight is ABORT_START:
            return weight
        return table, None, weight

    def _write_animal_state(self, config_dir: str, animal: str, date: str,
                            pre) -> Optional[str]:
        """Freeze the pre-session animal state into config/animal_state.json and
        register it as its own manifest stream (docs/decisions/0077).

        ``pre`` is what :meth:`_collect_pre_session_state` gathered before Start.
        Prefill order: today's daily-table row (source=daily_table) -> a weight
        typed into a small Start dialog, with the baseline recovered from the
        animal's most recent daily row (source=start_dialog) -> a minimal record
        (source=manual) if the operator skips. The stream is always written so a
        bundle uniformly carries it. Returns a short status note, or None.
        """
        table, row, weight = pre
        if row is not None:
            # Derive hours-since-water from the most recent parseable water-off
            # across the animal's daily rows (usually the previous evening; the
            # session start is ~now, at Start). ADR-0101 / FW-0029.
            session_start = datetime.now()
            last_off = animal_state.resolve_last_water_off(
                table.history_through(animal, date), session_start)
            state = animal_state.from_daily_row(
                self._session_id, animal, date, row,
                session_start=session_start, last_water_off=last_off)
            note = None
        else:
            # The latest row that actually HAS a baseline - a newer row with a
            # blank baseline cell must not hide an older good one (ADR-0155).
            recent = table.latest_for(animal, on_or_before=date,
                                      having="baseline_g")
            baseline = recent.get("baseline_g") if recent else None
            if weight is not None:
                state = animal_state.from_weight(
                    self._session_id, animal, date, weight, baseline_g=baseline)
                note = "animal state: weight entered at Start"
            else:
                state = animal_state.unknown(self._session_id, animal, date)
                note = "animal state: no husbandry data (manual)"

        path = os.path.join(config_dir, ANIMAL_STATE_FILENAME)
        try:
            self._atomic_write(path, state.render())
        except OSError as exc:
            self._record_write_result("animal_state", path, exc)
            return "animal state: write failed"
        self._record_write_result("animal_state", path, None)
        if (self._manifest is not None
                and path_within_session(path, self._session_dir)):
            self._set_stream_path(ANIMAL_STATE_STREAM_KEY, path)
        return note

    def _ask_pre_session_weight(self, animal: str, recheck):
        """Ask for the pre-session weight (g) when the daily table has no weight
        for today. Uses the injected ``ask_weight`` provider if one was given (a
        headless caller/test supplies a non-interactive one so Start never blocks);
        otherwise pops the operator-facing modal.

        Returns the weight, None (start without a weight), or
        :data:`ABORT_START`. A blank/Cancel answer asks whether to start without
        a weight: Yes -> None, No -> ABORT_START (docs/decisions/0239).
        Best-effort: any Tk error (e.g. headless) starts without a weight."""
        if self._ask_weight is not None:
            return self._ask_weight(animal)
        try:
            weight = simpledialog.askfloat(
                "Pre-session weight",
                f"Pre-session weight (g) for {animal}?\n"
                "(No weight in the daily log for today.)",
                parent=self.frame, minvalue=0.0)
            if weight is not None:
                return weight
            if not recheck():
                return STALE_START
            if messagebox.askyesno(
                    "Pre-session weight",
                    f"No weight entered for {animal}.\n\n"
                    "Start the session without a weight?\n"
                    "(No = don't start; nothing is recorded.)",
                    parent=self.frame):
                return None
            return ABORT_START
        except tk.TclError:
            return None

    def _derive_stage(self, mode: Optional[str] = None) -> str:
        """The training stage auto-derived from the active phase (docs/decisions/
        0079), for session ``mode`` (default: the mode in force now).

        Phase 3 Cued: a present Phase 3 controller means "Phase 3"; with none
        wired (headless/standalone) the stage is left blank for the operator's
        override. Rules Shaping: the short front part of the active Rules
        profile's label - "Phase 1" / "Phase 2a" / "Phase 2b"
        (``session_start.rules_stage``; docs/decisions/0245)."""
        task = self._task(mode or self._display_mode())
        return self._ask(task, task.stage_label, "")

    def _session_metadata(self, session_id, tags, liquid):
        return session_meta.build(
            session_id, trainer=self._trainer_var.get(),
            reward_type=liquid or self._center_liquid(),
            auto_stage=self._derive_stage(tags.session_mode),
            stage_override=self._stage_override_var.get(), tags=tags)

    def _write_session_meta(self, config_dir: str) -> None:
        """Write the sticky per-session metadata into config/session_meta.json and
        register it as its own manifest stream (docs/decisions/0079).

        Trainer and reward type come from the operator fields; the stage is
        auto-derived from the active phase unless the operator picked an override."""
        meta = self._session_metadata(self._session_id, self._session_tags, self._prepared_liquid)
        self._session_stage = meta.stage
        self._session_trainer = meta.trainer
        path = os.path.join(config_dir, SESSION_META_FILENAME)
        self._atomic_write(path, meta.render())
        self._set_stream_path(SESSION_META_STREAM_KEY, path)

    def _write_valve_liquids(self, config_dir: str, prepared) -> None:
        """Freeze the locked valve grid and the task's reward valves into
        config/valve_liquids.json, every session mode (ADR-0306)."""
        ports = session_plan.reward_ports(prepared.proposed) if prepared else ()
        path = os.path.join(config_dir, valve_liquids.FILENAME)
        self._atomic_write(path, valve_liquids.render(
            self._liquids.get(), session_id=self._session_id, task_valves=ports))
        self._set_stream_path(VALVE_LIQUIDS_STREAM_KEY, path)

    def _review_start(self, task, refusal=None, reason="") -> bool:
        """Refresh the preview and require a new click; never accept a different plan."""
        released = self._ask(task, task.release_for_switch, False, review=True)
        if not released or refusal is None:
            refusal = session_start.review_refusal(task.mode, released=released, reason=reason)
        self._show_refusal(refusal)
        return False

    def _start_session(self) -> None:
        if self._active:
            return  # includes a Stop still waiting for its task
        if self.is_stopping():
            self._set_status("Quit paused. Keep the rat off the maze, confirm "
                             "silence and retry Quit before training.")
            return
        # Checked here too: the button may not have caught up with the choice.
        missing = self._missing_procedure()
        if missing is not None:
            self._show_refusal(session_start.no_procedure_refusal(missing))
            return
        # The kind of session to record: the Task tab's procedure choice
        # (docs/decisions/0245, 0332). It is fixed from here until Stop.
        mode = self._selected_mode()
        # A Free Recording has no task tab to tie to the recording
        # (docs/decisions/0284).
        free_mode = mode == session_meta.MODE_FREE
        # The task tab that records this mode; only it is asked from here to
        # Stop, the other tab is left alone (docs/decisions/0245, 0265).
        task = self._task(mode)
        task_errors_before = self._task_error_counts()
        refusal = session_start.start_refusal(mode, firmware_mode=self._firmware_mode)
        if refusal:
            self._show_refusal(refusal)
            return
        try:
            checks = task.start_checks()
        except Exception as exc:
            self._report_task_error(task, exc, "start checks")
            self._show_refusal(session_start.check_failed_refusal(mode, exc))
            return
        prepared = checks.prepared
        if not free_mode and (prepared is None or checks.problem):
            self._review_start(task, reason=checks.problem)
            return

        liquids = self._liquids.get()
        # Free has no task roster: reread the panel's, so a Roster edit saved
        # since this window opened (an experimenter, an alias) counts.
        self._animals = animals.load_registry()
        raw_animal = (self._animal_text() or self._learned_animal or "").strip()
        animal, id_warning = self._resolve_animal_id(raw_animal)
        # Bench / Test Run, saving and video (docs/decisions/0254, 0316):
        # type and saving are fixed here until Stop. A rostered rat's id asks
        # first, before anything exists on disk.
        choices = self._selected_choices()
        bench = choices.bench
        space_refusal = self._start_space_refusal(prepared, mode, choices)
        if space_refusal:
            self._show_refusal(space_refusal)
            return
        # Whose rat this is, checked against the experimenter profile the rig
        # was launched with (docs/decisions/0319).
        registry = self._current_registry(mode)
        profile = paths.active_experimenter_profile_name()
        owner = registry.experimenter(raw_animal) if raw_animal else ""
        exempt = bench or animal == DRY_RUN_ANIMAL
        known = bool(raw_animal and registry.is_known(raw_animal))
        owner_refusal = session_start.experimenter_refusal(
            profile, raw_animal, owner, known=known, exempt=exempt)
        if owner_refusal:
            self._show_refusal(owner_refusal)
            return

        def recheck(latest=None):
            # Modal dialogs let Tk process selection and device events.
            # Check the plan at the click and again before accepting each
            # answer. Never hand an answer to a different animal (ADR-0295).
            if self._active or self.is_stopping():
                return False
            try:
                if (self._selected_mode() != mode or self._selected_choices() != choices
                        or self._missing_procedure() is not None
                        or (self._animal_text() or self._learned_animal or "").strip() != raw_animal
                        or self._liquids.get() != liquids):
                    return self._review_start(task)
                blocked = session_start.start_refusal(
                    mode, firmware_mode=self._firmware_mode)
                if blocked:
                    return self._review_start(task, blocked)
                if free_mode:
                    self._animals = animals.load_registry()
                else:
                    if latest is None:
                        latest = task.start_checks()
                    if (latest.prepared is not prepared or latest.problem
                            or prepared.proposed.selection.task != mode
                            or prepared.proposed.selection.animal != animal
                            or self._animal_text() != raw_animal
                            or not task.preview_matches(prepared)):
                        return self._review_start(task)
                # A roster edit saved during a dialog can point the entered name
                # at another rat, or change whose records this session belongs
                # to (ADR-0295, docs/decisions/0319).
                latest_registry = self._current_registry(mode)
                if self._resolve_animal_id(raw_animal)[0] != animal or bool(
                        raw_animal and latest_registry.is_known(raw_animal)) != known:
                    return self._review_start(
                        task, reason="the animal id now means another rat in the roster")
                if raw_animal and animals.experimenter_key(latest_registry.experimenter(
                        raw_animal)) != animals.experimenter_key(owner):
                    return self._review_start(
                        task, reason="the rat's experimenter changed in the roster")
            except Exception as exc:
                return self._review_start(task, reason=str(exc))
            return True

        if not recheck(checks):
            return
        if bench:
            confirmed = self._confirm_bench_run(raw_animal, save=choices.save)
            if not recheck():
                return
            if not confirmed:
                self._set_status("Start cancelled (Bench / Test Run is ticked)")
                return
        question = session_start.no_profile_question(profile, animal, owner,
                                                     exempt=exempt)
        if question:
            confirmed = self._confirm_no_profile(question)
            if not recheck():
                return
            if not confirmed:
                self._set_status(f"Start cancelled: use {owner}'s shortcut")
                return
        session_date = time.strftime("%Y-%m-%d")   # husbandry-join key (docs/decisions/0077)
        # Any weight prompt runs HERE, before the session id, clock, folders and
        # t0 exist: typing a weight must not skew t0, and declining to start
        # must leave nothing on disk (docs/decisions/0239).
        pre_state = self._collect_pre_session_state(animal, session_date,
                                                    ask=not bench, recheck=recheck)
        if pre_state is STALE_START or (not bench and not recheck()):
            return
        if pre_state is ABORT_START:
            self._set_status("Start cancelled (no pre-session weight)")
            return
        stamp = time.strftime("%Y%m%d_%H%M%S")
        session_id = f"{animal}_{stamp}"
        unsaved_root = None
        root = (self._bench_root() if bench else self._recordings_root) if choices.save \
            else tempfile.gettempdir()
        folder = os.path.join(root, session_id)
        try:
            if not choices.save:
                unsaved_root = tempfile.mkdtemp(prefix=UNSAVED_PREFIX)
                folder = os.path.join(unsaved_root, session_id)
            _reserve_session_folder(folder)
        except OSError as exc:
            # Never mark or touch a directory we didn't reserve (ADR-0286).
            _discard_unsaved(unsaved_root)
            self._show_refusal(session_start.storage_refusal(session_id, folder, exc))
            return
        self._unsaved_root = unsaved_root

        # Do not publish a recording until every writer has confirmed. Keep
        # the operator's pre-Start notes separate from this attempt's notices.
        pending_notes = self._notelog
        self._notelog = copy.deepcopy(pending_notes)
        self._closed_header = None
        self._session_animal_input = raw_animal
        self._write_errors.clear()
        try:
            if not task.hold_for_start():
                raise RuntimeError(f"{session_start.tab_name(mode)} not ready")
            if not free_mode:
                task.install_plan(prepared)
            notes, video = self._open_recording(
                task, prepared, session_id, folder, animal, session_date, pre_state,
                choices, id_warning, task_errors_before)
            # Keep the manifest invisible to the registry through the rename.
            # Wait for any frame already being written, then release the task
            # before another write can start (ADR-0297).
            marker = os.path.join(folder, session_registry.START_FAILED)
            self._atomic_write(marker, "Start not confirmed. Preserve this folder.\n")
            if not self._write_manifest():
                raise OSError("Cannot save session manifest")
            # Without video there is no writer to hand off (ADR-0316).
            with (self._camera.recording_handoff(video) if video else nullcontext()):
                os.remove(marker)
                self._last_summary = None
                self._operator_pulses = []
                self._operator_other_valves = 0
                self._session_timer.reset()
                self._session_timer.start(self._manifest.t0["wall"])
                self._active = True
                self._begin_fault_watch(mode, prepared)
                task.recording_ready()
        except Exception as exc:
            self._abort_start(task, folder, pending_notes, exc)
            return

        self._mark_session_start(self._manifest.t0)
        self._start_btn.configure(text="Stop session")
        self._reset_notice = ""
        self._refresh_bench_banner()
        self._resolve_paths()
        extra = f"  [{'; '.join(notes)}]" if notes else ""
        self._set_status(f"ACTIVE  {self._session_id}{extra}")
        # Only a successful shared launch updates the shared default (ADR-0342).
        if not profile:
            paths.write_prefs(trainer=self._session_trainer)

    def _open_recording(self, task, prepared, session_id, folder, animal, session_date,
                        pre_state, choices, id_warning, task_errors_before):
        """Stage a single Start before the final camera handoff (ADR-0297).
        Returns the confirmed video, or None when video is off (ADR-0316)."""
        mode = task.mode
        bench = choices.bench
        tags = session_meta.new_session_tags(session_id, session_mode=mode, test=bench)
        snapshot = None
        liquid = None
        if prepared:
            liquid = prepared.proposed.values()["liquid"]
            frozen = plan_record.frozen_files(
                prepared, session_id=session_id,
                stage=self._session_metadata(session_id, tags, liquid).stage)
            snapshot = self._capture_config(os.path.join(folder, CONFIG_SUBDIR),
                                            task, session_id, frozen)
            missing = frozen.keys() - set(snapshot["present"])
            if missing:
                raise OSError("Missing prepared evidence: " + ", ".join(sorted(missing)))
        self._liquids.lock(True)
        self._prepared_liquid = liquid
        self._apply_active_liquid()
        self._session_id = session_id
        self._session_dir = folder
        self._mode = mode
        self._session_bench = bench
        self._session_choices = choices
        self._faults = None
        self._video_wanted = False
        self._video_err_base = {}
        self._session_date = session_date
        self._session_tags = tags
        # A fresh error badge for this session; parts still broken stay red and
        # get a note in this session (docs/decisions/0255).
        # A task-tab error raised earlier in this Start (e.g. by its roster
        # copy) is reported again after the clear, so it is on this session's
        # badge and notes (docs/decisions/0265).
        held = [e for e in runtime_errors.entries()
                if e.source in task_interface.TASK_ERROR_SOURCE.values()
                and e.count > task_errors_before.get(e.source, 0)]
        self._err_mark = runtime_errors.mark()
        runtime_errors.clear(keep_ongoing=True)
        for e in held:
            if runtime_errors.get(e.source) is None:
                runtime_errors.report(e.source, e.last_text)
        self._err_noted = set()
        self._txdrop.reset()
        # Tab notes queued since the last session (a send that failed while no
        # session recorded) belong to no session: drop them, so they cannot land
        # in this one - perhaps another rat's (docs/decisions/0268).
        self._discard_interventions()

        self._video_dir = os.path.join(self._session_dir, VIDEO_SUBDIR)
        task_dir = os.path.join(self._session_dir, TASK_SUBDIR)
        serial_dir = os.path.join(self._session_dir, SERIAL_SUBDIR)
        summary_dir = os.path.join(self._session_dir, SUMMARY_SUBDIR)
        config_dir = os.path.join(self._session_dir, CONFIG_SUBDIR)
        self._format_path = None

        # The session labels go into both the manifest and session_meta.json
        # (docs/decisions/0244): a Phase 3 Cued or a Rules Shaping task session
        # (docs/decisions/0245), labelled ``test`` for a bench run (ADR-0254).
        self._manifest = SessionManifest(
            session_id=self._session_id, animal=animal, t0=clock_snapshot(),
            **self._session_tags.as_dict())
        self._manifest_path = os.path.join(
            self._session_dir, f"session_{self._session_id}.json")
        if mode != session_meta.MODE_FREE:
            self._bind_task(task, task_dir, session_t0=self._manifest.t0)
        # Record what produced this session - code sha, python/package versions,
        # host, firmware proto (declared in rig_config.h + last seen on the wire).
        # P1/P6, docs/decisions/0180. Guarded inside collect(), so it never blocks
        # Start; firmware_proto_seen is "unknown" until a handshake was observed.
        prov = provenance.collect(firmware_proto_seen=self._firmware_proto,
                                  firmware_git_sha=self._firmware_git_sha,
                                  firmware_build=self._firmware_build)
        # The task's own settings in force at Start: Phase 3's cue mapping,
        # session cap and reward sizing (ADR-0186, 0190, 0191), or the Rules
        # profile and reward (ADR-0245). Only the recorded task's blocks.
        prov.update(self._ask(task, task.manifest_provenance, {}))
        self._manifest.set_provenance(prov)

        # Bind the note log to this session's on-disk file and flush whatever the
        # operator jotted before Start (footgun fix: do NOT wipe pre-Start notes;
        # docs/decisions/0074). Registered as a first-class manifest stream so it
        # is discoverable alongside serial/video/task and survives an unclean end.
        self._notes_path = os.path.join(
            summary_dir, f"notes_{self._session_id}.jsonl")
        self._persist_notes()
        if path_within_session(self._notes_path, self._session_dir):
            self._set_stream_path(NOTES_STREAM_KEY, self._notes_path)

        notes = []
        # Surface an unknown/blank animal id at capture time (non-blocking): the
        # session still starts (the rig must keep running), but the operator sees
        # it in the status line so a typo doesn't quietly mint an orphan bundle
        # (docs/decisions/0075).
        if id_warning:
            notes.append(id_warning)
        if bench and not choices.save:
            notes.append(recording_choices.NOT_SAVING_LABEL)
        elif bench:
            notes.append("BENCH / TEST RUN -> bench_tests")
        elif animal == DRY_RUN_ANIMAL:
            # A 000 run without the switch lands among the real sessions
            # (gate dry runs do this on purpose; docs/decisions/0254).
            notes.append("000: tick Bench / Test Run next time, or add this "
                         "id to host/session_ignore.json")
        earlier = self._note_earlier_sessions(animal, session_date)
        if earlier:
            notes.append(earlier)
        # Freeze the pre-session animal state into the bundle as its own manifest
        # stream: prefill from the daily husbandry table, else the weight asked
        # above, else a minimal record so the stream always exists (ADR-0077).
        state_note = self._write_animal_state(
            config_dir, animal, session_date, pre_state)
        if state_note:
            notes.append(state_note)
        self._write_session_meta(config_dir)
        self._write_valve_liquids(config_dir, prepared)
        # Open the per-session serial file: the COMPLETE verbatim stream received
        # between Start and Stop (docs/decisions/0178), so the bundle carries its
        # own full serial log rather than pointing at the separate rig_logger.py
        # file. A failed header or open is a failed Start.
        self._serial_path = os.path.join(serial_dir, capture_filename(self._session_id))
        if not self._open_serial(self._serial_path) or self._serial_file is None:
            raise OSError("Serial capture unavailable")
        self._set_stream_path("serial_full", self._serial_path)
        # The manual-pulse file is written now, header only, so every bundle has
        # one; each press then rewrites it (docs/decisions/0257).
        self._pulse_log = manual_pulse_log.ManualPulseLog(self._session_id, animal)
        self._pulse_path = os.path.join(
            task_dir, manual_pulse_log.filename(self._session_id))
        self._write_pulse_log()
        self._set_stream_path(MANUAL_PULSES_STREAM_KEY, self._pulse_path)

        # Snapshot the definitions/config that shaped this run into config/ so it
        # stays reproducible after the live host/*.json are re-drawn (ADR-0072).
        # The bundle's phase3.json is the file as the Phase 3 tab loaded it, with
        # the settings used beside it (docs/decisions/0277); host/phase3.json
        # itself is not written on Start (ADR-0243).
        if not self._write_config_snapshot(config_dir, snapshot):
            notes.append("config snapshot incomplete (optional sources)")
        # Every valve command from here on is one ledger row, with the liquid
        # and calibration frozen now (docs/decisions/0307).
        self._allow_uncalibrated = False
        self._start_count += 1
        self._open_deliveries(task_dir, config_dir, prepared)
        if self._write_errors:
            raise OSError(self._write_warn())
        if choices.video and self._camera_path():
            raise OSError("Camera already recording independently; finish it first")
        # Tracking starts before the video so video segment 1 counts frames
        # from the same anchor (docs/decisions/0315).
        self._start_tracking()
        self._manifest.video = {"requested": choices.video, "segments": []}
        if not choices.video:
            if choices.save:
                notes.append("video off")
            return notes, None
        video = self._open_segment(1)
        self._add_segment(video, 1, "start")
        return notes, video

    def _start_cleanup_warning(self, task):
        if task.silence_pending():
            return ("Cue may still be sounding. Check sound and the broker connection, "
                    "use Quit rig and retry Quit until silence is confirmed. Do not restart.")
        return "Cleanup incomplete; check silence and retry Quit."

    def _finish_failed_start(self) -> bool:
        """Reuse the Stop handoff without writing a summary or counting a session."""
        task = self._failed_start_task
        if task is None:
            return True
        try:
            if not task.finish_pending():
                return False
            task.on_stop()
            task.after_stop()
        except Exception as exc:
            self._report_task_error(task, exc, "failed Start cleanup")
            return False
        self._failed_start_task = None
        return True

    def _abort_start(self, task, folder, pending_notes, exc):
        """Keep evidence but never register an unsuccessful attempt (ADR-0297)."""
        self._failed_start_task = task
        self._active = False
        task.withdraw_permission(clock_snapshot())
        ready = self._finish_failed_start()
        if self._session_dir == folder and self._owned_video():
            try:
                self._camera.stop_recording()
            except Exception as error:
                runtime_errors.report("video_close", error)
        if self._session_dir == folder:
            self._stop_tracking()
        self._close_serial()
        self._close_deliveries()
        self._allow_uncalibrated = False
        if self._session_dir == folder and self._manifest_path and os.path.isfile(self._manifest_path):
            try:
                os.replace(self._manifest_path,
                           os.path.join(folder, recording_layout.UNPUBLISHED))
            except OSError as error:
                # The marker still excludes this attempt if the disk refuses.
                runtime_errors.report("manifest", error, kind=runtime_errors.KIND_WRITE)
        self._serial_path = self._pulse_path = self._pulse_log = self._notes_path = None
        self._manifest = self._manifest_path = self._format_path = None
        self._session_dir = self._video_dir = self._session_tags = None
        self._session_id = ""
        self._prepared_liquid = None
        self._liquids.lock(False)
        self._apply_active_liquid()
        self._notelog = pending_notes
        self._refresh_notes_button()
        self._refresh_notes_list()
        unsaved, self._unsaved_root = self._unsaved_root, None
        if unsaved:
            # An unsaved bench test keeps nothing, failed or not (ADR-0316).
            message = f"Start failed: {exc}. Nothing was saved (unsaved bench test)."
            if not _discard_unsaved(unsaved):
                message += f" Temporary files left in {unsaved}."
        else:
            message = f"Start failed: {exc}. Partial folder retained: {folder}."
            try:
                self._atomic_write(os.path.join(folder, session_registry.START_FAILED),
                                   message + "\n")
            except OSError:
                message += " Could not save the failure label."
        message += (" Keep the rat off the maze. If activity was possible, review trials "
                    "and rewards with the session lead before retrying. ")
        message += ("Check storage and Camera, review the preview before another Start."
                    if ready and not task.silence_pending() else self._start_cleanup_warning(task))
        self._set_status(message)
        messagebox.showerror("Start failed", self._status_var.get())

    def _stop_incomplete(self) -> None:
        self._set_status("Stop incomplete: task still closing. Keep the rat "
                         "off the maze; press Stop again. Do not start another session.")

    def _stop_session(self) -> None:
        if not self._active:
            return
        # Close permission first. Capture receipts up to Stop, not through
        # the camera wait. Never publish a summary ahead of its data (ADR-0287).
        task = self._session_task()
        if self._stopping_at is None:
            self._stopping_at = clock_snapshot()
            task.withdraw_permission(self._stopping_at)
            self._session_timer.stop(self._stopping_at["wall"])
            if self._mode == session_meta.MODE_PHASE3 and self._finish_behavior:
                self._ask(task, self._finish_behavior, None, self._stopping_at["mono"])
            if self._drain_serial is not None:
                self._ask(task, self._drain_serial, None, self._stopping_at["mono"])
        elif self._manifest is not None and self._manifest.t_end is not None:
            # Only the release failed. Never rewrite the completed summary.
            self._release_stopped_task(task)
            return
        end = self._stopping_at
        if not self._ask(task, task.finish_pending, False):
            self._stop_incomplete()
            return
        try:
            self._stop_note = task.on_stop()
        except Exception as exc:
            self._report_task_error(task, exc, "on_stop")
            self._stop_incomplete()
            return
        saving = bool(self._owned_video())
        # A camera that stopped a failed segment by itself is asked too, so a
        # frame lost just before Stop is not a clean end (ADR-0321).
        claim = saving or (bool(self._video_segments()) and self._camera_path() is None)
        closed = self._close_camera_segment() if claim else True
        # A segment no longer saving at Stop was lost before it (ADR-0314),
        # and one whose files would not close is not a normal end either
        # (ADR-0320).
        self._end_segment("stop" if saving and closed else "lost")
        unclean = [str(i) for i, seg in enumerate(self._video_segments(), 1)
                   if seg.get("close_incomplete")]
        if unclean:
            self._stop_note = "; ".join(filter(None, (
                self._stop_note,
                "VIDEO NOT CLOSED CLEANLY: segment " + ", ".join(unclean)
                + " may be incomplete")))
        self._stop_tracking()
        if self._resolve_after is not None:
            try:
                self.frame.after_cancel(self._resolve_after)
            except tk.TclError:
                pass
            self._resolve_after = None
        # Capture the final resolved paths and stamp the end anchor.
        self._resolve_paths(reschedule=False)
        self._close_serial()
        self._close_deliveries()
        self._allow_uncalibrated = False
        self._write_pulse_log()
        self._pulse_log = None
        self._pulse_path = None
        if self._manifest is not None:
            self._manifest.set_end(end)
            # Build + write the behavioral summary first, so the manifest it writes
            # next carries the summary file pointers (docs/decisions/0071).
            # Background errors are noted before it (so the summary's notes carry
            # them) and after it (a summary crash itself; docs/decisions/0255).
            self._note_new_rig_errors()
            self._write_session_summary()
            self._note_new_rig_errors()
            self._write_manifest()
            self._remember_earlier_session()
            self._today_water_text = self._work_out_today_water()
            self._closed_header = self._recording_header(closed=True)
        self._notes_path = None
        self._release_stopped_task(task)

    def _work_out_today_water(self) -> str:
        """The day's water for this animal, one status-line sentence, read from
        the recordings (including the session just closed) by the same
        calculation the Records Manager shows (docs/decisions/0313). Never
        raises: Stop must finish, and an unreadable input is reported as a gap,
        not as zero. "" for a Bench / Test Run and when no animal or date is
        known."""
        try:
            animal = (self._manifest.animal or "").strip()
            if not animal or not self._session_date or self._session_bench:
                return ""
            unsaved = [f"{name} of this session was not saved"
                       for slot, name in self._write_errors.items()
                       if slot in ("deliveries", "summary", "manual_pulses")]
            # The roster as saved now: a rename during the session adds an
            # alias the daily rows may still use (ADR-0321).
            try:
                records = animals.load_records_for_write()
            except Exception as exc:
                records = []
                unsaved.append(f"roster could not be read ({exc})")
            roster = (animals.AnimalRegistry(records) if records
                      else self._current_registry(self._mode))
            canonical = roster.normalize(animal) or animal
            # The same folders the Records Manager reads (docs/decisions/0313).
            roots = [str(p) for p in paths.phase3_recordings_roots()]
            result = today_water.today(
                canonical, self._session_date, roots=roots,
                target_ml=roster.daily_water_ml(canonical),
                include_dirs=[self._session_dir] if self._session_dir else (),
                normalize=roster.normalize, extra_problems=unsaved)
            return result.short_text()
        except Exception:
            return ("today's water could not be worked out - see the session "
                    "summary and the Records Manager")

    def _release_stopped_task(self, task) -> None:
        """Keep final values through summary construction, then release them."""
        try:
            task.after_stop()
        except Exception as exc:
            self._report_task_error(task, exc, "after_stop")
            self._stop_incomplete()
            return

        # Reset the note log for the next session: the just-ended session's notes
        # are already folded into its summary + persisted to its own file, so start
        # fresh (notes jotted in the idle gap before the next Start are then carried
        # in by the bind-and-flush there; docs/decisions/0074).
        self._notelog = session_notes.NoteLog()
        self._refresh_notes_button()
        self._refresh_notes_list()

        self._active = False
        self._stopping_at = None
        self._liquids.lock(False)
        if self._prepared_liquid:
            self._prepared_liquid = None
            self._apply_active_liquid()
        try:
            self._start_btn.configure(text="Start session")
        except tk.TclError:
            pass
        if self._session_ended is not None:
            # Even a repeat with the same animal chooses again (ADR-0332).
            try:
                self._session_ended()
            except Exception as exc:
                runtime_errors.report("session_ended", exc)
        self._update_start_ready()
        unsaved, self._unsaved_root = self._unsaved_root, None
        if unsaved:
            kept = ("unsaved bench test: nothing kept" if _discard_unsaved(unsaved)
                    else f"unsaved bench files left in {unsaved}")
            self._stop_note = "; ".join(filter(None, (self._stop_note, kept)))
        # Compare with how the session ended, so video turned off during it
        # also gets the notice.
        finished = self._session_choices
        try:
            finished = recording_choices.Choices(
                finished.bench, finished.save, bool(self._video_var.get()))
        except tk.TclError:
            pass
        self._reset_choices(finished)
        self._refresh_bench_banner()
        # Repeat any write-failure warning at Stop (docs/decisions/0174) so a disk
        # fault that struck during the run is not lost when the status changes; the
        # session still closes cleanly. _set_status prepends _write_warn().
        extra = f"  [{self._stop_note}]" if self._stop_note else ""
        water = getattr(self, "_today_water_text", "")
        self._today_water_text = ""
        extra += f"  | {water}" if water else ""
        self._set_status(f"session ended: {self._session_id}{extra}")

    def _mark_session_start(self, _t0) -> None:
        """The single session-start fiducial seam (see docs/decisions/0048).

        Today the anchor is the host-t0 already recorded in the manifest; we also
        best-effort send ``PING`` so a ``PONG`` lands in the serial log as a coarse
        shared marker. FUTURE: fire a firmware ``SYNC`` (Open Ephys TTL + camera LED
        barcode) here for sub-ms sync (docs/future-work.md FW-0018) - no other
        code changes.
        """
        if self._send is not None:
            try:
                self._send("PING")
            except Exception:
                pass
            # Ask the firmware to identify its build (proto v9, docs/decisions/0193);
            # the reply lands on the stream a few ms later and is folded into the
            # manifest provenance by _backfill_firmware_provenance. Harmless no-op on
            # pre-v9 firmware (unknown command -> no reply).
            try:
                self._send("VERSION")
            except Exception:
                pass

    def _backfill_firmware_provenance(self) -> None:
        """Fold the firmware build identity (git SHA + build stamp from the VERSION
        reply) into the manifest provenance and rewrite it.

        The host sends ``VERSION`` at Session Start (in ``_mark_session_start``),
        but the reply arrives on the serial stream a few ms later - after the
        manifest's ``provenance`` block was already collected and first written. So
        when the reply is captured we patch the persisted manifest. No-op before a
        manifest/provenance exists, or when nothing changed (pre-v9 firmware never
        replies, so the fields stay ``"unknown"``). see docs/decisions/0193
        """
        m = self._manifest
        if not self._active or m is None or not getattr(m, "provenance", None):
            return
        prov = dict(m.provenance)
        sha = self._firmware_git_sha or "unknown"
        build = self._firmware_build or "unknown"
        changed = False
        if prov.get("firmware_git_sha") != sha:
            prov["firmware_git_sha"] = sha
            changed = True
        if prov.get("firmware_build") != build:
            prov["firmware_build"] = build
            changed = True
        if (prov.get("firmware_proto_seen") in (None, "unknown")
                and self._firmware_proto is not None):
            prov["firmware_proto_seen"] = self._firmware_proto
            changed = True
        if changed:
            m.set_provenance(prov)
            self._write_manifest()

    def _backfill_format_manifest(self) -> None:
        """Fill the firmware proto (and the S/L polarity it implies) into this
        session's ``config/format.json`` once it is known.

        ``format.json`` is written at Start, before the reply to the ``VERSION``
        sent there arrives (and ``0,PROTO`` is only emitted at the Due's boot), so
        it would otherwise record ``sensor_polarity: "unknown"``. Only while a
        session is active, so a reboot after Stop can't edit a closed bundle; a
        recorded proto is never overwritten. see docs/decisions/0200
        """
        if not self._active or not self._format_path or self._firmware_proto is None:
            return
        from tmaze.core.phase3 import bundle_format
        proto = self._firmware_proto
        session_config.update_format_manifest(
            self._format_path,
            lambda fmt: bundle_format.backfill_firmware_proto(fmt, proto))

    # ------------------------------------------------------- path resolution
    def _resolve_paths(self, reschedule: bool = True) -> None:
        """Fill in each recorder's output path as it becomes available, rewriting
        the manifest when something changes; re-poll while the session is active."""
        if not self._active or self._manifest is None:
            return
        # Video stopped while the session runs and the operator did not end
        # the segment (a write failure or a lost camera, ADR-0316): pause
        # before this poll writes anything (ADR-0321).
        if reschedule:
            self._take_lost_segment()
        # Fold any Phase 3 intervention events queued since the last poll into the
        # note log (docs/decisions/0111) - this poll is the Tk-thread drain point.
        self._drain_interventions()
        # Task rewards are added to the ledger on the actuation threads.
        self._write_deliveries()
        changed = False

        # The single-video streams describe segment 1 only (ADR-0314). The
        # stats file is written only when that segment closes, so find its
        # companions from the video already in the manifest.
        listed = self._manifest.streams.get("camera_video")
        video = (os.path.join(self._session_dir or "", listed)
                 if isinstance(listed, str) and listed else None)
        if video:
            # Listed only once written, so the manifest never names a missing file.
            base = os.path.splitext(video)[0]
            for key, suffix in _CAMERA_COMPANIONS:
                if os.path.exists(base + suffix):
                    changed |= self._set_stream_path(key, base + suffix)
        for segment in self._video_segments():
            base = os.path.splitext(recording_layout.resolve(
                self._session_dir or "", segment["video"]))[0]
            for key, suffix in _SEGMENT_COMPANIONS:
                if segment.get(key) is None and os.path.exists(base + suffix):
                    segment[key] = bundle_relative(base + suffix, self._session_dir or "")
                    changed = True
        # The recorded task's data files: Phase 3's trial file and excursion
        # log (ADR-0109), or the Rules tab's event log (ADR-0245). Restart
        # can still change the current file until DC06c.
        task = self._session_task()
        for key, path in self._ask(task, task.stream_paths, {}).items():
            if (path and path_within_session(path, self._session_dir or "")
                    and self._set_stream_path(key, path)):
                changed = True

        if changed:
            self._write_manifest()

        # Keep the write-failure warning current over the live status line
        # (docs/decisions/0174): a manifest / notes / serial write may have failed
        # since the last poll, so re-render the ACTIVE status with the warning
        # prefixed while any slot is failing.
        if self._write_errors and self._status_base:
            self._set_status(self._status_base)

        if reschedule and self._active and not self._closed:
            try:
                self._resolve_after = self.frame.after(
                    RESOLVE_INTERVAL_MS, self._resolve_paths)
            except tk.TclError:
                self._resolve_after = None

    def _owned_video(self):
        """The session's saving video segment. Never adopt or stop an
        independent Record-button file."""
        path = self._camera_path()
        if path and self._video_dir and path_within_session(path, self._video_dir):
            stem = os.path.splitext(os.path.basename(path))[0]
            n = len(self._video_segments())
            if stem in {recording_layout.segment_stem(self._session_id, k)
                        for k in (n, n + 1) if k >= 1}:
                return path
        return None

    def _open_segment(self, n: int) -> str:
        """Have the camera start video segment ``n`` and confirm its files.
        Files a failed earlier try left under this segment's name are moved
        aside first, never overwritten (docs/decisions/0318)."""
        self._keep_partial_segment_files(n)
        if not self._camera_start(self._video_dir, n):
            raise OSError("Video or frame log not ready; check Camera and storage")
        video = self._owned_video()
        if not video or not os.path.isfile(video):
            raise OSError("No confirmed video in this session")
        if not os.path.isfile(os.path.splitext(video)[0] + ".csv"):
            raise OSError("Missing video frame log")
        return video

    def _keep_partial_segment_files(self, n: int) -> None:
        """Rename what a failed start of segment ``n`` left in ``video/`` (the
        video, frame log and companions share its stem) to ``<name>.partial<k>``,
        so the next try cannot overwrite that evidence. Raises ``OSError`` if one
        cannot be moved: the try then fails instead of overwriting it."""
        stem = recording_layout.segment_stem(self._session_id, n)
        folder = self._video_dir
        if not folder or not os.path.isdir(folder):
            return
        for name in sorted(os.listdir(folder)):
            if not (name.startswith(stem) and name[len(stem):len(stem) + 1] in (".", "_")):
                continue
            if ".partial" in name:
                continue
            # Segment 1's stem is the bare session id: <id>_v02... is another
            # segment's file, not segment 1's.
            if n == 1 and re.match(r"_v\d{2}", name[len(stem):]):
                continue
            k = 1
            while os.path.exists(os.path.join(folder, f"{name}.partial{k}")):
                k += 1
            os.rename(os.path.join(folder, name),
                      os.path.join(folder, f"{name}.partial{k}"))
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                f"kept partial video file {name} as {name}.partial{k}")

    def _add_segment(self, video: str, n: int, started_by: str) -> None:
        """Add a confirmed segment to the manifest's format-12 history.
        Segment 1 also fills the single-video streams older readers use
        (docs/decisions/0314, 0315)."""
        base, ext = os.path.splitext(video)
        if n == 1:
            self._set_stream_path("camera_video", video)
            self._set_stream_path("camera_sidecar", base + ".csv")
            ext = ext.lower()
            self._manifest.set_stream("camera_codec", _CODEC_BY_EXT.get(ext, ext.lstrip(".")))
            for key, suffix in _CAMERA_COMPANIONS:
                if os.path.exists(base + suffix):
                    self._set_stream_path(key, base + suffix)
        folder = self._session_dir or ""
        self._video_segments().append(recording_layout.new_segment(
            n, bundle_relative(video, folder), bundle_relative(base + ".csv", folder),
            clock_snapshot(), started_by))
        self._video_wanted = True
        self._note_video_error_baseline()

    def _video_open(self) -> bool:
        """Whether the last segment has not ended yet."""
        segments = self._video_segments()
        return bool(segments) and not segments[-1].get("ended_by")

    def _on_video_toggle(self) -> None:
        """Record video clicked. Idle: only the choice for the next Start.
        During a saved session: end or start a video segment; the task, clock,
        tracking and session id are untouched (docs/decisions/0316)."""
        if not self._active:
            self._on_choice_changed()
            return
        try:
            wanted = bool(self._video_var.get())
        except tk.TclError:
            return
        if self.is_stopping() or not self._session_choices.save:
            self._show_video_state()
            return
        # A segment the camera already stopped by itself is a loss, whatever
        # the click asks for, not a deliberate video-off (ADR-0321).
        self._take_lost_segment()
        if wanted and not self._video_open():
            before = self._video_wanted
            self._video_wanted = True
            if not self._start_video_segment():
                # A failed try to turn deliberate video-off back on is not a
                # loss of requested video; a failed recovery stays one.
                self._video_wanted = before
        elif not wanted and self._video_open():
            self._video_wanted = False      # deliberate: never a fault (ADR-0318)
            self._stop_video_segment()
        self._show_video_state()

    def _show_video_state(self) -> None:
        """Keep the Record video box showing whether video is being saved."""
        try:
            if self._video_var.get() != self._video_open():
                self._video_var.set(self._video_open())
        except tk.TclError:
            pass
        self._refresh_bench_banner()

    def _start_video_segment(self) -> bool:
        """Start the next segment; True once it is confirmed saving. After lost
        video it is a ``recovery`` segment, which Resume waits for (ADR-0318)."""
        segments = self._video_segments()
        n = len(segments) + 1
        if self._camera_path():
            self._set_status("Video not started: the Camera tab is recording on its own. "
                             "Stop that recording first.")
            return False
        # Ask how the lost segment's files closed before a new recording
        # makes the camera forget it (ADR-0321). The camera is idle here.
        if self._close_unclaimed is not None:
            self._close_camera_segment()
            self._write_manifest()
        started_by = "recovery" if self._video_lost_since_pause else "operator"
        try:
            video = self._open_segment(n)
            self._add_segment(video, n, started_by)
            if not self._write_manifest():
                raise OSError("Cannot save session manifest")
            with self._camera.recording_handoff(video):
                pass
        except Exception as exc:
            if self._owned_video():
                self._close_camera_segment()
            if len(segments) == n:
                self._end_segment("lost")
                self._write_manifest()
            self._set_status(f"Video segment {n} not started: {exc}. The session "
                             "continues without video.")
            return False
        # A recovery segment counts once it has saved a frame
        # (_new_segment_confirmed), not when its file opens.
        self._set_status(f"ACTIVE  {self._session_id}  [video on: segment {n}]")
        return True

    def _stop_video_segment(self) -> None:
        n = len(self._video_segments())
        # Mark the end first, so the poll never reads it as lost video.
        self._end_segment("operator")
        closed = self._close_camera_segment()
        self._write_manifest()
        self._set_status(f"ACTIVE  {self._session_id}  [video off after segment {n}"
                         + ("" if closed else "; its files may be incomplete") + "]")

    def _close_camera_segment(self) -> bool:
        """Stop the camera's recording; False when its files did not close
        cleanly (still closing at the timeout, a failed final write or close,
        or stopping raised). The segment is then marked
        ``close_incomplete`` and noted, so neither Stop nor the bundle checker
        calls it a clean end (design section 9)."""
        target = self._close_unclaimed
        self._close_unclaimed = None
        try:
            closed = self._camera.stop_recording() is not False
        except Exception as error:
            runtime_errors.report("video_close", error)
            closed = False
        if not closed:
            segments = self._video_segments()
            if segments:
                # The camera's answer belongs to the segment it stopped by
                # itself, when one is waiting, else to the last one.
                index = target - 1 if target and target <= len(segments) else -1
                segments[index]["close_incomplete"] = True
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                "video files did not close cleanly when recording stopped; "
                                "the segment may be incomplete")
        return closed

    # ------------------------------------------------- faults (ADR-0317/0318)
    def _begin_fault_watch(self, mode: str, prepared) -> None:
        """Start watching the rig for this session: fresh fault memory, so a
        fault from an earlier session never carries over."""
        self._faults = fault_policy.SessionFaults()
        self._fault_kinds = set()
        self._fault_started_mono = time.monotonic()
        try:
            self._plan_minutes = self._plan_limit_minutes(prepared, mode)
        except (KeyError, TypeError, ValueError):
            self._plan_minutes = None     # Start already checked this plan
        self._paused_s = 0.0
        self._paused_since = None
        self._free_bytes = None
        self._free_checked_mono = 0.0
        self._tracking_seen_on = None
        self._video_lost_since_pause = False
        self._close_unclaimed = None

    def _note_video_error_baseline(self) -> None:
        """Count the video writers' errors so far: only new ones are a loss of
        THIS segment (the error list keeps earlier segments' errors)."""
        base = {}
        for source in fault_policy.VIDEO_SOURCES:
            entry = runtime_errors.get(source)
            base[source] = entry.count if entry is not None else 0
        self._video_err_base = base

    def _failing_sources(self) -> frozenset:
        """Runtime-error sources failing now: record writers (latched by the
        policy) and video writers with an error since this segment began."""
        # A copy: the serial reader thread may add a slot meanwhile.
        out = {_SLOT_SOURCE[slot] for slot in tuple(self._write_errors)
               if slot in _SLOT_SOURCE}
        for entry in runtime_errors.entries():
            if entry.source in fault_policy.RECORD_SOURCES:
                out.add(entry.source)
            elif (entry.source in fault_policy.VIDEO_SOURCES
                  and entry.count > self._video_err_base.get(entry.source, 0)):
                out.add(entry.source)
        return frozenset(out)

    def _free_space(self, now: float) -> Optional[int]:
        """Free bytes under the session folder, measured at most every 5 s."""
        if now - self._free_checked_mono >= FREE_SPACE_CHECK_S or self._free_checked_mono == 0.0:
            try:
                self._free_bytes = shutil.disk_usage(self._session_dir or ".").free
            except OSError:
                self._free_bytes = None
            self._free_checked_mono = now
        return self._free_bytes

    def _camera_health(self, now: float) -> dict:
        """The camera's health report; a stand-in camera without one (tests)
        counts as healthy."""
        get = getattr(self._camera, "health", None)
        health = get() if callable(get) else None
        if health is None:
            return {"camera_open": True, "last_frame": now, "tracking_on": True,
                    "last_usable_track": now, "codec": "h264", "head_mode": False,
                    "head_helper_running": True}
        return health

    def _fault_observations(self, now: float, task_active: bool):
        """The rig as :mod:`fault_policy` sees it at ``now`` (Tk thread)."""
        health = self._camera_health(now)
        video_saving = bool(self._video_open() and self._owned_video() is not None)
        level = disk_space.LEVEL_OK
        if self._session_choices is not None and self._session_choices.save:
            codec = health.get("codec") if self._video_wanted else None
            level = disk_space.storage_level(self._free_space(now), codec,
                                             paths.low_disk_warn_gb(),
                                             self._training_minutes_left(now))
        return fault_policy.Observations(
            now=now, started_at=self._fault_started_mono, task_active=task_active,
            camera_open=bool(health["camera_open"]), last_frame_at=health["last_frame"],
            tracking_on=bool(health["tracking_on"]),
            last_usable_track_at=health["last_usable_track"],
            video_requested=self._video_wanted, video_saving=video_saving,
            head_mode=bool(health.get("head_mode")),
            head_helper_running=bool(health.get("head_helper_running", True)),
            failed_sources=self._failing_sources(), space_level=level,
            video_last_write_at=health.get("last_write") if video_saving else None)

    def _training_minutes_left(self, now: float) -> Optional[float]:
        """Minutes of training left under the plan's time limit, or None with
        no limit. Paused time is not training (ADR-0300), so it is not spent:
        the drive still has to hold the rest of the session after a pause."""
        if self._plan_minutes is None:
            return None
        paused = self._paused_s
        if self._paused_since is not None:
            paused += now - self._paused_since
        training = max(0.0, now - self._fault_started_mono - paused)
        return max(0.0, self._plan_minutes - training / 60.0)

    def _track_pause(self, now: float, paused: bool) -> None:
        """Count paused time as seen by the fault poll."""
        if paused and self._paused_since is None:
            self._paused_since = now
        elif not paused and self._paused_since is not None:
            self._paused_s += max(0.0, now - self._paused_since)
            self._paused_since = None

    def _poll_faults(self) -> None:
        """Every poll while a session is active: assess the rig, tell the
        operator what is wrong, and pause the task when the policy says so.
        Never resumes anything (docs/decisions/0318)."""
        faults = self._faults
        if not self._active or faults is None or self.is_stopping():
            return
        now = time.monotonic()
        task = self._session_task()
        task_active = self._task_active()
        obs = self._fault_observations(now, task_active)
        assessment = faults.assess(obs)
        # Pause (which withdraws automatic task permission) before anything
        # that can block this thread: closing a stalled writer can take
        # WRITER_CLOSE_TIMEOUT_S, and notes are file writes (ADR-0321).
        pause = assessment.action in (fault_policy.ACTION_PAUSE_NOW,
                                      fault_policy.ACTION_HALT)
        if assessment.action == fault_policy.ACTION_PAUSE_BETWEEN_TRIALS:
            pause = bool(self._ask(task, task.at_safe_point, True))
        paused_cause = ""
        if pause:
            paused_cause = self._pause_task(
                assessment.pause_cause or fault_policy.RECORD_LOST, assessment.halted)
        paused = bool(self._ask(task, task.is_paused, False))
        self._track_pause(now, paused)
        self._take_lost_segment()
        self._note_fault_changes(assessment, obs)
        if paused_cause:
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                f"training paused automatically: {paused_cause}")
        # Video lost while its file is still open (a stalled writer, a failed
        # sidecar): end that segment as lost, so even a writer that recovers
        # by itself leaves Resume waiting for a new segment (ADR-0320).
        if fault_policy.VIDEO_LOST in assessment.kinds() and self._owned_video() \
                and self._end_segment("lost"):
            self._close_camera_segment()
            self._write_manifest()
            lost = next(f.text for f in assessment.faults
                        if f.kind == fault_policy.VIDEO_LOST)
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                f"video segment closed as lost: {lost}")
            self._show_video_state()
        if assessment.close_video and (paused or not task_active) and self._video_open():
            self._close_video_for_space()

    def _task_active(self) -> bool:
        """Whether the session's task can still act. Phase 3 has nothing left
        to pause once its limit ended it; Rules Shaping still pays lick
        top-ups then, so a fault pauses those too."""
        if self._mode == session_meta.MODE_FREE:
            return False
        task = self._session_task()
        return (self._mode == session_meta.MODE_RULES
                or self._ask(task, task.limit_reached, None) is None)

    def _pause_task(self, cause: str, halted: bool = False) -> str:
        """Pause the task for a fault, which withdraws automatic task
        permission at once. Returns ``cause`` when this call paused it."""
        task = self._session_task()
        if self._mode == session_meta.MODE_FREE or not (self._task_active() or halted):
            return ""
        if self._ask(task, task.is_paused, False):
            return ""
        self._ask(task, task.set_paused, None, True, cause)
        return cause if self._ask(task, task.is_paused, False) else ""

    def _take_lost_segment(self) -> bool:
        """The camera stopped the open segment by itself (a failed frame
        write, a lost camera): pause the task first, then end the segment as
        lost, so Resume waits for a recovery segment or the operator's choice
        to go on without video. Every place that can notice this first (the
        fault poll, the path poll, the Record video box) comes here, so the
        task never keeps permission while the loss is written down
        (ADR-0321). True when it ended a segment."""
        if (not self._active or not self._video_wanted or not self._video_open()
                or self._owned_video()):
            return False
        paused_cause = self._pause_task(fault_policy.VIDEO_LOST)
        if not self._end_segment("lost"):
            return False
        self._close_unclaimed = len(self._video_segments())
        self._show_video_state()
        if paused_cause:
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                f"training paused automatically: {paused_cause}")
        self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                            "video segment ended as lost: the camera stopped "
                            "recording by itself")
        self._write_manifest()
        return True

    def _note_fault_changes(self, assessment, obs) -> None:
        """One note when a fault begins and one when it clears; the status line
        shows what is wrong now. Also notes tracking switched on or off."""
        if self._tracking_seen_on is not None and obs.tracking_on != self._tracking_seen_on:
            self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                "tracking switched " + ("on" if obs.tracking_on else "off"))
        self._tracking_seen_on = obs.tracking_on
        kinds = set(assessment.kinds())
        if kinds == self._fault_kinds:
            return
        for fault in assessment.faults:
            if fault.kind not in self._fault_kinds:
                tag = ("; the session is incomplete"
                       if fault.kind == fault_policy.RECORD_LOST else "")
                self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                                    f"FAULT {fault.kind}: {fault.text}{tag}")
        for kind in sorted(self._fault_kinds - kinds):
            self._add_auto_note(session_notes.AUTO_RIG_ERROR, f"fault cleared: {kind}")
        self._fault_kinds = kinds
        if assessment.faults:
            text = " ".join(f.text for f in assessment.faults)
            self._set_status(f"ACTIVE  {self._session_id}  [{text}]")
        elif self._ask(self._session_task(), self._session_task().is_paused, False):
            self._set_status(f"ACTIVE  {self._session_id}  [faults cleared; Resume "
                             "when ready]")
        else:
            self._set_status(f"ACTIVE  {self._session_id}")

    def _close_video_for_space(self) -> None:
        """Close the saving segment because the drive is nearly full. It is
        recorded as lost, so Resume waits for space and a new segment."""
        self._end_segment("lost")
        self._close_camera_segment()
        self._write_manifest()
        self._add_auto_note(session_notes.AUTO_RIG_ERROR,
                            "video closed: the recordings drive is nearly full")
        self._show_video_state()

    def resume_refusal(self, without_video: bool = False) -> str:
        """Why Resume is not allowed now, in plain words, or "" (ADR-0318).
        ``without_video``: as if video were off by choice (ADR-0321)."""
        faults = self._faults
        if not self._active or faults is None:
            return ""
        task = self._session_task()
        now = time.monotonic()
        obs = self._fault_observations(now, True)
        if without_video:
            # What would still block once video is off by choice.
            obs = dataclasses.replace(obs, video_requested=False, video_saving=False,
                                      video_last_write_at=None)
        limit = self._ask(task, task.limit_reached, None) is not None
        return " ".join(faults.resume_blockers(
            obs, limit_reached=limit,
            new_segment_confirmed=without_video or self._new_segment_confirmed(obs, now)))

    def _new_segment_confirmed(self, obs, now: float) -> bool:
        """After lost video, True once the recovery segment is saving and has
        saved at least one frame: an opened file alone is not footage
        (ADR-0320). Clears the loss once seen."""
        if not self._video_lost_since_pause:
            return True
        if not obs.video_saving or not self._video_segments() or \
                self._video_segments()[-1].get("started_by") != "recovery":
            return False
        saved = self._camera_health(now).get("frames_saved", 1)
        if not saved:
            return False
        self._video_lost_since_pause = False
        return True

    def toggle_pause(self, tab) -> None:
        """The Pause/Resume button: Resume goes through the fault check. After
        lost video with no segment open, every other fault must be clear and
        the operator confirms going on without video (owner decision D-05,
        ADR-0321)."""
        if tab.is_paused():
            self._take_lost_segment()
            without_video = self._video_lost_since_pause and not self._video_open()
            why = self.resume_refusal(without_video=without_video)
            if why:
                self._set_status(f"ACTIVE  {self._session_id}  [Resume refused: {why}]")
                return
            if without_video:
                if not self._confirm_resume_without_video():
                    return
                # A fault may have begun while the question was open.
                why = self.resume_refusal()
                if why:
                    self._set_status(f"ACTIVE  {self._session_id}  [Resume refused: {why}]")
                    return
        tab.set_paused(not tab.is_paused())

    def _confirm_resume_without_video(self) -> bool:
        """Ask whether to resume without video after a loss (default No). Yes
        makes video off a deliberate choice and saves it as a session note."""
        title = "Resume without video?"
        message = ("Video was lost and no new segment is being saved.\n\n"
                   "Resume training without video? Your choice is saved as a "
                   "session note.\n\n(No = stay paused; tick Record video to "
                   "start a new segment.)")
        if self._confirm is not None:
            ok = bool(self._confirm(title, message))
        else:
            try:
                ok = bool(messagebox.askyesno(title, message, parent=self.frame,
                                              default=messagebox.NO))
            except tk.TclError:
                ok = False
        if not ok:
            self._set_status(f"ACTIVE  {self._session_id}  [still paused: tick "
                             "Record video to start a new segment, or Resume and "
                             "confirm to continue without video]")
            return False
        self._video_wanted = False
        self._video_lost_since_pause = False
        self._add_auto_note(session_notes.AUTO_RESUME_WITHOUT_VIDEO,
                            "operator confirmed: continue training without video "
                            "after lost video")
        return True

    def _plan_limit_minutes(self, prepared, mode: str) -> Optional[float]:
        """The session's time limit in minutes from the frozen plan, or None
        (no limit or Free Recording). A plan that reached Start was already
        validated, so a value it cannot read here is a fault, not "no limit"."""
        if prepared is None or mode == session_meta.MODE_FREE:
            return None
        return session_plan.time_limit_minutes(prepared.proposed)

    def _start_space_refusal(self, prepared, mode: str, choices):
        """Refuse Start when the drive cannot hold the session and its closing
        files (ADR-0317). None when it can, or nothing is saved."""
        if not choices.save:
            return None
        path = self._bench_root() if choices.bench else self._recordings_root
        while path and not os.path.isdir(path):
            parent = os.path.dirname(path)
            if not parent or parent == path:
                break
            path = parent
        try:
            free: Optional[int] = shutil.disk_usage(path or os.path.abspath(os.sep)).free
        except OSError:
            free = None
        codec = self._camera_health(time.monotonic()).get("codec") if choices.video else None
        try:
            minutes = self._plan_limit_minutes(prepared, mode)
        except (KeyError, TypeError, ValueError) as exc:
            return session_start.Refusal(
                "Start refused: session limit unreadable",
                "Session - session limit unreadable",
                f"The session's time limit could not be read ({exc}), so the "
                f"space it needs cannot be checked. Review the settings and "
                f"try again.")
        check = disk_space.start_space_check(free, codec, minutes)
        if check.ok:
            return None
        return session_start.Refusal("Start refused: not enough disk space",
                                     "Session - not enough disk space", check.reason)

    def _video_segments(self) -> list:
        block = self._manifest.video if self._manifest is not None else None
        return block["segments"] if block else []

    def _end_segment(self, ended_by: str) -> bool:
        """Record why the saving video segment ended; True if one was open."""
        segments = self._video_segments()
        if not segments:
            return False
        ended = recording_layout.end_segment(segments[-1], clock_snapshot(), ended_by)
        if ended and ended_by == "lost":
            self._video_lost_since_pause = True     # Resume needs a new segment
        return ended

    def _start_tracking(self) -> None:
        """Open the session's tracking file (docs/decisions/0315); a file that
        cannot be created fails Start like the video does (ADR-0297)."""
        path = recording_layout.resolve(self._session_dir,
                                        recording_layout.tracking_path(self._session_id))
        header = {"session_id": self._session_id, "animal": self._manifest.animal,
                  "t0_wall": self._manifest.t0.get("wall"),
                  "t0_mono": self._manifest.t0.get("mono")}
        if self._camera is None or not self._camera.start_tracking_log(path, header):
            raise OSError("Tracking file not ready; check Camera and storage")
        self._tracking_on = True
        self._set_stream_path(TRACKING_STREAM_KEY, path)

    def _stop_tracking(self) -> None:
        """Write the rest of the tracking file and close it."""
        if not self._tracking_on:
            return
        self._tracking_on = False
        try:
            finished = self._camera.stop_tracking_log()
        except Exception as exc:
            runtime_errors.report(tracking_log.ERROR_SOURCE, exc, kind=runtime_errors.KIND_WRITE)
            return
        if not finished:
            # The writer's own failure is already reported; this covers a timeout.
            if runtime_errors.get(tracking_log.ERROR_SOURCE) is None:
                runtime_errors.report(tracking_log.ERROR_SOURCE,
                                      "the tracking file did not finish closing",
                                      kind=runtime_errors.KIND_WRITE)

    def _camera_start(self, out_dir: str, segment: int) -> bool:
        # Never retry a TypeError as an unanchored manual request (ADR-0297).
        return self._camera is not None and self._camera.start_recording(
            self._session_id, out_dir=out_dir, session_t0=self._manifest.t0,
            animal=self._manifest.animal, segment=segment)

    def _set_stream_path(self, name: str, path: str) -> bool:
        """Record one stream file in the manifest, relative to the bundle folder
        when it lies inside it (docs/decisions/0249). True if the entry changed."""
        value = bundle_relative(path, self._session_dir or "")
        if self._manifest.streams.get(name) == value:
            return False
        self._manifest.set_stream(name, value)
        return True

    def _camera_path(self) -> Optional[str]:
        if self._camera is None or not hasattr(self._camera, "current_recording_path"):
            return None
        try:
            return self._camera.current_recording_path()
        except Exception:
            return None

    # ---------------------------------------------------- filtered serial file
    def _open_serial(self, path: str) -> bool:
        """Open the per-session filtered serial file and write its header. Returns
        False (leaving no handle) if it can't be opened."""
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self._serial_file = open(path, "w", encoding="utf-8", newline="")
            self._serial_file.write(
                "# per-session serial capture: the COMPLETE verbatim stream "
                "received between Start and Stop - see docs/decisions/0178, 0124\n")
            self._serial_file.write(f"# session_id={self._session_id}\n")
            self._serial_file.write(
                "# wall_clock_iso = host wall clock at line RECEIPT (time.time() on "
                "the reader thread, docs/decisions/0175), NOT decision time; "
                "firmware_line = ms,TYPE,payload...\n")
            self._serial_file.write(
                "# wall_clock_iso,firmware_line\n")
            self._serial_file.flush()
            return True
        except OSError:
            self._close_serial()
            return False

    def _write_serial(self, line: str, recv_wall: Optional[float] = None) -> None:
        """Append one matched firmware line, host-wall-clock stamped (rig_logger
        column format). Never raises into the serial callback. A failure is
        recorded so the status line warns the serial log is not on disk
        (docs/decisions/0174); recorded WITHOUT a timeline note (this runs on the
        serial reader thread, not the Tk thread that owns the note log) and only
        on failure - the per-line success path stays off the write-error map so a
        recorded warning persists rather than flapping on this hot stream.

        ``recv_wall`` is the reader-thread RECEIPT wall clock (time.time()) taken
        the instant the line arrived (docs/decisions/0175); it is used verbatim so
        the stamp reflects when the host had the bytes, not when this Tk callback
        ran. It falls back to ``datetime.now()`` only when absent (a line that
        carried no receipt stamp)."""
        try:
            ts = receipt_iso(recv_wall) if recv_wall is not None else now_iso()
            self._serial_file.write(f"{ts},{line}\n")
            self._serial_file.flush()
        except (OSError, ValueError) as exc:
            self._record_write_result(
                "serial", getattr(self._serial_file, "name", None), exc,
                note=False)

    def _close_serial(self) -> None:
        if self._serial_file is not None:
            try:
                self._serial_file.close()
            except OSError:
                pass
            self._serial_file = None

    # ------------------------------------------------------ config snapshot
    def _capture_config(self, config_dir: str, task, session_id, frozen=None):
        """Copy the reproducibility-critical config into ``config/`` and record it
        in the manifest (docs/decisions/0072).

        The host-local files (zones/ROI/landmarks/scale, phase3.json, rules.json)
        are found by session_config itself, except that the bundle's
        ``phase3.json`` is the file as the Phase 3 tab loaded it, and the
        settings the run uses, each with its source, are written beside it as
        ``session_settings_used.json`` (docs/decisions/0277); in a Rules
        Shaping session it is ``rules.json`` that is replaced, by the file
        byte for byte as the Rules tab last loaded or saved it
        (docs/decisions/0282). The injected
        ``config_inputs`` provider supplies the
        extras that aren't plain host files (the lens calibration JSON, the active
        rat and blocker models, a loaded .pfs, head_net.json) and the live scalars
        (camera transform + acquisition settings, tracker params, both maze-state
        views; WP-3C4). For prepared sessions, capture the required bytes
        before binding the run. Legacy and Free retain best-effort capture.
        """
        extra_sources = None
        runtime_params = None
        if self._config_inputs is not None:
            try:
                inputs = self._config_inputs() or {}
                extra_sources = inputs.get("files") or None
                runtime_params = inputs.get("params") or None
            except Exception:
                pass
        # The archived phase3.json is the file as the Phase 3 tab loaded it, and
        # what the run uses - the tab's values, the per-animal reward and cue
        # side, a cued preset, the probe tick - is listed with each value's
        # source in session_settings_used.json (docs/decisions/0277). A Rules
        # Shaping session did not run Phase 3, so its bundle keeps the plain
        # host phase3.json; what it replaces instead is rules.json, with the
        # file byte for byte as the Rules tab last loaded or saved it - the
        # file on disk may have been edited since; the profile in use is in
        # session_settings_used.json (docs/decisions/0282). Each mode leaves
        # the other mode's file as the plain copy.
        archived = None if frozen else self._ask(task, task.config_copy, None)
        json_overrides = ({} if archived is None
                          else {archived[0]: archived[1]})
        used = None if frozen else self._ask(task, task.settings_used, None)
        if used:
            json_overrides[settings_used.FILE_NAME] = settings_used.build_record(
                session_id=self._session_id, session_mode=self._mode,
                stage=self._session_stage,
                settings_from=used["settings_from"],
                settings=used["settings"])
        # Extra settings files the task ran on, e.g. the cued presets file of
        # a rat with a preset (docs/decisions/0275).
        task_files = self._ask(task, task.config_files, {}) or {}
        if task_files:
            extra_sources = {**(extra_sources or {}), **task_files}
        from tmaze.core.phase3 import bundle_format
        return session_config.write_config_snapshot(
            config_dir, session_id=session_id,
            extra_sources=extra_sources, runtime_params=runtime_params,
            format_manifest=bundle_format.format_manifest(firmware_proto=self._firmware_proto),
            json_overrides=json_overrides or None, frozen_files=frozen)

    def _write_config_snapshot(self, config_dir: str, result=None) -> bool:
        if result is None:
            result = self._capture_config(config_dir, self._session_task(), self._session_id)
        for name in ("config_snapshot.json", "format.json", settings_used.FILE_NAME):
            if not os.path.isfile(os.path.join(config_dir, name)):
                raise OSError(f"Missing {name}")
        self._format_path = result["format_path"]
        if self._manifest is not None:
            self._set_stream_path("config_dir", result["config_dir"])
            self._set_stream_path("config_snapshot", result["snapshot_path"])
        return not result["missing"]

    # ---------------------------------------------------- end-of-session summary
    def _write_session_summary(self) -> None:
        """Build the per-session behavioral summary and write it as JSON + text
        into the session's summary/ folder, recording both paths in the manifest
        (docs/decisions/0071).

        The task's part comes from its tab (``summary_inputs``; the arguments
        are built in core/session/task_summary): for Phase 3 the cued stats over
        the published table (phase3_stats.compute, as the live behavior panel)
        plus the panel's locomotor snapshot (via the injected provider), so
        nothing is recomputed here. Best-effort: any failure must not break a
        clean Stop, so the whole build/write is guarded.

        A Rules Shaping session's summary (docs/decisions/0245) carries the
        notes, the operator's hand-given water and the rule-fired reward water
        (the pulses the Rules tab counted between Start and Stop) - and none of
        the Phase 3 inputs, which would be left over from an earlier run.
        """
        if self._manifest is None or self._session_dir is None:
            return
        try:
            # The task's part of the summary; a tab whose answer raises is
            # reported and gives what a session with no task data gives, with
            # a note saying so - the operator sets the supplement from this
            # summary (docs/decisions/0265).
            task = self._session_task()
            ctx = task_interface.SummaryContext(
                t0_iso=(self._manifest.t0 or {}).get("iso"),
                session_dir=self._session_dir,
                locomotor=self._locomotor_snapshot)
            inputs = self._ask(task, task.summary_inputs, None, ctx)
            if inputs is None:
                inputs = task_interface.NoTask(self._mode).summary_inputs(ctx)
                if not task_interface.is_no_task(task):
                    self._note_task_data_missing(self._mode)
            notes = self._load_notes_entries()
            summary = session_summary.build_summary(
                session_id=self._session_id, animal=self._manifest.animal,
                t0=self._manifest.t0, t_end=self._manifest.t_end,
                notes=notes, reward_liquid=self._prepared_liquid or self._center_liquid(),
                manual_pulses=self._operator_pulses,
                other_valve_pulses=self._operator_other_valves,
                # Task sends reach the ledger only through the shared
                # dispatcher; a local one holds the presses alone.
                reward_account=(self._closed_account
                                if self._dispatcher is not None else None),
                delivery_record=self._closed_record,
                **inputs)
            self._last_summary = summary
            summary_dir = os.path.join(self._session_dir, SUMMARY_SUBDIR)
            json_path = os.path.join(
                summary_dir, f"session_summary_{self._session_id}.json")
            text_path = os.path.join(
                summary_dir, f"session_summary_{self._session_id}.txt")
            try:
                self._atomic_write(json_path, summary.render_json())
                self._atomic_write(text_path, summary.render_text())
            except OSError as exc:
                # Surface it rather than silently losing the end-of-session summary
                # (docs/decisions/0174); the stream pointers stay unset so the
                # manifest never points at a file that isn't there.
                self._record_write_result("summary", json_path, exc)
                # Red badge too; the line above already added the note.
                runtime_errors.report("session_summary", exc,
                                      prefix="summary not saved: ",
                                      kind=runtime_errors.KIND_WRITE)
                self._err_noted.add("session_summary")
            else:
                self._record_write_result("summary", json_path, None)
                self._set_stream_path("summary_json", json_path)
                self._set_stream_path("summary_text", text_path)
        except Exception as exc:
            # A crash while BUILDING the summary must not break Stop, but it is
            # not silent either: red badge, status-line warning, session note
            # (docs/decisions/0255).
            runtime_errors.report("session_summary", exc,
                                  kind=runtime_errors.KIND_WRITE)
            self._write_errors["summary"] = (
                f"session_summary_{self._session_id}.json")

    def _records_phase3(self) -> bool:
        """Whether the session being recorded is a real Phase 3 session (not
        Rules, Free or a Bench / Test Run)."""
        return (self._mode not in (session_meta.MODE_RULES,
                                   session_meta.MODE_FREE)
                and not self._session_bench)

    def _note_earlier_sessions(self, animal: str, date: str) -> Optional[str]:
        """At a Phase 3 Start: if this rat already ran Phase 3 sessions today
        since the program opened, put an information-only note naming them
        on the timeline and return a short status text; else None. The new
        session's limit is fresh and its water its own (docs/decisions/0285);
        nothing is enforced."""
        if not self._records_phase3() or not self._earlier_sessions:
            return None
        try:
            normalize = self._current_registry(self._mode).normalize
        except Exception:
            normalize = None
        text = session_start.earlier_session_note(
            self._earlier_sessions, animal=animal, date=date,
            normalize=normalize)
        if not text:
            return None
        self._add_auto_note(session_notes.AUTO_EARLIER_SESSION, text)
        return "rat already ran Phase 3 today - see notes"

    def _remember_earlier_session(self) -> None:
        """At a Phase 3 Stop: keep what the session ran for a later Start of
        the same rat that day (docs/decisions/0285): its scored trials and
        task water from the summary just built, and the probe from the
        bundle's settings record. Best-effort: Stop must finish even when the
        summary could not be built (ADR-0255), so each part that fails stays
        None."""
        if not self._records_phase3() or self._manifest is None:
            return
        summary = self._last_summary
        trials = water_ul = before_restart_ul = probe = None
        try:
            trials = summary.cued.completed
        except Exception:
            pass
        try:
            water = summary.estimated_water or {}
            water_ul = water.get("ul")
            before_restart_ul = (water.get("earlier_runs") or {}).get("ul")
        except Exception:
            pass
        used = task_summary.phase3_settings(self._session_dir, current=True)
        if used is not None:
            probe = used["sequence"]["probe_blocks"]["enabled"]
        self._earlier_sessions.append(session_start.EarlierSession(
            session_id=self._session_id, animal=self._manifest.animal or "",
            date=self._session_date or "", trials=trials, water_ul=water_ul,
            probe_on=probe, before_restart_ul=before_restart_ul))

    def _load_notes_entries(self) -> list:
        """The session's note entries for the summary, folded from the on-disk
        JSONL record (docs/decisions/0074) so an edit/delete made in the popup and
        any notes that survived an unclean end are reflected. Falls back to the
        in-memory log if the file is missing/unreadable."""
        if self._notes_path and os.path.isfile(self._notes_path):
            try:
                with open(self._notes_path, "r", encoding="utf-8") as fh:
                    return session_notes.parse_jsonl(fh.read()).as_list()
            except OSError:
                pass
        return self._notelog.as_list()

    def _locomotor_snapshot(self):
        """The behavior panel's Phase 3 locomotor snapshot via the injected
        provider, or None if unavailable/erroring."""
        if self._behavior_summary is None:
            return None
        try:
            return self._behavior_summary()
        except Exception:
            return None

    def _atomic_write(self, path: str, text: str) -> None:
        """Write ``text`` to ``path`` atomically (temp file + os.replace), like the
        manifest writer, so a crash mid-write never leaves a half-written file. The
        temp file is flushed AND fsync'd before the rename (docs/decisions/0174) so
        the bytes are durably on disk, not merely un-torn in the OS write cache."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    # ------------------------------------------------------------- manifest I/O
    def _write_manifest(self) -> bool:
        """Atomically persist the manifest (temp file + os.replace), so a crash
        mid-session never leaves a half-written file. The temp file is flushed +
        fsync'd before the rename (docs/decisions/0174) so it is durably on disk."""
        if self._manifest is None or self._manifest_path is None:
            return False

        try:
            self._atomic_write(self._manifest_path, self._manifest.render())
        except OSError as exc:
            self._record_write_result("manifest", self._manifest_path, exc)
            return False
        self._record_write_result("manifest", self._manifest_path, None)
        return True
