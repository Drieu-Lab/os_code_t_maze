# ADR 0317: Rank rig faults and set storage thresholds from measured recording rates

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/session/fault_policy.py` (new), `host/tmaze/core/disk_space.py`, `host/tests/test_fault_policy.py` (new), `host/tests/test_disk_space.py`
- **Supersedes / Superseded by:** — (extends ADR-0151 and ADR-0255; ADR-0301 Pause keeps its meaning)

## Context

Design section 9 says what a session does when part of the rig fails: a lost
behavioural record takes priority, halts training and blocks even manual
rewards; a failed camera or required tracker pauses; a working tracker that
cannot see the rat never pauses; unexpected loss of requested video pauses;
low space warns, then pauses between trials, then pauses at once. Until now
the rig only reported each failure (red badge and session note, ADR-0255) and
carried on, and the only storage rule was a 40 GB display warning (ADR-0151)
with no measurement behind it.

WP-DC14a decides these rules as plain functions, without connecting them.
WP-DC14b applies them to the camera, writers, Start checks, messages and
Resume. The companion plan asks for thresholds justified by measurements, so
the following were measured on 2026-12-17 (read-only; owner permission for
the live recordings):

- **H.264 rate with a rat on the maze:** 11 Cohort 1 sessions, 1.8-86 min, all
  CRF 18, 1280x1024, 24.96 fps: **14.3-15.1 GB per hour** (decimal GB). Two
  empty-maze dry runs in the scratch folder: 12.7-14.4 GB/h.
- **Lossless FFV1:** no rig recording at 25 fps; ADR-0013's bench, ~70 MB/s at
  ~42 fps (~252 GB/h).
- **Everything else in a bundle** (serial, trial, tracking and head files,
  background image): 19 MB for a 41.5-min session (~0.03 GB/h).
- **Gaps between camera frames:** median 40 ms; the longest in the 11 sessions
  (~400,000 frames) was **497 ms**, with up to hundreds of gaps over 200 ms per
  session and none over 1 s.
- **Tracker state while the rat is out of view:** the tracker reports
  `ACQUIRING` (up to 30% of an 86-min session, 42% of a short one) and almost
  never `LOST`. Climbing the wall or being held is a valid "not found".
- **Head point:** 23 of 24 December sessions ran with the DeepLabCut head point
  driving the task. Even with the head helper healthy, the task used the body
  centre for 8-52% of frames, in stretches of up to 136 s.

## Decision

**Fault priority** (`fault_policy.PRIORITY`, highest first) and actions:

| Fault | Recognised by | With a task | Without a task |
|---|---|---|---|
| `record_lost` | a behavioural writer fails (`RECORD_SOURCES`) | halt, block manual rewards, latched | same |
| `camera_failed` | camera not open, or no frame for `STALL_S` = 2 s | pause now | warn, gap recorded |
| `tracker_failed` | frames arrive but no usable tracker result for 2 s | pause now | warn, gap recorded |
| `video_lost` | requested video not saving, or a video writer fails | pause now | warn, gap recorded |
| `space_immediate` | below 2 min of recording + reserve | pause now, close video | warn, close video |
| `tracking_off` | operator switched tracking off | pause now | nothing |
| `space_critical` | below 10 min of recording + reserve | pause between trials, close video | warn |
| `space_low` | at/below the operator's warning or the rest of the session | warn | warn |
| `head_helper_stopped` | head-mode session, helper not running | warn | warn |

"Without a task" is Free Recording, or the time after a limit once the final
interaction has finished: nothing can pause then. The kind that causes a
pause is saved as the pause's cause (`TrainingClock.pause(cause=...)`).

- **A lost behavioural record ends training for the session** (owner,
  2026-12-17). It latches: even if the file saves again, Resume stays refused
  with "Stop, then Start a new session". Behavioural writers are the serial
  log, the delivery ledger, manual pulses, the tracking file, the Phase 3 trial
  and excursion files and the Rules log (`serial_file`, `deliveries_file`,
  `manual_pulse`, `tracking_file`, `phase3_trial_file`,
  `phase3_excursion_file`, `rules_log_file`; DC14b reports the first two under
  these names). Not included: summary, manifest and animal state, which are
  written at Start or Stop where their failure is already handled; operator
  notes, which stay in memory and fold into the summary.
- **"Tracker failed" means no usable answer**, not "no rat found". A result
  counts as usable unless it is missing (the tracker raised) or its state is
  `NO_REFERENCE` / `REF_MISMATCH` (no empty-rig reference matching the
  picture, so nothing can be found anywhere). A rat out of view, for any
  duration, never pauses (owner, 2026-12-17). Stale references or a lock on a
  hand still give usable answers; that is tracking quality, not a fault.
- **2 s stall** for camera frames and tracker answers: four times the longest
  normal gap (497 ms). The pause may be dated up to 2 s after the last frame;
  the record keeps the frame times, so the true gap stays visible.
- **The head helper stopping only warns** (owner, 2026-12-17): the task carries
  on with the body centre, which it already does for 8-52% of frames. DC14b
  records when it stopped and flags it in the summary.
- **Tracking switched off during a task pauses** with cause `tracking_off`
  (owner, 2026-12-17): the task cannot act, so the training clock must not
  count that time. It may resume once tracking is on.
- **Resume** (`SessionFaults.resume_blockers`) needs no lost record, no limit
  reached, no fault that pauses, and, while video is requested, a new segment
  confirmed saving. Warnings never block it. Nothing resumes automatically.

**Storage** (`disk_space`):

- Space a session needs = (video rate + 0.1 GB/h) x **1.5** x minutes + **2 GB**
  closing reserve. Video rates: H.264 **15.1 GB/h** (the largest measured),
  FFV1 **252 GB/h** (bench at 42 fps, kept although the rig runs at 25 fps); an
  unknown codec is assumed lossless. 0.1 GB/h is about 3x the measured
  non-video rate; 2 GB is about 100x a measured bundle's non-video content
  and covers finishing the video file.
- **Start** (`start_space_check`) refuses when free space is below the need
  for the session's time limit, or **90 min** when it has none (owner,
  2026-12-17; 1.5x the longest current limit), and when the drive cannot be
  measured. Examples with H.264: 60 min needs 24.8 GB, 90 min 36.2 GB.
- **During a session** (`storage_level`): urgent below 2 min of recording plus
  reserve (2.76 GB with H.264), critical below 10 min (5.8 GB), low at or below
  the operator's warning (40 GB default, ADR-0151) or below what the remaining
  time limit needs. With video off the critical and urgent levels sit just
  above the 2 GB reserve. A drive that cannot be measured mid-session is only
  low: a write that actually fails is caught as a lost record or lost video.

## Alternatives considered

- **Resume after a lost record once the file saves again** — rejected by the
  owner. The file would have trials before and after the gap but none during
  it, while the rig keeps counting toward limits and water; summary, registry
  and checker would disagree with the file (case R6). One successful write
  does not show the cause is gone. Stop and a new Start cost about a minute
  and give a complete record; the day's water adds both sessions. The new
  session has its own limits, so the operator judges how much more training
  to give.
- **Pause when the head point is missing** — rejected: it is missing 8-52% of
  frames in healthy sessions and every session would pause. Pausing when the
  helper process stops was offered and declined by the owner.
- **1 s stall** — rejected: only twice the worst normal gap. **5 s** — a longer
  unobserved stretch before pausing with no measured benefit.
- **Fixed GB thresholds** — rejected: the right number depends on codec and
  session length; lossless needs about 17x the H.264 space.
- **Refuse Start when the remaining space is merely below the operator's
  warning** — kept as a warning: the warning is a display preference, not a
  measured need.

## Consequences

- Nothing changes on the rig yet: the functions are not called until DC14b.
  The next session runs as before.
- DC14b must supply `last_frame_at`, `last_usable_track_at` (with
  `usable_track_state`), video-saving confirmation, head-helper status, the
  failing writer names (including the new `serial_file` / `deliveries_file`),
  the space level, whether a task is active and whether a new segment is
  confirmed; save `pause_cause` with each pause; and show the messages.
  The stale `_last_trip` on camera loss (DC07b), the tracking-file writer's
  narrow exception catch (DC12b) and recording tracking switched off
  mid-session (DC13) are wiring for DC14b.
- Other runtime sources (cue and reward sends, `vision_actuation`,
  `task_position`, `dlc_head_file`) keep the badge and notes of ADR-0255 and
  do not pause; reward sends are judged by DC09b's delivery evidence.
- Revisit the H.264 rate if the camera settings, frame rate or CRF change,
  and measure FFV1 at 25 fps before anyone records lossless sessions.
- Physical checks (a pulled camera cable, a real full disk) stay with Review D
  and Gate 4-I; a simulation does not prove camera readiness.

## Evidence / links

- Design section 9; companion plan Stage 5, WP-DC14a.
- Measurements: live `phase3_recordings` sessions 601_20261211_141756 to
  602_20261120_130329 (sizes, video sidecar timestamps, tracker `state` and
  `task_src` columns, read-only); scratch dry runs 000_20261205_000222 and
  000_20261205_143607.
- ADR-0013 (lossless bench), ADR-0151 (40 GB display warning), ADR-0197 (H.264
  default), ADR-0230 (head point for the task), ADR-0255 (runtime error
  reports), ADR-0300/0301 (training clock and Pause), ADR-0315 (tracking file).
- Tests: `host/tests/test_fault_policy.py`, `host/tests/test_disk_space.py`.
