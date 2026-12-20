"""
test_spatial_ribbon.py - the Rig view's spatial ribbon columns (ADR-0330).

Pure stdlib over real Phase3Log snapshots: the trial window, ring/dot/score
fields, hidden upcoming cues, the probe band (draw, start, follow-ups,
provisional) and the one-line probe status.

Run from host/:  python -m unittest tests.test_spatial_ribbon
"""

from __future__ import annotations

import dataclasses
import unittest

from tmaze.core.cue_command import STIM_AM_NOISE, CueStimulus
from tmaze.core.phase3 import spatial_ribbon as sr
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import ABANDONED, CORRECT, INCORRECT, UNCUED
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence


def _log(n=40):
    seq = TrialSequence(TrialConfig(max_trials=n, block_size=20, max_same_run=3,
                                    high_tone_is_left=True), seed=7)
    return Phase3Log(seq, animal="600", session_start_iso="2026-12-19T12:00:00")


def _wrong(arm):
    return "RIGHT" if arm == "LEFT" else "LEFT"


class WindowTest(unittest.TestCase):
    def test_wide_and_compact_windows_clamp_to_the_plan(self):
        self.assertEqual(sr.window(200, 74, sr.WIDE_TRIALS), (64, 84))
        self.assertEqual(sr.window(200, 74, sr.COMPACT_TRIALS), (69, 79))
        self.assertEqual(sr.window(200, 1, sr.WIDE_TRIALS), (1, 21))
        self.assertEqual(sr.window(200, 200, sr.COMPACT_TRIALS), (190, 200))
        self.assertEqual(sr.window(5, 3, sr.WIDE_TRIALS), (1, 5))
        self.assertEqual(sr.window(0, 1, sr.WIDE_TRIALS), (1, 0))


class ColumnTest(unittest.TestCase):
    def setUp(self):
        self.log = _log()
        snap = self.log.snapshot(0, armed=True)
        self.arms = [r.correct_arm for r in snap.rows]
        self.log.choice_scored(0, self.arms[0], CORRECT, "t0")
        self.log.choice_scored(1, _wrong(self.arms[1]), INCORRECT, "t1")
        self.log.choice_scored(2, None, ABANDONED, "t2")
        self.log.choice_scored(3, None, UNCUED, "t3")
        self.snap = self.log.snapshot(4, armed=True)

    def test_no_plan_gives_no_columns(self):
        self.assertEqual(sr.ribbon_columns(None), [])

    def test_trial_numbers_are_one_based_and_current_is_marked(self):
        cols = sr.ribbon_columns(self.snap)
        self.assertEqual([c.trial for c in cols[:5]], [1, 2, 3, 4, 5])
        self.assertEqual([c.trial for c in cols if c.is_current], [5])

    def test_ring_dot_and_score(self):
        first, second, skipped, uncued, current = sr.ribbon_columns(self.snap)[:5]
        self.assertEqual((first.target, first.chosen, first.score),
                         (self.arms[0], self.arms[0], sr.SCORE_CORRECT))
        self.assertEqual((second.target, second.chosen, second.score),
                         (self.arms[1], _wrong(self.arms[1]), sr.SCORE_ERROR))
        self.assertEqual(skipped.score, sr.SCORE_SKIPPED)
        self.assertEqual(uncued.score, sr.SCORE_UNCUED)
        self.assertEqual((current.chosen, current.score), (None, ""))
        self.assertIn("unscored", current.detail)
        self.assertTrue(first.detail.startswith("Trial 1 \u00b7 "))

    def test_tone_cue_in_khz(self):
        col = sr.ribbon_columns(self.snap)[0]
        expected = self.snap.high_tone_hz if self.snap.rows[0].choice_cue == "HIGH" \
            else self.snap.low_tone_hz
        self.assertEqual(float(col.cue), round(expected / 1000.0, 1))
        self.assertEqual(sr.cue_unit(self.snap), "kHz")

    def test_am_cue_shows_the_rate(self):
        snap = dataclasses.replace(self.snap, stimulus=CueStimulus(
            kind=STIM_AM_NOISE, am_fast_hz=32.0, am_slow_hz=2.0))
        col = sr.ribbon_columns(snap)[0]
        self.assertIn(col.cue, ("32", "2"))
        self.assertEqual(sr.cue_unit(snap), "Hz")

    def test_hidden_cues_keep_the_past_visible(self):
        cols = sr.ribbon_columns(self.snap, reveal_upcoming=False)
        self.assertTrue(all(c.cue and c.target for c in cols[:4]))
        for c in cols[4:]:
            self.assertEqual((c.cue, c.target), ("", None))
            self.assertIn("cue hidden", c.detail)


class ProbeTest(unittest.TestCase):
    """Draw at 6, an error on 6, the probe fires on the correct choice at 7,
    two follow-ups scored, the third in progress (committed as a probe trial,
    as the controller does) and three more still planned."""

    def setUp(self):
        log = _log()
        arms = [r.correct_arm for r in log.snapshot(0, armed=True).rows]
        for i in range(10):
            ok = i != 5
            log.choice_scored(i, arms[i] if ok else _wrong(arms[i]),
                              CORRECT if ok else INCORRECT, f"t{i}")
        snap = log.snapshot(9, armed=True)
        rows = list(snap.rows)
        rows[6] = dataclasses.replace(rows[6], probe="1", probe_trigger="1")
        for i in (7, 8, 9):
            rows[i] = dataclasses.replace(rows[i], probe="1")
        rows[9] = dataclasses.replace(rows[9], chosen_arm=None, outcome=None)
        self.snap = dataclasses.replace(
            snap, rows=tuple(rows), probe_enabled=True, probe_armed=True,
            probe_state="ACTIVE",
            probe_start_trials=(6,), probe_fired_trials=(7,),
            probe_windows=((4, 12),), probe_upcoming=3)

    def test_band_tags(self):
        cols = sr.ribbon_columns(self.snap)
        tags = [(c.trial, c.probe_tag, c.probe_band) for c in cols[4:14]]
        self.assertEqual(tags, [
            (5, "", sr.BAND_NONE), (6, "Draw", sr.BAND_NONE),
            (7, "Start", sr.BAND_DONE), (8, "P1", sr.BAND_DONE),
            (9, "P2", sr.BAND_DONE), (10, "P3?", sr.BAND_PLANNED),
            (11, "P4?", sr.BAND_PLANNED), (12, "P5?", sr.BAND_PLANNED),
            (13, "P6?", sr.BAND_PLANNED), (14, "", sr.BAND_NONE)])
        self.assertEqual(cols[5].score, sr.SCORE_ERROR)
        self.assertIn("reward withheld", cols[6].detail)

    def test_status_line(self):
        self.assertEqual(
            sr.probe_status(self.snap),
            "Probe window 4\u201312 \u00b7 drawn 6 \u00b7 started 7 \u00b7 "
            "2 of 6 follow-ups")

    def test_status_before_and_after(self):
        waiting = dataclasses.replace(self.snap, probe_fired_trials=(0,),
                                      probe_state="NORMAL", probe_upcoming=0)
        self.assertIn("awaiting an eligible correct choice",
                      sr.probe_status(waiting))
        early = dataclasses.replace(waiting, current_index=2)
        self.assertIn("not reached", sr.probe_status(early))
        off = dataclasses.replace(self.snap, probe_armed=False)
        self.assertTrue(sr.probe_status(off).endswith("turned off"))
        self.assertEqual(sr.probe_status(dataclasses.replace(
            self.snap, probe_enabled=False)), "Probe off")


class TwoWindowProbeTest(unittest.TestCase):
    """Window 1 fired at 7 with follow-ups 8-9 done; window 2 fired at 20 with
    follow-up 21 done and 22 in progress. Each window counts only its own."""

    def setUp(self):
        log = _log()
        arms = [r.correct_arm for r in log.snapshot(0, armed=True).rows]
        for i in range(22):
            log.choice_scored(i, arms[i], CORRECT, f"t{i}")
        snap = log.snapshot(21, armed=True)
        rows = list(snap.rows)
        for trigger, follow in ((7, (8, 9)), (20, (21, 22))):
            rows[trigger - 1] = dataclasses.replace(
                rows[trigger - 1], probe="1", probe_trigger="1")
            for t in follow:
                rows[t - 1] = dataclasses.replace(rows[t - 1], probe="1")
        rows[21] = dataclasses.replace(rows[21], chosen_arm=None, outcome=None)
        self.snap = dataclasses.replace(
            snap, rows=tuple(rows), probe_enabled=True, probe_armed=True,
            probe_state="ACTIVE", probe_start_trials=(6, 18),
            probe_fired_trials=(7, 20), probe_windows=((4, 12), (16, 30)),
            probe_upcoming=1)

    def test_each_window_counts_its_own_follow_ups(self):
        first, second = sr.probe_status(self.snap)[len("Probe "):].split("; ")
        self.assertEqual(first, "window 4\u201312 \u00b7 drawn 6 \u00b7 "
                                "started 7 \u00b7 2 follow-ups done")
        self.assertEqual(second, "window 16\u201330 \u00b7 drawn 18 \u00b7 "
                                 "started 20 \u00b7 1 of 3 follow-ups")


class MarksTest(unittest.TestCase):
    def test_notes_map_to_one_based_trials(self):
        self.assertEqual(sr.marked_trials([0, 4, None, 4]), {1, 5})


if __name__ == "__main__":
    unittest.main()
