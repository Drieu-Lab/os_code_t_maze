# ADR 0343: Choose the owner's workspace once, before launching either window

- **Status:** Proposed (implemented in dev; live acceptance pending)
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Affects:** `host/make_desktop_shortcuts.ps1`, `host/start_rig.bat`,
  `tmaze.ui.launcher`, `task_view`, `records_manager`, `session_controller`,
  `experiment_control`, `paths`, `io.single_instance`
- **Supersedes / Superseded by:** Partly supersedes 0319 (shortcut pairs),
  0330 (Windows session scope and lock failure), 0053 (handshake in a named profile)

## Context

Six shortcuts would allow the operator to open records for one person and
the rig for the other by mistake. The last editor and trainer were also
remembered on the PC. The animal's owner determines where a session belongs;
the people training and entering data may be different.

## Decision

One Windows **T-maze** shortcut opens a chooser with no preselected person.
It shows the selected operator's recording destination, search folders and
tracking request. It rechecks the selection before dispatching the existing
batch files with the same explicit initials. Camera is the chooser default;
direct rig commands still default to Classic. Records alone needs neither a
working tracker nor access to the controller. A malformed tracking request
blocks rig dispatch in the chooser. Model loading and actual task position
are still verified in Setup and on the Session panel (ADR-0335).

Under a profile, Task lists active IDs owned in the shared saved roster and
dummy `000`. Reopening the list rereads the file. No animal is chosen for
the operator at launch, including by a firmware message. The dropdown is
not authorization: Session Start still checks the owner and the plan. New
roster entries default to the selected owner. Trainer and Editing as start
with the profile but must identify the actual people on duty. Changing
either does not change the current workspace or transfer ownership.

One controller serves the PC, including Remote Desktop. The launcher and
batch pre-check for an existing controller. The controller itself must
obtain the machine-wide Windows named mutex (exclusive handle) before
opening, even if two launches race. An unavailable guard blocks control.
Windows releases the handle on process exit.

## Alternatives considered

- **One roster per profile:** would split historical identity and duplicate
  ownership. The roster is shared, including when another trainer covers.
- **A profile editor or hot switching:** would need new file-write safeguards
  and could split an ongoing session across folders. Use reviewed profile
  files and relaunch instead.

## Consequences

No schema change. No profile, registry or desktop shortcut is created merely
by opening the chooser. Submitting both launch commands is not a promise
that both windows opened. Check both titles, storage and tracking before
Start. Close older versions before rollout: they cannot share this guard.
Existing direct launchers remain the fallback. A rollback to the previous
release also restores its older procedure-selection behavior.

## Evidence / links

- `tests/test_launcher.py`, `test_make_desktop_shortcuts.py`,
  `test_single_instance.py`, `test_gui_release_day.py`.
- [Setup](../day0-setup.md#experimenter-profiles) and
  [operator checks](../operator-runbook.md#experimenter-profiles).
  Mocked dispatch and disposable shortcuts do not verify physical startup
  or the actual Remote Desktop session.
