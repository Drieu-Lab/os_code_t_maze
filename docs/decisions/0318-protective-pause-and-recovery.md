# ADR 0318: Apply the fault policy: protective pause, recovery and partial-video keeping

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/camera_view.py` (`health()`), `host/tmaze/ui/phase3_controller.py`, `host/tmaze/ui/rules_view.py`, `host/tmaze/ui/experiment_control.py`, `host/tmaze/core/session/task_interface.py`, `host/tmaze/core/session/tracking_log.py`, `host/tests/test_session_faults.py` (new)
- **Supersedes / Superseded by:** — (applies ADR-0317; changes one consequence of ADR-0316: partial video files are now kept)

## Context
ADR-0317 decided what each fault means (priority, pause, halt, Resume rules,
space thresholds) as plain functions. WP-DC14b connects them to the real rig:
camera, tracker, writers, drive, the Start checks and the Resume button.

## Decision
- **One check twice a second.** The Session panel's existing 500 ms poll asks
  `fault_policy.SessionFaults.assess` about the rig: camera health
  (`CameraView.health()`: camera open, newest good frame, tracking on, newest
  usable tracker answer, codec, head-point helper), failing record writers,
  video saving, and the space level. Free space is measured at most every 5 s
  and the plan's time limit gives the minutes still needed.
- **Pause, never resume.** A pausing fault pauses the task with the fault as the
  pause's cause: the training clock and (Phase 3) the interrupted attempt carry
  it (`fault`, not `operator`). "Between trials" waits for the task to be
  at a safe point (`at_safe_point()`: no cue sounding, no trip being scored).
  A lost behavioural record halts: the pause is applied in either task, manual
  reward presses are refused and the automatic task commands are closed. It
  latches until Stop. Nothing resumes by itself, and a second fault after Resume
  pauses again.
- **Rules Shaping after its limit still pauses on a fault**, because it can still
  pay the last reward's lick top-ups (a fault takes priority over that final
  interaction, design §3). Phase 3 after its limit only warns: nothing is left
  to pause. A lost record halts in both.
- **Resume asks first.** The Pause button (`SessionControlView.toggle_pause`)
  refuses Resume and shows why while any pausing fault remains, a record was
  lost, the limit has ended, or video was lost and no new segment is saving.
- **Lost video is recovered by a new segment.** Ending a segment as "lost" is
  remembered; ticking Record video starts a segment recorded as started by
  `recovery`, which is what Resume waits for. Unticking Record video on purpose
  is not a fault.
- **Partial video files are kept.** A failed start of segment n leaves files
  under its name. Before the next try they are renamed to `<name>.partialK`
  (K = 1, 2, ...), never overwritten, and noted in the session notes. If one
  cannot be moved the try fails.
- **Space.** Critical space pauses between trials; urgent space pauses at once;
  both close the video (ended as "lost") once the task is paused or none is
  running. Start refuses a saved session the drive cannot hold, before any
  question or file (`start_space_check`).
- **Tracking.** Tracking switched on or off is noted. A session started with
  tracking off pauses straight away (cause `tracking_off`; the clock is not
  counting) until tracking is on and the operator presses Resume.
- **Notes.** Each fault's start and end is a session note
  (`auto:rig_error`); the tracking file writer now reports any failure, not
  only file errors.
- **Fault memory is per session.** It is created at Start and does not carry to
  the next animal or an app restart.

## Alternatives considered
- **Resume automatically when a fault clears** — rejected (ADR-0317, design §9).
- **Overwrite or delete the partial file of a failed segment** — rejected by the
  owner: it is evidence of what the camera did and may hold usable frames.
- **A separate fault timer thread** — rejected: the 500 ms poll already runs on
  the Tk thread beside every other session check, and the stall limits are 2 s.

## Consequences
- The rig can now pause by itself. The first real session after this change
  needs the physical checks (pulled camera cable, a nearly full drive) in
  Review D / Gate 4-I; the tests here simulate them.
- Folders can hold `*.partialK` files in `video/`; readers of segments ignore
  them (they match no segment stem).
- Deferred: a structured `faults` block in the manifest (FW-0118). Until then
  the notes carry the history.

## Evidence / links
- Design section 9, companion plan WP-DC14b. ADR-0301, ADR-0303, ADR-0314,
  ADR-0316, ADR-0317.
- Tests: `host/tests/test_session_faults.py`, `host/tests/test_session_task_methods.py`.
