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


class TabSettingsTest(unittest.TestCase):
    """docs/decisions/0281: a session armed under "Settings from: Tab"."""

    def _tab(self, **kw):
        cfg = rules_defaults.complete_rules_config(CONFIG)
        args = dict(rewards=[reward("p1_well_choice",
                                    REWARD_SOURCE_PROFILE_UL)], limit=LIMIT)
        args.update(kw)
        return rules_settings.tab_settings(cfg, **args)

    def test_nothing_loaded_gives_no_record(self):
        self.assertIsNone(rules_settings.tab_settings(None, rewards=[]))

    def test_boxed_settings_say_tab_the_rest_rules_json(self):
        rec = self._tab()
        self.assertEqual(rec["settings_from"], settings_used.SETTINGS_FROM_TAB)
        rows = by_setting(rec)
        for name in ("rules.active_profile", "session_limit.max_rewards",
                     "session_limit.max_minutes",
                     "rules.p1_well_choice.enabled",
                     "rules.p1_well_choice.max_topups",
                     "rules.p1_well_choice.nonstem_reward_prob",
                     "rules.p1_well_choice.credential",
                     "rules.p1_well_choice.reward_ul",
                     "rules.p1_well_choice.pulse_ms",
                     "rules.p1_well_choice.debias"):
            self.assertEqual(rows[name]["source"], "tab", msg=name)
        for name in ("defaults.global_min_interval_ms",
                     "defaults.min_confidence",
                     "rules.p1_well_choice.template",
                     "rules.p1_well_choice.seed"):
            self.assertEqual(rows[name]["source"], "rules.json", msg=name)

    def test_debias_seed_has_no_box(self):
        cfg = rules_defaults.complete_rules_config(CONFIG)
        cfg["active_profile"] = "phase2b"
        rows = by_setting(rules_settings.tab_settings(
            cfg, rewards=[reward("p2b", REWARD_SOURCE_PROFILE_MS, 300)]))
        for f in ("mode", "min", "max", "n"):
            self.assertEqual(rows[f"rules.p2b.debias.{f}"]["source"], "tab")
        self.assertEqual(rows["rules.p2b.debias.seed"]["source"], "rules.json")

    def test_no_roster_rows(self):
        names = [r["setting"] for r in self._tab()["settings"]]
        self.assertFalse(any(n.startswith("animals.") for n in names))

    def test_same_settings_values_and_marks_as_files_but_the_roster(self):
        cfg = rules_defaults.complete_rules_config(CONFIG)
        rewards = [reward("p1_well_choice", REWARD_SOURCE_PROFILE_UL)]
        files = rules_settings.files_settings(cfg, rewards=rewards,
                                              limit=LIMIT)
        tab = rules_settings.tab_settings(cfg, rewards=rewards, limit=LIMIT)

        def strip(rec):
            return [{k: v for k, v in r.items() if k != "source"}
                    for r in rec["settings"]
                    if not r["setting"].startswith("animals.")]
        self.assertEqual(strip(files), strip(tab))

    def test_input_is_not_modified(self):
        cfg = rules_defaults.complete_rules_config(CONFIG)
        before = copy.deepcopy(cfg)
        rules_settings.tab_settings(cfg, rewards=[], limit=LIMIT)
        self.assertEqual(cfg, before)


def marked(record) -> set:
    """The settings marked as having had no effect (docs/decisions/0283)."""
    return {r["setting"] for r in record["settings"]
            if r.get("in_effect", True) is False}


def well(**fields) -> dict:
    """A completed well rule ``w`` with ``fields`` laid over it."""
    rule = {"id": "w", "template": rules_defaults.WELL_TEMPLATE}
    rule.update(fields)
    return rules_defaults.complete_rule(rule, rules_defaults.DEFAULTS_BLOCK)


ALWAYS_OFF = {"defaults.min_confidence", "defaults.topup_cooldown_ms",
              "defaults.rearm_refractory_ms", "animals.daily_water_ml"}


class InEffectTest(unittest.TestCase):
    """docs/decisions/0283: a row whose setting had no effect carries
    in_effect False, a row with an effect no field."""

    def test_shipped_profiles_mark_exactly_these_rows(self):
        import json
        import os
        from tmaze.paths import host_dir
        with open(os.path.join(str(host_dir()), "rules.json"),
                  encoding="utf-8") as fh:
            cfg = rules_defaults.complete_rules_config(json.load(fh))
        want = {
            "phase1": {"rules.p1_well_choice.debias",
                       "rules.p1_well_choice.seed"},
            "phase2a": {f"rules.p2a_well_stem.{f}" for f in (
                "nonstem_reward_prob", "seed", "first_reward_on",
                "first_reward_max_topups")},
            "phase2b": {f"rules.p2b_well_stem_bias.{f}" for f in (
                "nonstem_reward_prob", "debias.n", "first_reward_on",
                "first_reward_max_topups")},
        }
        for profile, rows in want.items():
            cfg["active_profile"] = profile
            rec = rules_settings.files_settings(
                cfg, rewards=[], roster_reward_ul=70.0,
                roster_daily_water_ml=8.0)
            self.assertEqual(marked(rec), rows | ALWAYS_OFF, msg=profile)
            for row in rec["settings"]:
                self.assertEqual(set(row) - {"setting", "value", "source"},
                                 {"in_effect"} if row["setting"] in
                                 marked(rec) else set(), msg=row)

    def test_global_interval_and_roster_volume_stay_in_effect(self):
        rec = rules_settings.files_settings(
            CONFIG, rewards=[reward("p1_well_choice", REWARD_SOURCE_ROSTER)],
            roster_reward_ul=70.0, roster_daily_water_ml=8.0)
        self.assertNotIn("defaults.global_min_interval_ms", marked(rec))
        self.assertNotIn("animals.reward_ul", marked(rec))
        self.assertNotIn("rules.p1_well_choice.pulse_ms", marked(rec))

    def test_a_disabled_rule_marks_everything_but_enabled(self):
        rule = well(enabled=False)
        off = rules_settings.not_in_effect_fields(rule)
        self.assertNotIn("enabled", off)
        self.assertLessEqual({"credential", "port", "pulse_ms", "template",
                              "max_topups", "debias"}, off)

    def test_nonstem_only_under_choice(self):
        self.assertNotIn("nonstem_reward_prob",
                         rules_settings.not_in_effect_fields(well()))
        for cred in ("choice_via_stem", "clean_loop"):
            self.assertIn("nonstem_reward_prob",
                          rules_settings.not_in_effect_fields(
                              well(credential=cred)), msg=cred)

    def test_debias_is_ignored_under_choice_and_by_mode(self):
        block = {"mode": "fixed", "n": 4, "min": 3, "max": 5}
        off = rules_settings.not_in_effect_fields(well(debias=block))
        self.assertLessEqual({"debias.mode", "debias.n", "debias.min",
                              "debias.max", "debias.seed"}, off)
        off = rules_settings.not_in_effect_fields(
            well(credential="choice_via_stem", debias=block))
        self.assertEqual(off & {"debias.mode", "debias.n", "debias.min",
                                "debias.max"},
                         {"debias.min", "debias.max"})
        off = rules_settings.not_in_effect_fields(
            well(credential="clean_loop", debias=dict(block, mode="uniform")))
        self.assertEqual(off & {"debias.mode", "debias.n", "debias.min",
                                "debias.max"}, {"debias.n"})
        # No cap under a credential that reads it: "debias: null" counts.
        self.assertNotIn("debias", rules_settings.not_in_effect_fields(
            well(credential="choice_via_stem")))

    def test_seeds_count_only_when_something_random_is_drawn(self):
        self.assertLessEqual({"seed"}, rules_settings.not_in_effect_fields(
            well(seed=7)))
        self.assertNotIn("seed", rules_settings.not_in_effect_fields(
            well(nonstem_reward_prob=0.5, seed=7)))
        uniform = {"mode": "uniform", "seed": 3}
        off = rules_settings.not_in_effect_fields(
            well(credential="choice_via_stem", debias=uniform))
        self.assertFalse({"seed", "debias.seed"} & off)
        off = rules_settings.not_in_effect_fields(
            well(credential="choice_via_stem", debias=uniform, seed=7))
        self.assertIn("debias.seed", off)
        self.assertNotIn("seed", off)
        off = rules_settings.not_in_effect_fields(
            well(credential="choice_via_stem",
                 debias={"mode": "fixed", "seed": 3}))
        self.assertLessEqual({"seed", "debias.seed"}, off)

    def test_choice_roll_without_rule_seed_uses_the_debias_seed(self):
        # The reward trigger seeds its generator from debias.seed when the
        # rule has none, even though the cap is off under choice.
        off = rules_settings.not_in_effect_fields(
            well(nonstem_reward_prob=0.5, debias={"mode": "fixed", "seed": 3}))
        self.assertNotIn("debias.seed", off)
        self.assertNotIn("seed", off)
        self.assertLessEqual({"debias.mode", "debias.n", "debias.min",
                              "debias.max"}, off)
        off = rules_settings.not_in_effect_fields(
            well(nonstem_reward_prob=0.5, seed=7,
                 debias={"mode": "fixed", "seed": 3}))
        self.assertIn("debias.seed", off)
        off = rules_settings.not_in_effect_fields(
            well(debias={"mode": "fixed", "seed": 3}))
        self.assertLessEqual({"seed", "debias.seed"}, off)

    def test_first_reward_subfields_only_with_first_reward(self):
        subs = {"first_reward_on", "first_reward_max_topups"}
        self.assertLessEqual(subs, rules_settings.not_in_effect_fields(
            well()))
        self.assertFalse(subs & rules_settings.not_in_effect_fields(
            well(first_reward=True)))

    def test_a_prime_rule_without_rearm_on_exit(self):
        rule = rules_defaults.complete_rule(
            {"id": "p", "template": rules_defaults.PRIME_TEMPLATE,
             "landmark": {"kind": "well", "index": 2}, "radius_cm": 5,
             "port": 2}, rules_defaults.DEFAULTS_BLOCK)
        self.assertEqual(rules_settings.not_in_effect_fields(rule), set())
        rule["rearm_on_exit"] = False
        self.assertEqual(rules_settings.not_in_effect_fields(rule),
                         {"rearm_refractory_ms"})

    def test_a_value_that_means_off_is_not_marked(self):
        """Owner: max_topups 0 leaves the top-up cooldown unmarked."""
        off = rules_settings.not_in_effect_fields(
            well(max_topups=0, first_reward_max_topups=0))
        self.assertFalse({"max_topups", "topup_cooldown_ms",
                          "lick_debounce_ms"} & off)


if __name__ == "__main__":
    unittest.main()
