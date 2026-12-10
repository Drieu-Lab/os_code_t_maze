# ADR 0266: The Rules tab names unusable calibration rows at arm, counted in the same read as the curve

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/rules_view.py` (`_reload_reward_inputs`),
  `host/tmaze/core/reward/arm_inputs.py` (`read_arm_inputs`),
  `host/tmaze/core/reward/reward_volume.py` (`reload_calibration` now returns
  the count), `host/tmaze/core/reward/reward_calibration.py`
  (`read_points_counted`), `host/tmaze/ui/tooltip_text.py` (`rules.reward`)
- **Supersedes / Superseded by:** — (extends
  [ADR-0248](0248-reload-roster-and-calibration-at-arm.md) item 6 to Rules
  Shaping; follows [ADR-0264](0264-guards-shared-by-the-task-tabs.md)'s WP-4G4
  entry; work package WP-4G8 of the shared guard package)

## Context

`reward_calibration.csv` is the table that turns a reward volume into a valve
opening time. A row that cannot be read (a typo such as `3OO` for `300`, a
missing volume) is skipped, which quietly changes the curve. Since ADR-0248
Phase 3 names those rows on its red warning line when Arm is ticked. Since
WP-4G4 (ADR-0264) the Rules tab reads the same count at arm, through the
shared `arm_inputs.read_arm_inputs`, but did not show it: a shaping rat could
be rewarded from a changed curve with no word to the operator.

`read_arm_inputs` also read the file twice: once to load the curve
(`reward_volume.reload_calibration`) and once more only to count bad rows
(`reward_calibration.count_skipped_rows`). If only the second read failed
(the file locked or rewritten by the calibration tool in between), the warning
said "could not be read; still using the curve read before" although the curve
had just been re-read; and a file rewritten between the two reads gave a count
for a different file than the curve.

## Decision

- **Rules shows the note.** `_reload_reward_inputs` adds
  `arm_input_notes(...).skipped_rows` to the notes on its reward line (under
  "Arm rules"), after the roster and calibration notes, one per line. The
  wording is the shared one, identical to Phase 3's: "⚠ 2 rows of
  reward_calibration.csv could not be read and were skipped, so reward widths
  may be off. Fix the file, then untick and re-tick Arm." Arming goes ahead
  (a warning, not a refusal, as in Phase 3), and any note turns the line
  orange, even for a roster volume, because the width may be off.
- **One read (owner, 2026-12-10).** `reward_calibration.read_points_counted`
  returns the rows and the skipped count from one parse;
  `reward_volume.reload_calibration` uses it and returns the count;
  `read_arm_inputs` takes the count from there and no longer opens the file
  again. The count therefore always describes the curve in use. Both tabs use
  this code; Phase 3's output is unchanged except in the rare failure above,
  where it no longer gives the wrong message.

Where each tab shows its notes stays its own (ADR-0264, WP-4G4 entry): the
orange reward line in Rules, the red line under the cue row in Phase 3.

## Alternatives considered

- **Refuse to arm when rows are skipped** - rejected: Phase 3 only warns
  (ADR-0248), and a seed or comment-like row would then block shaping; the
  "shared by default" rule keeps the tabs alike.
- **Keep the second read** (show the note only) - rejected by the owner: a
  small change in shared code removes a wrong message and a race.
- **A separate warning line in the Rules tab** - rejected: the reward line is
  where Rules already shows its arm-time notes (WP-4G4).

## Consequences

- An operator arming shaping with a damaged calibration file is told, in the
  same words as in Phase 3.
- `reload_calibration` now returns an `int`; callers that ignore the return
  value are unaffected. `count_skipped_rows` is no longer called by the
  program (only its tests use it); it is kept as a small public reader
  rather than removed in this package.
- Nothing saved in a bundle changes; the reward is sized exactly as before.

## Evidence / links

- Tests: `tests/test_session_rules_wiring.py`
  (`test_skipped_calibration_rows_are_named_on_the_reward_line` and the three
  after it), `tests/test_arm_inputs.py`
  (`test_the_curve_and_its_skipped_rows_come_from_one_read`, replacing
  `test_a_failed_row_count_counts_as_unreadable`),
  `tests/test_reward_calibration.py`
  (`test_reload_returns_the_skipped_rows_of_that_read`). Phase 3's
  `test_unusable_reward_calibration_rows_are_named_at_arm` passes unchanged.
- Plan: shared guard package, section 5, WP-4G8.
