# Day 0: setting up the rig PC from scratch

How to bring the T-maze rig up on a repaired PC, a replacement PC, or another
Windows account. It is the rebuild checklist behind
[ADR-0258](decisions/0258-machine-local-overrides-and-day0.md). The daily
procedure is in [`operator-runbook.md`](operator-runbook.md); every settings
file is in [`config-reference.md`](config-reference.md); every program and its
command is in [`../PROGRAMS.md`](../PROGRAMS.md).

Values marked *(rig PC)* were read from the current rig PC, `PBS-CD-GPU1`, on
2026-12-07. Items marked **TO FILL** could not be read without administrator
rights; whoever does the first rebuild fills them in.

Work through the sections in order. Each ends with a check.

## 1. Windows

- **Account.** Using the `Celine` account means no tracked file needs any
  change. Another account works too (section 5 covers what differs).
- **Developer Mode on** (Settings > System > For developers). Git needs it to
  create symbolic links (a *symlink*: a file that points at another file)
  without administrator rights. The firmware sketches use them (step 2).
  *(rig PC: on)*
- **CPU and BIOS.** The rig PC's i9-14900K logs hardware errors on logical
  processors 10 and 11, and every rig program keeps off them
  ([ADR-0240](decisions/0240-camera-close-sync-and-cpu-affinity.md)). On a
  replacement CPU, check Event Viewer > Windows Logs > System for `WHEA-Logger`
  warnings after a day of use. If there are none, set `"avoid_cpus": []` in
  `host/machine_local.json` (section 5). For BIOS and microcode, see the
  handover plan's Bench Gate 0.
- **Windows Defender exclusions.** Scanning a recording while it is being
  written costs CPU and disk time. **TO FILL** (needs an administrator:
  `Get-MpPreference | Select ExclusionPath, ExclusionProcess`): the current
  list. At least exclude the recordings folder
  (`<home>\Documents\t-maze_recordings`), the repos folder and
  `<home>\anaconda3`.

*Check:* Settings shows Developer Mode on.

## 2. Git and the two repositories

1. Install Git for Windows. *(rig PC: 2.54.0)*
2. Before cloning, turn on symlinks for every clone:
   `git config --global core.symlinks true`. *(rig PC: set in the repo, not
   globally, so a new clone needs this step.)*
3. Clone both repos side by side into `Documents\git_repos`. Many tools find the
   records repo as the folder next to the code repo:
   ```
   git clone git@github.com:Drieu-Lab/os_code_t_maze.git
   git clone git@github.com:Drieu-Lab/os_code_t_maze_resources.git
   cd os_code_t_maze
   git switch restructure-tmaze
   ```
   The live branch is `restructure-tmaze`. Pushing and pulling need an SSH key
   registered with the lab's GitHub organisation.

*Check:* in PowerShell,
`Get-Item firmware\cue-guided-task\rig_config.h | Select LinkType` prints
`SymbolicLink`. If it prints nothing, the clone made plain text files: delete
the clone, do step 2, and clone again.

## 3. Python environments

The rig uses three conda environments and one small venv. Their exact versions
are in [`../envs/`](../envs/README.md).

1. Install Anaconda (or Miniconda) for this user. *(rig PC:
   `C:\Users\Celine\anaconda3`)*
2. Create the three envs with these exact names (the names matter, see
   section 5):
   ```
   conda env create -f envs\drieu_t_maze.lock.yml
   conda env create -f envs\dlclivegui.lock.yml
   conda env create -f envs\DEEPLABCUT.lock.yml
   ```
   If an exact version can no longer be found, `conda env create -f
   environment.yml` builds `drieu_t_maze` from minimum versions instead.
3. Install the rig package into `drieu_t_maze`, from the code repo root:
   ```
   conda activate drieu_t_maze
   pip install -e .
   ```
4. Create the GPU torch venv used by offline DeepLabCut. It is built on the
   `DEEPLABCUT` env and adds only the CUDA torch build:
   ```
   <home>\anaconda3\envs\DEEPLABCUT\python.exe -m venv --system-site-packages <home>\venvs\dlc_gpu
   <home>\venvs\dlc_gpu\Scripts\python.exe -m pip install -r envs\dlc_gpu_venv.freeze.txt
   ```
   The CUDA builds need an NVIDIA driver that supports CUDA 13.0. *(rig PC:
   driver 610.88)*

*Check:* `python -c "import tmaze, psutil, serial, cv2, pypylon; print(tmaze.__file__)"`
in `drieu_t_maze` prints a path inside the cloned code repo.

## 4. Camera (Basler GigE)

1. Install Basler pylon *(rig PC: pylon 25.07, GEV driver 5.5)*. `pypylon`
   comes with the `drieu_t_maze` env.
2. The camera has its own network card. *(rig PC: Intel I350-T2, port
   "Ethernet 2")* On that card:
   - fixed IP `192.168.3.2`, mask `255.255.255.0`, no gateway;
   - Jumbo Packet **9014 Bytes** (Device Manager > the card > Advanced; see
     [ADR-0147](decisions/0147-camera-source-drop-accounting-and-gige-tuning.md)).
3. The camera itself is at `192.168.3.3`, MAC `00:30:53:1A:D4:B0`, mounted so
   the image is rotated 180 degrees. These three values are written into
   `host/tmaze/ui/camera_view.py` (`CAMERA_IP`, `CAMERA_MAC`, `ORIENTATION`);
   a different camera means editing them (FW-0100). Its default settings file
   `host/camera_default_acA1300-60gc_21758384.pfs` is tracked.

*Check:* Pylon Viewer opens the camera and shows the maze.

## 5. Machine-specific settings: `host/machine_local.json`

The tracked `host/dlc_head.json` and `host/dlc_offline.json` name interpreters
under `C:\Users\Celine`. On another account they are found automatically when
the envs have the same names (step 3.2): the rig looks for an env of the same
name next to the one it runs in. Write `host/machine_local.json` (git-ignored)
only for what that cannot find, or for a different CPU:

```json
{
  "_note": "This PC only (docs/day0-setup.md, ADR-0258).",
  "dlc_offline_extra_site_packages": "C:\\Users\\<you>\\venvs\\dlc_gpu\\Lib\\site-packages",
  "avoid_cpus": []
}
```

Allowed keys: `dlc_head_python`, `dlc_offline_python`,
`dlc_offline_extra_site_packages`, `avoid_cpus`. Anything else (the model,
thresholds) is refused and listed in the start-up warning, because those
settings are saved with each session and must be the tracked ones.

*Check:* `python -c "from tmaze.io.dlc_head_client import load_config; print(load_config().python)"`
prints an interpreter that exists, and `python -m tmaze.tools.dlc_offline --dry-run`
prints no `warning: extra_site_packages ...` line.

## 6. The lab server (`Z:`)

Map `Z:` to `\\vast.rockfish.jhu.edu\drieulab$` with "Reconnect at sign-in".
*(rig PC: mapped)* The tracked settings use it for:

- the Cohort 1 session archive (`host/recordings_roots.json`:
  `Z:\Ravi\phase3_recordings`);
- derived data (`host/derivatives_root.json`: `Z:\Ravi\derivatives`);
- the DeepLabCut project (`host/dlc_offline.json` `dlc_config`).

*Check:* `Test-Path Z:\Ravi\derivatives` prints `True`.

## 7. Files that are not in git

Restore these from the rig backup (made before the handover; ask the lab where
it is kept):

- `host/ratmodels/`: the learned rat appearance models.
- `host/head_models/dlc/`: the DLC-Live model. It can also be rebuilt with
  `export_dlc_live` (see `PROGRAMS.md`).
- `host/data/` and `host/records_manager.json`, if kept.

`host/rig_prefs.json` is recreated by the program: set the recordings folder
with **Storage...** on the Session panel.

## 8. Arduino

Install the Arduino IDE. It includes `arduino-cli`, which
`firmware/flash_due.ps1` finds by itself. Then, in the IDE's Boards Manager,
install **Arduino SAM Boards** (the `arduino:sam` core). The Due's Programming
Port shows up as `COM3` on the rig PC. Flashing has its own procedure
in [`../firmware/README.md`](../firmware/README.md). Do not flash just to test a
new PC.

*Check:* `firmware\flash_due.ps1 -CompileOnly` finishes without errors.

## 9. Final check

From the code repo's `host\` folder, in `drieu_t_maze`:

```
run_tests.bat
```

Require a pass. With other rig programs closed, from `host\` run
`.\start_rig.bat` and use `000` on the empty maze. For a setup check
tick **Bench / Test Run**. For the separate experimental-path checks
follow the [gate instructions](operator-runbook.md#bench-and-test-sessions).

## Experimenter profiles

Each person who runs rats gets an
[experimenter profile](glossary.md#experimenter-profile). One **T-maze**
shortcut serves all profiles (ADR-0319, ADR-0343):

1. Add their initials to `host/operators.json`.
2. Create `host/experimenter_profiles/<INITIALS>.json` with their folders
   (format in the
   [config reference](config-reference.md#experimenter-profiles)) and commit it.
3. **Only during an approved live rollout**, back up existing shortcuts and
   create the chooser from the live checkout's root:
   ```
   .\host\make_desktop_shortcuts.ps1 -Launcher
   ```
   Add `-Port COM5` if the Due is on COM5. This replaces only **T-maze**.
   The previous pair generator still works with `-Profile GY` instead of
   `-Launcher`; neither switch makes the unprofiled pair.
4. In Records Manager's **Animal roster**, check **Animal owner**. Don't
   reassign existing animals merely to test the launcher. Until a rat has
   an owner, a profiled Start refuses it.

*Check during supervised acceptance:* the chooser starts blank. Check each
configured person's destination, then check the actual profile in each
window. Check **Trainer** and **Editing as** before any action. Use **Update
session list & reports** in each profiled Records Manager after verifying
the search folders and preserving existing workbook edits. Compare with the
pre-switch list and retrieve an earlier session. Resolve missing sessions
before relying on totals. Follow the [release-specific rollback instructions](operator-runbook.md#roll-back-the-rig-code-after-a-gate).

## For developers: the dev worktree

`host/dev_preflight.ps1` assumes the conda env is at
`C:\Users\Celine\anaconda3\envs\drieu_t_maze`. On another account pass it
explicitly: `. .\host\dev_preflight.ps1 -CondaEnv <path to drieu_t_maze>`.
It needs `..\_dev_scratch\os_code_t_maze_resources` (a clone of the records
repo) and `..\_dev_scratch\recordings`, and creates
`..\_dev_scratch\derivatives` itself (ADR-0259). Start dev programs only from a shell that
ran it: the dev code refuses to start otherwise, because it would use the live
records (ADR-0260).
