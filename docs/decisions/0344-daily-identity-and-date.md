# ADR 0344: Resolve daily records by roster identity and calendar date

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** `host/tmaze/core/records/{daily_log,daily_entry,daily_water,dashboard,records_edits}.py`, `host/tmaze/ui/{records_daily_tab,records_manager,session_controller}.py`, `host/tests/test_daily_identity_and_date.py`
- **Supersedes / Superseded by:** — (extends ADRs 0077, 0321, 0337 and 0340)

## Context

A rename leaves the old ID as an alias. The Daily form could find a weight
and save a supplement under the old ID while Today, filtered history and
Weight & water reported a missing record. Start could ask for the weight
again and miss the earlier baseline and water-off time. A weight without
a baseline was also labelled as an absent weight. Python accepts compact
and ISO week dates that name the same day as a `YYYY-MM-DD` key but do not
match it as text.

## Decision

Reporting uses `DailyLog` to group rows by the saved roster's identity and
calendar day. The stored ID stays on the row, including on single and span
edits. Today, history and the dashboard use the same daily snapshot.
When the percentage cannot be calculated, show the recorded grams and
unavailable baseline separately from a missing weighing. No threshold changes.

Session control uses the Start roster for the same lookup before the weight
question. Recording uses that snapshot for `animal_state.json`, including
earlier water-off evidence or the last baseline for a typed weight. A missing
weight still follows the existing prompt and confirmation path.

Require an exact, real `YYYY-MM-DD` date for a lookup, the Daily and range
controls, shared entry validation and CSV writes. A parseable noncanonical
stored key reserves the day as a conflict, not as a second editable day.
Do not rewrite a table containing a bad date. Multiple rows for one animal
and day do not establish a unique weighing or schedule: flag the conflict,
exclude it from trends, refuse edits and block animal Start for that day.
Do not carry an earlier measurement past a conflict. As in ADR-0321, matching
water cells count once; conflicting water or a malformed day key withholds
the estimate. Bench runs still never prompt for weight.

## Alternatives considered

- **Rewrite IDs or dates on read** — changes existing evidence and could
  silently merge different records. Keep the raw keys for reconciliation.
- **Prefer the current ID or first row** — the name and file order cannot
  establish which weighing, schedule or supplement was correct.

## Consequences

No schema change, migration or change to closed recordings. A records lead
must reconcile conflicting keys before those records can be used. An invalid
date anywhere in the CSV prevents a rewrite, even for a different animal.
Review this policy if the lab adopts an explicit records repair workflow.

## Evidence / links

- [System design §§2, 7–10](../system-design.md), [Start evidence](0077-pre-session-animal-state-in-bundle.md),
  [water under former IDs](0321-pause-before-closing-lost-video-and-water-across-aliases.md)
  and [Daily edits](0337-records-manager-safe-daily-edit-and-one-water-account.md).
- [Synthetic regressions](../../host/tests/test_daily_identity_and_date.py):
  rename, supplement save, welfare and Start snapshot, absent baseline,
  ambiguous rows, date entry, spans and pre-existing noncanonical keys.
