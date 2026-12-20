# ADR 0345: Bind cued displays and automatic tracking setup to session history

- **Status:** Proposed
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/` (`experiment_control`, `rig_camera_layout`,
  `behavior_view`, `tracker_view`, `camera_view`)
- **Supersedes / Superseded by:** —

## Context

After Stop, the cued controller retains the finished trial table. Choosing
another animal and a cued procedure could put the previous animal's accuracy,
cue mapping, probe status and excursions beside the new animal's name.
Metrics already checked which recording the table belonged to.

Tracking startup runs 800 ms after launch. A session can start and stop
before then, or between two checks while DLC-Live loads. Looking only for a
currently active recording could let the profile change the task's position
source automatically after that first session.

## Decision

**Session control owns recording identity.** Rig performance, Behavior detail
and Metrics use the same `SessionControlView.metrics_state()` check. After
Stop, keep the final results only while Session still identifies that run.
When the procedure choice clears, use Session's displayed mode, not whichever
mode a screen happened to see last. Show excursions only for the matching
task activation time, including on the first refresh after another Start.

Keep the next plan on the ribbon, without the previous run's note marks.
Keep the separately labelled last-session water estimate. Trial controls
and movement collection through Stop still read the controller directly;
screen eligibility has no part in calculating the saved summary.

**Session control and Camera own recording history.** Before applying any
delayed profile settings, and again while waiting to select the head, check
Session's window-long `start_count()`, the current lock and Camera's retained
recording parameters (including standalone video). A start or an unreadable
history cancels the pending automation. Show why it was not applied. This
does not undo settings already applied or keep the manual switch locked
after Stop.

## Alternatives considered

- **Clear the controller and counters at Stop.** This would lose valid
  final results and couple display changes to the recording path.
- **Poll more often or take a baseline at the delayed callback.** Neither
  catches a recording that finished before the first check.

## Consequences

The Rig panel may briefly show dashes for excursions until Behavior has
measured the new session. A recording that starts before setup completes
leaves the remaining setup to the operator, even if that recording is short.
No session format, scoring, reward policy or saved tracking setting changes.
If Camera stops retaining its last recording parameters, it must still
remember that video started for the lifetime of the window.

## Evidence / links

- [System design](../system-design.md), §§1–3 and 8–10;
  [ADR-0335](0335-tracking-startup-per-experimenter.md) and
  [ADR-0342](0342-session-readouts.md).
- Synthetic checks: [session readouts](../../host/tests/test_session_readouts.py),
  [camera layout](../../host/tests/test_camera_layout_wiring.py) and
  [tracking startup](../../host/tests/test_tracking_startup.py). These use
  temporary sessions and fake devices, not a rig rehearsal.
