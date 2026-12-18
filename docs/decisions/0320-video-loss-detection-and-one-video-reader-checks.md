# ADR 0320: Catch lost records and stalled video sooner, and refuse ambiguous one-video folders

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/session/fault_policy.py`, `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/camera_view.py` (`health()` `last_write` / `frames_saved`, `stop_recording()`), `host/tmaze/core/session/recording_layout.py`, `host/tmaze/tools/bundle_audit.py`, `host/tmaze/tools/offline_track.py`, `host/tmaze/tools/sync_fit.py`, their tests
- **Supersedes / Superseded by:** — (extends ADR-0317 and ADR-0318; refines ADR-0314 item 4)

## Context

The combined Review D of WP-DC14b found four gaps in how the rig applies the
fault policy (ADR-0317/0318) and how readers find a session's single video
(ADR-0314):

1. A lost behavioural record only latched at the next 500 ms poll, so a
   manual reward pressed, or an automatic task command sent, in between was
   still allowed.
2. A video writer that stopped saving while the camera kept sending frames
   looked healthy, and a writer still closing when Stop gave up waiting was
   recorded as a clean `stop` end. The second round of the review found that
   a stalled writer which recovered by itself still let Resume through
   without a new segment, and that failed final writes or closes at Stop
   were still recorded as clean.
3. A failed start of segment 1 had its partial files overwritten by the
   next try; only segments 2 and later were kept as `.partialK`.
4. One-video tools took the bare-ID video even when the manifest did not
   confirm it, or when later segment files sat beside it with no manifest.

## Decision

- **A lost record latches at the moment it is asked about.** The task-command
  permission and the manual-reward check call
  `SessionFaults.latch_record_loss(failing writers)` themselves, so a record
  writer that failed since the last poll halts the session before the
  command or reward goes out. The poll uses the same latch.
- **A writer that saves nothing pauses.** `CameraView.health()` reports
  `last_write`, the time of the last frame the writer saved. While video is
  saving and the camera is delivering, no saved frame for more than
  `STALL_S` (2 s, the existing stall limit) is `VIDEO_LOST` ("no frame saved
  for N s"), which pauses now as before. A camera that delivers nothing stays
  a camera fault.
- **Video lost with its file still open ends the segment.** When the poll
  finds `VIDEO_LOST` (a stall, or a failed sidecar) while the segment's file
  is still open, the session ends it `lost`, closes it and notes why. A
  writer that later recovers by itself therefore cannot satisfy Resume.
- **A recovery segment counts once it has saved a frame.** `health()` also
  reports `frames_saved` for the current recording. After lost video,
  Resume waits until a `recovery` segment is saving and has saved at least
  one frame; an opened file alone is not footage.
- **A close that is not clean is not a clean end.** `stop_recording()`
  returns False when the writer is still closing after its wait (reported as
  `video_close`), or when frames still queued at stop, the encoder flush, or
  the closing of the video or sidecar failed (each reported as
  `video_file` / `video_sidecar`). The Camera tab then says "Recording
  incomplete". The session ends the segment `lost`, adds
  `"close_incomplete": true` to that manifest segment, notes it, and Stop's
  status says "VIDEO NOT CLOSED CLEANLY". `ended_by` keeps its three values,
  so older readers still accept the manifest. The audit reports
  `close_incomplete:N` as an **error**: the files may be incomplete.
- **Partial files of every failed segment are kept,** segment 1 included.
  For segment 1 the `_vNN` files of later segments are not moved, because
  they share its stem.
- **One-video readers refuse what the manifest does not confirm.**
  `single_video_in` returns a problem, and offline tracking and `sync_fit`
  refuse, when a manifest declares segments but none is listed while a bare
  video file exists; when there is no manifest but `_vNN` segment files are
  present; or when the manifest exists but cannot be read (no longer treated
  as an older bundle).

## Alternatives considered

- **Poll faster instead of latching on demand** — rejected: any interval
  leaves a window in which a reward is paid with no record of it.
- **A new `ended_by` value such as `close_timeout`** — rejected: readers
  from before this change reject unknown values, so a rollback could not
  read the session. A separate flag adds information without breaking them.
- **Count a stalled writer from the camera's frame counter** — rejected: the
  writer's own last successful write is the direct measure of what is saved.
- **Keep a stalled segment open and only remember the loss** — rejected: the
  segment would carry a hole the manifest does not show, and the operator
  could not start the recovery segment Resume waits for while it stays open.

## Consequences

- A camera that keeps grabbing while the disk or encoder stops now pauses the
  task within about 2.5 s instead of running unfilmed.
- Folders may show `close_incomplete` segments; the audit makes them an error
  so someone checks the files before analysis.
- Old folders with a stray bare video beside an empty declared segment list,
  or loose `_vNN` files without a manifest, are now refused by the one-video
  tools rather than read; they need the operator to say which file is right.
- The physical checks (a full drive mid-recording, a frozen writer) remain
  part of Review D / Gate 4-I on the rig.

## Evidence / links

- Review D (WP-DC14b checkpoint) findings D-01 to D-04, and D-05 / D-06
  from its second round. ADR-0314, ADR-0317, ADR-0318.
- Tests: `host/tests/test_fault_policy.py`, `host/tests/test_session_faults.py`,
  `host/tests/test_camera_view_recording.py`,
  `host/tests/test_recording_layout.py`.
