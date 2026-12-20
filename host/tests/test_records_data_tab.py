"""The Records Manager's six tabs and its Data management tab.

Each Data management button calls the window's existing handler (replaced
by mocks here, so no job, Git write or tracking run starts); opening a tab
runs nothing (docs/decisions/0337). Synthetic records only.
"""

from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

from tmaze.ui.records_data_tab import DataManagementTab
from tests.records_manager_fixture import RecordsManagerFixture

TABS = ["Daily entry", "Sessions", "Animal roster", "Weight & water",
        "Rig log", "Data management"]
HANDLERS = {"align": "_on_fit_pending", "generate": "_on_generate",
            "integrity": "_integrity_check", "reload": "_on_reload",
            "import": "_on_import", "commit": "_on_commit_records",
            "pick_recordings": "_on_pick_recordings",
            "archives": "_on_manage_archives",
            "open_workbook": "_open_workbook",
            "open_records": "_open_records_folder",
            "run_dlc": "_on_run_dlc", "stop_dlc": "_on_stop_dlc"}


class DataTabAloneTest(unittest.TestCase):

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.nb = ttk.Notebook(self.root)
        self.commands = {a: mock.Mock(name=a) for a in DataManagementTab.ACTIONS}

    def _tab(self, locked=False):
        return DataManagementTab(
            self.nb, self.commands, tk.StringVar(self.root), locked,
            "", tk.StringVar(self.root), tk.StringVar(self.root))

    def test_building_runs_nothing_and_each_button_runs_its_own_handler(self):
        tab = self._tab()
        for cmd in self.commands.values():
            cmd.assert_not_called()
        for name, button in tab.buttons.items():
            button.invoke()
            self.commands[name].assert_called_once()
        self.assertEqual(sorted(tab.buttons), sorted(DataManagementTab.ACTIONS))

    def test_a_profile_locks_the_folder_buttons(self):
        tab = self._tab(locked=True)
        for name in ("pick_recordings", "archives"):
            self.assertEqual(str(tab.buttons[name].cget("state")), "disabled")
            tab.buttons[name].invoke()
            self.commands[name].assert_not_called()

    def test_every_action_needs_a_handler(self):
        del self.commands["commit"]
        with self.assertRaises(ValueError):
            self._tab()


class WindowTabsTest(unittest.TestCase):

    def setUp(self):
        self.mocks = {}
        from tmaze.ui import records_manager as RM
        for action, method in HANDLERS.items():
            if action == "reload":
                continue
            p = mock.patch.object(RM.RecordsManager, method)
            self.mocks[action] = p.start()
            self.addCleanup(p.stop)
        self.f = RecordsManagerFixture(self)
        self.rm = self.f.open()

    def test_six_tabs_in_order_and_opening_them_runs_nothing(self):
        nb = self.rm.nb
        names = [nb.tab(t, "text") for t in nb.tabs()]
        self.assertEqual(names, TABS)
        for t in nb.tabs():
            nb.select(t)
            self.f.root.update()
        for m in self.mocks.values():
            m.assert_not_called()

    def test_the_header_names_the_editor_and_shared_scope(self):
        self.assertEqual(self.rm.operator_var.get(), "RJ")
        self.assertIn("shared", self.rm.scope_label.cget("text").lower())

    def test_ctrl_s_saves_only_on_daily_entry(self):
        with mock.patch.object(type(self.rm), "_save_daily") as save:
            for t in self.rm.nb.tabs():
                self.rm.nb.select(t)
                self.rm._on_ctrl_s()
            save.assert_called_once()

    def test_job_buttons_lock_while_a_job_runs(self):
        self.rm._set_toolbar_enabled(False)
        for button in self.rm.data_tab.job_buttons():
            self.assertEqual(str(button.cget("state")), "disabled")
        self.assertEqual(
            str(self.rm.data_tab.buttons["reload"].cget("state")), "normal")
        self.rm._set_toolbar_enabled(True)


if __name__ == "__main__":
    unittest.main()
