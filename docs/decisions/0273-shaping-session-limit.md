# ADR 0273: A shaping profile stops rewarding after N rewards or M minutes

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/reward/shaping_limit.py` (new),
  `host/tmaze/ui/rules_view.py` (start at Session Start, count, block, note,
  status line, editor row), `host/tmaze/ui/tooltip_text.py`,
  `host/tmaze/core/session/session_summary.py` and `task_summary.py`
  (summary schema 13), `host/tmaze/ui/rig_view.py` and
  `host/tmaze/ui/experiment_control.py` (the Rig-view banner),
  `host/tmaze/ui/session_controller.py` (hands the Rules tab the Start time),
  `host/rules.json`
  (Phase 1, 2a, 2b)
- **Supersedes / Superseded by:** What counts is partly superseded by
  [ADR-0309](0309-limits-and-session-water-from-the-delivery-ledger.md):
  the free reward's top-ups no longer count, and only events on center R2 do.

## Context

A Phase 3 session already stops itself: after a set number of trials or
minutes it cues and rewards nothing more and tells the operator to take the
rat out (the session cap, ADR-0190). A Rules Shaping session (Phase 1, 2a,
2b; ADR-0245) had no such limit. A water-restricted rat in shaping could keep
earning rewards for as long as the operator left it in the maze, so the
session's water depended on someone watching the clock. The animal protocol
keeps restricted rats at 80-85% of their free-water weight (ADR-0207), so the
water a shaping session gives has to be bounded the same way the cued
session's is.

Points that needed a decision:

- Which rewards count. A shaping session gives earned rewards (`prime`), lick
  top-ups after them (`topup`), the one-off first reward and its top-ups
  (ADR-0272), and the operator's manual presses.
- The Rules tab rebuilds its rules on Save, Reload and a Phase switch, and an
  untick/re-tick of **Arm rules** re-arms them. A limit read from the active
  profile each time would change, or start again, in the middle of a
  recording.
- A time limit must fire even when the rat earns nothing, so it cannot only
  be checked when a reward is due.

## Decision

1. **A profile-level block in `rules.json`**:
   `"session_limit": {"max_rewards": N, "max_minutes": M}`. Either side may be
   left out; a profile without the block has no limit. `max_rewards` is a
   whole number above 0, `max_minutes` a number above 0. A block the rig
   cannot read (unknown key, 0, a negative or non-whole count, text) is a
   load error, so **Arm rules** is refused until it is fixed. The shipped
   Phase 1, 2a and 2b profiles get 150 rewards and 45 minutes.
2. **What counts:** rewards from a rule that reached the wire after Session
   Start: `prime`, `first_reward` and `first_reward_topup`. Lick top-ups after
   an earned reward (`topup`) do not count; they are part of the same reward.
   Manual presses, rewards before Start, and rewards blocked by the minimum gap
   or a failed send do not count either.
3. **Fixed at Session Start.** The Rules tab reads the active profile's limit
   when the recording starts and starts its own count and clock then
   (`ShapingLimit`, kept by the tab, not the rule engine). Save, Reload, a
   Phase switch and re-arming do not change or restart it; a new limit applies
   from the next recording. A new recording starts a new count.
4. **When it is reached, the rules stop after the last reward's top-ups**
   (owner, 2026-12-11), like the cued task after its cap. The first limit to
   be reached wins; if both are reached at once, the reward count is named.
   - The lick top-ups of the last reward given (`topup`, `first_reward_topup`)
     still go out, within the rule's usual top-up limit.
   - The next other reward (`prime` or `first_reward`) is refused: nothing is
     sent, and `task/rules_<id>.csv` gets one `suppressed` row with
     `{"reason": "session_limit"}`.
   - That refusal stops the rules for the rest of the recording. The gate
     closes ("session cap reached - remove rat, Stop session"), so the rules
     no longer run on frames or licks and the file gets no more rule rows.
     Only the video shows what the rat did next.
   - Manual presses still work.

   The time side is checked on every reward and on the tab's regular status
   poll, so it fires with no reward due. The clock is the session's own
   Start time (the manifest's `t0`), which the Session panel now hands the
   Rules tab when it binds it.
5. **The operator is told the same way as in Phase 3**: one
   `session_limit_reached` row in the session file, one `auto:cap_reached`
   session note ("session cap reached (150 rewards): 150 rewards in 32:10 -
   earned 10.50 mL - remove rat, Stop session"), the Session panel's red
   "STOP SESSION - cap reached" button (it already asks the task tab through
   `limit_reached()`, ADR-0265), the Rig-view banner, and the Rules tab's
   status line. Before that, the status line counts down
   ("cap: 87/150 · 22:10/45:00").
6. **Edited in the Rules editor**: a profile-level "Session limit" row with
   two boxes. An emptied box removes that side; two empty boxes remove the
   block. A Save while recording says the new limit applies from the next
   recording.
7. **Recorded.** The manifest's `provenance.rules.session_limit` is the limit
   in force (or `null`). The summary goes to schema 13: a Rules Shaping
   summary adds `session_limit` (`max_rewards`, `max_minutes`, `rewards`
   counted, `reached`, or `null` with no limit) and a `Limit:` text line. A
   Phase 3 summary's contents are unchanged except the version number.

## Alternatives considered

- **Count lick top-ups too** — rejected by the owner: a top-up is the rest of
  one reward, and counting it would make the number depend on how the rat
  licks, not on how many times it did the task.
- **A water volume limit instead of a count** — rejected for now: the
  operator thinks in rewards and minutes, as with the Phase 3 cap, and the
  volume follows from the count and the reward size (both recorded).
- **Read the limit from the active profile at every reward** — rejected: a
  Save or a Phase switch during a recording would move or restart it.
- **Refuse the last reward's top-ups too** — rejected by the owner: the
  reward that reaches the limit is given in full, as a Phase 3 trial under
  way finishes normally. (Up to 3 × 70 µL on a Phase 1 visit.)
- **Keep the rules running after the limit and log every refused reward** —
  rejected by the owner in favour of matching Phase 3, whose task freezes
  after its cap and writes no more rows.
- **Stop the session automatically** — rejected: like Phase 3 (ADR-0190) it is
  a soft stop. The operator takes the rat out and presses Stop, so the
  recording's end is still the operator's action.
- **One limit for the whole file** — rejected: Phase 1 rats may need a
  different limit from Phase 2 rats, so it sits on each profile.

## Consequences

- With the shipped `rules.json`, a shaping session gives at most 150 counted
  rule rewards plus their top-ups, and after 45 minutes only the top-ups of
  the last reward. The limit counts rewards, not water: the 150-reward side
  alone allows up to 150 × 4 × 70 µL = 42 mL in Phase 1 (3 top-ups per
  reward), 21 mL in Phase 2a and 10.5 mL in Phase 2b, so the 45-minute side
  usually stops the session first. A profile with no `session_limit`
  behaves exactly as before.
- A first reward's top-up given after the limit counts, so the summary's
  `rewards` can end one or two above `max_rewards`.
- If the limit is reached and the rat never earns another reward, the rules
  keep running (giving only the last reward's top-ups, if any are left)
  until Stop.
- Tools that read summaries must accept schema 13; the bundle checker and the
  registry already accept newer versions. Every bundle written after this
  change, Cohort 1 included, differs from earlier ones in the summary's
  version number and, for shaping, in `config/rules.json` (and its
  fingerprint), because the shipped profiles gained the block.
- The time side is checked each time the tab refreshes its status line
  (every 100 ms, `POLL_INTERVAL_MS`), so the note can come up to one refresh
  late. A reward due in that moment is still refused, because each reward
  checks the clock first.
- A manual press after the limit still gives water and is counted in the
  summary's manual water, not in the limit.
- Changing the limit mid-recording needs a Stop and a new Start.

## Evidence / links

- Tests: `host/tests/test_shaping_limit.py` (the core: reading, refusals, the
  editor write-back, counting, the tie, the texts),
  `host/tests/test_session_rules_wiring.py` (the last reward's top-ups then
  the stop, through the rules running on frames and licks; what counts,
  Solenoid presses included; the clock starting at Start; rule changes
  during a recording; a new recording; the time side; one note; the red
  button; the banner, never in Phase 3; the editor; a profile without a
  limit; the shipped profiles), `host/tests/test_session_summary.py`
  (schema 13).
- Plan: WP-4M4 in the Phase 4 smaller plan (owner decisions of 2026-12-10, and of 2026-12-11 after the review: the
  behaviour after the limit, fractional minutes).
- Related: ADR-0190 (the Phase 3 session cap), ADR-0207 (welfare threshold),
  ADR-0243 (minimum reward gap), ADR-0245 (Rules Shaping sessions), ADR-0265
  (the task interface), ADR-0272 (the first reward).
