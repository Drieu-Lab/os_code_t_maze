# ADR 0330: Offer a camera-led Rig view, chosen once at launch

- **Status:** Accepted
- **Date:** 2026-12-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** host/start_rig.bat, host/tmaze/ui/experiment_control.py,
  host/tmaze/ui/rig_camera_layout.py, host/tmaze/ui/spatial_ribbon_view.py,
  host/tmaze/ui/camera_view.py, host/tmaze/ui/session_controller.py,
  host/tmaze/ui/trial_control_bar.py, host/tmaze/ui/phase3_controller.py,
  host/tmaze/ui/rules_view.py, host/tmaze/ui/tooltip_text.py,
  host/tmaze/core/phase3/spatial_ribbon.py, host/tmaze/core/phase3/phase3_log.py,
  host/tmaze/core/phase3/trial_sequence.py, host/tmaze/core/session/rig_readouts.py,
  host/tmaze/core/session/port_counts.py, host/tmaze/io/single_instance.py,
  PROGRAMS.md, docs/operator-runbook.md, host/README.md
- **Supersedes / Superseded by:** —; second step (Checkpoint B) of the
  redesign in [docs/design/gui-design.md](../design/gui-design.md), after
  [0329](0329-rig-view-space-priority.md)

## Context

Ravi reviewed a camera-dominant Rig view (design revision 3): the full camera
field as large as the screen allows, a spatial trial ribbon, a few large
behavioral figures, and the engineering controls (schematic, solenoid test,
counts, training mode, speaker test) out of the way until needed. The
familiar layout from [0329](0329-rig-view-space-priority.md) caps the preview
at 480 px and gives the schematic and tools a permanent column.

The new view must not become a second application. Both views have to drive
the rig through the same router, camera, tracker, task controllers and
session controller, so plans, commands, records and shutdown cannot differ.
Switching views mid-session would risk a session half-owned by widgets being
destroyed.

## Decision

1. **One layout per run, chosen at launch.** `experiment_control` takes
   `--layout classic|camera` (default `classic`); `start_rig.bat --layout
   camera` passes it through. The choice is read before any widget is built
   and fixed for the life of the window; there is no switch in the window.
   Both layouts are built by the same `main()` with the same controllers and
   callbacks; only where the widgets sit differs.
2. **One controlling window per PC.** `io/single_instance.py` takes a named
   Windows mutex before any window is built; a second Experiment Control
   refuses to start with a message. Windows releases the mutex when the
   process ends, so a crash never leaves a stale lock. The name is per
   Windows session (`Local\`): the rig PC has one logged-in operator, and
   Remote Desktop into that session shares it. If Windows cannot create the
   mutex for another reason, the rig starts rather than being blocked by
   the guard.
3. **Camera layout.** Header line, then the camera column and a side column,
   the ribbon, and the action bar, packed so the header and action bar keep
   their rows and the camera gives way first:
   - **Header** (`RigHeader`): animal, mode and stage, profile, trainer, Start
     time, Experimental or Bench, the session state (Not recording / Training
     active / Training paused / Limit reached / Fault / Session closed),
     behavior and video saving, and training time against the limit. It
     reads the new read-only `SessionControlView.header_state()` and the
     camera's `health()`.
   - **Camera**: the full frame, fitted to the space with the 0329 rule; the
     width cap comes from the screen width less 720 px kept for the side
     column. Its status, recording and calibration rows move into the
     **Camera & tracking** panel (`CameraView(controls_parent=...)`); the
     warning banner stays on the preview.
   - **Center licks / Valve pulses** overlays (`PortSignals`) count rising
     edges on the pin map's center lick channel and the firmware's REWARD
     echoes for the center port. The SOL acknowledgement of the same pulse
     is not counted, so each pulse counts once. They count from Start to
     Stop only, reset at the next Start and stay frozen in between. They are
     diagnostics, not intake.
   - **Side column** with four panel buttons: **Readouts** (default),
     **Camera & tracking**, **Rig diagnostics** (the schematic and every
     tool from the classic left column, scrolling) and **Behavior detail**
     (the full Behavior panel). As in the classic layout, the Behavior panel
     and the trial controls are built whenever the tracker is available,
     whichever side panel is shown, so `behavior_summary()`, which the saved
     summary reads, accumulates the same way. The schematic's blinking
     session-limit banner ([0190](0190-phase3-session-cap.md)) is under
     **Rig diagnostics**; the header's red "Limit reached" replaces it on
     the main view.
   - **Readouts** (`RigReadouts`, text from `core/session/rig_readouts.py`):
     for a cued session, Completed / Overall / Recent / Trial limit, accuracy
     per cue with the animal's mapping, Excursions, Choice patterns,
     estimated water and the probe status. For shaping, Earned events, Event
     limit and the saved benchmark (reference only). Every figure is an
     existing calculation: `phase3_stats.compute`, the Behavior snapshot, the
     controllers' new read-only `training_progress()` (the same count and
     clock their limits use) and the port counts. Cue-aware alternation is
     shown only when the rig computes it (the alternation intervention is
     on); otherwise "not measured". Shaping recordings show dashes for
     excursions, because the Behavior panel accumulates them for cued
     sessions only.
   - **Spatial ribbon** (`SpatialRibbonView` over the pure
     `core/phase3/spatial_ribbon.py`): one column per trial, right lane above
     left, a ring on the cued side, a dot on the choice, ✓ / × / skip / no
     cue, and a probe band that tells the drawn trial, the trial that started
     the probe (reward withheld) and the follow-ups apart; dashed and "?"
     marks are provisional. 21 trials under the camera (wide) or 11 in the
     side column (compact); switching keeps a selected trial in view. It
     follows the current trial until browsed (arrows, slider, Shift+wheel)
     and returns with **Current**. **Show current & upcoming cues** can hide
     what comes next. Operator marks show as dots on their trials. Trial
     numbers are the trial CSV's 1-based numbers. The snapshot gains
     `probe_windows` for the draw range. Shaping hides the ribbon.
   - **Action bar**: the same Session panel, arranged in one row
     (`SessionControlView(bar=True)`): Mark moment, Notes, Rig note, the
     status line, **Manual reward** (opens Rig diagnostics; it sends
     nothing), the trial controls in a row with Pause last
     (`TrialControlBar(horizontal=True)`), and Start/Stop at the right end;
     Trainer, Stage, disk, mode and the recording boxes below.
4. The window opens maximized in the camera layout.

The classic layout is unchanged and stays the default until both layouts have
been checked against the same plans, commands, records and shutdown
(Checkpoint B's remaining work).

## Alternatives considered

- **A layout switch inside the window** — rejected: rebuilding widgets that
  hold a live session, camera and task controllers is where the two views
  could disagree.
- **A separate camera-view application** — rejected: two programs would each
  need the broker, camera and session, the thing the plan forbids.
- **Count SOL and REWARD lines for Valve pulses** — would count each pulse
  twice, and a SOL from a valve test is not a reward echo.
- **Derive missing measures (for example cue-aware alternation without the
  intervention, or excursions for shaping) in the view** — rejected: the
  readouts must match what the session saves.
- **Keep Skip, +Trials and the block toggles off the main view** (the design
  drawing shows only Pause) — rejected for now: live trial controls must stay
  reachable, and the classic layout shows them all. The row can be trimmed
  once Metrics carries them.

## Consequences

- Operators can try the camera layout with `start_rig.bat --layout camera`;
  without the flag nothing changes.
- Two changes reach the classic layout too: a second Experiment Control on
  the same PC is refused (including a dev window while the live one is
  open, which the dev rules already forbid), and an unknown command-line
  argument now stops the program. `start_rig.bat` checks `--layout` before
  launching, so only a direct launch with a wrong argument is affected. The
  live checkout gets the guard only when it moves to this code at a gate.
- The header and readouts poll every 250 ms. An unexpected error in a
  refresh is printed once to the console and polling continues, so the
  header cannot freeze silently on a stale state.
- The readouts read the training clock about eight times a second.
  `TrainingClock.check` is idempotent under its lock, but for a trial-count
  limit the recorded time the limit was reached can come from this poll, a
  few milliseconds from the trial that reached it.
- At 1920 × 1032 (wide ribbon) the preview is about 785 px wide; compact
  gives it about 1010 px. At 1600 × 900 it shrinks to about 620 px with
  every control visible. Narrower screens are not supported yet, as in 0329.
- The trial-numbering mismatch noted in 0329 (0-based in Notes and the saved
  summary) still stands; it is fixed separately.
- Not yet checked on the rig hardware or over Remote Desktop.

## Evidence / links

- Design: [docs/design/gui-design.md](../design/gui-design.md); Rig view
  revision 3 canvas.
- Screenshots from the isolated harness (stub broker client, recorded video,
  patched read-only getters for a synthetic cued session at trial 74 with a
  probe; no hardware): wide and compact ribbon, each side panel, long camera
  warning with the Bench banner, 1600 × 900, and the classic layout.
- Tests: `tests.test_spatial_ribbon`, `tests.test_rig_readouts`,
  `tests.test_single_instance`,
  `tests.test_trial_control_bar` (horizontal bar),
  `tests.test_session_day.SessionDay.test_camera_layout_reads_the_running_session`,
  `tests.test_session_day.SessionDay.test_bar_arrangement_keeps_the_same_start_button`,
  `tests.test_session_rules_wiring` (`test_training_progress_counts_limit_events`).
  Between them they cover two probe windows, the readout title at the
  end of the plan, overlay counting from Start to Stop and the header
  polling through a refresh error.
- Same plans, commands, records and shutdown in both layouts:
  `tests.test_session_day.CameraLayoutSessionDay` re-runs the whole session
  day (plans, trials, rewards, notes, failed writes, Stop, quit and window
  close) with the Session panel in the bar arrangement. Both layouts share
  `on_close`, `quit_rig` and the trial-control factory, and the camera-only
  parts (`rig_camera_layout`, `spatial_ribbon_view`) send nothing and write
  no files.
- Verification class: a new layout and launch option, so the full host suite
  and an independent review ([0328](0328-gui-verification-by-risk.md)).
