"""A real Records Manager window over synthetic, temporary records.

Shared by the Records Manager GUI tests. Everything the window reads or
writes is redirected into one temporary folder: the resources repo
(``animals.json``, ``daily_log.csv``, the change log, identity corrections),
the recordings root, the session registry and the window's preference file.
The experimenter profile (none by default) and the operator list are fixed
by the fixture, not read from the machine.
No live or scratch records, recordings or archives are touched, and the DLC
status threads are not started. Message boxes are replaced by a mock whose
answers each test sets.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tmaze.core.records import daily_log

TODAY = dt.date.today().isoformat()


def days_ago(n: int) -> str:
    return (dt.date.today() - dt.timedelta(days=n)).isoformat()


def session_id(animal: str, date: str, hhmmss: str) -> str:
    return f"{animal}_{date.replace('-', '')}_{hhmmss}"


SYNTHETIC_ROSTER = [
    {"id": "812", "aliases": ["Rat 812"], "daily_water_ml": 8.0,
     "experimenter": "RJ", "cohort": "Pilot B"},
    {"id": "813", "aliases": [], "daily_water_ml": 8.0,
     "experimenter": "RJ", "cohort": "Pilot B"},
]


class RecordsManagerFixture:
    """Build with ``RecordsManagerFixture(case)``; then ``.open()`` the
    window. ``case`` is the running ``unittest.TestCase`` (for cleanups and
    skipping without a display)."""

    def __init__(self, case: unittest.TestCase, roster=None,
                 daily_rows=None, operator: str = "RJ",
                 experimenter: str = "",
                 operators=("RJ", "GY")) -> None:
        self.case = case
        self.experimenter = experimenter
        self.operators = list(operators)
        self.tmp = tempfile.TemporaryDirectory(prefix="rm_fixture_")
        case.addCleanup(self.tmp.cleanup)
        base = self.tmp.name
        self.resources = os.path.join(base, "resources")
        self.records = os.path.join(self.resources, "records", "animal")
        os.makedirs(self.records)
        self.rec_root = os.path.join(base, "recordings", "phase3_recordings")
        os.makedirs(self.rec_root)
        self.registry_dir = os.path.join(base, "registry")
        os.makedirs(self.registry_dir)
        self.prefs = os.path.join(base, "records_manager.json")
        with open(self.prefs, "w", encoding="utf-8") as fh:
            json.dump({"operator": operator}, fh)
        self.animals_path = os.path.join(self.records, "animals.json")
        self.daily_path = os.path.join(self.records, "daily_log.csv")
        self.changes_path = os.path.join(self.records, "records_changes.csv")
        self.write_roster(SYNTHETIC_ROSTER if roster is None else roster)
        if daily_rows:
            self.write_daily(daily_rows)
        self.rm = None
        self.box = None

    # ------------------------------------------------------------ files
    def write_roster(self, records) -> None:
        with open(self.animals_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 7, "animals": records}, fh)

    def write_daily(self, rows) -> None:
        full = []
        for r in rows:
            row = {f: "" for f in daily_log.FIELDS}
            row.update(r)
            full.append(row)
        daily_log.write_rows(full, self.daily_path)

    def daily(self):
        return daily_log.load_rows(self.daily_path)

    def row(self, animal: str, date: str):
        for r in self.daily():
            if r["animal_id"] == animal and r["date"] == date:
                return r
        return None

    def add_session(self, animal: str, date: str, hhmmss: str,
                    task_ul: float, manual_ul: float = 0.0,
                    root: str = "", **bundle) -> str:
        """A synthetic session bundle under the recordings root (or
        ``root``); returns its session id."""
        from tests.test_session_registry import _make_bundle, _summary
        sid = session_id(animal, date, hhmmss)
        _make_bundle(
            root or self.rec_root, sid,
            summary=_summary(
                animal=animal,
                estimated_water={"ul": task_ul, "pulses": 3},
                manual_water={"ul": manual_ul,
                              "pulses": 1 if manual_ul else 0}),
            animal_state={"animal": animal, "date": date},
            session_meta={"stage": "Phase 3",
                          "reward_type": "sucrose_10pct"},
            **bundle)
        return sid

    def build_registry(self) -> None:
        """Write the session list from the bundles now under the recordings
        root, as Update session list & reports would."""
        from tmaze.core.session import session_registry
        from tmaze.tools import build_session_registry
        rows, _tags = session_registry.build([self.rec_root])
        path = os.path.join(self.registry_dir,
                            build_session_registry.REGISTRY_FILENAME)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(session_registry.render_registry_csv(rows))

    def aside_text(self) -> str:
        """Every label in the water panel beside the daily form, in order."""
        out = []

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    text = child.cget("text")
                except tk.TclError:
                    text = ""
                if text:
                    out.append(str(text))
                walk(child)
        walk(self.rm.d_aside)
        return " | ".join(out)

    def change_log(self):
        from tmaze.core.records import records_changelog
        return records_changelog.load_entries(self.changes_path)

    # ------------------------------------------------------------ window
    def open(self):
        from tmaze.ui import records_manager as RM
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        root.withdraw()
        self.case.addCleanup(self._destroy, root)
        roots = [Path(self.rec_root)]
        patches = [
            mock.patch.dict(os.environ, {
                "OS_CODE_T_MAZE_RESOURCES": self.resources,
                "TMAZE_RECORDINGS_ARCHIVES": ";",
                "TMAZE_EXPERIMENTER_PROFILE": self.experimenter}),
            # The profile's name filters the rats; its folders are never read.
            mock.patch("tmaze.paths.active_experimenter_profile",
                       return_value=None),
            mock.patch.object(RM.operators, "load_operators",
                              return_value=list(self.operators)),
            mock.patch.object(RM, "_PREFS_PATH", self.prefs),
            mock.patch.object(RM.paths, "registry_output_dir",
                              return_value=Path(self.registry_dir)),
            mock.patch.object(RM, "phase3_recordings_roots",
                              return_value=roots),
            mock.patch.object(RM, "scan_primary_root",
                              return_value=roots[0]),
            mock.patch.object(RM, "phase3_recordings_archives",
                              return_value=[]),
            # Both the folder scan and history read the same exclusion list.
            mock.patch.object(RM.session_ignore, "load_ignored_checked",
                              return_value=(set(), "")),
            mock.patch.object(RM.RecordsManager, "_refresh_dlc_status",
                              lambda self, repeat=True: None),
            mock.patch.object(RM.RecordsManager, "_poll_dlc_progress",
                              lambda self: None),
        ]
        for p in patches:
            p.start()
            self.case.addCleanup(p.stop)
        box = mock.patch.object(RM, "messagebox")
        self.box = box.start()
        self.case.addCleanup(box.stop)
        self.box.askyesno.return_value = True
        # The daily tab shows its dialogs through the same mock.
        daily_box = mock.patch("tmaze.ui.records_daily_tab.messagebox", self.box)
        daily_box.start()
        self.case.addCleanup(daily_box.stop)
        self.box.askyesnocancel.return_value = True
        self.root = root
        self.rm = RM.RecordsManager(root)
        root.update_idletasks()
        return self.rm

    @staticmethod
    def _destroy(root) -> None:
        try:
            # A later fixture's update() also pumps Tcl timers from an old
            # window. Cancel them before Tk drops their Python callbacks.
            for timer in root.tk.splitlist(root.tk.call("after", "info")):
                root.tk.call("after", "cancel", timer)
            root.destroy()
        except tk.TclError:
            pass

    def reopen(self):
        """A second, fresh window over the same files (reopening the app)."""
        self._destroy(self.root)
        return self.open()

    # ------------------------------------------------------------ actions
    def pick_animal(self, animal: str) -> None:
        """What choosing an animal in the Daily dropdown does."""
        self.rm.d_vars["animal_id"].set(animal)
        self.rm._on_form_animal()

    def type(self, field: str, value: str) -> None:
        self.rm.d_vars[field].set(value)

    def save(self) -> None:
        self.rm._save_daily()
