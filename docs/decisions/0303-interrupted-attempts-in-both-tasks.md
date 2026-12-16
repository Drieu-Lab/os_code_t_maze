# ADR 0303: Pause and Stop label the attempt they interrupt; a paused trial is re-run as a new attempt

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/ui/phase3_controller.py` (`_interrupt_attempts`, `_label_open_attempts`, `_close_run_at_stop`, re-run at the departure edge, `_cap_record`), `host/tmaze/core/phase3/phase3_log.py` (`open_stage`, `open_collection`, `interrupted_before_choice`, `EDIT_PAUSE`), `host/tmaze/core/phase3/phase3_task.py` (`move_on_after_interrupted_return`), `host/tmaze/core/rules_engine.py` and `host/tmaze/ui/rules_view.py` (`interrupted` event), `host/tmaze/core/session/session_notes.py` (`auto:pause_retry`), `host/tmaze/core/phase3/bundle_format.py` (column text); design "Interrupted trial attempts" (WP-DC08b)
- **Supersedes / Superseded by:** Builds on ADR-0302 (the labels), ADR-0301 (Pause drops unsent rewards), ADR-0119 (attempts are kept). Supersedes nothing.

## Context
ADR-0302 added the columns that say how an attempt ended, but nothing wrote
them. A Pause before a choice left the trial row with its old start and cue
times, and the resumed trip merged into the same row, so one "attempt" spanned
the pause. A Pause after a choice left the task waiting for a return lap that
might never come. Shaping dropped an unspent credit or the rest of a visit
silently. And when Stop ended a trial in flight after the time limit, the
summary's `training_clock.ended_by` said `time` while `session_cap.reached` was
empty (DC07B-LIMIT-REASON).

## Decision
1. **Pause labels what was open** (actuation thread, when it handles the Pause):
   - an attempt that departed but has no scored choice: `interrupted`,
     stage `before_choice`, cause `operator`;
   - a scored choice whose return was not seen: stage `return`. The score and
     reward stay, `trial_end_iso` stays blank, and the task moves on to the next
     trial without waiting for a return lap;
   - a reward sent with no first lick yet on the latest rewarded trial: stage
     `collection`, on that trial's row (it is a label, not proof the rat did not
     drink). A trial with both return and collection open takes `return`.
   The trip state is forgotten, so the retry needs a fresh hub-to-stem departure.
2. **Re-run.** On the first fresh departure after Resume, an attempt interrupted
   `before_choice` is archived (kept, labelled) and the same planned trial starts
   a new attempt with `edit` = `pause` and an `auto:pause_retry` note. An
   unscored uncued trip is handled the same way. There is no re-run once the
   limit has fired (the frozen branch never reaches the departure edge) or after
   Stop, so an interrupted final trial is never retried.
3. **Stop** labels only an attempt still in progress, cause `stop`, at the Stop
   decision time, after the worker has released the log. The first label wins,
   so a Pause that the worker had not yet handled keeps its own cause and time.
   Nothing is written when nothing is open.
4. **Limit reason.** If the training clock had expired at Stop and no limit
   record exists, Stop fills `session_cap.reached` from the clock's latched
   reason, so both records agree. Stop before expiry records no limit.
5. **Shaping.** `RulesEngine.interrupt()` returns `interrupted` events, written
   once each to the rules CSV, naming what the Pause dropped (`credit`, `visit`,
   `topups_used`, `topups_dropped`). Nothing is paid or replayed differently.
   What advances shaping's count stays with DC10a/b.
6. **No format bump.** Only the `edit` value `pause` and the new rule event are
   new; the trial CSV stays proto 14 and `FORMAT_VERSION` 9.

7. **Corrections from review DC-B-1215-01** (same change, owner decision):
   - *Limit at the departure edge.* If the clock has expired when the rat leaves
     the hub to re-run an interrupted attempt, training ends there (limit
     recorded, no re-run). A Pause also releases an unscored trip's "trial in
     flight" hold, so the limit can fire at the next hub boundary.
   - *Cue off at Pause.* The idle tick handles a pending Pause: it sends
     `CUE_OFF`, stamps `choice_cue_off_iso`, labels the attempt, and retries an
     owed `CUE_OFF`. Stop labels a Pause the worker never reached, in both tasks.
   - *Fresh frames only after Resume.* A frame captured before the Resume, and a
     lick the host received before it, count for nothing after it (no loop
     credit, no top-up).
   - *Shaping keeps its history across Pause.* Same-side counters are not reset
     by the gate reopening; the excursion is closed so movement during the
     Pause earns nothing. The `interrupted` event also covers a free first
     reward visit (`source: first_reward`), and a prime still awaiting arrival.
   - *Send time.* A lick received before the reward command was actually written
     to the socket (`sent_wall`, stamped by `RigClient`) is not its collection
     and pays no top-up; a late cue echo binds to the attempt that sent the cue;
     a late pre-Pause lick clears the `collection` label.
   - *Second-round corrections (DC08b).* (1) Resume calls `begin_actuation()`,
     so a DLC point held from before the Pause cannot count as a fresh
     observation, and a frame admitted before Resume is dropped again at
     dequeue. (2) Shaping compares a lick's receipt time (`recv_mono`) with the
     reward's send time (`sent_mono`, from `RigClient.last_write_mono`) and
     ignores a lick received first. (3) A fresh departure that begins an
     attempt (first start or pause re-run) judges the training clock first, so a
     limit that expired between trials, after an interrupted return or between
     hub and stem ends training. (4) Cue and reward echoes are matched first-in,
     first-out to the cues owed, keyed by (trial, attempt); the firmware has no
     command ids, so a lost echo is a documented limit. A retried CUE_OFF
     stamps the attempt whose cue sounded. (5) A collection lick belongs to the
     latest reward sent before it was received, so a lick received before a
     Pause but delivered after it is kept; the Stop label covers every
     outstanding collection, including one behind an incorrect trial. (6) A
     second Pause keeps the first Pause time; shaping keeps the first fresh
     Resume frame. (7) The audit rejects a lick earlier than its reward by any
     amount, and the dictionary says to keep superseded rows when counting water.
   - *Third-round corrections (DC08b).* (1) A proximity rule keeps its Resume
     baseline until the tracker has CONFIRMED a position, so a rat parked in
     the zone while tracking reacquires (ACQUIRING frames) earns no prime; only
     a real exit and re-entry does. (2) If no item reached the shaping worker
     during the Pause, the first fresh frame after Resume applies the pending
     interruption and is then processed, not discarded. (3) Cue and prime echoes
     are no longer pruned when the next trial's command is sent: all owed
     commands stay, oldest first, and an echo takes the oldest one sent at or
     before its RECEIPT time, so handling the echoes of several trials late
     gives the same cells as handling them at once. An owed command more than
     2 s older than a newer one that an echo now matches is taken as lost and its
     cells stay blank. A manual pulse echoed before a prime's is still a
     documented limit.
   - *Checkpoint correction (DC08b).* A later reward closes an earlier one:
     only the newest reward can still be open for collection, so Stop and Pause
     label at most that one, and a lick is never searched for past the newest
     reward sent before it. This replaces "every outstanding collection,
     including one behind an incorrect trial" in (5) of the second round. See
     [ADR-0305](0305-remove-the-phase3-repeat-button.md).
   - *UNCUED* shows as a muted "NO CUE" in the ribbon, never a red wrong choice.

## Alternatives considered
- **Archive at Pause instead of at the next departure.** Rejected by the owner:
  an attempt only becomes a new one when the rat actually starts again.
- **Wait for a return lap after a scored choice.** Rejected by the owner and the
  design: keep the result and continue.
- **Change when shaping pays or counts.** Out of scope; evidence only.

## Consequences
Trial files from a paused session now hold a labelled, unscored attempt followed
by a `pause` attempt of the same trial; analysis must drop `superseded == 1` as
before and never count an interrupted unscored attempt as a choice. A normal
session whose last rewarded trial was never licked now shows that trial labelled
`collection` / `stop`.

## Evidence / links
- [System design "Interrupted trial attempts"](../system-design.md).
- `host/tests/test_session_day.py` (pause before choice, after choice, during
  collection; Stop in flight; Stop while paused; limit reason before and after
  expiry; no re-run after expiry), `test_rules_engine.py`,
  `test_session_rules_wiring.py`.
