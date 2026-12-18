# ADR 0325: Gate 4-I upgrades records in place and rolls back to the live commit, not the merge base

- **Status:** Accepted
- **Date:** 2026-12-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `docs/operator-runbook.md` (rollback section, experimenter
  profiles), `host/tests/test_migration_rehearsal.py`; the Gate 4-I procedure
  (master plan row `gate-4-i`)
- **Supersedes / Superseded by:** — (replaces the runbook's `pre-gate-1b`
  rollback instructions, which named a tag that will never exist)

## Context

Gate 4-I moves the live checkout from `b756fd4` (live tip on 2026-12-18) to the
dev branch, which also brings roster schema v7 (ADR-0319), presets (ADR-0274),
the prepared session plan (ADR-0289), pilot procedures, settings records (ADR-0277), registry schema 10 and
experimenter profiles. The design (§11, item 5 "Migration and rollback") requires a
scratch rehearsal before the gate: old rosters saved once and reopened with the
same settings for each animal, legacy values kept, the old reader checked, and
a rollback that keeps everything recorded after the gate.

The runbook's rollback section still said Gate 1b would create `pre-gate-1b`.
Gate 1b was folded into Gate 4-I, so that tag will never exist. The only
existing tag, `pre-gate-1a` (`d404a59`), is older than five live-only commits,
and its Roster save deletes fields it doesn't know.

WP-DC15 rehearsed all of this on scratch (`_dev_scratch\dc15`) with the dev
code and with `b756fd4` extracted by `git archive`. Results:

- **Roster.** v4, v5 and v6 files, each saved once by the current writer,
  become v7 and prepare the same plan for every active rat and every shaping
  procedure: procedure, cue mapping, sound, probe, limits, volume, port, valve
  time and daily target. That covers Cohort 1 (600/601 on their presets, 602
  on `phase3.json`), the AM pilot (24/32 Hz) beside Cohort 1's 2/32 Hz, the
  tones pilot with the opposite mapping, and the three shaping pilots under
  names distinct from the auditory ones. Unknown keys (including nested ones)
  and the hand-edited `_schema` note survive. A retired rat stays retired.
  `b756fd4` loads and saves a v7 file without losing or changing any field,
  also through the Roster tab's own save path (`load_records_for_write`, an
  edit, `write_records`; checked by the independent review), and dev then
  prepares the same plans from the old-saved file.
- **Records files.** The daily log (v5), annotations (v1) and rig log (v1)
  have the same schema and columns in both versions. Old code ignores
  `identity_corrections.csv`.
- **Recordings.** Over old-format and new-format bundles (manifest 7, settings
  v3, including one with a lost and resumed video segment), the dev registry
  build writes schema 10 plus the cue-set lookup, and the old build writes its
  schema 5. Both audits pass the new bundles. A moved copy audits clean
  because streams are found inside the bundle; the message quotes the
  manifest's original path. A missing or corrupt manifest, a missing summary
  and a cut trial log are each flagged by the dev audit; the old audit misses
  the cut log. With two roots, the first-listed copy wins (ADR-0113), so a
  crashed copy listed first hides the good copy's numbers.
- **Workbooks.** `build_daily_log.py --rebuild` and
  `build_session_training_log.py --registry` run on a copy of the scratch
  records with the schema-10 registry.
- **Old tools on new bundles.** Old `sync_fit` rewrites the manifest through
  its own `SessionManifest`, dropping `session_mode`, `session_group`, `test`,
  `epoch`, `ephys`, `video.requested` and `video.segments`. It is the only old
  tool that rewrites a manifest.
- **Old code on new rats.** `b756fd4` has no presets or pilot procedures. It
  would run any rat with `phase3.json` at `b756fd4` (AM 32/2 Hz, probe on).
  Without an explicit `reward_ul` it derives the reward from the daily target:
  66.7 µL for 8 mL, 62.5 µL for 7.5 mL, instead of the presets' 70 µL.
- **Launchers.** Old `start_rig.bat` takes its first argument as the serial
  port, so with `--profile RJ COM3` the broker fails while the Lick Tuner and
  Experiment Control still open, unconnected. `start_records.bat` does not exist at
  `b756fd4`. Old `make_desktop_shortcuts.ps1` (no parameters but the port)
  recreates the profile-less pair.
- **Shortcut sets.** In a scratch git repo on branch `restructure-tmaze` with
  a temporary desktop folder, `make_desktop_shortcuts.ps1` was run with
  `-Profile RJ`, `-Profile GY` and no profile. It made the three pairs with
  `--profile <initials>` in both launchers, and warned that `GY.json` was
  missing. The launcher check refuses GY until the file exists. An RJ profile
  naming the folders in force scans the same roots and finds the same
  sessions. Before the Roster has experimenters, an RJ Start refuses 600 ("no
  experimenter"). After assignment it allows 600 and refuses 701 (GY's). In
  dev, an RJ file naming the live folders is refused by the scratch guard
  (ADR-0259), as intended. A profiled Records Manager reads its own registry
  in `host\data\phase3_recordings\<initials>\`, which is empty until the first
  Generate.
- **Downstream analysis.** The registry takes the reward liquid, procedure and
  session edits from the settings record. The analysis repo's
  `cue_latency._replay_params` still reads `cue.min_confidence` /
  `cue.require_up_stem` from `config/phase3.json`. On a scratch bundle whose
  record says 0.7 / False and whose copy says 0.0 / True, it returned
  0.0 / True ([FW-0108](../future-work.md#fw-0108-the-analysis-repo-reads-the-cue-settings-from-session_settings_usedjson)
  reproduced).

## Decision

1. **Records are upgraded in place by the new code, with no separate
   migration step.** The live roster becomes v7 on its first Roster save after
   the switch. Records written after the gate are never rolled back.
2. **The rollback target is the commit the rig was really running**, tagged
   `pre-gate-4-i` by the gate procedure after rechecking the live tip on the
   day (`b756fd4` on 2026-12-18), not the merge base and not `pre-gate-1a`.
   Switching to it restores the tracked settings with the code.
3. **Untracked settings are backed up to a dated folder before the gate and
   left in place on rollback**: `host/rig_prefs.json`,
   `host/records_manager.json`, `host/machine_local.json`, `host/ratmodels/`,
   `host/head_models/dlc/` and `host/data/`. Both versions read the prefs
   files key by key. The backup is for a broken file, not a routine restore.
4. **While rolled back:** Cohort 1 rats only; no `sync_fit` or Fit pending on
   post-gate sessions; recreate the profile-less shortcuts with the old script
   and leave the profiled ones unused; run Generate once. On return, rerun the
   shortcut script with and without `-Profile` and Generate in each Records
   Manager.
5. **Gate 4-I step (1)'s check presses Generate in RJ's Records Manager first**,
   then compares its session list with the one before.
6. **WP-DC15 stays open until FW-0108 is fixed in `drieu_lab_analysis` and the
   scratch reproduction gives the record's values** (owner, 2026-12-18).

## Alternatives considered

- **Roll back to the merge base or `pre-gate-1a`.** That would drop five
  live-only commits (desktop shortcuts, DLC frame picking and overlay, head
  plausibility), and `pre-gate-1a`'s Roster save deletes `cohort` / `active`.
- **A one-off migration script before the switch.** It would duplicate
  `write_records` and add a step that could leave records half-converted. The
  writer already upgrades directly and keeps unknown keys (ADR-0242).
- **Restore untracked settings from backup on every rollback.** It would
  overwrite choices made after the gate (recordings folder, trainer) with no
  benefit, because the old code reads the current files.
- **Make the old launcher accept `--profile`.** That would change the code we
  roll back to, which defeats the point of rolling back.
- **Let Cohort 2 rats run on rolled-back code.** Their sound, probe and reward
  would silently differ from their protocol.

## Consequences

- Rolling back keeps every record and allows Cohort 1 to continue as it was
  on 2026-12-18. Cohort 2 waits for the roll-forward.
- The restrictions live in the runbook and are not enforced by the old code.
  An operator who ignores them can damage post-gate manifests (`sync_fit`) or
  run a Cohort 2 rat on Cohort 1 settings.
- Restore order matters with several roots: the first-listed copy of a session
  wins, so a damaged copy must be replaced by the good one, or the good one
  must sit in a root listed before it.
- `test_migration_rehearsal.py` keeps the roster part of this rehearsal
  running. The old-code and edge-case checks were one-off scratch runs; repeat
  them if another gate takes place.

## Evidence / links

- Dev base `8be1452`; live `b756fd4` (still the live tip on 2026-12-18).
- Scratch scripts and logs in `_dev_scratch\dc15\`: `rehearse.py`
  (`dev2.log`, `old.log`), `edge2.py` (`edge2_dev.log`, `edge2_old.log`),
  `shortcuts.py` (`shortcuts.log`), `profile_roots.py`
  (`profile_roots.log`), `fw0108_repro.py`.
- `host/tests/test_migration_rehearsal.py` (5 tests).
- Related: ADR-0113 (several roots), ADR-0242 (unknown roster keys),
  ADR-0259 (dev isolation), ADR-0274 (presets), ADR-0277 (settings record),
  ADR-0289 (prepared plan), ADR-0319 (experimenter profiles), FW-0108.
