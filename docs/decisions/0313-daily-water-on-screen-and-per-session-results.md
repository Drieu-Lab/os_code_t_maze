# ADR 0313: Daily water on screen, and per-session results without a day count

- **Status:** Accepted
- **Date:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/records/today_water.py` (new),
  `host/tmaze/core/records/daily_water.py` (wording, gaps),
  `host/tmaze/core/records/daily_log.py`, `host/tmaze/core/records/dashboard.py`,
  `host/tmaze/core/records/records_git.py`,
  `host/tmaze/core/session/session_registry.py` (schema 10),
  `host/tmaze/core/session/session_detail.py`,
  `host/tmaze/core/session/session_summary.py` (schema 18),
  `host/tmaze/core/reward/delivery_check.py` (new),
  `host/tmaze/core/reward/deliveries.py`,
  `host/tmaze/core/session/bundle_audit.py`,
  `host/tmaze/core/session/bundle_audit_inputs.py`,
  `host/tmaze/core/session/session_start.py` (wording),
  `host/tmaze/core/records/session_ignore.py`, `host/tmaze/paths.py`,
  `host/tmaze/ui/rules_view.py`,
  `host/tmaze/core/phase3/session_cap.py` (wording),
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/records_manager.py`,
  `docs/records-schema.md`, `docs/operator-runbook.md`,
  `docs/system-design.md` §7 (WP-DC11c)
- **Supersedes / Superseded by:** — . Builds on
  [ADR-0310](0310-earned-rewards-in-the-benchmark-window.md) (earned count, no
  verdict) and [ADR-0312](0312-one-daily-water-calculation-and-identity-corrections.md)
  (the calculation).

## Context

ADR-0312 made one calculation of "today for this animal" but no screen used it:
Stop still showed only the session's own earned water (7.93 mL left instead of
7.86 mL when a manual 70 µL was also given), the Records Manager showed known
totals only, nothing could enter an identity correction, and Commit records did
not list the corrections file. WP-DC11c also had to show each session's
result. The companion plan asked for "distinct training days per phase".

## Decision

- **One gatherer, `today_water.today(...)`.** It reads the day's sessions from
  the bundle folders of every recordings root, so the session just closed
  counts once before the registry CSV is rebuilt, and passes them to
  `daily_water.day_water`. A root that cannot be reached or listed, a daily
  table, corrections file or session exclusion list that exists but cannot be
  read (strictly, with the writers' own checks), or a bundle that cannot be
  read withholds the supplement (`evidence_incomplete`) and never reads as
  zero. A file that is genuinely absent keeps its own rule (no exclusions, no
  corrections, no daily row). Each root is listed once per calculation, so a
  folder that fails part-way cannot drop a session silently. Ignored sessions
  and Bench / Test Runs are left out as in the registry.
- **One folder list (Review C).** `paths.phase3_recordings_roots()` is the
  scan folder, then the folder the rig writes new sessions to, then the
  archives, without repeats; Stop, the Records Manager's day water and
  Generate all use it. Stop no longer adds the parent of the closed session
  as an extra folder, so the two screens cannot list different sessions.
  This extends [ADR-0156](0156-recordings-roots-tracked-config.md): the write
  folder is now read even when the scan folder points elsewhere.
- **Stop** adds the day's water to the status line (`session ended: ... |
  today 0.14 mL of 8, supplement still to give ~7.86 mL`, or the number is
  withheld and says so). It is computed after the summary and manifest are
  written, never raises, and changes no saved file. A summary or manual-press
  file of this session that failed to save withholds the estimate.
- **The summary records the ledger at Stop (summary schema 17 → 18).**
  `delivery_record` is `{ledger_saved, rows, uncertain, task_from_ledger}`,
  taken when the ledger is closed: whether its last save succeeded, how many
  rows and uncertain deliveries it held, and whether the summary's task water
  came from it. A recording is then judged against its own record, not
  against a failure note that might not have reached disk, so the answer no
  longer depends on whether the notes or the ledger were saved first. A failed
  write that was saved again before Stop is complete.
- **One competing figure removed.** The summary and cap note keep their saved
  `water_target` fields but now read "Water target (this session only): ...
  (this session only; shortfall N mL)". The word supplement is kept for the
  day's figure; the runbook says to act on that one.
- **Records Manager** shows each rat's known water and the estimated remaining
  supplement, or why there is none, from the same gatherer as Stop (read from
  the folders at each Dashboard refresh, one scan per date), so a registry CSV
  that is behind cannot show a different figure.
  An **Animal identity correction...** button on the Sessions tab appends a
  decision through `identity_corrections.append_event` (operator required,
  evidence required for disputed / confirmed, animals checked against the
  roster). Commit records now also stages `identity_corrections.csv`, and its
  message lists it as an append-only log rather than as a file edited outside
  the Records Manager. The Dashboard's known water, the Daily table's task /
  manual / total cells and the water trend use the corrected selection. When
  the corrections file exists but cannot be read, the Daily water cells show
  `?` and the trend says "water unavailable" instead of drawing uncorrected
  values; a trend day is a session day only when a session is actually
  selected for that rat, so a corrected-away session is not drawn as 0 mL.
- **Evidence that may be incomplete withholds the estimate** (Review C). One
  check, `core/reward/delivery_check.py`, is shared by the registry's
  `delivery_check` column, the daily account and the bundle audit
  (`delivery_record` error). It names: a summary v16+ without
  `delivery_record`, a ledger whose last save failed, a ledger missing on a
  v16+ recording, one that cannot be opened or has no ledger header (never
  read as empty), unreadable or unfinished rows, fewer hand presses than the
  summary counted, rows or uncertain deliveries that differ from the record,
  and, when the summary's task water came from the ledger, a task volume that
  differs from it beyond the CSV rounding. `daily_water` reads any flag as a
  gap. Summaries v16–17 without the record were written only on this branch,
  never with an animal, and are treated strictly as incomplete (owner). Older
  recordings had no ledger and keep the failure-note check. A task or manual
  water cell that is present but not a volume is its own gap
  (`task_water_unknown`, `manual_water_unknown`), even when the other is fine.
  NaN and infinity are not numbers (`daily_water` treats them as unreadable;
  the daily table rejects them). The session detail shows the result as
  "delivery record: no problem found / INCOMPLETE (why) / not checked".
- **An uncertain first-reward write spends that session's first reward
  (Review C-06).** If the write to the board fails part-way the valve may have
  opened, so the rig does not send it again in that session; the uncertain
  delivery stays in the ledger. Refines
  [ADR-0272](0272-one-off-first-reward-in-shaping.md) and
  [ADR-0307](0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md).
- **The ledger saves when the write to the board started (Review C-07).**
  `host_iso` is the write start, not the moment the row was opened, so a
  reward written after the benchmark window closed is not counted inside it
  ([ADR-0310](0310-earned-rewards-in-the-benchmark-window.md)). Matching the
  board's echo still uses the registration time.
- **The repeat-session note at Session Start** now says Stop and the Records
  Manager's day figure already include the earlier sessions, and to set the
  supplement from it.
- **Water on/off clock times are never shown in the water view and never read
  as a volume** (owner, 2026-12-17, option B for DC11b-WATER-TIMES). A day with
  timed access and no volume shows the reason "timed bottle access was
  recorded without a volume"; a day with only on/off times and no volume shows
  "water was recorded as on/off times without a volume". The times stay in the
  daily table.
- **Session detail** also shows the frozen procedure name and this session's
  own edits (`procedure`, `session_edits`; "not recorded" when there is no
  prepared plan).
- **No count of training days per phase (owner, 2026-12-17).** The design never
  asked for one; the companion plan's DC11c line and Review C's "phase days"
  are amended. The rig lists each session with its recorded stage, mode,
  history flag, delivery flags and earned-in-window line. Which sessions count
  as a day in a phase, and whether to advance a rat, is the operator's decision.
- **Registry schema 9 → 10** adds `earned_in_window`, `delivery_check`,
  `procedure` and `session_edits`. `earned_in_window` is the one-line text of the
  session's own saved `progression` block (ADR-0310), blank when the procedure
  has no benchmark or the recording predates it, and a named placeholder when
  the block cannot be read. It is never pooled across sessions and is never a
  verdict.

## Alternatives considered

- **A day count with its rule printed.** Rejected by the owner: any rule is a
  readiness judgement the rig should not make.
- **Write "today" into the saved summary.** Rejected: the day changes after
  Stop (a later supplement entry, a correction); closed bundles stay as recorded.
- **Read the registry CSV at Stop or in the Dashboard.** Rejected: it is
  rebuilt separately and can lack the session just closed (Review C showed the
  Dashboard at 3.80 mL while Stop said 1.70 mL).
- **Compare the ledger with the summary's task pulse count.** Rejected: it
  is not shown that the two count the same events (top-ups, first rewards,
  resends), so it could withhold good days. The record taken at Stop is
  compared instead, and the task volume only when the summary took it from
  the ledger.
- **Rely on the write-failed note alone.** Rejected (Review C-01): the note
  and the ledger are saved separately, so a relaunch could find neither and
  count ~8 mL as given; and a write that recovered would withhold forever.
- **Keep Stop's extra "this session's folder" root.** Rejected: it made Stop
  and the Records Manager list different folders. Adding the write folder to
  the shared list covers the same case for both.
- **Re-send a first reward after an uncertain write.** Rejected: the valve
  may already have opened, and a second reward is a welfare and data error.

## Consequences

- Readers that pin registry schema 9 must accept 10 (columns are read by name),
  and summary readers 17 must accept 18 (one added key).
- Any dev-branch recording from summary v16–17 now reads as incomplete; none
  was made with an animal.
- The day's figure may be withheld more often than before: a damaged or
  disputed file now asks a human instead of being read as zero.
- The Stop line is a status sentence, not a pop-up; the full account is in the
  Records Manager.
- A correction is saved as a decision, not applied to any recording. Detecting
  conflicting copies automatically is still FW-0116.

## Evidence / links

- `host/tests/test_today_water.py`; ADR-0312 tests (`test_daily_water.py`);
  C-07 in `test_deliveries.py`; C-01 and C-06 relaunch tests in
  `test_session_rules_wiring.py`.
- Design: `docs/system-design.md` §§7, 8.
