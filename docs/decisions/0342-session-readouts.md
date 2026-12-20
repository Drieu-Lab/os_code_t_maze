# ADR 0342: Show the recording's identity and outcome on Rig and Metrics

- **Status:** Accepted
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `session_controller`, `rig_readouts`, `rig_camera_layout`, `metrics_tab`, Metrics wiring in `experiment_control`
- **Supersedes / Superseded by:** —

## Context

At `8f94b9b`, the header could say video was off after the operator started
a segment, or that behavior was saved after a serial write fault. Stop reset
the controls to experimental defaults and made an unsaved bench test look
saved. Editing Animal ID could relabel a running session. Metrics could
show one rat's cued trials under another rat's Free Recording controls.
Trainer could start with the last person's initials even under a profile.

## Decision

**Session control owns identity.** Display the accepted animal, stage and
Trainer from Start. A profile supplies the editable initial Trainer. Only a
successful Start without a profile remembers Trainer for shared launches.
An override still goes into `config/session_meta.json`; it never changes
the profile, roster ownership or recording destination.

**Recording owns coverage and failures.** Rig and Metrics read the same
session facts. Use the current request, the session's own segment and
writer health, not the Start checkbox. An open file with zero saved frames
is still starting. Use the fault policy's stall interval. Keep a warning
for lost or unclean segments even after filming resumes. A deliberate
video-off interval alone is not a loss. Report a lost behavioral record as
incomplete even if a later write succeeds. A redraw cannot cause a halt.

Keep the final outcome in memory after the writers close, before releasing
the task and resetting the controls. A pending Stop still offers Stop and
never announces a successful session. Label the last result separately
until the operator changes animal or chooses the next procedure. Both
Metrics plots use the published cued snapshot only for the corresponding
recording: its activation time must fall within the session, and after
Stop it must be final. Return no table for Free Recording or Shaping.

Label the shaping limit count **Reward events**. It includes the initial
free reward; the separate benchmark concerns earned rewards only.

## Alternatives considered

- **Read the current controls on each refresh.** They express the next
  plan, not the recording that just closed or a writer's condition.
- **Clear the cued controller on Stop.** This loses the final results.
  Qualifying the Metrics input leaves the task and its other readers alone.

## Consequences

The last result is a display, not a new record or a check of files on disk.
No task, recovery, counting, recording format or registry rule changes.
The shared Trainer preference no longer follows profiled launches.

## Evidence / links

- [System design](../system-design.md), §§3–4, 6, 8–10; ADRs 0316, 0319,
  0320, 0321, 0330, 0332 and 0338.
- [Synthetic session readout tests](../../host/tests/test_session_readouts.py):
  from `host/`, `python -m unittest tests.test_session_readouts`.
