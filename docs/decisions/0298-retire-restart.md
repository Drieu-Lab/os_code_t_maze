# ADR 0298: Retire in-session Restart

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline
- **Affects:** WP-DC06c, Trial controls, Phase 3 controller, operator runbook
- **Supersedes / Superseded by:** Supersedes the Restart button of ADR-0058 and
  the Restart limit choice and earlier-runs water of ADR-0262; extends
  [system design §3](../system-design.md) ("No Restart within a session").

## Context

The cued task had a **Restart** button. During a recording it threw away the
current run, regenerated the schedule at trial 1 and wrote a second trial file
tagged `_r1`, `_r2`. A pop-up then asked whether the session limit started
fresh or kept counting. One recording could therefore hold several runs, two
correct trials across a Restart gave two reward pulses but one correct trial in
the registry (R6), and a fresh limit let a rat earn more water in one recording
than the limit allows. Stop then Start already gives a fresh run with its own
folder, preview, schedule and limit.

## Decision

Remove Restart from the live path: the button, its enable rule and tooltip,
the confirm and limit pop-ups, `restart_session`, the `restart` and
`restart_keep_cap` commands, the `_r<n>` file tag, the carry-over of earlier
runs' water and the limit-anchor choice. One recording is one run. A stray
queued `restart` command is ignored like any unknown command. The cap budget
is anchored at Start and the recording's water is that run's water.

Keep every reader of historical Restart evidence: the session summary's
`earlier_runs` water, the task summary field, the bundle audit and the
historical-settings reader for `_r1` files. The Start-time note that names an
earlier session's "before a Restart" water also stays. Messages that told the
operator to "Restart to apply" settings changed while disarmed now say Stop,
then Start.

## Alternatives considered

- **Keep Restart but always keep the limit:** still allows a second file and
  split run inside one recording.
- **Leave the command in the controller and only hide the button:** keeps an
  unreachable path that tests would have to keep alive.

## Consequences

An operator who presses the wrong trial, or whose rat needs a fresh start, now
stops and starts a new recording. New recordings never contain `_r<n>` trial
files. No reward size, timing or cohort 1 setting changes. Arm remains until
DC06d.

## Evidence / links

- [System design §3](../system-design.md), [runbook](../operator-runbook.md).
- `test_session_phase3_wiring.py` (no Restart entry point; Stop then Start is
  a fresh run and limit), `test_session_day.py` (two recordings, one pulse
  each, audited), `test_trial_control_bar.py`, `test_experiment_control_shutdown.py`,
  `test_historical_settings.py` and `test_session_summary.py` (historical
  Restart evidence still reads).
