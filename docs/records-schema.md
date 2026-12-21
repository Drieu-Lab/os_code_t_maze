# Records schema reference

The single place to look up **what every coordinated-records artifact contains**,
where it lives, what writes it, and its current `schema_version`. These artifacts
were introduced by the coordinated-records upgrade (ADR-0075–0081) to make each
Phase 3 session self-describing and analysis-ready. Terms like [session
registry](glossary.md#session-registry), [idempotent
rebuild](glossary.md#idempotent-rebuild), [tidy format](glossary.md#tidy-long-format),
and [intervention tag](glossary.md#intervention-tag) are defined in the glossary.

Rates and fractions are stored **0..1** (a reader converts to % for humans);
blank means "not captured for this session". Water is surfaced as **four separate
provenance-labelled channels**, never summed (see the registry below).

**Prepared settings ([ADR-0294](decisions/0294-prepared-cued-session.md)).**
Training writes v3; Free Recording writes v2. New Phase 3 sessions fill omitted
members of supported sequence blocks before recording effective rows. The
loaded file copy stays byte-for-byte unchanged. Historical missing rows
are not filled. For shaping, the checker rejects unsupported ports and
first-reward triggers and compares the profile, enabled rule rewards and
limit with `provenance.rules` when present. No limit rows are expected for
an unlimited profile. A missing limit that the manifest says was in force
is a discrepancy. The in-memory preparation result is not a v2 record.

## Artifact map

| Artifact | Repo / location | Written by | schema_version | ADR |
| --- | --- | --- | --- | --- |
| `animals.json` | resources · `records/animal/` | Records Manager GUI (Roster) or hand-edited | 6 | 0075, 0161, 0186, 0191, 0242, 0274 |
| `daily_log.csv` | resources · `records/animal/` | Records Manager GUI (Daily) or `build_daily_log.py` (from the Entry sheet) | 5 (comment line) | 0076, 0100, 0104, 0160, 0208 |
| `session_annotations.csv` | resources · `records/animal/` | Records Manager GUI (Sessions) or `build_session_training_log.py --import-annotations` | 1 (comment line) | 0082 / 0085 |
| `records_changes.csv` | resources · `records/animal/` | appended by every records write path (Records Manager saves; builders' `--export` / `--import-annotations`) | 1 (comment line) | 0155 |
| `rig_log.jsonl` | resources · `records/rig/` | Records Manager GUI (Rig log tab) or Experiment Control's **Rig note...** button (core `rig_log.py`) | 1 (first line) | 0235 |
| `animal_state.json` | code · per-bundle `config/` | `session_controller` at Start (core `animal_state.py`) | 2 | 0077, 0101 |
| `session_meta.json` | code · per-bundle `config/` | `session_controller` at Start (core `session_meta.py`) | 2 | 0079, 0244 |
| `session_settings_used.json` | code · per-bundle `config/` (Phase 3, Rules Shaping, Free Recording) | `session_controller` at Start (`plan_record.py` for training, `settings_used.py` for Free) | 3 for training; 2 for Free; historical 1 and 2 readable | 0277, 0283, 0284, 0288, 0292, 0293, 0294 |
| `session_registry.csv` | code · `host/data/phase3_recordings/` (git-ignored) | `build_session_registry.py` (core `session_registry.py`) | 10 (comment line + provenance header) | 0081, 0157, 0160, 0188, 0235, 0244, 0283, 0311, 0312, 0313 |
| `session_registry_tags.csv` | code · `host/data/phase3_recordings/` (git-ignored) | `build_session_registry.py` | 10 (comment line; tracks the registry's number) | 0081, 0157 |
| `session_registry_cue_sets.csv` | code · `host/data/phase3_recordings/` (git-ignored) | `build_session_registry.py` | 10 (comment line; tracks the registry's number) | 0283 |
| `identity_corrections.csv` | resources · `records/animal/` | Records Manager's **Animal identity correction...** button (Sessions tab), or `identity_corrections.append_event`; listed by Commit records | 1 (comment line) | 0312 |

Related per-bundle streams these join (not re-defined here): the session manifest
`session_<id>.json` (ADR-0048; v5 carries the session labels below, ADR-0244),
the behavioural summary `summary/session_summary_<id>.json`
(ADR-0071/0073/0078; v14, ADR-0245/0262/0272/0273/0284; v15, ADR-0301; v16 `manual_water.unknown_pulses` + `other_valve_pulses`, ADR-0307; v17 Rules `progression`, ADR-0310; v18 `delivery_record`, ADR-0313), and the notes log `summary/notes_<id>.jsonl` (ADR-0074).

**Where the bundles are.** The folders scanned for bundles are the tracked
`host/recordings_roots.json` (ADR-0156): `primary` (null = the rig's write folder)
plus `archives`; `TMAZE_RECORDINGS_ARCHIVES` overrides the archive list per
process. The rig's write folder is always in the list too, after `primary`
and before the archives, without repeats (ADR-0313), so Stop, the Records
Manager and the registry tool read the same folders. The registry tool refuses a rebuild that would drop sessions present in
the current file unless `--allow-shrink` (ADR-0158). Note for the offline analysis
repo (`drieu_lab_analysis`): it must not import `tmaze`, so it still resolves the
roots from the environment variables only and does not yet read this JSON; on a
machine without `TMAZE_RECORDINGS_ARCHIVES` set it sees the rig folder alone. The
file is plain JSON (`{"primary": path|null, "archives": [path, ...]}`), so a
mirror reader there is a small addition when needed.

## `animals.json` (v7)

Canonical animal identity — the join key between recordings and husbandry.

- `schema_version` — layout version (a GUI save writes the current one, but
  never lowers a newer one already in the file; ADR-0242).
- `animals[]` — `{id, aliases[], date_of_birth, high_tone_is_left, reward_ul,
  daily_water_ml, cohort, active, implanted, tracker_profile, task_preset,
  experimenter}`:
  - `id` + `aliases` — the canonical id plus any loose spellings that normalize
    to it (ADR-0075).
  - `date_of_birth` (v2, ADR-0161) — `YYYY-MM-DD`, or `""` when not yet
    recorded. Age is never stored: derive it with
    `AnimalRegistry.age_days(id, on_date)`. The records audit's
    `missing_date_of_birth` section lists rats whose date is blank.
  - `high_tone_is_left` (v3, ADR-0186) — the rat's cue->side mapping, three
    states: `true` (HIGH tone / FAST noise = LEFT), `false` (RIGHT), or
    `null` (unset). Only the base procedure can use `host/phase3.json`'s
    side when unset; a named procedure requires an explicit mapping.
  - `reward_ul` and `daily_water_ml` (v4, ADR-0191) — the legacy volume
    and daily target. In prepared training, a nonblank legacy volume
    must agree with the usual procedure. Neither field sets the valve
    time. The daily target is retained for the supplement readout.
  - `cohort` (v5, ADR-0242) — a free label such as `"cohort1"`; `""` = unset.
  - `active` (v5) — `true` by default. `false` marks a
    [retired rat](glossary.md#retired-rat): it stays in the file so old
    sessions and `dlc_offline` still resolve it, but the Records Manager leaves
    it out of the "not logged today" alarms and the Daily dropdowns (its
    toolbar "Show retired" box brings it back, in grey, never as an alarm), and
    prepared training requires an active animal.
  - `implanted` (default `false`) and `tracker_profile` (default `null`) (v5) —
    reserved for the ephys block; not shown on the Roster form, and kept when a
    rat is edited there.
  - `task_preset` (v6, ADR-0274) — the stable key of the rat's
    [cued preset](glossary.md#preset-cued) in the code repo's
    `host/phase3_presets.json`. Edited on the Roster form's **cued preset**
    drop-down; `""` (default) = none. Since ADR-0332 the rig never selects a
    procedure from it: the operator chooses each session's procedure on the
    Task tab, which does not show this cell. It still names the animals a
    shared procedure edit affects.
  - `experimenter` (v7, ADR-0319) — the initials (from `host/operators.json`)
    of the person whose rat this is; `""` (default) = unassigned. Edited on the
    Animal roster form's **Animal owner** drop-down. New entries default
    to the active profile; this is distinct from the person training the
    animal or entering data (ADR-0343). Under an
    [experimenter profile](glossary.md#experimenter-profile) Start allows only
    that person's rats (matched case-insensitively), and the Records Manager's
    daily views list only them.

  An older file (v1-v6) still loads, with the missing fields at their defaults.

  A save keeps any per-animal key the code does not know, unchanged (ADR-0242).
  This lets a newer schema add fields without an older copy of the code
  deleting them when it saves the Roster. Renaming a rat on the Roster form
  keeps its other fields and adds the old id to its aliases; rows already in
  `daily_log.csv` / `session_annotations.csv` keep the old id.

## `daily_log.csv` (v5)

Machine-readable daily husbandry table (source of truth); a leading
`# schema_version=5` comment line precedes the header. One row per `(animal, date)`:

`animal_id, date (YYYY-MM-DD), weight_g, baseline_g, pct_baseline, water_on,
water_off, bottle_water_ml, supp_water, notes, water_regime, water_method,
supp_water_ml, supp_access_min`.

Each schema bump appends its column(s) LAST so older readers ignore them and
the Excel Entry sheet's column letters never shift; a file from an older
version loads with the missing columns as `""`. The one exception is v5, which
renames `water_ml` to `bottle_water_ml` IN PLACE (same position, so the column
letters still don't move). Readers map the old header name to the new one
(`daily_log.LEGACY_FIELD_NAMES`), so a v1-v4 file still loads and is rewritten
as v5 on its next save (ADR-0208).

`bottle_water_ml` is water given **outside the task** only - a measured bottle
or cage water. The rig's reward water is never typed here: it is already in
`session_registry.csv` (`task_reward_ml` / `manual_reward_ml`), and the Records
Manager's Daily table shows it in its read-only Task mL / Man mL columns.

`water_on`/`water_off` are free text today ("6pm"); see FW-0029 for hardening
them into real timestamps.

`pct_baseline` is a **derived mirror** of `weight_g / baseline_g` (a fraction,
0..1), not an independent field. Every writer rewrites it from the row's
weight/baseline, and every reader (`dashboard.pct_baseline_of`,
`animal_state`) recomputes it first and only falls back to the stored cell when
weight or baseline is missing (ADR-0163) — so the two surfaces can't drift, and
the Excel Entry sheet can keep it as a live formula.

`water_method` (schema v3, ADR-0104) records HOW the day's restricted water was
delivered: blank (unspecified), `timed_access`, `measured_bottle` or
`task_earned`. Orthogonal to `water_regime`. The dashboard's daily total always
adds task + manual + supplemental + bottle water (ADR-0208, superseding
ADR-0106's "entered value wins" rule on `task_earned` days); the records
audit's `bottle_water_on_task_day` section flags a `bottle_water_ml` that looks
like task water typed in by hand.

**Supplemental water** (schema v4, ADR-0160): `supp_water_ml` (millilitres
hand-given) and `supp_access_min` (minutes of free bottle access) are the two
NUMERIC cells; non-blank values must be numbers ≥ 0 on both write surfaces.
`supp_water` is the **legacy free-text** cell they replace — it mixed volumes
("2.5 ml") and durations ("2 min"), so no reader parses it and the dashboard
counts only `supp_water_ml`. The legacy column is kept verbatim until a human
has moved each value into the right numeric cell (the records audit's
`unsplit_supp_water` section lists the ones left); a later v5 drops it.

`water_regime` (schema v2, ADR-0100) marks the day's regime: blank or
`restriction` (the default, on water restriction) vs `ad_lib` (off-restriction,
e.g. a weekend of free water). Appended last so a v1 reader ignores it and a v1
file (no column) loads as `""` == restriction. An `ad_lib` day is excluded from
the dashboard's water-maintenance trace and never raises a not-weighed alarm, but
still plots on the % baseline trend; the within-day on/off boundary reuses the
`water_on`/`water_off` cells.

A save merges by `(animal_id, date)` (an [upsert](glossary.md#upsert-keyed-merge),
never a blind overwrite) and refuses to run if the file is present but
unreadable, so a save can't clobber existing rows (ADR-0085; bug
`#260810_RecordsIntegrity`).

Daily entry, history, Weight & water and Session Start resolve former IDs
through the saved roster. An edit keeps the original ID on the row. The
date must be an actual calendar day in `YYYY-MM-DD` form. A noncanonical
date blocks a CSV rewrite; multiple rows for one animal and day do not
establish a unique weighing. Reconcile the conflict before editing or
starting that animal on that day (ADR-0344). No automatic migration.

## `session_annotations.csv` (v1)

Per-session qualitative annotations — the two hand-added fields the rig can't
know (source of truth; ADR-0082/0085). A leading `# schema_version=1` comment
line precedes the header. One row per `session_id`:

`session_id, animal, date, procedures, notes`.

`animal`/`date` are denormalised copies (handy when reading the CSV alone);
`procedures`/`notes` are the free-text fields the operator types in the Records
Manager's Sessions tab. A save merges by `session_id`
([upsert](glossary.md#upsert-keyed-merge)) and, for a session not in the
registry, preserves the row's existing `animal`/`date` rather than blanking them.

## `identity_corrections.csv` (v1)

The append-only log of decisions about whose session it is (ADR-0312; design
§8). A leading `# schema_version=1` comment line, then one row per decision:

`ts, session_id, status, original_animal, corrected_animal, operator, evidence`.

`status` is `disputed` (two animals may own the session: it counts for
neither and both animals' daily estimates are withheld), `confirmed` (it
belongs to `corrected_animal`; reports count it there once) or `cleared` (the
dispute is dropped; the recorded animal stands). The latest row for a
`session_id` wins; earlier rows stay as history. `operator` and, except for
`cleared`, `evidence` are required. The recording, its summary and the
registry row are never edited. Core: `tmaze.core.records.identity_corrections`.

## `records_changes.csv` (v1)

The append-only [change log](glossary.md#change-log-records) for the three
records files above (ADR-0155) and the rig log (ADR-0235). A leading `# schema_version=1` comment line,
then one line per changed **field**:

`ts, operator, source, file, key, field, old, new`.

`ts` is local wall-clock time to the second (ISO 8601, one stamp per save);
`operator` is the person chosen in the Records Manager's **Editing as** dropdown (or
a builder's `--operator`); `source` is the tool (`records_manager`,
`build_daily_log --export`, ...); `file` the records file's basename; `key` the
row identity as one string (`600|2026-09-10` for the daily log, the
`session_id` for annotations, the animal id for the roster). A row that appears
or vanishes gets a `(row)` marker line (`new=added` / `old=removed`) plus one
line per non-blank field. Never rewritten or sorted; readers drop a partial
trailing line. It describes the records, it is not one: if it disagrees with a
records file, the file wins. Core: `tmaze.core.records.records_changelog`.

**Git history.** The five records files (`daily_log.csv`,
`session_annotations.csv`, `animals.json`, `records_changes.csv`, and
`records/rig/rig_log.jsonl` since ADR-0235) are tracked in the resources repo.
The Records Manager's **Commit records** button
(`tmaze.core.records.records_git`) stages exactly those five, refuses if anything
else is already staged, builds the message from the change-log entries not yet
in `HEAD` (the log is append-only, so "not yet committed" is just the tail past
the committed copy - no clock comparison), and commits with the machine's git
identity. It never pushes (FW-0064). The toolbar shows "N records edits not yet
committed".

## `animal_state.json` (v2)

Pre-session physiological/motivational state frozen into the bundle at Start
(one per bundle):

`schema_version, session_id, animal, date, source, pre_session_weight_g,
baseline_g, pct_baseline, last_water_on, last_water_off, hours_since_water,
measured_water_ml, note`.

`source` ∈ `daily_table` | `start_dialog` | `manual` records where the values came
from. `last_water_on` / `last_water_off` are today's daily-row cells verbatim.
`hours_since_water` (schema v2, ADR-0101) is now DERIVED when the daily table is
available: the gap from the most recent *parseable* water-off (typically the
previous evening's — the resolver skips the current row's own evening off-time,
which is in the future for a morning session) to the session start time. It stays
null when no daily row prefills the state or the water-off cells are free text
("Till Monday evening"); those irregular cases are left for the operator, matching
ADR-0097's "code surfaces drift, data fixes stay the human's".

## `session_meta.json` (v2)

Sticky human bookkeeping frozen into the bundle at Start (one per bundle):

`schema_version, session_id, trainer, stage, stage_source, reward_type`, then
(v2) the five session labels below.

`stage_source` ∈ `auto` (derived from the active phase) | `override` (operator
typed a sub-stage), so a reader can tell a derived stage from a typed one
(ADR-0079).

### Session labels (v2 here, manifest v5; ADR-0244)

Written into both `config/session_meta.json` and the manifest
`session_<id>.json`, with the same values:

- `session_mode` — `phase3` | `rules` | `passive` | `free` (see
  [session mode](glossary.md#session-mode); `free` from ADR-0284).
- `epoch` — `pre_sleep` | `task` | `post_sleep` | `combined` | `null` (see
  [epoch](glossary.md#epoch)). A Phase 3, Rules Shaping or Free Recording
  session writes `task`.
- `session_group` — `<animal>_<YYYYMMDD>`, derived from the session id, never
  typed (see [session group](glossary.md#session-group)).
- `test` — `true` for a bench / test run; such bundles are left out of the
  registry, `dlc_offline` and `sync_fit --all`.
- `ephys` — `null`, or `{system, recording_id, sync_channel, probe_type}`
  (`system` is `open_ephys`; filled from WP-3E).

**A missing label** (every Cohort 1 bundle, `session_meta.json` v1 and
manifest v4) means phase3 / task / no group / not a test / no ephys. Read them
with `session_meta.resolve_tags(manifest, meta)` (the manifest's value first),
not by hand. An older manifest re-saved by `sync_fit` keeps exactly its keys.

### Unsuccessful recording Start (ADR-0297)

`START_FAILED.txt` excludes a folder from the registry, even if it contains
`session_<id>.json`. Session writes this marker before the initial manifest
and removes it only after confirming the video writer again. On failure,
when writable, it names the reason and retained folder; a staged manifest
is kept as `UNPUBLISHED.json` if it can be moved. Partial files alone never
register a session. A published manifest does not prove Stop completed.
No historical file or label is rewritten.

Either marker also makes the bundle audit report the folder as an error
(`files:start_not_confirmed`), and offline tracking and `sync_fit` refuse it,
so nothing writes into the preserved folder (ADR-0314).

### Video segments and the tracking file (format 12, manifest v7; ADR-0314, 0315)

Defined in `core/session/recording_layout.py` and written by the rig from
WP-DC12b (manifest `schema_version` 7, `format.json` 12). A session can have
zero or more video segments: **Record video** on the Session panel starts and
ends them during a session (ADR-0316). `requested` says whether video was on
at Start; a session started without video has `{"requested": false,
"segments": []}` until the operator turns it on. Format-12 recordings made
before ADR-0316 have exactly one segment, ended `stop` at Stop or `lost` when the video stopped
before it. The manifest's `video` block lists them:

```json
"video": {"requested": true, "segments": [
  {"n": 1, "video": "video/<id>.mp4", "sidecar": "video/<id>.csv",
   "camera_stats": "video/<id>_camera_stats.json", "dlc_head": "video/<id>_dlc_head.csv",
   "start": {"wall": 0.0, "iso": "..."}, "end": {"wall": 0.0, "iso": "..."},
   "started_by": "start", "ended_by": "operator"},
  {"n": 2, "video": "video/<id>_v02.mp4", "...": "...",
   "started_by": "operator", "ended_by": "stop"}]}
```

- Segment 1 keeps the single-file names; segment *N* > 1 is `<id>_vNN.*`.
- `started_by`: `start` / `operator` / `recovery`. `ended_by`: `stop` /
  `operator` (video off by choice) / `lost` / `null` (nothing recorded why).
- `close_incomplete: true` (optional, ADR-0320): the segment's files did not
  close cleanly (the writer was still closing when the session stopped
  waiting, or a final write or close failed), so they may be incomplete; such
  a segment ends `lost` and the audit reports it as an error. A frame that
  failed to save just before Stop counts too, and after a failed frame no
  later frame of that segment is written (ADR-0321).
- The audit also compares each segment's sidecar with its `start` / `end`
  (ADR-0321): no saved frame (or an empty sidecar) is an error (`empty:N`), a
  sidecar that cannot be read an error (`unreadable:N`), a first or last
  frame more than 5 s inside the declared bounds a warning (`short:N`).
- After lost video, an operator who resumed without video confirmed it; the
  notes then hold one `auto:resume_without_video` entry (ADR-0321).
- `tracking/<id>_tracking.csv` (stream `tracking`): `# key: value` lines, then
  `host_unix_s, cam_block_id, cam_block_id_unwrapped, cam_timestamp,
  video_segment, video_frame_idx` and the sidecar's `track_*` / `head_*` /
  `task_*` columns (no `track_src_block_id`); one row per tracker result, in
  grab order. Header lines: `session_id`, `animal`, `t0_wall`, `t0_mono`,
  `block_id_anchor`, `tracking_on_at_start` (`yes`/`no`).
- **Link rule (ADR-0315).** `video_segment` / `video_frame_idx` are filled
  only when the video writer confirmed it saved that exact frame for that
  segment; otherwise both are blank (video off, a frame the video dropped,
  a closed or failed recording, or not confirmed within 2 s). A blank never
  means "probably this frame". A linked row joins its segment's sidecar row on
  `cam_block_id_unwrapped` (segment 1 counts from the same `block_id_anchor`)
  or on `host_unix_s`.
- With tracking off (the default) the file holds only its header lines and
  column row; the audit notes it when the header says
  `tracking_on_at_start: no`. A failed `process()` writes no row.
- A manifest without the block is an older bundle: one video, no tracking file.
- Tools that handle one video (offline tracking, `sync_fit`, DLC offline,
  frame picking, head-point tools, workbench) refuse a session with several
  segments and say so (FW-0117).

### A Phase 3 bundle with a cued preset (ADR-0275)

In a prepared session use the resolved `phase` in the
[v3 record](#session_settings_usedjson-v3-prepared-training-plans), not
today's roster or the stage label. A named procedure adds the preset
copy and manifest entry below. The base path still has a settings record.

- `config/session_settings_used.json` — each unchanged preset setting has the
  value used and the source `preset:<name>`, e.g.
  `{"setting": "session_cap.max_trials", "value": 100, "source":
  "preset:700"}`; what `phase3.json` held is in the bundle's
  `config/phase3.json` (ADR-0277). Bundles made before WP-4M8a record this in
  their `config/phase3.json` instead: the value used, plus `<key>_field` (what
  `phase3.json` held; for `cue.stimulus`, the tab's own Tone / AM noise
  choice) and `<key>_source` (`preset:<name>`).
- `config/phase3_presets.json` — the original presets file used for the
  plan, not a version with session edits applied. Listed in `config_snapshot.json`.
- Manifest `provenance.cued_preset` — `{name, file, sha256}`: the preset's
  name, the presets file's name and the SHA-256 of the file checked at Start.

### A Phase 3 bundle for a rat that already ran today (ADR-0285)

Each new Phase 3 bundle holds only its own run. After Stop, Start checks
a fresh preview and begins a new trial log and water count (ADR-0299).
For older overlapping logs see `history_flag` below. When the same rat
already ran Phase 3 sessions that day since Experiment Control was opened,
the notes hold one `auto:earlier_session` entry naming each of them, with its
scored trials, task water and probe on/off ("unknown" when not known). It is
information only: the limit and `estimated_water` are this session's own.
No version number changes.

### A Rules Shaping bundle (`session_mode: "rules"`; ADR-0245)

Recorded when the procedure chosen in the Task tab's Procedure list is a
`Shaping: …` one at Session Start (ADR-0332). It differs from a Phase 3 bundle in these places:

- `session_meta.json` `stage` — the front part of the active Rules profile's
  label in `rules.json`, up to the first " - " (`Phase 1`, `Phase 2a`,
  `Phase 2b`), unless the operator typed an override.
- Manifest stream `rules_task` — `task/rules_<session_id>.csv`, the rule-event
  file (`idx, host_unix_s, firmware_mode, event, rule_id, port, pulse_ms,
  detail`), opened at Start with its header row. There are no `phase3_task` /
  `phase3_excursions` streams. Besides the reward events (`prime`, `topup`,
  `suppressed`, ...), files made before ADR-0281 may hold one row for each
  change made in the Rules tab while the session recorded: `profile_set` (the
  Phase dropdown), `rules_saved` (Save) and `rules_reloaded` (Reload), with
  the profile key in `detail` (and the error text if a reload failed). From
  ADR-0281 those controls are locked while recording, so new files have none.
  A Pause (or a Stop reached while paused) that drops an unspent credit or the
  rest of a primed visit adds one `interrupted` row (ADR-0303; `detail`
  `{dropped, credit, visit, topups_used, topups_dropped}`); a dropped free
  first-reward visit adds a second row whose `detail` also has `source:
  first_reward`. Nothing is paid for either afterwards.
  A profile with the one-off first reward (ADR-0272) adds `first_reward` /
  `first_reward_topup` reward rows, or one `first_reward_skipped` row
  (`detail` `{"reason": "earned_first", "earned": <event>}`) when an earned
  reward went out first. A profile with a session limit (ADR-0273) adds one
  `session_limit_reached` row when it is reached (`detail` `{reason, iso,
  rewards, elapsed_s, max_rewards, max_minutes}`, `reason` `rewards` or
  `time`). After it, only the last reward's top-ups appear; the next other
  reward is one `suppressed` row with `detail` `{"reason": "session_limit",
  "intended": <event>, "port": <port>}`, and then the rules stop, so the file
  has no more rule rows for that recording.
- `config/rules.json` — from ADR-0282, the file byte for byte as the Rules tab
  last loaded or saved it; its entry in `config_snapshot.json` is marked
  `rewritten: true`. It is not a copy of the file on disk, which may have
  been edited since. Its `active_profile` is the file's own; the profile that
  ran is the `rules.active_profile` row of `session_settings_used.json`.
  Bundles made before ADR-0282 hold the loaded rules re-written as JSON with
  `active_profile` set to the profile in use. (If nothing was loaded, it is
  the plain file copy. A Phase 3 bundle's `rules.json` is always the plain
  copy.)
- `config/session_settings_used.json` — the shaping settings the session ran
  with, each with its source (ADR-0280; layout below). Required at Start.
- Historical `auto:rules_pre_start` notes give the number and estimated
  volume of pulses before recording, excluded from `estimated_water`.
  [ADR-0299](decisions/0299-start-only-activation.md) retires this path;
  no pre-session rule events or water are carried into a new recording.
- Manifest `provenance.rules` — `{profile, label, nonstem_reward_prob, armed,
  rewards}` as they were at Start: the profile key and label, the non-stem
  reward probability the engine was running (`null` for a profile with no
  "choice" rule), the retained `armed` flag (plan installed at Start;
  historically the Arm checkbox), and each enabled rule's prepared reward.
  For current volumes, session edits and measured durations read the v3
  plan below. Old unarmed records have `[]`. Historically, each `rewards`
  item is `{rule_id, port, reward_ul, pulse_ms, source, liquid, animal,
  ignored_pulse_ms}`: `source` is `roster` (the rat's `reward_ul`),
  `profile_ul` (the rule's `reward_ul`) or `profile_ms` (the rule's typed
  `pulse_ms`; `reward_ul` is then `null`), and `ignored_pulse_ms` a typed width
  a volume overrode (from ADR-0282, `null` when the width is the rule type's
  own, 300 ms for a well rule and 150 ms for a landmark rule). Bundles from before WP-4M2 have no `rewards`. From
  WP-4M4, `session_limit` is the limit in force for the recording,
  `{max_rewards, max_minutes}` (either may be `null`), or `null` for a profile
  without one (ADR-0273). Older rules logs may also have a `reward_sized`
  row per rule for an arm during a recording.
  There are no `cue_mapping`,
  `session_cap` or `reward_policy` blocks.
- Summary (`session_summary_<id>.json`, from schema 10) — `session_mode: "rules"`,
  `scope: "Session Start to Stop"`, and `estimated_water` built from the
  rule-fired pulses the Rules tab counted between Start and Stop:
  `{ul, pulses, pulse_ms, per_pulse_ul, by_ms}`, written with `pulses: 0` when
  no rule fired. From schema 12 it also has `first_reward_pulses`: how many of
  `pulses` were the first reward and its top-ups (already in `pulses` and
  `ul`; ADR-0272). From schema 13 it has `session_limit`: `{max_rewards,
  max_minutes, rewards, reached}` (the limit, the rewards counted, and the
  `session_limit_reached` detail or `null`), or `null` for a profile without
  a limit (ADR-0273). `cued_task`, `locomotion`, `session_cap`, `water_target`,
  `pre_start_trials` and `seed` are `null`. From ADR-0309 (schema still 16)
  `session_limit.rewards` counts reward events only: each sent `prime` or
  `first_reward` on center R2. Earlier summaries also counted the free
  reward's top-ups. From schema 17 it has `progression` (ADR-0310): for a
  procedure whose plan saved a benchmark, `{benchmark: {earned, minutes},
  window_s, observed_s, window_complete, earned, complete, missing,
  earned_not_sent}` - the sent earned rewards (`prime`, any port) within the
  first `minutes` of training time, no verdict. `earned` is `null` when the
  ledger, Start time or training clock is missing; `complete: false` makes it
  a lower bound, with the reasons in `missing`. `progression` is `null` for a
  procedure without a benchmark.

From ADR-0309 (schema still 16, same keys), when the session ran with the
shared dispatcher, `estimated_water.ul` of a Phase 3 or Rules Shaping summary
is the supported task volume in `task/deliveries_<id>.csv`: the volume frozen
at Start for each sent command, summed once, with nothing for an
uncalibrated valve. Earlier summaries re-estimated the counted pulses on the
calibration file as it stood at Stop. `pulses`, `by_ms` and the other fields
still count the task's sends. The bundle checker compares both `ul` figures
and `session_limit.rewards` with the deliveries file. The text summary adds a
`Water (all)` line (task + manual) and, when any send was uncertain, an
`Uncertain` line; the JSON is unchanged.

From schema 18 (ADR-0313), every summary records the deliveries file as it
stood when it was closed at Stop: `delivery_record: {ledger_saved, rows,
uncertain, task_from_ledger}`. `ledger_saved` is whether its last save
succeeded, `rows` and `uncertain` its row count and uncertain deliveries, and
`task_from_ledger` whether `estimated_water.ul` came from it. The registry,
the daily water account and the bundle checker compare the file on disk with
this record (`delivery_check`); a v16–17 summary without it counts as
incomplete. In the deliveries file, `host_iso` is when the write to the board
started (from ADR-0313; earlier it could be when the row was opened).

### A Free Recording bundle (`session_mode: "free"`; ADR-0284)

Recorded when the procedure chosen in the Task tab's Procedure list is
`Free recording` at Session Start (ADR-0332): camera, serial and settings, no rules engine and no Phase 3,
water given only by hand. It differs from a Phase 3 bundle in these places:

- `session_meta.json` `stage` — `Free`, unless the operator typed an override.
- No task stream: `task/` holds only the manual-pulse file every bundle has
  (ADR-0257). The bundle checker expects no task file and requires the serial
  REWARD lines to number the summary's `manual_water.pulses` (an error
  otherwise: the rig gave reward nobody counted).
- `config/session_settings_used.json` — the header (`task_label`
  `free recording`, `settings_from` `files`) and an empty `settings` list.
- Manifest — no `rules`, `cue_mapping`, `session_cap` or `reward_policy`
  provenance blocks.
- Summary (from schema 14) — `session_mode: "free"`, `scope: "Session Start
  to Stop"`, `estimated_water`, `cued_task`, `locomotion`, `session_cap`,
  `water_target`, `pre_start_trials` and `seed` all `null`; the hand-given
  water is in `manual_water` as for every mode. The text summary has a "Free
  recording (no task)" section, always shows the hand-given water line, and
  has no excursions section. Do not attribute earlier task results on
  screen to this recording.

From schema 10 every summary carries `session_mode`; a Phase 3 summary is
otherwise unchanged.

Historical Restart recordings (schema 11 onward): when a Restart ended earlier runs during a Phase 3 recording,
`estimated_water.ul` / `.pulses` and `water_target` also count those runs'
water, and `estimated_water.earlier_runs` = `{runs, ul, pulses}` lists them;
the block's other fields (`rewarded`, `topups`, `pulse_ms`, `by_ms`, ...)
describe the last run only (ADR-0262). Without a Restart the summary is
unchanged. Up to schema 10 both figures covered the last run only.

Schema 12 adds `estimated_water.first_reward_pulses` to a Rules Shaping
summary (above; ADR-0272). A Phase 3 summary has the same contents as in
schema 11; only its `schema_version` reads 12.

Schema 13 adds `session_limit` to a Rules Shaping summary (above; ADR-0273).
A Phase 3 summary has no `session_limit` key and the same contents as in
schema 12; only its `schema_version` reads 13.

Schema 14 adds the `free` mode (above; ADR-0284). Phase 3 and Rules Shaping
summaries have the same contents as in schema 13; only their
`schema_version` reads 14.

### Summary schema 15: `training_clock` (ADR-0301)

Optional block on a Rules Shaping or cued Phase 3 summary (absent on older
bundles and on Free Recording). Offsets are seconds from Start.

- `limit` - `max_count` / `max_minutes` (null = none); `ended_by` - the limit
  that fired or null; `limit_at_s` - when it fired.
- `counted` - non-probe scored trials (cued) or counted rewards (rules).
- `elapsed_s`, `training_s` (elapsed minus pauses), `paused_s`,
  `observed_after_limit_s` (recording continued after the limit).
- `pauses` - list of `begin_s`, `end_s` (null if open), `cause`
  (`operator`, or the fault that paused it: `record_lost`, `camera_failed`,
  `tracker_failed`, `video_lost`, `tracking_off`, `space_immediate`,
  `space_critical`; ADR-0318).

## `session_settings_used.json` (v3 prepared training plans)

Both [Rules Shaping](decisions/0293-shaping-preview.md) and
[Phase 3 Cued](decisions/0294-prepared-cued-session.md) write the
[prepared plan](decisions/0292-record-prepared-plan.md) checked at Start.
Start requires all prepared copies and their index; a failed write leaves
its partial folder and does not start a recording. No existing session
is converted. Free keeps its explicit empty v2 list.
The session identifiers and row convention below remain, with `settings_from:
"plan"`. The following fields are required, even when empty or null:

- `phase` is the selected shaping key or selected cued preset key (blank
  for the standard file); `procedure` is that key or `phase3.json`.
  `stage` is display text only. `edits` maps changed paths to the proposed
  values. `settings` records effective values, sources including `session`
  and `reward_calibration.csv`, and inactive fields, including unused defaults.
- `animal_inputs` holds the selected ID, daily target, legacy reward
  and (cued only) roster `high_tone_is_left`. Only dummy `000` can also
  have `dry_run_side` (boolean; mapping row source `dry_run`), distinct
  from the roster. `roster_sha256` identifies the roster without copying it.
- `loaded` maps port numbers (JSON keys are strings) to the operator's
  raw liquid declarations. `protocol.reward_liquid` in `settings` is the
  procedure's token. A session edit to `reward.reward_ul` has source
  `session`; the resulting `reward.pulse_ms` has source
  `reward_calibration.csv`, not `session` or `animals.json`.
- `levels` gives `commanded_hz` and `gain_pct` by requested tone frequency,
  `noise_gain_pct` for AM, or `{}` for shaping. These are the prepared
  command values, not a later reading of the calibration file.
- `input_sha256` gives a fingerprint of each original prepared file:
  `reward_calibration.csv` plus `rules.json` for shaping, or `phase3.json`,
  `cue_calibration.json` and, if selected, `phase3_presets.json` for cued.
  Each copy and the record must be present and match the snapshot index.
- `guidance` is null or the procedure's saved guidance, including intended
  setup and applicable day guidance or benchmark. For example, Guided
  and Independent start at 105 earned rewards in 45 training minutes.
  A 30-minute session limit does not change that comparison window.
- `initial_schedule` is null for shaping. Cued records keep the actual
  `seed`, `provisional`, `probe_enabled`, `probe_windows`, `probe_draws`
  and `trials` (number, correct arm, choice cue and both return cues).
  A probe draw gives the earliest eligible trigger, not proof of a probe.

The cued audit checks the trial header against the plan, including seed,
generator, block size, run limits, correction settings, mapping, calibrated
sound, reward, cap and probe draws. It checks the available summary too,
including `require_up_stem` and `min_confidence`. With `provisional: false`,
the original schedule must match the corresponding trial rows, ignoring
superseded attempts and permitting later extensions. A probe or correction
can change a provisional schedule; the final trial table is history, not
a replacement for `initial_schedule`.

Verification uses the saved inputs only. Missing or conflicting settings
are unknown, never filled from a current file, stage, summary or replay.
Independent manifest fields, when present, must agree: shaping profile,
limits and enabled rewards; cued preset name/file/hash, cap, mapping and
reward policy (pulse source `reward_calibration.csv`). The plan is not
proof of physical delivery or of reaching the benchmark.
For v3, `session_meta.reward_type` and the summary's `reward_liquid`,
when present, must identify the prepared liquid. The registry reports the
verified token, leaving it blank if the evidence disagrees. The serial
capture's `# session_id=` line includes spaces in the animal ID.

## `session_settings_used.json` (v2)

Free Recording still uses v2. The Phase 3 and Rules Shaping descriptions
below describe historical records, not the current training controls.

The settings a session ran on, one row per setting, frozen into the bundle's
`config/` at Start (ADR-0277): beside `config/phase3.json` for a Phase 3
session, beside `config/rules.json` for a Rules Shaping session (ADR-0280),
and with an empty `settings` list for a Free Recording (ADR-0284).
Listed in `config_snapshot.json` with `source: null` and `rewritten: true`,
since it is made for the session, not copied.

`schema_version, session_id, session_mode, stage, task_label, settings_from`,
then `settings`: a list of `{setting, value, source}`. From v2 (ADR-0283) a
row whose setting had no effect that session also carries
`"in_effect": false`; a row with an effect has no such field. There is no
reason field: the cases are listed below ("Rows that had no effect"). A v1
record was not checked, so its rows say nothing either way.

- `session_mode` and `stage` are the values in `session_meta.json`;
  `task_label` is `cued task` for `phase3`, `shaping` for `rules` and
  `free recording` for `free`.
- `settings_from` — the task tab's "Settings from" switch at Arm, `files`
  or `tab` (Phase 3: ADR-0279; Rules Shaping: ADR-0281; shaping records made
  before ADR-0281 are always `files`); always `files` for a Free Recording.

**Phase 3 rows.**

- `setting` — the dotted path in `phase3.json` (`reward.pulse_ms`,
  `sequence.debias_blocks.window`, ...), in the file's order. Under Files,
  also two roster rows `animals.reward_ul` and `animals.daily_water_ml` (the
  rat's cells, `null` when blank); under Tab there are no roster rows. Every
  v2 record has `reward.reward_ul` (`phase3.json`'s default volume under Files,
  possibly `null`; the tab's microlitre box under Tab, `null` when the
  ms box was chosen). `sequence.seed` has no row (the drawn seed is in the
  trial-file header) and neither do the `_schema` notes.
- `source` under **Files** (ADR-0278, 0279):
  - `animals.json`: the rat's reward (`reward.pulse_ms` when the roster's
    `reward_ul` or `daily_water_ml` sized it), its cue side
    (`sequence.high_tone_is_left` when set) and the two roster rows;
  - `preset:<name>`: a value the rat's cued preset set (ADR-0275);
  - `tab`: the "Probe this session" tick only;
  - `phase3.json`: everything else, read from the file as loaded (the tab's
    boxes only show these values under Files).
- `source` under **Tab**: `tab` for every box the tab has (and the probe
  tick); `phase3.json` for a setting with no box (reward port, minimum reward
  gap, schedule length, block size, run limits, the bias-block "signal"
  choices, water share at chance).

If the switch is on Tab but a box held a value the rig cannot read when the
record was taken outside an armed run, the Files values are recorded instead
(`settings_from` `files`) and an `auto:config_edit` note says so.

Records made between WP-4M8a and WP-4M8c (ADR-0277 only) have no
`reward.reward_ul` row and label every value the Phase 3 tab held `tab`,
whether or not it equalled the file.

**Rules Shaping rows** (ADR-0280; core `rules_settings.py`). Written only when
the rules were armed at Start and `rules.json` had loaded; otherwise there is
no file. ADR-0281 made this mandatory in the v2 workflow. The sources
below are those of **Files**; under **Tab** see
the end of this list.

- `rules.active_profile` — the profile picked in the Phase dropdown, source
  `tab` (no row for a flat `rules.json` without profiles).
- `defaults.<key>` — the defaults block the profile ran with, source
  `rules.json`. From ADR-0282 that is the table's defaults, then the file's
  top-level block, then the profile's own block, key by key (before, a
  profile's own block replaced the top-level one).
- `session_limit.max_rewards` / `.max_minutes` — the limit in force for the
  recording (ADR-0273), source `rules.json`; no rows for a profile without a
  limit.
- `rules.<rule_id>.<field>` — each rule of the profile in use, every field
  of its rule type, nested fields flattened
  (`rules.p2b_well_stem_bias.debias.min`), source `rules.json`. From
  ADR-0282 a field the profile leaves out is filled from the rule type's
  table of defaults when the file is loaded, so it has a row with that value,
  also labelled `rules.json`; `debias` is `null` for a rule with no cap.
  Records made before ADR-0282 have no row for a left-out field. For an
  enabled rule, `reward_ul` and `pulse_ms` are
  the reward sized at Arm (ADR-0263): source `animals.json` when the rat's
  roster volume sized it, else `rules.json`; `reward_ul` is `null` for a
  typed width. A rule whose id is missing, contains a dot or is shared with
  another rule is listed under its position (`rules.0`, ...). Other profiles
  are not listed; the whole file is in `config/rules.json`.
- `animals.reward_ul` / `animals.daily_water_ml` — the armed rat's roster
  cells, source `animals.json`, `null` when blank.
- Under **Tab** (`settings_from` `tab`, ADR-0281): the same rows, values and
  no-effect marks, but a setting set from a Rules editor box (each rule's
  edit fields, and `debias` with its mode and numbers), the session limit
  and each armed `reward_ul` / `pulse_ms` say `tab`; a setting with no box
  (`defaults.*`, a rule's `template`, its seeds, a landmark) says
  `rules.json`; `rules.active_profile` stays `tab`. There are no `animals.*`
  rows: the roster is not used under Tab.

The record was taken at Start. In the ADR-0281 workflow the shaping values
were fixed at Arm for the whole recording (Save, Reload and the Phase
dropdown were locked). New training sessions use the v3 plan above.
Records made before ADR-0281 may be
followed by `profile_set` / `rules_saved` / `rules_reloaded` rows in
`task/rules_<id>.csv`, which marked such a change after Start.

**Rows that had no effect** (v2, ADR-0283). A row gets `"in_effect": false`
when another setting the code reads switched it off that session. Each case
follows the code; a setting whose own value means "off" (`max_topups` 0,
`alt_veto_rate` 0, `max_same_run` 0) is not marked, nor what it makes
pointless.

- *Phase 3* (both "Settings from" positions):
  - generator `balanced`: every `sequence.debias_blocks.*` and
    `sequence.alternation_blocks.*` row;
  - generator `debias_blocks`: every `alternation_blocks.*` row, plus
    `debias_blocks.enabled` (this generator always runs the debias blocks)
    and `debias_blocks.alt_veto_rate`;
  - generator `intervention_blocks`: a block's rows other than its
    `enabled` when that block is off, and `debias_blocks.alt_veto_rate`
    unless both blocks run;
  - cue AM noise: `sequence.high_tone_hz` / `low_tone_hz`; cue tones:
    `cue.am_fast_hz` / `am_slow_hz`;
  - "Probe this session" off: `sequence.probe_blocks.block_len` /
    `windows`;
  - session limit off: `session_cap.max_minutes`, and
    `session_cap.max_trials` unless the reward was sized from the daily
    water;
  - `session_cap.water_at_chance_fraction`, unless the reward was sized from
    the daily water;
  - `reward.reward_ul` under Files, when the roster's `reward_ul` sized the
    reward.
  The roster rows are never marked.
- *Rules Shaping*:
  - `defaults.min_confidence`, `defaults.topup_cooldown_ms`,
    `defaults.rearm_refractory_ms` (each rule holds its own copy from load;
    `defaults.global_min_interval_ms` stays in effect);
  - `animals.daily_water_ml` (shaping does not use it);
  - a disabled rule: every row of it but `enabled`;
  - well rule: `nonstem_reward_prob` unless the credential is `choice`;
    `debias` (or `debias.*`) under `choice`; in a cap that runs, `debias.min`
    / `.max` in "fixed" mode and `debias.n` in "uniform" mode; `seed` and
    `debias.seed` when nothing random is drawn (only a non-stem probability
    below 1 under `choice` and a "uniform" cap draw), and `debias.seed` when
    the rule's own `seed` is set (a roll drawn with no rule seed uses
    `debias.seed`, so it stays in effect even under `choice`);
    `first_reward_on` /
    `first_reward_max_topups` with `first_reward` false;
  - landmark rule: `rearm_refractory_ms` with `rearm_on_exit` false.

`config/phase3.json` is now the file as the Phase 3 tab last loaded it
(launch, Reload or Save), byte for byte. It does not establish what ran.
Stop needs the session's own settings record. Missing or damaged evidence
leaves `task_params` empty; it does not erase trials or logged pulse widths.

**Older bundles** (ADR-0288): only when nothing says a settings record
was required can an archived `phase3.json` supply values. Look for the
resolved `reward.pulse_ms` and the original `pulse_ms_field` and
`pulse_ms_source` together (ADR-0223). Never fill gaps from defaults.
For a recording also require a matching summary older than v13. Summary
v13 spans both formats; without the record, ambiguous settings stay
unknown. From v14 a missing record is an error. An index
entry for the record (even `present: false`) or evidence in the manifest
such as a Tab cue mapping rules out this fallback. For both formats, check
the limit, cue side, reward width and reward source against the manifest.
Early v1 Files records could label the Pulse box `tab`. Rules Shaping bundles made before
ADR-0280 or started unarmed may have no record. The checker reports
unidentifiable history as **not checked**, a missing required or invalid
record as a **config error**. Free needs an explicit empty list.

## `session_registry.csv` (v10)

The cross-session index — one row per bundle, a full [idempotent
rebuild](glossary.md#idempotent-rebuild) of everything under the recordings roots
(ADR-0081, 0113). Bundles labelled `test` (ADR-0244) are left out, like the
ignore list. The file opens with a `# schema_version=10` comment line followed
by the build's **provenance header** (ADR-0157) — `# built_at=<local ISO time>`,
`# code_commit=<short sha, "+dirty" if uncommitted changes, or unknown>`,
`# roots=<JSON list of the folders scanned, in scan order>`, and one
`# <input>_sha=<12-hex content hash or absent>` line for each joined input
(`daily_log`, `note_tags`, `session_ignore`, `rig_log`) — so a reader can tell which folders
and which inputs shaped the file. Readers must skip every leading `#` line (the
shared `read_commented_csv` does; `session_registry.registry_meta` parses them
back). Then these columns:

- **Identity / timing:** `session_id, animal, date, start_iso, duration_s`.
  `animal` comes from what Start wrote: `animal_state.json`, then the
  manifest, then the folder name; the summary only when none of these names
  one, so a conflicting summary never relabels a session (v8; ADR-0311).
- **Husbandry** (preferred from the bundle's `animal_state.json`, else a
  `(animal, date)` join against `daily_log.csv`): `husbandry_source`
  (`daily_table`/`start_dialog`/`manual`/`daily_table_join`/`none`), `weight_g`,
  `baseline_g`, `pct_baseline`, `hours_since_water`.
- **Water channels:** `task_reward_ml` (auto rewards, from the summary's
  `estimated_water`: Phase 3 trial rewards, or the rule-fired rewards of a
  Rules Shaping session; ADR-0245), `manual_reward_ml` (operator GUI-button reward dispenses,
  from the summary's `manual_water`; ADR-0084, supersedes 0078), the daily
  table's supplemental top-up as three columns — `supp_water` (legacy free
  text), `supp_water_ml` and `supp_access_min` (the v4 numeric split, v3 of this
  file; ADR-0160) — and `water_on`/`water_off` (restriction span). The task and
  operator reward channels are disjoint, so `task_reward_ml + manual_reward_ml`
  is a correct reward total; the others are separate figures.
- **Cued task** (verbatim from the summary's `cued_task`/`phase3_stats` block,
  ADR-0052, except for repeated rows; see the history flag below): `trials_total, completed, correct, incorrect, accuracy_cum,
  high_accuracy, low_accuracy, side_bias_left, side_bias_right, reward_rate,
  seed`.
- **Cues played** (v7, replacing `high_tone_hz` / `low_tone_hz`; from the
  summary's `tones` block; ADR-0283): `cue_set`, a word built from the cue
  type and its two values, HIGH first (`tone_8000_4000`, `am_noise_32_2`),
  described in `session_registry_cue_sets.csv` below; and
  `high_tone_is_left` (the HIGH cue - the fast rate under AM noise,
  ADR-0222 - was the left side). The same sounds always give the same word;
  a summary made before AM noise existed played tones. Blank when no cue was
  recorded (shaping sessions).
- **Excursions / compliance** (from the summary's `locomotion`/`behavior_stats`
  block; ADR-0080 mapping): `total_excursions` (= `total_choices`),
  `stem_choices`, `nonstem_choices`, `stem_compliance` (= `compliance_cum`).
- **Session metadata** (from `session_meta.json`): `trainer, stage, stage_source,
  reward_type`.
- **Cross-stream clock sync** (v4; from the bundle's `sync/clock_fit_<id>.json`,
  written by `sync_fit`; ADR-0188): `sync_method` ∈ `led-fit` (a usable
  video↔firmware clock fit exists) | `failed` (LED fiducials were seen but no
  usable fit — actionable, flagged by `records_check`) | `host-t0` (never fit, or
  no LED fiducials in frame), and `sync_residual_ms` (the fit's residual spread,
  MAD in ms, when `led-fit`; blank otherwise). Derived from the fit's own numbers,
  not the manifest's `fiducial.method`.
- **Rig notes** (v5; from the resources repo's `records/rig/rig_log.jsonl`;
  ADR-0235): `rig_notes_n` (how many rig-wide notes were in effect at any point
  during the session — their period overlaps `start_iso` .. `start_iso +
  duration_s` and they cover all rats or this one), `rig_bugs_n` (how many of
  those are in the `bug` category), and `rig_note_ids` (their ids,
  `;`-separated, oldest first). All three are blank when the rig log file does
  not exist, and 0 / empty for a session with no `start_iso`. The notes
  themselves are never copied into bundles; this join is the only link.
- **Session labels** (v6; ADR-0244, resolved as described under
  `session_meta.json`): `session_mode`, `epoch`, `session_group` (blank for a
  bundle without one), `test` (always `False`, since test bundles are left
  out). A Cohort 1 row reads `phase3`, `task`, blank, `False`.
- **History flag** (v8; ADR-0311): `history_flag`, blank when the row is the
  summary as recorded. A recording continued mid-task (ADR-0198) repeats
  trial rows of an earlier recording of the same animal and day; each row
  (same trial number and start time) counts only in the earliest recording
  whose summary counted it (scored by that recording's end, with its file
  agreeing with the summary's completed trials and pulses). When an earlier
  holder's counting can't be shown, the later row keeps the row and reads
  `unverified:<earlier session_id>` with a blank `task_reward_ml`. Excursion
  and compliance columns stay as recorded. A later row whose own file
  disagrees with its summary also reads `unverified:<its own session_id>`
  with a blank `task_reward_ml`. The later row reports, over the rows its
  summary counted less those credited earlier, its own `completed`, `correct`,
  `incorrect` and rates (recomputed with `phase3_stats` over its own rows;
  `trials_total` stays the planned length) and its own `task_reward_ml` (the
  summary's water times the share of its task pulses not repeated), and reads
  `repeats:<earlier session_id>:<rows>` (`;`-joined if several), plus
  `;water_unknown` with a blank `task_reward_ml` when pulses of several
  widths or inconsistent counts make the share meaningless. A pre-Start row
  found in no earlier recording stays counted. Summaries are never changed.
- **Delivery evidence** (v9; ADR-0312), from `task/deliveries_<id>.csv`:
  `delivered_liquids` (supported volume per liquid in mL,
  `sucrose_10pct:0.140;water:0.060`), `unknown_deliveries` (sent valve commands
  with no volume estimate: uncalibrated valve, R1/R3) and
  `uncertain_deliveries` (writes that failed part-way). A bundle without a
  ledger leaves liquids and uncertain blank (not recorded, not zero) and takes
  `unknown_deliveries` from the summary's `unknown_pulses` + `other_valve_pulses`.
  The daily water calculation (`core/records/daily_water.py`) reads these.
- **Progression evidence** (v10; ADR-0313): `earned_in_window`, the session's own
  saved `progression` line (earned rewards in the benchmark window, time
  observed, saved benchmark; "at least N" when incomplete). Blank when the
  procedure has no benchmark or the recording predates it; never pooled across
  sessions, never a verdict. There is no days-per-phase column: the operator
  decides what counts as a training day.
- **Delivery check** (v10; ADR-0313): `delivery_check`, why the delivery ledger
  on disk may be missing deliveries, `;`-joined (`core/reward/delivery_check.py`,
  shared with the bundle checker): `delivery_record_missing` (summary v16+
  without `delivery_record`), `ledger_write_failed` (the record says the last
  save failed; before v16, a failure note), `ledger_missing` (summary v16+ with
  no ledger), `ledger_unreadable` (cannot be opened, or not a ledger header),
  `ledger_unreadable_rows`, `ledger_unfinished` (rows still in progress),
  `ledger_behind_summary` (the summary counts more hand presses than the
  ledger holds), `ledger_disagrees_record` (row or uncertain count differs
  from `delivery_record`) or `ledger_disagrees_summary` (the task volume
  differs from the summary's, when the summary took it from the ledger).
  Blank = nothing known to be missing; recordings before v16 are flagged only
  for a failure note. Any value withholds that day's supplement estimate.
- **Plan** (v10; ADR-0313): `procedure`, the prepared plan's frozen procedure
  name, and `session_edits`, this session's own changes (`path=value` per
  edited setting, `probe off`) or `none`. Blank when the recording has no
  prepared plan (older recordings, Free).
- **Provenance:** `bundle` (the session folder **relative to its root** — for a
  bundle directly under a root, just the session id) and `root` (the absolute
  recordings root it was found under; with duplicates across roots, the
  first root with a readable JSON-object manifest wins, as in daily water
  accounting, ADR-0350). Discovery does not compare copies. The registry
  takes the animal from animal state, then manifest, folder and finally
  summary. A conflicting summary can still supply figures; this alone
  does not create a dispute or withhold a daily estimate. See the
  [manual check](operator-runbook.md#7-stop) for FW-0116.
  `session_registry.bundle_path(row)` re-joins them,
  and still accepts a v1 row (absolute `bundle`, no `root`).
- **Wide tag columns:** one `tag_<name>` per tag in the *current* `note_tags.json`
  vocabulary (0 when the session has none) — a convenience projection of the tidy
  file below; the column set follows the vocabulary and so is not fixed.

## `session_registry_tags.csv` (v10)

The [tidy](glossary.md#tidy-long-format), churn-proof form of the tag tallies —
stable across vocabulary edits. Leading `# schema_version=10` comment line (the
number tracks the registry's; the columns are unchanged since v1), then:

`session_id, tag, count` — one row per `(session, tag)`, `count` summing that
tag's presses in the session (a counter tag reads as its running total; ADR-0074).

## `session_registry_cue_sets.csv` (v10)

The lookup table for the registry's `cue_set` words (ADR-0283), written by the
same build. Leading `# schema_version=10` comment line (tracks the registry's
number), then:

`cue_set, cue, stimulus, parameter, value` — one row per cue set, cue and
parameter, sorted by word, each set listed once however many sessions used it.
`cue` is the trial file's `choice_cue` label (`HIGH`, `LOW`), so a trial joins
to its sound through its session's `cue_set`. `parameter` depends on the
stimulus: `tone_hz` (the pitch) for `tone`, `rate_hz` (the modulation rate) for
`am_noise`. Example:

```
cue_set,cue,stimulus,parameter,value
am_noise_32_2,HIGH,am_noise,rate_hz,32
am_noise_32_2,LOW,am_noise,rate_hz,2
tone_8000_4000,HIGH,tone,tone_hz,8000
tone_8000_4000,LOW,tone,tone_hz,4000
```

A new cue type, or a set with more cues, adds rows here, not registry columns.
Which side a cue meant is per session (`high_tone_is_left` in the registry),
not part of the set.
