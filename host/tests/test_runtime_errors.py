"""
test_runtime_errors.py - headless tests for the background-error register.

Background threads report errors here instead of swallowing them; the register
rate-limits the console line, feeds the red badge and the session notes
(docs/decisions/0255).

Run from host/:  python -m unittest tests.test_runtime_errors
"""

from __future__ import annotations

import io
import unittest

from tmaze.core import runtime_errors as RE


class RegisterTests(unittest.TestCase):
    def setUp(self):
        RE.clear()
        self.addCleanup(RE.clear)
        self.out = io.StringIO()

    def rep(self, source, err="boom", now=0.0, **kw):
        RE.report(source, err, stream=self.out, now=now, **kw)

    def test_nothing_reported_shows_nothing(self):
        self.assertEqual(RE.entries(), [])
        self.assertEqual(RE.total(), 0)
        self.assertEqual(RE.badge_text(), "")
        self.assertEqual(RE.details_text(), "")

    def test_counts_per_source_and_keeps_first_and_last_text(self):
        self.rep("tracker", ValueError("first"))
        self.rep("tracker", ValueError("second"), now=1.0)
        self.rep("camera_grab", "x", now=2.0)
        t = RE.get("tracker")
        self.assertEqual(t.count, 2)
        self.assertEqual(t.first_text, "ValueError: first")
        self.assertEqual(t.last_text, "ValueError: second")
        self.assertEqual([e.source for e in RE.entries()], ["tracker", "camera_grab"])
        self.assertEqual(RE.total(), 3)

    def test_console_line_is_rate_limited_per_source(self):
        for i in range(100):                        # 100 errors within 10 s
            self.rep("tracker", f"e{i}", now=i * 0.1)
        self.rep("camera_grab", "other", now=5.0)   # a second source still logs
        lines = self.out.getvalue().splitlines()
        self.assertEqual(lines, ["[rig error] tracker: e0",
                                 "[rig error] camera_grab: other"])
        self.rep("tracker", "late", now=RE.LOG_EVERY_S + 1.0)
        last = self.out.getvalue().splitlines()[-1]
        self.assertEqual(last, "[rig error] tracker: late (99 more since the last line)")
        self.assertEqual(RE.get("tracker").count, 101)

    def test_report_never_raises_on_a_broken_stream(self):
        class Broken:
            def write(self, _):
                raise OSError("no console")
            def flush(self):
                raise OSError("no console")
        RE.report("tracker", "x", stream=Broken(), now=0.0)
        self.assertEqual(RE.total(), 1)

    def test_badge_and_details_name_each_source(self):
        self.rep("dlc_head_file", OSError("disk full"), kind=RE.KIND_WRITE)
        self.rep("phase3_reward_send", "R21,120 not sent", now=1.0)
        self.rep("phase3_reward_send", "R21,120 not sent", now=2.0)
        self.assertEqual(RE.badge_text(), "! 2 rig problems (3x) - click for details")
        text = RE.details_text()
        self.assertIn("dlc_head_file - writing the DeepLabCut head file", text)
        self.assertIn("OSError: disk full", text)
        self.assertIn("2x", text)
        self.assertIn("0255", text)

    def test_mark_and_new_since_list_sources_that_failed_after(self):
        self.rep("tracker")
        m = RE.mark()
        self.rep("tracker", now=1.0)                # same source: not new
        self.rep("camera_grab", now=2.0)
        self.assertEqual([e.source for e in RE.new_since(m)], ["camera_grab"])

    def test_clear_at_start_keeps_ongoing_faults_as_new(self):
        self.rep("tracker")
        self.rep("dlc_helper", "helper stopped", ongoing=True)
        self.rep("dlc_helper", "helper stopped", ongoing=True, now=1.0)
        m = RE.mark()
        RE.clear(keep_ongoing=True)
        self.assertIsNone(RE.get("tracker"))
        kept = RE.new_since(m)
        self.assertEqual([e.source for e in kept], ["dlc_helper"])
        self.assertEqual(kept[0].count, 1)
        self.assertIn("[still failing]", RE.details_text())

    def test_only_resolve_drops_an_ongoing_fault(self):
        self.rep("camera_open", "no camera", ongoing=True)
        RE.clear(keep_ongoing=True)                 # the badge's Clear button
        self.assertEqual(RE.get("camera_open").count, 1)
        RE.resolve("camera_open")
        self.assertEqual(RE.total(), 0)
        RE.resolve("never")                         # no-op
        self.rep("camera_open", "no camera", ongoing=True)
        RE.clear()                                  # full reset (tests only)
        self.assertEqual(RE.total(), 0)

    def test_report_never_raises_when_the_error_text_itself_fails(self):
        class Unprintable(Exception):
            def __str__(self):
                raise RuntimeError("no text")
        self.rep("vision_actuation", Unprintable(), prefix="act: ")
        self.assertEqual(RE.get("vision_actuation").last_text,
                         "act: Unprintable: <message unreadable>")

    def test_prefix_goes_in_front_of_the_error(self):
        self.rep("video_file", OSError("disk full"), prefix="encoder flush: ")
        self.assertEqual(RE.get("video_file").last_text,
                         "encoder flush: OSError: disk full")

    def test_after_clear_the_next_error_logs_again(self):
        self.rep("tracker", "a")
        RE.clear()
        self.rep("tracker", "b", now=1.0)
        self.assertEqual(self.out.getvalue().splitlines()[-1], "[rig error] tracker: b")


class TxDropWatchTests(unittest.TestCase):
    def test_the_very_first_count_is_the_baseline(self):
        w = RE.TxDropWatch()
        self.assertIsNone(w.feed(7))                # nothing seen before it
        self.assertIsNone(w.feed(7))
        self.assertEqual(w.dropped_since_reset, 0)

    def test_a_rise_reports_the_new_lines(self):
        w = RE.TxDropWatch()
        w.feed(0)
        self.assertEqual(w.feed(4), 4)
        self.assertIsNone(w.feed(4))
        self.assertEqual(w.feed(6), 2)
        self.assertEqual(w.dropped_since_reset, 6)

    def test_a_lower_count_after_a_due_restart_counts_from_zero(self):
        w = RE.TxDropWatch()
        w.feed(10)
        w.feed(12)
        self.assertIsNone(w.feed(0))                # Due rebooted, none lost
        self.assertEqual(w.feed(1), 1)
        self.assertEqual(w.feed(0 + 3), 2)
        self.assertEqual(w.dropped_since_reset, 5)

    def test_drops_between_the_restart_and_its_first_count_are_caught(self):
        w = RE.TxDropWatch()
        w.feed(12)
        self.assertEqual(w.feed(4), 4)              # rebooted, then lost 4

    def test_reset_keeps_the_last_count_before_start_as_the_baseline(self):
        w = RE.TxDropWatch()
        w.feed(0)
        w.feed(5)
        w.reset()                                   # session Start
        self.assertEqual(w.feed(9), 4)              # lost before the 1st probe
        self.assertEqual(w.dropped_since_reset, 4)


class DiskWriteWarningTests(unittest.TestCase):
    """One wording for a data file not on disk (docs/decisions/0269)."""

    def test_nothing_failed_is_blank(self):
        self.assertEqual(RE.disk_write_warning([]), "")

    def test_names_sorted_once_each(self):
        self.assertEqual(
            RE.disk_write_warning(["b.csv", "a.csv", "b.csv"]),
            "!! DISK WRITE FAILED: a.csv, b.csv - data not saved !!  ")


if __name__ == "__main__":
    unittest.main()
