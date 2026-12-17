"""
progression.py - earned rewards inside a shaping procedure's benchmark window
(pure core; docs/decisions/0310).

Guided and Independent shaping save a benchmark with their plan at Start
(``guidance.benchmark_earned`` / ``benchmark_minutes``; design §7). This module
reports only the evidence the operator compares with it: how many earned
rewards fell within the first ``benchmark_minutes`` of training time, how much
of that window was observed, and the saved benchmark itself for context. It
gives no verdict (owner, 2026-12-16): whether the session is good enough, and
whether to move on, is the operator's decision.

An earned reward is a sent ``prime`` / ``phase3_prime`` on any port
(``reward_accounting``; docs/decisions/0308). Free rewards, top-ups and manual
presses are never earned; an earned grant whose send failed or was uncertain
is not counted and is reported beside the count. Training time is the time
since Start minus pauses (docs/decisions/0300); the window is never pooled
across sessions.

Missing evidence is never zero: with no ledger, no Start time or no training
clock the count is ``None``; with unreadable, unfinished or untimed ledger
rows the count is a lower bound and ``complete`` is False with the reasons.

Stdlib only. Headless tests: python -m unittest tests.test_progression
"""

from __future__ import annotations

from typing import List, Optional

from tmaze.core.session import session_limit

# Clock offsets are saved to 0.1 s: a window this close to full counts as full.
_ROUNDING_S = 0.05


def saved_benchmark(guidance) -> Optional[dict]:
    """``{"earned", "minutes"}`` from a plan's saved guidance, or None when the
    procedure has no benchmark (no window to count in)."""
    if not isinstance(guidance, dict):
        return None
    earned = guidance.get("benchmark_earned")
    minutes = guidance.get("benchmark_minutes")
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
        return None
    return {"earned": earned, "minutes": minutes}


def _training_offset(offset_s: float, pauses) -> float:
    """Training seconds at ``offset_s`` seconds after Start."""
    paused = 0.0
    for p in pauses or ():
        begin = float(p.get("begin_s") or 0.0)
        end = p.get("end_s")
        end = offset_s if end is None else float(end)
        paused += max(0.0, min(end, offset_s) - min(begin, offset_s))
    return max(0.0, offset_s - paused)


def earned_in_window(benchmark: Optional[dict], account, t0_wall,
                     training_clock: Optional[dict]) -> Optional[dict]:
    """The summary's ``progression`` block, or None with no benchmark.

    ``account`` is the session's ``reward_accounting.RewardAccount`` (None:
    no ledger); ``t0_wall`` the Start time (epoch seconds); ``training_clock``
    the saved clock block (``TrainingClock.record``)."""
    if benchmark is None:
        return None
    window_s = float(benchmark["minutes"]) * 60.0
    missing: List[str] = []
    clock = training_clock if isinstance(training_clock, dict) else None
    try:
        t0 = float(t0_wall)
    except (TypeError, ValueError):
        t0 = None
    if account is None:
        missing.append("no delivery ledger")
    if clock is None:
        missing.append("no training clock")
    if t0 is None:
        missing.append("no Start time")
    observed = None
    if clock is not None:
        observed = round(min(float(clock.get("training_s") or 0.0), window_s), 1)
    block = {
        "benchmark": dict(benchmark),
        "window_s": round(window_s, 1),
        "observed_s": observed,
        "window_complete": (observed is not None
                            and observed >= window_s - _ROUNDING_S),
        "earned": None,
        "complete": False,
        "missing": missing,
        "earned_not_sent": None if account is None else int(account.earned_not_sent),
    }
    if missing:
        return block
    limit_at = clock.get("limit_at_s")
    pauses = clock.get("pauses") or []
    earned = 0
    untimed = 0
    for wall in account.earned_walls:
        if wall is None:
            untimed += 1
            continue
        offset = max(0.0, float(wall) - t0)
        if limit_at is not None and offset > float(limit_at) + _ROUNDING_S:
            continue   # after training ended: outside every window
        if _training_offset(offset, pauses) <= window_s + _ROUNDING_S:
            earned += 1
    if untimed:
        missing.append(f"{untimed} earned reward(s) with no readable time")
    if account.unreadable:
        missing.append(f"{account.unreadable} unreadable ledger row(s)")
    if account.task.in_progress:
        missing.append(f"{account.task.in_progress} unfinished task send(s)")
    if account.unknown_reasons:
        missing.append("unknown task reason(s): " + ", ".join(account.unknown_reasons))
    block["earned"] = earned
    block["complete"] = not missing
    return block


def text(block: Optional[dict]) -> str:
    """One line, e.g. ``98 in 45:00 observed (saved benchmark: ≥105 in 45
    min)``; "" with no block."""
    if not block:
        return ""
    bm = block["benchmark"]
    saved = f"saved benchmark: \u2265{bm['earned']} in {bm['minutes']:g} min"
    window = session_limit.mmss(block["window_s"])
    if block["earned"] is None:
        return f"unavailable ({'; '.join(block['missing'])}) ({saved})"
    count = str(block["earned"]) if block["complete"] else f"at least {block['earned']}"
    observed = session_limit.mmss(block["observed_s"])
    span = (f"{observed} observed" if block["window_complete"]
            else f"{observed} observed of the {window} window")
    out = f"{count} in {span} ({saved})"
    if block["earned_not_sent"]:
        out += f"; {block['earned_not_sent']} earned reward(s) not sent"
    if not block["complete"]:
        out += f"; incomplete: {'; '.join(block['missing'])}"
    return out
