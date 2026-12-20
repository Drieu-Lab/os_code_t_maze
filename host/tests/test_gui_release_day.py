"""One synthetic day across real Tk shells, fake camera and captured commands.

Use one temporary records tree and let each controller write its own bundle.
No fixture summaries or registry are supplied to Records Manager (ADR-0340).
"""

import json
from pathlib import Path
import shutil
import unittest
from unittest import mock

from tests import test_session_day as cued
from tests import test_session_rules_wiring as shaping
from tests.records_manager_fixture import RecordsManagerFixture, TODAY
from tmaze import paths


class ReleaseDay(unittest.TestCase):
    def test_profiled_shaping_cued_and_evening_edit(self):
        f = RecordsManagerFixture(self, experimenter="RJ", roster=[
            dict(id="812", experimenter="RJ", high_tone_is_left=True, daily_water_ml=8)])
        rm = f.open()
        self.assertEqual(rm.animal_ids, ["812"])
        f.type("weight_g", "320")
        f.type("baseline_g", "350")
        f.type("notes", "morning")
        f.save()
        morning = f.row("812", TODAY)
        self.assertEqual(morning["weight_g"], "320")
        f.root.destroy()
        # Both test rigs read their configuration in a private directory.
        # Supply the exact saved roster there, with the same ownership as RM.
        with mock.patch.object(paths, "phase3_recordings_roots", return_value=[Path(f.rec_root)]):
            first, first_text = self._shaping(f)
            second, second_text = self._cued(f)

        snapshots = {}
        for folder, procedure in ((first, "phase2a"), (second, "phase3.json")):
            config = folder / "config"
            state = config / "animal_state.json"
            snapshots[state] = state.read_bytes()
            record = json.loads(snapshots[state])
            self.assertEqual((record["animal"], record["pre_session_weight_g"],
                              record["baseline_g"]), ("812", 320, 350))
            plan = json.loads((config / "session_settings_used.json").read_bytes())
            self.assertEqual(plan["procedure"], procedure)
            self.assertEqual(json.loads((config / "session_meta.json").read_bytes())["trainer"], "RJ")
        rm = f.open()
        day = rm._day_water("812", TODAY)
        self.assertEqual(set(day.session_ids), {first.name, second.name})
        self.assertIn("0.06 mL", first_text)
        self.assertIn(day.short_text(), second_text)
        # The registry rounds each session to 0.001 mL: 55.67 µL -> 0.056 mL.
        self.assertEqual((day.task_ml, day.manual_ml, day.total_ml), (0.126, 0.07, 0.196))
        f.type("supp_water_ml", "0.5")
        f.save()
        rm = f.reopen()
        self.assertEqual(f.row("812", TODAY), dict(morning, supp_water_ml="0.5"))
        self.assertAlmostEqual(rm._day_water("812", TODAY).total_ml, day.total_ml + 0.5)
        f.experimenter = "GY"
        rm = f.reopen()
        self.assertEqual(rm.animal_ids, [])
        self.assertEqual(rm.operator_var.get(), "GY")
        rm._roster_new()
        self.assertEqual(rm.r_experimenter.get(), "GY")
        rm.r_id.set("813")
        rm.r_water.set("9")
        rm._roster_add()
        rm._roster_save()
        self.assertEqual(rm.animal_ids, ["813"])
        rm = f.reopen()
        self.assertEqual(rm.animal_ids, ["813"])
        self.assertFalse(rm._day_water("813", TODAY).session_ids)
        f.type("weight_g", "321")
        f.save()
        self.assertEqual(f.row("813", TODAY)["weight_g"], "321")
        self.assertEqual(f.row("812", TODAY)["weight_g"], "320")
        for path, original in snapshots.items():
            self.assertEqual(path.read_bytes(), original)

    def _shaping(self, f):
        rig = shaping.SessionRulesWiringTest()
        try:
            rig.setUp()
            shutil.copyfile(f.animals_path, rig.roster_path)
            rig.animal = "812"
            s = rig.session
            s._recordings_root = f.rec_root
            rig._ready()
            with cued.at_second(TODAY.replace("-", "") + "_090000"):
                s._start_session()
            self.assertTrue(s.is_active(), s._status_base)
            folder = Path(s._session_dir)
            rig._rule_reward()
            s._stop_session()
            self.assertFalse(s.is_active(), s._status_base)
            self.assertEqual(rig.sent, ["R21,300"])
            rig.root.update_idletasks()
            return folder, s._status_base
        finally:
            rig.doCleanups()

    def _cued(self, f):
        rig = cued.CameraLayoutSessionDay()
        try:
            rig.setUp()
            shutil.copyfile(f.animals_path, rig.phase3._roster_path)
            rig.box = "812"
            s = rig.session
            s._recordings_root = f.rec_root
            rig._prepare()
            with cued.at_second(TODAY.replace("-", "") + "_130000"):
                folder = rig._start_session()
            self.assertTrue(s.is_active(), s._status_base)
            rig._run_correct_trial()
            rig._echo("10000,REWARD,2,MANUAL,365")
            self.assertEqual(s.operator_press(2, 1, 365, send=lambda cmd, may_send: may_send()), "")
            rig._echo("12000,SOL,2,1,365")
            rig._echo("12000,REWARD,2,MANUAL,365")
            rig._stop()
            self.assertFalse(s.is_active(), s._status_base)
            self.assertEqual(rig.commands.count("R21,365"), 1)
            rig.root.update_idletasks()
            return Path(folder), s._status_base
        finally:
            rig.doCleanups()
