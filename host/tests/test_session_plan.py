"""WP-DC04: compare preparation with the pre-switch paths, without a GUI."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tests.test_well_reward import Harness, LEFT_LAP, fires
from tmaze.core import rules_defaults, rules_engine, rules_settings
from tmaze.core.phase3 import cued_presets, phase3_config, session_cap, settings_source
from tmaze.core.session.session_plan import Selection, SessionEdits, prepare
from tmaze.paths import host_dir


CUED = Selection("600", "phase3")
SHAPING = Selection("600", "rules", "phase1")
RULE = "rules.p1_well_choice."


def rows(items):
    return {r["setting"]: r for r in items}


class Preparation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.host = Path(temp.name)
        for name in ("phase3.json", "phase3_presets.json", "rules.json",
                     "reward_calibration.csv", "cue_calibration.json"):
            shutil.copyfile(host_dir() / name, self.host / name)
        self.roster = self.host / "animals.json"
        self.animals = [dict(id="600", aliases=["Rat 600"], high_tone_is_left=True,
                             daily_water_ml=8, reward_ul=70),
                        dict(id="601", high_tone_is_left=False, daily_water_ml=9,
                             task_preset="601")]
        self.save_roster()

    def save_roster(self):
        self.roster.write_text(json.dumps(dict(schema_version=6, animals=self.animals)),
                               encoding="utf-8")

    def read(self, filename):
        return json.loads((self.host / filename).read_bytes())

    def write(self, filename, data):
        (self.host / filename).write_text(json.dumps(data), encoding="utf-8")

    def plan(self, who=CUED, edits=None, loaded=None):
        return prepare(who, host=self.host, roster=self.roster, edits=edits,
                       loaded={2: "10% sucrose"} if loaded is None else loaded)

    def test_blank_and_all_shipped_presets_match_previous_effective_values(self):
        presets = cued_presets.load_presets(str(self.host / "phase3_presets.json"))
        self.assertTrue(presets.presets)
        base = phase3_config.load_phase3_config(str(self.host / "phase3.json"))
        # Before DC04 the standard file had just the 365 ms fallback.
        self.assertEqual(base["reward"].pop("reward_ul"), 70)
        base["reward"]["reward_ul"] = None
        for name in ["", *presets.presets]:
            with self.subTest(preset=name):
                self.animals[0]["task_preset"] = name
                self.save_roster()
                preset = presets.presets.get(name)
                probe = (preset or base)["sequence"]["probe_blocks"]["enabled"]
                old = settings_source.files_settings(
                    base, probe_on=probe, preset_name=name, preset=preset,
                    pulse_ms=365, pulse_source=session_cap.SOURCE_REWARD_UL,
                    roster_high_tone_is_left=True, reward_ul=70, daily_water_ml=8)
                plan = self.plan()
                self.assertEqual(plan.procedure, name or "phase3.json")
                new = rows(plan.values()["settings"])
                for r in old.rows:
                    key = r["setting"]
                    if key != "reward.reward_ul":
                        self.assertEqual(new[key]["value"], r["value"], key)
                    if key not in ("reward.reward_ul", "animals.reward_ul"):
                        self.assertEqual(new[key].get("in_effect"), r.get("in_effect"), key)
                self.assertEqual(new["reward.reward_ul"]["value"], 70)
                self.assertEqual(new["reward.reward_ul"]["source"], "phase3.json")
                self.assertFalse(new["animals.reward_ul"]["in_effect"])
                self.assertEqual(new["reward.pulse_ms"]["source"], "reward_calibration.csv")
                self.assertEqual(new["sequence.high_tone_is_left"]["source"], "animals.json")
                if name:
                    self.assertEqual(new["cue.stimulus"]["source"], "preset:" + name)

    def test_all_shaping_profiles_match_old_rules_and_limits(self):
        cfg = rules_defaults.complete_rules_config(self.read("rules.json"))
        for phase, profile in cfg["profiles"].items():
            with self.subTest(phase=phase):
                cfg["active_profile"] = phase
                rewards = rules_engine.resolve_rule_rewards(
                    profile["rules"], liquid="10% sucrose", roster_ul=70, animal="600")
                old = rules_settings.files_settings(
                    cfg, rewards=rewards, limit=profile["session_limit"],
                    roster_reward_ul=70, roster_daily_water_ml=8)
                plan = self.plan(Selection("600", "rules", phase))
                new = rows(plan.values()["settings"])
                for r in old["settings"]:
                    key = r["setting"]
                    self.assertEqual(new[key]["value"], r["value"], key)
                    if not key.startswith("animals."):
                        self.assertEqual(new[key].get("in_effect"), r.get("in_effect"), key)
                self.assertEqual(new["rules.active_profile"]["value"], phase)
                self.assertEqual(plan.daily_water_ml, 8)
                self.assertNotIn("in_effect", new["animals.daily_water_ml"])

    def test_animal_task_and_phase_switch_do_not_need_refresh(self):
        self.animals[0]["task_preset"] = "template_tones"
        self.save_roster()
        edits = SessionEdits(CUED, {"session_cap.max_trials": 93, "session_cap.max_minutes": 40})
        self.assertEqual(self.plan(edits=edits).values()["config"]["session_cap"]["max_trials"], 93)
        b = Selection("601", "phase3")
        self.assertEqual(self.plan(b, edits), self.plan(b))
        values = self.plan(b, edits).values()["config"]
        self.assertEqual((values["cue"]["stimulus"], values["sequence"]["high_tone_is_left"],
                          values["session_cap"]["max_trials"], values["session_cap"]["max_minutes"]),
                         ("am_noise", False, 120, 60))
        self.assertEqual(self.plan(SHAPING, edits), self.plan(SHAPING))
        edits = SessionEdits(SHAPING, {RULE + "reward_ul": 50})
        self.assertEqual(rows(self.plan(SHAPING, edits).values()["settings"])[RULE+"pulse_ms"]["value"], 275)
        for other in (Selection("601", "rules", "phase1"), Selection("600", "rules", "phase2b"), CUED):
            self.assertEqual(self.plan(other, edits), self.plan(other))
        self.assertEqual(self.plan(Selection("Rat 600", "phase3")), self.plan())

    def test_edits_belong_to_the_prepared_id_not_reassignable_text(self):
        for base, key, limit in ((CUED, "reward.", "session_cap.max_trials"),
                                 (SHAPING, RULE, "session_limit.max_rewards")):
            change = {key + "reward_ul": 50, limit: 93}
            for name in ("Rat 600", "600 "):
                typed = Selection(name, base.task, base.phase)
                with self.subTest(name=name, task=base.task):
                    with self.assertRaisesRegex(ValueError, "prepared animal"):
                        self.plan(typed, SessionEdits(typed, change))
                    edits = SessionEdits(self.plan(typed).selection, change)
                    used = rows(self.plan(typed, edits).values()["settings"])
                    self.assertEqual(used[key + "pulse_ms"]["value"], 275)
                    self.assertEqual(used[limit]["value"], 93)
        self.animals[0]["aliases"] = ["pilot"]
        self.save_roster()
        typed = Selection("pilot", "phase3")
        edits = SessionEdits(self.plan(typed).selection, {"reward.reward_ul": 50})
        self.animals[1]["aliases"] = self.animals[0].pop("aliases")
        self.save_roster()
        self.assertEqual(self.plan(typed, edits), self.plan(Selection("601", "phase3")))

    def test_distinct_active_tones_before_and_after_correction(self):
        cfg = self.read("phase3.json")
        cfg["sequence"]["high_tone_hz"] = 4000
        self.write("phase3.json", cfg)
        self.assertEqual(self.plan().values()["levels"], {"noise_gain_pct": 46})
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.plan(edits=SessionEdits(CUED, {"cue.stimulus": "tone"}))
        cfg["cue"]["stimulus"] = "tone"
        self.write("phase3.json", cfg)
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.plan()
        self.animals[0]["task_preset"] = "template_tones"
        self.save_roster()
        self.assertEqual(len(self.plan().values()["levels"]), 2)
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.plan(edits=SessionEdits(CUED, {"sequence.low_tone_hz": 8000}))
        cal = self.read("cue_calibration.json")
        cal["commanded_hz"]["8000"] = 4000
        self.write("cue_calibration.json", cal)
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.plan()

    def test_shaping_cap_matches_six_same_side_laps(self):
        who = Selection("600", "rules", "phase2b")
        key = "rules.p2b_well_stem_bias.debias"
        for mode, expected in (("none", 6), ("fixed", 3), ("uniform", 4)):
            changes = {key + ".mode": mode}
            if mode == "uniform":
                changes.update({key + ".min": 4, key + ".max": 4})
            with self.subTest(mode=mode):
                values = self.plan(who, SessionEdits(who, changes)).values()
                rule = values["config"]["profiles"]["phase2b"]["rules"][0]
                sim = Harness(rule)
                sim.eng.rules[0].set_pulse_ms(rule["pulse_ms"])
                requests = [r for point in LEFT_LAP * 6 for r in fires(sim.step(point))]
                self.assertEqual([r.ms for r in requests], [365] * expected)
                if mode == "none":
                    self.assertIsNone(rule["debias"])
                    self.assertEqual(rows(values["settings"])[key]["source"], "session")
        with self.assertRaisesRegex(ValueError, "debias"):
            self.plan(who, SessionEdits(who, {key + ".mode": "typo"}))
        cfg = self.read("rules.json")
        block = cfg["profiles"]["phase2b"]["rules"][0]["debias"]
        for mode in ("none", "typo"):
            block["mode"] = mode
            self.write("rules.json", cfg)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "debias"):
                self.plan(who)

    def test_no_silent_truncation_of_intervention_counts(self):
        for block, field in (("debias_blocks", "window"), ("debias_blocks", "min_errors"),
                             ("alternation_blocks", "max_block_len")):
            cfg = json.loads((host_dir() / "phase3.json").read_bytes())
            cfg["sequence"][block].update(enabled=True, **{field: 9.9})
            self.write("phase3.json", cfg)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.plan()
        cfg = self.read("rules.json")
        cfg["profiles"]["phase2b"]["rules"][0]["debias"].update(mode="fixed", n=3.9)
        self.write("rules.json", cfg)
        with self.assertRaisesRegex(ValueError, "debias"):
            self.plan(Selection("600", "rules", "phase2b"))

    def test_target_is_never_a_reward_and_an_edit_cannot_hide_it(self):
        self.animals[0].pop("reward_ul")
        self.save_roster()
        for selection, key, limit in ((CUED, "reward.", "session_cap.max_trials"),
                                      (SHAPING, RULE, "session_limit.max_rewards")):
            change = {limit: 93, key + "reward_ul": 50}
            edited = self.plan(selection, SessionEdits(selection, change))
            self.assertEqual(edited.daily_water_ml, 8)
            effective = rows(edited.values()["settings"])
            self.assertEqual(effective[key+"reward_ul"]["source"], "session")
            self.assertEqual(effective[key+"pulse_ms"]["value"], 275)
            self.assertEqual(edited.values()["edits"], change)
            for target in (None, 6, 9):
                self.animals[0]["daily_water_ml"] = target
                self.save_roster()
                plan = self.plan(selection)
                self.assertEqual(plan.daily_water_ml, target)
                self.assertEqual(rows(plan.values()["settings"])[key+"pulse_ms"]["value"], 365)
            self.animals[0]["daily_water_ml"] = 8
            self.save_roster()

    def test_legacy_exceptions_and_width_only_inputs_need_a_decision(self):
        self.animals[0]["reward_ul"] = 50
        self.save_roster()
        for selection in (CUED, SHAPING):
            with self.assertRaisesRegex(ValueError, "Roster reward"):
                self.plan(selection)
        self.animals[0]["reward_ul"] = 70
        self.save_roster()
        cfg = self.read("phase3.json")
        del cfg["reward"]["reward_ul"]
        self.write("phase3.json", cfg)
        cfg = self.read("rules.json")
        del cfg["profiles"]["phase1"]["rules"][0]["reward_ul"]
        self.write("rules.json", cfg)
        for selection in (CUED, SHAPING):
            with self.assertRaisesRegex(ValueError, "reward_ul"):
                self.plan(selection)

    def test_invalid_or_missing_gain_blocks_tones_not_inactive_pitches(self):
        cfg = self.read("phase3.json")
        cfg["cue"]["stimulus"] = "tone"
        self.write("phase3.json", cfg)
        calibration = self.read("cue_calibration.json")
        for gain in ("bad", -1, True, 101, None):
            calibration["gain_pct"]["8000"] = gain
            self.write("cue_calibration.json", calibration)
            with self.assertRaisesRegex(ValueError, "8000"):
                self.plan()
        del calibration["gain_pct"]["8000"]
        self.write("cue_calibration.json", calibration)
        for name in ("", "template_tones", "template_am_noise"):
            self.animals[0]["task_preset"] = name
            self.save_roster()
            changes = {}
            if name == "template_am_noise":
                self.assertEqual(self.plan().values()["levels"]["noise_gain_pct"], 46)
                changes["cue.stimulus"] = "tone"
            with self.assertRaisesRegex(ValueError, "8000"):
                self.plan(edits=SessionEdits(CUED, changes))

    def test_refuse_ambiguous_declarations_and_seed_only_curve(self):
        for selection in (CUED, SHAPING):
            for loaded in ({}, {2: ""}, {2: "sucrose"}, {2: "10.5% sucrose"}, {2: "water"}):
                with self.subTest(selection=selection, loaded=loaded), self.assertRaises(ValueError):
                    self.plan(selection, loaded=loaded)
        cfg = self.read("phase3.json")
        cfg["reward_liquid"] = "water"
        self.write("phase3.json", cfg)
        with self.assertRaisesRegex(ValueError, "no measured curve"):
            self.plan(loaded={2: "water"})

    def test_unreadable_or_changed_inputs_never_reuse_a_previous_plan(self):
        original = self.plan()
        for path in (self.roster, self.host/"reward_calibration.csv", self.host/"cue_calibration.json"):
            before = path.read_bytes()
            path.write_bytes(b"\xff")
            with self.assertRaises(ValueError):
                self.plan()
            path.unlink()
            with self.assertRaises(ValueError):
                self.plan()
            path.write_bytes(before)
            self.assertEqual(self.plan(), original)
        path = self.host / "reward_calibration.csv"
        path.write_text("port,liquid,pulse_ms,volume_ul,n_pulses\ncenter,sucrose_10pct,300,70,10\n",
                        encoding="utf-8")
        self.assertEqual(self.plan().values()["config"]["reward"]["pulse_ms"], 300)
        original.values()["config"]["reward"]["pulse_ms"] = 1
        self.assertEqual(original.values()["config"]["reward"]["pulse_ms"], 365)

    def test_named_variant_and_session_edits_are_independent(self):
        file = "phase3_presets.json"
        presets = self.read(file)
        presets["presets"]["pilot"] = {"reward": {"reward_ul": 50}}
        self.write(file, presets)
        self.animals[1]["task_preset"] = "pilot"
        self.save_roster()
        b = Selection("601", "phase3")
        variant = self.plan(b)
        used = rows(variant.values()["settings"])
        self.assertEqual(used["reward.reward_ul"]["source"], "preset:pilot")
        self.assertEqual(used["reward.pulse_ms"]["value"], 275)
        edit = SessionEdits(b, {"session_cap.max_minutes": 45, "reward.reward_ul": 50})
        once = self.plan(b, edit)
        self.assertEqual(once.values()["edits"], {"session_cap.max_minutes": 45})
        self.assertEqual(self.plan(b), variant)
        self.assertEqual(self.plan().values()["config"]["reward"]["pulse_ms"], 365)

    def test_do_not_guess_a_port_or_calibration_point(self):
        path = self.host / "reward_calibration.csv"
        header = "port,liquid,pulse_ms,volume_ul,n_pulses\n"
        for point in (",sucrose_10pct,300,70,10", "center,,300,70,10",
                      "center,10.5% sucrose,300,70,10", "center,sucrose_10pct,300,nan,10",
                      "center,sucrose_10pct,300,70,0", "center,sucrose_10pct,300,70,10\n"
                      "center,sucrose_10pct,400,50,10"):
            path.write_text(header + point, encoding="utf-8")
            for selection in (CUED, SHAPING):
                with self.subTest(point=point, selection=selection), self.assertRaises(ValueError):
                    self.plan(selection)

    def test_stale_inputs_and_invalid_edits_do_not_replace_an_assignment(self):
        for selection, key in ((CUED, "reward."), (SHAPING, RULE)):
            for change in ({key+"pulse_ms": 300}, {key+"reward_ul": True},
                           {"animals.daily_water_ml": 100}, {"rules.active_profile": "phase2b"}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.plan(selection, SessionEdits(selection, change))
        for selection in (Selection("600", "rules"), Selection("600", "rules", "unknown"),
                          Selection("unknown", "phase3")):
            with self.assertRaises(ValueError):
                self.plan(selection)
        self.animals[0]["task_preset"] = "nonexistent"
        self.save_roster()
        with self.assertRaises(ValueError):
            self.plan()

    def test_shaping_first_reward_and_supported_ports(self):
        cfg = self.read("rules.json")
        rule = cfg["profiles"]["phase1"]["rules"][0]
        for key, value in (("first_reward_on", "credential"), ("port", 42)):
            saved = rule[key]
            rule[key] = value
            self.write("rules.json", cfg)
            with self.assertRaisesRegex(ValueError, key):
                self.plan(SHAPING)
            rule[key] = saved
        for mode in ("well_arrival", "well_lick"):
            rule["first_reward_on"] = mode
            self.write("rules.json", cfg)
            self.assertEqual(rows(self.plan(SHAPING).values()["settings"])[RULE+"first_reward_on"]["value"], mode)
