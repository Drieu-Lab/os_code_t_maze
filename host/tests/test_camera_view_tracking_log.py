"""
test_camera_view_tracking_log.py - the session tracking file through the real
camera threads (docs/decisions/0315).

Drives the REAL grab loop (a fake pylon camera), track worker and encode thread
of a ``CameraView`` built without Tk, with the real sidecar writer and a fake
video encoder. Checks that tracking is written with and without video, that a
row is linked to a video frame only when that frame was saved, and that the
linked rows join the sidecar on the shared unwrapped frame id.

Run from host/:  python -m unittest tests.test_camera_view_tracking_log
"""

from __future__ import annotations

import csv
import io
import os
import queue
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

try:
    import numpy as np
    from tmaze.ui import camera_view as CV
    from tmaze.vision.tracker import TrackResult
    from tests.test_camera_view_recording import WAIT_S, _make_view
except Exception as exc:  # pragma: no cover - deps missing
    raise unittest.SkipTest(f"camera_view unavailable: {exc}")

from tmaze.core.session import recording_layout

SID = "600_20261217_120000"
DROPPED = 2          # this frame's queue entry is refused (a full queue)


class _Grab:
    def __init__(self, block_id):
        self.BlockID = block_id
        self.TimeStamp = 1000 * block_id

    def IsValid(self):
        return True

    def GrabSucceeded(self):
        return True

    def Release(self):
        pass


class _Converted:
    def GetArray(self):
        return np.zeros((4, 6, 3), dtype=np.uint8)


class _Tracker:
    def __init__(self):
        self.done = 0

    def process(self, _frame):
        self.done += 1
        return TrackResult(detected=True, state="TRACKING", centroid=(10.0, 20.0))

    def get_background_image(self):
        return None

    def get_head(self):
        return None


class _VideoWriter:
    def __init__(self, *args, **kwargs):
        pass

    def write(self, frame):
        pass

    def close(self):
        pass


class TrackingFileThroughTheCameraTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="test_camera_tracking_")
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)
        CV.runtime_errors.clear()
        self.addCleanup(CV.runtime_errors.clear)
        v = self.v = _make_view(self.out)
        # The real sidecar writer; only the video encoder is a fake.
        for name in ("_open_outputs", "_write_frame", "_flush_remaining", "_close_outputs"):
            delattr(v, name)
        patcher = mock.patch.object(CV, "_VideoWriter", _VideoWriter)
        patcher.start()
        self.addCleanup(patcher.stop)
        v._rec_unwrapper = CV.BlockIdUnwrapper()
        v._grab_counter = CV.BlockIdUnwrapper()
        v._post = lambda fn, *a: None
        v._pfs_lock = threading.Lock()
        v._pfs_pending = False
        v._find_device = lambda: (object(), mock.Mock())
        for name in ("_apply_pfs_if_pending", "_read_fps", "_read_tick_hz",
                     "_refresh_transport_stats"):
            setattr(v, name, lambda *_a: None)
        v._configure_transport = lambda cam: {}
        v._describe_device = lambda dev: "camera"
        v._task_position_selector = lambda: None
        v._track_on = threading.Event()
        v._track_on.set()
        v._track_slot = CV.LatestFrameSlot()
        v._track_pub = CV.TrackPublisher()
        v._pipeline = None
        v._tracker = self.tracker = _Tracker()
        enqueue = v._enqueue
        v._enqueue = lambda frame, meta: meta[2] != DROPPED and enqueue(frame, meta)

        self.grabs = queue.Queue()
        pylon = mock.Mock()
        pylon.InstantCamera.return_value.RetrieveResult.side_effect = self._next_grab
        pylon.ImageFormatConverter.return_value.Convert.side_effect = lambda g: _Converted()
        patcher = mock.patch.object(CV, "pylon", pylon)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.threads = [threading.Thread(target=t, daemon=True)
                        for t in (v._grab_loop, v._track_loop, v._encode_loop)]
        v._encode_thread = self.threads[2]
        for t in self.threads:
            t.start()
        self.addCleanup(self._shutdown)

    def _shutdown(self):
        self.v._stop.set()
        self.v._track_slot.stop()
        for t in self.threads:
            t.join(WAIT_S)
        self.v.stop_tracking_log()

    def _next_grab(self, *_a):
        try:
            return self.grabs.get(timeout=0.05)
        except queue.Empty:
            return None

    def _grab(self, block_id):
        """One camera frame, waited until the tracker has processed it."""
        want = self.tracker.done + 1
        self.grabs.put(_Grab(block_id))
        deadline = time.monotonic() + WAIT_S
        while self.tracker.done < want and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(self.tracker.done, want, f"frame {block_id} never tracked")

    def _rows(self, path):
        with open(path, newline="", encoding="utf-8") as fh:
            lines = [r for r in csv.reader(fh) if r and not r[0].startswith("#")]
        return [dict(zip(lines[0], r)) for r in lines[1:]]

    def test_tracking_with_and_without_video_joins_the_sidecar(self):
        v = self.v
        path = os.path.join(self.out, *recording_layout.tracking_path(SID).split("/"))
        self._grab(65534)                    # newest frame at Start: the anchor
        self.assertTrue(v.start_tracking_log(path, {"session_id": SID}))
        self.assertFalse(v.start_tracking_log(path + "2", {}))   # one at a time
        self._grab(65535)                    # tracking before video
        # A session recording: Start waits until the files are open.
        t0 = {"wall": time.time(), "mono": time.monotonic(), "iso": "x"}
        self.assertTrue(v.start_recording(SID, out_dir=self.out, session_t0=t0, segment=1))
        self.assertEqual(v._rec_params.block_id_anchor, 65534)
        for block in (1, DROPPED, 3):        # the counter restarts under video
            self._grab(block)
        v.stop_recording()
        self._grab(4)                        # tracking after video
        self._grab(5)                        # its track-loop pass ends frame 4's
        self.assertTrue(v.stop_tracking_log())

        header, _times = recording_layout.tracking_times(open(path, encoding="utf-8"))
        self.assertEqual(header["block_id_anchor"], "65534")
        self.assertEqual(header["tracking_on_at_start"], "yes")
        rows = self._rows(path)
        self.assertEqual(list(rows[0]), list(CV.tracking_header()))
        self.assertEqual(
            [(r["cam_block_id"], r["cam_block_id_unwrapped"], r["video_segment"],
              r["video_frame_idx"]) for r in rows],
            [("65535", "65535", "", ""), ("1", "65536", "1", "0"),
             ("2", "65537", "", ""), ("3", "65538", "1", "1"),
             ("4", "65539", "", ""), ("5", "65540", "", "")])
        self.assertEqual({r["track_state"] for r in rows}, {"TRACKING"})

        sidecar = self._rows(os.path.join(self.out, SID + ".csv"))
        for r in rows:
            if r["video_frame_idx"]:
                s = sidecar[int(r["video_frame_idx"])]
                self.assertEqual(s["host_unix_s"], r["host_unix_s"])
                self.assertEqual(s["cam_block_id_unwrapped"], r["cam_block_id_unwrapped"])
        self.assertIsNone(CV.runtime_errors.get("tracking_file"))

    def test_a_manual_recording_is_never_linked(self):
        v = self.v
        path = os.path.join(self.out, "tracking", "t.csv")
        self._grab(10)
        self.assertTrue(v.start_tracking_log(path, {}))
        self.assertTrue(v.start_recording(SID, out_dir=self.out))   # Record button
        self._grab(11)
        self._grab(12)
        v.stop_recording()
        self._grab(13)
        self.assertTrue(v.stop_tracking_log())
        self.assertEqual({r["video_segment"] for r in self._rows(path)}, {""})

    def test_tracking_off_at_start_is_recorded_and_writes_no_rows(self):
        v = self.v
        v._track_on.clear()
        path = os.path.join(self.out, "tracking", "off.csv")
        self.assertTrue(v.start_tracking_log(path, {}))
        self.grabs.put(_Grab(20))
        time.sleep(0.2)
        self.assertTrue(v.stop_tracking_log())
        header, times = recording_layout.tracking_times(open(path, encoding="utf-8"))
        self.assertEqual((header["tracking_on_at_start"], times), ("no", []))

    def test_a_file_that_cannot_be_created_is_refused_and_reported(self):
        path = os.path.join(self.out, "tracking", "taken.csv")
        os.makedirs(os.path.dirname(path))
        open(path, "w").close()
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertFalse(self.v.start_tracking_log(path, {}))
        self.assertIsNotNone(CV.runtime_errors.get("tracking_file"))
        self.assertIsNone(self.v._tracking_log)


if __name__ == "__main__":
    unittest.main()
