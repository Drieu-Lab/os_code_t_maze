# ADR 0277: The bundle lists the settings used in `session_settings_used.json`

- **Status:** Accepted
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/session/settings_used.py` (new),
  `host/tmaze/core/phase3/phase3_config.py` (`config_from_bytes`, `TAB_KEYS`,
  `settings_rows`; the `with_*_used` helpers and `PROBE_TICK_SOURCE` removed),
  `host/tmaze/core/session/session_config.py` (byte copies, files made for the
  session), `host/tmaze/core/session/task_interface.py` (`settings_used`),
  `host/tmaze/core/session/task_summary.py`, `host/tmaze/ui/phase3_controller.py`,
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/rules_view.py`
- **Supersedes / Superseded by:** supersedes the bundle-copy parts of ADR-0223
  (pulse used), ADR-0243 (the copy rebuilt from the tab), ADR-0275 (preset
  `<key>_field` / `<key>_source`) and ADR-0276 (`probe_blocks.enabled_field` /
  `enabled_source`). Their other decisions stand.

## Context

Until now the bundle's `config/phase3.json` was not a copy of a file. At Start
the Phase 3 tab rebuilt it from its live values, then wrote into it what the
run used instead of the file: the rat's reward pulse (ADR-0223), the rat's cue
side, a cued preset's values (ADR-0275) and the probe tick (ADR-0276), each as
the value used plus a `<key>_field` (the file's value) and a `<key>_source`
key. Four packages each added their own pair of keys. The result was a file
that looked like `phase3.json` but was neither the file nor a clear list of
what ran, and the strict key check had to allow those extra keys in bundles
only.

WP-4M8 (the "Settings from: Files / Tab" switch) needs one clear record of
what a session ran on and where each value came from. The master plan's
"Bundle config overrides" contract asks for a separate record; WP-4M8a builds
it with no screen change and nothing different for the rats.

The owner decided in the WP-4M8a chat (2026-12-11):

1. Every value the Phase 3 tab holds has the source `tab`, always: Pulse ms,
   top-ups, reward on a wrong choice, the cue ticks, min confidence, Tone / AM
   noise, the generator, the bias and alternation block boxes, the probe tick.
2. The bundle's `config/phase3.json` is the file as the tab loaded it (at
   launch, the last Reload or the last Save), copied byte for byte.
3. Two extra rows, `animals.reward_ul` and `animals.daily_water_ml` (source
   `animals.json`), `null` when the cell is blank. The seed has no row.
4. One commit for the package.
5. The header has six fields: `schema_version` (1), `session_id`,
   `session_mode`, `stage`, `task_label`, `settings_from`.

## Decision

- **A new bundle file, `config/session_settings_used.json`**, written at
  Start for a Phase 3 session: the six header fields, then `settings`, a list
  of `{setting, value, source}` rows. `setting` is the dotted path in
  `phase3.json` (in the file's order) plus the two roster rows. `source` is
  `tab`, `animals.json`, `preset:<name>` or `phase3.json`. When one key has
  several candidates, a preset wins, then the rat's reward and cue side, then
  the tab, then the file. The rows come from the pure
  `phase3_config.settings_rows`; the header and the reader live in
  `core/session/settings_used.py`. The record is listed in
  `config_snapshot.json` like the copies, with `source: null`.
- **`settings_from` is `files`** for now. WP-4M8c adds `tab` when the switch
  exists. The source `tab` already appears with `files`, because those values
  are the tab's whichever way it was set (owner decision 1).
- **`config/phase3.json` is the file as loaded**, kept as bytes by the tab at
  each successful load and after a Save, and written unchanged. A hand edit
  not yet reloaded is therefore not in the bundle (it did not run either).
  A failed Reload that keeps the old settings keeps the old bytes. When the
  tab has no usable config the bundle gets the plain disk copy, as before.
  Limit (unchanged from the old rebuilt copy): a Reload or a tab edit after
  Arm and before Start reaches both files, but the values fixed at Arm (tone
  pitches, block size, probe window, ...) keep their armed values until the
  next Arm, so for those keys the bundle can name a value the run did not
  use.
- **The Session panel adds the header.** The task (`SessionTask.settings_used`)
  returns `settings_from` and the rows; the panel adds the session id, mode
  and the stage it wrote into `session_meta.json`. Rules Shaping returns
  `None` and writes no record until WP-4M8d.
- **An invalid tab value at Start** (e.g. min errors above the window) is
  handled as before: the record lists the loaded file's values with source
  `phase3.json` and an `auto:config_edit` note says so.
- **Readers.** `task_summary.task_params_from_bundle` reads the new record and
  falls back to `config/phase3.json` for bundles made before WP-4M8a. The
  strict check still allows the old `<key>_field` / `<key>_source` keys in
  those older copies.
- No version number changes: the manifest, `session_meta.json`, the summary
  and `format.json` are as they were.

## Alternatives considered

- **Keep the rebuilt copy and add the record beside it.** Two places would say
  what ran, and they could disagree. Not chosen.
- **Copy the disk file at Start.** A file edited after the last Reload would
  be recorded although the run never used it. The owner chose the file as
  loaded.
- **Source `tab` only for values changed in the tab.** Would need the tab to
  track edits and would change meaning when WP-4M8c adds the switch. The owner
  chose `tab` always.
- **Leave out the roster rows.** The reward volume and daily water target are
  what the pulse was sized from; without them a reader has to open the
  roster of that day. Owner chose to list them, `null` when blank.
- **A row for the seed.** The seed drawn for the run is in the trial-file
  header already; the file's `null` would mislead. No row.

## Consequences

- A Cohort 1 session (no preset) runs exactly as before: the armed schedule,
  cue, limit, reward, trial-file header and manifest are unchanged.
  `host/tests/fixtures/phase3_no_preset_golden.json` was updated on purpose:
  `outputs.bundle_phase3` is now the input file unchanged, `outputs.settings_used`
  lists the rows, and the old rebuilt copy is kept as
  `bundle_phase3_before_wp4m8a`. `test_the_settings_used_hold_the_values_of_the_old_copy`
  checks that every row's value equals the old copy's value at that key, and
  that every old value has its row (apart from the dropped `_field` /
  `_source` keys and the seed).
- Anyone reading `config/phase3.json` from a new bundle to learn what ran must
  read `session_settings_used.json` instead (or use
  `task_params_from_bundle`). The most visible case today: `host/phase3.json`
  has the probe on, so a session with the "Probe this session" tick off has a
  copy saying the probe was on, while the record says off (until WP-4M8b sets
  the file's value to off).
- The offline analysis repo reads two tab values, `cue.min_confidence` and
  `cue.require_up_stem`, from that copy (`cue_latency._replay_params`). They
  differ from the record only when the tab was changed and not saved before
  Start. Moving that reader to the record is FW-0108.
- The reward row's source is `animals.json` whether the pulse was sized from
  `reward_ul` or from `daily_water_ml` (the old copy said
  `animals.json:reward_ul` / `:daily_water_ml`). The two cases are still told
  apart by the `animals.reward_ul` row (blank in the second), and the
  manifest's `reward_policy` keeps the full text.
- If building the record fails at Start, the error is shown on the Session
  panel, no record is written, and the summary falls back to the copy.
- For a session with a cued preset, the summary's `params` blocks no longer
  carry the preset's `<key>_field` / `<key>_source` keys (the old copy put
  them there). No preset session has run on the rig yet.
- The bundle `phase3.json`'s index entry is marked `rewritten: true`, as it
  was: it is the loaded bytes, not a fresh read of the disk file.
- Adding a Phase 3 tab control means adding its key to `TAB_KEYS`;
  `test_tab_keys_list_every_value_the_tab_folds_in` fails until it is.
- `host/tests/test_session_bench_wiring.py` now collects garbage at the start
  of each test: with this change the full run aborted there
  ("Tcl_AsyncDelete"), when Tk objects left by earlier suites were freed on a
  session's worker thread. The same fix as `test_tracker_view_options`.

## Evidence / links

- Smaller Phase 4 plan, WP-4M8a entry and its owner decisions (2026-12-11);
  master plan "Bundle config overrides" contract (amended the same day) and
  to-do `wp-4m8a-settings-record`.
- Tests: `host/tests/test_settings_used.py`, `host/tests/test_phase3_config.py`
  (`TestSettingsRows`), `host/tests/test_session_config.py` (byte copy, file
  made for the session), `host/tests/test_task_interface.py` (old and new
  layouts summarise alike), `host/tests/test_session_phase3_wiring.py`,
  `host/tests/test_phase3_presets_wiring.py` (the Cohort 1 golden
  comparison), `host/tests/test_session_rules_wiring.py`.
- Docs: `docs/records-schema.md` (`session_settings_used.json` (v1)),
  `docs/config-reference.md` (`host/phase3.json`).
