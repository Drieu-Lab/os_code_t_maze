"""Rig and Metrics must describe the recording, not the next Start (ADR-0342).

Real session and task controllers, temporary bundles and a synthetic camera.
Run from host/: python -m unittest tests.test_session_readouts
"""

import functools
import json
import time
from pathlib import Path
from unittest import mock

from tests import test_phase3_presets_wiring as presets
from tests import test_session_day as day
from tests import test_session_phase3_wiring as wiring
from tmaze.core import protocol, runtime_errors
from tmaze.core.session import rig_readouts as rr
from tmaze.ui import session_controller
from tmaze.ui.behavior_view import BehaviorView
from tmaze.ui.metrics_tab import MetricsSessionStrip, MetricsTab
from tmaze.ui.rig_camera_layout import RigHeader, RigReadouts


class SessionReadoutsTest(presets._Harness):
    _video = day.SessionDay._video
    _stop = day.SessionDay._stop
    _run_correct_trial = day.SessionDay._run_correct_trial

    def setUp(self):
        panel = functools.partial(session_controller.SessionControlView, bar=True)
        with mock.patch.object(wiring, "SessionControlView", panel):
            super().setUp()
        self.box = "600"
        self.phase3._animal_id = self.session._animal_id = lambda: self.box
        self.frames = 1
        self.camera.health = self._health
        self._prepare()
        readers = dict(session_getter=lambda: self.session,
                       progress_getter=self.phase3.training_progress,
                       limit_getter=self.phase3.limit_reached,
                       camera_getter=lambda: self.camera)
        self.header = RigHeader(self.root, animal_getter=lambda: self.box, **readers)
        self.strip = MetricsSessionStrip(self.root, on_rig_view=lambda: None, **readers)
        # Drain pending ttk theme and plot draws before destroying this root.
        self.addCleanup(self.root.update_idletasks)
        self.addCleanup(self.header.close)
        self.addCleanup(self.strip.close)

    def _health(self):
        now = time.monotonic()
        return {"camera_open": True, "tracking_on": True, "last_frame": now,
                "last_usable_track": now, "last_write": now, "frames_saved": self.frames}

    def _check_views(self, video, behavior):
        for view in (self.header, self.strip):
            view.refresh()
            self.assertEqual(view._video.cget("text"), video)
        self.assertEqual(self.header._behavior.cget("text"), behavior)
        self.assertIn(behavior, self.strip._line.cget("text"))
        self.assertEqual(self.header._status.cget("text"), self.strip._status.cget("text"))

    def test_video_follows_segments_not_start_or_next_settings(self):
        self._video(False)
        self._start_at(1)
        self._check_views("Video off", "Behavior saving")
        self._video(True)
        self._check_views("Video saving", "Behavior saving")
        self._video(False)
        self._check_views("Video off", "Behavior saving")
        self._stop()
        self._check_views("Video closed", "Behavior saved")
        self._video(False)
        self._prepare()
        self._start_at(2)
        self._stop()
        self.assertTrue(self.session._video_var.get())
        self._check_views("No video", "Behavior saved")

    def test_recovery_needs_a_frame_and_does_not_erase_the_gap(self):
        self._start_at(1)
        self.camera.stop_recording()
        self.session._poll_faults()
        self._check_views("Video lost", "Behavior saving")
        with mock.patch.object(self.camera, "start_recording", return_value=False):
            self._video(True)
        self._check_views("Video lost", "Behavior saving")
        self.frames = 0
        self._video(True)
        self._check_views("Video starting · gap", "Behavior saving")
        self.frames = 1
        self.session._poll_faults()
        self._check_views("Video saving · gap", "Behavior saving")
        self._stop()
        self._check_views("Video incomplete", "Behavior saved")

    def test_record_loss_survives_write_recovery_and_stop_retry(self):
        self._start_at(1)
        s = self.session
        s._write_errors["serial"] = "serial.csv"
        self._check_views("Video saving", "Behavior incomplete")
        self.assertFalse(s._faults.halted)   # a repaint cannot latch a fault
        s._poll_faults()
        s._write_errors.clear()
        self.assertTrue(s._faults.halted)
        self._check_views("Video saving", "Behavior incomplete")
        with mock.patch.object(self.phase3, "after_stop", side_effect=RuntimeError("retry")):
            self._stop()
        self.assertTrue(s.is_active())
        self._check_views("Video closed", "Behavior incomplete")
        self.assertIn("retry Stop", self.strip._status.cget("text"))
        self.assertFalse(self.strip.stop_btn.instate(["disabled"]))
        self.strip.stop_btn.invoke()
        self._check_views("Video closed", "Behavior incomplete")
        self.assertEqual(self.strip._status.cget("text"), "Session incomplete")
        self._prepare()
        self._start_at(2)
        self._check_views("Video saving", "Behavior saving")
        self._stop()

    def test_retry_before_writer_close_is_not_a_saved_session(self):
        self._start_at(1)
        with mock.patch.object(self.phase3, "finish_pending", return_value=False):
            self._stop()
        self._check_views("Video saving", "Behavior closing")
        self.assertIn("retry Stop", self.strip._status.cget("text"))
        self.strip.stop_btn.invoke()
        self._check_views("Video closed", "Behavior saved")

    def test_stop_only_failures_do_not_look_successful(self):
        self._start_at(1)
        with (mock.patch.object(self.camera, "stop_tracking_log", return_value=False),
              mock.patch.object(self.camera, "stop_recording", return_value=False)):
            self._stop()
        runtime_errors.clear()  # dismissing a badge cannot undo the outcome
        self._check_views("Video incomplete", "Behavior incomplete")
        self.assertEqual(rr.header_status(self.session.header_state(), False)[1], rr.ALERT)

    def test_missing_readout_never_reports_idle_or_relabels_a_live_run(self):
        self._start_at(1)
        self.box = "601"
        with mock.patch.object(self.session, "header_state", side_effect=RuntimeError):
            self._check_views("Video unknown", "Behavior unknown")
            self.assertEqual(self.header._animal.cget("text"), "ID unknown")
            self.assertFalse(self.strip.stop_btn.instate(["disabled"]))
        self._stop()

    def test_unsaved_bench_outcome_is_not_next_experimental_default(self):
        s = self.session
        s._bench_var.set(True)
        s._save_var.set(False)
        s._on_choice_changed()
        folder = self._start_at(1)
        self._check_views("Video off", "Behavior not saved")
        self._stop()
        self.assertFalse(Path(folder).exists())
        self.assertEqual((s._bench_var.get(), s._save_var.get(), s._video_var.get()),
                         (False, True, True))
        self._check_views("No video", "Behavior not saved")
        self.assertIn("Bench", self.header._meta.cget("text"))
        self.assertIn("Bench", self.strip._line.cget("text"))
        self.box = "601"
        self.header.refresh()
        self.assertEqual(self.header._animal.cget("text"), "601")
        self.assertEqual(self.header._behavior.cget("text"), "")

    def test_header_and_plots_follow_the_run_not_the_editable_animal(self):
        s = self.session
        s._trainer_var.set("CD")
        self._start_at(1)
        self._run_correct_trial()
        self._settle()
        self.box = "601"
        s._trainer_var.set("GY")
        self._check_views("Video saving", "Behavior saving")
        self.assertEqual(self.header._animal.cget("text"), "600")
        self.assertIn("Trainer CD", self.header._meta.cget("text"))
        self.assertIn("600", self.strip._line.cget("text"))
        self.assertIsNotNone(s.metrics_state())
        self.box = "600"
        self._stop()
        self.assertTrue(s.metrics_state().finished)
        tab = MetricsTab(self.root, state_getter=s.metrics_state)
        self.addCleanup(tab.close)
        self.root.update_idletasks()
        for view in (tab.traces, tab.raster):
            self.assertEqual(view._last_trial, 1)
        self.box = "601"
        self.assertIsNone(s.metrics_state())
        s._session_mode_getter = lambda: "free"
        s.apply(protocol.classify("0,MODE,FREEROAM"))
        self._start_at(2)
        self.assertTrue(self.phase3.published_state().finished)
        for view in (tab.traces, tab.raster):
            view.widget().after_cancel(view._job)
            view._schedule_poll()
            self.assertIsNone(view._last_state)
            self.assertEqual(view._last_trial, 0)
            self.assertFalse(view._fig.axes)
        self._stop()
        self.assertIsNone(s.metrics_state())

    def test_cued_results_and_excursions_do_not_follow_the_next_animal(self):
        s, p = self.session, self.phase3
        self._roster_file([{"id": "600", "high_tone_is_left": True},
                           {"id": "601", "high_tone_is_left": False}])
        self._prepare()
        detail = BehaviorView(self.root, tracker=object(), camera=self.camera,
                              pipeline=p._pipeline, phase3_state=s.metrics_state,
                              phase3_measure=p.published_state)
        self.addCleanup(detail.close)
        s._finish_behavior = detail.finish_phase3
        s._behavior_summary = detail.behavior_summary
        readouts = RigReadouts(
            self.root, mode_getter=lambda: "phase3", state_getter=s.metrics_state,
            behavior_getter=detail.display_summary, progress_getter=p.training_progress,
            session_getter=lambda: s)
        self.addCleanup(readouts.close)
        self._start_at(1)
        self._run_correct_trial()
        self._stop()
        detail._poll()
        readouts.refresh()
        self.assertEqual(detail._shown_phase, "3")
        self.assertEqual(readouts._figures[0].value.cget("text"), "1")
        self.assertNotEqual(readouts._left[0].value.cget("text"), rr.DASH)
        self.assertNotEqual(readouts._cue_rows[0].name.cget("text"), "High cue")
        self.box = "601"
        p.selection_changed()
        self._prepare()
        self.assertIsNotNone(p.ribbon_state())  # the next rat still has a plan
        self.assertTrue(p.published_state().finished)
        detail._poll()
        readouts.refresh()
        self.assertEqual(detail._shown_phase, "2a")
        self.assertIn("not started", readouts._title.cget("text"))
        self.assertEqual(readouts._figures[0].value.cget("text"), "0")
        self.assertEqual(readouts._cue_rows[0].name.cget("text"), "High cue")
        self.assertEqual(readouts._left[0].value.cget("text"), rr.DASH)
        self.assertEqual(readouts._probe.cget("text"), "")
        self.assertIn("Last session: 600", readouts._water_split.cget("text"))
        self._start_at(2)
        readouts.refresh()  # before the next Behavior measurement
        self.assertEqual(readouts._left[0].value.cget("text"), rr.DASH)
        detail._poll()
        readouts.refresh()
        self.assertEqual(readouts._left[0].value.cget("text"), "0")
        self._stop()

    def test_same_animal_previous_run_is_not_the_new_cued_session(self):
        self._start_at(1)
        earlier = self.session.metrics_state()
        self.assertIsNotNone(earlier)
        self._stop()
        self.session._session_mode_getter = lambda: "rules"
        self.assertIsNone(self.session.metrics_state())
        self.session._session_mode_getter = lambda: "phase3"
        self._prepare()
        self._start_at(2)
        with mock.patch.object(self.phase3, "published_state", return_value=earlier):
            self.assertIsNone(self.session.metrics_state())
        self.assertIsNotNone(self.session.metrics_state())
        self._stop()

    def test_profile_is_an_editable_default_not_a_shared_preference(self):
        prefs = Path(self.prefs_file)
        prefs.write_text('{"trainer":"CD"}')
        with mock.patch.object(session_controller.paths, "active_experimenter_profile_name",
                               return_value="GY"):
            s = session_controller.SessionControlView(
                self.root, camera=self.camera, recordings_root=self.recordings,
                animal_id=lambda: "000", session_mode=lambda: "free", ask_weight=lambda _: None)
            self.addCleanup(s.close)
            self.assertEqual(s._trainer_var.get(), "GY")
            s._trainer_var.set("RJ")
            s.apply(protocol.classify("0,MODE,FREEROAM"))
            s._start_session()
            self.assertTrue(s.is_active(), s.status_text())
            s._stop_session()
            saved = json.loads(Path(s._session_dir, "config", "session_meta.json").read_bytes())
            self.assertEqual(saved["trainer"], "RJ")
            self.assertEqual(json.loads(prefs.read_bytes())["trainer"], "CD")

    def test_shaping_limit_is_not_an_earned_only_measure(self):
        progress = {"unit": "events", "count": 1, "max_count": 3}
        view = RigReadouts(self.root, mode_getter=lambda: "rules", state_getter=lambda: None,
                           behavior_getter=lambda: None, progress_getter=lambda: progress,
                           session_getter=lambda: self.session)
        self.addCleanup(view.close)
        view.refresh()
        self.assertEqual(view._figures[0].title.cget("text"), "Reward events")
        self.assertEqual(view._figures[0].value.cget("text"), "1")
        self.assertEqual(view._figures[1].value.cget("text"), "1 / 3")
