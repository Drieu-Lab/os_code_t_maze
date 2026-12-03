"""
test_rig_log.py - headless tests for the rig-wide notes log.

Covers the pure ``rig_log`` core (docs/decisions/0235): add / edit / resolve /
reopen / delete, readable unique ids, the period a note applies to (backdating,
open-ended notes, whole-day end dates, mixed offset-aware and naive stamps),
filtering by animal, the JSON Lines round trip with a corrupt tail, the strict
save-path reader, and the editable category list. Pure stdlib; no Tk.

Run from host/:  python -m unittest tests.test_rig_log
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import tempfile
import unittest

from tmaze.core.records import RecordsFileError, file_mtime
from tmaze.core.records import rig_log
from tmaze.core.records.rig_log import (
    DEFAULT_CATEGORIES, STATUS_OPEN, STATUS_RESOLVED, RigLog, applies_to,
    categories_with, load, load_categories, load_for_write, parse_jsonl,
    parse_time, save, save_categories)

T0 = "2026-12-01T09:00:00"


def _log_with_one(**kw) -> tuple:
    log = RigLog()
    args = dict(category="bug", operator="RJ", created_iso=T0)
    args.update(kw)
    note = log.add("left solenoid drips", **args)
    return log, note


class TestAddAndIds(unittest.TestCase):
    def test_defaults(self):
        _, n = _log_with_one()
        self.assertEqual(n.status, STATUS_OPEN)
        self.assertEqual(n.effective_from, T0)
        self.assertIsNone(n.effective_to)
        self.assertEqual(n.animals, [])
        self.assertTrue(n.is_bug())

    def test_ids_are_readable_and_unique_within_a_second(self):
        log, a = _log_with_one()
        b = log.add("second", category="bug", operator="RJ", created_iso=T0)
        c = log.add("third", category="bug", operator="RJ", created_iso=T0)
        self.assertEqual(a.id, "rn-20261201-090000")
        self.assertEqual(b.id, "rn-20261201-090000-2")
        self.assertEqual(c.id, "rn-20261201-090000-3")

    def test_rejects_empty_category_bad_date_and_inverted_period(self):
        log = RigLog()
        with self.assertRaises(ValueError):
            log.add("x", category=" ", operator="RJ", created_iso=T0)
        with self.assertRaises(ValueError):
            log.add("x", category="bug", operator="RJ", created_iso=T0,
                    effective_from="last monday")
        with self.assertRaises(ValueError):
            log.add("x", category="bug", operator="RJ", created_iso=T0,
                    effective_from="2026-12-02", effective_to="2026-12-01")
        self.assertEqual(len(log), 0)

    def test_animals_are_cleaned_and_deduplicated(self):
        _, n = _log_with_one(animals=[" 600", "600", "", "601"])
        self.assertEqual(n.animals, ["600", "601"])
        _, n = _log_with_one(animals="600; 602")
        self.assertEqual(n.animals, ["600", "602"])


class TestResolveReopenEdit(unittest.TestCase):
    def test_resolve_ends_the_period_and_reopen_clears_it(self):
        log, n = _log_with_one()
        log.resolve(n.id, resolved_iso="2026-12-03T10:00:00", resolved_by="CD")
        self.assertEqual(n.status, STATUS_RESOLVED)
        self.assertEqual(n.effective_to, "2026-12-03T10:00:00")
        self.assertEqual(n.resolved_by, "CD")
        log.reopen(n.id)
        self.assertEqual(n.status, STATUS_OPEN)
        self.assertIsNone(n.effective_to)
        self.assertIsNone(n.resolved_iso)

    def test_resolve_keeps_an_end_set_by_hand_and_reopen_keeps_it(self):
        log, n = _log_with_one(effective_to="2026-12-02")
        log.resolve(n.id, resolved_iso="2026-12-05T10:00:00", resolved_by="CD")
        self.assertEqual(n.effective_to, "2026-12-02")
        log.reopen(n.id)
        self.assertEqual(n.effective_to, "2026-12-02")

    def test_editing_the_end_after_resolve_makes_it_a_human_end(self):
        log, n = _log_with_one()
        log.resolve(n.id, resolved_iso="2026-12-03T10:00:00", resolved_by="CD")
        log.edit(n.id, edited_iso="2026-12-04T08:00:00",
                 effective_to="2026-12-02")
        log.reopen(n.id)
        self.assertEqual(n.effective_to, "2026-12-02")

    def test_edit_changes_only_given_fields_and_validates(self):
        log, n = _log_with_one()
        log.edit(n.id, edited_iso="2026-12-02T08:00:00", text="fixed seal")
        self.assertEqual(n.text, "fixed seal")
        self.assertEqual(n.category, "bug")
        self.assertEqual(n.edited_iso, "2026-12-02T08:00:00")
        with self.assertRaises(ValueError):
            log.edit(n.id, edited_iso="x", effective_to="2026-11-01")
        self.assertIsNone(n.effective_to)
        log.edit(n.id, edited_iso="y", effective_to="2026-12-05")
        log.edit(n.id, edited_iso="z", clear_end=True)
        self.assertIsNone(n.effective_to)

    def test_missing_ids(self):
        log = RigLog()
        self.assertIsNone(log.edit("nope", edited_iso="x", text="a"))
        self.assertIsNone(log.resolve("nope", resolved_iso=T0, resolved_by=""))
        self.assertIsNone(log.reopen("nope"))
        self.assertFalse(log.delete("nope"))

    def test_delete(self):
        log, n = _log_with_one()
        self.assertTrue(log.delete(n.id))
        self.assertEqual(len(log), 0)


class TestAppliesTo(unittest.TestCase):
    def test_open_note_applies_from_its_start_onward(self):
        _, n = _log_with_one()
        self.assertFalse(applies_to(n, "2026-11-30T10:00:00",
                                    "2026-11-30T11:00:00", "600"))
        self.assertTrue(applies_to(n, "2026-12-01T08:30:00",
                                   "2026-12-01T09:30:00", "600"))
        self.assertTrue(applies_to(n, "2027-01-15T10:00:00", None, "600"))

    def test_backdated_note_reaches_earlier_sessions(self):
        _, n = _log_with_one(created_iso="2026-12-04T17:00:00",
                             effective_from="2026-11-30")
        self.assertTrue(applies_to(n, "2026-11-30T10:00:00",
                                   "2026-11-30T11:00:00", "601"))

    def test_date_only_end_includes_the_whole_day(self):
        _, n = _log_with_one(effective_to="2026-12-02")
        self.assertTrue(applies_to(n, "2026-12-02T18:00:00",
                                   "2026-12-02T19:00:00", "600"))
        self.assertFalse(applies_to(n, "2026-12-03T00:30:00",
                                    "2026-12-03T01:00:00", "600"))

    def test_resolved_note_stops_applying_after_the_fix(self):
        log, n = _log_with_one()
        log.resolve(n.id, resolved_iso="2026-12-02T12:00:00", resolved_by="CD")
        self.assertTrue(applies_to(n, "2026-12-02T11:00:00",
                                   "2026-12-02T12:30:00", "600"))
        self.assertFalse(applies_to(n, "2026-12-02T13:00:00",
                                    "2026-12-02T14:00:00", "600"))

    def test_animal_scope(self):
        _, n = _log_with_one(animals=["601"])
        self.assertTrue(applies_to(n, "2026-12-02T10:00:00", None, "601"))
        self.assertFalse(applies_to(n, "2026-12-02T10:00:00", None, "600"))
        _, everyone = _log_with_one()
        self.assertTrue(applies_to(everyone, "2026-12-02T10:00:00", None,
                                   "602"))

    def test_offset_aware_and_naive_stamps_compare(self):
        local = dt.datetime(2026, 12, 2, 10, 0).astimezone()
        _, n = _log_with_one(effective_from=local.isoformat(),
                             created_iso=local.isoformat())
        self.assertTrue(applies_to(n, "2026-12-02T10:30:00", None, "600"))
        self.assertFalse(applies_to(n, "2026-12-02T09:30:00",
                                    "2026-12-02T09:45:00", "600"))

    def test_unparseable_session_time_never_matches(self):
        _, n = _log_with_one()
        self.assertFalse(applies_to(n, "not a time", None, "600"))

    def test_for_session_orders_oldest_first(self):
        log = RigLog()
        log.add("b", category="bug", operator="", created_iso="2026-12-02")
        log.add("a", category="environment", operator="",
                created_iso="2026-12-01")
        hits = log.for_session("2026-12-03T10:00:00", None, "600")
        self.assertEqual([h.text for h in hits], ["a", "b"])

    def test_parse_time_bare_date(self):
        self.assertEqual(parse_time("2026-12-01"), dt.datetime(2026, 12, 1))
        self.assertEqual(parse_time("2026-12-01", end_of_day=True),
                         dt.datetime.combine(dt.date(2026, 12, 1),
                                             dt.time.max))
        self.assertIsNone(parse_time(""))


class TestFilter(unittest.TestCase):
    def setUp(self):
        self.log = RigLog()
        self.bug = self.log.add("drip", category="bug", operator="",
                                created_iso="2026-12-01T09:00:00")
        self.env = self.log.add("bedding", category="environment",
                                operator="", created_iso="2026-12-02T09:00:00",
                                animals=["600"])
        self.log.resolve(self.bug.id, resolved_iso="2026-12-02T08:00:00",
                         resolved_by="")

    def test_by_category_status_animal_and_newest_first(self):
        self.assertEqual(self.log.filter(category="BUG"), [self.bug])
        self.assertEqual(self.log.filter(status=STATUS_OPEN), [self.env])
        self.assertEqual(self.log.filter(status=STATUS_RESOLVED), [self.bug])
        self.assertEqual(self.log.filter(animal="601"), [self.bug])
        self.assertEqual(self.log.filter(), [self.env, self.bug])

    def test_by_date_range(self):
        self.assertEqual(self.log.filter(start="2026-12-03", end="2026-12-04"),
                         [self.env])
        self.assertEqual(self.log.filter(end="2026-12-01"), [self.bug])


class TestFileRoundTrip(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="test_rig_log_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "records", "rig", "rig_log.jsonl")

    def test_save_load_round_trip(self):
        log, n = _log_with_one(animals=["600"], session_id="600_20261201_0900")
        log.resolve(n.id, resolved_iso="2026-12-02T08:00:00", resolved_by="CD")
        save(log, self.path)
        back = load(self.path)
        self.assertEqual([x.as_dict() for x in back.notes()],
                         [x.as_dict() for x in log.notes()])
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.loads(fh.readline()),
                             {"schema_version": rig_log.SCHEMA_VERSION})

    def test_corrupt_tail_and_duplicate_ids_are_skipped(self):
        log, _ = _log_with_one()
        text = log.render_jsonl()
        text += text.splitlines()[1] + "\n" + '{"id": "rn-x", "categ'
        back, version = parse_jsonl(text)
        self.assertEqual(len(back), 1)
        self.assertEqual(version, rig_log.SCHEMA_VERSION)

    def test_missing_file(self):
        self.assertEqual(len(load(self.path)), 0)
        self.assertEqual(len(load_for_write(self.path)), 0)

    def test_newer_schema_is_refused_for_write(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write('{"schema_version": 99}\n')
        with self.assertRaises(RecordsFileError):
            load_for_write(self.path)

    def test_undecodable_file_is_refused_for_write(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "wb") as fh:
            fh.write(b"\xff\xfe\x00bad")
        self.assertEqual(len(load(self.path)), 0)
        with self.assertRaises(RecordsFileError):
            load_for_write(self.path)

    def test_save_refuses_when_the_file_changed_since_read(self):
        log, _ = _log_with_one()
        save(log, self.path)
        seen = file_mtime(self.path)
        os.utime(self.path, ns=(seen + 10**9, seen + 10**9))
        with self.assertRaises(RecordsFileError):
            save(log, self.path, expect_mtime=seen)

    def test_changes_for_the_change_log(self):
        log, n = _log_with_one()
        before = parse_jsonl(log.render_jsonl())[0]
        log.resolve(n.id, resolved_iso="2026-12-02T08:00:00", resolved_by="CD")
        new = log.add("bedding", category="environment", operator="CD",
                      created_iso="2026-12-02T09:00:00")
        got = rig_log.changes(before, log)
        self.assertIn((n.id, "status", "open", "resolved"), got)
        self.assertIn((n.id, "effective_to", "", "2026-12-02T08:00:00"), got)
        self.assertIn((new.id, "(row)", "", "added"), got)
        self.assertIn((new.id, "text", "", "bedding"), got)
        self.assertEqual(rig_log.changes(log, log), [])

    def test_add_and_save_writes_the_note_and_the_change_log(self):
        cl = os.path.join(self.dir, "records_changes.csv")
        _, n0 = _log_with_one()
        save(RigLog([n0]), self.path)
        n = rig_log.add_and_save(
            "speaker loose", category="rig_hardware", operator="CD",
            source="experiment_control", created_iso="2026-12-03T10:00:00",
            path=self.path, changelog_path=cl, session_id="600_x",
            animals=["600"])
        back = load(self.path)
        self.assertEqual([x.id for x in back.notes()], [n0.id, n.id])
        self.assertEqual(back.get(n.id).session_id, "600_x")
        with open(cl, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn(f"experiment_control,rig_log.jsonl,{n.id},(row),,added",
                      text)
        self.assertNotIn(n0.id, text)

    def test_add_and_save_bad_input_writes_nothing(self):
        cl = os.path.join(self.dir, "records_changes.csv")
        with self.assertRaises(ValueError):
            rig_log.add_and_save("x", category="", operator="CD", source="s",
                                 created_iso=T0, path=self.path,
                                 changelog_path=cl)
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(cl))

    def test_flat_rows_are_strings(self):
        log, n = _log_with_one(animals=["600", "601"])
        row = log.flat_rows()[0]
        self.assertEqual(row["id"], n.id)
        self.assertEqual(row["animals"], "600;601")
        self.assertEqual(row["effective_to"], "")
        self.assertTrue(all(isinstance(v, str) for v in row.values()))


class TestDisplay(unittest.TestCase):
    def test_table_row_for_an_open_note(self):
        _, n = _log_with_one(animals=["600", "601"])
        self.assertEqual(rig_log.table_row(n),
                         ("open", "bug", "2026-12-01 09:00 -> now",
                          "600, 601", "left solenoid drips", "RJ"))
        self.assertTrue(rig_log.is_open_bug(n))

    def test_resolved_note_long_text_and_all_rats(self):
        log, n = _log_with_one(effective_from="2026-11-30")
        log.edit(n.id, edited_iso="x", text="a" * 100)
        log.resolve(n.id, resolved_iso="2026-12-02T08:05:30", resolved_by="CD")
        row = rig_log.table_row(n)
        self.assertEqual(row[2], "2026-11-30 -> 2026-12-02 08:05")
        self.assertEqual(row[3], "all")
        self.assertTrue(row[4].endswith("...") and len(row[4]) == 83)
        self.assertFalse(rig_log.is_open_bug(n))

    def test_multiline_text_shows_first_line(self):
        _, n = _log_with_one()
        n.text = "first\nsecond"
        self.assertEqual(rig_log.table_row(n)[4], "first...")


class TestCategories(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="test_rig_cats_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "rig_log_categories.json")

    def test_defaults_when_missing_or_malformed(self):
        self.assertEqual(load_categories(self.path), DEFAULT_CATEGORIES)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("[1, 2")
        self.assertEqual(load_categories(self.path), DEFAULT_CATEGORIES)

    def test_save_load_dedups_and_refuses_empty(self):
        save_categories(["bug", " Bug ", "cage change", ""], self.path)
        self.assertEqual(load_categories(self.path), ["bug", "cage change"])
        with self.assertRaises(ValueError):
            save_categories(["", " "], self.path)

    def test_removed_category_still_listed_when_used(self):
        log, _ = _log_with_one(category="old_kind")
        self.assertEqual(categories_with(["bug"], log), ["bug", "old_kind"])


if __name__ == "__main__":
    unittest.main()
