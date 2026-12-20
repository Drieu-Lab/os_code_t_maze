"""Records Manager editor boundaries (ADR-0340). Real Tk, synthetic files."""

import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from tests.records_manager_fixture import RecordsManagerFixture, TODAY, days_ago
from tmaze.core.records import RecordsFileError, animals, daily_entry
from tmaze.core.records.write_guard import records_write
from tmaze.ui import records_manager as RM


def select(rm, aid):
    iid = next(i for i in rm.r_tree.get_children()
               if str(rm.r_tree.item(i, "values")[0]) == aid)
    rm.r_tree.selection_set(iid)
    rm._load_selected_roster()


class DailyRegistryTest(unittest.TestCase):
    def test_owner_and_alias_changes_matter_even_without_a_profile(self):
        animal = {"id": "812", "aliases": ["Blue"], "experimenter": "RJ"}
        for edit in (dict(experimenter="GY"), dict(aliases=[]), dict(id="823")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                daily_entry.registry_for_edit("812", [animal], [dict(animal, **edit)], "")
        registry = daily_entry.registry_for_edit(
            "812", [animal], [dict(animal, cohort="C"), {"id": "813"}], "rj")
        self.assertEqual(registry.normalize("Blue"), "812")


class RosterEditorTest(unittest.TestCase):
    def test_reload_rebinds_selected_animal_before_an_unrelated_edit(self):
        f = RecordsManagerFixture(self)
        rm = f.open()
        select(rm, "812")
        f.write_roster([{"id": "812", "experimenter": "GY", "daily_water_ml": 9}])
        rm._on_reload()
        rm.r_cohort.set("Pilot C")
        rm._roster_add()
        rm._roster_save()
        animal, = animals.load_records(f.animals_path)
        self.assertEqual((animal["experimenter"], animal["daily_water_ml"],
                          animal["cohort"]), ("GY", 9, "Pilot C"))
        f.write_roster([{"id": "813"}])
        rm._on_reload()
        self.assertEqual(rm.r_id.get(), "")
        self.assertFalse(rm._has_unsaved())

    def test_unapplied_form_survives_declined_navigation_new_and_reload(self):
        f = RecordsManagerFixture(self)
        rm = f.open()
        select(rm, "812")
        rm.r_cohort.set("draft")
        f.box.askyesno.return_value = False
        select(rm, "813")
        rm._roster_new()
        rm._on_reload()
        f.root.update()
        self.assertEqual((rm.r_id.get(), rm.r_cohort.get()), ("812", "draft"))
        self.assertIn("812", rm._unsaved_summary())
        self.assertTrue(rm._has_unsaved())
        f.box.askyesno.return_value = True
        rm._on_reload()
        self.assertEqual(rm.r_cohort.get(), "Pilot B")
        self.assertFalse(rm._has_unsaved())

    def test_rename_then_apply_without_reselection_keeps_alias(self):
        f = RecordsManagerFixture(self)
        rm = f.open()
        select(rm, "813")
        rm.r_id.set("823")
        rm._roster_rename()
        self.assertFalse(rm._roster_form_unapplied())
        rm.r_cohort.set("Pilot C")
        rm._roster_add()
        rm._roster_save()
        self.assertEqual(animals.load_registry(f.animals_path).normalize("813"), "823")

    def test_profile_defaults_are_editable_and_not_unapplied_changes(self):
        f = RecordsManagerFixture(self, experimenter="gy", operator="RJ")
        rm = f.open()
        self.assertEqual((rm.operator_var.get(), rm.r_experimenter.get()), ("GY", "GY"))
        self.assertFalse(rm._has_unsaved())
        rm.operator_var.set("RJ")
        select(rm, "812")
        self.assertEqual(rm.r_experimenter.get(), "RJ")
        rm._roster_new()
        self.assertEqual(rm.r_experimenter.get(), "GY")
        self.assertFalse(rm._has_unsaved())
        rm.r_experimenter.set("RJ")
        self.assertTrue(rm._has_unsaved())  # even before entering an ID
        rm.r_id.set("823")
        rm._roster_add()
        rm._roster_save()
        self.assertEqual(animals.load_registry(f.animals_path).experimenter("823"), "RJ")
        self.assertEqual({e.operator for e in f.change_log()}, {"RJ"})

    def test_unknown_profile_never_borrows_last_editors_initials(self):
        rm = RecordsManagerFixture(self, experimenter="XX", operator="RJ").open()
        self.assertEqual((rm.operator_var.get(), rm.r_experimenter.get()), ("", ""))

    def test_reassigning_animal_cannot_silently_hide_draft_notes(self):
        f = RecordsManagerFixture(self, experimenter="RJ")
        sid = f.add_session("812", TODAY, "090000", 4000)
        f.build_registry()
        rm = f.open()
        rm.a_notes.insert("1.0", "review draft")
        select(rm, "812")
        rm.r_experimenter.set("GY")
        rm._roster_add()
        f.box.askyesno.return_value = False
        rm._roster_save()
        self.assertEqual(rm.current_session_id, sid)
        self.assertEqual(rm.a_notes.get("1.0", "end-1c"), "review draft")
        self.assertEqual(animals.load_registry(f.animals_path).experimenter("812"), "RJ")
        self.assertIn("812", rm._roster_pending())

    def test_success_and_failure_never_reload_over_intervening_drafts(self):
        f = RecordsManagerFixture(self)
        rm = f.open()
        for ok in (True, False):
            with self.subTest(ok=ok), mock.patch.object(rm, "_show_result_dialog"):
                rm._on_reload()
                rm._busy = True
                rm.r_id.set("823")
                rm._roster_add()
                rm.r_cohort.set("next edit")
                f.type("notes", "daily draft")
                outcome = RM._ChainOutcome(steps=[RM._StepResult("test", ok, "")])
                rm._async_done(outcome)
                self.assertFalse(rm._busy)
                self.assertEqual(rm._roster_pending(), ["823"])
                self.assertEqual(rm.r_cohort.get(), "next edit")
                self.assertEqual(rm.d_vars["notes"].get(), "daily draft")
                self.assertTrue(rm._daily_dirty)


class DailyIdentityTest(unittest.TestCase):
    def setUp(self):
        self.f = RecordsManagerFixture(self, experimenter="RJ", roster=[
            {"id": "812", "aliases": ["Blue"], "experimenter": "RJ"},
            {"id": "813", "experimenter": "GY"}], daily_rows=[
                {"animal_id": "Blue", "date": TODAY, "weight_g": "300",
                 "water_regime": "ad_lib"}])
        self.rm = self.f.open()
        self.f.type("weight_g", "310")

    def move_alias(self):
        self.f.write_roster([{"id": "812", "experimenter": "RJ"},
                             {"id": "813", "aliases": ["Blue"], "experimenter": "GY"}])

    def span(self):
        self.rm._apply_span(dict(animal="812", start=TODAY, end=TODAY,
                                 regime="restriction", method=RM._SPAN_LEAVE))

    def assert_refused(self):
        row, = self.f.daily()
        self.assertEqual((row["animal_id"], row["weight_g"], row["water_regime"]),
                         ("Blue", "300", "ad_lib"))
        self.assertEqual(self.f.change_log(), [])
        self.assertTrue(self.rm._daily_dirty)

    def test_declined_reload_after_alias_move_blocks_single_and_span(self):
        self.move_alias()
        self.f.box.askyesno.return_value = False
        self.rm._poll_files_changed()
        self.f.box.askyesno.return_value = True
        self.f.save()
        self.span()
        self.assert_refused()

    def test_draft_keeps_original_identity_after_same_window_roster_save(self):
        select(self.rm, "812")
        self.rm.r_aliases.set("")
        self.rm._roster_add()
        select(self.rm, "813")
        self.rm.r_aliases.set("Blue")
        self.rm._roster_add()
        self.rm._roster_save()
        logged = self.f.change_log()
        self.assertEqual(animals.load_registry(self.f.animals_path).normalize("Blue"), "813")
        self.f.save()
        self.assertEqual(self.f.change_log(), logged)
        self.assertEqual(self.f.row("Blue", TODAY)["weight_g"], "300")
        self.assertIsNone(self.f.row("812", TODAY))
        self.assertTrue(self.rm._daily_dirty)

    def test_reassigned_during_single_confirmation(self):
        def confirm(*args, **kwargs):
            self.f.write_roster([{"id": "812", "aliases": ["Blue"], "experimenter": "GY"}])
            return True
        self.f.box.askyesno.side_effect = confirm
        self.f.save()
        self.f.box.askyesno.assert_called_once()
        self.assert_refused()

    def test_moved_during_span_confirmation(self):
        self.f.box.askyesno.side_effect = lambda *a, **kw: self.move_alias() or True
        self.span()
        self.f.box.askyesno.assert_called_once()
        self.assert_refused()

    def test_moved_during_span_retry(self):
        path = self.f.daily_path
        stamp = os.stat(path).st_mtime_ns + 2_000_000_000
        os.utime(path, ns=(stamp, stamp))

        def confirm(title, *args, **kwargs):
            if title == "File changed on disk":
                self.move_alias()
            return True
        self.f.box.askyesno.side_effect = confirm
        self.span()
        self.assertEqual(self.f.box.askyesno.call_count, 2)
        self.assert_refused()

    def test_ambiguous_saved_roster_is_not_authority_for_either_write(self):
        self.f.write_roster([{"id": aid, "aliases": ["Blue"], "experimenter": "RJ"}
                             for aid in ("812", "813")])
        self.f.save()
        self.span()
        self.assert_refused()

    def test_another_writer_can_enter_during_review_but_not_check_or_write(self):
        def can_enter():
            try:
                with records_write(self.f.animals_path):
                    return True
            except RecordsFileError:
                return False

        def observe(fn):
            def wrapper(*args, **kwargs):
                observations.append((fn.__name__, pool.submit(can_enter).result()))
                return fn(*args, **kwargs)
            return wrapper

        def review(*args, **kwargs):
            return True

        with ThreadPoolExecutor(max_workers=1) as pool:
            self.f.box.askyesno.side_effect = observe(review)
            with mock.patch.object(daily_entry, "registry_for_edit",
                                   observe(daily_entry.registry_for_edit)), \
                    mock.patch.object(RM.daily_log, "write_rows", observe(RM.daily_log.write_rows)):
                for save in (self.f.save, self.span):
                    observations = []
                    save()
                    self.assertEqual(observations, [
                        ("review", True), ("registry_for_edit", False), ("write_rows", False)])

    def test_busy_folder_reports_failure_and_keeps_draft_and_log(self):
        import threading
        ready, release = threading.Event(), threading.Event()

        def busy():
            with records_write(self.f.animals_path):
                ready.set()
                release.wait(10)

        with ThreadPoolExecutor(max_workers=1) as pool:
            writer = pool.submit(busy)
            try:
                self.assertTrue(ready.wait(5))
                self.f.save()
                self.span()
            finally:
                release.set()
            writer.result()
        self.assertEqual(self.f.box.showerror.call_count, 2)
        self.assert_refused()


class ReportingRefreshTest(unittest.TestCase):
    def test_midnight_updates_today_controls_without_moving_the_draft(self):
        f = RecordsManagerFixture(self)
        with mock.patch("tmaze.ui.records_daily_tab._today", return_value=days_ago(1)), \
                mock.patch.object(RM, "_today_iso", return_value=days_ago(1)):
            rm = f.open()
            f.type("notes", "overnight")
        rm._poll_files_changed()
        self.assertIn("Past date", rm.d_state.cget("text"))
        self.assertFalse(rm.d_back_today.instate(["disabled"]))
        self.assertEqual(rm._daily_key, ("812", days_ago(1)))
        self.assertEqual(rm.d_vars["notes"].get(), "overnight")
        self.assertTrue(rm._daily_dirty)

    def set_up_history(self):
        self.day = days_ago(2)
        self.f = RecordsManagerFixture(self, daily_rows=[
            {"animal_id": "812", "date": self.day, "supp_water_ml": "0.5"}])
        self.sid = self.f.add_session("812", self.day, "090000", 3000)
        self.f.build_registry()
        self.rm = self.f.open()

    def assert_history(self, ml, partial):
        account, withheld = self.rm._history_water("812", self.day)
        self.assertFalse(withheld)
        self.assertEqual((account.total_ml, account.partial), (ml, partial))
        point, = self.rm._water_trend("812", self.day, self.day)
        self.assertEqual((point["total_ml"], point["partial"]), (ml, partial))
        self.rm._request_daily_key("812", self.day)
        self.assertIn(f"Total water (mL) | {ml:.2f}" + (" · partial" if partial else ""),
                      self.f.aside_text())

    def test_missing_archive_alongside_readable_root_is_partial(self):
        self.set_up_history()
        with mock.patch.object(RM, "phase3_recordings_roots", return_value=[
                Path(self.f.rec_root), Path(self.f.tmp.name, "missing")]):
            self.rm._reread_water()
            self.assert_history(3.5, True)

    def test_excluded_session_still_in_registry_is_not_credited(self):
        self.set_up_history()
        RM.session_ignore.load_ignored_checked.return_value = ({self.sid}, "")
        self.rm._reread_water()
        self.assert_history(0.5, False)

    def test_unreadable_exclusion_list_leaves_history_partial(self):
        self.set_up_history()
        RM.session_ignore.load_ignored_checked.return_value = (set(), "broken")
        self.rm._reread_water()
        self.assert_history(3.5, True)

    def test_unreadable_daily_table_does_not_credit_cached_supplement(self):
        self.set_up_history()
        Path(self.f.daily_path).write_bytes(b"\xff\xfe broken")
        self.rm._reread_water()
        self.assert_history(3.0, True)
