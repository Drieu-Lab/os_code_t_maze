"""Headless tests for the shared delivery ledger and its use by the reward
dispatcher (docs/decisions/0307).

Run from host/:  python -m unittest tests.test_deliveries
"""

import unittest

from tmaze.core.reward import deliveries as dl
from tmaze.core.reward import reward_dispatcher as rd
from tmaze.core.reward.valve_liquids import ValveLiquids

CAL = (b"# schema_version=2\n"
       b"port,valve,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
       b"center,R2,sucrose_10pct,100,10,10,100,2026-12-01,RJ,\n"
       b"center,R2,sucrose_10pct,300,60,10,600,2026-12-01,RJ,\n"
       b"left,R2,water,100,20,10,200,2026-12-01,RJ,\n"
       b"left,R2,water,300,80,10,800,2026-12-01,RJ,\n"
       b"center,R1,water,300,50,0,0,,,seed\n")


def _grid(extra=None):
    cells = {("center", "R2"): "sucrose_10pct", ("left", "R2"): "sucrose_10pct",
             ("center", "R1"): "water"}
    cells.update(extra or {})
    return ValveLiquids(cells)


class Clock:
    def __init__(self, t=1.8e9):
        self.t = t

    def __call__(self):
        return self.t


class ValveBookTest(unittest.TestCase):
    def test_a_valve_is_calibrated_only_for_its_own_declared_liquid(self):
        book = dl.ValveBook(_grid(), CAL)
        self.assertTrue(book.calibrated(2, 1))
        self.assertAlmostEqual(book.volume_ul(2, 1, 300), 60.0)
        # Left R2 holds sucrose but only water was measured there: unknown,
        # never estimated on the center curve (DC05c-MANUAL-LIQUID).
        self.assertFalse(book.calibrated(0, 1))
        self.assertIsNone(book.volume_ul(0, 1, 300))
        # A seed row is not a measurement; an empty valve is never calibrated.
        self.assertFalse(book.calibrated(2, 0))
        self.assertFalse(book.calibrated(1, 1))

    def test_left_water_is_measured_on_its_own_curve(self):
        book = dl.ValveBook(_grid({("left", "R2"): "water"}), CAL)
        self.assertTrue(book.calibrated(0, 1))
        self.assertAlmostEqual(book.volume_ul(0, 1, 300), 80.0)
        self.assertIn("left R2 80 uL", book.hint(300))
        self.assertIn("center R2 60 uL", book.hint(300))

    def test_r1_and_r3_are_never_calibrated(self):
        """Only R2 sizes or estimates water (ADR-0306); a measured R1 curve
        does not make R1 calibrated (owner, 2026-12-16)."""
        cal = CAL + b"center,R1,water,300,50,10,500,2026-12-01,RJ,\n"
        book = dl.ValveBook(_grid(), cal)
        self.assertFalse(book.calibrated(2, 0))
        self.assertIsNone(book.volume_ul(2, 0, 300))
        self.assertNotIn("R1", book.hint(300))

    def test_no_calibration_means_nothing_is_calibrated(self):
        book = dl.ValveBook(_grid(), None)
        self.assertFalse(any(book.calibrated(p, s) for p in range(3) for s in range(3)))
        self.assertEqual(book.hint(300), "")


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.ledger = dl.DeliveryLedger("s", dl.ValveBook(_grid(), CAL), clock=self.clock)

    def _sent(self, source="task", reason="prime", port=2, sol=1, ms=300, **kw):
        row = self.ledger.open(source=source, reason=reason, rule_id="r", port=port,
                               sol=sol, ms=ms, **kw)
        self.ledger.close(row, dl.SENT, self.clock.t)
        return row

    def test_an_echo_belongs_to_the_single_command_that_fits(self):
        acked = []
        row = self._sent(on_ack=acked.append)
        self.assertIs(self.ledger.echo(2, 1, 300, 5000, self.clock.t + 0.01), row)
        self.assertEqual((row.ack, row.fw_ms), (dl.ACKNOWLEDGED, 5000))
        self.assertEqual(acked, [row])
        self.assertEqual((row.liquid, round(row.ul)), ("sucrose_10pct", 60))

    def test_fw0098_a_topup_cannot_lend_its_echo_to_a_prime(self):
        """The prime's echo is lost; a later top-up's echo is the top-up's."""
        primes = []
        prime = self._sent(on_ack=primes.append)
        self.clock.t += 3.0
        topup = self._sent(reason="topup")
        self.assertIs(self.ledger.echo(2, 1, 300, 9000, self.clock.t + 0.01), topup)
        self.assertEqual(prime.ack, dl.NO_ECHO)
        self.assertEqual(primes, [])
        self.assertIsNone(prime.fw_ms)
        self.assertEqual(topup.event, prime.event)

    def test_a_manual_press_and_a_prime_together_are_ambiguous(self):
        primes = []
        prime = self._sent(on_ack=primes.append)
        press = self._sent(source="manual", reason="manual")
        self.assertIsNone(self.ledger.echo(2, 1, 300, 5000, self.clock.t + 0.01))
        self.ledger.finish()
        self.assertEqual((prime.ack, press.ack), (dl.AMBIGUOUS, dl.AMBIGUOUS))
        self.assertEqual(primes, [])

    def test_a_different_width_or_valve_tells_them_apart(self):
        prime = self._sent(ms=300)
        press = self._sent(source="manual", reason="manual", ms=200)
        self.assertIs(self.ledger.echo(2, 1, 200, 5000, self.clock.t), press)
        self.assertIs(self.ledger.echo(2, 1, 300, 5001, self.clock.t), prime)

    def test_late_or_early_echoes_are_not_credited(self):
        row = self._sent()
        self.assertIsNone(self.ledger.echo(2, 1, 300, 1, self.clock.t - 0.5))
        self.assertIsNone(self.ledger.echo(2, 1, 300, 2, self.clock.t + 1.5))
        self.assertEqual(row.ack, dl.NO_ECHO)
        self.assertEqual(self.ledger.unmatched_echoes, 2)

    def test_failed_commands_are_owed_no_echo_and_start_no_event(self):
        row = self.ledger.open(source="task", reason="prime", rule_id="r",
                               port=2, sol=1, ms=300)
        self.ledger.close(row, dl.FAILED)
        self.assertEqual((row.ack, row.event), ("", None))
        top = self._sent(reason="topup")
        self.assertIsNone(top.event)

    def test_a_free_rewards_topups_join_its_event(self):
        first = self._sent(reason="first_reward")
        tops = [self._sent(reason="first_reward_topup") for _ in range(2)]
        self.assertEqual({t.event for t in tops}, {first.event})

    def test_held_commands_start_no_event(self):
        held = self.ledger.held(source="task", reason="prime", rule_id="r", port=2,
                                sol=1, ms=300, outcome=dl.BACKSTOP)
        self.assertIsNone(held.event)
        self.assertIsNone(self._sent(reason="topup").event)

    def test_an_on_time_echo_read_late_is_still_credited(self):
        """A busy host handles the echo after the window, by the clock; its
        receipt time decides (docs/decisions/0307)."""
        row = self._sent()
        sent_at = self.clock.t
        self.clock.t += 1.6
        self.assertIs(self.ledger.echo(2, 1, 300, 5000, sent_at + 0.02), row)

    def test_the_window_starts_when_the_write_returns(self):
        row = self.ledger.open(source="task", reason="prime", rule_id="r",
                               port=2, sol=1, ms=300)
        self.clock.t += 1.5                       # a slow write
        self.ledger.close(row, dl.SENT)
        self.ledger.expire(self.clock.t + 0.5)
        self.assertEqual(row.ack, dl.PENDING)
        self.assertIs(self.ledger.echo(2, 1, 300, 5000, self.clock.t + 0.1), row)

    def test_the_saved_time_is_the_write_not_the_registration(self):
        """Review C-07: a command registered before a boundary but written
        after it (another writer held the socket) is saved at its write time;
        an echo read before the write is closed still finds it."""
        from tmaze.core.reward import reward_accounting
        row = self.ledger.open(source="task", reason="prime", rule_id="r",
                               port=2, sol=1, ms=300)
        registered = self.clock.t
        written = registered + 0.25
        self.assertIs(self.ledger.echo(2, 1, 300, 5000, written + 0.01), row)
        self.ledger.close(row, dl.SENT, written)
        saved = dl.parse_csv(self.ledger.render())[0]
        self.assertEqual(saved["host_iso"], dl.receipt_iso(written))
        acc = reward_accounting.account([saved])
        self.assertAlmostEqual(acc.earned_walls[0], written, places=2)

    def test_a_reward_written_after_the_window_is_outside_it(self):
        """2699.900 s registered, 2700.150 s written, 45 min benchmark: zero
        earned in the window (was earned=1, complete=True)."""
        from tmaze.core.reward import progression, reward_accounting
        t0 = self.clock.t
        self.clock.t = t0 + 2699.9
        row = self.ledger.open(source="task", reason="prime", rule_id="r",
                               port=2, sol=1, ms=300)
        self.ledger.close(row, dl.SENT, t0 + 2700.15)
        block = progression.earned_in_window(
            {"earned": 105, "minutes": 45},
            reward_accounting.account(dl.parse_csv(self.ledger.render())),
            t0, {"training_s": 2800.0, "limit_at_s": None, "pauses": []})
        self.assertEqual(block["earned"], 0)

    def test_a_reward_written_inside_the_window_still_counts(self):
        from tmaze.core.reward import progression, reward_accounting
        t0 = self.clock.t
        self.clock.t = t0 + 2699.5
        row = self.ledger.open(source="task", reason="prime", rule_id="r",
                               port=2, sol=1, ms=300)
        self.ledger.close(row, dl.SENT, t0 + 2699.8)
        block = progression.earned_in_window(
            {"earned": 105, "minutes": 45},
            reward_accounting.account(dl.parse_csv(self.ledger.render())),
            t0, {"training_s": 2800.0, "limit_at_s": None, "pauses": []})
        self.assertEqual(block["earned"], 1)

    def test_render_round_trip(self):
        self._sent()
        self.ledger.held(source="task", reason="prime", rule_id="r", port=2, sol=1,
                         ms=300, outcome=dl.BACKSTOP)
        rows = dl.parse_csv(self.ledger.render())
        self.assertEqual(list(rows[0]), list(dl.COLUMNS))
        self.assertEqual([r["outcome"] for r in rows], ["sent", "backstop"])
        self.assertEqual((rows[0]["ack"], rows[0]["calibrated"], rows[0]["ul"]),
                         ("pending", "1", "60.0"))


class DispatcherLedgerTest(unittest.TestCase):
    def setUp(self):
        self.ledger = dl.DeliveryLedger("s", dl.ValveBook(_grid(), CAL))
        self.result = True
        self.uncertain = False
        self.disp = rd.RewardDispatcher(lambda _c: self.result,
                                        send_uncertain=lambda: self.uncertain,
                                        clock=Clock())
        self.disp.set_ledger(self.ledger)

    def test_every_task_outcome_is_a_ledger_row(self):
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertTrue(rec.fired)
        self.assertEqual(rec.delivery, 1)
        self.result = False
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertEqual(rec.suppressed_reason, "send_failed")
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0,
                             may_send=lambda: False)
        self.assertEqual(rec.suppressed_reason, "stopped")
        self.assertEqual([r.outcome for r in self.ledger.rows()],
                         ["sent", "failed", "stopped"])

    def test_an_uncertain_write_is_spent_but_not_counted(self):
        self.result, self.uncertain = False, True
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertFalse(rec.fired)
        self.assertEqual(rec.suppressed_reason, rd.SEND_UNCERTAIN)
        self.assertEqual(self.ledger.rows()[0].outcome, dl.UNCERTAIN)
        self.assertEqual(self.ledger.rows()[0].ack, dl.PENDING)
        # The backstop advanced: an immediate second request is held back.
        self.result, self.uncertain = True, False
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=500)
        self.assertEqual(rec.suppressed_reason, "global_backstop")

    def test_manual_presses_are_not_rate_limited_and_are_recorded(self):
        sent = []

        def send(cmd, may_send=None):
            sent.append(cmd)
            return may_send() if may_send else True
        self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=500)
        outcome, row = self.disp.manual(2, 1, 300, send=send, may_send=lambda: True)
        self.assertEqual((outcome, row.source, row.delivery), (dl.SENT, "manual", 2))
        self.assertEqual(sent, ["R21,300"])
        outcome, row = self.disp.manual(0, 3, 100, send=send, may_send=lambda: False)
        self.assertEqual((outcome, row), (dl.STOPPED, None))
        self.assertEqual(self.ledger.rows()[-1].outcome, dl.STOPPED)

    def test_a_manual_uncertain_write(self):
        outcome, row = self.disp.manual(
            2, 1, 300, send=lambda c, may_send=None: False,
            may_send=lambda: True, uncertain=lambda: True)
        self.assertEqual((outcome, row.outcome), (dl.UNCERTAIN, dl.UNCERTAIN))

    def test_a_sent_reward_reports_the_ledger_volume(self):
        """ADR-0309: the task logs get the frozen ledger volume, not the
        dispatcher's own curve; an uncalibrated valve gives none."""
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertAlmostEqual(rec.volume_ul, 60.0)
        self.assertAlmostEqual(rec.volume_ul, self.ledger.rows()[0].ul)
        rec = self.disp.fire(0, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertTrue(rec.fired)
        self.assertEqual(rec.volume_ul, 0.0)

    def test_without_a_ledger_nothing_is_recorded(self):
        self.disp.set_ledger(None)
        rec = self.disp.fire(2, 300, reason="prime", rule_id="r", min_interval_ms=0)
        self.assertTrue(rec.fired)
        self.assertIsNone(rec.delivery)
        self.assertEqual(len(self.ledger.rows()), 0)


if __name__ == "__main__":
    unittest.main()
