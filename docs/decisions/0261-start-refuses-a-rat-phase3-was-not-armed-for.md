# ADR 0261: Session Start refuses a rat that Phase 3 was not armed for

- **Status:** Accepted
- **Date:** 2026-12-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/session_start.py`
  (`animal_mismatch_refusal`), `host/tmaze/core/phase3/phase3_log.py`
  (`Phase3StateSnapshot.animal`), `host/tmaze/ui/phase3_controller.py`
  (`armed_animal`), `host/tmaze/ui/session_controller.py` (`_start_session`),
  `docs/operator-runbook.md`
- **Supersedes / Superseded by:** — (extends [ADR-0060](0060-session-button-owns-phase3-session.md)
  and [ADR-0248](0248-reload-roster-and-calibration-at-arm.md); work package WP-2C)

## Context

Phase 3 must be armed before Session Start (ADR-0060), and Stop leaves it
armed so the task keeps running. The rat's cue side (ADR-0186), reward width
(ADR-0191) and the trial file's `animal=` are fixed when a run arms - when the
gate opens after the "Arm Phase 3" tick (`_arm_session`). The gate is the set
of conditions that let an armed task run: Arm ticked, Free Roam, tracking on,
a valid zone map.

At Start, `_rebind_session_output` (ADR-0066) re-points the existing run at the
new session, **whether the gate is open or closed**: it copies the new session
id into the run. A gate that opens afterwards then sees matching session ids
and resumes that run as a mid-session flicker (`_is_session_reopen`,
ADR-0120). So Start always takes over the existing run, if there is one.

An operator who types the next rat's id and presses Start without re-arming
therefore runs the next rat on the previous rat's trial plan, cue side, reward
and session-limit clock, and the trial file still names the previous rat. That
includes the case where tracking is off at Start (a recorded habit between
rats). Start checked that Phase 3 is armed, that the firmware is in Free Roam
and that `animals.json` / `reward_calibration.csv` did not change since arming
(ADR-0248), but not which rat the run belongs to. Cohort 1 hid the cue and
reward part because all three rats share the same side and 70 uL; per-rat
cued presets (WP-4M5b, applied at arm) would not.

## Decision

- **"Armed for"** is the animal of the run Start would take over: the `animal`
  the published Phase 3 snapshot carries (new field
  `Phase3StateSnapshot.animal`, read through `Phase3ControlView.armed_animal()`)
  whenever Arm is ticked and a run exists, **open gate or not**. None when Arm
  is unticked (Start refuses that anyway, ADR-0060) or no run exists yet; the
  first run then arms for the rat in the box when the gate opens.
- **Start refuses** (owner, 2026-12-08) in Phase 3 Cued mode when the rat in
  the Animal ID box differs from it: "Phase 3 was armed for X; re-arm for Y".
  There is no "start anyway": a yes would save Y's session with X's settings.
  The message also says the re-arm only takes effect while tracking is on and
  the rig is in Free Roam. The check runs after the ADR-0248 check, before the
  weight prompt and before anything exists on disk.
- **Comparison** uses the Animal ID box only (the one source Phase 3 arms from,
  not the id learned from the serial stream) and the roster: each side is the
  canonical id when `animals.json` knows it (so "Rat 600" is 600), else the
  file-name slug (`protocol.sanitize_animal_id`).
- **A run armed with a blank box** (its trial file says `unknown`) counts as a
  different rat from any typed id (owner): its cue side and reward were
  resolved with no rat.
- **Rules Shaping is never checked** (it does not use Phase 3). **A Bench /
  Test Run is checked** like any session (owner).
- The trial and excursion headers are **not** rewritten at Start: they keep
  naming the rat the run was armed for, so a session that ever ran on another
  rat's run (a caller without this check) still shows it.

## Alternatives considered

- **Ask "start anyway?"** — rejected by the owner: the session would run on the
  previous rat's cue side and reward.
- **Re-arm automatically at Start** — rejected: ADR-0060 keeps arming as a
  deliberate operator step, and a re-arm restarts the planned trials.
- **Remember the box at the moment Arm is ticked** — rejected: the run arms when
  the gate opens, so the tick-time id can differ from the id the run used; and
  a gate reopen between rats (no session) re-arms under the new id without a
  tick.
- **Check only while the gate is open** (the first version in this package) —
  rejected after review: with tracking off at Start the old run is still taken
  over and resumed when tracking returns, so the guard was bypassed.
- **Make `_is_session_reopen` treat a different rat as a new run** — rejected:
  the Animal ID box is not locked during a recording, so correcting it
  mid-session and then a tracking flicker would re-arm a fresh run into the same
  file name and overwrite the session's trials.
- **Rewrite the headers' `animal=` to the session's rat at Start** — tried in
  this package, dropped after review: the rest of the header (cue-side source,
  reward pulse, daily water) still describes the arming rat, so the name would
  hide a mix-up instead of showing it.

## Consequences

- The runbook's "Next rat" step (re-arm Phase 3 for every rat) is now enforced,
  with tracking on or off.
- A re-arm done with tracking off or outside Free Roam does not take effect
  until the gate opens (pre-existing behaviour); Start refuses until then,
  which is right, since Start would otherwise resume the old run.
- The snapshot is published every 100 ms poll, so a Start clicked within about
  a tenth of a second of a re-arm can still see the old run and refuse; the
  message says to wait a moment and press Start again. This errs on the safe side.
- A same-rat restart (Stop, Start again for the same rat, ADR-0198) is not
  affected; an alias of the same rat is not either.
- If the box is blank and the id was learned from the serial stream, Start
  refuses a run armed for another rat until the id is typed in the box (rare).
- Nothing in `phase3.json`, the trial-file format or the bundle changes.

## Evidence / links

- Tests: `host/tests/test_session_start.py` (`TestAnimalMismatch`),
  `host/tests/test_session_phase3_wiring.py` (next rat refused with tracking on
  and off; re-arm with tracking off lands only once tracking is on; a fresh run
  after a re-arm; a first arm after Start is for the box's rat; same-rat
  restart; blank box at arming refused), `host/tests/test_session_rules_wiring.py`
  (a Rules Start never asks).
- Review: the WP-2C `/review-wp` chat (2026-12-08) found the tracking-off gap
  and the header rewrite hiding it.
- Plan: master plan row WP-2C (`wp-2c-start-guard`).
