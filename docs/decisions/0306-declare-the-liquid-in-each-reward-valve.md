# ADR 0306: Declare the liquid in each reward valve

- **Status:** Accepted
- **Date:** 2026-12-16
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/reward/valve_liquids.py` (new: the grid, its
  file and the readout text), `host/tmaze/ui/valve_liquids_view.py` (new: the
  Liquids... dialog and the Task-tab readout), `host/tmaze/ui/task_view.py`,
  `host/tmaze/ui/session_controller.py` (Reward field removed; grid locked
  from Start to Stop and written to the bundle), `host/tmaze/ui/rules_view.py`
  (Left/Right "Loaded liquid" boxes removed), `host/tmaze/ui/phase3_controller.py`,
  `host/tmaze/ui/experiment_control.py`, `host/tmaze/core/reward/reward_calibration.py`
  (`valve` column, CSV schema 2), `host/tmaze/tools/reward_calibrate.py`
  (`--valve`), `host/tmaze/core/session/session_plan.py` (`reward_ports`),
  `host/tmaze/core/session/bundle_audit.py` + `bundle_audit_inputs.py`
  (`valves` check), `host/tmaze/core/phase3/bundle_format.py` (format 10)
  (WP-DC09a)
- **Supersedes / Superseded by:** Supersedes the Session panel "Reward" field
  of [ADR-0079](0079-sticky-session-metadata-in-bundle.md) and
  [ADR-0091](0091-reward-volume-curve-per-liquid.md) (the remembered
  `reward_type` now only seeds center R2), and the Rules "Loaded liquid"
  boxes of [ADR-0293](0293-shaping-preview.md).
  Retires the Reward-field part of FW-0104.

## Context

Each port (left, right, center) has three liquid valves, R1 to R3, plus drain
and rinse. The task always fires R2 of its reward port: the dispatcher sends
`R<port>1,<ms>` and `REWARD_SOLENOID_INDEX` in `rig_config.h` is 1. The rig
recorded the liquid only per port: the Session panel's Reward field was center,
the Rules tab's two boxes were left and right, and nothing said which valve
held it. Free Recording recorded no declaration at all, R1 and R3 had none,
and `reward_calibration.csv` had no valve column, so a curve measured on
another valve would have been read as R2's.

The owner confirmed on the rig that the Solenoid-test buttons open the right
valves and that only center R2 is calibrated today. The Rig view is already
crowded.

## Decision

- **One 3 × 3 grid, on the Task tab** (owner, 2026-12-16). A **Liquids...**
  button beside the Animal ID opens left/right/center × R1/R2/R3; each cell
  is `10% sucrose`, `water` or empty, and shows calibrated or uncalibrated.
  Center R2 starts from the remembered Reward choice (`reward_type` in
  `rig_prefs.json`); every other valve starts empty. Save keeps the grid on
  this PC (`rig_prefs.json` key `valve_liquids`; `reward_type` follows center
  R2 so an older build shows the same liquid).
- **The readout names only the task's valve.** One line under the Animal ID:
  `Task reward: center R2 · 10% sucrose · calibrated`, with a count of other
  loaded valves; red when the task valve is undeclared, holds another liquid
  than the procedure, or has no measured curve. A Free Recording shows
  `Manual only · center R2 …`. The ports come from the prepared preview
  (`session_plan.reward_ports`); with no preview the line repeats why.
- **The plan still reads a port → liquid map, and it is R2.** Phase 3 and
  Rules prepare from `ValveLiquids.loaded_ports()`, the R2 column of declared
  ports. R1/R3 never reach the plan, so they cannot change a reward width.
  A grid change refreshes the preview; Start refuses if the grid changed
  after the click, and the grid is locked from Start to Stop.
- **Retired:** the Session panel's Reward dropdown and the Rules tab's
  Left/Right "Loaded liquid" boxes. The Rules extra check that center held
  the procedure liquid is gone: preparation already checks each rewarded
  port's R2.
- **Every bundle records the grid** as `config/valve_liquids.json` (manifest
  stream `valve_liquids`): all nine cells (`null` = empty) and
  `task_valves`, e.g. `[{"port": "center", "valve": "R2"}]`, empty for a Free
  Recording. Format 10. Readers take an older bundle's settings `loaded` map
  as R2. The bundle audit's new `valves` check compares the file with the
  prepared plan and is "not checked" before format 10.
- **Calibration rows name their valve.** `reward_calibration.csv` gains a
  `valve` column (schema 2). A blank or missing valve is R2, so today's file
  reads unchanged. Only R2 rows size rewards or estimate water; R1/R3 rows
  only mark those valves calibrated. `reward_calibrate --valve R1|R2|R3`
  records the valve and fires that column.
- **Unchanged:** the firmware, `rig_config.h` and the shipped profiles. The
  valve stays R2 in code. Manual presses keep the session liquid for now;
  WP-DC09b adds per-valve manual accounting and the uncalibrated-valve toggle.

## Alternatives considered

- **Keep per-port fields and document "means R2".** Rejected by the owner:
  R1/R3 contents stay undeclared and Free Recording stays unrecorded.
- **Put the grid in the Session panel or Rig view.** Rejected by the owner:
  too crowded; the Task tab is where the procedure and preview are checked.
- **A valve setting in each task profile.** Rejected for now: the hardware
  fires R2 only and the owner did not want profile or firmware edits.
- **Show every valve in the readout.** Rejected by the owner: only the task's
  valve matters for Start; the dialog shows the rest.

## Consequences

The operator now checks the reward liquid on the Task tab, not the Session
panel. A rig whose prefs hold an unclear Reward spelling (for example
`sucrose`) starts with center R2 empty and must declare it once. The plot
script in the resources repo reads the calibration CSV by column name, so it
keeps working, but it does not yet separate R1/R3 rows from R2.

## Evidence / links

- `host/tests/test_valve_liquids.py` (grid, prefs, bundle file, readout).
- `host/tests/test_reward_calibration.py` (`TestValveColumn`).
- `host/tests/test_bundle_audit.py` (`TestValveLiquids`).
- `host/tests/test_session_free_wiring.py`
  (`test_valve_liquids_are_recorded_and_locked`,
  `test_task_tab_readout_follows_the_controller`).
- `host/tests/test_session_phase3_wiring.py`
  (`test_valve_grid_reaches_preview_bundle_and_readout`,
  `test_liquids_dialog_saves_to_this_pc_and_refuses_while_recording`).
- `host/tests/test_session_rules_wiring.py` (`test_port_r2_declaration_required`).
- Design: `docs/system-design.md` §5 (rig setup owner), §7 (calibration).
