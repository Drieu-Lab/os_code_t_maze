# Records Manager: interim implementation checklist

**Prepared 20 December 2026 for RJ · Baseline `a8fddef` · Implemented on
`5c1f779`, uncommitted, awaiting RJ's review.** Evidence is in the
[implementation record](#implementation-record-20-december-2026) at the end;
a box is ticked only where that evidence covers the whole item.
Read the [design brief](records-manager.md) first. This lists future work,
not authorization to change code, run the rig, commit or release. Monday
21 December is a usability target. Ship no unverified shortcut to meet it.

## Before implementation

- [ ] Obtain explicit implementation approval and name a human owner. Confirm
  the current revision, applicable release, open findings and file ownership
  with the Experiment Control implementer. Do not edit their plan, prototypes
  or session controls. Stop on conflicting changes or scientific decisions.
- [x] Follow [AGENTS.md](../../AGENTS.md) and [CONTRIBUTING](../../CONTRIBUTING.md).
  Every shell starts at the dev root with `. .\host\dev_preflight.ps1`;
  require `PREFLIGHT OK`. Use `-AllowDirty` only mid-package. Check
  `python -c "import tmaze; print(tmaze.__file__)"` resolves inside this
  worktree under `drieu_t_maze`. Check `git status` before edits. No live
  checkout, live records, real operators' data, network archives or hardware.
- [x] Use temporary synthetic records, sessions and isolated preferences.
  Capture the old workflow before changing it. Check each slice against the
  [system design](../system-design.md) §§1–2, 5, 7–10, the
  [records schema](../records-schema.md) and relevant decisions below.
  Preserve the current data formats, record keys, settings and task behavior.
  Mockup examples and display labels are not persisted values.

**Sequence:** RM-1 establishes the shell. RM-2a gates the new Daily editor;
RM-2b gates its water display. RM-3 and RM-4 can be reviewed independently
after RM-1, but coordinate edits to the same UI file. RM-5 is cumulative.
If time runs short, report which slices passed and which risks remain.
Layout or wording alone cannot resolve an unsafe save or validate a total.

## RM-1 · Navigation, wording and reachable actions

Owner: Records Manager presentation. Start in
[records_manager.py](../../host/tmaze/ui/records_manager.py) and
[rig_log_tab.py](../../host/tmaze/ui/rig_log_tab.py). Keep existing Tk
callbacks and workflows available until their replacements are verified.

- [x] Inventory toolbars, keyboard routes, status lines, dialogs and enabled
  states. Apply the brief's six tab names and wording. Coordinate the new
  tab with RM-4; no blank tab or duplicate active command. Check `_on_ctrl_s`
  and text-based tab lookups: Daily saves only its record; Sessions directs
  the operator to its own save action. Navigation never writes or runs a job.
- [ ] Keep profile/no-profile, editor, important warnings, pending edits and
  job state readable even with long paths. Distinguish no rows, an outdated
  list, an unavailable folder and a failed load. Keep details accessible.
- [ ] Sessions: scroll long summaries and notes; reserve space for **Save
  review notes** and **Review animal ID**. Preserve multi-selection, metrics,
  folder access and per-session tracking. Verify the selected ID, annotation
  save/reload and unsaved-navigation refusal. Activity tags must not update
  husbandry data. Test correction eligibility separately from button reach.
- [ ] Weight & water: retain curves, date anchor, one-animal water overlay,
  missing-entry alarms and [threshold behavior](../decisions/0207-weight-flag-80-percent-ra26a102.md).
  Rig log: retain categories, all-animal scope, periods and resolve/reopen.
  Check that no new wording implies hiding a record deletes it.

**Pass evidence:** target and smaller-window captures with long text,
keyboard walkthrough, `test_session_detail`, `test_session_annotations`
and `test_rig_log_tab` results. Record any unreachable action as a failure.

## RM-2a · One animal and date per edit

Owner: records editing and persistence. Reuse
[daily_log.py](../../host/tmaze/core/records/daily_log.py),
[records_edits.py](../../host/tmaze/core/records/records_edits.py) and the
[existing history contract](../decisions/0155-records-history-tracked-csvs-and-change-log.md).
This is a behavior change. Reproduce these risks before fixing them.

- [x] Add `host/tests/test_records_manager_daily_save_load.py`. Save a
  morning weight, baseline and note; switch animals, return by dropdown
  without double-clicking a row, add a supplement, save and reopen. Compare
  `daily_log.csv` and `records_changes.csv` with expected fields and editor.
  Current `_on_form_animal` can start blank while `upsert_rows` replaces
  the whole row. Prove the second save changes only intended values.
- [ ] Route dropdown, history, gap, Today, date arrows and manually typed
  dates through one validated key transition. Separate the requested key
  from the loaded form key. Do not save an incomplete date or move an old
  draft under a new key. Cancel restores both selection and draft. Load
  existing values; start fresh only after establishing absence. Preserve
  legitimate prefills and all unchanged, hidden and legacy values.
- [ ] Exercise Clear, Ctrl+S, reload, close, external change prompts and
  date-range edits with a dirty form. Before replacing or clearing saved
  historical values show animal, date and old → new. Declining changes
  nothing. Retain validations and existing date-range boundaries.
- [ ] Test a second editor changing the same row, another row and ownership.
  `_poll_files_changed` can adopt new file times after declining reload;
  `_guarded_write` can retry a whole-row edit. Acknowledging a notification
  is not loading current values. Recheck the loaded record, key and ownership
  before writing and on retry. Refuse unresolved conflicts, preserve the
  draft for review and do not overwrite unrelated edits. Check roster and
  annotation callers before modifying shared guards.
- [ ] Exercise missing editor, unreadable file, conflicting aliases, wrong
  profile, failed write and failed change-log append. Distinguish **Not
  saved** from **Saved, but change log not written**. Reopen and inspect
  actual contents; do not retry an already successful save blindly.
- [ ] Keep today's animals visible over full editable history. Check per-animal
  focus, explicit All animals, past-date indication and return to today.
  Retain current single-animal 14-day missing-row window, not a 14-day limit
  on saved rows. Any gaps-only filter must disclose its scope. Distinguish
  missing measurements, ad-lib days and retired animals.

**Pass evidence:** failing-before and passing-after reproduction, saved
rows and field-level log comparison, no write on refusal. Run the new tests
plus `test_daily_log`, `test_records_edits`, `test_records_changelog` and
`test_experimenter_profiles`. Verify a later edit never rewrites a closed
session's original animal-state snapshot.

## RM-2b · Reconcile water evidence

Owner: reporting, not widgets. Depends on the stable key and saved state
from RM-2a. Follow [ADR-0312](../decisions/0312-one-daily-water-calculation-and-identity-corrections.md)
and [ADR-0313](../decisions/0313-daily-water-on-screen-and-per-session-results.md).

- [x] Trace `_daily_water_cell`, `_day_water`, `_water_trend` and Stop.
  Reuse [today_water.today](../../host/tmaze/core/records/today_water.py)
  and [daily_water.day_water](../../host/tmaze/core/records/daily_water.py).
  Show one saved account for the selected day. Match the corresponding
  history row and Weight & water with the same inputs. Reuse per-date scans;
  invalidate stale results on refresh, save, identity correction or changed
  inputs. Do not scan every recording folder once per history row.
- [x] Show total, contributing sources, uncertainties and excluded amounts.
  Mark stale history and withhold unsupported figures, rather than substituting
  zero. Preserve existing liquid credit rules. Keep estimates separate from
  measured values, timed access, drafts and the actual supplement field.
- [x] Synthetic case: 8 mL target; two distinct sessions with 4.0 mL task
  plus 0.2 mL manual, then 2.1 mL task. Expect 6.3 mL and 1.7 mL remaining.
  Save 0.5 mL actually given; expect 6.8 and 1.2 mL after reload, without
  changing either session. Repeat with an identical archive copy and an
  outdated session list. Separately test main supply only and a zero entry.
- [ ] Verify missing target alone leaves known water visible. Exercise timed
  access without volume, uncertain delivery, unreadable archive, ignored
  session and disputed → confirmed → cleared ID. Dispute flags both animals;
  confirmation counts once for the corrected animal. Preserve original
  evidence. Do not claim automatic detection of conflicting copies:
  [FW-0116](../future-work.md#fw-0116-flag-differing-copies-of-a-session-and-a-disputed-animal)
  still requires manual comparison and reconciliation with the session lead.

**Pass evidence:** `test_daily_water`, `test_today_water`, profile checks,
Stop versus selected-day results with identical inputs, and a review of
history responsiveness. No independent calculation or new welfare rule.

## RM-3 · Shared roster

Owner: records for identity; session control for Start permission. Follow
[ADR-0319](../decisions/0319-experimenter-profiles.md) and
[ADR-0332](../decisions/0332-fresh-procedure-choice.md).

- [x] Preserve `_stage_roster`, `_roster_save` and
  [animals.py](../../host/tmaze/core/records/animals.py). Distinguish new
  animal, edit, pending list and saved roster. Keep separate rename, retire
  and removal paths. Never silently update an existing ID while registering
  a new one. Keep aliases, unknown fields and prior IDs intact.
- [ ] Add two synthetic animals, save once and reopen. Test alias collision,
  existing retired ID, another profile, an unapplied form, concurrent save
  and failed validation. Check the shared roster, daily filters and logged
  editor. No unsaved assignment may change the next Start.
- [ ] Verify an unset side and target can be registered. Test named cued
  refusal without a side, missing-target readout and legacy reward conflict.
  No procedure preselection, automatic stage transition or copied reward.

**Pass evidence:** `test_animals`, `test_records_manager_roster`,
`test_experimenter_profiles` and next-plan checks on synthetic inputs.

## RM-4 · Data management without new automation

Owner: existing records and processing commands. Depends on RM-1. Reuse
`_on_fit_pending`, `_on_generate`, `_on_import`, `_integrity_check`,
`_on_commit_records`, DLC handlers and their existing worker/queue paths.

- [x] Move commands into the dedicated tab. Retain reload, Excel import,
  folder access, profile locks, progress, errors, busy guards and stop
  controls. Show status outside the tab. No duplicate workers or implicit
  processing on navigation. Never launch real transfers, Git writes or DLC
  from tests; use doubles for side effects.
- [ ] Test alignment before report refresh, missing video, multiple segments,
  partial failures and stale reports. Preserve restrictions on [post-Stop
  timing edits](../decisions/0189-post-stop-manifest-edit-contract.md).
  Protect unsaved forms, unimported Excel edits and shrinking session lists.
  Never show a failed rebuild as current or a records check as file verification.
- [ ] Show that a commit covers saved shared record files, not only the
  selected profile. Simulate two editors, an unrelated staged file, Git
  unavailable, cancellation, success and a later water edit. Distinguish
  local commit, separate push and unverified recording copies. Preserve
  current manual responsibilities; no push, backup or recovery claims.

**Pass evidence:** `test_records_manager_chain`, `test_records_audit`,
`test_records_git`, `test_records_manager_dlc` and simulated job state
transitions including the rig-open refusal and a failure on another tab.

## RM-5 · Combined day and handoff

- [ ] For each package record revision, scope, commands, test counts,
  failures/skips, visual evidence, independent reviewer, unresolved risks
  and owner. Only check completed items supported by evidence. From `host/`,
  run focused modules with `python -m unittest tests.test_today_water`
  (replace or extend module names per package). Run
  `python -m unittest discover -s tests -t .` for behavior, test changes,
  uncertain scope and major integration, per [ADR-0328](../decisions/0328-gui-verification-by-risk.md).
- [ ] Inspect real Tk views in isolation at 1920 × 1080 with window chrome,
  a smaller usable window and Remote Desktop. Rehearse registration, weighing,
  two sessions, later supplement, gap repair, disputed ID, stale reports,
  shared commit review and processing failure. Check long warnings, keyboard
  focus, scroll access and the effect on the next animal. Ask a newcomer to
  explain the evidence without coaching. Record what was not exercised.
- [ ] Follow [agent workflow](../agent-workflow.md) for independent review
  of records, welfare and irreversible effects, fixes and regression checks.
  Update the [runbook](../operator-runbook.md) in the implementation change;
  add and index applicable decisions and document changed modules. No new
  launchers, schema, storage policy or changes to Experiment Control here.
- [ ] Report readiness by verified slice to RJ. Obtain separate approval for
  commit and any release work. A fresh full suite on the actual candidate,
  required independent reviews, isolated `000` rehearsal and human gate
  decision precede deployment. Independent operator handover is a separate
  rehearsal under [ADR-0327](../decisions/0327-gate-and-operator-handover.md).
  A passing layout check does not establish dummy eligibility or handover.

## Implementation record (20 December 2026)

Agent (Cursor) for RJ, owner RJ. Base `5c1f779`, changes uncommitted in the
dev worktree. Decision: [ADR-0337](../decisions/0337-records-manager-safe-daily-edit-and-one-water-account.md).
Every shell ran `dev_preflight.ps1 -AllowDirty` (PREFLIGHT OK) under
`drieu_t_maze`. Tests and visual checks used temporary synthetic records
only; no live checkout, live or scratch records, hardware or prototypes
were touched. Experiment Control files and its plan were not edited.

**Risks reproduced before the fix.** `test_records_manager_daily_save_load`
was run against a temporary export of `5c1f779` (window tests over
synthetic records): 9 of its 14 tests failed on their assertions. The
failures were the morning weight blanked on a return visit and on reopening
(risk 1), a loaded row moved to the next date and a date step not loading
that date (risk 2), and, after a declined reload, another editor's note lost,
the same field overwritten, an animal dropped by a roster save, a date range
overwriting their ad-lib time and their review notes overwritten (risk 3).
Three tests could not run on the old window (methods it lacks), including
the history-water one, so risk 4 was shown by tracing the code, not by a
failing test. Two date-range tests pass on both. All 14 pass now.

**Tests (from `host/`).** New: `test_daily_entry` (29),
`test_records_manager_daily_save_load` (24), `test_records_manager_water` (11),
`test_records_manager_roster_form` (9), `test_records_data_tab` (7) and
`test_records_edits.TestSpanConflicts` (4), `TestSpanReplacements` (1) and
`TestSpanAliases` (2).
The test window's experimenter profile and operator list are fixed by the
fixture, not read from the machine. Changed:
`test_records_manager_roster` (banner wording, unreachable folders),
`test_today_water`. Checklist modules, all OK: `test_session_detail` 18,
`test_session_annotations` 16, `test_rig_log_tab` 4, `test_daily_log` 65,
`test_records_edits` 25, `test_records_changelog` 14,
`test_experimenter_profiles` 18, `test_daily_water` 32, `test_animals` 86,
`test_records_manager_chain` 6, `test_records_audit` 40, `test_records_git`
17, `test_records_manager_dlc` 3. Full suite `python -m unittest discover -s
tests -t .` on the tree after both reviews' fixes: 4285 tests OK, no
failures; again on that tree over `b7aab4c` (the Metrics change committed
meanwhile): 4315 tests OK.
pyflakes clean on every changed module.

**By slice.**

- RM-1: six tabs in order, opening a tab runs nothing, Ctrl+S saves only on
  Daily entry, job buttons lock while Reload stays, the header names the
  profile, the person editing and the commit scope; an unreachable folder is
  named, not shown as an empty list. Sessions keeps **Save review notes** and
  **Review animal ID...** in view; list and details share a draggable split.
- RM-2a: one key transition; field-level merge over the current row; review
  of replaced or cleared values (default No); declined reload kept as a
  warning, never adopted; change-log failure reported as saved but not
  logged; date-range retry and review notes refuse another editor's change.
- RM-2b: panel, history, status line and chart read one account; 6.30 /
  1.70 mL, then 6.80 / 1.20 after a 0.5 mL save; unsaved draft not counted;
  re-read picks up a new session; archive copy counted once; list behind and
  folders offline withhold the figure; main supply only; saved zero; a
  disputed session leaves both animals' totals together.
- RM-3: New vs Edit form; existing or retired ID refused in New; pending
  list; unapplied form named; failed validation and another editor's save
  change nothing and keep the pending list; removal defaults to No.
- RM-4: the Data management tab calls only the existing handlers; folder
  buttons lock under a profile; progress and errors stay in the header.

**Visual check.** Real Tk window over synthetic records (harness outside
the repo) on a 3840 × 2160 display at 150 % scaling, at 1920 × 1032 (a
1080p screen less the taskbar) and 1366 × 700. All six tabs checked at the
smaller size. Fixed during the check: Daily history collapsing to zero rows
and the Save row falling off screen (form now scrolls with
`ScrollPanel`, no mouse wheel, ADR-0329); Sessions notes box squeezed out;
roster form pushed off screen and its Save hidden; an empty header line;
an unlabelled activities box.

**Not exercised.** Remote Desktop; a keyboard-only walkthrough; a newcomer
explaining the screen unprompted; the isolated `000` rehearsal; Excel import,
alignment, report refresh and offline tracking runs (only their wiring is
tested); ownership refusal on a retry; a failed write through the window
(the core is tested); timed access without volume, uncertain delivery,
unreadable archive, ignored session and confirmed or cleared IDs through
the window (`test_daily_water` and `test_today_water` cover the
calculation); the midnight re-read through the real clock (the test moves
the clock with a patch).

**Independent review.** A separate agent reviewed the tree before the last
round of fixes: nothing blocking, five should-fix and six minor findings,
all addressed:

- A new record could lose its prefilled baseline and method if another
  editor created the row meanwhile, write a duplicate when that row used an
  alias, and rewrite an untouched unusual method. The merge now compares a
  new record with a blank row, keeps the stored key and normalises only
  edited cells (`test_daily_entry`, `SaveGuardsTest`).
- The date-range edit wrote over saved values without showing them. It now
  lists old → new and asks, default No (`span_replacements`).
- The folder scan ran only at load, so a window left open overnight could
  show yesterday's total as complete. Re-reading now rescans, and a date on
  or after the last scan shows **not re-read**.
- A roster save cleared unsaved review notes. A refresh of the same session
  now keeps them; Reload still asks and discards.
- Conflict refusals (review notes, date range) were offered as a retry; they
  are now reported once (`_EditConflict`).
- Also: the **partial** rule moved into `DayWater.partial`; the panel's
  saved amounts read the same file as its total; the Daily record tooltip
  and the unreloaded-files warning wording corrected; tests added for the
  review decline, a rat reassigned before save, another experimenter's rat
  hidden, an unreadable daily file, alias rows and the overnight window.

A second independent review of those fixes found one blocking error the
first fix had introduced, four should-fix gaps and three minor points, all
addressed and tested:

- Blocking: on a brand-new record, clearing a prefilled baseline or method
  was shown in the review but the prefill was still written. A new record
  is now built from a blank row, so a cleared prefill saves blank.
- The midnight check relied on an explicit re-read. Cached water figures
  are now keyed by the day they were read, and the file-watch poll re-reads
  the recordings once after midnight. The open record's date is always read
  from the folders.
- The date-range edit wrote a second row for a day saved under an alias;
  it now finds that row and keeps its name, and refuses a day saved under
  two names.
- A Sessions filter that hides a session with unsaved notes now asks first
  and puts the filter back if declined.
- With an unreadable `daily_log.csv`, the water panel said "Not entered";
  it now says **Unknown (daily table unreadable)**.
- Minor: the date-range review shows labels ("Ad lib → Restricted");
  Generate and Import, after asking, discard unsaved notes as their prompt
  says; clearing an unrecognised stored method is now a change.

Not re-reviewed after this last round; the changes are small and each is
covered by a test that fails without it.
