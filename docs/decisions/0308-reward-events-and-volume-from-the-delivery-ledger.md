# ADR 0308: Reward events and volume from the delivery ledger

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/reward/reward_accounting.py` (new),
  `docs/system-design.md` §§6–7 (WP-DC10a)
- **Supersedes / Superseded by:** — . Applies the event definition of design
  §6 and the delivery and volume definitions of §7 to the ledger of
  [ADR-0307](0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md).
  The live shaping limit ([ADR-0273](0273-shaping-session-limit.md)) and the
  summary still count their own way until WP-DC10b connects them to this
  module.

## Context

The number of rewards a rat earned, the number that count toward a shaping
limit and the water it received were each computed in a different place:
the Rules tab counted sent pulses by reason (including the free reward's
top-ups, which design §6 excludes), the summary re-estimated volumes from
the session's current liquid, and the manual channel had its own sum. DC09b
put every task and manual valve command into one ledger with its reason,
outcome, echo and the volume from the calibration frozen at Start. Design
§7 defines an event, a delivery and a volume but did not say whether a
granted reward whose command failed is still an event.

## Decision

- **One pure calculation** (`reward_accounting.account(rows)`) reads the
  ledger rows, live or from `task/deliveries_<id>.csv`, and returns the
  event counts and the deliveries of each source (task, manual).
- **Events:** an earned reward (Rules `prime`, Phase 3 `phase3_prime`) or the
  free reward (`first_reward`) is an event **only when its command was sent**
  (owner, 2026-12-16). A failed, uncertain, backstop-held or stopped grant
  is not an event, for the shaping limit or for the earned count the
  shaping benchmark uses. Top-ups and manual presses are never events.
  Rules Shaping's limit counts earned + free; Phase 3's cap keeps counting
  scored trials.
- **Deliveries:** each reward-valve command is `supported` (sent on a
  calibrated valve; its volume counts), `unknown_volume` (sent on an
  uncalibrated valve), `uncertain` (written part-way; never water, shown
  apart with the most it could have been), `not_delivered` (failed,
  stopped, backstop) or `in_progress`. A sent command with no or an
  ambiguous echo stays `supported` (owner, 2026-12-16); the echoes are
  tallied separately. Drain and rinse are never water.
- **Volume** is each row's own frozen estimate, summed once, also per
  (port, liquid) for the daily 10% sucrose credit (DC11). Trial edits do not
  enter the calculation.
- **No ledger** (bundles before format 11) gives no account: unavailable,
  not zero. Unreadable rows and unknown task reasons are counted and flagged,
  never guessed.

## Alternatives considered

- **Count a granted reward regardless of delivery** (the earlier §7 wording
  for the benchmark). Rejected by the owner: an event the rat could not
  collect should not end training early or count toward a benchmark.
- **Count only acknowledged commands as water.** Rejected by the owner:
  either echo line can be dropped (ADR-0307), so daily totals would fall
  whenever a line was lost.
- **Classify from the Rules log and trial files instead of the ledger.**
  Rejected: two task-specific readers, and neither holds manual presses or
  per-command volumes.

## Consequences

Design §§6–7 now say "sent" explicitly. Nothing the operator sees or the
rig sends changes in this package. WP-DC10b must make the live shaping
limit, both logs, the summary, the registry and audit agree with this
calculation, including dropping free-reward top-ups from the limit count
and reporting unknown-volume and R1/R3 presses (DC05c-MANUAL-LIQUID).
WP-DC10P compares the earned count against the benchmark; DC11 adds daily
totals from the per-liquid volumes.

## Evidence / links

- `host/tests/test_reward_accounting.py` (design §7's one event, four
  deliveries, 280 µL; 104 earned + 1 free = 105 events; failed, uncertain,
  missing echo, uncalibrated valves, per-port calibration, width edits,
  live rows equal to the saved file).
- Design: `docs/system-design.md` §§6–7, 10.
