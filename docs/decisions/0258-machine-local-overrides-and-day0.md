# ADR 0258: Machine-specific paths in a git-ignored file, same-name conda env lookup, no guessed roster

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/machine_config.py` (new), `host/tmaze/core/cpu_policy.py`,
  `host/tmaze/io/cpu_affinity.py`, `host/tmaze/io/dlc_head_client.py` (`load_config`),
  `host/tmaze/tools/dlc_offline.py` (`load_config`, `OfflineConfig.avoid_cpus`),
  `host/tmaze/tools/export_dlc_live.py`, `host/tmaze/paths.py`,
  `host/tmaze/core/records/animals.py` (`roster_problem`), `host/tmaze/ui/records_manager.py`,
  `.gitignore`, `environment.yml`, `host/requirements.txt`, `envs/`, `docs/day0-setup.md`
- **Supersedes / Superseded by:** — (extends [ADR-0240](0240-camera-close-sync-and-cpu-affinity.md),
  [ADR-0224](0224-dlc-live-head-preview.md), [ADR-0227](0227-offline-dlc-over-all-sessions.md),
  [ADR-0088](0088-recordings-root-single-source.md))

## Context

Handover review `[A-10, B-08]` and `[B-16]` (work package WP-3D1). Several
tracked files only work on the rig PC under the `Celine` Windows account:

- `host/dlc_head.json` names `C:/Users/Celine/anaconda3/envs/dlclivegui/python.exe`.
- `host/dlc_offline.json` names the `DEEPLABCUT` interpreter and a GPU torch
  venv under `C:\Users\Celine\venvs`.
- `tmaze.paths` defaulted the recordings folder to
  `C:\Users\Celine\Documents\t-maze_recordings`.
- `export_dlc_live` kept its own copy of the DLC project path on `Z:\Ravi`.
- `core.cpu_policy.AVOID_CPUS = (10, 11)` is a fact about this one CPU, which
  may be replaced under warranty (`[A-01]`).

A repaired PC, a replacement, or another account would have to edit tracked
files, and those edits would then be committed or would linger as local changes.
Only `drieu_t_maze` had an environment recipe; the two DeepLabCut environments
and the venv had none. The Records Manager, when it could not read
`animals.json`, quietly listed rats 600/601/602 as the colony.

## Decision

1. **`host/machine_local.json`**, git-ignored and optional, holds this machine's
   values for four keys only: `dlc_head_python`, `dlc_offline_python`,
   `dlc_offline_extra_site_packages` and `avoid_cpus`. It wins over the tracked
   file. Any other key, a wrong type or a broken file is listed in the start-up
   warning (`config_problems`, ADR-0243) and printed once to the console, and is
   otherwise ignored. `TMAZE_MACHINE_LOCAL` points the reader at another file
   (tests).
   - *Why only these keys:* `dlc_head.json` is copied into every bundle
     (`session_config.HOST_CONFIG_FILES`). A per-machine model, threshold or crop
     would make that copy describe something that did not run. Interpreter and
     library locations do not change the results.
2. **Same-name conda env lookup.** When a configured interpreter does not exist,
   the env with the same name next to the running interpreter is used
   (`.../envs/dlclivegui/python.exe` is re-rooted onto the running conda's
   `envs` folder). A new account that recreates the envs under the same names
   needs no file at all. If neither exists, the tracked path is kept so the
   existing error names it.
3. **CPU avoid list:** `cpu_policy.avoid_cpus()` returns `avoid_cpus` from the
   machine file when set (`[]` = avoid none), else the default `(10, 11)`.
   `pin_off_avoided()` and `OfflineConfig` read it when they run. The default
   stays `(10, 11)` so a fresh checkout on the rig PC is protected without
   anyone remembering a step; on another PC, keeping two logical processors
   idle costs little.
4. **Recordings default** is `<home>\Documents\t-maze_recordings` (unchanged
   on the rig: the same folder).
5. **`export_dlc_live`** finds its default `train/` folder from
   `dlc_offline.json` (`dlc_config`, the project's current `iteration`,
   `shuffle`), so the DLC project location lives in one file. If it can't be
   found, it asks for `--train-dir`.
6. **No guessed roster.** The Records Manager lists only the rats in
   `animals.json`. When there are none, the top banner says why in red
   (`animals.roster_problem`: not found / could not be read / lists no rats,
   with the path).
7. **Environments:** `envs/` holds `conda env export --no-builds` of the three
   envs and `pip freeze --local` of the venv, cleaned of `prefix:` lines and the
   editable `tmaze` installs, with PyTorch's CUDA index where a `+cu130` build is
   listed. `psutil` (WP-1C pinning, `dlc_offline`'s rig check) is listed in
   `environment.yml` and `host/requirements.txt`.
8. **`docs/day0-setup.md`** is the rebuild guide.

The project's shared locations stay in tracked config (the plan's locked
contract): `host/recordings_roots.json` (archive `Z:\Ravi\phase3_recordings`),
`host/derivatives_root.json` and the DLC project in `dlc_offline.json`'s
`dlc_config`. They name the lab's server, not a person's machine. Day-0 maps
`Z:` to the same share.

## Alternatives considered

- **A `<name>.local.json` beside each config, merged key by key.** Three new
  files to know about, and any key could be overridden, including the
  bundle-copied ones.
- **Environment variables only.** Every launch path (`start_rig.bat`,
  Records Manager subprocesses, the shell) would need them set, and nothing on
  screen shows they are missing.
- **Store env names instead of paths in the tracked files.** It changes both
  file formats and every reader. The same-name lookup gives the same result
  with the current files.
- **Default `avoid_cpus` to none and set (10, 11) only on the rig PC.** A
  rebuilt rig PC would silently lose the protection.
- **Make `--train-dir` required in `export_dlc_live`.** Simpler, but every run
  then types a long server path that already lives in `dlc_offline.json`.

## Consequences

- On the rig PC nothing changes: every resolved path and the CPU list are the
  same (checked on 2026-12-07).
- A new PC or account needs: the envs recreated under the same names, `Z:`
  mapped to the lab share, and a `machine_local.json` only for what differs (the
  GPU venv folder, a CPU list).
- The `dlc_head.json` copy in a bundle still records the tracked interpreter
  path, not the one used through the machine file. It is a location, so it
  does not change how the data is read.
- An empty roster now shows empty rat lists; the operator adds rats on the
  Roster tab.
- `envs/` goes stale when a package is installed; `envs/README.md` says to
  re-export.
- Not done here: the camera's IP, MAC and orientation are still constants in
  `camera_view.py` (FW-0100).

## Follow-up after review (2026-12-07)

The `/review-wp` review of `1c07417` + `cd4e0eb` found no bug that changes a
session. Changes and clarifications:

- **CPU list:** the machine file's `avoid_cpus` now also beats an
  `avoid_cpus` key in the tracked `dlc_offline.json`, so "the machine file
  wins" holds everywhere. A key in `dlc_offline.json` only matters on a PC with
  no machine file. Today `dlc_offline.json` has no such key (removed in WP-1C).
- **GPU folder:** the same-name lookup covers the interpreters only, not the
  `dlc_gpu` venv folder (a venv, not a conda env). `dlc_offline` now prints a
  warning at start when `extra_site_packages` does not exist (the worker
  silently leaves it out, so the run would use the env's own torch). On a new
  account, set `dlc_offline_extra_site_packages` in the machine file.
- **Operator-visible:** with `animals.json` missing, unreadable or empty, the
  Records Manager lists no rats, and the Daily form's animal box is read-only,
  so no weight can be entered until the file is fixed. Before, a guessed
  600/601/602 roster accepted entries.
- **`export_dlc_live` default** follows the DLC project's *current* iteration
  (the old constant was fixed at iteration 1). After a retrain, the default
  points at the new iteration's `train/` folder; to export an older one, pass
  `--train-dir`. If the new iteration has no `snapshot-best-140`, the export
  fails on the missing file rather than exporting a different model.
- **Docstrings:** `machine_config` and `cpu_policy` live under `core/` but read
  a file; their docstrings now say so instead of "pure".
- **Not proven yet:** nobody has rebuilt a machine from `docs/day0-setup.md` or
  run `conda env create` from `envs/`. A person walks the guide on a spare
  account and fills in the Defender exclusions before Gate 2.

## Evidence / links

- Handover review `[A-10, B-08]`, `[B-16]`; plan WP-3D1.
- Tests: `host/tests/test_machine_config.py`, `test_export_dlc_live.py`,
  `test_cpu_policy.py`, `test_paths.py`, `test_animals.py` (`TestRosterProblem`),
  `test_records_manager_roster.py` (`TestRosterProblemBanner`).
- Machine facts recorded in `docs/day0-setup.md` were read from `PBS-CD-GPU1`
  on 2026-12-07 with read-only commands.
