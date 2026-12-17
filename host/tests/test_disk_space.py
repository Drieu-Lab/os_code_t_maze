"""
test_disk_space.py - headless tests for the free-disk-space display helper.

Covers disk_space.disk_status: the human label, the low/OK threshold decision
(at/below counts as low), the low-space one-decimal formatting, and the
unmeasurable ("unknown") case, per docs/decisions/0151. Pure stdlib; no Tk/OS.

Run from host/:  python -m unittest test_disk_space
"""

from __future__ import annotations

import unittest

from tmaze.core import disk_space

_GB = 1024 ** 3


class TestDiskStatus(unittest.TestCase):
    def test_plenty_of_space_is_not_low(self):
        s = disk_space.disk_status(300 * _GB, warn_gb=40)
        self.assertFalse(s.is_low)
        self.assertEqual(s.text, "Disk: 300 GB free")
        self.assertAlmostEqual(s.free_gb, 300.0, places=3)

    def test_below_threshold_is_low(self):
        s = disk_space.disk_status(30 * _GB, warn_gb=40)
        self.assertTrue(s.is_low)
        self.assertEqual(s.text, "Disk: 30 GB free")

    def test_exactly_at_threshold_counts_as_low(self):
        s = disk_space.disk_status(40 * _GB, warn_gb=40)
        self.assertTrue(s.is_low)

    def test_low_space_shows_one_decimal(self):
        # 2.4 GB free should not collapse to a blunt "2 GB".
        s = disk_space.disk_status(int(2.4 * _GB), warn_gb=40)
        self.assertEqual(s.text, "Disk: 2.4 GB free")
        self.assertTrue(s.is_low)

    def test_configurable_threshold(self):
        # Same free space, different thresholds flip the flag.
        self.assertFalse(disk_space.disk_status(60 * _GB, warn_gb=50).is_low)
        self.assertTrue(disk_space.disk_status(60 * _GB, warn_gb=80).is_low)

    def test_unknown_when_unmeasurable(self):
        s = disk_space.disk_status(None, warn_gb=40)
        self.assertEqual(s.text, "Disk: unknown")
        self.assertTrue(s.is_low)
        self.assertIsNone(s.free_gb)


class TestSpaceNeeded(unittest.TestCase):
    """docs/decisions/0317: measured rates x 1.5 + 2 GB to close the files."""

    def test_sixty_minutes_of_h264(self):
        expected = (15.1e9 + 0.1e9) * 1.5 + 2e9
        self.assertAlmostEqual(disk_space.space_needed("h264", 60), expected)

    def test_lossless_is_far_larger(self):
        self.assertAlmostEqual(disk_space.space_needed("ffv1", 60),
                               (252e9 + 0.1e9) * 1.5 + 2e9)

    def test_video_off_needs_little_more_than_the_reserve(self):
        self.assertAlmostEqual(disk_space.space_needed(None, 60),
                               0.1e9 * 1.5 + 2e9)

    def test_unknown_codec_is_assumed_lossless(self):
        self.assertEqual(disk_space.recording_rate("vp9"),
                         disk_space.recording_rate("ffv1"))
        self.assertEqual(disk_space.recording_rate("H264"),
                         disk_space.recording_rate("h264"))


class TestStartSpaceCheck(unittest.TestCase):
    def test_enough_space_starts(self):
        r = disk_space.start_space_check(30 * 10 ** 9, "h264", 60)
        self.assertTrue(r.ok)
        self.assertEqual(r.reason, "")

    def test_too_little_space_refuses_with_the_numbers(self):
        r = disk_space.start_space_check(20 * 10 ** 9, "h264", 60)
        self.assertFalse(r.ok)
        self.assertIn("60 min of h264 video", r.reason)
        self.assertIn(f"{r.needed_bytes / _GB:.1f} GB", r.reason)
        self.assertIn(f"{20e9 / _GB:.1f} GB is free", r.reason)

    def test_no_time_limit_assumes_ninety_minutes(self):
        r = disk_space.start_space_check(30 * 10 ** 9, "h264", None)
        self.assertFalse(r.ok)
        self.assertAlmostEqual(r.needed_bytes, disk_space.space_needed("h264", 90))
        self.assertIn("90 min", r.reason)

    def test_unmeasurable_drive_refuses(self):
        for codec in ("h264", None):
            with self.subTest(codec=codec):
                r = disk_space.start_space_check(None, codec, 60)
                self.assertFalse(r.ok)
                self.assertIn("Cannot measure", r.reason)

    def test_video_off_session_files_only(self):
        r = disk_space.start_space_check(int(2.5e9), None, 60)
        self.assertTrue(r.ok)
        refused = disk_space.start_space_check(int(1.5e9), None, 60)
        self.assertFalse(refused.ok)
        self.assertIn("session files", refused.reason)


class TestStorageLevel(unittest.TestCase):
    def level(self, free, codec="h264", warn_gb=40, minutes_left=None):
        return disk_space.storage_level(free, codec, warn_gb, minutes_left)

    def test_plenty_is_ok(self):
        self.assertEqual(self.level(300 * _GB), disk_space.LEVEL_OK)

    def test_at_or_below_the_operator_threshold_is_low(self):
        self.assertEqual(self.level(40 * _GB), disk_space.LEVEL_LOW)

    def test_less_than_the_rest_of_the_session_needs_is_low(self):
        free = int(disk_space.space_needed("h264", 45)) - 1
        self.assertEqual(self.level(free, warn_gb=0, minutes_left=45),
                         disk_space.LEVEL_LOW)
        self.assertEqual(self.level(free, warn_gb=0, minutes_left=None),
                         disk_space.LEVEL_OK)

    def test_critical_and_immediate_boundaries(self):
        critical = disk_space.space_needed("h264", disk_space.CRITICAL_MINUTES)
        immediate = disk_space.space_needed("h264", disk_space.IMMEDIATE_MINUTES)
        self.assertEqual(self.level(int(critical) + 1, warn_gb=0),
                         disk_space.LEVEL_OK)
        self.assertEqual(self.level(int(critical) - 1, warn_gb=0),
                         disk_space.LEVEL_CRITICAL)
        self.assertEqual(self.level(int(immediate), warn_gb=0),
                         disk_space.LEVEL_CRITICAL)
        self.assertEqual(self.level(int(immediate) - 1, warn_gb=0),
                         disk_space.LEVEL_IMMEDIATE)

    def test_h264_thresholds_in_gb(self):
        # About 5.8 GB and 2.8 GB of free space with the measured H.264 rate.
        self.assertAlmostEqual(
            disk_space.space_needed("h264", disk_space.CRITICAL_MINUTES) / 1e9,
            5.8, places=1)
        self.assertAlmostEqual(
            disk_space.space_needed("h264", disk_space.IMMEDIATE_MINUTES) / 1e9,
            2.76, places=2)

    def test_video_off_thresholds_sit_at_the_reserve(self):
        self.assertEqual(self.level(int(2.01e9), codec=None, warn_gb=0),
                         disk_space.LEVEL_CRITICAL)
        self.assertEqual(self.level(int(1.9e9), codec=None, warn_gb=0),
                         disk_space.LEVEL_IMMEDIATE)
        self.assertEqual(self.level(int(3e9), codec=None, warn_gb=0),
                         disk_space.LEVEL_OK)

    def test_unmeasurable_during_a_session_is_only_low(self):
        self.assertEqual(self.level(None), disk_space.LEVEL_LOW)


if __name__ == "__main__":
    unittest.main()
