"""Daily entry: one animal and date per edit, driven through a real window.

The Records Manager is opened over synthetic, temporary records
(``records_manager_fixture``) and used the way an operator does: weigh in the
morning, switch animals, come back later for the supplement, step through
dates, and save while another editor changes the same files. What lands in
``daily_log.csv`` and ``records_changes.csv`` is compared field by field
(docs/design/records-manager-implementation.md, RM-2a).

Run from host/:  python -m unittest tests.test_records_manager_daily_save_load
"""

from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

from tests.records_manager_fixture import (TODAY, RecordsManagerFixture,
                                           days_ago, session_id)
from tmaze.core.records import (daily_log, records_changelog, records_edits,
                                session_annotations)


def _bump_mtime(path: str) -> None:
    """Make another editor's write visible to the mtime check even on a
    coarse-clock filesystem."""
    later = time.time() + 5
    os.utime(path, (later, later))


class ReturnVisitTest(unittest.TestCase):
    """Risk 1: returning to enter a supplement must not blank the morning's
    weight, baseline and note."""

    def test_returning_for_a_supplement_keeps_the_morning_record(self):
        f = RecordsManagerFixture(self)
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "325")
        f.type("baseline_g", "360")
        f.type("notes", "Weighed before room change.")
        f.save()
        f.pick_animal("813")
        f.pick_animal("812")
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "325",
                         "the saved weight is not shown on return")
        f.type("supp_water_ml", "0.5")
        f.save()
        row = f.row("812", TODAY)
        self.assertEqual((row["weight_g"], row["baseline_g"], row["notes"],
                          row["supp_water_ml"]),
                         ("325", "360", "Weighed before room change.", "0.5"))
        second = [e for e in f.change_log() if e.field != "(row)"][-1:]
        self.assertEqual([(e.field, e.old, e.new, e.operator) for e in second],
                         [("supp_water_ml", "", "0.5", "RJ")])

    def test_reopening_the_app_shows_the_saved_values(self):
        f = RecordsManagerFixture(self)
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "325")
        f.save()
        f.reopen()
        f.pick_animal("812")
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "325")


class KeyTransitionTest(unittest.TestCase):
    """Risk 2: changing animal or date must never leave one record's values
    under another record's key."""

    def test_stepping_the_date_loads_that_dates_record(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "320",
             "baseline_g": "360", "notes": "yesterday"},
            {"animal_id": "812", "date": TODAY, "weight_g": "325",
             "baseline_g": "360"}])
        f.open()
        f.pick_animal("812")
        f.rm._bump_date(-1)
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "320")
        f.type("supp_water_ml", "0.4")
        f.save()
        row = f.row("812", days_ago(1))
        self.assertEqual((row["weight_g"], row["notes"], row["supp_water_ml"]),
                         ("320", "yesterday", "0.4"))
        self.assertEqual(f.row("812", TODAY)["supp_water_ml"], "")

    def test_a_loaded_row_does_not_move_to_the_next_date(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(2), "weight_g": "310",
             "baseline_g": "360", "notes": "two days ago"}])
        f.open()
        f.pick_animal("812")
        iid = next(i for i, r in f.rm._daily_row_by_iid.items()
                   if r["date"] == days_ago(2))
        f.rm.d_tree.selection_set(iid)
        f.rm._load_selected_daily()
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "310")
        f.rm._bump_date(1)
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "")
        self.assertEqual(f.rm.d_vars["notes"].get(), "")
        f.type("supp_water_ml", "0.3")
        f.save()
        row = f.row("812", days_ago(1))
        self.assertEqual((row["weight_g"], row["notes"]), ("", ""))


    def test_declining_to_leave_a_draft_keeps_it_and_the_selection(self):
        f = RecordsManagerFixture(self)
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "325")
        f.box.askyesno.return_value = False
        f.pick_animal("813")
        self.assertEqual(f.rm._daily_key, ("812", TODAY))
        self.assertEqual(f.rm.d_vars["animal_id"].get(), "812")
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "325")
        self.assertIsNone(f.row("813", TODAY), "navigation never writes")


class ConcurrentEditorTest(unittest.TestCase):
    """Risk 3: declining a reload must not let this window's next save
    overwrite another editor's change."""

    def _open_on_row(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "325",
             "baseline_g": "360"}])
        f.open()
        f.pick_animal("812")
        iid = next(i for i, r in f.rm._daily_row_by_iid.items()
                   if r["animal_id"] == "812" and r["date"] == TODAY)
        f.rm.d_tree.selection_set(iid)
        f.rm._load_selected_daily()
        return f

    def _other_editor(self, f, **cells):
        rows = f.daily()
        for r in rows:
            if r["animal_id"] == "812" and r["date"] == TODAY:
                r.update(cells)
        daily_log.write_rows(rows, f.daily_path)
        _bump_mtime(f.daily_path)

    def test_declined_reload_keeps_the_other_editors_note(self):
        f = self._open_on_row()
        self._other_editor(f, notes="other editor")
        f.box.askyesno.return_value = False
        f.rm._poll_files_changed()
        f.box.askyesno.return_value = True
        f.type("supp_water_ml", "0.5")
        f.save()
        row = f.row("812", TODAY)
        self.assertEqual((row["notes"], row["supp_water_ml"], row["weight_g"]),
                         ("other editor", "0.5", "325"))

    def test_the_same_field_changed_by_both_is_refused(self):
        f = self._open_on_row()
        self._other_editor(f, supp_water_ml="0.3")
        f.box.askyesno.return_value = False
        f.rm._poll_files_changed()
        f.box.askyesno.return_value = True
        f.type("supp_water_ml", "0.5")
        f.save()
        self.assertEqual(f.row("812", TODAY)["supp_water_ml"], "0.3")
        self.assertEqual(f.rm.d_vars["supp_water_ml"].get(), "0.5",
                         "the refused draft must stay in the form")

    def test_declined_reload_does_not_let_a_roster_save_drop_an_animal(self):
        f = RecordsManagerFixture(self)
        f.open()
        with open(f.animals_path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["animals"].append({"id": "814", "aliases": []})
        with open(f.animals_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        _bump_mtime(f.animals_path)
        f.box.askyesno.return_value = False
        f.rm._poll_files_changed()
        f.rm.roster = [dict(r, cohort="Pilot C") if r["id"] == "813" else r
                       for r in f.rm.roster]
        f.rm._roster_save()
        with open(f.animals_path, encoding="utf-8") as fh:
            ids = [a["id"] for a in json.load(fh)["animals"]]
        self.assertIn("814", ids)


class SaveGuardsTest(unittest.TestCase):
    """The review prompt, ownership, an unreadable file and alias keys."""

    def test_declining_the_review_keeps_the_saved_value(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "325"}])
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "330")
        f.box.askyesno.return_value = False
        f.save()
        self.assertIn("325 \u2192 330", f.box.askyesno.call_args[0][1])
        self.assertEqual(f.row("812", TODAY)["weight_g"], "325")
        self.assertEqual(f.change_log(), [])
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "330")

    def test_a_rat_reassigned_meanwhile_is_not_saved(self):
        f = RecordsManagerFixture(self, experimenter="RJ")
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "325")
        with open(f.animals_path, encoding="utf-8") as fh:
            data = json.load(fh)
        for a in data["animals"]:
            if a["id"] == "812":
                a["experimenter"] = "GY"
        with open(f.animals_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        _bump_mtime(f.animals_path)
        f.save()
        self.assertIsNone(f.row("812", TODAY))
        self.assertEqual(f.box.showwarning.call_args[0][0],
                         "Not this experimenter's rat")

    def test_another_experimenters_rat_is_not_listed(self):
        roster = [{"id": "812", "aliases": [], "experimenter": "RJ"},
                  {"id": "813", "aliases": [], "experimenter": "GY"}]
        f = RecordsManagerFixture(self, roster=roster, experimenter="RJ")
        f.open()
        self.assertEqual(list(f.rm.animal_ids), ["812"])

    def test_an_unreadable_daily_log_cannot_be_saved_over(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": TODAY, "weight_g": "325"}])
        f.open()
        with open(f.daily_path, "wb") as fh:
            fh.write(b"\xff\xfe not a csv \x00\x81")
        f.pick_animal("813")
        self.assertEqual(str(f.rm.d_save_btn.cget("state")), "disabled")
        f.type("weight_g", "330")
        f.save()
        with open(f.daily_path, "rb") as fh:
            self.assertTrue(fh.read().startswith(b"\xff\xfe not a csv"))

    def test_a_row_saved_under_an_alias_is_updated_in_place(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "Rat 812", "date": TODAY, "weight_g": "325"}])
        f.open()
        f.pick_animal("812")
        self.assertEqual(f.rm.d_vars["weight_g"].get(), "325")
        f.type("supp_water_ml", "0.5")
        f.save()
        rows = [r for r in f.daily() if r["date"] == TODAY]
        self.assertEqual([(r["animal_id"], r["weight_g"], r["supp_water_ml"])
                          for r in rows], [("Rat 812", "325", "0.5")])

    def test_a_new_record_saved_meanwhile_under_an_alias_is_not_duplicated(self):
        f = RecordsManagerFixture(self)
        f.open()
        f.pick_animal("812")
        f.write_daily([{"animal_id": "Rat 812", "date": TODAY,
                        "weight_g": "325"}])
        _bump_mtime(f.daily_path)
        f.box.askyesno.return_value = False
        f.rm._poll_files_changed()
        f.box.askyesno.return_value = True
        f.type("supp_water_ml", "0.5")
        f.save()
        rows = [r for r in f.daily() if r["date"] == TODAY]
        self.assertEqual([(r["animal_id"], r["weight_g"], r["supp_water_ml"])
                          for r in rows], [("Rat 812", "325", "0.5")])


class OtherWritePathsTest(unittest.TestCase):
    """The change log, the date-range edit and session review notes under the
    same rules (docs/decisions/0337)."""

    def test_a_change_log_failure_is_reported_as_saved_not_logged(self):
        f = RecordsManagerFixture(self)
        f.open()
        f.pick_animal("812")
        f.type("weight_g", "325")
        with mock.patch.object(records_changelog, "append",
                               side_effect=OSError("disk full")):
            f.save()
        self.assertEqual(f.row("812", TODAY)["weight_g"], "325")
        self.assertIn("Saved, but change log not written",
                      f.rm._daily_message.get())
        self.assertEqual(f.box.showwarning.call_args[0][0],
                         "Saved, but change log not written")
        self.assertFalse(f.rm._daily_dirty, "a saved record is not a draft")

    def _span(self, f, **extra):
        spec = {"animal": "812", "start": days_ago(2), "end": days_ago(1),
                "regime": "ad_lib", "method": records_edits.SPAN_LEAVE,
                "start_t": "", "end_t": ""}
        spec.update(extra)
        f.rm._apply_span(spec)

    def test_a_date_range_keeps_every_other_field(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "320",
             "notes": "keep me"}])
        f.open()
        self._span(f)
        row = f.row("812", days_ago(1))
        self.assertEqual((row["weight_g"], row["notes"], row["water_regime"]),
                         ("320", "keep me", "ad_lib"))
        self.assertEqual(f.row("812", days_ago(2))["water_regime"], "ad_lib")
        self.assertTrue(all(e.operator == "RJ" for e in f.change_log()))

    def test_declining_the_date_range_review_writes_nothing(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "320",
             "water_method": "measured_bottle"}])
        f.open()
        before = f.daily()
        f.box.askyesno.return_value = False
        self._span(f, regime=records_edits.SPAN_LEAVE, method="task_earned")
        self.assertIn("Measured tube \u2192 Task earned",
                      f.box.askyesno.call_args[0][1])
        self.assertEqual(f.daily(), before)
        self.assertEqual(f.change_log(), [])

    def test_a_date_range_updates_a_day_saved_under_an_alias(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "Rat 812", "date": days_ago(1), "weight_g": "320",
             "water_regime": "ad_lib"}])
        f.open()
        self._span(f, regime="restriction")
        self.assertIn("Ad lib \u2192 Restricted", f.box.askyesno.call_args[0][1])
        rows = [r for r in f.daily() if r["date"] == days_ago(1)]
        self.assertEqual([(r["animal_id"], r["weight_g"], r["water_regime"])
                          for r in rows], [("Rat 812", "320", "")])

    def test_a_date_range_over_another_editors_change_is_refused(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "320"}])
        f.open()
        rows = f.daily()
        rows[0]["water_regime"] = "ad_lib"
        rows[0]["water_on"] = "16:00"
        daily_log.write_rows(rows, f.daily_path)
        _bump_mtime(f.daily_path)
        self._span(f, start_t="17:00", end=days_ago(1), start=days_ago(1))
        self.assertEqual(f.row("812", days_ago(1))["water_on"], "16:00")
        self.assertIn("Another editor changed",
                      f.box.showerror.call_args[0][1])

    def test_a_date_range_over_an_unrelated_change_is_applied(self):
        f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": days_ago(1), "weight_g": "320"}])
        f.open()
        rows = f.daily()
        rows[0]["notes"] = "other editor"
        daily_log.write_rows(rows, f.daily_path)
        _bump_mtime(f.daily_path)
        self._span(f)
        row = f.row("812", days_ago(1))
        self.assertEqual((row["notes"], row["water_regime"]),
                         ("other editor", "ad_lib"))

    def _annotations(self, f, sid, notes):
        session_annotations.write_rows(
            [{"session_id": sid, "animal": "812", "date": TODAY,
              "procedures": "", "notes": notes}], f.rm.annot_path)

    def test_review_notes_changed_by_another_editor_are_refused(self):
        f = RecordsManagerFixture(self)
        f.open()
        sid = session_id("812", TODAY, "090000")
        self._annotations(f, sid, "first")
        f.rm._on_reload()
        f.rm.current_session_id = sid
        f.rm._load_annotation(sid)
        self._annotations(f, sid, "other editor")
        _bump_mtime(f.rm.annot_path)
        f.rm.a_notes.delete("1.0", "end")
        f.rm.a_notes.insert("1.0", "mine")
        f.rm._save_annotation()
        saved = session_annotations.load_rows(f.rm.annot_path)
        self.assertEqual(saved[0]["notes"], "other editor")
        self.assertIn("mine", f.rm.a_notes.get("1.0", "end"),
                      "the refused text must stay in the editor")
        self.assertEqual(f.box.showerror.call_args[0][0], "Not saved")
        self.assertFalse(any("Apply this edit" in str(c)
                             for c in f.box.askyesno.call_args_list),
                         "a conflict is not offered as a retry")

    def test_a_roster_save_keeps_unsaved_review_notes(self):
        f = RecordsManagerFixture(self)
        f.add_session("812", TODAY, "090000", 4000.0)
        f.build_registry()
        f.open()
        f.rm._on_reload()
        sid = session_id("812", TODAY, "090000")
        self.assertEqual(f.rm.current_session_id, sid)
        f.rm.a_notes.insert("1.0", "unsaved note")
        f.rm.roster = [dict(r, cohort="Pilot C") if r["id"] == "813" else r
                       for r in f.rm.roster]
        f.rm._roster_save()
        self.assertEqual(f.rm.current_session_id, sid)
        self.assertIn("unsaved note", f.rm.a_notes.get("1.0", "end"))

    def test_a_filter_hiding_unsaved_notes_asks_first(self):
        f = RecordsManagerFixture(self)
        f.add_session("812", TODAY, "090000", 4000.0)
        f.build_registry()
        f.open()
        f.rm._on_reload()
        sid = session_id("812", TODAY, "090000")
        f.rm.a_notes.insert("1.0", "unsaved note")
        f.box.askyesno.return_value = False
        f.rm.s_filter.set("813")
        f.rm._on_sessions_filter()
        self.assertEqual(f.rm.s_filter.get(), "All")
        self.assertEqual(f.rm.current_session_id, sid)
        self.assertIn("unsaved note", f.rm.a_notes.get("1.0", "end"))


class HistoryWaterTest(unittest.TestCase):
    """Risk 4: a history row and the selected day's account must not read
    sessions from sources of different freshness."""

    def test_history_total_matches_the_day_account_before_the_list_is_updated(self):
        f = RecordsManagerFixture(self)
        f.add_session("812", TODAY, "090000", 4000.0, 200.0)
        f.add_session("812", TODAY, "130000", 2100.0)
        f.open()
        f.rm.d_filter.set("812")
        f.rm._on_history_filter()
        iid = next(i for i, r in f.rm._daily_missing_by_iid.items()
                   if r["date"] == TODAY)
        cell = f.rm.d_tree.set(iid, "total_ml")
        self.assertIn("6.30", cell)


if __name__ == "__main__":
    unittest.main()
