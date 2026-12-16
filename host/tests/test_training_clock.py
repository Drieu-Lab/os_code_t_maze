"""
test_training_clock.py - headless tests for the training clock (WP-DC07a, R5).

Covers docs/decisions/0300: training time starts at Start, subtracts pauses
only, the first count or time limit that fires is latched (count wins a tie),
and the check needs only the current time (no new frame). Supplied times only.

Run from host/:  python -m unittest tests.test_training_clock
"""

from __future__ import annotations

import unittest

from tmaze.core.session.training_clock import TrainingClock

MIN = 60.0


def clock(max_count=None, max_minutes=None, start=1000.0) -> TrainingClock:
    c = TrainingClock(max_count, max_minutes)
    c.start(start)
    return c


class TestTime(unittest.TestCase):
    def test_not_started(self):
        st = TrainingClock(150, 45.0).check(5000.0, 0)
        self.assertFalse(st.started)
        self.assertFalse(st.expired)
        self.assertEqual(st.training_s, 0.0)
        self.assertEqual(st.count_left, 150)

    def test_20_minutes_alone_does_not_expire(self):
        c = clock(150, 45.0)
        st = c.check(1000.0 + 20 * MIN, 10)
        self.assertFalse(st.expired)
        self.assertEqual(st.training_s, 20 * MIN)
        self.assertEqual(st.seconds_left, 25 * MIN)

    def test_placement_counts(self):
        # Two minutes of placement before any trial still count (ADR-0300).
        c = clock(None, 45.0)
        st = c.check(1000.0 + 45 * MIN, 0)
        self.assertTrue(st.expired)
        self.assertEqual(st.expired_reason, "time")

    def test_pause_extends_the_limit_by_the_pause(self):
        # 45 minutes + 5 paused = 50 minutes after Start.
        c = clock(None, 45.0)
        c.pause(1000.0 + 10 * MIN)
        c.resume(1000.0 + 15 * MIN)
        self.assertFalse(c.check(1000.0 + 49.9 * MIN, 0).expired)
        st = c.check(1000.0 + 50 * MIN, 0)
        self.assertTrue(st.expired)
        self.assertEqual(st.expired_reason, "time")
        self.assertEqual(st.paused_s, 5 * MIN)
        self.assertEqual(st.training_s, 45 * MIN)

    def test_checked_during_inactivity_without_a_frame(self):
        # Only the time is supplied; the count never changes.
        c = clock(150, 45.0)
        st = c.check(1000.0 + 46 * MIN, 12)
        self.assertTrue(st.expired)
        self.assertEqual(st.expired_reason, "time")

    def test_expiry_is_dated_to_the_instant_not_the_poll(self):
        c = clock(None, 45.0)
        st = c.check(1000.0 + 47 * MIN, 0)
        self.assertEqual(st.expired_at, 1000.0 + 45 * MIN)
        self.assertEqual(st.elapsed_s, 45 * MIN)
        self.assertEqual(st.training_s, 45 * MIN)

    def test_expiry_instant_accounts_for_an_earlier_pause(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 10 * MIN)
        c.resume(1000.0 + 15 * MIN)
        st = c.check(1000.0 + 60 * MIN, 0)
        self.assertEqual(st.expired_at, 1000.0 + 50 * MIN)

    def test_pause_does_not_advance_training(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 40 * MIN)
        st = c.check(1000.0 + 90 * MIN, 0)
        self.assertFalse(st.expired)
        self.assertTrue(st.paused)
        self.assertEqual(st.training_s, 40 * MIN)


class TestCount(unittest.TestCase):
    def test_count_fires_before_time(self):
        c = clock(150, 45.0)
        st = c.check(1000.0 + 30 * MIN, 150)
        self.assertTrue(st.expired)
        self.assertEqual(st.expired_reason, "count")
        self.assertEqual(st.count_left, 0)

    def test_time_fires_before_count(self):
        c = clock(150, 45.0)
        st = c.check(1000.0 + 45 * MIN, 149)
        self.assertEqual(st.expired_reason, "time")
        self.assertEqual(st.count_left, 1)

    def test_tie_goes_to_count(self):
        c = clock(150, 45.0)
        st = c.check(1000.0 + 45 * MIN, 150)
        self.assertEqual(st.expired_reason, "count")

    def test_no_limits_never_expire(self):
        st = clock().check(1000.0 + 500 * MIN, 9999)
        self.assertFalse(st.expired)
        self.assertIsNone(st.count_left)
        self.assertIsNone(st.seconds_left)


class TestLatch(unittest.TestCase):
    def test_resume_cannot_reopen_expired_training(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 46 * MIN)          # paused after the limit passed
        st = c.check(1000.0 + 47 * MIN, 0)  # first asked while paused
        self.assertTrue(st.expired)
        c.resume(1000.0 + 48 * MIN)
        st2 = c.check(1000.0 + 60 * MIN, 0)
        self.assertTrue(st2.expired)
        self.assertEqual(st2.expired_at, 1000.0 + 45 * MIN)
        self.assertEqual(st2.training_s, 45 * MIN)

    def test_first_reason_stays(self):
        c = clock(150, 45.0)
        c.check(1000.0 + 30 * MIN, 150)
        st = c.check(1000.0 + 90 * MIN, 0)       # later time, lower count
        self.assertEqual(st.expired_reason, "count")
        self.assertEqual(st.elapsed_s, 30 * MIN)

    def test_expired_status_is_stable(self):
        c = clock(None, 45.0)
        a = c.check(1000.0 + 46 * MIN, 0)
        b = c.check(1000.0 + 99 * MIN, 0)
        self.assertEqual(a, b)


class TestPauseAndStop(unittest.TestCase):
    def test_repeated_pause_and_resume_are_harmless(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 10 * MIN)
        c.pause(1000.0 + 12 * MIN)          # ignored: keeps the first pause
        c.resume(1000.0 + 15 * MIN)
        c.resume(1000.0 + 20 * MIN)         # ignored
        self.assertEqual(c.check(1000.0 + 20 * MIN, 0).paused_s, 5 * MIN)

    def test_pause_before_start_is_ignored(self):
        c = TrainingClock(None, 45.0)
        c.pause(500.0)
        c.start(1000.0)
        self.assertEqual(c.check(1000.0 + MIN, 0).paused_s, 0.0)

    def test_second_start_is_ignored(self):
        c = clock(None, 45.0)
        c.start(5000.0)
        self.assertEqual(c.check(1000.0 + MIN, 0).start_ts, 1000.0)

    def test_stop_closes_an_open_pause(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 10 * MIN)
        c.stop(1000.0 + 14 * MIN, 0)
        st = c.check(1000.0 + 99 * MIN, 0)
        self.assertFalse(st.paused)
        self.assertFalse(st.expired)
        self.assertEqual(st.paused_s, 4 * MIN)
        self.assertEqual(st.elapsed_s, 14 * MIN)
        self.assertEqual(st.training_s, 10 * MIN)

    def test_stop_records_a_limit_already_passed(self):
        c = clock(None, 45.0)
        c.stop(1000.0 + 50 * MIN, 0)
        st = c.check(1000.0 + 99 * MIN, 0)
        self.assertTrue(st.expired)
        self.assertEqual(st.expired_reason, "time")
        self.assertEqual(st.expired_at, 1000.0 + 45 * MIN)

    def test_stop_records_a_count_already_reached(self):
        c = clock(150, 45.0)
        c.stop(1000.0 + 20 * MIN, 150)
        self.assertEqual(c.check(1000.0 + 21 * MIN, 150).expired_reason, "count")

    def test_stopped_clock_does_not_advance_or_pause(self):
        c = clock(None, 45.0)
        c.stop(1000.0 + 10 * MIN, 0)
        c.pause(1000.0 + 11 * MIN)
        st = c.check(1000.0 + 70 * MIN, 0)
        self.assertFalse(st.expired)
        self.assertEqual(st.training_s, 10 * MIN)




class TestRecord(unittest.TestCase):
    """The saved block (docs/decisions/0301): pauses with causes, active vs
    elapsed time, and the time observed after the limit."""

    def test_pauses_keep_their_cause_and_offsets(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 10 * MIN, "operator")
        c.resume(1000.0 + 15 * MIN)
        c.pause(1000.0 + 20 * MIN, "camera")
        c.stop(1000.0 + 30 * MIN, 0)          # Stop closes the open pause
        rec = c.record(0)
        self.assertEqual(rec["pauses"], [
            {"begin_s": 600.0, "end_s": 900.0, "cause": "operator"},
            {"begin_s": 1200.0, "end_s": 1800.0, "cause": "camera"}])
        self.assertEqual((rec["elapsed_s"], rec["paused_s"], rec["training_s"]),
                         (1800.0, 900.0, 900.0))
        self.assertIsNone(rec["ended_by"])

    def test_observed_after_the_limit(self):
        c = clock(None, 45.0)
        c.pause(1000.0 + 50 * MIN, "operator")      # after expiry: harmless
        c.stop(1000.0 + 60 * MIN, 0)
        rec = c.record(0)
        self.assertEqual((rec["ended_by"], rec["limit_at_s"]), ("time", 2700.0))
        self.assertEqual(rec["training_s"], 2700.0)
        self.assertEqual(rec["observed_after_limit_s"], 900.0)
        self.assertEqual(rec["counted"], 0)

    def test_resume_cannot_reopen_an_expired_clock(self):
        c = clock(150, None)
        c.pause(1100.0)
        c.check(1200.0, 150)
        c.resume(1300.0)
        self.assertTrue(c.check(1400.0, 100).expired)

    def test_no_record_before_start(self):
        self.assertIsNone(TrainingClock(5, 5).record(0, 1.0))

    def test_open_pause_is_listed_while_running(self):
        c = clock(None, 45.0)
        c.pause(1100.0)
        rec = c.record(0, 1200.0)
        self.assertEqual(rec["pauses"], [{"begin_s": 100.0, "end_s": None,
                                          "cause": "operator"}])
        self.assertEqual(rec["training_s"], 100.0)

if __name__ == "__main__":
    unittest.main()
