"""
test_session_phase3_wiring.py - the session <-> Phase 3 output-folder contract.

ADR-0066: a session once pointed at a previous recording's file when
the cue gate opened early. Under ADR-0299 only Start creates the run:
test the preview, its handoff and the identity of both recorded files.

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
from contextlib import nullcontext
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tmaze.paths import host_dir
from tmaze.core import protocol
from tmaze.core import runtime_errors
from tmaze.core.reward import valve_liquids
from tmaze.core.session import (recording_layout, session_meta, session_start,
                                task_interface, task_summary)
from tmaze.core.session.session_notes import (
    AUTO_CAP_REACHED, AUTO_EARLIER_SESSION, AUTO_FIRMWARE_RESET,
    AUTO_RIG_ERROR, AUTO_SEND_FAILED, AUTO_WRITE_FAILED)
from tmaze.core.phase3.phase3_config import default_config
from tmaze.core.maze_state import (
    CENTRAL_STEM, HUB, IN_WELL, LEFT_CHOICE, RIGHT_CHOICE, UP_STEM, RatState)
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.reward import reward_volume
from tmaze.ui.phase3_controller import Phase3ControlView
from tmaze.ui.session_controller import SessionControlView

# How long to wait for the actuation thread to apply an enqueued command. The work
# is microseconds; this is a generous ceiling so a loaded machine can't flake.
SETTLE_TIMEOUT_S = 5.0


def _test_pipeline():
    from tests.test_well_reward import make_zone_map
    from tmaze.vision.maze_pipeline import MazeStatePipeline
    return MazeStatePipeline(make_zone_map())


class _FakeCamera:
    def __init__(self):
        self.tracking = False
        self._path = None
        self._recording = False
        # Write placeholder video/sidecar files plus the companions the real
        # camera leaves (background + DLC head at Start, stats at close).
        self.write_files = True

    def tracking_enabled(self):
        return self.tracking

    def start_tracking_log(self, path, header):
        if getattr(self, "tracking_path", None):
            return False
        # Like CameraView: says whether tracking was on, then one row per
        # result (here one at Start and one at Stop while tracking is on).
        self.tracking_path = path
        self.tracking_header = dict(
            header, tracking_on_at_start="yes" if self.tracking else "no")
        if self.write_files:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "x", encoding="utf-8") as fh:
                fh.writelines(f"# {k}: {v}\n" for k, v in self.tracking_header.items())
                fh.write("host_unix_s\n")
            self._tracking_row()
        return True

    def _tracking_row(self):
        if self.tracking and self.write_files:
            with open(self.tracking_path, "a", encoding="utf-8") as fh:
                fh.write(f"{time.time():.6f}\n")

    def stop_tracking_log(self):
        if getattr(self, "tracking_path", None):
            self._tracking_row()
        self.tracking_path = None
        return True

    def start_recording(self, session_id, out_dir=None, session_t0=None,
                        animal=None, segment=None):
        self.segment = segment
        self._path = os.path.join(
            out_dir, recording_layout.segment_stem(session_id, segment or 1) + ".mkv")
        self._recording = True
        self.animal = animal
        if self.write_files:
            base = os.path.splitext(self._path)[0]
            # One saved frame at start and one at stop, as a recording that
            # covers its segment (the audit checks the cover, ADR-0321).
            for name, text in ((self._path, "placeholder video\n"),
                               (base + ".csv",
                                f"frame_idx,host_unix_s\n0,{time.time():.6f}\n"),
                               (base + "_background.png", "placeholder image\n"),
                               (base + "_dlc_head.csv", "cam_block_id\n")):
                with open(name, "w", encoding="utf-8") as fh:
                    fh.write(text)
        return True

    def current_recording_path(self):
        # Like CameraView: no path once Stop is pressed, before the files close.
        return self._path if self._recording else None

    def recording_handoff(self, video):
        if self.current_recording_path() != video:
            raise RuntimeError("Video stopped during Start")
        return nullcontext()

    def stop_recording(self):
        if not self._recording:
            return True                  # idle, like CameraView
        self._recording = False
        if self.write_files:
            base = os.path.splitext(self._path)[0]
            with open(base + ".csv", "a", encoding="utf-8") as fh:
                fh.write(f"1,{time.time():.6f}\n")
            with open(base + "_camera_stats.json", "w", encoding="utf-8") as fh:
                fh.write("{}\n")


class _Bundle:
    """The pipeline's fast-view bundle (only ``.state`` is read here)."""

    def __init__(self, state):
        self.state = state


def _write_roster(path, records):
    path.write_text(json.dumps({"schema_version": 6, "animals": records}), encoding="utf-8")
    return path


def _change_config(phase3, **sections):
    """Change a procedure on disk, never the controller's displayed copy."""
    path = Path(phase3._config_path)
    cfg = json.loads(path.read_bytes())
    for section, changes in sections.items():
        cfg[section].update(changes)
    path.write_text(json.dumps(cfg), encoding="utf-8")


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
        # pops a messagebox (e.g. a preview warning
        # when a test forgets to arm) would HANG an unattended run waiting for a
        # human click. Stub the display dialogs to no-ops (they return nothing the
        # code branches on); an un-armed Start then just falls through and the
        # test's own assertions catch the logic, instead of the suite blocking.
        # The injected weight and Bench confirmations below also prevent a
        # rostered test animal from opening a blocking prompt.
        for _name in ("showwarning", "showerror", "showinfo"):
            _p = mock.patch(f"tkinter.messagebox.{_name}")
            _p.start()
            self.addCleanup(_p.stop)
        _p = mock.patch("tkinter.messagebox.askokcancel", return_value=True)
        self.askokcancel = _p.start()
        self.addCleanup(_p.stop)
        self.recordings = tempfile.mkdtemp(prefix="test_session_wiring_")
        self.addCleanup(shutil.rmtree, self.recordings, ignore_errors=True)
        self.camera = _FakeCamera()
        # Prepare and archive real files. Keep inputs outside recordings so a
        # refused Start can be checked for even a partially created folder.
        self.host = Path(tempfile.mkdtemp(prefix="test_session_wiring_cfg_"))
        self.addCleanup(shutil.rmtree, self.host, ignore_errors=True)
        for name in ("phase3_presets.json", "reward_calibration.csv", "cue_calibration.json"):
            shutil.copyfile(host_dir() / name, self.host / name)
        roster = _write_roster(self.host / "animals.json", [
            {"id": "600", "high_tone_is_left": True, "reward_ul": 70, "daily_water_ml": 8}])
        test_cfg = self.host / "phase3.json"
        cfg = default_config()  # tones: no AM firmware handshake needed
        cfg["reward"]["reward_ul"] = 70
        cfg["reward_liquid"] = "sucrose_10pct"
        test_cfg.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        self.cfg_bytes_at_setup = test_cfg.read_bytes()
        _cfg = mock.patch("tmaze.ui.phase3_controller.PHASE3_PATH", str(test_cfg))
        _cfg.start()
        self.addCleanup(_cfg.stop)
        # Start remembers the trainer / reward type in rig_prefs.json and reads
        # the committed session_meta.json defaults (ADR-0243): both go to temp
        # paths so no test touches the rig's host files.
        from tmaze.core import config_problems
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self.prefs_file = os.path.join(self.recordings, "rig_prefs_test.json")
        # Start installs the measured curves for the dispatcher and summary.
        # A test with a synthetic curve must not leak it to the next suite.
        curves = mock.patch.multiple(reward_volume, _CALIBRATION=None, _MEASURED=set())
        curves.start()
        self.addCleanup(curves.stop)
        for _target, _new in (
                ("tmaze.paths.prefs_path", lambda: Path(self.prefs_file)),
                ("tmaze.ui.session_controller.SESSION_META_DEFAULTS_PATH",
                 os.path.join(self.recordings, "session_meta_test.json"))):
            _p = mock.patch(_target, _new)
            _p.start()
            self.addCleanup(_p.stop)
        self.phase3 = Phase3ControlView(
            self.root, camera=self.camera, pipeline=_test_pipeline(),
            # A send returns whether it reached the wire (RigClient.send -> bool,
            # docs/decisions/0173); the controller logs a cue only when it did, so
            # the double must report success or every cue reads as dropped.
            send=lambda _cmd: True, animal_id=lambda: "600", roster_path=roster)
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
            animal_id=lambda: "600", ask_weight=lambda _animal: None,
            confirm=lambda _title, _message: True)
        self.addCleanup(self.root.destroy)
        self.addCleanup(self.session.close)
        self.addCleanup(self.phase3.close)
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        self.phase3._refresh_preview()

    # ------------------------------------------------------------- helpers
    def _assert_host_config_untouched(self):
        """The tab's phase3.json is byte for byte what setUp wrote."""
        with open(self.phase3._config_path, "rb") as fh:
            self.assertEqual(fh.read(), self.cfg_bytes_at_setup)

    def _prepare(self):
        """Show the current plan with healthy tracking; do not start training."""
        self.phase3._mode = "FREEROAM"
        self.camera.tracking = True
        self.phase3._refresh_preview()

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
        """Wait for the actuation thread to drain any queued observations."""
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
        self._roster_file(
            [{"id": "600", "aliases": ["Rat 600"]}])
        self.session._animal_id = lambda: "Rat 600"
        self._prepare()
        self._start_session()
        self.assertEqual(self.camera.animal, "600")
        self.assertEqual(self.session._manifest.animal, "600")

    # ------------------------------ reload at arm (ADR-0248)
    def _roster_file(self, records):
        return _write_roster(self.phase3._roster_path, records)

    def _use_tab(self):
        """Open Edit this session on the current selection."""
        self.phase3._edit_session()

    def _liquid_in_the_line(self, liquid):
        self.session.reward_declaration().set(valve_liquids.default_grid(liquid))

    def test_roster_reloaded_at_preview_not_mid_recording(self):
        self._roster_file([{"id": "600", "daily_water_ml": 9, "high_tone_is_left": False}])
        self._prepare()
        plan = self.phase3._preview.current
        self.assertEqual(plan.proposed.daily_water_ml, 9)
        self._start_at(0)
        self.assertFalse(self.phase3._log.cfg.high_tone_is_left)
        self._roster_file([{"id": "600", "daily_water_ml": 7, "high_tone_is_left": True}])
        with mock.patch("tmaze.core.session.session_plan.prepare_pair") as prepare:
            self._prepare()
        prepare.assert_not_called()
        self.assertIs(self.phase3._prepared, plan)
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 9)
        self._stop_and_settle()
        self._prepare()
        self._start_at(1)
        self.assertEqual(self.phase3._prepared.proposed.daily_water_ml, 7)
        self.assertTrue(self.phase3._log.cfg.high_tone_is_left)

    def test_missing_corrupt_or_retired_roster_never_reuses_a_good_preview(self):
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)
        path = self.phase3._roster_path
        for bad in (None, "{oops", '{"animals":[]}', '{"animals":[{"id":"600","active":false}]}'):
            with self.subTest(contents=bad):
                if bad is None:
                    path.unlink()
                else:
                    path.write_text(bad, encoding="utf-8")
                self._prepare()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertIsNone(self.phase3._preview.current)
                self.assertIsNone(self.phase3._prepared)
        self._roster_file([{"id": "600"}])
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)

    def test_changed_roster_blocks_start_until_refresh(self):
        self._prepare()
        self._roster_file([{"id": "600", "daily_water_ml": 9}])
        self._assert_files_changed_refusal("animals.json")
        self.assertEqual(self._session_dirs(), [])
        self._prepare()
        self._hub()
        folder = self._start_at(0)
        self.assertEqual(self._bundle_settings_used(folder)["animal_inputs"]["daily_water_ml"], 9)

    def test_missing_bad_or_mistyped_procedure_blocks_start_until_fixed(self):
        path = self.host / "phase3.json"
        for bad in (None, b"{oops", b'{"reward":{"pulse_msx":300}}'):
            with self.subTest(contents=bad):
                if bad is None:
                    path.unlink()
                else:
                    path.write_bytes(bad)
                self._prepare()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertFalse(self.phase3._gate_open())
                self.assertIsNone(self.phase3._preview.current)
                self.assertEqual(path.read_bytes() if path.exists() else None, bad)
        path.write_bytes(self.cfg_bytes_at_setup)
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)

    def test_bad_procedure_during_recording_keeps_plan_and_blocks_next_start(self):
        self._prepare()
        frozen = self.phase3._preview.current
        folder = self._start_at(0)
        path = self.host / "phase3.json"
        path.write_text("{oops", encoding="utf-8")
        self.phase3._refresh_preview()
        path.unlink()
        self._prepare()
        self.assertIs(self.phase3._prepared, frozen)
        self.assertTrue(self.phase3._gate_open())
        self._run_correct_trial()
        self._stop_and_settle()
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)
        self.assertEqual(Path(folder, "config", "phase3.json").read_bytes(), self.cfg_bytes_at_setup)
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        shutil.copyfile(Path(folder, "config", "phase3.json"), path)
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)

    def test_start_uses_the_latest_disk_copy_and_freezes_the_recorded_limit(self):
        _change_config(self.phase3, session_cap={"max_minutes": 30})
        self._prepare()
        folder = self._start_at(0)
        _change_config(self.phase3, session_cap={"max_minutes": 45})
        self.phase3._refresh_preview()
        self.assertEqual(self.phase3.resolved_session_cap()["max_minutes"], 30)
        self.assertEqual(self._bundle_phase3(folder)["session_cap"]["max_minutes"], 30)
        self._stop_and_settle()
        self._prepare()
        self.assertEqual(self.phase3.resolved_session_cap()["max_minutes"], 45)

    def test_missing_or_muted_tone_blocks_start_without_using_cached_levels(self):
        path = self.host / "cue_calibration.json"
        original = path.read_bytes()
        for gain in (None, 0):
            with self.subTest(gain=gain):
                cal = json.loads(original)
                if gain is None:
                    del cal["gain_pct"]["4000"]
                else:
                    cal["gain_pct"]["4000"] = gain
                path.write_text(json.dumps(cal), encoding="utf-8")
                self._prepare()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertIsNone(self.phase3._preview.current)
                self.assertIn("4000 Hz", self._last_error())
                if gain == 0:
                    self.assertIn("muted", self._last_error())
        path.write_bytes(original)
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)

    def test_muted_am_noise_blocks_start_even_with_calibrated_tones(self):
        _change_config(self.phase3, cue={"stimulus": "am_noise"})
        self.phase3._fw_proto = 13
        path = self.host / "cue_calibration.json"
        cal = json.loads(path.read_bytes())
        cal["noise_gain_pct"] = 0
        path.write_text(json.dumps(cal), encoding="utf-8")
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("AM noise is muted", self._last_error())

    def test_tone_commands_and_evidence_use_prepared_pitch_and_gain(self):
        path = self.host / "cue_calibration.json"
        cal = {"gain_pct": {"4000": 19, "8000": 37},
               "commanded_hz": {"4000": 4010, "8000": 7990}}
        path.write_text(json.dumps(cal), encoding="utf-8")
        sends = self._record_sends()
        self._prepare()
        folder = self._start_at(0)
        # An unrelated calibration change must not reach a running session.
        path.write_text("{}", encoding="utf-8")
        self._run_correct_trial()
        [cue] = [cmd for cmd in sends if cmd.startswith("CUE_ON,CHOICE,")]
        hz = "8000" if self.phase3._seq.choice_cue(0) == "HIGH" else "4000"
        self.assertEqual(cue, f"CUE_ON,CHOICE,{cal['commanded_hz'][hz]},{cal['gain_pct'][hz]}")
        record = self._bundle_settings_used(folder)
        self.assertEqual(record["levels"][hz], {k: v[hz] for k, v in cal.items()})
        self.assertEqual(json.loads(Path(folder, "config", path.name).read_bytes()), cal)

    def test_roster_saved_again_unchanged_does_not_block_start(self):
        roster = [{"id": "600", "reward_ul": 70.0}]
        self._roster_file(roster)
        self._prepare()
        self._roster_file(roster)                    # same bytes, newer time
        self.assertFalse(self.phase3.start_checks().problem)
        self._start_session()
        self.assertIsNotNone(self.session._manifest)

    def test_rat_added_to_the_roster_before_preview_is_recognised_at_start(self):
        self._roster_file([{"id": "700", "aliases": ["Rat 700"]}])
        # One shared Animal ID box (ADR-0053): both tabs read it.
        self.session._animal_id = lambda: "Rat 700"
        self.phase3._animal_id = lambda: "Rat 700"
        self.phase3.selection_changed()
        self._prepare()
        self._start_session()
        self.assertEqual(self.session._manifest.animal, "700")
        self.assertNotIn("not in registry", self.session._status_var.get())

    def test_end_anchor_is_stamped_before_the_camera_close_wait(self):
        """Stop's wait for the video to close (ADR-0240) must not push the
        session end later than the moment Stop was pressed."""
        self._prepare()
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
        self._roster_file(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}])

    def _select(self, animal):
        self.box = animal
        self.phase3.selection_changed()

    def _header(self, session_dir):
        sid = os.path.basename(session_dir)
        path = os.path.join(session_dir, "task", f"phase3_{sid}.csv")
        with open(path, encoding="utf-8") as fh:
            return fh.readline()

    def _first_session_then_next_rat(self):
        self._two_rats()
        self._prepare()
        first = self._start_session()
        self.session._stop_session()
        self._settle()
        self._select("601")
        return first

    def test_changing_rat_without_refresh_is_refused(self):
        self._two_rats()
        self._prepare()
        self.box = "601"  # the selection callback has not run
        before = sorted(os.listdir(self.recordings))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(sorted(os.listdir(self.recordings)), before)
        self.assertIn("review", self.session._status_var.get().lower())

    def _hub(self):
        self._feed(RatState(zone=HUB, valid=True, confidence=1.0))

    def test_next_rat_after_a_new_preview_starts_under_its_own_name(self):
        self._first_session_then_next_rat()
        old_log = self.phase3._log
        self.phase3._refresh_preview()
        self._hub()
        self._prepare()
        self.assertEqual(self.phase3._preview.current.proposed.selection.animal, "601")
        second = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNot(self.phase3._log, old_log)          # a fresh run
        self.assertEqual(self.session._manifest.animal, "601")
        self.assertIn("animal=601 ", self._header(second))

    def test_wrong_rat_cannot_start_with_tracking_off(self):
        self._two_rats()
        self._prepare()
        self.box = "601"
        self.camera.tracking = False
        self._hub()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self._session_dirs(), [])
        self.assertIn("review", self.session._status_var.get().lower())

    def test_selection_between_preview_and_first_frame_cannot_transfer_a_plan(self):
        self._two_rats()
        self._roster_file([{"id": "600", "daily_water_ml": 8},
                           {"id": "601", "daily_water_ml": 9}])
        self.phase3._mode = "FREEROAM"
        self._prepare()
        self.assertEqual(self.phase3._preview.current.proposed.daily_water_ml, 8)
        self.assertIsNone(self.phase3._log)
        self.box = "601"
        self.camera.tracking = True
        self._hub()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self._session_dirs(), [])
        self._prepare()
        self._hub()
        self._start_at(0)
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 9)

    def test_next_animal_can_start_while_tracking_is_off(self):
        self._first_session_then_next_rat()
        old_log = self.phase3._log
        self.camera.tracking = False
        second = self._start_at(1)
        self.assertIsNone(self.session.command_permission())
        self.assertIsNot(self.phase3._log, old_log)
        self.camera.tracking = True
        self._hub()
        self.assertIsNotNone(self.session.command_permission())
        self.assertEqual(self.phase3._reopen_resumes, 0)
        self.assertIn("animal=601 ", self._header(second))

    def test_first_start_is_for_the_rat_in_the_box(self):
        self._two_rats()
        self._select("601")
        self.phase3._mode = "FREEROAM"
        self._prepare()
        self._hub()
        self.assertIsNone(self.phase3._log)
        self.assertIsNone(self.phase3.command_permission())
        session_dir = self._start_session()
        self.assertTrue(self.session.is_active())
        self.camera.tracking = True
        self._hub()
        self.assertEqual(self.phase3._reopen_resumes, 0)
        self.assertIn("animal=601 ", self._header(session_dir))

    def test_a_blank_box_cannot_prepare_a_run(self):
        self._two_rats()
        self._select("")
        self._prepare()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.phase3._prepared)
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self._session_dirs(), [])
        self._select("600")
        self._start_at(0)

    def test_same_rat_repeat_gets_new_files_without_an_intermediate_step(self):
        self._prepare()
        first = self._start_at(0)
        self._run_correct_trial()
        self._stop_and_settle()
        before = self._tree(first)
        second = self._start_at(1)
        self.assertEqual(self.phase3._task.index, 0)
        self.assertEqual(self.phase3._reward_pulses, 0)
        self._stop_and_settle()
        self.assertNotEqual(first, second)
        self.assertEqual(self._tree(first), before)

    def _next_session(self, box, second):
        """Stop, set the box and check the preview, then Start; return the new
        session folder."""
        self.session._stop_session()
        self._settle()
        self.phase3._refresh_preview()
        self._hub()
        self._select(box)
        self._prepare()
        return self._start_at(second)

    def test_a_later_start_names_the_rats_earlier_sessions_today(self):
        """docs/decisions/0285 (owner, 2026-12-14): an information-only note
        names every earlier Phase 3 session of the same rat today, with
        another rat in between; another rat gets no note about it."""
        self._two_rats()
        self._prepare()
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

    # ------------------------------ firmware-clock echoes (ADR-0165)
    def test_apply_routes_firmware_echoes_to_the_actuation_thread(self):
        """The serial-thread apply() must route a CHOICE cue-on echo to the
        actuation thread (the sole log writer), carrying the firmware ms; a
        RETURN cue echo must NOT feed the choice-cue stamp. Valve echoes are
        the session ledger's, never Phase 3's own (docs/decisions/0307)."""
        captured = []
        self.phase3._enqueue_act = captured.append
        self.phase3.apply(protocol.classify("12100,CUE,ON,CHOICE,4000"))
        self.phase3.apply(protocol.classify("12550,SOL,2,1"))
        self.phase3.apply(protocol.classify("13000,REWARD,CENTER,500"))
        self.phase3.apply(protocol.classify("13500,CUE,ON,RETURN,8000"))
        # An AM-noise echo also carries its noise seed (docs/decisions/0222).
        self.phase3.apply(protocol.classify("14000,CUE,ON,CHOICE,2.5,100,AM,77"))
        # The fourth element is the host receive time (None for an unstamped line).
        self.assertIn(("cue_ack", 12100, None, None), captured)
        self.assertEqual([c for c in captured if c[0] == "reward_ack"], [])
        # A RETURN cue echo feeds the return-cue stamp, not the choice one.
        self.assertIn(("return_cue_ack", 13500, None, None), captured)
        self.assertNotIn(("cue_ack", 13500, None, None), captured)
        self.assertIn(("cue_ack", 14000, 77, None), captured)

    def test_only_the_primes_own_echo_stamps_it(self):
        """A drain/rinse echo, another valve's or another width's echo never
        stamps reward_cmd_fw_ms (docs/decisions/0256, 0307); the prime's own
        SOL echo does, and a later top-up echo does not overwrite it."""
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        self.session._dispatcher = self.phase3._dispatcher = disp
        self._prepare()
        self._start_at(0)
        self._run_correct_trial(return_home=False)
        task = [r for r in self.session._ledger.rows() if r.source == "task"]
        self.assertEqual(len(task), 1)
        prime = task[0]
        port, ms = prime.port, prime.pulse_ms
        for line in (f"20000,SOL,{port},3,{ms}", f"20100,SOL,{port},4,{ms}",
                     f"20200,SOL,{port},0,{ms}", f"20300,SOL,{port},1,{ms + 1}"):
            self.session.apply(protocol.classify(line))
        self._settle()
        self.assertIsNone(self.phase3._log._rows[0].reward_cmd_fw_ms)
        self.session.apply(protocol.classify(f"21000,SOL,{port},1,{ms}"))
        self.session.apply(protocol.classify(f"21000,REWARD,{port},MANUAL,{ms}"))
        self._settle()
        self.assertEqual(self.phase3._log._rows[0].reward_cmd_fw_ms, "21000")
        self.assertEqual(prime.ack, "acknowledged")
        self.session.apply(protocol.classify(f"22000,SOL,{port},1,{ms}"))
        self._settle()
        self.assertEqual(self.phase3._log._rows[0].reward_cmd_fw_ms, "21000")

    def test_firmware_echoes_stamp_the_trial_fw_ms_cells(self):
        """End of the wiring: the actuation thread binds the echo ms to the pending
        trial's choice_cue_on_fw_ms / reward_cmd_fw_ms (docs/decisions/0165)."""
        self._prepare()
        self._start_at(0)
        self._run_a_trial()                        # arms; a log now exists
        # The CHOICE cue, prime, and RETURN cue were commanded for trial 0.
        self.phase3._pending_cue_acks = [(0, self.phase3._log.attempt_of(0), 0.0)]
        self.phase3._pending_return_cue_acks = [(0, self.phase3._log.attempt_of(0), 0.0)]
        self.phase3._process_act_item(("cue_ack", 12100), self.phase3._act_snapshot)
        self.phase3._process_act_item(("reward_ack", 0, self.phase3._log.attempt_of(0),
                                       12550), self.phase3._act_snapshot)
        self.phase3._process_act_item(("return_cue_ack", 12800),
                                      self.phase3._act_snapshot)
        row0 = self.phase3._log._rows[0]
        self.assertEqual(row0.choice_cue_on_fw_ms, "12100")
        self.assertEqual(row0.reward_cmd_fw_ms, "12550")
        self.assertEqual(row0.return_cue_on_fw_ms, "12800")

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

    def test_session_reward_edit_changes_only_the_run_and_its_evidence(self):
        p = self.phase3
        before = self._tree(self.host)
        self._use_tab()
        p._reward_ul_var.set("50")
        p._refresh_preview()
        preview = p._preview.current
        comparison = preview.comparison()
        self.assertEqual([r["value"] for r in comparison["reward.reward_ul"]], [70, 50])
        self.assertEqual([r["value"] for r in comparison["reward.pulse_ms"]], [365, 275])
        self.session._trainer_var.set("RJ")
        sends = self._record_sends()
        self._prepare()
        folder = self._start_at(0)
        self.assertEqual(p._prepared, preview)
        self._run_correct_trial()
        self.assertIn("R21,275", sends)
        self.assertIn("reward_pulse_ms=275", p._log.render_csv())
        self.assertEqual(self.session._manifest.provenance["reward_policy"]["pulse_ms"], 275)
        record = self._bundle_settings_used(folder)
        self.assertEqual((record["schema_version"], record["settings_from"]), (3, "plan"))
        self.assertEqual(record["edits"], {"reward.reward_ul": 50})
        self.assertEqual(record["settings"], preview.proposed.values()["settings"])
        used = self._by_setting(record["settings"])
        self.assertEqual(used["reward.reward_ul"], (50, "session"))
        self.assertEqual(used["reward.pulse_ms"], (275, "reward_calibration.csv"))
        self.assertEqual(used["sequence.high_tone_is_left"], (True, "animals.json"))
        self.assertEqual(used["sequence.max_trials"][1], "phase3.json")
        self.assertNotIn("sequence.seed", used)
        self.assertTrue(any(r.get("in_effect") is False for r in record["settings"]))
        for name, data in preview.proposed.inputs:
            self.assertEqual(Path(folder, "config", name).read_bytes(), data)
        self.assertFalse(Path(folder, "config", "animals.json").exists())
        self.assertEqual(self._tree(self.host), before)
        self.assertFalse(Path(self.recordings, "session_meta_test.json").exists())
        self.assertEqual(json.loads(Path(self.prefs_file).read_bytes())["trainer"], "RJ")
        self._stop_and_settle()
        self._prepare()
        self._start_at(1)
        self.assertEqual(p._prepared.proposed.values()["edits"], {})
        self.assertEqual(p._act_snapshot.reward_pulse_ms, 365)

    def test_start_writes_session_labels_to_manifest_and_meta(self):
        """docs/decisions/0244: both files carry the same five labels; today
        every session is a Phase 3 task session."""
        self._prepare()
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
        self.assertEqual(manifest["schema_version"], 7)
        self.assertEqual(meta["schema_version"], 2)

    def test_bundle_carries_live_cue_generator_and_debias_values(self):
        """Only fields the operator changed get the session source."""
        from tmaze.core.phase3.trial_sequence import GEN_DEBIAS_BLOCKS
        self._use_tab()
        self.phase3._return_var.set(False)
        self.phase3._up_stem_var.set(False)
        self.phase3._gen_var.set(GEN_DEBIAS_BLOCKS)
        self.phase3._db_window_var.set("12")
        self._prepare()
        used = self._by_setting(self._bundle_settings_used(
            self._start_session())["settings"])
        self.assertEqual(used["cue.return_enabled"], (False, "session"))
        self.assertEqual(used["cue.require_up_stem"], (False, "session"))
        self.assertEqual(used["sequence.generator"], (GEN_DEBIAS_BLOCKS, "session"))
        self.assertEqual(used["sequence.debias_blocks.window"], (12, "session"))

    def test_bundle_records_a_per_animal_cue_mapping(self):
        """A per-animal cue mapping (animals.json) overrides phase3.json for the
        run, so the bundle's settings record lists it with its source, and its
        phase3.json keeps the file's own value (docs/decisions/0277)."""
        self._roster_file(
            [{"id": "600", "high_tone_is_left": False}])
        self._prepare()
        session_dir = self._start_session()
        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertEqual(used["sequence.high_tone_is_left"],
                         (False, "animals.json"))
        self.assertIs(
            self._bundle_phase3(session_dir)["sequence"]["high_tone_is_left"],
            True)

    def test_an_invalid_session_edit_refuses_start(self):
        self._use_tab()
        self.phase3._db_window_var.set("2")
        self.phase3._db_min_errors_var.set("9")     # > window -> invalid
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.phase3._prepared)
        self.assertIn("window", self._last_error())

    def test_an_unreadable_reward_edit_cannot_fall_back_to_the_procedure(self):
        self._use_tab()
        self.phase3._reward_ul_var.set("")
        self._prepare()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.phase3._prepared)
        self.session._start_session()
        self.assertEqual(self._session_dirs(), [])
        self._assert_host_config_untouched()

    def test_phase3_reward_backstop_comes_from_phase3_json(self):
        """Phase 3's minimum gap between rewards is its own phase3.json value,
        published for the actuation thread, not the Rules tab's setting."""
        _change_config(self.phase3, reward={"min_interval_ms": 250})
        self._prepare()
        self._start_at(0)
        self.assertEqual(self.phase3._act_snapshot.reward_min_interval_ms, 250)

    def test_rig_note_during_a_session_lands_on_its_timeline(self):
        """docs/decisions/0235: the Rig note popup gets the running session id,
        and a saved note is marked on that session's notes as auto:rig_note."""
        import unittest.mock as mock
        from tmaze.core.records.rig_log import RigNote
        from tmaze.core.session import session_notes
        self._prepare()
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
        """The measured width wins over the procedure's old valve duration."""
        self._roster_file(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70.0}])
        self._prepare()
        session_dir = self._start_session()

        used = self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])
        self.assertEqual(used["reward.pulse_ms"], (365, "reward_calibration.csv"))
        self.assertEqual(used["reward.reward_ul"], (70, "phase3.json"))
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
                       f"manual_pulses_{sid}.csv", f"deliveries_{sid}.csv"])

    # --------------------------------------------------------------- tests
    def test_pre_start_movement_creates_no_orphan_file(self):
        self._prepare()
        self._run_a_trial()
        self.assertIsNone(self.phase3.current_log_path())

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
        self._prepare()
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

    def test_preview_cannot_run_or_carry_trials_into_a_recording(self):
        sends = self._record_sends()
        self._prepare()
        self.assertFalse(hasattr(self.phase3, "_enable_var"))
        self.assertFalse(hasattr(self.phase3, "arm"))
        self._run_full_trial("left")
        self._run_full_trial("right")
        self.assertEqual(sends, [])
        self.assertIsNone(self.phase3.current_log_path())
        self.assertIsNone(self.phase3.current_excursion_path())
        self.assertIsNone(self.phase3._task)
        folder = self._start_at(0)
        self.assertEqual(self.phase3._task.index, 0)
        self.assertEqual(self.phase3._reward_pulses, 0)
        with self.assertRaises(RuntimeError):
            self.phase3.set_session_context("other", self.recordings)
        self._run_correct_trial()
        self._stop_and_settle()
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_start_stamps_canonical_session_t0_into_the_header(self):
        """ADR-0124: Start Session hands the manifest t0 to Phase 3, and the writer
        stamps it into the header so the trial file self-anchors to the one shared
        instant every stream uses."""
        self._prepare()
        self._run_a_trial()                        # arms (no t0 known yet)
        self._start_session()                      # Start stamps t0

        t0_iso = self.session._manifest.t0["iso"]
        with open(self.phase3.current_log_path(), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(f"session_t0_iso={t0_iso}", text)

    def test_second_session_does_not_inherit_the_first_ones_file(self):
        """The observed 600_20260727_134317 failure: tracking is toggled between
        animals. The recordings must have distinct files."""
        self._prepare()
        self._run_a_trial()
        dir_a = self._start_at(0)
        self._run_a_trial()
        self.session._resolve_paths(reschedule=False)
        self.session._stop_session()
        self._settle()

        # Gate closes and reopens (the operator restarts tracking for the next
        # rat). The next folder must not depend on this toggle.
        self.phase3._refresh_preview()
        self.camera.tracking = False
        self._run_a_trial()
        self.camera.tracking = True
        self._prepare()
        self._run_a_trial()
        self.assertIsNone(
            self.phase3.current_log_path(),
            "preview after Stop keeps the plan in memory (no orphan, no write "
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
        self._prepare()
        self._start_session()
        self._run_a_trial()
        self.session._resolve_paths(reschedule=False)

        # Hold the live log OBJECT: a RESUME keeps it; a new preview (the bug) replaces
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

    def test_tracking_flicker_during_preview_never_creates_a_run(self):
        self._prepare()
        for on in (True, False, True):
            self.camera.tracking = on
            self._hub()
            self.assertIsNone(self.phase3._task)
            self.assertIsNone(self.phase3.command_permission())

    def test_return_cue_is_fixed_for_the_run(self):
        """Even a late change to the field cannot change the running ribbon."""
        self._use_tab()
        self.phase3._return_var.set(True)
        self._prepare()
        self._start_at(0)
        self._run_a_trial()
        self.assertTrue(self.phase3.published_state().return_enabled)
        self.phase3._return_var.set(False)
        self._run_a_trial()
        self.assertTrue(self.phase3.published_state().return_enabled)

    def test_disk_write_failure_is_surfaced_and_clears_on_recovery(self):
        """ADR-0121: a failed atomic write of the trial CSV is no longer swallowed
        - it is recorded per-file and surfaced loudly in the status line, then
        cleared once a later write succeeds."""
        import unittest.mock as mock

        self._prepare()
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
        self._prepare()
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

        self._prepare()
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

        self._prepare()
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
        self._prepare()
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

        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        _change_config(self.phase3, sequence={"max_trials": 2, "block_size": 2, "max_same_run": 0},
                       session_cap={"enabled": False})
        sends = []

        def _record_send(cmd):                 # send -> bool (docs/decisions/0173)
            sends.append(cmd)
            return True
        self.phase3._send = _record_send

        self._prepare()
        self._start_at(0)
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
        """Make the preview, trial controller and recording see one limit."""
        _change_config(self.phase3, session_cap=kw)

    def _record_sends(self):
        sends = []

        def _send(cmd):                        # send -> bool (docs/decisions/0173)
            sends.append(cmd)
            return True
        self.phase3._send = _send
        return sends

    def test_am_noise_session_blocks_on_old_firmware_then_sends_am_cues(self):
        """AM needs protocol 11+. HIGH is fast and both rates use the prepared gain."""
        sends = self._record_sends()
        _change_config(self.phase3, cue={"stimulus": "am_noise"})
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.phase3._gate_open())          # protocol unknown
        self.assertIn("reflash", self._last_error())
        self.phase3.apply(protocol.classify("0,PROTO,10"))
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.phase3._gate_open())          # too old
        self.phase3.apply(protocol.classify("0,PROTO,11"))
        self._prepare()
        self._start_at(0)
        self.assertTrue(self.phase3._gate_open())
        self._run_full_trial("left")
        choice = [s for s in sends if s.startswith("CUE_ON,CHOICE,")]
        self.assertTrue(choice, "expected a choice cue")
        label = self.phase3._seq.choice_cue(0)
        rate = "32" if label == "HIGH" else "2"
        self.assertEqual(choice[0], f"CUE_ON,CHOICE,{rate},46,AM")
        self.assertTrue(self.phase3.published_state().stimulus.is_am)

    def test_trial_cap_stops_cueing_and_scoring_and_is_recorded(self):
        """docs/decisions/0190: after ``max_trials`` SCORED trials since Session
        Start the task cues and scores nothing more (a soft stop), the auto-note
        fires once, the banner says CAP REACHED, and the cap is stamped into the
        trial-CSV header, the manifest provenance and the summary."""
        # Set the loaded limit so the settings rows and the manifest both
        # record two trials. Mocking only the cap left 120 in the rows.
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        events = []
        self.phase3._on_intervention = events.append
        sends = self._record_sends()

        self._prepare()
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

        self._prepare()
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

    def test_paused_time_is_not_training_time(self):
        """docs/decisions/0300/0301: Pause stops the training clock; Resume
        restarts it and a long pause does not use up the 45 minutes."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._prepare()
        self._start_session()
        p3 = self.phase3
        p3.set_paused(True)
        # Fifty minutes pass while paused (Start and Pause both move back).
        p3._clock._start -= 3000.0
        p3._clock._pause_open -= 3000.0
        self.assertLess(p3._session_elapsed_s(None), 60.0)
        self.assertGreaterEqual(p3._session_paused_s(), 3000.0)
        p3.set_paused(False)
        self.assertLess(p3._session_elapsed_s(None), 60.0)
        self.assertIsNone(p3.cap_reached())
        p3.set_paused(True)
        p3.set_paused(False)
        rec = p3.clock_record()
        self.assertEqual([p["cause"] for p in rec["pauses"]], ["operator", "operator"])
        self.assertGreaterEqual(rec["paused_s"], 3000.0)
        self.assertLess(rec["training_s"], 60.0)
        self.phase3._publish_status(p3._act_snapshot)
        self.assertIn("paused 50:", p3._status_text)

    def test_a_time_limit_fires_with_no_new_frame(self):
        """ADR-0300: the check needs only the time, not a camera frame."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._prepare()
        self._start_session()
        p3 = self.phase3
        p3._on_idle(p3._act_snapshot)
        self.assertIsNone(p3.cap_reached())
        p3._clock._start -= 45 * 60 + 5
        p3._on_idle(p3._act_snapshot)
        hit = p3.cap_reached()
        self.assertEqual((hit["reason"], hit["completed"]), ("time", 0))
        self.assertEqual(hit["elapsed_s"], 2700.0)

    def test_the_idle_check_waits_for_a_cue_and_a_pause(self):
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._prepare()
        self._start_session()
        p3 = self.phase3
        p3._clock._start -= 45 * 60 + 5
        p3._last_trip = True                      # a trip is in flight
        p3._on_idle(p3._act_snapshot)
        self.assertIsNone(p3.cap_reached())
        p3._last_trip = False
        p3.set_paused(True)                       # paused: no new decision
        p3._on_idle(p3._act_snapshot)
        self.assertIsNone(p3.cap_reached())

    def test_the_summary_saves_the_training_clock(self):
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._prepare()
        self._start_session()
        self.phase3.set_paused(True)
        self.phase3.set_paused(False)
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            clock = json.load(fh)["training_clock"]
        self.assertEqual(clock["limit"], {"max_count": 120, "max_minutes": 45.0})
        self.assertEqual(len(clock["pauses"]), 1)
        self.assertEqual(clock["pauses"][0]["cause"], "operator")
        self.assertIsNone(clock["ended_by"])
        self.assertEqual(clock["counted"], 0)

    def test_cap_counts_from_session_start_and_needs_a_session(self):
        """Movement before Start neither scores nor consumes a trial."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._prepare()
        for _ in range(3):                     # unrecorded: no cap
            self._run_full_trial("left")
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 0)
        self.assertIsNone(self.phase3.cap_reached())

        self._start_session()                  # the count restarts here
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 2)

    def test_cap_banner_clears_on_stop_but_mute_persists(self):
        """Once the cap fires, the Rig-view banner (the PUBLISHED ``cap_reached``)
        must clear at Stop. Keep the cap result without re-cueing the rat
        (docs/decisions/0192, ADR-0287).
        Asserted with NO forced republish: the task is frozen after the cap, so
        Stop itself must drop the published field (a manual _publish_state would
        mask that)."""
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        sends = self._record_sends()
        self._prepare()
        self._start_session()
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        self.assertIsNotNone(self.phase3.published_state().cap_reached)

        self.session._stop_session()
        self._settle()
        self.assertIsNone(self.phase3.command_permission())
        self.assertIsNone(self.phase3.published_state().cap_reached)  # banner clears

        n_cues = sum(1 for s in sends if s.startswith("CUE_ON,CHOICE"))
        self._run_full_trial("left")           # still silent after Stop
        self.assertEqual(sum(1 for s in sends if s.startswith("CUE_ON,CHOICE")), n_cues)
        self.assertIsNone(self.phase3.command_permission())

    def test_capped_run_does_not_mute_next_start(self):
        self._cap(enabled=True, max_trials=1, max_minutes=45)
        self._prepare()
        for n in range(2):
            self._start_at(n)
            self.assertIsNone(self.phase3.cap_reached())
            self._run_correct_trial()
            self.assertEqual(self.phase3.cap_reached()["reason"], "trials")
            self._stop_and_settle()

    def test_the_second_bundle_holds_only_its_own_trials(self):
        """docs/decisions/0285: after the next Start the new bundle's trial file
        starts at its own first trial; the earlier session's are not in it."""
        self._prepare()
        dir_a = self._start_at(0)
        self._run_full_trial("left")
        self._run_full_trial("left")
        self.session._stop_session()
        self._settle()
        self._prepare()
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
        self._roster_file(
            [{"id": "600", "daily_water_ml": 8.0, "reward_ul": 70}])
        self._prepare()
        dir_a = self._start_at(0)
        self._run_correct_trial()
        self._run_correct_trial()
        self.session._stop_session()
        self._settle()
        self._prepare()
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

    def test_tracking_toggle_after_stop_does_not_start_the_next_run(self):
        self._prepare()
        folder = self._start_at(0)
        self._run_correct_trial()
        self._stop_and_settle()
        before = self._tree(folder)
        sends = self._record_sends()
        for on in (False, True):
            self.camera.tracking = on
            self._run_full_trial("left")
        self.assertEqual(sends, [])
        self.assertEqual(self._tree(folder), before)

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

    def test_a_new_preview_after_stop_draws_a_new_seed(self):
        """A fresh preview after Stop gets its own draw, stable until Start."""
        self._prepare()
        self._start_at(0)
        seed_a = self.phase3._active_seed
        self._stop_and_settle()
        self.phase3._refresh_preview()
        seed_b = self.phase3._preview.current.schedule.state.seed
        self.assertNotEqual(seed_b, seed_a)
        self._prepare()
        self._hub()
        self._start_at(1)
        self.assertEqual(self.phase3._active_seed, seed_b)
        self.assertIn(f"seed={seed_b}", self.phase3._log.render_csv())

    def test_a_seed_pinned_after_stop_replaces_the_preview_draw(self):
        self._prepare()
        self._start_session()
        self._stop_and_settle()
        self.phase3._refresh_preview()
        _change_config(self.phase3, sequence={"seed": 12345})
        self._prepare()
        self._hub()
        self._start_at(1)
        self.assertEqual(self.phase3._active_seed, 12345)

    def test_preview_refresh_defers_a_new_seed_until_stop(self):
        self._prepare()
        self._start_session()
        seed_a = self.phase3._active_seed
        self.phase3._refresh_preview()
        self.assertEqual(self.phase3._prepared.schedule.state.seed, seed_a)
        self._stop_and_settle()
        self.phase3._refresh_preview()
        self.assertNotEqual(self.phase3._preview.current.schedule.state.seed, seed_a)

    def test_a_seed_pinned_in_phase3_json_is_kept(self):
        """A pinned seed means "same start every session"; it is not
        redrawn."""
        _change_config(self.phase3, sequence={"seed": 777})
        self._prepare()
        self._start_session()
        self._stop_and_settle()
        self._prepare()
        self._hub()
        self.assertEqual(self.phase3._active_seed, 777)

    # --------------------------------- Bench / Test Run (docs/decisions/0285)
    def _bench_on(self):
        bench_dir = os.path.join(self.recordings, "bench_tests_test")
        self.session._bench_root = lambda: bench_dir
        self.session._bench_var.set(True)

    def test_bench_run_is_left_out_of_the_next_recordings_note(self):
        self._bench_on()
        self._prepare()
        self._start_session()
        self.assertTrue(self.session._session_bench)
        self._run_full_trial("left")
        self._stop_and_settle()
        self.session._bench_var.set(False)
        self._start_at(1)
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

        self._prepare()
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

    def test_a_fresh_refresh_re_anchors_the_cap_budget(self):
        """A new run after Stop gets a fresh cap anchor and budget."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._prepare()
        self._start_at(0)
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3._cap_t0)

        self.session._stop_session()
        self._settle()
        self.assertIsNone(self.phase3._cap_t0)

        self._prepare()
        self._start_at(1)                      # anchors a FRESH budget (base re-taken)
        self.assertIsNotNone(self.phase3._cap_t0)
        self.assertIsNone(self.phase3.cap_reached())

    # ------------------------------ recording budgets (ADR-0299)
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

    def test_restarted_next_rat_does_not_inherit_the_previous_clock(self):
        """A previous cap anchor must not produce spurious cap notes for the next rat."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        events = []
        self.phase3._on_intervention = events.append
        sends = self._record_sends()
        self._first_session_then_next_rat()
        self.assertIsNone(self.phase3._cap_t0)
        self.phase3._refresh_preview()
        self._hub()
        self._prepare()
        self.assertEqual(self._cap_notes(events), [])
        self.assertIsNone(self.phase3.cap_reached())
        self._start_session()
        self.assertTrue(self.session.is_active())
        self._run_full_trial("left")
        self.assertEqual(self._n_choice_cues(sends), 1)
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)
        self.assertEqual(self._cap_notes(events), [])

    def test_next_rat_starts_with_a_new_clock(self):
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._first_session_then_next_rat()
        self.assertIsNone(self.phase3._cap_t0)
        self._start_at(1)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)
        self.assertEqual(self.phase3._task.index, 0)

    def test_start_before_tracking_on_still_caps_the_first_run(self):
        """Start pressed before tracking is on: the run that
        begins when tracking comes on must still have its limit."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self.phase3._mode = "FREEROAM"
        self.camera.tracking = False
        self.phase3._refresh_preview()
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
        self._prepare()
        self._start_at(0)
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        self.session._stop_session()
        self._settle()

    def test_same_rat_starts_with_tracking_off_after_a_cap(self):
        self._capped_first_session()
        old_log = self.phase3._log
        self.camera.tracking = False
        self._start_at(1)
        self.assertIsNone(self.session.command_permission())
        self.assertIsNot(self.phase3._log, old_log)
        self.assertIsNone(self.phase3.cap_reached())
        sends = self._record_sends()
        self.camera.tracking = True
        self._run_full_trial("left")
        self.assertEqual(self._n_choice_cues(sends), 1)

    def test_two_gate_edges_do_not_replace_the_run_or_its_budget(self):
        self._prepare()
        self._start_at(0)
        self._run_correct_trial()
        old = self.phase3._log, self.phase3._cap_t0, self.phase3._task.index
        for mode in ("FULLTASK", "FREE"):
            self.phase3.apply(protocol.classify("42,MODE," + mode))
        self._hub()
        self.assertEqual((self.phase3._log, self.phase3._cap_t0, self.phase3._task.index), old)

    def test_pre_start_movement_leaves_no_trials_in_the_new_budget(self):
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._prepare()
        self._run_full_trial("left")           # before Start: not counted
        self._start_session()
        self.assertIsNotNone(self.phase3._cap_t0)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)
        self.assertEqual(self.phase3._task.index, 0)
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)

    def test_start_anchors_cap_without_droppable_commands(self):
        """A full frame queue must not leave the recording without a limit."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._prepare()
        with mock.patch.object(self.phase3, "_enqueue_act"):
            self._start_session()
        self.assertIsNotNone(self.phase3._cap_t0)
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3._cap_t0)
        self.assertEqual(self.phase3._cap_t0, self.phase3._session_t0)
        self._run_full_trial("left")
        self.assertEqual(self.phase3.cap_reached()["completed"], 2)

    def test_restart_is_gone_and_a_stray_command_changes_nothing(self):
        """A recording is one Start to one Stop: no Restart entry point, and a
        leftover queued 'restart' neither re-arms nor opens a second file."""
        self._cap(enabled=True, max_trials=2, max_minutes=45.0)
        self._prepare()
        self._start_session()
        self._run_full_trial("left")
        for name in ("restart_session", "restart_asks_about_cap",
                     "restart_water", "_restart_session",
                     "_carry_restart_water"):
            self.assertFalse(hasattr(self.phase3, name), name)
        log, t0, base = (self.phase3._log, self.phase3._cap_t0,
                         self.phase3._task.index)
        correct = self.phase3._correct
        for stray in ("restart", "restart_keep_cap"):
            self.phase3._process_act_item(("cmd", stray),
                                          self.phase3._act_snapshot)
        self.assertIs(self.phase3._log, log)
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertEqual(self.phase3._task.index, base)
        self.assertEqual(self.phase3._correct, correct)
        task_dir = os.path.join(self.session._session_dir, "task")
        self.assertEqual(
            [n for n in os.listdir(task_dir) if "_r1" in n], [])

    def test_stop_then_start_is_the_fresh_run_with_no_run_tag(self):
        """The replacement for Restart: Stop then Start gives a fresh
        schedule, a fresh limit and an untagged file in its own recording."""
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        self._two_rats()
        self._prepare()
        self._start_at(0)
        first_dir = self.session._session_dir
        self._run_full_trial("left")
        self.assertIsNotNone(self.phase3.cap_reached())
        old_log = self.phase3._log
        self.session._stop_session()
        self._settle()
        self._prepare()
        self._hub()
        self._start_at(1)
        self.assertIsNot(self.phase3._log, old_log)
        self.assertIsNone(self.phase3.cap_reached())
        self.assertNotEqual(self.session._session_dir, first_dir)
        self._run_full_trial("left")
        self.assertEqual(self.phase3._correct + self.phase3._incorrect, 1)
        for folder in (first_dir, self.session._session_dir):
            names = os.listdir(os.path.join(folder, "task"))
            self.assertTrue(names)
            self.assertEqual([n for n in names if "_r1" in n], [])
    def test_countdown_follows_the_run_not_the_previous_rat(self):
        """The status-line countdown reads the run's own clock: none on the
        frame of a new preview, then counting from the new rat's Start."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._first_session_then_next_rat()
        self.assertIsNone(self.phase3._cap_t0)
        self.phase3._refresh_preview()
        self._hub()
        self._prepare()
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertNotIn("CAP REACHED", self.phase3._status_text)
        self.assertNotIn("cap:", self.phase3._status_text)
        self._start_session()
        self._hub()
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("cap: 0/120 \u00b7 0:0", self.phase3._status_text)

    def test_same_rat_restarted_after_stop_gets_a_fresh_clock(self):
        """docs/decisions/0285 (supersedes ADR-0198's carried clock): the same
        rat recorded again after Stop runs on a clock taken at its own Start."""
        self._cap(enabled=True, max_trials=120, max_minutes=45.0)
        self._two_rats()
        self._prepare()
        self._start_at(0)
        self._run_full_trial("left")
        self._age_cap_anchor(40 * 60)          # 5 min left on the first clock
        t0_a = self.phase3._cap_t0
        self.session._stop_session()
        self._settle()
        self._prepare()
        self._hub()
        self._start_at(1)                      # same rat, after a new preview
        self.assertNotEqual(self.phase3._cap_t0, t0_a)
        self.assertLess(self.phase3._session_elapsed_s(None), 60.0)
        self._run_full_trial("left")
        self.assertIsNone(self.phase3.cap_reached())

    def test_tracking_loss_during_recording_keeps_the_clock(self):
        """Reopening the same recording preserves its budget and count."""
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._prepare()
        self._start_session()
        self._run_full_trial("left")
        t0, base = self.phase3._cap_t0, self.phase3._task.index
        self.camera.tracking = False
        self._hub()
        self.camera.tracking = True
        self._hub()
        self.assertEqual(self.phase3._cap_t0, t0)
        self.assertEqual(self.phase3._task.index, base)
        self._run_full_trial("left")
        self._run_full_trial("left")
        hit = self.phase3.cap_reached()
        self.assertIsNotNone(hit)
        self.assertEqual(hit["completed"], 3)

    # ------------------------------------ prepared experimental reward (ADR-0289)
    def _last_error(self):
        import tkinter.messagebox as mb
        return self.phase3._problem or self.phase3.start_checks().problem or mb.showwarning.call_args.args[1]

    def test_daily_target_measures_supplement_but_never_sizes_the_reward(self):
        self._roster_file([{"id": "600", "daily_water_ml": 8}])
        self._cap(enabled=True, max_trials=90)
        self._prepare()
        folder = self._start_at(0)
        self.assertEqual(self.phase3._task.cfg.reward_pulse_ms, 365)
        self.assertEqual(self.session._manifest.provenance["reward_policy"],
                         {"pulse_ms": 365, "source": "reward_calibration.csv",
                          "daily_water_ml": 8, "reward_ul": 70})
        self.assertIn("reward_pulse_source=reward_calibration.csv", self.phase3._log.render_csv())
        self.phase3._reward_ul = 5500
        self.assertEqual(self.phase3.water_target()["supplement_ml"], 2.5)
        self._stop_and_settle()
        self.assertEqual(self._summary_of(folder)["water_target"]["supplement_ml"], 2.5)
        self._roster_file([{"id": "600"}])
        self._prepare()
        self.assertIsNone(self.phase3.water_target())
        self.assertEqual(self.phase3._task.cfg.reward_pulse_ms, 365)

    def test_missing_protocol_volume_cannot_use_roster_target_or_old_duration(self):
        _change_config(self.phase3, reward={"reward_ul": None, "pulse_ms": 470})
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_ul", self._last_error())

    def test_roster_conflict_is_not_a_session_override(self):
        self._roster_file([{"id": "600", "reward_ul": 60}])
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("Roster reward differs", self._last_error())
        _change_config(self.phase3, reward={"reward_ul": 60})
        self._prepare()
        self._start_at(0)
        self.assertEqual(self.phase3.resolved_reward_policy()["reward_ul"], 60)
        self.assertLess(self.phase3._act_snapshot.reward_pulse_ms, 365)

    def test_raw_declaration_must_match_even_if_dispatcher_has_a_default(self):
        # An unclear remembered choice leaves center R2 empty (ADR-0306).
        for invalid in ("", "sucrose", "water", "juice"):
            with self.subTest(liquid=invalid):
                self._liquid_in_the_line(invalid)
                self._prepare()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertIsNone(self.phase3._prepared)
        self._liquid_in_the_line("10% sucrose")
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)

    def test_valve_grid_reaches_preview_bundle_and_readout(self):
        """docs/decisions/0306: only center R2 feeds Phase 3; R1/R3 are
        recorded but do not change the plan; the readout names the task valve."""
        from tmaze.ui.valve_liquids_view import LiquidsReadout
        liquids = self.session.reward_declaration()
        grid = valve_liquids.default_grid("10% sucrose").with_cell("center", "R1", "water")
        liquids.set(grid)
        self._prepare()
        shown = self.phase3._preview.current
        self.assertEqual(shown.proposed.values()["loaded"], {"2": "10% sucrose"})
        readout = LiquidsReadout(self.root, liquids, self.phase3.reward_valves,
                                 measured=lambda: {("center", "R2", "sucrose_10pct")})
        self.addCleanup(readout.close)
        self.assertEqual(readout.text.get(), "Task reward: center R2 · 10% sucrose · "
                                             "calibrated (+1 other loaded valve)")
        liquids.set(grid.with_cell("center", "R2", None))
        self.assertIn("not ready", readout.text.get())
        self.assertIsNone(self.phase3._preview.current)
        liquids.set(grid)
        self._prepare()
        folder = self._start_at(0)
        with open(os.path.join(folder, "config", valve_liquids.FILENAME), encoding="utf-8") as fh:
            self.assertEqual(valve_liquids.parse(fh.read()), (grid, ["center"]))
        self.session._stop_session()
        from tmaze.core.session import bundle_audit
        from tmaze.core.session.bundle_audit_inputs import load_inputs
        audit = bundle_audit.audit_bundle(load_inputs(folder))
        self.assertEqual([i.key for i in audit.issues if i.check == "valves"], [])
        self.assertNotIn("valves", audit.not_checked)

    def test_liquids_dialog_saves_to_this_pc_and_refuses_while_recording(self):
        from tmaze import paths
        from tmaze.ui.valve_liquids_view import LiquidsDialog
        liquids = self.session.reward_declaration()
        dialog = LiquidsDialog(self.root, liquids, measured=lambda: set())
        dialog.vars[("center", "R2")].set("water")
        dialog.vars[("right", "R3")].set("10% sucrose")
        self.assertTrue(dialog.save())
        expected = valve_liquids.ValveLiquids({("center", "R2"): "water",
                                               ("right", "R3"): "sucrose_10pct"})
        self.assertEqual(liquids.get(), expected)
        prefs = paths.read_prefs()
        self.assertEqual(valve_liquids.from_prefs(prefs), expected)
        self.assertEqual(prefs["reward_type"], "water")
        self._liquid_in_the_line("10% sucrose")
        self._prepare()
        self._start_at(0)
        dialog = LiquidsDialog(self.root, liquids, measured=lambda: set())
        dialog.vars[("center", "R2")].set("water")
        with mock.patch("tmaze.ui.valve_liquids_view.messagebox.showinfo") as info:
            self.assertFalse(dialog.save())
        info.assert_called_once()
        self.assertEqual(liquids.get(), valve_liquids.default_grid("10% sucrose"))
        dialog.win.destroy()

    def test_water_seed_point_is_not_a_measured_curve(self):
        cfg = json.loads(self.cfg_bytes_at_setup)
        cfg["reward_liquid"] = "water"
        (self.host / "phase3.json").write_text(json.dumps(cfg), encoding="utf-8")
        self._liquid_in_the_line("water")
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("no measured curve for water", self._last_error())

    def test_missing_or_malformed_curve_cannot_use_previous_calibration(self):
        path = self.host / "reward_calibration.csv"
        original = path.read_bytes()
        self._prepare()
        self.assertIsNotNone(self.phase3.start_checks().prepared)
        path.unlink()
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn(path.name, self._last_error())
        path.write_bytes(original + b"\ncenter,water,3OO,60,10,600,2026-12-05,XX,typo\n")
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_calibration.csv row", self._last_error())

    def test_nonpositive_width_refused_until_volume_can_be_delivered(self):
        path = self.host / "reward_calibration.csv"
        path.write_text(
            "# schema_version=1\n"
            "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
            "center,sucrose_10pct,50,20,10,200,2026-08-11,RJ,\n"
            "center,sucrose_10pct,100,25,10,250,2026-08-11,RJ,\n", encoding="utf-8")
        self._use_tab()
        self.phase3._reward_ul_var.set("10")
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("No positive valve time", self._last_error())
        self.phase3._reward_ul_var.set("22")
        self._prepare()
        self._start_at(0)
        self.assertEqual(self.phase3._act_snapshot.reward_pulse_ms, 70)

    def test_recalibration_blocks_start_and_changes_width_only_at_fresh_start(self):
        path = self.host / "reward_calibration.csv"
        original = path.read_bytes()
        sends = self._record_sends()
        self._prepare()
        path.write_text(
            "# schema_version=1\n"
            "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
            "center,sucrose_10pct,200,50,10,500,2026-12-15,RJ,\n"
            "center,sucrose_10pct,300,90,10,900,2026-12-15,RJ,\n", encoding="utf-8")
        self._assert_files_changed_refusal(path.name)
        self.assertIsNone(self.phase3.command_permission())
        self._prepare()
        self._hub()
        folder = self._start_at(0)
        self.assertEqual(Path(folder, "config", path.name).read_bytes(), path.read_bytes())
        path.write_bytes(original)
        self._prepare()
        self._hub()
        self._run_correct_trial()
        self.assertIn("R21,250", sends)
        self.assertEqual(self.phase3._reward_ul, 70)
        self._stop_and_settle()
        self.assertEqual(self._summary_of(folder)["estimated_water"]["ul"], 70)
        self._prepare()
        self._start_at(1)
        self.assertEqual(self.phase3._act_snapshot.reward_pulse_ms, 365)

    def test_cap_note_carries_the_water_target(self):
        self._cap(enabled=True, max_trials=1, max_minutes=45.0)
        self._roster_file(
            [{"id": "600", "daily_water_ml": 8.0}])
        events = []
        self.phase3._on_intervention = events.append
        self._prepare()
        self._start_session()
        self._run_full_trial("left")
        caps = [e for e in events if e["tag"] == AUTO_CAP_REACHED]
        self.assertEqual(len(caps), 1)
        self.assertIn("of 8.0 mL target (this session only; shortfall",
                      caps[0]["text"])
        self.assertEqual(caps[0]["water_target"]["daily_water_ml"], 8.0)

    def test_disabled_cap_never_fires(self):
        self._cap(enabled=False, max_trials=1, max_minutes=45.0)
        self._prepare()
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
        _change_config(self.phase3, sequence={"max_trials": 40, "probe_blocks": {
            "enabled": True, "block_len": 2, "windows": [[1, 1]]}})
        self._cap(enabled=True, max_trials=3, max_minutes=45.0)
        self._prepare()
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
        self._prepare()
        self._start_at(0)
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
        self._prepare()                       # choice cue enabled by default
        self._start_at(0)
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
        self._prepare()                       # choice cue enabled by default
        self._start_at(0)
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
        self._prepare()
        self._start_at(0)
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

    def test_a_stray_repeat_or_back_command_changes_nothing(self):
        """Repeat and Back were removed (docs/decisions/0304, 0305): a command
        still queued under either name is ignored."""
        self._prepare()
        self._start_at(0)
        self._run_a_trial()
        before = (self.phase3._task.index, list(self.phase3._log._archive))
        self.phase3._publish_snapshot()
        for name in ("repeat", "back"):
            self.phase3._process_command(name, self.phase3._act_snapshot)
        self.assertEqual((self.phase3._task.index, list(self.phase3._log._archive)),
                         before)

    @staticmethod
    def _wire(sent=None):
        def send(cmd, may_send=None):
            if may_send is not None and not may_send():
                return False
            if sent is not None:
                sent.append(cmd)
            return True
        return send

    def test_operator_rewards_reach_the_summary_on_their_own_valves(self):
        """The manual-water chain past the solenoid button: each press carries
        its own valve's liquid and volume from the grid and calibration frozen
        at Start. An uncalibrated valve is greyed out until allowed, then
        counted with an unknown volume - never estimated on the center's curve
        (DC05c-MANUAL-LIQUID, docs/decisions/0307)."""
        from tmaze.core.reward import deliveries
        self._prepare()
        self._start_session()
        sent = []
        book = self.session._ledger.book
        self.assertTrue(book.calibrated(2, 1))
        self.assertFalse(book.calibrated(0, 1))      # left R2 holds nothing
        self.assertTrue(self.session.valve_blocked(0, 1))
        self.assertFalse(self.session.valve_blocked(0, 3))   # drain is never blocked
        self.assertIn("uncalibrated", self.session.operator_press(
            0, 1, 300, send=self._wire(sent)))
        self.assertEqual(sent, [])
        self.assertEqual(self.session.operator_press(2, 1, 300, send=self._wire(sent)), "")
        self.session.set_allow_uncalibrated(True)
        self.assertIn("volume unknown", self.session.operator_press(
            0, 1, 300, send=self._wire(sent)))
        self.assertEqual(sent, ["R21,300", "R01,300"])
        self.session._write_session_summary()
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.json")
        with open(path, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual(summary["manual_water"],
                         {"ul": round(book.volume_ul(2, 1, 300), 1), "pulses": 2,
                          "unknown_pulses": 1, "other_valve_pulses": 0})
        rows = deliveries.parse_csv(open(self.session._deliveries_path,
                                         encoding="utf-8").read())
        self.assertEqual([(r["source"], r["port"], r["calibrated"], r["outcome"])
                          for r in rows],
                         [("manual", "2", "1", "sent"), ("manual", "0", "0", "sent")])

    def test_the_allow_toggle_is_off_at_every_start_and_stop(self):
        self.session.set_allow_uncalibrated(True)
        self._prepare()
        self._start_session()
        self.assertFalse(self.session.allow_uncalibrated())
        self.session.set_allow_uncalibrated(True)
        self.session._stop_session()
        self.assertFalse(self.session.allow_uncalibrated())
        # Between recordings nothing is greyed out.
        self.assertFalse(self.session.valve_blocked(0, 1))

    def test_a_recording_failure_stops_manual_reward_but_not_the_drain(self):
        self._prepare()
        self._start_session()
        sent = []
        self.session._write_errors["deliveries"] = "deliveries.csv"
        self.assertIn("record stopped saving", self.session.operator_press(
            2, 1, 300, send=self._wire(sent)))
        self.assertEqual(self.session.operator_press(2, 3, 300, send=self._wire(sent)), "")
        self.assertEqual(sent, ["R23,300"])
        self.session._write_errors.clear()

    def test_permission_is_rechecked_at_the_socket(self):
        """Stop lands between the click and the write: nothing is sent or counted."""
        self._prepare()
        self._start_session()

        def send(cmd, may_send=None):
            self.session._stopping_at = {"wall": 0, "mono": 0, "iso": ""}
            return may_send()
        try:
            text = self.session.operator_press(2, 1, 300, send=send)
        finally:
            self.session._stopping_at = None
        self.assertIn("Stop incomplete", text)
        self.assertEqual(self.session._operator_pulses, [])
        self.assertEqual(self.session._pulse_log.rows, [])

    def test_an_uncertain_manual_write_is_recorded_not_counted(self):
        self._prepare()
        self._start_session()
        text = self.session.operator_press(2, 1, 300, send=lambda c, may_send=None: False,
                                           uncertain=lambda: True)
        self.assertIn("UNCERTAIN", text)
        self.assertEqual(self.session._operator_pulses, [])
        [row] = self.session._pulse_log.rows
        self.assertEqual((row.outcome, row.counted, row.ul), ("uncertain", False, None))

    def test_solenoid_test_presses_go_into_the_manual_pulse_file(self):
        """ADR-0257: a header-only file from Start, one row per press while
        recording (any valve), the firmware time from its own SOL echo, and
        nothing for presses before Start or after Stop."""
        from tmaze.core.session import manual_pulse_log as mpl
        sent = []
        self.session.operator_press(2, 1, 300, send=self._wire(sent))   # before Start
        self._prepare()
        sdir = self._start_session()
        sid = self.session._session_id
        path = os.path.join(sdir, "task", mpl.filename(sid))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(mpl.parse_csv(fh.read()), [])
        self.assertEqual(self.session._manifest.streams[mpl.STREAM_KEY],
                         f"task/{mpl.filename(sid)}")

        self.session.operator_press(2, 1, 300, send=self._wire(sent))
        self.session.apply(protocol.classify("30000,SOL,2,1,300"))
        self.session.operator_press(2, 3, 250, send=self._wire(sent))
        self.session._stop_session()
        self.session.operator_press(2, 1, 300, send=self._wire(sent))   # after Stop
        self.assertEqual(len(sent), 4)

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
        self._prepare()
        self._start_at(0)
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
        self._prepare()
        self._start_at(0)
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
        self._prepare()
        self._start_at(0)
        self._run_correct_trial()
        [note] = [e["text"] for e in events if e["tag"] == AUTO_SEND_FAILED]
        self.assertEqual(note, "Reward prime send failed (not on the wire) - "
                               "R21,365 not delivered, no water counted")
        self.assertEqual(runtime_errors.get("phase3_reward_send").last_text,
                         "R21,365 (prime) not sent - no water counted")
        self.phase3._publish_status(self.phase3._act_snapshot)
        self.assertIn("  send_fail:1", self.phase3._status_text)

    def test_delivered_reward_is_counted_on_the_prepared_liquid(self):
        """The Session panel and task share one dispatcher, as on the rig."""
        from tmaze.core.reward import reward_volume as rv
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        self._flaky_sends(lambda cmd: False)
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        self.session._dispatcher = self.phase3._dispatcher = disp
        self._liquid_in_the_line("10% sucrose")
        self._prepare()
        self._start_at(0)
        # The grid is locked from Start to Stop (ADR-0306).
        with self.assertRaises(RuntimeError):
            self._liquid_in_the_line("water")
        self.assertEqual(disp.active_liquid, "sucrose_10pct")
        self._run_correct_trial()
        self.assertEqual(self.phase3._reward_count, 1)
        row = self.phase3._log._rows[0]
        self.assertIsNotNone(row.reward_cmd_iso)
        self.assertAlmostEqual(
            self.phase3._reward_ul,
            rv.reward_volume_ul(float(row.prime_ms), port=2, liquid="sucrose_10pct"))

    def test_summary_water_is_the_volume_frozen_at_start(self):
        """ADR-0309: a calibration edit during the recording changes neither
        the task's tally nor the summary's water; both are the ledger's."""
        from tmaze.core.reward import reward_volume as rv
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        self._flaky_sends(lambda cmd: False)
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        self.session._dispatcher = self.phase3._dispatcher = disp
        self._prepare()
        folder = self._start_at(0)
        self._run_correct_trial()
        path = self.host / "reward_calibration.csv"
        original = path.read_bytes()
        self.addCleanup(rv.reload_calibration, rv.default_calibration_path())
        self.addCleanup(path.write_bytes, original)
        path.write_text(
            "# schema_version=1\n"
            "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
            "center,sucrose_10pct,100,150,10,1500,2026-12-16,RJ,\n"
            "center,sucrose_10pct,900,190,10,1900,2026-12-16,RJ,\n", encoding="utf-8")
        rv.reload_calibration(str(path))
        frozen = self.session._ledger.rows()[0].ul
        self.assertAlmostEqual(self.phase3._reward_ul, frozen)
        self._stop_and_settle()
        water = self._summary_of(folder)["estimated_water"]
        self.assertEqual((water["pulses"], water["ul"]), (1, round(frozen, 1)))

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
        self._prepare()
        self._start_at(0)
        self._hub()
        sends.clear()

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
        self._prepare()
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
        return json.loads(self.cfg_bytes_at_setup)["sequence"]["high_tone_is_left"]

    def test_per_animal_cue_mapping_overrides_config_and_is_recorded(self):
        """animals.json (schema v3) is authoritative: a per-animal high_tone_is_left
        overrides phase3.json, the arm builds the sequence with it, and the source
        is stamped into the trial log header + snapshot (docs/decisions/0186)."""
        per_animal = not self._config_high_left()      # opposite of the file default
        self._roster_file(
            [{"id": "600", "high_tone_is_left": per_animal}])
        self.phase3._refresh_preview()
        value, source, overrides = self.phase3._resolve_cue_mapping()
        self.assertEqual(value, per_animal)
        self.assertEqual(source, "animals.json")
        self.assertTrue(overrides)                      # disagreed with phase3.json
        self.assertEqual(self.phase3._current_trial_config().high_tone_is_left,
                         per_animal)
        self.assertEqual(self.phase3.resolved_cue_mapping(),
                         {"high_tone_is_left": per_animal, "source": "animals.json"})

        self._prepare()
        self._start_at(0)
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
        self._roster_file([{"id": "600"}])  # unset
        self.phase3._refresh_preview()
        value, source, overrides = self.phase3._resolve_cue_mapping()
        self.assertEqual(value, self._config_high_left())
        self.assertEqual(source, "phase3.json")
        self.assertFalse(overrides)

    def test_cue_mapping_is_recorded_in_the_manifest_provenance(self):
        """Start folds the resolved mapping + source into the manifest provenance
        block, the single top-level provenance home (docs/decisions/0186/0180)."""
        per_animal = not self._config_high_left()
        self._roster_file(
            [{"id": "600", "high_tone_is_left": per_animal}])
        self._prepare()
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
        self._prepare()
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
        self._prepare()
        self._run_a_trial()
        # Pin the reported path to one OUTSIDE any session tree, so no rebind can
        # take effect - which is what the manifest sees if its resolve poll wins
        # the race, or if some future change reintroduces a stale binding. (4b no
        # longer has a host/data fallback to stand in as the out-of-session path,
        # so fabricate one explicitly.)
        stale = os.path.join(self.recordings, "not_a_session", "phase3_stale.csv")
        self.phase3.current_log_path = lambda: stale

        self._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("phase3_task", self.session._status_var.get())
        self.assertFalse(list(Path(self.recordings).glob("*/session_*.json")))

    # ------------------------------------ current-trial commit (ADR-0152)
    def test_running_block_current_trial_is_published_as_intervention(self):
        """docs/decisions/0152: the controller must commit the just-advanced CURRENT
        trial before it re-aligns + publishes, or a running corrective block's
        current trial shows on the ribbon as NORMAL (blank sched_state) for a frame.
        Drive a real advance inside a forced block and assert the published current
        row is already INTERVENTION."""
        from tmaze.core.phase3.trial_sequence import GEN_DEBIAS_BLOCKS

        # A debias plan that never AUTO-triggers or exits on its own (min_errors and
        # the exit/length caps are set out of reach), so the only block is the one
        # the operator forces and it stays open across the advance we test.
        db = default_config()["sequence"]["debias_blocks"]
        db.update(window=10, min_errors=10, exit_consecutive=10, max_block_len=10)
        _change_config(self.phase3, sequence={"generator": GEN_DEBIAS_BLOCKS, "debias_blocks": db})

        self._prepare()
        self._start_at(0)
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
        from the Seed field before Start, then switches to waiting / fired /
        disabled once armed."""
        from tmaze.core.phase3.probe_blocks import probe_start_trials
        from tmaze.core.phase3.trial_sequence import LEFT

        _change_config(self.phase3, sequence={"seed": 12345, "probe_blocks": {
            "enabled": True, "block_len": 10, "windows": [[1, 1]]}})
        self.phase3._refresh_preview()
        (want,) = probe_start_trials(((1, 1),), 12345)
        self.assertEqual(want, 1)
        self.assertEqual(self.phase3._preview.current.schedule.state.probe_start_trials, (want,))
        self.assertIn("trial 1", self.phase3._probe_start_var.get())

        self._prepare()
        self._start_session()
        self._hub()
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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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

    def test_excursion_file_carries_session_t0_after_preview_then_start(self):
        self._prepare()
        self._start_session()
        t0 = self.session._manifest.t0
        self.assertIn(f"# session_t0_iso={t0['iso']} ", self._excursion_text())

    def test_cannot_redirect_running_excursions(self):
        self._prepare()
        self._start_at(0)
        path = self.phase3.current_excursion_path()
        with self.assertRaises(RuntimeError):
            self.phase3.set_session_context("other", self.recordings)
        self.assertEqual(self.phase3.current_excursion_path(), path)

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
        self._prepare()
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
        self._prepare()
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
        self._prepare()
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
        fixed at Start; docs/decisions/0279)."""
        from tmaze.core.phase3.phase3_config import to_cue_stimulus
        am = to_cue_stimulus({"cue": {"stimulus": "am_noise"}})
        self.phase3._current_stimulus = lambda: am

    def test_gate_reasons_and_their_order(self):
        """Each reason's exact text, and which one wins when several things
        are wrong at once: conditions are broken one at a time, starting with
        the one checked LAST, and each new fault must take over the line."""
        p3 = self.phase3
        self._prepare()
        self._start_at(0)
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
        # Without a plan, no recording may open the gate.
        with mock.patch.object(p3, "_run", None):
            self._assert_gated("no prepared procedure")
        self.session._stop_session()
        self.assertEqual(p3._gate_block(), "waiting for Start")

    def test_gate_opens_for_both_free_roam_tokens(self):
        """The firmware reports Free Roam as FREEROAM or FREE; the gate opens
        for either and for nothing else."""
        self._prepare()
        self._start_at(0)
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
        self._prepare()
        self._start_at(0)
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
        self.assertIn("review", self.session._status_var.get().lower(), names)
        mb.showwarning.assert_called_once()
        self.assertIsNone(self.phase3.command_permission())

    def test_files_changed_since_preview_refusal_wording(self):
        """The whole "files changed since arm" refusal (ADR-0248): status
        line, pop-up title and body, for one changed file and for two."""
        csv_path = self.host / "reward_calibration.csv"
        self._roster_file([{"id": "600"}])
        self._prepare()

        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        self._assert_files_changed_refusal("animals.json")

        # The first refusal retired the old run. Change two files on a new one.
        self._prepare()
        self._roster_file([{"id": "600", "daily_water_ml": 8}])
        with open(csv_path, "a", encoding="utf-8") as fh:
            fh.write("center,water,350,70,10,700,2026-12-05,XX,new point\n")
        bumped = os.stat(csv_path).st_mtime_ns + 1_000_000_000
        os.utime(csv_path, ns=(bumped, bumped))
        self._assert_files_changed_refusal(
            "reward_calibration.csv, animals.json")
        self.assertEqual(os.listdir(self.recordings), [])

    # ------------------------------- the task interface (ADR-0265)
    def test_the_phase3_tab_answers_every_task_question(self):
        self.assertEqual(self.phase3.mode, session_meta.MODE_PHASE3)
        for name in task_interface.TASK_METHODS:
            self.assertTrue(callable(getattr(self.phase3, name, None)), msg=name)
        self.assertIs(self.phase3.start_checks().prepared, self.phase3._preview.current)
        self.assertIsNone(self.phase3.command_permission())

    def test_start_checks_name_a_roster_saved_after_preview(self):
        self._roster_file([{"id": "600"}])
        self._prepare()
        self._roster_file([{"id": "600", "reward_ul": 70.0}])
        checks = self.phase3.start_checks()
        self.assertIn("Roster changed", checks.problem)
        self.assertIsNone(checks.prepared)

    def test_stop_leaves_only_a_read_only_result(self):
        self._prepare()
        self._start_session()
        self.session._stop_session()
        self.assertEqual(self.phase3._session_id, "")
        self.assertFalse(self.session.is_active())
        self.assertFalse(self.phase3.published_state().armed)
        self.assertTrue(self.phase3.published_state().finished)
        self.assertTrue(all(p is None for p in self.phase3.stream_paths().values()))

    def test_the_phase3_answers_for_the_bundle(self):
        self._prepare()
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
        plan = self.phase3.start_checks().prepared.proposed
        self.assertEqual(dict(plan.inputs)["phase3.json"], self.cfg_bytes_at_setup)
        self.assertEqual(self.phase3.settings_used(),
                         {"settings_from": "plan", "settings": plan.values()["settings"]})
        self.assertEqual(self.phase3.stage_label(), "Phase 3")
        self.assertEqual(self.phase3.current_trial_index(),
                         self.phase3.published_state().current_index)
        self.assertIsNone(self.phase3.limit_reached())

    def test_a_broken_part_is_reported_and_the_others_kept(self):
        import unittest.mock as mock
        self._prepare()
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
        """A failed check never opens the recording or the task."""
        import tkinter.messagebox as mb
        import unittest.mock as mock
        self._prepare()
        for name in ("start_checks", "preview_matches"):
            mb.showwarning.reset_mock()
            runtime_errors.clear()
            with mock.patch.object(self.phase3, name,
                                   side_effect=RuntimeError("boom")), \
                    mock.patch("sys.stderr"):
                self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=name)
            self.assertIsNone(self.session._manifest, msg=name)
            self.assertEqual(os.listdir(self.recordings), [], msg=name)
            mb.showwarning.assert_called_once()
            self.assertIn("boom", mb.showwarning.call_args.args[1])
            self.assertIsNone(self.session.command_permission())
            if name == "start_checks":
                [err] = runtime_errors.entries()
                self.assertEqual((err.source, err.last_text),
                                 ("phase3_task", "start checks: RuntimeError: boom"))

    def test_a_raising_bind_retains_partial_evidence_without_a_session(self):
        """A failed tie-in is diagnostic evidence, not a recording (ADR-0297)."""
        import unittest.mock as mock
        real = self.phase3.set_session_context

        def bind(session_id="", out_dir="", session_t0=None):
            if session_id:
                raise RuntimeError("bind broke")
            return real()

        self._prepare()
        with mock.patch.object(self.phase3, "set_session_context", bind), \
                mock.patch("sys.stderr"):
            self._start_session()
            self.assertFalse(self.session.is_active())
            self.assertIn("bind broke", self.session._status_var.get())
            [err] = runtime_errors.entries()
            self.assertEqual(
                (err.source, err.last_text),
                ("phase3_task", "set_session_context: RuntimeError: bind broke"))
        [marker] = Path(self.recordings).glob("*/START_FAILED.txt")
        self.assertIn("bind broke", marker.read_text(encoding="utf-8"))
        self.assertFalse(list(marker.parent.glob("session_*.json")))
        self.assertFalse(list(marker.parent.glob("summary/session_summary*")))

    def test_a_raising_roster_copy_is_on_the_new_sessions_badge(self):
        """Start falls back to the panel's own roster copy, and the error,
        raised before Start clears the badge, is reported again after it."""
        import unittest.mock as mock
        def preview_registry():
            raise RuntimeError("roster broke")

        self.session._animals = AnimalRegistry([{"id": "600"}])
        self._prepare()
        with mock.patch.object(self.phase3, "preview_registry", preview_registry), \
                mock.patch("sys.stderr"):
            self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._manifest.animal, "600")
        [err] = runtime_errors.new_since(self.session._err_mark)
        self.assertEqual(
            (err.source, err.last_text),
            ("phase3_task", "preview_registry: RuntimeError: roster broke"))

    def test_the_gate_answer_and_its_text_come_from_one_list(self):
        """The yes/no checked the stimulus last and the text checked it
        before the shared checks; the one list keeps the text's order."""
        p3 = self.phase3
        self._prepare()
        self._start_at(0)
        steps = (
            ("open", lambda: None),
            ("not Free Roam", lambda: p3.apply(
                protocol.classify("0,MODE,FULLTASK"))),
            ("AM on an unknown board", self._run_plays_am_noise),
            ("stopped", self.session._stop_session))
        for label, change in steps:
            change()
            block = p3._gate_block()
            if label == "open":
                self.assertIsNone(block)
            self.assertEqual(p3._gate_open(), block is None, msg=label)
            self.assertEqual(p3._gate_reason(), block or "ready", msg=label)
            if label == "AM on an unknown board":
                self.assertIn("AM noise needs firmware protocol", block)
        self.assertEqual(block, "waiting for Start")

    def _stop_with_raising(self, name):
        """Start, then Stop with the tab's ``name`` answer raising; returns the
        written manifest."""
        import unittest.mock as mock

        def broken(*_args, **_kwargs):
            raise RuntimeError("tab broke")
        broken.__name__ = name

        self._prepare()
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
        self._roster_file(
            [{"id": "600", "aliases": ["Rat 600"]}])
        self.session._animals = AnimalRegistry([{"id": "700"}])
        self.session._animal_id = lambda: "Rat 600"
        self._prepare()
        self._start_session()
        self.assertEqual(self.session._manifest.animal, "600")


if __name__ == "__main__":
    unittest.main()
