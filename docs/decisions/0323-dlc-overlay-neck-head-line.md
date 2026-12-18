# ADR 0323: Draw the DLC overlay's head-direction line from the neck through the head centre

- **Status:** Accepted
- **Date:** 2026-12-17
- **Number:** committed as ADR-0313 on the live branch (ed392a1); renumbered 0323 when merged into dev (WP-DC14d), where 0313 was already taken
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/vision/tracker.py` (`draw_dlc_head`),
  `host/tmaze/ui/tooltip_text.py` (`tracker.dlc_head_show`)
- **Supersedes / Superseded by:** — (changes the line ADR-0224 added to the
  DeepLabCut-Live overlay; the dot is unchanged)

## Context

The Experiment Control previews draw DeepLabCut-Live's head centre as a magenta
dot and, since [ADR-0224](0224-dlc-live-head-preview.md), a line from the neck
to the nose. The line was drawn whenever DLC gave both points a position,
whatever their [likelihood](../glossary.md#likelihood-pcutoff), and the nose is
the model's least reliable part. Over the last five sessions of rats 600 and 601
(2026-12-09 to 12-17, frames with the blob tracker locked on):

- the nose was found (likelihood >= 0.6) on 46% / 37% of frames, the neck on
  95% / 76%, the head centre on 83% / 65%;
- a line whose two ends are both trusted could be drawn on 45% / 36% of frames
  with neck -> nose, 82% / 64% with neck -> head centre (almost every frame
  with a filled dot);
- where nose, neck and head centre were all >= 0.9 (21k / 38k frames), the two
  directions differed by a median of 3 deg, 7 deg at the 90th percentile.

So an operator often saw a line pointing wherever the nose guess landed.

## Decision

The line runs from the neck through the head centre and on for
`HEAD_ARROW_PX` (40 full-frame px, the length of the white learned-head arrow)
past it, and is drawn only when the neck's likelihood is at least
`dlc_head.DEFAULT_PCUTOFF` (0.6) as well as the head centre's. The nose is not
used. Display only: the task's point is still the head centre alone (ADR-0230).

## Alternatives considered

- **Keep neck -> nose, but only when both are trusted**: shown on about half as
  many frames, and the nose is wrong more often than the head centre.
- **Neck -> head centre without extending it**: only ~14 px (3 cm) long, so it
  disappears under the 4 px dot.
- The same choice was made for the white learned-head arrow
  ([ADR-0219](0219-learned-head-point.md): neck -> nose was off by > 45 deg on
  11% of frames).

## Consequences

- The line now shows on nearly every frame with a filled dot and points along
  the body. A head centre misplaced away from the rat now shows as a long line
  leaving the neck, which makes it easier to spot. Nothing yet stops such a
  point from being used by the task; that would be a separate decision.
- Over a 14 px base, a 1 px error in either point tilts the line a few degrees;
  that is the 3-7 deg spread above.

## Evidence / links

- Read-only analysis scripts (outside the repos): `%TEMP%\nose_neck.py`,
  `%TEMP%\heading_check.py`.
- Tests: `host/tests/test_tracker_view_options.py`
  (`test_dlc_line_runs_neck_through_head_and_needs_a_trusted_neck`).
