# ADR 0301: Pause, Resume and the training limit work the same on both tasks

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** Cued Phase 3 controller, Rules Shaping tab, shaping limit, rig control bar, session summary (WP-DC07b); design §3 "Pause and Resume"
- **Supersedes / Superseded by:** Builds on ADR-0300 (the clock), ADR-0190 (Phase 3 cap) and ADR-0273 (shaping limit). Supersedes nothing.

## Context
DC07a built the pure training clock. The two tasks still used their own
timers (a start time on the shaping limit, a start time on the cap), neither
subtracted paused time, the shaping tab had no Pause, and a time limit was only
noticed when a camera frame arrived.

## Decision
1. **One clock per run on each task** (`TrainingClock`): the shaping limit and
   the Phase 3 cap both read elapsed training time from it. Paused time is not
   counted and an ended limit stays ended.
2. **Pause stops the task at once, not the recording.** It withdraws permission
   to send (the existing `paused` flag in the actuator snapshot), and the
   actuation thread drops unsent automatic credits and top-ups
   (`RulesEngine.interrupt()`; Phase 3 resets the open well visit). They are
   never replayed on Resume. Commands already sent stand. Tracking, logging and
   video continue.
3. **Resume is clean.** The first frame after Resume re-reads the rat's
   position without paying a prime, so a rat that moved during Pause cannot
   earn a reward on Resume.
4. **The limit works with no new frame.** The actuation loop calls an idle hook
   when its queue is empty. Phase 3 fires the cap there only when no cue is
   active, no return is awaited and no trial is mid-trip (an interaction in
   progress finishes first); the time is dated to the instant the limit was
   reached.
5. **Saved record.** Summary schema 15 adds an optional `training_clock` block:
   limit, `ended_by`, `limit_at_s`, `counted`, elapsed, training and paused
   seconds, time observed after the limit, and each pause with its cause
   (`operator` now; DC14 adds fault causes). Offsets are seconds from Start.
6. **Display.** The cap countdown shows ` · paused m:ss` when paused time is
   above zero. The rig Pause button controls the Rules tab when it is
   recording, else Phase 3.

## Alternatives considered
- **Pause only the Phase 3 cap.** Rejected: both tasks must behave the same.
- **Replay unsent rewards on Resume.** Rejected: welfare and accounting risk.
- **Check the limit only on frames.** Rejected: a lost camera would never end
  training.

## Consequences
Retry and "interrupted by Pause" labels on attempts (DC08a/b), manual reward
permission (DC09) and automatic fault pauses (DC14) are separate. The
frame path follows the clock's latched expiry, not a re-comparison of its frozen
time (a rounding miss found in review). Known limit: if Stop ends a trial that
was in flight after the time limit, `training_clock.ended_by` records the limit
but `session_cap.reached` can be empty; the clock block is the record of when
the limit was reached (to settle with DC08b's attempt labels). Older
bundles have no `training_clock` block; readers must treat it as optional.

## Evidence / links
- [System design §3](../system-design.md).
- `host/tests/test_training_clock.py`, `test_shaping_limit.py`,
  `test_rules_engine.py`, `test_session_rules_wiring.py`,
  `test_session_phase3_wiring.py`.
