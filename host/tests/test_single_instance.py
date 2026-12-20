"""
test_single_instance.py - one controlling Experiment Control (ADR-0330).

Uses a test-only mutex name, so it never collides with a running rig.

Run from host/:  python -m unittest tests.test_single_instance
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest

from tmaze.io import single_instance
from tmaze.ui import experiment_control


class SingleInstanceTest(unittest.TestCase):
    NAME = f"Local\\TMazeExperimentControlTest_{os.getpid()}"

    @unittest.skipUnless(sys.platform == "win32", "Windows mutex")
    def test_second_holder_is_refused_until_the_first_releases(self):
        first = single_instance.acquire(self.NAME)
        self.assertIsNotNone(first)
        self.addCleanup(first.release)
        self.assertIsNone(single_instance.acquire(self.NAME))
        first.release()
        again = single_instance.acquire(self.NAME)
        self.assertIsNotNone(again)
        again.release()


class LayoutArgumentTest(unittest.TestCase):
    def test_classic_is_the_default_and_camera_is_accepted(self):
        self.assertEqual(experiment_control.parse_args([]).layout, "classic")
        self.assertEqual(experiment_control.parse_args(
            ["--layout", "camera"]).layout, "camera")

    def test_unknown_layout_is_refused(self):
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            experiment_control.parse_args(["--layout", "tiles"])


if __name__ == "__main__":
    unittest.main()
