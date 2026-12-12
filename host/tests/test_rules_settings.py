"""
test_rules_settings.py - the settings a Rules Shaping session ran with, with
their sources (core/rules_settings.py; docs/decisions/0280).

Run from host/:  python -m unittest tests.test_rules_settings
"""

from __future__ import annotations

import copy
import unittest

from tmaze.core import rules_defaults, rules_settings
from tmaze.core.rules_engine import (
    REWARD_SOURCE_PROFILE_MS, REWARD_SOURCE_PROFILE_UL, REWARD_SOURCE_ROSTER,
    ResolvedReward)
from tmaze.core.session import settings_used

LIMIT = {"max_rewards": 150, "max_minutes": 45}

CONFIG = {
    "_schema": {"about": "notes"},
    "version": 2,
    "active_profile": "phase1",
    "defaults": {"min_confidence": 0.5, "topup_cooldown_ms": 500,
                 "rearm_refractory_ms": 5000, "global_min_interval_ms": 500},
    "profiles": {
        "phase1": {
            "label": "Phase 1 - well + explore (choice credit)",
            "session_limit": dict(LIMIT),
            "rules": [{
                "id": "p1_well_choice",
                "template": "well_reward_with_excursion",
                "enabled": True, "credential": "choice",
                "nonstem_reward_prob": 1.0, "prime_on": "well_arrival",
                "port": 2, "reward_ul": 70, "max_topups": 3,
            }],
        },
        "phase2b": {
            "label": "Phase 2b",
            "defaults": {"min_confidence": 0.7},
            "rules": [{
                "id": "p2b", "template": "well_reward_with_excursion",
                "enabled": True, "credential": "choice_via_stem",
                "port": 2, "pulse_ms": 300, "max_topups": 0,
                "debias": {"mode": "uniform", "min": 3, "max": 5},
            }],
        },
    },
}


def reward(rule_id, source, pulse_ms=365, ul=70.0):
    return ResolvedReward(rule_id, 2, pulse_ms, source,
                          None if source == REWARD_SOURCE_PROFILE_MS else ul,
                          "sucrose_10", "600")


def by_setting(record):
    return {r["setting"]: r for r in record["settings"]}


class FilesSettingsTest(unittest.TestCase):
    def _phase1(self, source=REWARD_SOURCE_ROSTER, **kw):
        args = dict(rewards=[reward("p1_well_choice", source)], limit=LIMIT,
                    roster_reward_ul=70.0, roster_daily_water_ml=8.0)
        args.update(kw)
        return rules_settings.files_settings(CONFIG, **args)

    def test_nothing_loaded_gives_no_record(self):
        self.assertIsNone(rules_settings.files_settings(None, rewards=[]))

    def test_header_part_and_order(self):
        rec = self._phase1()
        self.assertEqual(rec["settings_from"],
                         settings_used.SETTINGS_FROM_FILES)
        names = [r["setting"] for r in rec["settings"]]
        self.assertEqual(names[0], "rules.active_profile")
        self.assertEqual(names[-2:],
                         ["animals.reward_ul", "animals.daily_water_ml"])
        self.assertLess(names.index("defaults.min_confidence"),
                        names.index("session_limit.max_rewards"))
        self.assertLess(names.index("session_limit.max_minutes"),
                        names.index("rules.p1_well_choice.template"))

    def test_profile_is_tab_and_file_values_are_rules_json(self):
        rows = by_setting(self._phase1())
        self.assertEqual(rows["rules.active_profile"],
                         {"setting": "rules.active_profile",
                          "value": "phase1", "source": "tab"})
        for name, value in (("defaults.global_min_interval_ms", 500),
                            ("session_limit.max_rewards", 150),
                            ("session_limit.max_minutes", 45),
                            ("rules.p1_well_choice.max_topups", 3),
                            ("rules.p1_well_choice.credential", "choice")):
            self.assertEqual(rows[name]["value"], value, msg=name)
            self.assertEqual(rows[name]["source"], "rules.json", msg=name)
        # Only the profile in use, no notes, no id or label rows.
        self.assertFalse(any(n.startswith(("rules.p2b", "_schema", "version"))
                             for n in rows))
        self.assertNotIn("rules.p1_well_choice.id", rows)

    def test_roster_sized_reward_says_animals_json(self):
        rows = by_setting(self._phase1(REWARD_SOURCE_ROSTER))
        self.assertEqual(rows["rules.p1_well_choice.reward_ul"]["value"], 70.0)
        self.assertEqual(rows["rules.p1_well_choice.pulse_ms"]["value"], 365)
        for f in ("reward_ul", "pulse_ms"):
            self.assertEqual(rows[f"rules.p1_well_choice.{f}"]["source"],
                             "animals.json")
        self.assertEqual(rows["animals.reward_ul"],
                         {"setting": "animals.reward_ul", "value": 70.0,
                          "source": "animals.json"})
        self.assertEqual(rows["animals.daily_water_ml"]["value"], 8.0)

    def test_profile_volume_says_rules_json(self):
        rows = by_setting(self._phase1(REWARD_SOURCE_PROFILE_UL,
                                       roster_reward_ul=None,
                                       roster_daily_water_ml=None))
        for f in ("reward_ul", "pulse_ms"):
            self.assertEqual(rows[f"rules.p1_well_choice.{f}"]["source"],
                             "rules.json")
        self.assertEqual(rows["rules.p1_well_choice.pulse_ms"]["value"], 365)
        self.assertIsNone(rows["animals.reward_ul"]["value"])
        self.assertIsNone(rows["animals.daily_water_ml"]["value"])

    def test_typed_width_has_null_volume(self):
        cfg = copy.deepcopy(CONFIG)
        cfg["active_profile"] = "phase2b"
        rec = rules_settings.files_settings(
            cfg, rewards=[reward("p2b", REWARD_SOURCE_PROFILE_MS, 300)])
        rows = by_setting(rec)
        self.assertIsNone(rows["rules.p2b.reward_ul"]["value"])
        self.assertEqual(rows["rules.p2b.pulse_ms"]["value"], 300)
        self.assertEqual(rows["rules.p2b.pulse_ms"]["source"], "rules.json")
        # Nested fields flattened; the profile's own defaults block is used.
        self.assertEqual(rows["rules.p2b.debias.min"]["value"], 3)
        self.assertEqual(rows["defaults.min_confidence"]["value"], 0.7)
        self.assertNotIn("defaults.topup_cooldown_ms", rows)
        # No limit block: no limit rows.
        self.assertFalse(any(n.startswith("session_limit.") for n in rows))

    def test_nonstem_is_the_written_value(self):
        rows = by_setting(self._phase1())
        self.assertEqual(rows["rules.p1_well_choice.nonstem_reward_prob"],
                         {"setting": "rules.p1_well_choice.nonstem_reward_prob",
                          "value": 1.0, "source": "rules.json"})

    def test_a_completed_file_gives_a_row_for_every_field(self):
        """The Rules tab hands the core the file as completed from the tables
        (docs/decisions/0282), so a left-out field has a rules.json row; a
        rule with no volume and no width records the rule type's width."""
        cfg = copy.deepcopy(CONFIG)
        rule = cfg["profiles"]["phase1"]["rules"][0]
        del rule["nonstem_reward_prob"], rule["reward_ul"]
        cfg = rules_defaults.complete_rules_config(cfg)
        rows = by_setting(rules_settings.files_settings(
            cfg, rewards=[reward("p1_well_choice", REWARD_SOURCE_PROFILE_MS,
                                 300)]))
        table = rules_defaults.RULE_TABLES[rules_defaults.WELL_TEMPLATE]
        for field in table:
            self.assertEqual(rows[f"rules.p1_well_choice.{field}"]["source"],
                             "rules.json", msg=field)
        self.assertEqual(
            rows["rules.p1_well_choice.nonstem_reward_prob"]["value"], 1.0)
        self.assertEqual(rows["rules.p1_well_choice.pulse_ms"]["value"], 300)
        self.assertIsNone(rows["rules.p1_well_choice.debias"]["value"])
        self.assertIs(rows["rules.p1_well_choice.first_reward"]["value"],
                      False)

    def test_flat_file_has_no_profile_row(self):
        cfg = {"version": 1, "defaults": {"min_confidence": 0.6},
               "rules": [{"id": "near_well", "template": "prime_and_lick_topup",
                          "port": 2, "pulse_ms": 150,
                          "landmark": {"kind": "well", "index": 2}}]}
        rows = by_setting(rules_settings.files_settings(
            cfg, rewards=[reward("near_well", REWARD_SOURCE_PROFILE_MS, 150)]))
        self.assertNotIn("rules.active_profile", rows)
        self.assertEqual(rows["rules.near_well.landmark.index"]["value"], 2)
        self.assertEqual(rows["defaults.min_confidence"]["value"], 0.6)

    def test_clashing_or_dotted_ids_are_listed_by_position(self):
        cfg = {"rules": [
            {"id": "same", "template": "t", "enabled": False, "port": 0},
            {"id": "same", "template": "t", "enabled": False, "port": 1},
            {"id": "a.b", "template": "t", "enabled": False, "port": 2}]}
        rows = by_setting(rules_settings.files_settings(cfg, rewards=[]))
        self.assertEqual(rows["rules.0.port"]["value"], 0)
        self.assertEqual(rows["rules.1.port"]["value"], 1)
        self.assertEqual(rows["rules.2.port"]["value"], 2)

    def test_disabled_rule_keeps_its_written_reward(self):
        cfg = copy.deepcopy(CONFIG)
        cfg["profiles"]["phase1"]["rules"][0]["enabled"] = False
        rows = by_setting(rules_settings.files_settings(cfg, rewards=[]))
        self.assertEqual(rows["rules.p1_well_choice.reward_ul"]["value"], 70)
        self.assertNotIn("rules.p1_well_choice.pulse_ms", rows)

    def test_rewards_that_do_not_line_up_are_not_used(self):
        rows = by_setting(rules_settings.files_settings(
            CONFIG, rewards=[reward("other", REWARD_SOURCE_ROSTER)]))
        self.assertEqual(rows["rules.p1_well_choice.reward_ul"]["source"],
                         "rules.json")
        self.assertNotIn("rules.p1_well_choice.pulse_ms", rows)

    def test_input_is_not_modified_and_rows_nest_back(self):
        before = copy.deepcopy(CONFIG)
        rec = self._phase1()
        self.assertEqual(CONFIG, before)
        nested = settings_used.rows_to_nested(rec["settings"])
        self.assertEqual(nested["rules"]["active_profile"], "phase1")
        self.assertEqual(nested["rules"]["p1_well_choice"]["pulse_ms"], 365)


if __name__ == "__main__":
    unittest.main()
