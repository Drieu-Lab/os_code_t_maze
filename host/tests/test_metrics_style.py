"""
test_metrics_style.py - headless tests for the Metrics tab's shared marker rules.

Covers ``metrics_style`` (docs/decisions/0237): the non-stem marker opacity and
width (the offline dashboard's formulas) and the delay behind an open gap's
darkness, with and without UTC offsets on the stamps.

Run from host/:  python -m unittest test_metrics_style
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from tmaze.core.phase3.phase3_traces import NonstemGap
from tmaze.ui import metrics_style as ms


def _gap(**kw):
    base = dict(trial=5, n=1, n_left=1, n_right=0, side="LEFT",
                first_iso="2026-12-03T10:00:00", detour_s=30.0, open=False)
    base.update(kw)
    return NonstemGap(**base)


class TestAlphaAndWidth(unittest.TestCase):
    def test_alpha_ramps_to_full_at_two_minutes(self):
        self.assertAlmostEqual(ms.nonstem_alpha(0.0), 0.35)
        self.assertAlmostEqual(ms.nonstem_alpha(60.0), 0.675)
        self.assertAlmostEqual(ms.nonstem_alpha(120.0), 1.0)
        self.assertAlmostEqual(ms.nonstem_alpha(600.0), 1.0)

    def test_unknown_delay_is_mid_grey(self):
        self.assertAlmostEqual(ms.nonstem_alpha(None), 0.6)

    def test_width_grows_with_trips_up_to_four(self):
        widths = [ms.nonstem_width(n) for n in (1, 2, 4, 9)]
        self.assertEqual(widths, [2 * 0.75, 3 * 0.75, 5 * 0.75, 5 * 0.75])


class TestGapDelay(unittest.TestCase):
    def test_closed_gap_uses_recorded_detour(self):
        self.assertEqual(ms.gap_detour_s(_gap(), datetime(2030, 1, 1)), 30.0)

    def test_open_gap_measures_to_now(self):
        g = _gap(open=True, detour_s=None)
        now = datetime(2026, 12, 3, 10, 0, 45)
        self.assertAlmostEqual(ms.gap_detour_s(g, now), 45.0)
        later = ms.nonstem_color(g, now + timedelta(seconds=60))[3]
        self.assertGreater(later, ms.nonstem_color(g, now)[3])

    def test_open_gap_with_offset_stamp_and_naive_now(self):
        tz = timezone(timedelta(hours=-5))
        first = datetime(2026, 12, 3, 10, 0, 0, tzinfo=tz)
        g = _gap(open=True, detour_s=None, first_iso=first.isoformat())
        now = (first + timedelta(seconds=20)).astimezone().replace(tzinfo=None)
        self.assertAlmostEqual(ms.gap_detour_s(g, now), 20.0)

    def test_unparseable_first_stamp_is_unknown(self):
        g = _gap(open=True, detour_s=None, first_iso="")
        self.assertIsNone(ms.gap_detour_s(g, datetime(2026, 12, 3)))

    def test_colour_follows_side(self):
        c = ms.nonstem_color(_gap(side="RIGHT"), datetime(2026, 12, 3))
        self.assertEqual(c[:3], ms.rgb(255, 127, 14))


if __name__ == "__main__":
    unittest.main()
