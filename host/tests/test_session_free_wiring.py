"""
test_session_free_wiring.py - recording a Free Recording (ADR-0284).

A Free Recording is the Task tab's third choice: camera, serial and settings
with no rules engine and no Phase 3, water only by hand. This suite drives the
real Session panel (with the real Rules tab and a disarmed Phase 3 stand-in
beside it) through a free session and checks the bundle with the same checker
and registry reader the rig uses.

Needs a Tk display (skips itself without one), no camera, serial link or rat.

Run from host/:  python -m unittest tests.test_session_free_wiring
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from tmaze.core import protocol
from tmaze.core.reward import reward_volume
from tmaze.core.reward import valve_liquids
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.session import bundle_audit, session_registry, session_summary
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.ui.rules_view import RulesControlView
from tmaze.ui.session_controller import SessionControlView
from tmaze.ui.task_view import TaskControlView

from tests.test_session_rules_wiring import (
    _CALIBRATION_CSV, _RULES_JSON, _FakeCamera, _FakePipeline, _FakeTracker,
    _LeftoverPhase3, _stub_dialogs, _tk_root)


class SessionFreeWiringTest(unittest.TestCase):
    """Start -> hand-given water -> Stop in Free Recording mode, and what the
    bundle then holds."""

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.recordings = tempfile.mkdtemp(prefix="test_free_wiring_rec_")
        self.addCleanup(shutil.rmtree, self.recordings, ignore_errors=True)
        self.tmp = tempfile.mkdtemp(prefix="test_free_wiring_cfg_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

        rules_path = os.path.join(self.tmp, "rules.json")
        with open(rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        from tmaze.core import config_problems
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        prefs = os.path.join(self.tmp, "rig_prefs_test.json")
        for target, new in (
                ("tmaze.ui.rules_view.RULES_PATH", rules_path),
                ("tmaze.ui.rules_view.SCALE_PATH",
                 os.path.join(self.tmp, "rig_scale.json")),
                ("tmaze.paths.prefs_path", lambda: Path(prefs)),
                ("tmaze.ui.session_controller.SESSION_META_DEFAULTS_PATH",
                 os.path.join(self.tmp, "session_meta_test.json"))):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)

        self.sent = []

        def send(cmd):
            self.sent.append(cmd)
            return True

        self.dispatcher = RewardDispatcher(send)
        self.camera = _FakeCamera(os.path.join(self.tmp, "camera_out"))
        self.animal = "600"
        roster = self.roster_path = os.path.join(self.tmp, "animals.json")
        with open(roster, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [
                {"id": "600", "aliases": [], "reward_ul": 70.0}]}, fh)
        # The panel rereads the roster at Start: this one, never the rig's.
        from tmaze.core.records import animals as animals_mod
        real_load = animals_mod.load_registry
        p = mock.patch.object(animals_mod, "load_registry",
                              lambda path=None: real_load(path or roster))
        p.start()
        self.addCleanup(p.stop)
        cal_path = os.path.join(self.tmp, "reward_cal.csv")
        with open(cal_path, "w", encoding="utf-8") as fh:
            fh.write(_CALIBRATION_CSV)
        reward_volume.reload_calibration(cal_path)
        self.addCleanup(reward_volume.reload_calibration,
                        reward_volume.default_calibration_path())
        self.rules = RulesControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera,
            pipeline=_FakePipeline(), send=send, dispatcher=self.dispatcher,
            animal_id=lambda: self.animal, animals_path=roster)
        self.addCleanup(self.rules.close)
        self.phase3 = _LeftoverPhase3()
        self.mode = "free"
        self.weights_asked = []
        self.asked = []

        def ask_weight(animal):
            self.weights_asked.append(animal)
            return None

        def confirm(title, message):
            self.asked.append(message)
            return True

        self.session = SessionControlView(
            self.root, camera=self.camera, phase3=self.phase3,
            send=lambda _cmd: None, recordings_root=self.recordings,
            animal_id=lambda: self.animal, ask_weight=ask_weight,
            dispatcher=self.dispatcher, rules=self.rules,
            session_mode=lambda: self.mode, confirm=confirm)
        self.addCleanup(self.session.close)

    # ------------------------------------------------------------- helpers
    def _serial(self, line):
        self.session.apply(protocol.classify(line))

    def _read_json(self, *parts):
        with open(os.path.join(self.session._session_dir, *parts),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def _manifest(self):
        return self._read_json(f"session_{self.session._session_id}.json")

    def _summary(self):
        return self._read_json(
            "summary", f"session_summary_{self.session._session_id}.json")

    def _summary_text(self):
        path = os.path.join(self.session._session_dir, "summary",
                            f"session_summary_{self.session._session_id}.txt")
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def _hand_reward(self, n=1000):
        """One Solenoid-test press (ADR-0257, 0307) and its echo."""
        self.session.operator_press(2, 1, 300, send=lambda cmd, may_send=None: may_send())
        self._serial(f"{n},REWARD,2,MANUAL,300")

    # -------------------------------------------------------------- Start
    def test_blank_id_never_records_under_the_handshake_or_unknown(self):
        self._serial("0,MODE,FREEROAM")
        self.animal = "   "
        for handshake in (None, "0,ANIMAL,RAT001"):
            if handshake:
                self._serial(handshake)
            self.session._start_session()
            self.assertFalse(self.session.is_active())
            self.assertFalse(list(Path(self.recordings).iterdir()))
            self.assertFalse(self.weights_asked)
            self.assertIn("Animal ID", self.session._status_var.get())

    def test_clearing_displayed_id_during_weight_question_cancels_start(self):
        self._serial("0,MODE,FREEROAM")
        self._serial("0,ANIMAL,600")

        def clear_id(animal):
            self.animal = ""
            return None

        self.session._ask_weight = clear_id
        self.session._start_session()
        self.assertEqual(self.animal, "")
        self.assertFalse(self.session.is_active())
        self.assertFalse(list(Path(self.recordings).iterdir()))

    def test_free_elapsed_is_shared_by_rig_and_metrics_and_freezes_at_stop(self):
        from tmaze.ui.metrics_tab import MetricsSessionStrip
        from tmaze.ui.rig_camera_layout import RigHeader

        readers = dict(session_getter=lambda: self.session, camera_getter=lambda: self.camera,
                       progress_getter=lambda: None, limit_getter=lambda: False)
        header = RigHeader(self.root, animal_getter=lambda: self.animal, **readers)
        self.addCleanup(header.close)
        strip = MetricsSessionStrip(self.root, on_rig_view=lambda: None, **readers)
        self.addCleanup(strip.close)

        def clocks():
            for view in (header, strip):
                view.refresh()
            return [v._clock.cget("text") for v in (header, strip)]

        self.assertEqual(clocks(), ["", ""])
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        start = self.session.session_timing().start_ts
        with mock.patch("time.time", return_value=start + 72):
            self.assertEqual(clocks(), ["Elapsed 1:12"] * 2)
        self.session._stop_session()
        frozen = clocks()
        self.assertTrue(frozen[0].startswith("Elapsed "))
        with mock.patch("time.time", return_value=start + 180):
            self.assertEqual(clocks(), frozen)
        self.animal = "601"
        self.assertEqual(clocks(), ["", ""])

    def test_no_camera_is_not_intentional_video_off(self):
        self._serial("0,MODE,FREEROAM")
        self.session._camera = None
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self.phase3.calls, [])
        self.assertIsNone(self.session._serial_file)
        self.assertTrue(list(Path(self.recordings).glob("*/START_FAILED.txt")))
        self.assertEqual(session_registry.scan(self.recordings), [])

    def test_free_requires_its_empty_settings_record(self):
        self._serial("0,MODE,FREEROAM")
        replace_file = os.replace

        def fail(src, dst):
            if Path(dst).name == "session_settings_used.json":
                raise PermissionError("locked")
            replace_file(src, dst)

        with mock.patch("os.replace", fail):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("session_settings_used.json", self.session._status_var.get())
        self.assertEqual(session_registry.scan(self.recordings), [])

    def test_starts_in_free_roam_with_nothing_armed(self):
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.showwarning.assert_not_called()
        self.assertEqual(self.asked, [])               # no "not armed" question
        status = self.session._status_var.get()
        self.assertNotIn("unavailable", status)
        self.assertNotIn("not armed", status)
        # Neither task tab was asked anything or tied to the recording.
        self.assertEqual(self.phase3.calls, [])
        self.assertIsNone(self.rules.current_log_path())

    def test_task_position_readout_locks_at_start(self):
        """ADR-0335: the task's position source is shown before Start and
        marked locked while the session runs."""
        self.session._task_position = lambda: "Task position: head (CoM fallback)"
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._task_position_var.get(),
                         "Task position: head (CoM fallback)")
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._task_position_var.get(),
                         "Task position: head (CoM fallback) - locked until Stop")

    def test_refused_until_the_rig_reports_free_roam(self):
        for line in (None, "0,MODE,FULLTASK"):         # unknown, then wrong
            if line:
                self._serial(line)
            self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=line)
            self.assertIn("Free Roam", self.session._status_var.get())
            self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("Free Recording", self.showwarning.call_args[0][1])
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    # ------------------------------------------- experimenter profiles
    def _assign(self, owner):
        """Save rat 600's experimenter in the roster file, as the Roster tab
        would."""
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 7, "animals": [
                {"id": "600", "aliases": [], "reward_ul": 70.0,
                 "experimenter": owner}]}, fh)

    def _owned_by(self, owner, profile=""):
        """The roster says rat 600 belongs to ``owner``; the rig was launched
        with ``profile`` (docs/decisions/0319)."""
        self._assign(owner)
        p = mock.patch("tmaze.paths.active_experimenter_profile_name",
                       return_value=profile)
        p.start()
        self.addCleanup(p.stop)
        self._serial("0,MODE,FREEROAM")

    def test_profile_uses_a_reassignment_saved_after_the_window_opened(self):
        from tmaze.core.records import animals as animals_mod
        self._owned_by("GY", profile="GY")
        self.session._animals = animals_mod.load_registry()  # as when opened
        self._assign("RJ")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("belongs to RJ", self.session._status_var.get())
        self._assign("GY")
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_reassignment_during_a_dialog_cancels_start(self):
        self._owned_by("RJ")

        def reassign_then_yes(title, message):
            self.asked.append(message)
            self._assign("GY")
            return True

        self.session._confirm = reassign_then_yes
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("experimenter changed", self.showwarning.call_args[0][1])

    def test_removal_during_a_dialog_cancels_start(self):
        self._owned_by("RJ")

        def remove_then_yes(title, message):
            with open(self.roster_path, "w", encoding="utf-8") as fh:
                json.dump({"schema_version": 7, "animals": []}, fh)
            return True

        self.session._confirm = remove_then_yes
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])

    def test_an_alias_moved_during_the_weight_question_cancels_start(self):
        """Both rats are GY's; "sample" moves from 600 to 601 while the weight
        is typed. The session must not be filed under 600 (ADR-0295)."""
        def roster(sample_on):
            with open(self.roster_path, "w", encoding="utf-8") as fh:
                json.dump({"schema_version": 7, "animals": [
                    {"id": i, "aliases": ["sample"] if i == sample_on else [],
                     "reward_ul": 70.0, "experimenter": "GY"}
                    for i in ("600", "601")]}, fh)

        roster("600")
        p = mock.patch("tmaze.paths.active_experimenter_profile_name",
                       return_value="GY")
        p.start()
        self.addCleanup(p.stop)
        self._serial("0,MODE,FREEROAM")
        self.animal = "sample"

        def move_alias(animal):
            self.weights_asked.append(animal)
            roster("601")
            return 350.0

        self.session._ask_weight = move_alias
        self.session._start_session()
        self.assertEqual(self.weights_asked, ["600"])
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("another rat", self.showwarning.call_args[0][1])

    def test_profile_refuses_another_experimenters_rat_before_any_folder(self):
        self._owned_by("RJ", profile="GY")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("belongs to RJ", self.session._status_var.get())
        self.assertEqual(self.showwarning.call_args[0][0],
                         "Session - another experimenter's rat")
        self.assertEqual(self.weights_asked, [])

    def test_profile_refuses_an_unassigned_rat(self):
        self._owned_by("", profile="GY")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("no experimenter", self.session._status_var.get())

    def test_profile_starts_its_own_rat_without_asking(self):
        self._owned_by("gy", profile="GY")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.asked, [])

    def test_profile_lets_the_dummy_animal_start(self):
        self._owned_by("RJ", profile="GY")
        self.animal = "000"
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_no_profile_asks_before_starting_someone_elses_rat(self):
        self._owned_by("RJ")
        answers = iter([False])
        self.session._confirm = lambda title, message: (
            self.asked.append(message) or next(answers))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("belongs to RJ", self.asked[0])
        self.assertIn("RJ's shortcut", self.session._status_var.get())
        self.session._confirm = lambda title, message: True
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_no_profile_and_no_experimenter_starts_as_before(self):
        self._owned_by("")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.asked, [])

    def test_weight_is_asked_as_in_the_other_modes(self):
        self.animal = "999"                            # no daily-log row
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertEqual(self.weights_asked, ["999"])

    # ------------------------------------------------------------- bundle
    def test_bundle_labels_stage_and_settings_record(self):
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertEqual(self._manifest()["session_mode"], "free")
        meta = self._read_json("config", "session_meta.json")
        self.assertEqual((meta["session_mode"], meta["stage"]), ("free", "Free"))
        record = self._read_json("config", "session_settings_used.json")
        self.assertEqual(
            (record["session_mode"], record["stage"], record["task_label"],
             record["settings_from"], record["settings"]),
            ("free", "Free", "free recording", "files", []))
        provenance = self._manifest()["provenance"]
        for key in ("rules", "cue_mapping", "session_cap", "reward_policy"):
            self.assertNotIn(key, provenance)

    def test_valve_liquids_are_recorded_and_locked(self):
        """docs/decisions/0306: a Free Recording records every valve's liquid
        and no task valve; the grid cannot change from Start to Stop."""
        grid = valve_liquids.default_grid("10% sucrose").with_cell("left", "R1", "water")
        liquids = self.session.reward_declaration()
        liquids.set(grid)
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(liquids.locked)
        with self.assertRaises(RuntimeError):
            liquids.set(valve_liquids.default_grid("water"))
        path = os.path.join(self.session._session_dir, "config", valve_liquids.FILENAME)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(valve_liquids.parse(fh.read()), (grid, []))
        self.assertEqual(self._manifest()["streams"][valve_liquids.STREAM_KEY],
                         f"config/{valve_liquids.FILENAME}")
        self.session._stop_session()
        self.assertFalse(liquids.locked)
        audit = bundle_audit.audit_bundle(load_inputs(self.session._session_dir))
        self.assertEqual([(i.key, i.text) for i in audit.issues], [])
        self.assertNotIn("valves", audit.not_checked)

    def test_task_tab_readout_follows_the_controller(self):
        task = TaskControlView(self.root, phase3_cls=None, rules_cls=None)
        self.addCleanup(task.close)
        task.bind_liquids(self.session.reward_declaration())
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        self.assertEqual(task.session_mode(), "free")
        self.assertEqual(task.liquids.text.get(),
                         "Manual only · center R2 10% sucrose · calibrated")
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        task.liquids.refresh()
        self.assertEqual(str(task.liquids.button["state"]), "disabled")
        self.session._stop_session()
        task.liquids.refresh()
        self.assertEqual(str(task.liquids.button["state"]), "normal")

    def test_an_undeclared_valve_gives_unknown_water_only_when_allowed(self):
        """A Free Recording is a rat recording: an uncalibrated reward valve is
        greyed out until allowed, then its water is unknown, not estimated on
        another liquid's curve (DC05c-MANUAL-LIQUID, docs/decisions/0307)."""
        self.session.reward_declaration().set(valve_liquids.ValveLiquids())
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(self.session.valve_blocked(2, 1))
        self._hand_reward(1000)
        self.assertEqual(self.session._operator_pulses, [])
        self.session.set_allow_uncalibrated(True)
        self._hand_reward(2000)
        # R1 is never calibrated: counted apart from R2's pulses, with a note.
        self.assertIn("liquid and volume unknown", self.session.operator_press(
            0, 0, 300, send=lambda cmd, may_send=None: may_send()))
        self.session._stop_session()
        summary = self._summary()
        self.assertEqual(summary["manual_water"],
                         {"ul": 0.0, "pulses": 1, "unknown_pulses": 1,
                          "other_valve_pulses": 1})
        text = self._summary_text()
        self.assertIn("1 of unknown volume", text)
        self.assertIn("plus 1 on R1/R3", text)
        notes = [n["text"] for n in summary["notes"]]
        self.assertTrue(any("R00" in t for t in notes), notes)
        audit = bundle_audit.audit_bundle(load_inputs(self.session._session_dir))
        # The first echo had no press behind it: the board fired a valve the
        # rig did not count, which the audit must show.
        self.assertEqual([i.check for i in audit.issues], ["rewards"])

    def test_hand_given_water_summary_audit_and_registry(self):
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self._hand_reward(1000)
        self._hand_reward(2000)
        self.session._stop_session()

        # Only the manual-pulse and deliveries files every bundle has
        # (ADR-0257, 0307); no task file.
        sid = self.session._session_id
        self.assertEqual(
            sorted(os.listdir(os.path.join(self.session._session_dir, "task"))),
            [f"deliveries_{sid}.csv", f"manual_pulses_{sid}.csv"])
        summary = self._summary()
        self.assertEqual(summary["schema_version"], 18)
        self.assertEqual(summary["session_mode"], "free")
        self.assertEqual(summary["scope"], session_summary.SCOPE_RULES)
        self.assertIsNone(summary["estimated_water"])
        self.assertIsNone(summary["cued_task"])
        self.assertIsNone(summary["locomotion"])
        self.assertEqual(summary["manual_water"]["pulses"], 2)
        self.assertNotIn("session_limit", summary)
        text = self._summary_text()
        self.assertIn("Free recording (no task)", text)
        self.assertIn("[2 manual pulses]", text)
        self.assertNotIn("Cued task", text)

        audit = bundle_audit.audit_bundle(load_inputs(self.session._session_dir))
        self.assertEqual([(i.key, i.text) for i in audit.issues], [])
        self.assertNotIn("rewards", audit.not_checked)

        row, _ = session_registry.bundle_row(self.session._session_dir)
        self.assertEqual(row["session_mode"], "free")
        self.assertEqual(row["stage"], "Free")
        per_pulse = reward_volume.reward_volume_ul(
            300, port="center", liquid=self.session.reward_declaration().get().center_label())
        self.assertEqual(row["manual_reward_ml"],
                         round(round(2 * per_pulse, 1) / 1000.0, 3))

    def test_a_reward_pulse_nobody_pressed_fails_the_audit(self):
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self._serial("1000,REWARD,2,MANUAL,300")       # not a counted press
        self.session._stop_session()
        audit = bundle_audit.audit_bundle(load_inputs(self.session._session_dir))
        self.assertEqual([i.check for i in audit.issues], ["rewards"])
        self.assertIn("a Free Recording runs no task", audit.issues[0].text)

    def test_mode_readout_and_stage_follow_the_selector(self):
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._mode_var.get(), "Mode: Free Recording")
        self.assertEqual(self.session._stage_var.get(), "Free")


class FreeSelectorTest(unittest.TestCase):
    """Switching to Free releases the selected preview; neither task starts."""

    class _Child:
        def __init__(self, parent, **_kw):
            import tkinter.ttk as ttk
            self.frame = ttk.Frame(parent)
            self.released = 0

        def widget(self):
            return self.frame

        def release_for_switch(self):
            self.released += 1
            return True

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)

    def test_third_entry_releases_only_the_outgoing_preview(self):
        task = TaskControlView(self.root, phase3_cls=self._Child,
                               rules_cls=self._Child)
        self.assertEqual([label for label, _ in task._panels],
                         ["Phase 3 Cued", "Rules Shaping", "Free Recording"])
        self.assertTrue(task.choose("phase3", ""))
        self.assertTrue(task.choose("free"))
        self.assertEqual(task.session_mode(), "free")
        self.assertEqual((task.phase3.released, task.rules.released), (1, 0))

    def test_free_recording_alone_when_no_controller_loaded(self):
        task = TaskControlView(self.root)
        self.assertEqual([label for label, _ in task._panels],
                         ["Free Recording"])
        self.assertEqual(list(task._selector["values"]), ["Free recording"])
        self.assertEqual(task.session_mode(), "free")
        # Still an explicit choice (ADR-0332).
        self.assertIsNotNone(task.procedure_problem())
        self.assertTrue(task.choose("free"))
        self.assertIn("Animal ID", task.procedure_problem())
        task._animal_var.set("000")
        self.assertIsNone(task.choice())
        self.assertTrue(task.choose("free"))
        self.assertIsNone(task.procedure_problem())


if __name__ == "__main__":
    unittest.main()
