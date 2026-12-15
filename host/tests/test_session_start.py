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
    Refusal, animal_mismatch_refusal, is_free_roam, rearm_pending_refusal,
    rules_animal_mismatch_refusal, rules_files_changed_refusal, rules_stage,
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

    def test_unarmed_rules_are_refused_before_free_roam(self):
        """Rules Start requires "Arm rules", as Phase 3 needs its Arm
        (docs/decisions/0281); the arm comes first, whatever the mode."""
        for fw in ("FREEROAM", "FULLTASK", None):
            refusal = start_refusal("rules", phase3_armed=None,
                                    firmware_mode=fw, rules_armed=False)
            self.assertEqual(refusal.title, "Session - rules not armed",
                             msg=repr(fw))
            self.assertIn("arm the rules first", refusal.status)
            self.assertIn("Free Recording", refusal.message)
            self.assertIn("0281", refusal.message)

    def test_armed_rules_or_no_rules_tab_are_checked_for_free_roam_only(self):
        for armed in (True, None):
            self.assertIsNone(start_refusal(
                "rules", phase3_armed=None, firmware_mode="FREEROAM",
                rules_armed=armed), msg=armed)
            self.assertIn("Free Roam", start_refusal(
                "rules", phase3_armed=None, firmware_mode="FULLTASK",
                rules_armed=armed).status)

    def test_the_rules_arm_is_not_read_for_other_modes(self):
        self.assertIsNone(start_refusal(
            "phase3", phase3_armed=True, firmware_mode=None,
            rules_armed=False))
        self.assertIsNone(start_refusal(
            "free", phase3_armed=None, firmware_mode="FREEROAM",
            rules_armed=False))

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


class TestRunAlreadyRecorded(unittest.TestCase):
    """docs/decisions/0285: Start after a Stop with Arm still ticked."""

    def test_a_recorded_run_refuses_a_phase3_start(self):
        refusal = session_start.run_recorded_refusal(
            "phase3", recorded_by="600_20261214_100000")
        self.assertIn("not re-armed since 600_20261214_100000 stopped",
                      refusal.status)
        self.assertIn("untick and re-tick", refusal.status)
        self.assertIn('Untick and re-tick "Arm Phase 3"', refusal.message)
        self.assertIn("fresh session limit", refusal.message)
        self.assertIn("0285", refusal.message)

    def test_no_recorded_run_passes(self):
        for none in (None, ""):
            self.assertIsNone(session_start.run_recorded_refusal(
                "phase3", recorded_by=none))

    def test_rules_and_free_never_refuse(self):
        for mode in ("rules", "free"):
            self.assertIsNone(session_start.run_recorded_refusal(
                mode, recorded_by="600_20261214_100000"))

    def test_a_brace_in_the_session_id_is_shown_as_typed(self):
        refusal = session_start.run_recorded_refusal(
            "phase3", recorded_by="{x}_1")
        self.assertIn("{x}_1", refusal.message)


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


class TestPhase3RewardAnimal(unittest.TestCase):
    """docs/decisions/0270: Phase 3's reward and water target were sized for
    the rat in the box at the tick of Arm; Start refuses another rat."""

    def setUp(self):
        self.normalize = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]).normalize

    def _refusal(self, start, sized_for, mode="phase3"):
        return session_start.phase3_reward_animal_refusal(
            mode, start_animal=start, sized_for=sized_for,
            normalize=self.normalize)

    def test_the_whole_wording(self):
        self.assertEqual(self._refusal("601", "Rat 600"), Refusal(
            "blocked: Phase 3 reward sized for 600 - re-arm for 601",
            "Session - re-arm Phase 3 for this rat",
            "Phase 3's reward and daily water target were sized for 600 when "
            "\"Arm Phase 3\" was ticked, but the Animal ID box now says 601."
            "\n\nUntick and re-tick \"Arm Phase 3\" (Phase 3 tab), then press "
            "Start again. See docs/decisions/0270."))

    def test_same_rat_alias_and_not_armed_pass(self):
        self.assertIsNone(self._refusal("600", "600"))
        self.assertIsNone(self._refusal("Rat 600", "600"))
        self.assertIsNone(self._refusal("601", None))

    def test_blank_box_at_the_tick_is_another_rat(self):
        self.assertIsNotNone(self._refusal("600", ""))

    def test_rules_shaping_never_refuses(self):
        self.assertIsNone(self._refusal("601", "600", mode="rules"))


class TestRefusalWording(unittest.TestCase):
    """WP-4G0: the whole text of three Start refusals as the operator reads
    them today - status line, pop-up title, pop-up body. WP-4G2 merges the two
    "armed for another rat" functions into one that takes the wording; these
    must pass unchanged afterwards."""

    def setUp(self):
        self.normalize = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]).normalize

    def test_phase3_armed_for_another_rat(self):
        refusal = animal_mismatch_refusal(
            "phase3", start_animal="601", armed_animal="Rat 600",
            normalize=self.normalize)
        self.assertEqual(refusal, Refusal(
            "blocked: Phase 3 armed for 600 - re-arm for 601",
            "Session - re-arm Phase 3 for this rat",
            "Phase 3 was armed for 600; re-arm for 601.\n\n"
            "The running task's cue side, reward and trial file belong to "
            "the rat it was armed for. Untick and re-tick \"Arm Phase 3\" "
            "(Phase 3 tab), then press Start again.\n\n"
            "The re-arm only takes effect while tracking is on and the rig "
            "is in Free Roam: turn those on first if they are off. If you "
            "just re-ticked it, wait a moment and press Start again. "
            "See docs/decisions/0261."))

    def test_rules_armed_for_another_rat(self):
        refusal = rules_animal_mismatch_refusal(
            "rules", start_animal="601", armed_animal="Rat 600",
            normalize=self.normalize)
        self.assertEqual(refusal, Refusal(
            "blocked: rules armed for 600 - re-arm for 601",
            "Session - re-arm the rules for this rat",
            "The rules were armed for 600; re-arm them for 601.\n\n"
            "The reward size was taken from the rat in the Animal ID box "
            "when \"Arm rules\" was ticked. Untick and re-tick \"Arm rules\" "
            "(Rules tab), then press Start again. See docs/decisions/0263."))

    def test_rules_files_changed_since_arm(self):
        refusal = rules_files_changed_refusal(
            "rules", ["animals.json", "reward_calibration.csv"])
        self.assertEqual(refusal, Refusal(
            "blocked: animals.json, reward_calibration.csv changed since "
            "the rules were armed - re-arm",
            "Session - re-arm the rules first",
            "animals.json, reward_calibration.csv changed on disk after the "
            "rules were armed.\n\n"
            "Untick and re-tick \"Arm rules\" (Rules tab) so the reward is "
            "sized from the current file, then press Start again. "
            "See docs/decisions/0263."))

    def test_the_rules_refusals_pass_when_there_is_nothing_to_refuse(self):
        """The two Rules functions had no test of their own: the same rat
        (an alias included), rules not armed, an unchanged file, and a
        Phase 3 session all pass."""
        def mismatch(mode, start, armed):
            return rules_animal_mismatch_refusal(
                mode, start_animal=start, armed_animal=armed,
                normalize=self.normalize)
        self.assertIsNone(mismatch("rules", "600", "Rat 600"))
        self.assertIsNone(mismatch("rules", "601", None))       # not armed
        self.assertIsNone(mismatch("phase3", "601", "600"))
        self.assertIsNone(rules_files_changed_refusal("rules", []))
        self.assertIsNone(
            rules_files_changed_refusal("phase3", ["animals.json"]))


class TestPhase3FilesChanged(unittest.TestCase):
    """WP-4G2: the Phase 3 "files changed since arm" refusal (ADR-0248), moved
    here from the Session panel with the same words as WP-4G0 recorded in
    test_session_phase3_wiring's test_files_changed_since_arm_refusal_wording."""

    @staticmethod
    def _expected(names):
        return Refusal(
            f"blocked: {names} changed since arm - re-arm",
            "Session - re-arm Phase 3 first",
            f"{names} changed on disk after Phase 3 was armed.\n\n"
            'Untick and re-tick "Arm Phase 3" (Phase 3 tab) so the run uses '
            "the current file, then press Start again. Re-arming restarts "
            "the planned trials. See docs/decisions/0248.")

    def test_one_changed_file(self):
        self.assertEqual(
            session_start.phase3_files_changed_refusal(
                "phase3", ["animals.json"]),
            self._expected("animals.json"))

    def test_two_changed_files(self):
        self.assertEqual(
            session_start.phase3_files_changed_refusal(
                "phase3", ["animals.json", "reward_calibration.csv"]),
            self._expected("animals.json, reward_calibration.csv"))

    def test_nothing_changed_passes(self):
        self.assertIsNone(
            session_start.phase3_files_changed_refusal("phase3", []))

    def test_rules_shaping_never_refuses(self):
        self.assertIsNone(session_start.phase3_files_changed_refusal(
            "rules", ["animals.json"]))

    def test_any_other_mode_is_checked_as_phase3(self):
        self.assertEqual(
            session_start.phase3_files_changed_refusal(
                "passive", ["animals.json"]),
            self._expected("animals.json"))


class TestSharedRefusals(unittest.TestCase):
    """WP-4G2 (ADR-0264): the two checks each pair of tab refusals shares,
    given a wording of their own."""

    WORDING = Refusal("{armed}>{start}", "title", "body {armed} {start}")
    FILES = Refusal("s {names}", "t", "b {names}")

    def setUp(self):
        self.normalize = AnimalRegistry(
            [{"id": "600", "aliases": ["Rat 600"]}, {"id": "601"}]).normalize

    def _rat(self, start, armed):
        return session_start.armed_for_another_rat_refusal(
            start, armed, self.WORDING, self.normalize)

    def test_another_rat_fills_the_wording_with_both_rats(self):
        self.assertEqual(self._rat("601", "Rat 600"),
                         Refusal("600>601", "title", "body 600 601"))

    def test_same_rat_alias_and_nothing_armed_pass(self):
        self.assertIsNone(self._rat("600", "600"))
        self.assertIsNone(self._rat("Rat 600", "600"))
        self.assertIsNone(self._rat("601", None))

    def test_a_brace_in_an_id_is_shown_as_typed(self):
        refusal = session_start.armed_for_another_rat_refusal(
            "{x}", "600", self.WORDING)
        self.assertEqual(refusal.status, "600>x")   # the trial-file slug
        refusal = session_start.files_changed_refusal(["{a}.json"], self.FILES)
        self.assertEqual(refusal.status, "s {a}.json")

    def test_files_changed_names_every_file(self):
        self.assertEqual(
            session_start.files_changed_refusal(["a", "b"], self.FILES),
            Refusal("s a, b", "t", "b a, b"))
        self.assertIsNone(session_start.files_changed_refusal([], self.FILES))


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
                "untick and re-tick Arm; if it repeats, report it",
                "Session - check failed",
                "The Phase 3 tab raised an error while Start checked that it "
                "is ready for this session:\n\nValueError: boom\n\n"
                "Nothing was recorded. Untick and re-tick Arm (Phase 3 tab), "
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
                start_refusal("free", phase3_armed=None, firmware_mode=fw))

    def test_another_or_unknown_mode_is_refused(self):
        refusal = start_refusal("free", phase3_armed=None,
                                firmware_mode="FULLTASK")
        self.assertIn("Free Roam", refusal.status)
        self.assertIn("reports mode FULLTASK", refusal.message)
        self.assertIn("A Free Recording runs with the rig in Free Roam",
                      refusal.message)
        self.assertIn("0284", refusal.message)
        refusal = start_refusal("free", phase3_armed=None, firmware_mode=None)
        self.assertIn("not reported its mode yet", refusal.message)

    def test_rules_refusal_wording_is_unchanged(self):
        self.assertNotIn("Free Recording", start_refusal(
            "rules", phase3_armed=None, firmware_mode="FULLTASK").message)

    def test_no_task_refusal_applies(self):
        n = AnimalRegistry([{"id": "600"}, {"id": "601"}]).normalize
        self.assertIsNone(animal_mismatch_refusal(
            "free", start_animal="601", armed_animal="600", normalize=n))
        self.assertIsNone(rules_animal_mismatch_refusal(
            "free", start_animal="601", armed_animal="600", normalize=n))
        self.assertIsNone(session_start.phase3_reward_animal_refusal(
            "free", start_animal="601", sized_for="600", normalize=n))
        self.assertIsNone(session_start.phase3_files_changed_refusal(
            "free", ["animals.json"]))
        self.assertIsNone(rules_files_changed_refusal("free", ["animals.json"]))
        self.assertIsNone(rearm_pending_refusal("free", rearm_pending=True))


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
