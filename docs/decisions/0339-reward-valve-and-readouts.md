# ADR 0339: Flush the task valve and show session water from the delivery ledger

- **Status:** Accepted (dev; not a deployment approval)
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; valve choice confirmed by the owner
- **Affects:** `core/reward/{reward_calibration,reward_dispatcher,deliveries}.py`,
  `core/session/{port_counts,rig_readouts}.py`, `ui/{valves_cues_view,session_controller,experiment_control,rig_camera_layout}.py`
- **Supersedes / Superseded by:** Corrects the wire address in
  [ADR-0333](0333-setup-line-flush.md); replaces the echo-based water readouts
  in [ADR-0330](0330-camera-led-rig-view.md) and the water reset behavior in
  [ADR-0336](0336-classic-totals-start-to-stop.md).

## Context

At `8f94b9b` Setup named center R2 but selected `R22,5000`. The firmware
indexes both port and solenoid from zero. Port 2 is center, **column 1 is
R2** and column 2 is R3. A standard correct choice sent `R21,365`.

The board calls **all** host-requested R2 pulses `MANUAL`, including
automatic task rewards. Feeding `REWARD,2,MANUAL,365` into the old display
put about 70 µL under manual instead of automatic. Neither that label nor
the current calibration file is evidence of the session's request source
or the calibration in force at Start.

## Decision

- Reward delivery owns the mapping. The dispatcher and Setup both use
  `TASK_SOL = VALVES.index(TASK_VALVE)`. Flush uses the center port and
  commands `R21,5000` by default. Keep one activation per press, a separate
  1–5000 ms width, refusal during recording, Pause and incomplete Stop, and
  the Solenoid test's 365 ms reset at Start. No change to task commands,
  firmware, send permissions or maintenance recording.
- Reporting owns the estimates. Both views poll the Session panel for
  the same `reward_accounting.account` classification used at Stop. The
  ledger supplies the source and frozen volume for each sent reward.
  Neither a missing echo nor the two echoes of one command change that
  volume. Failed sends add nothing. Flag uncertain writes, pending writes
  and unknown volumes separately; label partial sums as known only.
  Without a readable ledger show unavailable, not a substitute estimate.
- Read a detached snapshot without waiting for a busy ledger or locking
  the dispatcher. Classify outside the lock, reuse the result until the
  Start count or ledger version changes, and retry a busy read next poll.
  After Stop show the closed account with its recorded animal until the
  next Start. Changing the next animal cannot relabel the estimate.
- Pulse echoes and rising lick edges stay diagnostic. The classic **Reset
  pulses** button and mode switch do not reset water. Delivery evidence,
  Stop summaries, daily accounting and saved formats do not change.

## Alternatives considered

- **Change the task to `R22`.** That would operate R3 instead of the
  calibrated reward spout, contradicting the confirmed valve choice.
- **Match by pulse width or infer source from timing.** Task and hand
  rewards can have identical widths. Echoes can be missing or ambiguous.
  The request source already exists in the ledger.

## Consequences

The command estimate and diagnostic pulse count can differ. Neither proves
flow or consumption. The estimate may briefly be unavailable during a
write. No screen refresh changes the session, a valve command or a record.
Synthetic checks cannot confirm physical routing or flow; those remain
part of the isolated hardware rehearsal before deployment.

## Evidence / links

- [System design §§7 and 10](../system-design.md#7-reward-delivery-and-water-accounting),
  [ADR-0308](0308-reward-events-and-volume-from-the-delivery-ledger.md),
  [firmware mapping](../../firmware/common/rig_config.h) and
  [host-command echoes](../../firmware/cue-guided-task/cue-guided-task.ino).
- `host/tests/test_session_day.py`: compare an actual simulated correct
  trial with Flush, verify locking and manual width, and compare both live
  displays with Stop across a paused press, animal change and next Start.
  `test_reward_accounting.py`, `test_valves_cues_view.py`,
  `test_experiment_control_solenoid.py`, `test_rig_readouts.py` and
  `test_camera_layout_wiring.py` cover the snapshot, volume states,
  valve selection, diagnostic counters and view wiring.
