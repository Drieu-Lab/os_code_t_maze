# ADR 0327: Separate the release decision from operator handover

- **Status:** Accepted (procedure only; no release approval)
- **Date:** 2026-12-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** Gate 4-I, operator runbook, system design §11, FW-0116
- **Supersedes / Superseded by:** —; complements [0325](0325-gate-4-i-migration-and-rollback.md)

## Context

The owner can supervise Cohort 1 before the incoming experimenter is
available. A desk review cannot establish whether another person can run
the day unaided. Also, a session ID can exist in several recording folders.
The registry uses the first copy, even if another is more complete.

## Decision

1. The approved WP-DC16 commit identifies the proposed release by its full
   Git commit ID. Record it with the tested tree and independent Final report
   in the handover plan, not as a self-reference in the commit. The owner
   accepts Final separately. A changed pin requires a new Final review.
2. Gate 4-I still requires backups, a fresh full suite on the actual
   candidate, isolated `000` checks and a human go/no-go before switching.
   Keep the candidate unchanged. Verify the live checkout, profiles,
   records, live `000` runs and watched first sessions per the gate card.
   A failed gate check stops rollout; use the rehearsed rollback procedure.
3. After the gate, before independent handover, the incoming experimenter
   runs the day without coaching (row 11R). Include a wrong selection and
   identity correction, a one-off versus shared pilot change, intervention
   notes, Pause, storage loss, recovery and a second session. Read two days
   of results and explain the phase decision and probe opt-out. Record the
   human results separately; fix and retest failures.
4. The owner waived **implementation of FW-0116 for Final**, not the evidence
   check. Compare duplicate IDs and animal identities manually. Even when a
   conflicting summary cannot override the recorded identity, its numbers
   may enter daily totals. Preserve originals, set aside disputed estimates
   and reconcile with the session lead before use. See [Stop](../operator-runbook.md#7-stop).

## Alternatives considered

- Require the new operator before the owner's supervised sessions. That
  couples a staffing date to technical release checks without testing either.
- Treat an audit pass or one registry row as proof of matching copies.
  Neither compares all copies; a damaged first copy hid a complete one in
  the [migration rehearsal](0325-gate-4-i-migration-and-rollback.md).

## Consequences

No task, file format or daily calculation changes. The owner retains
responsibility for release and handover. Automatic conflict detection and
withholding remain [FW-0116](../future-work.md#fw-0116-flag-differing-copies-of-a-session-and-a-disputed-animal).
The gate is not evidence of operator readiness, or vice versa.

## Evidence / links

- Owner decisions 2026-12-17 and 2026-12-18; master rows 11 and 11R.
- [Design acceptance checks](../system-design.md#candidate-acceptance);
  [rollback](../operator-runbook.md#roll-back-the-rig-code-after-a-gate).
- `host/tmaze/core/session/session_registry.py`: `scan_roots_with_root`
  and `bundle_row`; `host/tests/test_today_water.py` and
  `host/tests/test_migration_rehearsal.py`. The pilot defaults at `5f514d0`
  amend the earlier rehearsal's AM example ([0326](0326-cohort-2-pilot-defaults.md)).
