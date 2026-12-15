"""
test_session_phase3_wiring.py - the session <-> Phase 3 output-folder contract.

A regression test for the 2026-07-27 data-integrity bug (docs/decisions/0066):
because ADR-0060 has the operator arm Phase 3 *before* Start Session, the cue
gate is already open when the session mints its folder, so no rising edge fires
to bind the Phase 3 data file to it. The session's ``task/`` folder stayed empty
and its manifest pointed at the previous session's CSV.

Unlike the other suites here this one drives the two Tk *shells*
(``phase3_controller`` + ``session_controller``) rather than a pure core, because
the bug lives in the wiring between them, not in either core. It needs no camera,
serial link or rat: the pipeline/camera are stubs and frames are synthetic
``RatState`` values. It does need a Tk display, and skips itself without one.

Run from host/:  python -m unittest tests.test_session_phase3_wiring
"""

from __future__ import annotations

import gc
import json
import os
import shutil
import tempfile
import time
import tkinter as tk
import unittest

from tmaze.core import protocol
from tmaze.core import runtime_errors
from tmaze.core.session import (session_meta, session_start, task_interface,
                                task_summary)
from tmaze.core.session.session_notes import (
    AUTO_CAP_REACHED, AUTO_EARLIER_SESSION, AUTO_FIRMWARE_RESET,
    AUTO_RIG_ERROR, AUTO_SEND_FAILED, AUTO_WRITE_FAILED)
from tmaze.core.phase3.probe_blocks import ProbeBlockConfig
from tmaze.core.phase3.session_cap import SessionCapConfig
from tmaze.core.maze_state import (
    CENTRAL_STEM, HUB, IN_WELL, LEFT_CHOICE, RIGHT_CHOICE, UP_STEM, RatState)
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.phase3.trial_sequence import TrialConfig
from tmaze.ui.phase3_controller import Phase3ControlView
from tmaze.ui.session_controller import SessionControlView

# How long to wait for the actuation thread to apply an enqueued command. The work
# is microseconds; this is a generous ceiling so a loaded machine can't flake.
SETTLE_TIMEOUT_S = 5.0


class _FakePipeline:
    """The MazeStatePipeline seam VisionActuator needs (ADR-0043)."""

    def subscribe_fast(self, callback):
        pass

    def unsubscribe_fast(self, callback):
        pass

    def zones_valid(self):
        return True


class _FakeCamera:
    def __init__(self):
        self.tracking = False
        self._path = None
        self._recording = False
        # Write placeholder video/sidecar files plus the companions the real
        # camera leaves (background + DLC head at Start, stats at close).
        self.write_files = False

    def tracking_enabled(self):
        return self.tracking

    def start_recording(self, session_id, out_dir=None, session_t0=None,
                        animal=None):
        self._path = os.path.join(out_dir, f"{session_id}.mkv")
        self._recording = True
        self.animal = animal
        if self.write_files:
            base = os.path.splitext(self._path)[0]
            for name, text in ((self._path, "placeholder video\n"),
                               (base + ".csv", "frame_idx,host_unix_s\n"),
                               (base + "_background.png", "placeholder image\n"),
                               (base + "_dlc_head.csv", "cam_block_id\n")):
                with open(name, "w", encoding="utf-8") as fh:
                    fh.write(text)
        return True

    def current_recording_path(self):
        # Like CameraView: no path once Stop is pressed, before the files close.
        return self._path if self._recording else None

    def stop_recording(self):
        self._recording = False
        if self.write_files:
            with open(os.path.splitext(self._path)[0] + "_camera_stats.json", "w",
                      encoding="utf-8") as fh:
                fh.write("{}\n")


class _Bundle:
    """The pipeline's fast-view bundle (only ``.state`` is read here)."""

    def __init__(self, state):
        self.state = state


class SessionPhase3WiringTest(unittest.TestCase):
    """Each session's task data must live in - and be referenced from - its own
    folder, whatever order the operator armed and started things in."""

    def setUp(self):
        # Also covers the preset and operator-day suites. Free prior Tk
        # variables here: collection by the next worker can abort Tcl.
        gc.collect()
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:            # no display (headless CI)
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        # Neutralize the BLOCKING modal dialogs for the whole suite: this test
        # drives the real Tk shells with a real display, so any code path that
        # pops a messagebox (e.g. _start_session's "arm Phase 3 first" warning
        # when a test forgets to arm) would HANG an unattended run waiting for a
        # human click. Stub the display dialogs to no-ops (they return nothing the
        # code branches on); an un-armed Start then just falls through and the
        # test's own assertions catch the logic, instead of the suite blocking.
        # The real popups are unchanged on the rig. (Ask/return dialogs are left
        # alone; no test here depends on one, and the injected ask_weight already
        # answers the only interactive prompt in these flows.)
        import unittest.mock as mock
        for _name in ("showwarning", "showerror", "showinfo"):
            _p = mock.patch(f"tkinter.messagebox.{_name}")
            _p.start()
            self.addCleanup(_p.stop)
        # "Save to phase3 defaults" asks OK / Cancel first (docs/decisions/0279).
        _p = mock.patch("tkinter.messagebox.askokcancel", return_value=True)
        self.askokcancel = _p.start()
        self.addCleanup(_p.stop)
        self.recordings = tempfile.mkdtemp(prefix="test_session_wiring_")
        self.addCleanup(shutil.rmtree, self.recordings, ignore_errors=True)
        self.camera = _FakeCamera()
        # The tab loads its config at construction, so point it at a test file
        # holding the built-in defaults first: the rig's real host/phase3.json
        # must not decide what these tests see (e.g. an am_noise stimulus
        # blocks arming without a firmware handshake). A missing file would
        # block arming (docs/decisions/0271).
        from tmaze.core.phase3.phase3_config import (default_config,
                                                     save_phase3_config)
        cfg_dir = tempfile.mkdtemp(prefix="test_session_wiring_cfg_")
        self.addCleanup(shutil.rmtree, cfg_dir, ignore_errors=True)
        test_cfg = os.path.join(cfg_dir, "phase3_test.json")
        save_phase3_config(test_cfg, default_config())
        with open(test_cfg, "rb") as fh:
            self.cfg_bytes_at_setup = fh.read()
        _cfg = mock.patch("tmaze.ui.phase3_controller.PHASE3_PATH", test_cfg)
        _cfg.start()
        self.addCleanup(_cfg.stop)
        # Start remembers the trainer / reward type in rig_prefs.json and reads
        # the committed session_meta.json defaults (ADR-0243): both go to temp
        # paths so no test touches the rig's host files.
        from pathlib import Path
        from tmaze.core import config_problems
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self.prefs_file = os.path.join(self.recordings, "rig_prefs_test.json")
        for _target, _new in (
                ("tmaze.paths.prefs_path", lambda: Path(self.prefs_file)),
                ("tmaze.ui.session_controller.SESSION_META_DEFAULTS_PATH",
                 os.path.join(self.recordings, "session_meta_test.json"))):
            _p = mock.patch(_target, _new)
            _p.start()
            self.addCleanup(_p.stop)
        self.phase3 = Phase3ControlView(
            self.root, camera=self.camera, pipeline=_FakePipeline(),
            # A send returns whether it reached the wire (RigClient.send -> bool,
            # docs/decisions/0173); the controller logs a cue only when it did, so
            # the double must report success or every cue reads as dropped.
            send=lambda _cmd: True, animal_id=lambda: "600",
            # Never the real resources repo: an empty roster the tests replace
            # (assigning _animal_registry), kept across arms because it counts
            # as injected. The reload-at-arm tests (ADR-0248) switch that off
            # and point animals_path at a temp file.
            animal_registry=AnimalRegistry(),
            animals_path=os.path.join(self.recordings, "animals_test.json"))
        # This is a headless regression test with a REAL Tk display, so the
        # operator-facing "pre-session weight" modal is not skipped by its headless
        # guard: with no daily-table row for rat 600, _start_session() would pop
        # that dialog once per test and block forever waiting for input. Inject a
        # non-interactive ask_weight that "skips" (None) - the animal state then
        # falls back to a minimal record, which this folder-wiring test does not
        # exercise. (See docs/decisions/0083.)
        self.session = SessionControlView(
            self.root, camera=self.camera, phase3=self.phase3,
            send=lambda _cmd: None, recordings_root=self.recordings,
            animal_id=lambda: "600", ask_weight=lambda _animal: None)
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.session.close)
        self.addCleanup(self.phase3.close)
        self.phase3._config_path = test_cfg

    # ------------------------------------------------------------- helpers
    def _assert_host_config_untouched(self):
        """The tab's phase3.json is byte for byte what setUp wrote."""
        with open(self.phase3._config_path, "rb") as fh:
            self.assertEqual(fh.read(), self.cfg_bytes_at_setup)

    def _open_gate(self):
        """Put Phase 3's gate in the open state (armed + Free Roam + tracking)."""
        self.phase3._mode = "FREEROAM"
        self.camera.tracking = True
        self.phase3._enable_var.set(True)

    def _arm(self):
        """Open the gate AND fire the arm (gate rising edge) NOW, the way real usage
        does BEFORE Start Session: the camera streams frames continuously, so
        ``_arm_session`` has already run by the time the operator clicks Start
        (docs/decisions/0060). Without a frame here the harness would arm on the
        first trial frame - AFTER Start - which wipes the session-cap anchor the
        Start just took (docs/decisions/0198). Use this in cap tests that Start
        immediately (no pre-Start trials to trigger the edge)."""
        self._open_gate()
        self._feed(RatState(zone=HUB, valid=True, confidence=1.0))

    def _run_a_trial(self):
        """Two frames that make the rat leave the hub up the stem, which is the
        edge that marks a trial started and so persists the table."""
        for state in (RatState(zone=HUB, valid=True, confidence=1.0),
                      RatState(zone=CENTRAL_STEM, direction="up_stem",
                               valid=True, confidence=1.0)):
            self.phase3._publish_snapshot()          # what the Tk poll does
            self.phase3._process_act_item(("frame", _Bundle(state)),
                                          self.phase3._act_snapshot)

    def _settle(self):
        """Wait for the actuation thread to drain its queue (Start's rebind is
        enqueued, not applied inline)."""
        deadline = time.monotonic() + SETTLE_TIMEOUT_S
        while time.monotonic() < deadline:
            if self.phase3._act_queue.empty():
                time.sleep(0.05)
                if self.phase3._act_queue.empty():
                    return
            time.sleep(0.01)
        self.fail("actuation thread did not drain")

    def _start_session(self):
        self.session._start_session()
        self._settle()
        return self.session._session_dir

    def _start_at(self, second):
        """Start a distinct recording without waiting for the next wall second.

        Only the folder stamp is fixed. Worker and training clocks stay real.
        """
        from tests.test_session_day import at_second  # that suite imports this one

        stamp = f"20261214_1000{second:02d}"
        with at_second(stamp):
            folder = self._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.assertTrue(os.path.basename(folder).endswith("_" + stamp))
        return folder

    def _task_files(self, session_dir):
        task_dir = os.path.join(session_dir, "task")
        return sorted(os.listdir(task_dir)) if os.path.isdir(task_dir) else []

    # ------------------------------ sidecar animal id (ADR-0240)
    def test_camera_gets_the_canonical_animal_id(self):
        """Start hands the camera the registry's canonical id, not the raw text,
        so the video sidecar names the same animal as the manifest."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}])
        self.session._animal_id = lambda: "Rat 600"
        self._arm()
        self._start_session()
        self.assertEqual(self.camera.animal, "600")
        self.assertEqual(self.session._manifest.animal, "600")

    # ------------------------------ reload at arm (ADR-0248)
    def _roster_file(self, animals_list):
        """Write the temp animals.json the tab reads at arm and stop treating
        the fixture's registry as injected. Each write gets a newer mtime."""
        path = self.phase3._animals_path
        old = os.stat(path).st_mtime_ns if os.path.exists(path) else 0
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": animals_list}, fh)
        bumped = max(old + 1_000_000_000, time.time_ns())
        os.utime(path, ns=(bumped, bumped))
        self.phase3._registry_injected = False
        return path

    def _rearm(self):
        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)

    def _use_tab(self, side: str = "left"):
        """Flip "Settings from" to Tab as a click does (the boxes start from
        the Files values; docs/decisions/0279) and pick a side, since the
        test roster has none. Edit the boxes after this, not before."""
        self.phase3._settings_from_var.set("tab")
        self.phase3._on_settings_from_changed()
        if side:
            self.phase3._side_var.set(side)

    def test_arm_rereads_the_roster(self):
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._open_gate()
        self.assertEqual(self.phase3._resolve_reward_pulse()[1],
                         "animals.json:reward_ul")
        # An edit while armed is not picked up until the next arm.
        self._roster_file([{"id": "600"}])
        self.assertEqual(self.phase3._resolve_reward_pulse()[1],
                         "animals.json:reward_ul")
        self._rearm()
        self.assertEqual(self.phase3._resolve_reward_pulse()[1], "config")

    def test_unreadable_roster_at_arm_keeps_the_previous_one_and_warns(self):
        path = self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._open_gate()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"animals": [<<<<<<< HEAD')            # merge-conflict junk
        self._rearm()
        self.assertEqual(self.phase3._resolve_reward_pulse()[1],
                         "animals.json:reward_ul")
        self.assertIn("previous arm", self.phase3._arm_warn_var.get())
        # Fixing the file and re-arming clears the warning.
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._rearm()
        self.assertEqual(self.phase3._arm_warn_var.get().count("could not"), 0)

    def test_unreadable_roster_on_the_first_arm_says_phase3_json_decides(self):
        path = self._roster_file([])
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("not json")
        self._open_gate()
        self.assertIn("phase3.json", self.phase3._arm_warn_var.get())

    def test_re_arming_during_a_recording_does_not_reload(self):
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._arm()
        self._start_session()
        self.assertTrue(self.phase3._session_id)                # recording
        self._roster_file([{"id": "600"}])
        self._rearm()
        self.assertEqual(self.phase3._resolve_reward_pulse()[1],
                         "animals.json:reward_ul")

    def test_re_arming_during_a_recording_reads_neither_file(self):
        """The arm-time rule both tabs share (ADR-0264): inside a recording,
        once Phase 3 has read at an arm, a re-arm reads and stamps nothing."""
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._arm()
        self._start_session()
        stamps = self.phase3._arm_stamps
        with mock.patch.object(reward_volume, "reload_calibration") as reload:
            self._rearm()
        reload.assert_not_called()
        self.assertIs(self.phase3._arm_stamps, stamps)

    def test_a_roster_that_cannot_be_found_is_a_note_and_phase3_arms(self):
        """Only in the dev copy started without the preflight (ADR-0260): the
        lookup used to escape the Arm click before the tab noted it was armed
        (ADR-0264, WP-4G4)."""
        import unittest.mock as mock
        from tmaze.core.records import animals
        self.phase3._registry_injected = False
        self.phase3._animals_path = None
        with mock.patch.object(animals, "animals_json_path",
                               side_effect=RuntimeError("no preflight")):
            self._open_gate()
        self.assertTrue(self.phase3._was_armed)
        self.assertIn(
            "\u26a0 no roster found (RuntimeError); no roster loaded, so "
            "rewards and cue sides come from phase3.json.",
            self.phase3._arm_warn_var.get().split("\n"))
        self.assertEqual(list(self.phase3._arm_stamps),
                         ["reward_calibration.csv"])

    def test_start_is_blocked_when_the_roster_changed_since_arm(self):
        self._roster_file([{"id": "600"}])
        self._open_gate()
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self.assertEqual(self.phase3.files_changed_since_arm(), ["animals.json"])
        self.session._start_session()
        self.assertIsNone(self.session._manifest)
        self.assertEqual(sorted(os.listdir(self.recordings)),
                         ["animals_test.json"])        # nothing created
        self.assertIn("re-arm", self.session._status_var.get())
        # Re-arming clears the block and the run uses the new file.
        self._rearm()
        self.assertEqual(self.phase3.files_changed_since_arm(), [])
        self._start_session()
        self.assertIsNotNone(self.session._manifest)
        self.assertEqual(
            self.session._manifest.provenance["reward_policy"]["source"],
            "animals.json:reward_ul")

    def test_roster_saved_again_unchanged_does_not_block_start(self):
        roster = [{"id": "600", "reward_ul": 70.0}]
        self._roster_file(roster)
        self._arm()
        self._roster_file(roster)                    # same bytes, newer time
        self.assertEqual(self.phase3.files_changed_since_arm(), [])
        self._start_session()
        self.assertIsNotNone(self.session._manifest)

    def test_start_is_blocked_when_the_reward_calibration_changed(self):
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        csv_path = os.path.join(self.recordings, "reward_calibration_test.csv")
        shutil.copyfile(reward_volume.calibration_path(), csv_path)
        _p = mock.patch.object(reward_volume, "calibration_path",
                               return_value=csv_path)
        _p.start()
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(_p.stop)
        self._open_gate()
        with open(csv_path, "a", encoding="utf-8") as fh:
            fh.write("center,water,350,70,10,700,2026-12-05,XX,new point\n")
        bumped = os.stat(csv_path).st_mtime_ns + 1_000_000_000
        os.utime(csv_path, ns=(bumped, bumped))
        self.assertEqual(self.phase3.files_changed_since_arm(),
                         ["reward_calibration.csv"])
        self.session._start_session()
        self.assertIsNone(self.session._manifest)
        self.assertIn("reward_calibration.csv", self.session._status_var.get())

    def test_unusable_reward_calibration_rows_are_named_at_arm(self):
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        csv_path = os.path.join(self.recordings, "reward_calibration_test.csv")
        shutil.copyfile(reward_volume.calibration_path(), csv_path)
        with open(csv_path, "a", encoding="utf-8") as fh:
            fh.write("center,water,3OO,60,10,600,2026-12-05,XX,typo\n")
        _p = mock.patch.object(reward_volume, "calibration_path",
                               return_value=csv_path)
        _p.start()
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(_p.stop)
        self._open_gate()
        self.assertIn("1 row of reward_calibration.csv",
                      self.phase3._arm_warn_var.get())

    def test_unreadable_reward_calibration_at_arm_keeps_the_curve_and_warns(self):
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        with mock.patch.object(reward_volume, "reload_calibration",
                               side_effect=OSError("locked")):
            self._open_gate()
        self.assertIn(
            "\u26a0 reward_calibration.csv could not be read; still using the "
            "curve read before. Fix the file, then untick and re-tick Arm.",
            self.phase3._arm_warn_var.get().split("\n"))

    def test_tone_warning_follows_the_calibration_without_an_arm(self):
        from tmaze.core import cue_calibration as cc
        cal = os.path.join(self.recordings, "cue_calibration_test.json")
        s = self.phase3._config["sequence"]
        cc.save_calibration(cal, {}, {})
        cc.reload_calibration(cal)

        def _restore():
            cc._GAINS_PATH = None
            cc.reload_calibration()
        self.addCleanup(_restore)
        self.phase3._refresh_arm_warnings()
        self.assertIn(f"{s['high_tone_hz']} Hz", self.phase3._arm_warn_var.get())
        cc.save_calibration(cal, {s["high_tone_hz"]: 90,
                                  s["low_tone_hz"]: 80}, {})
        cc.reload_calibration(cal)
        self.phase3._refresh_arm_warnings()
        self.assertEqual(self.phase3._arm_warn_var.get(), "")

    def test_new_reward_calibration_changes_the_width_at_the_next_arm(self):
        import csv
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        csv_path = os.path.join(self.recordings, "reward_calibration_test.csv")
        shutil.copyfile(reward_volume.calibration_path(), csv_path)
        _p = mock.patch.object(reward_volume, "calibration_path",
                               return_value=csv_path)
        _p.start()
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(_p.stop)
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._open_gate()
        before = self.phase3._resolve_reward_pulse()[0]
        # The valve now gives twice as much per ms: the same 70 uL needs less.
        with open(csv_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        rows = list(csv.reader(lines[1:]))
        for row in rows[1:]:
            row[3] = str(float(row[3]) * 2)
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(lines[0] + "\n")
            csv.writer(fh).writerows(rows)
        self._rearm()
        self.assertLess(self.phase3._resolve_reward_pulse()[0], before)

    def test_rat_added_to_the_roster_before_arm_is_recognised_at_start(self):
        self._roster_file([{"id": "700", "aliases": ["Rat 700"]}])
        # One shared Animal ID box (ADR-0053): both tabs read it.
        self.session._animal_id = lambda: "Rat 700"
        self.phase3._animal_id = lambda: "Rat 700"
        self._arm()
        self._start_session()
        self.assertEqual(self.session._manifest.animal, "700")
        self.assertNotIn("not in registry", self.session._status_var.get())

    def test_retired_rat_starts_with_a_warning(self):
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "active": False}])
        self._arm()
        self._start_session()
        self.assertEqual(self.session._manifest.animal, "600")
        self.assertIn("600 is marked retired", self.session._status_var.get())

    def test_reward_box_shows_where_the_files_reward_comes_from(self):
        """docs/decisions/0279: under Files the reward boxes only show the
        reward (greyed), labelled with the file it came from; under Tab the
        unit picked can be typed in."""
        p3 = self.phase3
        p3._refresh_reward_readout()
        p3._sync_settings_locks()
        self.assertEqual(str(p3._pulse_spin.cget("state")), "disabled")
        self.assertEqual(p3._pulse_badge_var.get(), "from phase3.json")
        p3._animal_registry = AnimalRegistry([{"id": "600", "reward_ul": 70.0}])
        p3._show_in_boxes(p3._next_values())
        p3._refresh_reward_readout()
        self.assertEqual(p3._pulse_badge_var.get(), "from animals.json")
        self.assertEqual((p3._reward_by_var.get(), p3._reward_ul_var.get()),
                         ("ul", "70"))
        self._use_tab()
        p3._sync_settings_locks()
        p3._refresh_reward_readout()
        self.assertEqual(str(p3._reward_ul_entry.cget("state")), "normal")
        self.assertEqual(str(p3._pulse_spin.cget("state")), "disabled")
        self.assertEqual(p3._pulse_badge_var.get(), "")

    def test_arm_warns_on_a_tone_with_no_volume_calibration(self):
        from tmaze.core import cue_calibration as cc
        cal = os.path.join(self.recordings, "cue_calibration_test.json")
        s = self.phase3._config["sequence"]
        cc.save_calibration(cal, {s["high_tone_hz"]: 90}, {})
        cc.reload_calibration(cal)

        def _restore():
            cc._GAINS_PATH = None
            cc.reload_calibration()
        self.addCleanup(_restore)
        self._arm()
        warn = self.phase3._arm_warn_var.get()
        self.assertIn(f"{s['low_tone_hz']} Hz", warn)
        self.assertNotIn(f"{s['high_tone_hz']} Hz", warn)
        # Calibrated tones and the next arm clear it.
        cc.save_calibration(cal, {s["high_tone_hz"]: 90,
                                  s["low_tone_hz"]: 80}, {})
        cc.reload_calibration(cal)
        self._rearm()
        self.assertEqual(self.phase3._arm_warn_var.get(), "")

    def test_end_anchor_is_stamped_before_the_camera_close_wait(self):
        """Stop's wait for the video to close (ADR-0240) must not push the
        session end later than the moment Stop was pressed."""
        self._arm()
        self._start_session()
        manifest = self.session._manifest
        stop_called = []

        def slow_stop():
            stop_called.append(time.monotonic())
            time.sleep(0.2)

        self.camera.stop_recording = slow_stop
        self.session._stop_session()
        self.assertEqual(len(stop_called), 1)
        self.assertLessEqual(manifest.t_end["mono"], stop_called[0])

    # ------------------------------ armed-for-another-rat guard (ADR-0261)
    def _two_rats(self):
        """One Animal ID box shared by both tabs, as on the rig (ADR-0053),
        with 600 and 601 on the roster."""
        self.box = "600"
        self.phase3._animal_id = lambda: self.box
        self.session._animal_id = lambda: self.box
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}])

    def _header(self, session_dir):
        sid = os.path.basename(session_dir)
        path = os.path.join(session_dir, "task", f"phase3_{sid}.csv")
        with open(path, encoding="utf-8") as fh:
            return fh.readline()

    def _first_session_then_next_rat(self):
        self._two_rats()
        self._arm()
        first = self._start_session()
        self.session._stop_session()
        self._settle()
        self.box = "601"
        return first

    def test_changing_rat_after_arm_before_start_is_refused(self):
        self._two_rats()
        self._arm()
        self.box = "601"
        before = sorted(os.listdir(self.recordings))
        self.assertEqual(self.phase3.armed_animal(), "600")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        status = self.session._status_var.get()
        self.assertIn("armed for 600", status)
        self.assertIn("re-arm for 601", status)

    def _hub(self):
        self._feed(RatState(zone=HUB, valid=True, confidence=1.0))

    def test_next_rat_after_a_re_arm_starts_under_its_own_name(self):
        self._first_session_then_next_rat()
        old_log = self.phase3._log
        self.phase3._enable_var.set(False)
        self._hub()
        self._arm()
        self.assertEqual(self.phase3.armed_animal(), "601")
        second = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNot(self.phase3._log, old_log)          # a fresh run
        self.assertEqual(self.session._manifest.animal, "601")
        self.assertIn("animal=601 ", self._header(second))

    def test_next_rat_is_refused_with_tracking_off(self):
        """Start would take over the old run even with the gate closed, and
        the gate reopening would resume it, so the check ignores the gate."""
        self._two_rats()
        self._arm()
        self.box = "601"
        self.camera.tracking = False
        self._hub()                                          # gate closes
        before = sorted(os.listdir(self.recordings))
        self.assertEqual(self.phase3.armed_animal(), "600")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        self.assertIn("re-arm for 601", self.session._status_var.get())

    def test_re_arm_with_tracking_off_takes_effect_once_tracking_is_on(self):
        self._first_session_then_next_rat()
        old_log = self.phase3._log
        self.camera.tracking = False
        self._hub()
        self.phase3._enable_var.set(False)
        self._hub()
        self.phase3._enable_var.set(True)
        self._hub()
        # Not applied yet: Start would still resume 600's run.
        self.assertEqual(self.phase3.armed_animal(), "600")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.camera.tracking = True
        self._hub()                                          # the re-arm lands
        self.assertIsNot(self.phase3._log, old_log)
        self.assertEqual(self.phase3.armed_animal(), "601")
        second = self._start_session()
        self.assertTrue(self.session.is_active())
        self._hub()
        self.assertEqual(self.phase3._reopen_resumes, 0)
        self.assertIn("animal=601 ", self._header(second))

    def test_first_arm_after_start_is_for_the_rat_in_the_box(self):
        # No run exists yet (tracking was never on), so there is nothing to
        # compare; the run arms for the box's rat once the gate opens.
        self._two_rats()
        self.box = "601"
        self.phase3._mode = "FREEROAM"
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertIsNone(self.phase3._log)
        self.assertIsNone(self.phase3.armed_animal())
        session_dir = self._start_session()
        self.assertTrue(self.session.is_active())
        self.camera.tracking = True
        self._hub()
        self.assertEqual(self.phase3._reopen_resumes, 0)
        self.assertIn("animal=601 ", self._header(session_dir))

    def test_armed_with_a_blank_box_then_typed_is_refused(self):
        self._two_rats()
        self.box = ""
        self._arm()
        self.assertEqual(self.phase3.armed_animal(), "unknown")
        self.box = "600"
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("armed for unknown", self.session._status_var.get())

    def test_same_rat_start_after_stop_waits_for_a_re_arm(self):
        """The same rat (here by an alias) still needs a fresh Arm."""
        self._two_rats()
        self._arm()
        self._start_at(0)
        self.session._stop_session()
        self._settle()
        self.box = "Rat 600"                   # an alias is the same rat
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        status = self.session._status_var.get()
        self.assertNotIn("armed for", status)
        self.assertIn("arm Phase 3 first", status)
        self._rearm()
        self._hub()
        self._start_at(1)
        self.assertTrue(self.session.is_active())

    def _next_session(self, box, second):
        """Stop, untick, set the box and re-arm, then Start; returns the new
        session folder."""
        self.session._stop_session()
        self._settle()
        self.phase3._enable_var.set(False)
        self._hub()
        self.box = box
        self._arm()
        return self._start_at(second)

    def test_a_later_start_names_the_rats_earlier_sessions_today(self):
        """docs/decisions/0285 (owner, 2026-12-14): an information-only note
        names every earlier Phase 3 session of the same rat today, with
        another rat in between; another rat gets no note about it."""
        self._two_rats()
        self._arm()
        dir_a = self._start_at(0)
        self.assertEqual(self._notes_tagged(AUTO_EARLIER_SESSION), [])
        self._run_full_trial("left")
        dir_b = self._next_session("601", second=1)
        self.assertEqual(self._notes_tagged(AUTO_EARLIER_SESSION), [])
        self._next_session("Rat 600", second=2)
        notes = self._notes_tagged(AUTO_EARLIER_SESSION)
        self.assertEqual(len(notes), 1)
        self.assertIn(f"{os.path.basename(dir_a)} (1 trial,", notes[0].text)
        self.assertNotIn("probe unknown", notes[0].text)
        self.assertNotIn("water unknown", notes[0].text)
        self.assertNotIn(os.path.basename(dir_b), notes[0].text)
        self.assertIn("rat already ran Phase 3 today",
                      self.session._status_var.get())

    def test_rat_changed_between_the_tick_and_the_run_is_refused(self):
        """docs/decisions/0270 (review of WP-4G12): Arm ticked for 600 with
        tracking off, then the box changed to 601 before the run began. The
        run is 601's (so ADR-0261's check passes), but the reward and daily
        water target were sized for 600: the reward line warns and Start
        refuses until a re-tick sizes them for 601."""
        self._two_rats()
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70.0},
             {"id": "601", "daily_water_ml": 9.0, "reward_ul": 70.0}])
        self.phase3._mode = "FREEROAM"
        self.phase3._enable_var.set(True)                # gate shut: no run
        self._hub()
        self.assertIsNone(self.phase3._log)
        self.box = "601"
        self.camera.tracking = True
        self._hub()                                      # the run begins
        self.assertEqual(self.phase3.armed_animal(), "601")
        self.phase3._refresh_reward_readout()
        self.assertIn("were sized for 600 when \"Arm Phase 3\" was ticked, "
                      "but the Animal ID box now says 601. Untick and "
                      "re-tick Arm before Start.",
                      self.phase3._reward_vol_var.get())
        before = sorted(os.listdir(self.recordings))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        self.assertIn("reward sized for 600 - re-arm for 601",
                      self.session._status_var.get())

        self.phase3._enable_var.set(False)
        self._hub()
        self.phase3._enable_var.set(True)
        self._hub()
        self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 9.0)
        self.phase3._refresh_reward_readout()
        self.assertNotIn("now says", self.phase3._reward_vol_var.get())

    # ------------------------------ firmware-clock echoes (ADR-0165)
    def test_apply_routes_firmware_echoes_to_the_actuation_thread(self):
        """The serial-thread apply() must route a CHOICE cue-on echo and a
        SOL/REWARD echo to the actuation thread (the sole log writer), carrying the
        firmware ms; a RETURN cue echo must NOT feed the choice-cue stamp."""
        captured = []
        self.phase3._enqueue_act = captured.append
        self.phase3.apply(protocol.classify("12100,CUE,ON,CHOICE,4000"))
        self.phase3.apply(protocol.classify("12550,SOL,2,1"))
        self.phase3.apply(protocol.classify("13000,REWARD,CENTER,500"))
        self.phase3.apply(protocol.classify("13500,CUE,ON,RETURN,8000"))
        # An AM-noise echo also carries its noise seed (docs/decisions/0222).
        self.phase3.apply(protocol.classify("14000,CUE,ON,CHOICE,2.5,100,AM,77"))
        self.assertIn(("cue_ack", 12100, None), captured)
        self.assertIn(("reward_ack", 12550), captured)
        self.assertIn(("reward_ack", 13000), captured)
        # A RETURN cue echo feeds the return-cue stamp, not the choice one.
        self.assertIn(("return_cue_ack", 13500, None), captured)
        self.assertNotIn(("cue_ack", 13500, None), captured)
        self.assertIn(("cue_ack", 14000, 77), captured)

    def test_only_reward_spout_sol_echoes_count_as_reward_echoes(self):
        """[A-22]: a drain (sol 3) or rinse (sol 4) echo is never a reward, so it
        must not stamp reward_cmd_fw_ms; the R1-R3 spouts (sol 0-2) and REWARD
        lines still do (docs/decisions/0256)."""
        captured = []
        self.phase3._enqueue_act = captured.append
        self.phase3.apply(protocol.classify("20000,SOL,2,3,300"))
        self.phase3.apply(protocol.classify("20100,SOL,2,4,150"))
        self.assertEqual([c for c in captured if c[0] == "reward_ack"], [])
        for i, sol in enumerate((0, 1, 2)):
            self.phase3.apply(protocol.classify(f"{21000 + i},SOL,2,{sol},365"))
        self.phase3.apply(protocol.classify("22000,REWARD,2,MANUAL,365"))
        self.assertEqual([c for c in captured if c[0] == "reward_ack"],
                         [("reward_ack", 21000), ("reward_ack", 21001),
                          ("reward_ack", 21002), ("reward_ack", 22000)])

    def test_firmware_echoes_stamp_the_trial_fw_ms_cells(self):
        """End of the wiring: the actuation thread binds the echo ms to the pending
        trial's choice_cue_on_fw_ms / reward_cmd_fw_ms (docs/decisions/0165), and a
        later (top-up) reward echo does not overwrite the prime's firmware time."""
        self._open_gate()
        self._run_a_trial()                        # arms; a log now exists
        # The CHOICE cue, prime, and RETURN cue were commanded for trial 0.
        self.phase3._pending_cue_ack_index = 0
        self.phase3._pending_reward_ack_index = 0
        self.phase3._pending_return_cue_ack_index = 0
        self.phase3._process_act_item(("cue_ack", 12100), self.phase3._act_snapshot)
        self.phase3._process_act_item(("reward_ack", 12550),
                                      self.phase3._act_snapshot)
        self.phase3._process_act_item(("return_cue_ack", 12800),
                                      self.phase3._act_snapshot)
        row0 = self.phase3._log._rows[0]
        self.assertEqual(row0.choice_cue_on_fw_ms, "12100")
        self.assertEqual(row0.reward_cmd_fw_ms, "12550")
        self.assertEqual(row0.return_cue_on_fw_ms, "12800")
        # A stray later reward echo (a top-up) must not overwrite the prime's ms.
        self.phase3._pending_reward_ack_index = 0
        self.phase3._process_act_item(("reward_ack", 99999),
                                      self.phase3._act_snapshot)
        self.assertEqual(self.phase3._log._rows[0].reward_cmd_fw_ms, "12550")

    # ------------------------------- bundle config from live values (ADR-0243)
    def _bundle_phase3(self, session_dir):
        with open(os.path.join(session_dir, "config", "phase3.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def _bundle_settings_used(self, session_dir):
        """The bundle's session_settings_used.json (docs/decisions/0277)."""
        with open(os.path.join(session_dir, "config",
                               "session_settings_used.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    @staticmethod
    def _by_setting(settings):
        """``{setting: (value, source)}`` of a settings list."""
        return {r["setting"]: (r["value"], r["source"]) for r in settings}

    def _auto_notes(self, tag):
        self.session._drain_interventions()
        return [e for e in self.session._notelog.entries() if e.tag == tag]

    def test_start_records_live_values_without_writing_host_files(self):
        """Start does not write host/phase3.json or host/session_meta.json
        (both are git-tracked): the bundle's phase3.json is the file as the
        tab loaded it, the tab's live, un-Saved values are listed with source
        ``tab`` in session_settings_used.json (docs/decisions/0277, under
        Settings from: Tab since 0279), and the sticky trainer / reward type
        go to the git-ignored rig_prefs.json."""
        with open(self.phase3._config_path, "rb") as fh:
            loaded = fh.read()
        self._use_tab()
        live_pulse = self.phase3._current_pulse_ms() + 123
        self.phase3._pulse_var.set(str(live_pulse))
        self.session._trainer_var.set("RJ")
        self._open_gate()
        session_dir = self._start_session()

        self._assert_host_config_untouched()
        self.assertFalse(os.path.exists(
            os.path.join(self.recordings, "session_meta_test.json")))
        with open(self.prefs_file, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["trainer"], "RJ")
        with open(os.path.join(session_dir, "config", "phase3.json"),
                  "rb") as fh:
            self.assertEqual(fh.read(), loaded)
        record = self._bundle_settings_used(session_dir)
        self.assertEqual(
            {k: v for k, v in record.items() if k != "settings"},
            {"schema_version": 2, "session_id": self.session._session_id,
             "session_mode": "phase3", "stage": "Phase 3",
             "task_label": "cued task", "settings_from": "tab"})
        # The no-effect marks reach a "Tab" bundle, as the core computes them
        # from the record's own values (docs/decisions/0283).
        from tmaze.core.phase3 import settings_source
        from tmaze.core.session import settings_used
        marked = {r["setting"] for r in record["settings"]
                  if r.get("in_effect") is False}
        self.assertTrue(marked)
        self.assertEqual(marked, settings_source.not_in_effect(
            settings_used.rows_to_nested(record["settings"])))
        used = self._by_setting(record["settings"])
        self.assertEqual(used["reward.pulse_ms"], (live_pulse, "tab"))
        self.assertEqual(used["sequence.max_trials"][1], "phase3.json")
        self.assertNotIn("sequence.seed", used)
        self.assertEqual(
            used["sequence.high_tone_is_left"],
            (self.session._manifest.provenance["cue_mapping"]
             ["high_tone_is_left"], "tab"))
        self.assertEqual(self.session._manifest.provenance["cue_mapping"],
                         {"high_tone_is_left": True, "source": "tab"})
        with open(os.path.join(session_dir, "config", "config_snapshot.json"),
                  encoding="utf-8") as fh:
            names = [e["name"] for e in json.load(fh)["files"] if e["present"]]
        self.assertIn("session_settings_used.json", names)

    def test_the_bundle_copy_is_the_file_as_loaded(self):
        """Owner, docs/decisions/0277: phase3.json edited on disk after the
        tab loaded it (no Reload) does not reach the bundle; the copy is
        what the run uses."""
        with open(self.phase3._config_path, "rb") as fh:
            loaded = fh.read()
        edited = json.loads(loaded)
        edited.setdefault("reward", {})["max_topups"] = 9
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump(edited, fh)
        self._open_gate()
        session_dir = self._start_session()
        with open(os.path.join(session_dir, "config", "phase3.json"),
                  "rb") as fh:
            self.assertEqual(fh.read(), loaded)
        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertNotEqual(used["reward.max_topups"][0], 9)

    def test_after_a_save_the_bundle_copy_is_the_saved_file(self):
        """Owner, docs/decisions/0277: the copy is the file as last loaded
        or as written by the last Save."""
        self.phase3._pulse_var.set("333")
        self.phase3._save_settings()
        with open(self.phase3._config_path, "rb") as fh:
            saved = fh.read()
        self.assertEqual(json.loads(saved)["reward"]["pulse_ms"], 333)
        self._open_gate()
        session_dir = self._start_session()
        with open(os.path.join(session_dir, "config", "phase3.json"),
                  "rb") as fh:
            self.assertEqual(fh.read(), saved)

    def test_tab_keys_list_every_value_the_tab_folds_in(self):
        """settings_rows labels the keys in TAB_KEYS ``tab``; a tab control
        left off that list would quietly be labelled phase3.json
        (docs/decisions/0277). Every loaded value is marked, the tab's values
        folded in, and the keys no longer marked must be exactly the list
        (the probe tick is applied separately, at arm)."""
        from tmaze.core.phase3.phase3_config import TAB_KEYS
        marker = "<not from the tab>"

        def mark(node):
            return {k: mark(v) if isinstance(v, dict) else marker
                    for k, v in node.items()}
        self.phase3._config = mark(self.phase3._config)
        folded = set()

        def walk(node, prefix):
            for k, v in node.items():
                if isinstance(v, dict):
                    walk(v, f"{prefix}{k}.")
                elif v != marker:
                    folded.add(f"{prefix}{k}")
        walk(self.phase3._collect_live_config(), "")
        self.assertEqual(folded,
                         set(TAB_KEYS) - {"sequence.probe_blocks.enabled"})

    def test_start_writes_session_labels_to_manifest_and_meta(self):
        """docs/decisions/0244: both files carry the same five labels; today
        every session is a Phase 3 task session."""
        self._open_gate()
        session_dir = self._start_session()
        sid = self.session._session_id
        with open(os.path.join(session_dir, f"session_{sid}.json"),
                  encoding="utf-8") as fh:
            manifest = json.load(fh)
        with open(os.path.join(session_dir, "config", "session_meta.json"),
                  encoding="utf-8") as fh:
            meta = json.load(fh)
        want = {"session_mode": "phase3", "epoch": "task",
                "session_group": sid.rsplit("_", 1)[0], "test": False,
                "ephys": None}
        for doc in (manifest, meta):
            self.assertEqual({k: doc[k] for k in want}, want)
        self.assertEqual(manifest["schema_version"], 6)
        self.assertEqual(meta["schema_version"], 2)

    def test_bundle_carries_live_cue_generator_and_debias_values(self):
        """Every GUI-editable section reaches the bundle's settings record,
        not just the pulse (docs/decisions/0277), under Settings from: Tab
        (docs/decisions/0279)."""
        from tmaze.core.phase3.trial_sequence import GEN_DEBIAS_BLOCKS
        self._use_tab()
        self.phase3._return_var.set(False)
        self.phase3._up_stem_var.set(False)
        self.phase3._gen_var.set(GEN_DEBIAS_BLOCKS)
        self.phase3._db_window_var.set("12")
        self._open_gate()
        used = self._by_setting(self._bundle_settings_used(
            self._start_session())["settings"])
        self.assertEqual(used["cue.return_enabled"], (False, "tab"))
        self.assertEqual(used["cue.require_up_stem"], (False, "tab"))
        self.assertEqual(used["sequence.generator"], (GEN_DEBIAS_BLOCKS, "tab"))
        self.assertEqual(used["sequence.debias_blocks.window"], (12, "tab"))

    def test_start_leaves_an_existing_host_file_byte_for_byte(self):
        """With a real phase3.json on disk and an un-Saved tab edit, Start
        leaves the file exactly as it was."""
        from tmaze.core.phase3.phase3_config import (default_config,
                                                     save_phase3_config)
        save_phase3_config(self.phase3._config_path, default_config())
        self.phase3._load_config()
        with open(self.phase3._config_path, "rb") as fh:
            before = fh.read()
        self.phase3._pulse_var.set("321")
        self._open_gate()
        self._start_session()
        with open(self.phase3._config_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_an_archived_copy_dropped_in_as_the_host_file_loads(self):
        """A bundle's config/phase3.json copied back over host/phase3.json
        passes the strict check and arms (older copies with archive-only keys:
        test_phase3_config)."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "high_tone_is_left": False, "reward_ul": 70.0}])
        self._arm()
        session_dir = self._start_session()
        shutil.copyfile(os.path.join(session_dir, "config", "phase3.json"),
                        self.phase3._config_path)
        self.phase3._load_config()
        self.assertEqual(self.phase3._config_error, "")

    def test_bad_reload_mid_session_keeps_the_run_and_blocks_the_next_arm(self):
        """A typo saved and Reloaded during a session leaves the running arm on
        its last good settings (gate open, tab not reset, bundle-able), notes
        it, and blocks only the next arm until the file is fixed (ADR-0243)."""
        import tkinter.messagebox as mb
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"reward": {"pulse_ms": 420}}, fh)
        self.phase3._load_config()
        self.phase3._apply_config_to_vars()
        self._arm()
        self._start_session()
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"cue": {"min_confidense": 0.5}}, fh)
        self.phase3._reload_settings()

        self.assertTrue(self.phase3._gate_open())
        self.assertTrue(self.phase3._config_kept)
        self.assertEqual(self.phase3._config["reward"]["pulse_ms"], 420)
        self.assertEqual(self.phase3._pulse_var.get(), "420")
        self.assertIn("keeps running", mb.showerror.call_args.args[1])
        notes = self._auto_notes(AUTO_CONFIG_EDIT)
        self.assertTrue(any("Reload failed" in n.text for n in notes))
        self.assertEqual(
            self._by_setting(self.phase3.settings_used()["settings"])
            ["reward.pulse_ms"], (420, "phase3.json"))
        # The bundle copy is the last good file, not the broken one (0277).
        self.assertEqual(self.phase3.config_copy(),
                         ("phase3.json", b'{"reward": {"pulse_ms": 420}}'))
        self.phase3._refresh_arm_warnings()
        self.assertIn("will not arm again", self.phase3._arm_warn_var.get())
        # A second bad Reload still keeps the good settings.
        self.phase3._reload_settings()
        self.assertEqual(self.phase3._config["reward"]["pulse_ms"], 420)

        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)                # re-arm refused
        self.assertFalse(self.phase3._enable_var.get())

        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"reward": {"pulse_ms": 420}}, fh)
        self.phase3._reload_settings()
        self.assertFalse(self.phase3._config_kept)
        self.assertEqual(self.phase3._config_error, "")
        self.phase3._enable_var.set(True)
        self.assertTrue(self.phase3._enable_var.get())

    def test_bad_reload_while_not_armed_shows_defaults(self):
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"reward": {"pulse_ms": 420}}, fh)
        self.phase3._reload_settings()
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            fh.write("{oops")
        self.phase3._reload_settings()
        self.assertFalse(self.phase3._config_kept)
        self.assertNotEqual(self.phase3._config["reward"]["pulse_ms"], 420)

    def test_mid_session_reload_of_a_cap_limit_waits_for_the_next_arm(self):
        """docs/decisions/0279 (owner; the limit applied at once under
        0190/0243): a Reload during a recording does not change the run's
        session limit, and the note says it applies at the next Arm."""
        import unittest.mock as mock
        from tmaze.core.phase3.phase3_config import (default_config,
                                                     save_phase3_config)
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        self._open_gate()
        self._start_session()
        cfg = default_config()
        cfg["session_cap"]["max_minutes"] = 30
        save_phase3_config(self.phase3._config_path, cfg)
        self.phase3._reload_settings()
        with mock.patch("tmaze.ui.phase3_controller.CONFIG_EDIT_SETTLE_S", 0.0):
            self.phase3._watch_config_edits()
            self.phase3._watch_config_edits()
        notes = [n.text for n in self._auto_notes(AUTO_CONFIG_EDIT)
                 if "session_cap.max_minutes" in n.text]
        self.assertEqual(len(notes), 1)
        self.assertIn("applies only at the next Arm outside a recording",
                      notes[0])
        self.assertEqual(self.phase3.resolved_session_cap()["max_minutes"],
                         default_config()["session_cap"]["max_minutes"])

    def test_bundle_records_a_per_animal_cue_mapping(self):
        """A per-animal cue mapping (animals.json) overrides phase3.json for the
        run, so the bundle's settings record lists it with its source, and its
        phase3.json keeps the file's own value (docs/decisions/0277)."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "high_tone_is_left": False}])
        self._arm()
        session_dir = self._start_session()
        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertEqual(used["sequence.high_tone_is_left"],
                         (False, "animals.json"))
        self.assertIs(
            self._bundle_phase3(session_dir)["sequence"]["high_tone_is_left"],
            True)

    def test_an_invalid_tab_value_refuses_arm(self):
        """docs/decisions/0278/0279: under Tab an invalid value (min_errors >
        window) refuses Arm with the reason, so no run is recorded on it."""
        self._use_tab()
        self.phase3._db_window_var.set("2")
        self.phase3._db_min_errors_var.set("9")     # > window -> invalid
        self._open_gate()
        self.assertFalse(self.phase3.is_armed())
        self.assertIn("The Phase 3 tab holds a value the rig cannot use",
                      self._last_error())

    def test_an_unreadable_tab_box_records_the_files_values(self):
        """Unarmed with a Tab box the rig cannot read (a blank Pulse box),
        the settings record lists the Files values, with phase3.json as
        their source (docs/decisions/0277, 0279)."""
        self._use_tab()
        self.phase3._pulse_var.set("")
        record = self.phase3.settings_used()
        self.assertEqual(record["settings_from"], "files")
        used = self._by_setting(record["settings"])
        self.assertEqual(used["reward.pulse_ms"],
                         (self.phase3._config["reward"]["pulse_ms"],
                          "phase3.json"))

    def test_mistyped_phase3_json_blocks_arming_until_fixed(self):
        """An unknown key (a typo) in phase3.json is not silently ignored: the
        tab refuses to arm, says why on the red line, and lists the file for
        the start-up warning; fixing the file and reloading clears it."""
        from tmaze.core import config_problems
        name = os.path.basename(self.phase3._config_path)
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"reward": {"pulse_msx": 300}}, fh)
        self.phase3._load_config()
        self._open_gate()
        self.assertFalse(self.phase3._enable_var.get())
        self.assertFalse(self.phase3._gate_open())
        self.assertIn("pulse_msx", self.phase3._config_error)
        self.assertIsNotNone(config_problems.get(name))
        self.phase3._refresh_arm_warnings()
        self.assertIn("will not arm", self.phase3._arm_warn_var.get())
        self.assertEqual(self.phase3._disarm_count, 0)

        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump({"reward": {"pulse_ms": 300}}, fh)
        self.phase3._load_config()
        self.assertEqual(self.phase3._config_error, "")
        self.assertIsNone(config_problems.get(name))
        self._open_gate()
        self.assertTrue(self.phase3._enable_var.get())

    def test_save_refuses_to_overwrite_an_unusable_file(self):
        """Saving while phase3.json could not be used would replace the
        hand-edited schedule with the defaults shown in the tab."""
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        self.phase3._load_config()
        self.phase3._save_settings()
        with open(self.phase3._config_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{not json")

    def test_a_missing_phase3_json_blocks_arming_until_restored(self):
        """A missing phase3.json no longer means "arm on the built-in
        defaults": the tick is refused in plain words, the red line says why,
        the file is on the start-up list and Save writes nothing; restoring it
        and pressing Reload clears all of it (WP-4G13, ADR-0271)."""
        import tkinter.messagebox as mb
        from tmaze.core import config_problems
        from tmaze.core.phase3.phase3_config import (default_config,
                                                     save_phase3_config)
        name = os.path.basename(self.phase3._config_path)
        missing = config_problems.missing_file_text(name)
        os.remove(self.phase3._config_path)
        self.phase3._reload_settings()
        self.assertEqual(self.phase3._config_error, missing)
        self.assertEqual(
            config_problems.get(name).error,
            config_problems.will_not_arm_note(missing, "Phase 3"))

        mb.showerror.reset_mock()
        self._open_gate()
        self.assertFalse(self.phase3._enable_var.get())
        self.assertFalse(self.phase3._gate_open())
        mb.showerror.assert_called_once_with(
            "Arm Phase 3",
            f"{name} could not be used, so Phase 3 will not arm:\n{missing}"
            "\n\nFix the file, then press Reload.")
        self.phase3._refresh_arm_warnings()
        self.assertIn(f"{name} could not be used ({missing}). Phase 3 will "
                      "not arm", self.phase3._arm_warn_var.get())
        self.phase3._save_settings()
        self.assertFalse(os.path.exists(self.phase3._config_path))

        save_phase3_config(self.phase3._config_path, default_config())
        self.phase3._reload_settings()
        self.assertEqual(self.phase3._config_error, "")
        self.assertIsNone(config_problems.get(name))
        self._open_gate()
        self.assertTrue(self.phase3._enable_var.get())

    def test_a_missing_phase3_json_at_launch_is_listed(self):
        """A tab built with no phase3.json lists it from the start
        (ADR-0271)."""
        import unittest.mock as mock
        from tmaze.core import config_problems
        missing_path = os.path.join(self.recordings, "phase3_absent.json")
        with mock.patch("tmaze.ui.phase3_controller.PHASE3_PATH",
                        missing_path):
            view = Phase3ControlView(
                self.root, camera=self.camera, pipeline=_FakePipeline(),
                send=lambda _cmd: True, animal_id=lambda: "600",
                animal_registry=AnimalRegistry(),
                animals_path=os.path.join(self.recordings,
                                          "animals_test.json"))
        self.addCleanup(view.close)
        missing = config_problems.missing_file_text("phase3_absent.json")
        self.assertEqual(view._config_error, missing)
        self.assertEqual(config_problems.get("phase3_absent.json").path,
                         missing_path)

    def test_a_deleted_phase3_json_mid_session_keeps_the_run(self):
        """phase3.json deleted and Reloaded during a session is treated like
        a broken file: the running arm keeps its settings and only the next
        arm is refused (ADR-0243, ADR-0271)."""
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        self._arm()
        self._start_session()
        os.remove(self.phase3._config_path)
        self.phase3._reload_settings()
        self.assertTrue(self.phase3._config_kept)
        self.assertTrue(self.phase3._gate_open())
        self.assertIn("the file is missing", self.phase3._config_error)
        notes = self._auto_notes(AUTO_CONFIG_EDIT)
        self.assertTrue(any("Reload failed" in n.text for n in notes))

    def test_mid_session_edits_leave_one_note_each(self):
        """A tab change during a session is noted once it settles, saying
        it applies only at the next Arm outside a recording (every value but
        the minimum reward gap; docs/decisions/0279)."""
        import unittest.mock as mock
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        self._use_tab()
        self._open_gate()
        self._start_session()
        with mock.patch("tmaze.ui.phase3_controller.CONFIG_EDIT_SETTLE_S", 0.0):
            self.phase3._pulse_var.set("321")
            self.phase3._conf_var.set("0.9")
            self.phase3._watch_config_edits()        # change seen, settling
            self.assertEqual(self._auto_notes(AUTO_CONFIG_EDIT), [])
            self.phase3._watch_config_edits()        # settled -> noted
            self.phase3._watch_config_edits()        # nothing new
        texts = sorted(n.text for n in self._auto_notes(AUTO_CONFIG_EDIT))
        self.assertEqual(len(texts), 2)
        self.assertIn("cue.min_confidence", texts[0])
        self.assertIn("reward.pulse_ms", texts[1])
        for text in texts:
            self.assertIn("applies only at the next Arm outside a recording",
                          text)

    def test_no_edit_notes_outside_a_session(self):
        import unittest.mock as mock
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        with mock.patch("tmaze.ui.phase3_controller.CONFIG_EDIT_SETTLE_S", 0.0):
            self.phase3._pulse_var.set("321")
            self.phase3._watch_config_edits()
            self.phase3._watch_config_edits()
        self.assertEqual(self._auto_notes(AUTO_CONFIG_EDIT), [])

    def test_phase3_reward_backstop_comes_from_phase3_json(self):
        """Phase 3's minimum gap between rewards is its own phase3.json value,
        published for the actuation thread, not the Rules tab's setting."""
        self.phase3._config["reward"]["min_interval_ms"] = 250
        self.phase3._publish_snapshot()
        self.assertEqual(self.phase3._act_snapshot.reward_min_interval_ms, 250)
        self.phase3._refresh_seq_info()
        self.assertIn("reward gap 250 ms", self.phase3._seq_info_var.get())

    def test_rig_note_during_a_session_lands_on_its_timeline(self):
        """docs/decisions/0235: the Rig note popup gets the running session id,
        and a saved note is marked on that session's notes as auto:rig_note."""
        import unittest.mock as mock
        from tmaze.core.records.rig_log import RigNote
        from tmaze.core.session import session_notes
        self._open_gate()
        self._start_session()
        with mock.patch("tmaze.ui.session_controller.open_rig_note_dialog"
                        ) as dlg:
            self.session._open_rig_note_dialog()
        kwargs = dlg.call_args.kwargs
        self.assertEqual(kwargs["session_id"], self.session._session_id)
        kwargs["on_saved"](RigNote(
            id="rn-20261203-100000", created_iso="2026-12-03T10:00:00",
            operator="RJ", category="bug", text="left port drips",
            effective_from="2026-12-03T10:00:00"))
        last = self.session._notelog.entries()[-1]
        self.assertEqual(last.tag, session_notes.AUTO_RIG_NOTE)
        self.assertIn("rn-20261203-100000", last.text)
        self.assertTrue(last.is_auto())

    def test_rig_note_without_a_session_has_no_session_id(self):
        import unittest.mock as mock
        with mock.patch("tmaze.ui.session_controller.open_rig_note_dialog"
                        ) as dlg:
            self.session._open_rig_note_dialog()
        self.assertIsNone(dlg.call_args.kwargs["session_id"])

    def test_bundle_config_records_the_reward_pulse_actually_used(self):
        """docs/decisions/0223: with a per-animal reward the tab's Pulse field is
        ignored, so the bundle's record of the settings used (and the summary
        that reads it) carry the pulse the run used - matching the trial-CSV
        header and the manifest - and host/phase3.json is not written
        (ADR-0243, docs/decisions/0277)."""
        self.phase3._pulse_var.set("470")
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70.0}])
        self._arm()
        session_dir = self._start_session()

        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertEqual(used["reward.pulse_ms"], (365, "animals.json"))
        self.assertEqual(used["animals.reward_ul"], (70.0, "animals.json"))
        self.assertEqual(used["animals.daily_water_ml"], (8.0, "animals.json"))
        self.assertNotIn("pulse_ms_source", self._bundle_phase3(session_dir)
                         ["reward"])
        self.assertEqual(
            self.session._manifest.provenance["reward_policy"]["pulse_ms"], 365)
        self.assertIn("reward_pulse_ms=365", self.phase3._log.render_csv())
        self._assert_host_config_untouched()
        self.assertEqual(task_summary.task_params_from_bundle(session_dir)
                         ["reward_pulse_ms"], 365)

    @staticmethod
    def _expected_task_files(csv_name):
        """The files a Phase 3 session writes into task/: the trial CSV, its
        paired excursion-event log (ADR-0109) and the session's manual-pulse
        file (ADR-0257), in os.listdir sorted order ('.' sorts before '_', so
        the trial CSV comes before its excursions)."""
        sid = csv_name[len("phase3_"):-4]
        return sorted([csv_name, csv_name[:-4] + "_excursions.csv",
                       f"manual_pulses_{sid}.csv"])

    # --------------------------------------------------------------- tests
    def test_arming_before_start_still_lands_data_in_the_session_folder(self):
        """The ADR-0060 order: arm first, so the gate opens before the session
        exists. The file must still end up in the session's task/ folder."""
        self._open_gate()
        self._run_a_trial()
        self.assertIsNone(self.phase3.current_log_path(),
                          "pre-session arm keeps the plan in memory - no orphan on "
                          "disk (Increment 4b)")

        session_dir = self._start_session()
        self._run_a_trial()
        self.session._resolve_paths(reschedule=False)

        expected = os.path.join(session_dir, "task",
                                f"phase3_{os.path.basename(session_dir)}.csv")
        self.assertEqual(self.phase3.current_log_path(), expected)
        self.assertEqual(self._task_files(session_dir),
                         self._expected_task_files(os.path.basename(expected)))
        # Stored relative to the bundle folder (docs/decisions/0249).
        name = os.path.basename(expected)
        self.assertEqual(self.session._manifest.streams["phase3_task"], f"task/{name}")
        # The excursion-event log is registered as its own stream (ADR-0109).
        self.assertEqual(self.session._manifest.streams["phase3_excursions"],
                         f"task/{name[:-4]}_excursions.csv")

    def test_phase3_manifest_paths_are_relative_to_the_bundle(self):
        """docs/decisions/0249: a finished Phase 3 manifest names every file
        relative to its folder, including the camera stats written only after
        Stop, and a moved copy's files all resolve with the original gone."""
        from tmaze.core.session import bundle_audit
        from tmaze.core.session.bundle_audit_inputs import load_inputs
        self.camera.write_files = True
        self._open_gate()
        session_dir = self._start_session()
        self._run_a_trial()
        self.session._stop_session()
        sid = os.path.basename(session_dir)
        with open(os.path.join(session_dir, f"session_{sid}.json"),
                  encoding="utf-8") as fh:
            streams = json.load(fh)["streams"]
        for key in ("phase3_task", "phase3_excursions", "serial_full", "camera_video",
                    "camera_sidecar", "camera_background", "dlc_head", "camera_stats",
                    "config_dir", "config_snapshot", "summary_json"):
            self.assertIn(key, streams)
        for key, value in streams.items():
            if key != "camera_codec":
                self.assertFalse(os.path.isabs(value) or ":" in value, f"{key}: {value}")
                self.assertTrue(os.path.exists(os.path.join(session_dir, value)),
                                f"{key}: {value}")
        self.assertEqual(streams["camera_video"], f"video/{sid}.mkv")
        self.assertEqual(streams["camera_stats"], f"video/{sid}_camera_stats.json")

        moved = os.path.join(tempfile.mkdtemp(prefix="test_p3_moved_"), sid)
        self.addCleanup(shutil.rmtree, os.path.dirname(moved), ignore_errors=True)
        shutil.copytree(session_dir, moved)
        shutil.rmtree(session_dir)
        audit = bundle_audit.audit_bundle(load_inputs(moved))
        self.assertEqual([i.key for i in audit.issues if i.check == "files"], [])

    def test_armed_without_session_writes_nothing_and_says_not_recording(self):
        """Increment 4b: arming before a session exists keeps the plan in memory -
        no trial/excursion file on disk, and the status line says NOT RECORDING so
        a run is never mistaken for one that is being recorded."""
        self._open_gate()
        self._run_a_trial()                        # armed, gate open, no session

        self.assertIsNone(self.phase3.current_log_path())
        self.assertIsNone(self.phase3.current_excursion_path())
        # A write attempt in this state is a no-op (guarded on _log_path is None),
        # so nothing lands and no write error is recorded either.
        self.phase3._write_log()
        self.phase3._write_excursion_log()
        self.assertEqual(self.phase3._write_errors, {})

        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("NOT RECORDING", self.phase3._status_text)

        # Start binds a folder; the status then drops the warning and the file
        # appears, complete with the pre-Start trial.
        self._start_session()
        self.assertIsNotNone(self.phase3.current_log_path())
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertNotIn("NOT RECORDING", self.phase3._status_text)

    def test_rebound_file_keeps_the_trials_run_before_start(self):
        """Rebinding re-points the path; it must not lose the table built while
        the operator was arming and placing the rat."""
        self._open_gate()
        self._run_a_trial()
        rows_before = len(self.phase3.published_state().rows)
        index_before = self.phase3.published_state().current_index

        session_dir = self._start_session()

        state = self.phase3.published_state()
        self.assertEqual(len(state.rows), rows_before)
        self.assertEqual(state.current_index, index_before)
        # The whole table is rendered on every write, so the session's file is
        # complete immediately - including the pre-Start trial's start stamp.
        with open(self.phase3.current_log_path(), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(f"session_id={os.path.basename(session_dir)}", text)

    def test_start_stamps_canonical_session_t0_into_the_header(self):
        """ADR-0124: Start Session hands the manifest t0 to Phase 3, and the rebind
        stamps it into the header so the trial file self-anchors to the one shared
        instant every stream uses."""
        self._open_gate()
        self._run_a_trial()                        # arms (no t0 known yet)
        self._start_session()                      # rebind stamps t0

        t0_iso = self.session._manifest.t0["iso"]
        with open(self.phase3.current_log_path(), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(f"session_t0_iso={t0_iso}", text)

    def test_second_session_does_not_inherit_the_first_ones_file(self):
        """The observed 600_20260727_134317 failure: tracking is toggled between
        animals, so Phase 3 re-arms between sessions."""
        self._open_gate()
        self._run_a_trial()
        dir_a = self._start_at(0)
        self._run_a_trial()
        self.session._resolve_paths(reschedule=False)
        self.session._stop_session()
        self._settle()

        # Gate closes and reopens (the operator restarts tracking for the next
        # rat), with the untick and re-tick a new session needs (ADR-0285).
        self.phase3._enable_var.set(False)
        self.camera.tracking = False
        self._run_a_trial()
        self.camera.tracking = True
        self.phase3._enable_var.set(True)
        self._run_a_trial()
        self.assertIsNone(
            self.phase3.current_log_path(),
            "a re-arm after Stop keeps the plan in memory (no orphan, no write "
            "into the closed session's folder; Increment 4b)")

        dir_b = self._start_at(1)
        self._run_a_trial()
        self.session._resolve_paths(reschedule=False)

        self.assertNotEqual(dir_a, dir_b)
        expected_b = os.path.join(dir_b, "task",
                                  f"phase3_{os.path.basename(dir_b)}.csv")
        self.assertEqual(self.session._manifest.streams["phase3_task"],
                         f"task/{os.path.basename(expected_b)}")
        self.assertEqual(self._task_files(dir_b),
                         self._expected_task_files(os.path.basename(expected_b)))
        # Session A's folder keeps exactly its own files, untouched by session B.
        self.assertEqual(self._task_files(dir_a),
                         self._expected_task_files(
                             f"phase3_{os.path.basename(dir_a)}.csv"))

    def test_mid_session_reopen_resumes_and_preserves_data(self):
        """FW-0026 / ADR-0120: a mid-session tracking flicker (gate closes then
        reopens) must RESUME the same run - keep the same file, the recorded
        trials, and the trial index - not re-arm and overwrite the file with a
        blank plan at trial 1."""
        self._open_gate()
        self._run_a_trial()                        # arms this session
        self._start_session()                      # rebinds the file into task/
        self.session._resolve_paths(reschedule=False)

        # Hold the live log OBJECT: a RESUME keeps it; a re-arm (the bug) replaces
        # it with a fresh Phase3Log and rewrites the file as a blank plan.
        log_before = self.phase3._log
        path_before = self.phase3.current_log_path()
        rows_before = len(self.phase3.published_state().rows)
        index_before = self.phase3.published_state().current_index

        # The gate flickers: the operator toggles tracking off then on again.
        self.camera.tracking = False
        self._run_a_trial()                        # gate closes (disarm, table kept)
        self.camera.tracking = True
        self._run_a_trial()                        # gate reopens -> RESUME

        # Same log object + file + table + index: the run was resumed, not re-armed.
        self.assertIs(self.phase3._log, log_before)
        self.assertEqual(self.phase3.current_log_path(), path_before)
        state1 = self.phase3.published_state()
        self.assertEqual(len(state1.rows), rows_before)
        self.assertEqual(state1.current_index, index_before)
        # The reopen was surfaced to the operator as a resume, not a restart.
        self.assertGreaterEqual(self.phase3._reopen_resumes, 1)

    # ------------------------------ operator re-arm (docs/decisions/0210)
    def _operator_rearm(self, between=None):
        """Untick Arm (gate closes), optionally edit settings, re-tick Arm."""
        self.phase3._enable_var.set(False)
        self._run_a_trial()                        # falling edge
        if between is not None:
            between()
        self.phase3._enable_var.set(True)
        self._run_a_trial()                        # rising edge

    def test_operator_rearm_when_not_recording_starts_fresh(self):
        """The reported bug: untick Arm, new seed + return cue off, re-tick - with
        no recording this must build a NEW run from the new seed, and the ribbon
        must stop showing return cues."""
        self._use_tab()
        self.phase3._return_var.set(True)
        self.phase3._current_seed = lambda: 111
        self._open_gate()
        self._run_a_trial()
        log_before = self.phase3._log
        self.assertTrue(self.phase3.published_state().return_enabled)

        def _edit():
            self.phase3._current_seed = lambda: 222
            self.phase3._return_var.set(False)
        self._operator_rearm(_edit)

        self.assertIsNot(self.phase3._log, log_before)
        self.assertEqual(self.phase3._active_seed, 222)
        self.assertEqual(self.phase3._reopen_resumes, 0)
        self.assertFalse(self.phase3.published_state().return_enabled)

    def test_tracking_flicker_when_not_recording_still_resumes(self):
        """Only the operator's untick re-arms; a tracking flicker on an unrecorded
        run keeps resuming (ADR-0120 unchanged for flickers)."""
        self._open_gate()
        self._run_a_trial()
        log_before = self.phase3._log
        self.camera.tracking = False
        self._run_a_trial()
        self.camera.tracking = True
        self._run_a_trial()
        self.assertIs(self.phase3._log, log_before)
        self.assertEqual(self.phase3._reopen_resumes, 1)

    def test_operator_rearm_while_recording_resumes_and_warns(self):
        """During a recording an untick/retick still resumes (protects the file),
        but a seed edit made while disarmed is flagged as NOT applied - in the
        status line and the auto:resume note."""
        events = []
        self.phase3._on_intervention = events.append
        self.phase3._current_seed = lambda: 111
        self._open_gate()
        self._run_a_trial()
        self._start_session()
        log_before = self.phase3._log

        self._operator_rearm(lambda: setattr(self.phase3, "_current_seed",
                                             lambda: 222))

        self.assertIs(self.phase3._log, log_before)
        self.assertEqual(self.phase3._active_seed, 111)
        self.assertTrue(self.phase3._unapplied_settings)
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("NOT applied", self.phase3._status_text)
        resumes = [e for e in events if "resumed" in e["text"]]
        self.assertTrue(resumes and "NOT applied" in resumes[-1]["text"])

        # Restart applies the edit and clears the warning.
        self.phase3._process_act_item(("cmd", "restart"), self.phase3._act_snapshot)
        self.assertEqual(self.phase3._active_seed, 222)
        self.assertFalse(self.phase3._unapplied_settings)

    def test_operator_rearm_while_recording_without_edits_does_not_warn(self):
        self._open_gate()
        self._run_a_trial()
        self._start_session()
        self._operator_rearm()
        self.assertFalse(self.phase3._unapplied_settings)

    def test_return_cue_is_fixed_for_the_run(self):
        """docs/decisions/0279 (owner; the box applied live before): the
        Return-cue box is greyed while armed and the published flag the
        ribbon uses keeps the value the run was armed with."""
        self._use_tab()
        self.phase3._return_var.set(True)
        self._open_gate()
        self._run_a_trial()
        self.assertTrue(self.phase3.published_state().return_enabled)
        self.phase3._sync_settings_locks()
        box = next(w for w in self.phase3._tab_widgets
                   if str(w.cget("variable")) == str(self.phase3._return_var))
        self.assertIn("disabled", box.state())
        self.phase3._return_var.set(False)
        self._run_a_trial()
        self.assertTrue(self.phase3.published_state().return_enabled)

    def test_disk_write_failure_is_surfaced_and_clears_on_recovery(self):
        """ADR-0121: a failed atomic write of the trial CSV is no longer swallowed
        - it is recorded per-file and surfaced loudly in the status line, then
        cleared once a later write succeeds."""
        import unittest.mock as mock

        self._open_gate()
        self._run_a_trial()
        self._start_session()                      # binds the task/ log path
        self.phase3._write_log()                   # a normal write succeeded
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertNotIn("DISK WRITE FAILED", self.phase3._status_text)

        # The disk write fails: the failure is recorded, not swallowed.
        with mock.patch("builtins.open", side_effect=OSError("disk full")):
            self.phase3._write_log()
        self.assertIn("task", self.phase3._write_errors)
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("DISK WRITE FAILED", self.phase3._status_text)

        # A later successful write clears the warning.
        self.phase3._write_log()
        self.assertNotIn("task", self.phase3._write_errors)
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertNotIn("DISK WRITE FAILED", self.phase3._status_text)

    def test_disk_write_failure_goes_to_the_badge_and_one_note(self):
        """docs/decisions/0269: a failed write of the trial CSV or the excursion
        log also raises the red badge as a write failure, so the Session panel
        adds one auto:write_failed note per file while recording. The status
        line is unchanged."""
        import unittest.mock as mock

        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._open_gate()
        self._run_a_trial()
        self._start_session()
        name = os.path.basename(self.phase3._log_path)
        with mock.patch("builtins.open", side_effect=OSError("disk full")):
            self.phase3._write_log()
            self.phase3._write_log()
            self.phase3._write_excursion_log()
        err = runtime_errors.get("phase3_trial_file")
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)
        self.assertEqual(err.count, 2)
        self.assertEqual(err.last_text, f"{name}: OSError: disk full")
        self.assertEqual(runtime_errors.get("phase3_excursion_file").kind,
                         runtime_errors.KIND_WRITE)
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertTrue(self.phase3._status_text.startswith(
            "!! DISK WRITE FAILED: "))
        self.session._note_new_rig_errors()
        self.session._note_new_rig_errors()
        notes = [e for e in self.session._notelog.entries()
                 if e.tag == AUTO_WRITE_FAILED]
        self.assertEqual([n.text.split(":")[0] for n in notes],
                         ["phase3_trial_file", "phase3_excursion_file"])

    def test_trial_csv_is_fsynced_before_rename(self):
        """docs/decisions/0174 (L4): the trial CSV is flushed AND fsync'd to the
        physical disk BEFORE os.replace, so "crash-safe" means the bytes are
        durable, not merely un-torn in the OS write cache. We assert the fsync
        happens while the temp file still exists (i.e. before the rename)."""
        import unittest.mock as mock

        self._open_gate()
        self._run_a_trial()
        self._start_session()                      # binds the task/ log path

        order = []
        real_fsync, real_replace = os.fsync, os.replace

        def _rec_fsync(fd):
            order.append("fsync")
            return real_fsync(fd)

        def _rec_replace(src, dst):
            order.append("replace")
            return real_replace(src, dst)

        with mock.patch("os.fsync", _rec_fsync), \
                mock.patch("os.replace", _rec_replace):
            self.phase3._write_log()

        self.assertIn("fsync", order, "trial CSV must be fsync'd")
        self.assertLess(order.index("fsync"), order.index("replace"),
                        "fsync must precede the atomic rename")

    def test_filtered_serial_stamps_line_at_receipt_not_write_time(self):
        """docs/decisions/0175 (S3): the per-session serial capture stamps each
        line with the reader-thread RECEIPT wall clock passed through from the
        LineInfo (recv_wall), NOT datetime.now() at the moment the Tk callback
        got round to writing. We feed a fixed receipt epoch and confirm the row
        carries exactly that instant."""
        from datetime import datetime

        self._open_gate()                          # arm Phase 3 so Start proceeds
        self._start_session()                      # opens serial/ + the handle
        self.assertIsNotNone(self.session._serial_file)

        recv_wall = 1_600_000_000.5                # a fixed, unmistakable instant
        # Offset-aware receipt stamp (docs/decisions/0182): the host UTC offset is
        # attached so the instant is unambiguous off-rig.
        expected = datetime.fromtimestamp(recv_wall).astimezone().isoformat(
            timespec="milliseconds")
        self.session._write_serial("123,S,0,1", recv_wall=recv_wall)

        with open(self.session._serial_path, encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().splitlines()
                    if ln and not ln.startswith("#")]
        self.assertEqual(rows[-1], f"{expected},123,S,0,1")

    def test_filtered_serial_falls_back_to_now_without_a_receipt_stamp(self):
        """A line that carried no receipt stamp (recv_wall=None) still gets a
        wall-clock stamp - the pre-0175 datetime.now() path - so the column is
        never blank."""
        self._open_gate()                          # arm Phase 3 so Start proceeds
        self._start_session()
        self.session._write_serial("456,L,0,1")    # no recv_wall

        with open(self.session._serial_path, encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().splitlines()
                    if ln and not ln.startswith("#")]
        # <iso>,456,L,0,1 - a non-empty ISO stamp precedes the firmware line.
        stamp, _, rest = rows[-1].partition(",")
        self.assertEqual(rest, "456,L,0,1")
        self.assertTrue(stamp and "T" in stamp, f"expected an ISO stamp, got {stamp!r}")

    def test_session_write_failure_is_surfaced_and_session_still_closes(self):
        """docs/decisions/0174 (L3): a failed session-bundle write (here the
        end-of-session summary) is recorded per-slot, warned about loudly in the
        status line, and left as an in-memory auto:write_failed timeline note -
        yet Stop still closes the session cleanly (the data lives in memory)."""
        import unittest.mock as mock

        self._open_gate()
        self._run_a_trial()
        self._start_session()                      # binds manifest + session dir
        self.assertNotIn("DISK WRITE FAILED", self.session._status_var.get())

        # The bundle disk write fails: recorded, not swallowed, and noted.
        self.session._atomic_write = mock.Mock(side_effect=OSError("disk full"))
        self.session._write_session_summary()
        self.assertIn("summary", self.session._write_errors)
        self.assertTrue(
            any(e.tag == AUTO_WRITE_FAILED and e.is_auto()
                for e in self.session._notelog.entries()),
            "expected an in-memory auto:write_failed note")

        # Stop still closes the session, and repeats the warning by name.
        self.session._stop_session()
        self.assertFalse(self.session._active)
        status = self.session._status_var.get()
        self.assertIn("DISK WRITE FAILED", status)
        self.assertIn("session_summary", status)

    # ------------------------------ background errors (ADR-0255)
    def _notes_tagged(self, tag):
        return [e for e in self.session._notelog.entries() if e.tag == tag]

    def _quiet(self):
        import io
        import unittest.mock as mock
        p = mock.patch("sys.stderr", io.StringIO())
        p.start()
        self.addCleanup(p.stop)

    def test_txdrop_rise_during_a_session_is_badged_and_noted_once(self):
        self._quiet()
        self._arm()
        self.session.apply(protocol.classify("500,TXDROP,1"))
        self.session.apply(protocol.classify("1000,TXDROP,3"))   # baseline
        self.assertIsNone(runtime_errors.get("firmware_txdrop"))  # no session
        self._start_session()
        # Lost between Start and the broker's first quiet-port probe: counted.
        self.session.apply(protocol.classify("3000,TXDROP,5"))
        err = runtime_errors.get("firmware_txdrop")
        self.assertEqual(err.count, 1)
        self.assertIn("2 more serial lines", err.last_text)
        self.assertIn("(2 since Start)", err.last_text)
        self.session._note_new_rig_errors()
        self.session.apply(protocol.classify("4000,TXDROP,9"))
        self.session._note_new_rig_errors()
        self.assertEqual(runtime_errors.get("firmware_txdrop").count, 2)
        notes = self._notes_tagged(AUTO_RIG_ERROR)
        self.assertEqual(len(notes), 1)
        self.assertIn("firmware_txdrop", notes[0].text)

    def test_dlc_head_write_failure_in_a_session_is_a_write_failed_note(self):
        self._quiet()
        self._arm()
        self._start_session()
        runtime_errors.report("dlc_head_file", OSError("disk full"),
                              kind=runtime_errors.KIND_WRITE)
        self.session._note_new_rig_errors()
        notes = self._notes_tagged(AUTO_WRITE_FAILED)
        self.assertEqual(len(notes), 1)
        self.assertIn("dlc_head_file: OSError: disk full", notes[0].text)
        self.assertEqual(self._notes_tagged(AUTO_RIG_ERROR), [])

    def test_start_clears_one_off_errors_but_keeps_parts_still_broken(self):
        self._quiet()
        runtime_errors.report("tracker", "one bad frame")
        runtime_errors.report("dlc_helper", "helper stopped", ongoing=True)
        self._arm()
        self._start_session()
        self.assertIsNone(runtime_errors.get("tracker"))
        self.assertIsNotNone(runtime_errors.get("dlc_helper"))
        self.session._note_new_rig_errors()
        notes = self._notes_tagged(AUTO_RIG_ERROR)
        self.assertEqual([n.text for n in notes], ["dlc_helper: helper stopped"])

    def test_no_note_outside_a_session(self):
        self._quiet()
        runtime_errors.report("tracker", "idle error")
        self.session._note_new_rig_errors()
        self.assertEqual(self._notes_tagged(AUTO_RIG_ERROR), [])

    def test_summary_build_crash_is_reported_not_swallowed(self):
        import unittest.mock as mock
        self._quiet()
        self._arm()
        self._start_session()
        with mock.patch("tmaze.ui.session_controller.session_summary.build_summary",
                        side_effect=KeyError("cued")):
            self.session._stop_session()
        err = runtime_errors.get("session_summary")
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)
        self.assertIn("KeyError", err.last_text)
        self.assertIn("DISK WRITE FAILED", self.session._status_var.get())
        # The note landed in this session's notes file before the log was reset.
        notes_dir = os.path.join(self.session._session_dir, "summary")
        text = "".join(open(os.path.join(notes_dir, f), encoding="utf-8").read()
                       for f in os.listdir(notes_dir) if f.startswith("notes_"))
        self.assertIn("auto:write_failed", text)
        self.assertIn("session_summary", text)

    def test_summary_disk_write_failure_is_badged_with_one_note(self):
        import unittest.mock as mock
        self._quiet()
        self._arm()
        self._start_session()
        real = self.session._atomic_write

        def failing(path, data):
            if "session_summary_" in os.path.basename(path):
                raise OSError("disk full")
            return real(path, data)

        with mock.patch.object(self.session, "_atomic_write", side_effect=failing):
            self.session._write_session_summary()
        err = runtime_errors.get("session_summary")
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)
        self.assertEqual(err.last_text, "summary not saved: OSError: disk full")
        self.assertIn("summary", self.session._write_errors)   # status warning
        self.session._note_new_rig_errors()
        notes = self._notes_tagged(AUTO_WRITE_FAILED)
        self.assertEqual(len(notes), 1, [n.text for n in notes])
        self.assertIn("summary write failed", notes[0].text)

    # ---------------------------------------------- auto-extend (ADR-0150)
    def _feed(self, state):
        """Publish the gate snapshot then fold one synthetic frame, exactly as the
        Tk poll + actuation loop do."""
        self.phase3._publish_snapshot()
        self.phase3._process_act_item(("frame", _Bundle(state)),
                                      self.phase3._act_snapshot)

    def _run_full_trial(self, side):
        """Drive one COMPLETE trial through the real vision->task path: hub departure
        up the stem (trial start + choice cue), a choice-arm entry (scored on the
        shared choice-commit edge), and the return lap closing at the hub (advances
        the trial). ``side`` is "left"/"right"."""
        choice_zone = LEFT_CHOICE if side == "left" else RIGHT_CHOICE
        frames = (
            # Home at the well: re-arms the per-trip latches (excursion + stem).
            RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0),
            # Depart the hub UP the stem: trial-start edge + the CHOICE cue window.
            RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                     exited=HUB, valid=True, confidence=1.0),
            # Enter the choice arm: the once-per-trip choice-commit edge -> scored.
            RatState(zone=choice_zone, entered=choice_zone, valid=True,
                     confidence=1.0),
            # Close the lap back at the hub: advances the trial index.
            RatState(zone=HUB, substate=IN_WELL, entered=HUB, exited=choice_zone,
                     loop_completed=True, loop_side=side, valid=True,
                     confidence=1.0),
        )
        for state in frames:
            self._feed(state)

    def test_plan_auto_extends_when_rat_outpaces_it(self):
        """ADR-0150: a rat that runs past the planned trial count keeps going - the
        plan auto-extends one balanced block ahead, trials past the original count
        are still scored, and NO identity-less (full-blast) cue is ever sent."""
        # A deliberately tiny plan so a handful of trials overruns it.
        self.phase3._current_trial_config = lambda: TrialConfig(
            max_trials=2, block_size=2, max_same_run=0)
        sends = []

        def _record_send(cmd):                 # send -> bool (docs/decisions/0173)
            sends.append(cmd)
            return True
        self.phase3._send = _record_send

        self._open_gate()
        for _ in range(4):                     # 4 > the 2 planned trials
            self._run_full_trial("left")

        # The plan grew past the initial max_trials (append-only extension).
        self.assertGreater(len(self.phase3._seq), 2)
        self.assertGreater(len(self.phase3.published_state().rows), 2)
        # Every one of the four trials was scored - none stranded in a "complete"
        # dead state past the original boundary.
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 4)

        # Cues fired with a real identity (hz + gain) throughout, and never as a
        # bare "CUE_ON,CHOICE"/"CUE_ON,RETURN" (the firmware full-volume low-tone
        # fallback the guard prevents).
        self.assertTrue(any(s.startswith("CUE_ON,CHOICE,") for s in sends),
                        "expected at least one identity-carrying choice cue")
        self.assertNotIn("CUE_ON,CHOICE", sends)
        self.assertNotIn("CUE_ON,RETURN", sends)

    # ---------------------------------------------- session cap (ADR-0190)
    def _cap(self, **kw):
        """Pin the session cap the controller resolves (bypassing phase3.json)."""
        cfg = SessionCapConfig(**kw)
        self.phase3._current_session_cap = lambda: cfg
        return cfg

    def _record_sends(self):
        sends = []

        def _send(cmd):                        # send -> bool (docs/decisions/0173)
            sends.append(cmd)
            return True
        self.phase3._send = _send
        return sends

    def test_am_noise_session_blocks_on_old_firmware_then_sends_am_cues(self):
        """docs/decisions/0222: an AM-noise run keeps the gate closed until the
        board reports protocol 11+, the choice is greyed while armed, and once
        armed the cue goes out as CUE_ON,<kind>,<rate>,<gain>,AM with HIGH = fast."""
        sends = self._record_sends()
        self.phase3._config["cue"]["stimulus"] = "am_noise"
        self._open_gate()
        self.assertFalse(self.phase3._gate_open())          # protocol unknown
        self.assertIn("reflash", self.phase3._gate_reason())
        self.phase3.apply(protocol.classify("0,PROTO,10"))
        self.assertFalse(self.phase3._gate_open())          # too old
        self.phase3.apply(protocol.classify("0,PROTO,11"))
        self.assertTrue(self.phase3._gate_open())
        self.phase3._sync_stimulus_lock()
        self.assertEqual(str(self.phase3._stimulus_radios[0].cget("state")), "disabled")

        self._run_full_trial("left")
        choice = [s for s in sends if s.startswith("CUE_ON,CHOICE,")]
        self.assertTrue(choice, "expected a choice cue")
        label = self.phase3._seq.choice_cue(0)
        rate = "32" if label == "HIGH" else "2"
        self.assertRegex(choice[0], rf"^CUE_ON,CHOICE,{rate},\d+,AM$")
        self.assertTrue(self.phase3.published_state().stimulus.is_am)

    def test_trial_cap_stops_cueing_and_scoring_and_is_recorded(self):
        """docs/decisions/0190: after ``max_trials`` SCORED trials since Session
        Start the task cues and scores nothing more (a soft stop), the auto-note
        fires once, the banner says CAP REACHED, and the cap is stamped into the
        trial-CSV header, the manifest provenance and the summary."""
        # Set the loaded limit so the settings rows and the manifest both
        # record two trials. Mocking only the cap left 120 in the rows.
        self.phase3._config["session_cap"].update(enabled=True, max_trials=2, max_minutes=45.0)
        events = []
        self.phase3._on_intervention = events.append
        sends = self._record_sends()

        self._arm()
        self._start_session()
        for _ in range(4):                     # 4 attempts > the 2-trial cap
            self._run_full_trial("left")

        # Exactly two trials scored; the third and fourth trips were silent.
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 2)
        self.assertEqual(sum(1 for s in sends if s.startswith("CUE_ON,CHOICE")), 2)
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["reason"], "trials")
        self.assertEqual(hit["completed"], 2)
        # One auto-note, carrying the cap detail.
        caps = [e for e in events if e["tag"] == AUTO_CAP_REACHED]
        self.assertEqual(len(caps), 1)
        self.assertIn("2 normal trials", caps[0]["text"])
        self.assertEqual(caps[0]["cap"]["reason"], "trials")
        # The banner is unmistakable.
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("CAP REACHED", self.phase3._status_text)
        # Provenance: header line, manifest, summary block.
        self.assertIn("session_cap_trials=2", self.phase3._log.render_csv())
        self.assertEqual(self.session._manifest.provenance.get("session_cap"),
                         {"enabled": True, "max_trials": 2, "max_minutes": 45.0})
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual(summary["session_cap"]["max_trials"], 2)
        self.assertEqual(summary["session_cap"]["reached"]["reason"], "trials")
        self.assertEqual(summary["task_params"]["session_cap"]["enabled"], True)
        self.assertEqual(summary["task_params"]["session_cap"]["max_trials"], 2)

    def test_time_cap_lets_the_in_flight_trial_finish(self):
        """docs/decisions/0190: the clock cap is only evaluated at a trial
        boundary, so a trial the rat is already running when time runs out is
        scored + rewarded as usual; the NEXT trip is the silent one."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        elapsed = [0.0]
        self.phase3._session_elapsed_s = lambda snap: elapsed[0]
        sends = self._record_sends()

        self._arm()
        self._start_session()
        # Start a trial with time in hand: home, up the stem (cue), into the arm
        # (scored, awaiting the return lap)...
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                            exited=HUB, valid=True, confidence=1.0))
        self._feed(RatState(zone=LEFT_CHOICE, entered=LEFT_CHOICE, valid=True,
                            confidence=1.0))
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)
        self.assertIsNone(self.phase3.cap_reached())      # mid-trial: not yet
        # ...then the clock runs out while the rat is still out.
        elapsed[0] = 45.0 * 60.0 + 1.0
        self._feed(RatState(zone=HUB, substate=IN_WELL, entered=HUB, exited=LEFT_CHOICE,
                            loop_completed=True, loop_side="left", valid=True,
                            confidence=1.0))
        # The in-flight trial advanced normally, and the cap fired at that boundary.
        self.assertEqual(self.phase3._task.index, 1)
        hit = self.phase3.cap_reached()
        self.assertEqual(hit["reason"], "time")
        self.assertEqual(hit["completed"], 1)
        # A further trip is silent and unscored.
        n_cues = sum(1 for s in sends if s.startswith("CUE_ON,CHOICE"))
        self._run_full_trial("right")
        self.assertEqual(sum(1 for s in sends if s.startswith("CUE_ON,CHOICE")), n_cues)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)

    def test_cap_counts_from_session_start_and_needs_a_session(self):
        """Trials run while armed but BEFORE Start don't count toward the cap,
        and with no session at all (no Start anchor) the task is uncapped."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._open_gate()
        for _ in range(3):                     # unrecorded: no cap
            self._run_full_trial("left")
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 3)
        self.assertIsNone(self.phase3.cap_reached())

        self._start_session()                  # the count restarts here
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 5)

    def test_cap_banner_clears_on_stop_but_mute_persists(self):
        """Once the cap fires, the Rig-view banner (the PUBLISHED ``cap_reached``)
        must clear at Stop. Keep the cap result without re-cueing the rat
        (docs/decisions/0192, ADR-0287).
        Asserted with NO forced republish: the task is frozen after the cap, so
        Stop itself must drop the published field (a manual _publish_state would
        mask that)."""
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        sends = self._record_sends()
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        self.assertIsNotNone(self.phase3.published_state().cap_reached)

        self.session._stop_session()
        self._settle()
        self.assertIsNotNone(self.phase3.cap_reached())               # mute persists
        self.assertIsNone(self.phase3.published_state().cap_reached)  # banner clears

        n_cues = sum(1 for s in sends if s.startswith("CUE_ON,CHOICE"))
        self._run_full_trial("left")           # still silent after Stop
        self.assertEqual(sum(1 for s in sends if s.startswith("CUE_ON,CHOICE")), n_cues)
        self.assertIsNotNone(self.phase3.cap_reached())

    def test_start_after_stop_is_refused_until_a_re_arm_gives_a_fresh_budget(self):
        """Stop unticks Arm; a new recording gets a fresh limit (ADR-0287)."""
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._arm()
        dir_a = self._start_at(0)
        self._run_full_trial("left")
        self._run_full_trial("left")           # 2 scored, under the 3-trial cap
        old_log = self.phase3._log
        self.session._stop_session()           # Stop A (codec fix)...
        self._settle()
        before = sorted(os.listdir(self.recordings))
        self.session._start_session()          # ...Start B without a re-arm
        self._settle()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        self.assertIn("arm Phase 3 first", self.session._status_var.get())
        self.assertEqual(len(self._played_rows(dir_a)), 2)

        self._rearm()
        self._hub()                            # the fresh run begins
        self.assertIsNot(self.phase3._log, old_log)
        self._start_at(1)
        self.assertTrue(self.session.is_active())
        self._run_full_trial("left")
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())   # 2 of a fresh 3
        self._run_full_trial("left")
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 3)

    def test_the_second_bundle_holds_only_its_own_trials(self):
        """docs/decisions/0285: after the re-arm the new bundle's trial file
        starts at its own first trial; the earlier session's are not in it."""
        self._arm()
        dir_a = self._start_at(0)
        self._run_full_trial("left")
        self._run_full_trial("left")
        self.session._stop_session()
        self._settle()
        self._rearm()
        self._hub()
        dir_b = self._start_at(1)
        self._run_full_trial("left")
        self.session._stop_session()
        self._settle()
        self.assertEqual(len(self._played_rows(dir_a)), 2)
        self.assertEqual(len(self._played_rows(dir_b)), 1)

    def _summary_of(self, session_dir):
        sid = os.path.basename(session_dir)
        with open(os.path.join(session_dir, "summary",
                               f"session_summary_{sid}.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_the_second_bundle_counts_only_its_own_excursions_and_water(self):
        """docs/decisions/0285 decision 3: the excursion file, the summary's
        water and the water target of the second bundle leave out the first
        session's."""
        from tmaze.core.phase3.excursion_log import parse_csv
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70}])
        self._arm()
        dir_a = self._start_at(0)
        self._run_correct_trial()
        self._run_correct_trial()
        self.session._stop_session()
        self._settle()
        self._rearm()
        self._hub()
        dir_b = self._start_at(1)
        self._run_correct_trial()
        excursions_b = parse_csv(self._excursion_text())
        self.session._stop_session()
        self._settle()
        self.assertEqual([r.linked_trial for r in excursions_b], [1])
        water_a = self._summary_of(dir_a)["estimated_water"]
        summary_b = self._summary_of(dir_b)
        water_b = summary_b["estimated_water"]
        self.assertGreaterEqual(water_a["pulses"], 2)
        self.assertNotIn("earlier_runs", water_b)
        self.assertEqual(water_b["pulses"], water_a["pulses"] // 2)
        self.assertAlmostEqual(water_b["ul"], water_a["ul"] / 2, places=1)
        self.assertAlmostEqual(summary_b["water_target"]["earned_ml"],
                               water_b["ul"] / 1000.0, places=2)

    def _played_rows(self, session_dir):
        sid = os.path.basename(session_dir)
        path = os.path.join(session_dir, "task", f"phase3_{sid}.csv")
        with open(path, encoding="utf-8") as fh:
            rows = [ln for ln in fh if not ln.startswith("#")]
        header = rows[0].rstrip("\n").split(",")
        out_col = header.index("outcome")
        return [r for r in rows[1:]
                if r.rstrip("\n").split(",")[out_col].strip()]

    def test_arm_immediately_after_stop_still_requires_a_fresh_frame(self):
        self._arm()
        self._start_at(0)
        self.session._stop_session()
        self.assertFalse(self.phase3.is_armed())
        self.phase3._enable_var.set(True)
        self.assertTrue(self.phase3.rearm_pending())
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self._hub()
        self.assertFalse(self.phase3.rearm_pending())
        self._start_at(1)
        self.assertTrue(self.session.is_active())

    def test_a_tracking_toggle_after_stop_does_not_lift_the_refusal(self):
        """Tracking alone must not reopen the stopped run."""
        self._arm()
        dir_a = self._start_session()
        self.session._stop_session()
        self._settle()
        stopped = self._tree(dir_a)
        self.camera.tracking = False
        self._hub()
        self.camera.tracking = True
        self._hub()
        self._run_full_trial("left")
        self.session._start_session()
        self._settle()
        self.assertFalse(self.session.is_active())
        self.assertIn("arm Phase 3 first", self.session._status_var.get())
        self.assertEqual(self._tree(dir_a), stopped)

    @staticmethod
    def _tree(folder):
        """Every file under ``folder`` with its size and contents."""
        out = {}
        for base, _dirs, files in os.walk(folder):
            for name in files:
                path = os.path.join(base, name)
                with open(path, "rb") as fh:
                    out[os.path.relpath(path, folder)] = fh.read()
        return out

    # ------------------------- new trial order after Stop (docs/decisions/0285)
    def _stop_and_settle(self):
        self.session._stop_session()
        self._settle()

    def test_a_re_arm_after_stop_draws_a_new_seed(self):
        """Owner 2026-12-14: the same rat re-armed after a Stop gets a new
        trial order; the seed is redrawn at the untick, and the new run takes
        it."""
        self._arm()
        self._start_at(0)
        seed_a = self.phase3._current_seed()
        self._stop_and_settle()
        seed_b = self.phase3._seed_box()
        self.assertNotEqual(seed_b, seed_a)
        self._rearm()
        self._hub()
        self.assertEqual(self.phase3._seed_box(), seed_b)
        self.assertEqual(self.phase3._current_seed(), self.phase3._seed_box())
        self._start_at(1)
        self.assertIn(f"seed={self.phase3._seed_box()}",
                      self.phase3._log.render_csv())

    def test_a_seed_typed_after_the_untick_is_kept(self):
        self._arm()
        self._start_session()
        self._stop_and_settle()
        self.phase3._enable_var.set(False)
        self.phase3._seed_var.set("12345")
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertEqual(self.phase3._current_seed(), 12345)

    def test_a_stop_with_arm_already_unticked_redraws_at_stop(self):
        self._arm()
        self._start_session()
        seed_a = self.phase3._current_seed()
        self.phase3._enable_var.set(False)     # paused inside the recording
        self.assertEqual(self.phase3._seed_box(), seed_a)
        self._stop_and_settle()
        self.assertNotEqual(self.phase3._seed_box(), seed_a)

    def test_a_seed_pinned_in_phase3_json_is_kept(self):
        """A pinned seed means "same start every session"; it is not
        redrawn."""
        self.phase3._config["sequence"]["seed"] = 777
        self.phase3._seed_var.set("777")
        self._arm()
        self._start_session()
        self._stop_and_settle()
        self._rearm()
        self._hub()
        self.assertEqual(self.phase3._current_seed(), 777)

    # --------------------------------- Bench / Test Run (docs/decisions/0285)
    def _bench_on(self):
        bench_dir = os.path.join(self.recordings, "bench_tests_test")
        self.session._bench_root = lambda: bench_dir
        self.session._bench_var.set(True)

    def test_a_bench_run_is_left_out_of_the_note_but_needs_a_re_arm(self):
        """Owner 2026-12-14: a Bench / Test Run is not named in the
        earlier-session note, and its Stop needs a re-arm like any other."""
        self._bench_on()
        self._arm()
        self._start_session()
        self.assertTrue(self.session._session_bench)
        self._run_full_trial("left")
        self._stop_and_settle()
        self.session._bench_var.set(False)
        self.session._start_session()
        self._settle()
        self.assertFalse(self.session.is_active())
        self.assertIn("arm Phase 3 first", self.session._status_var.get())
        self._rearm()
        self._hub()
        self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertFalse(self.session._session_bench)
        self.assertEqual(self._notes_tagged(AUTO_EARLIER_SESSION), [])

    # ------------------------------------ Stop finishes (docs/decisions/0255)
    def test_stop_finishes_when_the_summary_water_cannot_be_read(self):
        """Remembering the session for the note is best-effort: a summary
        whose water raises must not leave Stop half-done."""
        import unittest.mock as mock
        from tmaze.core.session import session_summary

        class _Broken:
            cued = None

            @property
            def estimated_water(self):
                raise RuntimeError("broken water")

        self._arm()
        dir_a = self._start_session()
        with mock.patch.object(session_summary, "build_summary",
                               return_value=_Broken()):
            self.session._stop_session()
        self._settle()
        self.assertFalse(self.session.is_active())
        self.assertFalse(self.phase3._session_id)    # context released
        self.assertEqual(
            [s.session_id for s in self.session._earlier_sessions],
            [os.path.basename(dir_a)])
        self.assertIsNone(self.session._earlier_sessions[0].water_ul)

    def test_a_fresh_rearm_re_anchors_the_cap_budget(self):
        """A new run after Stop gets a fresh cap anchor and budget."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self._start_at(0)
        self._run_full_trial("left")
        self.assertTrue(self.phase3._cap_anchored)

        self.session._stop_session()
        self._settle()
        self.phase3.disarm()                   # end the run for this animal
        self._settle()                         # cleared on the actuation thread
        self.assertFalse(self.phase3._cap_anchored)
        self.assertIsNone(self.phase3._cap_t0)

        self._arm()                            # re-arm for the next run
        self._start_at(1)                      # anchors a FRESH budget (base re-taken)
        self.assertTrue(self.phase3._cap_anchored)
        self.assertIsNone(self.phase3.cap_reached())

    # --------------- cap orderings: re-arm, Start, Restart (docs/decisions/0262)
    def _age_cap_anchor(self, seconds):
        """Move the cap clock's start ``seconds`` into the past, as if the
        session had been Started that long ago."""
        t0 = dict(self.phase3._cap_t0)
        t0["mono"] = float(t0["mono"]) - seconds
        self.phase3._cap_t0 = t0

    def _cap_notes(self, events):
        return [e for e in events if e["tag"] == AUTO_CAP_REACHED]

    def _n_choice_cues(self, sends):
        return sum(1 for s in sends if s.startswith("CUE_ON,CHOICE"))

    def test_re_armed_next_rat_does_not_inherit_the_previous_clock(self):
        """The 42 false 'session cap reached: 0 normal trials' notes: after the
        operator unticks and re-ticks Arm for the next rat, the first frame must
        not judge the limit against the previous rat's Start."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        events = []
        self.phase3._on_intervention = events.append
        sends = self._record_sends()
        self._first_session_then_next_rat()
        self._age_cap_anchor(46 * 60)          # rat 600 started 46 min ago
        self.phase3._enable_var.set(False)     # operator untick
        self._hub()
        self._arm()                            # operator re-tick for 601
        self.assertEqual(self._cap_notes(events), [])
        self.assertIsNone(self.phase3.cap_reached())
        self._start_session()
        self.assertTrue(self.session.is_active())
        self._run_full_trial("left")
        self.assertEqual(self._n_choice_cues(sends), 1)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)
        self.assertEqual(self._cap_notes(events), [])

    def test_next_rat_without_a_re_arm_leaves_the_cap_alone(self):
        """WP-2C refuses the Start; rat 600's cap clock must be untouched."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._first_session_then_next_rat()
        t0, base = self.phase3._cap_t0, self.phase3._cap_base_done
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertTrue(self.phase3._cap_anchored)
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertEqual(self.phase3._cap_base_done, base)

    def test_start_before_tracking_on_still_caps_the_first_run(self):
        """Arm ticked and Start pressed before tracking is on: the run that
        begins when tracking comes on must still have its limit."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self.phase3._mode = "FREEROAM"
        self.camera.tracking = False
        self.phase3._enable_var.set(True)
        self._hub()
        self._start_session()
        self.assertTrue(self.session.is_active())
        self.camera.tracking = True
        for _ in range(4):                     # 4 attempts > the 2-trial cap
            self._run_full_trial("left")
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 2)
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 2)

    def _capped_first_session(self):
        """Rat 600 runs one trial into a 1-trial cap, then Stop."""
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        self._two_rats()
        self._arm()
        self._start_at(0)
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        self.session._stop_session()
        self._settle()

    def _assert_fresh_cued_session(self, old_log):
        """Start runs the fresh run: a new trial table, no cap carried over,
        and the next trial is cued."""
        self.assertIsNot(self.phase3._log, old_log)
        self.assertIsNone(self.phase3.cap_reached())
        sends = self._record_sends()
        self._start_at(1)
        self.assertTrue(self.session.is_active())
        self.assertIsNone(self.phase3.cap_reached())
        self._run_full_trial("left")
        self.assertEqual(self._n_choice_cues(sends), 1)

    def test_same_rat_re_armed_with_tracking_off_is_not_muted(self):
        """3a (owner, 2026-12-08): Start refuses until the fresh run begins,
        then runs it."""
        self._capped_first_session()
        old_log = self.phase3._log
        self.camera.tracking = False
        self._hub()
        self.phase3._enable_var.set(False)
        self._hub()
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertTrue(self.phase3.rearm_pending())
        before = sorted(os.listdir(self.recordings))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        self.assertIn("re-arm not applied", self.session._status_var.get())
        self.camera.tracking = True
        self._hub()                            # the fresh run begins
        self.assertFalse(self.phase3.rearm_pending())
        self._assert_fresh_cued_session(old_log)

    def test_untick_and_retick_within_one_poll_is_not_muted(self):
        """An untick and re-tick with no frame between: the actuation thread
        never sees the gate close, but the re-arm still happens."""
        self._capped_first_session()
        old_log = self.phase3._log
        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertFalse(self.phase3.rearm_pending())
        self._assert_fresh_cued_session(old_log)

    def test_quick_untick_and_retick_during_a_recording_resumes(self):
        """ADR-0210 holds for the within-poll case: mid-recording it resumes
        the same run, and Stop afterwards does not re-arm it."""
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        log, t0 = self.phase3._log, self.phase3._cap_t0
        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertIs(self.phase3._log, log)
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertFalse(self.phase3.rearm_pending())
        self.session._stop_session()
        self._settle()
        self._hub()
        self.assertIs(self.phase3._log, log)

    def test_normal_arm_then_start_anchors_as_before(self):
        """Cohort 1's usual order is unchanged: arm, a warm-up trial, Start.
        The budget is anchored at Start's own t0 and the warm-up trial is not
        counted."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self._run_full_trial("left")           # before Start: not counted
        self._start_session()
        self.assertTrue(self.phase3._cap_anchored)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)
        self.assertEqual(self.phase3._cap_base_done, 1)
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)

    def test_a_dropped_rebind_still_caps_the_session(self):
        """The actuation queue drops items when full; a lost rebind must not
        leave the recording without a limit."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        enqueue = self.phase3._enqueue_act
        self.phase3._enqueue_act = (
            lambda item: None if item == ("cmd", "rebind") else enqueue(item))
        self._start_session()
        self.phase3._enqueue_act = enqueue
        self._run_full_trial("left")
        self.assertTrue(self.phase3._cap_anchored)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)

    def test_other_rat_re_armed_with_tracking_off_gets_the_pending_message(self):
        """The operator already re-armed for 601: Start names the pending
        re-arm, not WP-2C's 'armed for 600'."""
        self._first_session_then_next_rat()
        self.camera.tracking = False
        self._hub()
        self.phase3._enable_var.set(False)
        self._hub()
        self.phase3._enable_var.set(True)
        self._hub()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        status = self.session._status_var.get()
        self.assertIn("re-arm not applied", status)
        self.assertNotIn("armed for 600", status)

    def test_restart_outside_a_recording_leaves_the_clock_to_start(self):
        """Not recording, Restart clears the budget and the next Start takes
        it, as before ADR-0262."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self._run_full_trial("left")
        self.phase3.restart_session()
        self._settle()
        self.assertFalse(self.phase3._cap_anchored)
        self.assertIsNone(self.phase3._cap_t0)
        self._start_session()
        self.assertTrue(self.phase3._cap_anchored)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)

    def test_restart_keeping_the_limit_counts_on(self):
        """Owner, 2026-12-09: the operator may keep the current limit at a
        Restart; the clock and the trials so far carry over."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        t0, base = self.phase3._cap_t0, self.phase3._cap_base_done
        self.phase3.restart_session(fresh_cap=False)
        self._settle()
        self.assertEqual(self.phase3._restart_count, 1)        # it did restart
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertEqual(self.phase3._cap_base_done, base)
        self._run_full_trial("left")                           # the 2nd overall
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 2)

    def test_restart_keeping_a_spent_limit_stays_silent(self):
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        self.phase3.restart_session(fresh_cap=False)
        self._settle()
        self.assertIsNotNone(self.phase3.cap_reached())

    def test_restart_asks_about_the_limit_only_while_recording(self):
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self.assertFalse(self.phase3.restart_asks_about_cap())
        self._start_session()
        self.assertTrue(self.phase3.restart_asks_about_cap())
        self._cap(enabled=False)
        self.assertFalse(self.phase3.restart_asks_about_cap())

    def _restart_with_earlier_water(self, fresh_cap):
        """A recording, one trial, 420 uL / 6 pulses more on that run, then a
        Restart; returns the ended run's water."""
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        self.phase3._reward_ul += 420.0
        self.phase3._reward_pulses += 6
        ended = (self.phase3._reward_ul, self.phase3._reward_pulses)
        self.phase3.restart_session(fresh_cap=fresh_cap)
        self._settle()
        return ended

    def _assert_cap_note_counts_the_earlier_water(self, fresh_cap):
        """Owner, 2026-12-09: the cap note's water is the whole recording's,
        whichever limit choice was made at the Restart."""
        from tmaze.core.reward.reward_volume import format_volume
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        events = []
        self.phase3._on_intervention = events.append
        ended_ul, _ = self._restart_with_earlier_water(fresh_cap)
        for _ in range(3):
            self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        total = ended_ul + self.phase3._reward_ul
        note = self._cap_notes(events)[-1]
        self.assertIn(f"earned {format_volume(total)}", note["text"])

    def test_cap_note_after_keep_counting_counts_the_earlier_water(self):
        self._assert_cap_note_counts_the_earlier_water(fresh_cap=False)

    def test_cap_note_after_a_fresh_limit_counts_the_earlier_water(self):
        self._assert_cap_note_counts_the_earlier_water(fresh_cap=True)

    def test_restart_water_is_the_runs_a_restart_ended(self):
        self._cap(enabled=True, max_trials=50, max_minutes=45.0)
        self.assertIsNone(self.phase3.restart_water())
        ended_ul, ended_pulses = self._restart_with_earlier_water(False)
        self.assertEqual(self.phase3.restart_water(),
                         {"runs": 1, "ul": round(ended_ul, 1),
                          "pulses": ended_pulses})
        self.assertAlmostEqual(
            self.phase3._recording_water_ul(self.phase3._session_id),
            ended_ul + self.phase3._reward_ul)

    def test_summary_and_water_target_count_the_runs_before_a_restart(self):
        self._cap(enabled=True, max_trials=50, max_minutes=45.0)
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70}])
        ended_ul, ended_pulses = self._restart_with_earlier_water(False)
        target = self.phase3.water_target()
        self.assertAlmostEqual(target["earned_ml"],
                               (ended_ul + self.phase3._reward_ul) / 1000.0,
                               places=2)
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        earlier = summary["estimated_water"]["earlier_runs"]
        self.assertEqual(earlier, {"runs": 1, "ul": round(ended_ul, 1),
                                   "pulses": ended_pulses})

    def test_restart_outside_a_recording_carries_no_water(self):
        self._cap(enabled=True, max_trials=50, max_minutes=45.0)
        self._arm()
        self._run_full_trial("left")
        self.phase3._reward_ul += 420.0
        self.phase3.restart_session()
        self._settle()
        self._start_session()
        self.assertIsNone(self.phase3.restart_water())

    def test_the_next_recording_does_not_inherit_the_earlier_runs(self):
        self._cap(enabled=True, max_trials=50, max_minutes=45.0)
        self._restart_with_earlier_water(False)
        self.session._stop_session()
        self.assertIsNone(self.phase3.restart_water())
        self._start_session()                  # same rat, same armed run
        self.assertIsNone(self.phase3.restart_water())
        self.assertAlmostEqual(
            self.phase3._recording_water_ul(self.phase3._session_id),
            self.phase3._reward_ul)

    def test_countdown_follows_the_run_not_the_previous_rat(self):
        """The status-line countdown reads the run's own clock: none on the
        frame of a re-arm, then counting from the new rat's Start."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._first_session_then_next_rat()
        self._age_cap_anchor(46 * 60)
        self.phase3._enable_var.set(False)
        self._hub()
        self._arm()
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertNotIn("CAP REACHED", self.phase3._status_text)
        self.assertNotIn("cap:", self.phase3._status_text)
        self._start_session()
        self._hub()
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("cap: 0/120 \u00b7 0:0", self.phase3._status_text)

    def test_same_rat_re_armed_after_stop_gets_a_fresh_clock(self):
        """docs/decisions/0285 (supersedes ADR-0198's carried clock): the same
        rat re-armed after Stop runs on a clock taken at its own Start."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._two_rats()
        self._arm()
        self._start_at(0)
        self._run_full_trial("left")
        self._age_cap_anchor(40 * 60)          # 5 min left on the first clock
        t0_a = self.phase3._cap_t0
        self.session._stop_session()
        self._settle()
        self._rearm()
        self._hub()
        self._start_at(1)                      # same rat, after a re-arm
        self.assertNotEqual(self.phase3._cap_t0, t0_a)
        self.assertLess(self.phase3._session_elapsed_s(None), 60.0)
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())

    def test_untick_during_a_recording_keeps_the_clock(self):
        """ADR-0210: an untick and re-tick mid-recording resumes the run and
        keeps its cap clock and trial count."""
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        t0, base = self.phase3._cap_t0, self.phase3._cap_base_done
        self.phase3._enable_var.set(False)
        self._hub()
        self.phase3._enable_var.set(True)
        self._hub()
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertEqual(self.phase3._cap_base_done, base)
        self._run_full_trial("left")
        self._run_full_trial("left")
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 3)

    def test_restart_during_a_recording_starts_a_fresh_budget(self):
        """Owner, 2026-12-08/09: Restart mid-recording, with "fresh limit"
        chosen, starts a fresh limit (trials and minutes) from the Restart."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        self._age_cap_anchor(40 * 60)          # 5 min left on the old clock
        self.phase3.restart_session(fresh_cap=True)
        self._settle()
        self.assertTrue(self.phase3._cap_anchored)
        self.assertIsNone(self.phase3.cap_reached())
        self.assertLess(
            time.monotonic() - float(self.phase3._cap_t0["mono"]), 60.0)
        for _ in range(3):                     # 3 attempts > the 2-trial cap
            self._run_full_trial("left")
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 2)

    # ------------------------------------ per-animal reward volume (ADR-0191)
    def test_daily_water_target_sizes_the_reward_and_is_recorded(self):
        """animals.json v4 ``daily_water_ml`` wins: the armed pulse width is the
        calibration inverse of daily*1000*fraction/(max_trials*0.5), rounded to
        5 ms; the source lands in the header, the manifest and the summary's
        water_target block; the cap note carries the supplement."""
        from tmaze.core.reward import reward_volume as rv
        self._cap(enabled=True, max_trials=120, max_minutes=45.0,
                  water_at_chance_fraction=0.5)
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0}])     # no explicit reward_ul
        self.phase3._pulse_var.set("470")               # the field is ignored

        pulse_ms, source, daily = self.phase3._resolve_reward_pulse()
        want = rv.round_pulse_ms(rv.pulse_ms_for_volume(8000.0 / 120.0, port=2, liquid=rv.DEFAULT_REWARD_LIQUID))
        self.assertEqual(pulse_ms, want)
        self.assertNotEqual(pulse_ms, 470)
        self.assertEqual(source, "animals.json:daily_water_ml")
        self.assertEqual(daily, 8.0)

        self._open_gate()
        self._run_a_trial()                             # arms with the snapshot
        self.assertEqual(self.phase3._task.cfg.reward_pulse_ms, want)
        csv_text = self.phase3._log.render_csv()
        self.assertIn(f"reward_pulse_ms={want}", csv_text)
        self.assertIn("reward_pulse_source=animals.json:daily_water_ml "
                      "daily_water_ml=8", csv_text)
        self._start_session()
        self.assertEqual(self.session._manifest.provenance.get("reward_policy"),
                         {"pulse_ms": want, "source": "animals.json:daily_water_ml",
                          "daily_water_ml": 8.0, "reward_ul": None})
        # The summary's water_target reflects the run's earned volume.
        self.phase3._reward_ul = 5500.0
        target = self.phase3.water_target()
        self.assertEqual(target["daily_water_ml"], 8.0)
        self.assertEqual(target["supplement_ml"], 2.5)
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual(summary["water_target"]["supplement_ml"], 2.5)

    def test_explicit_reward_ul_wins_and_config_is_the_last_resort(self):
        """An explicit per-animal ``reward_ul`` overrides the derived volume (the
        operator pinning one magnitude for every rat, ADR-0191) while the daily
        target still feeds the water-target readout; with neither set
        phase3.json's pulse_ms is used."""
        from tmaze.core.reward import reward_volume as rv
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self.phase3._config["reward"]["pulse_ms"] = 470
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70.0}])
        pulse_ms, source, daily = self.phase3._resolve_reward_pulse()
        self.assertEqual(pulse_ms, rv.round_pulse_ms(rv.pulse_ms_for_volume(70.0, port=2, liquid=rv.DEFAULT_REWARD_LIQUID)))
        self.assertEqual(pulse_ms, 365)
        self.assertEqual(source, "animals.json:reward_ul")
        self.assertEqual(daily, 8.0)                    # target kept for the readout
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 8.0)
        # Explicit volume with no target: no water-target block.
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 60.0}])
        pulse_ms, source, daily = self.phase3._resolve_reward_pulse()
        self.assertEqual(pulse_ms, rv.round_pulse_ms(rv.pulse_ms_for_volume(60.0, port=2, liquid=rv.DEFAULT_REWARD_LIQUID)))
        self.assertEqual(source, "animals.json:reward_ul")
        self.assertIsNone(daily)
        self.assertIsNone(self.phase3.water_target())   # no target -> no block
        # Neither set -> the field / phase3.json value, source "config".
        self.phase3._animal_registry = AnimalRegistry([{"id": "600"}])
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (470, "config", None))

    def _liquid_in_the_line(self, liquid):
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        disp.set_active_liquid(liquid)
        self.phase3._dispatcher = disp

    def _last_error(self):
        import tkinter.messagebox as mb
        return mb.showerror.call_args.args[1] if mb.showerror.called else ""

    def test_cohort1_rat_without_preset_arms_365_ms_and_saves_the_same(self):
        """docs/decisions/0270 acceptance: a Cohort 1 rat (no preset, on
        host/phase3.json) with reward_ul 70 on 10% sucrose arms 365 ms, and
        the trial header, the manifest and the bundle config say what they
        said before WP-4G12."""
        self.phase3._pulse_var.set("470")
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70.0}])
        self._liquid_in_the_line("10% sucrose")
        self._arm()
        self.assertTrue(self.phase3.is_armed())
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (365, "animals.json:reward_ul", 8.0))
        session_dir = self._start_session()
        csv_text = self.phase3._log.render_csv()
        self.assertIn("reward_pulse_ms=365", csv_text)
        self.assertIn("reward_pulse_source=animals.json:reward_ul "
                      "daily_water_ml=8", csv_text)
        self.assertEqual(self.session._manifest.provenance["reward_policy"],
                         {"pulse_ms": 365, "source": "animals.json:reward_ul",
                          "daily_water_ml": 8.0, "reward_ul": 70.0})
        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertEqual(used["reward.pulse_ms"], (365, "animals.json"))

    def test_a_roster_volume_with_no_measured_curve_refuses_the_arm(self):
        """docs/decisions/0270 (FW-0103): with no measured curve for the
        liquid in the line, a roster volume is not sized on the water
        placeholder row or the in-code point: the tick of Arm is undone, with
        the words shaping uses (ADR-0263)."""
        self.phase3._pulse_var.set("470")
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 70.0}])
        for liquid in ("water", "juice"):
            with self.subTest(liquid=liquid):
                self._liquid_in_the_line(liquid)
                self._open_gate()
                self.assertFalse(self.phase3.is_armed())
                self.assertIsNone(self.phase3._armed_reward)
                err = self._last_error()
                self.assertIn(f"no measured curve for {liquid} at the center "
                              "port, so the 70 uL reward for rat 600 cannot "
                              "be sized", err)
                self.assertIn("Phase 3 was not armed", err)
                self.phase3._refresh_reward_readout()
                self.assertIn("\u26a0 reward_calibration.csv has no measured",
                              self.phase3._reward_vol_var.get())

    def test_a_daily_water_volume_with_no_measured_curve_is_refused_too(self):
        """docs/decisions/0270 (owner): a volume derived from daily_water_ml
        needs a measured curve as much as an explicit reward_ul."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0}])
        self._liquid_in_the_line("water")
        self._open_gate()
        self.assertFalse(self.phase3.is_armed())
        self.assertIn("no measured curve for water", self._last_error())

    def test_no_roster_volume_on_water_arms_on_phase3_json_pulse(self):
        """A valve time is not a volume: with no roster volume, Phase 3 arms
        on phase3.json's pulse_ms whatever the liquid (docs/decisions/0270),
        fixed for the run (docs/decisions/0279)."""
        self.phase3._config["reward"]["pulse_ms"] = 470
        self.phase3._animal_registry = AnimalRegistry([{"id": "600"}])
        self._liquid_in_the_line("water")
        self._open_gate()
        self.assertTrue(self.phase3.is_armed())
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (470, "config", None))
        self.phase3._config["reward"]["pulse_ms"] = 480
        self.phase3._pulse_var.set("480")
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (470, "config", None))

    def test_the_reward_sized_at_arm_is_kept_until_the_next_arm(self):
        """docs/decisions/0270: a roster-sized width is worked out at the tick
        and kept, so Start saves the width the run uses; a Reward field changed
        afterwards is warned about, a re-tick inside the recording keeps it
        and the next tick outside one sizes again (docs/decisions/0279)."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 70.0}])
        self._liquid_in_the_line("10% sucrose")
        self._arm()
        self._liquid_in_the_line("water")
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 60.0}])
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (365, "animals.json:reward_ul", None))
        self.phase3._refresh_reward_readout()
        readout = self.phase3._reward_vol_var.get()
        self.assertIn("reward_ul 70 uL", readout)
        self.assertIn("The Reward field now says water, but this reward was "
                      "sized at arm for 10% sucrose", readout)
        self._start_session()
        self.assertEqual(self.session._manifest.provenance["reward_policy"],
                         {"pulse_ms": 365, "source": "animals.json:reward_ul",
                          "daily_water_ml": None, "reward_ul": 70.0})
        self.assertEqual(
            self._by_setting(self.phase3.settings_used()["settings"])
            ["reward.pulse_ms"], (365, "animals.json"))
        # A re-tick inside the recording keeps it (docs/decisions/0279).
        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (365, "animals.json:reward_ul", None))
        # The next tick after Stop sizes again: water is refused, sucrose
        # takes 60 uL.
        self.session._stop_session()
        self.phase3._enable_var.set(False)
        self.phase3._enable_var.set(True)
        self.assertFalse(self.phase3.is_armed())
        self._liquid_in_the_line("10% sucrose")
        self.phase3._enable_var.set(True)
        self.assertTrue(self.phase3.is_armed())
        from tmaze.core.reward import reward_volume as rv
        self.assertEqual(self.phase3._resolve_reward_pulse()[0],
                         rv.width_for_volume(60.0, port=2,
                                             liquid="sucrose_10pct").pulse_ms)
        self.phase3._refresh_reward_readout()
        self.assertNotIn("sized at arm", self.phase3._reward_vol_var.get())

    def test_a_volume_the_curve_turns_into_no_time_is_refused(self):
        """docs/decisions/0270: the shared step reports no time above 0 ms and
        Phase 3 refuses the arm, as shaping does (WP-4G5 kept the Pulse
        field until this package)."""
        from tmaze.core.reward import reward_volume as rv
        path = os.path.join(self.recordings, "flat_start_calibration.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(
                "# schema_version=1\n"
                "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,"
                "operator,notes\n"
                "center,sucrose_10pct,50,20,10,200,2026-08-11,RJ,\n"
                "center,sucrose_10pct,100,25,10,250,2026-08-11,RJ,\n")
        rv.reload_calibration(path)

        def _restore():
            rv._CALIBRATION_PATH = None
            rv.reload_calibration()
        self.addCleanup(_restore)
        self.phase3._pulse_var.set("470")
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 10.0}])
        self._open_gate()
        self.assertFalse(self.phase3.is_armed())
        self.assertIn("gives no valve time above 0 ms for 10 uL of 10% "
                      "sucrose at the center port, so the reward for rat 600 "
                      "cannot be sized", self._last_error())
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 22.0}])
        self.phase3._enable_var.set(True)
        self.assertTrue(self.phase3.is_armed())
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (70, "animals.json:reward_ul", None))

    def test_a_re_tick_during_a_recording_keeps_the_reward(self):
        """docs/decisions/0279 (owner; was a re-size at each tick under
        0270): inside a recording a re-tick resumes the run on the values it
        was armed with, the reward included, even after the liquid in the
        line changed. The reward line says so."""
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "reward_ul": 70.0}])
        self._arm()
        self._start_session()
        self.phase3._enable_var.set(False)
        self._liquid_in_the_line("water")
        self.phase3._enable_var.set(True)
        self.assertTrue(self.phase3.is_armed())
        self.assertEqual(self.phase3._resolve_reward_pulse(),
                         (365, "animals.json:reward_ul", None))
        self.phase3._refresh_reward_readout()
        self.assertIn("sized at arm for 10% sucrose",
                      self.phase3._reward_vol_var.get())

    def test_cap_note_carries_the_water_target(self):
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "daily_water_ml": 8.0}])
        events = []
        self.phase3._on_intervention = events.append
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        caps = [e for e in events if e["tag"] == AUTO_CAP_REACHED]
        self.assertEqual(len(caps), 1)
        self.assertIn("of 8.0 mL target, supplement", caps[0]["text"])
        self.assertEqual(caps[0]["water_target"]["daily_water_ml"], 8.0)

    def test_disabled_cap_never_fires(self):
        self._cap(enabled=False, max_trials=1, max_minutes=45.0)
        self._open_gate()
        self._start_session()
        for _ in range(3):
            self._run_full_trial("left")
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 3)
        self.assertIsNone(self.phase3.cap_reached())

    def _run_correct_trial(self, *, return_home=True):
        """A correct choice, optionally interrupted before the return. The side is
        read after the stem departure, once the trial is committed."""
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                            exited=HUB, valid=True, confidence=1.0))
        arm = self.phase3._seq.correct_arm(self.phase3._task.index)
        zone, side = (LEFT_CHOICE, "left") if arm == 0 else (RIGHT_CHOICE, "right")
        self._feed(RatState(zone=zone, entered=zone, valid=True, confidence=1.0))
        if not return_home:
            return
        self._feed(RatState(zone=HUB, substate=IN_WELL, entered=HUB, exited=zone,
                            loop_completed=True, loop_side=side, valid=True,
                            confidence=1.0))

    def test_probe_block_runs_on_top_of_the_trial_cap(self):
        """docs/decisions/0205: the trial cap counts NORMAL scored trials only. A
        probe block (the correct-choice trigger + its forced trials) does not use
        up the budget, so the rat still gets ``max_trials`` normal trials."""
        self.phase3._current_trial_config = lambda: TrialConfig(
            max_trials=40, probe=ProbeBlockConfig(
                enabled=True, block_len=2, windows=((1, 1),)))
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._arm()
        self._start_session()

        # Trial 1 is correct inside the window -> it becomes the probe trigger,
        # and the next two trials are the forced probe block.
        for _ in range(3):
            self._run_correct_trial()
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 3)
        self.assertEqual(self.phase3._probe_done, 2)       # trigger excluded
        self.assertEqual(self.phase3._cap_scored, 0)
        self.assertIsNone(self.phase3.cap_reached())

        # Three normal trials reach the cap; a further trip is silent.
        for _ in range(4):
            self._run_correct_trial()
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["reason"], "trials")
        self.assertEqual(hit["completed"], 3)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 6)

    def test_uncued_trip_is_not_scored_and_reruns(self):
        """A genuine trip whose CHOICE cue never sounds (cue disabled) is UNCUED:
        no score, no reward, the trial index does NOT advance (the planned trial
        re-runs), and the uncued attempt is preserved + counted (docs/decisions/
        0171)."""
        self._use_tab()
        self.phase3._choice_var.set(False)      # choice cue OFF -> no cue this trip
        self._open_gate()
        self._run_full_trial("left")

        self.assertEqual(self.phase3._uncued, 1)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 0)
        self.assertEqual(self.phase3._reward_count, 0)
        self.assertEqual(self.phase3._task.index, 0)        # not advanced: re-run
        # The uncued attempt is preserved (archived) and the cumulative count rides
        # the published snapshot even though the live row was cleared for the re-run.
        self.assertEqual(self.phase3.published_state().uncued, 1)

    def test_cued_trip_still_scores_and_advances(self):
        """Control: with the cue enabled the SAME trip scores + advances and is not
        UNCUED - confirming it is the cue-on state that gates the classification."""
        self._open_gate()                       # choice cue enabled by default
        self._run_full_trial("left")
        self.assertEqual(self.phase3._uncued, 0)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)
        self.assertEqual(self.phase3._task.index, 1)

    def test_failed_cue_send_is_not_logged_and_scores_uncued(self):
        """docs/decisions/0173 (L2b): when the CHOICE cue command does not reach the
        wire (the send reports failure), the rig records NO cue onset, counts the
        drop, emits an auto:send_failed note, and - because nothing was cued - the
        trip scores UNCUED (no score/reward, planned trial re-runs)."""
        events = []
        self.phase3._on_intervention = events.append
        self._open_gate()                       # choice cue enabled by default
        self.phase3._send = lambda _cmd: False  # every command fails to send
        self._run_full_trial("left")

        # The dropped cue is counted and noted, and no onset was written.
        self.assertEqual(self.phase3._send_fails, 1)
        self.assertIsNone(self.phase3._log._rows[0].choice_cue_on_iso)
        self.assertTrue(any(e["tag"] == AUTO_SEND_FAILED for e in events),
                        "expected an auto:send_failed note")
        # ...and raised on the red badge (docs/decisions/0255).
        self.assertIn("CHOICE cue not sent",
                      runtime_errors.get("phase3_cue_send").last_text)
        # No tone played, so the commit is UNCUED: not scored, not rewarded, the
        # trial index does not advance.
        self.assertEqual(self.phase3._uncued, 1)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 0)
        self.assertEqual(self.phase3._reward_count, 0)
        self.assertEqual(self.phase3._task.index, 0)

    # ------------------------- send-failure guards (docs/decisions/0238)
    def _flaky_sends(self, fails):
        """A send double that records every command and reports failure for the
        ones ``fails(cmd)`` picks (``RigClient.send`` returns False on a dropped
        broker socket rather than raising)."""
        sends = []

        def _send(cmd):
            sends.append(cmd)
            return not fails(cmd)
        self.phase3._send = _send
        return sends

    def test_failed_cue_off_keeps_cue_flagged_and_retries_before_new_cue(self):
        """A CUE_OFF that does not reach the wire must not mark the tone off: the
        cue stays flagged, one auto:send_failed note is raised, every frame
        resends CUE_OFF, no new CUE_ON goes out meanwhile (the firmware would
        ignore it while a tone plays), and the stop stamp is logged when the
        retry finally gets through."""
        events = []
        self.phase3._on_intervention = events.append
        link = {"off_ok": True}
        sends = self._flaky_sends(
            lambda cmd: cmd == "CUE_OFF" and not link["off_ok"])
        self._open_gate()
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                            entered=CENTRAL_STEM, exited=HUB, valid=True,
                            confidence=1.0))
        self.assertIsNotNone(self.phase3._active_cue, "choice cue should be on")
        cue_ons = sum(s.startswith("CUE_ON") for s in sends)

        # The rat enters the arm (the cue window ends) while CUE_OFF fails.
        link["off_ok"] = False
        self._feed(RatState(zone=LEFT_CHOICE, entered=LEFT_CHOICE, valid=True,
                            confidence=1.0))
        self.assertIn("CUE_OFF", sends, "the cue window should have ended")
        self.assertIsNotNone(self.phase3._active_cue)
        self.assertIsNotNone(self.phase3._cue_off_pending)
        self.assertIsNone(self.phase3._log._rows[0].choice_cue_off_iso)
        notes = [e for e in events if e["tag"] == AUTO_SEND_FAILED]
        self.assertEqual(len(notes), 1)
        self.assertIn("CUE_OFF", notes[0]["text"])
        self.assertIn("CUE_OFF not sent",
                      runtime_errors.get("phase3_cue_send").last_text)

        # Still down: the next frames resend CUE_OFF (one note per episode) and
        # no new cue is started, even on a fresh hub -> stem departure.
        offs_before = sends.count("CUE_OFF")
        self._feed(RatState(zone=HUB, substate=IN_WELL, entered=HUB,
                            exited=LEFT_CHOICE, loop_completed=True,
                            loop_side="left", valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                            entered=CENTRAL_STEM, exited=HUB, valid=True,
                            confidence=1.0))
        self.assertGreater(sends.count("CUE_OFF"), offs_before)
        self.assertEqual(sum(s.startswith("CUE_ON") for s in sends), cue_ons)
        failed = [e["text"] for e in events if e["tag"] == AUTO_SEND_FAILED]
        self.assertEqual(sum("CUE_OFF" in t for t in failed), 1)
        # The withheld CHOICE cue is noted as not sent, like any dropped cue.
        self.assertTrue(any(t.startswith("CHOICE cue") for t in failed), failed)

        # The link recovers: the retry silences the tone and logs the owed stop.
        link["off_ok"] = True
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, valid=True,
                            confidence=1.0))
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertIsNone(self.phase3._active_cue)
        self.assertIsNotNone(self.phase3._log._rows[0].choice_cue_off_iso)

    def test_repeat_during_owed_cue_off_does_not_stamp_the_rerun_row(self):
        """Repeat while a failed CUE_OFF is still being retried: the silence keeps
        being retried, but the owed stop stamp belonged to the interrupted
        attempt and must not land on the re-run row."""
        link = {"off_ok": True}
        self._flaky_sends(lambda cmd: cmd == "CUE_OFF" and not link["off_ok"])
        self._open_gate()
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                            entered=CENTRAL_STEM, exited=HUB, valid=True,
                            confidence=1.0))
        link["off_ok"] = False
        self._feed(RatState(zone=LEFT_CHOICE, entered=LEFT_CHOICE, valid=True,
                            confidence=1.0))
        self.assertIsNotNone(self.phase3._cue_off_pending)

        self.phase3._publish_snapshot()
        self.phase3._process_command("repeat", self.phase3._act_snapshot)
        self.assertIsNotNone(self.phase3._cue_off_pending, "silence still owed")

        link["off_ok"] = True
        self._feed(RatState(zone=LEFT_CHOICE, valid=True, confidence=1.0))
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertIsNone(self.phase3._active_cue)
        self.assertTrue(all(r.choice_cue_off_iso is None
                            for r in self.phase3._log._rows))

    def test_operator_rewards_reach_the_summary_on_their_own_ports(self):
        """The manual-water chain past the solenoid button: each operator pulse
        is recorded with its port and the summary converts it on that port's
        curve for the session's liquid (docs/decisions/0238)."""
        from tmaze.core.reward import reward_volume as rv
        self._arm()
        self._start_session()
        self.session.note_operator_reward(300, port=2)
        self.session.note_operator_reward(300, port=0)
        self.assertEqual(self.session._operator_pulses, [(2, 300.0), (0, 300.0)])
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        liquid = self.session._reward_type_var.get()
        expected = (rv.reward_volume_ul(300, port=2, liquid=liquid)
                    + rv.reward_volume_ul(300, port=0, liquid=liquid))
        self.assertEqual(summary["manual_water"],
                         {"ul": round(expected, 1), "pulses": 2})
        self.assertEqual(summary["reward_port"], "center")
        self.assertEqual(summary["reward_liquid"], rv.normalize_liquid(liquid))

    def test_solenoid_test_presses_go_into_the_manual_pulse_file(self):
        """ADR-0257: a header-only file from Start, one row per press while
        recording (any valve), the firmware time from its SOL echo, and nothing
        for presses before Start or after Stop."""
        from tmaze.core.session import manual_pulse_log as mpl
        self.session.note_operator_pulse(2, 1, 300, counted=True)   # before Start
        self._arm()
        sdir = self._start_session()
        sid = self.session._session_id
        path = os.path.join(sdir, "task", mpl.filename(sid))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(mpl.parse_csv(fh.read()), [])
        self.assertEqual(self.session._manifest.streams[mpl.STREAM_KEY],
                         f"task/{mpl.filename(sid)}")

        self.session.note_operator_pulse(2, 1, 300, counted=True)
        self.session.apply(protocol.classify("30000,SOL,2,1,300"))
        self.session.note_operator_pulse(2, 3, 250, counted=False)
        self.session._stop_session()
        self.session.note_operator_pulse(2, 1, 300, counted=True)   # after Stop

        with open(path, encoding="utf-8") as fh:
            rows = mpl.parse_csv(fh.read())
        self.assertEqual([(r["valve"], r["pulse_ms"], r["counted"], r["fw_ms"])
                          for r in rows],
                         [("R2", "300", "1", "30000"), ("DRAIN", "250", "0", "")])
        self.assertNotEqual(rows[0]["ul"], "")
        self.assertEqual(rows[1]["ul"], "")

    def _assert_one_reward_send_failed_note(self, events):
        notes = [e["text"] for e in events if e["tag"] == AUTO_SEND_FAILED]
        self.assertEqual(len(notes), 1, notes)
        self.assertTrue(notes[0].startswith("Reward "), notes)
        self.assertEqual(self.phase3._send_fails, 1)
        # The red badge counts it too (docs/decisions/0255).
        err = runtime_errors.get("phase3_reward_send")
        self.assertEqual(err.count, 1)
        self.assertIn("no water counted", err.last_text)

    def test_failed_reward_send_logs_no_reward_without_dispatcher(self):
        """The no-dispatcher fallback must not count a reward whose R command
        failed (0 rewards, 0 uL, no reward stamp), and says so in a note."""
        events = []
        self.phase3._on_intervention = events.append
        self._flaky_sends(lambda cmd: cmd.startswith("R"))
        self._open_gate()
        self._run_correct_trial()
        self.assertEqual(self.phase3._correct, 1)
        self.assertEqual(self.phase3._reward_count, 0)
        self.assertEqual(self.phase3._reward_ul, 0.0)
        self.assertIsNone(self.phase3._log._rows[0].reward_cmd_iso)
        self._assert_one_reward_send_failed_note(events)

    def test_failed_reward_send_logs_no_reward_through_dispatcher(self):
        """Through the shared dispatcher (the rig's real path), a send that returns
        False is a failed reward: 0 rewards, 0 uL, no reward stamp, one note."""
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        events = []
        self.phase3._on_intervention = events.append
        self._flaky_sends(lambda cmd: False)
        self.phase3._dispatcher = RewardDispatcher(lambda _cmd: False,
                                                   min_interval_ms=0)
        self._open_gate()
        self._run_correct_trial()
        self.assertEqual(self.phase3._correct, 1)
        self.assertEqual(self.phase3._reward_count, 0)
        self.assertEqual(self.phase3._reward_ul, 0.0)
        self.assertIsNone(self.phase3._log._rows[0].reward_cmd_iso)
        self._assert_one_reward_send_failed_note(events)

    def test_failed_reward_send_words_are_unchanged(self):
        """The note, badge and status-line texts Phase 3 shows for a failed
        reward send, word for word, now that they come from the shared
        functions both tabs call (docs/decisions/0268, 0238, 0255)."""
        events = []
        self.phase3._on_intervention = events.append
        self._flaky_sends(lambda cmd: cmd.startswith("R"))
        self._open_gate()
        self._run_correct_trial()
        [note] = [e["text"] for e in events if e["tag"] == AUTO_SEND_FAILED]
        self.assertEqual(note, "Reward prime send failed (not on the wire) - "
                               "R21,500 not delivered, no water counted")
        self.assertEqual(runtime_errors.get("phase3_reward_send").last_text,
                         "R21,500 (prime) not sent - no water counted")
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("  send_fail:1", self.phase3._status_text)

    def test_delivered_reward_is_counted_on_the_active_liquid(self):
        """Control for the two tests above, and the liquid threading: a delivered
        prime is counted at the dispatcher's active liquid (water here)."""
        from tmaze.core.reward import reward_volume as rv
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        self._flaky_sends(lambda cmd: False)
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        disp.set_active_liquid("water")
        self.phase3._dispatcher = disp
        self._open_gate()
        self._run_correct_trial()
        self.assertEqual(self.phase3._reward_count, 1)
        row = self.phase3._log._rows[0]
        self.assertIsNotNone(row.reward_cmd_iso)
        self.assertAlmostEqual(
            self.phase3._reward_ul,
            rv.reward_volume_ul(float(row.prime_ms), port=2, liquid="water"))

    # ---------------------------------------- firmware reset (S8, ADR-0184)
    def test_firmware_reboot_is_detected_and_reasserts_cue_vision(self):
        """docs/decisions/0184 (S8): a fresh PROTO handshake after the firmware
        clock was already running is a mid-session Due reboot. apply() (serial
        thread) routes it to the actuation thread ONCE, carrying the last ms seen;
        the handler re-takes the DAC (CUE,VISION) and surfaces an auto:firmware_reset
        note. The INITIAL handshake (clock still 0) is NOT treated as a reset."""
        events = []
        self.phase3._on_intervention = events.append
        sends = []

        def _record_send(cmd):                 # send -> bool (docs/decisions/0173)
            sends.append(cmd)
            return True
        self.phase3._send = _record_send
        self.phase3._gate_was_open = True       # we were driving Phase 3 cues

        # Intercept the hand-off so the reset is applied synchronously (no thread).
        enqueued = []
        self.phase3._enqueue_act = enqueued.append

        # A real running clock, then the reboot's PROTO line.
        self.phase3.apply(protocol.classify("183456,S,0,1"))   # clock now > 0
        self.phase3.apply(protocol.classify("0,PROTO,12"))     # <- reboot

        self.assertEqual(len(enqueued), 1, "exactly one firmware_reset hand-off")
        self.assertEqual(enqueued[0][0], "firmware_reset")
        self.assertEqual(enqueued[0][1], 183456)               # last ms before reset

        # Apply it on the actuation path.
        self.phase3._process_act_item(enqueued[0], self.phase3._act_snapshot)
        self.assertEqual(self.phase3._fw_resets, 1)
        self.assertIn("CUE,VISION", sends)                     # DAC re-asserted
        reset_notes = [e for e in events if e["tag"] == AUTO_FIRMWARE_RESET]
        self.assertEqual(len(reset_notes), 1)
        self.assertEqual(reset_notes[0]["last_fw_ms"], 183456)

        # A second PROTO right after (clock reset to 0) is NOT a fresh reset.
        enqueued.clear()
        self.phase3.apply(protocol.classify("0,PROTO,12"))
        self.assertEqual(enqueued, [])

    def test_firmware_reset_lands_in_the_manifest(self):
        """The session controller folds the auto:firmware_reset event into the note
        log AND records a firmware_resets entry in the manifest (docs/decisions/
        0184), so an offline reader can split the firmware ms timeline at the reboot."""
        self._open_gate()
        self._run_a_trial()
        self._start_session()                      # wires the intervention sink + manifest
        self.phase3._gate_was_open = True

        iso = "2026-01-01T12:03:00.000-05:00"
        # Run the handler directly (as the actuation thread would) -> the sink
        # enqueues to the session; the Tk-side drain folds it in.
        self.phase3._process_firmware_reset(183456, iso)
        self.session._drain_interventions()

        self.assertEqual(self.session._manifest.firmware_resets,
                         [{"host_iso": iso, "last_fw_ms": 183456}])
        self.assertTrue(
            any(e.tag == AUTO_FIRMWARE_RESET and e.is_auto()
                for e in self.session._notelog.entries()),
            "expected an auto:firmware_reset note in the log")

    # -------------------------------- per-animal cue->side mapping (ADR-0186)
    def _config_high_left(self):
        """The phase3.json cue->side default this test's tab loaded."""
        return bool(self.phase3._config["sequence"].get("high_tone_is_left", True))

    def test_per_animal_cue_mapping_overrides_config_and_is_recorded(self):
        """animals.json (schema v3) is authoritative: a per-animal high_tone_is_left
        overrides phase3.json, the arm builds the sequence with it, and the source
        is stamped into the trial log header + snapshot (docs/decisions/0186)."""
        per_animal = not self._config_high_left()      # opposite of the file default
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "high_tone_is_left": per_animal}])

        value, source, overrides = self.phase3._resolve_cue_mapping()
        self.assertEqual(value, per_animal)
        self.assertEqual(source, "animals.json")
        self.assertTrue(overrides)                      # disagreed with phase3.json
        self.assertEqual(self.phase3._current_trial_config().high_tone_is_left,
                         per_animal)
        self.assertEqual(self.phase3.resolved_cue_mapping(),
                         {"high_tone_is_left": per_animal, "source": "animals.json"})

        self._open_gate()
        self._run_a_trial()                             # arms -> builds the log
        self.assertEqual(self.phase3._log.high_tone_is_left_source, "animals.json")
        self.assertEqual(self.phase3._log.cfg.high_tone_is_left, per_animal)
        snap = self.phase3._log.snapshot(0, armed=True)
        self.assertEqual(snap.high_tone_is_left_source, "animals.json")
        self.assertIn("high_tone_is_left_source=animals.json",
                      self.phase3._log.render_csv())

    def test_cue_mapping_falls_back_to_config_when_unset(self):
        """An animal with no per-animal mapping (unset) uses phase3.json - and None
        is NOT read as False (docs/decisions/0186)."""
        self.phase3._animal_registry = AnimalRegistry([{"id": "600"}])  # unset
        value, source, overrides = self.phase3._resolve_cue_mapping()
        self.assertEqual(value, self._config_high_left())
        self.assertEqual(source, "config")
        self.assertFalse(overrides)

    def test_cue_mapping_is_recorded_in_the_manifest_provenance(self):
        """Start folds the resolved mapping + source into the manifest provenance
        block, the single top-level provenance home (docs/decisions/0186/0180)."""
        per_animal = not self._config_high_left()
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "high_tone_is_left": per_animal}])
        self._open_gate()
        self._run_a_trial()
        self._start_session()
        self.assertEqual(
            self.session._manifest.provenance.get("cue_mapping"),
            {"high_tone_is_left": per_animal, "source": "animals.json"})

    # ------------------------------ late firmware version (ADR-0200)
    def test_version_reply_after_start_fills_format_json(self):
        """docs/decisions/0200: format.json is written at Start before the VERSION
        reply lands; the reply must fill its firmware_proto + sensor_polarity (as
        it already does the manifest provenance), and a PROTO after Stop must not
        touch the closed bundle."""
        self._open_gate()
        self._run_a_trial()
        session_dir = self._start_session()
        fmt_path = os.path.join(session_dir, "config", "format.json")

        def fmt():
            with open(fmt_path, encoding="utf-8") as fh:
                return json.load(fh)

        self.assertIsNone(fmt()["firmware_proto"])
        self.assertEqual(fmt()["sensor_polarity"], "unknown")

        self.session.apply(protocol.classify(
            "42,VERSION,9,abc1234,Sep 21 2026 16:40:00"))
        self.assertEqual(fmt()["firmware_proto"], 9)
        self.assertEqual(fmt()["sensor_polarity"], "corrected")
        self.assertEqual(
            self.session._manifest.provenance.get("firmware_proto_seen"), 9)

        self.session._stop_session()
        self.session._firmware_proto = None
        self.session.apply(protocol.classify("0,PROTO,7"))
        self.assertEqual(fmt()["firmware_proto"], 9)

    def test_manifest_never_records_a_file_outside_the_session(self):
        """The backstop, independent of the rebind: a reported path from outside
        the session's tree is refused rather than recorded."""
        self._open_gate()
        self._run_a_trial()
        # Pin the reported path to one OUTSIDE any session tree, so no rebind can
        # take effect - which is what the manifest sees if its resolve poll wins
        # the race, or if some future change reintroduces a stale binding. (4b no
        # longer has a host/data fallback to stand in as the out-of-session path,
        # so fabricate one explicitly.)
        stale = os.path.join(self.recordings, "not_a_session", "phase3_stale.csv")
        self.phase3.current_log_path = lambda: stale

        session_dir = self._start_session()
        self.session._resolve_paths(reschedule=False)

        self.assertFalse(stale.startswith(session_dir))
        self.assertNotIn("phase3_task", self.session._manifest.streams)

    # ------------------------------------ current-trial commit (ADR-0152)
    def test_running_block_current_trial_is_published_as_intervention(self):
        """docs/decisions/0152: the controller must commit the just-advanced CURRENT
        trial before it re-aligns + publishes, or a running corrective block's
        current trial shows on the ribbon as NORMAL (blank sched_state) for a frame.
        Drive a real advance inside a forced block and assert the published current
        row is already INTERVENTION."""
        from tmaze.core.phase3.debias import DebiasBlockConfig
        from tmaze.core.phase3.trial_sequence import GEN_DEBIAS_BLOCKS

        # A debias plan that never AUTO-triggers or exits on its own (min_errors and
        # the exit/length caps are set out of reach), so the only block is the one
        # the operator forces and it stays open across the advance we test.
        self.phase3._current_trial_config = lambda: TrialConfig(
            max_trials=40, block_size=20, max_same_run=4,
            generator=GEN_DEBIAS_BLOCKS,
            debias=DebiasBlockConfig(window=10, min_errors=100,
                                     exit_consecutive=100, max_block_len=100))

        self._open_gate()
        self._run_full_trial("left")           # trial 0 (NORMAL); now current == 1
        # Operator forces a corrective block; it applies on the next committed trial.
        self.phase3._process_act_item(("cmd", "debias_start"),
                                      self.phase3._act_snapshot)
        self._run_full_trial("left")           # trial 1 committed as the block opens
        self._run_full_trial("left")           # advance -> new current is in-block

        st = self.phase3.published_state()
        self.assertGreaterEqual(st.current_index, 2)
        cur = st.rows[st.current_index]
        self.assertEqual(cur.sched_state, "INTERVENTION")

    def test_probe_start_readout_previews_from_seed_then_tracks_state(self):
        """docs/decisions/0233: the Task tab shows the scheduled probe start drawn
        from the Seed field before arming, then switches to waiting / fired /
        disabled once armed."""
        from tmaze.core.phase3.probe_blocks import probe_start_trials
        from tmaze.core.phase3.trial_sequence import LEFT

        self.phase3._stimulus_var.set("tone")
        self.phase3._config["sequence"]["probe_blocks"] = {
            "enabled": True, "block_len": 10, "windows": [[1, 1]],
        }
        self.phase3._probe_tick_var.set(True)       # docs/decisions/0276
        self.phase3._seed_var.set("12345")
        self.phase3._refresh_seq_info()
        (want,) = probe_start_trials(((1, 1),), 12345)
        self.assertEqual(want, 1)
        self.assertIn("preview from seed", self.phase3._probe_start_var.get())
        self.assertIn("trial 1", self.phase3._probe_start_var.get())

        self.phase3._current_trial_config = lambda: TrialConfig(
            max_trials=40, block_size=20, max_same_run=4,
            probe=ProbeBlockConfig(enabled=True, block_len=10, windows=((1, 1),)))
        self._arm()
        self.phase3._refresh_probe_start()
        self.assertIn("waiting for first correct normal trial >= 1",
                      self.phase3._probe_start_var.get())

        side = ("left" if self.phase3._seq.correct_arm(0) == LEFT else "right")
        self._run_full_trial(side)
        self.phase3._refresh_probe_start()
        self.assertIn("fired at trial 1 (scheduled 1)",
                      self.phase3._probe_start_var.get())

        self.phase3.toggle_probe_armed()
        self._settle()
        self.phase3._refresh_probe_start()
        self.assertIn("disabled by operator", self.phase3._probe_start_var.get())

    # ------------------- excursion labels + session_t0 (docs/decisions/0239)
    def _excursion_text(self):
        with open(self.phase3.current_excursion_path(), encoding="utf-8") as fh:
            return fh.read()

    def test_scored_trial_writes_a_scored_excursion(self):
        from tmaze.core.phase3.excursion_log import OUTCOME_SCORED, parse_csv
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        rows = parse_csv(self._excursion_text())
        self.assertEqual([(r.type, r.outcome, r.linked_trial) for r in rows],
                         [("up-stem", OUTCOME_SCORED, 1)])
        self.assertEqual(self.phase3.published_state().excursions, rows)

    def test_uncued_trip_writes_an_uncued_excursion(self):
        """Choice cue switched off: the real task scores the trip UNCUED, and
        the excursion row says so, linked to the trial that re-runs."""
        from tmaze.core.phase3.excursion_log import OUTCOME_UNCUED, parse_csv
        self._use_tab()
        self.phase3._choice_var.set(False)
        self._arm()
        self._start_session()
        self._run_full_trial("left")
        self.assertEqual(self.phase3._uncued, 1)
        rows = parse_csv(self._excursion_text())
        self.assertEqual([(r.type, r.outcome, r.linked_trial) for r in rows],
                         [("up-stem", OUTCOME_UNCUED, 1)])
        self.assertEqual(self.phase3.published_state().excursions, rows)

    def test_real_phase3_close_sends_cue_off_before_the_link_drops(self):
        """shutdown_rig with the REAL Phase3ControlView.close(): after a session
        has armed the gate, CUE_OFF goes out while the broker link is still up."""
        from tmaze.ui.experiment_control import shutdown_rig
        events = []
        link = {"up": True}

        def send(cmd):
            events.append((cmd, link["up"]))
            return link["up"]

        def stop_client():
            link["up"] = False
            events.append(("client.stop",))
        self._arm()
        self._start_session()
        self.phase3._send = send
        shutdown_rig([self.phase3], stop_client,
                     stop_active_session=self.session.stop_active_session)
        self.assertFalse(self.session.is_active())
        self.assertIn(("CUE_OFF", True), events)
        self.assertLess(events.index(("CUE_OFF", True)),
                        events.index(("client.stop",)))

    def test_stem_commit_that_is_not_a_trial_is_denied(self):
        """A divider hop / backwards lap uses the stem but the task scores
        nothing: the row is up-stem / denied with no trial, in the file AND in
        the snapshot the Metrics tab reads (ADR-0236)."""
        from types import SimpleNamespace
        from tmaze.core.phase3.excursion_log import OUTCOME_DENIED, parse_csv
        self._arm()
        self._start_session()
        frame = SimpleNamespace(choice_committed="left", outbound_used_stem=True,
                                now=1.0)
        self.phase3._append_excursion(frame, None, 0, "2026-12-04T12:00:00")
        (row,) = parse_csv(self._excursion_text())
        self.assertEqual((row.type, row.outcome, row.linked_trial),
                         ("up-stem", OUTCOME_DENIED, None))
        snap_row = self.phase3.published_state().excursions[-1]
        self.assertEqual((snap_row.outcome, snap_row.linked_trial),
                         (OUTCOME_DENIED, None))

    def test_excursion_file_carries_session_t0_after_arm_then_start(self):
        self._arm()
        self._start_session()
        t0 = self.session._manifest.t0
        self.assertIn(f"# session_t0_iso={t0['iso']} ", self._excursion_text())

    def test_excursion_t0_stamped_when_rebind_path_is_unchanged(self):
        """The early-return rebind branch (path already right) stamps it too."""
        self._arm()
        self._start_session()
        self.phase3._excursion_log.session_t0 = None
        self.phase3._write_excursion_log()
        self.phase3._rebind_session_output(self.phase3._act_snapshot)
        t0 = self.session._manifest.t0
        self.assertIn(f"# session_t0_iso={t0['iso']} ", self._excursion_text())

    # --------------------- pre-session weight before t0 (docs/decisions/0239)
    def _no_daily_rows(self):
        import unittest.mock as mock
        from tmaze.core.records.daily_log import DailyLog
        p = mock.patch("tmaze.ui.session_controller.daily_log.load",
                       return_value=DailyLog([]))
        p.start()
        self.addCleanup(p.stop)

    def _session_dirs(self):
        return [d for d in os.listdir(self.recordings)
                if os.path.isdir(os.path.join(self.recordings, d))]

    def test_declined_weight_starts_nothing_and_writes_nothing(self):
        from tmaze.ui.session_controller import ABORT_START
        self._no_daily_rows()
        self.session._ask_weight = lambda _animal: ABORT_START
        self._arm()
        self.session._start_session()
        self.assertEqual(self._session_dirs(), [])
        self.assertFalse(self.session.is_active())
        self.assertEqual(self.session._session_id, "")
        self.assertIsNone(self.session._manifest)
        self.assertIsNone(self.session.session_timing().start_ts)
        self.assertIsNone(self.phase3.current_log_path())

    def test_weight_is_asked_before_the_session_exists(self):
        import unittest.mock as mock
        from tmaze.ui import session_controller as sc
        self._no_daily_rows()
        order = []

        def ask(_animal):
            order.append(("weight", list(self._session_dirs()),
                          self.session.session_timing().start_ts))
            return 312.0
        real_snapshot = sc.clock_snapshot

        def spy_snapshot():
            order.append(("t0",))
            return real_snapshot()
        self.session._ask_weight = ask
        self._arm()
        with mock.patch.object(sc, "clock_snapshot", spy_snapshot):
            session_dir = self._start_session()
        self.assertEqual(order[0], ("weight", [], None))
        self.assertEqual(order[1], ("t0",))
        with open(os.path.join(session_dir, "config", "animal_state.json"),
                  encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertEqual(state["source"], "start_dialog")
        self.assertEqual(state["pre_session_weight_g"], 312.0)

    def test_start_without_weight_still_records_a_manual_state(self):
        self._no_daily_rows()
        self._arm()
        session_dir = self._start_session()          # setUp's ask_weight -> None
        self.assertTrue(self.session.is_active())
        with open(os.path.join(session_dir, "config", "animal_state.json"),
                  encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["source"], "manual")

    # ------------------------------------------------------------------
    # WP-4G0: what the Phase 3 tab does TODAY, written down before the
    # shared guard package (WP-4G1 to WP-4G7) moves this code into shared
    # functions. Those packages must leave these tests passing unchanged.
    # ------------------------------------------------------------------
    def _assert_gated(self, reason):
        """The gate (everything that must hold before the task may cue or
        reward) is shut for exactly this reason, and the tab's status line
        says so in the one gate wording both tabs use, ``gated: <reason>``
        (WP-4G3, owner 2026-12-10; it read ``gated (<reason>)`` before)."""
        self.assertFalse(self.phase3._gate_open(), msg=reason)
        self.assertEqual(self.phase3._gate_reason(), reason)
        self.phase3._publish_snapshot()              # what the Tk poll does
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertEqual(self.phase3._status_text, f"gated: {reason}")

    def _run_plays_am_noise(self):
        """Pin the armed run's cue sound to AM noise (the run's values are
        fixed at Arm; docs/decisions/0279)."""
        from tmaze.core.phase3.phase3_config import to_cue_stimulus
        am = to_cue_stimulus({"cue": {"stimulus": "am_noise"}})
        self.phase3._current_stimulus = lambda: am

    def test_gate_reasons_and_their_order(self):
        """Each reason's exact text, and which one wins when several things
        are wrong at once: conditions are broken one at a time, starting with
        the one checked LAST, and each new fault must take over the line."""
        p3 = self.phase3
        self._open_gate()
        self.assertTrue(p3._gate_open())
        self.assertEqual(p3._gate_reason(), "ready")

        p3.apply(protocol.classify("0,MODE,FULLTASK"))
        self._assert_gated("firmware not in Free Roam (mode=FULLTASK)")
        p3._mode = ""                                # no MODE line seen yet
        self._assert_gated("firmware not in Free Roam (mode=?)")
        self.camera.tracking = False
        self._assert_gated("tracking is not running")
        p3._pipeline.zones_valid = lambda: False
        self._assert_gated("no maze zone map (zones.json)")
        self._run_plays_am_noise()                   # board protocol unknown
        self._assert_gated(
            "AM noise needs firmware protocol 11+ (board reports unknown): "
            "reflash the Due or choose Tone")
        # An operator cannot reach the next one: ticking Arm with a bad
        # phase3.json is undone at once, and a bad Reload while armed keeps
        # the last good settings (ADR-0243). Set directly, to record the text
        # and its place in the order.
        p3._config_error = "ValueError: recorded by WP-4G0"
        p3._config_kept = False
        self._assert_gated(
            "phase3.json could not be used - fix it and press Reload")
        p3._enable_var.set(False)
        self._assert_gated("not armed")

    def test_gate_opens_for_both_free_roam_tokens(self):
        """The firmware reports Free Roam as FREEROAM or FREE; the gate opens
        for either and for nothing else."""
        self._open_gate()
        for line in ("0,MODE,FREEROAM", "0,MODE,FREE"):
            self.phase3._mode = "FULLTASK"
            self.assertFalse(self.phase3._gate_open(), msg=line)
            self.phase3.apply(protocol.classify(line))
            self.assertTrue(self.phase3._gate_open(), msg=line)
            self.assertEqual(self.phase3._gate_reason(), "ready", msg=line)

    def test_gated_line_keeps_the_disk_write_warning_in_front(self):
        """A data file that could not be written is still announced first on
        a gated status line, ahead of the one gate wording (WP-4G3)."""
        p3 = self.phase3
        self._open_gate()
        p3._record_write_result("task", os.path.join("x", "phase3_t.csv"),
                                OSError("disk full"))
        self.camera.tracking = False
        p3._publish_snapshot()
        p3._publish_status(p3._act_snapshot)
        self.assertEqual(
            p3._status_text,
            "!! DISK WRITE FAILED: phase3_t.csv - data not saved !!  "
            "gated: tracking is not running")

    def _assert_files_changed_refusal(self, names):
        """Start is refused with exactly today's status line and pop-up for
        the changed file(s) ``names``, and no session is made."""
        import tkinter.messagebox as mb
        mb.showwarning.reset_mock()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.session._manifest)
        self.assertEqual(self.session._status_var.get(),
                         f"blocked: {names} changed since arm - re-arm")
        mb.showwarning.assert_called_once_with(
            "Session - re-arm Phase 3 first",
            f"{names} changed on disk after Phase 3 was armed.\n\n"
            'Untick and re-tick "Arm Phase 3" (Phase 3 tab) so the run uses '
            "the current file, then press Start again. Re-arming restarts "
            "the planned trials. See docs/decisions/0248.")

    def test_files_changed_since_arm_refusal_wording(self):
        """The whole "files changed since arm" refusal (ADR-0248): status
        line, pop-up title and body, for one changed file and for two."""
        import unittest.mock as mock
        from tmaze.core.reward import reward_volume
        csv_path = os.path.join(self.recordings, "reward_calibration_test.csv")
        shutil.copyfile(reward_volume.calibration_path(), csv_path)
        _p = mock.patch.object(reward_volume, "calibration_path",
                               return_value=csv_path)
        _p.start()
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(_p.stop)
        self._roster_file([{"id": "600"}])
        self._open_gate()

        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._assert_files_changed_refusal("animals.json")

        with open(csv_path, "a", encoding="utf-8") as fh:
            fh.write("center,water,350,70,10,700,2026-12-05,XX,new point\n")
        bumped = os.stat(csv_path).st_mtime_ns + 1_000_000_000
        os.utime(csv_path, ns=(bumped, bumped))
        self._assert_files_changed_refusal(
            "animals.json, reward_calibration.csv")
        # Nothing was created beside the two test input files.
        self.assertEqual(sorted(os.listdir(self.recordings)),
                         ["animals_test.json", "reward_calibration_test.csv"])

    # ------------------------------- the task interface (ADR-0265)
    def test_the_phase3_tab_answers_every_task_question(self):
        self.assertEqual(self.phase3.mode, session_meta.MODE_PHASE3)
        for name in task_interface.TASK_METHODS:
            self.assertTrue(callable(getattr(self.phase3, name, None)), msg=name)
        self.assertEqual(self.phase3.start_checks(), task_interface.StartChecks())
        self.assertEqual(self.phase3.pre_start_rewards(), [])

    def test_start_checks_name_a_roster_saved_after_arm(self):
        self._roster_file([{"id": "600"}])
        self._arm()
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self.assertEqual(self.phase3.start_checks(), task_interface.StartChecks(
            files_changed=["animals.json"], reward_sized_for="600"))

    def test_stop_leaves_only_a_read_only_result(self):
        self._arm()
        self._start_session()
        self.session._stop_session()
        self.assertEqual(self.phase3._session_id, "")
        self.assertFalse(self.phase3.is_armed())
        self.assertFalse(self.phase3.published_state().armed)
        self.assertTrue(self.phase3.published_state().finished)
        self.assertTrue(all(p is None for p in self.phase3.stream_paths().values()))

    def test_the_phase3_answers_for_the_bundle(self):
        self._arm()
        self._start_session()
        self._run_a_trial()
        self._settle()
        self.assertEqual(self.phase3.stream_paths(), {
            "phase3_task": self.phase3.current_log_path(),
            "phase3_excursions": self.phase3.current_excursion_path()})
        self.assertEqual(self.phase3.manifest_provenance(), {
            "cue_mapping": self.phase3.resolved_cue_mapping(),
            "session_cap": self.phase3.resolved_session_cap(),
            "reward_policy": self.phase3.resolved_reward_policy()})
        name, archived = self.phase3.config_copy()
        self.assertEqual(name, "phase3.json")
        with open(self.phase3._config_path, "rb") as fh:
            self.assertEqual(archived, fh.read())
        self.assertEqual(self.phase3.settings_used()["settings_from"], "files")
        self.assertEqual(self.phase3.stage_label(), "Phase 3")
        self.assertEqual(self.phase3.current_trial_index(),
                         self.phase3.published_state().current_index)
        self.assertIsNone(self.phase3.limit_reached())

    def test_a_broken_part_is_reported_and_the_others_kept(self):
        import unittest.mock as mock
        self._arm()
        self._start_session()
        with mock.patch.object(self.phase3, "resolved_session_cap",
                               side_effect=RuntimeError("cap broke")), \
                mock.patch("sys.stderr"):
            prov = self.phase3.manifest_provenance()
            inputs = self.phase3.summary_inputs(task_interface.SummaryContext(
                t0_iso=None, session_dir=None, locomotor=lambda: None))
        self.assertEqual(sorted(prov), ["cue_mapping", "reward_policy"])
        self.assertIsNone(inputs["session_cap"])
        self.assertEqual(inputs["reward_port"], self.phase3.reward_port())
        [err] = runtime_errors.entries()
        self.assertEqual((err.source, err.count), ("phase3_task", 2))
        self.assertIn("session_cap: RuntimeError: cap broke", err.last_text)

    # ------------------------------- the panel asks the interface (ADR-0265)
    def test_a_crashing_start_check_refuses_start(self):
        """Today a crash in these checks counted as "nothing changed" (files,
        re-arm) or "no run" (rat), and an is_armed crash escaped the click."""
        import tkinter.messagebox as mb
        import unittest.mock as mock
        self._arm()
        for name in ("is_armed", "start_checks", "armed_animal"):
            mb.showwarning.reset_mock()
            runtime_errors.clear()
            with mock.patch.object(self.phase3, name,
                                   side_effect=RuntimeError("boom")), \
                    mock.patch("sys.stderr"):
                self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=name)
            self.assertIsNone(self.session._manifest, msg=name)
            self.assertEqual(os.listdir(self.recordings), [], msg=name)
            self.assertEqual(
                self.session._status_var.get(),
                "blocked: the Phase 3 tab could not check its settings - "
                "untick and re-tick Arm; if it repeats, report it")
            mb.showwarning.assert_called_once_with(
                "Session - check failed",
                "The Phase 3 tab raised an error while Start checked that it "
                "is ready for this session:\n\nRuntimeError: boom\n\n"
                "Nothing was recorded. Untick and re-tick Arm (Phase 3 tab), "
                "then press Start again. If it happens again, report it. "
                "See docs/decisions/0265.")
            [err] = runtime_errors.entries()
            self.assertEqual((err.source, err.last_text),
                             ("phase3_task", "start checks: RuntimeError: boom"))

    def test_a_raising_bind_still_finishes_the_bundle(self):
        """Today this error escaped Start after the folders, manifest and
        serial file were made, leaving a half bundle and no session."""
        import unittest.mock as mock
        real = self.phase3.set_session_context

        def bind(session_id="", out_dir="", session_t0=None):
            if session_id:
                raise RuntimeError("bind broke")
            return real()

        self._arm()
        with mock.patch.object(self.phase3, "set_session_context", bind), \
                mock.patch("sys.stderr"):
            session_dir = self._start_session()
            self.assertTrue(self.session.is_active())
            self.assertIn("Phase 3 unavailable", self.session._status_var.get())
            [err] = runtime_errors.entries()
            self.assertEqual(
                (err.source, err.last_text),
                ("phase3_task", "set_session_context: RuntimeError: bind broke"))
            self.session._note_new_rig_errors()        # the session poll
            self.assertEqual(
                [e.text for e in self._notes_tagged(AUTO_RIG_ERROR)],
                ["phase3_task: set_session_context: RuntimeError: bind broke"])
            sid = self.session._session_id
            self.session._stop_session()
        self.assertFalse(self.session.is_active())
        with open(os.path.join(session_dir, f"session_{sid}.json"),
                  encoding="utf-8") as fh:
            streams = json.load(fh)["streams"]
        self.assertIn("summary_json", streams)
        self.assertNotIn("phase3_task", streams)

    def test_a_raising_roster_copy_is_on_the_new_sessions_badge(self):
        """Start falls back to the panel's own roster copy, and the error,
        raised before Start clears the badge, is reported again after it."""
        import unittest.mock as mock
        def armed_registry():
            raise RuntimeError("roster broke")

        self.session._animals = AnimalRegistry([{"id": "600"}])
        self._arm()
        with mock.patch.object(self.phase3, "armed_registry", armed_registry), \
                mock.patch("sys.stderr"):
            self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._manifest.animal, "600")
        [err] = runtime_errors.new_since(self.session._err_mark)
        self.assertEqual(
            (err.source, err.last_text),
            ("phase3_task", "armed_registry: RuntimeError: roster broke"))

    def test_the_gate_answer_and_its_text_come_from_one_list(self):
        """The yes/no checked the stimulus last and the text checked it
        before the shared checks; the one list keeps the text's order."""
        p3 = self.phase3
        self._open_gate()
        steps = (
            ("open", lambda: None),
            ("not Free Roam", lambda: p3.apply(
                protocol.classify("0,MODE,FULLTASK"))),
            ("AM on an unknown board", self._run_plays_am_noise),
            ("unticked", lambda: p3._enable_var.set(False)))
        for label, change in steps:
            change()
            block = p3._gate_block()
            if label == "open":
                self.assertIsNone(block)
            self.assertEqual(p3._gate_open(), block is None, msg=label)
            self.assertEqual(p3._gate_reason(), block or "ready", msg=label)
            if label == "AM on an unknown board":
                self.assertIn("AM noise needs firmware protocol", block)
        self.assertEqual(block, "not armed")

    def _stop_with_raising(self, name):
        """Start, then Stop with the tab's ``name`` answer raising; returns the
        written manifest."""
        import unittest.mock as mock

        def broken(*_args, **_kwargs):
            raise RuntimeError("tab broke")
        broken.__name__ = name

        self._arm()
        session_dir = self._start_session()
        sid = self.session._session_id
        with mock.patch.object(self.phase3, name, broken), \
                mock.patch("sys.stderr"):
            self.session._stop_session()
        if name == "after_stop":
            self.assertTrue(self.session.is_stopping())
            self.assertIn("Stop incomplete", self.session._status_var.get())
            closed = self._tree(session_dir)
            with mock.patch.object(self.session, "_write_session_summary") as write:
                self.session._stop_session()
                write.assert_not_called()
            self.assertEqual(self._tree(session_dir), closed)
            self.assertFalse(self.phase3._session_id)
        self.assertFalse(self.session.is_active())
        self.assertIn(f"session ended: {sid}", self.session._status_var.get())
        [err] = runtime_errors.entries()
        self.assertEqual((err.source, err.last_text),
                         ("phase3_task", f"{name}: RuntimeError: tab broke"))
        with open(os.path.join(session_dir, f"session_{sid}.json"),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def test_a_raising_release_at_stop_retries_only_the_release(self):
        """Do not rewrite the bundle or allow another Start before release."""
        manifest = self._stop_with_raising("after_stop")
        self.assertIn("summary_json", manifest["streams"])
        self.assertIsNotNone(manifest["t_end"])

    def test_a_raising_summary_answer_gives_the_plain_summary(self):
        manifest = self._stop_with_raising("summary_inputs")
        with open(os.path.join(self.session._session_dir,
                               manifest["streams"]["summary_json"]),
                  encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertIsNone(summary["cued_task"])
        self.assertEqual(summary["session_mode"], "phase3")
        # The summary itself says its task data is missing, in both files.
        missing = session_start.task_data_missing_text("phase3")
        self.assertIn(missing, json.dumps(summary))
        with open(os.path.join(self.session._session_dir,
                               manifest["streams"]["summary_text"]),
                  encoding="utf-8") as fh:
            self.assertIn("count the rewards by hand", fh.read())
        self.assertIn("phase3_task: summary_inputs: RuntimeError: tab broke",
                      json.dumps(summary))

    def test_phase3_start_checks_the_id_against_phase3s_roster_copy(self):
        self.phase3._animal_registry = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}])
        self.session._animals = AnimalRegistry([{"id": "700"}])
        self.session._animal_id = lambda: "Rat 600"
        self._arm()
        self._start_session()
        self.assertEqual(self.session._manifest.animal, "600")


if __name__ == "__main__":
    unittest.main()
