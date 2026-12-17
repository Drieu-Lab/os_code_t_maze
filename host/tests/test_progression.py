"""Headless tests for earned rewards inside the saved benchmark window
(docs/decisions/0310; design §7, companion §4 WP-DC10P).

Run from host/:  python -m unittest tests.test_progression
"""

import unittest

from tmaze.core.reward import deliveries as dl
from tmaze.core.reward import progression as pg
from tmaze.core.reward import reward_accounting as ra
from tmaze.core.reward.valve_liquids import ValveLiquids
from tmaze.core.session import session_summary
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES
from tmaze.core.session.training_clock import TrainingClock

CAL = (b"# schema_version=2\n"
       b"port,valve,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
       b"center,R2,sucrose_10pct,100,10,10,100,2026-12-01,RJ,\n"
       b"center,R2,sucrose_10pct,300,70,10,700,2026-12-01,RJ,\n")
CENTER, R2 = 2, 1
T0 = 1.8e9
GUIDED = {"return_arms": "may_block", "sprinkles": "none",
          "benchmark_earned": 105, "benchmark_minutes": 45}


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


class Session:
    """One recording: a real ledger and a real training clock (45 min limit)."""

    def __init__(self, max_minutes=45, max_count=150):
        self.clock = Clock()
        grid = ValveLiquids({("center", "R2"): "sucrose_10pct"})
        self.ledger = dl.DeliveryLedger("s", dl.ValveBook(grid, CAL), clock=self.clock)
        self.training = TrainingClock(max_count, max_minutes)
        self.training.start(T0)

    def at(self, minute):
        self.clock.t = T0 + minute * 60.0

    def send(self, reason="prime", *, minute=None, source=dl.SOURCE_TASK,
             outcome=dl.SENT):
        if minute is not None:
            self.at(minute)
        self.clock.t += 0.001
        row = self.ledger.open(source=source, reason=reason, rule_id="r",
                               port=CENTER, sol=R2, ms=300)
        self.ledger.close(row, outcome, self.clock.t)

    def earn(self, n, start=1.0, step=0.1, **kw):
        for i in range(n):
            self.send("prime", minute=start + i * step, **kw)

    def stop(self, minute):
        self.training.stop(T0 + minute * 60.0, 0)
        self.ledger.finish()

    def block(self, guidance=GUIDED, rows=None):
        acc = ra.account(self.ledger.rows() if rows is None else rows)
        return pg.earned_in_window(pg.saved_benchmark(guidance), acc, T0,
                                   self.training.record(0))


class CountTest(unittest.TestCase):
    def test_104_earned_and_one_free_are_105_limit_events_but_104_earned(self):
        s = Session()
        s.send("first_reward", minute=0.5)
        s.earn(104)
        s.stop(45)
        acc = ra.account(s.ledger.rows())
        self.assertEqual(acc.reward_events, 105)
        self.assertEqual(s.block()["earned"], 104)

    def test_105_earned_without_any_echo_or_lick_count_105(self):
        s = Session()
        s.earn(105)
        s.stop(45)
        b = s.block()
        self.assertEqual((b["earned"], b["complete"], b["window_complete"]), (105, True, True))
        self.assertNotIn("reached", b)

    def test_topups_and_manual_presses_never_count(self):
        s = Session()
        s.earn(3)
        s.send("topup")
        s.send("first_reward_topup")
        s.send("manual", source=dl.SOURCE_MANUAL)
        s.stop(45)
        self.assertEqual(s.block()["earned"], 3)

    def test_unsent_earned_grants_are_not_counted_but_reported(self):
        s = Session()
        s.earn(2)
        s.send(minute=5, outcome=dl.FAILED)
        s.send(minute=6, outcome=dl.UNCERTAIN)
        s.ledger.held(source=dl.SOURCE_TASK, reason="prime", rule_id="r",
                      port=CENTER, sol=R2, ms=300, outcome=dl.BACKSTOP)
        s.stop(45)
        b = s.block()
        self.assertEqual((b["earned"], b["earned_not_sent"]), (2, 3))
        self.assertIn("3 earned reward(s) not sent", pg.text(b))

    def test_two_sessions_are_never_pooled(self):
        for _ in range(2):
            s = Session()
            s.earn(60)
            s.stop(45)
            self.assertEqual(s.block()["earned"], 60)


class WindowTest(unittest.TestCase):
    def test_early_stop_shows_the_part_of_the_window_observed(self):
        s = Session()
        s.earn(80)
        s.stop(30)
        b = s.block()
        self.assertEqual((b["earned"], b["observed_s"], b["window_complete"]),
                         (80, 1800.0, False))
        self.assertEqual(pg.text(b), "80 in 30:00 observed of the 45:00 window "
                                     "(saved benchmark: \u2265105 in 45 min)")

    def test_time_expiry_fills_the_window(self):
        s = Session()
        s.earn(98)
        s.training.check(T0 + 46 * 60.0, 98)
        s.stop(50)
        b = s.block()
        self.assertEqual((b["earned"], b["observed_s"], b["window_complete"]),
                         (98, 2700.0, True))
        self.assertEqual(pg.text(b), "98 in 45:00 observed (saved benchmark: \u2265105 in 45 min)")

    def test_pauses_are_not_training_time(self):
        s = Session(max_minutes=None)
        s.training.pause(T0 + 10 * 60.0)
        s.training.resume(T0 + 20 * 60.0)
        s.send(minute=54)      # training minute 44: inside
        s.send(minute=56)      # training minute 46: outside
        s.stop(60)
        b = s.block()
        self.assertEqual((b["earned"], b["observed_s"]), (1, 2700.0))

    def test_count_limit_before_the_window_ends(self):
        s = Session(max_count=3)
        s.earn(3)
        s.training.check(T0 + 2 * 60.0, 3)
        s.stop(10)
        b = s.block()
        self.assertEqual((b["earned"], b["window_complete"]), (3, False))

    def test_revised_benchmark_uses_its_own_window(self):
        s = Session()
        s.send(minute=39)
        s.send(minute=41)
        s.stop(45)
        revised = dict(GUIDED, benchmark_earned=90, benchmark_minutes=40)
        self.assertEqual(s.block()["earned"], 2)
        b = s.block(revised)
        self.assertEqual((b["earned"], b["benchmark"]), (1, {"earned": 90, "minutes": 40}))


class EvidenceTest(unittest.TestCase):
    def test_no_benchmark_means_no_block(self):
        s = Session()
        s.stop(20)
        self.assertIsNone(s.block({"training_days": 2, "sprinkles": "optional"}))
        self.assertIsNone(s.block(None))
        self.assertEqual(pg.text(None), "")

    def test_missing_ledger_clock_or_start_is_unavailable_not_zero(self):
        bm = pg.saved_benchmark(GUIDED)
        s = Session()
        s.stop(45)
        acc = ra.account(s.ledger.rows())
        clock = s.training.record(0)
        for args, reason in (((None, T0, clock), "no delivery ledger"),
                             ((acc, T0, None), "no training clock"),
                             ((acc, None, clock), "no Start time")):
            b = pg.earned_in_window(bm, *args)
            self.assertIsNone(b["earned"])
            self.assertIn(reason, b["missing"])
            self.assertTrue(pg.text(b).startswith("unavailable ("))

    def test_saved_file_gives_the_same_block_as_the_live_ledger(self):
        s = Session()
        s.earn(5)
        s.stop(45)
        saved = dl.parse_csv(s.ledger.render())
        self.assertEqual(s.block(rows=saved), s.block())

    def test_incomplete_history_is_a_lower_bound(self):
        s = Session()
        s.earn(4)
        s.stop(45)
        rows = dl.parse_csv(s.ledger.render())
        rows[0]["host_iso"] = "garbled"
        rows.append({"source": "task", "reason": "prime", "port": "x"})
        b = s.block(rows=rows)
        self.assertEqual((b["earned"], b["complete"]), (3, False))
        self.assertEqual(b["missing"], ["1 earned reward(s) with no readable time",
                                        "1 unreadable ledger row(s)"])
        self.assertTrue(pg.text(b).startswith("at least 3 in 45:00 observed"))


class SummaryTest(unittest.TestCase):
    def build(self, mode, benchmark):
        s = Session()
        s.earn(7)
        s.stop(45)
        return session_summary.build_summary(
            session_id="s", animal="600", t0={"wall": T0, "iso": "x"},
            reward_liquid="10% sucrose", reward_port="center", session_mode=mode,
            training_clock=s.training.record(0), benchmark=benchmark,
            reward_account=ra.account(s.ledger.rows()))

    def test_rules_summary_saves_the_block_and_one_line(self):
        summary = self.build(MODE_RULES, pg.saved_benchmark(GUIDED))
        data = summary.as_dict()
        self.assertEqual(data["schema_version"], 18)
        self.assertEqual(data["progression"]["earned"], 7)
        self.assertIn("  Earned in window: 7 in 45:00 observed "
                      "(saved benchmark: \u2265105 in 45 min)", summary.render_text())

    def test_no_benchmark_or_phase3_adds_no_line(self):
        rules = self.build(MODE_RULES, None)
        self.assertIsNone(rules.as_dict()["progression"])
        self.assertNotIn("Earned in window", rules.render_text())
        cued = self.build(MODE_PHASE3, pg.saved_benchmark(GUIDED))
        self.assertNotIn("progression", cued.as_dict())


if __name__ == "__main__":
    unittest.main()
