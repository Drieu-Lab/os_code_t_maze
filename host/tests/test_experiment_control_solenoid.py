"""Manual solenoid presses (docs/decisions/0238, 0307). Headless; no Tk window
needed except for the tally."""

import unittest
import unittest.mock

from tmaze.ui.experiment_control import press_solenoid


class PressSolenoidTest(unittest.TestCase):
    def test_without_a_session_panel_it_is_a_plain_send(self):
        client = unittest.mock.Mock()
        client.send.return_value = True
        self.assertEqual(press_solenoid(client, None, 0, 1, 300), "")
        client.send.assert_called_once_with("R01,300")
        client.send.return_value = False
        self.assertIn("NOT SENT", press_solenoid(client, None, 2, 1, 300))

    def test_a_send_that_raises_is_not_sent(self):
        client = unittest.mock.Mock()
        client.send.side_effect = OSError("socket closed")
        self.assertIn("NOT SENT", press_solenoid(client, None, 2, 1, 300))

    def test_with_a_session_panel_the_press_goes_through_it(self):
        client = unittest.mock.Mock()
        session = unittest.mock.Mock()
        session.operator_press.return_value = "status"
        self.assertEqual(press_solenoid(client, session, 2, 3, 150), "status")
        session.operator_press.assert_called_once_with(
            2, 3, 150, send=client.send, uncertain=client.last_send_uncertain)
        client.send.assert_not_called()

    def test_a_failing_session_reaches_the_error_badge(self):
        """A press that can't be recorded is reported, not dropped silently."""
        import io
        from tmaze.core import runtime_errors
        session = unittest.mock.Mock()
        session.operator_press.side_effect = RuntimeError("disk gone")
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        with unittest.mock.patch("sys.stderr", io.StringIO()):
            text = press_solenoid(unittest.mock.Mock(), session, 2, 1, 150)
        self.assertIn("not recorded", text)
        self.assertIn("disk gone", runtime_errors.get("manual_pulse").last_text)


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
    """Diagnostic pulses and the session's water have different sources."""

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_echo_and_diagnostic_reset_cannot_change_water(self):
        from tmaze.core.reward.reward_accounting import RewardAccount
        from tmaze.ui.experiment_control import RewardTally
        tally = RewardTally()
        tally.add()
        self.assertEqual(tally.pulses.get(), 1)
        self.assertEqual(tally.total_var.get(), "Unavailable")
        session = unittest.mock.Mock()
        account = RewardAccount()
        account.task.supported = 1
        account.task.supported_ul = 70
        session.reward_readout.return_value = account, ""
        tally.refresh(session)
        tally.reset()
        self.assertEqual(tally.pulses.get(), 0)
        self.assertEqual(tally.total_var.get(), "0.07 mL")
        self.assertIn("Automatic 0.07 mL", tally.detail_var.get())
        tally.refresh(None)
        self.assertEqual(tally.total_var.get(), "Unavailable")


if __name__ == "__main__":
    unittest.main()
