# Bundle data dictionary

How to read a recorded session without the rig code: what each file in a
[session bundle](glossary.md#session-bundle) holds, which clock its times are
on, and the seven traps that give quietly wrong numbers if you miss them.

From [ADR-0299](decisions/0299-start-only-activation.md), each task starts
with its recording. The shaping manifest's `armed` flag means the plan was
installed, not that a pulse fired. Older `auto:rules_pre_start` notes describe
water outside the session. Do not add it to the session's task count.
For cued movement totals, closed-gate observations are excluded even if
the display did not refresh during the gap. No older bundles are rewritten.

Two standalone examples read the core streams and list video segments.
They do not audit completeness or reconstruct daily totals:

- [`examples/load_bundle_minimal.py`](../examples/load_bundle_minimal.py) - Python 3.8+,
  standard library only: `python examples/load_bundle_minimal.py <bundle_dir>`.
- [`examples/load_bundle_minimal.m`](../examples/load_bundle_minimal.m) - MATLAB
  R2020b+, no toolboxes: `matlab -batch "addpath('examples'); load_bundle_minimal('<bundle_dir>');"`.

Each bundle also describes itself in `config/format.json` (token lists, trial
column meanings, stream notes). From format 8 (December 2026) it also lists
every file below under `files` with its columns, the whole sidecar column row
under `sidecar_columns`, how `cam_block_id` wraps (`cam_block_id`), the axes of
`head_dir_deg` and the excursions file's version and labels
([ADR-0252](decisions/0252-complete-format-json-and-shared-block-id-anchor.md)).
Column lists are not repeated here; read them from `format.json`, the file's own
column row, or the ADRs linked below.

## File map

A bundle is one folder `<animal>_<YYYYMMDD_HHMMSS>/` (the session id). "Key" is
the name under `streams` in the manifest.

`START_FAILED.txt` means Start was not confirmed. Preserve the folder and
marker. A manifest inside (`UNPUBLISHED.json` or even `session_<id>.json`
if locked) is not a registered session. Partial files cannot establish
that no activity occurred. An early disk failure can prevent even the marker
([ADR-0297](decisions/0297-confirm-recording-at-start.md)).

**Video is optional from format 12.** Read the manifest's `video.segments`
in order, not just `streams.camera_video`. The plain video and sidecar
names below describe segment 1. Later pairs have `_v02`, `_v03`, etc.
Check `ended_by` and `close_incomplete` before using coverage. A missing
`video` block means the older single-video layout, not a deliberate gap.

**For training settings**, use `config/session_settings_used.json`, not
the copied inputs. The [v3 plan](records-schema.md#session_settings_usedjson-v3-prepared-training-plans)
records effective values, sources and edits, plus the initial cued schedule
and probe draws. Actual attempts and omissions are in the trial log. Free
Recording has a v2 record with `settings: []`. Never fill gaps in an
older record from today's configuration.

| File (inside the bundle) | Key | What it holds | Times |
| --- | --- | --- | --- |
| `session_<id>.json` | - | The manifest: session id, animal, start/end (`t0`, `t_end`), `streams`, `provenance`, `firmware_resets`; from schema 5 the labels `session_mode`, `epoch`, `session_group`, `test`, `ephys`; from schema 6 `streams` paths are relative to the bundle folder ([ADR-0048](decisions/0048-host-session-orchestration-and-manifest.md), [0244](decisions/0244-session-metadata-contract.md), [0249](decisions/0249-bundle-relative-stream-paths.md)) | host wall clock |
| `task/phase3_<id>.csv` | `phase3_task` | One row per trial attempt ([ADR-0047](decisions/0047-phase3-return-schedules-and-session-log.md), [0119](decisions/0119-trial-edit-append-only-history.md)) | `*_iso` host; `*_fw_ms` firmware |
| `task/phase3_<id>_excursions.csv` | `phase3_excursions` | One row per trip away from the hub ([ADR-0109](decisions/0109-phase3-excursion-event-log.md), [0239](decisions/0239-excursion-labels-weight-before-t0-safe-shutdown.md)) | host |
| `task/rules_<id>.csv` | `rules_task` | Rules Shaping sessions only: one row per rule event; no `#` lines ([ADR-0245](decisions/0245-rules-shaping-session-mode.md)) | host |
| `task/manual_pulses_<id>.csv` | `manual_pulses` (format 9+) | One row per Experiment Control Solenoid-test press between Start and Stop, any valve; `counted = 1` rows are the summary's `manual_water`. Presses before Start and valves fired by other programs are not listed. Format 11 (schema 2) adds `calibrated` (only a declared R2 with a measured curve for that port and liquid) and `liquid` (its declared liquid; `liquid` and `ul` are blank when uncalibrated, and the full grid is in `config/valve_liquids.json`), `outcome` (`sent`, `uncertain`, `failed`) and `delivery` (the row in `deliveries`). `fw_ms` is the echo the delivery ledger credited to this press, blank when none or ambiguous ([ADR-0257](decisions/0257-manual-pulse-file-in-the-bundle.md), [ADR-0307](decisions/0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md)) | `host_iso` host; `fw_ms` firmware |
| `task/deliveries_<id>.csv` | `deliveries` (format 11+) | One row per valve command the host tried between Start and Stop, task and manual: `delivery` number, `source` (`task`/`manual`), `reason`, `rule_id`, `event` (a reward and its top-ups share one; a label, not a count, with gaps where a command was refused), `ref`, `port`, `sol`, `valve`, `pulse_ms`, `liquid`, `calibrated`, `ul` (as in `manual_pulses`), `outcome` (`sent`, `uncertain`, `failed`, `stopped`, `backstop`), `ack` (`acknowledged`, `ambiguous`, `none`) and the credited echo's `fw_ms`. An echo is credited only when exactly one command of that port, valve and width was written within 1 s before it; the header counts unmatched echoes. An `uncertain` row can still be acknowledged: the valve was commanded although no water was counted, so a Phase 3 trial can then show `reward_cmd_fw_ms` without a counted reward ([ADR-0307](decisions/0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md)) | `host_iso` host; `fw_ms` firmware |
| `serial/serial_<id>.csv` | `serial_full` | Every firmware line received during the session, verbatim ([ADR-0178](decisions/0178-full-verbatim-per-session-serial-capture.md)); grammar in [`firmware/PROTOCOL.md`](../firmware/PROTOCOL.md). Before ADR-0178: `serial/sensors_<id>.csv`, beams and licks only | host at receipt + firmware ms |
| `tracking/<id>_tracking.csv` | `tracking` (format 12+) | One row per tracker result, including during video gaps. Join to a saved frame only when both `video_segment` and `video_frame_idx` are present. | host + camera |
| `video/<id>.mp4` or `.mkv` | `camera_video` | First video, if any (H.264 or lossless FFV1) | see Trap 7 |
| `video/<id>.csv` | `camera_sidecar` | One row per saved frame: `frame_idx`, `host_unix_s`, `rig_ms`, `cam_block_id`, `cam_timestamp`, tracker `track_*`, `track_src_block_id`, `head_*`, `task_*`; from format 8 a last column `cam_block_id_unwrapped` ([ADR-0181](decisions/0181-camera-clock-facts-in-the-sidecar.md), [0252](decisions/0252-complete-format-json-and-shared-block-id-anchor.md)) | camera + host |
| `video/<id>_dlc_head.csv` | `dlc_head` (schema 6+) | DeepLabCut-Live head points per frame, keyed by `cam_block_id`; files from December 2026 also have `cam_block_id_unwrapped` ([ADR-0224](decisions/0224-dlc-live-head-preview.md), [ADR-0250](decisions/0250-unwrapped-block-id-in-dlc-head.md)) | camera frame id |
| `video/<id>_camera_stats.json` | `camera_stats` (schema 6+) | Frame counts and drops, measured frame rate `fps_measured`; camera settings (from WP-3C4 also exposure, gain, frame-rate setting, pixel format under `settings.acquisition`); `task_position`: the task's point source and tracked frames per source, and from 2026-12-17 `head_rejected_frames`, head centres rejected as off the body ([ADR-0230](decisions/0230-dlc-head-as-task-position.md), [0324](decisions/0324-dlc-head-plausibility-check.md)) | - |
| `video/<id>_background.png` | `camera_background` (schema 6+) | Empty-rig reference image | - |
| `summary/session_summary_<id>.{json,txt}` | `summary_json`, `summary_text` | Behaviour and water summary written at Stop ([ADR-0071](decisions/0071-session-behavioral-summary.md)). From schema 17 a Rules summary's `progression` gives the earned rewards within the saved benchmark's window of training time, with no verdict ([ADR-0310](decisions/0310-earned-rewards-in-the-benchmark-window.md)); fields in `records-schema.md` | - |
| `summary/notes_<id>.jsonl` | `notes_events` | Operator and automatic notes. `trial_index` is the Phase 3 trial in progress, counted from 0 (`null` without a trial): trial number = `trial_index` + 1, the trial CSV's `trial`. Text summaries from code before [ADR-0331](decisions/0331-one-based-trial-numbers-for-people.md) printed the 0-based value as "trial N"; from it they print the trial number. Live sessions switch at the merge that brings ADR-0331 into the live checkout, not on the date it was written; the bundle does not record which code wrote it, so compare the text with the summary JSON's `trial_index` when it matters | host |
| `config/` | `config_dir`, `config_snapshot` | Input copies (zones, task, rules, calibrations, models, loaded camera `.pfs`), effective settings record, `format.json`, `runtime_params.json`, `session_meta.json`, `animal_state.json`; `config_snapshot.json` lists copies with checksums ([ADR-0072](decisions/0072-per-session-config-snapshot.md)) | - |
| `config/valve_liquids.json` | `valve_liquids` (format 10+) | Every session mode, Free Recording included: the operator's liquid per port (`left`/`right`/`center`) and valve (`R1`/`R2`/`R3`) as tokens (`sucrose_10pct`, `water`, `null` = empty), and `task_valves`, the valve(s) the task rewards from (`[{"port": "center", "valve": "R2"}]`; `[]` for Free). Locked from Start to Stop. Older bundles have only the settings' port → liquid `loaded` map; read it as R2 ([ADR-0306](decisions/0306-declare-the-liquid-in-each-reward-valve.md)) | - |
| `sync/clock_fit_<id>.json`, `sync/led_events_<id>.csv` | `sync_clock_fit`, `sync_led_events` | Video-to-firmware clock fit, added later by `python -m tmaze.tools.sync_fit` ([ADR-0154](decisions/0154-sync-stream-manifest-format-registration.md)) | camera + firmware |

Session-level records (weights, water, annotations, the session registry) live
outside the bundle; see [`records-schema.md`](records-schema.md). Derived data
(offline DeepLabCut and so on) is in [`derivatives_format.md`](derivatives_format.md).

All current modes have manual-pulse and delivery logs. Phase 3 adds the
two `phase3_*` files, Rules Shaping adds `rules_<id>.csv`, and Free
Recording (`free`) has no automatic task log.

## Clocks

- **Host wall clock** (`*_iso`, `host_unix_s`, `t0`): the PC's clock. Shared by
  every file, but serial lines are stamped when they *arrive*, which is about
  60 ms after the event (the clock fit for `600_20261204_152407` measured a
  median host lag of 60.8 ms). Good for ordering, not for millisecond timing.
- **Firmware clock** (`*_fw_ms`, the ms field of every serial line): the
  Arduino's `millis()`. It restarts when the broker first opens the port and
  when Free Roam is pressed, so the same ms value can occur twice in a
  session ([glossary: session clock](glossary.md#session-clock)).
- **Camera clock** (`cam_timestamp`, ns): the camera's own counter, one value
  per frame. The clock fit links it to the firmware clock (Trap 6).

## The seven traps

### Trap 1 - `#` header lines

Most CSVs start with lines beginning `#`. They carry metadata (session id,
protocol version, settings), not data; the first line without `#` is the column
row. Two styles exist: `# key: value` (video sidecar, DLC head file) and
`# word key=value key=value` (trial and excursions files). A plain
`pandas.read_csv` or `readtable` without skipping them misreads the file. The
serial file has `#` lines and no column row, and its rows have different
numbers of fields per line type, so read it line by line.

### Trap 2 - superseded attempts and `UNCUED` trials

The trial file keeps every attempt. When a trial is run again after a Pause, the rat makes
a trial trip with no cue, or (in files before
[ADR-0304](decisions/0304-remove-back-and-keep-a-started-trial-past-the-limit.md) and
[ADR-0305](decisions/0305-remove-the-phase3-repeat-button.md) removed them) the operator
pressed Repeat or Back, the old attempt stays with
`superseded = 1` and the re-run gets `attempt = 2` and an `edit` of
`repeat` / `back` / `uncued` / `pause` ([ADR-0119](decisions/0119-trial-edit-append-only-history.md),
[0171](decisions/0171-uncued-commit-is-not-a-trial.md)). **Drop `superseded == 1` rows
before counting behaviour (trials, accuracy), but not before counting water:**
a preserved attempt can hold a paid reward (`reward_cmd_iso`, `topups`).
From format 11 use the delivery log for sent commands, not the sum of
trial, manual and delivery rows. Unknown volume or an uncertain send is
not zero; a sent command is not proof of consumption.
A row that still says `UNCUED` (not re-run before
the session ended) was not a choice: leave it out of accuracy. `ABANDONED` rows
are not choices either. No Cohort 1 session has any of these rows, but Cohort 2
sessions can.

From trial-file `proto=14` ([ADR-0302](decisions/0302-lick-order-and-attempt-endings.md))
four trailing columns say how an attempt *ended*: `ended_by` (`interrupted`,
`completed` or blank), `interrupt_iso`, `interrupt_stage` (`before_choice`,
`return` or `collection`) and `interrupt_cause` (`operator`, `fault` or `stop`).
They are blank in older files, so blank means "not recorded", never "not
interrupted". From [ADR-0303](decisions/0303-interrupted-attempts-in-both-tasks.md)
Pause and Stop fill them: an attempt paused before any choice stays as an
unscored, labelled `superseded` row and its trial re-runs with `edit = pause`
after the rat's next fresh departure (never after the time limit or Stop); a
scored choice whose return or collection was interrupted keeps its score
(`interrupt_stage` `return` or `collection`) and the task moves on. After an
interrupted `return` `trial_end_iso` is blank (never Stop or Pause time); after
an interrupted `collection` the completed return stays recorded. Neither is re-run. In short, **before the choice the trial is
retried; after it the trial continues and the next one starts.** A collection
lick received before the Pause but delivered after it is still recorded for the
reward it collected. Stop labels only an attempt still in
progress. Only the newest reward can be labelled `collection`: an earlier reward
that was never licked and was followed by a later reward stays unlabelled, which
says nothing about whether the rat drank it
([ADR-0305](decisions/0305-remove-the-phase3-repeat-button.md)). An interruption is independent of the
choice: an unscored attempt is not an incorrect one and does not enter accuracy,
a scored choice stays scored when the return was interrupted, and
`interrupt_iso` is never a return or a collection time. A missing
`lick_time_iso` does not prove the rat did not drink.

`lick_time_iso` is the host **receipt** time of the lick line (the same stamp as
the serial capture; every other `*_iso` is a host decision time). It is never
earlier than `reward_cmd_iso` (the audit flags a lick even 1 ms earlier). Sessions recorded by earlier code could, when
serial lines reached the task late, hold a lick that was received *before* the
reward: the bundle check now flags those rows (`trials:lick_order`), and their
collection time is wrong; the lick lines in the serial file are unaffected.

The excursions file has its own version, `proto=` on its first line. In
`proto=1` files (every Cohort 1 session, before ADR-0239) **every** stem trip is
marked `scored`, so their `scored` count is too high. `proto=2` files mark
`scored` / `uncued` / `denied` from the task's own decision.

### Trap 3 - beam and lick polarity

Serial lines `S,<i>,<state>` (body beams) and `L,<i>,<state>` (licks) changed
meaning in firmware protocol 8 (2026-09-15; [ADR-0164](decisions/0164-correct-sensor-state-polarity.md)):

| `format.json` `sensor_polarity` | `state = 1` means |
| --- | --- |
| `corrected` (protocol 8 and later) | beam broken / tongue on the port |
| `legacy_inverted` (before 8) | resting (beam clear / no contact) |
| `unknown` or missing (older bundles) | decide it yourself, see below |

For `unknown`: use the firmware protocol from a `0,PROTO,<n>` or
`<ms>,VERSION,<n>,...` line in the serial file. Captures from before firmware
v9 (all of August and most of September 2026) have neither; then the data
decides, because a crossing or lick lasts well under two seconds while rest
lasts minutes. Both examples do this, with the same rule as the rig's
`tmaze.core.sync.spans.infer_polarity`; they agree with it on the August,
September and December bundles checked.

### Trap 4 - absolute paths in the manifest

Manifests before schema 6 (all of Cohort 1) store full paths on the rig PC
(`C:\Users\Celine\Documents\t-maze_recordings\...\<id>\task\...`). A copy on the
archive drive or another PC still lists those paths, and on the rig PC they may
point at the *original* folder instead of your copy. Keep the part after the
`<session id>` folder and put it under the bundle you are reading
([path rebasing](glossary.md#path-rebasing)). The `sync/` paths are always
relative. From manifest schema 6 (December 2026) every path is relative to the
bundle folder with `/` separators (`task/phase3_<id>.csv`), so you only join it
onto the folder you are reading ([ADR-0249](decisions/0249-bundle-relative-stream-paths.md)).
Schema 6 also lists the DLC head file, camera stats and background image when
they exist; in older bundles find them by their usual names.

### Trap 5 - the 16-bit frame counter

`cam_block_id` (video sidecar, DLC head file) counts 1, 2, ... 65535 and then
starts again at **1** ([ADR-0241](decisions/0241-cam-block-id-wraparound.md)).
At 25 frames per second that is every 44 minutes; the long recording
`600_20260803_125810` restarts twice. Joining two files on the raw value
silently pairs frames 44 minutes apart, so **unwrap first**: add 65535 at each
restart, separately in each file, then join. The DLC head header in Cohort 1
files says the counter "restarts at 0"; that text was wrong, it restarts at 1.

DLC head rows are not always in frame order: an answer can be written one row
after the next frame's `skipped` row, also right at a restart
(`65533, 1, 65535, 3`). "Every big drop is a restart" counts that as two
restarts and loses every later row (three Cohort 1 sessions have this). Unwrap
by the **shortest step** instead: each id moves from the previous one by the
smallest distance around the 1..65535 cycle, forward or back, as both examples
do. DLC head files from December 2026 carry the result as
`cam_block_id_unwrapped`, counted from the file's first row; unwrap the
sidecar's `cam_block_id` the same way and join on it
([ADR-0250](decisions/0250-unwrapped-block-id-in-dlc-head.md)).

From format 8 the sidecar has `cam_block_id_unwrapped` too, as its last
column, and both files count from the same frame (the `block_id_anchor` header
line in each), so **join the two written columns directly**; no unwrapping is
needed. When only the DLC file has the column (format 7), unwrap the sidecar
yourself as above
([ADR-0252](decisions/0252-complete-format-json-and-shared-block-id-anchor.md)).

`track_src_block_id` is the `cam_block_id` of the frame the tracker actually
analysed. The `track_*` columns are the latest finished tracker result, often a
frame or two old, so join tracker output on `track_src_block_id`, not on the
row's own frame ([ADR-0040](decisions/0040-tracking-off-grab-thread.md)).
`frame_idx` counts saved video frames from 0 and is the frame number in the
video file.

### Trap 6 - applying the clock fit

`sync/clock_fit_<id>.json` links firmware ms to camera ticks:

```
cam_timestamp = offsets[segment] + rate * firmware_ms
firmware_ms   = (cam_timestamp - offsets[segment]) / rate
```

`rate` and `offsets` are under `fit`; use only fits whose `verdict` is `ok`
([glossary: clock fit](glossary.md#clock-fit--drift)). `segment` counts
[firmware clock segments](glossary.md#firmware-clock-segment): start at 0 and
add one each time the ms value in the serial file goes backwards, **counting
from the first line of the whole file**.

Fits written by `sync_fit` v5 or later (December 2026 on) list every segment
under `segment_bounds`: its first and last serial line, firmware ms and host
time (`first_host_unix_s`, ...), and whether it was `fitted`
([ADR-0251](decisions/0251-clock-fit-segment-bounds.md)). A firmware-ms value
alone does not say its segment, because every segment starts near 0. Use the
host time the same row carries (a trial row's `*_iso` twin of the `*_fw_ms`
column, a frame's `host_unix_s`) together with the firmware ms: the segment is
the one whose firmware ms range holds the value (give or take 1 s) and whose
"host time minus firmware time" matches the event's within 5 s. Do not pick it
by host time alone: a trial's `*_iso` is when the PC decided, which can come
before the new segment's first line arrived. The examples'
`segment_of_event` / `apply_clock_fit` / `invert_clock_fit` (and the rig's
`tmaze.core.sync.clockfit`) do this and give `None` (NaN in MATLAB) for an
event that fits no segment; skip such events. A segment with `fitted: false`
had no matched LED blinks and cannot be placed.
Older fits have no `segment_bounds`; all of them have a single segment.

To place a serial event in the video: firmware ms -> camera ticks -> nearest
`cam_timestamp` in the sidecar -> `frame_idx`. Typical residual spread is about
10 ms (MAD). Sleep sessions without maze LED activity cannot be fitted.

`cam_timestamp` values (about 1.7e16) are larger than a double holds exactly;
a double keeps them to about 2 ns, which is fine here. Read them as 64-bit
integers if you need them exact.

### Trap 7 - head direction axes and video time

`head_dir_deg` (sidecar) is measured on the **image**: 0 = toward image right,
90 = toward image **bottom** (image rows count downward), range -180 to 180
([glossary: head direction](glossary.md#head-direction)). For the usual
counter-clockwise maths angle, negate it. In Cohort 1 head tracking was off, so
the column is blank; the task position came from DeepLabCut-Live
(`task_position: dlc_head` in the sidecar header). From 2026-12-17 the header's
`task_position_head_check` gives the pixel limits a head centre must meet to
drive the task, or `off` ([ADR-0324](decisions/0324-dlc-head-plausibility-check.md)).

**Never use the video file's own timestamps.** The encoder writes them at a
perfect nominal frame rate, but the real rate differs and frames can be dropped
([ADR-0181](decisions/0181-camera-clock-facts-in-the-sidecar.md)). Frame
times come from the sidecar: `cam_timestamp` (camera clock) or `host_unix_s`
(host clock, coarse).

## Smaller things worth knowing

- **TTL twin lines.** From firmware v9 every Open Ephys TTL pulse also appears
  in the serial file as `<ms>,TTL,<CHOICE|RETURN|TONE_ON|TONE_OFF>,1`, at the
  pulse's rising edge ([ADR-0193](decisions/0193-firmware-proto-v9-nonblocking-ttl-twins-version.md)).
  A cue onset therefore shows up as both `CUE,ON` and `TTL,TONE_ON`; count one.
- **Glued lines.** Five Cohort 1 rat-600 sessions that ran past 2 h 46 min on
  the firmware clock have `TONE_OFF` lines missing their line break (fixed in
  firmware at Gate 1a; ADR-0247). A line like `...,TTL,TONE_OFF,110093420,S,5,1`
  is two lines; split it after `TONE_OFF,1`.
- **Sidecar `# animal:` header.** Cohort 1 sidecars say `animal: animal`; use the
  manifest's `animal` (fixed for new sessions by ADR-0240).
- **Session labels.** A manifest without `session_mode` / `epoch` / `test` (every
  Cohort 1 bundle) means a Phase 3 task session, not a test, no ephys.
- **Firmware resets.** `firmware_resets` in the manifest lists Arduino reboots
  the host noticed; each one also restarts the firmware clock (a new segment).
- **Video segments and the tracking file (format 12).** A session may have no
  video or several video segments listed in the manifest's `video` block;
  segment 1 is `video/<id>.mp4`, later ones `video/<id>_v02.mp4`, ... (until
  the video toggle every new session has one). Never treat `video/<id>.mp4` or
  its sidecar as the whole session when the block lists more than one.
  Positions for the whole session, with or without video, are in
  `tracking/<id>_tracking.csv`: one row per tracker result, `video_segment` /
  `video_frame_idx` filled only for a frame the video confirmed it saved
  (blank never means "probably this frame"), and a header-only file when
  tracking was off ([ADR-0314](decisions/0314-video-segments-tracking-file-and-their-readers.md),
  [ADR-0315](decisions/0315-session-tracking-file-and-segment-history.md),
  [records schema](records-schema.md#video-segments-and-the-tracking-file-format-12-manifest-v7-adr-0314-0315)).
  Both examples list the segments and warn.

## Keeping this current

When a writer changes a file's layout, update this page, `format.json`
(`bundle_format.FORMAT_VERSION` and its `files` / `sidecar_columns` lists), and
both examples together. `host/tests/test_bundle_format.py` fails when a stream
key or a sidecar column is missing from `format.json`; the tests in
`host/tests/test_load_bundle_example.py` run the Python example on the golden
fixture, a trimmed real bundle (`host/tests/fixtures/real_trimmed/`) and small
files written by the rig's own writers.
