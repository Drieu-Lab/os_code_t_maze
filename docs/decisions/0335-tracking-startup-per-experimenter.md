# ADR 0335: An optional tracking startup in each experimenter profile

- **Status:** Proposed (implements Ravi's startup brief with the owner's
  2026-12-20 choices; awaits his review on the rig)
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; requirement by Ravi
- **Affects:** `host/tmaze/core/tracking_startup.py` (new), `host/tmaze/paths.py`
  (`ExperimenterProfile.tracking_startup`), `host/tmaze/ui/tracker_view.py`
  (`apply_startup`, `show_startup_error`, `task_position_text`),
  `host/tmaze/ui/session_controller.py` (task-position readout),
  `host/tmaze/ui/experiment_control.py` (`run_tracking_startup`),
  `host/tmaze/ui/tooltip_text.py`, `host/experimenter_profiles/RJ.json`
- **Supersedes / Superseded by:** partly supersedes ADR-0319's "Profile files
  stay folder-only": a profile may now also hold a `tracking_startup` block.
  Its folders, ownership and launch checks are unchanged.

## Context

Every day Ravi opens the rig and does the same steps by hand: tick
**Enable tracking**, load `animal_ratmodel_261219.npz`, start DLC-Live
(up to about 2 minutes), then tick **Use head for task** so the task uses the
DLC head and falls back to the centre of mass (CoM) when the head is missing
([gui-design.md](../design/gui-design.md), startup). Other experimenters do not
use these settings, so they cannot become rig defaults.

The brief also asks that the screen keep apart what was requested, what is
loading, what is running and what failed; that a missing model is never
silently replaced; that nothing captures a background, primes or starts on its
own; and that a DLC-Live start-up failure is not confused with the head being
missing on some frames (the CoM fallback during a session).

## Decision

- **Where it lives (owner: storage in the profile).** An optional
  `tracking_startup` block in `host/experimenter_profiles/<INITIALS>.json`:

  ```json
  "tracking_startup": {"enable_tracking": true,
                       "model": "animal_ratmodel_261219.npz",
                       "dlc_live": true, "task_position": "head"}
  ```

  Every key is optional and off by default. `model` is a file in
  `host/ratmodels/` or a full path. `task_position` is `"head"` (needs
  `dlc_live`) or `"com"`. Edited by hand and committed (owner: hand edit);
  RJ's block is added in this change. Without `--profile`, or with a profile
  that has no block, nothing changes.
- **When it runs (owner: automatically).** Shortly after Experiment Control
  opens under that profile, in order: tracking on, the model loaded (its saved
  settings restored as by **Load model...**; instead of the dialog, the status
  names the settings that changed), DLC-Live started, and, once DLC-Live is
  ready, the task moved to the head. A step that fails is shown and the next
  steps still run.
- **What it never does.** No background capture, no prime, no Start. A missing
  or unreadable model is reported, never replaced by another one. The task
  moves to the head only if DLC-Live becomes ready before the first session
  or recording since launch; otherwise it is reported as not applied and the
  operator ticks **Use head for task** by hand. If the operator switches
  DLC-Live off before it is ready, the status says so and the head is left to
  the operator too.
- **A bad block does not stop the launch.** Unlike a bad folder (ADR-0319),
  a block with an unknown key, a wrong type or `"head"` without DLC-Live is
  shown in red as not applied and nothing is set up: the folders are still
  right, and the operator can do the steps by hand.
- **What the operator sees (owner: a Session-panel line).** Setup → Tracking
  shows a **Tracking startup** box only when a block exists: what the profile
  asked for, then one line per step with its state (`on`, `loaded (n=…)`,
  `loading (up to ~2 min)`, `ready`, `failed: …`, `not applied: …`), with the
  current state added when it has changed since. Red when a step failed or was
  not applied. The Session panel, in both layouts, shows `Task position: head
  (CoM fallback)`, `centre of mass (head requested, DLC-Live loading)`,
  `centre of mass (DLC-Live stopped)` (DLC-Live failed during a session; the
  rest is logged as `com_fallback`), `centre of mass` or `tracking off`, with
  `- locked until Stop` while a session or recording runs. A DLC-Live failure
  is therefore never shown as the head, and is distinct from the head being
  missing on some frames. The line is shown for every experimenter, since the
  choice matters with or without a startup.
- **Older code.** The profile loader ignores unknown keys, so the block is
  harmless to code from before this change.

## Alternatives considered

- **A separate per-experimenter settings file.** Rejected by the owner: one
  file per person is easier to find and review.
- **A Start button for the startup instead of running it at launch.**
  Rejected by the owner: the steps are the same every day.
- **A dialog to edit the block.** Rejected for now: hand editing is enough
  for one person, and is documented.
- **A confirmation dialog at Start.** Rejected: the Session-panel line shows
  the task's position source without another click.
- **Refuse the launch on a bad block, as for bad folders.** Rejected: the
  tracking settings do not decide where data is written, so the operator can
  carry on by hand.
- **Fall back to another model, or to the CoM silently.** Rejected by the
  brief.

## Consequences

- RJ's rig opens with tracking on, his model loaded and DLC-Live starting.
  He still captures the background and checks the mask by hand (ADR-0334).
- Loading the model at launch restores its saved settings, which replace the
  operator's last tuning for that run, exactly as a manual **Load model**
  does.
- The Session panel gains one line, in the existing Trainer/Stage row, so the
  panel is no taller.
- In the dev worktree, `RJ.json` still cannot be used (its folders lie outside
  the scratch folder), so the startup is tested with fakes and the harness,
  and on the rig after the gate. The dev checkout's git-ignored
  `host/ratmodels/` lacks `animal_ratmodel_261219.npz` (the live one has it),
  so a dev harness run shows `Model: failed: … not found`.

## Evidence / links

- Tests: `tests/test_tracking_startup.py` (block validation, the profile loader
  keeping the block, the committed `RJ.json`, the launch hook, every step's
  outcome with a fake camera and DLC-Live helper: a session before DLC-Live is
  ready, even a stopped one; DLC-Live failing before and during a session; the
  operator switching it off; a step that raises);
  `tests/test_session_free_wiring.py::test_task_position_readout_locks_at_start`;
  `tests/test_experimenter_profiles.py` unchanged and passing.
- Harness screenshots (1920×1032) of Setup → Tracking and of the Session line
  in both layouts, with a fake DLC-Live helper.
- Independent review 2026-12-20: its fixes are in this change (the readout no
  longer says head after DLC-Live dies mid-session; any session since launch
  blocks the automatic head switch; guarded steps; the model's restored
  settings shown; the box marked "at launch" with current states).
- [ADR-0319](0319-experimenter-profiles.md) (profiles), ADR-0334 (background
  check), [config reference](../config-reference.md#experimenter-profiles),
  [runbook](../operator-runbook.md#experimenter-profiles).
