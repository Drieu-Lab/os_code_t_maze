# ADR 0324: Reject a DLC head centre that is off the body before it drives the task

- **Status:** Accepted
- **Date:** 2026-12-17
- **Number:** committed as ADR-0314 on the live branch (b756fd4); renumbered 0324 when merged into dev (WP-DC14d), where 0314 was already taken
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/task_position.py` (`head_plausible`,
  `TaskPositionSelector`, `header_fields`), `host/tmaze/io/dlc_head_client.py`
  (`DlcHeadConfig`), `host/dlc_head.json`, `host/tmaze/ui/tracker_view.py`
  (DLC status lines), `host/tmaze/ui/camera_view.py` (session summary),
  `host/tmaze/ui/tooltip_text.py` (`tracker.dlc_head_task`)
- **Supersedes / Superseded by:** — (adds a check to the head-as-task-position
  choice of [ADR-0230](0230-dlc-head-as-task-position.md); its lag, hold and
  fallback rules are unchanged)

## Context

With "Use head for task" on (ADR-0230), DeepLabCut-Live's head centre is the
rat's position whenever its [likelihood](../glossary.md#likelihood-pcutoff) is
at least 0.6. The model is multi-animal: the skeleton only groups parts into
animals and puts no limit on how far apart they are, so each part is placed on
its own. When the head is hard to see (pointed down, turned away), DLC
sometimes puts a confident head centre on another spot in the maze while the
neck and spine are still on the rat. The operator sees the head dot jump away.

Over the last five sessions of rats 600 and 601 (2026-12-09 to 12-17, frames with
the blob tracker locked on), full-frame pixels (1 px = 0.233 cm):

- head centre to neck: median 12-14 px, 99% within 19-23 px;
- neck to blob centre: median 43-51 px, 99% within ~89 px;
- head centre to blob centre: median 50-62 px, 99% within ~106 px;
- on frames with a trusted head centre the neck is also trusted 99.2% / 98.4%
  of the time, and it is more than 100 px from the blob on only 0.13% / 0.20%;
- head centres more than 40 px from a trusted neck: 153 / 195 frames for 600
  and 518 / 145 for 601 on 12-16 / 12-17; the task used about 55% of them.

The blob tracker almost never loses or misplaces the rat, but its centre is the
middle of the body, so on its own it can only catch a head far off the body.
The neck sits next to the head, so it catches smaller jumps, and it is nearly
always found when the head is.

## Decision

A head centre that passes the existing checks (fresh, trusted) is also checked
by `head_plausible`:

1. If the neck is trusted (likelihood >= `pcutoff`) and within
   `task_neck_blob_max_px` (100 px) of the blob centre, or there is no blob
   point, the head centre must be within `task_neck_max_px` (40 px) of the neck.
2. Otherwise, if there is a blob point, the head centre must be within
   `task_blob_max_px` (130 px) of it.
3. With neither, it is accepted.

A rejected head centre is handled exactly like an untrusted one: the last good
point is kept for `task_hold_s` (0.15 s), then the blob centre is used. The
limits are settings in `host/dlc_head.json`; `task_head_check: false` turns the
check off. 40 px is about twice the 99th-percentile head-to-neck distance,
130 px is about 25% above the head-to-blob one, and 100 px is above the
neck-to-blob one.

Rejections are counted and shown in the Tracking tab's DLC status lines ("head
off the body: N frames"), and the session summary's task-position entry records
`head_rejected_frames`. The video sidecar header records the limits
(`task_position_head_check`). On a rejected frame `task_src` shows `dlc_hold` or
`com_fallback`, as for any untrusted head; the head file (`<sid>_dlc_head.csv`)
still has the raw point, so analysis can rerun the check. The sidecar columns
and their documented meaning are unchanged, so the bundle format stays at
version 7 (no bump needed in the analysis repo's matching format version).

## Alternatives considered

- **Blob only (130 px)**: catches only the largest jumps; a head on the wrong
  side of the rat's own body passes.
- **Neck only**: no check on the rare frames where the neck itself is
  misplaced, and none when the neck is not trusted.
- **A skeleton or limb-length constraint inside DLC**: needs a retrained
  single-animal model or changes to the helper; the check here works with the
  current model and is easy to tune or switch off.
- **Use the median of several body parts instead of the head**: changes what
  the task's position means (ADR-0230 chose the head on purpose).

## Consequences

- Head jumps off the body no longer move the task's position; for up to
  0.15 s the last good point stands in, then the blob centre.
- A real, very fast head movement more than 40 px from the neck would be
  rejected; with the measured 99th percentile at ~23 px this should be rare,
  and the status count makes it visible.
- The DLC overlay (ADR-0323) still draws the raw head centre, so the operator
  can see a rejected point as a long line leaving the neck.
- Sessions recorded before this change used every trusted head centre; the
  sidecar header's `task_position_head_check` tells the two apart (absent =
  before).

## Evidence / links

- Read-only analysis scripts (outside the repos): `%TEMP%\head_jump.py`,
  `%TEMP%\head_jump_frames.py`, `%TEMP%\anchor_check.py`.
- Tests: `host/tests/test_task_position.py` (`TestHeadPlausible`, `test_header`),
  `host/tests/test_tracker_view_options.py` (`test_rejected_heads_are_counted`).
