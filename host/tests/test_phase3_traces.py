"""
test_phase3_traces.py - headless tests for the Phase 3 live-trace core.

Covers ``phase3_traces.build_traces`` (docs/decisions/0114) over deterministic
snapshots (build a Phase3Log, fill trials via its public methods incl.
``trial_started`` / ``trial_ended`` for the dead-time ITI, ``.snapshot()``): the
wall-clock time axis, the rolling median inter-trial interval and its threshold
crossing, the out-of-block strategy rates (side bias, behavioural alternation),
min-denominator gating, intervention-block spans, and the undefined-without-
errors directional bias. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_phase3_traces
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from tmaze.core.phase3.excursion_log import (
    OUTCOME_DENIED, OUTCOME_SCORED, OUTCOME_UNCUED, TYPE_NON_STEM, TYPE_UP_STEM,
    ExcursionLog)
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import CORRECT, INCORRECT
from tmaze.core.phase3.phase3_traces import (
    DEFAULT_DISENGAGED_GAP_S, DEFAULT_MIN_DEN, BlockSpan, NonstemGap, TraceResult,
    build_traces)
from tmaze.core.phase3.trial_sequence import (
    HIGH, LEFT, LOW, RIGHT, TrialConfig, TrialSequence)

_BASE = datetime(2026, 7, 23, 12, 0, 0)


def _iso(sec: float) -> str:
    """An ISO stamp ``sec`` seconds after the fixed session base."""
    return (_BASE + timedelta(seconds=sec)).isoformat()


def _seq(n=30, block=30, seed=123, high_tone_is_left=True):
    return TrialSequence(
        TrialConfig(max_trials=n, block_size=block, max_same_run=3,
                    high_tone_is_left=high_tone_is_left),
        seed=seed)


def _log(**kw):
    return Phase3Log(_seq(**kw), animal="RAT600",
                     session_start_iso=_BASE.isoformat())


def _fill(log, index, chosen, outcome, *, start_s, end_s, rewarded=None):
    """Fill trial ``index`` end to end with explicit start/end stamps so the
    dead-time ITI (start[N] - end[N-1]) is deterministic. ``chosen`` is the
    task-events side string ("left"/"right")."""
    log.trial_started(index, _iso(start_s))
    # A choice midway between start and end (its exact time is irrelevant here).
    log.choice_scored(index, chosen, outcome, _iso((start_s + end_s) / 2.0))
    if rewarded is None:
        rewarded = outcome == CORRECT
    if rewarded:
        log.reward_fired(index, _iso((start_s + end_s) / 2.0))
    log.trial_ended(index, _iso(end_s))


class TestEmpty(unittest.TestCase):
    def test_none_snapshot_is_empty(self):
        r = build_traces(None)
        self.assertIsInstance(r, TraceResult)
        self.assertEqual(len(r), 0)
        self.assertEqual(r.blocks, [])
        self.assertIsNone(r.t0_iso)

    def test_freshly_armed_has_no_points(self):
        r = build_traces(_log(n=10).snapshot(0, armed=True))
        self.assertEqual(len(r), 0)


class TestTimeAxis(unittest.TestCase):
    def test_time_is_monotonic_and_zero_based(self):
        log = _log(n=10)
        # Trials every ~30 s (10 s dead time + 20 s in-trial).
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(4, armed=True))
        self.assertEqual(len(r), 4)
        self.assertEqual(r.trial, [1, 2, 3, 4])
        self.assertEqual(r.t[0], 0.0)                 # first start == t0
        self.assertEqual(r.t, sorted(r.t))            # monotonic
        self.assertAlmostEqual(r.t[1], 30.0)


class TestITI(unittest.TestCase):
    def test_dead_time_median_and_threshold_crossing(self):
        # Three short (~5 s) dead times, then one long (~60 s) gap. With a small
        # window the rolling median tracks the recent long gaps and crosses the
        # default disengaged line; cumulatively it stays below it.
        log = _log(n=10)
        _fill(log, 0, "left", CORRECT, start_s=0, end_s=20)
        _fill(log, 1, "left", CORRECT, start_s=25, end_s=45)     # ITI 5
        _fill(log, 2, "left", CORRECT, start_s=50, end_s=70)     # ITI 5
        _fill(log, 3, "left", CORRECT, start_s=130, end_s=150)   # ITI 60
        _fill(log, 4, "left", CORRECT, start_s=210, end_s=230)   # ITI 60
        r = build_traces(log.snapshot(5, armed=True), window_n=2)
        # trial 1 has no predecessor -> no ITI sample -> None.
        self.assertIsNone(r.iti_med_s[0])
        # trials 2,3 -> gaps [5,5] -> median 5.
        self.assertAlmostEqual(r.iti_med_s[2], 5.0)
        # trials 4,5 -> gaps [60,60] -> median 60, above the disengaged line.
        self.assertAlmostEqual(r.iti_med_s[4], 60.0)
        self.assertGreater(r.iti_med_s[4], DEFAULT_DISENGAGED_GAP_S)

    def test_iti_window_independent_of_rate_window(self):
        # Gaps are [-, 5, 5, 60, 60] across trials 1..5. A short ITI window (2)
        # tracks only the recent long gaps (median 60), while the rate window can
        # stay large; passing a large ITI window (or None) instead folds in the
        # early short gaps (median of [5,5,60,60] = 32.5). The two windows are
        # independent.
        log = _log(n=10)
        _fill(log, 0, "left", CORRECT, start_s=0, end_s=20)
        _fill(log, 1, "left", CORRECT, start_s=25, end_s=45)     # ITI 5
        _fill(log, 2, "left", CORRECT, start_s=50, end_s=70)     # ITI 5
        _fill(log, 3, "left", CORRECT, start_s=130, end_s=150)   # ITI 60
        _fill(log, 4, "left", CORRECT, start_s=210, end_s=230)   # ITI 60
        snap = log.snapshot(5, armed=True)
        short = build_traces(snap, window_n=20, iti_window_n=2)
        wide = build_traces(snap, window_n=20, iti_window_n=20)
        self.assertAlmostEqual(short.iti_med_s[-1], 60.0)
        self.assertAlmostEqual(wide.iti_med_s[-1], 32.5)
        # The rate window is untouched by the ITI window: accuracy matches.
        self.assertEqual(short.accuracy[-1], wide.accuracy[-1])
        self.assertEqual(short.window_n, 20)
        self.assertEqual(short.iti_window_n, 2)

    def test_iti_window_defaults_to_main_window(self):
        log = _log(n=10)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        res = build_traces(log.snapshot(4, armed=True), window_n=7)
        self.assertEqual(res.iti_window_n, 7)   # None -> follows window_n

    def test_negative_gap_dropped(self):
        # A trial that "starts" before the previous one ended (clock anomaly) is
        # not folded into the ITI - here trial 2 has no other sample, so None.
        log = _log(n=10)
        _fill(log, 0, "left", CORRECT, start_s=0, end_s=50)
        _fill(log, 1, "left", CORRECT, start_s=40, end_s=90)   # start < prev end
        r = build_traces(log.snapshot(2, armed=True))
        self.assertIsNone(r.iti_med_s[1])


class TestStrategy(unittest.TestCase):
    def test_side_bias_all_left(self):
        log = _log(n=10)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(4, armed=True))
        self.assertAlmostEqual(r.side_bias_left[-1], 1.0)

    def test_switch_rate_alternating(self):
        # Strict L,R,L,R,... over consecutive out-of-block trials -> the animal
        # switched on every adjacent own-pair -> switch rate 1.0.
        log = _log(n=10)
        sides = ["left", "right", "left", "right", "left"]
        for i, s in enumerate(sides):
            _fill(log, i, s, CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(5, armed=True))
        self.assertAlmostEqual(r.switch_rate[-1], 1.0)

    def test_win_stay_all_stay_after_correct(self):
        # Always LEFT, always CORRECT -> every post-correct pair stayed -> 1.0;
        # no incorrect trials -> lose_shift undefined (None).
        log = _log(n=10)
        for i in range(5):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(5, armed=True))
        self.assertAlmostEqual(r.win_stay[-1], 1.0)
        self.assertIsNone(r.lose_shift[-1])


class TestGating(unittest.TestCase):
    def test_min_den_gates_early_window(self):
        # With min_den=3, the first two completed trials have too small a
        # denominator to report accuracy; the third fills it.
        log = _log(n=10)
        for i in range(3):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(3, armed=True), min_den=3)
        self.assertIsNone(r.accuracy[0])
        self.assertIsNone(r.accuracy[1])
        self.assertAlmostEqual(r.accuracy[2], 1.0)
        self.assertEqual(DEFAULT_MIN_DEN, 3)


class TestDirBias(unittest.TestCase):
    def test_none_without_errors(self):
        # All correct -> no directional errors -> signed bias undefined (None).
        log = _log(n=10)
        for i in range(4):
            side = "left" if log._rows[i].correct_arm == "LEFT" else "right"
            _fill(log, i, side, CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(4, armed=True))
        self.assertIsNone(r.dir_bias[-1])

    def test_left_pull_is_positive(self):
        # Force every trial to be a LEFT pull (cued/correct RIGHT, chose LEFT):
        # signed bias = +1. Drive off the plan's correct_arm, picking trials the
        # plan marks RIGHT-correct.
        log = _log(n=40)
        filled = 0
        i = 0
        while filled < 4 and i < len(log):
            if log._rows[i].correct_arm == "RIGHT":
                _fill(log, i, "left", INCORRECT,
                      start_s=30 * filled, end_s=30 * filled + 20)
                filled += 1
            i += 1
        r = build_traces(log.snapshot(len(log), armed=True))
        self.assertEqual(filled, 4)
        self.assertAlmostEqual(r.dir_bias[-1], 1.0)


class TestPerTrialMarks(unittest.TestCase):
    """The raw per-trial marks behind the choice raster (docs/decisions/0127):
    one entry per completed trial, parallel to ``trial``."""

    def test_marks_parallel_and_carry_side_and_outcome(self):
        # A mixed sequence: L correct, R incorrect, R correct, L incorrect.
        log = _log(n=10)
        seq = [("left", CORRECT), ("right", INCORRECT),
               ("right", CORRECT), ("left", INCORRECT)]
        for i, (side, outcome) in enumerate(seq):
            _fill(log, i, side, outcome, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(4, armed=True))
        # Every mark list is parallel to trial.
        self.assertEqual(len(r.choice), len(r.trial))
        self.assertEqual(len(r.correct), len(r.trial))
        self.assertEqual(len(r.probe), len(r.trial))
        self.assertEqual(len(r.oob), len(r.trial))
        self.assertEqual(r.choice, ["LEFT", "RIGHT", "RIGHT", "LEFT"])
        self.assertEqual(r.correct, [True, False, True, False])
        # No probes / interventions -> all reinforced, none flagged probe.
        self.assertEqual(r.probe, [False, False, False, False])
        self.assertEqual(r.oob, [True, True, True, True])

    def test_probe_and_intervention_flags(self):
        # Trial 2 (index 1) probe, trial 3 (index 2) intervention; the rest free.
        log = _log(n=10)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        log._rows[1].probe = "1"
        log._rows[2].sched_state = "INTERVENTION"
        r = build_traces(log.snapshot(4, armed=True))
        self.assertEqual(r.probe, [False, True, False, False])
        # oob = reinforced: not intervention AND not probe.
        self.assertEqual(r.oob, [True, False, False, True])


class TestBlockSpans(unittest.TestCase):
    def test_intervention_run_becomes_a_span(self):
        # Mark trials 3-4 (0-based 2-3) as an INTERVENTION block by setting the
        # sched_state directly (a full closed-loop sim isn't needed to exercise
        # the span reduction). They should collapse into one BlockSpan.
        log = _log(n=10)
        for i in range(5):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        for i in (2, 3):
            log._rows[i].sched_state = "INTERVENTION"
            log._rows[i].block_kind = "side_bias"
        r = build_traces(log.snapshot(5, armed=True))
        self.assertEqual(len(r.blocks), 1)
        span = r.blocks[0]
        self.assertIsInstance(span, BlockSpan)
        self.assertEqual(span.kind, "side_bias")
        self.assertAlmostEqual(span.start_t, 60.0)    # trial 3 start (index 2)
        self.assertAlmostEqual(span.end_t, 90.0)      # trial 4 start (index 3)
        self.assertEqual((span.start_trial, span.end_trial), (3, 4))
        self.assertEqual(span.trials, (3, 4))

    def test_probe_run_carries_its_trials(self):
        log = _log(n=10)
        for i in range(5):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        for i in (1, 2):
            log._rows[i].probe = "1"
        r = build_traces(log.snapshot(5, armed=True))
        self.assertEqual(len(r.probe_blocks), 1)
        self.assertEqual((r.probe_blocks[0].start_trial,
                          r.probe_blocks[0].end_trial), (2, 3))

    def test_intervention_excluded_from_free_strategy(self):
        # An in-block trial must not count toward the out-of-block side bias.
        log = _log(n=10)
        for i in range(5):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        # Make one trial an in-block RIGHT choice; side_bias_left should stay 1.0
        # because the in-block trial is excluded from the free denominator.
        log._rows[4].sched_state = "INTERVENTION"
        log.choice_scored(4, "right", CORRECT, _iso(125))
        r = build_traces(log.snapshot(5, armed=True))
        self.assertAlmostEqual(r.side_bias_left[-1], 1.0)

    def test_block_carries_inblock_response_trajectory(self):
        # A 4-trial side-bias block (indices 1-4). The forced arm is LEFT, so a
        # LEFT choice complies (CORRECT), a RIGHT choice does not (INCORRECT).
        # Sequence over the block: L(ok), R(miss), L(ok), L(ok).
        log = _log(n=10)
        _fill(log, 0, "left", CORRECT, start_s=0, end_s=20)
        seq = [("left", CORRECT), ("right", INCORRECT),
               ("left", CORRECT), ("left", CORRECT)]
        for k, (side, outcome) in enumerate(seq, start=1):
            _fill(log, k, side, outcome, start_s=30 * k, end_s=30 * k + 20)
            log._rows[k].sched_state = "INTERVENTION"
            log._rows[k].block_kind = "side_bias"
        r = build_traces(log.snapshot(5, armed=True))
        self.assertEqual(len(r.blocks), 1)
        span = r.blocks[0]
        # One point per in-block trial, on the block's own x (trial-start s).
        self.assertEqual(span.xs, (30.0, 60.0, 90.0, 120.0))
        self.assertEqual(span.trials, (2, 3, 4, 5))
        # Cumulative compliance = running fraction that went to the forced arm:
        # 1/1, 1/2, 2/3, 3/4.
        self.assertEqual(len(span.compliance), 4)
        self.assertAlmostEqual(span.compliance[0], 1.0)
        self.assertAlmostEqual(span.compliance[1], 0.5)
        self.assertAlmostEqual(span.compliance[2], 2 / 3)
        self.assertAlmostEqual(span.compliance[3], 0.75)
        # Cumulative in-block P(left): 1/1, 1/2, 2/3, 3/4.
        self.assertAlmostEqual(span.pleft[0], 1.0)
        self.assertAlmostEqual(span.pleft[1], 0.5)
        self.assertAlmostEqual(span.pleft[3], 0.75)

    def test_block_trajectory_empty_when_no_block(self):
        log = _log(n=10)
        for i in range(4):
            _fill(log, i, "left", CORRECT, start_s=30 * i, end_s=30 * i + 20)
        r = build_traces(log.snapshot(4, armed=True))
        self.assertEqual(r.blocks, [])


def _cued(cues_choices):
    """A log whose trials have explicit choice cues: ``cues_choices`` is a list of
    (cue, chosen side, outcome); HIGH = LEFT (the default mapping)."""
    log = _log(n=10)
    for i, (cue, side, outcome) in enumerate(cues_choices):
        log._rows[i].choice_cue = cue
        _fill(log, i, side, outcome, start_s=30 * i, end_s=30 * i + 20)
    return log


class TestCueAwareAlternation(unittest.TestCase):
    """The dashboard's alternation panel (docs/decisions/0237), mirroring the
    offline rolling_metrics alt_rate / lose_switch / win_switch / cue_switch_rate."""

    # cue L chose L ok; cue L chose R miss (repeat-cued, switched, after a win);
    # cue R chose R ok (repeat-cued, stayed, after a loss); cue L chose L ok (not
    # repeat-cued); cue L chose L ok (repeat-cued, stayed, after a win).
    SEQ = [(HIGH, "left", CORRECT), (HIGH, "right", INCORRECT),
           (LOW, "right", CORRECT), (HIGH, "left", CORRECT),
           (HIGH, "left", CORRECT)]

    def test_rates(self):
        r = build_traces(_cued(self.SEQ).snapshot(5, armed=True), min_den=1)
        self.assertAlmostEqual(r.alt_rate[-1], 1 / 3)
        self.assertAlmostEqual(r.lose_switch[-1], 0.0)
        self.assertAlmostEqual(r.win_switch[-1], 0.5)
        self.assertAlmostEqual(r.cue_switch_rate[-1], 0.5)

    def test_computed_with_the_detector_off(self):
        snap = _cued(self.SEQ).snapshot(5, armed=True)
        self.assertFalse(snap.alt_enabled)
        r = build_traces(snap, min_den=1)
        self.assertEqual(r.sched_alt_rate, [None] * 5)
        self.assertIsNotNone(r.alt_rate[-1])

    def test_cue_lane_marks(self):
        r = build_traces(_cued(self.SEQ).snapshot(5, armed=True))
        self.assertEqual(r.cue_side, ["LEFT", "LEFT", "RIGHT", "LEFT", "LEFT"])
        self.assertEqual(r.cue_switched, [None, False, True, True, False])

    def test_in_block_trial_breaks_alt_pairs_but_keeps_cue_mark(self):
        log = _cued(self.SEQ)
        log._rows[2].sched_state = "INTERVENTION"
        r = build_traces(log.snapshot(5, armed=True), min_den=1)
        # Only the (1,2) and (4,5) pairs remain: one switch in two repeat-cued.
        self.assertAlmostEqual(r.alt_rate[-1], 0.5)
        self.assertIsNone(r.lose_switch[-1])
        self.assertTrue(r.cue_switched[2])

    def test_min_den_gates(self):
        r = build_traces(_cued(self.SEQ).snapshot(5, armed=True))
        self.assertEqual(r.alt_rate, [None, None, None, None, 1 / 3])


def _excursions(events):
    """An ExcursionLog from (type, side, linked_trial, seconds) tuples."""
    ex = ExcursionLog(animal="RAT600", session_id="s", session_start_iso=_iso(0))
    for typ, side, linked, sec in events:
        ex.append(iso=_iso(sec), type=typ, side=side,
                  outcome=OUTCOME_SCORED if typ == TYPE_UP_STEM else OUTCOME_DENIED,
                  linked_trial=linked)
    return ex


class TestNonstemGapsAndCumulative(unittest.TestCase):
    """Same pattern as the offline test of that name: trials start every 60 s; a
    LEFT trip 20 s before trial 2; a LEFT and a RIGHT trip 50 s / 30 s before
    trial 4."""

    EVENTS = [(TYPE_UP_STEM, "left", 1, 5), (TYPE_NON_STEM, "left", None, 40),
              (TYPE_UP_STEM, "left", 2, 65), (TYPE_UP_STEM, "left", 3, 125),
              (TYPE_NON_STEM, "left", None, 130),
              (TYPE_NON_STEM, "right", None, 150),
              (TYPE_UP_STEM, "left", 4, 185)]

    def _log(self, abandon=None):
        log = _log(n=10)
        for i in range(4):
            if i == abandon:
                log.trial_started(i, _iso(60 * i))
            else:
                _fill(log, i, "left", CORRECT, start_s=60 * i, end_s=60 * i + 20)
        return log

    def _res(self, events=None, *, armed=True, abandon=None):
        ex = _excursions(self.EVENTS if events is None else events)
        return build_traces(self._log(abandon).snapshot(
            4, armed=armed, excursions=ex.rows))

    def test_gap_markers(self):
        gaps = self._res().nonstem_gaps
        self.assertEqual([g.trial for g in gaps], [2, 4])
        self.assertIsInstance(gaps[0], NonstemGap)
        self.assertEqual((gaps[0].n, gaps[0].side), (1, "LEFT"))
        self.assertAlmostEqual(gaps[0].detour_s, 20.0)
        self.assertEqual(gaps[0].first_iso, _iso(40))
        self.assertEqual((gaps[1].n, gaps[1].n_left, gaps[1].n_right,
                          gaps[1].side), (2, 1, 1, "BOTH"))
        self.assertAlmostEqual(gaps[1].detour_s, 50.0)
        self.assertFalse(any(g.open for g in gaps))

    def test_cumulative_counts(self):
        r = self._res()
        self.assertEqual(r.nonstem_cum, [0, 1, 1, 3])
        self.assertEqual(r.nonstem_cum_left, [0, 1, 1, 2])
        self.assertEqual(r.nonstem_cum_right, [0, 0, 0, 1])

    def test_marker_on_abandoned_trial_keeps_its_trial(self):
        r = self._res(abandon=1)
        self.assertEqual(r.nonstem_gaps[0].trial, 2)
        self.assertAlmostEqual(r.nonstem_gaps[0].detour_s, 20.0)
        # Its trip still counts on the next completed trial (trial 3).
        self.assertEqual(r.nonstem_cum, [0, 1, 3])

    def test_trailing_trips_form_an_open_gap_while_armed(self):
        events = self.EVENTS + [(TYPE_NON_STEM, "right", None, 210),
                                (TYPE_NON_STEM, "right", None, 230)]
        gaps = self._res(events).nonstem_gaps
        self.assertEqual(len(gaps), 3)
        last = gaps[-1]
        self.assertTrue(last.open)
        self.assertEqual((last.trial, last.n, last.side), (5, 2, "RIGHT"))
        self.assertIsNone(last.detour_s)
        self.assertEqual(last.first_iso, _iso(210))
        # Open-gap trips aren't in the cumulative count yet (no trial to land on).
        self.assertEqual(self._res(events).nonstem_cum[-1], 3)

    def test_trailing_trips_dropped_when_not_armed(self):
        events = self.EVENTS + [(TYPE_NON_STEM, "right", None, 210)]
        gaps = self._res(events, armed=False).nonstem_gaps
        self.assertEqual([g.trial for g in gaps], [2, 4])

    def test_no_log_is_none_and_no_gaps(self):
        r = build_traces(self._log().snapshot(4, armed=True))
        self.assertEqual(r.nonstem_gaps, [])
        self.assertEqual(r.nonstem_cum, [None] * 4)

    def test_empty_log_before_any_trial_is_zero(self):
        r = build_traces(self._log().snapshot(
            4, armed=True, excursions=_excursions(self.EVENTS[:1]).rows))
        self.assertEqual(r.nonstem_cum, [0, 0, 0, 0])

    def test_denied_stem_and_uncued_rows_leave_crediting_unchanged(self):
        """ADR-0239 rows: a stem trip that was not a trial (up-stem / denied,
        no trial) and an uncued trip (linked to the trial that re-runs) must not
        move any non-stem trip to a different trial."""
        ex = _excursions(self.EVENTS[:2])
        ex.append(iso=_iso(50), type=TYPE_UP_STEM, side="left",
                  outcome=OUTCOME_DENIED)                       # divider hop
        for typ, side, linked, sec in self.EVENTS[2:6]:
            ex.append(iso=_iso(sec), type=typ, side=side, linked_trial=linked,
                      outcome=(OUTCOME_SCORED if typ == TYPE_UP_STEM
                               else OUTCOME_DENIED))
        ex.append(iso=_iso(160), type=TYPE_UP_STEM, side="right",
                  outcome=OUTCOME_UNCUED, linked_trial=4)
        typ, side, linked, sec = self.EVENTS[6]
        ex.append(iso=_iso(sec), type=typ, side=side, linked_trial=linked,
                  outcome=OUTCOME_SCORED)
        r = build_traces(self._log().snapshot(4, armed=True, excursions=ex.rows))
        base = self._res()
        self.assertEqual(r.nonstem_gaps, base.nonstem_gaps)
        self.assertEqual(r.nonstem_cum, base.nonstem_cum)

    def test_non_stem_trip_before_an_unscored_stem_trip_goes_to_the_next_trial(self):
        """ADR-0239: a stem trip the task did not score (here a second commit
        after trial 3, before its return lap) has no trial, so it no longer cuts
        off crediting: the non-stem trip just before it is credited to trial 4,
        the next real trial (proto-1 files credited it to trial 3)."""
        ex = _excursions(self.EVENTS[:4])                  # ... trial 3 at 125 s
        ex.append(iso=_iso(126), type=TYPE_NON_STEM, side="right",
                  outcome=OUTCOME_DENIED)
        ex.append(iso=_iso(127), type=TYPE_UP_STEM, side="left",
                  outcome=OUTCOME_DENIED)                  # unscored stem trip
        ex.append(iso=_iso(185), type=TYPE_UP_STEM, side="left",
                  outcome=OUTCOME_SCORED, linked_trial=4)
        gaps = build_traces(self._log().snapshot(
            4, armed=True, excursions=ex.rows)).nonstem_gaps
        self.assertEqual([(g.trial, g.n, g.side) for g in gaps],
                         [(2, 1, "LEFT"), (4, 1, "RIGHT")])


if __name__ == "__main__":
    unittest.main()
