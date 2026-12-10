# ADR 0268: The Rules tab shows a failed reward send, as Phase 3 does, in shared wording

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/rules_view.py` (`_dispatch_reward`,
  `_note_reward_send_failed`, `set_intervention_sink`, `set_session_context`,
  `_on_enable`, `_poll`), `host/tmaze/core/reward/reward_dispatcher.py`
  (`send_failed_note_text`, `send_failed_badge_text`, `send_fail_count_text`),
  `host/tmaze/ui/phase3_controller.py` (`_note_reward_send_failed` and the
  status line call the shared wording; text unchanged),
  `host/tmaze/core/runtime_errors.py` (`SOURCE_HELP["rules_reward_send"]`),
  `host/tmaze/ui/session_controller.py` (`_discard_interventions`, called at
  Start)
- **Supersedes / Superseded by:** — (extends
  [ADR-0238](0238-reward-send-guards-and-active-liquid.md) and
  [ADR-0255](0255-visible-runtime-errors.md) to the Rules tab; follows the
  "shared by default" rule of
  [ADR-0264](0264-guards-shared-by-the-task-tabs.md); work package WP-4G10 of
  the shared guard package)

## Context

When the PC cannot get a reward command through to the Arduino (for example
the broker link drops), the shared reward dispatcher returns "not fired,
send failed". Phase 3 then raises the red error badge
(`phase3_reward_send`), leaves an `auto:send_failed` note in the session and
adds one to a `send_fail:N` counter on its status line (ADR-0238, 0255).

The Rules tab only wrote one `suppressed` row in its rule-event file (recorded
as it was by WP-4G0's test). During shaping, a rat could miss rewards and the
operator would learn it only by reading the file afterwards. The Session panel
already attached its note queue to the Rules tab (WP-4G7, ADR-0265), but the
tab threw it away.

The Rules tab's own path for use without the shared dispatcher (test setups
only, ADR-0238) did not count a failed send, but let a send that raised an
error escape and reported nothing.

## Decision

- **The same three signals as Phase 3.** A Rules reward that did not reach the
  wire raises the badge under its own entry, `rules_reward_send` ("a Rules
  reward command did not reach the Due"). It hands the Session panel an
  `auto:send_failed` note and adds one to a `send_fail:N` counter at the end of
  the Rules status line. While a session records, the badge also adds its
  usual one `auto:rig_error` note per session (ADR-0255). The `suppressed` row
  and the water count are unchanged.
- **One wording.** The note, badge and counter texts are three plain functions
  in `reward_dispatcher.py`, called by both tabs (owner, 2026-12-10). Phase 3's
  words do not change. Each tab keeps its own badge entry, so the badge says
  which tab failed.
- **When the counter restarts.** At the same moments as the count of rewards
  given before Start (ADR-0245, 0267): an arm that succeeds, and each Start.
  So the number on the status line refers to the current arm or session.
- **The no-dispatcher path** treats a send that returns `False` or raises as
  failed, and reports it the same way (owner, 2026-12-10).
- **A rate-limit suppression is not a send failure.** It writes its
  `suppressed` row as before and nothing else.
- **Notes queued between sessions are dropped at Start** (owner, at review,
  2026-12-10). The Session panel empties its queue of tab notes only while a
  session records, and the Rules tab can fire (and fail) while armed with no
  session. Such a note used to land in the next session's notes, stamped with
  its earlier time, possibly hours later and for another rat. Start now
  empties the queue without noting anything. This applies to every tab note,
  so a Phase 3 note made between sessions (for example a Skip or Back pressed
  while no session records) is dropped too. A failure between sessions still
  shows on the badge (until Start clears it) and on the tab's counter (until
  the next arm or Start).

## Alternatives considered

- **Badge and note only, no counter** (the plan's first wording). Rejected by
  the owner: Phase 3 has the counter, and the "shared by default" rule asks for
  a stated reason to differ.
- **One badge entry, `reward_send`, for both tabs.** Rejected: it renames
  Phase 3's entry (a visible change) and the badge would no longer say which
  tab failed.
- **Keep carrying tab notes into the next session**, as notes typed between
  sessions are (ADR-0074). Rejected at review: a typed note is the operator's
  choice for the coming session; an automatic one belongs to no session.
- **Each tab makes a send-failure note only while a session records.** Not
  chosen: the Session panel's one rule covers every tab note, and a new kind of
  note cannot reintroduce the problem.

## Consequences

- A failed Rules reward now shows within a second on every tab, and the bundle's
  notes say when. Nothing fires differently and nothing is counted differently.
- Cohort 1 sessions (Phase 3) are unchanged: the same words come from a shared
  function.
- A failure before Start is in no session's notes; it shows on the badge and
  the counter only. The same holds for any Phase 3 note made between sessions
  (a change for Phase 3, in that case only; nothing a session records while it
  runs changes).

## Evidence / links

- Tests: `host/tests/test_reward_dispatcher.py` (`TestSendFailedWording`);
  `host/tests/test_session_rules_wiring.py`
  (`test_a_failed_reward_send_leaves_one_suppressed_row_and_shows_it`, which
  replaces WP-4G0's "and nothing else" test,
  `test_a_suppressed_reward_by_the_rate_limit_is_not_a_send_failure`,
  `test_send_fail_counter_restarts_at_arm_and_at_start`,
  `test_the_no_dispatcher_path_reports_a_failed_or_raising_send`,
  `test_a_send_failure_between_sessions_is_not_noted_in_the_next`);
  `test_session_phase3_wiring.py`
  (`test_failed_reward_send_words_are_unchanged` pins Phase 3's note, badge
  and status texts word for word; its existing send-failure tests pass
  unchanged).
- Plan: shared guard package, WP-4G10 (owner decisions 2026-12-10, pair B).
- Not yet run on the rig: Gate 4-I's card has one forced send failure in Rules
  mode.
