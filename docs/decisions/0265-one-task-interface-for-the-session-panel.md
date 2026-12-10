# ADR 0265: The Session panel talks to one written task interface that both task tabs answer

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/task_interface.py` (new),
  `host/tmaze/core/session/task_summary.py` (new),
  `host/tmaze/core/session/session_start.py` (`check_failed_refusal`,
  `tab_name`), `host/tmaze/core/runtime_errors.py` (two badge sources),
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/rules_view.py`,
  `host/tmaze/ui/phase3_controller.py`, the Phase 3 and Rules session wiring
  tests, `host/tests/test_session_task_methods.py` and
  `host/tests/test_bundle_format.py`
- **Supersedes / Superseded by:** —

## Context

The Session panel (the Start/Stop part of Experiment Control) records a
session by asking the task tab things: is it armed, for which rat, where its
data file is, what settings ran, what goes into the summary. Until now it
asked cautiously: before each of 36 calls it checked whether the tab had a
method of that name (`hasattr`) and silently skipped the call if not. That
let the panel run without a tab, but a method renamed in a tab would simply
have dropped its piece from every bundle, with no error and no failing test.
WP-4G0 counted the calls: 18 method names asked of the Phase 3 tab, 11 of
the Rules tab, 23 in all, with the panel branching on "is this a Rules
session?" in most of them.

WP-4M4 (the shaping session limit) and later a Passive mode (WP-1G-3) need
the panel to ask a third kind of task the same things. CONTRIBUTING asks for
no new abstraction before two or three real callers: there are two tabs today
and a third mode is planned, so the owner chose to write the interface now
(shared guard package, owner 2026-12-09, "option C").

## Decision

- **One written list** (`SessionTask`, a Python `Protocol` - a written list
  of methods a class must have - in `core/session/task_interface.py`). Both
  tabs answer all of it; a tab with nothing to say gives an empty answer. The
  owner chose a **grouped** list (16 methods) over the 23 old names:
  `is_armed`, `armed_animal`, `armed_registry`, `start_checks`,
  `set_session_context`, `on_stop`, `after_stop`, `stream_paths`,
  `manifest_provenance`, `config_copy`, `stage_label`,
  `current_trial_index`, `limit_reached`, `pre_start_rewards`,
  `summary_inputs`, `set_intervention_sink`. The panel asks "the task of this
  session's mode" and no longer branches on the mode for the bundle and the
  summary.
- **A "no task" stand-in** (`NoTask`) answers for a tab that is not there.
  `is_armed()` answers None ("nobody to ask"), so Start neither refuses (no
  Phase 3 tab) nor asks about unarmed rules (no Rules tab), as before.
- **The summary inputs** each task gives are built by pure functions in
  `core/session/task_summary.py`, moved unchanged from the panel; the tabs
  hand over their raw values (the Phase 3 table snapshot, the rule pulses).
- **The deliberate differences between the tabs stay, inside each tab's
  answer:** Rules is disarmed and released the moment Stop is pressed
  (`on_stop`, ADR-0245); Phase 3 stays armed and is released once the bundle
  is written (`after_stop`, ADR-0060, ADR-0066). The panel ties Rules to the
  recording right after the session file is made and Phase 3 after the camera
  starts, as before.
- **Owner decisions taken with it (2026-12-10), each visible only in a rare
  case:**
  - *Roster copy at Start:* every id lookup at Start (the "armed for another
    rat" check, the Bench question, the id in the session name) uses the
    roster copy of the tab for the session's mode, else the panel's start-up
    copy. Before, a Rules session used Phase 3's copy, although the shaping
    reward was sized from the Rules tab's own. They differ only if
    `animals.json` was edited between arming Phase 3 and arming Rules.
  - *A start check that raises refuses Start* ("Session - check failed",
    naming the tab and the error), instead of counting as "nothing changed"
    or "no rat armed": the files changed since arm, a re-arm not yet begun,
    and the rat the task was armed for. The "is it armed?" answer is asked
    in the same step and refuses the same way (before, a Phase 3 error there
    escaped the click and a Rules error counted as "armed").
  - *One error rule for both tabs:* an error raised inside any other answer
    at Start or Stop is caught, counted on the red error badge (sources
    `phase3_task` / `rules_task`) and noted on the session, and Start or Stop
    finishes; a failed tie-in adds the "Phase 3 unavailable" / "Rules
    unavailable" note. Before, the Rules tab's errors were swallowed without
    a word, and two Phase 3 errors (its "armed?" check and its tie-in to the
    session) escaped the click - the second after the session folder already
    existed, leaving a half-made bundle. Details: an error raised before Start
    clears the badge for the new session (e.g. by the roster copy, which then
    falls back to the panel's own) is reported again after the clear; a
    summary answer that raises gives the summary of a session with no task
    data plus a session note, inside that summary, saying the task data
    could not be read and to count the rewards by hand before setting the
    supplement (owner's choice at review: before, the same crash gave no
    summary at all, and a summary without the note would read like a rat
    that earned nothing); Phase 3's provenance, data-file and summary parts are each reported
    on their own, so one broken part keeps the others, as before; an error in
    Phase 3's release at the very end of Stop (`after_stop`) reaches the
    badge only, since the bundle is already written.
  - *Gate lists:* inside each tab, the gate's yes/no now comes from its
    reason (open exactly when there is no reason), so a condition cannot be
    added to one list and missed in the other (noted in WP-4G3's chat).

## Alternatives considered

- **Keep the 23 names, each tab answering the other's with an empty answer**
  - smaller change, but the panel would keep its mode branches for the
  provenance, the streams and the summary. The owner chose the grouped list.
- **Keep the `hasattr` checks** - the silent-drop problem stays.
- **One shared copy of the roster instead of one per tab** - not safe here:
  Phase 3 keeps re-reading its copy while it runs (cue side, reward), so a
  copy every arm re-reads would let arming Rules change an armed Phase 3
  run's roster, against ADR-0248's per-arm snapshot. Recorded as future
  work, FW-0107.
- **A crashed start check keeps counting as "nothing to object to"** - Start
  would then go ahead on a check that never ran. The owner chose to refuse.

## Consequences

- A method missing from a tab is no longer skipped. The panel looks the
  method up before the error guard runs, so a missing one would escape the
  click; the tests catch it first instead (both tabs and the stand-in answer
  every name, and the panel asks no name off the list). An error raised
  inside an answer is what the error rule catches.
- Before the rules are armed once in a window, the Rules tab answers the
  roster question with `animals.json` read at that moment, as Phase 3 reads
  its copy on first use, rather than the panel's start-up copy.
- An unarmed Phase 3 whose check also crashes now shows "check failed"
  rather than "Phase 3 not armed", since all the checks run before the first
  refusal. Either way Start is refused and re-arming fixes it.
- A new kind of session (WP-4M4's limit for shaping, WP-1G-3's Passive mode)
  answers the same list; the panel needs no new branches.
- `test_session_task_methods.py` no longer reads the panel's source text: it
  checks that both tabs and the stand-in answer every name of the list. Test
  stand-ins for a tab answer the whole list too. `test_bundle_format`'s check
  that every manifest file is documented now also reads the task files each
  tab's `stream_paths` names.
- The Phase 3 gate's yes/no used to check the cue stimulus after the shared
  checks while its text checked it before them; the one list keeps the text's
  order, so what the operator reads is unchanged.
- A session's files are unchanged: a Phase 3 and a Rules bundle made before
  and after the change with the wiring-test harness (simulated camera) are
  identical apart from times, ids and the code version. This is not a saved
  test; a dry run of the program window with dummy animal 000 on the rig is
  still to be done.

## Evidence / links

- Shared guard plan, WP-4G7 entry and its owner decisions (2026-12-10).
- FW-0107: one shared roster with a snapshot per tab (deferred).
- WP-4G0 (13d4fd3): the method lists this replaces.
- ADR-0060, 0066 (Phase 3 armed across Stop, released at Stop), ADR-0245
  (Rules disarmed at Stop), ADR-0248 (reload at arm), ADR-0255 (error
  badge), ADR-0261, 0262, 0263 (Start refusals), ADR-0264 (shared guards).
