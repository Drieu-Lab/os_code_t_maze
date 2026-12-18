"""fault_policy.py - what a session does when part of the rig fails (pure core).

Design section 9 (docs/decisions/0317). The caller describes the rig at one
moment in an :class:`Observations`; :meth:`SessionFaults.assess` lists the
faults, highest priority first, and the one action they add up to:

1. **A behavioural record is lost** (a file of what the rat did or what the
   rig did to it stops saving): halt task activity, block even manual
   rewards, mark the session incomplete. This LATCHES: training never
   resumes in this session, even if the file saves again; Stop and Start a
   new session (owner, 2026-12-17).
2. **The camera fails**: it is not open, or no frame arrived for
   :data:`STALL_S`. Pause now.
3. **The tracker fails**: frames arrive but no usable tracker result for
   :data:`STALL_S` (it crashes on every frame, has stopped, or has no
   matching empty-rig reference). A rat the tracker cannot find - climbing,
   in a hand, hidden - is still a usable "no rat found" answer and never
   pauses, however long it lasts. Pause now.
4. **Requested video is lost**: the writer is not saving or reports a
   failure. Pause now. Deliberate video-off is not a fault.
5. **Free space is urgent**: pause now and close the video segment.
6. **The operator switched tracking off**: the task cannot run, so pause
   (not a fault, but the training clock must not count it).
7. **Free space is critical**: pause at the next point between trials and
   close the segment.
8. **Free space is low**: warn.
9. **The head helper stopped** in a head-mode session: the task carries on
   with the body centre, as it already does whenever the head is hidden.
   Warn; never pause (owner, 2026-12-17).

Without an active task (Free Recording, or once the final interaction after
a limit has finished) nothing can pause: those faults only warn, and urgent
space still closes the video. A lost record still blocks manual rewards.

Pausing never resumes by itself: :meth:`SessionFaults.resume_blockers` says
what must clear before the operator may click Resume.

Every time is supplied by the caller (monotonic seconds); this module reads
no clock, camera, file or device. Stdlib only. Headless tests:
python -m unittest tests.test_fault_policy
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, List, Optional, Tuple

from tmaze.core import disk_space

ACTION_NONE = "none"
ACTION_WARN = "warn"
ACTION_PAUSE_BETWEEN_TRIALS = "pause_between_trials"
ACTION_PAUSE_NOW = "pause_now"
ACTION_HALT = "halt"
_ACTION_RANK = {ACTION_NONE: 0, ACTION_WARN: 1, ACTION_PAUSE_BETWEEN_TRIALS: 2,
                ACTION_PAUSE_NOW: 3, ACTION_HALT: 4}

RECORD_LOST = "record_lost"
CAMERA_FAILED = "camera_failed"
TRACKER_FAILED = "tracker_failed"
VIDEO_LOST = "video_lost"
SPACE_IMMEDIATE = "space_immediate"
TRACKING_OFF = "tracking_off"
SPACE_CRITICAL = "space_critical"
SPACE_LOW = "space_low"
HEAD_HELPER_STOPPED = "head_helper_stopped"
PRIORITY: Tuple[str, ...] = (RECORD_LOST, CAMERA_FAILED, TRACKER_FAILED,
                             VIDEO_LOST, SPACE_IMMEDIATE, TRACKING_OFF,
                             SPACE_CRITICAL, SPACE_LOW, HEAD_HELPER_STOPPED)

# Writers of the behavioural record, by runtime_errors source name. Session
# summary, manifest and animal state are written at Start or Stop, where their
# failure is handled; operator notes are kept in memory and folded into the
# summary. Video files are video, not the behavioural record.
RECORD_SOURCES: FrozenSet[str] = frozenset({
    "serial_file", "deliveries_file", "manual_pulse", "tracking_file",
    "phase3_trial_file", "phase3_excursion_file", "rules_log_file"})
VIDEO_SOURCES: FrozenSet[str] = frozenset({"video_file", "video_sidecar",
                                           "video_close"})

# Four times the longest normal gap between camera frames in 11 Cohort 1
# sessions (497 ms); docs/decisions/0317.
STALL_S = 2.0

# Tracker states that are not an answer about the rat (vision/tracker.py):
# without a matching empty-rig reference nothing can be found anywhere.
UNUSABLE_TRACK_STATES: FrozenSet[str] = frozenset({"NO_REFERENCE",
                                                   "REF_MISMATCH"})

_TEXT = {
    RECORD_LOST: "A behavioural record stopped saving ({detail}). Training has "
                 "ended for this session and manual rewards are blocked; the "
                 "session is incomplete. Stop, then Start a new session.",
    CAMERA_FAILED: "The camera stopped ({detail}). Training is paused.",
    TRACKER_FAILED: "The tracker is not giving answers ({detail}). Training "
                    "is paused.",
    VIDEO_LOST: "Requested video stopped saving ({detail}). Training is "
                "paused.",
    SPACE_IMMEDIATE: "The recordings drive is almost full. Training is paused "
                     "and video is closed.",
    TRACKING_OFF: "Tracking is switched off. Training is paused until it is "
                  "back on.",
    SPACE_CRITICAL: "The recordings drive is nearly full. Training pauses at "
                    "the next point between trials and video is closed.",
    SPACE_LOW: "The recordings drive is running low on space.",
    HEAD_HELPER_STOPPED: "The head tracker stopped; the task now uses the "
                         "body centre.",
}
_NO_TASK_TEXT = {
    CAMERA_FAILED: "The camera stopped ({detail}). The gap is recorded.",
    TRACKER_FAILED: "The tracker is not giving answers ({detail}). The gap is "
                    "recorded.",
    VIDEO_LOST: "Requested video stopped saving ({detail}). The gap is "
                "recorded.",
    SPACE_IMMEDIATE: "The recordings drive is almost full. Video is closed.",
    SPACE_CRITICAL: "The recordings drive is nearly full.",
}


def usable_track_state(state: Optional[str]) -> bool:
    """True when a tracker result answers "where is the rat?", including
    "not found" (ACQUIRING, COASTING, LOST). None is no result at all."""
    return state is not None and state not in UNUSABLE_TRACK_STATES


@dataclass(frozen=True)
class Observations:
    """The rig at one moment, as the session shell sees it.

    ``task_active``: a task may still act (False for Free Recording and once
    the final interaction after a limit has finished). ``last_frame_at`` /
    ``last_usable_track_at``: monotonic time of the newest camera frame and
    of the newest tracker result :func:`usable_track_state` accepts (None =
    none since Start, measured from ``started_at``). ``video_requested``:
    video is meant to be on now (False after deliberate video-off);
    ``video_saving``: its writer confirms it is saving;
    ``video_last_write_at``: monotonic time the writer last saved a frame or
    opened the segment (None = not reported). ``failed_sources``:
    runtime_errors sources currently failing. ``space_level``: a
    ``disk_space.LEVEL_*`` from :func:`disk_space.storage_level`."""
    now: float
    started_at: float
    task_active: bool = True
    camera_open: bool = True
    last_frame_at: Optional[float] = None
    tracking_on: bool = True
    last_usable_track_at: Optional[float] = None
    video_requested: bool = False
    video_saving: bool = True
    head_mode: bool = False
    head_helper_running: bool = True
    failed_sources: FrozenSet[str] = frozenset()
    space_level: str = disk_space.LEVEL_OK
    video_last_write_at: Optional[float] = None


@dataclass(frozen=True)
class Fault:
    kind: str
    action: str
    text: str


@dataclass(frozen=True)
class Assessment:
    """``faults`` in :data:`PRIORITY` order; ``action`` the strongest of
    theirs; ``pause_cause`` the kind behind a pause or halt, saved with the
    pause ("" otherwise); ``close_video`` when space requires closing the
    segment; ``manual_rewards_allowed`` False once a record is lost."""
    faults: Tuple[Fault, ...]
    action: str
    pause_cause: str
    halted: bool
    manual_rewards_allowed: bool
    close_video: bool

    def kinds(self) -> Tuple[str, ...]:
        return tuple(f.kind for f in self.faults)


def _age(now: float, last: Optional[float], started_at: float) -> float:
    return float(now) - float(started_at if last is None else last)


class SessionFaults:
    """One session's fault decisions. Create one per Start; it remembers only
    the latched loss of a behavioural record."""

    def __init__(self) -> None:
        self._halt: Optional[Fault] = None

    @property
    def halted(self) -> bool:
        return self._halt is not None

    def latch_record_loss(self, failed_sources) -> bool:
        """Latch a lost behavioural record as soon as it is seen, e.g. at the
        command boundary between two assessments, so no reward waits for the
        next poll. Returns whether the session is halted (ADR-0320)."""
        lost = sorted(set(failed_sources) & RECORD_SOURCES)
        if lost and self._halt is None:
            self._halt = Fault(RECORD_LOST, ACTION_HALT,
                               _TEXT[RECORD_LOST].format(detail=", ".join(lost)))
        return self.halted

    def assess(self, obs: Observations) -> Assessment:
        found = {}

        self.latch_record_loss(obs.failed_sources)
        if self._halt is not None:
            found[RECORD_LOST] = self._halt

        def add(kind: str, action: str, detail: str = "") -> None:
            if not obs.task_active and kind in _NO_TASK_TEXT:
                found[kind] = Fault(kind, ACTION_WARN,
                                    _NO_TASK_TEXT[kind].format(detail=detail))
            else:
                found[kind] = Fault(kind, action, _TEXT[kind].format(detail=detail))

        frame_age = _age(obs.now, obs.last_frame_at, obs.started_at)
        camera_ok = obs.camera_open and frame_age <= STALL_S
        if not obs.camera_open:
            add(CAMERA_FAILED, ACTION_PAUSE_NOW, "not open")
        elif not camera_ok:
            add(CAMERA_FAILED, ACTION_PAUSE_NOW, f"no frame for {frame_age:.1f} s")

        if camera_ok and obs.tracking_on:
            track_age = _age(obs.now, obs.last_usable_track_at, obs.started_at)
            if track_age > STALL_S:
                add(TRACKER_FAILED, ACTION_PAUSE_NOW,
                    f"no usable result for {track_age:.1f} s")
        if not obs.tracking_on and obs.task_active:
            add(TRACKING_OFF, ACTION_PAUSE_NOW)

        if obs.video_requested:
            failing = sorted(obs.failed_sources & VIDEO_SOURCES)
            # Frames keep arriving but the writer saves none: a stalled
            # encoder or disk, whose open file proves nothing.
            write_age = (_age(obs.now, obs.video_last_write_at, obs.started_at)
                         if obs.video_last_write_at is not None else 0.0)
            stalled = obs.video_saving and camera_ok and write_age > STALL_S
            if failing or not obs.video_saving or stalled:
                add(VIDEO_LOST, ACTION_PAUSE_NOW,
                    ", ".join(failing)
                    or (f"no frame saved for {write_age:.1f} s" if stalled
                        else "the writer is not saving"))

        if obs.space_level == disk_space.LEVEL_IMMEDIATE:
            add(SPACE_IMMEDIATE, ACTION_PAUSE_NOW)
        elif obs.space_level == disk_space.LEVEL_CRITICAL:
            add(SPACE_CRITICAL, ACTION_PAUSE_BETWEEN_TRIALS)
        elif obs.space_level == disk_space.LEVEL_LOW:
            add(SPACE_LOW, ACTION_WARN)

        if obs.head_mode and not obs.head_helper_running:
            add(HEAD_HELPER_STOPPED, ACTION_WARN)

        faults = tuple(found[k] for k in PRIORITY if k in found)
        action = max((f.action for f in faults), key=_ACTION_RANK.__getitem__,
                     default=ACTION_NONE)
        cause = ""
        if _ACTION_RANK[action] >= _ACTION_RANK[ACTION_PAUSE_BETWEEN_TRIALS]:
            cause = next(f.kind for f in faults if f.action == action)
        close_video = obs.video_requested and (
            obs.space_level == disk_space.LEVEL_IMMEDIATE
            or (obs.space_level == disk_space.LEVEL_CRITICAL and obs.task_active))
        return Assessment(faults=faults, action=action, pause_cause=cause,
                          halted=self.halted,
                          manual_rewards_allowed=not self.halted,
                          close_video=close_video)

    def resume_blockers(self, obs: Observations, *, limit_reached: bool,
                        new_segment_confirmed: bool) -> List[str]:
        """Plain reasons Resume is not allowed now; empty = it may be offered.

        Resume needs: no lost record in this session, no training limit
        reached, no fault that pauses, and, while video is requested, a new
        segment confirmed saving (design section 9)."""
        assessment = self.assess(obs)
        if assessment.halted:
            return [next(f.text for f in assessment.faults
                         if f.kind == RECORD_LOST)]
        reasons: List[str] = []
        if limit_reached:
            reasons.append("A training limit was reached; Resume cannot reopen "
                           "training. Stop when ready.")
        reasons += [f.text for f in assessment.faults
                    if _ACTION_RANK[f.action]
                    >= _ACTION_RANK[ACTION_PAUSE_BETWEEN_TRIALS]]
        if obs.video_requested and not new_segment_confirmed:
            reasons.append("Waiting for a new video segment to be confirmed "
                           "saving.")
        return reasons
