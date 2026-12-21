# ADR 0349: Show the prepared session first in Camera Task

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of RJ
- **Affects:** `experiment_control`, `task_view`, `camera_task_view`,
  `session_preview_view`, `phase3_controller`, [system design §3](../system-design.md#prepare-and-preview)
- **Supersedes / Superseded by:** Partly supersedes [ADR-0051](0051-phase3-in-tab-progress-visualization.md)
  for Camera Task only. Classic Task and the Rig ribbons keep their existing roles.

## Context

A new operator needed to see which animal and procedure were selected,
what the animal would experience, warnings and the next action. In Task,
disabled rule fields, camera diagnostics and setting keys crowded out the
effective plan. After the first visual review RJ also requested removing
the second cue ribbon from Camera Task.

## Decision

For `--layout camera`, group the existing selectors, a readable preview and
the board and liquid readouts under **Prepare a session**, **This session**
and **Before Start**. **Choose a procedure…** is display text, never an
option, saved value or recommendation. Preparation still owns the plan;
the overview consumes the same proposed values, schedule and refusal as
the comparison. Keep the existing editors and their refreshes behind
**Settings & sources…**. Size comparison columns using the rendered font
in both layouts so the values and sources remain reachable.

Use the plan's effective settings, including zero probabilities. An unused
default is not a reward contingency. Show the removal of a limit even when
the comparison no longer has that row. A refusal or shared draft is not a
session plan: hide the old trials, session probe control and cue warning.
Change a shared probe default only in the explicitly labelled editor.

Keep the scrollable, highlighted **Planned trials** list across Camera Task
and mark provisional schedules. Do not build its compact ribbon. Both Rig
ribbons and Classic Task still use the controller's published snapshot.

**Open Rig view** changes tabs only. Session control still owns Start and
the recording lock. The Task shortcut shares the Rig confirmation, command,
lock and last reported mode. Check the lock again after confirmation because
Tk can process other events during a dialog. When Free Roam is already
reported, call the action **Restart Free Roam…**: it resets the board clock.
Never send on selection or redraw, or treat a request as a board report.

## Alternatives considered

- **A separate setup form** would need to duplicate preparation and keep
  its edits and warnings synchronized with Start.
- **Keep both progress displays in Camera Task** would repeat the Rig
  ribbon and leave less space for the list and actual plan.
- **Hide Free Roam when selected** would remove a deliberate clock restart
  needed with rollback firmware.

## Consequences

Detailed edits take another click. On shorter screens the overview scrolls
separately from Planned trials. No new session defaults, procedure choice,
reward policy, recorded fields or next-session state are introduced. A
change of animal or Stop still clears the procedure and edits.

## Evidence / links

- RJ's 2026-12-20 Camera Task review and follow-up to the dev checkout at
  `8bcc7fc`; synthetic Tk rehearsal at 1920 × 1032 and 1366 × 768. No hardware.
- [Focused Tk tests](../../host/tests/test_camera_task_view.py),
  [fresh choice](0332-fresh-procedure-choice.md),
  [Camera Rig view](0330-camera-led-rig-view.md) and
  [operator steps](../operator-runbook.md#4-task-setup-task-tab).
