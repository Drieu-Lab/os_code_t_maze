# Config reference

Every settings file the rig reads: what it controls, how to change it, what
happens when it is broken, and which file wins when two disagree. This describes
the dev checkout (December 2026), not approval for live use. For the daily procedure see
[`operator-runbook.md`](operator-runbook.md); for the records files' columns and
schema versions see [`records-schema.md`](records-schema.md).

Paths are relative to the code repo unless they start with `resources:` (the
sibling records repo `os_code_t_maze_resources`, found through the
`OS_CODE_T_MAZE_RESOURCES` environment variable, else the folder next to this
repo; the dev worktree has no "else" and refuses to start without the variable,
ADR-0260). "In the bundle" means a copy is saved in each session's `config/` folder,
so the session records the settings it ran with.

## Experimental preparation in dev (WP-DC04)

Both [shaping](decisions/0293-shaping-preview.md) and
[cued](decisions/0294-prepared-cued-session.md) use the same prepared
settings for preview and recording. Only [Start session](decisions/0299-start-only-activation.md)
activates the selected task, after confirming the recording.

At [Start](decisions/0295-recheck-session-preview.md) and after each
confirmation, both tasks read the current inputs again. Changing even a
calibration that gives the same rounded duration requires another review.
This check keeps the preview's seed and compares the original schedule,
not later adaptations. A missing or reassigned animal invalidates session
edits before unfinished numbers are parsed. Correcting a number for the
same animal and procedure keeps the other edits.

- `host/phase3.json` declares `reward_liquid: "sucrose_10pct"`,
  `reward.reward_ul: 70` and `reward.port: 2` (center).
- The Task tab's **Procedure** list selects `phase3.json` alone
  (**Cued: Standard**) or a stable key in `host/phase3_presets.json`,
  chosen afresh for every session; the animal's `task_preset` never
  selects it ([ADR-0332](decisions/0332-fresh-procedure-choice.md)).
  An unknown key is an error, not a blank assignment.
- Select the shaping phase explicitly. Each `host/rules.json` profile
  declares `reward_liquid`; each enabled rule supplies its volume and port.
- The prepared plan keeps the roster side and target through edits. The
  target never sizes a reward. Resolve any different old roster volume
  or pulse-only procedure explicitly before use.
- The liquid in R2 of each rewarded port (Task tab, **Liquids...**,
  [ADR-0306](decisions/0306-declare-the-liquid-in-each-reward-valve.md))
  must match the procedure and a measured R2 curve. The grid holds the
  exact label (`10% sucrose`, `water`) or empty.
  The supplied water row is not measured. Active cues need a measured
  gain of 1–100% for each selected tone or for AM noise, even without a
  preset. Zero mutes the sound and blocks preparation. Inactive sounds
  do not need calibration for this session.
  A missing or unreadable required input cannot reuse a previous read.

### Five pilot procedures (dev preparation only)

All five pilots are selectable in dev. See
[ADR-0290](decisions/0290-pilot-procedures.md). In dev, edit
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
  after free and earned rewards respectively. Both are **1** for
  `pilot_habituation` and **0** for `pilot_guided` and `pilot_independent`.
  One allows a single extra delivery per rewarded visit, not per lick
  ([ADR-0326](decisions/0326-cohort-2-pilot-defaults.md)).
- `host/phase3_presets.json` → `presets`: `pilot_auditory_tones` or
  `pilot_auditory_am`. The tones are 4 and 8 kHz; the AM rates are
  2 Hz (slow) and 32 Hz (fast), as in Cohort 1. Use the pilot key to
  keep its own procedure and probe settings. Select it in the Task tab's
  **Procedure** list for each session. Keep the active
  sound pair, reward (including `max_topups`), `session_cap` and
  `sequence.probe_blocks` explicit.
  Use `enabled: false` for no probe, **not** an empty window list.
  Keep one `windows` pair (initially `[[40, 100]]`); `block_len` counts
  trials **after** the unrewarded correct trigger. No correction blocks,
  return cue or reward on errors. The animal's side mapping is required.

**To keep two versions of an auditory pilot:** in `phase3_presets.json`,
copy the **whole** pilot block under `presets` to a new, unique key
(e.g. `am_short`). Give it a nonempty `label` and add
`"pilot_type": "pilot_auditory_am"` for the AM copy or
`"pilot_type": "pilot_auditory_tones"` for tones. Change only the intended
values, e.g. `session_cap.max_minutes`. `pilot_type` selects the checks,
not a link to the original. Keep the original unchanged. Reload, select the
new key with `000` and check both sides. To note it as one animal's usual
procedure, choose that key in **Records Manager → Roster → cued preset**,
set its cue mapping and save. The roster key is a record for people and for
the affected-animals list of **Save shared**; the Task tab neither shows nor
uses it, so still choose the procedure there each session (ADR-0332).

## How safe is an edit?

| Level | Files | Before the next live rat |
|---|---|---|
| **Between sessions** (through the GUI where one exists) | `resources:records/animal/animals.json` (Roster tab), `host/operators.json`, `host/note_tags.json`, `host/session_ignore.json`, `host/rig_log_categories.json`; geometry and cue calibration through their Setup tabs (`zones.json`, `roi_polygon.json`, `landmarks.json`, `rig_scale.json`, `cue_calibration.json`) | Check the preview before pressing Start. |
| **Test first** | `host/phase3.json`, `host/phase3_presets.json` (re-calibrate the speakers if a frequency changes), `host/rules.json`, `host/reward_calibration.csv` (measure with `reward_calibrate`), `host/dlc_head.json`, `host/recordings_roots.json`, `host/derivatives_root.json` | Run `host\run_tests.bat`, then a short session with animal `000` on the empty maze. |
| **Developer review** | `firmware/common/rig_config.h` and the firmware, `host/led_board_layout.json`, `host/dlc_offline.json`, any Python file | A code change with review, then a gate (see [`../AGENTS.md`](../AGENTS.md)). |

## Which setting wins

1. **Reward:** the selected shaping rule or cued procedure supplies the
   usual `reward_ul`. An old roster volume must match that **usual** value,
   even if **Edit this session** changes today's volume. The measured
   curve for the port's R2 valve and its declared liquid supplies `pulse_ms`
   (70 µL gives 365 ms on the supplied center sucrose curve). Never use a
   typed width, `daily_water_ml` or `water_at_chance_fraction` to size a
   prepared reward. Check the **Task reward** line and **Liquids...**
   against what is physically loaded.
   Changing a field or calibration after Start cannot resize a running reward.
2. **HIGH tone / FAST noise side:** `animals.json` `high_tone_is_left`
   wins. A named procedure requires that mapping. Only the base procedure
   can fall back to `phase3.json` `sequence.high_tone_is_left` when unset.
   The explicit left/right choice is for dummy `000` only, never an
   override for a real animal.
3. **Sound:** start with `phase3.json`, apply the selected preset, then
   permitted session edits. `cue_calibration.json` supplies the commanded
   frequencies and gains for tones or the AM gain. Start keeps these values
   with the prepared schedule through Stop. Missing active calibration
   blocks preparation; there is no full-volume fallback.
4. **Minimum gap between rewards:** Phase 3 uses `phase3.json`
   `reward.min_interval_ms` (500 ms when absent). Rules Shaping uses
   `rules.json` (`defaults.global_min_interval_ms` or the profile's own value).
   Neither affects the other (ADR-0243).
5. **Where sessions are written:** under an
   [experimenter profile](#experimenter-profiles), its `recordings_base`.
   Otherwise `recordings_base` in `host/rig_prefs.json` (set with
   **Storage...**), else the `TMAZE_RECORDINGS_DIR` environment variable, else
   `C:\Users\Celine\Documents\t-maze_recordings`. Bundles go in its
   `phase3_recordings` subfolder.
6. **Where the Records Manager looks for sessions:** `primary` in
   `host/recordings_roots.json` (`null` = the rig's write folder), then the
   write folder if different, then `archives` in order. The first copy
   of a session ID wins without comparison ([manual check](operator-runbook.md#7-stop)).
   Under an experimenter profile, the profile's
   `scan_primary` and `archives` replace both. `TMAZE_RECORDINGS_ARCHIVES`
   replaces the archives in either case.
   **Derived data:** `TMAZE_DERIVATIVES_DIR`, else `host/derivatives_root.json`.
7. **Trainer** defaults to the experimenter profile when launched with one.
   Otherwise Trainer, and always **Liquids...**, use `host/rig_prefs.json`.
   `host/session_meta.json` supplies fallback trainer
   and legacy center R2 defaults, not a task reward override. **Start session
   does not write any git-tracked file** (ADR-0243).

## When a file is broken

Since ADR-0243 a settings file that exists but can't be read is never ignored
silently:

- Experiment Control lists it at start-up ("Experiment Control - settings
  files"), with what the rig does instead.
- A broken or mistyped `host/phase3.json` (an unknown key is a typo) stops
  Phase 3 from starting and saving. The Phase 3 tab says why. The same holds
  for `host/rules.json` and the Rules tab (ADR-0282).
- A failed read of the roster or a required calibration blocks preparation.
  Restore the input and check the preview before Start.
- A file that is simply missing usually means "use the defaults" (noted in each
  entry below).

## The files

### Task

**`host/phase3.json`** (tracked; in the bundle). The Phase 3 cued task: reward,
cues, trial sequence, session cap. The base cap is 120 scored non-probe
trials or 60 training minutes (Start minus pauses). Check the effective
preview, not a template. A probe window bounds the random draw, not the
last eligible correct choice; the trigger and following probes do not
advance the trial cap.
- **Edit this session** unlocks the inline controls. Only differences
  from **Usual** go into the session edits. **Probe this session** is
  a shortcut; it starts at `sequence.probe_blocks.enabled` after applying
  the preset. **New** redraws the seed; refreshing or editing reward does
  not. Edit the schedule length, balancing constraints or pinned seed in
  the file between sessions, then **Reload**.
- **Edit shared procedure** opens the resolved base or named procedure
  from disk, never the rat's preview. **Save shared** lists the
  differences and roster assignments before writing. A base change can
  affect every animal, including presets inheriting that setting. A named
  change writes just the edited settings in that preset. The save checks
  for changed inputs again after confirmation. **Reload** cancels the
  shared edit; if a save is refused, reload and review the changes afresh.
- Strict: unknown keys are refused (they are usually typos). Bundles made
  before WP-4M8a may hold extra `<key>_field` / `<key>_source` keys in their
  copy (ADR-0223 / 0275 / 0276); they are allowed only there.
- Start saves the original prepared files separately from the
  [effective settings and initial schedule](records-schema.md#session_settings_usedjson-v3-prepared-training-plans).
  It never writes session edits back to the shared files.
- A missing settings record does not mean the defaults ran. Stop and the
  bundle checker use the session's own evidence. Only an identifiable
  [older effective copy](records-schema.md#session_settings_usedjson-v2)
  can supply historical values (ADR-0288).
- Use **Liquids...** for all nine valves. A side port cannot borrow the
  center port's declaration or calibration. The cued task uses center R2;
  lick top-ups watch the center port.

**`host/phase3_presets.json`** (tracked; in the bundle only for a session with
a preset). A named [cued preset](glossary.md#preset-cued) replaces matching
`phase3.json` values. Supported differences are `reward_liquid`, `reward.port`,
`reward.reward_ul`, `cue.stimulus`, `cue.am_fast_hz` /
`am_slow_hz`, `sequence.high_tone_hz` / `low_tone_hz`,
`sequence.probe_blocks.windows` / `block_len` / `enabled` and
`session_cap.enabled` / `max_trials` / `max_minutes`. Auditory pilots
also require `reward.max_topups` and the complete declarations above.
Ships two templates,
`template_tones` (8000 / 4000 Hz) and `template_am_noise` (32 / 2 Hz), both with
probe on, 40-100 / 10 trials and limit 120 trials / 45 min, and one preset each
for rats `600` and `601` (AM noise 32 / 2 Hz, probe on, 40-100 / 10 trials,
limit 120 trials / 60 min: their settings of 2026-12-04 to 12-09), used once
their roster cells name them.
- Only a session using a named procedure depends on this file. After a
  change to a required input, recheck the preview before pressing Start.

**`host/rules.json`** (tracked; in the bundle, as the rules that ran). The
Phase 1 / 2a / 2b, the three shaping pilots and the minimum reward gap.
- **Edit this session** changes the proposal only. The original file,
  calibration and effective settings are saved separately in the recording
  (v3, ADR-0293). A phase key identifies the procedure, even if labels match.
- **Edit shared procedure** starts from the loaded file. **Save shared
  changes** lists differences and potential users before confirmation.
  There are no fixed shaping assignments in the roster. For hand edits,
  use **Reload rules.json** before preparing another run.
- Each rule type has one table of defaults in
  `host/tmaze/core/rules_defaults.py` (ADR-0282). At load, a field a rule
  leaves out is filled from it (some from the profile's `defaults` block,
  which is laid key by key over the top-level one), so the editor and the
  settings record show the values that run. Save completes the edited
  profile only. Required pilot settings cannot be supplied by legacy defaults.
- Strict: an unknown key is refused (it is usually a typo); the tab has no
  profiles, **Start session** is refused, and the start-up list names the file.
  The old names `cooldown_ms` and `prime_on_arrival` are refused too, with the
  new key to use. `min_confidence` belongs only in a landmark rule and in
  `defaults`. Keys starting with `_` are notes and are allowed. A `debias`
  or `defaults` that is not a block `{...}` (e.g. `"debias": "uniform"`) is
  refused; an empty or `null` one means no cap / the file's defaults.
- Enabled rules require a positive `reward_ul`. For legacy anti-bias
  caps, use `none` in the editor (`null` on disk) to turn withholding off.
  Active counts are positive integers; uniform requires `min <= max`.
- `first_reward` on a well rule gives one reward per recording without an
  earned credit, on `first_reward_on` (`well_arrival` or `well_lick`), plus up
  to `first_reward_max_topups` lick top-ups. The free reward is on for
  legacy Phase 1 (zero free-reward top-ups) and pilot Habituation (one)
  (ADR-0272, ADR-0290, ADR-0326).
- `session_limit` on a profile, `{"max_rewards": N, "max_minutes": M}`, stops
  the rules after N reward events (a sent `prime` or `first_reward` on the
  center port's R2 valve; never top-ups, manual presses, failed or uncertain
  sends, or other ports and valves; ADR-0309) or M training minutes after
  Session Start, excluding pauses. The last reward can still receive eligible
  top-ups unless interrupted. Either limit may be left out; no block = no
  limit. Habituation has 20 minutes only. Guided, Independent and legacy
  Phase 1, 2a and 2b have 150 events / 45 min. Edited in the Rules editor's
  **Session limit** row (an empty box removes that side). Read at Session
  Start: a Save, Reload or Phase switch applies from the next recording. A
  value the rig cannot read is a load error and **Start session** is refused
  (ADR-0273).
- Broken: the Rules tab has no profiles and the start-up list names the file.

**`host/cue_calibration.json`** (tracked; in the bundle). Per-tone volume
(`gain_pct`) and the frequency actually commanded, plus the noise volume.
- Edit: Setup tab, **Cue calibration**.
- Required for cued preparation. Check the active sounds in Setup; a
  missing or unreadable file cannot be replaced with a previous reading.

**`host/reward_calibration.csv`** (tracked; in the bundle from WP-3C4, beside
the resolved pulse width and its source). Measured dispensed volume per
pulse width, per port, valve and liquid. Schema 2 adds the `valve` column
(`R1`/`R2`/`R3`; blank = `R2`, so older files read unchanged). Only R2 rows
size task rewards. R1/R3 rows can document measurements but their manual
presses still have unknown volume in the delivery log (ADR-0307).
- Edit: `python -m tmaze.tools.reward_calibrate [--valve R1|R2|R3]` (never
  with a rat on the maze).
- Invalid calibration rows block preparation. Check the named row before Start.

**`resources:records/animal/animals.json`** (records repo; not in the bundle;
the rat's resolved values go into `config/animal_state.json` and the trial file
header). The roster: ids and aliases, date of birth, cohort, `active` (untick
when retired: hidden from daily alarms and dropdowns), per-rat cue side
(`high_tone_is_left`), `daily_water_ml`, legacy `reward_ul`; `implanted` and
`tracker_profile` are reserved for the ephys work; `task_preset` names the rat's
cued preset (blank = none; the Roster tab's "cued preset" drop-down; listed
when a shared edit affects it but never selects a session's procedure, ADR-0332);
`experimenter` is the initials of the rat's owner (blank = unassigned; checked
at Start under an [experimenter profile](#experimenter-profiles), ADR-0319).
Schema v7 (no additional migration for the GUI release),
columns in [`records-schema.md`](records-schema.md).
- Edit: Records Manager, **Animal roster** tab, **Save roster**, then
  **Review & commit records...** when ready. Older rig code
  keeps fields it doesn't know (ADR-0242), except code from before Gate 1a.
- Both tasks read the roster for the preview and check it again at Session Start.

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
  **Track head (DLC-Live)** is ticked. With **Use head for task** on, a head
  centre drives the task only if it is within `task_neck_max_px` of a trusted
  neck (itself within `task_neck_blob_max_px` of the blob centre), else within
  `task_blob_max_px` of the blob centre; `task_head_check: false` turns the
  check off (ADR-0324).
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
  default), the remembered Trainer, and `valve_liquids`, the Task tab's
  per-valve liquid grid (ADR-0306; `reward_type` mirrors center R2 and seeds
  it when the grid is absent). Edit the folder with **Storage...** on the
  Session panel and the grid with **Liquids...** on the Task tab. Unreadable: defaults are used, it is listed at start-up,
  and the rig won't overwrite it.
- **`host/recordings_roots.json`** (tracked): where the Records Manager and the
  offline tools look for sessions: `primary` (`null` = the rig's write folder)
  and read-only `archives` (`Z:\Ravi\phase3_recordings`, Cohort 1). Edit with
  the Records Manager's **Browse...** / **Archives...**, then commit.
- **`host/derivatives_root.json`** (tracked): the derived-data folder
  (`Z:\Ravi\derivatives`). Hand-edit and commit. Missing with no
  `TMAZE_DERIVATIVES_DIR`: the DLC tools stop with an error. Shared by every
  experimenter profile.

#### Experimenter profiles

The **T-maze** chooser (ADR-0343) reads `host/operators.json` and checks
the selected profile before passing `--profile` to the existing launchers.
It doesn't edit profiles. It defaults to Camera; `start_rig.bat` still
defaults to Classic. The named profile initializes **Trainer**, **Editing as**
and **Animal owner** for a new animal. These are independent editable fields;
the last person on this PC does not decide who is credited under a profile.
The animal list comes from the shared saved roster, never the profile file.

**`host/experimenter_profiles/<INITIALS>.json`** (tracked, one per person;
ADR-0319): the folders used when the rig or Records Manager is launched with
`--profile <INITIALS>`. The file name must be the person's initials as in
`host/operators.json` (letters and digits).

```json
{
  "recordings_base": "Z:\\Ravi\\cohort2",
  "scan_primary": null,
  "archives": ["Z:\\Ravi\\phase3_recordings"]
}
```

- `recordings_base` (required): where the rig writes; bundles go in its
  `phase3_recordings` subfolder.
- `scan_primary` (optional, `null` = the write folder's `phase3_recordings`):
  the primary folder the Records Manager and offline tools scan.
- `archives` (optional list): read-only folders also scanned, e.g. a rat's
  earlier sessions under its previous experimenter.
- Every folder must be a full path. In the dev worktree every folder must lie
  in the scratch folder.
- The session registry is kept per profile, in
  `host/data/phase3_recordings/<INITIALS>/`.
- Missing, unreadable or invalid, or initials not in `operators.json`: the
  launcher stops with the reason before any window opens. The rig never falls
  back to the shared folders. Edit by hand, commit, and restart from the
  shortcut. Under a profile the **Storage...**, **Browse...** and
  **Archives...** folder controls are locked.
- `tracking_startup` (optional; ADR-0335): what Experiment Control sets up on
  Setup → Tracking when it opens under this profile. Every key is optional
  and off when left out:

  ```json
  "tracking_startup": {
    "enable_tracking": true,
    "model": "animal_ratmodel_261219.npz",
    "dlc_live": true,
    "task_position": "head"
  }
  ```

  - `enable_tracking`: turn tracking on.
  - `model`: an appearance model in `host/ratmodels/`, or a full path.
    The chooser shows the configured path and rechecks the complete tracking
    request before opening. If the model is missing, startup says so and
    loads nothing else.
  - `dlc_live`: start the DLC-Live head helper.
  - `task_position`: `"head"` (the DLC head, centre of mass when the head is
    missing; needs `"dlc_live": true`) or `"com"` (centre of mass, the
    default). The head is used only if DLC-Live is ready before the first
    session or recording since launch.

  It never captures a background or starts anything. A bad block (unknown
  key, wrong type) does not stop the launch: the Tracking tab shows it in red
  and sets nothing up. The chooser detects this earlier and only offers
  Records Manager until the block is corrected. Without `--profile`, nothing
  is applied.

### Records and sessions

- **`host/operators.json`** (tracked): initials allowed to save records. Empty
  or missing: the Records Manager won't save.
- **`host/session_meta.json`** (tracked): fallback Trainer / Reward defaults.
  Never written by Start; each bundle gets its own `config/session_meta.json`.
- **`host/note_tags.json`** (tracked): the tag list for session notes; edit in
  the Notes window (**Manage tags**).
- **`host/session_ignore.json`** (tracked): session ids left out of the
  session list, integrity check, `sync_fit --all`, DLC and the training log
  (verified live tests recorded outside Bench; saved Bench runs are already
  separate, ADR-0254). Never copy scratch IDs here. The code owner handles
  live exclusions separately after [gate checks](operator-runbook.md#bench-and-test-sessions).
- **`host/rig_log_categories.json`** (created the first time someone edits the
  list; commit it then): the rig-note categories. Records Manager, **Rig log**
  tab, **Edit categories...**. Missing: the built-in list (bug, rig hardware,
  environment, procedure, observation).
- **`host/records_manager.json`** (git-ignored): the Records Manager's own
  window preferences. Written automatically. `workbook_digests` identifies
  both Excel outputs by content after a successful update or import. A missing
  entry or an old daily-only timestamp cannot establish that a workbook is
  unchanged; the next update asks before replacing it (ADR-0347).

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
