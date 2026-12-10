"""
test_task_gate.py - headless tests for the gate checks both task tabs share.

``task_gate.shared_block_reason`` returns the first of the three shared gate
checks (zone map, tracking, Free Roam) that shuts a tab's gate
(docs/decisions/0264). Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest tests.test_task_gate
"""

from __future__ import annotations

import unittest

from tmaze.core.task_gate import gated_text, shared_block_reason


def _reason(*, zone_map_needed=True, zone_map_ok=True, tracking_on=True,
            firmware_mode="FREEROAM"):
    return shared_block_reason(zone_map_needed=zone_map_needed,
                               zone_map_ok=zone_map_ok,
                               tracking_on=tracking_on,
                               firmware_mode=firmware_mode)


class TestSharedBlockReason(unittest.TestCase):
    def test_all_hold_means_open(self):
        self.assertIsNone(_reason())

    def test_each_reason_text(self):
        self.assertEqual(_reason(zone_map_ok=False),
                         "no maze zone map (zones.json)")
        self.assertEqual(_reason(tracking_on=False),
                         "tracking is not running")
        self.assertEqual(_reason(firmware_mode="FULLTASK"),
                         "firmware not in Free Roam (mode=FULLTASK)")

    def test_a_mode_never_seen_shows_as_question_mark(self):
        for fw in ("", None):
            self.assertEqual(_reason(firmware_mode=fw),
                             "firmware not in Free Roam (mode=?)")

    def test_both_free_roam_tokens_open(self):
        for fw in ("FREEROAM", "FREE"):
            self.assertIsNone(_reason(firmware_mode=fw), msg=fw)

    def test_order_zone_map_then_tracking_then_free_roam(self):
        self.assertEqual(
            _reason(zone_map_ok=False, tracking_on=False,
                    firmware_mode="FULLTASK"),
            "no maze zone map (zones.json)")
        self.assertEqual(
            _reason(tracking_on=False, firmware_mode="FULLTASK"),
            "tracking is not running")

    def test_zone_map_not_needed_is_not_checked(self):
        self.assertIsNone(_reason(zone_map_needed=False, zone_map_ok=False))
        self.assertEqual(
            _reason(zone_map_needed=False, zone_map_ok=False,
                    tracking_on=False),
            "tracking is not running")


class TestGatedText(unittest.TestCase):
    def test_one_wording_for_both_tabs(self):
        self.assertEqual(gated_text("tracking is not running"),
                         "gated: tracking is not running")


if __name__ == "__main__":
    unittest.main()
