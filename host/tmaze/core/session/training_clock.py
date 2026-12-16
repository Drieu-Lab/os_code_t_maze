"""
training_clock.py - the training clock and limit expiry (pure core).

Training time starts at Start and subtracts pauses only (docs/decisions/0300,
design section 3). Placement counts. There is no detection-based start.

The caller supplies every time and the eligible count; this module reads no
clock, camera or device. It judges the count and time limits together using
``session_limit.evaluate`` (the count wins a tie), and LATCHES the first limit
that fires: Resume, a later time or a lower count cannot reopen it. Asking
needs only the current time, so a limit expires with no new camera frame.

``pause`` opens a paused stretch and ``resume`` closes it; repeating either is
harmless. ``stop`` closes any open pause at the stop time. After expiry,
``resume`` still closes the pause but never reopens training. A time expiry is
dated to the instant training reached the limit, even if asked later.

Pure stdlib, single-threaded: python -m unittest tests.test_training_clock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from tmaze.core.session import session_limit


@dataclass(frozen=True)
class ClockStatus:
    """The clock as of one evaluation (times are epoch seconds).

    ``elapsed_s`` is time since Start, ``paused_s`` the paused time inside it
    and ``training_s`` is ``elapsed_s - paused_s``. All three stop growing at
    expiry or Stop. ``expired_reason`` is ``"count"`` / ``"time"`` once a limit
    fired, else None; ``expired_at`` is when. ``count_left`` / ``seconds_left``
    are the countdown (None for a side with no limit).
    """
    started: bool
    paused: bool
    expired: bool
    expired_reason: Optional[str]
    start_ts: Optional[float]
    expired_at: Optional[float]
    elapsed_s: float
    paused_s: float
    training_s: float
    count_left: Optional[int]
    seconds_left: Optional[float]


class TrainingClock:
    """One run's training clock. Create one per Start; never reuse."""

    def __init__(self, max_count: Optional[int] = None,
                 max_minutes: Optional[float] = None) -> None:
        self._max_count = max_count
        self._max_minutes = max_minutes
        self._start: Optional[float] = None
        self._pauses: List[Tuple[float, float]] = []   # closed (begin, end)
        self._pause_open: Optional[float] = None
        self._stop_ts: Optional[float] = None
        self._reason: Optional[str] = None
        self._expired_at: Optional[float] = None

    # -- events -----------------------------------------------------------
    def start(self, now: float) -> None:
        """Begin the run. A second call is ignored (one run per clock)."""
        if self._start is None:
            self._start = float(now)

    def pause(self, now: float) -> None:
        if (self._start is None or self._pause_open is not None
                or self._stop_ts is not None):
            return
        self._pause_open = float(now)

    def resume(self, now: float) -> None:
        """Close a pause. Never reopens expired training."""
        if self._pause_open is None:
            return
        self._pauses.append((self._pause_open, max(self._pause_open, float(now))))
        self._pause_open = None

    def stop(self, now: float, count: int) -> None:
        """End the run: judge the limits one last time, then close any pause."""
        if self._start is None or self._stop_ts is not None:
            return
        self.check(now, count)
        self.resume(now)
        self._stop_ts = float(now)

    # -- query ------------------------------------------------------------
    def check(self, now: float, count: int) -> ClockStatus:
        """Evaluate (and latch) the limits at ``now`` with ``count`` counted
        events. Safe to repeat, with or without new frames."""
        if self._start is None:
            return ClockStatus(False, False, False, None, None, None, 0.0, 0.0,
                               0.0, self._count_left(count),
                               self._seconds_left(0.0))
        now = float(now)
        if self._stop_ts is not None:
            now = min(now, self._stop_ts)
        if self._reason is None:
            st = session_limit.evaluate(count, self._max_count,
                                        self._training_at(now), self._max_minutes)
            if st.reached:
                self._reason = st.reason
                self._expired_at = (self._time_limit_instant(now)
                                    if st.reason == session_limit.REASON_TIME
                                    else now)
        end = now if self._expired_at is None else min(now, self._expired_at)
        paused = self._paused_at(end)
        elapsed = max(0.0, end - self._start)
        training = max(0.0, elapsed - paused)
        counted_out = self._reason == session_limit.REASON_COUNT
        return ClockStatus(
            started=True,
            paused=self._pause_open is not None,
            expired=self._reason is not None,
            expired_reason=self._reason,
            start_ts=self._start,
            expired_at=self._expired_at,
            elapsed_s=elapsed,
            paused_s=paused,
            training_s=training,
            count_left=0 if counted_out else self._count_left(count),
            seconds_left=self._seconds_left(training),
        )

    # -- internals --------------------------------------------------------
    def _intervals(self, now: float) -> List[Tuple[float, float]]:
        out = list(self._pauses)
        if self._pause_open is not None:
            out.append((self._pause_open, max(self._pause_open, now)))
        return out

    def _paused_at(self, now: float) -> float:
        total = 0.0
        for begin, end in self._intervals(now):
            total += max(0.0, min(end, now) - min(begin, now))
        return total

    def _training_at(self, now: float) -> float:
        return max(0.0, now - self._start - self._paused_at(now))

    def _time_limit_instant(self, now: float) -> float:
        """The epoch time at which training seconds reached the limit."""
        remaining = float(self._max_minutes) * 60.0
        t = self._start
        for begin, end in self._intervals(now):
            run = begin - t
            if remaining <= run:
                return t + remaining
            remaining -= max(0.0, run)
            t = max(t, end)
        return min(now, t + remaining)

    def _count_left(self, count: int) -> Optional[int]:
        return (None if self._max_count is None
                else max(0, int(self._max_count) - int(count)))

    def _seconds_left(self, training: float) -> Optional[float]:
        return (None if self._max_minutes is None
                else max(0.0, float(self._max_minutes) * 60.0 - training))
