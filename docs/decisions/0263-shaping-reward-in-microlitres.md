# ADR 0263: Shaping rewards are sized in microlitres from the rat's roster at arm

- **Status:** Accepted
- **Date:** 2026-12-09
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/rules_engine.py` (`resolve_rule_rewards`,
  `apply_rule_rewards`, `describe_rule_rewards`, `rule_reward_ul`, the editor
  field `reward_ul`), `host/tmaze/core/reward/reward_volume.py`
  (`has_measured_curve`), `host/tmaze/core/session/session_start.py`
  (`rules_animal_mismatch_refusal`, `rules_files_changed_refusal`),
  `host/tmaze/ui/rules_view.py` (arm step, reward line, gate),
  `host/tmaze/ui/session_controller.py` (`_start_session`),
  `host/tmaze/ui/task_view.py`, `host/rules.json`,
  `docs/config-reference.md`, `docs/records-schema.md`,
  `docs/operator-runbook.md`
- **Supersedes / Superseded by:** — (extends [ADR-0191](0191-per-animal-reward-volume-from-daily-water.md),
  [ADR-0248](0248-reload-roster-and-calibration-at-arm.md) and
  [ADR-0261](0261-start-refuses-a-rat-phase3-was-not-armed-for.md) to Rules
  Shaping; work package WP-4M2)

## Context

The cued task (Phase 3) gives each rat the volume in its roster entry: the
`reward_ul` in `animals.json` (ADR-0191), turned into a valve opening time
through the measured reward calibration (`pulse_ms_for_volume`, then rounded to
the 5 ms step, `round_pulse_ms`). 70 uL of 10% sucrose at the centre port is
365 ms.

Shaping (Rules tab, Phases 1-2) did not: each rule in `host/rules.json` gave a
valve time, `pulse_ms`, and all three shipped profiles said 300 ms - about
56 uL of sucrose, not the 70 uL the rats get in the cued task. The volume a rat
got therefore changed between shaping and the cued task, and changing it meant
working out a millisecond figure by hand. The owner asked for shaping to take
the volume from the rat's roster, as the cued task does.

Two more facts shaped the design:

- The calibration lookup falls back silently - to another liquid's curve, or
  to a single built-in point - when the exact (port, liquid) has no measured
  rows. The committed table has measured rows for central 10% sucrose only;
  its water row is an unmeasured seed. Only 10% sucrose is in use.
- The Rules tab builds its engine when the profile is loaded, changed, saved
  or reloaded - not when "Arm rules" is ticked. The Animal ID box can change
  between arming and Start.

## Decision

- **The volume, in order of precedence** (owner, 2026-12-09), resolved for each
  enabled rule when "Arm rules" is ticked:
  1. the roster `reward_ul` of the rat in the Animal ID box (`animals.json`,
     re-read at the arm, as Phase 3 does under ADR-0248);
  2. else the profile rule's own `reward_ul` (the shipped profiles now give
     `reward_ul: 70` in place of `pulse_ms: 300`);
  3. else the rule's typed `pulse_ms`, used as is (template defaults 150 ms for
     `prime_and_lick_topup`, 300 ms for `well_reward_with_excursion`).

  The roster wins even over a rule that gives only `pulse_ms`. Within one
  rule, `reward_ul` wins over `pulse_ms`, and the ignored width is shown and
  recorded. `daily_water_ml` is not used by shaping (it sizes the cued reward
  under the session cap, which shaping has no use for).
- **Same conversion as the cued task**: `pulse_ms_for_volume` then
  `round_pulse_ms`, for the port of the rule and the liquid in the line (the
  Session panel's Reward field, as pushed to the shared reward dispatcher).
- **A volume needs a measured curve** (new `reward_volume.has_measured_curve`):
  rows with `n_pulses > 0` for that exact port and liquid. Otherwise the arm is
  refused with a message and "Arm rules" unticks itself - no fallback to the
  water seed row or to the built-in point. A typed `pulse_ms` needs no curve.
- **What the operator sees**: a line under the Arm box, e.g. "Reward 70 uL =
  365 ms (roster, rat 600; 10% sucrose, center port)". It is shown in orange
  whenever the reward is not the rat's roster volume (profile default, typed
  width, or a roster that could not be read).
- **What is recorded**: a `reward_sized` row per rule in the rules log (only
  when a session is recording), and a `rewards` list in the manifest's
  `provenance.rules` (rule, port, volume, width, source, liquid, rat, ignored
  width). No manifest schema step: the item is additive and readers ignore
  unknown keys (owner).
- **The firing gate** stays shut until the rewards are sized ("gated: reward
  not sized"), so a tick that skipped the arm step cannot fire a width of 0 ms
  or a stale one.
- **Session Start refuses**, in Rules Shaping mode only, when the Animal ID box
  differs from the rat the rules were armed for (compared through the roster,
  as ADR-0261 does for Phase 3), and when `animals.json` or
  `reward_calibration.csv` changed since the arm (as ADR-0248 does for Phase 3).
  No "start anyway": the session would record another rat's volume.
- A re-arm while a session is recording does not re-read the two files, so a
  session keeps the roster and curve it started with (as Phase 3). The first
  arm since the program opened reads them even during a recording: a session
  started unarmed ("start anyway") has no roster in memory yet, and the rat
  would otherwise get the profile's volume. The Start checks above cannot
  catch that arm, since Start has already happened.
- The rule editor gains a `reward_ul` field; a value that is not a positive
  number is refused when saving. A blank box still means "not set", as for
  every other field.

## Alternatives considered

- **Volume in the profile only** (the first version of this package) - dropped
  by the owner the same day: the cued task reads the rat's roster, and two
  places to set one rat's reward invite a mismatch.
- **Convert at load instead of at arm** - rejected: the roster and the liquid
  can change after the profile is loaded, and the cued task sizes at arm.
- **Fall back to another curve or the built-in point** - rejected: the reward
  would silently be the wrong volume; refusing is visible and fixable.
- **Typed `pulse_ms` wins over the roster** - rejected by the owner: the rat's
  roster volume should be what the rat gets wherever it runs.
- **Ask "start anyway?" for another rat** - rejected, as in ADR-0261.

## Consequences

- One number per rat - its roster `reward_ul` - now sets its reward in shaping
  and in the cued task. Cohort 1 (all 70 uL) gets 365 ms instead of 300 ms in
  shaping, about 14 uL more per reward.
- Lick top-ups give the same volume as the first reward, so the most a Phase 1
  well visit can give grows accordingly (prime plus three top-ups: up to
  280 uL at 70 uL). The owner was told.
- The operator must re-arm the rules for every rat (Start refuses otherwise),
  as for Phase 3.
- A rule with only `pulse_ms` on a rat with a roster volume fires the roster
  volume; its typed width is shown as ignored.
- Running shaping with a liquid that has no measured curve (water, a new
  liquid) needs that liquid measured first, or a `pulse_ms`-only profile for a
  rat with no roster volume.
- Not changed here and recorded as future work: the cued task and the summary's
  water estimate still fall back silently when no curve is measured
  (FW-0103); the Reward field stays editable after arm and during a recording,
  so the liquid in the line can differ from the one the reward was sized for
  (FW-0104).
- A Phase 3 session is not affected: none of the new checks run in Phase 3
  Cued mode.

## Evidence / links

- Tests: `host/tests/test_rules_reward_ul.py` (70 uL of sucrose = 365 ms = the
  cued task's width; precedence and sources; refusals; both keys; the shipped
  `rules.json`; the new Start refusals), `host/tests/test_session_rules_wiring.py`
  (roster rat, dummy rat `000` in orange, liquid without a curve unticks Arm,
  another rat refused at Start, a roster saved after arm blocks Start, a Phase 3
  Start unaffected, manifest `rewards`).
- Calibration: `host/reward_calibration.csv` (central 10% sucrose, measured
  2026-08-11) and its figure in the records repo,
  `rig-hardware/reward_calibration/`.
- Plan: Phase 4 smaller plan, WP-4M2 (`wp-4m2-shaping-ul`), owner decisions of
  2026-12-09.
