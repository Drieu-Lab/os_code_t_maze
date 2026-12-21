# Programs & run commands

Every runnable program in this repo, what it is for, and the exact command to
launch it. The conda env is **`drieu_t_maze`**.

> Keep this file current: whenever a program is added, removed, or its launch
> command changes, update the table it belongs in (see `AGENTS.md`). One line
> per program. Options and behaviour details belong in the program's `--help`
> and in the ADR it cites, not here.

## Setup (once per terminal)

```
conda activate drieu_t_maze
```

The PC tools are an installable package **`tmaze`** (source under `host/tmaze/`;
see [ADR-0083](docs/decisions/0083-host-tools-become-tmaze-package.md)). Install
it editable once per machine, from the repo root:

```
pip install -e .
```

Setting up a new or rebuilt PC (all three Python envs, camera, `Z:`, Arduino):
[`docs/day0-setup.md`](docs/day0-setup.md).

The `python -m tmaze.<layer>.<name>` commands then run from any directory. The
`.bat` launchers (`start_rig.bat`, `start_records.bat`, `run_tests.bat`) and the `tools/...` scripts
are run from `host/`. Every `python -m` tool lists its options with `--help`.
The library modules behind these programs are mapped in
[`host/README.md`](host/README.md).

## Daily Rig Operation

Start the serial **broker** first; the GUIs are its TCP clients. `start_rig.bat`
does this for you. The click-by-click day is in
[`docs/operator-runbook.md`](docs/operator-runbook.md).

| Program | Description | Command |
|---------|-------------|---------|
| `launcher` | Windows T-maze chooser: select the owner's profile, check folders and tracking model, then open Records Manager, Experiment Control (Camera by default, or Classic), or both. Opening the chooser alone starts no rig programs (ADR-0343, 0347). | `python -m tmaze.ui.launcher` or `python -m tmaze.ui.launcher --port COM5` |
| `start_rig.bat` | Checks for an existing controller before launching broker, Lick Tuner and Experiment Control. `--profile` uses that experimenter's folders and allows only their rats (ADR-0319). `--layout camera` opens the camera-led Rig view (direct default `classic`; ADR-0330, 0343). | `start_rig.bat --profile GY` (COM3, the Due's Programming port), `start_rig.bat --profile GY COM5`, `start_rig.bat --profile GY --layout camera`, or no `--profile` for the shared folders |
| `start_records.bat` | Launches the Records Manager, with `--profile` showing that experimenter's rats and folders (ADR-0319). | `start_records.bat --profile GY` or `start_records.bat` |
| `rig_broker` | Owns the Due's COM port and shares its serial stream on TCP `localhost:5555`; reports a frozen Due as `DUE NOT RESPONDING` (ADR-0062, 0065). | `python -m tmaze.io.rig_broker --port COM3` |
| `experiment_control` | Rig GUI. Check [pilot defaults](docs/config-reference.md#five-pilot-procedures-dev-preparation-only) in the preview. Start requires a displayed Animal ID and confirms required files and requested video before training. Free Recording shows elapsed session time without a task; [Bench](docs/operator-runbook.md#bench-and-test-sessions) is separate from animal reports. `--layout classic\|camera` picks the Rig and Task views once per run; Camera shows the cue mapping in both Rig ribbon sizes and a full-width Task overview with Planned trials and probe status. A second window on the same PC is refused (ADR-0330, 0348–0350). | `python -m tmaze.ui.experiment_control` or `python -m tmaze.ui.experiment_control --layout camera` |
| `lick_tuner` | Real-time lick-edge traces for tuning the lick-detector amplifiers. | `python -m tmaze.ui.lick_tuner` |
| `records_manager` | Animal and session records GUI: Daily entry, Sessions (supplement from the saved day), Animal roster, Weight & water (flag below 80%, ADR-0207), Rig log, Data management including checks before replacing both Excel workbooks. Flags incomplete recording scans including unreadable manifests (ADR-0344, 0346–0348, 0350). | `python -m tmaze.ui.records_manager` |
| `rig_logger` | Optional standalone backup log of every firmware line; no longer launched by `start_rig.bat` (ADR-0178, 0179). | `python -m tmaze.io.rig_logger [--animal <id>]` |

## Setup & Calibration

| Program | Description | Command |
|---------|-------------|---------|
| `reward_calibrate` | Guided bench measurement of the reward pulse-width -> volume curve, per liquid and valve (R2 = the task valve); needs the broker running (ADR-0091, ADR-0306). | `python -m tmaze.tools.reward_calibrate [--liquid sucrose_10pct\|water] [--port center] [--valve R1\|R2\|R3] [--dry-run]` |
| `blob_tracker_prototype` | Standalone OpenCV window for tuning the rat tracker and registering a rat model (ADR-0017, 0020). | `python -m tmaze.tools.blob_tracker_prototype [--source basler\|<file>\|<webcam#>] [--background <png>]` |
| `maze_state_validate` | Beam-vs-vision agreement and latency check for the maze-state estimator (ADR-0025, 0045). | `python -m tmaze.tools.maze_state_validate --selftest` |
| `sync_fit --map` | Builds the board-LED map `host/led_map.json` from a mapping session (ADR-0153, 0196). | `python -m tmaze.tools.sync_fit <bundle_dir> --map [--serial <rig_logger csv>]` |
| `make_desktop_shortcuts.ps1` | Install one T-maze chooser, or the earlier direct pair (`-Profile` for named folders, neither switch for shared folders). Activates `drieu_t_maze`; never removes other shortcuts (ADR-0319, 0343). | `.\host\make_desktop_shortcuts.ps1 -Launcher` or `.\host\make_desktop_shortcuts.ps1 -Profile GY` (from repo root; optional `-Port COM5`, `-RepoRoot <checkout>`) |
| `rig_config` | Prints the pin map the host reads from `firmware/common/rig_config.h` (ADR-0021). | `python -m tmaze.core.rig_config` |
| `export_dlc_live` | Exports a trained DeepLabCut model for the DLC-Live head preview; runs in the `dlclivegui` env (ADR-0224). | `cd host`, `$env:PYTHONPATH = (Get-Location).Path`, then `<anaconda3>\envs\dlclivegui\python.exe -m tmaze.tools.export_dlc_live` |
| `dlc_head_server` | DLC-Live helper process; normally started by the Tracking tab, run by hand only to test it (ADR-0224). | `cd host`, `$env:PYTHONPATH = (Get-Location).Path`, then `<anaconda3>\envs\dlclivegui\python.exe -m tmaze.tools.dlc_head_server --model head_models\dlc\<file>.pt` |
| `maze_gui` | Legacy live monitor for sensors, licks and solenoid buttons; water fired here is not counted in any session (ADR-0256). | `python -m tmaze.ui.maze_gui` |
| `legacy/test_sensors_licks.py` | Unmaintained bring-up tool that opens the serial port directly; never run it alongside the broker (ADR-0256). | `python legacy/test_sensors_licks.py` (from `host/`) |

### Firmware (Arduino Due)

The task firmware is flashed with `flash_due.ps1`; the bench sketches with the
Arduino IDE (board **Arduino Due (Programming Port)**, ADR-0065). See
[`firmware/README.md`](firmware/README.md).

| Program | Description | Command |
|---------|-------------|---------|
| `flash_due.ps1` | Builds `cue-guided-task` with its git commit stamped in, keeps every binary, and uploads it or a saved one; rig GUI and broker closed (ADR-0247). | `.\firmware\flash_due.ps1 -Port COM3 [-CompileOnly] [-InputFile <bin>]` (from the repo root) |

| Sketch | Description |
|--------|-------------|
| `firmware/cue-guided-task/cue-guided-task.ino` | Production task firmware (serial protocol v11, see [`firmware/PROTOCOL.md`](firmware/PROTOCOL.md)). |
| `firmware/tests/tmaze_test/tmaze_test.ino` | Hardware bring-up sketch: raw sensor edges and manual solenoid pulses. |
| `firmware/tests/sound_test/due_am_noise_test/due_am_noise_test.ino` | Cue-engine bench test: tone and AM noise through `sound.h`, with CPU load per cue (ADR-0221). |

## Offline Post-Processing

| Program | Description | Command |
|---------|-------------|---------|
| `build_session_registry` | Rebuilds `session_registry.csv` using the first readable manifest per session in folder order; refuses a rebuild that would drop sessions by default (ADR-0081, 0157, 0158, 0350). | `python -m tmaze.tools.build_session_registry [--root PATH ...] [--out-dir PATH] [--allow-shrink]` |
| `records_check` | Read-only integrity report over the animal records and the session registry (ADR-0097, 0105). | `python -m tmaze.tools.records_check [--show-acknowledged]` |
| `sync_fit` | Lines up a session's video and Arduino clocks from the board LEDs and writes `sync/clock_fit_<id>.json`; skips failed Starts and sessions with several video segments (ADR-0153, 0188, 0209, 0314). | `python -m tmaze.tools.sync_fit <bundle_dir>` · `python -m tmaze.tools.sync_fit --all [--refit] [--dry-run]` · `python -m tmaze.tools.sync_fit --selftest` |
| `dlc_offline` | Runs the full DeepLabCut model over session videos into the derived-data folder; ~1 h per video on the GPU; lists sessions with several video segments as skipped (ADR-0226, 0227, 0229, 0314). | `python -m tmaze.tools.dlc_offline [--dry-run] [--from YYYY-MM-DD] [--animal <id>]` · `python -m tmaze.tools.dlc_offline --stop` |
| `derivatives_status` | Read-only summary of what the derived-data folder holds per pipeline (ADR-0226). | `python -m tmaze.tools.derivatives_status [--list done\|stale\|partial\|none]` |
| `offline_track` | Re-tracks a recorded session video with the live tracker into a new `video/<id>_offline_track*.csv`; refuses failed Starts and sessions with several video segments (ADR-0211, 0212, 0314). | `python -m tmaze.tools.offline_track <bundle_dir> [--tag <name>]` |
| `offline_workbench` | Window for tuning the tracker on a recorded video, with trial markers and clip export (ADR-0213 to 0218). | `python -m tmaze.ui.offline_workbench [<bundle_dir>]` |
| `import_legacy_recordings` | Turns loose pre-bundle recordings into bundles the offline tracker can read (ADR-0217). | `python -m tmaze.tools.import_legacy_recordings --draft` · `python -m tmaze.tools.import_legacy_recordings [--dry-run]` |
| `dlc_pick_frames` | Picks video frames to label before retraining the DeepLabCut model: per session (ADR-0231) or by a confidence map over many sessions (ADR-0322). | `python -m tmaze.tools.dlc_pick_frames --out <dir> --session <id>` or `... --strategy spatial --from <YYYY-MM-DD> --out <dir> [--map-only]` |
| `head_point_eval` | Scores head-point estimators against DeepLabCut labels or predictions. | `python -m tmaze.tools.head_point_eval --dlc-project <dlc_project> --recordings-root <phase3_recordings>` |
| `head_point_dataset` | Builds training/test data for the learned head-point models. | `python -m tmaze.tools.head_point_dataset --recordings-root <phase3_recordings> --predictions <folder> --dlc-project <dlc_project> --out <dir>` |
| `train_head_net` | Trains the learned head-point models; runs in the `DEEPLABCUT` env without installing `tmaze`. | `cd host` then `python -m tmaze.tools.train_head_net --data <dataset_dir> --out <models_dir>` |
| `legacy/led_sync_prototype.py` | Unmaintained board-LED sync probe that seeded `sync_fit`; writes only to `--out` (ADR-0256). | `python legacy/led_sync_prototype.py <bundle_dir> --out <folder>` (from `host/`) |
| `examples/load_bundle_minimal.py` | Stand-alone bundle reader for analysts (no `tmaze` import); prints a summary and handles every trap in `docs/bundle-data-dictionary.md`. | `python examples/load_bundle_minimal.py <bundle_dir>` (from the repo root, any Python 3.8+) |
| `examples/load_bundle_minimal.m` | MATLAB twin of the reader above (R2020b+, no toolboxes). | `matlab -batch "addpath('examples'); load_bundle_minimal('<bundle_dir>');"` (from the repo root) |

### Offline analysis

Cross-session behavioural analysis (bundle reader, strategy signals, choice
model, notebooks, Parquet/NWB export) is not added to this repo; it lives in the
separate `drieu_lab_analysis` repo, which depends only on the bundle format
([ADR-0142](docs/decisions/0142-analysis-core-decoupling-data-contract.md)).
`drieu_lab_analysis` is **not part of the handover**. To read bundles without it,
use [`docs/bundle-data-dictionary.md`](docs/bundle-data-dictionary.md) and the
two `examples/load_bundle_minimal` readers above.

## Developer / Tests

| Program | Description | Command |
|---------|-------------|---------|
| `dev_preflight.ps1` | Dev worktree only: sets the isolation variables and the `drieu_t_maze` interpreter in the current shell, then checks branch, scratch folders, `tmaze` location, that every location the tools use is in dev or scratch, and a clean tree. | `. .\host\dev_preflight.ps1 [-AllowDirty]` (dot-sourced, from the repo root) |
| `run_tests.bat` | Runs every host unit test under `host/tests/` (headless; OpenCV tests skip without OpenCV). | `run_tests.bat` (from `host/`) or `python -m unittest discover -s tests -t .` |
| one test module | Runs a single host test file. | `python -m unittest tests.test_<name>` (from `host/`) |
| firmware `run_tests.bat` | Compiles and runs the firmware task-logic and serial-line tests on the PC; needs `g++` (MSYS2). | `run_tests.bat` (from `firmware/cue-guided-task/test/`) |
| `tools/make_golden_bundle.py` | Regenerates the committed golden session bundle under `host/tests/fixtures/` (FW-0050). | `python -m tools.make_golden_bundle [--out DIR]` (from `host/`) |
| `tools/trim_real_bundle.py` | Cuts a real bundle down to a small no-video test fixture (`host/tests/fixtures/real_trimmed/`); only reads the source. | `python -m tools.trim_real_bundle <bundle_dir> --sync-dir <folder> [--out DIR]` (from `host/`) |
| `docs/render_graph.py` | Renders the architecture diagram `docs/architecture.dot` to an image; needs Graphviz. | `python docs/render_graph.py --open` (from the repo root) |
