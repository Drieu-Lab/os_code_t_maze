"""ADR-0344: one saved daily record through rename, display and Start."""

import datetime as dt
import json
import unittest
from pathlib import Path
from unittest import mock

from tests.records_manager_fixture import RecordsManagerFixture, TODAY, days_ago
from tmaze.core.records import (
    RecordsFileError, animals, daily_entry, daily_log, daily_water, dashboard, records_edits,
)
from tmaze.ui import session_controller as sc


def labels(parent):
    return " ".join(str(widget.cget("text")) for widget in parent.winfo_children()
                    if "text" in widget.keys())


def start_panel(registry):
    panel = mock.Mock(spec=sc.SessionControlView)
    panel._current_registry.return_value = registry
    panel._session_id = "823_20261220_120000"
    panel._manifest = None
    return panel


def collect(panel):
    return sc.SessionControlView._collect_pre_session_state(
        panel, "823", TODAY, ask=True, recheck=lambda: True)


def snapshot(panel, pre):
    sc.SessionControlView._write_animal_state(panel, "config", "823", TODAY, pre)
    return json.loads(panel._atomic_write.call_args.args[1])


class DailyIdentityTest(unittest.TestCase):
    def test_saved_rename_preserves_history_supplement_welfare_and_start(self):
        f = RecordsManagerFixture(self, experimenter="RJ", daily_rows=[
            dict(animal_id="812", date=days_ago(1), weight_g="290",
                 baseline_g="350", water_off="18:00"),
            dict(animal_id="812", date=TODAY, weight_g="270", baseline_g="350",
                 bottle_water_ml="1", notes="today")])
        f.add_session("812", TODAY, "100000", 2000)
        rm = f.open()
        iid = next(i for i in rm.r_tree.get_children()
                   if str(rm.r_tree.item(i, "values")[0]) == "812")
        rm.r_tree.selection_set(iid)
        rm._load_selected_roster()
        rm.r_id.set("823")
        rm._roster_rename()
        rm._roster_save()
        rm.d_filter.set("823")
        rm._on_history_filter()
        f.type("supp_water_ml", "0.5")
        f.save()
        self.assertEqual(f.row("812", TODAY)["supp_water_ml"], "0.5")
        self.assertIsNone(f.row("823", TODAY))
        self.assertEqual(rm._day_water("823", TODAY).supplement_ml, 4.5)
        self.assertIn("823 · 270 g · below", labels(rm.d_today))
        welfare = next(labels(w) for w in rm.dash_strip.winfo_children()
                       if "823" in labels(w))
        self.assertIn("below", welfare)
        self.assertIn("4.50", welfare)
        self.assertEqual(rm._water_trend("823", TODAY, TODAY)[0]["total_ml"], 3.5)
        self.assertEqual({r["date"] for r in rm._daily_row_by_iid.values()},
                         {days_ago(1), TODAY})
        self.assertFalse(any(r["date"] == TODAY for r in rm._daily_missing_by_iid.values()))
        self.assertEqual(rm.d_change.cget("text"), "-20.0")
        self.assertEqual(len(dashboard.weight_trend(rm._water_daily, "823", TODAY)), 2)
        panel = start_panel(animals.load_registry(f.animals_path))
        pre = collect(panel)
        panel._ask_pre_session_weight.assert_not_called()
        state = snapshot(panel, pre)
        self.assertEqual((state["animal"], state["source"], state["pre_session_weight_g"],
                          state["baseline_g"], state["measured_water_ml"]),
                         ("823", "daily_table", 270, 350, 1))
        self.assertIsNotNone(state["hours_since_water"])

    def test_weight_prompt_and_new_day_use_old_id_baseline_not_old_weight(self):
        rows = [dict(animal_id="812", date=days_ago(1), weight_g="300",
                     baseline_g="360", water_method="timed_access")]
        registry = animals.AnimalRegistry([dict(id="823", aliases=["812"])])
        panel = start_panel(registry)
        panel._ask_pre_session_weight.return_value = 305
        with mock.patch.object(daily_log, "load_rows", return_value=rows):
            pre = collect(panel)
        panel._ask_pre_session_weight.assert_called_once()
        new = daily_entry.new_record(pre[0], "823", TODAY).row
        self.assertEqual((new["baseline_g"], new["water_method"], new["weight_g"]),
                         ("360", "timed_access", ""))
        state = snapshot(panel, pre)
        self.assertEqual((state["source"], state["pre_session_weight_g"], state["baseline_g"]),
                         ("start_dialog", 305, 360))

    def test_two_names_do_not_choose_a_weight_schedule_or_supplement(self):
        roster = [dict(id="823", aliases=["812"], daily_water_ml=8)]
        f = RecordsManagerFixture(self, roster=roster, daily_rows=[
            dict(animal_id="812", date=TODAY, weight_g="310", supp_water_ml="1"),
            dict(animal_id="823", date=TODAY, weight_g="270", water_regime="ad_lib")])
        rm = f.open()
        self.assertIn("conflict", labels(rm.d_today))
        self.assertIn("conflict", labels(rm.dash_strip.winfo_children()[0]))
        self.assertTrue(rm._daily_problem)
        self.assertIsNone(rm._day_water("823", TODAY).supplement_ml)
        self.assertEqual(rm._water_daily.rows_for("823"), [])
        self.assertEqual(dashboard.missing_days(rm._water_daily, "823", TODAY, TODAY), [])
        panel = start_panel(animals.AnimalRegistry(roster))
        self.assertIs(collect(panel), sc.STALE_START)
        panel._show_refusal.assert_called_once()
        panel._ask_pre_session_weight.assert_not_called()
        panel._atomic_write.assert_not_called()

    def test_dashboard_distinguishes_missing_baseline_and_missing_weight(self):
        f = RecordsManagerFixture(self, daily_rows=[
            dict(animal_id="812", date=TODAY, weight_g="321"),
            dict(animal_id="813", date=TODAY, baseline_g="360")])
        measured, blank = f.open().dash_strip.winfo_children()
        self.assertIn("Weight 321 g · baseline unavailable", labels(measured))
        self.assertIn("not weighed", labels(blank))


class DailyDateTest(unittest.TestCase):
    def test_only_canonical_calendar_dates_reach_lookup_save_span_and_dashboard(self):
        f = RecordsManagerFixture(self, daily_rows=[
            dict(animal_id="812", date=TODAY, weight_g="321")])
        rm = f.open()
        before = Path(f.daily_path).read_bytes()
        self.assertTrue(daily_log.is_iso_date("2024-02-29"))
        for bad in (TODAY.replace("-", ""), dt.date.today().strftime("%G-W%V-%u"),
                    "2026-02-29", "2026-2-1", TODAY + " "):
            with self.subTest(bad=bad):
                row = dict(animal_id="812", date=bad)
                self.assertTrue(daily_log.validate_entry(row))
                self.assertTrue(daily_entry.find_saved([], "812", bad).conflict)
                f.type("date", bad)
                rm._on_date_typed(quiet=True)
                self.assertEqual(rm._daily_key, ("812", TODAY))
                f.type("notes", "do not save")
                f.save()
                rm.dash_from.set(bad)
                self.assertIsNone(rm._dash_window())
                for key in ("start", "end"):
                    spec = dict(animal="812", start=TODAY, end=TODAY, regime="ad_lib")
                    spec[key] = bad
                    self.assertTrue(records_edits.validate_span(spec))
                    rm._apply_span(spec)
                with self.assertRaises(RecordsFileError):
                    daily_log.write_rows([row], f.daily_path)
                self.assertEqual(Path(f.daily_path).read_bytes(), before)

    def test_existing_compact_or_week_key_reserves_day_without_rewriting(self):
        for bad in ("20261220", "2026-W51-7"):
            day = "2026-12-20"
            rows = [dict(animal_id="812", date=bad, supp_water_ml="1")]
            log = daily_log.DailyLog(rows)
            self.assertTrue(daily_entry.find_saved(rows, "812", day).conflict)
            self.assertIsNone(log.for_date("812", day))
            self.assertIsNone(log.latest_for("812"))
            self.assertTrue(daily_water.daily_row_for("812", day, log)[1])
            with self.assertRaises(ValueError):
                records_edits.span_edits(log, dict(animal="812", start=day,
                                                 end=day, regime="ad_lib"))
            with self.assertRaises(RecordsFileError):
                daily_log.upsert_rows(rows, [dict(animal_id="812", date=day)])
            self.assertEqual(rows[0]["date"], bad)
