"""WP-DC04: compare preparation with the pre-switch paths, without a GUI."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests.assigned_choice import assigned
from tests.test_well_reward import (
    Harness, LEFT_LAP, P_HUB, P_STEM, P_JUNCTION, P_LCHOICE, P_LRETURN, P_RCHOICE,
    P_RRETURN, fires)
from tmaze.core import rules_defaults, rules_engine, rules_settings
from tmaze.core.phase3 import cued_presets, phase3_config, session_cap, settings_source
from tmaze.core.phase3.phase3_task import Phase3Task
from tmaze.core.phase3.trial_sequence import TrialSequence
from tmaze.core.session.session_plan import Selection, SessionEdits, prepare
from tmaze.paths import host_dir


CUED = Selection("600", "phase3")
SHAPING = Selection("600", "rules", "phase1")
RULE = "rules.p1_well_choice."


def rows(items):
    return {r["setting"]: r for r in items}


class PlanFiles(unittest.TestCase):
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
        return prepare(assigned(who, self.roster), host=self.host, roster=self.roster,
                       edits=edits, loaded={2: "10% sucrose"} if loaded is None else loaded)


class Preparation(PlanFiles):
    def test_blank_and_all_legacy_presets_match_previous_effective_values(self):
        presets = cued_presets.load_presets(str(self.host / "phase3_presets.json"))
        self.assertTrue(presets.presets)
        base = phase3_config.load_phase3_config(str(self.host / "phase3.json"))
        # Before DC04 the standard file had just the 365 ms fallback.
        self.assertEqual(base["reward"].pop("reward_ul"), 70)
        base["reward"]["reward_ul"] = None
        for name in ("", "600", "601", "template_tones", "template_am_noise"):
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

    def test_all_legacy_shaping_profiles_match_old_rules_and_limits(self):
        cfg = rules_defaults.complete_rules_config(self.read("rules.json"))
        for phase, profile in rules_defaults.legacy_profiles(cfg).items():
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
        edits = SessionEdits(self.plan().selection, {"session_cap.max_trials": 93,
                                                    "session_cap.max_minutes": 40})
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

    def test_the_roster_never_selects_the_procedure(self):
        """ADR-0332: a blank cued phase is phase3.json whatever the cell says."""
        for name in ("template_tones", "template_am_noise", ""):
            self.animals[0]["task_preset"] = name
            self.save_roster()
            blank = prepare(CUED, host=self.host, roster=self.roster, edits=None,
                            loaded={2: "10% sucrose"})
            self.assertEqual((blank.selection.phase, blank.procedure), ("", "phase3.json"))
            edits = SessionEdits(blank.selection, {"session_cap.max_trials": 93})
            edited = prepare(CUED, host=self.host, roster=self.roster, edits=edits,
                             loaded={2: "10% sucrose"})
            self.assertEqual(edited.values()["edits"], edits.changes)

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
            self.plan(edits=SessionEdits(self.plan().selection, {"sequence.low_tone_hz": 8000}))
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

    def test_active_cap_requires_positive_counts_in_file_and_session(self):
        who = Selection("600", "rules", "phase2b")
        prefix = "rules.p2b_well_stem_bias.debias."
        cfg = self.read("rules.json")
        rule = cfg["profiles"]["phase2b"]["rules"][0]
        original = rule["debias"]
        self.assertEqual((original["mode"], original["min"], original["max"]), ("uniform", 3, 5))
        for values in (dict(mode="fixed", n=1), dict(mode="uniform", min=1, max=1)):
            edit = SessionEdits(who, {prefix + k: v for k, v in values.items()})
            used = rows(self.plan(who, edit).values()["settings"])
            for key, value in values.items():
                self.assertEqual(used[prefix + key]["value"], value)
        for mode, field in (("fixed", "n"), ("uniform", "min"), ("uniform", "max")):
            for count in (-1, 0):
                with self.subTest(mode=mode, field=field, count=count):
                    values = dict(mode=mode, **{field: count})
                    edit = SessionEdits(who, {prefix + k: v for k, v in values.items()})
                    with self.assertRaisesRegex(ValueError, "debias." + field):
                        self.plan(who, edit)
                    rule["debias"] = dict(original, **values)
                    self.write("rules.json", cfg)
                    with self.assertRaisesRegex(ValueError, "debias." + field):
                        self.plan(who)
                    rule["debias"] = original
                    self.write("rules.json", cfg)

    def test_active_one_or_off_and_return_on_the_other_side(self):
        who = Selection("600", "rules", "phase2b")
        cfg = self.read("rules.json")
        rule = cfg["profiles"]["phase2b"]["rules"][0]
        path = LEFT_LAP * 6 + [P_HUB, P_STEM, P_JUNCTION, P_RCHOICE, P_RRETURN, P_HUB]
        for block, expected in ((dict(mode="fixed", n=1, min=0, max=0), 2),
                                (dict(mode="uniform", n=0, min=1, max=1), 2),
                                (dict(mode="fixed", n=3), 4),
                                (None, 7), (False, 7), (0, 7), ([], 7), ({}, 7)):
            with self.subTest(block=block):
                rule["debias"] = block
                self.write("rules.json", cfg)
                prepared = self.plan(who).values()["config"]["profiles"]["phase2b"]["rules"][0]
                sim = Harness(prepared)
                sim.eng.rules[0].set_pulse_ms(prepared["pulse_ms"])
                requests = [r for pt in path for r in fires(sim.step(pt))]
                self.assertEqual([r.ms for r in requests], [365] * expected)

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
                self.plan(edits=SessionEdits(Selection("600", "phase3", name), changes))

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
        edit = SessionEdits(variant.selection, {"session_cap.max_minutes": 45, "reward.reward_ul": 50})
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


TONES = Selection("600", "phase3", "pilot_auditory_tones")
AM = Selection("600", "phase3", "pilot_auditory_am")
GUIDED = Selection("600", "rules", "pilot_guided")
HAB = Selection("600", "rules", "pilot_habituation")
INDEPENDENT = Selection("600", "rules", "pilot_independent")
PROBE = "sequence.probe_blocks."


class Pilots(PlanFiles):
    def test_shaping_prepares_first_arrival_and_first_choice_frame(self):
        for who, setup in ((HAB, None), (GUIDED, "may_block"), (INDEPENDENT, "unblocked")):
            plan = self.plan(who)
            self.assertEqual(plan.procedure, who.phase)
            v = plan.values()
            profile = v["config"]["profiles"][who.phase]
            self.assertNotIn("guidance", profile)
            self.assertEqual(v["liquid"], "sucrose_10pct")
            if who == HAB:
                self.assertEqual(v["guidance"], dict(training_days=2, sprinkles="optional"))
                self.assertEqual(profile["session_limit"], dict(max_minutes=20))
                self.assertIsNone(rows(v["settings"])["session_limit.max_rewards"]["value"])
            else:
                self.assertEqual(v["guidance"], dict(return_arms=setup, sprinkles="none",
                                                     benchmark_earned=105, benchmark_minutes=45))
                self.assertEqual(profile["session_limit"], dict(max_rewards=150, max_minutes=45))
            rule, = profile["rules"]
            topups = 1 if who == HAB else 0
            self.assertEqual((rule["reward_ul"], rule["max_topups"], rule["first_reward_max_topups"]),
                             (70, topups, topups))
            h = Harness(rule)
            # Like Arm, install the calibrated width after building the engine.
            h.eng.rules[0].set_pulse_ms(rule["pulse_ms"])
            h.eng.set_first_reward_allowed(True)
            first = fires(h.run([P_STEM, P_HUB]))
            self.assertEqual([f.reason for f in first], ["first_reward"] if who == HAB else [])
            if first:
                h.eng.first_reward_delivered(rule["id"], True)
            # A return-arm approach cannot earn, nor a second entry on the same trip.
            self.assertFalse(fires(h.run([P_LRETURN, P_LCHOICE])))
            for point in [P_LCHOICE] * 6 + [P_RCHOICE]:
                for pt in LEFT_LAP[:3]:
                    self.assertFalse(fires(h.step(pt)))
                reward, = fires(h.step(point))
                self.assertEqual((reward.port, reward.ms), (2, 365))
                self.assertFalse(fires(h.step(P_JUNCTION)))
                self.assertFalse(fires(h.step(P_RCHOICE)))

    def test_guidance_is_not_a_cap_or_a_label_and_does_not_regrade(self):
        before = self.plan(GUIDED)
        raw = self.read("rules.json")
        profile = raw["profiles"][GUIDED.phase]
        profile["guidance"].update(benchmark_earned=90, benchmark_minutes=42.5)
        profile["label"] = "Training with barriers"
        self.write("rules.json", raw)
        changes = {"session_limit.max_rewards": 130, "rules.guided_choice.first_reward": True,
                   "rules.guided_choice.first_reward_max_topups": 1, "rules.guided_choice.max_topups": 2}
        edits = SessionEdits(GUIDED, changes)
        now = self.plan(GUIDED, edits)
        self.assertEqual(now.procedure, before.procedure)
        self.assertEqual(now.values()["label"], profile["label"])
        self.assertEqual(now.values()["guidance"], profile["guidance"])
        self.assertEqual(before.values()["guidance"]["benchmark_earned"], 105)
        for key, value in changes.items():
            self.assertEqual(rows(now.values()["settings"])[key]["value"], value)
        self.assertEqual(self.plan(INDEPENDENT, edits), self.plan(INDEPENDENT))
        self.assertEqual(self.plan(GUIDED).values()["edits"], {})

    def test_no_missing_guidance_rule_or_swapped_setup(self):
        for field, value in (("benchmark_minutes", 0), ("benchmark_earned", True),
                             ("benchmark_earned", 3.5), ("return_arms", "unblocked")):
            raw = json.loads((host_dir() / "rules.json").read_bytes())
            raw["profiles"][GUIDED.phase]["guidance"][field] = value
            self.write("rules.json", raw)
            with self.assertRaisesRegex(ValueError, field):
                self.plan(GUIDED)
        for key in ("first_reward", "max_topups", "guidance", "session_limit"):
            raw = json.loads((host_dir() / "rules.json").read_bytes())
            profile = raw["profiles"][HAB.phase]
            del (profile if key in profile else profile["rules"][0])[key]
            self.write("rules.json", raw)
            with self.assertRaisesRegex(ValueError, key):
                self.plan(HAB)
        with self.assertRaisesRegex(ValueError, "stem trip"):
            self.plan(GUIDED, SessionEdits(GUIDED, {"rules.guided_choice.credential": "choice"}))

    def test_auditory_identity_mapping_and_same_day_reset(self):
        for who in (TONES, AM):
            for animal, side in (("600", True), ("601", False)):
                selected = Selection(animal, who.task, who.phase)
                v = self.plan(selected).values()
                cfg = v["config"]
                self.assertNotIn("label", cfg)
                self.assertEqual(v["liquid"], "sucrose_10pct")
                reward = cfg["reward"]
                self.assertEqual((reward["port"], reward["reward_ul"], reward["pulse_ms"]), (2, 70, 365))
                self.assertEqual(reward["max_topups"], 0)
                cap = cfg["session_cap"]
                self.assertEqual((cap["enabled"], cap["max_trials"], cap["max_minutes"]), (True, 120, 60))
                cue, seq = cfg["cue"], cfg["sequence"]
                self.assertIs(seq["high_tone_is_left"], side)
                if who == TONES:
                    self.assertEqual((cue["stimulus"], seq["low_tone_hz"], seq["high_tone_hz"]),
                                     ("tone", 4000, 8000))
                else:
                    self.assertEqual((cue["stimulus"], cue["am_slow_hz"], cue["am_fast_hz"]),
                                     ("am_noise", 2, 32))
                self.assertEqual(seq["probe_blocks"], dict(enabled=True, block_len=10, windows=[[40, 100]]))
                edits = SessionEdits(selected, {PROBE+"enabled": False})
                off = self.plan(selected, edits).values()["config"]
                self.assertIsNone(phase3_config.to_trial_config(off).probe)
                self.assertEqual(self.plan(selected).values(), v)
        self.assertEqual(self.plan().values()["config"]["cue"]["am_slow_hz"], 2)
        self.assertEqual(self.plan(Selection("601", "phase3")).procedure, "601")

    def test_one_trigger_after_the_draw_then_ten_more_omissions(self):
        cfg = self.plan(AM, SessionEdits(AM, {PROBE+"windows": [[2, 2]]})).values()["config"]
        seq = TrialSequence(phase3_config.to_trial_config(cfg), seed=13)
        task = Phase3Task(seq, phase3_config.to_phase3_config(cfg))
        for n in range(1, 21):
            seq.commit(n - 1)
            correct = seq.correct_arm(n - 1)
            # Miss on the drawn trial. The next correct choice triggers, even past the window.
            side = ("left", "right")[1 - correct if n == 2 else correct]
            d = task.update(SimpleNamespace(valid=True, trial_trip=True, choice_committed=side))
            self.assertEqual(d.probe_trigger, n == 3)
            self.assertEqual(d.probe, 3 <= n <= 13)
            self.assertEqual(d.reward, n == 1 or n >= 14)
            task.update(SimpleNamespace(valid=True, loop_closed=side))
        self.assertEqual(seq.probe_fired_trials, (3,))

    def test_guard_merged_settings_and_roster_assigned_pilots(self):
        self.animals[0]["task_preset"] = AM.phase
        self.save_roster()
        self.assertEqual(self.plan(), self.plan(AM))
        for path, value in (("reward.reward_incorrect", True), ("cue.choice_enabled", False),
                            ("cue.return_enabled", True), ("sequence.debias_blocks.enabled", True),
                            ("sequence.generator", "debias_blocks"), ("cue.stimulus", "tone"),
                            (PROBE+"windows", []), (PROBE+"windows", [[40, 60], [80, 100]])):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.plan(CUED, SessionEdits(AM, {path: value}))
        with self.assertRaisesRegex(ValueError, "one probe window"):
            self.plan(AM, SessionEdits(AM, {PROBE+"enabled": False, PROBE+"windows": []}))
        self.animals[0]["task_preset"] = TONES.phase
        self.save_roster()
        self.assertEqual(self.plan(CUED, SessionEdits(AM, {PROBE+"enabled": False})), self.plan(TONES))
        cfg = self.read("phase3.json")
        del cfg["reward"]["max_topups"]
        self.write("phase3.json", cfg)
        self.assertEqual(self.plan().values()["config"]["reward"]["max_topups"], 0)
        cfg["reward"]["reward_incorrect"] = True
        self.write("phase3.json", cfg)
        with self.assertRaisesRegex(ValueError, "reward_incorrect"):
            self.plan(TONES)

    def test_muted_active_cue_blocks_preparation_but_inactive_cues_do_not(self):
        for pitch in ("4000", "8000"):
            with self.subTest(pitch=pitch):
                calibration = json.loads((host_dir() / "cue_calibration.json").read_bytes())
                calibration["gain_pct"][pitch] = 0
                self.write("cue_calibration.json", calibration)
                with self.assertRaisesRegex(ValueError, pitch):
                    self.plan(TONES)
                self.assertEqual(self.plan(AM).values()["levels"], {"noise_gain_pct": 46})
        calibration = json.loads((host_dir() / "cue_calibration.json").read_bytes())
        calibration["gain_pct"]["8000"] = 1
        calibration["noise_gain_pct"] = 0
        self.write("cue_calibration.json", calibration)
        self.assertEqual(self.plan(TONES).values()["levels"]["8000"]["gain_pct"], 1)
        for who in (AM, CUED, Selection("601", "phase3")):
            with self.subTest(who=who), self.assertRaisesRegex(ValueError, "AM noise"):
                self.plan(who)
        self.plan(CUED, SessionEdits(CUED, {"cue.stimulus": "tone"}))

    def test_tone_order_survives_edits_and_calibration_on_both_mappings(self):
        raw = self.read("phase3_presets.json")
        sequence = raw["presets"][TONES.phase]["sequence"]
        reversed_pair = dict(high_tone_hz=4000, low_tone_hz=8000)
        for animal in ("600", "601"):
            who = Selection(animal, "phase3", TONES.phase)
            self.plan(who)
            changes = {"sequence." + k: v for k, v in reversed_pair.items()}
            with self.assertRaisesRegex(ValueError, "higher"):
                self.plan(who, SessionEdits(who, changes))
            self.plan(AM, SessionEdits(AM, changes))  # pitches are inactive for noise
        sequence.update(reversed_pair)
        self.write("phase3_presets.json", raw)
        for animal in ("600", "601"):
            with self.assertRaisesRegex(ValueError, "higher"):
                self.plan(Selection(animal, "phase3", TONES.phase))
        sequence.update(high_tone_hz=8000, low_tone_hz=4000)
        self.write("phase3_presets.json", raw)
        calibration = self.read("cue_calibration.json")
        calibration["commanded_hz"] = {"4000": 8100, "8000": 4100}
        self.write("cue_calibration.json", calibration)
        with self.assertRaisesRegex(ValueError, "higher"):
            self.plan(TONES)
        self.plan(AM)

    def test_missing_pilot_keys_never_fall_back_to_legacy_values(self):
        for section, key in (("cue", "am_slow_hz"), ("sequence", "probe_blocks"),
                             ("reward", "reward_ul"), ("reward", "max_topups"),
                             ("session_cap", "max_minutes")):
            raw = json.loads((host_dir() / "phase3_presets.json").read_bytes())
            del raw["presets"][AM.phase][section][key]
            self.write("phase3_presets.json", raw)
            with self.assertRaisesRegex(ValueError, key):
                self.plan(AM)
        multiple = [[40, 60], [80, 100]]
        legacy = self.plan(CUED, SessionEdits(CUED, {PROBE+"windows": multiple}))
        self.assertEqual(legacy.values()["config"]["sequence"]["probe_blocks"]["windows"], multiple)
