# ADR 0328: Match GUI development checks to the effect of the change

- **Status:** Accepted
- **Date:** 2026-12-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** CONTRIBUTING.md, docs/agent-workflow.md
- **Supersedes / Superseded by:** —; extends [0296](0296-scope-context-by-risk.md)

## Context

The documentation-only GUI design checkpoint `a12598b` ran 3,960 host
tests in 442.828 seconds. Repeating that for every mockup or spacing change
slows design work without showing whether a control fits on the rig monitor.
Conversely, a change confined to a widget can alter the next session.

## Decision

Use [verification before commit](../../CONTRIBUTING.md#verification-before-commit)
for both human and agent work. Documentation and standalone mockups need
direct checks of the material. A strictly visual GUI change needs focused
tests, an isolated launch and visual inspection. Other changes, uncertain
effects and major GUI integration milestones require the full host suite.
For example, aligning labels can qualify; changing the procedure selected
after Stop cannot.

Keep fresh candidate testing, independent reviews, hardware rehearsal and
human release approval separate from development checks.

## Alternatives considered

- **Full suite for every commit:** high cost for a design draft and no
  substitute for inspecting the actual window.
- **Exempt the GUI directory:** unsafe because widgets also handle Start,
  equipment configuration and recording failures.

## Consequences

The author must justify the scope and report missed checks. Revisit the
boundary if focused checks miss a regression at integration. No change to
test discovery, rig operation, session records or release authority.

## Evidence / links

- Ravi's approval, 2026-12-19; `a12598b`, `python -m unittest discover -s tests -t . -q`
  from `host/` (timing evidence only).
- [Agent workflow](../agent-workflow.md#deliver-one-testable-change)
- [Release and handover](0327-gate-and-operator-handover.md)
