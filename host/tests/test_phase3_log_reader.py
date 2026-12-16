"""
test_phase3_log_reader.py - headless tests for the recorded-CSV snapshot reader.

Covers ``phase3_log_reader`` (docs/decisions/0117): render a live ``Phase3Log`` to
CSV, read it back, and assert that ``build_traces`` on the RECONSTRUCTED snapshot
equals ``build_traces`` on the live one (the reference line must be computed
identically to the live line), plus the derived ``SessionConfig`` (cue mapping,
tones, generator, return-cue usage, probe presence). Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_phase3_log_reader
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from tmaze.core.cue_command import STIM_AM_NOISE, CueStimulus
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import CORRECT, INCORRECT
from tmaze.core.phase3.phase3_log_reader import (
    SessionConfig, describe_config_mismatch, discover_sessions,
    excursions_path_for, parse_csv_text, session_config_from_snapshot,
    snapshot_from_csv)
from tmaze.core.phase3.phase3_traces import build_traces
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence

_BASE = datetime(2026, 7, 23, 12, 0, 0)


def _iso(sec: float) -> str:
    return (_BASE + timedelta(seconds=sec)).isoformat()


def _log(n=20, high_tone_is_left=True):
    seq = TrialSequence(
        TrialConfig(max_trials=n, block_size=30, max_same_run=3,
                    high_tone_is_left=high_tone_is_left),
        seed=123)
    return Phase3Log(seq, animal="600", session_start_iso=_BASE.isoformat(),
                     session_id="600_20260723_120000")


def _fill(log, index, chosen, outcome, *, start_s, end_s):
    log.trial_started(index, _iso(start_s))
    log.choice_scored(index, chosen, outcome, _iso((start_s + end_s) / 2.0))
    if outcome == CORRECT:
        log.reward_fired(index, _iso((start_s + end_s) / 2.0))
    log.trial_ended(index, _iso(end_s))


def _assert_traces_equal(tc: unittest.TestCase, a, b) -> None:
    for name in ("t", "trial", "iti_med_s", "accuracy", "high_acc", "low_acc",
                 "side_bias_left", "switch_rate", "win_stay", "lose_shift",
                 "cue_follow", "dir_bias", "sched_alt_rate", "blocks",
                 "probe_blocks", "t0_iso", "window_n", "iti_window_n"):
        tc.assertEqual(getattr(a, name), getattr(b, name), f"series {name} differs")


class TestRoundTrip(unittest.TestCase):
    def test_reconstructed_traces_match_live(self):
        log = _log(n=12)
        # A mix of correct/incorrect, both arms, ~30 s trials with 10 s dead time.
        pattern = ["left", "left", "right", "left", "right", "right",
                   "left", "right", "left", "right", "left", "right"]
        for i, arm in enumerate(pattern):
            outcome = CORRECT if i % 3 else INCORRECT
            _fill(log, i, arm, outcome, start_s=30 * i, end_s=30 * i + 20)
        live = log.snapshot(12, armed=True)

        text = log.render_csv()
        recon, _cfg = parse_csv_text(text)

        for w in (5, 20):
            _assert_traces_equal(
                self,
                build_traces(live, window_n=w, iti_window_n=3),
                build_traces(recon, window_n=w, iti_window_n=3))

    def test_superseded_attempts_are_skipped(self):
        # A Repeat/Back preserves the animal's real attempt as a superseded row in
        # the CSV (ADR-0119); the reader must reconstruct only the trials that
        # COUNT (one per index, current attempt), matching the live snapshot.
        log = _log(n=4)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        # Re-run trial 1 as an incorrect right choice after superseding it.
        log.supersede_trial(1, "repeat")
        _fill(log, 1, "right", INCORRECT, start_s=200, end_s=220)
        live = log.snapshot(4, armed=True)

        text = log.render_csv()
        self.assertIn("superseded", text)              # the archive row is present
        recon, _cfg = parse_csv_text(text)
        # One row per trial index (the superseded attempt is dropped), and the
        # kept trial-1 row is the current (re-run) attempt.
        self.assertEqual(recon.total, 4)
        self.assertEqual(len(recon.rows), 4)
        self.assertEqual(recon.rows[1].chosen_arm, "RIGHT")
        self.assertEqual(recon.rows[1].outcome, INCORRECT)
        _assert_traces_equal(self, build_traces(live), build_traces(recon))

    def test_high_tone_is_left_false_round_trips(self):
        log = _log(n=6, high_tone_is_left=False)
        for i in range(6):
            _fill(log, i, "left" if i % 2 else "right", CORRECT,
                  start_s=30 * i, end_s=30 * i + 20)
        live = log.snapshot(6, armed=True)
        recon, cfg = parse_csv_text(log.render_csv())
        self.assertFalse(cfg.high_tone_is_left)
        _assert_traces_equal(self, build_traces(live), build_traces(recon))


class TestSessionConfig(unittest.TestCase):
    def test_config_reads_header_and_derives_flags(self):
        log = _log(n=4)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        _snap, cfg = parse_csv_text(log.render_csv())
        self.assertEqual(cfg.generator, "balanced")
        self.assertTrue(cfg.high_tone_is_left)
        # No return cue played and no probe trials in this plain balanced fill.
        self.assertFalse(cfg.uses_return_cue)
        self.assertFalse(cfg.has_probe)

    def test_derivation_matches_between_live_and_reconstructed(self):
        log = _log(n=5)
        for i in range(5):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        # A played return cue on one trial should be picked up symmetrically.
        log.return_cue_started(2, "left", "HIGH", _iso(75))
        live = log.snapshot(5, armed=True)
        _recon, cfg = parse_csv_text(log.render_csv())
        live_cfg = session_config_from_snapshot(live)
        self.assertTrue(cfg.uses_return_cue)
        self.assertEqual(cfg.uses_return_cue, live_cfg.uses_return_cue)


class TestFileRead(unittest.TestCase):
    def test_snapshot_from_csv_reads_file(self):
        import os
        import tempfile
        log = _log(n=3)
        for i in range(3):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        fd, path = tempfile.mkstemp(suffix=".csv")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(log.render_csv())
            loaded = snapshot_from_csv(path)
        finally:
            os.remove(path)
        self.assertIsNotNone(loaded)
        snap, cfg = loaded
        self.assertEqual(snap.total, 3)
        self.assertEqual(cfg.generator, "balanced")

    def test_missing_file_returns_none(self):
        self.assertIsNone(snapshot_from_csv("does_not_exist_12345.csv"))

    def test_paired_excursions_file_is_loaded(self):
        # ADR-0236: a replayed session carries its excursions like a live one.
        import os
        import tempfile
        from tmaze.core.phase3.excursion_log import (
            ExcursionLog, OUTCOME_DENIED, TYPE_NON_STEM)
        log = _log(n=2)
        _fill(log, 0, "left", CORRECT, start_s=0, end_s=20)
        ex = ExcursionLog(animal="600", session_id="600_20260723_120000",
                          session_start_iso=_BASE.isoformat())
        ex.append(iso=_iso(25), type=TYPE_NON_STEM, side="right",
                  outcome=OUTCOME_DENIED)
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "phase3_600_20260723_120000.csv")
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(log.render_csv())
            loaded_without = snapshot_from_csv(path)
            with open(excursions_path_for(path), "w", encoding="utf-8") as fh:
                fh.write(ex.render_csv())
            loaded_with = snapshot_from_csv(path)
        finally:
            for p in (path, excursions_path_for(path)):
                if os.path.exists(p):
                    os.remove(p)
            os.rmdir(folder)
        self.assertEqual(loaded_without[0].excursions, ())
        self.assertEqual(loaded_with[0].excursions, ex.rows)
        self.assertEqual(loaded_with[0].total, 2)

    def test_excursions_path_matches_controller_naming(self):
        self.assertTrue(excursions_path_for(
            "x/task/phase3_600_20260723_120000_r2.csv").endswith(
            "phase3_600_20260723_120000_r2_excursions.csv"))


class TestConfigMismatch(unittest.TestCase):
    def _cfg(self, **kw):
        base = dict(high_tone_is_left=True, generator="balanced",
                    high_tone_hz=10000, low_tone_hz=4000,
                    uses_return_cue=False, has_probe=False)
        base.update(kw)
        return SessionConfig(**base)

    def test_identical_configs_have_no_diffs(self):
        self.assertEqual(describe_config_mismatch(self._cfg(), self._cfg()), [])

    def test_lists_each_differing_field(self):
        current = self._cfg(uses_return_cue=False, generator="balanced")
        reference = self._cfg(uses_return_cue=True, generator="intervention_blocks",
                              high_tone_is_left=False, has_probe=True)
        diffs = describe_config_mismatch(current, reference)
        joined = "; ".join(diffs)
        self.assertIn("return cue off→on", joined)
        self.assertIn("generator balanced→intervention_blocks", joined)
        self.assertIn("cue map HIGH=L→HIGH=R", joined)
        self.assertIn("probe absent→present", joined)

    def test_cue_type_difference(self):
        diffs = describe_config_mismatch(self._cfg(), self._cfg(stimulus="am_noise"))
        self.assertIn("cue type tone→am_noise", "; ".join(diffs))


class TestCueStimulus(unittest.TestCase):
    """Proto 13 ``# cue_stimulus`` header (docs/decisions/0222)."""

    def test_am_session_round_trips(self):
        seq = TrialSequence(TrialConfig(max_trials=4, block_size=30, max_same_run=3),
                            seed=1)
        st = CueStimulus(STIM_AM_NOISE, 32.0, 2.5)
        log = Phase3Log(seq, animal="600", session_start_iso=_BASE.isoformat(),
                        stimulus=st, noise_gain_pct=70)
        log.cue_acked(0, 10, seed=99)
        snap, cfg = parse_csv_text(log.render_csv())
        self.assertEqual(snap.stimulus, st)
        self.assertEqual(cfg.stimulus, STIM_AM_NOISE)
        self.assertEqual(snap.rows[0].choice_cue_seed, "99")

    def test_tone_and_old_files_read_as_tone(self):
        snap, cfg = parse_csv_text(_log(n=2).render_csv())
        self.assertEqual(snap.stimulus, CueStimulus())
        old = "# phase3_session animal=600 proto=12\ntrial,correct_arm\n1,LEFT\n"
        snap, cfg = parse_csv_text(old)
        self.assertEqual(cfg.stimulus, "tone")


class TestAttemptEnding(unittest.TestCase):
    """Proto-14 attempt-ending columns (docs/decisions/0302): an older file has
    none and reads unchanged, with nothing back-filled."""

    def test_proto13_file_without_the_columns_reads_blank(self):
        old = ("# phase3_session animal=600 proto=13\n"
               "trial,correct_arm,outcome,choice_cue_seed,return_cue_seed\n"
               "1,LEFT,CORRECT,7,\n")
        snap, _cfg = parse_csv_text(old)
        row = snap.rows[0]
        self.assertEqual((row.outcome, row.choice_cue_seed), ("CORRECT", "7"))
        self.assertEqual((row.ended_by, row.interrupt_iso, row.interrupt_stage,
                          row.interrupt_cause), (None, None, None, None))


class TestDiscovery(unittest.TestCase):
    def _make_bundle(self, root, session_id):
        import os
        bundle = os.path.join(root, session_id)
        os.makedirs(os.path.join(bundle, "task"))
        # is_bundle wants a session_<name>.json manifest at the bundle root.
        with open(os.path.join(bundle, f"session_{session_id}.json"),
                  "w", encoding="utf-8") as fh:
            fh.write("{}")
        with open(os.path.join(bundle, "task", f"phase3_{session_id}.csv"),
                  "w", encoding="utf-8") as fh:
            fh.write(_log(n=1).render_csv())
        return bundle

    def test_lists_animal_sessions_newest_first_and_honors_ignore(self):
        import tempfile
        import shutil
        root = tempfile.mkdtemp()
        try:
            self._make_bundle(root, "600_20260720_090000")
            self._make_bundle(root, "600_20260723_120000")   # newer
            self._make_bundle(root, "601_20260722_100000")   # other rat
            self._make_bundle(root, "600_20260721_110000")   # will be ignored
            refs = discover_sessions(
                "600", roots=[root], ignore={"600_20260721_110000"})
            self.assertEqual([r.session_id for r in refs],
                             ["600_20260723_120000", "600_20260720_090000"])
            self.assertEqual(refs[0].label, "600 \u00b7 2026-07-23 12:00")
            self.assertTrue(refs[0].csv_path.endswith(".csv"))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_skips_bundles_labelled_test(self):
        # A bench run recorded under a real rat's id (docs/decisions/0254).
        import json
        import os
        import tempfile
        import shutil
        root = tempfile.mkdtemp()
        try:
            self._make_bundle(root, "600_20260720_090000")
            bench = self._make_bundle(root, "600_20260721_110000")
            with open(os.path.join(bench, "session_600_20260721_110000.json"),
                      "w", encoding="utf-8") as fh:
                json.dump({"test": True}, fh)
            refs = discover_sessions("600", roots=[root], ignore=set())
            self.assertEqual([r.session_id for r in refs],
                             ["600_20260720_090000"])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_blank_animal_yields_nothing(self):
        self.assertEqual(discover_sessions("", roots=["."]), [])


if __name__ == "__main__":
    unittest.main()
