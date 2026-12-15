"""test_rules_defaults.py - the tables of defaults of rules.json
(docs/decisions/0282).

Pure-core tests, no Tk: each table equals what the rule constructors use;
completing a config fills every field without changing what the engine does;
the strict check refuses keys the code does not read; and - the package's
acceptance test - the engine built from the shipped rules.json as it was
before 0282 and from the committed complete file makes identical reward
decisions on a scripted run.

Run from host/:  python -m unittest tests.test_rules_defaults
"""

from __future__ import annotations

import copy
import json
import os
import random
import unittest
from unittest import mock

from tmaze.core import rules_defaults as rd
from tmaze.core.maze_state import MazeStateEstimator, MazeStateParams
from tmaze.core.rules_engine import (
    EngineDefaults, FireReward, LogEvent, PrimeAndLickTopupRule, RulesEngine,
    WellRewardWithExcursionRule, apply_rule_rewards, build_rule,
    resolve_rule_rewards)
from tmaze.core.task_events import TaskEvents
from tests import test_well_reward as tw

SUCROSE = "sucrose_10pct"
HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The shipped host/rules.json settings as they were before docs/decisions/0282
# (its _schema block left out): what a rig session ran on until then.
_WELL = "well_reward_with_excursion"
_LIMIT = {"max_rewards": 150, "max_minutes": 45}
SHIPPED_BEFORE = {
    "version": 2,
    "active_profile": "phase2a",
    "defaults": {"min_confidence": 0.5, "topup_cooldown_ms": 500,
                 "rearm_refractory_ms": 5000, "global_min_interval_ms": 500},
    "profiles": {
        "phase1": {
            "label": "Phase 1 - well + explore (choice credit)",
            "session_limit": dict(_LIMIT),
            "rules": [{
                "id": "p1_well_choice", "template": _WELL, "enabled": True,
                "credential": "choice", "nonstem_reward_prob": 1.0,
                "prime_on": "well_arrival", "port": 2, "reward_ul": 70,
                "max_topups": 3, "lick_debounce_ms": 150,
                "topup_cooldown_ms": 500, "min_confidence": 0.5,
                "first_reward": True, "first_reward_on": "well_arrival",
                "first_reward_max_topups": 0}]},
        "phase2a": {
            "label": "Phase 2a - stem-gated choice (prime at choice)",
            "session_limit": dict(_LIMIT),
            "rules": [{
                "id": "p2a_well_stem", "template": _WELL, "enabled": True,
                "credential": "choice_via_stem", "prime_on": "credential",
                "port": 2, "reward_ul": 70, "max_topups": 1,
                "lick_debounce_ms": 150, "topup_cooldown_ms": 500,
                "min_confidence": 0.5}]},
        "phase2b": {
            "label": "Phase 2b - stem-gated choice + anti-bias (prime at choice)",
            "session_limit": dict(_LIMIT),
            "rules": [{
                "id": "p2b_well_stem_bias", "template": _WELL, "enabled": True,
                "credential": "choice_via_stem", "prime_on": "credential",
                "port": 2, "reward_ul": 70, "max_topups": 0,
                "lick_debounce_ms": 150, "topup_cooldown_ms": 500,
                "min_confidence": 0.5,
                "debias": {"mode": "uniform", "min": 3, "max": 5}}]},
    },
}


def _without_well_min_confidence(config):
    """The one edit made by hand to the shipped file (owner): the well rule
    never read ``min_confidence``."""
    out = copy.deepcopy(config)
    for prof in out["profiles"].values():
        for rule in prof["rules"]:
            rule.pop("min_confidence", None)
    return out


def _committed():
    with open(os.path.join(HOST, "rules.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _strip_docs(config):
    return {k: v for k, v in config.items() if not k.startswith("_")}


class TablesMatchTheEngineTest(unittest.TestCase):
    """The tables list the values the constructors use when a field is
    left out, so filling a rule in changes nothing."""

    def test_template_names(self):
        self.assertEqual(rd.WELL_TEMPLATE, WellRewardWithExcursionRule.TEMPLATE)
        self.assertEqual(rd.PRIME_TEMPLATE, PrimeAndLickTopupRule.TEMPLATE)

    def test_defaults_block_equals_engine_defaults(self):
        self.assertEqual(rd.DEFAULTS_BLOCK, EngineDefaults().__dict__)
        self.assertEqual(EngineDefaults.from_dict({}).__dict__,
                         rd.DEFAULTS_BLOCK)

    def test_well_table_equals_the_well_rule(self):
        d = EngineDefaults(topup_cooldown_ms=432)
        rule = build_rule({"template": rd.WELL_TEMPLATE}, d)
        t = rd.RULE_TABLES[rd.WELL_TEMPLATE]
        self.assertEqual(rule.enabled, t["enabled"])
        self.assertEqual(rule.credential, t["credential"])
        self.assertEqual(rule._trigger.nonstem_reward_prob,
                         t["nonstem_reward_prob"])
        self.assertEqual(rule.prime_on, t["prime_on"])
        self.assertEqual(rule.port, t["port"])
        self.assertEqual(rule.pulse_ms, t["pulse_ms"])
        self.assertEqual(rule._dispenser.max_topups, t["max_topups"])
        self.assertEqual(rule._dispenser.lick_debounce_ms,
                         t["lick_debounce_ms"])
        self.assertEqual(t["topup_cooldown_ms"],
                         rd.FromDefaults("topup_cooldown_ms"))
        self.assertEqual(rule._dispenser.topup_cooldown_ms, 432)
        self.assertFalse(rule._trigger._debias_enabled)
        self.assertIsNone(t["debias"])
        self.assertEqual(
            (rule._first.enabled, rule._first.mode, rule._first.max_topups),
            (t["first_reward"], t["first_reward_on"],
             t["first_reward_max_topups"]))
        self.assertIsNone(t["reward_ul"])
        self.assertIsNone(t["seed"])

    def test_prime_table_equals_the_prime_rule(self):
        d = EngineDefaults(min_confidence=0.7, topup_cooldown_ms=321,
                           rearm_refractory_ms=4321)
        rule = build_rule({"template": rd.PRIME_TEMPLATE,
                           "landmark": {"kind": "well", "index": 2},
                           "radius_cm": 5.0, "port": 1}, d)
        t = rd.RULE_TABLES[rd.PRIME_TEMPLATE]
        self.assertEqual(rule.enabled, t["enabled"])
        self.assertEqual(rule.pulse_ms, t["pulse_ms"])
        self.assertEqual(rule.max_topups, t["max_topups"])
        self.assertEqual(rule.lick_debounce_ms, t["lick_debounce_ms"])
        self.assertEqual(rule.rearm_on_exit, t["rearm_on_exit"])
        self.assertEqual((rule.min_conf, rule.topup_cooldown_ms,
                          rule.rearm_refractory_ms), (0.7, 321, 4321))
        for key in ("min_confidence", "topup_cooldown_ms",
                    "rearm_refractory_ms"):
            self.assertEqual(t[key], rd.FromDefaults(key))
        for key in ("landmark", "radius_cm", "port"):
            self.assertIs(t[key], rd.REQUIRED)

    def test_debias_table_equals_the_trigger(self):
        rule = build_rule({"template": rd.WELL_TEMPLATE,
                           "credential": "choice_via_stem",
                           "debias": {"mode": "fixed"}}, EngineDefaults())
        trig = rule._trigger
        self.assertEqual(
            (trig._debias_mode, trig._debias_n, trig._debias_min,
             trig._debias_max),
            tuple(rd.DEBIAS_TABLE[k] for k in ("mode", "n", "min", "max")))
        self.assertIsNone(rd.DEBIAS_TABLE["seed"])

    def test_builtin_pulse_ms(self):
        self.assertEqual(rd.builtin_pulse_ms(rd.WELL_TEMPLATE), 300)
        self.assertEqual(rd.builtin_pulse_ms(rd.PRIME_TEMPLATE), 150)
        self.assertEqual(rd.builtin_pulse_ms("unknown"), 300)


class CompleteTest(unittest.TestCase):

    def test_a_bare_well_rule_gets_every_field_in_table_order(self):
        cfg = rd.complete_rules_config(
            {"rules": [{"id": "w", "template": rd.WELL_TEMPLATE}]})
        rule = cfg["rules"][0]
        self.assertEqual(list(rule),
                         ["id", "template"] + list(rd.RULE_TABLES[rd.WELL_TEMPLATE]))
        self.assertEqual(rule["topup_cooldown_ms"], 500)
        self.assertIsNone(rule["debias"])
        self.assertEqual(cfg["defaults"], rd.DEFAULTS_BLOCK)

    def test_written_values_win_and_extra_keys_are_kept(self):
        rule = rd.complete_rule(
            {"id": "w", "template": rd.WELL_TEMPLATE, "max_topups": 0,
             "note_for_humans": "kept"}, rd.DEFAULTS_BLOCK)
        self.assertEqual(rule["max_topups"], 0)
        self.assertEqual(rule["note_for_humans"], "kept")

    def test_a_required_field_left_out_stays_out(self):
        rule = rd.complete_rule({"template": rd.PRIME_TEMPLATE, "port": 1},
                                rd.DEFAULTS_BLOCK)
        self.assertNotIn("landmark", rule)
        self.assertNotIn("radius_cm", rule)
        self.assertEqual(rule["min_confidence"], 0.5)

    def test_an_unknown_template_is_left_as_it_is(self):
        rule = {"id": "x", "template": "nope", "anything": 1}
        self.assertEqual(rd.complete_rule(rule, rd.DEFAULTS_BLOCK), rule)

    def test_a_profile_defaults_block_is_merged_key_by_key(self):
        cfg = rd.complete_rules_config({
            "defaults": {"topup_cooldown_ms": 400},
            "profiles": {
                "a": {"defaults": {"min_confidence": 0.9},
                      "rules": [{"id": "p", "template": rd.PRIME_TEMPLATE,
                                 "landmark": {}, "radius_cm": 1, "port": 0}]},
                "b": {"rules": [{"id": "w", "template": rd.WELL_TEMPLATE}]}}})
        a = cfg["profiles"]["a"]
        self.assertEqual(a["defaults"], dict(rd.DEFAULTS_BLOCK,
                                             topup_cooldown_ms=400,
                                             min_confidence=0.9))
        self.assertEqual((a["rules"][0]["min_confidence"],
                          a["rules"][0]["topup_cooldown_ms"]), (0.9, 400))
        b = cfg["profiles"]["b"]
        self.assertNotIn("defaults", b)
        self.assertEqual(b["rules"][0]["topup_cooldown_ms"], 400)
        self.assertEqual(rd.profile_defaults(cfg, "a")["min_confidence"], 0.9)
        self.assertEqual(rd.profile_defaults(cfg, "b")["min_confidence"], 0.5)

    def test_old_key_names_are_translated(self):
        cfg = rd.complete_rules_config({
            "defaults": {"cooldown_ms": 700},
            "rules": [
                {"id": "w", "template": rd.WELL_TEMPLATE, "cooldown_ms": 250,
                 "prime_on_arrival": False},
                {"id": "p", "template": rd.PRIME_TEMPLATE, "landmark": {},
                 "radius_cm": 1, "port": 0, "cooldown_ms": 260}]})
        self.assertEqual((cfg["defaults"]["topup_cooldown_ms"],
                          cfg["defaults"]["rearm_refractory_ms"]), (700, 700))
        well, prime = cfg["rules"]
        self.assertEqual((well["topup_cooldown_ms"], well["prime_on"]),
                         (250, "well_lick"))
        self.assertNotIn("cooldown_ms", well)
        self.assertNotIn("prime_on_arrival", well)
        self.assertEqual((prime["topup_cooldown_ms"],
                          prime["rearm_refractory_ms"]), (260, 260))

    def test_an_old_name_does_not_beat_the_new_one(self):
        rule = rd.complete_rule(
            {"template": rd.WELL_TEMPLATE, "prime_on": "credential",
             "prime_on_arrival": False}, rd.DEFAULTS_BLOCK)
        self.assertEqual(rule["prime_on"], "credential")

    def test_debias_present_is_completed_absent_or_empty_is_null(self):
        def debias(value):
            rule = {"template": rd.WELL_TEMPLATE}
            if value != "absent":
                rule["debias"] = value
            return rd.complete_rule(rule, rd.DEFAULTS_BLOCK)["debias"]
        self.assertIsNone(debias("absent"))
        self.assertIsNone(debias({}))
        self.assertIsNone(debias(None))
        self.assertEqual(debias({"mode": "uniform", "min": 2, "max": 6}),
                         {"mode": "uniform", "n": 3, "min": 2, "max": 6,
                          "seed": None})

    def test_the_input_is_not_modified(self):
        raw = copy.deepcopy(SHIPPED_BEFORE)
        rd.complete_rules_config(raw)
        self.assertEqual(raw, SHIPPED_BEFORE)

    def test_completing_twice_changes_nothing(self):
        once = rd.complete_rules_config(SHIPPED_BEFORE)
        self.assertEqual(rd.complete_rules_config(once), once)

    def test_a_null_seed_falls_back_to_the_debias_seed(self):
        def first_caps(params):
            rule = build_rule(dict(params, template=rd.WELL_TEMPLATE,
                                   credential="choice_via_stem"),
                              EngineDefaults())
            return [rule._trigger._rng.random() for _ in range(3)]
        debias = {"mode": "uniform", "min": 3, "max": 5, "seed": 11}
        self.assertEqual(first_caps({"debias": debias}),
                         first_caps({"debias": debias, "seed": None}))
        unseeded = dict(debias, seed=None)
        self.assertEqual(first_caps({"debias": debias, "seed": None}),
                         first_caps({"debias": unseeded, "seed": 11}))


class StrictCheckTest(unittest.TestCase):

    def test_the_committed_file_passes(self):
        rd.check_unknown_keys(_committed())

    def _refused(self, config):
        with self.assertRaises(ValueError) as cm:
            rd.check_unknown_keys(config)
        return str(cm.exception)

    def test_the_old_shipped_file_is_refused_for_the_unused_min_confidence(self):
        msg = self._refused(SHIPPED_BEFORE)
        self.assertIn("profiles.phase1.rules.p1_well_choice.min_confidence",
                      msg)
        self.assertIn("docs/decisions/0282", msg)
        rd.check_unknown_keys(_without_well_min_confidence(SHIPPED_BEFORE))

    def test_a_typo_anywhere_is_named(self):
        cfg = copy.deepcopy(_committed())
        cfg["verison"] = 2
        cfg["defaults"]["min_confidense"] = 0.5
        prof = cfg["profiles"]["phase2b"]
        prof["lable"] = "x"
        prof["rules"][0]["max_topup"] = 1
        prof["rules"][0]["debias"]["maxx"] = 5
        msg = self._refused(cfg)
        for path in ("verison", "defaults.min_confidense",
                     "profiles.phase2b.lable",
                     "profiles.phase2b.rules.p2b_well_stem_bias.max_topup",
                     "profiles.phase2b.rules.p2b_well_stem_bias.debias.maxx"):
            self.assertIn(path, msg)

    def test_old_key_names_are_refused_with_the_new_name(self):
        msg = self._refused({"rules": [
            {"id": "w", "template": rd.WELL_TEMPLATE, "cooldown_ms": 500,
             "prime_on_arrival": True}]})
        self.assertIn("rules.w.cooldown_ms (old name: use topup_cooldown_ms",
                      msg)
        self.assertIn("rules.w.prime_on_arrival (old name: use prime_on)", msg)

    def test_documentation_keys_and_unknown_templates_pass(self):
        rd.check_unknown_keys({
            "_schema": {}, "_note": "x",
            "defaults": {"_why": "x"},
            "rules": [{"template": rd.WELL_TEMPLATE, "_comment": "x"},
                      {"template": "left to the rule builder", "odd": 1}]})

    def test_a_landmark_rule_may_hold_min_confidence(self):
        rd.check_unknown_keys({"rules": [
            {"template": rd.PRIME_TEMPLATE, "landmark": {}, "radius_cm": 1,
             "port": 0, "min_confidence": 0.6}]})


class MalformedBlockTest(unittest.TestCase):
    """A ``debias`` or ``defaults`` that is neither empty nor a block is
    refused, as building the rule refused it before ADR-0282; it must not
    silently mean "no cap" / "the file's defaults"."""

    def _phase2b(self, debias):
        cfg = copy.deepcopy(_committed())
        cfg["profiles"]["phase2b"]["rules"][0]["debias"] = debias
        return cfg

    def test_a_mistyped_debias_is_refused(self):
        for bad in ("uniform", [3, 5], 3, True):
            with self.subTest(debias=bad):
                with self.assertRaises(ValueError) as cm:
                    rd.complete_rules_config(self._phase2b(bad))
                self.assertIn("p2b_well_stem_bias's debias must be a block",
                              str(cm.exception))

    def test_an_empty_debias_still_means_no_cap(self):
        for empty in (None, {}, "", [], 0, False):
            with self.subTest(debias=empty):
                done = rd.complete_rules_config(self._phase2b(empty))
                [rule] = done["profiles"]["phase2b"]["rules"]
                self.assertIsNone(rule["debias"])

    def test_a_mistyped_defaults_block_is_refused(self):
        cfg = copy.deepcopy(_committed())
        cfg["profiles"]["phase1"]["defaults"] = "oops"
        with self.assertRaises(ValueError) as cm:
            rd.complete_rules_config(cfg)
        self.assertIn("profile phase1's defaults must be a block",
                      str(cm.exception))
        cfg = copy.deepcopy(_committed())
        cfg["defaults"] = [500]
        with self.assertRaisesRegex(ValueError, "defaults must be a block"):
            rd.complete_rules_config(cfg)

    def test_an_empty_defaults_block_uses_the_file_defaults(self):
        cfg = copy.deepcopy(_committed())
        cfg["profiles"]["phase1"]["defaults"] = None
        done = rd.complete_rules_config(cfg)
        self.assertEqual(rd.profile_defaults(done, "phase1"),
                         done["defaults"])


class CommittedFileTest(unittest.TestCase):

    def test_the_committed_file_is_the_old_one_completed(self):
        """host/rules.json is the pre-0282 file with the unused well
        min_confidence removed, completed and liquid declared (ADR-0289)."""
        expected = rd.complete_rules_config(
            _without_well_min_confidence(SHIPPED_BEFORE))
        for profile in expected["profiles"].values():
            profile["reward_liquid"] = "sucrose_10pct"
        actual = _strip_docs(_committed())
        actual["profiles"] = rd.legacy_profiles(actual)
        self.assertEqual(actual, expected)

    def test_the_committed_file_is_already_complete(self):
        committed = _committed()
        self.assertEqual(rd.complete_rules_config(committed), committed)


# ------------------------------------------------------- equivalence (0282)
# One scripted run: laps on both sides, stem and return-arm approaches,
# licks at the well. ``L`` = lick.
_PATH = (
    [tw.P_HUB, "L", tw.P_STEM, tw.P_JUNCTION, tw.P_LCHOICE, "L",
     tw.P_LRETURN, tw.P_HUB, "L", "L", "L"]
    + [tw.P_STEM, tw.P_JUNCTION, tw.P_RCHOICE, tw.P_RRETURN, tw.P_HUB,
       "L", "L"] * 2
    + [tw.P_LRETURN, tw.P_LCHOICE, tw.P_LRETURN, tw.P_HUB, "L"]
    + [tw.P_STEM, tw.P_JUNCTION, tw.P_LCHOICE, tw.P_LRETURN, tw.P_HUB,
       "L", "L"] * 7
    + [tw.P_STEM, tw.P_JUNCTION, tw.P_RCHOICE, tw.P_RRETURN, tw.P_HUB, "L"]
)


def _engine(config, profile):
    """The engine the Rules tab builds for ``profile`` (rules_view
    ``_build_engine_for_active``), with its rewards sized as at Arm."""
    prof = config["profiles"][profile]
    defaults = EngineDefaults.from_dict(
        prof.get("defaults") or config.get("defaults"))
    rules = prof["rules"]
    engine = RulesEngine.from_config({"version": 2, "enabled": True,
                                      "defaults": defaults.__dict__,
                                      "rules": rules})
    rewards = resolve_rule_rewards(rules, liquid=SUCROSE, animal="000")
    apply_rule_rewards(engine, rewards)
    engine.enabled = True
    return engine, rewards


def _decisions(config, profile):
    """Every reward intent and logged event of the scripted run, with a fixed
    random generator so the anti-bias draw is the same both ways."""
    real_random = random.Random
    with mock.patch("tmaze.core.reward.reward_dispenser.random.Random",
                    lambda _seed=None: real_random(1234)):
        engine, rewards = _engine(config, profile)
    engine.set_first_reward_allowed(True)
    est = MazeStateEstimator(tw.make_zone_map(),
                             MazeStateParams(min_dwell_ticks=1))
    te = TaskEvents()
    t, last_tick, out = 0.0, 0.0, []
    for step in _PATH:
        if step == "L":
            acts = engine.event("1,L,2,1", last_tick + 0.01)
        else:
            frame = te.update(est.update(tw.tr(*step), t))
            acts = engine.tick(None, [], None, t, task=frame)
            last_tick = t
            t += 0.6
        for a in acts:
            if isinstance(a, FireReward):
                out.append(("fire", round(t, 3), a.port, a.ms, a.rule_id,
                            a.reason))
            elif isinstance(a, LogEvent):
                out.append(("log", round(t, 3), a.name, a.rule_id,
                            json.dumps(a.detail, sort_keys=True, default=str)))
    return [r.as_dict() for r in rewards], out


class SameRewardDecisionsTest(unittest.TestCase):
    """Acceptance (smaller Phase 4 plan, WP-4M8d1b): the engine built from
    the shipped file as it was and from the committed complete file makes
    identical reward decisions, for each shaping profile."""

    def test_each_shipped_profile_decides_the_same(self):
        before = SHIPPED_BEFORE
        after = _committed()
        for profile in ("phase1", "phase2a", "phase2b"):
            with self.subTest(profile=profile):
                old_rewards, old = _decisions(before, profile)
                new_rewards, new = _decisions(after, profile)
                self.assertEqual(new_rewards, old_rewards)
                self.assertEqual(new, old)
                self.assertTrue(any(d[0] == "fire" for d in old),
                                "the scripted run must pay out")

    def test_the_roster_volume_sizes_the_same_width(self):
        before = SHIPPED_BEFORE["profiles"]["phase1"]["rules"]
        after = _committed()["profiles"]["phase1"]["rules"]
        for roster in (None, 60.0):
            with self.subTest(roster=roster):
                self.assertEqual(
                    [r.as_dict() for r in resolve_rule_rewards(
                        after, liquid=SUCROSE, roster_ul=roster)],
                    [r.as_dict() for r in resolve_rule_rewards(
                        before, liquid=SUCROSE, roster_ul=roster)])

    def test_a_rule_without_a_width_fires_the_same_once_completed(self):
        bare = [{"id": "w", "template": rd.WELL_TEMPLATE},
                {"id": "p", "template": rd.PRIME_TEMPLATE, "landmark": {},
                 "radius_cm": 1, "port": 0}]
        done = [rd.complete_rule(r, rd.DEFAULTS_BLOCK) for r in bare]
        self.assertEqual(
            [r.as_dict() for r in resolve_rule_rewards(done, liquid=SUCROSE)],
            [r.as_dict() for r in resolve_rule_rewards(bare, liquid=SUCROSE)])
        self.assertEqual([r["pulse_ms"] for r in done], [300, 150])


if __name__ == "__main__":
    unittest.main()
