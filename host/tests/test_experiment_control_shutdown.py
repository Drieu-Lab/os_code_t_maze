"""Rig shutdown order and the Free Roam lock (docs/decisions/0239). Headless;
no Tk window needed.

The bug: closing the GUI disconnected from the broker (and Quit rig killed it)
before the Phase 3 tab sent CUE_OFF, so a tone playing at quit stayed on."""

import unittest

from tmaze.ui.experiment_control import (
    ask_restart_fresh_cap, mode_switch_allowed, restart_phase3, shutdown_rig)


class _Client:
    """A broker link whose send() works only until stop()."""

    def __init__(self, events):
        self.events = events
        self.connected = True

    def send(self, cmd):
        self.events.append(("send", cmd, self.connected))
        return self.connected

    def stop(self):
        self.connected = False
        self.events.append(("client.stop",))


class _Phase3Like:
    """Closes the way Phase3ControlView does: silence the tone through the link."""

    def __init__(self, client):
        self.client = client
        self.sent_ok = None

    def close(self):
        self.sent_ok = self.client.send("CUE_OFF")


class _Recorder:
    def __init__(self, events, name, boom=False):
        self.events, self.name, self.boom = events, name, boom

    def close(self):
        self.events.append(("close", self.name))
        if self.boom:
            raise RuntimeError("closer failed")


class ShutdownOrderTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.client = _Client(self.events)

    def test_cue_off_reaches_the_wire_before_disconnect_and_kill(self):
        p3 = _Phase3Like(self.client)
        shutdown_rig([p3], self.client.stop,
                     kill_others=lambda: self.events.append(("taskkill",)))
        self.assertTrue(p3.sent_ok)
        self.assertEqual(self.events, [("send", "CUE_OFF", True),
                                       ("client.stop",), ("taskkill",)])

    def test_active_session_stops_before_any_module_closes(self):
        mods = [_Recorder(self.events, "camera"), _Recorder(self.events, "phase3")]
        shutdown_rig(mods, self.client.stop,
                     stop_active_session=lambda: self.events.append(("session",)),
                     kill_others=lambda: self.events.append(("taskkill",)))
        self.assertEqual(self.events, [("session",), ("close", "camera"),
                                       ("close", "phase3"), ("client.stop",),
                                       ("taskkill",)])

    def test_failed_or_incomplete_stop_leaves_everything_open_for_retry(self):
        def bad_session():
            raise RuntimeError("stop failed")
        for stop in (bad_session, lambda: False):
            self.assertIs(shutdown_rig(
                [_Recorder(self.events, "camera")], self.client.stop,
                stop_active_session=stop,
                kill_others=lambda: self.events.append(("taskkill",))), False)
            self.assertEqual(self.events, [])

    def test_a_failing_closer_after_stop_does_not_stop_the_rest(self):
        mods = [_Recorder(self.events, "a", boom=True), _Recorder(self.events, "b")]
        self.assertTrue(shutdown_rig(mods, self.client.stop, stop_active_session=lambda: True))
        self.assertEqual(self.events, [("close", "a"), ("close", "b"),
                                       ("client.stop",)])

    def test_window_close_kills_nothing(self):
        shutdown_rig([object()], self.client.stop)    # no close() -> skipped
        self.assertEqual(self.events, [("client.stop",)])


class ModeSwitchGuardTest(unittest.TestCase):
    def test_refused_while_a_session_records(self):
        self.assertFalse(mode_switch_allowed(lambda: True))

    def test_allowed_without_a_session(self):
        self.assertTrue(mode_switch_allowed(lambda: False))

    def test_unknown_session_state_does_not_lock_the_button(self):
        def broken():
            raise RuntimeError("no session panel")
        self.assertTrue(mode_switch_allowed(broken))


class RestartLimitQuestionTest(unittest.TestCase):
    """docs/decisions/0262: at a Restart during a recording the operator
    chooses what the session limit does."""

    CAP = {"enabled": True, "max_trials": 120, "max_minutes": 60.0}

    def _ask(self, answer):
        asked = []

        def ask(title, text):
            asked.append(text)
            return answer
        return ask, asked

    def test_yes_keeps_counting(self):
        ask, asked = self._ask(True)
        self.assertIs(ask_restart_fresh_cap(self.CAP, ask=ask), False)
        self.assertIn("120 normal trials or 60 minutes", asked[0])

    def test_no_starts_a_fresh_limit(self):
        ask, _ = self._ask(False)
        self.assertIs(ask_restart_fresh_cap(self.CAP, ask=ask), True)

    def test_cancel_does_not_restart(self):
        ask, _ = self._ask(None)
        self.assertIsNone(ask_restart_fresh_cap(self.CAP, ask=ask))


class _Phase3:
    """Records what the Restart button asked of the Phase 3 tab."""

    def __init__(self, asks):
        self.asks = asks
        self.restarts = []

    def restart_asks_about_cap(self):
        return self.asks

    def resolved_session_cap(self):
        return {"enabled": True, "max_trials": 120, "max_minutes": 60.0}

    def restart_session(self, fresh_cap=False):
        self.restarts.append(fresh_cap)


class RestartButtonTest(unittest.TestCase):
    def _press(self, p3, confirm=True, cap_answer=None):
        asked = []

        def ask_cap(cap):
            asked.append(cap)
            return cap_answer
        done = restart_phase3(p3, confirm=lambda: confirm, ask_cap=ask_cap)
        return done, asked

    def test_no_phase3_tab_does_nothing(self):
        self.assertFalse(restart_phase3(None, confirm=lambda: True))

    def test_declining_the_first_question_does_not_restart(self):
        p3 = _Phase3(asks=True)
        done, asked = self._press(p3, confirm=False)
        self.assertFalse(done)
        self.assertEqual((p3.restarts, asked), ([], []))

    def test_cancel_at_the_limit_question_does_not_restart(self):
        p3 = _Phase3(asks=True)
        done, _ = self._press(p3, cap_answer=None)
        self.assertFalse(done)
        self.assertEqual(p3.restarts, [])

    def test_the_limit_answer_is_passed_on(self):
        for fresh in (True, False):
            p3 = _Phase3(asks=True)
            done, asked = self._press(p3, cap_answer=fresh)
            self.assertTrue(done)
            self.assertEqual(len(asked), 1)
            self.assertEqual(p3.restarts, [fresh])

    def test_no_limit_question_when_not_needed_keeps_counting(self):
        p3 = _Phase3(asks=False)
        done, asked = self._press(p3, cap_answer=True)
        self.assertTrue(done)
        self.assertEqual(asked, [])
        self.assertEqual(p3.restarts, [False])


if __name__ == "__main__":
    unittest.main()
