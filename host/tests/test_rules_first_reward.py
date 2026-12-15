"""
test_rules_first_reward.py - the one-off first reward of a shaping session
(docs/decisions/0272), headless.

Drives the real RulesEngine + maze-state estimator + task-event layer over
synthetic positions (the harness of test_well_reward.py) and checks: it fires
once on arrival (or first lick), never twice; top-ups 0 by default and N when
set; a rat in the hub when it becomes owed must leave the hub first; an earned
reward that fires first wins; a blocked first reward is offered again at the
next arrival; nothing fires while not owed or in a profile without it; and the
field checks. Run from host/:

    python -m unittest tests.test_rules_first_reward
"""

from __future__ import annotations

import json
import os
import unittest

from tmaze.core.rules_engine import (
    EngineDefaults, FireReward, RulesEngine, build_rule,
    validate_profile_rules)
from tests.test_well_reward import (
    Harness, P_HUB, P_JUNCTION, P_LCHOICE, P_LRETURN, P_STEM, fires)

# In the hub but outside the well area (hub x 0.35-0.65, y 0.80-1.00; well
# x 0.40-0.60, y 0.88-1.00 in the harness zone map).
P_HUB_EDGE = (370, 820)
LEFT_LAP_TO_WELL = [P_STEM, P_JUNCTION, P_LCHOICE, P_LRETURN, P_HUB]


def first(acts):
    return [a for a in fires(acts) if a.reason.startswith("first_reward")]


def make(rule=None, allowed=True):
    base = {"credential": "choice", "first_reward": True, "max_topups": 3}
    base.update(rule or {})
    h = Harness(base)
    h.eng.set_first_reward_allowed(allowed)
    return h


class TestArrival(unittest.TestCase):
    def test_fires_once_on_first_arrival_outside_the_hub(self):
        h = make()
        h.step(P_STEM)                              # first look: not in the hub
        a = h.step(P_HUB)                           # arrives at the well
        self.assertEqual([f.reason for f in first(a)], ["first_reward"])
        self.assertEqual(first(a)[0].port, 2)
        self.assertEqual(first(a)[0].ms, 300)       # the rule's own width
        h.eng.first_reward_delivered("well", True)
        a = h.run([P_STEM, P_HUB])                  # leaves and comes back
        self.assertEqual(first(a), [])

    def test_uncredited_arrival_without_the_setting_pays_nothing(self):
        h = make({"first_reward": False})
        h.step(P_STEM)
        self.assertEqual(fires(h.step(P_HUB)), [])

    def test_not_owed_never_fires(self):
        h = make(allowed=False)
        a = h.run([P_STEM, P_HUB, P_STEM, P_HUB])
        self.assertEqual(fires(a), [])
        self.assertEqual(fires(h.lick()), [])

    def test_a_stale_owed_flag_cannot_fire_twice(self):
        h = make()
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)
        # Still "allowed" (the tab has not caught up), no result yet.
        self.assertEqual(first(h.run([P_STEM, P_HUB])), [])

    def test_a_new_owed_period_starts_afresh(self):
        h = make()
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)
        h.eng.first_reward_delivered("well", True)
        h.eng.set_first_reward_allowed(False)       # delivered: ends it
        h.step(P_STEM)
        h.eng.set_first_reward_allowed(True)        # the next session's Start
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)


class TestRatAlreadyInTheHub(unittest.TestCase):
    def test_at_the_well_waits_for_a_hub_exit(self):
        h = make()
        h.step(P_HUB)                               # in the hub when owed
        self.assertEqual(first(h.run([P_HUB_EDGE, P_HUB])), [])  # never left
        h.step(P_STEM)                              # leaves the hub
        self.assertEqual(len(first(h.step(P_HUB))), 1)

    def test_elsewhere_in_the_hub_waits_too(self):
        h = make()
        h.step(P_HUB_EDGE)
        self.assertEqual(first(h.step(P_HUB)), [])
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)

    def test_a_gate_reopen_looks_again(self):
        h = make()
        h.step(P_STEM)
        h.eng.set_first_reward_allowed(False)       # gate shut, still owed
        h.step(P_HUB)
        h.eng.set_first_reward_allowed(True)        # reopens with rat at well
        self.assertEqual(first(h.run([P_HUB, P_HUB_EDGE, P_HUB])), [])
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)


class TestLickMode(unittest.TestCase):
    def test_fires_at_the_first_lick_not_on_arrival(self):
        h = make({"first_reward_on": "well_lick"})
        h.step(P_STEM)
        self.assertEqual(first(h.step(P_HUB)), [])
        self.assertEqual([f.reason for f in first(h.lick())], ["first_reward"])
        h.eng.first_reward_delivered("well", True)
        self.assertEqual(first(h.lick()), [])       # 0 top-ups by default

    def test_a_lick_away_from_the_well_does_nothing(self):
        h = make({"first_reward_on": "well_lick"})
        h.step(P_STEM)
        self.assertEqual(first(h.lick()), [])


class TestTopups(unittest.TestCase):
    def test_none_by_default(self):
        h = make()
        h.step(P_STEM)
        h.step(P_HUB)
        h.eng.first_reward_delivered("well", True)
        self.assertEqual(fires(h.lick()), [])

    def test_up_to_n_in_the_same_visit(self):
        h = make({"first_reward_max_topups": 2})
        h.step(P_STEM)
        h.step(P_HUB)
        h.eng.first_reward_delivered("well", True)
        h.eng.set_first_reward_allowed(False)       # the tab: delivered
        reasons = [f.reason for f in first(h.lick()) + first(h.lick())
                   + first(h.lick())]
        self.assertEqual(reasons, ["first_reward_topup"] * 2)

    def test_spaced_by_the_cooldown(self):
        h = make({"first_reward_max_topups": 2, "topup_cooldown_ms": 1000})
        h.step(P_STEM)
        h.step(P_HUB)
        self.assertEqual(first(h.lick()), [])       # 10 ms after the fire
        h.step(P_HUB)
        h.t += 1.0
        h.step(P_HUB)
        self.assertEqual(len(first(h.lick())), 1)

    def test_not_after_the_visit_ends(self):
        h = make({"first_reward_max_topups": 2})
        h.step(P_STEM)
        h.step(P_HUB)
        h.eng.first_reward_delivered("well", True)
        h.run([P_STEM, P_HUB])
        self.assertEqual(first(h.lick()), [])


class TestEarnedFirst(unittest.TestCase):
    def test_an_earned_prime_on_the_same_arrival_wins(self):
        h = make()
        h.step(P_STEM)
        a = h.run(LEFT_LAP_TO_WELL[1:])             # credit on the way
        self.assertEqual([f.reason for f in fires(a)], ["prime"])

    def test_an_earned_lick_prime_on_the_same_lick_wins(self):
        h = make({"prime_on": "well_lick", "first_reward_on": "well_lick"})
        h.step(P_STEM)
        h.run(LEFT_LAP_TO_WELL[1:])
        self.assertEqual([f.reason for f in fires(h.lick())], ["prime"])


class TestBlocked(unittest.TestCase):
    def test_offered_again_at_the_next_arrival(self):
        h = make()
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)
        h.eng.first_reward_delivered("well", False)     # backstop / send fail
        self.assertEqual(first(h.step(P_HUB)), [])      # same visit: no
        h.step(P_STEM)
        self.assertEqual(len(first(h.step(P_HUB))), 1)  # next arrival

    def test_lick_mode_waits_for_the_next_visit(self):
        h = make({"first_reward_on": "well_lick"})
        h.step(P_STEM)
        h.step(P_HUB)
        self.assertEqual(len(first(h.lick())), 1)
        h.eng.first_reward_delivered("well", False)
        h.step(P_HUB)
        self.assertEqual(first(h.lick()), [])
        h.run([P_STEM, P_HUB])
        self.assertEqual(len(first(h.lick())), 1)


class TestFields(unittest.TestCase):
    def _well(self, **kw):
        rule = {"id": "w", "template": "well_reward_with_excursion",
                "credential": "choice", "port": 2, "pulse_ms": 300}
        rule.update(kw)
        return rule

    def test_good_values_build(self):
        build_rule(self._well(first_reward=True, first_reward_on="well_lick",
                              first_reward_max_topups=2), EngineDefaults())

    def test_bad_values_are_refused(self):
        for kw in ({"first_reward": "yes"},
                   {"first_reward": True, "first_reward_on": "both"},
                   {"first_reward": True, "first_reward_on": "credential"},
                   {"first_reward": True, "first_reward_max_topups": -1},
                   {"first_reward": True, "first_reward_max_topups": 1.5},
                   {"first_reward": True, "first_reward_max_topups": True}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                validate_profile_rules([self._well(**kw)], None)

    def test_the_landmark_rule_refuses_it(self):
        rule = {"id": "c", "template": "prime_and_lick_topup",
                "landmark": {"kind": "well", "index": 2}, "radius_cm": 8,
                "port": 2, "first_reward": True}
        with self.assertRaisesRegex(ValueError, "first_reward is only for"):
            build_rule(rule, EngineDefaults())
        build_rule(dict(rule, first_reward=False), EngineDefaults())

    def test_status_shows_it_only_when_set(self):
        self.assertIn("first_reward", make().eng.status()[0])
        self.assertNotIn("first_reward",
                         make({"first_reward": False}).eng.status()[0])

    def test_engine_reports_whether_a_rule_has_it(self):
        self.assertTrue(make().eng.has_first_reward())
        self.assertFalse(make({"first_reward": False}).eng.has_first_reward())
        self.assertFalse(make({"enabled": False}).eng.has_first_reward())


class TestShippedProfiles(unittest.TestCase):
    """host/rules.json as committed: Phase 1 gives the first reward on
    arrival with no top-ups; Phase 2a and 2b do not give one."""

    def test_only_phase1_and_habituation_have_it(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "rules.json")
        with open(path, encoding="utf-8") as fh:
            config = json.load(fh)
        has = {}
        for name, profile in config["profiles"].items():
            eng = RulesEngine.from_config(
                {"version": 2, "defaults": config.get("defaults", {}),
                 "rules": profile["rules"]})
            has[name] = eng.has_first_reward()
        self.assertEqual(has, {"phase1": True, "phase2a": False, "phase2b": False,
                               "pilot_habituation": True, "pilot_guided": False,
                               "pilot_independent": False})
        [rule] = config["profiles"]["phase1"]["rules"]
        self.assertEqual((rule["first_reward_on"],
                          rule["first_reward_max_topups"]),
                         ("well_arrival", 0))


if __name__ == "__main__":
    unittest.main()
