"""
test_session_start.py - headless tests for the Session Start rules core.

``session_start`` decides, from plain values, whether a session may start in
each session mode and what a Rules Shaping session's stage is called
(docs/decisions/0245). Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest tests.test_session_start
"""

from __future__ import annotations

import unittest

from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.session import session_start
from tmaze.core.session.session_start import (
    animal_mismatch_refusal, is_free_roam, rearm_pending_refusal, rules_stage,
    session_mode_label, start_refusal)


class TestPhase3Start(unittest.TestCase):
    def test_armed_phase3_may_start_in_any_firmware_mode(self):
        for fw in ("FREEROAM", "FULLTASK", "", None):
            self.assertIsNone(
                start_refusal("phase3", phase3_armed=True, firmware_mode=fw))

    def test_unarmed_phase3_is_refused(self):
        refusal = start_refusal("phase3", phase3_armed=False,
                                firmware_mode="FREEROAM")
        self.assertIn("arm Phase 3 first", refusal.status)
        self.assertIn("Phase 3 not armed", refusal.title)
        self.assertIn("0060", refusal.message)

    def test_no_phase3_controller_never_refuses(self):
        # Headless / standalone use: nothing to ask, so Start goes ahead.
        self.assertIsNone(
            start_refusal("phase3", phase3_armed=None, firmware_mode=None))

    def test_unknown_mode_is_checked_as_phase3(self):
        self.assertIsNotNone(
            start_refusal("something", phase3_armed=False, firmware_mode="FREE"))
        self.assertIsNone(
            start_refusal("something", phase3_armed=True, firmware_mode=None))


class TestRulesStart(unittest.TestCase):
    def test_free_roam_may_start_without_phase3(self):
        for fw in ("FREEROAM", "FREE", "freeroam", " FREE "):
            self.assertIsNone(
                start_refusal("rules", phase3_armed=False, firmware_mode=fw))

    def test_another_mode_is_refused_and_named(self):
        refusal = start_refusal("rules", phase3_armed=True,
                                firmware_mode="FULLTASK")
        self.assertIn("Free Roam", refusal.status)
        self.assertIn("reports mode FULLTASK", refusal.message)

    def test_unknown_mode_is_refused(self):
        # The window only learns the mode from a MODE line; until one is seen
        # the rules might not be able to fire, so Start waits.
        for fw in (None, "", "   "):
            refusal = start_refusal("rules", phase3_armed=True, firmware_mode=fw)
            self.assertIsNotNone(refusal, msg=repr(fw))
            self.assertIn("not reported its mode yet", refusal.message)

    def test_is_free_roam(self):
        self.assertTrue(is_free_roam("FREEROAM"))
        self.assertTrue(is_free_roam("free"))
        self.assertFalse(is_free_roam("FULLTASK"))
        self.assertFalse(is_free_roam(None))


class TestRulesStage(unittest.TestCase):
    def test_short_front_part_of_the_label(self):
        self.assertEqual(
            rules_stage("Phase 1 - well + explore (choice credit)", "phase1"),
            "Phase 1")
        self.assertEqual(
            rules_stage("Phase 2a - stem-gated choice (prime at choice)",
                        "phase2a"), "Phase 2a")
        self.assertEqual(
            rules_stage("Phase 2b - stem-gated choice + anti-bias "
                        "(prime at choice)", "phase2b"), "Phase 2b")

    def test_label_without_separator_is_used_whole(self):
        self.assertEqual(rules_stage("Habituation", "hab"), "Habituation")
        # A hyphen without spaces is part of the name, not the separator.
        self.assertEqual(rules_stage("Pre-training", "pre"), "Pre-training")

    def test_no_label_gives_the_profile_key(self):
        self.assertEqual(rules_stage("", "phase2a"), "phase2a")
        self.assertEqual(rules_stage(None, "phase2a"), "phase2a")

    def test_no_profile_gives_rules(self):
        self.assertEqual(rules_stage("", ""), "rules")
        self.assertEqual(rules_stage(None), session_start.RULES_STAGE_FALLBACK)

    def test_label_that_starts_with_the_separator_is_used_whole(self):
        self.assertEqual(rules_stage(" - odd label", "x"), "- odd label")


class TestAnimalMismatch(unittest.TestCase):
    """Start refuses a rat other than the one the running task was armed for
    (docs/decisions/0261)."""

    def setUp(self):
        self.normalize = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]).normalize

    def _refusal(self, start, armed, mode="phase3"):
        return animal_mismatch_refusal(mode, start_animal=start,
                                       armed_animal=armed,
                                       normalize=self.normalize)

    def test_same_rat_may_start(self):
        self.assertIsNone(self._refusal("600", "600"))

    def test_alias_matches_its_rat(self):
        self.assertIsNone(self._refusal("600", "Rat 600"))
        self.assertIsNone(self._refusal("Rat 600", "600"))

    def test_another_rat_is_refused_and_both_are_named(self):
        refusal = self._refusal("601", "600")
        self.assertIn("armed for 600", refusal.status)
        self.assertIn("re-arm for 601", refusal.status)
        self.assertIn("Phase 3 was armed for 600; re-arm for 601",
                      refusal.message)
        self.assertIn("0261", refusal.message)

    def test_unrostered_ids_compare_by_their_file_name_slug(self):
        self.assertIsNone(self._refusal("rat-9 ", "rat-9"))
        self.assertIsNotNone(self._refusal("rat-9", "rat-8"))

    def test_armed_with_a_blank_box_is_another_rat(self):
        # The trial file then says "unknown"; the cue side and reward were
        # resolved with no rat (owner, 2026-12-08).
        for armed in ("unknown", ""):
            self.assertIsNotNone(self._refusal("600", armed), msg=repr(armed))

    def test_blank_at_arm_and_at_start_is_not_a_mismatch(self):
        self.assertIsNone(self._refusal("", "unknown"))

    def test_no_running_task_never_refuses(self):
        # The task then arms at Start for the rat in the box.
        self.assertIsNone(self._refusal("601", None))

    def test_rules_shaping_never_refuses(self):
        self.assertIsNone(self._refusal("601", "600", mode="rules"))

    def test_works_without_a_roster(self):
        self.assertIsNone(animal_mismatch_refusal(
            "phase3", start_animal="600", armed_animal="600"))
        self.assertIsNotNone(animal_mismatch_refusal(
            "phase3", start_animal="601", armed_animal="600"))

    def test_a_failing_roster_lookup_falls_back_to_the_slug(self):
        def broken(_raw):
            raise RuntimeError("roster gone")
        self.assertIsNone(animal_mismatch_refusal(
            "phase3", start_animal="600", armed_animal="600",
            normalize=broken))


class TestRearmPending(unittest.TestCase):
    """docs/decisions/0262: a re-arm that has not begun its fresh run."""

    def test_pending_re_arm_refuses_a_phase3_start(self):
        refusal = rearm_pending_refusal("phase3", rearm_pending=True)
        self.assertIsNotNone(refusal)
        self.assertIn("re-arm not applied", refusal.status)
        self.assertIn("status line", refusal.message)
        self.assertIn("Free Roam", refusal.message)

    def test_no_pending_re_arm_passes(self):
        self.assertIsNone(rearm_pending_refusal("phase3", rearm_pending=False))

    def test_rules_shaping_never_refuses(self):
        self.assertIsNone(rearm_pending_refusal("rules", rearm_pending=True))


class TestModeLabel(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(session_mode_label("phase3"), "Phase 3 Cued")
        self.assertEqual(session_mode_label("rules"), "Rules Shaping")
        self.assertEqual(session_mode_label("passive"), "passive")


if __name__ == "__main__":
    unittest.main()
