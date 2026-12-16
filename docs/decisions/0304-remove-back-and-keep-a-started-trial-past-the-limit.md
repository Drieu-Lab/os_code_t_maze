# ADR 0304: Remove the Phase 3 Back button; a started trial still finishes after the limit

- **Status:** Accepted (the "Repeat stays" part superseded by [ADR-0305](0305-remove-the-phase3-repeat-button.md))
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/trial_control_bar.py` (Back button removed), `host/tmaze/ui/experiment_control.py` (control wiring), `host/tmaze/ui/phase3_controller.py` (`step_back_trial` and the worker's `back` command removed), `host/tmaze/core/phase3/phase3_task.py` (`step_back` removed), `host/tmaze/ui/tooltip_text.py`; the departure-edge limit check in `phase3_controller.py` is unchanged (WP-DC08b)
- **Supersedes / Superseded by:** Supersedes the Back part of ADR-0058 and ADR-0119. Confirms ADR-0190's trial-boundary rule as applied by ADR-0303.

## Context

DC-Review-B on the DC08b candidate raised two P0s in Phase 3 lifecycle paths.

1. **Back during an unfinished return.** Back stepped the trial cursor back
   one trial and archived only that earlier trial. If the rat had scored the
   current trial but not yet returned home, that attempt was neither archived
   nor labelled: a later Pause labelled it as interrupted collection instead
   of return, and re-running the trials overwrote its choice and reward. In
   the reviewer's replay, four reward commands left three rewarded attempts
   and the water total read 0.210 mL instead of 0.280 mL.
2. **Retreat after the limit.** A rat that left the hub up the stem (the trial
   is stamped as started), came back to the hub without choosing and left
   again after the time limit got the cue and could be rewarded. The limit is
   judged at a departure only when it begins an attempt (a first start or a
   pause re-run).

The owner notes that Back is almost never used, and that Pause/Resume are for
emergencies only.

## Decision

- **Remove Back from Phase 3** (owner, 2026-12-16). The button, its tooltip,
  the controller seam `step_back_trial`, the worker-side `back` command and
  `Phase3Task.step_back` are gone. Repeat and Skip stay. Older trial files and
  notes can still hold `edit = back` and `auto:back`; readers keep accepting
  them as history.
- **Keep a started trial running past the limit** (owner, 2026-12-16). A trial
  that has left the hub is in flight; a poke back to the hub without a choice
  does not end it, so it can still be cued, scored and rewarded after the
  limit, as `test_a_trial_already_started_is_finished_after_the_limit` says.
  The reviewer's reading (a retreat ends the excursion) is recorded here and
  rejected.

## Alternatives considered

- **Make Back preserve the open attempt.** Rejected: medium-sized change to the
  append-only history for a control that is almost never used.
- **Judge the limit at every departure of an unscored attempt.** Rejected by
  the owner: a rat that briefly retreats is still doing the trial it started.

## Consequences

An operator who advanced by mistake uses Repeat on the next trial or notes it;
there is no step back. Sessions can still end with one trial scored after the
limit when the rat retreated and re-entered; the cap record names the limit
and the trial counts as in flight. FW-0114 and FW-0115 are closed by this ADR.

## Evidence / links

- `host/tests/test_trial_control_bar.py` (`test_there_is_no_back_button`).
- `host/tests/test_session_day.py`
  (`test_a_trial_already_started_is_finished_after_the_limit`).
- [ADR-0058](0058-rig-view-trial-control-buttons.md),
  [ADR-0119](0119-trial-edit-append-only-history.md),
  [ADR-0190](0190-phase3-session-cap.md),
  [ADR-0303](0303-interrupted-attempts-in-both-tasks.md).
