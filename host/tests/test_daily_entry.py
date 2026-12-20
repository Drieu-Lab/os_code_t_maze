"""The decisions behind the Daily form (docs/decisions/0337), without a display.

Run from host/:  python -m unittest tests.test_daily_entry
"""

from __future__ import annotations

import unittest

from tmaze.core.records import animals, daily_entry as de, daily_log, dashboard


def row(**cells):
    out = {f: "" for f in daily_log.FIELDS}
    out.update(cells)
    return out


class FindSavedTest(unittest.TestCase):
    def setUp(self):
        self.reg = animals.AnimalRegistry(
            [{"id": "812", "aliases": ["Rat 812"]}, {"id": "813"}])

    def test_finds_the_row_for_the_animal_and_date(self):
        rows = [row(animal_id="812", date="2026-12-21", weight_g="325"),
                row(animal_id="813", date="2026-12-21", weight_g="300")]
        found = de.find_saved(rows, "812", "2026-12-21", self.reg.normalize)
        self.assertEqual(found.row["weight_g"], "325")
        self.assertEqual(found.conflict, "")

    def test_no_row_is_none(self):
        found = de.find_saved([row(animal_id="812", date="2026-12-20")],
                              "812", "2026-12-21", self.reg.normalize)
        self.assertIsNone(found.row)
        self.assertEqual(found.conflict, "")

    def test_a_row_stored_under_an_alias_keeps_its_stored_key(self):
        rows = [row(animal_id="Rat 812", date="2026-12-21", weight_g="325")]
        found = de.find_saved(rows, "812", "2026-12-21", self.reg.normalize)
        self.assertEqual(found.row["animal_id"], "Rat 812")

    def test_rows_under_two_names_are_a_conflict(self):
        rows = [row(animal_id="Rat 812", date="2026-12-21", weight_g="325"),
                row(animal_id="812", date="2026-12-21", weight_g="326")]
        found = de.find_saved(rows, "812", "2026-12-21", self.reg.normalize)
        self.assertIsNone(found.row)
        self.assertIn("Rat 812", found.conflict)
        self.assertIn("812", found.conflict)


class NewRecordTest(unittest.TestCase):
    def test_prefills_baseline_and_method_but_not_the_day_or_regime(self):
        log = daily_log.DailyLog([
            row(animal_id="812", date="2026-12-18", baseline_g="360",
                water_method="measured_bottle", water_regime="ad_lib",
                weight_g="320", notes="old"),
            row(animal_id="812", date="2026-12-19", weight_g="321")])
        rec = de.new_record(log, "812", "2026-12-21")
        self.assertEqual(rec.row["baseline_g"], "360")
        self.assertEqual(rec.row["water_method"], "measured_bottle")
        self.assertEqual(rec.row["water_regime"], "")
        self.assertEqual((rec.row["weight_g"], rec.row["notes"]), ("", ""))
        self.assertEqual(len(rec.prefills), 2)
        self.assertIn("2026-12-18", rec.prefills[0])

    def test_nothing_to_prefill_for_a_first_record(self):
        rec = de.new_record(daily_log.DailyLog([]), "812", "2026-12-21")
        self.assertEqual(rec.row["baseline_g"], "")
        self.assertEqual(rec.prefills, [])

    def test_a_later_baseline_is_not_used_for_an_earlier_date(self):
        log = daily_log.DailyLog([
            row(animal_id="812", date="2026-12-10", baseline_g="350"),
            row(animal_id="812", date="2026-12-20", baseline_g="360")])
        self.assertEqual(
            de.new_record(log, "812", "2026-12-15").row["baseline_g"], "350")


class ChangesTest(unittest.TestCase):
    def test_restriction_and_blank_regime_are_the_same_value(self):
        loaded = row(water_regime="")
        form = row(water_regime="restriction")
        self.assertEqual(de.form_changes(loaded, form), [])

    def test_changes_list_old_and_new(self):
        loaded = row(weight_g="325", notes="a")
        form = row(weight_g="326", notes="a", supp_water_ml="0.5")
        self.assertEqual(
            de.form_changes(loaded, form),
            [de.FieldChange("weight_g", "325", "326"),
             de.FieldChange("supp_water_ml", "", "0.5")])

    def test_only_overwrites_and_clears_need_review(self):
        changes = [de.FieldChange("weight_g", "325", "326"),
                   de.FieldChange("notes", "a", ""),
                   de.FieldChange("supp_water_ml", "", "0.5")]
        self.assertEqual([c.field for c in de.replaced_or_cleared(changes)],
                         ["weight_g", "notes"])


class MergeTest(unittest.TestCase):
    LOADED = row(animal_id="812", date="2026-12-21", weight_g="325",
                 baseline_g="360", notes="")

    def test_unchanged_fields_take_the_current_file_values(self):
        current = dict(self.LOADED, notes="other editor")
        form = dict(self.LOADED, supp_water_ml="0.5")
        out = de.merge_onto_current(self.LOADED, True, form, current)
        self.assertTrue(out.ok)
        self.assertEqual((out.row["notes"], out.row["supp_water_ml"],
                          out.row["weight_g"]), ("other editor", "0.5", "325"))
        self.assertEqual(out.row["pct_baseline"], "0.9028")

    def test_the_same_field_changed_differently_is_refused(self):
        current = dict(self.LOADED, supp_water_ml="0.3")
        form = dict(self.LOADED, supp_water_ml="0.5")
        out = de.merge_onto_current(self.LOADED, True, form, current)
        self.assertFalse(out.ok)
        self.assertEqual(out.conflicts, [
            de.FieldConflict("supp_water_ml", "", "0.3", "0.5")])

    def test_the_same_value_from_both_editors_is_not_a_conflict(self):
        current = dict(self.LOADED, supp_water_ml="0.5")
        form = dict(self.LOADED, supp_water_ml="0.5")
        self.assertTrue(
            de.merge_onto_current(self.LOADED, True, form, current).ok)

    def test_a_removed_record_is_refused(self):
        form = dict(self.LOADED, supp_water_ml="0.5")
        out = de.merge_onto_current(self.LOADED, True, form, None)
        self.assertFalse(out.ok)
        self.assertIn("no longer", out.problem)

    def test_a_new_record_writes_its_prefills(self):
        loaded = row(animal_id="812", date="2026-12-21", baseline_g="360")
        form = dict(loaded, weight_g="325")
        out = de.merge_onto_current(loaded, False, form, None)
        self.assertEqual((out.row["baseline_g"], out.row["weight_g"]),
                         ("360", "325"))

    def test_a_new_record_created_meanwhile_keeps_its_values(self):
        loaded = row(animal_id="812", date="2026-12-21", baseline_g="360")
        form = dict(loaded, supp_water_ml="0.5")
        current = dict(loaded, weight_g="325", notes="other editor")
        out = de.merge_onto_current(loaded, False, form, current)
        self.assertEqual((out.row["weight_g"], out.row["notes"],
                          out.row["supp_water_ml"]),
                         ("325", "other editor", "0.5"))

    def test_a_record_created_meanwhile_still_gets_the_prefills(self):
        loaded = row(animal_id="812", date="2026-12-21", baseline_g="350",
                     water_method="task_earned")
        form = dict(loaded, weight_g="300")
        current = row(animal_id="812", date="2026-12-21", water_regime="ad_lib")
        out = de.merge_onto_current(loaded, False, form, current)
        self.assertEqual((out.row["baseline_g"], out.row["water_method"],
                          out.row["weight_g"], out.row["water_regime"]),
                         ("350", "task_earned", "300", "ad_lib"))
        self.assertEqual(out.row["pct_baseline"], "0.8571")

    def test_a_different_prefill_saved_meanwhile_is_a_conflict(self):
        loaded = row(animal_id="812", date="2026-12-21", baseline_g="350")
        form = dict(loaded, weight_g="300")
        current = row(animal_id="812", date="2026-12-21", baseline_g="360")
        out = de.merge_onto_current(loaded, False, form, current)
        self.assertFalse(out.ok)
        self.assertEqual([c.field for c in out.conflicts], ["baseline_g"])

    def test_a_new_record_found_under_an_alias_keeps_that_key(self):
        loaded = row(animal_id="812", date="2026-12-21")
        form = dict(loaded, supp_water_ml="0.5")
        current = row(animal_id="Rat 812", date="2026-12-21", weight_g="325")
        out = de.merge_onto_current(loaded, False, form, current)
        self.assertEqual((out.row["animal_id"], out.row["weight_g"]),
                         ("Rat 812", "325"))

    def test_a_cleared_prefill_is_saved_blank(self):
        loaded = row(animal_id="812", date="2026-12-21", baseline_g="350",
                     water_method="task_earned")
        form = dict(loaded, baseline_g="", water_method="", weight_g="300")
        out = de.merge_onto_current(loaded, False, form, None)
        self.assertEqual((out.row["baseline_g"], out.row["water_method"],
                          out.row["weight_g"]), ("", "", "300"))

    def test_clearing_an_unusual_method_is_a_change(self):
        current = dict(self.LOADED, water_method="hand syringe")
        form = dict(current, water_method="")
        self.assertEqual([c.field for c in de.form_changes(current, form)],
                         ["water_method"])
        out = de.merge_onto_current(current, True, form, dict(current))
        self.assertEqual(out.row["water_method"], "")

    def test_an_untouched_unusual_method_is_left_as_stored(self):
        current = dict(self.LOADED, water_method="hand syringe")
        form = dict(current, supp_water_ml="0.5")
        out = de.merge_onto_current(current, True, form, dict(current))
        self.assertEqual(out.row["water_method"], "hand syringe")

    def test_the_stored_key_is_kept(self):
        loaded = dict(self.LOADED, animal_id="Rat 812")
        form = dict(loaded, animal_id="812", supp_water_ml="0.5")
        out = de.merge_onto_current(loaded, True, form, dict(loaded))
        self.assertEqual(out.row["animal_id"], "Rat 812")

    def test_regime_and_method_are_stored_in_canonical_form(self):
        loaded = row(animal_id="812", date="2026-12-21")
        form = dict(loaded, water_regime="restriction",
                    water_method="measured bottle")
        out = de.merge_onto_current(loaded, False, form, None)
        self.assertEqual((out.row["water_regime"], out.row["water_method"]),
                         ("", "measured_bottle"))


class WeighingTest(unittest.TestCase):
    def test_previous_weighing_skips_unweighed_days(self):
        log = daily_log.DailyLog([
            row(animal_id="812", date="2026-12-18", weight_g="320"),
            row(animal_id="812", date="2026-12-19", weight_g="",
                water_regime="ad_lib"),
            row(animal_id="812", date="2026-12-20", weight_g="")])
        w = de.weighing(log, "812", "2026-12-21", "325", "360")
        self.assertEqual((w.previous_date, w.previous_g, w.change_g),
                         ("2026-12-18", 320.0, 5.0))
        self.assertEqual(w.change_text(), "+5.0")
        self.assertIn("2026-12-18", w.previous_text())

    def test_no_comparison_without_an_earlier_weighing(self):
        w = de.weighing(daily_log.DailyLog([]), "812", "2026-12-21", "325",
                        "360")
        self.assertIsNone(w.change_g)
        self.assertEqual(w.previous_text(), "No earlier weighing recorded.")

    def test_below_threshold_uses_the_dashboard_rule(self):
        limit = dashboard.BELOW_THRESHOLD * 360
        under = de.weighing(daily_log.DailyLog([]), "812", "2026-12-21",
                            f"{limit - 1:.0f}", "360")
        over = de.weighing(daily_log.DailyLog([]), "812", "2026-12-21",
                           f"{limit + 1:.0f}", "360")
        self.assertTrue(under.below)
        self.assertIn("below", under.pct_text())
        self.assertFalse(over.below)

    def test_weight_delta_is_unchanged(self):
        log = daily_log.DailyLog([
            row(animal_id="812", date="2026-12-18", weight_g="320"),
            row(animal_id="812", date="2026-12-20", weight_g=""),
            row(animal_id="812", date="2026-12-21", weight_g="318.5")])
        self.assertEqual(dashboard.weight_delta(log, "812", "2026-12-21"), -1.5)
        self.assertIsNone(dashboard.weight_delta(log, "812", "2026-12-18"))


class RecordStatusTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(de.record_status(None), "No daily record")
        self.assertEqual(de.record_status(row(weight_g="")),
                         "Weight not recorded")
        self.assertEqual(de.record_status(row(water_regime="ad_lib")), "Ad lib")
        self.assertEqual(de.record_status(row(weight_g="325")), "")


if __name__ == "__main__":
    unittest.main()
