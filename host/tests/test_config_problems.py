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
        self.assertIn("Fix or restore the file", text)


class StartBlockedWordingTests(unittest.TestCase):
    """Settings failures block Session Start (ADR-0299)."""

    def setUp(self):
        from tmaze.ui import phase3_controller, rules_view
        self.p3 = (phase3_controller.PHASE3_TASK_NAME,
                   phase3_controller.PHASE3_RELOAD_LABEL)
        self.rules = (rules_view.RULES_TASK_NAME,
                      rules_view.RULES_RELOAD_LABEL)

    def test_phase3_wording(self):
        task, reload = self.p3
        err = "ValueError: bad"
        self.assertEqual(
            config_problems.will_not_start_note(err, task),
            "ValueError: bad - Phase 3 will not start until it is fixed and "
            "reloaded")
        self.assertEqual(
            config_problems.start_blocked_line("phase3.json", err, task, reload),
            "\u26a0 phase3.json could not be used (ValueError: bad). Phase 3 "
            "will not start: fix the file, then press Reload.")
        self.assertEqual(
            config_problems.start_blocked_line(
                "phase3.json", err, task, reload,
                now="Running on the settings from before the Reload; Phase 3 "
                    "will not start again"),
            "\u26a0 phase3.json could not be used (ValueError: bad). Running "
            "on the settings from before the Reload; Phase 3 will not start "
            "again: fix the file, then press Reload.")

    def test_rules_wording(self):
        task, reload = self.rules
        err = "JSONDecodeError: x"
        self.assertEqual(
            config_problems.will_not_start_note(err, task),
            "JSONDecodeError: x - the rules will not start until it is fixed "
            "and reloaded")
        self.assertEqual(
            config_problems.start_blocked_line("rules.json", err, task, reload),
            "\u26a0 rules.json could not be used (JSONDecodeError: x). The "
            "rules will not start: fix the file, then press Reload rules.json.")

    def test_a_missing_file_in_each_sentence(self):
        """A missing settings file is named in one plain sentence, passed as
        the error to the same warnings (docs/decisions/0271)."""
        missing = config_problems.missing_file_text("phase3.json")
        self.assertEqual(
            missing,
            "the file is missing (restore it with: git checkout -- "
            "host/phase3.json)")
        task, reload = self.p3
        self.assertEqual(
            config_problems.will_not_start_note(missing, task),
            f"{missing} - Phase 3 will not start until it is fixed and reloaded")
        task, reload = self.rules
        missing = config_problems.missing_file_text("rules.json")
        self.assertEqual(
            config_problems.start_blocked_line("rules.json", missing, task,
                                             reload),
            "\u26a0 rules.json could not be used (the file is missing "
            "(restore it with: git checkout -- host/rules.json)). The rules "
            "will not start: fix the file, then press Reload rules.json.")


if __name__ == "__main__":
    unittest.main()
