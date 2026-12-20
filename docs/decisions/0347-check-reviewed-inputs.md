# ADR 0347: Check the reviewed workbooks and tracking request before acting

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Affects:** `ui/records_manager.py`, `core/records/records_edits.py`, `ui/launcher.py`, `core/tracking_startup.py`
- **Supersedes / Superseded by:** — (extends ADRs 0085, 0158, 0335 and 0343)

## Context

Updating reports replaces both Excel input sheets. Checking only whether
the daily workbook was over a second newer than a remembered time missed
edits to Annotations, rapid saves and the first run on a new PC. In the
launcher two tracking models in different directories could have the same
display name, so changing the profile did not always prompt a second look.

## Decision

Records Manager compares the contents of each workbook with the output
of its last successful update or import. It uses a SHA-256 checksum (a
short identifier for the file contents), not a modification time. If an
existing file differs or has no known comparison, name the workbook and
sheet and default to **No** before replacing it. An unreadable workbook
stops the update. A missing one may be created.

Check again before each builder starts. A changed or newly arrived file
halts that step; already completed steps are reported, not reversed.
Accepting a smaller session list does not approve a workbook replacement.
Capture each output immediately after its own builder succeeds, and save
the pair in local preferences only when both steps and the job succeed.
Never import as a side effect of updating reports.

The launcher compares the full parsed tracking request, including the
configured model path. Show that path in the chooser; if the profile
changes before dispatch, refresh the selection and require a new click.
The tracking panel still reports what actually loaded.

## Alternatives considered

- **Keep a second timestamp.** Equal timestamps can conceal different
  content, and no timestamp proves a first-run workbook is safe to discard.
- **Always import first.** A stale workbook can replace newer CSV entries.
  The editor must decide which changes to keep.
- **Compare the rendered label.** Shortening a path for display must not
  change what the launcher considers the same request.

## Consequences

The first update with existing workbooks can warn even without edits.
Close Excel and keep the workbooks closed while builders run. This check
does not lock Excel or change direct command-line builders. No change to
record formats, destinations or tracking policy. A model file replaced
in place is not a change to its configured path.

## Evidence / links

- [System design §§8–10](../system-design.md), [runbook](../operator-runbook.md).
- [Workbook tests](../../host/tests/test_workbook_guard.py) and
  [chooser tests](../../host/tests/test_launcher.py). With temporary data,
  both real builders preserved an Entry supplement and Annotations edit
  through declined regeneration followed by explicit import.
