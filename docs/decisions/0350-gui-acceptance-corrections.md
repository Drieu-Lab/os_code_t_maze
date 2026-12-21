# ADR 0350: Use the displayed identity, session clock and saved daily evidence

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** Session control, Camera Task, Rig and Metrics, recording scans, Records Manager Sessions
- **Supersedes / Superseded by:** —

## Context

Review of `33d33b7` found a hidden animal ID fallback, a probe display
that confused an empty schedule with Off, a scan that accepted a manifest
by filename alone and a daily supplement read from an old session list.
During the supervised `000` rehearsal the Free Recording clock was blank
even though the session recorded its start and end.

## Decision

- Session control reads the displayed Task ID at Start and checks it again
  after questions. Without a profile the board can still fill the visible
  field. Clearing it never selects a remembered ID behind the scenes.
- In Free Recording, Rig and Metrics show elapsed time from the existing
  session timer. Stop freezes it. Shaping and cued training clocks, pause
  accounting, video segments and limits keep their own meanings.
- Camera Task shows the prepared probe switch separately from the absence
  of a drawn threshold. No schedule or reward decision changes.
- For the recording status and day account, a manifest must open and parse
  as a JSON object. Report a gap for the affected date unless an excluded
  ID or another readable copy resolves it. Check only the requested date
  during a day lookup. Stop may include a just-closed folder before its
  manifest exists; failure to check the file is not proof of absence.
- Choose the first readable manifest in folder order before deduplicating
  sessions or deciding Bench status, both for the registry and daily water.
  If the indexed path no longer matches that copy, mark the list behind
  and withhold historical totals until rebuilt. Keep damaged folders
  discoverable for audit. This does not compare the contents of two
  readable copies.
- Sessions uses the same saved daily snapshot and animal aliases as the
  daily history. Refresh the selected metrics without changing the notes
  editor. Withhold the supplement on conflicting water rows, unreadable
  evidence or an active identity correction. The recorded animal stays
  on the session; review the affected days in Daily entry.

## Alternatives considered

- Using a remembered ID or stale registry amount would let the displayed
  identity or current daily log disagree with the action or report.
- Starting another timer on a tab switch would measure time on screen.
- Changing procedure defaults or repairing manifests during a scan would
  change the experiment or original evidence.

## Consequences

The all-date inventory now reads manifest contents. This checks readability,
not full bundle integrity. No changes to firmware, file formats, task
settings, historical bundles or launch commands. Recheck the affected
workflows on the release candidate; implementation is not deployment approval.

## Evidence / links

- [System design §§3, 7–10](../system-design.md), [operator runbook](../operator-runbook.md)
- [Rig readouts](0342-session-readouts.md), [previous rehearsal](0348-gui-rehearsal-corrections.md),
  [Task overview](0349-camera-task-overview.md)
- `host/tests/test_session_free_wiring.py`, `test_camera_task_view.py`,
  `test_records_manager_roster.py`, `test_today_water.py`,
  `test_session_detail.py`, `test_records_manager_water.py`
