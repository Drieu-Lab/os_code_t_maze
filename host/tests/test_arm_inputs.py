"""
test_arm_inputs.py - the arm-time read both task tabs share (ADR-0264, WP-4G4).

Checks when the read happens, what it returns for each kind of unreadable
file, the order of the file stamps (Start's refusal names them in that order),
and the exact wording of every warning.

Run from host/:  python -m unittest tests.test_arm_inputs
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
import unittest.mock as mock

from tmaze.core.records import animals
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.reward import reward_volume
from tmaze.core.reward.arm_inputs import (
    ArmInputs, CALIBRATION_STAMP, ROSTER_STAMP, arm_input_notes,
    read_arm_inputs, should_read_at_arm)

_CSV = ("# schema_version=1\n"
        "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
        "center,water,300,60,10,600,2026-06-30,RJ,\n")

_FIX = "Fix the file, then untick and re-tick Arm."
_PHASE3_FALLBACK = "rewards and cue sides come from phase3.json"
_RULES_FALLBACK = "the profile's reward is used"


class ShouldReadAtArmTest(unittest.TestCase):
    def test_outside_a_recording_it_always_reads(self):
        self.assertTrue(should_read_at_arm(recording=False,
                                           read_at_arm_before=False))
        self.assertTrue(should_read_at_arm(recording=False,
                                           read_at_arm_before=True))

    def test_inside_a_recording_only_the_first_arm_reads(self):
        self.assertTrue(should_read_at_arm(recording=True,
                                           read_at_arm_before=False))
        self.assertFalse(should_read_at_arm(recording=True,
                                            read_at_arm_before=True))


class ReadArmInputsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_arm_inputs_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.roster = os.path.join(self.tmp, "animals.json")
        self.cal = os.path.join(self.tmp, "reward_calibration.csv")
        with open(self.cal, "w", encoding="utf-8") as fh:
            fh.write(_CSV)
        p = mock.patch.object(reward_volume, "calibration_path",
                              return_value=self.cal)
        p.start()
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(p.stop)
        self.previous = AnimalRegistry([{"id": "600"}])

    def _write_roster(self, text):
        with open(self.roster, "w", encoding="utf-8") as fh:
            fh.write(text)

    def _read(self, **kw):
        args = dict(read_roster=True, roster_path=self.roster,
                    previous_registry=self.previous)
        args.update(kw)
        return read_arm_inputs(**args)

    def test_a_fresh_read_returns_the_new_roster_and_both_stamps(self):
        self._write_roster(json.dumps({"animals": [{"id": "700"}]}))
        got = self._read()
        self.assertEqual(got.registry.ids(), ["700"])
        self.assertEqual(list(got.stamps), [ROSTER_STAMP, CALIBRATION_STAMP])
        self.assertEqual(got.stamps[ROSTER_STAMP][0], self.roster)
        self.assertEqual(got.stamps[CALIBRATION_STAMP][0], self.cal)
        self.assertEqual(got.roster_file, "animals.json")
        self.assertFalse(got.roster_unreadable or got.calibration_unreadable
                         or got.roster_lookup_error or got.kept_previous_roster)
        self.assertEqual(got.skipped_rows, 0)

    def test_an_unreadable_roster_keeps_the_previous_one(self):
        self._write_roster('{"animals": [<<<<<<< HEAD')
        got = self._read()
        self.assertIs(got.registry, self.previous)
        self.assertTrue(got.roster_unreadable)
        self.assertTrue(got.kept_previous_roster)
        self.assertIn(ROSTER_STAMP, got.stamps)       # still stamped

    def test_an_unreadable_roster_with_no_roster_before(self):
        self._write_roster("not json")
        got = self._read(previous_registry=AnimalRegistry())
        self.assertTrue(got.roster_unreadable)
        self.assertFalse(got.kept_previous_roster)

    def test_a_missing_roster_file_is_an_empty_roster_not_an_error(self):
        got = self._read()
        self.assertFalse(got.registry.available)
        self.assertFalse(got.roster_unreadable)

    def test_a_given_roster_is_neither_read_nor_stamped(self):
        self._write_roster(json.dumps({"animals": [{"id": "700"}]}))
        got = self._read(read_roster=False)
        self.assertIs(got.registry, self.previous)
        self.assertEqual(list(got.stamps), [CALIBRATION_STAMP])
        self.assertEqual(got.roster_file, "")

    def test_no_path_looks_up_the_default_location(self):
        self._write_roster(json.dumps({"animals": [{"id": "700"}]}))
        with mock.patch.object(animals, "animals_json_path",
                               return_value=self.roster):
            got = self._read(roster_path=None)
        self.assertEqual(got.registry.ids(), ["700"])

    def test_a_failed_location_lookup_is_reported_not_raised(self):
        with mock.patch.object(animals, "animals_json_path",
                               side_effect=RuntimeError("no preflight")):
            got = self._read(roster_path=None)
            empty = self._read(roster_path=None,
                               previous_registry=AnimalRegistry())
        self.assertEqual(got.roster_lookup_error, "RuntimeError")
        self.assertIs(got.registry, self.previous)
        self.assertTrue(got.kept_previous_roster)
        self.assertEqual(list(got.stamps), [CALIBRATION_STAMP])
        self.assertFalse(empty.kept_previous_roster)

    def test_another_roster_error_is_not_swallowed(self):
        self._write_roster(json.dumps({"animals": []}))
        with mock.patch.object(animals, "load_registry",
                               side_effect=KeyError("bug")):
            with self.assertRaises(KeyError):
                self._read()

    def test_an_unreadable_calibration_reports_no_skipped_rows(self):
        with mock.patch.object(reward_volume, "reload_calibration",
                               side_effect=OSError("locked")):
            got = self._read()
        self.assertTrue(got.calibration_unreadable)
        self.assertEqual(got.skipped_rows, 0)
        self.assertIn(CALIBRATION_STAMP, got.stamps)

    def test_the_curve_and_its_skipped_rows_come_from_one_read(self):
        """The count describes the rows the curve was built from: the file
        is read once, never a second time just to count (ADR-0266)."""
        from tmaze.core.reward import reward_calibration
        with open(self.cal, "a", encoding="utf-8") as fh:
            fh.write("center,water,3OO,60,10,600,2026-12-05,XX,typo\n")
        with mock.patch.object(reward_calibration, "_parse_points",
                               wraps=reward_calibration._parse_points) as parse:
            got = self._read()
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(got.skipped_rows, 1)
        self.assertFalse(got.calibration_unreadable)

    def test_skipped_calibration_rows_are_counted(self):
        with open(self.cal, "a", encoding="utf-8") as fh:
            fh.write("center,water,3OO,60,10,600,2026-12-05,XX,typo\n")
        got = self._read()
        self.assertFalse(got.calibration_unreadable)
        self.assertEqual(got.skipped_rows, 1)


class ArmInputNotesTest(unittest.TestCase):
    def _notes(self, fallback=_PHASE3_FALLBACK, **kw):
        return arm_input_notes(ArmInputs(registry=None, **kw),
                               no_roster_fallback=fallback)

    def test_nothing_to_say(self):
        notes = self._notes()
        self.assertEqual((notes.roster, notes.calibration, notes.skipped_rows),
                         ("", "", ""))

    def test_unreadable_roster_kept(self):
        self.assertEqual(
            self._notes(roster_file="animals.json", roster_unreadable=True,
                        kept_previous_roster=True).roster,
            "\u26a0 animals.json could not be read; still using the roster "
            f"read at the previous arm. {_FIX}")

    def test_unreadable_roster_none_before_names_the_tab_fallback(self):
        self.assertEqual(
            self._notes(roster_file="animals.json",
                        roster_unreadable=True).roster,
            "\u26a0 animals.json could not be read; no roster loaded, so "
            f"rewards and cue sides come from phase3.json. {_FIX}")
        self.assertEqual(
            self._notes(_RULES_FALLBACK, roster_file="animals.json",
                        roster_unreadable=True).roster,
            "\u26a0 animals.json could not be read; no roster loaded, so "
            f"the profile's reward is used. {_FIX}")

    def test_roster_not_found_has_no_fix_the_file_advice(self):
        self.assertEqual(
            self._notes(_RULES_FALLBACK,
                        roster_lookup_error="RuntimeError").roster,
            "\u26a0 no roster found (RuntimeError); no roster loaded, so "
            "the profile's reward is used.")
        self.assertEqual(
            self._notes(roster_lookup_error="RuntimeError",
                        kept_previous_roster=True).roster,
            "\u26a0 no roster found (RuntimeError); still using the roster "
            "read at the previous arm.")

    def test_unreadable_calibration(self):
        notes = self._notes(calibration_unreadable=True)
        self.assertEqual(
            notes.calibration,
            "\u26a0 reward_calibration.csv could not be read; still using the "
            f"curve read before. {_FIX}")
        self.assertEqual(notes.skipped_rows, "")

    def test_skipped_rows_singular_and_plural(self):
        self.assertEqual(
            self._notes(skipped_rows=1).skipped_rows,
            "\u26a0 1 row of reward_calibration.csv could not be read and was "
            f"skipped, so reward widths may be off. {_FIX}")
        self.assertEqual(
            self._notes(skipped_rows=3).skipped_rows,
            "\u26a0 3 rows of reward_calibration.csv could not be read and "
            f"were skipped, so reward widths may be off. {_FIX}")


if __name__ == "__main__":
    unittest.main()
