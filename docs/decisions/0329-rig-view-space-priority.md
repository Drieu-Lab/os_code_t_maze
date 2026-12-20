# ADR 0329: Give session controls, faults and camera status first claim on Rig view space

- **Status:** Accepted
- **Date:** 2026-12-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Affects:** host/tmaze/ui/experiment_control.py, host/tmaze/ui/scroll_panel.py,
  host/tmaze/ui/camera_view.py, host/tmaze/ui/session_controller.py,
  host/tmaze/ui/behavior_view.py, host/tmaze/ui/tooltip_text.py,
  docs/operator-runbook.md
- **Supersedes / Superseded by:** —; first step (Checkpoint A) of the
  redesign in [docs/design/gui-design.md](../design/gui-design.md)

## Context

On the rig's 1920 × 1080 monitor (about 993 px of window height after the
title bar and taskbar) Experiment Control asked for 1126 px. Tk's pack
manager clips whatever was packed last, which was the wrong end:

- The status bar and the error badge were packed after the notebook, so they
  were cut off first.
- The left tool column (Solenoid test, reward and lick counts, training mode,
  audio cue test) shared one bottom strip with the Session panel. Its height
  pushed the camera's status, recording and calibration rows off screen.
- A long camera warning widened the window to about 1600 px, so on a smaller
  screen its Dismiss button left the window.

Notes could only be stamped with Ctrl+Shift+N, which needs keyboard focus in
this window and is unreliable over Remote Desktop ([0074](0074-timestamped-note-entries.md)).
The behavior readout's own Start/Reset buttons were easy to confuse with
starting a session.

## Decision

Keep the familiar layout and reorder what claims space first:

1. The status bar and error badge are packed before the notebook.
2. The Rig view has two columns. The left column holds the schematic and,
   under it, the tools in a `ScrollPanel` (`host/tmaze/ui/scroll_panel.py`).
   The right column holds the camera, the trial ribbon, the behavior readout
   with the trial controls and, packed first at the bottom, the Session panel.
3. The camera's status, recording and calibration rows sit in a footer packed
   before the preview. The preview shrinks only while it is cut off and grows
   only into spare room, between `PREVIEW_MIN_W` (160 px) and `PREVIEW_MAX_W`
   (480 px). Fitting to its own height alone shrank it every frame when the
   window sat at its natural size. Going beyond 480 px is part of the
   camera-dominant layout planned next.
4. The camera warning wraps at 640 px and its Dismiss button is packed first.
5. The tools column requests its full height, so a window at its natural size
   shows every tool, and gives way first when the window is shorter. It
   scrolls with the scrollbar only, which appears only when needed.
   The mouse wheel is left off because the column holds the pulse-width
   spinbox: wheeling past it could change a hand reward unnoticed.
6. The audio cue test starts collapsed behind a header button. The solenoid
   send status takes a row only while it has a message. At 1080p the column
   then fits without scrolling.
7. The Session panel gains a **Mark moment** button that runs the same code
   as Ctrl+Shift+N and shows `Marked HH:MM:SS` until the note log is reset.
   It shows the time, not a trial number, because the Notes dialog and the
   saved summary count trials from 0 while the trial ribbon counts from 1.
8. Start session and the cap-alert stop button use a larger bold style
   (`Session.TButton`; the cap style keeps its red text, [0190](0190-phase3-session-cap.md)).
9. The behavior readout's buttons read **Start count** / **Reset count**.
   They still control only that panel's local counter; the saved summary's
   statistics are collected separately and are unchanged.

No session logic, reward path, recording or saved data changes.

## Alternatives considered

- **Shrink fonts and padding everywhere** — fits 1080p today but clips again
  as soon as a warning or banner appears, and hurts readability.
- **Scroll the whole tab** — would let Start, Stop and faults scroll out of
  view, which the design forbids.
- **Mouse-wheel scrolling on the tools column** — rejected because of the
  pulse-width spinbox (point 5).
- **Show the trial number in the Mark confirmation** — would show a number that
  disagrees with either the ribbon or the saved summary until the numbering
  is reconciled.

## Consequences

- At 1080p, maximized or at the window's natural size (about 1367 × 992),
  every control is visible with no scrolling. At 1600 × 900 and 1280 × 800
  the tools scroll and the preview shrinks while the Session panel, status
  bar and camera rows stay visible.
- Once shrunk at natural size, the preview stays at that size until the
  window offers spare room (for example when maximized), because a window at
  natural size never has any.
- At 1280 px wide the window still needs 1367 px. Pause, the trial controls
  and Mark moment stay visible there, but the camera's Output / Browse row is
  cut at the right. The target monitor is 1920 wide; the camera-dominant
  layout will revisit width.
- The trial-numbering mismatch (0-based in notes and the saved summary,
  1-based on the ribbon) remains and needs an owner decision.
- Revisit when the camera-dominant Rig view replaces this layout.

## Evidence / links

- Plan: `experiment_control_gui_redesign` Checkpoint A; design in
  [docs/design/gui-design.md](../design/gui-design.md).
- Screenshots from an isolated harness (stub broker client, recorded video,
  no hardware) at 1920 × 1032, 1600 × 900 and 1280 × 800, with and without
  long warnings and the Bench banner.
- Test: `tests.test_session_day.SessionDay.test_mark_moment_button_stamps_like_the_hotkey`.
- Verification class: control visibility and a new control, so the full host
  suite ([0328](0328-gui-verification-by-risk.md)).
