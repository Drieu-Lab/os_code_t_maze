"""
test_reward_volume.py - headless tests for the pulse-duration -> volume lookup.

Covers the single-point proportional fallback (unchanged from ADR-0019),
multi-point linear inter/extrapolation, per-(port, liquid) lookup, the
liquid -> water -> in-code fallback chain, and the missing-file fallback, per
docs/decisions/0091. Points reward_volume at a temp calibration file via
``reload_calibration`` and restores the default in tearDown so other tests
(e.g. test_reward_dispatcher) still see the real host CSV. Pure stdlib; no Tk.

Run from host/:  python -m unittest test_reward_volume
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from tmaze.core.reward import reward_volume as rv
from tmaze.core.reward.reward_calibration import CalibrationPoint, write_points


class _CalFile(unittest.TestCase):
    """Base that writes a temp calibration file and points reward_volume at it."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "cal.csv")

    def tearDown(self):
        # Restore the default (real host CSV) source so we don't leak our temp
        # path/cache into later tests.
        rv._CALIBRATION_PATH = None
        rv.reload_calibration()
        shutil.rmtree(self.dir, ignore_errors=True)

    def load(self, points):
        write_points(self.path, points)
        rv.reload_calibration(self.path)


class TestSinglePoint(_CalFile):
    def test_proportional_when_one_point(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertAlmostEqual(rv.reward_volume_ul(300, port="center", liquid="water"), 60.0)
        self.assertAlmostEqual(rv.reward_volume_ul(150, port="center", liquid="water"), 30.0)
        self.assertAlmostEqual(rv.reward_volume_ul(600, port="center", liquid="water"), 120.0)

    def test_nonpositive_and_none(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertEqual(rv.reward_volume_ul(0, port="center", liquid="water"), 0.0)
        self.assertEqual(rv.reward_volume_ul(-10, port="center", liquid="water"), 0.0)
        self.assertEqual(rv.reward_volume_ul(None, port="center", liquid="water"), 0.0)


class TestMultiPoint(_CalFile):
    def test_interpolation_and_extrapolation(self):
        self.load([
            CalibrationPoint("center", "water", 100, 20.0),
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "water", 500, 90.0),
        ])
        self.assertAlmostEqual(rv.reward_volume_ul(100, port="center", liquid="water"), 20.0)
        # Between 300 and 500: halfway -> (60+90)/2 = 75.
        self.assertAlmostEqual(rv.reward_volume_ul(400, port="center", liquid="water"), 75.0)
        # Below the first point extrapolates along the first segment (slope 0.2).
        self.assertAlmostEqual(rv.reward_volume_ul(50, port="center", liquid="water"), 10.0)
        # Above the last point extrapolates along the last segment (slope 0.15).
        self.assertAlmostEqual(rv.reward_volume_ul(600, port="center", liquid="water"), 105.0)


class TestPerLiquidAndPort(_CalFile):
    def test_liquid_selects_its_own_curve(self):
        self.load([
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0),
        ])
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port="center", liquid="sucrose_10pct"), 45.0)
        self.assertAlmostEqual(rv.reward_volume_ul(300, port="center", liquid="water"), 60.0)

    def test_liquid_fallback_to_water(self):
        # Only water measured; asking for sucrose falls back to the water curve.
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port="center", liquid="sucrose_10pct"), 60.0)

    def test_port_index_accepted(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        # Port index 2 == center.
        self.assertAlmostEqual(rv.reward_volume_ul(300, port=2, liquid="water"),
                               60.0)

    def test_uncharacterized_port_uses_incode_fallback(self):
        # A port with no data (and no water for it) falls back to the in-code
        # central bench point (300 ms -> 60 uL, proportional).
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertAlmostEqual(rv.reward_volume_ul(150, port="left",
                                                   liquid="sucrose_10pct"), 30.0)


class TestMissingFile(_CalFile):
    def test_missing_file_uses_incode_fallback(self):
        missing = os.path.join(self.dir, "nope.csv")
        rv.reload_calibration(missing)
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port="center", liquid="sucrose_10pct"), 60.0)
        self.assertAlmostEqual(
            rv.reward_volume_ul(150, port="center", liquid="sucrose_10pct"), 30.0)


class TestInverse(_CalFile):
    """``pulse_ms_for_volume`` is the inverse of ``reward_volume_ul`` over the
    same curve (docs/decisions/0191): a per-animal target volume maps back to
    the pulse width that dispenses it."""

    def test_single_point_is_proportional(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertAlmostEqual(rv.pulse_ms_for_volume(30.0, port="center", liquid="water"), 150.0)
        self.assertAlmostEqual(rv.pulse_ms_for_volume(120.0, port="center", liquid="water"), 600.0)

    def test_multi_point_round_trips(self):
        self.load([
            CalibrationPoint("center", "water", 100, 20.0),
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "water", 500, 90.0),
        ])
        # Measured points come back exactly; interior targets land on the segment.
        self.assertAlmostEqual(rv.pulse_ms_for_volume(60.0, port="center", liquid="water"), 300.0)
        self.assertAlmostEqual(rv.pulse_ms_for_volume(75.0, port="center", liquid="water"), 400.0)
        # Outside the measured range extrapolates along the end segments.
        self.assertAlmostEqual(rv.pulse_ms_for_volume(10.0, port="center", liquid="water"), 50.0)
        self.assertAlmostEqual(rv.pulse_ms_for_volume(105.0, port="center", liquid="water"), 600.0)
        # Round trip through the forward lookup for arbitrary targets.
        for target in (25.0, 47.5, 66.7, 88.0):
            ms = rv.pulse_ms_for_volume(target, port="center", liquid="water")
            self.assertAlmostEqual(rv.reward_volume_ul(ms, port="center", liquid="water"), target)

    def test_nonpositive_target(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        self.assertEqual(rv.pulse_ms_for_volume(0.0, port="center", liquid="water"), 0.0)
        self.assertEqual(rv.pulse_ms_for_volume(-5.0, port="center", liquid="water"), 0.0)
        self.assertEqual(rv.pulse_ms_for_volume("abc", port="center", liquid="water"), 0.0)

    def test_round_pulse_ms(self):
        self.assertEqual(rv.round_pulse_ms(351.4), 350)
        self.assertEqual(rv.round_pulse_ms(387.6), 390)
        self.assertEqual(rv.round_pulse_ms(272.5), 270)
        # Never rounds to 0 ms (that would be "no reward" to the firmware).
        self.assertEqual(rv.round_pulse_ms(1.0), rv.PULSE_MS_STEP)
        self.assertEqual(rv.round_pulse_ms(123.4, step=0), 123)


class TestRealCalibration(unittest.TestCase):
    """Sanity check against the committed host/reward_calibration.csv so a
    hand-computed per-animal width (ADR-0191) agrees with the code."""

    def setUp(self):
        rv._CALIBRATION_PATH = None
        rv.reload_calibration()

    def test_seventy_ul_is_about_365_ms(self):
        ms = rv.pulse_ms_for_volume(70.0, port="center", liquid="sucrose_10pct")
        self.assertEqual(rv.round_pulse_ms(ms), 365)
        # 8 / 9 / 6 mL per day over 120 trials (docs/decisions/0191 worked example).
        self.assertEqual(rv.round_pulse_ms(
            rv.pulse_ms_for_volume(8000 / 120, port="center", liquid="sucrose_10pct")), 350)
        self.assertEqual(rv.round_pulse_ms(
            rv.pulse_ms_for_volume(75.0, port="center", liquid="sucrose_10pct")), 390)
        self.assertEqual(rv.round_pulse_ms(
            rv.pulse_ms_for_volume(50.0, port="center", liquid="sucrose_10pct")), 275)


class TestPortAndLiquidRequired(_CalFile):
    """ADR-0238: the lookups no longer default to "center, 10% sucrose", so a
    caller can't silently ignore the liquid actually in the line."""

    def test_missing_port_or_liquid_is_an_error(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        with self.assertRaises(TypeError):
            rv.reward_volume_ul(300)                               # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            rv.reward_volume_ul(300, liquid="water")               # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            rv.pulse_ms_for_volume(60.0, port="center")            # type: ignore[call-arg]

    def test_water_and_sucrose_diverge(self):
        self.load([
            CalibrationPoint("center", "water", 100, 25.0),
            CalibrationPoint("center", "water", 500, 125.0),
            CalibrationPoint("center", "sucrose_10pct", 100, 11.0),
            CalibrationPoint("center", "sucrose_10pct", 500, 97.0),
        ])
        water = rv.reward_volume_ul(300, port="center", liquid="water")
        sucrose = rv.reward_volume_ul(300, port="center", liquid="10% sucrose")
        self.assertAlmostEqual(water, 75.0)
        self.assertAlmostEqual(sucrose, 54.0)
        # And the inverse: the same 70 uL needs a longer pulse of sucrose.
        self.assertLess(rv.pulse_ms_for_volume(70.0, port=2, liquid="water"),
                        rv.pulse_ms_for_volume(70.0, port=2, liquid="sucrose_10pct"))


class TestWidthForVolume(_CalFile):
    """The one volume -> valve time step both task tabs arm with
    (docs/decisions/0264, WP-4G5): the rounded width plus whether the curve
    was measured; None when the curve gives no time above 0 ms."""

    def test_measured_curve(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0, n_pulses=10)])
        self.assertEqual(rv.width_for_volume(70.0, port=2, liquid="water"),
                         rv.VolumeWidth(350, True))

    def test_fallback_curves_are_not_measured(self):
        # A placeholder row (no pulses measured) still sizes, as the water
        # curve for another liquid and as the in-code point for another port.
        self.load([CalibrationPoint("center", "water", 300, 60.0)])
        for port, liquid in ((2, "water"), (2, "10% sucrose"),
                             ("left", "water")):
            with self.subTest(port=port, liquid=liquid):
                self.assertEqual(
                    rv.width_for_volume(70.0, port=port, liquid=liquid),
                    rv.VolumeWidth(350, False))

    def test_same_width_as_the_two_steps_it_replaces(self):
        self.load([
            CalibrationPoint("center", "water", 100, 20.0, n_pulses=10),
            CalibrationPoint("center", "water", 300, 60.0, n_pulses=10),
            CalibrationPoint("center", "water", 500, 90.0, n_pulses=10),
        ])
        for target in (5.0, 25.0, 47.5, 66.7, 88.0, 120.0):
            with self.subTest(target=target):
                self.assertEqual(
                    rv.width_for_volume(target, port=2, liquid="water").pulse_ms,
                    rv.round_pulse_ms(rv.pulse_ms_for_volume(
                        target, port=2, liquid="water")))

    def test_no_time_above_zero_is_none(self):
        # A curve whose first segment reaches 0 uL below 0 ms: a small volume
        # inverts to no time at all. Before WP-4G5 shaping fired 5 ms here.
        self.load([CalibrationPoint("center", "water", 50, 20.0, n_pulses=10),
                   CalibrationPoint("center", "water", 100, 25.0, n_pulses=10)])
        self.assertEqual(rv.width_for_volume(10.0, port=2, liquid="water"),
                         rv.VolumeWidth(None, True))
        self.assertEqual(rv.width_for_volume(22.0, port=2, liquid="water"),
                         rv.VolumeWidth(70, True))

    def test_nonpositive_target_is_none(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0, n_pulses=10)])
        for target in (0.0, -5.0):
            with self.subTest(target=target):
                self.assertIsNone(
                    rv.width_for_volume(target, port=2, liquid="water").pulse_ms)

    def test_real_file_seventy_ul_of_sucrose(self):
        rv._CALIBRATION_PATH = None
        rv.reload_calibration()
        self.assertEqual(
            rv.width_for_volume(70.0, port=2, liquid="10% sucrose"),
            rv.VolumeWidth(365, True))
        self.assertEqual(
            rv.width_for_volume(70.0, port=2, liquid="water"),
            rv.VolumeWidth(350, False))

    def test_the_shared_words(self):
        self.assertEqual(
            rv.unmeasured_curve_text(2, "sucrose_10pct"),
            "reward_calibration.csv has no measured curve for 10% sucrose at "
            "the center port")
        self.assertEqual(
            rv.no_positive_width_text(10, "left", "water"),
            "reward_calibration.csv gives no valve time above 0 ms for 10 uL "
            "of water at the left port")


class TestMeasuredRowsOnly(_CalFile):
    """docs/decisions/0270: a curve with a measured row is built from its
    measured rows only; a curve of seed rows (n_pulses 0) only is kept."""

    def test_a_measured_curve_ignores_its_seed_rows(self):
        self.load([CalibrationPoint("center", "water", 200, 50.0, n_pulses=10),
                   CalibrationPoint("center", "water", 300, 60.0)])
        # One measured point -> proportional through it; the 300 ms seed row
        # (60 uL) would have given 55 uL at 250 ms.
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port=2, liquid="water"), 75.0)
        self.assertEqual(rv.width_for_volume(75.0, port=2, liquid="water"),
                         rv.VolumeWidth(300, True))

    def test_a_seed_only_curve_is_still_used_but_not_measured(self):
        self.load([CalibrationPoint("center", "water", 300, 60.0),
                   CalibrationPoint("center", "sucrose_10pct", 300, 55.0,
                                    n_pulses=10)])
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port=2, liquid="water"), 60.0)
        self.assertFalse(rv.has_measured_curve(2, "water"))
        self.assertTrue(rv.has_measured_curve(2, "sucrose_10pct"))

    def test_another_valve_does_not_measure_the_task_valve(self):
        self.load([CalibrationPoint("center", "water", 300, 50.0),
                   CalibrationPoint("center", "water", 300, 72.0,
                                    n_pulses=10, valve="R1")])
        self.assertFalse(rv.has_measured_curve(2, "water"))
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port=2, liquid="water"), 50.0)

    def test_real_file_unchanged(self):
        rv._CALIBRATION_PATH = None
        rv.reload_calibration()
        self.assertAlmostEqual(
            rv.reward_volume_ul(300, port=2, liquid="water"), 60.0)
        self.assertAlmostEqual(
            rv.reward_volume_ul(365, port=2, liquid="10% sucrose"), 69.9667,
            places=3)


class TestCannotSizeText(_CalFile):
    """docs/decisions/0270: the one refusal sentence both tabs show."""

    def test_sizable_is_none(self):
        self.assertIsNone(rv.cannot_size_text(
            rv.VolumeWidth(365, True), 70, 2, "sucrose_10pct", "reward"))

    def test_unmeasured(self):
        self.assertEqual(
            rv.cannot_size_text(rv.VolumeWidth(350, False), 70, 2, "water",
                                "reward for rat 600"),
            "reward_calibration.csv has no measured curve for water at the "
            "center port, so the 70 uL reward for rat 600 cannot be sized. "
            "Check the port's R2 in Liquids... (Task tab) names the liquid in "
            "the line, or measure that liquid with reward_calibrate.")

    def test_no_positive_width(self):
        self.assertEqual(
            rv.cannot_size_text(rv.VolumeWidth(None, True), 10, 2, "water",
                                "reward of rule 'prime'"),
            "reward_calibration.csv gives no valve time above 0 ms for 10 uL "
            "of water at the center port, so the reward of rule 'prime' "
            "cannot be sized. Check that liquid's rows in "
            "reward_calibration.csv, or measure it again with "
            "reward_calibrate.")


class TestCohort1Parity(unittest.TestCase):
    """ADR-0238 acceptance: Cohort 1 runs "10% sucrose" at the center port, which
    is exactly what the old default arguments assumed - so threading the real
    (port, liquid) through changes none of its numbers. Checked against the
    committed host/reward_calibration.csv, pinned to the values the old
    default-argument calls produced."""

    def setUp(self):
        rv._CALIBRATION_PATH = None
        rv.reload_calibration()

    def test_session_panel_label_matches_old_default(self):
        # The Session panel stores the label "10% sucrose"; normalized it is the
        # old DEFAULT_REWARD_LIQUID, and port index 2 is "center".
        for ms, ul in ((50, 3.8333), (150, 21.0), (250, 44.3333),
                       (300, 55.6667), (365, 69.9667), (500, 97.0)):
            self.assertAlmostEqual(
                rv.reward_volume_ul(ms, port=2, liquid="10% sucrose"), ul,
                places=3)
            self.assertAlmostEqual(
                rv.reward_volume_ul(ms, port="center", liquid=rv.DEFAULT_REWARD_LIQUID),
                rv.reward_volume_ul(ms, port=2, liquid="10% sucrose"))

    def test_per_animal_seventy_ul_still_arms_365_ms(self):
        self.assertEqual(rv.round_pulse_ms(
            rv.pulse_ms_for_volume(70.0, port=2, liquid="10% sucrose")), 365)


if __name__ == "__main__":
    unittest.main()
