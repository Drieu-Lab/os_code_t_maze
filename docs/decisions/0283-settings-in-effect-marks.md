# ADR 0283: Settings that had no effect are marked in the settings record; the registry names the cue set that played

- **Status:** Accepted
- **Date:** 2026-12-12
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/settings_used.py`,
  `host/tmaze/core/phase3/settings_source.py`,
  `host/tmaze/core/rules_settings.py`,
  `host/tmaze/core/session/session_registry.py`,
  `host/tmaze/tools/build_session_registry.py`,
  `host/tests/fixtures/phase3_no_preset_golden.json`, `docs/records-schema.md`
- **Supersedes / Superseded by:** amends ADR-0277 (row layout, schema 1 -> 2)
  and ADR-0280 (shaping rows); amends the reason part of ADR-0282's
  decision 5 (no reason field)

## Context

Every bundle's `config/session_settings_used.json` (ADR-0277, 0280) lists
every setting with its value and source, whether or not the setting did
anything that session. Many settings only matter when another one switches
them on. The live `host/phase3.json`, for example, uses the
`intervention_blocks` generator with both kinds of corrective block off, yet
every Cohort 1 record lists `debias_blocks.window = 20`,
`alternation_blocks.min_samples = 8` and so on, and lists the tone pitches
8000 / 4000 Hz although the cue is AM noise. A reader months later could
think those blocks ran or those tones played.

The same problem sits in `session_registry.csv`: it has `high_tone_hz` /
`low_tone_hz` columns, filled with 8000 / 4000 for every AM-noise session,
and no column saying the cue was AM noise. (The trial file's `# cue_stimulus`
header line and the session summary already say which sound played.) A
column per value of each cue type would not scale either: every new cue type
(and the planned Cue 3/4 condition) would add columns.

The owner decided in the WP-4M8d1c chat (2026-12-12):

1. Only a row with no effect carries a field, `"in_effect": false`. Absent
   means in effect, as with the manifest's `cued_preset` `"used"` flag.
2. No reason field (ADR-0282 had said "plus a reason"). The cases are listed
   once, in `docs/records-schema.md`.
3. The record's `schema_version` goes 1 -> 2, so a v1 record means "not
   checked".
4. Every case found in the code is marked, for both tabs (lists below).
5. Shaping's `defaults.min_confidence` / `topup_cooldown_ms` /
   `rearm_refractory_ms` are marked: each rule holds its own copy from load
   (ADR-0282), and the engine reads the rule's copy.
   `global_min_interval_ms` is read from the block and stays in effect.
6. A setting whose own value means "off" (`max_topups` 0, `alt_veto_rate` 0,
   `max_same_run` 0) is not marked, and neither are the settings it makes
   pointless.
7. The registry replaces `high_tone_hz` / `low_tone_hz` with one column,
   `cue_set`: a descriptor word generated from the cue values (not named by
   hand), described in a lookup table the same build writes. The side stays
   in `high_tone_is_left`, outside the word. (This replaced a first answer
   - `cue_stimulus`, `am_fast_hz`, `am_slow_hz` columns - because it would
   add columns for every cue type.)

## Decision

- **`settings_used.mark_not_in_effect(rows, settings)`** adds
  `in_effect: false` to the named rows and no field to the others;
  `SCHEMA_VERSION` = 2. Values and sources are unchanged.
- **Phase 3** (`settings_source.not_in_effect`, applied by `files_settings`
  and `tab_settings`, so both switch positions). Each case follows the code
  that reads the setting:
  - generator `balanced`: every `debias_blocks.*` and
    `alternation_blocks.*` row;
  - generator `debias_blocks`: every `alternation_blocks.*` row, plus
    `debias_blocks.enabled` (that generator always runs the debias blocks)
    and `debias_blocks.alt_veto_rate`;
  - generator `intervention_blocks`: a block's rows other than its
    `enabled` when that block is off, and `alt_veto_rate` unless both
    blocks run (the veto needs both, `intervention_stack`);
  - AM noise: `sequence.high_tone_hz` / `low_tone_hz`; tones:
    `cue.am_fast_hz` / `am_slow_hz`;
  - probe tick off: `probe_blocks.block_len` / `windows`;
  - session limit off: `session_cap.max_minutes`, and `max_trials` unless
    the reward was sized from the daily water (that formula divides by it);
  - `session_cap.water_at_chance_fraction` unless the reward was sized from
    the daily water;
  - `reward.reward_ul` (phase3.json's default volume) when the roster's
    `reward_ul` sized the reward.
  The roster rows are never marked.
- **Shaping** (`rules_settings.not_in_effect_fields` per rule, plus two
  fixed rows):
  - a disabled rule: every row but `enabled`;
  - well rule: `nonstem_reward_prob` unless the credential is `choice`; the
    `debias` row(s) under `choice` (the cap is read only for
    `choice_via_stem` / `clean_loop`); in an active cap, `min` / `max` in
    "fixed" mode and `n` in "uniform" mode; `seed` and `debias.seed` when
    nothing random is drawn (only the non-stem roll under `choice` below 1
    and a "uniform" cap draw use the generator), and `debias.seed` when the
    rule's own `seed` is set. A roll drawn with no rule seed uses
    `debias.seed`, so that row stays in effect even under `choice`, where
    the rest of the block is marked (found in the package's review);
    `first_reward_on` / `first_reward_max_topups` with `first_reward` off;
  - landmark rule: `rearm_refractory_ms` with `rearm_on_exit` off (it then
    never primes again);
  - `defaults.min_confidence`, `defaults.topup_cooldown_ms`,
    `defaults.rearm_refractory_ms`;
  - `animals.daily_water_ml` (no shaping reward or readout uses it).
- **Registry** (`session_registry.py`, schema 6 -> 7): `high_tone_hz` /
  `low_tone_hz` are replaced by `cue_set`, built from the summary's `tones`
  block as the cue type and its two values, HIGH first: `tone_8000_4000`,
  `am_noise_32_2` (`12.5` stays `12.5`). A summary without `cue_stimulus`
  predates AM noise and played tones; no `tones` block (shaping) leaves it
  blank. `high_tone_is_left` stays: HIGH (the fast rate under AM noise,
  ADR-0222) was left.
- **Lookup table** `session_registry_cue_sets.csv`, written by
  `build_session_registry` beside the registry and the tags file, with the
  registry's version line: `cue_set, cue, stimulus, parameter, value`, one
  row per set, cue and parameter, each set listed once. `cue` is the trial
  file's `choice_cue` label (`HIGH` / `LOW`), so trials join to their
  sounds; `parameter` is `tone_hz` for tones, `rate_hz` for AM noise. A new
  cue type or a set of more cues adds rows here, not registry columns.

## Alternatives considered

- **A reason on each marked row** - proposed in WP-4M8d1b's chat; dropped by
  the owner: one list in `docs/records-schema.md` says why, without
  repeating a sentence in every bundle.
- **`in_effect: true` on every other row** - rejected: absent = in effect
  matches the manifest's `"used"` flag, and keeps the unmarked rows as they
  were.
- **Mark settings made pointless by a value that means "off"** (e.g. the
  top-up cooldown when `max_topups` is 0) - rejected by the owner: the value
  already says "off".
- **Columns per cue type** (`cue_stimulus`, `am_fast_hz`, `am_slow_hz`,
  tone pitches blank under AM noise) - built first, then rejected by the
  owner: every new cue type would add columns.
- **One cue-definition header in the registry file, columns saying cue A /
  B** - proposed by the owner and dropped: the registry has one row per
  session across rats and dates whose cues differ (per-rat presets,
  ADR-0274), so one header cannot define them, and it has no trials.
- **A per-session long file** (`session_id, cue, stimulus, parameter, value,
  side`) - works, but repeats the same few sets on hundreds of rows.
- **Words named by hand** in a maintained table - rejected: one more file to
  keep in step, and a session whose sounds are not listed gets no word or a
  wrong one. A readable nickname (e.g. the preset name) can later be an
  extra column of the lookup table without changing the word.
- **The side in the word** - rejected: counterbalanced rats hear the same
  sounds with the sides swapped, which would double the sets.

## Consequences

- Nothing changes for the rats or on screen. Every Cohort 1 record gains 17
  marked rows (19 when the probe tick is off): 7 debias-block and 6
  alternation-block settings, the two tone pitches, the water share and the
  null default volume. The golden fixture was updated on purpose; a test
  shows the marks are its only addition, and the earlier test still checks
  every value against the pre-WP-4M8a copy.
- A shaping record marks `defaults` x3 and `animals.daily_water_ml` always,
  plus per profile: Phase 1 `debias`, `seed`; Phase 2a
  `nonstem_reward_prob`, `seed`, the two first-reward sub-fields; Phase 2b
  `nonstem_reward_prob`, `debias.n`, the two first-reward sub-fields.
- `task_summary` reads values only, so a v2 record summarises as before.
- Two labelling choices made while building, not among the owner's answers
  (both leave a row unmarked, which is harmless): under `choice` with a
  non-stem probability of 0 or below, `seed` counts as in effect (the roll
  is drawn though its result cannot change anything); and under Files a
  null `reward.reward_ul` stays unmarked when the reward came from the
  pulse width.
- The marks follow the code as of this ADR. A change to which setting the
  code reads (e.g. a new generator) must update `not_in_effect` /
  `not_in_effect_fields` in the same change.
- After the registry is rebuilt, `high_tone_hz` / `low_tone_hz` are gone: a
  spreadsheet or script that read them must use `cue_set` and the lookup
  table instead. No program in this repo or the records repo read them.
- The word is part of the records layout: changing how it is built (e.g. a
  value's formatting) renames sets, so it needs a new registry version.

## Evidence / links

- Smaller Phase 4 plan, WP-4M8d1c entry; master plan row 14a4a3, to-do
  `wp-4m8d1c-in-effect-marking`, and the amended "Bundle config overrides"
  contract.
- Code read: `phase3_config.to_trial_config` (generator and `enabled`),
  `intervention_stack._debias_vetoed`, `cue_command.cue_on_command`,
  `session_cap.reward_ul_for_target`, `reward_dispenser.RewardTrigger`,
  `rules_engine.PrimeAndLickTopupRule`, `rules_defaults.complete_rule`.
- Tests: `test_settings_used.py`, `test_settings_source.py`
  (`InEffectTest`), `test_rules_settings.py` (`InEffectTest`),
  `test_phase3_presets_wiring.py`, `test_task_interface.py`,
  `test_session_registry.py` (`TestCueSet`),
  `test_build_session_registry.py`, `test_session_rules_wiring.py`,
  `test_session_phase3_wiring.py`.
- Related: ADR-0222 (AM noise), ADR-0277, ADR-0280, ADR-0282.
