"""
test_phase3_log.py - headless tests for the Phase 3 session data table.

Covers the plan built from the seed-deterministic sequence, the live event
fills, the corrected-timeline lick attribution (a reward lick lands after the
trial has advanced, so it must attach to the trial whose reward it collects),
and the CSV rendering. Pure stdlib; no hardware/Tk. See docs/decisions/0047.

Run from host/:  python -m unittest test_phase3_log
"""

from __future__ import annotations

import csv
import io
import unittest
from dataclasses import fields

from tmaze.core.cue_command import STIM_AM_NOISE, CueStimulus
from tmaze.core.phase3.debias import DebiasBlockConfig
from tmaze.core.phase3.phase3_log import (COLUMNS, Phase3Log, Phase3RowView, Phase3StateSnapshot,
                        _Row)
from tmaze.core.phase3.probe_blocks import ProbeBlockConfig
from tmaze.core.phase3.trial_sequence import (
    GEN_DEBIAS_BLOCKS, HIGH, LEFT, LOW, RIGHT, TrialConfig, TrialSequence)


def _seq(n=20, block=20, seed=123):
    return TrialSequence(TrialConfig(max_trials=n, block_size=block,
                                     max_same_run=3), seed=seed)


def _log(**kw):
    return Phase3Log(_seq(**kw), animal="RAT600",
                     session_start_iso="2026-07-23T12:00:00")


class TestColumns(unittest.TestCase):
    def test_columns_align_with_row_fields(self):
        # COLUMNS is "trial" + the _Row fields + the trial-edit lifecycle columns
        # (attempt/superseded/edit are row metadata, not _Row trial data;
        # docs/decisions/0119), in order, then the proto-13 seed fields and the
        # proto-14 attempt-ending fields appended after them (docs/decisions/
        # 0222, 0302); guards drift between the header and the rendered cells.
        trailing = ["choice_cue_seed", "return_cue_seed", "ended_by",
                    "interrupt_iso", "interrupt_stage", "interrupt_cause"]
        self.assertEqual(
            list(COLUMNS),
            ["trial"] + [f.name for f in fields(_Row) if f.name not in trailing]
            + ["attempt", "superseded", "edit"] + trailing)


class TestPlan(unittest.TestCase):
    def test_plan_matches_sequence(self):
        s = _seq()
        log = Phase3Log(s, animal="R", session_start_iso="t")
        self.assertEqual(len(log), len(s))
        for i, r in enumerate(log._rows):
            self.assertEqual(r.correct_arm,
                             "LEFT" if s.correct_arm(i) == LEFT else "RIGHT")
            self.assertEqual(r.choice_cue, s.choice_cue(i))
            self.assertEqual(r.return_cue_left, s.return_cue(LEFT, i))
            self.assertEqual(r.return_cue_right, s.return_cue(RIGHT, i))
            self.assertIn(r.choice_cue, (HIGH, LOW))
            # outcome fields start empty
            self.assertIsNone(r.chosen_arm)
            self.assertIsNone(r.rewarded)


class TestLifecycle(unittest.TestCase):
    def test_full_rewarded_trial_fills_fields(self):
        log = _log()
        log.trial_started(0, "t_start")
        log.choice_cue_started(0, "cc_on")
        log.choice_cue_stopped(0, "cc_off")
        log.choice_scored(0, "left", "CORRECT", "t_choice")
        log.reward_fired(0, "t_reward")
        log.return_cue_started(0, "right", HIGH, "rc_on")
        log.return_cue_stopped(0, "rc_off")
        log.trial_ended(0, "t_end")
        log.lick("t_lick", 12345)
        r = log._rows[0]
        self.assertEqual(r.chosen_arm, "LEFT")            # normalized to upper
        self.assertEqual(r.outcome, "CORRECT")
        self.assertEqual(r.rewarded, "1")
        self.assertEqual(r.return_arm_used, "RIGHT")
        self.assertEqual(r.return_cue_played, HIGH)
        self.assertEqual(r.trial_start_iso, "t_start")
        self.assertEqual(r.choice_time_iso, "t_choice")
        self.assertEqual(r.reward_cmd_iso, "t_reward")
        self.assertEqual(r.trial_end_iso, "t_end")
        self.assertEqual(r.lick_time_iso, "t_lick")
        self.assertEqual(r.lick_fw_ms, "12345")

    def test_unrewarded_trial_marks_zero_and_no_lick(self):
        log = _log()
        log.choice_scored(0, "right", "INCORRECT", "t_choice")
        # no reward_fired -> a stray lick must not attach anywhere
        log.lick("t_lick", 99)
        r = log._rows[0]
        self.assertEqual(r.rewarded, "0")
        self.assertIsNone(r.lick_time_iso)

    def test_topups_count_increments(self):
        # Lick top-ups at the well after the prime accumulate on the trial's
        # running count (ADR-0069); blank until the first top-up.
        log = _log()
        log.reward_fired(0, "t_reward")
        self.assertIsNone(log._rows[0].topups)
        log.topup_fired(0)
        log.topup_fired(0)
        self.assertEqual(log._rows[0].topups, "2")

    def test_reset_trial_clears_topups(self):
        log = _log()
        log.reward_fired(0, "t_reward")
        log.topup_fired(0)
        log.reset_trial(0)               # Repeat/Back clears live fields
        self.assertIsNone(log._rows[0].topups)

    def test_reward_magnitude_records_prime_and_topup_widths(self):
        # docs/decisions/0110: reward_fired/topup_fired also record the RAW pulse
        # widths (ms), appended as prime_ms + topup_ms_total (a running sum).
        log = _log()
        log.reward_fired(0, "t_reward", 500)
        self.assertEqual(log._rows[0].prime_ms, "500")
        self.assertIsNone(log._rows[0].topup_ms_total)
        log.topup_fired(0, 300)
        log.topup_fired(0, 300)
        self.assertEqual(log._rows[0].topups, "2")
        self.assertEqual(log._rows[0].topup_ms_total, "600")   # 300 + 300

    def test_reward_magnitude_columns_blank_without_widths(self):
        # A caller that omits pulse_ms (a pre-magnitude path) leaves the two new
        # cells blank while still counting the pulse/top-ups (back-compat).
        log = _log()
        log.reward_fired(0, "t_reward")
        log.topup_fired(0)
        self.assertIsNone(log._rows[0].prime_ms)
        self.assertIsNone(log._rows[0].topup_ms_total)
        self.assertEqual(log._rows[0].topups, "1")

    def test_reset_trial_clears_reward_magnitude(self):
        log = _log()
        log.reward_fired(0, "t_reward", 500)
        log.topup_fired(0, 300)
        log.reset_trial(0)
        self.assertIsNone(log._rows[0].prime_ms)
        self.assertIsNone(log._rows[0].topup_ms_total)

    def test_trial_start_keeps_first(self):
        log = _log()
        log.trial_started(0, "first")
        log.trial_started(0, "second")     # a later poke-and-retreat
        self.assertEqual(log._rows[0].trial_start_iso, "first")

    def test_skipped_return_records_none(self):
        log = _log()
        log.return_cue_started(0, "left", None, "rc_on")  # gate skipped the tone
        self.assertEqual(log._rows[0].return_cue_played, "NONE")
        self.assertEqual(log._rows[0].return_arm_used, "LEFT")


class TestLickAttribution(unittest.TestCase):
    def test_lick_attaches_across_advancement(self):
        # Reward fires on trial 0; the trial ends (index advances); the collection
        # lick arrives during trial 1 but must attach to trial 0.
        log = _log()
        log.reward_fired(0, "t_reward0")
        log.trial_ended(0, "t_end0")
        log.trial_started(1, "t_start1")
        log.lick("t_lick0", 111)
        self.assertEqual(log._rows[0].lick_time_iso, "t_lick0")
        self.assertIsNone(log._rows[1].lick_time_iso)

    def test_only_first_lick_counts(self):
        log = _log()
        log.reward_fired(0, "t_reward")
        log.lick("first", 1)
        log.lick("second", 2)             # extra licks at the well are ignored
        self.assertEqual(log._rows[0].lick_time_iso, "first")
        self.assertEqual(log._rows[0].lick_fw_ms, "1")

    def test_lick_without_fw_ms(self):
        log = _log()
        log.reward_fired(0, "t")
        log.lick("t_lick", None)
        self.assertEqual(log._rows[0].lick_fw_ms, "")


def _t(seconds):
    """An offset-aware stamp ``seconds`` after 12:00:00 (UTC-5)."""
    return (f"2026-12-15T12:{int(seconds // 60):02d}:{seconds % 60:06.3f}-05:00")


class TestLickOrder(unittest.TestCase):
    """DC02-LICK-ORDER (docs/decisions/0302): a lick received before the reward
    command is not that reward's collection, however late the task saw it."""

    def _rewarded(self):
        log = _log()
        log.reward_fired(0, _t(3.0))
        return log

    def test_normal_order_records_the_lick(self):
        log = self._rewarded()
        self.assertTrue(log.lick(_t(5.0), 5000))
        self.assertEqual(log._rows[0].lick_time_iso, _t(5.0))

    def test_earlier_lick_is_ignored_and_a_later_one_still_counts(self):
        log = self._rewarded()
        self.assertTrue(log.lick_precedes_reward(0, _t(0.5)))
        self.assertFalse(log.lick(_t(0.5), 500))        # delayed receipt of the early lick
        self.assertIsNone(log._rows[0].lick_time_iso)
        self.assertIsNone(log._rows[0].lick_fw_ms)
        self.assertTrue(log.lick(_t(5.0), 5000))
        self.assertEqual((log._rows[0].lick_time_iso, log._rows[0].lick_fw_ms),
                         (_t(5.0), "5000"))

    def test_early_lick_alone_leaves_collection_blank(self):
        log = self._rewarded()
        log.lick(_t(0.5), 500)
        self.assertIsNone(log._rows[0].lick_time_iso)
        self.assertEqual(_csv_data_rows(log.render_csv())[0]["lick_time_iso"], "")

    def test_equal_time_counts_and_unorderable_times_are_kept(self):
        log = self._rewarded()
        self.assertFalse(log.lick_precedes_reward(0, _t(3.0)))
        for bad in ("", "t_lick", "2026-12-15T12:00:01.000"):    # blank, text, naive
            self.assertFalse(log.lick_precedes_reward(0, bad))
        self.assertFalse(log.lick_precedes_reward(0, None))
        self.assertFalse(log.lick_precedes_reward(99, _t(0.5)))   # no such trial
        self.assertFalse(log.lick_precedes_reward(1, _t(0.5)))    # no reward yet

    def test_a_lick_after_a_replaced_newer_reward_is_not_an_older_collection(self):
        """Review B (DC08b checkpoint) P1: trial 0 rewarded, never licked; trial
        1 rewarded, then its attempt replaced without a cut time. The next lick
        belongs to trial 1's reward or to nothing, never to trial 0's."""
        log = _log(n=3)
        log.reward_fired(0, _t(1.0))
        log.reward_fired(1, _t(3.0))
        log.supersede_trial(1, "repeat")
        self.assertFalse(log.lick(_t(3.1), 3100))
        self.assertIsNone(log._rows[0].lick_time_iso)

    def test_interrupted_attempt_without_later_lick_has_no_collection(self):
        log = self._rewarded()
        log.supersede_trial(0, "repeat")
        self.assertFalse(log.lick(_t(5.0), 5000))
        self.assertIsNone(log._rows[0].lick_time_iso)


class TestAttemptInterruption(unittest.TestCase):
    """The proto-14 attempt-ending columns (docs/decisions/0302)."""

    def test_interruption_records_time_stage_and_cause_only(self):
        log = _log()
        log.trial_started(0, _t(1.0))
        self.assertTrue(log.attempt_interrupted(0, _t(2.0), "before_choice", "operator"))
        r = log._rows[0]
        self.assertEqual((r.ended_by, r.interrupt_iso, r.interrupt_stage,
                          r.interrupt_cause),
                         ("interrupted", _t(2.0), "before_choice", "operator"))
        # Unscored is not incorrect, and nothing else changed.
        self.assertIsNone(r.outcome)
        self.assertIsNone(r.chosen_arm)
        self.assertIsNone(r.trial_end_iso)

    def test_scored_choice_and_collection_survive_an_interrupted_return(self):
        log = _log()
        log.choice_scored(0, "left", "CORRECT", _t(2.0))
        log.reward_fired(0, _t(2.1))
        log.attempt_interrupted(0, _t(9.0), "return", "stop")
        log.lick(_t(4.0), 4000)
        r = log._rows[0]
        self.assertEqual((r.outcome, r.rewarded, r.lick_time_iso),
                         ("CORRECT", "1", _t(4.0)))
        self.assertIsNone(r.trial_end_iso)      # Stop time is never a return

    def test_first_interruption_wins(self):
        log = _log()
        log.attempt_interrupted(0, _t(2.0), "before_choice", "operator")
        self.assertFalse(log.attempt_interrupted(0, _t(8.0), "before_choice", "stop"))
        self.assertEqual(log._rows[0].interrupt_cause, "operator")
        self.assertEqual(log._rows[0].interrupt_iso, _t(2.0))

    def test_unknown_stage_cause_and_trial(self):
        log = _log()
        with self.assertRaises(ValueError):
            log.attempt_interrupted(0, _t(1.0), "nowhere", "stop")
        with self.assertRaises(ValueError):
            log.attempt_interrupted(0, _t(1.0), "return", "gremlins")
        self.assertFalse(log.attempt_interrupted(99, _t(1.0), "return", "stop"))
        self.assertIsNone(log._rows[0].ended_by)

    def test_repeat_preserves_the_interrupted_attempt_and_clears_the_live_row(self):
        log = _log(n=3)
        log.trial_started(0, _t(1.0))
        log.attempt_interrupted(0, _t(2.0), "before_choice", "operator")
        log.supersede_trial(0, "repeat")
        self.assertIsNone(log._rows[0].ended_by)
        rows = [r for r in _csv_data_rows(log.render_csv()) if r["trial"] == "1"]
        self.assertEqual([(r["superseded"], r["ended_by"], r["interrupt_stage"],
                           r["interrupt_cause"]) for r in rows],
                         [("1", "interrupted", "before_choice", "operator"),
                          ("", "", "", "")])

    def test_rendered_cells_snapshot_and_reader_round_trip(self):
        from tmaze.core.phase3 import phase3_log_reader as reader
        log = _log()
        log.attempt_interrupted(0, _t(2.0), "before_choice", "fault")
        self.assertEqual(log.snapshot(0, armed=True).rows[0].interrupt_cause, "fault")
        row = _csv_data_rows(log.render_csv())[0]
        self.assertEqual((row["ended_by"], row["interrupt_iso"]),
                         ("interrupted", _t(2.0)))
        snap, _cfg = reader.parse_csv_text(log.render_csv())
        self.assertEqual((snap.rows[0].ended_by, snap.rows[0].interrupt_stage),
                         ("interrupted", "before_choice"))

    def test_header_says_which_times_are_receipt_times(self):
        note = " ".join(ln for ln in _log().render_csv().split("\n")
                        if ln.startswith("# note: *_iso"))
        self.assertIn("lick_time_iso", note)
        self.assertIn("RECEIPT", note)


class TestFirmwareClockAcks(unittest.TestCase):
    """The proto-11 firmware-clock twins of the cue-onset / reward stamps
    (docs/decisions/0165), fed from the firmware's CUE,ON and SOL/REWARD echoes."""

    def test_cue_and_reward_acks_fill_their_cells(self):
        log = _log()
        log.choice_cue_started(0, "t_cue_on")
        log.cue_acked(0, 12100)
        log.reward_fired(0, "t_reward", 500)
        log.reward_acked(0, 12550)
        log.return_cue_acked(0, 12800)
        self.assertEqual(log._rows[0].choice_cue_on_fw_ms, "12100")
        self.assertEqual(log._rows[0].reward_cmd_fw_ms, "12550")
        self.assertEqual(log._rows[0].return_cue_on_fw_ms, "12800")

    def test_first_echo_wins(self):
        # A later echo (e.g. a lick top-up SOL, or a re-fired cue) must not
        # overwrite the prime / cue-onset firmware time already recorded.
        log = _log()
        log.cue_acked(0, 100)
        log.cue_acked(0, 200)
        log.reward_acked(0, 500)
        log.reward_acked(0, 600)             # top-up echo: ignored here
        log.return_cue_acked(0, 800)
        log.return_cue_acked(0, 900)
        self.assertEqual(log._rows[0].choice_cue_on_fw_ms, "100")
        self.assertEqual(log._rows[0].reward_cmd_fw_ms, "500")
        self.assertEqual(log._rows[0].return_cue_on_fw_ms, "800")

    def test_none_ms_leaves_cell_blank(self):
        log = _log()
        log.cue_acked(0, None)
        log.reward_acked(0, None)
        log.return_cue_acked(0, None)
        self.assertIsNone(log._rows[0].choice_cue_on_fw_ms)
        self.assertIsNone(log._rows[0].reward_cmd_fw_ms)
        self.assertIsNone(log._rows[0].return_cue_on_fw_ms)

    def test_out_of_range_index_is_ignored(self):
        log = _log(n=2)
        log.cue_acked(99, 123)               # no such trial -> no-op, no raise
        log.reward_acked(-1, 123)
        log.return_cue_acked(99, 123)
        for r in log._rows:
            self.assertIsNone(r.choice_cue_on_fw_ms)
            self.assertIsNone(r.reward_cmd_fw_ms)
            self.assertIsNone(r.return_cue_on_fw_ms)


class TestCueStimulus(unittest.TestCase):
    """Proto 13: the session's cue stimulus header + per-cue noise seeds
    (docs/decisions/0222)."""

    def _rows(self, log):
        body = [ln for ln in log.render_csv().split("\n") if ln and not ln.startswith("#")]
        return list(csv.DictReader(io.StringIO("\n".join(body))))

    def test_tone_session_header_and_blank_seeds(self):
        log = _log()
        log.cue_acked(0, 100)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertIn("# cue_stimulus cue_stimulus=tone cue_am_fast_hz= "
                      "cue_am_slow_hz= cue_am_gain_pct=", header)
        self.assertEqual(self._rows(log)[0]["choice_cue_seed"], "")
        self.assertEqual(log.snapshot(0, armed=True).stimulus, CueStimulus())

    def test_am_session_header_seeds_and_snapshot(self):
        st = CueStimulus(STIM_AM_NOISE, 32.0, 2.5)
        log = Phase3Log(_seq(), animal="R", session_start_iso="t",
                        stimulus=st, noise_gain_pct=60)
        log.cue_acked(0, 100, seed=2654435769)
        log.cue_acked(0, 200, seed=5)                  # first echo wins
        log.return_cue_acked(0, 800, seed=7)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertIn("# cue_stimulus cue_stimulus=am_noise cue_am_fast_hz=32 "
                      "cue_am_slow_hz=2.5 cue_am_gain_pct=60", header)
        row = self._rows(log)[0]
        self.assertEqual((row["choice_cue_seed"], row["return_cue_seed"]),
                         ("2654435769", "7"))
        self.assertEqual(row["edit"], "")               # v12 columns unmoved
        snap = log.snapshot(0, armed=True)
        self.assertEqual(snap.stimulus, st)
        self.assertEqual(snap.rows[0].choice_cue_seed, "2654435769")


class TestRender(unittest.TestCase):
    def test_csv_structure(self):
        log = _log(n=20)
        log.choice_scored(0, "left", "CORRECT", "t_choice")
        text = log.render_csv()
        lines = text.strip("\n").split("\n")
        comments = [ln for ln in lines if ln.startswith("#")]
        self.assertTrue(any("animal=RAT600" in ln for ln in comments))
        self.assertTrue(any("high_tone_is_left" in ln for ln in comments))
        # header row + 20 data rows follow the comments
        body = [ln for ln in lines if not ln.startswith("#")]
        self.assertEqual(body[0], ",".join(COLUMNS))
        self.assertEqual(len(body), 1 + 20)
        # each data row has exactly len(COLUMNS) cells
        for row in body[1:]:
            self.assertEqual(len(row.split(",")), len(COLUMNS))
        # trial 1's scored fields rendered
        first = body[1].split(",")
        self.assertEqual(first[0], "1")
        self.assertEqual(first[COLUMNS.index("chosen_arm")], "LEFT")
        self.assertEqual(first[COLUMNS.index("outcome")], "CORRECT")


class TestExtendAndAbandon(unittest.TestCase):
    """Append-only extension + operator-abandon rows (docs/decisions/0058/0059)."""

    def test_extend_to_appends_only_new_rows(self):
        s = _seq(n=20)
        log = Phase3Log(s, animal="R", session_start_iso="t")
        log.choice_scored(0, "left", "CORRECT", "t_choice")
        s.extend(20)
        self.assertEqual(log.extend_to(s), 20)
        self.assertEqual(len(log), 40)
        # the already-scored row is untouched
        self.assertEqual(log._rows[0].outcome, "CORRECT")
        # the new rows carry the extended plan and start unscored
        for i in range(20, 40):
            self.assertEqual(log._rows[i].correct_arm,
                             "LEFT" if s.correct_arm(i) == LEFT else "RIGHT")
            self.assertEqual(log._rows[i].choice_cue, s.choice_cue(i))
            self.assertIsNone(log._rows[i].outcome)

    def test_extend_to_is_idempotent_when_no_growth(self):
        s = _seq(n=20)
        log = Phase3Log(s, animal="R", session_start_iso="t")
        self.assertEqual(log.extend_to(s), 0)   # sequence not grown -> nothing added
        self.assertEqual(len(log), 20)

    def test_trial_abandoned_sets_outcome_and_end(self):
        log = _log()
        log.trial_abandoned(2, "t_end")
        self.assertEqual(log._rows[2].outcome, "ABANDONED")
        self.assertEqual(log._rows[2].trial_end_iso, "t_end")

    def test_trial_abandoned_never_overwrites_a_score(self):
        log = _log()
        log.choice_scored(1, "left", "CORRECT", "t_choice")
        log.trial_abandoned(1, "t_end")
        self.assertEqual(log._rows[1].outcome, "CORRECT")   # scored row preserved

    def test_skip_of_scored_trial_fills_trial_end_iso(self):
        """T3: Skipping an already-scored trial (whose loop had not yet closed)
        keeps its outcome but fills the blank trial_end_iso, so the row carries a
        real end stamp for the ITI/dead-time math."""
        log = _log()
        log.choice_scored(1, "left", "CORRECT", "t_choice")
        self.assertIsNone(log._rows[1].trial_end_iso)
        log.trial_abandoned(1, "t_skip")
        self.assertEqual(log._rows[1].outcome, "CORRECT")     # score untouched
        self.assertEqual(log._rows[1].trial_end_iso, "t_skip")  # end now stamped

    def test_skip_does_not_overwrite_an_existing_end(self):
        """A trial that already closed keeps its original end time on a later
        abandon (never overwritten)."""
        log = _log()
        log.choice_scored(1, "left", "CORRECT", "t_choice")
        log.trial_ended(1, "t_end")
        log.trial_abandoned(1, "t_skip")
        self.assertEqual(log._rows[1].trial_end_iso, "t_end")

    def test_planned_trials_header_reflects_extension(self):
        s = _seq(n=20)
        log = Phase3Log(s, animal="R", session_start_iso="t")
        s.extend(20)
        log.extend_to(s)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("planned_trials=40" in ln for ln in header))

    def test_header_records_reward_params(self):
        # The reward pulse width + max top-ups used this run are stamped in the
        # header for reproducibility (FW-0024/ADR-0069).
        log = Phase3Log(_seq(), animal="R", session_start_iso="t",
                        reward_pulse_ms=250, max_topups=4)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("reward_pulse_ms=250" in ln for ln in header))
        self.assertTrue(any("max_topups=4" in ln for ln in header))

    def test_header_records_max_alt_run(self):
        # The anti-alternation cap is stamped in the header for reproducibility
        # (docs/decisions/0126).
        seq = TrialSequence(TrialConfig(max_trials=20, block_size=20,
                                        max_same_run=4, max_alt_run=4), seed=123)
        log = Phase3Log(seq, animal="R", session_start_iso="t")
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("max_alt_run=4" in ln for ln in header))

    def test_header_stamps_canonical_session_t0_when_set(self):
        # The manifest anchor (Start Session; host wall+mono+iso) is stamped into
        # the header so the file self-anchors to the one shared instant (ADR-0124).
        log = Phase3Log(_seq(), animal="R", session_start_iso="2026-07-23T12:00:00",
                        session_t0={"iso": "2026-07-23T12:00:05.250",
                                    "wall": 1753272005.25, "mono": 999.5})
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("session_t0_iso=2026-07-23T12:00:05.250" in ln
                            for ln in header))
        self.assertTrue(any("session_t0_wall=1753272005.25" in ln for ln in header))
        self.assertTrue(any("session_t0_mono=999.5" in ln for ln in header))
        # The gate-arm time is still recorded (as a labeled secondary event).
        self.assertTrue(any("session_start_iso=2026-07-23T12:00:00" in ln
                            for ln in header))

    def test_header_omits_session_t0_when_absent(self):
        # A manual arm (no coordinated session) has no anchor: no session_t0 line.
        header = [ln for ln in _log().render_csv().split("\n") if ln.startswith("#")]
        self.assertFalse(any("session_t0_iso=" in ln for ln in header))


class TestSnapshot(unittest.TestCase):
    def test_rowview_fields_align(self):
        # Phase3RowView is "trial" + the _Row fields, in order; guards drift
        # between the live row and the published view (like TestColumns).
        self.assertEqual([f.name for f in fields(Phase3RowView)],
                         ["trial"] + [f.name for f in fields(_Row)])

    def test_snapshot_mirrors_rows_and_plan(self):
        s = _seq(n=20)
        log = Phase3Log(s, animal="R", session_start_iso="t")
        snap = log.snapshot(0, armed=True)
        self.assertIsInstance(snap, Phase3StateSnapshot)
        self.assertEqual(snap.total, len(log))
        self.assertEqual(len(snap.rows), len(log))
        self.assertEqual(snap.rows[0].trial, 1)
        self.assertEqual(snap.rows[-1].trial, len(log))
        for view, row in zip(snap.rows, log._rows):
            self.assertEqual(view.correct_arm, row.correct_arm)
            self.assertEqual(view.choice_cue, row.choice_cue)
            self.assertEqual(view.return_cue_left, row.return_cue_left)
            self.assertEqual(view.return_cue_right, row.return_cue_right)
        # run/tone metadata comes straight off the sequence config
        self.assertEqual(snap.seed, s.seed)
        self.assertEqual(snap.high_tone_is_left, s.cfg.high_tone_is_left)
        self.assertEqual(snap.high_tone_hz, s.cfg.high_tone_hz)
        self.assertEqual(snap.low_tone_hz, s.cfg.low_tone_hz)

    def test_snapshot_is_decoupled(self):
        # A snapshot copies rows by value, so mutating the log afterwards must not
        # change the already-published snapshot; a fresh snapshot does reflect it.
        log = _log()
        before = log.snapshot(0, armed=True)
        self.assertIsNone(before.rows[0].outcome)
        log.choice_scored(0, "left", "CORRECT", "t_choice")
        self.assertIsNone(before.rows[0].outcome)          # frozen freeze
        after = log.snapshot(0, armed=True)
        self.assertEqual(after.rows[0].outcome, "CORRECT")  # new snapshot sees it
        self.assertEqual(after.rows[0].chosen_arm, "LEFT")

    def test_snapshot_current_index_and_armed(self):
        log = _log()
        armed = log.snapshot(3, armed=True)
        self.assertEqual(armed.current_index, 3)
        self.assertTrue(armed.armed)
        disarmed = log.snapshot(3, armed=False)
        self.assertFalse(disarmed.armed)

    def test_snapshot_carries_cap_reached(self):
        # The controller's ADR-0190 cap record rides on the published snapshot so
        # the Rig-view banner / Stop button can alert (docs/decisions/0190).
        log = _log()
        self.assertIsNone(log.snapshot(0, armed=True).cap_reached)  # default
        hit = {"reason": "trials", "completed": 120, "max_trials": 120,
               "max_minutes": 45.0, "elapsed_s": 1830.0}
        self.assertEqual(log.snapshot(0, armed=True, cap_reached=hit).cap_reached,
                         hit)

    def test_snapshot_carries_excursions(self):
        # The controller's excursion rows ride on the snapshot for the Metrics
        # tab (docs/decisions/0236); none passed = an empty tuple.
        from tmaze.core.phase3.excursion_log import (
            ExcursionLog, OUTCOME_DENIED, TYPE_NON_STEM)
        log = _log()
        self.assertEqual(log.snapshot(0, armed=True).excursions, ())
        ex = ExcursionLog(animal="RAT600", session_id="s", session_start_iso="t")
        ex.append(iso="t1", type=TYPE_NON_STEM, side="left",
                  outcome=OUTCOME_DENIED)
        snap = log.snapshot(0, armed=True, excursions=ex.rows)
        ex.append(iso="t2", type=TYPE_NON_STEM, side="right",
                  outcome=OUTCOME_DENIED)
        self.assertEqual(len(snap.excursions), 1)          # frozen at publish
        self.assertEqual(snap.excursions[0].side, "LEFT")


def _debias_seq(n=40, seed=3):
    cfg = TrialConfig(max_trials=n, block_size=20, max_same_run=4,
                      generator=GEN_DEBIAS_BLOCKS,
                      debias=DebiasBlockConfig(window=8, min_errors=4,
                                               trigger_bias=0.3, exit_consecutive=3,
                                               max_block_len=6))
    return TrialSequence(cfg, seed=seed)


class TestDebiasLogging(unittest.TestCase):
    def test_new_columns_exist_in_order(self):
        # The six closed-loop columns, then the two reward-magnitude columns
        # (docs/decisions/0110), then the unrewarded-probe markers (probe +
        # probe_trigger; docs/decisions/0115-probe, 0134), then the firmware-clock
        # cue/reward twins (docs/decisions/0165 choice+reward, 0166 return), then
        # the trial-edit lifecycle columns (docs/decisions/0119), then the AM
        # noise seeds (docs/decisions/0222), then how the attempt ended
        # (docs/decisions/0302), in order.
        self.assertEqual(COLUMNS[-22:],
                         ("sched_state", "block_id", "block_trigger", "bias",
                          "block_kind", "alt_rate", "prime_ms", "topup_ms_total",
                          "probe", "probe_trigger",
                          "choice_cue_on_fw_ms", "reward_cmd_fw_ms",
                          "return_cue_on_fw_ms",
                          "attempt", "superseded", "edit",
                          "choice_cue_seed", "return_cue_seed",
                          "ended_by", "interrupt_iso", "interrupt_stage",
                          "interrupt_cause"))

    def test_header_bumped_to_proto14_with_generator(self):
        header = [ln for ln in _log().render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("proto=14" in ln for ln in header))
        self.assertTrue(any("generator=balanced" in ln for ln in header))
        # A balanced session records no closed-loop params.
        self.assertFalse(any("debias_blocks" in ln for ln in header))

    def test_balanced_generator_leaves_debias_columns_blank(self):
        log = _log()
        log.choice_scored(0, "left", "CORRECT", "t0")
        log.set_decision(0)                       # no-op for the balanced generator
        r = log._rows[0]
        self.assertIsNone(r.sched_state)
        self.assertIsNone(r.block_id)
        self.assertIsNone(r.block_trigger)
        self.assertIsNone(r.bias)
        self.assertEqual(log.snapshot(1, armed=True).generator, "balanced")

    def test_debias_header_and_columns_are_filled(self):
        seq = _debias_seq(n=40)
        log = Phase3Log(seq, animal="RAT600", session_start_iso="t")
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("generator=debias_blocks" in ln for ln in header))
        self.assertTrue(any("debias_blocks window=" in ln for ln in header))
        self.assertTrue(any("closed-loop" in ln for ln in header))   # seed caveat

        saw_block = False
        for i in range(40):
            seq.commit(i)
            log.set_decision(i)
            state = seq.trial_meta(i)["sched_state"]
            correct = seq.correct_arm(i)
            chosen = RIGHT if state == "INTERVENTION" else LEFT
            side = "left" if chosen == LEFT else "right"
            outcome = "CORRECT" if chosen == correct else "INCORRECT"
            log.choice_scored(i, side, outcome, f"t{i}")
            seq.record_outcome(i, correct, chosen)
            log.set_decision(i)
            r = log._rows[i]
            self.assertIn(r.sched_state, ("NORMAL", "INTERVENTION"))
            self.assertIsNotNone(r.bias)                # every decided trial logs b
            if r.sched_state == "INTERVENTION":
                saw_block = True
                self.assertIsNotNone(r.block_id)
                self.assertEqual(r.block_trigger, "auto")
        self.assertTrue(saw_block)                      # a corrective block ran
        snap = log.snapshot(40, armed=True)
        self.assertEqual(snap.generator, "debias_blocks")
        self.assertGreater(snap.trigger_bias, 0.0)

    def test_refresh_provisional_realigns_future_rows_after_block(self):
        # A corrective block inserts forced trials without consuming the spine, so
        # after it the display rows for not-yet-run trials must be re-aligned to the
        # spine cursor - otherwise the ribbon shows stale/opposite cues even back in
        # NORMAL mode (docs/decisions/0096).
        cfg = TrialConfig(max_trials=40, block_size=20, max_same_run=4,
                          generator=GEN_DEBIAS_BLOCKS,
                          debias=DebiasBlockConfig(window=10, min_errors=100,
                                                   exit_consecutive=3,
                                                   max_block_len=50))
        seq = TrialSequence(cfg, seed=1)
        log = Phase3Log(seq, animal="RAT600", session_start_iso="t")
        # 3 NORMAL trials, then a manual 4-trial forced-RIGHT block (no spine used).
        for i in range(3):
            seq.commit(i)
            c = seq.correct_arm(i)
            seq.record_outcome(i, c, c)
        seq.force_block(RIGHT)
        for i in range(3, 7):
            seq.commit(i)
            seq.record_outcome(i, RIGHT, LEFT)          # never comply
        seq.end_block()
        seq.commit(7)                                   # first NORMAL after block
        # Re-align the display from the current trial (7) onward.
        log.refresh_provisional(7)
        # The current trial's row is finalized (committed side + NORMAL context).
        self.assertEqual(log._rows[7].sched_state, "NORMAL")
        # A future row now reflects the spine-cursor provisional, which equals the
        # side that trial actually commits to (the fix; pre-fix it showed seq[8]).
        row8_cue = log._rows[8].choice_cue
        self.assertEqual(seq.commit(8), seq.seq[4])     # trial 8 == next spine slot
        self.assertEqual(row8_cue, seq.choice_cue(8))   # displayed == committed cue


def _csv_data_rows(text):
    """The rendered CSV's data rows (skip the ``#`` header) as dicts."""
    body = "\n".join(ln for ln in text.splitlines() if not ln.startswith("#"))
    return list(csv.DictReader(io.StringIO(body)))


class TestTrialEditArchive(unittest.TestCase):
    """Trial edits (Repeat/Back) preserve the animal's real attempt instead of
    erasing it (bug #260810, docs/decisions/0119)."""

    def test_supersede_archives_scored_attempt_and_clears_live(self):
        log = _log()
        log.choice_scored(0, "left", "CORRECT", "t_choice")
        log.reward_fired(0, "t_reward", 500)
        res = log.supersede_trial(0, "repeat")
        self.assertIsNotNone(res)
        self.assertEqual(res.outcome, "CORRECT")
        self.assertFalse(res.probe)
        # The real attempt is preserved in the archive...
        self.assertEqual(len(log._archive), 1)
        idx, attempt, edit, row = log._archive[0]
        self.assertEqual((idx, attempt, edit), (0, 1, ""))
        self.assertEqual(row.outcome, "CORRECT")
        self.assertEqual(row.chosen_arm, "LEFT")
        # ...and the live row is cleared for the re-run (attempt bumped, planned
        # cue columns kept).
        self.assertEqual(log._attempt[0], 2)
        self.assertEqual(log._edit[0], "repeat")
        self.assertIsNone(log._rows[0].outcome)
        self.assertIsNone(log._rows[0].reward_cmd_iso)
        self.assertIsNotNone(log._rows[0].correct_arm)

    def test_supersede_empty_row_preserves_nothing(self):
        # Nothing recorded yet -> nothing to archive; the row is just cleared and
        # the attempt counter is untouched.
        log = _log()
        self.assertIsNone(log.supersede_trial(0, "back"))
        self.assertEqual(log._archive, [])
        self.assertEqual(log._attempt[0], 1)

    def test_supersede_drops_pending_lick_pointer(self):
        log = _log()
        log.reward_fired(0, "t_reward")     # arms the pending-lick pointer at 0
        log.supersede_trial(0, "repeat")
        # A stale collection lick must not attach to the reset row.
        self.assertFalse(log.lick("t_lick", 10))

    def test_render_is_one_row_per_attempt(self):
        log = _log(n=3)
        log.choice_scored(0, "left", "CORRECT", "t0")
        log.supersede_trial(0, "repeat")
        log.choice_scored(0, "right", "INCORRECT", "t0b")   # the re-run
        rows = _csv_data_rows(log.render_csv())
        # 3 planned trials + 1 preserved attempt = 4 rows.
        self.assertEqual(len(rows), 4)
        t1 = [r for r in rows if r["trial"] == "1"]
        self.assertEqual(len(t1), 2)
        first, second = t1          # render sorts by (trial, attempt)
        self.assertEqual((first["attempt"], first["superseded"]), ("1", "1"))
        self.assertEqual(first["outcome"], "CORRECT")
        self.assertEqual(first["chosen_arm"], "LEFT")
        self.assertEqual((second["attempt"], second["superseded"]), ("2", ""))
        self.assertEqual(second["edit"], "repeat")
        self.assertEqual(second["outcome"], "INCORRECT")
        self.assertEqual(second["chosen_arm"], "RIGHT")
        # The untouched trials each render exactly once, attempt 1, not superseded.
        others = [r for r in rows if r["trial"] in ("2", "3")]
        self.assertEqual(len(others), 2)
        for r in others:
            self.assertEqual((r["attempt"], r["superseded"], r["edit"]),
                             ("1", "", ""))

    def test_probe_attempt_reports_probe_in_result(self):
        # A superseded scored probe attempt is flagged so the shell can un-count
        # the probe tally too.
        log = _log()
        log.choice_scored(0, "left", "CORRECT", "t0")
        log._rows[0].probe = "1"
        res = log.supersede_trial(0, "back")
        self.assertIsNotNone(res)
        self.assertTrue(res.probe)

    def test_snapshot_exposes_superseded_rows_for_water(self):
        # The archived attempt is published on ``superseded_rows`` (keyed to its
        # trial, its reward fields intact) so the water tally can count it, while
        # ``rows`` stays one-per-trial (docs/decisions/0172; L1).
        log = _log(n=3)
        self.assertEqual(log.snapshot(0, armed=True).superseded_rows, ())
        log.choice_scored(0, "left", "CORRECT", "t0")
        log.reward_fired(0, "t_reward", 500)
        log.supersede_trial(0, "repeat")
        log.choice_scored(0, "right", "INCORRECT", "t0b")   # the re-run
        snap = log.snapshot(1, armed=True)
        # rows is still one per planned trial (the re-run overwrote the live row).
        self.assertEqual(len(snap.rows), 3)
        self.assertEqual(snap.rows[0].outcome, "INCORRECT")
        # ...and the preserved rewarded attempt rides on superseded_rows.
        self.assertEqual(len(snap.superseded_rows), 1)
        sup = snap.superseded_rows[0]
        self.assertEqual(sup.trial, 1)
        self.assertEqual(sup.outcome, "CORRECT")
        self.assertEqual(sup.rewarded, "1")
        self.assertEqual(sup.prime_ms, "500")


def _probe_log(block_len=10, windows=((40, 60),), seed=123):
    cfg = TrialConfig(max_trials=60, block_size=20, max_same_run=3,
                      probe=ProbeBlockConfig(enabled=True, block_len=block_len,
                                             windows=windows))
    seq = TrialSequence(cfg, seed=seed)
    return Phase3Log(seq, animal="RAT600", session_start_iso="t"), seq


class TestProbeDisableLogging(unittest.TestCase):
    """The mid-session probe on/off gate surfaced in the snapshot + CSV header
    (docs/decisions/0137)."""

    def test_snapshot_carries_probe_armed(self):
        log, seq = _probe_log()
        self.assertTrue(log.snapshot(0, armed=True).probe_armed)
        seq.set_probe_armed(False)
        self.assertFalse(log.snapshot(0, armed=True).probe_armed)

    def test_header_records_probe_plan(self):
        log, _seq = _probe_log(block_len=10, windows=((30, 70),))
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("probe_enabled=True" in ln for ln in header))
        self.assertTrue(any("probe_block_len=10" in ln for ln in header))
        self.assertTrue(any("probe_windows=30-70" in ln for ln in header))
        # No manual-disable caveat until the operator actually disables.
        self.assertFalse(any("manually DISABLED" in ln for ln in header))

    def test_header_records_drawn_start_trial(self):
        # The random start drawn in each window is in the header (ADR-0233).
        log, seq = _probe_log(windows=((30, 70),))
        (start,) = seq.probe_start_trials
        self.assertTrue(30 <= start <= 70)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("probe_start_rule=random_start" in ln for ln in header))
        self.assertTrue(any(f"probe_start_trials={start}" in ln for ln in header))

    def test_snapshot_carries_probe_start_and_fired(self):
        log, seq = _probe_log(windows=((5, 5),))
        snap = log.snapshot(0, armed=True)
        self.assertEqual(snap.probe_start_trials, (5,))
        self.assertEqual(snap.probe_fired_trials, (0,))
        seq.commit(6)
        seq.probe_trigger_on_score(6, correct=True, intervention_active=False)
        self.assertEqual(log.snapshot(7, armed=True).probe_fired_trials, (7,))

    def test_header_flags_manual_disable(self):
        log, seq = _probe_log()
        seq.set_probe_armed(False)
        header = [ln for ln in log.render_csv().split("\n") if ln.startswith("#")]
        self.assertTrue(any("manually DISABLED" in ln for ln in header))

    def test_header_omits_probe_line_when_disabled(self):
        # A run with probes off in config carries no probe_blocks header line.
        header = [ln for ln in _log().render_csv().split("\n") if ln.startswith("#")]
        self.assertFalse(any("probe_enabled=" in ln for ln in header))


class TestUncuedCount(unittest.TestCase):
    """The snapshot's cumulative UNCUED tally counts live AND archived attempts,
    so it survives the re-run overwriting the live row (docs/decisions/0171)."""

    def test_live_uncued_row_is_counted(self):
        log = _log()
        log.choice_scored(0, "left", "UNCUED", "t0")
        self.assertEqual(log.snapshot(0, armed=True).uncued, 1)

    def test_archived_uncued_survives_the_rerun(self):
        log = _log()
        log.choice_scored(0, "left", "UNCUED", "t0")     # uncued attempt
        log.supersede_trial(0, "uncued")                 # archived on the return lap
        self.assertEqual(log.snapshot(0, armed=True).uncued, 1)   # archive still counts
        log.choice_scored(0, "right", "CORRECT", "t0b")  # the re-run scores cued
        snap = log.snapshot(0, armed=True)
        self.assertEqual(snap.uncued, 1)                 # live=CORRECT + archived UNCUED
        self.assertEqual(snap.rows[0].outcome, "CORRECT")

    def test_no_uncued_on_a_clean_session(self):
        log = _log()
        log.choice_scored(0, "left", "CORRECT", "t0")
        self.assertEqual(log.snapshot(0, armed=True).uncued, 0)


if __name__ == "__main__":
    unittest.main()
