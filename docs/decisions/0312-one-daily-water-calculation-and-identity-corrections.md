# ADR 0312: One daily water calculation, and logged identity corrections

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/records/daily_water.py` (new),
  `host/tmaze/core/records/identity_corrections.py` (new),
  `host/tmaze/core/records/dashboard.py`, `records_audit.py`,
  `host/tmaze/core/session/session_registry.py` (schema 9),
  `docs/records-schema.md` (WP-DC11b)
- **Supersedes / Superseded by:** — . Builds on
  [ADR-0208](0208-bottle-water-ml-rig-reward-columns.md) (four channels),
  [ADR-0309](0309-limits-and-session-water-from-the-delivery-ledger.md)
  (ledger totals), [ADR-0311](0311-count-repeated-trials-once-in-the-registry.md)
  (a blank `task_reward_ml` means unknown).

## Context

Design §7 asks for one account of "today for this animal": each session once,
bottle water and supplements once, 10% sucrose credited 1:1, the remaining
supplement shown, and no number when the evidence is incomplete. Three places
added water on their own and each read a blank figure as 0: the dashboard
(`collect_water`, behind the Records Manager's Daily table and trend), the
audit's bottle-water check, and the Phase 3 Stop line (task water only, so one
70 µL task plus one 70 µL manual delivery left 7.93 mL instead of 7.86 mL
against 8 mL; R7). The registry also had no place for the deliveries whose
volume is unknown (R1/R3, uncalibrated valves) or uncertain, so
DC05c-MANUAL-LIQUID's reporting part could not be shown (ADR-0309).
Design §8 requires a disputed animal ID to be flagged for both animals and a
confirmed correction applied once to reports, never to the original.

## Decision

- **`daily_water.day_water(animal, date, registry_rows, daily_row, target,
  corrections)` is the only daily calculation.** It returns the known mL per
  channel (task, manual, bottle, supplement), the total, the remaining
  supplement (target − total, never below zero) and a list of *gaps*. It is
  pure: no file is read or written, closed bundles are untouched.
- **Each session id counts once.** Rows with the same id and identical figures
  collapse; copies with different figures are `conflicting_copies`, counted
  nowhere, and withhold the estimate (nothing is chosen between them; FW-0116
  still owns detecting differing copies in the registry).
- **Unknown is not zero.** The supplement is shown only when there are no gaps.
  The known amounts are always shown. Gaps: a withheld or blank task figure
  (`task_water_unknown`), sent deliveries with no volume estimate
  (`unknown_volume_deliveries`), uncertain writes (`uncertain_deliveries`),
  an unstated or non-credited liquid, an unreadable or legacy-text supplement
  or bottle cell, a disputed or conflicting session, no target, and
  `evidence_incomplete` when a caller knows a root was unreachable. A Free or
  Passive recording has no task figure by design and is not a gap.
- **Credited liquids (owner-visible decision):** 10% sucrose 1:1 (design §7)
  and water. Any other liquid is shown as `uncredited_ml`, left out of the
  total and withholds the estimate. A liquid is read from the registry's
  per-liquid `delivered_liquids` when it agrees with the totals, else from
  `reward_type`; neither stated is `liquid_unknown`.
- **Minutes are not millilitres:** `supp_access_min` is never added. Timed
  access (minutes, or the `timed_access` method) with no volume is
  `access_volume_unknown` and withholds the estimate. Water on/off clock times
  are never read as volume; how to show them is an open owner question
  (follow-up `DC11b-WATER-TIMES`, WP-DC11c).
- **Decision owner:** the credited liquids, the 1:1 sucrose credit and the
  correction log were approved by the owner with the WP-DC11b plan
  (2026-12-17). This reverses ADR-0309's "not shown yet" for unknown-volume
  and R1/R3 deliveries: they now withhold the daily estimate.
- **Registry schema 8 → 9** adds `delivered_liquids` (`liquid:mL;…`),
  `unknown_deliveries` and `uncertain_deliveries`, read from
  `task/deliveries_<id>.csv`. A bundle without a ledger leaves liquids and
  uncertain blank; its unknown count comes from the summary's
  `unknown_pulses` + `other_valve_pulses`. This resolves the reporting part of
  DC05c-MANUAL-LIQUID: unknown-volume and R1/R3 presses now withhold the
  daily estimate instead of vanishing.
- **Identity corrections** are an append-only log,
  `records/animal/identity_corrections.csv` in the records repo
  (`ts, session_id, status, original_animal, corrected_animal, operator,
  evidence`; `identity_corrections.py`). `disputed` counts the session for
  neither animal and flags both; `confirmed` counts it once for the corrected
  animal; `cleared` restores the recorded animal. The latest decision per
  session wins; every decision needs an operator and, unless clearing, the
  evidence. An unreadable file is refused, never replaced, and a reader must not mistake
  it for "no corrections": `load_checked` returns the problem, which the caller
  passes to `day_water` as `evidence_incomplete`. With the roster, saved
  animals are canonical ids (unknown ids refused) and `day_water(normalize=…)`
  matches aliases such as "Rat 601". The recording, the
  summary and the registry row are never edited.
- `dashboard.collect_water` keeps its signature and now returns the shared
  calculation's known amounts (each session once); the audit's bottle-water
  check uses the same rig total.

## Alternatives considered

- **Add a daily-total column to the registry.** Rejected: the day crosses
  sessions, daily entries and corrections, which the registry does not own.
- **Treat a missing liquid as sucrose (today's default).** Rejected by design
  §1: a default is not evidence of what ran.
- **Edit `session_annotations.csv` for corrections.** Rejected: it is
  free-text notes, not an authoritative, evidence-bearing decision.

## Consequences

- The Records Manager's Daily table still shows known totals only; the
  remaining supplement, the gap text, the correction entry form, Stop's
  "today" line (the 7.93 vs 7.86 case on screen) and listing the file in
  Commit records are **WP-DC11c**. Until then nothing reads the corrections
  file in a screen, and a hand-edited or `append_event` entry takes effect
  only through `day_water`.
- Readers that pin registry schema 8 must accept 9 (columns are read by
  name). A blank `task_reward_ml` is unknown in `day_water`; the Daily table's
  plain total still adds the known part.
- Detecting differing copies and a disputed animal automatically stays FW-0116.

## Evidence / links

- `host/tests/test_daily_water.py` (8 − 4.2 − 2.1 − 0.5 = 1.2; 7.86;
  duplicates, conflicts, every gap, corrections),
  `test_identity_corrections.py`, `test_registry_deliveries.py`.
- Design: `docs/system-design.md` §§7, 8, 10.
