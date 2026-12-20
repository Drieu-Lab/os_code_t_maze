# ADR 0338: Metrics tab: one trial axis for every plot, an inspected trial, and a live session strip

- **Status:** Accepted
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; layout choices by the owner
- **Affects:** new `host/tmaze/core/phase3/trial_axis.py` (`TrialAxis`,
  `trial_readout`, `window_text`), new `host/tmaze/ui/metrics_tab.py`
  (`MetricsTab`, `MetricsSessionStrip`), `host/tmaze/ui/phase3_traces_view.py`,
  `host/tmaze/ui/phase3_choice_raster_view.py`, `host/tmaze/ui/metrics_style.py`,
  `host/tmaze/ui/trial_control_bar.py` (`keys`),
  `host/tmaze/ui/session_controller.py` (`request_stop`, `mark_moment`,
  `status_text`, `mark_text`), `host/tmaze/ui/experiment_control.py`
  (`task_readers`, `select_tab`, `finish_metrics_tab`),
  `host/tmaze/ui/tooltip_text.py`, `host/tests/test_trial_axis.py`,
  `host/tests/test_metrics_tab.py`
- **Supersedes / Superseded by:** Partly supersedes ADR-0127 (the raster now
  sits under the traces and shares their viewport and window instead of
  riding beside them with its own) and refines ADR-0116 (one viewport for both
  plots). ADR-0114, 0117, 0118 and 0237 are otherwise unchanged.

## Context

Checkpoint E of the Experiment Control redesign (`docs/design/gui-design.md`,
"Metrics: compare changes across the current session") asks for the session's
measures on a common trial axis, probe periods shaded the same everywhere, one
cursor that inspects the same trial in every plot, the averaging window
identified, plot controls and past-session comparisons on demand, and live
recording status, alerts, Pause/Resume and Stop reachable from Metrics. It also
says not to infer a cause from coincident changes.

The measures already existed (ADR-0114, 0118, 0127, 0237): overall and per-cue
accuracy, side bias, alternation, win-stay, lose-shift, the cue schedule's
switch rate beside the animal's, the ITI, non-stem excursions with their timing,
and the trial-by-trial raster. What was missing:

- The traces and the raster sat side by side with separate Window, Width,
  scrollbar and Latest controls, and their x-limits differed by half a trial,
  so the same trial was at different places and the raster's accuracy line
  could use a different window from the traces.
- No way to inspect one trial across plots.
- Probe shading used 0.13 opacity in the traces and 0.12 in the raster, and
  the raster ignored the Probe toggle.
- The window was named only in a tooltip.
- The Metrics tab carried no session state or actions. The window's status
  bar shows only the broker connection and the error badge; Pause, Stop, the
  fault state and Resume refusals were only on the Rig view.

## Decision

The owner chose a full session strip, stacked plots on one trial axis, and
plot options behind a toggle that starts open.

1. **One trial axis.** `TrialAxis` (pure, in `core/phase3`) holds the
   viewport width, left edge and follow-latest flag (the ADR-0116 rule,
   through `compute_viewport`), the rolling window, the probe shading switch
   and the inspected trial. The Metrics tab gives the same axis to both
   plots. Each plot reports its data extent and the axis spans the largest,
   so a reference session or an open non-stem gap moves both. Both use the
   traces' x convention (trial n centred on n, extent = last trial + 0.5) and
   the same horizontal figure margins (`metrics_style.PLOT_LEFT/RIGHT`), so a
   trial is at the same pixel column in both when they are the same width.
2. **Stacked layout.** The raster sits under the traces at full width. The
   two share the tab's height through grid weights 4:1, so on a short screen
   both shrink rather than one being cut off. The traces panel owns the
   Window, Width, scrollbar and Latest. The raster built with
   `axis_controls=False` keeps only its Rolling accuracy, Cue lane and
   Excursions toggles. Built alone, it keeps its own controls as before.
3. **Inspected trial.** A left click in any plot sets the cursor to the
   nearest recorded trial; clicking it again or **Clear** removes it. A
   dashed line marks it in every plot. The line under the traces lists what
   was recorded at that trial: cue side and whether it switched, choice and
   outcome, probe or block, the rates at that trial, the ITI median, the
   non-stem trips before it with when the first happened and how long before
   the trial's start, and the windows used. Without a cursor the same line
   names the windows ("Rates: rolling over the last 20 completed trials").
   The text states facts only and never links them; the tooltip says
   coincident changes do not show a cause. A cursor past the last trial is
   cleared when a new session starts.
4. **Consistent shading.** Block and probe spans use one opacity
   (`metrics_style.SPAN_ALPHA` = 0.13) in both plots, and the traces' Probe
   toggle shades or clears probe runs in both.
5. **Plot options.** One button on the traces' control row,
   **Hide plot options** / **Show plot options**, hides or shows the Show grid
   and the Reference row together. It starts shown. Hiding changes nothing
   that is drawn. Window, Width and the other settings stay visible because
   the window line refers to them.
6. **Session strip.** At the top of the tab: the session state by the
   camera-led header's rules (`rig_readouts.header_status`: red for a fault
   or the session limit, amber when paused or stopping), the training clock,
   video saving, **Mark moment**, **Pause/Resume**, **Stop session** and
   **Back to Rig view**, with the Session panel's status line (including
   Resume refusals and fault messages) and the last mark below. Stop calls
   the Session panel's new `request_stop()`, the same `_stop_session` the Stop
   button runs, enabled whenever a session is recording (so it also retries
   an unfinished Stop) and never starting one. Pause is a `TrialControlBar`
   with `keys=("pause",)` on the same callbacks, so Resume still goes through
   the fault check. Mark moment is the Session panel's own. Start stays on
   the Rig view only. Both layouts get the same strip. If the session state
   cannot be read, the strip says so in amber rather than "Not recording",
   and Stop stays available while the Session panel reports a session.

The plots keep their state while the tab is hidden, so going to the Rig view
and back keeps the zoom, scroll position, inspected trial and plot options.

## Alternatives considered

- **Status strip without actions.** Rejected by the owner: an operator watching
  the plots should be able to pause or stop without switching tabs.
- **Move the whole Session panel out of the tabs.** Rejected by the owner: it
  costs plot height on every tab and is a larger layout change.
- **Keep the plots side by side and only link their controls.** Rejected by the
  owner: a trial would still sit at different horizontal positions in the two
  plots, so "the same trial" is harder to read.
- **Put the window into every subplot's axis label.** Tried; two-line labels
  overlapped on the six stacked subplots at 1080p. The window now has one line
  under the plots and remains in the cursor readout and the raster's
  accuracy label.
- **A second Stop with a confirmation.** Not done: the Rig view's Stop has no
  confirmation, and a different behaviour on Metrics would be surprising.
- **Hover instead of click for the cursor.** Not done: the plots redraw on a
  poll, and a click keeps the trial fixed while the operator reads it.

## Consequences

- One click on Metrics stops a session, as on the Rig view. The button is
  labelled **Stop session** and sits apart from the plot controls.
- With the options open at 1366x768 the six trace subplots are short; hiding
  the options gives them most of the height. The labels of neighbouring
  subplots can touch when they are very short, as before.
- The cursor readout describes only the live session, not the reference
  session.
- A third view on the tab would only need the same `TrialAxis`.
- The raster's y-label is now just "choice": the longer "(green correct /
  red incorrect)" was clipped in the shorter stacked plot. The colours are
  explained in its tooltip.
- The figure margins are in pixels, so each plot redraws when its canvas is
  resized (including when Plot options are hidden or shown).
- The Metrics tab imports shared helpers from the camera layout module; if
  that import fails, Experiment Control prints why instead of silently
  dropping the tab.
- The low-disk warning still appears only in the Session panel on the Rig
  view, as in the camera header.

## Evidence / links

- Tests: `host/tests/test_trial_axis.py` (limits, pan, scroll clamping,
  extent sharing, click toggling, readout wording),
  `host/tests/test_metrics_tab.py` (shared axis and stacking, controls drive
  both plots, drawn plots share x-limits after zoom and scroll, the Probe box
  clears the raster's probe shading, Plot options, cursor clearing, strip
  state and actions including an unreadable state, Pause-only bar,
  `request_stop` never starts, wiring and Back to Rig view).
- An independent review found nothing blocking; its fixes (tooltip wording,
  redraw on resize, stronger tests, the import message, the unreadable-state
  fallback, scroll clamping, one fewer redraw when a stale cursor clears)
  are in this change.
- Harness screenshots (dev scratch, stub client, synthetic cued session):
  `_dev_scratch/gui_harness/e_metrics_classic_1920.png`,
  `e_metrics_camera_1920.png`, `e_metrics_camera_1366.png`,
  `e_metrics_camera_1366_nooptions.png`, and the unchanged Rig views
  `e_rig_camera_1920.png`, `e_rig_classic_1920.png`.
- Design brief: `docs/design/gui-design.md`, Metrics section; plan Checkpoint E.
