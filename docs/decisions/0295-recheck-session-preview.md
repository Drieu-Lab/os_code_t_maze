# ADR 0295: Recheck the session preview before accepting Start

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent on behalf of Céline Drieu
- **Affects:** WP-DC06a; session preparation, both task editors and Session Start
- **Supersedes / Superseded by:** Extends [0291](0291-preview-one-session.md), [0293](0293-shaping-preview.md) and [0294](0294-prepared-cued-session.md)

## Context

An alias disappeared from the roster while the trial limit box was empty.
Parsing the unfinished number first hid the loss of identity. Restoring the
alias could restore an earlier explicit procedure and reward edit. Shaping
could also accept a calibration saved with the old file time. The weight
and Bench questions allow the application to process changes before the
operator answers.

## Decision

Resolve the animal and procedure before reading draft numbers, using the
same roster read for preparation. A missing or changed assignment discards
the old editor and its values. A typing error alone does not.

Before creating a recording, check the selection at Start and again after
operator questions. Prepare the usual and proposed settings from fresh
bytes and raw liquid declarations. Compare them with the displayed plan,
including the roster fingerprint, calibration and the initial cued schedule
rebuilt from the same [seed](../glossary.md). Keep existing device checks.

Refuse changes. Use the existing [shutdown](0287-stop-closes-the-task.md)
to retire an obsolete unrecorded run before showing a revised preview or
error. Never apply an answer to the replacement plan. Keep valid edits and
the draw for the same selection. A stalled shutdown requires Quit recovery.

Before Start only the preview may set the probe choice. The Rig button
and its command check for a recording: otherwise disabling probes after
Arm could reward the planned omission without a saved intervention note.
During recording keep the [logged override](0137-probe-mid-session-disable.md).

## Alternatives considered

- Checking the last screen update or file time misses changes between
  updates or a file replacement with the same time.
- Drawing again at Start would change what the operator reviewed.
- Comparing the running trial table would confuse legitimate changes to
  later trials with changes to the original plan.

## Consequences

Preparation costs extra reads at Start, not on every tracking frame.
No new settings file or recording format. Arm is still required until
DC06d; keep the animal off the maze until Start succeeds. Recording
readiness and retirement of Restart are separate steps.

## Evidence / links

[Design §§3, 5, 10–11](../system-design.md), [operator steps](../operator-runbook.md),
[preview checks](../../host/tests/test_session_preview.py),
[animal handoff and prompts](../../host/tests/test_session_day.py) and
[shaping controls](../../host/tests/test_session_rules_wiring.py).
