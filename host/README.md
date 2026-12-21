# host - PC-side rig control & monitoring

Python tools that talk to the Arduino Due over a shared serial broker, record
each session into a self-describing folder (a *session bundle*), and process
those bundles afterwards.

## Install

From an environment with Python 3 (the lab uses the conda env `drieu_t_maze`):

```
pip install -r requirements.txt   # runtime deps
pip install -e .                  # the tmaze package, editable, from the repo root
```

The PC tools are an installable package **`tmaze`** (source under `host/tmaze/`;
see [ADR-0083](../docs/decisions/0083-host-tools-become-tmaze-package.md)). The
editable install makes `import tmaze` and `python -m tmaze...` work from any
directory; run it once per machine (including each rig PC after a pull). The
`test_*` suite lives in `host/tests/`.

## Architecture

```
Arduino Due  <--USB serial (protocol v11)-->  tmaze.io.rig_broker  <--TCP localhost:5555-->  GUIs
```

- `tmaze.io.rig_broker` owns the Due's COM port and shares its byte stream on
  TCP `localhost:5555`. It starts first.
- `tmaze.ui.experiment_control` is the main rig GUI, a broker client. Its tabs:
  - **Rig view**: the maze illustration beside the Basler camera, the Session
    panel (one click starts the camera, the Phase 3 task log and the serial
    capture into one session bundle; ADR-0048), the trial controls, and
    **Quit rig**.
  - **Setup**: Tracking (the markerless rat tracker), Maze state (zones), and
    Cue calibration.
  - **Task**: the Rules engine (shaping phases) or the host-owned Phase 3 cued
    task, one at a time (ADR-0046, 0053).
  - **Metrics**: a session strip (state, Mark moment, Pause/Resume, Stop,
    Back to Rig view), then the live trace plots above the choice raster on
    one trial axis, with a click inspecting one trial in every plot
    (ADR-0338).
- `tmaze.ui.lick_tuner` shows real-time traces for tuning the lick-detector
  amplifiers.
- `tmaze.ui.records_manager` is the animal and session records GUI. It writes to
  the sibling `os_code_t_maze_resources` repo (see
  [`docs/records-schema.md`](../docs/records-schema.md)).
- Offline tools (`sync_fit`, `dlc_offline`, `build_session_registry`,
  `offline_track`, ...) read finished bundles. See
  [`PROGRAMS.md`](../PROGRAMS.md) for every command.
- `tmaze.ui.maze_gui` is a **legacy** bring-up tool; don't copy its style.
  Retired scripts live in [`legacy/`](legacy/README.md), outside the package and
  unmaintained (ADR-0256).

## Run

On Windows choose the owner's profile in **T-maze**. Only launching the rig
starts the broker, Lick Tuner and Experiment Control. From `host/` with the
rig's conda env activated, the chooser and direct alternatives are:

```
python -m tmaze.ui.launcher       REM Camera or Classic, Records Manager, or both
start_rig.bat --profile GY        REM GY's folders and rats; COM3, the Due's Programming port
start_rig.bat --profile GY COM5   REM override the serial port
start_rig.bat                     REM no experimenter profile: the shared folders
start_records.bat --profile GY    REM the Records Manager with GY's profile
```

An experimenter profile (`host/experimenter_profiles/<INITIALS>.json`) sets that
person's folders, and Start then allows only their rats
([ADR-0319](../docs/decisions/0319-experimenter-profiles.md)). It can also
set up tracking when the rig opens
([ADR-0335](../docs/decisions/0335-tracking-startup-per-experimenter.md)).

The console lives on the Programming port because the Native USB port wedges
~1030 s after the host opens it (see [ADR-0065](../docs/decisions/0065-console-on-the-programming-port.md)).
Opening the port **resets the board**, so starting the broker begins a fresh
firmware session, and firmware uploads need the "Arduino Due (Programming Port)"
board entry. To start the pieces by hand, see [`PROGRAMS.md`](../PROGRAMS.md).

## Module map

One line per module, grouped by layer. The layers follow the "pure core + thin
shell" rule in [`CONTRIBUTING.md`](../CONTRIBUTING.md): `core/` is stdlib-only
and tested without hardware; `io/`, `vision/` and `ui/` talk to serial, OpenCV
and Tk. Each module's docstring has the details.

### `core/` - pure logic

| Module | What it is for |
|--------|----------------|
| `protocol.py` | The one parser for the firmware's `<ms>,<TYPE>,<payload>` serial lines (ADR-0024). |
| `line_router.py` | Fans each serial line out to the modules and resets them on a MODE switch. |
| `rig_config.py` | Reads the pin map from `firmware/common/rig_config.h` (ADR-0021). |
| `config_problems.py` | The list of settings files that could not be read, shown in one warning at start-up (ADR-0243). |
| `runtime_errors.py` | The register of background errors (tracker, actuation, camera, DeepLabCut, Phase 3 sends, `TXDROP`): rate-limited console line, red badge, session notes (ADR-0255). |
| `serial_liveness.py` | Decides when a quiet serial port is probed or declared dead (ADR-0062). |
| `maze_state.py` | Tracker position -> observed or held zone, direction and loops (ADR-0025, 0299). |
| `task_events.py` | Maze state -> task events; recording consumers require their own hub observation for departures and loops (ADR-0026, 0299). |
| `task_position.py` | Select body or DLC head and check the observation's original grab time against task opening (ADR-0230, 0299). |
| `tracking_startup.py` | Reads an experimenter profile's optional `tracking_startup` block (tracking, model, DLC-Live, task position) and refuses a bad one with the reason (ADR-0335). |
| `cue_gate.py` | When the vision-triggered cue turns on and off (ADR-0045). |
| `task_gate.py` | The gate checks the Rules and Phase 3 tabs share (zone map, tracking, Free Roam) and the one `gated: <reason>` wording (ADR-0264). |
| `cue_command.py`, `cue_calibration.py` | Which cue stimulus plays, its firmware command, and per-cue volume/frequency calibration. |
| `rules_defaults.py` | One table of defaults per shaping rule type; fills a loaded `rules.json` to its complete form and refuses unknown keys (ADR-0282). |
| `rules_engine.py` | Position-based shaping rules and cancellation of unsent primes (ADR-0023, 0026, 0299). |
| `rules_settings.py` | The shaping settings an armed Rules session ran with, each with its source (`rules.json`, `tab`, `animals.json`), as rows for `session_settings_used.json`, for "Settings from" Files or Tab (ADR-0280, ADR-0281). |
| `rules_tab.py` | The Rules editor's boxes read as rules (for Save and a "Tab" arm, refusing a box the rig cannot use), what they show under Files (the rat's roster volume in the reward box), and which settings have a box (ADR-0281). |
| `behavior_stats.py` | Live Phase 2a training readout. |
| `camera_health.py`, `disk_space.py` | Camera frame-drop accounting; the free-disk-space display, the space a session needs at Start and the low / critical / urgent space levels during it (ADR-0151, 0317). |
| `cpu_policy.py` | The logical processors rig programs stay off (the faulty core, ADR-0240; per machine, ADR-0258). |
| `machine_config.py` | This PC's interpreter paths and CPU list from the git-ignored `host/machine_local.json`, and the same-name conda env lookup (ADR-0258). |
| `provenance.py`, `timeutil.py`, `recent_tally.py` | Session provenance (code, env, firmware), ISO time stamps, and rolling event counts. |
| `derivatives.py` | Rules of the derived-data folder (ADR-0226). |
| `dlc_best.py`, `dlc_frame_pick.py` | One rat's track from DeepLabCut candidates (ADR-0229), and which frames to label next (ADR-0231). |
| `dlc_head.py`, `dlc_head_protocol.py` | DLC-Live head samples and rig/helper messages; the grab time stays on the host (ADR-0224, 0299). |
| `head_filter.py`, `head_columns.py`, `head_eval.py` | Live head-point filtering, its sidecar columns, and scoring against labels (ADR-0219, 0220). |
| `offline_track.py`, `offline_workbench.py`, `legacy_import.py` | Pure decisions behind offline re-tracking, the workbench, and legacy imports (ADR-0211, 0214, 0217). |

| `core/phase3/` | What it is for |
|--------|----------------|
| `trial_sequence.py` | Seeded trial schedule and cue identity, a port of the firmware's generator (ADR-0046, 0047). |
| `phase3_task.py` | The Phase 3 trial state machine: scoring, reward, advancing (ADR-0046). |
| `phase3_config.py` | Reads and checks `host/phase3.json`. |
| `cued_presets.py` | Reads named cued procedures, applies one over `phase3.json` in memory and checks auditory pilots and their explicitly typed variants (ADR-0294). |
| `settings_source.py` | Cued form values, probe window text and inactive fields; historical Files / Tab settings (ADR-0278). |
| `phase3_log.py`, `phase3_log_reader.py` | The per-session trial table, and rebuilding it from a recorded CSV (ADR-0047, 0117). |
| `excursion_log.py` | One row per outbound trip, stem and non-stem (ADR-0109). |
| `debias.py`, `alternation.py`, `probe_blocks.py`, `intervention_stack.py` | Closed-loop side-bias and alternation corrections, unrewarded probe blocks, and how they combine (ADR-0115, 0134). |
| `session_cap.py` | The session cap and the daily-water reward rule (ADR-0190, 0191); the limit check itself is the shared `core/session/session_limit.py`. |
| `phase3_stats.py`, `phase3_traces.py`, `phase3_ribbon.py`, `trace_viewport.py` | Live stats, Metrics-tab traces, the trial ribbon, and the zoomable time window (ADR-0051, 0052, 0114, 0116). |
| `trial_axis.py` | The Metrics tab's one trial axis (viewport, window, probe switch, inspected trial) and the inspected trial's facts-only readout (ADR-0338). |
| `spatial_ribbon.py` | The camera layout's spatial ribbon: trial columns, the visible window, probe status and marked trials, as plain data (ADR-0330). |
| `bundle_format.py` | The bundle's self-describing data contract, `config/format.json`. |

| `core/session/` | What it is for |
|--------|----------------|
| `session_log.py` | The session manifest `session_<id>.json` (ADR-0048). |
| `session_config.py`, `session_meta.py` | The per-session config snapshot and sticky metadata (ADR-0079; trainer / reward type remembered in `rig_prefs.json`, ADR-0243). |
| `session_start.py` | Mode and Free Roam checks, review messages, earlier-session information and shaping stage (ADR-0245, 0299). |
| `settings_used.py`, `settings_switch.py` | Settings records, change lists and historical Files / Tab and Arm conventions. New task recordings use the plan checked at Start (ADRs 0292, 0299). |
| `settings_evidence.py` | Checks which settings a recording can prove, including older Phase 3 copies, for Stop, the earlier-session note and the bundle checker (ADR-0288). |
| `session_plan.py` | Prepares the plan for preview, execution and recording from the procedure, animal assignment, port contents, calibration and session differences; checks shared edits separately (ADR-0289, 0293–0294). |
| `session_preview.py` | Owns temporary edits, usual/proposed values and the upcoming cued schedule for both views; clears the draft on selection change or Stop (ADR-0291). |
| `plan_record.py` | Packages one preview and its exact inputs for recording; checks a saved v3 plan against its own copies, independently of later trial changes (ADR-0292). |
| `rig_readouts.py`, `port_counts.py` | The camera layout's header, cue mapping, readout and water text from existing calculations, and the Center licks / Valve pulses counts from serial lines (ADR-0330, 0348). |
| `session_limit.py` | The task-neutral session-limit check (a count or minutes, either may be blank), the `m:ss` clock text and the countdown token (ADR-0190, 0264). |
| `task_interface.py`, `task_summary.py` | The one list of what the Session panel asks a task tab, the "no task" stand-in, and each task's summary inputs (ADR-0265). |
| `session_serial.py` | Naming of the per-session serial capture (ADR-0178). |
| `manual_pulse_log.py` | The bundle's `task/manual_pulses_<id>.csv`: Solenoid-test presses during the recording, with the valve's liquid, calibration status and credited echo time (ADR-0257, ADR-0307). |
| `session_summary.py`, `session_notes.py`, `session_timer.py` | Behavioural summary (task water from the delivery ledger, ADR-0309), operator notes log, and session timer (ADR-0071, 0074). |
| `session_registry.py` | The cross-session index `session_registry.csv`; excludes attempts marked `START_FAILED.txt` (ADRs 0081, 0297). |
| `session_detail.py` | One session as shown in Records Manager, distinguishing session rewards from the daily supplement (ADR-0348). |
| `bundle_audit.py`, `bundle_audit_inputs.py` | Read-only integrity checks inside each bundle, including video segments, coverage gaps, the tracking file and failed Starts (ADR-0204, 0314). |
| `recording_layout.py` | The one reader of a bundle's video segments, tracking file and failed-Start markers; tools that handle one video ask it and refuse segmented sessions (ADR-0314). Also builds and ends the manifest's segment entries (ADR-0315). |
| `recording_choices.py` | The Session panel's three recording controls (Bench / Test Run, Save bundle, Record video): how they combine, when each can change, the labels and the return to experimental defaults after each session (ADR-0316). |
| `fault_policy.py` | What a session does when part of the rig fails: which observations are faults, their priority, whether to warn, pause between trials, pause now or end training (a lost behavioural record), and what must clear before Resume (ADR-0317). |
| `tracking_log.py` | The session's tracking file, written by the camera from Start to Stop on its own thread: one row per tracker result in grab order, linked to a video frame only when the video confirmed saving it (ADR-0315). |

| `core/records/` | What it is for |
|--------|----------------|
| `animals.py` | Animal identity (`animals.json`) and the resources-repo path resolver (ADR-0075). |
| `daily_log.py`, `animal_state.py` | The daily husbandry table and the pre-session state frozen into each bundle (ADR-0076, 0077). |
| `write_guard.py` | Short-lived protection for cooperating records writers during a save (ADR-0341). |
| `daily_entry.py` | The Daily entry form's decisions without a display: find the saved row (aliases included), start a new record with its prefills, list changed fields, and merge only those over the current row, refusing a field another editor changed (ADR-0337). |
| `dashboard.py` | Welfare signals: % baseline, below-80% flag, water by source (ADR-0087, 0207). |
| `daily_water.py`, `identity_corrections.py` | The one daily water calculation (each session once, unknown is never zero, remaining supplement) and the logged identity corrections it reads (ADR-0312). |
| `session_annotations.py`, `note_tags.py`, `session_ignore.py` | Per-session notes, the intervention-tag list, and sessions excluded from the records. |
| `operators.py`, `records_changelog.py`, `records_git.py`, `records_edits.py` | Who may edit, the per-field change log, Commit records, and the edit decisions (ADR-0155). |
| `records_audit.py`, `records_audit_ack.py` | The records integrity checks and acknowledged findings (ADR-0097, 0105). |
| `rig_log.py` | The rig-wide notes log (ADR-0235). |

| `core/reward/` | What it is for |
|--------|----------------|
| `reward_calibration.py`, `reward_volume.py` | Measured pulse -> volume curves per liquid (ADR-0091); `width_for_volume` is the one volume -> valve time step both task tabs arm with, and says whether the curve was measured (ADR-0264); `cannot_size_text` is the refusal both tabs show, and a curve with measured rows ignores its seed rows (ADR-0270). |
| `valve_liquids.py` | The liquid declared in each port's R1–R3 valve: the grid, its `rig_prefs.json` entry and `config/valve_liquids.json` file, the R2 port → liquid map the plan reads, and the Task-tab readout text (ADR-0306). |
| `reward_dispatcher.py`, `reward_dispenser.py` | Shared reward sending (task and manual) and well visits; canceled primes cannot enable top-ups; an uncertain write is never retried (ADR-0068, 0299, 0307). |
| `deliveries.py` | The delivery ledger: every task and manual valve command with its outcome and the one echo credited to it, the per-valve liquid/calibration book, and the bundle's `task/deliveries_<id>.csv` (ADR-0307). |
| `delivery_check.py` | Whether a saved deliveries file can be trusted to hold every delivery: a strict read plus a comparison with the summary's `delivery_record`, shared by the registry, the daily water account and the bundle checker (ADR-0313). |
| `reward_accounting.py` | Reward events (earned, free) and delivered volume (supported, unknown, uncertain, not delivered) per source from the delivery ledger rows, live or saved (ADR-0308). |
| `progression.py` | Earned rewards within a shaping plan's saved benchmark window of training time, the time observed and the saved benchmark, with no verdict, for the Rules summary's `progression` block (ADR-0310). |
| `first_reward.py` | A shaping profile's one-off first reward per recording (ADR-0272). |
| `training_clock.py` | The training clock: starts at Start, subtracts pauses only, latches the first count or time limit that fires and reports the reason and times; supplied times only (ADR-0300). |
| `shaping_limit.py` | A shaping profile's session limit: read `session_limit`, count reward events (sent `prime` / `first_reward` on center R2) from Start, live or from the saved ledger, say when N rewards or M minutes are reached (ADR-0273, 0309). |
| `arm_inputs.py` | Historical Arm input and file-stamp helpers (ADR-0264); current tasks check the preview at Start. |

| `core/sync/` | What it is for |
|--------|----------------|
| `spans.py`, `matching.py`, `clockfit.py`, `pipeline.py` | Board-LED blinks vs serial events -> a video-to-Arduino clock fit (ADR-0153); `clockfit.apply_clock_fit` applies a saved fit per firmware-clock segment (ADR-0251). |
| `led_map.py`, `board_layout.py`, `event_frames.py`, `exclusive.py`, `typical_rate.py` | The LED map, LEDs per channel, LED-change frames, one-active groups, and the typical drift rate (ADR-0196, 0201, 0209). |

### `io/` - serial, TCP and processes

| Module | What it is for |
|--------|----------------|
| `rig_broker.py` | Owns the COM port; TCP fan-out on `localhost:5555`. |
| `rig_io.py` | `RigClient`, the shared TCP client the GUIs use. |
| `rig_logger.py` | Optional standalone full-stream backup log. |
| `rig_process.py` | Quit rig: finds and closes what `start_rig.bat` opened (ADR-0016). |
| `cpu_affinity.py` | Pins a rig process off the faulty CPU core at start-up (ADR-0240). |
| `single_instance.py` | Refuses duplicate or unverifiable control across Windows sessions on the PC (ADR-0330, 0343). |
| `vision_actuator.py` | Shared worker, gate transitions and recording-only command permission (ADR-0043, 0287, 0297, 0299). |
| `dlc_head_client.py` | Match DLC-Live answers to the frame and grab time of the submitted crop (ADR-0224, 0299). |
| `derivatives_io.py` | Reads and writes the derived-data folder (ADR-0226). |

### `vision/` - OpenCV

| Module | What it is for |
|--------|----------------|
| `tracker.py` | `RatTracker`, the markerless position tracker; starts a fresh motion estimate at the first eligible frame of each task opening (ADR-0017, 0299). |
| `track_worker.py`, `maze_pipeline.py` | Hand off frames, share maze state and notify task gates of tracking or zone changes (ADR-0299). |
| `calibration.py` | Lens-distortion correction (ADR-0015). |
| `head_point.py`, `head_learned.py`, `head_live.py` | Head point from blob shape, the learned models, and running them live (ADR-0219). |
| `led_detector.py`, `led_event_map.py` | Finding the board LEDs in a video, and each channel's LEDs from its events (ADR-0153, 0196). |
| `offline_tracker.py`, `video_player.py` | Re-tracking a recorded video, and the workbench's player (ADR-0211, 0215). |

### `ui/` - Tk windows and tabs

| Module | What it is for |
|--------|----------------|
| `experiment_control.py` | The main rig GUI; its `TABS` list builds the tabs below. |
| `launcher.py` | Windows profile and layout chooser; dispatches the existing batch launchers (ADR-0343). |
| `rig_view.py`, `camera_view.py`, `behavior_view.py`, `trial_control_bar.py` | Rig view: maze illustration, Basler camera, behaviour readout, trial buttons. |
| `session_controller.py`, `rig_note_dialog.py` | Session owns task activation after confirming files and video, failed Start cleanup and bundle closure (ADR-0297, 0299); Rig note... popup. |
| `tracker_view.py`, `maze_state_view.py`, `cue_calibration_view.py` | Setup sub-tabs. |
| `valves_cues_view.py` | Setup → Valves & cues: the center-R2 line flush at its own width, locked from Start to Stop, plus the speaker test (ADR-0333). |
| `task_view.py`, `rules_view.py`, `phase3_controller.py`, `trial_ribbon_view.py` | Task tab: the Procedure list (ADR-0332), the Rules and Phase 3 controllers, Planned trials and the Classic Task ribbon. |
| `camera_task_view.py` | Camera layout only: show the same Task selections, prepared plan, edit actions, warnings and board mode, with a link to Rig view (ADR-0349). |
| `valve_liquids_view.py` | Task tab: the **Liquids...** dialog, the task-valve readout line and the grid shared by Session and both controllers, locked from Start to Stop (ADR-0306). |
| `session_preview_view.py` | Shared usual/proposed comparison, session edit actions, shaping setup guidance and cued schedule summary (ADR-0293–0294). |
| `metrics_tab.py`, `phase3_traces_view.py`, `phase3_choice_raster_view.py`, `metrics_style.py` | Metrics tab: the session strip, then the traces above the choice raster on one trial axis (ADR-0338). |
| `records_manager.py`, `rig_log_tab.py` | Records Manager (header, Sessions, Animal roster, Weight & water) and its Rig log tab (ADR-0337). |
| `records_daily_tab.py` | Records Manager's Daily entry tab: one animal and date per edit, field-level save, and the saved-water panel and history from the shared day account (ADR-0337). |
| `records_data_tab.py` | Records Manager's Data management tab: the existing processing, records and tracking commands; opening it runs nothing (ADR-0337). |
| `offline_workbench.py` | Offline tracker workbench window. |
| `lick_tuner.py`, `maze_gui.py` | Lick tuning; legacy sensor monitor. |
| `gui_deps.py`, `preview.py`, `still_frame_editor.py`, `zone_overlay.py`, `tooltips.py`, `tooltip_text.py` | Shared helpers: optional imports, previews, still-frame editors, zone drawing, tooltips. |
| `scroll_panel.py` | Scrollbar-only scrolling column for the Rig view tools and the Records Manager's Daily and roster forms; no mouse-wheel scrolling (ADR-0329). |
| `rig_camera_layout.py`, `spatial_ribbon_view.py` | Camera-led Rig view (`--layout camera`): header, Center licks / Valve pulses overlays, side readouts, and the spatial trial ribbon with its cue key and probe markers (ADR-0330, 0348). |

### `tools/` - runnables

Each is listed with its command in [`PROGRAMS.md`](../PROGRAMS.md).
`dlc_offline_worker.py` is the per-video worker `dlc_offline` starts in the
`DEEPLABCUT` env; it is not run by hand.
