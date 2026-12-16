"""
rig_io.py - Thin TCP client for talking to rig_broker.py.

The broker (rig_broker.py) is the single owner of the Arduino Due's COM port.
GUIs and other tools open a RigClient instead of opening serial directly,
which lets several tools share the rig at once.

The wire protocol is identical to what the Due itself speaks: newline-
terminated ASCII lines in both directions. This module is therefore a
near-drop-in replacement for the prior pyserial reader/writer pattern.

Usage:
    client = RigClient(root, host="127.0.0.1", port=5555)
    client.on_line(handle_line)        # callback runs on the Tk main thread
    client.on_status(set_status_text)  # connection-state changes (optional)
    client.start()                     # raises on first-connect failure
    ...
    client.send("R10")                 # newline appended automatically
    ...
    client.stop()                      # call from on_close before destroy()
"""

from __future__ import annotations

import socket
import threading
import time
from collections import deque
from typing import Callable, Optional


class RigClient:
    """TCP client that exchanges newline-terminated ASCII with rig_broker.py.

    All registered callbacks fire on the Tk main thread via ``root.after``,
    so callers never need their own locking around Tk widgets.
    """

    RECONNECT_DELAY_S = 2.0
    RECV_BYTES = 4096
    IO_TIMEOUT_S = 1.0  # local broker; keep Stop responsive (ADR-0287)
    STATUS_POLL_MS = 100  # display only; never delay a task to post status

    def __init__(self, root, host: str = "127.0.0.1", port: int = 5555):
        self._root = root
        self._host = host
        self._port = port

        self._sock: Optional[socket.socket] = None
        self._sock_lock = threading.Lock()  # serializes writes
        # When THIS thread's latest send was written (after any wait for the
        # socket), so a caller can order serial lines against its command.
        self._written = threading.local()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._line_cb: Optional[Callable[[str], None]] = None
        # Optional receipt-stamped line callback (docs/decisions/0175): fired with
        # (recv_wall, recv_mono, line), where the stamps are captured on THIS reader
        # thread the moment the bytes arrive - before the Tk hop - so a consumer can
        # record when a line actually reached the host, not when Tk got round to it.
        # Takes precedence over ``_line_cb`` when set; ``_line_cb`` stays the plain
        # fallback so other clients (rig_logger, lick_tuner, ...) are unaffected.
        self._line_stamped_cb: Optional[Callable[[float, float, str], None]] = None
        self._status_cb: Optional[Callable[[str], None]] = None
        self._statuses: deque[str] = deque()
        self._status_after = None

        # Received-line batching (docs/decisions/0176). The reader thread drops
        # each received line here and schedules ONE Tk drain per burst instead of
        # one root.after per line, so a burst of N lines costs one Tk hop, not N.
        # ``_pending`` holds (recv_wall, recv_mono, line) in arrival order;
        # ``_drain_scheduled`` is True from the moment a burst schedules its drain
        # until that drain empties the queue, so extra lines in the same burst just
        # append. Guarded by ``_pending_lock`` (reader thread appends, Tk thread
        # drains).
        self._pending: "deque[tuple[float, float, str]]" = deque()
        self._pending_lock = threading.Lock()
        self._drain_scheduled = False

    # ------------------------------------------------------------------ API

    def on_line(self, cb: Callable[[str], None]) -> None:
        """Register a callback for each newline-terminated line received."""
        self._line_cb = cb

    def on_line_stamped(
        self, cb: Callable[[float, float, str], None]
    ) -> None:
        """Register a receipt-stamped line callback (docs/decisions/0175).

        Fires with ``(recv_wall, recv_mono, line)`` on the Tk main thread, where
        the stamps (``time.time()`` / ``time.monotonic()``) are taken on the
        reader thread the instant the bytes arrive - before the Tk hop, which can
        be delayed under GUI load. Use this over ``on_line`` when you need to know
        WHEN a line reached the host (e.g. to timestamp the serial capture at
        receipt rather than at decision time). Takes precedence over ``on_line``.
        """
        self._line_stamped_cb = cb

    def on_status(self, cb: Callable[[str], None]) -> None:
        """Register on the Tk thread for connection-state messages."""
        self._status_cb = cb
        if self._status_after is None:
            self._status_after = self._root.after(self.STATUS_POLL_MS, self._drain_status)

    def start(self) -> None:
        """Connect to the broker and start the background reader thread.

        Raises ConnectionError (or the underlying OSError) on initial failure
        so the caller can show a clean error dialog instead of silently
        retrying. Subsequent disconnects are recovered automatically.

        Clients are broker-only: there is no direct-serial fallback, so a
        first-connect failure is surfaced rather than worked around.
        see docs/decisions/0003
        """
        self._connect_once()  # may raise; we want this visible at startup
        self._thread = threading.Thread(
            target=self._reader_loop, name="RigClient-reader", daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Signal the reader thread to exit and close the socket."""
        self._stop.set()
        if self._status_after is not None:
            self._root.after_cancel(self._status_after)
            self._status_after = None
        with self._sock_lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def last_write_wall(self) -> Optional[float]:
        """Wall time at which the calling thread's latest :meth:`send` began
        writing to the socket, after any wait for it; None before any send."""
        return getattr(self._written, "wall", None)

    def last_write_mono(self) -> Optional[float]:
        """:meth:`last_write_wall` on the monotonic clock (receipt times of
        serial lines are monotonic too, so the two compare directly)."""
        return getattr(self._written, "mono", None)

    def last_send_uncertain(self) -> bool:
        """Whether the calling thread's latest :meth:`send` returned False
        after it had started writing, so part of the line may have reached the
        board (a valve may have opened; docs/decisions/0307)."""
        return bool(getattr(self._written, "uncertain", False))

    def send(self, cmd: str, *, may_send: Optional[Callable[[], bool]] = None) -> bool:
        """Send a single command line to the broker (newline appended).

        Returns whether the line reached the wire: True on a successful
        ``sendall``, False when there is no socket (not connected / dropped) or
        ``sendall`` raised ``OSError`` (the status line still reports the failure).
        The truthful return lets a caller avoid logging a command as sent when it
        was not - e.g. the Phase 3 controller records a cue onset only when its
        send returned True (docs/decisions/0173). Check automatic task
        permission after waiting for the socket, immediately before sending."""
        if not cmd.endswith("\n"):
            cmd = cmd + "\n"
        data = cmd.encode("utf-8", errors="ignore")
        self._written.uncertain = False
        if not self._sock_lock.acquire(timeout=self.IO_TIMEOUT_S):
            self._fire_status("Send failed: broker busy")
            return False
        try:
            sock = self._sock
            if (may_send is not None and not may_send()) or sock is None:
                return False
            self._written.wall = time.time()
            self._written.mono = time.monotonic()
            sock.sendall(data)
            return True
        except OSError as exc:
            # A timeout may have sent a partial line. Never append the next
            # command to it. The reader will reconnect as on any disconnect.
            self._written.uncertain = True
            self._sock = None
            error = str(exc)
        finally:
            self._sock_lock.release()
        try:
            sock.close()
        except OSError:
            pass
        self._fire_status(f"Send failed: {error}")
        return False

    # ------------------------------------------------------------- internals

    def _connect_once(self) -> None:
        sock = socket.create_connection((self._host, self._port), timeout=5.0)
        sock.settimeout(self.IO_TIMEOUT_S)
        with self._sock_lock:
            self._sock = sock
        self._fire_status(f"Connected to broker {self._host}:{self._port}")

    def _reader_loop(self) -> None:
        buf = b""
        while not self._stop.is_set():
            with self._sock_lock:
                sock = self._sock
            if sock is None:
                if not self._try_reconnect():
                    continue
                buf = b""
                continue

            try:
                chunk = sock.recv(self.RECV_BYTES)
            except socket.timeout:
                continue  # quiet broker, not a disconnect; retain partial line
            except OSError as e:
                if self._stop.is_set():
                    return
                self._fire_status(f"Broker disconnected: {e}")
                self._drop_socket()
                continue

            if not chunk:
                # peer closed the connection
                if self._stop.is_set():
                    return
                self._fire_status("Broker disconnected, retrying...")
                self._drop_socket()
                continue

            buf = self._dispatch_chunk(buf + chunk)

    def _try_reconnect(self) -> bool:
        """Attempt one reconnect; return True on success."""
        # back off first so we don't hammer the broker
        for _ in range(int(self.RECONNECT_DELAY_S * 10)):
            if self._stop.is_set():
                return False
            time.sleep(0.1)
        try:
            self._connect_once()
            return True
        except OSError as e:
            self._fire_status(f"Reconnect failed: {e}")
            return False

    def _drop_socket(self) -> None:
        with self._sock_lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _dispatch_chunk(self, data: bytes) -> bytes:
        """Stamp all complete lines together; return any unfinished line.

        A split line gets its newline's receipt time (ADR-0175). Stop cannot
        see just the first line while the reader waits for Tk (ADR-0287).
        """
        with self._pending_lock:
            recv_wall, recv_mono = time.time(), time.monotonic()
            *lines, buf = data.split(b"\n")
            if self._line_stamped_cb is not None or self._line_cb is not None:
                for raw in lines:
                    line = raw.decode("utf-8", errors="ignore").rstrip("\r")
                    if line:
                        self._pending.append((recv_wall, recv_mono, line))
            if not self._pending or self._drain_scheduled:
                return buf
            self._drain_scheduled = True
        try:
            self._root.after(0, self._drain)
        except RuntimeError:
            # root may be torn down already; drop the flag so a later burst can
            # try again (the queued line is harmless if never drained at shutdown).
            with self._pending_lock:
                self._drain_scheduled = False
        return buf

    def drain_through(self, cutoff: float) -> None:
        """Tk Stop: deliver only receipts through the end anchor (ADR-0287).

        Leave the already scheduled callback responsible for later receipts.
        Never call a consumer under the reader's lock.
        """
        first_error = None
        while True:
            with self._pending_lock:
                if not self._pending or self._pending[0][1] > cutoff:
                    break
                receipt = self._pending.popleft()
            try:
                self._deliver(*receipt)
            except Exception as exc:
                # Report to Session, but don't strand the remaining receipts.
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    def _drain(self) -> None:
        """Deliver all queued lines, in order, on the Tk thread (docs/decisions/0176).

        Pops one at a time so a line that arrives mid-drain (a callback that
        re-enters) is delivered in the same pass, and clears ``_drain_scheduled``
        only once the queue is empty so the NEXT burst schedules a fresh drain. If
        a callback raises, any still-queued lines are re-scheduled before the
        error propagates, so one bad line never strands the rest of the burst.
        """
        try:
            while True:
                with self._pending_lock:
                    if not self._pending:
                        self._drain_scheduled = False
                        return
                    recv_wall, recv_mono, line = self._pending.popleft()
                self._deliver(recv_wall, recv_mono, line)
        except BaseException:
            with self._pending_lock:
                if self._pending:
                    try:
                        self._root.after(0, self._drain)
                    except RuntimeError:
                        self._drain_scheduled = False
                else:
                    self._drain_scheduled = False
            raise

    def _deliver(self, recv_wall: float, recv_mono: float, line: str) -> None:
        """Hand one line to the registered callback, preferring the stamped one."""
        stamped = self._line_stamped_cb
        if stamped is not None:
            stamped(recv_wall, recv_mono, line)
            return
        cb = self._line_cb
        if cb is not None:
            cb(line)

    def _fire_status(self, text: str) -> None:
        # Even root.after can wait for Tk. Stop may itself be waiting for
        # this sender to finish recording a failed command (ADR-0287).
        if self._status_cb is not None:
            self._statuses.append(text)

    def _drain_status(self) -> None:
        self._status_after = self._root.after(self.STATUS_POLL_MS, self._drain_status)
        while self._statuses and not self._stop.is_set():
            self._status_cb(self._statuses.popleft())
