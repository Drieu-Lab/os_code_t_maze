"""tooltip_text.py - the single source of hover-tooltip text for the host GUIs.

Every tooltip string lives here, referenced by a dotted key (e.g. "reward.total",
"tracker.thresh"). tooltips.tip()/canvas_tip() resolve a key through resolve()
and bind the popup, so call sites in the GUI carry no prose - just the key.

A registry entry is either:
  - a plain string (optionally with ``{placeholders}`` filled at wire time), or
  - a callable(**fmt) -> str, for the few tooltips whose text is derived from the
    firmware pin map (firmware/common/rig_config.h via rig_config.py) so lick /
    beam / solenoid roles can't drift from the firmware.

resolve() returns "" for an unknown key; the caller (tooltips.py) warns on that,
so a mistyped/removed key is caught rather than silently wrong.
"""

from __future__ import annotations

from typing import Callable, Dict, Union

from tmaze.core.rig_config import load_rig_config

# Parsed once, like the other host tools. Degrades gracefully (ok == False) if
# the header can't be read; the builders below fall back to bare labels.
_CFG = load_rig_config()

# Solenoid layout mirrors rig_view / experiment_control: five valves per port,
# sol 0-2 = reward R1/R2/R3, sol 3 = drain, sol 4 = rinse. Ports 0/1/2 = L/R/C.
_PORT_NAMES = {0: "Left", 1: "Right", 2: "Center/start"}
_SOL_ROLES = {0: "reward R1", 1: "reward R2", 2: "reward R3",
              3: "drain", 4: "rinse"}


# ------------------------------ builders -----------------------------------
def _lick_label(index: int) -> str:
    return _CFG.lick_label(index) if _CFG.ok else f"L{index}"


def _beam_label(index: int) -> str:
    return _CFG.beam_label(index) if _CFG.ok else f"S{index}"


def lick_marker(index: int) -> str:
    return f"Lick detector {_lick_label(index)}; lights blue while a lick is reported."


def lick_count(index: int) -> str:
    return (f"{_lick_label(index)}: licks (rising edges) counted this session, "
            "from Start to Stop; resets at the next Start or a mode switch.")


def sensor_marker(index: int) -> str:
    return f"Body beam {_beam_label(index)}; lights green while the beam is broken."


def solenoid(port: int, sol: int) -> str:
    name = _PORT_NAMES.get(port, f"port {port}")
    role = _SOL_ROLES.get(sol, f"sol {sol}")
    return f"{name} {role} valve - fire command R{port}{sol}."


# ------------------------------ the registry -------------------------------
Entry = Union[str, Callable[..., str]]

TIPS: Dict[str, Entry] = {
    # ---- experiment_control.py: solenoid test ----
    "sol.button": solenoid,           # fmt: port=, sol=
    "sol.pulse": ("Pulse width per valve click, in ms (1-5000). The line below "
                  "shows what it gives on each calibrated reward valve. Goes back "
                  "to 365 ms (one reward) at every Start; flush lines from Setup, "
                  "Valves & cues."),
    # ---- valves_cues_view.py (Setup, Valves & cues; docs/decisions/0333) ----
    "valves.flush_width": ("How long Flush opens center R2, in ms (1-5000). "
                           "Separate from the Solenoid test width, so it never "
                           "becomes a rat's reward."),
    "valves.flush": ("Open center R2 once for the width beside it. Load 10% "
                     "sucrose to prime or 70% ethanol to clean; press again for "
                     "each activation. Locked from Start to Stop, including Pause. "
                     "Not recorded. The valve was commanded: check that liquid flowed."),
    "valves.full_controls": ("Go to Rig view for the full Solenoid test (every "
                             "valve) and audio cue test: the tool column, or the "
                             "Rig diagnostics panel in the camera layout."),
    "sol.allow_uncalibrated": (
        "During a rat recording, reward valves with no declared liquid or no "
        "measured calibration are greyed out. Tick to use them anyway: each "
        "press is recorded with liquid and volume unknown. Off again at every "
        "Start and Stop. Drain and rinse are never greyed out."),
    "sol.header.reward": "Reward valves R1/R2/R3 for this port.",
    "sol.header.drain": "Drain valve for this port.",
    "sol.header.rinse": "Rinse valve for this port.",

    # ---- experiment_control.py: audio cue test ----
    "cue.high": "Play the HIGH choice tone through the speakers to test them "
                "(sends CUE_ON, auto-stops after the burst).",
    "cue.low": "Play the LOW choice tone through the speakers to test them "
               "(sends CUE_ON, auto-stops after the burst).",
    "cue.custom": "Frequency (Hz) for the Play button (500-20000).",
    "cue.play": "Play the custom-frequency tone (auto-stops after the burst).",
    "cue.stop": "Stop any playing test tone now (sends CUE_OFF).",
    "cue.section": "Open or close the speaker test. Closing it does not stop a "
                   "tone; test tones stop by themselves after the burst.",
    "cue.am": "Play white noise whose loudness rises and falls at the FAST or "
              "SLOW rate from phase3.json (cue.am_fast_hz / am_slow_hz, re-read "
              "on each press), at the noise level saved in Cue calibration. It "
              "starts silent, so a 2 Hz cue needs a burst of at least 500 ms to "
              "be heard through one full swell. Needs firmware protocol 11 for "
              "a rate with decimals.",
    "cue.am_custom": "Any modulation rate to try, 1-128 Hz, up to 3 decimals "
                     "(e.g. 2.5). Out-of-range values are clamped. Decimals need "
                     "firmware protocol 11.",
    "cue.am_play": "Play the AM noise at the typed rate, at the saved noise "
                   "level, for the burst length below.",
    "cue.noise_volume": "Loudness of the amplitude-modulated noise cue, as a "
                        "percent of full volume. One level for both rates (they "
                        "are the same noise, only the rhythm differs). Saved with "
                        "the tone levels and used by Phase 3 AM-noise sessions.",
    "cue.noise_volume.play": "Play the noise at this rate and level for 1.5 s "
                             "(rates come from phase3.json cue.am_fast_hz / "
                             "am_slow_hz). Needs firmware protocol 11.",
    "cue.kind": "Which cue this test tone counts as - fires the matching Open "
                "Ephys tone TTL. The audible tone is set by the frequency, not "
                "the kind.",
    "cue.burst": "How long each test tone plays before the host auto-stops it, "
                 "in ms (1-5000).",

    # ---- cue_calibration_view.py: per-cue speaker calibration (ADR-0125/0148) ----
    "cue.volume": "Playback volume for this cue, as a percent of full amplitude "
                  "(0-100). Turn the LOUDER cue down to match the quieter one; "
                  "100 % is the firmware's full level (volume only attenuates).",
    "cue.volume.play": "Play this cue at the volume set above (auto-stops after "
                       "the burst) so you can measure it with a dB meter.",
    "cue.volume.save": "Save the calibration (volume + frequency) to "
                       "host/cue_calibration.json. It is auto-applied to Phase 3 "
                       "cues and the speaker test.",
    "cue.freq": "Measured actual frequency (Hz) you read on a spectrum app while "
                "this cue plays. Enter it, then Set to correct the commanded tone "
                "so the speaker emits the target frequency.",
    "cue.freq.set": "Compute the corrected commanded frequency from your measured "
                    "value (commanded = commanded x target / measured) and update "
                    "the display. Re-play and re-measure to refine.",
    "cue.freq.play": "Play this cue at the CURRENT commanded frequency (auto-stops "
                     "after the burst) so you can measure the emitted tone.",

    # ---- experiment_control.py: training mode ----
    "mode.free": "Switch the firmware to Free Roam (no cues/trials); refill the "
                 "central well manually. Restarts the Due's clock, so it is "
                 "disabled while a session is recording.",
    "mode.label": "Current training mode, reflected from the firmware.",

    # ---- experiment_control.py: reward dispensed ----
    "reward.total": "Estimated water from the session's recorded commands and "
                    "calibration, not measured intake. Check any uncertainty at "
                    "Stop. The last estimate stays until the next Start.",
    "reward.detail": "Automatic (task) and manual (button) estimates come from "
                     "the delivery record. Valve echoes alone cannot tell them apart.",
    "reward.reset": "Reset the diagnostic pulse count only. Session water is unchanged.",

    # ---- experiment_control.py: lick counts ----
    "lick.count": lick_count,         # fmt: index=
    "lick.reset": "Reset the per-port lick counts to zero.",

    # ---- experiment_control.py: toolbar ----
    "quit.rig": "Close every window started by start_rig.bat (broker, logger, "
                "lick tuner, this GUI); stops recording and frees the serial "
                "port and camera.",
    "session.task_position": "What the task uses for the rat's "
                             "position: the DLC-Live head (centre of mass when "
                             "the head is missing) or the centre of mass. Set "
                             "it in Setup -> Tracking before Start; it is "
                             "locked until Stop.",
    "session.mark": "Stamp an empty, timestamped note now (same as "
                    "Ctrl+Shift+N). During a cued session it also records "
                    "the trial in progress. Describe it later in Notes...; editing "
                    "the text keeps the original time.",

    # ---- rig_view.py: canvas markers ----
    "marker.sensor": sensor_marker,   # fmt: index=
    "marker.lick": lick_marker,       # fmt: index=
    "marker.solenoid": solenoid,      # fmt: port=, sol=
    "legend.sensor": "Body-beam markers light green while the beam is broken.",
    "legend.lick": "Lick markers light blue while a lick is reported.",
    "legend.solenoid": "Solenoid markers flash orange on each valve pulse.",
    "legend.role.reward": "Reward valves (R1/R2/R3) - marker outline colour.",
    "legend.role.drain": "Drain valves - marker outline colour.",
    "legend.role.rinse": "Rinse valves - marker outline colour.",

    # ---- lick_tuner.py ----
    "licktuner.window": "Visible time window of the traces, in seconds (1-60).",
    "licktuner.window_value": "Current time window width.",
    "licktuner.pause": "Freeze the display to inspect an event (data keeps "
                       "accumulating).",
    "licktuner.reset": "Zero the per-channel edge counts and pulse-width readouts.",
    "licktuner.status": "Broker connection status.",
    "licktuner.edges": "Edges since reset (one lick = one rising + one falling = "
                       "2 edges; more = chatter to tune out).",
    "licktuner.pulse": "Width of the most recent HIGH pulse - this is what the "
                       "Hold dial sets.",

    # ---- camera_view.py ----
    "camera.record": "Start/stop recording video (+ a per-frame sidecar CSV) to "
                     "the output folder. Locked while a session records: use "
                     "the session's Record video box then.",
    "camera.format": "Recording codec: lossless FFV1 (large, bit-exact) or "
                     "compressed H.264 (much smaller, lossy).",
    "camera.crf": "H.264 quality: lower = better/larger (~18 is visually "
                  "lossless). Only used for the compressed format.",
    "camera.pfs": "Load a Pylon feature file (.pfs) to apply saved camera "
                  "settings (exposure, gain, ...).",
    "camera.output": "Folder where recordings and sidecar CSVs are written.",
    "camera.browse": "Choose the output folder.",
    "camera.undistort": "Apply the lens-distortion correction at the source "
                        "(preview, tracking, and recording).",
    "camera.calibration": "Load a camera calibration JSON to enable "
                          "undistortion.",
    "camera.calib_status": "Active lens calibration (file, resolution, RMS "
                           "reprojection error).",
    "camera.status": "Live acquisition health. fps = grab rate; saved = frames "
                     "written; src-drop = camera frames NEVER received (BlockID "
                     "gaps); incomplete = partial/corrupt grabs; q-drop = "
                     "encode-queue drops; queue = encode-queue fill. The inline "
                     "'net: Nr/Mu' token is resend-requests / buffer-underruns.",
    "camera.show_zones": "Overlay the maze zone outlines on the live preview "
                         "(the current zone is drawn bold while tracking runs). "
                         "Display only - does not affect recording or tracking.",
    "camera.show_landmarks": "Overlay the reward-well / body-sensor landmark "
                             "markers on the live preview. Display only; shown "
                             "whether or not tracking is enabled.",

    # ---- tracker_view.py: controls ----
    "tracker.enable": "Run the markerless tracker on each camera frame (off by "
                      "default).",
    "tracker.grab_bg": "Capture the next camera frame as the background "
                       "(tracking must be on). Take the rat out first; after "
                       "cleaning, wait for the floor to dry and recapture if "
                       "the mask shows bright patches where nothing moved.",
    "tracker.startup": "What your experimenter profile's tracking_startup "
                       "asked for and what actually happened. A failed step "
                       "is never replaced by another model or method; it "
                       "never captures a background or starts a session.",
    "tracker.bg_status": "Requested means waiting for a frame; captured gives "
                         "the time. A capture is not a quality check: look at "
                         "the mask beside the camera. The background lasts "
                         "until Experiment Control closes and is never "
                         "reloaded from a previous day.",
    "tracker.save_bg": "Save the empty-rig background image for offline "
                       "re-tuning.",
    "tracker.register": "Build the rat's appearance model over a window of "
                        "frames (colour + size + shape).",
    "tracker.cancel": "Abort the in-progress registration.",
    "tracker.enrich": "Keep refining the appearance model online while "
                      "tracking.",
    "tracker.save_model": "Save the appearance model (.npz) for this animal, "
                          "including the tracker settings it was tuned with.",
    "tracker.load_model": "Load a saved appearance model (.npz). Its stored "
                          "settings are restored (except registration/enrichment "
                          "knobs); re-grab the background if proc_max_w changed.",
    "tracker.clear_model": "Discard the current appearance model.",
    "tracker.head_track": "Run the learned head network (host/head_models) each "
                          "frame and record head centre, neck, tail base, nose, "
                          "ears and head direction in the video sidecar. Off by "
                          "default; can't be changed while recording. The task "
                          "still uses the body centre (ADR-0219, ADR-0220).",
    "tracker.head_show": "Draw the head point (white dot) and head direction "
                         "(arrow) on the previews. A hollow dot = a jump the "
                         "filter is still checking. Display only.",
    "tracker.dlc_head_track": "Run the DeepLabCut-Live network (full model, 448 px "
                              "crop around the body centre) in a helper program "
                              "and record its body parts to <session>_dlc_head.csv. "
                              "If the tracker loses the rat it crops around the last "
                              "body centre for 1 s, then the whole ROI (about half "
                              "the frame rate). "
                              "Takes up to ~2 min to start; can't be changed while "
                              "recording. The task uses the body centre unless "
                              "'Use head for task' is on (ADR-0224, ADR-0225, "
                              "ADR-0230).",
    "tracker.dlc_head_show": "Draw the DeepLabCut-Live head centre (magenta dot) "
                             "and a head-direction line (neck through head centre, "
                             "shown when the neck is trusted too) on the previews. "
                             "A hollow dot = likelihood below the cutoff. Display only.",
    "tracker.dlc_head_task": "Make DeepLabCut-Live's head centre the rat's position "
                             "for the whole task (cue trigger, zones, behaviour "
                             "stats). If DLC has no trusted head point, the last "
                             "one is kept for task_hold_s (0.15 s), then the body "
                             "centre is used. A head point off the body (over 40 px "
                             "from a trusted neck, or 130 px from the blob if the "
                             "neck isn't usable) counts as not trusted; the status "
                             "shows how many (ADR-0324). Each frame's source is recorded in the "
                             "video sidecar (task_src). Needs DLC-Live ready; can't "
                             "be changed while recording (ADR-0230).",
    "tracker.define_region": "Define the maze ROI by clicking a captured still "
                             "frame.",
    "tracker.clear_region": "Clear the maze ROI polygon.",
    "tracker.save_roi": "Save the maze ROI polygon to disk.",
    "tracker.load_roi": "Load a maze ROI polygon from disk.",
    "tracker.define_led_board_region": "Draw a polygon around the WHOLE indicator "
                                       "board (all S/L/SOL + the green/red pose "
                                       "fiducials, with margin) on a still frame. "
                                       "Saved to host/led_board_search.json and used "
                                       "by 'sync_fit --map' to confine LED detection "
                                       "to the board, excluding the maze the rat "
                                       "crosses (ADR-0195).",
    "tracker.define_landmarks": "Mark reward wells / body-sensor points on a "
                                "still frame.",
    "tracker.clear_landmarks": "Remove all placed landmarks.",
    "tracker.save_landmarks": "Save the placed landmarks to a JSON file you choose.",
    "tracker.show_mask": "Show the binary detection mask beside the camera, "
                         "at the same scale, with the tracked blob filled "
                         "green. Point at either picture to mark the same "
                         "spot on both. Turns on after each capture.",
    "tracker.readout": "Live tracker state, confidence, and blob metrics.",
    "tracker.log": "Start/stop a standalone track CSV (independent of video "
                   "recording).",

    # ---- rules_view.py: Rules tab ----
    "rules.status": "Live rule state (armed/primed, fires) and why the engine is "
                    "or isn't gated to fire.",
    "rules.reload": "Reload rules.json from disk (pick up edits without "
                    "restarting the GUI). The editor refills with the file's "
                    "values. Locked while recording.",
    "rules.reward": "The proposed volume and measured valve time for each enabled "
                    "rule. Check the liquid and port before Start. Orange means "
                    "the session is not ready.",
    "rules.profile": "Select a named procedure by key. Changing animal, controller "
                     "or procedure clears session edits, as does Stop. Locked "
                     "while recording.",
    "rules.log": "Rule events (prime/top-up/re-arm/suppressed) are written to a "
                 "CSV in this recording's task folder only. "
                 "'!! DISK WRITE FAILED' in front means "
                 "a file could not be written (the red badge has the error). "
                 "If the session's own file cannot open, Start fails.",
    "rules.fast_min_dwell": "Camera frames a zone must be held before the "
                            "ACTUATION (fast) view commits it and rules may fire. "
                            "Lower = snappier reward, more jitter-sensitive; "
                            "independent of the debounced display view used by the "
                            "Maze state / Behavior tabs. Applied live.",
    "rules.editor.save": "Review and save the shared procedure for anyone selecting "
                         "it. Session-only changes cannot be saved here.",
    "rules.editor.debias": "Anti-bias cap on consecutive same-side runs "
                           "(choice_via_stem / clean_loop only). none = no cap; "
                           "fixed uses n; uniform redraws a cap in [min, max] on "
                           "each side switch. Runs past the cap are withheld.",
    "rules.editor.field.enabled": "Enable this rule. Unchecking disables it "
                                  "without deleting it from rules.json.",
    "rules.editor.field.port": "Reward port this rule fires (0 = left, 1 = "
                               "right, 2 = center well).",
    "rules.editor.field.reward_ul": "Positive reward volume in uL. The preview "
                                    "calculates valve time using the measured "
                                    "curve for this port and liquid.",
    "rules.editor.field.max_topups": "Maximum lick-triggered top-ups per visit, "
                                     "after the initial prime.",
    "rules.editor.field.lick_debounce_ms": "Ignore lick edges closer together "
                                           "than this (ms). Anti-chatter only.",
    "rules.editor.field.topup_cooldown_ms": "Minimum ms between fires WITHIN a "
                                            "visit (prime->top-up, top-up->"
                                            "top-up). Keep short.",
    "rules.editor.field.rearm_refractory_ms": "Between-visit anti-camp refractory "
                                              "(ms): time since the last fire "
                                              "before the rule may prime again on "
                                              "a fresh visit.",
    "rules.editor.field.rearm_on_exit": "Re-arm the rule once the animal leaves "
                                        "the zone (prime_and_lick_topup).",
    "rules.editor.field.radius_cm": "Proximity radius in cm around the landmark "
                                    "that counts as 'in the zone' "
                                    "(prime_and_lick_topup).",
    "rules.editor.field.min_confidence": "Only act while the track is confident "
                                         "at or above this (0..1).",
    "rules.editor.field.credential": "Which excursion earns the next well payout: "
                                     "choice (Phase 1, either arm), "
                                     "choice_via_stem (Phase 2a/2b, arm reached "
                                     "via the stem), or clean_loop (a completed "
                                     "clean lap).",
    "rules.editor.field.prime_on": "When/where the prime fires: well_arrival (on "
                                   "reaching the well), well_lick (first lick at "
                                   "the well), or credential (the instant the "
                                   "credential is earned, at the choice zone - "
                                   "Phase 2a/2b).",
    "rules.editor.field.nonstem_reward_prob": "choice credential only: "
                                              "probability 0..1 that a NON-stem "
                                              "excursion earns credit (stem "
                                              "excursions always do). 1.0 = "
                                              "Phase 1, 0.0 = Phase 2a.",
    "rules.editor.field.first_reward": "One free reward the first time the rat "
                                       "reaches the well in a recorded session "
                                       "(after Start), before it has earned "
                                       "one. Same volume as this rule's reward.",
    "rules.editor.field.first_reward_on": "Where the first reward fires: "
                                          "well_arrival (entering the well "
                                          "area) or well_lick (first lick at "
                                          "the well).",
    "rules.editor.field.first_reward_max_topups": "Lick top-ups after the "
                                                  "first reward, in the same "
                                                  "visit (0 = none).",
    "rules.editor.limit.max_rewards": "Session limit: after this many rewards "
                                      "in a recording (earned rewards and the "
                                      "first reward sent at the center port; "
                                      "lick top-ups, button presses and failed "
                                      "sends do not count) the rig sends no "
                                      "more. Empty = "
                                      "no reward limit. Saved to rules.json; "
                                      "a recording keeps the limit it started "
                                      "with.",
    "rules.editor.limit.max_minutes": "Session limit: minutes after Session "
                                      "Start after which the rig sends no more "
                                      "rewards. Empty = no time limit.",
    "rules.measure.a": "First landmark of the measurement segment.",
    "rules.measure.b": "Second landmark of the measurement segment.",
    "rules.measure.cm": "The real-world distance between the two landmarks, in "
                        "centimeters.",
    "rules.measure.add": "Add this segment; the global cm/px scale is the mean "
                         "over all segments (measure across several pairs for an "
                         "average + a sense of variance).",
    "rules.measure.clear": "Remove all measurement segments.",
    "rules.measure.save": "Save the scale (mean cm/px + segments) to "
                          "rig_scale.json.",
    "rules.measure.stats": "Mean cm/px and the coefficient of variation across "
                           "segments (high CV suggests the single scale is "
                           "inaccurate across the frame - consider a homography).",

    # ---- task_view.py: Task tab (controller selector + shared animal id) ----
    "task.animal": "Choose the animal for this recording. Under a profile, opening "
                   "the list reads that owner's active animals from the saved roster. "
                   "000 is for tests only. Without a profile, type the ID or alias; "
                   "the firmware can fill an empty field.",
    "task.controller": "Choose the procedure for this session: a shaping "
                       "phase, a cued procedure or Free recording (no task, "
                       "water by hand only). Nothing is chosen for you, not "
                       "even the roster's assignment; the choice clears when "
                       "the animal changes and when a session stops. Start "
                       "session stays disabled until you choose, then enables "
                       "only that task once the recording is ready. Locked "
                       "while a session is recording.",
    "task.liquids": "Which liquid is in each reward valve (R1-R3 of the left, "
                    "right and center ports); empty means nothing loaded. The "
                    "task always rewards from R2. Saved on this PC, recorded in "
                    "every session and locked from Start to Stop. A change "
                    "after the preview needs a new preview (docs/decisions/0306).",
    "task.liquids_readout": "The selected task's reward valve, its declared "
                            "liquid and whether that valve is calibrated for it. "
                            "Red: Start is refused until the declaration matches "
                            "the procedure and has a measured curve.",

    # ---- phase3_controller.py: Phase 3 tab (host-owned cued task) ----
    "phase3.cue_stimulus": "What the choice and return cues sound like this "
                           "session: pure tones (HIGH / LOW frequency) or white "
                           "noise whose loudness swells FAST or SLOW (rates from "
                           "the Noise fast / slow boxes). FAST takes the HIGH "
                           "tone's side, and the data file still says HIGH / LOW. "
                           "AM noise needs firmware protocol 11 - Phase 3 won't "
                           "start on older firmware. Each auditory pilot requires "
                           "its own sound type and a measured, nonzero volume.",
    "phase3.cued_preset": "Procedure selects a key, not a display label. Leave "
                          "blank to use the animal's cued preset, or phase3.json "
                          "if the roster is blank too. Named procedures need a "
                          "roster cue mapping. Only dummy 000 can choose a side "
                          "here. Compare Usual with This session before Start.",
    "phase3.probe_tick": "Before Start, change the probe for this run without "
                         "unlocking other settings. Untick for no probe. The "
                         "drawn start is the earliest eligible trial, not a "
                         "guaranteed trigger. Stop restores the procedure's "
                         "default, even for the same animal.",
    "phase3.reward_ul": "Volume per reward in µL. Edit this session changes it "
                        "for one run. The measured curve for the port and loaded "
                        "liquid sets the valve time, not the daily water target. "
                        "Disarm before changing it; Stop if already recording.",
    "phase3.am_fast_hz": "Noise swell rate (Hz) for the FAST cue, which takes "
                         "the HIGH tone's side (1-128 Hz, above the slow rate).",
    "phase3.am_slow_hz": "Noise swell rate (Hz) for the SLOW cue, which takes "
                         "the LOW tone's side (1-128 Hz, below the fast rate).",
    "phase3.high_tone_hz": "Pitch (Hz) of the HIGH tone. When using tones, "
                           "check both pitches in Setup → Cue calibration.",
    "phase3.low_tone_hz": "Pitch (Hz) of the LOW tone. When using tones, "
                          "check both pitches in Setup → Cue calibration.",
    "phase3.probe_windows": "Range for the drawn start, e.g. 40-100. The first "
                            "eligible correct choice at or after it triggers the "
                            "probe. Auditory pilots require one range, even when "
                            "Probe this session is off.",
    "phase3.probe_block_len": "Number of unrewarded trials after the unrewarded "
                              "correct choice that triggers the probe.",
    "phase3.cap_enabled": "Stop cueing and rewarding after the trial or minute "
                          "limit, whichever comes first (docs/decisions/0190). "
                          "Fixed at Start.",
    "phase3.cap_max_trials": "The session limit in scored normal trials (at "
                             "most the schedule length).",
    "phase3.cap_max_minutes": "The session limit in minutes since Session "
                              "Start.",
    "phase3.choice": "Play the CHOICE tone while the rat is in the central-stem "
                     "zone, on a trip that set OFF up the stem from the hub "
                     "(ADR-0067) - a lap run backwards, out along a return arm, "
                     "stays silent crossing the stem on its way home. The host "
                     "supplies the tone identity for the current trial "
                     "(CUE_ON,CHOICE,<hz>). Fails OPEN: a confidence dropout "
                     "never cuts a playing tone.",
    "phase3.up_stem": "Only start the choice tone while the rat is heading UP the "
                      "stem (toward the junction), not on the way back down. With "
                      "this OFF the tone plays in either direction for the whole "
                      "trip, including a reversal back into the stem after the "
                      "choice; the hub-departure requirement above still applies.",
    "phase3.return": "Play the return-arm tone when the rat comes back via a "
                     "return arm AFTER running out via the stem (CUE_ON,RETURN,"
                     "<hz>); a run that starts up a return arm from the hub gets "
                     "no cue (ADR-0061). Identity is a balanced hi/lo schedule "
                     "pre-generated per physical arm from the seed and looked up "
                     "by the arm the rat enters (ADR-0047). Fails SAFE on dropout.",
    "phase3.reward_incorrect": "Shaping aid: dispense reward at the central well "
                               "even on an INCORRECT choice (otherwise only "
                               "correct choices are rewarded).",
    "phase3.max_topups": "How many extra reward pulses the rat can earn by licking "
                         "at the central well after the prime (0 = none). Uses the "
                         "same shared dispenser as the reward-shaping phases "
                         "(ADR-0068); applied at Start.",
    "phase3.sequence_config": "A summary of what the run uses (or the next Start "
                              "would use), and why Start would refuse it. The "
                              "schedule length, block balancing and optional "
                              "pinned seed are edited in phase3.json only "
                              "(FW-0024/ADR-0070); use Reload after editing.",
    "phase3.min_confidence": "Extra track-confidence floor for a cue onset, on top "
                             "of the estimator's own validity threshold (0..1; 0 "
                             "defers entirely to the estimator).",
    "phase3.seed": "This number and the schedule settings give the initial "
                   "trial order and probe draws. Refreshing or changing reward "
                   "keeps the seed.",
    "phase3.new_seed": "Draw a new seed before Start. Check the updated trial "
                       "ribbons, Planned trials and any probe draw.",
    "phase3.ribbon": "The current trial flanked by the last few resolved trials "
                     "and the next few upcoming ones. Each cell shows the choice "
                     "cue and the arm it means (e.g. HIGH->L), the two planned "
                     "return-arm cues (ret L:_ R:_), and, once scored, the arm the "
                     "rat chose with OK/X. Before Start both ribbons preview the "
                     "same schedule as Planned trials.",
    "phase3.sequence": "Scroll through the planned cues and correct arms before "
                       "Start. Provisional means probes or corrections can change "
                       "later trials. During a run the list follows the current "
                       "trial and shows choices and scores.",

    # ---- trial_control_bar.py: Rig-view operator buttons (ADR-0058) ----
    "phase3.controls": "Operator controls for the live Phase 3 run - steer the "
                       "trial cursor without leaving the Rig view. Buttons enable "
                       "only during a session. See docs/decisions/0058.",
    "phase3.skip": "Abandon the current trial (marked SKIP in the data), cut the "
                   "cues, and advance to the next trial. The next choice cue only "
                   "sounds once the rat is back at the hub and heads up the stem.",
    "phase3.extend": "Append one more balanced block of trials to the plan, for "
                     "when the rat runs past the planned count. Append-only: the "
                     "trials already run are untouched (docs/decisions/0059).",
    "phase3.pause": "Mute the cues and freeze trial progress without stopping the recording; "
                    "press again (Resume) to continue. The next cue re-arms from a "
                    "fresh hub->stem run. In a Rules Shaping recording it stops the "
                    "rewards and cancels unsent top-ups. The paused time does not "
                    "count toward the session limit; Resume cannot reopen a limit "
                    "that has already ended training.",

    # ---- phase3_controller.py: closed-loop debias generator + block knobs ----
    "phase3.generator": "Trial-sequence generator. 'balanced' is the default "
                        "counterbalanced schedule (per-block L/R balance + a "
                        "max-same-run cap; open-loop). 'debias_blocks' keeps that "
                        "as the default but, when the animal develops a side bias, "
                        "runs a corrective block that forces the non-preferred side "
                        "as correct until it complies, then reverts (closed-loop; "
                        "see the ADR). The knobs below apply only to 'debias_blocks' "
                        "and take effect at the next Start.",
    "phase3.debias_window": "Sliding window (most-recent scored trials) the side "
                            "bias is measured over. Larger = smoother/slower to "
                            "react; smaller = twitchier.",
    "phase3.debias_min_errors": "How many directional ERRORS (wrong-arm choices) "
                                "must accrue in the window before a corrective block "
                                "can auto-trigger (must be <= window). Stops a "
                                "single early error reading as full bias.",
    "phase3.debias_trigger_bias": "The |directional-error bias| threshold (0-1) "
                                  "that starts a corrective block. Bias is measured "
                                  "over the window's ERRORS only (correct trials "
                                  "don't dilute it): b = (left-pulls - right-pulls) "
                                  "/ total errors. b>0 means left-biased; a block "
                                  "forces the over-pulled side's opposite as correct.",
    "phase3.debias_exit_consecutive": "How many consecutive correct choices to the "
                                      "forced (non-preferred) side end a corrective "
                                      "block and revert to counterbalanced.",
    "phase3.debias_max_block_len": "Welfare failsafe: the maximum trials a "
                                   "corrective block may run before it auto-reverts "
                                   "to counterbalanced (flagged as capped in the "
                                   "log) even if the animal never complies.",
    "phase3.debias_alt_veto_rate": "Don't AUTO-start a debias block while the "
                                   "animal is switch-dominant: the de-alternation "
                                   "alt_rate (how often it switches when told to "
                                   "repeat; ~0 camper, ~1 alternator) is at or "
                                   "above this (0-1). A debias block forces one "
                                   "fixed side, which an alternator lands on every "
                                   "other trial - a reliable 50% that trains a "
                                   "figure-8 loop (ADR-0149). The stack just stays "
                                   "counterbalanced instead. 0 = off; manual force "
                                   "always bypasses it.",
    "phase3.debias_toggle": "Manually start or end a corrective debias block, "
                            "overriding the closed-loop scheduler (only active "
                            "under the 'debias_blocks' generator). A manual block "
                            "forces the non-preferred side and is flagged "
                            "'manual' in the log; it still ends on the normal exit "
                            "criteria. Applies on the next trial.",
    "phase3.debias_enabled": "Run the side-bias debias block under the "
                             "'intervention_blocks' generator. Untick to disable "
                             "just this intervention while keeping others.",
    "phase3.alt_enabled": "Run the de-alternation block under the "
                          "'intervention_blocks' generator. It forces the animal's "
                          "LAST choice as correct (must repeat to earn reward) when "
                          "it alternates too much, using a cue-aware rate so a "
                          "cue-follower is never flagged. Untick to disable it.",
    "phase3.alt_window": "Sliding window (most-recent scored trials) the cue-aware "
                         "alternation rate is measured over. Larger = "
                         "smoother/slower to react; smaller = twitchier.",
    "phase3.alt_min_samples": "How many 'repeat-cued' trials (the cue told the rat "
                              "to repeat its last choice) must accrue in the window "
                              "before a de-alternation block can auto-trigger (must "
                              "be <= window). Stops a couple of early switches "
                              "reading as certainty.",
    "phase3.alt_trigger_rate": "The cue-aware alternation rate (0-1) that starts a "
                               "de-alternation block: P(switch | cue said to repeat "
                               "the last choice). 1.0 = always switches when told to "
                               "repeat (a pure alternator).",
    "phase3.alt_exit_repeats_per_side": "How many rewarded repeats the rat must "
                                        "earn on EACH arm before a de-alternation "
                                        "block ends on success (ADR-0129). A "
                                        "one-sided repeat run does not end the block: "
                                        "completing a run on one arm offers a one-off "
                                        "'bridge' to the other (ADR-0139), and the "
                                        "block exits only once the rat has repeated "
                                        "on both arms (else it rides to the cap).",
    "phase3.alt_max_block_len": "Welfare failsafe: the maximum trials a "
                                "de-alternation block may run before it auto-reverts "
                                "(flagged as capped) even if the animal never "
                                "complies.",
    "phase3.alt_toggle": "Manually start or end a de-alternation block, overriding "
                         "the closed-loop scheduler (only active under the "
                         "'intervention_blocks' generator with the de-alternation "
                         "block enabled). A manual block forces the last choice and "
                         "is flagged 'manual' in the log. Applies on the next trial.",
    "phase3.probe_toggle": "Turn unrewarded PROBE blocks OFF or ON for the rest of "
                           "this session. In a probe the cue plays and the choice is "
                           "scored normally, but no water is given - a read-out of "
                           "what the animal KNOWS vs what it works for. Probes fire "
                           "AUTOMATICALLY: a random start trial is drawn in each "
                           "configured initiation 'window' from the session seed, and "
                           "the first correct normal choice at or after that start "
                           "withholds reward (the trigger trial) and starts a "
                           "counterbalanced unrewarded block on the following trials. "
                           "There is no manual start; this toggle DISABLES the trigger "
                           "(no window will fire, and any running block is aborted) or "
                           "re-ENABLES it. Works under any generator "
                           "(see docs/decisions/0115-probe, 0134, 0137, 0233).",

    # ---- phase3_traces_view.py: Metrics tab (live rolling traces) ----
    "phase3.traces": "Live rolling traces of the current Phase 3 session, plotted "
                     "against trial number like the offline progress dashboard: "
                     "engagement (ITI), accuracy, strategy, alternation, non-stem "
                     "trips so far, and directional bias, with a vertical line "
                     "wherever the rat made non-stem trips. Read-only view "
                     "computed from the published session snapshot.",
    "phase3.traces.gap": "Disengaged line drawn on the ITI trace: the dead-time gap "
                         "(seconds, between one trial ending and the next starting) "
                         "above which the rat is treated as disengaged. View-only "
                         "reference line; doesn't change the task.",
    "phase3.traces.window": "Rolling-window size (most-recent completed trials) for "
                            "the rate traces (accuracy, strategy, alternation, "
                            "bias) and the raster's accuracy line. Larger = "
                            "smoother but slower to react. The line under the "
                            "plots and the raster's accuracy label name the "
                            "window in use.",
    "phase3.traces.iti_window": "Separate rolling-window size for the ITI engagement "
                                "trace, so it can be smoothed over a SHORTER span "
                                "than the rate traces and react to a rat going quiet "
                                "within a few trials. Blank = follow the main window.",
    "phase3.traces.width": "Width of the visible window in trials (the zoom), for "
                           "the traces and the choice raster together. "
                           "Blank or 0 = show the whole session (fully zoomed out). "
                           "A smaller value zooms in; scroll with the bar below, or "
                           "hit Latest to jump back to the newest trials. View-only.",
    "phase3.traces.scroll": "Scroll the visible window across the session (pan); "
                            "the choice raster moves with it. Dragging it stops the "
                            "plots from auto-following the newest trials; press "
                            "Latest to resume following.",
    "phase3.traces.latest": "Jump back to the newest trials and resume auto-following "
                            "the live edge of the session (undoes a manual scroll).",
    "phase3.traces.options": "Show or hide the Show grid and the Reference row to "
                             "give the plots more height. Hiding them changes "
                             "nothing that is drawn.",
    "phase3.traces.cursor": "Click any trace or the choice raster to inspect one "
                            "trial: a dashed line marks it in every plot and this "
                            "line lists what was recorded at it. Click the same "
                            "trial again, or Clear, to remove it. Changes that "
                            "happen together are shown side by side; they do not "
                            "show that one caused the other.",
    "phase3.traces.cursor_clear": "Remove the inspected-trial line from every plot.",
    "phase3.traces.reference": "Overlay a PAST session of the same rat as a faded, "
                               "dashed reference line behind the live traces, to "
                               "compare this run against an earlier one. Lists the "
                               "rat's recorded sessions (newest first); 'None' turns "
                               "the ghost off. Read from disk only when you pick one.",
    "phase3.traces.ref_refresh": "Re-scan the rat's recorded sessions into the "
                                 "Reference list (e.g. after a new session was saved "
                                 "or the animal id changed).",
    "phase3.traces.mismatch": "Flags run-config differences between the reference "
                              "session and the current one (cue mapping, generator, "
                              "tone frequencies, return-cue use, probe trials), so a "
                              "comparison across different conditions is obvious. "
                              "Quiet when they match.",
    "phase3.traces.toggle": "Show or hide the {group} subplot.",
    "phase3.traces.series": "Show or hide the '{series}' trace within the {group} "
                            "subplot (and its faded reference line). The subplot "
                            "itself stays; its legend drops the hidden trace.",
    "phase3.traces.inblock": "Overlay the animal's response DURING each intervention "
                             "block: cumulative compliance with the forced arm (on "
                             "Accuracy) and in-block P(left) (on Strategy), one "
                             "segment per block, coloured by block type. The block "
                             "shading + colour key stay either way. The free-choice "
                             "lines still gap over the block on purpose.",
    "phase3.traces.excursions": "Mark non-stem excursions (trips up a side arm "
                                "without going up the stem) as vertical lines in "
                                "the gap before the trial they preceded: blue = "
                                "left arm, orange = right, pink = both; darker = "
                                "longer before the rat started that trial (full "
                                "at 2 min); wider = more trips. Trips since the "
                                "last trial keep darkening until the next one "
                                "starts. Same rules as the progress dashboard.",

    # ---- metrics_tab.py: Metrics tab session strip (docs/decisions/0338) ----
    "metrics.status": "The session state, by the same rules as the Rig view: red "
                      "for a fault or the session limit, amber while paused or "
                      "stopping. The line below repeats the Session panel's "
                      "status, including why a Resume was refused.",
    "metrics.stop": "Stop the recording session, exactly like the Stop button on "
                    "the Session panel (summary, video close, data files). A new "
                    "session is started from the Rig view.",
    "metrics.rig_view": "Go to the Rig view. The Metrics plots keep their zoom, "
                        "scroll position and inspected trial for when you return.",

    # ---- phase3_choice_raster_view.py: Metrics tab (trial-by-trial raster) ----
    "phase3.raster": "Trial-by-trial choice raster of the current Phase 3 session: "
                     "one bar per completed trial along the trial axis, drawn like "
                     "the progress dashboard's trial-sequence panel. A bar points "
                     "UP for a RIGHT choice and DOWN for a LEFT choice; green = "
                     "correct, red = incorrect. Bars are faded inside an "
                     "intervention block or probe (shaded behind them), where the "
                     "choice wasn't free. Read-only view of the published session "
                     "snapshot.",
    "phase3.raster.cue": "Show the cue lane: a triangle on the side the choice cue "
                         "pointed to (up = right, down = left). Filled = the cue "
                         "switched side from the previous trial; hollow = it "
                         "repeated; grey = no usable previous trial.",
    "phase3.raster.window": "Rolling-window size (most-recent completed trials) for "
                            "the black rolling-accuracy line overlaid on the raster. "
                            "Larger = smoother but slower to react. Only affects the "
                            "accuracy line, not the bars.",
    "phase3.raster.width": "Width of the visible window in TRIALS (the zoom). Blank "
                           "or 0 = show the whole session. A smaller value zooms in; "
                           "scroll with the bar below, or hit Latest to jump back to "
                           "the newest trials. View-only.",
    "phase3.raster.accuracy": "Overlay the rolling accuracy (0-1, right axis, black) "
                              "over the choice bars, with a dashed 50% reference. "
                              "Same rolling window as the Metrics traces panel.",
    "phase3.raster.scroll": "Scroll the visible trial window across the session "
                            "(pan). Dragging it stops the plot from auto-following "
                            "the newest trials; press Latest to resume following.",
    "phase3.raster.latest": "Jump back to the newest trials and resume auto-following "
                            "the live edge of the session (undoes a manual scroll).",

    # ---- maze_state_view.py: Maze state tab ----
    "maze.define_zones": "Draw the maze zones (central reward HUB, stem, "
                         "junction, choice/return arms), the well region (inside "
                         "the HUB), and the stem axis on a captured still frame.",
    "maze.save_zones": "Save the zone map to zones.json.",
    "maze.load_zones": "Load a zone map from disk.",
    "maze.min_confidence": "Track confidence below which the maze state is "
                           "UNKNOWN (no transitions emitted).",
    "maze.min_dwell": "Camera frames a new zone must persist before it commits "
                      "(hysteresis against border jitter). The shared estimator "
                      "now ticks at the camera frame rate, so this counts frames, "
                      "not GUI polls (ADR-0041).",
    "maze.readout": "Live discrete maze state: current zone/substate, direction "
                    "along the stem, entered/exited edges, and completed loops.",
    "maze.log": "Start/stop a state-timeline CSV in the recordings' track_logs "
                "folder (for offline analysis / the stats module).",

    # ---- behavior_view.py: Phase 2a behavior readout ----
    "behavior.start": "Start/Stop this panel's own count of the live Phase 2a "
                      "measures. It does not start or stop a session, and the "
                      "session summary does not use it. Stop count freezes the "
                      "values and pauses the active-time clock (so a break "
                      "doesn't dilute the per-minute rates); Start count resumes.",
    "behavior.reset": "Reset all behavior measures and the active-time clock to "
                      "zero (also happens automatically on a training-mode "
                      "switch).",
    "behavior.window": "Size of the rolling window (most recent choice entries) "
                       "used for the 'last N' figures shown beside the "
                       "cumulative ones. Range 1-100 entries.",
    "behavior.reload": "Reload the zone map (zones.json) and the px->cm scale "
                       "(rig_scale.json) from disk - e.g. after redrawing zones "
                       "or measuring the scale.",
    "behavior.status": "Readout state: running, stopped, or waiting for tracking "
                       "/ zones.",
    "behavior.session": "Session clock: start time, stop time, and duration, driven "
                        "by this panel's Start/Stop button. Duration is wall-clock "
                        "span from the first Start (it INCLUDES paused stretches), "
                        "so it differs from the active-time that denominates the "
                        "per-minute rates. Resets with the Reset button and on a "
                        "training-mode switch.",
    "behavior.compliance": "Stem-compliance: fraction of choices that went out via "
                           "the central stem (a valid Phase 2a trial), cumulative "
                           "and over the last N. One choice is counted per outbound "
                           "trip (the first choice-arm entry after leaving the hub), "
                           "so an out-one-arm/back-the-other lap is one choice, not "
                           "two. The primary 'is 2a working' number. Range 0-100% "
                           "(-- until the first choice); rises toward 100% as stem "
                           "use takes hold.",
    "behavior.lr": "Left/right split of stem-gated (valid) choices, cumulative "
                   "and over the last N. Phase 2a has no anti-bias cap, so this "
                   "is informational. Each side 0-100% and the two sum to 100 "
                   "(50/50 unbiased, 100/0 all-left, 0/100 all-right); -- until "
                   "the first stem-gated trial.",
    "behavior.nonstem": "Count of non-stem choices this session (an outbound trip "
                        "that reached a choice arm without using the stem; credit "
                        "denied). Counted once per trip, so an out-one-arm/back-the-"
                        "other lap counts one. The [nL/nR] split is the side the "
                        "rat committed to on those denied trips - its directional "
                        "pull on the shortcuts (ADR-0095). An integer >= 0.",
    "behavior.sameside": "Consecutive same-side stem-gated choices: current run "
                         "and session max, each with the side (L/R) it is on "
                         "(e.g. 3L / max 4R). Each is an integer (0 before any "
                         "stem-gated trial, otherwise >= 1). A large max flags a "
                         "rat that will fight the Phase 2b anti-bias cap.",
    "behavior.throughput": "Stem-gated trials this session (integer >= 0) and "
                           "the rate per minute of active (running) time (>= 0, "
                           "shown as -- until ~1 s of active time has elapsed).",
    "behavior.distance": "Total distance the rat has run (from the smoothed "
                         "centroid via the rig px->cm scale) and the rate per "
                         "minute. Both >= 0 (rate -- until ~1 s of active time). "
                         "Untracked stretches are not counted; shows -- (needs "
                         "scale) without the Rules-tab scale.",

    # ---- behavior_view.py: Phase 3 cued-task stats (shown while a Phase 3
    #      session is active; computed by phase3_stats over the published table) ----
    "behavior.phase3.session": "Session clock: start time, stop time, and duration, "
                               "driven by the Session panel's Start/Stop button "
                               "(ADR-0299). Duration is the wall-clock span from "
                               "Start to Stop. Stop leaves the final results "
                               "here, read-only (ADR-0287).",
    "behavior.phase3.trials": "Session progress: trials the rat has completed "
                              "(a choice has been scored) out of the planned "
                              "total, and the correct / incorrect split. "
                              "Read live from the Phase 3 tab's published trial "
                              "table (docs/decisions/0050).",
    "behavior.phase3.accuracy": "Choice accuracy = correct / completed trials, "
                                "cumulative and over the last N completed trials "
                                "(the Window control). The primary 'is the rat "
                                "learning the cue' number; -- until the first "
                                "completed trial. Under the debias generator this "
                                "is over OUT-OF-BLOCK trials only (the [n/N] "
                                "bracket counts the same), so forced corrective "
                                "trials never distort it.",
    "behavior.phase3.bycue": "Accuracy split by the trial's CHOICE cue: HIGH tone "
                             "vs LOW tone (each with its completed-trial count). "
                             "A rat following the cue is accurate on both; a large "
                             "gap flags a cue it hasn't learned. -- until that cue "
                             "has been seen.",
    "behavior.phase3.bias": "Two side-bias views. 'Side bias (chose)' = the "
                            "fraction of trials the rat chose LEFT vs RIGHT (its "
                            "own choice, regardless of correctness), with the L/R "
                            "counts; 50/50 is unbiased. 'dir b' = the directional-"
                            "ERROR bias in [-1,+1] (b>0 = left-biased): of the "
                            "trials the rat got WRONG, how lopsided the pulls are "
                            "(ADR-0090). It's the session-level twin of the signal "
                            "the debias controller triggers on, shown for every "
                            "session so you can watch it track performance. -- "
                            "before the first choice / with no errors yet.",
    "behavior.phase3.reward": "Reward rate = rewarded / completed trials (over "
                              "OUT-OF-BLOCK trials under the debias generator, "
                              "matching the [n/N] bracket). Hidden entirely when "
                              "the 'reward incorrect choices' shaping aid is on, "
                              "because it then pins at ~100% by construction and no "
                              "longer tracks accuracy.",
    "behavior.phase3.strategy": "Naive-strategy readout over adjacent completed "
                                "trials, on the trial OUTCOME (not reward, so it "
                                "stays meaningful under the shaping aid): Win-stay "
                                "= chose the same arm again after a CORRECT trial; "
                                "Lose-shift = switched arms after an INCORRECT "
                                "one. High values flag a rat repeating/alternating "
                                "on its own result instead of following the cue. "
                                "-- until the conditioning outcome has occurred.",
    "behavior.phase3.dwell": "Cue-zone dwell = median/mean of (choice time - "
                             "choice-cue-on time) over completed trials (n = how "
                             "many). A RELATIVE within-animal signal, NOT a "
                             "reaction time: both stamps are host wall-clock "
                             "actuation times carrying uncharacterized serial/"
                             "actuation latency (why the old 'Choice RT' was "
                             "removed, ADR-0094), so only its CHANGE is meaningful "
                             "- e.g. whether the animal lingers longer at the cue "
                             "after a stem speedbump. The cue fires as the rat "
                             "enters the stem, so this is its cue-zone / stem-"
                             "traversal dwell. See ADR-0108. -- until a stamped "
                             "trial exists.",
    # ---- behavior_view.py: Phase 3 'Interventions' column - the live closed-loop
    #      scheduler group (side-bias debias + de-alternation; ADR-0086/0107). Only
    #      populated under the 'debias_blocks' / 'intervention_blocks' generators;
    #      blank/off for the balanced (open-loop) schedule. The learning measures in
    #      the left column are over out-of-block trials, so a block never distorts
    #      them. ----
    "behavior.phase3.interventions": "Live closed-loop intervention scheduler "
                                     "(side-bias debias + de-alternation). Off for "
                                     "the balanced generator; otherwise shows each "
                                     "enabled detector's live score vs its trigger, "
                                     "its auto-trigger sample gate, and the "
                                     "corrective-block tallies. The learning "
                                     "measures at left are over out-of-block trials, "
                                     "so a block never distorts them.",
    "behavior.phase3.iv_state": "Current scheduler state: NORMAL (handing out the "
                                "counterbalanced schedule) or INTERVENTION (a "
                                "corrective block is running), with which "
                                "intervention owns the active block in parentheses "
                                "(side_bias / alternation).",
    "behavior.phase3.iv_sidebias": "Side-bias debias detector. 'b=' is the live "
                                   "sliding-window directional bias vs its trigger "
                                   "threshold (b>0 = left-biased). 'err N/min' is "
                                   "the auto-trigger GATE: a block needs at least "
                                   "'min' directional errors in the window before "
                                   "the bias can fire one - so if |b| is over "
                                   "threshold but err hasn't reached min, no block "
                                   "starts yet (that's why). See debias.py / "
                                   "ADR-0090.",
    "behavior.phase3.iv_side_blocks": "Side-bias corrective blocks so far: total, "
                                      "then ok = ended by the consecutive-correct "
                                      "exit, cap = hit the max-length welfare "
                                      "failsafe.",
    "behavior.phase3.iv_alt": "De-alternation detector. 'r=' is the live cue-aware "
                              "alternation rate vs its trigger threshold "
                              "(P(switch | cue said to repeat the last choice); "
                              "1.0 = pure alternator, ~0 = cue-follower). 'samp "
                              "N/min' is the auto-trigger GATE: a block needs at "
                              "least 'min' repeat-cued samples in the window before "
                              "the rate can fire one - so if r is over threshold but "
                              "samp hasn't reached min, no block starts yet (that's "
                              "why). See alternation.py / ADR-0107.",
    "behavior.phase3.iv_alt_blocks": "De-alternation corrective blocks so far "
                                     "(count). Unlike side-bias blocks there is no "
                                     "ok/cap split: a block exits once the rat has "
                                     "repeated on BOTH arms (the two-sided exit, "
                                     "ADR-0129) or hits the welfare cap - best read "
                                     "from the per-trial block_kind/alt_rate in the "
                                     "CSV.",
    "behavior.phase3.iv_inblock": "Accuracy on the forced in-block (corrective) "
                                  "trials, with the completed in-block trial count "
                                  "in brackets - across both intervention kinds. "
                                  "Kept separate from the out-of-block learning "
                                  "measures at left.",

    # ---- behavior_view.py: Phase 3 'Excursions' column - the same live
    #      locomotor/compliance group as Phase 2a, but over ALL excursions during
    #      the Phase 3 session (denied non-stem trips included), from the
    #      session-scoped accumulator (docs/decisions/0071). Distinct from the
    #      cued-trial counts in the left column above. ----
    "behavior.phase3.compliance": "Stem-compliance during the Phase 3 session: "
                                  "fraction of outbound choices that went out via "
                                  "the central stem, cumulative and over the last "
                                  "N. Counted per outbound trip, over ALL "
                                  "excursions (not just scored cued trials), so it "
                                  "surfaces the non-stem trips the cued-task rows "
                                  "above never see. Range 0-100% (-- until the "
                                  "first choice).",
    "behavior.phase3.nonstem": "Count of non-stem choices this session (an outbound "
                               "trip that reached a choice arm without using the "
                               "stem; credit denied). Counted once per trip. These "
                               "are the compliant-but-invisible excursions that "
                               "don't appear in the cued-trial counts. The [nL/nR] "
                               "split is the side the rat committed to on those "
                               "denied trips - its directional pull on the "
                               "shortcuts (ADR-0095). Integer >= 0.",
    "behavior.phase3.run": "Consecutive same-side stem-gated choices during the "
                           "session: current run and session max, each with the "
                           "side (L/R) it is on (e.g. 3L / max 4R). Integers "
                           "(0 before any stem-gated trip). A large max flags a "
                           "side-perseverating rat.",
    "behavior.phase3.throughput": "Stem-gated trips this session (integer >= 0) and "
                                  "the rate per minute of active (running) time "
                                  "(>= 0, shown as -- until ~1 s of active time). "
                                  "Counts all stem excursions, so it can exceed the "
                                  "scored-trial count in the left column.",
    "behavior.phase3.distance": "Total distance the rat has run this session (from "
                                "the smoothed centroid via the rig px->cm scale) and "
                                "the rate per minute. Both >= 0 (rate -- until ~1 s "
                                "of active time). Untracked stretches are not "
                                "counted; shows -- (needs scale) without the "
                                "Rules-tab scale.",

    # ---- tracker_view.py: tuning sliders (keyed by param name) ----
    "tracker.thresh": "Foreground threshold on the background difference (0-255).",
    "tracker.min_area": "Minimum blob area (px) to be considered the rat.",
    "tracker.blur": "Blur kernel applied before thresholding (noise smoothing).",
    "tracker.gate_radius": "Max jump (px) allowed between frames before the track "
                           "is rejected.",
    "tracker.cluster_gap": "Merge separate blobs (px between their bounding boxes) "
                           "into one rat candidate - reassembles a fragmented rat. "
                           "0 = off (one blob = one candidate).",
    "tracker.accept_score": "Minimum match score to accept a detection as the "
                            "rat.",
    "tracker.coast_max_frames": "How many frames to coast on the prediction after "
                                "a lost detection.",
    "tracker.area_gate_k": "Size tolerance: accept areas within k standard "
                           "deviations of the model.",
    "tracker.appearance_bias": "Weighting of appearance vs distance when scoring "
                               "candidates.",
    "tracker.form_tol": "Shape-match softness (Gaussian tolerance).",
    "tracker.hist_min": "Minimum hue/saturation correlation to pass the colour "
                        "gate (0 = off).",
    "tracker.cluster_hist_min": "When merging fragments, the fraction of a blob's "
                                "pixels that must be colours the model has seen for "
                                "it to join the cluster (0 = spatial-only merge).",

    # Camera-led Rig view (--layout camera; docs/decisions/0330).
    "rig.clock": "Free Recording: elapsed session time since Start, not video duration. "
                 "Shaping and cued sessions: training time against the limit, if set. "
                 "Paused time is shown separately and does not count toward training.",
    "rig.center_licks": "Detections by the center lick sensor since this "
                        "session's Start. Not a measure of intake.",
    "rig.valve_pulses": "Pulses the board reported for the center reward valve "
                        "(R2) since this session's Start, each counted once. "
                        "This does not confirm liquid delivery.",
    "rig.port_signals": "Show or hide the Center licks and Valve pulses "
                        "counters over the camera preview. Display only.",
    "rig.panel.readouts": "Choice performance (cued) or reward acquisition "
                          "(shaping) for the current session.",
    "rig.panel.camera": "Camera status, video format and output folder, zones, "
                        "landmarks and undistortion.",
    "rig.panel.diagnostics": "The rig schematic, solenoid test, reward and "
                             "lick counts, training mode and the speaker test.",
    "rig.panel.behavior": "The full behavior panel, including the Phase 2a "
                          "count and the intervention lines.",
    "rig.manual_reward": "Open Rig diagnostics, where the solenoid test "
                         "delivers a manual reward. Nothing is sent by this "
                         "button.",
    "rig.fig.completed": "Scored trials this session, probe trials included.",
    "rig.fig.overall": "Correct over normal scored trials (not probe or "
                       "corrective-block trials) since Start.",
    "rig.fig.recent": "Correct over the most recent normal scored trials.",
    "rig.fig.limit": "Normal scored trials toward the session cap. Probe "
                     "trials run on top and are not counted.",
    "rig.bycue": "Accuracy per cue over normal scored trials: percent, then "
                 "correct / scored.",
    "rig.exc.stem": "Outbound trips this session that went out via the "
                    "central stem, counted once per trip over all excursions, "
                    "so it can exceed the scored-trial count.",
    "rig.exc.nonstem": "Outbound trips that reached a choice arm without "
                       "using the stem (credit denied).",
    "rig.exc.through": "Stem-compliance: the share of outbound trips that went "
                       "via the stem.",
    "rig.exc.run": "Current run of choices to the same side, and the longest "
                   "this session.",
    "rig.exc.rate": "Stem-gated trips per minute of active time.",
    "rig.exc.distance": "Distance run this session from the smoothed centroid "
                        "and the rig scale; untracked stretches not counted. "
                        "A dash means no scale.",
    "rig.water": "Estimated from recorded reward commands and session calibration, "
                 "not measured intake. After Stop this belongs to the labelled "
                 "animal until the next Start.",
    "rig.probe": "The probe's draw window, the drawn trial, the trial that "
                 "started it (reward withheld) and the follow-up trials.",
    "ribbon.width": "Switch between 21 trials under the camera and 11 trials "
                    "in the side column. The trial you selected stays in view.",
    "ribbon.current": "Return to following the trial in progress.",
    "ribbon.probe": "Jump to the probe: its start if it has fired, else its "
                    "drawn trial.",
    "ribbon.reveal": "Untick to hide the cue and target of the current and "
                     "upcoming trials while you watch.",
    "ribbon.grid": "Ring: cued side. Dot: chosen side. Tick or cross: the "
                   "score. Dashed rings and '?' are provisional. Click a "
                   "column for its details.",
}


def resolve(key: str, **fmt) -> str:
    """Return the tooltip text for ``key`` (formatted with ``fmt``), or "".

    A string entry is ``.format(**fmt)``-ed when kwargs are given; a callable
    entry is invoked as ``entry(**fmt)``. Unknown keys return "" so the caller
    can warn about drift.
    """
    entry = TIPS.get(key)
    if entry is None:
        return ""
    try:
        if callable(entry):
            return entry(**fmt)
        return entry.format(**fmt) if fmt else entry
    except Exception:  # noqa: BLE001 - a bad placeholder must not crash the GUI
        return entry if isinstance(entry, str) else ""
