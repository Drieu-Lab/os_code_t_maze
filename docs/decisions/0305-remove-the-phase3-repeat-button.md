# ADR 0305: Remove the Phase 3 Repeat button

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/trial_control_bar.py` (Repeat button removed), `host/tmaze/ui/experiment_control.py` (control wiring), `host/tmaze/ui/phase3_controller.py` (`repeat_current_trial` and the worker's `repeat` command removed), `host/tmaze/ui/tooltip_text.py`; `host/tmaze/core/phase3/phase3_log.py` (`open_collection`: only the newest reward can be open; `_collecting_reward` no longer falls back past a newer reward) (WP-DC08b checkpoint correction)
- **Supersedes / Superseded by:** Supersedes the Repeat part of ADR-0058 and ADR-0119, and ADR-0187's Repeat guard. Follows [ADR-0304](0304-remove-back-and-keep-a-started-trial-past-the-limit.md), which removed Back.

## Context

DC-Review-B on the DC08b checkpoint found a P1: trial 1 rewarded and never
licked, trial 2 rewarded, then Repeat on trial 2 while the rat was still on the
way to the well. The next lick was searched for among the remaining rewards and
landed on trial 1's reward, so trial 1 gained a collection the rat never made.
Repeat replaced the newest reward's attempt without a cut time, and the lick
search skipped that attempt and fell back to an older reward.

Like Back, Repeat is a rarely used hand edit, and every use opens another path
through the append-only history. Pause already re-runs an unchosen trial with a
labelled cut.

## Decision

- **Remove Repeat from Phase 3** (owner, 2026-12-16). The button, its tooltip,
  the controller seam `repeat_current_trial` and the worker-side `repeat`
  command are gone. Skip, +Trials and Pause stay. `Phase3Task.repeat_current`
  stays because the Pause re-run uses it. Older files and notes can still hold
  `edit = repeat` and `auto:repeat`; readers keep accepting them as history.
- **A later reward closes an earlier one's collection.** `open_collection` is
  true only for the newest reward, so Stop and Pause label at most that one as
  `collection`. A rat is offered one reward at a time; an older reward still
  unlicked when the next is sent is not something the rat is still doing.
- **A lick never falls back past a newer reward.** `_collecting_reward` takes
  the newest reward sent at or before the lick. If that reward's attempt was
  replaced and the lick came after its cut (or no cut was recorded), the lick
  belongs to no reward. This closes the P1 path for any future edit, not only
  Repeat.

## Alternatives considered

- **Give Repeat a cut time and label the replaced attempt.** Rejected: more
  history code for a control the owner does not need.
- **Keep Repeat and only fix the lick search.** Rejected by the owner; the fix
  above is kept anyway as a defence.

## Consequences

An operator who wants a trial run again uses Pause before the choice, or notes
it. Sessions recorded before this change can still contain `repeat` rows;
`superseded == 1` handling in readers is unchanged. ADR-0187's hand-edit guard
now has no Phase 3 buttons left to guard.

## Evidence / links

- `host/tests/test_trial_control_bar.py` (`test_there_is_no_back_or_repeat_button`).
- `host/tests/test_session_phase3_wiring.py`
  (`test_a_stray_repeat_or_back_command_changes_nothing`).
- `host/tests/test_phase3_log.py`
  (`test_a_lick_after_a_replaced_newer_reward_is_not_an_older_collection`).
- `host/tests/test_session_day.py`
  (`test_stop_does_not_label_an_old_unlicked_reward`,
  `test_stop_labels_only_the_newest_of_two_unlicked_rewards`).
- FW-0044 is retired by this ADR: no hand edit re-runs a scored trial any more.
- [ADR-0058](0058-rig-view-trial-control-buttons.md),
  [ADR-0119](0119-trial-edit-append-only-history.md),
  [ADR-0187](0187-disable-hand-edits-during-active-blocks.md),
  [ADR-0304](0304-remove-back-and-keep-a-started-trial-past-the-limit.md).
