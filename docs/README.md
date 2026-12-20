# docs

## Guides

- [System design](system-design.md) — approved target behavior and decision
  owners, not the deployment status. Use release-matched operating instructions.
- [GUI design](design/gui-design.md) — living design brief for Experiment
  Control and Records Manager: operator observations, interim usability
  proposals, longer-term redesign and open questions.
- [Records Manager brief](design/records-manager.md) and
  [implementation checklist](design/records-manager-implementation.md) —
  interim workflows, operator wording and verification before handover.
- [Agent workflow](agent-workflow.md) — select context, scope work, verify,
  escalate and hand off a change.
- [`operator-runbook.md`](operator-runbook.md) - running a training day on the
  rig: the daily checklist, end-of-day records, warnings, recovery and
  rollback, bench tests, where recordings go.
- [Gate 4-I and handover](decisions/0327-gate-and-operator-handover.md) —
  release checks, manual checks on disputed water evidence and the separate
  operator rehearsal. See [rollback](operator-runbook.md#roll-back-the-rig-code-after-a-gate).
- [`how-tracking-and-rules-work.md`](how-tracking-and-rules-work.md) - a
  plain-language, no-coding walkthrough of the camera pipeline: the blob
  tracker, the maze-state estimator, the task-event layer, and the rules
  engine, and how they chain together.
- [`maze_state_validation.md`](maze_state_validation.md) - the beam-vs-vision
    agreement / latency validation harness for the maze-state estimator.
- [`mapping-session-runbook.md`](mapping-session-runbook.md) - how to record the
  board-LED mapping session that `sync_fit --map` builds `host/led_map.json` from.

## Reference

- [`glossary.md`](glossary.md) - plain-language definitions of the recurring
  technical terms.
- [`bundle-data-dictionary.md`](bundle-data-dictionary.md) - how to read a
  recorded session folder without the rig code: every file, its clock, and the
  traps; with tested Python/MATLAB examples in [`../examples/`](../examples/).
- [`config-reference.md`](config-reference.md) - every settings file: what it
  controls, how safe an edit is, and which file wins when two disagree.
- [`records-schema.md`](records-schema.md) - every animal/session records file,
  what writes it, and its schema version.
- [`derivatives_format.md`](derivatives_format.md) - the derived-data folder
  (results computed after recording, e.g. DeepLabCut).
- [`decisions/`](decisions/) - the ADRs: why key choices were made.
- [`future-work.md`](future-work.md) - deferred code changes (`FW-NNNN`).
- [`design/`](design/) - longer design notes and reviews (cross-stream sync,
  data format).

## Notes

- [`notes/`](notes/) - the human-owned **capture inbox** for code bugs and ideas
  (`Bugs.md`, `Ideas.md`); openable as an Obsidian vault. Raw jottings that get
  triaged into [`future-work.md`](future-work.md) / ADRs (see ADR-0033). Distinct
  from the curated backlog in [`future-work.md`](future-work.md).

## Architecture diagrams

A Graphviz view of how the rig's programs interact at runtime (the closest
thing this repo has to `rqt_graph`, since it isn't a ROS system).

## Files

- `architecture.dot` - the graph source (nodes = processes/devices, edges =
  serial / TCP / function-call / TTL links). Edit this to keep the diagram
  current.
- `render_graph.py` - renders `architecture.dot` to an image.

The rendered image is not committed; render it when you need it.

## Install Graphviz

The `drieu_t_maze` env already has it. In another conda env, the easiest path
gets both the Graphviz binaries and the Python bindings:

```
conda install -c conda-forge graphviz python-graphviz
```

(Equivalently: install the Graphviz CLI so `dot` is on PATH, or
`pip install graphviz` alongside a system Graphviz install.)

## Render

```
python docs/render_graph.py                 # -> docs/architecture.png
python docs/render_graph.py --format svg    # -> docs/architecture.svg
python docs/render_graph.py --open          # render then open the image
```

The script uses the `dot` CLI if it's on PATH, otherwise falls back to the
`graphviz` Python package; if neither is found it prints install instructions.
In `drieu_t_maze`, `dot.exe` is in the env's `Library\bin` folder, which is on
PATH once the env is activated.

## Legend

- **ellipse** - a running process
- **rounded box** - a module inside `experiment_control` (same process)
- **3D box** - a hardware device (not a process)
- **folder** - files on disk (session bundle, records repo, derived data)
- **solid orange edge** - USB serial link (protocol v11, newline-delimited ASCII)
- **bold blue edge** - TCP fan-out on `localhost:5555` (the telemetry "bus")
- **purple edge** - a command back to the Due through the broker, or a program
  started from the Records Manager
- **dashed edge** - in-process call, helper-process link, or file read/write
- **dotted edge** - hardware TTL signal to Open Ephys (parallel to the serial wire)
- **grey dashed node** - legacy or optional program
