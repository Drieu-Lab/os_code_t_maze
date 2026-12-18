"""WP-DC15: an old roster saved once by the current writer prepares the same
sessions, for Cohort 1 and the pilot procedures (docs/decisions/0325).

Each of v4, v5 and v6 is an independent input, not a chain of GUI saves: the
gate upgrades the live file directly to the current format. The comparison is
the whole prepared plan (procedure, cue mapping, sound, probe, limits, volume,
port, valve time, daily target), not a selection of fields.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tmaze.core import rules_defaults
from tmaze.core.records import animals
from tmaze.core.session.session_plan import Selection, prepare
from tmaze.paths import host_dir

LOADED = {2: "10% sucrose"}
NOTE = {"note": "Hand-edited lab note that a save must keep."}

# The live Cohort 1 file on 2026-12-18 (schema 4), plus a key no code knows.
V4 = {"_schema": NOTE, "schema_version": 4, "animals": [
    {"id": "600", "aliases": ["Rat 600"], "date_of_birth": "", "high_tone_is_left": True,
     "daily_water_ml": 8.0, "reward_ul": 70.0, "lab_note": "kept"},
    {"id": "601", "aliases": ["Rat 601"], "date_of_birth": "", "high_tone_is_left": True,
     "daily_water_ml": 9.0, "reward_ul": 70.0},
    {"id": "602", "aliases": ["Rat 602"], "date_of_birth": "", "high_tone_is_left": True,
     "daily_water_ml": 6.0, "reward_ul": 70.0}]}

V5 = {"_schema": NOTE, "schema_version": 5, "animals": [
    dict(a, cohort="cohort1", active=True) for a in V4["animals"]] + [
    {"id": "699", "aliases": [], "cohort": "cohort0", "active": False}]}

# Cohort 1 on its presets (602 blank = phase3.json alone) and two Cohort 2
# rats on the auditory pilots with opposite mappings.
V6 = {"_schema": NOTE, "schema_version": 6, "animals": [
    dict(V5["animals"][0], task_preset="600"),
    dict(V5["animals"][1], task_preset="601"),
    dict(V5["animals"][2], task_preset=""),
    dict(V5["animals"][3], task_preset=""),
    {"id": "701", "aliases": ["Rat 701"], "high_tone_is_left": True, "daily_water_ml": 8.0,
     "cohort": "cohort2", "active": True, "task_preset": "pilot_auditory_am",
     "tracker_profile": None, "lab_note": {"nested": [1, 2]}},
    {"id": "702", "aliases": [], "high_tone_is_left": False, "daily_water_ml": 7.5,
     "cohort": "cohort2", "active": True, "task_preset": "pilot_auditory_tones"}]}


class RosterMigration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.host = Path(temp.name)
        for name in ("phase3.json", "phase3_presets.json", "rules.json",
                     "reward_calibration.csv", "cue_calibration.json"):
            shutil.copyfile(host_dir() / name, self.host / name)
        self.roster = self.host / "animals.json"
        shaping = json.loads((self.host / "rules.json").read_text(encoding="utf-8"))
        self.shaping = sorted(shaping["profiles"])
        self.assertTrue(rules_defaults.PILOT_PROFILES <= set(self.shaping))

    def plans(self, doc):
        out = {}
        for rec in doc["animals"]:
            if rec.get("active") is False:
                continue
            for sel in [Selection(rec["id"], "phase3")] + [
                    Selection(rec["id"], "rules", p) for p in self.shaping]:
                plan = prepare(sel, host=self.host, roster=self.roster, loaded=LOADED)
                out[sel] = (plan.procedure, plan.values())
        return out

    def migrate(self, doc):
        self.roster.write_text(json.dumps(doc), encoding="utf-8")
        before = self.plans(doc)
        animals.write_records(animals.load_records_for_write(str(self.roster)),
                              str(self.roster))
        saved = json.loads(self.roster.read_text(encoding="utf-8"))
        return before, self.plans(saved), saved

    def test_each_old_format_prepares_identical_sessions_after_one_save(self):
        for doc in (V4, V5, V6):
            with self.subTest(schema=doc["schema_version"]):
                before, after, saved = self.migrate(doc)
                self.assertEqual(saved["schema_version"], animals.ANIMALS_SCHEMA_VERSION)
                self.assertEqual(saved["_schema"], NOTE)
                self.assertEqual(set(before), set(after))
                for sel, plan in before.items():
                    self.assertEqual(after[sel], plan, sel)

    def test_saved_file_keeps_every_old_value_and_adds_only_defaults(self):
        for doc in (V4, V5, V6):
            with self.subTest(schema=doc["schema_version"]):
                _, _, saved = self.migrate(doc)
                by_id = {a["id"]: a for a in saved["animals"]}
                self.assertEqual(sorted(by_id), sorted(a["id"] for a in doc["animals"]))
                for old in doc["animals"]:
                    new = by_id[old["id"]]
                    for key, value in old.items():
                        self.assertEqual(new[key], value, (old["id"], key))
                    added = {k: new[k] for k in new if k not in old}
                    self.assertEqual(added.get("experimenter"), "")
                    self.assertEqual(added.get("task_preset", ""), "")
                    self.assertIs(added.get("active", True), True)

    def test_cohort1_cue_reward_and_target_are_the_live_values(self):
        _, after, _ = self.migrate(V6)
        for animal, preset, target, stimulus in (("600", "600", 8.0, "am_noise"),
                                                 ("601", "601", 9.0, "am_noise"),
                                                 ("602", "phase3.json", 6.0, "am_noise"),
                                                 ("701", "pilot_auditory_am", 8.0, "am_noise"),
                                                 ("702", "pilot_auditory_tones", 7.5, "tone")):
            with self.subTest(animal=animal):
                procedure, values = after[Selection(animal, "phase3")]
                cfg = values["config"]
                self.assertEqual(procedure, preset)
                self.assertEqual(values["animal_inputs"]["daily_water_ml"], target)
                self.assertEqual(cfg["reward"]["reward_ul"], 70)
                self.assertEqual(cfg["reward"]["port"], 2)
                self.assertEqual(cfg["cue"]["stimulus"], stimulus)
        am = after[Selection("701", "phase3")][1]["config"]["cue"]
        self.assertEqual((am["am_slow_hz"], am["am_fast_hz"]), (24.0, 32.0))
        c1 = after[Selection("600", "phase3")][1]["config"]["cue"]
        self.assertEqual((c1["am_slow_hz"], c1["am_fast_hz"]), (2.0, 32.0))
        self.assertIs(after[Selection("702", "phase3")][1]["animal_inputs"]["high_tone_is_left"],
                      False)

    def test_pilot_shaping_and_auditory_procedures_keep_distinct_names(self):
        _, after, _ = self.migrate(V6)
        shaping = {after[Selection("701", "rules", p)][0] for p in sorted(rules_defaults.PILOT_PROFILES)}
        auditory = {after[Selection(a, "phase3")][0] for a in ("701", "702")}
        self.assertEqual(shaping, set(rules_defaults.PILOT_PROFILES))
        self.assertEqual(auditory, {"pilot_auditory_am", "pilot_auditory_tones"})
        self.assertFalse(shaping & auditory)

    def test_retired_rat_stays_retired_and_cannot_be_prepared(self):
        _, _, saved = self.migrate(V5)
        self.assertTrue(animals.AnimalRegistry(saved["animals"]).is_retired("699"))
        with self.assertRaises(ValueError):
            prepare(Selection("699", "phase3"), host=self.host, roster=self.roster,
                    loaded=LOADED)


if __name__ == "__main__":
    unittest.main()
