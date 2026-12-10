"""
test_session_limit.py - headless tests for the shared session-limit arithmetic.

Covers the pure ``session_limit`` core (docs/decisions/0190 / 0264, WP-4G6):
when a limit is reached (count vs time, tie, disabled, a blank side), the clock
text and the countdown token; and that the Phase 3 ``session_cap`` names that
call it give the same answers and texts as before the move.

Run from host/:  python -m unittest tests.test_session_limit
"""

from __future__ import annotations

import unittest

from tmaze.core.phase3 import session_cap
from tmaze.core.session import session_limit as sl


class TestEvaluate(unittest.TestCase):
    def test_running(self):
        st = sl.evaluate(87, 120, 22 * 60 + 10, 45.0)
        self.assertFalse(st.reached)
        self.assertIsNone(st.reason)
        self.assertEqual(st.count_left, 33)
        self.assertAlmostEqual(st.seconds_left, 45 * 60 - (22 * 60 + 10))

    def test_count_limit(self):
        st = sl.evaluate(120, 120, 30 * 60, 45.0)
        self.assertEqual((st.reached, st.reason, st.count_left),
                         (True, sl.REASON_COUNT, 0))
        self.assertEqual(sl.evaluate(125, 120, 30 * 60, 45.0).count_left, 0)

    def test_time_limit(self):
        st = sl.evaluate(90, 120, 45 * 60, 45.0)
        self.assertEqual((st.reached, st.reason, st.count_left, st.seconds_left),
                         (True, sl.REASON_TIME, 30, 0.0))
        self.assertEqual(sl.evaluate(90, 120, 50 * 60, 45.0).seconds_left, 0.0)

    def test_count_wins_the_tie(self):
        self.assertEqual(sl.evaluate(120, 120, 45 * 60, 45.0).reason,
                         sl.REASON_COUNT)

    def test_disabled_never_fires_but_reports_what_is_left(self):
        st = sl.evaluate(500, 10, 3600, 1.0, enabled=False)
        self.assertEqual((st.reached, st.reason, st.count_left, st.seconds_left),
                         (False, None, 0, 0.0))


class TestBlankSide(unittest.TestCase):
    """A limit with only a count or only minutes (owner, 2026-12-10)."""

    def test_no_count_limit(self):
        st = sl.evaluate(10_000, None, 20 * 60, 45.0)
        self.assertFalse(st.reached)
        self.assertIsNone(st.count_left)
        st = sl.evaluate(10_000, None, 45 * 60, 45.0)
        self.assertEqual((st.reached, st.reason, st.count_left),
                         (True, sl.REASON_TIME, None))

    def test_no_minutes_limit(self):
        st = sl.evaluate(149, 150, 10 * 3600, None)
        self.assertFalse(st.reached)
        self.assertIsNone(st.seconds_left)
        st = sl.evaluate(150, 150, 10 * 3600, None)
        self.assertEqual((st.reached, st.reason, st.seconds_left),
                         (True, sl.REASON_COUNT, None))

    def test_both_blank_never_fires(self):
        self.assertEqual(sl.evaluate(10_000, None, 10 * 3600, None),
                         sl.LimitStatus(False, None, None, None))


class TestText(unittest.TestCase):
    def test_mmss(self):
        self.assertEqual(sl.mmss(0), "0:00")
        self.assertEqual(sl.mmss(22 * 60 + 10.9), "22:10")
        self.assertEqual(sl.mmss(-5), "0:00")

    def test_countdown_both_sides(self):
        self.assertEqual(sl.format_countdown("cap", 87, 120, 22 * 60 + 10, 45.0),
                         "cap: 87/120 \u00b7 22:10/45:00")

    def test_countdown_blank_side_has_no_maximum(self):
        self.assertEqual(sl.format_countdown("limit", 87, None, 22 * 60 + 10, 45.0),
                         "limit: 87 \u00b7 22:10/45:00")
        self.assertEqual(sl.format_countdown("limit", 87, 150, 22 * 60 + 10, None),
                         "limit: 87/150 \u00b7 22:10")


def _old_evaluate(completed, elapsed_s, cfg):
    """``session_cap.evaluate`` as written before WP-4G6, kept to prove the move
    changed no answer."""
    trials_left = max(0, cfg.max_trials - int(completed))
    seconds_left = max(0.0, cfg.max_minutes * 60.0 - float(elapsed_s))
    if not cfg.enabled:
        return session_cap.CapStatus(False, None, trials_left, seconds_left)
    if trials_left == 0:
        return session_cap.CapStatus(True, "trials", 0, seconds_left)
    if seconds_left == 0.0:
        return session_cap.CapStatus(True, "time", trials_left, 0.0)
    return session_cap.CapStatus(False, None, trials_left, seconds_left)


class TestPhase3NamesUnchanged(unittest.TestCase):
    """The Phase 3 file keeps its names and words by calling the shared core."""

    def test_evaluate_matches_the_old_formula(self):
        # Cohort 1's 120 trials / 45 min, plus a few other valid settings
        # (phase3_config only accepts whole trial counts and minutes > 0).
        settings = ((120, 45.0), (1, 0.5), (80, 30.0), (200, 90.5))
        for enabled in (True, False):
            for max_trials, max_minutes in settings:
                cfg = session_cap.SessionCapConfig(
                    enabled=enabled, max_trials=max_trials, max_minutes=max_minutes)
                limit_s = max_minutes * 60.0
                for completed in (0, 1, max_trials - 1, max_trials,
                                  max_trials + 1, 500):
                    for elapsed in (0.0, 0.5, limit_s - 0.1, limit_s,
                                    limit_s + 0.1, 9999.0):
                        self.assertEqual(
                            session_cap.evaluate(completed, elapsed, cfg),
                            _old_evaluate(completed, elapsed, cfg),
                            (enabled, max_trials, max_minutes, completed, elapsed))

    def test_saved_reason_words_are_unchanged(self):
        cfg = session_cap.SessionCapConfig(max_trials=2, max_minutes=1.0)
        self.assertEqual(session_cap.evaluate(2, 0, cfg).reason, "trials")
        self.assertEqual(session_cap.evaluate(0, 60, cfg).reason, "time")
        self.assertEqual(session_cap.REASON_TIME, sl.REASON_TIME)

    def test_countdown_and_clock_are_the_shared_ones(self):
        cfg = session_cap.SessionCapConfig(max_trials=120, max_minutes=45.0)
        self.assertEqual(session_cap.format_countdown(cfg, 87, 22 * 60 + 10),
                         sl.format_countdown("cap", 87, 120, 22 * 60 + 10, 45.0))
        self.assertIs(session_cap.mmss, sl.mmss)


if __name__ == "__main__":
    unittest.main()
