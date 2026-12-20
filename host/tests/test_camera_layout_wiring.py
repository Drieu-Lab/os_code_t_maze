"""The camera layout's wiring in Experiment Control (docs/decisions/0330):
``finish_camera_layout`` puts the trial controls in the Session panel's
action slot and reads the procedure for the header and readouts, keeping the
last procedure's readouts after Stop clears the choice (ADR-0332). Also the
classic layout's session-only reward and lick totals (docs/decisions/0336)
and the warning when the camera layout falls back to the classic one.

No camera, serial port or rig process: the session and task are fakes.

Run from host/:  python -m unittest tests.test_camera_layout_wiring
"""
from __future__ import annotations

import dataclasses
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace

from tmaze.core.cue_command import CueStimulus, STIM_AM_NOISE
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.trial_sequence import TrialConfig, TrialSequence
from tmaze.core.session.session_meta import MODE_PHASE3, MODE_RULES
from tmaze.ui import experiment_control as ec
from tmaze.ui.camera_view import CameraView
from tmaze.ui.rig_camera_layout import RigHeader, RigReadouts
from tmaze.ui.spatial_ribbon_view import SpatialRibbonView


def _texts(widget):
    out = []
    pending = [widget]
    while pending:
        w = pending.pop()
        try:
            out.append(str(w.cget("text")))
        except tk.TclError:
            pass
        pending.extend(w.winfo_children())
    return out


class _Task:
    def __init__(self):
        self._choice = None
        self.phase3 = SimpleNamespace(training_progress=lambda: None,
                                      limit_reached=lambda: None)
        self.rules = SimpleNamespace(training_progress=lambda: {"unit": "events", "count": 1},
                                     limit_reached=lambda: None)

    def choice(self):
        return self._choice

    def session_mode(self):
        return self._choice[0] if self._choice else MODE_PHASE3


class CameraLayoutWiringTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.modules = []
        self.addCleanup(self._close_modules)
        body = ttk.Frame(self.root)
        side = ttk.Frame(body)
        self.cam = {"header": ttk.Frame(self.root), "body": body,
                    "wide": ttk.Frame(body), "side_bar": ttk.Frame(side),
                    "compact": ttk.Frame(side),
                    "panels": {k: ttk.Frame(side) for k in (
                        "readouts", "camera", "diagnostics", "behavior")}}

        def make_ctrl_bar(parent, horizontal=False):
            bar = ttk.Frame(parent)
            ttk.Button(bar, text="Pause").pack()
            return SimpleNamespace(widget=lambda: bar)

        self.cam["make_ctrl_bar"] = make_ctrl_bar
        self.hs = {}
        self.session = SimpleNamespace(
            action_slot=ttk.Frame(self.root), header_state=lambda: dict(self.hs),
            marked_trial_indices=lambda: [], is_active=lambda: False)
        self.task = _Task()
        self.plan = None
        ec.finish_camera_layout(
            self.cam, session=self.session, camera=None,
            add_module=self.modules.append, phase3_state=lambda: None,
            phase3_ribbon_state=lambda: self.plan, task_getter=lambda: self.task,
            animal_getter=lambda: "600", behavior_getter=lambda: None,
            session_active=lambda: False,
            profile="RJ", quit_rig=lambda: None)

    def _close_modules(self):
        for m in self.modules:
            closer = getattr(m, "close", None)
            if closer:
                closer()

    def _module(self, cls):
        [m] = [m for m in self.modules if isinstance(m, cls)]
        return m

    def test_trial_controls_land_in_the_session_action_slot(self):
        texts = _texts(self.session.action_slot)
        self.assertIn("Pause", texts)
        self.assertIn("Manual reward", texts)

    def test_restored_camera_window_does_not_follow_each_image_request(self):
        # B15: use the initial restore size, not a test-imposed geometry.
        root = self.root
        root.attributes("-alpha", 0)
        ec._size_camera_window(root)
        root.deiconify()
        root.update_idletasks()
        root.state("normal")
        body = self.cam["body"]
        body.pack(fill="both", expand=True)
        self.cam["wide"].pack(side="bottom", fill="x")
        preview = ttk.Label(body)
        preview.pack(side="left", fill="y")
        side = self.cam["compact"].master
        side.pack(fill="both", expand=True)
        self.cam["compact"].pack(side="bottom", fill="x")
        ribbon = self._module(SpatialRibbonView)
        view = SimpleNamespace(frame=body, _preview=preview, _preview_w=480,
                               _preview_reserve_w=ec.CAMERA_SIDE_MIN_W + 40)
        frame = SimpleNamespace(shape=(1024, 1280, 3))
        root.update_idletasks()
        size = root.winfo_width(), root.winfo_height()
        for wide in (False, True, False, True):
            ribbon._width_btn.invoke()
            self.assertEqual(ribbon.wide, wide)
            widths = []
            for _ in range(6):
                view._photo = tk.PhotoImage(master=root, width=view._preview_w,
                                           height=round(view._preview_w * .8))
                preview.configure(image=view._photo)
                root.update_idletasks()
                widths.append(CameraView._preview_width(view, frame))
                self.assertEqual((root.winfo_width(), root.winfo_height()), size)
            self.assertEqual(len(set(widths[-3:])), 1)
            self.assertTrue(ribbon.widget().winfo_ismapped())
            self.assertLessEqual(preview.winfo_reqheight(), preview.winfo_height())

    def test_mapping_follows_preview_and_live_without_revealing_trials(self):
        ribbon = self._module(SpatialRibbonView)
        seq = TrialSequence(TrialConfig(max_trials=40, block_size=20), seed=7)
        log = Phase3Log(seq, animal="000", session_start_iso="2026-12-20T12:00:00")
        self.plan = dataclasses.replace(log.snapshot(0, armed=False),
                                        high_tone_is_left=True, high_tone_hz=8025,
                                        low_tone_hz=4000, probe_start_trials=(6,),
                                        probe_enabled=True)

        def refresh():
            ribbon.widget().after_cancel(ribbon._job)
            ribbon._poll()
            return ribbon._mapping.cget("text")

        self.assertIn("Pure tones · HIGH 8.025 kHz → Left · LOW 4 kHz → Right", refresh())
        ribbon._reveal.set(False)
        ribbon._redraw()
        ribbon._width_btn.invoke()
        ribbon._select(6)
        ribbon._draw()
        self.assertIn("Pure tones", ribbon._mapping.cget("text"))
        self.assertFalse(any(c.cue or c.target for c in ribbon._columns))
        c = ribbon._canvas
        draw = next(i for i in c.find_all()
                    if c.type(i) == "text" and c.itemcget(i, "text") == "Draw")
        self.assertIn("bold", c.itemcget(draw, "font"))
        self.plan = dataclasses.replace(self.plan, high_tone_is_left=False,
                                        stimulus=CueStimulus(kind=STIM_AM_NOISE,
                                                             am_fast_hz=24, am_slow_hz=3.5))
        self.assertIn("AM noise · FAST 24 Hz → Right · SLOW 3.5 Hz → Left", refresh())
        self.plan = dataclasses.replace(self.plan, armed=True)
        self.assertIn("FAST 24 Hz → Right", refresh())
        self.plan = None
        self.assertEqual(refresh(), "")
        self.assertFalse(ribbon._columns)

    def test_header_follows_the_session_panel(self):
        header = self._module(RigHeader)
        self.hs = {"mode": "", "active": False}
        header.refresh()
        self.assertEqual(header._stage.cget("text"), "No procedure chosen")
        self.assertEqual(header._status.cget("text"), "Not recording")
        self.hs = {"mode": MODE_RULES, "active": True, "faults": ["camera"]}
        header.refresh()
        self.assertIn("Shaping", header._stage.cget("text"))
        self.assertEqual(header._status.cget("text"), "Fault \u00b7 see the status line")

    def test_readouts_keep_the_last_procedure_after_stop(self):
        readouts = self._module(RigReadouts)
        self.task._choice = (MODE_RULES, "guided")
        self.assertEqual(readouts._mode_getter(), MODE_RULES)
        self.assertEqual(readouts._progress_getter(), {"unit": "events", "count": 1})
        self.task._choice = None                       # Stop clears the choice
        self.hs = {"mode": MODE_RULES, "active": False, "stop_ts": 1}
        self.assertEqual(readouts._mode_getter(), MODE_RULES)
        self.assertEqual(readouts._progress_getter(), {"unit": "events", "count": 1})
        self.hs = {"mode": "", "active": False}       # different animal
        self.assertIsNone(readouts._progress_getter())
        self.task._choice = (MODE_PHASE3, "cued")      # a new choice wins
        self.assertEqual(readouts._mode_getter(), MODE_PHASE3)


class _Tally:
    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1


class SessionTallyGateTest(unittest.TestCase):
    def test_counts_start_to_stop_and_resets_at_each_start(self):
        session = SimpleNamespace(n=0, active=False)
        session.start_count = lambda: session.n
        session.is_active = lambda: session.active
        tallies = (_Tally(), _Tally())
        gate = ec.SessionTallyGate(lambda: session, tallies)
        self.assertFalse(gate.counting())              # a flush before Start
        self.assertEqual([t.resets for t in tallies], [0, 0])
        session.n, session.active = 1, True            # Start
        self.assertTrue(gate.counting())
        self.assertEqual([t.resets for t in tallies], [1, 1])
        self.assertTrue(gate.counting())               # no second reset
        session.active = False                          # Stop: totals stay
        self.assertFalse(gate.counting())
        self.assertEqual([t.resets for t in tallies], [1, 1])
        session.n, session.active = 2, True            # the next Start
        gate.counting()
        self.assertEqual([t.resets for t in tallies], [2, 2])

    def test_no_session_panel_counts_nothing(self):
        self.assertFalse(ec.SessionTallyGate(lambda: None, ()).counting())


class LayoutFallbackTest(unittest.TestCase):
    def test_only_a_failed_camera_layout_is_reported(self):
        self.assertEqual(ec.layout_fallback_text(ec.LAYOUT_CLASSIC, "x"), "")
        self.assertEqual(ec.layout_fallback_text(ec.LAYOUT_CAMERA, None), "")
        text = ec.layout_fallback_text(ec.LAYOUT_CAMERA, ImportError("no PIL"))
        self.assertIn("no PIL", text)
        self.assertIn("classic layout", text)


if __name__ == "__main__":
    unittest.main()
