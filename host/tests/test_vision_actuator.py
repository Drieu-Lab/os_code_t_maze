"""
test_vision_actuator.py - the shared actuation thread survives a failing item
and reports it (docs/decisions/0043, 0255).

No pipeline, no Tk: a minimal subclass drives the real ``_actuation_loop``.

Run from host/:  python -m unittest tests.test_vision_actuator
"""

from __future__ import annotations

import contextlib
import io
import queue
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tmaze.core import runtime_errors
from tmaze.io.vision_actuator import VisionActuator

WAIT_S = 3.0


class _Actuator(VisionActuator):
    def __init__(self):
        self._pipeline = None
        self._init_actuator(thread_name="test-actuation")
        self._session_id = "test"
        self._act_snapshot = SimpleNamespace(gate_open=True)
        self.done = []
        self.second = threading.Event()

    def _process_act_item(self, item, snapshot):
        if item == "bad":
            raise KeyError("missing zone")
        self.done.append(item)
        self.second.set()


class ActuationLoopTest(unittest.TestCase):
    def setUp(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)

    def test_frame_belongs_only_to_the_run_that_captured_it(self):
        act = _Actuator()
        with mock.patch("tmaze.io.vision_actuator.time") as clock:
            clock.monotonic.side_effect = [1.0, 3.0]
            self.assertFalse(act._may_send())
            act.recording_ready()
            first = act.command_permission()
            old = SimpleNamespace(mono_ts=1.5)
            act._on_fast_state(old)
            self.assertEqual(act._act_queue.get_nowait()[0], ("frame", old))
            act.withdraw_permission({"mono": 2.0})
            act._on_fast_state(old)
            self.assertTrue(act.finish_pending())
            act._gate_times = ()  # hold_for_start clears the previous recording
            act._closing = False
            act.recording_ready()
            self.assertIsNot(act.command_permission(), first)
            act._on_fast_state(old)
            fresh = SimpleNamespace(mono_ts=3.0)
            act._on_fast_state(fresh)
            self.assertEqual(act._act_queue.get_nowait()[0], ("frame", fresh))
            self.assertTrue(act._act_queue.empty())

    def test_stop_keeps_receipts_in_order_even_with_a_full_frame_queue(self):
        act = _Actuator()
        act._act_queue = queue.Queue(maxsize=1)
        act.recording_ready()
        act._enqueue_act(("cue_ack", 1))
        act.withdraw_permission({"mono": 1.0})
        act._enqueue_act(("frame", None))
        act._enqueue_act(("cmd", "restart"))
        act._enqueue_act(("reward_ack", 2))
        self.assertFalse(act._may_send())
        act._act_thread = threading.Thread(target=act._actuation_loop, daemon=True)
        act._act_thread.start()
        self.addCleanup(act._stop_actuation)
        self.assertTrue(act.finish_pending())
        act._enqueue_act(("reward_ack", 3))
        self.assertTrue(act.finish_pending())
        self.assertEqual(act.done, [("cue_ack", 1), ("reward_ack", 2)])
        self.assertEqual(act._act_drops, 0)

    def test_a_failing_item_is_counted_and_the_thread_keeps_going(self):
        act = _Actuator()
        act.recording_ready()
        worker = threading.Thread(target=act._actuation_loop, daemon=True)
        with contextlib.redirect_stderr(io.StringIO()):
            worker.start()
            act._enqueue_act("bad")
            act._enqueue_act("good")
            self.assertTrue(act.second.wait(WAIT_S), "thread stopped after the error")
            act._stop_actuation()
            worker.join(WAIT_S)
        self.assertEqual(act.done, ["good"])
        err = runtime_errors.get("vision_actuation")
        self.assertEqual(err.count, 1)
        self.assertIn("test-actuation: KeyError", err.last_text)


if __name__ == "__main__":
    unittest.main()
