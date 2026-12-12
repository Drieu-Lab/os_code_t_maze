# ADR 0275: Cued presets are applied at Arm, shown on the Phase 3 tab and recorded in the bundle

- **Status:** Accepted (the bundle `phase3.json`'s `<key>_field` /
  `<key>_source` record is superseded by ADR-0277)
- **Date:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Affects:** `host/tmaze/ui/phase3_controller.py`,
  `host/tmaze/core/phase3/phase3_config.py` (`with_preset_used`, the
  archive-only `<key>_field` / `<key>_source` keys),
  `host/tmaze/core/phase3/cued_presets.py` (`describe_settings`),
  `host/tmaze/core/cue_calibration.py` (`tone_gains`),
  `host/tmaze/core/session/task_interface.py` (`config_files`),
  `host/tmaze/ui/session_controller.py`, `host/tmaze/ui/rules_view.py`,
  `host/tmaze/ui/records_manager.py` and `host/tmaze/core/records/animals.py`
  (the Roster tab's preset column)
- **Supersedes / Superseded by:** partly superseded by ADR-0277 (the bundle
  record)

## Context

ADR-0274 added per-rat cued presets (a rat's `task_preset` cell in
`animals.json` names a block in `host/phase3_presets.json`) but changed no
screen. This package makes Phase 3 use them. Cohort 1 (600 / 601 / 602, blank
cells) must arm and save exactly what it did before.

The Phase 3 tab already mixes three sources: the roster (reward size, cue
side), the tab's own fields (reward width, cue type, generator...) and
`phase3.json` (tones, probe, session limit, read at launch or Reload). The
roster already wins over the tab for the reward. A preset adds a fourth
source, for the sound, probe and limit. The owner decided how it fits
(2026-12-11, recorded in the smaller Phase 4 plan's WP-4M5b entry).

## Decision

- **Applied at Arm.** Ticking "Arm Phase 3" re-reads the roster and the
  presets file with the other arm-time files (ADR-0248), looks up the rat's
  preset and checks it (`preset_arm_problem`, ADR-0274, now given the loaded
  `cue_calibration.json` gains through `cue_calibration.tone_gains()`). A
  problem undoes the tick with the refusal text and "Phase 3 was not armed.",
  like the other arm refusals. A rat with a blank cell is never refused.
- **Kept for the run.** The preset stays laid over `phase3.json` in memory
  until the run ends: an untick outside a recording ends it; an untick inside
  a recording pauses the run, which keeps its preset until Stop (ADR-0210).
  Re-ticking to resume checks the preset again, against the presets file
  and roster the recording started with but the current `phase3.json` and
  `cue_calibration.json` (owner, 2026-12-11): a refusal leaves the task off
  with the reason shown, and the recording and its preset stay. A
  Reload of `phase3.json` mid-run keeps the preset's values (the session limit
  is re-read live, so it must not fall back to `phase3.json`'s). The armed
  schedule, the cue played, the session limit, the reward sized from
  `daily_water_ml` (ADR-0191) and the noise firmware check (ADR-0222) all read
  the settings with the preset laid over. So a rat sized from daily water
  gets its reward from the preset's trial limit (owner, 2026-12-11); the
  preview line shows that reward before Arm.
- **The preset wins over the tab's cue type**, like the roster's reward. While
  the armed or previewed rat's preset sets the sound, the Tone / AM noise
  buttons are locked and a label beside them says "set by preset 'x': Tone".
  The buttons' own value is never changed: it is what Save writes and what
  the next rat without a preset uses. The same rule holds for any later
  preset setting that has a tab control.
- **Shown.** A line under the cue row. Before Arm it previews the next arm
  for the Animal ID in the box ("Next arm: preset 'x': tones 8000/4000 Hz,
  HIGH = LEFT · probe 10 trials, start in 40-100 · limit 120 trials / 45
  min", "Next arm: no preset (phase3.json)", or "⚠ Next arm will be refused:
  ..."). The preview re-reads both files when the ID or either file changes,
  without stamping them; the arm reads them again. Once armed it shows
  "Preset 'x' (applied at arm): ..." or "Preset: none (phase3.json)". While
  a recording is paused (Arm unticked) it shows the preset the run keeps,
  "Preset 'x' (kept for this recording; re-tick Arm to resume): ...", not a
  preview of an edited file the resumed run would not read. The sequence
  readout and the probe-start line show the preset's values too.
- **Edit notes.** A `phase3.json` change during a recording (a Reload, or a
  tab field) to a value the run's preset sets is noted as "not used: preset
  'x' sets it to <value>" instead of "applied now", so the bundle's notes
  agree with its `config/phase3.json`.
- **Start block.** For a rat with a preset, the presets file joins the files
  stamped at Arm, so editing it after Arm refuses Start with the existing
  "changed since arm - re-arm" message (ADR-0248). For a rat without a preset
  the file is not watched.
- **Recorded.** In the bundle's `config/phase3.json`, each setting the preset
  set holds the value used, with `<key>_field` (what `phase3.json` held; for
  the cue type, the tab's choice) and `<key>_source` (`preset:<name>`), the
  pattern of ADR-0223 / 0243. These keys are archive-only: allowed in a
  bundle copy, refused in the live file. The manifest provenance gets
  `cued_preset` {`name`, `file`, `sha256`} and the presets file is copied to
  `config/phase3_presets.json`, both only for a session with a preset. A task
  hands such extra files to the Session panel through a new task method,
  `config_files()` (`{}` for the Rules tab and when no task is armed). No
  schema or version number changes: a session without a preset writes exactly
  what it did before.
- **Roster tab.** A "preset" column and a drop-down (blank plus the names in
  the presets file; a name not in the file is kept and shown as such) edit
  the cell. The Roster change log now includes `task_preset` and
  `high_tone_is_left`; the second was missing before.

## Alternatives considered

- **Show a stamped preview** (read once and kept until Arm). Rejected by the
  owner: the preview should follow the files as they are.
- **Let the tab's cue type win, or have the preset set the buttons.** The
  first would let a stray click undo the preset; the second would leak the
  preset's sound into Save and into the next rat without a preset (Cohort 1).
- **Copy the presets file into every bundle, or block Start for every rat
  when it changes.** Rejected (owner): only preset sessions depend on it, and
  a Cohort 1 bundle must stay as it was.
- **Bump the manifest or summary version for the new keys.** Not needed: the
  keys are added, never changed, and appear only for preset sessions.
- **Resume a paused run without re-checking its preset.** Would never stop
  a recording on a resume, but would run a rat on values checked against
  files that have since changed. The owner chose to re-check.
- **Size a daily-water reward from `phase3.json`'s limit.** Rejected (owner):
  the reward follows the limit the rat actually runs under.
- **A "Settings from: Files / Tab" switch** instead of per-setting rules.
  Kept for a later package (WP-4M8, after WP-4M5c, before Gate 4-I) so this
  one stays small.

## Consequences

- Cohort 1 is pinned: `host/tests/test_phase3_presets_wiring.py` compares a
  rat without a preset against `host/tests/fixtures/phase3_no_preset_golden.json`,
  captured from the code before this change (armed schedule, cue, limit,
  reward, trial-file header, manifest provenance, bundle `phase3.json`, no
  presets file copy).
- The preview reads `animals.json` and the presets file each time the Animal
  ID or either file changes; both are small.
- Gate 4-I upgrades the live `animals.json` to v6 (ADR-0274); until a cell is
  filled every rat runs on `phase3.json`.

## Evidence / links

- Smaller Phase 4 plan, WP-4M5b entry and its owner decisions (2026-12-11);
  master plan to-do `wp-4m5b-preset-wiring`, new package WP-4M8.
- Tests: `host/tests/test_phase3_presets_wiring.py`,
  `host/tests/test_cued_presets.py` (`TestDescribeSettings`),
  `host/tests/test_phase3_config.py` (preset record keys).
