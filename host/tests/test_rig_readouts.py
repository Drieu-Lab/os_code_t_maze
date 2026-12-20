"""
test_rig_readouts.py - the camera-led Rig view's readout text (ADR-0330).

Pure stdlib: the figures come from ``phase3_stats.compute`` over real
Phase3Log snapshots, the Behavior snapshot, the controllers'
``training_progress()`` dicts and :class:`PortCounts`; this checks only the
formatting and the header state words.

Run from host/:  python -m unittest tests.test_rig_readouts
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import tkinter as tk
import types
import unittest

from tmaze.core import protocol
from tmaze.core.phase3 import phase3_stats
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import CORRECT, INCORRECT
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence
from tmaze.core.session import rig_readouts as rr
from tmaze.core.session.port_counts import PortCounts


def _snapshot(n_scored, *, errors=(), high_tone_is_left=True):
    seq = TrialSequence(TrialConfig(max_trials=40, block_size=20, max_same_run=3,
                                    high_tone_is_left=high_tone_is_left), seed=7)
    log = Phase3Log(seq, animal="600", session_start_iso="2026-12-19T12:00:00")
    arms = [r.correct_arm for r in log.snapshot(0, armed=True).rows]
    for i in range(n_scored):
        wrong = "RIGHT" if arms[i] == "LEFT" else "LEFT"
        log.choice_scored(i, wrong if i in errors else arms[i],
                          INCORRECT if i in errors else CORRECT, f"t{i}")
    return log.snapshot(n_scored, armed=True)


class ClockAndLimitTest(unittest.TestCase):
    def test_nothing_before_start(self):
        self.assertEqual(rr.clock_text(None), "")
        self.assertEqual(rr.limit_figure(None), (rr.DASH, "starts at Start"))

    def test_clock_against_the_time_limit_with_pauses(self):
        p = {"training_s": 1330.4, "max_minutes": 45, "paused_s": 0.0}
        self.assertEqual(rr.clock_text(p), "22:10 / 45:00")
        p.update(paused_s=75)
        self.assertEqual(rr.clock_text(p), "22:10 / 45:00 \u00b7 paused 1:15")
        self.assertEqual(rr.clock_text({"training_s": 61}), "1:01")

    def test_cap_counts_normal_trials_and_shaping_counts_rewards(self):
        self.assertEqual(rr.limit_figure({"unit": "trials", "count": 87,
                                          "max_count": 120}),
                         ("87 / 120", "normal trials only"))
        self.assertEqual(rr.limit_figure({"unit": "events", "count": 3,
                                          "max_count": None}),
                         ("3 (no limit)", "counted rewards"))


class CuedFiguresTest(unittest.TestCase):
    def test_figures_follow_phase3_stats(self):
        snap = _snapshot(10, errors=(1, 4))
        stats = phase3_stats.compute(snap)
        f = rr.cued_figures(stats, snap, None)
        self.assertEqual(f["completed"], ("10", "8 correct \u00b7 2 errors"))
        self.assertEqual(f["overall"], ("80%", "8/10 normal"))
        self.assertEqual(f["recent"][1], f"last {stats.window_n} normal")
        self.assertEqual(f["left_right"],
                         f"{stats.left_choices} / {stats.right_choices}")
        self.assertEqual(f["alternation"], "not measured")

    def test_cue_rows_follow_the_animals_mapping(self):
        for left in (True, False):
            snap = _snapshot(6, high_tone_is_left=left)
            stats = phase3_stats.compute(snap)
            high, low = rr.cued_figures(stats, snap, None)["cues"]
            self.assertTrue(high[0].endswith("Left" if left else "Right"))
            self.assertTrue(low[0].endswith("Right" if left else "Left"))
            self.assertIn("kHz", high[0])
            done = stats.high_completed
            self.assertEqual(high[1], f"100% \u00b7 {done}/{done}" if done
                             else f"{rr.DASH} \u00b7 0 trials")

    def test_title_names_a_trial_inside_the_plan(self):
        snap = _snapshot(10)
        stats = phase3_stats.compute(snap)
        self.assertTrue(rr.cued_title(snap, stats).endswith("trial 11"))
        end = dataclasses.replace(snap, current_index=snap.total)
        self.assertTrue(rr.cued_title(end, stats).endswith(f"trial {snap.total}"))
        stopped = dataclasses.replace(snap, finished=True)
        self.assertTrue(rr.cued_title(stopped, stats).endswith(
            "stopped after 10 trials"))

    def test_empty_session_shows_dashes(self):
        stats = phase3_stats.compute(None)
        f = rr.cued_figures(stats, None, None)
        self.assertEqual(f["overall"][0], rr.DASH)
        self.assertEqual(f["cues"], [])


class ExcursionTest(unittest.TestCase):
    def test_dashes_without_a_snapshot(self):
        self.assertTrue(all(v == rr.DASH for v in rr.excursion_lines(None).values()))

    def test_lines(self):
        b = types.SimpleNamespace(
            stem_choices=79, nonstem_choices=7, compliance_cum=79 / 86,
            same_side_run_cur=1, same_side_run_side="left", same_side_run_max=4,
            same_side_run_max_side="right", trials_per_min=3.62,
            distance_cm=18850.0, distance_contributed=True)
        lines = rr.excursion_lines(b)
        self.assertEqual(lines["through"], "92% \u00b7 79/86")
        self.assertEqual(lines["run"], "1 L \u00b7 max 4 R")
        self.assertEqual(lines["rate"], "3.6")
        self.assertEqual(lines["distance"], "188 m")
        b.distance_contributed = False
        b.same_side_run_side = None
        lines = rr.excursion_lines(b)
        self.assertEqual(lines["distance"], rr.DASH)
        self.assertEqual(lines["run"], "1 \u00b7 max 4 R")


class ShapingTest(unittest.TestCase):
    def test_reward_acquisition(self):
        p = {"unit": "events", "count": 84, "max_count": 150,
             "benchmark": {"earned": 105, "minutes": 45}}
        f = rr.shaping_figures(p)
        self.assertEqual(f["earned"], ("84", "counted rewards"))
        self.assertEqual(f["limit"], ("84 / 150", "counted rewards"))
        self.assertEqual(f["benchmark"], ("105 in 45 min", "reference only"))
        self.assertEqual(rr.shaping_figures(None)["benchmark"],
                         (rr.DASH, "no benchmark"))


class HeaderTest(unittest.TestCase):
    def test_status_words(self):
        self.assertEqual(rr.header_status({}, False), ("Not recording", rr.OK))
        active = {"active": True, "mode": "phase3"}
        self.assertEqual(rr.header_status(active, False), ("Training active", rr.OK))
        self.assertEqual(rr.header_status(dict(active, mode="free"), False)[0],
                         "Recording")
        self.assertEqual(rr.header_status(dict(active, paused=True), False),
                         ("Training paused", rr.ATTENTION))
        self.assertEqual(rr.header_status(active, True)[1], rr.ALERT)
        self.assertEqual(rr.header_status(dict(active, faults=["camera"]), True)[0],
                         "Fault \u00b7 see the status line")
        self.assertEqual(rr.header_status({"stop_ts": 5.0}, False)[0],
                         "Session closed")
        self.assertEqual(rr.header_status(dict(active, stopping=True), False)[0],
                         "Stopping\u2026")

    def test_behavior_and_video(self):
        on = {"active": True, "save": True, "video": True}
        self.assertEqual(rr.behavior_text(on), "Behavior saving")
        self.assertEqual(rr.behavior_text(dict(on, save=False)), "Behavior not saved")
        self.assertEqual(rr.behavior_text({}), "")
        self.assertEqual(rr.video_text(on, {"last_write": 99.0}, 100.0),
                         ("Video saving", rr.OK))
        self.assertEqual(rr.video_text(on, {"last_write": 90.0}, 100.0),
                         ("Video stalled", rr.ALERT))
        self.assertEqual(rr.video_text(on, {}, 100.0), ("Video not saving", rr.ALERT))
        self.assertEqual(rr.video_text(dict(on, video=False), {}, 0)[0], "Video off")
        self.assertEqual(rr.video_text({}, {"camera_open": True}, 0)[0], "Camera live")
        self.assertEqual(rr.video_text({}, {}, 0), ("Camera closed", rr.ATTENTION))


class PortCountsTest(unittest.TestCase):
    def setUp(self):
        self.counts = PortCounts(2, liquid_getter=lambda: "10% sucrose")

    def add(self, line):
        return self.counts.add(protocol.classify(line))

    def test_center_licks_count_rising_edges_on_the_center_channel(self):
        self.assertEqual(self.add("100,L,2,1"), "lick")
        self.assertEqual(self.add("110,L,2,0"), "")
        self.assertEqual(self.add("120,L,0,1"), "")
        self.assertEqual(self.counts.licks, 1)

    def test_each_center_pulse_counts_once(self):
        self.assertEqual(self.add("12550,SOL,2,1"), "")
        self.assertEqual(self.add("13000,REWARD,CENTER,500"), "pulse")
        self.assertEqual(self.add("14000,REWARD,2,MANUAL,365"), "pulse")
        self.assertEqual(self.add("15000,REWARD,0,MANUAL,100"), "")
        self.assertEqual(self.counts.pulses, 2)
        self.assertGreater(self.counts.auto_ul, 0)
        self.assertGreater(self.counts.manual_ul, 0)
        ml, split = rr.water_lines(self.counts)
        self.assertTrue(ml.endswith(" mL"))
        self.assertTrue(split.startswith("Automatic "))

    def test_reset_and_unknown_center(self):
        self.add("100,L,2,1")
        self.counts.reset()
        self.assertEqual((self.counts.licks, self.counts.pulses,
                          self.counts.total_ul), (0, 0, 0.0))
        blind = PortCounts(None)
        self.assertEqual(blind.add(protocol.classify("100,L,2,1")), "")


class TkModulesTest(unittest.TestCase):
    """The overlay counts only during a session; a failing getter does not stop
    the header's polling."""

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - no display
            self.skipTest(f"no Tk display: {exc}")
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_port_signals_count_from_start_to_stop_only(self):
        from tmaze.ui.rig_camera_layout import PortSignals
        active = {"on": False}
        counts = PortCounts(2)
        signals = PortSignals(tk.Frame(self.root), counts,
                              session_active=lambda: active["on"])
        lick = protocol.classify("100,L,2,1")
        signals.apply(lick)
        self.assertEqual(counts.licks, 0)
        active["on"] = True
        signals.apply(lick)
        signals.apply(lick)
        self.assertEqual(counts.licks, 2)
        active["on"] = False
        signals.apply(lick)
        self.assertEqual(counts.licks, 2)      # frozen after Stop
        active["on"] = True
        signals.apply(lick)
        self.assertEqual(counts.licks, 1)      # the next session starts at 0
        signals.close()

    def test_header_keeps_polling_after_a_getter_error(self):
        from tmaze.ui import rig_camera_layout as rcl

        class Active:
            def header_state(self):
                return {"active": True}

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            header = rcl.RigHeader(self.root, animal_getter=lambda: "600",
                                   session_getter=Active,
                                   progress_getter=lambda: {"training_s": "bad"},
                                   limit_getter=lambda: None,
                                   camera_getter=lambda: None)
            header._tick()
            header._tick()
        self.assertIsNotNone(header._job)
        self.assertEqual(err.getvalue().count("[rig view] RigHeader"), 1)
        header.close()

    def test_header_names_a_missing_procedure(self):
        from tmaze.ui import rig_camera_layout as rcl
        state = {"active": False, "mode": "", "stage": ""}

        class Idle:
            def header_state(self):
                return state

        header = rcl.RigHeader(self.root, animal_getter=lambda: "600",
                               session_getter=Idle, progress_getter=lambda: None,
                               limit_getter=lambda: None, camera_getter=lambda: None)
        self.addCleanup(header.close)
        header.refresh()
        self.assertEqual(header._stage.cget("text"), "No procedure chosen")
        state.update(mode="rules", stage="Phase 1")
        header.refresh()
        self.assertEqual(header._stage.cget("text"), "Rules Shaping \u00b7 Phase 1")


if __name__ == "__main__":
    unittest.main()
