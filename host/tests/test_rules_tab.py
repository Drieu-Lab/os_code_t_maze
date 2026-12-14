"""
test_rules_tab.py - the Rules editor's boxes read as rules
(core/rules_tab.py; docs/decisions/0281).

Run from host/:  python -m unittest tests.test_rules_tab
"""

from __future__ import annotations

import copy
import unittest

from tmaze.core import rules_defaults, rules_tab


def well(**fields) -> dict:
    rule = {"id": "w", "template": rules_defaults.WELL_TEMPLATE}
    rule.update(fields)
    return rules_defaults.complete_rule(rule, rules_defaults.DEFAULTS_BLOCK)


def prime(**fields) -> dict:
    rule = {"id": "p", "template": rules_defaults.PRIME_TEMPLATE,
            "landmark": {"kind": "well", "index": 2}, "radius_cm": 5,
            "port": 2}
    rule.update(fields)
    return rules_defaults.complete_rule(rule, rules_defaults.DEFAULTS_BLOCK)


class RuleFromBoxesTest(unittest.TestCase):
    def test_boxes_are_coerced_into_a_copy(self):
        rule = well()
        before = copy.deepcopy(rule)
        out = rules_tab.rule_from_boxes(rule, {
            "pulse_ms": " 250 ", "reward_ul": "70", "enabled": False,
            "credential": "choice_via_stem", "nonstem_reward_prob": "0.4"})
        self.assertEqual(rule, before)
        self.assertEqual((out["pulse_ms"], out["reward_ul"], out["enabled"],
                          out["credential"], out["nonstem_reward_prob"]),
                         (250, 70.0, False, "choice_via_stem", 0.4))

    def test_a_field_without_a_box_value_keeps_the_rule_value(self):
        out = rules_tab.rule_from_boxes(well(max_topups=2), {"pulse_ms": "9"})
        self.assertEqual(out["max_topups"], 2)
        self.assertEqual(out["template"], rules_defaults.WELL_TEMPLATE)

    def test_an_empty_volume_means_no_volume(self):
        out = rules_tab.rule_from_boxes(well(reward_ul=70), {"reward_ul": " "})
        self.assertIsNone(out["reward_ul"])

    def test_an_empty_number_box_is_refused(self):
        with self.assertRaisesRegex(ValueError, "rule w: max_topups is empty"):
            rules_tab.rule_from_boxes(well(), {"max_topups": ""})

    def test_a_box_that_is_not_a_number_is_refused(self):
        with self.assertRaisesRegex(ValueError, "pulse_ms 'lots' is not a "
                                                "whole number"):
            rules_tab.rule_from_boxes(well(), {"pulse_ms": "lots"})
        with self.assertRaisesRegex(ValueError, "is not a number"):
            rules_tab.rule_from_boxes(well(), {"reward_ul": "nan"})

    def test_a_valve_time_of_zero_or_less_is_refused(self):
        """Owner (docs/decisions/0281): > 0 like the Phase 3 tab, no cap."""
        for raw in ("0", "-5"):
            with self.assertRaisesRegex(ValueError,
                                        "rule w: pulse_ms must be > 0"):
                rules_tab.rule_from_boxes(well(), {"pulse_ms": raw})
        out = rules_tab.rule_from_boxes(well(), {"pulse_ms": "3000"})
        self.assertEqual(out["pulse_ms"], 3000)

    def test_debias_from_the_sub_form(self):
        out = rules_tab.rule_from_boxes(
            well(credential="choice_via_stem"), {},
            {"mode": "uniform", "n": "3", "min": "2", "max": "6"})
        self.assertEqual((out["debias"]["mode"], out["debias"]["min"],
                          out["debias"]["max"]), ("uniform", 2, 6))
        out = rules_tab.rule_from_boxes(
            well(debias={"mode": "fixed", "n": 4}), {}, {"mode": "none"})
        self.assertIsNone(out["debias"])

    def test_an_empty_debias_number_the_mode_uses_is_refused(self):
        """Owner (docs/decisions/0281): no silent table default."""
        with self.assertRaisesRegex(ValueError, "debias n is empty"):
            rules_tab.rule_from_boxes(well(), {},
                                      {"mode": "fixed", "n": "", "min": "3",
                                       "max": "5"})
        with self.assertRaisesRegex(ValueError, "debias max is empty"):
            rules_tab.rule_from_boxes(well(), {},
                                      {"mode": "uniform", "n": "3",
                                       "min": "3", "max": " "})
        # A number the chosen mode does not use may be empty.
        out = rules_tab.rule_from_boxes(well(), {},
                                        {"mode": "fixed", "n": "4",
                                         "min": "", "max": ""})
        self.assertEqual(out["debias"]["n"], 4)

    def test_unknown_debias_mode_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unknown debias mode"):
            rules_tab.rule_from_boxes(well(), {}, {"mode": "sometimes"})


class FilesBoxValuesTest(unittest.TestCase):
    def test_the_roster_volume_shows_in_an_enabled_rule(self):
        shown = rules_tab.files_box_values(well(pulse_ms=300), 70.0)
        self.assertEqual((shown["reward_ul"], shown["pulse_ms"]), (70.0, 300))

    def test_without_a_roster_volume_the_rule_shows(self):
        self.assertEqual(rules_tab.files_box_values(well(reward_ul=55), None)
                         ["reward_ul"], 55)
        self.assertIsNone(rules_tab.files_box_values(well(), None)
                          ["reward_ul"])

    def test_a_disabled_rule_shows_its_own_volume(self):
        self.assertIsNone(rules_tab.files_box_values(well(enabled=False),
                                                     70.0)["reward_ul"])

    def test_only_boxed_fields(self):
        shown = rules_tab.files_box_values(prime(), None)
        self.assertNotIn("landmark", shown)
        self.assertIn("radius_cm", shown)


class HasBoxTest(unittest.TestCase):
    def test_well_rule(self):
        rule = well()
        for f in ("pulse_ms", "reward_ul", "nonstem_reward_prob", "debias",
                  "debias.mode", "debias.n", "debias.min", "debias.max"):
            self.assertTrue(rules_tab.has_box(rule, f), msg=f)
        for f in ("template", "seed", "debias.seed"):
            self.assertFalse(rules_tab.has_box(rule, f), msg=f)

    def test_prime_rule(self):
        rule = prime()
        self.assertTrue(rules_tab.has_box(rule, "radius_cm"))
        self.assertFalse(rules_tab.has_box(rule, "landmark.index"))
        self.assertFalse(rules_tab.has_box(rule, "debias"))

    def test_debias_mode_and_numbers(self):
        self.assertEqual(rules_tab.debias_mode(well()), "none")
        rule = well(debias={"mode": "uniform", "min": 2})
        self.assertEqual(rules_tab.debias_mode(rule), "uniform")
        self.assertEqual(rules_tab.debias_numbers(rule),
                         {"n": 3, "min": 2, "max": 5})


if __name__ == "__main__":
    unittest.main()
