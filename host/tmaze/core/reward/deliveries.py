"""
deliveries.py - one account of every valve command a session sends (ADR-0307).

Task rewards (both tasks) and the operator's Solenoid-test presses all open a
valve with the same ``R<port><sol>,<ms>`` command, and the firmware answers
each with the same ``SOL,<port>,<sol>,<dur_ms>`` echo, with no command id. So
the evidence of each delivery is kept in ONE ledger, owned by the shared reward
dispatcher for the length of a recording, and the session writes it to
``task/deliveries_<id>.csv``.

Each row keeps apart what was asked for and what is known to have happened:

- ``outcome`` - the host side: ``sent`` (the whole line was written),
  ``uncertain`` (the write failed part-way, so the valve may have opened),
  ``failed`` (nothing was written), ``stopped`` (permission was withdrawn at
  the hand-off) or ``backstop`` (the rate backstop held it back).
- ``ack`` - the firmware side, for a sent or uncertain row: ``acknowledged``
  (exactly one echo could be this command), ``ambiguous`` (an echo arrived
  that could be this or another command; neither is credited), ``none`` (no
  echo within :data:`ECHO_WINDOW_S`) or ``pending``.

An echo is credited only when it can belong to exactly one command: the same
port, valve and width, sent before the echo was received and no more than
:data:`ECHO_WINDOW_S` earlier. A missing echo is never filled in from a later
one (FW-0098), and nothing is ever retried. An acknowledgment shows the valve
was commanded on the board; it is not proof that the rat drank.

``liquid`` / ``ul`` come from the valve grid and calibration frozen at Start
(:class:`ValveBook`): blank when that valve is uncalibrated (R1/R3, or an R2
that is undeclared or unmeasured).

Pure standard library and thread-safe (the two task actuation threads, the
Tk thread and the serial reader all touch it).
"""

from __future__ import annotations

import threading
import time
from copy import copy
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from tmaze.core.reward.first_reward import REASON_FIRST_REWARD_TOPUP
from tmaze.core.reward.reward_calibration import (
    TASK_VALVE, VALVES, liquid_label, measured_curves)
from tmaze.core.timeutil import receipt_iso

PROTO = 1
STREAM_KEY = "deliveries"
# How long after a command its echo may arrive. The board answers within a
# few ms; the window only has to cover the broker and a busy host.
ECHO_WINDOW_S = 1.0

SOURCE_TASK = "task"
SOURCE_MANUAL = "manual"

SENT, UNCERTAIN, FAILED, STOPPED, BACKSTOP = (
    "sent", "uncertain", "failed", "stopped", "backstop")
ACKNOWLEDGED, AMBIGUOUS, NO_ECHO, PENDING = "acknowledged", "ambiguous", "none", "pending"

# Requests that continue an earlier reward rather than start a new one.
TOPUP_REASONS = ("topup", "phase3_topup", REASON_FIRST_REWARD_TOPUP)

COLUMNS = ("delivery", "source", "reason", "rule_id", "event", "ref", "port",
           "sol", "valve", "pulse_ms", "liquid", "calibrated", "ul",
           "host_iso", "outcome", "ack", "fw_ms")

PORT_NAMES = ("left", "right", "center")
VALVE_NAMES = VALVES + ("DRAIN", "RINSE")


def filename(session_id: str) -> str:
    return f"deliveries_{session_id}.csv"


def valve_name(sol: int) -> str:
    return VALVE_NAMES[sol] if 0 <= sol < len(VALVE_NAMES) else f"sol{sol}"


def is_reward_valve(sol: int) -> bool:
    return 0 <= int(sol) < len(VALVES)


class ValveBook:
    """The liquid and measured curve of each reward valve, frozen at Start.

    ``grid`` is a ``valve_liquids.ValveLiquids``; ``calibration`` the bytes of
    ``reward_calibration.csv`` the session runs with. A valve is calibrated
    only when it is R2, holds a declared liquid AND that port and liquid has
    measured R2 rows: only R2 sizes or estimates water (ADR-0306), so R1/R3
    are always uncalibrated."""

    def __init__(self, grid, calibration: Optional[bytes]) -> None:
        self._liquid: Dict[Tuple[int, int], Optional[str]] = {}
        self._curve: Dict[Tuple[int, int], Optional[Dict[int, float]]] = {}
        try:
            curves = measured_curves(calibration, TASK_VALVE) if calibration else {}
        except Exception:
            curves = {}
        for p, port in enumerate(PORT_NAMES):
            for s, valve in enumerate(VALVES):
                token = grid.get(port, valve) if grid is not None else None
                self._liquid[(p, s)] = token
                self._curve[(p, s)] = curves.get((port, token)) \
                    if token and valve == TASK_VALVE else None

    def liquid(self, port: int, sol: int) -> Optional[str]:
        return self._liquid.get((int(port), int(sol)))

    def calibrated(self, port: int, sol: int) -> bool:
        return bool(self._curve.get((int(port), int(sol))))

    def volume_ul(self, port: int, sol: int, ms: float) -> Optional[float]:
        """Estimated volume on that valve's measured curve, None if unknown."""
        curve = self._curve.get((int(port), int(sol)))
        if not curve:
            return None
        from tmaze.core.reward.reward_volume import _interp
        return _interp(curve, float(ms))

    def hint(self, ms: float) -> str:
        """``center R2 70 uL 10% sucrose`` for each calibrated valve, or ""."""
        parts = []
        for (p, s), curve in sorted(self._curve.items(), key=lambda kv: (-kv[0][0], kv[0][1])):
            if curve:
                ul = self.volume_ul(p, s, ms)
                parts.append(f"{PORT_NAMES[p]} {VALVES[s]} {ul:.0f} uL "
                             f"{liquid_label(self._liquid[(p, s)])}")
        return ", ".join(parts)


@dataclass
class Delivery:
    delivery: int
    source: str
    reason: str
    rule_id: str
    event: Optional[int]
    ref: str
    port: int
    sol: int
    pulse_ms: int
    liquid: Optional[str]
    calibrated: bool
    ul: Optional[float]
    wall: Optional[float] = None
    outcome: Optional[str] = None      # None while the write is in progress
    ack: str = ""
    fw_ms: Optional[int] = None
    on_ack: Optional[Callable[["Delivery"], None]] = None
    _ambiguous: bool = False
    _written: Optional[float] = None   # when the write returned
    # When the command was registered, before it waited for the socket: an
    # echo can only follow it. ``wall`` becomes the write's own start once
    # known, which is what the benchmark window counts (review C-07).
    _registered: Optional[float] = None

    def _window_start(self) -> Optional[float]:
        if self._written is not None:
            return self._written
        return self._registered if self._registered is not None else self.wall

    def cells(self) -> List[str]:
        return [str(self.delivery), self.source, self.reason, self.rule_id,
                "" if self.event is None else str(self.event), self.ref,
                str(self.port), str(self.sol), valve_name(self.sol),
                str(self.pulse_ms), self.liquid or "",
                "1" if self.calibrated else "0",
                "" if self.ul is None else f"{self.ul:.1f}",
                "" if self.wall is None else receipt_iso(self.wall),
                self.outcome or "", self.ack,
                "" if self.fw_ms is None else str(self.fw_ms)]


class DeliveryLedger:
    """Every valve command of one recording and the evidence for each."""

    def __init__(self, session_id: str, book: Optional[ValveBook] = None, *,
                 window_s: float = ECHO_WINDOW_S,
                 clock: Callable[[], float] = time.time) -> None:
        self.session_id = session_id
        self._book = book
        self._window = float(window_s)
        self._clock = clock
        self._rows: List[Delivery] = []
        self._last_event: Dict[str, Optional[int]] = {}
        self._events = 0
        self._unmatched = 0
        self._seen: set = set()
        self._lock = threading.Lock()
        self.version = 0

    @property
    def book(self) -> Optional[ValveBook]:
        return self._book

    # ------------------------------------------------------------- recording
    def held(self, *, source: str, reason: str, rule_id: str, port: int, sol: int,
             ms: int, outcome: str, ref: str = "") -> Delivery:
        """A request that never reached the socket (backstop, permission).
        It opened no valve, so it starts no event."""
        with self._lock:
            row = self._new(source, reason, rule_id, ref, port, sol, ms, None)
            self._drop_event(row)
            row.outcome = outcome
            self.version += 1
            return row

    def open(self, *, source: str, reason: str, rule_id: str, port: int, sol: int,
             ms: int, ref: str = "", on_ack=None) -> Delivery:
        """Register a command just before it is written, so an echo that
        arrives before :meth:`close` still finds it."""
        with self._lock:
            row = self._new(source, reason, rule_id, ref, port, sol, ms, on_ack)
            row.wall = row._registered = self._clock()
            row.ack = PENDING
            self.version += 1
            return row

    def close(self, row: Delivery, outcome: str, wall: Optional[float] = None) -> None:
        """The write's result. A failed or stopped command opened no valve:
        it is not owed an echo and starts no event. ``wall`` is when the
        write itself started; the saved time is that, not the registration,
        so a command that waited for the socket past a boundary is counted
        after it (review C-07)."""
        with self._lock:
            row.outcome = outcome
            if outcome in (SENT, UNCERTAIN):
                if wall is not None:
                    row.wall = wall
                row._written = self._clock()
            else:
                row.ack = ""
                row.fw_ms = None
                self._drop_event(row)
            self.version += 1

    def _drop_event(self, row: Delivery) -> None:
        if row.event is not None and row.reason not in TOPUP_REASONS:
            if self._last_event.get(row.rule_id) == row.event:
                self._last_event[row.rule_id] = None
        row.event = None

    def _new(self, source, reason, rule_id, ref, port, sol, ms, on_ack) -> Delivery:
        event = None
        if source == SOURCE_TASK:
            if reason in TOPUP_REASONS:
                event = self._last_event.get(rule_id)
            else:
                self._events += 1
                event = self._events
                self._last_event[rule_id] = event
        book = self._book
        reward = is_reward_valve(sol)
        liquid = book.liquid(port, sol) if book is not None and reward else None
        calibrated = bool(book is not None and reward and book.calibrated(port, sol))
        ul = book.volume_ul(port, sol, ms) if calibrated else None
        row = Delivery(len(self._rows) + 1, source, reason, rule_id, event, ref,
                       int(port), int(sol), int(ms),
                       liquid if calibrated else None, calibrated, ul,
                       on_ack=on_ack)
        self._rows.append(row)
        return row

    # ------------------------------------------------------------------ echo
    def echo(self, port: int, sol: int, dur_ms: Optional[int], fw_ms: int,
             recv_wall: Optional[float]) -> Optional[Delivery]:
        """Credit one valve echo to the single command it can belong to, or
        to none. Returns the acknowledged row.

        The firmware answers an R2 command with both ``SOL,<port>,1,<dur>`` and
        ``REWARD,<port>,MANUAL,<dur>`` at the same firmware ms, and either line
        can be dropped, so the second line of a pair is ignored."""
        wall = self._clock() if recv_wall is None else float(recv_wall)
        key = (int(port), int(sol), int(fw_ms), dur_ms)
        with self._lock:
            if key in self._seen:
                return None
            self._seen.add(key)
            self._expire_locked(wall)
            cands = [r for r in self._rows
                     if r.ack == PENDING and r.port == int(port) and r.sol == int(sol)
                     and (dur_ms is None or r.pulse_ms == int(dur_ms))
                     and r._registered is not None and r._registered <= wall
                     and wall - r._window_start() <= self._window
                     and r.outcome in (None, SENT, UNCERTAIN)]
            if len(cands) != 1:
                if cands:
                    for r in cands:
                        r._ambiguous = True
                else:
                    self._unmatched += 1
                self.version += 1
                return None
            row = cands[0]
            row.ack = ACKNOWLEDGED
            row.fw_ms = int(fw_ms)
            self.version += 1
            cb = row.on_ack
        if cb is not None:
            try:
                cb(row)
            except Exception:
                pass
        return row

    def expire(self, now: Optional[float] = None) -> None:
        """Close the wait of every command written more than the window
        before ``now``. Pass the receipt time of the latest serial line
        handled, not the clock, so a busy host that reads an on-time echo
        late still credits it."""
        with self._lock:
            self._expire_locked(self._clock() if now is None else now)

    def finish(self) -> None:
        """At Stop: whatever is still waiting got no echo in time."""
        with self._lock:
            self._expire_locked(float("inf"))

    def _expire_locked(self, now: float) -> None:
        for r in self._rows:
            if r.ack == PENDING and r._registered is not None and r.outcome is not None \
                    and now - r._window_start() > self._window:
                r.ack = AMBIGUOUS if r._ambiguous else NO_ECHO
                self.version += 1

    # ---------------------------------------------------------------- output
    def rows(self) -> List[Delivery]:
        with self._lock:
            return list(self._rows)

    def try_snapshot(self) -> Optional[List[Delivery]]:
        """Detached rows for live readouts, or None while busy (ADR-0339).

        ``rows()`` shares mutable rows with the writer. Take a consistent
        copy, then let reporting classify it outside the lock. Never wait
        on the dispatcher or a write from a screen refresh.
        """
        if not self._lock.acquire(blocking=False):
            return None
        try:
            return [copy(row) for row in self._rows]
        finally:
            self._lock.release()

    @property
    def unmatched_echoes(self) -> int:
        return self._unmatched

    def render(self) -> str:
        with self._lock:
            lines = [
                f"# deliveries session_id={self.session_id} proto={PROTO} "
                f"echo_window_s={self._window:g} unmatched_echoes={self._unmatched}",
                "# note: one row per valve command this session asked for, task and "
                "manual (docs/decisions/0307). outcome = host side (sent / uncertain = "
                "write failed part-way / failed = nothing written / stopped / backstop); "
                "ack = firmware SOL echo (acknowledged = exactly one command fits / "
                "ambiguous / none / pending). An echo is not proof of drinking.",
                "# note: event links a task top-up to its reward (a label, not a "
                "count: refused commands leave gaps); liquid and ul come from the "
                "valve grid and calibration frozen at Start, blank when the valve is "
                "uncalibrated (only a declared, measured R2 is calibrated; the full "
                "grid is config/valve_liquids.json)",
                ",".join(COLUMNS),
            ]
            lines += [",".join(r.cells()) for r in self._rows]
        return "\n".join(lines) + "\n"


def parse_csv(text: str) -> List[dict]:
    from tmaze.core.records import parse_commented_csv
    return parse_commented_csv(text).rows
