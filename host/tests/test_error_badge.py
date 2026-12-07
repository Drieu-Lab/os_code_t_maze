"""
test_error_badge.py - the red error badge in Experiment Control.

Builds the real badge in a hidden Tk window: it appears above the status bar
when a background part reports an error, its details window's Clear button
hides one-off errors but keeps parts that are still broken, and it hides once
nothing is left (docs/decisions/0255).

Run from host/:  python -m unittest tests.test_error_badge
"""

from __future__ import annotations

import io
import tkinter as tk
import unittest
from tkinter import ttk

from tmaze.core import runtime_errors
from tmaze.ui import experiment_control as EC


class ErrorBadgeTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:            # no display (headless CI)
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self.status = ttk.Label(self.root, text="status")
        self.status.pack(side=tk.BOTTOM)
        self.badge = EC.build_error_badge(self.root, self.status)

    def _poll(self):
        self.badge.after(EC.ERROR_BADGE_POLL_MS + 100, self.root.quit)
        self.root.mainloop()

    def _shown(self) -> bool:
        return self.badge in self.root.pack_slaves()

    def _report(self, source, text, **kw):
        runtime_errors.report(source, text, stream=io.StringIO(), **kw)

    def _details_window(self) -> tk.Toplevel:
        # A click is only delivered to a mapped window: show it off-screen.
        self.root.geometry("+-3000+-3000")
        self.root.deiconify()
        self.root.update()
        self.badge.event_generate("<Button-1>")
        self.root.update()
        wins = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(wins), 1)
        return wins[0]

    def _button(self, win, label):
        for frame in win.winfo_children():
            for child in frame.winfo_children():
                if isinstance(child, ttk.Button) and child.cget("text") == label:
                    return child
        self.fail(f"no {label} button")

    def test_hidden_until_an_error_is_reported(self):
        self.assertFalse(self._shown())
        self._report("tracker", "bad frame")
        self._poll()
        self.assertTrue(self._shown())
        self.assertEqual(self.badge.cget("text"),
                         "! 1 rig problem (1x) - click for details")
        # Packed right after the status bar, i.e. just above it.
        slaves = self.root.pack_slaves()
        self.assertEqual(slaves.index(self.badge), slaves.index(self.status) + 1)

    def test_clear_keeps_a_part_that_is_still_broken(self):
        self._report("tracker", "bad frame")
        self._report("dlc_helper", "helper stopped", ongoing=True)
        self._poll()
        win = self._details_window()
        self.assertIn("[still failing]", win.winfo_children()[0].get("1.0", "end"))
        self._button(win, "Clear").invoke()
        self.assertIsNone(runtime_errors.get("tracker"))
        self.assertIsNotNone(runtime_errors.get("dlc_helper"))
        self.assertTrue(self._shown())
        runtime_errors.resolve("dlc_helper")
        self._poll()
        self.assertFalse(self._shown())


if __name__ == "__main__":
    unittest.main()
