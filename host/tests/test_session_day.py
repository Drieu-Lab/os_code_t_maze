"""Growing operator-day replay (design Â§11). Synthetic animals and temporary files.

R1â€“R8 refer to the design consolidation cases. Until each fix lands, check
the inputs and healthy controls, never require the failure as the outcome.
The shaping switch uses the matching test_day cases in test_session_rules_wiring.
"""

import functools
import itertools
import json
import os
import shutil
import tempfile
import threading
import time
import tkinter as tk
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests import test_phase3_presets_wiring as presets
from tests import test_session_bench_wiring as bench
from tests import test_session_phase3_wiring as wiring
from tests.assigned_choice import operator_uses_own_plan
from tmaze.core import protocol
from tmaze.core.maze_state import (
    CENTRAL_STEM, HUB, IN_WELL, LEFT_CHOICE, RIGHT_CHOICE, UP_STEM, RatState)
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.reward import valve_liquids
from tmaze.core.phase3 import spatial_ribbon
from tmaze.core.session import (bundle_audit, recording_layout, session_config,
                                session_registry, task_summary)
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.core.session.session_meta import MODE_FREE, MODE_PHASE3
from tmaze.io.rig_io import RigClient
from tmaze.ui import session_controller
from tmaze.ui.behavior_view import BehaviorView
from tmaze.ui.experiment_control import build_solenoid_panel, send_task_command, shutdown_rig
from tmaze.ui.task_view import TaskControlView
from tmaze.ui.trial_control_bar import TrialControlBar
from tmaze.vision.maze_pipeline import MazeStatePipeline, TrackBundle


def at_second(stamp):
    """Control only the folder timestamp, leaving worker clocks alone."""
    clock = mock.Mock(wraps=time)
    clock.strftime.side_effect = lambda fmt, *args: (
        stamp if fmt == "%Y%m%d_%H%M%S" else time.strftime(fmt, *args))
    return mock.patch.object(session_controller, "time", clock)


def contents(folder):
    return {p.relative_to(folder): p.read_bytes() if p.is_file() else None
            for p in Path(folder).rglob("*")}


def tracked(state):
    return TrackBundle(None, None, time.monotonic(), time.time(), state)


@contextmanager
def delayed_departure(task):
    """Suspend one tracking callback just before real queue admission (R2).

    Stop and Start run on the GUI thread while the tracking worker waits.
    Only the timing is forced; all commands still use the real queue.
    """
    departure = tracked(RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                                 entered=CENTRAL_STEM, exited=HUB,
                                 valid=True, confidence=1.0))
    waiting, resume = threading.Event(), threading.Event()
    enqueue = task._enqueue_act

    def delay(item):
        if item[0] == "frame" and item[1] is departure:
            waiting.set()
            if not resume.wait(10):
                raise AssertionError("animal handoff stalled")
        enqueue(item)

    with ThreadPoolExecutor(max_workers=1) as worker, mock.patch.object(
            task, "_enqueue_act", delay):
        callback = worker.submit(task._on_fast_state, departure)
        try:
            if not waiting.wait(5):
                raise AssertionError("departure never reached queue admission")
            yield departure
        finally:
            resume.set()
            callback.result(timeout=5)


def send_frames(task, *frames):
    """Wait for the worker to finish even if the last frame was rejected."""
    for frame in frames:
        task._on_fast_state(frame)
    done = threading.Event()
    task._act_queue.put_nowait(done)
    if not done.wait(5):
        raise AssertionError("actuation worker stalled")


def walk(task, *points, start_at=None):
    """Keep both production estimators running across the handoff."""
    from tests.test_well_reward import tr
    for i, point in enumerate(points):
        stamp = time.monotonic() if start_at is None else start_at + 0.1 * i
        task._pipeline.on_track(tr(*point) if point else None, None, stamp)
    send_frames(task)


def tracking_switch(task):
    """Use the checkbox and CameraView tracking logic, with no camera hardware."""
    from tmaze.ui.camera_view import CameraView
    from tmaze.ui.tracker_view import TrackerControlView
    camera = CameraView.__new__(CameraView)
    camera._pipeline = task._pipeline
    camera._tracker = object()
    camera._track_on = threading.Event()
    camera._track_slot = mock.Mock()
    camera._track_pub = mock.Mock()
    task._camera.tracking_enabled = camera.tracking_enabled
    tab = TrackerControlView.__new__(TrackerControlView)
    tab._camera = camera
    tab._enable_var = tk.BooleanVar(master=task.frame)

    def toggle(on):
        tab._enable_var.set(on)
        tab._on_enable()

    toggle(True)
    return toggle


@contextmanager
def pending_send(case, task, frame):
    """Let one real task request reach the socket lock before an operator action."""
    client = RigClient(case.root)
    client._sock = sock = mock.Mock()
    waiting = threading.Event()
    lock = threading.Lock()
    lock.acquire()

    def acquire(timeout):
        waiting.set()
        return lock.acquire(timeout=timeout)

    client._sock_lock = mock.Mock(acquire=acquire, release=lock.release)

    def send(cmd):
        return send_task_command(client, {"session": case.session}, cmd)

    with mock.patch.object(task, "_send", send), mock.patch.object(task._dispatcher, "_send", send):
        task._on_fast_state(frame)
        try:
            case.assertTrue(waiting.wait(3))
            yield sock
        finally:
            lock.release()
            send_frames(task)


def fail_video_at_rename(case):
    """Fail a real encoder write while the initial manifest rename is in progress."""
    from tests.test_camera_view_recording import CV, _make_view, np
    if CV.av is None:
        raise unittest.SkipTest("PyAV not installed")
    camera = _make_view(case.recordings)
    camera._latest_frame = np.zeros((48, 64, 3), dtype=np.uint8)
    for method in ("_open_outputs", "_write_frame", "_close_outputs", "_flush_remaining"):
        delattr(camera, method)  # use CameraView and PyAV, not the worker fixture's stubs
    enc = camera._encode_thread = threading.Thread(target=camera._encode_loop, daemon=True)
    enc.start()
    original = os.replace
    observed = []

    def publish(src, dst):
        if Path(dst).name.startswith("session_600_"):
            camera._enqueue(camera._latest_frame, (time.time(), "", "", "", (), "", (), ()))
            closed = camera._writer_closed.wait(3)
            original(src, dst)
            observed.append((closed, session_registry.scan(case.recordings)))
            return
        original(src, dst)

    try:
        with mock.patch.object(case.session, "_camera", camera), \
                mock.patch.object(CV._VideoWriter, "write", side_effect=OSError("disk full")) as write, \
                mock.patch("os.replace", publish), at_second("20261215_141500"):
            case.session._start_session()
            write.assert_called_once()
            case.assertFalse(case.session.is_active(), case.session._status_var.get())
            case.assertEqual(observed, [(True, [])])
    finally:
        camera._stop.set()
        enc.join(5)
    camera._run_ui_calls()
    case.assertNotIn("Saved recording", camera._conn_status)
    case.assertFalse(session_registry.scan(case.recordings))


class HeadlessDestinationTest(unittest.TestCase):
    def test_only_the_first_claim_succeeds_even_with_a_new_root(self):
        with tempfile.TemporaryDirectory() as base:
            folder = Path(base, "new", "000_20261214_100000")
            session_controller._reserve_session_folder(str(folder))
            before = contents(folder)
            with self.assertRaises(FileExistsError):
                session_controller._reserve_session_folder(str(folder))
            self.assertEqual(contents(folder), before)


class DestinationTests(unittest.TestCase):
    setUp = bench.SessionBenchWiringTest.setUp
    _run = bench.SessionBenchWiringTest._run

    def test_free_bench_then_experiment_have_independent_destinations(self):
        self.mode = "free"
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        with at_second("20261214_100000"):
            self.assertTrue(self._run(True))
            folder = self.session._session_dir
            before = contents(folder)
            self.assertTrue(self._run(False))
        self.assertEqual(contents(folder), before)
        self.assertEqual(session_registry.scan_roots([self.recordings]),
                         [self.session._session_dir])

    def test_existing_empty_and_partial_destinations_in_both_roots(self):
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        for testing, root in ((True, self.bench), (False, self.recordings)):
            for mode in ("free", "rules"):
                with self.subTest(testing=testing, mode=mode):
                    self.mode = mode
                    stamp = "20261214_100000" if mode == "free" else "20261214_100001"
                    folder = Path(root, "000_" + stamp)
                    folder.mkdir(parents=True)
                    if mode == "rules":
                        (folder / "task").mkdir()
                        (folder / "task" / "partial.csv").write_bytes(b"original")
                    before = contents(folder)
                    with at_second(stamp):
                        self.assertFalse(self._run(testing))
                    self.assertEqual(contents(folder), before)
                    self.assertIn(folder.name, self.session._status_var.get())
                    self.assertIn("already exists", self.session._status_var.get())

    def test_failed_root_creation_can_retry(self):
        blocked = Path(self.base, "not-a-folder")
        blocked.write_bytes(b"original")
        self.session._recordings_root = str(blocked)
        self.assertFalse(self._run(False))
        self.assertEqual(blocked.read_bytes(), b"original")
        self.session._recordings_root = self.recordings
        self.assertTrue(self._run(False))


class SessionDay(presets._Harness):
    _use_tab = wiring.SessionPhase3WiringTest._use_tab
    _run_correct_trial = wiring.SessionPhase3WiringTest._run_correct_trial
    _played_rows = wiring.SessionPhase3WiringTest._played_rows
    _summary_of = wiring.SessionPhase3WiringTest._summary_of
    _run_full_trial = wiring.SessionPhase3WiringTest._run_full_trial
    _hub = wiring.SessionPhase3WiringTest._hub

    def setUp(self):
        super().setUp()
        self.box = "600"
        p3 = self.phase3
        p3._animal_id = self.session._animal_id = lambda: self.box
        self.commands = []

        def send(command):
            self.commands.append(command)
            return True

        # As on the rig, a single dispatcher serves both the liquid field
        # and the task. Advance its clock so rapid simulated trips are distinct.
        p3._send = send
        p3._dispatcher = self.session._dispatcher = RewardDispatcher(
            send, clock=itertools.count(1, 5).__next__)
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        self.camera.write_files = True

    def _stop(self):
        self.session._stop_session()
        self._settle()

    def _check_plan(self, folder, preview):
        """Compare recorded inputs, planned choices and the acted-on reward."""
        record = self._bundle_settings_used(folder)
        values = preview.proposed.values()
        self.assertEqual((record["schema_version"], record["settings_from"]), (3, "plan"))
        self.assertEqual(record["procedure"], preview.proposed.procedure)
        self.assertEqual(record["settings"], values["settings"])
        self.assertEqual(record["edits"], values["edits"])
        self.assertEqual(record["levels"], values["levels"])
        schedule = record["initial_schedule"]
        state = preview.schedule.state
        self.assertEqual(schedule["seed"], state.seed)
        self.assertEqual(schedule["probe_draws"], list(state.probe_start_trials))
        self.assertEqual(schedule["probe_enabled"], state.probe_enabled)
        self.assertEqual([r["correct_arm"] for r in schedule["trials"]],
                         [r.correct_arm for r in state.rows])
        for name, data in preview.proposed.inputs:
            self.assertEqual(Path(folder, "config", name).read_bytes(), data)
        reward = values["config"]["reward"]
        self.assertEqual([c for c in self.commands if c.startswith("R")],
                         [f"R{reward['port']}1,{reward['pulse_ms']}"])
        report = bundle_audit.audit_bundle(load_inputs(folder))
        self.assertEqual([i for i in report.issues if i.severity == "error"], [])
        row, _ = session_registry.bundle_row(folder)
        self.assertEqual(row["reward_type"], values["liquid"])
        self.assertEqual(row["correct"], 1)

    def _switch(self, *, refresh_first, override=False):
        self._cohort()
        p3 = self.phase3
        p3._refresh_preview()
        if override:
            p3._procedure_var.set("c2_tone")
        self._use_tab()
        p3._cap_trials_var.set("93")
        p3._reward_ul_var.set("50")
        self._select("601")
        if refresh_first:
            p3._refresh_preview()
        preview = p3._preview.current
        self.assertEqual(p3._procedure_var.get(), "")
        self.assertEqual(preview.usual.procedure, "c2_noise")
        self.assertIs(p3.ribbon_state(), preview.schedule.state)
        self.assertEqual(preview.proposed.values()["edits"], {})
        self._prepare()
        self.assertEqual(p3._preview.current, preview)
        folder = self._start_at(int(refresh_first))
        self.assertEqual(self.session._manifest.animal, "601")
        self._run_correct_trial()
        [cue] = [c for c in self.commands if c.startswith("CUE_ON,CHOICE,")]
        rate = 40 if p3._seq.choice_cue(0) == "HIGH" else 4
        self.assertEqual(cue, f"CUE_ON,CHOICE,{rate},46,AM")
        self._echo("10000,REWARD,2,MANUAL,365")
        self._stop()
        self._check_plan(folder, preview)
        used = self._used_nested(folder)
        self.assertEqual(used["session_cap"]["max_trials"],
                         preview.proposed.values()["config"]["session_cap"]["max_trials"])
        return (used["cue"]["stimulus"], used["sequence"]["high_tone_is_left"],
                used["session_cap"]["max_trials"], used["session_cap"]["max_minutes"])

    def test_switch_after_refresh(self):
        self.assertEqual(self._switch(refresh_first=True), ("am_noise", False, 120, 60))

    def test_switch_before_refresh(self):
        self.assertEqual(self._switch(refresh_first=False), ("am_noise", False, 120, 60))

    def test_explicit_procedure_handoff_in_both_refresh_orders(self):
        for refresh in (False, True):
            with self.subTest(refresh=refresh):
                self.commands.clear()
                self.assertEqual(self._switch(refresh_first=refresh, override=True),
                                 ("am_noise", False, 120, 60))

    def _alias_handoff(self, *, refresh_first, after_stop=False, invalid_between=False):
        def assign_alias(owner):
            self._roster_file([dict(id=a, aliases=["pilot"] if a == owner else [],
                                    high_tone_is_left=a == "600", task_preset="c2_noise")
                               for a in ("600", "601")])

        self._cohort()
        p = self.phase3
        assign_alias("600")
        self._select("pilot")
        p._procedure_var.set("c2_tone")
        self.assertEqual(p._preview.current.usual.selection.animal, "600")
        if after_stop:
            self._prepare()
            self._start_at(0)
            self._stop()
            self.assertEqual(p._procedure_var.get(), "c2_tone")
        if invalid_between:
            assign_alias(None)
            p._refresh_preview()
            self.assertIsNone(p._preview.current)
            self.assertEqual(p._procedure_var.get(), "")
        assign_alias("601")
        if refresh_first:
            p._refresh_preview()
            self.assertEqual(p._preview.current.usual.procedure, "c2_noise")
        self.commands.clear()
        self._prepare()
        self.assertIsNotNone(p._preview.current, self._error_text())
        self.assertEqual(p._procedure_var.get(), "")
        preview = p._preview.current
        self.assertEqual(preview.usual.selection.animal, "601")
        self.assertEqual(preview.proposed.procedure, "c2_noise")
        self.assertEqual(p._current_session_cap().max_trials, 120)
        folder = self._start_at(1)
        self._run_correct_trial()
        rate = 40 if p._seq.choice_cue(0) == "HIGH" else 4
        self.assertIn(f"CUE_ON,CHOICE,{rate},46,AM", self.commands)
        self._echo("10000,REWARD,2,MANUAL,365")
        self._stop()
        self._check_plan(folder, preview)
        p._procedure_var.set("c2_tone")
        self.assertEqual(p._preview.current.usual.procedure, "c2_tone")
        self.assertEqual(p._preview.current.usual.selection.animal, "601")

    def test_alias_reassigned_before_refresh(self):
        self._alias_handoff(refresh_first=False)

    def test_alias_reassigned_after_stop_and_refreshed(self):
        self._alias_handoff(refresh_first=True, after_stop=True)

    def test_alias_temporarily_invalid_then_reassigned(self):
        self._alias_handoff(refresh_first=False, invalid_between=True)

    def test_alias_loss_discards_even_an_unfinished_edit_before_start(self):
        self._cohort()
        p = self.phase3
        # After the alias moves, the blank box is Standard cued (ADR-0332).
        operator_uses_own_plan(p)

        def assign(owner):
            self._roster_file([dict(id=a, aliases=["pilot"] if a == owner else [],
                                    high_tone_is_left=a == "600", task_preset="c2_noise")
                               for a in ("600", "601")])

        for second, (limit, owner) in enumerate(
                (("", "600"), ("", "601"), ("93", "600"), ("93", "601"))):
            with self.subTest(limit=limit, owner=owner):
                assign("600")
                self._select("pilot")
                p._refresh_preview()
                p._procedure_var.set("c2_tone")
                self._use_tab()
                p._reward_ul_var.set("50")
                p._refresh_preview()
                p._cap_trials_var.set(limit)
                assign(None)
                p._refresh_preview()
                self.assertIsNone(p._preview.current)
                self.assertEqual(p._procedure_var.get(), "")
                assign(owner)
                p._refresh_preview()
                preview = p._preview.current
                self.assertEqual(preview.proposed.selection.animal, owner)
                self.assertEqual(preview.proposed.procedure, "phase3.json")
                self.assertEqual(preview.proposed.values()["edits"], {})
                self.commands.clear()
                self._prepare()
                folder = self._start_at(second)
                self.assertEqual(self.session._manifest.animal, owner)
                self._run_correct_trial()
                self._echo("10000,REWARD,2,MANUAL,365")
                self._stop()
                self._check_plan(folder, preview)

    def test_bench_confirmation_changes_mapping_show_preview_before_retry(self):
        self._cohort()
        p = self.phase3
        self._prepare()
        seed = p._preview.current.schedule.state.seed
        # Bench is a sibling of the recording root. Keep both inside this test.
        self.session._recordings_root = os.path.join(self.recordings, "experiments")
        self.session._bench_var.set(True)

        def change_mapping(*_):
            self._roster_file([dict(id="600", high_tone_is_left=False, task_preset="c2_tone")])
            return True

        self.session._confirm = change_mapping
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertFalse(list(Path(self.recordings).iterdir()))
        updated = p._preview.current
        self.assertFalse(updated.proposed.values()["config"]["sequence"]["high_tone_is_left"])
        self.assertEqual(updated.schedule.state.seed, seed)
        self.assertIs(p.ribbon_state(), updated.schedule.state)
        self.session._confirm = lambda *_: True
        self._prepare()
        folder = self._start_at(0)
        self.assertFalse(self._used_nested(folder)["sequence"]["high_tone_is_left"])
        self.assertEqual(self._bundle_settings_used(folder)["initial_schedule"]["seed"], seed)

    def test_invalid_assignment_at_weight_prompt_cannot_recover_old_draft(self):
        self._cohort()
        p = self.phase3
        p._procedure_var.set("c2_noise")
        self._use_tab()
        p._reward_ul_var.set("50")
        self._prepare()
        wiring.SessionPhase3WiringTest._no_daily_rows(self)

        def remove_animal(_):
            self._roster_file([])
            return 312.0

        self.session._ask_weight = remove_animal
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(p._preview.current)
        self.assertEqual(p._procedure_var.get(), "")
        self.assertFalse(list(Path(self.recordings).iterdir()))
        self._roster_file([dict(id="600", high_tone_is_left=True, task_preset="c2_tone")])
        p._refresh_preview()
        self.assertEqual(p._preview.current.proposed.values()["edits"], {})
        self.assertEqual(p._preview.current.proposed.procedure, "c2_tone")

    def test_stale_weight_question_cannot_ask_to_skip_for_a_different_animal(self):
        self._cohort()
        self._prepare()
        wiring.SessionPhase3WiringTest._no_daily_rows(self)
        self.session._ask_weight = None
        with mock.patch("tkinter.simpledialog.askfloat", side_effect=lambda *a, **kw: self._select("601")), \
                mock.patch("tkinter.messagebox.askyesno") as confirm, \
                mock.patch("tkinter.messagebox.showwarning") as warning:
            self.session._start_session()
        confirm.assert_not_called()
        warning.assert_called_once()
        self.assertFalse(self.session.is_active())
        self.assertFalse(list(Path(self.recordings).iterdir()))
        self.assertEqual(self.phase3._preview.current.proposed.selection.animal, "601")

    def test_changed_no_preset_calibration_at_skip_confirmation_is_refused(self):
        self._prepare()
        p = self.phase3
        previous = p._preview.current
        wiring.SessionPhase3WiringTest._no_daily_rows(self)
        self.session._ask_weight = None
        path = self.host / "reward_calibration.csv"

        def confirm(*args, **kwargs):
            path.write_bytes(path.read_bytes() + b"\n")
            return True

        with mock.patch("tkinter.simpledialog.askfloat", return_value=None), \
                mock.patch("tkinter.messagebox.askyesno", side_effect=confirm) as question:
            self.session._start_session()
        question.assert_called_once()
        self.assertFalse(self.session.is_active())
        self.assertFalse(list(Path(self.recordings).iterdir()))
        revised = p._preview.current
        self.assertNotEqual(revised.proposed.inputs, previous.proposed.inputs)
        self.assertEqual(revised.schedule, previous.schedule)
        self.assertEqual(revised.proposed.values()["config"]["reward"]["pulse_ms"], 365)

    def test_probe_toggle_cannot_override_the_preview_before_start(self):
        p = self.phase3
        p._fw_proto = 13
        cfg = presets._procedure(self._golden())
        cfg["sequence"]["seed"] = 12345
        self._use_config(cfg)
        p._procedure_var.set("pilot_auditory_am")
        bar = TrialControlBar(self.root, callbacks={"probe": p.toggle_probe_armed},
                              state_getter=p.published_state,
                              probe_override_allowed=p.probe_override_allowed)
        self.addCleanup(bar.close)
        button = bar._buttons["probe"]
        wiring.SessionPhase3WiringTest._no_daily_rows(self)

        def try_override(_animal):
            bar._refresh()
            self.assertTrue(button.instate(["disabled"]))
            button.invoke()
            p.toggle_probe_armed()  # a stale button cannot queue it either
            self._settle()
            return 320.0

        for attempt in (False, True):
            self.commands.clear()
            self._prepare()
            self.assertEqual(p._preview.current.schedule.state.probe_start_trials, (53,))
            if attempt:
                bar._refresh()
                self.assertTrue(button.instate(["disabled"]))
                button.invoke()
                self._settle()
            self.session._ask_weight = mock.Mock(side_effect=try_override if attempt else None,
                                                 return_value=320.0)
            folder = self._start_at(int(attempt))
            self.session._ask_weight.assert_called_once()
            for _ in range(52):
                self._run_correct_trial()
            self.assertEqual(self.commands.count("R21,365"), 52)
            self.commands.clear()
            self._run_correct_trial()
            self.assertFalse([c for c in self.commands if c.startswith("R")])
            self.assertEqual(p.published_state().probe_state, "ACTIVE")
            bar._refresh()
            self.assertTrue(button.instate(["!disabled"]))
            button.invoke()
            self._settle()
            self.assertFalse(p.published_state().probe_armed)
            self._stop()
            saved = self._bundle_settings_used(folder)["initial_schedule"]
            self.assertTrue(saved["probe_enabled"])
            self.assertEqual(saved["probe_draws"], [53])
            tags = [n["tag"] for n in self._summary_of(folder)["notes"]]
            self.assertEqual(tags.count("auto:probe_disabled"), 1)

    def test_explicit_pilot_stop_change_animal_and_choose_again(self):
        p = self.phase3
        p._fw_proto = 13
        self._use_config(presets._procedure(self._golden()))
        self._roster_file([dict(id=animal, high_tone_is_left=animal == "600",
                                task_preset="pilot_auditory_am") for animal in ("600", "601")])
        p._procedure_var.set("pilot_auditory_tones")
        for second, procedure in enumerate(("pilot_auditory_tones", "pilot_auditory_am",
                                             "pilot_auditory_tones")):
            if second == 1:
                self._select("")
                self._select("601")
                self.assertEqual(p._procedure_var.get(), "")
            if second == 2:
                p._procedure_var.set(procedure)  # deliberate override for 601
            self.commands.clear()
            preview = p._preview.current
            self.assertEqual(preview.usual.procedure, procedure)
            self.assertIs(p.ribbon_state(), preview.schedule.state)
            self._prepare()
            folder = self._start_at(second)
            self._run_correct_trial()
            [cue] = [c for c in self.commands if c.startswith("CUE_ON,CHOICE,")]
            high = p._seq.choice_cue(0) == "HIGH"
            expected = ("32,46,AM" if high else "2,46,AM") if second == 1 else (
                "8000,33" if high else "4000,10")
            self.assertEqual(cue, f"CUE_ON,CHOICE,{expected}")
            self._echo("10000,REWARD,2,MANUAL,365")
            self._stop()
            self._check_plan(folder, preview)

    def test_pilot_switch_back_stop_and_same_day_repeat_restore_procedure(self):
        p = self.phase3
        p._fw_proto = 13
        self._use_config(presets._procedure(self._golden()))  # pilot: no return cue
        p._procedure_var.set("pilot_auditory_am")
        self.assertIsNotNone(p._preview.current, p._preset_var.get())
        self._use_tab()
        p._cap_trials_var.set("93")
        p._procedure_var.set("pilot_auditory_tones")
        p._procedure_var.set("pilot_auditory_am")
        self.assertEqual(p._preview.current.proposed.values()["edits"], {})
        self._use_tab()
        p._reward_ul_var.set("50")
        p._probe_tick_var.set(False)
        p._refresh_preview()
        for second, width in enumerate((275, 365)):
            self.commands.clear()
            preview = p._preview.current
            self.assertEqual(preview.proposed.procedure, "pilot_auditory_am")
            self.assertEqual(preview.proposed.values()["edits"], {} if second else {
                "reward.reward_ul": 50, "sequence.probe_blocks.enabled": False})
            self.assertEqual(preview.schedule.state.probe_enabled, bool(second))
            self.assertEqual(len(preview.schedule.state.probe_start_trials), second)
            self.assertIs(p.ribbon_state(), preview.schedule.state)
            self._prepare()
            self.assertIs(p._preview.current, preview)
            folder = self._start_at(second)
            self._run_correct_trial()
            [cue] = [c for c in self.commands if c.startswith("CUE_ON,CHOICE,")]
            rate = 32 if p._seq.choice_cue(0) == "HIGH" else 2
            self.assertEqual(cue, f"CUE_ON,CHOICE,{rate},46,AM")
            self._echo(f"10000,REWARD,2,MANUAL,{width}")
            self._stop()
            self._check_plan(folder, preview)
            self.assertEqual(self._summary_of(folder)["water_target"]["daily_water_ml"], 8)

    def test_note_for_next_animal_has_no_previous_trial_number(self):
        self._cohort()
        self._prepare()
        first = self._start_at(0)
        self._run_correct_trial()
        self._stop()
        before = contents(first)
        self._select("601")
        self.session._add_note("next animal ready")
        self._prepare()
        second = self._start_at(1)
        self._stop()
        self.assertEqual(contents(first), before)
        self.assertEqual(self._played_rows(second), [])
        [note] = [n for n in self._summary_of(second)["notes"]
                  if n["text"] == "next animal ready"]
        self.assertIsNone(note["trial_index"])

    def _mark_button(self):
        pending = [self.session.frame]
        while pending:
            widget = pending.pop()
            if widget.winfo_class() == "TButton" and widget.cget("text") == "Mark moment":
                return widget
            pending.extend(widget.winfo_children())
        self.fail("no Mark moment button")

    def test_mark_moment_button_stamps_like_the_hotkey(self):
        self._prepare()
        folder = self._start_session()
        button = self._mark_button()
        hotkey = self.session.frame.winfo_toplevel().bind("<Control-Shift-N>")
        self.assertIn("_on_quick_stamp", str(button.cget("command")))
        self.assertIn("_on_quick_stamp", hotkey)
        button.invoke()
        mark = r"^Marked \d\d:\d\d:\d\d \u00b7 trial 1$"
        self.assertEqual([e.text for e in self.session._notelog.entries()], [""])
        self.assertRegex(self.session._mark_var.get(), mark)
        self.assertEqual(self.session._on_quick_stamp(), "break")
        stamps = self.session._notelog.entries()
        self.assertEqual([e.text for e in stamps], ["", ""])
        self.assertTrue(all(e.iso for e in stamps))
        self.assertRegex(self.session._mark_var.get(), mark)
        self.assertEqual(self.session._notes_btn.cget("text"), "Notes (2)...")
        self._stop()
        self.assertEqual([n["text"] for n in self._summary_of(folder)["notes"]
                          if not n["tag"]], ["", ""])
        self.assertEqual(self.session._mark_var.get(), "")
        self.assertEqual(self.session._notes_btn.cget("text"), "Notes...")

    def test_camera_layout_reads_the_running_session(self):
        """ADR-0330: the header, ribbon marks and trial-limit figure read the
        same session and Phase 3 controller the classic layout drives."""
        self._prepare()
        self.assertIsNone(self.phase3.training_progress())
        self.assertFalse(self.session.header_state()["active"])
        self._start_session()
        hs = self.session.header_state()
        self.assertTrue(hs["active"])
        self.assertIsNotNone(hs["start_ts"])
        self.assertEqual((hs["paused"], hs["faults"]), (False, []))
        cap = self.phase3.resolved_session_cap()
        progress = self.phase3.training_progress()
        self.assertEqual((progress["unit"], progress["count"]), ("trials", 0))
        self.assertEqual(progress["max_count"],
                         cap["max_trials"] if cap["enabled"] else None)
        self._run_correct_trial()
        self._settle()
        self.assertEqual(self.phase3.training_progress()["count"], 1)
        self._mark_button().invoke()
        self.assertEqual(self.session.marked_trial_indices(),
                         [self.phase3.current_trial_index()])
        self._stop()
        hs = self.session.header_state()
        self.assertFalse(hs["active"])
        self.assertIsNotNone(hs["stop_ts"])

    def test_trial_numbers_agree_across_surfaces(self):
        """ADR-0331: Mark moment, the Notes dialog, the trial ribbon and the
        text summary all show the 1-based trial number; the saved notes keep
        the 0-based trial_index."""
        self._prepare()
        folder = self._start_session()
        self._mark_button().invoke()                       # first trial
        self.assertTrue(self.session._mark_var.get().endswith(" \u00b7 trial 1"))
        self._run_correct_trial()
        self._settle()
        self._mark_button().invoke()                       # an ordinary trial
        self.assertTrue(self.session._mark_var.get().endswith(" \u00b7 trial 2"))
        snap = self.phase3.published_state()
        [current] = [c.trial for c in spatial_ribbon.ribbon_columns(snap)
                     if c.is_current]
        self.assertEqual(current, 2)
        self.assertEqual(spatial_ribbon.marked_trials(
            self.session.marked_trial_indices()), {1, 2})
        self.session._open_notes_dialog()
        tree = self.session._notes_tree
        self.assertEqual([tree.item(i, "values")[1] for i in tree.get_children()],
                         ["1", "2"])
        self.session._notes_win.destroy()
        self._stop()
        sid = os.path.basename(folder)
        notes = self._summary_of(folder)["notes"]
        self.assertEqual([n["trial_index"] for n in notes if not n["tag"]], [0, 1])
        text = (Path(folder) / "summary" / f"session_summary_{sid}.txt").read_text(
            encoding="utf-8")
        self.assertRegex(text, r"\d\d:\d\d:\d\d  trial 1  \(no text\)")
        self.assertRegex(text, r"\d\d:\d\d:\d\d  trial 2  \(no text\)")
        self.assertNotIn("trial 0", text)
        self.session._on_quick_stamp()                     # no trial context
        self.assertRegex(self.session._mark_var.get(), r"^Marked \d\d:\d\d:\d\d$")
        self.assertIsNone(self.session._notelog.entries()[-1].trial_index)

    def test_bar_arrangement_keeps_the_same_start_button(self):
        """ADR-0330: the camera layout re-grids the same panel; Start/Stop
        stays one button with the same command, at the bar's right end."""
        bar = session_controller.SessionControlView(
            self.root, camera=self.camera, phase3=self.phase3,
            send=lambda _cmd: None, recordings_root=self.recordings,
            animal_id=lambda: "600", ask_weight=lambda _animal: None,
            confirm=lambda _title, _message: True, bar=True)
        self.addCleanup(bar.close)
        self.assertIsNone(self.session.action_slot)
        self.assertIsNotNone(bar.action_slot)
        info = bar._start_btn.grid_info()
        self.assertEqual((int(info["row"]), int(info["column"])), (0, 3))
        self.assertIn("_on_toggle", str(bar._start_btn.cget("command")))
        self.assertEqual(int(bar.action_slot.grid_info()["column"]), 2)

    def test_replay_movement_after_stop(self):
        self._prepare()
        folder = self._start_session()
        self._stop()
        before = contents(folder)
        self.assertEqual(session_registry.bundle_row(folder)[0]["correct"], 0)
        self.commands.clear()
        self._run_correct_trial()
        self._settle()
        self.assertEqual(self.commands, [])
        self.assertEqual(contents(folder), before)
        self.assertEqual(session_registry.bundle_row(folder)[0]["correct"], 0)

    def test_delayed_departure_cannot_start_next_animals_trial(self):
        self._cohort()
        self._prepare()
        first = self._start_at(0)
        p3 = self.phase3
        with delayed_departure(p3) as old:
            self._stop()
            before = contents(first)
            self._select("601")
            self._prepare()
            second = self._start_at(1)
            self.commands.clear()

        # Neither the suspended callback nor a normally late copy can
        # supply the missing departure for a fresh choice.
        zone = (LEFT_CHOICE, RIGHT_CHOICE)[p3._seq.correct_arm(p3._task.index)]
        choice = RatState(zone=zone, entered=zone, valid=True, confidence=1.0)
        send_frames(p3, old, tracked(choice))
        self.assertFalse(any(c.startswith(("R", "CUE_ON")) for c in self.commands))
        self.assertEqual(p3._correct + p3._incorrect, 0)

        well = RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0)
        send_frames(p3, tracked(well), tracked(old.state), tracked(choice))
        self.assertEqual(sum(c.startswith("CUE_ON,CHOICE,") for c in self.commands), 1)
        self.assertEqual(sum(c.startswith("R") for c in self.commands), 1)
        self._stop()
        self.assertEqual(session_registry.bundle_row(second)[0]["correct"], 1)
        self.assertEqual(self._summary_of(second)["estimated_water"]["pulses"], 1)
        self.assertEqual(contents(first), before)

    def test_continuous_tracking_cannot_lend_the_previous_hub_to_a_new_rat(self):
        from tests.test_well_reward import P_HUB, P_LCHOICE, P_RCHOICE, P_STEM
        self._cohort()
        self._prepare()
        first = self._start_at(0)
        p = self.phase3
        walk(p, P_HUB)
        self._stop()
        before = contents(first)
        walk(p, *([None] * 100))
        self._select("601")
        self._prepare()
        second = self._start_at(1)
        self.commands.clear()
        choice = (P_LCHOICE, P_RCHOICE)[p._seq.correct_arm(0)]
        # A point in a gap must not count as a fresh sighting of the held HUB.
        walk(p, (300, 650), P_STEM, (500, 550), choice)
        self.assertFalse(any(c.startswith(("R", "CUE_ON")) for c in self.commands))
        self.assertEqual(p._correct + p._incorrect, 0)
        walk(p, P_HUB, P_STEM, (500, 550), choice)
        self.assertEqual(sum(c.startswith("CUE_ON,CHOICE") for c in self.commands), 1)
        self.assertEqual(self.commands.count("R21,365"), 1)
        self._stop()
        self.assertEqual(session_registry.bundle_row(second)[0]["correct"], 1)
        self.assertEqual(contents(first), before)

    def test_tracking_checkbox_revokes_a_waiting_cue_between_polls(self):
        p = self.phase3
        self._prepare()
        switch = tracking_switch(p)
        switch(False)
        self._start_at(0)

        def status():
            with mock.patch.object(p.frame, "after"):
                p._schedule_poll()
            return p._status_var.get()

        self.assertIn("tracking is not running", status())
        switch(True)
        self.assertIn("waiting for tracking frame", status())
        self._hub()
        self.assertIn("ARMED", status())
        stem = RatState(zone=CENTRAL_STEM, entered=CENTRAL_STEM, exited=HUB,
                        direction=UP_STEM, valid=True, confidence=1.0)
        with pending_send(self, p, tracked(stem)) as sock:
            switch(False)
            self.assertIsNone(self.session.command_permission())
            switch(True)
        sock.sendall.assert_not_called()
        self.assertIn("waiting for tracking frame", status())
        self._run_correct_trial()
        self.assertEqual(self.commands.count("R21,365"), 1)
        switch(False)
        self.assertIn("tracking is not running", status())
        self.assertFalse(p.published_state().armed)
        self._stop()

    def _start_sounding_cue(self):
        self._prepare()
        folder = self._start_session()
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                            entered=CENTRAL_STEM, exited=HUB, valid=True,
                            confidence=1.0))
        self.assertIsNotNone(self.phase3._active_cue)
        self.commands.clear()
        return folder

    def test_failed_silence_retries_without_writing_the_closed_result(self):
        folder = self._start_sounding_cue()
        with mock.patch.object(self.phase3, "_send", return_value=False), \
                mock.patch("sys.stderr"):
            self._stop()
        self.assertIn("CUE_OFF not sent", self.session._status_var.get())
        before = contents(folder)
        self.phase3._schedule_poll()
        self.assertEqual(self.commands, ["CUE_OFF"])
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertEqual(contents(folder), before)

    def test_quit_retries_failed_silence_before_disconnect(self):
        self._start_sounding_cue()

        def fail_first_off(cmd):
            self.commands.append(cmd)
            return cmd != "CUE_OFF" or self.commands.count(cmd) > 1

        with mock.patch.object(self.phase3, "_send", fail_first_off), \
                mock.patch("sys.stderr"):
            shutdown_rig([self.phase3], lambda: self.commands.append("disconnect"),
                         stop_active_session=self.session.stop_active_session)
        self.assertEqual(self.commands[-1], "disconnect")
        self.assertEqual(self.commands.count("CUE_OFF"), 2)
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertIsNone(self.phase3._active_cue)

    def test_quit_waits_for_reconnection_to_silence_the_cue(self):
        self._failed_silence_at_close(quit_rig=True)

    def test_window_close_waits_for_reconnection_to_silence_the_cue(self):
        self._failed_silence_at_close(quit_rig=False)

    def test_idle_quit_cannot_create_a_task_or_a_reward(self):
        self._prepare()
        self._run_full_trial("left")
        self.assertTrue(self.session.stop_active_session())
        self.assertTrue(self.phase3.prepare_shutdown())
        self.assertEqual(self.commands, [])

    def test_window_cancels_reward_waiting_for_socket_during_recording(self):
        self._close_queued_send(reward=True, quit_rig=False)

    def test_quit_cancels_cue_waiting_for_socket_during_recording(self):
        self._close_queued_send(reward=False, quit_rig=True)

    def _task_tab(self, key=""):
        """The Task tab around this Phase 3, with procedure ``key`` chosen
        there ("" = Standard cued); the roster takes no part (ADR-0332)."""
        operator_uses_own_plan(self.phase3)
        tab = TaskControlView(self.root, phase3_cls=lambda parent, **kw: self.phase3)
        self.assertTrue(tab.choose(MODE_PHASE3, key))
        self.assertTrue(self.phase3.procedure_chosen())
        return tab

    def _close_queued_send(self, *, reward, quit_rig):
        tab = self._task_tab()
        self._prepare()
        self._start_session()
        p3 = self.phase3
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        stem = RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                        exited=HUB, valid=True, confidence=1.0)
        if reward:
            self._feed(stem)
            side = LEFT_CHOICE if p3._seq.correct_arm(p3._task.index) == 0 else RIGHT_CHOICE
            frame = RatState(zone=side, entered=side, valid=True, confidence=1.0)
        else:
            frame = stem
        client = RigClient(self.root)
        client._sock = sock = mock.Mock()
        waiting = threading.Event()
        lock = threading.Lock()

        def acquire(timeout):
            if lock.locked():
                waiting.set()
            return lock.acquire(timeout=timeout)

        client._sock_lock = mock.MagicMock(acquire=acquire, release=lock.release)
        refs = {"task": tab, "session": self.session}

        def send(cmd):
            if cmd.startswith(("R", "CUE_ON")):
                lock.acquire()
            if cmd == "CUE_OFF" and p3._withdrawn and lock.locked():
                lock.release()  # worker can only write after withdrawal
            return send_task_command(client, refs, cmd)

        with mock.patch.object(p3, "_send", send), mock.patch.object(p3._dispatcher, "_send", send):
            p3._on_fast_state(wiring._Bundle(frame))
            self.assertTrue(waiting.wait(2))
            self.assertTrue(shutdown_rig(
                [tab], client.stop, stop_active_session=self.session.stop_active_session,
                kill_others=mock.Mock() if quit_rig else None))
        sent = [call.args[0] for call in sock.sendall.call_args_list]
        self.assertIn(b"CUE_OFF\n", sent)
        self.assertFalse(any(cmd.startswith((b"R", b"CUE_ON")) for cmd in sent), sent)
        self.assertEqual(p3._reward_pulses, 0)
        sock.close.assert_called_once()

    def test_switch_out_of_preview_does_not_need_a_worker_frame(self):
        self._prepare()
        self._hub()
        self.assertTrue(self.phase3.release_for_switch())
        self.assertIsNone(self.phase3.command_permission())
        self.assertEqual(self.commands, [])

    def test_reverse_switch_uses_new_animal_before_refresh(self):
        self._rapid_return_to_phase3(refresh=False)

    def test_reverse_switch_uses_new_animal_after_refresh(self):
        self._rapid_return_to_phase3(refresh=True)

    def _rapid_return_to_phase3(self, *, refresh):
        self._cohort()
        p3 = self.phase3
        tab = self._task_tab("c2_tone")
        self._prepare()
        self._run_full_trial("left")
        self.assertFalse(self.commands)
        for mode, key in ((MODE_FREE, ""), (MODE_PHASE3, "c2_tone")):
            self.assertTrue(tab.choose(mode, key))
            self.assertEqual(tab.choice(), (mode, key))
        self._select("601")
        tab.clear_procedure()  # as a change of animal does on the rig
        self.assertTrue(tab.choose(MODE_PHASE3, "c2_noise"))
        self.commands.clear()
        self._prepare()
        self._start_at(0)
        if refresh:
            p3._publish_snapshot()
        # Unlike _feed, the camera can deliver both frames before the Tk poll.
        for state in (RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0),
                      RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                               exited=HUB, valid=True, confidence=1.0)):
            p3._on_fast_state(wiring._Bundle(state))
        self._settle()
        [cue] = [cmd for cmd in self.commands if cmd.startswith("CUE_ON,CHOICE,")]
        self.assertTrue(cue.endswith(",AM"), cue)
        self.assertEqual(p3.published_state().animal, "601")

    def test_firmware_discovery_does_not_require_an_active_session(self):
        self._prepare()
        self._start_at(0)
        self._stop()
        self.commands.clear()
        self.phase3._enqueue_act(("cmd", "version"))
        self.phase3.skip_current_trial()
        self._settle()
        self.assertEqual(self.commands, ["VERSION"])

    def _failed_silence_at_close(self, *, quit_rig):
        tab = self._task_tab()
        folder = self._start_sounding_cue()
        client = RigClient(self.root)
        client.on_status(self.commands.append)
        self.addCleanup(client.stop)
        client._sock = failed = mock.Mock()
        failed.sendall.side_effect = OSError("lost connection")
        kill = mock.Mock()

        def close():
            return shutdown_rig(
                [tab, self.session], client.stop,
                stop_active_session=self.session.stop_active_session,
                kill_others=kill if quit_rig else None)

        with mock.patch.object(self.phase3, "_send", client.send), mock.patch("sys.stderr"):
            self.assertFalse(close())
            failed.sendall.assert_called_once_with(b"CUE_OFF\n")
            self.assertIsNone(client._sock)
            self.assertFalse(self.session.is_active())
            before = contents(folder)
            self.assertFalse(close())  # still disconnected
            kill.assert_not_called()
            self.assertFalse(client._stop.is_set())
            self.assertFalse(self.phase3._closed)
            self.assertFalse(self.session.is_active())
            self.assertIsNotNone(self.phase3._cue_off_pending)
            client._sock = recovered = mock.Mock()
            if quit_rig:
                self.phase3._schedule_poll()
            self.assertTrue(close())
        recovered.sendall.assert_called_once_with(b"CUE_OFF\n")
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertIsNone(self.phase3._active_cue)
        self.assertTrue(client._stop.is_set())
        self.assertEqual(kill.call_count, int(quit_rig))
        self.assertIn("cued_task", self._summary_of(folder))
        self.assertEqual(contents(folder), before)

    def test_immediate_start_retries_silence_without_tracking(self):
        folder = self._start_sounding_cue()
        with mock.patch.object(self.phase3, "_send", return_value=False), \
                mock.patch("sys.stderr"):
            self._stop()
        before = contents(folder)
        self.camera.tracking = False
        self._start_at(17)
        self.assertEqual(self.commands, ["CUE_OFF"])
        self.assertTrue(self.session.is_active())
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertEqual(contents(folder), before)

    def test_persistent_silence_failure_refuses_start_and_keeps_retrying(self):
        folder = self._start_sounding_cue()
        with mock.patch.object(self.phase3, "_send", return_value=False), \
                mock.patch("sys.stderr"):
            self._stop()
            before = contents(folder)
            self._start_session()
            self.assertFalse(self.session.is_active())
        self.phase3._schedule_poll()
        self.assertEqual(self.commands, ["CUE_OFF"])
        self.assertIsNone(self.phase3._cue_off_pending)
        self.assertEqual(contents(folder), before)

    def test_stop_before_camera_wait_and_without_a_new_frame(self):
        folder = self._start_sounding_cue()
        observed = []
        close = self.camera.stop_recording

        def slow_close():
            observed.append((self.session.command_permission(), list(self.commands)))
            self._run_correct_trial()
            close()

        with mock.patch.object(self.camera, "stop_recording", slow_close):
            self.session._stop_session()
        self.assertIsNone(observed[0][0])
        self.assertIn("CUE_OFF", observed[0][1])
        self.assertEqual(self.commands, observed[0][1])
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 0)

    def test_real_worker_timeout_silences_before_drains_and_keeps_first_stamp(self):
        folder = self._start_sounding_cue()
        started, release = threading.Event(), threading.Event()
        times = []
        at_drain = []

        def hold_ack(ms, *rest):
            started.set()
            release.wait(12)

        def send(cmd):
            if cmd == "CUE_OFF":
                times.append(time.time())
            return True

        self.session._drain_serial = lambda cutoff: at_drain.append(time.time())
        with mock.patch.object(self.phase3, "_process_cue_ack", hold_ack), \
                mock.patch.object(self.phase3, "_send", send):
            self.phase3.apply(protocol.classify("10000,CUE,ON,CHOICE,4000"))
            try:
                self.assertTrue(started.wait(3))
                self.session._stop_session()  # real marker timeout, no mocked wait
                self.assertTrue(self.session.is_stopping())
                self.assertFalse(list(Path(folder, "summary").glob("*.json")))
            finally:
                release.set()
            self.session._stop_session()
        self.assertFalse(self.session.is_active())
        self.assertLessEqual(times[0], at_drain[0])
        self.assertEqual(len(times), 1)
        stamp = self.phase3._log._rows[0].choice_cue_off_iso
        self.assertAlmostEqual(datetime.fromisoformat(stamp).timestamp(), times[0],
                               delta=0.05)
        trial_file = Path(folder, self.session._manifest.streams["phase3_task"])
        self.assertIn(stamp, trial_file.read_text(encoding="utf-8"))

    def test_delayed_lick_uses_same_receipt_time_in_serial_and_trial_files(self):
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        client = RigClient(mock.Mock())  # leave the Tk callback queued

        def deliver(wall, mono, line):
            info = replace(protocol.classify(line), recv_wall=wall, recv_mono=mono)
            self.session.apply(info)
            self.phase3.apply(info)

        client.on_line_stamped(deliver)
        line = f"11000,L,{self.phase3._center_lick},1"
        client._dispatch_chunk((line + "\n").encode())
        self.session._drain_serial = client.drain_through
        with mock.patch("tmaze.ui.phase3_controller._now_iso",
                        return_value="2099-01-01T00:00:00.000+00:00"):
            self.session._stop_session()
        serial = next(Path(folder, "serial").glob("*")).read_text().splitlines()
        [stamp] = [s.split(",", 1)[0] for s in serial if s.endswith("," + line)]
        self.assertLessEqual(datetime.fromisoformat(stamp).timestamp(),
                             self.session._manifest.t_end["wall"])
        self.assertEqual(self.phase3._log._rows[0].lick_time_iso, stamp)
        self.assertIn(stamp, self._played_rows(folder)[0])

    def _lick_received_at(self, wall):
        """Deliver a center-well lick line that REACHED the host at ``wall``."""
        line = f"11000,L,{self.phase3._center_lick},1"
        info = replace(protocol.classify(line), recv_wall=wall, recv_mono=wall)
        self.phase3.apply(info)
        self.session.apply(info)
        self._settle()

    def _reward_wall(self):
        return datetime.fromisoformat(
            self.phase3._log._rows[0].reward_cmd_iso).timestamp()

    def test_lick_received_before_the_reward_is_not_its_collection(self):
        """DC02-LICK-ORDER: a lick that reached the host BEFORE the reward command
        but was handed to the task after it (delayed serial callbacks) is not the
        collection lick, and pays no top-up. A genuine later lick still counts."""
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self.commands.clear()
        reward = self._reward_wall()
        self._lick_received_at(reward - 2.5)          # the 500 ms lick, delivered late
        row = self.phase3._log._rows[0]
        self.assertIsNone(row.lick_time_iso)
        self.assertFalse(any(c.startswith("R") for c in self.commands))
        self._lick_received_at(reward + 2.0)          # the genuine 5000 ms lick
        self.assertEqual(datetime.fromisoformat(row.lick_time_iso).timestamp(),
                         reward + 2.0)
        self._stop()
        self.assertEqual(self.phase3._log._rows[0].lick_time_iso, row.lick_time_iso)
        self.assertEqual(self._played_rows(folder)[0].count(row.lick_time_iso), 1)

    def test_early_lick_without_a_later_one_leaves_collection_blank(self):
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self.commands.clear()
        self._lick_received_at(self._reward_wall() - 2.5)
        self._stop()
        self.assertIsNone(self.phase3._log._rows[0].lick_time_iso)
        self.assertFalse(any(c.startswith("R") for c in self.commands))
        self.assertEqual(self._summary_of(folder)["estimated_water"]["pulses"], 1)

    # ---- DC08b: interrupted attempts (docs/decisions/0303) ----
    def _depart(self):
        """Hub, then up the stem: the trial starts and its choice cue sounds."""
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                            exited=HUB, valid=True, confidence=1.0))

    def _pause(self):
        self.phase3.set_paused(True)
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))

    def _live(self, index=0):
        return self.phase3._log._rows[index]

    def _trial_csv_text(self, folder):
        sid = os.path.basename(folder)
        return Path(folder, "task", f"phase3_{sid}.csv").read_text(encoding="utf-8")

    def test_pause_before_the_choice_labels_it_and_a_fresh_departure_reruns_it(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        row = self._live()
        self.assertEqual((row.ended_by, row.interrupt_stage, row.interrupt_cause),
                         ("interrupted", "before_choice", "operator"))
        self.assertIsNone(row.outcome)                 # not an incorrect choice
        self.assertEqual(self.phase3._task.index, 0)
        self.phase3.set_paused(False)
        self._run_correct_trial()                      # hub -> stem: a NEW attempt
        log = self.phase3._log
        self.assertEqual(len(log._archive), 1)
        index, attempt, edit, old = log._archive[0]
        self.assertEqual((index, attempt, edit), (0, 1, ""))
        self.assertEqual((old.ended_by, old.interrupt_stage), ("interrupted", "before_choice"))
        self.assertIsNone(old.outcome)
        live = self._live()
        self.assertEqual((log._attempt[0], log._edit[0]), (2, "pause"))
        self.assertEqual(live.outcome, "CORRECT")
        self.assertIsNone(live.ended_by)
        self.assertEqual(self.phase3._task.index, 1)

    def test_pause_after_the_choice_keeps_the_score_and_moves_on(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial(return_home=False)
        self._pause()
        row = self._live()
        self.assertEqual((row.outcome, row.ended_by, row.interrupt_stage),
                         ("CORRECT", "interrupted", "return"))
        self.assertIsNone(row.trial_end_iso)           # no return was observed
        self.assertEqual(self.phase3._task.index, 1)   # moved on, no return lap
        self.assertEqual(self.phase3._correct, 1)
        self.phase3.set_paused(False)
        self._run_correct_trial()
        self.assertEqual(self._live(1).outcome, "CORRECT")
        self.assertEqual(len(self.phase3._log._archive), 0)

    def test_pause_while_collecting_labels_collection_only(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()                      # reward sent, no lick yet
        self._pause()
        row = self._live()
        self.assertEqual((row.ended_by, row.interrupt_stage), ("interrupted", "collection"))
        self.assertEqual(row.outcome, "CORRECT")
        self.assertIsNotNone(row.trial_end_iso)        # the return was observed
        self.assertIsNone(row.lick_time_iso)

    def test_stop_marks_only_the_attempt_in_progress(self):
        self._use_tab()
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self._lick_received_at(self._reward_wall() + 1.0)   # collected
        self._depart()                                       # trial 2 in progress
        self._stop()
        done, going = self._live(0), self._live(1)
        self.assertIsNone(done.ended_by)
        self.assertEqual((going.ended_by, going.interrupt_stage, going.interrupt_cause),
                         ("interrupted", "before_choice", "stop"))
        self.assertIn("interrupted", self._trial_csv_text(folder))

    def test_stop_between_choice_and_return_labels_the_return(self):
        self._use_tab()
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial(return_home=False)
        self._stop()
        row = self._live()
        self.assertEqual((row.outcome, row.interrupt_stage, row.interrupt_cause),
                         ("CORRECT", "return", "stop"))
        self.assertIsNone(row.trial_end_iso)           # Stop time is not a return
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_stop_while_paused_keeps_the_pause_as_the_cause(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self._stop()
        self.assertEqual(self._live().interrupt_cause, "operator")

    def test_stop_with_nothing_open_labels_nothing(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        self._lick_received_at(self._reward_wall() + 1.0)
        self._stop()
        self.assertTrue(all(r.ended_by is None for r in self.phase3._log._rows))

    def _expire_clock(self):
        self.phase3._clock._start -= 3000.0

    def test_stop_in_flight_after_the_time_limit_names_the_limit(self):
        """DC07B-LIMIT-REASON: the clock said time, the cap record must too."""
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial(return_home=False)     # a trial in flight
        self._expire_clock()
        self._stop()
        summary = self._summary_of(folder)
        self.assertEqual(summary["training_clock"]["ended_by"], "time")
        self.assertEqual(summary["session_cap"]["reached"]["reason"], "time")
        row = self._live()
        self.assertEqual((row.outcome, row.interrupt_stage, row.interrupt_cause),
                         ("CORRECT", "return", "stop"))

    def test_stop_in_flight_before_the_limit_records_no_limit(self):
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial(return_home=False)
        self._stop()
        summary = self._summary_of(folder)
        self.assertIsNone(summary["session_cap"]["reached"])
        self.assertNotEqual(summary["training_clock"].get("ended_by"), "time")

    def test_no_rerun_after_the_limit_expires_during_a_pause(self):
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self._expire_clock()
        self.phase3.set_paused(False)
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self.assertEqual(self.phase3.cap_reached()["reason"], "time")
        self._depart()
        self.assertEqual(len(self.phase3._log._archive), 0)
        self.assertEqual(self._live().interrupt_stage, "before_choice")

    def test_limit_expiring_between_the_hub_and_the_stem_does_not_rerun(self):
        """DC-B-1215-01 P0-1: the hub frame after Resume was fine, the limit ran
        out before the rat left it. The departure must end training, not retry."""
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self.phase3.set_paused(False)
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))
        self.assertIsNone(self.phase3.cap_reached())
        self._expire_clock()
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                            exited=HUB, valid=True, confidence=1.0))
        self.assertEqual(self.phase3.cap_reached()["reason"], "time")
        self.assertEqual(len(self.phase3._log._archive), 0)
        self.assertEqual(self._live().interrupt_stage, "before_choice")

    def test_pause_silences_the_cue_without_another_frame(self):
        """P0-2: Pause with no further tracking frame still turns the cue off."""
        self._prepare()
        self._start_session()
        self._depart()
        self.commands.clear()
        self.phase3.set_paused(True)
        self.phase3._publish_snapshot()
        self.phase3._on_idle(self.phase3._act_snapshot)
        self.assertIn("CUE_OFF", self.commands)
        self.assertIsNotNone(self._live().choice_cue_off_iso)
        self.assertEqual(self._live().ended_by, "interrupted")

    def test_frame_captured_before_resume_is_dropped(self):
        """P0-3: a frame stamped before Resume, delivered after, is not seen."""
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self.phase3.set_paused(False)
        self.phase3._publish_snapshot()
        self.phase3._update_gate(time.monotonic())
        self.phase3._update_gate(time.monotonic())
        resumed = self.phase3._resumed_at
        self.assertIsNotNone(resumed)
        stale = wiring._Bundle(RatState(zone=HUB, substate=IN_WELL, valid=True,
                                        confidence=1.0))
        stale.mono_ts = resumed - 0.5
        before = self.phase3._act_queue.qsize()
        self.phase3._enqueue_act(("frame", stale))
        self.assertEqual(self.phase3._act_queue.qsize(), before)
        fresh = wiring._Bundle(RatState(zone=HUB, substate=IN_WELL, valid=True,
                                        confidence=1.0))
        fresh.mono_ts = resumed + 0.5
        self.phase3._enqueue_act(("frame", fresh))
        self.assertEqual(self.phase3._act_queue.qsize(), before + 1)
        self._settle()

    def test_lick_from_before_resume_pays_no_topup(self):
        """P0-5: a delayed lick that the host received before the visit opened
        is neither a collection nor a top-up."""
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        self.commands.clear()
        iso = datetime.fromtimestamp(self._reward_wall() + 1.0).astimezone().isoformat()
        self.phase3._process_lick(iso, "11000", time.monotonic(), topup_ok=False)
        self.assertFalse(any(c.startswith("R") for c in self.commands))
        self.assertIsNotNone(self._live().lick_time_iso)      # still a real lick

    def test_stop_in_flight_by_pause_then_stop_logs_one_attempt_label(self):
        """P1-b: Pause, Resume, Stop keeps the operator cause on the attempt."""
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self.phase3.set_paused(False)
        self._stop()
        self.assertEqual(self._live().interrupt_cause, "operator")

    # ---- DC08b round 2: freshness through the REAL pipeline / serial paths ----
    def _track(self, point, stamp, head=None):
        """One camera frame through the real shared pipeline, as the tracking
        worker delivers it; ``head`` is a DLC ``TaskPoint`` riding on it."""
        from tests.test_well_reward import tr
        result = tr(*point)
        if head is not None:
            result.task_point = head
        self.phase3._pipeline.on_track(result, 1, stamp)
        self._settle()

    def test_held_head_point_from_before_resume_cannot_supply_the_hub(self):
        """DC-B-1215-02 P0-1: after Resume the gate stays open, so only the
        frame stamp was checked. A held DLC head point captured BEFORE Resume
        must not stand in for a fresh hub sighting (no cue, score or reward)."""
        from tests.test_well_reward import P_HUB, P_JUNCTION, P_STEM
        from tmaze.core.task_position import SRC_DLC_HOLD, TaskPoint
        self._use_tab()
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        before = time.monotonic()                       # the head point's capture
        self.phase3.set_paused(False)
        self.phase3._publish_snapshot()
        self.commands.clear()
        held = TaskPoint(*P_HUB, SRC_DLC_HOLD, 0.95, before)
        now = time.monotonic()
        self._track(P_STEM, now + 0.01, head=None)       # COM only: stem, no hub yet
        self._track(P_HUB, now + 0.05, head=held)        # frame is fresh, head is not
        self._track(P_STEM, now + 0.09)
        self._track(P_JUNCTION, now + 0.13)
        self.assertFalse([c for c in self.commands if c.startswith("CUE_ON")])
        self.assertEqual(len(self.phase3._log._archive), 0)
        # A genuinely fresh hub sighting does arm the next departure.
        later = time.monotonic()
        for i, point in enumerate((P_HUB, P_HUB, P_STEM, (500, 600), (500, 550),
                                   (500, 500), P_JUNCTION)):
            self._track(point, later + 0.04 * (i + 1))
        self.assertTrue([c for c in self.commands if c.startswith("CUE_ON,CHOICE")])

    def _stem(self):
        """The rat leaving the hub up the stem (the departure edge)."""
        self._feed(RatState(zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                            exited=HUB, valid=True, confidence=1.0))

    def _at_hub(self):
        self._feed(RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0))

    def test_limit_expiring_after_an_interrupted_scored_return_starts_nothing(self):
        """P0-3: Pause after a scored choice moves on to the next trial. If the
        limit runs out between the hub and the stem, that departure is a NEW
        trial: no cue, no score, no reward."""
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        self._start_session()
        self._run_correct_trial(return_home=False)
        self._pause()
        self.phase3.set_paused(False)
        self._at_hub()
        self.assertIsNone(self.phase3.cap_reached())
        self._expire_clock()
        self.commands.clear()
        self._stem()
        self.assertEqual(self.phase3.cap_reached()["reason"], "time")
        self.assertFalse([c for c in self.commands if c.startswith(("CUE_ON", "R"))])
        self.assertIsNone(self._live(1).trial_start_iso)
        self.assertEqual(self.phase3._reward_count, 1)

    def test_limit_expiring_between_hub_and_stem_starts_no_new_trial(self):
        """Same boundary with no Pause at all: a trial not yet started is not
        begun after the limit; one already started is still finished."""
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        self._start_session()
        self._at_hub()
        self._expire_clock()
        self.commands.clear()
        self._stem()
        self.assertEqual(self.phase3.cap_reached()["reason"], "time")
        self.assertFalse([c for c in self.commands if c.startswith("CUE_ON")])
        self.assertIsNone(self._live(0).trial_start_iso)
        self.assertEqual(self.phase3.clock_record()["ended_by"], "time")

    def test_a_trial_already_started_is_finished_after_the_limit(self):
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        self._start_session()
        self._depart()                                    # started, cue sounding
        self._expire_clock()
        self._at_hub()                                    # retreat and re-enter
        self._stem()
        self.assertIsNotNone(self._live(0).trial_start_iso)
        self.assertEqual(len(self.phase3._log._archive), 0)

    def _failing_cue_off(self):
        sent = []

        def send(command):
            self.commands.append(command)
            return not (command == "CUE_OFF" and sent)
        self.phase3._send = send
        return sent

    def test_failed_cue_off_retry_stamps_the_attempt_that_sounded(self):
        """P0-4: the silence owed by a Pause belongs to the interrupted attempt,
        even when it only gets through after the re-run was archived."""
        self._prepare()
        self._start_session()
        self._depart()
        owed = self._failing_cue_off()
        owed.append(True)                                 # CUE_OFF now fails
        self._pause()
        self.assertIsNone(self._live().choice_cue_off_iso)
        self.phase3.set_paused(False)
        self._at_hub()
        self._stem()                                      # re-run as attempt 2
        [(_i, attempt, _e, old)] = self.phase3._log._archive
        self.assertEqual(attempt, 1)
        owed.clear()                                      # the tone can stop now
        self._at_hub()
        self.assertIsNotNone(old.choice_cue_off_iso)
        self.assertIsNone(self._live().choice_cue_off_iso)

    def _cue_echo(self, line, wall):
        info = replace(protocol.classify(line), recv_wall=wall, recv_mono=time.monotonic())
        self.phase3.apply(info)
        self._settle()

    def test_both_cue_echoes_arriving_after_the_rerun_keep_their_attempts(self):
        """P0-5: the first echo is the interrupted cue's, the second the re-run's,
        even though both were received after the re-run cue was sent."""
        self._prepare()
        self._start_session()
        self._depart()
        self._pause()
        self.phase3.set_paused(False)
        self._at_hub()
        self._stem()
        sent2 = time.time()
        self.assertEqual(len(self.phase3._log._archive), 1)
        self._cue_echo("12100,CUE,ON,CHOICE,4000", sent2 + 0.5)
        self._cue_echo("14000,CUE,ON,CHOICE,4000", sent2 + 0.6)
        old = self.phase3._log._archive[0][3]
        self.assertEqual((old.choice_cue_on_fw_ms, self._live().choice_cue_on_fw_ms),
                         ("12100", "14000"))

    def _two_trials_with_no_echoes_handled(self):
        """Two correct trials; no firmware echo has been processed yet."""
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        self._run_correct_trial()
        p3 = self.phase3
        return ([e[2] for e in p3._pending_cue_acks],
                [r.wall for r in self._task_deliveries()])

    def _task_deliveries(self):
        return [r for r in self.session._ledger.rows() if r.source == "task"]

    def _reward_echo(self, line, wall):
        """Valve echoes are the session ledger's (docs/decisions/0307)."""
        info = replace(protocol.classify(line), recv_wall=wall,
                       recv_mono=time.monotonic())
        self.phase3.apply(info)
        self.session.apply(info)
        self._settle()

    def test_delayed_echoes_of_consecutive_trials_keep_their_own_trial(self):
        """DC-B-1215-03 P1: echoes received in order but handled only after
        both trials ran give the same cells as handling them at once."""
        cues, rewards = self._two_trials_with_no_echoes_handled()
        self.assertEqual((len(cues), len(rewards)), (2, 2))
        self._cue_echo("10000,CUE,ON,CHOICE,4000", cues[0] + 0.01)
        self._reward_echo("12000,SOL,2,1,365", rewards[0] + 0.01)
        self._reward_echo("12000,REWARD,2,MANUAL,365", rewards[0] + 0.012)
        self._cue_echo("20000,CUE,ON,CHOICE,4000", cues[1] + 0.01)
        self._reward_echo("22000,SOL,2,1,365", rewards[1] + 0.01)
        self._reward_echo("22000,REWARD,2,MANUAL,365", rewards[1] + 0.012)
        got = [(self._live(i).choice_cue_on_fw_ms, self._live(i).reward_cmd_fw_ms)
               for i in (0, 1)]
        self.assertEqual(got, [("10000", "12000"), ("20000", "22000")])

    def test_a_lost_echo_leaves_its_cell_blank_not_another_trials(self):
        """The first trial's echoes never came: the second trial's must not be
        bound to the first."""
        cues, rewards = self._two_trials_with_no_echoes_handled()
        p3 = self.phase3
        p3._pending_cue_acks[0] = (*p3._pending_cue_acks[0][:2], cues[0] - 30.0)
        prime = self._task_deliveries()[0]
        prime.wall = prime._written = rewards[0] - 30.0
        self._cue_echo("20000,CUE,ON,CHOICE,4000", cues[1] + 0.01)
        self._reward_echo("22000,SOL,2,1,365", rewards[1] + 0.01)
        got = [(self._live(i).choice_cue_on_fw_ms, self._live(i).reward_cmd_fw_ms)
               for i in (0, 1)]
        self.assertEqual(got, [(None, None), ("20000", "22000")])

    def test_late_collection_lick_before_the_pause_belongs_to_its_own_reward(self):
        """P0-6: a genuine lick received before the Pause but delivered after the
        NEXT trial's reward is the first trial's collection; the Pause did not
        interrupt it."""
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        time.sleep(0.03)
        lick = replace(protocol.classify(f"11000,L,{self.phase3._center_lick},1"),
                       recv_wall=time.time(), recv_mono=time.monotonic())
        time.sleep(0.03)
        self._pause()                                     # collection interrupted
        self.assertEqual(self._live(0).interrupt_stage, "collection")
        self.phase3.set_paused(False)
        self._run_correct_trial()                         # a newer reward
        self.phase3.apply(lick)                           # ...then the old lick
        self.session.apply(lick)
        self._settle()
        first, second = self._live(0), self._live(1)
        self.assertAlmostEqual(datetime.fromisoformat(first.lick_time_iso).timestamp(),
                               lick.recv_wall, delta=0.002)
        self.assertIsNone(first.ended_by)
        self.assertIsNone(second.lick_time_iso)

    def test_stop_labels_the_outstanding_collection_behind_an_incorrect_trial(self):
        """P1-1: rewarded trial, then an incorrect one, then Stop."""
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()                         # reward, never collected
        self._at_hub()
        self._stem()
        wrong = LEFT_CHOICE if self.phase3._seq.correct_arm(1) else RIGHT_CHOICE
        self._feed(RatState(zone=wrong, entered=wrong, valid=True, confidence=1.0))
        self.assertEqual(self._live(1).outcome, "INCORRECT")
        self._feed(RatState(zone=HUB, substate=IN_WELL, entered=HUB, exited=wrong,
                            loop_completed=True,
                            loop_side="left" if wrong == LEFT_CHOICE else "right",
                            valid=True, confidence=1.0))
        self.assertEqual(self.phase3._task.index, 2)
        self._stop()
        self.assertEqual((self._live(0).ended_by, self._live(0).interrupt_stage),
                         ("interrupted", "collection"))

    def _unlicked_then_licked_reward(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()                         # reward, never licked
        self._run_correct_trial()                         # a later reward...
        self._echo(f"11000,L,{self.phase3._center_lick},1")   # ...collected
        self.assertIsNone(self._live(0).lick_time_iso)
        self.assertIsNotNone(self._live(1).lick_time_iso)

    def test_stop_does_not_label_an_old_unlicked_reward(self):
        """Review B (DC08b checkpoint) P1: a later reward closes an earlier
        reward's collection, so Stop labels nothing that already finished."""
        self._unlicked_then_licked_reward()
        self._stop()
        self.assertEqual([self._live(i).ended_by for i in (0, 1)], [None, None])

    def test_stop_labels_only_the_newest_of_two_unlicked_rewards(self):
        self._use_tab()
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        self._run_correct_trial()
        self._stop()
        self.assertIsNone(self._live(0).ended_by)
        self.assertEqual(self._live(1).ended_by, "interrupted")
        self.assertEqual(self._live(1).interrupt_stage, "collection")

    def test_pause_does_not_label_an_old_unlicked_reward(self):
        self._unlicked_then_licked_reward()
        self._pause()
        self.assertEqual([self._live(i).ended_by for i in (0, 1)], [None, None])

    def test_pause_resume_pause_keeps_the_first_pause_time(self):
        """P1-2: a second Pause before the worker handled the first one."""
        self._prepare()
        self._start_session()
        self._depart()
        with mock.patch.object(self.phase3, "_handle_pending_interrupt",
                               return_value=None):    # the worker has not looked
            self.phase3.set_paused(True)
            first = self.phase3._interrupt_iso
            time.sleep(0.02)
            self.phase3.set_paused(False)
            self.phase3.set_paused(True)
            self.assertEqual(self.phase3._interrupt_iso, first)
        self._at_hub()
        self.assertEqual(self._live().interrupt_iso, first)

    def test_stop_keeps_already_received_echo_but_cancels_topup(self):
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self.commands.clear()

        def pending(cutoff):
            self._echo("10000,REWARD,2,MANUAL,365")
            self._echo(f"11000,L,{self.phase3._center_lick},1")

        self.session._drain_serial = pending
        self.session._stop_session()
        self.assertEqual(self.phase3._log._rows[0].reward_cmd_fw_ms, "10000")
        self.assertIn("10000", self._played_rows(folder)[0])
        self.assertFalse(any(cmd.startswith("R") for cmd in self.commands))
        self.assertEqual(self._summary_of(folder)["estimated_water"]["pulses"], 1)

    def test_stop_finishes_a_busy_worker_without_running_queued_edits(self):
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        p3 = self.phase3
        started, release = threading.Event(), threading.Event()
        original = p3._process_reward_ack

        def held_ack(ms, *rest):
            started.set()
            if release.wait(3):
                original(ms, *rest)

        self.session._drain_serial = lambda cutoff: release.set()
        with mock.patch.object(p3, "_process_reward_ack", held_ack):
            self.session.apply(protocol.classify("10000,REWARD,2,MANUAL,365"))
            self.assertTrue(started.wait(3))
            p3.skip_current_trial()
            p3._on_fast_state(wiring._Bundle(RatState(zone=HUB, valid=True)))
            self.session._stop_session()
        self.assertIn("10000", self._played_rows(folder)[0])
        self.assertEqual(len(list(Path(folder, "task").glob("*_r*.csv"))), 0)
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_start_confirms_both_files_without_a_droppable_command(self):
        self._prepare()
        with mock.patch.object(self.phase3, "_enqueue_act"):
            folder = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNotNone(self.phase3.current_log_path())
        for key in ("phase3_task", "phase3_excursions"):
            self.assertTrue(Path(folder, self.session._manifest.streams[key]).is_file())
        self._stop()
        self.assertEqual(self._played_rows(folder), [])

    def test_quit_allows_retry_after_incomplete_stop(self):
        self._prepare()
        folder = self._start_session()
        disconnect = mock.Mock()
        with mock.patch.object(self.phase3, "finish_pending", return_value=False):
            self.assertIs(shutdown_rig(
                [self.session], disconnect,
                stop_active_session=self.session.stop_active_session), False)
        disconnect.assert_not_called()
        self.assertFalse(self.session._closed)
        self.assertTrue(self.session.is_stopping())
        cutoff = self.session._stopping_at
        self.assertFalse(list(Path(folder, "summary").glob("*.json")))
        self._stop()
        self.assertEqual(self.session._manifest.t_end, cutoff)
        before = contents(folder)
        self.assertTrue(shutdown_rig(
            [self.session], disconnect, stop_active_session=self.session.stop_active_session))
        disconnect.assert_called_once()
        self.assertEqual(contents(folder), before)

    def test_waiting_for_a_frame_cannot_create_a_time_limit_hit(self):
        self.assertIsNone(self._limit_at_stop(2699))

    def test_waiting_for_a_frame_preserves_a_real_time_limit_hit(self):
        hit = self._limit_at_stop(2701)
        self.assertEqual(hit["reason"], "time")
        self.assertEqual(hit["elapsed_s"], 2700)   # the limit's instant, not 2701

    def test_a_frame_cannot_miss_the_limit_by_rounding(self):
        """DC07b review P0: Start + limit - Start can fall a hair short of
        the limit; the frame path must follow the clock's latched expiry."""
        for start in (521688.1918, 1048575.3, 262143.7):
            with self.subTest(start=start):
                self.tearDown()
                self.setUp()
                wiring.SessionPhase3WiringTest._cap(
                    self, enabled=True, max_minutes=45)
                self._prepare()
                self._start_session()
                p3 = self.phase3
                p3._clock._start = start
                with mock.patch.object(p3, "_clock_now",
                                       return_value=start + 2705.0), \
                        mock.patch.object(p3, "_on_idle"):   # frames only
                    p3._on_fast_state(wiring._Bundle(
                        RatState(zone=HUB, valid=True, confidence=1.0)))
                    deadline = time.monotonic() + 3
                    while p3.cap_reached() is None and time.monotonic() < deadline:
                        time.sleep(0.01)
                self.assertEqual(p3.cap_reached()["reason"], "time")

    def _limit_at_stop(self, seconds):
        wiring.SessionPhase3WiringTest._cap(self, enabled=True, max_minutes=45)
        self._prepare()
        folder = self._start_session()
        p3 = self.phase3
        started, release = threading.Event(), threading.Event()
        elapsed = p3._session_elapsed_s
        cutoff = session_controller.clock_snapshot()
        p3._clock._start = cutoff["mono"] - seconds

        def held_check(snap):
            started.set()
            release.wait(3)
            with mock.patch("tmaze.ui.phase3_controller.time", wraps=time) as clock:
                clock.monotonic.return_value = cutoff["mono"] + 3
                return elapsed(snap)

        self.session._drain_serial = lambda stamp: release.set()
        with mock.patch.object(p3, "_session_elapsed_s", held_check), \
                mock.patch.object(session_controller, "clock_snapshot", return_value=cutoff):
            p3._on_fast_state(wiring._Bundle(RatState(zone=HUB, valid=True, confidence=1.0)))
            self.assertTrue(started.wait(3))
            self.session._stop_session()
        return self._summary_of(folder)["session_cap"]["reached"]

    def test_incomplete_stop_keeps_cutoff_and_does_not_publish(self):
        self._prepare()
        folder = self._start_session()
        with mock.patch.object(self.phase3, "finish_pending", return_value=False):
            self.session._stop_session()
        cutoff = self.session._stopping_at
        self.assertTrue(self.session.is_active())
        self.assertIn("Stop incomplete", self.session._status_var.get())
        self.session._start_session()
        self.assertEqual(self.session._session_dir, folder)
        self.assertFalse(list(Path(folder, "summary").glob("*.json")))
        # Exercise the actual button, not only its accounting callbacks.
        box = tk.Frame(self.root)
        client = mock.Mock()
        build_solenoid_panel(box, client, session=lambda: self.session)
        panel = box.winfo_children()[0]
        next(w for w in panel.winfo_children()
             if "text" in w.keys() and w.cget("text") == "R21").invoke()
        client.send.assert_not_called()
        warning = panel.grid_slaves(row=5, column=0)[0]
        self.assertIn("Stop incomplete", warning.cget("text"))
        self.assertIn("Stop incomplete", self.session.operator_press(
            2, 1, 365, send=client.send))
        client.send.assert_not_called()
        self.assertEqual(self.session._operator_pulses, [])
        self.assertFalse(self.session._pulse_log.rows)
        self.commands.clear()
        self._run_correct_trial()
        self.assertEqual(self.commands, [])
        self._stop()
        self.assertEqual(self.session._manifest.t_end, cutoff)
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 0)

    def test_flush_line_only_outside_a_session_and_reward_width_resets(self):
        """ADR-0333: Setup's flush is its own width, never recorded or sent
        from Start to Stop (Pause included); the Solenoid test width goes back
        to one reward at Start."""
        from tkinter import ttk
        from tmaze.ui.experiment_control import MANUAL_PULSE_MS, press_solenoid
        from tmaze.ui.valves_cues_view import ValvesCuesView
        client = mock.Mock()
        client.send.return_value = True
        client.last_send_uncertain.return_value = False
        view = ValvesCuesView(
            self.root, press=lambda p, s, ms: press_solenoid(client, self.session, p, s, ms),
            build_cues=lambda frame: None, session=lambda: self.session)
        self.addCleanup(view.close)
        box = tk.Frame(self.root)
        build_solenoid_panel(box, client, session=lambda: self.session)
        [width] = [w for w in box.winfo_children()[0].winfo_children()
                   if isinstance(w, ttk.Spinbox)]
        width.set("5000")                       # left over from priming by hand

        self.assertTrue(view.flush())
        flush = client.send.call_args[0][0]
        self.assertEqual(flush, "R21,5000")
        self.assertIn("commanded", view._status_var.get())
        self.assertEqual(width.get(), "5000")   # the flush width is separate

        self._prepare()
        self._start_session()
        self.assertEqual(self.session._operator_pulses, [])   # flush not recorded
        self.assertEqual(self.session._ledger.rows(), [])
        self._run_correct_trial()
        [task] = [cmd for cmd in self.commands if cmd.startswith("R")]
        self.assertEqual(task, "R21,365")
        self.assertEqual(flush.partition(",")[0], task.partition(",")[0])
        self._echo("10000,REWARD,2,MANUAL,365")
        sends = client.send.call_count
        for paused in (False, True):
            self.phase3.set_paused(paused)
            view._refresh()
            self.assertTrue(view._flush_btn.instate(["disabled"]))
            self.assertFalse(view.flush())
            self.assertIn("Locked from Start to Stop", view._status_var.get())
        self.phase3.set_paused(False)
        self.assertEqual(client.send.call_count, sends)
        # The Solenoid test is back at one reward before any press.
        next(w for w in box.winfo_children()[0].winfo_children()
             if "text" in w.keys() and w.cget("text") == "R21").invoke()
        self.assertEqual(width.get(), str(MANUAL_PULSE_MS))
        self.assertEqual(client.send.call_args[0][0], f"R21,{MANUAL_PULSE_MS}")
        width.set("500")                        # typed after Start: kept
        next(w for w in box.winfo_children()[0].winfo_children()
             if "text" in w.keys() and w.cget("text") == "R21").invoke()
        self.assertEqual(client.send.call_args[0][0], "R21,500")
        with mock.patch.object(self.phase3, "finish_pending", return_value=False):
            self.session._stop_session()
        self.assertTrue(self.session.is_stopping())
        self.assertFalse(view.flush())
        self.assertEqual(client.send.call_count, sends + 2)
        self._stop()
        view._refresh()
        self.assertFalse(view._flush_btn.instate(["disabled"]))
        self.assertEqual(view._status_var.get(), "")   # the refusal is cleared
        self.assertTrue(view.flush())
        self.assertEqual(client.send.call_args[0][0], "R21,5000")

    def test_shutdown_failure_still_silences_and_requires_a_retry(self):
        folder = self._start_sounding_cue()
        with mock.patch.object(self.phase3, "on_stop", side_effect=RuntimeError("broken")), \
                mock.patch("sys.stderr"):
            self.session._stop_session()
        self.assertIn("CUE_OFF", self.commands)
        self.assertIsNone(self.phase3._active_cue)
        self.assertTrue(self.session.is_stopping())
        self.assertIn("Stop incomplete", self.session._status_var.get())
        self.assertIsNone(self.session.command_permission())
        self.session._start_session()
        self.assertEqual(self.session._session_dir, folder)
        self._stop()
        self.assertFalse(self.session.is_active())
        self._start_at(18)
        self.assertIsNotNone(self.session.command_permission())

    def test_behavior_subscriber_finishes_old_trip_and_skips_gap_on_rapid_repeat(self):
        self._check_queued_trip()

    def test_invalid_observations_break_distance_with_either_refresh_order(self):
        from tests.test_well_reward import make_zone_map, tr
        from tmaze.core.maze_state import ZoneMap
        from tmaze.core.rules_engine import Scale
        p = self.phase3
        pipe = p._pipeline
        view = BehaviorView(self.root, tracker=object(), camera=self.camera,
                            pipeline=pipe, phase3_state=p.published_state)
        self.addCleanup(view.close)
        view._scale = Scale(cm_per_px=1)
        self.session._finish_behavior = view.finish_phase3
        self.session._behavior_summary = view.behavior_summary
        self._prepare()
        switch = tracking_switch(p)
        results = []
        for i, (zones, refresh) in enumerate(itertools.product((True, False), repeat=2)):
            folder = self._start_at(i)

            def observe(x):
                state = RatState(zone=HUB, valid=x is not None, now=0.0)
                view._sub._append(TrackBundle(tr(x, 900) if x else None, None,
                                              time.monotonic(), time.time(), state))

            observe(500)
            observe(None)
            observe(510)
            if refresh:
                view._poll()
            if zones:
                pipe.set_zone_map(ZoneMap())
            else:
                switch(False)
            observe(550)
            if refresh:
                view._poll()
            if zones:
                pipe.set_zone_map(make_zone_map())
            else:
                switch(True)
            observe(520)
            observe(530)
            self._stop()
            results.append(self._summary_of(folder)["locomotion"])
        self.assertEqual(results[0]["distance_cm"], 10.0)
        self.assertEqual(results, [results[0]] * 4)

    def test_tracking_lost_before_stop_preserves_the_queued_choice(self):
        self._check_queued_trip(lose_tracking=True)

    def test_zones_lost_before_last_poll_preserves_the_queued_choice(self):
        self._check_queued_trip(lose_zones=True)

    def test_tracking_gate_closes_before_first_behavior_poll(self):
        self._check_queued_trip(lose_tracking=True, gate_closed=True)

    def test_movement_across_mode_loss_without_refresh(self):
        self._check_queued_trip(gate_closed=True, close_by="mode", reopen=True)

    def test_movement_across_mode_loss_with_refresh(self):
        self._check_queued_trip(gate_closed=True, close_by="mode", reopen=True, refresh=True)

    def test_mode_change_before_stop_keeps_only_the_trip_before_gate_closure(self):
        self._check_queued_trip(gate_closed=True, close_by="mode")

    def _check_queued_trip(self, *, lose_tracking=False, lose_zones=False,
                           gate_closed=False, close_by=None, reopen=False, refresh=False):
        pipeline = MazeStatePipeline()
        pipeline.zones_valid = lambda: True
        view = BehaviorView(self.root, tracker=object(), camera=self.camera,
                            pipeline=pipeline, phase3_state=self.phase3.published_state)
        self.addCleanup(view.close)
        self.session._finish_behavior = view.finish_phase3
        self.session._behavior_summary = view.behavior_summary

        def queue_trip():
            for state in (RatState(zone=HUB, substate=IN_WELL),
                          RatState(zone=CENTRAL_STEM, direction=UP_STEM,
                                   entered=CENTRAL_STEM, exited=HUB),
                          RatState(zone=LEFT_CHOICE, entered=LEFT_CHOICE)):
                view._sub._append(TrackBundle(
                    track_result=None, block_id=None, mono_ts=time.monotonic(),
                    wall_ts=time.time(), state=replace(state, valid=True, confidence=1.0)))

        self._prepare()
        first = self._start_at(0)
        if not gate_closed:
            view._poll()
        queue_trip()
        if lose_tracking:
            self.camera.tracking = False
        if close_by == "mode":
            self.phase3.apply(protocol.classify("42,MODE,FULLTASK"))
        if gate_closed:
            self._feed(RatState(zone=HUB, valid=False))
            self.assertFalse(self.phase3.published_state().armed)
        if close_by:
            if not reopen or refresh:
                view._poll()
                self.assertEqual(view.behavior_summary().total_choices, 1)
            queue_trip()
            if refresh:
                view._poll()
            if reopen:
                self.phase3.apply(protocol.classify("43,MODE,FREEROAM"))
                self._hub()
                queue_trip()
        if lose_zones:
            pipeline.zones_valid = lambda: False
            view._poll()
        self._stop()
        self.assertEqual(self._summary_of(first)["locomotion"]["total_choices"], 2 if reopen else 1)
        pipeline.zones_valid = lambda: True
        queue_trip()
        self._prepare()
        second = self._start_at(1)
        view._poll()
        self._stop()
        self.assertEqual(self._summary_of(second)["locomotion"]["total_choices"], 0)

    def test_receipt_from_between_runs_cannot_stamp_next_prime(self):
        self._prepare()
        first = self._start_at(0)
        self._stop()
        before = contents(first)
        old = replace(protocol.classify("10000,REWARD,2,MANUAL,365"),
                      recv_mono=time.monotonic())
        self._prepare()
        second = self._start_at(1)
        self._run_correct_trial()
        self.phase3.apply(old)
        self.session.apply(old)
        self._echo("15000,REWARD,2,MANUAL,365")
        self._stop()
        self.assertEqual(self.phase3._log._rows[0].reward_cmd_fw_ms, "15000")
        self.assertEqual(contents(first), before)
        self.assertNotIn(b"10000,REWARD", next(Path(second, "serial").glob("*")).read_bytes())

    def test_preview_can_check_firmware_but_cannot_edit_old_result(self):
        self._prepare()
        folder = self._start_session()
        self._stop()
        before = contents(folder)
        self.commands.clear()
        self._prepare()
        self.phase3._enqueue_act(("cmd", "version"))
        self.phase3.skip_current_trial()
        self._settle()
        self.assertEqual(self.commands, ["VERSION"])
        self.assertTrue(self.phase3.published_state().finished)
        self.assertEqual(contents(folder), before)

    def test_late_version_cannot_rewrite_a_closed_manifest(self):
        self._prepare()
        folder = self._start_session()
        self._stop()
        before = contents(folder)
        self._echo("42,VERSION,9,abc1234,Sep 21 2026 16:40:00")
        self.assertEqual(contents(folder), before)

    def test_late_lick_echo_and_edits_cannot_change_the_final_result(self):
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self._stop()
        before = contents(folder)
        final = self.phase3.published_state()
        view = BehaviorView.__new__(BehaviorView)
        view._phase3_state = self.phase3.published_state
        self.assertIsNone(view._phase3_snapshot())  # no new measurements
        self.assertIs(view._phase3_snapshot(display=True), final)
        self.commands.clear()
        self._echo("10000,REWARD,2,MANUAL,365")
        self._echo(f"11000,L,{self.phase3._center_lick},1")
        self.phase3.skip_current_trial()
        self.phase3.extend_trials()
        self._settle()
        self.assertEqual(self.commands, [])
        self.assertEqual(contents(folder), before)
        self.assertEqual(self.phase3.published_state(), final)
        self.assertEqual(self._summary_of(folder)["estimated_water"]["pulses"], 1)

    def test_subfolder_failure_leaves_no_writer_or_running_clock(self):
        self._prepare()
        real_mkdir = os.mkdir

        def deny_config(path, *args, **kwargs):
            if Path(path).name == "config":
                raise PermissionError("simulated storage fault")
            return real_mkdir(path, *args, **kwargs)

        s = self.session
        with (at_second("20261214_101500"), mock.patch("os.mkdir", deny_config),
              mock.patch.object(s, "_bind_task", wraps=s._bind_task) as bind,
              mock.patch.object(s, "_open_serial", wraps=s._open_serial) as serial,
              mock.patch.object(s, "_mark_session_start", wraps=s._mark_session_start) as mark):
            self._start_session()
        self.assertFalse(s.is_active())
        self.assertIsNone(s.session_timing().start_ts)
        self.assertIsNone(self.camera.current_recording_path())
        bind.assert_not_called()
        serial.assert_not_called()
        mark.assert_not_called()
        folder = Path(self.recordings, "600_20261214_101500")
        self.assertTrue(folder.is_dir())
        self.assertFalse(any(p.is_file() for p in folder.rglob("*")))
        self.assertIn("cannot create", s._status_var.get())

    def test_repeat_in_same_second_preserves_first_recording_then_retries(self):
        self._prepare()
        with at_second("20261214_101500"):
            first = self._start_session()
            self._run_correct_trial()
            self._stop()
            self.assertEqual(self._summary_of(first)["cued_task"]["correct"], 1)
            before = contents(first)
            previous = self.session._last_summary
            timing = self.session.session_timing()
            self._prepare()
            self._hub()
            self._start_session()
            self.assertFalse(self.session.is_active())
            self.assertIn("already exists", self.session._status_var.get())
        self.assertEqual(contents(first), before)
        self.assertIs(self.session._last_summary, previous)
        self.assertEqual(self.session.session_timing(), timing)
        self.assertFalse(self.session.is_active())
        self._prepare()
        with at_second("20261214_101501"):
            second = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertNotEqual(first, second)
        self._stop()
        self.assertEqual(contents(first), before)
        self.assertEqual(self._summary_of(second)["cued_task"]["correct"], 0)

    def test_liquid_changed_after_preparation(self):
        self._prepare()
        self.assertEqual(self.phase3._preview.current.proposed.values()["config"]["reward"]["pulse_ms"], 365)
        self.session.reward_declaration().set(valve_liquids.default_grid("water"))
        self.assertEqual(self.phase3._dispatcher.active_liquid, "water")
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.phase3._preview.current)
        self.commands.clear()
        self._start_session()
        self.assertFalse(self.session.is_active())
        self.assertFalse(list(Path(self.recordings).iterdir()))
        self._run_full_trial("left")
        self.assertFalse(any(c.startswith(("R", "CUE_ON")) for c in self.commands))
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        self._prepare()
        folder = self._start_at(0)
        self._run_correct_trial()
        self._stop()
        self.assertEqual(self._summary_of(folder)["reward_liquid"], "sucrose_10pct")

    def test_conflicting_liquid_in_an_archive_is_not_published_as_fact(self):
        self._prepare()
        folder = Path(self._start_at(0))
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        self._stop()
        self.assertEqual(session_registry.bundle_row(folder)[0]["reward_type"], "sucrose_10pct")
        for part, key in (("config/session_meta.json", "reward_type"),
                          (f"summary/session_summary_{folder.name}.json", "reward_liquid")):
            with self.subTest(key=key):
                copy = Path(self.recordings, key, folder.name)
                shutil.copytree(folder, copy)
                path = copy / part
                doc = json.loads(path.read_bytes())
                doc[key] = "water"
                path.write_text(json.dumps(doc), encoding="utf-8")
                self.assertIsNone(session_registry.bundle_row(copy)[0]["reward_type"])
                report = bundle_audit.audit_bundle(load_inputs(copy))
                self.assertTrue(any(i.check == "config" and i.severity == "error"
                                    for i in report.issues), report.issues)

    def test_serial_and_trial_ids_keep_the_whole_canonical_animal_name(self):
        self._roster_file([{"id": "Rat 600", "aliases": ["cage7"], "high_tone_is_left": True}])
        self._select("cage7")
        self._prepare()
        folder = Path(self._start_at(0))
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        self._stop()
        self.assertEqual(folder.name, "Rat 600_20261214_100000")
        b = load_inputs(folder)
        self.assertEqual(b.serial_header["session_id"], folder.name)
        trial = folder / b.manifest["streams"]["phase3_task"]
        self.assertIn(f"animal=Rat 600 session_id={folder.name} ",
                      trial.read_text(encoding="utf-8").splitlines()[0])
        with self.subTest(stream="trial CSV"):
            self.assertEqual(b.trial_header.get("session_id"), folder.name, trial.name)
        self.assertFalse([i for i in bundle_audit.audit_bundle(b).issues
                          if i.check == "identity" and i.severity == "error"])
        serial = folder / b.manifest["streams"]["serial_full"]
        serial.write_bytes(serial.read_bytes().replace(b"Rat 600", b"Rat 601", 1))
        report = bundle_audit.audit_bundle(load_inputs(folder))
        self.assertTrue(any(i.check == "identity" and i.severity == "error"
                            for i in report.issues), report.issues)

    def _well_lick(self, *, paused):
        self._use_tab()
        self.phase3._topups_var.set("1")
        self._prepare()
        self._start_session()
        self._run_correct_trial()
        self.assertEqual(self.phase3._reward_pulses, 1)
        self.phase3.set_paused(paused)
        self.phase3._publish_snapshot()
        # The synthetic well frame is at t=0. Deliver a fresh lick 10 ms later.
        with mock.patch("tmaze.ui.phase3_controller.time", wraps=time) as clock:
            clock.monotonic.return_value = 0.010
            self.phase3.apply(protocol.classify(f"11000,L,{self.phase3._center_lick},1"))
        self._settle()
        return self.phase3._reward_pulses

    def test_ordinary_lick_control(self):
        self.assertEqual(self._well_lick(paused=False), 2)

    def test_lick_during_pause(self):
        self.assertEqual(self._well_lick(paused=True), 1)
        self.assertTrue(self.phase3.is_paused())

    def test_stop_between_choice_and_return(self):
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial(return_home=False)
        self._stop()
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_two_correct_choices_in_two_recordings_after_stop_and_start(self):
        """DC06c replaces the old Restart case (R6): Stop then Start gives two
        recordings with one correct choice and one pulse each, both audited."""
        folders = []
        for n, pulse_ms in enumerate(("10000", "15000")):
            if n:
                self._prepare()
                self._hub()
            else:
                self._prepare()
            with at_second(f"20261214_1015{n:02d}"):
                folder = self._start_session()
            self._run_correct_trial()
            self._echo(f"{pulse_ms},REWARD,2,MANUAL,365")
            self._stop()
            folders.append(folder)
            self.assertEqual(self._summary_of(folder)["estimated_water"]["pulses"], 1)
            self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)
            self.assertEqual(len(list(Path(folder, "task").glob("*_r*.csv"))), 0)
            report = bundle_audit.audit_bundle(load_inputs(folder))
            self.assertNotIn("rewards", report.not_checked)
            self.assertEqual(session_registry.bundle_row(folder)[0]["session_id"],
                             Path(folder).name)
        self.assertNotEqual(*folders)

    def test_tracking_continues_after_the_video_is_lost(self):
        """R8 (docs/decisions/0315): video lost mid-session still leaves the
        tracking file running to Stop, and a relocated copy reads with the
        format-12 readers and audits the loss as a warning, not an error."""
        self.camera.tracking = True
        self._prepare()
        folder = Path(self._start_session())
        sid = folder.name
        self._run_correct_trial()
        self.camera.stop_recording()             # the camera drops out
        self.session._resolve_paths()
        self.assertEqual(self.camera.tracking_path, str(
            folder / "tracking" / f"{sid}_tracking.csv"))   # tracking still open
        self._stop()
        self.assertIsNone(self.camera.tracking_path)

        manifest = json.loads((folder / f"session_{sid}.json").read_bytes())
        self.assertEqual(manifest["schema_version"], 7)
        self.assertEqual(manifest["streams"]["tracking"], f"tracking/{sid}_tracking.csv")
        (seg,) = manifest["video"]["segments"]
        self.assertEqual((manifest["video"]["requested"], seg["n"], seg["video"],
                          seg["sidecar"], seg["camera_stats"], seg["started_by"],
                          seg["ended_by"]),
                         (True, 1, f"video/{sid}.mkv", f"video/{sid}.csv",
                          f"video/{sid}_camera_stats.json", "start", "lost"))
        self.assertLessEqual(manifest["t0"]["wall"], seg["start"]["wall"])
        self.assertLessEqual(seg["end"]["wall"], manifest["t_end"]["wall"])
        self.assertEqual(self.camera.tracking_header["session_id"], sid)
        fmt = json.loads((folder / "config" / "format.json").read_bytes())
        self.assertEqual(fmt["format_version"], 12)

        copy = Path(self.recordings, "archive", sid)
        shutil.copytree(folder, copy)
        shutil.rmtree(folder)
        layout = recording_layout.layout_in(str(copy))
        self.assertTrue(layout.declared)
        self.assertEqual([s.ended_by for s in layout.segments], ["lost"])
        self.assertEqual(recording_layout.single_video_in(str(copy)),
                         (str(copy / "video" / f"{sid}.mkv"), ""))
        b = load_inputs(str(copy))
        self.assertEqual(len(b.tracking_times), 2)
        report = bundle_audit.audit_bundle(b)
        self.assertEqual([i for i in report.issues if i.severity == "error"], [])
        # The loss is recorded, so the segment is not "unclosed"; its gap to
        # Stop is shorter than the audit's slack here.
        self.assertNotIn("unclosed:1", [i.key.split(":", 2)[2] for i in report.issues])
        self.assertFalse([i for i in report.issues if i.check == "tracking"])

    def _video(self, on):
        """The operator clicks Record video (docs/decisions/0316)."""
        self.session._video_var.set(on)
        self.session._on_video_toggle()

    def test_video_off_on_off_on_is_one_session_of_48_trials(self):
        """R8, design section 2 (ADR-0316): five trials before video, forty
        filmed and three after are 48 trials in ONE session, and video on again
        adds a segment. Same id, plan, clock and tracking file; the deliberate
        gaps audit as notes, not losses."""
        s = self.session
        self._prepare()
        self._video(False)
        folder = Path(self._start_session())
        sid, t0 = folder.name, dict(s._manifest.t0)
        self.assertIsNone(getattr(self.camera, "segment", None))
        for _ in range(5):
            self._run_correct_trial()
        self._video(True)
        self.assertEqual(self.camera.segment, 1)
        for _ in range(40):
            self._run_correct_trial()
        self._video(False)
        s._resolve_paths()          # the poll must not call the operator's end a loss
        for _ in range(3):
            self._run_correct_trial()
        self._video(True)
        self.assertEqual(self.camera.segment, 2)
        s._resolve_paths()
        self.assertEqual((s._session_id, s._manifest.t0, s._session_dir),
                         (sid, t0, str(folder)))
        self.assertEqual(self.camera.tracking_path,
                         str(folder / "tracking" / f"{sid}_tracking.csv"))
        self._stop()

        summary = self._summary_of(str(folder))
        self.assertEqual(summary["cued_task"]["correct"], 48)
        self.assertEqual([p.name for p in (folder / "task").glob("phase3_*.csv")
                          if not p.name.endswith("_excursions.csv")], [f"phase3_{sid}.csv"])
        manifest = json.loads((folder / f"session_{sid}.json").read_bytes())
        video = manifest["video"]
        self.assertIs(video["requested"], False)
        self.assertEqual([(g["n"], g["video"], g["started_by"], g["ended_by"])
                          for g in video["segments"]],
                         [(1, f"video/{sid}.mkv", "operator", "operator"),
                          (2, f"video/{sid}_v02.mkv", "operator", "stop")])
        self.assertEqual(manifest["streams"]["camera_video"], f"video/{sid}.mkv")
        self.assertEqual(video["segments"][1]["camera_stats"],
                         f"video/{sid}_v02_camera_stats.json")

        copy = Path(self.recordings, "archive", sid)
        shutil.copytree(folder, copy)
        layout = recording_layout.layout_in(str(copy))
        self.assertEqual([g.n for g in layout.segments], [1, 2])
        self.assertTrue(recording_layout.single_video_in(str(copy))[1])
        report = bundle_audit.audit_bundle(load_inputs(str(copy)))
        self.assertEqual([i for i in report.issues if i.severity == "error"], [])
        self.assertFalse([i for i in report.issues
                          if i.check == "video" and i.severity != "note"], report.issues)
        self.assertEqual(session_registry.bundle_row(str(copy))[0]["correct"], 48)

    def test_a_later_segment_lost_is_still_a_loss(self):
        """Segment 2 has its own file name (``<id>_v02``); losing it must read
        as lost video, and the box shows video is off (ADR-0314, 0316)."""
        s = self.session
        self._prepare()
        folder = Path(self._start_session())
        self._video(False)
        self._video(True)
        s._resolve_paths()
        self.assertTrue(s._video_open())
        self.camera.stop_recording()             # the camera drops out
        s._resolve_paths()
        self.assertFalse(s._video_var.get())
        self._stop()
        manifest = json.loads((folder / f"session_{folder.name}.json").read_bytes())
        self.assertEqual([(g["started_by"], g["ended_by"]) for g in manifest["video"]["segments"]],
                         [("start", "operator"), ("operator", "lost")])

    def test_video_on_refused_while_the_camera_records_on_its_own(self):
        """A Camera-tab recording is never adopted as a session segment; the
        session continues without video (ADR-0316)."""
        s = self.session
        self._prepare()
        self._video(False)
        folder = Path(self._start_session())
        manual = tempfile.mkdtemp(prefix="test_manual_recording_")
        self.addCleanup(shutil.rmtree, manual, ignore_errors=True)
        self.camera.start_recording("manual", out_dir=manual)
        self._video(True)
        self.assertIn("Camera tab", s._status_base)
        self.assertFalse(s._video_var.get())
        self.assertEqual(s._video_segments(), [])
        self.camera.stop_recording()
        self._run_correct_trial()
        self._stop()
        self.assertEqual(self._summary_of(str(folder))["cued_task"]["correct"], 1)

    def test_missing_settings_in_a_copy(self):
        self._cohort()
        self._use_tab()
        self.phase3._cap_trials_var.set("93")
        self._prepare()
        folder = self._start_session()
        self._stop()
        limits = task_summary.task_params_from_bundle(folder)["session_cap"]
        self.assertEqual((limits["max_trials"], limits["max_minutes"]), (93, 40))
        copy = Path(self.recordings, "archive", Path(folder).name)
        shutil.copytree(folder, copy)
        self.assertEqual(task_summary.task_params_from_bundle(copy)["session_cap"], limits)
        (copy / "config" / "session_settings_used.json").unlink()
        before = contents(copy)
        self.assertEqual(task_summary.task_params_from_bundle(copy), {})
        report = bundle_audit.audit_bundle(load_inputs(copy))
        self.assertTrue(any(i.check == "config" and i.severity == "error"
                            for i in report.issues))
        self.assertEqual(contents(copy), before)
        self.assertEqual(task_summary.task_params_from_bundle(folder)["session_cap"], limits)

    def test_interrupted_session_with_one_edit_and_a_preset(self):
        self._cohort()
        self._use_tab()
        self.phase3._cap_trials_var.set("93")
        b = self._interrupted_copy()
        cap = b.manifest["provenance"]["session_cap"]
        self.assertEqual((cap["max_trials"], cap["max_minutes"]), (93, 40))

    def test_interrupted_preset_changes_only_sound_and_probe(self):
        golden = self._golden()
        self._use_config(presets._procedure(golden))
        self.phase3._fw_proto = 13
        self._presets({"noise": {"cue": {"am_fast_hz": 40.0, "am_slow_hz": 4.0},
                                  "sequence": {"probe_blocks": {"block_len": 8,
                                                               "windows": [[20, 60]]}}}})
        self._roster_file([dict(golden["input_roster"][0], task_preset="noise")])
        b = self._interrupted_copy()
        self.assertEqual(b.manifest["provenance"]["cued_preset"]["name"], "noise")

    def test_interrupted_session_without_preset_changes_just_the_probe_tick(self):
        old = presets._procedure(self._golden())
        old["sequence"]["probe_blocks"]["enabled"] = False
        self._use_config(old)
        self.phase3._fw_proto = 13
        self._tick_probe(True)
        b = self._interrupted_copy()
        self.assertNotIn("cued_preset", b.manifest["provenance"])

    def _interrupted_copy(self):
        self._prepare()
        folder = Path(self._start_at(0))
        # A current Start requires the plan. Damage only a copy taken before Stop.
        copy = Path(self.recordings, "archive", folder.name)
        shutil.copytree(folder, copy)
        self._stop()
        path = copy / "config" / "config_snapshot.json"
        index = json.loads(path.read_bytes())
        index["files"] = [f for f in index["files"] if f["name"] != "session_settings_used.json"]
        path.write_text(json.dumps(index), encoding="utf-8")
        (copy / "config" / "session_settings_used.json").unlink()
        b = load_inputs(copy)
        self.assertIsNone(b.summary)
        self.assertNotIn("session_settings_used.json", [f["name"] for f in b.snapshot["files"]])
        self.assertEqual(task_summary.task_params_from_bundle(copy), {})
        self.assertTrue(any(i.check == "config" and i.severity == "error"
                            for i in bundle_audit.audit_bundle(b).issues))
        return b

    def test_missing_required_evidence_refuses_start_before_recording(self):
        self._cohort()
        for second, missing in enumerate(("phase3.json", "phase3_presets.json", "cue_calibration.json",
                                          "reward_calibration.csv", "session_settings_used.json",
                                          "config_snapshot.json")):
            writer = "_atomic_json" if missing == "config_snapshot.json" else "_atomic_bytes"
            write = getattr(session_config, writer)

            def fail(path, data):
                if Path(path).name == missing:
                    raise OSError("disk full")
                return write(path, data)

            with self.subTest(missing=missing), at_second(f"20261215_1100{second:02}"):
                self._prepare()
                self.assertIsNotNone(self.phase3._preview.current)
                with mock.patch.object(session_config, writer, fail), \
                        mock.patch.object(self.session, "_bind_task") as bind:
                    self.session._start_session()
                bind.assert_not_called()
                self.assertFalse(self.session.is_active())
                self.assertIsNone(self.session.command_permission())
                self.assertFalse(self.camera._recording)
                self.assertIn("Start failed", self.session._status_var.get())

    def test_sparse_live_blocks_record_the_same_values_the_task_uses(self):
        for second, enabled in enumerate((False, True)):
            config = presets._procedure(self._golden())
            self.phase3._fw_proto = 13
            block = config["sequence"]["debias_blocks"]
            block["enabled"] = enabled
            del block["signal"]
            self._use_config(config)
            self._prepare()
            folder = self._start_at(second)
            self._stop()
            summary = self._summary_of(folder)
            self.assertTrue(summary["task_params"])
            used = self._used_nested(folder)["sequence"]["debias_blocks"]
            self.assertEqual(used["enabled"], enabled)
            self.assertIn("signal", used)
            self.assertNotIn("signal", self._bundle_phase3(folder)["sequence"]["debias_blocks"])
            report = bundle_audit.audit_bundle(load_inputs(folder))
            self.assertFalse([i for i in report.issues if i.check == "config"
                              and i.severity == "error"])
            if second:
                notes = [n["text"] for n in summary["notes"] if Path(first).name in n["text"]]
                self.assertTrue(notes)
                self.assertNotIn("probe unknown", " ".join(notes))
            first = folder

    def test_foreign_settings_do_not_supply_stop_params_or_next_probe_note(self):
        self._prepare()
        folder = self._start_at(0)
        self._run_correct_trial()
        path = Path(folder, "config", "session_settings_used.json")
        record = json.loads(path.read_text(encoding="utf-8"))
        record["session_id"] = "601_20261214_100000"
        path.write_text(json.dumps(record), encoding="utf-8")
        self._stop()
        summary = self._summary_of(folder)
        self.assertEqual(summary["task_params"], {})
        self.assertEqual(summary["cued_task"]["correct"], 1)
        self.assertEqual(summary["estimated_water"]["pulses"], 1)
        self._prepare()
        second = self._start_at(1)
        self._stop()
        self.assertTrue(any("probe unknown" in n["text"]
                            for n in self._summary_of(second)["notes"]))

    def _echo(self, line):
        info = protocol.classify(line)
        self.phase3.apply(info)
        self.session.apply(info)
        self._settle()

    def test_both_live_water_displays_follow_ledger_through_pause_stop_and_restart(self):
        from tmaze.ui.experiment_control import RewardTally
        from tmaze.ui.rig_camera_layout import RigReadouts
        classic = RewardTally()
        camera = RigReadouts(
            self.root, mode_getter=lambda: MODE_PHASE3, state_getter=lambda: None,
            behavior_getter=lambda: None, progress_getter=lambda: None,
            session_getter=lambda: self.session)
        self.addCleanup(camera.close)

        def check(total, *details):
            classic.refresh(self.session)
            camera.refresh()
            self.assertEqual(classic.total_var.get(), total)
            self.assertEqual(camera._water.cget("text"), total)
            split = classic.detail_var.get()
            self.assertEqual(camera._water_split.cget("text"), split)
            for text in details:
                self.assertIn(text, split)

        check("Unavailable")
        self._prepare()
        folder = self._start_at(0)
        check("0.00 mL")
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        classic.add()
        check("0.07 mL", "Automatic 0.07 mL", "Manual 0.00 mL")
        self.phase3.set_paused(True)
        self.assertEqual(self.session.operator_press(
            2, 1, 365, send=lambda cmd, may_send=None: may_send()), "")
        check("0.14 mL", "Automatic 0.07 mL", "Manual 0.07 mL")
        self._echo("12000,SOL,2,1,365")
        self._echo("12000,REWARD,2,MANUAL,365")
        self._stop()
        classic.reset()
        check("0.14 mL", "Last session: 600", "Automatic 0.07 mL", "Manual 0.07 mL")
        summary = self._summary_of(folder)
        self.assertEqual(summary["estimated_water"]["ul"], 70)
        self.assertEqual(summary["manual_water"]["ul"], 70)

        self.box = "601"
        check("0.14 mL", "Last session: 600")
        self.box = "600"
        self._prepare()
        self._start_at(1)
        check("0.00 mL")
        self.assertNotIn("Last session", classic.detail_var.get())
        self.session.operator_press(2, 1, 365, send=lambda *a, **kw: False,
                                    uncertain=lambda: True)
        check("unknown", "Manual: 1 uncertain")
        self.session.set_allow_uncalibrated(True)
        self.session.operator_press(2, 0, 365, send=lambda cmd, may_send=None: may_send())
        self._stop()
        check("unknown", "1 uncertain", "1 unknown volume")

    def test_manual_and_task_water_with_archive_copy(self):
        self._prepare()
        folder = self._start_session()
        self._run_correct_trial()
        self._echo("10000,REWARD,2,MANUAL,365")
        self.assertEqual(self.session.operator_press(
            2, 1, 365, send=lambda cmd, may_send=None: may_send()), "")
        self._echo("12000,SOL,2,1,365")
        self._echo("12000,REWARD,2,MANUAL,365")
        self._stop()
        archive = Path(self.recordings, "archive")
        shutil.copytree(folder, archive / Path(folder).name)
        self.assertEqual(session_registry.scan_roots([self.recordings, str(archive)]),
                         [folder])
        summary = self._summary_of(folder)
        self.assertEqual(summary["estimated_water"]["ul"], 70)
        self.assertEqual(summary["manual_water"]["ul"], 70)
        self.assertEqual(summary["water_target"]["daily_water_ml"], 8)
        self.assertEqual(self.commands.count("R21,365"), 1)

    def test_target_with_session_edit(self):
        self.assertEqual(self.phase3.water_target()["daily_water_ml"], 8)
        self._use_tab()
        self.phase3._cap_trials_var.set("93")
        self._prepare()
        folder = self._start_session()
        self.assertEqual(self._used_nested(folder)["session_cap"]["max_trials"], 93)
        self.assertEqual(self.phase3._prepared.proposed.daily_water_ml, 8)
        self.assertEqual(self._bundle_settings_used(folder)["animal_inputs"]["daily_water_ml"], 8)

    def _failed_start(self):
        s = self.session
        self.assertFalse(s.is_active(), s._status_var.get())
        self.assertIsNone(self.session.command_permission())
        self.assertFalse(self.camera._recording)
        self.assertIsNone(s._serial_file)
        self.assertIsNone(s._notes_path)
        self.assertIsNone(s._pulse_log)
        self.assertIsNone(s.session_timing().start_ts)
        self.assertIsNone(self.phase3.current_log_path())
        self.assertIn("Start failed", s._status_var.get())
        self.assertEqual(session_registry.scan(self.recordings), [])
        [folder] = Path(self.recordings).glob("600_*")
        self.assertTrue((folder / "START_FAILED.txt").is_file())
        self.assertFalse(list(folder.glob("summary/session_summary*")))
        before = contents(folder)
        sent = list(self.commands)
        self._run_full_trial("left")
        self._run_full_trial("right")
        self.assertEqual(self.commands, sent)
        self.assertEqual(contents(folder), before)
        return folder

    def test_camera_refuses_video(self):
        self._prepare()
        with mock.patch.object(self.camera, "start_recording", return_value=False) as start:
            self._start_session()
        start.assert_called_once()
        self._failed_start()
        self.assertIsNone(self.camera.tracking_path)    # the tracking file was closed

    def test_tracking_file_refused_fails_start_before_video(self):
        """The tracking file is required at Start like the video (ADR-0297, 0315)."""
        self._prepare()
        with mock.patch.object(self.camera, "start_tracking_log", return_value=False), \
                mock.patch.object(self.camera, "start_recording") as start:
            self._start_session()
        start.assert_not_called()
        self._failed_start()

    def test_no_queued_trip_or_success_before_camera_confirmation(self):
        self._prepare()
        original = self.camera.start_recording
        during = []

        def opening(*args, **kwargs):
            # The camera can still publish frames while the encoder opens.
            sent = list(self.commands)
            send_frames(self.phase3, wiring._Bundle(RatState(
                zone=CENTRAL_STEM, direction=UP_STEM, entered=CENTRAL_STEM,
                exited=HUB, valid=True, confidence=1.0)))
            during.append((self.session.is_active(), self.phase3._sealed,
                           self.commands == sent, session_registry.scan(self.recordings)))
            return original(*args, **kwargs)

        with mock.patch.object(self.camera, "start_recording", opening):
            folder = self._start_session()
        self.assertEqual(during, [(False, True, True, [])])
        self.assertTrue(self.session.is_active())
        self._run_correct_trial()
        self._stop()
        self.assertEqual(self._summary_of(folder)["cued_task"]["correct"], 1)

    def test_camera_path_without_outputs_is_not_confirmation(self):
        self._prepare()
        self.camera.write_files = False
        self._start_session()
        self._failed_start()

    def test_video_fails_before_manifest_publication(self):
        self._prepare()
        sync = os.fsync
        lost = []

        def disk_wait(fd):
            sync(fd)
            if self.camera._recording and not lost:
                lost.append(True)
                self.camera.stop_recording()

        with mock.patch("os.fsync", disk_wait):
            self._start_session()
        self.assertTrue(lost)
        self._failed_start()

    def test_cued_video_failure_during_manifest_rename(self):
        self._prepare()
        fail_video_at_rename(self)
        partial = self._failed_start()
        before = contents(partial)
        self._prepare()
        with at_second("20261215_141501"):
            folder = self._start_session()
        self._run_correct_trial()
        self._stop()
        self.assertEqual(session_registry.scan(self.recordings), [folder])
        self.assertEqual(contents(partial), before)

    def test_no_activation_after_video_refusal(self):
        self._check_failed_start_silence(collision=False)

    def test_no_activation_after_collision(self):
        self._check_failed_start_silence(collision=True)

    def _check_failed_start_silence(self, *, collision):
        self._prepare()
        self._run_full_trial("left")
        self.assertEqual(self.commands, [])
        if collision:
            Path(self.recordings, "600_20261215_141500").mkdir()
        with at_second("20261215_141500"), mock.patch.object(self.phase3, "_send", return_value=False), \
                mock.patch.object(self.camera, "start_recording", return_value=False):
            self.session._start_session()
            self.assertFalse(self.session.is_active())
            self.assertIsNone(self.phase3.command_permission())
            self._run_full_trial("right")
            self.assertFalse(any(c.startswith(("R", "CUE_ON")) for c in self.commands))
        self.assertTrue(self.session.stop_active_session())
        self.assertTrue(self.phase3.prepare_shutdown())
        self.assertIsNone(self.phase3._cue_off_pending)

    def test_failed_start_cleanup_can_finish_on_quit_without_a_summary(self):
        self._prepare()
        with mock.patch.object(self.camera, "start_recording", return_value=False), \
                mock.patch.object(self.phase3, "finish_pending", return_value=False):
            self._start_session()
            self.assertTrue(self.session.is_stopping())
            self.assertFalse(self.session.stop_active_session())
            self.assertTrue(self.phase3._withdrawn)
            self.assertFalse(self.session.is_active())
        self.assertTrue(self.session.stop_active_session())
        self.assertFalse(self.session.is_stopping())
        self._failed_start()

    def test_serial_header_failure_closes_the_handle(self):
        self._prepare()
        handle = mock.Mock()
        handle.flush.side_effect = OSError("header flush failed")
        real_open = open

        def opening(path, *args, **kwargs):
            if Path(path).parent.name == "serial":
                return handle
            return real_open(path, *args, **kwargs)

        with mock.patch.object(session_controller, "open", opening, create=True):
            self._start_session()
        handle.close.assert_called_once()
        self._failed_start()

    def test_serial_capture_unavailable(self):
        self._prepare()
        with mock.patch.object(self.session, "_open_serial", return_value=False) as start:
            self._start_session()
        start.assert_called_once()
        self._failed_start()

    def test_independent_camera_file_is_not_adopted_or_stopped(self):
        self._prepare()
        self.camera.start_recording("manual", out_dir=self.recordings)
        path = self.camera.current_recording_path()
        with mock.patch.object(self.camera, "start_recording", return_value=False):
            self._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self.camera.current_recording_path(), path)
        self.assertFalse(self.session.is_active())
        self.assertEqual(session_registry.scan(self.recordings), [])

    def _fail_creation(self, prefix):
        self._prepare()
        replace_file = os.replace
        failed = []

        def fail(src, dst):
            if Path(dst).name.startswith(prefix):
                failed.append(dst)
                raise PermissionError("simulated rename failure")
            replace_file(src, dst)

        with mock.patch("os.replace", fail), at_second("20261215_130000"):
            self._start_session()
        self.assertTrue(failed, prefix)
        partial = self._failed_start()
        before = contents(partial)
        self._prepare()
        with at_second("20261215_130001"):
            second = self._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self._run_correct_trial()
        self._stop()
        self.assertEqual(contents(partial), before)
        self.assertEqual(session_registry.scan(self.recordings), [second])
        self.assertEqual(self._summary_of(second)["cued_task"]["correct"], 1)
        self.assertNotIn("write_failed", json.dumps(self._summary_of(second)["notes"]))

    def test_failed_initial_manifest(self):
        self._fail_creation("session_600_")

    def test_locked_marker_and_manifest_still_exclude_partial_start(self):
        self._prepare()
        remove, rename = os.remove, os.replace

        def locked(path):
            if Path(path).name == "START_FAILED.txt":
                raise PermissionError("cannot publish")
            remove(path)

        def blocked(src, dst):
            if Path(dst).name == "UNPUBLISHED.json":
                raise PermissionError("cannot move manifest")
            rename(src, dst)

        with mock.patch("os.remove", locked), mock.patch("os.replace", blocked):
            self._start_session()
        partial = self._failed_start()
        self.assertTrue((partial / f"session_{partial.name}.json").is_file())
        self.assertFalse(session_registry.is_bundle(str(partial)))

    def test_failed_trial_file(self):
        self._fail_creation("phase3_600_20261215_130000.csv")

    def test_failed_excursions_file(self):
        self._fail_creation("phase3_600_20261215_130000_excursions.csv")

    def test_failed_manual_pulse_file(self):
        self._fail_creation("manual_pulses_")

    def test_failed_initial_notes(self):
        self._fail_creation("notes_")

    def test_failed_animal_state(self):
        self._fail_creation("animal_state.json")

    def test_failed_session_metadata(self):
        self._fail_creation("session_meta.json")


class CameraLayoutSessionDay(SessionDay):
    """The whole session day again with the panel in the camera layout's bar
    arrangement (docs/decisions/0330): the same plans, commands, records and
    shutdown as the classic layout."""

    def setUp(self):
        bar_panel = functools.partial(session_controller.SessionControlView, bar=True)
        with mock.patch.object(wiring, "SessionControlView", bar_panel):
            super().setUp()

    def test_bar_arrangement_keeps_the_same_start_button(self):
        info = self.session._start_btn.grid_info()
        self.assertEqual((int(info["row"]), int(info["column"])), (0, 3))
        self.assertIsNotNone(self.session.action_slot)
