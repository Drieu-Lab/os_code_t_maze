# ADR 0241: Count camera frame numbers across the 65535 -> 1 wrap

- **Status:** Accepted
- **Date:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/camera_health.py` (new `CAM_BLOCK_ID_MODULUS`,
  `block_id_step`; `account_block_gap`), `host/tmaze/core/task_position.py`
  (`TaskPositionSelector._fresh_head`), docstring/header text in
  `host/tmaze/core/dlc_frame_pick.py` and `host/tmaze/core/dlc_head.py`
- **Supersedes / Superseded by:** — (corrects a fact stated in ADR-0231)

## Context

The Basler camera stamps every frame with a BlockID, written to the video
sidecar as `cam_block_id`. It is a 16-bit counter that runs 1..65535 and then
starts again at 1: GigE Vision 1.x reserves 0. It counts from when the camera
starts grabbing, not from Start, so a [counter wraparound](../glossary.md#counter-wraparound)
can land anywhere in a session (about every 44 min at 25 fps). In
`600_20261201_151831` the sidecar starts at 36896 and wraps at row 28624:
`65533, 65534, 65535, 1, 2, 3`.

Two live pieces of code subtracted frame numbers as plain integers:

- `TaskPositionSelector._fresh_head()` (ADR-0230) trusts a DeepLabCut-Live head
  point only when its frame is 0..`max_lag_frames` behind the current one. At
  the wrap, `1 - 65535 = -65534`, so a good head point was rejected for one or
  two frames (review finding `[A-17/C-verify]`). The 0.15 s hold usually
  covered this, so those frames came out as `dlc_hold` instead of `dlc`.
- `account_block_gap()` (ADR-0147) counts camera frames that never arrived
  (`src_drops`) from jumps in the BlockID. It kept the highest BlockID seen, so
  after the first wrap every later BlockID was "lower" and nothing was counted
  until the camera was reopened. In the session above, about 64,000 of 92,500
  frames had no drop counting.

ADR-0231 and the `_dlc_head.csv` `join_key` header said the counter restarts at
0. The data shows it restarts at 1.

## Decision

- One pure helper, `camera_health.block_id_step(older, newer)` =
  `(newer - older) % CAM_BLOCK_ID_MODULUS` with `CAM_BLOCK_ID_MODULUS = 65535`:
  the number of frames from `older` forward to `newer`, counted across the wrap.
- `_fresh_head()` uses it as the lag. An answer from a later frame than the
  current one gives a step of about 65534, so it is still rejected.
- `account_block_gap()` uses the "half the range" rule: a step of
  1..32766 is forward (adopt the new BlockID, count `step - 1` drops); a step of
  0 (duplicate) or more (a BlockID behind the last one, out of order) keeps the
  last BlockID and counts nothing, as before.
- The text in `dlc_frame_pick.py` and the `_dlc_head.csv` `join_key` header now
  says the counter restarts at 1. `unwrap_block_ids` is unchanged: it adds
  65536 per restart, which still gives unique, consistently joined ids but
  leaves one unused id per wrap.

## Alternatives considered

- **Modulus 65536 (counter includes 0).** Wrong for this camera: the recorded
  sidecars never contain 0. With 65536, frame 1 after 65535 would look 2 frames
  later, so a good head point at `max_lag_frames=1` would still be rejected.
- **Special-case only "low number right after 65535".** Fixes the common case
  but not a wrap combined with dropped frames (e.g. 65534 -> 2); the modular
  step handles both with one rule.
- **Fix only the head selector (the plan's original scope).** Left the
  dropped-frame counter blind after the first wrap; the owner chose to fold it
  in because it is the same arithmetic.

## Consequences

- Head points across the wrap are classed `dlc` like any other frame.
- `src_drops` is counted for the whole camera run, not just until the first
  wrap. **Past values undercount** for any recording made after the camera had
  wrapped since it was opened. That includes the baseline recorded for the
  Bench Gate 0 post-BIOS camera check (`src_drops` 0 over 12 sessions,
  2026-11-20 to 2026-12-04): compare the after-update number against fresh
  recordings made with this code, not against those zeros.
- If the camera ever reset its BlockID to a low number in the middle of a
  grab, that would now count as a burst of drops, not be silently ignored. This
  has not been seen; `last_block` already starts fresh whenever the camera is
  reopened.
- A camera with a 64-bit BlockID (GigE Vision 2.0) never wraps in practice;
  small steps still come out right with the modulus.
- Still open, in WP-3C2: an unwrapped frame index written into `_dlc_head.csv`,
  where `unwrap_block_ids` can also move to the 65535 period.

## Evidence / links

- Sidecar `phase3_recordings/600_20261201_151831/video/600_20261201_151831.csv`:
  min 1, max 65535, one wrap at row 28624.
- Handover review `[A-17/C-verify]` and `[A-21]`; plan WP-1H.
- Tests: `host/tests/test_task_position.py` (`test_lag_across_the_counter_wrap`),
  `host/tests/test_camera_health.py` (`TestBlockIdStep`,
  `test_counter_wrap_is_a_step_forward`,
  `test_out_of_order_across_the_wrap_counts_nothing`).
