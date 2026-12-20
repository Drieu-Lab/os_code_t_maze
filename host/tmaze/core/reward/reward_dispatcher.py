"""
reward_dispatcher.py - one shared seam for dispensing reward on the host.

Both host task controllers - the Rules engine (rules_view.py) and the host-owned
Phase 3 (phase3_controller.py) - deliver reward at the central well by sending a
bare ``R<port>1,<ms>`` command to the firmware. They used to do so through two
unrelated paths: the Rules engine enforced a global minimum-interval rate
backstop (and paired each fire with a log record) inside its pure core, while
Phase 3 fired directly with no backstop and its own logging. So the anti-spam
guarantee and the reward record differed between the two task modes for no
principled reason. See docs/decisions/0054 (and FW-0019).

This module is that single seam. ``RewardDispatcher.fire`` is the ONE place a
reward is gated (a global rate backstop), recorded (reason + port + pulse +
calibrated volume for the active reward liquid; ADR-0019, ADR-0091), and sent
(``R<port>1,<ms>`` - unchanged on-wire), so a fire is handled identically
whichever task drove it. It owns no log file:
``fire`` RETURNS an immutable ``RewardRecord`` and each controller persists it
into its own data file (the Rules track-log vs the Phase 3 session file), so the
record shape is shared while each mode keeps its own file.

One shared instance is injected into both controllers (task_view.py), so the
backstop and volume accounting are truly rig-global and survive a task-tab
switch. Because the two controllers run their own ADR-0043 actuation threads (and
the Rules tab may also fire from the Tk poll in its no-pipeline fallback),
``fire`` takes a lock; fires are rare (a few per second at most), so the lock is
off the hot path in practice.

Pure-ish core: stdlib only, no Tk/serial/OpenCV imports. The serial ``send`` and
the monotonic ``clock`` are injected, so this is headless-testable (see
test_reward_dispatcher.py).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from tmaze.core.reward.reward_calibration import TASK_SOL, normalize_liquid
from tmaze.core.reward.reward_volume import DEFAULT_REWARD_LIQUID, reward_volume_ul

# Default global minimum interval (ms) between two accepted reward fires,
# regardless of which task drove them - a last-resort guard against runaway
# firing. Matches the historical rules-engine default
# (EngineDefaults.global_min_interval_ms) so behavior is unchanged. Each task
# passes its own configured value per fire (docs/decisions/0054, 0243).
DEFAULT_GLOBAL_MIN_INTERVAL_MS = 500


class RewardCancelled(Exception):
    """Stop refused a reward at the broker hand-off, before any write."""


# A reward command that did not reach the wire, worded once for both task tabs
# (docs/decisions/0238, 0255, 0268): the session note, the error-badge text and
# the status-line counter.
def send_failed_note_text(reason: str, port: int, ms: int) -> str:
    return (f"Reward {reason} send failed (not on the wire) - "
            f"R{port}{TASK_SOL},{ms} not delivered, no water counted")


def send_failed_badge_text(reason: str, port: int, ms: int, *,
                           uncertain: bool = False) -> str:
    if uncertain:
        return (f"R{port}{TASK_SOL},{ms} ({reason}) write failed part-way - valve may have "
                "opened, not retried, no water counted")
    return f"R{port}{TASK_SOL},{ms} ({reason}) not sent - no water counted"


def send_fail_count_text(count: int) -> str:
    """``send_fail:N`` for a status line, or "" when nothing failed."""
    return f"send_fail:{count}" if count else ""


@dataclass(frozen=True)
class RewardRecord:
    """Immutable outcome of one ``RewardDispatcher.fire`` call.

    ``fired`` is True when the pulse was actually sent; when False the fire did
    NOT reach the wire and ``suppressed_reason`` says why - ``"stopped"``
    (permission withdrawn), ``"global_backstop"`` (rate limit) or ``"send_failed"``
    (the serial send raised, so no reward was delivered; ADR-0122). ``volume_ul``
    is the calibrated dispensed volume for a fired pulse (0.0 when not fired).
    ``reason`` / ``rule_id`` describe what asked for the reward (e.g.
    "prime"/"topup" from a rule, "phase3_reward" from the Phase 3 scorer), so
    both modes log the same shape.
    """
    fired: bool
    reason: str
    rule_id: str
    port: int
    pulse_ms: int
    volume_ul: float = 0.0
    suppressed_reason: Optional[str] = None
    # Wall time the command was written to the broker socket (after any wait
    # for it), when the sender can say; None otherwise. It lets a task order a
    # lick against the reward it could actually have collected (ADR-0303).
    sent_wall: Optional[float] = None
    sent_mono: Optional[float] = None   # the same instant, monotonic clock
    # Row number in the recording's delivery ledger (docs/decisions/0307).
    delivery: Optional[int] = None


# The write failed part-way: the valve may have opened, so the request is
# spent and never retried, but no water is counted (docs/decisions/0307).
SEND_UNCERTAIN = "send_uncertain"


def send_uncertain_note_text(reason: str, port: int, ms: int) -> str:
    return (f"Reward {reason} send uncertain (write failed part-way) - "
            f"R{port}{TASK_SOL},{ms} may have opened the valve; not retried, no water counted")


class RewardDispatcher:
    """Gate + record + send for every host reward fire (see module docstring)."""

    def __init__(self, send: Optional[Callable[[str], None]],
                 *, min_interval_ms: int = DEFAULT_GLOBAL_MIN_INTERVAL_MS,
                 active_liquid: str = DEFAULT_REWARD_LIQUID,
                 clock: Callable[[], float] = time.monotonic,
                 send_stamp: Optional[Callable[[], Optional[float]]] = None,
                 send_mono_stamp: Optional[Callable[[], Optional[float]]] = None,
                 send_uncertain: Optional[Callable[[], bool]] = None) -> None:
        self._send = send
        self._send_uncertain = send_uncertain
        # The recording's delivery ledger (deliveries.DeliveryLedger), set by
        # the session from Start to Stop; None between recordings.
        self._ledger = None
        self._send_stamp = send_stamp
        self._send_mono_stamp = send_mono_stamp
        self._min_interval_ms = int(min_interval_ms)
        self._active_liquid = normalize_liquid(active_liquid)
        self._clock = clock
        self._last_fire_now: Optional[float] = None
        self._lock = threading.Lock()

    def set_min_interval_ms(self, ms: int) -> None:
        """Reconfigure the global backstop interval (e.g. from rules.json's
        ``global_min_interval_ms`` when the Rules engine (re)builds)."""
        with self._lock:
            self._min_interval_ms = int(ms)

    @property
    def min_interval_ms(self) -> int:
        return self._min_interval_ms

    def set_active_liquid(self, liquid: str) -> None:
        """Set the reward liquid currently in the line, so each fire is scored
        against the matching calibration curve (ADR-0091). Driven by center
        R2's declared liquid (ADR-0306); normalized to a canonical token."""
        with self._lock:
            self._active_liquid = normalize_liquid(liquid)

    @property
    def active_liquid(self) -> str:
        return self._active_liquid

    def set_ledger(self, ledger) -> None:
        """Bind (Start) or release (Stop) the recording's delivery ledger."""
        with self._lock:
            self._ledger = ledger

    @property
    def ledger(self):
        return self._ledger

    def manual(self, port: int, sol: int, ms: int, *, send: Callable[..., bool],
               may_send: Callable[[], bool],
               uncertain: Optional[Callable[[], bool]] = None, ref: str = ""):
        """Send one operator Solenoid-test press and record it in the ledger.

        Manual presses are not rate limited. ``send(cmd, may_send=...)`` is
        the rig client's send; ``may_send`` is rechecked under the socket lock.
        Returns ``(outcome, row)`` with outcome ``sent`` / ``uncertain`` /
        ``failed`` / ``stopped``; ``row`` is None without a ledger."""
        from tmaze.core.reward import deliveries as dl
        cmd = f"R{int(port)}{int(sol)},{int(ms)}"
        with self._lock:
            ledger = self._ledger
            if not may_send():
                if ledger is not None:
                    ledger.held(source=dl.SOURCE_MANUAL, reason="manual", rule_id="",
                                port=port, sol=sol, ms=ms, outcome=dl.STOPPED, ref=ref)
                return dl.STOPPED, None
            row = (ledger.open(source=dl.SOURCE_MANUAL, reason="manual", rule_id="",
                               port=port, sol=sol, ms=ms, ref=ref)
                   if ledger is not None else None)
            try:
                ok = bool(send(cmd, may_send=may_send))
            except Exception:
                ok = False
            if ok:
                outcome = dl.SENT
            elif uncertain is not None and _ask(uncertain):
                outcome = dl.UNCERTAIN
            elif not _ask(may_send):
                outcome = dl.STOPPED
            else:
                outcome = dl.FAILED
            if row is not None:
                ledger.close(row, outcome, self._stamp(self._send_stamp))
            return outcome, row

    @staticmethod
    def _stamp(fn):
        try:
            return fn() if fn else None
        except Exception:
            return None

    def fire(self, port: int, ms: int, *, reason: str, rule_id: str,
             min_interval_ms: Optional[int] = None,
             may_send: Optional[Callable[[], bool]] = None,
             on_ack: Optional[Callable] = None) -> RewardRecord:
        """Dispense one reward pulse, subject to the global rate backstop.

        ``min_interval_ms`` is the calling task's own backstop; ``None`` uses
        the instance value. Each task passes its own setting (Rules from
        rules.json, Phase 3 from phase3.json) so neither silently sets the
        other's; the last-fire timer stays shared (docs/decisions/0243).

        Returns a :class:`RewardRecord`. If the last accepted fire was less than
        that interval ago, the fire is suppressed (nothing is sent) and the
        record has ``fired=False`` + ``suppressed_reason="global_backstop"``.
        ``may_send``, when provided, checks the task still permits the send.
        Otherwise ``R<port>1,<ms>`` is sent; on a successful send the timer
        advances and the record carries the calibrated ``volume_ul`` (ADR-0019):
        during a recording the ledger row's frozen volume, 0.0 for an
        uncalibrated valve (docs/decisions/0309).
        If the send itself raises (serial hiccup), NO reward was delivered, so
        the record is ``fired=False`` + ``suppressed_reason="send_failed"`` and
        the backstop timer is NOT advanced (so accounting stays truthful and an
        immediate retry isn't blocked; ADR-0122). A write that failed part-way
        may have opened the valve: ``suppressed_reason="send_uncertain"``, the
        timer IS advanced and the caller must not retry (ADR-0307).

        During a recording every outcome is also a ledger row; ``on_ack`` is
        called with that row when the firmware echo is credited to it.
        """
        from tmaze.core.reward import deliveries as dl
        port = int(port)
        ms = int(ms)
        with self._lock:
            ledger = self._ledger
            gap_ms = (self._min_interval_ms if min_interval_ms is None
                      else int(min_interval_ms))
            now = self._clock()

            def held(outcome, why):
                row = (ledger.held(source=dl.SOURCE_TASK, reason=reason,
                                   rule_id=rule_id, port=port, sol=TASK_SOL, ms=ms,
                                   outcome=outcome)
                       if ledger is not None else None)
                return RewardRecord(
                    fired=False, reason=reason, rule_id=rule_id, port=port,
                    pulse_ms=ms, volume_ul=0.0, suppressed_reason=why,
                    delivery=row.delivery if row is not None else None)

            if self._last_fire_now is not None and \
                    (now - self._last_fire_now) * 1000.0 < gap_ms:
                return held(dl.BACKSTOP, "global_backstop")
            # Stop can overtake work waiting for this lock. Check at the
            # last hand-off, not just on entry to the task (ADR-0287).
            if may_send is not None and not may_send():
                return held(dl.STOPPED, "stopped")
            row = (ledger.open(source=dl.SOURCE_TASK, reason=reason, rule_id=rule_id,
                               port=port, sol=TASK_SOL, ms=ms, on_ack=on_ack)
                   if ledger is not None else None)
            delivery = row.delivery if row is not None else None
            # Send BEFORE advancing the timer so a failed send neither counts as
            # a delivered reward nor blocks the next attempt (ADR-0122).
            failure = self._send_failure(f"R{port}{TASK_SOL},{ms}")
            sent_wall = self._stamp(self._send_stamp)
            sent_mono = self._stamp(self._send_mono_stamp)
            if failure:
                if failure == SEND_UNCERTAIN:
                    self._last_fire_now = now
                if row is not None:
                    ledger.close(row, {"stopped": dl.STOPPED,
                                       SEND_UNCERTAIN: dl.UNCERTAIN}.get(
                                           failure, dl.FAILED), sent_wall)
                return RewardRecord(
                    fired=False, reason=reason, rule_id=rule_id, port=port,
                    pulse_ms=ms, volume_ul=0.0, suppressed_reason=failure,
                    delivery=delivery)
            self._last_fire_now = now
            if row is not None:
                ledger.close(row, dl.SENT, sent_wall)
                # The ledger's frozen volume; an uncalibrated valve adds none
                # (docs/decisions/0309).
                volume = row.ul if row.calibrated and row.ul is not None else 0.0
            else:
                volume = reward_volume_ul(ms, port=port, liquid=self._active_liquid)
            return RewardRecord(
                fired=True, reason=reason, rule_id=rule_id, port=port,
                pulse_ms=ms,
                volume_ul=volume,
                suppressed_reason=None, sent_wall=sent_wall,
                sent_mono=sent_mono, delivery=delivery)

    def _send_failure(self, cmd: str) -> Optional[str]:
        """Send once and return the reason if unsuccessful. Only the final
        permission check knows a write was cancelled. Checking again *after*
        a socket error would hide an attempted send that overlapped Stop.
        Keep headless and fire-and-forget sends successful (ADR-0122/0238)."""
        if self._send is None:
            return None
        try:
            result = self._send(cmd)
        except RewardCancelled:
            return "stopped"
        except Exception:
            return "send_failed"
        if result is False:
            return SEND_UNCERTAIN if _ask(self._send_uncertain) else "send_failed"
        return None


def _ask(fn) -> bool:
    try:
        return bool(fn()) if fn is not None else False
    except Exception:
        return False
