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
import gc
import json
import os
import shutil
import tempfile
import threading
import time
import tkinter as tk
import unittest
import unittest.mock as mock
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from tests.test_session_day import at_second, contents, delayed_departure, send_frames, tracked
from tmaze.core import protocol
from tmaze.core import rules_defaults, runtime_errors, task_gate
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.reward import reward_volume, shaping_limit
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.rules_engine import FireReward, Scale
from tmaze.core.session import (
    bundle_audit, session_meta, session_notes, session_registry,
    session_start, task_interface, task_summary)
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.io.rig_io import RigClient
from tmaze.ui import experiment_control, rules_view
from tmaze.ui.rules_view import RulesControlView
from tmaze.ui.session_controller import SessionControlView
from tmaze.ui.task_view import TaskControlView

# The three shaping profiles, as host/rules.json names them. Phase 1's rule has
# the live "non-stem reward probability"; 2a's and 2b's do not.
_RULE = {"template": "well_reward_with_excursion", "enabled": True,
         "reward_ul": 55.666666666666664,  # measured 300 ms in this fixture
         "port": 2, "pulse_ms": 300, "max_topups": 1, "lick_debounce_ms": 150,
         "topup_cooldown_ms": 500}
_RULES_JSON = {
    "version": 2,
    "active_profile": "phase2a",
    "defaults": {"min_confidence": 0.5, "topup_cooldown_ms": 500,
                 "rearm_refractory_ms": 5000, "global_min_interval_ms": 500},
    "profiles": {
        "phase1": {
            "reward_liquid": "sucrose_10pct",
            "label": "Phase 1 - well + explore (choice credit)",
            "rules": [dict(_RULE, id="p1_well_choice", credential="choice",
                           nonstem_reward_prob=0.4, prime_on="well_arrival")]},
        "phase2a": {
            "reward_liquid": "sucrose_10pct",
            "label": "Phase 2a - stem-gated choice (prime at choice)",
            "rules": [dict(_RULE, id="p2a_well_stem",
                           credential="choice_via_stem", prime_on="credential")]},
    },
}


# A reward calibration in the real file's layout: the measured central 10%
# sucrose points either side of 70 uL, and the unmeasured water seed row.
_CALIBRATION_CSV = (
    "# schema_version=1\n"
    "port,liquid,pulse_ms,volume_ul,n_pulses,measured_ul,date,operator,notes\n"
    "center,sucrose_10pct,300,55.666666666666664,10,556.6666666666666,"
    "2026-08-11,RJ,\n"
    "center,sucrose_10pct,400,77.66666666666667,10,776.6666666666666,"
    "2026-08-11,RJ,\n"
    "center,water,300,60,0,0,2026-06-30,,seed\n")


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
    """Writes the two files a recording leaves in ``video/``, so the bundle
    checker has nothing to excuse on a good bundle: a frame-time file
    ("sidecar") in the real layout, with one frame at Start and one at Stop,
    and a stand-in video file. The checker looks at the sidecar's contents but
    only at the video's existence and size (it never decodes it), so the video
    here is a few placeholder bytes, not a playable file."""

    def __init__(self, out_dir):
        self._out_dir = out_dir
        self._path = None
        self._recording = False
        self._frames = 0
        # Also write the files the real camera leaves beside the video: the
        # background image and DLC head file at Start, the stats at close.
        self.companions = False

    def _sidecar_row(self):
        with open(os.path.splitext(self._path)[0] + ".csv", "a",
                  encoding="utf-8") as fh:
            fh.write(f"{self._frames},{time.time():.3f},\n")
        self._frames += 1

    def tracking_enabled(self):
        return True

    def get_output_dir(self):
        return self._out_dir

    def get_latest_frame(self):
        return None

    def start_recording(self, session_id, out_dir=None, session_t0=None,
                        animal=None):
        self._path = os.path.join(out_dir, f"{session_id}.mkv")
        self._recording = True
        self._frames = 0
        with open(self._path, "wb") as fh:
            fh.write(b"placeholder: not a real video\n")
        with open(os.path.splitext(self._path)[0] + ".csv", "w",
                  encoding="utf-8") as fh:
            fh.write(f"# animal: {animal}\n# session_id: {session_id}\n"
                     "frame_idx,host_unix_s,cam_timestamp\n")
        self._sidecar_row()
        if self.companions:
            base = os.path.splitext(self._path)[0]
            for suffix, text in (("_background.png", "placeholder image\n"),
                                 ("_dlc_head.csv", "# session_id: x\ncam_block_id\n")):
                with open(base + suffix, "w", encoding="utf-8") as fh:
                    fh.write(text)
        return True

    def current_recording_path(self):
        # Like CameraView: no path once Stop is pressed, before the files close.
        return self._path if self._recording else None

    def stop_recording(self):
        self._recording = False
        self._sidecar_row()
        if self.companions:
            with open(os.path.splitext(self._path)[0] + "_camera_stats.json", "w",
                      encoding="utf-8") as fh:
                json.dump({"counters_this_recording": {"saved": self._frames}}, fh)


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

    def armed_animal(self):
        return self._used("armed_animal", "601")

    def set_session_context(self, *args, **kwargs):
        return self._used("set_session_context")

    def resolved_cue_mapping(self):
        return self._used("resolved_cue_mapping", {"stale": True})

    def resolved_session_cap(self):
        return self._used("resolved_session_cap", {"stale": True})

    def resolved_reward_policy(self):
        return self._used("resolved_reward_policy", {"stale": True})

    def loaded_config(self):
        return self._used("loaded_config", b'{"stale": true}')

    def settings_used(self):
        return self._used("settings_used", {
            "settings_from": "files",
            "settings": [{"setting": "stale", "value": True,
                          "source": "tab"}]})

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

    # The task interface (ADR-0265), answered from the recorded calls above
    # as the real tab does.
    mode = session_meta.MODE_PHASE3

    def armed_registry(self):
        return None

    def start_checks(self):
        return task_interface.StartChecks(
            files_changed=list(self.files_changed_since_arm()))

    def withdraw_permission(self, cutoff):
        pass

    def finish_pending(self):
        return True

    def on_stop(self):
        return None

    def after_stop(self):
        self.set_session_context()

    def stream_paths(self):
        return {"phase3_task": self.current_log_path(),
                "phase3_excursions": self.current_excursion_path()}

    def manifest_provenance(self):
        return {"cue_mapping": self.resolved_cue_mapping(),
                "session_cap": self.resolved_session_cap(),
                "reward_policy": self.resolved_reward_policy()}

    def config_copy(self):
        return ("phase3.json", self.loaded_config())

    def config_files(self):
        return {}

    def stage_label(self):
        return "Phase 3"

    def current_trial_index(self):
        self.published_state()
        return None

    def limit_reached(self):
        return self.cap_reached()

    def pre_start_rewards(self):
        return []

    def summary_inputs(self, ctx):
        return task_summary.phase3_summary_kwargs(
            snapshot=self.published_state(), t0_iso=ctx.t0_iso,
            locomotor=ctx.locomotor(),
            params=task_summary.task_params_from_bundle(ctx.session_dir),
            reward_port=self.reward_port(),
            session_cap=self.resolved_session_cap(),
            water_target=self.water_target())

    def set_intervention_sink(self, cb):
        return None


class _PausingLock:
    """A lock that sleeps for a moment each time it is released, giving any
    other thread waiting on it a turn (see ``_start_firing_thread``)."""

    def __init__(self):
        self._lock = threading.Lock()

    def __enter__(self):
        self._lock.acquire()
        return self

    def __exit__(self, *_exc):
        self._lock.release()
        time.sleep(0.0005)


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
    # Save lists its changes and asks first (docs/decisions/0281): OK.
    p = mock.patch("tkinter.messagebox.askokcancel", return_value=True)
    case.addCleanup(p.stop)
    case.askokcancel = p.start()


class SessionRulesWiringTest(unittest.TestCase):
    """Start -> rule rewards -> Stop in Rules Shaping mode, and what the
    bundle then holds."""

    def setUp(self):
        gc.collect()  # Free earlier Tk variables here, not on the Rules worker.
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.recordings = tempfile.mkdtemp(prefix="test_rules_wiring_rec_")
        self.addCleanup(shutil.rmtree, self.recordings, ignore_errors=True)
        self.tmp = tempfile.mkdtemp(prefix="test_rules_wiring_cfg_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

        # The Rules tab reads its config at construction: give it a test
        # rules.json and no scale file, never the rig's own.
        rules_path = self.rules_path = os.path.join(self.tmp, "rules.json")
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
        # One Animal ID box shared by the Session panel and the Rules tab, as
        # the Task tab wires it; a test roster and calibration table, never the
        # records or the rig's own (docs/decisions/0263).
        self.animal = "600"
        self.roster_path = os.path.join(self.tmp, "animals.json")
        self._write_roster({"600": None})
        cal_path = self.cal_path = os.path.join(self.tmp, "reward_calibration.csv")
        with open(cal_path, "w", encoding="utf-8") as fh:
            fh.write(_CALIBRATION_CSV)
        reward_volume.reload_calibration(cal_path)
        self.addCleanup(reward_volume.reload_calibration,
                        reward_volume.default_calibration_path())
        self.rules = RulesControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera,
            pipeline=_FakePipeline(), send=send, dispatcher=self.dispatcher,
            animal_id=lambda: self.animal, animals_path=self.roster_path)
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
            animal_id=lambda: self.animal, ask_weight=lambda _animal: None,
            dispatcher=self.dispatcher, rules=self.rules,
            session_mode=lambda: self.mode, confirm=confirm)
        self.addCleanup(self.session.close)
        self.rules.bind_liquid(self.session.reward_declaration())
        self.session._reward_type_var.set("10% sucrose")

    # ------------------------------------------------------------- helpers
    def _serial(self, line):
        """One firmware line arriving at the Session panel."""
        self.session.apply(protocol.classify(line))

    def _ready(self, armed=True):
        """What the operator does before Start: Free Roam, then arm the rules
        (ticking the box runs the arm step, which sizes the reward)."""
        self._serial("0,MODE,FREEROAM")
        self.rules._enable_var.set(armed)
        if armed:
            self.rules._on_enable()

    def _rearm(self):
        """The operator unticks and re-ticks "Arm rules" (two clicks)."""
        self.rules._enable_var.set(False)
        self.rules._on_enable()
        self.rules._enable_var.set(True)
        self.rules._on_enable()

    def _write_roster(self, reward_ul_by_rat):
        """The test animals.json: ``{rat id: reward_ul or None}``."""
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [
                {"id": rat, "aliases": [], "reward_ul": ul}
                for rat, ul in reward_ul_by_rat.items()]}, fh)

    def _rule_reward(self, ms=300, port=2, reason="prime"):
        """One rule-fired reward, through the seam the actuation thread uses,
        plus the firmware's echo of the pulse on the serial stream."""
        before = len(self.sent)
        self.rules._dispatch_reward(FireReward(port, ms, "p2a_well_stem", reason))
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

    def _assert_clean_audit(self):
        """The bundle checker reports nothing at all, and did run the reward
        and video checks (rather than skipping them)."""
        audit = self._audit()
        self.assertEqual([(i.key, i.text) for i in audit.issues], [])
        self.assertNotIn("rewards", audit.not_checked)
        self.assertNotIn("video", audit.not_checked)

    def _auto_notes(self, tag):
        return [e for e in self.session._notelog.entries() if e.tag == tag]

    def _phase3_selected_and_armed(self):
        """The selector on Phase 3 Cued, with the Phase 3 stand-in armed and
        its config file unchanged since arming."""
        self.mode = "phase3"
        self.phase3.is_armed = lambda: True
        self.phase3.files_changed_since_arm = lambda: []
        self.phase3.armed_animal = lambda: "600"

    def _pick_profile(self, label):
        """The operator picks a phase in the Rules tab's Phase dropdown."""
        key = next(k for k, p in self.rules._profiles.items() if p.get("label") == label)
        self.rules._profile_cmb.current(self.rules._profile_keys.index(key))
        self.rules._on_profile_change()

    _PHASE1_LABEL = "Phase 1 - well + explore (choice credit)"

    # ---------------------------------------------------------- Start rules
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
        self.rules._on_enable()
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

    def test_mode_during_incomplete_stop_protects_both_next_starts(self):
        self._ready()
        with at_second("20261214_110000"):
            self.session._start_session()
        with mock.patch.object(self.rules, "finish_pending", return_value=False):
            self.session._stop_session()
        cutoff = self.session._stopping_at
        changed = replace(protocol.classify("5,MODE,FULLTASK"),
                          recv_mono=cutoff["mono"] + 0.01)
        self.rules.apply(changed)
        self.session.apply(changed)
        self.session._stop_session()
        self.assertFalse(self.session.is_active())
        serial = next(Path(self.session._session_dir, "serial").glob("*"))
        self.assertNotIn(b"FULLTASK", serial.read_bytes())
        for self.mode in ("free", "rules"):
            with self.subTest(mode=self.mode), at_second("20261214_110001"):
                if self.mode == "rules":
                    self._rearm()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertIn("Free Roam", self.session._status_var.get())

    # ------------------------------------- reward sized at arm (ADR-0263)
    def _set_profile_reward_ul(self, ul):
        """The loaded profile's rules give ``reward_ul`` (as host/rules.json
        now does), then the engine is rebuilt as a Reload would."""
        config = json.loads(json.dumps(self.rules._config))
        for rule in self.rules._active_rule_dicts(config):
            rule["reward_ul"] = ul
        self._write_rules(config)

    def _armed_widths(self):
        return [r.pulse_ms for r in self.rules._engine.rules]

    def test_conflicting_roster_refused_then_matching_protocol_runs(self):
        self._write_roster({"600": 70.0})
        self._set_profile_reward_ul(50.0)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("Roster reward differs", self.rules._reward_var.get())
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.assertEqual(self._armed_widths(), [365])
        line = self.rules._reward_var.get()
        self.assertIn("Reward 70 uL = 365 ms", line)
        # 300 ms is the rule type's own width, not typed (docs/decisions/0282).
        self.assertNotIn("ignored", line)
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")), "")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual((reward["reward_ul"], reward["pulse_ms"],
                          reward["source"], reward["animal"]),
                         (70.0, 365, "reward_calibration.csv", "600"))

    def test_the_dummy_rat_gets_the_profile_volume(self):
        self.animal = "000"
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.assertEqual(self._armed_widths(), [365])
        self.assertEqual(self.rules.armed_animal(), "000")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._manifest()["animal"], "000")

    def test_a_liquid_without_a_curve_unticks_arm(self):
        self._set_profile_reward_ul(70.0)
        self.session._reward_type_var.set("water")
        self._ready()
        self.assertFalse(self.rules._enable_var.get())
        self.showerror.assert_called_once()
        self.assertIn("Expected sucrose_10pct", self.showerror.call_args[0][1])
        self.assertIsNone(self.rules.armed_animal())
        self.assertIn("Reward not sized", self.rules._reward_var.get())
        # Ticked again without the arm step (a profile rebuild clears the
        # sizing the same way), the gate stays shut.
        self.rules._enable_var.set(True)
        self.assertIn("gated: reward not sized", self.rules._gate_reason())

    def test_start_for_another_rat_is_refused(self):
        self._write_roster({"600": None, "601": None})
        self._ready()
        self.animal = "601"                            # box changed after arm
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("rules armed for 600 - re-arm for 601",
                      self.session._status_var.get())
        self.assertEqual(os.listdir(self.recordings), [])
        self._rearm()                                  # the operator re-arms
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._manifest()["provenance"]["rules"]["rewards"][0]
                         ["reward_ul"], _RULE["reward_ul"])

    def test_a_roster_saved_after_arm_blocks_start(self):
        self._ready()
        time.sleep(0.02)
        self._write_roster({"600": None, "601": None})
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("animals.json changed since the rules were armed",
                      self.session._status_var.get())
        self._rearm()
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_a_calibration_saved_after_arm_blocks_start(self):
        self._ready()
        time.sleep(0.02)
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            fh.write("center,sucrose_10pct,500,99,10,990,2026-12-09,RJ,\n")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_calibration.csv changed since the rules were "
                      "armed", self.session._status_var.get())

    def test_start_checks_calibration_bytes_even_when_file_time_is_unchanged(self):
        self._ready()
        path = Path(self.cal_path)
        before = path.stat()
        path.write_bytes(path.read_bytes().replace(b"300,55.", b"200,55."))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertFalse(self.rules.is_armed())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertEqual(dict(self.rules._shown.proposed.inputs)[path.name], path.read_bytes())
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.assertEqual(self._armed_widths(), [200])
        self.assertEqual(self._used_rows()["rules.p2a_well_stem.pulse_ms"]["value"], 200)

    def test_alias_loss_during_incomplete_shaping_edit_discards_the_draft(self):
        def assign(alias):
            path = Path(self.roster_path)
            stamp = path.stat().st_mtime_ns + 1_000_000_000
            path.write_text(json.dumps({"schema_version": 5, "animals": [
                {"id": "600", "aliases": ["pilot"] if alias else []}]}), encoding="utf-8")
            os.utime(path, ns=(stamp, stamp))

        self.animal = "pilot"
        assign(True)
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._editor_vars()["max_topups"].set("")
        self.assertIsNone(self.rules._shown)
        assign(False)
        self.rules._poll()
        self.assertIsNone(self.rules._editing)
        assign(True)
        self.rules._poll()
        self.assertEqual(self.rules._shown.proposed.values()["edits"], {})
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._armed_widths(), [300])
        self.assertEqual(self._read_json("config", "session_settings_used.json")["edits"], {})

    def test_reviewing_the_liquid_keeps_the_shaping_reward_edit(self):
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._ready()
        reward = self.session._reward_type_var
        reward.set("10% sucrose")
        self.assertFalse(self.rules.is_armed())
        self.assertTrue(self.rules._shown.proposed.values()["edits"])
        self._ready()
        reward.set("water")
        self.assertFalse(self.rules.is_armed())
        self.assertIsNone(self.rules._shown)
        reward.set("10% sucrose")
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._armed_widths(), [275])
        self.assertEqual(self._used_rows()["rules.p2a_well_stem.pulse_ms"]["value"], 275)

    def test_free_roam_lost_during_weight_prompt_refuses_start(self):
        from tmaze.core.records.daily_log import DailyLog

        self._ready()
        self.session._ask_weight = lambda _: self._serial("1,MODE,FULL") or 320.0
        with mock.patch("tmaze.ui.session_controller.daily_log.load", return_value=DailyLog([])):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("Free Roam", self.session._status_var.get())
        self.assertFalse(self.rules.is_armed())
        self.assertIn("Arm rules", self.showwarning.call_args.args[1])

    def _width_for(self, ul):
        return reward_volume.round_pulse_ms(reward_volume.pulse_ms_for_volume(
            ul, port=2, liquid="sucrose_10pct"))

    def test_a_retick_inside_a_recording_keeps_the_run(self):
        """An untick inside a recording pauses the run; the re-tick resumes
        it with the reward sized at the first arm, re-reading nothing and
        writing no second reward_sized row (docs/decisions/0281)."""
        self._write_roster({"600": 60.0})
        self._set_profile_reward_ul(60.0)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._armed_widths(), [self._width_for(60.0)])
        self._write_roster({"600": 80.0})
        self.rules._enable_var.set(False)
        self.rules._on_enable()
        self.rules._enable_var.set(True)
        self.rules._on_enable()
        self.assertTrue(self.rules.is_armed())
        self.assertEqual(self._armed_widths(), [self._width_for(60.0)])
        self.assertEqual([r[3] for r in self._rules_csv()[1:]
                          if r[3] == "reward_sized"], [])

    def test_an_unreadable_roster_refuses_even_a_known_profile(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.assertFalse(self.rules._enable_var.get())
        line = self.rules._reward_var.get()
        self.assertIn("Invalid animal assignment", line)
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")),
                         rules_view.REWARD_NOT_ROSTER_COLOUR)

    def test_unknown_and_retired_are_not_dry_runs(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [{"id": "600", "active": False}]}, fh)
        for self.animal in ("600", "601", "Rat 000", ""):
            self._ready()
            self.assertFalse(self.rules.is_armed(), self.animal)

    def test_an_unreadable_calibration_cannot_use_cached_curve(self):
        self._set_profile_reward_ul(70.0)
        os.remove(self.cal_path)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("reward_calibration.csv", self.rules._reward_var.get())
        os.remove(self.roster_path)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("animals.json", self.rules._reward_var.get())

    # --------------------------- skipped calibration rows (WP-4G8, ADR-0266)
    def _add_unusable_calibration_rows(self, n):
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            for _ in range(n):
                fh.write("center,sucrose_10pct,3OO,55,10,550,2026-12-10,XX,typo\n")

    def test_invalid_calibration_rows_block_arming(self):
        self._set_profile_reward_ul(70.0)
        self._add_unusable_calibration_rows(2)
        self._ready()
        self.assertFalse(self.rules._enable_var.get())
        self.assertIn("reward_calibration.csv row", self.rules._reward_var.get())
        self.assertNotEqual(
            str(self.rules._reward_lbl.cget("foreground")), "")

    def test_skipped_rows_are_named_even_for_a_roster_volume(self):
        """A roster volume is normally shown plain; a skipped-row note turns
        the line orange, because the width may be off."""
        self._write_roster({"600": 70.0})
        self._add_unusable_calibration_rows(1)
        self._ready()
        line = self.rules._reward_var.get()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("reward_calibration.csv row", line)
        self.assertNotEqual(
            str(self.rules._reward_lbl.cget("foreground")), "")

    def test_roster_and_skipped_row_notes_show_one_per_line(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self._set_profile_reward_ul(70.0)
        self._add_unusable_calibration_rows(1)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("Invalid animal assignment", self.rules._reward_var.get())
        self._write_roster({"600": None})
        self._ready()
        self.assertIn("reward_calibration.csv row", self.rules._reward_var.get())

    def test_no_skipped_rows_no_note(self):
        self._write_roster({"600": 70.0})
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.assertNotIn("skipped", self.rules._reward_var.get())
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")), "")

    def test_a_roster_that_cannot_be_found_blocks_arm(self):
        from tmaze.core.records import animals
        self._set_profile_reward_ul(70.0)
        self.rules._animals_path = None
        with mock.patch.object(animals, "animals_json_path",
                               side_effect=RuntimeError("no preflight")):
            self._ready()
        self.assertFalse(self.rules._enable_var.get())
        self.assertIn("no preflight", self.rules._reward_var.get())

    def test_phase3_start_ignores_the_rules_reward_checks(self):
        self._ready()
        self.animal = "601"
        self._write_roster({"600": 80.0})
        self._phase3_selected_and_armed()
        self.phase3.armed_animal = lambda: "601"
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_not_armed_start_is_refused(self):
        """Start no longer offers to record without the rules armed: it
        refuses, asks nothing and creates nothing (docs/decisions/0281)."""
        self._ready(armed=False)
        self.session._start_session()
        self.assertEqual(self.asked, [])
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.session._manifest)
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("arm the rules first", self.session._status_var.get())
        title, message = self.showwarning.call_args[0]
        self.assertEqual(title, "Session - rules not armed")
        self.assertIn('Tick "Arm rules"', message)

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
        # The rule-event file is in task/ and listed, from the moment of Start
        # (beside the manual-pulse file every session has, ADR-0257).
        task = os.path.join(self.session._session_dir, "task")
        self.assertEqual(sorted(os.listdir(task)),
                         [f"manual_pulses_{sid}.csv", f"rules_{sid}.csv"])
        self.assertEqual(manifest["streams"]["rules_task"], f"task/rules_{sid}.csv")
        self.assertNotIn("phase3_task", manifest["streams"])
        self.assertEqual(self.rules._log_status_text, f"log: rules_{sid}.csv")

    def test_manifest_records_the_rules_settings_in_force(self):
        # Phase 1 picked in the tab's Phase dropdown, not saved: the test's
        # rules.json on disk still says phase2a.
        self._pick_profile(self._PHASE1_LABEL)
        self._ready()
        self.session._start_session()
        self.assertEqual(self._manifest()["provenance"]["rules"], {
            "profile": "phase1",
            "label": "Phase 1 - well + explore (choice credit)",
            "nonstem_reward_prob": 0.4,        # what the engine is running
            "armed": True,
            "rewards": [{"rule_id": "p1_well_choice", "port": 2,
                         "reward_ul": _RULE["reward_ul"], "pulse_ms": 300,
                         "source": "reward_calibration.csv", "liquid": "sucrose_10pct",
                         "animal": "600", "ignored_pulse_ms": None}],
            # The test profile has no session limit (docs/decisions/0273).
            "session_limit": None})
        self.assertEqual(
            self._read_json("config", "session_meta.json")["stage"], "Phase 1")

    def _snapshot_entry(self, filename):
        index = self._read_json("config", "config_snapshot.json")
        return next(f for f in index["files"]
                    if (f.get("filename") or f.get("name")) == filename)

    def test_bundle_keeps_the_rules_that_ran_not_the_file_on_disk(self):
        """The bundle's rules.json is the file byte for byte as the Rules tab
        loaded it (owner, docs/decisions/0282) - not the file edited on disk
        since, and never the rig's own host/rules.json. The profile that ran
        is in the settings record."""
        with open(self.rules_path, "rb") as fh:
            loaded = fh.read()
        self._pick_profile(self._PHASE1_LABEL)
        self._ready()
        self.session._start_session()
        # Someone edits the file on disk after Start (no Reload).
        on_disk = json.loads(json.dumps(_RULES_JSON))
        on_disk["profiles"]["phase1"]["label"] = "EDITED AFTER LOAD"
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(on_disk, fh)
        self._rule_reward()
        self.session._stop_session()

        with open(os.path.join(self.session._session_dir, "config",
                               "rules.json"), "rb") as fh:
            self.assertEqual(fh.read(), loaded)
        self.assertEqual(self._used_rows()["rules.active_profile"]["value"],
                         "phase1")
        self.assertIs(self._snapshot_entry("rules.json").get("rewritten"), True)
        # The file on disk was only read, never written by the session.
        with open(self.rules_path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), on_disk)
        self._assert_clean_audit()                     # hash matches the copy

    # ------------------------------- the shaping settings record (0280)
    def _settings_used_path(self):
        return os.path.join(self.session._session_dir, "config",
                            "session_settings_used.json")

    def _used_rows(self):
        return {r["setting"]: r for r in self._read_json(
            "config", "session_settings_used.json")["settings"]}

    def test_bundle_records_the_shaping_settings_used(self):
        """An armed shaping session's bundle lists what it ran with, each
        value with its source, and arms the same reward as before."""
        self._write_roster({"600": 70.0})
        self._pick_profile(self._PHASE1_LABEL)
        self.rules._profiles["phase1"]["session_limit"] = {
            "max_rewards": 150, "max_minutes": 45}
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.assertEqual(self._armed_widths(), [365])  # as before 0280
        self.session._start_session()
        self._rule_reward(ms=365)
        self.session._stop_session()

        record = self._read_json("config", "session_settings_used.json")
        self.assertEqual(
            {k: record[k] for k in ("schema_version", "session_id",
                                    "session_mode", "stage", "task_label",
                                    "settings_from")},
            {"schema_version": 3, "session_id": self.session._session_id,
             "session_mode": "rules", "stage": "Phase 1",
             "task_label": "shaping", "settings_from": "plan"})
        rows = self._used_rows()

        def row(name):
            return rows[name]["value"], rows[name]["source"]

        self.assertEqual(row("rules.active_profile"), ("phase1", "selection"))
        self.assertEqual(row("rules.p1_well_choice.reward_ul"),
                         (70.0, "rules.json"))
        self.assertEqual(row("rules.p1_well_choice.pulse_ms"),
                         (365, "reward_calibration.csv"))
        self.assertEqual(row("rules.p1_well_choice.nonstem_reward_prob"),
                         (0.4, "rules.json"))
        self.assertEqual(row("rules.p1_well_choice.max_topups"),
                         (1, "rules.json"))
        self.assertEqual(row("defaults.global_min_interval_ms"),
                         (500, "rules.json"))
        self.assertEqual(row("session_limit.max_rewards"), (150, "rules.json"))
        self.assertEqual(row("session_limit.max_minutes"), (45, "rules.json"))
        self.assertEqual(row("animals.reward_ul"), (70.0, "animals.json"))
        self.assertEqual(row("animals.daily_water_ml"), (None, "animals.json"))
        # The no-effect marks reach the bundle (docs/decisions/0283).
        marked = {n for n, r in rows.items() if r.get("in_effect") is False}
        self.assertLessEqual({"defaults.min_confidence",
                              "defaults.topup_cooldown_ms",
                              "defaults.rearm_refractory_ms",
                              "animals.reward_ul",
                              "rules.p1_well_choice.first_reward_on"}, marked)
        self.assertFalse({"defaults.global_min_interval_ms",
                          "rules.p1_well_choice.nonstem_reward_prob",
                          "rules.p1_well_choice.reward_ul"} & marked)
        self.assertTrue(all("in_effect" not in r for n, r in rows.items()
                            if n not in marked))
        # The record agrees with the manifest's block of what was armed.
        armed = self._manifest()["provenance"]["rules"]["rewards"][0]
        self.assertEqual((armed["reward_ul"], armed["pulse_ms"]), (70.0, 365))
        self.assertIsNone(self._snapshot_entry(
            "session_settings_used.json").get("source"))
        self._assert_clean_audit()

    def test_a_typed_width_alone_is_not_an_experimental_volume(self):
        self._set_profile_reward_ul(None)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIn("reward_ul", self.rules._reward_var.get())

    def test_the_record_lists_every_field_of_the_rule(self):
        """Fields the profile leaves out get a row with the table's value,
        source rules.json (owner, docs/decisions/0282)."""
        self._ready()                                  # phase2a
        self.session._start_session()
        rows = self._used_rows()

        def row(name):
            return rows[name]["value"], rows[name]["source"]

        self.assertEqual(row("rules.p2a_well_stem.nonstem_reward_prob"),
                         (1.0, "rules.json"))
        self.assertEqual(row("rules.p2a_well_stem.debias"),
                         (None, "rules.json"))
        self.assertEqual(row("rules.p2a_well_stem.first_reward_max_topups"),
                         (0, "rules.json"))
        listed = {n.split(".", 2)[2] for n in rows
                  if n.startswith("rules.p2a_well_stem.")}
        self.assertEqual(listed, {"template"} | set(
            rules_defaults.RULE_TABLES[rules_defaults.WELL_TEMPLATE]))

    def test_a_rule_with_no_width_records_the_measured_width(self):
        config = json.loads(json.dumps(_RULES_JSON))
        del config["profiles"]["phase2a"]["rules"][0]["pulse_ms"]
        self._write_rules(config)
        self._ready()
        self.assertEqual(self._armed_widths(), [300])
        self.session._start_session()
        row = self._used_rows()["rules.p2a_well_stem.pulse_ms"]
        self.assertEqual((row["value"], row["source"]), (300, "reward_calibration.csv"))

    def test_an_unknown_key_refuses_the_file_and_arming(self):
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase2a"]["rules"][0]["max_topup"] = 1
        self._write_rules(config)
        self.assertIn("profiles.phase2a.rules.p2a_well_stem.max_topup",
                      self.rules._load_error)
        self.assertIsNone(self.rules.config_copy())
        self._ready()
        self.assertFalse(self.rules.is_armed())

    def test_a_profile_defaults_block_overrides_only_its_own_keys(self):
        config = json.loads(json.dumps(_RULES_JSON))
        config["defaults"] = {"topup_cooldown_ms": 700,
                              "global_min_interval_ms": 600}
        config["profiles"]["phase2a"]["defaults"] = {
            "global_min_interval_ms": 800}
        del config["profiles"]["phase2a"]["rules"][0]["topup_cooldown_ms"]
        self._write_rules(config)
        engine = self.rules._engine
        self.assertEqual((engine.defaults.global_min_interval_ms,
                          engine.defaults.topup_cooldown_ms), (800, 700))
        self.assertEqual(self._editor_vars()["topup_cooldown_ms"].get(),
                         "700")

    def test_a_mistyped_debias_refuses_arming(self):
        """A typo in the anti-bias cap must not silently turn it off."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase2a"]["rules"][0]["debias"] = "uniform"
        self._write_rules(config)
        self.assertIn("debias must be a block", self.rules._load_error)
        self._ready()
        self.assertFalse(self.rules.is_armed())

    def test_rules_that_did_not_load_cannot_start_a_session(self):
        """A rules.json that did not load cannot be armed, and Start needs
        the rules armed, so no bundle is made (docs/decisions/0281)."""
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self.rules._reload_rules()
        self.assertIsNone(self.rules.archived_config())
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])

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
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(len(self.sent), 3)            # no fourth send after Stop
        water = self._summary()["estimated_water"]
        self.assertEqual(water["pulses"], 2)
        self.assertEqual(water["by_ms"], {"300": 2})
        liquid = self.session._reward_type_var.get()
        self.assertAlmostEqual(water["ul"], round(2 * reward_volume.reward_volume_ul(
            300, port="center", liquid=liquid), 1))
        # The session's file holds its two rewards. Only the pre-Start fire
        # went to the loose log; a late action must not reopen it.
        rows = self._rules_csv()
        self.assertEqual(rows[0][:4], ["idx", "host_unix_s", "firmware_mode",
                                       "event"])
        self.assertEqual([r[3] for r in rows[1:]], ["prime", "prime"])
        loose = os.path.join(self.camera.get_output_dir(), "track_logs")
        self.assertTrue(os.listdir(loose))
        self.assertIsNone(self.rules.current_log_path())
        self.rules._poll()
        self.assertIn("final reward pulses sent: 2", self.rules._status_var.get())

    # ------------------------------------- water given outside Start..Stop
    def test_rewards_before_start_are_noted_on_the_session(self):
        self._ready()
        self.rules._on_enable()                        # the operator arms
        self._rule_reward()
        self._rule_reward()
        self.session._start_session()
        self._rule_reward()                            # the session's own
        notes = self._auto_notes("auto:rules_pre_start")
        self.assertEqual(len(notes), 1)
        ul = 2 * reward_volume.reward_volume_ul(
            300, port="center", liquid=self.session._reward_type_var.get())
        self.assertEqual(
            notes[0].text,
            f"2 rule rewards (about {reward_volume.format_volume(ul)}) were "
            "given before Start, since the rules were armed; not counted in "
            "this session's water")
        self.assertIn("2 rule rewards before Start not counted",
                      self.session._status_var.get())
        self.session._stop_session()
        # Still not in the session's water, and the note is in the bundle.
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
        with open(os.path.join(
                self.session._session_dir, "summary",
                f"notes_{self.session._session_id}.jsonl"),
                encoding="utf-8") as fh:
            self.assertIn("auto:rules_pre_start", fh.read())
        self._assert_clean_audit()

    def test_no_note_when_nothing_was_given_before_start(self):
        self._ready()
        self.session._start_session()
        self.assertEqual(self._auto_notes("auto:rules_pre_start"), [])
        self.assertNotIn("before Start", self.session._status_var.get())

    def test_arming_restarts_the_before_start_count(self):
        self._ready()
        self._rule_reward()                            # an earlier rat's
        self.rules._enable_var.set(False)
        self.rules._enable_var.set(True)
        self.rules._on_enable()                        # re-armed for this rat
        self._rule_reward()
        self.session._start_session()
        self.assertEqual(len(self.rules.pre_session_reward_pulses()), 1)
        self.assertIn("1 rule reward (", self._auto_notes(
            "auto:rules_pre_start")[0].text)

    def test_a_refused_arm_keeps_the_before_start_count(self):
        """Rewards given while armed before Start survive a tick that is
        refused - broken rules.json, no scale, no zone map, or a reward that
        cannot be sized - so Start still reports them (ADR-0267)."""
        self._load_profile_with_both_kinds_of_rule()
        self._ready()
        self.assertTrue(self.rules.is_armed())
        self._rule_reward()                            # before Start
        good_scale = self.rules._scale

        def no_scale():
            self.rules._scale = Scale()

        def no_zones():
            self.rules._scale = good_scale
            self.rules._pipeline.zones_valid = lambda: False

        def cannot_size():
            self.rules._pipeline.zones_valid = lambda: True
            self.session._reward_type_var.set("water")

        def untick():
            self.rules._enable_var.set(False)
            self.rules._on_enable()

        for label, refuse in (("no scale", no_scale), ("no zones", no_zones),
                              ("cannot size", cannot_size)):
            untick()
            refuse()
            self.rules._enable_var.set(True)
            self.rules._on_enable()
            self.assertFalse(self.rules.is_armed(), msg=label)
            self.assertEqual(len(self.rules._unbound_pulses), 1, msg=label)
        self._break_rules_json()
        self.rules._enable_var.set(True)
        self.rules._on_enable()
        self.assertFalse(self.rules.is_armed())
        self.assertEqual(len(self.rules._unbound_pulses), 1)
        # Start needs the rules armed (docs/decisions/0281), so the count
        # waits for the next successful arm.
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(len(self.rules._unbound_pulses), 1)

    def test_rewards_after_a_session_are_not_blamed_on_the_next_one(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(self.rules.pre_session_reward_pulses(), [])

    def test_phase3_session_gets_no_before_start_note(self):
        self._ready()
        self._rule_reward()
        self._phase3_selected_and_armed()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._auto_notes("auto:rules_pre_start"), [])

    def test_stop_disarms_the_rules_at_once(self):
        self._ready()
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self.rules._publish_gate_snapshot()            # the 100 ms Tk poll
        self.assertTrue(self.rules._act_snapshot.gate_open,
                        msg=self.rules._gate_reason())  # the rules could fire
        self.session._start_session()
        self.assertTrue(self.rules.is_armed())
        self.session._stop_session()
        self.assertFalse(self.rules.is_armed())
        # The thread that fires rules reads this copy of the gate; it is shut
        # without waiting for the next poll (which Stop itself holds up).
        self.assertFalse(self.rules._act_snapshot.gate_open)
        self.assertIn("[rules disarmed]", self.session._status_var.get())

    def test_stop_says_nothing_about_disarming_when_not_armed(self):
        self._ready()
        self.session._start_session()
        self.rules._enable_var.set(False)              # paused in the session
        self.rules._on_enable()
        self.session._stop_session()
        self.assertNotIn("rules disarmed", self.session._status_var.get())

    # --------------------------------- changes to the rules during a session
    def test_profile_save_and_reload_are_refused_while_recording(self):
        """Phase, Save and Reload are locked while a recording runs, even
        with Arm unticked, so the rules cannot change under it and the
        session's file needs no change rows (docs/decisions/0281)."""
        self._ready()
        self.session._start_session()
        self._serial("5000,S,0,1")                     # some serial traffic
        self.rules._enable_var.set(False)              # paused in the session
        self.rules._on_enable()
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        self._pick_profile(self._PHASE1_LABEL)
        self.assertEqual(self.rules._active_profile, "phase2a")
        self.assertNotEqual(self.rules._profile_var.get(), self._PHASE1_LABEL)
        self.rules._save_rules()
        self.assertIn("Nothing saved", self.showinfo.call_args[0][1])
        self.rules._reload_rules()
        self.assertIn("Untick Arm rules", self.showinfo.call_args[0][1])
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.rules._poll()
        for w in (self.rules._reload_btn, self.rules._save_rules_btn,
                  *self.rules._panel._buttons):
            self.assertEqual(str(w.cget("state")), "disabled")
        self.assertEqual(str(self.rules._profile_cmb.cget("state")),
                         "disabled")
        self.session._stop_session()
        self.assertEqual([r[3] for r in self._rules_csv()[1:]], [])
        self._assert_clean_audit()

    def test_changes_outside_a_session_open_no_log_file(self):
        self._pick_profile(self._PHASE1_LABEL)
        self.rules._reload_rules()
        self.assertIsNone(self.rules.current_log_path())
        self.assertFalse(os.path.exists(
            os.path.join(self.camera.get_output_dir(), "track_logs")))

    # ------------------------------------------- two threads, one pulse count
    def test_stop_finishes_an_already_sent_pulse_and_cancels_the_next(self):
        self._stop_during_send()
        self.assertEqual([r[3] for r in self._rules_csv()[1:]], ["prime"])

    def test_stop_counts_in_flight_send_toward_the_final_limit(self):
        self._use_limit(max_rewards=1)
        self._stop_during_send()
        self.assertEqual([r[3] for r in self._rules_csv()[1:]],
                         ["prime", "session_limit_reached"])
        self.assertEqual(self._summary()["session_limit"]["reached"]["reason"], "rewards")

    def _stop_during_send(self):
        self._ready()
        self.session._start_session()
        sent, release = threading.Event(), threading.Event()
        original = self.dispatcher._send

        def held_send(cmd):
            original(cmd)
            sent.set()
            return release.wait(3)

        def request_two(item, snapshot):
            for _ in range(2):
                self.rules._dispatch_reward(FireReward(2, 300, "well", "prime"))

        self.session._drain_serial = lambda cutoff: release.set()
        with mock.patch.object(self.dispatcher, "_send", held_send), \
                mock.patch.object(self.rules, "_process_act_item", request_two):
            self.rules._on_fast_state(None)
            self.assertTrue(sent.wait(3))
            self.session._stop_session()
        self.assertEqual(self.sent, ["R21,300"])
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_pulses_fired_from_another_thread_match_the_session_file(self):
        """Rules fire on the camera's actuation thread while Start and Stop run
        on the Tk thread. Every pulse must land either in the session (count
        AND file row together) or outside it - never in one but not the
        other."""
        self._ready()                                  # arming restarts the count
        fired, halt = self._start_firing_thread()
        self._wait_for(lambda: len(fired) >= 20)       # firing before Start
        self.session._start_session()
        at_start = len(fired)
        self._wait_for(lambda: len(fired) >= at_start + 50)
        self.session._stop_session()
        at_stop = len(fired)
        self._wait_for(lambda: len(fired) >= at_stop + 20)   # ...and after Stop
        halt()

        counted = len(self.rules.session_reward_pulses())
        in_file = [r for r in self._rules_csv()[1:] if r[3] == "prime"]
        self.assertEqual(counted, len(in_file))
        self.assertEqual(self._summary()["estimated_water"]["pulses"], counted)
        self.assertGreaterEqual(counted, 50)
        # Every pulse sent is accounted for exactly once. The firing thread
        # kept asking after Stop, but no more sends or loose rows are allowed.
        before = len(self.rules.pre_session_reward_pulses())
        self.assertGreaterEqual(before, 20)
        self.assertEqual(self.rules._unbound_pulses, [])
        self.assertIsNone(self.rules.current_log_path())
        self.assertEqual(before + counted, len(self.sent))
        self.assertGreaterEqual(len(fired) - len(self.sent), 20)

    def test_binding_never_splits_a_pulse_from_its_row(self):
        """The same check at the Rules tab itself, over many Start/Stop edges:
        each time the log is bound to a session and released, the pulses
        counted for it equal the reward rows in its file."""
        fired, halt = self._start_firing_thread()
        out = os.path.join(self.tmp, "bind_cycles")
        for i in range(40):
            self.rules.set_session_context(f"cycle{i}", out)
            at_bind = len(fired)
            self._wait_for(lambda: len(fired) >= at_bind + 3)
            self.rules.set_session_context()
            with open(os.path.join(out, f"rules_cycle{i}.csv"), newline="",
                      encoding="utf-8") as fh:
                rows = [r for r in list(csv.reader(fh))[1:] if r[3] == "prime"]
            self.assertEqual(len(self.rules.session_reward_pulses()), len(rows),
                             msg=f"cycle {i}")
            self.assertGreaterEqual(len(rows), 1)
        halt()

    def _start_firing_thread(self):
        """Fire rule rewards non-stop from a second thread, as the camera's
        actuation thread does. Returns the list it appends to after each pulse
        and a function that stops it.

        The Rules tab's log lock is swapped for one that pauses briefly after
        each release. That changes nothing when a pulse is counted and written
        in ONE locked step; if the two were ever done in separate steps, the
        pause is where a Start or Stop would slip in between them - so the
        mistake shows up in most runs instead of once in thousands."""
        self.rules._log_lock = _PausingLock()
        fired = []
        stop = threading.Event()

        def fire_until_stopped():
            while not stop.is_set():
                self.rules._dispatch_reward(
                    FireReward(2, 300, "p2a_well_stem", "prime"))
                fired.append(1)

        thread = threading.Thread(target=fire_until_stopped, daemon=True)

        def halt():
            stop.set()
            thread.join(5)
            self.assertFalse(thread.is_alive())

        self.addCleanup(halt)
        thread.start()
        return fired, halt

    def _wait_for(self, done, timeout_s=10.0):
        deadline = time.monotonic() + timeout_s
        while not done():
            if time.monotonic() > deadline:
                self.fail("timed out waiting for the firing thread")
            time.sleep(0.001)

    # ---------------------------- Phase 3 sessions, with the Rules tab wired
    def test_phase3_session_leaves_the_rules_tab_alone(self):
        self._phase3_selected_and_armed()
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.rules._session_id, "")   # never bound
        self.assertIsNone(self.rules.current_log_path())
        manifest = self._manifest()
        self.assertEqual(manifest["session_mode"], "phase3")
        self.assertNotIn("rules_task", manifest["streams"])
        self.assertNotIn("rules", manifest["provenance"])
        self.assertEqual(
            self._read_json("config", "session_meta.json")["stage"], "Phase 3")
        # Phase 3's own settings are recorded, as they were before.
        for call in ("set_session_context", "resolved_cue_mapping",
                     "resolved_session_cap", "resolved_reward_policy",
                     "loaded_config", "settings_used"):
            self.assertIn(call, self.phase3.calls, msg=call)
        self.assertEqual(
            self._read_json("config", "session_settings_used.json")["stage"],
            "Phase 3")
        self.session._stop_session()
        self.assertTrue(self.rules.is_armed())         # Stop left it ticked
        self.assertNotIn("rules disarmed", self.session._status_var.get())
        self.assertEqual(self._summary()["session_mode"], "phase3")
        # No rules file; only the manual-pulse file every session has (ADR-0257).
        self.assertEqual(os.listdir(os.path.join(
            self.session._session_dir, "task")),
            [f"manual_pulses_{self.session._session_id}.csv"])
        # The bundle's rules.json is the plain file copy in a Phase 3 session.
        self.assertFalse(self._snapshot_entry("rules.json").get("rewritten"))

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
        self._assert_clean_audit()

    def test_finished_bundle_passes_the_checker_and_fills_the_registry(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self._rule_reward()
        # One hand-given pulse from the Solenoid-test button (which reports it
        # to both hooks, ADR-0257), and its echo.
        self.session.note_operator_reward(300, port=2)
        self.session.note_operator_pulse(2, 1, 300, counted=True)
        self._serial("2000,REWARD,2,MANUAL,300")
        self.session._stop_session()

        self._assert_clean_audit()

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

    def test_moved_bundle_lists_relative_paths_and_audits_cleanly(self):
        """docs/decisions/0249: every stream path is relative to the bundle,
        the camera's companion files are listed, and a copy audits cleanly
        from its own files after the original folder is gone."""
        self.camera.companions = True
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.session._stop_session()

        sid = self.session._session_id
        streams = self._manifest()["streams"]
        self.assertEqual(self._manifest()["schema_version"], 6)
        for key in ("camera_background", "dlc_head", "camera_stats"):
            self.assertIn(key, streams)
        self.assertEqual(streams["camera_stats"], f"video/{sid}_camera_stats.json")
        self.assertEqual(streams["config_dir"], "config")
        for key, value in streams.items():
            if key != "camera_codec":
                self.assertFalse(os.path.isabs(value) or ":" in value, f"{key}: {value}")
                self.assertNotIn("\\", value, key)

        moved = os.path.join(self.tmp, "archive", sid)
        shutil.copytree(self.session._session_dir, moved)
        shutil.rmtree(self.session._session_dir)
        audit = bundle_audit.audit_bundle(load_inputs(moved))
        self.assertEqual([(i.key, i.text) for i in audit.issues], [])
        self.assertNotIn("video", audit.not_checked)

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
        # Stop unticked "Arm rules"; the operator ticks it again for this rat.
        self.assertEqual(self.asked, [])
        self.rules._enable_var.set(True)
        self.rules._on_enable()
        with at_second("20990101_000000"):
            self.session._start_session()
        self.assertEqual(self.asked, [])
        self.assertNotEqual(self.session._session_dir, first)
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)
        self.assertEqual(len(self._rules_csv()), 1)

    # ------------------------------------------------------------------
    # WP-4G0: what the Rules tab does TODAY, written down before the shared
    # guard package moves this code (WP-4G1 to WP-4G7 must leave these tests
    # passing unchanged) and before its visible fixes change two of them on
    # purpose (WP-4G9: the broken rules.json; WP-4G10: the failed send).
    # ------------------------------------------------------------------
    def _load_profile_with_both_kinds_of_rule(self):
        """Reload the tab on a rules.json whose one profile holds both kinds
        of rule - the well rule (needs the maze zone map) and a proximity
        rule (needs the cm scale) - with a scale measured, so every gate
        condition applies at once."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["active_profile"] = "both"
        config["profiles"] = {"both": {
            "reward_liquid": "sucrose_10pct",
            "label": "Both - zone rule + proximity rule",
            "rules": [
                dict(_RULE, id="p2a_well_stem",
                     credential="choice_via_stem", prime_on="credential"),
                {"id": "near_well", "template": "prime_and_lick_topup",
                 "reward_ul": _RULE["reward_ul"],
                 "enabled": True, "port": 2, "pulse_ms": 300,
                 "landmark": {"kind": "well", "index": 2},
                 "radius_cm": 5.0}]}}
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        self.rules._reload_rules()
        self._choose("both")
        self.assertIsNone(self.rules._load_error)
        self.rules._scale = Scale(cm_per_px=0.1)

    def _assert_gated(self, reason):
        """The gate (everything that must hold before a rule may give
        reward) is shut, and the tab's gate line reads exactly ``reason``."""
        self.assertFalse(self.rules._gate_open(), msg=reason)
        self.assertEqual(self.rules._gate_reason(), reason)

    def test_gate_reasons_and_their_order(self):
        """Each reason's exact text, and which one wins when several things
        are wrong at once: conditions are broken one at a time, starting with
        the one checked LAST, and each new fault must take over the line."""
        self._load_profile_with_both_kinds_of_rule()
        self._ready()
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self.assertTrue(self.rules._gate_open(), msg=self.rules._gate_reason())
        self.assertEqual(self.rules._gate_reason(), "ARMED: firing enabled")

        self.rules.apply(protocol.classify("0,MODE,FULLTASK"))
        self._assert_gated("gated: firmware not in Free Roam (mode=FULLTASK)")
        self.rules._mode = ""                          # no MODE line seen yet
        self._assert_gated("gated: firmware not in Free Roam (mode=?)")
        self.camera.tracking_enabled = lambda: False
        self._assert_gated("gated: tracking is not running")
        self.rules._pipeline.zones_valid = lambda: False
        self._assert_gated("gated: no maze zone map (zones.json)")
        self.rules._scale = Scale()                    # no scale measured
        self._assert_gated("gated: no scale calibration")
        # Ticked but not sized: the arm step normally prevents this (it
        # unticks the box when it cannot size); a rebuilt engine is unsized.
        self.rules._build_engine_for_active()
        self._assert_gated(
            "gated: reward not sized - untick and re-tick Arm rules")
        # No rules at all: a rules.json that does not load. The arm step now
        # refuses this (WP-4G9), so the box is set directly to reach the
        # gate's own fallback text. Reload is locked while armed
        # (docs/decisions/0281), so the box is unticked for it.
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self.rules._enable_var.set(False)
        self.rules._reload_rules()
        self.rules._enable_var.set(True)
        self._assert_gated("gated: no rules loaded")
        self.rules._enable_var.set(False)              # unticked: line empty
        self._assert_gated("")

    def test_gate_opens_for_both_free_roam_tokens(self):
        """The firmware reports Free Roam as FREEROAM or FREE; the gate opens
        for either and for nothing else."""
        self._ready()
        for line in ("0,MODE,FREEROAM", "0,MODE,FREE"):
            self.rules._mode = "FULLTASK"
            self.assertFalse(self.rules._gate_open(), msg=line)
            self.rules.apply(protocol.classify(line))
            self.assertTrue(self.rules._gate_open(), msg=line)
            self.assertEqual(self.rules._gate_reason(),
                             "ARMED: firing enabled", msg=line)

    def test_gate_ignores_the_zone_map_when_no_rule_uses_zones(self):
        """A profile with only a proximity rule (it measures cm, not zones)
        does not need the maze zone map: a missing map leaves the gate open,
        while tracking and Free Roam still shut it (WP-4G3)."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["active_profile"] = "near"
        config["profiles"] = {"near": {
            "reward_liquid": "sucrose_10pct",
            "label": "Near - proximity rule only",
            "rules": [{"id": "near_well", "template": "prime_and_lick_topup",
                       "reward_ul": _RULE["reward_ul"],
                       "enabled": True, "port": 2, "pulse_ms": 300,
                       "landmark": {"kind": "well", "index": 2},
                       "radius_cm": 5.0}]}}
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        self.rules._reload_rules()
        self._choose("near")
        self.assertIsNone(self.rules._load_error)
        self.rules._scale = Scale(cm_per_px=0.1)
        self._ready()
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self.rules._pipeline.zones_valid = lambda: False
        self.assertTrue(self.rules._gate_open(), msg=self.rules._gate_reason())
        self.assertEqual(self.rules._gate_reason(), "ARMED: firing enabled")
        self.camera.tracking_enabled = lambda: False
        self._assert_gated("gated: tracking is not running")

    def _break_rules_json(self, text="{ not json"):
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.rules._reload_rules()
        return self.rules._load_error

    _BLOCKED_ADVICE = "The rules will not arm: fix the file, then press " \
                      "Reload rules.json."

    def test_arming_with_a_broken_rules_json_is_refused(self):
        """Ticking "Arm rules" when rules.json did not load unticks the box
        with one error, in the wording Phase 3 uses for phase3.json. Start
        then refuses, since the rules are not armed (WP-4G9, ADR-0267,
        ADR-0281; this test recorded the old "stays ticked" behaviour in
        WP-4G0)."""
        error = self._break_rules_json()
        self.assertTrue(error.startswith("JSONDecodeError: "), msg=error)
        self.showerror.reset_mock()                    # the Reload's error

        self._ready()                                  # Free Roam, tick Arm
        self.showerror.assert_called_once_with(
            "Arm rules",
            f"rules.json could not be used, so the rules will not arm:\n"
            f"{error}\n\nFix the file, then press Reload rules.json.")
        self.showwarning.assert_not_called()
        self.assertFalse(self.rules._enable_var.get())
        self.assertFalse(self.rules.is_armed())
        self.assertIsNone(self.rules.armed_animal())
        self._assert_gated("")                         # unticked: line empty

        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self.asked, [])
        self.assertIn("arm the rules first", self.session._status_var.get())

    def test_a_broken_rules_json_keeps_a_warning_until_a_clean_reload(self):
        """The reward line keeps the warning (orange) while rules.json cannot
        be used, also after a refused arm; a clean reload clears it."""
        error = self._break_rules_json()
        expected = (f"\u26a0 rules.json could not be used ({error}). "
                    + self._BLOCKED_ADVICE)
        self.assertEqual(self.rules._reward_var.get(), expected)
        self.assertNotEqual(
            str(self.rules._reward_lbl.cget("foreground")), "")
        self._ready()
        self.assertEqual(self.rules._reward_var.get(), expected)

        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        self.rules._reload_rules()
        self.assertIsNone(self.rules._load_error)
        self.assertIn("300 ms", self.rules._reward_var.get())
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")), "")
        self._ready()
        self.assertTrue(self.rules.is_armed())

    def test_a_broken_rules_json_at_launch_shows_the_warning(self):
        """A tab built on a broken rules.json shows the warning from the
        start, before anyone ticks Arm."""
        self._break_rules_json()
        view = RulesControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera,
            pipeline=_FakePipeline(), send=lambda _cmd: True,
            dispatcher=self.dispatcher, animal_id=lambda: self.animal,
            animals_path=self.roster_path)
        self.addCleanup(view.close)
        self.assertTrue(view._reward_var.get().startswith(
            "\u26a0 rules.json could not be used (JSONDecodeError: "))
        self.assertTrue(view._reward_var.get().endswith(self._BLOCKED_ADVICE))

    _MISSING = ("the file is missing (restore it with: git checkout -- "
                "host/rules.json)")

    def test_a_missing_rules_json_is_refused_and_listed(self):
        """A missing rules.json gives no rules either, so arming is refused
        the same way, in plain words, and the file is on the start-up list
        (WP-4G13, ADR-0271)."""
        from tmaze.core import config_problems
        os.remove(self.rules_path)
        self.rules._reload_rules()
        self.assertEqual(self.rules._load_error, self._MISSING)
        self.showerror.reset_mock()                    # the Reload's error
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.showerror.assert_called_once_with(
            "Arm rules",
            f"rules.json could not be used, so the rules will not arm:\n"
            f"{self._MISSING}\n\nFix the file, then press Reload rules.json.")
        self.assertEqual(
            self.rules._reward_var.get(),
            f"\u26a0 rules.json could not be used ({self._MISSING}). "
            + self._BLOCKED_ADVICE)
        problem = config_problems.get("rules.json")
        self.assertEqual(problem.path, self.rules_path)
        self.assertEqual(
            problem.error,
            f"{self._MISSING} - the rules will not arm until it is fixed and "
            "reloaded")

    def test_a_missing_rules_json_at_launch_is_listed_until_restored(self):
        """A tab built with no rules.json lists it from the start; restoring
        the file and pressing Reload takes it off (ADR-0271)."""
        from tmaze.core import config_problems
        os.remove(self.rules_path)
        config_problems.clear()
        view = RulesControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera,
            pipeline=_FakePipeline(), send=lambda _cmd: True,
            dispatcher=self.dispatcher, animal_id=lambda: self.animal,
            animals_path=self.roster_path)
        self.addCleanup(view.close)
        self.assertEqual(view._load_error, self._MISSING)
        self.assertIsNotNone(config_problems.get("rules.json"))
        self.assertTrue(view._reward_var.get().startswith(
            f"\u26a0 rules.json could not be used ({self._MISSING})"))
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        view._reload_rules()
        self.assertIsNone(view._load_error)
        self.assertIsNone(config_problems.get("rules.json"))

    def test_the_start_up_list_names_rules_json_until_a_clean_reload(self):
        """A broken rules.json is on the start-up list of settings files that
        could not be read, saying the rules will not arm; a clean reload takes
        it off (WP-4G9, ADR-0267)."""
        from tmaze.core import config_problems
        error = self._break_rules_json()
        problem = config_problems.get("rules.json")
        self.assertEqual(problem.path, self.rules_path)
        self.assertEqual(
            problem.error,
            f"{error} - the rules will not arm until it is fixed and reloaded")
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        self.rules._reload_rules()
        self.assertIsNone(config_problems.get("rules.json"))

    def test_rules_decision_cannot_outlive_phase3_stop(self):
        self._switch_with_reward("Phase 3 Cued")

    def test_no_choice_credit_after_switch_through_free(self):
        self._switch_after_choice("Free Recording", phase1=True)

    def test_no_topup_after_cancelled_prime_and_free(self):
        self._switch_after_choice("Free Recording", cancel=True)

    def test_no_topup_after_sent_prime_and_phase3(self):
        self._switch_after_choice("Phase 3 Cued")

    def _switch_after_choice(self, label, *, phase1=False, cancel=False):
        from tests.test_well_reward import LEFT_LAP, P_HUB

        self._write_roster({"600": None, "601": None})
        tab = TaskControlView(self.root, phase3_cls=_Child,
                              rules_cls=lambda parent, **kw: self.rules)

        def select(name):
            tab._selector_var.set(name)
            tab._on_select()
            self.assertEqual(tab._selector_var.get(), name)
            self.mode = tab.session_mode()

        select("Rules Shaping")
        if phase1:
            self._pick_profile(self._PHASE1_LABEL)
        self._start_walk()
        self._arm()
        # Phase 1 owes a prime on return. Phase 2a primes at choice,
        # leaving a possible lick top-up even if that prime was cancelled.
        if cancel:
            with mock.patch.object(self.dispatcher, "_send",
                                   side_effect=experiment_control.RewardCancelled):
                self._walk(*LEFT_LAP[:4])
                self.dispatcher._send.assert_called_once()
        else:
            self._walk(*LEFT_LAP[:4])
        self.assertEqual(len(self.sent), int(not phase1 and not cancel))
        select(label)
        if self.mode == "phase3":
            self._phase3_selected_and_armed()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.session._stop_session()

        select("Rules Shaping")
        self.animal = "601"
        self._arm()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        before = len(self.sent)
        self._t += 6
        self._visit()
        self.rules._process_act_item(("lick", "1,L,2,1", self._t - 0.09),
                                     rules_view._GateSnapshot(gate_open=True, needs_task=True))
        self.assertEqual(len(self.sent), before)
        self._walk(*[P_HUB] * 6, *LEFT_LAP)
        self.assertEqual(len(self.sent), before + 1)
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_rules_decision_cannot_outlive_free_stop(self):
        self._switch_with_reward("Free Recording")

    def test_rules_decision_cannot_escape_between_free_stop_and_quit(self):
        self._switch_with_reward("Free Recording", quit_rig=True)

    def test_rules_send_already_attempted_finishes_once_before_switch(self):
        self._switch_with_reward("Phase 3 Cued", attempted=True)

    def test_rules_reward_at_reconnected_socket_cannot_follow_phase3_quit(self):
        self._switch_with_reward("Phase 3 Cued", quit_rig=True, at_socket=True)

    def test_rules_switch_timeout_blocks_start_and_rearm_until_quit(self):
        tab = TaskControlView(self.root, phase3_cls=_Child,
                              rules_cls=lambda parent, **kw: self.rules)
        tab._selector_var.set("Rules Shaping")
        tab._on_select()
        self._ready()
        with mock.patch.object(self.rules, "finish_pending", return_value=False):
            tab._selector_var.set("Free Recording")
            tab._on_select()
        self.assertEqual(tab._selector_var.get(), "Rules Shaping")
        self.assertTrue(self.session.is_stopping())
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertTrue(experiment_control.shutdown_rig([tab], lambda: None))

    def _switch_with_reward(self, label, *, quit_rig=False, attempted=False, at_socket=False):
        tab = TaskControlView(self.root, phase3_cls=_Child,
                              rules_cls=lambda parent, **kw: self.rules)

        def select(name):
            tab._selector_var.set(name)
            tab._on_select()
            self.assertEqual(tab._selector_var.get(), name)

        select("Rules Shaping")
        self._ready()
        waiting, release, done = threading.Event(), threading.Event(), threading.Event()
        finish = self.rules.finish_pending
        send = self.dispatcher._send

        def hold():
            waiting.set()
            release.wait(4)

        def decide(item, snap):
            try:
                if not attempted and not at_socket:
                    hold()
                self._fire()
            finally:
                done.set()

        def sending(cmd):
            if at_socket:
                client = RigClient(self.root)
                hold()
                client._sock = mock.Mock()
                client._sock.sendall.side_effect = self.sent.append
                return experiment_control.send_task_command(
                    client, {"session": self.session}, cmd)
            if attempted:
                hold()
            return send(cmd)

        def hand_back():
            release.set()
            return finish()

        def stop():
            result = self.session.stop_active_session()
            # If the selector skipped the hand-off, let the stale decision
            # finish right after recording release, before any Quit cleanup.
            release.set()
            self.assertTrue(done.wait(2))
            return result

        with mock.patch.object(self.rules, "_process_act_item", decide), \
                mock.patch.object(self.rules, "finish_pending", hand_back), \
                mock.patch.object(self.dispatcher, "_send", sending):
            self.rules._on_fast_state(None)
            self.assertTrue(waiting.wait(2))
            select(label)
            self.assertTrue(done.is_set(), "the selector admitted the next task too soon")
            if tab.session_mode() == "phase3":
                self._phase3_selected_and_armed()
            else:
                self.mode = tab.session_mode()
            self.session._start_session()
            self.assertTrue(self.session.is_active(), self.session._status_var.get())
            if quit_rig:
                self.assertTrue(experiment_control.shutdown_rig(
                    [tab], lambda: None, stop_active_session=stop))
            else:
                self.assertTrue(stop())
        self.assertEqual(len(self.sent), int(attempted))
        self.assertEqual(len(self.rules._unbound_pulses), int(attempted))
        if not quit_rig:
            select("Rules Shaping")
            self._ready()
            self.assertTrue(self._fire())

    def test_pre_start_quit_cancels_rules_reward_at_socket(self):
        self._quit_with_rules_work(quit_rig=True)

    def test_pre_start_window_close_cancels_rules_reward_at_socket(self):
        self._quit_with_rules_work(quit_rig=False)

    def test_rules_work_cannot_resume_on_failed_silence_retry(self):
        self._quit_with_rules_work(quit_rig=True, retry=True)

    def test_pre_start_quit_finishes_a_rules_send_already_on_the_wire(self):
        self._quit_with_rules_work(quit_rig=True, attempted=True)

    def _quit_with_rules_work(self, *, quit_rig, retry=False, attempted=False):
        tab = TaskControlView(self.root, phase3_cls=_Child,
                              rules_cls=lambda parent, **kw: self.rules)
        tab._selector_var.set("Rules Shaping")
        tab._on_select()
        self._ready()
        waiting, release = threading.Event(), threading.Event()
        client = RigClient(self.root)
        client._sock = sock = mock.Mock()
        self.dispatcher._send = lambda cmd: experiment_control.send_task_command(
            client, {"session": self.session}, cmd)

        def hold(*args):
            waiting.set()
            release.wait(4)

        if attempted:
            sock.sendall.side_effect = hold
        elif not retry:
            lock = client._sock_lock

            def acquire(timeout):
                hold()
                return lock.acquire(timeout=timeout)
            client._sock_lock = mock.MagicMock(acquire=acquire, release=lock.release)

        def decide(item, snap):
            if retry:
                hold()  # still deciding when Quit first attempts silence
            self._fire()

        def silence():
            if retry and not release.is_set():
                return False
            release.set()
            return True

        tab.phase3.prepare_shutdown = silence
        tab.phase3.is_stopping = lambda: retry and not release.is_set()
        kill = mock.Mock()

        def close():
            return experiment_control.shutdown_rig(
                [tab], client.stop, stop_active_session=self.session.stop_active_session,
                kill_others=kill if quit_rig else None)

        with mock.patch.object(self.rules, "_process_act_item", decide):
            self.rules._on_fast_state(None)
            self.assertTrue(waiting.wait(2))
            if retry:
                self.assertFalse(close())
                kill.assert_not_called()
                self.assertFalse(client._stop.is_set())
                release.set()
            self.assertTrue(close())
        self.assertEqual(kill.call_count, int(quit_rig))
        self.assertEqual(sock.sendall.call_count, int(attempted))
        self.assertEqual(len(self.rules._unbound_pulses), int(attempted))
        self.assertEqual(self.rules._send_fails, 0)

    def test_socket_failure_during_stop_is_not_a_cancelled_reward(self):
        self._fail_send_while_closing(quit_rig=False)

    def test_quit_during_failed_send_finishes_before_disconnect(self):
        self._fail_send_while_closing(quit_rig=True)

    def _fail_send_while_closing(self, *, quit_rig):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        started, release = threading.Event(), threading.Event()

        def fail_during_stop(data):
            started.set()
            release.wait(3)
            raise OSError("simulated broker failure")

        # Stop occupies Tk. Record any attempt to schedule work from the
        # sender, which would wait for that same Stop callback to return.
        root = mock.Mock()
        callers, scheduled = [], []

        def schedule(delay, callback, *args):
            callers.append(threading.current_thread())
            scheduled.append(lambda: callback(*args))
            return "poll"

        root.after.side_effect = schedule
        client = RigClient(root)
        statuses, disconnected = [], []

        def disconnect():
            disconnected.append(self.session._manifest.t_end)
            client.stop()

        client.on_status(statuses.append)
        self.addCleanup(client.stop)
        client._sock = sock = mock.Mock()
        sock.sendall.side_effect = fail_during_stop
        self.dispatcher._send = lambda cmd: experiment_control.send_task_command(
            client, {"session": self.session}, cmd)
        self.session._drain_serial = lambda cutoff: release.set()
        with mock.patch.object(self.rules, "_process_act_item",
                               side_effect=lambda item, snap: self._fire()), \
                mock.patch("sys.stderr"):
            self.rules._on_fast_state(None)
            self.assertTrue(started.wait(3))
            if quit_rig:
                experiment_control.shutdown_rig(
                    [self.rules, self.session], disconnect,
                    stop_active_session=self.session.stop_active_session)
            else:
                self.session._stop_session()
        self.assertEqual(callers, [threading.current_thread()])
        self.assertFalse(self.session.is_active())
        self.assertIsNotNone(self.session._manifest.t_end)
        if quit_rig:
            self.assertEqual(disconnected, [self.session._manifest.t_end])
            root.after_cancel.assert_called_once_with("poll")
        else:
            scheduled[0]()  # Tk can now service the scheduled poll
            self.assertEqual(statuses, ["Send failed: simulated broker failure"])
        sock.sendall.assert_called_once_with(b"R21,300\n")
        self.assertEqual(self.rules._send_fails, 1)
        [row] = self._rules_csv()[1:]
        self.assertEqual(row[3], "suppressed")
        self.assertEqual(json.loads(row[7])["reason"], "send_failed")
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)
        self.assertIn(session_notes.AUTO_SEND_FAILED, json.dumps(self._summary()["notes"]))

    def test_a_failed_reward_send_leaves_one_suppressed_row_and_shows_it(self):
        """A rule reward whose command does not reach the wire leaves one
        ``suppressed`` row in the session's rule-event file and is not counted
        as water. It also raises the red error badge, adds an
        ``auto:send_failed`` session note (plus the badge's one
        ``auto:rig_error`` per session) and a ``send_fail:1`` counter on the
        status line, as Phase 3 does (docs/decisions/0268, 0238, 0255)."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.dispatcher._send = lambda _cmd: False     # the broker link is down
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))

        [row] = self._rules_csv()[1:]
        self.assertEqual(row[2:7], ["", "suppressed", "p2a_well_stem", "2", ""])
        self.assertEqual(json.loads(row[7]),
                         {"reason": "send_failed", "intended": "prime"})
        self.assertEqual(self.rules.session_reward_pulses(), [])
        # What the Session panel's polls pick up while recording.
        self.session._drain_interventions()
        self.session._note_new_rig_errors()
        [err] = runtime_errors.entries()
        self.assertEqual(err.source, "rules_reward_send")
        self.assertEqual(err.count, 1)
        self.assertEqual(err.last_text,
                         "R21,300 (prime) not sent - no water counted")
        notes = self.session._notelog.entries()
        self.assertEqual([e.tag for e in notes],
                         [session_notes.AUTO_SEND_FAILED,
                          session_notes.AUTO_RIG_ERROR])
        self.assertEqual(notes[0].text,
                         "Reward prime send failed (not on the wire) - "
                         "R21,300 not delivered, no water counted")
        self.rules._poll()
        self.assertIn("send_fail:1", self.rules._status_var.get())
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)
        self.assertEqual(len(self._rules_csv()), 2)    # header + that one row

    def test_a_suppressed_reward_by_the_rate_limit_is_not_a_send_failure(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.dispatcher._clock = lambda: 5.0           # two fires 0 ms apart
        self._rule_reward()
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))
        self.session._drain_interventions()
        self.session._note_new_rig_errors()
        self.assertEqual(runtime_errors.entries(), [])
        self.assertEqual(self.session._notelog.entries(), [])
        self.rules._poll()
        self.assertNotIn("send_fail", self.rules._status_var.get())

    def test_send_fail_counter_restarts_at_arm_and_at_start(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.dispatcher._send = lambda _cmd: False
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))
        self.rules._poll()
        self.assertIn("send_fail:1", self.rules._status_var.get())
        self.rules._on_enable()                        # a re-arm that succeeds
        self.rules._poll()
        self.assertNotIn("send_fail", self.rules._status_var.get())
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))
        self.session._start_session()
        self.rules._poll()
        self.assertNotIn("send_fail", self.rules._status_var.get())

    def test_the_no_dispatcher_path_reports_a_failed_or_raising_send(self):
        """The path used without the shared dispatcher (test setups only;
        ADR-0238) treats a send that returns False or raises as failed, and
        reports it the same way (docs/decisions/0268)."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.rules._dispatcher = None

        def boom(_cmd):
            raise OSError("socket closed")

        for send in (lambda _cmd: False, boom):
            self.rules._send = send
            self.rules._dispatch_reward(
                FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(self.rules.session_reward_pulses(), [])
        self.session._drain_interventions()
        self.assertEqual(runtime_errors.get("rules_reward_send").count, 2)
        self.assertEqual(
            [e.tag for e in self.session._notelog.entries()],
            [session_notes.AUTO_SEND_FAILED] * 2)
        self.rules._poll()
        self.assertIn("send_fail:2", self.rules._status_var.get())

    # ----------------------- a rule-event write that failed (ADR-0269)
    def test_session_file_that_cannot_be_opened_keeps_warning_all_session(self):
        """The session's rules_<id>.csv cannot be opened: the log line warns
        and keeps warning after the next rule event writes to a loose
        track_logs/ file (named as such); the red badge has a write failure,
        so the session gets one auto:write_failed note. The Session panel's
        status line is left alone (ADR-0245). Stop releases it."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        with mock.patch("tmaze.ui.rules_view.open", create=True,
                        side_effect=PermissionError("locked")):
            self.session._start_session()
        sid = self.session._session_id
        warn = f"!! DISK WRITE FAILED: rules_{sid}.csv - data not saved !!  "
        self.assertIsNone(self.rules.current_log_path())
        self.assertEqual(self.rules._log_status_line(), warn + "log: off")

        self._rule_reward()                    # goes to a loose file
        loose = os.path.basename(self.rules.current_log_path())
        self.assertNotEqual(loose, f"rules_{sid}.csv")
        self.assertEqual(self.rules._log_status_line(),
                         warn + f"log: {loose} (loose, not in the bundle)")
        self._rule_reward()
        self.rules._poll()
        self.assertTrue(self.rules._log_status.get().startswith(warn))
        self.assertEqual(self.rules.session_reward_pulses(),
                         [(2, 300.0), (2, 300.0)])   # water still counted
        loose_path = self.rules.current_log_path()

        err = runtime_errors.get("rules_log_file")
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)
        self.assertEqual(err.last_text,
                         f"rules_{sid}.csv: PermissionError: locked")
        # One note from the badge, and one from the tab naming the loose
        # file, since the screen forgets it at Stop.
        self.session._drain_interventions()
        self.session._note_new_rig_errors()
        self.session._note_new_rig_errors()
        self.assertEqual(
            sorted(e.text for e in self.session._notelog.entries()
                   if e.tag == session_notes.AUTO_WRITE_FAILED),
            [f"rule events go to the loose file track_logs/{loose}, "
             "not to the bundle",
             f"rules_log_file: rules_{sid}.csv: PermissionError: locked"])
        self.assertNotIn("DISK WRITE FAILED", self.session._status_var.get())

        self.session._stop_session()
        self.assertEqual(self.rules._log_status_line(), "log: off")
        # After Stop the rows are still in the loose file, and the bundle's
        # notes say where.
        with open(loose_path, newline="", encoding="utf-8") as fh:
            self.assertEqual(len(list(csv.reader(fh))), 3)   # header + 2
        with open(os.path.join(self.session._session_dir, "summary",
                               f"notes_{sid}.jsonl"), encoding="utf-8") as fh:
            self.assertIn(f"track_logs/{loose}", fh.read())

    def test_a_loose_file_that_cannot_be_opened_either(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        with mock.patch("tmaze.ui.rules_view.open", create=True,
                        side_effect=PermissionError("locked")):
            self.session._start_session()
            self._rule_reward()
        sid = self.session._session_id
        self.assertIsNone(self.rules.current_log_path())
        line = self.rules._log_status_line()
        self.assertTrue(line.startswith("!! DISK WRITE FAILED: "), line)
        self.assertEqual(sorted(self.rules._write_errors),
                         ["loose", "session"])
        self.assertIn(f"rules_{sid}.csv", line)
        self.assertEqual(self.rules.session_reward_pulses(), [(2, 300.0)])
        self.assertEqual(runtime_errors.get("rules_log_file").count, 2)
        # The disk recovers: the loose file opens, the session file stays
        # in the warning until Stop.
        self._rule_reward()
        self.assertEqual(self.rules._write_errors,
                         {"session": f"rules_{sid}.csv"})
        self.assertIn("(loose, not in the bundle)",
                      self.rules._log_status_line())

    def test_a_send_failure_between_sessions_is_not_noted_in_the_next(self):
        """A send that fails while no session records (Rules armed before
        Start) shows on the badge and the counter, but the Session panel
        drops its queued note at Start, so it cannot land in the next
        session - perhaps another rat's (docs/decisions/0268)."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.dispatcher._send = lambda _cmd: False
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(runtime_errors.get("rules_reward_send").count, 1)
        self.rules._poll()
        self.assertIn("send_fail:1", self.rules._status_var.get())
        self.session._start_session()
        self.session._drain_interventions()
        self.assertEqual(
            [e.tag for e in self.session._notelog.entries()
             if e.tag == session_notes.AUTO_SEND_FAILED], [])
        # A failure after Start is noted as before.
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", "prime"))
        self.session._drain_interventions()
        self.assertEqual(
            [e.tag for e in self.session._notelog.entries()
             if e.tag == session_notes.AUTO_SEND_FAILED],
            [session_notes.AUTO_SEND_FAILED])

    def test_a_row_that_cannot_be_written_warns_until_the_next_good_row(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        sid = self.session._session_id
        writer = self.rules._log_writer

        def refuse(_row):
            raise OSError("disk full")

        self.rules._log_writer = SimpleNamespace(writerow=refuse)
        self._rule_reward()
        self.assertEqual(
            self.rules._log_status_line(),
            f"!! DISK WRITE FAILED: rules_{sid}.csv - data not saved !!  "
            f"log: rules_{sid}.csv")
        self.assertEqual(runtime_errors.get("rules_log_file").last_text,
                         f"rules_{sid}.csv: OSError: disk full")
        self.rules._log_writer = writer
        self._rule_reward()
        self.assertEqual(self.rules._log_status_line(), f"log: rules_{sid}.csv")
        self.session._stop_session()
        self.assertEqual(len(self._rules_csv()), 2)   # header + the good row

    def test_a_clean_session_shows_no_write_warning(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.rules._poll()
        self.assertNotIn("DISK WRITE FAILED", self.rules._log_status.get())
        self.assertIsNone(runtime_errors.get("rules_log_file"))

    # ------------------------------- the task interface (ADR-0265)
    def test_the_rules_tab_answers_every_task_question(self):
        self.assertEqual(self.rules.mode, session_meta.MODE_RULES)
        for name in task_interface.TASK_METHODS:
            self.assertTrue(callable(getattr(self.rules, name, None)), msg=name)

    def test_armed_registry_is_the_roster_copy_read_at_arm(self):
        # Before the first arm: animals.json as it is at each ask.
        self.assertIsNone(self.rules.armed_registry().normalize("601"))
        self._write_roster({"600": None, "601": None})
        self.assertEqual(self.rules.armed_registry().normalize("601"), "601")
        self._write_roster({"600": None})
        self._ready()
        reg = self.rules.armed_registry()
        self.assertEqual(reg.normalize("600"), "600")
        time.sleep(0.02)                     # a file time after the arm's stamp
        self._write_roster({"600": None, "601": None})   # saved after the arm
        self.assertIs(self.rules.armed_registry(), reg)
        self.assertIsNone(reg.normalize("601"))
        self.assertEqual(self.rules.start_checks().files_changed, ["animals.json"])
        self.assertIs(self.rules.start_checks().prepared, self.rules._run.prepared)

    def test_on_stop_disarms_and_closes_the_file(self):
        self._ready()
        self.rules.set_session_context("600_x", out_dir=self.tmp)
        self.assertIsNotNone(self.rules.current_log_path())
        self.assertEqual(self.rules.on_stop(), "rules disarmed")
        self.assertFalse(self.rules.is_armed())
        self.assertIsNone(self.rules.current_log_path())
        self.assertIsNone(self.rules.on_stop())        # nothing armed now

    def test_the_rules_answers_for_the_bundle(self):
        self._ready()
        self.rules.set_session_context("600_x", out_dir=self.tmp)
        self._rule_reward(ms=300, port=2)
        self.assertEqual(self.rules.stream_paths(), {
            bundle_audit.RULES_TASK_STREAM:
                os.path.join(self.tmp, "rules_600_x.csv")})
        self.assertEqual(self.rules.manifest_provenance(),
                         {"rules": self.rules.resolved_settings()})
        name, archived = self.rules.config_copy()
        with open(self.rules_path, "rb") as fh:
            self.assertEqual((name, archived), ("rules.json", fh.read()))
        self.assertEqual(self.rules.stage_label(), "Phase 2a")
        self.assertEqual(self.rules.summary_inputs(None), {
            "reward_port": 2, "session_mode": session_meta.MODE_RULES,
            "rules_pulses": [(2, 300)], "rules_first_reward_pulses": 0,
            "session_limit": None})
        self.assertIsNone(self.rules.current_trial_index())
        self.assertIsNone(self.rules.limit_reached())
        self.rules.on_stop()

    def test_rules_start_checks_the_id_against_the_rules_roster_copy(self):
        """Before ADR-0265 Start used Phase 3's copy, or the panel's own
        start-up copy, even in Rules mode."""
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [
                {"id": "600", "aliases": ["Rat 600"], "reward_ul": None}]}, fh)
        self.session._animals = AnimalRegistry([{"id": "700"}])
        self.animal = "Rat 600"
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._manifest.animal, "600")
        self.assertNotIn("not in registry", self.session._status_var.get())

    def test_the_gate_answer_and_its_text_come_from_one_list(self):
        self._load_profile_with_both_kinds_of_rule()
        self._ready()
        steps = (
            ("open", lambda: self.rules.apply(
                protocol.classify("0,MODE,FREEROAM"))),
            ("not Free Roam", lambda: self.rules.apply(
                protocol.classify("0,MODE,FULLTASK"))),
            ("no tracking", lambda: setattr(
                self.camera, "tracking_enabled", lambda: False)),
            ("no scale", lambda: setattr(self.rules, "_scale", Scale())),
            ("unticked", lambda: self.rules._enable_var.set(False)))
        for label, change in steps:
            change()
            block = self.rules._gate_block()
            if label == "open":
                self.assertIsNone(block)
            self.assertEqual(self.rules._gate_open(), block is None, msg=label)
            self.assertEqual(
                self.rules._gate_reason(),
                "ARMED: firing enabled" if block is None
                else task_gate.gated_text(block) if block else "", msg=label)
        self.assertEqual(block, "")

    def test_a_raising_stop_answer_requires_retry_and_records_the_failure(self):
        def on_stop():
            raise RuntimeError("disarm broke")

        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        with mock.patch.object(self.rules, "on_stop", on_stop), \
                mock.patch("sys.stderr"):
            self.session._stop_session()
        self.assertTrue(self.session.is_stopping())
        self.assertIn("Stop incomplete", self.session._status_var.get())
        self.assertIsNone(self.session._manifest.t_end)
        self.session._stop_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("rules disarmed", self.session._status_var.get())
        [err] = runtime_errors.entries()
        self.assertEqual((err.source, err.last_text),
                         ("rules_task", "on_stop: RuntimeError: disarm broke"))
        self.assertIn("rules_task: on_stop: RuntimeError: disarm broke",
                      json.dumps(self._summary()["notes"]))
        self.assertIsNone(self.rules.current_log_path())
        self.assertFalse(self.rules.is_armed())

    def test_a_crashing_rules_check_refuses_start(self):
        self._ready()
        with mock.patch.object(self.rules, "armed_animal",
                               side_effect=KeyError("rat")), \
                mock.patch("sys.stderr"):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertEqual(
            self.session._status_var.get(),
            "blocked: the Rules tab could not check its settings - untick "
            "and re-tick Arm; if it repeats, report it")
        title, message = self.showwarning.call_args[0]
        self.assertEqual(title, "Session - check failed")
        self.assertIn("KeyError: 'rat'", message)
        self.assertIn("Untick and re-tick Arm (Rules tab)", message)
        self.assertEqual(self.phase3.calls, [])

    def _start_with_raising(self, name):
        """Start with the Rules tab's ``name`` answer raising; returns the
        badge entry. The session starts all the same."""
        def broken(*_args, **_kwargs):
            raise RuntimeError("tab broke")
        broken.__name__ = name

        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        with mock.patch.object(self.rules, name, broken), \
                mock.patch("sys.stderr"):
            self.session._start_session()
        self.assertTrue(self.session.is_active())
        [err] = runtime_errors.entries()
        self.assertEqual(err.source, "rules_task")
        return err

    def test_a_raising_tie_in_starts_with_rules_unavailable(self):
        err = self._start_with_raising("set_session_context")
        self.assertEqual(err.last_text,
                         "set_session_context: RuntimeError: tab broke")
        self.assertIn("Rules unavailable", self.session._status_var.get())
        self.session._stop_session()
        self.assertIn("rules_task: set_session_context: RuntimeError: tab broke",
                      json.dumps(self._summary()["notes"]))

    def test_a_raising_provenance_answer_starts_without_the_rules_block(self):
        err = self._start_with_raising("manifest_provenance")
        self.assertEqual(err.last_text,
                         "manifest_provenance: RuntimeError: tab broke")
        self.session._stop_session()
        self.assertNotIn("rules", self._manifest()["provenance"])
        self.assertIn("rules_task: manifest_provenance: RuntimeError: tab broke",
                      json.dumps(self._summary()["notes"]))

    def test_a_raising_summary_answer_says_so_in_the_summary(self):
        def broken(_ctx):
            raise RuntimeError("tab broke")
        broken.__name__ = "summary_inputs"

        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        with mock.patch.object(self.rules, "summary_inputs", broken), \
                mock.patch("sys.stderr"):
            self.session._stop_session()
        summary = self._summary()
        self.assertEqual(summary["session_mode"], "rules")
        notes = json.dumps(summary["notes"])
        self.assertIn(session_start.task_data_missing_text("rules"), notes)
        self.assertIn("rules_task: summary_inputs: RuntimeError: tab broke",
                      notes)

    def _two_roster_copies(self):
        """The Rules tab's roster knows rat 600 by the alias "Rat 600"; the
        panel's start-up copy knows neither."""
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [
                {"id": "600", "aliases": ["Rat 600"], "reward_ul": None}]}, fh)
        self.session._animals = AnimalRegistry([{"id": "700"}])

    def test_armed_for_another_rat_reads_the_rules_roster_copy(self):
        """Armed as "Rat 600", started as "600": the same rat by the Rules
        copy (no refusal), two different ids by the panel's copy."""
        self._two_roster_copies()
        self.animal = "Rat 600"
        self._ready()
        self.animal = "600"
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.showwarning.assert_not_called()

    def test_the_bench_question_reads_the_rules_roster_copy(self):
        self._two_roster_copies()
        self.animal = "Rat 600"
        self._ready()
        self.session._bench_var.set(True)
        self.answers.append(False)
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        [message] = self.asked
        self.assertIn("the Animal ID is rat 600", message)

    def test_start_checks_the_id_against_the_roster_read_at_arm(self):
        """The id is checked against animals.json as the arm read it, not
        the panel's start-up copy. (Start used to be possible before any
        arm; it now needs the rules armed, docs/decisions/0281.)"""
        self._two_roster_copies()
        self.animal = "Rat 600"
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._manifest.animal, "600")
        self.assertNotIn("not in registry", self.session._status_var.get())

    # ------------------------------- one-off first reward (ADR-0272)
    def _use_first_reward(self, session_limit=None, **fields):
        """Phase 1 with the first reward ticked, picked in the Phase
        dropdown, and the rat's tracked position fed through the tab's own
        actuation step (``_walk``)."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase1"]["rules"][0].update(
            first_reward=True, **fields)
        if session_limit:
            config["profiles"]["phase1"]["session_limit"] = session_limit
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        self.rules._reload_rules()
        self._pick_profile(self._PHASE1_LABEL)
        self._start_walk()

    def _start_walk(self):
        from tests.test_well_reward import make_zone_map
        from tmaze.core.maze_state import MazeStateEstimator, MazeStateParams
        self._est = MazeStateEstimator(make_zone_map(),
                                       MazeStateParams(min_dwell_ticks=1))
        self._t = 0.0

    def _arm(self):
        self._ready()
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self.assertTrue(self.rules._gate_open(), msg=self.rules._gate_reason())

    def _walk(self, *pts):
        """The rat at each position in turn, one tracked frame each, through
        the tab's actuation step with the gate as the tab sees it now."""
        from tests.test_well_reward import tr
        for pt in pts:
            state = self._est.update(tr(*pt), self._t)
            snap = rules_view._GateSnapshot(
                gate_open=self.rules._gate_open(), needs_task=True)
            self.rules._process_act_item(
                ("frame", SimpleNamespace(state=state, track_result=None,
                                          mono_ts=self._t)), snap)
            self._t += 0.1

    def _visit(self):
        """Out to the stem and back to the well."""
        from tests.test_well_reward import P_HUB, P_STEM
        self._walk(P_STEM, P_HUB)

    def _events(self):
        return [r[3] for r in self._rules_csv()[1:]]

    def test_delayed_departure_cannot_unlock_next_animals_first_reward(self):
        from tmaze.core.maze_state import HUB, IN_WELL, RatState

        self._write_roster({"600": None, "601": None})
        self._use_first_reward()
        self._arm()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        first = self.session._session_dir
        with delayed_departure(self.rules) as old:
            self.session._stop_session()
            before = contents(first)
            self.animal = "601"
            self._arm()
            self.session._start_session()
            self.assertTrue(self.session.is_active())
            self.rules._publish_gate_snapshot()

        # First seen at the well: 601 must leave and return in its own run.
        well = RatState(zone=HUB, substate=IN_WELL, valid=True, confidence=1.0)
        send_frames(self.rules, old, tracked(well))
        self.assertEqual(self.sent, [])
        send_frames(self.rules, tracked(old.state), tracked(well))
        self.assertEqual(self.sent, ["R21,300"])
        self.session._stop_session()
        self.assertEqual(self._events(), ["first_reward"])
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
        self.assertEqual(contents(first), before)

    def test_first_reward_waits_for_start_and_is_counted(self):
        self._use_first_reward()
        self._arm()
        self._visit()                                  # armed, not recording
        self.assertEqual(self.sent, [])
        self.session._start_session()
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self._visit()                                  # never a second one
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._events(), ["first_reward"])
        water = self._summary()["estimated_water"]
        self.assertEqual(water["pulses"], 1)
        self.assertEqual(water["first_reward_pulses"], 1)

    def test_first_reward_is_once_per_recording_through_rule_changes(self):
        """A re-arm inside the recording does not make the first reward owed
        again; Save, Reload and a phase switch are refused while it records
        (docs/decisions/0281), so they cannot either."""
        self._use_first_reward()
        self._arm()
        self.session._start_session()
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.rules._enable_var.set(False)
        self.rules._on_enable()
        self._visit()                                  # gate shut
        self._arm()
        self._visit()
        self.rules._enable_var.set(False)
        self.rules._on_enable()
        self.rules._save_rules()
        self.rules._reload_rules()
        self._pick_profile(_RULES_JSON["profiles"]["phase2a"]["label"])
        self.assertEqual(self.rules._active_profile, "phase1")
        self._arm()
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]
                         ["first_reward_pulses"], 1)

    def test_the_next_recording_gets_its_own_first_reward(self):
        self._use_first_reward()
        for stamp in ("20261214_110000", "20261214_110001"):
            self._arm()
            with at_second(stamp):
                self.session._start_session()
            self.assertTrue(self.session.is_active())
            self._visit()
            self.session._stop_session()
            self.assertEqual(self._events(), ["first_reward"])
        self.assertEqual(len(self.sent), 2)

    def test_a_first_reward_that_did_not_go_out_stays_owed(self):
        from tests.test_well_reward import P_HUB
        self._use_first_reward()
        self._arm()
        self.session._start_session()
        self.dispatcher._send = lambda _cmd: False
        self._visit()
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or True
        self._walk(P_HUB)                              # same visit: not yet
        self.assertEqual(self.sent, [])
        self._visit()                                  # next arrival
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._events(), ["suppressed", "first_reward"])
        water = self._summary()["estimated_water"]
        self.assertEqual((water["pulses"], water["first_reward_pulses"]),
                         (1, 1))

    def test_a_rat_at_the_well_at_start_must_leave_and_come_back(self):
        from tests.test_well_reward import P_HUB
        self._use_first_reward()
        self._arm()
        self._walk(P_HUB)
        self.session._start_session()
        self._walk(*[P_HUB] * 5)                       # stays put
        self.assertEqual(self.sent, [])
        self._visit()
        self.assertEqual(len(self.sent), 1)

    def test_a_first_reward_stopped_by_the_minimum_gap_stays_owed(self):
        self._use_first_reward()
        self._arm()
        self._rule_reward()                            # before Start
        self.session._start_session()
        self.dispatcher._clock = lambda: self._clock   # gap not yet over
        self._visit()
        self._clock += 5.0
        self._visit()
        self.session._stop_session()
        self.assertEqual(self._events(), ["suppressed", "first_reward"])
        self.assertEqual(self._summary()["estimated_water"]
                         ["first_reward_pulses"], 1)

    def test_a_blocked_earned_reward_leaves_the_first_reward_owed(self):
        self._use_first_reward()
        self._arm()
        self.session._start_session()
        self.dispatcher._send = lambda _cmd: False
        self.rules._dispatch_reward(
            FireReward(2, 300, "p1_well_choice", "prime"))
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or True
        self._visit()
        self.session._stop_session()
        self.assertEqual(self._events(), ["suppressed", "first_reward"])

    def test_first_reward_topups_are_counted_with_it(self):
        from tests.test_well_reward import P_HUB
        self._use_first_reward(first_reward_max_topups=1)
        self._arm()
        self.session._start_session()
        self._visit()
        self._walk(*[P_HUB] * 6)                       # past the cooldown
        snap = rules_view._GateSnapshot(gate_open=True, needs_task=True)
        for _ in range(2):                             # the second is over
            self.rules._process_act_item(               # the top-up limit
                ("lick", "1,L,2,1", self._t - 0.09), snap)
            self._t += 1.0
        self.session._stop_session()
        self.assertEqual(self._events(), ["first_reward", "first_reward_topup"])
        water = self._summary()["estimated_water"]
        self.assertEqual((water["pulses"], water["first_reward_pulses"]),
                         (2, 2))

    def test_an_earned_reward_first_uses_up_the_first_reward(self):
        self._use_first_reward()
        self._arm()
        self.session._start_session()
        self._rule_reward()                            # earned, sent first
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._events(), ["prime", "first_reward_skipped"])
        water = self._summary()["estimated_water"]
        self.assertEqual((water["pulses"], water["first_reward_pulses"]),
                         (1, 0))

    def test_a_profile_without_it_writes_no_first_reward_rows(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(self._events(), ["prime"])
        self.assertEqual(self._summary()["estimated_water"]
                         ["first_reward_pulses"], 0)

    def _editor_vars(self):
        [row] = self.rules._editor_rows
        return row["vars"]

    def _choose(self, key):
        self.rules._profile_cmb.current(self.rules._profile_keys.index(key))
        self.rules._on_profile_change()

    def test_duplicate_and_renamed_labels_never_choose_the_procedure(self):
        config = json.loads(json.dumps(_RULES_JSON))
        for profile in config["profiles"].values():
            profile["label"] = "Same"
        self._write_rules(config)
        self.assertEqual(len(set(self.rules._profile_cmb["values"])), 2)
        for key in ("phase2a", "phase1"):
            self._choose(key)
            self.assertEqual(self.rules._shown.proposed.procedure, key)
        config["profiles"]["phase1"]["label"] = "Renamed"
        self._write_rules(config)
        self.assertEqual(self.rules._shown.proposed.procedure, "phase1")
        del config["profiles"]["phase1"]
        self._write_rules(config)
        self._ready()
        self.assertFalse(self.rules.is_armed())

    def test_real_selector_discards_drafts_before_refresh_even_after_round_trip(self):
        self._write_roster({"600": None, "601": None})
        task = TaskControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera, pipeline=_FakePipeline(),
            dispatcher=self.dispatcher, send=lambda cmd: True,
            rules_cls=lambda *args, **kw: RulesControlView(*args, animals_path=self.roster_path, **kw))
        self.addCleanup(task.close)
        view = task.rules
        view.bind_liquid(self.session._reward_type_var)
        task._animal_var.set("600")
        for change in ("601", "", "6", "free"):
            view._edit_session()
            old = view._editor_rows[0]["vars"]["reward_ul"]
            old.set("50")
            self.assertTrue(view._shown.proposed.values()["edits"])
            if change == "free":
                task._show(task._panels[-1][0])
                task._show(task._panels[0][0])
            else:
                task._animal_var.set(change)
                task._animal_var.set("600")
            old.set("51")
            self.assertEqual(view._shown.proposed.values()["edits"], {})
            self.assertIsNone(view._editing)
        self.assertEqual(self.sent, [])

    def test_each_shipped_procedure_preview_command_and_bundle_agree(self):
        from tests.test_well_reward import LEFT_LAP, P_RCHOICE
        config = json.loads((Path(__file__).parents[1] / "rules.json").read_bytes())
        self._write_rules(config)
        self.assertEqual(len(self.rules._profile_keys), 6)
        for index, key in enumerate(self.rules._profile_keys):
            with self.subTest(key=key), at_second(f"20261215_1000{index:02}"):
                self._choose(key)
                self.sent.clear()
                self._start_walk()
                shown = self.rules._shown.proposed
                values = shown.values()
                self.assertEqual(shown.procedure, key)
                self.assertEqual(values["edits"], {})
                self.assertEqual(self.sent, [])
                self._arm()
                self.assertEqual(self.rules._run.prepared.proposed, shown)
                self.session._start_session()
                self.assertTrue(self.session.is_active(), self.session._status_var.get())
                self._walk(*LEFT_LAP[:3])
                self.assertEqual(self.sent, [])
                self._walk(LEFT_LAP[3])
                if key != "phase1":
                    self.assertEqual(self.sent, ["R21,365"])
                self._walk(*LEFT_LAP[4:])
                self.assertEqual(self.sent, ["R21,365"])
                for _ in range(5):
                    self._walk(*LEFT_LAP[1:])
                if key == "phase2b":
                    self.assertIn(len(self.sent), (3, 4, 5))
                else:
                    self.assertEqual(len(self.sent), 6)
                before = len(self.sent)
                self._walk(*LEFT_LAP[1:3], P_RCHOICE, *LEFT_LAP[4:])
                self.assertEqual(len(self.sent), before + 1)
                for n in range(len(self.sent)):
                    self._serial(f"{1000 + n},REWARD,2,MANUAL,365")
                self.session._stop_session()
                record = self._read_json("config", "session_settings_used.json")
                self.assertEqual(record["settings"], values["settings"])
                self.assertEqual(record["guidance"], values.get("guidance"))
                self.assertEqual(record["procedure"], key)
                self.assertEqual(self._manifest()["provenance"]["rules"]["rewards"][0]["pulse_ms"], 365)
                self.assertEqual(self._summary()["reward_liquid"], "sucrose_10pct")
                self.assertFalse([i for i in self._audit().issues
                                  if i.check in ("config", "identity") and i.severity == bundle_audit.ERROR])

    def test_habituation_free_reward_and_changed_width_use_the_same_plan(self):
        self._write_rules(json.loads((Path(__file__).parents[1] / "rules.json").read_bytes()))
        self._choose("pilot_habituation")
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._start_walk()
        self._arm()
        self.session._start_session()
        self._visit()
        self._visit()
        self.assertEqual(self.sent, ["R21,275"])
        self.assertEqual(self._manifest()["provenance"]["rules"]["rewards"][0]["pulse_ms"], 275)
        self.assertEqual(next(r["value"] for k, r in self._used_rows().items()
                              if k.endswith(".pulse_ms")), 275)
        self.session._stop_session()
        self.assertEqual(self.rules._shown.proposed.values()["edits"], {})
        self.assertIn("365 ms", self.rules._reward_var.get())

    def test_cap_boundaries_undo_and_off_keep_unrelated_edits(self):
        self._edit()
        self._editor_vars()["max_topups"].set("4")
        db = self.rules._editor_rows[0]["debias"]["vars"]
        for mode, field in (("fixed", "n"), ("uniform", "min"), ("uniform", "max")):
            db["mode"].set(mode)
            for invalid in ("-1", "0"):
                db[field].set(invalid)
                self._ready()
                self.assertFalse(self.rules.is_armed())
            db[field].set("1")
            self.assertIsNotNone(self.rules._shown)
        db["min"].set("2")
        self._ready()
        self.assertFalse(self.rules.is_armed())
        db["mode"].set("none")
        shown = self.rules._shown
        self.assertEqual(shown.proposed.values()["edits"], {"rules.p2a_well_stem.max_topups": 4})
        self.rules._undo(shown, "rules.p2a_well_stem.max_topups")
        self.assertEqual(self.rules._shown.proposed.values()["edits"], {})

    def test_edited_cap_of_one_withholds_repeats_then_resets_on_side_change(self):
        from tests.test_well_reward import LEFT_LAP, P_RCHOICE, P_RRETURN, P_HUB
        for n, mode in enumerate(("fixed", "uniform", "none")):
            with self.subTest(mode=mode), at_second(f"20261215_1200{n:02}"):
                self._edit()
                db = self.rules._editor_rows[0]["debias"]["vars"]
                db["mode"].set(mode)
                for field in ("n", "min", "max"):
                    db[field].set("1")
                self.sent.clear()
                self._start_walk()
                self._arm()
                self.session._start_session()
                self.assertTrue(self.session.is_active())
                self._walk(*LEFT_LAP)
                for _ in range(5):
                    self._walk(*LEFT_LAP[1:])
                count = 6 if mode == "none" else 1
                self.assertEqual(len(self.sent), count)
                self._walk(*LEFT_LAP[1:3], P_RCHOICE, P_RRETURN, P_HUB)
                self.assertEqual(len(self.sent), count + 1)
                record = self._read_json("config", "session_settings_used.json")
                self.assertEqual(record["settings"], self.rules._shown.proposed.values()["settings"])
                self.session._stop_session()

    def test_failed_required_writes_leave_partial_folder_and_disarm(self):
        from tmaze.core.session import session_config
        for n, failed in enumerate(("session_settings_used.json", "reward_calibration.csv",
                                    "rules.json", "config_snapshot.json")):
            writer = "_atomic_json" if failed == "config_snapshot.json" else "_atomic_bytes"
            real = getattr(session_config, writer)

            def fail(path, data):
                if Path(path).name == failed:
                    raise OSError("disk full")
                return real(path, data)

            with self.subTest(failed=failed), at_second(f"20261215_1100{n:02}"):
                self._arm()
                with mock.patch.object(session_config, writer, fail):
                    self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertFalse(self.rules.is_armed())
                self.assertFalse(self.camera._recording)
                self.assertTrue(Path(self.recordings, f"600_20261215_1100{n:02}", "config").is_dir())
                self.assertIsNone(self.session._session_dir)
                self.assertIn("Start failed", self.session._status_var.get())
                self.assertEqual(self.sent, [])

    def test_recalibration_between_animals_reaches_log_stop_and_registry(self):
        from tests.test_well_reward import LEFT_LAP
        for n, (port, changed) in enumerate(((0, True), (2, True), (0, False), (2, False))):
            with self.subTest(port=port, changed=changed), at_second(f"20261215_1300{n:02}"):
                calibration = Path(self.cal_path)
                calibration.write_text(_CALIBRATION_CSV, encoding="utf-8")
                reward_volume.reload_calibration(self.cal_path)
                name = "left" if port == 0 else "center"
                new = (f"{name},sucrose_10pct,300,55,10,550,2026-12-15,RJ,\n"
                       f"{name},sucrose_10pct,400,75,10,750,2026-12-15,RJ,\n")
                rows = "".join(line for line in _CALIBRATION_CSV.splitlines(True)
                               if not line.startswith(name + ",sucrose_10pct,"))
                calibration.write_text(rows + new, encoding="utf-8")
                if not changed:
                    reward_volume.reload_calibration(self.cal_path)
                self.rules._ports[0].set("10% sucrose")
                self._edit()
                self._editor_vars()["port"].set(str(port))
                self._start_walk()
                self.sent.clear()
                self._arm()
                self.session._start_session()
                self.assertTrue(self.session.is_active())
                # A later disk edit must not change estimates during the run.
                calibration.write_text(_CALIBRATION_CSV, encoding="utf-8")
                self._walk(*LEFT_LAP)
                self.assertEqual(self.sent, [f"R{port}1,305"])
                self._serial(f"1000,REWARD,{port},MANUAL,305")
                self.session.note_operator_reward(300, port=port)
                self.session.note_operator_pulse(port, 1, 300, counted=True)
                self.assertEqual(self.session._pulse_log.rows[-1].ul, 55.0)
                self._serial(f"2000,REWARD,{port},MANUAL,300")
                self.session._stop_session()
                [prime] = [row for row in self._rules_csv()[1:] if row[3] == "prime"]
                self.assertEqual(json.loads(prime[7])["volume_ul"], 56.0)
                self.assertEqual(self._summary()["estimated_water"]["ul"], 56.0)
                self.assertEqual(self._summary()["manual_water"]["ul"], 55.0)
                row, _ = session_registry.bundle_row(self.session._session_dir)
                self.assertEqual((row["task_reward_ml"], row["manual_reward_ml"]), (0.056, 0.055))
                self._assert_clean_audit()

    def test_shared_save_refuses_negative_topups_without_changing_disk(self):
        before = Path(self.rules_path).read_bytes()
        for field in ("max_topups", "first_reward_max_topups"):
            self.rules._edit_shared()
            self._editor_vars()[field].set("-1")
            self.rules._save_rules()
            self.assertEqual(Path(self.rules_path).read_bytes(), before)
            self.assertIn(field, self.showerror.call_args[0][1])
            self.askokcancel.assert_not_called()
        self.rules._edit_shared()
        self._editor_vars()["max_topups"].set("0")
        self._editor_vars()["first_reward_max_topups"].set("0")
        self.rules._save_rules()
        [rule] = json.loads(Path(self.rules_path).read_bytes())["profiles"]["phase2a"]["rules"]
        self.assertEqual((rule["max_topups"], rule["first_reward_max_topups"]), (0, 0))

    def test_shared_pilot_can_clear_cap_and_keep_it_off_across_other_edits(self):
        self._write_rules(json.loads((Path(__file__).parents[1] / "rules.json").read_bytes()))
        for key in ("pilot_guided", "pilot_independent"):
            self._choose(key)
            self.rules._edit_shared()
            self.rules._limit_vars["max_rewards"].set("")
            self.rules._save_rules()
            self.assertIsNone(self.rules._profiles[key]["session_limit"]["max_rewards"])
            self.rules._edit_shared()
            self._editor_vars()["max_topups"].set("1")
            self.rules._save_rules()
            profile = json.loads(Path(self.rules_path).read_bytes())["profiles"][key]
            self.assertEqual(profile["session_limit"], {"max_rewards": None, "max_minutes": 45})
            self.assertEqual(profile["rules"][0]["max_topups"], 1)
            self.assertEqual(self.rules._shown.proposed.values()["guidance"]["benchmark_earned"], 105)
            self.rules._edit_shared()
            self.rules._limit_vars["max_rewards"].set("125")
            self.rules._save_rules()
            self.assertEqual(self.rules._profiles[key]["session_limit"]["max_rewards"], 125)

    def test_raw_port_declaration_required_even_if_dispatcher_normalizes(self):
        for liquid in ("", "sucrose", "water"):
            self.session._reward_type_var.set(liquid)
            self._ready()
            self.assertFalse(self.rules.is_armed())
        self.session._reward_type_var.set("10% sucrose")
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            fh.write("left,sucrose_10pct,300,55,10,550,2026-12-15,RJ,\n")
            fh.write("left,sucrose_10pct,400,75,10,750,2026-12-15,RJ,\n")
        self._edit()
        self._editor_vars()["port"].set("0")
        for liquid in ("", "water", "sucrose"):
            self.rules._ports[0].set(liquid)
            self._ready()
            self.assertFalse(self.rules.is_armed())
        self.rules._ports[0].set("10% sucrose")
        self._ready()
        self.assertTrue(self.rules.is_armed())
        self.assertEqual(self.rules._armed_rewards[0].port, 0)

    def test_the_editor_shows_the_values_that_run(self):
        """No display guesses: a field the file leaves out shows its table
        value (docs/decisions/0282)."""
        config = json.loads(json.dumps(_RULES_JSON))
        rule = config["profiles"]["phase2a"]["rules"][0]
        del rule["pulse_ms"], rule["max_topups"]
        self._write_rules(config)
        v = self._editor_vars()
        self.assertNotIn("pulse_ms", v)
        self.assertEqual((v["max_topups"].get(),
                          v["nonstem_reward_prob"].get(),
                          v["first_reward_max_topups"].get(),
                          v["reward_ul"].get()),
                         ("3", "1.0", "0", str(_RULE["reward_ul"])))

    def test_save_writes_complete_rules(self):
        self.rules._edit_shared()
        self._editor_vars()["max_topups"].set("4")     # one change to save
        self.rules._save_rules()                       # Phase 2a, box off
        with open(self.rules_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        [rule] = saved["profiles"]["phase2a"]["rules"]
        self.assertEqual(list(rule), ["id", "template"] + list(
            rules_defaults.RULE_TABLES[rules_defaults.WELL_TEMPLATE]))
        self.assertIs(rule["first_reward"], False)
        self.assertEqual(rule["reward_ul"], _RULE["reward_ul"])
        rules_defaults.check_unknown_keys(saved)
        self.assertEqual(saved["profiles"]["phase1"], _RULES_JSON["profiles"]["phase1"])
        # The bundle's copy follows the save.
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(self.rules.config_copy()[1], fh.read())

    def test_legacy_save_never_fills_in_hidden_pilot_rewards(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "rules.json")
        for missing in (None, "max_topups", "first_reward", "first_reward_max_topups"):
            with self.subTest(missing=missing):
                with open(path, encoding="utf-8") as fh:
                    config = json.load(fh)
                guided = config["profiles"]["pilot_guided"]
                if missing:
                    del guided["rules"][0][missing]
                self._write_rules(config)
                self.assertIn("pilot_guided", self.rules._profiles)
                self.rules._edit_shared()
                self._editor_vars()["max_topups"].set("2")
                self.rules._save_rules()
                with open(self.rules_path, encoding="utf-8") as fh:
                    saved = json.load(fh)["profiles"]
                self.assertEqual(saved["phase2a"]["rules"][0]["max_topups"], 2)
                self.assertEqual(saved["pilot_guided"], guided)
                if missing:
                    with self.assertRaisesRegex(ValueError, missing):
                        rules_defaults.pilot_guidance("pilot_guided", saved["pilot_guided"])

    def test_save_refuses_newer_pilot_edits_before_or_during_confirmation(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "rules.json")
        with open(path, encoding="utf-8") as fh:
            original = json.load(fh)
        def disable_free_reward(*args):
            with open(self.rules_path, encoding="utf-8") as fh:
                disk = json.load(fh)
            disk["profiles"]["pilot_habituation"]["rules"][0]["first_reward"] = False
            with open(self.rules_path, "w", encoding="utf-8") as fh:
                json.dump(disk, fh)
            return True  # confirm the proposed Phase 2a change

        for during_dialog in (False, True):
            with self.subTest(during_dialog=during_dialog):
                self._write_rules(original)
                self.rules._edit_shared()
                self._editor_vars()["max_topups"].set("2")
                self.askokcancel.reset_mock()
                self.showerror.reset_mock()
                if during_dialog:
                    self.askokcancel.side_effect = disable_free_reward
                else:
                    disable_free_reward()
                self.rules._save_rules()
                self.askokcancel.side_effect = None
                with open(self.rules_path, encoding="utf-8") as fh:
                    saved = json.load(fh)["profiles"]
                self.assertIs(saved["pilot_habituation"]["rules"][0]["first_reward"], False)
                self.assertEqual(saved["phase2a"]["rules"][0]["max_topups"], 1)
                self.assertEqual(self.askokcancel.called, during_dialog)
                self.assertIn("Reload rules.json", self.showerror.call_args[0][1])
                self.rules._reload_rules()
                self.rules._edit_shared()
                self._editor_vars()["max_topups"].set("2")
                self.rules._save_rules()
                with open(self.rules_path, encoding="utf-8") as fh:
                    saved = json.load(fh)["profiles"]
                self.assertIs(saved["pilot_habituation"]["rules"][0]["first_reward"], False)
                self.assertEqual(saved["phase2a"]["rules"][0]["max_topups"], 2)

    def test_save_cannot_recreate_missing_rules_from_the_editor(self):
        self.rules._edit_shared()
        self._editor_vars()["max_topups"].set("2")
        os.remove(self.rules_path)
        self.rules._save_rules()
        self.assertFalse(os.path.exists(self.rules_path))
        self.assertIn("Reload rules.json", self.showerror.call_args[0][1])

    def test_an_emptied_volume_box_cannot_erase_protocol_volume(self):
        self._set_profile_reward_ul(70.0)
        self.rules._edit_shared()
        self._editor_vars()["reward_ul"].set("")
        self.rules._save_rules()
        with open(self.rules_path, encoding="utf-8") as fh:
            [rule] = json.load(fh)["profiles"]["phase2a"]["rules"]
        self.assertEqual(rule["reward_ul"], 70.0)

    def test_an_emptied_number_box_is_refused(self):
        self.rules._edit_shared()
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        self._editor_vars()["max_topups"].set("")
        self.showerror.reset_mock()
        self.rules._save_rules()
        self.assertIn("max_topups is empty",
                      self.showerror.call_args[0][1])
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    # ------------------------------------- upcoming session (ADR-0293)
    def _edit(self):
        self.rules._reset_editor()
        self.rules._edit_session()

    def _untick(self):
        self.rules._enable_var.set(False)
        self.rules._on_enable()

    def _loaded_rule(self, profile="phase2a"):
        return self.rules._config["profiles"][profile]["rules"][0]

    def test_preview_shows_the_procedure_and_refuses_roster_conflicts(self):
        self._write_roster({"600": 70.0})
        self._set_profile_reward_ul(50.0)
        self.rules._poll()
        [row] = self.rules._editor_rows
        box = row["widgets"]["reward_ul"]
        self.assertEqual(float(row["vars"]["reward_ul"].get()), 50)
        self.assertIsNone(self.rules._shown)
        self.assertEqual(str(box.cget("state")), "disabled")
        self._write_roster({"600": 50.0, "601": 60.0})
        self.rules._form_changed()
        self.rules._edit_session()
        self.assertEqual(float(row["vars"]["reward_ul"].get()), 50)
        self.assertEqual(str(box.cget("state")), "normal")
        self.animal = "601"
        self.rules._poll()
        self.assertIsNone(self.rules._editing)
        self.assertIsNone(self.rules._shown)
        self.assertIn("Roster reward differs", self.rules._reward_var.get())

    def test_session_arm_runs_and_records_only_the_differences(self):
        self._write_roster({"600": 70.0})
        self._pick_profile(self._PHASE1_LABEL)
        self._set_profile_reward_ul(70.0)
        with open(self.rules_path, "rb") as fh:
            on_disk = fh.read()
        self._edit()
        v = self._editor_vars()
        v["reward_ul"].set("50")
        v["nonstem_reward_prob"].set("0.25")
        self._ready()
        self.assertTrue(self.rules.is_armed())
        self.assertEqual(self._armed_widths(), [self._width_for(50.0)])
        self.assertEqual(
            self.rules._engine.rules[0]._trigger.nonstem_reward_prob, 0.25)
        self.assertIn("50 uL", self.rules._reward_var.get())
        # Nothing was saved: the file and the loaded rules are unchanged.
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), on_disk)
        self.assertEqual(self._loaded_rule("phase1")["nonstem_reward_prob"],
                         0.4)
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.rules.resolved_settings()["nonstem_reward_prob"],
                         0.25)
        record = self._read_json("config", "session_settings_used.json")
        self.assertEqual(record["settings_from"], "plan")
        rows = self._used_rows()

        def row(name):
            return rows[name]["value"], rows[name]["source"]

        self.assertEqual(row("rules.active_profile"), ("phase1", "selection"))
        self.assertEqual(row("rules.p1_well_choice.reward_ul"), (50.0, "session"))
        self.assertEqual(row("rules.p1_well_choice.pulse_ms"),
                         (self._width_for(50.0), "reward_calibration.csv"))
        self.assertEqual(row("rules.p1_well_choice.nonstem_reward_prob"),
                         (0.25, "session"))
        self.assertEqual(row("rules.p1_well_choice.template")[1], "rules.json")
        self.assertEqual(row("defaults.global_min_interval_ms"),
                         (500, "rules.json"))
        self.assertFalse(rows["animals.reward_ul"]["in_effect"])
        armed = self._manifest()["provenance"]["rules"]["rewards"][0]
        self.assertEqual((armed["reward_ul"], armed["source"]),
                         (50.0, "reward_calibration.csv"))
        self.session._stop_session()
        # After Stop the run is dropped: the engine is back on the file's
        # values and the switch on Files at the next look.
        self.assertIsNone(self.rules._run)
        self.assertEqual(
            self.rules._engine.rules[0]._trigger.nonstem_reward_prob, 0.4)
        self.rules._poll()
        self.assertIsNone(self.rules._editing)
        self.assertEqual(self._editor_vars()["nonstem_reward_prob"].get(),
                         "0.4")

    def test_a_tab_value_the_rig_cannot_use_refuses_the_arm(self):
        def set_debias_n_empty(v):
            db = self.rules._editor_rows[0]["debias"]["vars"]
            db["mode"].set("fixed")
            db["n"].set("")

        for label, change, want in (
                ("empty", lambda v: v["max_topups"].set(""),
                 "max_topups is empty"),
                ("text", lambda v: v["max_topups"].set("abc"),
                 "is not a whole number"),
                ("debias", set_debias_n_empty, "debias n is empty")):
            self._edit()
            change(self._editor_vars())
            self.showerror.reset_mock()
            self._ready()
            self.assertFalse(self.rules.is_armed(), msg=label)
            self.assertIsNone(self.rules._run, msg=label)
            message = self.showerror.call_args[0][1]
            self.assertIn(want, message, msg=label)
            self.assertIn("not armed", message)

    def test_invalid_volume_refused_for_session_and_shared_procedure(self):
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        for raw in ("0", "-5", ""):
            self._edit()
            v = self._editor_vars()
            self.assertNotIn("pulse_ms", v)
            v["reward_ul"].set(raw)
            self.showerror.reset_mock()
            self._ready()
            self.assertFalse(self.rules.is_armed(), msg=raw)
            self.showerror.assert_called()
            self.showerror.reset_mock()
            self.rules._edit_shared()
            self._editor_vars()["reward_ul"].set(raw)
            self.rules._save_rules()
            self.showerror.assert_called()
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_bad_tab_limit_refuses_the_arm(self):
        self._edit()
        self.rules._limit_vars["max_rewards"].set("lots")
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIsNone(self.rules._run)
        message = self.showerror.call_args[0][1]
        self.assertIn("max_rewards", message)
        self.assertIn("The rules were not armed.", message)

    def test_a_tab_volume_that_cannot_be_sized_refuses_the_arm(self):
        for label, liquid, ul, want in (
                ("wrong liquid", "water", "50", "Expected sucrose_10pct"),
                ("zero", "sucrose_10pct", "0", "reward_ul")):
            self.session._reward_type_var.set(liquid)
            self._edit()
            self._editor_vars()["reward_ul"].set(ul)
            self.showerror.reset_mock()
            self._ready()
            self.assertFalse(self.rules.is_armed(), msg=label)
            self.assertIsNone(self.rules._run, msg=label)
            self.assertIn(want, self.showerror.call_args[0][1], msg=label)

    def test_a_retick_inside_a_recording_keeps_the_tab_run(self):
        self._pick_profile(self._PHASE1_LABEL)
        self._edit()
        v = self._editor_vars()
        v["reward_ul"].set("50")
        v["nonstem_reward_prob"].set("0.25")
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self._untick()
        self.rules._enable_var.set(True)
        self.rules._on_enable()
        self.assertTrue(self.rules.is_armed())
        self.assertEqual(self.rules._run.prepared.proposed.values()["edits"]
                         ["rules.p1_well_choice.reward_ul"], 50)
        self.assertEqual(self._armed_widths(), [self._width_for(50.0)])
        self.assertEqual(
            self.rules._engine.rules[0]._trigger.nonstem_reward_prob, 0.25)

    def test_under_files_every_box_is_greyed_and_the_phase_can_change(self):
        self._pick_profile(self._PHASE1_LABEL)
        self.rules._poll()
        self.assertIsNone(self.rules._editing)
        [row] = self.rules._editor_rows
        for key, w in [*row["widgets"].items(),
                       *row.get("debias", {}).get("widgets", {}).items()]:
            self.assertEqual(str(w.cget("state")), "disabled", msg=key)
        for w in self.rules._limit_widgets:
            self.assertEqual(str(w.cget("state")), "disabled")
        for w in (*self.rules._panel._buttons, self.rules._reload_btn,
                  self.rules._shared_btn):
            self.assertEqual(str(w.cget("state")), "normal")
        self.assertEqual(str(self.rules._profile_cmb.cget("state")),
                         "readonly")
        self._pick_profile("Phase 2a - stem-gated choice (prime at choice)")
        self.assertEqual(self.rules._active_profile, "phase2a")

    def test_a_save_with_nothing_changed_writes_nothing(self):
        self.rules._edit_shared()
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        self.rules._save_rules()
        self.assertIn("nothing to save", self.showinfo.call_args[0][1])
        self.askokcancel.assert_not_called()
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_an_unreadable_roster_blocks_session_edits(self):
        self._edit()
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self._editor_vars()["reward_ul"].set("50")
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.assertIsNone(self.rules._shown)

    def test_a_tab_limit_is_the_one_the_recording_runs(self):
        self._edit()
        self.rules._limit_vars["max_rewards"].set("2")
        self._ready()
        self.session._start_session()
        self.assertEqual(self.rules.resolved_settings()["session_limit"],
                         {"max_rewards": 2, "max_minutes": None})
        self.assertEqual(self._used_rows()["session_limit.max_rewards"],
                         {"setting": "session_limit.max_rewards", "value": 2,
                          "source": "session"})
        self._rule_reward()
        self._rule_reward()
        self.assertEqual(self.rules.limit_reached()["max_rewards"], 2)
        self.assertNotIn("session_limit", self.rules._profiles["phase2a"])

    def test_under_tab_a_roster_change_after_arm_still_blocks_start(self):
        """The roster is not used under Tab, but Start still refuses after
        it changed since Arm (owner: shared by default, ADR-0281)."""
        self._edit()
        self._ready()
        time.sleep(0.02)
        self._write_roster({"600": 80.0})
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("animals.json changed since the rules were armed",
                      self.session._status_var.get())

    def test_an_emptied_debias_number_is_refused_at_save(self):
        self.rules._edit_shared()
        db = self.rules._editor_rows[0]["debias"]["vars"]
        db["mode"].set("uniform")
        db["min"].set("")
        self.rules._save_rules()
        self.assertIn("debias min is empty", self.showerror.call_args[0][1])
        self.askokcancel.assert_not_called()

    def test_the_switch_and_editor_lock_while_armed(self):
        self._edit()
        self._ready()
        self.rules._poll()
        [row] = self.rules._editor_rows
        locked = [*self.rules._panel._buttons, self.rules._reload_btn,
                  self.rules._save_rules_btn, *row["widgets"].values(),
                  *self.rules._limit_widgets]
        for w in locked:
            self.assertEqual(str(w.cget("state")), "disabled")
        self.assertEqual(str(self.rules._profile_cmb.cget("state")),
                         "disabled")
        self._untick()
        self.rules._poll()
        self.assertEqual(self.rules._editing, "session")
        for w in (*self.rules._panel._buttons, self.rules._reload_btn,
                  row["widgets"]["max_topups"]):
            self.assertEqual(str(w.cget("state")), "normal")

    def _day_switch_animal(self, *, refresh_first):
        """R1: leave A's 50 uL edit on screen, select B, then prepare B."""
        self._write_roster({"600": None, "601": None})
        self.rules._poll()
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self.animal = "601"
        if refresh_first:
            self.rules._poll()
        self._ready()
        self.rules._poll()
        self.assertEqual(self.rules.armed_animal(), "601")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual(self._armed_widths(), [reward["pulse_ms"]])
        return reward["pulse_ms"]

    def test_day_shaping_switch_after_refresh(self):
        self.assertEqual(self._day_switch_animal(refresh_first=True), 300)

    def test_day_shaping_switch_before_refresh(self):
        self.assertEqual(self._day_switch_animal(refresh_first=False), 300)

    def test_an_animal_change_drops_the_armed_run_immediately(self):
        self.rules._poll()
        self._edit()
        self._ready()
        self.animal = "601"
        self.rules._poll()
        self.assertFalse(self.rules.is_armed())
        self._untick()
        self.rules._poll()
        self.assertIsNone(self.rules._editing)

    def test_untick_outside_a_recording_drops_a_tab_run(self):
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._ready()
        self.assertEqual(self._armed_widths(), [self._width_for(50.0)])
        self._untick()
        self.assertIsNone(self.rules._run)
        self.assertFalse(self.rules._rewards_sized)
        self.assertEqual(self._editor_vars()["reward_ul"].get(), "50")
        self.rules._reset_editor()
        self._ready()                                  # the file: 300 ms typed
        self.assertEqual(self._armed_widths(), [300])

    def test_a_phase_change_or_reload_discards_the_draft(self):
        self._edit()
        self._editor_vars()["max_topups"].set("9")
        self._pick_profile(self._PHASE1_LABEL)
        self.assertIsNone(self.rules._editing)
        v = self._editor_vars()
        self.assertEqual(v["max_topups"].get(), "1")
        self.assertEqual(v["nonstem_reward_prob"].get(), "0.4")
        self.assertEqual(str(self.rules._editor_rows[0]["widgets"]
                             ["max_topups"].cget("state")), "disabled")
        # Reload refills the same way.
        v["max_topups"].set("9")
        self.rules._reload_rules()
        self.assertIsNone(self.rules._editing)
        self.assertEqual(self._editor_vars()["max_topups"].get(), "1")

    def test_save_lists_the_changes_and_cancel_writes_nothing(self):
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        self.rules._edit_shared()
        self._editor_vars()["max_topups"].set("4")
        self.askokcancel.return_value = False
        self.rules._save_rules()
        message = self.askokcancel.call_args[0][1]
        self.assertIn("Active animals: 600", message)
        self.assertIn("profiles.phase2a.rules.p2a_well_stem.max_topups: "
                      "1 -> 4", message)
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertEqual(self._loaded_rule()["max_topups"], 1)
        self.askokcancel.return_value = True
        self.rules._save_rules()
        with open(self.rules_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(
            saved["profiles"]["phase2a"]["rules"][0]["max_topups"], 4)
        self.assertEqual(self._loaded_rule()["max_topups"], 4)

    def test_session_draft_cannot_be_saved_as_a_shared_procedure(self):
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self.rules._save_rules()
        self.askokcancel.assert_not_called()
        self.rules._edit_shared()
        self.assertEqual(float(self._editor_vars()["reward_ul"].get()), _RULE["reward_ul"])
        with open(self.rules_path, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(
            saved["profiles"]["phase2a"]["rules"][0]["reward_ul"], _RULE["reward_ul"])

    def test_a_failed_save_changes_nothing_in_memory(self):
        """A Save refused for one bad box leaves the loaded rules as they
        were, so the next Files arm runs the file's values."""
        self.rules._edit_shared()
        v = self._editor_vars()
        v["max_topups"].set("7")
        self.rules._limit_vars["max_rewards"].set("lots")
        self.rules._save_rules()
        self.assertIn("Nothing saved", self.showerror.call_args[0][1])
        self.assertEqual(self._loaded_rule()["max_topups"], 1)
        self.assertNotIn("session_limit", self.rules._profiles["phase2a"])
        self.rules._reset_editor()
        self._ready()
        built = self.rules._run.prepared.proposed.values()["config"]
        self.assertEqual(
            built["profiles"]["phase2a"]["rules"][0]["max_topups"], 1)
        self.assertNotIn("session_limit", built["profiles"]["phase2a"])

    # ------------------------------- shaping session limit (ADR-0273)
    def _use_limit(self, profile="phase2a", **block):
        """The test rules.json with a session limit on ``profile``, loaded
        as a Reload would."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"][profile]["session_limit"] = block
        self._write_rules(config)

    def _write_rules(self, config):
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(config, fh)
        self.rules._reload_rules()

    def _fire(self, reason="prime"):
        """A rule fire of ``reason``; True when it reached the wire."""
        before = len(self.sent)
        self.rules._dispatch_reward(
            FireReward(2, 300, "p2a_well_stem", reason))
        return len(self.sent) > before

    def _cap_notes(self):
        self.session._drain_interventions()
        return self._auto_notes(session_notes.AUTO_CAP_REACHED)

    def test_no_reward_is_sent_after_the_limit(self):
        self._use_limit(max_rewards=3, max_minutes=45)
        self._ready()
        self.session._start_session()
        for _ in range(3):
            self.assertIsNone(self.rules.limit_reached())
            self._rule_reward()
        hit = self.rules.limit_reached()
        self.assertEqual((hit["reason"], hit["rewards"], hit["max_rewards"]),
                         ("rewards", 3, 3))
        # The last reward keeps its lick top-up, and the rules still run.
        self._rule_reward(reason="topup")
        self.assertFalse(self.rules._limit_stopped())
        # The next earned reward is refused and stops the rules; after it a
        # top-up and a first reward are refused too.
        for reason in ("prime", "topup", "first_reward"):
            self.assertFalse(self._fire(reason), reason)
        self.assertEqual(len(self.sent), 4)
        self.assertEqual(self.rules._gate_reason(),
                         task_gate.gated_text(
                             "session cap reached - remove rat, Stop session"))
        self.session._update_cap_alert()
        self.assertEqual(self.session._start_btn.cget("text"),
                         "STOP SESSION - cap reached")
        [note] = self._cap_notes()
        self.assertTrue(note.text.startswith(
            "session cap reached (3 rewards): 3 rewards in "), note.text)
        self.assertTrue(note.text.endswith("- remove rat, Stop session"))
        self.session._stop_session()
        rows = self._rules_csv()[1:]
        self.assertEqual([r[3] for r in rows],
                         ["prime"] * 3 + ["session_limit_reached", "topup"]
                         + ["suppressed"] * 3)
        for row in rows[-3:]:
            self.assertEqual(json.loads(row[7])["reason"], "session_limit")
        summary = self._summary()
        self.assertEqual(summary["estimated_water"]["pulses"], 4)
        self.assertEqual(summary["session_limit"]["reached"]["reason"],
                         "rewards")
        self.assertEqual(summary["session_limit"]["rewards"], 3)
        self.assertEqual(self._manifest()["provenance"]["rules"]
                         ["session_limit"],
                         {"max_rewards": 3, "max_minutes": 45})
        self._assert_clean_audit()
        self.assertIsNone(self.rules.limit_reached())   # no recording now

    def test_topups_and_rewards_before_start_do_not_count(self):
        self._use_limit(max_rewards=2)
        self._ready()
        self._rule_reward()                            # before Start
        self.session._start_session()
        for _ in range(4):
            self.assertTrue(self._fire("topup"))
        self.assertIsNone(self.rules.limit_reached())
        self.assertTrue(self._fire("prime"))
        self.assertTrue(self._fire("first_reward"))
        self.assertEqual(self.rules.limit_reached()["rewards"], 2)
        self.assertTrue(self._fire("topup"))           # the last one's
        self.assertFalse(self._fire("prime"))
        self.assertFalse(self._fire("topup"))

    def test_a_failed_send_does_not_count(self):
        self._use_limit(max_rewards=1)
        self._ready()
        self.session._start_session()
        self.dispatcher._send = lambda _cmd: False
        self._fire("prime")
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or True
        self.assertIsNone(self.rules.limit_reached())
        self.assertTrue(self._fire("prime"))
        self.assertIsNotNone(self.rules.limit_reached())

    def test_the_limit_holds_through_rule_changes(self):
        """The limit taken at Start stays for the recording: a re-arm keeps
        it, and Save, a phase switch and a Reload of a file with another
        limit are refused while it records (docs/decisions/0281)."""
        self._use_limit(max_rewards=2)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.rules._enable_var.set(False)
        self.rules._on_enable()
        self.rules._save_rules()
        self.assertIn("Nothing saved", self.showinfo.call_args[0][1])
        self._pick_profile(self._PHASE1_LABEL)         # no limit there
        self.assertEqual(self.rules._active_profile, "phase2a")
        self._use_limit(max_rewards=10)                # Reload refused
        self._ready()
        self.assertEqual(self.rules._limit.rewards, 1)
        self.assertEqual(self.rules.resolved_settings()["session_limit"],
                         {"max_rewards": 2, "max_minutes": None})
        self._rule_reward()
        self.assertEqual(self.rules.limit_reached()["max_rewards"], 2)
        self.assertFalse(self._fire())

    def test_a_new_recording_starts_a_fresh_limit(self):
        self._use_limit(max_rewards=1)
        for stamp in ("20261214_110000", "20261214_110001"):
            self._ready()
            with at_second(stamp):
                self.session._start_session()
            self.assertTrue(self.session.is_active())
            self._rule_reward()
            self.assertFalse(self._fire())
            self.session._stop_session()
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(self._cap_notes()), 0)    # a new notes log
        self.assertEqual(self._summary()["session_limit"]["rewards"], 1)

    def test_the_time_limit_fires_with_no_reward_due(self):
        self._use_limit(max_rewards=150, max_minutes=45)
        self._ready()
        self.session._start_session()
        self.rules._poll()
        self.assertIsNone(self.rules.limit_reached())
        self.rules._limit.t0_mono -= 45 * 60           # 45 minutes later
        self.rules._poll()
        hit = self.rules.limit_reached()
        self.assertEqual((hit["reason"], hit["rewards"]), ("time", 0))
        self.assertEqual(len(self._cap_notes()), 1)
        self.rules._poll()                             # still one note
        self.assertEqual(len(self._cap_notes()), 1)
        self.assertIn("CAP REACHED (45:00 min)", self.rules._status_var.get())
        self.assertFalse(self._fire())

    def test_stop_retry_cannot_expire_a_live_shaping_budget(self):
        self._check_limit_at_stop(44)

    def test_stop_retry_keeps_a_limit_reached_before_the_last_poll(self):
        self._check_limit_at_stop(45)

    def _check_limit_at_stop(self, minutes):
        self._use_limit(max_rewards=150, max_minutes=45)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.rules._limit.t0_mono -= minutes * 60
        with mock.patch.object(self.rules, "finish_pending", return_value=False):
            self.session._stop_session()
        cutoff = self.session._stopping_at
        with mock.patch.object(rules_view, "time", wraps=time) as delayed:
            delayed.monotonic.return_value = cutoff["mono"] + 120
            self.rules._poll()
            self.session._stop_session()
        summary = self._summary()
        self.assertEqual(summary["estimated_water"]["pulses"], 1)
        hit = summary["session_limit"]["reached"]
        rows = [r for r in self._rules_csv()[1:] if r[3] == "session_limit_reached"]
        if minutes < 45:
            self.assertIsNone(hit)
            self.assertEqual(rows, [])
        else:
            self.assertEqual(hit["iso"], cutoff["iso"])
            self.assertEqual(hit["elapsed_s"],
                             round(cutoff["mono"] - self.rules._limit.t0_mono, 1))
            self.assertEqual(len(rows), 1)
            self.assertAlmostEqual(float(rows[0][1]), cutoff["wall"], places=5)

    def test_the_status_line_counts_down(self):
        self._use_limit(max_rewards=150, max_minutes=45)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.rules._poll()
        self.assertIn("cap: 1/150 \u00b7 0:00/45:00",
                      self.rules._status_var.get())

    def test_a_profile_without_a_limit_is_unchanged(self):
        self._ready()
        self.session._start_session()
        for _ in range(5):
            self._rule_reward()
        self.rules._poll()
        self.assertIsNone(self.rules.limit_reached())
        self.assertNotIn("cap:", self.rules._status_var.get())
        self.session._stop_session()
        self.assertEqual(self._events(), ["prime"] * 5)
        self.assertEqual(self._cap_notes(), [])
        self.assertIsNone(self._summary()["session_limit"])
        self._assert_clean_audit()

    def test_a_limit_the_rig_cannot_read_refuses_arming(self):
        self._use_limit(max_rewards=-1)
        self.assertIn("max_rewards", self.rules._load_error)
        self._ready()
        self.assertFalse(self.rules.is_armed())
        self.showerror.assert_called()

    def test_the_editor_saves_the_limit_and_an_empty_box_removes_it(self):
        self._use_limit(max_rewards=150, max_minutes=45)
        self.assertEqual(self.rules._limit_vars["max_rewards"].get(), "150")
        self.rules._edit_shared()
        self.rules._limit_vars["max_minutes"].set("")
        self.rules._save_rules()
        with open(self.rules_path, encoding="utf-8") as fh:
            prof = json.load(fh)["profiles"]["phase2a"]
        self.assertEqual(prof["session_limit"], {"max_rewards": 150})
        self.rules._edit_shared()
        self.rules._limit_vars["max_rewards"].set("")
        self.rules._save_rules()
        with open(self.rules_path, encoding="utf-8") as fh:
            prof = json.load(fh)["profiles"]["phase2a"]
        self.assertNotIn("session_limit", prof)

    def test_the_editor_refuses_a_bad_limit(self):
        self._use_limit(max_rewards=150)
        self.rules._edit_shared()
        self.rules._limit_vars["max_rewards"].set("lots")
        self.rules._save_rules()
        self.showerror.assert_called()
        with open(self.rules_path, encoding="utf-8") as fh:
            prof = json.load(fh)["profiles"]["phase2a"]
        self.assertEqual(prof["session_limit"], {"max_rewards": 150})

    def test_through_the_rules_the_last_reward_keeps_its_topups_then_stop(self):
        """The rules running on frames and licks, not a direct call: after the
        limit the last reward's top-up goes, the next reward is refused, and
        the rules then do nothing more (like the cued task after its cap)."""
        from tests.test_well_reward import P_HUB
        self._use_first_reward(session_limit={"max_rewards": 1},
                               first_reward_max_topups=2)
        self._arm()
        self.session._start_session()
        self._visit()                                  # first reward = 1
        self.assertEqual(self.rules.limit_reached()["reason"], "rewards")
        self.assertTrue(self.rules._gate_open(), self.rules._gate_reason())
        self._walk(*[P_HUB] * 6)                       # past the cooldown

        def lick():
            snap = rules_view._GateSnapshot(
                gate_open=self.rules._gate_open(), needs_task=True)
            self.rules._process_act_item(
                ("lick", "1,L,2,1", self._t - 0.09), snap)
            self._t += 1.0

        lick()                                         # its top-up: sent
        self.assertEqual(len(self.sent), 2)
        self.assertFalse(self._fire("prime"))          # next reward: refused
        self.assertFalse(self.rules._gate_open())
        lick()                                         # rules stopped
        self._visit()
        self._walk(*[P_HUB] * 6)
        lick()
        self.assertEqual(len(self.sent), 2)
        self.session._stop_session()
        self.assertEqual(self._events(),
                         ["first_reward", "session_limit_reached",
                          "first_reward_topup", "suppressed"])
        limit = self._summary()["session_limit"]
        self.assertEqual(limit["rewards"], 2)          # the top-up counts

    def test_the_clock_starts_at_session_start_not_at_arm(self):
        self._use_limit(max_minutes=45)
        self._ready()
        self.rules._limit.t0_mono = 0.0                 # a stale arm-time value
        time.sleep(0.01)
        self.session._start_session()
        t0 = self.session._manifest.t0["mono"]
        self.assertEqual(self.rules._limit.t0_mono, t0)
        self.rules._enable_var.set(False)              # re-arm mid-recording
        self._ready()
        self._pick_profile(self._PHASE1_LABEL)
        self._pick_profile(_RULES_JSON["profiles"]["phase2a"]["label"])
        self._ready()
        self.assertEqual(self.rules._limit.t0_mono, t0)

    def test_solenoid_presses_do_not_count(self):
        self._use_limit(max_rewards=1)
        self._ready()
        self.session._start_session()
        for i in range(3):
            self.session.note_operator_reward(300, port=2)
            self.session.note_operator_pulse(2, 1, 300, counted=True)
            self._serial(f"{2000 + i},REWARD,2,MANUAL,300")
        self.assertEqual(self.rules._limit.rewards, 0)
        self.assertIsNone(self.rules.limit_reached())
        self.assertTrue(self._fire())

    def test_a_phase3_recording_never_shows_the_shaping_banner(self):
        self._use_limit(max_rewards=1)
        self._ready()
        self._rule_reward()                            # armed rules, no session
        self._phase3_selected_and_armed()
        self.phase3.limit_reached = lambda: None       # Phase 3 below its cap
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self._rule_reward()
        task_tab = SimpleNamespace(rules=self.rules)
        self.assertIsNone(experiment_control.rules_limit_reached(task_tab))
        self.session._update_cap_alert()
        self.assertNotIn("cap reached", self.session._start_btn.cget("text"))

    def test_shipped_limits_including_time_only_habituation(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "rules.json")
        with open(path, encoding="utf-8") as fh:
            profiles = json.load(fh)["profiles"]
        limits = {name: shaping_limit.parse_session_limit(p, name).as_dict()
                  for name, p in profiles.items()}
        self.assertEqual(limits.pop("pilot_habituation"),
                         {"max_rewards": None, "max_minutes": 20})
        self.assertEqual(limits, {
            name: {"max_rewards": 150, "max_minutes": 45}
            for name in ("phase1", "phase2a", "phase2b", "pilot_guided", "pilot_independent")})

    def test_the_rig_view_banner_sees_the_shaping_limit(self):
        from tmaze.ui.rig_view import RigView
        task_tab = SimpleNamespace(rules=self.rules)
        self._use_limit(max_rewards=1)
        self._ready()
        self.session._start_session()
        self.assertIsNone(experiment_control.rules_limit_reached(task_tab))
        self._rule_reward()
        hit = experiment_control.rules_limit_reached(task_tab)
        self.assertEqual(RigView._cap_banner_text(hit),
                         "CAP REACHED (1 rewards) - remove rat, Stop session")
        self.assertEqual(
            RigView._cap_banner_text(dict(hit, reason="time", max_minutes=45)),
            "CAP REACHED (45:00 min) - remove rat, Stop session")
        self.assertIsNone(experiment_control.rules_limit_reached(None))
        view = RigView(self.root, limit_getter=lambda: hit)
        self.addCleanup(view.close)
        self.assertEqual(view._cap_hit(), hit)


class _Child(task_interface.NoTask):
    """A stand-in task controller for the Task tab. It answers the Session
    panel's task questions (ADR-0265) as a missing tab would."""

    def __init__(self, parent, **_kwargs):
        super().__init__(session_meta.MODE_RULES)
        self._frame = tk.Frame(parent)
        self.disarmed = 0

    def widget(self):
        return self._frame

    def apply(self, info):
        pass

    def disarm(self):
        self.disarmed += 1

    def begin_shutdown(self):
        pass

    def release_for_switch(self):
        return True

    def prepare_shutdown(self):
        return True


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
                         ["Phase 3 Cued", "Rules Shaping", "Free Recording"])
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


class RigWindowWiringTest(unittest.TestCase):
    """The two links the rig window (experiment_control.main) makes between
    the Task tab and the Session panel (ADR-0245). main() itself needs the
    broker and the camera, so the links are small functions tested here with a
    real Task tab and a real Session panel."""

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        tmp = tempfile.mkdtemp(prefix="test_rig_wiring_")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        from tmaze.core import config_problems
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        for target, new in (
                ("tmaze.paths.prefs_path",
                 lambda: Path(os.path.join(tmp, "rig_prefs_test.json"))),
                ("tmaze.ui.session_controller.SESSION_META_DEFAULTS_PATH",
                 os.path.join(tmp, "session_meta_test.json"))):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        self.recordings = tmp

    def _panel(self, task_tab):
        session = SessionControlView(
            self.root, camera=None, phase3=None, send=lambda _cmd: None,
            recordings_root=self.recordings, animal_id=lambda: "000",
            **experiment_control.session_task_wiring(task_tab))
        self.addCleanup(session.close)
        return session

    def test_selector_reaches_the_session_panel_and_is_locked_by_it(self):
        session_ref = {}
        task = TaskControlView(
            self.root, phase3_cls=_Child, rules_cls=_Child,
            session_active=lambda: experiment_control.session_recording(
                session_ref))
        # The Task tab is built first: nothing is recording yet.
        self.assertFalse(experiment_control.session_recording(session_ref))
        session = session_ref["session"] = self._panel(task)

        self.assertIs(session._rules, task.rules)
        self.assertEqual(session._selected_mode(), "phase3")
        task._selector_var.set("Rules Shaping")
        task._on_select()
        self.assertEqual(session._selected_mode(), "rules")

        # While the panel records, the selector cannot be moved.
        session._active = True
        self.addCleanup(setattr, session, "_active", False)
        self.assertTrue(experiment_control.session_recording(session_ref))
        task._selector_var.set("Phase 3 Cued")
        task._on_select()
        self.assertEqual(task.session_mode(), "rules")
        self.showinfo.assert_called_once()

    def test_no_task_tab_means_phase3_sessions_only(self):
        self.assertEqual(experiment_control.session_task_wiring(None),
                         {"rules": None, "session_mode": None})
        session = self._panel(None)
        self.assertIsNone(session._rules)
        self.assertEqual(session._selected_mode(), "phase3")

    def test_recording_lookup_tolerates_a_panel_without_the_method(self):
        self.assertFalse(experiment_control.session_recording(
            {"session": object()}))
        self.assertFalse(experiment_control.session_recording(
            {"session": None}))


if __name__ == "__main__":
    unittest.main()
