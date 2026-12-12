# ADR 0243: Strict Phase 3 config, a warning for every unreadable settings file, and no tracked-file writes on Start

- **Status:** Accepted (the bundle copy rebuilt from the tab is superseded by
  ADR-0277)
- **Date:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/core/phase3/phase3_config.py` (unknown-key check,
  `reward.min_interval_ms`, `with_cue_mapping_used`, `config_changes`),
  `host/tmaze/core/config_problems.py` (new),
  `host/tmaze/core/reward/reward_dispatcher.py` (per-call gap),
  `host/tmaze/paths.py` (`write_prefs`, unreadable-file reports),
  `host/tmaze/core/cue_calibration.py`, `host/tmaze/core/session/session_meta.py`,
  `host/tmaze/core/session/session_notes.py` (`auto:config_edit`),
  `host/tmaze/ui/phase3_controller.py`, `host/tmaze/ui/session_controller.py`,
  `host/tmaze/ui/rules_view.py`, `host/tmaze/ui/experiment_control.py`,
  `host/tests/`.
- **Supersedes / Superseded by:** Supersedes ADR-0167 (save-on-arm). Builds on
  ADR-0070 (host-owned `phase3.json`), ADR-0072 (per-session `config/` copy),
  ADR-0079 (session metadata), ADR-0186 (per-animal cue mapping), ADR-0210
  (which Phase 3 fields apply live and which at arm), ADR-0223 (the bundle
  records the reward pulse used) and ADR-0248 (re-read at arm, red warning
  line). Partly superseded by ADR-0277 (the bundle copy).
- **Refs:** handover review findings [B-05], [B-06], [B-18] and the cue-mapping
  part of [A-19]; work package WP-1E.

## Context

Four problems, all about settings files.

1. **A typo in `host/phase3.json` was silently ignored.** The loader merges
   the file over built-in defaults, so a misspelt key (`"pulse_msx": 300`)
   simply left the real key at its default. A file that would not parse at
   all made the tab fall back to the defaults too; the error showed only if
   someone pressed Reload. Either way a rat could run a whole session on
   values nobody chose.
2. **Other settings files failed without a word.** `rig_prefs.json` (the
   recordings folder), `recordings_roots.json`, `session_meta.json`,
   `cue_calibration.json` and `rules.json` each fall back to defaults when
   broken. Falling back keeps the rig running, which is right, but nobody was
   told. The arm warning even said "no calibration" when the calibration file
   was really unreadable. `paths.write_prefs` would also overwrite an
   unreadable `rig_prefs.json` with just the new keys, losing the recordings
   folder it still held.
3. **Start wrote git-tracked files.** Save-on-arm (ADR-0167) wrote the Phase 3
   tab's values into `host/phase3.json` at every Start, and Start also wrote
   the trainer / reward type into `host/session_meta.json`. Both files are
   committed, so every session left the working tree dirty, a later
   `git pull` could conflict, and a hand-edit could be overwritten by whatever
   the tab held. Only the reward pulse was rewritten into the bundle's copy;
   the cue mapping actually used (a per-animal `animals.json` value can
   override the file, ADR-0186) was not.
4. **The Rules tab decided Phase 3's reward gap.** Both tasks share one
   reward dispatcher with one minimum gap between rewards (a safety backstop
   against double rewards). Loading a rule set set that gap for Phase 3 too.

## Decision

- **Strict check of the live `phase3.json`.** `validate_phase3_config(cfg,
  strict_keys=True)` rejects any key the code does not know, at every level
  including the `debias_blocks`, `alternation_blocks` and `probe_blocks`
  sub-sections, naming each one. Allowed besides the real keys: the doc keys
  `_schema` / `_note` and the archive-only keys a bundle's own copy carries
  (`reward.pulse_ms_field`, `reward.pulse_ms_source`,
  `sequence.high_tone_is_left_field`, `sequence.high_tone_is_left_source`).
  Only the Phase 3 tab's load of the live file is strict;
  `load_phase3_config` stays tolerant so old bundle copies still read.
- **A bad `phase3.json` blocks arming** (owner decision 2026-12-05). The tab
  shows the defaults but sets an error: ticking Arm is undone with a message,
  the gate stays closed as a backup, the red warning line says why, and
  Save refuses to run (saving then would overwrite the hand-edited schedule
  with the defaults on screen). Fixing the file and pressing Reload clears it.
  A bad Reload **while armed** (owner decision 2026-12-05, after review)
  does not touch the running arm: the last good config stays in place and
  the tab is not reset, so cues and rewards carry on as before (a Restart
  re-plans from those same settings). The error shows in the Reload message
  and on the red line, an `auto:config_edit` note records it, and the next
  arm (untick / re-tick) is refused until the file is fixed and reloaded.
  The bundle's copy, if Start comes after, holds the kept settings.
- **One list of unreadable settings files.** A new pure module,
  `tmaze.core.config_problems`, keeps a list keyed by file name. Each reader
  above reports a file it could not use, with what the rig does instead, and
  clears the report once the file reads cleanly. Experiment Control shows the
  list in one warning half a second after its window opens. The Phase 3 red
  line also shows a `cue_calibration.json` read error instead of the
  misleading "no calibration".
- **`write_prefs` writes safely** (owner decision 2026-12-05): to a temp file
  then swapped in (so a crash cannot leave half a file), and it refuses to
  overwrite a `rig_prefs.json` it could not read. It returns whether it wrote.
- **Start writes no tracked host file.**
  - `persist_live_config` is removed. The bundle's `config/phase3.json` is
    built from the tab's live values (`archived_config`), with the reward
    pulse and the cue mapping actually used plus their sources
    (`with_reward_pulse_used`, new `with_cue_mapping_used`). If a tab field
    holds an invalid value, the loaded file's values are archived and an
    `auto:config_edit` note says so.
  - The sticky trainer and reward type go to the git-ignored
    `host/rig_prefs.json`. `host/session_meta.json` stays as the committed
    defaults; `session_meta.resolve_defaults` lets a non-blank `rig_prefs`
    value win key by key. `session_meta.save_defaults` is removed.
  - Save still writes `host/phase3.json` when the operator presses it.
- **Mid-session edits are noted.** During a session the tab compares its
  values with those at Start on each poll. A change that has held for
  `CONFIG_EDIT_SETTLE_S` (2 s, so typing "150" leaves one note, not three)
  becomes an `auto:config_edit` entry in the session's notes, saying whether
  it applies now or only after Restart / the next arm (ADR-0210). "Now"
  (`LIVE_APPLIED_KEYS`) covers what the running task reads every frame or
  every reward: the four cue-gating tab fields, plus `reward.min_interval_ms`
  and the session cap's `enabled` / `max_trials` / `max_minutes`, which are
  file-only and so change only through a mid-session Reload.
- **Phase 3 has its own reward gap**, `reward.min_interval_ms` in
  `phase3.json`, default 500 ms (the old shared default, so nothing changes
  on the rig). The owner chose a hand-edited `phase3.json` key over a code
  constant: it is shown in the tab's read-only readout ("reward gap N ms"),
  validated as a whole number >= 0, and archived in each bundle.
  `RewardDispatcher.fire` takes an optional per-call `min_interval_ms`; Phase
  3 passes its own and the Rules tab passes its rule set's value. The time of
  the last reward stays shared, so the two tasks still cannot double-fire.

## Alternatives considered

- **Keep save-on-arm but commit `host/phase3.json` less often.** Does not fix
  the dirty tree or the overwritten hand-edits; the bundle copy can be built
  from the live values without touching the file.
- **Pause the cues on a bad mid-session Reload.** Safe, but it would change a
  running session because of a file typo; the owner preferred keeping the
  run on the settings it already had.
- **Warn on unknown keys but still arm.** A warning is easy to miss at the
  start of a session; the typo would still run on a default. Rejected by the
  owner in favour of blocking.
- **Make `load_phase3_config` itself strict.** Would make old bundle copies
  (with archive-only keys, or keys a later version removed) unreadable.
- **A code constant for Phase 3's reward gap.** Simpler, but the owner wanted
  it visible and changeable without a code change, and archived per session.
- **Separate dispatchers per task.** Would lose the shared last-reward time
  that stops Rules and Phase 3 rewarding back to back.

## Consequences

- A typo or broken `phase3.json` now stops Phase 3 arming until fixed. Both
  the dev and live `host/phase3.json` were checked on 2026-12-05 and contain
  no unknown key, so this does not block the rig at the next merge.
- Adding a new `phase3.json` key now means adding it to `default_config()`
  (or the archive-only list); otherwise the strict check rejects it.
- Tab values typed but never Saved are archived in the bundle but are not
  remembered for the next launch (they were, through save-on-arm). Press
  Save to keep them.
- Starting a session leaves `git status` clean in the code repo.
- A mistaken mid-session Reload no longer changes the running session, but
  the rig cannot be re-armed until the file is fixed.
- Not covered (owner decision): settings edited between arm and Start can
  still make the archived config differ from the plan made at arm, and leave
  no note (save-on-arm had the same gap); other config files (e.g. those the
  Records Manager reads) are not yet in the start-up list; the Reward liquid
  field gets no auto-note.
- Also not covered: the Seed field is not part of the tab's collected config,
  so a mid-session seed edit leaves no note (it applies only at the next arm
  anyway). `write_recordings_roots_config` still replaces an unreadable
  existing file (only its `_schema` note is lost). Only Experiment Control
  shows the start-up list; other programs record problems without showing
  them. `derivatives_root.json` was never silent (a missing root raises), and
  its error now includes the read error.

## Evidence / links

- Tests: `host/tests/test_phase3_config.py` (`TestStrictKeys`,
  `TestConfigChanges`, reward gap), `test_config_problems.py`,
  `test_reward_dispatcher.py` (per-call gap), `test_paths.py`,
  `test_paths_roots.py`, `test_cue_calibration.py`, `test_session_meta.py`
  (`TestResolveDefaults`), `test_session_phase3_wiring.py` (no host-file
  writes on Start, an existing host file unchanged byte for byte, bundle copy
  from live cue / generator / debias values and per-animal cue mapping, an
  archived copy dropped back in as the host file loads, typo blocks arming,
  bad Reload mid-session keeps the run and blocks the next arm, Save refuses
  an unusable file, one note
  per mid-session edit, a Reloaded cap limit noted as applied now, Phase 3's
  own reward gap).
- Review (2026-12-05): all 31 real bundle copies of `config/phase3.json` on
  the rig PC load and validate; the dev and live `host/rules.json` both set
  `global_min_interval_ms` to 500, so Phase 3's new 500 ms default changes
  nothing.
- Plan: `wp-1e_config_hygiene` in the handover implementation plan.
