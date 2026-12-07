"""
test_maze_gui_import.py - importing the legacy monitor must not start it.

Before WP-3B5 (review finding [A-22]) ``tmaze.ui.maze_gui`` built its Tk window
and connected to the broker at import time. Now everything runs from
``main()`` (docs/decisions/0256).

Run from host/:  python -m unittest tests.test_maze_gui_import
"""

from __future__ import annotations

import importlib
import sys
import unittest
from unittest import mock

try:
    import tkinter  # noqa: F401
    HAVE_TK = True
except Exception:  # pragma: no cover
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "tkinter not available")
class MazeGuiImportTests(unittest.TestCase):
    def test_import_creates_no_window_and_no_broker_client(self):
        sys.modules.pop("tmaze.ui.maze_gui", None)
        with mock.patch("tkinter.Tk") as tk_cls, \
                mock.patch("tmaze.io.rig_io.RigClient") as client_cls:
            mod = importlib.import_module("tmaze.ui.maze_gui")
        tk_cls.assert_not_called()
        client_cls.assert_not_called()
        self.assertTrue(callable(mod.main))
        self.assertIn("NOT counted", mod.WATER_NOT_COUNTED)


if __name__ == "__main__":
    unittest.main()
