"""
shaping_limit.py - the session limit of a Rules Shaping recording (pure core).

A shaping profile in rules.json may stop the rewards of a recording after a
number of rewards or a number of minutes since Session Start, whichever comes
first (docs/decisions/0273). The rig then says so and gives only the lick
top-ups of the last reward; the first other reward is refused and the rules
stop for the rest of the recording, like the cued task after its session cap
(docs/decisions/0190). The operator still takes the rat out and presses Stop.

The profile block::

    "session_limit": {"max_rewards": 150, "max_minutes": 45}

Either side may be left out (no limit of that kind); a profile without the
block has no limit. What counts is one reward event (design §6,
docs/decisions/0308, 0309): an earned reward (``prime``) or the profile's one
free reward (``first_reward``), sent on the center port's R2 valve. Lick
top-ups (of either), operator button presses, rewards before Start, rewards
on any other port or valve, and a reward whose command was not sent (failed,
uncertain, held, stopped) do not count. The same rule counts the saved
delivery ledger (:func:`events_in_rows`).

The limit is fixed at Session Start for the whole recording: a Phase switch,
Save or Reload during the recording applies from the next one. The arithmetic
is the shared ``core/session/session_limit.py`` (docs/decisions/0264); its
"count" is called "rewards" here.

Stdlib only; the Rules tab holds one :class:`ShapingLimit` and guards it with
its own lock. Headless tests: python -m unittest tests.test_shaping_limit
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from tmaze.core.reward import deliveries as dl
from tmaze.core.reward.first_reward import REASON_FIRST_REWARD
from tmaze.core.reward.reward_volume import format_volume
from tmaze.core.session import session_limit
from tmaze.core.session.training_clock import TrainingClock

SESSION_LIMIT_KEY = "session_limit"
LIMIT_FIELDS = ("max_rewards", "max_minutes")
# The reward events the limit counts: earned and free, not top-ups (design
# §6; docs/decisions/0308), on center R2 only (owner, 2026-12-16; ADR-0309).
COUNTED_REASONS = ("prime", REASON_FIRST_REWARD)
COUNTED_PORT = dl.PORT_NAMES.index("center")
COUNTED_SOL = 1   # R2, the only valve a task reward uses
# Lick top-ups: still given after the limit, for the last reward only
# (owner, 2026-12-11).
TOPUP_REASONS = ("topup", "first_reward_topup")
# Limit-reached reasons (the ``reached["reason"]`` vocabulary).
REASON_REWARDS = "rewards"
REASON_TIME = session_limit.REASON_TIME
# The ``suppressed`` row's reason for a reward the limit stopped.
SUPPRESSED_REASON = "session_limit"
COUNTDOWN_LABEL = "cap"


@dataclass(frozen=True)
class ShapingLimitConfig:
    """A profile's limit; a side left None has no limit."""
    max_rewards: Optional[int] = None
    max_minutes: Optional[float] = None

    def as_dict(self) -> dict:
        return {"max_rewards": self.max_rewards,
                "max_minutes": self.max_minutes}

    def describe(self) -> str:
        """``150 rewards / 45 min`` (a missing side is left out)."""
        parts = []
        if self.max_rewards is not None:
            parts.append(f"{self.max_rewards} rewards")
        if self.max_minutes is not None:
            parts.append(f"{self.max_minutes:g} min")
        return " / ".join(parts)


def _whole_number(value, field: str, where: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value != int(value) or value <= 0:
        raise ValueError(f"{where}: session_limit.{field} must be a whole "
                         f"number above 0 (got {value!r})")
    return int(value)


def _minutes(value, where: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{where}: session_limit.max_minutes must be a "
                         f"number above 0 (got {value!r})")
    return float(value)


def parse_session_limit(profile: dict, name: str = "") -> Optional[ShapingLimitConfig]:
    """The profile's limit, or None when it has none. Raises ValueError with
    an operator-readable message for a block it does not understand."""
    where = f"profile {name!r}" if name else "rules.json"
    if not isinstance(profile, dict) or SESSION_LIMIT_KEY not in profile:
        return None
    block = profile.get(SESSION_LIMIT_KEY)
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ValueError(f"{where}: session_limit must be an object like "
                         '{"max_rewards": 150, "max_minutes": 45}')
    unknown = sorted(set(block) - set(LIMIT_FIELDS))
    if unknown:
        raise ValueError(f"{where}: session_limit has unknown key(s) "
                         f"{unknown}; known: {list(LIMIT_FIELDS)}")
    cfg = ShapingLimitConfig(
        max_rewards=_whole_number(block.get("max_rewards"), "max_rewards", where),
        max_minutes=_minutes(block.get("max_minutes"), where))
    if cfg.max_rewards is None and cfg.max_minutes is None:
        return None
    return cfg


def validate_profiles(profiles: dict) -> None:
    """Raise ValueError for the first profile whose limit is not understood."""
    for name, prof in (profiles or {}).items():
        parse_session_limit(prof, name)


def _parse_box(raw, kind: str):
    text = str(raw if raw is not None else "").strip()
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"session limit {kind}: not a number ({text!r})")
    if not math.isfinite(number):
        raise ValueError(f"session limit {kind}: not a number ({text!r})")
    return int(number) if kind == "max_rewards" and number == int(number) else number


def set_session_limit(profile: dict, max_rewards, max_minutes,
                      name: str = "") -> None:
    """Write the editor's two boxes into ``profile`` in place: an empty box
    removes that side, and two empty boxes remove the block (owner,
    2026-12-10). Raises ValueError (and changes nothing) for a bad value."""
    block = {}
    rewards = _parse_box(max_rewards, "max_rewards")
    minutes = _parse_box(max_minutes, "max_minutes")
    if rewards is not None:
        block["max_rewards"] = rewards
    if minutes is not None:
        block["max_minutes"] = int(minutes) if minutes == int(minutes) else minutes
    parse_session_limit({SESSION_LIMIT_KEY: block}, name)
    if block:
        profile[SESSION_LIMIT_KEY] = block
    else:
        profile.pop(SESSION_LIMIT_KEY, None)


class ShapingLimit:
    """The limit of one recording: its settings (fixed at :meth:`start`), the
    rewards counted, the record of the limit once reached, and whether the
    rules have stopped."""

    def __init__(self) -> None:
        self.cfg: Optional[ShapingLimitConfig] = None
        self.t0_mono: Optional[float] = None
        self.rewards = 0
        self.reached: Optional[dict] = None
        self.stopped = False
        self.clock: Optional[TrainingClock] = None

    def start(self, cfg: Optional[ShapingLimitConfig], t0_mono: float) -> None:
        """A new recording: fix its limit (None = no limit) and start the
        count and the training clock at ``t0_mono`` (Session Start). The
        clock subtracts pauses only (docs/decisions/0301)."""
        self.cfg = cfg
        self.t0_mono = float(t0_mono)
        self.rewards = 0
        self.reached = None
        self.stopped = False
        self.clock = TrainingClock(
            None if cfg is None else cfg.max_rewards,
            None if cfg is None else cfg.max_minutes)
        self.clock.start(self.t0_mono)

    @property
    def active(self) -> bool:
        return self.cfg is not None and self.t0_mono is not None

    def elapsed_s(self, now_mono: float) -> float:
        """Active training seconds (pauses excluded) as of ``now_mono``."""
        if self.clock is None or self.t0_mono is None:
            return 0.0
        return self.clock.check(now_mono, self.rewards).training_s

    def pause(self, now_mono: float, cause: str = "operator") -> None:
        if self.clock is not None:
            self.clock.pause(now_mono, cause)

    def resume(self, now_mono: float) -> None:
        if self.clock is not None:
            self.clock.resume(now_mono)

    def paused_s(self, now_mono: float) -> float:
        if self.clock is None or self.t0_mono is None:
            return 0.0
        return self.clock.check(now_mono, self.rewards).paused_s

    @property
    def paused(self) -> bool:
        return self.clock is not None and self.clock.is_paused

    def stop(self, now_mono: float) -> None:
        """End the clock at Stop (closes any open pause)."""
        if self.clock is not None:
            self.clock.stop(now_mono, self.rewards)

    def clock_record(self, now_mono: float) -> Optional[dict]:
        """The saved ``training_clock`` block, or None before Start."""
        return None if self.clock is None else self.clock.record(
            self.rewards, now_mono)

    def refuses(self, reason: str) -> bool:
        """Whether a reward of ``reason`` may not be sent. Before the limit:
        never. After it, a lick top-up still goes (it belongs to the last
        reward given), until the first other reward, which is refused and
        stops the rules; after that every reward is refused."""
        if self.reached is None:
            return False
        if not self.stopped and reason in TOPUP_REASONS:
            return False
        self.stopped = True
        return True

    def note_reward(self, reason: str, port: int, sol: int = COUNTED_SOL) -> bool:
        """A reward of ``reason`` was sent on ``port``/``sol``; True when it
        counts (:func:`counts`)."""
        if not self.active or not counts(reason, port, sol):
            return False
        self.rewards += 1
        return True

    def check(self, now_mono: float, iso: str = "") -> Optional[dict]:
        """Evaluate the limit now. Returns the record the first time it is
        reached (so the caller writes one note), else None."""
        if not self.active or self.reached is not None:
            return None
        st = self.clock.check(now_mono, self.rewards)
        if not st.expired:
            return None
        reason = (REASON_REWARDS if st.expired_reason == session_limit.REASON_COUNT
                  else st.expired_reason)
        elapsed = st.training_s
        self.reached = {
            "reason": reason, "iso": iso, "rewards": int(self.rewards),
            "elapsed_s": round(elapsed, 1),
            "max_rewards": self.cfg.max_rewards,
            "max_minutes": self.cfg.max_minutes,
        }
        return dict(self.reached)

    def countdown(self, now_mono: float) -> str:
        """The live readout, e.g. ``cap: 87/150 · 22:10/45:00``; "" with no
        limit."""
        if not self.active:
            return ""
        text = session_limit.format_countdown(
            COUNTDOWN_LABEL, self.rewards, self.cfg.max_rewards,
            self.elapsed_s(now_mono), self.cfg.max_minutes)
        paused = self.paused_s(now_mono)
        if paused > 0:
            text += f" \u00b7 paused {session_limit.mmss(paused)}"
        return text

    def summary_block(self) -> Optional[dict]:
        """The summary's ``session_limit`` block, or None with no limit."""
        if not self.active:
            return None
        block = self.cfg.as_dict()
        block["rewards"] = int(self.rewards)
        block["reached"] = dict(self.reached) if self.reached else None
        return block


def counts(reason: str, port, sol=COUNTED_SOL) -> bool:
    """Whether a SENT task reward of ``reason`` on ``port``/``sol`` is one
    reward event for the limit."""
    try:
        return (reason in COUNTED_REASONS and int(port) == COUNTED_PORT
                and int(sol) == COUNTED_SOL)
    except (TypeError, ValueError):
        return False


def events_in_rows(rows) -> int:
    """The limit's count over saved delivery-ledger rows (parsed CSV dicts):
    sent task rows that :func:`counts`."""
    n = 0
    for r in rows or ():
        cell = {k: str(r.get(k, "")).strip() for k in
                ("source", "reason", "port", "sol", "outcome")}
        if cell["source"] == dl.SOURCE_TASK and cell["outcome"] == dl.SENT \
                and counts(cell["reason"], cell["port"], cell["sol"]):
            n += 1
    return n


def limit_text(reached: dict) -> str:
    """``150 rewards`` or ``45:00 min``: the side that fired."""
    if reached.get("reason") == REASON_REWARDS:
        return f"{reached.get('max_rewards')} rewards"
    return f"{session_limit.mmss(float(reached.get('max_minutes') or 0) * 60.0)} min"


def reached_note_text(reached: dict, earned_ul: float) -> str:
    """The session note, in the words of the cued task's cap note."""
    return (f"session cap reached ({limit_text(reached)}): "
            f"{reached.get('rewards')} rewards in "
            f"{session_limit.mmss(float(reached.get('elapsed_s') or 0))} - "
            f"earned {format_volume(max(0.0, float(earned_ul)))} - "
            "remove rat, Stop session")
