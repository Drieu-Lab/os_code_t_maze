# ADR 0267: The Rules tab refuses to arm while rules.json cannot be used, in wording shared with Phase 3

- **Status:** Accepted
- **Date:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/rules_view.py` (`_load_rules`, `_on_enable`,
  `_idle_reward_line`, the reward line), `host/tmaze/core/config_problems.py`
  (`will_not_arm_note`, `arm_refusal_text`, `arm_blocked_line`),
  `host/tmaze/ui/phase3_controller.py` (`_load_config`, `_on_enable_write`,
  `_refresh_arm_warnings` call the shared wording; text unchanged),
  `host/tmaze/ui/tooltip_text.py` (`rules.reward`)
- **Supersedes / Superseded by:** — (extends
  [ADR-0243](0243-strict-config-and-no-host-writes-on-start.md) to `rules.json`; follows the
  "shared by default" rule of
  [ADR-0264](0264-guards-shared-by-the-task-tabs.md); work package WP-4G9 of
  the shared guard package)

## Context

When `rules.json` cannot be read (a stray comma, a bad value), the Rules tab
falls back to an empty engine: no rules. Ticking "Arm rules" then showed a
warning but **left the box ticked**. Session Start takes the box at its word:
it did not ask "Rules are not armed - start anyway?", and the bundle recorded
`provenance.rules.armed: true` with no rules and no rewards (recorded as it
was by WP-4G0's test). Phase 3 had closed the same gap for `phase3.json` in
ADR-0243: a tick is undone with an explanation, a red line stays on screen,
and the file is on the start-up list of settings files that could not be read
until it is read cleanly.

The Rules tab also never took `rules.json` off that start-up list after a
clean reload.

## Decision

- **Refuse the arm.** With `rules.json` unusable, ticking "Arm rules" unticks
  the box and shows one error. The check comes first in the arm step, before
  the scale and zone-map checks, since there is nothing to arm. Start then
  asks its usual "not armed" question and the bundle says `armed: false`.
  A missing `rules.json` gives no rules either and is refused the same way
  (it is a tracked file, so this should never happen; putting it on the
  start-up list is WP-4G13).
- **A lasting warning (owner, 2026-12-10).** While the file cannot be used,
  the reward line under "Arm rules" shows the warning in orange, from launch
  or from the failed Reload, until a clean Reload rules.json replaces it with
  the usual "Reward: sized when Arm rules is ticked". This is Rules' place
  for arm-time notes (ADR-0264, WP-4G4 entry), as Phase 3 uses its red line.
- **The start-up list.** A broken `rules.json` is reported with what the rig
  does instead ("… - the rules will not arm until it is fixed and reloaded")
  and a clean load calls `config_problems.resolve("rules.json")`.
- **One wording (owner, 2026-12-10).** The three sentences live once in
  `core/config_problems.py`, which both tabs call with their own name for the
  task ("Phase 3", "the rules") and their reload button ("Reload",
  "Reload rules.json"):
  - `will_not_arm_note` - the start-up list entry;
  - `arm_refusal_text` - the pop-up: "rules.json could not be used, so the
    rules will not arm: <error> Fix the file, then press Reload rules.json.";
  - `arm_blocked_line` - the lasting warning: "⚠ rules.json could not be used
    (<error>). The rules will not arm: fix the file, then press Reload
    rules.json."

  Phase 3's text is byte-for-byte what it was (pinned in
  `test_config_problems.py`). Its "Running on the settings from before the
  Reload; Phase 3 will not arm again" variant stays its own, passed as `now`:
  Rules always unticks on Reload, so it never keeps settings running.

- **A refused tick changes nothing (owner, 2026-12-10, at review).** Ticking
  Arm used to empty the count of rewards given while armed before Start
  (`pre_session_reward_pulses`) *before* any check, so a refused tick dropped
  rewards Start had not reported yet: water in no session's total. The count
  is now emptied only when an arm succeeds. This covers every refusal of the
  arm step: the broken `rules.json`, no scale, no zone map, and (as the same
  kind of refusal) a reward that cannot be sized. A successful re-arm still
  starts a fresh count, as before.

Not included: refusing unknown keys in `rules.json` (Phase 3 does for
`phase3.json`); out of scope for this package.

## Alternatives considered

- **Keep the warning and leave the box ticked** - rejected: Start and the
  bundle then believe rules were armed.
- **The Rules tab writes its own copy of the sentences** - rejected by the
  owner under the "shared by default" rule, to prevent the two tabs drifting.
- **Pop-up only, no lasting line** - rejected by the owner: once the box is
  unticked the gate line is empty, so nothing on screen would say why.
- **Keep the last good rules running after a failed Reload** (Phase 3's
  `keep_on_error`) - not taken: a Reload in Rules has always unticked Arm,
  so no rat is ever left running on stale rules; unchanged here.

## Consequences

- A shaping session can no longer start "armed" with no rules; the operator
  sees why, and how to fix it, until it is fixed.
- The "gated: no rules loaded" gate text can no longer be reached through
  the arm step; it stays as a fallback.
- Phase 3, Cohort 1 sessions and everything saved for a good `rules.json`
  are unchanged.
- Gate 4-I's dry runs include one refusal from a broken `rules.json`; the
  runbook and settings reference describe it in that gate's docs commit.

## Evidence / links

- Tests: `tests/test_session_rules_wiring.py`
  (`test_arming_with_a_broken_rules_json_is_refused`, rewritten from WP-4G0's
  `..._warns_and_stays_ticked`; `..._keeps_a_warning_until_a_clean_reload`;
  `..._at_launch_shows_the_warning`; `test_a_missing_rules_json_is_refused_too`;
  `test_the_start_up_list_names_rules_json_until_a_clean_reload`;
  `test_a_refused_arm_writes_nothing_to_the_session_log`;
  `test_a_refused_arm_keeps_the_before_start_count`; the last step of
  `test_gate_reasons_and_their_order` adjusted),
  `tests/test_config_problems.py` (`ArmBlockedWordingTests`).
- Plan: shared guard package, section 5, WP-4G9.
