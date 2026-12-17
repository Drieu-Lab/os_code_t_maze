"""
reward_accounting.py - reward events and delivered volume from the delivery
ledger (pure core; docs/decisions/0308).

Design §7 separates three things that were counted in several places:

- **Event:** one task-granted reward opportunity: an earned reward (Rules
  ``prime``, Phase 3 ``phase3_prime``) or the shaping profile's one free
  reward (``first_reward``). Its lick top-ups belong to it and are not
  events; manual presses are never events.
- **Delivery:** one valve command that was written in full (``sent``).
- **Volume:** the estimated volume of each delivery, counted once, from the
  valve grid and calibration frozen at Start (the ledger's ``ul`` cell).

An earned or free reward is an event only when its command was **sent**
(owner, 2026-12-16): a failed, uncertain, backstop-held or stopped grant is
not an event, for the shaping limit or for the earned count the benchmark
uses. Rewards the limit refused, or that came during Pause, never reach the
ledger. Earning is read from the task's own request rows, never from echoes
or licks. In Phase 3 the session cap counts scored trials
(``core/phase3/session_cap.py``), not these events.

Each reward-valve command falls in exactly one delivery class:

- ``supported`` - sent on a calibrated valve; its ``ul`` counts as water.
  A missing or ambiguous firmware echo is tallied but does not change this
  (ADR-0307: an echo is evidence the board commanded the valve, not proof
  of drinking, and either echo line can be dropped).
- ``unknown_volume`` - sent on an uncalibrated valve (R1/R3, or an R2 that
  is undeclared or unmeasured): a delivery with no volume estimate.
- ``uncertain`` - the write failed part-way, so the valve may have opened.
  Never water and never a confirmed delivery; ``uncertain_ul`` is the most
  it could have been when that valve is calibrated.
- ``not_delivered`` - failed, stopped or backstop: no valve opened.
- ``in_progress`` - the write had not returned when the rows were read.

Drain and rinse commands are counted apart and are never water. A row this
module cannot read is counted in ``unreadable`` and adds nothing.

Stdlib only. Headless tests: python -m unittest tests.test_reward_accounting
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple

from tmaze.core.reward import deliveries as dl
from tmaze.core.reward.first_reward import REASON_FIRST_REWARD
from tmaze.core.timeutil import receipt_iso

EARNED_REASONS = ("prime", "phase3_prime")
FREE_REASONS = (REASON_FIRST_REWARD,)
TOPUP_REASONS = dl.TOPUP_REASONS

SUPPORTED = "supported"
UNKNOWN_VOLUME = "unknown_volume"
UNCERTAIN = "uncertain"
NOT_DELIVERED = "not_delivered"
IN_PROGRESS = "in_progress"


@dataclass
class SourceTotals:
    """The reward-valve commands of one source (task or manual)."""
    supported: int = 0
    supported_ul: float = 0.0
    unknown_volume: int = 0
    uncertain: int = 0
    uncertain_ul: float = 0.0
    not_delivered: int = 0
    in_progress: int = 0
    # Firmware echo of sent and uncertain commands: ack value -> count.
    acks: Dict[str, int] = field(default_factory=dict)
    # Supported volume per (port name, liquid token).
    supported_ul_by_liquid: Dict[Tuple[str, str], float] = field(default_factory=dict)

    @property
    def deliveries(self) -> int:
        """Valve commands written in full, with or without a volume."""
        return self.supported + self.unknown_volume

    def _add(self, other: "SourceTotals") -> None:
        self.supported += other.supported
        self.supported_ul += other.supported_ul
        self.unknown_volume += other.unknown_volume
        self.uncertain += other.uncertain
        self.uncertain_ul += other.uncertain_ul
        self.not_delivered += other.not_delivered
        self.in_progress += other.in_progress
        for k, n in other.acks.items():
            self.acks[k] = self.acks.get(k, 0) + n
        for k, ul in other.supported_ul_by_liquid.items():
            self.supported_ul_by_liquid[k] = self.supported_ul_by_liquid.get(k, 0.0) + ul


@dataclass
class RewardAccount:
    """Events and deliveries of one session's ledger (see module docstring)."""
    earned: int = 0
    free: int = 0
    task: SourceTotals = field(default_factory=SourceTotals)
    manual: SourceTotals = field(default_factory=SourceTotals)
    drain_rinse: int = 0
    unreadable: int = 0
    # Task reasons this module does not know: not counted as events.
    unknown_reasons: List[str] = field(default_factory=list)
    # Send time (epoch s) of each earned event, None when unreadable; the
    # benchmark window places them on training time (docs/decisions/0310).
    earned_walls: List[Optional[float]] = field(default_factory=list)
    # Earned grants whose command failed, was uncertain, held or stopped.
    earned_not_sent: int = 0

    @property
    def reward_events(self) -> int:
        """Earned + free on any port (design §6). A Rules Shaping limit
        counts only those on the center port's R2 valve
        (``shaping_limit.counts``, docs/decisions/0309)."""
        return self.earned + self.free

    @property
    def combined(self) -> SourceTotals:
        out = SourceTotals()
        out._add(self.task)
        out._add(self.manual)
        return out


@dataclass(frozen=True)
class _Row:
    source: str
    reason: str
    port: int
    sol: int
    outcome: str
    ack: str
    ul: Optional[float]
    liquid: str
    wall: Optional[float] = None


def _wall(iso) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(iso).strip()).timestamp()
    except (TypeError, ValueError):
        return None


def _read(row) -> Optional[_Row]:
    """One ledger row, from a ``deliveries.Delivery`` or a parsed CSV dict."""
    try:
        if isinstance(row, dl.Delivery):
            return _Row(row.source, row.reason, int(row.port), int(row.sol),
                        row.outcome or "", row.ack or "",
                        None if row.ul is None or not row.calibrated else float(row.ul),
                        row.liquid or "",
                        # As saved (ms), so live and saved ledgers agree.
                        None if row.wall is None else _wall(receipt_iso(row.wall)))
        ul_text = str(row.get("ul") or "").strip()
        calibrated = str(row.get("calibrated") or "").strip() == "1"
        return _Row(str(row.get("source") or "").strip(),
                    str(row.get("reason") or "").strip(),
                    int(str(row.get("port")).strip()), int(str(row.get("sol")).strip()),
                    str(row.get("outcome") or "").strip(),
                    str(row.get("ack") or "").strip(),
                    float(ul_text) if ul_text and calibrated else None,
                    str(row.get("liquid") or "").strip(),
                    _wall(row.get("host_iso")))
    except (AttributeError, TypeError, ValueError):
        return None


def delivery_class(outcome: str, ul: Optional[float]) -> Optional[str]:
    """The delivery class of one reward-valve command, None if ``outcome``
    is not a ledger outcome."""
    if outcome == dl.SENT:
        return SUPPORTED if ul is not None else UNKNOWN_VOLUME
    if outcome == dl.UNCERTAIN:
        return UNCERTAIN
    if outcome in (dl.FAILED, dl.STOPPED, dl.BACKSTOP):
        return NOT_DELIVERED
    if outcome == "":
        return IN_PROGRESS
    return None


def account(rows: Optional[Iterable]) -> Optional[RewardAccount]:
    """Classify a session's ledger rows. ``None`` (no ledger, e.g. a bundle
    before format 11) gives ``None``: unavailable, not zero."""
    if rows is None:
        return None
    out = RewardAccount()
    for raw in rows:
        r = _read(raw)
        if r is None or r.source not in (dl.SOURCE_TASK, dl.SOURCE_MANUAL):
            out.unreadable += 1
            continue
        if not dl.is_reward_valve(r.sol):
            out.drain_rinse += 1
            continue
        kind = delivery_class(r.outcome, r.ul)
        if kind is None:
            out.unreadable += 1
            continue
        if r.source == dl.SOURCE_TASK:
            _count_event(out, r)
        _count_delivery(out.task if r.source == dl.SOURCE_TASK else out.manual, r, kind)
    return out


def _count_event(out: RewardAccount, r: _Row) -> None:
    if r.reason in EARNED_REASONS:
        if r.outcome == dl.SENT:
            out.earned += 1
            out.earned_walls.append(r.wall)
        elif r.outcome in (dl.UNCERTAIN, dl.FAILED, dl.STOPPED, dl.BACKSTOP):
            out.earned_not_sent += 1
    elif r.reason in FREE_REASONS:
        if r.outcome == dl.SENT:
            out.free += 1
    elif r.reason not in TOPUP_REASONS and r.reason not in out.unknown_reasons:
        out.unknown_reasons.append(r.reason)


def _count_delivery(t: SourceTotals, r: _Row, kind: str) -> None:
    if kind == SUPPORTED:
        t.supported += 1
        t.supported_ul += r.ul
        key = (dl.PORT_NAMES[r.port] if 0 <= r.port < len(dl.PORT_NAMES)
               else f"port{r.port}", r.liquid)
        t.supported_ul_by_liquid[key] = t.supported_ul_by_liquid.get(key, 0.0) + r.ul
    elif kind == UNKNOWN_VOLUME:
        t.unknown_volume += 1
    elif kind == UNCERTAIN:
        t.uncertain += 1
        t.uncertain_ul += r.ul or 0.0
    elif kind == NOT_DELIVERED:
        t.not_delivered += 1
    else:
        t.in_progress += 1
    if kind in (SUPPORTED, UNKNOWN_VOLUME, UNCERTAIN) and r.ack:
        t.acks[r.ack] = t.acks.get(r.ack, 0) + 1
