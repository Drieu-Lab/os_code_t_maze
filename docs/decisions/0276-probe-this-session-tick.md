# ADR 0276: A "Probe this session" tick decides the probe for every rat

- **Status:** Accepted (the bundle `phase3.json`'s `enabled_field` /
  `enabled_source` record is superseded by ADR-0277)
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py`,
  `host/tmaze/core/phase3/phase3_config.py` (`with_probe_tick_used`,
  `PROBE_TICK_SOURCE`, two archive-only keys), `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** — (amends ADR-0275's "a session without a
  preset writes exactly what it did before" for the probe only); partly
  superseded by ADR-0277 (the bundle record)

## Context

The unrewarded probe block (ADR-0115-probe, 0134, 0233) runs when
`host/phase3.json` says `sequence.probe_blocks.enabled: true`. That file is
shared by every rat, and a cued preset (ADR-0274) may set the probe's window
and length but not whether it runs. Today the file says `true`, so every rat
gets a probe in every session.

The owner chooses probe days per rat, day by day (2026-12-08), so the choice
belongs on the screen for one session, not in a shared file or a roster cell.
The smaller Phase 4 plan's WP-4M5c asked one question: whether Cohort 1 (rats
without a preset) also gets the tick. The owner answered on 2026-12-11: yes,
and unticked by default for every rat. That is a deliberate change to a
Cohort 1 session, so the master plan's `animals.json` v6 contract and its
"Cohort 1 safety" rule were amended first.

## Decision

- **One tick, every rat.** "Probe this session" sits under the preset line on
  the Phase 3 tab and starts unticked. Unticked = no probe block, for every
  rat, with or without a preset. Ticked = the probe runs with the window and
  length from the rat's preset, or `phase3.json` when the preset leaves them
  out or there is none. `phase3.json`'s `enabled` no longer decides; whether a
  `false` there should switch probes off for all rats is left to WP-4M8 (the
  "Settings from: Files / Tab" switch).
- **Read at Arm, kept for the run.** A fresh arm takes the tick. The run keeps
  that value while armed, across a Stop while still armed (ADR-0060), through
  a paused untick and re-tick inside a recording (ADR-0210) and through a
  Restart (owner). The tick is greyed out while Phase 3 is armed and while a
  recording runs, because the bundle's `config/phase3.json` is written at
  Start; it then shows the run's value.
- **No carry-over (owner).** The tick goes back to unticked when the Animal ID
  box changes and after each Stop, applied as soon as nothing locks it. So it
  must be ticked again for each probe session.
- **A Start after Stop with Arm still ticked** continues the same run
  (ADR-0060 / 0066 / 0198): same schedule, seed, probe plan and limit clock,
  so that session keeps the run's probe choice and its bundle records it; the
  tick resets at the next untick of Arm. Resetting only the recorded value at
  Stop would make that bundle contradict its run, and refusing such a Start
  would reset the session limit in the ADR-0198 recording-restart case. The
  owner approved this for now (2026-12-11, after the review) and asked for a
  separate package, WP-4M9, to redesign that Start.
- **Shown.** The preset line, the preview, the sequence readout and the
  probe-start line follow the tick; the probe-start line reads "Probe: off
  (Probe this session is not ticked)" when it is off.
- **Recorded, every session.** The bundle's `config/phase3.json` holds the
  tick as armed in `sequence.probe_blocks.enabled`, `phase3.json`'s own value
  in `enabled_field`, and `enabled_source: "tab:probe_this_session"`, the
  pattern of ADR-0223 / 0243 / 0275. Both keys are archive-only (allowed in a
  bundle copy, refused in the live file). The trial file already writes its
  `# probe_blocks` header line only when the probe is on. No version number
  changes.

## Alternatives considered

- **Cohort 1 keeps `phase3.json`'s value (tick greyed for rats without a
  preset).** No change to Cohort 1. Not chosen by the owner, who wants probe
  days chosen per session for every rat.
- **Cohort 1's tick starts at `phase3.json`'s value (ticked today), recorded
  only when changed.** Cohort 1 sessions would stay identical unless someone
  unticked. Not chosen by the owner.
- **A roster cell for probe days.** The wrong place for a daily choice (plan).
- **Let a Restart read the tick again.** Would let a forgotten tick be fixed
  inside a recording, but the run's settings would then change mid-recording;
  the owner chose to keep the first Arm's value.
- **Reset the tick after every arm.** Stricter, but a re-arm of the same rat
  before Start would lose a deliberate tick.

## Consequences

- From Gate 4-I, a Cohort 1 session has no probe unless the operator ticks the
  box before Arm. With the tick on it arms and saves what it did before plus
  the two recording keys: `host/tests/test_phase3_presets_wiring.py` compares
  that run against `fixtures/phase3_no_preset_golden.json` with exactly those
  two keys added, and checks the tick-off run.
- A forgotten tick cannot be fixed after Start: the mid-session probe button
  (ADR-0137) only appears when the probe was on at Arm. The runbook says what
  to do.
- Typing the Animal ID after ticking the probe unticks it; the runbook says to
  tick it after typing the ID.
- Water: the probe block (the trigger trial plus its trials) is outside the
  session limit, which counts normal scored trials only (ADR-0205), so a
  probe-off session gives no more maximum water than a probe session; a probe
  session just runs longer (owner, 2026-12-11). Only a session ended by the
  time limit before the trial limit can earn a little more without the probe.
- If `phase3.json` had no `probe_blocks` section, a ticked probe would run on
  the built-in default window and length; today's file has the section.
- Gate 4-I's Cohort 1-style dry run is done once with the tick on and once
  off.

## Follow-up: presets for rats 600 and 601

In the same chat (owner, 2026-12-11) `host/phase3_presets.json` got presets
`600` and `601`, read from their sessions of 2026-12-04 to 12-09 (all alike:
AM noise 32 / 2 Hz, probe 10 trials starting in 40-100, limit 120 trials /
60 min). They hold no probe on/off; the tick above decides. They take effect
only when the owner names them in the rats' roster cells (Gate 4-I). From
then on those rats' bundles carry the preset records, Start is blocked if the
presets file changes after Arm, and a later `phase3.json` edit to a value the
preset sets no longer reaches them (ADR-0275).

## Evidence / links

- Smaller Phase 4 plan, WP-4M5c entry and its owner decisions (2026-12-11);
  master plan to-do `wp-4m5c-probe-tick`, the amended v6 contract and Phase 4
  "Cohort 1 safety" rule; the open question added to WP-4M8; the new package
  WP-4M9 (master plan row 14b) from the review.
- Tests: `host/tests/test_phase3_presets_wiring.py` (`ProbeTickTest`, the
  golden comparison), `host/tests/test_phase3_config.py`
  (`test_probe_tick_record_keys_pass`),
  `host/tests/test_session_phase3_wiring.py` (probe-start readout).
