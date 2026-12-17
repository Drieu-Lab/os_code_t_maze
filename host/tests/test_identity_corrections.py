"""Headless tests for the logged identity corrections (docs/decisions/0312).
Run from host/:  python -m unittest tests.test_identity_corrections
"""

import datetime as dt
import os
import tempfile
import unittest

from tmaze.core.records import RecordsFileError
from tmaze.core.records import identity_corrections as ic


def event(status=ic.DISPUTED, **kw):
    e = {"session_id": "600_20261217_090000", "status": status,
         "original_animal": "600", "corrected_animal": "601",
         "operator": "RJ", "evidence": "ear tag read after the session"}
    e.update(kw)
    return e


NOW = dt.datetime(2026, 12, 17, 10, 0, 0)


class TestLog(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = os.path.join(self._dir.name, "identity_corrections.csv")

    def test_absent_file_means_no_corrections(self):
        self.assertEqual(ic.load(self.path), {})

    def test_events_are_appended_and_the_latest_decision_wins(self):
        ic.append_event(event(ic.DISPUTED), self.path, now=NOW)
        ic.append_event(event(ic.CONFIRMED), self.path, now=NOW)
        rows = ic.load_rows(self.path)
        self.assertEqual([r["status"] for r in rows], ["disputed", "confirmed"])
        self.assertEqual(rows[0]["ts"], "2026-12-17T10:00:00")
        got = ic.load(self.path)["600_20261217_090000"]
        self.assertEqual((got.status, got.corrected_animal), ("confirmed", "601"))

    def test_clearing_a_dispute_restores_the_recorded_animal(self):
        ic.append_event(event(ic.DISPUTED), self.path)
        ic.append_event(event(ic.CLEARED, original_animal="", corrected_animal="",
                              evidence=""), self.path)
        self.assertEqual(ic.load(self.path), {})
        self.assertEqual(len(ic.load_rows(self.path)), 2)

    def test_what_needs_evidence_and_an_operator(self):
        for bad in (event(operator=""), event(evidence=""),
                    event(status="maybe"), event(session_id=""),
                    event(corrected_animal="600"), event(corrected_animal="")):
            with self.assertRaises(ValueError, msg=bad):
                ic.append_event(bad, self.path)
        self.assertFalse(os.path.exists(self.path))

    def test_an_unreadable_log_is_refused_not_replaced(self):
        def read():
            with open(self.path, encoding="utf-8") as fh:
                return fh.read()

        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("# schema_version=1\nnot,the,right,header\nx,y,z\n")
        before = read()
        with self.assertRaises(RecordsFileError):
            ic.append_event(event(), self.path)
        self.assertEqual(read(), before)

    def test_an_unusable_log_is_reported_not_read_as_no_corrections(self):
        self.assertEqual(ic.load_checked(self.path), ({}, ""))     # absent is fine
        for text in ("\ufeff# schema_version=1\n" + ",".join(ic.FIELDS) + "\n",
                     "# schema_version=1\nts,wrong,header\n",
                     "<<<<<<< HEAD\n" + ",".join(ic.FIELDS) + "\n"):
            with open(self.path, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            got, problem = ic.load_checked(self.path)
            self.assertEqual(got, {}, text)
            self.assertTrue(problem, text)

    def test_a_conflict_or_short_header_is_a_problem(self):
        ic.append_event(event(ic.DISPUTED), self.path)
        with open(self.path, "a", encoding="utf-8", newline="") as fh:
            fh.write("<<<<<<< HEAD\n=======\n>>>>>>> other\n")
        self.assertIn("conflict", ic.load_checked(self.path)[1])
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.write("# schema_version=1\nts,session_id,status\n")
        self.assertTrue(ic.load_checked(self.path)[1])

    def test_a_good_log_loads_with_no_problem(self):
        ic.append_event(event(ic.CONFIRMED), self.path)
        got, problem = ic.load_checked(self.path)
        self.assertEqual(problem, "")
        self.assertIn("600_20261217_090000", got)

    def test_the_roster_canonicalises_aliases_and_refuses_strangers(self):
        class Roster:
            available = True

            def normalize(self, raw):
                return {"rat 601": "601", "601": "601", "600": "600"}.get(
                    str(raw).strip().lower())

        ic.append_event(event(ic.CONFIRMED, corrected_animal="Rat 601"),
                        self.path, registry=Roster())
        self.assertEqual(ic.load_rows(self.path)[0]["corrected_animal"], "601")
        with self.assertRaises(ValueError):
            ic.append_event(event(corrected_animal="699"), self.path,
                            registry=Roster())
        with self.assertRaises(ValueError):       # same rat under two spellings
            ic.append_event(event(original_animal="601", corrected_animal="Rat 601"),
                            self.path, registry=Roster())
        self.assertEqual(len(ic.load_rows(self.path)), 1)

    def test_malformed_rows_are_ignored_not_guessed(self):
        rows = [{"session_id": "a", "status": "odd", "corrected_animal": "601"},
                {"session_id": "b", "status": "confirmed", "corrected_animal": ""},
                {"session_id": "", "status": "confirmed", "corrected_animal": "601"}]
        self.assertEqual(ic.resolve(rows), {})


if __name__ == "__main__":
    unittest.main()
