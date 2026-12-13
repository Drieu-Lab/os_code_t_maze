"""
test_settings_used.py - the bundle's record of the settings a session ran
with (core/session/settings_used.py; docs/decisions/0277).

Run from host/:  python -m unittest tests.test_settings_used
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest

from tmaze.core.session import settings_used
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES

ROWS = [
    {"setting": "reward.pulse_ms", "value": 365, "source": "animals.json"},
    {"setting": "sequence.probe_blocks.windows", "value": [[40, 100]],
     "source": "phase3.json"},
    {"setting": "sequence.probe_blocks.enabled", "value": True,
     "source": "tab"},
    {"setting": "animals.daily_water_ml", "value": None,
     "source": "animals.json"},
]


class SettingsUsedTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def _write(self, obj) -> None:
        with open(os.path.join(self.dir, settings_used.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            json.dump(obj, fh)

    def test_header_and_rows(self):
        rec = settings_used.build_record(
            session_id="600_20261212_101500", session_mode=MODE_PHASE3,
            stage="Phase 3", settings_from=settings_used.SETTINGS_FROM_FILES,
            settings=ROWS)
        self.assertEqual(
            {k: v for k, v in rec.items() if k != "settings"},
            {"schema_version": 2, "session_id": "600_20261212_101500",
             "session_mode": "phase3", "stage": "Phase 3",
             "task_label": "cued task", "settings_from": "files"})
        self.assertEqual(rec["settings"], ROWS)
        json.dumps(rec)                       # writable as JSON

    def test_task_label(self):
        self.assertEqual(settings_used.task_label(MODE_PHASE3), "cued task")
        self.assertEqual(settings_used.task_label(MODE_RULES), "shaping")
        self.assertEqual(settings_used.task_label("free"), "free recording")
        self.assertEqual(settings_used.task_label("passive"), "")

    def test_free_recording_record_has_an_empty_list(self):
        # docs/decisions/0284: the header, and no settings to list.
        rec = settings_used.build_record(
            session_id="s", session_mode="free", stage="Free",
            settings_from="files", settings=[])
        self.assertEqual((rec["task_label"], rec["settings_from"],
                          rec["settings"]), ("free recording", "files", []))

    def test_read_back_and_nested(self):
        self._write(settings_used.build_record(
            session_id="s", session_mode=MODE_PHASE3, stage="",
            settings_from="files", settings=ROWS))
        rec = settings_used.read_record(self.dir)
        nested = settings_used.rows_to_nested(rec["settings"])
        self.assertEqual(nested["reward"], {"pulse_ms": 365})
        self.assertEqual(nested["sequence"]["probe_blocks"],
                         {"windows": [[40, 100]], "enabled": True})
        self.assertEqual(nested["animals"], {"daily_water_ml": None})

    def test_mark_not_in_effect_marks_only_the_named_rows(self):
        """docs/decisions/0283: a row with no effect gets in_effect False,
        every other row no field; the input is not modified."""
        marked = settings_used.mark_not_in_effect(
            ROWS, {"sequence.probe_blocks.windows", "not.a.row"})
        self.assertEqual(
            [r.get(settings_used.IN_EFFECT, "absent") for r in marked],
            ["absent", False, "absent", "absent"])
        self.assertEqual(
            [{k: v for k, v in r.items() if k != settings_used.IN_EFFECT}
             for r in marked], ROWS)
        self.assertNotIn(settings_used.IN_EFFECT, ROWS[1])
        again = settings_used.mark_not_in_effect(marked, set())
        self.assertEqual(again, ROWS)

    def test_a_marked_record_reads_back_with_the_same_values(self):
        marked = settings_used.mark_not_in_effect(
            ROWS, {"sequence.probe_blocks.windows"})
        self._write(settings_used.build_record(
            session_id="s", session_mode=MODE_PHASE3, stage="",
            settings_from="files", settings=marked))
        rec = settings_used.read_record(self.dir)
        self.assertEqual(rec["schema_version"], 2)
        self.assertEqual(settings_used.rows_to_nested(rec["settings"]),
                         settings_used.rows_to_nested(ROWS))

    def test_absent_file_is_none_and_a_broken_one_raises(self):
        self.assertIsNone(settings_used.read_record(self.dir))
        self._write({"schema_version": 1})
        with self.assertRaises(ValueError):
            settings_used.read_record(self.dir)
        with open(os.path.join(self.dir, settings_used.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            fh.write("{not json")
        with self.assertRaises(ValueError):
            settings_used.read_record(self.dir)


if __name__ == "__main__":
    unittest.main()
