"""
test_reward_dispatcher.py - headless tests for the shared reward seam.

Drives reward_dispatcher.RewardDispatcher with an injected fake ``send`` (records
the wire commands) and a fake ``clock`` (so the rate backstop is deterministic,
no sleeps). Covers the global rate backstop (one fire through, the next dropped
until the interval elapses), the unchanged on-wire ``R<port>1,<ms>`` framing, the
calibrated volume in the record, ``set_min_interval_ms``, and the FW-0019
acceptance that a Phase-3 reward is rate-limited and recorded identically to a
rules reward. See docs/decisions/0054.

Run from host/:  python -m unittest test_reward_dispatcher
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from dataclasses import replace

from tmaze.core.reward import reward_volume as rv
from tmaze.core.reward.reward_calibration import (
    DEFAULT_REWARD_LIQUID, CalibrationPoint, write_points,
)
from tmaze.core.reward.reward_dispatcher import (
    DEFAULT_GLOBAL_MIN_INTERVAL_MS, RewardDispatcher, RewardRecord,
    send_fail_count_text, send_failed_badge_text, send_failed_note_text,
)
from tmaze.core.reward.reward_volume import reward_volume_ul


class _Clock:
    """A manually advanced monotonic clock (seconds)."""

    def __init__(self, t: float = 0.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def make(min_interval_ms: int = 500):
    sent: list = []
    clock = _Clock()
    disp = RewardDispatcher(sent.append, min_interval_ms=min_interval_ms,
                            clock=clock)
    return disp, sent, clock


class TestBackstop(unittest.TestCase):
    def test_stop_at_last_check_skips_send_without_advancing_timer(self):
        disp, sent, _clock = make()
        rec = disp.fire(2, 300, reason="prime", rule_id="center",
                        may_send=lambda: False)
        self.assertFalse(rec.fired)
        self.assertEqual(rec.suppressed_reason, "stopped")
        self.assertEqual(rec.volume_ul, 0)
        self.assertEqual(sent, [])
        self.assertTrue(disp.fire(2, 300, reason="prime", rule_id="center").fired)

    def test_first_fire_sends_and_records_volume(self):
        disp, sent, _clock = make()
        rec = disp.fire(2, 300, reason="prime", rule_id="center")
        self.assertTrue(rec.fired)
        self.assertIsNone(rec.suppressed_reason)
        self.assertEqual(sent, ["R21,300"])            # on-wire framing unchanged
        self.assertEqual(rec.port, 2)
        self.assertEqual(rec.pulse_ms, 300)
        self.assertAlmostEqual(
            rec.volume_ul,
            reward_volume_ul(300, port=2, liquid=DEFAULT_REWARD_LIQUID))
        self.assertGreater(rec.volume_ul, 0.0)

    def test_second_fire_within_interval_is_suppressed(self):
        disp, sent, clock = make(min_interval_ms=500)
        disp.fire(2, 300, reason="prime", rule_id="center")
        clock.advance(0.2)                             # 200 ms < 500 ms
        rec = disp.fire(2, 300, reason="topup", rule_id="center")
        self.assertFalse(rec.fired)
        self.assertEqual(rec.suppressed_reason, "global_backstop")
        self.assertEqual(rec.volume_ul, 0.0)
        self.assertEqual(sent, ["R21,300"])            # nothing new reached the wire

    def test_fire_after_interval_fires_again(self):
        disp, sent, clock = make(min_interval_ms=500)
        disp.fire(2, 300, reason="prime", rule_id="center")
        clock.advance(0.6)                             # 600 ms > 500 ms
        rec = disp.fire(2, 300, reason="topup", rule_id="center")
        self.assertTrue(rec.fired)
        self.assertEqual(sent, ["R21,300", "R21,300"])

    def test_zero_interval_never_suppresses(self):
        disp, sent, _clock = make(min_interval_ms=0)
        for _ in range(3):
            self.assertTrue(disp.fire(2, 300, reason="prime", rule_id="r").fired)
        self.assertEqual(len(sent), 3)

    def test_default_interval_matches_legacy(self):
        disp = RewardDispatcher(lambda _cmd: None)
        self.assertEqual(disp.min_interval_ms, DEFAULT_GLOBAL_MIN_INTERVAL_MS)

    def test_set_min_interval_ms(self):
        disp, sent, clock = make(min_interval_ms=500)
        disp.set_min_interval_ms(100)
        disp.fire(2, 300, reason="prime", rule_id="center")
        clock.advance(0.2)                             # 200 ms > 100 ms now
        self.assertTrue(disp.fire(2, 300, reason="topup", rule_id="center").fired)

    def test_per_call_interval_overrides_the_instance_value(self):
        # Phase 3 passes its own phase3.json gap with each fire, so the Rules
        # tab's setting no longer decides Phase 3's (ADR-0243); the last-fire
        # time stays shared.
        disp, sent, clock = make(min_interval_ms=1000)
        disp.fire(2, 300, reason="prime", rule_id="phase3", min_interval_ms=100)
        clock.advance(0.2)
        self.assertTrue(disp.fire(2, 300, reason="topup", rule_id="phase3",
                                  min_interval_ms=100).fired)
        clock.advance(0.2)                             # 200 ms < Rules' 1000 ms
        self.assertFalse(disp.fire(2, 300, reason="r", rule_id="rules").fired)

    def test_send_failure_reports_not_fired_and_does_not_advance(self):
        # A serial hiccup means NO reward was delivered, so the record must say
        # so (fired=False, suppressed_reason="send_failed") rather than counting
        # a phantom reward. The backstop timer must NOT advance, so the very next
        # attempt is free to retry. (ADR-0122)
        clock = _Clock()

        def boom(_cmd):
            raise RuntimeError("serial down")

        disp = RewardDispatcher(boom, min_interval_ms=500, clock=clock)
        rec = disp.fire(2, 300, reason="prime", rule_id="center")
        self.assertFalse(rec.fired)
        self.assertEqual(rec.suppressed_reason, "send_failed")
        self.assertEqual(rec.volume_ul, 0.0)
        # No time has passed, yet a retry is allowed (timer never advanced).
        self.assertFalse(disp.fire(2, 300, reason="topup", rule_id="center").fired)

    def test_recovered_send_after_failure_fires_normally(self):
        # Once the serial link recovers, the next fire delivers and is recorded
        # as a real reward - the earlier failure left no stale backstop state.
        state = {"ok": False}
        sent: list = []
        clock = _Clock()

        def flaky(cmd):
            if not state["ok"]:
                raise RuntimeError("serial down")
            sent.append(cmd)

        disp = RewardDispatcher(flaky, min_interval_ms=500, clock=clock)
        self.assertFalse(disp.fire(2, 300, reason="prime", rule_id="center").fired)
        state["ok"] = True
        rec = disp.fire(2, 300, reason="prime", rule_id="center")
        self.assertTrue(rec.fired)
        self.assertGreater(rec.volume_ul, 0.0)
        self.assertEqual(sent, ["R21,300"])
        # And now the backstop is armed again: an immediate second fire drops.
        clock.advance(0.2)
        self.assertFalse(disp.fire(2, 300, reason="topup", rule_id="center").fired)

    def test_send_returning_false_reports_not_fired(self):
        # RigClient.send never raises on a dropped broker socket - it returns
        # False. That must count as "no reward delivered" exactly like a raise:
        # fired=False, 0 uL, and the backstop timer not advanced (ADR-0238).
        clock = _Clock()
        disp = RewardDispatcher(lambda _cmd: False, min_interval_ms=500,
                                clock=clock)
        rec = disp.fire(2, 300, reason="prime", rule_id="center")
        self.assertFalse(rec.fired)
        self.assertEqual(rec.suppressed_reason, "send_failed")
        self.assertEqual(rec.volume_ul, 0.0)
        self.assertEqual(
            disp.fire(2, 300, reason="prime", rule_id="center").suppressed_reason,
            "send_failed")

    def test_send_returning_none_counts_as_fired(self):
        # A fire-and-forget send (returns None, e.g. list.append) is delivered.
        disp = RewardDispatcher(lambda _cmd: None, min_interval_ms=0)
        self.assertTrue(disp.fire(2, 300, reason="prime", rule_id="c").fired)

    def test_send_returning_true_counts_as_fired(self):
        disp = RewardDispatcher(lambda _cmd: True, min_interval_ms=0)
        self.assertTrue(disp.fire(2, 300, reason="prime", rule_id="c").fired)


class TestRulesAndPhase3Parity(unittest.TestCase):
    """FW-0019: a Phase 3 reward is rate-limited and recorded identically to a
    rules reward, because both flow through the ONE shared dispatcher."""

    def test_phase3_reward_rate_limited_like_a_rules_reward(self):
        disp, sent, clock = make(min_interval_ms=500)
        # A rules reward fires; a Phase 3 reward 200 ms later hits the SAME
        # backstop and is dropped, exactly as a second rules reward would be.
        rules_rec = disp.fire(2, 300, reason="prime", rule_id="center")
        clock.advance(0.2)
        phase3_rec = disp.fire(2, 300, reason="phase3_reward", rule_id="phase3")
        self.assertTrue(rules_rec.fired)
        self.assertFalse(phase3_rec.fired)
        self.assertEqual(phase3_rec.suppressed_reason, "global_backstop")
        self.assertEqual(sent, ["R21,300"])

    def test_records_identical_except_reason_and_rule_id(self):
        # Same port/pulse -> identical record fields apart from what asked for it.
        disp_a, _sa, _ca = make(min_interval_ms=0)
        disp_b, _sb, _cb = make(min_interval_ms=0)
        rules_rec = disp_a.fire(2, 300, reason="prime", rule_id="center")
        phase3_rec = disp_b.fire(2, 300, reason="phase3_reward", rule_id="phase3")
        # Normalize the fields that legitimately differ, then compare the rest.
        norm_a = replace(rules_rec, reason="", rule_id="")
        norm_b = replace(phase3_rec, reason="", rule_id="")
        self.assertEqual(norm_a, norm_b)
        self.assertIsInstance(rules_rec, RewardRecord)


class TestActiveLiquid(unittest.TestCase):
    """ADR-0091: each fire is scored against the dispatcher's active liquid, so
    switching liquids (from the Session panel) picks the matching curve."""

    def test_default_active_liquid(self):
        disp = RewardDispatcher(lambda _cmd: None)
        self.assertEqual(disp.active_liquid, DEFAULT_REWARD_LIQUID)

    def test_set_active_liquid_normalizes(self):
        disp = RewardDispatcher(lambda _cmd: None)
        disp.set_active_liquid("10% sucrose")
        self.assertEqual(disp.active_liquid, "sucrose_10pct")
        disp.set_active_liquid("H2O")
        self.assertEqual(disp.active_liquid, "water")

    def test_fire_uses_active_liquid_curve(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "cal.csv")
        write_points(path, [
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0),
        ])
        rv.reload_calibration(path)
        try:
            disp, _sent, _clock = make(min_interval_ms=0)
            # Default liquid is 10% sucrose -> the sucrose curve (45 uL).
            self.assertEqual(disp.active_liquid, "sucrose_10pct")
            rec = disp.fire(2, 300, reason="r", rule_id="x")
            self.assertAlmostEqual(rec.volume_ul, 45.0)
            # Switch to water -> the water curve (60 uL).
            disp.set_active_liquid("water")
            rec2 = disp.fire(2, 300, reason="r", rule_id="x")
            self.assertAlmostEqual(rec2.volume_ul, 60.0)
        finally:
            rv._CALIBRATION_PATH = None
            rv.reload_calibration()
            shutil.rmtree(d, ignore_errors=True)


class TestSendFailedWording(unittest.TestCase):
    """One wording for a reward that did not reach the wire, used by both
    task tabs (docs/decisions/0268). Phase 3's words from ADR-0238/0255."""

    def test_note_text(self):
        self.assertEqual(
            send_failed_note_text("prime", 2, 365),
            "Reward prime send failed (not on the wire) - "
            "R21,365 not delivered, no water counted")

    def test_badge_text(self):
        self.assertEqual(send_failed_badge_text("topup", 2, 120),
                         "R21,120 (topup) not sent - no water counted")

    def test_count_text(self):
        self.assertEqual(send_fail_count_text(0), "")
        self.assertEqual(send_fail_count_text(3), "send_fail:3")


if __name__ == "__main__":
    unittest.main()
