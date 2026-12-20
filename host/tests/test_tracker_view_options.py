"""
test_tracker_view_options.py - the Tracking tab's host options (ADR-0213).

The default options must keep the live rig's behaviour: load host/roi_polygon.json
and host/landmarks.json at start, save to and delete those files. The offline
workbench's options must never read or write them. The host files are pointed at
a temp folder for every test, so the real host/ files are never touched.

Needs Tk + numpy + OpenCV + Pillow (skips otherwise).

Run from host/:  python -m unittest tests.test_tracker_view_options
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
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from tmaze.core.head_filter import OK, HeadSample

try:
    import cv2
    import numpy as np
    from tmaze.ui import tracker_view as TV
    from tmaze.vision import tracker as TV_TRACKER
    from tmaze.vision.tracker import HEAD_COLOR, RatTracker, TrackResult, draw_overlay
    _DEPS = TV.TrackerControlView._missing_dependency() is None
except Exception:  # pragma: no cover
    _DEPS = False

_ROI = [[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]]
_LM = [{"kind": "custom", "label": "p", "x": 0.5, "y": 0.5}]

WORKBENCH = None if not _DEPS else TV.TrackerTabOptions(
    load_host_files=False, ask_before_saving=True, show_preview=False,
    hide=frozenset({TV.HIDE_ENABLE, TV.HIDE_GRAB_BG, TV.HIDE_LED_BOARD,
                    TV.HIDE_TRACK_LOG}))


def _texts(widget):
    """{button/checkbox text: widget} for every descendant."""
    out = {}
    for child in widget.winfo_children():
        try:
            t = child.cget("text")
            if t:
                out[str(t)] = child
        except tk.TclError:
            pass
        out.update(_texts(child))
    return out


def _shown(widget, top) -> bool:
    """True when ``widget`` and every container up to ``top`` is laid out."""
    w = widget
    while w is not None and w is not top:
        if w.winfo_manager() == "":
            return False
        w = w.master
    return True


def _read(path) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


@unittest.skipUnless(_DEPS, "needs numpy, OpenCV, Pillow")
class TestTrackerTabOptions(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:            # no display (headless CI)
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.tmp = tempfile.mkdtemp(prefix="tracker_tab_")
        self.roi_path = os.path.join(self.tmp, "roi_polygon.json")
        self.lm_path = os.path.join(self.tmp, "landmarks.json")
        with open(self.roi_path, "w", encoding="utf-8") as f:
            json.dump({"polygon_norm": _ROI}, f)
        with open(self.lm_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "landmarks": _LM}, f)
        self.patches = [mock.patch.object(TV, "ROI_PATH", self.roi_path),
                        mock.patch.object(TV, "LANDMARKS_PATH", self.lm_path)]
        for p in self.patches:
            p.start()
        self.views = []

    def tearDown(self):
        for v in self.views:
            v.close()
        for p in self.patches:
            p.stop()
        self.root.destroy()
        self.views = []
        # Free the views' Tk variables NOW, on the main thread: left to a later
        # garbage collection they can be freed on another test's worker thread,
        # which aborts the whole run ("Tcl_AsyncDelete: ... wrong thread").
        gc.collect()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _view(self, options=None, tracker=None):
        tracker = tracker or RatTracker()
        v = TV.TrackerControlView(self.root, tracker=tracker, camera=None, options=options)
        v.widget().pack()
        self.root.update_idletasks()
        self.views.append(v)
        return v, tracker

    def test_default_loads_host_files_and_shows_everything(self):
        v, tr = self._view()
        self.assertIsNotNone(tr.get_roi_polygon())
        self.assertEqual(len(tr.get_landmarks()), 1)
        w = _texts(v.widget())
        for text in ("Enable tracking", "Grab background", "Define LED board region...",
                     "Start track log", "Save ROI", "Show mask (tracked blob in green)"):
            self.assertIn(text, w)
            self.assertTrue(_shown(w[text], v.widget()), text)
        self.assertNotIn("Save landmarks...", w)

    def test_default_saves_and_deletes_host_files(self):
        v, tr = self._view()
        os.remove(self.roi_path)
        v._save_roi()
        self.assertTrue(os.path.isfile(self.roi_path))
        os.remove(self.lm_path)
        v._on_landmarks_committed(_LM)
        self.assertTrue(os.path.isfile(self.lm_path))
        v._clear_landmarks()
        self.assertFalse(os.path.exists(self.lm_path))

    def test_default_keeps_enrich_off(self):
        _, tr = self._view()
        self.assertFalse(tr.get_params().adapt_enrich)

    def test_workbench_never_reads_host_files(self):
        _, tr = self._view(WORKBENCH)
        self.assertIsNone(tr.get_roi_polygon())
        self.assertEqual(tr.get_landmarks(), [])

    def test_workbench_hides_live_only_controls(self):
        v, _ = self._view(WORKBENCH)
        w = _texts(v.widget())
        for text in ("Enable tracking", "Grab background", "Define LED board region...",
                     "Start track log", "Show mask (tracked blob in green)"):
            self.assertFalse(_shown(w[text], v.widget()), text)
        self.assertIn("Save ROI...", w)
        self.assertIn("Save landmarks...", w)

    def test_workbench_saves_only_where_asked(self):
        v, tr = self._view(WORKBENCH)
        before = {p: _read(p) for p in (self.roi_path, self.lm_path)}
        tr.set_roi_polygon([tuple(p) for p in _ROI])
        chosen = os.path.join(self.tmp, "chosen", "my_roi.json")
        with mock.patch.object(TV.filedialog, "asksaveasfilename", return_value=chosen):
            v._save_roi()
        self.assertTrue(os.path.isfile(chosen))
        with mock.patch.object(TV.filedialog, "asksaveasfilename", return_value=""):
            v._save_roi()                     # cancelled dialog: nothing written
        v._on_landmarks_committed(_LM)        # in memory only
        self.assertEqual(len(tr.get_landmarks()), 1)
        lm_chosen = os.path.join(self.tmp, "chosen", "my_lm.json")
        with mock.patch.object(TV.filedialog, "asksaveasfilename", return_value=lm_chosen):
            v._save_landmarks_as()
        self.assertTrue(os.path.isfile(lm_chosen))
        v._clear_landmarks()
        after = {p: _read(p) for p in (self.roi_path, self.lm_path)}
        self.assertEqual(before, after)

    def test_enrich_follows_tracker_and_refresh(self):
        tr = RatTracker()
        tr.update_params(adapt_enrich=True, thresh=33)
        v, _ = self._view(WORKBENCH, tracker=tr)
        self.assertTrue(tr.get_params().adapt_enrich)   # not reset by the tab
        self.assertEqual(tr.get_params().thresh, 33)
        tr.update_params(thresh=55, adapt_enrich=False)
        v.refresh_from_tracker()
        self.assertEqual(int(v._sliders["thresh"][0].get()), 55)
        self.assertFalse(v._enrich_var.get())

    def test_active_paths(self):
        v, _ = self._view(WORKBENCH)
        self.assertIsNone(v.active_blocker_model_path())
        v.set_active_paths("m.npz", "b.npz")
        self.assertEqual(v.active_model_path(), "m.npz")
        self.assertEqual(v.active_blocker_model_path(), "b.npz")
        v._clear_blocker()
        self.assertIsNone(v.active_blocker_model_path())

    def test_a_new_model_forgets_the_loaded_model_file(self):
        """FW-0080: after Load model -> Register rat -> finish, no file
        describes the tracker's model, so Session Start must copy nothing."""
        from tmaze.vision.tracker import RatModel
        v, tr = self._view()
        tr.set_model(RatModel())
        v.set_active_paths("loaded.npz", "blk.npz")
        tr.set_model(RatModel())                 # what a finished registration does
        self.assertIsNone(v.active_model_path())
        self.assertEqual(v.active_blocker_model_path(), "blk.npz")

    def test_a_registration_that_captured_nothing_keeps_the_file(self):
        """Register -> Finish with no rat in view keeps the loaded model
        tracking, so its file must still be copied at Start."""
        from tmaze.vision.tracker import RatModel
        v, tr = self._view()
        tr.set_model(RatModel())
        v.set_active_paths("loaded.npz", None)
        with mock.patch.object(tr, "is_registering", return_value=True), \
                mock.patch.object(tr, "finalize_registration") as fin:
            v._toggle_register()
        fin.assert_called_once()
        self.assertEqual(v.active_model_path(), "loaded.npz")

    def test_a_new_blocker_forgets_the_loaded_blocker_file(self):
        from tmaze.vision.tracker import RatModel
        v, tr = self._view()
        tr._blocker_model = RatModel()
        v.set_active_paths(None, "blk.npz")
        self.assertEqual(v.active_blocker_model_path(), "blk.npz")
        tr._blocker_model = RatModel()           # a finished blocker registration
        self.assertIsNone(v.active_blocker_model_path())

    def test_save_model_names_shaping_changes_since_registration(self):
        """ADR-0253: the save message lists measurement settings that differ
        from registration; no message when nothing differs."""
        from tmaze.vision.tracker import RatModel, TrackerParams
        v, tr = self._view()
        model = RatModel()
        model.acq_params = replace(TrackerParams(), thresh=19)
        tr.set_model(model)
        tr.update_params(thresh=19)
        path = os.path.join(self.tmp, "m.npz")
        with mock.patch.object(TV.filedialog, "asksaveasfilename", return_value=path), \
                mock.patch.object(TV.messagebox, "showinfo") as info, \
                mock.patch.object(tr, "save_model", return_value=True) as save:
            v._save_model()
            info.assert_not_called()
            tr.update_params(thresh=10)
            v._save_model()
        self.assertEqual(save.call_count, 2)
        info.assert_called_once()
        self.assertIn("thresh: 19 -> 10", info.call_args[0][1])
        self.assertEqual(v.active_model_path(), path)

    def test_on_event_reports_file_changes(self):
        events = []
        opts = replace(WORKBENCH, on_event=lambda *e: events.append(e))
        v, _ = self._view(opts)
        v._on_roi_committed([tuple(p) for p in _ROI])
        v._clear_region()
        v._on_landmarks_committed(_LM)
        roi_chosen = os.path.join(self.tmp, "chosen_roi.json")
        v._on_roi_committed([tuple(p) for p in _ROI])
        with mock.patch.object(TV.filedialog, "asksaveasfilename", return_value=roi_chosen):
            v._save_roi()
        v._clear_blocker()
        self.assertEqual(events, [("roi", "edit", None), ("roi", "clear", None),
                                  ("landmarks", "edit", None), ("roi", "edit", None),
                                  ("roi", "save", roi_chosen), ("blocker", "clear", None)])

    def test_head_tracking_off_by_default_and_loads_the_shipped_model(self):
        v, tr = self._view()
        self.assertFalse(v._head_var.get())
        self.assertIsNone(tr.get_head())
        self.assertTrue(v._head_show_var.get())
        v._head_var.set(True)
        v._on_head_toggle()
        self.assertIsNotNone(tr.get_head())
        self.assertIn("head_net.onnx", v._head_status.get())
        v._head_var.set(False)
        v._on_head_toggle()
        self.assertIsNone(tr.get_head())

    def test_head_tracking_is_locked_while_recording(self):
        v, tr = self._view()
        v._camera = SimpleNamespace(is_recording=lambda: True)
        v._head_var.set(True)
        v._on_head_toggle()
        self.assertFalse(v._head_var.get())
        self.assertIsNone(tr.get_head())
        v._poll_head()
        self.assertEqual(str(v._head_cb.cget("state")), "disabled")

    def test_missing_model_keeps_head_tracking_off(self):
        v, tr = self._view()
        from tmaze.vision import head_live
        with mock.patch.object(head_live.LiveHead, "load", side_effect=ValueError("nope")), \
                mock.patch.object(TV.messagebox, "showwarning") as warn:
            v._head_var.set(True)
            v._on_head_toggle()
        self.assertFalse(v._head_var.get())
        self.assertIsNone(tr.get_head())
        self.assertIn("nope", warn.call_args[0][1])

    def test_a_network_error_unticks_the_box(self):
        v, tr = self._view()
        v._head_var.set(True)
        v._on_head_toggle()
        tr._head_error = "head tracking stopped: boom"
        v._poll_head()
        self.assertFalse(v._head_var.get())
        self.assertIn("boom", v._head_status.get())

    def _dlc_task_in_unfilmed_session(self):
        """Task on the DLC head, a session running, the camera not recording
        (video off by choice or lost)."""
        v, tr = self._view()
        if v._task_selector() is None:
            self.skipTest("tracker has no task position selector")
        session = {"active": True}
        v._session_active = lambda: session["active"]
        v._camera = SimpleNamespace(is_recording=lambda: False)
        v._set_dlc_task(True)
        self.assertTrue(v._task_on_head())
        return v, session

    def test_dlc_task_switch_is_locked_for_the_whole_session(self):
        """D-08 (ADR-0230, ADR-0321): Phase 3's position source can't drift
        during an unfilmed part of a session."""
        v, session = self._dlc_task_in_unfilmed_session()
        v._dlc_client = SimpleNamespace(ready=True, state="ready", cfg=None,
                                        stats=lambda now: {}, recording=False)
        v._dlc_task_var.set(False)
        v._on_dlc_task_toggle()
        self.assertTrue(v._task_on_head())
        self.assertTrue(v._dlc_task_var.get())
        self.assertIn("session", v._dlc_status.get())
        with mock.patch.object(TV, "dlc_status_text", return_value="dlc: ready"):
            v._poll_dlc()
        self.assertEqual(str(v._dlc_task_cb.cget("state")), "disabled")

    def test_a_helper_failure_mid_session_keeps_the_task_on_com_fallback(self):
        v, session = self._dlc_task_in_unfilmed_session()
        v._dlc_client = SimpleNamespace(ready=False, state="error",
                                        error="helper died", close=lambda: None)
        v._dlc_var.set(True)
        with mock.patch.object(TV.messagebox, "showwarning") as warn:
            v._poll_dlc()
        self.assertIn("com_fallback", warn.call_args[0][1])
        self.assertTrue(v._task_on_head())             # logged as com_fallback
        v._poll_dlc()
        self.assertTrue(v._task_on_head())
        self.assertIn("CoM fallback", v._dlc_status.get())
        session["active"] = False                      # Stop
        v._poll_dlc()
        self.assertFalse(v._task_on_head())

    def test_a_request_is_not_a_capture(self):
        """ADR-0334: Grab background only asks for the next processed frame;
        the status and button change when the capture really happens, and the
        mask then shows beside the camera."""
        v, tr = self._view()
        v._preview_loop = mock.Mock()           # the test view has no live loop
        self.assertIn("Background: none", v._bg_status.get())
        v._grab_bg()
        self.assertIn("Capture requested", v._bg_status.get())
        self.assertIn("turn on Enable tracking", v._bg_status.get())
        self.assertEqual(str(v._grab_bg_btn.cget("text")), "Grab background")
        self.assertFalse(v._show_mask_var.get())
        frame = np.zeros((48, 64, 3), np.uint8)
        tr.process(frame)                       # what the camera thread does
        v._poll()
        self.assertTrue(v._bg_status.get().startswith("Background captured "))
        self.assertIn("Check the mask with the maze empty", v._bg_status.get())
        self.assertEqual(str(v._grab_bg_btn.cget("text")), "Recapture background")
        self.assertTrue(v._show_mask_var.get())
        self.assertIn("while tracking is on", str(v._mask_label.cget("text")))
        # A recapture request keeps naming the background still in use.
        v._grab_bg()
        self.assertIn("still using the", v._bg_status.get())
        v._show_mask_var.set(False)             # the operator hides it again
        v._on_show_mask()
        v._poll()
        self.assertFalse(v._show_mask_var.get())   # only a new capture reopens it
        tr.process(frame)
        v._poll()
        self.assertTrue(v._show_mask_var.get())

    def test_no_stale_mask_under_a_captured_status(self):
        v, tr = self._view()
        v._preview_loop = mock.Mock()
        v._show_mask_var.set(True)
        disp = np.zeros((120, 160, 3), np.uint8)
        good = TrackResult(False, "ACQUIRING")
        good.mask = np.zeros((48, 64), np.uint8)
        bad = TrackResult(False, TV_TRACKER.STATE_REF_MISMATCH)
        with mock.patch.object(v, "tracking_running", return_value=True), \
                mock.patch.object(tr, "snapshot_result", return_value=good):
            v._draw_preview(disp, 1.0)
        self.assertEqual(v._mask_size, (160, 120))      # the preview's width
        self.assertEqual(str(v._mask_label.cget("text")), "")
        with mock.patch.object(v, "tracking_running", return_value=True), \
                mock.patch.object(tr, "snapshot_result", return_value=bad):
            v._draw_preview(disp, 1.0)
        self.assertIn("does not match", str(v._mask_label.cget("text")))
        self.assertEqual(v._mask_size, (0, 0))
        self.assertEqual(v._photo_mask.width(), 160)    # the note keeps the width

    def test_workbench_status_is_neutral(self):
        v, tr = self._view(WORKBENCH)
        self.assertEqual(v._bg_status.get(), "Background: none")
        tr.grab_background()
        tr.process(np.zeros((48, 64, 3), np.uint8))
        v._poll()
        self.assertEqual(v._bg_status.get(), "Background: set")
        self.assertFalse(v._show_mask_var.get())

    def test_mask_and_camera_share_one_width(self):
        v, tr = self._view()
        loop = v._preview_loop = mock.Mock()
        with mock.patch.object(v._viewcol, "winfo_width", return_value=1000):
            v._show_mask_var.set(True)
            v._on_show_mask()
            loop.set_max_w.assert_called_with(488)
            v._show_mask_var.set(False)
            v._on_show_mask()
            loop.set_max_w.assert_called_with(TV.PREVIEW_MAX_W)
        mask = np.zeros((48, 64), np.uint8)
        v._render_mask(mask, width=320)
        self.assertEqual(v._mask_size, (320, 240))

    def test_show_on_preview_drives_the_tracker(self):
        v, tr = self._view()
        v._head_show_var.set(False)
        v._on_head_show()
        self.assertFalse(tr.head_overlay())


@unittest.skipUnless(_DEPS, "needs numpy, OpenCV")
class TestBackgroundCheck(unittest.TestCase):
    NOW = 1_800_000_000.0

    def text(self, pending, at, seq=1, tracking=True):
        from tmaze.vision.tracker import BackgroundStatus
        return TV.background_text(BackgroundStatus(pending, at, seq), self.NOW, tracking)

    def test_wording(self):
        clock = time.strftime("%H:%M:%S", time.localtime(self.NOW - 300))
        self.assertEqual(self.text(False, None, 0),
                         "Background: none. Grab one with the maze empty.")
        self.assertEqual(self.text(False, self.NOW - 300),
                         f"Background captured {clock} (5 min ago). "
                         "Check the mask with the maze empty.")
        self.assertIn("(just now)", self.text(False, self.NOW - 5))
        self.assertIn("(3 h ago)", self.text(False, self.NOW - 3 * 3600 - 10))
        self.assertEqual(self.text(True, None, 0, tracking=True),
                         "Capture requested - waiting for a camera frame.")
        self.assertIn(f"still using the {clock} background",
                      self.text(True, self.NOW - 300, tracking=False))

    def test_another_day_shows_the_date(self):
        day_before = self.NOW - 26 * 3600
        self.assertIn(time.strftime("%Y-%m-%d", time.localtime(day_before)),
                      self.text(False, day_before))

    def test_tracker_records_completed_captures(self):
        tr = RatTracker()
        st = tr.background_status()
        self.assertEqual((st.pending, st.captured_at, st.seq), (False, None, 0))
        tr.grab_background()
        self.assertTrue(tr.background_status().pending)
        tr.process(np.zeros((48, 64, 3), np.uint8))
        st = tr.background_status()
        self.assertFalse(st.pending)
        self.assertIsNotNone(st.captured_at)
        self.assertEqual(st.seq, 1)
        tr.clear_background()
        st = tr.background_status()
        self.assertIsNone(st.captured_at)
        self.assertEqual(st.seq, 1)

    def test_label_to_norm(self):
        # A non-expanding label: the image plus a 2 px border on every side.
        self.assertEqual(TV.label_to_norm(22, 12, 44, 24, 40, 20, anchor_top=True),
                         (0.5, 0.5))
        self.assertEqual(TV.label_to_norm(60, 50, 120, 100, 40, 20), (0.5, 0.5))
        self.assertIsNone(TV.label_to_norm(1, 1, 44, 24, 40, 20, anchor_top=True))
        self.assertIsNone(TV.label_to_norm(5, 5, 10, 10, 0, 0))

    def test_a_width_change_drops_the_capture_time(self):
        tr = RatTracker()
        tr.grab_background()
        tr.process(np.zeros((48, 64, 3), np.uint8))
        tr.update_params(proc_max_w=tr.get_params().proc_max_w // 2)
        self.assertIsNone(tr.background_status().captured_at)

    def test_pending_until_the_reference_is_stored(self):
        tr = RatTracker()
        tr.grab_background()
        seen = []
        real = cv2.cvtColor

        def spy(*a, **k):                 # runs between the two locked blocks
            seen.append(tr.background_status().pending)
            return real(*a, **k)
        with mock.patch.object(TV_TRACKER.cv2, "cvtColor", side_effect=spy):
            tr.process(np.zeros((48, 64, 3), np.uint8))
        self.assertTrue(seen and seen[0])
        self.assertFalse(tr.background_status().pending)


@unittest.skipUnless(_DEPS, "needs numpy, OpenCV")
class TestDrawOverlayToggles(unittest.TestCase):
    def test_roi_toggle(self):
        tr = RatTracker()
        tr.set_roi_polygon([tuple(p) for p in _ROI])
        on = np.zeros((100, 100, 3), np.uint8)
        off = on.copy()
        draw_overlay(on, 1.0, tr, None)
        draw_overlay(off, 1.0, tr, None, draw_roi=False)
        self.assertGreater(int(on.sum()), 0)
        self.assertEqual(int(off.sum()), 0)

    def test_head_point_follows_the_display_switch(self):
        tr = RatTracker()
        r = TrackResult(True, "TRACKING")
        r.head = HeadSample(True, OK, {"head": (50.0, 50.0), "neck": (40.0, 50.0)}, 0.0)
        on = np.zeros((100, 100, 3), np.uint8)
        draw_overlay(on, 1.0, tr, r)
        self.assertTrue(np.all(on[50, 50] == HEAD_COLOR))
        self.assertTrue(np.all(on[50, 80] == HEAD_COLOR))       # the arrow points right
        tr.set_head_overlay(False)
        off = np.zeros((100, 100, 3), np.uint8)
        draw_overlay(off, 1.0, tr, r)
        self.assertFalse(np.any(np.all(off == HEAD_COLOR, axis=2)))

    def test_dlc_head_point_follows_its_display_switch(self):
        from tmaze.core.dlc_head import DlcHeadSample
        from tmaze.vision.tracker import DLC_HEAD_COLOR
        tr = RatTracker()
        s = DlcHeadSample(1, "ok", points={"head_center": (50.0, 50.0, 0.9),
                                           "nose": (70.0, 50.0, 0.9), "neck": (30.0, 50.0, 0.9)})
        tr.set_dlc_head(SimpleNamespace(latest=lambda: s))
        r = TrackResult(True, "TRACKING")
        on = np.zeros((100, 100, 3), np.uint8)
        draw_overlay(on, 1.0, tr, r)
        self.assertTrue(np.all(on[50, 50] == DLC_HEAD_COLOR))
        b, g, r_ = on[50, 65]                                    # head-direction line
        self.assertTrue(b > 0 and r_ > 0 and g == 0)            # (anti-aliased magenta)
        tr.set_dlc_head_overlay(False)
        off = np.zeros((100, 100, 3), np.uint8)
        draw_overlay(off, 1.0, tr, r)
        self.assertFalse(np.any(np.all(off == DLC_HEAD_COLOR, axis=2)))

    def test_dlc_parts_dlc_could_not_place_are_skipped(self):
        from tmaze.core.dlc_head import DlcHeadSample
        from tmaze.vision.tracker import DLC_HEAD_COLOR, draw_dlc_head
        nan = float("nan")
        img = np.zeros((100, 100, 3), np.uint8)
        draw_dlc_head(img, 1.0, DlcHeadSample(1, "low", points={"head_center": (nan, nan, 0.0)}))
        draw_dlc_head(img, 1.0, DlcHeadSample(1, "ok", points={
            "head_center": (50.0, 50.0, 0.9), "nose": (nan, nan, 0.0), "neck": (30.0, 50.0, 0.9)}))
        self.assertTrue(np.all(img[50, 50] == DLC_HEAD_COLOR))

    def test_dlc_line_runs_neck_through_head_and_needs_a_trusted_neck(self):
        from tmaze.core.dlc_head import DlcHeadSample
        from tmaze.vision.tracker import HEAD_ARROW_PX, draw_dlc_head

        def drawn(neck_lk, nose):
            img = np.zeros((100, 140, 3), np.uint8)
            draw_dlc_head(img, 1.0, DlcHeadSample(1, "ok", points={
                "head_center": (50.0, 50.0, 0.9), "nose": nose, "neck": (40.0, 50.0, neck_lk)}))
            return img

        # The nose is ignored: the line goes on past the head, along neck -> head.
        img = drawn(0.9, (50.0, 90.0, 0.95))
        self.assertGreater(img[50, 50 + HEAD_ARROW_PX - 2].sum(), 0)
        self.assertGreater(img[50, 42].sum(), 0)
        self.assertEqual(img[80, 50].sum(), 0)
        # An untrusted neck: the dot only.
        img = drawn(0.3, (70.0, 50.0, 0.95))
        self.assertEqual(img[50, 70].sum(), 0)
        self.assertGreater(img[50, 50].sum(), 0)


@unittest.skipUnless(_DEPS, "needs numpy, OpenCV, Pillow")
class TestDlcStatusText(unittest.TestCase):
    STATS = {"window_s": 10.0, "since": "recording",
             "recent": {"latency_ms": 21.4, "skipped_frac": 0.11, "sent": 8, "skipped": 1},
             "total": {"latency_ms": None, "skipped_frac": 0.0, "sent": 0, "skipped": 0}}

    def test_three_lines_recent_and_total(self):
        from tmaze.core.recent_tally import TallySnapshot
        task = TallySnapshot(recent={"dlc": 3, "com_fallback": 1},
                             total={"dlc": 8, "dlc_hold": 2})
        lines = TV.dlc_status_text(self.STATS, task, recording=True).splitlines()
        self.assertEqual(lines, [
            "dlc: ready - recording - task on head",
            "last 10 s: 21 ms/frame (median), 11% skipped (helper busy) "
            "| task: dlc 75%, com_fallback 25%",
            "since recording started: -/frame (mean), 0% skipped (helper busy) "
            "| task: dlc 80%, dlc_hold 20%"])

    def test_rejected_heads_are_counted(self):
        from tmaze.core.recent_tally import TallySnapshot
        task = TallySnapshot(recent={"dlc": 3}, total={"dlc": 8})
        rejected = TallySnapshot(recent={}, total={"rejected": 5})
        lines = TV.dlc_status_text(self.STATS, task, True, rejected).splitlines()
        self.assertNotIn("off the body", lines[1])
        self.assertTrue(lines[2].endswith("| head off the body: 5 frames"))

    def test_task_on_com_has_no_task_shares(self):
        stats = dict(self.STATS, since="helper")
        lines = TV.dlc_status_text(stats, None, recording=False).splitlines()
        self.assertEqual(lines[0], "dlc: ready - task on CoM")
        self.assertTrue(lines[2].startswith("since DLC started:"))
        self.assertNotIn("task:", lines[1] + lines[2])


if __name__ == "__main__":
    unittest.main()
