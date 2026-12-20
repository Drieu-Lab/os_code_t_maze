"""The Metrics tab (docs/decisions/0338): the traces and the choice raster on
one trial axis, the Plot options toggle, and the session strip whose Stop,
Mark moment and Pause act through the Session panel and never start a session.

No camera, serial port or rig process: the session and the task are fakes and
the plots read no snapshot ("Not armed.").

Run from host/:  python -m unittest tests.test_metrics_tab
"""
from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import CORRECT
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence
from tmaze.core.session import rig_readouts as rr
from tmaze.ui import experiment_control as ec
from tmaze.ui.metrics_tab import MetricsSessionStrip, MetricsTab
from tmaze.ui.rig_camera_layout import _SEVERITY_BG
from tmaze.ui.session_controller import SessionControlView
from tmaze.ui.trial_control_bar import TrialControlBar


def _snapshot(n_scored):
    seq = TrialSequence(TrialConfig(max_trials=40, block_size=20, max_same_run=3,
                                    high_tone_is_left=True), seed=7)
    log = Phase3Log(seq, animal="600", session_start_iso="2026-12-19T12:00:00")
    arms = [r.correct_arm for r in log.snapshot(0, armed=True).rows]
    for i in range(n_scored):
        log.choice_scored(i, arms[i], CORRECT, f"2026-12-19T12:{i:02d}:00")
    return log.snapshot(n_scored, armed=True)


class _Session:
    def __init__(self):
        self.hs = {"active": False}
        self.stops = 0
        self.marks = 0
        self.status = "session: off"

    def header_state(self):
        return dict(self.hs)

    def request_stop(self):
        self.stops += 1

    def mark_moment(self):
        self.marks += 1

    def status_text(self):
        return self.status

    def mark_text(self):
        return "Marked 10:00:00" if self.marks else ""


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.parts = []
        self.addCleanup(self._close)

    def _close(self):
        for part in self.parts:
            part.close()
        self.root.update_idletasks()        # run pending draws before destroy


class MetricsTabTest(_TkCase):
    def setUp(self):
        super().setUp()
        self.tab = MetricsTab(self.root, state_getter=lambda: None)
        self.parts.append(self.tab)
        self.tab.widget().pack(fill=tk.BOTH, expand=True)
        self.root.update_idletasks()

    def test_plots_share_one_axis_and_raster_has_no_own_controls(self):
        self.assertIs(self.tab.traces._axis, self.tab.axis)
        self.assertIs(self.tab.raster._axis, self.tab.axis)
        self.assertIsNone(self.tab.raster._scrollbar)
        self.assertFalse(hasattr(self.tab.raster, "_width_var"))

    def test_plots_are_stacked_in_one_column(self):
        traces = self.tab.traces.widget().grid_info()
        raster = self.tab.raster.widget().grid_info()
        self.assertEqual((int(traces["row"]), int(traces["column"])), (0, 0))
        self.assertEqual((int(raster["row"]), int(raster["column"])), (1, 0))

    def test_traces_controls_drive_both_plots(self):
        self.tab.raster._dirty = False
        self.tab.traces._width_var.set("30")
        self.assertEqual(self.tab.axis.width, 30.0)
        self.assertTrue(self.tab.raster._dirty)
        self.tab.raster._dirty = False
        self.tab.traces._win_var.set("12")
        self.assertEqual(self.tab.axis.window_n, 12)
        self.assertTrue(self.tab.raster._dirty)

    def test_probe_checkbox_turns_off_raster_probe_shading(self):
        from matplotlib.figure import Figure
        self.tab.raster._dirty = False
        self.tab.traces._probe_cb.invoke()
        self.assertFalse(self.tab.axis.show_probe)
        self.assertTrue(self.tab.raster._dirty)
        res = SimpleNamespace(blocks=[], probe_blocks=[
            SimpleNamespace(start_trial=3, end_trial=5)])
        ax = Figure().subplots()
        self.tab.raster._shade(ax, res)
        self.assertEqual(len(ax.patches), 0)
        self.tab.traces._probe_cb.invoke()
        self.tab.raster._shade(ax, res)
        self.assertEqual(len(ax.patches), 1)

    def test_drawn_plots_share_x_limits(self):
        snap = _snapshot(12)
        for view in (self.tab.traces, self.tab.raster):
            view._state_getter = lambda: snap
        self.tab.traces._width_var.set("8")
        for _ in range(2):                      # extents settle in one pass
            self.tab.traces._redraw(snap)
            self.tab.raster._redraw(snap)
        raster_x = self.tab.raster._fig.axes[0].get_xlim()
        self.assertEqual(raster_x, (4.5, 12.5))
        for ax in self.tab.traces._fig.axes:
            self.assertEqual(ax.get_xlim(), raster_x)

    def test_scroll_redraws_both_at_the_same_limits(self):
        snap = _snapshot(12)
        self.tab.traces._width_var.set("8")
        self.tab.traces._redraw(snap)
        self.tab.raster._redraw(snap)
        self.tab.axis.scroll("scroll", -1, "pages")
        self.tab.traces._redraw(snap)
        self.tab.raster._redraw(snap)
        raster_x = self.tab.raster._fig.axes[0].get_xlim()
        self.assertEqual(raster_x, (0.0, 8.0))
        self.assertEqual(self.tab.traces._fig.axes[0].get_xlim(), raster_x)

    def test_plot_options_hide_without_changing_settings(self):
        traces = self.tab.traces
        self.assertEqual(traces._options.winfo_manager(), "pack")
        traces._show["iti"].set(False)
        traces._options_btn.invoke()
        self.assertEqual(traces._options.winfo_manager(), "")
        self.assertEqual(traces._options_btn.cget("text"), "Show plot options")
        self.assertFalse(traces._show["iti"].get())
        traces._options_btn.invoke()
        self.assertEqual(traces._options.winfo_manager(), "pack")
        self.assertEqual(traces._options_btn.cget("text"), "Hide plot options")

    def test_cursor_clear_button_follows_the_cursor(self):
        traces = self.tab.traces
        traces._last_trial = 5
        self.tab.axis.click_trial(3, last_trial=5)
        traces._update_readout(SimpleNamespace(trial=[], window_n=20,
                                               iti_window_n=20))
        self.assertIn("Trial 3", traces._readout_var.get())
        self.assertFalse(traces._clear_btn.instate(["disabled"]))
        traces._clear_btn.invoke()
        self.assertIsNone(self.tab.axis.cursor)

    def test_cursor_past_the_last_trial_is_cleared(self):
        self.tab.axis.set_cursor(8)
        self.tab.traces._last_trial = 0           # a new session, no trials yet
        self.tab.traces._update_readout(SimpleNamespace(trial=[], window_n=20,
                                                        iti_window_n=8))
        self.assertIsNone(self.tab.axis.cursor)
        text = self.tab.traces._readout_var.get()
        self.assertIn("Rates: rolling over the last 20 completed trials; "
                      "ITI median over the last 8.", text)
        self.assertIn("Click any plot", text)


class SessionStripTest(_TkCase):
    def setUp(self):
        super().setUp()
        self.session = _Session()
        self.rig_view = []
        self.limit = False
        self.strip = MetricsSessionStrip(
            self.root, session_getter=lambda: self.session,
            progress_getter=lambda: None, limit_getter=lambda: self.limit,
            camera_getter=lambda: None,
            on_rig_view=lambda: self.rig_view.append(1))
        self.parts.append(self.strip)

    def _button(self, text):
        for w in self.strip.widget().winfo_children()[0].winfo_children():
            if isinstance(w, ttk.Button) and w.cget("text") == text:
                return w
        self.fail(f"no {text!r} button")

    def test_stop_only_while_recording(self):
        self.strip.refresh()
        self.assertTrue(self.strip.stop_btn.instate(["disabled"]))
        self.session.hs = {"active": True, "stopping": True}
        self.strip.refresh()
        self.assertFalse(self.strip.stop_btn.instate(["disabled"]))
        self.strip.stop_btn.invoke()
        self.assertEqual(self.session.stops, 1)

    def test_fault_and_limit_turn_the_status_red(self):
        self.session.hs = {"active": True, "faults": ["video"]}
        self.session.status = "ACTIVE  600_x  [Resume refused: video lost]"
        self.strip.refresh()
        self.assertIn("Fault", self.strip._status.cget("text"))
        self.assertEqual(self.strip._status.cget("background"),
                         _SEVERITY_BG[rr.ALERT])
        self.assertIn("Resume refused", self.strip._line.cget("text"))
        self.session.hs = {"active": True}
        self.limit = True
        self.strip.refresh()
        self.assertIn("Limit reached", self.strip._status.cget("text"))

    def test_unreadable_state_is_not_shown_as_not_recording(self):
        def broken():
            raise RuntimeError("boom")
        self.session.header_state = broken
        self.session.is_active = lambda: True
        self.strip.refresh()
        self.assertIn("unavailable", self.strip._status.cget("text"))
        self.assertNotIn("Not recording", self.strip._status.cget("text"))
        self.assertFalse(self.strip.stop_btn.instate(["disabled"]))

    def test_mark_and_back_to_rig_view(self):
        self.strip.mark_btn.invoke()
        self.strip.refresh()
        self.assertEqual(self.session.marks, 1)
        self.assertIn("Marked 10:00:00", self.strip._line.cget("text"))
        self._button("Back to Rig view").invoke()
        self.assertEqual(self.rig_view, [1])

    def test_no_start_button(self):
        texts = [w.cget("text") for w in
                 self.strip.widget().winfo_children()[0].winfo_children()
                 if isinstance(w, ttk.Button)]
        self.assertFalse(any("Start" in t for t in texts))


class PauseOnlyBarTest(_TkCase):
    def test_keys_build_only_pause_with_the_same_rules(self):
        paused = {"v": False}
        bar = TrialControlBar(self.root, callbacks={}, state_getter=lambda: None,
                              paused_getter=lambda: paused["v"],
                              pause_available=lambda: True, horizontal=True,
                              keys=("pause",))
        self.parts.append(bar)
        self.assertEqual(list(bar._buttons), ["pause"])
        bar._refresh()
        self.assertFalse(bar._buttons["pause"].instate(["disabled"]))
        paused["v"] = True
        bar._refresh()
        self.assertEqual(bar._buttons["pause"].cget("text"), "Resume")


class RequestStopTest(unittest.TestCase):
    def test_stops_a_recording_and_never_starts_one(self):
        calls = []
        fake = SimpleNamespace(_active=False,
                               _stop_session=lambda: calls.append("stop"),
                               _start_session=lambda: calls.append("start"))
        SessionControlView.request_stop(fake)
        self.assertEqual(calls, [])
        fake._active = True
        SessionControlView.request_stop(fake)
        self.assertEqual(calls, ["stop"])


class MetricsWiringTest(_TkCase):
    def test_strip_gets_pause_only_and_rig_view_selects_the_tab(self):
        notebook = ttk.Notebook(self.root)
        for title in ("Rig view", "Metrics"):
            notebook.add(ttk.Frame(notebook), text=title)
        notebook.select(1)
        tab = MetricsTab(self.root, state_getter=lambda: None)
        self.parts.append(tab)
        made = []

        def make_ctrl_bar(parent, horizontal=False, keys=None):
            made.append((horizontal, keys))
            bar = TrialControlBar(parent, callbacks={}, state_getter=lambda: None,
                                  horizontal=horizontal, keys=keys)
            self.parts.append(bar)
            return bar

        task = SimpleNamespace(session_mode=lambda: "phase3", choice=lambda: None,
                               phase3=SimpleNamespace())
        ec.finish_metrics_tab(tab, session=_Session(), camera=None,
                              task_getter=lambda: task,
                              make_ctrl_bar=make_ctrl_bar,
                              on_rig_view=lambda: ec.select_tab(notebook,
                                                                "Rig view"))
        self.assertEqual(made, [(True, ("pause",))])
        strip = tab._parts[-1]
        self.assertIsInstance(strip, MetricsSessionStrip)
        strip.refresh()
        for w in strip.widget().winfo_children()[0].winfo_children():
            if isinstance(w, ttk.Button) and w.cget("text") == "Back to Rig view":
                w.invoke()
        self.assertEqual(notebook.tab(notebook.select(), "text"), "Rig view")


if __name__ == "__main__":
    unittest.main()
