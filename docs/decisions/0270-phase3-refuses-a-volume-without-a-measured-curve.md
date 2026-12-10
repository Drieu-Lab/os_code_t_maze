# ADR 0270: Phase 3 refuses to arm a roster reward volume that has no measured calibration curve, and keeps the reward it sized at arm

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py` (`_on_enable_write`,
  `_size_reward`, `_reward_sizing`, `_resolve_reward_pulse`,
  `resolved_reward_policy`, `_refresh_reward_readout`, `start_checks`,
  `water_target`),
  `host/tmaze/core/reward/reward_volume.py` (`reload_calibration`,
  `cannot_size_text`), `host/tmaze/core/rules_engine.py`
  (`resolve_rule_rewards`, words unchanged),
  `host/tmaze/core/session/session_start.py`
  (`PHASE3_REWARD_SIZED_FOR_ANOTHER_RAT`, `phase3_reward_animal_refusal`),
  `host/tmaze/core/session/task_interface.py` (`StartChecks.reward_sized_for`),
  `host/tmaze/ui/session_controller.py` (`_start_session`)
- **Supersedes / Superseded by:** — (completes FW-0103; extends
  [ADR-0263](0263-shaping-reward-in-microlitres.md)'s refusal to the cued
  task; follows [ADR-0264](0264-guards-shared-by-the-task-tabs.md)'s WP-4G5
  entry; refines [ADR-0191](0191-per-animal-reward-volume-from-daily-water.md);
  work package WP-4G12 of the shared guard package)

## Context

A rat's reward is written in `animals.json` as a volume (`reward_ul`, or a
daily target `daily_water_ml` the rig turns into a volume, ADR-0191). The rig
turns that volume into a valve opening time through `reward_calibration.csv`,
which has real measurements only for 10% sucrose at the centre port. Its one
water row is the original bench guess (`n_pulses 0`, a *seed* row).

When the liquid in the Session panel's Reward field had no measured curve,
the volume lookup fell back silently to the water seed row or a built-in
point, so 70 uL of "water" or "juice" armed 350 ms that nobody had checked.
Shaping refuses this since ADR-0263; Phase 3 did not (FW-0103). A volume the
curve turns into 0 ms or less also fell back silently to the Pulse field
(WP-4G5 kept that until this package).

Two more things came up while checking the code:

- A curve counted as *measured* when any one of its rows was measured, but the
  lookup also drew its line through that curve's seed rows. Measuring water at
  200 ms only would have made water "measured" while the 300 ms guess still
  shaped every water reward.
- Phase 3 re-sized the reward about 10 times a second from the Animal ID box
  and the Reward field. A run already fixes its width when it begins
  (ADR-0210), but the preview, a Restart and what Session Start saves (the
  manifest's `reward_policy`, the bundle's `config/phase3.json`) were worked
  out again from the screen, so a Reward field changed after arm could make
  Start record a width the run was not using. Shaping sizes once at arm.

## Decision

Owner decisions, 2026-12-10 (WP-4G12's chat):

- **Refuse the tick.** When Arm is ticked, Phase 3 sizes the rat's roster
  volume. If the port and liquid have no measured curve, or the curve gives no
  valve time above 0 ms, the tick is undone and an error box ("Arm Phase 3")
  shows the reason, in the words shaping uses, followed by "Phase 3 was not
  armed." This applies to an explicit `reward_ul` and to a volume derived from
  `daily_water_ml` alike, and also to a re-tick during a recording (the files
  are not re-read then, ADR-0248, but the reward is sized again). Before arm
  the reward line shows the same reason after a warning sign.
- **One sentence for both tabs.** `reward_volume.cannot_size_text` builds the
  refusal from `unmeasured_curve_text` / `no_positive_width_text` plus the
  advice; the tab only names the reward ("reward of rule 'prime'" in Rules,
  "reward for rat 600" in Phase 3). Rules' words do not change.
- **A typed valve time is not refused.** A rat with no roster volume arms on
  the Pulse field whatever the liquid; that path is unchanged, including that
  the field is read live while armed.
- **Keep the reward sized at arm.** A roster-sized width is kept from the
  tick until Arm is unticked, as shaping does. The run, a Restart, the preview
  and what Start saves all use it. While armed, if the Reward field names
  another liquid than the one the reward was sized for, the reward line warns
  ("The Reward field now says water, but this reward was sized at arm for 10%
  sucrose. Untick and re-tick Arm to size it again."). This is a warning, not
  a refusal (FW-0104 stays open). The daily water target (`water_target`,
  read by the Stop summary) is kept with the reward, so both name the same
  rat.
- **Start refuses a reward sized for another rat** (added after the package
  review). Arm can be ticked with the gate shut and the Animal ID box changed
  before the run begins; the run is then the new rat's, so ADR-0261's check
  passes, but the kept reward and water target are the old rat's. The tab
  remembers the rat it sized for and reports it in
  `StartChecks.reward_sized_for`; Start refuses when the box names another rat
  ("blocked: Phase 3 reward sized for 600 - re-arm for 601"), with the same
  rules for aliases and a blank box as ADR-0261. While armed, the reward line
  shows the same warning with "Untick and re-tick Arm before Start."
- **A re-tick during a recording can be refused** (confirmed by the owner
  after the review). It sizes the reward again, so if the Reward field now
  names an unmeasured liquid the tick is undone and the gate stays shut until
  the field is corrected and Arm ticked again.
- **Measured means measured rows only.** `reload_calibration` builds a curve
  that has at least one measured row from its measured rows only; a curve of
  seed rows only is kept as it is, for the fallback chain the water estimates
  and the Solenoid-test readouts use. This applies to both tabs and to the
  session summary's water figures.
- **The session summary is unchanged.** FW-0103 also proposed flagging a water
  estimate made on an unmeasured curve (still possible for a Pulse-field
  session on water, and for operator presses on the side ports, which have no
  curve at all). The owner chose not to: no summary version step.

## Alternatives considered

- **Let a `daily_water_ml` volume fall back to the Pulse field** - rejected by
  the owner: any volume from the roster needs a measured curve.
- **Mark unmeasured estimates in the summary** (a `curve_measured` flag,
  summary schema 11 -> 12) - rejected by the owner for now; the refusal stops
  the case that matters for a rat's water.
- **Keep re-sizing live after arm, and shut the gate when the reward can no
  longer be sized** - rejected by the owner in favour of keeping the reward
  sized at arm, which also makes Start's record agree with the run.
- **Also keep the Pulse field from arm** - rejected by the owner: no change
  for Pulse-field sessions.
- **Keep seed rows in a measured curve and record the gap** - rejected by the
  owner; with today's file the change has no effect (sucrose has no seed rows,
  water has only one).

## Consequences

- A Cohort 1 rat (600/601/602 on 10% sucrose, `reward_ul` 70, no preset)
  arms 365 ms as before; the trial header, manifest and bundle config are
  unchanged. This is the one deliberate change WP-4G12 makes to a Cohort 1
  session: only a liquid other than 10% sucrose is affected.
- An operator who forgets to set the Reward field to the liquid in the line
  (or puts in a new liquid) is stopped at Arm, with the fix named: correct the
  field, or measure the liquid with `reward_calibrate`.
- An unarmed tab whose rat cannot be sized publishes the Pulse field's width
  as "config"; Arm cannot be ticked then, so no run uses it.
- After arm, editing the Animal ID box no longer changes the reward width;
  Start refuses until Arm is re-ticked. During a recording the cue side still
  follows the box at a Restart or re-tick (recorded under FW-0104).
- Start has one more refusal for the operator to meet. It has the same title
  and the same fix ("untick and re-tick Arm") as ADR-0261's, so
  `docs/operator-runbook.md` widens that row and gains rows for the Arm
  refusal and the liquid warning.
- Gate 4-I's dry runs include one refusal from this package (shared guard
  plan, section 6).

## Evidence / links

- Tests: `tests/test_session_phase3_wiring.py` -
  `test_cohort1_rat_without_preset_arms_365_ms_and_saves_the_same`,
  `test_a_roster_volume_with_no_measured_curve_refuses_the_arm` (replaces
  WP-4G5's `test_a_liquid_with_no_measured_curve_is_still_sized_on_the_fallback`),
  `test_a_daily_water_volume_with_no_measured_curve_is_refused_too`,
  `test_no_roster_volume_on_water_arms_on_the_pulse_field`,
  `test_the_reward_sized_at_arm_is_kept_until_the_next_arm`,
  `test_a_volume_the_curve_turns_into_no_time_is_refused` (replaces
  `test_a_volume_the_curve_turns_into_no_time_uses_the_field`),
  `test_a_re_tick_during_a_recording_sizes_the_reward_again`,
  `test_rat_changed_between_the_tick_and_the_run_is_refused`;
  `tests/test_session_start.py` - `TestPhase3RewardAnimal`;
  `tests/test_reward_volume.py` - `TestMeasuredRowsOnly`,
  `TestCannotSizeText`. Rules' wording tests in `tests/test_rules_reward_ul.py`
  pass unchanged.
- FW-0103 (done), FW-0104 (cue-side line added).
- Plan: shared guard package, section 5, WP-4G12.
