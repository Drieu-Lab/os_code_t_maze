# ADR 0238: Count only rewards that were sent, and convert pulses on the liquid actually in the line

- **Status:** Accepted
- **Date:** 2026-12-04
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/reward/reward_dispatcher.py`,
  `host/tmaze/core/reward/reward_volume.py`,
  `host/tmaze/core/session/session_summary.py` (schema 8 -> 9),
  `host/tmaze/core/protocol.py` (`reward_port_from`),
  `host/tmaze/ui/phase3_controller.py`, `host/tmaze/ui/session_controller.py`,
  `host/tmaze/ui/experiment_control.py`; tests in `host/tests/`
  (`test_reward_dispatcher`, `test_reward_volume`, `test_session_summary`,
  `test_protocol`, `test_session_phase3_wiring`,
  `test_experiment_control_solenoid`). Handover plan package WP-1A.
- **Supersedes / Superseded by:** — (tightens ADR-0054/0122 (shared reward
  dispatcher) and ADR-0091 (reward calibration curve); keeps ADR-0084
  (operator water attributed at its source))

## Context

The PC talks to the Arduino through the broker with `RigClient.send()`. When
the broker connection has dropped, `send()` does not raise an error; it
returns `False`. Several places ignored that return value:

- **The reward dispatcher** (`RewardDispatcher._do_send`) called `send()` and
  reported the reward as fired whatever it returned. Phase 3 then counted the
  reward, its volume and its timestamp even though no command left the PC.
- **Phase 3's fallback path** (`_dispatch_fire` with no dispatcher wired, as in
  tests and bench runs) did the same.
- **Manual solenoid buttons** in Experiment Control counted operator water
  (ADR-0084) on click, before knowing whether the command was sent.
- **Stopping a tone.** All five places that send `CUE_OFF` cleared
  `_active_cue` (the "a tone is playing" flag) and logged the stop time
  whether or not the command went out. The firmware ignores a new `CUE_ON`
  while a tone is still playing (`firmware/PROTOCOL.md`), so a lost `CUE_OFF`
  could make the next trial's cue silently do nothing while the log claimed
  the old tone had stopped.

Separately, pulse-to-volume conversion (`reward_volume_ul` /
`pulse_ms_for_volume`, ADR-0091) took `port` and `liquid` as optional
arguments defaulting to the central port and 10% sucrose. Callers that forgot
them silently got sucrose-at-centre numbers:

- the session summary estimated all water as central-port sucrose;
- the Rig-view reward tally ignored which port a REWARD echo came from and
  which liquid the Session panel's "Reward" field names;
- the Phase 3 readout and the auto reward-pulse resolution never passed the
  liquid either.

For Cohort 1 this happened to be correct: the Reward field holds
"10% sucrose", which normalises to the same `sucrose_10pct` curve as the
default. As soon as a rat runs on water, or a side port fires, the numbers
would have been quietly wrong.

Finally, the manual solenoid panel opened at 150 ms (`DEFAULT_PULSE_MS`).
That matched nothing else: the firmware's reward default is 300 ms
(`DEFAULT_REWARD_PULSE_MS`), and Cohort 1 is rewarded at 365 ms.

## Decision

1. **A send that returns `False` is a failed send everywhere a reward or cue
   is concerned.** `RewardDispatcher._do_send` returns
   `send(cmd) is not False`. `None` still counts as sent, because older send
   functions and test doubles return `None`. A raised exception also counts as
   failed. The Phase 3 no-dispatcher fallback checks the result too. A failed
   prime or top-up logs no reward, no volume and no reward timestamp. Instead
   it writes an `auto:send_failed` note ("Reward prime send failed ... no water
   counted") and adds one to the `send_fail` counter on the Phase 3 status
   line, so a correct trial with a blank reward column has a recorded reason.
2. **Manual fires are attributed only after a successful send.** The new
   module-level helper `fire_solenoid(send, port, sol, ms, *, reward_sol,
   on_reward_fire)` in `experiment_control.py` sends first and calls
   `on_reward_fire(port, ms)` only if the send worked and the solenoid is the
   reward spout. If the send fails, a red line under the panel reads
   "R{port}{sol} NOT SENT (broker link down) - no pulse, no water counted".
3. **A failed `CUE_OFF` is retried before any new cue.** All five live
   `CUE_OFF` sites go through `Phase3ControlView._cue_off()`. On success it
   clears `_active_cue` and, where the site logs a stop, records
   `choice_cue_off_iso` / `return_cue_off_iso`. On failure it leaves the cue
   flagged and marks the stop as owed (`_cue_off_pending`). It also writes one
   `auto:send_failed` note per failure episode. Every following frame retries
   (`_retry_cue_off`). While the stop is owed, no new `CUE_ON` is sent; the
   withheld cue is noted as not sent, like any dropped cue, and the trip
   scores as uncued. The stop time is logged when the retry gets through.
   If Skip, Repeat, Back, Restart or a firmware reset interrupts the trial
   while a stop is still owed, the retry continues but the owed stop time is
   dropped. It belonged to the interrupted attempt and must not land on the
   re-run row. `close()` is left alone; tearing down the session is WP-1B's
   scope.
4. **`port` and `liquid` are required keyword-only arguments** of
   `reward_volume_ul` and `pulse_ms_for_volume`. Forgetting them is now a
   `TypeError`, not a silent sucrose-at-centre answer. Each caller passes:
   - Phase 3: `config["reward"]["port"]` and the shared dispatcher's
     `active_liquid`;
   - the Rig-view tally: the port in the REWARD echo (`protocol.reward_port_from`)
     and the active liquid;
   - the session summary: the values below.
5. **Session summary schema 8 -> 9.** `build_summary` requires `reward_liquid`
   and `reward_port`, which are also written to the summary. Manual pulses
   become `(port, ms)` pairs, so each is converted on its own port's curve.
   The text summary gains a line `Reward: <liquid> at the <port> port`.
6. **The manual panel opens at `MANUAL_PULSE_MS = 365` ms**, in
   `experiment_control.py`. This is Cohort 1's task reward (70 µL of 10%
   sucrose at the centre port, set in `phase3.json`), so one default click on
   the reward spout is one reward. It replaces `DEFAULT_PULSE_MS = 150`. On the
   current central sucrose curve, one default click now gives about **70 µL
   instead of about 21 µL**. The same box sets the drain and rinse pulses, so
   their default grows by the same factor. Operators used to the old default
   should check the pulse box before clicking. The water records are right
   either way, because the width actually fired is what gets counted. A test
   (`ManualPulseDefaultTest`) reads the committed calibration and fails after
   a recalibration moves 365 ms away from 70 µL, so the constant gets
   re-picked then.
7. **Left and right manual fires are counted by their real port.** Only the
   central port is calibrated, so a side-port pulse falls back to the in-code
   point (60 µL per 300 ms, ADR-0091's fallback curve). This is a rough
   number, not a measurement. Calibrate the side ports if side-port water
   starts to matter.

## Alternatives considered

- **Leave `port`/`liquid` optional and fix only the known callers.** This was
  rejected because the bug class is "a caller forgot". A required argument
  turns the next forgotten caller into a test failure instead of a wrong
  number.
- **Clear the cue flag on a failed `CUE_OFF` and hope the next `CUE_ON`
  works.** This was rejected because the firmware ignores `CUE_ON` while a
  tone plays, so the next cue would be silently lost and the log would claim
  a stop that never happened.
- **Retry `CUE_OFF` a fixed number of times inside the same frame.** This was
  rejected because a dropped broker link does not come back within
  milliseconds, and blocking the frame loop would stall tracking. Retrying once
  per frame costs nothing and stops as soon as the link returns.
- **Keep the 150 ms panel default.** This was rejected because the panel
  should open at the pulse the rig actually uses for a reward, so a "give one
  reward" click means one reward.
- **Open at the firmware's 300 ms (`DEFAULT_REWARD_PULSE_MS`).** This was
  rejected because Cohort 1 is rewarded at 365 ms (70 µL), not 300 ms, so
  300 ms isn't one reward either.
- **Read the width live from Phase 3's resolved reward pulse.** This was
  deferred. It would follow per-animal `reward_ul` automatically, but it
  couples the solenoid-test bar to Phase 3's state for a box that also drives
  drain and rinse.
- **Count side-port manual fires as central-port volume.** This was rejected
  because it would hide the side-port fires behind the wrong port. The
  fallback point is wrong in a visible, documented way.

## Consequences

- Rewards and operator water in the trial log, the Phase 3 readout and the
  session summary now count only pulses whose command left the PC. The
  Rig-view tally already counted firmware echoes, so it was already right.
- **Cohort 1 numbers do not change.** The Reward field is "10% sucrose" and
  the reward port is the centre, so every conversion uses the same curve as
  before. `TestCohort1Parity` in `test_reward_volume.py` pins the values
  (for example 150 ms -> 21.0 µL, 300 ms -> 55.67 µL, and 70 µL -> 365 ms).
- Summary readers that need v9 fields must check `schema_version >= 9`; v8
  summaries have no `reward_liquid` / `reward_port`.
- If the broker link drops during a cue, later trips are uncued until it
  returns, and each withheld cue has a send-failed note. That is the honest
  outcome: those trials had no cue.
- **Changing the Reward liquid mid-session.** The live Phase 3 total and the
  Rig-view tally convert each pulse on the liquid in use when it fired. The
  session summary, though, only has pulse widths. It recomputes all task and
  manual water on the liquid in the Reward field at the end, and records that
  one liquid as `reward_liquid`. If the liquid changes mid-session, the
  summary's water figures are on the final liquid only. Per-pulse liquid
  records would be needed to fix this, and liquid changes mid-session are not
  part of the protocol.
- **Not done here:**
  - Showing the operator a failed *reward* send in the Phase 3 panel (the
    note is in the session log and the status-line counter goes up, but
    nothing turns red) is added to the handover plan's WP-3B2 scope.
  - `reward_calibration.csv` is not yet copied into session bundles, so a
    bundle cannot prove which curve converted its pulses. That is WP-3C4.
  - `Phase3ControlView.close()` still clears the cue without checking the
    send (WP-1B).
  - Rules mode's own no-dispatcher fallback (`rules_view.py`) still ignores
    the send result. On the rig, Rules mode always has the dispatcher, which
    now reports a failed send, so only test setups use that path.
  - The other conflicting reward-pulse defaults from review finding B-04 are
    unchanged: the firmware uses 300 ms, `phase3_task.py` 500 ms, and
    `phase3.json` 365 ms. This package only replaced the 150 ms panel
    constant.

## Evidence / links

- `RigClient.send` returns `False` on a dropped socket:
  `host/tmaze/io/rig_client.py`.
- The firmware ignores `CUE_ON` while a tone is playing:
  `firmware/PROTOCOL.md`.
- Regression tests:
  - `test_session_phase3_wiring.py`:
    - `test_failed_cue_off_keeps_cue_flagged_and_retries_before_new_cue`
    - `test_repeat_during_owed_cue_off_does_not_stamp_the_rerun_row`
    - `test_failed_reward_send_logs_no_reward_without_dispatcher`
    - `test_failed_reward_send_logs_no_reward_through_dispatcher`
    - `test_delivered_reward_is_counted_on_the_active_liquid`
  - `test_reward_dispatcher.py`: `test_send_returning_false_reports_not_fired`
    and related tests.
  - `test_experiment_control_solenoid.py`.
  - `test_session_summary.py`: `TestRewardLiquidAndPort`.
  - `test_reward_volume.py`: `TestPortAndLiquidRequired` and
    `TestCohort1Parity`.
- Handover plan package WP-1A
  (`handover_review_phased_implementation_plan`).
