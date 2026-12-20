"""The Metrics tab's shared trial axis and inspected-trial readout
(docs/decisions/0338): one viewport, window, probe switch and cursor for the
traces and the choice raster, and a readout that names its window and only
reports facts.

Pure stdlib; no Tk.  Run from host/:  python -m unittest tests.test_trial_axis
"""
from __future__ import annotations

import unittest

from tmaze.core.phase3.phase3_traces import BlockSpan, NonstemGap, TraceResult
from tmaze.core.phase3.trial_axis import TrialAxis, trial_readout, window_text


class _Calls:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1


class TrialAxisTest(unittest.TestCase):
    def setUp(self):
        self.axis = TrialAxis(window_n=20)
        self.traces, self.raster = _Calls(), _Calls()
        self.axis.subscribe(self.traces, key="traces")
        self.axis.subscribe(self.raster, key="raster")

    def test_extent_is_the_largest_report_and_tells_only_the_others(self):
        self.axis.report_extent("traces", 40.5)
        self.assertEqual((self.traces.n, self.raster.n), (0, 1))
        self.axis.report_extent("raster", 30.5)
        self.assertEqual(self.axis.total, 40.5)
        self.assertEqual((self.traces.n, self.raster.n), (0, 1))
        self.axis.report_extent("traces", 40.5)       # unchanged: no redraw
        self.assertEqual((self.traces.n, self.raster.n), (0, 1))

    def test_follow_limits_end_at_the_extent(self):
        self.axis.report_extent("traces", 100.5)
        self.axis.report_extent("raster", 100.5)
        self.axis.set_width(20)
        xlo, xhi, lo, hi = self.axis.limits()
        self.assertEqual((xlo, xhi), (80.5, 100.5))
        self.assertAlmostEqual(hi, 1.0)

    def test_scrolling_past_either_end_does_not_build_up(self):
        self.axis.report_extent("traces", 100.5)
        self.axis.set_width(20)
        self.axis.limits()
        for _ in range(3):
            self.axis.scroll("scroll", "1", "pages")
        self.assertAlmostEqual(self.axis.start, 80.5)
        self.axis.scroll("scroll", "-1", "pages")
        self.assertAlmostEqual(self.axis.limits()[0], 60.5)
        for _ in range(6):
            self.axis.scroll("scroll", "-1", "pages")
        self.assertEqual(self.axis.start, 0.0)
        self.axis.scroll("scroll", "1", "units")
        self.assertAlmostEqual(self.axis.limits()[0], 2.0)

    def test_pan_stops_following_and_latest_resumes(self):
        self.axis.report_extent("traces", 100.5)
        self.axis.set_width(20)
        self.axis.limits()
        self.assertTrue(self.axis.scroll("moveto", "0.1"))
        self.assertFalse(self.axis.follow)
        xlo, xhi, _lo, _hi = self.axis.limits()
        self.assertAlmostEqual(xlo, 10.05)
        self.axis.report_extent("traces", 120.5)      # a new trial arrives
        self.assertAlmostEqual(self.axis.limits()[0], 10.05)
        self.axis.snap_latest()
        self.assertEqual(self.axis.limits()[1], 120.5)

    def test_page_scroll_moves_one_width(self):
        self.axis.report_extent("traces", 100.5)
        self.axis.set_width(20)
        self.axis.limits()                             # follow: start 80.5
        self.axis.scroll("scroll", "-1", "pages")
        self.assertAlmostEqual(self.axis.limits()[0], 60.5)

    def test_whole_session_has_nothing_to_pan(self):
        self.axis.report_extent("traces", 100.5)
        self.assertFalse(self.axis.scroll("moveto", "0.5"))
        self.assertTrue(self.axis.follow)
        self.assertEqual(self.axis.limits()[:2], (0.0, 100.5))

    def test_controls_notify_every_view(self):
        self.axis.set_window(10)
        self.axis.set_show_probe(False)
        self.axis.set_width(0)                         # already whole session
        self.assertEqual((self.traces.n, self.raster.n), (2, 2))
        self.assertEqual(self.axis.window_n, 10)
        self.axis.set_window(1)
        self.assertEqual(self.axis.window_n, 2)

    def test_click_inspects_toggles_and_ignores_outside_trials(self):
        self.axis.click_trial(7.3, last_trial=10)
        self.assertEqual(self.axis.cursor, 7)
        self.axis.click_trial(6.6, last_trial=10)      # same trial: clear
        self.assertIsNone(self.axis.cursor)
        self.axis.click_trial(11.2, last_trial=10)
        self.axis.click_trial(0.2, last_trial=10)
        self.axis.click_trial(None, last_trial=10)
        self.assertIsNone(self.axis.cursor)


def _result(**kw):
    base = dict(
        trial=[1, 2, 3], t=[0.0, 30.0, 60.0], iti_med_s=[None, 4.0, 5.5],
        accuracy=[None, 0.5, 0.67], high_acc=[None, 1.0, 1.0],
        low_acc=[None, 0.0, 0.5], side_bias_left=[1.0, 0.5, 0.33],
        alt_rate=[None, 1.0, 1.0], cue_switch_rate=[None, 1.0, 0.5],
        choice=["LEFT", "RIGHT", "LEFT"], correct=[True, False, True],
        probe=[False, False, True], oob=[True, False, False],
        cue_side=["LEFT", "LEFT", "LEFT"], cue_switched=[None, False, False],
        blocks=[BlockSpan(30.0, 30.0, "side_bias", start_trial=2, end_trial=2)],
        nonstem_gaps=[NonstemGap(trial=3, n=2, n_left=1, n_right=1, side="BOTH",
                                 first_iso="2026-12-20T10:15:02", detour_s=12.4)],
        window_n=20, iti_window_n=8)
    base.update(kw)
    return TraceResult(**base)


class TrialReadoutTest(unittest.TestCase):
    def test_facts_for_one_trial(self):
        text = trial_readout(_result(), 3)
        for part in ("Trial 3", "cue LEFT (cue repeated)", "chose LEFT, correct",
                     "probe trial (unrewarded)", "accuracy 0.67 (HIGH 1.00, LOW 0.50)",
                     "P(left) 0.33", "cue switch (schedule) 0.50",
                     "ITI median 5.5 s",
                     "2 non-stem trips before it (1 L, 1 R) from 10:15:02, "
                     "12 s before its start",
                     "rates over the last 20 trials, ITI over the last 8"):
            self.assertIn(part, text)

    def test_block_trial_and_missing_rates(self):
        text = trial_readout(_result(), 2)
        self.assertIn("chose RIGHT, incorrect", text)
        self.assertIn("side bias block", text)
        self.assertNotIn("non-stem", text)
        first = trial_readout(_result(), 1)
        self.assertIn("accuracy - (HIGH -, LOW -)", first)
        self.assertIn("ITI median -", first)
        self.assertNotIn("(cue", first)

    def test_one_window_is_named_once(self):
        text = trial_readout(_result(iti_window_n=20), 2)
        self.assertTrue(text.endswith("rates over the last 20 trials"))
        self.assertEqual(window_text(_result(iti_window_n=20)),
                         "Rates: rolling over the last 20 completed trials.")

    def test_not_a_completed_trial(self):
        self.assertEqual(trial_readout(_result(), 9), "")
        self.assertEqual(trial_readout(_result(), None), "")

    def test_no_causal_wording(self):
        text = trial_readout(_result(), 3).lower()
        for word in ("because", "caused", "due to", "led to"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
