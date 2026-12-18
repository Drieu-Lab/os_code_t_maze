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
    Refusal, is_free_roam, rules_stage,
    session_mode_label, start_refusal)


class TestStorageRefusal(unittest.TestCase):
    def test_both_refusals_warn_about_activity_before_a_retry(self):
        for error in (FileExistsError(17, "exists", "folder"), PermissionError()):
            with self.subTest(error=error):
                message = session_start.storage_refusal("id", "folder", error).message
                self.assertIn("off the maze until ACTIVE", message)
                self.assertIn("do not retry yet", message)
                self.assertIn("trials or rewards", message)

    def test_collision_names_the_destination_and_retry(self):
        folder = "recordings/000_20261214_100000"
        refusal = session_start.storage_refusal(
            "000_20261214_100000", folder, FileExistsError(17, "exists", folder))
        self.assertIn(folder, refusal.message)
        self.assertIn("wait a second", refusal.message)

    def test_blocked_parent_is_not_a_timestamp_collision(self):
        refusal = session_start.storage_refusal(
            "id", "parent/id", FileExistsError(17, "exists", "parent"))
        self.assertIn("write access", refusal.message)
        self.assertNotIn("wait a second", refusal.message)


class StartModes(unittest.TestCase):
    def test_cued_recording_can_wait_for_the_execution_gate(self):
        for fw in ("FREE", "FULLTASK", None):
            self.assertIsNone(start_refusal("phase3", firmware_mode=fw))

    def test_shaping_requires_free_roam_before_recording(self):
        for fw in ("FREEROAM", "FREE"):
            self.assertIsNone(start_refusal("rules", firmware_mode=fw))
        for fw in (None, "", "FULLTASK"):
            refusal = start_refusal("rules", firmware_mode=fw)
            self.assertIn("Free Roam", refusal.status)
            self.assertNotIn("Arm", refusal.message)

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


class TestEarlierSessionNote(unittest.TestCase):
    """docs/decisions/0285 (owner, 2026-12-14): an information-only note
    naming every earlier Phase 3 session of the same rat today."""

    def setUp(self):
        self.normalize = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]).normalize
        S = session_start.EarlierSession
        self.earlier = [
            S("600_20261214_090000", "600", "2026-12-14", 40, 2800.0, True),
            S("601_20261214_093000", "601", "2026-12-14", 30, 2100.0, False),
            S("600_20261214_100000", "Rat 600", "2026-12-14", 1, 70.0, None),
            S("600_20261213_090000", "600", "2026-12-13", 50, 3500.0, True),
        ]

    def _note(self, animal, date="2026-12-14"):
        return session_start.earlier_session_note(
            self.earlier, animal=animal, date=date, normalize=self.normalize)

    def test_every_same_rat_session_today_is_named_oldest_first(self):
        note = self._note("600")
        self.assertIn("600_20261214_090000 (40 trials, 2.80 mL task water, "
                      "probe on)", note)
        self.assertIn("600_20261214_100000 (1 trial, 70 \u00b5L task water, "
                      "probe unknown)", note)
        self.assertLess(note.index("090000"), note.index("100000"))
        self.assertNotIn("601_", note)                   # another rat
        self.assertNotIn("20261213", note)               # another day
        self.assertIn("limit starts fresh", note)
        self.assertIn("only its own water", note)

    def test_an_alias_finds_the_same_sessions(self):
        self.assertEqual(self._note("Rat 600"), self._note("600"))

    def test_no_earlier_session_gives_no_note(self):
        self.assertIsNone(self._note("602"))
        self.assertIsNone(self._note("600", date="2026-12-15"))
        self.assertIsNone(session_start.earlier_session_note(
            [], animal="600", date="2026-12-14"))

    def test_unknown_counts_are_said_so(self):
        S = session_start.EarlierSession
        note = session_start.earlier_session_note(
            [S("600_x", "600", "2026-12-14", None, None, False)],
            animal="600", date="2026-12-14")
        self.assertIn("600_x (? trials, task water unknown, probe off)", note)

    def test_a_restart_inside_the_recording_is_said_so(self):
        """The trials are the last run's only; the water counts the runs
        the Restart ended too (docs/decisions/0262)."""
        S = session_start.EarlierSession
        note = session_start.earlier_session_note(
            [S("600_x", "600", "2026-12-14", 12, 2100.0, True,
               before_restart_ul=1400.0)],
            animal="600", date="2026-12-14")
        self.assertIn("600_x (12 trials in its last run, 2.10 mL task water "
                      "incl. 1.40 mL from runs before a Restart, probe on)",
                      note)


class TestCheckFailed(unittest.TestCase):
    """WP-4G7: a task whose Start checks raise refuses Start, naming the tab
    and the error (docs/decisions/0265)."""

    def test_task_data_missing_note_names_the_tab_and_the_hand_count(self):
        self.assertEqual(
            session_start.task_data_missing_text("rules"),
            "summary: the Rules tab's task data could not be read - this "
            "summary has no trials, task water or water target; count the "
            "rewards by hand before setting the supplement")
        self.assertIn("the Phase 3 tab's",
                      session_start.task_data_missing_text("phase3"))

    def test_phase3_wording(self):
        self.assertEqual(
            session_start.check_failed_refusal("phase3", ValueError("boom")),
            Refusal(
                "blocked: the Phase 3 tab could not check its settings - "
                "review the preview",
                "Session - check failed",
                "The Phase 3 tab raised an error while Start checked that it "
                "is ready for this session:\n\nValueError: boom\n\n"
                "Nothing was recorded. Check the preview (Phase 3 tab), "
                "then press Start again. If it happens again, report it. "
                "See docs/decisions/0265."))

    def test_rules_names_the_rules_tab(self):
        refusal = session_start.check_failed_refusal("rules", KeyError("x"))
        self.assertIn("the Rules tab", refusal.status)
        self.assertIn("(Rules tab)", refusal.message)

    def test_a_brace_in_the_error_is_shown_as_raised(self):
        refusal = session_start.check_failed_refusal(
            "phase3", RuntimeError("bad {key}"))
        self.assertIn("RuntimeError: bad {key}", refusal.message)


class TestFreeStart(unittest.TestCase):
    """docs/decisions/0284: a Free Recording needs Free Roam and nothing else."""

    def test_free_roam_may_start_with_nothing_armed(self):
        for fw in ("FREEROAM", "FREE"):
            self.assertIsNone(
                start_refusal("free", firmware_mode=fw))

    def test_another_or_unknown_mode_is_refused(self):
        refusal = start_refusal("free", firmware_mode="FULLTASK")
        self.assertIn("Free Roam", refusal.status)
        self.assertIn("reports mode FULLTASK", refusal.message)
        self.assertIn("A Free Recording runs with the rig in Free Roam",
                      refusal.message)
        self.assertIn("0284", refusal.message)
        refusal = start_refusal("free", firmware_mode=None)
        self.assertIn("not reported its mode yet", refusal.message)

    def test_rules_refusal_wording_is_unchanged(self):
        self.assertNotIn("Free Recording", start_refusal(
            "rules", firmware_mode="FULLTASK").message)

class TestExperimenterRefusal(unittest.TestCase):
    """Under an experimenter profile Start runs only that person's rats
    (docs/decisions/0319)."""

    def _refusal(self, profile, owner, *, known=True, exempt=False):
        return session_start.experimenter_refusal(
            profile, "600", owner, known=known, exempt=exempt)

    def test_own_rat_starts_case_insensitively(self):
        self.assertIsNone(self._refusal("GY", "GY"))
        self.assertIsNone(self._refusal("gy", " GY "))

    def test_another_experimenters_rat_is_refused_naming_the_owner(self):
        r = self._refusal("GY", "RJ")
        self.assertIn("belongs to RJ", r.status)
        self.assertIn("RJ's shortcut", r.message)
        self.assertIn("day water", r.message)

    def test_unassigned_rat_is_refused_with_the_roster_fix(self):
        r = self._refusal("GY", "")
        self.assertIn("no experimenter", r.status)
        self.assertIn("Roster tab", r.message)

    def test_unknown_id_is_refused(self):
        r = self._refusal("GY", "", known=False)
        self.assertIn("not on the roster", r.status)

    def test_bench_and_dummy_are_exempt(self):
        self.assertIsNone(self._refusal("GY", "RJ", exempt=True))
        self.assertIsNone(self._refusal("GY", "", known=False, exempt=True))

    def test_no_profile_never_refuses(self):
        self.assertIsNone(self._refusal("", "RJ"))
        self.assertIsNone(self._refusal("", "", known=False))


class TestNoProfileQuestion(unittest.TestCase):
    def test_asks_for_a_rat_with_an_experimenter(self):
        q = session_start.no_profile_question("", "600", "GY", exempt=False)
        self.assertIn("belongs to GY", q)
        self.assertIn("GY's shortcut", q)

    def test_nothing_to_ask(self):
        self.assertIsNone(session_start.no_profile_question(
            "", "600", "", exempt=False))
        self.assertIsNone(session_start.no_profile_question(
            "", "600", "GY", exempt=True))
        self.assertIsNone(session_start.no_profile_question(
            "GY", "600", "GY", exempt=False))


class TestModeLabel(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(session_mode_label("phase3"), "Phase 3 Cued")
        self.assertEqual(session_mode_label("rules"), "Rules Shaping")
        self.assertEqual(session_mode_label("free"), "Free Recording")
        self.assertEqual(session_mode_label("passive"), "passive")

    def test_tab_names(self):
        self.assertEqual(session_start.tab_name("free"), "Free Recording")
        self.assertEqual(session_start.tab_name("rules"), "Rules")
        self.assertEqual(session_start.tab_name("phase3"), "Phase 3")


if __name__ == "__main__":
    unittest.main()
