"""
test_recording_choices.py - the Session panel's three recording controls
(docs/system-design.md section 4, docs/decisions/0316).

Run from host/:  python -m unittest tests.test_recording_choices
"""

from __future__ import annotations

import unittest

from tmaze.core.session import recording_choices as rc
from tmaze.core.session.recording_choices import Choices


class ResolveTest(unittest.TestCase):

    def test_defaults_are_an_experiment_saved_with_video(self):
        self.assertEqual(rc.DEFAULTS, Choices(bench=False, save=True, video=True))

    def test_an_experiment_always_saves(self):
        self.assertEqual(rc.resolve(False, False, True), Choices(False, True, True))

    def test_an_experiment_may_turn_video_off(self):
        self.assertEqual(rc.resolve(False, True, False), Choices(False, True, False))

    def test_unsaved_bench_has_no_video(self):
        self.assertEqual(rc.resolve(True, False, True), Choices(True, False, False))

    def test_saved_bench_keeps_its_video_choice(self):
        self.assertEqual(rc.resolve(True, True, True), Choices(True, True, True))
        self.assertEqual(rc.resolve(True, True, False), Choices(True, True, False))


class AfterChangeTest(unittest.TestCase):

    def test_saving_again_restores_video(self):
        unsaved = Choices(True, False, False)
        self.assertEqual(rc.after_change(unsaved, False, False, False), rc.DEFAULTS)
        self.assertEqual(rc.after_change(unsaved, True, True, False),
                         Choices(True, True, True))

    def test_a_deliberate_video_off_is_kept_while_saving(self):
        self.assertEqual(rc.after_change(rc.DEFAULTS, False, True, False),
                         Choices(False, True, False))
        self.assertEqual(rc.after_change(Choices(False, True, False), True, True, False),
                         Choices(True, True, False))


class EditableTest(unittest.TestCase):

    def test_saving_is_optional_only_for_bench_and_only_before_start(self):
        self.assertFalse(rc.can_edit_save(Choices(False, True, True), active=False))
        self.assertTrue(rc.can_edit_save(Choices(True, True, True), active=False))
        self.assertFalse(rc.can_edit_save(Choices(True, True, True), active=True))

    def test_video_needs_a_saved_bundle(self):
        self.assertFalse(rc.can_edit_video(Choices(True, False, False), active=False))
        self.assertFalse(rc.can_edit_video(Choices(True, False, False), active=True))

    def test_video_changes_during_a_saved_session_until_stop(self):
        saved = Choices(False, True, True)
        self.assertTrue(rc.can_edit_video(saved, active=True))
        self.assertFalse(rc.can_edit_video(saved, active=True, stopping=True))


class ResetTest(unittest.TestCase):

    def test_no_notice_when_the_defaults_were_in_use(self):
        self.assertEqual(rc.reset_notice(rc.DEFAULTS), "")

    def test_a_finished_bench_test_says_experimental_again(self):
        for finished in (Choices(True, True, True), Choices(True, False, False)):
            self.assertIn("EXPERIMENTAL again", rc.reset_notice(finished))

    def test_an_experiment_with_video_off_says_video_is_back_on(self):
        self.assertIn("video is back on", rc.reset_notice(Choices(False, True, False)))


class LabelTest(unittest.TestCase):

    def test_unsaved_bench_shows_not_saving_throughout(self):
        unsaved = Choices(True, False, False)
        self.assertTrue(rc.banner(unsaved).startswith(rc.NOT_SAVING_LABEL))
        self.assertEqual(rc.mode_suffix(unsaved), " - BENCH, NOT SAVING")

    def test_saved_bench_and_experiment_labels(self):
        self.assertIn("bench_tests", rc.banner(Choices(True, True, True)))
        self.assertEqual(rc.mode_suffix(Choices(True, True, True)), " - BENCH")
        self.assertEqual(rc.banner(rc.DEFAULTS), "")
        self.assertEqual(rc.mode_suffix(rc.DEFAULTS), "")


if __name__ == "__main__":
    unittest.main()
