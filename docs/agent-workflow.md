# Working with an AI assistant

Optimize the whole verified change, including corrections. A short prompt
that loses an experimental rule is expensive. Keep the [isolation and
approval rules](../AGENTS.md) in force. See [ADR-0296](decisions/0296-scope-context-by-risk.md).

## Choose the scope and model

- **Bounded:** use an economical implementation model when the inputs,
  expected results, owner and failure behavior are settled. Examples:
  a pure comparison against a saved criterion, a display of existing values,
  or an example reader with known inputs and expected output.
- **Strong:** use deeper reasoning for competing rules, concurrent work,
  real-time actions, hardware, recovery, data migration, scientific results
  or welfare. Use this tier for required independent reviews.
- **Escalate:** stop immediately on a new high-impact risk, a disputed rule,
  change of owner or scope, or missing prerequisite. After two unsuccessful
  fixes to the same issue, stop trying variants. Give the reproducer, expected
  and observed result, what was tried, remaining uncertainty and smallest
  next check. Resume with stronger reasoning or a human decision. If already
  at that tier, request a new approach. Never clear a blocker to save time.

Keep model names, prices, project order and review dates out of these rules.
If the tool cannot switch models, say so before work and request the
appropriate selection. A model change does not confer approval.

## Load the right evidence

1. Read [design](system-design.md) §§1–2 and 10, then the sections governing
   the behavior and its callers, saved evidence and readers. Read the
   [contribution guide](../CONTRIBUTING.md) before host edits. Use the
   release-matched procedure for current operation, not a future design.
2. Check current status, dependencies, latest verified handoff, open findings
   and the acceptance case. Search headings and symbols first. Expand to
   related decisions, adjacent packages or full design when a boundary is
   unclear. Do not reconstruct policy from previous chats, or treat an old
   success as evidence about new inputs.
3. Keep standing rules stable and the current request short. Reuse unchanged
   material only while it is available and reliable. Refresh changed files,
   instructions and status; after a context reset reload the relevant sources.
   Summarize successes, expose skips, failures and uncertainty. Keep raw logs
   accessible for investigation; don't repeatedly paste them.

## Deliver one testable change

- Before coding, state the operator problem, decision owner, behavior to
  preserve, old path to retire, files, risks and tests. Ask for any required
  go-ahead. Split only at a separately verifiable boundary. Keep a rule and
  its tests together. Don't leave a second active interpretation behind.
- Reproduce failures, then run focused tests and a scenario crossing the
  boundary. Example: change animal before refresh, check the preview,
  actual command, saved settings and the next session. Use existing preflight,
  test and audit tools. Don't add a second tracker for administrative work.
- Use one independent read-only reviewer when original records, rewards,
  welfare or irreversible changes are at risk, when uncertain, or when the
  project requires it. Give the exact target, not the author's reasoning.
  Wait for the report. No speculative duplicate investigations.
- The first review covers the whole change. Correction reviews cover every
  difference since the verified review, the original failure and regressions.
  Unverifiable scope requires a fresh review. Cumulative reviews always use
  the complete design, agreed range, unresolved findings and integrated day.
- Before commit approval, apply [verification by effect](../CONTRIBUTING.md#verification-before-commit)
  to the final contents. Explain why the chosen checks cover the change.
  Only documentation, standalone mockups and strictly visual GUI changes
  qualify for lighter checks. Mixed or uncertain effects and major GUI
  integration milestones require the full suite.
- Record the revision, commands, results, skips and whether a result was
  reused. Reuse only a verified pass for identical files (including new
  ones), tests, inputs, dependencies and environment. Changed or uncertain
  evidence needs fresh verification. Never reuse a pass for a required
  fresh release check. Simulation does not establish hardware readiness.

## Handoff

Record once: scope and revision, outcome, checks and review, open risks with
owner and deadline, next action. Reference evidence instead of duplicating
it. If useful, add model tier, correction rounds and later defects to that
same record. Keep implementation approval, commit consent, review acceptance
and deployment separate. A new chat starts from verified state, not implied
permission. Stop if the next change would mix with someone else's work.
