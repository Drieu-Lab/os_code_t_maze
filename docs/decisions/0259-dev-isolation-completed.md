# ADR 0259: The dev preflight also isolates archives, derived data and the builders' code path, then checks every location

- **Status:** Accepted
- **Date:** 2026-12-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/dev_preflight.ps1`, `host/tmaze/paths.py` (`paths_outside`),
  `AGENTS.md`, `PROGRAMS.md`
- **Supersedes / Superseded by:** — (completes the dev-worktree isolation set up
  in Phase 0; work package WP-2B, part 1)

## Context

Implementation work runs in a separate git [worktree](../glossary.md#worktree),
`os_code_t_maze_dev`, next to the live rig checkout `os_code_t_maze`. The
preflight script set three variables so that dev programs use the dev code, the
scratch records clone and a scratch recordings folder. An independent review
reported two more ways dev work could reach live data. Checked on 2026-12-08
with the preflight on, the dev code resolved:

- **Recordings scanned:** the scratch folder **and `Z:\Ravi\phase3_recordings`**,
  the live archive named in the tracked `host/recordings_roots.json`. The
  registry builder, Records Manager, past-session reader and offline readers
  would list live sessions, and `sync_fit --all` writes a clock fit into every
  bundle it scans, so it would have written into live sessions.
- **Derived data:** **`Z:\Ravi\derivatives`**, the live folder named in the
  tracked `host/derivatives_root.json`. Offline DeepLabCut from dev would have
  written its results there. The review had not listed this one.
- **Scratch Excel builder:** `build_session_training_log.py` (in the records
  repo) finds the code repo through `OS_CODE_T_MAZE`, else the folder next to
  itself. That variable was set nowhere, and the folder next to the scratch
  records clone (`_dev_scratch\os_code_t_maze`) does not exist. So the builder
  read no live data, but the dev Records Manager's Generate failed with
  "session_registry.csv not found" and the session ignore list came back empty.

## Decision

1. `host/dev_preflight.ps1` also sets:
   - `TMAZE_RECORDINGS_ARCHIVES=";"`: no archive folders. The existing override
     in `tmaze.paths.archives_env_override` treats a set-but-empty list as "no
     archives". The value is `";"`, not `""`, because PowerShell deletes a
     variable set to an empty string, which would bring the `Z:` archive back.
   - `TMAZE_DERIVATIVES_DIR=..\_dev_scratch\derivatives`, created if missing.
   - `OS_CODE_T_MAZE=<the dev worktree>`, so the scratch records builders (and
     the reward-calibration plot) read the dev registry and ignore list.
2. Its last check resolves every location the tools would use (the scan roots,
   the write folder, the derived-data root, the records root) and fails if any
   lies outside the dev worktree and `_dev_scratch` (`tmaze.paths.paths_outside`).
   This also catches a primary scan folder set in `recordings_roots.json` or a
   variable that did not take.

## Alternatives considered

- **Copy the archive into scratch** instead of turning archives off. Rejected:
  the archive holds every older session's video, and dev work has not needed
  the old sessions; a test that needs a real bundle uses the trimmed fixture or
  a named copy.
- **Edit the tracked `recordings_roots.json` / `derivatives_root.json` in dev.**
  Rejected: they would reach live at the next gate and break the rig's history
  and DLC output.

## Consequences

- Nothing changes on the live rig: the tracked settings files are unchanged and
  the live rig never runs the preflight.
- The dev Records Manager no longer lists archived sessions. The dev registry was
  built with them, so its next rebuild asks the existing "the registry would
  shrink" question (ADR-0158); answering yes is expected.
- Still read from `Z:` in dev: the DeepLabCut model and project
  (`Z:\Ravi\dlc`, named in `host/dlc_offline.json`). It is a trained model, not
  session data or records, and dev DLC work needs it.
- The check runs once, when the shell is set up. A folder picked later in the
  GUI (Storage..., the Records Manager's Browse...) is not re-checked.
- The gate procedure's live check (a fresh shell has no isolation variables)
  now also covers `TMAZE_RECORDINGS_ARCHIVES`, `TMAZE_DERIVATIVES_DIR` and
  `OS_CODE_T_MAZE`.
- Not covered here: a dev program started from a shell that never ran the
  preflight gets none of these variables.

## Evidence / links

- Resolved locations before the change (2026-12-08, preflight on): scan roots
  `[_dev_scratch\recordings\phase3_recordings, Z:\Ravi\phase3_recordings]`,
  derived `Z:\Ravi\derivatives`, records `_dev_scratch\os_code_t_maze_resources`;
  `OS_CODE_T_MAZE` unset for the user and the machine; `_dev_scratch\os_code_t_maze`
  absent.
- Tests: `host/tests/test_dev_isolation.py` (the location check, and the real
  preflight run in a fresh PowerShell with the variables removed; skips on the
  live checkout).
- WP-2B part 1 commit.
