# ADR 0337: Edit one daily record at a time, merge by field, and show one water account

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ); owner RJ
- **Affects:** `host/tmaze/core/records/daily_entry.py` (new),
  `host/tmaze/core/records/dashboard.py` (`previous_weighing`),
  `host/tmaze/core/records/daily_water.py` (`DayWater.partial`),
  `host/tmaze/core/records/daily_log.py` (`DailyLog.rows`),
  `host/tmaze/core/records/records_edits.py` (`span_conflicts`,
  `span_replacements`),
  `host/tmaze/ui/records_daily_tab.py` (new), `host/tmaze/ui/records_data_tab.py`
  (new), `host/tmaze/ui/records_manager.py`, `host/tmaze/ui/rig_log_tab.py`
- **Supersedes / Superseded by:** — (follows 0155, 0312, 0313, 0319; design
  brief [records-manager.md](../design/records-manager.md))

## Context

An independent experimenter may start using the Records Manager on
21 December 2026. The [interim design](../design/records-manager.md) and its
[checklist](../design/records-manager-implementation.md) named six risks in
the old window. Window tests over synthetic records fail on the old code
for the first three (`host/tests/test_records_manager_daily_save_load.py`);
the fourth was found by tracing the code:

1. Returning to an animal by its dropdown opened a blank form, and saving it
   replaced the whole `daily_log.csv` row, blanking the morning's weight.
2. The animal list, the date box and the history could disagree about which
   record the form was editing.
3. Declining "reload?" after another editor saved adopted the new file
   times, so the next save no longer saw the file as changed.
   `_guarded_write` also reloaded everything before retrying a whole-row write.
4. The selected day's water, the history row and the Weight & water chart
   read different sources (live folders, the session list, the daily row),
   so they could show different totals for the same day. A session list
   behind the folders showed a smaller total, not a warning.
5. Profile, the person editing and the shared commit were easy to confuse.
6. Session review notes and the animal ID review were below the fold.

## Decision

**One animal and date per edit.** Every way of choosing a record (animal
list, today's buttons, date box, day arrows, history and missing-day rows)
goes through one request (`_request_daily_key`). A date is used only once it
is a whole `YYYY-MM-DD`. A draft is discarded only after the operator agrees.
Otherwise the controls go back to the open record. The form keeps the values
it was loaded with, from the file read at that moment (`daily_entry.find_saved`,
aliases included). It starts a new record, with the existing baseline and
schedule prefills, only when no saved row exists (`daily_entry.new_record`).

**Merge by field.** Saving lays only the fields that differ from the loaded
values over the row as it is on disk now (`daily_entry.merge_onto_current`).
It refuses, writing nothing, when another editor saved a different value in
one of those fields. The read and the write share one file-time check.
A new record is compared with a blank row, so its prefilled baseline and
method still count if another editor creates the row meanwhile: a blank cell
is filled and a different value is a conflict; a cleared prefill is saved
blank. The row keeps the key it is stored under (an alias stays an alias),
and only edited schedule and method cells are rewritten in their standard
form. A method the list does not know is compared as written, so clearing
it is a change and leaving it is not.
Replacing or clearing a saved value is shown, old → new, before writing; the
default answer is No. The date-range edit shows the same review for the
saved values it would replace (`records_edits.span_replacements`), finds a
day saved under an alias rather than adding a second row, and refuses a day
saved under two names. Saving is
still refused outside the profile and with
an invalid entry, as before. A failed change-log append after a successful
write says **Saved, but change log not written** rather than **Not saved**.

**A declined reload is not a load.** The window keeps the file times it
loaded and records the declined ones separately. A red header line stays up
until a reload. `_guarded_write` retries the write against the current file
without reloading; each caller refuses a same-record conflict itself, and
that refusal is reported without offering the retry again.
Session review notes compare the other editor's procedures and notes with
the values this window loaded and refuse when they differ. Unsaved notes
survive a refresh that shows the same session (a roster save, a filter
change); a filter that would hide that session asks first, and Reload,
Generate and Import discard them only after asking. The date-range
edit refuses on retry when another editor changed a schedule, method or
ad-lib time it would set (`records_edits.span_conflicts`). The roster is
written whole, so it refuses any change on disk and names the pending
animals.

**One water account.** The panel beside the form, today's and the open
date's history rows, and the Weight & water status line use the folder scan
`today_water.today` that Stop uses (ADR-0313). It is read once per date and
labelled with its time, and **Re-read recordings** reads it again. Other
history dates and the chart use `daily_water.day_water` on the session list
(ADR-0312). The chart takes its dates from `dashboard.water_ml_trend` and
its figures from the same history account. A date whose sessions are on
disk but not in the list shows **list behind** and no figure. Unreachable
folders show **folders offline**. The folders are scanned at load, on
every re-read and once after midnight; a date on or after the last scan
shows **not re-read** and no figure, because the scan cannot show whether
the list holds all of that date's sessions. Cached figures are keyed by the
day they were read, so none read before midnight is reused after it. The
open record's date is always read from the folders. The chart notes withheld
dates and does not draw them as zero. Missing sources other than a target
mark a total **partial** (`DayWater.partial`). The panel's saved amounts
are read from `daily_log.csv` as now, like its total, and show **Unknown**
when the file cannot be read. The remaining
supplement is shown for today only. Saving,
re-reading, an ID review or a reload discards the cached figures. No new
water rule or classification is introduced.

**Roster form.** The form is either **New animal** (Add to list) or the
loaded animal (Apply edit to list). In New mode an ID already in the roster,
retired or not, is refused rather than overwritten. Pending changes are
listed and marked until **Save roster**, which refuses an unapplied form and
another editor's save while keeping the pending list. Removal asks first,
with No as the default. Rename, retire and remove stay separate.

**Six tabs and wording.** Daily entry, Sessions, Animal roster, Weight &
water, Rig log and Data management. Data management holds the existing
commands (`records_data_tab.py`). Opening a tab runs nothing, and job status
stays in the header. The header names the profile, the person editing and
the scope of a commit, which covers the shared record files for all editors
and is local only. The Sessions actions and the Daily Save row are laid out
before the areas that grow, so a short window shrinks the text boxes and
scrolls the form rather than hiding the buttons.

## Alternatives considered

- **Keep whole-row upserts and reload before every save.** Rejected: a
  reload discards the draft, and two windows can still interleave.
- **Lock the file while a form is open.** Rejected: new storage behaviour,
  out of scope (checklist exclusions); a stale lock would block the rig.
- **Show the history from the daily row only.** Rejected: the row does not
  hold rig rewards, so the history and the panel would disagree again.
- **Show a smaller total when the session list is behind.** Rejected: a
  figure that looks complete but is not could understate water given.

## Consequences

- An edit can no longer blank values the operator did not touch. A real
  same-field conflict needs a human: the refusal names both values.
- Withholding is per date, for every animal on that date, until
  **Update session list & reports** is run (or, for **not re-read**,
  **Re-read recordings** / **Update chart**). This is conservative.
- Records formats, keys, the change log, ownership checks and welfare
  thresholds are unchanged. `dashboard.previous_weighing` is a refactor
  of `weight_delta` for the form's "Previous weighing" line.
- Revisit if the session list is rebuilt automatically, or if a lock or
  database replaces the CSV files.

## Evidence / links

- Tests: `test_daily_entry`, `test_records_edits`, `test_records_manager_daily_save_load`,
  `test_records_manager_water`, `test_records_manager_roster_form`,
  `test_records_data_tab`, `test_records_manager_roster`, `test_today_water`.
- Checklist evidence: [records-manager-implementation.md](../design/records-manager-implementation.md).
- Verification standard: [ADR-0328](0328-gui-verification-by-risk.md).
