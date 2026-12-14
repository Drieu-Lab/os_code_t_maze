"""Shaping reward typed in microlitres (docs/decisions/0263).

The Rules tab sizes each rule's reward when "Arm rules" is ticked: the rat's
roster ``reward_ul``, else the profile rule's ``reward_ul``, else its typed
``pulse_ms``. A volume becomes a width through the measured calibration with
the same two steps the cued task uses. These tests check that precedence, that
70 uL of sucrose at the centre fires what the cued task would fire, and the
refusals.

Run from host/:  python -m unittest tests.test_rules_reward_ul
"""

import json
import os
import shutil
import tempfile
import unittest

from tmaze.core import rules_engine as re_
from tmaze.core.phase3 import session_cap
from tmaze.core.reward import reward_volume
from tmaze.core.session import session_start
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUCROSE = "sucrose_10pct"

# The measured central 10% sucrose points either side of 70 uL, and the
# water seed row (no pulses measured), in the real file's layout.
_CALIBRATION_CSV = (
    "# schema_version=1\n"
    "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
    "center,sucrose_10pct,300,55.666666666666664,10,556.6666666666666,"
    "2026-08-11,RJ,\n"
    "center,sucrose_10pct,400,77.66666666666667,10,776.6666666666666,"
    "2026-08-11,RJ,\n"
    "center,water,300,60,0,0,2026-06-30,,seed\n")


def _well(**extra):
    rule = {"id": "well", "template": "well_reward_with_excursion",
            "enabled": True, "port": 2, "credential": "choice"}
    rule.update(extra)
    return rule


def _prime(**extra):
    rule = {"id": "prime", "template": "prime_and_lick_topup",
            "enabled": True, "port": 2,
            "landmark": {"kind": "well", "index": 2}, "radius_cm": 5.0}
    rule.update(extra)
    return rule


class _CalibrationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_rules_reward_ul_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        path = os.path.join(self.tmp, "reward_calibration.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(_CALIBRATION_CSV)
        reward_volume.reload_calibration(path)
        self.addCleanup(reward_volume.reload_calibration,
                        reward_volume.default_calibration_path())


class MeasuredCurveTest(_CalibrationCase):
    def test_only_measured_rows_count_as_a_curve(self):
        self.assertTrue(reward_volume.has_measured_curve("center", SUCROSE))
        self.assertTrue(reward_volume.has_measured_curve(2, "10% sucrose"))
        self.assertFalse(reward_volume.has_measured_curve("center", "water"))
        self.assertFalse(reward_volume.has_measured_curve("left", SUCROSE))
        self.assertFalse(reward_volume.has_measured_curve("center", "juice"))


class ResolveRuleRewardsTest(_CalibrationCase):
    def test_70_ul_fires_what_the_cued_task_fires(self):
        [reward] = re_.resolve_rule_rewards(
            [_well(reward_ul=70)], liquid=SUCROSE, animal="000")
        self.assertEqual(reward.pulse_ms, 365)
        # The cued task: the roster's reward_ul through session_cap, then the
        # same inversion and rounding (phase3_controller._resolve_reward_pulse).
        ul, _source = session_cap.resolve_reward_ul(
            None, 70.0, session_cap.SessionCapConfig())
        cued = reward_volume.round_pulse_ms(reward_volume.pulse_ms_for_volume(
            ul, port=2, liquid=SUCROSE))
        self.assertEqual(reward.pulse_ms, cued)

    def test_the_roster_volume_wins_over_the_profile(self):
        [reward] = re_.resolve_rule_rewards(
            [_well(reward_ul=70)], liquid=SUCROSE, roster_ul=60.0,
            animal="600")
        self.assertEqual((reward.source, reward.reward_ul),
                         (re_.REWARD_SOURCE_ROSTER, 60.0))
        self.assertEqual(reward.pulse_ms, reward_volume.round_pulse_ms(
            reward_volume.pulse_ms_for_volume(60.0, port=2, liquid=SUCROSE)))
        self.assertEqual(reward.animal, "600")

    def test_the_roster_volume_wins_over_a_typed_width_too(self):
        [reward] = re_.resolve_rule_rewards(
            [_well(pulse_ms=250)], liquid=SUCROSE, roster_ul=70.0,
            animal="600")
        self.assertEqual((reward.source, reward.pulse_ms,
                          reward.ignored_pulse_ms),
                         (re_.REWARD_SOURCE_ROSTER, 365, 250))

    def test_no_roster_volume_uses_the_profile_volume(self):
        [reward] = re_.resolve_rule_rewards(
            [_well(reward_ul=70)], liquid=SUCROSE, roster_ul=None,
            animal="000")
        self.assertEqual((reward.source, reward.reward_ul, reward.pulse_ms),
                         (re_.REWARD_SOURCE_PROFILE_UL, 70.0, 365))

    def test_a_width_only_rule_fires_as_typed(self):
        rewards = re_.resolve_rule_rewards(
            [_well(pulse_ms=300), _prime()], liquid="juice")
        self.assertEqual([(r.source, r.pulse_ms, r.reward_ul) for r in rewards],
                         [(re_.REWARD_SOURCE_PROFILE_MS, 300, None),
                          (re_.REWARD_SOURCE_PROFILE_MS, 150, None)])

    def test_a_volume_wins_over_a_width_in_the_same_rule(self):
        [reward] = re_.resolve_rule_rewards(
            [_well(reward_ul=70, pulse_ms=250)], liquid=SUCROSE)
        self.assertEqual((reward.pulse_ms, reward.ignored_pulse_ms), (365, 250))
        text, _ = re_.describe_rule_rewards([reward])
        self.assertIn("pulse_ms 250 ignored", text)

    def test_the_built_in_width_beside_a_volume_is_not_called_ignored(self):
        # A complete rule always holds pulse_ms; the template's own width is
        # not something the operator typed (docs/decisions/0282).
        [reward] = re_.resolve_rule_rewards(
            [_well(reward_ul=70, pulse_ms=300)], liquid=SUCROSE)
        self.assertEqual((reward.pulse_ms, reward.ignored_pulse_ms),
                         (365, None))
        text, _ = re_.describe_rule_rewards([reward])
        self.assertNotIn("ignored", text)

    def test_disabled_rules_are_left_out(self):
        rewards = re_.resolve_rule_rewards(
            [_well(reward_ul=70, enabled=False), _prime(reward_ul=70)],
            liquid=SUCROSE)
        self.assertEqual([r.rule_id for r in rewards], ["prime"])

    def test_a_volume_without_a_measured_curve_is_refused(self):
        for liquid, port in (("water", 2), ("juice", 2), (SUCROSE, 1)):
            with self.subTest(liquid=liquid, port=port):
                with self.assertRaises(re_.RewardSizeError) as cm:
                    re_.resolve_rule_rewards(
                        [_well(reward_ul=70, port=port)], liquid=liquid)
                self.assertIn("no measured curve", str(cm.exception))

    def test_a_volume_the_curve_turns_into_no_time_is_refused(self):
        """ADR-0264 (WP-4G5): treated like a missing curve, where it used to
        fire 5 ms (round_pulse_ms never goes lower)."""
        path = os.path.join(self.tmp, "flat_start.csv")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(
                "# schema_version=1\n"
                "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,"
                "operator,notes\n"
                "center,sucrose_10pct,50,20,10,200,2026-08-11,RJ,\n"
                "center,sucrose_10pct,100,25,10,250,2026-08-11,RJ,\n")
        reward_volume.reload_calibration(path)
        with self.assertRaises(re_.RewardSizeError) as cm:
            re_.resolve_rule_rewards([_well(reward_ul=10)], liquid=SUCROSE)
        self.assertIn(
            "reward_calibration.csv gives no valve time above 0 ms for 10 uL "
            "of 10% sucrose at the center port, so the reward of rule 'well' "
            "cannot be sized", str(cm.exception))
        [reward] = re_.resolve_rule_rewards([_well(reward_ul=22)],
                                            liquid=SUCROSE)
        self.assertEqual(reward.pulse_ms, 70)

    def test_unmeasured_refusal_wording_is_unchanged(self):
        with self.assertRaises(re_.RewardSizeError) as cm:
            re_.resolve_rule_rewards([_well(reward_ul=70)], liquid="water")
        self.assertEqual(
            str(cm.exception),
            "reward_calibration.csv has no measured curve for water at the "
            "center port, so the 70 uL reward of rule 'well' cannot be sized. "
            "Check the Reward field (Session panel) names the liquid in the "
            "line, or measure that liquid with reward_calibrate.")

    def test_a_bad_roster_volume_is_refused(self):
        with self.assertRaises(re_.RewardSizeError) as cm:
            re_.resolve_rule_rewards([_well(reward_ul=70)], liquid=SUCROSE,
                                     roster_ul=0.0, animal="600")
        self.assertIn("Roster", str(cm.exception))


class RuleRewardUlTest(unittest.TestCase):
    def test_reward_ul_must_be_a_positive_number(self):
        self.assertIsNone(re_.rule_reward_ul({}))
        self.assertEqual(re_.rule_reward_ul({"reward_ul": "70"}), 70.0)
        for bad in (0, -5, "seventy", float("nan"), float("inf")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    re_.rule_reward_ul({"reward_ul": bad})

    def test_save_validation_refuses_a_bad_volume(self):
        with self.assertRaises(ValueError):
            re_.validate_profile_rules([_well(reward_ul=0)], None)
        re_.validate_profile_rules([_well(reward_ul=70)], None)

    def test_the_editor_offers_reward_ul_for_both_templates(self):
        for template, fields in re_.RULE_EDIT_FIELDS.items():
            with self.subTest(template=template):
                self.assertIn(("reward_ul", "float"), fields)


class ApplyRuleRewardsTest(_CalibrationCase):
    def _engine(self, rules):
        return re_.RulesEngine.from_config({"rules": rules})

    def test_widths_are_set_on_the_running_rules(self):
        rules = [_well(reward_ul=70), _prime(pulse_ms=200)]
        engine = self._engine(rules)
        self.assertEqual([r.pulse_ms for r in engine.rules], [0, 200])
        rewards = re_.resolve_rule_rewards(rules, liquid=SUCROSE)
        re_.apply_rule_rewards(engine, rewards)
        self.assertEqual([r.pulse_ms for r in engine.rules], [365, 200])

    def test_a_changed_rule_list_is_refused(self):
        engine = self._engine([_well(reward_ul=70)])
        rewards = re_.resolve_rule_rewards([_prime(reward_ul=70)],
                                           liquid=SUCROSE)
        with self.assertRaises(re_.RewardSizeError):
            re_.apply_rule_rewards(engine, rewards)


class DescribeRuleRewardsTest(unittest.TestCase):
    def _reward(self, source, ul=70.0, ms=365, animal="600"):
        return re_.ResolvedReward("well", 2, ms, source, ul, SUCROSE, animal)

    def test_roster_reward_line(self):
        text, from_roster = re_.describe_rule_rewards(
            [self._reward(re_.REWARD_SOURCE_ROSTER)])
        self.assertEqual(text, "Reward 70 uL = 365 ms (roster, rat 600; "
                               "10% sucrose, center port)")
        self.assertTrue(from_roster)

    def test_anything_else_is_not_from_the_roster(self):
        for source, ul in ((re_.REWARD_SOURCE_PROFILE_UL, 70.0),
                           (re_.REWARD_SOURCE_PROFILE_MS, None)):
            with self.subTest(source=source):
                text, from_roster = re_.describe_rule_rewards(
                    [self._reward(source, ul=ul, animal="")])
                self.assertFalse(from_roster)
                self.assertIn("(blank Animal ID)", text)
        self.assertEqual(re_.describe_rule_rewards([]), ("", False))

    def test_a_tab_arm_says_the_reward_was_typed(self):
        text, from_roster = re_.describe_rule_rewards(
            [self._reward(re_.REWARD_SOURCE_PROFILE_UL)], typed=True)
        self.assertEqual(text, "Reward 70 uL = 365 ms (typed on the Rules "
                               "tab; 10% sucrose, center port)")
        self.assertFalse(from_roster)
        text, _ = re_.describe_rule_rewards(
            [self._reward(re_.REWARD_SOURCE_PROFILE_MS, ul=None)], typed=True)
        self.assertEqual(text, "Reward 365 ms as typed on the Rules tab "
                               "(no volume in the box)")

    def test_several_rules_are_named(self):
        rewards = [self._reward(re_.REWARD_SOURCE_ROSTER),
                   re_.ResolvedReward("prime", 2, 365, re_.REWARD_SOURCE_ROSTER,
                                      70.0, SUCROSE, "600")]
        text, from_roster = re_.describe_rule_rewards(rewards)
        self.assertEqual([line.split(":")[0] for line in text.splitlines()],
                         ["well", "prime"])
        self.assertTrue(from_roster)


class ShippedFilesTest(unittest.TestCase):
    """The committed host/rules.json sizes to 365 ms on the committed
    calibration table, for every profile."""

    def setUp(self):
        reward_volume.reload_calibration(
            reward_volume.default_calibration_path())

    def test_every_shipped_profile_gives_70_ul_as_365_ms(self):
        with open(os.path.join(HOST, "rules.json"), encoding="utf-8") as fh:
            config = json.load(fh)
        for name, profile in config["profiles"].items():
            with self.subTest(profile=name):
                rules = profile["rules"]
                # The complete file holds the built-in width, which a volume
                # overrides with no "ignored" note (docs/decisions/0282).
                self.assertEqual({r["pulse_ms"] for r in rules}, {300})
                rewards = re_.resolve_rule_rewards(rules, liquid=SUCROSE)
                self.assertTrue(rewards)
                self.assertEqual({(r.source, r.reward_ul, r.pulse_ms,
                                   r.ignored_pulse_ms) for r in rewards},
                                 {(re_.REWARD_SOURCE_PROFILE_UL, 70.0, 365,
                                   None)})


class StartRefusalTest(unittest.TestCase):
    def test_rules_armed_for_another_rat_are_refused(self):
        refusal = session_start.rules_animal_mismatch_refusal(
            MODE_RULES, start_animal="601", armed_animal="600")
        self.assertEqual(refusal.status,
                         "blocked: rules armed for 600 - re-arm for 601")

    def test_same_rat_unarmed_or_phase3_is_not_refused(self):
        for mode, start, armed in ((MODE_RULES, "600", "600"),
                                   (MODE_RULES, "601", None),
                                   (MODE_PHASE3, "601", "600")):
            with self.subTest(mode=mode, start=start, armed=armed):
                self.assertIsNone(session_start.rules_animal_mismatch_refusal(
                    mode, start_animal=start, armed_animal=armed))

    def test_aliases_are_compared_through_the_roster(self):
        normalize = {"rat 600": "600", "600": "600"}.get
        self.assertIsNone(session_start.rules_animal_mismatch_refusal(
            MODE_RULES, start_animal="Rat 600", armed_animal="600",
            normalize=lambda raw: normalize(raw.strip().lower())))

    def test_a_file_changed_since_arm_is_refused(self):
        refusal = session_start.rules_files_changed_refusal(
            MODE_RULES, ["animals.json"])
        self.assertIn("animals.json changed since the rules were armed",
                      refusal.status)
        self.assertIsNone(session_start.rules_files_changed_refusal(
            MODE_RULES, []))
        self.assertIsNone(session_start.rules_files_changed_refusal(
            MODE_PHASE3, ["animals.json"]))


if __name__ == "__main__":
    unittest.main()
