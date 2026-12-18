"""
test_animals.py - headless tests for the canonical animal-id registry.

Covers the pure ``animals`` core (docs/decisions/0075): loose normalization
(case / spaces / punctuation), aliases, the ``available`` flag that distinguishes
an empty registry from a known id, and the tolerant load of a missing / malformed
file. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_animals
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

import json

from tmaze.core.records import (
    RecordsFileError, changed_since, file_mtime, stamp_files)
from tmaze.core.records.animals import (
    ANIMALS_SCHEMA_VERSION, AnimalRegistry, animals_json_path,
    KNOWN_FIELDS, ROSTER_FORM_FIELDS, active_ids, apply_roster_edit,
    carry_hidden_fields, load_records,
    load_records_for_write, load_registry, normalize_records, parse_registry,
    resources_root, roster_problem, validate_records, write_records)

_SAMPLE = (
    '{"schema_version": 1, "animals": ['
    '{"id": "600", "aliases": ["Rat 600"]},'
    '{"id": "601", "aliases": ["Rat 601"]},'
    '{"id": "602"}]}'
)


class TestNormalize(unittest.TestCase):
    def setUp(self):
        self.reg = parse_registry(_SAMPLE)

    def test_exact_id(self):
        self.assertEqual(self.reg.normalize("600"), "600")

    def test_loose_match_spaces_and_case(self):
        self.assertEqual(self.reg.normalize("  Rat 600 "), "600")
        self.assertEqual(self.reg.normalize("rat600"), "600")

    def test_alias_maps_to_canonical(self):
        self.assertEqual(self.reg.normalize("RAT 601"), "601")

    def test_unknown_is_none(self):
        self.assertIsNone(self.reg.normalize("6000"))
        self.assertIsNone(self.reg.normalize("60O"))   # letter O typo

    def test_blank_is_none(self):
        self.assertIsNone(self.reg.normalize(""))
        self.assertIsNone(self.reg.normalize("   "))

    def test_is_known(self):
        self.assertTrue(self.reg.is_known("602"))
        self.assertFalse(self.reg.is_known("999"))

    def test_ids_in_order(self):
        self.assertEqual(self.reg.ids(), ["600", "601", "602"])

    def test_available(self):
        self.assertTrue(self.reg.available)


class TestTolerantParse(unittest.TestCase):
    def test_empty_registry_unavailable(self):
        reg = AnimalRegistry()
        self.assertFalse(reg.available)
        self.assertIsNone(reg.normalize("600"))
        self.assertEqual(len(reg), 0)

    def test_malformed_json_is_empty(self):
        self.assertFalse(parse_registry("not json {").available)

    def test_non_dict_is_empty(self):
        self.assertFalse(parse_registry("[1, 2, 3]").available)

    def test_missing_animals_list_is_empty(self):
        self.assertFalse(parse_registry('{"schema_version": 1}').available)

    def test_skips_dupes_and_blank_ids(self):
        reg = parse_registry(
            '{"animals": [{"id": "600"}, {"id": "600"}, {"id": ""}, {"id": "601"}]}')
        self.assertEqual(reg.ids(), ["600", "601"])


class TestLoad(unittest.TestCase):
    def test_missing_file_is_unavailable(self):
        with tempfile.TemporaryDirectory() as d:
            reg = load_registry(os.path.join(d, "absent.json"))
        self.assertFalse(reg.available)

    def test_round_trip_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)
            reg = load_registry(path)
        self.assertEqual(reg.normalize("Rat 601"), "601")
        self.assertEqual(reg.normalize(" 602 "), "602")


class TestResolver(unittest.TestCase):
    def test_env_override(self):
        prev = os.environ.get("OS_CODE_T_MAZE_RESOURCES")
        os.environ["OS_CODE_T_MAZE_RESOURCES"] = os.path.join("X", "res")
        try:
            self.assertEqual(resources_root(), os.path.join("X", "res"))
            self.assertTrue(animals_json_path().endswith(
                os.path.join("records", "animal", "animals.json")))
        finally:
            if prev is None:
                del os.environ["OS_CODE_T_MAZE_RESOURCES"]
            else:
                os.environ["OS_CODE_T_MAZE_RESOURCES"] = prev


class TestRosterEditing(unittest.TestCase):
    def test_normalize_trims_and_dedups_aliases(self):
        recs = normalize_records([
            {"id": " 600 ", "aliases": ["Rat 600", "Rat 600", " ", "R600"]},
            {"id": "", "aliases": ["x"]},                     # dropped (blank id)
            {"id": "601"},                                     # no aliases key
        ])
        v5 = {"cohort": "", "active": True, "implanted": False,
              "tracker_profile": None, "task_preset": "", "experimenter": ""}
        self.assertEqual(recs, [
            {"id": "600", "aliases": ["Rat 600", "R600"], "date_of_birth": "",
             "high_tone_is_left": None, "daily_water_ml": None, "reward_ul": None,
             **v5},
            {"id": "601", "aliases": [], "date_of_birth": "",
             "high_tone_is_left": None, "daily_water_ml": None, "reward_ul": None,
             **v5},
        ])

    def test_validate_ok(self):
        self.assertEqual(validate_records(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]), [])

    def test_validate_blank_id(self):
        errs = validate_records([{"id": ""}])
        self.assertTrue(any("blank id" in e for e in errs))

    def test_validate_duplicate_and_ambiguous_ids(self):
        self.assertTrue(any("Duplicate" in e
                            for e in validate_records([{"id": "600"},
                                                       {"id": "600"}])))
        self.assertTrue(any("Ambiguous" in e
                            for e in validate_records([{"id": "600"},
                                                       {"id": "6 0 0"}])))

    def test_validate_alias_collision(self):
        errs = validate_records([{"id": "600", "aliases": ["601"]},
                                 {"id": "601"}])
        self.assertTrue(any("collides" in e for e in errs))

    def test_write_records_roundtrip_and_preserves_schema(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)
            write_records([{"id": "600", "aliases": ["Rat 600", "Kalmia"]},
                           {"id": "700", "aliases": []}], path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            recs = load_records(path)
            # A round-tripped file still loads as a working registry.
            normalized = load_registry(path).normalize("Kalmia")
        # A write always produces a current-layout file (ADR-0161): the v1
        # sample is upgraded, and its stock note refreshed to describe v2.
        self.assertEqual(doc["schema_version"], ANIMALS_SCHEMA_VERSION)
        self.assertIn("date_of_birth", doc["_schema"]["note"])
        self.assertEqual([r["id"] for r in recs], ["600", "700"])
        self.assertIn("Kalmia", recs[0]["aliases"])
        self.assertEqual(normalized, "600")

    def test_write_records_rejects_invalid_without_writing(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with self.assertRaises(ValueError):
                write_records([{"id": "600"}, {"id": "600"}], path)
            self.assertFalse(os.path.exists(path))

    def test_write_records_defaults_schema_when_absent(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            write_records([{"id": "600"}], path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        self.assertIn("_schema", doc)
        self.assertEqual(doc["schema_version"], ANIMALS_SCHEMA_VERSION)

    def test_write_records_keeps_a_hand_edited_note(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"_schema": {"note": "our lab's own wording"},
                           "schema_version": 1, "animals": []}, fh)
            write_records([{"id": "600"}], path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
        self.assertEqual(doc["_schema"]["note"], "our lab's own wording")
        self.assertEqual(doc["schema_version"], ANIMALS_SCHEMA_VERSION)

    def test_write_records_stale_mtime_is_refused(self):
        # ADR-0155: a roster changed on disk since it was loaded is not
        # overwritten; the caller must reload and re-apply.
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            write_records([{"id": "600"}], path)
            seen = file_mtime(path)
            write_records([{"id": "600"}, {"id": "601"}], path)
            os.utime(path, ns=(seen + 1_000_000_000, seen + 1_000_000_000))
            with self.assertRaises(RecordsFileError):
                write_records([{"id": "602"}], path, expect_mtime=seen)
            self.assertEqual([r["id"] for r in load_records(path)],
                             ["600", "601"])
            write_records([{"id": "602"}], path, expect_mtime=file_mtime(path))
            self.assertEqual([r["id"] for r in load_records(path)], ["602"])


class TestArmStamps(unittest.TestCase):
    """stamp_files / changed_since: the files read at arm (ADR-0248)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="test_arm_stamps_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "animals.json")
        missing = os.path.join(self.dir, "absent.csv")
        write_records([{"id": "600"}], self.path)
        self.stamps = stamp_files({"animals.json": self.path,
                                   "absent.csv": missing})

    def _bump(self, path):
        t = os.stat(path).st_mtime_ns + 1_000_000_000
        os.utime(path, ns=(t, t))

    def test_unchanged_files_report_nothing(self):
        self.assertEqual(changed_since(self.stamps), [])

    def test_edited_file_is_reported(self):
        write_records([{"id": "600"}, {"id": "601"}], self.path)
        self._bump(self.path)
        self.assertEqual(changed_since(self.stamps), ["animals.json"])

    def test_resaved_file_with_the_same_bytes_is_not_reported(self):
        write_records([{"id": "600"}], self.path)
        self._bump(self.path)
        self.assertEqual(changed_since(self.stamps), [])

    def test_deleted_file_is_reported(self):
        os.remove(self.path)
        self.assertEqual(changed_since(self.stamps), ["animals.json"])

    def test_file_created_after_arm_is_reported(self):
        with open(os.path.join(self.dir, "absent.csv"), "w") as fh:
            fh.write("x\n")
        self.assertEqual(changed_since(self.stamps), ["absent.csv"])


class TestDateOfBirth(unittest.TestCase):
    """Schema v2 (ADR-0161): an optional per-animal date_of_birth."""

    def setUp(self):
        self.reg = AnimalRegistry([
            {"id": "600", "aliases": ["Rat 600"], "date_of_birth": "2026-01-15"},
            {"id": "601", "aliases": []},                      # v1-style entry
            {"id": "602", "date_of_birth": ""},                # not recorded
        ])

    def test_date_of_birth_lookup_by_id_or_alias(self):
        self.assertEqual(self.reg.date_of_birth("600"), "2026-01-15")
        self.assertEqual(self.reg.date_of_birth("Rat 600"), "2026-01-15")
        self.assertIsNone(self.reg.date_of_birth("601"))
        self.assertIsNone(self.reg.date_of_birth("602"))
        self.assertIsNone(self.reg.date_of_birth("999"))

    def test_age_days(self):
        import datetime as dt
        self.assertEqual(self.reg.age_days("600", "2026-08-01"), 198)
        self.assertEqual(self.reg.age_days("600", dt.date(2026, 1, 15)), 0)
        self.assertEqual(self.reg.age_days("600", "2026-01-10"), -5)  # data error
        self.assertIsNone(self.reg.age_days("601", "2026-08-01"))
        self.assertIsNone(self.reg.age_days("600", "not a date"))

    def test_validate_dob_blank_ok_bad_or_future_rejected(self):
        import datetime as dt
        today = dt.date(2026, 9, 11)
        self.assertEqual(validate_records(
            [{"id": "600", "date_of_birth": ""},
             {"id": "601", "date_of_birth": "2026-01-15"}], today=today), [])
        errs = validate_records([{"id": "600", "date_of_birth": "15/01/2026"}],
                                today=today)
        self.assertTrue(any("YYYY-MM-DD" in e for e in errs))
        errs = validate_records([{"id": "600", "date_of_birth": "2026-09-12"}],
                                today=today)
        self.assertTrue(any("future" in e for e in errs))

    def test_roundtrip_keeps_dob_and_v1_file_loads(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)                               # v1: no dob
            recs = load_records(path)
            self.assertEqual(recs[0]["date_of_birth"], "")
            recs[0]["date_of_birth"] = "2026-01-15"
            write_records(recs, path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            self.assertEqual(doc["animals"][0]["date_of_birth"], "2026-01-15")
            self.assertEqual(doc["animals"][1]["date_of_birth"], "")
            self.assertEqual(load_registry(path).date_of_birth("Rat 600"),
                             "2026-01-15")


class TestHighToneMapping(unittest.TestCase):
    """Schema v3 (ADR-0186): an optional tri-state per-animal high_tone_is_left."""

    def setUp(self):
        self.reg = AnimalRegistry([
            {"id": "600", "aliases": ["Rat 600"], "high_tone_is_left": True},
            {"id": "601", "high_tone_is_left": False},
            {"id": "602", "high_tone_is_left": None},          # explicit unset
            {"id": "603"},                                     # v2-style: no field
        ])

    def test_lookup_by_id_or_alias(self):
        self.assertIs(self.reg.high_tone_is_left("600"), True)
        self.assertIs(self.reg.high_tone_is_left("Rat 600"), True)
        self.assertIs(self.reg.high_tone_is_left("601"), False)

    def test_unset_and_unknown_are_none(self):
        # None (unset) must be distinguishable from False (HIGH means RIGHT).
        self.assertIsNone(self.reg.high_tone_is_left("602"))
        self.assertIsNone(self.reg.high_tone_is_left("603"))
        self.assertIsNone(self.reg.high_tone_is_left("999"))

    def test_normalize_coerces_tri_state(self):
        recs = normalize_records([
            {"id": "600", "high_tone_is_left": True},
            {"id": "601", "high_tone_is_left": False},
            {"id": "602", "high_tone_is_left": ""},            # blank -> unset
            {"id": "603"},                                     # missing -> unset
        ])
        self.assertEqual([r["high_tone_is_left"] for r in recs],
                         [True, False, None, None])

    def test_validate_rejects_non_bool_mapping(self):
        # A hand-edit typo like the string "true" survives normalize and must be
        # flagged rather than silently dropped.
        errs = validate_records([{"id": "600", "high_tone_is_left": "true"}])
        self.assertTrue(any("high_tone_is_left" in e for e in errs))
        # true / false / blank are all accepted.
        self.assertEqual(validate_records([
            {"id": "600", "high_tone_is_left": True},
            {"id": "601", "high_tone_is_left": False},
            {"id": "602"}]), [])

    def test_roundtrip_keeps_mapping_and_older_file_loads(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)                               # v1: no field
            recs = load_records(path)
            self.assertIsNone(recs[0]["high_tone_is_left"])
            recs[0]["high_tone_is_left"] = True
            recs[1]["high_tone_is_left"] = False
            write_records(recs, path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            self.assertIs(doc["animals"][0]["high_tone_is_left"], True)
            self.assertIs(doc["animals"][1]["high_tone_is_left"], False)
            self.assertIsNone(doc["animals"][2]["high_tone_is_left"])
            self.assertEqual(doc["schema_version"], ANIMALS_SCHEMA_VERSION)
            self.assertIs(load_registry(path).high_tone_is_left("Rat 600"), True)


class TestWaterBudget(unittest.TestCase):
    """Schema v4 (ADR-0191): optional per-animal daily_water_ml + reward_ul."""

    def setUp(self):
        self.reg = AnimalRegistry([
            {"id": "600", "aliases": ["Rat 600"], "daily_water_ml": 8,
             "reward_ul": 70},
            {"id": "601", "daily_water_ml": None, "reward_ul": 65.5},
            {"id": "602", "daily_water_ml": "", "reward_ul": 0},   # both unset
            {"id": "603"},                                          # v3-style
        ])

    def test_lookup_by_id_or_alias(self):
        self.assertEqual(self.reg.daily_water_ml("Rat 600"), 8.0)
        self.assertEqual(self.reg.reward_ul("600"), 70.0)
        self.assertIsNone(self.reg.daily_water_ml("601"))
        self.assertEqual(self.reg.reward_ul("601"), 65.5)

    def test_unset_zero_and_unknown_are_none(self):
        self.assertIsNone(self.reg.daily_water_ml("602"))
        self.assertIsNone(self.reg.reward_ul("602"))       # 0 is not a volume
        self.assertIsNone(self.reg.daily_water_ml("603"))
        self.assertIsNone(self.reg.reward_ul("603"))
        self.assertIsNone(self.reg.daily_water_ml("999"))

    def test_normalize_coerces_numbers(self):
        recs = normalize_records([
            {"id": "600", "daily_water_ml": 8, "reward_ul": "70"},
            {"id": "601", "daily_water_ml": "", "reward_ul": None},
            {"id": "602"},
        ])
        self.assertEqual((recs[0]["daily_water_ml"], recs[0]["reward_ul"]), (8.0, 70.0))
        self.assertEqual((recs[1]["daily_water_ml"], recs[1]["reward_ul"]), (None, None))
        self.assertEqual((recs[2]["daily_water_ml"], recs[2]["reward_ul"]), (None, None))

    def test_validate_rejects_bad_numbers(self):
        errs = validate_records(normalize_records(
            [{"id": "600", "daily_water_ml": "eight"}]))
        self.assertTrue(any("daily_water_ml" in e for e in errs))
        errs = validate_records(normalize_records([{"id": "600", "reward_ul": -5}]))
        self.assertTrue(any("reward_ul" in e for e in errs))
        errs = validate_records(normalize_records([{"id": "600", "daily_water_ml": 0}]))
        self.assertTrue(any("daily_water_ml" in e for e in errs))
        errs = validate_records(normalize_records([{"id": "600", "reward_ul": True}]))
        self.assertTrue(any("reward_ul" in e for e in errs))
        # Positive numbers / blank are accepted.
        self.assertEqual(validate_records(normalize_records([
            {"id": "600", "daily_water_ml": 8.0, "reward_ul": 70},
            {"id": "601"}])), [])

    def test_roundtrip_and_older_file_loads(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)                               # v1: no field
            recs = load_records(path)
            self.assertIsNone(recs[0]["daily_water_ml"])
            self.assertIsNone(recs[0]["reward_ul"])
            recs[0]["daily_water_ml"] = 8
            recs[1]["reward_ul"] = 70
            write_records(recs, path)
            with open(path, "r", encoding="utf-8") as fh:
                doc = json.load(fh)
            self.assertEqual(doc["animals"][0]["daily_water_ml"], 8.0)
            self.assertIsNone(doc["animals"][0]["reward_ul"])
            self.assertEqual(doc["animals"][1]["reward_ul"], 70.0)
            self.assertEqual(doc["schema_version"], ANIMALS_SCHEMA_VERSION)
            self.assertEqual(load_registry(path).daily_water_ml("Rat 600"), 8.0)
            with self.assertRaises(ValueError):
                recs[0]["daily_water_ml"] = "eight"
                write_records(recs, path)


class TestLoadRecordsForWrite(unittest.TestCase):
    """The strict roster reader that guards the Save path against clobbering a
    present-but-corrupt animals.json (#12)."""

    def test_absent_file_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(
                load_records_for_write(os.path.join(d, "absent.json")), [])

    def test_valid_empty_roster_is_readable(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"schema_version": 1, "animals": []}')
            self.assertEqual(load_records_for_write(path), [])

    def test_present_valid_file_reads_records(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE)
            recs = load_records_for_write(path)
        self.assertEqual([r["id"] for r in recs], ["600", "601", "602"])

    def test_present_but_invalid_json_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{ this is not valid json")
            with self.assertRaises(RecordsFileError):
                load_records_for_write(path)

    def test_present_but_wrong_structure_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"not_animals": 1}')
            with self.assertRaises(RecordsFileError):
                load_records_for_write(path)


# A v5-shaped roster (the fields WP-1D will add) as an older writer sees it.
_V5_SAMPLE = {
    "_schema": {"note": "hand note"},
    "schema_version": 5,
    "animals": [
        {"id": "600", "aliases": ["Rat 600"], "date_of_birth": "2026-01-15",
         "high_tone_is_left": True, "daily_water_ml": 8.0, "reward_ul": 70.0,
         "cohort": "cohort1", "active": False, "implanted": True,
         "tracker_profile": None, "future": {"nested": [1, 2]}},
        {"id": "701", "aliases": [], "cohort": "cohort2", "active": True},
    ],
}


class TestUnknownKeyPassthrough(unittest.TestCase):
    """The writer keeps per-animal keys it does not know (ADR-0242), so older
    code saving the Roster never deletes fields a newer schema added."""

    def _write_sample(self, d, doc=_V5_SAMPLE):
        path = os.path.join(d, "animals.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return path

    def _read(self, path):
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def test_unknown_keys_written_and_read_back_intact(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            write_records([{"id": "600", "cohort": "cohort1", "active": False,
                            "implanted": False, "tracker_profile": "maze_v2",
                            "future": {"nested": [1, 2]}}], path)
            rec = load_records(path)[0]
            self.assertEqual(rec["cohort"], "cohort1")
            self.assertIs(rec["active"], False)
            self.assertIs(rec["implanted"], False)
            self.assertEqual(rec["tracker_profile"], "maze_v2")
            self.assertEqual(rec["future"], {"nested": [1, 2]})

    def test_v5_file_roundtrip_keeps_every_field(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_sample(d)
            write_records(load_records(path), path)
            doc = self._read(path)
        self.assertEqual(doc["animals"], [
            dict(_V5_SAMPLE["animals"][0], task_preset="", experimenter=""),
            {"id": "701", "aliases": [], "date_of_birth": "",
             "high_tone_is_left": None, "daily_water_ml": None,
             "reward_ul": None, "cohort": "cohort2", "active": True,
             "implanted": False, "tracker_profile": None, "task_preset": "",
             "experimenter": ""}])
        self.assertEqual(doc["_schema"], {"note": "hand note"})

    def test_known_fields_still_coerced_and_validated(self):
        recs = normalize_records([{"id": " 600 ", "reward_ul": "70",
                                   "cohort": "c1"}])
        self.assertEqual(recs[0]["id"], "600")
        self.assertEqual(recs[0]["reward_ul"], 70.0)
        self.assertEqual(recs[0]["cohort"], "c1")
        with tempfile.TemporaryDirectory() as d:
            path = self._write_sample(d)
            with self.assertRaises(ValueError):
                write_records([{"id": "600", "reward_ul": -1, "cohort": "c1"}],
                              path)
            self.assertEqual(self._read(path), _V5_SAMPLE)    # untouched

    def test_carry_hidden_fields_on_edit(self):
        old = load_records_from(_V5_SAMPLE)[0]
        edited = normalize_records([{"id": "600", "aliases": ["Rat 600"],
                                     "reward_ul": 65, "cohort": "c1",
                                     "active": True}])[0]
        merged = carry_hidden_fields(old, edited)
        self.assertEqual(merged["reward_ul"], 65.0)            # edit wins
        self.assertIsNone(merged["daily_water_ml"])            # not resurrected
        self.assertEqual(merged["cohort"], "c1")               # on the form
        self.assertIs(merged["active"], True)
        self.assertIs(merged["implanted"], True)               # not on the form
        self.assertEqual(merged["future"], {"nested": [1, 2]})
        self.assertNotIn("future", edited)                     # input unchanged

    def test_v5_file_through_v4_style_writer_keeps_fields(self):
        # Code without the v5 fields (KNOWN_FIELDS patched back to the v4 set)
        # still writes them back unchanged: the WP-1D0 guarantee.
        from unittest import mock
        from tmaze.core.records import animals as A
        v4_known = KNOWN_FIELDS[:6]
        with mock.patch.object(A, "KNOWN_FIELDS", v4_known), \
                mock.patch.object(A, "V5_DEFAULTS", {}), \
                mock.patch.object(A, "V6_DEFAULTS", {}), \
                mock.patch.object(A, "V7_DEFAULTS", {}), \
                mock.patch.object(A, "ANIMALS_SCHEMA_VERSION", 4), \
                tempfile.TemporaryDirectory() as d:
            path = self._write_sample(d)
            write_records(load_records(path), path)
            doc = self._read(path)
        self.assertEqual(doc["animals"][0], _V5_SAMPLE["animals"][0])
        self.assertEqual(doc["schema_version"], 5)

    def test_newer_schema_version_is_not_lowered(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._write_sample(d, dict(_V5_SAMPLE, schema_version=7))
            write_records(load_records(path), path)
            self.assertEqual(self._read(path)["schema_version"], 7)

    def test_older_or_garbage_version_stamps_current(self):
        for old in (1, 3, ANIMALS_SCHEMA_VERSION, "9", True, None):
            with tempfile.TemporaryDirectory() as d:
                path = self._write_sample(
                    d, {"schema_version": old, "animals": [{"id": "600"}]})
                write_records(load_records(path), path)
                self.assertEqual(self._read(path)["schema_version"],
                                 ANIMALS_SCHEMA_VERSION, msg=repr(old))


class TestSchemaV5(unittest.TestCase):
    """cohort / active + the reserved ephys fields (ADR-0242 part 2)."""

    def test_v4_file_gets_defaults_and_is_written_as_current(self):
        doc = {"schema_version": 4, "animals": [
            {"id": "600", "aliases": ["Rat 600"], "reward_ul": 70.0}]}
        rec = load_records_from(doc)[0]
        self.assertEqual(rec["cohort"], "")
        self.assertIs(rec["active"], True)
        self.assertIs(rec["implanted"], False)
        self.assertIsNone(rec["tracker_profile"])
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            write_records(load_records(path), path)
            with open(path, "r", encoding="utf-8") as fh:
                out = json.load(fh)
        self.assertEqual(out["schema_version"], ANIMALS_SCHEMA_VERSION)
        self.assertIn("cohort", out["_schema"]["note"])

    def test_v4_stock_note_is_refreshed(self):
        from tmaze.core.records.animals import _V4_NOTE
        doc = {"_schema": {"note": _V4_NOTE}, "schema_version": 4,
               "animals": [{"id": "600"}]}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            write_records(load_records(path), path)
            with open(path, "r", encoding="utf-8") as fh:
                out = json.load(fh)
        self.assertIn("active = false marks a retired rat", out["_schema"]["note"])

    def test_normalize_coerces_blanks_and_trims(self):
        rec = normalize_records([{"id": "600", "cohort": " cohort1 ",
                                  "active": "", "tracker_profile": ""}])[0]
        self.assertEqual(rec["cohort"], "cohort1")
        self.assertIs(rec["active"], True)
        self.assertIsNone(rec["tracker_profile"])

    def test_validate_rejects_wrong_types(self):
        for bad in ({"active": "false"}, {"active": 0}, {"implanted": "yes"},
                    {"cohort": 1}, {"tracker_profile": 3}):
            errs = validate_records(normalize_records([dict(id="600", **bad)]))
            self.assertTrue(errs, msg=repr(bad))
        self.assertEqual(validate_records(normalize_records([
            {"id": "600", "cohort": "cohort1", "active": False,
             "implanted": True, "tracker_profile": "tether_v1"}])), [])

    def test_registry_retired_and_cohort(self):
        reg = AnimalRegistry(normalize_records([
            {"id": "600", "aliases": ["Rat 600"], "cohort": "cohort1",
             "active": False},
            {"id": "701", "cohort": "cohort2"}]))
        self.assertTrue(reg.is_retired("Rat 600"))
        self.assertFalse(reg.is_retired("701"))
        self.assertFalse(reg.is_retired("999"))                # unknown
        self.assertEqual(reg.normalize("rat 600"), "600")      # still resolves
        self.assertEqual(reg.ids(), ["600", "701"])
        self.assertEqual(reg.cohort("600"), "cohort1")
        self.assertEqual(reg.cohort("999"), "")

    def test_hand_typed_text_false_counts_as_retired(self):
        records = normalize_records([
            {"id": "600", "active": "false"}, {"id": "601", "active": "true"},
            {"id": "602"}, {"id": "603", "active": 0}])
        self.assertTrue(AnimalRegistry(records).is_retired("600"))
        self.assertFalse(AnimalRegistry(records).is_retired("601"))
        self.assertTrue(AnimalRegistry(records).is_retired("603"))
        self.assertEqual(active_ids(records), ["601", "602"])
        self.assertTrue(validate_records(records))       # still refused on save

    def test_active_ids(self):
        roster = normalize_records([
            {"id": "600", "active": False}, {"id": "601"}, {"id": "701"}])
        self.assertEqual(active_ids(roster), ["601", "701"])
        self.assertEqual(active_ids(roster, show_retired=True),
                         ["600", "601", "701"])


class TestSchemaV6(unittest.TestCase):
    """task_preset: the rat's cued preset by name (ADR-0274)."""

    def _roundtrip(self, doc):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            reg = load_registry(path)
            write_records(load_records(path), path)
            with open(path, "r", encoding="utf-8") as fh:
                return reg, json.load(fh)

    def test_v5_file_loads_with_no_preset_and_is_written_as_current(self):
        reg, out = self._roundtrip(_V5_SAMPLE)
        self.assertEqual(reg.task_preset("600"), "")
        self.assertEqual(reg.task_preset("701"), "")
        self.assertEqual(reg.cohort("701"), "cohort2")         # rest unchanged
        self.assertIs(reg.high_tone_is_left("600"), True)
        self.assertEqual(out["schema_version"], ANIMALS_SCHEMA_VERSION)
        self.assertEqual([a["task_preset"] for a in out["animals"]], ["", ""])

    def test_registry_reads_the_cell(self):
        reg = AnimalRegistry(normalize_records([
            {"id": "700", "aliases": ["Rat 700"], "task_preset": " template_tones "},
            {"id": "600"}]))
        self.assertEqual(reg.task_preset("rat 700"), "template_tones")
        self.assertEqual(reg.task_preset("600"), "")
        self.assertEqual(reg.task_preset("999"), "")           # unknown rat

    def test_a_number_in_the_cell_names_a_preset(self):
        # A hand-typed 700 must not be read as "no preset" (review of WP-4M5a).
        recs = normalize_records([{"id": "700", "task_preset": 700}])
        self.assertEqual(recs[0]["task_preset"], "700")
        self.assertEqual(validate_records(recs), [])
        self.assertEqual(AnimalRegistry(recs).task_preset("700"), "700")
        raw = AnimalRegistry([{"id": "700", "task_preset": 700}])
        self.assertEqual(raw.task_preset("700"), "700")

    def test_any_other_non_blank_cell_still_names_a_preset(self):
        # Never silently "no preset": the odd name is refused at arm instead.
        for odd, text in ((700.5, "700.5"), (True, "True"),
                          (["template_tones"], "['template_tones']")):
            reg = AnimalRegistry(normalize_records(
                [{"id": "700", "task_preset": odd}]))
            self.assertEqual(reg.task_preset("700"), text, msg=repr(odd))

    def test_validate_rejects_non_text(self):
        for bad in (7.5, True, ["template_tones"], {"name": "x"}):
            errs = validate_records(normalize_records(
                [{"id": "700", "task_preset": bad}]))
            self.assertTrue(any("task_preset" in e for e in errs), msg=repr(bad))
        self.assertEqual(validate_records(normalize_records(
            [{"id": "700", "task_preset": "700"}, {"id": "701"}])), [])

    def test_v5_stock_note_is_refreshed(self):
        from tmaze.core.records.animals import _V5_NOTE
        _, out = self._roundtrip({"_schema": {"note": _V5_NOTE},
                                  "schema_version": 5,
                                  "animals": [{"id": "600"}]})
        self.assertIn("task_preset", out["_schema"]["note"])

    def test_v6_file_through_v5_style_writer_keeps_the_cell(self):
        # Code without the v6 field still writes it back (ADR-0242).
        from unittest import mock
        from tmaze.core.records import animals as A
        v5_known = tuple(k for k in KNOWN_FIELDS if k != "task_preset")
        doc = {"schema_version": 6, "animals": [
            {"id": "700", "aliases": [], "task_preset": "template_tones"}]}
        with mock.patch.object(A, "KNOWN_FIELDS", v5_known), \
                mock.patch.object(A, "V6_DEFAULTS", {}), \
                mock.patch.object(A, "V7_DEFAULTS", {}), \
                mock.patch.object(A, "ANIMALS_SCHEMA_VERSION", 5):
            _, out = self._roundtrip(doc)
        self.assertEqual(out["animals"][0]["task_preset"], "template_tones")
        self.assertEqual(out["schema_version"], 6)

    def test_roster_form_edits_the_cell(self):
        # The Roster form shows the cell (docs/decisions/0275): what the form
        # says wins, blank included.
        self.assertIn("task_preset", ROSTER_FORM_FIELDS)
        roster = normalize_records([{"id": "700", "task_preset": "700"}])
        form = normalize_records([{"id": "700", "aliases": ["Rat 700"],
                                   "cohort": "cohort2",
                                   "task_preset": "template_tones"}])[0]
        rec = apply_roster_edit(roster, form)[0]
        self.assertEqual(rec["task_preset"], "template_tones")
        self.assertEqual(rec["cohort"], "cohort2")
        cleared = normalize_records([{"id": "700", "task_preset": ""}])[0]
        self.assertEqual(apply_roster_edit(roster, cleared)[0]["task_preset"],
                         "")


class TestSchemaV7(unittest.TestCase):
    """experimenter: the initials of the rat's experimenter (ADR-0319)."""

    def _roundtrip(self, doc):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "animals.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            reg = load_registry(path)
            write_records(load_records(path), path)
            with open(path, "r", encoding="utf-8") as fh:
                return reg, json.load(fh)

    def test_v6_file_loads_unassigned_and_is_written_as_v7(self):
        reg, out = self._roundtrip({"schema_version": 6, "animals": [
            {"id": "600", "task_preset": "700"}]})
        self.assertEqual(reg.experimenter("600"), "")
        self.assertEqual(reg.task_preset("600"), "700")
        self.assertEqual(out["schema_version"], 7)
        self.assertEqual(out["animals"][0]["experimenter"], "")

    def test_registry_reads_the_cell_through_aliases(self):
        reg = AnimalRegistry(normalize_records([
            {"id": "700", "aliases": ["Rat 700"], "experimenter": " GY "},
            {"id": "600"}]))
        self.assertEqual(reg.experimenter("rat 700"), "GY")
        self.assertEqual(reg.experimenter("600"), "")
        self.assertEqual(reg.experimenter("999"), "")

    def test_validate_rejects_non_text(self):
        for bad in (7, True, ["GY"]):
            errs = validate_records(normalize_records(
                [{"id": "700", "experimenter": bad}]))
            self.assertTrue(any("experimenter" in e for e in errs), msg=repr(bad))
        self.assertEqual(validate_records(normalize_records(
            [{"id": "700", "experimenter": "GY"}, {"id": "701"}])), [])

    def test_v6_stock_note_is_refreshed(self):
        from tmaze.core.records.animals import _V6_NOTE
        _, out = self._roundtrip({"_schema": {"note": _V6_NOTE},
                                  "schema_version": 6,
                                  "animals": [{"id": "600"}]})
        self.assertIn("experimenter", out["_schema"]["note"])

    def test_v7_file_through_v6_style_writer_keeps_the_cell(self):
        # Rolling the code back must not delete assignments (ADR-0242).
        from unittest import mock
        from tmaze.core.records import animals as A
        v6_known = tuple(k for k in KNOWN_FIELDS if k != "experimenter")
        doc = {"schema_version": 7, "animals": [
            {"id": "700", "aliases": [], "experimenter": "GY"}]}
        with mock.patch.object(A, "KNOWN_FIELDS", v6_known), \
                mock.patch.object(A, "V7_DEFAULTS", {}), \
                mock.patch.object(A, "ANIMALS_SCHEMA_VERSION", 6):
            _, out = self._roundtrip(doc)
        self.assertEqual(out["animals"][0]["experimenter"], "GY")
        self.assertEqual(out["schema_version"], 7)

    def test_roster_form_edits_the_cell(self):
        self.assertIn("experimenter", ROSTER_FORM_FIELDS)
        roster = normalize_records([{"id": "700", "experimenter": "GY"}])
        form = normalize_records([{"id": "700", "experimenter": "RJ"}])[0]
        self.assertEqual(apply_roster_edit(roster, form)[0]["experimenter"], "RJ")

    def test_experimenter_ids_matches_case_insensitively(self):
        from tmaze.core.records.animals import experimenter_ids
        recs = normalize_records([
            {"id": "600", "experimenter": "GY"}, {"id": "601", "experimenter": "RJ"},
            {"id": "602", "experimenter": "gy "}, {"id": "603"}])
        self.assertEqual(experimenter_ids(recs, "GY"), ["600", "602"])
        self.assertEqual(experimenter_ids(recs, "xx"), [])
        self.assertIsNone(experimenter_ids(recs, ""))


class TestApplyRosterEdit(unittest.TestCase):
    """The Roster form's Add / update, including a rename (ADR-0242)."""

    def setUp(self):
        self.roster = normalize_records([
            {"id": "600", "aliases": ["Rat 600"], "implanted": True,
             "tracker_profile": "tether_v1", "future": 1},
            {"id": "601"}])

    def _form(self, **kw):
        base = {"id": "600", "aliases": ["Rat 600"], "cohort": "cohort1"}
        base.update(kw)
        return normalize_records([base])[0]

    def test_update_keeps_hidden_fields(self):
        out = apply_roster_edit(self.roster, self._form(cohort="c1"))
        rec = next(r for r in out if r["id"] == "600")
        self.assertEqual(rec["cohort"], "c1")
        self.assertIs(rec["implanted"], True)
        self.assertEqual(rec["tracker_profile"], "tether_v1")
        self.assertEqual(rec["future"], 1)
        self.assertEqual(len(out), 2)

    def test_add_new_rat(self):
        out = apply_roster_edit(self.roster, self._form(id="701", aliases=[]))
        self.assertEqual([r["id"] for r in out], ["600", "601", "701"])
        self.assertIs(next(r for r in out if r["id"] == "701")["implanted"], False)

    def test_rename_replaces_and_keeps_old_id_as_alias(self):
        out = apply_roster_edit(self.roster, self._form(id="610"), old_id="600")
        self.assertEqual([r["id"] for r in out], ["601", "610"])
        rec = out[1]
        self.assertEqual(rec["aliases"], ["Rat 600", "600"])
        self.assertIs(rec["implanted"], True)
        self.assertEqual(validate_records(out), [])
        self.assertEqual(AnimalRegistry(out).normalize("600"), "610")

    def test_rename_onto_an_existing_rat_is_caught_by_validation(self):
        out = apply_roster_edit(self.roster, self._form(id="601"), old_id="600")
        self.assertTrue(validate_records(out))

    def test_input_roster_not_mutated(self):
        before = json.dumps(self.roster, sort_keys=True)
        apply_roster_edit(self.roster, self._form(id="610"), old_id="600")
        self.assertEqual(json.dumps(self.roster, sort_keys=True), before)


def load_records_from(doc):
    """``load_records`` on an in-memory document (via a temp file)."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "animals.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        return load_records(path)


class TestRosterProblem(unittest.TestCase):
    """No rats -> one line saying why, instead of a guessed roster
    (docs/decisions/0258)."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = os.path.join(self._dir.name, "animals.json")

    def _write(self, text):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_each_reason_names_the_file(self):
        self.assertIn("not found", roster_problem(self.path))
        self._write('{"animals": [')
        self.assertIn("could not be read", roster_problem(self.path))
        self._write('{"animals": []}')
        self.assertIn("lists no rats", roster_problem(self.path))
        self.assertIn(self.path, roster_problem(self.path))

    def test_a_roster_with_rats_is_fine(self):
        self._write('{"schema_version": 5, "animals": [{"id": "700"}]}')
        self.assertEqual(roster_problem(self.path), "")


if __name__ == "__main__":
    unittest.main()
