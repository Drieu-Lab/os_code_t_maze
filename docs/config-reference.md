# Config reference

Every settings file the rig reads: what it controls, how to change it, what
happens when it is broken, and which file wins when two disagree. This describes
the code as of Gate 1b (December 2026). For the daily procedure see
[`operator-runbook.md`](operator-runbook.md); for the records files' columns and
schema versions see [`records-schema.md`](records-schema.md).

Paths are relative to the code repo unless they start with `resources:` (the
sibling records repo `os_code_t_maze_resources`, found through the
`OS_CODE_T_MAZE_RESOURCES` environment variable, else the folder next to this
repo; the dev worktree has no "else" and refuses to start without the variable,
ADR-0260). "In the bundle" means a copy is saved in each session's `config/` folder,
so the session records the settings it ran with.

## Experimental preparation in dev (WP-DC04)

This is the new calculation under test, **not yet the screen or Start**.
See [ADR-0289](decisions/0289-prepare-one-session-plan.md).

- `host/phase3.json` declares `reward_liquid: "sucrose_10pct"`,
  `reward.reward_ul: 70` and `reward.port: 2`. In the current Files path
  that explicit default also takes priority over deriving a volume from a
  daily target when the roster volume is blank.
- A blank `task_preset` uses the base procedure. A named cued procedure
  overlays it. Preparation also understands `reward_liquid`, `reward.port`
  and `reward.reward_ul` in a named variant. **Do not add these variant
  fields to an Arm installation:** its older checker refuses them.
- Select the shaping phase explicitly. Each `host/rules.json` profile
  declares `reward_liquid`; each enabled rule supplies its volume and port.
- The prepared plan keeps the roster side and target through edits. The
  target never sizes a reward. Resolve any different old roster volume
  or pulse-only procedure explicitly before use.
- Raw port declarations must match the procedure and a measured curve.
  Use the exact label or token (`10% sucrose` / `sucrose_10pct`, `water`).
  The supplied water row is not measured. Active cues need a measured
  gain of 1–100% for each selected tone or for AM noise, even without a
  preset. Zero mutes the sound and blocks preparation. Inactive sounds
  do not need calibration for this session.
  A missing or unreadable required input cannot reuse a previous read.

### Five pilot procedures (dev preparation only)

These settings are for the new preview and Start workflow, **not legacy
Arm**. See [ADR-0290](decisions/0290-pilot-procedures.md). In dev, edit
the named block between sessions for a lasting change. Keep its key;
`label` is only what people read. Review the affected assignments, run
the tests and verify the variant with `000` before experimental use.
Never edit a finished recording. A session-only difference is supplied
to preparation, not written back to these files.

- `host/rules.json` → `profiles`: `pilot_habituation`, `pilot_guided`,
  `pilot_independent`. Edit `session_limit` separately from `guidance`.
  For example, changing `max_minutes` to 40 does **not** change
  `benchmark_minutes`. Habituation has `training_days` and no count
  limit; Guided and Independent have `benchmark_earned` and
  `benchmark_minutes`. Counts must be positive integers; minutes positive.
  Keep both limit fields for Guided and Independent; use `null` for
  a deliberately unused limit rather than deleting the field.
  In the single rule, `first_reward` switches the free arrival reward;
  `first_reward_max_topups` and `max_topups` are independent counts
  after free and earned rewards respectively (zero means none).
- `host/phase3_presets.json` → `presets`: `pilot_auditory_tones` or
  `pilot_auditory_am`. Select explicitly or by named assignment. A blank
  selection and blank assignment still use `phase3.json`. Keep the active
  sound pair, reward (including `max_topups`), `session_cap` and
  `sequence.probe_blocks` explicit.
  Use `enabled: false` for no probe, **not** an empty window list.
  Keep one `windows` pair (initially `[[40, 100]]`); `block_len` counts
  trials **after** the unrewarded correct trigger. No correction blocks,
  return cue or reward on errors. The animal's side mapping is required.

## How safe is an edit?

| Level | Files | Before the next live rat |
|---|---|---|
| **Safe any time** (through the GUI where one exists) | `resources:records/animal/animals.json` (Roster tab), `host/operators.json`, `host/note_tags.json`, `host/session_ignore.json`, `host/rig_log_categories.json`; in `host/phase3.json`: `session_cap`, `reward.max_topups`, `cue.stimulus`, `probe_blocks.windows`; geometry and cue calibration through their Setup tabs (`zones.json`, `roi_polygon.json`, `landmarks.json`, `rig_scale.json`, `cue_calibration.json`) | Nothing extra. Arm again so the rig re-reads the roster. |
| **Test first** | `host/phase3.json` (`sequence.*`, `debias_blocks`, `alternation_blocks`, tone / AM rates: re-calibrate the speakers if a frequency changes), `host/rules.json`, `host/reward_calibration.csv` (measure with `reward_calibrate`), `host/dlc_head.json`, `host/recordings_roots.json`, `host/derivatives_root.json` | Run `host\run_tests.bat`, then a short session with animal `000` on the empty maze. |
| **Developer review** | `firmware/common/rig_config.h` and the firmware, `host/led_board_layout.json`, `host/dlc_offline.json`, any Python file | A code change with review, then a gate (see [`../AGENTS.md`](../AGENTS.md)). |

## Which setting wins

0. **Files or Tab (Phase 3; the Rules tab has the same switch for
   `rules.json`, see below):** the Phase 3 tab's **Settings from** switch
   decides, for the whole run, whether the values below come from the files
   (**Files**, the default for every new rat) or from the tab's boxes
   (**Tab**: no preset, no roster reward or side, no daily water target).
   Every value is taken at a fresh Arm outside a recording and kept for the
   whole recording; only `reward.min_interval_ms` is read at once (ADR-0279).
   The rest of this list describes Files.
1. **Reward size (pulse width, ms)**, decided when Phase 3 is armed:
   1. the rat's `reward_ul` in `animals.json`, converted to a pulse width with
      the calibration curve;
   2. else `phase3.json` `reward.reward_ul` (the default volume; `null` = not
      set), converted the same way (ADR-0279);
   3. else the rat's `daily_water_ml`, spread over the session cap
      (ADR-0191);
   4. else `phase3.json` `reward.pulse_ms`.

   Under Tab: the tab's **uL** box (converted the same way) or its **Pulse
   (ms)** box, whichever the toggle picks. The curve used is the one for
   `phase3.json` `reward.port` and the Session panel's **Reward** liquid; a
   volume with no measured curve refuses the arm (ADR-0270). `animals.json`
   and `reward_calibration.csv` are re-read at every arm, and **Start
   session** is refused if either changed since (ADR-0248). The reward box
   says which file the reward came from.

   **Rules Shaping**, decided for each enabled rule when **Arm rules** is
   ticked (ADR-0263):
   1. the rat's `reward_ul` in `animals.json`;
   2. else the rule's `reward_ul` in `rules.json` (the shipped profiles: 70);
   3. else the rule's `pulse_ms`, used as typed.

   A volume is converted as for Phase 3, for the rule's port and the
   **Reward** liquid, but only on a measured curve: there is no fallback, the
   arm is refused instead. `daily_water_ml` is not used. Both files are
   re-read at every arm, and **Start session** is refused if either changed
   since, or if the Animal ID is not the rat the rules were armed for.
2. **Which side the high tone means:** the rat's `high_tone_is_left` in
   `animals.json` when it is `true` or `false`; when it is `null`,
   `phase3.json` `sequence.high_tone_is_left`; under Tab, the tab's side
   buttons (Arm is refused with neither selected). Read at arm. The bundle's
   `config/session_settings_used.json` records the value used and where it
   came from (ADR-0277).
3. **The sound sent to the speaker:** the tone frequencies or AM rates in
   `phase3.json`, then `cue_calibration.json` (the frequency actually commanded
   and the volume per tone), then the firmware's limits in `rig_config.h`
   (500-20000 Hz, gain 0-100 %, AM 1-128 Hz). A tone missing from the
   calibration plays at full volume and is named on the red arm line.
4. **Minimum gap between rewards:** Phase 3 uses `phase3.json`
   `reward.min_interval_ms` (500 ms when absent). Rules Shaping uses
   `rules.json` (`defaults.global_min_interval_ms` or the profile's own value).
   Neither affects the other (ADR-0243).
5. **Where sessions are written:** `recordings_base` in `host/rig_prefs.json`
   (set with **Storage...**), else the `TMAZE_RECORDINGS_DIR` environment
   variable, else `C:\Users\Celine\Documents\t-maze_recordings`. Bundles go in
   its `phase3_recordings` subfolder.
6. **Where the Records Manager looks for sessions:** `primary` in
   `host/recordings_roots.json` (`null` = the rig's write folder), plus its
   `archives` list (replaced by `TMAZE_RECORDINGS_ARCHIVES` when that is set).
   **Derived data:** `TMAZE_DERIVATIVES_DIR`, else `host/derivatives_root.json`.
7. **Trainer and Reward defaults on the Session panel:** the last values used,
   kept in `host/rig_prefs.json`, else `host/session_meta.json`. **Start session
   does not write any git-tracked file** (ADR-0243).

## When a file is broken

Since ADR-0243 a settings file that exists but can't be read is never ignored
silently:

- Experiment Control lists it at start-up ("Experiment Control - settings
  files"), with what the rig does instead.
- A broken or mistyped `host/phase3.json` (an unknown key is a typo) stops
  Phase 3 from arming and saving. The Phase 3 tab says why. The same holds
  for `host/rules.json` and the Rules tab (ADR-0282).
- The red line on the Phase 3 tab names an unreadable `animals.json` (the rig
  keeps the roster it had) or `reward_calibration.csv`, and any skipped rows.
- A file that is simply missing usually means "use the defaults" (noted in each
  entry below).

## The files

### Task

**`host/phase3.json`** (tracked; in the bundle). The Phase 3 cued task: reward,
cues, trial sequence, session cap.
- Edit: on the Phase 3 tab, **Save to phase3 defaults** (unarmed only) writes
  every box as shown - reward (uL into `reward.reward_ul`, or ms into
  `reward.pulse_ms` with `reward_ul` set to `null`), top-ups,
  reward-incorrect, cue switches, cue type, AM rates, tone pitches, side
  (`high_tone_is_left`), generator and block settings, probe windows and
  length, session limit - after listing the changes and asking (ADR-0279).
  The rest (`reward.port`, `reward.min_interval_ms`, `sequence.*` limits,
  `seed`, `probe_blocks.enabled`) by hand, then **Reload phase3.json** and arm
  again.
- Strict: unknown keys are refused (they are usually typos). Bundles made
  before WP-4M8a may hold extra `<key>_field` / `<key>_source` keys in their
  copy (ADR-0223 / 0275 / 0276); they are allowed only there.
- `sequence.probe_blocks.enabled` does not decide whether the probe runs:
  the Phase 3 tab's **Probe this session** tick does, for every rat (owner,
  ADR-0276). It is the tick's default for a rat whose preset does not set
  one (ADR-0278, 0279). The probe's window and length still come from this
  file or the rat's preset (or the boxes, under Tab).
- Start never rewrites this file. The bundle's `config/phase3.json` is this
  file as the Phase 3 tab last loaded it (at launch, **Reload** or **Save to
  phase3 defaults**), byte for byte, so a hand edit not yet reloaded is not in
  it. What the session actually ran on - under Files this file, the rat's
  reward and cue side from `animals.json` and its cued preset; under Tab the
  boxes (unsaved ones included); and the probe tick - is listed setting by
  setting, each with its source, in `config/session_settings_used.json`
  (ADR-0277), with `settings_from` saying which (ADR-0279). A change of this
  file during a session is logged as an `auto:config_edit` note saying it
  applies only at the next Arm outside a recording.
- A missing settings record does not mean the defaults ran. Stop and the
  bundle checker use the session's own evidence. Only an identifiable
  [older effective copy](records-schema.md#session_settings_usedjson-v2)
  can supply historical values (ADR-0288).
- `reward.reward_ul` (uL, or `null`): the default reward volume for a rat
  whose roster has no `reward_ul` (ADR-0279); `null` uses `reward.pulse_ms`.
- `reward.port` other than center is untested: the lick top-ups only watch the
  center port.

**`host/phase3_presets.json`** (tracked; in the bundle only for a session with
a preset). Named
[cued presets](glossary.md#preset-cued): for a rat whose roster `task_preset`
cell names one, its values replace the matching `phase3.json` values for that
rat's sessions only. A preset may hold only `cue.stimulus`, `cue.am_fast_hz` /
`am_slow_hz`, `sequence.high_tone_hz` / `low_tone_hz`,
`sequence.probe_blocks.windows` / `block_len` / `enabled` and
`session_cap.enabled` / `max_trials` / `max_minutes`; anything else is refused.
`probe_blocks.enabled` (true / false) is only where the **Probe this session**
tick starts for that rat; the tick decides (ADR-0278). Ships two templates,
`template_tones` (8000 / 4000 Hz) and `template_am_noise` (32 / 2 Hz), both with
probe on, 40-100 / 10 trials and limit 120 trials / 45 min, and one preset each
for rats `600` and `601` (AM noise 32 / 2 Hz, probe on, 40-100 / 10 trials,
limit 120 trials / 60 min: their settings of 2026-12-04 to 12-09), used once
their roster cells name them.
- Edit: by hand. Copy a template, rename it (e.g. after the rat), change its
  values, and dry-run it with animal `000`.
- Read at every Phase 3 arm, with the roster, and checked for the rat in the
  Animal ID box; a problem undoes the tick (refusals: ADR-0274). The preset
  then holds for the run, also through a Reload of `phase3.json`. Under
  Files its values show, greyed, in the tab's boxes; under Tab it is not used
  (the manifest's `cued_preset` says `"used": false`, and the file is still
  copied into the bundle; an edit after Arm then does not block Start;
  ADR-0279).
- An edit after Arm blocks Start until Phase 3 is re-armed, only for a rat
  whose preset is used (Settings from: Files). The tab's preset line previews the next arm and re-reads the
  file when it changes.
- A rat with a blank cell never depends on this file, so a missing or broken
  file cannot stop a Cohort 1 session.

**`host/rules.json`** (tracked; in the bundle, as the rules that ran). The
Phase 1 / 2a / 2b shaping profiles and the Rules minimum reward gap.
- Edit: the Rules editor on the Task tab (**Save to rules.json**, which lists
  the changes and asks first; greyed out while armed or recording) or by hand,
  then **Reload rules.json**.
- **Files or Tab:** the Rules tab's **Settings from** switch decides, for the
  whole run, whether the shaping rules come from this file plus the rat's
  roster `reward_ul` (**Files**, the default for every new rat) or from the
  Rules editor's boxes, unsaved (**Tab**: the roster's reward is not used;
  settings with no box, such as the `defaults` block, still come from this
  file). Everything is taken at a fresh Arm outside a recording and kept for
  the whole recording (ADR-0281).
- What an armed shaping session ran with - the profile picked, its defaults,
  the limit in force, each rule's fields and the reward sized at Arm, plus
  under Files the rat's roster cells - is listed setting by setting, each with
  its source (`tab` for a boxed value under Tab), in the bundle's
  `config/session_settings_used.json` (ADR-0280, ADR-0281). Start needs the
  rules armed, so every shaping bundle has one. The bundle's
  `config/rules.json` is this file byte for byte as the Rules tab last loaded
  or saved it (ADR-0282).
- Each rule type has one table of defaults in
  `host/tmaze/core/rules_defaults.py` (ADR-0282). At load, a field a rule
  leaves out is filled from it (some from the profile's `defaults` block,
  which is laid key by key over the top-level one), so the editor and the
  settings record show the values that run. **Save to rules.json** writes
  every field into every rule; the shipped file is already in that complete
  form.
- Strict: an unknown key is refused (it is usually a typo); the tab has no
  profiles, **Arm rules** is refused, and the start-up list names the file.
  The old names `cooldown_ms` and `prime_on_arrival` are refused too, with the
  new key to use. `min_confidence` belongs only in a landmark rule and in
  `defaults`. Keys starting with `_` are notes and are allowed. A `debias`
  or `defaults` that is not a block `{...}` (e.g. `"debias": "uniform"`) is
  refused; an empty or `null` one means no cap / the file's defaults.
- A rule's reward is `reward_ul` (uL, used when the rat has no roster volume)
  or `pulse_ms` (ms, used only when neither the roster nor the rule gives a
  volume). With both, `reward_ul` wins and the line under **Arm rules** says
  a typed `pulse_ms` was ignored (not the rule type's own width: 300 ms for a
  well rule, 150 ms for a landmark rule). A `reward_ul` that is not above 0
  is refused on save (ADR-0263); an emptied `reward_ul` box saves `null`,
  any other emptied number box is refused.
- `first_reward` on a well rule gives one reward per recording without an
  earned credit, on `first_reward_on` (`well_arrival` or `well_lick`), plus up
  to `first_reward_max_topups` lick top-ups (default 0). Shipped on for
  Phase 1 only (ADR-0272).
- `session_limit` on a profile, `{"max_rewards": N, "max_minutes": M}`, stops
  the rules after N counted rewards (`prime`, `first_reward`,
  `first_reward_topup`; not top-ups or manual presses) or M minutes after
  Session Start; the last reward keeps its lick top-ups. Either side may be left out; no block = no limit. Shipped:
  150 rewards / 45 min on Phase 1, 2a and 2b. Edited in the Rules editor's
  **Session limit** row (an empty box removes that side). Read at Session
  Start: a Save, Reload or Phase switch applies from the next recording. A
  value the rig cannot read is a load error and **Arm rules** is refused
  (ADR-0273).
- Broken: the Rules tab has no profiles and the start-up list names the file.

**`host/cue_calibration.json`** (tracked; in the bundle). Per-tone volume
(`gain_pct`) and the frequency actually commanded, plus the noise volume.
- Edit: Setup tab, **Cue calibration**.
- Missing: every tone at 100 % and its nominal frequency. Broken: the last good
  values are kept and the file is listed at start-up.

**`host/reward_calibration.csv`** (tracked; in the bundle from WP-3C4, beside
the resolved pulse width and its source). Measured dispensed volume per
pulse width, per port and liquid.
- Edit: `python -m tmaze.tools.reward_calibrate` (never with a rat on the maze).
- Bad rows are skipped and named on the red arm line. Re-read at every arm.

**`resources:records/animal/animals.json`** (records repo; not in the bundle;
the rat's resolved values go into `config/animal_state.json` and the trial file
header). The roster: ids and aliases, date of birth, cohort, `active` (untick
when retired: hidden from daily alarms and dropdowns), per-rat cue side
(`high_tone_is_left`), `daily_water_ml`, `reward_ul`; `implanted` and
`tracker_profile` are reserved for the ephys work; `task_preset` names the rat's
cued preset (blank = none; the Roster tab's "cued preset" drop-down). Schema v6 (the live file is upgraded at Gate 4-I),
columns in [`records-schema.md`](records-schema.md).
- Edit: Records Manager, **Roster** tab, then **Commit records**. Older rig code
  keeps fields it doesn't know (ADR-0242), except code from before Gate 1a.
- Read at Session Start (id check) and at every Phase 3 arm.

### Maze geometry and tracking

All tracked and in the bundle; tied to the overhead camera's position, so
redo them if the camera or maze moves.

- **`host/zones.json`**: maze zone outlines. Setup tab, **Maze state**.
- **`host/roi_polygon.json`**: the area the tracker searches. Setup tab,
  **Tracking**.
- **`host/landmarks.json`**: wells and beam positions. Setup tab, **Tracking**.
- **`host/rig_scale.json`**: centimetres per pixel. Rules tab, **Save scale**.

The rat appearance model, the blocker model and background images are saved by
hand from the Tracking tab (git-ignored `host/ratmodels/`). The rat and blocker
models in use are copied into the bundle (`config/model_<name>.npz`,
`config/blocker_model_<name>.npz`) when they were loaded or saved from a file; a
model registered and never saved has no file to copy. When head tracking is on,
`host/head_models/head_net.json` is copied too. The live tracker settings and
both maze-state views (display and the fast one that drives cues) go into
`config/runtime_params.json`.

### Clock sync (board LEDs)

- **`host/led_map.json`** (tracked; in the bundle): where each board LED is in
  the image. Built by `python -m tmaze.tools.sync_fit <bundle> --map` from a
  mapping session ([`mapping-session-runbook.md`](mapping-session-runbook.md));
  rebuild if the board or camera moves.
- **`host/led_board_search.json`** (tracked): the area searched for the board.
  Tracking tab, **Define LED board region**.
- **`host/led_board_layout.json`** (tracked; in the bundle): how many LEDs each beam and lick
  lights. Hand-edit only when the board is rewired (developer review).
- **`host/sync_clock_rate.json`** (tracked; in the bundle): the typical camera-vs-Arduino
  clock drift, written by the sync tools and used to steady short sessions.
  Missing: each session uses its own estimate.

### DeepLabCut

- **`host/dlc_head.json`** (tracked; in the bundle): the live head-tracking helper (which
  Python, which model, crop, likelihood cut-off). Hand-edit. Required when
  **Track head (DLC-Live)** is ticked.
- **`host/dlc_offline.json`** (tracked): the offline DeepLabCut run (Python
  environments, `config.yaml` on `Z:\`, how often to check the rig is closed).
  Hand-edit; unknown keys are dropped.

Both name interpreters under `C:\Users\Celine`. On another account an env of
the same name next to the running one is used instead; anything else is set
in `host/machine_local.json` (below), not by editing these files.

- **`host/machine_local.json`** (**git-ignored**, this PC only, optional): this
  machine's `dlc_head_python`, `dlc_offline_python`,
  `dlc_offline_extra_site_packages` and `avoid_cpus` (the CPU cores the rig
  keeps off; default 10 and 11). These win over the tracked files; any other
  key is refused. Broken or refused keys are listed at start-up. See
  [`day0-setup.md`](day0-setup.md) and
  [ADR-0258](decisions/0258-machine-local-overrides-and-day0.md).

### Storage

- **`host/rig_prefs.json`** (**git-ignored**, this PC only): where the rig
  writes (`recordings_base`), the low-disk warning (`low_disk_warn_gb`, 40 GB
  default), and the remembered Trainer / Reward. Edit with **Storage...** on
  the Session panel. Unreadable: defaults are used, it is listed at start-up,
  and the rig won't overwrite it.
- **`host/recordings_roots.json`** (tracked): where the Records Manager and the
  offline tools look for sessions: `primary` (`null` = the rig's write folder)
  and read-only `archives` (`Z:\Ravi\phase3_recordings`, Cohort 1). Edit with
  the Records Manager's **Browse...** / **Archives...**, then commit.
- **`host/derivatives_root.json`** (tracked): the derived-data folder
  (`Z:\Ravi\derivatives`). Hand-edit and commit. Missing with no
  `TMAZE_DERIVATIVES_DIR`: the DLC tools stop with an error.

### Records and sessions

- **`host/operators.json`** (tracked): initials allowed to save records. Empty
  or missing: the Records Manager won't save.
- **`host/session_meta.json`** (tracked): fallback Trainer / Reward defaults.
  Never written by Start; each bundle gets its own `config/session_meta.json`.
- **`host/note_tags.json`** (tracked): the tag list for session notes; edit in
  the Notes window (**Manage tags**).
- **`host/session_ignore.json`** (tracked): session ids left out of the
  session list, integrity check, `sync_fit --all`, DLC and the training log
  (gate dry runs and test runs recorded without the Bench / Test Run switch,
  which keeps its own runs out without this file; ADR-0254). Hand-edit, commit.
- **`host/rig_log_categories.json`** (created the first time someone edits the
  list; commit it then): the rig-note categories. Records Manager, **Rig log**
  tab, **Edit categories...**. Missing: the built-in list (bug, rig hardware,
  environment, procedure, observation).
- **`host/records_manager.json`** (git-ignored): the Records Manager's own
  window preferences. Written automatically.

### Camera and machine

- **`host/camera_default_acA1300-60gc_21758384.pfs`** (tracked): a saved Basler
  camera setup. Not loaded automatically; **Load .pfs...** on the camera panel
  (locked while recording). The network tuning is applied by the code after
  any load. A loaded `.pfs` is copied into the bundle as `config/pfs_<name>.pfs`;
  either way the camera's exposure, gain, frame-rate setting and pixel format,
  as read off the camera, are saved under `settings.acquisition` in both
  `config/runtime_params.json` (inside `camera`) and
  `video/<id>_camera_stats.json`.
- Set in the code, not in a file (a code change to alter): camera IP / MAC and
  the image rotation (`host/tmaze/ui/camera_view.py`), video encoder threads
  (`H264_THREADS = 4`, ADR-0240), and the processor cores the rig programs stay
  off (`AVOID_CPUS = (10, 11)` in `host/tmaze/core/cpu_policy.py`, ADR-0240).

### Firmware

**`firmware/common/rig_config.h`** (tracked; not in the bundle, but the
bundle's `format.json` and serial file record the firmware's protocol and
commit). Pin map, debounce times, the firmware's own reward default, cue
limits, the serial protocol version. A change needs a re-flash
(`firmware\flash_due.ps1`) and developer review. The host reads the same file
for its pin names, so it must match what is on the Due.
