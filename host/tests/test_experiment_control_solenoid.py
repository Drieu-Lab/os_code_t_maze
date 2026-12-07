"""Manual solenoid fires: operator water is attributed only when the command
actually left the PC (docs/decisions/0238). Headless; no Tk window needed."""

import unittest
import unittest.mock

from tmaze.ui.experiment_control import fire_solenoid

REWARD_SOL = 1


class FireSolenoidTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.attributed = []

    def _fire(self, port, sol, ms, result=True):
        def send(cmd):
            self.sent.append(cmd)
            return result
        return fire_solenoid(send, port, sol, ms, reward_sol=REWARD_SOL,
                             on_reward_fire=lambda p, m: self.attributed.append((p, m)))

    def test_sent_reward_fire_is_attributed_with_its_port(self):
        self.assertTrue(self._fire(0, REWARD_SOL, 300))
        self.assertEqual(self.sent, ["R01,300"])
        self.assertEqual(self.attributed, [(0, 300)])

    def test_failed_send_is_not_attributed(self):
        self.assertFalse(self._fire(2, REWARD_SOL, 300, result=False))
        self.assertEqual(self.sent, ["R21,300"])
        self.assertEqual(self.attributed, [])

    def test_send_that_raises_is_a_failed_send(self):
        def boom(_cmd):
            raise OSError("socket closed")
        self.assertFalse(fire_solenoid(
            boom, 2, REWARD_SOL, 300, reward_sol=REWARD_SOL,
            on_reward_fire=lambda p, m: self.attributed.append((p, m))))
        self.assertEqual(self.attributed, [])

    def test_none_result_counts_as_sent(self):
        """Older send doubles return None; only an explicit False is a failure."""
        self.assertTrue(self._fire(2, REWARD_SOL, 300, result=None))
        self.assertEqual(self.attributed, [(2, 300)])

    def test_non_reward_solenoid_is_not_operator_water(self):
        self.assertTrue(self._fire(2, 0, 300))
        self.assertEqual(self.sent, ["R20,300"])
        self.assertEqual(self.attributed, [])

    def test_every_sent_fire_is_reported_for_the_pulse_file(self):
        """ADR-0257: any valve, drain/rinse included; a failed send is not."""
        fired = []

        def fire(sol, result=True):
            return fire_solenoid(lambda _c: result, 2, sol, 150,
                                 reward_sol=REWARD_SOL,
                                 on_fire=lambda *a: fired.append(a))
        fire(REWARD_SOL)
        fire(3)
        fire(4)
        fire(REWARD_SOL, result=False)
        self.assertEqual(fired, [(2, 1, 150, True), (2, 3, 150, False),
                                 (2, 4, 150, False)])

    def test_a_failing_hook_reaches_the_error_badge(self):
        """A press that can't be recorded is reported, not dropped silently."""
        import io
        from tmaze.core import runtime_errors

        def boom(*_a):
            raise RuntimeError("disk gone")
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            self.assertTrue(fire_solenoid(lambda _c: True, 2, REWARD_SOL, 150,
                                          reward_sol=REWARD_SOL,
                                          on_reward_fire=boom, on_fire=boom))
        err = runtime_errors.get("manual_pulse")
        self.assertEqual(err.count, 2)
        self.assertIn("disk gone", err.last_text)


class ManualPulseDefaultTest(unittest.TestCase):
    def test_default_click_is_one_cohort1_reward(self):
        """The panel opens at Cohort 1's reward: about 70 uL of 10% sucrose at the
        center port. Like TestCohort1Parity this reads the committed calibration,
        so it fails by design after a recalibration - re-pick the constant then."""
        from tmaze.core.reward.reward_volume import reward_volume_ul
        from tmaze.ui.experiment_control import MANUAL_PULSE_MS
        self.assertAlmostEqual(
            reward_volume_ul(MANUAL_PULSE_MS, port=2, liquid="10% sucrose"),
            70.0, delta=1.0)


class RewardTallyTest(unittest.TestCase):
    """The Rig-view tally converts each REWARD echo on its own port's curve for
    the liquid currently in the line. Needs a Tk root for its StringVars."""

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_each_pulse_uses_its_port_and_the_active_liquid(self):
        from tmaze.core.reward import reward_volume as rv
        from tmaze.ui.experiment_control import RewardTally
        liquid = {"now": "10% sucrose"}
        tally = RewardTally(liquid_getter=lambda: liquid["now"])
        tally.add(300, manual=False, port="2")
        liquid["now"] = "water"
        tally.add(300, manual=True, port="0")
        expected = (rv.reward_volume_ul(300, port=2, liquid="10% sucrose")
                    + rv.reward_volume_ul(300, port=0, liquid="water"))
        self.assertAlmostEqual(tally._totals["ul"], expected)
        self.assertEqual(tally._totals["auto_pulses"], 1)
        self.assertEqual(tally._totals["man_pulses"], 1)


if __name__ == "__main__":
    unittest.main()
