"""
test_rig_log_tab.py - the Records Manager's Rig log tab, driven with a real Tk.

Adds, edits, resolves, reopens and deletes a note through the tab's own
handlers against a temp log file, and checks what lands on disk and in the
change-log callback (docs/decisions/0235). Skipped without a display.

Run from host/:  python -m unittest tests.test_rig_log_tab
"""

from __future__ import annotations

import os
import shutil
import tempfile
import tkinter as tk
import unittest
import unittest.mock as mock
from tkinter import ttk

from tmaze.core.records import rig_log
from tmaze.ui.rig_log_tab import RigLogTab


class RigLogTabTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        for name in ("showwarning", "showerror", "showinfo"):
            p = mock.patch(f"tkinter.messagebox.{name}")
            self.addCleanup(p.stop)
            setattr(self, name, p.start())
        self.dir = tempfile.mkdtemp(prefix="test_rig_tab_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "records", "rig", "rig_log.jsonl")
        self.logged = []
        self.operator = "RJ"
        nb = ttk.Notebook(self.root)
        self.tab = RigLogTab(
            nb, require_operator=lambda: self.operator,
            log_changes=lambda ch, op, src, f: self.logged.append(
                (list(ch), op, src, f)) or len(ch),
            set_status=lambda _t: None, path=self.path,
            categories_path=os.path.join(self.dir, "cats.json"))

    def _fill(self, text, category="bug", animals="", start="", end=""):
        self.tab.e_category.set(category)
        for e, v in ((self.tab.e_animals, animals), (self.tab.e_from, start),
                     (self.tab.e_to, end)):
            e.delete(0, "end")
            e.insert(0, v)
        self.tab.e_text.delete("1.0", "end")
        self.tab.e_text.insert("1.0", text)

    def test_add_resolve_reopen_delete(self):
        self._fill("left solenoid drips", animals="600", start="2026-12-01 09:00")
        self.tab._on_save()
        notes = rig_log.load(self.path).notes()
        self.assertEqual(len(notes), 1)
        n = notes[0]
        self.assertEqual((n.text, n.category, n.animals, n.effective_from,
                          n.operator), ("left solenoid drips", "bug", ["600"],
                                        "2026-12-01T09:00", "RJ"))
        self.assertEqual(self.tab._editing_id, n.id)
        self.assertEqual(self.tree_ids(), [n.id])
        changes, op, _src, f = self.logged[-1]
        self.assertEqual((op, f), ("RJ", "rig_log.jsonl"))
        self.assertIn((n.id, "(row)", "", "added"), changes)

        self.tab._on_resolve()
        n = rig_log.load(self.path).get(n.id)
        self.assertFalse(n.is_open())
        self.assertIsNotNone(n.effective_to)
        self.assertEqual(self.tree_ids(), [])      # filter shows open only

        self.tab._on_reopen()
        n = rig_log.load(self.path).get(n.id)
        self.assertTrue(n.is_open())
        self.assertIsNone(n.effective_to)

        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            self.tab._on_delete()
        self.assertEqual(len(rig_log.load(self.path)), 0)

    def test_edit_and_unchanged_save_logs_nothing(self):
        self._fill("bedding vendor changed", category="environment")
        self.tab._on_save()
        n_logged = len(self.logged)
        self.tab._on_save()                         # nothing edited
        self.assertEqual(len(self.logged), n_logged)
        self.tab.e_text.delete("1.0", "end")
        self.tab.e_text.insert("1.0", "bedding vendor changed (Teklad)")
        self.tab._on_save()
        note = rig_log.load(self.path).notes()[0]
        self.assertEqual(note.text, "bedding vendor changed (Teklad)")
        self.assertIn("text", [c[1] for c in self.logged[-1][0]])

    def test_no_operator_means_nothing_written(self):
        self.operator = None
        self._fill("x")
        self.tab._on_save()
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.logged, [])

    def test_bad_date_is_refused(self):
        self._fill("x", start="last monday")
        self.tab._on_save()
        self.assertFalse(os.path.exists(self.path))
        self.showwarning.assert_called()

    def tree_ids(self):
        return list(self.tab.tree.get_children())


if __name__ == "__main__":
    unittest.main()
