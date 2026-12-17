# ADR 0315: Write the session tracking file and the video segment history

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu (WP-DC12b)
- **Affects:** `host/tmaze/core/session/tracking_log.py` (new),
  `ui/camera_view.py` (grab, track and encode threads; `start_tracking_log`,
  `stop_tracking_log`, `start_recording(segment=)`, `tracking_header`),
  `ui/session_controller.py` (Start, Stop, failed Start, path polling),
  `core/session/session_log.py` (manifest schema 7, `video`),
  `core/session/recording_layout.py` (`new_segment`, `end_segment`),
  `core/phase3/bundle_format.py` (`FORMAT_VERSION` 12, `files.tracking`,
  `tracking_columns`, `video_segments`), `core/session/bundle_audit.py` /
  `bundle_audit_inputs.py` (tracking off at Start), `core/runtime_errors.py`
  (`tracking_file`), the golden fixture's `format.json`
- **Supersedes / Superseded by:** — (the writer half of ADR-0314)

## Context

ADR-0314 defined the format-12 layout and taught every reader first: a manifest
`video` block listing the saved video segments with why each started and ended,
and `tracking/<id>_tracking.csv` holding every tracker result, video or not
([system design](../system-design.md) §§2, 4, R8). Until this change the rig
saved positions only as sidecar columns of saved video frames: if the video
writer fell behind, dropped a frame or stopped, the positions of those moments
were not in the bundle at all, although the tracker had computed them and the
task had acted on them.

Three threads touch a frame: the camera grab thread, the track worker (which
takes only the newest frame and may skip some) and the video encoder (which
writes queued frames later and may drop a frame when its queue is full, or stop
on a write failure). Any link between a tracker result and a video frame must
survive that timing without ever pointing at the wrong frame, recording or
session (the NEEDED item the owner approved for this row).

## Decision

1. **The camera writes the tracking file**, from Start to Stop, from its own
   writer thread (`core/session/tracking_log.TrackingFile`): disk latency never
   reaches the tracker, and the file is flushed to disk at least once a second
   like the sidecar (ADR-0174). Header lines: `session_id`, `animal`,
   `t0_wall`, `t0_mono`, `block_id_anchor` and `tracking_on_at_start`
   (`yes`/`no`). Columns: `TRACKING_COLUMNS` then the sidecar's tracker, head
   and task columns, without `track_src_block_id` (each row is the tracked frame
   itself). A failed `process()` writes no row, so a broken tracker shows as a
   gap rather than blank positions.
2. **One row per tracker result, in grab order.** The grab thread notes each
   frame (wall time at grab, a never-restarting frame count, and the recording
   it was queued for); the track worker adds its result to that note; the
   encoder reports each frame it wrote and each recording it closed
   (`TrackingTimeline`).
3. **A link is written only when confirmed.** `video_segment` /
   `video_frame_idx` are filled only when the encoder confirms it wrote that
   same frame (same grab time and camera BlockID) for that same recording
   (a token per `start_recording`). A frame the queue refused, a frame thrown
   away, a recording that closed or failed, a manual Record-button recording,
   or two frames that look identical: blank. A row waits at most
   `LINK_WAIT_S = 2.0` s for the encoder, so a stuck video writer never holds
   tracking back; rows never overtake a waiting row.
4. **One frame numbering.** `cam_block_id_unwrapped` counts from the newest
   frame's BlockID when the tracking file opens; Start opens the tracking file
   before the video, and segment 1's sidecar and DLC head file take the same
   anchor, so a row joins its sidecar row on that column (as well as on
   `host_unix_s`).
5. **The tracking file is required at Start**, like the video (ADR-0297): if it
   cannot be created, Start fails before the video opens and the folder is kept
   as a failed Start. A write error later is reported once under the new
   runtime-error source `tracking_file` and the file stops growing; Stop
   reports a writer that did not finish closing.
6. **The segment history.** Once the video is confirmed, the manifest (schema
   7) gains `video: {requested: true, segments: [segment 1]}` with
   `started_by: start`; its `camera_stats` / `dlc_head` are filled when those
   files appear. A video that stops while the session runs is ended `lost` at
   the next path poll; at Stop a still-saving segment is ended `stop`, one that
   was no longer saving `lost`. Only the first end counts. The older
   `streams.camera_*` keys are still written, so tools that read them keep
   working. No video toggle (DC13) or recovery (DC14) yet: every session has
   exactly one segment.
7. **Format 12.** `FORMAT_VERSION = 12`; `format.json` documents
   `files.tracking`, `tracking_columns` (kept equal to the writer by a test) and
   `video_segments`.
8. **Audit: tracking off at Start.** Tracking is the operator's switch and
   defaults off. An empty tracking file whose header says
   `tracking_on_at_start: no` is a **note**, as is the gap before the first row
   in that case; any other empty file is still an error and other gaps are
   warnings (ADR-0314).

## Alternatives considered

- **Write rows from the track worker directly** - rejected: a slow disk would
  slow tracking and therefore the task's decisions.
- **Link by matching grab time alone** - rejected: two frames with one clock
  reading, or a leftover frame written into a later recording, would be linked
  wrongly. Grab time plus BlockID plus the recording token cannot be.
- **Wait for the encoder indefinitely** - rejected: a stuck writer would hold
  tracking back and lose it at a crash.
- **Put the video block and a tracking file in the golden fixture** - rejected
  for now: the fixture is deliberately a Cohort 1 (schema 4) manifest that
  proves readers handle missing keys, and a format-12 block in a schema-4
  manifest would be incoherent. Only its `format.json` changes; the format-12
  layout is exercised by a written-then-relocated session in
  `test_session_day.py`.
- **Number every frame from the video's anchor** - rejected: tracking starts
  before video and continues after it, so the tracking file owns the anchor and
  segment 1 shares it.

## Consequences

- The next session writes `tracking/<id>_tracking.csv` and a `video` block; an
  operator sees nothing new unless the tracking file cannot be created (Start
  fails, like a video that will not open) or a write fails (red badge,
  `tracking_file`).
- With tracking off (the default) the file holds only the header, and the
  audit notes it.
- The analysis repo must accept format 12 (its readers refuse a newer format)
  before it can read new bundles; the fixture's `format.json` is the cue.
- A frame dropped at the very start of a recording (the encoder can discard the
  first queued frame before it opens the file) shows as one blank link, never a
  wrong one.
- DC13 / DC14 add segments 2+ through `new_segment` / `end_segment` and the
  same tokens; nothing in the tracking file changes.

## Evidence / links

- `host/tests/test_tracking_log.py`: ordering, links before/after the result,
  another recording's save, closed and stuck recordings, duplicate frames,
  finish, write failure.
- `host/tests/test_camera_view_tracking_log.py`: the real grab, track and encode
  threads with a fake camera: tracking before, during and after video, a
  refused queue entry left blank, linked rows join the sidecar, a manual
  recording never linked, tracking off at Start.
- `host/tests/test_session_day.py::test_tracking_continues_after_the_video_is_lost`
  (fails on the code before this change: no tracking file is opened), the
  failed-Start tests, and `test_session_rules_wiring` (segment `stop`).
- ADR-0314 (layout and readers), ADR-0297 (required files at Start), ADR-0252
  (shared BlockID anchor), ADR-0174 (flush once a second), ADR-0040 (track
  worker).
