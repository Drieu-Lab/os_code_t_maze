# Agent guidelines

## Read on demand

- For behavior changes use [system design](docs/system-design.md) §§1–2, 10
  and affected sections. It governs the **target**, not what is deployed.
  Name the decision owner and check the effect on the next session and records.
  Reconcile conflicts before editing. Plans schedule work; ADRs explain why.
- **Read [CONTRIBUTING](CONTRIBUTING.md) before changing host code.**
  [Agent workflow](docs/agent-workflow.md) covers scope, escalation, tests
  and review. Read relevant sections, not entire histories. Reuse unchanged
  context, not stale results. Report outcomes and exceptions concisely.
- [README](README.md), [docs index](docs/README.md), [host](host/README.md),
  [firmware](firmware/README.md) and [wire protocol](firmware/PROTOCOL.md)
  are maps, not required bulk reading.
- Resources repo: consult its AGENTS.md for hardware, planning, research
  statement and K99. Animal work is governed by `animal_protocol/RA26A102.pdf`
  (§14d, ADR-0207), not the previous RA23A232. Never guess a welfare rule.

## Working in the dev worktree

Daily rat sessions run from the **live checkout** `os_code_t_maze` (branch
`restructure-tmaze`). Implementation work happens in a separate
[worktree](docs/glossary.md#worktree) next to it, `os_code_t_maze_dev` (branch
`handover/implementation`), so unfinished code never runs on a live animal. The
live checkout only moves forward at a planned merge ("gate").

- **Never edit the live checkout** or the live records repo
  `os_code_t_maze_resources` from a dev task. From the dev worktree, the path
  `../os_code_t_maze_resources` used throughout this file points at the **live**
  records; read it for context only.
- **Open `os_code_t_maze_dev.code-workspace`.** Its records folder is the
  scratch clone `../_dev_scratch/os_code_t_maze_resources`, so the live records
  are not in the window.
- **Every shell, before anything else:** dot-source
  `. .\host\dev_preflight.ps1` from the dev root (`-AllowDirty` only
  mid-package). Require `PREFLIGHT OK` or stop. It sets and checks all six
  overrides: dev code/imports, scratch resources, recordings, derivatives
  and no archives (`";"`). `host/rig_prefs.json` must also point to scratch
  (ADRs 0259–0260). Never replace the shared live editable install from dev.
- **Check before any run:** `python -c "import tmaze; print(tmaze.__file__)"`
  must print a path inside `os_code_t_maze_dev`. Use the `drieu_t_maze`
  interpreter (`C:\Users\Celine\anaconda3\envs\drieu_t_maze\python.exe`, or
  activate the env); a plain `python` on PATH may be a different Python.
- **Hardware:** only dry-run on the rig with the live rig GUI closed, with dummy
  animal `000`, launched from `os_code_t_maze_dev\host\start_rig.bat`.

## AI-assisted change rules — keep code understandable

- Run `git status` before edits in each affected repo. Flag and preserve
  others' changes; stage only your own files or hunks if intermixed.
- One purpose per commit/PR, reviewable in one sitting. A named human must
  understand the change and why, own it and be the git author. At a verified
  checkpoint **offer** a commit message or split. Never commit without approval.
- Use plain language for the lab. Explain jargon in chat; link or briefly
  gloss terms in documents and add recurring ones to the [glossary](docs/glossary.md).
- Use the least work that verifies correctness. Never economize on welfare,
  evidence, isolation, required tests or independent reviews. Stop for scope
  conflicts, scientific decisions or two failed fixes to the same issue.

## Update in the same change

- Runnable added, moved, removed or changed (including firmware, flags,
  defaults or launch directory): [PROGRAMS.md](PROGRAMS.md), one line and
  exact command in its workflow table. Details in `--help` and ADR. Library
  modules go in [host/README.md](host/README.md).
- Update [runbook](docs/operator-runbook.md) for operator changes,
  [config reference](docs/config-reference.md) for settings, schema and
  dictionary for recorded data, [setup](docs/day0-setup.md) for PC/env changes.
- Non-obvious choices (including protocol, timing, thresholds, volumes,
  architecture): next numbered [ADR](docs/decisions/README.md), complete
  [template](docs/decisions/template.md), index and references in code and
  commit/PR (`Refs ADR-NNNN`). Supersede, never rewrite reasoning.
- Non-trivial deferred code: next `FW-NNNN` template and index row in
  [future work](docs/future-work.md), with motivation, modules, related ADRs,
  approach and checks. When done, add an ADR and remove or mark Done.

## Triage the capture inbox

[`docs/notes/`](docs/notes/) is a **human-owned, low-friction capture inbox**
(`Bugs.md`, `Ideas.md`) — raw, possibly noisy jottings, distinct from the
curated `future-work.md` backlog (see ADR-0033). It is the human's space; do not
require it to be tidy.

You **may** read it for context and help it flow *out* (this is the only list
agents actively prune):

- A raw idea that is really a concrete deferred code change → promote it into
  [`docs/future-work.md`](docs/future-work.md) as a full `FW-NNNN` entry, then
  remove it from `docs/notes/Ideas.md`.
- A captured bug you fix in the current change → reference the fix in the commit,
  then remove it from `docs/notes/Bugs.md`.
- Leave anything you can't confidently triage where it is.

Don't invent entries here on the human's behalf; capture agent-deferred work in
`future-work.md` instead.
