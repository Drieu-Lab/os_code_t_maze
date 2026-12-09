# ADR 0262: The session-cap clock belongs to the run, and Start waits for a re-arm

- **Status:** Accepted
- **Date:** 2026-12-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py` (`_process_frame` cap check
  and within-poll re-arm, `_publish_status` countdown, `_session_elapsed_s`,
  new `_clear_cap_anchor` / `_take_cap_anchor` / `_anchor_cap_for_new_run` /
  `rearm_pending`, `set_session_context`, `disarm`, `_arm_session`; the
  snapshot field `cap_t0` is removed), `host/tmaze/core/session/session_start.py`
  (`rearm_pending_refusal`), `host/tmaze/ui/session_controller.py`
  (`_start_session`, `_restart_water_block`), `host/tmaze/ui/experiment_control.py`
  (`ask_restart_fresh_cap`, `restart_phase3`), `host/tmaze/core/session/session_summary.py`
  (schema 10 -> 11: `restart_water`), `docs/operator-runbook.md`,
  `docs/records-schema.md`
- **Supersedes / Superseded by:** refines [ADR-0198](0198-cap-anchor-survives-recording-restart.md)
  (point 3: what a Restart does to the budget) and extends
  [ADR-0190](0190-phase3-session-cap.md), [ADR-0210](0210-operator-rearm-vs-gate-flicker.md)
  and [ADR-0261](0261-start-refuses-a-rat-phase3-was-not-armed-for.md); work package WP-4M1

## Context

The Phase 3 session cap (ADR-0190) stops cueing a rat after `max_trials`
normal trials or `max_minutes` since Session Start, whichever comes first. A
hit silences the task (no cue, no scoring) until a fresh arm or the next Start.
ADR-0198 anchors the clock once per arm at the first Start, so a stop->restart
of the recording keeps one budget.

43 Phase 3 sessions recorded before this change (42 up to 2026-12-07, one more
on 2026-12-08) carry a false note "session cap reached (NN:00 min): 0 normal
trials". Every one is a rat run after another rat. Four faults, all reproduced
by tests before the fix:

1. **A stale copy of the clock.** The cap check read the clock's start from the
   snapshot (the copy of the settings the Tk poll hands the actuation thread,
   up to 100 ms old). On the frame of a re-arm, `_arm_session` cleared the
   run's own clock, but the same frame's snapshot still held the previous rat's
   Start. If that Start was more than `max_minutes` ago the cap fired with 0
   trials and silenced the new rat until its Start.
2. **Start before the first run begins.** With Arm ticked but tracking off,
   Start anchored the budget, then the run that began when tracking came on
   cleared it: that session ran with no limit at all.
3. **A re-arm that has not begun.** Re-ticking Arm while tracking is off does
   not start a fresh run until the gate opens. A Start meanwhile (allowed for
   the same rat by ADR-0261) re-pointed the old run at the new session, and the
   gate opening resumed it (ADR-0210): the old trial order, its trials copied
   into the new file, its cap anchor and, if it had hit the cap, its silence for
   the whole new session.
4. **Untick and re-tick inside one poll.** The actuation thread never saw the
   gate close, so no re-arm happened at all, with the same effect as 3.

A fifth gap sat in the same code: the **Restart** button during a recording
cleared the anchor, and only the next Start took it again, so the rest of that
recording was uncapped.

The cap fields were also written from two threads: the Tk thread at Start
(`set_session_context`, `disarm`) and the actuation thread at arm.

## Decision

- **One clock, read where it lives.** The cap check, its countdown and
  `_session_elapsed_s` read the run's own `_cap_t0`. The snapshot field
  `cap_t0` is removed so nothing can read a stale copy.
- **One writer.** The cap fields are written only on the actuation thread. The
  Start anchor is taken by the `rebind` command (`_take_cap_anchor`, same
  anchor-once rule as ADR-0198); `disarm()` enqueues a `cap_clear` command.
- **A fresh run's budget** (`_anchor_cap_for_new_run`, called by
  `_arm_session`):
  - not recording: no anchor; the next Start takes it, as before;
  - recording, and the run began after Start (tracking came on late): the clock
    runs from this recording's Start and trials count from this run's first;
  - recording, and the operator pressed **Restart**: the operator chooses
    (owner, 2026-12-09). If the session limit is on, a second pop-up asks
    whether to keep counting the current limit (the default button: same clock
    from Start, same trials so far) or start a fresh limit, trials and minutes,
    from the moment of the Restart; Cancel does not restart. The choice travels
    as the `restart_keep_cap` or `restart` command. Outside a recording, or
    with the limit off, there is no question and a Restart behaves as before.
    In code, `restart_session()` without an argument keeps counting, so a
    future caller cannot add water by accident.
- **A lost `rebind` still caps.** The actuation queue drops items when it is
  full. If a recording's limit has no anchor on a frame, that frame takes it
  from the snapshot's Session Start (the same moment `rebind` would have used),
  so a dropped `rebind` cannot leave the recording uncapped.
- **Water counts the whole recording** (owner, 2026-12-09). The runs a Restart
  ended during a recording keep their water (`_earlier_runs`: volume and pulse
  count, tagged with the session id; forgotten at the next Start or Stop and
  at any arm that is not a Restart). The cap note's "earned" figure, the water
  target (earned, % of target, supplement) and the summary's
  `estimated_water.ul` / `.pulses` all add it, whichever limit choice was made;
  the summary lists it under `estimated_water.earlier_runs` (schema 11) and
  the registry's `task_reward_ml` follows. The summary's cued-task block still
  covers the last run only (FW-0102).
- **A re-arm always happens.** When the gate stays open but the untick count
  moved since the run was armed (both clicks inside one poll), the actuation
  thread treats it as the operator's re-arm when not recording, and as a resume
  (ADR-0210) when recording.
- **Start waits for a pending re-arm** (owner, option "3a", 2026-12-08): while
  Arm has been re-ticked but the fresh run has not begun
  (`Phase3ControlView.rearm_pending()`), Session Start refuses with "Phase 3
  re-arm not applied yet", pointing at the Phase 3 status line for what is
  missing (usually tracking, or Free Roam). The check runs before the
  ADR-0261 rat check, so an operator who already re-armed is told the right
  thing. Rules Shaping is not checked.
- **Unchanged:** the limit still starts at Session Start, never at the Arm tick;
  trials run between arm and Start still do not count; a recording restart for
  the same rat without a re-arm keeps one budget (ADR-0198); an untick during a
  recording still resumes the same run with its clock (ADR-0210); a hit still
  survives Stop (ADR-0190).

## Alternatives considered

- **Clear the anchor on the operator's untick (Tk side).** Fixes fault 1 at the
  source but breaks ADR-0210 (an untick during a recording must keep the clock)
  and keeps two writers.
- **Option "3b": fix only the cap and let Start continue the old run.** The
  recording would still take over the previous run's trial order and trials;
  rejected by the owner.
- **Re-arm at Start.** Rejected for the same reason as in ADR-0261: arming is a
  deliberate operator step, and the gate may be closed (the DAC is not ours).
- **Restart keeps the Start clock and only re-counts trials.** Offered; the
  owner first chose a fresh budget in both trials and minutes.
- **Restart always gives a fresh budget** (the first version of this change).
  The review pointed out that it can double the water a rat earns in one
  recording (about 8.4 to 16.8 mL at 120 trials of 70 uL); the owner then asked
  for the pop-up so the operator decides each time. "Keep counting" is the
  default button because it is the choice that cannot over-water.
- **Water over the same span as the cap note's trial count** (earlier runs
  only after "keep counting"), or **in the cap note only**. Offered; the owner
  chose the whole recording's water in the note and the summary, because the
  supplement figure is what the operator acts on.
- **Re-anchor a late-starting run at the earliest Start of the arm** (rather
  than the current recording's Start). Only differs if a recording was stopped
  and started again before tracking first came on; the current recording's
  Start avoids any chance of picking up a previous run's clock.

## Consequences

- No more false "0 normal trials" cap note after a re-arm, and no silent
  session inherited from the previous run.
- A first run whose Start came before tracking is capped like any other.
- After a Restart the cap note, the water target and the summary's water
  report all the task water of the recording, so the home-cage supplement is
  no longer over-stated. Before, they counted only the run since the last
  Restart. A bundle with a Restart still gets false reward-count errors from
  the bundle checker, as before this change (FW-0102).
- A Restart during a recording asks one more question when the limit is on.
  "Keep counting" carries the clock and trial count over, and a limit already
  reached stays reached. "Fresh limit" gives the rat a new 120-trial /
  60-minute budget from that moment, so the rat can run more than one budget
  in that recording; the cap-reached note and the summary then report the
  counts since the Restart.
- A Start clicked between a re-tick and the fresh run (tracking off, or within
  a frame) is refused; the runbook says to turn tracking on and press Start
  again.
- One file format change: the summary goes to schema 11 (`earlier_runs`, and
  the water figures above). `cap_t0` was never written to a bundle.

## Evidence / links

- Re-count (read-only, 2026-12-08): 35 sessions on `Z:\Ravi\phase3_recordings`
  (two of them, 2026-09-23 and 09-24, with the older "0 trials" wording) and 8
  in the local recordings folder (`601_20261118_140057` twice; the newest
  `600_20261208_153701`).
- Tests: `host/tests/test_session_phase3_wiring.py` (re-armed next rat keeps no
  clock; next rat without a re-arm leaves the cap alone; Start before tracking
  still caps; same rat re-armed with tracking off is refused, then runs fresh;
  within-poll re-arm; within-poll during a recording resumes; recording restart
  keeps the clock; untick during a recording keeps the clock; Restart starts a
  fresh budget or keeps counting, and asks only while recording with the limit
  on; normal arm-then-Start anchors as before; a dropped rebind still caps;
  the cap note, water target and summary count the water before a Restart,
  and the next recording does not inherit it),
  `host/tests/test_session_start.py` (`TestRearmPending`),
  `host/tests/test_session_summary.py` (`earlier_runs`),
  `host/tests/test_experiment_control_shutdown.py` (`RestartLimitQuestionTest`,
  `RestartButtonTest`).
- Plan: smaller Phase 4 plan, WP-4M1; master plan row `wp-4m1-cap-fix`.
