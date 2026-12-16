"""
test_rig_io.py - the RigClient reader -> Tk fan-out seam.

Covers the receipt-stamp callback (docs/decisions/0175, S3): a stamped consumer
receives ``(recv_wall, recv_mono, line)`` in order, the stamped callback takes
precedence over the plain one, and the plain ``on_line`` path still works for the
other clients (rig_logger, lick_tuner, ...) that never register a stamp.

These use a fake Tk root and no broker. The send timeout test uses a local
socket pair. The batching seam (docs/decisions/0176, R3)
is covered too: many lines in one burst schedule ONE drain, replayed in order.

Run from host/:  python -m unittest tests.test_rig_io
"""

from __future__ import annotations

import socket
import threading
import unittest
from unittest import mock

from tmaze.io.rig_io import RigClient


class _SyncRoot:
    """Fake Tk root whose ``after`` runs the callback immediately (records count)."""

    def __init__(self):
        self.after_calls = 0

    def after(self, _delay, func, *args):
        self.after_calls += 1
        func(*args)
        return "after-id"


class _RecordRoot:
    """Fake Tk root that only RECORDS scheduled callbacks (does not run them),
    so a test can count how many ``after`` hops a burst produced and then run
    them by hand."""

    def __init__(self):
        self.scheduled = []  # list of (func, args)

    def after(self, _delay, func, *args):
        self.scheduled.append((func, args))
        return "after-id"

    def run_pending(self):
        """Run every currently-scheduled callback once (a later drain may
        schedule more, which stay queued for the next call)."""
        pending, self.scheduled = self.scheduled, []
        for func, args in pending:
            func(*args)


class TestStopAtSocket(unittest.TestCase):
    def test_missing_session_or_replaced_permission_never_authorizes_a_write(self):
        from tmaze.core.reward.reward_dispatcher import RewardCancelled
        from tmaze.ui.experiment_control import send_task_command
        client = RigClient(_SyncRoot())
        client._sock = mock.Mock()
        for refs in ({}, {"session": object()}, {"session": mock.Mock(command_permission=lambda: None)},
                     {"session": mock.Mock(command_permission=object)}):
            self.assertFalse(send_task_command(client, refs, "CUE_ON,CHOICE,6000"))
            with self.assertRaises(RewardCancelled):
                send_task_command(client, refs, "R21,300")
        client._sock.sendall.assert_not_called()
        for cmd in ("CUE_OFF", "CUE,BEAM", "VERSION"):
            self.assertTrue(send_task_command(client, {}, cmd))

    def test_stop_overtakes_reward_and_cue_waiting_for_the_socket(self):
        from tmaze.core.reward.reward_dispatcher import RewardDispatcher
        from tmaze.ui.experiment_control import send_task_command

        client = RigClient(_SyncRoot())
        client._sock = mock.Mock()
        stopping = threading.Event()
        token = object()
        session = mock.Mock(command_permission=lambda: None if stopping.is_set() else token)
        waiting = threading.Event()
        lock = threading.Lock()

        def acquire(timeout):
            waiting.set()
            return lock.acquire(timeout=timeout)

        client._sock_lock = mock.Mock(acquire=acquire, release=lock.release)

        def send(cmd):
            return send_task_command(client, {"session": session}, cmd)

        disp = RewardDispatcher(send)
        results = []
        for request in (lambda: disp.fire(2, 300, reason="prime", rule_id="well",
                                          may_send=lambda: not stopping.is_set()),
                        lambda: send("CUE_ON,CHOICE,6000")):
            waiting.clear()
            stopping.clear()
            with lock:
                thread = threading.Thread(target=lambda: results.append(request()))
                thread.start()
                self.assertTrue(waiting.wait(2))
                stopping.set()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        reward, cue = results
        self.assertFalse(reward.fired)
        self.assertEqual(reward.suppressed_reason, "stopped")
        self.assertFalse(cue)
        client._sock.sendall.assert_not_called()
        self.assertTrue(send("CUE_OFF"))
        client._sock.sendall.assert_called_once_with(b"CUE_OFF\n")

    def test_busy_socket_cannot_hold_silence_or_retry_forever(self):
        client = RigClient(_SyncRoot())
        client.IO_TIMEOUT_S = 0.05
        # Even the fallback silence has to return while a worker holds the lock.
        with client._sock_lock:
            self.assertFalse(client.send("CUE_OFF"))
        # A real full send buffer must time out too, not just a busy lock.
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        left.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        right.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        with mock.patch("socket.create_connection", return_value=left):
            client._connect_once()
        self.assertAlmostEqual(left.gettimeout(), client.IO_TIMEOUT_S)
        # Windows loopback may buffer several megabytes on the receiving end.
        chunk = "X" * (256 * 1024)
        self.assertTrue(any(not client.send(chunk) for _ in range(128)))


class TestStampedDispatch(unittest.TestCase):
    def test_plain_client_keeps_partial_line_across_quiet_read_not_reconnect(self):
        client = RigClient(_SyncRoot())
        client.RECONNECT_DELAY_S = 0
        first, second = mock.Mock(), mock.Mock()
        first.recv.side_effect = [b"L,0", socket.timeout(), b",1\npartial", b""]
        second.recv.side_effect = [b"S,1,0\n"]
        got = []

        def receive(line):
            got.append(line)
            if len(got) == 2:
                client.stop()

        client.on_line(receive)
        with mock.patch("socket.create_connection", side_effect=[first, second]):
            client._connect_once()
            client._reader_loop()
        self.assertEqual(got, ["L,0,1", "S,1,0"])

    def test_stamped_callback_receives_stamps_and_line(self):
        c = RigClient(_SyncRoot())
        got = []
        c.on_line_stamped(lambda w, m, ln: got.append((w, m, ln)))
        with mock.patch("tmaze.io.rig_io.time") as clock:
            clock.time.return_value = 111.5
            clock.monotonic.return_value = 222.5
            c._dispatch_chunk(b"S,0,1\n")
        self.assertEqual(got, [(111.5, 222.5, "S,0,1")])

    def test_stamped_takes_precedence_over_plain(self):
        c = RigClient(_SyncRoot())
        plain, stamped = [], []
        c.on_line(plain.append)
        c.on_line_stamped(lambda w, m, ln: stamped.append(ln))
        c._dispatch_chunk(b"L,0,1\n")
        self.assertEqual(stamped, ["L,0,1"])
        self.assertEqual(plain, [])

    def test_plain_callback_still_works_without_a_stamp(self):
        c = RigClient(_SyncRoot())
        plain = []
        c.on_line(plain.append)
        c._dispatch_chunk(b"R,0,1\n")
        self.assertEqual(plain, ["R,0,1"])


class TestBurstBatching(unittest.TestCase):
    def test_stop_drains_only_through_the_receipt_cutoff_once(self):
        root = _RecordRoot()
        c = RigClient(root)
        got = []
        c.on_line_stamped(lambda w, m, ln: got.append((m, ln)))
        with mock.patch("tmaze.io.rig_io.time") as clock:
            clock.monotonic.side_effect = [1, 2, 3]
            buf = c._dispatch_chunk(b"before\r\nat ")
            buf = c._dispatch_chunk(buf + b"stop\nsame chunk\naf")
            self.assertEqual(c._dispatch_chunk(buf + b"ter\n"), b"")
        c.drain_through(2)
        first = [(1, "before"), (2, "at stop"), (2, "same chunk")]
        self.assertEqual(got, first)
        root.run_pending()
        self.assertEqual(got, first + [(3, "after")])

    def test_one_bad_callback_does_not_strand_the_rest_at_stop(self):
        c = RigClient(_RecordRoot())
        got = []

        def collect(line):
            if line == "bad":
                raise ValueError(line)
            got.append(line)

        c.on_line(collect)
        c._dispatch_chunk(b"bad\ngood\n")
        with self.assertRaisesRegex(ValueError, "bad"):
            c.drain_through(float("inf"))
        self.assertEqual(got, ["good"])

    def test_a_burst_schedules_exactly_one_drain(self):
        root = _RecordRoot()
        c = RigClient(root)
        got = []
        c.on_line_stamped(lambda w, m, ln: got.append(ln))
        c._dispatch_chunk(b"".join(f"L,{i},1\n".encode() for i in range(5)))
        self.assertEqual(len(root.scheduled), 1, "one drain per burst, not per line")
        self.assertEqual(got, [], "nothing delivered until the drain runs")

        root.run_pending()                         # the Tk drain fires
        self.assertEqual(got, [f"L,{i},1" for i in range(5)], "order preserved")

    def test_next_burst_after_a_drain_schedules_again(self):
        root = _RecordRoot()
        c = RigClient(root)
        got = []
        c.on_line_stamped(lambda w, m, ln: got.append(ln))

        c._dispatch_chunk(b"A\n")
        c._dispatch_chunk(b"B\n")
        root.run_pending()                         # drains A, B; clears the flag
        c._dispatch_chunk(b"C\n")                  # a new burst
        self.assertEqual(len(root.scheduled), 1, "the new burst schedules a drain")
        root.run_pending()
        self.assertEqual(got, ["A", "B", "C"])

    def test_line_arriving_mid_drain_is_delivered_in_the_same_pass(self):
        root = _RecordRoot()
        c = RigClient(root)
        got = []

        def cb(_w, _m, ln):
            got.append(ln)
            if ln == "first":                      # re-enter: queue one more
                c._dispatch_chunk(b"reentered\n")

        c.on_line_stamped(cb)
        c._dispatch_chunk(b"first\n")
        root.run_pending()                         # one drain handles both
        self.assertEqual(got, ["first", "reentered"])
        self.assertEqual(root.scheduled, [], "no extra drain scheduled mid-pass")

    def test_plain_callback_is_also_batched(self):
        root = _RecordRoot()
        c = RigClient(root)
        plain = []
        c.on_line(plain.append)
        c._dispatch_chunk(b"X\n")
        c._dispatch_chunk(b"Y\n")
        self.assertEqual(len(root.scheduled), 1)
        root.run_pending()
        self.assertEqual(plain, ["X", "Y"])


if __name__ == "__main__":
    unittest.main()
