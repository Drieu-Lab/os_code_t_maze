# ADR 0272: A shaping profile can give one free first reward per recording

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/reward/first_reward.py` (new),
  `host/tmaze/core/rules_engine.py` (the well rule, `build_rule`,
  `RulesEngine`, the editor field lists), `host/tmaze/ui/rules_view.py` (the
  per-recording mark, the editor fields), `host/tmaze/ui/tooltip_text.py`,
  `host/tmaze/core/session/session_summary.py` and `task_summary.py`
  (summary schema 12), `host/rules.json` (Phase 1)
- **Supersedes / Superseded by:** —

## Context

In Phase 1 the central well only pays after the rat has been out to a choice
arm (ADR-0026). A rat that has just been put in the maze has not yet learned
that the well gives water, so the first minutes can pass with no reward at
all. Trainers wanted the rule to give one reward at the start of each recording
without anything earned first, so the rat finds out where the water is. Phase
2a and 2b rats already know the well and should not get a free one.

Things that made this less simple than "fire once":

- The rule engine is rebuilt on Save, Reload and a Phase switch, and an
  untick/re-tick of **Arm rules** keeps it. A flag kept in the engine would
  come back on each rebuild and give a second free reward.
- A rat may already be at the well when the reward becomes owed (it was put
  there, or it was there at Start). Firing at once would pay for sitting still.
- The reward can be blocked: the 500 ms minimum gap (ADR-0243) or a failed
  serial send. If that used it up, the rat would get nothing.
- The water must still add up in the session file, the summary and the bundle
  checker.

## Decision

1. **A setting on the well rule** (`well_reward_with_excursion`), edited in the
   Rules editor:
   - `first_reward` (true/false, default false);
   - `first_reward_on`: `well_arrival` (default; the rat reaches the well) or
     `well_lick` (its first lick at the well);
   - `first_reward_max_topups` (whole number ≥ 0, default 0): lick top-ups
     after a first reward given on arrival, under the rule's
     `topup_cooldown_ms` and `lick_debounce_ms`.

   The size is the rule's own reward (the width sized at arm, ADR-0263).
   `build_rule` refuses `first_reward` on the landmark rule. The shipped
   `rules.json` turns it on for Phase 1 only (on arrival, no top-ups).
2. **Once per recording, kept by the Rules tab, not the engine.** The tab
   marks the recording as rewarded the first time any reward reaches the wire
   after Start (`_session_rewarded`, reset at Start). The engine is only told
   whether the first reward is allowed right now: the gate is open and the
   recording has not been rewarded yet. A rebuilt or re-armed engine therefore
   cannot give a second one, and nothing is given before Start or after Stop.
3. **The rat must arrive.** On the first tracked frame after it becomes
   allowed, if the rat is in the hub (the zone that holds the well) it must
   leave the hub and come back before the first reward fires. Arrival means
   entering the well area from outside it.
4. **An earned reward first uses it up.** If the rule's normal reward reaches
   the wire before the first reward, the first reward is not given, and the
   session file gets one `first_reward_skipped` row (`detail`
   `{"reason": "earned_first", "earned": <reason>}`).
5. **Only a delivered reward counts.** A first reward stopped by the minimum
   gap or a failed send leaves its usual `suppressed` row and stays owed, but
   only from the rat's next arrival (not later in the same well visit).
6. **Recorded like any rule reward.** The `event` column of
   `task/rules_<id>.csv` is `first_reward` (or `first_reward_topup`). The pulse
   is counted in `estimated_water` with the others. The summary goes to schema
   12: a Rules Shaping summary's `estimated_water` adds `first_reward_pulses`,
   how many of its `pulses` were the first reward and its top-ups, and its text
   line adds ", incl. N first-reward pulse(s)". A Phase 3 summary's contents
   are unchanged, but like every summary it now says `schema_version: 12`.
7. **The shared well dispenser is not changed.** The first reward is a separate
   small core beside it (`first_reward.py`), so Phase 3 and the earned
   reward behave exactly as before.

## Alternatives considered

- **A third mode, "arrival plus one lick top-up"** — dropped by the owner:
  it is `well_arrival` with `first_reward_max_topups: 1`.
- **A separate "Phase 1 start" profile** — rejected: the trainer would have to
  switch profiles after the first reward, and a forgotten switch would keep
  giving free rewards.
- **Keep the "already given" flag in the engine** — rejected: Save, Reload and
  a Phase switch rebuild the engine and would reset it.
- **Fire at once if the rat is already at the well** — rejected: it rewards
  sitting still, the habit the rule is designed to break.
- **Count a blocked first reward as used** — rejected: the rat would get no
  water for its arrival.
- **Report first-reward water only in the session file** — rejected: the owner
  wants it visible in the Stop summary, and WP-4M4's session limit has to see
  it.

## Consequences

- A Phase 1 recording gives at most one free reward (plus any top-ups the
  setting allows). It counts toward the session's water and toward the session
  limit planned in WP-4M4.
- Arming before Start and leaving the rat at the well gives nothing until it
  leaves the hub and comes back after Start.
- Tools that read summaries must accept schema 12; the bundle checker and the
  registry already accept newer versions. Every bundle written after this
  change, Cohort 1 included, differs from earlier ones in two places: the
  summary's version number, and `config/rules.json` (and its fingerprint),
  because the shipped Phase 1 rule gained the new fields.
- The "rat already in the hub" check runs each time the first reward becomes
  allowed again while still owed: after an untick/re-tick of **Arm rules**, a
  drop in tracking or Free Roam, Save, Reload or a Phase switch. A rat sitting
  at the well then has to leave the hub and come back. This can delay the
  first reward, never repeat it.
- The two waits use different areas: "already there" uses the whole hub, but
  a blocked first reward is offered again once the rat has left the smaller
  well area and come back.
- First-reward top-ups use the rule's own `topup_cooldown_ms` and
  `lick_debounce_ms`; this only matters if `first_reward_max_topups` is above 0.
- Each well rule keeps its own first reward, so a profile with two well rules
  that both set `first_reward` could give two on the same arrival. No shipped
  profile has two well rules.
- A recording that is stopped and started again (a new session) gives a new
  first reward.

## Evidence / links

- Tests: `host/tests/test_rules_first_reward.py` (the core, the fields, the
  shipped `rules.json`), `host/tests/test_session_rules_wiring.py` (Start,
  rule changes, a blocked send, an earned reward first, the summary),
  `host/tests/test_session_summary.py` (schema 12).
- Plan: WP-4M3 in the Phase 4 smaller plan (owner decisions of 2026-12-10).
- Related: ADR-0026 (the well rule), ADR-0043 (the actuation thread), ADR-0243
  (minimum reward gap), ADR-0245 (Rules Shaping sessions), ADR-0263 (reward
  size at arm).
