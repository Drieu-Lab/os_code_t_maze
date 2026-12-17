"""Headless tests for tmaze.core.session.tracking_log (docs/decisions/0315).

The tracking file must never put a tracker result on the wrong video frame or
recording: a link is written only when the encoder confirms that exact frame
for that exact recording, and everything else stays blank.

Run: python -m unittest tests.test_tracking_log  (from host/)
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import unittest.mock as mock

from tmaze.core import runtime_errors
from tmaze.core.session import recording_layout, tracking_log
from tmaze.core.session.tracking_log import LINK_WAIT_S, TrackingFile, TrackingTimeline

COLUMNS = list(recording_layout.TRACKING_COLUMNS) + ["track_state"]


def _timeline():
    # Anchor BlockID 100 seen at lifetime count 10.
    return TrackingTimeline(anchor_block_id=100, anchor_count=10)


def _grab(tl, k, token=None):
    """Frame k: grabbed at mono k, wall 1000 + k, count 10 + k, BlockID 100 + k."""
    tl.note_grab(float(k), 1000.0 + k, 10 + k, token)


def _track(tl, k, state="TRACKING"):
    return tl.add(float(k), 100 + k, 5000 + k, [state])


def _save(tl, k, token, segment, idx):
    """The encoder wrote frame k as frame ``idx`` of ``segment``."""
    tl.saved(1000.0 + k, 100 + k, token, segment, idx)


def _rows(tl, now=0.0, finish=False):
    return [dict(zip(COLUMNS, r)) for r in tl.take_ready(now, finish)]


class TestTimeline(unittest.TestCase):

    def test_unlinked_rows_leave_in_grab_order_with_unwrapped_ids(self):
        tl = _timeline()
        for k in range(3):
            _grab(tl, k)
            self.assertTrue(_track(tl, k))
        rows = _rows(tl)
        self.assertEqual([r["host_unix_s"] for r in rows],
                         ["1000.000000", "1001.000000", "1002.000000"])
        self.assertEqual([r["cam_block_id_unwrapped"] for r in rows], ["100", "101", "102"])
        self.assertEqual({r["video_segment"] for r in rows}, {""})
        self.assertEqual(rows[0]["cam_timestamp"], "5000")

    def test_result_for_an_unnoted_frame_writes_no_row(self):
        tl = _timeline()
        self.assertFalse(_track(tl, 7))      # grabbed before the session
        self.assertEqual(_rows(tl, finish=True), [])

    def test_link_when_the_encoder_saves_after_the_result(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        self.assertEqual(_rows(tl), [])      # waits for the encoder
        _save(tl, 0, 5, 1, 0)
        row, = _rows(tl)
        self.assertEqual((row["video_segment"], row["video_frame_idx"]), ("1", "0"))

    def test_link_when_the_encoder_saves_before_the_result(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _save(tl, 0, 5, 1, 3)
        _track(tl, 0)
        row, = _rows(tl)
        self.assertEqual((row["video_segment"], row["video_frame_idx"]), ("1", "3"))

    def test_a_save_by_another_recording_never_links(self):
        """A leftover frame written into a later recording is not this row's."""
        tl = _timeline()
        _grab(tl, 0, token=5)
        _save(tl, 0, 6, 2, 0)
        _track(tl, 0)
        _grab(tl, 1, token=5)
        _track(tl, 1)
        _save(tl, 1, 6, 2, 1)
        tl.closed(5)
        self.assertEqual([(r["video_segment"], r["video_frame_idx"]) for r in _rows(tl)],
                         [("", ""), ("", "")])

    def test_closed_recording_releases_its_unsaved_rows_blank(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        tl.closed(5)
        row, = _rows(tl)
        self.assertEqual(row["video_segment"], "")
        _grab(tl, 1, token=5)                # queued just before the close
        _track(tl, 1)
        self.assertEqual(len(_rows(tl)), 1)  # already closed: no wait

    def test_a_save_after_release_cannot_rewrite_a_row(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        tl.closed(5)
        _save(tl, 0, 5, 1, 0)
        self.assertEqual(_rows(tl)[0]["video_segment"], "")

    def test_a_save_of_another_frame_with_the_same_grab_time_never_links(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        tl.saved(1000.0, 999, 5, 1, 0)       # same wall, different BlockID
        tl.closed(5)
        self.assertEqual(_rows(tl)[0]["video_segment"], "")

    def test_two_saves_that_look_the_same_link_neither(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        _save(tl, 0, 5, 1, 0)
        _save(tl, 0, 5, 1, 1)
        self.assertEqual(_rows(tl)[0]["video_segment"], "")

    def test_two_grabs_on_one_clock_reading_write_no_row(self):
        tl = _timeline()
        _grab(tl, 0)
        tl.note_grab(0.0, 1000.5, 11, None)
        self.assertFalse(_track(tl, 0))

    def test_a_stuck_encoder_holds_rows_at_most_link_wait(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        _grab(tl, 1)                         # a later, unlinked frame
        _track(tl, 1)
        self.assertEqual(_rows(tl, now=LINK_WAIT_S - 0.1), [])
        rows = _rows(tl, now=LINK_WAIT_S + 0.1)
        self.assertEqual([r["host_unix_s"] for r in rows], ["1000.000000", "1001.000000"])
        self.assertEqual(rows[0]["video_segment"], "")

    def test_rows_never_overtake_a_waiting_row(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        _grab(tl, 1)
        _track(tl, 1)
        self.assertEqual(_rows(tl), [])
        _save(tl, 0, 5, 1, 0)
        self.assertEqual(len(_rows(tl)), 2)

    def test_finish_releases_everything_and_refuses_more(self):
        tl = _timeline()
        _grab(tl, 0, token=5)
        _track(tl, 0)
        self.assertEqual(len(_rows(tl, finish=True)), 1)
        _grab(tl, 1)
        self.assertFalse(_track(tl, 1))
        self.assertEqual(_rows(tl, finish=True), [])

    def test_unknown_anchor_leaves_the_unwrapped_id_blank(self):
        tl = TrackingTimeline(None, None)
        _grab(tl, 0)
        _track(tl, 0)
        self.assertEqual(_rows(tl)[0]["cam_block_id_unwrapped"], "")

    def test_old_notes_are_forgotten(self):
        tl = _timeline()
        for k in range(tracking_log._NOTES_KEPT + 5):
            _grab(tl, k)
        self.assertFalse(_track(tl, 0))
        self.assertTrue(_track(tl, tracking_log._NOTES_KEPT + 4))


class TestTrackingFile(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "tracking", "x_tracking.csv")
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _read(self):
        with open(self.path, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_header_on_disk_at_construction_then_rows_on_close(self):
        tl = _timeline()
        f = TrackingFile(self.path, {"session_id": "x", "block_id_anchor": 100},
                         COLUMNS, tl)
        self.assertEqual(self._read(), ["# session_id: x", "# block_id_anchor: 100",
                                        ",".join(COLUMNS)])
        _grab(tl, 0, token=5)
        _track(tl, 0)
        self.assertTrue(f.close(5.0))
        lines = self._read()
        self.assertEqual(len(lines), 4)
        header, times = recording_layout.tracking_times(lines)
        self.assertEqual((header["session_id"], times), ("x", [1000.0]))
        self.assertFalse(f.failed)

    def test_an_existing_file_is_never_overwritten(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("another session\n")
        with self.assertRaises(OSError):
            TrackingFile(self.path, {}, COLUMNS, _timeline())
        self.assertEqual(self._read(), ["another session"])

    def test_write_failure_is_reported_once_and_marks_failed(self):
        tl = _timeline()
        f = TrackingFile(self.path, {}, COLUMNS, tl)
        with mock.patch.object(f._fh, "write", side_effect=OSError("disk full")):
            for k in range(3):
                _grab(tl, k)
                _track(tl, k)
            self.assertTrue(f.close(5.0))
        self.assertTrue(f.failed)
        err = runtime_errors.get(tracking_log.ERROR_SOURCE)
        self.assertIsNotNone(err)
        self.assertEqual(err.count, 1)
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)


if __name__ == "__main__":
    unittest.main()
