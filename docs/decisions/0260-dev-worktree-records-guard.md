# ADR 0260: The dev copy of the code refuses to use the records when it runs without the preflight

- **Status:** Accepted
- **Date:** 2026-12-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/paths.py` (`is_worktree_checkout`),
  `host/tmaze/core/records/animals.py` (`resources_root`, `dev_isolation_problem`),
  `host/start_rig.bat`, `AGENTS.md`, `docs/config-reference.md`, `docs/day0-setup.md`
- **Supersedes / Superseded by:** — (extends [ADR-0259](0259-dev-isolation-completed.md);
  work package WP-2B, part 2)

## Context

ADR-0259 makes the dev preflight set every isolation variable and check the
result. It cannot protect a shell that never ran it. A dev program started that
way (for example `os_code_t_maze_dev\host\start_rig.bat` by double-click) gets
none of the variables, and the records lookup
(`tmaze.core.records.animals.resources_root`, ADR-0075) falls back to the
folder next to the code repo. For the dev worktree that folder is
`git_repos\os_code_t_maze_resources`, the **live** records repo, so a Roster
save or a daily-log entry from dev would change live animal records.

The live rig checkout `os_code_t_maze` is a normal clone: its `.git` is a
folder. The dev checkout is a git [worktree](../glossary.md#worktree): its
`.git` is a file pointing at the main repository (checked 2026-12-08).

## Decision

- `paths.is_worktree_checkout()` is true when the code repo's `.git` is a file.
- `animals.dev_isolation_problem()` returns a message when the code runs from a
  worktree and `OS_CODE_T_MAZE_RESOURCES` is not set; otherwise `None`.
- `animals.resources_root()` raises `RuntimeError` with that message instead of
  falling back to the folder next to the code. With the variable set, or on a
  normal clone, it behaves exactly as before.
- `start_rig.bat` runs the same check before opening any window and pauses on
  the message, because the windows it opens close on a crash and the operator
  would see nothing. On the live checkout it prints nothing.
- Only the records variable is required. The preflight sets all six variables
  together, so a missing one means it was not run, and the preflight's own
  check (ADR-0259) covers the rest. (Owner, 2026-12-08.)

## Alternatives considered

- **Guard only in `start_rig.bat`.** Smaller, but the Records Manager and the
  tools started with `python -m ...` from the dev `host\` folder would still
  fall back to the live records. The owner chose the guard in the records
  lookup (2026-12-08).
- **Detect the dev copy by branch name.** Rejected: needs git on PATH at run
  time, and a rollback on live (`git switch --detach pre-gate-<n>`) has no
  branch. The `.git` file-or-folder test needs nothing.
- **Require all six variables.** Rejected (owner): one is enough to tell
  "preflight ran" from "it did not".
- **A future-work entry instead of a fix.** Rejected by the owner: the gap
  writes live animal records, so it was closed in the same package.

## Consequences

- Nothing changes on the live rig: its checkout has a `.git` folder, so the
  guard never fires; a package install without `.git` is treated the same. If
  the live checkout ever became a worktree it would need
  `OS_CODE_T_MAZE_RESOURCES` set; revisit this ADR then.
- A dev program run without the preflight stops at start with the message.
  `camera_view` resolves the calibration path when it is imported, so
  Experiment Control stops while loading rather than at the first records read.
- The guard only acts when the dev code is the code that runs. The shared
  conda env's `tmaze` install points at the live `os_code_t_maze\host`, so in a
  shell without the preflight, `python -m tmaze...` started from any folder
  other than `os_code_t_maze_dev\host` runs the LIVE program against the live
  records (checked 2026-12-08: from the dev repo root `tmaze` imports from the
  live checkout, from the dev `host\` folder from dev). That is the live
  program working as normal, not dev code leaking; the dev `start_rig.bat` is
  covered because it changes to the dev `host\` folder first.
- `start_rig.bat` starts Python once more before the windows open, and if
  `tmaze.core.records.animals` cannot be imported it now pauses and exits there
  (Experiment Control would have failed anyway).
- This is shared code the live rig runs on every launch; it reaches the rig with
  the next gate after its commit, and the gate dry run exercises it.

## Evidence / links

- 2026-12-08: live `os_code_t_maze\.git` is a folder, dev
  `os_code_t_maze_dev\.git` is a file. The `start_rig.bat` line run in `cmd`
  without the variable printed the message with exit code 1, and with it exit
  code 0 and no output.
- Tests: `host/tests/test_worktree_guard.py` (normal clone unchanged with the
  variable unset, empty or set; worktree refuses without it and uses it when
  set; the real `.git` check through the lookup on fake folders; the exact
  `start_rig.bat` line run in `cmd`, which must print nothing when there is no
  problem).
- First review of part 2 found the pre-check printed a blank line on a clone
  (`print(m or '')`); fixed before commit.
- WP-2B part 2 commit.
