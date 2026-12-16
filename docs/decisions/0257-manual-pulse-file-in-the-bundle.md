# ADR 0257: The bundle lists every Solenoid-test press made during the recording

- **Status:** Accepted
- **Date:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** new `host/tmaze/core/session/manual_pulse_log.py`,
  `host/tmaze/ui/session_controller.py` (`note_operator_pulse`, Start/Stop,
  `apply`), `host/tmaze/ui/experiment_control.py` (`fire_solenoid`,
  `build_solenoid_panel`, `on_fire`; a failing hook is reported to the error
  badge as `manual_pulse`, `host/tmaze/core/runtime_errors.py`),
  `host/tmaze/core/phase3/bundle_format.py`
  (`FORMAT_VERSION` 9, `files.manual_pulses`),
  `host/tmaze/core/session/bundle_audit.py` + `bundle_audit_inputs.py`
  (`manual` check), the golden fixture's `config/format.json`,
  `docs/bundle-data-dictionary.md`, `docs/operator-runbook.md`
- **Supersedes / Superseded by:** — (adds to ADR-0084 / 0238; their
  `manual_water` totals are unchanged). Superseded in part by ADR-0307: the
  0.5 s `SOL` match is replaced by the delivery ledger's unique match, and
  rows gain liquid, calibration and outcome columns.

## Context

The operator usually gives a few reward pulses by hand at the start of a
session, from Experiment Control's Solenoid-test panel. Since ADR-0084 / 0238
the panel reports each reward-spout press to the session, which adds it to
the summary's `manual_water` (pulse count and calibrated volume) and writes an
`auto:manual_reward` note. That is what the Records Manager shows.

What the bundle did not hold was the press itself: which valve, what pulse
width, when it was sent, and when the firmware opened the valve. The serial
capture has every `SOL` echo, but a hand-given reward echoes exactly like a
task reward, so a reader can't tell which pulses were the operator's. Drain and
rinse presses were in no file except the raw capture.

During the WP-3B5 work (ADR-0256) the owner asked for a file in the bundle
that records the manual pulses with their parameters and times.

## Decision

1. **A new bundle file, `task/manual_pulses_<id>.csv`**, manifest stream
   `manual_pulses`. One row per Solenoid-test press that Experiment Control
   **sent** while the session was recording, every valve (R1-R3, drain,
   rinse). Columns: `press` (1-based), `host_iso` (when the command was sent),
   `port`, `sol`, `valve` (the `SOLENOID_TABLE` column name), `pulse_ms`,
   `counted` (1 = a reward-spout press, included in `manual_water`), `ul` (the
   volume for counted rows, on that port's calibration curve for the session's
   Reward liquid), `trial` (the 1-based Phase 3 trial in progress, blank if
   none) and `fw_ms` (firmware ms from the valve's `SOL` echo). A
   `# manual_pulses animal=... session_id=... proto=1` line and two
   `# note:` lines come first.
2. **Written at Start, header only**, so every new bundle has the file even
   when nothing was pressed, and rewritten (atomically) after each press and
   each matched echo, and once more at Stop.
3. **Scope: Experiment Control, Start to Stop only.** Presses before Start
   (including those the operator makes while setting up) are not in the file,
   just as they are not in `manual_water`. Valves fired by `maze_gui` or any
   other program are not seen.
4. **Echo matching.** A `SOL,<port>,<sol>,<dur>` echo fills `fw_ms` of the
   oldest press on the same valve that has none yet, if their widths agree and
   the echo arrived at most **0.5 s** after the press on the host clock. A task
   reward is the same `R<port>1` pulse, so a task reward on the same spout
   inside that half second could lend its time to a press. This is accepted:
   the window is short, and the operator rarely presses during a reward.
5. **Totals unchanged.** `manual_water` is still computed from the same button
   callback; the file is a second record of it.
6. **`bundle_audit` `manual` check.** The count of `counted = 1` rows must
   equal `summary.manual_water.pulses`. A bundle without the file (format < 9)
   is listed under "not checked".
7. **Format 9.** `bundle_format.FORMAT_VERSION` 8 -> 9; `format.json` gains
   `files.manual_pulses` with the column list.

## Alternatives considered

- **Also log presses before Start.** It would show the setup pulses, but they
  belong to no session's water, and the file would disagree with
  `manual_water`. Declined by the owner.
- **Log only reward-spout presses.** Simpler, but drain and rinse presses
  during a session would then stay invisible except in the raw capture.
- **Match echoes by firmware time instead of host time.** The host doesn't know
  the firmware time at the press, so there is nothing to match against.
- **Tag the command so its echo is unambiguous.** It needs a firmware protocol
  change for a rare collision.

## Consequences

- New bundles have one more small file in `task/`. Readers that list `task/`
  must not assume it holds only the trial and excursion files (two wiring tests
  were updated for this).
- An echo that arrives more than 0.5 s late, or is lost, leaves `fw_ms` blank;
  the row still records the press.
- If `manual_water` and the file ever disagree, `bundle_audit` reports it as an
  error (`manual:file_vs_summary`).

## Evidence / links

- Owner request in the WP-3B5 chat; ADR-0084, ADR-0238 (`manual_water`),
  ADR-0165 (firmware echo times), ADR-0256.
- Tests: `test_manual_pulse_log`, `test_experiment_control_solenoid`
  (`on_fire`), `test_session_phase3_wiring`
  (`test_solenoid_test_presses_go_into_the_manual_pulse_file`),
  `test_bundle_audit` (`TestManualPulses`), `test_golden_bundle`.
