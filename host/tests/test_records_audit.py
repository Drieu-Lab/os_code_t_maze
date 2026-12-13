"""
test_records_audit.py - headless tests for the read-only records-audit core.

Covers the pure ``records_audit`` core (ADR-0097; bug #260810): the clock-time
recogniser + the four detectors (water cells that aren't times, sessions missing
a daily row, non-canonical animal ids, near-zero-duration churn). Pure stdlib;
no hardware/Tk.

Run from host/tests:  python -m unittest test_records_audit
"""

from __future__ import annotations

import unittest

from tmaze.core.records import records_audit
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.records.daily_log import DailyLog


class TestLooksLikeTime(unittest.TestCase):
    def test_accepts_clock_times(self):
        for good in ("4:30pm", "16:04", "3:15PM", "5:30", "6pm", "1 PM", " 6PM "):
            self.assertTrue(records_audit.looks_like_time(good), good)

    def test_rejects_non_times(self):
        for bad in ("", "8.46ml rig; No suppl", "Till Monday evening",
                    "Free water for week", "6", "600", "Till Monday 11:30AM"):
            self.assertFalse(records_audit.looks_like_time(bad), bad)


class TestSuspectWaterCells(unittest.TestCase):
    def test_flags_volume_and_freetext_only(self):
        rows = [
            {"animal_id": "600", "date": "2026-07-14",
             "water_on": "8.46ml rig; No suppl", "water_off": ""},
            {"animal_id": "601", "date": "2026-07-02",
             "water_on": "6pm", "water_off": "7pm"},          # both fine
            {"animal_id": "600", "date": "2026-07-10",
             "water_on": "4:30PM", "water_off": "Till Monday 11:30AM"},
        ]
        got = records_audit.suspect_water_cells(rows)
        self.assertEqual(got, [
            ("600", "2026-07-14", "water_on", "8.46ml rig; No suppl"),
            ("600", "2026-07-10", "water_off", "Till Monday 11:30AM"),
        ])


class TestSuspectWaterMethods(unittest.TestCase):
    def test_flags_only_unknown_nonblank_methods(self):
        rows = [
            {"animal_id": "600", "date": "2026-08-07", "water_method": "task_earned"},
            {"animal_id": "600", "date": "2026-08-08", "water_method": "Bottle"},  # synonym ok
            {"animal_id": "600", "date": "2026-08-09", "water_method": ""},         # blank ok
            {"animal_id": "601", "date": "2026-08-09", "water_method": "hose"},     # unknown
        ]
        got = records_audit.suspect_water_methods(rows)
        self.assertEqual(got, [("601", "2026-08-09", "hose")])


class TestAnimalsMissingDob(unittest.TestCase):
    """ADR-0161: rats whose date_of_birth hasn't been recorded yet."""

    def test_lists_ids_without_dob_in_roster_order(self):
        reg = AnimalRegistry([{"id": "600", "date_of_birth": "2026-01-15"},
                              {"id": "601"},
                              {"id": "602", "date_of_birth": ""}])
        self.assertEqual(records_audit.animals_missing_dob(reg), ["601", "602"])
        self.assertEqual(records_audit.animals_missing_dob(None), [])
        self.assertEqual(records_audit.animals_missing_dob(AnimalRegistry([])), [])

    def test_retired_rat_is_not_flagged_for_a_missing_birth_date(self):
        reg = AnimalRegistry([{"id": "600", "active": False}, {"id": "701"}])
        self.assertEqual(records_audit.animals_missing_dob(reg), ["701"])

    def test_wired_into_report_with_stable_key(self):
        reg = AnimalRegistry([{"id": "600"}])
        sections = records_audit.build_report([], [], [], None, reg)
        by = {s.id: s for s in sections}
        self.assertEqual([f.key for f in by["missing_date_of_birth"].findings],
                         ["missing_date_of_birth:600"])


class TestUnsplitSuppWater(unittest.TestCase):
    """ADR-0160: legacy supp_water text still awaiting its mL/min split."""

    def test_flags_only_legacy_text_with_both_v4_cells_blank(self):
        rows = [
            {"animal_id": "600", "date": "2026-08-07", "supp_water": "2 min"},
            {"animal_id": "600", "date": "2026-08-08", "supp_water": "2.5ml",
             "supp_water_ml": "2.5"},                         # split: ok
            {"animal_id": "600", "date": "2026-08-09", "supp_water": "",
             "supp_access_min": "30"},                         # v4 only: ok
            {"animal_id": "601", "date": "2026-08-09", "supp_water": " "},  # blank
            {"animal_id": "601", "date": "2026-08-10", "supp_water": "1 min",
             "supp_water_ml": "", "supp_access_min": ""},
        ]
        got = records_audit.unsplit_supp_water(rows)
        self.assertEqual(got, [("600", "2026-08-07", "2 min"),
                               ("601", "2026-08-10", "1 min")])

    def test_wired_into_report_with_stable_key(self):
        daily_rows = [{"animal_id": "600", "date": "2026-08-07",
                       "supp_water": "2 min"}]
        sections = records_audit.build_report(
            [], daily_rows, [], DailyLog(daily_rows), None)
        by = {s.id: s for s in sections}
        self.assertEqual([f.key for f in by["unsplit_supp_water"].findings],
                         ["unsplit_supp_water:600:2026-08-07"])
        self.assertIn("'2 min'", by["unsplit_supp_water"].findings[0].text)


class TestBottleWaterOnTaskDay(unittest.TestCase):
    """ADR-0208: bottle_water_ml holding the rig's task water, double-counted."""

    _REG = [
        {"animal": "602", "date": "2026-08-10",
         "task_reward_ml": "4.40", "manual_reward_ml": "0.12"},
        {"animal": "600", "date": "2026-08-12",
         "task_reward_ml": "5.00", "manual_reward_ml": ""},
        {"animal": "600", "date": "2026-08-12",
         "task_reward_ml": "3.20", "manual_reward_ml": "0.04"},   # 2 sessions
        {"animal": "601", "date": "2026-09-05",
         "task_reward_ml": "2.00", "manual_reward_ml": "0"},
    ]

    def test_flags_task_earned_and_rig_matches_only(self):
        rows = [
            {"animal_id": "602", "date": "2026-08-10", "bottle_water_ml": "4.52",
             "water_method": "task_earned"},                  # method says task
            {"animal_id": "600", "date": "2026-08-12", "bottle_water_ml": "8.24",
             "water_method": ""},                             # equals 8.24 rig
            {"animal_id": "601", "date": "2026-09-05", "bottle_water_ml": "10",
             "water_method": "measured_bottle"},              # real bottle: ok
            {"animal_id": "602", "date": "2026-09-01", "bottle_water_ml": "",
             "water_method": "task_earned"},                  # blank: ok
            {"animal_id": "602", "date": "2026-09-02", "bottle_water_ml": "n/a",
             "water_method": "task_earned"},                  # not a number: ok
        ]
        got = records_audit.bottle_water_on_task_day(rows, self._REG)
        self.assertEqual([g[:3] for g in got],
                         [("602", "2026-08-10", 4.52),
                          ("600", "2026-08-12", 8.24)])
        self.assertIn("task_earned", got[0][3])
        self.assertIn("8.24", got[1][3])

    def test_close_but_not_matching_bottle_is_not_flagged(self):
        rows = [{"animal_id": "601", "date": "2026-09-05",
                 "bottle_water_ml": "2.1", "water_method": "measured_bottle"}]
        self.assertEqual(
            records_audit.bottle_water_on_task_day(rows, self._REG), [])

    def test_wired_into_report_with_stable_key(self):
        rows = [{"animal_id": "602", "date": "2026-08-10",
                 "bottle_water_ml": "4.52", "water_method": "task_earned"}]
        sections = records_audit.build_report(
            [], rows, self._REG, DailyLog(rows), None)
        by = {s.id: s for s in sections}
        self.assertEqual(
            [f.key for f in by["bottle_water_on_task_day"].findings],
            ["bottle_water_on_task_day:602:2026-08-10"])


class TestSessionsMissingDaily(unittest.TestCase):
    def setUp(self):
        self.daily = DailyLog([
            {"animal_id": "600", "date": "2026-08-07"},
        ])

    def test_flags_only_joinable_misses(self):
        triples = [
            ("600_a", "600", "2026-08-07"),   # present -> ok
            ("600_b", "600", "2026-08-10"),   # missing
            ("blank", "", ""),                # unjoinable -> skipped
        ]
        self.assertEqual(records_audit.sessions_missing_daily(triples, self.daily),
                         [("600_b", "600", "2026-08-10")])

    def test_none_daily_flags_all_joinable(self):
        triples = [("600_a", "600", "2026-08-07"), ("x", "", "2026-01-01")]
        self.assertEqual(records_audit.sessions_missing_daily(triples, None),
                         [("600_a", "600", "2026-08-07")])


class TestNoncanonicalAnimals(unittest.TestCase):
    def test_returns_unknown_sorted_distinct(self):
        reg = AnimalRegistry([{"id": "600", "aliases": ["Rat 600"]},
                              {"id": "601"}])
        got = records_audit.noncanonical_animals(
            ["600", "Rat 600", "123", "000", "123", "601"], reg)
        self.assertEqual(got, ["000", "123"])

    def test_unavailable_registry_warns_nothing(self):
        self.assertEqual(
            records_audit.noncanonical_animals(["123"], AnimalRegistry()), [])


class TestShortSessions(unittest.TestCase):
    def test_flags_sub_threshold_numeric_only(self):
        rows = [
            {"session_id": "s_short", "duration_s": "12"},
            {"session_id": "s_zero", "duration_s": "0"},
            {"session_id": "s_long", "duration_s": "300"},
            {"session_id": "s_blank", "duration_s": ""},
            {"session_id": "s_bad", "duration_s": "abc"},
        ]
        got = records_audit.short_sessions(rows, threshold_s=60)
        self.assertEqual(got, [("s_short", 12.0), ("s_zero", 0.0)])


class TestGhostAnnotations(unittest.TestCase):
    def test_flags_annotations_with_no_bundle_unless_ignored(self):
        annots = [{"session_id": "600_a", "animal": "600", "date": "2026-08-01"},
                  {"session_id": "600_gone", "animal": "600", "date": "2026-08-02"},
                  {"session_id": "000_junk", "animal": "000", "date": ""},
                  {"session_id": "", "animal": "600", "date": ""}]
        out = records_audit.ghost_annotations(
            annots, on_disk_ids=["600_a", "601_x"], ignore={"000_junk"})
        self.assertEqual(out, [("600_gone", "600", "2026-08-02")])

    def test_empty_inputs(self):
        self.assertEqual(records_audit.ghost_annotations([], []), [])


class TestSessionsWithoutSummary(unittest.TestCase):
    def test_flags_rows_with_no_summary_columns(self):
        rows = [{"session_id": "a", "start_iso": "", "duration_s": "",
                 "trials_total": "", "task_reward_ml": ""},
                {"session_id": "b", "start_iso": "", "duration_s": "12"},
                {"session_id": "c", "trials_total": "0"},
                {"session_id": "", "start_iso": ""}]
        self.assertEqual(records_audit.sessions_without_summary(rows), ["a"])


class TestSessionModeLabels(unittest.TestCase):
    """Registry v6 labels (docs/decisions/0244): Passive sessions have no
    behaviour or maze events; epochs of one day are not restarts."""

    def _row(self, sid, start, **over):
        r = {"session_id": sid, "animal": "600", "start_iso": start,
             "date": "2026-12-10"}
        r.update(over)
        return r

    def test_passive_skips_no_summary_and_unfitted_sync(self):
        rows = [{"session_id": "p", "session_mode": "passive",
                 "sync_method": "failed", "date": "2026-01-01"},
                {"session_id": "t", "session_mode": "phase3",
                 "sync_method": "failed", "date": "2026-01-01"},
                {"session_id": "f", "session_mode": "free",
                 "sync_method": "failed", "date": "2026-01-01"}]
        # A Free Recording (ADR-0284) is checked like a task session.
        self.assertEqual(records_audit.sessions_without_summary(rows),
                         ["t", "f"])
        import datetime as dt
        out = records_audit.unfitted_sessions(rows, now=dt.datetime(2026, 9, 1))
        self.assertEqual([s for s, _a, _d in out], ["t", "f"])

    def test_epochs_of_one_day_are_not_churn(self):
        rows = [self._row("600_20261210_090000", "2026-12-10T09:00:00",
                          session_group="600_20261210", epoch="pre_sleep"),
                self._row("600_20261210_090200", "2026-12-10T09:02:00",
                          session_group="600_20261210", epoch="task")]
        self.assertEqual(records_audit.churn_pairs(rows), [])

    def test_same_epoch_in_one_group_is_still_churn(self):
        rows = [self._row("600_20261210_090000", "2026-12-10T09:00:00",
                          session_group="600_20261210", epoch="task"),
                self._row("600_20261210_090200", "2026-12-10T09:02:00",
                          session_group="600_20261210", epoch="task")]
        self.assertEqual(len(records_audit.churn_pairs(rows)), 1)

    def test_different_epochs_without_a_group_are_still_churn(self):
        rows = [self._row("600_20261210_090000", "2026-12-10T09:00:00",
                          epoch="pre_sleep"),
                self._row("600_20261210_090200", "2026-12-10T09:02:00",
                          epoch="task")]
        self.assertEqual(len(records_audit.churn_pairs(rows)), 1)


class TestChurnPairs(unittest.TestCase):
    def test_flags_consecutive_same_animal_starts_inside_window(self):
        rows = [
            {"session_id": "600_20260801_100000", "animal": "600",
             "start_iso": "2026-08-01T10:00:00"},
            {"session_id": "600_20260801_100230", "animal": "600",
             "start_iso": "2026-08-01T10:02:30"},     # 150 s later -> flagged
            {"session_id": "600_20260801_130000", "animal": "600",
             "start_iso": "2026-08-01T13:00:00"},     # hours later -> fine
            {"session_id": "601_20260801_100100", "animal": "601",
             "start_iso": "2026-08-01T10:01:00"},     # other animal -> fine
        ]
        out = records_audit.churn_pairs(rows)
        self.assertEqual(out, [("600_20260801_100230",
                                "600_20260801_100000", 150.0)])

    def test_falls_back_to_session_id_stamp_and_ignores_unparseable(self):
        rows = [
            {"session_id": "600_20260801_100000", "animal": "600"},   # no iso
            {"session_id": "600_20260801_100100", "animal": "600",
             "start_iso": "not a time"},                              # id stamp
            {"session_id": "weird", "animal": "600"},                # skipped
            {"session_id": "600_20260801_100200", "animal": ""},     # no animal
        ]
        out = records_audit.churn_pairs(rows)
        self.assertEqual(out, [("600_20260801_100100",
                                "600_20260801_100000", 60.0)])

    def test_window_boundary_and_order_independence(self):
        rows = [
            {"session_id": "600_20260801_100500", "animal": "600"},
            {"session_id": "600_20260801_100000", "animal": "600"},  # exactly 300 s
        ]
        self.assertEqual(records_audit.churn_pairs(rows), [])
        self.assertEqual(len(records_audit.churn_pairs(rows, window_s=301)), 1)


class TestWeightMismatches(unittest.TestCase):
    def test_flags_bundle_vs_daily_disagreement_beyond_tolerance(self):
        daily = DailyLog([
            {"animal_id": "600", "date": "2026-08-01", "weight_g": "330"},
            {"animal_id": "600", "date": "2026-08-02", "weight_g": "331"},
            {"animal_id": "600", "date": "2026-08-03", "weight_g": ""},
        ])
        rows = [
            {"session_id": "s1", "animal": "600", "date": "2026-08-01",
             "husbandry_source": "daily_table", "weight_g": "325"},   # 5 g off
            {"session_id": "s2", "animal": "600", "date": "2026-08-02",
             "husbandry_source": "start_dialog", "weight_g": "331.5"},  # within 1 g
            {"session_id": "s3", "animal": "600", "date": "2026-08-03",
             "husbandry_source": "manual", "weight_g": "320"},   # daily blank
            {"session_id": "s4", "animal": "600", "date": "2026-08-01",
             "husbandry_source": "daily_table_join", "weight_g": "300"},  # joined: same source
            {"session_id": "s5", "animal": "600", "date": "2026-08-01",
             "husbandry_source": "none", "weight_g": ""},
        ]
        out = records_audit.weight_mismatches(rows, daily)
        self.assertEqual(out, [("s1", "600", "2026-08-01", 325.0, 330.0)])

    def test_none_daily_flags_nothing(self):
        rows = [{"session_id": "s1", "animal": "600", "date": "2026-08-01",
                 "husbandry_source": "daily_table", "weight_g": "325"}]
        self.assertEqual(records_audit.weight_mismatches(rows, None), [])


class TestUnfittedSessions(unittest.TestCase):
    """The v4 sync gate (docs/decisions/0188): flag only `failed` fits older than
    the grace window; never `led-fit`, `host-t0`, or a blank sync_method."""

    def setUp(self):
        import datetime as dt
        self.now = dt.datetime(2026, 9, 20, 12, 0, 0)   # fixed 'today'

    def test_flags_only_old_failed_fits(self):
        rows = [
            # failed + old (35 days) -> flagged
            {"session_id": "600_20260816_100000", "animal": "600",
             "date": "2026-08-16", "sync_method": "failed"},
            # failed but recent (within 14-day grace) -> not flagged
            {"session_id": "600_20260918_100000", "animal": "600",
             "date": "2026-09-18", "sync_method": "failed"},
            # a usable fit -> never flagged
            {"session_id": "600_20260801_100000", "animal": "600",
             "date": "2026-08-01", "sync_method": "led-fit"},
            # host-t0 (no fiducials / never run) -> gated out, never flagged
            {"session_id": "600_20260701_100000", "animal": "600",
             "date": "2026-07-01", "sync_method": "host-t0"},
            # pre-v4 registry (no column) -> nothing to judge
            {"session_id": "600_20260601_100000", "animal": "600",
             "date": "2026-06-01"},
        ]
        out = records_audit.unfitted_sessions(rows, now=self.now)
        self.assertEqual(out, [("600_20260816_100000", "600", "2026-08-16")])

    def test_grace_window_is_configurable(self):
        rows = [{"session_id": "600_20260918_100000", "animal": "600",
                 "date": "2026-09-18", "sync_method": "failed"}]  # 2 days old
        self.assertEqual(records_audit.unfitted_sessions(rows, now=self.now), [])
        self.assertEqual(
            len(records_audit.unfitted_sessions(rows, now=self.now, age_days=1)), 1)

    def test_wired_into_build_report(self):
        rows = [{"session_id": "600_20260816_100000", "animal": "600",
                 "date": "2026-08-16", "sync_method": "failed"}]
        sections = records_audit.build_report([], [], rows, None, None)
        sec = next(s for s in sections if s.id == "unfitted_sync")
        self.assertEqual(sec.count, 1)


class TestSessionTriples(unittest.TestCase):
    def test_registry_first_then_annot_only_skip_ignored_and_dups(self):
        registry = [{"session_id": "a", "animal": "600", "date": "2026-08-07"},
                    {"session_id": "dup", "animal": "601", "date": "2026-08-08"}]
        annot = [{"session_id": "dup", "animal": "601", "date": "x"},  # dup skip
                 {"session_id": "b", "animal": "602", "date": "2026-08-09"},
                 {"session_id": "ig", "animal": "600", "date": "2026-08-10"}]
        got = records_audit.session_triples(registry, annot, {"ig"})
        self.assertEqual(got, [
            ("a", "600", "2026-08-07"),
            ("dup", "601", "2026-08-08"),
            ("b", "602", "2026-08-09"),
        ])


class TestBuildReport(unittest.TestCase):
    def _sections_by_title(self, sections):
        return {s.title: s for s in sections}

    def test_flags_across_sections(self):
        reg = AnimalRegistry([{"id": "600"}])
        daily_rows = [{"animal_id": "600", "date": "2026-08-07",
                       "water_on": "8ml note", "water_off": "6pm"}]
        daily = DailyLog(daily_rows)
        triples = [("600_a", "600", "2026-08-07"),   # has daily
                   ("123_b", "123", "2026-08-09")]    # unknown + missing daily
        kept = [{"session_id": "600_a", "duration_s": "12"},   # short
                {"session_id": "600_a2", "duration_s": "900"}]
        sections = records_audit.build_report(
            triples, daily_rows, kept, daily, reg)
        by = self._sections_by_title(sections)
        self.assertIn("123", by["Animal ids not in animals.json"].items)
        self.assertEqual(
            records_audit.total_flagged(sections),
            sum(s.count for s in sections))
        self.assertGreaterEqual(records_audit.total_flagged(sections), 3)

    def test_skips_sections_when_sources_unavailable(self):
        sections = records_audit.build_report(
            [("s", "600", "2026-08-07")], [], [], DailyLog([]), AnimalRegistry())
        by = self._sections_by_title(sections)
        self.assertTrue(by["Animal ids not in animals.json"].skipped)
        self.assertEqual(records_audit.total_flagged(sections), 0)

    def test_findings_have_stable_section_prefixed_keys(self):
        reg = AnimalRegistry([{"id": "600"}])
        daily = DailyLog([{"animal_id": "600", "date": "2026-08-07"}])
        triples = [("123_b", "123", "2026-08-09")]
        sections = records_audit.build_report(triples, [], [], daily, reg)
        by = {s.id: s for s in sections}
        keys = [f.key for f in by["noncanonical_animals"].findings]
        self.assertEqual(keys, ["noncanonical_animals:123"])

    def test_flags_unknown_water_method_section(self):
        reg = AnimalRegistry([{"id": "600"}])
        daily_rows = [{"animal_id": "600", "date": "2026-08-07",
                       "water_method": "hose"}]
        daily = DailyLog(daily_rows)
        sections = records_audit.build_report(
            [("600_a", "600", "2026-08-07")], daily_rows, [], daily, reg)
        by = {s.id: s for s in sections}
        self.assertIn("suspect_water_methods", by)
        self.assertEqual([f.key for f in by["suspect_water_methods"].findings],
                         ["suspect_water_methods:600:2026-08-07"])

    def test_new_sections_wired_with_stable_keys(self):
        # DOB recorded so the missing_date_of_birth section (ADR-0161) stays
        # quiet and the count below is the four ADR-0159 sections only.
        reg = AnimalRegistry([{"id": "600", "date_of_birth": "2026-01-15"}])
        daily_rows = [{"animal_id": "600", "date": "2026-08-01",
                       "weight_g": "330"}]
        daily = DailyLog(daily_rows)
        kept = [
            {"session_id": "600_20260801_100000", "animal": "600",
             "date": "2026-08-01", "husbandry_source": "daily_table",
             "weight_g": "320", "duration_s": "900",
             "start_iso": "2026-08-01T10:00:00"},
            {"session_id": "600_20260801_100200", "animal": "600",
             "date": "2026-08-01", "husbandry_source": "none",
             "start_iso": "", "duration_s": "", "trials_total": "",
             "task_reward_ml": ""},
        ]
        annots = [{"session_id": "600_20260801_100000", "animal": "600",
                   "date": "2026-08-01"},
                  {"session_id": "600_ghost", "animal": "600",
                   "date": "2026-07-01"}]
        sections = records_audit.build_report(
            [], daily_rows, kept, daily, reg, annot_rows=annots,
            on_disk_ids=["600_20260801_100000", "600_20260801_100200"],
            ignore=set())
        by = {s.id: s for s in sections}
        self.assertEqual([f.key for f in by["churn_window"].findings],
                         ["churn_window:600_20260801_100200"])
        self.assertEqual([f.key for f in by["no_summary"].findings],
                         ["no_summary:600_20260801_100200"])
        self.assertEqual([f.key for f in by["weight_mismatch"].findings],
                         ["weight_mismatch:600_20260801_100000"])
        self.assertIn("320 g vs daily_log 330 g",
                      by["weight_mismatch"].findings[0].text)
        self.assertEqual([f.key for f in by["ghost_annotations"].findings],
                         ["ghost_annotations:600_ghost"])
        self.assertEqual(records_audit.total_flagged(sections), 4)

    def test_ghost_section_skipped_without_disk_scan(self):
        reg = AnimalRegistry([{"id": "600"}])
        daily = DailyLog([{"animal_id": "600", "date": "2026-08-01"}])
        sections = records_audit.build_report(
            [], [], [], daily, reg,
            annot_rows=[{"session_id": "600_ghost", "animal": "600"}])
        by = {s.id: s for s in sections}
        self.assertTrue(by["ghost_annotations"].skipped)
        self.assertEqual(by["ghost_annotations"].count, 0)
        self.assertTrue(by["weight_mismatch"].id)   # present (daily available)
        self.assertFalse(by["weight_mismatch"].skipped)

    def test_acknowledged_findings_are_partitioned_out(self):
        reg = AnimalRegistry([{"id": "600"}])
        daily = DailyLog([{"animal_id": "600", "date": "2026-08-07"}])
        triples = [("123_b", "123", "2026-08-09")]      # unknown + missing daily
        kept = [{"session_id": "600_a", "duration_s": "12"}]   # short
        acked = {"short_sessions:600_a"}
        sections = records_audit.build_report(
            triples, [], kept, daily, reg, acknowledged=acked)
        by = {s.id: s for s in sections}
        short = by["short_sessions"]
        self.assertEqual(short.count, 0)                 # dismissed from active
        self.assertEqual(short.acknowledged_count, 1)
        self.assertEqual(records_audit.total_acknowledged(sections), 1)
        # The still-active unknown-animal finding is untouched.
        self.assertEqual(by["noncanonical_animals"].count, 1)


if __name__ == "__main__":
    unittest.main()
