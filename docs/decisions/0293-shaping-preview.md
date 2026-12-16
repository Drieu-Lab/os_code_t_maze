# ADR 0293: Run and record the shaping procedure shown in the preview

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent on behalf of Céline Drieu
- **Affects:** WP-DC05c; shaping editor, task selection, Session Start, recording checks
- **Supersedes / Superseded by:** Shaping controls and sizing in ADR-0263 and ADR-0281; preserves historical reads. The "Loaded liquid" boxes are superseded by ADR-0306 (per-valve grid on the Task tab).

## Context

With Files / Tab, changing animal before the next redraw could carry over
the old volume. Two phases with one display label could collapse into one
choice. A volume rule starts at zero milliseconds until its width is set.
Start also treated missing settings like an optional missing camera file.

## Decision

Select a procedure by its key. Clear temporary edits on the actual animal,
controller or phase change and on Stop. Show the usual and proposed values,
including inactive settings. A separate shared edit starts from the file;
review its changes and potential users and reject stale saves. Shaping
has no roster assignment, so anyone selecting that procedure is affected.

Use [preparation](0289-prepare-one-session-plan.md) with the operator's
actual liquid declarations. Require an active animal, except literal `000`
for isolated dry runs with no roster conflict. Keep the roster fingerprint.
Install each enabled rule's already measured width in engine order before
opening the [gate](../glossary.md). The engine does not choose the volume
again. At fresh Arm, refresh the shared volume estimates from those same
calibration bytes. Otherwise a measurement between animals could change
the command while the event log and Stop still report the old volume.
Preview alone must not change those estimates.

Use the same value checks for shared saves and preparation: zero top-ups
is allowed, negative counts are not. Keep a cleared pilot limit explicitly
`null` so the next load can distinguish it from an omitted setting. An active
anti-bias count must be positive; turning a cap off drops its counts without
dropping other edits.

Before starting the recording, write the exact [v3 evidence](0292-record-prepared-plan.md).
Require all prepared files and their index. If this fails, withdraw task
permission and keep the partial folder. Check conflicting metadata and
summary liquid declarations in the audit; withhold an unverified registry
liquid. Preserve the whole ID in the serial capture header.

## Alternatives considered

- Polling faster still misses changes away and back between refreshes.
- Repeating the old reward calculation could override the preview with
  roster values. A fixed duration would ignore another port or calibration.
- Saving the session form as shared defaults risks changing other animals'
  sessions. Guessing missing settings later cannot establish what ran.

## Consequences

No automatic migration or promotion. Arm remains until DC06. Cued controls
and writer follow in DC05d. Existing clocks and counting do not yet grade
the benchmark. Setup guidance and simulated commands do not prove physical
delivery; verify on the empty rig at the gate. A failed Start can leave a
reserved directory; do not overwrite it.

## Evidence / links

[Design §§5–6](../system-design.md), [runbook](../operator-runbook.md),
[controller tests](../../host/tests/test_session_rules_wiring.py) and
[recording checks](../../host/tests/test_plan_record.py). The isolated
animal-switch fixture now expects 300 ms in either refresh order; a 50 µL
exception gives 275 ms and the shipped 70 µL gives 365 ms on the test curve.
