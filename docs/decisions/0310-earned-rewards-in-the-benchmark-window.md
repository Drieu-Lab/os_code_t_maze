# ADR 0310: Report earned rewards in the benchmark window, without a verdict

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/reward/progression.py` (new),
  `host/tmaze/core/reward/reward_accounting.py`,
  `host/tmaze/core/session/session_summary.py`,
  `host/tmaze/core/session/task_summary.py`, `host/tmaze/ui/rules_view.py`,
  `docs/system-design.md` §7, `docs/records-schema.md`,
  `docs/bundle-data-dictionary.md` (WP-DC10P)
- **Supersedes / Superseded by:** — . Builds on
  [ADR-0308](0308-reward-events-and-volume-from-the-delivery-ledger.md)
  (what an earned reward is) and
  [ADR-0300](0300-training-clock-starts-at-start.md) (training time).

## Context

Guided and Independent shaping (ADR-0290) save a benchmark with the plan at
Start: at least 105 earned rewards within 45 training minutes. Design §7 says
each session is compared with its own benchmark, never pooled, and the
operator decides whether to move on. Nothing reported the count the operator
needs: the number of earned rewards inside the window of training time.

The companion plan asked for a reached / not reached / insufficient evidence
outcome. The owner chose to report the evidence only (2026-12-16): the
comparison, and any judgement of an early Stop, stay with the operator.

## Decision

- **What is counted:** earned rewards as in ADR-0308: a sent `prime` /
  `phase3_prime`, any port (owner, 2026-12-16). Free rewards, top-ups and
  manual presses never count. An earned grant whose send failed, was
  uncertain, held or stopped is not counted; their number is reported
  beside the count as `earned_not_sent`. This follows design §7's sent-only
  rule; the limit keeps its own center-R2 rule (ADR-0309), which gives the
  same number for every shipped procedure.
- **Window:** the first `benchmark_minutes` of training time (Start minus
  pauses). Each earned reward's ledger send time is placed on training time
  using the saved clock's pauses; one after the limit instant is outside.
- **No verdict:** the block has the count, the window, the training time
  observed in it, whether the whole window was observed, and the saved
  benchmark for context. No reached / not reached field.
- **Frozen benchmark:** the Rules tab keeps the benchmark of the plan it
  binds at Start. A later edit to `rules.json` never changes an earlier
  session's window or the printed benchmark.
- **Missing evidence:** with no ledger, no Start time or no training clock
  the count is `null` with the reasons. Unreadable, unfinished or untimed
  ledger rows make the count a lower bound (`complete: false`, "at least").
- **Summary schema 16 → 17:** a Rules summary adds `progression` (`null` when
  the procedure has no benchmark). The text adds one line, e.g. `Earned in
  window: 98 in 45:00 observed (saved benchmark: ≥105 in 45 min)`. Phase 3
  and Free summaries keep their contents.

## Alternatives considered

- **Reached / not reached / insufficient evidence** (companion §4).
  Rejected by the owner: the operator judges; an early Stop would otherwise
  need a rule for whether it fails the benchmark.
- **Count on the center port only, like the limit.** Rejected: "earned" has
  one owner (ADR-0308); the port does not change what the rat did.
- **Count earned grants regardless of send** (older companion §1 wording).
  Rejected: design §7 was amended by the owner to count sent commands only;
  failed and uncertain grants are shown instead.
- **Recompute from bundles in reports.** Not needed: the block is saved
  once in the summary, which DC11c reads. Older bundles have no block and
  stay unavailable.

## Consequences

- Every Rules summary's version number changes to 17; consumers that pin 16
  need updating. The analysis repository must accept schema 17.
- Habituation, Cohort 1 shaping profiles and every cued or Free session get
  no block.
- The check against raw evidence is in Review C and DC11a; the bundle audit
  does not recompute the block.

## Evidence / links

- `host/tests/test_progression.py` (104 earned + one free; 105 earned with no
  echo; top-ups and presses; unsent grants; pooling; early Stop; time and
  count expiry; pauses; revised benchmark; missing and incomplete evidence;
  saved file equals live ledger; summary block and line).
- `host/tests/test_session_rules_wiring.py`
  `test_guided_summary_counts_earned_in_the_saved_benchmark_window`.
- Design: `docs/system-design.md` §§3, 7, 10.
