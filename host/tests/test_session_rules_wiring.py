"""
test_session_rules_wiring.py - recording a Rules Shaping session (ADR-0245).

Session Start used to refuse unless Phase 3 was armed, so Phase 1 / 2 shaping
could not be recorded as a session: no bundle, the rule events in a loose file,
the reward water in no registry. This suite drives the real Tk shells
(``session_controller`` + ``rules_view`` + ``task_view``) through a Rules
Shaping session and checks the bundle with the same checker and registry
reader the rig uses.

Like ``test_session_phase3_wiring`` it needs no camera, serial link or rat (the
camera, tracker and pipeline are stubs; reward pulses are fired through the
Rules tab's own dispatch seam) but it does need a Tk display, and skips itself
without one.

Run from host/:  python -m unittest tests.test_session_rules_wiring
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
import time
import tkinter as tk
import unittest
import unittest.mock as mock
from pathlib import Path
from types import SimpleNamespace

from tmaze.core import protocol
from tmaze.core.reward import reward_volume
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.rules_engine import FireReward
from tmaze.core.session import bundle_audit, session_registry, session_start
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.ui import rules_view
from tmaze.ui.rules_view import RulesControlView
from tmaze.ui.session_controller import SessionControlView
from tmaze.ui.task_view import TaskControlView

# The three shaping profiles, as host/rules.json names them. Phase 1's rule has
# the live "non-stem reward probability"; 2a's and 2b's do not.
_RULE = {"template": "well_reward_with_excursion", "enabled": True,
         "port": 2, "pulse_ms": 300, "max_topups": 1, "lick_debounce_ms": 150,
         "topup_cooldown_ms": 500, "min_confidence": 0.5}
_RULES_JSON = {
    "version": 2,
    "active_profile": "phase2a",
    "defaults": {"min_confidence": 0.5, "topup_cooldown_ms": 500,
                 "rearm_refractory_ms": 5000, "global_min_interval_ms": 500},
    "profiles": {
        "phase1": {
            "label": "Phase 1 - well + explore (choice credit)",
            "rules": [dict(_RULE, id="p1_well_choice", credential="choice",
                           nonstem_reward_prob=0.4, prime_on="well_arrival")]},
        "phase2a": {
            "label": "Phase 2a - stem-gated choice (prime at choice)",
            "rules": [dict(_RULE, id="p2a_well_stem",
                           credential="choice_via_stem", prime_on="credential")]},
    },
}


class _FakeTracker:
    def get_landmarks(self):
        return []

    def snapshot_result(self):
        return None


class _FakePipeline:
    """The MazeStatePipeline seam the Rules tab needs (ADR-0043)."""
    zone_map = None
    fast_params = SimpleNamespace(min_dwell_ticks=1)

    def subscribe_fast(self, callback):
        pass

    def unsubscribe_fast(self, callback):
        pass

    def zones_valid(self):
        return True


class _FakeCamera:
    """Reports a video path but writes no file, so the bundle checker's only
    findings on a good bundle are the missing video and sidecar."""

    def __init__(self, out_dir):
        self._out_dir = out_dir
        self._path = None

    def tracking_enabled(self):
        return True

    def get_output_dir(self):
        return self._out_dir

    def get_latest_frame(self):
        return None

    def start_recording(self, session_id, out_dir=None, session_t0=None,
                        animal=None):
        self._path = os.path.join(out_dir, f"{session_id}.mkv")
        return True

    def current_recording_path(self):
        return self._path

    def stop_recording(self):
        pass


class _LeftoverPhase3:
    """A DISARMED Phase 3 tab still holding an earlier run (stats, cap, water
    target, a changed file). A Rules Shaping session must use none of it; every
    call a session could make is recorded."""

    def __init__(self):
        self.calls = []

    def is_armed(self):
        return False

    def _used(self, name, value=None):
        self.calls.append(name)
        return value

    def files_changed_since_arm(self):
        return self._used("files_changed_since_arm", ["phase3.json"])

    def set_session_context(self, *args, **kwargs):
        return self._used("set_session_context")

    def resolved_cue_mapping(self):
        return self._used("resolved_cue_mapping", {"stale": True})

    def resolved_session_cap(self):
        return self._used("resolved_session_cap", {"stale": True})

    def resolved_reward_policy(self):
        return self._used("resolved_reward_policy", {"stale": True})

    def archived_config(self):
        return self._used("archived_config", {"stale": True})

    def published_state(self):
        return self._used("published_state")

    def cap_reached(self):
        return self._used("cap_reached", {"reason": "trials"})

    def water_target(self):
        return self._used("water_target", {"stale": True})

    def reward_port(self):
        return self._used("reward_port", 0)

    def current_log_path(self):
        return self._used("current_log_path")

    def current_excursion_path(self):
        return self._used("current_excursion_path")


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:                # no display (headless CI)
        raise unittest.SkipTest(f"Tk unavailable: {exc}")
    root.withdraw()
    return root


def _stub_dialogs(case):
    """No blocking popups in an unattended run (as in the Phase 3 suite)."""
    for name in ("showwarning", "showerror", "showinfo"):
        p = mock.patch(f"tkinter.messagebox.{name}")
        case.addCleanup(p.stop)
        setattr(case, name, p.start())


class SessionRulesWiringTest(unittest.TestCase):
    """Start -> rule rewards -> Stop in Rules Shaping mode, and what the
    bundle then holds."""

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.recordings = tempfile.mkdtemp(prefix="test_rules_wiring_rec_")
        self.addCleanup(shutil.rmtree, self.recordings, ignore_errors=True)
        self.tmp = tempfile.mkdtemp(prefix="test_rules_wiring_cfg_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

        # The Rules tab reads its config at construction: give it a test
        # rules.json and no scale file, never the rig's own.
        rules_path = os.path.join(self.tmp, "rules.json")
        with open(rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        # Start remembers trainer / reward type in rig_prefs.json and reads the
        # committed session_meta.json defaults (ADR-0243): temp paths for both.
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

        # Every reward command the host sends, and a dispatcher whose clock
        # jumps 1 s per look so the 500 ms rate backstop never suppresses.
        self.sent = []
        self._clock = 0.0

        def send(cmd):
            self.sent.append(cmd)
            return True

        def clock():
            self._clock += 1.0
            return self._clock

        self.dispatcher = RewardDispatcher(send, clock=clock)
        self.camera = _FakeCamera(os.path.join(self.tmp, "camera_out"))
        self.rules = RulesControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera,
            pipeline=_FakePipeline(), send=send, dispatcher=self.dispatcher)
        self.addCleanup(self.rules.close)
        self.phase3 = _LeftoverPhase3()
        self.mode = "rules"                  # the Task tab's selector
        self.answers = []                    # what the not-armed prompt returns
        self.asked = []

        def confirm(title, message):
            self.asked.append(message)
            return self.answers.pop(0)

        self.session = SessionControlView(
            self.root, camera=self.camera, phase3=self.phase3,
            send=lambda _cmd: None, recordings_root=self.recordings,
            animal_id=lambda: "600", ask_weight=lambda _animal: None,
            dispatcher=self.dispatcher, rules=self.rules,
            session_mode=lambda: self.mode, confirm=confirm)
        self.addCleanup(self.session.close)

    # ------------------------------------------------------------- helpers
    def _serial(self, line):
        """One firmware line arriving at the Session panel."""
        self.session.apply(protocol.classify(line))

    def _ready(self, armed=True):
        """What the operator does before Start: Free Roam, then arm the rules."""
        self._serial("0,MODE,FREEROAM")
        self.rules._enable_var.set(armed)

    def _rule_reward(self, ms=300, port=2):
        """One rule-fired reward, through the seam the actuation thread uses,
        plus the firmware's echo of the pulse on the serial stream."""
        before = len(self.sent)
        self.rules._dispatch_reward(FireReward(port, ms, "p2a_well_stem", "prime"))
        self.assertEqual(len(self.sent), before + 1)
        self._serial(f"{1000 + before},REWARD,{port},MANUAL,{ms}")

    def _read_json(self, *parts):
        with open(os.path.join(self.session._session_dir, *parts),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def _manifest(self):
        return self._read_json(f"session_{self.session._session_id}.json")

    def _summary(self):
        return self._read_json(
            "summary", f"session_summary_{self.session._session_id}.json")

    def _rules_csv(self):
        path = os.path.join(self.session._session_dir, "task",
                            f"rules_{self.session._session_id}.csv")
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.reader(fh))

    def _audit(self):
        return bundle_audit.audit_bundle(load_inputs(self.session._session_dir))

    def _issue_keys(self, audit):
        sid = self.session._session_id
        return {i.key.replace(f":{sid}:", ":") for i in audit.issues}

    # The fake camera writes no file; nothing else may be reported.
    _CAMERA_ONLY = {"files:missing:camera_video", "files:missing:camera_sidecar"}

    # ---------------------------------------------------------- Start rules
    def test_free_roam_tokens_match_the_rules_gate(self):
        self.assertEqual(session_start.FREEROAM_TOKENS,
                         rules_view.FREEROAM_TOKENS)

    def test_rules_session_starts_without_phase3_armed(self):
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.asked, [])               # armed: no question
        self.showwarning.assert_not_called()

    def test_phase3_mode_still_requires_phase3_armed(self):
        self.mode = "phase3"
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("arm Phase 3 first", self.session._status_var.get())
        self.assertEqual(os.listdir(self.recordings), [])

    def test_start_refused_until_the_rig_reports_free_roam(self):
        self.rules._enable_var.set(True)
        for line in (None, "0,MODE,FULLTASK"):         # unknown, then wrong
            if line:
                self._serial(line)
            self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=line)
            self.assertIn("Free Roam", self.session._status_var.get())
            self.assertEqual(os.listdir(self.recordings), [])   # nothing made
        self.assertEqual(self.showwarning.call_count, 2)
        self._serial("0,MODE,FREEROAM")
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_not_armed_and_answer_no_starts_nothing(self):
        self._ready(armed=False)
        self.answers = [False]
        self.session._start_session()
        self.assertEqual(len(self.asked), 1)
        self.assertIn("Rules are not armed - start anyway?", self.asked[0])
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.session._manifest)
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("rules not armed", self.session._status_var.get())

    def test_not_armed_and_answer_yes_starts_and_records_it(self):
        self._ready(armed=False)
        self.answers = [True]
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIn("rules not armed", self.session._status_var.get())
        self.assertIs(self._manifest()["provenance"]["rules"]["armed"], False)

    # ------------------------------------------------------ what the bundle holds
    def test_bundle_is_labelled_rules_with_the_profile_stage(self):
        self._ready()
        self.session._start_session()
        sid = self.session._session_id
        manifest = self._manifest()
        meta = self._read_json("config", "session_meta.json")
        self.assertEqual(manifest["session_mode"], "rules")
        self.assertEqual(meta["session_mode"], "rules")
        self.assertEqual(meta["stage"], "Phase 2a")
        self.assertEqual(meta["stage_source"], "auto")
        # The rule-event file is in task/ and listed, from the moment of Start.
        task = os.path.join(self.session._session_dir, "task")
        self.assertEqual(os.listdir(task), [f"rules_{sid}.csv"])
        self.assertEqual(manifest["streams"]["rules_task"],
                         os.path.join(task, f"rules_{sid}.csv"))
        self.assertNotIn("phase3_task", manifest["streams"])
        self.assertEqual(self.rules._log_status_text, f"log: rules_{sid}.csv")

    def test_manifest_records_the_rules_settings_in_force(self):
        # Phase 1 picked in the tab's Phase dropdown: rules.json (and so the
        # bundle's copy of it) still says phase2a.
        self.rules._profile_var.set("Phase 1 - well + explore (choice credit)")
        self.rules._on_profile_change()
        self._ready()
        self.session._start_session()
        self.assertEqual(self._manifest()["provenance"]["rules"], {
            "profile": "phase1",
            "label": "Phase 1 - well + explore (choice credit)",
            "nonstem_reward_prob": 0.4,        # what the engine is running
            "armed": True})
        self.assertEqual(
            self._read_json("config", "session_meta.json")["stage"], "Phase 1")
        with open(os.path.join(self.session._session_dir, "config",
                               "rules.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["active_profile"], "phase2a")

    def test_profile_without_a_choice_rule_has_no_nonstem_probability(self):
        self._ready()
        self.session._start_session()
        rules = self._manifest()["provenance"]["rules"]
        self.assertEqual(rules["profile"], "phase2a")
        self.assertIsNone(rules["nonstem_reward_prob"])

    def test_typed_stage_override_still_wins(self):
        self._ready()
        self.session._stage_override_var.set("Habituation")
        self.session._start_session()
        meta = self._read_json("config", "session_meta.json")
        self.assertEqual((meta["stage"], meta["stage_source"]),
                         ("Habituation", "override"))

    def test_nothing_of_phase3_reaches_a_rules_bundle(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.session._update_cap_alert()
        self.assertIsNone(self.session._current_trial_index())
        self.session._stop_session()
        self.assertEqual(self.phase3.calls, [])
        prov = self._manifest()["provenance"]
        for key in ("cue_mapping", "session_cap", "reward_policy"):
            self.assertNotIn(key, prov)
        summary = self._summary()
        self.assertEqual(summary["session_mode"], "rules")
        for key in ("cued_task", "locomotion", "session_cap", "water_target",
                    "pre_start_trials", "seed"):
            self.assertIsNone(summary[key], msg=key)
        self.assertEqual(summary["task_params"], {})
        self.assertEqual(summary["reward_port"], "center")

    # ------------------------------------------------------------ reward water
    def test_only_pulses_between_start_and_stop_are_counted(self):
        self._ready()
        self._rule_reward()                            # before Start
        self.session._start_session()
        self._rule_reward()
        self._rule_reward()
        self.session._stop_session()
        self._rule_reward()                            # after Stop
        water = self._summary()["estimated_water"]
        self.assertEqual(water["pulses"], 2)
        self.assertEqual(water["by_ms"], {"300": 2})
        liquid = self.session._reward_type_var.get()
        self.assertAlmostEqual(water["ul"], round(2 * reward_volume.reward_volume_ul(
            300, port="center", liquid=liquid), 1))
        # The session's file holds its two rewards; the others went to loose
        # track_logs files outside the bundle, as before this change.
        rows = self._rules_csv()
        self.assertEqual(rows[0][:4], ["idx", "host_unix_s", "firmware_mode",
                                       "event"])
        self.assertEqual([r[3] for r in rows[1:]], ["prime", "prime"])
        loose = os.path.join(self.camera.get_output_dir(), "track_logs")
        self.assertEqual(os.path.dirname(self.rules.current_log_path()), loose)

    def test_suppressed_and_failed_pulses_are_not_counted(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        # The rate backstop drops this one (no clock advance)...
        self.dispatcher._clock = lambda: self._clock
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "topup"))
        # ...and this one never reaches the wire.
        self._clock += 5.0
        self.dispatcher._send = lambda _cmd: False
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "prime"))
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
        self.assertEqual([r[3] for r in self._rules_csv()[1:]],
                         ["prime", "suppressed", "suppressed"])

    def test_session_with_no_rule_reward_reports_zero(self):
        self._ready()
        self.session._start_session()
        self._serial("5000,S,0,1")                     # some serial traffic
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)
        self.assertEqual(len(self._rules_csv()), 1)    # the header row only
        audit = self._audit()
        self.assertLessEqual(self._issue_keys(audit), self._CAMERA_ONLY)
        self.assertNotIn("rewards", audit.not_checked)

    def test_finished_bundle_passes_the_checker_and_fills_the_registry(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self._rule_reward()
        # One hand-given pulse from the Solenoid-test button, and its echo.
        self.session.note_operator_reward(300, port=2)
        self._serial("2000,REWARD,2,MANUAL,300")
        self.session._stop_session()

        audit = self._audit()
        self.assertLessEqual(self._issue_keys(audit), self._CAMERA_ONLY)
        self.assertNotIn("rewards", audit.not_checked)      # the check ran

        row, _tags = session_registry.bundle_row(self.session._session_dir)
        per_pulse = reward_volume.reward_volume_ul(
            300, port="center", liquid=self.session._reward_type_var.get())
        self.assertEqual(row["session_mode"], "rules")
        self.assertEqual(row["stage"], "Phase 2a")
        self.assertEqual(row["task_reward_ml"],
                         round(round(2 * per_pulse, 1) / 1000.0, 3))
        self.assertEqual(row["manual_reward_ml"],
                         round(round(per_pulse, 1) / 1000.0, 3))
        self.assertGreater(row["task_reward_ml"], 0)

    def test_checker_catches_a_pulse_the_summary_did_not_count(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self._serial("3000,REWARD,2,MANUAL,300")       # a pulse from nowhere
        self.session._stop_session()
        self.assertIn("rewards:serial_vs_expected",
                      self._issue_keys(self._audit()))

    # --------------------------------------------------------- mode + readout
    def test_mode_is_fixed_from_start_to_stop(self):
        self._ready()
        self.session._start_session()
        self.mode = "phase3"                           # selector moved (it can't)
        self.assertEqual(self.session._display_mode(), "rules")
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(self._summary()["session_mode"], "rules")
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_readout_follows_the_selector_and_the_profile(self):
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._mode_var.get(), "Mode: Rules Shaping")
        self.assertEqual(self.session._stage_var.get(), "Phase 2a")
        self.rules._active_profile = "phase1"
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._stage_var.get(), "Phase 1")
        self.mode = "phase3"
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._mode_var.get(), "Mode: Phase 3 Cued")
        self.assertEqual(self.session._stage_var.get(), "Phase 3")

    def test_stage_shown_does_not_move_during_a_session(self):
        self._ready()
        self.session._start_session()
        self.rules._active_profile = "phase1"          # switched mid-session
        self.session._refresh_mode_readout()
        self.assertEqual(self.session._stage_var.get(), "Phase 2a")

    def test_next_session_gets_its_own_file_and_count(self):
        self._ready()
        self.session._start_session()
        first = self.session._session_dir
        self._rule_reward()
        self.session._stop_session()
        # A later second, so the two sessions get different ids.
        real = time.strftime

        def later(fmt, *args):
            return ("20990101_000000" if fmt == "%Y%m%d_%H%M%S"
                    else real(fmt, *args))

        with mock.patch("time.strftime", side_effect=later):
            self.session._start_session()
        self.assertNotEqual(self.session._session_dir, first)
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)
        self.assertEqual(len(self._rules_csv()), 1)


class _Child:
    """A stand-in task controller for the Task tab."""

    def __init__(self, parent, **_kwargs):
        self._frame = tk.Frame(parent)
        self.disarmed = 0

    def widget(self):
        return self._frame

    def apply(self, info):
        pass

    def disarm(self):
        self.disarmed += 1


class TaskSelectorTest(unittest.TestCase):
    """The Task tab's Controller selector is the session mode, and is locked
    while a session records (ADR-0245)."""

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.recording = False
        self.task = TaskControlView(
            self.root, phase3_cls=_Child, rules_cls=_Child,
            session_active=lambda: self.recording)

    def _pick(self, label):
        self.task._selector_var.set(label)
        self.task._on_select()

    def test_labels_and_modes(self):
        self.assertEqual([label for label, _ in self.task._panels],
                         ["Phase 3 Cued", "Rules Shaping"])
        self.assertEqual(self.task.session_mode(), "phase3")
        self._pick("Rules Shaping")
        self.assertEqual(self.task.session_mode(), "rules")
        self.assertEqual(self.task.phase3.disarmed, 1)

    def test_cannot_change_while_a_session_records(self):
        self._pick("Rules Shaping")
        before = self.task.rules.disarmed
        self.recording = True
        self._pick("Phase 3 Cued")
        self.assertEqual(self.task.session_mode(), "rules")
        self.assertEqual(self.task._selector_var.get(), "Rules Shaping")
        self.assertEqual(self.task.rules.disarmed, before)  # not disarmed
        self.showinfo.assert_called_once()
        self.assertIn("Stop the session first", self.showinfo.call_args[0][1])
        # Re-picking the current one is not a change and shows nothing more.
        self._pick("Rules Shaping")
        self.showinfo.assert_called_once()
        self.recording = False
        self._pick("Phase 3 Cued")
        self.assertEqual(self.task.session_mode(), "phase3")
        self.assertEqual(self.task.rules.disarmed, before + 1)

    def test_no_getter_never_locks(self):
        task = TaskControlView(self.root, phase3_cls=_Child, rules_cls=_Child)
        task._selector_var.set("Rules Shaping")
        task._on_select()
        self.assertEqual(task.session_mode(), "rules")


if __name__ == "__main__":
    unittest.main()
