# Decision log (ADRs)

This folder holds **Architecture Decision Records** — short, numbered,
immutable notes that capture *why* a non-obvious choice was made, not just
*what* changed. Git history already records the what/when/who; ADRs record the
reasoning, the alternatives considered, and the evidence, so a decision can be
understood (and re-justified or revisited) long after it was made.

On a behavioral rig this matters: timing constants, thresholds, reward volumes,
and protocol framing have scientific consequences, and the justification for a
value is often more important than the value itself.

## When to write an ADR

Write one when the *reasoning* isn't self-evident from the diff, e.g.:

- A protocol change (framing, message format, version bump).
- A timing / threshold / volume constant whose value is a deliberate choice.
- An architectural decision (process split, ownership of a resource, transport).
- Anything where a future reader would reasonably ask "why was it done this way?"

Skip ADRs for obvious, mechanical, or purely cosmetic changes.

## How to add one

1. Copy [`template.md`](template.md) to `NNNN-short-title.md`, where `NNNN` is
   the next zero-padded number (e.g. `0004-...`).
2. Fill in every section. Be concrete: name the constant and its file, link the
   commit/PR, and point to any bench data or scope photos (these may live in the
   `os_code_t_maze_resources` repo).
3. Set **Status** to `Accepted` once the change lands.
4. Add a row to the index below: number, the ADR's own title (one line, as in
   its `# ADR NNNN:` heading), status and date. The reasoning belongs in the
   ADR, not in the index.
5. Reference the ADR from the code (`// see docs/decisions/0004`) and from the
   commit/PR body (`Refs ADR-0004`).

## Immutability

ADRs are append-only. Don't rewrite the reasoning in an existing ADR. If a
decision changes, write a **new** ADR, set the old one's status to
`Superseded`, and cross-link the two via the *Supersedes / Superseded by* field.
The chain of records is the audit trail.

## Index

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [0001](0001-serial-broker-tcp-fanout.md) | Use a single-owner serial broker with localhost TCP fan-out | Accepted | 2026-06-01 |
| [0002](0002-transparent-line-passthrough.md) | Keep the broker a transparent verbatim line passthrough | Accepted | 2026-06-01 |
| [0003](0003-broker-only-clients-no-serial-fallback.md) | Make GUI clients broker-only (no direct-serial fallback) | Accepted | 2026-06-01 |
| [0004](0004-launcher-external-conda-activation.md) | Start the rig via start_rig.bat, with conda activation done externally | Accepted | 2026-06-01 |
| [0005](0005-per-sketch-rig-config-copy.md) | Duplicate rig_config.h per sketch instead of a shared common/ header | Superseded by [0006](0006-symlink-rig-config-per-sketch.md) | 2026-06-03 |
| [0006](0006-symlink-rig-config-per-sketch.md) | Symlink the shared rig_config.h into each sketch folder | Accepted | 2026-06-03 |
| [0007](0007-reward-at-central-port.md) | Deliver reward at the central port (v1 cue-guided task) | Accepted | 2026-06-03 |
| [0008](0008-wavetable-tone-isr.md) | Generate the tone cue from a wavetable, not sin() in the ISR | Accepted | 2026-06-03 |
| [0009](0009-runtime-training-modes-and-logging.md) | Runtime-selectable training modes, anti-bias sequencing, and a persistent session logger | Accepted | 2026-06-23 |
| [0010](0010-manual-solenoid-control-in-task.md) | Full manual solenoid control + auto well-clean in cue-guided-task | Accepted | 2026-06-24 |
| [0011](0011-camera-tab-freerun-ffv1.md) | Add the Basler camera as an in-GUI tab (free-run, FFV1, decoupled grab/encode) | Accepted | 2026-06-24 |
| [0012](0012-pyav-multithreaded-ffv1.md) | Encode the camera's FFV1 video with PyAV slice multithreading | Accepted | 2026-06-24 |
| [0013](0013-selectable-lossless-lossy-recording.md) | Let the GUI pick lossless FFV1 or compressed H.264 per recording | Accepted | 2026-06-24 |
| [0014](0014-markerless-position-tracking.md) | Markerless rat position tracking (shared CV core + appearance model) | Accepted | 2026-06-29 |
| [0015](0015-undistort-at-source.md) | Apply lens-distortion correction at the camera source | Accepted | 2026-06-29 |
| [0016](0016-quit-rig-session-tagging.md) | Tag rig processes with a session id so one button can quit them all | Accepted | 2026-06-30 |
| [0017](0017-live-scoring-tolerance-knobs.md) | Expose appearance-model tolerances as live, scoring-time knobs | Accepted | 2026-06-30 |
| [0018](0018-landmark-annotations.md) | Annotate reward wells and body sensors as image-space landmarks | Accepted | 2026-06-30 |
| [0019](0019-reward-volume-and-pulse-duration-logging.md) | Log reward pulse duration on the wire and track dispensed volume on the host | Accepted | 2026-06-30 |
| [0020](0020-save-background-image-with-recordings.md) | Save the empty-rig background image alongside recordings | Accepted | 2026-06-30 |
| [0021](0021-host-reads-rig-config-pin-map.md) | Read rig_config.h on the host as the single source of truth for the pin map | Accepted | 2026-07-01 |
| [0022](0022-verified-lick-port-pin-mapping.md) | Verified lick-port <-> pin/index mapping | Accepted | 2026-07-01 |
| [0023](0023-position-based-rules-engine.md) | Position-based rules engine with cm-based spatial calibration | Accepted | 2026-07-02 |
| [0024](0024-shared-host-protocol-parser.md) | Centralize host-side serial-protocol parsing in protocol.py | Accepted | 2026-07-06 |
| [0025](0025-maze-state-module.md) | Discrete maze-state module (zones + direction + loops) over the tracker | Accepted | 2026-07-06 |
| [0026](0026-reward-shaping-phases.md) | Host-side reward-shaping phases via a task-event layer and a credential-gated well rule | Accepted | 2026-07-06 |
| [0027](0027-embed-acquisition-params-in-model.md) | Embed acquisition-time tracker settings in the saved model and restore them on load | Accepted (partly superseded by [0253](0253-save-model-stores-current-settings.md)) | 2026-07-07 |
| [0028](0028-probabilistic-phase-fade.md) | Fade Phase 1 into Phase 2a with a probabilistic non-stem reward, not a hard switch | Accepted (partly superseded by [0281](0281-rules-tab-settings-switch.md)) | 2026-07-08 |
| [0029](0029-comprehension-debt-guardrails.md) | Fight comprehension debt with advisory guardrails, not enforcement | Accepted | 2026-07-08 |
| [0030](0030-prime-at-choice-entry.md) | Deliver the Phase 2a/2b shaping prime at choice-zone entry, and redefine 2b as stem-gated choice + choice-side anti-bias | Accepted | 2026-07-08 |
| [0031](0031-gui-edit-rules-json.md) | Edit rules.json from the Rules tab (write back to the versioned file) | Accepted (partly superseded by [0281](0281-rules-tab-settings-switch.md)) | 2026-07-09 |
| [0032](0032-live-behavior-readout.md) | Live Phase 2a behavior readout - a pure stats core over the task-event stream, shown in the Rig view tab | Accepted | 2026-07-09 |
| [0033](0033-human-capture-inbox.md) | A human-owned bug/idea capture inbox, separate from the agent-curated backlog | Accepted | 2026-07-10 |
| [0034](0034-parallel-blocker-tracking.md) | Track orange-taped blockers in parallel and subtract their footprint | Accepted (partly superseded by [0035](0035-blocker-footprint-per-frame.md)) | 2026-07-10 |
| [0035](0035-blocker-footprint-per-frame.md) | Blocker footprint is per-frame (clear when the tape isn't visible) | Accepted | 2026-07-14 |
| [0036](0036-behavior-session-timer.md) | Session timer in the behavior readout - wall-clock span, separate from active time | Accepted | 2026-07-10 |
| [0037](0037-cluster-fragmented-rat-blobs.md) | Track the rat as a cluster of blobs, not a single contour | Accepted | 2026-07-15 |
| [0038](0038-once-per-excursion-well-credit.md) | Credit the well reward at most once per outbound excursion (per-excursion choice latch) | Accepted | 2026-07-10 |
| [0039](0039-blocker-containment-drop.md) | Exclude the blocker by dropping its blob (one pass), not pixel-subtracting and re-detecting | Accepted | 2026-07-21 |
| [0040](0040-tracking-off-grab-thread.md) | Run rat tracking on its own worker off the camera grab thread | Accepted | 2026-07-22 |
| [0041](0041-shared-maze-state-pipeline.md) | One shared maze-state pipeline on the tracking worker | Accepted | 2026-07-22 |
| [0042](0042-fast-actuation-maze-state-view.md) | A second "fast" maze-state view for actuation, alongside the debounced one | Accepted | 2026-07-22 |
| [0043](0043-rules-actuation-thread.md) | Move reward actuation onto a dedicated thread fed by fast-view pushes and routed lick edges | Accepted | 2026-07-22 |
| [0044](0044-host-driven-cue-command.md) | Host-driven positional audio cue command (CUE_ON/CUE_OFF), PROTO_VERSION 5 | Accepted | 2026-07-22 |
| [0045](0045-vision-cue-zone-gate.md) | Host vision cue as a zone-membership gate (fast view + CueGate), with a redrawn return zone | Accepted | 2026-07-22 |
| [0046](0046-host-owned-phase3.md) | Initial host-owned Phase 3 (firmware as a real-time actuator), PROTO_VERSION 6 | Accepted | 2026-07-22 |
| [0047](0047-phase3-return-schedules-and-session-log.md) | Deterministic per-arm return-cue schedules + a Phase 3 session data file | Accepted | 2026-07-23 |
| [0048](0048-host-session-orchestration-and-manifest.md) | Host-only session orchestration + a shared session manifest with a single sync-fiducial seam | Accepted | 2026-07-23 |
| [0049](0049-per-session-recording-folder-tree.md) | Per-session recording folder tree + a filtered per-session serial capture (sensors + central port) | Accepted | 2026-07-23 |
| [0050](0050-phase3-published-state-contract.md) | Publish an immutable Phase 3 state snapshot for cross-tab readers | Accepted | 2026-07-23 |
| [0051](0051-phase3-in-tab-progress-visualization.md) | In-tab Phase 3 progress visualization (trial ribbon + planned-trial list) | Accepted | 2026-07-23 |
| [0052](0052-phase-aware-behavior-readout-and-phase3-stats.md) | Phase-aware behavior readout with a pure Phase 3 stats core | Accepted | 2026-07-23 |
| [0053](0053-gui-tab-streamlining.md) | Regroup the experiment-control GUI into three workflow tabs (Operate / Setup / Task), retiring the Cue tab | Proposed | 2026-07-24 |
| [0054](0054-unified-reward-dispatcher.md) | Unify host reward dispatch behind one shared RewardDispatcher (global rate backstop + pulse/volume record + R<port> send) | Accepted | 2026-07-24 |
| [0055](0055-shared-choice-commit-edge.md) | Promote a single once-per-excursion choice-commit edge into the task-event layer | Accepted | 2026-07-24 |
| [0056](0056-single-parse-fanout-and-mode-reset-seam.md) | Parse each serial line once and route MODE switches through one reset seam | Accepted | 2026-07-24 |
| [0057](0057-trial-ribbon-on-rig-view.md) | Show the trial ribbon on the Rig view via a shared widget | Accepted | 2026-07-24 |
| [0058](0058-rig-view-trial-control-buttons.md) | Rig-view trial-control buttons via an actuation-thread command channel | Accepted | 2026-07-24 |
| [0059](0059-append-only-trial-sequence-extension.md) | Append-only, seed-deterministic trial-sequence extension | Accepted | 2026-07-24 |
| [0060](0060-session-button-owns-phase3-session.md) | The Session button owns the Phase 3 session boundary | Accepted (partly superseded by [0287](0287-stop-closes-the-task.md)) | 2026-07-24 |
| [0061](0061-return-cue-requires-outbound-excursion.md) | Gate the return cue on the shared outbound-excursion credential | Accepted | 2026-07-27 |
| [0062](0062-broker-bounded-writes-and-liveness-probe.md) | Make a wedged Due loud — bound the broker's writes and probe a quiet port with STATUS | Accepted | 2026-07-27 |
| [0063](0063-gate-the-tone-timer.md) | Run the 80 kHz tone timer only while a tone sounds | Accepted | 2026-07-27 |
| [0064](0064-broker-records-firmware-uptime.md) | Let the broker read the `<ms>,` prefix so a lockup timestamps itself on the Due's own clock | Accepted | 2026-07-29 |
| [0065](0065-console-on-the-programming-port.md) | Run the Due's console on the Programming port | Accepted | 2026-07-29 |
| [0066](0066-rebind-phase3-output-on-session-start.md) | Re-point the Phase 3 data file at the session on Start, and refuse foreign paths in the manifest | Accepted | 2026-07-29 |
| [0067](0067-choice-cue-requires-hub-departure.md) | Gate the choice cue on a hub-departure credential | Accepted | 2026-07-30 |
| [0068](0068-trigger-dispenser-well-reward-split.md) | Split the well-reward rule into a Trigger ("why/when") and a Dispenser ("how") | Accepted | 2026-07-30 |
| [0069](0069-phase3-reward-topups-via-shared-dispenser.md) | Give Phase 3 lick top-ups + a reward pulse/volume control via the shared WellDispenser | Accepted | 2026-07-30 |
| [0070](0070-config-driven-phase3-parameters.md) | Drive Phase 3 parameters from a versioned phase3.json (pure core + Save/Reload) | Accepted (partly superseded by [0279](0279-phase3-tab-settings-switch.md)) | 2026-07-30 |
| [0071](0071-session-behavioral-summary.md) | Write a per-session behavioral summary on Session Stop | Accepted | 2026-07-31 |
| [0072](0072-per-session-config-snapshot.md) | Snapshot the session's config into the session folder, and version the rig geometry files | Accepted | 2026-07-31 |
| [0073](0073-session-summary-notes-params-water.md) | Fold operator notes, task params, and a water estimate into the session summary | Accepted (notes half superseded by [0074](0074-timestamped-note-entries.md)) | 2026-08-04 |
| [0074](0074-timestamped-note-entries.md) | Timestamped, editable note entries with incremental persistence and user-defined tags | Accepted | 2026-08-05 |
| [0075](0075-canonical-animal-identity.md) | Canonical animal identity for joining recordings to husbandry data | Accepted | 2026-08-05 |
| [0076](0076-daily-husbandry-table-source-of-truth.md) | Daily husbandry table (daily_log.csv) is the source of truth; the workbook is an entry surface + generated views | Accepted | 2026-08-05 |
| [0077](0077-pre-session-animal-state-in-bundle.md) | Capture pre-session physiological/motivational state in the session bundle | Accepted | 2026-08-06 |
| [0078](0078-manual-water-in-session-summary.md) | Total in-task manual reward water as a separate channel in the session summary | Superseded by [0084](0084-operator-reward-water-attributed-at-source.md) | 2026-08-06 |
| [0079](0079-sticky-session-metadata-in-bundle.md) | Capture sticky per-session metadata (trainer / stage / reward type) in the bundle | Accepted | 2026-08-06 |
| [0080](0080-stem-compliance-and-excursions-already-first-class.md) | Stem compliance and total excursions are already first-class measures (no new computation) | Accepted | 2026-08-06 |
| [0081](0081-session-registry-analysis-entry-point.md) | Session registry as the analysis entry point (full idempotent rebuild; wide + tidy tag outputs; generated/git-ignored) | Accepted | 2026-08-06 |
| [0082](0082-session-training-log-generated-view.md) | The per-session training log is a generated view of the session registry (+ a thin annotation layer) | Accepted | 2026-08-06 |
| [0083](0083-host-tools-become-tmaze-package.md) | Restructure the flat host/ tools into an installable `tmaze` package | Accepted | 2026-08-06 |
| [0084](0084-operator-reward-water-attributed-at-source.md) | Attribute operator reward water at its source, not from the wire echo | Accepted | 2026-08-07 |
| [0085](0085-records-manager-gui-reversible-surfaces.md) | Records Manager GUI over reversible CSV/Excel record surfaces | Accepted | 2026-08-07 |
| [0086](0086-phase3-debias-blocks.md) | Closed-loop side-bias correction via a `debias_blocks` Phase 3 generator | Accepted (partly superseded by [0090](0090-debias-bias-normalized-by-errors.md)) | 2026-08-09 |
| [0087](0087-dashboard-trend-charts.md) | One combined matplotlib dashboard trend chart (per-rat toggles, optional water overlay) | Accepted | 2026-08-09 |
| [0088](0088-recordings-root-single-source.md) | Single-source recordings root; scan input decoupled from registry output | Accepted | 2026-08-09 |
| [0089](0089-sessions-log-browser.md) | Records Manager "Sessions" tab - a read-only session-log browser | Accepted | 2026-08-09 |
| [0090](0090-debias-bias-normalized-by-errors.md) | Normalize the debias bias signal by directional-error count, gated by a minimum-error threshold | Accepted | 2026-08-11 |
| [0091](0091-reward-volume-curve-per-liquid.md) | Measured reward-volume curves per liquid, in a data file driven by the Reward field | Accepted | 2026-08-11 |
| [0092](0092-phase3-stats-oob-bracket-counts.md) | Report out-of-block count numerators so the accuracy/reward brackets match their percentages | Accepted | 2026-08-11 |
| [0093](0093-winstay-loseshift-true-adjacency.md) | Compute win-stay / lose-shift over truly-adjacent free-choice trials | Accepted | 2026-08-11 |
| [0094](0094-trim-misleading-phase3-readouts.md) | Trim two misleading Phase 3 readouts - remove the wall-clock reaction time, hide reward rate under the shaping aid | Accepted | 2026-08-11 |
| [0095](0095-nonstem-left-right-split.md) | Split the denied (non-stem) excursions into left/right to expose their directional pull | Accepted | 2026-08-11 |
| [0096](0096-debias-provisional-display-alignment.md) | Align the debias ribbon's provisional trial preview to the spine cursor | Accepted | 2026-08-11 |
| [0097](0097-records-integrity-guardrails.md) | Records integrity guardrails - a session ignore-list and a read-only audit report | Accepted | 2026-08-11 |
| [0098](0098-session-training-log-legacy-dedup.md) | De-duplicate legacy history against rig sessions in the session training log view | Accepted | 2026-08-11 |
| [0099](0099-phase3-trial-active-credential.md) | Gate the Phase 3 trial (reward + return cue) on the hub-departure credential | Accepted | 2026-08-11 |
| [0100](0100-ad-lib-water-regime.md) | Mark ad-lib (off-restriction) days in the daily table + teach the dashboard | Accepted | 2026-08-11 |
| [0101](0101-real-water-timestamps-hours-since-water.md) | Derive hours-since-water from parsed daily-table water times | Accepted | 2026-08-11 |
| [0102](0102-dashboard-weekly-structure-view.md) | Show the weekly free-water rhythm on the dashboard trend | Accepted | 2026-08-13 |
| [0103](0103-daily-table-weekly-cues.md) | Weekly-structure cues in the Records Manager Daily table | Accepted | 2026-08-13 |
| [0104](0104-water-method-field.md) | Record HOW water was delivered as an orthogonal water_method field | Accepted | 2026-08-13 |
| [0105](0105-integrity-findings-acknowledge.md) | Stable integrity findings + an acknowledge/dismiss store | Accepted | 2026-08-13 |
| [0106](0106-task-earned-water-no-double-count.md) | Don't double-count task-earned water in the welfare dashboard | Superseded by [0208](0208-bottle-water-ml-rig-reward-columns.md) | 2026-08-13 |
| [0107](0107-phase3-alternation-intervention-stack.md) | De-alternation intervention block + a composable intervention stack (Phase 3) | Accepted | 2026-08-16 |
| [0108](0108-cue-zone-dwell-readout.md) | Surface a RELATIVE cue-zone dwell readout (not a reaction time) | Accepted | 2026-08-18 |
| [0109](0109-phase3-excursion-event-log.md) | Log every Phase 3 outbound excursion as a timestamped event | Accepted | 2026-08-18 |
| [0110](0110-per-trial-reward-magnitude.md) | Record per-trial reward magnitude (pulse widths) and sum water per width | Accepted | 2026-08-18 |
| [0111](0111-operator-intervention-events.md) | Record operator interventions as first-class auto notes on the timeline | Accepted | 2026-08-18 |
| [0112](0112-longitudinal-strategy-analysis.md) | Longitudinal cross-session strategy analysis (interpretable-first) | Accepted | 2026-08-18 |
| [0113](0113-multi-location-recordings.md) | Recordings may live in several locations (primary + archive roots) | Accepted | 2026-08-19 |
| [0114](0114-live-session-metric-traces.md) | Live within-session metric trace panel | Accepted | 2026-08-21 |
| [0115](0115-phase3-unrewarded-probe-blocks.md) | Unrewarded probe blocks (manual, latent-knowledge read-out) | Accepted | 2026-08-21 |
| [0116](0116-metrics-tab-interactive-viewport.md) | Metrics-tab interactive time viewport (follow-unless-zoomed) | Accepted | 2026-08-21 |
| [0117](0117-past-session-reference-overlay.md) | Past-session reference (ghost) overlay on the Metrics tab | Accepted | 2026-08-21 |
| [0118](0118-metrics-tab-intervention-block-response.md) | Metrics-tab intervention-block highlight + in-block response overlay | Accepted | 2026-08-21 |
| [0119](0119-trial-edit-append-only-history.md) | Trial edits (Repeat/Back) preserve history append-only, never erase it | Accepted | 2026-08-26 |
| [0120](0120-gate-reopen-resumes-session.md) | A mid-session cue-gate reopen resumes the run, it does not restart it | Accepted (operator re-arm amended by [0210](0210-operator-rearm-vs-gate-flicker.md)) | 2026-08-26 |
| [0121](0121-surface-phase3-write-failures.md) | Surface Phase 3 data-file write failures instead of swallowing them | Accepted | 2026-08-26 |
| [0122](0122-reward-send-failure-not-fired.md) | A failed reward send is recorded as not-fired, not as a delivered reward | Accepted | 2026-08-26 |
| [0123](0123-service-control-commands-when-session-inactive.md) | Service host-control commands (PING/STATUS) even when the session is inactive | Accepted | 2026-08-26 |
| [0124](0124-self-anchoring-session-bundle.md) | Make a session bundle self-anchoring on one canonical instant | Accepted | 2026-08-26 |
| [0125](0125-per-cue-volume-calibration.md) | Per-cue playback volume (CUE_ON gain), PROTO_VERSION 7 | Accepted | 2026-08-26 |
| [0126](0126-anti-alternation-run-cap.md) | Cap consecutive alternating trials in the Phase 3 sequence | Accepted | 2026-08-26 |
| [0127](0127-trial-choice-raster.md) | Trial-by-trial choice raster on the Metrics tab | Accepted | 2026-08-26 |
| [0128](0128-outbound-trajectory-and-vte-dwell.md) | Outbound-trajectory window and VTE dwell zones for the proposal figures | Accepted | 2026-08-26 |
| [0129](0129-phase3-de-alternation-two-sided-exit.md) | Bias-aware two-sided exit for the Phase 3 de-alternation block | Accepted | 2026-08-26 |
| [0130](0130-peri-junction-velocity-vte.md) | Peri-junction velocity as the VTE deliberation readout | Accepted | 2026-08-26 |
| [0131](0131-analysis-attempted-trials-only.md) | The offline analysis frame holds attempted trials, not the planned sequence | Accepted | 2026-08-26 |
| [0132](0132-offline-baseline-out-of-block.md) | The offline analysis baseline set adopts the live GUI out-of-block convention | Accepted | 2026-08-26 |
| [0133](0133-junction-speed-band-and-vte-accuracy-quartiles.md) | Junction min-speed spatial band + VTE-vs-accuracy quartile panel + per-rat speed heatmaps (with rig-image overlay) | Accepted | 2026-08-26 |
| [0134](0134-probe-correct-choice-trigger.md) | Probe blocks trigger on a correct choice inside a context window | Accepted | 2026-08-27 |
| [0135](0135-scrollable-rig-view-trial-ribbon.md) | Make the Rig-view trial ribbon scrollable over the whole plan | Accepted | 2026-08-28 |
| [0136](0136-freeze-side-bias-during-dealternation.md) | Freeze the side-bias detector during a de-alternation block | Accepted | 2026-08-28 |
| [0137](0137-probe-mid-session-disable.md) | Probe blocks can be disabled (and re-enabled) mid-session | Accepted | 2026-08-28 |
| [0138](0138-probe-block-honors-session-run-caps.md) | The forced probe block honours the session's anti-bias run caps | Accepted | 2026-08-28 |
| [0139](0139-phase3-de-alternation-bridge-revert.md) | Edge-triggered bridge (revert to last choice) for the de-alternation far arm | Accepted | 2026-08-28 |
| [0140](0140-trial-sequence-random-shuffle.md) | Draw the Phase 3 trial-sequence shuffle from stdlib `random.Random` | Accepted | 2026-08-28 |
| [0141](0141-hide-return-cue-when-disabled.md) | Hide the return-cue readout when the return cue is disabled | Accepted | 2026-08-28 |
| [0142](0142-analysis-core-decoupling-data-contract.md) | Decouple the analysis package from the rig core via a bundle data contract | Accepted | 2026-08-30 |
| [0143](0143-two-tier-data-model-offline-interchange.md) | Two-tier data model — crash-safe text capture + offline Parquet/NWB interchange | Proposed | 2026-08-30 |
| [0144](0144-enrich-bundle-data-dictionary.md) | Enrich the bundle data dictionary with units and data types | Proposed | 2026-08-30 |
| [0145](0145-nwb-primary-derived-format-preprocessing-pipeline.md) | NWB as the primary derived/sharing format, via an offline preprocessing pipeline | Proposed | 2026-08-30 |
| [0146](0146-split-analysis-into-separate-repo.md) | Split the offline analysis layer into its own repository | Accepted | 2026-08-30 |
| [0147](0147-camera-source-drop-accounting-and-gige-tuning.md) | Fix the camera source-drop double-count, size the GigE transport, and record acquisition provenance | Accepted | 2026-09-01 |
| [0148](0148-per-cue-frequency-calibration.md) | Per-cue frequency calibration (host-commanded corrected tone) | Accepted | 2026-09-01 |
| [0149](0149-debias-veto-when-switch-dominant.md) | Veto the debias auto-trigger while the animal is switch-dominant | Accepted | 2026-09-03 |
| [0150](0150-phase3-auto-extend-trials.md) | Auto-extend the Phase 3 trial plan (and never emit an identity-less cue) | Accepted | 2026-09-09 |
| [0151](0151-recordings-folder-picker-and-low-disk-warning.md) | Operator-pickable recordings folder + low-disk warning on the Session panel | Accepted | 2026-09-09 |
| [0152](0152-ribbon-upcoming-block-trials.md) | Mark upcoming block/probe trials on the Phase 3 ribbon | Accepted | 2026-09-10 |
| [0153](0153-led-fiducial-auto-roi.md) | Anchor the board ROI and pose on the persistent red/green LED fiducials | Accepted | 2026-09-10 |
| [0154](0154-sync-stream-manifest-format-registration.md) | Register the LED clock-fit as a bundle stream (manifest + format v2) | Accepted | 2026-09-11 |
| [0155](0155-records-history-tracked-csvs-and-change-log.md) | Records history - git-tracked CSVs plus an append-only change log | Accepted | 2026-09-11 |
| [0156](0156-recordings-roots-tracked-config.md) | Make the recordings roots tracked project config | Accepted | 2026-09-11 |
| [0157](0157-session-registry-v2-provenance-shrink.md) | Session registry v2 - a self-describing build that can be refused | Accepted | 2026-09-11 |
| [0158](0158-registry-build-refuses-to-lose-sessions.md) | A registry build that would lose sessions is refused, not accepted | Accepted | 2026-09-11 |
| [0159](0159-audit-restarts-summaries-weights-ghosts.md) | Four more integrity checks - restarts, summary-less bundles, weight disagreements, ghost annotations | Accepted | 2026-09-11 |
| [0160](0160-daily-log-v4-split-supplemental-water.md) | Split the free-text supplemental-water cell into millilitres and minutes (daily_log v4, registry v3) | Accepted | 2026-09-11 |
| [0161](0161-animals-json-v2-date-of-birth.md) | Record each animal's date of birth in `animals.json` (schema v2) | Accepted | 2026-09-11 |
| [0162](0162-builders-import-tmaze.md) | Resources builders import the `tmaze` package (delete the mirrored copies) | Accepted | 2026-09-11 |
| [0163](0163-records-consistency-fixes.md) | Records consistency fixes — one % baseline precedence, formula-safe Excel cells, queue-based UI hand-off | Accepted | 2026-09-11 |
| [0164](0164-correct-sensor-state-polarity.md) | Correct the body-beam and lick state polarity in firmware (proto v8) | Accepted | 2026-09-15 |
| [0165](0165-firmware-clock-twins-for-cue-and-reward.md) | Firmware-clock twins for cue onset and reward on the trial row (proto 11) | Accepted | 2026-09-15 |
| [0166](0166-return-cue-firmware-clock-twin.md) | Firmware-clock twin for the return cue too (proto 12) | Accepted | 2026-09-17 |
| [0167](0167-save-phase3-config-on-arm.md) | Persist the live Phase 3 config to phase3.json on arm (save-on-arm) | Superseded by [0243](0243-strict-config-and-no-host-writes-on-start.md) | 2026-09-17 |
| [0168](0168-one-trial-trip-credential.md) | Define "what counts as a trial trip" once, as `trial_trip` | Accepted | 2026-09-17 |
| [0169](0169-trial-trip-requires-unbroken-outbound-leg.md) | A trial trip requires an unbroken outbound leg | Accepted | 2026-09-17 |
| [0170](0170-off-track-perch-releases-the-cue.md) | An off-track "perch" releases the spatial cue | Accepted | 2026-09-17 |
| [0171](0171-uncued-commit-is-not-a-trial.md) | A choice committed with no cue is UNCUED, not a scored trial | Accepted | 2026-09-18 |
| [0172](0172-superseded-attempts-count-toward-water.md) | Count superseded (Repeat/Back) attempts toward the water estimate | Accepted | 2026-09-19 |
| [0173](0173-truthful-command-send.md) | Command sends are truthful — a cue is logged only when it reached the wire | Accepted | 2026-09-19 |
| [0174](0174-durable-and-surfaced-bundle-writes.md) | Make bundle writes durable (fsync) and surface every write failure | Accepted | 2026-09-19 |
| [0175](0175-serial-capture-stamped-at-receipt.md) | Stamp the per-session serial capture at line RECEIPT, not at Tk write time | Accepted | 2026-09-19 |
| [0176](0176-batch-received-lines-per-burst.md) | Batch received serial lines into one Tk callback per burst | Accepted | 2026-09-19 |
| [0177](0177-phase3-in-memory-until-a-session-exists.md) | Phase 3 keeps the planned matrix in memory until a session exists (no host/data orphans) | Accepted | 2026-09-19 |
| [0178](0178-full-verbatim-per-session-serial-capture.md) | The per-session serial capture is the COMPLETE verbatim stream | Accepted | 2026-09-19 |
| [0179](0179-retire-rig-logger-from-the-session-launch.md) | Retire rig_logger from the session launch (bundle self-captures) | Accepted | 2026-09-19 |
| [0180](0180-provenance-block-in-the-session-manifest.md) | Record a provenance block in the session manifest (schema 2->3) | Accepted | 2026-09-19 |
| [0181](0181-camera-clock-facts-in-the-sidecar.md) | Stamp the camera clock honestly and record its facts in the sidecar | Accepted | 2026-09-19 |
| [0182](0182-offset-aware-timestamps-and-format-v4.md) | Offset-aware host timestamps + coordinated format v4 | Accepted | 2026-09-19 |
| [0183](0183-broker-per-client-outbound-queues.md) | Per-client outbound queues in the broker (no slow client can delay the Due) | Accepted | 2026-09-19 |
| [0184](0184-survive-a-mid-session-firmware-reset.md) | Survive a mid-session firmware reset (host side) | Accepted | 2026-09-19 |
| [0185](0185-distance-anchor-deadband.md) | Distance via an anchor + dead-band (stop the jitter creep) | Accepted | 2026-09-19 |
| [0186](0186-per-animal-cue-side-mapping.md) | Per-animal cue->side mapping (`high_tone_is_left` in `animals.json`) | Accepted | 2026-09-20 |
| [0187](0187-disable-hand-edits-during-active-blocks.md) | Disable hand Repeat/Back while an intervention or probe block is running | Accepted | 2026-09-20 |
| [0188](0188-fit-every-bundle-and-surface-sync-status.md) | Fit every bundle's clocks in batch and surface the sync status | Accepted | 2026-09-20 |
| [0189](0189-post-stop-manifest-edit-contract.md) | The post-Stop manifest edit contract (offline tools log to `post_hoc`) | Accepted | 2026-09-20 |
| [0190](0190-phase3-session-cap.md) | Cap a Phase 3 session at N scored trials or M minutes (soft stop) | Accepted (partly superseded by [0279](0279-phase3-tab-settings-switch.md)) | 2026-09-21 |
| [0191](0191-per-animal-reward-volume-from-daily-water.md) | Size the Phase 3 reward per animal from its daily water target | Accepted | 2026-09-21 |
| [0192](0192-surface-session-cap-on-rig-view.md) | Surface the session cap on the Rig view (top banner + red Stop button) | Accepted | 2026-09-21 |
| [0193](0193-firmware-proto-v9-nonblocking-ttl-twins-version.md) | Firmware protocol v9 — non-blocking serial, TTL serial twins, and a VERSION command (Reflash A) | Accepted | 2026-09-21 |
| [0194](0194-reset-only-on-first-serial-open.md) | Reset the Due only on the broker's first serial open, not on reopens | Accepted | 2026-09-22 |
| [0195](0195-operator-drawn-led-board-search-polygon.md) | Confine LED detection to an operator-drawn board search polygon | Accepted | 2026-09-22 |
| [0196](0196-two-pass-event-triggered-led-mapping.md) | Build the LED map with a two-pass, event-triggered detector | Accepted | 2026-09-24 |
| [0197](0197-default-recording-to-h264.md) | Default the camera Format dropdown to H.264, not lossless FFV1 | Accepted | 2026-09-23 |
| [0198](0198-cap-anchor-survives-recording-restart.md) | Anchor the session cap once per arm, surviving a recording restart | Accepted (partly superseded by [0285](0285-start-after-stop-needs-a-fresh-arm.md)) | 2026-09-23 |
| [0199](0199-sync-reads-per-bundle-sensor-polarity.md) | The LED sync reads each bundle's sensor polarity instead of hard-coding it | Accepted | 2026-09-24 |
| [0200](0200-backfill-format-json-firmware-proto.md) | Fill format.json's firmware proto from a version reply that arrives after Start | Accepted | 2026-09-24 |
| [0201](0201-one-active-channel-per-function.md) | The LED sync keeps at most one beam and one lick channel active per frame | Accepted | 2026-09-24 |
| [0202](0202-led-bound-to-a-channel-other-than-its-map-channel.md) | An LED that matches a channel other than its map channel is reported and kept out of the clock fit | Accepted | 2026-09-24 |
| [0203](0203-reward-valves-one-active-group.md) | The reward valves form a one-active group, measured against the channels that fired | Accepted | 2026-09-24 |
| [0204](0204-in-bundle-integrity-audit.md) | Audit each session bundle by reconciling its streams against each other | Accepted | 2026-09-24 |
| [0205](0205-cap-counts-normal-trials-only.md) | The session trial cap counts NORMAL trials only; probe blocks run on top | Accepted | 2026-09-25 |
| [0206](0206-hybrid-led-pairing-nearest-map-led-only.md) | A detected LED blob is only paired with the map LED it is nearest to | Accepted | 2026-09-30 |
| [0207](0207-weight-flag-80-percent-ra26a102.md) | Lower the welfare weight flag from 90% to 80% of baseline (protocol RA26A102) | Accepted | 2026-10-01 |
| [0208](0208-bottle-water-ml-rig-reward-columns.md) | Daily log v5 - `bottle_water_ml`, rig-reward columns, always-sum water total | Accepted | 2026-10-01 |
| [0209](0209-typical-drift-rate-for-short-sessions.md) | Use the rig's typical drift rate when a session cannot pin its own | Accepted | 2026-09-30 |
| [0210](0210-operator-rearm-vs-gate-flicker.md) | Tell an operator re-arm apart from a gate flicker | Accepted (partly superseded by [0279](0279-phase3-tab-settings-switch.md)) | 2026-10-05 |
| [0211](0211-offline-tracking-of-recorded-video.md) | Re-track recorded session videos offline, into a separate file | Accepted | 2026-10-10 |
| [0212](0212-offline-model-registration.md) | Build rat and blocker models from recorded video in the offline tracker | Accepted | 2026-10-10 |
| [0213](0213-offline-workbench-hosts-the-tracking-tab.md) | The offline workbench hosts the live Tracking tab | Accepted | 2026-10-10 |
| [0214](0214-workbench-settings-match-the-command-line.md) | Workbench settings, warm-up, and command-line equivalence | Accepted | 2026-10-10 |
| [0215](0215-workbench-video-player.md) | Workbench video player - one worker thread, exact OpenCV seeking | Accepted | 2026-10-10 |
| [0216](0216-offline-workbench-window.md) | Offline workbench window - layout, file origins, and when to re-track | Accepted | 2026-10-10 |
| [0217](0217-import-legacy-recordings.md) | Importing pre-bundle recordings for offline tracking | Accepted | 2026-10-10 |
| [0218](0218-workbench-presentation-clips.md) | Saving presentation clips from the offline workbench | Accepted | 2026-10-10 |
| [0219](0219-learned-head-point.md) | Track the head with a small learned network, leap-guarded and smoothed only while still | Accepted | 2026-10-19 |
| [0220](0220-record-head-points.md) | Record the learned head points as trailing camera-sidecar columns (format v5) | Accepted | 2026-10-19 |
| [0221](0221-am-noise-cue-live-synthesis.md) | Generate the amplitude-modulated noise cue live in the DAC interrupt | Accepted | 2026-10-19 |
| [0222](0222-phase3-cue-type-per-session.md) | Choose the Phase 3 cue type per session (tone or AM noise) | Accepted | 2026-10-20 |
| [0223](0223-bundle-phase3-copy-records-pulse-used.md) | The bundle's copy of phase3.json records the reward pulse actually used | Superseded by [0277](0277-session-settings-used-record.md) | 2026-10-20 |
| [0224](0224-dlc-live-head-preview.md) | Preview DeepLabCut-Live head tracking from a helper process, on a crop around the rat | Accepted | 2026-10-20 |
| [0225](0225-dlc-live-crop-fallback.md) | DLC-Live crop fallback - hold the last CoM, then crop the ROI | Accepted | 2026-10-21 |
| [0226](0226-derived-data-folder.md) | Derived data lives in its own folder, pipeline first, with a manifest per session | Accepted | 2026-10-21 |
| [0227](0227-offline-dlc-over-all-sessions.md) | Offline DeepLabCut over all sessions (`dlc_offline`) | Accepted | 2026-10-21 |
| [0228](0228-dlc-offline-no-animal-is-done.md) | `dlc_offline` - a video with no animal counts as done | Accepted | 2026-10-22 |
| [0229](0229-dlc-offline-best-skeleton-per-frame.md) | `dlc_offline` keeps the best skeleton on each frame, not DeepLabCut's stitched track | Accepted | 2026-10-22 |
| [0230](0230-dlc-head-as-task-position.md) | Let DeepLabCut-Live's head centre drive the task, with the CoM as fallback | Accepted | 2026-10-22 |
| [0231](0231-dlc-frames-to-label.md) | Which frames to label for the next DeepLabCut retraining (`dlc_pick_frames`) | Accepted | 2026-10-28 |
| [0232](0232-dlc-offline-session-selection.md) | Choosing which sessions offline DeepLabCut runs on | Accepted | 2026-10-28 |
| [0233](0233-probe-random-start-in-initiation-window.md) | Draw a random start trial inside each probe initiation window | Accepted | 2026-10-29 |
| [0234](0234-no-closed-loop-schedule-shaping.md) | Turn off the same-side run cap by default; no closed-loop shaping of the trial schedule | Accepted | 2026-12-03 |
| [0235](0235-rig-wide-notes-log.md) | A rig-wide notes log in the resources repo, linked to sessions by period | Accepted | 2026-12-03 |
| [0236](0236-snapshot-carries-excursions.md) | The published Phase 3 snapshot carries the excursion log | Accepted | 2026-12-03 |
| [0237](0237-metrics-tab-mirrors-progress-dashboard.md) | The live Metrics tab mirrors the offline progress dashboard | Accepted | 2026-12-03 |
| [0238](0238-reward-send-guards-and-active-liquid.md) | Count only rewards that were sent, and convert pulses on the liquid actually in the line | Accepted | 2026-12-04 |
| [0239](0239-excursion-labels-weight-before-t0-safe-shutdown.md) | Label excursions by the task's decision, ask for the weight before t0, and shut the rig down in a safe order | Accepted | 2026-12-04 |
| [0240](0240-camera-close-sync-and-cpu-affinity.md) | Close each video before the next starts, name the real animal in the sidecar, lock .pfs loads while recording, and keep rig programs off the faulty CPU core | Accepted | 2026-12-04 |
| [0241](0241-cam-block-id-wraparound.md) | Count camera frame numbers across the 65535 -> 1 wrap | Accepted | 2026-12-05 |
| [0242](0242-animals-json-v5-and-forward-compatible-writer.md) | animals.json v5 (cohort / active) and a roster writer that keeps fields it does not know | Accepted | 2026-12-05 |
| [0243](0243-strict-config-and-no-host-writes-on-start.md) | Reject unknown phase3.json keys and block arming on a bad file, warn about every unreadable settings file, stop Start writing tracked host files, and give Phase 3 its own reward gap | Accepted (partly superseded by [0277](0277-session-settings-used-record.md), [0279](0279-phase3-tab-settings-switch.md)) | 2026-12-05 |
| [0244](0244-session-metadata-contract.md) | Label every session with its mode, epoch, day group, test flag and ephys slot in one format change, and make the registry, checkers and offline tools respect them | Accepted | 2026-12-06 |
| [0245](0245-rules-shaping-session-mode.md) | Record Rules Shaping (Phase 1 / 2) sessions as full bundles: the Task tab's selector is the session mode, Start checks Free Roam instead of Phase 3, and rule-fired reward water is counted in the summary | Accepted (partly superseded by [0281](0281-rules-tab-settings-switch.md)) | 2026-12-06 |
| [0247](0247-firmware-line-truncation-and-flash-script.md) | Drop serial lines that don't fit instead of cutting off their newline, read one command per pass, and flash with a script that stamps the commit | Accepted | 2026-12-05 |
| [0248](0248-reload-roster-and-calibration-at-arm.md) | Re-read the roster and reward calibration at arm, block Start if they changed since, lock the overridden Pulse box, and warn on uncalibrated tones | Accepted | 2026-12-05 |
| [0249](0249-bundle-relative-stream-paths.md) | Store manifest stream paths relative to the bundle folder (schema 6), list the camera stats / DLC head / background files, and audit a copy from its own files | Accepted | 2026-12-06 |
| [0250](0250-unwrapped-block-id-in-dlc-head.md) | Write a never-restarting frame counter (`cam_block_id_unwrapped`) into the DLC head file, and unwrap camera frame ids by the shortest step so a late row at a restart is not a second restart | Accepted (partly superseded by [0252](0252-complete-format-json-and-shared-block-id-anchor.md)) | 2026-12-06 |
| [0251](0251-clock-fit-segment-bounds.md) | Record where each firmware-clock segment runs (`segment_bounds`) in the clock fit, and apply a saved fit from an event's firmware ms and host time (`apply_clock_fit` / `invert_clock_fit`, also in both examples) | Accepted | 2026-12-06 |
| [0252](0252-complete-format-json-and-shared-block-id-anchor.md) | List every bundle file and its columns, the frame-counter cycle and the head-direction axes in `format.json` (format 8), and write `cam_block_id_unwrapped` into the video sidecar, counted from an anchor shared with the DLC head file | Accepted | 2026-12-07 |
| [0253](0253-save-model-stores-current-settings.md) | Save model stores the tracker settings in force at Save (not those at registration), keeps the registration settings for reference, and names changed measurement settings | Accepted | 2026-12-07 |
| [0254](0254-bench-test-run-switch.md) | A yellow Bench / Test Run switch on the Session panel writes the session to `bench_tests/` and labels it `test`, asking first when the Animal ID is a rostered rat | Accepted | 2026-12-07 |
| [0255](0255-visible-runtime-errors.md) | Background errors (actuation, tracker, camera, DeepLabCut, Phase 3 sends, `TXDROP` rise, summary build) go to one register: a rate-limited console line, a red badge in Experiment Control and one session note per source | Accepted | 2026-12-07 |
| [0256](0256-reward-echoes-and-legacy-folder.md) | Only reward-spout `SOL` echoes (columns 0-2) stamp a trial's `reward_cmd_fw_ms`; `maze_gui` starts only when run and says its water is not counted; retired scripts move to `host/legacy/`; `records_git` runs git without a console window | Accepted | 2026-12-07 |
| [0257](0257-manual-pulse-file-in-the-bundle.md) | New bundle file `task/manual_pulses_<id>.csv`: every Experiment Control Solenoid-test press sent during the recording (any valve), with its firmware echo time matched within 0.5 s; `bundle_audit` checks its counted rows against `manual_water`; bundle format 9 | Accepted | 2026-12-07 |
| [0258](0258-machine-local-overrides-and-day0.md) | This PC's interpreter paths and CPU avoid-list go in git-ignored `host/machine_local.json` (four allowed keys); a missing env is found by name next to the running conda; no guessed 600/601/602 roster; exact env exports in `envs/` and `docs/day0-setup.md` | Accepted | 2026-12-07 |
| [0259](0259-dev-isolation-completed.md) | The dev preflight also turns off the `Z:` archive list, sends derived data to scratch and points the records builders at the dev code, then checks every location is in dev or scratch | Accepted | 2026-12-08 |
| [0260](0260-dev-worktree-records-guard.md) | The dev copy of the code (a git worktree, `.git` is a file) refuses to use the records when `OS_CODE_T_MAZE_RESOURCES` is not set, instead of falling back to the live records next to it; `start_rig.bat` shows the message first; the live clone is unchanged | Accepted | 2026-12-08 |
| [0261](0261-start-refuses-a-rat-phase3-was-not-armed-for.md) | Session Start refuses (no "start anyway") when the Animal ID differs from the rat of the Phase 3 run it would take over, gate open or closed, compared through the roster; a blank box at arming counts as another rat; Rules Shaping is not checked | Accepted | 2026-12-08 |
| [0262](0262-cap-clock-belongs-to-the-run.md) | The session-cap clock is read from the run itself, not a snapshot copy, and written only by the actuation thread (no false "0 normal trials" cap after a re-arm); a run that begins after Start is still capped; Restart during a recording asks whether to keep counting the limit (default) or start a fresh one, and its water still counts (summary schema 11); an untick and re-tick inside one poll still re-arms; Start refuses while a re-arm has not begun | Accepted | 2026-12-08 |
| [0263](0263-shaping-reward-in-microlitres.md) | Shaping rewards are sized when "Arm rules" is ticked: the rat's roster `reward_ul`, else the profile rule's `reward_ul` (shipped profiles: 70 uL), else its typed `pulse_ms`; converted as the cued task does (70 uL sucrose = 365 ms) and only on a measured curve; orange line when not the roster volume; recorded in `provenance.rules.rewards`; Start refuses another rat or a roster/calibration changed since arm | Accepted (partly superseded by [0281](0281-rules-tab-settings-switch.md)) | 2026-12-09 |
| [0264](0264-guards-shared-by-the-task-tabs.md) | Guards the Rules and Phase 3 tabs both need are written once, in the pure core; first case: one list of the firmware words that mean Free Roam, in `session_start.py`, imported by both tabs; then (WP-4G2) every Start refusal in `session_start.py`, each look-alike pair one check with each tab's wording | Accepted | 2026-12-10 |
| [0265](0265-one-task-interface-for-the-session-panel.md) | The Session panel asks one written, grouped task interface (16 methods) that the Rules and Phase 3 tabs and a "no task" stand-in answer, instead of 36 "does this tab have this method?" checks; Start uses the roster copy of the session's own tab, a start check that raises refuses Start, an error inside a tab at Start/Stop goes to the badge and a note, and each tab's gate yes/no comes from its reason | Accepted | 2026-12-10 |
| [0266](0266-rules-warns-about-skipped-calibration-rows.md) | The Rules tab names unusable `reward_calibration.csv` rows on its reward line at arm, in Phase 3's wording (a warning, not a refusal); the rows are counted in the same read as the curve (`reload_calibration` returns the count), so the note always describes the curve in use | Accepted | 2026-12-10 |
| [0267](0267-rules-refuses-to-arm-on-a-broken-rules-json.md) | While `rules.json` cannot be used, ticking "Arm rules" is refused (box unticked, one error), the reward line keeps an orange warning until a clean reload, and the file is on the start-up list until then; the three sentences are shared with Phase 3 in `core/config_problems.py` (Phase 3's text unchanged); a refused tick no longer empties the count of rewards given before Start | Accepted | 2026-12-10 |
| [0268](0268-rules-shows-a-failed-reward-send.md) | A Rules reward that did not reach the Arduino raises the red badge (`rules_reward_send`), adds an `auto:send_failed` session note and a `send_fail:N` counter on the Rules status line, as Phase 3 does; the three texts are shared functions in `reward_dispatcher.py` (Phase 3's words unchanged); the no-dispatcher test path reports the same way; Start drops tab notes queued between sessions, so they cannot land in another session | Accepted | 2026-12-10 |
| [0269](0269-rules-shows-a-log-write-failure.md) | A rule-event file the Rules tab cannot write puts a lasting `!! DISK WRITE FAILED` on its log line (a session file that could not be opened warns until Stop, the loose fallback file is named on screen and in a session note) and raises the red badge (`rules_log_file`, so one `auto:write_failed` note); Phase 3's trial/excursion write failures join the badge too; one shared `disk_write_warning` wording (no words change); the Session panel status line is unchanged (ADR-0245) | Accepted | 2026-12-10 |
| [0270](0270-phase3-refuses-a-volume-without-a-measured-curve.md) | Phase 3 undoes a tick of Arm when the rat's roster volume (`reward_ul` or `daily_water_ml`) has no measured calibration curve for the liquid in the line, or the curve gives no time above 0 ms, in one refusal sentence shared with shaping (`cannot_size_text`); a roster-sized width is kept from the tick until untick (preview, Restart and Start's record agree with the run), with a warning if the Reward field changes; a curve with measured rows ignores its seed rows; the Pulse-field path and the summary are unchanged | Accepted (partly superseded by [0279](0279-phase3-tab-settings-switch.md)) | 2026-12-10 |
| [0271](0271-a-missing-settings-file-is-listed-and-refused.md) | A missing `rules.json` or `phase3.json` is on the start-up list and blocks arming, in one plain shared sentence ("the file is missing (restore it with: git checkout -- host/<file>)"); Phase 3 no longer arms quietly on its built-in defaults (Save refused, a Reload while armed keeps the run); the Cue calibration page warns whenever Phase 3 would refuse `phase3.json` (same strict check); `phase3.json`'s note no longer says "delete to reset" | Accepted | 2026-12-10 |
| [0272](0272-one-off-first-reward-in-shaping.md) | A well rule can give one free first reward per recording (`first_reward`, on `well_arrival` or `well_lick`, optional `first_reward_max_topups`, default 0), on for Phase 1 only; the Rules tab, not the engine, remembers it was given so Save / Reload / a Phase switch / re-arm cannot repeat it; a rat already in the hub must leave and come back; an earned reward first uses it up (`first_reward_skipped` row); a blocked one stays owed until the next arrival; summary schema 12 adds `estimated_water.first_reward_pulses` to a Rules Shaping summary | Accepted | 2026-12-10 |
| [0273](0273-shaping-session-limit.md) | A shaping profile can carry `session_limit` (`max_rewards`, `max_minutes`; shipped Phase 1/2a/2b: 150 rewards / 45 min); only `prime`, `first_reward` and `first_reward_topup` sent after Start count; fixed at Session Start (Save / Reload / Phase switch / re-arm keep it); once reached the last reward keeps its lick top-ups, the next reward is refused (`suppressed`, reason `session_limit`) and the rules stop, like Phase 3 after its cap; one `auto:cap_reached` note, the red Stop button, the Rig-view banner; count named on a tie; editable in the Rules editor; summary schema 13 adds `session_limit` to a Rules Shaping summary | Accepted (partly superseded by [0281](0281-rules-tab-settings-switch.md), [0309](0309-limits-and-session-water-from-the-delivery-ledger.md)) | 2026-12-10 |
| [0274](0274-per-rat-cued-presets.md) | A rat's `task_preset` cell (`animals.json` v6) names a preset in `host/phase3_presets.json`, laid over `phase3.json` in memory (never edited); a preset may hold only the sound, noise rates, tone pitches, probe window/length and session limit; refusals for an unreadable file, unknown name, other key, bad value, uncalibrated tone (both pitches played), limit above the schedule length, blank side; a blank cell is never refused; two templates (`template_tones`, `template_am_noise`); no screen change (WP-4M5b) | Accepted (key list extended by [0278](0278-settings-core-files-or-tab.md)) | 2026-12-11 |
| [0275](0275-cued-presets-applied-shown-and-recorded-at-arm.md) | Phase 3 looks up and checks the rat's cued preset at each Arm (a problem undoes the tick) and keeps it for the run (through a paused untick, a Reload, the daily-water reward sizing and the noise firmware check); the preset's sound wins over the tab's cue type, whose buttons lock with a "set by preset" label but keep their own value for Save and the next rat; a preset line previews the next arm and shows the armed one; the presets file blocks Start when changed after Arm, is copied to the bundle and named in the manifest (`cued_preset`) only for preset sessions; the bundle `phase3.json` records `<key>_field` / `<key>_source`; task method `config_files`; Roster tab preset column, and `task_preset` / `high_tone_is_left` in the Roster change log | Accepted (partly superseded by [0277](0277-session-settings-used-record.md), [0279](0279-phase3-tab-settings-switch.md)) | 2026-12-11 |
| [0276](0276-probe-this-session-tick.md) | A "Probe this session" tick on the Phase 3 tab decides whether the probe runs, for every rat (Cohort 1 included; owner), unticked by default; read at Arm and kept for the run (paused resume, Restart, Stop while armed); locked while armed or recording; back to unticked when the Animal ID changes or a session stops; window and length still from the preset or `phase3.json`, whose `enabled` is only recorded; bundle `phase3.json` records `probe_blocks.enabled_field` / `enabled_source` | Accepted (partly superseded by [0277](0277-session-settings-used-record.md), [0279](0279-phase3-tab-settings-switch.md)) | 2026-12-11 |
| [0277](0277-session-settings-used-record.md) | A Phase 3 bundle lists the settings it ran on in `config/session_settings_used.json` (v1: `schema_version, session_id, session_mode, stage, task_label, settings_from`, then `{setting, value, source}` rows; source `tab` for every value the tab holds, `animals.json`, `preset:<name>` or `phase3.json`; rows `animals.reward_ul` / `animals.daily_water_ml`; no seed row); the bundle `phase3.json` is the file as the tab loaded it, byte for byte; summary reads the record and falls back for older bundles; supersedes the bundle-copy parts of 0223 / 0243 / 0275 / 0276 | Accepted (row layout amended by [0283](0283-settings-in-effect-marks.md); fallback narrowed by [0288](0288-require-evidence-for-session-settings.md)) | 2026-12-11 |
| [0278](0278-settings-core-files-or-tab.md) | A pure core (`core/phase3/settings_source.py`) gives every Phase 3 setting and its source for "Settings from: Files" (`phase3.json` + preset + roster reward and side + probe tick) or "Tab" (a complete set of boxes; settings with no box say `phase3.json`; no roster rows; `reward.reward_ul`), plus the "Tab" Arm refusals (invalid value, uncalibrated tone, AM noise below protocol 11 or not yet reported, limit beyond the schedule, uL with no measured curve); probe on/off joins the preset keys, the probe row is always `tab`; `phase3.json` probe off, the four presets on; no screen change | Accepted | 2026-12-11 |
| [0279](0279-phase3-tab-settings-switch.md) | The Phase 3 tab gets "Settings from: Files / Tab" (Files: boxes show phase3.json + preset + roster, greyed except seed and probe tick; Tab: the boxes decide, starting from the Files values; back to Files on a new Animal ID and after Stop); new boxes (noise rates, tone pitches, probe windows and length, session limit, FAST/HIGH side, uL / ms reward); every value frozen for the recording, boxes / Save / Reload greyed while armed or recording; a "no side" Tab refusal; `reward.reward_ul` default volume (roster `reward_ul` > it > `daily_water_ml` > Pulse ms); "Save to phase3 defaults" with a confirm list; probe tick defaults to the preset's / phase3.json's; `cued_preset` `"used": false` under Tab (its presets file no longer blocks Start); supersedes parts of 0070, 0190, 0210, 0243, 0270, 0275, 0276 | Accepted | 2026-12-11 |
| [0280](0280-shaping-settings-record.md) | An armed Rules Shaping bundle writes `config/session_settings_used.json` too (`session_mode` `rules`, `task_label` `shaping`, `settings_from` `files`), built by `core/rules_settings.py`: `rules.active_profile` (`tab`), the profile's `defaults.*`, the limit in force, each rule's fields as written (`rules.json`; a left-out field has no row), each enabled rule's `reward_ul` / `pulse_ms` as sized at Arm (`animals.json` when the roster sized it), and the roster rows; no record when `rules.json` did not load or the rules were not armed at Start; the non-stem "Apply" control found dead since 0068 (left for WP-4M8d3) | Accepted (partly superseded by [0282](0282-rules-defaults-table.md); rows amended by [0283](0283-settings-in-effect-marks.md)) | 2026-12-12 |
| [0281](0281-rules-tab-settings-switch.md) | The Rules tab gets "Settings from: Files / Tab" (Files: `rules.json` + the rat's roster `reward_ul`, shown "from animals.json" in the greyed editor; Tab: the editor's boxes run unsaved, starting from the Files values; back to Files on a new Animal ID and after Stop); the rules, rewards and limit fixed at a fresh Arm for the recording (a re-tick inside it resumes); switch / editor / Save / Reload / Phase greyed while armed or recording, so no `profile_set` / `rules_saved` / `rules_reloaded` rows; a phase change or Reload under Tab refills and keeps Tab; Save writes what is shown after an OK / Cancel change list and changes nothing if refused; the dead Shaping row removed (FW-0093); Start refuses unarmed rules (no "start anyway?"); a Tab record (`settings_from` `tab`, boxed settings `tab`, no `animals.*` rows); supersedes parts of 0028, 0031, 0245, 0263, 0273 | Accepted | 2026-12-14 |
| [0282](0282-rules-defaults-table.md) | One table of defaults per shaping rule type (`core/rules_defaults.py`, the constructors' own values); `rules.json` is completed at load (profile `defaults` laid key by key over the top-level ones), so the editor and the record show every field, filled values labelled `rules.json`; unknown keys and the old `cooldown_ms` / `prime_on_arrival` refused in the live file; Save writes complete rules; bundle `config/rules.json` byte for byte as loaded or saved; the well rules' unused `min_confidence` removed; no "ignored" note for the rule type's own width; same rewards for Phase 1 / 2a / 2b | Accepted (decision 5's reason field dropped by [0283](0283-settings-in-effect-marks.md)) | 2026-12-12 |
| [0283](0283-settings-in-effect-marks.md) | `session_settings_used.json` v2: a row whose setting had no effect (switched off by another setting the code reads: bias blocks the generator did not run, tone pitches under AM noise, probe length with the tick off, `nonstem_reward_prob` outside `choice`, a disabled rule, ...) carries `in_effect: false`, no reason field, absent = in effect; values and sources unchanged; `session_registry.csv` v7 replaces `high_tone_hz` / `low_tone_hz` with `cue_set`, a word generated from the cue values (`am_noise_32_2`), described once in the new lookup table `session_registry_cue_sets.csv` (`cue_set, cue, stimulus, parameter, value`) | Accepted | 2026-12-12 |
| [0284](0284-free-recording-session-mode.md) | A third Task-tab choice "Free Recording" (`session_mode` `free`): camera, serial and settings with no rules engine and no Phase 3, water by hand only; selecting it disarms both tabs, always offered; auto stage "Free"; weight prompt as usual; Start needs Free Roam, no task refusal; minimal summary (no task section, `estimated_water` null, no excursion counts, hand-given water always shown), summary v14; `session_settings_used.json` with its header and an empty `settings` list; `FreeTask` core; the bundle checker wants no task file and every REWARD line counted as a hand press | Accepted | 2026-12-13 |
| [0285](0285-start-after-stop-needs-a-fresh-arm.md) | A Phase 3 Start after a Stop that left "Arm Phase 3" ticked is refused until an untick and re-tick (a gate reopen or tracking toggle does not count; checked after the other-rat refusals); the new session gets a fresh run and limit, a new trial order (seed redrawn at the untick, or at Stop if already unticked, unless `phase3.json` pins it), the probe tick back at the rat's default, so each bundle holds only its own trials and water; at Start an information-only `auto:earlier_session` note names every earlier Phase 3 session of the same rat today since the program opened (trials, task water, probe); supersedes 0198 points 1 and 3 for a Start after Stop | Accepted (partly superseded by [0287](0287-stop-closes-the-task.md)) | 2026-12-14 |
| [0286](0286-reserve-recording-folder.md) | Reserve a new recording folder before opening any writer | Accepted | 2026-12-14 |
| [0287](0287-stop-closes-the-task.md) | Stop ends automatic activity before video close, saves captured events and leaves read-only results (FW-0113) | Accepted | 2026-12-14 |
| [0288](0288-require-evidence-for-session-settings.md) | Require evidence of the settings used; only identifiable historical Phase 3 copies can stand in for a settings record | Accepted | 2026-12-15 |
| [0289](0289-prepare-one-session-plan.md) | Prepare one experimental plan from a named procedure, animal, declared liquid and measured calibration; check shaping evidence | Accepted | 2026-12-15 |
| [0290](0290-pilot-procedures.md) | Prepare five named pilot procedures with separate guidance, first-frame choice and one optional probe | Accepted; defaults amended by [0326](0326-cohort-2-pilot-defaults.md) | 2026-12-15 |
| [0291](0291-preview-one-session.md) | Keep edits with one selection, preview the prepared schedule and reject nonpositive active shaping caps | Accepted | 2026-12-15 |
| [0292](0292-record-prepared-plan.md) | Preserve prepared settings, original inputs and the initial schedule separately from adaptive trial history | Accepted | 2026-12-15 |
| [0293](0293-shaping-preview.md) | Run and record the shaping procedure shown in the preview; keep shared edits separate | Accepted | 2026-12-15 |
| [0294](0294-prepared-cued-session.md) | Run and record the cued preview with its calibrated sound and reward; check the initial schedule separately from adaptations | Accepted | 2026-12-15 |
| [0295](0295-recheck-session-preview.md) | Recheck the preview at Start and after prompts; clear invalid assignments before parsing draft numbers | Accepted | 2026-12-15 |
| [0296](0296-scope-context-by-risk.md) | Scope context by responsibility and review by risk; keep the design independent of local tooling | Accepted | 2026-12-15 |
| [0297](0297-confirm-recording-at-start.md) | Confirm video and required files before ACTIVE; preserve failed attempts without registering a session | Accepted | 2026-12-15 |
| [0298](0298-retire-restart.md) | Remove in-session Restart and its limit pop-up; Stop then Start is the only fresh run; historical Restart files stay readable | Accepted | 2026-12-15 |
| [0299](0299-start-only-activation.md) | Only successful Session Start enables a task; exclude closed movement and recheck automatic commands at send | Accepted | 2026-12-15 |
| [0300](0300-training-clock-starts-at-start.md) | Training time starts at Start and subtracts pauses only; limit expiry is latched; no detection-based clock start | Accepted | 2026-12-15 |
| [0301](0301-pause-resume-and-limit-on-both-tasks.md) | Pause, Resume and the training limit work the same on both tasks; Pause drops unsent rewards, limit fires with no frame; summary v15 `training_clock` | Accepted | 2026-12-15 |
| [0302](0302-lick-order-and-attempt-endings.md) | A lick received before its reward is neither its collection nor a top-up (DC02-LICK-ORDER); trial CSV proto 14 adds `ended_by` / `interrupt_*` columns and the audit checks them; `lick_time_iso` documented as a receipt time | Accepted | 2026-12-15 |
| [0303](0303-interrupted-attempts-in-both-tasks.md) | Pause and Stop label the open attempt as interrupted; a trial paused before its choice re-runs as a new attempt (edit = pause) after a fresh departure; a scored choice moves on; Stop fills session_cap.reached when the clock had expired (DC07B-LIMIT-REASON); shaping logs an interrupted event for a dropped credit or visit | Accepted | 2026-12-15 |
| [0304](0304-remove-back-and-keep-a-started-trial-past-the-limit.md) | Remove the Phase 3 Back button (it could lose an unfinished return's attempt); a started trial still finishes after the limit even if the rat retreated to the hub | Accepted | 2026-12-16 |
| [0305](0305-remove-the-phase3-repeat-button.md) | Remove the Phase 3 Repeat button (a lick after it could credit an older unlicked reward); a lick never falls back past a newer reward | Accepted | 2026-12-16 |
| [0306](0306-declare-the-liquid-in-each-reward-valve.md) | Declare the liquid in each reward valve (R1-R3 per port) on the Task tab; the task rewards from R2; Session Reward field and Rules side boxes retired; every bundle records `config/valve_liquids.json` (format 10); calibration rows gain a `valve` column (blank = R2) | Accepted | 2026-12-16 |
| [0307](0307-one-delivery-ledger-and-the-uncalibrated-valve-toggle.md) | One delivery ledger for task and manual valve commands (`task/deliveries_<id>.csv`, format 11): an echo credits only a unique command within 1 s, uncertain writes never retried; uncalibrated reward valves greyed out during recordings unless allowed, their water counted as unknown | Accepted | 2026-12-16 |
| [0308](0308-reward-events-and-volume-from-the-delivery-ledger.md) | Reward events and volume from the delivery ledger: an earned or free reward is an event only when sent; top-ups and manual presses never; supported, unknown-volume, uncertain and undelivered commands kept apart; a missing echo stays supported | Accepted | 2026-12-16 |
| [0309](0309-limits-and-session-water-from-the-delivery-ledger.md) | The shaping limit counts sent `prime` / `first_reward` on center R2 only (no top-ups, presses, other ports or valves); both tasks' summary water and logged reward volume are the ledger's frozen per-delivery volume; the audit checks both against `task/deliveries_<id>.csv`; text summary adds task + manual and uncertain lines; no schema bump; unknown and R1/R3 presses stay out of the registry for now | Accepted | 2026-12-16 |
| [0310](0310-earned-rewards-in-the-benchmark-window.md) | A Rules summary (schema 17) adds `progression`: sent earned rewards within the saved benchmark's window of training time, the time observed and the saved benchmark, with no verdict; unsent earned grants shown beside; missing evidence is `null` or a lower bound; the operator judges | Accepted | 2026-12-16 |
| [0311](0311-count-repeated-trials-once-in-the-registry.md) | Registry schema 8: a recording continued mid-task counts only the trials and task water it did not share with an earlier recording of the same animal and day (`history_flag` says so; water blank when the share is unknown); the animal comes from Start's records, never a conflicting summary; Restart runs not summed (FW-0102 not needed) | Accepted | 2026-12-17 |
| [0312](0312-one-daily-water-calculation-and-identity-corrections.md) | One daily water calculation (core/records/daily_water.py): each session once, bottle and supplement once, 10% sucrose and water credited 1:1, remaining supplement withheld whenever anything is unknown; registry schema 9 adds delivered liquids and unknown/uncertain delivery counts; logged identity corrections (identity_corrections.csv): disputed counts for neither animal and flags both, confirmed counts once for the corrected animal, originals never edited | Accepted | 2026-12-17 |
| [0313](0313-daily-water-on-screen-and-per-session-results.md) | The daily water account on screen: the Stop status line and the Records Manager use one gatherer (core/records/today_water.py) that reads the day from the bundle folders (the just-closed session counts once, an unreachable root withholds the estimate); clock times are never shown as water; an Animal identity correction form and Commit records list identity_corrections.csv; registry schema 10 adds `earned_in_window`; no per-phase training-day count (the operator decides) | Accepted | 2026-12-17 |
| [0314](0314-video-segments-tracking-file-and-their-readers.md) | Video segments and the tracking file defined before any writer (core/session/recording_layout.py): format 12 manifest `video` block (segments with start/end and why, segment 1 keeps `<id>.mp4`, later `<id>_vNN`), `tracking/<id>_tracking.csv`; the audit checks each segment and coverage gap (off by choice = note, lost/unknown = warning) and tracking gaps over 5 s; a failed Start is an audit error and offline tracking never touches it; one-video tools refuse segmented sessions (FW-0117); `FORMAT_VERSION` 12 moves with the DC12b writer | Accepted | 2026-12-17 |
| [0315](0315-session-tracking-file-and-segment-history.md) | The session tracking file and segment history are written (format 12, manifest schema 7): the camera writes every tracker result from Start to Stop on its own thread (core/session/tracking_log.py), linked to a video frame only when the encoder confirms that frame for that recording (else blank; wait at most 2 s); one unwrapped frame id shared with segment 1; the file is required at Start; a stopped video ends `lost`; tracking off at Start is an audit note | Accepted | 2026-12-17 |
| [0316](0316-three-recording-controls-and-reset-after-each-session.md) | Bench / Test Run, Save bundle and Record video on the Session panel (core/session/recording_choices.py): experiments always save, video needs saving, type and saving fixed at Start; an unsaved bench test runs in a removed temporary folder with no video; video off/on during a session adds operator-ended/started segments with the same id, plan, clock and task file; every completed session returns to Experimental, saving, video on, with a notice | Accepted | 2026-12-17 |
| [0317](0317-fault-priority-and-storage-thresholds.md) | Rig faults ranked and storage thresholds set from measured rates (core/session/fault_policy.py, core/disk_space.py): a lost behavioural record ends training for the session and blocks manual rewards; camera, tracker (no usable answer for 2 s, never an unseen rat) and requested-video loss pause now; tracking switched off pauses; the head helper stopping only warns; Start needs (measured rate x 1.5) x time limit (90 min without one) + 2 GB; critical and urgent space at 10 and 2 min of recording; Resume needs no pausing fault and a confirmed new segment | Accepted | 2026-12-17 |
| [0318](0318-protective-pause-and-recovery.md) | The fault policy applied (WP-DC14b): the Session poll assesses camera, tracker, writers, video and space; pausing faults pause the task with the fault as cause and never resume by themselves; Resume is refused while a fault remains or until a new `recovery` segment saves; a lost record halts and latches; failed-segment partial video files are kept as `.partialK`; Start refuses when the drive is too small | Accepted | 2026-12-17 |
| [0319](0319-experimenter-profiles.md) | Experimenter profiles (WP-H1): `start_rig.bat` / `start_records.bat --profile INITIALS` load `host/experimenter_profiles/<INITIALS>.json` (write, scan and archive folders; a broken profile refuses launch, never falls back); per-profile session registry; roster v7 per-rat `experimenter`; under a profile Start refuses a rat that is unassigned or someone else's (`000` and Bench exempt), the Records Manager's daily views show only that person's rats and the folder controls are locked; no profile = today's folders, a "No profile" label and a confirmation for an assigned rat | Accepted | 2026-12-17 |
| [0320](0320-video-loss-detection-and-one-video-reader-checks.md) | Review D fixes to the fault policy and readers: a lost record latches when a command or manual reward asks, not at the next poll; a writer saving no frame for 2 s while the camera delivers is lost video, and video lost with its file open ends that segment `lost`; Resume waits for a recovery segment that has saved a frame; a close that times out or fails ends the segment `lost` with `close_incomplete` (audit error); a failed segment 1 keeps its partial files; one-video tools refuse a folder the manifest does not confirm | Accepted | 2026-12-17 |
| [0321](0321-pause-before-closing-lost-video-and-water-across-aliases.md) | Review D round-3 fixes: the poll pauses (withdrawing task permission) before it closes a lost segment; a frame write that fails just before Stop makes `stop_recording()` False, so the segment ends `lost` with `close_incomplete`; the DLC task-position switch and the Camera tab's Record button are locked for the whole session; the day's daily row is found under every roster name (rows that disagree withhold the estimate), from the roster as saved now; the audit reports an empty segment as an error and a short one as a warning; nothing is written after the first failed frame; a recovery segment keeps the lost segment's close result; one shared step pauses first for a camera that stopped by itself; an empty or unreadable later sidecar is an audit error; Resume without video after a loss asks to confirm and notes `auto:resume_without_video` | Accepted | 2026-12-17 |
| [0322](0322-dlc-spatial-frame-pick.md) | Pick frames to label by where in the maze the model misses the head (`dlc_pick_frames --strategy spatial`) | Accepted | 2026-12-17 |
| [0323](0323-dlc-overlay-neck-head-line.md) | Draw the DLC overlay's head-direction line from the neck through the head centre | Accepted | 2026-12-17 |
| [0324](0324-dlc-head-plausibility-check.md) | Reject a DLC head centre that is off the body before it drives the task | Accepted | 2026-12-17 |
| [0325](0325-gate-4-i-migration-and-rollback.md) | Gate 4-I upgrades records in place (v4/v5/v6 rosters saved once prepare identical plans; unknown keys kept) and rolls back to `pre-gate-4-i`, the live commit rechecked on the day (`b756fd4` on 2026-12-18), with its tracked settings; untracked settings backed up, left in place; later records kept; while rolled back: Cohort 1 only, no `sync_fit` on post-gate sessions (drops labels and video segments), profile-less shortcuts, Generate once; RJ's first profiled Records Manager needs Generate; DC15 closes after FW-0108 is fixed | Accepted | 2026-12-18 |
| [0326](0326-cohort-2-pilot-defaults.md) | Cohort 2: one lick top-up after the free reward and each earned reward in Habituation; 2/32 Hz for the AM pilot | Accepted | 2026-12-18 |
| [0327](0327-gate-and-operator-handover.md) | Separate Gate 4-I from operator handover; check conflicting recording evidence manually | Accepted | 2026-12-18 |
| [0328](0328-gui-verification-by-risk.md) | Match GUI development checks to the effect of the change | Accepted | 2026-12-19 |
| [0329](0329-rig-view-space-priority.md) | Give session controls, faults and camera status first claim on Rig view space; add Mark moment | Accepted | 2026-12-19 |
| [0330](0330-camera-led-rig-view.md) | Offer a camera-led Rig view, chosen once at launch; one controlling window per PC | Accepted | 2026-12-19 |
| [0331](0331-one-based-trial-numbers-for-people.md) | Show one-based trial numbers to people; keep zero-based indices in data | Accepted | 2026-12-19 |
| [0332](0332-fresh-procedure-choice.md) | Choose the procedure afresh for every session; the Task tab does not show the roster's assignment | Accepted | 2026-12-19 |
| [0333](0333-setup-line-flush.md) | Flush the center R2 line from Setup, outside sessions, at its own width; reset the Solenoid test width at Start | Address corrected by 0339 | 2026-12-20 |
| [0334](0334-background-check-beside-the-camera.md) | Check the background beside the camera: requested vs captured, mask at the same scale, linked cursor | Proposed | 2026-12-20 |
| [0335](0335-tracking-startup-per-experimenter.md) | Optional `tracking_startup` block in an experimenter profile: tracking on, a named model, DLC-Live, head for the task, applied at launch with each step's state on Setup → Tracking; never substitutes, captures or starts; Session panel shows the task's position source (partly supersedes 0319) | Proposed | 2026-12-20 |
| [0336](0336-classic-totals-start-to-stop.md) | Classic Rig view's Reward dispensed and Lick counts count from Start to Stop only (reset at Start, final totals kept after Stop), so a flush is not added and both layouts agree | Accepted | 2026-12-20 |
| [0337](0337-records-manager-safe-daily-edit-and-one-water-account.md) | Records Manager edits one animal and date at a time and saves only changed fields over the current row, refusing same-field conflicts; a declined reload is not a load; one water account for the panel, history and chart, withheld when the session list is behind; New vs Edit roster form with a pending list; six tabs incl. Data management | Proposed | 2026-12-20 |
| [0338](0338-metrics-shared-trial-axis-and-session-strip.md) | Metrics tab: traces above the choice raster on one trial axis (shared viewport, window, probe shading), a click inspects one trial in every plot with a facts-only readout, Plot options on demand, and a session strip with state, Mark moment, Pause/Resume, Stop (never Start) and Back to Rig view (partly supersedes 0127) | Accepted | 2026-12-20 |
| [0339](0339-reward-valve-and-readouts.md) | Flush the same center R2 valve as task rewards (`R21`); report water from the delivery ledger, not pulse echoes | Accepted | 2026-12-20 |
| [0340](0340-records-editor-integrity.md) | Recheck identity at save, protect drafts and show incomplete historical water evidence | Proposed | 2026-12-20 |
| [0341](0341-serialize-records-saves.md) | Serialize cooperating saves on the rig PC from final checks through file replacement | Accepted | 2026-12-20 |
| [0342](0342-session-readouts.md) | Separate active recording facts, final results and next-session choices across Rig and Metrics | Accepted | 2026-12-20 |
| [0343](0343-one-profile-chooser.md) | One profile chooser, shared roster, editable attribution and exclusive control across Windows sessions | Proposed | 2026-12-20 |
| [0344](0344-daily-identity-and-date.md) | Match former IDs in daily records and Start, flag conflicting days and distinguish missing baselines from missing weights | Proposed | 2026-12-20 |
| [0345](0345-session-bound-displays-and-tracking.md) | Show cued results for the displayed recording only; stop automatic tracking setup after any recording starts | Proposed | 2026-12-20 |
| [0346](0346-rig-note-drafts.md) | Keep rig-note drafts on refresh and refuse stale edits to the same note | Proposed | 2026-12-20 |
| [0347](0347-check-reviewed-inputs.md) | Protect both editable workbooks before regeneration and recheck the full tracking request before launch | Proposed | 2026-12-20 |
| [0348](0348-gui-rehearsal-corrections.md) | Stabilize restored camera windows, show the cue key and probe markers, distinguish empty scans and label the daily supplement | Proposed | 2026-12-20 |
| [0349](0349-camera-task-overview.md) | Show the prepared plan and reported mode in Camera Task; keep Planned trials there and the ribbon in Rig view (partly supersedes 0051) | Proposed | 2026-12-20 |
| [0350](0350-gui-acceptance-corrections.md) | Require the displayed ID, show Free elapsed time and probes without windows, check manifest readability and refresh the saved daily supplement in Sessions | Proposed | 2026-12-20 |
