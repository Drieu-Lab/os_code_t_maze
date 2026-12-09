# Agent guidelines

Guidance for AI coding agents working in this repository.

## Orientation — read these, don't ask the user to point you at them

This file is loaded automatically at the start of every session, so you already
have it. You do **not** need the user to tell you to "review the material."
Instead, use the map below and read the specific doc the task calls for — read on
demand, don't bulk-read everything.

This project spans **two sibling folders**:

- **`os_code_t_maze/`** (this repo) — experiment code only: Arduino firmware and
  the PC-side Python control/monitoring tools. Start here:
  - [`README.md`](README.md) — architecture overview (broker + TCP clients).
  - [`PROGRAMS.md`](PROGRAMS.md) — every runnable program and its exact launch
    command (conda env `drieu_t_maze`).
  - [`firmware/PROTOCOL.md`](firmware/PROTOCOL.md) — serial/TCP message protocol.
  - [`docs/decisions/`](docs/decisions/) — ADRs explaining *why* key choices
    were made (read the index in [`docs/decisions/README.md`](docs/decisions/README.md)).
  - [`CONTRIBUTING.md`](CONTRIBUTING.md) — how code is written here (the
    "pure core + thin shell" pattern, the installable-`tmaze`-package layout +
    placement rule, the new-coder learning path), framed around minimizing
    comprehension debt. **Read it before writing or changing host code.** The PC
    tools are an installable package `tmaze` (source under `host/tmaze/`, layered
    `core / io / vision / ui / tools`; tests in `host/tests/`); run
    `pip install -e .` from the repo root once per machine, then launch runnables
    as `python -m tmaze.<layer>.<name>` (see ADR-0083).
  - [`docs/glossary.md`](docs/glossary.md) — plain-language definitions of the
    recurring technical terms (thread, lock, hot path, pure core, snapshot, …).
    Point to it (or gloss briefly) when you use jargon; add new recurring terms.
  - [`docs/operator-runbook.md`](docs/operator-runbook.md) — the daily rig
    procedure as the operator sees it (checklist, warnings, recovery, rollback),
    and [`docs/config-reference.md`](docs/config-reference.md) — every settings
    file and which one wins. Update them when a change alters what the operator
    clicks or sees, or how a settings file is read.
  - [`docs/day0-setup.md`](docs/day0-setup.md) — rebuilding the rig PC (or a new
    account) from scratch: the three Python envs (exact versions in `envs/`),
    symlinks, camera network, `Z:`, Arduino, and `host/machine_local.json`.
    Update it when a setup step, an env or a machine-specific setting changes.
  - [`docs/notes/`](docs/notes/) — the human-owned **capture inbox** (raw bug /
    idea jottings). Read it for context and triage it (see "Triage the capture
    inbox" below); don't treat it as authoritative.
  - `host/README.md`, `firmware/README.md` — component-level details.
- **`../os_code_t_maze_resources/`** (sibling repo) — planning, hardware
 references, lab notes, and mockups. Its own
 [`AGENTS.md`](../os_code_t_maze_resources/AGENTS.md) has the full file map and
 maintenance rules; start there for the rig manual/schematics, the Gantt/
 dependency planning, and the Obsidian notes. It also holds the project's
 *why* and governing constraints — read these when you need scientific or
 procedural context for a task:
 - `research_question/ResearchStatement_Drieu.pdf` — the PI's research
 statement. Its Project 1 is this rig's science as the lab now frames it (adds
 OFC to the recorded network, distinct vs shared outcomes per cue, and
 learning vs performance).
 - `research_question/k99/BRAINK99_Drieu.pdf` — the Drieu K99/R00 BRAIN grant. The
 rig implements its cue-guided, reward-directed task: rats learn to map two
 auditory cues to left/right choices for distinct rewards while the
 AC–VS–DS–HPC network is recorded (Neuropixels) to study wake/sleep neuronal
 reactivations.
 - `animal_protocol/RA26A102.pdf` — the current JHU ACUC protocol (PI Drieu,
 approved 2026-08-17) the experiments run under: Long-Evans rats, water
 restriction (maintained at 80-85% of free-water weight, s.14d; ADR-0207),
 viral injections, and survival surgery for probe implants.
 `animal_protocol/RA23A232.pdf` (PI Janak) is the previous protocol.
 - `rig-hardware/neural_recording/` — neural-recording hardware references and
 vendor orders (probes, headstages).

To get both folders auto-loaded in one Cursor window, open
[`os_code_t_maze.code-workspace`](os_code_t_maze.code-workspace) (a multi-root
workspace) instead of opening this folder alone. In the dev worktree, open
[`os_code_t_maze_dev.code-workspace`](os_code_t_maze_dev.code-workspace) instead
(see below).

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
- **Run the preflight in every shell:** `. .\host\dev_preflight.ps1` from the
  repo root (dot-sourced; add `-AllowDirty` for a later shell mid-package). It
  does everything in this and the next bullet and stops if a check fails.
- **Set six environment variables in every shell** before running anything:
  ```
  $env:PYTHONPATH = "c:\Users\Celine\Documents\git_repos\os_code_t_maze_dev\host"
  $env:OS_CODE_T_MAZE_RESOURCES = "c:\Users\Celine\Documents\git_repos\_dev_scratch\os_code_t_maze_resources"
  $env:TMAZE_RECORDINGS_DIR = "c:\Users\Celine\Documents\git_repos\_dev_scratch\recordings"
  $env:TMAZE_RECORDINGS_ARCHIVES = ";"
  $env:TMAZE_DERIVATIVES_DIR = "c:\Users\Celine\Documents\git_repos\_dev_scratch\derivatives"
  $env:OS_CODE_T_MAZE = "c:\Users\Celine\Documents\git_repos\os_code_t_maze_dev"
  ```
  The first makes every program (including helpers started from another
  folder) use the dev code; the next two send records edits and test bundles
  to scratch copies. The archive list `";"` means "no archives" (the tracked
  `host/recordings_roots.json` names the live `Z:` archive; an empty string
  would delete the variable), derived data goes to scratch instead of the live
  `Z:` folder, and `OS_CODE_T_MAZE` points the scratch records builders at the
  dev code (ADR-0259). The dev worktree's git-ignored `host/rig_prefs.json` also
  points `recordings_base` at the scratch recordings folder (that file outranks
  the variable). The preflight's last check fails if any location the tools
  would use lies outside the dev worktree and `_dev_scratch`. In a shell
  without the preflight the dev code refuses to start rather than use the live
  records (it is a git worktree; the live checkout is a normal clone; ADR-0260).
- **Check before any run:** `python -c "import tmaze; print(tmaze.__file__)"`
  must print a path inside `os_code_t_maze_dev`. Use the `drieu_t_maze`
  interpreter (`C:\Users\Celine\anaconda3\envs\drieu_t_maze\python.exe`, or
  activate the env); a plain `python` on PATH may be a different Python.
- **Hardware:** only dry-run on the rig with the live rig GUI closed, with dummy
  animal `000`, launched from `os_code_t_maze_dev\host\start_rig.bat`.

## AI-assisted change rules — keep code understandable

This repo grows fast, often via AI agents, in a lab with coders of differing
experience. The compounding risk is **comprehension debt**: code volume that
outruns what any human actually understands. Two rules keep that in check (the
code-level conventions live in [`CONTRIBUTING.md`](CONTRIBUTING.md)):

- **Human author of record.** Agent-generated code does not land until a named
  human can explain what it does and why. That human — not the agent — is the
  git author and owner of the change. If you are that agent, make the change
  explainable: small diffs, intent in the commit message, an ADR for any
  non-obvious decision. If a human cannot yet explain it, stop and explain it to
  them rather than merging.
- **Cap change size to human reviewability.** One purpose per commit/PR. If a
  change is too big for a human to review in one sitting, split it — land the
  pure core plus its tests separately from the GUI/firmware wiring that uses it.
  Prefer several small, reviewable changes over one large milestone drop. When the
  work reaches a coherent, self-contained checkpoint (it builds and its tests
  pass), pause and **offer to commit** — propose a commit message, and if the work
  spans multiple purposes, propose how to split it — rather than letting one large
  diff accumulate. Only commit when the human agrees; never commit automatically.
- **Check the working tree before you start.** Run `git status` (this repo, and
  the sibling `os_code_t_maze_resources` if your task touches it) *before* making
  code changes. Uncommitted changes already in the tree are almost always someone
  else's in-progress work — do **not** fold them into your commits. Keep your
  change isolated: stage only the files your task touched, leave the pre-existing
  changes alone, and flag them to the human. If unrelated edits are intermixed
  *within* a file you must touch, surface that and stage only your hunks rather
  than committing the mix. A dirty starting tree that goes unnoticed is how one
  commit ends up silently carrying two unrelated features.

## Explain for a non-specialist audience

The humans who own this code are not all trained in computer science, so an
explanation they cannot follow doesn't count as explained — the same
comprehension-debt principle, applied to prose. Two rules:

- **Prefer plain language; don't assume a CS background.** In chat, commit
  messages, ADRs, and comments, favour plain wording over jargon. When you use a
  live conversation to explain something and hit an unavoidable term, gloss it in
  a few words on the spot (e.g. "a *lock* — a way to let only one thread touch
  shared data at a time") rather than leaving it bare.
- **In documents, point to the glossary instead of re-defining.** On first use of
  a recurring technical term in a written doc (ADR, comment, PROGRAMS.md), briefly
  gloss it and/or link [`docs/glossary.md`](docs/glossary.md) rather than
  re-explaining it from scratch each time. When you introduce a *new* term that
  will recur, add a short entry to the glossary in the same change so it stays the
  single source of truth.

## Keep `PROGRAMS.md` up to date

[`PROGRAMS.md`](PROGRAMS.md) is the canonical list of runnable programs, their
descriptions, and their launch commands (Anaconda env: `drieu_t_maze`).

Whenever you add, remove, rename, or move a runnable program — or change how an
existing one is launched (its command, arguments, or required directory) — you
**must** update `PROGRAMS.md` in the same change so it stays accurate. This
includes:

- New host tools or scripts (Python or batch).
- New firmware sketches.
- New docs/tooling scripts.
- Changes to an existing program's run command, flags, or defaults.

Match the existing table format, keep descriptions to one line, and show the
exact command (noting the directory it should be run from). Put the entry in
the workflow table it belongs to: **Daily Rig Operation** (used every session),
**Setup & Calibration** (bench and setup tools, firmware sketches), **Offline
Post-Processing** (programs that read finished bundles), or **Developer /
Tests**. Options and behaviour details go in the program's `--help` and its
ADR, not in `PROGRAMS.md`. A library module (not runnable) gets a line in the
module map in [`host/README.md`](host/README.md) instead.

## Record non-obvious decisions as ADRs

[`docs/decisions/`](docs/decisions/) is the decision log: numbered, immutable
Architecture Decision Records that capture *why* a choice was made, not just
*what* changed.

Whenever you make a decision whose reasoning isn't self-evident from the diff,
add an ADR in the **same change**. This includes:

- Protocol changes (framing, message format, version bumps).
- Timing / threshold / volume constants whose value is a deliberate choice.
- Architectural decisions (process splits, resource ownership, transports).
- Anything where a future reader would reasonably ask "why this way?".

Copy [`docs/decisions/template.md`](docs/decisions/template.md) to the next
`NNNN-short-title.md`, fill in every section (context, decision, alternatives,
consequences, evidence/links), add a row to the index in
[`docs/decisions/README.md`](docs/decisions/README.md), and reference the ADR
from the code (`// see docs/decisions/NNNN`) and the commit/PR body
(`Refs ADR-NNNN`). Never rewrite an existing ADR's reasoning — supersede it with
a new one. See [`docs/decisions/README.md`](docs/decisions/README.md) for the
full workflow. Skip ADRs for obvious, mechanical, or cosmetic changes.

## Track future work

[`docs/future-work.md`](docs/future-work.md) is a mutable backlog of **candidate
code changes that were deliberately deferred** — distinct from ADRs (decisions
already made) and from the planning/Gantt in the `os_code_t_maze_resources` repo
(project timeline).

Whenever you defer a non-trivial idea — something a future reader would want to
pick up but that's out of scope for the current change — **add an entry** using
the template in that file (copy it, take the next `FW-NNNN` id, add an index
row). Capture enough context to reconstruct it: motivation, affected modules,
related ADRs, a sketch of the approach, and how to evaluate it. When an item is
implemented, record the reasoning in a new ADR and remove (or mark `Done`) its
backlog entry.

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
