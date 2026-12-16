"""Headless tests for the reward-valve liquid grid (docs/decisions/0306).

Run from host/:  python -m unittest tests.test_valve_liquids
"""

import json
import unittest

from tmaze.core.reward import valve_liquids as vl
from tmaze.core.reward.valve_liquids import ValveLiquids

SUCROSE = "sucrose_10pct"
MEASURED = {("center", "R2", SUCROSE)}


class TestGrid(unittest.TestCase):
    def test_default_is_center_r2_only(self):
        grid = vl.default_grid("10% sucrose")
        filled = {cell: t for cell, t in grid.cells().items() if t}
        self.assertEqual(filled, {("center", "R2"): SUCROSE})
        self.assertEqual(grid.loaded_ports(), {2: "10% sucrose"})

    def test_unclear_remembered_choice_leaves_center_empty(self):
        for remembered in ("", "sucrose", "juice"):
            self.assertEqual(vl.default_grid(remembered), ValveLiquids())

    def test_only_r2_reaches_the_plan(self):
        grid = (vl.default_grid("water").with_cell("left", "R1", SUCROSE)
                .with_cell("right", "R3", "water").with_cell("left", "R2", SUCROSE))
        self.assertEqual(grid.loaded_ports(), {0: "10% sucrose", 2: "water"})

    def test_exact_liquids_only(self):
        with self.assertRaises(ValueError):
            ValveLiquids({("center", "R2"): "sucrose"})
        with self.assertRaises(ValueError):
            ValveLiquids({("center", "R4"): "water"})

    def test_json_round_trip_and_strict_reader(self):
        grid = vl.default_grid("10% sucrose").with_cell("left", "R1", "water")
        self.assertEqual(ValveLiquids.from_json(json.loads(json.dumps(grid.to_json()))), grid)
        data = grid.to_json()
        del data["valves"]["right"]["R3"]
        with self.assertRaises(ValueError):
            ValveLiquids.from_json(data)
        data = grid.to_json()
        data["valves"]["right"]["R3"] = "10% sucrose"   # labels are not tokens
        with self.assertRaises(ValueError):
            ValveLiquids.from_json(data)

    def test_old_port_only_record_reads_as_r2(self):
        grid = ValveLiquids.from_loaded({"2": "10% sucrose", "0": ""})
        self.assertEqual(grid, vl.default_grid("10% sucrose"))
        self.assertEqual(ValveLiquids.from_loaded({1: "water"}).get("right", "R2"), "water")


class TestPrefs(unittest.TestCase):
    def test_saved_grid_wins(self):
        grid = ValveLiquids({("left", "R1"): "water"})
        self.assertEqual(vl.from_prefs({vl.PREFS_KEY: grid.to_json()}, "10% sucrose"), grid)

    def test_no_or_bad_grid_falls_back_to_the_reward_choice(self):
        for prefs in ({}, {vl.PREFS_KEY: {"schema_version": 1}}):
            self.assertEqual(vl.from_prefs(prefs, "10% sucrose"), vl.default_grid("10% sucrose"))


class TestBundleFile(unittest.TestCase):
    def test_render_and_parse(self):
        grid = vl.default_grid("10% sucrose")
        text = vl.render(grid, session_id="600_x", task_valves=["center"])
        data = json.loads(text)
        self.assertEqual(data["task_valves"], [{"port": "center", "valve": "R2"}])
        self.assertIsNone(data["valves"]["left"]["R1"])
        self.assertEqual(vl.parse(text), (grid, ["center"]))
        free = vl.render(grid, session_id="600_x", task_valves=())
        self.assertEqual(vl.parse(free)[1], [])


class TestReadout(unittest.TestCase):
    def setUp(self):
        self.grid = vl.default_grid("10% sucrose")

    def test_task_valve_calibrated(self):
        text, ok = vl.readout(self.grid, ("center",), MEASURED, SUCROSE)
        self.assertTrue(ok)
        self.assertEqual(text, "Task reward: center R2 · 10% sucrose · calibrated")

    def test_only_the_task_valve_is_described(self):
        grid = self.grid.with_cell("left", "R1", "water").with_cell("right", "R3", "water")
        text, ok = vl.readout(grid, ("center",), MEASURED, SUCROSE)
        self.assertTrue(ok)
        self.assertTrue(text.endswith("(+2 other loaded valves)"))
        self.assertNotIn("left", text)

    def test_undeclared_mismatched_or_unmeasured_is_red(self):
        for grid, ports, needle in (
                (ValveLiquids(), ("center",), "not declared"),
                (vl.default_grid("water"), ("center",), "procedure needs 10% sucrose"),
                (self.grid.with_cell("left", "R2", SUCROSE), ("center", "left"), "left R2 · 10% sucrose · uncalibrated")):
            text, ok = vl.readout(grid, ports, MEASURED, SUCROSE)
            self.assertFalse(ok, text)
            self.assertIn(needle, text)

    def test_free_recording_is_manual_only(self):
        text, ok = vl.readout(self.grid, None, MEASURED)
        self.assertTrue(ok)
        self.assertEqual(text, "Manual only · center R2 10% sucrose · calibrated")
        text, _ = vl.readout(ValveLiquids({("left", "R1"): "water"}), None, MEASURED)
        self.assertEqual(text, "Manual only · center R2 empty (+1 other loaded valve)")


if __name__ == "__main__":
    unittest.main()
