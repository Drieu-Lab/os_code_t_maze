# ADR 0234: Turn off the same-side run cap by default; no closed-loop shaping of the trial schedule

- **Status:** Accepted
- **Date:** 2026-12-03
- **Author / Agent:** Agent (Cursor) on behalf of Ravi; reasoning from Céline Drieu
- **Affects:** `host/tmaze/core/phase3/trial_sequence.py` (`TrialConfig.max_same_run` default), `host/tmaze/core/phase3/phase3_config.py` (fallback when the key is absent), `host/phase3.json` (debias blocks off, committed in cf25c94)
- **Supersedes / Superseded by:** — (changes the default chosen in the original schedule generator; the debias / de-alternation machinery of [ADR-0086](0086-phase3-debias-blocks.md), [ADR-0107](0107-phase3-alternation-intervention-stack.md) and [ADR-0126](0126-anti-alternation-run-cap.md) stays in the code, just switched off)

## Context

The trial schedule could be changed on the fly in several ways to fight a rat's side bias or alternation habit: a cap on how many same-side trials may follow each other (`max_same_run`, default 4), a cap on alternating runs (`max_alt_run`), and closed-loop "debias" / "de-alternation" blocks that react to the rat's recent choices. Each of these makes the schedule depend on the animal's behaviour, so two rats end up with different trial sequences and different experiences of the task. That makes them harder to compare, and it lets a rat lean on the corrections instead of learning the cue-to-side rule.

The lab now relies on a different kind of pressure instead: a per-session trial cap and time cap ([ADR-0190](0190-phase3-session-cap.md)) together with a fixed 70 uL reward per correct trial for every rat ([ADR-0191](0191-per-animal-reward-volume-from-daily-water.md)). A rat that does not learn earns less water within the session, which motivates learning the task itself.

## Decision

Keep the trial schedule free of closed-loop or behaviour-dependent shaping:

- `TrialConfig.max_same_run` now defaults to **0** (no same-side run cap). The fallback in `phase3_config.to_trial_config` for a config without the key is also 0, so both defaults agree.
- The rig's `host/phase3.json` sets `debias_blocks.enabled: false` (and already had `max_same_run: 0` and `max_alt_run: 0`).

Blocks of 20 remain counterbalanced (equal left and right), which does not depend on the animal.

## Alternatives considered

- **Keep the default at 4 and set 0 only in `phase3.json`.** The rig would behave the same, but a missing or reset config file would quietly bring back the cap. The built-in default should describe the lab's intended experiment.
- **Keep the debias / de-alternation blocks on.** Rejected for the reason above: they make each rat's schedule different and can stand in for learning.

## Consequences

- Same-side runs longer than 4 can now occur within a counterbalanced block. A strongly biased rat can collect more reward on its preferred side in such a run; the session caps and fixed reward are what is expected to push it toward the rule.
- Old sessions were run with the cap and/or debias blocks; each bundle's `config/phase3.json` copy records which settings applied, so analyses can tell the regimes apart.
- The intervention code is unchanged and can be turned back on in `phase3.json` if this approach is revisited.

## Evidence / links

- Rig config commit cf25c94 (debias blocks off, 60-min session cap).
- `host/phase3.json` `sequence` section.
