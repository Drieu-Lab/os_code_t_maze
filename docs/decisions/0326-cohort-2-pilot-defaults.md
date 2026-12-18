# ADR 0326: Allow one Habituation lick top-up and use 2/32 Hz for the AM pilot

- **Status:** Accepted
- **Date:** 2026-12-18
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/rules.json`, `host/phase3_presets.json`, pilot preview,
  saved settings and operator checks (WP-DC04P correction before WP-DC16)
- **Supersedes / Superseded by:** Amends the starting values in
  [ADR-0290](0290-pilot-procedures.md), not the procedure or timing rules.

## Context

The owner confirmed two changes to the December 15 pilot defaults on
December 18. Habituation should reinforce the link between licking and
delivery after both kinds of reward. The auditory AM pilot should use the
same slow and fast modulation rates as Cohort 1. The earlier pilot had no
lick top-ups and used 24/32 Hz.

## Decision

- In `pilot_habituation` set `first_reward_max_topups` and `max_topups`
  to **1**. Allow one extra delivery on an eligible lick during the free
  reward visit and one during each earned reward visit. Further licks in
  that visit cannot earn more. Keep the usual 70 µL of 10% sucrose per
  delivery, existing timing checks and 20-minute limit. The top-up adds
  to the estimated water, not the event count.
- In `pilot_auditory_am` set `am_slow_hz` to **2** and keep `am_fast_hz`
  at **32**. Keep the pilot key, side mapping rules, probes and limits.
  The tones pilot stays at 4/8 kHz.
- Preparation reads these adjustable values from the selected procedure.
  Guided and Independent retain zero top-ups. No changes to legacy profiles,
  Cohort 1 presets, the base cued task, animal assignments or existing records.

## Alternatives considered

- Change the general rule defaults: this could alter other procedures.
- Reuse a Cohort 1 preset: matching frequencies do not make two procedures
  interchangeable. A separate key preserves the pilot's settings and history.

## Consequences

At the supplied volume, a reward plus one top-up requests 140 µL in total.
This is not a measurement of consumption. Use the saved settings to identify
the rates and top-up limits of an earlier session, including the 24/32 Hz
cases in the [migration rehearsal](0325-gate-4-i-migration-and-rollback.md).
At Gate 4-I use `000` to check the two AM sounds and actual valve responses
to eligible and repeated licks. Simulated commands cannot verify either.

## Evidence / links

- [System design §5](../system-design.md#5-experimental-configuration-and-settings-ownership)
  and [operator checks](../operator-runbook.md#4-task-setup-task-tab).
- `host/tests/test_session_rules_wiring.py` checks repeated licks, commands,
  delivery history, pulse totals and event counts across all three phases.
- `test_session_plan.py`, `test_phase3_presets_wiring.py`,
  `test_phase3_settings_from_wiring.py`, `test_session_day.py`,
  `test_plan_record.py` and `test_migration_rehearsal.py` cover the sound
  pair, both mappings, repeats, saved evidence and legacy inputs.
