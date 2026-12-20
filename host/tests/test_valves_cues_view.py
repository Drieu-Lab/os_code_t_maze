"""Setup -> Valves & cues (docs/decisions/0333): one flush of center R2 at its
own width, refused from Start to Stop. A real session is exercised in
test_session_day (test_flush_line_only_outside_a_session_and_reward_width_resets)."""

import tkinter as tk
import unittest

from tmaze.ui.valves_cues_view import FLUSH_DEFAULT_MS, ValvesCuesView


class _Session:
    def __init__(self):
        self.active = self.stopping = False

    def is_active(self):
        return self.active

    def is_stopping(self):
        return self.stopping


class ValvesCuesViewTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.session = _Session()
        self.presses = []
        self.answer = ""
        self.cues = []
        self.opened = []

        def press(port, sol, ms):
            self.presses.append((port, sol, ms))
            return self.answer

        self.view = ValvesCuesView(
            self.root, press=press, build_cues=self.cues.append,
            session=lambda: self.session, open_diagnostics=lambda: self.opened.append(1))
        self.addCleanup(self.view.close)

    def test_one_press_is_one_activation_of_center_r2(self):
        self.assertTrue(self.view.flush())
        self.assertEqual(self.presses, [(2, 1, FLUSH_DEFAULT_MS)])
        self.assertIn("R21 commanded for 5000 ms", self.view._status_var.get())
        self.assertIn("Check that liquid flowed", self.view._status_var.get())
        self.assertEqual(len(self.cues), 1)       # the speaker test is built once

    def test_width_is_clamped_to_1_to_5000(self):
        for typed, ms in (("9000", 5000), ("0", 1), ("abc", FLUSH_DEFAULT_MS), ("1200", 1200)):
            self.view._width_var.set(typed)
            self.view.flush()
            self.assertEqual(self.presses[-1], (2, 1, ms))
            self.assertEqual(self.view._width_var.get(), str(ms))

    def test_refused_while_recording_or_stopping(self):
        for attr in ("active", "stopping"):
            setattr(self.session, attr, True)
            self.assertFalse(self.view.flush())
            self.assertTrue(self.view._flush_btn.instate(["disabled"]))
            setattr(self.session, attr, False)
        self.assertEqual(self.presses, [])
        self.view._refresh()
        self.assertFalse(self.view._flush_btn.instate(["disabled"]))

    def test_an_unreadable_session_locks(self):
        def broken():
            raise RuntimeError("gone")
        self.session.is_active = broken
        self.assertFalse(self.view.flush())
        self.assertEqual(self.presses, [])

    def test_press_path_answers(self):
        self.answer = "R21 sent - uncalibrated valve: liquid and volume unknown"
        self.assertTrue(self.view.flush())
        self.assertIn("commanded", self.view._status_var.get())
        self.answer = "R21 NOT SENT (broker link down) - no pulse, no water counted"
        self.assertFalse(self.view.flush())
        self.assertEqual(self.view._status_var.get(), self.answer)

    def test_full_controls_button(self):
        [button] = [w for w in self.view.frame.winfo_children()
                    if "text" in w.keys() and "Full Solenoid" in str(w.cget("text"))]
        button.invoke()
        self.assertEqual(self.opened, [1])


class LazyClientTest(unittest.TestCase):
    def test_looks_the_client_up_at_each_call(self):
        from unittest import mock
        from tmaze.ui.experiment_control import LazyClient
        holder = {"client": None}
        lazy = LazyClient(lambda: holder["client"])
        holder["client"] = first = mock.Mock()
        lazy.send("R21,5000", may_send=None)
        first.send.assert_called_once_with("R21,5000", may_send=None)
        holder["client"] = second = mock.Mock()
        second.last_send_uncertain.return_value = True
        self.assertTrue(lazy.last_send_uncertain())


if __name__ == "__main__":
    unittest.main()
