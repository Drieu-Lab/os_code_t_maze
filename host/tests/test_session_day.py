"""Growing operator-day replay (design §11). Synthetic animals and temporary files.

R1–R8 refer to the design consolidation cases. Until each fix lands, check
the inputs and healthy controls, never require the failure as the outcome.
The shaping switch uses the matching test_day cases in test_session_rules_wiring.
"""

import gc
import itertools
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import test_phase3_presets_wiring as presets
from tests import test_session_bench_wiring as bench
from tests import test_session_phase3_wiring as wiring
from tmaze.core import protocol
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.session import bundle_audit, session_registry, task_summary
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.ui import session_controller


def at_second(stamp):
    """Control only the folder timestamp, leaving worker clocks alone."""
    clock = mock.Mock(wraps=time)
    clock.strftime.side_effect = lambda fmt, *args: (
        stamp if fmt == "%Y%m%d_%H%M%S" else time.strftime(fmt, *args))
    return mock.patch.object(session_controller, "time", clock)


def contents(folder):
    return {p.relative_to(folder): p.read_bytes() if p.is_file() else None
            for p in Path(folder).rglob("*")}


class HeadlessDestinationTest(unittest.TestCase):
    def test_only_the_first_claim_succeeds_even_with_a_new_root(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base, "new", "000_20261214_100000")
            session_controller._reserve_session_folder(str(folder))
            before = contents(folder)
            with self.assertRaises(FileExistsError):
                session_controller._reserve_session_folder(str(folder))
            self.assertEqual(contents(folder), before)


class DestinationTests(unittest.TestCase):
    setUp = bench.SessionBenchWiringTest.setUp
    _run = bench.SessionBenchWiringTest._run

    def test_free_bench_then_experiment_have_independent_destinations(self):
        self.mode = "free"
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        with at_second("20261214_100000"):
            self.assertTrue(self._run(True))
            folder = self.session._session_dir
            before = contents(folder)
            self.assertTrue(self._run(False))
        self.assertEqual(contents(folder), before)
        self.assertEqual(session_registry.scan_roots([self.recordings]),
                         [self.session._session_dir])

    def test_existing_empty_and_partial_destinations_in_both_roots(self):
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        for testing, root in ((True, self.bench), (False, self.recordings)):
            for mode in ("free", "rules"):
                with self.subTest(testing=testing, mode=mode):
                    self.mode = mode
                    stamp = "20261214_100000" if mode == "free" else "20261214_100001"
                    folder = Path(root, "000_" + stamp)
                    folder.mkdir(parents=True)
                    if mode == "rules":
                        (folder / "task").mkdir()
                        (folder / "task" / "partial.csv").write_bytes(b"original")
                    before = contents(folder)
                    with at_second(stamp):
                        self.assertFalse(self._run(testing))
                    self.assertEqual(contents(folder), before)
                    self.assertIn(folder.name, self.session._status_var.get())
                    self.assertIn("already exists", self.session._status_var.get())

    def test_failed_root_creation_can_retry(self):
        blocked = Path(self.base, "not-a-folder")
        blocked.write_bytes(b"original")
        self.session._recordings_root = str(blocked)
        self.assertFalse(self._run(False))
        self.assertEqual(blocked.read_bytes(), b"original")
        self.session._recordings_root = self.recordings
        self.assertTrue(self._run(False))


class SessionDay(presets._Harness):
    _run_correct_trial = wiring.SessionPhase3WiringTest._run_correct_trial
    _summary_of = wiring.SessionPhase3WiringTest._summary_of
    _hub = wiring.SessionPhase3WiringTest._hub

    def setUp(self):
        gc.collect()  # Release earlier Tk objects here, not on the worker.
        super().setUp()
        self.box = "600"
        p3 = self.phase3
        p3._animal_id = self.session._animal_id = lambda: self.box
        p3._animal_registry = AnimalRegistry([
            {"id": "600", "reward_ul": 70, "daily_water_ml": 8,
             "high_tone_is_left": True}])
        self.commands = []

        def send(command):
            self.commands.append(command)
            return True

        # As on the rig, a single dispatcher serves both the liquid field
        # and the task. Advance its clock so rapid simulated trips are distinct.
        p3._send = send
        p3._dispatcher = self.session._dispatcher = RewardDispatcher(
            send, clock=itertools.count(1, 5).__next__)
        self.session._reward_type_var.set("10% sucrose")
        self.camera.write_files = True

    def _stop(self):
        self.session._stop_session()
        self._settle()

    def _switch(self, *, refresh_first):
        self._cohort()
        p3 = self.phase3
        p3._sync_probe_tick()
        self._use_tab()
        p3._cap_trials_var.set("93")
        self.box = "601"
        if refresh_first:
            p3._sync_probe_tick()
        self._arm()
        p3._sync_probe_tick()
        folder = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._manifest.animal, "601")
        used = self._used_nested(folder)
        self.assertEqual(used["session_cap"]["max_trials"],
                         p3._current_session_cap().max_trials)
        return (used["cue"]["stimulus"], used["sequence"]["high_tone_is_left"],
                used["session_cap"]["max_trials"], used["session_cap"]["max_minutes"])

    def test_switch_after_refresh(self):
        self.assertEqual(self._switch(refresh_first=True), ("am_noise", False, 120, 60))

    def test_switch_before_refresh(self):
        # R1: DC04–06 will require the refreshed control's values here too.
        self._switch(refresh_first=False)

    def test_replay_movement_after_stop(self):
        self._arm()
        folder = self._start_session()
        self._stop()
        self.assertEqual(session_registry.bundle_row(folder)[0]["correct"], 0)
        self.commands.clear()
        self._run_correct_trial()
        self._settle()
        # R2: DC02 will also compare commands and all closed files.
        self.assertEqual(session_registry.bundle_row(folder)[0]["correct"], 0)

    def test_subfolder_failure_leaves_no_writer_or_running_clock(self):
        self._arm()
        real_mkdir = os.mkdir

        def deny_config(path, *args, **kwargs):
            if Path(path).name == "config":
                raise PermissionError("simulated storage fault")
            return real_mkdir(path, *args, **kwargs)

        s = self.session
        with (at_second("20261214_101500"), mock.patch("os.mkdir", deny_config),
              mock.patch.object(s, "_bind_task", wraps=s._bind_task) as bind,
              mock.patch.object(s, "_open_serial", wraps=s._open_serial) as serial,
              mock.patch.object(s, "_mark_session_start", wraps=s._mark_session_start) as mark):
            self._start_session()
        self.assertFalse(s.is_active())
        self.assertIsNone(s.session_timing().start_ts)
        self.assertIsNone(self.camera.current_recording_path())
        bind.assert_not_called()
        serial.assert_not_called()
        mark.assert_not_called()
        folder = Path(self.recordings, "600_20261214_101500")
        self.assertTrue(folder.is_dir())
        self.assertFalse(any(p.is_file() for p in folder.rglob("*")))
        self.assertIn("cannot create", s._status_var.get())

    def test_repeat_in_same_second_preserves_first_recording_then_retries(self):
        self._arm()
        with at_second("20261214_101500"):
            first = self._start_session()
            self._run_correct_trial()
            self._stop()
            self.assertEqual(self._summary_of(first)["cued_task"]["correct"], 1)
            before = contents(first)
            previous = self.session._last_summary
            timing = self.session.session_timing()
            self._rearm()
            self._hub()
            self._start_session()
            self.assertFalse(self.session.is_active())
            self.assertIn("already exists", self.session._status_var.get())
        self.assertEqual(contents(first), before)
        self.assertIs(self.session._last_summary, previous)
        self.assertEqual(self.session.session_timing(), timing)
        with at_second("20261214_101501"):
            second = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertNotEqual(first, second)
        self._stop()
        self.assertEqual(contents(first), before)
        self.assertEqual(self._summary_of(second)["cued_task"]["correct"], 0)

    def test_liquid_changed_after_preparation(self):
        self._arm()
        self.assertEqual(self.phase3._resolve_reward_pulse()[0], 365)
        self.session._reward_type_var.set("water")
        self.assertEqual(self.phase3._dispatcher.active_liquid, "water")
        self._start_session()
        self._run_correct_trial()

    def _well_lick(self, *, paused):
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._arm()
        self._start_session()
        self._run_correct_trial()
        self.assertEqual(self.phase3._reward_pulses, 1)
        self.phase3.set_paused(paused)
        self.phase3._publish_snapshot()
        # The synthetic well frame is at t=0. Deliver a fresh lick 10 ms later.
        with mock.patch("tmaze.ui.phase3_controller.time", wraps=time) as clock:
            clock.monotonic.return_value = 0.010
            self.phase3.apply(protocol.classify(f"11000,L,{self.phase3._center_lick},1"))
        self._settle()
        return self.phase3._reward_pulses

    def test_ordinary_lick_control(self):
        self.assertEqual(self._well_lick(paused=False), 2)

    def test_lick_during_pause(self):
        self._well_lick(paused=True)
        self.assertTrue(self.phase3.is_paused())

    def test_stop_between_choice_and_return(self):
        self._arm()
        folder = self._start_session()
        self._run_correct_trial(return_home=False)
        self._stop()
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_two_correct_choices_across_restart(self):
        self._arm()
        folder = self._start_session()
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        self.phase3.restart_session(fresh_cap=False)
        self._settle()
        self._run_correct_trial()
        self._echo("15000,REWARD,2,MANUAL,365")
        self._stop()
        self.assertEqual(self._summary_of(folder)["estimated_water"]["pulses"], 2)
        report = bundle_audit.audit_bundle(load_inputs(folder))
        self.assertNotIn("rewards", report.not_checked)
        self.assertEqual(session_registry.bundle_row(folder)[0]["session_id"],
                         Path(folder).name)

    def test_missing_settings_in_a_copy(self):
        self._cohort()
        self._use_tab()
        self.phase3._cap_trials_var.set("93")
        self._arm()
        folder = self._start_session()
        self._stop()
        limits = task_summary.task_params_from_bundle(folder)["session_cap"]
        self.assertEqual((limits["max_trials"], limits["max_minutes"]), (93, 40))
        copy = Path(self.recordings, "archive", Path(folder).name)
        shutil.copytree(folder, copy)
        (copy / "config" / "session_settings_used.json").unlink()
        self.assertIsInstance(task_summary.task_params_from_bundle(str(copy)), dict)
        self.assertEqual(task_summary.task_params_from_bundle(folder)["session_cap"], limits)

    def _echo(self, line):
        info = protocol.classify(line)
        self.phase3.apply(info)
        self.session.apply(info)
        self._settle()

    def test_manual_and_task_water_with_archive_copy(self):
        self._arm()
        folder = self._start_session()
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        self.session.note_operator_reward(365)
        self.session.note_operator_pulse(2, 1, 365, counted=True)
        self._echo("12000,SOL,2,1,365")
        self._echo("12000,REWARD,2,MANUAL,365")
        self._stop()
        archive = Path(self.recordings, "archive")
        shutil.copytree(folder, archive / Path(folder).name)
        self.assertEqual(session_registry.scan_roots([self.recordings, str(archive)]),
                         [folder])
        summary = self._summary_of(folder)
        self.assertEqual(summary["estimated_water"]["ul"], 70)
        self.assertEqual(summary["manual_water"]["ul"], 70)
        self.assertEqual(summary["water_target"]["daily_water_ml"], 8)
        self.assertEqual(self.commands.count("R21,365"), 1)

    def test_target_with_session_edit(self):
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 8)
        self._use_tab()
        self.phase3._cap_trials_var.set("93")
        self._arm()
        folder = self._start_session()
        self.assertEqual(self._used_nested(folder)["session_cap"]["max_trials"], 93)
        self.assertEqual(self.phase3._animal_registry.daily_water_ml(self.box), 8)

    def test_camera_refuses_video(self):
        self._arm()
        with mock.patch.object(self.camera, "start_recording", return_value=False) as start:
            self._start_session()
        start.assert_called_once()
        self.assertFalse(self.camera._recording)
        self._run_correct_trial()

    def test_serial_capture_unavailable(self):
        self._arm()
        with mock.patch.object(self.session, "_open_serial", return_value=False) as start:
            self._start_session()
        start.assert_called_once()
        self.assertIsNone(self.session._serial_file)
        self._run_correct_trial()
