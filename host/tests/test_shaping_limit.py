"""
test_shaping_limit.py - headless tests for the shaping session limit core.

Covers ``core/reward/shaping_limit.py`` (docs/decisions/0273, WP-4M4): reading
a profile's ``session_limit`` block (and refusing what it does not know), the
editor's write-back, which rewards count, the last allowed reward, the time
side, the tie, a blank side, and the note / countdown / banner words.

Run from host/:  python -m unittest tests.test_shaping_limit
"""

from __future__ import annotations

import unittest

from tmaze.core.reward import shaping_limit as sl

CENTER = 2


def _limit(rewards=150, minutes=45.0, t0=1000.0):
    lim = sl.ShapingLimit()
    lim.start(sl.ShapingLimitConfig(rewards, minutes), t0)
    return lim


class TestParse(unittest.TestCase):
    def test_absent_block_is_no_limit(self):
        self.assertIsNone(sl.parse_session_limit({"label": "Phase 1"}))
        self.assertIsNone(sl.parse_session_limit({"session_limit": None}))
        self.assertIsNone(sl.parse_session_limit({"session_limit": {}}))

    def test_both_sides(self):
        cfg = sl.parse_session_limit(
            {"session_limit": {"max_rewards": 150, "max_minutes": 45}})
        self.assertEqual(cfg, sl.ShapingLimitConfig(150, 45.0))
        self.assertEqual(cfg.describe(), "150 rewards / 45 min")

    def test_one_side(self):
        self.assertEqual(
            sl.parse_session_limit({"session_limit": {"max_rewards": 100}}),
            sl.ShapingLimitConfig(100, None))
        self.assertEqual(
            sl.parse_session_limit({"session_limit": {"max_minutes": 30.5}}),
            sl.ShapingLimitConfig(None, 30.5))

    def test_refusals(self):
        bad = [
            "150",
            {"max_rewards": 0},
            {"max_rewards": -3},
            {"max_rewards": 1.5},
            {"max_rewards": True},
            {"max_rewards": "150"},
            {"max_minutes": 0},
            {"max_minutes": False},
            {"max_minutes": "45"},
            {"max_rewards": float("inf")},
            {"max_minutes": float("inf")},
            {"max_minutes": float("nan")},
            {"max_trials": 120},
        ]
        for block in bad:
            with self.subTest(block=block):
                with self.assertRaises(ValueError) as cm:
                    sl.parse_session_limit({"session_limit": block}, "phase1")
                self.assertIn("phase1", str(cm.exception))

    def test_whole_float_count_is_accepted(self):
        self.assertEqual(
            sl.parse_session_limit({"session_limit": {"max_rewards": 150.0}}),
            sl.ShapingLimitConfig(150, None))

    def test_validate_profiles_names_the_bad_one(self):
        with self.assertRaises(ValueError) as cm:
            sl.validate_profiles({
                "phase1": {"session_limit": {"max_rewards": 150}},
                "phase2a": {"session_limit": {"max_rewards": -1}}})
        self.assertIn("phase2a", str(cm.exception))


class TestEditorWriteBack(unittest.TestCase):
    def test_two_boxes(self):
        prof = {}
        sl.set_session_limit(prof, "150", "45")
        self.assertEqual(prof["session_limit"],
                         {"max_rewards": 150, "max_minutes": 45})

    def test_an_empty_box_removes_that_side(self):
        prof = {"session_limit": {"max_rewards": 150, "max_minutes": 45}}
        sl.set_session_limit(prof, "150", " ")
        self.assertEqual(prof["session_limit"], {"max_rewards": 150})

    def test_two_empty_boxes_remove_the_block(self):
        prof = {"label": "x", "session_limit": {"max_rewards": 150}}
        sl.set_session_limit(prof, "", "")
        self.assertEqual(prof, {"label": "x"})

    def test_a_bad_box_changes_nothing(self):
        prof = {"session_limit": {"max_rewards": 150}}
        for rewards, minutes in (("abc", ""), ("2.5", ""), ("0", ""),
                                 ("", "-1"), ("inf", ""), ("", "inf"),
                                 ("nan", ""), ("", "-inf")):
            with self.subTest(rewards=rewards, minutes=minutes):
                with self.assertRaises(ValueError):
                    sl.set_session_limit(prof, rewards, minutes)
                self.assertEqual(prof, {"session_limit": {"max_rewards": 150}})

    def test_fractional_minutes_are_kept(self):
        prof = {}
        sl.set_session_limit(prof, "", "22.5")
        self.assertEqual(prof["session_limit"], {"max_minutes": 22.5})


class TestCounting(unittest.TestCase):
    def test_what_counts(self):
        # Design §6, ADR-0308/0309: earned and free events on center R2;
        # never top-ups (of either), presses, other ports or other valves.
        lim = _limit()
        for reason in ("prime", "first_reward"):
            self.assertTrue(lim.note_reward(reason, CENTER), reason)
        for reason in ("topup", "first_reward_topup", "manual", "suppressed", ""):
            self.assertFalse(lim.note_reward(reason, CENTER), reason)
        for port in (0, 1):
            self.assertFalse(lim.note_reward("prime", port), port)
            self.assertFalse(lim.note_reward("first_reward", port), port)
        for sol in (0, 2):
            self.assertFalse(lim.note_reward("prime", CENTER, sol), sol)
        self.assertEqual(lim.rewards, 2)

    def test_free_reward_with_topups_is_one_event(self):
        lim = _limit()
        for reason in ("first_reward", "first_reward_topup", "first_reward_topup"):
            lim.note_reward(reason, CENTER)
        self.assertEqual(lim.rewards, 1)

    def test_saved_ledger_counts_the_same_events(self):
        def row(reason, port="2", sol="1", outcome="sent", source="task"):
            return {"source": source, "reason": reason, "port": port,
                    "sol": sol, "outcome": outcome}
        rows = [row("first_reward"), row("first_reward_topup"),
                row("first_reward_topup"), row("prime"), row("topup"),
                row("prime", outcome="failed"), row("prime", outcome="uncertain"),
                row("prime", outcome="backstop"), row("prime", outcome="stopped"),
                row("prime", port="0"), row("prime", sol="0"),
                row("manual", source="manual"), row("prime", port="x")]
        self.assertEqual(sl.events_in_rows(rows), 2)
        self.assertEqual(sl.events_in_rows(None), 0)

    def test_nothing_counts_without_a_limit(self):
        lim = sl.ShapingLimit()
        self.assertFalse(lim.note_reward("prime", CENTER))
        lim.start(None, 0.0)
        self.assertFalse(lim.note_reward("prime", CENTER))
        self.assertIsNone(lim.check(10_000.0))
        self.assertFalse(lim.refuses("prime"))
        self.assertIsNone(lim.summary_block())
        self.assertEqual(lim.countdown(5.0), "")

    def test_the_last_allowed_reward_reaches_the_limit(self):
        lim = _limit(rewards=3)
        for _ in range(2):
            lim.note_reward("prime", CENTER)
            self.assertIsNone(lim.check(1010.0, "t"))
            self.assertFalse(lim.refuses("prime"))
        lim.note_reward("prime", CENTER)
        hit = lim.check(1010.0, "2026-12-10T10:00:10")
        self.assertEqual(hit, {
            "reason": "rewards", "iso": "2026-12-10T10:00:10", "rewards": 3,
            "elapsed_s": 10.0, "max_rewards": 3, "max_minutes": 45.0})
        self.assertTrue(lim.refuses("prime"))

    def test_reached_only_once(self):
        lim = _limit(rewards=1)
        lim.note_reward("prime", CENTER)
        self.assertIsNotNone(lim.check(1001.0))
        self.assertIsNone(lim.check(1002.0))
        self.assertTrue(lim.refuses("prime"))

    def test_time_side_with_no_reward(self):
        lim = _limit(rewards=150, minutes=45.0)
        self.assertIsNone(lim.check(1000.0 + 45 * 60 - 0.1))
        hit = lim.check(1000.0 + 45 * 60)
        self.assertEqual((hit["reason"], hit["rewards"]), ("time", 0))

    def test_count_wins_the_tie(self):
        lim = _limit(rewards=1, minutes=1.0)
        lim.note_reward("prime", CENTER)
        self.assertEqual(lim.check(1000.0 + 60.0)["reason"], "rewards")

    def test_a_blank_side_never_fires(self):
        lim = _limit(rewards=None, minutes=1.0)
        for _ in range(500):
            lim.note_reward("prime", CENTER)
        self.assertIsNone(lim.check(1030.0))
        self.assertEqual(lim.check(1060.0)["reason"], "time")
        lim = _limit(rewards=2, minutes=None)
        self.assertIsNone(lim.check(1_000_000.0))

    def test_start_begins_afresh(self):
        lim = _limit(rewards=1)
        lim.note_reward("prime", CENTER)
        lim.check(1001.0)
        lim.start(sl.ShapingLimitConfig(1, None), 2000.0)
        self.assertEqual((lim.rewards, lim.reached), (0, None))
        self.assertFalse(lim.refuses("prime"))

    def test_after_the_limit_only_the_last_rewards_topups_go(self):
        # Owner, 2026-12-11: like the cued task, the rules stop after the
        # limit, but the last reward keeps its lick top-ups.
        lim = _limit(rewards=1)
        lim.note_reward("prime", CENTER)
        lim.check(1001.0)
        for reason in ("topup", "first_reward_topup", "topup"):
            self.assertFalse(lim.refuses(reason), reason)
        self.assertFalse(lim.stopped)
        self.assertTrue(lim.refuses("prime"))         # the next reward
        self.assertTrue(lim.stopped)
        for reason in ("topup", "first_reward_topup", "first_reward"):
            self.assertTrue(lim.refuses(reason), reason)

    def test_a_first_reward_after_the_limit_stops_the_rules(self):
        lim = _limit(rewards=150, minutes=45.0)
        lim.check(1000.0 + 45 * 60)
        self.assertTrue(lim.refuses("first_reward"))
        self.assertTrue(lim.stopped)

    def test_nothing_is_refused_before_the_limit(self):
        lim = _limit(rewards=2)
        for reason in ("prime", "topup", "first_reward", "first_reward_topup"):
            self.assertFalse(lim.refuses(reason), reason)
        self.assertFalse(lim.stopped)

    def test_summary_block(self):
        lim = _limit(rewards=2)
        lim.note_reward("prime", CENTER)
        self.assertEqual(lim.summary_block(), {
            "max_rewards": 2, "max_minutes": 45.0, "rewards": 1,
            "reached": None})
        lim.note_reward("first_reward", CENTER)
        lim.check(1005.0, "iso")
        self.assertEqual(lim.summary_block()["reached"]["reason"], "rewards")


class TestWords(unittest.TestCase):
    def test_countdown(self):
        lim = _limit()
        for _ in range(87):
            lim.note_reward("prime", CENTER)
        self.assertEqual(lim.countdown(1000.0 + 22 * 60 + 10),
                         "cap: 87/150 \u00b7 22:10/45:00")
        self.assertEqual(_limit(rewards=None).countdown(1000.0),
                         "cap: 0 \u00b7 0:00/45:00")

    def test_note_text(self):
        hit = {"reason": "rewards", "rewards": 150, "elapsed_s": 1930.0,
               "max_rewards": 150, "max_minutes": 45.0}
        self.assertEqual(
            sl.reached_note_text(hit, 10500.0),
            "session cap reached (150 rewards): 150 rewards in 32:10 - "
            "earned 10.50 mL - remove rat, Stop session")
        hit = dict(hit, reason="time", rewards=40, elapsed_s=2700.0)
        self.assertEqual(
            sl.reached_note_text(hit, 2800.0),
            "session cap reached (45:00 min): 40 rewards in 45:00 - "
            "earned 2.80 mL - remove rat, Stop session")




class TestShapingClock(unittest.TestCase):
    """The limit's clock subtracts pauses only (docs/decisions/0301)."""

    def limit(self, **cfg):
        lim = sl.ShapingLimit()
        lim.start(sl.ShapingLimitConfig(**cfg), 1000.0)
        return lim

    def test_a_pause_extends_the_time_limit(self):
        lim = self.limit(max_minutes=45)
        lim.pause(1000.0 + 600)
        lim.resume(1000.0 + 900)                    # 5 minutes paused
        self.assertIsNone(lim.check(1000.0 + 45 * 60 + 200))
        hit = lim.check(1000.0 + 50 * 60, "iso")
        self.assertEqual((hit["reason"], hit["elapsed_s"]), ("time", 2700.0))

    def test_no_time_passes_while_paused(self):
        lim = self.limit(max_minutes=45)
        lim.pause(1000.0 + 600)
        self.assertIsNone(lim.check(1000.0 + 9 * 3600))
        self.assertTrue(lim.paused)
        self.assertIn("paused", lim.countdown(1000.0 + 9 * 3600))
        lim.resume(1000.0 + 9 * 3600)
        self.assertFalse(lim.paused)

    def test_resume_never_reopens_a_fired_limit(self):
        lim = self.limit(max_rewards=2)
        lim.note_reward("prime", CENTER)
        lim.note_reward("prime", CENTER)
        self.assertIsNotNone(lim.check(1010.0, "iso"))
        lim.pause(1020.0)
        lim.resume(1030.0)
        self.assertTrue(lim.refuses("prime"))

    def test_stop_closes_an_open_pause(self):
        lim = self.limit(max_minutes=45)
        lim.pause(1100.0)
        lim.stop(1400.0)
        rec = lim.clock_record(1400.0)
        self.assertEqual(rec["pauses"][0]["end_s"], 400.0)
        self.assertEqual(rec["training_s"], 100.0)

if __name__ == "__main__":
    unittest.main()
