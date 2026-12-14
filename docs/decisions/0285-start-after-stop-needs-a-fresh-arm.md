# ADR 0285: A Start after Stop needs a fresh Phase 3 arm; a note names the rat's earlier sessions

- **Status:** Accepted
- **Date:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine (owner decisions
  2026-12-14, WP-4M9)
- **Affects:** `host/tmaze/core/session/task_interface.py`
  (`StartChecks.run_recorded_by`), `host/tmaze/core/session/session_start.py`
  (`RUN_ALREADY_RECORDED`, `run_recorded_refusal`, `EarlierSession`,
  `earlier_session_note`), `host/tmaze/core/session/session_notes.py`
  (`AUTO_EARLIER_SESSION`), `host/tmaze/ui/phase3_controller.py`
  (`_recorded_run`, `run_recorded_by`, `after_stop`, `start_checks`,
  `_new_seed_after_stop`, the Arm-checkbox untick),
  `host/tmaze/ui/session_controller.py` (`_start_session` refusal chain,
  `_note_earlier_sessions`, `_remember_earlier_session`); tests
  `test_session_start`, `test_session_phase3_wiring`,
  `test_phase3_presets_wiring`; `docs/operator-runbook.md`,
  `docs/records-schema.md`
- **Supersedes / Superseded by:** supersedes ADR-0198 points 1 and 3 for a
  Start after Stop (a recording restart no longer keeps the run); refines
  ADR-0060 and ADR-0262

## Context

Phase 3 keeps running after Stop while "Arm Phase 3" stays ticked (ADR-0060).
Until now a second Start without a re-arm carried the same run on: the same
trial order, the same session limit counted from the first Start (ADR-0198,
written after the 2026-09-23 codec restart of rat 600), the same probe tick
and values. At that Start the run's whole trial table was rewritten into the
new bundle (the `rebind` command), so the second bundle repeated every trial
and every µL of the first. Two bundles then held the same water, and adding
the day's summaries to set the supplement counted it twice. A Stop and Start
for another rat was already refused (ADR-0262 and the "armed for" check), but
the same rat was not.

## Decision

The owner chose (2026-12-14):

1. **Phase 3 still keeps running after Stop** (ADR-0060 unchanged), but
   **Session Start refuses** until "Arm Phase 3" has been unticked and
   re-ticked since the Stop. The Phase 3 tab remembers, at a Stop that leaves
   Arm ticked, the session id and its untick counter (`_disarm_count`, which
   the checkbox counts on every untick, even an untick and re-tick between
   two polls). `StartChecks.run_recorded_by` names that session while the
   counter has not moved. Only an untick counts: a run begun again by a gate
   reopen or a tracking toggle keeps the stopped run's probe tick and values,
   so it does not lift the refusal. The refusal is
   "Session - re-arm Phase 3 for a new session" and is checked **last**, so
   the "armed for another rat" message still wins for another rat. Rules and
   Free Recording never refuse.
2. **The same rat's new session gets a fresh limit** from the arm's settings,
   like any arm. Nothing is carried over or enforced: an operator who wants
   less shortens the limit by hand (untick, Settings from: Tab, change the
   limit, tick). At Start, a Phase 3 session that is not a Bench / Test Run
   writes one information-only `auto:earlier_session` note naming **every**
   earlier Phase 3 session of the same rat that day recorded since the
   program was opened, even with other rats in between, each with its scored
   trials, task water (the summary's `estimated_water`) and probe on/off
   (from its `session_settings_used.json`). Rats are compared through the
   roster, so an alias finds the same sessions. The list lives in memory
   only; a session from before the program was opened is not named.
3. **Each bundle holds only its own run**: its trial file, limit and summary
   water are its own. The supplement is the sum of the day's summaries.
4. **The probe tick goes back to the rat's default** after the untick, as for
   any untick after Stop (ADR-0276, 0279).

After the first review the owner added (2026-12-14):

5. **A re-arm after a Stop gets a new trial order.** A re-arm starts the
   sequence again at trial 1 from the seed in the box, and `phase3.json`'s
   `"seed": null` draws a new seed only when the program opens, so without
   this the same rat would replay its first session's cue order and probe
   position. The Phase 3 tab now redraws the seed (`_new_seed_after_stop`)
   at the untick that lifts the refusal, or at Stop when Arm is already
   unticked, so the new number shows in the box at once and a seed typed
   after that is kept. A seed pinned in `phase3.json` ("same start every
   session") is not redrawn. The seed used is in the trial file's header as
   before. Between rats the operator no longer needs to click **New**.
6. **The runbook says to untick "Arm Phase 3" after the last Stop of the
   day**, until FW-0113 shows or stops the water given after Stop.
7. **A Bench / Test Run is left out of the note** (its water is in no
   records), and its Stop still needs a re-arm like any other.

The note's trials are the session's last run only when a Restart happened
inside it, while its water counts the runs the Restart ended too
(ADR-0262); the note then says "in its last run" and how much water came
from before the Restart.

Stop must finish even when the summary could not be built (ADR-0255), so
remembering a session for the note reads each part of the summary
separately and leaves a part that fails as unknown.

## Alternatives considered

- **Carry the run on (keep ADR-0198 as it was).** Keeps the limit across a
  codec restart, but every later bundle repeats the earlier trials and water.
  Rejected: double-counted water is the worse error.
- **Carry the limit over (fresh trial file, but the limit counts the earlier
  trials).** Asked first; the owner rejected it: "leave it up to the operator
  to decide if the limits of the followup session is to be adjusted and not
  overly impose limits which the operator may not want."
- **Ask at Start (a pop-up "continue the limit or start fresh?").** One more
  dialog on every same-rat restart; the note and a hand edit under Tab do the
  same with no extra click.
- **Auto-untick Arm at Stop.** Would also stop the run, changing ADR-0060,
  which the owner kept.
- **Lift the refusal on any fresh run (gate reopen, tracking toggle).** Such a
  run keeps the probe tick and values of the stopped one, so the new session
  would silently inherit them. Rejected for the strict untick rule.
- **Keep the seed and tell the operator to click New** (runbook and refusal
  text only), or **accept a repeated order**. The owner chose the automatic
  redraw so a same-rat restart cannot repeat the cue order by accident.
- **Redraw the seed at the next arm instead of at the untick.** Would
  overwrite a seed the operator typed after the untick. Rejected.

## Consequences

- A same-rat recording restart now needs an untick and re-tick, and gives a
  fresh limit: a codec restart like 2026-09-23's no longer holds the rat to
  one budget unless the operator shortens the limit; the note names the
  earlier session's trials so they can.
- The note is information only and in memory: closing Experiment Control
  forgets the earlier sessions.
- Water a rat earns after Stop while Arm stays ticked is still in no summary;
  the runbook says to untick after the last Stop, and FW-0113 tracks showing
  or stopping it.
- No file format version changes; the note uses the existing notes file.
- Cohort 1 (no preset): a session after Stop and re-arm arms and saves the
  same settings as the first apart from the seed, which is redrawn (test
  `test_a_session_after_stop_and_re_arm_arms_and_saves_the_same` checks the
  redraw, types the golden seed back and compares the rest). This is a
  deliberate change to a Cohort 1 session, listed in the plans' Cohort 1
  safety rule.
- Every session after a Stop gets a new seed, so two sessions of a day can
  no longer share a trial order unless `phase3.json` pins the seed or the
  operator types it.

## Evidence / links

- Owner decisions 2026-12-14, recorded in the master plan to-do
  `wp-4m9-start-after-stop`.
- Tests: `tests/test_session_start.py` (`TestRunAlreadyRecorded`,
  `TestEarlierSessionNote`); `tests/test_session_phase3_wiring.py`
  (`test_start_after_stop_is_refused_until_a_re_arm_gives_a_fresh_budget`,
  `test_the_second_bundle_holds_only_its_own_trials`,
  `test_the_second_bundle_counts_only_its_own_excursions_and_water`,
  `test_a_within_poll_untick_and_re_tick_after_stop_lifts_the_refusal`,
  `test_a_tracking_toggle_after_stop_does_not_lift_the_refusal` (also: the
  stopped session's folder is left byte for byte),
  `test_a_re_arm_after_stop_draws_a_new_seed`,
  `test_a_seed_typed_after_the_untick_is_kept`,
  `test_a_stop_with_arm_already_unticked_redraws_at_stop`,
  `test_a_seed_pinned_in_phase3_json_is_kept`,
  `test_a_bench_run_is_left_out_of_the_note_but_needs_a_re_arm`,
  `test_stop_finishes_when_the_summary_water_cannot_be_read`,
  `test_same_rat_re_armed_after_stop_gets_a_fresh_clock`,
  `test_same_rat_start_after_stop_waits_for_a_re_arm`,
  `test_a_later_start_names_the_rats_earlier_sessions_today`);
  `tests/test_phase3_presets_wiring.py`
  (`test_a_start_after_stop_waits_for_a_re_arm_that_resets_the_tick`,
  `test_a_session_after_stop_and_re_arm_arms_and_saves_the_same`).
- Related: ADR-0060, ADR-0198, ADR-0262, ADR-0276, ADR-0279, FW-0113.
