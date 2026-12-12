# ADR 0280: Shaping bundles list the settings used in `session_settings_used.json`

- **Status:** Accepted (a left-out field having no row, and the bundle
  `rules.json` re-written with the profile in use, are superseded by
  ADR-0282: every field now has a row and the copy is the file byte for byte)
- **Date:** 2026-12-12
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/rules_settings.py` (new),
  `host/tmaze/ui/rules_view.py` (`settings_used`),
  `host/tmaze/core/session/settings_used.py` (docstrings),
  `docs/records-schema.md`, `docs/config-reference.md`
- **Supersedes / Superseded by:** — (extends ADR-0277 to Rules Shaping
  sessions)

## Context

Since ADR-0277 a Phase 3 bundle holds `config/session_settings_used.json`: a
header and one `{setting, value, source}` row per setting the session ran
with. A Rules Shaping bundle had none. What it ran with was spread over the
bundle's `config/rules.json` (the rules the Rules tab had loaded, with the
profile in use) and the manifest's `provenance.rules` block, and nothing said,
setting by setting, where a value came from. The Rules tab's "Settings from"
switch (WP-4M8d3) needs the same record for shaping as Phase 3 has, so
WP-4M8d1 builds it first, with no screen change and nothing different for the
rats.

Checked in the code (2026-12-12): the Session panel already adds the header
for whichever task tab records the session (`session_controller.py` needs no
change); the Rules tab keeps a copy of what its running engine was built from
and each rule's reward as sized at Arm (ADR-0263) with its source; the limit a
recording uses is fixed at Start from the tab's in-memory profile (ADR-0273);
a Rules session can start with the rules not armed (Start asks "start
anyway?", ADR-0245).

The owner decided in the WP-4M8d1 chat (2026-12-12):

1. The profile picked in the Phase dropdown is recorded as
   `rules.active_profile` with source `tab` in every session: the dropdown
   always decides, even when it still shows the file's `active_profile`.
2. The rows hold what `rules.json` says, as loaded. A field a profile leaves
   out (the code then uses its own default) has no row. One table of
   defaults per rule type, which would give every field a row as Phase 3
   does, is a separate package (WP-4M8d1b).
3. A session started with the rules not armed writes no record. This happens
   only until WP-4M8d3 makes Rules Start require Arm, as Phase 3's does, so no
   bundle that reaches the rig will be an unarmed shaping session.

Found while building: the Rules tab's "Non-stem reward prob / Apply" control
has changed nothing since the well-reward rule was split into a trigger and a
dispenser (ADR-0068): the tab looks for `nonstem_reward_prob` on the rule,
which now lives in its trigger, so the box stays greyed out and Apply does
nothing. The owner left the fix to WP-4M8d3, which replaces that control, so
the record has no "changed by Apply" case.

## Decision

- **New pure core `host/tmaze/core/rules_settings.py`**, `files_settings()`,
  returns `{"settings_from": "files", "settings": rows}` (or None when
  `rules.json` did not load). New source label `rules.json` (`SOURCE_RULES`):
  the file as the Rules tab loaded it. Rows, in order:
  - `rules.active_profile` (`tab`); no row for a flat file without profiles;
  - `defaults.<key>`: the defaults block the profile ran with (its own, else
    the file's top-level one), `rules.json`;
  - `session_limit.max_rewards` / `.max_minutes`: the limit in force for the
    recording, `rules.json`; no rows when the profile has no limit;
  - `rules.<rule_id>.<field>`: each rule of the profile in use as written,
    nested fields flattened (`rules.p2b_well_stem_bias.debias.min`),
    `rules.json`. The other profiles are not listed (the whole file is in
    `config/rules.json`). For an enabled rule, `reward_ul` and `pulse_ms`
    hold the reward sized at Arm, source `animals.json` when the rat's roster
    volume sized it, else `rules.json`; `reward_ul` is null for a typed
    width. A rule whose id is missing, contains a dot or is shared with
    another rule is listed under its position in the profile (`rules.0`, ...),
    so rows never collide;
  - `animals.reward_ul` / `animals.daily_water_ml`: the armed rat's roster
    cells, `animals.json`, null when blank, as in a Phase 3 record.
- **`RulesView.settings_used()`** calls the core with what the running engine
  was built from, the rewards sized at Arm, the limit in force and the armed
  rat's cells from the roster copy read at Arm. It returns None when
  `rules.json` did not load or the rules are not armed with their rewards
  sized. The Session panel adds the header: `session_mode` `rules`,
  `task_label` `shaping`, `stage` from the active profile.
- The record is taken at Start, as Phase 3's is. Until WP-4M8d3 freezes the
  shaping values for the recording, a re-arm, Save, Reload or Phase switch
  later in the recording is not in it; those leave rows in the rules event
  file (`task/rules_<id>.csv`: `reward_sized`, `rules_saved`,
  `rules_reloaded`, `profile_changed`).

## Alternatives considered

- **A `rules.armed_at_start` row, with the reward rows null when unarmed** -
  dropped once the owner chose to make Rules Start require Arm (WP-4M8d3): the
  row would always be `true` on the rig.
- **List the code's defaults too, with a new source label** - deferred to
  WP-4M8d1b: the shaping defaults live in each rule type's code (and the
  editor's own display defaults), with no single table to read them from, so
  a copy here would drift; and a new label changes the locked contract.
- **`rules.active_profile` labelled `rules.json` when it equals the file's
  `active_profile`** - rejected by the owner: the dropdown decides either way.
- **Take the limit rows from the loaded copy of `rules.json`** - rejected:
  the limit is fixed from the tab's in-memory profile, which a failed Save can
  leave different from the loaded copy (noted for WP-4M8d3), so the limit in
  force is the true value.

## Consequences

- Every armed shaping bundle from now on has `config/session_settings_used.json`
  beside `config/rules.json`, listed in `config_snapshot.json` with
  `source: null`. Bundles made before this change and unarmed starts have
  none.
- Nothing changes on screen, for the rats, or for a Phase 3 / Cohort 1
  session. The session summary reads this file only for Phase 3 sessions.
- WP-4M8d1b fills the missing fields by giving `rules.json` a table of
  defaults; this core then lists them without change. WP-4M8d3 adds the
  "Tab" rows (source `tab`, no roster rows) and fixes the non-stem control.

## Evidence / links

- Master plan "Bundle config overrides" contract (amended 2026-12-12) and the
  smaller Phase 4 plan's WP-4M8d entry.
- Tests: `host/tests/test_rules_settings.py`,
  `host/tests/test_session_rules_wiring.py`
  (`test_bundle_records_the_shaping_settings_used` and neighbours).
- Related: ADR-0068 (trigger / dispenser split), ADR-0245 (Rules sessions),
  ADR-0263 (reward sized at Arm), ADR-0273 (shaping limit), ADR-0277 (the
  record), ADR-0278 / 0279 (Phase 3 "Settings from").
