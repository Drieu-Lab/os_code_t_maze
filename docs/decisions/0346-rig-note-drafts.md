# ADR 0346: Keep rig-note drafts bound to the note the editor saw

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/rig_log_tab.py`, `host/tmaze/ui/records_manager.py`, `host/tests/test_rig_note_drafts.py`
- **Supersedes / Superseded by:** — (extends ADRs 0235 and 0340; uses ADR-0341)

## Context

At `8f94b9b` with the pending records changes, the manager did not count
rig-note drafts. Finishing a report, even with errors, could reload the log.
Restoring the selected row then made Tk refill the editor, losing the
draft. A refused save could do the same. A second editor could also save
changes to that note **before** the first editor clicked Save. The file
time checked by Save came from a fresh read, too late to catch that edit.

## Decision

- The Rig log tab owns the draft. Keep the original note and the displayed
  fields separately. Compare all five fields, including unfinished entries,
  for new and existing notes. Include the draft in the manager's unsaved
  checks and prompts. Reports use saved records; completion never authorizes
  discarding edits.
- A table redraw or category refresh does not replace a draft or its
  original. Ask before switching notes, starting a new one or reloading
  over edits. Keep the draft if the strict reload fails. Require saved
  edits before resolving, reopening or deleting.
- Before editing, resolving, reopening or deleting, compare the complete
  original note with the same ID in the strict read. Refuse a changed or
  missing note without writing or logging. Keep the form so the editor
  can copy edits, reload and reconcile. Apply changes to the fresh log so
  unrelated notes survive. The records core still checks that read's file
  time under the write guard before publishing.
- Refill from the successfully saved result, including when filters hide
  it. A failed history append means **saved, but change log not written**;
  keep the warning and do not invite a duplicate save.

## Alternatives considered

- **Compare only the file time from opening the form.** That also blocks
  an unrelated new rig note. Checking only at publication misses sequential
  edits to the same note.
- **Automatically merge different fields.** The text, affected animals,
  dates and status describe one observation. A merged note may say
  something neither editor intended.

## Consequences

Reporting and the next session's registry links still use only saved notes.
No session plan, bundle, schema or history format changes. Conflicts need
manual reconciliation. Drafts live only in the open window; they are not
recoverable after a crash. The file guard retains ADR-0341's limits.

## Evidence / links

- [Design §§8–10](../system-design.md#8-data-integrity-and-reproducibility),
  [rig notes](0235-rig-wide-notes-log.md), [editor integrity](0340-records-editor-integrity.md)
  and [records saves](0341-serialize-records-saves.md).
- [Synthetic Tk regressions](../../host/tests/test_rig_note_drafts.py):
  job outcomes, selection events, reload consent, refused writes, changed
  and deleted notes, a competing save, and history failure.
