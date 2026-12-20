"""Per-experimenter tracking startup (docs/decisions/0335): the profile's
``tracking_startup`` block, how the Tracking tab applies it, and what it shows.

The Tracking-tab tests need Tk + numpy + OpenCV + Pillow (skip otherwise).
Nothing opens a camera or starts the DLC-Live helper: both are faked.

Run from host/:  python -m unittest tests.test_tracking_startup
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from tmaze import paths
from tmaze.core import tracking_startup as ts

try:
    from tmaze.ui import tracker_view as TV
    from tmaze.vision.tracker import RatTracker
    _DEPS = TV.TrackerControlView._missing_dependency() is None
except Exception:  # pragma: no cover
    _DEPS = False

RJ = {"enable_tracking": True, "model": "animal_ratmodel_261219.npz",
      "dlc_live": True, "task_position": "head"}


class ParseTest(unittest.TestCase):
    def test_absent_block_is_none(self):
        self.assertIsNone(ts.parse(None))

    def test_ravis_block(self):
        s = ts.parse(RJ, "RJ")
        self.assertEqual(s, ts.TrackingStartup(True, "animal_ratmodel_261219.npz",
                                               True, ts.TASK_HEAD))
        self.assertEqual(s.requested_text(),
                         "tracking on, model animal_ratmodel_261219.npz, DLC-Live, "
                         "head for the task (CoM fallback)")

    def test_everything_is_optional_and_off(self):
        self.assertEqual(ts.parse({}), ts.TrackingStartup())
        self.assertEqual(ts.TrackingStartup().requested_text(), "nothing")

    def test_bad_blocks_are_refused_with_the_reason(self):
        for raw, why in (([], "must be an object"),
                         ({"modle": "x.npz"}, "unknown setting(s) modle"),
                         ({"dlc_live": "yes"}, "true or false"),
                         ({"model": 3}, "file name"),
                         ({"task_position": "nose"}, '"head" or "com"'),
                         ({"task_position": "head"}, 'needs "dlc_live": true')):
            with self.assertRaises(ts.TrackingStartupError) as cm:
                ts.parse(raw, "RJ")
            self.assertIn(why, str(cm.exception))
            self.assertIn("Experimenter profile RJ", str(cm.exception))

    def test_model_path(self):
        self.assertEqual(ts.model_path("m.npz", "D:\\models"), os.path.join("D:\\models", "m.npz"))
        full = os.path.abspath("elsewhere.npz")
        self.assertEqual(ts.model_path(full, "D:\\models"), full)


class ProfileFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="profiles_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _write(self, data):
        with open(os.path.join(self.tmp, "RJ.json"), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_block_is_kept_and_never_changes_the_folders(self):
        base = os.path.abspath(self.tmp)
        self._write({"recordings_base": base, "tracking_startup": {"modle": 1}})
        prof = paths.load_experimenter_profile("RJ", self.tmp)
        self.assertEqual(prof.recordings_base, base)
        self.assertEqual(prof.tracking_startup, {"modle": 1})   # reported later

    def test_old_profiles_have_none(self):
        self._write({"recordings_base": os.path.abspath(self.tmp)})
        self.assertIsNone(paths.load_experimenter_profile("RJ", self.tmp).tracking_startup)

    def test_the_committed_rj_profile_parses(self):
        prof = paths.load_experimenter_profile("RJ")
        self.assertEqual(ts.parse(prof.tracking_startup, "RJ"), ts.parse(RJ))


class RunStartupTest(unittest.TestCase):
    def _run(self, profile_obj=None, error=None):
        from tmaze.ui import experiment_control as ec
        view = mock.Mock()
        side = paths.ExperimenterProfileError("bad") if error else None
        with mock.patch.object(ec.paths, "active_experimenter_profile",
                               return_value=profile_obj, side_effect=side):
            ec.run_tracking_startup(view, "RJ")
        return view

    def test_applies_a_valid_block(self):
        view = self._run(SimpleNamespace(tracking_startup=RJ))
        view.apply_startup.assert_called_once_with(ts.parse(RJ), "RJ")

    def test_shows_a_bad_block_and_applies_nothing(self):
        view = self._run(SimpleNamespace(tracking_startup={"task_position": "nose"}))
        view.apply_startup.assert_not_called()
        self.assertIn('"head" or "com"', view.show_startup_error.call_args[0][1])

    def test_an_unexpected_error_is_shown(self):
        from tmaze.ui import experiment_control as ec
        view = mock.Mock()
        view.apply_startup.side_effect = RuntimeError("boom")
        with mock.patch.object(ec.paths, "active_experimenter_profile",
                               return_value=SimpleNamespace(tracking_startup=RJ)):
            ec.run_tracking_startup(view, "RJ")
        view.show_startup_error.assert_called_once_with("RJ", "RuntimeError: boom")

    def test_no_block_or_unusable_profile_does_nothing(self):
        for view in (self._run(SimpleNamespace(tracking_startup=None)),
                     self._run(None), self._run(error=True)):
            self.assertEqual(view.method_calls, [])


class _Client:
    """A DLC-Live helper stand-in: no process is started."""

    def __init__(self):
        self.state, self.ready, self.error = "starting", False, ""
        self.recording = False
        self.cfg = SimpleNamespace(task_max_lag_frames=2, task_hold_s=0.5,
                                   task_head_check=True, pcutoff=0.6,
                                   task_neck_max_px=60.0, task_neck_blob_max_px=80.0,
                                   task_blob_max_px=120.0)
        self.closed = False

    def start(self):
        pass

    def close(self):
        self.closed = True

    def stats(self, now):
        part = {"latency_ms": None, "skipped_frac": 0.0, "sent": 0, "skipped": 0}
        return {"window_s": 10.0, "since": "helper", "recent": part, "total": part}


@unittest.skipUnless(_DEPS, "needs numpy, OpenCV, Pillow")
class ApplyStartupTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(gc.collect)
        self.addCleanup(self.root.destroy)
        self.models = tempfile.mkdtemp(prefix="ratmodels_")
        self.addCleanup(shutil.rmtree, self.models, True)
        self.tracker = RatTracker()
        self.camera = SimpleNamespace(tracking=False)
        self.camera.enable_tracking = lambda on: setattr(self.camera, "tracking", on)
        self.camera.tracking_enabled = lambda: self.camera.tracking
        self.camera.get_latest_frame = lambda: None
        self.camera.get_output_dir = lambda: self.models
        self.session = {"active": False, "starts": 0}
        opts = TV.TrackerTabOptions(load_host_files=False, model_dir=self.models)
        self.view = TV.TrackerControlView(self.root, tracker=self.tracker, camera=self.camera,
                                          options=opts,
                                          session_active=lambda: self.session["active"],
                                          session_start_count=lambda: self.session["starts"])
        self.addCleanup(self.view.close)
        self.view.widget().pack()
        self.client = _Client()
        p = mock.patch("tmaze.io.dlc_head_client.DlcHeadClient", return_value=self.client)
        p.start()
        self.addCleanup(p.stop)
        p2 = mock.patch("tmaze.io.dlc_head_client.load_config", return_value=self.client.cfg)
        p2.start()
        self.addCleanup(p2.stop)
        self.warn = mock.patch.object(TV.messagebox, "showwarning").start()
        self.addCleanup(mock.patch.stopall)

    def _model(self, name="animal_ratmodel_261219.npz"):
        path = os.path.join(self.models, name)
        open(path, "wb").close()
        return path

    def _apply(self, **kw):
        self.view.apply_startup(ts.parse(dict(RJ, **kw)), "RJ")
        return self.view._startup_var.get()

    def _poll(self):
        self.view._poll_dlc()
        return self.view._startup_var.get(), self.view.task_position_text()

    def test_everything_requested_comes_up_and_the_task_moves_to_the_head(self):
        path = self._model()
        with mock.patch.object(self.tracker, "load_model") as load, \
                mock.patch.object(self.tracker, "get_model", return_value=SimpleNamespace(
                    n=40, animal="600", coverage_ok=True)):
            text = self._apply()
            self.assertEqual(self.view.active_model_path(), path)
        load.assert_called_once_with(path)
        self.assertTrue(self.camera.tracking)
        self.assertEqual(self.view._model_status.get(),
                         "model: animal_ratmodel_261219.npz (n=40, cov, 600)")
        self.assertIn("RJ asked for: tracking on, model animal_ratmodel_261219.npz", text)
        self.assertIn("Model: animal_ratmodel_261219.npz loaded (n=40, rat 600); "
                      "no stored settings - your current tuning was kept", text)
        self.assertIn("DLC-Live: loading", text)
        text, pos = self._poll()
        self.assertIn("Task position: waiting for DLC-Live", text)
        self.assertEqual(pos, "Task position: centre of mass (head requested, DLC-Live loading)")
        self.client.state, self.client.ready = "ready", True
        text, pos = self._poll()
        self.assertIn("DLC-Live: ready", text)
        self.assertIn("Task position: head (CoM fallback)", text)
        self.assertEqual(pos, "Task position: head (CoM fallback)")
        self.warn.assert_not_called()

    def test_a_missing_model_is_reported_and_nothing_replaces_it(self):
        self._model("animal_ratmodel_rat600.npz")              # another model is there
        text = self._apply()
        self.assertIn("Model: failed: animal_ratmodel_261219.npz not found", text)
        self.assertFalse(self.tracker.has_model())
        self.assertIsNone(self.view.active_model_path())

    def test_the_model_reports_the_settings_it_restored(self):
        before = SimpleNamespace(**{n: 1 for n in TV._MODEL_REAPPLY_FIELDS})
        after = SimpleNamespace(**dict(vars(before), proc_max_w=2))
        note = self.view._model_settings_note(SimpleNamespace(acq_params=object()),
                                              before, after)
        self.assertEqual(note, "restored its settings: proc_max_w changed")

    def test_a_session_before_dlc_is_ready_keeps_the_centre_of_mass(self):
        self._apply(model="")
        self.session["active"] = True
        self.client.state, self.client.ready = "ready", True
        text, pos = self._poll()
        self.assertIn("not applied: a session or recording started before DLC-Live", text)
        self.assertEqual(pos, "Task position: centre of mass - locked until Stop")
        self.assertFalse(self.view._task_on_head())

    def test_a_short_session_while_loading_still_counts(self):
        self._apply(model="")
        self.session["active"] = True
        self._poll()
        self.session["active"] = False                 # stopped before DLC was ready
        self.client.state, self.client.ready = "ready", True
        text, pos = self._poll()
        self.assertIn("not applied: a session or recording started before DLC-Live", text)
        self.assertEqual(pos, "Task position: centre of mass")

    def test_session_entirely_between_polls_leaves_the_switch_to_the_operator(self):
        self._apply(model="")
        self.session.update(active=True, starts=1)
        self.session["active"] = False
        self.client.state, self.client.ready = "ready", True
        text, pos = self._poll()
        self.assertIn("not applied: a session or recording started", text)
        self.assertEqual(pos, "Task position: centre of mass")
        self.assertFalse(self.view._task_on_head())
        self.view._dlc_task_cb.invoke()
        self.assertTrue(self.view._task_on_head())
        self.assertIn("now head", self._poll()[0])

    def test_session_finished_before_delayed_startup_skips_all_automatic_steps(self):
        self.session["starts"] = 1
        self._model()
        with mock.patch.object(self.view, "_apply_model") as load:
            text = self._apply()
        self.assertIn("not applied", text)
        self.assertIn("session or recording", text)
        load.assert_not_called()
        self.assertFalse(self.camera.tracking)
        self.assertIsNone(self.view._dlc_client)
        self.assertFalse(self.view._task_on_head())

    def test_standalone_video_stopped_between_polls_also_blocks_the_switch(self):
        from tmaze.ui.camera_view import CameraView
        self.camera._rec_params = None
        self.camera.recording_started = lambda: CameraView.recording_started(self.camera)
        self._apply(model="")
        self.camera._rec_params = object()  # retained after the video closed
        self.client.state, self.client.ready = "ready", True
        text, _ = self._poll()
        self.assertIn("not applied: a session or recording started", text)
        self.assertFalse(self.view._task_on_head())

    def test_dlc_dying_mid_session_is_not_shown_as_head(self):
        self._apply(model="")
        self.client.state, self.client.ready = "ready", True
        self._poll()
        self.assertTrue(self.view._task_on_head())
        self.session["active"] = True
        self.client.state, self.client.error = "error", "helper died"
        text, pos = self._poll()
        self.assertTrue(self.view._task_on_head())     # kept on: logged as com_fallback
        self.assertEqual(pos, "Task position: centre of mass (DLC-Live stopped)"
                              " - locked until Stop")
        self.assertIn("DLC-Live: failed: helper died", text)
        self.assertIn("Task position: head (CoM fallback) (now centre of mass "
                      "(DLC-Live stopped))", text)

    def test_com_leaves_the_task_alone(self):
        self._apply(model="", task_position="com")
        self.client.state, self.client.ready = "ready", True
        text, pos = self._poll()
        self.assertFalse(self.view._task_on_head())
        self.assertEqual(pos, "Task position: centre of mass")
        self.assertNotIn("Task position", text)

    def test_a_step_that_raises_is_shown_and_the_rest_still_runs(self):
        with mock.patch.object(self.view, "_on_enable", side_effect=RuntimeError("cam")):
            text = self._apply(model="")
        self.assertIn("Tracking: failed: RuntimeError: cam", text)
        self.assertIn("DLC-Live: loading", text)

    def test_a_dlc_failure_is_shown_and_the_task_stays_on_the_centre_of_mass(self):
        self._apply(model="")
        self.client.state, self.client.error = "error", "helper died\nmore"
        text, pos = self._poll()
        self.assertIn("DLC-Live: failed: helper died", text)
        self.assertIn("Task position: not applied: DLC-Live is off", text)
        self.assertEqual(pos, "Task position: centre of mass")

    def test_the_operator_can_switch_dlc_off_before_it_is_ready(self):
        self._apply(model="")
        self.view._dlc_var.set(False)
        self.view._on_dlc_toggle()
        self.client.ready = True                       # too late: not applied
        text, _ = self._poll()
        self.assertIn("DLC-Live: switched off by the operator", text)
        self.assertIn("Task position: not applied", text)
        self.assertFalse(self.view._task_on_head())

    def test_no_camera_fails_tracking(self):
        self.view._camera = None
        text = self._apply(model="", dlc_live=False, task_position="com")
        self.assertIn("Tracking: failed: no camera", text)

    def test_a_bad_block_is_shown(self):
        self.view.show_startup_error("RJ", "unknown setting(s) modle")
        self.assertIn("RJ: not applied - unknown setting(s) modle",
                      self.view._startup_var.get())
        self.assertFalse(self.camera.tracking)


if __name__ == "__main__":
    unittest.main()
