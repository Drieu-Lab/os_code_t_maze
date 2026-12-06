"""
test_config_problems.py - headless tests for the unreadable-config registry.

The readers report a settings file they could not use, and Experiment Control
lists them in one start-up warning (docs/decisions/0243).

Run from host/:  python -m unittest tests.test_config_problems
"""

from __future__ import annotations

import unittest

from tmaze.core import config_problems


class ConfigProblemsTests(unittest.TestCase):
    def setUp(self):
        config_problems.clear()
        self.addCleanup(config_problems.clear)

    def test_nothing_reported_means_no_warning(self):
        self.assertEqual(config_problems.problems(), [])
        self.assertEqual(config_problems.summary_text(), "")

    def test_report_replaces_and_resolve_forgets(self):
        config_problems.report("b.json", "/x/b.json", "first")
        config_problems.report("b.json", "/x/b.json", ValueError("second"))
        config_problems.report("a.json", "/x/a.json", "other")
        names = [p.name for p in config_problems.problems()]
        self.assertEqual(names, ["a.json", "b.json"])
        self.assertEqual(config_problems.get("b.json").error,
                         "ValueError: second")
        config_problems.resolve("b.json")
        self.assertIsNone(config_problems.get("b.json"))
        config_problems.resolve("never.json")          # no-op

    def test_summary_names_each_file_and_its_path(self):
        config_problems.report("rig_prefs.json", "/h/rig_prefs.json",
                               "bad comma - defaults used")
        text = config_problems.summary_text()
        self.assertIn("rig_prefs.json: bad comma - defaults used", text)
        self.assertIn("/h/rig_prefs.json", text)
        self.assertIn("0243", text)


if __name__ == "__main__":
    unittest.main()
