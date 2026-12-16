"""
test_reward_calibration.py - headless tests for the reward-calibration core.

Covers the per-pulse volume math (:func:`ul_per_pulse`, :func:`ml_to_ul`), liquid
name normalization (:func:`normalize_liquid`, incl. the "10% sucros" typo) and
port normalization, and the CSV round-trip / upsert / lookup grouping, per
docs/decisions/0091. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_reward_calibration
"""

from __future__ import annotations

import os
import tempfile
import unittest

from tmaze.core.reward.reward_calibration import (
    DEFAULT_REWARD_LIQUID,
    SCHEMA_VERSION,
    CalibrationPoint,
    count_skipped_rows,
    liquid_label,
    load_calibration,
    measured_curves,
    measured_valves,
    ml_to_ul,
    normalize_liquid,
    normalize_port,
    normalize_valve,
    points_from_lines,
    read_points,
    read_points_counted,
    to_lookup,
    ul_per_pulse,
    upsert_points,
    write_points,
)


class TestMath(unittest.TestCase):
    def test_ul_per_pulse(self):
        self.assertAlmostEqual(ul_per_pulse(3000.0, 50), 60.0)
        self.assertAlmostEqual(ul_per_pulse(150.0, 3), 50.0)

    def test_ul_per_pulse_rejects_nonpositive_n(self):
        with self.assertRaises(ValueError):
            ul_per_pulse(1000.0, 0)
        with self.assertRaises(ValueError):
            ul_per_pulse(1000.0, -5)

    def test_ml_to_ul(self):
        self.assertAlmostEqual(ml_to_ul(3.1), 3100.0)


class TestNormalizeLiquid(unittest.TestCase):
    def test_known_tokens(self):
        self.assertEqual(normalize_liquid("water"), "water")
        self.assertEqual(normalize_liquid("sucrose_10pct"), "sucrose_10pct")

    def test_display_labels_and_aliases(self):
        self.assertEqual(normalize_liquid("10% sucrose"), "sucrose_10pct")
        self.assertEqual(normalize_liquid("Sucrose"), "sucrose_10pct")
        self.assertEqual(normalize_liquid("H2O"), "water")

    def test_typo_10_sucros(self):
        # The exact typo from the operator's screenshot must still key cleanly.
        self.assertEqual(normalize_liquid("10% sucros"), "sucrose_10pct")

    def test_empty_falls_back_to_default(self):
        self.assertEqual(normalize_liquid(""), DEFAULT_REWARD_LIQUID)
        self.assertEqual(normalize_liquid(None), DEFAULT_REWARD_LIQUID)

    def test_unknown_kept_as_stable_token(self):
        self.assertEqual(normalize_liquid("2% Sucrose"), "2pct_sucrose")

    def test_liquid_label(self):
        self.assertEqual(liquid_label("sucrose_10pct"), "10% sucrose")
        self.assertEqual(liquid_label("water"), "water")
        self.assertEqual(liquid_label("mystery"), "mystery")  # unknown -> itself


class TestNormalizePort(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(normalize_port("center"), "center")
        self.assertEqual(normalize_port("Central"), "center")
        self.assertEqual(normalize_port("left"), "left")

    def test_indices(self):
        self.assertEqual(normalize_port("0"), "left")
        self.assertEqual(normalize_port("1"), "right")
        self.assertEqual(normalize_port("2"), "center")

    def test_empty_defaults_center(self):
        self.assertEqual(normalize_port(""), "center")
        self.assertEqual(normalize_port(None), "center")


class TestCsvRoundTrip(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "cal.csv")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_write_read_round_trip(self):
        pts = [
            CalibrationPoint("center", "water", 300, 60.0,
                             n_pulses=50, measured_ul=3000.0,
                             date="2026-08-11", operator="RJ", notes="ok"),
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0,
                             n_pulses=50, measured_ul=2250.0),
        ]
        write_points(self.path, pts)
        # The schema-version comment line is present and readers skip it.
        with open(self.path, encoding="utf-8") as fh:
            first = fh.readline().strip()
        self.assertEqual(first, f"# schema_version={SCHEMA_VERSION}")

        back = read_points(self.path)
        self.assertEqual(len(back), 2)
        water = next(p for p in back if p.liquid == "water")
        self.assertEqual(water.pulse_ms, 300)
        self.assertAlmostEqual(water.volume_ul, 60.0)
        self.assertEqual(water.n_pulses, 50)
        self.assertAlmostEqual(water.measured_ul, 3000.0)
        self.assertEqual(water.operator, "RJ")

    def test_missing_file_is_empty(self):
        self.assertEqual(read_points(os.path.join(self.dir, "nope.csv")), [])
        self.assertEqual(load_calibration(os.path.join(self.dir, "nope.csv")), {})

    def test_upsert_replaces_same_key(self):
        base = [CalibrationPoint("center", "water", 300, 60.0)]
        new = [CalibrationPoint("center", "water", 300, 58.0),   # replaces
               CalibrationPoint("center", "water", 150, 30.0)]   # appends
        merged = upsert_points(base, new)
        by_ms = {p.pulse_ms: p.volume_ul for p in merged
                 if p.port == "center" and p.liquid == "water"}
        self.assertAlmostEqual(by_ms[300], 58.0)
        self.assertAlmostEqual(by_ms[150], 30.0)
        self.assertEqual(len(merged), 2)

    def test_to_lookup_groups_by_port_liquid(self):
        pts = [
            CalibrationPoint("center", "water", 150, 30.0),
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0),
        ]
        lut = to_lookup(pts)
        self.assertEqual(lut[("center", "water")], {150: 30.0, 300: 60.0})
        self.assertEqual(lut[("center", "sucrose_10pct")], {300: 45.0})

    def test_free_typed_rows_are_normalized_on_read(self):
        # A hand-edited CSV using a display label + index still keys canonically.
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.write(f"# schema_version={SCHEMA_VERSION}\n")
            fh.write("port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,"
                     "date,operator,notes\n")
            fh.write("2,10% sucrose,300,45,50,2250,,,\n")
        pts = read_points(self.path)
        self.assertEqual(len(pts), 1)
        self.assertEqual(pts[0].port, "center")
        self.assertEqual(pts[0].liquid, "sucrose_10pct")

    def test_skipped_rows_are_counted(self):
        # Phase 3 warns at arm when a row is unusable (ADR-0248).
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.write(f"# schema_version={SCHEMA_VERSION}\n")
            fh.write("port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,"
                     "date,operator,notes\n")
            fh.write("center,water,300,60,50,3000,,,\n")
            fh.write("center,water,3OO,60,50,3000,,,\n")    # letter O typo
            fh.write("center,water,150,,50,,,,\n")          # no volume
        self.assertEqual(len(read_points(self.path)), 1)
        self.assertEqual(count_skipped_rows(self.path), 2)
        self.assertEqual(count_skipped_rows(os.path.join(self.dir, "no.csv")), 0)
        # The same two numbers from one read (ADR-0266).
        pts, skipped = read_points_counted(self.path)
        self.assertEqual((len(pts), skipped), (1, 2))
        self.assertEqual(
            read_points_counted(os.path.join(self.dir, "no.csv")), ([], 0))

    def test_reload_returns_the_skipped_rows_of_that_read(self):
        """reward_volume.reload_calibration loads the curve and returns how
        many rows of that same read were unusable (ADR-0266)."""
        from tmaze.core.reward import reward_volume
        with open(self.path, "w", encoding="utf-8", newline="") as fh:
            fh.write(f"# schema_version={SCHEMA_VERSION}\n")
            fh.write("port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,"
                     "date,operator,notes\n")
            fh.write("center,water,300,60,50,3000,,,\n")
            fh.write("center,water,3OO,60,50,3000,,,\n")
        before = reward_volume._CALIBRATION_PATH
        try:
            self.assertEqual(reward_volume.reload_calibration(self.path), 1)
            self.assertEqual(reward_volume.reward_volume_ul(
                300, port="center", liquid="water"), 60.0)
        finally:
            reward_volume._CALIBRATION_PATH = before
            reward_volume.reload_calibration()


_V1_HEADER = "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
_V2_HEADER = "port,valve,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"


class TestValveColumn(unittest.TestCase):
    """docs/decisions/0306: rows name their valve; no valve means R2, and
    another valve never sizes an R2 reward."""

    def test_v1_file_without_a_valve_is_r2(self):
        data = (_V1_HEADER + "center,sucrose_10pct,300,45,50,2250,,,\n").encode()
        self.assertEqual(measured_curves(data), {("center", "sucrose_10pct"): {300: 45.0}})
        self.assertEqual(measured_valves(data), {("center", "R2", "sucrose_10pct")})
        pts, skipped = points_from_lines(data.decode().splitlines())
        self.assertEqual((pts[0].valve, skipped), ("R2", 0))

    def test_other_valves_are_kept_apart(self):
        data = (_V2_HEADER + "center,R2,sucrose_10pct,300,45,50,2250,,,\n"
                "center,R1,sucrose_10pct,300,70,50,3500,,,\n"
                "left,,water,300,60,50,3000,,,\n").encode()
        self.assertEqual(measured_curves(data), {("center", "sucrose_10pct"): {300: 45.0},
                                                 ("left", "water"): {300: 60.0}})
        self.assertEqual(measured_curves(data, "R1"), {("center", "sucrose_10pct"): {300: 70.0}})
        self.assertEqual(measured_valves(data), {("center", "R2", "sucrose_10pct"),
                                                 ("center", "R1", "sucrose_10pct"),
                                                 ("left", "R2", "water")})
        pts, _ = points_from_lines(data.decode().splitlines())
        self.assertEqual(to_lookup(pts)[("center", "sucrose_10pct")], {300: 45.0})

    def test_same_point_on_two_valves_is_not_a_duplicate(self):
        data = (_V2_HEADER + "center,R2,water,300,60,50,3000,,,\n"
                "center,R3,water,300,40,50,2000,,,\n").encode()
        self.assertEqual(measured_curves(data, "R3"), {("center", "water"): {300: 40.0}})
        with self.assertRaises(ValueError):
            measured_curves(data + b"center,,water,300,61,50,3050,,,\n")

    def test_unknown_valve_is_refused_or_skipped(self):
        data = (_V2_HEADER + "center,R4,water,300,60,50,3000,,,\n").encode()
        with self.assertRaises(ValueError):
            measured_curves(data)
        self.assertEqual(points_from_lines(data.decode().splitlines()), ([], 1))
        self.assertEqual(normalize_valve(" r1 "), "R1")

    def test_writer_records_the_valve(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cal.csv")
            points = [CalibrationPoint("center", "water", 300, 60.0),
                      CalibrationPoint("center", "water", 300, 40.0, valve="R3")]
            write_points(path, upsert_points([], points))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read().splitlines()[1], _V2_HEADER.strip())
            self.assertEqual({p.key() for p in read_points(path)},
                             {("center", "R2", "water", 300), ("center", "R3", "water", 300)})


if __name__ == "__main__":
    unittest.main()
