"""
test_rig_note_dialog.py - the quick "Rig note..." popup, driven with a real Tk.

Fills the popup and saves against temp files: the note and its change-log lines
land on disk and the caller is told the new note; missing operator / category
/ text writes nothing (docs/decisions/0235). Skipped without a display.

Run from host/:  python -m unittest tests.test_rig_note_dialog
"""

from __future__ import annotations

import os
import shutil
import tempfile
import tkinter as tk
import unittest
import unittest.mock as mock

from tmaze.core.records import rig_log
from tmaze.ui.rig_note_dialog import open_rig_note_dialog


def _children(widget, kind):
    out = []
    for w in widget.winfo_children():
        if isinstance(w, kind):
            out.append(w)
        out.extend(_children(w, kind))
    return out


class RigNoteDialogTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.warn = mock.patch("tkinter.messagebox.showwarning").start()
        self.addCleanup(mock.patch.stopall)
        self.dir = tempfile.mkdtemp(prefix="test_rig_note_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "rig_log.jsonl")
        self.cl = os.path.join(self.dir, "records_changes.csv")
        self.saved = []

    def _open(self, default_operator="RJ"):
        win = open_rig_note_dialog(
            self.root, default_operator=default_operator,
            session_id="600_20261203_100000", on_saved=self.saved.append,
            path=self.path, changelog_path=self.cl,
            categories_path=os.path.join(self.dir, "cats.json"),
            operator_names=["RJ", "CD"])
        from tkinter import ttk
        combos = _children(win, ttk.Combobox)
        entries = _children(win, ttk.Entry)
        entries = [e for e in entries if not isinstance(e, ttk.Combobox)]
        text = _children(win, tk.Text)[0]
        save = [b for b in _children(win, ttk.Button)
                if b.cget("text") == "Save"][0]
        return win, combos, entries, text, save

    def test_save_writes_note_and_reports_it(self):
        _win, (cat, op), (rats, start), text, save = self._open()
        self.assertEqual(op.get(), "RJ")
        cat.set("rig_hardware")
        rats.insert(0, "600")
        start.insert(0, "2026-11-30")
        text.insert("1.0", "cue speaker loose")
        save.invoke()
        note = rig_log.load(self.path).notes()[0]
        self.assertEqual((note.category, note.animals, note.effective_from,
                          note.session_id, note.operator),
                         ("rig_hardware", ["600"], "2026-11-30",
                          "600_20261203_100000", "RJ"))
        self.assertEqual([n.id for n in self.saved], [note.id])
        self.assertTrue(os.path.exists(self.cl))

    def test_missing_operator_or_text_writes_nothing(self):
        _win, (cat, _op), _e, text, save = self._open(default_operator="ZZ")
        cat.set("bug")
        text.insert("1.0", "x")
        save.invoke()                           # no operator chosen
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.saved, [])
        self.warn.assert_called()


if __name__ == "__main__":
    unittest.main()
