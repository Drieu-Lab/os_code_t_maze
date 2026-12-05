# ADR 0239: Label excursions by the task's decision, ask for the weight before t0, and shut the rig down in a safe order

- **Status:** Accepted
- **Date:** 2026-12-04
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/phase3/excursion_log.py` (header `proto` 1 -> 2,
  new `uncued` outcome, `classify()`), `host/tmaze/ui/phase3_controller.py`
  (`_append_excursion`, `_rebind_session_output`),
  `host/tmaze/ui/session_controller.py` (`_start_session`, pre-session weight,
  `is_active` / `stop_active_session`), `host/tmaze/ui/experiment_control.py`
  (mode bar, `shutdown_rig`, `on_close` / `quit_rig`),
  `host/tmaze/ui/tooltip_text.py`; tests in `host/tests/`
  (`test_excursion_log`, `test_phase3_traces`, `test_session_phase3_wiring`,
  `test_experiment_control_shutdown`)
- **Supersedes / Superseded by:** — (refines ADR-0109's row labels and
  ADR-0077's Start-time weight prompt)

## Context

The handover review (`[A-06]`, `[A-07]`, `[A-11]`, `[B-17]`) found five
problems in the same Start / run / quit path:

1. **Excursion rows contradicted the trial table.** `phase3_<id>_excursions.csv`
   (ADR-0109) labelled every trip that touched the stem `up-stem / scored` with a
   trial number. Since ADR-0168/0169/0171 a trial needs the stricter `trial_trip`
   credential *and* a cue, so divider hops, backwards laps, a second commit before
   the return lap and uncued trips were "scored" in this file but not in
   `phase3_<id>.csv`.
2. **The excursion file lost its time anchor.** In the normal arm-then-Start
   order (ADR-0060) the trial CSV is re-bound and given `session_t0` (ADR-0124),
   but the excursion log only got the new path and id.
3. **The weight prompt skewed `t0`.** With no weight in today's daily-log row,
   Start minted the session id, started the session clock, created the folders
   and stamped the manifest `t0`, and only then showed the blocking weight box.
   Every second spent typing put `t0` ahead of the video and serial log.
4. **Mode buttons broke the firmware clock.** "Full task" hands control to the
   deprecated firmware task (`firmware/PROTOCOL.md`), and any `MODE` switch
   restarts the Due's session clock without a logged reset (FW-0068).
5. **Quitting left a tone on.** Closing the window called `client.stop()` (the
   broker link) *before* the module closers, and Quit rig killed the broker
   before that, so the `CUE_OFF` sent by `Phase3ControlView.close()` never left
   the PC. Separately, an active session was only stopped by the Session panel's
   own closer, which runs last, after the camera had already finalized its file.

## Decision

- **Excursion rows follow the task's decision.** `_append_excursion` receives
  the tick's `Phase3Decision.outcome`; the pure `excursion_log.classify()` maps
  it with the route to `(type, outcome, linked_trial)`:
  `CORRECT`/`INCORRECT` -> `scored` + trial; `UNCUED` -> the new `uncued`
  outcome + the trial that re-runs; anything else -> `denied`, no trial. `type`
  is still the route (`up-stem` / `non-stem`), except that a trial outcome is
  always `up-stem` (a trial is a hub departure up the stem). The header's
  `proto` goes 1 -> 2 (`EXCURSION_PROTO`) so a reader can tell the old,
  mislabelled files apart. The live Metrics crediting (ADR-0236/0237) keys on
  `type` + `linked_trial` and is unaffected.
- **The rebind stamps `session_t0` on the excursion log** in both branches of
  `_rebind_session_output` (path changed, or already right).
- **The weight comes first.** `_collect_pre_session_state` runs the daily-log
  lookup and any weight prompt *before* the session id, clock, folders and `t0`
  exist. A blank/Cancel answer asks "Start the session without a weight?": Yes
  starts with a `manual` animal state (the old Cancel behaviour); No returns
  `ABORT_START` and Start returns with nothing created. An injected `ask_weight`
  may return `ABORT_START`; `None` still means "start without a weight".
- **Full task button removed; Free Roam locked during a session.** The mode bar
  refuses `MODE,FREE` while `SessionControlView.is_active()` and greys the
  button out (polled every `MODE_LOCK_POLL_MS` = 500 ms, so the Session panel
  needs no extra wiring). The firmware half (log the switch, remove
  `MODE,FULL`) stays with Reflash A2 (WP-3A2).
- **One shutdown order, `shutdown_rig()`,** used by both window-close and Quit
  rig: (1) stop an active session (`stop_active_session`), (2) module closers
  (`CUE_OFF` / `CUE,BEAM`, camera finalize), (3) `client.stop()`, (4) Quit rig
  only: `taskkill` the other rig processes. A failing step is printed to stderr
  and the next one still runs. `RigClient.send` is a synchronous `sendall`, so
  step 2's commands are on the wire before step 3. The quit dialog no longer
  lists the retired session logger.

## Alternatives considered

- **Derive excursion labels from `trial_trip` instead of the decision.** Rejected:
  it still mislabels uncued trips and second commits; the decision is the one
  thing the trial table records.
- **New excursion columns instead of a new outcome token.** Rejected: the column
  set is read by the Metrics replay (`parse_csv`); a new token in an existing
  column round-trips unchanged.
- **Cancel always aborts Start** (or always skips, as before). Rejected by the
  operator: a session must be startable without a weight, but declining must be
  possible without leaving a half-made bundle.
- **Session panel callback to grey out Free Roam.** Rejected for now: more
  wiring in `session_controller.py` for a cosmetic state; the click-time refusal
  is the real guard.
- **Reorder only `quit_rig`.** Rejected: `on_close` itself disconnected first, so
  the `CUE_OFF` would still have been lost.

## Consequences

- Excursion files written from now on agree with the trial CSV; `proto=1` files
  keep their old meaning (every stem-touching trip "scored") and must be read
  with that in mind.
- `t0` is stamped after the operator answers the weight prompt, so the
  `video:starts_late` gap no longer includes typing time.
- Free Roam cannot be pressed mid-session; switching modes requires Stop first.
- Quitting during a session now writes the summary and end anchor while the
  camera and Phase 3 are still running, the same as pressing Stop.
- Live Metrics crediting: a stem trip the task did not score no longer ends a
  non-stem gap, so a non-stem trip made just before such a trip is credited to
  the next real trial instead of the previous one.
- `format.json` (`bundle_format.FORMAT_VERSION` 7) does not describe the
  excursion file, so it is not bumped; the file carries its own `proto`.
  Documenting `proto=2` / `uncued` belongs to the bundle data dictionary
  (WP-1F-b) and the complete `format.json` (WP-3C4).
- `shutdown_rig()` and the real `Phase3ControlView.close()` are tested headless,
  but the `on_close` / `quit_rig` closures inside `experiment_control.main()`
  are not. Check at the Gate 1a dry run (animal `000`): press Quit rig while a
  cue is playing and confirm the tone stops.

## Evidence / links

- Review: `C:\Users\Celine\Documents\tmaze_handover_review\review_master.md`
  items 7 (`[A-06]`), 8 (`[A-07]`), 16 (`[A-11, B-17]`), 31 (`[A-21]`).
- Handover plan package WP-1B.
- Related: ADR-0060 (arm before Start), ADR-0077 (animal state), ADR-0109
  (excursion log), ADR-0124 (session anchor), ADR-0171 (uncued trips),
  ADR-0236 (excursions in the snapshot), FW-0068 (firmware MODE switch).
