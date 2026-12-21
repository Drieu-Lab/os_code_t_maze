"""Water figures in the Records Manager agree wherever they are shown.

The panel beside the daily form, the history table and the Weight & water
tab read the same day account (docs/decisions/0337). A date whose sessions
are not all in the session list shows no figure rather than a smaller one.
Synthetic animals and recordings only (``records_manager_fixture``).
"""

from __future__ import annotations

import unittest

from tests.records_manager_fixture import (RecordsManagerFixture, TODAY,
                                           days_ago, session_id)


def _history_cell(f, animal, date, column="total_ml"):
    f.rm.d_filter.set(animal)
    f.rm._on_history_filter()
    for iid in f.rm.d_tree.get_children():
        if (f.rm.d_tree.set(iid, "animal_id") == animal
                and f.rm.d_tree.set(iid, "date") == date):
            return f.rm.d_tree.set(iid, column)
    raise AssertionError(f"no history row for {animal} {date}")


def _status_text(f) -> str:
    out = []

    def walk(widget):
        for child in widget.winfo_children():
            try:
                text = child.cget("text")
            except Exception:
                text = ""
            if text:
                out.append(str(text))
            walk(child)
    walk(f.rm.dash_strip)
    return " | ".join(out)


class SameDayAccountTest(unittest.TestCase):

    def setUp(self):
        self.f = RecordsManagerFixture(self)
        self.f.add_session("812", TODAY, "090000", 4000.0, 200.0)
        self.f.add_session("812", TODAY, "130000", 2100.0)
        self.f.open()

    def test_panel_history_and_chart_show_one_figure(self):
        f = self.f
        self.assertEqual(f.rm._daily_key, ("812", TODAY))
        panel = f.aside_text()
        self.assertIn("Total water (mL) | 6.30", panel)
        self.assertIn("Estimated remaining supplement (mL) | 1.70", panel)
        self.assertIn("6.30", _history_cell(f, "812", TODAY))
        self.assertIn("= 6.30", _status_text(f))
        self.assertIn("1.70", _status_text(f))
        trend = f.rm._water_trend("812", days_ago(6), TODAY)
        self.assertEqual(trend[-1]["date"], TODAY)
        self.assertAlmostEqual(trend[-1]["total_ml"], 6.3)

    def test_a_saved_supplement_updates_every_figure(self):
        f = self.f
        f.type("weight_g", "300")
        f.type("baseline_g", "330")
        f.type("supp_water_ml", "0.5")
        f.save()
        panel = f.aside_text()
        self.assertIn("Total water (mL) | 6.80", panel)
        self.assertIn("Estimated remaining supplement (mL) | 1.20", panel)
        self.assertIn("6.80", _history_cell(f, "812", TODAY))
        self.assertIn("= 6.80", _status_text(f))
        self.assertIn("1.20", _status_text(f))
        trend = f.rm._water_trend("812", days_ago(6), TODAY)
        self.assertAlmostEqual(trend[-1]["total_ml"], 6.8)

    def test_session_supplement_follows_the_saved_day_without_rebuilding(self):
        f = self.f
        f.build_registry()
        f.reopen()
        rows = f.rm.registry_rows
        self.assertEqual(len(rows), 2)
        rows[0]["supp_water_ml"] = "9"  # Deliberately stale registry snapshot.
        f.rm._show_session(rows[0])

        def metrics():
            return f.rm.s_metrics.get("1.0", "end")

        self.assertIn("Daily supplement: -", metrics())
        f.type("weight_g", "300")
        f.type("supp_water_ml", "0.5")
        self.assertIn("Daily supplement: -", metrics())
        f.save()
        self.assertIn("Daily supplement: 0.5 mL", metrics())
        self.assertEqual(rows[0]["supp_water_ml"], "9")
        f.rm._show_session(rows[1])
        self.assertIn("Daily supplement: 0.5 mL", metrics())
        for other in (dict(rows[0], animal="813"), dict(rows[0], date=days_ago(1))):
            f.rm._render_metrics(other)
            self.assertIn("Daily supplement: -", metrics())
        f.write_daily([dict(animal_id="812", date=TODAY, supp_access_min="2")])
        f.rm._reread_water()
        self.assertIn("Daily supplement: 2 min access", metrics())
        f.rm._water_daily_problem = "unreadable"
        f.rm._render_metrics(rows[0])
        self.assertIn("Daily supplement: unavailable", metrics())

    def test_an_unsaved_edit_is_not_counted(self):
        f = self.f
        f.type("supp_water_ml", "0.5")
        f.rm._mark_daily_dirty()
        panel = f.aside_text()
        self.assertIn("Total water (mL) | 6.30", panel)
        self.assertIn("Unsaved water edits are not included.", panel)

    def test_a_new_session_shows_after_re_reading(self):
        f = self.f
        f.add_session("812", TODAY, "170000", 1000.0)
        self.assertIn("Total water (mL) | 6.30", f.aside_text())
        f.rm._reread_water()
        self.assertIn("Total water (mL) | 7.30", f.aside_text())
        self.assertIn("7.30", _history_cell(f, "812", TODAY))


class SessionListBehindTest(unittest.TestCase):

    def test_history_waits_for_the_same_readable_copy_as_stop(self):
        from pathlib import Path
        from unittest import mock
        from tmaze.core.session import session_registry
        from tmaze.ui import records_manager as RM

        date = days_ago(2)
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": date, "weight_g": "300", "baseline_g": "330"}])
        archive = Path(f.tmp.name) / "archive"
        sid = f.add_session("812", date, "090000", 500.0)
        f.add_session("812", date, "090000", 3000.0, root=str(archive))
        f.build_registry()
        rm = f.open()
        roots = [f.rec_root, str(archive)]
        with mock.patch.object(RM, "phase3_recordings_roots", return_value=roots):
            (Path(f.rec_root) / sid / f"session_{sid}.json").write_text("{", encoding="utf-8")
            rm._reread_water()
            self.assertAlmostEqual(rm._day_water("812", date).task_ml, 3.0)
            self.assertEqual(_history_cell(f, "812", date), "list behind")
            self.assertIn("outdated: 1", rm.banner_var.get())
            rows, _ = session_registry.build(roots)
            self.assertEqual([r["root"] for r in rows], [str(archive)])
            Path(rm.registry_path).write_text(session_registry.render_registry_csv(rows),
                                              encoding="utf-8")
            rm._on_reload()
            self.assertEqual(_history_cell(f, "812", date), "3.00")
            self.assertNotIn("outdated", rm.banner_var.get())

    def test_a_past_date_missing_from_the_list_shows_no_figure(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(2), "weight_g": "300",
             "baseline_g": "330"}])
        f.add_session("812", days_ago(2), "090000", 3000.0)
        f.open()
        self.assertEqual(_history_cell(f, "812", days_ago(2)), "list behind")
        point = [r for r in f.rm._water_trend("812", days_ago(6), TODAY)
                 if r["date"] == days_ago(2)]
        self.assertIsNone(point[0]["total_ml"])
        self.assertTrue(point[0]["withheld"])
        f.build_registry()
        f.rm._on_reload()
        self.assertIn("3.00", _history_cell(f, "812", days_ago(2)))
        point = [r for r in f.rm._water_trend("812", days_ago(6), TODAY)
                 if r["date"] == days_ago(2)]
        self.assertAlmostEqual(point[0]["total_ml"], 3.0)

    def test_a_window_left_open_overnight_withholds_the_day(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "300",
             "baseline_g": "330"}])
        f.add_session("812", days_ago(1), "090000", 3000.0)
        f.build_registry()
        from unittest import mock
        # The window is opened and read yesterday...
        with mock.patch("tmaze.ui.records_daily_tab._today",
                        return_value=days_ago(1)), \
                mock.patch("tmaze.ui.records_manager._today_iso",
                           return_value=days_ago(1)):
            f.open()
            self.assertIn("3.00", _history_cell(f, "812", days_ago(1)))
        # ...a later session that day reaches neither the scan nor the list.
        f.add_session("812", days_ago(1), "150000", 1000.0)
        # The open record still reads the folders themselves.
        self.assertIn("4.00", _history_cell(f, "812", days_ago(1)))
        f.rm._bump_date(1)
        self.assertEqual(f.rm._daily_key, ("812", TODAY))
        self.assertEqual(_history_cell(f, "812", days_ago(1)), "not re-read")
        f.rm._poll_files_changed()
        self.assertEqual(f.rm.on_disk_scanned_on, TODAY)
        self.assertEqual(_history_cell(f, "812", days_ago(1)), "list behind")

    def test_an_unreadable_daily_table_is_not_shown_as_not_entered(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "300",
             "supp_water_ml": "0.5"}])
        f.open()
        with open(f.daily_path, "wb") as fh:
            fh.write(b"\xff\xfe not a csv \x00\x81")
        f.rm._reread_water()
        panel = f.aside_text()
        self.assertIn("Unknown (daily table unreadable)", panel)
        self.assertNotIn("Not entered", panel)
        self.assertNotIn("No daily record saved", panel)

    def test_an_archive_copy_counts_once(self):
        f = RecordsManagerFixture(self)
        f.add_session("812", TODAY, "090000", 4000.0)
        import os
        import shutil
        archive = os.path.join(f.tmp.name, "archive")
        shutil.copytree(f.rec_root, archive)
        f.open()
        from unittest import mock
        from pathlib import Path
        from tmaze.ui import records_manager as RM
        with mock.patch.object(RM, "phase3_recordings_roots",
                               return_value=[Path(f.rec_root), Path(archive)]):
            f.rm._reread_water()
            self.assertIn("Total water (mL) | 4.00", f.aside_text())


class MainSupplyAndTimedAccessTest(unittest.TestCase):

    def test_main_supply_only_and_timed_access_minutes(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "300",
             "baseline_g": "330", "bottle_water_ml": "7.5",
             "supp_access_min": "7"}])
        f.open()
        panel = f.aside_text()
        self.assertIn("Sessions found | None", panel)
        self.assertIn("Main supply (mL) | 7.5 mL", panel)
        self.assertIn("Timed supplement (min) | 7 min", panel)
        # Minutes are not mL: the total is the known amount, marked partial,
        # and no remaining supplement is offered.
        self.assertIn("Total water (mL) | 7.50 \u00b7 partial", panel)
        self.assertIn("Remaining supplement unavailable", panel)

    def test_a_saved_zero_is_shown_as_zero(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "300",
             "baseline_g": "330", "supp_water_ml": "0"}])
        f.open()
        self.assertIn("Task supplement (mL) | 0 mL", f.aside_text())


class IdentityDecisionTest(unittest.TestCase):

    def test_a_disputed_session_leaves_every_figure_at_once(self):
        f = RecordsManagerFixture(self)
        f.add_session("812", TODAY, "090000", 4000.0)
        f.open()
        self.assertIn("Total water (mL) | 4.00", f.aside_text())
        from tmaze.core.records import identity_corrections as ic
        ic.append_event({"session_id": session_id("812", TODAY, "090000"),
                         "status": ic.DISPUTED, "original_animal": "812",
                         "corrected_animal": "813", "operator": "RJ",
                         "evidence": "synthetic"})
        f.rm._reread_water()
        panel = f.aside_text()
        self.assertNotIn("Total water (mL) | 4.00", panel)
        self.assertNotIn("4.00", _history_cell(f, "812", TODAY))
        self.assertNotIn("4.00", _history_cell(f, "813", TODAY))
        self.assertNotIn("= 4.00", _status_text(f))


if __name__ == "__main__":
    unittest.main()
