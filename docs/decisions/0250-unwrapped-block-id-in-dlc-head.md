# ADR 0250: Write a never-restarting frame counter into the DLC head file, unwrapped by the shortest step

- **Status:** Accepted (counting from each file's own first row superseded by ADR-0252: both files count from a shared anchor, and the sidecar carries the column too)
- **Date:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/camera_health.py` (new `BlockIdUnwrapper`),
  `host/tmaze/core/dlc_frame_pick.py` (`unwrap_block_ids`),
  `host/tmaze/core/dlc_head.py` (`FIXED_COLUMNS`, `row`, `join_key` header),
  `host/tmaze/io/dlc_head_client.py` (`_Recorder`),
  `host/tmaze/tools/dlc_pick_frames.py` (`candidates`),
  `examples/load_bundle_minimal.py` / `.m` (`unwrap_block_ids`, the DLC join),
  `docs/bundle-data-dictionary.md` (Trap 5)
- **Supersedes / Superseded by:** — (finishes the open point at the end of ADR-0241); partly superseded by ADR-0252

## Context

The camera's frame counter `cam_block_id` runs 1..65535 and then starts again
at 1 (ADR-0241), about every 44 minutes. The DLC head file
(`video/<id>_dlc_head.csv`, ADR-0224) stored only this repeating number, so
every reader had to count the restarts before joining the file to the video
sidecar (handover review `[A-17]`: "write unwrapped `frame_idx` into
`_dlc_head.csv`").

Two facts shaped the fix:

- **The writer cannot know the sidecar's `frame_idx`.** In the sidecar,
  `frame_idx` is the frame's position in the video file. The DLC client only
  sees the frames the tracker worker took (it skips frames when it falls
  behind), and the video writer can drop queued frames, so the two never share
  a frame count. A head-file column also called `frame_idx` would invite a
  silently wrong join on the sidecar's `frame_idx`.
- **Head-file rows are not always in frame order.** Two threads write the file:
  a frame that arrives while the helper is busy gets its `skipped` row at once,
  and the answer for the frame before it is written when it comes back. So rows
  step back by one frame now and then (4 in the 297 rows of the real test
  fixture). The old rule, "a drop of more than half the cycle is a restart",
  then miscounts when such a pair straddles a restart: `65533, 1, 65535, 3` is
  counted as two restarts, and every head row after it fails to join. Of the
  45 Cohort 1 head files that cross a restart, three have this:
  `600_20261102_150401` (500 rows lost), `602_20261109_142308` (9,006 lost) and
  `602_20261119_144414` (27,813 of 37,853 lost). `dlc_pick_frames` and both
  example readers were affected.

## Decision

- New column **`cam_block_id_unwrapped`**, right after `cam_block_id` in
  `_dlc_head.csv`: the raw id plus 65535 per restart since the file began. The
  rig fills it in `_Recorder.write` (one counter per recording, under the
  file's lock); blank when `cam_block_id` is blank.
- One rule everywhere, in `camera_health.BlockIdUnwrapper`: each id moves from
  the previous one by the **shortest step around the 1..65535 cycle**, forward
  or back (`block_id_step`, then minus 65535 if the step is more than half the
  cycle). The rig's `dlc_frame_pick.unwrap_block_ids` uses it, which also moves
  it from a 65536 to the correct 65535 period, and both examples carry a copy
  (they must not import `tmaze`).
- Readers prefer the written column when present (`dlc_pick_frames`, both
  examples) and unwrap `cam_block_id` themselves for older files. The video
  sidecar is still unwrapped by the reader, with the same rule.

## Alternatives considered

- **Call the column `frame_idx`** (the review's and plan's wording). Rejected
  by the owner: it collides with the sidecar's `frame_idx`, which means
  something else (see Context).
- **Keep "a big drop is a restart"** and only fix the period. Leaves the three
  Cohort 1 sessions above broken and would write the same miscount into new
  files.
- **Fill the value at submit time on the tracker thread** (frames there are in
  order) and carry it to the answer. Works, but needs the value threaded
  through the in-flight tuple and the answer path; the shortest-step rule at
  write time gives the same values with a change in one place.
- **Also add an unwrapped column to the video sidecar.** Changes the sidecar's
  columns and the bundle format version; moved to WP-3C4 in the handover plan.

## Consequences

- New head files can be joined to the sidecar without counting restarts on
  the head side; readers still unwrap the sidecar.
- Rows after the restart in the three Cohort 1 sessions now join (2 rows per
  session stay unmatched, not investigated). Frame picks made before
  this change for those sessions missed candidates after the restart.
- Both files count from their own first row. The head file opens a few frames
  before the sidecar's first frame, so if a restart falls in exactly those
  frames the two counts differ by one cycle for the whole session and nothing
  joins. The chance is about a few in 65,535 per session; a reader who sees no
  matches should check for it.
- The shortest-step rule assumes no gap of more than half a cycle (about 22
  minutes of frames) between consecutive rows, which a running recording never
  has.
- Columns after `cam_block_id` move one place right; readers that use column
  names (all in-repo code and both examples) are unaffected. `config/format.json`
  does not list the head file yet; WP-3C4 adds it with this column.

## Evidence / links

- Handover review `[A-17]`; plan WP-3C2 (and the note added there from WP-1F-b).
- Replay with the rig's sidecar and head files (read-only): joined head rows,
  old rule -> new rule: `600_20261102_150401` 48,193 -> 48,691 of 48,693;
  `602_20261109_142308` 115,211 -> 124,215 of 124,217;
  `602_20261119_144414` 10,038 -> 37,851 of 37,853.
- Both examples run on a temporary copy of the real test fixture with its ids
  shifted so a restart lands on a late row (`65534, 1, 65535`): 297 of 297 rows
  join (MATLAB R2026a and Python).
- Tests: `host/tests/test_camera_health.py` (`TestBlockIdUnwrapper`),
  `test_dlc_frame_pick.py`, `test_dlc_head.py`, `test_dlc_head_client.py`
  (`TestRecorderUnwrap`), `test_load_bundle_example.py` (`TestBlockIdWrap`).
