"""Headless tests for "today for this animal" as screens show it
(docs/decisions/0313; design §7). Run from host/:  python -m unittest tests.test_today_water

The arithmetic itself is tested in test_daily_water; here the sessions are read
from real bundle folders, and the wording is checked against what an operator
must be told: known amounts always, the remaining supplement only when nothing
is missing, and never a number made from minutes or clock times.
"""

import json
import os
import tempfile
import unittest

from tests.test_session_registry import _make_bundle, _summary
from tmaze.core.records import daily_water as dw
from tmaze.core.records import identity_corrections as ic
from tmaze.core.records import today_water

DAY = "2026-12-17"
S1 = "600_20261217_090000"
S2 = "600_20261217_130000"
S3 = "601_20261217_100000"


def summary(task_ul, manual_ul=0.0, animal="600"):
    return _summary(animal=animal,
                    estimated_water={"ul": task_ul, "pulses": 3},
                    manual_water={"ul": manual_ul, "pulses": 1 if manual_ul else 0})


def make(root, sid, task_ul, manual_ul=0.0, animal="600", **bundle):
    return _make_bundle(
        root, sid, summary=summary(task_ul, manual_ul, animal),
        animal_state={"animal": animal, "date": DAY},
        session_meta={"stage": "Phase 3", "reward_type": "sucrose_10pct"},
        **bundle)


def write_daily(path, animal="600", **cells):
    """A daily table with the full current header and one row for ``DAY``."""
    from tmaze.core.records import daily_log
    row = {f: "" for f in daily_log.FIELDS}
    row.update({"animal_id": animal, "date": DAY}, **cells)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# schema_version={daily_log.SCHEMA_VERSION}\n")
        fh.write(",".join(daily_log.FIELDS) + "\n")
        fh.write(",".join(row[f] for f in daily_log.FIELDS) + "\n")


class Dirs:
    """A recordings root, an empty records folder and file paths for one test."""

    def __init__(self, case):
        self.tmp = tempfile.TemporaryDirectory()
        case.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "rec")
        os.makedirs(self.root)
        self.daily = os.path.join(self.tmp.name, "daily_log.csv")
        self.corr = os.path.join(self.tmp.name, "identity_corrections.csv")

    def today(self, animal="600", target=8, **kw):
        kw.setdefault("roots", [self.root])
        kw.setdefault("ignore", ())
        return today_water.today(animal, DAY, daily_path=self.daily,
                                 corrections_path=self.corr, target_ml=target,
                                 **kw)


def write_daily_rows(path, *rows):
    """A daily table with the full current header and one line per row."""
    from tmaze.core.records import daily_log
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# schema_version={daily_log.SCHEMA_VERSION}\n")
        fh.write(",".join(daily_log.FIELDS) + "\n")
        for cells in rows:
            row = {f: "" for f in daily_log.FIELDS}
            row.update({"date": DAY}, **cells)
            fh.write(",".join(row[f] for f in daily_log.FIELDS) + "\n")


class TestDailyRowAliases(unittest.TestCase):
    """D-09 (ADR-0321): a Roster rename keeps the old id as an alias and the
    daily rows keep it, so the day's row is found under any of the rat's
    names; rows that disagree withhold the estimate. Nothing is rewritten."""

    @staticmethod
    def normalize(name):
        return {"600": "600", "Rat600": "600", "601": "601"}.get(str(name).strip())

    def setUp(self):
        self.d = Dirs(self)
        make(self.d.root, S1, 1000.0)

    def _today(self):
        before = open(self.d.daily, "rb").read()
        out = self.d.today("600", normalize=self.normalize)
        self.assertEqual(open(self.d.daily, "rb").read(), before)
        return out

    def test_a_row_under_the_old_name_is_the_rats_row(self):
        write_daily_rows(self.d.daily, {"animal_id": "Rat600", "supp_water_ml": "2"})
        out = self._today()
        self.assertEqual((out.supplemental_ml, out.total_ml, out.supplement_ml),
                         (2.0, 3.0, 5.0))

    def test_rows_under_two_names_that_agree_count_once(self):
        write_daily_rows(self.d.daily, {"animal_id": "Rat600", "supp_water_ml": "2"},
                         {"animal_id": "600", "supp_water_ml": "2"},
                         {"animal_id": "601", "supp_water_ml": "9"})
        out = self._today()
        self.assertEqual((out.total_ml, out.supplement_ml), (3.0, 5.0))

    def test_rows_under_two_names_that_differ_withhold_the_estimate(self):
        write_daily_rows(self.d.daily, {"animal_id": "Rat600", "supp_water_ml": "2"},
                         {"animal_id": "600", "bottle_water_ml": "1"})
        out = self._today()
        self.assertIsNone(out.supplement_ml)
        self.assertEqual(out.task_ml, 1.0)              # known water still shown
        [gap] = [g for g in out.gaps if g.code == "daily_rows_conflict"]
        self.assertIn("600, Rat600", dw.gap_words(gap))


class TestDisplay(unittest.TestCase):
    def day(self, rows, daily=None, target=8):
        return dw.day_water("600", DAY, rows, daily, target)

    def row(self, sid, task, manual="0"):
        return {"session_id": sid, "animal": "600", "date": DAY,
                "task_reward_ml": task, "manual_reward_ml": manual,
                "reward_type": "sucrose_10pct", "session_mode": "phase3"}

    def test_design_example_shows_the_remaining_supplement(self):
        out = self.day([self.row("a", "4.2"), self.row("b", "2.1")],
                       {"supp_water_ml": "0.5"})
        lines = out.display_lines()
        self.assertIn("= 6.80 mL of 8 mL target", lines[0])
        self.assertEqual(lines[1], "Estimated remaining supplement: 1.20 mL")
        self.assertIn("supplement still to give ~1.20 mL", out.short_text())

    def test_one_task_and_one_manual_70_ul_show_7_86(self):
        out = self.day([self.row("a", "0.070", "0.070")])
        self.assertEqual(out.display_lines()[1],
                         "Estimated remaining supplement: 7.86 mL")

    def test_times_only_day_shows_a_reason_and_no_number(self):
        daily = {"water_on": "5:30pm", "water_off": "6pm",
                 "water_method": "timed_access", "supp_access_min": "20"}
        out = self.day([self.row("a", "1.0")], daily)
        self.assertIsNone(out.supplement_ml)
        text = "\n".join(out.display_lines())
        self.assertIn("not shown", text)
        self.assertIn("timed bottle access was recorded without a volume", text)
        for clock in ("5:30pm", "6pm"):
            self.assertNotIn(clock, text)
        self.assertEqual(out.total_ml, 1.0)   # minutes never became mL
        self.assertIn("supplement not shown", out.short_text())

    def test_every_gap_has_plain_words_not_a_bare_code(self):
        for code in dw._PLAIN:
            words = dw.gap_words(dw.Gap(code, "x"))
            self.assertNotEqual(words, code)
            self.assertNotIn("{", words)
        self.assertEqual(dw.gap_words(dw.Gap("brand_new")), "brand_new")

    def test_an_uncredited_liquid_is_named(self):
        row = self.row("a", "1.0")
        row.update(reward_type="saline")
        text = "\n".join(self.day([row]).display_lines())
        self.assertIn("not credited 1.00", text)
        self.assertIn("is not water or 10% sucrose", text)


class TestReadFromBundles(unittest.TestCase):
    def test_sessions_are_read_from_the_folders_once(self):
        d = Dirs(self)
        make(d.root, S1, 4200.0)
        make(d.root, S2, 2100.0)
        make(d.root, S3, 9000.0, animal="601")        # another rat
        write_daily(d.daily, supp_water_ml="0.5")
        out = d.today()
        self.assertEqual((out.task_ml, out.supplemental_ml), (6.3, 0.5))
        self.assertEqual(out.supplement_ml, 1.2)
        self.assertEqual(sorted(out.session_ids), [S1, S2])

    def test_the_session_just_closed_counts_once_even_if_listed_twice(self):
        d = Dirs(self)
        folder = make(d.root, S1, 1000.0)
        once = d.today(include_dirs=[folder])
        self.assertEqual((once.task_ml, once.session_ids), (1.0, (S1,)))

    def test_a_just_closed_session_without_a_manifest_is_still_included(self):
        d = Dirs(self)
        folder = make(d.root, S1, 1000.0)
        os.remove(os.path.join(folder, f"session_{S1}.json"))
        self.assertEqual(d.today().task_ml, 0.0)               # not scanned
        self.assertIsNone(d.today().supplement_ml)            # but not "none"
        out = d.today(include_dirs=[folder])
        self.assertEqual(out.task_ml, 1.0)
        self.assertEqual(out.supplement_ml, 7.0)

    def test_bench_and_ignored_sessions_are_left_out(self):
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        make(d.root, S2, 5000.0, manifest={"test": True})
        make(d.root, "600_20261217_150000", 7000.0)
        out = d.today(ignore={"600_20261217_150000"})
        self.assertEqual((out.task_ml, out.session_ids), (1.0, (S1,)))

    def test_an_unreachable_root_withholds_the_estimate_not_the_known_water(self):
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        gone = os.path.join(d.tmp.name, "archive_offline")
        out = d.today(roots=[d.root, gone])
        self.assertEqual(out.task_ml, 1.0)
        self.assertIsNone(out.supplement_ml)
        self.assertIn("recordings root not reachable", out.explain())

    def test_a_session_in_two_roots_counts_once(self):
        d = Dirs(self)
        other = os.path.join(d.tmp.name, "archive")
        os.makedirs(other)
        make(d.root, S1, 1000.0)
        make(other, S1, 1000.0)
        out = d.today(roots=[d.root, other])
        self.assertEqual((out.task_ml, out.session_ids), (1.0, (S1,)))

    def test_an_unreadable_corrections_file_is_not_no_corrections(self):
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        with open(d.corr, "w", encoding="utf-8") as fh:
            fh.write("<<<<<<< merge conflict\n")
        out = d.today()
        self.assertIsNone(out.supplement_ml)
        self.assertEqual(out.task_ml, 1.0)
        self.assertIn("identity corrections not usable", out.explain())

    def test_an_unreadable_daily_table_withholds_the_estimate(self):
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        with open(d.daily, "wb") as fh:
            fh.write(b"\xff\xfe\x00 not a table")
        out = d.today()
        self.assertIsNone(out.supplement_ml)
        self.assertIn("daily table could not be read", out.explain())

    def test_a_disputed_session_counts_for_neither_rat_and_flags_both(self):
        d = Dirs(self)
        make(d.root, S1, 3000.0)
        ic.append_event({"session_id": S1, "status": ic.DISPUTED,
                         "original_animal": "600", "corrected_animal": "601",
                         "operator": "RJ", "evidence": "tail mark"},
                        path=d.corr)
        for rat in ("600", "601"):
            out = d.today(animal=rat)
            self.assertEqual(out.task_ml, 0.0)
            self.assertIn("identity_disputed", [g.code for g in out.gaps])
            self.assertIsNone(out.supplement_ml)

    def test_a_confirmed_correction_applies_once_to_the_other_rat(self):
        d = Dirs(self)
        make(d.root, S1, 3000.0)
        ic.append_event({"session_id": S1, "status": ic.CONFIRMED,
                         "original_animal": "600", "corrected_animal": "601",
                         "operator": "RJ", "evidence": "cage card"},
                        path=d.corr)
        self.assertEqual(d.today("600").task_ml, 0.0)
        self.assertEqual(d.today("601").task_ml, 3.0)

    def test_stop_line_for_the_7_86_case(self):
        d = Dirs(self)
        make(d.root, S1, 70.0, 70.0)
        self.assertIn("supplement still to give ~7.86 mL",
                      d.today().short_text())


class TestRegistryProblem(unittest.TestCase):
    def test_no_reachable_root(self):
        self.assertIn("could not be reached",
                      today_water.registry_problem(None, [], [], DAY))

    def test_a_session_of_the_date_missing_from_the_registry(self):
        text = today_water.registry_problem([S1, "600_20261216_090000"],
                                            [], [], DAY)
        self.assertIn("1 session(s) of this date", text)

    def test_other_dates_ignored_ids_and_indexed_ids_are_fine(self):
        self.assertEqual(today_water.registry_problem(
            [S1, S2, "600_20261216_090000"], [S1], [S2], DAY), "")


class TestStopLine(unittest.TestCase):
    """The Stop status line comes from the same calculation and never raises."""

    def stub(self, d, bench=False, animal="600", folder=None):
        from types import SimpleNamespace
        roster = SimpleNamespace(normalize=lambda a: str(a).replace("Rat ", ""),
                                 daily_water_ml=lambda a: 8.0)
        return SimpleNamespace(
            _manifest=SimpleNamespace(animal=animal), _session_date=DAY,
            _session_bench=bench, _session_dir=folder, _mode="phase3",
            _write_errors={}, _current_registry=lambda mode=None: roster)

    def run_it(self, stub, d, roster_file=(), roots=None):
        from unittest import mock
        from pathlib import Path
        from tmaze import paths
        from tmaze.core.records import animals
        from tmaze.ui.session_controller import SessionControlView
        with mock.patch.object(paths, "phase3_recordings_roots",
                               return_value=[Path(r) for r in (roots or [d.root])]), \
                mock.patch.object(animals, "load_records_for_write",
                                  return_value=list(roster_file)), \
                mock.patch.object(today_water.daily_log, "default_daily_log_path",
                                  return_value=d.daily), \
                mock.patch.object(today_water.identity_corrections,
                                  "default_path", return_value=d.corr), \
                mock.patch.object(today_water, "_load_ignored",
                                  return_value=(set(), "")):
            return SessionControlView._work_out_today_water(stub)

    def test_the_closed_session_and_an_earlier_one_give_the_supplement(self):
        d = Dirs(self)
        make(d.root, S1, 4200.0)
        folder = make(d.root, S2, 2100.0)
        text = self.run_it(self.stub(d, animal="Rat 600", folder=folder), d)
        self.assertIn("supplement still to give ~1.70 mL", text)

    def test_bench_runs_say_nothing(self):
        d = Dirs(self)
        self.assertEqual(self.run_it(self.stub(d, bench=True), d), "")

    def test_a_failure_is_reported_in_words_and_never_raised(self):
        d = Dirs(self)
        stub = self.stub(d)
        stub._current_registry = lambda mode=None: 1 / 0
        self.assertIn("could not be worked out", self.run_it(stub, d))

    def test_the_saved_roster_names_the_daily_row_not_the_preview(self):
        """NEEDED (ADR-0321): a rename saved during the session makes the old
        id an alias; the Stop line reads the roster as saved now."""
        d = Dirs(self)
        folder = make(d.root, S1, 1000.0)
        write_daily_rows(d.daily, {"animal_id": "Rat600", "supp_water_ml": "2"})
        stub = self.stub(d, folder=folder)
        stub._current_registry = lambda mode=None: self.fail("used the preview roster")
        saved = [{"id": "600", "aliases": ["Rat600"], "daily_water_ml": 8.0}]
        self.assertIn("supplement still to give ~5.00 mL",
                      self.run_it(stub, d, roster_file=saved))


class TestRecordsManagerDay(unittest.TestCase):
    """The Dashboard reads the folders like the Stop line, so a registry CSV
    that is behind cannot give it a different figure (review C-02)."""

    def stub(self, d, stale_rows=()):
        from types import SimpleNamespace
        from tmaze.core.records import daily_log
        from tmaze.ui import records_manager
        stub = SimpleNamespace(
            saved_roster=[{"id": "600", "aliases": ["Rat 600"],
                           "daily_water_ml": 8.0}],
            animals_path=os.path.join(d.tmp.name, "animals.json"),
            registry_rows=list(stale_rows), daily_path=d.daily,
            daily=daily_log.DailyLog(daily_log.load_rows(d.daily)),
            _owned_now=lambda aid: True)
        stub._roster_target = lambda aid, roster=None: \
            records_manager.RecordsManager._roster_target(stub, aid, roster)
        with open(stub.animals_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 7, "animals": stub.saved_roster}, fh)
        return stub

    def test_the_roster_as_saved_now_names_the_daily_row(self):
        """NEEDED (ADR-0321): a rename saved in another window after this one
        loaded makes the old id an alias of the rat; the estimate uses it,
        and the target, from the file as saved now."""
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        write_daily_rows(d.daily, {"animal_id": "Rat600", "supp_water_ml": "2"})
        stub = self.stub(d)
        stub.saved_roster = [{"id": "600", "aliases": [], "daily_water_ml": 8.0}]
        with open(stub.animals_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 7, "animals": [
                {"id": "600", "aliases": ["Rat600"], "daily_water_ml": 9.0}]}, fh)
        out = self.run_it(stub, d)
        self.assertEqual((out.total_ml, out.target_ml, out.supplement_ml), (3.0, 9.0, 6.0))

    def test_an_unreadable_roster_withholds_it(self):
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        stub = self.stub(d)
        with open(stub.animals_path, "w", encoding="utf-8") as fh:
            fh.write("{not json")
        out = self.run_it(stub, d)
        self.assertEqual(out.task_ml, 1.0)
        self.assertIsNone(out.supplement_ml)
        self.assertIn("roster could not be read",
                      " ".join(dw.gap_words(g) for g in out.gaps))

    def run_it(self, stub, d, roots=None):
        from pathlib import Path
        from unittest import mock
        from tmaze.ui import records_manager
        with mock.patch.object(today_water.identity_corrections,
                               "default_path", return_value=d.corr), \
                mock.patch.object(records_manager, "phase3_recordings_roots",
                                  return_value=[Path(r) for r in
                                                (roots or [d.root])]), \
                mock.patch.object(today_water, "_load_ignored",
                                  return_value=(set(), "")):
            return records_manager.RecordsManager._day_water(stub, "600", DAY)

    def test_the_dashboard_and_stop_agree_when_the_registry_is_behind(self):
        d = Dirs(self)
        make(d.root, S1, 4200.0)
        folder = make(d.root, S2, 2100.0)
        stale = [{"session_id": S1, "animal": "600", "date": DAY,
                  "task_reward_ml": "4.2", "reward_type": "sucrose_10pct"}]
        dash = self.run_it(self.stub(d, stale), d)
        stop = d.today(include_dirs=[folder])
        self.assertEqual(dash.supplement_ml, stop.supplement_ml)
        self.assertEqual(dash.supplement_ml, 1.7)

    def test_an_unreachable_archive_withholds_it(self):
        d = Dirs(self)
        make(d.root, S1, 2000.0)
        out = self.run_it(self.stub(d), d,
                          roots=[d.root, os.path.join(d.tmp.name, "offline")])
        self.assertEqual(out.task_ml, 2.0)
        self.assertIsNone(out.supplement_ml)

    def test_an_unreadable_daily_table_withholds_it(self):
        d = Dirs(self)
        make(d.root, S1, 2000.0)
        with open(d.daily, "wb") as fh:
            fh.write(b"\xff\xfe\x00 not a table")
        out = self.run_it(self.stub(d), d)
        self.assertIsNone(out.supplement_ml)
        self.assertIn("daily table could not be read", out.explain())

    def test_an_alias_in_a_bundle_is_the_same_rat(self):
        d = Dirs(self)
        make(d.root, S1, 2000.0, animal="Rat 600")
        self.assertEqual(self.run_it(self.stub(d), d).task_ml, 2.0)


def _ledger_text(sid):
    from tmaze.core.reward import deliveries
    return deliveries.DeliveryLedger(sid).render()


def record(rows=0, uncertain=0, saved=True, task_from_ledger=False):
    """A summary's ``delivery_record`` block (summary v18)."""
    return {"ledger_saved": saved, "rows": rows, "uncertain": uncertain,
            "task_from_ledger": task_from_ledger}


class TestDeliveryRecordCheck(unittest.TestCase):
    """A delivery record that may be missing deliveries withholds the
    estimate (review C-01); a recording made before the ledger existed does
    not."""

    def bundle(self, d, sid=S1, *, version=18, ledger=None, notes=(),
               manual_pulses=0, rec="default"):
        s = summary(1000.0)
        s["schema_version"] = version
        s["manual_water"] = {"ul": 0.0, "pulses": manual_pulses,
                             "unknown_pulses": manual_pulses}
        if rec == "default":
            rec = record() if version >= 18 else None
        if rec is not None:
            s["delivery_record"] = rec
        if notes:
            s["notes"] = [{"text": t} for t in notes]
        folder = _make_bundle(d.root, sid, summary=s,
                              animal_state={"animal": "600", "date": DAY},
                              session_meta={"reward_type": "sucrose_10pct"})
        if ledger is not None:
            os.makedirs(os.path.join(folder, "task"), exist_ok=True)
            with open(os.path.join(folder, "task", f"deliveries_{sid}.csv"),
                      "w", encoding="utf-8") as fh:
                fh.write(ledger)
        return folder

    def check(self, d):
        from tmaze.core.session import session_registry
        rows, _ = session_registry.build(d.root)
        return rows[0]["delivery_check"]

    def test_a_missing_ledger_on_a_new_recording_withholds(self):
        d = Dirs(self)
        self.bundle(d)
        self.assertEqual(self.check(d), "ledger_missing")
        out = d.today()
        self.assertEqual(out.task_ml, 1.0)
        self.assertIsNone(out.supplement_ml)
        self.assertIn("may be missing deliveries", "\n".join(out.display_lines()))

    def test_an_old_recording_without_a_ledger_is_not_flagged(self):
        d = Dirs(self)
        self.bundle(d, version=15)
        self.assertIsNone(self.check(d))
        self.assertEqual(d.today().supplement_ml, 7.0)

    def test_a_complete_ledger_is_not_flagged(self):
        d = Dirs(self)
        self.bundle(d, ledger=_ledger_text(S1))
        self.assertIsNone(self.check(d))
        self.assertEqual(d.today().supplement_ml, 7.0)

    # Review C round 2: completeness is saved at Stop, not inferred from notes.
    def test_dev_only_versions_without_the_record_withhold(self):
        for version in (16, 17):
            d = Dirs(self)
            self.bundle(d, version=version, ledger=_ledger_text(S1))
            self.assertEqual(self.check(d), "delivery_record_missing", version)
            self.assertIsNone(d.today().supplement_ml)

    def test_a_record_saying_the_ledger_was_not_saved_withholds(self):
        """The relaunch case: no failure note reached disk, the record did."""
        d = Dirs(self)
        self.bundle(d, ledger=_ledger_text(S1), rec=record(saved=False))
        self.assertEqual(self.check(d), "ledger_write_failed")
        self.assertIsNone(d.today().supplement_ml)

    def test_a_ledger_with_fewer_rows_than_recorded_withholds(self):
        d = Dirs(self)
        self.bundle(d, ledger=_ledger_text(S1), rec=record(rows=1, uncertain=1))
        self.assertEqual(self.check(d), "ledger_disagrees_record")
        self.assertIsNone(d.today().supplement_ml)

    def test_task_water_taken_from_an_empty_ledger_withholds(self):
        """1 mL of task water cannot come from a ledger with no task rows."""
        d = Dirs(self)
        self.bundle(d, ledger=_ledger_text(S1),
                    rec=record(task_from_ledger=True))
        self.assertEqual(self.check(d), "ledger_disagrees_summary")
        self.assertIsNone(d.today().supplement_ml)

    def test_a_ledger_that_cannot_be_opened_withholds_at_any_version(self):
        for version in (15, 18):
            d = Dirs(self)
            folder = self.bundle(d, version=version)
            os.makedirs(os.path.join(folder, "task", f"deliveries_{S1}.csv"))
            self.assertEqual(self.check(d), "ledger_unreadable", version)
            self.assertIsNone(d.today().supplement_ml)

    def test_an_empty_or_wrong_header_ledger_is_not_an_empty_ledger(self):
        for text in ("", "not,a,ledger\n", "# deliveries\n"):
            d = Dirs(self)
            self.bundle(d, ledger=text)
            self.assertEqual(self.check(d), "ledger_unreadable", repr(text))
            self.assertIsNone(d.today().supplement_ml)

    def test_a_failed_ledger_write_note_withholds_without_a_record(self):
        """Only a recording without ``delivery_record`` falls back to notes;
        with one, a write that recovered before Stop is complete."""
        d = Dirs(self)
        self.bundle(d, version=15, ledger=_ledger_text(S1),
                    notes=["deliveries write failed (deliveries_x.csv) - not on disk"])
        self.assertEqual(self.check(d), "ledger_write_failed")
        self.assertIsNone(d.today().supplement_ml)

    def test_a_ledger_behind_the_summary_withholds(self):
        d = Dirs(self)
        self.bundle(d, ledger=_ledger_text(S1), manual_pulses=1)
        self.assertEqual(self.check(d), "ledger_behind_summary")
        self.assertIsNone(d.today().supplement_ml)

    def test_an_unreadable_ledger_withholds(self):
        d = Dirs(self)
        self.bundle(d, ledger="not,a,ledger\n1,2,3\n")
        self.assertIn("ledger_unreadable", self.check(d))
        self.assertIsNone(d.today().supplement_ml)

    def test_stop_withholds_when_a_file_of_this_session_was_not_saved(self):
        d = Dirs(self)
        folder = self.bundle(d, ledger=_ledger_text(S1))
        stub = TestStopLine().stub(d, folder=folder)
        stub._write_errors = {"deliveries": "disk full"}
        text = TestStopLine.run_it(None, stub, d)
        self.assertIn("supplement not shown", text)


class TestValuesThatAreNotNumbers(unittest.TestCase):
    """NaN and infinity are never a volume (review C-05)."""

    def test_nan_task_water_is_unknown_not_zero(self):
        row = {"session_id": "a", "animal": "600", "date": DAY,
               "task_reward_ml": "nan", "reward_type": "sucrose_10pct"}
        out = dw.day_water("600", DAY, [row], None, 8)
        self.assertIsNone(out.supplement_ml)

    def test_infinite_supplement_cell_is_unreadable(self):
        out = dw.day_water("600", DAY, [], {"supp_water_ml": "inf"}, 8)
        self.assertIsNone(out.supplement_ml)
        self.assertNotIn("~0.00", out.short_text())

    def test_the_daily_table_rejects_nan_and_inf(self):
        from tmaze.core.records import daily_log
        for bad in ("nan", "inf", "-inf"):
            errors = daily_log.validate_entry(
                {"animal_id": "600", "date": DAY, "supp_water_ml": bad})
            self.assertTrue(any("finite" in e for e in errors), (bad, errors))


class TestWaterTimesOnly(unittest.TestCase):
    """DC11b-WATER-TIMES option B: water given at clock times with no volume
    gives a reason, never the times and never a number."""

    def test_times_with_no_method_or_volume_withhold(self):
        out = dw.day_water("600", DAY, [], {"water_on": "17:30",
                                            "water_off": "18:00"}, 8)
        self.assertIsNone(out.supplement_ml)
        text = "\n".join(out.display_lines()) + out.short_text()
        self.assertIn("on/off times without a volume", text)
        for clock in ("17:30", "18:00"):
            self.assertNotIn(clock, text)

    def test_times_with_a_measured_volume_are_fine(self):
        out = dw.day_water("600", DAY, [], {"water_on": "17:30",
                                            "bottle_water_ml": "3"}, 8)
        self.assertEqual(out.supplement_ml, 5.0)


class TestCorrectionsEverywhere(unittest.TestCase):
    """A confirmed correction moves the known water in the Dashboard, the
    Daily table and the trend, not only the supplement (review C-03)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.corr = os.path.join(self.tmp.name, "identity_corrections.csv")
        ic.append_event({"session_id": S1, "status": ic.CONFIRMED,
                         "original_animal": "600", "corrected_animal": "601",
                         "operator": "RJ", "evidence": "cage card"},
                        path=self.corr)
        self.rows = [{"session_id": S1, "animal": "600", "date": DAY,
                      "task_reward_ml": "3.0", "reward_type": "sucrose_10pct"}]

    def test_daily_table_cells_follow_the_correction(self):
        from tmaze.core.records import dashboard
        corr = ic.load(self.corr)
        for rat, ml in (("600", 0.0), ("601", 3.0)):
            day = dashboard.registry_rows_for(self.rows, rat, DAY, corr)
            self.assertEqual(dashboard.collect_water(None, day)["task"], ml)

    def test_the_trend_follows_the_correction(self):
        from tmaze.core.records import daily_log, dashboard
        corr = ic.load(self.corr)
        log = daily_log.DailyLog([])
        got = {rat: dashboard.water_ml_trend(log, self.rows, rat, DAY,
                                             corrections=corr)
               for rat in ("600", "601")}
        self.assertEqual(got["601"], [{"date": DAY, "total_ml": 3.0}])
        # The moved session is no observation of 600 any more.
        self.assertEqual(got["600"], [])

    def test_a_correction_gives_no_other_rat_a_false_zero_day(self):
        """Review C round 2 P1: 602 had nothing that day and stays unplotted."""
        from tmaze.core.records import daily_log, dashboard
        rows = self.rows + [{"session_id": S2, "animal": "600", "date": DAY,
                             "task_reward_ml": "2.1",
                             "reward_type": "sucrose_10pct"}]
        corr = ic.load(self.corr)
        log = daily_log.DailyLog([])
        got = {rat: dashboard.water_ml_trend(log, rows, rat, DAY,
                                             corrections=corr)
               for rat in ("600", "601", "602")}
        self.assertEqual(got["600"], [{"date": DAY, "total_ml": 2.1}])
        self.assertEqual(got["601"], [{"date": DAY, "total_ml": 3.0}])
        self.assertEqual(got["602"], [])

    def test_unusable_corrections_never_fall_back_to_the_original_rat(self):
        """Review C round 2 P1: the Daily cells and the trend say the figure is
        unavailable instead of crediting the moved session to 600 again."""
        from types import SimpleNamespace
        from unittest import mock
        from tmaze.core.records import daily_log
        from tmaze.ui import records_manager
        with open(self.corr, "a", encoding="utf-8") as fh:
            fh.write("<<<<<<< merge marker\n")
        import types
        stub = SimpleNamespace(registry_rows=self.rows, daily_rows=[],
                               daily=daily_log.DailyLog([]), saved_roster=[],
                               _daily_key=None, on_disk_sessions=None,
                               ignored_sessions=set())
        for name in ("_corrections_state", "_corrections", "_history_water",
                     "_normalizer", "_roster_target"):
            setattr(stub, name, types.MethodType(
                getattr(records_manager.RecordsManager, name), stub))
        with mock.patch.object(ic, "default_path", return_value=self.corr):
            cell = records_manager.RecordsManager._history_water_cell(
                stub, {"animal_id": "600", "date": DAY}, "task_ml")
            trend = records_manager.RecordsManager._water_trend(
                stub, "600", DAY, DAY)
        self.assertEqual(cell, "?")
        self.assertIsNone(trend)


class TestNoCompetingFigure(unittest.TestCase):
    """The per-session shortfall is not called a supplement (review C-04)."""

    def test_cap_note_and_summary_say_this_session_only(self):
        from tmaze.core.phase3 import session_cap
        text = session_cap.format_water_target(
            {"daily_water_ml": 8.0, "earned_ml": 0.07, "fraction": 0.009,
             "supplement_ml": 7.93})
        self.assertIn("this session only", text)
        self.assertNotIn("supplement", text)


class TestProcedureLine(unittest.TestCase):
    """Session detail names the frozen procedure and this session's own
    changes, or says they were not recorded (review P1)."""

    def test_plan_lines(self):
        from tmaze.core.session import session_registry, settings_used
        v = settings_used.PLAN_VERSION
        self.assertEqual(session_registry._plan_lines(None), (None, None))
        self.assertEqual(session_registry._plan_lines(
            {"schema_version": v, "procedure": "guided", "edits": {},
             "initial_schedule": {"probe_enabled": True}}), ("guided", "none"))
        self.assertEqual(session_registry._plan_lines(
            {"schema_version": v, "procedure": "guided",
             "edits": {"cap.max_trials": 80},
             "initial_schedule": {"probe_enabled": False}}),
            ("guided", "cap.max_trials=80; probe off"))

    def test_detail_line(self):
        from tmaze.core.session import session_detail
        text = "\n".join(session_detail.metrics_lines({}))
        self.assertIn("Procedure: not recorded   session edits: not recorded",
                      text)
        text = "\n".join(session_detail.metrics_lines(
            {"procedure": "guided", "session_edits": "probe off"}))
        self.assertIn("Procedure: guided   session edits: probe off", text)


class TestCorrectionCommitMessage(unittest.TestCase):
    def test_a_correction_only_commit_is_not_called_unlogged(self):
        from tmaze.core.records import records_git
        msg = records_git.build_message(
            [], ["records/animal/identity_corrections.csv"])
        self.assertNotIn("without change-log entries", msg)
        self.assertIn("Append-only logs (each line names its operator): "
                      "identity_corrections.csv", msg)


class TestPerSessionEvidence(unittest.TestCase):
    """Registry v10: each session's own earned-in-window line, never pooled and
    never a verdict (docs/decisions/0310, 0313)."""

    BLOCK = {"benchmark": {"earned": 105, "minutes": 45}, "window_s": 2700.0,
             "observed_s": 2700.0, "window_complete": True, "earned": 98,
             "complete": True, "missing": [], "earned_not_sent": 0}

    def rows(self, **extra):
        from tmaze.core.session import session_registry
        d = Dirs(self)
        make(d.root, S1, 1000.0)
        make(d.root, S2, 1000.0)
        # S2 carries a progression block; S1 (an older bundle) does not.
        import json
        path = os.path.join(d.root, S2, "summary", f"session_summary_{S2}.json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["progression"] = extra.get("block", self.BLOCK)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        rows, _ = session_registry.build(d.root)
        return {r["session_id"]: r for r in rows}

    def test_the_column_follows_the_delivery_columns(self):
        from tmaze.core.session import session_registry
        cols = list(session_registry.REGISTRY_COLUMNS)
        self.assertEqual(cols[cols.index("uncertain_deliveries") + 1],
                         "earned_in_window")

    def test_each_session_keeps_its_own_line_and_old_ones_stay_blank(self):
        got = self.rows()
        self.assertIsNone(got[S1]["earned_in_window"])
        self.assertIn("98 in 45:00 observed", got[S2]["earned_in_window"])
        self.assertIn("saved benchmark", got[S2]["earned_in_window"])
        for word in ("reached", "passed", "advance", "ready"):
            self.assertNotIn(word, got[S2]["earned_in_window"].lower())

    def test_an_unreadable_block_is_named_not_dropped(self):
        got = self.rows(block={"benchmark": {"earned": 1}})
        self.assertEqual(got[S2]["earned_in_window"],
                         "unreadable progression block")

    def test_the_session_detail_shows_the_line_and_the_flags(self):
        from tmaze.core.session import session_detail
        row = {"session_id": S2, "earned_in_window": "98 in 45:00 observed",
               "session_mode": "rules", "history_flag": "repeats:x:2",
               "unknown_deliveries": 1, "uncertain_deliveries": 0}
        text = "\n".join(session_detail.metrics_lines(row))
        self.assertIn("Earned in window: 98 in 45:00 observed", text)
        self.assertIn("history: repeats:x:2", text)
        self.assertIn("unknown-volume deliveries 1", text)

    def test_commit_records_lists_the_corrections_file(self):
        from tmaze.core.records import records_git
        self.assertIn("records/animal/identity_corrections.csv",
                      records_git.RECORDS_FILES)

    def test_the_session_detail_names_an_incomplete_delivery_record(self):
        """Review C round 2 P1: a flagged ledger is not shown as clean."""
        from tmaze.core.session import session_detail
        text = "\n".join(session_detail.metrics_lines(
            {"uncertain_deliveries": 0, "delivery_check": "ledger_missing"}))
        self.assertIn("delivery record: INCOMPLETE (ledger_missing)", text)
        text = "\n".join(session_detail.metrics_lines(
            {"uncertain_deliveries": 0, "delivery_check": ""}))
        self.assertIn("delivery record: no problem found", text)
        text = "\n".join(session_detail.metrics_lines({}))
        self.assertIn("delivery record: not checked", text)


class TestReadFailures(unittest.TestCase):
    """Review C round 2: a file or folder that exists but cannot be used
    withholds the estimate; one that is genuinely absent follows its rule."""

    def setUp(self):
        self.d = Dirs(self)
        make(self.d.root, S1, 4200.0)
        make(self.d.root, S2, 2100.0)

    def daily(self, header_supp="supp_water_ml"):
        from tmaze.core.records import daily_log
        fields = [header_supp if f == "supp_water_ml" else f
                  for f in daily_log.FIELDS]
        row = {f: "" for f in fields}
        row.update({"animal_id": "600", "date": DAY, header_supp: "0.5"})
        with open(self.d.daily, "w", encoding="utf-8", newline="") as fh:
            fh.write(f"# schema_version={daily_log.SCHEMA_VERSION}\n")
            fh.write(",".join(fields) + "\n")
            fh.write(",".join(row[f] for f in fields) + "\n")

    def test_control_gives_1_20(self):
        self.daily()
        self.assertEqual(self.d.today().supplement_ml, 1.2)

    def test_a_folder_that_fails_after_the_first_listing_is_not_empty(self):
        """The scan lists each folder once; a second listing cannot turn the
        day's sessions into "none" (was 7.50 mL)."""
        from unittest import mock
        self.daily()
        real = os.listdir
        calls = {}

        def flaky(path="."):
            key = os.path.normcase(os.path.abspath(path))
            calls[key] = calls.get(key, 0) + 1
            if key == os.path.normcase(os.path.abspath(self.d.root)) \
                    and calls[key] > 1:
                raise PermissionError("share dropped")
            return real(path)
        with mock.patch("os.listdir", flaky):
            out = self.d.today()
        self.assertEqual(out.supplement_ml, 1.2)

    def test_a_folder_whose_only_listing_fails_withholds(self):
        from unittest import mock
        self.daily()
        real = os.listdir

        def broken(path="."):
            if os.path.normcase(os.path.abspath(path)) == \
                    os.path.normcase(os.path.abspath(self.d.root)):
                raise PermissionError("share dropped")
            return real(path)
        with mock.patch("os.listdir", broken):
            out = self.d.today()
        self.assertIsNone(out.supplement_ml)
        self.assertIn("could not be listed", out.explain())

    def test_a_renamed_daily_column_withholds_instead_of_losing_water(self):
        self.daily(header_supp="supp_water_mL")
        out = self.d.today()
        self.assertIsNone(out.supplement_ml)
        self.assertIn("daily table", out.explain())

    def test_an_absent_daily_table_means_nothing_recorded(self):
        self.assertEqual(self.d.today().supplement_ml, 1.7)

    def ignore_file(self, text):
        path = os.path.join(self.d.tmp.name, "session_ignore.json")
        if text is not None:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        return path

    def today_with_ignore_file(self, path):
        from unittest import mock
        from tmaze.core.records import session_ignore
        with mock.patch.object(session_ignore, "default_ignore_path",
                               return_value=path):
            return today_water.today(
                "600", DAY, daily_path=self.d.daily,
                corrections_path=self.d.corr, target_ml=8, roots=[self.d.root])

    def test_an_exclusion_list_excludes(self):
        path = self.ignore_file('{"ignore": ["%s"]}' % S2)
        self.assertEqual(self.today_with_ignore_file(path).supplement_ml, 3.8)

    def test_an_unusable_exclusion_list_withholds(self):
        for text in ("{not json", '{"ignore": "S2"}', "[]"):
            out = self.today_with_ignore_file(self.ignore_file(text))
            self.assertIsNone(out.supplement_ml, text)
            self.assertIn("exclusion list", out.explain())

    def test_an_absent_exclusion_list_excludes_nothing(self):
        out = self.today_with_ignore_file(self.ignore_file(None))
        self.assertEqual(out.supplement_ml, 1.7)


class TestUnreadableSessionFolder(unittest.TestCase):
    """Final review FINAL-WATER-SCAN: a session folder of the day that cannot
    be read withholds the estimate (was 5.40 mL with no gap, expected 1.20)."""

    def setUp(self):
        self.d = Dirs(self)
        self.archive = os.path.join(self.d.tmp.name, "archive")
        os.makedirs(self.archive)
        self.old = make(self.archive, S1, 4200.0)
        self.new = make(self.d.root, S2, 2100.0)
        write_daily(self.d.daily, supp_water_ml="0.5")
        self.roots = [self.d.root, self.archive]

    def today(self, **kw):
        return self.d.today(roots=self.roots, **kw)

    def drop_manifest(self, folder, sid):
        path = os.path.join(folder, f"session_{sid}.json")
        os.rename(path, path + ".away")
        return lambda: os.rename(path + ".away", path)

    def test_control_gives_1_20(self):
        self.assertEqual(self.today().supplement_ml, 1.2)

    def test_a_missing_manifest_withholds_and_names_the_session(self):
        self.drop_manifest(self.old, S1)
        out = self.today(include_dirs=[self.new])
        self.assertEqual(out.task_ml, 2.1)
        self.assertIsNone(out.supplement_ml)
        self.assertIn(S1, out.explain())
        self.assertIn("is missing", out.explain())

    def test_stop_cannot_treat_inaccessible_manifest_metadata_as_absence(self):
        from unittest import mock

        manifest = os.path.join(self.new, f"session_{S2}.json")
        real_stat, real_isfile = os.stat, os.path.isfile

        def denied(path, *args, **kwargs):
            if path == manifest:
                raise PermissionError("metadata inaccessible")
            return real_stat(path, *args, **kwargs)

        # Windows Python 3.13 uses a native isfile probe, not Python's stat.
        with mock.patch("os.stat", denied), mock.patch(
                "os.path.isfile", lambda path: path != manifest and real_isfile(path)):
            self.assertIn(S2, self.today().explain())
            out = self.today(include_dirs=[self.new])
        self.assertIn(S2, out.explain())
        self.assertIsNone(out.supplement_ml)
        self.assertEqual(out.task_ml, 4.2)

    def test_malformed_manifest_withholds_until_a_readable_copy_is_found(self):
        with open(os.path.join(self.old, f"session_{S1}.json"), "w") as f:
            f.write('{"test":')
        out = self.today()
        self.assertIsNone(out.supplement_ml)
        self.assertIn(S1, out.explain())
        self.assertEqual(out.task_ml, 2.1)
        self.assertIsNone(self.today(include_dirs=[self.old]).supplement_ml)
        self.assertEqual(self.today(ignore=[S1]).supplement_ml, 5.4)
        make(self.d.root, S1, 4200.0)
        self.roots.reverse()  # Broken copy first; count the good one once.
        self.assertEqual(self.today().supplement_ml, 1.2)

    def test_a_folder_that_cannot_be_opened_withholds(self):
        from unittest import mock
        from tmaze.core.session import session_registry
        real_listdir, real_is_bundle = os.listdir, session_registry.is_bundle
        blocked = os.path.normcase(os.path.abspath(self.old))

        def listdir(path="."):
            if os.path.normcase(os.path.abspath(path)) == blocked:
                raise PermissionError("access denied")
            return real_listdir(path)

        def is_bundle(path):
            return (os.path.normcase(os.path.abspath(path)) != blocked
                    and real_is_bundle(path))
        with mock.patch("os.listdir", listdir), \
                mock.patch.object(session_registry, "is_bundle", is_bundle):
            out = self.today()
        self.assertIsNone(out.supplement_ml)
        self.assertIn("could not be opened", out.explain())

    def test_recovery_after_relaunch_gives_the_figure_again(self):
        restore = self.drop_manifest(self.old, S1)
        self.assertIsNone(self.today().supplement_ml)
        restore()
        self.assertEqual(self.today().supplement_ml, 1.2)

    def test_a_failed_start_is_still_left_out_without_a_gap(self):
        from tmaze.core.session import recording_layout
        self.drop_manifest(self.old, S1)
        open(os.path.join(self.old, recording_layout.START_FAILED), "w").close()
        out = self.today()
        self.assertEqual((out.task_ml, out.supplement_ml), (2.1, 5.4))

    def test_an_excluded_session_is_left_out_without_a_gap(self):
        self.drop_manifest(self.old, S1)
        self.assertEqual(self.today(ignore={S1}).supplement_ml, 5.4)

    def test_a_readable_copy_in_another_root_counts(self):
        copy = make(self.d.root, S1, 4200.0)
        self.drop_manifest(self.old, S1)
        self.assertTrue(os.path.isdir(copy))
        self.assertEqual(self.today().supplement_ml, 1.2)

    def test_other_days_and_other_folders_are_not_gaps(self):
        os.makedirs(os.path.join(self.d.root, "600_20261216_090000"))
        os.makedirs(os.path.join(self.d.root, "_led_fiducial"))
        open(os.path.join(self.d.root, "600_20261217_140000"), "w").close()
        self.assertEqual(self.today().supplement_ml, 1.2)

    def test_stop_and_records_manager_both_withhold(self):
        self.drop_manifest(self.old, S1)
        stop_case = TestStopLine()
        stop = stop_case.run_it(stop_case.stub(self.d, folder=self.new), self.d,
                                roots=self.roots)
        self.assertNotIn("supplement still to give", stop)
        self.assertIn("today 2.60 mL known; supplement not shown", stop)
        rm = TestRecordsManagerDay()
        dash = rm.run_it(rm.stub(self.d), self.d, roots=self.roots)
        self.assertIsNone(dash.supplement_ml)


class TestBadVolumes(unittest.TestCase):
    """Review C round 2: a present volume that is not a finite, non-negative
    number is a gap, even beside good task water."""

    def row(self, task="0.070", manual="0.070"):
        return {"session_id": "a", "animal": "600", "date": DAY,
                "task_reward_ml": task, "manual_reward_ml": manual,
                "reward_type": "sucrose_10pct", "session_mode": "rules"}

    def test_control_7_86(self):
        out = dw.day_water("600", DAY, [self.row()], None, 8)
        self.assertEqual(out.supplement_ml, 7.86)

    def test_bad_manual_volume_beside_good_task_water_withholds(self):
        for bad in ("nan", "inf", "-0.07", "lots"):
            out = dw.day_water("600", DAY, [self.row(manual=bad)], None, 8)
            self.assertIsNone(out.supplement_ml, bad)
            self.assertIn("hand-given water of session a is unknown",
                          "\n".join(out.display_lines()))

    def test_negative_task_volume_withholds(self):
        out = dw.day_water("600", DAY, [self.row(task="-0.07")], None, 8)
        self.assertIsNone(out.supplement_ml)

    def test_a_blank_manual_cell_on_an_old_session_is_still_nothing(self):
        out = dw.day_water("600", DAY, [self.row(manual="")], None, 8)
        self.assertEqual(out.supplement_ml, 7.93)


class TestOneFolderList(unittest.TestCase):
    """Review C round 2: Stop and the Records Manager read the same folders:
    the scan folder, the rig's write folder and the archives (owner,
    2026-12-17)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.join(self.tmp.name, "rig")
        self.write = os.path.join(base, "phase3_recordings")
        self.scan = os.path.join(self.tmp.name, "picked")
        self.archive = os.path.join(self.tmp.name, "archive")
        for p in (self.write, self.scan, self.archive):
            os.makedirs(p)
        cfg = os.path.join(self.tmp.name, "recordings_roots.json")
        import json
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "primary": self.scan,
                       "archives": [self.archive]}, fh)
        from pathlib import Path
        from unittest import mock
        from tmaze import paths
        for patcher in (
                mock.patch.object(paths, "recordings_roots_config_path",
                                  return_value=Path(cfg)),
                mock.patch.object(paths, "recordings_base_pref",
                                  return_value=None),
                mock.patch.dict(os.environ, {"TMAZE_RECORDINGS_DIR": base}),
                mock.patch.dict(os.environ, {}, clear=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("TMAZE_RECORDINGS_ARCHIVES", None)
        self.daily = os.path.join(self.tmp.name, "daily_log.csv")
        self.corr = os.path.join(self.tmp.name, "identity_corrections.csv")

    def test_the_list_is_scan_folder_then_write_folder_then_archives(self):
        from tmaze import paths
        got = [os.path.normcase(str(p)) for p in paths.phase3_recordings_roots()]
        self.assertEqual(got, [os.path.normcase(p) for p in
                               (self.scan, self.write, self.archive)])

    def test_stop_and_records_manager_agree_with_split_folders(self):
        """Was Stop 1.70 mL, Records Manager 3.80 mL."""
        from types import SimpleNamespace
        from unittest import mock
        from tmaze.core.records import daily_log
        from tmaze.ui import records_manager
        from tmaze.ui.session_controller import SessionControlView
        make(self.scan, S1, 4200.0)
        folder = make(self.write, S2, 2100.0)
        roster = SimpleNamespace(normalize=lambda a: a,
                                 daily_water_ml=lambda a: 8.0)
        stop_stub = SimpleNamespace(
            _manifest=SimpleNamespace(animal="600"), _session_date=DAY,
            _session_bench=False, _session_dir=folder, _mode="phase3",
            _write_errors={}, _current_registry=lambda mode=None: roster)
        saved = [{"id": "600", "daily_water_ml": 8.0}]
        rm_stub = SimpleNamespace(
            saved_roster=saved, animals_path=None,
            registry_rows=[], daily_path=self.daily,
            daily=daily_log.DailyLog([]),
            _roster_target=lambda aid, roster=None: 8.0,
            _owned_now=lambda aid: True)
        from tmaze.core.records import animals
        with mock.patch.object(animals, "load_records_for_write", return_value=saved), \
                mock.patch.object(today_water.daily_log, "default_daily_log_path",
                                  return_value=self.daily), \
                mock.patch.object(today_water.identity_corrections,
                                  "default_path", return_value=self.corr), \
                mock.patch.object(today_water, "_load_ignored",
                                  return_value=(set(), "")):
            stop = SessionControlView._work_out_today_water(stop_stub)
            dash = records_manager.RecordsManager._day_water(rm_stub, "600", DAY)
        self.assertIn("~1.70 mL", stop)
        self.assertEqual(dash.supplement_ml, 1.7)


class TestRepeatSessionNote(unittest.TestCase):
    def test_the_note_points_to_the_combined_daily_figure(self):
        """Review C round 2 P1: the earlier water is already in today's figure;
        the operator is not told to add it again."""
        from tmaze.core.session import session_start
        text = session_start.earlier_session_note(
            [session_start.EarlierSession(
                session_id=S1, animal="600", date=DAY, trials=40,
                water_ul=2800.0, probe_on=True, before_restart_ul=None)],
            animal="600", date=DAY)
        self.assertIn("limit starts fresh", text)
        self.assertNotIn("add the earlier water", text)
        self.assertIn("already includes", text)


if __name__ == "__main__":
    unittest.main()
