# Records Manager: interim implementation checklist

**Prepared 20 December 2026 for RJ · Baseline `a8fddef` · Not started.**
Read the [design brief](records-manager.md) first. This lists future work,
not authorization to change code, run the rig, commit or release. Monday
21 December is a usability target. Ship no unverified shortcut to meet it.

## Before implementation

- [ ] Obtain explicit implementation approval and name a human owner. Confirm
  the current revision, applicable release, open findings and file ownership
  with the Experiment Control implementer. Do not edit their plan, prototypes
  or session controls. Stop on conflicting changes or scientific decisions.
- [ ] Follow [AGENTS.md](../../AGENTS.md) and [CONTRIBUTING](../../CONTRIBUTING.md).
  Every shell starts at the dev root with `. .\host\dev_preflight.ps1`;
  require `PREFLIGHT OK`. Use `-AllowDirty` only mid-package. Check
  `python -c "import tmaze; print(tmaze.__file__)"` resolves inside this
  worktree under `drieu_t_maze`. Check `git status` before edits. No live
  checkout, live records, real operators' data, network archives or hardware.
- [ ] Use temporary synthetic records, sessions and isolated preferences.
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

- [ ] Inventory toolbars, keyboard routes, status lines, dialogs and enabled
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

- [ ] Add `host/tests/test_records_manager_daily_save_load.py`. Save a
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

- [ ] Trace `_daily_water_cell`, `_day_water`, `_water_trend` and Stop.
  Reuse [today_water.today](../../host/tmaze/core/records/today_water.py)
  and [daily_water.day_water](../../host/tmaze/core/records/daily_water.py).
  Show one saved account for the selected day. Match the corresponding
  history row and Weight & water with the same inputs. Reuse per-date scans;
  invalidate stale results on refresh, save, identity correction or changed
  inputs. Do not scan every recording folder once per history row.
- [ ] Show total, contributing sources, uncertainties and excluded amounts.
  Mark stale history and withhold unsupported figures, rather than substituting
  zero. Preserve existing liquid credit rules. Keep estimates separate from
  measured values, timed access, drafts and the actual supplement field.
- [ ] Synthetic case: 8 mL target; two distinct sessions with 4.0 mL task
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

- [ ] Preserve `_stage_roster`, `_roster_save` and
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

- [ ] Move commands into the dedicated tab. Retain reload, Excel import,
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
