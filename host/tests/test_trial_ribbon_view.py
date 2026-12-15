"""Headless checks of the redraw decision shared by both trial ribbons."""

from dataclasses import replace
import unittest

from tmaze.core.cue_command import CueStimulus, STIM_AM_NOISE
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence
from tmaze.ui.trial_ribbon_view import progress_signature


class RibbonRedrawTest(unittest.TestCase):
    def setUp(self):
        sequence = TrialSequence(TrialConfig(), seed=123)
        self.table = Phase3Log(sequence, animal="000", session_start_iso="")

    def test_same_seed_does_not_hide_a_different_preview(self):
        plan = self.table.snapshot(0, armed=False)
        signature = progress_signature(plan)
        self.assertEqual(signature, progress_signature(self.table.snapshot(0, armed=False)))
        for change in (dict(animal="600"), dict(high_tone_is_left=not plan.high_tone_is_left),
                       dict(stimulus=CueStimulus(kind=STIM_AM_NOISE)),
                       dict(rows=tuple(reversed(plan.rows)))):
            with self.subTest(field=next(iter(change))):
                self.assertNotEqual(signature, progress_signature(replace(plan, **change)))

    def test_live_readings_do_not_redraw_a_stationary_table(self):
        live = self.table.snapshot(0, armed=True)
        signature = progress_signature(live)
        self.assertEqual(signature, progress_signature(replace(live, debias_bias=0.75)))
        self.assertNotEqual(signature, progress_signature(replace(live, current_index=1)))
        self.assertNotEqual(signature, progress_signature(replace(live, armed=False)))
