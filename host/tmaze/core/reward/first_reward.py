"""
first_reward.py - the one-off first reward of a shaping session (pure core).

A profile rule may give the rat ONE free reward the first time it reaches the
well in a recorded session, before the usual earn-then-collect rule takes over
(docs/decisions/0272). This module holds that small piece of state; the
composing rule (rules_engine.WellRewardWithExcursionRule) feeds it task-event
frames and lick edges, and the Rules tab decides when it is allowed (only while
a session records and no reward has been delivered in it yet).

What it does, in order:
  - ``set_allowed(True)`` (a rising edge: Start, or the gate reopening while the
    reward is still owed) starts afresh and looks at the first trustworthy
    position: a rat already in the hub must leave the hub and come back first.
  - ``first_reward_on`` = "well_arrival" fires on the rat entering the well
    area; "well_lick" fires on its first lick while at the well.
  - After a fire, up to ``first_reward_max_topups`` lick top-ups follow in the
    same visit (spaced by the rule's top-up cooldown and lick debounce).
  - ``delivered(False)`` (the reward was blocked by the backstop or a failed
    send) makes it owed again from the rat's next visit to the well.

Stdlib only, no Tk/OpenCV/serial; driven single-threaded (the actuation thread),
it takes no locks. Reason strings it emits: ``first_reward``,
``first_reward_topup``.
"""

from __future__ import annotations

from typing import List, Optional

from tmaze.core.maze_state import HUB
from tmaze.core.reward.reward_dispenser import (
    CONJUNCTION_FRESH_S, FireReward, LickAt)

FIRST_REWARD_MODES = ("well_arrival", "well_lick")
REASON_FIRST_REWARD = "first_reward"
REASON_FIRST_REWARD_TOPUP = "first_reward_topup"
FIRST_REWARD_REASONS = (REASON_FIRST_REWARD, REASON_FIRST_REWARD_TOPUP)
# The rule-event row the Rules tab writes when an earned reward reaches the
# rat first, so the first reward is used up without firing.
FIRST_REWARD_SKIPPED = "first_reward_skipped"


def parse_first_reward(params: dict) -> tuple:
    """``(enabled, mode, max_topups)`` from a rule's params. Raises ValueError
    with an operator-readable message for a value it does not know."""
    rid = params.get("id", "?")
    enabled = params.get("first_reward", False)
    if not isinstance(enabled, bool):
        raise ValueError(
            f"rule {rid!r}: first_reward must be true or false "
            f"(got {enabled!r})")
    mode = params.get("first_reward_on", FIRST_REWARD_MODES[0])
    if mode not in FIRST_REWARD_MODES:
        raise ValueError(
            f"rule {rid!r}: unknown first_reward_on {mode!r}; known: "
            f"{list(FIRST_REWARD_MODES)}")
    raw = params.get("first_reward_max_topups", 0)
    try:
        topups = int(raw)
    except (TypeError, ValueError):
        topups = -1
    if isinstance(raw, bool) or topups < 0 or topups != raw:
        raise ValueError(
            f"rule {rid!r}: first_reward_max_topups must be a whole number "
            f"of 0 or more (got {raw!r})")
    return enabled, mode, topups


class FirstReward:
    """One free reward per allowed period; see the module docstring."""

    def __init__(self, params: dict, *, rule_id: str, port: int,
                 lick_debounce_ms: int, topup_cooldown_ms: int) -> None:
        self.enabled, self.mode, self.max_topups = parse_first_reward(params)
        self.id = rule_id
        self.port = int(port)
        self.lick_debounce_ms = int(lick_debounce_ms)
        self.topup_cooldown_ms = int(topup_cooldown_ms)
        self._lick = LickAt(self.port)
        self.allowed = False
        self._reset()

    def _reset(self) -> None:
        # A pulse is out (awaiting or past its delivery result): the latch
        # that keeps a moment-old "allowed" from firing twice.
        self._fired = False
        self._hub_checked = False
        self._need_hub_exit = False
        self._at_well = False
        self._visit_open = False      # top-ups may follow in this visit
        self._await_new_visit = False  # blocked: wait until the rat leaves
        self._topups = 0
        self._last_tick_now: Optional[float] = None
        self._last_fire_now: Optional[float] = None
        self._last_lick_now: Optional[float] = None

    # ------------------------------------------------------------- control
    def set_allowed(self, allowed: bool) -> None:
        """Whether the first reward is owed now. A rising edge starts a fresh
        period (Start, or the gate reopening while it is still owed)."""
        allowed = bool(allowed)
        if allowed and not self.allowed:
            self._reset()
        self.allowed = allowed

    def interrupt(self) -> Optional[dict]:
        """Pause: drop the open visit and its top-ups (docs/decisions/0301).
        Returns what was dropped if a free-reward visit was open, else None
        (docs/decisions/0303)."""
        dropped = None
        if self._visit_open:
            dropped = {"dropped": "visit", "credit": False, "visit": True,
                       "source": "first_reward", "topups_used": self._topups,
                       "topups_dropped": max(0, self.max_topups - self._topups)}
        self._reset()
        return dropped

    def delivered(self, ok: bool) -> None:
        """The outcome of the first-reward pulse: ``ok`` False (blocked) makes
        it owed again from the next visit to the well."""
        if ok:
            return
        self._fired = False
        self._visit_open = False
        self._topups = 0
        self._await_new_visit = self._at_well

    def can_fire(self) -> bool:
        return (self.enabled and self.allowed and not self._fired
                and self._hub_checked and not self._need_hub_exit
                and not self._await_new_visit)

    # ----------------------------------------------------------------- fire
    def _fire(self, now: float, pulse_ms: int, reason: str) -> FireReward:
        self._last_fire_now = now
        return FireReward(self.port, int(pulse_ms), self.id, reason)

    def _first(self, now: float, pulse_ms: int) -> FireReward:
        self._fired = True
        self._visit_open = True
        self._topups = 0
        return self._fire(now, pulse_ms, REASON_FIRST_REWARD)

    # ------------------------------------------------------------------ tick
    def tick(self, task, pulse_ms: int, *, earned_fired: bool) -> List:
        """Fold one task-event frame. ``earned_fired`` = the rule's earned
        reward fired on this same frame (it wins; nothing fires here)."""
        if not self.enabled or task is None:
            return []
        valid = bool(getattr(task, "valid", False))
        at_well = bool(getattr(task, "at_well", False))
        arrived = at_well and not self._at_well
        if valid and not at_well:
            self._visit_open = False
            self._topups = 0
            self._await_new_visit = False
        self._at_well = at_well
        self._last_tick_now = task.now
        if valid and self.allowed:
            zone = getattr(getattr(task, "rat_state", None), "zone", None)
            in_hub = zone == HUB
            if not self._hub_checked:
                self._hub_checked = True
                self._need_hub_exit = in_hub
                return []
            if self._need_hub_exit and not in_hub:
                self._need_hub_exit = False
        if (self.mode == "well_arrival" and arrived and not earned_fired
                and self.can_fire()):
            return [self._first(task.now, pulse_ms)]
        return []

    # ------------------------------------------------------------- lick edge
    def on_lick(self, port: int, now: float, pulse_ms: int, *,
                earned_fired: bool) -> List:
        """A lick edge: the first reward in lick mode, or a top-up after it."""
        if not self.enabled or not self._lick.matches(port):
            return []
        if not self._at_well or self._last_tick_now is None or \
                (now - self._last_tick_now) > CONJUNCTION_FRESH_S:
            return []
        if self._last_lick_now is not None and \
                (now - self._last_lick_now) * 1000.0 < self.lick_debounce_ms:
            return []
        self._last_lick_now = now
        if earned_fired:
            return []
        if self.mode == "well_lick" and self.can_fire():
            return [self._first(now, pulse_ms)]
        if not self._visit_open or self._topups >= self.max_topups:
            return []
        if self._last_fire_now is not None and \
                (now - self._last_fire_now) * 1000.0 < self.topup_cooldown_ms:
            return []
        self._topups += 1
        return [self._fire(now, pulse_ms, REASON_FIRST_REWARD_TOPUP)]

    def status(self) -> dict:
        return {"enabled": self.enabled, "on": self.mode,
                "allowed": self.allowed, "fired": self._fired,
                "waiting_for_hub_exit": self._need_hub_exit,
                "topups": self._topups, "max_topups": self.max_topups}
