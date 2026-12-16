# ADR 0307: One delivery ledger and the uncalibrated-valve toggle

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/reward/deliveries.py` (new: the ledger, the
  valve book and the bundle file), `host/tmaze/core/reward/reward_dispatcher.py`
  (`manual`, ledger rows, `send_uncertain`), `host/tmaze/io/rig_io.py`
  (`last_send_uncertain`), `host/tmaze/ui/session_controller.py`
  (`operator_press`, toggle, valve echoes), `host/tmaze/ui/experiment_control.py`
  (`press_solenoid`, Solenoid-test panel), `host/tmaze/ui/phase3_controller.py`
  and `host/tmaze/ui/rules_view.py` (echo stamping, uncertain sends),
  `host/tmaze/core/session/manual_pulse_log.py` (schema 2),
  `host/tmaze/core/session/session_summary.py` (unknown-volume pulses),
  `host/tmaze/core/session/bundle_audit.py` + `bundle_audit_inputs.py`
  (`deliveries` check), `host/tmaze/core/phase3/bundle_format.py` (format 11)
  (WP-DC09b)
- **Supersedes / Superseded by:** Supersedes the 0.5 s `SOL`-echo match of
  [ADR-0257](0257-manual-pulse-file-in-the-bundle.md) and the "first reward
  echo stamps the prime" rule of
  [ADR-0165](0165-firmware-clock-twins-for-cue-and-reward.md) /
  [ADR-0256](0256-reward-echoes-and-legacy-folder.md). Completes the manual
  part left open by [ADR-0306](0306-declare-the-liquid-in-each-reward-valve.md).
  Closes FW-0098. Resolves the manual-evidence part of the
  DC05c-MANUAL-LIQUID finding; its reporting part (the session registry's
  `manual_reward_ml` and the daily totals) stays open for WP-DC10b.

## Context

The rig opens a reward valve from two places: the task (Phase 3 or Rules,
through the reward dispatcher) and the operator's Solenoid-test buttons. Each
had its own bookkeeping. The manual path took its liquid from the center
port's session liquid, whatever valve was pressed, so a press on an
undeclared or uncalibrated valve was counted as sucrose water
(DC05c-MANUAL-LIQUID). The manual echo match took any `SOL` line on that
valve within 0.5 s, so a task reward could lend its time. Phase 3 stamped
`reward_cmd_fw_ms` from the first reward echo after the prime; if the prime's
echo was dropped, a top-up seconds later stamped it instead (FW-0098). A
socket error during a write was treated as "not sent" although the bytes may
have reached the board.

The firmware echoes each `R` command as `SOL,<port>,<sol>,<ms>`, and R2 also
as `REWARD,<port>,MANUAL,<ms>`. Either line can be dropped, and neither
carries a command id.

## Decision

- **One ledger of valve commands per session** (`deliveries.py`). Task and
  manual sends both open a row before the write and close it after:
  `sent`, `uncertain` (the write raised mid-way), `failed` (nothing reached
  the socket), `stopped` (Stop or a recording failure refused it at send
  time) or `backstop` (the dispatcher held a too-soon task reward). The
  bundle writes it as `task/deliveries_<id>.csv` (manifest stream
  `deliveries`). Format 11.
- **An echo is credited only when exactly one command fits**: same port,
  valve and width, sent no later than the echo arrived and within
  **1.0 s**. Two candidates → `ambiguous`, none → counted as an unmatched
  echo; nothing is guessed. A `SOL` and a `REWARD` line with the same
  firmware time and width are one echo, so either one alone still credits.
  The window starts when the write returns. A command is closed `none` only
  once a serial line received more than the window later has been handled,
  so a host that reads an on-time echo late still credits it.
- **Phase 3 stamps `reward_cmd_fw_ms` only from the prime's own row.** A
  top-up (Phase 3, Rules, or a free reward's top-up) shares its reward's
  event number but cannot stamp it (FW-0098). Refused, rate-limited and
  failed commands get no event. An uncertain prime is still credited if
  its echo arrives: the trial then shows no counted reward but a
  `reward_cmd_fw_ms`, which is evidence the valve was commanded.
- **An uncertain write is never retried.** The dispatcher reports
  `send_uncertain`; Phase 3 cancels the prime and Rules counts that reward
  as spent. The audit allows one extra R2 echo per uncertain write.
- **Manual presses use one permission path** (`SessionControlView.operator_press`):
  checked when pressed and again at the socket. Allowed while paused;
  refused after Stop starts or once a recording file has failed. Drain and
  rinse are always allowed and never count as water.
- **Uncalibrated reward valves are off by default during a recording.**
  Only R2 can be calibrated (ADR-0306: only R2 sizes or estimates water):
  it must hold a declared liquid with measured R2 rows for that port and
  liquid in the calibration frozen at Start. R1, R3 and every other R2 are
  uncalibrated (owner, 2026-12-16). In Phase 3, Rules and Free Recording
  (not Bench) their buttons are greyed out. The **Allow uncalibrated
  reward valves** box under the Solenoid-test buttons enables them; it is
  cleared at every Start and Stop. Such a press is a delivery of unknown
  liquid and unknown volume. The pulse box stays in ms; a line under it
  shows the volume each calibrated valve would give.
- **Manual water uses the valve's own liquid and the frozen calibration**,
  not the center session liquid. `manual_pulses` schema 2 adds `liquid`,
  `calibrated`, `outcome` and `delivery` (the ledger row). Summary v16
  counts uncalibrated R2 presses as `unknown_pulses` and sent R1/R3 presses
  as `other_valve_pulses`, adding no estimate for either; every sent or
  uncertain reward-valve press leaves a session note.

## Alternatives considered

- **Keep two matchers, tighten each.** Rejected: the same echo could still
  be claimed twice, and every new caller would need its own.
- **Add a command id to the firmware echo.** Rejected for this package:
  firmware is out of scope; the 1 s unique-candidate rule needs no change.
- **Retry an uncertain write.** Rejected: if the first write reached the
  board, a retry doubles the water.
- **Block uncalibrated valves with no override.** Rejected by the owner: a
  valve with water but no curve is still useful to the operator.

## Consequences

An operator who used R1 or R3 by hand during a recording now has to tick the
box each session. Water from uncalibrated valves is reported as an unknown
count, so the daily water total can be lower than what the rat got; the
summary says so, but the session registry's `manual_reward_ml` still shows
only the known volume until WP-DC10b. Bundles before format 11 have no
ledger; the audit reports `deliveries` as not checked. Readers in the
analysis repository must accept format 11.

## Evidence / links

- `host/tests/test_deliveries.py` (matching, ambiguity, expiry, top-ups,
  bundle file).
- `host/tests/test_manual_pulse_log.py`,
  `host/tests/test_experiment_control_solenoid.py`.
- `host/tests/test_session_phase3_wiring.py`
  (`test_only_the_primes_own_echo_stamps_it`, the operator-press tests).
- `host/tests/test_session_free_wiring.py`
  (`test_an_undeclared_valve_gives_unknown_water_only_when_allowed`).
- `host/tests/test_bundle_audit.py` (`deliveries` check).
- Design: `docs/system-design.md` §7 (calibration), §10 (records).
