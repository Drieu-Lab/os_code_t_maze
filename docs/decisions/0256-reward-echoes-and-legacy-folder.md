# ADR 0256: Only reward-spout echoes stamp a trial's firmware reward time; retired scripts move to host/legacy/

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py` (`apply`, `REWARD_SOLS`),
  `host/tmaze/ui/maze_gui.py` (`main()`, `WATER_NOT_COUNTED`),
  `host/tmaze/core/records/records_git.py` (`git_runner`),
  new `host/legacy/` (`led_sync_prototype.py` moved from `host/tmaze/tools/`,
  `test_sensors_licks.py` moved from `host/tools/`, `README.md`),
  `PROGRAMS.md`, `host/README.md`, `CONTRIBUTING.md`,
  `.cursor/rules/conventions.mdc`, `docs/architecture.dot`,
  `docs/design/cross-stream-sync-design.md`
- **Supersedes / Superseded by:** — (narrows ADR-0165's "first SOL/REWARD echo";
  ADR-0165 is otherwise unchanged). Superseded in part by ADR-0307: only the
  prime's own echo, credited by the delivery ledger, stamps `reward_cmd_fw_ms`.

## Context

Handover review finding `[A-22]` (WP-3B5) listed four small defects. Three are
still in the code:

- **Wrong valve stamps the reward time.** ADR-0165 stamps a Phase 3 trial's
  `reward_cmd_fw_ms` from the first `SOL` or `REWARD` echo after the reward
  pulse (the *prime*) fires. Any `SOL` line counted, including the drain
  (`sol` 3) and the rinse (`sol` 4), which never carry reward. In Phase 3 the
  firmware's automatic well clean is off (Free Roam), so a drain/rinse echo only
  appears when someone presses that valve by hand. If it landed between the
  prime and the prime's own echo, the trial got the drain's time.
- **`maze_gui` starts on import.** It built its Tk window and connected to the
  broker at module level, so any import opened a rig window. Its reward-spout
  buttons also give water that no session counts. Only Experiment Control's
  Solenoid test, pressed during a recording, reaches the summary's
  `manual_water` (ADR-0084, 0238). A `maze_gui` press reaches only the raw
  serial capture, and `bundle_audit` reports the mismatch afterwards.
- **Retired scripts beside live tools.** `led_sync_prototype` (the spike that
  became `sync_fit`) sat in `tmaze/tools/`, and `test_sensors_licks.py` (opens
  COM3 directly, so it can't run with the broker) sat in `host/tools/`.

The fourth part, the firmware `cmdBuf` / `drainSerial` bugs, was fixed in
WP-3A1 (ADR-0247).

Separately, `records_git.git_runner` (the Records Manager's "Commit records")
ran git without `CREATE_NO_WINDOW`, unlike `provenance.py` since WP-3C4
(ADR-0252). On Windows a GUI with no console of its own would flash a console
window per git call. It already had a 60 s timeout. The only git calls at
Session Start are the two in `provenance.code_commit`, each with a 10 s timeout
and the no-window flag.

## Decision

1. **Reward echoes.** `Phase3ControlView.apply` forwards a `SOL` echo as a reward echo
   only when its solenoid column is a reward spout: `REWARD_SOLS = (0, 1, 2)`,
   the R1-R3 columns of `SOLENOID_TABLE` in `firmware/common/rig_config.h`.
   `REWARD` lines are forwarded as before; the firmware only writes them for a
   reward-spout pulse. The prime itself is `R<port>1`, so it is unaffected.
2. **`maze_gui`.** All window, client and main-loop code moves into `main()`,
   run only under `if __name__ == "__main__":`. The window shows a permanent red
   line under the solenoid grid: water given here is not counted; during a
   session use Experiment Control's Solenoid test, after Start. The buttons stay,
   because `docs/mapping-session-runbook.md` fires every valve from this grid
   for the LED map.
3. **`host/legacy/`.** Retired scripts move to `host/legacy/`, outside the
   installed `tmaze` package, with a `README.md` saying they are unmaintained and
   untested. They are run from `host/` as `python legacy/<name>.py`; they still
   import `tmaze`. This change moves `led_sync_prototype.py` and
   `test_sensors_licks.py`. `blob_tracker_prototype` stays in `tmaze/tools/`:
   despite its name it is a documented Setup tool for registering a rat model.
4. **`records_git`.** `git_runner` passes
   `creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)`, as `provenance`
   does.

## Alternatives considered

- **Bind reward echoes only to the exact reward column (`sol == 1`).** It is
  stricter, but R1/R3 are also reward spouts, and the review asked for 0-2. The
  difference matters only if someone fires R1 or R3 within milliseconds of a
  prime.
- **Bind reward echoes from `REWARD` lines only.** Same firmware time as the
  prime's `SOL` line, but it changes which line ADR-0165 binds and leans on the
  firmware writing `SOL` before `REWARD`. Not needed to fix the finding.
- **Remove `maze_gui`'s water buttons.** It would break the mapping-session
  runbook, which needs every valve.
- **Move `blob_tracker_prototype` too.** It would bury a working, documented
  tool (`PROGRAMS.md` Setup table, `docs/how-tracking-and-rules-work.md`).
- **`host/tmaze/legacy/` inside the package.** It keeps `python -m` launches,
  but a package subfolder reads as supported code and gets installed.

## Consequences

- A drain or rinse press during Phase 3 can no longer set a trial's
  `reward_cmd_fw_ms`. Bundles recorded before this change may still hold such a
  stamp; `bundle_audit` checks each stamp against a `REWARD` line, so a wrong one
  shows as `no_pulse`.
- Water from `maze_gui` is still uncounted; the window and the runbook now say
  so. A file of the Solenoid-test presses themselves is ADR-0257.
- The two moved scripts have new launch commands (`PROGRAMS.md`). Nothing
  imported them.
- Follow-ups recorded in `docs/future-work.md`: a lost prime echo still lets the
  trial's first top-up echo stamp `reward_cmd_fw_ms`; the provenance git calls
  run between t0 and the Phase 3 / camera binding at Start.

## Evidence / links

- Review `[A-22]` (handover review master, item 32); plan package WP-3B5.
- `firmware/common/rig_config.h` `SOLENOID_TABLE`, `REWARD_SOLENOID_INDEX`,
  `DRAIN_SOLENOID_INDEX`, `RINSE_SOLENOID_INDEX`; `firmware/PROTOCOL.md` `R<port><sol>`.
- Tests: `test_session_phase3_wiring` (drain/rinse echoes not routed),
  `test_maze_gui_import`, `test_records_git` (no-window flag).
