"""
test_camera_view_recording.py - Stop/Start safety of the camera recording.

Drives the REAL ``CameraView.start_recording`` / ``stop_recording`` and the real
encode thread (``_encode_loop``) with no camera, no Tk window and no video
encoder: the instance is built without ``__init__``, its Tk widgets are stubs,
and the file-writing helpers are replaced by fakes that record what happened.
Checks the fixes in docs/decisions/0240: Stop waits for the file to be closed,
Start refuses while it is still closing, a rapid Stop -> Start never sends frames
into the previous file, the sidecar header names the canonical animal, the
.pfs button is locked while recording, a .pfs load puts the transport settings
back, the H.264 thread cap reaches the encoder, and worker-thread UI calls never
block (nor does one failing call drop the rest).

Run from host/:  python -m unittest tests.test_camera_view_recording
"""

from __future__ import annotations

import csv
import io
import os
import queue
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

try:
    import numpy as np
    from tmaze.core import runtime_errors
    from tmaze.ui import camera_view as CV
except Exception as exc:  # pragma: no cover - deps missing
    raise unittest.SkipTest(f"camera_view unavailable: {exc}")

# Generous ceilings so a loaded machine can't flake; the work is milliseconds.
WAIT_S = 3.0
# How long the fake writer takes to "finish" a file (a real H.264 flush).
FAKE_CLOSE_S = 0.3


class _Var:
    def __init__(self, value):
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        self._value = value


class _Widget:
    def __init__(self):
        self.state = None

    def configure(self, **kw):
        self.state = kw.get("state", self.state)


class _Undistorter:
    calibration = None

    def is_active(self):
        return False


class _AliveThread:
    """Stands in for a running encode thread where the test drives none."""

    def is_alive(self):
        return True


def _make_view(out_dir: str) -> "CV.CameraView":
    v = CV.CameraView.__new__(CV.CameraView)
    v._encode_thread = _AliveThread()
    v._stop = threading.Event()
    v._recording = threading.Event()
    v._writer_closed = threading.Event()
    v._writer_closed.set()
    v._rec_state_lock = threading.Lock()
    v._ui_calls = queue.SimpleQueue()
    v._latest_lock = threading.Lock()
    v._latest_frame = np.zeros((4, 6, 3), dtype=np.uint8)
    v._latest_block_id = None
    v._queue = queue.Queue(maxsize=64)
    v._rec_params = None
    v._counters_lock = threading.Lock()
    v._counters = CV._Counters()
    v._rec_counter_baseline = {}
    v._rec_first_hu = v._rec_last_hu = None
    v._encode_error_posted = False
    v._tracker = None
    v._animal_id = ""
    v._latest_rig_ms = ""
    v._cam_fps = 25.0
    v._cam_tick_hz = CV.CAM_TICK_HZ_DEFAULT
    v._cam_tick_hz_source = "default"
    v._cam_settings_lock = threading.Lock()
    v._cam_settings = {}
    v._undistorter = _Undistorter()
    v._undistort_enabled = False
    v._can_record = True
    v._record_btn = _Widget()
    v._format_combo = _Widget()
    v._crf_spin = _Widget()
    v._pfs_btn = _Widget()
    v._outdir_var = _Var(out_dir)
    v._format_var = _Var(CV.RECORD_FORMATS[0][0])
    v._crf_var = _Var(CV.DEFAULT_CRF)
    v._pfs_var = _Var("(camera defaults)")
    v.warnings = []
    v._show_warning = v.warnings.append

    # Fake file writing: remember which recording each frame went into.
    v.opened, v.closed, v.stats, v.frames = [], [], [], []

    def open_outputs(params):
        v.opened.append(params)
        return object(), None, params    # (writer, csv_file, csv_writer)

    def write_frame(_writer, csv_writer, idx, _frame, meta):
        v.frames.append((csv_writer.video_path, meta[0]))
        return True

    def flush_remaining(writer, csv_writer, saved_idx, skip=False):
        while True:
            try:
                frame, meta = v._queue.get_nowait()
            except queue.Empty:
                return True
            write_frame(writer, csv_writer, saved_idx, frame, meta)

    def close_outputs(_writer, _csv):
        time.sleep(FAKE_CLOSE_S)
        v.closed.append(time.monotonic())
        return "", True

    v._open_outputs = open_outputs
    v._write_frame = write_frame
    v._flush_remaining = flush_remaining
    v._close_outputs = close_outputs
    v._write_camera_stats = lambda params: v.stats.append(params)
    v._stop_dlc_head_file = lambda: None
    return v


class CameraRecordingSyncTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="test_camera_rec_")
        self.v = _make_view(self.out)
        self.enc = threading.Thread(target=self.v._encode_loop, daemon=True)
        self.v._encode_thread = self.enc
        self.enc.start()
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        self.v._stop.set()
        self.enc.join(WAIT_S)

    def _feed(self, tag: float, n: int = 3) -> None:
        """What the grab thread does while recording: queue frames."""
        for i in range(n):
            meta = (tag + i, "", "", "", (), "", (), ())
            self.v._enqueue(self.v._latest_frame, meta)

    def _wait_open(self, count: int) -> None:
        deadline = time.monotonic() + WAIT_S
        while len(self.v.opened) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(len(self.v.opened), count, "encode thread never opened")

    def test_session_waits_for_encoder_refusal(self):
        self.v._open_outputs = lambda params: (None, None, None)
        self.assertFalse(self.v.start_recording("000_a", out_dir=self.out, session_t0={}))
        self.assertFalse(self.v.is_recording())
        self.assertTrue(self.v._writer_closed.wait(WAIT_S))

    def test_late_open_cannot_satisfy_retry(self):
        entered, release = threading.Event(), threading.Event()
        original = self.v._open_outputs

        def stalled(params):
            entered.set()
            release.wait(WAIT_S)
            return original(params)

        self.v._open_outputs = stalled
        self.v._close_outputs = lambda *_: (self.v.closed.append(True) or "000_a.mkv", True)
        try:
            with mock.patch.object(CV, "WRITER_OPEN_TIMEOUT_S", 0.6):
                ready = self.v.start_recording("000_a", out_dir=self.out, session_t0={})
            self.assertTrue(entered.wait(WAIT_S))
            self.assertFalse(ready)
            self.assertFalse(self.v.is_recording())
            self.assertFalse(self.v.start_recording("000_b", out_dir=self.out, session_t0={}))
        finally:
            release.set()
        self.assertTrue(self.v._writer_closed.wait(WAIT_S))
        self.assertEqual(len(self.v.closed), 1)
        self.v._run_ui_calls()
        self.assertIn("incomplete", self.v._conn_status.lower())
        self.assertNotIn("Saved recording", self.v._conn_status)
        self.v._open_outputs = original
        self.assertTrue(self.v.start_recording("000_c", out_dir=self.out, session_t0={}))
        self.assertEqual(len(self.v.opened), 2)
        self.assertTrue(self.v.current_recording_path().endswith("000_c.mkv")
                        or self.v.current_recording_path().endswith("000_c.mp4"))

    def test_handoff_refuses_a_stalled_frame_and_does_not_report_saved(self):
        entered, release = threading.Event(), threading.Event()

        def stalled(*args):
            entered.set()
            return release.wait(WAIT_S)

        self.v._write_frame = stalled
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out, session_t0={}))
        self._feed(100, n=1)
        try:
            self.assertTrue(entered.wait(WAIT_S))
            with mock.patch.object(CV, "WRITER_OPEN_TIMEOUT_S", 0.05):
                with self.assertRaisesRegex(RuntimeError, "not responding"):
                    with self.v.recording_handoff(self.v.current_recording_path()):
                        self.fail("Task released while writer was blocked")
        finally:
            release.set()
        self.v.stop_recording()
        self.v._run_ui_calls()
        self.assertIn("incomplete", self.v._conn_status.lower())

    def test_only_a_confirmed_session_reports_saved(self):
        self.v._close_outputs = lambda *_: (self.v._rec_params.video_path, True)
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out, session_t0={}))
        with self.v.recording_handoff(self.v.current_recording_path()):
            self.assertFalse(self.v._rec_params.accepted)
        self.v.stop_recording()
        self.v._run_ui_calls()
        self.assertIn("Saved recording: 000_a", self.v._conn_status)

    def test_sidecar_open_failure_closes_the_video(self):
        params = CV._RecParams("a.mkv", "a.csv", 25.0, (6, 4), {})
        with mock.patch.object(CV, "_VideoWriter") as video, \
                mock.patch("builtins.open", side_effect=PermissionError("locked")):
            self.assertEqual(CV.CameraView._open_outputs(self.v, params), (None, None, None))
        video.return_value.close.assert_called_once()

    def test_stop_returns_only_after_the_file_is_closed(self):
        self.assertTrue(self.v.start_recording("000_20261204_120000",
                                               out_dir=self.out))
        self._wait_open(1)
        self._feed(100.0)
        self.assertTrue(self.v.stop_recording())
        # Closed + camera_stats written before stop_recording returned.
        self.assertEqual(len(self.v.closed), 1)
        self.assertEqual(len(self.v.stats), 1)
        self.assertTrue(self.v._writer_closed.is_set())

    def test_start_refuses_while_the_previous_file_is_closing(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self._wait_open(1)
        self.v._recording.clear()        # a Stop whose wait ran out
        self.assertFalse(self.v._writer_closed.is_set())
        self.assertFalse(self.v.start_recording("000_b", out_dir=self.out))
        self.assertTrue(self.v.warnings)
        self.assertTrue(self.v._writer_closed.wait(WAIT_S))
        self.assertTrue(self.v.start_recording("000_b", out_dir=self.out))

    def test_rapid_stop_start_keeps_the_two_files_apart(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self._wait_open(1)
        self._feed(100.0)
        self.v.stop_recording()
        self.assertTrue(self.v.start_recording("000_b", out_dir=self.out))
        self._wait_open(2)
        self._feed(200.0)
        self.v.stop_recording()
        a, b = (p.video_path for p in self.v.opened)
        self.assertNotEqual(a, b)
        in_a = [t for path, t in self.v.frames if path == a]
        in_b = [t for path, t in self.v.frames if path == b]
        self.assertTrue(in_a and all(t < 200.0 for t in in_a))
        self.assertTrue(in_b and all(t >= 200.0 for t in in_b))
        self.assertEqual(len(self.v.closed), 2)

    def test_start_then_stop_before_any_file_opened(self):
        """Stop right after Start must not hang waiting for a file never opened."""
        self.v._stop.set()               # encode thread pauses: never opens
        self.enc.join(WAIT_S)
        self.v._stop.clear()
        self.v._encode_thread = _AliveThread()
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self.v._recording.clear()
        self.enc = threading.Thread(target=self.v._encode_loop, daemon=True)
        self.enc.start()
        self.assertTrue(self.v._writer_closed.wait(WAIT_S))
        self.assertEqual(self.v.opened, [])

    def test_stop_gives_up_after_the_timeout(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self._wait_open(1)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        with mock.patch.object(CV, "WRITER_CLOSE_TIMEOUT_S", 0.05), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            t0 = time.monotonic()
            closed = self.v.stop_recording()
            waited = time.monotonic() - t0
        self.assertFalse(closed)
        self.assertLess(waited, FAKE_CLOSE_S)
        self.assertIn("still closing", err.getvalue())
        self.assertIn("still closing", runtime_errors.get("video_close").last_text)
        self.assertFalse(self.v.start_recording("000_b", out_dir=self.out))
        self.assertTrue(self.v._writer_closed.wait(WAIT_S))
        self.assertEqual(len(self.v.closed), 1)

    def test_a_failed_final_write_or_close_is_not_a_clean_stop(self):
        for failure in ("drain", "close"):
            with self.subTest(failure):
                if failure == "drain":
                    self.v._flush_remaining = lambda *_, skip=False: False
                else:
                    self.v._close_outputs = lambda *_: ("", False)
                opened = len(self.v.opened) + 1
                self.assertTrue(self.v.start_recording("000_a", out_dir=self.out,
                                                       session_t0={}))
                self._wait_open(opened)
                with self.v.recording_handoff(self.v.current_recording_path()):
                    pass
                self.assertFalse(self.v.stop_recording())
                self.v._run_ui_calls()
                self.assertIn("incomplete", self.v._conn_status.lower())
                self.assertNotIn("Saved recording", self.v._conn_status)
                self.assertTrue(self.v.stop_recording())     # idle again

    def test_a_frame_lost_just_before_stop_is_not_a_clean_stop(self):
        """D-06 (ADR-0321): the real encode thread and PyAV FFV1 writer. The
        last frame's write fails before Stop, so the encode thread stops the
        recording by itself; Stop must still report unclean files, the
        sidecar and tracking links hold only the saved frame, and a later
        Stop of an idle camera is clean again."""
        if CV.av is None:
            self.skipTest("PyAV not installed")
        self._shutdown()
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        v = self.v = _make_view(self.out)
        v._latest_frame = np.zeros((48, 64, 3), dtype=np.uint8)
        v._format_var = _Var(CV.RECORD_FORMATS[1][0])
        for method in ("_open_outputs", "_write_frame", "_close_outputs",
                       "_flush_remaining", "_write_camera_stats"):
            delattr(v, method)
        linked, closed_links = [], []
        v._link_saved = lambda hu, block, idx: linked.append(idx)
        v._link_closed = lambda params: closed_links.append(params)
        self.enc = v._encode_thread = threading.Thread(target=v._encode_loop, daemon=True)
        self.enc.start()
        self.assertTrue(v.start_recording("000_a", out_dir=self.out, session_t0={},
                                          segment=1))
        video = v.current_recording_path()
        self.assertTrue(video.endswith(".mkv"))
        with v.recording_handoff(video):
            pass
        self._feed(100, n=1)
        deadline = time.monotonic() + WAIT_S
        while v._frames_saved < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(v._frames_saved, 1)
        with mock.patch.object(CV._VideoWriter, "write", side_effect=OSError("disk full")):
            self._feed(200, n=1)
            deadline = time.monotonic() + WAIT_S
            while v._recording.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(v._recording.is_set())
        self.assertFalse(v.stop_recording())
        self.assertIn("frame 1 was not saved", runtime_errors.get("video_file").last_text)
        self.assertEqual(linked, [0])
        self.assertEqual(len(closed_links), 1)
        with open(os.path.splitext(video)[0] + ".csv", newline="") as fh:
            rows = [r for r in csv.reader(fh) if r and not r[0].startswith("#")]
        self.assertEqual(len(rows), 2)                  # header + the saved frame
        self.assertTrue(os.path.getsize(video) > 0)
        self.assertTrue(v.stop_recording())             # idle, already reported

    def test_after_a_failed_frame_no_link_points_at_the_wrong_frame(self):
        """D-06 (ADR-0321): four frames told apart by brightness through the
        real encode thread and FFV1 writer; the second one fails while the
        rest are queued. Every tracking link must name the frame that is
        really at that position in the decoded video."""
        if CV.av is None:
            self.skipTest("PyAV not installed")
        self._shutdown()
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        v = self.v = _make_view(self.out)
        v._latest_frame = np.zeros((48, 64, 3), dtype=np.uint8)
        v._format_var = _Var(CV.RECORD_FORMATS[1][0])
        for method in ("_open_outputs", "_write_frame", "_close_outputs",
                       "_flush_remaining", "_write_camera_stats"):
            delattr(v, method)
        linked = {}
        v._link_saved = lambda hu, block, idx: linked.__setitem__(idx, hu)
        v._link_closed = lambda params: None
        self.enc = v._encode_thread = threading.Thread(target=v._encode_loop, daemon=True)
        self.enc.start()
        self.assertTrue(v.start_recording("000_a", out_dir=self.out, session_t0={},
                                          segment=1))
        video = v.current_recording_path()
        with v.recording_handoff(video):
            pass

        def frame(k):
            return np.full((48, 64, 3), 40 * k, dtype=np.uint8)

        v._enqueue(frame(1), (1.0, "", "", "", (), "", (), ()))
        deadline = time.monotonic() + WAIT_S
        while v._frames_saved < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        real_write = CV._VideoWriter.write
        calls = []

        def write(writer, img):
            calls.append(1)
            if len(calls) == 1:            # frame 2: fail once frames 3-4 wait
                end = time.monotonic() + WAIT_S
                while v._queue.qsize() < 2 and time.monotonic() < end:
                    time.sleep(0.01)
                raise OSError("disk full")
            return real_write(writer, img)

        with mock.patch.object(CV._VideoWriter, "write", write):
            for k in (2, 3, 4):
                v._enqueue(frame(k), (float(k), "", "", "", (), "", (), ()))
            deadline = time.monotonic() + WAIT_S
            while v._recording.is_set() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(v.stop_recording())
        with CV.av.open(video) as container:
            decoded = [int(round(f.to_ndarray(format="bgr24").mean() / 40))
                       for f in container.decode(video=0)]
        for idx, tag in linked.items():
            self.assertLess(idx, len(decoded), f"link {idx} is past the end")
            self.assertEqual(decoded[idx], int(tag), f"link {idx}")
        self.assertEqual(linked, {0: 1.0})
        with open(os.path.splitext(video)[0] + ".csv", newline="") as fh:
            rows = [r for r in csv.reader(fh) if r and not r[0].startswith("#")]
        self.assertEqual(len(rows), 2)                  # header + frame 1

    def test_flushing_stops_at_the_first_failed_frame(self):
        """D-06 (ADR-0321): frames queued at Stop after a failed one are not
        written, so none gets a frame number one too high."""
        v = self.v
        v._stop.set()
        self.enc.join(WAIT_S)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        written = []
        results = iter([True, False, True, True])
        v._write_frame = lambda w, c, idx, f, meta: written.append(idx) or next(results)
        v._frames_saved = 0
        for i in range(4):
            v._queue.put_nowait((v._latest_frame, (float(i),) + ("",) * 7))
        self.assertFalse(CV.CameraView._flush_remaining(v, None, None, 0))
        self.assertEqual(written, [0, 1])
        self.assertEqual(v._frames_saved, 1)
        self.assertTrue(v._queue.empty())
        self.assertIn("3 frame(s) queued at stop were not saved",
                      runtime_errors.get("video_file").last_text)

    def test_frames_queued_at_stop_that_fail_are_reported(self):
        v = self.v
        v._stop.set()
        self.enc.join(WAIT_S)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        results = iter([True, False, False])
        v._write_frame = lambda *a: next(results)
        v._frames_saved = 0
        for i in range(3):
            v._queue.put_nowait((v._latest_frame, (float(i),) + ("",) * 7))
        self.assertFalse(CV.CameraView._flush_remaining(v, None, None, 0))
        self.assertEqual(v._frames_saved, 1)
        self.assertIn("2 frame(s) queued at stop were not saved",
                      runtime_errors.get("video_file").last_text)
        self.assertTrue(CV.CameraView._flush_remaining(v, None, None, 0))

    def test_health_shows_a_blocked_writer_saving_nothing(self):
        entered, release = threading.Event(), threading.Event()

        def stalled(*args):
            entered.set()
            return release.wait(WAIT_S)

        self.v._write_frame = stalled
        self.assertIsNone(self.v.health()["last_write"])
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        deadline = time.monotonic() + WAIT_S
        while self.v.health()["last_write"] is None and time.monotonic() < deadline:
            time.sleep(0.01)
        opened_at = self.v.health()["last_write"]
        self.assertIsNotNone(opened_at)
        self._feed(100, n=1)
        try:
            self.assertTrue(entered.wait(WAIT_S))
            time.sleep(0.05)
            self.assertEqual(self.v.health()["last_write"], opened_at)
        finally:
            release.set()
        while (self.v.health()["last_write"] == opened_at
               and time.monotonic() < deadline):
            time.sleep(0.01)
        self.assertGreater(self.v.health()["last_write"], opened_at)
        self.v.stop_recording()
        self.assertIsNone(self.v.health()["last_write"])

    def test_start_refused_when_the_encode_thread_is_dead(self):
        self._shutdown()
        self.assertFalse(self.v.start_recording("000_a", out_dir=self.out))
        self.assertTrue(self.v.warnings)
        self.assertTrue(self.v._writer_closed.is_set())   # Stop won't wait

    def test_close_finishes_an_open_file(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self._wait_open(1)
        self.v._grab_thread = self.v._track_thread = None
        self.v._track_slot = mock.Mock()
        self.v.close()
        self.assertFalse(self.enc.is_alive())
        self.assertEqual(len(self.v.closed), 1)
        self.assertEqual(len(self.v.stats), 1)

    def test_quit_closes_an_open_file(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self._wait_open(1)
        self._shutdown()                 # what close() does to the encode thread
        self.assertEqual(len(self.v.closed), 1)
        self.assertTrue(self.v._writer_closed.is_set())

    def test_pfs_button_locked_while_recording(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self.assertEqual(self.v._pfs_btn.state, CV.tk.DISABLED)
        self.v.stop_recording()
        self.assertEqual(self.v._pfs_btn.state, CV.tk.NORMAL)

    def test_choose_pfs_refused_while_recording(self):
        self.assertTrue(self.v.start_recording("000_a", out_dir=self.out))
        self.v._pfs_lock = threading.Lock()
        self.v._pfs_pending = False
        self.v._choose_pfs()             # returns before any file dialog
        self.assertFalse(self.v._pfs_pending)
        self.assertTrue(self.v.warnings)

    def test_worker_ui_calls_are_queued_not_blocking(self):
        ran = []
        t = threading.Thread(target=self.v._post, args=(ran.append, "x"))
        t.start()
        t.join(WAIT_S)
        self.assertFalse(t.is_alive())
        self.assertEqual(ran, [])        # not run on the worker
        self.v._run_ui_calls()           # the Tk thread's preview tick
        self.assertEqual(ran, ["x"])

    def test_a_failing_ui_call_does_not_drop_the_rest(self):
        ran = []

        def boom():
            raise ValueError("bad update")

        self.v._post(boom)
        self.v._post(ran.append, "after")
        with mock.patch("sys.stderr", new_callable=io.StringIO):
            self.v._run_ui_calls()       # must not raise
        self.assertEqual(ran, ["after"])


class _FakePylon:
    GrabStrategy_OneByOne = "one-by-one"

    def __init__(self, calls):
        self.FeaturePersistence = mock.Mock()
        self.FeaturePersistence.Load.side_effect = (
            lambda path, _nodemap, _validate: calls.append(("load", path)))


class _FakeCamera:
    def __init__(self, calls):
        self.calls = calls

    def StopGrabbing(self):
        self.calls.append("stop")

    def StartGrabbing(self, _strategy):
        self.calls.append("start")

    def GetNodeMap(self):
        return object()


class RecordButtonSessionLockTest(unittest.TestCase):
    """ADR-0321: while a session records, the Camera tab's Record button
    neither starts nor stops a recording; the session's Record video box is
    the only video control."""

    def _view(self, session):
        v = _make_view(tempfile.mkdtemp(prefix="test_camera_lock_"))
        v._session_recording = session
        self.calls, self.warnings = [], []
        v.start_recording = lambda *a, **k: self.calls.append("start")
        v.stop_recording = lambda *a, **k: self.calls.append("stop")
        v._show_warning = self.warnings.append
        return v

    def test_locked_while_a_session_records(self):
        for recording in (False, True):
            v = self._view(lambda: True)
            if recording:
                v._recording.set()
            v._toggle_record()
            self.assertEqual(self.calls, [])
            self.assertIn("Record video", self.warnings[0])

    def test_a_failing_session_check_locks_it(self):
        v = self._view(lambda: 1 / 0)
        v._toggle_record()
        self.assertEqual(self.calls, [])

    def test_free_outside_a_session(self):
        v = self._view(lambda: False)
        v._toggle_record()
        v._recording.set()
        v._toggle_record()
        self.assertEqual(self.calls, ["start", "stop"])
        self.assertEqual(self.warnings, [])


class ReloadPfsTest(unittest.TestCase):
    def test_transport_settings_are_put_back_after_a_pfs_load(self):
        v = _make_view(tempfile.mkdtemp(prefix="test_camera_pfs_"))
        calls = []
        v._pfs_lock = threading.Lock()
        v._pfs_loaded = None
        v._pfs_path, v._pfs_pending = "rig.pfs", True
        v._configure_transport = lambda cam: calls.append("transport") or {
            "packet_size": 8192}
        v._read_fps = lambda cam: calls.append("fps")
        with mock.patch.object(CV, "pylon", _FakePylon(calls)):
            v._reload_pfs(_FakeCamera(calls))
        self.assertEqual(calls, ["stop", ("load", "rig.pfs"), "transport",
                                 "fps", "start"])
        self.assertEqual(v._cam_settings, {"packet_size": 8192})
        self.assertFalse(v._pfs_pending)
        self.assertEqual(v.current_pfs_path(), "rig.pfs")

    def test_a_failed_pfs_load_is_not_reported_as_loaded(self):
        v = _make_view(tempfile.mkdtemp(prefix="test_camera_pfs_"))
        v._pfs_lock = threading.Lock()
        v._pfs_loaded = None
        v._pfs_path, v._pfs_pending = "bad.pfs", True
        v._post = lambda fn, *a: None
        pylon = _FakePylon([])
        pylon.FeaturePersistence.Load.side_effect = RuntimeError("bad file")
        with mock.patch.object(CV, "pylon", pylon):
            v._apply_pfs_if_pending(_FakeCamera([]))
        self.assertIsNone(v.current_pfs_path())


class _Node:
    def __init__(self, value):
        self._value = value

    def GetValue(self):
        return self._value


class AcquisitionReadoutTest(unittest.TestCase):
    """WP-3C4: the image-shaping camera settings are read (never written) and
    saved with the session, whichever node names this camera model has."""

    def test_reads_the_nodes_present_and_skips_the_rest(self):
        cam = type("Cam", (), {})()
        cam.ExposureTimeAbs = _Node(9500.0)
        cam.GainRaw = _Node(36)
        cam.PixelFormat = _Node("BayerRG8")
        cam.AcquisitionFrameRateEnable = _Node(False)
        got = CV.CameraView._read_acquisition(cam)
        self.assertEqual(got, {"ExposureTimeAbs": 9500.0, "GainRaw": 36,
                               "PixelFormat": "BayerRG8",
                               "AcquisitionFrameRateEnable": False})

    def test_a_failing_node_is_skipped(self):
        class Broken:
            def GetValue(self):
                raise RuntimeError("not readable")
        cam = type("Cam", (), {})()
        cam.Gain = Broken()
        cam.ExposureTime = _Node(12000.0)
        self.assertEqual(CV.CameraView._read_acquisition(cam),
                         {"ExposureTime": 12000.0})

    def test_accessor_returns_a_copy(self):
        v = _make_view(tempfile.mkdtemp(prefix="test_camera_acq_"))
        v._cam_settings = {"packet_size": 8192,
                           "acquisition": {"ExposureTime": 12000.0}}
        got = v.camera_settings()
        got["packet_size"] = 0
        self.assertEqual(v._cam_settings["packet_size"], 8192)
        self.assertEqual(got["acquisition"], {"ExposureTime": 12000.0})


@unittest.skipIf(CV.av is None, "PyAV not installed")
class EncoderThreadsTest(unittest.TestCase):
    def _thread_count(self, codec: str, ext: str) -> int:
        path = os.path.join(tempfile.mkdtemp(prefix="test_camera_enc_"),
                            "enc" + ext)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        class ObserveRequest(CV._VideoWriter):
            def _configure(self, *args):
                super()._configure(*args)
                # Opening the encoder resolves FFV1's 0 (automatic) to a
                # machine-dependent thread count. Check the request itself.
                self.requested_threads = self.stream.codec_context.thread_count

        w = ObserveRequest(path, 25.0, (64, 48), codec=codec)
        try:
            self.assertTrue(os.path.isfile(path))  # even before the first frame
            self.assertTrue(w.stream.codec_context.is_open)
            return w.requested_threads
        finally:
            w.close()

    def test_h264_is_capped_and_ffv1_uses_all_cores(self):
        self.assertEqual(self._thread_count("h264", ".mp4"), CV.H264_THREADS)
        self.assertEqual(self._thread_count("ffv1", ".mkv"), 0)


class SidecarAnimalTest(unittest.TestCase):
    def test_canonical_id_wins(self):
        self.assertEqual(CV.sidecar_animal("600", "RAT001"), "600")

    def test_falls_back_to_the_serial_id_then_the_placeholder(self):
        self.assertEqual(CV.sidecar_animal(None, "RAT001"), "RAT001")
        self.assertEqual(CV.sidecar_animal("  ", ""), "animal")
        self.assertEqual(CV.sidecar_animal(None, None),
                         CV.SIDECAR_ANIMAL_PLACEHOLDER)

    def test_header_carries_the_passed_animal(self):
        out = tempfile.mkdtemp(prefix="test_camera_hdr_")
        v = _make_view(out)
        v._animal_id = "RAT001"
        self.assertTrue(v.start_recording("600_20261204_120000", out_dir=out,
                                          animal="600"))
        self.assertEqual(v._rec_params.header["animal"], "600")


class _FakeVideoWriter:
    def __init__(self, *args, **kwargs):
        self.frames = 0

    def write(self, frame):
        self.frames += 1


class SidecarUnwrappedColumnTest(unittest.TestCase):
    """ADR-0252: the sidecar's last column is cam_block_id unwrapped from the
    anchor taken at Start, the same anchor handed to the DLC head file."""

    def test_start_takes_the_newest_frames_block_id_as_the_anchor(self):
        out = tempfile.mkdtemp(prefix="test_camera_anchor_")
        v = _make_view(out)
        v._latest_block_id = 65534
        self.assertTrue(v.start_recording("600_20261207_120000", out_dir=out))
        self.assertEqual(v._rec_params.block_id_anchor, 65534)
        self.assertEqual(v._rec_params.header["block_id_anchor"], 65534)

    def test_the_dlc_head_file_gets_the_same_anchor(self):
        out = tempfile.mkdtemp(prefix="test_camera_anchor_dlc_")
        v = _make_view(out)
        v._latest_block_id = 4242
        dlc = mock.Mock()
        dlc.cfg.pcutoff = 0.6
        with mock.patch.object(CV, "dlc_head_of", return_value=dlc):
            self.assertTrue(v.start_recording("600_20261207_120000", out_dir=out))
        dlc.start_recording.assert_called_once()
        args, kwargs = dlc.start_recording.call_args
        self.assertTrue(args[0].endswith("600_20261207_120000_dlc_head.csv"))
        self.assertEqual(kwargs["anchor_block_id"], 4242)
        self.assertEqual(v._rec_params.block_id_anchor, 4242)

    def test_sidecar_ends_with_the_unwrapped_id(self):
        out = tempfile.mkdtemp(prefix="test_camera_unwrap_")
        v = CV.CameraView.__new__(CV.CameraView)
        v._ui_calls = queue.SimpleQueue()
        v._counters_lock = threading.Lock()
        v._counters = CV._Counters()
        v._rec_first_hu = v._rec_last_hu = None
        v._encode_error_posted = False
        params = CV._RecParams(
            video_path=os.path.join(out, "s.mp4"),
            csv_path=os.path.join(out, "s.csv"), fps=25.0, size=(6, 4),
            header={"block_id_anchor": 65534}, block_id_anchor=65534)
        frame = np.zeros((4, 6, 3), dtype=np.uint8)
        with mock.patch.object(CV, "_VideoWriter", _FakeVideoWriter):
            writer, csv_file, csv_writer = v._open_outputs(params)
            self.assertIsNotNone(writer)
            for idx, block in enumerate((65535, 1, "", 2)):
                meta = (1000.0 + idx, "", block, "", ("",) * len(CV.TRACK_COLUMNS),
                        "", ("",) * len(CV.head_columns.HEAD_COLUMNS),
                        ("",) * len(CV.task_position.TASK_COLUMNS))
                self.assertTrue(v._write_frame(writer, csv_writer, idx, frame, meta))
            csv_file.close()
        with open(params.csv_path, newline="") as fh:
            rows = [r for r in csv.reader(fh) if not r[0].startswith("#")]
        self.assertEqual(rows[0][-1], "cam_block_id_unwrapped")
        self.assertEqual([len(r) for r in rows], [len(rows[0])] * len(rows))
        self.assertEqual([r[-1] for r in rows[1:]], ["65535", "65536", "", "65537"])


class TrackLoopErrorTest(unittest.TestCase):
    """A failing tracker / DLC hand-off keeps the worker alive and is counted
    for the red badge, not swallowed (docs/decisions/0255)."""

    def setUp(self):
        CV.runtime_errors.clear()
        self.addCleanup(CV.runtime_errors.clear)

    def _run_one_frame(self, tracker) -> "CV.CameraView":
        v = CV.CameraView.__new__(CV.CameraView)
        v._stop = threading.Event()
        v._counters_lock = threading.Lock()
        v._counters = CV._Counters()
        v._track_slot = CV.LatestFrameSlot()
        v._track_pub = CV.TrackPublisher()
        v._tracker = tracker
        published = threading.Event()
        v._track_pub.subscribe(lambda *_a: published.set())
        worker = threading.Thread(target=v._track_loop, daemon=True)
        with mock.patch("sys.stderr", io.StringIO()):
            worker.start()
            v._track_slot.put(np.zeros((4, 6, 3), dtype=np.uint8), 7, None, 1.0)
            self.assertTrue(published.wait(WAIT_S), "worker never published")
            v._stop.set()
            v._track_slot.stop()
            worker.join(WAIT_S)
        return v

    def test_tracker_exception_is_counted_and_publishes_none(self):
        class Raising:
            def process(self, _frame):
                raise ValueError("bad frame")

        v = self._run_one_frame(Raising())
        self.assertEqual(v._track_pub.snapshot()[0], None)
        err = CV.runtime_errors.get("tracker")
        self.assertEqual(err.count, 1)
        self.assertIn("ValueError: bad frame", err.last_text)

    def test_dlc_submit_exception_is_counted(self):
        class Dlc:
            def newest(self):
                return None

            def submit(self, *_a):
                raise RuntimeError("socket gone")

        class Tracker:
            def process(self, _frame):
                return None

            def get_dlc_head(self):
                return Dlc()

        self._run_one_frame(Tracker())
        # The publish (which the test waits for) comes before the hand-off.
        deadline = time.monotonic() + WAIT_S
        while CV.runtime_errors.get("dlc_submit") is None and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn("socket gone", CV.runtime_errors.get("dlc_submit").last_text)

    def test_task_position_exception_is_counted_and_still_publishes(self):
        class Selector:
            def select(self, *_a):
                raise KeyError("head")

        class Tracker:
            task_position = Selector

            def process(self, _frame):
                return types.SimpleNamespace(centroid=(1.0, 2.0))

        v = self._run_one_frame(Tracker())
        self.assertIsNotNone(v._track_pub.snapshot()[0])
        err = CV.runtime_errors.get("task_position")
        self.assertEqual(err.count, 1)
        self.assertIn("KeyError", err.last_text)


class GrabLoopErrorTest(unittest.TestCase):
    """The camera failing to open, a frame read failing and the grab loop
    stopping all reach the red badge (docs/decisions/0255)."""

    def setUp(self):
        CV.runtime_errors.clear()
        self.addCleanup(CV.runtime_errors.clear)
        self.v = _make_view(tempfile.mkdtemp(prefix="test_camera_grab_"))
        self.v._post = lambda fn, *a: None
        self.v._pfs_lock = threading.Lock()
        self.v._pfs_pending = False

    def test_no_camera_found_is_an_ongoing_fault(self):
        self.v._find_device = lambda: (None, None)
        self.v._grab_loop()
        err = CV.runtime_errors.get("camera_open")
        self.assertTrue(err.ongoing)
        self.assertIn("No Basler camera found", err.last_text)

    def test_open_failure_is_an_ongoing_fault(self):
        self.v._find_device = lambda: (object(), mock.Mock())
        pylon = mock.Mock()
        pylon.InstantCamera.side_effect = RuntimeError("held by Pylon Viewer")
        with mock.patch.object(CV, "pylon", pylon):
            self.v._grab_loop()
        err = CV.runtime_errors.get("camera_open")
        self.assertTrue(err.ongoing)
        self.assertIn("held by Pylon Viewer", err.last_text)

    def test_read_failure_counts_and_a_crash_stops_the_loop_visibly(self):
        CV.runtime_errors.report("camera_open", "No Basler camera found",
                                 ongoing=True, stream=io.StringIO())
        v = self.v
        v._find_device = lambda: (object(), mock.Mock())
        for name in ("_apply_pfs_if_pending", "_read_fps", "_read_tick_hz",
                     "_refresh_transport_stats"):
            setattr(v, name, lambda *_a: None)
        v._configure_transport = lambda cam: {}
        v._describe_device = lambda dev: "camera"
        bad_frame = mock.Mock()
        bad_frame.IsValid.side_effect = ValueError("bad buffer")
        pylon = mock.Mock()
        pylon.InstantCamera.return_value.RetrieveResult.side_effect = [
            RuntimeError("cable pulled"), bad_frame]
        with mock.patch.object(CV, "pylon", pylon), \
                mock.patch("sys.stderr", io.StringIO()):
            v._grab_loop()
        self.assertIn("cable pulled",
                      CV.runtime_errors.get("camera_grab").last_text)
        # Opening resolved the earlier fault; the crash is a new ongoing one.
        err = CV.runtime_errors.get("camera_open")
        self.assertEqual(err.count, 1)
        self.assertTrue(err.ongoing)
        self.assertEqual(err.last_text, "grab loop stopped: ValueError: bad buffer")
        bad_frame.Release.assert_called_once()


class VideoFileErrorTest(unittest.TestCase):
    """Failed sidecar flushes and a failed video finish are counted as write
    failures (docs/decisions/0255): data after them may not be on disk."""

    def setUp(self):
        CV.runtime_errors.clear()
        self.addCleanup(CV.runtime_errors.clear)

    def test_sidecar_flush_failure_is_a_write_failure(self):
        out = tempfile.mkdtemp(prefix="test_camera_sidecar_")
        v = _make_view(out)

        class BrokenCsv:
            def flush(self):
                raise OSError("disk full")

            def fileno(self):
                return -1

        def open_outputs(params):
            v.opened.append(params)
            return object(), BrokenCsv(), params

        v._open_outputs = open_outputs
        enc = threading.Thread(target=v._encode_loop, daemon=True)
        v._encode_thread = enc
        enc.start()
        try:
            self.assertTrue(v.start_recording("000_a", out_dir=out))
            deadline = time.monotonic() + WAIT_S
            while not v.opened and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(1.05)             # the sidecar is flushed once a second
            v._enqueue(v._latest_frame, (1.0, "", "", "", (), "", (), ()))
            while (CV.runtime_errors.get("video_sidecar") is None
                   and time.monotonic() < deadline + 1.0):
                time.sleep(0.01)
            v.stop_recording()
        finally:
            v._stop.set()
            enc.join(WAIT_S)
        err = CV.runtime_errors.get("video_sidecar")
        self.assertEqual(err.kind, CV.runtime_errors.KIND_WRITE)
        self.assertIn("disk full", err.last_text)

    def test_encoder_flush_and_container_close_failures_are_counted(self):
        w = CV._VideoWriter.__new__(CV._VideoWriter)
        w.stream = mock.Mock()
        w.stream.encode.side_effect = RuntimeError("encoder gone")
        w.container = mock.Mock()
        w.container.close.side_effect = OSError("disk full")
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertFalse(w.close())
        err = CV.runtime_errors.get("video_file")
        self.assertEqual(err.kind, CV.runtime_errors.KIND_WRITE)
        self.assertEqual(err.count, 2)
        self.assertEqual(err.first_text, "encoder flush: RuntimeError: encoder gone")
        self.assertEqual(err.last_text, "video close: OSError: disk full")

    def test_close_outputs_reports_and_still_returns_the_csv_path(self):
        v = CV.CameraView.__new__(CV.CameraView)
        writer = mock.Mock()
        writer.close.side_effect = RuntimeError("mux failed")
        csv_file = mock.Mock()
        csv_file.name = "rec.csv"
        csv_file.close.side_effect = OSError("disk full")
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(v._close_outputs(writer, csv_file), ("rec.csv", False))
        self.assertIn("mux failed", CV.runtime_errors.get("video_file").last_text)
        self.assertEqual(CV.runtime_errors.get("video_sidecar").last_text,
                         "CSV close: OSError: disk full")


if __name__ == "__main__":
    unittest.main()
