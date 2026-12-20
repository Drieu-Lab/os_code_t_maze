# ADR 0334: Check the background beside the camera

- **Status:** Proposed (implements Ravi's Setup brief; the layout choices
  below await his review)
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; requirement by Ravi
- **Affects:** `host/tmaze/vision/tracker.py` (`BackgroundStatus`,
  `RatTracker.background_status`), `host/tmaze/ui/tracker_view.py` (Setup →
  Tracking), `host/tmaze/ui/preview.py` (`PreviewLoop.set_max_w`),
  `tooltip_text.py`
- **Supersedes / Superseded by:** —

## Context

Ravi grabs the tracker's background with the maze empty every day and
checks the mask after each capture. Disinfectant drying after cleaning
leaves bright patches where nothing moved, so he waits and captures again
([gui-design.md](../design/gui-design.md), Setup: "Show the camera and
tracking mask side by side after capture, with *Recapture background*
beside them. A capture request is not a completed capture; a completed
capture is not a quality check").

The Tracking tab fell short of that in three ways:

- **Grab background** only asks the tracker to use its next processed
  frame. With tracking off nothing is processed and the capture never
  happens, yet the 150 ms poll replaced "requested" with "none" or, after a
  recapture, with "set" from the old image. A request and a capture looked
  alike.
- The mask, when ticked, sat under the preview at a fixed 420 px, a
  different scale from the camera picture, so finding a patch meant
  guessing.
- Nothing said when the background was taken.

The background lives only in memory: it lasts until Experiment Control
closes and is never loaded from a previous day, which already matches the
brief's "do not assume a previous day's image is valid".

## Decision

- **The tracker records completed captures.** `RatTracker.background_status()`
  returns `BackgroundStatus(pending, captured_at, seq)`: whether a grab is
  still waiting for a frame, the wall-clock time of the current reference
  (None without one; a resolution change or Clear drops it) and how many
  captures have completed. The request stays pending until the reference is
  stored, so the status never steps back during a capture. Nothing is saved
  or recorded differently.
- **The check sits above the images.** The capture button moves to the top
  of the camera column. It reads **Grab background** with no background and
  **Recapture background** once one exists. Beside it the status reads:
  - `Background: none. Grab one with the maze empty.`
  - `Capture requested - waiting for a camera frame (turn on Enable
    tracking)`, adding `; still using the HH:MM:SS background` during a
    recapture.
  - `Background captured HH:MM:SS (N min ago). Check the mask with the maze
    empty.` The date replaces the time on another day.

  The status never judges the image.
- **Camera and mask side by side, one scale.** The mask is drawn at the
  preview's displayed width, and with the mask on each takes half the
  column (at most 640 px). Each completed capture turns the mask on; the
  operator can turn it off again and it stays off until the next capture.
  When there is no mask (tracking off, no background, a background that no
  longer matches the camera picture, or no mask yet) its place shows why,
  in a box the size of the camera picture, so an old mask never stays up
  and the column keeps its width. Neither picture stretches, so the pair
  stays centred and the width settles instead of shrinking.
- **Linked cursor.** Pointing at either picture draws an amber cross at the
  same place on both, so a patch in the mask can be found in the camera
  picture.
- **No automatic capture.** Turning the mask on is the only automatic
  step; nothing is ever captured without the button.

## Alternatives considered

- **A separate inspection window or Setup subtab.** Rejected: it would
  duplicate the preview loop and the tracker controls the operator tunes
  with the same images.
- **A quality verdict (for example a percentage of white pixels with a
  threshold).** Rejected for now: the brief says a capture is not a quality
  check, and no threshold has been agreed. Ravi judges the mask.
- **Keep the mask under the preview.** Rejected: different scales made
  locations hard to compare.
- **Reload the last saved background at launch.** Rejected by the brief: a
  previous day's image is not assumed valid.

## Consequences

- With the mask on, the camera picture is half as wide as before; turning
  the mask off restores it.
- The button and status moved from the controls column to the camera
  column. The offline workbench, which hides the button and the preview,
  shows only `Background: set` / `none` / `requested`: its background comes
  from a file or a median, so a capture time would mislead.
- Loading a model can clear the background (its saved processing width),
  so the runbook now loads the model before the grab.
- On a 768-pixel-high screen the Tracking controls column was already
  taller than the window before this change (readout and track log cut
  off); not addressed here.

## Evidence / links

- Tests: `tests/test_tracker_view_options.py` (`TestBackgroundCheck`:
  wording, other-day date, the tracker's capture record, cursor mapping;
  `test_a_request_is_not_a_capture`; `test_mask_and_camera_share_one_width`).
- Harness screenshots at 1920×1032 and 1366×768 with a looped bench
  recording (no camera opened).
- Independent review 2026-12-20: no blocking issues; its fixes are in this
  change (preview no longer shrinks when the window is not maximized, no
  stale mask, no status flicker during a capture, model loading before the
  grab in the runbook, neutral workbench wording). Its two older leftovers
  are [FW-0121](../future-work.md#fw-0121-keep-the-saved-background-and-blur-consistent-with-the-reference).
- Runbook steps 2.1–2.2; [how-tracking-and-rules-work.md](../how-tracking-and-rules-work.md)
  (Tracking tab - other controls).
