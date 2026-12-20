"""
test_session_summary.py - headless tests for the session-summary core.

Covers the pure ``session_summary.build_summary`` + its JSON/text renderers
(docs/decisions/0071): it folds a ``phase3_stats.Phase3Stats`` and a
``behavior_stats.BehaviorSnapshot`` (built here via the real cores over
deterministic inputs) plus session metadata into one summary, and serialises both
groups without recomputing anything. Also checks the empty-input placeholders and
the duration/scope metadata. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_session_summary
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from tmaze.core.phase3 import phase3_stats
from tmaze.core.reward import reward_accounting, reward_volume
from tmaze.core.reward.reward_calibration import CalibrationPoint, write_points
from tmaze.core.session import session_summary
from tmaze.core.behavior_stats import BehaviorStats
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import CORRECT, INCORRECT
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence

# Cohort 1's reward: the Session panel's "10% sucrose" at the center port. The
# summary requires both (docs/decisions/0238); tests that don't care use these.
_LIQUID = "10% sucrose"
_PORT = "center"


def _build(**kw):
    kw.setdefault("reward_liquid", _LIQUID)
    kw.setdefault("reward_port", _PORT)
    return session_summary.build_summary(**kw)


def _ul(ms, port=_PORT, liquid=_LIQUID):
    return reward_volume.reward_volume_ul(ms, port=port, liquid=liquid)


# ---- deterministic Phase 3 cued stats (mirrors test_phase3_stats helpers) ----
def _seq(n=6, seed=123, high_tone_is_left=True):
    return TrialSequence(
        TrialConfig(max_trials=n, block_size=n, max_same_run=3,
                    high_tone_is_left=high_tone_is_left),
        seed=seed)


def _side_for(log, index, correct):
    correct_left = log._rows[index].correct_arm == "LEFT"
    want_left = correct_left if correct else not correct_left
    return "left" if want_left else "right"


def _cued_stats(topups=0):
    """A small scored table -> a Phase3Stats with a mix of correct/incorrect.

    Three of four trials are rewarded (the correct ones); ``topups`` extra lick
    top-up pulses are recorded on the first rewarded trial to exercise the water
    estimate's pulse count."""
    log = Phase3Log(_seq(n=6), animal="RAT600",
                    session_start_iso="2026-07-31T12:00:00")
    outcomes = [CORRECT, CORRECT, INCORRECT, CORRECT]
    for i, oc in enumerate(outcomes):
        log.choice_scored(i, _side_for(log, i, oc == CORRECT), oc,
                          f"t_choice{i}")
        if oc == CORRECT:
            log.reward_fired(i, f"t_reward{i}")
    for _ in range(topups):
        log.topup_fired(0)
    return phase3_stats.compute(log.snapshot(len(outcomes), armed=True)), log


# The Phase 3 shaping params the controller folds from config/phase3.json.
_PARAMS = {
    "max_same_run": 4, "block_size": 20, "reward_incorrect": False,
    "reward_pulse_ms": 250, "max_topups": 1, "require_up_stem": False,
    "min_confidence": 0.0,
}


# ---- deterministic locomotor snapshot (via the real BehaviorStats core) ----
def _frame(now, *, committed=None, stem=False):
    """A minimal duck-typed frame carrying only the fields BehaviorStats reads
    (``now`` + ``valid`` + the choice-commit edge + the stem-gate flag)."""
    return SimpleNamespace(now=now, valid=True, choice_committed=committed,
                           outbound_used_stem=stem)


def _locomotor_snapshot():
    """Fold a few stem/non-stem choice commits into a BehaviorSnapshot."""
    st = BehaviorStats()
    # Two left stem choices, one right stem choice, one denied non-stem left.
    st.update(_frame(1.0, committed="left", stem=True))
    st.update(_frame(1.2, committed="left", stem=True))
    st.update(_frame(1.4, committed="right", stem=True))
    st.update(_frame(1.6, committed="left", stem=False))
    return st.snapshot()


_T0 = {"wall": 1000.0, "mono": 5.0, "iso": "2026-07-31T12:00:00.000"}
_T_END = {"wall": 1123.0, "mono": 128.0, "iso": "2026-07-31T12:02:03.000"}


class TestBuildSummary(unittest.TestCase):
    def test_metadata_and_duration(self):
        cued, _ = _cued_stats()
        summ = _build(
            session_id="RAT600_20260731_120000", animal="RAT600",
            t0=_T0, t_end=_T_END, cued=cued, locomotor=_locomotor_snapshot(),
            seed=123, tones={"high_tone_is_left": True,
                             "high_tone_hz": 8000, "low_tone_hz": 2000})
        self.assertEqual(summ.session_id, "RAT600_20260731_120000")
        self.assertEqual(summ.animal, "RAT600")
        self.assertEqual(summ.seed, 123)
        self.assertEqual(summ.duration_s, 123.0)
        self.assertEqual(summ.scope, session_summary.SCOPE)

    def test_duration_none_without_end(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=None)
        self.assertIsNone(summ.duration_s)


class TestRenderJson(unittest.TestCase):
    def test_json_carries_both_groups_verbatim(self):
        cued, _ = _cued_stats()
        loco = _locomotor_snapshot()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, locomotor=loco, seed=7)
        data = json.loads(summ.render_json())
        self.assertEqual(data["schema_version"],
                         session_summary.SCHEMA_VERSION)
        self.assertEqual(data["session_id"], "s1")
        self.assertEqual(data["duration_s"], 123.0)
        # Cued fields emitted verbatim (not recomputed): completed=4, correct=3.
        self.assertEqual(data["cued_task"]["completed"], 4)
        self.assertEqual(data["cued_task"]["correct"], 3)
        self.assertEqual(data["cued_task"]["incorrect"], 1)
        # Locomotor fields: 4 total choices, 3 stem-gated, 1 non-stem.
        self.assertEqual(data["locomotion"]["total_choices"], 4)
        self.assertEqual(data["locomotion"]["stem_choices"], 3)
        self.assertEqual(data["locomotion"]["nonstem_choices"], 1)

    def test_json_none_groups(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END)
        data = json.loads(summ.render_json())
        self.assertIsNone(data["cued_task"])
        self.assertIsNone(data["locomotion"])
        # Later additions default to empty / None when nothing was provided.
        self.assertEqual(data["schema_version"], session_summary.SCHEMA_VERSION)
        self.assertEqual(data["task_params"], {})
        self.assertIsNone(data["estimated_water"])
        # manual_water is always a definite figure (0 when no manual dispenses).
        self.assertEqual(data["manual_water"], {"ul": 0.0, "pulses": 0, "unknown_pulses": 0, "other_valve_pulses": 0})
        self.assertEqual(data["notes"], [])


class TestTaskParams(unittest.TestCase):
    def test_params_folded_into_json_and_text(self):
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS)
        data = json.loads(summ.render_json())
        self.assertEqual(data["task_params"]["block_size"], 20)
        self.assertEqual(data["task_params"]["max_same_run"], 4)
        self.assertEqual(data["task_params"]["reward_pulse_ms"], 250)
        text = summ.render_text()
        self.assertIn("Task params", text)
        self.assertIn("block 20", text)
        self.assertIn("max-run 4", text)
        self.assertIn("pulse 250 ms", text)

    def test_missing_params_placeholder(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END)
        self.assertIn("(no task params)", summ.render_text())


class TestEstimatedWater(unittest.TestCase):
    def test_water_from_rewarded_pulses(self):
        cued, _ = _cued_stats()                       # 3 rewarded, 0 top-ups
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS)
        water = summ.estimated_water
        # 3 prime pulses at 250 ms; 60 uL/300 ms -> 50 uL each -> 150 uL.
        self.assertEqual(water["pulses"], 3)
        self.assertEqual(water["rewarded"], 3)
        self.assertEqual(water["topups"], 0)
        self.assertAlmostEqual(water["ul"], _ul(250) * 3)
        data = json.loads(summ.render_json())
        self.assertEqual(data["estimated_water"]["pulses"], 3)
        self.assertIn("Water (est):", summ.render_text())

    def test_water_counts_topups(self):
        cued, _ = _cued_stats(topups=2)               # 3 rewarded + 2 top-ups
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS)
        water = summ.estimated_water
        self.assertEqual(water["topups"], 2)
        self.assertEqual(water["pulses"], 5)          # 3 primes + 2 top-ups
        # estimated_water["ul"] is rounded to 1 dp (session_summary), so compare
        # against the same rounding rather than the raw product.
        self.assertAlmostEqual(water["ul"],
                               round(_ul(250) * 5, 1))

    def test_water_none_without_cued_or_pulse(self):
        # No cued stats -> no estimate.
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, params=_PARAMS)
        self.assertIsNone(summ.estimated_water)
        # Cued present but no pulse param -> no estimate.
        cued, _ = _cued_stats()
        summ2 = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, cued=cued)
        self.assertIsNone(summ2.estimated_water)
        self.assertIn("Water (est): --", summ2.render_text())

    def test_runs_before_a_restart_are_added(self):
        """docs/decisions/0262: the water of runs a Restart ended during the
        recording is part of the recording's task water."""
        cued, _ = _cued_stats()                       # 3 rewarded this run
        summ = _build(session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
                      cued=cued, params=_PARAMS,
                      restart_water={"runs": 1, "ul": 420.0, "pulses": 6})
        water = summ.estimated_water
        self.assertAlmostEqual(water["ul"], round(_ul(250) * 3 + 420.0, 1))
        self.assertEqual(water["pulses"], 9)
        self.assertEqual(water["rewarded"], 3)        # the last run's own
        self.assertEqual(water["earlier_runs"],
                         {"runs": 1, "ul": 420.0, "pulses": 6})
        data = json.loads(summ.render_json())
        self.assertEqual(data["estimated_water"]["pulses"], 9)
        self.assertIn("from 1 run before a Restart", summ.render_text())

    def test_no_restart_leaves_the_block_as_it_was(self):
        cued, _ = _cued_stats()
        summ = _build(session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
                      cued=cued, params=_PARAMS)
        self.assertNotIn("earlier_runs", summ.estimated_water)
        self.assertNotIn("before a Restart", summ.render_text())

    def test_earlier_runs_count_even_when_the_last_run_gave_none(self):
        summ = _build(session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
                      params=_PARAMS,
                      restart_water={"runs": 2, "ul": 140.0, "pulses": 2})
        water = summ.estimated_water
        self.assertEqual((water["ul"], water["pulses"]), (140.0, 2))
        self.assertIn("from 2 runs before a Restart", summ.render_text())


class TestEstimatedWaterPerWidth(unittest.TestCase):
    """docs/decisions/0110: when the cued stats carry the per-width pulse tally,
    estimated_water sums volume PER WIDTH (exact under a mid-run width change),
    not by multiplying one configured width by the pulse count."""

    def _cued_widths(self):
        # Two rewarded trials at DIFFERENT prime widths (500 + 400 ms) plus two
        # 300 ms top-ups on trial 0, so the tally spans three widths.
        log = Phase3Log(_seq(n=6), animal="RAT600",
                        session_start_iso="2026-07-31T12:00:00")
        log.choice_scored(0, _side_for(log, 0, True), CORRECT, "t0")
        log.reward_fired(0, "r0", 500)
        log.topup_fired(0, 300)
        log.topup_fired(0, 300)
        log.choice_scored(1, _side_for(log, 1, True), CORRECT, "t1")
        log.reward_fired(1, "r1", 400)
        return phase3_stats.compute(log.snapshot(2, armed=True))

    def test_per_width_sum_is_exact(self):
        cued = self._cued_widths()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS)
        water = summ.estimated_water
        expected = (_ul(500)
                    + _ul(400)
                    + 2 * _ul(300))
        self.assertEqual(water["pulses"], 4)          # 2 primes + 2 top-ups
        self.assertAlmostEqual(water["ul"], round(expected, 1))
        # The per-width breakdown is exposed, and pulse_ms lists the widths - NOT
        # the single configured 250 ms from _PARAMS (which the fallback would use).
        self.assertEqual(water["by_ms"], {"300": 2, "400": 1, "500": 1})
        self.assertNotEqual(water["pulse_ms"], 250)
        data = json.loads(summ.render_json())
        self.assertEqual(data["estimated_water"]["by_ms"]["300"], 2)


class TestManualWater(unittest.TestCase):
    # manual_water totals OPERATOR reward dispenses (the GUI button), passed as
    # (port, ms) manual_pulses by the shell which collects them at their source; it is
    # disjoint from and additive with the task estimate (docs/decisions/0084).
    def test_zero_when_no_operator_pulses(self):
        # A session with no operator dispenses still reports a definite zero (so
        # the day's intake reconciles), unlike estimated_water's None.
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END)
        self.assertEqual(summ.manual_water, {"ul": 0.0, "pulses": 0, "unknown_pulses": 0, "other_valve_pulses": 0})
        # No manual line clutters the text when there were no operator pulses.
        self.assertNotIn("Water (man):", summ.render_text())

    def test_totals_operator_pulses_at_their_widths(self):
        # Two operator-fired pulses (250 ms + 300 ms) summed at their own widths.
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            manual_pulses=[("center", 250.0), (2, 300.0)])
        expected = (_ul(250)
                    + _ul(300))
        self.assertEqual(summ.manual_water["pulses"], 2)
        self.assertAlmostEqual(summ.manual_water["ul"], round(expected, 1))
        data = json.loads(summ.render_json())
        self.assertEqual(data["manual_water"]["pulses"], 2)
        self.assertIn("Water (man):", summ.render_text())

    def test_manual_is_independent_of_task_estimate(self):
        # Operator water is a separate channel: the task estimate does not change,
        # and both appear side by side (docs/decisions/0084).
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS, manual_pulses=[("center", 300.0)])
        self.assertEqual(summ.estimated_water["pulses"], 3)   # unchanged
        self.assertEqual(summ.manual_water["pulses"], 1)
        text = summ.render_text()
        self.assertIn("Water (est):", text)
        self.assertIn("Water (man):", text)

    def test_task_and_operator_channels_are_additive(self):
        # The two channels are disjoint, so the day's reward intake is their sum
        # (docs/decisions/0084). Task = 3 primes @ 250 ms; operator = one 300 ms
        # button press; neither figure includes the other.
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, params=_PARAMS, manual_pulses=[("center", 300.0)])
        task_ul = summ.estimated_water["ul"]
        operator_ul = summ.manual_water["ul"]
        self.assertAlmostEqual(task_ul, _ul(250) * 3)
        self.assertAlmostEqual(operator_ul, round(_ul(300), 1))
        # Additive: the total is exactly task + operator, with no overlap. Each
        # channel is rounded to 1 dp independently (session_summary), so the
        # expected total sums those rounded components.
        self.assertAlmostEqual(task_ul + operator_ul,
                               round(_ul(250) * 3, 1)
                               + round(_ul(300), 1))


class TestRewardLiquidAndPort(unittest.TestCase):
    """v9 (docs/decisions/0238): both water figures use the liquid actually in
    the line and the reward port, and the summary records which."""

    def setUp(self):
        # A temp curve where water and sucrose clearly differ, so the test
        # doesn't depend on which liquids the rig has measured.
        self._dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._dir, True)
        path = os.path.join(self._dir, "cal.csv")
        write_points(path, [
            CalibrationPoint("center", "water", 300, 60.0),
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0),
        ])
        reward_volume.reload_calibration(path)
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(setattr, reward_volume, "_CALIBRATION_PATH", None)

    def test_records_normalized_liquid_and_port(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      reward_liquid="H2O", reward_port=2)
        data = json.loads(summ.render_json())
        self.assertEqual(data["schema_version"], 18)
        self.assertEqual(data["reward_liquid"], "water")
        self.assertEqual(data["reward_port"], "center")
        self.assertIn("Reward:      water at the center port", summ.render_text())

    def test_estimated_water_follows_the_liquid(self):
        cued, _ = _cued_stats()            # 3 primes at the 250 ms config width
        sucrose = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                         cued=cued, params=_PARAMS, reward_liquid="10% sucrose")
        water = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                       cued=cued, params=_PARAMS, reward_liquid="water")
        self.assertAlmostEqual(sucrose.estimated_water["ul"], 3 * 45.0 * 250 / 300)
        self.assertAlmostEqual(water.estimated_water["ul"], 3 * 60.0 * 250 / 300)

    def test_manual_water_uses_each_pulses_port(self):
        # A left-port operator pulse has no curve of its own, so it falls back to
        # the in-code bench point (60 uL / 300 ms) - not the center sucrose curve.
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      reward_liquid="10% sucrose",
                      manual_pulses=[("center", 300.0), (0, 300.0)])
        self.assertEqual(summ.manual_water, {"ul": 105.0, "pulses": 2, "unknown_pulses": 0, "other_valve_pulses": 0})

    def test_liquid_and_port_are_required(self):
        with self.assertRaises(TypeError):
            session_summary.build_summary(session_id="s", animal="a", t0=_T0)


def _ledger_row(reason, outcome="sent", ul="70.0", source="task", port="2"):
    return {"source": source, "reason": reason, "port": port, "sol": "1",
            "outcome": outcome, "ack": "", "ul": ul,
            "calibrated": "1" if ul else "0", "liquid": "sucrose_10pct"}


class TestLedgerWater(unittest.TestCase):
    """docs/decisions/0309: with the recording's delivery ledger, task water
    is its supported volume (frozen per delivery), in both tasks; the JSON
    keys are unchanged."""

    def setUp(self):
        self.account = reward_accounting.account([
            _ledger_row("prime"), _ledger_row("topup", ul="35.0"),
            _ledger_row("prime", outcome="failed"),
            _ledger_row("prime", outcome="uncertain"),
            _ledger_row("prime", ul=""),                       # unknown volume
            _ledger_row("manual", source="manual", ul="20.0")])

    def test_rules_water_is_the_ledger_volume(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_mode="rules", rules_pulses=[(2, 999)] * 3,
                      reward_account=self.account)
        water = summ.estimated_water
        self.assertEqual((water["pulses"], water["ul"]), (3, 105.0))
        before = set(json.loads(_build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END,
            session_mode="rules", rules_pulses=[(2, 999)] * 3).render_json()))
        self.assertEqual(set(json.loads(summ.render_json())), before)

    def test_phase3_water_is_the_ledger_volume(self):
        cued = SimpleNamespace(rewarded=2, topups=1,
                               reward_pulses_by_ms={"999": 3})
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      cued=cued, reward_account=self.account)
        water = summ.estimated_water
        self.assertEqual((water["pulses"], water["ul"], water["per_pulse_ul"]),
                         (3, 105.0, 35.0))

    def test_text_shows_combined_and_uncertain(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_mode="rules", rules_pulses=[(2, 300)] * 3,
                      manual_pulses=[(2, 300, 20.0)],
                      reward_account=self.account)
        text = summ.render_text()
        self.assertIn("Water (all): ", text)
        self.assertIn("125", text)
        self.assertIn("Uncertain:   1 send may have opened a valve, up to ", text)

    def test_no_ledger_keeps_the_estimate_and_adds_no_lines(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_mode="rules", rules_pulses=[])
        self.assertNotIn("Water (all)", summ.render_text())
        self.assertEqual(summ.estimated_water["ul"], 0.0)


class TestRulesSession(unittest.TestCase):
    """v10 (docs/decisions/0245): a Rules Shaping session's task water is the
    rule-fired pulses counted between Start and Stop."""

    def setUp(self):
        # Center and left dispense different volumes, so a pulse converted on
        # the wrong port's curve would show.
        self._dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._dir, True)
        path = os.path.join(self._dir, "cal.csv")
        write_points(path, [
            CalibrationPoint("center", "sucrose_10pct", 300, 45.0),
            CalibrationPoint("left", "sucrose_10pct", 300, 30.0),
        ])
        reward_volume.reload_calibration(path)
        self.addCleanup(reward_volume.reload_calibration)
        self.addCleanup(setattr, reward_volume, "_CALIBRATION_PATH", None)

    def _rules(self, pulses, **kw):
        return _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_mode="rules", rules_pulses=pulses, **kw)

    def test_water_from_rule_pulses_each_on_its_port(self):
        summ = self._rules([(2, 300), (2, 300), ("left", 300)])
        water = summ.estimated_water
        self.assertEqual(water["pulses"], 3)
        self.assertAlmostEqual(water["ul"], 45.0 + 45.0 + 30.0)
        self.assertEqual(water["by_ms"], {"300": 3})
        self.assertEqual(water["pulse_ms"], "300")
        self.assertAlmostEqual(water["per_pulse_ul"], 40.0)

    def test_two_widths_are_listed(self):
        water = self._rules([(2, 300), (2, 150), (2, 300)]).estimated_water
        self.assertEqual(water["by_ms"], {"150": 1, "300": 2})
        self.assertEqual(water["pulse_ms"], "150,300")

    def test_no_rule_reward_is_an_explicit_zero(self):
        # Not None: the bundle checker needs a count, and "earned nothing" is
        # a real answer for a shaping session.
        for pulses in ([], None):
            data = json.loads(self._rules(pulses).render_json())
            self.assertEqual(data["estimated_water"],
                             {"ul": 0.0, "pulses": 0, "pulse_ms": "",
                              "per_pulse_ul": None, "by_ms": {},
                              "first_reward_pulses": 0})

    def test_json_names_the_mode_and_scope(self):
        data = json.loads(self._rules([(2, 300)]).render_json())
        self.assertEqual(data["session_mode"], "rules")
        self.assertEqual(data["scope"], session_summary.SCOPE_RULES)
        self.assertIsNone(data["cued_task"])

    def test_manual_water_stays_a_separate_channel(self):
        summ = self._rules([(2, 300)], manual_pulses=[("center", 300.0)])
        self.assertEqual(summ.estimated_water["pulses"], 1)
        self.assertEqual(summ.manual_water, {"ul": 45.0, "pulses": 1, "unknown_pulses": 0, "other_valve_pulses": 0})

    def test_text_has_a_rules_section_not_the_phase3_ones(self):
        text = self._rules([(2, 300), (2, 300)]).render_text()
        self.assertIn("Rules shaping", text)
        self.assertIn("Scope:    Session Start to Stop", text)
        self.assertIn("[2 rule-fired pulses @ 300 ms; excl. manual]", text)
        self.assertNotIn("Cued task", text)
        self.assertNotIn("Task params", text)

    def test_text_for_a_session_with_no_rule_reward(self):
        text = self._rules([]).render_text()
        self.assertIn("[0 rule-fired pulses; excl. manual]", text)

    def test_first_reward_pulses_are_reported_inside_the_total(self):
        # v12 (docs/decisions/0272): already in "pulses", listed apart.
        summ = self._rules([(2, 300), (2, 300)], rules_first_reward_pulses=1)
        data = json.loads(summ.render_json())
        self.assertEqual(data["schema_version"], 18)
        self.assertEqual(data["estimated_water"]["pulses"], 2)
        self.assertEqual(data["estimated_water"]["first_reward_pulses"], 1)
        self.assertIn("[2 rule-fired pulses @ 300 ms, incl. 1 first-reward "
                      "pulse; excl. manual]", summ.render_text())

    def test_no_first_reward_says_nothing_in_the_text(self):
        summ = self._rules([(2, 300)])
        self.assertEqual(summ.estimated_water["first_reward_pulses"], 0)
        self.assertNotIn("first-reward", summ.render_text())

    # v13 (docs/decisions/0273): the shaping session limit.
    _LIMIT = {"max_rewards": 150, "max_minutes": 45.0, "rewards": 150,
              "reached": {"reason": "rewards", "iso": "x", "rewards": 150,
                          "elapsed_s": 1930.0, "max_rewards": 150,
                          "max_minutes": 45.0}}

    def test_session_limit_is_recorded_and_shown(self):
        summ = self._rules([(2, 300)], session_limit=self._LIMIT)
        data = json.loads(summ.render_json())
        self.assertEqual(data["schema_version"], 18)
        self.assertEqual(data["session_limit"], self._LIMIT)
        self.assertIn("  Limit:       150 rewards / 45:00 min   REACHED on "
                      "rewards: 150 rewards in 32:10", summ.render_text())

    def test_session_limit_not_reached(self):
        limit = dict(self._LIMIT, rewards=12, reached=None, max_minutes=None)
        self.assertIn("  Limit:       150 rewards   not reached (12 rewards "
                      "counted; operator stopped first)",
                      self._rules([], session_limit=limit).render_text())

    def test_no_session_limit(self):
        summ = self._rules([(2, 300)])
        self.assertIsNone(json.loads(summ.render_json())["session_limit"])
        self.assertIn("  Limit:       none", summ.render_text())

    def test_phase3_summary_has_no_session_limit_key(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_limit=self._LIMIT)
        self.assertNotIn("session_limit", json.loads(summ.render_json()))
        self.assertNotIn("Limit:", summ.render_text())

    def test_phase3_summary_gains_no_first_reward_key(self):
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      rules_first_reward_pulses=3)
        self.assertNotIn("first_reward", summ.render_json())

    def test_phase3_summary_ignores_rules_pulses(self):
        # The default mode is Phase 3: still no estimate without cued stats.
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      rules_pulses=[(2, 300)])
        data = json.loads(summ.render_json())
        self.assertEqual(data["session_mode"], "phase3")
        self.assertEqual(data["scope"], session_summary.SCOPE)
        self.assertIsNone(data["estimated_water"])


class TestFreeRecording(unittest.TestCase):
    """v14 (docs/decisions/0284): a Free Recording's summary has the times,
    the liquid, the hand-given water and the notes, and nothing of a task."""

    def _free(self, **kw):
        return _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      session_mode="free", **kw)

    def test_json(self):
        data = json.loads(self._free(
            manual_pulses=[("center", 300.0)] * 2,
            rules_pulses=[(2, 300)]).render_json())
        self.assertEqual(data["schema_version"], 18)
        self.assertEqual(data["session_mode"], "free")
        self.assertEqual(data["scope"], session_summary.SCOPE_RULES)
        self.assertIsNone(data["estimated_water"])
        self.assertIsNone(data["cued_task"])
        self.assertIsNone(data["locomotion"])
        self.assertEqual(data["manual_water"]["pulses"], 2)
        self.assertAlmostEqual(data["manual_water"]["ul"], 2 * _ul(300), 1)
        for key in ("session_limit", "first_reward"):
            self.assertNotIn(key, data)

    def test_text(self):
        text = self._free(notes=_note_entries()).render_text()
        self.assertIn("Free recording (no task)", text)
        self.assertIn("given by hand only", text)
        self.assertIn("Water (man):", text)            # shown even when none
        self.assertIn("Duration:", text)
        self.assertIn("dissuaded non-stem", text)
        for absent in ("Cued task", "Task params", "Rules shaping",
                       "Excursions", "Water (est)"):
            self.assertNotIn(absent, text)


def _note_entries():
    """A small ordered list of timestamped note entries (as session_notes would
    render them): a plain note, an edited note, and a tag press."""
    return [
        {"id": 0, "iso": "2026-07-31T12:00:05.000", "text": "dissuaded non-stem",
         "mono": 5.0, "trial_index": 3, "tag": None, "count": 1,
         "edited_iso": None},
        {"id": 1, "iso": "2026-07-31T12:00:20.000", "text": "hand-guided (fixed)",
         "mono": 20.0, "trial_index": 4, "tag": None, "count": 1,
         "edited_iso": "2026-07-31T12:05:00.000"},
        {"id": 2, "iso": "2026-07-31T12:00:30.000", "text": "lift-backs",
         "mono": 30.0, "trial_index": 4, "tag": "lift-backs", "count": 1,
         "edited_iso": None},
    ]


class TestNotes(unittest.TestCase):
    def test_notes_are_structured_list_in_json(self):
        entries = _note_entries()
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, notes=entries)
        data = json.loads(summ.render_json())
        self.assertEqual(data["schema_version"], session_summary.SCHEMA_VERSION)
        self.assertEqual(data["notes"], entries)          # verbatim list

    def test_notes_render_timestamped_list(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END,
            notes=_note_entries())
        text = summ.render_text()
        self.assertIn("Notes", text)
        # Time-of-day + 1-based trial number (saved trial_index 3) per entry.
        self.assertIn("12:00:05  trial 4  dissuaded non-stem", text)
        # Edited entry flagged, original stamp preserved.
        self.assertIn("(edited)", text)
        # Tag rendered on its entry + summarised in the tally.
        self.assertIn("#lift-backs", text)
        self.assertIn("Tags: lift-backs x1", text)

    def test_note_trial_numbers_are_one_based(self):
        """ADR-0331: first trial, an ordinary trial and no trial context."""
        notes = [
            {"id": 1, "iso": "2026-07-31T12:00:01.000", "text": "first",
             "trial_index": 0},
            {"id": 2, "iso": "2026-07-31T12:00:02.000", "text": "ordinary",
             "trial_index": 41},
            {"id": 3, "iso": "2026-07-31T12:00:03.000", "text": "between",
             "trial_index": None},
        ]
        summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                      notes=notes)
        text = summ.render_text()
        self.assertIn("12:00:01  trial 1  first", text)
        self.assertIn("12:00:02  trial 42  ordinary", text)
        self.assertIn("12:00:03  between", text)
        data = json.loads(summ.render_json())
        self.assertEqual([n["trial_index"] for n in data["notes"]], [0, 41, None])

    def test_notes_placeholder_when_blank(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END)
        self.assertIn("(none)", summ.render_text())


class TestRenderText(unittest.TestCase):
    def test_text_has_both_sections_and_values(self):
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, locomotor=_locomotor_snapshot(), seed=7,
            tones={"high_tone_is_left": True,
                   "high_tone_hz": 8000, "low_tone_hz": 2000})
        text = summ.render_text()
        self.assertIn("Cued task", text)
        self.assertIn("Excursions / locomotion", text)
        self.assertIn("Completed:   4/6", text)
        self.assertIn("Non-stem:    1", text)
        # 3 of 4 correct -> 75%.
        self.assertIn("75%", text)
        # Tone mapping line rendered.
        self.assertIn("HIGH 8000 Hz -> LEFT", text)

    def test_text_flags_a_per_animal_cue_mapping(self):
        """When the mapping came from animals.json (ADR-0186), the tone line notes
        it so the summary shows the per-animal override, not just the value."""
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, locomotor=_locomotor_snapshot(), seed=7,
            tones={"high_tone_is_left": True, "high_tone_hz": 8000,
                   "low_tone_hz": 2000, "high_tone_is_left_source": "animals.json"})
        text = summ.render_text()
        self.assertIn("per-animal: animals.json", text)
        # The default (config) source adds no such note.
        plain = _build(
            session_id="s2", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, locomotor=_locomotor_snapshot(), seed=7,
            tones={"high_tone_is_left": True, "high_tone_hz": 8000,
                   "low_tone_hz": 2000, "high_tone_is_left_source": "config"})
        self.assertNotIn("per-animal", plain.render_text())

    def test_text_names_fast_slow_for_an_am_session(self):
        """An AM-noise run shows its modulation rates as FAST / SLOW in place of
        the unused tones (docs/decisions/0222)."""
        cued, _ = _cued_stats()
        summ = _build(
            session_id="s1", animal="RAT600", t0=_T0, t_end=_T_END,
            cued=cued, locomotor=_locomotor_snapshot(), seed=7,
            tones={"high_tone_is_left": False, "high_tone_hz": 8000,
                   "low_tone_hz": 2000, "cue_stimulus": "am_noise",
                   "am_fast_hz": 32.0, "am_slow_hz": 2.5})
        text = summ.render_text()
        self.assertIn("Cues:     FAST 32 Hz -> RIGHT   SLOW 2.5 Hz -> LEFT   [AM noise]",
                      text)
        self.assertIn("By cue:      FAST", text)
        self.assertNotIn("8000", text)

    def test_text_placeholders_when_empty(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=None)
        text = summ.render_text()
        self.assertIn("(no cued-task data)", text)
        self.assertIn("(no locomotor data)", text)
        self.assertIn("Duration: --", text)


class TestPreStartTrials(unittest.TestCase):
    def test_counts_starts_before_t0(self):
        # t0 is 12:00:00; two trials started before it (arm-before-Start).
        starts = ["2026-07-31T11:59:40.000", "2026-07-31T11:59:58.000",
                  "2026-07-31T12:00:05.000", None, "bad-stamp"]
        self.assertEqual(
            session_summary.count_trials_started_before(starts, _T0["iso"]), 2)

    def test_no_anchor_counts_nothing(self):
        self.assertEqual(
            session_summary.count_trials_started_before(
                ["2026-07-31T11:00:00.000"], None), 0)

    def test_json_and_text_flag_pre_start(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, pre_start_trials=2)
        self.assertEqual(summ.as_dict()["pre_start_trials"], 2)
        self.assertGreaterEqual(summ.schema_version, 7)   # v7 introduced the field
        self.assertIn("started before Session Start", summ.render_text())

    def test_text_silent_when_zero_or_none(self):
        for val in (0, None):
            summ = _build(
                session_id="s", animal="a", t0=_T0, t_end=_T_END,
                pre_start_trials=val)
            self.assertNotIn("before Session Start", summ.render_text())


class TestSessionCapAndWaterTarget(unittest.TestCase):
    """v8 (docs/decisions/0190/0191): the cap block + the daily-water target."""

    def test_absent_blocks_are_none_and_silent(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END)
        d = summ.as_dict()
        self.assertGreaterEqual(d["schema_version"], 8)   # v8 introduced the blocks
        self.assertIsNone(d["session_cap"])
        self.assertIsNone(d["water_target"])
        text = summ.render_text()
        self.assertNotIn("Cap:", text)
        self.assertNotIn("Water target", text)

    def test_cap_not_reached(self):
        cap = {"enabled": True, "max_trials": 120, "max_minutes": 45.0,
               "reached": None}
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, session_cap=cap)
        self.assertEqual(summ.as_dict()["session_cap"], cap)
        text = summ.render_text()
        self.assertIn("Cap:      120 trials / 45:00 min   not reached", text)

    def test_cap_reached_names_the_limit(self):
        cap = {"enabled": True, "max_trials": 120, "max_minutes": 45.0,
               "reached": {"reason": "time", "iso": "x", "trial_index": 90,
                           "completed": 90, "elapsed_s": 2700.0}}
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, session_cap=cap)
        self.assertIn("REACHED on time: 90 trials in 45:00", summ.render_text())

    def test_cap_clock_not_a_number_reads_dashes(self):
        # The clock text is the shared session_limit.mmss (ADR-0264, WP-4G6);
        # a summary file value that is not a number still reads "--".
        for bad in (None, "x", float("nan")):
            cap = {"enabled": True, "max_trials": 120, "max_minutes": 45.0,
                   "reached": {"reason": "trials", "completed": 120,
                               "elapsed_s": bad}}
            summ = _build(session_id="s", animal="a", t0=_T0, t_end=_T_END,
                          session_cap=cap)
            self.assertIn("REACHED on trials: 120 trials in --",
                          summ.render_text())

    def test_cap_off(self):
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END,
            session_cap={"enabled": False, "max_trials": 120,
                         "max_minutes": 45.0, "reached": None})
        self.assertIn("Cap:      off", summ.render_text())

    def test_water_target_line(self):
        target = {"daily_water_ml": 8.0, "earned_ml": 5.5, "fraction": 0.688,
                  "supplement_ml": 2.5}
        summ = _build(
            session_id="s", animal="a", t0=_T0, t_end=_T_END, water_target=target)
        self.assertEqual(summ.as_dict()["water_target"], target)
        self.assertIn("Water target (this session only): earned 5.50 mL = 69% "
                      "of 8.0 mL target (this session only; shortfall 2.50 mL)",
                      summ.render_text())


if __name__ == "__main__":
    unittest.main()
