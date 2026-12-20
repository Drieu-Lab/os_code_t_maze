# ADR 0340: Keep edits bound to the reviewed animal and saved evidence

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** `host/tmaze/core/records/daily_entry.py`, `host/tmaze/ui/records_manager.py`, `records_daily_tab.py`, `records_data_tab.py` and Records Manager tests
- **Supersedes / Superseded by:** — (extends ADRs 0319 and 0337; uses ADR-0341)

## Context

At `8f94b9b`, Reload could replace the list but leave an old animal in
the form. Applying a cohort edit then restored the old owner and target.
Editing just after a rename could remove the alias linking old records.
Checking the displayed ID before confirmation also missed a reassigned
alias: a daily record stored as Blue could now belong to another rat.

A roster save could hide unsaved session notes. Report jobs replaced drafts
entered while they ran. After midnight the Daily form still said Today.
An old session list could credit excluded water or give a complete-looking
total despite an unreachable archive or unreadable daily file.

## Decision

- The saved roster owns names and assignments. A valid profile suggests
  its registered initials both for **Editing as** and for a **New animal**.
  These are independent, editable choices. An unmatched profile suggests
  neither; only an unprofiled window uses the remembered editor.
- Refill the roster form from the selected record whenever the list is
  replaced, clearing it if the animal is gone. Guard unapplied fields as
  well as the pending list. Refuse a roster save that would hide draft
  review notes. Refresh just the roster and dependent views after saving.
- Bind Daily drafts to the roster they opened with. After any review, on
  **every** attempt (including a date-range retry), take the records folder
  lock, read and validate the saved roster, check the animal's ID, aliases,
  owner and profile, then use that same lookup for the daily merge and
  write. Release the lock before any dialog. A refusal writes neither a
  daily row nor an attribution. Keep the existing field conflict checks.
- On success or failure, a report job leaves edits and their original file
  times alone. If work is unsaved, tell the editor to finish it and reload.
  Midnight refreshes the date label, navigation and saved water without
  changing the open date or draft.
- Reporting still computes totals in `daily_water`. Filter excluded IDs
  **before** selecting historical dates and amounts. Read daily evidence
  strictly, keep failed folder listings and unreadable sessions from the
  scan, and mark known amounts partial if evidence is unavailable. A
  readable copy suffices. Keep withholding dates where the list is behind
  or the last scan predates the end of the day.

## Alternatives considered

- **Check the chosen ID only, or check before asking.** Neither establishes
  which animal owns the stored row when the write happens.
- **Block on every roster edit.** A different rat's new cohort does not
  affect this edit. Conversely, a changed alias can affect several dates;
  ask for a reload instead of trying to infer which rows moved.
- **Reload after every job.** Consent at launch cannot cover later drafts.

## Consequences

The next session still uses the saved roster, never pending changes.
The editor may need to reload and re-enter an edit after an identity change.
The lock coordinates participating writers on one PC, not arbitrary hand
edits. No schema, reward rule, session permission, or closed bundle changes.

## Evidence / links

- [System design §§7–10](../system-design.md#7-reward-delivery-and-water-accounting)
  and [the Daily edit contract](0337-records-manager-safe-daily-edit-and-one-water-account.md).
- [Synthetic Tk regressions](../../host/tests/test_records_manager_integrity.py):
  reload, rename, profile defaults, changed aliases and owners, lock
  contention and retries, job outcomes, midnight and historical water.
