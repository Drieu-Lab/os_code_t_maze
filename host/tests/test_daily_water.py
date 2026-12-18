"""Headless tests for the one daily water calculation (docs/decisions/0312;
design §7). Run from host/:  python -m unittest tests.test_daily_water

The arithmetic is checked from plain registry-style rows, never through a
screen, so it is independent of every display that calls it.
"""

import unittest

from tmaze.core.records import daily_water as dw
from tmaze.core.records import identity_corrections as ic
from tmaze.core.records.dashboard import collect_water

DAY = "2026-12-17"


def row(sid, task="", manual="0", animal="600", **kw):
    r = {"session_id": sid, "animal": animal, "date": DAY,
         "task_reward_ml": task, "manual_reward_ml": manual,
         "reward_type": "sucrose_10pct", "session_mode": "phase3"}
    r.update(kw)
    return r


def day(rows, daily=None, target=8, **kw):
    return dw.day_water("600", DAY, rows, daily, target, **kw)


def codes(result):
    return [g.code for g in result.gaps]


class TestArithmetic(unittest.TestCase):
    def test_two_sessions_and_a_supplement_leave_1_2_ml(self):
        """Design §7: 4.2 + 2.1 + 0.5 already supplemented leaves 1.2 of 8 mL,
        across a Phase 3 and a Rules Shaping session."""
        rows = [row("600_20261217_090000", "4.2"),
                row("600_20261217_130000", "2.1", session_mode="rules")]
        out = day(rows, {"supp_water_ml": "0.5"})
        self.assertEqual((out.total_ml, out.supplement_ml), (6.8, 1.2))
        self.assertTrue(out.complete)

    def test_one_task_and_one_manual_70_ul_leave_7_86_ml(self):
        out = day([row("s1", "0.070", "0.070")])
        self.assertEqual((out.total_ml, out.supplement_ml), (0.14, 7.86))

    def test_bottle_water_counts_once_and_minutes_are_not_millilitres(self):
        out = day([row("s1", "1.0")], {"bottle_water_ml": "2",
                                       "supp_access_min": "30"})
        self.assertEqual(out.total_ml, 3.0)
        self.assertEqual(out.supplemental_ml, 0.0)

    def test_the_supplement_is_never_below_zero(self):
        self.assertEqual(day([row("s1", "9.5")]).supplement_ml, 0.0)

    def test_a_session_listed_twice_counts_once(self):
        out = day([row("s1", "3.0"), row("s1", "3.0")])
        self.assertEqual((out.task_ml, out.session_ids), (3.0, ("s1",)))

    def test_copies_with_different_numbers_are_not_counted_or_guessed(self):
        out = day([row("s1", "3.0"), row("s1", "2.0")])
        self.assertEqual(out.task_ml, 0.0)
        self.assertIn("conflicting_copies", codes(out))
        self.assertIsNone(out.supplement_ml)

    def test_other_days_and_animals_are_ignored(self):
        rows = [row("a", "1.0"), row("b", "9", animal="601"),
                row("c", "9", date="2026-12-16")]
        self.assertEqual(day(rows).task_ml, 1.0)


class TestUncertainty(unittest.TestCase):
    def test_a_withheld_task_figure_is_unknown_not_zero(self):
        rows = [row("s1", "", "0.07", history_flag="repeats:x:2;water_unknown"),
                row("s2", "2.0")]
        out = day(rows)
        self.assertEqual((out.task_ml, out.manual_ml), (2.0, 0.07))
        self.assertIn("task_water_unknown", codes(out))
        self.assertIsNone(out.supplement_ml)
        self.assertIn("task_water_unknown: s1", out.explain())

    def test_a_blank_task_figure_is_unknown_but_a_free_recording_has_none(self):
        self.assertIn("task_water_unknown", codes(day([row("s1", "")])))
        free = row("f1", "", "0.14", session_mode="free")
        out = day([free])
        self.assertEqual(out.manual_ml, 0.14)
        self.assertTrue(out.complete)

    def test_a_free_recording_without_a_summary_has_unknown_manual_water(self):
        free = row("f1", "", "", session_mode="free")
        self.assertIn("manual_water_unknown", codes(day([free])))

    def test_unknown_volume_and_uncertain_deliveries_withhold_the_estimate(self):
        out = day([row("s1", "1.0", unknown_deliveries="2",
                       uncertain_deliveries="1")])
        self.assertEqual(out.total_ml, 1.0)
        self.assertIn("unknown_volume_deliveries", codes(out))
        self.assertIn("uncertain_deliveries", codes(out))
        self.assertIsNone(out.supplement_ml)

    def test_no_target_shows_known_amounts_only(self):
        out = day([row("s1", "1.0")], target=None)
        self.assertEqual((out.total_ml, out.supplement_ml), (1.0, None))
        self.assertEqual(codes(out), ["no_target"])

    def test_an_unreachable_archive_withholds_the_estimate(self):
        out = day([row("s1", "1.0")], evidence_incomplete="Z:\\ not mounted")
        self.assertIsNone(out.supplement_ml)
        self.assertEqual(out.total_ml, 1.0)

    def test_unreadable_and_legacy_supplement_cells_are_gaps_not_zero(self):
        out = day([row("s1", "1.0")], {"bottle_water_ml": "a lot"})
        self.assertIn("unreadable_cell", codes(out))
        legacy = day([row("s1", "1.0")], {"supp_water": "2 min"})
        self.assertIn("supplement_unsplit", codes(legacy))
        self.assertIsNone(legacy.supplement_ml)


    def test_timed_access_without_a_volume_withholds_the_estimate(self):
        for cells in ({"supp_access_min": "30"}, {"water_method": "timed_access"}):
            out = day([row("s1", "4.2")], cells)
            self.assertEqual(out.total_ml, 4.2, cells)
            self.assertIn("access_volume_unknown", codes(out), cells)
            self.assertIsNone(out.supplement_ml, cells)

    def test_a_bottle_volume_does_not_hide_unmeasured_supplement_minutes(self):
        out = day([row("s1", "4.2")], {"bottle_water_ml": "3", "supp_access_min": "10"})
        self.assertIn("access_volume_unknown", codes(out))
        self.assertIsNone(out.supplement_ml)
        ok = day([row("s1", "4.2")], {"bottle_water_ml": "3",
                                      "water_method": "timed_access"})
        self.assertNotIn("access_volume_unknown", codes(ok))

    def test_unreadable_minutes_are_a_gap(self):
        self.assertIn("unreadable_cell",
                      codes(day([row("s1", "4.2")], {"supp_access_min": "ten"})))

    def test_timed_access_with_a_volume_is_counted(self):
        out = day([row("s1", "4.2")], {"supp_access_min": "30",
                                       "supp_water_ml": "1.5",
                                       "water_method": "timed_access"})
        self.assertEqual((out.total_ml, out.supplement_ml), (5.7, 2.3))


class TestLiquid(unittest.TestCase):
    def test_other_liquids_are_not_credited(self):
        out = day([row("s1", "1.0", reward_type="sucrose_5pct")])
        self.assertEqual((out.total_ml, out.uncredited_ml), (0.0, 1.0))
        self.assertIn("liquid_not_credited", codes(out))

    def test_water_and_sucrose_are_credited_from_the_delivery_ledger(self):
        out = day([row("s1", "0.14", "0.06",
                       delivered_liquids="sucrose_10pct:0.140;water:0.060")])
        self.assertEqual((out.total_ml, out.complete), (0.2, True))

    def test_a_ledger_that_disagrees_with_the_totals_is_not_trusted(self):
        out = day([row("s1", "0.14", "0", reward_type="",
                       delivered_liquids="sucrose_10pct:0.900")])
        self.assertIn("liquid_unknown", codes(out))

    def test_an_unstated_liquid_keeps_the_amount_but_withholds_the_estimate(self):
        out = day([row("s1", "1.0", reward_type="")])
        self.assertEqual(out.total_ml, 1.0)
        self.assertIn("liquid_unknown", codes(out))
        self.assertIsNone(out.supplement_ml)


class TestIdentity(unittest.TestCase):
    def corrections(self, status):
        return {"s1": ic.Correction("s1", status, "600", "601")}

    def test_a_confirmed_correction_moves_the_session_once(self):
        rows = [row("s1", "2.0"), row("s2", "1.0")]
        c = self.corrections(ic.CONFIRMED)
        mine = dw.day_water("600", DAY, rows, None, 8, c)
        theirs = dw.day_water("601", DAY, rows, None, 8, c)
        self.assertEqual((mine.task_ml, mine.session_ids), (1.0, ("s2",)))
        self.assertEqual((theirs.task_ml, theirs.session_ids), (2.0, ("s1",)))

    def test_a_disputed_session_withholds_both_animals_and_counts_for_neither(self):
        rows = [row("s1", "2.0"), row("s2", "1.0")]
        c = self.corrections(ic.DISPUTED)
        for animal in ("600", "601"):
            out = dw.day_water(animal, DAY, rows, None, 8, c)
            self.assertIn("identity_disputed", codes(out))
            self.assertIsNone(out.supplement_ml)
            self.assertNotIn("s1", out.session_ids)
        self.assertEqual(dw.day_water("600", DAY, rows, None, 8, c).task_ml, 1.0)

    def test_an_unrelated_animal_is_not_affected(self):
        out = dw.day_water("602", DAY, [row("s1", "2.0")], None, 8,
                           self.corrections(ic.DISPUTED))
        self.assertNotIn("identity_disputed", codes(out))

    def test_a_roster_alias_is_the_same_animal(self):
        canon = {"Rat 601": "601", "601": "601", "600": "600"}.get
        c = {"s1": ic.Correction("s1", ic.CONFIRMED, "600", "Rat 601")}
        rows = [row("s1", "2.0")]
        for animal in ("601", "Rat 601"):
            got = dw.day_water(animal, DAY, rows, None, 8, c, normalize=canon)
            self.assertEqual(got.session_ids, ("s1",))
        self.assertEqual(
            dw.day_water("600", DAY, rows, None, 8, c, normalize=canon).session_ids, ())
        d = {"s1": ic.Correction("s1", ic.DISPUTED, "600", "Rat 601")}
        for animal in ("600", "601"):
            self.assertIn("identity_disputed", codes(
                dw.day_water(animal, DAY, rows, None, 8, d, normalize=canon)))

    def test_an_unusable_corrections_log_withholds_the_estimate(self):
        out = day([row("s1", "2.0")], evidence_incomplete="identity_corrections.csv unreadable")
        self.assertIsNone(out.supplement_ml)
        self.assertIn("evidence_incomplete", codes(out))

    def test_a_corrected_session_in_folders_not_read_withholds_the_estimate(self):
        """The reviewer's case: 601's session recorded under another profile is
        corrected to 600; 600's profile only reads its own 1 mL session."""
        away = "601_20261217_090000"
        rows = [row("600_20261217_130000", "1.0")]
        for status in (ic.CONFIRMED, ic.DISPUTED):
            c = {away: ic.Correction(away, status, "601", "600")}
            out = dw.day_water("600", DAY, rows, {"supp_water_ml": "0.5"}, 8, c)
            self.assertIn("correction_session_missing", codes(out))
            self.assertIsNone(out.supplement_ml)
            self.assertEqual(out.task_ml, 1.0)
            self.assertIn("archives", " ".join(out.reasons()))
        # Seen, ignored on purpose, another date, or confirmed away from 600:
        # nothing is missing for 600.
        c = {away: ic.Correction(away, ic.CONFIRMED, "601", "600")}
        seen = rows + [row(away, "3.0", animal="601")]
        self.assertEqual(dw.day_water("600", DAY, seen, None, 8, c).supplement_ml, 4.0)
        self.assertNotIn("correction_session_missing", codes(
            dw.day_water("600", DAY, rows, None, 8, c, ignored=[away])))
        other = "601_20261216_090000"
        self.assertNotIn("correction_session_missing", codes(dw.day_water(
            "600", DAY, rows, None, 8,
            {other: ic.Correction(other, ic.CONFIRMED, "601", "600")})))
        moved_away = {away: ic.Correction(away, ic.CONFIRMED, "600", "601")}
        self.assertNotIn("correction_session_missing", codes(
            dw.day_water("600", DAY, rows, None, 8, moved_away)))

    def test_the_input_rows_are_never_changed(self):
        rows = [row("s1", "2.0")]
        before = [dict(r) for r in rows]
        dw.day_water("601", DAY, rows, None, 8, self.corrections(ic.CONFIRMED))
        self.assertEqual(rows, before)


class TestSharedWithTheDashboard(unittest.TestCase):
    def test_collect_water_gives_the_same_known_sources(self):
        rows = [row("s1", "1.5", "0.5"), row("s2", "2.0")]
        daily = {"supp_water_ml": "3", "bottle_water_ml": "10"}
        self.assertEqual(collect_water(daily, rows),
                         {"task": 3.5, "manual": 0.5, "supplemental": 3.0,
                          "bottle": 10.0})
        self.assertEqual(day(rows, daily).sources(), collect_water(daily, rows))

    def test_collect_water_counts_a_repeated_session_once(self):
        self.assertEqual(collect_water({}, [row("s1", "1"), row("s1", "1")])["task"], 1.0)

    def test_rig_known_ml_matches_the_day(self):
        self.assertEqual(dw.rig_known_ml([row("s1", "1.5", "0.5")]), 2.0)


if __name__ == "__main__":
    unittest.main()
