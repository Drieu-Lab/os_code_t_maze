# ADR 0281: The Rules tab gets "Settings from: Files / Tab", settings frozen for the recording, and Start needs the rules armed

- **Status:** Accepted
- **Date:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/rules_view.py`, `host/tmaze/ui/session_controller.py`,
  `host/tmaze/core/rules_tab.py` (new), `host/tmaze/core/rules_settings.py`
  (`tab_settings`), `host/tmaze/core/session/session_start.py`
  (`start_refusal(rules_armed=)`), `host/tmaze/core/rules_engine.py`
  (`describe_rule_rewards(typed=)`), `host/tmaze/ui/tooltip_text.py`
- **Supersedes / Superseded by:** supersedes in part ADR-0028 (the live
  "Non-stem reward prob" spinbox and its Apply button), ADR-0031 (Save edited
  the loaded rules in place and unticked Arm), ADR-0245 (Start offered to
  record with the rules not armed, and a phase switch, Save or Reload during a
  recording wrote a row to the session's rule-event file), ADR-0263 (the first
  arm inside a recording read the roster) and ADR-0273 (the limit was taken
  from the active profile at Start). Their other decisions stand. Closes
  FW-0093.

## Context

The Phase 3 tab got the "Settings from: Files / Tab" switch in ADR-0279: under
Files the boxes only show what the files say; under Tab the boxes decide; the
values are read at Arm and fixed for the recording. The Rules tab (the
Phase 1 / 2a / 2b shaping rules) still worked the old way: its editor's boxes
were filled from `rules.json`, a tick of Arm ran the loaded rules whatever the
boxes held, Save wrote the boxes into the loaded rules in place (so a Save
refused halfway left the bad values in memory, and the next arm ran them), and
a phase switch, Save or Reload during a recording rebuilt the engine under the
running session. Start could also record a shaping session with the rules not
armed, after a "start anyway?" question.

Two more problems were found while planning this change (WP-4M8d3):

- the separate "Non-stem reward prob" spinbox and its Apply button had done
  nothing since ADR-0068: the engine keeps the probability on the rule's
  trigger (`rule._trigger.nonstem_reward_prob`), but the button looked for it
  on the rule itself and never found a rule to change (FW-0093);
- the limit at Start, and the checks for a scale and a zone map at Arm, read
  the loaded rules even when something else was about to run.

The owner's decisions (2026-12-13/14) are in the handover plan's WP-4M8d3
entry.

## Decision

1. **The switch.** The Rules tab's Arm row gets the same "Settings from: Files
   / Tab" radio buttons as Phase 3 (`settings_switch_view.build_switch`, the
   rules in `core/session/settings_switch.py`). Files is the default.
   - **Files**: the active phase of `rules.json` runs, with the rat's roster
     `reward_ul`. The editor shows exactly that: an enabled rule's reward
     (uL) box shows the roster volume, labelled "from animals.json" (owner).
     The boxes are greyed out.
   - **Tab**: the editor's boxes run, without saving. A flip to Tab starts
     from the Files values. The roster's reward is not used; the reward box
     is what runs. A setting with no box (the `defaults` block, a rule's
     template, its seeds, a landmark) still comes from `rules.json`.
   - The switch goes back to Files when the Animal ID changes or a session
     stops, at the first moment it is not locked.
2. **Frozen for the recording.** A fresh tick of Arm builds the *run*: the
   rules (Files: the loaded ones; Tab: the boxes, read by
   `rules_tab.rule_from_boxes`), the rewards sized for the rat, and the
   session limit. A re-tick inside a recording resumes that run, re-reading
   nothing. An untick outside a recording, or the end of a recording, drops
   it. The limit at Start and the scale / zone-map checks at Arm use the run.
   A Tab arm that holds a box the rig cannot use (an empty number, text in a
   number box, an emptied debias n/min/max for the mode chosen, a valve time
   `pulse_ms` of 0 ms or less) is refused with a message and changes nothing;
   Save refuses the same boxes. The valve time has no upper bound, as on the
   Phase 3 tab (owner, after review). A non-stem probability outside 0-1 is
   not refused: it is recorded as typed and the engine clamps it when used
   (owner, after review).
3. **Locks.** The switch, the editor, "Save to rules.json", "Reload rules.json"
   and the Phase dropdown are greyed out while armed or recording, and refuse
   in code too. So the rules cannot change under a recording, and the
   `profile_set` / `rules_saved` / `rules_reloaded` rows of the rule-event file
   are gone (owner).
4. **Phase and Reload under Tab.** Picking another phase, or Reload, keeps the
   switch where it is and refills the editor with that phase's Files values
   (owner).
5. **Save.** "Save to rules.json" works in both positions and writes what the
   editor shows, so under Files it can write the rat's roster volume into the
   rule (owner). It builds a copy of the loaded rules with the boxes laid
   over, checks it as a loaded file is checked (rule values, session limit,
   unknown keys), lists the values that would change (`config_changes`, rule
   lists matched by `id`) and asks OK / Cancel. Only a successful write
   replaces the loaded rules; a refused or cancelled Save changes nothing.
6. **The non-stem box.** The editor's own `nonstem_reward_prob` box (on a
   `choice` rule) is the one box for it, and under Tab it reaches the engine's
   trigger. The separate Shaping row and its dead Apply button are removed
   (owner; FW-0093 done).
7. **Start needs the rules armed.** `session_start.start_refusal` refuses a
   Rules Shaping Start with the rules not armed ("blocked: arm the rules first
   (Rules tab)"), before the Free Roam check. The "start anyway?" question and
   the "rules not armed" note are removed. A Rules tab that is not there (a
   headless or standalone run) still does not refuse.
8. **The record.** A Tab arm's `config/session_settings_used.json` has
   `settings_from` `tab` (`rules_settings.tab_settings`): every setting with
   an editor box, the session limit and each armed reward say `tab`; a setting
   with no box says `rules.json`; `rules.active_profile` stays `tab`; there
   are no `animals.*` rows (owner). The Files record is unchanged. The reward
   line says the reward was "typed on the Rules tab".
9. **Shared by default.** Under Tab, a change to `animals.json` after Arm still
   blocks Start, as under Files (owner).

## Alternatives considered

- **Under Files, show the rule's own `reward_ul` in the box** (what the file
  says, not what runs). Rejected by the owner: the box would show a volume the
  rat does not get.
- **Save only under Tab, or never write the roster volume.** Rejected by the
  owner: Save writes what is shown, as on the Phase 3 tab.
- **A phase change under Tab goes back to Files.** Rejected by the owner: the
  operator who chose Tab keeps it; the boxes refill so nothing typed for one
  phase runs in another.
- **Keep the Shaping row and fix its Apply button.** Rejected: two boxes for one
  value, and the fade is not planned soon (owner). The editor's box does the
  job under Tab.
- **Keep the "start anyway?" question.** Rejected: a shaping session started
  unarmed has no rules to record, and the run (with its limit) is built at
  Arm.
- **Rebuild the engine at every Files arm.** Not done: under Files the engine
  is already built from the loaded rules, which cannot change while locked, so
  a Files arm sizes the same rewards on the same engine as before.

## Consequences

- An operator can try a value for one session without editing `rules.json`,
  and the bundle says it came from the tab.
- A shaping session can no longer start unarmed; tests that relied on it now
  arm first. The Cohort 1 Phase 3 path is untouched.
- Changing phase, saving or reloading needs Arm unticked and no recording.
- The roster is parsed for the Files display only when its file stamp
  changes, but working out the stamp reads the file at each poll (ten times
  a second); small and local, so left as is (FW-0111).
- A valve time typed under Tab is limited only to > 0 ms: a typo such as
  3000 for 300 arms and decides the water per reward. The reward line shows
  the width before Start.
- A rule type with no editor boxes would, under Tab, lose the roster volume
  it gets under Files; no shipped profile has one (FW-0112).
- Revisit if the fade (non-stem probability lowered across days) comes back:
  it would be typed under Tab, or saved, per session.

## Evidence / links

- Handover plan WP-4M8d3 entry (owner decisions 2026-12-13/14); FW-0093.
- Pattern: ADR-0279 (Phase 3 switch), ADR-0278 (settings core), ADR-0280 /
  0282 / 0283 (shaping record).
- Tests: `host/tests/test_rules_tab.py`, `test_rules_settings.py`
  (`TabSettingsTest`), `test_session_start.py` (`TestRulesStart`),
  `test_session_rules_wiring.py` (the "Settings from" block).
