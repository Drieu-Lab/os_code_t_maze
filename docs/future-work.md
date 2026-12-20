# Future work backlog

A running list of **candidate code changes** that have been deliberately deferred
- ideas worth doing later but out of scope for the change that surfaced them.
The goal is that a future reader (human or agent) can reconstruct the idea, its
motivation, and where it fits without the original context in the room.

## How this differs from other docs

- **ADRs (`docs/decisions/`)** record decisions *already made* - immutable,
  "why we did X." This backlog is the opposite: *candidates not yet decided*.
  When a backlog item is implemented, capture the reasoning in a new ADR and
  **remove the entry from this file** (or mark it Done with a link to the ADR).
- **Planning / Gantt (in the `os_code_t_maze_resources` repo)** is project and
  timeline planning. This file is narrower: concrete code changes (which module,
  which files, how to validate). If an item is really a project task, put it in
  the planning workbook instead.

## How to add an entry

1. Copy the **Entry template** below to the bottom of the **Entries** section.
2. Give it the next `FW-NNNN` id and fill in every field you can.
3. Add a row to the **Index** table.
4. Keep it proportional - a small idea is a few lines; a big one gets the full
   template.

**Status values:** `Proposed` (captured, not evaluated), `Deferred` (evaluated,
intentionally postponed), `Blocked` (waiting on something), `Done` (implemented
- link the ADR and consider removing).

## Entry template

```
### FW-NNNN: <short title>

- **Status:** Proposed | Deferred | Blocked | Done
- **Date added:** YYYY-MM-DD
- **Author / Agent:** <name, or "Agent (Cursor) on behalf of <human>">
- **Area / modules:** <files or subsystems this would touch>
- **Related ADRs:** <ADR links, or "—">

**Motivation / context.** Why this matters (scientific rationale, references,
the observation that prompted it).

**Sketch of approach.** Enough detail to reconstruct the idea.

**Evaluation / acceptance.** How we would validate it (tests, bench checks,
criteria).

**Effort / risk.** Rough size and the main risks or tensions.

**Open questions.** What still needs deciding.

**ADR needed?** Yes/No - and why.
```

## Index

| ID | Title | Area | Status |
|----|-------|------|--------|
| [FW-0001](#fw-0001-6040-sameswitch-transition-bias-in-sequence-generation) | ~60/40 same/switch transition bias | Trial-sequence generation | Deferred |
| [FW-0003](#fw-0003-multi-animal-association-and-irlow-saturation-tracking) | Multi-animal association + IR/low-saturation | Markerless tracker | Proposed |
| [FW-0005](#fw-0005-in-gui-rat-id-entry-firmware-animal-command--logger-file-roll) | In-GUI rat id entry (firmware `ANIMAL` command + logger file-roll) | Firmware + protocol + logger + GUI | Deferred |
| [FW-0006](#fw-0006-shared-base-class-for-still-frame-editors) | Shared base class for still-frame editors | Tracker tab UI | Done |
| [FW-0008](#fw-0008-phase-3-transition---firmware-correction-trials--spatially-gated-cue) | Phase 3 transition - correction trials + spatially-gated cue | Firmware + protocol | Deferred |
| [FW-0009](#fw-0009-triggerdispenser-decomposition-of-the-well-reward-rule) | Trigger/Dispenser decomposition of the well-reward rule | Rules engine | Done (ADR-0068) |
| [FW-0010](#fw-0010-deeplabcut-live-pose-estimation-for-body-part-tracking) | DeepLabCut-Live pose estimation for body-part tracking | Markerless tracker | Proposed |
| [FW-0011](#fw-0011-richer-colour-model-for-clustered-fragments-multimodalper-part) | Richer colour model for clustered fragments (multimodal/per-part) | Markerless tracker | Proposed |
| [FW-0013](#fw-0013-free-cpu-cores-during-recording-nvenc-or-encode-thread-cap) | Free CPU cores during recording (NVENC or encode-thread cap) | Camera recording | Partially done (ADR-0240: thread cap) |
| [FW-0014](#fw-0014-zone-entry-latency-floor-for-a-vision-triggered-cue-path) | Zone-entry latency floor for a vision-triggered cue path | Maze state + rules | Partially done |
| [FW-0015](#fw-0015-scoped-ratblocker-de-merge-restore-splitting-only-if-needed) | Scoped rat/blocker de-merge (restore splitting only if needed) | Markerless tracker | Proposed |
| [FW-0016](#fw-0016-migrate-trial-sequence--cue-identity-from-firmware-to-host) | Migrate trial-sequence / cue-identity from firmware to host | Firmware + protocol + host | Partially done (ADR-0046) |
| [FW-0017](#fw-0017-end-to-end-cue-onset-latency-from-the-firmware-cue-echo) | End-to-end cue-onset latency from the firmware CUE echo | Validation harness | Proposed |
| [FW-0018](#fw-0018-hardware-session-sync-fiducial-firmware-sync-ttl--camera-visible-led-barcode) | Hardware session sync fiducial (firmware `SYNC` TTL + camera-visible LED barcode) | Firmware + protocol + host session/camera | Proposed |
| [FW-0019](#fw-0019-one-reward-seam--rate-backstop-across-the-task-controllers) | One reward seam + rate backstop across the task controllers | Rules engine + Phase 3 host | Done |
| [FW-0020](#fw-0020-shared-choice-commit-edge-in-the-task-event-layer) | Shared choice-commit edge in the task-event layer | Task-event layer + task controllers | Done |
| [FW-0023](#fw-0023-shared-preview-producer-loop-helper) | Shared preview *producer* loop helper | Preview helpers + tab modules | Done |
| [FW-0024](#fw-0024-config-driven-phase-3-taskreward-parameters-parity-with-rules) | Config-driven Phase 3 task/reward parameters (parity with Rules) | Phase 3 host + config | Done (ADR-0070) |
| [FW-0025](#fw-0025-surface-the-brokers-link-health-in-the-gui) | Surface the broker's link health in the GUI | Broker + GUI status | Proposed |
| [FW-0027](#fw-0027-one-triggereffect-framework-behind-phases-1-2a-and-3) | One trigger/effect framework behind Phases 1, 2a and 3 | Rules engine + task-event layer + Phase 3 host | Proposed |
| [FW-0028](#fw-0028-scope-the-session-summary-to-the-startstop-window) | Scope the session summary to the Start/Stop window | Session controller + summary + stats cores | Proposed |
| [FW-0029](#fw-0029-real-water-timestamps--hours-since-water-in-the-daily-table) | Real water timestamps + hours-since-water in the daily table | Daily husbandry table + animal_state | Done (ADR-0101) |
| [FW-0030](#fw-0030-weekend-ad-libitum-water-accounting-in-the-daily-table--dashboard) | Weekend ad-libitum water accounting in the daily table + dashboard | Daily husbandry table + dashboard | Done (ADR-0100) |
| [FW-0031](#fw-0031-latching-toggle-on-note-tags-that-span-subsequent-trials) | Latching (toggle-on) note tags that span subsequent trials | Note tags + session notes + summary + Session panel | Proposed |
| [FW-0032](#fw-0032-per-port-leftright-reward-volume-calibration) | Per-port (left/right) reward-volume calibration | Reward calibration | Proposed |
| [FW-0033](#fw-0033-structural-cross-reference-hardening-for-the-coordinated-records) | Structural cross-reference hardening for the coordinated records | Records cores + Records Manager | Proposed |
| [FW-0034](#fw-0034-frozen-identity-columns-in-the-daily-table) | Frozen (pinned) identity columns in the Daily table | Records Manager Daily tab | Deferred |
| [FW-0035](#fw-0035-alternation-intervention-block-step-1-toward-an-adversarial-schedule) | Alternation intervention block (step 1 toward an adversarial schedule) | Phase 3 host (`core/phase3/`) | Done ([ADR-0107](decisions/0107-phase3-alternation-intervention-stack.md)) |
| [FW-0036](#fw-0036-retire-the-reward_incorrect-phase-3-shaping-aid-candidate-for-removal) | Retire the `reward_incorrect` Phase 3 shaping aid (candidate for removal) | Phase 3 host + config | Proposed |
| [FW-0037](#fw-0037-zone-dwell--consummatory-well-time-from-tracking--licks) | Zone dwell + consummatory well time from tracking + licks | Behavior stats + session summary | Proposed |
| [FW-0038](#fw-0038-join-the-days-baseline--water-context-into-the-session-summary) | Join the day's %baseline / water context into the session summary | Session summary + records cores | Proposed |
| [FW-0039](#fw-0039-firmwarehost-git-sha-provenance-stamp-in-the-session-data) | Firmware/host git-SHA provenance stamp in the session data | Session log + data-file headers | Proposed |
| [FW-0040](#fw-0040-latent-state-glm-hmm-model-of-behavioural-mode) | Latent-state (GLM-HMM) model of behavioural mode | Cross-session analysis (`analysis/`) | Deferred |
| [FW-0041](#fw-0041-reward-pressure--mode-transition-characterization) | Reward-pressure / mode-transition characterization | Cross-session analysis (`analysis/`) | Deferred |
| [FW-0042](#fw-0042-live-excursion-based-engagement-traces) | Live excursion-based engagement traces (trips/min, non-stem fraction) | Phase 3 host + live trace panel | Proposed |
| [FW-0043](#fw-0043-automatic-probe-block-triggers) | Automatic probe-block triggers (position / elapsed time / reward volume) | Phase 3 host (`core/phase3/probe_blocks.py`) | Done (ADR-0134) |
| [FW-0045](#fw-0045-in-fov-event-led-visual-fiducial-for-videoserial-alignment) | In-FOV event-LED visual fiducial (sensor/solenoid) for video<->serial alignment | Camera vision + sidecar + rig LED wiring | Done (Phase 1; ADR-0153/0154) |
| [FW-0046](#fw-0046-live-core-metrics-tab-fixes-engagement-definition--others) | Live-core Metrics-tab fixes (engagement definition + others) | Phase 3 live metrics (`core/phase3/phase3_traces.py`, `phase3_stats.py`) | Deferred |
| [FW-0047](#fw-0047-schedule-aware-side-bias-score-inside-intervention-blocks) | Schedule-aware side-bias score inside intervention blocks | Phase 3 closed-loop schedulers (`core/phase3/debias.py`, `intervention_stack.py`) | Proposed |
| [FW-0048](#fw-0048-carve-the-analysis-layer-into-its-own-repo) | Carve the analysis layer into its own repo | Cross-session analysis (`tmaze.analysis`) + packaging | Done (ADR-0146) |
| [FW-0049](#fw-0049-relative-stream-paths-in-the-session-manifest) | Relative stream paths in the session manifest (archive-drive portability) | Session manifest (`core/session/session_log.py`, `session_controller.py`) + analysis readers | Done (ADR-0249) |
| [FW-0050](#fw-0050-golden-fixture-bundle--schema-migration-tooling) | Golden fixture bundle + schema-migration tooling for the bundle contract | `host/tests/` fixtures + analysis readers/exporters | Partly done (ADR-0146: fixture shipped; migration tooling still open) |
| [FW-0051](#fw-0051-productionize-nwb-export--dandiephys-integration) | Productionize NWB export + DANDI / Neuropixels integration | Offline exporters (`tmaze.analysis.export_nwb`) + ephys | Deferred |
| [FW-0052](#fw-0052-video-storage-footprint--retention-policy) | Video storage-footprint / retention + derived-preview policy | Camera video (`ui/camera_view.py`) + recordings storage | Proposed |
| [FW-0053](#fw-0053-author-the-rigor-guidance-spokes--slim-the-agentsmd-hubs) | Author the rigor guidance spokes + slim the `AGENTS.md` hubs | Agent guidance (`AGENTS.md` both repos, `docs/guidance/`) | Proposed |
| [FW-0054](#fw-0054-measurement-rigor-checklist--grounded-uncertainty-norm-in-the-workflow) | Measurement-rigor checklist + grounded-uncertainty norm in the workflow | Agent guidance (`CONTRIBUTING.md`, `AGENTS.md`) | Proposed |
| [FW-0055](#fw-0055-glossary-terms-for-scientific--epistemic-rigor) | Glossary terms for scientific + epistemic rigor | `docs/glossary.md` | Proposed |
| [FW-0056](#fw-0056-camera-visible-cue-leds-on-spare-optocoupler-channels) | Camera-visible cue LEDs on spare optocoupler channels (hardware + firmware + `LEDTEST` roll-call) | Rig electronics board + `firmware/cue-guided-task` (`handleCueOn/Off`, `rig_config.h`, `PROTOCOL.md`) | Proposed |
| [FW-0057](#fw-0057-live-alt-veto-readout-for-the-suppressed-debias-trigger) | Live `[ALT-VETO]` readout for the suppressed debias trigger | Phase 3 live readout (`intervention_stack.py` -> snapshot -> `phase3_stats.py` -> `behavior_view.py`) | Proposed |
| [FW-0058](#fw-0058-reconcile-the-beam--and-lick-state-polarity-si1--li1-are-the-resting-states-not-broken--active) | Reconcile the beam- and lick-state polarity (`S,<i>,1` and `L,<i>,1` were the resting states in recorded logs). RESOLVED by ADR-0164: firmware flip + `PROTO_VERSION` 7->8, root cause the NOYIYO opto "Normal Low / Actuated High". Follow-ups (separate increments): bundle `sensor_polarity` flag + `core/sync/spans.py`/analysis reader | `firmware/PROTOCOL.md`, `cue-guided-task.ino` + `tmaze_test.ino` sensor reads, `rig_config.h`, host consumers of the `S`/`L` `active` flag | Done (ADR-0164) |
| [FW-0059](#fw-0059-repeatable-retroreflective-marker-scheme-for-the-board) | Design a REPEATABLE retroreflective-marker placement scheme for the electronics board (a physical QA reference for the LED auto-ROI, and a future geometry fallback) | Rig electronics board (physical), `docs/mapping-session-runbook.md`, optional `led_detector` marker check | Proposed |
| [FW-0060](#fw-0060-age-matched-baseline-weight-for-the-water-restriction-rule) | Age-matched baseline weight for the water-restriction rule (the fixed July baseline makes the weight flag - 80% since ADR-0207 - inert at 115-129%) | `core/records/{dashboard,daily_log,animals}.py`, resources `build_daily_log.py` | Deferred |
| [FW-0061](#fw-0061-reconcile-the-onedrive-parallel-excel-logs-at-cutover) | Reconcile the OneDrive parallel Excel logs against the CSVs at cutover (one-off diff/import tool) | resources `records/animal/`, a new `tmaze.tools` reconciler | Deferred |
| [FW-0062](#fw-0062-controlled-vocabulary-for-session-procedures) | Controlled vocabulary for session `procedures` (annotations) instead of free text | `core/records/session_annotations.py`, Records Manager Sessions tab, `build_session_training_log.py` | Proposed |
| [FW-0063](#fw-0063-hours_since_water-semantics-under-task_earned-water) | Define `hours_since_water` when the day's water is `task_earned` (no `water_off` clock time exists) | `core/records/{animal_state,daily_log}.py`, `session_controller._write_animal_state` | Proposed |
| [FW-0064](#fw-0064-push-policy-for-the-records-commits) | Push policy for the records commits made by the "Commit records" button (when, where, who) | Records Manager, resources repo remote | Deferred |
| [FW-0065](#fw-0065-show-age-where-it-matters-and-decide-the-remaining-biographical-fields) | Show the ADR-0161 age on the Sessions tab / dashboard; add sex/strain/vendor to `animals.json` only when a reader exists | `core/session/session_detail.py`, `core/records/{dashboard,animals}.py`, Records Manager | Proposed |
| [FW-0066](#fw-0066-record-the-measured-db-and-meter-placement-with-the-cue-volume-calibration) | Record the measured dB (+ meter / mic placement notes) alongside the per-cue gains, mirroring the measured-frequency fields | `host/cue_calibration.json` schema, the cue-calibration UI/tool, `bundle_format` | Proposed |
| [FW-0067](#fw-0067-live-central-well-lick-trace-in-the-gui) | Live central-well lick trace in the GUI (replaces eyeballing the retired `rig_logger` console) | Phase 3 live traces / Session panel / Rig View (`ui/`, `core/phase3/`) | Proposed |
| [FW-0068](#fw-0068-remove-the-deprecated-firmware-full-task) | Remove the deprecated firmware Full task (unused since vision-driven Phase 3; polarity-sensitive FSM) at the next reflash | `firmware/cue-guided-task` (`task_core.h` FSM, `SESSION_SUMMARY`, `MODE,FULL`, handshake), `PROTOCOL.md`, host `protocol.classify` | Deprecated (docs 6f); removal deferred to a reflash |
| [FW-0069](#fw-0069-phase-3-absorbs-phases-1-2-as-stages) | One engine and trial CSV for shaping and Phase 3 | `core/phase3/`, `core/rules_engine.py`, `ui/rules_view.py` | Deferred beyond Gate 4-I |
| [FW-0070](#fw-0070-session-cap-fields-in-the-phase-3-tab) | Editable session-cap fields (trials / minutes / enabled) in the Phase 3 tab, saved like the reward knobs | `ui/phase3_controller.py`, `core/phase3/phase3_config.py` | Deferred (hand-edited per ADR-0190) |
| [FW-0071](#fw-0071-per-day-daily-water-target-override) | Per-day daily-water target override (e.g. from `daily_log.csv`) on top of the per-animal `daily_water_ml` | `core/records/{animals,daily_log}.py`, `ui/phase3_controller.py` | Proposed |
| [FW-0072](#fw-0072-per-animal-session-cap-overrides) | Per-animal `max_trials` / `max_minutes` overrides in `animals.json` (the ADR-0186 pattern) for slow rats the clock ends early | `core/records/animals.py`, `core/phase3/session_cap.py`, `ui/phase3_controller.py` | Proposed |
| [FW-0073](#fw-0073-stamp-the-real-animal-id-into-the-video-sidecar) | Stamp the real animal id into the video sidecar (every sidecar so far says `animal: animal`) | `ui/camera_view.py`, `ui/session_controller.py` | Done (ADR-0240) |
| [FW-0075](#fw-0075-beam-break-agreement-for-an-offline-run) | Score an offline run against the beam-break sensors (top-priority tracker evaluation) | `tools/offline_track.py`, `tools/maze_state_validate.py`, `core/maze_state.py` | Proposed |
| [FW-0076](#fw-0076-overlay-snippet-export-from-the-offline-tracker) | Overlay snippet export from the offline tracker: diagnostic + task layers, clip by trials or time | new core plan + `vision/` drawing shell, `tools/offline_track.py` | Proposed |
| [FW-0077](#fw-0077-further-offline-tracker-evaluation) | Further offline evaluation: per-run stats, A/B comparison of runs, per-frame video-quality indicators | `core/offline_track.py`, `tools/` | Proposed |
| [FW-0078](#fw-0078-retire-the-analysis-repos-render_overlay) | Retire `drieu_lab_analysis` `render_overlay` / `video_overlay` once FW-0076 lands (the rig owns overlay clips) | `drieu_lab_analysis` | Blocked (on FW-0076) |
| [FW-0079](#fw-0079-snapshot-the-blocker-model-into-the-bundle) | Snapshot the active blocker model into the session's `config/` at Start, like the rat model | `ui/experiment_control.py` (`gather_config_inputs`), `ui/tracker_view.py` | Done (WP-3C4) |
| [FW-0080](#fw-0080-register-rat-should-forget-the-loaded-model-path) | Live Tracking tab: "Register rat" after "Load model" still reports the loaded file, so the session snapshot copies the old model | `ui/tracker_view.py` | Done (WP-3C4) |
| [FW-0081](#fw-0081-head-points-in-the-offline-re-track) | Offline re-track writes the learned head-point columns too | `tools/offline_track`, `vision/offline_tracker.py` | Proposed |
| [FW-0083](#fw-0083-give-the-slow-am-cue-enough-time-in-the-cue-zone) | Give the slow (2 Hz) AM-noise cue enough time: measure cue-zone dwell vs the cue's first loudness peak, and lengthen the zone or hold the choice if needed | `zones.json`, `core/phase3/*`, `drieu_lab_analysis.cue_latency` | Proposed |
| [FW-0084](#fw-0084-neutral-cue-a--cue-b-names-across-both-repos) | Replace HIGH/LOW (and `high_tone_is_left`) with neutral cue A / cue B names across both repos, so the data no longer names a tone | `core/phase3/*`, `animals.json`, `drieu_lab_analysis` | Proposed |
| [FW-0086](#fw-0086-check-whether-windows-power-throttling-slows-the-rig-gui) | Check whether Windows power throttling slows the rig GUI when its window is in the background | `ui/experiment_control.py` | Proposed |
| [FW-0087](#fw-0087-warn-live-when-the-camera-starts-losing-frames) | Warn live when the camera starts losing frames (incomplete frames / packet resends climbing), instead of leaving the operator to infer it from the fps number | `ui/camera_view.py` | Proposed |
| [FW-0088](#fw-0088-give-the-rigs-head-direction-the-analysis-convention) | Give the rig's live `head_dir_deg` (image axes, clockwise, 0 = image right) the analysis convention (counter-clockwise, 0 = along the stem hub -> junction) | `core/head_columns.py`, bundle format, `drieu_lab_analysis` | Proposed |
| [FW-0089](#fw-0089-check-the-head-driven-task-against-recorded-sessions) | Check the head-driven task (ADR-0230) on recorded sessions: head vs CoM zone entries, how often the fallback is used, and make the analysis `cue_latency` replay read the sidecar's `task_*` point | `drieu_lab_analysis` (`cue_latency`, a `_dlc_head.csv` reader) | Proposed |
| [FW-0090](#fw-0090-feed-rig-log-notes-into-the-analysis-timeline) | Feed rig-log notes (ADR-0235) into the analysis repo's `phase3_timeline.json` as cited sources, and maybe bridge open bugs to `docs/notes/Bugs.md` | `drieu_lab_analysis` timeline, `core/records/rig_log.py` | Proposed |
| [FW-0091](#fw-0091-log-cue-side-edits-to-the-roster-in-the-records-change-log) | Log cue-side (`high_tone_is_left`) edits to the roster in `records_changes.csv` | `ui/records_manager.py` (`_roster_as_rows`) | Proposed |
| [FW-0092](#fw-0092-repair-the-five-cohort-1-bundles-with-glued-tone_off-lines) | Repair the five Cohort 1 bundles whose `TONE_OFF` lines were glued to the next line (pre-Reflash A1) | five archived `serial_<id>.csv`, offline readers, `sync_fit` | Proposed |
| [FW-0093](#fw-0093-repair-the-rules-tabs-live-non-stem-reward-probability-control) | Repair the Rules tab's live non-stem reward probability control (disabled since the ADR-0068 split) | `ui/rules_view.py`, `core/rules_engine.py` | Done ([ADR-0281](decisions/0281-rules-tab-settings-switch.md)) |
| [FW-0094](#fw-0094-place-a-firmware-clock-segment-that-has-no-clock-fit-offset) | Place a firmware-clock segment that has no clock-fit offset (coarse host-clock fallback) | `core/sync/clockfit.py`, `tools/sync_fit.py`, examples | Proposed |
| [FW-0095](#fw-0095-keep-an-unsaved-tracker-model-with-the-session) | Keep an unsaved rat or blocker model with the session (today the bundle gets no model and the offline replay silently uses the default) | `ui/session_controller.py`, `ui/experiment_control.py` (`gather_config_inputs`), `ui/tracker_view.py`, `vision/tracker.py` | Proposed |
| [FW-0096](#fw-0096-list-and-clean-up-old-bench--test-runs) | List and clean up old Bench / Test Runs in `bench_tests\` (full bundles with video, never cleaned) | `bench_tests\`, `ui/session_controller.py` (Storage dialog) | Proposed |
| [FW-0097](#fw-0097-reconnect-the-camera-after-it-fails-to-open-or-is-lost) | Reconnect the camera after it fails to open or is lost, instead of needing an app restart | `ui/camera_view.py` (`_grab_loop`) | Proposed |
| [FW-0098](#fw-0098-expire-the-pending-reward-echo-so-a-top-up-cant-stamp-the-prime) | Expire the pending reward echo so a lost prime echo doesn't let a top-up stamp `reward_cmd_fw_ms` | `ui/phase3_controller.py` | Done (ADR-0307) |
| [FW-0099](#fw-0099-collect-start-provenance-before-t0-or-off-the-tk-thread) | Collect Start provenance (two git calls, up to 20 s) before t0 or off the Tk thread | `ui/session_controller.py`, `core/provenance.py` | Proposed |
| [FW-0100](#fw-0100-move-the-cameras-ip-mac-and-orientation-into-config) | Move the camera's IP, MAC and orientation from `camera_view.py` constants into a tracked config file | `ui/camera_view.py` | Proposed |
| [FW-0101](#fw-0101-note-a-quick-untick-and-re-tick-of-arm-during-a-recording) | Note a quick untick + re-tick of Arm during a recording | `ui/phase3_controller.py` | Obsolete (ADR-0299) |
| [FW-0102](#fw-0102-summary-and-bundle-checker-for-a-recording-that-contains-a-restart) | Summary and bundle checker for a recording that contains a Restart (checker reads only the first trial file; the cued block covers the last run) | `core/session/session_summary.py`, `core/session/bundle_audit.py` | Not needed ([ADR-0311](decisions/0311-count-repeated-trials-once-in-the-registry.md)) |
| [FW-0103](#fw-0103-refuse-a-cued-reward-volume-without-a-measured-curve) | Refuse a cued reward volume (and flag the summary's water estimate) when the calibration has no measured curve for that port and liquid | `ui/phase3_controller.py`, `core/reward/reward_volume.py` | Done (ADR-0270; summary flag dropped) |
| [FW-0104](#fw-0104-lock-the-reward-field-once-a-task-is-armed) | Lock the Session panel's Reward field (or refuse Start) once a task has sized its reward for a liquid | `ui/session_controller.py`, `ui/rules_view.py` | Done (ADR-0306; Animal ID note open) |
| [FW-0105](#fw-0105-rename-free-roam-now-that-it-is-the-only-mode-in-use) | Rename "Free Roam" (screen words on the PC; serial-line words at a reflash, with FW-0068): the name no longer says what the mode is for | `ui/experiment_control.py`, `ui/rules_view.py`, `ui/phase3_controller.py`, `core/session/session_start.py`, firmware, docs | Proposed |
| [FW-0106](#fw-0106-one-water-target-sentence-for-the-summary-and-the-cap-banner) | One water-target sentence for the session summary and the cap banner (the summary keeps its own copy of `format_water_target`'s words) | `core/session/session_summary.py`, `core/phase3/session_cap.py` | Proposed |
| [FW-0107](#fw-0107-one-shared-roster-with-a-snapshot-per-task-tab) | One shared roster with a snapshot per task tab, instead of three copies of `animals.json` in the window | `core/reward/arm_inputs.py`, `ui/phase3_controller.py`, `ui/rules_view.py`, `ui/session_controller.py` | Proposed |
| [FW-0108](#fw-0108-the-analysis-repo-reads-the-cue-settings-from-session_settings_usedjson) | The analysis repo reads `cue.min_confidence` / `require_up_stem` from `session_settings_used.json`, not the bundle's `phase3.json` copy | `drieu_lab_analysis` `cue_latency.py` | Done (`drieu_lab_analysis` `6640edb`) |
| [FW-0109](#fw-0109-draw-a-new-sequence-seed-when-the-animal-id-changes) | Draw a new sequence seed when the Animal ID changes | `core/session/session_preview.py` | Done (ADR-0291) |
| [FW-0110](#fw-0110-a-settings-file-for-the-zone-trackers-tuning) | A settings file for the zone tracker's tuning (`MazeStateParams`: built-in, changed only by the Tracking tab, reset at each launch) | `core/maze_state.py`, `ui/experiment_control.py`, `ui/maze_state_view.py` | Proposed |
| [FW-0111](#fw-0111-check-the-rosters-stamp-without-reading-the-whole-file-each-poll) | Check the roster's stamp without reading the whole `animals.json` at each Rules-tab poll | `ui/rules_view.py` (`_preview_registry`) | Proposed |
| [FW-0112](#fw-0112-give-a-tab-arm-the-roster-volume-for-a-rule-type-with-no-editor-boxes) | Give a Tab arm the roster volume for a rule type with no editor boxes | `ui/rules_view.py`, `core/rules_tab.py` | Obsolete (ADR-0293, 0299) |
| [FW-0116](#fw-0116-flag-differing-copies-of-a-session-and-a-disputed-animal) | Flag differing copies of one session ID across recordings roots, and a bundle whose files disagree on the animal, and withhold their numbers from daily totals | `core/session/session_registry.py`, `core/session/bundle_audit.py` | Proposed |
| [FW-0117](#fw-0117-offline-tools-for-sessions-with-several-video-segments) | Offline tools (clock fit, re-tracking, DLC, frame picking, head-point tools, workbench) for sessions with several video segments; they refuse such sessions today (ADR-0314) | `tools/sync_fit.py`, `core/offline_track.py`, `tools/dlc_offline.py`, `ui/offline_workbench.py` | Proposed |
| [FW-0118](#fw-0118-record-faults-as-structured-data-in-the-manifest) | Faults and automatic pauses as a structured list in the manifest instead of notes only | `ui/session_controller.py`, `core/session/session_log.py` | Proposed |
| [FW-0119](#fw-0119-match-daily-rows-under-every-roster-name-in-trends-and-weight-prefill) | Match daily rows under every roster name in the dashboard trends, weight checks and the Start weight prefill | `core/records/dashboard.py`, `ui/records_manager.py`, `ui/session_controller.py` | Proposed |
| [FW-0121](#fw-0121-keep-the-saved-background-and-blur-consistent-with-the-reference) | Keep Save background and the Blur setting consistent with the tracker's reference | `vision/tracker.py` (`update_params`) | Proposed |
| [FW-0122](#fw-0122-withhold-the-supplement-estimate-when-indexed-recordings-are-missing) | Withhold the supplement estimate when an empty folder contradicts the session list | `ui/records_manager.py`, `core/records/today_water.py` | Deferred |
| [FW-0123](#fw-0123-check-annotation-coverage-before-reporting-orphans) | Avoid reporting another profile's shared session notes as orphaned | `ui/records_manager.py`, `core/records/records_audit.py` | Deferred |

## Entries

### FW-0001: ~60/40 same/switch transition bias in sequence generation

- **Status:** Deferred
- **Date added:** 2026-06-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/task_core.h` (`generateSequence`), `firmware/common/rig_config.h` (a new `SAME_SIDE_FRACTION` knob), `firmware/cue-guided-task/test/test_task_core.cpp`
- **Related ADRs:** [ADR-0009](decisions/0009-runtime-training-modes-and-logging.md) (added the anti-bias run-length cap; this is the deferred half of the same anti-bias goal), [ADR-0086](decisions/0086-phase3-debias-blocks.md) (a *sibling* host-side `debias_blocks` generator)

**Update (2026-08-09).** [ADR-0086](decisions/0086-phase3-debias-blocks.md) added a
selectable host-side `debias_blocks` generator (bias-triggered corrective *blocks*
that force the non-preferred side until the animal reliably switches). That is a
*different* generator from the ~60/40 transition-bias scheme sketched here — it
reacts to a developing bias in closed loop rather than baking a fixed transition
ratio into the open-loop schedule — so this item **remains open**. The generator
selector (`sequence.generator`) that ADR-0086 introduced is the natural place a
future `transition_bias` generator would slot in.

**Motivation / context.** Rats have a strong innate **spontaneous-alternation**
tendency (natural foraging: don't return to a just-depleted source), so they
switch sides by default. A balanced-random sequence has ~50% same-side / ~50%
switch *transitions* between consecutive trials, which lets a pure-alternation
strategy score above chance without learning the cue->side association. Holleman
et al. 2019 (*Sci Rep* 9:12589) found the alternation drive must be *actively
discouraged* by making same-side transitions more common than switches, and that
a ratio of ~**60% same / 40% switch** was most conducive to learning. The
firmware already implements the companion rule from that paper - no more than 3
consecutive same-side trials (`MAX_SAME_RUN`, ADR-0009) - but not the transition
bias itself.

**Sketch of approach.** The current generator enforces *exact per-block L/R
balance* (counterbalancing), which naturally pulls transitions toward ~50/50, so
the 60/40 target can't just be layered on top - it needs a different generator:
a **transition-sampling** scheme. Start on a random side; for each subsequent
trial pick "same" with p approx `SAME_SIDE_FRACTION` (default ~0.6) else
"switch"; force a switch whenever a same-side run would exceed `MAX_SAME_RUN`;
and nudge toward overall L/R balance within a tolerance (relax the strict
per-block halves to an approximate global balance). Keep it deterministic from
the threaded PRNG seed and host-testable, as `generateSequence` is today.

**Evaluation / acceptance.** Add unit tests that, over a long generated
sequence, assert: (a) realized same-side transition fraction within tolerance of
the target; (b) overall L/R balance within tolerance; (c) `maxRunOk` still holds;
(d) **strategy simulations** - win-stay, win-shift, spontaneous-alternation, and
constant-side strategies all score <= ~60% on the generated sequence (the
paper's bar that no simple heuristic beats using the cue).

**Effort / risk.** Medium. Main tension is balance-vs-ratio: exact per-block
balance and a 60/40 transition ratio are mutually constraining, so this likely
relaxes block balance to a global tolerance - a behavioral-design change worth an
ADR. Low hardware risk (sequence generation only).

**Open questions.** Is approximate global balance acceptable instead of strict
per-block halves? Should `SAME_SIDE_FRACTION` be per-stage once more training
stages exist? What tolerances make the strategy-simulation tests stable yet
meaningful?

**ADR needed?** Yes - it changes how trial sequences are generated and relaxes
the per-block balance guarantee from ADR-era behavior.

### FW-0003: Multi-animal association and IR/low-saturation tracking

- **Status:** Proposed
- **Date added:** 2026-06-29
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tracker.py` (`_associate`, `RatModel`, state machine),
  `host/tracker_view.py` (per-animal controls), recording sidecar columns
- **Related ADRs:** [ADR-0014](decisions/0014-markerless-position-tracking.md)
  (single-rat design these defer), [ADR-0015](decisions/0015-undistort-at-source.md)

**Motivation / context.** ADR-0014 deliberately tracks a **single** rat and leans
on a **colour** histogram as a strong cue. Two foreseeable needs break those
assumptions: (a) tracking **more than one animal** at once (e.g. social/again-two-
in-rig scenarios), which the current "pick one best blob" association can't do;
and (b) **IR or low-light** imaging, where saturation collapses and the colour
histogram becomes nearly useless, so association must lean on geometry/size/shape.

**Sketch of approach.** *Multi-animal:* keep one `RatModel` per identity and run a
proper assignment per frame (Hungarian / linear-sum assignment on a cost matrix of
gated detections vs. tracks, cost = blend of distance + appearance + form), with
per-track Kalman states and birth/death (ACQUIRING/LOST) logic; emit per-identity
sidecar columns. *IR/low-saturation:* detect the low-saturation regime (or a
manual toggle) and **re-weight** the score toward `w_dist`/`w_form` and away from
`w_hist` (optionally swap the H-S histogram for an intensity/texture descriptor);
the FORM Gaussian (size+shape) already works in greyscale.

**Evaluation / acceptance.** Multi-animal: on clips with two animals, identities
stay stable across crossings within tolerance (few ID swaps), validated against
hand-labeled frames. IR: with saturation artificially reduced, tracking + intruder
rejection still hold using geometry/size/shape; confirm the re-weighting kicks in.

**Effort / risk.** Medium-high (multi-animal association + ID management is the
bulk). IR re-weighting is small. Main risk is ID swaps during occlusion/crossings
- the classic multi-object-tracking failure mode.

**Open questions.** Is multi-animal actually in scope for this task, or only
single-rat + occasional experimenter hand (already handled)? Auto-detect the IR
regime from saturation stats, or expose a manual "low-saturation" mode? Per-
identity vs. shared models?

**ADR needed?** Yes - multi-object association and the appearance-weighting change
are non-obvious enough to warrant their own ADR (or an extension of ADR-0014).

### FW-0005: In-GUI rat id entry (firmware `ANIMAL` command + logger file-roll)

- **Status:** Deferred
- **Date added:** 2026-07-01
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/cue-guided-task.ino` (new `ANIMAL,<id>` command + re-emit), `firmware/common/rig_config.h` + `firmware/PROTOCOL.md` (`PROTO_VERSION` bump), `host/rig_logger.py` (roll file on a new `ANIMAL` line), `host/experiment_control.py` (rat-id field), a new ADR
- **Related ADRs:** [ADR-0009](decisions/0009-runtime-training-modes-and-logging.md) (the `ANIMAL` handshake + session/mode logging this extends), [ADR-0053](decisions/0053-gui-tab-streamlining.md) (the GUI regroup that surfaced the duplicated host-side id state)

**Update (2026-07-24, host-side consolidation done under ADR-0053 phase 4).**
The GUI-streamlining review (ADR-0053) found the animal id entered/held in
**two** host places with **two** copies of the `_sanitize` slug helper (the
Phase 3 tab entry and the Session panel), plus a third copy in `rig_logger.py`.
Phase 4 of ADR-0053 has now **landed** this consolidation: the new "Task" tab
(`task_view.py`) owns the **single** controller-agnostic Animal ID field, which
is the one host-side id source feeding both the Phase 3 data file and the session
manifest (the Session panel and Phase 3 read it via injected getters; it
auto-fills from the firmware `ANIMAL` handshake). The three `_sanitize` copies
collapsed to one shared helper, `protocol.sanitize_animal_id`. What **remains**
open for FW-0005 is only the firmware protocol work below (a Due `ANIMAL,<id>`
command + logger file-roll) so a GUI-typed id can also name the verbatim
`rig_logger.py` file and re-attribute mid-session.

**Motivation / context.** The log filename comes from the firmware's
`0,ANIMAL,<id>` handshake, but `ANIMAL_ID` is hard-coded (`RAT001`), so every
rat's session lands in `data/RAT001_<time>.csv` unless overridden. The interim
fix (2026-07-01) is a `start_rig.bat` prompt that passes `--animal` to
`rig_logger.py` - but that is set once at launch and can't be changed from the
running GUI. The goal is to type (or change) the rat id directly in
`experiment_control` and have new sessions attribute correctly.

**Sketch of approach.** Add an `ANIMAL,<id>` command the firmware accepts
(alongside `MODE`/`PING`/...): store the id and emit a fresh `0,ANIMAL,<id>`
line. The broker fans that out, so `rig_logger.py` (which today opens one file
per process and ignores later `ANIMAL` lines) rolls to a new
`data/<id>_<time>.csv` on each new `ANIMAL` line. `experiment_control` gets a
small rat-id entry + Apply button that sends the command. Bump `PROTO_VERSION`
(v5) and document the command in `PROTOCOL.md`. Note the broker constraint
([rig_broker.py](../host/rig_broker.py)) that forces this through the firmware:
it forwards a client's line to the Due but does **not** echo it to the other
clients, so a GUI-typed id can't reach the logger except via the firmware
re-emitting the `ANIMAL` line.

**Evaluation / acceptance.** Set an id in the GUI -> the logger opens
`data/<id>_<time>.csv` and subsequent lines go there; changing the id rolls to a
new file without losing buffered lines; blank/invalid ids are rejected/sanitized
(reuse `protocol.sanitize_animal_id`). Confirm a reflashed Due reports the command
in its handshake/version.

**Effort / risk.** Small-medium. Needs a Due reflash (protocol change). Main
risks: not losing lines across a file roll, and id sanitization.

**Open questions.** Allow changing the id mid-session (roll) or only when idle?
Persist the last id across reboots? Should the GUI also reflect the current id
from the `ANIMAL` line?

**ADR needed?** Yes - it changes the serial protocol and the logger's
file-naming behavior.

### FW-0006: Shared base class for still-frame editors

- **Status:** Done - implemented under
  [ADR-0053](decisions/0053-gui-tab-streamlining.md) phase 3 (the Setup-tab
  merge). Extracted `host/still_frame_editor.py` (`_StillFrameEditorBase`: the
  scaled canvas, photo ref, grabbed `Toplevel`, and modal `_close`); the three
  editors (`tracker_view._RoiEditor` / `_LandmarkEditor`,
  `maze_state_view._ZoneEditor`) now subclass it and keep only their own
  placement/commit semantics. No behavior change.
- **Date added:** 2026-07-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tracker_view.py` (`_RoiEditor`, `_LandmarkEditor`),
  `host/maze_state_view.py` (`_ZoneEditor`), `host/still_frame_editor.py` (new)
- **Related ADRs:** [ADR-0018](decisions/0018-landmark-annotations.md),
  [ADR-0025](decisions/0025-maze-state-module.md),
  [ADR-0053](decisions/0053-gui-tab-streamlining.md)

**Motivation / context.** During the host dedup refactor, `_RoiEditor` and
`_LandmarkEditor` in `tracker_view.py` share still-frame setup (scale to
`EDITOR_MAX_W`, `Toplevel`, `grab_set`, `_close`) but diverge enough in their
interaction model (polygon vs. landmark list) that a shared base class was
deferred as low payoff for the complexity it would add. A **third** such editor
has now appeared - `maze_state_view._ZoneEditor` (multi-region polygon + point
targets, ADR-0025) - which re-copies the same modal still-frame scaffolding, so
the case for extracting a base is now stronger.

**Sketch of approach.** Extract a `_StillFrameEditorBase` holding the scaled
canvas, photo ref, and modal lifecycle; subclasses implement placement/commit
semantics only.

**Evaluation / acceptance.** No behavior change; both editors still work for ROI
and landmark definition after the extraction.

**Effort / risk.** Low-medium. Risk is over-abstracting two editors that may
continue to diverge.

**Open questions.** A third still-frame editor has appeared
(`maze_state_view._ZoneEditor`); is now the time to extract, or wait to see if
it keeps diverging?

**ADR needed?** No - mechanical UI refactor only if pursued.

### FW-0008: Phase 3 transition - firmware correction trials + spatially-gated cue

- **Status:** Deferred
- **Date added:** 2026-07-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/task_core.h` (correction-trial
  sequencing), `firmware/cue-guided-task/cue-guided-task.ino`,
  `firmware/PROTOCOL.md` (any new events / `PROTO_VERSION` bump)
- **Related ADRs:** [ADR-0026](decisions/0026-reward-shaping-phases.md)
  (reward-shaping phases 1/2a/2b this follows), [ADR-0009](decisions/0009-runtime-training-modes-and-logging.md)
  (anti-bias run-length cap), [ADR-0008](decisions/0008-wavetable-tone-isr.md) (cue)

**Update (2026-07-22).** The **spatially-gated cue** half of this item is now
addressed by the host vision cue (ADR-0044 + ADR-0045): the tone is a function of
the rat's tracked position (the central-stem / return zones), so it is played only
within the spatially-stable window rather than for the whole beam-bounded
`CueRunning` interval. What REMAINS for FW-0008 is the **correction-trial**
sequencing below (and, if desired, folding the cue into the firmware trial FSM
rather than the host-driven path).

**Update (2026-08-09).** The closed-loop *bias-correction* half is now handled
**host-side** by [ADR-0086](decisions/0086-phase3-debias-blocks.md): a
`debias_blocks` generator runs a corrective block (forcing the non-preferred side,
with a 3-consecutive-correct exit + a length cap) when a directional-error bias
develops. It differs from the per-error "repeat the errored side once" idea below,
and lives in the host (where Phase 3 sequencing/scoring already lives, ADR-0046),
not the firmware. What REMAINS for FW-0008 is therefore the *firmware-native* path
only: per-error correction trials inside `task_core.h::generateSequence` and/or
folding the cue into the firmware trial FSM — relevant only if Phase 3 sequencing
ever moves back into firmware.

**Motivation / context.** The host-side shaping phases (ADR-0026) end at Phase 2b
(stem-gated choice with choice-side anti-bias, primed at the choice; ADR-0030).
Phase 3 is the full cue-guided task,
which stays in firmware for real-time cue timing and neural-recording TTLs. The
bridge from 2b to 3 needs two behavioral pieces not yet built: **correction
trials** (repeat the same cue/side after an error until the animal gets it,
without letting a side-bias re-emerge) and confirming the cue is played only
while the animal is within the spatially-stable window between the stem entry and
exit beams (to drive hippocampal place x auditory-cue interactions - the grant's
rationale).

**Sketch of approach.** Extend the firmware sequence generator with an optional
correction-trial mode (on error, re-present the same side, bounded so it does not
defeat the anti-bias cap); keep it deterministic + host-testable like
`generateSequence`. Verify/implement the spatial gate for cue onset from the
stem entry/exit beam window.

**Evaluation / acceptance.** Host unit tests over generated sequences (correction
trials repeat the errored side, bounded run length, overall balance preserved);
bench check that the cue only sounds within the stem window.

**Effort / risk.** Medium; firmware + protocol change (Due reflash), so an ADR is
warranted.

**Open questions.** How many correction repeats before forcing a switch? Does
2b's `uniform` debias carry into 3, or does 3 use a different balancing scheme
(cf. FW-0001)?

**ADR needed?** Yes - correction-trial semantics and any protocol change are
behavioral-design decisions.

### FW-0009: Trigger/Dispenser decomposition of the well-reward rule

- **Status:** Done — implemented in [ADR-0068](decisions/0068-trigger-dispenser-well-reward-split.md)
  (2026-07-30): `RewardTrigger` + `WellDispenser` extracted into the pure
  `host/reward_dispenser.py`; `WellRewardWithExcursionRule` is now wiring, with
  `test_well_reward.py` passing unchanged and new `test_reward_dispenser.py`
  isolation tests. The notes below are kept for the record.
- **Date added:** 2026-07-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/rules_engine.py` (`WellRewardWithExcursionRule`),
  `host/test_well_reward.py`
- **Related ADRs:** [ADR-0030](decisions/0030-prime-at-choice-entry.md) (the
  in-place change that surfaced this), [ADR-0026](decisions/0026-reward-shaping-phases.md)
  (the rule this refactors)

**Motivation / context.** `WellRewardWithExcursionRule` now bundles three
concerns that grew together: *when the credential is earned* (the excursion +
`nonstem_reward_prob` fade + `debias` cap), *when the prime fires* (`prime_on`:
well-arrival / well-lick / at-the-credential), and *how it dispenses* (port,
pulse, top-up count + cooldown, freshness/anti-camp gating). ADR-0030 added the
third `prime_on` mode in place rather than extracting an abstraction, because
CONTRIBUTING #6 ("no abstraction until 2-3 real callers") was not yet met: the
only other rule template, `prime_and_lick_topup`, is kept dormant. As more reward
variants appear (e.g. the Phase-3 firmware bridge, FW-0008, or per-side spouts),
the single method will get harder to follow.

**Sketch of approach.** Split the rule into a small **Trigger** (decides *if/when*
to arm and to prime, emitting `armed`/`credit_denied`/`debias_withhold` and a
"prime now" signal) and a **Dispenser** (owns the port/pulse, the top-up counter +
cooldown, the well-visit lifecycle, and the confidence/freshness/anti-camp gates).
`prime_on` becomes which Trigger edge the Dispenser listens to. Credential logic
(`_earn_credential`) is already a separate method, so it can move to the Trigger
largely intact; the state machine in `tick`/`on_lick` moves to the Dispenser.

**Evaluation / acceptance.** Pure refactor: the full `test_well_reward.py` +
`test_task_events.py` suites pass unchanged; add focused tests for the
Trigger/Dispenser seam. No behavior change for the shipped phase1/2a/2b profiles.

**Effort / risk.** Medium. Risk is over-abstracting for a single live caller
(exactly what was deferred here); revisit only when a second real consumer exists.

**Open questions.** Does the dormant `prime_and_lick_topup` get retired or
migrated onto the Dispenser? Do per-side spouts (dispense at the entered arm)
arrive and justify the split on their own?

**ADR needed?** Yes if the seam changes rule semantics or config; no if it is a
pure internal refactor.

### FW-0010: DeepLabCut-Live pose estimation for body-part tracking

- **Status:** Proposed
- **Date added:** 2026-07-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** a new host module (e.g. `host/pose_dlc.py`) beside
  `host/tracker.py`; the position/rules feed (`rules_engine` consumes a
  `centroid_px` + `scale`, so a chosen keypoint can slot in); recording sidecar
  columns; the GUI overlay; new dependencies (`deeplabcut-live` **or** SLEAP, plus
  a trained model and likely a GPU)
- **Related ADRs:** [ADR-0014](decisions/0014-markerless-position-tracking.md)
  (single-blob markerless tracker this would sit beside/above),
  ADR-0037 (blob clustering - the classical predecessor + its tail-colour output),
  [ADR-0015](decisions/0015-undistort-at-source.md) (undistort applies before
  inference), FW-0002 (heading - subsumed once real pose keypoints exist)

**Motivation / context.** The stated end goal is **DeepLabCut-Live** running on the
rig: real-time per-body-part keypoints (nose, ears, body centre, tailbase, tail)
as behavioural and neural covariates - head direction, nose-at-port precision, and
pose during choices - supporting the grant's navigation / reactivation aims. The
classical pipeline (ADR-0014 + the ADR-0037 clustering) gives a robust centroid and
an aggregate body axis, but its blobs are background-subtraction / threshold
artifacts, **not stable anatomy**, so per-part *identity* from blobs is fragile
(blob count fluctuates; a part splits/merges frame to frame; a black rat is
low-texture so appearance barely separates parts). A learned pose estimator
sidesteps all of that by predicting keypoints directly.

**Sketch of approach.** Run DLC-Live (or SLEAP) inference per frame after
undistort-at-source (ADR-0015); output keypoints + per-keypoint confidence. Feed a
chosen keypoint (e.g. nose or body centre) into the existing position/ROI + rules
pipeline in place of the blob centroid, keeping the classical tracker as a fallback
for low-confidence frames / when no GPU is present. Add per-keypoint sidecar columns
and overlay. Budget inference latency against the closed-loop reward-timing
requirement (the reason cue/reward timing stays in firmware - see ADR-0001/0023).

**Evaluation / acceptance.** Keypoint accuracy vs hand-labelled frames; end-to-end
per-frame latency within the closed-loop budget; head-direction sanity on straight
runs; graceful, automatic fallback to the classical tracker when confidence is low
or the GPU is unavailable; identity stability across occlusions/crossings.

**Effort / risk.** High. A heavy ML dependency + trained model + GPU, and a
departure from the repo's classical-CV, low-comprehension-debt ethos - a
significant architectural decision, not just a feature. Main risks: real-time
latency for closed-loop actuation, model generalization across lighting/animals,
labeling/training workflow, and long-term maintenance.

**Open questions.** DLC-Live vs SLEAP? Which keypoint drives the rules (nose vs
body centre)? Is there a GPU on the rig PC, and what is the latency budget? Does
pose *replace* or *augment* the classical tracker (fallback)? A hand-built
constellation / pictorial-structures part model on the existing blobs was
considered and rejected as too fragile given unstable blob-to-part mapping - a
learned estimator is preferred; is that still the call?

**ADR needed?** Yes - a major architecture + external-dependency decision (likely
several: dependency/runtime, which keypoint feeds rules, fallback strategy).

**Update 2026-10-19 ([ADR-0219](decisions/0219-learned-head-point.md)).** The lab
now has a DLC model (`Z:\Ravi\dlc\drieu_rat_model-Ravi-2026-10-07`: ResNet-50,
multi-animal, 9 body parts) and the rig PC has a GPU (RTX 4060 Ti). Timed with
DLC-Live 1.1.0 on the rig PC (`dlclivegui` env, now with CUDA PyTorch): 671 ms
per frame on the CPU and **70 ms on the GPU at full size** (14 fps, under the
camera's 25 fps); half or quarter size fits in 40 ms (19 / 13 ms) but loses the
head on 40-100% of frames, as the model was trained at full size. Two DLC-Live
1.1.0 problems: its `IdentityPredictor` is never imported (a multi-animal model
with an identity head fails to load until you import
`dlclive.pose_estimation_pytorch.models.predictors.identity_predictor`), and FP16
crashes in the PAF predictor (Half vs Float). Meanwhile ADR-0219 put a small
network trained on this DLC model's predictions on the rig (1.7-1.9 cm, 0.5 ms
per frame), which covers the head point and head direction. What would revive
this item: a need for parts the small network does not give (the tail, or DLC's
accuracy), plus a **smaller single-animal DLC model** (e.g. a lighter backbone,
or top-down on a crop around the tracker's blob) timed under ~25 ms on the GPU,
run in its own process. Timing script: `t-maze_recordings/_head_point_eval/dlclive_bench.py`.

### FW-0011: Richer colour model for clustered fragments (multimodal/per-part)

- **Status:** Proposed
- **Date added:** 2026-07-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tracker.py` (`RatModel` colour representation +
  `hist_score` / `in_support_fraction`; the clustering merge gate in
  `_cluster_detections`)
- **Related ADRs:** [ADR-0037](decisions/0037-cluster-fragmented-rat-blobs.md)
  (blob clustering - the pooled-histogram + membership design this would enrich),
  [ADR-0014](decisions/0014-markerless-position-tracking.md) (the appearance model),
  FW-0010 (learned pose estimation - the intended longer-term answer)

**Motivation / context.** ADR-0037 models the rat's colour as a **single pooled**
H-S histogram and gates fragment merges with a lenient "fraction of pixels in an
observed bin" membership test (`in_support_fraction`). A rat's parts are visibly
multi-modal in colour (black/white torso vs. a lighter tail vs. a head), so one
pooled histogram blurs those modes together: the membership gate can be too
permissive (any bin the rat ever showed passes, so a same-coloured intruder
fragment could sneak in) or, if tightened, too strict. A representation that knows
the rat has *several* colour modes could gate merges and score candidates more
precisely - and is a stepping stone toward per-part identity.

**Sketch of approach.** Replace/augment the pooled histogram with a **multimodal**
colour model - e.g. a small **GMM in H-S space**, or a handful of per-mode
histograms clustered from registration samples - and gate a fragment by its best
mode rather than the union support. Optionally attach a coarse **spatial prior**
per mode (tail tends to be peripheral/elongated) once ADR-0037's `members` are
being labelled. Keep it behind the existing knobs (fall back to the pooled
histogram when the model is thin). Note this is explicitly the "richer colour
model" alternative that ADR-0037 considered and deferred.

**Evaluation / acceptance.** On recorded real-rat clips: the merge gate keeps the
tail while rejecting a same-ish-coloured intruder fragment better than the pooled
membership test; no regression in single-blob tracking; registration stays
bootstrappable (no prior needed). Compare false-merge / false-split rates against
the ADR-0037 baseline on hand-labelled frames.

**Effort / risk.** Medium. Risk of over-engineering the classical model when the
stated end goal is a learned pose estimator (FW-0010); pursue only if the pooled
histogram proves insufficient in practice and pose estimation is not yet available.

**Open questions.** GMM vs. discrete per-mode histograms? How many modes, and set
by whom (auto vs. a knob)? Is this worth doing at all given FW-0010, or only as a
low-cost interim? Does it need the per-part labels the user can provide?

**ADR needed?** Yes - it changes the appearance model's representation and the
merge/scoring semantics.

### FW-0013: Free CPU cores during recording (NVENC or encode-thread cap)

- **Status:** Partially done - option (b) landed 2026-12-05: `H264_THREADS = 4`
  in `camera_view.py`, checked on the rig with 0 queue drops
  ([ADR-0240](decisions/0240-camera-close-sync-and-cpu-affinity.md)). NVENC,
  option (a), is still open.
- **Date added:** 2026-07-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/camera_view.py` (`_VideoWriter` codec setup,
  `thread_count`)
- **Related ADRs:** [ADR-0011](decisions/0011-camera-tab-freerun-ffv1.md),
  [ADR-0012](decisions/0012-pyav-multithreaded-ffv1.md),
  [ADR-0013](decisions/0013-selectable-lossless-lossy-recording.md)

**Motivation / context.** The encoder is configured `thread_count = 0` (all
cores). It runs on its own thread (decoupled from grab by a bounded queue,
ADR-0011), but competes for the same cores the grab thread needs to finish
`process()` in time - a contributor to `#260720` when recording is on. The rig PC
has an NVIDIA RTX 4060 Ti whose **NVENC** block is separate silicon from both the
CPU and CUDA cores; PyAV in the `drieu_t_maze` env exposes `h264_nvenc` /
`hevc_nvenc` / `av1_nvenc`.

**Sketch of approach.** Either (a) switch H.264 recording from `libx264` to
`h264_nvenc` (GPU encode, frees CPU cores; add `nv12`/`yuv420p` pixel format + a
CQ/bitrate option), and/or (b) cap `thread_count` to leave cores for tracking.
Use the `track_ms` readout (added for #260720) to pick the operating point.
Keep FFV1 (lossless) on CPU; NVENC is for the compressed path.

**Evaluation / acceptance.** With recording on, `track_ms` and `src_drops` drop
toward their recording-off values; recorded file quality/size stays acceptable for
a behavioural record; no encode `queue_drops` regression.

**Effort / risk.** Low-medium. NVENC quality-per-bit is slightly below libx264 at
matched size; verify visual sufficiency. Adds a GPU-driver dependency for the
compressed path.

**Open questions.** Default to NVENC when available and fall back to libx264? Which
rate-control (CQ vs bitrate)? Expose as a GUI toggle or auto-detect?

**ADR needed?** Yes - it changes the recording codec/quality trade-off
(extends ADR-0013).

### FW-0014: Zone-entry latency floor for a vision-triggered cue path

- **Status:** Partially done
- **Date added:** 2026-07-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/maze_state.py` (`min_dwell_ticks`, commit logic),
  `host/maze_state_view.py` / `host/rules_view.py` (poll intervals), any future
  host->firmware cue command
- **Related ADRs:** [ADR-0025](decisions/0025-maze-state-module.md) (min-dwell
  hysteresis), [ADR-0023](decisions/0023-position-based-rules-engine.md)
- **Related FW:** [FW-0008](#fw-0008-phase-3-transition---firmware-correction-trials--spatially-gated-cue)
  (spatially-gated cue - would consume this)
- **Related ADRs (progress):** [ADR-0040](decisions/0040-tracking-off-grab-thread.md)
  (tracking off the grab thread),
  [ADR-0041](decisions/0041-shared-maze-state-pipeline.md) (one shared estimator
  ticking at the camera frame rate),
  [ADR-0042](decisions/0042-fast-actuation-maze-state-view.md) (fast low-latency
  view + worker push seam) and
  [ADR-0043](decisions/0043-rules-actuation-thread.md) (actuation off the Tk poll)

**Update (2026-07-22, latest).** The **host vision cue path itself now exists**
(ADR-0044 + ADR-0045): a host->firmware cue command (`CUE_ON/CUE_OFF` +
`CUE,VISION|BEAM`, PROTO_VERSION 5) and a pure `CueGate` (`host/cue_gate.py`) that
gates the tone on the fast-view zone (CHOICE = central stem up-stem, RETURN =
redrawn return zone), with **fail-open** on the choice cue and fail-safe on the
return, driven by the `cue_controller.py` Cue tab off the actuation-thread seam.
Onset is measured offline via `maze_state_validate.py --cue`. What REMAINS for
this item is only the beam+vision **fusion** for observability (committed-entry =
beam ENTRY *confirmed* by vision forward progress) - the current cue is
Celine's deliberate **vision-only** first cut ("ON/OFF just based on vision for
now ... eventually a fusion signal using both vision and beams"). Fusion would
add the beam fiducial back as a precise onset time while vision resolves
commitment-vs-reversal.

**Update (2026-07-22, earlier).** The **distinct fast/low-latency view** and the
**move off the Tk poll** called for below are now done: ADR-0042 added a second
low-`min_dwell` estimator (default 1 frame) with a worker push seam
(`subscribe_fast`), and ADR-0043 moved reward actuation onto a dedicated thread
fed by those pushes + routed lick edges, so rules react within ~1-2 frames instead
of a Tk poll. The fast push -> actuation-thread seam is what the cue path attached
to.

**Update (2026-07-22).** The *poll-rate* half of the floor below is gone: ADR-0041
moved the one estimator onto the frame-rate tracking worker, so `min_dwell_ticks`
now counts camera frames (~50-100 ms) instead of ~3 Tk polls (~300-450 ms). What
remains for this item is the beam+vision *fusion* for observability, a distinct
**fast/low-latency view** (lower `min_dwell`, evaluated on the worker) separate
from the debounced display/logging state, and confidence-dropout fail-open - i.e.
Phase 2b builds on this seam. The motivation below is kept for context but its
"evaluated only on the Tk poll" premise is now historical.

**Motivation / context.** Part of `#260720` is that zone **entry** registers late
and variably ("rat is well into the zone before entry commits"). This is largely
architectural, not CPU: entry is evaluated only on the Tk poll (100-150 ms) and a
new zone must persist `min_dwell_ticks = 3` consecutive polls before it commits -
a ~300-450 ms floor even at zero load. The *variability* comes from confidence
loss (returns `UNKNOWN` until re-lock) and dwell-counter resets on boundary
jitter. A future position-triggered auditory cue (none today; cues are firmware
beam-triggered) would inherit this floor, hurting the spatial consistency of cue
onset.

**Why beams alone are insufficient (the deeper reason for a vision cue path).** A
beam break is an *event*, not a *state*: a beam-only maze-state machine is **not
real-time observable**. Example (Celine, 2026-07-22): the rat breaks the central-
stem ENTRY beam, but can then either continue toward the EXIT beam *or* turn back
to the reward well - and beam-only, that branch is unobservable until a *future*
break (the EXIT sensor) resolves it. Many such break sequences are ambiguous, so
"which state is the rat in now" is only decidable in the context of a future
break. Beam-only therefore forces a hard trade: fire the cue early on the ENTRY
break (false cues when the rat reverses) or wait for a downstream break to be
certain (too late for an entry-timed cue). The firmware has exactly this gap today
- `task_core.h` plays the tone the whole time it is in `CueRunning` (between ENTRY
and EXIT), so a rat that breaks ENTRY then turns back keeps the tone until it
eventually trips EXIT. Vision's real role here is **observability**: it supplies
the continuous trajectory *between* beams so commitment-vs-reversal is answerable
*now*, not retrospectively.

**Sketch of approach.** Treat it as sensor fusion, not vision-vs-beam: **beams are
precise spatial/temporal fiducials** ("crossed this line, at this instant") and
**vision is the connective tissue that makes state observable between them**.
Define cue onset as *committed entry* = the beam ENTRY event **confirmed** by
vision showing sustained forward progress (the estimator already computes
`direction` up_stem/down_stem and `stem_progress` 0..1 - reuse them), evaluated on
the grab/tracking thread so it resolves within a few frames (tens of ms) rather
than waiting for the EXIT beam. Vision should **fail open** (defer to the beam when
tracking is unconfident) so a confidence dropout degrades gracefully instead of
dropping cues. Also expose a lower `min_dwell_ticks` + faster evaluation for this
path, distinct from the debounced display/logging state.

**Evaluation / acceptance.** Measured entry-commit latency (vs a beam-break ground
truth, cf. `maze_state_validate.py`) meets the cue's spatial-consistency budget
with acceptable false-edge rate; scripted turn-back sequences (ENTRY break then
reverse) do **not** fire/sustain the cue; a confidence dropout falls back to beam
behaviour rather than missing the cue.

**Effort / risk.** Medium-high. It is a fused host+firmware state estimator, not a
knob; couples tightly to FW-0008 (where the cue actually lives) and FW-0012 (the
thread model that makes the vision signal low-latency).

**Open questions.** Exact scientific definition of the cue-onset (and cue-*offset*)
event in commitment terms - does a mid-cue reversal abort the tone? What
`stem_progress`/`direction` threshold and frame-count define "committed"? Does the
fusion live in firmware (host sends a vision "committed" flag) or does the host own
the decision and command the tone? Per-zone settings?

**ADR needed?** Yes - it changes maze-state commit timing semantics
(extends ADR-0025).

### FW-0015: Scoped rat/blocker de-merge (restore splitting only if needed)

- **Status:** Proposed
- **Date added:** 2026-07-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tracker.py` (`RatTracker.process` blocker branch,
  `_footprint_overlap`), `host/test_tracker_blocker.py`
- **Related ADRs:** [ADR-0039](decisions/0039-blocker-containment-drop.md) (the
  containment-drop that accepted this trade-off), ADR-0034, ADR-0035

**Motivation / context.** ADR-0039 replaced per-frame pixel-subtraction with
dropping whole detections inside the blocker footprint, to cut per-frame load. The
accepted trade-off: a rat **fused** with the blocker into one contour is dropped
(brief COAST during contact) rather than split. If the blocker sits at a
decision-relevant spot and the rat contacts it often, that brief loss may matter.

**Sketch of approach.** Detect only the *fused* case cheaply - a single detection
whose bbox overlaps the footprint **and** has substantial area outside it - and do
pixel-subtraction + local re-detect **just for that one blob**, not a whole-frame
second pass. Everything else keeps the ADR-0039 single-pass drop.

**Evaluation / acceptance.** During scripted contact the rat stays tracked on its
own side (no steal onto the blocker) while `track_ms` stays near the ADR-0039
baseline for non-contact frames; existing blocker tests plus a restored contact
test pass.

**Effort / risk.** Low-medium. Gated on evidence from the `track_ms` /
reliability data that the contact case actually hurts an experiment.

**Open questions.** What outside-area fraction defines "fused"? Is local
re-detection cheap enough to be worth it vs just accepting the coast?

**ADR needed?** Yes if it changes the ADR-0039 behaviour (supersede the relevant
part); no if it is a guarded, evidence-driven addition.

### FW-0016: Migrate trial-sequence / cue-identity from firmware to host

- **Status:** Partially done - an initial host-owned realization LANDED as
  [ADR-0046](decisions/0046-host-owned-phase3.md) (host owns the sequence,
  identity, scoring, and reward in Free Roam with the firmware as an actuator;
  `host/trial_sequence.py` + `host/phase3_task.py` + `host/phase3_controller.py`,
  `CUE_ON,<kind>,<hz>` in PROTOCOL v6). What REMAINS open here is the
  firmware-authoritative variant (host AUTHORS + uploads the sequence, firmware
  stays the real-time trial-advance authority) for a Full-task deployment where
  reward timing must be on-Due - see ADR-0046's "Alternatives considered".
- **Date added:** 2026-07-22
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/task_core.h` (`generateSequence`,
  `cueFor`, `correctArm`), `firmware/cue-guided-task/cue-guided-task.ino`,
  `firmware/PROTOCOL.md` (a sequence-upload line + handshake), `host/trial_sequence.py`
  (already exists; would author the uploaded schedule)
- **Related ADRs:** [ADR-0046](decisions/0046-host-owned-phase3.md) (the initial
  host-owned realization), [ADR-0044](decisions/0044-host-driven-cue-command.md) (the
  semantic `CUE_ON,<kind>` command chosen to stay valid across this migration),
  [ADR-0045](decisions/0045-vision-cue-zone-gate.md) (the host cue gate that
  consumes host-side identity), FW-0001 (transition-bias generator this would host)

**Motivation / context.** Today the firmware owns the trial sequence and the tone
identity: `generateSequence` builds the L/R schedule, `correctArm` is latched on
the `B_ENTRY` beam, and `cueFor()` maps it to a frequency. ADR-0044 kept the wire
command SEMANTIC (`CUE_ON,CHOICE`, not `TONE_ON,<hz>`) precisely so identity can
move to the host later without another protocol bump. Two forces push that way:
(a) ADR-0044 notes a latent race - the host decides the choice-cue ONSET from
vision while the firmware still resolves WHICH tone from the ENTRY beam; hosting
the sequence removes the split-brain; (b) richer sequence logic (FW-0001's
60/40 transition bias, correction trials in FW-0008) is easier to write and test
in Python than on the Due.

**Sketch of approach.** Add a pure host `trial_sequence` core (deterministic from
a seed, host-testable like `generateSequence`) that owns the L/R schedule and the
per-trial correct arm + tone identity. The host advances trials on the events it
already sees (beams / zone entries / reward) and resolves `CUE_ON,CHOICE` to a
specific tone; the firmware keeps synthesizing tones + TTLs. Decide the source of
truth for trial advancement (host vs firmware) and how they stay in sync.

**Evaluation / acceptance.** Host unit tests over long sequences (balance,
transition ratio, anti-bias cap, correction-trial rules); a bench check that
host-resolved identity matches the firmware's `cueFor` for the same schedule
during a transition period; no missed/duplicated trials across a mode switch.

**Effort / risk.** Medium-high. Splitting authority for trial state between host
and firmware is the main risk (drift/desync); needs a clear ownership decision and
probably a firmware "report current trial" line for reconciliation.

**Open questions.** Does the host or firmware remain the trial-advance authority?
How is the seed shared so both sides agree? Is this a hard cutover or a
dual-run reconciliation period? Does it subsume FW-0001's generator?

**ADR needed?** Yes - it moves a core behavioral-timing responsibility across the
host/firmware boundary.

### FW-0017: End-to-end cue-onset latency from the firmware CUE echo

- **Status:** Proposed
- **Date added:** 2026-07-22
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/maze_state_validate.py` (a `load_cue_events` parser +
  a firmware-echo alignment pass), `host/protocol.py` (`cue_info`, already added)
- **Related ADRs:** [ADR-0045](decisions/0045-vision-cue-zone-gate.md) (the offline
  CueGate-replay latency this complements), [ADR-0044](decisions/0044-host-driven-cue-command.md)
  (the `<ms>,CUE,ON,...` echo this would parse)

**Motivation / context.** `maze_state_validate.py --cue` already measures the
**vision-decision** component of cue-onset spread (offline CueGate replay vs the
beams). It does NOT measure the **command/serial/firmware** component - the extra
latency from the host's `CUE_ON` send to the true acoustic onset. The firmware
emits `<ms>,CUE,ON,<kind>,<freq>` on every real (re)start (ADR-0044), and the
session log carries it with a wall-clock stamp, so the realized end-to-end onset
can be aligned to the beam ground truth offline - closing the budget breakdown the
mission asked for (decision -> tone).

**Sketch of approach.** Add `load_cue_events(session_csv)` (reuse `cue_info`) to
pull firmware `CUE,ON` echoes with their wall-clock time, then align them to the
cue-relevant beams like `cue_report` does. Handle the return-side ambiguity: the
`RETURN` echo carries no L/R side, so match a `RETURN` onset to the NEAREST of the
two return beams within the window (or infer side from the concurrent track).
Report realized-onset-vs-beam alongside the offline CueGate prediction so the
command-path delta is explicit.

**Evaluation / acceptance.** On a recorded session with the cue armed: the
realized `CUE,ON` onsets align to their beams within the window, and the
(realized - predicted) delta quantifies the command/serial/firmware latency;
consistent with a bench loopback measurement of `CUE_ON` -> `TONE_ON` TTL.

**Effort / risk.** Low. Pure offline harness addition; main subtlety is the
return-side disambiguation.

**Open questions.** Match `RETURN` echoes to the nearest return beam, or require a
track to disambiguate side? Should the harness ingest the TTL log directly if one
is exported, for a firmware-internal latency number?

**ADR needed?** No - it extends an existing measurement tool without changing
behavior.

### FW-0018: Hardware session sync fiducial (firmware `SYNC` TTL + camera-visible LED barcode)

- **Status:** Proposed
- **Date added:** 2026-07-23
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/cue-guided-task.ino` (+ `firmware/common/rig_config.h`, `firmware/PROTOCOL.md`, `PROTO_VERSION` bump) for a `SYNC` command that pulses an Open Ephys TTL and drives an LED in the camera FOV; `host/session_controller.py` (`mark_session_start` — the seam it attaches to), `host/session_log.py` (fiducial record), `host/camera_view.py` (detect/record the LED barcode in the sidecar), later `host/rig_logger.py`
- **Related ADRs:** [ADR-0048](decisions/0048-host-session-orchestration-and-manifest.md) (the host-only session orchestrator + the single fiducial seam this replaces the host-t0 anchor at), [ADR-0011](decisions/0011-camera-tab-freerun-ffv1.md) (free-run camera + the `cam_block_id`/`cam_timestamp` sidecar columns future-proofed for hardware triggering), [ADR-0002](decisions/0002-transparent-line-passthrough.md) (why a host marker must loop through firmware), [ADR-0009](decisions/0009-runtime-training-modes-and-logging.md) (the serial log the TTL/echo would anchor)
- **Design doc (2026-09-02):** this entry is now **Phase 3** of
  [`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md)
  (§5), which retargets the sketch below in three ways. (1) **Acquisition
  target:** the neural recording will be **Neuropixels over PXI** (SpikeGLX or
  Open Ephys Neuropix-PXI), not the Open Ephys acquisition board's I/O BNCs. Those
  systems already lock the probes to the NI digital-input card via the imec
  basestation's 1 Hz SMA sync, so the Due only has to reach **one NI digital-in
  line** (3.3 V TTL; confirm the card's threshold). (2) **Two rates from one
  sequence:** the standard Allen / Open Ephys 32-bit, 10 ms-per-bit barcode is
  right for NI (existing decoders) but invisible at ~30 fps, so a second Due pin
  drives a camera-facing LED - via a **spare optocoupler-module channel** on the
  electronics board, like the cue LEDs (FW-0056) - with a slow pattern (bits of
  >= 3 frame periods, e.g. 100 ms; 8-bit code every ~10 s). Both are generated
  from the same PRNG sequence number so a camera-decoded and an NI-decoded code
  name the same `seq`; the simpler one-slow-pattern-for-both variant is the bench
  alternative. (3) **Relation to Phase 1:** the board-LED fit (FW-0045) already
  gives video<->Arduino from natural events; this line adds the Arduino<->NI leg
  and a behaviour-independent, drift-proof fiducial, and its LED is a guaranteed
  time-labelled anchor for the constellation registration and the session-start
  roll-call. Everything below (the `SYNC` command, `<ms>,SYNC,<seq>` echo,
  `mark_session_start` seam, manifest `fiducial` record, graceful fallback) still
  applies.

**Motivation / context.** ADR-0048's session anchor is deliberately coarse: a
host-t0 in wall/monotonic clocks plus an optional `PING`→`PONG` in the serial
log, so cross-stream alignment is tens-of-ms and carries serial latency. Once
neural recording (Open Ephys) is integrated the camera will be hardware-triggered
or emit a per-frame TTL, and we will want **sub-ms, acquisition-grade** alignment
of video ↔ serial ↔ neural. A single hardware fiducial at session start (and
optionally periodically) that is simultaneously visible to *every* stream is the
standard way to get it: a TTL edge into Open Ephys (and the serial log via the
firmware echo) that co-occurs with a **camera-visible LED** flash, so the video
can be aligned to the electrical timeline without trusting any software clock.

**Sketch of approach.** Add a `SYNC` command the firmware accepts (alongside
`MODE`/`PING`/`CUE_ON`...) that (a) pulses a dedicated Open Ephys TTL line, (b)
flashes an LED positioned in the camera FOV, and (c) re-emits a stamped
`<ms>,SYNC,<seq>` line so it lands in the serial log (respecting ADR-0002 — the
host can't inject into other clients' streams, only the firmware re-emit reaches
`rig_logger.py`). Randomize the flash as a short **barcode** (a few bits of
on/off, à la Bpod/`labcams` sync) so each fiducial is uniquely identifiable and
robust to dropped frames. Have `session_controller.mark_session_start` call
`send("SYNC")` in addition to (or instead of) `PING`, and record the method in
the manifest `fiducial` field (`method: firmware-sync`, with the TTL line + LED
ROI). Detect the LED in `camera_view` (a fixed ROI intensity threshold) and log
the barcode + frame index to the sidecar so the video timestamp of each fiducial
is recovered offline; the same `SYNC` seq ties the serial-log line, the Open
Ephys TTL, and the video frame together.

**Evaluation / acceptance.** Bench: a scope/logic-analyzer shows the `SYNC` TTL
edge and the LED-on transition co-occur within the required tolerance; the LED
barcode is detected in the recorded video at the expected frames; the same seq
appears in the serial log, the sidecar, and the Open Ephys TTL events, and the
three timelines align to sub-ms after fitting. Regression: the host-t0 path still
works when the hardware is absent (graceful fallback — no firmware = `PING` only).

**Effort / risk.** Medium — needs a Due reflash (protocol change), a spare TTL
line + an LED wired into the FOV, and LED-detection code in the camera path.
Risks: LED placement that doesn't occlude behavior yet is reliably detected;
exposure/rolling-shutter effects on the barcode; keeping the fallback clean.

**Open questions.** One fiducial at start, or periodic re-syncs to bound clock
drift over a long session? Barcode length / bit rate vs the camera frame rate?
Which TTL line and LED GPIO on the Due? Should `camera_view` detect the LED live
or only offline from the recording? Does the fiducial also gate the future
hardware-triggered/per-frame-TTL camera mode?

**ADR needed?** Yes — it changes the serial protocol (Due reflash) and defines
the cross-stream synchronization mechanism, both non-obvious decisions.

### FW-0019: One reward seam + rate backstop across the task controllers

- **Status:** Done - implemented under
  [ADR-0054](decisions/0054-unified-reward-dispatcher.md). A shared
  `host/reward_dispatcher.py` (`RewardDispatcher`) now owns the global rate
  backstop (moved out of `rules_engine._apply_global`), the pulse/volume record,
  and the `R<port>` send; one instance is injected into both the Rules
  (`rules_view._dispatch_reward`) and Phase 3 (`phase3_controller._fire_reward`)
  controllers, so a Phase 3 reward is rate-limited + recorded like a rules reward.
  No on-wire framing change. Tests: `host/test_reward_dispatcher.py` (+ the
  relocated engine backstop assertion). The reward-parameter parity follow-up is
  FW-0024.
- **Date added:** 2026-07-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/rules_engine.py` (`_apply_global`, the global rate
  backstop + LogEvent pairing), `host/phase3_controller.py` (`_send_cmd`, the
  direct `R<port>` fire at 451/522), `host/phase3_task.py` (reward config)
- **Related ADRs:** [ADR-0053](decisions/0053-gui-tab-streamlining.md) (the
  GUI regroup that surfaced this; it deliberately deferred the reward-core dedup),
  [ADR-0026](decisions/0026-reward-shaping-phases.md) / [ADR-0030](decisions/0030-prime-at-choice-entry.md)
  (reward-shaping seam the rules engine gates), [ADR-0019](decisions/0019-reward-volume-and-pulse-duration-logging.md)
  (pulse/volume logging any seam must preserve)
- **Related FW:** [FW-0009](#fw-0009-triggerdispenser-decomposition-of-the-well-reward-rule)
  (Trigger/Dispenser split of the well rule — the same reward plumbing viewed
  from the rules side)

**Motivation / context.** The two host task controllers dispense reward through
**two unrelated paths**. The Rules engine routes every `FireReward` intent
through `_apply_global` (`rules_engine.py` 815-838), which enforces a global
minimum-interval **rate backstop** and pairs each accepted fire with a
`LogEvent` (and a `"suppressed"` event when rate-limited). Phase 3 instead fires
reward directly (`phase3_controller._send_cmd`, `R<port>...`) with no shared
backstop and its own logging. So the anti-spam guarantee, the reward-volume
accounting (ADR-0019), and the log shape differ between the two task modes for
no principled reason — an accident of the tabs having grown separately.

**Sketch of approach.** Introduce one small **reward seam** (e.g. a
`RewardDispatcher`) that both controllers call: it owns the global rate backstop,
the pulse/volume log record, and the actual `R<port>` send, so a fire is
identical whichever task drove it. Rules keeps emitting `FireReward` intents into
it; Phase 3 emits its scored-choice reward into the same seam instead of building
the command inline. Fold this in after ADR-0053's shared vision-actuator skeleton
(refactor A) exists, since both controllers will already share a base.

**Evaluation / acceptance.** The existing rules reward tests
(`test_well_reward.py` / rules engine tests) pass unchanged; add a focused test
that a Phase 3 reward is rate-limited and logged identically to a rules reward;
no change to on-wire `R<port>` framing or reward volume accounting.

**Effort / risk.** Medium. Risk is coupling a behavioral seam (reward gating) to
the two task modes — do it only once the shared skeleton lands, and keep the
backstop interval configurable per mode if their timing budgets differ.

**Open questions.** Should the global backstop interval be shared or per-mode?
Does Phase 3 want the `"suppressed"` LogEvent semantics, or a lighter record?

**ADR needed?** Yes — it unifies a reward-gating/logging seam across two task
modes (a behavioral-timing decision), likely a small follow-up to ADR-0026/0053.

### FW-0020: Shared choice-commit edge in the task-event layer

- **Status:** Done - implemented under
  [ADR-0055](decisions/0055-shared-choice-commit-edge.md). Added
  `TaskEventFrame.choice_committed` + `trip_id` (a once-per-outbound-excursion
  edge in `host/task_events.py`, re-armed on HUB presence, consumed on the first
  choice entry regardless of stem); the rules `choice`/`choice_via_stem`
  credentials, `Phase3Task` scoring, and `behavior_stats` now all read it, and
  each dropped its own private latch. Chose "Option A" on both open questions
  (fire regardless of stem; re-arm on HUB presence): the rules reward path and the
  readout are unchanged on the shipped profiles; Phase 3 changes only the rare
  non-stem-first-entry case (that trip yields no score, but the sequence trial is
  preserved, not burnt). Behavior pinned by tests before and after.
- **Date added:** 2026-07-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/task_events.py` (task-semantic event layer over the
  maze-state estimator), `host/rules_engine.py` (`_earn_credential`
  `choice_via_stem` + the per-excursion latch), `host/phase3_task.py` (choice
  scoring + `_scored_this_trial` latch)
- **Related ADRs:** [ADR-0053](decisions/0053-gui-tab-streamlining.md) (deferred
  this event-layer dedup out of the regroup), [ADR-0026](decisions/0026-reward-shaping-phases.md)
  (the task-event layer), [ADR-0038](decisions/0038-once-per-excursion-well-credit.md)
  (per-excursion choice latch), [ADR-0025](decisions/0025-maze-state-module.md)
  (the maze-state stream both consume)
- **Related FW:** [FW-0019](#fw-0019-one-reward-seam--rate-backstop-across-the-task-controllers)
  (the reward seam this feeds)

**Motivation / context.** Both task controllers independently answer the same
question — *"has the rat just committed an outbound left/right choice, once per
trip?"* — with their own latch. The rules engine earns a `choice_via_stem`
credential and latches it per excursion (ADR-0038); Phase 3 scores the choice and
guards it with `_scored_this_trial`. Same maze-state input, same
"once-per-outbound-trip" predicate, two hand-rolled implementations that can
drift (e.g. different debounce or re-arm rules), which is exactly the kind of
silent behavioral divergence the comprehension-debt guardrails warn about.

**Sketch of approach.** Promote a single **choice-commit edge** into the shared
task-event layer (`task_events.py`): emit one `ChoiceCommitted(side, trip_id)`
event, latched once per outbound excursion, that both the rules credential logic
and the Phase 3 scorer subscribe to instead of each detecting the edge itself.
Keep the maze-state estimator as the sole upstream source.

**Evaluation / acceptance.** Pure refactor: rules `choice_via_stem` behavior and
Phase 3 scoring are unchanged on the shipped profiles (existing task-event and
well-reward tests pass); add a focused test that the shared edge fires exactly
once per outbound trip and re-arms on return.

**Effort / risk.** Medium. Risk is subtle timing differences between the two
current latches; capture both behaviors in tests before unifying.

**Open questions.** Do the two consumers agree on the exact commit point
(stem-gated vs zone-entry), or does unifying force a behavioral choice? Does the
edge belong in `task_events.py` or a thin layer above the estimator?

**ADR needed?** Yes if unifying changes either mode's commit semantics; no if it
is a pure extraction that both already agree on.

### FW-0023: Shared preview *producer* loop helper

- **Status:** Done - implemented directly (a mechanical UI-loop extraction, no
  ADR, as anticipated below). Added `preview.PreviewLoop`, a small opt-in driver
  taking `(frame, label, interval_ms, max_w, source, draw, is_closed)` that owns
  the `after`-based re-arm, the closed/viewable/`TclError` guards, the
  newest-frame fetch, the scale-to-`max_w`, the `PhotoImage` retention, and
  teardown (reusing `safe_after` + `render_bgr_to_label` unchanged). The three
  tabs with this loop - `tracker_view.py`, `maze_state_view.py`, `rules_view.py` -
  now build one `PreviewLoop` and pass a `_draw_preview(disp, scale)` overlay
  callback; their `_schedule_preview`/`_render_preview` pairs and per-tab
  `_photo_preview` refs are gone. Tracker's mask render folded into its draw
  callback (same per-frame `result`); rules recovers the full-frame size from
  `disp.shape / scale`. No visible change. **Phase 3 excluded:**
  `phase3_controller.py` has no live-preview loop to collapse (it consumes the
  frame *subscription* for task processing, never rendering frames to a Tk
  label), which answers this item's open question about the Phase 3 view.
- **Date added:** 2026-07-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/preview.py` (currently holds `safe_after` +
  `render_bgr_to_label`), the per-tab preview loops in `host/tracker_view.py`
  (`_schedule_preview` / `_render_preview`), `host/maze_state_view.py` (same
  pair), `host/rules_view.py`, and `host/phase3_controller.py`
- **Related ADRs:** [ADR-0053](decisions/0053-gui-tab-streamlining.md) (the
  Setup/Operate review that surfaced the remaining duplication),
  [ADR-0018](decisions/0018-landmark-annotations.md) / [ADR-0025](decisions/0025-maze-state-module.md)
  (the overlays the loops draw)
- **Related FW:** [FW-0006](#fw-0006-shared-base-class-for-still-frame-editors)
  (the modal still-frame editors — the *other* half of the tabs' shared UI
  scaffolding)

**Motivation / context.** `preview.py` already deduped the **render** step
(`render_bgr_to_label`) and the `after`-scheduling guard (`safe_after`), but each
tab still hand-writes the surrounding **producer loop**: a `_schedule_preview`
that re-arms via `after(PREVIEW_INTERVAL_MS, ...)`, grabs the newest frame from
the camera/tracker, computes the display scale to `PREVIEW_MAX_W`, calls a
per-tab `draw(disp, scale)` overlay, and tears down on close. That outer loop is
copied across at least four modules with only the draw callback differing.

**Sketch of approach.** Add a small **preview-loop driver** to `preview.py` that
owns the `after`-based re-arm, the newest-frame fetch, the scale computation, and
the teardown, taking `(interval_ms, max_w, source, draw)` — so each tab supplies
only its overlay `draw` callback and its source. Keep it opt-in (tabs with
unusual needs, e.g. the mask view, can stay bespoke). Best done while ADR-0053 is
already touching these modules (Setup merge).

**Evaluation / acceptance.** No visible change: each tab's live preview + overlay
looks and updates the same; the per-tab `_schedule_preview`/`_render_preview`
boilerplate collapses to a driver call + a draw callback; teardown still ignores
`TclError` on a closed widget.

**Effort / risk.** Low-medium. Risk is over-generalizing for tabs whose sources
differ (camera vs tracker publisher); keep the driver small and opt-in.

**Open questions.** One driver parameterized by source, or a thin base the tabs
subclass? Does the fast-view/actuation preview (Phase 3) fit the same driver or
stay separate?

**ADR needed?** No — a mechanical UI-loop extraction, like the original
`preview.py` split.

### FW-0024: Config-driven Phase 3 task/reward parameters (parity with Rules)

- **Status:** Done — implemented in
  [ADR-0070](decisions/0070-config-driven-phase3-parameters.md) (versioned
  `host/phase3.json` + pure `host/phase3_config.py`; reward/cue editable with Save,
  scientific sequence/tones file-only + Reload, optional pinned seed). Started flat
  (no profiles), as recommended below.
- **Date added:** 2026-07-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/phase3_task.py` (`Phase3Config`), `host/trial_sequence.py`
  (`TrialConfig` + tone Hz), `host/cue_gate.py` (`CueParams`),
  `host/phase3_controller.py` (load/apply + persist), a new `host/phase3.json`,
  optionally a pure config/editor core mirroring `rules_engine.py`'s editor support
- **Related ADRs:** [ADR-0026](decisions/0026-reward-shaping-phases.md) /
  [ADR-0031](decisions/0031-gui-edit-rules-json.md) (the profiles + GUI-edit-and-
  write-back pattern to mirror), [ADR-0046](decisions/0046-host-owned-phase3.md) /
  [ADR-0047](decisions/0047-phase3-return-schedules-and-session-log.md) (host-owned
  Phase 3 + session log), [ADR-0054](decisions/0054-unified-reward-dispatcher.md)
  (the unified reward dispatcher the reward params feed)
- **Related FW:** [FW-0019](#fw-0019-one-reward-seam--rate-backstop-across-the-task-controllers)
  (reward execution seam this parameterizes),
  [FW-0008](#fw-0008-phase-3-transition---firmware-correction-trials--spatially-gated-cue)
  (a second Phase 3 stage that would justify profiles),
  [FW-0016](#fw-0016-migrate-trial-sequence--cue-identity-from-firmware-to-host)
  (trial-sequence ownership this must not pre-empt)

**Motivation / context.** Phase 3's reward, sequence, and cue knobs are hardcoded
in frozen dataclasses (`Phase3Config` = port 2 / 300 ms / reward-incorrect) plus
ephemeral Tk vars (seed, cue params) that reset every launch, whereas Rules is
fully driven by a versioned `rules.json` with a GUI editor, validation, and
write-back (ADR-0031). So Phase 3 parameters can't be changed without editing
code, aren't reproducible, and the operator's mental model differs between the two
task tabs. Update: [ADR-0069](decisions/0069-phase3-reward-topups-via-shared-dispenser.md)
added editable reward `pulse_ms` + `max_topups` Tk vars (applied on arm), but like
the other Phase 3 knobs they still reset every launch and aren't recorded in a
config file — so the persistence/reproducibility gap this item closes remains.

**Sketch of approach.** Add a versioned `host/phase3.json` with `reward` (port,
pulse_ms, max_topups, reward_incorrect), `sequence` (max_trials, block_size, max_same_run,
tone Hz, seed policy), and `cue` (choice/return enabled, require_up_stem,
min_confidence) sections, loaded into `Phase3Config`/`TrialConfig`/`CueParams`
with defaults matching today's behavior. Put loading/coercion/validation in a pure
core (like `rules_engine`'s editor support) and keep the Tk shell thin. Start
**flat** (no profiles); add a named-profile map + phase dropdown only once a second
real Phase 3 stage exists (e.g. FW-0008 correction trials). Stamp the resolved
config into the Phase 3 data-file header / session manifest for reproducibility.

**Evaluation / acceptance.** Defaults reproduce current behavior with no
`phase3.json` present; edits persist across launches and are rejected if malformed
(reuse the ADR-0031 validate-before-write pattern); the resolved reward
`port`/`pulse_ms` flow through the shared `RewardDispatcher` (ADR-0054); the
session data file records the parameters used.

**Effort / risk.** Medium. Main risks: over-building profiles ahead of need
(CONTRIBUTING #6); putting scientific params (tone Hz, balancing) in JSON without
guarding them; and not pre-empting FW-0016's trial-sequence ownership decision.

**Open questions.** One shared task-config file or per-controller files? Fixed vs
random seed policy in config? Which sequence/cue params are safe to expose vs
remain ADR-gated? Flat now and profiles later, or profiles from the start?

**ADR needed?** Yes — it changes how Phase 3 is configured and persisted (a small
follow-up to ADR-0046, mirroring ADR-0031).

### FW-0025: Surface the broker's link health in the GUI

- **Status:** Proposed
- **Date added:** 2026-07-27
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/rig_broker.py` (would need a way to tell clients),
  `host/rig_io.py` (`RigClient`), a status indicator in `host/experiment_control.py` (Rig
  view bottom strip, near the Session panel)
- **Related ADRs:** [ADR-0062](decisions/0062-broker-bounded-writes-and-liveness-probe.md)
  (the detection this would display),
  [ADR-0002](decisions/0002-transparent-line-passthrough.md) (the passthrough rule
  any broker->client status message has to work around)

**Motivation / context.** ADR-0062 makes the broker notice a wedged Arduino within
~25 s, but it only says so in the **broker's own console window**. From the GUI a
dead rig still looks like a quiet one: the readouts simply stop updating. During
the 2026-07-27 lockouts (`#260727_SerialLockout`) the operator kept clicking
manual-feed buttons and only learned something was wrong on closing the GUI. An
on-screen indicator would have said so immediately.

**Sketch of approach.** The awkward part is that the broker is a verbatim line
passthrough (ADR-0002), so it has no channel for talking *about* the link. Options
worth weighing: a distinguishable out-of-band line (e.g. a `#`-prefixed
`#LINK,DEAD` that `protocol.parse` already rejects, at the cost of denting the
passthrough guarantee); a small side channel on a second TCP port; or keeping the
broker silent and having each client run its own `LivenessMonitor` over the lines
it receives — which needs no broker change at all, since `serial_liveness.py` is
already a reusable pure core, but duplicates the probe decision per client and
would have several clients writing `STATUS`. The client-side variant probably wins
if the client only *watches* (never probes) and treats the broker's probe traffic
as the stimulus.

**Evaluation / acceptance.** With the Due wedged on the bench (or its cable
pulled), a Rig-view indicator turns red within ~30 s and names the RESET remedy;
it stays green across a 10-minute healthy session with a resting rat (no false
alarms during legitimate quiet); and no extra `STATUS` traffic appears per
connected client.

**Effort / risk.** Small-to-medium. Main risk is eroding ADR-0002's passthrough
guarantee for a cosmetic gain — hence the preference for a watch-only client-side
monitor.

**Open questions.** Watch-only per client, or one authoritative verdict from the
broker? Where does the indicator belong (Rig view strip, Session panel, or the
window title)? Should a dead link also block/grey the manual actuation buttons, or
just warn?

**ADR needed?** Yes if the broker gains an out-of-band message (it narrows
ADR-0002); no if clients only watch the existing stream.

### FW-0027: One trigger/effect framework behind Phases 1, 2a and 3

- **Status:** Proposed
- **Date added:** 2026-07-30
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/task_events.py` (the shared predicate vocabulary),
  `host/rules_engine.py` + `host/rules.json` (the Phase 1/2a/2b rule templates),
  `host/phase3_task.py` + `host/phase3_controller.py` (the hand-written Phase 3
  state machine), `host/cue_gate.py` (the cue as one more gated effect)
- **Related ADRs:** [ADR-0026](decisions/0026-reward-shaping-phases.md) (the
  credential-gated well rule that unified Phases 1/2a/2b),
  [ADR-0046](decisions/0046-host-owned-phase3.md) (Phase 3 as a separate
  host-owned controller), [ADR-0055](decisions/0055-shared-choice-commit-edge.md)
  (the first predicate deliberately shared across both controllers),
  [ADR-0054](decisions/0054-unified-reward-dispatcher.md) (the reward *effect*
  already unified), [ADR-0061](decisions/0061-return-cue-requires-outbound-excursion.md)
  and [ADR-0067](decisions/0067-choice-cue-requires-hub-departure.md) (the two cue
  credentials that prompted this)
- **Related FW:** [FW-0009](#fw-0009-triggerdispenser-decomposition-of-the-well-reward-rule)
  (the Trigger/Dispenser split - the same seam seen from the rules side),
  [FW-0024](#fw-0024-config-driven-phase-3-taskreward-parameters-parity-with-rules)
  (config-driven Phase 3 - the prerequisite that lets a phase be *described*
  rather than coded)

**Motivation / context.** Celine's framing (2026-07-30, while fixing the choice
cue): the rules and conditions behind Phase 1, Phase 2a and Phase 3 should not be
separate implementations but **one framework, of which each phase is an
expression** - a phase being a selection of which blocks are active. Today that is
half true. Phases 1, 2a and 2b already are exactly that: three `rules.json`
profiles over one `WellRewardWithExcursionRule`, differing only in which
credential they demand (`well` vs `choice` vs `choice_via_stem`) and a few
numbers. Phase 3 is a **hand-written state machine** in `phase3_task.py` plus a
controller that hard-codes its own trial-start edge, and it cannot be expressed as
a rules profile at all.

The seams have been converging on their own, one ADR at a time, which is the
evidence that the unification is real rather than aesthetic: the reward *effect*
is now shared (ADR-0054), the choice-commit *predicate* is now shared (ADR-0055),
and both cue credentials now come from the same task-event vocabulary as the
reward (ADR-0061, ADR-0067). What is left unshared is the **wiring** - which
predicate triggers which effect in which phase. The cost of leaving it is
duplication that drifts silently: `phase3_controller._process_frame` still derives
its own `HUB -> CENTRAL_STEM` edge with a private `_prev_zone` to stamp
`trial_started` in the data file, which is now *literally the same edge* as
`task_events.left_hub_via_stem`, computed twice.

**Sketch of approach.** Name the three layers that already exist implicitly and
make the third one data:

1. **Predicates** - `task_events.py`, already the shared vocabulary
   (`at_well`, `outbound_used_stem`, `left_hub_via_stem`, `choice_committed`,
   `loop_clean`, the run counters). Growing.
2. **Effects** - dispense reward (`RewardDispatcher`, ADR-0054), start/stop a tone
   (`CueGate` + `CUE_ON/OFF`), advance a trial, write a log record. Mostly shared.
3. **Bindings** - "when predicate P holds, do effect E, subject to gates G". This
   is the part that is code in Phase 3 and JSON in Phases 1/2a/2b. A phase becomes
   a named set of bindings; Phase 1 enables the well binding, Phase 2a adds the
   choice credential, Phase 3 adds the cue and trial-advance bindings.

Sequence matters more than the destination here. FW-0024 (config-driven Phase 3)
comes first, since a phase cannot be *described* until its parameters are data.
FW-0009 (Trigger/Dispenser) is the same seam approached from the rules side and
should be reconciled with this rather than done independently. The cheap first
step is **done** (2026-07-31): the `_prev_zone` duplication above is retired - the
`HUB -> CENTRAL_STEM` departure now lives once as the `task_events.departed_hub_via_stem`
edge (the rising edge of `left_hub_via_stem`, mirroring `well_arrived`), which the
Phase 3 controller consumes to stamp `trial_started` instead of re-deriving the
edge with a private `_prev_zone`.

**Evaluation / acceptance.** The shipped Phase 1/2a/2b profiles behave
identically (the existing `test_well_reward.py` / `test_task_events.py` suites
pass unchanged) and a Phase 3 session produces the same trial sequence, cue
onsets, scores and data file as the hand-written controller - ideally checked by
replaying a recorded session through both and diffing the outputs. The win is
measured in what disappears: no predicate computed in two places, and a new phase
addable without a new controller.

**Effort / risk.** The revised CONTRIBUTING #6 splits this item cleanly, and the
two halves have opposite risk. Naming a shared concept - growing a predicate in
`task_events.py`, extracting an effect into a tested pure core - is **encouraged at
any caller count** (it gives a concept one clear home and *reduces* what a reader
holds in their head), so the predicate and effect layers are pulled-forward,
incremental work, done one small ADR/step at a time (as they have been). The
deferred half is the **bindings layer**: a generic, data-driven predicate->effect
engine / phase-config interpreter is an *indirection layer* - the exact
speculative-generality #6 says to defer until 2-3 real callers need it. A generic
rules engine that no one can read is worse than three readable controllers, so the
binding layer waits until a *fourth* phase or a second Phase 3 stage (FW-0008
correction trials) makes the pattern undeniable. The overall item stays Proposed
because only that binding engine is deferred; the incremental naming/extraction
steps (the `_prev_zone` retirement was the first) are ordinary work.

**Open questions.** The revised-#6 split gives a single test for each - "is this
naming a concept, or building an interpreter?" - which tips the answers toward
keeping code and only sharing vocabulary: (1) Phase 3's trial sequencing is
probably a state machine that should stay a named pure core (`phase3_task.py`) and
*consume* shared predicates, not be re-encoded as binding data (that would be the
interpreter). (2) The cue likely stays its own named effect - `CueGate`'s
fail-open/fail-safe onset behaviour (ADR-0045) is not a simple edge->impulse and
resists folding into the same table as reward. (3) One config file per phase vs one
table with a phase column is a property of the *deferred* binding layer, so it need
not be answered until that layer is warranted. The scoping question underneath all
of it: how much of this is real unification versus renaming the parts that are
already shared - and #6 answers that the renaming/naming part is worth doing on its
own merits, independent of the engine.

**ADR needed?** Yes - it would redefine how every phase is specified, and the
scoping decision (what stays code) is the substance of it.

### FW-0028: Scope the session summary to the Start/Stop window

- **Status:** Proposed
- **Date added:** 2026-07-31
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/session_summary.py`, `host/session_controller.py`
  (`_write_session_summary`), `host/phase3_stats.py` / `host/behavior_stats.py`
  (the stats cores the summary folds)
- **Related ADRs:** [ADR-0071](decisions/0071-session-behavioral-summary.md) (the
  end-of-session summary this refines), [ADR-0052](decisions/0052-phase-aware-behavior-readout-and-phase3-stats.md)
  / [ADR-0032](decisions/0032-live-behavior-readout.md) (the two stats cores),
  [ADR-0060](decisions/0060-session-button-owns-phase3-session.md) (Session Start/Stop
  vs Phase 3 arm), [ADR-0066](decisions/0066-rebind-phase3-output-on-session-start.md)
  (the file rebind at Start)

**Motivation / context.** The ADR-0071 summary is measured **"since Phase 3
arm"**, not "since Session Start": `published_state()` reflects the whole Phase 3
table since arm, and the locomotor accumulator resets on the Phase 3 arm edge. In
the normal arm-then-Start-then-Stop workflow that equals the session, but it
over-counts if the operator ran trials before pressing Start, or ran several
Start/Stop cycles on a single arm. The summary records its `scope` so a reader
isn't misled, but a summary that covered *exactly* the recording window would be
more faithful, especially for multi-block or paused sessions.

**Sketch of approach.** Two halves, matching the two data sources: (a) **cued
stats** - have `phase3_stats.compute` accept an optional `[t0, t_end]` wall-clock
window (from the manifest anchors) and count only trials whose `choice_time_iso`
(or `trial_start_iso`) falls inside it, so the cued group is Start/Stop-scoped;
(b) **locomotor stats** - reset the `BehaviorView._p3_stats` accumulator on
**Session Start** (a new reset seam driven by the Session panel) rather than on
Phase 3 arm, so its window is the recording. Keep the "since arm" behavior as a
fallback when no session window is available.

**Evaluation / acceptance.** With trials run before Start and after Stop, the
summary's completed/accuracy/compliance counts match only the in-window trials
(cross-checked against the CSV rows filtered by `t0`/`t_end`); the normal
workflow's numbers are unchanged; a paused/multi-block session sums correctly.

**Effort / risk.** Low-medium. Main risk is timestamp edge cases (a trial
straddling Start/Stop, missing stamps) and adding a Session->BehaviorView reset
seam without muddying the ADR-0052 phase-aware drive.

**Open questions.** Window a trial by choice time or by trial-start? How to treat
a trial straddling the boundary? Should the JSON carry both the windowed and the
since-arm totals for transparency?

**ADR needed?** Yes - it changes what window a session's reported behavior covers
(a small follow-up to ADR-0071).

### FW-0029: Real water timestamps + hours-since-water in the daily table

- **Status:** Done — implemented in
  [ADR-0101](decisions/0101-real-water-timestamps-hours-since-water.md)
  (2026-08-11). Deviations from the sketch below, all deliberate: the `water_on`/
  `water_off` columns stay **tolerant free text** (no hard Entry-sheet rejection —
  the real log has legitimate irregular entries), the time is derived
  best-effort, and `hours_since_water` is computed from the most recent parseable
  *prior* water-off (usually the previous evening) rather than the current row's
  own off-time. The historical messy cells are left for the operator (ADR-0097).
- **Date added:** 2026-08-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `os_code_t_maze_resources/records/animal/daily_log.csv` +
  `build_daily_log.py` (the `water_on` / `water_off` columns + Entry-sheet
  validation), `host/daily_log.py` (parse), `host/animal_state.py`
  (`last_water_on` / `last_water_off` / `hours_since_water`)
- **Related ADRs:** [ADR-0076](decisions/0076-daily-husbandry-table-source-of-truth.md)
  (the daily table), [ADR-0077](decisions/0077-pre-session-animal-state-in-bundle.md)
  (the in-bundle animal state that would consume real timestamps)

**Motivation / context.** The daily husbandry table records when water was turned
on/off as **free text** ("6pm", "5:30pm", "Till Monday evening"), carried over
verbatim from the paper log. ADR-0077 therefore stores `last_water_on` /
`last_water_off` as strings and leaves `hours_since_water` **null** - even though
time-since-water is a direct measure of the animal's motivational state for a
water-rewarded task, and would be a valuable per-session covariate. Making it a
real number requires the underlying data to be real timestamps first.

**Sketch of approach.** Give the daily table real datetime fields for water
on/off (Entry-sheet date+time validation, ISO in the CSV), keeping a free-text
"note" for the irregular cases ("till Monday evening" -> an explicit datetime or a
flag). `daily_log.py` parses them to datetimes; `animal_state.from_daily_row`
computes `hours_since_water` as (session start - last water off), and Session
Start can fall back to a typed value in the dialog. Preserve backward
compatibility: rows with the old free-text form still load (hours stays null).

**Evaluation / acceptance.** For rows with real timestamps, `hours_since_water`
computes and lands in `animal_state.json`; free-text legacy rows still load with a
null; the Entry sheet rejects an un-parseable time; a unit test covers both forms.

**Effort / risk.** Low-medium. Main tension is human data-entry friction (typing a
precise time vs "6pm") and the irregular "till Monday" cases - needs a tolerant
format plus a clear convention, not a hard schema that the lab fights.

**Open questions.** One combined datetime or a date + time-of-day? How to encode
the "kept on over a weekend" case? Should the rig also stamp its own "water off at
session start" event to cross-check the table?

**ADR needed?** Yes - it changes the daily-table schema and how a motivational
covariate is derived (a small follow-up to ADR-0076/0077).

### FW-0030: Weekend ad-libitum water accounting in the daily table + dashboard

- **Status:** Done — implemented in [ADR-0100](decisions/0100-ad-lib-water-regime.md)
  (2026-08-11): a `water_regime` column (daily_log schema v1->v2) + dashboard
  interpretation + a Records Manager Regime control and "Mark ad-lib span"
  dialog. The chosen answers to the open questions below: a per-row
  `water_regime` value (not a span marker), the within-day on/off boundary reuses
  the existing `water_on`/`water_off` cells, and ad-lib days feed the % baseline
  trend but NOT the maintenance-water trace.
- **Date added:** 2026-08-09
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `os_code_t_maze_resources/records/animal/daily_log.csv` +
  `build_daily_log.py` (a way to mark ad-lib days), `host/tmaze/core/records/dashboard.py`
  (`water_ml_trend` / `not_logged_today` / `weight_status` interpretation),
  `host/tmaze/ui/records_manager.py` (dashboard rendering of ad-lib days)
- **Related ADRs:** [ADR-0087](decisions/0087-dashboard-trend-charts.md) (the
  water trace this qualifies), [ADR-0076](decisions/0076-daily-husbandry-table-source-of-truth.md)
  (the daily table), [ADR-0077](decisions/0077-pre-session-animal-state-in-bundle.md)
  (pre-session state)

**Motivation / context.** Water is available **ad libitum on weekends** (typically
Friday evening through Sunday afternoon) - the rats are off water restriction for
that span. The daily husbandry table and the dashboard don't model this. As a
result an ad-lib weekend day looks like either a "not logged / not weighed" alarm
(no restriction data to enter) or, once the optional water trace (ADR-0087) is on,
a spuriously large/absent water bar that distorts any read of the *maintenance*
water level (the amount that holds the animal at target during restriction). The
scientific point is that maintenance-level inference should be computed over
restriction days only; ad-lib days are a different regime.

**Sketch of approach.** Give the daily table an explicit way to mark a day (or a
span) as ad-lib / off-restriction (e.g. a `water_regime` column or a recognized
note flag), set once for the weekend rather than per row. Teach the dashboard to
treat ad-lib days distinctly: exclude them from the not-logged/not-weighed alarm
(they're expected blanks), and either omit them from the water-maintenance trace
or draw them in a visibly different style (so the eye doesn't read a weekend as a
restriction-day intake). Keep the % baseline trend showing them (weight is still
meaningful), just annotated as ad-lib.

**Evaluation / acceptance.** A marked Fri-evening->Sun weekend no longer raises a
not-logged alarm; the water trace either drops those days or renders them
distinctly; the % baseline line still plots them; a unit test covers the
ad-lib-day classification and its effect on the signals.

**Effort / risk.** Low-medium. Main tension is data-entry friction (marking a span
without a row per day) and picking a convention the lab will actually keep. Couples
to the water-entry clean-up and FW-0029 (real water timestamps).

**Open questions.** A per-row `water_regime` value or a span marker? Fixed
Fri-evening->Sun-afternoon default, or explicitly entered each weekend? Should
ad-lib days feed the maintenance-level estimate at all, or only the weight trend?

**ADR needed?** Yes - it changes the daily-table schema and how the dashboard
interprets welfare signals (a follow-up to ADR-0076/0087).

### FW-0031: Latching (toggle-on) note tags that span subsequent trials

- **Status:** Proposed
- **Date added:** 2026-08-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/records/note_tags.py` (a tag *kind*: point
  vs latching/interval, alongside the existing `counter` flag),
  `host/tmaze/core/session/session_notes.py` (represent an interval - an ON edge
  paired with an OFF edge, or an explicit span - not only point entries),
  `host/tmaze/ui/session_controller.py` (a toggle button that stays lit while
  active + stamps the ON/OFF edges; the running state must survive across trials),
  `host/tmaze/core/session/session_summary.py` (`_tag_tally` / notes rendering -
  summarize an interval tag as its span + the trial range it covered), optionally
  the Phase 3 per-trial data file (`phase3_log.py`) so downstream analysis can
  mark which trials fell under an active condition
- **Related ADRs:** [ADR-0074](decisions/0074-timestamped-note-entries.md)
  (timestamped note entries + the user-defined tag vocabulary this extends)

**Motivation / context.** Celine (2026-08-10): some interventions are a
**condition over a block of trials**, not a point-in-time event. The concrete
case is dissuading the animal from non-stem excursions: to do it she must **stand
by the rig for a block of trials and cannot be at the PC** to press a tag per
note, per trial. Two things follow. (1) The current tags (ADR-0074) are
point/one-press events (even a `counter` tag stores one stamped entry per press),
so marking "I was dissuading during these trials" means pressing once per trial -
which is exactly what standing at the rig prevents. (2) Even when she does *not*
actively dissuade on a given trial, **her standing beside the rig still influences
the animal's behavior**, so the whole span - not just the trials where she
intervened - is the scientifically relevant annotation. A tag that can be
**toggled ON and applies to all subsequent trials until toggled OFF** captures the
condition faithfully and hands-free.

**Sketch of approach.** Add a third tag *kind* to the vocabulary (today a tag is
`{name, counter}`): a **latching / interval** tag. Toggling it ON stamps an
interval-start entry (iso + monotonic + current Phase 3 trial index); toggling it
OFF stamps the matching end (or the session Stop closes any still-open interval).
`session_notes` gains a way to represent the interval (simplest: a paired
`tag_state` on/off on the existing timestamped entries, so an interval is
reconstructable from the ordered log and no schema-breaking span object is needed;
survives an unclean end because both edges are flushed like every other entry).
The Session-panel tag button for a latching tag becomes a **toggle** that stays
visibly lit while active, so the operator can flip it once from the PC and then
walk to the rig for the whole block. The summary renders an interval tag as its
duration and the **trial range it covered** (e.g. `dissuasion: trials 12-27,
4m10s`), and `_tag_tally` counts spans rather than presses. Optionally stamp an
"active conditions" set onto each Phase 3 trial row so the per-trial CSV can be
filtered by condition offline (the higher-value but larger half).

**Evaluation / acceptance.** Toggling a latching tag ON then OFF produces exactly
one reconstructable interval with correct start/end trial indices; a session
Stopped while a tag is still ON closes the interval at Stop (no dangling open
span); the summary shows the span + trial range; existing point/counter tags are
unchanged; pure-core tests cover the interval reconstruction and the summary
rendering (headless, like `test_note_tags` / `test_session_summary`). On the rig:
flip the toggle once, run a block hands-free at the rig, and confirm the whole
block is annotated.

**Effort / risk.** Medium. The pure-core pieces (tag kind, interval
reconstruction, summary rendering) are small and testable. Main risks: a dangling
ON interval if Stop/close doesn't close it (handle at `_stop_session`/`close`);
the UI toggle state drifting from the logged edges; and deciding whether the
per-trial CSV annotation is in scope (the larger, more valuable half) or deferred
to a follow-up. Keep it additive so existing tags and old logs still load.

**Open questions.** Represent an interval as paired on/off entries on the existing
timestamped log, or add an explicit span object (schema bump)? Should turning a
latching tag ON also allow free-text (why this block) on the ON edge? Should the
covered-trials range be computed from trial indices at the edges, or from
wall-clock against the trial timestamps? Is per-trial "active conditions" tagging
in the phase3 CSV part of this item or a separate one? Can multiple latching tags
be active at once (independent toggles)?

**ADR needed?** Yes - it adds a tag *kind* and an interval concept to the notes
model (a small follow-up to ADR-0074), and any per-trial condition column touches
the Phase 3 data file.

### FW-0032: Per-port (left/right) reward-volume calibration

- **Status:** Proposed
- **Date added:** 2026-08-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/tools/reward_calibrate.py`, `host/reward_calibration.csv`, `host/tmaze/core/reward/reward_volume.py` (lookup already per-port)
- **Related ADRs:** [ADR-0091](decisions/0091-reward-volume-curve-per-liquid.md) (measured per-liquid curves + the per-`(port, liquid)` data file this would fill), [ADR-0007](decisions/0007-reward-at-central-port.md) (v1 rewards only the central port)

**Motivation / context.** ADR-0091 characterizes only the **central** spout today
(v1 delivers reward there). The calibration file, lookup, and tool are already
per-port, but the left/right reward valves have no measured curve, so a future
task that dispenses at the choice arms would fall back to the central-water curve
(possibly wrong for a different valve/line). When left/right reward comes into
use, measure their curves too - per liquid.

**Sketch of approach.** Run `python -m tmaze.tools.reward_calibrate --port left`
and `--port right` (per liquid) exactly as for center; the tool already fires
`R<port><sol>,<ms>` at the requested port and upserts rows keyed by
`(port, liquid, pulse_ms)`. No code change is expected - just measured data - but
confirm the reward-solenoid index and the physical valve mapping per port first
(rig_config.h `CONFIRM` tags), and check the left/right lines prime/settle like
the center one.

**Evaluation / acceptance.** `host/reward_calibration.csv` has left + right rows
per liquid; `reward_volume_ul(dur_ms, port="left"|"right", liquid=...)` returns
the measured curve rather than the central fallback; a spot-check volume at a
couple of widths matches the syringe.

**Effort / risk.** Small (mostly bench time). Risk: the left/right valve/line may
behave differently enough (dead volume, priming) that the same N-pulses method
needs a larger N or an extra settle time.

**Open questions.** Do left/right ever dispense in the actual task, or stay
monitor-only? If they never dispense reward, this may not be needed at all.

**ADR needed?** No - it fills existing per-port structure with data; ADR-0091
already covers the method. Add one only if a per-port structural change is found
necessary.

### FW-0033: Structural cross-reference hardening for the coordinated records

- **Status:** Proposed
- **Date added:** 2026-08-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_registry.py`, `host/tmaze/core/records/{session_annotations,dashboard}.py`, `host/tmaze/ui/records_manager.py`
- **Related ADRs:** [ADR-0097](decisions/0097-records-integrity-guardrails.md) (the audit that surfaced these), [ADR-0075](decisions/0075-canonical-animal-identity.md) (loose id normalization), [ADR-0085](decisions/0085-records-manager-gui-reversible-surfaces.md) (annotations denormalization + deletions don't cross surfaces)

**Motivation / context.** The `#260810_RecordsIntegrity` audit (ADR-0097)
addressed the visible/active problems (non-real sessions, husbandry-gap and
water-column reporting, legacy/rig de-dup). Three *structural* cross-reference
weaknesses were found but deliberately left for later, being larger and lower
urgency (finding F of the audit):

- **No alias normalization at join time.** `session_registry.bundle_row` and the
  daily-table join match `(animal, date)` by exact stripped-string equality; only
  Session Start normalizes ids via `animals.normalize`. A bundle whose `animal`
  is a slug/alias (e.g. from the ADR-0075 unknown-id slug fallback) silently
  misses the `(animal, date)` daily-log join.
- **Denormalized annotation `animal`/`date`.** `session_annotations.csv` stores
  copies the Records Manager fills from the registry row (blank if the session
  isn't in a stale/never-regenerated registry); they could be derived from the
  `session_id` instead so they never disagree with the id.
- **Ghost annotations.** Per ADR-0085 deletions don't cross surfaces, so deleting
  a bundle leaves an annotation row with no live session; the GUI merges
  annotation-only rows back into the Sessions list, resurfacing ghosts.

**Sketch of approach.** Normalize `animal` through `animals.normalize` (falling
back to the raw id when unknown) at the registry join seam; derive annotation
`animal`/`date` from `session_id` (`_animal_date_from_id`) rather than the
registry copy; add a "ghost annotation" section to `records_check` (annotation
rows whose `session_id` is neither a live bundle nor ignored) so stale rows are
visible before deciding whether to prune them.

**Evaluation / acceptance.** A bundle with an alias animal id joins its daily-log
row; annotation `animal`/`date` always match the id; `records_check` lists ghost
annotation rows. No change to on-disk schemas (behaviour only), existing tests
still pass, new headless tests cover the normalization + ghost detection.

**Effort / risk.** Medium. Risk: normalizing at join time could change which
daily row a historical bundle matches; guard with tests and keep it a
fall-back-to-raw so an unknown id is never dropped.

**Open questions.** Should ghost annotations ever be auto-pruned, or only
reported (given ADR-0085's "never silently lose an edit")? Does deriving
annotation `animal`/`date` from the id break any session id that contains an
underscore in the animal part?

**ADR needed?** Yes for the join-time normalization (it changes a cross-reference
key's matching); the ghost-annotation report can fold under ADR-0097.

### FW-0034: Frozen (pinned) identity columns in the Daily table

- **Status:** Deferred
- **Date added:** 2026-08-13
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/records_manager.py` (Daily tab table)
- **Related ADRs:** [ADR-0103](decisions/0103-daily-table-weekly-cues.md) (the
  Daily-table weekly cues this would extend), [ADR-0102](decisions/0102-dashboard-weekly-structure-view.md)

**Motivation / context.** The Daily table now has 13 columns (identity + derived
Day/delta + husbandry + notes). On a narrow window the operator may scroll right
and lose sight of which `animal_id`/`date`/`day` a cell belongs to. Pinning those
identity columns so they stay visible while the rest scrolls horizontally would
keep the context anchored. Deferred during Phase 2 of the weekly-structure work
(the operator chose to skip it for now; the identity columns are placed leftmost
as a lighter mitigation).

**Sketch of approach.** Tkinter's `ttk.Treeview` has no native frozen columns, so
the usual pattern is two side-by-side Treeviews: a left one holding the frozen
identity columns and a right one with the remaining columns, sharing one vertical
scrollbar (a `yview` proxy that drives both), with selection mirrored between the
two, row tints applied to both halves, and the double-click-to-load handler
working from either. The `_DAILY_TREE_COLUMNS` spec already lists the columns in
order, so it can be split at a "freeze index". An alternative is a third-party
widget (e.g. `tksheet`), which supports frozen columns natively but adds a
dependency.

**Evaluation / acceptance.** Horizontal scroll keeps `animal_id`/`date`/`day`
visible; row selection, tints, missing-entry placeholders, and double-click-load
behave identically to the single-table version; vertical scroll stays in sync
across both halves.

**Effort / risk.** Medium; mostly fragile GUI glue (scroll/selection sync, tint
mirroring) that is easy to get subtly wrong and adds comprehension debt for a
modest benefit - the reason it was deferred rather than built.

**Open questions.** Is the added GUI complexity worth it versus just trimming
columns, or adopting a table widget with native freeze support?

**ADR needed?** No (UI-only); a short note in a follow-up ADR or an update
referencing ADR-0103 suffices if it is built.

### FW-0035: Alternation intervention block (step 1 toward an adversarial schedule)

- **Status:** Done — implemented as [ADR-0107](decisions/0107-phase3-alternation-intervention-stack.md)
  (`intervention_blocks` generator: `alternation.py` + `intervention_stack.py`,
  concurrent with the side-bias `debias_blocks`). One change from the sketch
  below: the detector is **cue-aware** (condition on repeat-cued trials), not the
  cue-independent switch rate first sketched — that resolves the "false positives
  on a real cue-user" open question. Exit is the relaxed in-block `alt_rate`
  (+ welfare cap), as preferred below.
- **Date added:** 2026-08-17
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/` (a new sibling to `debias.py`, e.g. `alternation.py`); wired through `trial_sequence.py` (`decide`/`record_outcome`, `sequence.generator` selector); `phase3_config.py` + `host/phase3.json` (config dataclass); `phase3_log.py` (per-trial `sched_state`/block columns); `host/tests/` (headless test mirroring `test_debias.py`)
- **Related ADRs:** [ADR-0086](decisions/0086-phase3-debias-blocks.md) (closed-loop side-bias correction via `debias_blocks` — this is the same idea aimed at a different habit), [ADR-0090](decisions/0090-debias-bias-normalized-by-errors.md) (error-count evidence gate, the pattern the switch-rate gate mirrors)

**Motivation / context.** Rats on the cued T-maze climb a ladder of "cheat"
strategies — side arms → side bias → alternation → [cue use] — and stall at
**alternation**, never stepping up to actually using the tone. The eventual fix
is an *adversarial* schedule that predicts the rat's next choice from its own
history and rewards the side it is predicted **not** to pick, so no history-based
habit wins and the (history-independent) cue becomes the only reliable way to
earn reward. The existing side-bias `debias_blocks` (ADR-0086) is that idea for
one habit (order-0: side bias). This item is the **next single rung**: an
intervention block that counters **alternation** (order-1: the switch habit),
built as a near-twin of `DebiasBlockController` so we can **beta-test the
intervention-block mechanism and its welfare tolerance on rats before building
the full adversarial predictor**. Success for this step is *not* "rats start
using the cue" (one block only closes one rung); it is "the block reliably
detects alternation, changes behaviour, and is welfare-tolerable."

**Sketch of approach.** A sibling pure-core controller (`AlternationBlockController`),
composed alongside — not merged into — the existing side-bias controller:

- *Detector (order-1 statistic).* Over a rolling window of the rat's **chosen**
  sides (cue-independent), compute the switch rate
  `p_switch = #switches / #transitions`. This is the maximum-likelihood estimate
  of P(switch | previous choice); the alternation strategy is the corner
  `p_switch → 1` (chance = 0.5, perseveration ≈ 0). Auto-trigger a block when a
  `min_transitions` evidence gate is met **and** `p_switch >= trigger_switch_rate`
  (≈ 0.8). A high threshold keeps a genuine cue-follower (whose switch rate
  inherits the schedule's ~0.5, bounded by `max_same_run`) from tripping it.
- *Intervention (adversarial placement).* Predict the alternator's next choice =
  **opposite of its last choice**, so place reward where it *won't* go: **forced
  correct side = the rat's last choice** (it must *repeat* to be rewarded). Unlike
  the fixed-side debias block, this target is **recomputed each trial** from the
  last scored choice (still fits the `decide()`/`record()` contract).
- *Exit.* Prefer **"switch rate returned to normal" (+ `max_block_len` welfare
  cap)** over "`exit_consecutive` correct in a row." Key finding: because a
  correct trial here *means* the rat repeated, and the next forced side is that
  same side, N-consecutive-correct is by construction N repeats on **one** side —
  so the naive exit *guarantees* the escape hatch is one-sided perseveration, and
  ~half the time on the rat's already-preferred side (reinforcing the very bias we
  fight). Decoupling exit from perseveration avoids this.
- *Guarding the bias slide via composition.* A cornered alternator's cheapest
  escape is to slide to win-stay/perseveration (a side bias). Rather than
  entangle two contingencies in one block, **run the existing `debias_blocks`
  side-bias controller concurrently** so it catches any resulting bias on the next
  window. This keeps each controller single-responsibility and independently
  testable, and doubles as the first test of the "stack the experts" composition
  that the full adversarial scheduler needs.

**Evaluation / acceptance.** Headless unit test mirroring `test_debias.py`
(synthetic alternator → block triggers, forces repeats, exits on normalized
switch rate or cap; balanced/cue-following stream → never triggers). Beta in
training sessions: log per-trial `p_switch`, block enter/exit reason, and where
the rat goes next (cue vs. new habit vs. disengage). Wins to look for: switch
rate drops inside/after blocks; blocks exit on the success criterion more than
the welfare cap; late-session drop-off stays bounded.

**Effort / risk.** Small-to-medium (a focused twin of an existing, tested core).
Risks: (a) **welfare** — an adversarial block pushes a committed alternator's
reward toward zero, not 50%, so the `max_block_len` cap + a manual-water floor
are load-bearing; (b) **false positives on a real cue-user** if the threshold is
set too low or the counterbalanced spine has a locally-alternating stretch;
(c) **closed-loop non-reproducibility** — like debias, the session is
reproducible only from (seed + realized choices + operator overrides), so the log
is the record of truth.

**Open questions.** Exit criterion — switch-rate-normalized (preferred) vs.
consecutive-correct vs. the self-contained two-phase "chain into a bias-guard
debias block" variant (considered, deferred in favour of concurrent composition).
Concurrency-vs-single-controller. Thresholds (`window`, `min_transitions`,
`trigger_switch_rate`, `max_block_len`). Whether to also make the detector
explicitly cue-independent (discount alternation that coincides with correct
cue-following).

**ADR needed?** Yes — when built, as a sibling/generalisation of ADR-0086
(record the switch-rate detector, the dynamic last-choice forced side, the
exit-criterion choice, and the concurrent-composition decision).

### FW-0036: Retire the `reward_incorrect` Phase 3 shaping aid (candidate for removal)

- **Status:** Proposed
- **Date added:** 2026-08-17
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/phase3.json` (`reward.reward_incorrect`), `host/tmaze/core/phase3/phase3_config.py` (`to_phase3_config`), `host/tmaze/core/phase3/phase3_task.py` (`Phase3Config.reward_incorrect` + the scoring/reward branch), `host/tmaze/core/phase3/phase3_stats.py` + the session summary (the reward-rate-hiding special case), any Phase 3 tab control
- **Related ADRs:** [ADR-0046](decisions/0046-host-owned-phase3.md) (host-owned Phase 3), [ADR-0070](decisions/0070-config-driven-phase3-parameters.md) (config-driven Phase 3 params), [ADR-0094](decisions/0094-trim-misleading-phase3-readouts.md) (added the reward-rate-hiding when this aid is on)

**Motivation / context.** `reward_incorrect` rewards every completed trial
regardless of correctness - an early-shaping aid to keep a not-yet-engaged rat
running the maze. It is **unused in practice** (the operator runs correct-choice-
gated reward), it pins the reward rate near 100% (so it needs a special case in
the stats/summary to avoid a misleading readout, ADR-0094), and it is
conceptually at odds with the intervention / adversarial-schedule work ([FW-0035](#fw-0035-alternation-intervention-block-step-1-toward-an-adversarial-schedule)),
whose whole mechanism is *withholding* reward from a habit-driven choice - with
this aid on, an intervention block has no teeth. It is one of several
experimental features added during development that the codebase will eventually
want pruned to limit comprehension debt (see `AGENTS.md`). Kept for now because it
is a plausible early-shaping tool for future cohorts, not obviously obsolete -
this entry just tracks the decision so it is not forgotten.

**Sketch of approach (if/when removed).** Drop `reward.reward_incorrect` from the
`phase3.json` default + `to_phase3_config`; remove the `reward_incorrect` field
and its scoring/reward branch in `phase3_task`; remove the reward-rate-hiding
special case in `phase3_stats` and the session summary (and any GUI toggle);
confirm nothing else keys on it. Record the reasoning in a new ADR, superseding
the `reward_incorrect`-specific part of ADR-0094.

**Evaluation / acceptance (criteria to actually remove).** Still unused after the
next 1-2 training cohorts and no early-shaping need arises for upcoming animals;
removal then validated by the Phase 3 tests passing and the stats/summary
remaining correct without the special case.

**Effort / risk.** Small-to-medium; low technical risk (isolated flag, not a hot
path). Main risk is losing a shaping tool a future animal might need - mitigated
by git history + the ADR.

**Open questions.** Any early-shaping scenario for the next animals that still
wants it? Should its removal be bundled into a broader "prune experimental
Phase 3 features" audit rather than done piecemeal?

**ADR needed?** Yes at removal time (record why; supersede the relevant part of
ADR-0094). None needed to merely keep tracking it here.

### FW-0037: Zone dwell + consummatory well time from tracking + licks

- **Status:** Proposed
- **Date added:** 2026-08-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/behavior_stats.py`,
  `host/tmaze/core/phase3/phase3_stats.py`,
  `host/tmaze/core/session/session_summary.py`; the tracker/maze-state pipeline
  (zone occupancy) + the center-well lick stream
- **Related ADRs:** [ADR-0108](decisions/0108-cue-zone-dwell-readout.md)
  (relative cue-zone dwell),
  [ADR-0052](decisions/0052-phase-aware-behavior-readout-and-phase3-stats.md)
  (Phase 3 stats),
  [ADR-0048](decisions/0048-host-session-orchestration-and-manifest.md)
  (host timeline)

**Motivation / context.** ADR-0108 surfaced a RELATIVE cue-zone dwell derived
from two host-clock actuation stamps (`choice_cue_on_iso` -> `choice_time_iso`),
explicitly NOT a true time-in-zone: it carries uncharacterized actuation latency
and only measures cue-on -> choice, not how long the animal actually sat in the
cue zone or at the reward well. The tracker already computes zone occupancy each
frame and the center well already logs lick edges, so a *geometry-grounded* dwell
(frames the body centroid spent inside a named zone) and a *consummatory* well
time (first-to-last lick within a reward visit) are both recoverable and would be
more directly interpretable than the actuation-stamp proxy.

**Sketch of approach.** In the maze-state pipeline / `behavior_stats`, accumulate
per-zone dwell from frame occupancy (enter/exit edges x frame dt) and expose
per-trial or aggregate zone-dwell measures; derive a consummatory well time from
the center-well lick timestamps bracketing each reward visit (reuse the top-up
lick stream the `WellDispenser` already sees). Surface aggregates through
`phase3_stats` -> the summary alongside the ADR-0108 relative dwell, clearly
labeled as tracking-derived (frame-rate limited) vs actuation-stamp-derived.

**Evaluation / acceptance.** For a recorded session, the tracking-derived cue-zone
dwell should track the ADR-0108 relative dwell in shape but differ in absolute
value; the well time should match hand-scored video for a few trials. Headless
tests over synthetic occupancy/lick sequences.

**Effort / risk.** Medium. Risk: frame-rate + tracking dropout bound the
resolution; zone definitions must be stable (config snapshot, ADR-0072). Keep the
core calibration/geometry-free where possible (occupancy in, dwell out).

**Open questions.** Per-trial vs session-aggregate first? Which zones matter
(cue zone, choice arms, well)? Reconcile with the excursion log
([ADR-0109](decisions/0109-phase3-excursion-event-log.md)) so dwell attaches to
excursions rather than a parallel accounting?

**ADR needed?** Yes (a new measure with a geometry/latency interpretation to
pin down; cross-link ADR-0108).

### FW-0038: Join the day's %baseline / water context into the session summary

- **Status:** Proposed
- **Date added:** 2026-08-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_summary.py`,
  `host/tmaze/core/records/daily_log.py` / `animal_state.py`; the session
  registry builder (`os_code_t_maze_resources` `build_session_training_log.py`)
- **Related ADRs:** [ADR-0071](decisions/0071-session-behavioral-summary.md)
  (the summary),
  [ADR-0076](decisions/0076-daily-husbandry-table-source-of-truth.md) (daily
  table source of truth),
  [ADR-0081](decisions/0081-session-registry-analysis-entry-point.md) (session
  registry), [ADR-0100](decisions/0100-ad-lib-water-regime.md) (water regime),
  [ADR-0104](decisions/0104-water-method-field.md) (water method)

**Motivation / context.** The behavioral summary reports what happened in the
task, but not the welfare context that frames it - the animal's weight as a
percent of baseline that day, whether it was on restriction vs ad-lib, and how the
day's water was delivered (timed access / measured bottle / task-earned). Those
live in the daily husbandry table (`daily_log.csv`, keyed by (animal, date)) and
are already read at Session Start to prefill `animal_state.json`. Joining them
into the summary (or the registry row) would let an analyst read task performance
against the day's water state without a manual cross-reference - e.g. "accuracy
dipped on the ad-lib day."

**Sketch of approach.** At Stop, read the already-loaded `animal_state` (or
re-read the day's `daily_log` row) and copy the relevant context fields
(`percent_baseline`, `water_regime`, `water_method`, weight/baseline) into an
additive `welfare_context` block in the summary JSON - a passthrough, no
recompute (ADR-0071). Alternatively (or additionally) join them in the registry
builder so the per-session view carries them. Keep the daily table the source of
truth; the summary only snapshots.

**Evaluation / acceptance.** A session summary for a known day shows the same
%baseline / regime / method as that day's `daily_log` row; an ad-lib day is
labeled as such. Headless test over a synthetic daily row + session.

**Effort / risk.** Small-to-medium. Risk: the daily row may be absent or edited
after the session - snapshot what was known at Stop and note it may lag a later
correction. Additive JSON only.

**Open questions.** Summary block, registry column, or both? Snapshot-at-Stop vs
join-at-read (the latter always reflects later corrections but couples the summary
to the resources repo)? Which fields are worth freezing?

**ADR needed?** Yes (records which fields are snapshotted vs joined, and the
snapshot-vs-live trade-off).

### FW-0039: Firmware/host git-SHA provenance stamp in the session data

- **Status:** Proposed
- **Date added:** 2026-08-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_log.py` (manifest),
  `host/tmaze/core/phase3/phase3_log.py` /
  `host/tmaze/core/phase3/excursion_log.py` (CSV headers); a small host
  version-probe helper
- **Related ADRs:** [ADR-0072](decisions/0072-per-session-config-snapshot.md)
  (config snapshot / reproducibility),
  [ADR-0048](decisions/0048-host-session-orchestration-and-manifest.md)
  (manifest)

**Motivation / context.** A session is reproducible in its *config* (ADR-0072
snapshots the JSON that shaped the run) but not in its *code version*: nothing in
the bundle records which host commit produced the data or which firmware build was
flashed. When behavior shifts after a code change, there is no in-bundle way to
attribute it. A git-SHA (host) + firmware build id, stamped into the manifest and
the data-file headers, would make each session self-describing.

**Sketch of approach.** Add a best-effort host version probe (`git rev-parse
HEAD` + dirty flag, or a packaged version when not a git checkout) and record it
in the manifest (`provenance` block) and in the `phase3_*` / `_excursions` CSV
header comments (which already carry session_id/animal/clock caveats). For
firmware, capture the build id the firmware reports on handshake (add a `VERSION`
echo if none exists - possibly a separate firmware change) into the same block.
Purely additive; a missing SHA (not a checkout) leaves the field blank.

**Evaluation / acceptance.** A fresh session's manifest + CSV headers carry the
current host SHA; a dirty tree is flagged; the firmware build id appears when the
firmware reports one. Headless test over the probe with a stubbed git output.

**Effort / risk.** Small on the host side (a subprocess probe, guarded); the
firmware `VERSION` echo is a separate, larger firmware/protocol change if it does
not already exist. Risk: don't let the probe block or throw on non-checkout
machines.

**Open questions.** Host SHA only first, deferring firmware build id until a
`VERSION` protocol message exists? Where canonically - manifest only, or also the
CSV headers (duplication vs self-containment)? Include the dirty-tree flag?

**ADR needed?** Yes (records the provenance schema + the best-effort/blank-on-
failure policy; cross-link ADR-0072).

### FW-0040: Latent-state (GLM-HMM) model of behavioural mode

- **Status:** Deferred
- **Date added:** 2026-08-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/analysis/` (a new `state_model.py` beside
  `choice_model.py`), `host/notebooks/animal_progress.ipynb`, a new
  `host/tests/test_analysis_state_model.py`; new dep (`ssm` or a small hand-rolled
  EM), analysis-only
- **Related ADRs:** [ADR-0112](decisions/0112-longitudinal-strategy-analysis.md)
  (the interpretable-first analysis this extends; its rule-based mode decomposition
  is the validation baseline)

**Motivation / context.** ADR-0112 ships an interpretable, *rule-based* mode
decomposition (thresholds + priority order) — great for explainability and as a
first pass, but the cut-points are hand-set and a trial belongs to exactly one mode.
The animals visibly *cycle* through modes, which is exactly what a latent-state
model captures principledly: a Generalized-Linear-Model Hidden Markov Model
(GLM-HMM, aka a "state-space" choice model) infers K hidden states, each with its
own choice policy (its own logistic weights on cue/history), plus the
trial-to-trial transition probabilities between states. It would give a
data-driven, probabilistic version of the same picture (per-trial state posteriors,
a state-occupancy timeline, dwell times), and the transition matrix is a natural
home for the deferred reward-pressure question (FW-0041).

**Sketch of approach.** Reuse the `choice_signals` design matrix (cue, prev choice,
win-stay/lose-shift, return-cue). Fit a K-state GLM-HMM per animal (start with the
Ashwood et al. 2022 formulation; `ssm` library or a compact EM/Baum-Welch over
logistic emissions). Select K by cross-validated held-out log-likelihood. Output
per-trial state posteriors, a MAP state timeline (overlay on the ADR-0112 mode
band), per-state weight vectors, and the transition matrix. Validate the states
against the rule-based labels (confusion/adjusted-Rand) so the interpretable layer
remains the sanity check. Fit on FREE trials first; optionally allow blocks to
influence transitions (ties to FW-0041).

**Evaluation / acceptance.** Held-out log-likelihood beats the single per-session
logit (ADR-0112) and a 1-state baseline; recovered states are stable across seeds
and correspond recognisably to the rule-based modes; runs headlessly on synthetic
data with known states (recovers them). Keep it optional/guarded like
`choice_model` so the base analysis has no new hard dep.

**Effort / risk.** Medium-large. Risks: label-switching/identifiability across
fits, choosing K, a heavier dependency, and over-interpreting states on
short/among-session-nonstationary data. Mitigate by anchoring to the interpretable
baseline and reporting uncertainty.

**Open questions.** Per-animal vs hierarchical (partial pooling across 600/601/602)?
Include an explicit engagement/disengaged state driven by the ADR-0109 excursion
signals once they exist? Pool sessions or model session as a covariate?

**ADR needed?** Yes (records the model choice, K-selection policy, and how it
relates to the rule-based decomposition).

### FW-0041: Reward-pressure / mode-transition characterization

- **Status:** Deferred
- **Date added:** 2026-08-18
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/analysis/intervention_response.py` (extend),
  a new `transition_model.py`, `host/notebooks/animal_progress.ipynb`, tests
- **Related ADRs:** [ADR-0112](decisions/0112-longitudinal-strategy-analysis.md)
  (peri-intervention transitions are descriptive there; this makes the driver
  explicit), [ADR-0107](decisions/0107-phase3-alternation-intervention-stack.md) /
  [ADR-0086](decisions/0086-phase3-debias-blocks.md) (the intervention blocks whose
  reward pressure is the candidate driver)

**Motivation / context.** The operator's observation is that mode switches are often
*instigated* by reward pressure — a stretch where the animal's current strategy
stops paying off (its side-bias/alternation runs against the schedule, or an
intervention block actively withholds reward for the current habit). ADR-0112
surfaces peri-intervention transitions descriptively (dominant mode pre vs post, for
auto blocks) but deliberately does NOT model what *drives* a transition. This item
is that lightweight causal-ish characterization: quantify how the recent
reward/error history and the block context predict a mode switch on the next window.

**Sketch of approach.** Define a per-window "reward-pressure" signal (e.g. rolling
reward-rate deficit vs the animal's own baseline, plus a count of
strategy-vs-schedule mismatches — how often the current dominant mode's predicted
choice would have been wrong). Then either (a) a transition-hazard / survival model
(probability of leaving the current mode as a function of accumulated pressure and
block onset), or (b) if FW-0040 lands, regress the GLM-HMM transition probabilities
on the pressure covariate. Also characterize the *free-trial* adverse alignment
(when counterbalancing alone punishes a bias) separately from the *coerced* block
pressure. Include the return-cue-congruency covariate (ADR-0112) as a candidate
short-timescale nudge.

**Evaluation / acceptance.** Pressure predicts transitions above chance on
held-out data; block onset adds predictive power beyond free-trial pressure;
results are robust to window size. Headless tests on synthetic sequences with a
built-in pressure->switch rule recover it.

**Effort / risk.** Medium. Risks: endogeneity (pressure and mode are mutually
determined), few transitions per animal (low power), and defining "pressure"
without baking in the conclusion. Mitigate with pre-registered signal definitions
and reporting effect sizes with uncertainty.

**Open questions.** Best pressure definition (reward deficit vs explicit
strategy-schedule mismatch vs both)? Hazard model vs HMM-transition regression?
Pool animals or per-animal?

**ADR needed?** Yes (records the pressure definition and the transition-model
choice).

### FW-0042: Live excursion-based engagement traces

- **Status:** Proposed
- **Date added:** 2026-08-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py` (publish excursion
  data on the snapshot), `host/tmaze/core/phase3/phase3_traces.py`,
  `host/tmaze/ui/phase3_traces_view.py`
- **Related ADRs:** [ADR-0114](decisions/0114-live-session-metric-traces.md)
  (the live trace panel), [ADR-0109](decisions/0109-phase3-excursion-event-log.md)
  (the excursion event log), [ADR-0050](decisions/0050-phase3-published-state-contract.md)
  (the published snapshot)

**Motivation / context.** The live "Metrics" trace panel (ADR-0114) derives its
engagement signal (rolling inter-trial interval) from the completed-trial table
only. But disengagement often shows first in *off-task* behaviour - the rat
making outbound trips that never commit up the stem, or fewer trips per minute -
which the excursion log already captures per event (ADR-0109). The offline
analysis (ADR-0112) plans the same excursion-based measures (trips/min,
non-stem fraction) but they're not computed live because the excursion rows are
written to CSV only, not published on the `Phase3StateSnapshot` the panel reads.

**Sketch of approach.** Publish the excursion events (or a rolling reduction of
them) on the cross-thread snapshot the same way the trial table is (ADR-0050) -
either a bounded tail of `ExcursionRow`s or pre-reduced counts - then add two
series to `phase3_traces.build_traces` (rolling `trips_per_min` from event
timestamps and `nonstem_frac` from `type`) and a subplot/toggle to the view.
Keep the reconciliation caveat from ADR-0109 (the controller's actuation-thread
`TaskEvents` is the authoritative per-event source, distinct from the behavior
panel's debounced view).

**Evaluation / acceptance.** Headless tests over a synthetic snapshot carrying
excursion data: trips/min tracks an injected trip cadence; non-stem fraction
rises when denied trips are injected; the series stay empty (not crashing) when
no excursion data is present. The subplot toggle hides cleanly.

**Effort / risk.** Small-to-medium. Main risk is snapshot bloat / churn if the
full excursion list is published every poll - prefer a bounded tail or a
pre-reduced rolling summary so the publish stays cheap.

**Open questions.** Publish raw events vs. a pre-reduced rolling summary? Window
by trials or by wall-clock minutes for trips/min? Share the subplot with the ITI
engagement trace or give it its own?

**ADR needed?** Yes (records the snapshot-publishing choice and the trace
definitions), likely folded into a follow-up to ADR-0114.

### FW-0043: Automatic probe-block triggers

- **Status:** Done — the automatic trigger shipped as a CORRECT-CHOICE-in-WINDOW
  rule (see [ADR-0134](decisions/0134-probe-correct-choice-trigger.md)): after
  piloting, the operator wanted probes to start when the animal demonstrates it
  knows the map inside a chosen phase, so `ProbeBlockController.on_scored` fires on
  the first correct choice inside a config `sequence.probe_blocks.windows` range
  (evaluated at scoring, since it needs the outcome). The other flavours this entry
  originally sketched (fixed spine-boundary position, elapsed wall-clock, cumulative
  reward volume) were NOT built - the behavioural trigger addressed the need
  directly; re-open a fresh backlog entry if a time/volume trigger is later wanted.
- **Date added:** 2026-08-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/probe_blocks.py` (a trigger
  evaluator on `ProbeBlockController`), `host/tmaze/core/phase3/phase3_config.py`
  (`sequence.probe_blocks` trigger parameters), `host/tmaze/core/phase3/phase3_task.py`
  (feed the evaluator the per-trial context it needs), `host/tmaze/ui/phase3_controller.py`
- **Related ADRs:** [ADR-0134](decisions/0134-probe-correct-choice-trigger.md)
  (the correct-choice window trigger that resolved this),
  [ADR-0115](decisions/0115-phase3-unrewarded-probe-blocks.md)
  (probe blocks - originally manual only), [ADR-0114](decisions/0114-live-session-metric-traces.md)
  (the disengagement signal a time/volume trigger would key off),
  [ADR-0110](decisions/0110-per-trial-reward-magnitude.md) (per-trial reward
  magnitude, the source for a cumulative-volume trigger)

**Motivation / context.** Probe blocks shipped MANUAL-only on purpose (ADR-0115,
decision 5): the operator presses "Start probe block" so they can pilot WHERE in
a session a probe is worth spending. The original request (from the paper's
design, Drieu et al. 2025) was to run probes near disengagement onset - "a couple
of blocks in from the start" and again "around the one-hour mark or 6-8 ml
consumed". Once piloting settles good placements, those should be automatable so a
session doesn't depend on the operator watching the clock.

**Sketch of approach.** Add an optional trigger evaluator to
`ProbeBlockController` (kept separate from the manual `force_block` latch so the
button always works). Candidate triggers, config-driven under
`sequence.probe_blocks`: (a) **fixed position** - fire at spine block boundary K
(e.g. after 2 counterbalanced blocks); (b) **elapsed wall-clock** - fire once past
T minutes into the session; (c) **cumulative reward volume** - fire once dispensed
volume crosses V ml (sum the per-trial magnitudes, ADR-0110). Each trigger is
one-shot (arms the pending latch once, then disarms) with a minimum spacing so two
triggers can't stack. The controller already gates the actual START on a
counterbalanced boundary with no intervention active, so a trigger only needs to
set `pending` - the existing `decide()` placement rules are reused unchanged.
Feed the evaluator the session clock / cumulative volume from `phase3_task` (which
already sees each scored trial).

**Evaluation / acceptance.** Headless tests: a position trigger fires exactly once
at the configured boundary; a time trigger fires on the first trial past the
threshold and not again; a volume trigger sums per-trial magnitudes and fires at
the crossing; a manual `force_block` still works alongside an armed auto-trigger;
minimum-spacing suppresses a second auto-probe too soon after the first. Placement
determinism note from ADR-0115 still holds for position triggers (seed-derivable)
but NOT for time/volume triggers (depend on the animal's pace) - assert the CSV
records the realized placement either way.

**Effort / risk.** Small-to-medium (the placement/insert machinery already
exists; this is a trigger layer on top). Main risk is a poorly chosen threshold
wasting probe trials on an already-disengaged animal - which is exactly why manual
piloting comes first.

**Open questions.** Which trigger(s) are actually useful once piloting is done -
position, time, volume, or a disengagement-signal trigger keyed off the live
rolling ITI (ADR-0114)? Should an auto-trigger be suppressed if the animal is
already clearly disengaged (probe would be uninformative)? How many probes per
session is too many (they cost unrewarded trials)?

**ADR needed?** Yes - a follow-up to ADR-0115 recording the trigger semantics and
the chosen thresholds/defaults.

### FW-0045: In-FOV event-LED visual fiducial (sensor/solenoid) for video<->serial alignment

- **Status:** Done — Phase 1 landed across design-doc Slices 0–4 (offline
  `tmaze.tools.sync_fit` + `tmaze.core.sync` + `tmaze.vision.led_detector`; ROI
  auto-calibration ADR-0153; bundle-contract registration ADR-0154, which closed
  `#260720_DataVideoSync`). Phase 2 (camera-visible cue LEDs) is tracked separately
  as FW-0056. The sketch below is kept for the design rationale.
- **Date added:** 2026-08-26
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/vision/` (a detector), `host/tmaze/ui/camera_view.py`
  (sidecar columns), the rig's LED wiring, and offline alignment tools
  (`host/tmaze/tools/maze_state_validate.py`)
- **Related ADRs / work:** [ADR-0124](decisions/0124-self-anchoring-session-bundle.md)
  (software self-anchoring; this is the middle rung between it and the hardware
  fiducial), FW-0018 (hardware `SYNC` TTL + LED barcode), FW-0056 (cue LEDs on
  spare optocoupler channels), FW-0017 (cue-onset latency from firmware echoes)
- **Design doc (2026-09-02):** this entry is now **Phase 1** of
  [`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md)
  (§3), which supersedes the sketch below where they differ. Key refinements
  agreed there: (1) the video clock to fit is the sidecar's `cam_timestamp`
  (Basler hardware ticks, written every frame), bridged to the host via
  `host_unix_s`, not the host clock itself; (2) LED positions are NOT hard-coded
  pixel ROIs but derived each session by **constellation registration** - the
  board is flat and the camera fixed, so the LED pattern moves as one rigid
  shape; a max-minus-median image over the first minutes yields the blinking
  blobs, which are matched (Procrustes/RANSAC similarity, homography if tilted)
  to a stored board-frame constellation in a new `host/led_map.json` (snapshotted
  into `config/` like `zones.json`), with the Arduino-driven LEDs and the
  always-lit power LED as time-labelled anchors that break the four-identical-
  channels-per-module ambiguity; (3) LED->event bindings and polarities are
  learned once by cross-correlating blob traces against serial event trains in a
  no-rat mapping session (`tmaze_test`), then verified passively every session
  with a per-LED verdict `matched / silent / displaced` (no manual beam
  triggering); (4) the fit is a robust straight line per MODE segment (firmware
  clock resets on MODE, ADR-0064) with residuals reported as the measured
  camera+serial offset - the number that answers `#260720_DataVideoSync`;
  (5) outputs land in the bundle as a new `sync/` stream
  (`sync/led_events_<id>.csv`, `sync/clock_fit_<id>.json`, manifest
  `fiducial.method: led-fit`), written by a rig-repo runnable
  `tmaze.tools.sync_fit` (modelled on `maze_state_validate.py`) over a pure core
  `tmaze/core/sync/` + `tmaze/vision/led_detector.py`; the analysis repo only
  READS `clock_fit`. Offline first; a live preflight in `camera_view` is a
  follow-on (no generic per-frame detector hook exists - ADR-0040 pattern).
  Retroreflective markers were considered and rejected: the LEDs are
  self-illuminating landmarks in a dark room.
- **Feasibility measured (2026-09-04, design doc §3.7; exploratory runnable
  `tmaze.tools.led_sync_prototype`).** On one real H.264 (CRF 18) session
  (`600_20260903_134552`, 39 min): 11 board LEDs read cleanly (contrast 90-185
  grey levels vs a ~25 noise floor); every one was bound to its serial event from
  the rat's own session (reward `SOL`, beams S2-S5, lick detector) by matching
  lit/dark spans at both ends; the `cam_timestamp <-> firmware_ms` fit on 3,500
  pairs has residual MAD **9.5 ms** (p5-p95 within one 40 ms frame), flat over
  the session. Numbers the production tool must reproduce and that answer
  `#260720_DataVideoSync` today: the host-clock join (`host_unix_s` vs the
  serial line's wall stamp) carries a **+59 ms systematic bias** (frame stamped
  ~1.5 frames after the serial line; MAD 10 ms) and the camera and Arduino
  clocks differ by **27 ppm (~97 ms/hour)**, so the fit needs the rate term.
  `cam_timestamp` ticks at 1.0000 GHz. Refinements adopted for the build:
  interval (both-ends) matching with a >= 60 ms visible-span floor,
  the sensors' measured active states (`S<i>=0`, `L<i>=0`; FW-0058), local-maximum blob detection
  (channel LEDs sit ~8-12 px apart and bloom), min-max hysteresis levels (a 1 %
  duty reward LED defeats percentiles), and one fit offset per edge polarity
  (LED turn-off registers one frame later than turn-on). **Open rig checks:**
  beams S0/S1 (ENTRY/EXIT) showed *no* visible blinking LED in the board crop -
  hidden by wiring or facing away - so they need to be located (or accepted as
  camera-invisible) before the LED map is finalised.

**Motivation / context.** The rig has LEDs in the camera's field of view that
flash on body-sensor and solenoid activations - i.e. the video ALREADY contains
visible markers that correspond one-to-one to serial events (`S,...` sensor
edges, `SOL,...`/`REWARD,...` at the central port). Detecting those flashes in
the recorded frames and time-stamping them against the same events in the serial
log would give a *direct* video<->serial alignment (and thus video<->firmware-ms)
WITHOUT the Open Ephys hardware that FW-0018 needs - a practical middle path
between ADR-0124's software self-anchoring (host-clock, ~ms + serial latency) and
FW-0018's acquisition-grade hardware fiducial. It also cross-checks the host-clock
alignment: the LED flash frame vs the serial event's host-wall stamp measures the
camera's exposure->grab offset and the serial path latency empirically.

**Sketch of approach.** Add a small vision detector that watches a
configured in-FOV region (or auto-locates the LEDs from the empty-rig
background) for on/off transitions per frame; write the detected LED state (or a
per-LED on/off) as new sidecar column(s) alongside `cam_block_id`/`host_unix_s`.
Offline, match LED-on frames to the corresponding `S`/`SOL`/`REWARD` serial
events (nearest in host wall time, then refine) to fit `cam_block_id -> firmware_ms`
per mode-segment. Keep it self-contained: no change to the firmware or the task
FSM; the LEDs are already wired to the sensor/solenoid lines.

**Evaluation / acceptance.** On a recorded session, LED-on frames align to the
matching serial events within one frame period after the fit; the residual
(flash frame time - serial host-wall time) is reported as the measured
camera+serial offset/jitter. Regression: sessions without the LEDs (or with the
detector off) behave exactly as today.

**Effort / risk.** Medium: a new vision detector + sidecar columns + an offline
matcher, plus deciding LED placement/colour so flashes are unambiguous and don't
confuse the rat tracker. Low urgency but high payoff for behavior<->video
alignment before neural recording lands. **Owner note:** the user asked to keep
this as a separate task for a dedicated agent - do not fold it into the ADR-0124
software groundwork.

**Open questions.** One LED per event class or a small bank encoding which
sensor/port fired? Fixed ROI vs background-difference auto-location? How to keep
the flash out of the tracker's way (colour channel, brightness, placement)?

**ADR needed?** Yes - when built (detector + sidecar schema + alignment method).

### FW-0046: Live-core Metrics-tab fixes (engagement definition + others)

- **Status:** Deferred
- **Date added:** 2026-08-26
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/phase3_traces.py`,
  `host/tmaze/core/phase3/phase3_stats.py`, and the Metrics-tab views
  (`host/tmaze/ui/phase3_traces_view.py` and siblings)
- **Related ADRs / work:** [ADR-0114](decisions/0114-live-session-metric-traces.md)
  (live traces; defines the dead-time ITI), [ADR-0132](decisions/0132-offline-baseline-out-of-block.md)
  (offline/GUI baseline reconciliation - this is its deferred companion),
  FW-0042 (live excursion-based engagement)

**Motivation / context.** Reconciling the offline analysis against the live GUI
(ADR-0132) surfaced live-core metric issues the operator wants handled together
as one dedicated task, rather than piecemeal. The clearest is the ENGAGEMENT
definition: the Metrics tab uses the DEAD-TIME inter-trial interval
`trial_start[N] - trial_end[N-1]` (time not spent initiating the next trial;
ADR-0114), while the offline layer uses the START-TO-START gap
`trial_start[N] - trial_start[N-1]`. The offline start-to-start gap is the
intended engagement signal (it captures the whole between-choice interval,
including the return/consummatory leg), so the live and offline disengagement
lines are not measuring the same thing and the fixed 45 s threshold means
different things on each. The operator has flagged additional Metrics-tab metric
problems to review in the same pass.

**Sketch of approach.** Audit the live Metrics-tab metric definitions against the
offline `tmaze.analysis` twins and the scientific intent; change the live
engagement ITI to the start-to-start gap (or make the definition explicit and
consistent across live + offline), re-derive the disengaged threshold for the
chosen definition, and fix the other flagged metric issues. Keep live and offline
in step so a future divergence is caught by the round-trip symmetry the analysis
layer already relies on.

**Evaluation / acceptance.** Updated `test_phase3_traces` ITI cases; the live
disengagement line and the offline engagement proxy agree in definition on the
same recorded session; the other flagged metrics validated case by case.

**Effort / risk.** Medium: touches the live core (used on the bench during
sessions), so changes need care and a matching test update; low scientific risk
once the definition is pinned in an ADR.

**Open questions.** Exactly which additional Metrics-tab metrics the operator wants
changed (to be enumerated when the task is picked up); whether to wait for the
excursion-based engagement (FW-0042) rather than refine the gap proxy.

**ADR needed?** Yes - a live-core metrics ADR when built (it changes an on-bench
readout definition and would refine/relate to ADR-0114).

### FW-0047: Schedule-aware side-bias score inside intervention blocks

- **Status:** Proposed
- **Date added:** 2026-08-28
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/debias.py` (the bias signal),
  `host/tmaze/core/phase3/intervention_stack.py` (fan-out / composition),
  `host/tests/`
- **Related ADRs:** [ADR-0136](decisions/0136-freeze-side-bias-during-dealternation.md)
  (the freeze stopgap this would replace),
  [ADR-0090](decisions/0090-debias-bias-normalized-by-errors.md) (the current
  directional-error bias), [ADR-0129](decisions/0129-phase3-de-alternation-two-sided-exit.md)
  (why the de-alternation block's cued side is non-counterbalanced)

**Motivation / context.** The side-bias score is a signed *directional-error*
bias (left-pull `(cued RIGHT, chose LEFT)` vs right-pull `(cued LEFT, chose
RIGHT)`, normalised by the error count; ADR-0090). It is only valid when the cued
side is drawn from the COUNTERBALANCED spine. Inside a de-alternation block the
cued side is forced from the animal's own choices (last choice / bridge arm,
ADR-0129) and can repeat on one arm, so an UNBIASED alternator's ~50% errors all
land on the same pull and read as a growing bias - which fired a debias block
right after the de-alt block and cascaded on the bench (ADR-0136). ADR-0136 is a
stopgap: it FREEZES the side-bias detector during a de-alternation block, so no
bias evidence is gathered there at all. A real bias that develops during a long
block is therefore invisible until the block exits. A schedule-aware score would
let those in-block trials contribute correctly instead of being discarded.

**Sketch of approach.** Make the bias signal condition on the trial's SCHEDULE
context, not just `(cued, chosen)`. Options to evaluate: (a) weight or normalise
each error by how "available" each pull was given the forced cued side over the
window (e.g. condition the directional-error rate on the cued side, so a run of
one-sided cues can't manufacture a one-sided pull count); (b) measure bias from
the CHOICE stream corrected for the forced schedule (the balanced-spine
expectation), so alternation reads as ~0 bias even under one-sided forcing;
(c) keep the current score for out-of-block trials but add a separate, in-block
estimator the stack can consult. Whichever is chosen, replace the ADR-0136 freeze
in `InterventionStackController.record` so the side-bias detector can safely see
in-block trials again.

**Evaluation / acceptance.** Headless tests: a pure alternator inside a
de-alternation block yields ~0 bias (no spurious trigger / no cascade), while a
genuinely biased animal inside a block is still detected. Re-run
`test_intervention_stack` / `test_debias` / `test_alternation`; add a simulated
alternator-in-block case. Bench check: the 8/27-style cascade does not recur and a
real bias is still corrected.

**Effort / risk.** Medium: it changes a core scientific signal used on the bench,
so it needs careful design and a matching test update; the main risk is a score
that over- or under-corrects at the block boundary.

**Open questions.** Which formulation (a/b/c above) best matches the intended
"is the animal side-biased?" semantics; whether the in-block score should also
feed triggering (it currently can't, since only one child owns the active block);
whether to unify with the alternation detector's cue-aware conditioning.

**ADR needed?** Yes - it would supersede ADR-0136 and refine ADR-0090.

### FW-0048: Carve the analysis layer into its own repo

- **Status:** Done — executed 2026-08-30 (see [ADR-0146](decisions/0146-split-analysis-into-separate-repo.md)).
  The layer now lives in the separate `drieu_lab_analysis` repo
  (`git@github.com:ravipjk/drieu_lab_analysis.git`, package `tmaze_analysis`);
  the rig keeps the writer-side contract (`core/phase3/bundle_format.py`) + the
  golden-fixture generator. Original context kept below for the record.
- **Status (original):** Deferred
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/analysis/` (the whole package + its
  `host/tests/test_analysis_*.py`), `host/notebooks/` (analysis notebooks),
  `pyproject.toml` / `host/requirements.txt` (packaging + deps), `PROGRAMS.md`
- **Related ADRs:** [ADR-0142](decisions/0142-analysis-core-decoupling-data-contract.md)
  (the decoupling this builds on), [ADR-0112](decisions/0112-longitudinal-strategy-analysis.md)
  (the analysis layer), [ADR-0083](decisions/0083-host-tools-become-tmaze-package.md)
  (package layout)

**Motivation / context.** The analysis code grows on a different cadence and risk
profile from the stabilizing rig/task code, and leans on heavy
`pandas`/`numpy`/`statsmodels`/`matplotlib` deps the lean rig env doesn't need.
ADR-0142 already severed the code coupling: `tmaze.analysis` imports nothing from
`tmaze.core`/`tmaze.paths`, and the bundle is self-describing (`config/format.json`
+ version guards). The only remaining coupling is the on-disk bundle FORMAT, which
is now explicit and versioned - so an independent repo is a mechanical move, not a
redesign.

**Sketch of approach.** Pre-decided direction (see ADR-0142 Consequences): rename
the import root to a top-level package `tmaze_analysis` (mechanical
`from tmaze.analysis.X` -> `from tmaze_analysis.X` sweep across modules, tests,
notebooks); a FRESH copy into the new repo (no `git filter-repo`/history
preservation required); the human creates/authorizes the remote (a future agent
only prepares the local repo). At the split: delete the temporary
`test_analysis_phase3_format.TestCoreParity` (the new repo can't import
`tmaze.core`; the `format_version`/`proto`/`zones.version` guards become the sole
contract), move the analysis notebooks + their `PROGRAMS.md` rows and the heavy
analysis deps into the new repo, and exclude `tmaze.analysis` from this repo's
`pyproject.toml` package discovery.

**Environment / installation split (revisit at the split).** Today everything lives
in one env: `tmaze.analysis` installs with the rig via `pip install -e .` from the
repo root, and its deps sit in `host/requirements.txt` (the always-on `pandas` /
`statsmodels`, plus the OPTIONAL, import-guarded `pyarrow` / `pynwb` for the
docs/decisions/0143 exporters, currently listed commented-out). At the split:

- **New analysis repo owns its own deps.** Move the analysis-only deps out of
  `host/requirements.txt` into the new repo's `pyproject.toml` / requirements:
  `pandas`, `numpy`, `statsmodels` (+ Jupyter for the notebooks), with `pyarrow`
  and `pynwb` as OPTIONAL extras (e.g. an `[export]`/`[interchange]` extra) so the
  two-tier exporters (`export_parquet` / `export_nwb`) install on demand, not by
  default. `host/requirements.txt` then slims to the live-rig deps only.
- **Two separate conda envs.** `drieu_t_maze` = rig only (no pandas/pyarrow/pynwb);
  a separate analysis env (Python 3.13, matching the rig at the time of writing)
  does `pip install -e .` IN THE NEW REPO + the export extras. The analysis env no
  longer needs the rig package installed at all.
- **Launch paths + doc references move.** If the import root becomes
  `tmaze_analysis`, update the exporter/notebook run commands (currently
  `python -m tmaze.analysis.export_parquet` / `export_nwb`) and repoint the
  `PROGRAMS.md` rows, the ADR-0143/0144 command references, and
  `docs/design/data-format-review.md` at the new home (the ADRs/design doc stay
  here as the decision record; they just link out).
- **Move the exporter test + fixtures.** `host/tests/test_analysis_exporters.py`
  and the shared `bundle_data_dictionary.py` travel with the analysis repo; the
  skip-if-missing guards keep them green whether or not the export extras are
  installed. A golden fixture bundle (FW-0050) is what lets those tests + the
  readers run without importing `tmaze.core`.
- **Cross-repo format handshake.** ADR-0144's units/dtype enrichment touches
  `bundle_format.py`, which stays in the RIG repo; a `format_version` bump then
  becomes a two-repo step (rig bumps what it writes, analysis bumps what it
  accepts). The version guards make a mismatch fail loudly, so this is safe but
  must be coordinated.

**Evaluation / acceptance.** The analysis repo installs + tests standalone
(`pip install -e . && pytest`) with no `tmaze` (rig) dependency; the rig repo's
tests still pass and `grep tmaze.analysis` in rig `core/io/ui/tools` stays empty;
the notebooks run against real bundles resolved via `TMAZE_RECORDINGS_DIR`.

**Effort / risk.** Medium (mostly mechanical). Main risk is silent format drift
once the parity test is gone - mitigated by the bundle version guards and by
bumping `format_version`/`proto` on any rig-side format change.

**Open questions.** Repo host (GitHub org vs. Cursor-hosted); whether to publish
the analysis package to an internal index or keep it editable-install only.

**ADR needed?** Yes - a short ADR in the NEW repo establishing it, plus a note in
this repo's ADR log that analysis moved out.

### FW-0049: Relative stream paths in the session manifest

- **Status:** Done (2026-12-06, [ADR-0249](decisions/0249-bundle-relative-stream-paths.md),
  WP-3C1): manifest schema 6 stores bundle-relative paths and lists the camera
  stats / DLC head / background files. Original entry kept below.
- **Status (original):** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/core/session/session_log.py` (the `streams`
  map), `host/tmaze/ui/session_controller.py` (writer), the analysis readers that
  resolve stream paths
- **Related ADRs:** [ADR-0048](decisions/0048-session-orchestration-and-manifest.md)
  (manifest as correlation index), [ADR-0113](decisions/0113-multi-location-recordings.md)
  (archive roots), [ADR-0142](decisions/0142-analysis-core-decoupling-data-contract.md)
  (bundle-as-contract), [ADR-0143](decisions/0143-two-tier-data-model-offline-interchange.md)

**Motivation / context.** The manifest `session_<id>.json` records every stream
with an ABSOLUTE Windows path (e.g.
`C:\Users\Celine\...\phase3_recordings\<id>\task\phase3_<id>.csv`). When a bundle
is moved to an archive drive (ADR-0113) or copied to another machine, those
absolute paths no longer resolve. Analysis works around this today by reconstructing
paths from the bundle directory + known filenames rather than trusting the manifest
`streams` map, so the map is effectively decorative for a moved bundle.

**Sketch of approach.** Store each stream path RELATIVE to the bundle root (e.g.
`task/phase3_<id>.csv`) alongside (or instead of) the absolute path; a reader joins
it to the bundle directory it actually found. Keep back-compat: prefer the relative
path when present, fall back to the absolute path, and (as today) fall back to
filename reconstruction. Bump the manifest `schema_version` if the shape changes.
Small change, but it touches the live write path, so it is out of scope for the
data-format review task.

**Evaluation / acceptance.** A bundle copied to a new drive resolves every stream
from the manifest alone; old bundles with absolute-only paths still load.

**Effort / risk.** Low. Risk: a reader that trusted absolute paths; mitigated by
the prefer-relative-then-absolute fallback.

**ADR needed?** Minor - can ride under ADR-0143/0048; note the `schema_version`
bump in the commit.

### FW-0050: Golden fixture bundle + schema-migration tooling

- **Status:** Partly done (2026-08-30, [ADR-0146](decisions/0146-split-analysis-into-separate-repo.md)).
  The GOLDEN FIXTURE half shipped with the split: `tools/make_golden_bundle.py`
  regenerates a committed `host/tests/fixtures/` bundle from the real writer, this
  repo's `test_golden_bundle` diffs it, and the analysis repo round-trips it. The
  SCHEMA-MIGRATION tooling half (a `format_version` upgrade path / migration
  helpers) is still open. Original context kept below.
- **Status (original):** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tests/` (a small checked-in reference bundle),
  `host/tmaze/analysis/` (readers + the ADR-0143 exporters)
- **Related ADRs:** [ADR-0142](decisions/0142-analysis-core-decoupling-data-contract.md)
  (version guards), [ADR-0143](decisions/0143-two-tier-data-model-offline-interchange.md)
  (exporters), [ADR-0144](decisions/0144-enrich-bundle-data-dictionary.md)
  (data dictionary), [ADR-0112](decisions/0112-longitudinal-strategy-analysis.md)

**Motivation / context.** There is no checked-in reference ("golden") bundle; the
disk-based tests build synthetic temp bundles inline. Once analysis is a separate
repo (FW-0048), it can no longer render CSVs via `Phase3Log.render_csv()` to
fabricate fixtures, and the only thing pinning the contract will be the bundle
FORMAT. A tiny, real (or realistically-rendered) golden bundle - one short session
with a handful of trials, an excursions file, a few sidecar rows, notes, and a
`config/format.json` - would let both repos test the reader/exporter contract, and
would give schema-migration work something concrete to migrate.

**Sketch of approach.** Commit a minimal bundle under `host/tests/fixtures/`
(small enough to version: no real `.mp4`; a truncated sidecar). Add tests that load
it via `bundle_reader` and round-trip it through the ADR-0143 exporters. Pair it
with a small migration helper that upgrades an older bundle to the current
`format_version` (or asserts the version guards behave), so a future format bump
(e.g. ADR-0144's v1->v2) has a tested upgrade path.

**Evaluation / acceptance.** The analysis repo's tests pass against the golden
bundle with no `tmaze.core` import; a deliberately-old fixture exercises the
legacy-inference path (missing `format.json`).

**Effort / risk.** Low-medium. Risk: fixture drift as the format evolves;
mitigated by regenerating it from the writer in the rig repo and version-stamping
it.

**ADR needed?** No - test/tooling change; reference ADR-0142/0143/0144.

### FW-0051: Productionize NWB export + DANDI/ephys integration

- **Status:** Deferred
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** a new analysis-repo `preprocess_session` pipeline built on
  `export_nwb.py` / `export_parquet.py` (POC -> production), the Neuropixels
  acquisition pipeline, packaging (`pynwb` dep), the golden fixture (FW-0050)
- **Related ADRs:** [ADR-0145](decisions/0145-nwb-primary-derived-format-preprocessing-pipeline.md)
  (NWB primary + the pipeline; the direction this implements),
  [ADR-0143](decisions/0143-two-tier-data-model-offline-interchange.md)
  (two-tier + NWB target), [ADR-0124](decisions/0124-self-anchoring-session-bundle.md)
  (session anchor), [ADR-0144](decisions/0144-enrich-bundle-data-dictionary.md)
  (units feed `TimeSeries.unit`)

**Motivation / context.** ADR-0143 shipped proof-of-concept exporters that map a
finished bundle into `.nwb` (behaviour: trials table + position + cue/lick events,
anchored at the manifest `t0`) and Parquet. The lab has decided NWB is the adopted
sharing format (ADR-0145), and wants a **preprocessing step** that turns a raw
bundle into a per-session NWB (+ optional Parquet) with optional preprocessing
applied. The scientific payoff - unifying behaviour with the Neuropixels recordings
in one standard file and sharing via DANDI (a K99/R00 expectation) - lands once
ephys recording begins and the mapping is firmed up.

**Sketch of approach.** Build an offline, analysis-repo pipeline
`preprocess_session(bundle) -> session.nwb (+ optional .parquet)` (ADR-0145):

- **Read-only + regenerable**, importing only the bundle contract (`bundle_reader`
  / `phase3_format` / `bundle_data_dictionary`), never the rig core. A batch driver
  runs it over the recordings roots.
- **Declarative registry of OPTIONAL steps**, each deterministic given
  `(bundle, step_config)` (e.g. trajectory smoothing, derived per-trial features,
  spike-time alignment when ephys lands). Default = the current POC mapping.
- **Text provenance sidecar:** stamp applied steps + params + tool/code version +
  bundle `format_version` into a JSON sidecar next to the outputs (so it is
  value-comparable and reproducible for sharing, not buried inside the `.nwb`).
- **Idempotency keyed on INPUTS:** a skip-if-fresh cache hashes the input bundle
  content + step config, never the output bytes (NWB/Parquet embed library
  versions, compression, and an NWB creation timestamp, so bytes vary run-to-run).
- **Firm up the mapping:** trial columns, cue/lick events (already the modern
  `EventsTable`), `SpatialSeries` with real spatial units once ADR-0144 lands; add
  the electrical-series / probe geometry when Neuropixels data exists; validate with
  the NWB Inspector; add a DANDI upload path.

**Golden-fixture implications (from the analysis-repo-separation Phase 2 plan;
FW-0050).** The committed golden bundle is the pipeline's primary regression anchor,
and its design constrains the pipeline:

- **Fixture coverage tracks the steps.** It must carry every stream a step reads
  (trial CSV incl. the ISO event columns, manifest `t0`, `config/format.json` +
  `zones.json`, a truncated sidecar; optionally excursions + notes). A step that
  reads a new field makes that field mandatory in the fixture.
- **Cross-repo fixture handshake (mirrors `format_version`).** The authoritative
  generator (`make_golden_bundle.py`) lives in the RIG repo; the analysis repo gets
  a copy. Adding a step that needs a new bundle field means: extend the generator ->
  regenerate the fixture in the rig repo -> copy it into the analysis repo.
- **Determinism discipline in tests.** Never byte-compare `.nwb`/`.parquet`;
  round-trip (write, re-read) and assert derived VALUES, and byte/JSON-compare only
  the text dictionary + provenance sidecars.
- **Keep the synthetic builder for edge cases** (legacy/no-`format.json`) alongside
  the real-artifact golden fixture.

**Evaluation / acceptance.** A session's `.nwb` passes NWB Inspector, opens in
`matnwb`, and (with ephys) aligns spikes to the behavioural trials table on one
clock; the pipeline is deterministic per `(bundle, step_config)` and idempotent
(skip-if-fresh on inputs); its tests pass against the golden fixture (value-level +
text-sidecar equality); a test dandiset validates.

**Effort / risk.** Medium-high (depends on the ephys pipeline). Risks: timing
alignment across behaviour/video/ephys clocks (leans on ADR-0124 + FW-0018); and
fixture/generator drift across the two repos (mitigated by the cross-repo handshake
above + the version guards).

**ADR needed?** Direction is set by ADR-0145; add a follow-up ADR only if the
production mapping makes a non-obvious modelling choice (e.g. how ephys + behaviour
share the clock) beyond what ADR-0145 records.

### FW-0052: Video storage-footprint / retention policy

- **Status:** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/ui/camera_view.py` (codec/CRF), recordings
  storage + archive workflow (ADR-0113)
- **Related ADRs:** [ADR-0011](decisions/0011-camera-tab.md)/[ADR-0013](decisions/0013-camera-codec-choice.md)
  (camera recording + codec choice), [ADR-0020](decisions/0020-save-background-image.md),
  [ADR-0113](decisions/0113-multi-location-recordings.md)

**Motivation / context.** A single session's `.mp4` dominates the bundle (~12 GB
in the inspected example); the rest of the bundle is a few tens of MB. Across many
sessions/animals this drives the archive-drive workflow and backup cost, and it
makes casual copying/sharing of a bundle impractical.

**Sketch of approach.** Options to weigh (not mutually exclusive): a documented
retention policy (which sessions keep full video vs. a compressed proxy); an
optional lower-bitrate H.264 "preview" derivative generated offline (Tier 2)
alongside Parquet/NWB for quick review; codec/CRF defaults tuned for size vs.
tracking fidelity; and confirming the tracking sidecar (the analysis-relevant part)
is always retained even when raw video is archived/pruned.

**Evaluation / acceptance.** A clear rule for what video is kept where; a
size-vs-quality comparison for any proposed codec/CRF change; the analysis path
never depends on the full-resolution `.mp4`.

**Effort / risk.** Low-medium. Risk: over-compressing loses tracking/behaviour
detail; mitigated by keeping the sidecar + validating tracking on a proxy.

**ADR needed?** Yes if a codec/CRF default or a retention rule changes; a note
otherwise.

### FW-0053: Author the rigor guidance spokes + slim the `AGENTS.md` hubs

- **Status:** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `AGENTS.md` (both repos), a new `docs/guidance/` folder,
  `CONTRIBUTING.md` (unchanged content, becomes an explicit spoke), the resources
  repo `AGENTS.md` Change Log
- **Related ADRs:** ADR-0146 (to be written - agent-guidance hub-and-spoke, per
  [`docs/design/agent-guidance-rigor-review.md`](design/agent-guidance-rigor-review.md));
  builds on the reasoning in ADR-0029 (advisory guardrails), ADR-0083 (package
  layout precedent for "one home per concern")

**Motivation / context.** The agent frameworks are strong on software-engineering
craft and thin on *scientific / data / reproducibility / epistemic* rigor. The
design review [`agent-guidance-rigor-review.md`](design/agent-guidance-rigor-review.md)
diagnoses the gaps (measurement validity, confounds, clocks/units, reproducibility,
grant grounding, welfare, agent epistemics) from concrete ADR/bug evidence and
recommends a hub-and-spoke restructuring rather than growing the monolith.

**Sketch of approach.** Keep each repo's `AGENTS.md` as a thin always-loaded *hub*
that routes to scoped *spokes* read on demand. Author four new spokes under
`docs/guidance/`: `scientific-rigor.md` (measurement + statistics; the
*is-this-number-what-it-claims* checklist; descriptive-vs-inferential; confound/causal
discipline), `data-and-reproducibility.md` (the bundle as a contract; declare
clock+units; seeds/provenance/idempotent rebuilds; cross-repo records sources of
truth), `experiment-and-welfare.md` (grant/hypothesis grounding + the welfare
invariant), and `agent-collaboration.md` (ask-before-assuming + grounded uncertainty).
Cross-reference the data/records and welfare spokes from the resources repo `AGENTS.md`
so the discipline is shared, not duplicated. Write each spoke worked-example-first from
the ADRs the review cites. Land as small stages: ADR-0146 first, then the spokes, then
the hub slim-down.

**Evaluation / acceptance.** Each spoke is short, plain-language (glosses/links
`docs/glossary.md`), and cites real ADRs as examples; the hubs read as accurate
routers with a one-line-per-spoke table; no guidance is duplicated across docs; the
resources repo Change Log records the change.

**Effort / risk.** Medium (writing, not code). Risk: bloating the always-loaded hub
(mitigated - the point is to *shrink* it) or duplicating content (mitigated by the
single-source-of-truth/routing rule).

**ADR needed?** Yes - ADR-0146 records the restructuring decision (named but not yet
written; the review is recommend-only).

### FW-0054: Measurement-rigor checklist + grounded-uncertainty norm in the workflow

- **Status:** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `CONTRIBUTING.md` ("Before you commit"), `AGENTS.md`
  (autonomy/collaboration guidance), the `agent-collaboration.md` + `scientific-rigor.md`
  spokes (FW-0053)
- **Related ADRs:** ADR-0146 (to be written); evidence in ADR-0092/0093/0094/0095
  (misleading stats) and the epistemics discussion in
  [`agent-guidance-rigor-review.md`](design/agent-guidance-rigor-review.md) §4.1, §4.8

**Motivation / context.** The `#260720_BehaviorStatError` cluster shows agents
repeatedly shipped numbers whose definition/denominator/units didn't match their
label; and two human-adopted practices (checking whether the agent has questions;
the agent stating grounded certainty and flagging work that needs checking) have no
home in the frameworks.

**Sketch of approach.** Add a short *is-this-number-what-it-claims* checklist to the
pre-commit reminders (numerator/denominator + set; descriptive vs inferential; name
matches definition; clock/units honest; caveat travels with the number). Add an
ask-before-assuming rule (surface open questions + key assumptions on consequential/
ambiguous forks; don't over-ask on reversible defaults) and a grounded-uncertainty
rule (mark verified vs inferred vs recalled/guess; flag unverified claims and name
what would verify them; no numeric self-confidence). Keep the canonical wording in
the spokes and only *nudge* from `CONTRIBUTING.md`/`AGENTS.md`.

**Evaluation / acceptance.** The checklist is short enough to actually run; the
uncertainty norm is grounding-based (not a percentage); both are referenced from the
workflow docs without duplicating the spoke text.

**Effort / risk.** Low. Risk: checklist fatigue (mitigated by keeping it to ~5
questions) or over-asking (mitigated by the "reversible defaults" carve-out).

**ADR needed?** Covered by ADR-0146 (part of the same guidance decision).

### FW-0055: Glossary terms for scientific + epistemic rigor

- **Status:** Proposed
- **Date added:** 2026-08-30
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `docs/glossary.md`
- **Related ADRs:** ADR-0146 (to be written); supports FW-0053/FW-0054

**Motivation / context.** The rigor spokes (FW-0053) introduce recurring terms that
should be defined once and pointed to, per the "point to the glossary instead of
re-defining" rule in `AGENTS.md`.

**Sketch of approach.** Add short, plain-language entries for: *measurement
provenance* (a number stating what it is, its units, and its caveats), *grounded
uncertainty / verification status* (verified vs inferred vs recalled - the reliable
alternative to a numeric confidence), *descriptive vs inferential* (observing vs
drawing a statistical conclusion that needs an uncertainty), and *hub-and-spoke* (a
thin always-loaded index routing to scoped docs). Reuse the existing *endogeneity*
and *source of truth* entries rather than re-defining them.

**Evaluation / acceptance.** Each entry is a sentence or two, links a relevant ADR
where one exists, and is referenced (not re-explained) by the spokes.

**Effort / risk.** Low.

**ADR needed?** No - covered by ADR-0146; glossary additions are mechanical.

### FW-0056: Camera-visible cue LEDs on spare optocoupler channels

- **Status:** Proposed
- **Date added:** 2026-09-02
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** the rig electronics board (two spare MT-301R4P-N channels,
  wired from free Due pins); `firmware/common/rig_config.h` (new
  `PIN_LED_CUE_LOW` / `PIN_LED_CUE_HIGH`, optional `PIN_LED_CUE_RETURN`);
  `firmware/cue-guided-task/cue-guided-task.ino` (`handleCueOn`, `handleCueOff`,
  the MODE-reset path); `firmware/PROTOCOL.md` + `PROTO_VERSION` and
  `host/tmaze/core/protocol.py` if the optional `LEDTEST` command is added;
  `host/led_map.json` (FW-0045) gains the two LEDs; the rig manual's pin table in
  `os_code_t_maze_resources/rig-hardware/generate_rig_manual.py`
- **Related ADRs / work:** [ADR-0044](decisions/0044-host-driven-cue-command.md)
  / [ADR-0046](decisions/0046-host-owned-phase3.md) (host-driven `CUE_ON`, cue
  identity as a frequency), [ADR-0063](decisions/0063-gate-the-tone-timer.md)
  (TONE_ON/OFF TTLs next to the DAC), FW-0045 (Phase 1 board-LED detection this
  feeds), FW-0018 (Phase 3 sync line, which reuses the same wiring trick);
  design: [`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md) §4

**Motivation / context.** The electronics board's optocoupler indicator LEDs
already flash for every beam break and solenoid pulse, so those events can be
read out of the video (FW-0045). Cues cannot: the cue is an analog waveform on
`DAC0`, and the only digital trace of it is a 5 ms TONE_ON TTL that no camera at
~30 fps can see. A camera-visible marker per cue tone closes that gap and gives
the constellation registration a time-labelled anchor that fires without the rat.

**Sketch of approach.** *Hardware:* one wire per cue tone from a free Due pin to
a spare input channel on an existing MT-301R4P-N 4-channel optocoupler module;
the module's own indicator LED is the marker and the isolated output stays free
(a future spare TTL). The Due is 3.3 V and sources only a few mA, so a bare LED
must not hang off a pin - the module input is exactly the load it can drive.
Checklist: count spare channels (two, three with a return-cue LED; OPI104-HS is
the fallback), confirm the input side accepts 3.3 V logic and its polarity, wire
common ground, use pins 8/9(/10) (unused; 0-1 are the console UART, 4-7 the
TTLs), photograph, update the rig manual pin table (which also still omits TTL
pins 4-7). *Firmware:* a **level held for the whole tone**, not a pulse. Cue
identity in firmware is a frequency (low/high tone), not a side - `handleCueOn`
resolves `freq` from the correct arm, the return-cue coin flip, or a host Hz - so
pick the LED by which band `freq` is nearer (`cfg.lowToneHz` vs
`cfg.highToneHz`), set it HIGH where `startToneAsync()` is called, LOW in
`handleCueOff()` next to `stopToneAsync()`, and clear both in the MODE-reset path
so a mid-tone mode switch cannot leave an LED stuck on. *Optional `LEDTEST`
command* (`LEDTEST,<mask>,<ms>`) drives the LED pins without the DAC for a
silent session-start roll-call and echoes `<ms>,LEDTEST,<mask>` so the serial
log carries it and it is never mistaken for a real cue (protocol change: bump
`PROTO_VERSION`, document in `PROTOCOL.md`, teach `tmaze.core.protocol`).

**Evaluation / acceptance.** Bench: the LED-on frame in the recording is the
first frame whose exposure overlaps the `CUE,ON` serial line (within one frame
period), and the LED goes dark within one frame of `CUE,OFF`; low- and high-tone
cues light different LEDs; an `LEDTEST` echo appears in the serial log and is
excluded from cue counts by every consumer. Regression: tone timing, the
TONE_ON/OFF TTLs, and the DAC output are unchanged (the pin writes sit outside
the 80 kHz ISR).

**Effort / risk.** Small firmware diff plus an afternoon of wiring. Risks: no
spare channel or a 5 V-only input (fallback: OPI104-HS breakout); an LED stuck on
after an abnormal stop (mitigated by the MODE-reset clear); confusing the LEDs
with the cue *side* - they mean low/high *tone*, which is the identity the
firmware reliably has.

**Open questions.** Two LEDs or three (return cue)? Is the `LEDTEST` roll-call
worth a protocol bump now, or can the roll-call live on rinse/drain alone until
the Phase 3 sync LED exists? Should the host ever pass an explicit LED index on
`CUE_ON` instead of the band split?

**ADR needed?** Yes for the firmware/protocol part (new pins with a deliberate
level-not-pulse choice, and the `LEDTEST` command if added). The hardware
install is documented in the resources repo's rig manual, not an ADR.

### FW-0057: Live `[ALT-VETO]` readout for the suppressed debias trigger

- **Status:** Proposed
- **Date added:** 2026-09-03
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/intervention_stack.py` (already
  exposes `debias_vetoed`), `host/tmaze/core/phase3/trial_sequence.py` (surface
  it), `host/tmaze/core/phase3/phase3_log.py` (`Phase3StateSnapshot` field),
  `host/tmaze/core/phase3/phase3_stats.py`, `host/tmaze/ui/behavior_view.py`
  (the "Side-bias b=.../trigger" line)
- **Related ADRs:** [ADR-0149](decisions/0149-debias-veto-when-switch-dominant.md)
  (the veto this makes visible), [ADR-0107](decisions/0107-phase3-alternation-intervention-stack.md)

**Motivation / context.** ADR-0149 makes the stack *silently* refuse to auto-start
a debias block while the animal is switch-dominant (or during the post-de-alt
grace). Per trial nothing is logged - no block starts - so an operator watching
the live readout sees a bias over `trigger_bias` with `errors >= min_errors` and
no block, and has to know about the veto to understand why. Post hoc it is
reconstructable (header `alt_veto_rate` + per-trial `bias` / `alt_rate` /
`sched_state`), but the live panel should say so.

**Sketch of approach.** Thread the stack's existing `debias_vetoed` bool through
`TrialSequence` into `Phase3StateSnapshot` -> `phase3_stats` (a `debias_vetoed`
field, false when the stack/veto is absent) and append a short tag to the
side-bias readout line in `behavior_view.py`, e.g. `[ALT-VETO alt=0.71]`, with a
tooltip pointing at the `Alt veto rate` knob. Optionally also a
`auto:debias_vetoed` timeline note the first trial the veto engages (rate-limited
so a long vetoed stretch is one note, not one per trial). No CSV column or
protocol change.

**Evaluation / acceptance.** Headless: a snapshot from a switch-dominant armed
stack reports `debias_vetoed=True`; a camper reports `False`. Bench: the tag
appears exactly on the trials where a bias over threshold is not starting a
block, and disappears once the alt window refills / the rat drops to camper
levels.

**Effort / risk.** Small (one bool through five files). Risk: readout clutter -
keep it a terse tag.

**ADR needed?** No - a pure observability surface for a decision already recorded
in ADR-0149.

### FW-0058: Reconcile the beam- and lick-state polarity (`S,<i>,1` / `L,<i>,1` are the resting states, not "broken" / "active")

- **Status:** Done (2026-09-15, ADR-0164) - firmware increment landed; provenance/consumer increments follow
- **Date added:** 2026-09-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/PROTOCOL.md` (the `S` and `L` rows), `firmware/cue-guided-task/cue-guided-task.ino`
  (`raw = digitalRead(sensorPins[i]) == LOW`, and the lick read), `firmware/common/rig_config.h`
  (sensor wiring notes), and every host consumer of the `S`/`L` edge's `active`
  flag: `core/protocol.py` (`sensor_edge`, `lick_edge`), `core/session/session_serial.py`,
  `core/serial_liveness.py`, `core/phase3/intervention_stack.py`,
  `core/rules_engine.py` (`_lick_port_of`: takes `L,<i>,1` as "a lick"),
  `ui/rig_view.py`, `ui/maze_gui.py` (sensor labels green when `active`),
  `ui/lick_tuner.py`, `ui/tooltip_text.py`,
  `tools/maze_state_validate.py`; the analysis repo where it reads `S`/`L` lines
- **Related ADRs / work:** FW-0045 (where this was found),
  [`docs/design/cross-stream-sync-design.md`](design/cross-stream-sync-design.md) §3.7

**RESOLVED (2026-09-15, ADR-0164).** The rig hand check settled the physical
polarity: with `rig_logger` running, breaking each beam and touching the hub
lick port printed `S,<i>,0` / `L,<i>,0` on actuation and `...,1` on release for
all six beams and the centre lick (log `host/data/unknown_20260914_155725.csv`).
Root cause is documented on the schematic, not a guess: the beams reach the Due
through a NOYIYO opto marked "Normal Low / Actuated High" (so a broken beam reads
HIGH at the Due pin), and the lick pins idle HIGH and are pulled LOW on contact -
the firmware's `== LOW` / `== HIGH` reads labelled REST as active. Fixed at the
source per ADR-0164: flip the firmware read in both sketches (`sensors == HIGH`,
`licks == LOW`) and bump `PROTO_VERSION` 7->8, so `S,<i>,1` = beam broken and
`L,<i>,1` = tongue contact again (also correcting the Open Ephys TTL edge and the
boot state). Host `protocol.py` is unchanged (it always read `active = state ==
"1"`), so `rig_view` and `rules_engine` become correct on reflash. Consumer audit
outcome: after the flip the only host reader that goes WRONG is
`core/sync/spans.py`, which hard-codes the legacy active state `0` - it (and the
analysis reader) move to a per-bundle `sensor_polarity` flag in the follow-up
provenance increment; the rules-engine `L,<i>,1` top-up, previously firing on the
release edge, now fires on contact. Recorded pre-v8 logs keep their inverted
meaning, read per `PROTO_VERSION` / `sensor_polarity`.

**Update (2026-09-24).** The `core/sync/spans.py` follow-up is done (ADR-0199):
the sync core takes the polarity as a required input, `sync_fit` resolves it per
bundle (`format.json` flag, else pre-flag -> legacy, else read off the serial log)
and records it in `clock_fit_<id>.json`. The analysis repo does not parse `S`/`L`
states, so it needs no change.

**Update (2026-09-08, Slice 1 of FW-0045).** Two things done, the rest still
open. (a) The **lick detector has the same inversion**: over the full session
`600_20260903_134552`, `L2=1` runs unbroken for up to 257 s (1582 s in total)
while `L2=0` never exceeds 0.3 s (median 92 ms), and the lick LED lights during
`0`. So `L,<i>,0` is the tongue contact and `L,<i>,1` idle. (b) The `S` and `L`
rows of `PROTOCOL.md` were **corrected to the measured polarity** (with the
evidence and a pointer here), and `tmaze/core/sync/spans.py` hard-codes the
active states (`BEAM_ACTIVE_STATE = LICK_ACTIVE_STATE = "0"`) with a fixture
test that checks them against the real log
(`tests/test_sync_fixture.py::test_active_states_are_the_brief_ones`). Still
open: the hand check on the rig, the firmware source comment, and the consumer
audit - note that `core/rules_engine.py` reads `L,<i>,1` as the lick, which
under the measured polarity is the *release* edge (~90 ms after contact; the
reward still follows a lick, just late), and `ui/maze_gui.py` / `ui/lick_tuner.py`
show "active" while the sensors are idle.

**Motivation / context.** `PROTOCOL.md` documents body-beam edges as
`S,<i>,<state>` with `state 1 = broken, 0 = clear`. The recorded serial logs say
otherwise: in session `600_20260903_134552` the `1` spans of every beam reach
tens of seconds (p90 26-74 s) while the `0` spans never exceed ~0.4 s (median
50-230 ms), and the board's channel indicator LEDs go **dark** during the `0`
spans. So the beam's *resting* state is reported as `1` and the rat's crossing
as `0`. The firmware sets state 1 when the pin reads LOW; the likely cause is the
Banner sensors running in light-operate mode (output on while the beam is
received) behind the MT-301R4P-N stage, so "input active" means "beam intact".
Whether any host or firmware logic is actually wrong depends on whether it
reads the flag as *a transition happened* (fine) or as *the beam is broken now*
(inverted). The firmware FSM in Full task uses these edges to drive trials, so
this needs a definitive answer, not a guess.

**Sketch of approach.** (1) On the rig, with no rat, break each beam by hand and
watch the `S` lines - one minute settles the physical polarity. (2) Grep the
consumers above for places that interpret `active` as "broken" (as opposed to
"edge of either sign") and list them. (3) Decide where to fix: flip the label in
`PROTOCOL.md` + firmware comments (if every consumer only wants edges), or invert
in firmware (`== HIGH`, a protocol-visible change -> `PROTO_VERSION` bump and an
ADR), or make consumers polarity-agnostic. Old logs keep the old meaning either
way, so the analysis layer needs a per-`PROTO_VERSION` (or per-date) rule. (4)
Whatever the outcome, the LED map (FW-0045) records the *measured* polarity per
LED, so the sync fit is unaffected.

**Evaluation / acceptance.** The `S` row in `PROTOCOL.md` matches what a hand
break produces on the rig; every consumer's reading of the flag is documented
as edge-only or state-aware; recorded-log interpretation is stated per protocol
version; `tests/test_protocol.py` pins the convention.

**Effort / risk.** Small to verify, small-to-medium to reconcile. Risk: a firmware
flip silently inverts the Full-task FSM's beam logic - do the consumer audit
before touching firmware.

**ADR needed?** Yes if the firmware/protocol meaning changes; otherwise a doc
fix referencing this entry.

### FW-0059: Repeatable retroreflective-marker scheme for the board

- **Status:** Proposed
- **Date added:** 2026-09-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** Rig electronics board (physical placement),
  `docs/mapping-session-runbook.md`, optionally a marker check in
  `tmaze/vision/led_detector.py`
- **Related ADRs:** ADR-0153 (LED fiducial auto-ROI; markers are QA-only there),
  FW-0045 (the board-LED sync feature)

**Motivation / context.** ADR-0153 anchors the sync ROI and board pose on the
persistent red/green LEDs, and treats the retroreflective border markers as a
**manual QA reference only** (the operator eyeballs the `--overlay` PNG to check
the LED-derived ROI lands inside the marker corners). The markers as they exist
today were added ad-hoc, in non-repeatable positions (only the corner ones are
repeatable). That is fine for eyeballing but not for anything quantitative, and
if a marker peels off it cannot be replaced in the same place.

**Sketch of approach.** Decide a small, documented set of marker positions that
can be reproduced if a marker is replaced — e.g. the four board corners plus
mid-edges at measured offsets from a fixed datum, with a photo + a short spec in
the mapping runbook (and the rig manual in the resources repo). Optionally, once
placement is repeatable, add a neutral-blob marker detector to `led_detector`
(markers are bright but colour-neutral, `R≈G≈B`, so they are distinguishable from
the colour LEDs) to (a) auto-check the LED ROI against the marker quadrilateral,
and (b) serve as a geometry fallback for a future board with too few LEDs to
register.

**Evaluation / acceptance.** A replaced marker lands within a few mm of its spec;
the overlay check becomes a documented pass/fail rather than a subjective look; if
the detector is added, it agrees with the LED-derived ROI on the fixture.

**Effort / risk.** Small (a placement spec + photo) to medium (if the detector is
added). Risk: over-engineering a QA aid — keep it a reference unless a board with
too few LEDs actually forces markers into the geometry path.

**Open questions.** How many markers and where; whether a detector is worth it at
all given the LEDs already register; the fixed datum on the board to measure from.

**ADR needed?** Only if markers become a detected geometry input (that would
refine ADR-0153); a pure placement spec is a runbook/manual doc change.

### FW-0060: Age-matched baseline weight for the water-restriction rule

- **Status:** Deferred
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/core/records/dashboard.py` (`BELOW_THRESHOLD`, `pct_baseline_of`), `daily_log.py` (`baseline_g`, `compute_pct_baseline`), `animals.py` (`date_of_birth`, added by the hardening plan Phase 5), resources `build_daily_log.py` (Entry-sheet % baseline + red flag)
- **Related ADRs:** [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md) (review that surfaced it), ADR-0076 (daily CSV), ADR-0100 (ad-lib days)

**Motivation / context.** The welfare rule compares each weight against a fixed
free-feeding `baseline_g` taken in July 2026 and flags < 90%. The rats are young
and still growing: on 2026-09-01 they sat at 115-129% of that baseline, so the
flag can no longer fire for any plausible restriction-related loss, and a
genuine drop to, say, 100% of the July weight would pass silently. (Update
2026-10-01: the flag line is now < 80%, per the new protocol RA26A102 s.14d;
ADR-0207. The baseline problem is unchanged.) The lab's
stated rule is a fixed free-feeding baseline *age-matched* to the animal, which
means the reference weight should move with age (a growth curve) rather than
stay pinned to one date. The user chose to keep the fixed 90% rule for now and
revisit; `date_of_birth` in `animals.json` is the groundwork.

**Sketch of approach.** Options to evaluate: (a) a per-animal growth-curve
reference (Long-Evans male/female strain curves, or the lab's own free-feeding
cohort) indexed by age from `date_of_birth`; (b) a rolling baseline (e.g. the
animal's own max over the trailing N ad-lib days); (c) periodic re-baselining
recorded as a dated `baseline_g` change in `daily_log.csv` with the change log
explaining why. Whichever is chosen, `pct_baseline_of` should take the reference
from one function (`reference_weight(animal, date)`) so the dashboard, the GUI's
red flag, the registry `pct_baseline` column and the Excel Entry sheet agree.

**Evaluation / acceptance.** Replaying the existing `daily_log.csv` under the new
rule should flag no false alarms on the known-healthy history and should flag
a synthetic 10% dip from the age-appropriate reference. A doc note states the
rule in the terms the ACUC protocol (now RA26A102) uses.

**Effort / risk.** Medium. Risk is scientific, not technical: the reference must
match what the protocol and the lab actually mean by "baseline"; get that in
writing before coding.

**Open questions.** Which reference the PI/veterinary staff accept; whether the
Excel Entry sheet keeps a static formula or reads a computed column.

**ADR needed?** Yes - the rule is a welfare threshold whose value is a deliberate
choice.

### FW-0061: Reconcile the OneDrive parallel Excel logs at cutover

- **Status:** Deferred
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** resources `records/animal/` (`training_log_onedrive_copy.xlsx`, `water_restriction_log_onedrive_copy.xlsx`, `daily_log.csv`, `session_annotations.csv`); a new one-off `tmaze.tools` reconciler (or a `--reconcile` mode on `build_daily_log.py`)
- **Related ADRs:** [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md), ADR-0085 (`--import-legacy` precedent)

**Motivation / context.** A parallel set of hand-kept Excel logs lives on
OneDrive (outside both repos) and is being maintained until the Records Manager
is judged stable and reliable. The two sets will have diverged (different
people, different days, typos on either side). When the OneDrive copies are
retired, the differences must be surfaced and resolved deliberately, not by
picking one file.

**Sketch of approach.** Follow the `--import-legacy` pattern (ADR-0085): read
the OneDrive workbooks read-only, map their cells onto `daily_log` /
`session_annotations` fields, and produce a three-way report per `(animal,
date)`: agree / only-in-CSV / only-in-Excel / conflict (both present, different).
Blanks are filled from the other side automatically; conflicts are listed for a
human with both values and are never auto-resolved. Accepted resolutions are
applied through the normal upsert and therefore land in `records_changes.csv`
with the operator's name and `source=reconcile`.

**Evaluation / acceptance.** Run on the current copies: the report's counts
reconcile to the row totals; a re-run after applying the resolutions reports
zero conflicts; the change log shows every applied fix.

**Effort / risk.** Small-medium (the column mapping is the work; the paper-form
layout differs from the flat CSV). Risk: silently trusting one side - keep it a
report-first tool.

**Open questions.** Cutover date; whether the OneDrive files are then archived
into the resources repo (they are binary and ~MB scale) or just referenced.

**ADR needed?** No, if it follows the ADR-0085 import pattern; a change-log entry
in the resources `AGENTS.md` suffices.

### FW-0062: Controlled vocabulary for session `procedures`

- **Status:** Proposed
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/core/records/session_annotations.py`, Records Manager Sessions tab, resources `build_session_training_log.py` (Annotations sheet), `docs/records-schema.md`
- **Related ADRs:** ADR-0082 (annotations), ADR-0085, [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md)

**Motivation / context.** `procedures` is a free-text cell meant for the
per-session events the rig cannot know (handling, injection, surgery, probe
advance, habituation, ...). All 43 current rows are blank, so the field has
cost nothing yet - but once filled as free text it cannot be filtered or joined
reliably by the analysis repo (`drieu_lab_analysis`, which plans to read these
files). The same drift problem was solved for `water_regime` / `water_method`
with a closed token set (ADR-0100/0104).

**Sketch of approach.** A tracked `host/procedures.json` (or a block in
`animals.json`) listing tokens with one-line meanings; `procedures` becomes a
`;`-separated list of tokens, validated on save like `water_method`; the GUI
offers checkboxes/multi-select plus the free `notes` field for anything else;
`records_check` flags unknown tokens. Existing free text (if any by then) is
migrated by hand with the audit listing offenders.

**Evaluation / acceptance.** Unit tests on the normaliser/validator; the
analysis repo can group sessions by procedure token from the CSV alone.

**Effort / risk.** Small. Risk: an incomplete vocabulary pushes people back to
`notes`; keep adding tokens cheap (edit the JSON).

**Open questions.** The initial token list (ask the trainers); whether a
procedure needs a time-of-day or before/after-session flag.

**ADR needed?** Yes, small - the vocabulary is a data-contract choice shared with
the analysis repo.

### FW-0063: `hours_since_water` semantics under `task_earned` water

- **Status:** Proposed
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/core/records/animal_state.py`, `daily_log.py` (`water_on`/`water_off`), `host/tmaze/ui/session_controller.py` (`_write_animal_state`), `session_registry.py` (`hours_since_water` column), `docs/records-schema.md`
- **Related ADRs:** ADR-0077/0101 (`animal_state.json`), ADR-0104 (`water_method`), [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md)

**Motivation / context.** `hours_since_water` is derived from the previous day's
`water_off` clock time. On `task_earned` days there is no bottle and no
`water_off`, so the field is blank (7 of 48 registry rows carried a value in the
review) even though the deprivation interval is exactly the quantity a
motivation analysis wants. The `records_check` "water cells that aren't clock
times" section shows trainers have been typing volumes and notes into
`water_on`/`water_off` on such days because there was nowhere else to say it.

**Sketch of approach.** Define the interval per method: `timed_access` /
`measured_bottle` -> from the previous `water_off`; `task_earned` -> from the
previous session's end time (available from the registry / bundle manifest);
`ad_lib` -> blank by definition. Compute in one pure function
(`hours_since_water(animal, date, daily, registry)`) used at Start and by the
registry build, and record which rule produced the value (`water_source` /
`hours_since_water_rule`) so analysis can filter.

**Evaluation / acceptance.** Unit tests per method; the registry column fills
for every `task_earned` day that has a preceding session; the audit section for
non-clock water cells shrinks once the supp split (schema v4) and this land.

**Effort / risk.** Small-medium. Risk: cross-source join (daily log + registry)
at Start time - must degrade to blank, never block a session.

**Open questions.** Whether "end of previous session" is the right anchor when
the animal also got a measured top-up after the session.

**ADR needed?** Yes - the derivation rule is a data-contract choice.

### FW-0064: Push policy for the records commits

- **Status:** Deferred
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** Records Manager "Commit records" button (ADR-0155), resources repo remote (`origin/main`), possibly a scheduled task on the rig PC
- **Related ADRs:** [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md)

**Motivation / context.** ADR-0155 gives the records local git history via a
GUI button but deliberately does not push. Until commits are pushed, the history
exists on one disk (the rig PC), which is the same single point of failure the
records had before. The rig PC is currently the only machine editing the
records, so the decision could be postponed, but it must not be forgotten.

**Sketch of approach.** Options: (a) the button also pushes when a remote is
configured and reachable, with a clear failure message and no retry loop;
(b) a separate "Push" button so a flaky network never blocks a commit;
(c) a scheduled task (e.g. nightly) that pushes if ahead of the remote;
(d) manual, documented in the operator runbook. Credentials on the rig PC and
who owns the GitHub remote need settling first.

**Evaluation / acceptance.** After a day of edits the remote has the commits
without an operator remembering; a failed push is visible in the GUI banner.

**Effort / risk.** Small. Risk: credential handling on a shared rig PC.

**Open questions.** Remote ownership (the resources repo's `origin`), whether a
second machine will edit records (then pull-before-commit is also needed).

**ADR needed?** Yes, small - extends ADR-0155.

### FW-0065: Show age where it matters, and decide the remaining biographical fields

- **Status:** Proposed
- **Date added:** 2026-09-11
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `core/session/session_detail.py` (metrics block), `core/records/dashboard.py` (status strip), `core/records/animals.py` (roster fields), Records Manager Sessions/Dashboard tabs
- **Related ADRs:** [ADR-0161](decisions/0161-animals-json-v2-date-of-birth.md), [ADR-0075](decisions/0075-canonical-animal-identity.md), [ADR-0089](decisions/0089-sessions-log-browser.md)

**Motivation / context.** ADR-0161 lands `date_of_birth` in `animals.json` and
the `AnimalRegistry.age_days` arithmetic, but only the Roster tab shows an age.
The readers that would actually use it - the Sessions-tab metrics block ("age at
session"), the dashboard status strip, and FW-0060's age-matched baseline - do
not yet. Separately, sex, strain and vendor were considered for v2 and deferred
because nothing reads them and the protocol fixes strain/vendor for these
cohorts; if a reader appears (e.g. the analysis repo's per-animal metadata
export, or a second cohort with a different vendor), they belong in the same
file as one more optional field each.

**Sketch of approach.** (1) `session_detail`: an `age` metric line using the
registry + the row's `date` (the detail core would need the registry passed in,
or the registry build could add an `age_days` column - prefer the former; a
stored age drifts). (2) Dashboard strip: `age` next to `% baseline`. (3) Fields:
add `sex` (`M`/`F`/blank) and `strain` only when a reader exists; keep
`validate_records` the gate.

**Evaluation / acceptance.** Age visible on the Sessions tab for every session
whose rat has a birth date; blank rats show `-`; no new file stores an age.

**Effort / risk.** Small per item. Risk: none beyond widening the detail core's
inputs.

**Open questions.** Whether the analysis repo wants the roster mirrored into its
Parquet/NWB export (then a `format_version` coordination, not a `tmaze` import).

**ADR needed?** Only for the field additions (extends ADR-0161).

### FW-0066: Record the measured dB (and meter / placement) with the cue volume calibration

- **Status:** Proposed
- **Date added:** 2026-09-15
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/cue_calibration.json` schema (`_schema` bump), the cue-calibration UI/tool that writes it, `core/phase3/bundle_format.py` (if the measured level should ride into the bundle)
- **Related ADRs:** [ADR-0125](decisions/0125-per-cue-volume-calibration.md) (per-cue volume calibration), and the frequency-calibration measured-value pattern it mirrors

**Motivation / context.** `cue_calibration.json` stores the commanded playback
`gain_pct` per cue, and the gains are hand-tuned so the two cues read the same
sound level at the rig (e.g. both ~64 dB SPL on 2026-09-15: 4 kHz gain 34 -> 10,
8 kHz 83 -> 46). But only the *commanded* gain is recorded - the *measured* dB
that justified it is not, so the equalization is not reproducible or auditable
from the file alone. The frequency-calibration path already stores a measured
value (`commanded_hz` vs the measured frequency); the volume path should do the
same for level.

**Sketch of approach.** Extend the schema (bump `_schema`) with, per cue, an
optional `measured_db` (the SPL that gain produced) and a free-text `notes`
field describing the measurement (meter/app used, mic/phone model, and where it
was placed relative to the speaker - distance and angle). Surface both in the
cue-calibration UI next to the gain. Optionally fold the measured level +
placement notes into the session bundle's config snapshot so each session
records the acoustic calibration it ran under.

**Evaluation / acceptance.** A calibration file (and, if wired, a bundle) that
records not just the gain but the dB it was tuned to and how that dB was
measured; a second person can reproduce or sanity-check the equalization from
the file.

**Effort / risk.** Small. Risk: schema bump needs a reader tolerant of the old
shape (blank `measured_db`/`notes` on pre-bump files).

**Open questions.** Whether the measured level belongs only in the calibration
file or also in the per-session bundle (a `format_version` coordination with the
analysis repo if the latter). Whether to structure the placement (distance_cm /
angle_deg) or keep it free text.

**ADR needed?** Small - extends ADR-0125 when implemented.

### FW-0067: Live central-well lick trace in the GUI

- **Status:** Proposed
- **Date added:** 2026-09-19
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `host/tmaze/ui/` (Session panel / Rig View / Behavior tab), `host/tmaze/core/phase3/phase3_traces.py`, the shared `RigClient` fan-out (`io/rig_io.py`)
- **Related ADRs:** [ADR-0179](decisions/0179-retire-rig-logger-from-the-session-launch.md) (retired `rig_logger` from the launch, which this replaces), [ADR-0178](decisions/0178-full-verbatim-per-session-serial-capture.md) (bundle self-captures the full stream), [ADR-0056](decisions/0056-single-parse-fanout-and-mode-reset-seam.md) (single-parse fan-out the trace would subscribe to)

**Motivation / context.** Until ADR-0179, the operator watched the `rig_logger`
console scroll to confirm the animal was licking the central well (drinking) in
real time. `rig_logger` is no longer part of the session launch (the bundle now
captures the full serial stream itself, ADR-0178), so that live view is gone.
`lick_tuner` shows lick edges for amplifier tuning but is not the at-a-glance
"is the rat drinking now?" readout the operator wants during a session. A small
live trace in the main control GUI would restore that view without a second
process, and be visible next to the rest of the session state.

**Sketch of approach.** Subscribe to the already-parsed serial fan-out
(`RigClient` / the single-parse dispatch, ADR-0056) for central-well lick edges
(`L,<center>`), keep a short rolling window in memory, and render a thin
live strip (recent lick ticks + a rate). Reuse the Phase 3 live-trace machinery
(`phase3_traces.py` / the Metrics tab plumbing) rather than a bespoke widget.
Candidate placements (decide at implementation): (a) a thin strip under the
Session panel's status line; (b) a subplot/row in the Behavior/Metrics tab that
already plots Phase 3 traces; (c) a collapsible row in Rig View.

**Evaluation / acceptance.** During a live session the operator can see central
licks appear in the GUI within a frame or two of contact, with no `rig_logger`
window open; the trace adds no measurable load to the hot path.

**Effort / risk.** Small-to-moderate (mostly a UI placement + a rolling buffer).
Risk: another live consumer on the Tk thread - keep it change-gated / cheap, as
with the other live traces.

**Open questions.** Placement (a/b/c above). Whether to show only the central
well or all three ports. Whether a numeric lick-rate is wanted alongside the
ticks.

**ADR needed?** Small - a UI-placement note, or fold into an existing live-trace
ADR when built.

### FW-0068: Remove the deprecated firmware Full task

- **Status:** Deprecated (marked in the docs; removal deferred to a reflash)
- **Date added:** 2026-09-20
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `firmware/cue-guided-task/` (`task_core.h` trial FSM,
  `SESSION_SUMMARY`, the `MODE,FULL` command, the `SEED`/`SEQ_*`/`MODE,FULLTASK`
  handshake block), `firmware/PROTOCOL.md`, `firmware/README.md`, and the host
  `protocol.classify` tokens that recognise those lines
- **Related ADRs:** [ADR-0046](decisions/0046-host-owned-phase3-free-roam.md)
  (host-owned Phase 3 over Free Roam - what replaced the firmware FSM),
  [ADR-0164](decisions/0164-beam-lick-state-polarity.md) (the S/L polarity flip
  the FSM edges depend on), [ADR-0007](decisions/0007-central-reward.md)

**Motivation / context.** The firmware once ran the whole cued task itself
(`Mode::FullTask`: it built the trial sequence, drove the choice/return FSM,
scored, rewarded, and emitted `SESSION_SUMMARY`). Since ADR-0046 the task is
**host-owned Phase 3** running over firmware **Free Roam** - the vision pipeline
decides trials/cues/rewards and the firmware just actuates. The Full-task FSM has
been unused in every real session since, is not exercised by tests, and its
beam-driven trial edges are **polarity-sensitive** (they depend on the S/L
convention ADR-0164 just corrected), so leaving dead, convention-fragile code in
the hot loop is a comprehension-and-safety liability. This is the review's T4
finding: rather than *fix* the Full-task FSM for the new polarity, we **retire**
it. Marked deprecated now (docs-only, 6f); the actual code removal rides the next
firmware reflash so it lands with a single `PROTO_VERSION` bump + ADR.

**Sketch of approach (at the reflash).** Remove the `Mode::FullTask` branch and
its trial FSM from `task_core.h`; drop the `MODE,FULL`/`MODE,FULLTASK` command +
handshake and the `SEED`/`SEQ_START`/`SEQ`/`SEQ_END` sequence dump and
`SESSION_SUMMARY` line; keep Free Roam + the host cue/TTL/reward actuation path
(everything host-owned Phase 3 uses). Bump `PROTO_VERSION`, update `PROTOCOL.md`
(delete the Full-task rows) and the host `protocol.classify` (drop the now-dead
`SEQ_*`/`SESSION_SUMMARY`/`MODE,FULLTASK` tokens, or keep them as
tolerated-legacy for reading old logs). One ADR records the removal.

**Removal checklist.**
- [ ] `task_core.h`: delete the Full-task FSM (trial start/choice/return/score
  states) and any `Mode::FullTask` dispatch.
- [ ] Command parser: remove `MODE,FULL`; keep `MODE,FREE` (or make Free Roam the
  only mode and drop the `MODE` command).
- [ ] Handshake/emit: remove the `SEED` + `SEQ_START`/`SEQ`/`SEQ_END` dump,
  `MODE,FULLTASK` marker, and `SESSION_SUMMARY`.
- [ ] `PROTOCOL.md`: delete the Full-task session block + the `SEQ_*` /
  `SESSION_SUMMARY` / `MODE,FULLTASK` rows and the `MODE,FULL` command row.
- [ ] Host `protocol.classify`: drop or mark legacy-only the tokens above; keep a
  reader path for pre-removal logs if any are still analysed.
- [ ] `PROTO_VERSION` bump + ADR + `firmware/README.md` update.

**Evaluation / acceptance.** A Free-Roam-only firmware builds and a host-owned
Phase 3 session runs end-to-end (cues, TTLs, rewards, bundle) unchanged; no host
code path references the removed tokens; `PROTOCOL.md` <-> `protocol.classify`
drift test (Increment 8b) passes with the reduced vocabulary.

**Effort / risk.** Low-moderate: the FSM is self-contained and already dormant,
but removal is a reflash (hardware in the loop) so it batches with Reflash A
(Increment 7e). Risk: a forgotten host consumer of a removed token - the 8b drift
test guards this.

**Open questions.** Keep `MODE`/Free-Roam as a concept or make the firmware
single-mode? Retain the legacy tokens in `classify` for old-log reading, or drop
them and rely on a pinned old host? Both decided at the reflash ADR.

### FW-0069: Phase 3 absorbs Phases 1-2 as stages

- **Status:** Deferred beyond Gate 4-I. Rules Shaping keeps its event file;
  Phase 3 keeps trial attempts. A shared preview does not merge the engines.
- **Date added:** 2026-09-20
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/phase3/{phase3_task,phase3_config}.py`,
  `host/tmaze/core/rules/rules_engine.py`, `host/tmaze/ui/rules_view.py`
- **Related ADRs:** [ADR-0046](decisions/0046-host-owned-phase3-free-roam.md),
  [ADR-0023](decisions/0023-position-based-rules-engine.md) (the Rules engine that
  runs the earlier shaping phases), the bundle-format ADRs 0124/0182

**Motivation / context.** Early shaping (Phase 1 = habituation / free reward at a
port; Phase 2 = a single cued approach) runs on the **Rules engine**
(`rules_view` + `rules.json`), while the full cued task runs on the **Phase 3**
engine, and the two write **different** on-disk records. So an animal's history
is split across two formats, and the longitudinal analysis notebook (the
`drieu_lab_analysis` repo) only reads Phase 3 bundles cleanly - the shaping days
either don't produce a comparable trial CSV or need a separate reader. If Phase 3
could express the earlier phases as **stages**, every training day from day one
would emit the same trial-CSV + bundle the analysis already reads, giving one
continuous longitudinal record per animal.

**Sketch of approach.** Model a **stage** as a small config record, e.g.
`{cue: none | planned, credential: choice | trial_trip | clean_loop,
reward: prime + topups}`, and let `phase3_config` select a stage the way it
selects a generator today. Phase 1 = `{cue: none, credential: clean_loop,
reward: prime}` (reward any clean central-well visit); Phase 2 =
`{cue: planned, credential: choice, reward: prime+topups}` (one cued arm); Phase 3
= today's full cued task. `phase3_task` gates cue/scoring/reward on the stage's
fields; the trial CSV keeps its columns (a stage with `cue: none` just leaves the
cue columns blank). The Rules engine stays for genuinely free-form shaping, but
the standard shaping ladder moves onto Phase 3 stages.

**Evaluation / acceptance.** A next-cohort Phase 1 session run under a
`{cue:none, ...}` stage yields a trial CSV + bundle that the analysis notebook
loads with **no** new reader branch, and the per-animal longitudinal view spans
shaping -> full task continuously.

**Effort / risk.** Moderate: touches the live task engine + config + a UI, so it
is a before-a-cohort design task, not a mid-cohort change (changing the training
ladder mid-animal would confound the learning curve). Risk: over-generalising the
stage model - keep it to the three concrete stages the protocol actually uses.

**Open questions.** Exact stage schema + where it lives (a `stages` list in
`phase3.json`, or named presets)? Does the Rules engine get retired for shaping
or kept alongside? How to mark the stage in the bundle so analysis can split the
learning curve by stage (a `stage` column / manifest field)?

**ADR needed?** Yes, at design time - a stage model touches the task-data
contract (a new column / manifest field) and would coordinate a `format_version`
bump with the analysis mirror.

### FW-0070: Session-cap fields in the Phase 3 tab

- **Status:** Deferred (hand-edited per ADR-0190)
- **Date added:** 2026-09-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py` (reward/sequence UI +
  `_persist_live_config`), `host/tmaze/core/phase3/phase3_config.py`
- **Related ADRs:** [ADR-0190](decisions/0190-phase3-session-cap.md),
  [ADR-0070](decisions/0070-config-driven-phase3-parameters.md) (which sections are editable)

**Motivation / context.** The session cap (`enabled` / `max_trials` /
`max_minutes`) is a per-protocol setting and was deliberately put with the
hand-edited `sequence` params, shown read-only in the tab. If the cap starts
being tuned between sessions (e.g. a shorter clock for a slow rat, or switched
off for a probe day) the JSON round-trip becomes friction.

**Sketch of approach.** Add three fields to the tab (like Pulse / Max top-ups),
overlay them in `_publish_snapshot` -> `_current_session_cap()`, and fold the
section into `_collect_live_config` (which builds the bundle's copy since
ADR-0243 replaced save-on-arm) so the per-session `config/phase3.json` snapshot
still reflects what the session ran under.

**Evaluation / acceptance.** A cap edited in the tab is what the next Start
arms with, is validated on Save, and lands in the header / manifest / summary
exactly as the file-edited value does today.

**Effort / risk.** Small. Risk: making a scientific parameter fat-fingerable
mid-session - the reason it is read-only now; consider gating the fields behind
the same "hand-edit" posture as the tones unless the cohort protocol calls for
per-session changes.

**Open questions.** Should `water_at_chance_fraction` be editable too (it
changes every rat's reward volume)? Probably not.

**ADR needed?** Yes - it moves a parameter across the ADR-0070 editable /
file-only line.

### FW-0071: Per-day daily-water target override

- **Status:** Proposed
- **Date added:** 2026-09-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/records/animals.py`,
  `host/tmaze/core/records/daily_log.py`, `host/tmaze/ui/phase3_controller.py`
  (`_resolve_reward_pulse`)
- **Related ADRs:** [ADR-0191](decisions/0191-per-animal-reward-volume-from-daily-water.md),
  [ADR-0076](decisions/0076-daily-husbandry-table-source-of-truth.md)

**Motivation / context.** ADR-0191 stores one stable `daily_water_ml` per animal
in `animals.json`. A rat's need can change with weight trajectory (a rat under
90 % baseline may be given more), and the daily husbandry row is where that
day's decision is already recorded. A per-day override would let the reward
volume follow the day's target without editing the roster.

**Sketch of approach.** An optional `water_target_ml` column in `daily_log.csv`
(schema v5); `_resolve_reward_pulse` consults today's row for the animal first,
then falls back to `animals.json`. Record the source token
(`daily_log.csv:water_target_ml`) in the header / manifest like the others.

**Evaluation / acceptance.** With a row set for today the armed width follows
it; without one the ADR-0191 behaviour is unchanged; the provenance names the
source.

**Effort / risk.** Small-moderate (a records schema bump + the Excel builder in
the resources repo). Risk: two places to look for "the target" - keep the
priority explicit and visible in the tab readout.

**Open questions.** Is a per-day target a husbandry decision (daily log) or a
protocol decision (roster)? Decide with the PI before adding the column.

**ADR needed?** Yes (records schema + priority order).

### FW-0072: Per-animal session-cap overrides

- **Status:** Proposed
- **Date added:** 2026-09-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/records/animals.py`,
  `host/tmaze/core/phase3/session_cap.py`, `host/tmaze/ui/phase3_controller.py`
- **Related ADRs:** [ADR-0190](decisions/0190-phase3-session-cap.md),
  [ADR-0186](decisions/0186-per-animal-cue-side-mapping.md) (the override pattern)

**Motivation / context.** The cap is global (120 trials / 45 min). Rat 602 runs
at ~2 trials/min, so its sessions are ended by the clock near 90 trials while
600/601 reach the trial limit in 25-45 min - the same cap gives 602 fewer
opportunities (and, under ADR-0191, less earned water even on a perfect day).
Accepted knowingly for now; if it matters, the fix is per-animal.

**Sketch of approach.** Optional `session_cap` overrides per animal in
`animals.json` (`max_trials`, `max_minutes`; null = use `phase3.json`),
resolved at arm like the cue mapping; the reward rule keeps using the animal's
own `max_trials` so the 50 %-of-day property holds per animal. Header / manifest
/ summary already record the resolved cap.

**Evaluation / acceptance.** A per-animal cap is what the session runs under and
is what the provenance says; unset animals are unchanged.

**Effort / risk.** Small. Risk: divergent session lengths across animals
complicate cross-animal comparison of within-session effects (sated/fatigue).

**Open questions.** Cap on trials only, or both? Should a longer clock for 602
come with the same 120 trials (more time) or fewer trials (same time)?

**ADR needed?** Yes.

### FW-0073: Stamp the real animal id into the video sidecar

- **Status:** Done (2026-12-04, [ADR-0240](decisions/0240-camera-close-sync-and-cpu-affinity.md):
  `start_recording(animal=...)`, passed by the Session controller)
- **Date added:** 2026-09-24
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/camera_view.py` (`start_recording`),
  `host/tmaze/ui/session_controller.py` (its caller)
- **Related ADRs:** [ADR-0204](decisions/0204-in-bundle-integrity-audit.md)
  (the audit that found it), [ADR-0048](decisions/0048-host-session-orchestration-and-manifest.md)

**Motivation / context.** Every video sidecar recorded so far (148 sessions)
has `# animal: animal`. `camera_view` fills the header from `self._animal_id`,
which it only learns from a firmware `ANIMAL` line the rig no longer sends; the
animal is now entered at Session Start and never passed to the camera. The
fallback string `"animal"` is written instead. The session id in the same
header is correct, so no data is misrouted, but the sidecar can't vouch for its
animal on its own and the bundle audit has to skip that field.

**Sketch of approach.** Add an `animal` argument to
`CameraView.start_recording` next to `session_id`, and pass the resolved
animal from the Session controller. Write it to the header (keep the old
fallback only for a bare Record-button recording). Past sidecars stay as they
are; the manifest holds their animal.

**Evaluation / acceptance.** A new session's sidecar header names its animal;
`bundle_audit` then checks it (drop the placeholder skip once no new bundle
carries it, or keep it for the old ones).

**Effort / risk.** Small. It changes code the rig loads at runtime, so land it
between sessions and check one recording afterwards.

**ADR needed?** No (a bug fix; reference ADR-0204).

### FW-0075: Beam-break agreement for an offline run

- **Status:** Proposed (top priority of the evaluation items)
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/tools/maze_state_validate.py`,
  `host/tmaze/core/maze_state.py`, `host/tmaze/tools/offline_track.py`
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md),
  [ADR-0025](decisions/0025-maze-state-module.md)

**Motivation / context.** The beam-break sensors are an independent record of
where the rat was, so they are the best available check on a track. The operator
named this the most important evaluation for judging tracker settings and
changes.

**Sketch of approach.** Replay the offline CSV through `maze_state` with the
bundle's `config/zones.json`, align its zone entries with the bundle's serial
`S,<i>` beam edges (as `maze_state_validate` already does for a track log), and
report per-beam match rate, signed latency and false transitions. Write it into
the run's `.json` summary (or a sibling file) so two runs can be compared.

**Evaluation / acceptance.** On a session with good live tracking, the live
sidecar and an offline run score similarly; a deliberately bad `--set` scores
worse.

**Effort / risk.** Medium. Risk: serial beam polarity before firmware proto v8
(ADR-0164).

**Open questions.** Which serial file and clock to align on for older bundles.

**ADR needed?** Probably (metric definition).

### FW-0076: Overlay snippet export from the offline tracker

- **Status:** Proposed
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** new pure "overlay plan" core + a `vision/` drawing shell,
  `host/tmaze/tools/offline_track.py` (or a sibling tool)
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md);
  `drieu_lab_analysis` ADR-0158 (the cue/reward overlay rules)

**Motivation / context.** Short MP4 clips with the tracking drawn on top, to see
where the tracker is weak and to share task demos. The analysis repo's
`render_overlay` already makes task-demo clips, but it can only show the saved
centroid. The diagnostic layer needs the full tracker result on each frame,
which only exists while the tracker runs. The operator decided the rig becomes
the single owner of overlay clips (task layer included); see FW-0078.

**Sketch of approach.** Port, don't import (neither repo depends on the other's
code), from `render_overlay` / `video_overlay`:
- clip selection by inclusive trial range or by a time window from the session
  anchor, plus padding (the `select_clip_rows` idea); trial times from the rig's
  own `core/phase3/phase3_log_reader.py`;
- seek to the clip start with a sequential fallback and `--no-seek`, then
  `iter_track(warmup_frames=...)` so the tracker is locked on;
- H.264 via PyAV (already a rig dep): `--crf` (default 28), `--preset`,
  `--scale` rounded to even dimensions, yuv420p; names like
  `<id>_offline_<tag>_trials12-15.mp4`;
- a pure per-frame overlay plan + a thin drawing shell (the `video_overlay` /
  `render_overlay` split).

Layers, chosen with `--layers task,diag,zones,mask`:
- `diag`: blob contour, rejected candidates, raw vs smoothed centroid, ROI,
  and a state/confidence/frame/time panel in drop-shadowed text;
- `mask`: binary-mask inset;
- `zones`: zone outlines (`draw_zone_overlay`) + the track trail (`draw_overlay`
  / `get_path`);
- `task`: the ADR-0158 rules - stem lit in the cue colour from cue-on to cue-off
  (capped at choice time), trial number + cue caption ("HIGH tone: Left"),
  choice and outcome text once scored, a choice zone lit only when the rat
  enters it (using the offline track), and the reward droplet for 1.5 s from
  `reward_cmd_iso`. Zones from `config/zones.json` via `maze_state.ZoneMap`;
  fills with OpenCV blending, text with Pillow.

**Evaluation / acceptance.** Pure tests of the plan on the golden fixture;
a rendered clip of a known trial shows the cue, choice, and reward at the right
frames.

**Effort / risk.** Medium-large; ship the diagnostic layer and the task layer as
separate commits.

**Open questions.** Default warm-up length for clips.

**ADR needed?** Yes (overlay ownership moves to the rig; supersedes analysis
ADR-0158 there via FW-0078).

### FW-0077: Further offline tracker evaluation

- **Status:** Proposed
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/offline_track.py`, `host/tmaze/tools/`
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md)

**Motivation / context.** Beyond beam agreement (FW-0075), the operator wants
to see where the tracker is strong and weak and where video quality is the
bottleneck.

**Sketch of approach.** (a) Per-run stats in the summary: confidence
distribution, lost/coasting episodes with start time and length. (b) A/B
comparison of two runs on the same video (live vs offline, or setting X vs Y):
per-frame distance, frames where only one tracks. (c) Per-frame video-quality
indicators (brightness, sharpness/blur, contrast) to line up with tracking
failures.

**Evaluation / acceptance.** Known-bad stretches show up as episodes; a
synthetic blurred clip lowers the sharpness indicator.

**Effort / risk.** Medium, in small independent pieces.

**ADR needed?** Only if a metric choice is non-obvious.

### FW-0078: Retire the analysis repo's render_overlay

- **Status:** Blocked (on FW-0076)
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `drieu_lab_analysis/src/tmaze_analysis/{render_overlay,video_overlay}.py`,
  their tests, the analysis README/AGENTS
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md);
  `drieu_lab_analysis` ADR-0158

**Motivation / context.** Once the rig's snippet export has the task layer
(FW-0076), the same overlay rules would otherwise live in two repos and could
drift apart. The operator chose the rig as the single owner.

**Sketch of approach.** Delete the two modules (or reduce `render_overlay` to a
message pointing at the rig tool), supersede analysis ADR-0158 with a new ADR
there, and check the progress notebook and any demo-video workflow.

**Evaluation / acceptance.** Analysis tests pass; no notebook imports the
removed modules.

**Effort / risk.** Small.

**ADR needed?** Yes, in the analysis repo.

### FW-0079: Snapshot the blocker model into the bundle

- **Status:** Done (2026-12-07, WP-3C4; extends ADR-0072, no ADR): Session
  Start copies the loaded/saved blocker as `config/blocker_model_<name>.npz`
  and `offline_track.resolve_settings` prefers it (source `bundle`). A blocker
  finished and never saved has no file to copy (see FW-0095)
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/experiment_control.py`
  (`gather_config_inputs`), `host/tmaze/ui/tracker_view.py` (an
  `active_blocker_model_path()`),
  `host/tmaze/core/offline_track.py` (prefer the snapshot)
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md),
  [ADR-0072](decisions/0072-per-session-config-snapshot.md),
  [ADR-0034](decisions/0034-parallel-blocker-tracking.md)

**Motivation / context.** Sessions save the rat model into `config/` but not the
blocker model, so an offline run replays whatever blocker model is current
(`FALLBACK_BLOCKER_MODEL_NAME`), not necessarily the one used that day.

**Sketch of approach.** Track the loaded blocker model's path in the Tracking
tab; add it to the config snapshot as `blocker_model_<name>.npz`; have
`resolve_settings` prefer it over the fallback.

**Evaluation / acceptance.** A new bundle contains the blocker model, and an
offline run's summary lists it with source `bundle`.

**Effort / risk.** Small; it touches code the rig runs at Start, so land it
between sessions.

**ADR needed?** No (extends ADR-0072).

### FW-0080: Register rat should forget the loaded model path

- **Status:** Done (2026-12-07, WP-3C4; a bug fix under ADR-0072): the tab
  remembers which model object each file describes and reports the path only
  while the tracker still holds that object. A finished registration (rat or
  blocker) therefore drops it, and one that captured nothing keeps it. The
  Start-time warning for an unsaved model moved to FW-0095
- **Date added:** 2026-10-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/tracker_view.py` (`_toggle_register`,
  `active_model_path`); read by `ui/experiment_control.py` (`gather_config_inputs`)
- **Related ADRs:** [ADR-0072](decisions/0072-per-session-config-snapshot.md),
  [ADR-0213](decisions/0213-offline-workbench-hosts-the-tracking-tab.md)

**Motivation / context.** Found while building the offline workbench. The tab
remembers the path of the last model loaded or saved; "Register rat" replaces
the tracker's model but does not clear that path. So after Load model ->
Register rat, `active_model_path()` still names the loaded file and Session
Start copies THAT file into the bundle's `config/` - the snapshot no longer
matches the model that tracked the session (and an offline replay uses the wrong
one). The workbench is not affected: it tracks the model's origin itself through
the tab's `on_event` callback.

**Sketch of approach.** In `_toggle_register`, when finishing a registration,
set `self._model_path = None` (the model now exists only in memory, as after
`_finish_blocker`). Optionally warn at Session Start when the model is unsaved.

**Evaluation / acceptance.** A tab test: load a model, register, finish ->
`active_model_path()` is None.

**Effort / risk.** One line plus a test, but it changes what the rig snapshots
at Start, so land it between sessions.

**ADR needed?** No (a bug fix under ADR-0072).

### FW-0081: Head points in the offline re-track

- **Status:** Proposed
- **Date added:** 2026-10-19
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/vision/offline_tracker.py` (`CSV_COLUMNS`, the
  per-frame writer), `host/tmaze/tools/offline_track.py` (a `--head` option),
  `host/tmaze/vision/head_live.py`, `host/tmaze/core/head_columns.py`; the
  analysis mirror's offline-track reader
- **Related ADRs:** [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md),
  [ADR-0219](decisions/0219-learned-head-point.md),
  [ADR-0220](decisions/0220-record-head-points.md)

**Motivation / context.** ADR-0220 records the learned head points only in the
LIVE camera sidecar, and only for sessions run with head tracking on. Older
sessions, and sessions run with it off, could get head points by re-tracking
the video offline, and a retrained model (rats 601 / 602) could be re-applied
to old sessions the same way.

**Sketch of approach.** `offline_tracker` already drives a `RatTracker` frame by
frame: call `set_head(LiveHead.load(path))` when asked, append
`head_columns.HEAD_COLUMNS` (via `head_row`) after the existing columns, and
write the `head_columns.header_fields` lines into its `#` header. Keep the
columns off by default so existing offline files are unchanged.

**Evaluation / acceptance.** On a session recorded with head tracking on,
the offline head columns match the live ones (allowing for the live sidecar's
track staleness, ADR-0040). A test on the golden or a synthetic video.

**Effort / risk.** Small; the offline file is mirrored in the analysis repo, so
its reader needs the same column list.

**ADR needed?** Probably not (extends ADR-0220 to the offline file).

### FW-0083: Give the slow AM cue enough time in the cue zone

- **Status:** Proposed
- **Date added:** 2026-10-20
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/zones.json` (cue-zone polygon), `core/phase3/*` /
  `ui/phase3_controller.py` (if a minimum cue time is enforced instead),
  `drieu_lab_analysis` `cue_latency` (the measurement)
- **Related ADRs:** [ADR-0221](decisions/0221-am-noise-cue-live-synthesis.md),
  [ADR-0222](decisions/0222-phase3-cue-type-per-session.md),
  [ADR-0045](decisions/0045-vision-cue-zone-gate.md),
  [ADR-0108](decisions/0108-cue-zone-dwell-readout.md)

**Motivation / context.** The AM-noise cue starts silent and swells; at 2 Hz its
first loudness peak comes ~250 ms after onset, and the rats recently crossed the
cue zone in about a second. A rat running fast may reach the choice point having
heard less than one full cycle of the slow cue, while the 32 Hz cue is clear
within ~100 ms - so the two cues would not be equally identifiable.

**Sketch of approach.** First measure: in AM sessions, the distribution of
cue-on -> choice time (the ADR-0108 dwell, and `cue_latency` in the analysis
repo) split by FAST / SLOW. If many SLOW trials end before ~0.5 s, either move
the cue-zone start earlier along the stem (a `zones.json` edit, no code) or
start the cue earlier in the trial. Changing geometry for AM sessions only
would need a per-stimulus zone, which is more code; try the shared change first.

**Evaluation / acceptance.** After the change, nearly all SLOW-cue trials give
at least one full 2 Hz cycle (500 ms) before the choice, and tone-session dwell
is not made worse.

**Effort / risk.** Small if it is a zone edit; the risk is changing the task
for the tone rats too, so record it in the experiment timeline.

**ADR needed?** Yes if the zone or cue timing changes (a deliberate task value).

### FW-0084: Neutral cue A / cue B names across both repos

- **Status:** Proposed
- **Date added:** 2026-10-20
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `core/phase3/trial_sequence.py` (`HIGH` / `LOW`),
  `phase3_log.py` (cue columns + header), `core/records/animals.py` +
  `os_code_t_maze_resources/records/animal/animals.json` (`high_tone_is_left`),
  `phase3_config.py`, every UI label; in `drieu_lab_analysis`: `phase3_format`
  tokens, `bundle_reader`, strategy / alternation modules, the MATLAB copy
- **Related ADRs:** [ADR-0222](decisions/0222-phase3-cue-type-per-session.md),
  [ADR-0186](decisions/0186-per-animal-cue-side-mapping.md)

**Motivation / context.** ADR-0222 kept the stored cue names `HIGH` / `LOW`
and read `HIGH` as "the FAST rate" in AM-noise sessions, with FAST / SLOW shown
only on screen. That works, but the data now names a tone even when no tone
played, and a future cue pair (e.g. a different noise band) would stretch it
further.

**Sketch of approach.** Introduce neutral cue identities `A` / `B` with a
per-stimulus description of what each is (A = 8 kHz tone or FAST AM, ...), and a
per-animal `cue_a_is_left` replacing `high_tone_is_left`. Bump the trial-CSV
proto and bundle format; readers in both repos map old `HIGH` -> `A`,
`LOW` -> `B` so old sessions keep working. Land the analysis mirror in the same
change.

**Evaluation / acceptance.** Old and new bundles load to the same tidy frames;
golden fixture regenerated; all accuracy/strategy results unchanged on old data.

**Effort / risk.** Large and cross-repo; the main risk is a missed
`HIGH`/`LOW` comparison silently scoring nothing. The user plans to handle this
in a dedicated change.

**ADR needed?** Yes - a vocabulary and format change in both repos.

### FW-0086: Check whether Windows power throttling slows the rig GUI

- **Status:** Proposed
- **Date added:** 2026-10-20
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `ui/experiment_control.py` (process start-up), the camera
  tab's `track: <avg>/<peak> ms` readout
- **Related ADRs:** [ADR-0224](decisions/0224-dlc-live-head-preview.md), ADR-0040

**Motivation / context.** Windows 11 slowed the windowless DLC-Live helper
(48 ms instead of ~20 ms per crop at 25 fps) until it opted out of power
throttling ("EcoQoS"). The rig GUI could be throttled the same way when its
window is minimised or behind another program during a session; in offline
replays the tracker's time varied 3-6 ms between runs.

**Sketch of approach.** Watch the camera tab's track ms (and the grab/encode
counters) with the GUI in front, behind another window, and minimised. If it
rises, call the same `SetProcessInformation` opt-out
(`tmaze.tools.dlc_head_server.no_power_throttling`) at GUI start-up.

**Evaluation / acceptance.** Track ms the same in all three window states.

**Effort / risk.** Small.

**ADR needed?** Only if the GUI opts out (a process-wide setting).

### FW-0087: Warn live when the camera starts losing frames

- **Status:** Proposed
- **Date added:** 2026-10-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `ui/camera_view.py` (`_net_token`, the status line,
  `_refresh_transport_stats`), a small pure rate check in `core/`
- **Related ADRs:** ADR-0147 (transport stats), ADR-0040, ADR-0224

**Motivation / context.** In `602_20261021_142829` the camera lost 541 frames,
all "incomplete": GigE packets went missing and the driver waited ~320 ms for
resends before giving up on each frame. That was ~60 frames per 30 s in the first ten
minutes, against 33-65 per whole session the day before. The operator saw only
the fps number wobbling, the video stuttering and tracking dropping on the
midstem, and had to guess the cause. The status line already shows a tiny
cumulative `net: <resends>r/<underruns>u` token and the hover tooltip shows the
full Basler counters, but neither says "this is happening now". The losses
stopped when a browser on the rig PC was closed. An idle browser with the
20 MB dashboard open did not reproduce it (9 incomplete frames in 3 min vs 2
in 2 min without), so the trigger is not yet known.

**Sketch of approach.** A pure helper that takes the incomplete-frame count
(and resend count) sampled once a second and returns a level (ok / warn / bad)
from the rate over the last ~30 s (e.g. warn at > 2 lost frames per 30 s, bad
at > 10). The camera tab colours the status line / shows a short banner
("camera losing frames: N in the last 30 s - close other programs") while
the rate is high, and the moment it starts is written to the session notes as
an `auto:` note so analysis can find it.

**Evaluation / acceptance.** Replay the 2026-10-21 counters: the warning would
have shown within ~30 s of 602's session start and cleared at ~14:38; it stays
silent on the 2026-10-20 sessions.

**Effort / risk.** Small; display + one auto note.

**ADR needed?** Yes, for the thresholds.

### FW-0088: Give the rig's head direction the analysis convention

- **Status:** Proposed
- **Date added:** 2026-10-21
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `core/head_columns.py` (`head_dir_deg`), `tools/head_point_eval.py`,
  `tools/train_head_net.py` (angle reports), the bundle `format_version`, and
  `drieu_lab_analysis`'s reader
- **Related ADRs:** ADR-0219, ADR-0220, ADR-0226; `drieu_lab_analysis` movement_derivatives

**Motivation / context.** The sidecar's `head_dir_deg` (ADR-0220) is in image
axes: 0 = image right, 90 = image DOWN (clockwise on screen, because image
rows count downward). The `movement_derivatives_v1` pipeline in
`drieu_lab_analysis` reports head direction the way the analysis reads
it: counter-clockwise as seen on the video, 0 = along the stem from the hub
toward the junction (the analysis repo's `stem_axis`), -180..180. Two
conventions for the same quantity invite sign and offset mistakes when
someone compares the live value with the offline one.

**Sketch of approach.** Add a second sidecar column (`head_dir_stem_deg`) in
the analysis convention, computed from the session's `landmarks.json` stem
axis. Keep `head_dir_deg` unchanged for old bundles, bump `format_version`,
and document both in the glossary's "Head direction" entry. Alternatively
convert only at read time in the analysis repo and leave the rig as is.

**Evaluation / acceptance.** On a session with both, the live
`head_dir_stem_deg` and the offline `movement_derivatives_v1` head direction
agree to within the head network's angle error (`train_head_net`'s test
table) on frames where both are valid.

**Effort / risk.** Small code; the risk is a format change that both repos
must take together.

**ADR needed?** Yes (format change).

### FW-0089: Check the head-driven task against recorded sessions

- **Status:** Proposed
- **Date added:** 2026-10-22
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `drieu_lab_analysis`: a reader for `<session>_dlc_head.csv`,
  `tmaze_analysis.cue_latency` (its replay of the cue rule); rig: `host/dlc_head.json`
  (`task_max_lag_frames`, `task_hold_s`)
- **Related ADRs:** [ADR-0230](decisions/0230-dlc-head-as-task-position.md),
  [ADR-0224](decisions/0224-dlc-live-head-preview.md), analysis ADR-0166 (cue latency)

**Motivation / context.** ADR-0230 lets the head centre drive the task, and
FW-0085's offline half was deferred: nobody has yet compared, on real
sessions, where the head and the CoM enter each zone, or checked how often the
CoM fallback is used. The analysis repo's `cue_latency` replays the cue rule
from the CoM, so on a head-driven session it would replay the wrong point.

**Sketch of approach.** In the analysis repo, read `_dlc_head.csv` (join on
`cam_block_id`) and the sidecar's `task_src` / `task_x` / `task_y`. Per
session: the share of frames per source, the time and distance between head
and CoM zone entries, and the cue-onset latency relative to the head's entry.
Make `cue_latency` replay from `task_x` / `task_y` when `position_source` is
`dlc_head`. Tune `task_hold_s` / `task_max_lag_frames` if the fallback share or
the zone flicker is high.

**Evaluation / acceptance.** The replay reproduces the recorded cue frames on a
head-driven session as well as it does on CoM sessions.

**Effort / risk.** Medium, analysis-only; no change to the rig unless the
numbers argue for new defaults.

**ADR needed?** Only if the defaults change (in the rig) or the replay rule
changes (in the analysis repo).

### FW-0090: Feed rig-log notes into the analysis timeline

- **Status:** Proposed
- **Date added:** 2026-12-03
- **Author / Agent:** Agent (Cursor) on behalf of Ravi
- **Area / modules:** `drieu_lab_analysis`: `notebooks/phase3_timeline.json`,
  `tmaze_analysis.timeline`; rig: `core/records/rig_log.py`, resources
  `records/rig/rig_log.jsonl`; optionally `docs/notes/Bugs.md`
- **Related ADRs:** [ADR-0235](decisions/0235-rig-wide-notes-log.md),
  analysis repo's timeline conventions (its `AGENTS.md`)

**Motivation / context.** The rig log (ADR-0235) now records rig-wide changes
and bugs with the period they applied to, and the session registry counts the
notes in effect per session. The analysis repo keeps its own hand-curated
`phase3_timeline.json` of deliberate rig/task/procedure changes, each with
sources and an `evidence` tag. The two are filled in separately, so a change
written in the rig log can be missing from the timeline, or the timeline can
cite a recollection when a dated rig note exists.

**Sketch of approach.** A small analysis-side reader of `rig_log.jsonl` (plain
JSON Lines, so no `tmaze` import is needed) that lists notes not yet cited by
any timeline entry, so a human can promote the ones that matter. A promoted
entry cites the note id in its sources, anchors to the first session the
note's period covers (from the registry's `rig_note_ids`), and uses evidence
`notes`. Nothing is promoted automatically: the timeline stays curated.
Separately, consider a button in the Rig log tab that copies an open bug into
`docs/notes/Bugs.md` for the developers, or the reverse, if the two lists
start to drift.

**Evaluation / acceptance.** Every rig note in the `rig_hardware`,
`environment` or `procedure` categories is either cited by a timeline entry or
marked as not relevant, and the timeline test still validates the file.

**Effort / risk.** Small to medium. The risk is a second copy of the same fact
drifting; citing the note id rather than copying its text keeps one source.

**ADR needed?** Yes in the analysis repo, if its timeline gains a new source
type for rig notes.

### FW-0091: Log cue-side edits to the roster in the records change log

- **Status:** Proposed
- **Date added:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/records_manager.py` (`_roster_as_rows`)
- **Related ADRs:** [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md),
  [ADR-0186](decisions/0186-per-animal-cue-side-mapping.md),
  [ADR-0242](decisions/0242-animals-json-v5-and-forward-compatible-writer.md)

**Motivation / context.** A Roster save writes one line per changed cell to
`records_changes.csv` (ADR-0155). The rows it compares come from
`_roster_as_rows`, which lists id, aliases, date of birth and the two water
numbers but not `high_tone_is_left`. So a change to a rat's cue->side mapping,
which decides which tone means left, leaves no line in the change log. Found
while checking WP-1D0.

**Sketch of approach.** Add `high_tone_is_left` (as the same label the Roster
table shows) to `_roster_as_rows`. WP-1D already added `cohort` / `active` to
the same list (2026-12-05); the cue mapping is still the one roster field the
log misses. Optionally move the row-flattening into the `animals` core so the
list of logged fields sits next to `KNOWN_FIELDS`.

**Evaluation / acceptance.** A headless test: changing only a rat's cue mapping
produces one change-log line for that field.

**Effort / risk.** Small. No risk to the roster itself; the change log only
gains lines.

**ADR needed?** No.

### FW-0092: Repair the five Cohort 1 bundles with glued TONE_OFF lines

- **Status:** Proposed
- **Date added:** 2026-12-05
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** the serial captures `serial/serial_<id>.csv` of five
  archived bundles; whichever reader loads them (`host/tmaze/core/protocol.py`,
  `core/sync/`, and analysis code)
- **Related ADRs:** [ADR-0247](decisions/0247-firmware-line-truncation-and-flash-script.md),
  [ADR-0193](decisions/0193-firmware-proto-v9-nonblocking-ttl-twins-version.md)

**Motivation / context.** Before Reflash A1 (ADR-0247), once the Due's session
clock passed 2 h 46 min 40 s every `TTL,TONE_OFF` line lost its newline and the
next line was glued onto it, e.g. `10093348,TTL,TONE_OFF,110093420,S,5,1`. The
host could not parse the glued line, so the `TONE_OFF` twin and the event after
it (usually a beam edge) are missing from anything built from the raw capture.
A read-only scan of `Z:\Ravi\phase3_recordings` on 2026-12-05 found five
affected bundles, all rat 600 (249 glued lines):

- `600_20261002_153801`: 41
- `600_20261009_154659`: 40
- `600_20261014_164430`: 104 (the session started with the clock already past the limit)
- `600_20261015_162902`: 55
- `600_20261019_155908`: 9

Only the newline was cut, so nothing else is missing.

**Sketch of approach.** Do not edit the bundles in place. Either (a) teach the
offline reader to split a line right after `TONE_OFF,1` when what follows starts
with digits and a comma, or (b) write a repaired copy of each
`serial_<id>.csv` next to the original (with a note in the manifest), then
re-run `sync_fit` on those five bundles. Find candidates with the pattern
`TONE_OFF,1\d`.

**Evaluation / acceptance.** After repair, the five captures parse with zero
unparsed lines, each glued line becomes exactly two valid lines, and the
`TONE_OFF` count matches the `CUE,OFF` count in each bundle.

**Effort / risk.** Small. Risk is editing raw data by mistake; keep originals
untouched.

**ADR needed?** Only if option (b) changes the bundle layout.

### FW-0093: Repair the Rules tab's live non-stem reward probability control

- **Status:** Done - closed by
  [ADR-0281](decisions/0281-rules-tab-settings-switch.md) (WP-4M8d3): the
  Shaping row and its dead Apply button were removed; the editor's own
  `nonstem_reward_prob` box is the one control, and under "Settings from: Tab"
  it reaches the engine's trigger for the recording.
- **Date added:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/rules_view.py` (`_choice_rules`,
  `_current_nonstem_prob`, `_sync_nonstem_widget`, `_apply_nonstem_prob`),
  `host/tmaze/core/rules_engine.py` (`WellRewardWithExcursionRule`)
- **Related ADRs:** [ADR-0028](decisions/0028-probabilistic-phase-fade.md),
  [ADR-0068](decisions/0068-trigger-dispenser-well-reward-split.md),
  [ADR-0245](decisions/0245-rules-shaping-session-mode.md)

**Motivation / context.** The Rules tab's "Shaping" row has a spinbox and an
Apply button meant to lower the non-stem reward probability during a Phase 1
session, to fade Phase 1 into Phase 2a (ADR-0028). Since the well-reward rule
was split into a Trigger and a Dispenser (ADR-0068, commit `f6155d7`) the value
lives on the rule's inner trigger, but the tab still looks for it on the rule
itself (`hasattr(r, "nonstem_reward_prob")`), finds nothing, and so keeps the
spinbox disabled for every profile; Apply does nothing. The engine runs the
value saved in `rules.json`. Found while writing WP-1G-2's tests, 2026-12-06;
not seen on the rig. Workaround today: change `nonstem_reward_prob` in the
tab's rule editor and press Save, which rewrites `rules.json`, rebuilds the
rules and disarms them (so re-arm afterwards).

**Sketch of approach.** Give `WellRewardWithExcursionRule` a
`nonstem_reward_prob` property with a setter that passes through to its
trigger (as `armed` already does), so the tab's existing code works again. The
engine runs on its own thread; setting one float from the Tk thread is what the
tab did before the split. Each change is already written to the rule-event file
as `nonstem_prob_set`.

**Evaluation / acceptance.** A headless test: with a Phase 1 profile active the
spinbox is enabled and shows the file's value; Apply changes the value the
trigger uses and writes a `nonstem_prob_set` row; with Phase 2a active the
spinbox is disabled. A Rules session's manifest (`provenance.rules`,
ADR-0245) then shows the changed value at Start.

**Effort / risk.** Small. It changes how reward is given during a live session
when the operator uses the control.

**Owner note (2026-12-06).** The non-stem reward probability will likely not
be used in Cohort 2, and it is not known whether it will be used after that.
So this is deferred, not scheduled. If the fade is dropped for good, the other
way to close this entry is to remove the dead spinbox and Apply button from the
Rules tab instead of repairing them.

**ADR needed?** No (it restores ADR-0028's behaviour).

### FW-0094: Place a firmware-clock segment that has no clock-fit offset

- **Status:** Proposed
- **Date added:** 2026-12-06
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/sync/clockfit.py` (`fit_clock`,
  `apply_clock_fit`), `host/tmaze/tools/sync_fit.py` (`clock_fit_dict`),
  `examples/load_bundle_minimal.{py,m}`
- **Related ADRs:** [ADR-0251](decisions/0251-clock-fit-segment-bounds.md),
  [ADR-0209](decisions/0209-typical-drift-rate-for-short-sessions.md),
  [ADR-0184](decisions/0184-survive-a-mid-session-firmware-reset.md)

**Motivation / context.** After an Arduino reboot or mode switch the firmware
clock starts a new segment, and the clock fit gives each segment its own
offset, measured from LED blinks matched in that segment. A segment in which no
blink was matched (a few minutes after a late reboot, or a stretch with the
board out of view) gets no offset. `apply_clock_fit` then returns `None` for
its events, although the drift rate is shared and known. Found while building
WP-3C3, 2026-12-06. No recorded bundle has more than one segment yet.

**Sketch of approach.** For an unfitted segment, estimate its offset from the
host clock. Each serial line's host stamp, plus the session's measured host lag
(`fit.host_lag_median_s`, about 60 ms), maps firmware ms to host time, and the
sidecar's `host_unix_s` maps host time to camera ticks. Write this as a
separate `coarse_offsets` entry with its own uncertainty (the host stamps
jitter by tens of ms), mark those segments `fitted: false, coarse: true` in
`segment_bounds`, and have `apply_clock_fit` use it only when the caller asks
(`allow_coarse=True`).

**Evaluation / acceptance.** On a fitted multi-segment session, drop one
segment's pairs. The coarse offset should land within about 2 frames (80 ms) of
the real one. The examples should give the same numbers.

**Effort / risk.** Small to medium. The risk is a reader mixing coarse and
fitted times without noticing, so the default must stay "no answer".

**ADR needed?** Yes (a second, coarser kind of offset in the clock fit file).

### FW-0095: Keep an unsaved tracker model with the session

- **Status:** Proposed
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/session_controller.py` (Start),
  `host/tmaze/ui/experiment_control.py` (`gather_config_inputs`),
  `host/tmaze/ui/tracker_view.py` (`active_model_path`,
  `active_blocker_model_path`), `host/tmaze/vision/tracker.py`
  (`save_model`, `save_blocker_model`), `host/tmaze/core/offline_track.py`
- **Related ADRs:** [ADR-0072](decisions/0072-per-session-config-snapshot.md),
  [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md)

**Motivation / context.** Found in WP-3C4 (FW-0079 / FW-0080). Session Start
copies the rat and blocker models into `config/` only when they came from a
file. A rat registered (or a blocker finished) and never saved exists only in
memory, so the bundle gets no model at all. The offline re-tracker then falls
back to today's default model and only says so in a note, so a replay can use
a model the session never ran with.

**Sketch of approach.** Two options. (a) At Start, warn on the Session panel
when the tracker has a model with no file ("rat model not saved"). (b) At Start,
have the tracker write its in-memory model straight into `config/` (taking the
model under the tracker's lock, as `save_model` already does), named
`model_unsaved_<session>.npz`. (b) keeps the replay exact without asking the
operator to do anything.

**Evaluation / acceptance.** Register a rat without saving, start a `000`
session: the bundle holds the model (b) or the operator saw the warning (a),
and `offline_track` picks the bundle copy.

**Effort / risk.** Small; it touches Session Start, so land it between sessions.

**ADR needed?** Yes for (b) (Start writes a new kind of file); no for (a).

### FW-0096: List and clean up old bench / test runs

- **Status:** Proposed
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `<recordings base>\bench_tests\`,
  `host/tmaze/ui/session_controller.py` (Storage dialog), possibly a small
  `host/tmaze/tools/` program
- **Related ADRs:** [ADR-0254](decisions/0254-bench-test-run-switch.md),
  [ADR-0151](decisions/0151-recordings-folder-picker-and-low-disk-warning.md)

**Motivation / context.** Found in WP-2A. Bench / Test Runs are full bundles,
video included (several GB per run), written to `bench_tests\` beside the real
recordings. No tool lists that folder or removes old runs, so it grows on the
rig disk until the low-space warning fires. Ephys bring-up will add many runs.

**Sketch of approach.** A read-only listing first (size and date per bench run,
e.g. in the Storage dialog), then an explicit "delete bench runs older than N
days" action that asks before deleting and never touches `phase3_recordings`.
Deleting only folders whose manifest says `test: true` keeps a misplaced real
session safe.

**Evaluation / acceptance.** A test folder with old and new bench runs plus a
real bundle: only old `test: true` runs are offered for deletion.

**Effort / risk.** Small; deleting data needs a confirmation and a test.

**ADR needed?** Yes, if it deletes anything automatically.

### FW-0097: Reconnect the camera after it fails to open or is lost

- **Status:** Proposed
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/camera_view.py` (`_grab_loop`, the grab
  thread's start-up)
- **Related ADRs:** [ADR-0255](decisions/0255-visible-runtime-errors.md),
  [ADR-0147](decisions/0147-camera-source-drop-accounting-and-gige-tuning.md)

**Motivation / context.** From handover review `[A-09]`, deferred in WP-3B2.
When the camera cannot be opened (Pylon Viewer holding it, cable out) or the grab
loop ends on an unexpected error, `_grab_loop` returns and nothing tries again:
the camera stays down until Experiment Control is restarted. Since ADR-0255 the
operator at least sees it (red badge, `camera_open` ongoing fault), but must
still restart the program, which also restarts the tracker and loses its
in-memory state.

**Sketch of approach.** Run the open + grab in a retry loop: on failure wait a
few seconds (backing off), try again while not stopping, and keep the status
line saying "retrying". Never retry during a recording without saying so; a
recording whose camera vanished should end its video cleanly and leave a note.
`runtime_errors.resolve("camera_open")` already runs when grabbing starts.

**Evaluation / acceptance.** With Pylon Viewer holding the camera at launch,
closing the Viewer brings the preview back without a restart and the badge
clears; a headless test drives the loop with a fake camera that fails twice and
then opens.

**Effort / risk.** Medium: the grab thread owns the camera and the `.pfs`
reload; a retry must not race a recording start. Needs a rig check.

**ADR needed?** Yes (retry timing and what happens to a running recording).

### FW-0098: Expire the pending reward echo so a top-up can't stamp the prime

- **Status:** Done ([ADR-0307](decisions/0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md):
  only the prime's own ledger row, matched within 1 s, stamps `reward_cmd_fw_ms`)
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py` (`_pending_reward_ack_index`,
  `_process_reward_ack`), `host/tmaze/core/phase3/phase3_log.py` (`reward_acked`)
- **Related ADRs:** [ADR-0165](decisions/0165-firmware-clock-twins-for-cue-and-reward.md),
  [ADR-0256](decisions/0256-reward-echoes-and-legacy-folder.md),
  [ADR-0247](decisions/0247-firmware-line-truncation-and-flash-script.md)

**Motivation / context.** Found in WP-3B5 while checking `[A-22]`. After a prime
fires, the trial waits for the first reward echo to stamp `reward_cmd_fw_ms`. If
the prime's own echo never reaches the host (a line the Due dropped, counted in
`TXDROP` since ADR-0247), the trial keeps waiting, and its first lick top-up
echo, seconds later, stamps the prime's firmware time. `bundle_audit` accepts it,
because a real `REWARD` line exists at that time.

**Sketch of approach.** Remember the monotonic time the prime fired; in
`_process_reward_ack`, drop the pending index (leave the cell blank) if the echo
arrives more than about 1 s later. Optionally also match the echo's pulse width
to the prime's `prime_ms`.

**Evaluation / acceptance.** A wiring test: prime fires, no echo, a top-up echo
2 s later leaves `reward_cmd_fw_ms` blank; a normal echo within the window still
stamps it.

**Effort / risk.** Small. Touches the actuation thread's bookkeeping only.

**ADR needed?** Yes, short (the window value).

### FW-0099: Collect Start provenance before t0 or off the Tk thread

- **Status:** Proposed
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/session_controller.py` (`_start_session`,
  the `provenance.collect` call), `host/tmaze/core/provenance.py`
- **Related ADRs:** [ADR-0180](decisions/0180-provenance-block-in-the-session-manifest.md),
  [ADR-0256](decisions/0256-reward-echoes-and-legacy-folder.md)

**Motivation / context.** Found in WP-3B5 while checking the Start git calls.
`provenance.collect` runs two git commands (10 s timeout each) on the Tk thread
after t0 is taken and before the Phase 3 log and camera are bound to the
session. A slow or locked repo (antivirus scan, a git process left running)
would stall that window by up to 20 s; the session clock would already be
running while nothing records.

**Sketch of approach.** Either call `provenance.code_commit()` once at program
start (and again only if the tree could have changed), or call
`provenance.collect` before t0 and pass the result in. The firmware fields are
already back-filled later (`_backfill_firmware_provenance`).

**Evaluation / acceptance.** A wiring test with a slow fake `code_commit` shows
t0, the Phase 3 binding and the camera start are not separated by its delay.

**Effort / risk.** Small, but in `session_controller.py`, so reviewer chat.

**ADR needed?** Only if the commit is cached across sessions.

### FW-0100: Move the camera's IP, MAC and orientation into config

- **Status:** Proposed
- **Date added:** 2026-12-07
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/camera_view.py` (`CAMERA_IP`, `CAMERA_MAC`,
  `CAMERA_SERIAL`, `ORIENTATION`, the device picker, `_orient`),
  `docs/day0-setup.md`, `docs/config-reference.md`
- **Related ADRs:** [ADR-0258](decisions/0258-machine-local-overrides-and-day0.md),
  [ADR-0147](decisions/0147-camera-source-drop-accounting-and-gige-tuning.md)

**Motivation / context.** Handover review `[B-16]`, left out of WP-3D1. The
camera is chosen by a fixed IP (`192.168.3.3`) and MAC address written into the
code, and the image is rotated by a fixed `ORIENTATION = "rot180"`. A
replacement camera or a remounted one means editing Python. A swap is rare,
and the PC rebuild in `docs/day0-setup.md` keeps the same camera, so this was
not needed for the handover.

**Sketch of approach.** A small tracked `host/camera.json`
(`ip`, `mac`, `serial`, `orientation`) read once at start-up, with the current
values as defaults when the file is absent. Orientation changes what is
recorded, so it belongs in the tracked file (and the bundle snapshot), not in
`machine_local.json`. Report a broken file through `config_problems`
(ADR-0243).

**Evaluation / acceptance.** A test loads each orientation and an unknown
value (refused, default kept); with the file absent the camera opens exactly
as today; a dry run with animal `000` records the orientation in the bundle.

**Effort / risk.** Small, but `camera_view.py` runs during every session:
dry run before the gate.

**ADR needed?** Yes (a new tracked config file and its place in the snapshot).

### FW-0101: Note a quick untick and re-tick of Arm during a recording

- **Status:** Obsolete. Start is the only activation; use Pause and Resume
  during recording (ADR-0299, ADR-0301).
- **Date added:** 2026-12-08
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py` (`_process_frame`,
  the within-poll branch; `_resume_after_reopen`)
- **Related ADRs:** [ADR-0210](decisions/0210-operator-rearm-vs-gate-flicker.md),
  [ADR-0262](decisions/0262-cap-clock-belongs-to-the-run.md)

**Motivation / context.** Found in WP-4M1 (owner: record it, don't fix now).
During a recording, an untick and re-tick of **Arm Phase 3** that the actuation
thread sees (the gate closes, then reopens) resumes the run and writes an
`auto:resume` note, plus a warning when seed / sequence / reward / cue-type
edits were not applied (ADR-0210). If both clicks land inside one 100 ms Tk
poll, the gate never looks closed: since ADR-0262 the run still resumes (the
untick count is synced), but no note and no warning are written, so an edit the
operator meant to apply is silently ignored.

**Sketch of approach.** In the within-poll branch, while recording, call the
same note/warning code as `_resume_after_reopen` (without its reclaim of the
DAC and per-trip reset, since the gate never closed), or factor the note part
out of it.

**Evaluation / acceptance.** A wiring test: during a recording, change the seed,
untick and re-tick with no frame between, feed a frame; one `auto:resume` note
naming the unapplied settings.

**Effort / risk.** Small; actuation-thread code in the cued task, so a review
chat.

**ADR needed?** No (extends ADR-0210's existing behaviour to one more path).

### FW-0102: Summary and bundle checker for a recording that contains a Restart

- **Status:** Not needed (owner, 2026-12-17;
  [ADR-0311](decisions/0311-count-repeated-trials-once-in-the-registry.md)):
  Restart was removed (ADR-0298) and a read-only scan of the live recordings
  and archive found it only in the two ignored test runs
  (`000_20260727_132752`, `123_20260727_104048`). Kept so references resolve.
- **Date added:** 2026-12-09
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_summary.py`,
  `host/tmaze/core/session/task_summary.py` (`phase3_summary_kwargs`; the
  Phase 3 tab's `summary_inputs` since ADR-0265),
  `host/tmaze/core/session/bundle_audit.py` + `bundle_audit_inputs.py`
- **Related ADRs:** [ADR-0058](decisions/0058-rig-view-trial-control-buttons.md),
  [ADR-0262](decisions/0262-cap-clock-belongs-to-the-run.md),
  [ADR-0244](decisions/0244-session-metadata-contract.md)

**Motivation / context.** Found in the WP-4M1 review. A Restart during a
recording starts a new trial file (`phase3_<id>_r1.csv`, ...). Since ADR-0262
the summary's water figures (`estimated_water.ul` / `.pulses`, `water_target`)
count the whole recording, but its cued-task block (trials, accuracy, bias,
`rewarded`, `topups`) still describes only the last run, and the bundle
checker reads only the first file (`phase3_<id>.csv`). So for such a bundle
the checker's "summary vs trial CSV" and "serial vs expected" pulse checks
compare different runs and report errors that are not real.

**Sketch of approach.** Have the checker read every `phase3_<id>*.csv` in
`task/` and sum their rows; decide with the owner whether the summary should
also report the earlier runs' trials (per run, or summed).

**Evaluation / acceptance.** A test bundle with one Restart: the checker
reports no reward-count errors when the pulses match across both files.

**Effort / risk.** Medium; offline code only (no rig behaviour).

**ADR needed?** Yes if the summary's trial counts change meaning.

### FW-0103: Refuse a cued reward volume without a measured curve

- **Status:** Done - implemented in
  [ADR-0270](decisions/0270-phase3-refuses-a-volume-without-a-measured-curve.md)
  (WP-4G12, 2026-12-10): Phase 3 refuses the tick of Arm for a roster volume
  (`reward_ul` or `daily_water_ml`) with no measured curve, or one the curve
  turns into no time above 0 ms. The summary's water estimate is NOT flagged:
  the owner chose to leave the summary unchanged.
- **Date added:** 2026-12-09
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py`
  (`_resolve_reward_pulse`), `host/tmaze/core/reward/reward_volume.py`,
  `host/tmaze/core/session/session_summary.py` (water estimate)
- **Related ADRs:** [ADR-0091](decisions/0091-reward-volume-curve-per-liquid.md),
  [ADR-0191](decisions/0191-per-animal-reward-volume-from-daily-water.md),
  [ADR-0263](decisions/0263-shaping-reward-in-microlitres.md)

**Motivation / context.** Found while doing WP-4M2. When the exact (port,
liquid) has no measured rows in `reward_calibration.csv`, the volume lookup
falls back silently to another liquid's curve or to a built-in point. Shaping
now refuses to arm in that case (ADR-0263), but the cued task still converts
the rat's `reward_ul` on the fallback, and the summary's water estimate uses
it too, so a session run with water or a new liquid would get, and report, a
volume nobody measured. Today only 10% sucrose is used, so nothing is wrong yet.

**Sketch of approach.** In `_resolve_reward_pulse`, check
`reward_volume.has_measured_curve(port, liquid)` before converting a volume,
and refuse the arm with the same message as the Rules tab. Mark the summary's
water estimate as "unmeasured curve" in that case.

**Evaluation / acceptance.** A test arming Phase 3 with the Reward field on
water and a roster `reward_ul`: the arm is refused; with sucrose it is not.

**Effort / risk.** Small; changes what Phase 3 accepts, so it needs the owner's
agreement and an ADR.

**ADR needed?** Yes.

### FW-0104: Lock the Reward field once a task is armed

- **Status:** Done for the Reward field by
  [ADR-0306](decisions/0306-declare-the-liquid-in-each-reward-valve.md): the
  field is replaced by the Task tab's valve grid, a change refreshes the
  preview and the grid is locked from Start to Stop. The Animal ID box note
  added 2026-12-10 below is still open.
- **Date added:** 2026-12-09
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/session_controller.py` (Reward field),
  `host/tmaze/ui/rules_view.py`, `host/tmaze/ui/phase3_controller.py`
- **Related ADRs:** [ADR-0263](decisions/0263-shaping-reward-in-microlitres.md),
  [ADR-0248](decisions/0248-reload-roster-and-calibration-at-arm.md)

**Motivation / context.** Found while doing WP-4M2. The rules (and Phase 3)
size the reward for the liquid in the Session panel's Reward field when they
are armed. The field stays editable afterwards, during a recording too, so the
liquid recorded for the session can differ from the one the reward was sized
for. Start does not check it.

**Sketch of approach.** Either refuse Start when the Reward field's liquid
differs from the one the armed task sized for (as for the rat, ADR-0263), or
disable the field while a task is armed or a session is recording.

*Added 2026-12-10 (WP-4G12, ADR-0270):* Phase 3 now keeps the reward it
sized at arm and warns on its reward line when the Reward field changes
afterwards. A related gap of the same kind: the Animal ID box is not locked
during a recording either, so if it is edited and the operator then presses
Restart or re-ticks Arm, the new run takes the cue side (and, at a re-tick,
the roster reward) of the rat now in the box. Locking the box while a session
records would close it; WP-2C's Start check covers only Start.

**Evaluation / acceptance.** A test that arms, changes the Reward field and
presses Start: Start refuses (or the field cannot be changed).

**Effort / risk.** Small; operator-visible, so it needs the owner's choice.

**ADR needed?** Yes.

### FW-0105: Rename Free Roam now that it is the only mode in use

- **Status:** Proposed
- **Date added:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** screen words: `host/tmaze/ui/experiment_control.py`
  (Training mode bar, `MODE_LABELS`), `host/tmaze/ui/rules_view.py` and
  `host/tmaze/ui/phase3_controller.py` (gate lines),
  `host/tmaze/core/session/session_start.py` (Start refusals),
  `host/tmaze/ui/tooltip_text.py`, `docs/operator-runbook.md`,
  `docs/glossary.md`, `docs/how-tracking-and-rules-work.md`, `CONTRIBUTING.md`
  (guideline 8 lists "Free Roam" as shared vocabulary). Serial-line words:
  `firmware/cue-guided-task/` (`MODE,FREE` command, `MODE,FREEROAM` report),
  `firmware/PROTOCOL.md`, `FREEROAM_TOKENS` in `session_start.py`
- **Related ADRs:** [ADR-0009](decisions/0009-runtime-training-modes-and-logging.md)
  (the two modes), [ADR-0046](decisions/0046-host-owned-phase3.md) (the PC
  runs the task), [ADR-0239](decisions/0239-excursion-labels-weight-before-t0-safe-shutdown.md)
  (Full task button removed), [ADR-0264](decisions/0264-guards-shared-by-the-task-tabs.md)
  (one list of the words). Related backlog item:
  [FW-0068](#fw-0068-remove-the-deprecated-firmware-full-task)

**Motivation / context.** Raised by the owner on 2026-12-10, during WP-4G1.
"Free Roam" was named when the rig had two kinds of session: the rat roaming
freely, and the firmware running the task ("Full task"). The PC now runs every
task and Full task is no longer offered, so the name describes a use that is
gone. What the button does today is restart the Due's session and clock, and
what the `MODE` report does is tell the PC the Due has done so and is not
running its own task. Both task tabs still refuse to give reward until that
report is seen, because the firmware still contains the Full task.

**Sketch of approach.** Two parts, which can land separately:

1. *Screen words (PC only, no reflash).* A new word for the button, the
   `Mode:` label, the two tabs' gate lines, the Start refusal and its runbook
   row, the tooltips, the glossary entry and CONTRIBUTING's vocabulary list.
   The operator sees the change, and the tests that record the exact wording
   (written in WP-4G0) change with it.
2. *Serial-line words (at a reflash).* Decided together with FW-0068's open
   question, "keep `MODE` as a concept or make the firmware single-mode?". If
   the word changes, the new one is added to `FREEROAM_TOKENS` and the old
   ones stay, so older firmware and every saved serial log still read
   correctly. A protocol version step and `PROTOCOL.md` go with it.

Names inside the code (`FREEROAM_TOKENS`, `is_free_roam`, `task_gate.not_free_roam`)
follow whichever part lands. Existing ADRs keep the old word; they are not
rewritten.

**Evaluation / acceptance.** Part 1: the wording tests pass with the new
words, and no screen text or operator document still says "Free Roam" except
where it explains the old name. Part 2: a session recorded on the new firmware
and a Cohort 1 serial log both pass the line parser and the gates.

**Effort / risk.** Part 1 small but wide (about 35 code, test and document
files mention the word, ADRs aside). Part 2 needs a reflash. Main risk:
renaming before FW-0068 decides whether "mode" stays, and then renaming again.

**Open questions.** The new word (owner). Whether part 1 goes before the
handover, so the new experimenter learns one name. Whether part 2 is worth
doing at all if the firmware becomes single-mode.

**ADR needed?** Yes - operator-visible wording, and a protocol change for
part 2.

### FW-0106: One water-target sentence for the summary and the cap banner

- **Status:** Proposed
- **Date added:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_summary.py`
  (`_water_target_str`), `host/tmaze/core/phase3/session_cap.py`
  (`format_water_target`)
- **Related ADRs:** [ADR-0191](decisions/0191-per-animal-reward-volume-from-daily-water.md)
  (the water target), [ADR-0264](decisions/0264-guards-shared-by-the-task-tabs.md)
  (shared by default; WP-4G6 shared the summary's clock text)

**Motivation / context.** Found in WP-4G6 (2026-12-10). The sentence
"earned X mL = Y% of Z mL target, supplement W mL" is written twice: once for
the Phase 3 cap banner (`session_cap.format_water_target`) and once for the
session summary (`session_summary._water_target_str`). The words are the same
today, but a change to one would not reach the other. The summary's copy also
shows `--` when the saved dict holds a value that is not a number, which the
banner's copy does not need (it formats a dict it just built).

**Sketch of approach.** Make `_water_target_str` keep its own "not a number ->
`--`" check and call `format_water_target` for the text, as WP-4G6 did for the
summary's `m:ss` clock text. If shaping later shows a water target (WP-4M4 or
after), move the function to a task-neutral core first.

**Evaluation / acceptance.** The existing summary and `session_cap` tests of
the sentence pass unchanged; one test that a bad saved value still reads `--`.

**Effort / risk.** Small; no visible change.

**ADR needed?** No - a follow-up line in ADR-0264 is enough.

### FW-0107: One shared roster with a snapshot per task tab

- **Status:** Proposed
- **Date added:** 2026-12-10
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/reward/arm_inputs.py`,
  `host/tmaze/ui/phase3_controller.py` (`_cue_registry`, `armed_registry`),
  `host/tmaze/ui/rules_view.py` (`_animal_registry`),
  `host/tmaze/ui/session_controller.py` (`_animals`, `_current_registry`)
- **Related ADRs:** [ADR-0248](decisions/0248-reload-roster-and-calibration-at-arm.md)
  (each arm reads `animals.json` and keeps that copy),
  [ADR-0263](decisions/0263-shaping-reward-in-microlitres.md),
  [ADR-0265](decisions/0265-one-task-interface-for-the-session-panel.md)
  (Start uses the copy of the tab for the session's mode)

**Motivation / context.** Raised by the owner in WP-4G7 (2026-12-10). Three
copies of the roster (`animals.json`) live in the window: the Phase 3 tab's
(read at each Phase 3 arm), the Rules tab's (read at each Rules arm) and the
Session panel's own (read when the window opens). Since ADR-0265 Start uses
the copy of the tab for the session's mode, so the id check and the reward
agree. The copies can still differ from each other when the file is edited
between two arms, which is confusing to reason about.

**Sketch of approach.** One roster holder in the window that re-reads the
file on request, and an immutable snapshot handed to a tab at its arm, so a
tab keeps the copy it armed with (ADR-0248) while new readers see the latest
file. The panel then reads the snapshot of the session's task, and its own
copy goes. Not done in WP-4G7: Phase 3 reads its copy again while it runs
(cue side, reward), so a single shared copy that every arm re-reads would let
arming Rules change a running Phase 3's roster.

**Evaluation / acceptance.** The ADR-0248 reload-at-arm tests and the
WP-4G7 roster-copy tests pass unchanged; a new test that arming one tab
leaves the other tab's snapshot untouched.

**Effort / risk.** Medium; touches both tabs' arm steps. Risk: a snapshot
handed out by reference and then changed.

**ADR needed?** Yes - it changes who owns the roster.

### FW-0108: The analysis repo reads the cue settings from `session_settings_used.json`

- **Status:** Done 2026-12-18 in `drieu_lab_analysis` `6640edb`
- **Date added:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `drieu_lab_analysis` `src/tmaze_analysis/cue_latency.py`
  (`_replay_params`) and its tests
- **Related ADRs:** [ADR-0277](decisions/0277-session-settings-used-record.md),
  [ADR-0325](decisions/0325-gate-4-i-migration-and-rollback.md)

**Motivation / context.** `cue_latency._replay_params` reads
`cue.min_confidence` and `cue.require_up_stem` from the bundle's
`config/phase3.json`. Since ADR-0277 that copy is the file as the Phase 3 tab
loaded it, and the values the session ran on are in
`config/session_settings_used.json`. Both keys are tab values, so a value
changed in the tab and not saved before Start is in the new file only, and the
replay would use the file's value. Bundles made before WP-4M8a are unaffected.

Reproduced 2026-12-18 in WP-DC15 ([ADR-0325](decisions/0325-gate-4-i-migration-and-rollback.md)):
on a scratch copy of a new bundle whose record says `cue.min_confidence` 0.7
and `cue.require_up_stem` False (source `tab`) while `config/phase3.json` says
0.0 / True, the installed `_replay_params` returned 0.0 / True
(`_dev_scratch\dc15\fw0108_repro.py`). Owner, 2026-12-18: fix it in
`drieu_lab_analysis` as a separate change, and WP-DC15 is not closed until that
script prints "reader uses the record (fixed)".

Done 2026-12-18 in `drieu_lab_analysis` `6640edb`: `_replay_params` takes
both keys from the record when it has a row for them, else from
`config/phase3.json` per key; three new tests (record wins, no record, missing
row or unreadable record). The scratch script prints "reader uses the record
(fixed)", and a bundle without the record still gives the copy's values.

**Sketch of approach.** In `_replay_params`, read
`config/session_settings_used.json` when present (plain JSON; the analysis
repo must not import `tmaze`) and take the two rows' values; otherwise keep
reading `config/phase3.json`.

**Evaluation / acceptance.** A test bundle whose two files disagree gives the
record's values; an older bundle without the record gives the copy's values.

**Effort / risk.** Small; one function and two tests in the other repo.

**ADR needed?** No - follows ADR-0277; the analysis repo may log it in its own
decisions.

### FW-0109: Draw a new sequence seed when the Animal ID changes

- **Status:** Done (ADR-0291). `SessionPreview.select` discards the old
  seed on selection change. A configured seed remains reproducible.
- **Date added:** 2026-12-11
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/phase3_controller.py`
  (`_sync_probe_tick`, the seed box)
- **Related ADRs:** [ADR-0279](decisions/0279-phase3-tab-settings-switch.md),
  [ADR-0276](decisions/0276-probe-this-session-tick.md)

**Motivation / context.** Since ADR-0279 a new Animal ID puts the
"Settings from" switch back to Files and the probe tick back to the rat's
default, so nothing carries over to the next rat - except the seed, which
stays until the operator clicks **New** (the runbook says to). Forgetting it
gives two rats the same trial sequence. Left out of WP-4M8c to keep that
change to its agreed scope.

**Sketch of approach.** In the same reset that runs when the Animal ID
changes (and after a Stop), draw a fresh random seed unless `phase3.json`
pins one (`sequence.seed` not null), using the same rule as Reload.

**Evaluation / acceptance.** A wiring test: type rat A, note the seed, type
rat B, the seed differs; with a pinned seed it stays. The runbook's "click
New" step can then go.

**Effort / risk.** Small. Ask the owner first: a pinned-seed habit or a
deliberate repeat of a sequence across rats would change.

**ADR needed?** Yes, short (it changes the operator procedure).

### FW-0110: A settings file for the zone tracker's tuning

- **Status:** Proposed
- **Date added:** 2026-12-12
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/maze_state.py` (`MazeStateParams`),
  `host/tmaze/ui/experiment_control.py` (builds the pipeline with
  `MazeStateParams()`), `host/tmaze/ui/maze_state_view.py` (Tracking-tab
  confidence slider and dwell box), `host/tmaze/ui/rules_view.py` (the fast
  dwell box)
- **Related ADRs:** [ADR-0042](decisions/0042-fast-actuation-maze-state-view.md),
  [ADR-0072](decisions/0072-per-session-config-snapshot.md),
  [ADR-0282](decisions/0282-rules-defaults-table.md)

**Motivation / context.** Found in WP-4M8d1b, when the owner asked which
file sets the confidence the zone estimator uses: none does. The estimator's
tuning (`min_confidence` 0.5, `min_dwell_ticks` 3, `direction_deadband`,
`direction_window`, `history_len`, `off_track_after_s`) is the dataclass's
built-in values; the Tracking tab's slider and dwell box change it for the
running window only, and every launch starts from the built-in values again.
A session records what it ran with only in the bundle's
`config/runtime_params.json` (`maze_state`, `maze_state_fast`), not in
`session_settings_used.json`. So a tuning change is easy to lose and hard to
see. (The `min_confidence` in `rules.json` is a different gate: the landmark
rule's own.)

**Sketch of approach.** A small tracked file (e.g. `host/maze_state.json`)
read at launch into `MazeStateParams` (display and fast views), strict like
`rules.json`; a Save button beside the Tracking-tab controls; rows in
`session_settings_used.json` (`maze_state.*`, source the file or `tab`) once
the contract allows it.

**Evaluation / acceptance.** A missing file gives today's values exactly;
a saved slider value survives a relaunch; the record lists the values the
session ran with.

**Effort / risk.** Medium. Changes what decides the rewards' position input,
so it needs a dry run with animal `000` and review.

**ADR needed?** Yes - a new settings file and its place in "which setting
wins".

### FW-0111: Check the roster's stamp without reading the whole file each poll

- **Status:** Proposed
- **Date added:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/rules_view.py` (`_preview_registry`),
  `host/tmaze/core/records` (`stamp_files`, the file stamp)
- **Related ADRs:** [ADR-0281](decisions/0281-rules-tab-settings-switch.md),
  [FW-0107](#fw-0107-one-shared-roster-with-a-snapshot-per-task-tab)

**Motivation / context.** Found in the WP-4M8d3 review. Under "Settings
from: Files", unlocked, the Rules tab shows the rat's roster volume in the
reward box. To notice an `animals.json` change it works out the file's stamp
at every poll (ten times a second), and the stamp reads and fingerprints the
whole file. Only the parse is skipped when nothing changed. The file is small
and local, so this costs little today.

**Sketch of approach.** Check the file's size and modification time first and
work out the full stamp only when either moved; or fold this into FW-0107's
one shared roster, polled once for the whole window.

**Evaluation / acceptance.** An edited roster still refreshes the reward box
within a poll or two; an unchanged one is not read.

**Effort / risk.** Small. Low risk: display only, Arm re-reads the files.

**ADR needed?** No.

### FW-0112: Give a Tab arm the roster volume for a rule type with no editor boxes

- **Status:** Obsolete. Start checks one prepared shaping plan; there is
  no separate Tab arm (ADR-0293, ADR-0299).
- **Date added:** 2026-12-14
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/ui/rules_view.py` (`_size_rewards_at_arm`),
  `host/tmaze/core/rules_tab.py`, `host/tmaze/core/rules_engine.py`
  (`RULE_EDIT_FIELDS`)
- **Related ADRs:** [ADR-0281](decisions/0281-rules-tab-settings-switch.md),
  [ADR-0263](decisions/0263-shaping-reward-in-microlitres.md)

**Motivation / context.** Found in the WP-4M8d3 review. Under Tab the roster
is not used: the reward box is what runs. A rule type with no editor boxes
(any template other than the well and prime rules) has no reward box, so
under Tab it would lose the roster volume it gets under Files, and an
unedited Tab arm would not match a Files arm. No shipped profile uses such a
rule, so nothing runs differently today.

**Sketch of approach.** Ignore the roster under Tab only for rules that have
a reward box (`rules_tab.has_box(rule, "reward_ul")`); a rule without one
keeps the roster volume, with source `animals.json` in its record rows.

**Evaluation / acceptance.** A test profile with a box-less rule arms to the
same width under Files and under an unedited Tab.

**Effort / risk.** Small, but changes the Tab record; do it with the first
profile that needs such a rule.

**ADR needed?** Short, superseding ADR-0281's "the roster is not used under
Tab" for that case.

### FW-0116: Flag differing copies of a session and a disputed animal

- **Status:** Proposed. Owner waived implementation for Final on 2026-12-18.
  [Manual checks](operator-runbook.md#7-stop) still apply (ADR-0327).
- **Date added:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Celine
- **Area / modules:** `host/tmaze/core/session/session_registry.py`
  (`scan_roots_with_root`, `bundle_row`), `host/tmaze/core/session/bundle_audit.py`
  (identity checks)
- **Related ADRs:** [ADR-0286](decisions/0286-reserve-recording-folder.md),
  [ADR-0311](decisions/0311-count-repeated-trials-once-in-the-registry.md),
  [ADR-0113](decisions/0113-multi-location-recordings.md)

**Motivation / context.** Deferred by the owner from WP-DC11a (2026-12-17).
Discovery keeps the first root's copy of a session ID without comparing it
with other copies, so an archive copy taken before a later change, a repaired
copy or a damaged rig copy would be used silently (ADR-0286 found two
different histories sharing an ID in review). Separately, a bundle whose
summary, serial header or trial file names another animal is not flagged in
the registry; since ADR-0311 it can no longer relabel the session. The
2026-12-17 live scan found neither case in 289 bundles. That scan cannot
establish agreement after a later copy or restore.

**Sketch of approach.** Compare same-ID copies on the manifest, summary,
trial, serial, ledger and pulse-log files (video by size). Identical: one row.
Different or incomplete: one row, a `copies_differ` value in `history_flag`
listing both paths, numbers withheld from daily totals. For identity, reuse
the bundle audit's comparison with the roster's loose matching and add
`animal_disputed`.

**Evaluation / acceptance.** Synthetic identical and differing copies, a
missing summary in one copy, a 601 summary in a 600 folder, a foreign serial
ID, "Rat 600" against "600", and a missing source; no flag on today's live
records.

**Effort / risk.** Small to medium; offline code only. Settle before relying
on archive copies that may have been repaired (FW-0092).

**ADR needed?** Yes, extending ADR-0311's `history_flag` values.

### FW-0117: Offline tools for sessions with several video segments

- **Status:** Proposed
- **Date added:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Area / modules:** `host/tmaze/tools/sync_fit.py`,
  `host/tmaze/core/offline_track.py` + `tools/offline_track.py`,
  `tools/dlc_offline.py`, `tools/dlc_pick_frames.py`,
  `tools/head_point_eval.py`, `tools/head_point_dataset.py`,
  `ui/offline_workbench.py`, `core/session/recording_layout.py`
- **Related ADRs:** [ADR-0314](decisions/0314-video-segments-tracking-file-and-their-readers.md),
  [ADR-0153](decisions/0153-led-fiducial-auto-roi.md), [ADR-0211](decisions/0211-offline-tracking-of-recorded-video.md),
  [ADR-0226](decisions/0226-derived-data-folder.md)

**Motivation / context.** Deferred from WP-DC12a. From format 12 a session
may have several video segments (video turned off and on, or a lost segment
recovered by DC14). Today each of these tools handles one video, and
ADR-0314 makes them refuse a segmented session rather than treat segment 1
as the session. The default session stays one segment, and behaviour lines up
with tracking through the tracking file without a video, so nothing is
blocked until the first segmented session needs fitting, re-tracking or DLC.

**Sketch of approach.** Per tool, loop over `recording_layout.from_manifest`
segments. `sync_fit`: fit each segment's LED flashes (one clock fit with a
per-segment frame offset, or one fit per segment; decide with real data).
Offline tracking and DLC: one output per segment named after its stem
(`<id>_vNN_...`), and DLC's done-markers per segment. Frame picking and the
head-point tools: draw from all segments with the segment number in the
frame reference. Workbench: a segment chooser.

**Evaluation / acceptance.** A synthetic two-segment bundle with a gap: each
tool produces per-segment outputs whose frame times land on the right host
times; a one-segment session's outputs are unchanged byte for byte.

**Effort / risk.** Medium; offline code only. Main risk is the clock fit
across a gap with few LED flashes in a short segment.

**Open questions.** One clock fit per session or per segment.

**ADR needed?** Yes, per tool or one shared ADR extending ADR-0314.

### FW-0118: Record faults as structured data in the manifest

- **Status:** Proposed
- **Date added:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Area / modules:** `host/tmaze/ui/session_controller.py`,
  `host/tmaze/core/session/session_log.py`, `docs/bundle-dictionary` pages,
  `core/session/bundle_audit.py`
- **Related ADRs:** [ADR-0318](decisions/0318-protective-pause-and-recovery.md),
  [ADR-0317](decisions/0317-fault-priority-and-storage-thresholds.md)

**Motivation / context.** Deferred from WP-DC14b. Faults and their automatic
pauses are written as session notes and as the pause cause in the clock and
attempt labels. A later analysis cannot list "which faults, when, how long"
without parsing note text.

**Sketch of approach.** A `faults` list in the manifest: kind, started and
cleared wall time, whether it paused, and the resulting segment or attempt.
Add to the dictionary and have the audit cross-check against segments.

**Evaluation / acceptance.** A simulated camera fault, record loss and space
fault each appear once with times that match the notes; old bundles still read.

**Effort / risk.** Small to medium; a schema addition.

**Open questions.** Whether a manifest format number must change.

**ADR needed?** Yes (format change).

### FW-0119: Match daily rows under every roster name in trends and weight prefill

- **Status:** Proposed
- **Date added:** 2026-12-17
- **Author / Agent:** Agent (Cursor) on behalf of Céline Drieu
- **Area / modules:** `host/tmaze/core/records/dashboard.py` (water and
  weight trends, not-weighed alarm, weight checks), `host/tmaze/ui/records_manager.py`
  (latest weight / baseline lookups), `host/tmaze/ui/session_controller.py`
  (`_collect_pre_session_state` weight prefill and baseline),
  `host/tmaze/core/records/daily_log.py` (`for_date`, `rows_for`, `latest_for`)
- **Related ADRs:** [ADR-0321](decisions/0321-pause-before-closing-lost-video-and-water-across-aliases.md),
  [ADR-0313](decisions/0313-daily-water-on-screen-and-per-session-results.md),
  [ADR-0155](decisions/0155-records-history-tracked-csvs-and-change-log.md)

**Motivation / context.** Deferred from WP-DC14c (Review D round 3, D-09).
A Roster rename keeps the old id as an alias, and the daily rows written
before it keep the old id. ADR-0321 made the day's water estimate (Stop and
Records Manager) find the row under any of the rat's names. The dashboard's
water and weight trends, its weight checks, the Records Manager's latest
weight / baseline and the Start weight prefill still match by exact id, so
after a rename they show a break in the history or ask for a weight that is
already recorded.

**Sketch of approach.** Give `DailyLog` lookups an optional `normalize`
(the roster's `AnimalRegistry.normalize`), read from the roster as saved
now, and reuse `daily_water.daily_row_for`'s rule: rows under several names
that agree are one row, rows that disagree are shown as a conflict, never
merged or picked. Never rewrite the records.

**Evaluation / acceptance.** A rat renamed mid-history shows one continuous
weight and water trend; the Start prefill finds today's weight under the old
id; two disagreeing rows for one day are flagged, not averaged.

**Effort / risk.** Medium: several readers, welfare displays. Weight
thresholds themselves are unchanged.

**Open questions.** How the not-weighed alarm should treat a day whose rows
disagree.

**ADR needed?** Yes, extending ADR-0321.

### FW-0121: Keep the saved background and Blur consistent with the reference

- **Status:** Proposed
- **Date added:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Area / modules:** `host/tmaze/vision/tracker.py` (`update_params`,
  `get_background_image`, `process`), `host/tmaze/ui/tracker_view.py`
- **Related ADRs:** [ADR-0020](decisions/0020-save-background-image-with-recordings.md),
  [ADR-0027](decisions/0027-embed-acquisition-params-in-model.md),
  [ADR-0334](decisions/0334-background-check-beside-the-camera.md)

**Motivation / context.** Found in the ADR-0334 review; both predate it. A
processing-width change drops the grey reference (the status then says
`Background: none`) but keeps the full-resolution colour frame, so **Save
background...** still exports an image the tracker no longer uses. And the
reference is stored after blurring, but a later **Blur** change does not drop
it, so the mask can show edge artifacts under a "captured" status.

**Sketch of approach.** Drop `_reference_full` together with the reference
on a width change, or re-derive the grey reference from it at the new width
and blur (it is kept for exactly that offline). Decide which with Ravi: a
re-derived reference keeps his capture after a model load, at the cost of a
background he did not see under the new settings.

**Evaluation / acceptance.** Save background exports nothing, or the image
in use, after a width change; a Blur change never leaves a reference blurred
differently from the frames; tests in `tests/test_tracker_view_options.py`.

**Effort / risk.** Small; touches tracking, so the focused tracker tests and
a check on a recorded session.

**Open questions.** Re-derive or drop.

**ADR needed?** Yes (extends ADR-0334).

### FW-0122: Withhold the supplement estimate when indexed recordings are missing

- **Status:** Deferred — Ravi waived the correction for this GUI package, not the finding.
- **Date added:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Area / modules:** `host/tmaze/ui/records_manager.py` (`_rescan_on_disk`,
  `_day_water`), `host/tmaze/core/records/today_water.py`
- **Related ADRs:** [ADR-0313](decisions/0313-daily-water-on-screen-and-per-session-results.md),
  [ADR-0340](decisions/0340-records-editor-integrity.md),
  [ADR-0348](decisions/0348-gui-rehearsal-corrections.md)

**Motivation / context.** D1 review by inspection: today's session is in
the list but the recording folder is readable and empty. The banner warns,
yet the direct daily calculation can omit the session and still show a
remaining supplement. Do not rely on that estimate while the records disagree.

**Sketch of approach.** Pass the known discrepancy to `today_water.today`
as an evidence gap for affected accounts. Retain known amounts, mark the
total partial and withhold the estimate. A new empty folder with no indexed
sessions is not a discrepancy.

**Evaluation / acceptance.** With a synthetic daily record and target,
index a session, make its folder unavailable under a readable empty root
and re-read. Check Daily entry and Weight & water for partial evidence and
no estimate. Restore the bundle and re-read: count it once. Check first use
and deliberately excluded sessions separately.

**Effort / risk.** Small change, high impact on daily water decisions.

**Open questions.** How narrowly can the affected dates and animals be
identified when session identities are disputed?

**ADR needed?** Yes.

### FW-0123: Check annotation coverage before reporting orphans

- **Status:** Deferred — Ravi waived the correction for this GUI package, not the finding.
- **Date added:** 2026-12-20
- **Author / Agent:** Agent (Cursor) on behalf of Ravi (RJ)
- **Area / modules:** `host/tmaze/ui/records_manager.py` (`_audit_sections`),
  `host/tmaze/core/records/records_audit.py` (`ghost_annotations`)
- **Related ADRs:** [ADR-0159](decisions/0159-audit-restarts-summaries-weights-ghosts.md),
  [ADR-0319](decisions/0319-experimenter-profiles.md),
  [ADR-0348](decisions/0348-gui-rehearsal-corrections.md)

**Motivation / context.** D1 review by inspection: annotations are shared
but recording folders are profile-specific. An empty GY inventory can flag
a valid RJ annotation as having no recording. A profile-only finding is
not grounds to remove or exclude a note.

**Sketch of approach.** Keep the successful folder scan for the banner.
Skip the orphan check with an explanation when the scan cannot cover the
shared annotations. Do not alter notes, exclusions or recording folders.

**Evaluation / acceptance.** With synthetic RJ and GY profiles and a valid
RJ note, check that an empty GY scan and a partial scan do not flag the
note. A complete scan covering the relevant folders must still flag a
genuinely missing recording.

**Effort / risk.** Small change; a false finding could prompt loss of notes.

**Open questions.** What evidence establishes coverage after a rat changes
experimenter?

**ADR needed?** Yes.

## Completed

Implemented items are removed from the active backlog above; their reasoning now
lives in the linked ADRs. This table is kept only so the `FW-NNNN` ids still
referenced from those ADRs resolve.

| ID | Title | Implemented in |
|----|-------|----------------|
| FW-0120 | Keep maintenance pulse widths out of in-session manual rewards - a Setup line flush of center R2 at its own width, refused from Start to Stop; the Solenoid test width resets at Start | [ADR-0333](decisions/0333-setup-line-flush.md) |
| FW-0044 | Closed-loop scheduler rollback on a manual scored re-run - retired: Repeat and Back removed, nothing re-runs a scored trial | [ADR-0305](decisions/0305-remove-the-phase3-repeat-button.md) |
| FW-0115 | Back during an unfinished return loses the open attempt - Back removed | [ADR-0304](decisions/0304-remove-back-and-keep-a-started-trial-past-the-limit.md) |
| FW-0114 | Time limit after a retreat to the hub - decided: a started trial finishes | [ADR-0304](decisions/0304-remove-back-and-keep-a-started-trial-past-the-limit.md) |
| FW-0113 | Stop ends Phase 3 automatic rewards and leaves read-only results | [ADR-0287](decisions/0287-stop-closes-the-task.md) |
| FW-0085 | Trigger the cue from DeepLabCut-Live's head centre - a Tracking-tab switch makes the head centre the task's position (CoM fallback, per-frame source in the sidecar, format 7); the offline comparison moved to FW-0089 | [ADR-0230](decisions/0230-dlc-head-as-task-position.md) |
| FW-0002 | Head-vs-body orientation (heading) from the tracker - done as a learned head direction, recorded live when head tracking is on | [ADR-0219](decisions/0219-learned-head-point.md), [ADR-0220](decisions/0220-record-head-points.md) |
| FW-0082 | Run Phase 3 with the amplitude-modulated noise cue - per-session cue type, fractional rates, seed logging, format 6 in both repos | [ADR-0222](decisions/0222-phase3-cue-type-per-session.md) |
| FW-0004 | Position-based task-rule engine over landmarks | [ADR-0023](decisions/0023-position-based-rules-engine.md) |
| FW-0074 | Offline tracker workbench window | [ADR-0213](decisions/0213-offline-workbench-hosts-the-tracking-tab.md), [ADR-0214](decisions/0214-workbench-settings-match-the-command-line.md), [ADR-0215](decisions/0215-workbench-video-player.md), [ADR-0216](decisions/0216-offline-workbench-window.md) |
| FW-0026 | Mid-session gate reopen must not restart/overwrite the session | [ADR-0120](decisions/0120-gate-reopen-resumes-session.md) |
| FW-0007 | Maze-state consumers - rule-shaping + behavior stats | [ADR-0026](decisions/0026-reward-shaping-phases.md), [ADR-0032](decisions/0032-live-behavior-readout.md) |
| FW-0012 | Run tracking off the camera grab thread | [ADR-0040](decisions/0040-tracking-off-grab-thread.md) |
| FW-0021 | Single-parse serial fan-out in the GUI orchestrator | [ADR-0056](decisions/0056-single-parse-fanout-and-mode-reset-seam.md) |
| FW-0022 | Unified MODE-switch reset seam | [ADR-0056](decisions/0056-single-parse-fanout-and-mode-reset-seam.md) |
