# ADR 0282: One table of defaults per shaping rule type; `rules.json` is loaded complete and checked strictly

- **Status:** Accepted
- **Date:** 2026-12-12
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/rules_defaults.py` (new),
  `host/tmaze/core/rules_engine.py` (`resolve_rule_rewards`,
  `set_rule_debias`), `host/tmaze/core/reward/reward_dispenser.py` (seed),
  `host/tmaze/ui/rules_view.py` (load, editor, Save, bundle copy),
  `host/rules.json`, `host/tmaze/core/rules_settings.py` (docstring),
  `docs/records-schema.md`, `docs/config-reference.md`
- **Supersedes / Superseded by:** partly supersedes ADR-0280 (a left-out
  field had no row; the bundle's `rules.json` was the loaded rules re-written
  with the profile in use)

## Context

A shaping rule in `host/rules.json` may leave fields out. The default then
used came from four places that did not agree on paper: each rule type's
constructor (`params.get(key, default)` in `rules_engine.py` and the reward
trigger / dispenser), the file's `defaults` block, a profile's own `defaults`
block (which *replaced* the top-level one), and the Rules editor's own display
values (it showed a guess for an empty field). So the settings record
(`session_settings_used.json`, ADR-0280) had no row for a left-out field, the
editor could show a value that was not the one running, and a misspelt key was
silently ignored (it then ran on the default). Phase 3 already refuses unknown
keys (ADR-0243).

Checked in the code (2026-12-12): no reader takes the profile from a bundle's
`config/rules.json` (the profile that ran is the record's
`rules.active_profile` row); `min_confidence` is read only by the landmark
rule, so the three well rules' `min_confidence: 0.5` in `host/rules.json` did
nothing; the old keys `cooldown_ms` and `prime_on_arrival` are still
translated by the engine.

The owner decided in the WP-4M8d1b chat (2026-12-12):

1. A value filled from the table is labelled `rules.json`, as Phase 3 labels
   its filled-in values. This also covers the rule type's own width (300 ms)
   recorded for a rule with neither a volume nor a width.
2. The bundle's `config/rules.json` is the file byte for byte as last loaded
   or saved, as ADR-0277 did for `phase3.json`.
3. Delete the unused `min_confidence` from the three well rules; the strict
   check refuses it there.
4. Save writes every field into every rule, including the values inherited
   from the `defaults` block.
5. Marking settings that had no effect (`in_effect: false` plus a reason) in
   both tabs' records is a separate package, WP-4M8d1c. Nothing here.
6. The zone tracker's hard-coded tuning goes to the backlog (FW-0110).
7. The complete form of `host/rules.json` is committed here.
8. The strict check refuses the old names `cooldown_ms` and
   `prime_on_arrival` in the live file, naming the new key; loading still
   translates them (old bundles, tests).

## Decision

- **New pure core `host/tmaze/core/rules_defaults.py`**: one table per rule
  type, in field order, each entry a constant, `FromDefaults(key)` (taken
  from the profile's defaults) or `REQUIRED`.
  - Well rule (`well_reward_with_excursion`): `enabled` true, `credential`
    `choice`, `nonstem_reward_prob` 1.0, `prime_on` `well_arrival`, `port` 2,
    `reward_ul` null, `pulse_ms` 300, `max_topups` 3, `lick_debounce_ms` 150,
    `topup_cooldown_ms` from defaults, `seed` null, `debias` null,
    `first_reward` false, `first_reward_on` `well_arrival`,
    `first_reward_max_topups` 0.
  - Landmark rule (`prime_and_lick_topup`): `enabled` true, `landmark` /
    `radius_cm` / `port` required, `reward_ul` null, `pulse_ms` 150,
    `max_topups` 2, `min_confidence`, `topup_cooldown_ms` and
    `rearm_refractory_ms` from defaults, `lick_debounce_ms` 150,
    `rearm_on_exit` true.
  - Defaults block: `min_confidence` 0.5, `topup_cooldown_ms` 500,
    `rearm_refractory_ms` 5000, `global_min_interval_ms` 500.
  - Debias block (when present): `mode` `fixed`, `n` 3, `min` 3, `max` 5,
    `seed` null. Absent or empty `debias` = null = no cap.

  The values are the constructors' own, unchanged; a test holds the two
  equal, so the engine needs no change to keep behaving the same.
- **Completing** (`complete_rules_config`, at every load): old keys are
  translated first; each rule is laid over its table (`id`, `template`, then
  the table's order, then any other key); the defaults are the table's, then
  the file's top-level block, then the profile's own block, key by key. The
  completed copy is what the engine, the editor and the settings record use.
- **Strict check** (`check_unknown_keys`), only for the live
  `host/rules.json`: an unknown key anywhere (top level, profile, defaults,
  rule, debias) refuses the file with its path
  (`profiles.phase1.rules.p1_well_choice.max_topup`), and an old name also
  says the new key. The tab then has no profiles, **Arm rules** is refused
  and the start-up list names the file (as for any broken settings file,
  ADR-0271). Keys starting with `_` are notes.
- **A `debias` or `defaults` that is not a block** (e.g. `"debias":
  "uniform"`, `[3, 5]`, `3`; `"defaults": "oops"`) is refused by the
  completing step itself, so in every file, as building the rule refused it
  before. An empty value (absent, null, `{}`, `""`, `[]`, 0) still means no
  cap / the file's defaults, as before. Found in the package's review: a
  first version turned any such value into "no cap", which would have
  silently removed Phase 2b's anti-bias cap on a typo.
- **Engine**: the "pulse_ms ignored" note beside a volume is given only for
  a typed width, not the rule type's own (now always written). `seed: null`
  in a well rule falls back to the debias block's seed, as an absent seed
  did. `set_rule_debias("none")` writes `debias: null`; switching mode keeps
  the block's seed and the other mode's numbers.
- **Rules tab**: the editor shows the completed values (no display guesses);
  Save writes complete rules; an emptied `reward_ul` box saves null, any other
  emptied number box is refused. The bundle's `config/rules.json` is the bytes
  last loaded or saved.
- **`host/rules.json`** is committed in the complete form, without the well
  rules' `min_confidence`.

## Alternatives considered

- **A new source label (e.g. `default`) for table-filled values** - rejected
  by the owner: Phase 3 labels its filled-in values with the file, and a new
  label would change the locked settings-record contract.
- **Keep the re-written bundle copy with `active_profile` set** - rejected:
  the record now names the profile, and a byte-for-byte copy can be checked
  against the file's history, as for `phase3.json`.
- **Keep accepting the old names / the well rules' `min_confidence`
  silently** - rejected: a key that does nothing reads as a setting that
  does something.
- **Fill only at Save, not at load** - rejected: a hand-edited file would
  still run on unseen values until someone saved it.

## Consequences

- Nothing changes for the rats: the acceptance test drives the same scripted
  path through the old shipped file and the committed complete file, for
  Phase 1, 2a and 2b, with the same random generator, and gets the same
  rewards and the same rule events. Phase 3 and Cohort 1 sessions do not read
  `rules.json`'s rules.
- The settings record of a shaping session lists every field of each rule;
  records made before this change lack the left-out ones.
- `host/rules.json`'s fingerprint changes, so a comparison with a bundle made
  before Gate 4-I shows a changed `rules.json` (added to that gate's list).
- A hand edit with a typo or an old name now stops the Rules tab from arming
  until it is fixed and reloaded.
- A profile's own `defaults` block now only overrides the keys it names (no
  shipped profile has one).
- Two editor choices made while building, not among the owner's answers
  (neither changes a reward or a side; both change what the operator sees):
  the reward line no longer says "pulse_ms 300 ignored" for the rule type's
  own width, although the editor now shows 300 in the Pulse box beside a
  volume (the box still does nothing while a volume is set; the reward line
  shows the real width, e.g. "Reward 70 uL = 365 ms"); and Save refuses an
  emptied number box other than the volume. Like any failed Save, the edits
  before the refusal stay in memory (the problem noted for WP-4M8d3).
- If someone presses **Save to rules.json** on the live rig before Gate
  4-I, the old code writes the well rules' `min_confidence` back, and after
  the merge the strict check refuses the file, so Rules will not arm until
  it is restored (`git checkout -- host/rules.json`). This turns the known
  "Save on the rig collides with the next gate" problem into a refusal; the
  Gate 4-I docs commit covers it.
- Follow-ups: WP-4M8d1c (mark settings that had no effect); FW-0110 (a
  settings file for the zone tracker).

## Evidence / links

- Smaller Phase 4 plan, WP-4M8d entry (WP-4M8d1b decisions); master plan row
  14a4a3 and to-do `wp-4m8d1b-rules-defaults-table`.
- Tests: `host/tests/test_rules_defaults.py` (tables equal the constructors,
  completing, strict check, the committed file, same reward decisions),
  `host/tests/test_rules_reward_ul.py`, `host/tests/test_rules_editor.py`,
  `host/tests/test_session_rules_wiring.py` (bundle bytes, complete record
  rows, unknown key refuses Arm, editor values, Save).
- Related: ADR-0068 (trigger / dispenser), ADR-0243 (strict `phase3.json`),
  ADR-0263 (reward sized at Arm), ADR-0271 (start-up list), ADR-0277 (byte copy
  of `phase3.json`), ADR-0280 (shaping settings record).
