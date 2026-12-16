# ADR 0309: The shaping limit and session water follow the delivery ledger

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/reward/shaping_limit.py`,
  `host/tmaze/core/reward/reward_dispatcher.py`,
  `host/tmaze/core/session/session_summary.py`,
  `host/tmaze/core/session/bundle_audit.py`, `host/tmaze/ui/rules_view.py`,
  `host/tmaze/ui/session_controller.py`, `docs/system-design.md` §6,
  `docs/records-schema.md`, `docs/config-reference.md` (WP-DC10b)
- **Supersedes / Superseded by:** Partly supersedes what counts in
  [ADR-0273](0273-shaping-session-limit.md). Connects the live rig to the
  calculation of [ADR-0308](0308-reward-events-and-volume-from-the-delivery-ledger.md).

## Context

ADR-0308 defined reward events and delivered volume over the delivery ledger
of ADR-0307, but nothing live used it. The Rules limit counted `prime`,
`first_reward` and `first_reward_topup`, although design §6 says top-ups are
never events. Both tasks' summaries re-estimated task water from counted
pulses on the calibration file as it stood at Stop, so an edit during the
recording changed the reported water. The Rules tab's logged `volume_ul` and
Phase 3's running tally used the dispatcher's own curve, not the frozen one.

In the current experiment only the center port's R2 valve holds a reward
(10% sucrose); the side ports' R2 and every R1/R3 valve are empty (owner,
2026-12-16).

## Decision

- **Limit:** a Rules Shaping limit counts one reward event per sent `prime`
  or `first_reward` on the center port's R2 valve (owner, 2026-12-16).
  Top-ups of either, manual presses, failed, uncertain, held or stopped
  sends, and rewards on any other port or valve do not count. The live count
  (`ShapingLimit.note_reward`) and the saved ledger (`events_in_rows`) use
  the same rule (`shaping_limit.counts`). A dispatcher `fired` record is
  exactly a ledger `sent` row.
- **Volume per send:** during a recording the dispatcher reports the ledger
  row's frozen volume as `RewardRecord.volume_ul` (0 for an uncalibrated
  valve), so the Rules log's `volume_ul`, Phase 3's tally, the water target
  and the cap note agree with the deliveries file.
- **Summary water:** at Stop the closed ledger is classified once
  (`reward_accounting.account`). When the session ran with the shared
  dispatcher, `estimated_water.ul` of both tasks is the supported task
  volume. `pulses`, `by_ms` and the rest are unchanged. Without a shared
  dispatcher, task sends never reach the ledger, so the estimate stays.
- **No schema bump** (owner, 2026-12-16): the summary keeps schema 16 and
  its keys. The text summary adds `Water (all)` (task + manual, this session)
  and, when a send was uncertain, an `Uncertain` line with the most it could
  have been.
- **Audit:** for a bundle with a deliveries file, the checker compares the
  summary's task and manual `ul` with the ledger's supported volumes (within
  the file's 0.1 µL rounding per row), and a Rules summary's
  `session_limit.rewards` with the ledger's events.
- **Not shown yet** (owner, 2026-12-16): manual presses of unknown volume and
  R1/R3 presses get no new summary field or registry column. The registry's
  `manual_reward_ml` stays the known volume only.

## Alternatives considered

- **Keep counting the free reward's top-ups.** Rejected: design §6 and
  ADR-0308 say a top-up belongs to its event, and counting it ends a session
  early by the number of top-ups.
- **Count events on any calibrated port.** Rejected by the owner: only
  center R2 holds reward now. A profile that rewards a side port with an
  empty valve is already refused at Start (ADR-0306).
- **Bump the summary to v17.** Rejected by the owner: no key changes. The
  difference only shows after a mid-recording calibration edit, or in a
  limit's count when the free reward had top-ups.
- **Add registry columns for unknown and R1/R3 presses now.** Deferred by the
  owner.

## Consequences

- Summaries, Rules logs and the deliveries file now give the same task water.
  A calibration edit during a recording no longer changes it.
- Format-11 bundles made in dev between ADR-0307 and this change may show a
  `deliveries:limit_events` audit error when the free reward had top-ups,
  because their summary counted the top-ups, and a `deliveries:task_ul` error
  when the calibration was edited during the recording, because their summary
  used the current curve. No live bundle has format 11.
- A profile that rewards at a declared side-port R2 would not count toward
  `max_rewards`; only `max_minutes` would stop it. No shipped profile does.
- DC05c-MANUAL-LIQUID keeps one open part: unknown and R1/R3 presses are not
  in the registry or daily totals. This is the owner's choice for now; DC11
  owns daily totals.
- The Phase 3 session cap still counts scored trials (ADR-0190, 0205).

## Evidence / links

- `host/tests/test_shaping_limit.py` (center-R2 events only; the free reward
  with two top-ups is one event; the saved ledger counts the same).
- `host/tests/test_session_rules_wiring.py`
  `test_limit_and_water_follow_the_ledger` (failed and uncertain sends, a
  calibration edit during the recording) and
  `test_through_the_rules_the_last_reward_keeps_its_topups_then_stop`.
- `host/tests/test_session_phase3_wiring.py`
  `test_summary_water_is_the_volume_frozen_at_start`.
- `host/tests/test_session_summary.py` `TestLedgerWater`,
  `host/tests/test_deliveries.py`
  `test_a_sent_reward_reports_the_ledger_volume`,
  `host/tests/test_bundle_audit.py` (`task_ul`, `manual_ul`, `limit_events`).
- Design: `docs/system-design.md` §§6–7, 10.
