# ADR 0296: Scope context by responsibility and review by risk

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent on behalf of Céline
- **Affects:** AGENTS.md, CONTRIBUTING.md, docs/agent-workflow.md, design and documentation entry points
- **Supersedes / Superseded by:** —; extends ADR-0029

## Context

Isolated packages can agree with their local tests while disagreeing about
what a session means. Reading every completed package for every correction
also buries the few rules which must not change. A new developer should not
need one person's chat history or choice of model to find those rules.

## Decision

Keep the approved behavioral target and decision owners in the design.
Read its common principles and the affected workflow, expanding when
uncertain. Use a bounded implementation model for settled work and stronger
reasoning for cross-system risks and independent review. Keep tools, model
selection and scheduling outside the behavioral contract. Preserve complete
cumulative review, fresh release verification and human authority.

## Alternatives considered

- Always load all history: repeats superseded instructions even for a small fix.
- Read only the local diff: misses interactions such as permission after Stop.
- Require a particular model in the repo: ties the procedure to one provider.

## Consequences

Less standing text, but a reviewer must still follow dependencies and verify
the actual target. Revisit scope if integrated checks uncover missed effects.
Neither selective reading nor a cheaper model waives a test or approval.

## Evidence / links

- [Comprehension safeguards](0029-comprehension-debt-guardrails.md)
- [Design and ownership](../system-design.md), [workflow](../agent-workflow.md)
- [Start revalidation across two editors and operator prompts](0295-recheck-session-preview.md)
