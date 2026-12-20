"""Headless tests for reward events and delivered volume from the delivery
ledger (docs/decisions/0308; design §§6-7).

Run from host/:  python -m unittest tests.test_reward_accounting
"""

import unittest

from tmaze.core.reward import deliveries as dl
from tmaze.core.reward import reward_accounting as ra
from tmaze.core.reward.valve_liquids import ValveLiquids
from tmaze.core.session.rig_readouts import water_lines

CAL = (b"# schema_version=2\n"
       b"port,valve,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
       b"center,R2,sucrose_10pct,100,10,10,100,2026-12-01,RJ,\n"
       b"center,R2,sucrose_10pct,200,40,10,400,2026-12-01,RJ,\n"
       b"center,R2,sucrose_10pct,300,70,10,700,2026-12-01,RJ,\n"
       b"left,R2,water,100,20,10,200,2026-12-01,RJ,\n"
       b"left,R2,water,300,80,10,800,2026-12-01,RJ,\n")

CENTER, LEFT, RIGHT = 2, 0, 1
R1, R2, DRAIN = 0, 1, 3


class Clock:
    def __init__(self, t=1.8e9):
        self.t = t

    def __call__(self):
        return self.t


class LedgerCase(unittest.TestCase):
    """Rows built through the real ledger, as a session writes them."""

    def setUp(self):
        grid = ValveLiquids({("center", "R2"): "sucrose_10pct",
                             ("left", "R2"): "water",
                             ("center", "R1"): "water"})
        self.clock = Clock()
        self.ledger = dl.DeliveryLedger("s", dl.ValveBook(grid, CAL), clock=self.clock)

    def send(self, reason="prime", *, source=dl.SOURCE_TASK, port=CENTER, sol=R2,
             ms=300, outcome=dl.SENT, echo=True):
        self.clock.t += 5.0
        row = self.ledger.open(source=source, reason=reason, rule_id="r",
                               port=port, sol=sol, ms=ms)
        self.ledger.close(row, outcome, self.clock.t)
        if echo and outcome in (dl.SENT, dl.UNCERTAIN):
            self.ledger.echo(port, sol, ms, int(self.clock.t * 1000), self.clock.t + 0.01)
        return row

    def hold(self, reason="prime", outcome=dl.BACKSTOP):
        self.ledger.held(source=dl.SOURCE_TASK, reason=reason, rule_id="r",
                         port=CENTER, sol=R2, ms=300, outcome=outcome)

    def account(self):
        self.ledger.finish()
        return ra.account(self.ledger.rows())


class LiveWaterTest(LedgerCase):
    def test_snapshot_does_not_wait_for_a_writer_or_follow_later_changes(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as workers:
            with self.ledger._lock:
                self.assertIsNone(workers.submit(self.ledger.try_snapshot).result(timeout=1))
        row = self.ledger.open(source=dl.SOURCE_TASK, reason="prime", rule_id="r",
                               port=CENTER, sol=R2, ms=300)
        before = self.ledger.try_snapshot()
        self.ledger.close(row, dl.SENT)
        self.assertIn("Automatic: 1 pending", water_lines(ra.account(before))[1])
        # No echo: a sent command still contributes its frozen estimate.
        self.assertEqual(water_lines(ra.account(self.ledger.try_snapshot()))[0], "0.07 mL")

    def test_uncertainty_and_unmeasured_volume_are_not_estimates(self):
        self.assertEqual(water_lines(None)[0], "Unavailable")
        self.send("manual", source=dl.SOURCE_MANUAL, sol=R1)
        self.send("prime", outcome=dl.UNCERTAIN)
        total, detail = water_lines(ra.account(self.ledger.try_snapshot()))
        self.assertEqual(total, "unknown")
        self.assertNotIn("mL", detail)
        self.assertIn("Automatic: 1 uncertain", detail)
        self.assertIn("Manual: 1 unknown volume", detail)
        self.send("prime")
        self.send("manual", source=dl.SOURCE_MANUAL, port=LEFT)
        self.send("prime", outcome=dl.FAILED)
        total, detail = water_lines(ra.account(self.ledger.try_snapshot()))
        self.assertEqual(total, "0.15 mL known")
        self.assertIn("Automatic 0.07 mL known", detail)
        self.assertIn("Manual 0.08 mL known", detail)

    def test_small_manual_press_does_not_display_as_zero(self):
        row = self.send("manual", source=dl.SOURCE_MANUAL, ms=80)
        self.assertAlmostEqual(row.ul, 4.0)  # synthetic center curve above
        total, detail = water_lines(self.account())
        self.assertEqual(total, "<0.01 mL")
        self.assertIn("Manual <0.01 mL", detail)


class EventsTest(LedgerCase):
    def test_free_reward_two_topups_and_a_manual_press_is_one_event_280_ul(self):
        """Design §7: one event, four deliveries, 280 uL at 70 uL each."""
        self.send("first_reward")
        self.send("first_reward_topup")
        self.send("first_reward_topup")
        self.send("manual", source=dl.SOURCE_MANUAL)
        acc = self.account()
        self.assertEqual((acc.free, acc.earned, acc.reward_events), (1, 0, 1))
        self.assertEqual(acc.combined.deliveries, 4)
        self.assertAlmostEqual(acc.combined.supported_ul, 280.0)
        self.assertAlmostEqual(acc.task.supported_ul, 210.0)
        self.assertAlmostEqual(acc.manual.supported_ul, 70.0)

    def test_earned_reward_with_two_topups_is_one_event(self):
        self.send("prime")
        self.send("topup")
        self.send("topup")
        acc = self.account()
        self.assertEqual((acc.earned, acc.free, acc.reward_events), (1, 0, 1))
        self.assertEqual(acc.task.deliveries, 3)

    def test_104_earned_and_one_free_are_105_events_but_104_earned(self):
        self.send("first_reward")
        for _ in range(104):
            self.send("prime")
        acc = self.account()
        self.assertEqual(acc.reward_events, 105)
        self.assertEqual(acc.earned, 104)

    def test_phase3_prime_is_earned_and_its_topups_are_not_events(self):
        self.send("phase3_prime")
        self.send("phase3_topup")
        acc = self.account()
        self.assertEqual((acc.earned, acc.reward_events), (1, 1))
        self.assertEqual(acc.task.deliveries, 2)

    def test_manual_presses_are_never_events(self):
        for _ in range(3):
            self.send("manual", source=dl.SOURCE_MANUAL)
        acc = self.account()
        self.assertEqual(acc.reward_events, 0)
        self.assertEqual(acc.manual.deliveries, 3)

    def test_only_a_sent_grant_is_an_event(self):
        """Owner, 2026-12-16: failed, uncertain, backstop and stopped grants
        are not events, for the limit or the earned count."""
        self.send("prime", outcome=dl.FAILED)
        self.send("prime", outcome=dl.UNCERTAIN)
        self.send("first_reward", outcome=dl.STOPPED)
        self.hold("prime", dl.BACKSTOP)
        self.hold("first_reward", dl.STOPPED)
        acc = self.account()
        self.assertEqual((acc.earned, acc.free, acc.reward_events), (0, 0, 0))

    def test_unknown_task_reason_is_flagged_not_counted(self):
        self.send("bonus")
        self.send("bonus")
        acc = self.account()
        self.assertEqual(acc.reward_events, 0)
        self.assertEqual(acc.unknown_reasons, ["bonus"])
        self.assertEqual(acc.task.deliveries, 2)


class DeliveriesTest(LedgerCase):
    def test_failed_stopped_and_backstop_add_no_volume(self):
        self.send("prime")
        self.send("prime", outcome=dl.FAILED)
        self.send("manual", source=dl.SOURCE_MANUAL, outcome=dl.STOPPED)
        self.hold("prime", dl.BACKSTOP)
        acc = self.account()
        self.assertAlmostEqual(acc.combined.supported_ul, 70.0)
        self.assertEqual(acc.combined.deliveries, 1)
        self.assertEqual(acc.task.not_delivered, 2)
        self.assertEqual(acc.manual.not_delivered, 1)

    def test_uncertain_write_is_kept_apart_from_water_and_failures(self):
        self.send("prime", outcome=dl.UNCERTAIN, echo=False)
        acc = self.account()
        self.assertEqual(acc.task.uncertain, 1)
        self.assertAlmostEqual(acc.task.uncertain_ul, 70.0)
        self.assertEqual((acc.task.supported, acc.task.deliveries, acc.task.not_delivered),
                         (0, 0, 0))
        self.assertAlmostEqual(acc.task.supported_ul, 0.0)

    def test_missing_or_ambiguous_echo_is_still_supported_and_tallied(self):
        self.send("prime", echo=False)
        self.clock.t += 5.0
        pair = [self.ledger.open(source=dl.SOURCE_MANUAL, reason="manual", rule_id="",
                                 port=CENTER, sol=R2, ms=300) for _ in range(2)]
        for row in pair:
            self.ledger.close(row, dl.SENT, self.clock.t)
        self.ledger.echo(CENTER, R2, 300, 1, self.clock.t + 0.01)
        acc = self.account()
        self.assertEqual(acc.task.acks, {dl.NO_ECHO: 1})
        self.assertEqual(acc.manual.acks, {dl.AMBIGUOUS: 2})
        self.assertAlmostEqual(acc.combined.supported_ul, 210.0)

    def test_uncalibrated_valves_are_deliveries_of_unknown_volume(self):
        self.send("manual", source=dl.SOURCE_MANUAL, port=CENTER, sol=R1)
        self.send("manual", source=dl.SOURCE_MANUAL, port=RIGHT, sol=R2)
        acc = self.account()
        self.assertEqual(acc.manual.unknown_volume, 2)
        self.assertEqual(acc.manual.deliveries, 2)
        self.assertAlmostEqual(acc.manual.supported_ul, 0.0)

    def test_each_port_uses_its_own_frozen_calibration(self):
        self.send("prime", port=CENTER)
        self.send("manual", source=dl.SOURCE_MANUAL, port=LEFT)
        acc = self.account()
        self.assertEqual(acc.task.supported_ul_by_liquid, {("center", "sucrose_10pct"): 70.0})
        self.assertEqual(acc.manual.supported_ul_by_liquid, {("left", "water"): 80.0})
        self.assertEqual(acc.combined.supported_ul_by_liquid,
                         {("center", "sucrose_10pct"): 70.0, ("left", "water"): 80.0})

    def test_widths_changed_by_a_session_edit_are_summed_per_command(self):
        self.send("prime", ms=300)
        self.send("prime", ms=200)
        acc = self.account()
        self.assertAlmostEqual(acc.task.supported_ul, 110.0)

    def test_drain_and_rinse_are_never_water(self):
        self.send("manual", source=dl.SOURCE_MANUAL, sol=DRAIN, ms=2000)
        acc = self.account()
        self.assertEqual(acc.drain_rinse, 1)
        self.assertEqual(acc.manual.deliveries, 0)

    def test_a_write_still_in_progress_is_not_counted_yet(self):
        self.ledger.open(source=dl.SOURCE_TASK, reason="prime", rule_id="r",
                         port=CENTER, sol=R2, ms=300)
        acc = ra.account(self.ledger.rows())
        self.assertEqual((acc.task.in_progress, acc.task.deliveries, acc.earned), (1, 0, 0))


class EvidenceTest(LedgerCase):
    def test_saved_file_gives_the_same_account_as_the_live_rows(self):
        self.send("first_reward")
        self.send("first_reward_topup", echo=False)
        self.send("prime", outcome=dl.UNCERTAIN)
        self.send("prime", outcome=dl.FAILED)
        self.send("manual", source=dl.SOURCE_MANUAL, port=LEFT)
        self.send("manual", source=dl.SOURCE_MANUAL, sol=R1)
        self.send("manual", source=dl.SOURCE_MANUAL, sol=DRAIN)
        live = self.account()
        saved = ra.account(dl.parse_csv(self.ledger.render()))
        self.assertEqual(saved, live)

    def test_no_ledger_is_unavailable_not_zero(self):
        self.assertIsNone(ra.account(None))
        empty = ra.account([])
        self.assertEqual((empty.reward_events, empty.combined.deliveries), (0, 0))

    def test_unreadable_rows_add_nothing(self):
        rows = [{"source": "task", "reason": "prime", "port": "x", "sol": "1",
                 "outcome": "sent", "calibrated": "1", "ul": "70.0"},
                {"source": "task", "reason": "prime", "port": "2", "sol": "1",
                 "outcome": "maybe", "calibrated": "1", "ul": "70.0"},
                {"source": "robot", "reason": "prime", "port": "2", "sol": "1",
                 "outcome": "sent", "calibrated": "1", "ul": "70.0"}]
        acc = ra.account(rows)
        self.assertEqual(acc.unreadable, 3)
        self.assertEqual((acc.earned, acc.combined.deliveries), (0, 0))

    def test_an_uncalibrated_row_with_a_volume_cell_is_not_water(self):
        rows = [{"source": "manual", "reason": "manual", "port": "2", "sol": "1",
                 "outcome": "sent", "calibrated": "0", "ul": "70.0"}]
        acc = ra.account(rows)
        self.assertEqual((acc.manual.unknown_volume, acc.manual.supported_ul), (1, 0.0))


if __name__ == "__main__":
    unittest.main()
