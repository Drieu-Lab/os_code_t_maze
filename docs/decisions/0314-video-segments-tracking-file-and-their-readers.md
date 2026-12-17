# ADR 0314: Define video segments and the tracking file, and teach the readers first

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu (WP-DC12a)
- **Affects:** `host/tmaze/core/session/recording_layout.py` (new),
  `core/session/bundle_audit.py`, `core/session/bundle_audit_inputs.py`,
  `core/session/session_registry.py`, `core/offline_track.py`,
  `tools/offline_track.py`, `tools/sync_fit.py`, `tools/dlc_offline.py`,
  `tools/dlc_pick_frames.py`, `tools/head_point_eval.py`,
  `tools/head_point_dataset.py`, `ui/offline_workbench.py`,
  `ui/session_controller.py` (one constant), `examples/load_bundle_minimal.py|.m`
- **Supersedes / Superseded by:** — (extends ADR-0297 for readers)

## Context

The design ([system design](../system-design.md) §§2, 4, 8) says video covers
zero or more parts of a session: five trials before video, forty filmed and
three afterwards are 48 trials in **one** session. Tracking must continue while
video is off. Deliberately turning video off is coverage; losing requested
video is a fault, and the record must tell them apart.

Until now every saved session had exactly one `video/<id>.mp4` and one frame
file (`video/<id>.csv`, the sidecar), and the tracker's positions were saved
only as sidecar columns of saved frames. Every offline reader assumed that one
file was the whole session: the bundle audit, `sync_fit`, offline tracking,
DLC offline, frame picking, the head-point tools, the workbench and the
`examples/` loaders. Once DC13 adds a Record video control and DC14 a recovered
segment, such a tool would silently treat the first stretch as the session.
The companion plan therefore settles the format and readers (DC12a) before the
writer records a tracking timeline (DC12b) and before any toggle (DC13).

Separately, the WP-DC06b review (follow-up DC06b-FAILED-READERS) found that a
failed Start whose `START_FAILED.txt` could not be removed audited as OK, and
offline tracking picked up both it and the healthy retry (and would have
written its output into the preserved folder).

## Decision

1. **One reader of the layout**, `core/session/recording_layout.py`, used by
   the audit and every offline tool:
   - From **format 12** the manifest holds a `video` block:
     `{"requested": bool, "segments": [{n, video, sidecar, camera_stats,
     dlc_head, start, end, started_by, ended_by}]}`. `started_by` is `start`,
     `operator` or `recovery`; `ended_by` is `stop`, `operator`, `lost`, or
     null when nothing recorded why (an unclean end). Segment paths are
     relative to the bundle; anything else makes the block unreadable.
   - **Naming:** segment 1 keeps the single-file names (`video/<id>.mp4`,
     `<id>.csv`, `<id>_camera_stats.json`, ...); segment *N* > 1 is
     `<id>_vNN.*`. A session filmed throughout is therefore byte-for-byte the
     layout every tool already reads, and nothing is ever renamed.
   - **Tracking file:** `tracking/<id>_tracking.csv` (manifest stream
     `tracking`), `# key: value` header lines, then the columns
     `host_unix_s, cam_block_id, cam_block_id_unwrapped, cam_timestamp,
     video_segment, video_frame_idx` followed by the sidecar's `track_*`,
     `head_*` and `task_*` columns; one row per tracker result, with the
     segment and frame filled only while a segment was saving.
   - A manifest **without** the block is an older bundle: one segment from
     `streams.camera_video` / `camera_sidecar`, no tracking file.
2. **Audit.** An older bundle is checked exactly as before. For format 12:
   per-segment missing files, saved frames vs sidecar rows and lost frames;
   each coverage gap longer than the existing 5 s slack with its interval and
   reason - a deliberate gap (`operator`) is a **note**, `lost`, unknown or a
   late first segment is a **warning**; requested video with no segment is an
   **error**, video off for the whole session a note; a segment with no
   recorded end is a warning; the tracking file must be listed and non-empty,
   and every tracking gap of more than 5 s (`TRACKING_GAP_S`, the same slack;
   the tracker runs at the camera's ~30 fps, so a 5 s hole is a stopped
   camera or tracker) is a warning.
3. **Failed Starts (DC06b-FAILED-READERS).** `START_FAILED.txt` or
   `UNPUBLISHED.json` makes the audit report an **error**
   (`files:start_not_confirmed`). Offline tracking leaves such folders out of
   `--root` discovery and refuses them when named explicitly, so the
   preserved folder is never written to; `sync_fit` refuses them too. The
   registry check moved to the same helper (`START_FAILED` stays importable
   from `session_registry`).
4. **One-video tools refuse, never guess.** Offline tracking, `sync_fit`, DLC
   offline, frame picking, the head-point tools and the workbench ask
   `single_video_in` / `offline_track.video_problem` and report "the session
   has N video segments; this tool handles one video only" (DLC offline lists
   such sessions as skipped). Real multi-segment support is FW-0117. The
   examples list the segments and warn that the sidecar is segment 1 only.
5. **Readers before writers.** DC12a changes no writer: the rig still writes
   format 11 with one video. The `bundle_format.py` documentation, the bump to
   `FORMAT_VERSION = 12` and the golden fixture change in DC12b together with
   the writer, so no bundle claims format 12 without holding it. The analysis
   repo's readers refuse a newer format than they know, which is the guard
   against an un-updated reader treating segment 1 as the session.

## Alternatives considered

- **Number every segment, including the first** (`<id>_v01.mp4`) - rejected:
  either every session changes name (breaking every existing reader for the
  default case) or segment 1 must be renamed when segment 2 starts, a write to
  a closed recording mid-session.
- **Implement multi-segment fitting / tracking / DLC now** - rejected for this
  child: behaviour alignment does not need it (the tracking file and the
  serial capture share host time), the default session stays one segment, and
  each tool needs its own design. Deferred as FW-0117 with an explicit refusal
  until then.
- **Bump `FORMAT_VERSION` in DC12a** - rejected: format 12 would be written
  by a rig that does not yet write the block or the tracking file.
- **Let offline tracking run on a named failed Start** - rejected: its default
  output folder is inside the preserved evidence.

## Consequences

- Nothing changes on the rig or for the next session; existing recordings
  audit exactly as before (the 48 scratch recordings gave identical results
  with the committed and the new code).
- DC12b must write the `video` block, the tracking file, the
  `bundle_format.py` documentation and `FORMAT_VERSION = 12` together, and
  reopen a relocated recording with these readers. DC13 / DC14 create
  segments 2+ through the same naming and reasons.
- A segmented session cannot be clock-fitted, re-tracked or DLC-processed
  until FW-0117; the tools say so.
- Revisit the 5 s tracking-gap threshold if DC14a's measurements show
  shorter outages matter.

## Evidence / links

- `host/tests/test_recording_layout.py`: older, absent, interrupted, unknown-end
  and multi-segment layouts in the audit and loader; locked marker, moved
  manifest, healthy retry and historical unmarked folders; each one-video tool
  and the Python example.
- Companion plan §4 Stage 5 (WP-DC12); master follow-up DC06b-FAILED-READERS;
  ADR-0297 (failed-Start markers), ADR-0249 (relative stream paths).
