# ADR 0252: List every bundle file in format.json (format 8), and write an anchored unwrapped frame counter into the video sidecar

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/phase3/bundle_format.py` (`FORMAT_VERSION` 8,
  `files`, `sidecar_columns`, `cam_block_id`, `head_dir_deg`, `excursions`,
  `RULES_LOG_COLUMNS`), `host/tmaze/core/camera_health.py`
  (`BlockIdUnwrapper(anchor)`), `host/tmaze/ui/camera_view.py`
  (`SIDECAR_UNWRAPPED_COLUMN`, `sidecar_header`, `block_id_anchor`),
  `host/tmaze/core/dlc_head.py` (`header_lines`), `host/tmaze/io/dlc_head_client.py`
  (`start_recording(anchor_block_id=)`), `host/tmaze/ui/rules_view.py`,
  `host/tmaze/tools/dlc_pick_frames.py`, `examples/load_bundle_minimal.py` / `.m`,
  `host/tools/make_golden_bundle.py` + the golden fixture,
  `docs/bundle-data-dictionary.md`
- **Supersedes / Superseded by:** Partly supersedes ADR-0250 (both files now
  count from a shared anchor instead of each from its own first row; readers no
  longer unwrap a format-8 sidecar themselves)

## Context

`config/format.json` is how a bundle describes itself to a reader who doesn't
have the rig code (ADR-0142). Up to format 7 it described the trial file, the
`sync/` files and the sidecar's head and task columns, but not the other files:
not the excursions file (whose `proto` and `scored` / `uncued` / `denied`
labels changed in ADR-0239), the serial capture, the DLC head file, the Rules
event log, the summary and notes, or the sidecar's first twenty columns. It
also did not say that `cam_block_id` restarts after 65535 (ADR-0241) or which
way `head_dir_deg` turns. The handover review (`[A-17]`, `[B-12]`) asked for
all of it, now that the separate analysis repo no longer keeps a mirror of the
format and the new experimenter will write their own readers.

ADR-0250 put `cam_block_id_unwrapped` in the DLC head file, counted from the
file's first row, and left the video sidecar to be unwrapped by each reader.
Two problems remained:

- Every reader had to carry its own unwrapping code for the sidecar.
- The two files start counting from different rows. The DLC file opens a few
  frames before the sidecar's first frame, so when a restart falls in between,
  the two counts differ by a whole cycle and nothing joins (a few chances in
  65,535 per session).

## Decision

- **Format 8.** `format_manifest()` gains:
  - `files`: every manifest stream key (`phase3_task`, `serial_full`,
    `camera_sidecar`, `dlc_head`, `rules_task`, `summary_json`, the `sync_*`
    keys and the rest) with its path pattern, a one-line description and its
    columns (inline, or the name of the block that has them).
    `camera_codec` is listed too, marked as not a file.
  - `sidecar_columns`: the sidecar's whole column row, in order, with meanings.
  - `cam_block_id`: first id 1, cycle 65535, the shortest-step rule, the
    unwrapped column's name and the anchor header.
  - `head_dir_deg`: neck to head centre, 0 = image right, 90 = image down,
    range (-180, 180].
  - `excursions`: `proto` (2), columns, type labels and the
    `scored` / `uncued` / `denied` outcome labels.
- **Anchored unwrapped column in the sidecar.** At Start the camera takes the
  newest grabbed frame's `cam_block_id` as the **anchor**, writes it to the
  sidecar header (`block_id_anchor`) and hands it to the DLC client, which
  writes the same header line. Both files run `BlockIdUnwrapper(anchor)`, so
  the same frame gets the same unwrapped value in both. The sidecar's new
  `cam_block_id_unwrapped` column goes **last**, after the task columns.
- **One source for each column list where the code layers allow it.** The Rules
  event log writes its column row from `bundle_format.RULES_LOG_COLUMNS`. The
  sidecar's columns are assembled in UI and vision code, which a pure core may
  not import, so `bundle_format` lists them by hand and `test_bundle_format`
  checks the list equals `camera_view.sidecar_header()`. Another test parses
  the session controller and `sync_fit` for every stream key they set, and
  fails if one is missing from `files`.
- Readers (`dlc_pick_frames`, both examples) join on the two written columns
  when both files have them, and otherwise do what they did before.

## Alternatives considered

- **Leave the sidecar alone and keep unwrapping it in readers** (no format
  change). Keeps the rare whole-cycle mismatch and the copies of the unwrap
  code; the owner chose to add the column now.
- **Put the new column right after `cam_block_id`**, as ADR-0250 did in the
  DLC file. Moves twenty columns one place right in a file that MATLAB scripts
  may read by position; last is safe.
- **Anchor on the first frame the encoder writes** (the sidecar's first row).
  The DLC file opens before that frame is known, so the anchor would have to
  be passed after the fact; the newest grabbed frame at Start is known to both
  at once and is at most a few frames earlier.
- **Move the sidecar and tracker column lists into a core module** so
  `bundle_format` can import them. A larger move across the camera and
  tracker code for little gain; the equality test catches drift.

## Consequences

- A format-8 bundle can be read from `format.json` alone: which files exist,
  what their columns mean, how the frame counter wraps and which way the head
  angle turns.
- Sidecars gain one column and one header line. Readers using column names are
  unaffected; older bundles keep working, because readers fall back to
  unwrapping when the column is absent.
- With the anchor, the whole-cycle mismatch of ADR-0250 is gone for new
  sessions. A recording started before the first frame arrived has no anchor
  (blank header); then each file counts from its own first row, as before.
- The shortest-step rule needs the anchor to be within half a cycle (about 22
  minutes) of the first row; it is a few frames.
- A new file type or stream key now fails `test_bundle_format` until it is
  added to `files`; a new sidecar column fails it until it is added to
  `sidecar_columns`. That is the point.

## Evidence / links

- Handover review `[A-17]`, `[B-12]`; plan WP-3C4 and the note added to it from
  WP-3C2.
- Tests: `host/tests/test_bundle_format.py` (`TestFormatV8Contract`),
  `test_camera_health.py` (anchor), `test_camera_view_recording.py`
  (`SidecarUnwrappedColumnTest`), `test_dlc_head_client.py` (anchor header and
  rows), `test_dlc_frame_pick.py` and `test_load_bundle_example.py` (joins on
  the written columns), `test_golden_bundle.py` (the fixture's sidecar now
  crosses a restart and carries the column).
