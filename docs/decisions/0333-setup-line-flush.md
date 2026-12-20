# ADR 0333: Flush the center R2 line from Setup, outside sessions, at its own width

- **Status:** Partly superseded by [ADR-0339](0339-reward-valve-and-readouts.md).
  **Do not use the historical command examples below.** Center R2 is `R21`,
  not `R22` (solenoid indices start at zero). The intended valve, separate
  width and interlock remain as accepted by Ravi on 2026-12-20.
- **Date:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; decisions by Ravi
- **Affects:** new `host/tmaze/ui/valves_cues_view.py` (Setup → Valves & cues);
  `experiment_control.py` (`build_solenoid_panel`, `LazyClient`, the Setup
  subtab list, the link to Rig diagnostics); `session_controller.py`
  (`start_count`); `tooltip_text.py`
- **Supersedes / Superseded by:** — (closes FW-0120; the manual-press records of
  [ADR-0257](0257-manual-pulse-file-in-the-bundle.md) and
  [ADR-0307](0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md)
  are unchanged)

## Context

Ravi primes the sucrose line before sessions and cleans it with 70% ethanol
afterwards, three 5000 ms activations each time, using Solenoid test. That
panel has one **Pulse (ms)** box for every valve. It started at 365 ms when
Experiment Control opened and was never reset, so a width left at 5000 ms
became the next in-session hand reward: on the center R2 valve, about 967 µL
of 10% sucrose instead of the standard 70 µL. The press would be recorded
with its real width, so the records stayed honest, but the risk was to the
rat's water and to the procedure. Presses are also allowed while paused and
count as water, so a flush during a pause would have been recorded as
sucrose. On 2026-12-19 a runbook warning was put in place and the fix was
deferred to the redesign's Checkpoint D (FW-0120, requirement in
[gui-design.md](../design/gui-design.md), Setup → Valves & cues).

## Decision

Ravi's decisions of 2026-12-20:

- **One action, one valve.** Priming and cleaning are the same operation;
  only the loaded vial changes. For now only the center port's R2 valve
  (`R22`) is flushed. Setup gets a **Valves & cues** subtab with one button,
  **Flush line (center R2)**, and a note: load 10% sucrose to prime, 70%
  ethanol to clean.
- **Its own width.** A Width (ms) box, default 5000, clamped to 1–5000. It
  never reads or writes the Solenoid test width.
- **One activation per press.** No sequences or repeats. The status reads
  `R22 commanded for N ms at HH:MM:SS. Check that liquid flowed.`, because an
  accepted command is not proof of flow. A refusal (for example `NOT SENT`)
  is shown as given.
- **Locked from Start to Stop.** The button is greyed and refuses while a
  session is active (Pause included) or stopping (an incomplete Stop
  included). If the session state cannot be read, it stays locked. (With
  no Session panel at all, for example if it failed to load, no session
  can run and the flush stays available.) The check runs on a 500 ms poll
  and again on the press. The note on screen says to flush with the rat out
  of the maze.
- **Same command path.** The press goes through `press_solenoid` and
  `SessionControlView.operator_press`, like Solenoid test, so validation,
  broker acknowledgement and wording are the same. Outside a recording
  nothing is recorded, as before; no new log of maintenance presses.
- **Speaker test unlocked.** The subtab includes the audio cue test
  (`build_cue_panel`), unlocked as in Rig diagnostics, which is also
  unchanged. A button opens Rig view's full Solenoid and audio cue tests
  (the diagnostics panel in the camera layout; the tool column in classic).
- **Reward width reset at Start.** Instead of a long-press confirmation, the
  Solenoid test width returns to 365 ms (`MANUAL_PULSE_MS`) at every Start.
  The session counts Starts (`start_count()`). The panel compares that count
  on its poll and again just before each press, so even a press within the
  first poll after Start uses 365 ms. A width typed after Start stays until
  the next Start.

## Alternatives considered

- **Separate Prime and Clean buttons, or a valve picker.** Rejected by Ravi:
  the operation is the same and only R2 needs it for now. Easy to add a
  picker later if the side ports need flushing.
- **Log maintenance presses outside sessions.** Rejected by Ravi: nothing is
  recorded outside sessions today, and no analysis needs it.
- **Lock the audio cue test during sessions.** Rejected by Ravi: he wants
  it available for checks; the runbook keeps the warning that it plays to
  the rat and its Stop can cut a task cue.
- **Confirm long reward-valve presses during a recording.** Rejected in
  favour of the reset at Start, which removes the usual cause without an
  extra dialog during a session.
- **An automatic three-flush sequence.** Rejected: the brief forbids
  automatic flushing without Ravi's agreement, and each activation should
  be watched.

## Consequences

- The routine flush no longer touches the reward width, and the reward
  width starts every session at one standard reward.
- A hand reward of another size must be typed after Start, every session.
- The Setup subtab is built before the broker client exists, so it sends
  through a small `LazyClient` that looks the client up at each send.
- Side-port lines still have to be primed from Solenoid test, whose width
  now resets at Start. Revisit if they become routine.

## Evidence / links

- Tests: `tests/test_valves_cues_view.py` (width, lock, refusals, link);
  `tests/test_session_day.py`
  `test_flush_line_only_outside_a_session_and_reward_width_resets` (real
  session: flush sent and not recorded, refused while recording and paused,
  Solenoid width back to 365 ms before the first press).
- [FW-0120](../future-work.md) (Completed table), [ADR-0330](0330-camera-led-rig-view.md)
  (Rig diagnostics panel), runbook steps 3.3, 6.5 and 9.
