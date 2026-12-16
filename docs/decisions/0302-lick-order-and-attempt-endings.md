# ADR 0302: A lick before the reward is not its collection; the trial file records how an attempt ended

- **Status:** Accepted
- **Date:** 2026-12-15
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Affects:** `host/tmaze/core/phase3/phase3_log.py` (`lick`, `lick_precedes_reward`, `attempt_interrupted`, trial CSV proto 13 -> 14), `host/tmaze/ui/phase3_controller.py` (`_process_lick`), `host/tmaze/core/session/bundle_audit.py` (lick order and interruption checks), `host/tmaze/core/phase3/bundle_format.py` (column text), `host/tmaze/core/phase3/phase3_log_reader.py` (unchanged; reads the new fields), the golden bundle fixture and the no-preset golden; design §3 and "Interrupted trial attempts" (WP-DC08a)
- **Supersedes / Superseded by:** Builds on ADR-0047 (lick attribution), ADR-0119 (append-only attempts) and ADR-0287 (receipts survive Stop). Supersedes nothing.

## Context
Review A found a wrong measurement (register entry DC02-LICK-ORDER). A Phase 3
center lick at 500 ms, a reward at 3000 ms and a lick at 5000 ms should record
the collection at 5000. When the serial callbacks reach the task late (the
Tk thread delivers them in a batch, for example at Stop) the reward has already
fired, so the trial's "waiting for its collection lick" pointer is set and the
500 ms lick is attached to it. The same late lick was also passed to the reward
dispenser, so it could pay a top-up. The audit did not notice because it only
checked that each lick stamp exists in the serial capture.

Separately, nothing in the trial file said how an attempt *ended*. The design
("Interrupted trial attempts") needs time, stage and cause recorded apart from
the choice, the return and the collection, so an interrupted trial can be fully
documented without being mistaken for an incorrect one.

## Decision
1. **Order rule.** A lick whose host receipt time (`lick_time_iso`, the stamp
   taken by the reader thread, also written to the serial capture) is earlier
   than the pending trial's `reward_cmd_iso` is not that reward's collection.
   `Phase3Log.lick` ignores it and keeps waiting, so a genuine later lick still
   counts and no later lick leaves the cell blank. Equal times count. Times that
   cannot be ordered (blank, unreadable, or without a UTC offset) are kept, not
   discarded, and left for the audit.
2. **No top-up either.** `Phase3Controller._process_lick` drops such a lick
   before the dispenser, so a stale lick pays nothing (owner decision,
   2026-12-15). Normal-order licks are unchanged.
3. **Trial file proto 14.** Four trailing columns: `ended_by` (`interrupted`,
   `completed` or blank), `interrupt_iso` (host decision time),
   `interrupt_stage` (`before_choice`, `return`, `collection`) and
   `interrupt_cause` (`operator`, `fault`, `stop`). They are blank in older files
   and until DC08b's controllers call `Phase3Log.attempt_interrupted`; they
   change no choice, return or collection cell, the first interruption wins,
   and a Repeat/Back archives them with the attempt. Pause intervals stay in
   the summary's `training_clock` block (ADR-0301), not repeated per row.
4. **Audit.** `trials:lick_order` (error) for a lick before its reward, on any
   attempt; and the checks on the new columns: values known, interrupt time
   readable and not before the trial start, stage consistent with whether a
   choice was scored, interrupted-without-end cells, and an interruption time
   used as the trial end of an unfinished return (Stop is never a return).
5. **Header.** The trial header note says `lick_time_iso` is a receipt time and
   the other `*_iso` columns are decision times.
6. **`FORMAT_VERSION` stays 9.** Like ADR-0165 and ADR-0166 this changes only the
   trial CSV `proto` (the analysis repo refuses a newer bundle format, and a new
   trailing column breaks none of its readers). The analysis mirror's data
   dictionary and golden copy need the new columns in a separate step.

## Alternatives considered
- **Compare firmware clocks (`lick_fw_ms` vs `reward_cmd_fw_ms`).** Rejected as
  the rule: the reward echo may not have been processed when the late lick is,
  and a firmware reboot resets the clock. Host receipt time is always present.
- **Process serial receipts in time order with frames.** Rejected: a much larger
  change to the shared actuation loop for one measurement.
- **Leave top-ups unchanged.** Rejected by the owner: it could pay water for a
  lick that happened before the reward.

## Consequences
Sessions recorded by earlier code can hold a lick before its reward; the audit
now flags them (a wrong collection time only; choices and reward counts are
unaffected). DC08b wires the interruption labels into both tasks and settles
`training_clock.ended_by` against `session_cap.reached` (DC07B-LIMIT-REASON).
`lick_time_iso` is a receipt time: it can differ from the decision-time columns by
serial latency. A missing lick never proves the rat did not drink.

## Evidence / links
- [System design §3 and "Interrupted trial attempts"](../system-design.md).
- Register entry DC02-LICK-ORDER (master plan, Review follow-ups).
- `host/tests/test_session_day.py` (delayed receipt through the real controller),
  `test_phase3_log.py` (`TestLickOrder`, `TestAttemptInterruption`),
  `test_bundle_audit.py`, `test_phase3_log_reader.py`.
