# ADR 0269: A failed rule-event write shows on the Rules tab and the red badge; Phase 3's file writes join the badge

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/rules_view.py` (`_open_log`, `_ensure_log`,
  `_log_event`, `_write_failed`, `_log_status_line`, `set_session_context`,
  `_poll`), `host/tmaze/core/runtime_errors.py` (`disk_write_warning`, three
  `SOURCE_HELP` lines), `host/tmaze/ui/phase3_controller.py`
  (`_record_write_result`, `_write_warn`), `host/tmaze/ui/session_controller.py`
  (`_write_warn` calls the shared wording; text unchanged),
  `host/tmaze/ui/tooltip_text.py` (`rules.log`)
- **Supersedes / Superseded by:** — (narrows the "Raised by the review and not
  changed" note of [ADR-0245](0245-rules-shaping-session-mode.md)'s follow-up
  without reversing it; extends [ADR-0121](0121-surface-phase3-write-failures.md),
  [ADR-0174](0174-durable-and-surfaced-bundle-writes.md) and
  [ADR-0255](0255-visible-runtime-errors.md); follows the "shared by default"
  rule of [ADR-0264](0264-guards-shared-by-the-task-tabs.md); work package
  WP-4G11 of the shared guard package)

## Context

The Rules tab writes every rule event (reward, top-up, suppression, profile
change) to the session's `task/rules_<id>.csv`. Two failures were nearly
invisible:

- **The session's file cannot be opened.** The tab's small log line said
  `log: error (OSError)`. The next rule event then opened a loose file in
  `track_logs/` instead, and the log line showed that file's name. So the
  error disappeared within seconds, and the session's events sat outside the
  bundle. ADR-0245's follow-up recorded the owner's choice not to put this on
  the Session panel's status line. The checker reports it only afterwards ("the
  bundle lists no task file").
- **A row cannot be written.** It was dropped without a word
  (`except Exception: pass`).

The water count did not depend on the file, so the summary's water was right
in both cases.

Phase 3 shows its own trial-file and excursion-file write failures only on its
status line (`!! DISK WRITE FAILED: <file> - data not saved !!`, ADR-0121): no
badge, no note. Other rig file writes (the head file, the video's frame file)
go to the red badge, which adds an `auto:write_failed` note while recording
(ADR-0255). The `!! DISK WRITE FAILED ... !!` text was written twice, in Phase 3
and in the Session panel.

## Decision

Owner, 2026-12-10:

- **The Rules log line warns, and keeps warning.** While a rule-event write has
  failed, the log line starts with the same `!! DISK WRITE FAILED: <file> - data
  not saved !!` as Phase 3. A failed row write clears with the next row that is
  written. A session file that could not be opened stays in the warning until
  the session is released (at Stop), because every later row goes to a loose
  file.
- **The loose file is kept and named.** It still holds the rows, so it stays.
  During a session the log line names it as `log: <file> (loose, not in the
  bundle)`. Because the screen forgets it at Stop, the Rules tab also adds an
  `auto:write_failed` note to the session, "rule events go to the loose file
  track_logs/<file>, not to the bundle" (owner, at review), so the bundle's
  notes say where the rows are.
- **The wording stays shared** (owner, at review): in the loose-file case the
  prefix still says "data not saved" for the session's own file, and the rest
  of the line says where the rows went.
- **The red badge.** Each failure reports `rules_log_file` as a write failure,
  so while a session records, the Session panel adds one `auto:write_failed`
  note for it (ADR-0255). The Session panel's status line is unchanged, as
  ADR-0245 decided.
- **Phase 3 too.** A failed write of its trial file or excursion file reports
  `phase3_trial_file` / `phase3_excursion_file` as a write failure, so it gets
  the badge and one note per file per session. Its status line is unchanged.
  The two tabs now treat a failed data-file write the same way.
- **One wording.** `runtime_errors.disk_write_warning(names)` builds the
  `!! DISK WRITE FAILED ... !!` prefix for the Rules tab, Phase 3 and the Session
  panel. No words change.
- A failed open now also closes a file that was opened before the header row
  failed, instead of leaving it open.
- The warning text is rebuilt by the writing thread when a failure is added or
  cleared; the screen's 100 ms poll only reads it, without taking the lock the
  writing thread holds while it writes. So a stalled disk cannot also stall
  the Rules screen.

## Alternatives considered

- **The Rules log line only, no badge.** Rejected: the log line sits at the
  bottom of the Rules tab, and the badge is visible from every tab. The badge
  also brings the session note without any new code in the Session panel.
- **Also the Session panel's status line.** Not done: it would reverse the
  ADR-0245 decision. The badge already shows on every tab.
- **No loose file during a session** (rows lost, warning kept). Rejected: the
  loose file holds the rows, so it can still be found by hand.
- **Leave Phase 3 on its status line only.** Rejected under "shared by
  default": there is no reason for the tabs to differ.

## Consequences

- A rule-event file that cannot be written now shows within a second, on every
  tab, and the session's notes say so. What fires and what is counted do not
  change.
- Cohort 1 (Phase 3) sessions: in a normal session nothing changes. A failed
  write, which was already a status-line warning, now also turns the badge red
  and adds one `auto:write_failed` note per file.
- A file that keeps failing reports on every write. The badge counts each one,
  and the console prints at most one line per 30 s (ADR-0255).
- **Known and left:** on a disk where files can be created but their header
  row cannot be written, each rule event tries a new loose file, so several
  empty `rules_<time>.csv` files can be left in `track_logs/`. They hold no
  data and the badge reports each attempt.

## Evidence / links

- Tests: `host/tests/test_runtime_errors.py` (`DiskWriteWarningTests`);
  `host/tests/test_session_rules_wiring.py`
  (`test_session_file_that_cannot_be_opened_keeps_warning_all_session`, which
  also checks the loose file's rows and the note naming it after Stop,
  `test_a_loose_file_that_cannot_be_opened_either`,
  `test_a_row_that_cannot_be_written_warns_until_the_next_good_row`,
  `test_a_clean_session_shows_no_write_warning`);
  `host/tests/test_session_phase3_wiring.py`
  (`test_disk_write_failure_goes_to_the_badge_and_one_note`; the pinned
  status-line texts pass unchanged).
- Plan: shared guard package, WP-4G11 (owner decisions 2026-12-10, pair B).
