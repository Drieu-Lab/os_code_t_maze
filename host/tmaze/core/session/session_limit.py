"""
session_limit.py - the arithmetic of a soft session limit (pure core).

A session limit ends the useful part of a session after a number of counted
events (the cued task counts scored trials) or a number of minutes since
Session Start, whichever comes first (docs/decisions/0190). This module is the
arithmetic only, shared by any task that has such a limit so the rule and the
clock text are written once (docs/decisions/0264, WP-4G6): whether a limit is
reached, the ``m:ss`` clock text and the live countdown token.

It speaks of a neutral "count". Each caller translates ``REASON_COUNT`` into its
own word before anything is shown or saved; ``core/phase3/session_cap.py`` turns
it into ``"trials"``, so a Phase 3 bundle still says which limit ended it in the
words it always used.

Either side may be left blank (None): a limit with only a count or only minutes.

Pure stdlib, single-threaded, headlessly testable:
python -m unittest tests.test_session_limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# Limit-reached reasons (the ``LimitStatus.reason`` vocabulary).
REASON_COUNT = "count"
REASON_TIME = "time"


@dataclass(frozen=True)
class LimitStatus:
    """The limit as of one evaluation.

    ``reached`` is True once EITHER side is met; ``reason`` names the one that
    fired first (``"count"`` / ``"time"``; None while running). ``count_left``
    and ``seconds_left`` are for the operator countdown (never negative; None
    when that side has no limit).
    """
    reached: bool = False
    reason: Optional[str] = None
    count_left: Optional[int] = None
    seconds_left: Optional[float] = None


def evaluate(count: int, max_count: Optional[int], elapsed_s: float,
             max_minutes: Optional[float], *, enabled: bool = True) -> LimitStatus:
    """Has the limit been reached after ``count`` counted events and
    ``elapsed_s`` seconds since Session Start?

    Pure and idempotent - the caller decides when to ask (the cued task asks at
    trial boundaries, docs/decisions/0190). A disabled limit never fires but
    still reports what is left, for a read-only readout. The count wins the tie
    when both sides are met on the same call (the count is the scientific
    quantity; the clock is the backstop).
    """
    count_left = None if max_count is None else max(0, int(max_count) - int(count))
    seconds_left = (None if max_minutes is None
                    else max(0.0, float(max_minutes) * 60.0 - float(elapsed_s)))
    if not enabled:
        return LimitStatus(False, None, count_left, seconds_left)
    if count_left == 0:
        return LimitStatus(True, REASON_COUNT, 0, seconds_left)
    if seconds_left == 0.0:
        return LimitStatus(True, REASON_TIME, count_left, 0.0)
    return LimitStatus(False, None, count_left, seconds_left)


def mmss(sec: float) -> str:
    """``m:ss`` for a duration in seconds (floored at 0)."""
    s = max(0, int(sec))
    return f"{s // 60:d}:{s % 60:02d}"


def format_countdown(label: str, count: int, max_count: Optional[int],
                     elapsed_s: float, max_minutes: Optional[float]) -> str:
    """The live countdown token, e.g. ``cap: 87/120 · 22:10/45:00``.

    A side with no limit shows without its maximum (owner, 2026-12-10):
    ``limit: 87 · 22:10/45:00`` or ``limit: 87/150 · 22:10``.
    """
    counted = f"{int(count)}" if max_count is None else f"{int(count)}/{max_count}"
    clock = (mmss(elapsed_s) if max_minutes is None
             else f"{mmss(elapsed_s)}/{mmss(float(max_minutes) * 60.0)}")
    return f"{label}: {counted} \u00b7 {clock}"
