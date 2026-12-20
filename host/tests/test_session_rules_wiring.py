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
import itertools
import json
import os
from contextlib import nullcontext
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

from tests.test_session_day import (
    at_second, contents, delayed_departure, pending_send, send_frames, tracked,
    tracking_switch, walk)
from tests.test_session_phase3_wiring import _test_pipeline
from tmaze.core import protocol
from tmaze.core import rules_defaults, runtime_errors, task_gate
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.reward import deliveries, reward_volume, shaping_limit
from tmaze.core.reward import valve_liquids
from tmaze.core.reward.reward_dispatcher import RewardDispatcher
from tmaze.core.rules_engine import FireReward, Scale
from tmaze.core.session import (
    bundle_audit, recording_layout, session_meta, session_notes, session_registry,
    session_start, task_interface)
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.io.rig_io import RigClient
from tmaze.ui import experiment_control, rules_view, session_controller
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

    def begin_actuation(self):
        return time.monotonic()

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

    def start_tracking_log(self, path, header):
        # Like CameraView: header and column row at Start, rows until stop.
        if getattr(self, "_tracking_path", None):
            return False
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "x", encoding="utf-8") as fh:
            fh.writelines(f"# {k}: {v}\n"
                          for k, v in dict(header, tracking_on_at_start="yes").items())
            fh.write(",".join(recording_layout.TRACKING_COLUMNS) + "\n")
        self._tracking_path = path
        self._tracking_row()
        return True

    def _tracking_row(self):
        with open(self._tracking_path, "a", encoding="utf-8") as fh:
            fh.write(f"{time.time():.6f}\n")

    def stop_tracking_log(self):
        if getattr(self, "_tracking_path", None):
            self._tracking_row()
        self._tracking_path = None
        return True

    def start_recording(self, session_id, out_dir=None, session_t0=None,
                        animal=None, segment=None):
        self.segment = segment
        self._path = os.path.join(
            out_dir, recording_layout.segment_stem(session_id, segment or 1) + ".mkv")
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

    def recording_handoff(self, video):
        if self.current_recording_path() != video:
            raise RuntimeError("Video stopped during Start")
        return nullcontext()

    def stop_recording(self):
        self._recording = False
        self._sidecar_row()
        if self.companions:
            with open(os.path.splitext(self._path)[0] + "_camera_stats.json", "w",
                      encoding="utf-8") as fh:
                json.dump({"counters_this_recording": {"saved": self._frames}}, fh)


class _LeftoverPhase3(task_interface.NoTask):
    """Expose stale values so any use from a shaping session is observable."""
    def __init__(self):
        super().__init__(session_meta.MODE_PHASE3)
        self.calls = []

    def start_checks(self):
        self.calls.append("start_checks")
        return task_interface.StartChecks(problem="unavailable")

    def stage_label(self):
        return "Phase 3"

    def limit_reached(self):
        self.calls.append("limit_reached")
        return {"reason": "trials"}

    def manifest_provenance(self):
        self.calls.append("manifest_provenance")
        return {"cue_mapping": {"stale": True}}

    def summary_inputs(self, ctx):
        self.calls.append("summary_inputs")
        return {"water_target": {"stale": True}}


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
            pipeline=_test_pipeline(), send=send, dispatcher=self.dispatcher,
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
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))

    # ------------------------------------------------------------- helpers
    def _serial(self, line):
        """One firmware line arriving at the Session panel."""
        self.session.apply(protocol.classify(line))

    def _press(self, port, ms):
        """One Solenoid-test R2 press that reaches the wire (ADR-0307)."""
        return self.session.operator_press(
            port, 1, ms, send=lambda cmd, may_send=None: may_send())

    def _ready(self):
        """Both panels receive the board mode. Preview does not enable the worker."""
        self._serial("0,MODE,FREEROAM")
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self.rules.animal_changed()
        self.rules._form_changed()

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

    def _select_cued(self):
        """Use a real cued plan and worker, with this Rules tab still present."""
        from tests.test_session_day import SessionDay
        day = SessionDay()
        self.addCleanup(day.doCleanups)
        day.setUp()
        day._prepare()
        self.mode = "phase3"
        self.session = day.session
        self.session._rules = self.rules
        self.session._session_mode_getter = lambda: self.mode

    def _pick_profile(self, label):
        """The operator picks a phase in the Rules tab's Phase dropdown."""
        key = next(k for k, p in self.rules._profiles.items() if p.get("label") == label)
        self.rules._profile_cmb.current(self.rules._profile_keys.index(key))
        self.rules._on_profile_change()

    _PHASE1_LABEL = "Phase 1 - well + explore (choice credit)"

    # ---------------------------------------------------------- Start rules
    def test_rules_session_starts_without_phase3(self):
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.asked, [])               # armed: no question
        self.showwarning.assert_not_called()

    def test_missing_phase3_plan_is_not_a_rules_session(self):
        self.mode = "phase3"
        self.session._phase3 = task_interface.NoTask("phase3")
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.rules.command_permission())
        self.assertEqual(os.listdir(self.recordings), [])

    def test_start_refused_until_the_rig_reports_free_roam(self):
        self.rules._form_changed()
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

    def _running_widths(self):
        return [r.pulse_ms for r in self.rules._engine.rules]

    def test_conflicting_roster_refused_then_matching_protocol_runs(self):
        self._write_roster({"600": 70.0})
        self._set_profile_reward_ul(50.0)
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("Roster reward differs", self.rules._reward_var.get())
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.session._start_session()
        self.assertEqual(self._running_widths(), [365])
        line = self.rules._reward_var.get()
        self.assertIn("Reward 70 uL = 365 ms", line)
        # 300 ms is the rule type's own width, not typed (docs/decisions/0282).
        self.assertNotIn("ignored", line)
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")), "")
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual((reward["reward_ul"], reward["pulse_ms"],
                          reward["source"], reward["animal"]),
                         (70.0, 365, "reward_calibration.csv", "600"))

    def test_the_dummy_rat_gets_the_profile_volume(self):
        self.animal = "000"
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.session._start_session()
        self.assertEqual(self._running_widths(), [365])
        self.assertEqual(self.rules._run.prepared.proposed.selection.animal, "000")
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._manifest()["animal"], "000")

    def test_a_liquid_without_a_curve_cannot_start(self):
        self._set_profile_reward_ul(70.0)
        self.session.reward_declaration().set(valve_liquids.default_grid("water"))
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("Expected sucrose_10pct", self.rules._reward_var.get())
        self.assertIsNone(self.rules._run)
        self.assertFalse(self.rules._gate_open())

    def test_start_for_another_rat_is_refused(self):
        self._write_roster({"600": None, "601": None})
        self._ready()
        self.animal = "601"                            # box changed after preview
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("review", self.session._status_var.get())
        self.assertIsNone(self.rules.command_permission())
        self.assertEqual(os.listdir(self.recordings), [])
        self._ready()                                  # review the new plan
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual((reward["animal"], reward["reward_ul"]),
                         ("601", _RULE["reward_ul"]))

    def test_a_roster_saved_after_preview_blocks_start(self):
        self._ready()
        time.sleep(0.02)
        self._write_roster({"600": None, "601": None})
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("review", self.session._status_var.get())
        self.assertIsNone(self.rules.command_permission())
        self.assertEqual(os.listdir(self.recordings), [])
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_a_calibration_saved_after_preview_blocks_start(self):
        self._ready()
        time.sleep(0.02)
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            fh.write("center,sucrose_10pct,500,99,10,990,2026-12-09,RJ,\n")
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("review", self.session._status_var.get())

    def test_start_checks_calibration_bytes_even_when_file_time_is_unchanged(self):
        self._ready()
        path = Path(self.cal_path)
        before = path.stat()
        path.write_bytes(path.read_bytes().replace(b"300,55.", b"200,55."))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertEqual(dict(self.rules._shown.proposed.inputs)[path.name], path.read_bytes())
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.assertEqual(self._running_widths(), [200])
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
        self.assertEqual(self._running_widths(), [300])
        self.assertEqual(self._read_json("config", "session_settings_used.json")["edits"], {})

    def test_reviewing_the_liquid_keeps_the_shaping_reward_edit(self):
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._ready()
        liquids = self.session.reward_declaration()
        liquids.set(valve_liquids.default_grid("10% sucrose"))
        self.assertFalse(self.session.is_active())
        self.assertTrue(self.rules._shown.proposed.values()["edits"])
        self._ready()
        liquids.set(valve_liquids.default_grid("water"))
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.rules._shown)
        liquids.set(valve_liquids.default_grid("10% sucrose"))
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._running_widths(), [275])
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
        self.assertFalse(self.session.is_active())
        self.assertNotIn("Arm rules", self.showwarning.call_args.args[1])

    def _width_for(self, ul):
        return reward_volume.round_pulse_ms(reward_volume.pulse_ms_for_volume(
            ul, port=2, liquid="sucrose_10pct"))

    def test_refresh_during_recording_keeps_the_measured_width(self):
        """Revising the roster cannot change an installed plan."""
        self._write_roster({"600": 60.0})
        self._set_profile_reward_ul(60.0)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._running_widths(), [self._width_for(60.0)])
        self._write_roster({"600": 80.0})
        self.rules._form_changed()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._running_widths(), [self._width_for(60.0)])
        self.assertEqual([r[3] for r in self._rules_csv()[1:]
                          if r[3] == "reward_sized"], [])

    def test_an_unreadable_roster_refuses_even_a_known_profile(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self._set_profile_reward_ul(70.0)
        self._ready()
        self.session._start_session()
        self.assertIsNone(self.rules.command_permission())
        line = self.rules._reward_var.get()
        self.assertIn("Invalid animal assignment", line)
        self.assertEqual(str(self.rules._reward_lbl.cget("foreground")),
                         rules_view.REWARD_NOT_ROSTER_COLOUR)

    def test_unknown_and_retired_are_not_dry_runs(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 5, "animals": [{"id": "600", "active": False}]}, fh)
        for self.animal in ("600", "601", "Rat 000", ""):
            self._ready()
            self.assertFalse(self.session.is_active(), self.animal)

    def test_an_unreadable_calibration_cannot_use_cached_curve(self):
        self._set_profile_reward_ul(70.0)
        os.remove(self.cal_path)
        self._ready()
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_calibration.csv", self.rules._reward_var.get())
        os.remove(self.roster_path)
        self._ready()
        self.assertFalse(self.session.is_active())
        self.assertIn("animals.json", self.rules._reward_var.get())

    # --------------------------- skipped calibration rows (WP-4G8, ADR-0266)
    def _add_unusable_calibration_rows(self, n):
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            for _ in range(n):
                fh.write("center,sucrose_10pct,3OO,55,10,550,2026-12-10,XX,typo\n")

    def test_invalid_calibration_rows_prevent_start(self):
        self._set_profile_reward_ul(70.0)
        self._add_unusable_calibration_rows(2)
        self._ready()
        self.session._start_session()
        self.assertIsNone(self.rules.command_permission())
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
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_calibration.csv row", line)
        self.assertNotEqual(
            str(self.rules._reward_lbl.cget("foreground")), "")

    def test_roster_and_skipped_row_notes_show_one_per_line(self):
        with open(self.roster_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self._set_profile_reward_ul(70.0)
        self._add_unusable_calibration_rows(1)
        self._ready()
        self.assertFalse(self.session.is_active())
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

    def test_a_roster_that_cannot_be_found_blocks_start(self):
        from tmaze.core.records import animals
        self._set_profile_reward_ul(70.0)
        self.rules._animals_path = None
        with mock.patch.object(animals, "animals_json_path",
                               side_effect=RuntimeError("no preflight")):
            self._ready()
            self.session._start_session()
        self.assertIsNone(self.rules.command_permission())
        self.assertIn("no preflight", self.rules._reward_var.get())

    def test_phase3_start_ignores_the_rules_reward_checks(self):
        self._ready()
        self.animal = "601"
        self._write_roster({"600": 80.0})
        self._select_cued()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNone(self.rules.command_permission())

    def test_preview_alone_never_issues_a_reward(self):
        self._ready()
        self.assertFalse(hasattr(self.rules, "_enable_var"))
        self._fire()
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.rules.current_log_path())
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self._rule_reward()
        self.session._stop_session()
        self._fire()
        self.assertEqual(self.sent, ["R21,300"])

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
                         [f"deliveries_{sid}.csv", f"manual_pulses_{sid}.csv",
                          f"rules_{sid}.csv"])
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
        self.session._start_session()
        self.assertEqual(self._running_widths(), [365])  # as before 0280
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
        self.assertFalse(self.session.is_active())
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
        self.session._start_session()
        self.assertEqual(self._running_widths(), [300])
        row = self._used_rows()["rules.p2a_well_stem.pulse_ms"]
        self.assertEqual((row["value"], row["source"]), (300, "reward_calibration.csv"))

    def test_an_unknown_key_refuses_the_file_and_start(self):
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase2a"]["rules"][0]["max_topup"] = 1
        self._write_rules(config)
        self.assertIn("profiles.phase2a.rules.p2a_well_stem.max_topup",
                      self.rules._load_error)
        self.assertIsNone(self.rules.config_copy())
        self._ready()
        self.assertFalse(self.session.is_active())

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

    def test_a_mistyped_debias_prevents_start(self):
        """A typo in the anti-bias cap must not silently turn it off."""
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase2a"]["rules"][0]["debias"] = "uniform"
        self._write_rules(config)
        self.assertIn("debias must be a block", self.rules._load_error)
        self._ready()
        self.assertFalse(self.session.is_active())

    def test_rules_that_did_not_load_cannot_start_a_session(self):
        """A rules.json that did not load cannot be armed, and Start needs
        the rules armed, so no bundle is made (docs/decisions/0281)."""
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            fh.write("{ not json")
        self.rules._reload_rules()
        self.assertIsNone(self.rules.archived_config())
        self._ready()
        self.assertFalse(self.session.is_active())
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
        self._fire()
        self.assertEqual(self.sent, [])
        self.session._start_session()
        self._rule_reward()
        self._rule_reward()
        self.session._stop_session()
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(len(self.sent), 2)
        water = self._summary()["estimated_water"]
        self.assertEqual(water["pulses"], 2)
        self.assertEqual(water["by_ms"], {"300": 2})
        liquid = self.session.reward_declaration().get().center_label()
        self.assertAlmostEqual(water["ul"], round(2 * reward_volume.reward_volume_ul(
            300, port="center", liquid=liquid), 1))
        rows = self._rules_csv()
        self.assertEqual(rows[0][:4], ["idx", "host_unix_s", "firmware_mode",
                                       "event"])
        self.assertEqual([r[3] for r in rows[1:]], ["prime", "prime"])
        loose = os.path.join(self.camera.get_output_dir(), "track_logs")
        self.assertFalse(os.path.exists(loose))
        self.assertIsNone(self.rules.current_log_path())
        self.rules._poll()
        self.assertIn("final reward pulses sent: 2", self.rules._status_var.get())

    def test_start_after_stop_has_no_outside_rewards_or_carryover(self):
        self._ready()
        for i in range(2):
            self._fire()
            self.assertEqual(len(self.sent), i)
            with at_second(f"20261214_11000{i}"):
                self.session._start_session()
            self.assertEqual(self.rules.session_reward_pulses(), [])
            self.assertFalse(self._auto_notes(session_notes.AUTO_RULES_PRE_START))
            self._rule_reward()
            self.session._stop_session()
            self.assertIsNone(self.rules.command_permission())
            self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
            self._assert_clean_audit()

    def test_profile_save_and_reload_are_refused_while_recording(self):
        """Phase, Save and Reload cannot change the recorded rules (ADR-0281)."""
        self._ready()
        self.session._start_session()
        self._serial("5000,S,0,1")                     # some serial traffic
        self.rules._form_changed()
        with open(self.rules_path, "rb") as fh:
            before = fh.read()
        self._pick_profile(self._PHASE1_LABEL)
        self.assertEqual(self.rules._active_profile, "phase2a")
        self.assertNotEqual(self.rules._profile_var.get(), self._PHASE1_LABEL)
        self.rules._save_rules()
        self.assertIn("Nothing saved", self.showinfo.call_args[0][1])
        self.rules._reload_rules()
        self.assertIn("Stop the recording first", self.showinfo.call_args[0][1])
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
        """Only requests during recording may fire. Count and row must agree."""
        self._ready()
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
        self.assertIsNone(self.rules.current_log_path())
        self.assertEqual(counted, len(self.sent))
        self.assertGreaterEqual(len(fired) - len(self.sent), 20)

    def test_binding_cannot_redirect_open_log(self):
        self._ready()
        self.session._start_session()
        self._rule_reward()
        with self.assertRaises(RuntimeError):
            self.rules.set_session_context("other", self.tmp)
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(len(self._rules_csv()), 3)
        self._assert_clean_audit()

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
                stop.wait(0.0005)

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
        self._select_cued()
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
        self.assertIn("cue_mapping", manifest["provenance"])
        self.assertEqual(
            self._read_json("config", "session_settings_used.json")["stage"],
            "Phase 3")
        self.session._stop_session()
        self.assertFalse(self.session.is_active())
        self.assertNotIn("Rules stopped", self.session._status_var.get())
        self.assertEqual(self._summary()["session_mode"], "phase3")
        # Phase 3 must have both files at Start; never a Rules file.
        sid = self.session._session_id
        self.assertCountEqual(os.listdir(os.path.join(self.session._session_dir, "task")),
                              [f"manual_pulses_{sid}.csv", f"phase3_{sid}.csv",
                               f"phase3_{sid}_excursions.csv", f"deliveries_{sid}.csv"])
        self.assertIsNone(self.rules.command_permission())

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
        # One hand-given pulse from the Solenoid-test button (ADR-0257, 0307),
        # and its echo.
        self._press(2, 300)
        self._serial("2000,REWARD,2,MANUAL,300")
        self.session._stop_session()

        self._assert_clean_audit()

        row, _tags = session_registry.bundle_row(self.session._session_dir)
        per_pulse = reward_volume.reward_volume_ul(
            300, port="center", liquid=self.session.reward_declaration().get().center_label())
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
        self.assertEqual(self._manifest()["schema_version"], 7)
        for key in ("camera_background", "dlc_head", "camera_stats"):
            self.assertIn(key, streams)
        self.assertEqual(streams["camera_stats"], f"video/{sid}_camera_stats.json")
        # The format-12 segment history names the same files (ADR-0314, 0315).
        (seg,) = self._manifest()["video"]["segments"]
        self.assertEqual((seg["camera_stats"], seg["dlc_head"], seg["ended_by"]),
                         (streams["camera_stats"], streams["dlc_head"], "stop"))
        self.assertEqual(streams["tracking"], f"tracking/{sid}_tracking.csv")
        self.assertEqual(self.camera.segment, 1)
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
        # A new recording starts with a fresh engine.
        self.assertEqual(self.asked, [])
        self.rules._form_changed()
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
        self.session._start_session()
        self.assertTrue(self.rules._gate_open(), msg=self.rules._gate_reason())
        self.assertEqual(self.rules._gate_reason(), "ACTIVE: firing enabled")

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
        with mock.patch.object(self.rules, "_rewards_sized", False):
            self._assert_gated("gated: reward not sized - check the procedure")
        with mock.patch.object(self.rules, "_engine", None):
            self._assert_gated("gated: no rules loaded")
        self.session._stop_session()
        self._assert_gated("")

    def test_gate_opens_for_both_free_roam_tokens(self):
        """The firmware reports Free Roam as FREEROAM or FREE; the gate opens
        for either and for nothing else."""
        self._ready()
        self.session._start_session()
        for line in ("0,MODE,FREEROAM", "0,MODE,FREE"):
            self.rules._mode = "FULLTASK"
            self.assertFalse(self.rules._gate_open(), msg=line)
            self.rules.apply(protocol.classify(line))
            self.assertTrue(self.rules._gate_open(), msg=line)
            self.assertEqual(self.rules._gate_reason(),
                             "ACTIVE: firing enabled", msg=line)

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
        self.session._start_session()
        self.assertTrue(self.rules._gate_open(), msg=self.rules._gate_reason())
        self.assertEqual(self.rules._gate_reason(), "ACTIVE: firing enabled")
        self.camera.tracking_enabled = lambda: False
        self._assert_gated("gated: tracking is not running")

    def _break_rules_json(self, text="{ not json"):
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.rules._reload_rules()
        return self.rules._load_error

    _BLOCKED_ADVICE = "The rules will not start: fix the file, then press " \
                      "Reload rules.json."

    def test_start_with_broken_rules_json_is_refused(self):
        error = self._break_rules_json()
        self.assertTrue(error.startswith("JSONDecodeError: "), msg=error)
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(self.asked, [])
        self.showwarning.assert_called_once()
        self.assertIn(error, self.showwarning.call_args.args[1])
        self.assertIsNone(self.rules.command_permission())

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
        self.session._start_session()
        self.assertTrue(self.session.is_active())

    def test_a_broken_rules_json_at_launch_shows_the_warning(self):
        """A tab built on a broken rules.json shows the warning from the
        start, before Start."""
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
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn(self._MISSING, self.showwarning.call_args.args[1])
        self.assertEqual(
            self.rules._reward_var.get(),
            f"\u26a0 rules.json could not be used ({self._MISSING}). "
            + self._BLOCKED_ADVICE)
        problem = config_problems.get("rules.json")
        self.assertEqual(problem.path, self.rules_path)
        self.assertEqual(
            problem.error,
            f"{self._MISSING} - the rules will not start until it is fixed and "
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
        could not be read, saying the rules will not start; a clean reload takes
        it off (WP-4G9, ADR-0267)."""
        from tmaze.core import config_problems
        error = self._break_rules_json()
        problem = config_problems.get("rules.json")
        self.assertEqual(problem.path, self.rules_path)
        self.assertEqual(
            problem.error,
            f"{error} - the rules will not start until it is fixed and reloaded")
        with open(self.rules_path, "w", encoding="utf-8") as fh:
            json.dump(_RULES_JSON, fh)
        self.rules._reload_rules()
        self.assertIsNone(config_problems.get("rules.json"))

    def test_closed_rules_have_no_authority_while_free_records(self):
        self._ready()
        self.mode = "free"
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNone(self.session.command_permission())
        self._fire()
        self.assertEqual(self.sent, [])
        self.session._stop_session()
        self._fire()
        self.assertEqual(self.sent, [])

    def test_no_previous_animal_departure_in_continuous_tracking(self):
        self._continuous_handoff(clean_loop=False)

    def test_no_previous_animal_loop_in_continuous_tracking(self):
        self._continuous_handoff(clean_loop=True)

    def _continuous_handoff(self, *, clean_loop):
        from tests.test_well_reward import LEFT_LAP, P_HUB, P_STEM, P_LCHOICE
        if clean_loop:
            config = json.loads(json.dumps(_RULES_JSON))
            config["profiles"]["phase2a"]["rules"][0].update(
                credential="clean_loop", prime_on="well_arrival")
            self._write_rules(config)
        self._write_roster({"600": None, "601": None})
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        first = self.session._session_dir
        walk(self.rules, *(LEFT_LAP[:-1] if clean_loop else [P_HUB]))
        self.session._stop_session()
        before = contents(first)
        walk(self.rules, *([None] * 100))
        self.animal = "601"
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        walk(self.rules, *([P_HUB] if clean_loop else [P_STEM, P_LCHOICE]))
        self.assertEqual(self.sent, [])
        walk(self.rules, *LEFT_LAP)
        self.assertEqual(self.sent, ["R21,300"])
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
        self.assertEqual(contents(first), before)

    def _lost_video_closes_after_pause(self, *, after_limit):
        """D-07 (ADR-0321): a video writer failure ends the segment as lost,
        but only after the rules are paused, so no reward or lick top-up can
        be sent while its files close (up to WRITER_CLOSE_TIMEOUT_S)."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.session._fault_started_mono -= 3.0
        self.assertIsNotNone(self.session.command_permission())   # control
        seen = []
        stop = self.camera.stop_recording

        def closing():
            seen.append((self.rules.is_paused(), self.session.command_permission()))
            return stop()

        self.camera.stop_recording = closing
        limit = {"reason": "events"} if after_limit else None
        with mock.patch.object(self.rules, "limit_reached", return_value=limit):
            runtime_errors.report("video_file", OSError("disk full"),
                                  kind=runtime_errors.KIND_WRITE)
            self.session._poll_faults()
        self.assertEqual(seen, [(True, None)])
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        self.camera.stop_recording = stop
        self.session._stop_session()

    def test_the_scheduled_poll_pauses_the_rules_before_any_note(self):
        """D-07 (ADR-0321): through the real timer callback, no note is saved
        while the rules (rewards and lick top-ups) still have permission."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.session._fault_started_mono -= 3.0
        self.assertIsNotNone(self.session.command_permission())   # control
        seen = []
        persist = self.session._persist_notes

        def saving():
            seen.append((self.rules.is_paused(), self.session.command_permission()))
            return persist()

        self.session._persist_notes = saving
        runtime_errors.report("video_sidecar", OSError("disk full"),
                              kind=runtime_errors.KIND_WRITE)
        self.session._schedule_cap_poll()
        self.addCleanup(self.session.frame.after_cancel, self.session._cap_after)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {(True, None)})
        self.session._persist_notes = persist
        self.session._stop_session()

    def _rules_running(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        self.session._fault_started_mono -= 3.0
        self.assertIsNotNone(self.session.command_permission())   # control

    def test_rules_resume_without_video_after_a_loss_asks_first(self):
        """Owner decision D-05 (ADR-0321): after lost video, the rules resume
        without video only after the operator confirms; the choice is noted."""
        self._rules_running()
        runtime_errors.report("video_file", OSError("disk full"),
                              kind=runtime_errors.KIND_WRITE)
        self.session._poll_faults()
        self.assertTrue(self.rules.is_paused())
        runtime_errors.clear()
        asked = []
        self.session._confirm = lambda title, message: asked.append(message) or False
        self.session.toggle_pause(self.rules)
        self.assertEqual(len(asked), 1)
        self.assertTrue(self.rules.is_paused())
        self.assertIsNone(self.session.command_permission())
        self.session._confirm = lambda title, message: True
        self.session.toggle_pause(self.rules)
        self.assertFalse(self.rules.is_paused())
        self.assertEqual(len([e for e in self.session._notelog.entries()
                              if e.tag == session_notes.AUTO_RESUME_WITHOUT_VIDEO]), 1)
        self.session._stop_session()

    def test_the_path_poll_pauses_the_rules_before_writing_a_lost_segment(self):
        """Review D round 4 (ADR-0321): the camera stops by itself and the path
        poll notices first; no reward or top-up permission while it writes."""
        self._rules_running()
        seen = []
        for name in ("_write_manifest", "_persist_notes", "_write_deliveries"):
            real = getattr(self.session, name)

            def watched(*a, _real=real, **k):
                seen.append((self.rules.is_paused(), self.session.command_permission()))
                return _real(*a, **k)

            setattr(self.session, name, watched)
        self.camera._recording = False            # the encode thread stopped it
        self.session._resolve_paths(reschedule=True)
        self.addCleanup(self.session.frame.after_cancel, self.session._resolve_after)
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        self.assertTrue(seen)
        self.assertEqual(set(seen), {(True, None)})
        for name in ("_write_manifest", "_persist_notes", "_write_deliveries"):
            delattr(self.session, name)
        self.session._stop_session()

    def test_an_untick_after_the_camera_stopped_itself_is_a_loss(self):
        self._rules_running()
        self.camera._recording = False            # the encode thread stopped it
        self.session._poll_faults()
        self.assertTrue(self.rules.is_paused())
        self.session._video_var.set(False)
        self.session._on_video_toggle()
        self.assertEqual(self.session._video_segments()[-1]["ended_by"], "lost")
        asked = []
        self.session._confirm = lambda title, message: asked.append(message) or False
        self.session.toggle_pause(self.rules)
        self.assertEqual(len(asked), 1)
        self.assertTrue(self.rules.is_paused())
        self.assertIsNone(self.session.command_permission())
        self.session._stop_session()

    def test_lost_video_pauses_the_rules_before_closing_the_segment(self):
        self._lost_video_closes_after_pause(after_limit=False)

    def test_lost_video_after_the_limit_still_pauses_top_ups_first(self):
        self._lost_video_closes_after_pause(after_limit=True)

    def test_tracking_off_before_socket_release_cancels_prime_and_topup(self):
        self._pending_prime(refresh=False)

    def test_canceled_prime_cannot_unlock_a_topup_after_refresh(self):
        self._pending_prime(refresh=True)

    def _pending_prime(self, *, refresh):
        from tmaze.core.maze_state import LEFT_CHOICE, RatState
        from tests.test_well_reward import P_HUB, P_STEM, P_LCHOICE
        rules = self.rules
        switch = tracking_switch(rules)
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        walk(rules, P_HUB, P_STEM)
        choice = RatState(zone=LEFT_CHOICE, entered=LEFT_CHOICE,
                          valid=True, now=time.monotonic())
        with pending_send(self, rules, tracked(choice)) as sock:
            switch(False)
            if refresh:
                rules._publish_gate_snapshot()
        sock.sendall.assert_not_called()
        switch(True)
        rules._publish_gate_snapshot()

        def return_and_lick(now):
            walk(rules, P_HUB, start_at=now)
            rules._enqueue_act(("lick", "1,L,2,1", now + 0.01))
            send_frames(rules)

        # Separate visits in simulated time, beyond both cooldown and lick debounce.
        t = time.monotonic()
        return_and_lick(t + 1)
        self.assertEqual(self.sent, [])
        walk(rules, P_STEM, P_LCHOICE, start_at=t + 2)
        self.assertEqual(self.sent, ["R21,300"])
        return_and_lick(t + 3)
        self.assertEqual(self.sent, ["R21,300"] * 2)
        switch(False)
        self.session._stop_session()
        self.assertEqual(self._events(), ["armed", "armed", "prime", "topup"])
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 2)

    def test_waiting_reward_cannot_borrow_the_next_free_roam_permission(self):
        self._ready()
        self.session._start_session()
        arrived, release = threading.Event(), threading.Event()

        def wait_at_dispatcher(*_):
            arrived.set()
            if release.wait(3):
                self._fire()

        with mock.patch.object(self.rules, "_process_act_item", wait_at_dispatcher):
            self.rules._on_fast_state(None)
            self.assertTrue(arrived.wait(3))
            self.rules.apply(protocol.classify("1,MODE,FULLTASK"))
            self.assertIsNone(self.session.command_permission())
            self.rules.apply(protocol.classify("2,MODE,FREE"))
            self.assertIsNotNone(self.session.command_permission())
            release.set()
            self.assertTrue(self.rules._wait_for_worker())
        self.assertEqual(self.sent, [])
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_reward_waiting_for_socket_cannot_outlive_stop(self):
        self._ready()
        self.session._start_session()
        client = RigClient(self.root)
        client._sock = sock = mock.Mock()
        waiting = threading.Event()
        lock = threading.Lock()
        lock.acquire()

        def acquire(timeout):
            waiting.set()
            return lock.acquire(timeout=timeout)

        client._sock_lock = mock.Mock(acquire=acquire, release=lock.release)
        self.dispatcher._send = lambda cmd: experiment_control.send_task_command(
            client, {"session": self.session}, cmd)
        self.session._drain_serial = lambda cutoff: lock.release()
        with mock.patch.object(self.rules, "_process_act_item", side_effect=lambda *_: self._fire()):
            self.rules._on_fast_state(None)
            self.assertTrue(waiting.wait(3))
            self.session._stop_session()
        sock.sendall.assert_not_called()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 0)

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
        self.assertEqual(row[2:7], ["FREEROAM", "suppressed", "p2a_well_stem", "2", ""])
        self.assertEqual(json.loads(row[7]),
                         {"reason": "send_failed", "intended": "prime", "delivery": 1})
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

    def test_send_fail_counter_restarts_at_preview_and_at_start(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        with at_second("20261214_110000"):
            self.session._start_session()
        self.dispatcher._send = lambda _cmd: False
        self._fire()
        self.rules._poll()
        self.assertIn("send_fail:1", self.rules._status_var.get())
        self.session._stop_session()
        self._ready()
        with at_second("20261214_110001"):
            self.session._start_session()
        self.assertTrue(self.session.is_active())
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
    def test_rules_video_failure_during_manifest_rename(self):
        from tests.test_session_day import at_second, fail_video_at_rename
        self._ready()
        fail_video_at_rename(self)
        self.assertFalse(self.session.is_active())
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.rules.current_log_path())
        self._ready()
        with at_second("20261215_141501"):
            self.session._start_session()
        self.assertTrue(self.session.is_active())
        self._rule_reward()
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_session_file_failure_blocks_start_without_loose_fallback(self):
        """ADR-0297 supersedes ADR-0269's session fallback, not its badge."""
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        self._ready()
        with mock.patch("tmaze.ui.rules_view.open", create=True,
                        side_effect=PermissionError("locked")):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertFalse(self.session.is_active())
        self.rules._dispatch_reward(FireReward(2, 300, "p2a_well_stem", "prime"))
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.rules.current_log_path())
        self.assertFalse(self.camera._recording)
        self.assertFalse(list(Path(self.tmp).rglob("track_logs/*.csv")))
        err = runtime_errors.get("rules_log_file")
        self.assertEqual(err.kind, runtime_errors.KIND_WRITE)
        self.assertIn("PermissionError: locked", err.last_text)

    def test_no_loose_log_or_send_failure_between_sessions(self):
        self._ready()
        with mock.patch.object(self.dispatcher, "_send", return_value=False) as send:
            self._fire()
            send.assert_not_called()
        self.assertFalse(os.path.exists(self.camera.get_output_dir()))
        self.session._start_session()
        self.assertEqual(self.rules._send_fails, 0)
        self.assertFalse(self._auto_notes(session_notes.AUTO_SEND_FAILED))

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

    def test_roster_used_for_identity_must_still_match_preview(self):
        self._ready()
        preview = self.rules.start_checks().prepared
        reg = self.rules.preview_registry()
        self.assertEqual(reg.normalize("600"), "600")
        self.assertTrue(self.rules.preview_matches(preview))
        self._write_roster({"600": None, "601": None})
        self.assertIsNone(reg.normalize("601"))
        self.assertFalse(self.rules.preview_matches(preview))
        self.session._start_session()
        self.assertFalse(self.session.is_active())

    def test_stop_revokes_permission_and_closes_the_file(self):
        self._ready()
        self.session._start_session()
        self.assertIsNotNone(self.rules.current_log_path())
        self.session._stop_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.rules.current_log_path())
        self.assertIsNone(self.rules.command_permission())

    def test_the_rules_answers_for_the_bundle(self):
        self._ready()
        self.session._start_session()
        self._rule_reward(ms=300, port=2)
        self.assertEqual(self.rules.stream_paths(), {
            bundle_audit.RULES_TASK_STREAM:
                os.path.join(self.session._session_dir, "task", f"rules_{self.session._session_id}.csv")})
        self.assertEqual(self.rules.manifest_provenance(),
                         {"rules": self.rules.resolved_settings()})
        name, archived = self.rules.config_copy()
        with open(self.rules_path, "rb") as fh:
            self.assertEqual((name, archived), ("rules.json", fh.read()))
        self.assertEqual(self.rules.stage_label(), "Phase 2a")
        inputs = self.rules.summary_inputs(None)
        clock = inputs.pop("training_clock")
        self.assertEqual(inputs, {
            "reward_port": 2, "session_mode": session_meta.MODE_RULES,
            "rules_pulses": [(2, 300)], "rules_first_reward_pulses": 0,
            "session_limit": None})
        self.assertEqual((clock["pauses"], clock["ended_by"]), ([], None))
        self.assertIsNone(self.rules.current_trial_index())
        self.assertIsNone(self.rules.limit_reached())
        self.session._stop_session()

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
        self.session._start_session()
        steps = (
            ("open", lambda: self.rules.apply(
                protocol.classify("0,MODE,FREEROAM"))),
            ("not Free Roam", lambda: self.rules.apply(
                protocol.classify("0,MODE,FULLTASK"))),
            ("no tracking", lambda: setattr(
                self.camera, "tracking_enabled", lambda: False)),
            ("no scale", lambda: setattr(self.rules, "_scale", Scale())),
            ("stopped", self.session._stop_session))
        for label, change in steps:
            change()
            block = self.rules._gate_block()
            if label == "open":
                self.assertIsNone(block)
            self.assertEqual(self.rules._gate_open(), block is None, msg=label)
            self.assertEqual(
                self.rules._gate_reason(),
                "ACTIVE: firing enabled" if block is None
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
        self.assertIn("Rules stopped", self.session._status_var.get())
        [err] = runtime_errors.entries()
        self.assertEqual((err.source, err.last_text),
                         ("rules_task", "on_stop: RuntimeError: disarm broke"))
        self.assertIn("rules_task: on_stop: RuntimeError: disarm broke",
                      json.dumps(self._summary()["notes"]))
        self.assertIsNone(self.rules.current_log_path())
        self.assertFalse(self.session.is_active())

    def test_a_crashing_rules_check_refuses_start(self):
        self._ready()
        with mock.patch.object(self.rules, "start_checks",
                               side_effect=KeyError("rat")), \
                mock.patch("sys.stderr"):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertIn("could not check", self.session._status_var.get())
        title, message = self.showwarning.call_args[0]
        self.assertEqual(title, "Session - check failed")
        self.assertIn("KeyError: 'rat'", message)
        self.assertNotIn("Arm", message)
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

    def test_a_raising_tie_in_refuses_start(self):
        self._ready()
        bind = self.rules.set_session_context

        def broken(session_id="", **kwargs):
            bind(session_id, **kwargs)
            if session_id:
                raise RuntimeError("tab broke")

        with mock.patch.object(self.rules, "set_session_context", broken):
            self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.rules.command_permission())
        self.assertIsNone(self.rules.current_log_path())
        self.assertIn("tab broke", runtime_errors.get("rules_task").last_text)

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

    def test_preview_and_start_accept_aliases_from_the_rules_roster(self):
        """Previewed as "Rat 600", started as "600": the same rat by the Rules
        copy (no refusal), two different ids by the panel's copy."""
        self._two_roster_copies()
        self.animal = "Rat 600"
        self._ready()
        self.animal = "600"
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual(reward["animal"], "600")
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

    def test_start_checks_the_id_against_the_roster_read_at_preview(self):
        """Check the current roster, not the panel's start-up copy."""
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
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        first = self.session._session_dir
        with delayed_departure(self.rules) as old:
            self.session._stop_session()
            before = contents(first)
            self.animal = "601"
            self._ready()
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

    def _choice_camera(self, *, first_reward):
        """Real grab/track handoff, synthetic detector and socket, temporary recording."""
        from tests.test_camera_view_recording import CV, _make_view
        config = json.loads(json.dumps(_RULES_JSON))
        config["active_profile"] = "phase1"
        config["profiles"]["phase1"]["rules"][0].update(
            first_reward=first_reward, nonstem_reward_prob=1.0)
        self._write_rules(config)
        self._pick_profile(self._PHASE1_LABEL)
        view = _make_view(self.tmp)
        view._pipeline = self.rules._pipeline
        view._track_slot = CV.LatestFrameSlot()
        view._track_pub = CV.TrackPublisher()
        view._track_pub.subscribe(view._pipeline.on_track)
        view._track_pub.subscribe(lambda *_: view._stop.set())  # one frame per call
        view._track_on = threading.Event()
        view._tracker = SimpleNamespace()
        self.camera.tracking_enabled = view.tracking_enabled
        view.enable_tracking(True)
        client = RigClient(self.root)
        client._sock = mock.Mock()
        client._sock.sendall.side_effect = lambda data: self.sent.append(data.decode().strip())
        self.dispatcher._send = lambda cmd: experiment_control.send_task_command(
            client, {"session": self.session}, cmd)
        self._ready()
        return view

    def _grab_at_opening(self, v, image, when):
        from tests.test_camera_view_recording import CV
        v._stop.clear()
        v._pfs_lock = threading.Lock()
        v._pfs_pending = False
        v._post = lambda *_: None
        v._find_device = lambda: (object(), mock.Mock())
        for name in ("_apply_pfs_if_pending", "_read_fps", "_read_tick_hz",
                     "_refresh_transport_stats", "_configure_transport", "_describe_device"):
            setattr(v, name, lambda *_: None)
        v._orient = lambda frame: frame  # input already in maze coordinates
        pylon = mock.Mock()
        pylon.InstantCamera.return_value.RetrieveResult.return_value = mock.Mock(
            BlockID=100, TimeStamp=42)

        def convert(_):
            if when == "during":
                v.enable_tracking(True)
            v._stop.set()  # one grab
            return mock.Mock(GetArray=lambda: image)

        pylon.ImageFormatConverter.return_value.Convert.side_effect = convert
        if when == "before":
            v.enable_tracking(True)
        with mock.patch.object(CV, "pylon", pylon):
            v._grab_loop()
        self.assertEqual(v._latest_block_id, 100)
        grabbed = v._track_slot.take(timeout=0)
        if when == "after":
            self.assertIsNone(grabbed)
            v.enable_tracking(True)
            return
        self.assertIsNotNone(grabbed)
        v._stop.clear()
        with mock.patch.object(v._track_slot, "take", side_effect=[grabbed]):
            v._track_loop()
        send_frames(self.rules)

    def test_choice_grabbed_before_tracking_reopens_during_conversion(self):
        from tests.test_camera_view_recording import np
        from tests.test_well_reward import P_HUB, P_LCHOICE, P_STEM, tr
        v = self._choice_camera(first_reward=True)
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        walk(self.rules, P_STEM, P_HUB)
        self.assertEqual(self.sent, ["R21,300"])
        v.enable_tracking(False)
        v._tracker.process = lambda _: tr(*P_LCHOICE)
        self._grab_at_opening(v, np.zeros((4, 6, 3), np.uint8), "during")
        self.assertLess(v._track_pub.snapshot()[2], self.rules._gate_times[-1])
        walk(self.rules, P_HUB)
        self.assertEqual(self.sent, ["R21,300"])
        walk(self.rules, P_LCHOICE, P_HUB)
        self.session._stop_session()
        self.assertEqual(self.sent, ["R21,300"] * 2)
        self.assertEqual(self._events(), ["first_reward", "armed", "prime"])
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 2)

    def test_real_tracker_retreat_at_opening_cold(self):
        self._retreat_at_opening(warm=False)

    def test_real_tracker_retreat_at_opening_already_tracking(self):
        self._retreat_at_opening(warm=True)

    def _retreat_at_opening(self, *, warm):
        import cv2
        import numpy as np
        from tests.test_well_reward import P_HUB, P_STEM, make_zone_map, rect
        from tmaze.core.maze_state import JUNCTION, LEFT_CHOICE, Zone
        from tmaze.vision.tracker import RatTracker
        v = self._choice_camera(first_reward=warm)
        # Fixed fixture for the dev choice/junction edge near x=450, y=190.
        base = make_zone_map()
        zones = tuple(z for z in base.zones if z.name not in (LEFT_CHOICE, JUNCTION))
        v._pipeline.set_zone_map(replace(base, zones=zones + (
            Zone(LEFT_CHOICE, rect(.25, .17, .45, .3)),
            Zone(JUNCTION, rect(.45, .17, .55, .3)))))
        bg = np.zeros((768, 1000, 3), np.uint8)

        def image(x):
            return cv2.circle(bg.copy(), (x, 190), 20, (255, 255, 255), -1)

        def process(block, x):
            v._stop.clear()
            v._track_slot.put(image(x), block, None, time.monotonic())
            v._track_loop()
            return v._track_pub.snapshot()[0]

        for i, (when, grabbed_x) in enumerate((
                ("during", 425), ("after", 425), ("during", 455), ("before", 425))):
            with self.subTest(when=when, grabbed_x=grabbed_x):
                self.sent.clear()
                v._tracker = RatTracker()
                v._tracker.grab_background()
                v._tracker.process(bg)
                self._ready()
                with at_second(f"20261214_12000{i}"):
                    self.session._start_session()
                self.assertTrue(self.session.is_active())
                if warm:
                    walk(self.rules, P_STEM, P_HUB)
                    for block in range(92, 100):
                        process(block, 455)
                    send_frames(self.rules)
                v.enable_tracking(False)
                self._grab_at_opening(v, image(grabbed_x), when)
                # In the positive control the animal stays in the choice
                # long enough for a newly acquiring tracker to confirm it.
                fresh = when == "before"
                for block in range(101, 106):
                    result = process(block, 425 if fresh else 455)
                    if not fresh:
                        self.assertGreater(result.centroid[0], 450)
                        self.assertGreater(result.smoothed[0], 450)
                walk(self.rules, P_HUB)
                self.session._stop_session()
                expected = (["first_reward"] if warm else []) + (["armed", "prime"] if fresh else [])
                self.assertEqual(self._events(), expected)
                self.assertEqual(self.sent, ["R21,300"] * (warm + fresh))
                self.assertEqual(self._summary()["estimated_water"]["pulses"], warm + fresh)

    def test_pre_start_dlc_choice_and_its_hold_cannot_earn_credit(self):
        from tests.test_dlc_head_client import _FakeHelper, _client, _wait, np
        from tests.test_task_position import on
        from tests.test_well_reward import P_HUB, P_JUNCTION, P_LCHOICE, tr
        from tmaze.core import task_position
        v = self._choice_camera(first_reward=False)
        helper = _FakeHelper()
        self.addCleanup(helper.close)
        dlc = _client(helper.port)
        self.addCleanup(dlc.close)
        self.assertTrue(_wait(lambda: dlc.ready))
        selector = on()
        # The head stays at the choice arm while the body is at the junction,
        # so only the head can supply the choice; the off-body check would
        # reject it before its observation time is ever looked at.
        selector.configure(selector.max_lag_frames, selector.hold_s, head_check=False)
        v._tracker.task_position = lambda: selector
        v._tracker.get_dlc_head = lambda: dlc
        frame = np.full((1000, 1000, 3), 255, np.uint8)

        def process(block, point, stamp):
            v._tracker.process = lambda _: tr(*point)
            v._stop.clear()
            v._track_slot.put(frame, block, None, stamp)
            v._track_loop()
            send_frames(self.rules)
            return v._track_pub.snapshot()[0].task_point

        before = time.monotonic()
        process(100, P_LCHOICE, before)
        self.assertTrue(_wait(lambda: dlc.newest() is not None))
        choice = dlc.newest()
        self.assertEqual(choice.grab_mono, before)
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        now = time.monotonic()
        with mock.patch.object(dlc, "submit"), mock.patch.object(
                dlc, "newest", side_effect=[choice, None, None]):
            old = process(101, P_JUNCTION, now)
            held = process(102, P_JUNCTION, now + 0.04)
            self.assertEqual((old.source, held.source),
                             (task_position.SRC_DLC, task_position.SRC_DLC_HOLD))
            self.assertEqual(held.grab_mono, before)
            process(103, P_HUB, now + 0.3)
        self.assertEqual(self.sent, [])
        # Same head point, this time observed after Start, with the body
        # at the junction: only the fresh head can supply the choice.
        fresh = replace(choice, block_id=104, grab_mono=now + 0.4)
        with mock.patch.object(dlc, "submit"), mock.patch.object(
                dlc, "newest", side_effect=[fresh, None]):
            process(105, P_JUNCTION, now + 0.44)
            process(106, P_HUB, now + 0.7)
        self.session._stop_session()
        self.assertEqual(self.sent, ["R21,300"])
        self.assertEqual(self._events(), ["armed", "prime"])
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)

    def test_stationary_first_well_never_inherits_a_stem(self):
        self._initial_position(first_reward=True)

    def test_initial_choice_is_independent_of_previous_position(self):
        self._initial_position(first_reward=False)

    def _initial_position(self, *, first_reward):
        from tests.test_well_reward import P_HUB, P_LCHOICE, P_STEM
        config = json.loads(json.dumps(_RULES_JSON))
        config["active_profile"] = "phase1"
        config["profiles"]["phase1"]["rules"][0].update(
            first_reward=first_reward, nonstem_reward_prob=1.0)
        self._write_rules(config)
        self._pick_profile(self._PHASE1_LABEL)
        self._write_roster({"600": None, "601": None})
        r = self.rules
        pipe = r._pipeline
        for i, (dwell, previous, reopen) in enumerate(itertools.product(
                (1, 2, 3), (P_HUB, P_STEM, P_LCHOICE), (False, True))):
            with self.subTest(dwell=dwell, previous=previous, reopen=reopen):
                pipe.set_fast_params(replace(pipe.fast_params, min_dwell_ticks=dwell))
                self.animal = "600"
                self._ready()
                with at_second(f"20261214_1100{2*i:02d}"):
                    self.session._start_session()
                self.assertTrue(self.session.is_active(), self.session._status_var.get())
                old = self.session._session_dir
                walk(r, *([previous] * dwell))
                self.session._stop_session()
                before = contents(old)
                walk(r, *([None] * 100))
                self.sent.clear()
                self.animal = "601"
                self._ready()
                with at_second(f"20261214_1100{2*i+1:02d}"):
                    self.session._start_session()
                self.assertTrue(self.session.is_active(), self.session._status_var.get())
                if reopen:
                    r.apply(protocol.classify("1,MODE,FULLTASK"))
                    walk(r, *([previous] * dwell))
                    r.apply(protocol.classify("2,MODE,FREE"))
                # A pre-opening observation reaching the estimator late may
                # update the display, but must not seed the new fast view.
                walk(r, *([previous] * dwell), start_at=r._gate_times[-1] - 1)
                first = P_HUB if first_reward else P_LCHOICE
                walk(r, (300, 650), *([first] * dwell))
                self.assertEqual(self.sent, [])
                if first_reward:
                    walk(r, *([P_STEM] * dwell))
                walk(r, *([P_HUB] * dwell))
                self.assertEqual(self.sent, ["R21,300"])
                self.session._stop_session()
                self.assertEqual(self._events(), ["first_reward"] if first_reward
                                 else ["armed", "prime"])
                self.assertEqual(self._summary()["estimated_water"]["pulses"], 1)
                self.assertEqual(contents(old), before)

    def test_reopening_on_an_already_paid_choice_does_not_pay_twice(self):
        from tests.test_well_reward import P_HUB, P_LCHOICE
        config = json.loads(json.dumps(_RULES_JSON))
        config["profiles"]["phase2a"]["rules"][0].update(
            credential="choice", nonstem_reward_prob=1.0)
        self._write_rules(config)
        self._ready()
        self.session._start_session()
        r = self.rules
        walk(r, P_LCHOICE)
        self.assertEqual(self.sent, ["R21,300"])
        r.apply(protocol.classify("1,MODE,FULLTASK"))
        r.apply(protocol.classify("2,MODE,FREE"))
        walk(r, P_LCHOICE)
        self.assertEqual(self.sent, ["R21,300"])
        walk(r, P_HUB, P_LCHOICE)
        self.session._stop_session()
        self.assertEqual(self.sent, ["R21,300"] * 2)
        self.assertEqual(self._summary()["estimated_water"]["pulses"], 2)

    def test_mode_gap_between_frames_clears_the_first_departure(self):
        from tests.test_well_reward import P_HUB, P_STEM
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        self._walk(P_STEM)
        self.rules.apply(protocol.classify("1,MODE,FULLTASK"))
        self.rules.apply(protocol.classify("2,MODE,FREE"))
        self._walk(P_HUB)
        self.assertEqual(self.sent, [])
        self._visit()
        self.assertEqual(self.sent, ["R21,300"])

    def test_first_reward_waits_for_start_and_is_counted(self):
        self._use_first_reward()
        self._ready()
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
        """Mode changes, refused reloads and phase edits cannot renew a reward."""
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.rules.apply(protocol.classify("0,MODE,FULLTASK"))
        self._visit()                                  # gate shut
        self.rules.apply(protocol.classify("0,MODE,FREEROAM"))
        self._visit()
        self.rules._form_changed()
        self.rules._save_rules()
        self.rules._reload_rules()
        self._pick_profile(_RULES_JSON["profiles"]["phase2a"]["label"])
        self.assertEqual(self.rules._active_profile, "phase1")
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._summary()["estimated_water"]
                         ["first_reward_pulses"], 1)

    def test_the_next_recording_gets_its_own_first_reward(self):
        self._use_first_reward()
        for stamp in ("20261214_110000", "20261214_110001"):
            self._ready()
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
        self._ready()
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

    def test_an_uncertain_first_reward_is_spent_not_sent_again(self):
        """Review C-06: the write failed part-way, so the valve may have
        opened. After the link returns, later visits get no second free
        reward; the next recording gets its own (docs/decisions/0272, 0307)."""
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or False
        self.dispatcher._send_uncertain = lambda: True
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or True
        self.dispatcher._send_uncertain = lambda: False
        self._visit()
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self.session._stop_session()
        self.assertEqual(self._events(), ["suppressed"])
        with at_second("20261214_110001"):
            self._ready()
            self.session._start_session()
        self._visit()
        self.assertEqual(len(self.sent), 2)

    def _uncertain_prime_while_the_ledger_cannot_be_saved(self, notes_first):
        """Start, then every deliveries write fails; one prime's write fails
        part-way; the two 500 ms polls run in the given order."""
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        real = self.session._atomic_write
        failing = {"on": True}

        def write(path, text):
            if failing["on"] and os.path.basename(path).startswith("deliveries_"):
                raise PermissionError("file locked")
            return real(path, text)
        self.session._atomic_write = write
        self.dispatcher._send = lambda cmd: self.sent.append(cmd) or False
        self.dispatcher._send_uncertain = lambda: True
        self.rules._dispatch_reward(FireReward(2, 300, "p1_well_choice", "prime"))
        polls = [self.session._note_new_rig_errors,
                 lambda: self.session._resolve_paths(reschedule=False)]
        for poll in (polls if notes_first else polls[::-1]):
            poll()
        return failing

    def _reopened(self):
        """The closed recording read again from disk, as after a relaunch."""
        row, _ = session_registry.bundle_row(self.session._session_dir)
        return row

    def _assert_incomplete_after_relaunch(self, notes_first):
        self._uncertain_prime_while_the_ledger_cannot_be_saved(notes_first)
        self.session._stop_session()
        self.assertFalse(self._summary()["delivery_record"]["ledger_saved"])
        self.assertIn("ledger_write_failed",
                      self._reopened()["delivery_check"].split(";"))
        issues = [i.key.rsplit(":", 1)[-1] for i in self._audit().issues]
        self.assertIn("delivery_record", issues)

    def test_a_ledger_never_saved_is_incomplete_after_relaunch_notes_first(self):
        """Review C-01: the failure note never reaches disk (was ~8.00 mL)."""
        self._assert_incomplete_after_relaunch(True)

    def test_a_ledger_never_saved_is_incomplete_after_relaunch_write_first(self):
        self._assert_incomplete_after_relaunch(False)

    def test_a_ledger_saved_again_before_stop_is_complete(self):
        """A write that recovers rewrites the whole file: complete, with the
        uncertain send still counted as uncertain."""
        failing = self._uncertain_prime_while_the_ledger_cannot_be_saved(True)
        failing["on"] = False
        self.session._stop_session()
        record = self._summary()["delivery_record"]
        self.assertTrue(record["ledger_saved"])
        self.assertEqual((record["rows"], record["uncertain"]), (1, 1))
        row = self._reopened()
        self.assertIsNone(row["delivery_check"])
        self.assertEqual(row["uncertain_deliveries"], 1)

    def test_a_rat_at_the_well_at_start_must_leave_and_come_back(self):
        from tests.test_well_reward import P_HUB
        self._use_first_reward()
        self._ready()
        self._walk(P_HUB)
        self.session._start_session()
        self._walk(*[P_HUB] * 5)                       # stays put
        self.assertEqual(self.sent, [])
        self._visit()
        self.assertEqual(len(self.sent), 1)

    def test_a_first_reward_stopped_by_the_minimum_gap_stays_owed(self):
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        # Simulate a backstop still in force from the previous recording.
        self.dispatcher._last_fire_now = self._clock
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
        self._ready()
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
        self._ready()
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
        # One reward event, two deliveries (docs/decisions/0307).
        sid = self.session._session_id
        with open(os.path.join(self.session._session_dir, "task",
                               deliveries.filename(sid)), encoding="utf-8") as fh:
            rows = deliveries.parse_csv(fh.read())
        self.assertEqual([(r["reason"], r["event"]) for r in rows],
                         [("first_reward", "1"), ("first_reward_topup", "1")])

    def _received_lick(self, recv_mono):
        """A centre-well lick line that reached the host at ``recv_mono``, through
        the tab's real ``apply``; the queued item is then handled directly."""
        import dataclasses
        info = dataclasses.replace(protocol.classify("1,L,2,1"),
                                   recv_wall=time.time(), recv_mono=recv_mono)
        queued = []
        with mock.patch.object(self.rules, "_enqueue_act", queued.append):
            self.rules.apply(info)
        # Engine time is the tab's own simulated frame clock here; the receipt
        # time (the 4th field, when carried) stays the real one.
        return [(item[0], item[1], self._t - 0.09, *item[3:]) for item in queued]

    def test_a_lick_received_before_the_free_reward_pays_no_topup(self):
        """DC-B-1215-02 P0-2: a lick that reached the host BEFORE the reward went
        out on the socket, but was handed to the task after it, is not a
        response to it. It pays no top-up and does not use one up; a genuine
        later lick still tops up."""
        from tests.test_well_reward import P_HUB
        self._use_first_reward(first_reward_max_topups=1)
        self._ready()
        self.session._start_session()
        base = time.monotonic()
        sent_at = base + 5.0
        self.dispatcher._send_mono_stamp = lambda: sent_at
        self.dispatcher._send_stamp = lambda: time.time() + 5.0
        self._visit()
        self.assertEqual(len(self.sent), 1)
        self._walk(*[P_HUB] * 6)                       # past the cooldown
        snap = rules_view._GateSnapshot(gate_open=True, needs_task=True)
        [stale] = self._received_lick(base + 1.0)
        self.rules._process_act_item(stale, snap)
        self.assertEqual(len(self.sent), 1)            # no top-up
        [fresh] = self._received_lick(sent_at + 1.0)
        self.rules._process_act_item(fresh, snap)
        self.assertEqual(len(self.sent), 2)            # the allowance was kept
        self.session._stop_session()
        self.assertEqual(self._events(), ["first_reward", "first_reward_topup"])

    def _lap_after_resume(self, frames_while_paused):
        from tests.test_well_reward import P_HUB, P_STEM
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        from tests.test_well_reward import tr
        self.rules.set_paused(True)
        paused = rules_view._GateSnapshot(gate_open=True, needs_task=True,
                                          paused=True)
        for _ in range(frames_while_paused):         # frames the worker saw
            state = self._est.update(tr(*P_HUB), self._t)
            self.rules._process_act_item(
                ("frame", SimpleNamespace(state=state, track_result=None,
                                          mono_ts=self._t)), paused)
            self._t += 0.1
        self.rules.set_paused(False)
        self._walk(P_STEM, P_HUB)                     # a fresh lap after Resume
        self.session._stop_session()
        return [e for e in self._events() if e != "interrupted"]

    def test_first_fresh_frame_after_resume_is_not_discarded(self):
        """DC-B-1215-03 P1: when no frame reached the worker during the Pause,
        the first frame after Resume must still count, exactly as it does when
        a paused frame was seen first."""
        with_paused_frame = self._lap_after_resume(1)
        self.tearDown(); self.setUp()
        without = self._lap_after_resume(0)
        self.assertEqual(without, with_paused_frame)
        self.assertEqual(without, ["first_reward"])

    def test_pause_records_the_earned_credit_it_drops(self):
        """DC08b (ADR-0303): a Pause takes an unspent credit away; the rules
        file says so once, and nothing is paid."""
        from tests.test_well_reward import P_HUB
        self._use_first_reward()
        self._ready()
        self.session._start_session()
        rule = self.rules._engine.rules[0]
        rule._trigger.armed = True
        sent = len(self.sent)
        self.rules.set_paused(True)
        self._walk(P_HUB, P_HUB)                     # Pause repeats every item
        self.session._stop_session()
        self.assertEqual(self._events().count("interrupted"), 1)
        self.assertEqual(len(self.sent), sent)

    def test_an_earned_reward_first_uses_up_the_first_reward(self):
        self._use_first_reward()
        self._ready()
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
        self.assertFalse(self.session.is_active())

    def test_real_selector_discards_drafts_before_refresh_even_after_round_trip(self):
        self._write_roster({"600": None, "601": None})
        task = TaskControlView(
            self.root, tracker=_FakeTracker(), camera=self.camera, pipeline=_FakePipeline(),
            dispatcher=self.dispatcher, send=lambda cmd: True,
            rules_cls=lambda *args, **kw: RulesControlView(*args, animals_path=self.roster_path, **kw))
        self.addCleanup(task.close)
        view = task.rules
        view.bind_liquid(self.session.reward_declaration())
        task._animal_var.set("600")
        self.assertIsNone(view._shown)              # nothing chosen yet (ADR-0332)
        self.assertTrue(task.choose("rules", "phase2a"))
        for change in ("601", "", "6", "free"):
            view._edit_session()
            old = view._editor_rows[0]["vars"]["reward_ul"]
            old.set("50")
            self.assertTrue(view._shown.proposed.values()["edits"])
            if change == "free":
                self.assertTrue(task.choose("free"))
            else:
                task._animal_var.set(change)
                task._animal_var.set("600")
                self.assertIsNone(task.choice())
            self.assertTrue(task.choose("rules", "phase2a"))
            old.set("51")
            self.assertEqual(view._shown.proposed.values()["edits"], {})
            self.assertIsNone(view._editing)
        self.assertEqual(self.sent, [])
        # A reload that drops the chosen phase (as _load_rules falls back)
        # clears the list too, and choosing the phase again works.
        view._active_profile = ""
        self.assertFalse(view.procedure_chosen())
        self.assertIsNotNone(task.procedure_problem())
        self.assertIsNone(task.choice())
        self.assertTrue(task.choose("rules", "phase2a"))
        self.assertIsNone(task.procedure_problem())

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
                self._ready()
                self.session._start_session()
                self.assertEqual(self.rules._run.prepared.proposed, shown)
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

    def test_pilot_lick_topups_after_free_and_earned_rewards(self):
        """ADR-0326: repeat eligible licks, then change phase and repeat the lap."""
        from tests.test_well_reward import LEFT_LAP, P_HUB

        def lick_twice():
            for _ in range(2):
                self._walk(*[P_HUB] * 6)  # fresh position, past the 500 ms cooldown
                snap = rules_view._GateSnapshot(gate_open=self.rules._gate_open(), needs_task=True)
                self.rules._process_act_item(("lick", "1,L,2,1", self._t - 0.09), snap)

        self._write_rules(json.loads((Path(__file__).parents[1] / "rules.json").read_bytes()))
        for n, key in enumerate(("pilot_habituation", "pilot_guided", "pilot_independent")):
            with self.subTest(phase=key), at_second(f"20261218_1000{n:02}"):
                self._choose(key)
                self.sent.clear()
                self._start_walk()
                self._ready()
                self.session._start_session()
                self.assertTrue(self.session.is_active(), self.session._status_var.get())
                self._visit()
                lick_twice()
                for _ in range(2):
                    self._walk(*LEFT_LAP[1:])
                    lick_twice()
                self.session._stop_session()
                habituation = key == "pilot_habituation"
                expected = (["first_reward", "first_reward_topup"] + ["prime", "topup"] * 2
                            if habituation else ["prime", "prime"])
                path = Path(self.session._session_dir) / "task" / deliveries.filename(self.session._session_id)
                ledger = deliveries.parse_csv(path.read_text(encoding="utf-8"))
                self.assertEqual([row["reason"] for row in ledger], expected)
                self.assertEqual(self.sent, ["R21,365"] * len(expected))
                summary = self._summary()
                self.assertEqual(summary["estimated_water"]["pulses"], len(expected))
                self.assertEqual(summary["session_limit"]["rewards"], 3 if habituation else 2)

    def test_habituation_free_reward_and_changed_width_use_the_same_plan(self):
        self._write_rules(json.loads((Path(__file__).parents[1] / "rules.json").read_bytes()))
        self._choose("pilot_habituation")
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._start_walk()
        self._ready()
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
                self.assertFalse(self.session.is_active())
            db[field].set("1")
            self.assertIsNotNone(self.rules._shown)
        db["min"].set("2")
        self._ready()
        self.assertFalse(self.session.is_active())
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
                self._ready()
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

    def test_failed_required_writes_leave_partial_folder_and_no_permission(self):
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
                self._ready()
                with mock.patch.object(session_config, writer, fail):
                    self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertFalse(self._fire())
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
                self._declare_left_r2("sucrose_10pct")
                self._edit()
                self._editor_vars()["port"].set(str(port))
                self._start_walk()
                self.sent.clear()
                self._ready()
                self.session._start_session()
                self.assertTrue(self.session.is_active())
                # A later disk edit must not change estimates during the run.
                calibration.write_text(_CALIBRATION_CSV, encoding="utf-8")
                self._walk(*LEFT_LAP)
                self.assertEqual(self.sent, [f"R{port}1,305"])
                self._serial(f"1000,REWARD,{port},MANUAL,305")
                self._press(port, 300)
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

    def test_guided_summary_counts_earned_in_the_saved_benchmark_window(self):
        """ADR-0310: the benchmark saved at Start, not the file after it."""
        self._write_rules(json.loads((Path(__file__).parents[1] / "rules.json").read_bytes()))
        self._choose("pilot_guided")
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        raw = json.loads(Path(self.rules_path).read_bytes())
        raw["profiles"]["pilot_guided"]["guidance"]["benchmark_earned"] = 90
        Path(self.rules_path).write_text(json.dumps(raw), encoding="utf-8")
        self._rule_reward()
        self._rule_reward(reason="topup")
        self._rule_reward()
        self.session._stop_session()
        block = self._summary()["progression"]
        self.assertEqual(block["benchmark"], {"earned": 105, "minutes": 45})
        self.assertEqual((block["earned"], block["complete"], block["window_complete"]),
                         (2, True, False))
        with open(os.path.join(self.session._session_dir, "summary",
                               f"session_summary_{self.session._session_id}.txt"),
                  encoding="utf-8") as fh:
            self.assertIn("Earned in window: 2 in ", fh.read())

    def _declare_left_r2(self, liquid):
        decl = self.session.reward_declaration()
        decl.set(decl.get().with_cell("left", "R2", liquid))

    def test_port_r2_declaration_required(self):
        # Empty or the wrong liquid in the task valve refuses Start (ADR-0306).
        for liquid in ("", "water"):
            self.session.reward_declaration().set(valve_liquids.default_grid(liquid))
            self._ready()
            self.session._start_session()
            self.assertFalse(self.session.is_active())
        self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
        with open(self.cal_path, "a", encoding="utf-8") as fh:
            fh.write("left,sucrose_10pct,300,55,10,550,2026-12-15,RJ,\n")
            fh.write("left,sucrose_10pct,400,75,10,750,2026-12-15,RJ,\n")
        self._edit()
        self._editor_vars()["port"].set("0")
        for liquid in (None, "water"):
            self._declare_left_r2(liquid)
            self._ready()
            self.session._start_session()
            self.assertFalse(self.session.is_active())
        # Sucrose in another left valve is not the task valve.
        self._declare_left_r2(None)
        decl = self.session.reward_declaration()
        decl.set(decl.get().with_cell("left", "R1", "sucrose_10pct"))
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self._declare_left_r2("sucrose_10pct")
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.rules._prepared_rewards[0].port, 0)
        grid = self.session.reward_declaration().get()
        self.session._stop_session()
        path = os.path.join(self.session._session_dir, "config", valve_liquids.FILENAME)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(valve_liquids.parse(fh.read()), (grid, ["left"]))
        audit = self._audit()
        self.assertEqual([i.key for i in audit.issues if i.check == "valves"], [])
        self.assertNotIn("valves", audit.not_checked)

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

    def test_session_edit_runs_and_records_only_the_differences(self):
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
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self._running_widths(), [self._width_for(50.0)])
        self.assertEqual(
            self.rules._engine.rules[0]._trigger.nonstem_reward_prob, 0.25)
        self.assertIn("50 uL", self.rules._reward_var.get())
        # Nothing was saved: the file and the loaded rules are unchanged.
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), on_disk)
        self.assertEqual(self._loaded_rule("phase1")["nonstem_reward_prob"],
                         0.4)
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

    def test_a_tab_value_the_rig_cannot_use_prevents_start(self):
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
            self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=label)
            self.assertIsNone(self.rules._run, msg=label)
            message = self.rules._reward_var.get()
            self.assertIn(want, message, msg=label)
            self.assertIsNone(self.rules.command_permission())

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
            self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=raw)
            self.assertIsNone(self.rules._shown)
            self.showerror.reset_mock()
            self.rules._edit_shared()
            self._editor_vars()["reward_ul"].set(raw)
            self.rules._save_rules()
            self.showerror.assert_called()
        with open(self.rules_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_bad_tab_limit_prevents_start(self):
        self._edit()
        self.rules._limit_vars["max_rewards"].set("lots")
        self._ready()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.rules._run)
        message = self.rules._reward_var.get()
        self.assertIn("max_rewards", message)
        self.assertIsNone(self.rules.command_permission())

    def test_a_tab_volume_that_cannot_be_sized_prevents_start(self):
        for label, liquid, ul, want in (
                ("wrong liquid", "water", "50", "Expected sucrose_10pct"),
                ("zero", "sucrose_10pct", "0", "reward_ul")):
            self.session.reward_declaration().set(valve_liquids.default_grid(liquid))
            self._edit()
            self._editor_vars()["reward_ul"].set(ul)
            self.showerror.reset_mock()
            self._ready()
            self.session._start_session()
            self.assertFalse(self.session.is_active(), msg=label)
            self.assertIsNone(self.rules._run, msg=label)
            self.assertIn(want, self.rules._reward_var.get(), msg=label)

    def test_refresh_during_recording_keeps_the_session_edit(self):
        self._pick_profile(self._PHASE1_LABEL)
        self._edit()
        v = self._editor_vars()
        v["reward_ul"].set("50")
        v["nonstem_reward_prob"].set("0.25")
        self._ready()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.rules._form_changed()
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.rules._run.prepared.proposed.values()["edits"]
                         ["rules.p1_well_choice.reward_ul"], 50)
        self.assertEqual(self._running_widths(), [self._width_for(50.0)])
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
        self.assertFalse(self.session.is_active())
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

    def _space_minutes(self):
        """Start, returning the minutes the disk-space check was given."""
        seen = []
        real = session_controller.disk_space.start_space_check

        def spy(free, codec, minutes):
            seen.append(minutes)
            return real(free, codec, minutes)
        with mock.patch.object(session_controller.disk_space,
                               "start_space_check", spy):
            self.session._start_session()
        return seen[-1] if seen else "not checked"

    def test_start_space_uses_the_frozen_shaping_limit(self):
        """Final review FINAL-SPACE-LIMIT: the Rules limit as edited for this
        session, not 90 min, is what Start and the running check use."""
        self._edit()
        self.rules._limit_vars["max_minutes"].set("150")
        self._ready()
        self.assertEqual(self._space_minutes(), 150.0)
        self.assertTrue(self.session.is_active())
        self.assertEqual(self.session._plan_minutes, 150.0)

    def test_start_space_without_a_shaping_time_limit_has_none(self):
        self._use_limit(max_rewards=3)
        self._ready()
        self.assertIsNone(self._space_minutes())
        self.assertTrue(self.session.is_active())
        self.assertIsNone(self.session._plan_minutes)

    def test_under_tab_a_roster_change_after_preview_still_blocks_start(self):
        """The roster is not used under Tab, but Start still refuses after
        it changed since preview (owner: shared by default, ADR-0281)."""
        self._edit()
        self._ready()
        time.sleep(0.02)
        self._write_roster({"600": 80.0})
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("review", self.session._status_var.get())

    def test_an_emptied_debias_number_is_refused_at_save(self):
        self.rules._edit_shared()
        db = self.rules._editor_rows[0]["debias"]["vars"]
        db["mode"].set("uniform")
        db["min"].set("")
        self.rules._save_rules()
        self.assertIn("debias min is empty", self.showerror.call_args[0][1])
        self.askokcancel.assert_not_called()

    def test_the_switch_and_editor_lock_while_recording(self):
        self._edit()
        self._ready()
        self.session._start_session()
        self.rules._poll()
        [row] = self.rules._editor_rows
        locked = [*self.rules._panel._buttons, self.rules._reload_btn,
                  self.rules._save_rules_btn, *row["widgets"].values(),
                  *self.rules._limit_widgets]
        for w in locked:
            self.assertEqual(str(w.cget("state")), "disabled")
        self.assertEqual(str(self.rules._profile_cmb.cget("state")),
                         "disabled")
        self.session._stop_session()
        self.assertIsNone(self.rules._editing)
        self._edit()
        [row] = self.rules._editor_rows
        self.rules._poll()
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
        self.assertEqual(self.rules._shown.proposed.selection.animal, "601")
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        [reward] = self._manifest()["provenance"]["rules"]["rewards"]
        self.assertEqual(self._running_widths(), [reward["pulse_ms"]])
        return reward["pulse_ms"]

    def test_day_shaping_switch_after_refresh(self):
        self.assertEqual(self._day_switch_animal(refresh_first=True), 300)

    def test_day_shaping_switch_before_refresh(self):
        self.assertEqual(self._day_switch_animal(refresh_first=False), 300)

    def test_an_animal_change_drops_the_draft_immediately(self):
        self.rules._poll()
        self._edit()
        self._ready()
        self.animal = "601"
        self.rules._poll()
        self.assertFalse(self.session.is_active())
        self.rules._poll()
        self.assertIsNone(self.rules._editing)

    def test_reset_discards_a_preview_without_installing_it(self):
        self._edit()
        self._editor_vars()["reward_ul"].set("50")
        self._ready()
        self.assertIn("50 uL", self.rules._reward_var.get())
        self.assertIsNone(self.rules._run)
        self.assertFalse(self.rules._rewards_sized)
        self.assertEqual(self._editor_vars()["reward_ul"].get(), "50")
        self.rules._reset_editor()
        self._ready()                                  # the file: 300 ms typed
        self.session._start_session()
        self.assertEqual(self._running_widths(), [300])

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
        self.session._start_session()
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

    def test_limit_and_water_follow_the_ledger(self):
        """ADR-0309: only sent center-R2 events advance the limit, and the
        summary's task water is each delivery's volume frozen at Start, not
        the calibration file as it stands at Stop."""
        self._use_limit(max_rewards=3)
        self._ready()
        self.session._start_session()
        self._rule_reward()                                   # event 1
        real_send = self.dispatcher._send

        def boom(_cmd):
            raise OSError("serial hiccup")
        self.dispatcher._send = boom                          # failed
        self.assertFalse(self._fire("prime"))
        self.dispatcher._send = lambda _cmd: False            # part-way
        self.dispatcher._send_uncertain = lambda: True
        self.assertFalse(self._fire("prime"))
        self.dispatcher._send, self.dispatcher._send_uncertain = real_send, None
        # Someone edits the calibration during the recording.
        with open(self.cal_path, "w", encoding="utf-8") as fh:
            fh.write(_CALIBRATION_CSV.replace("55.666666666666664", "99"))
        reward_volume.reload_calibration(self.cal_path)
        self._rule_reward()                                   # event 2
        self._rule_reward(reason="topup")                     # not an event
        self.assertIsNone(self.rules.limit_reached())
        self.session._stop_session()
        summary = self._summary()
        self.assertEqual(summary["session_limit"]["rewards"], 2)
        water = summary["estimated_water"]
        self.assertEqual(water["pulses"], 3)
        self.assertAlmostEqual(water["ul"], round(3 * 55.666666666666664, 1))
        with open(os.path.join(self.session._session_dir, "task",
                               f"deliveries_{self.session._session_id}.csv"),
                  encoding="utf-8") as fh:
            rows = deliveries.parse_csv(fh.read())
        self.assertEqual(sorted(r["outcome"] for r in rows),
                         ["failed", "sent", "sent", "sent", "uncertain"])
        with open(os.path.join(self.session._session_dir, "summary",
                               f"session_summary_{self.session._session_id}.txt"),
                  encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("Water (all):", text)
        self.assertIn("Uncertain:   1 send may have opened a valve", text)
        self.assertNotIn("deliveries", {i.check for i in self._audit().issues})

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

    def test_training_progress_counts_limit_events(self):
        """ADR-0330: the camera layout's limit figure reads the same count
        the limit uses; top-ups are not events, and nothing shows between
        recordings."""
        self._use_limit(max_rewards=3, max_minutes=45)
        self._ready()
        self.assertIsNone(self.rules.training_progress())
        self.session._start_session()
        self._rule_reward()
        self._rule_reward(reason="topup")
        p = self.rules.training_progress()
        self.assertEqual((p["unit"], p["count"], p["max_count"], p["max_minutes"]),
                         ("events", 1, 3, 45))
        self.assertGreaterEqual(p["training_s"], 0.0)
        self.session._stop_session()
        self.assertIsNone(self.rules.training_progress())

    def test_topups_and_rewards_before_start_do_not_count(self):
        self._use_limit(max_rewards=2)
        self._ready()
        self.assertFalse(self._fire())
        self.assertFalse(self._fire("topup"))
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
        self.rules._form_changed()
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
        self.rules._limit.clock._start -= 45 * 60      # 45 minutes later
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
        self.rules._limit.clock._start -= minutes * 60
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
            # Training ended at the limit's instant, not when it was noticed.
            self.assertEqual(hit["elapsed_s"], 45 * 60.0)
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

    def test_pause_stops_rewards_and_the_clock_until_resume(self):
        """docs/decisions/0301: Pause refuses every send at once and the
        paused time does not count toward the limit; Resume restores both."""
        self._use_limit(max_rewards=150, max_minutes=45)
        self._ready()
        self.assertFalse(self.rules.pause_available())      # nothing recording
        self.session._start_session()
        self.assertTrue(self.rules.pause_available())
        self.assertTrue(self._fire())
        self.rules.set_paused(True)
        self.assertTrue(self.rules.is_paused())
        self.assertFalse(self._fire())
        self.assertFalse(self._fire("topup"))
        self.assertIn("paused", self.rules._gate_reason())
        clock = self.rules._limit.clock                     # an hour passes
        clock._start -= 3600
        clock._pause_open -= 3600
        self.rules._poll()
        self.assertIsNone(self.rules.limit_reached())
        self.assertIn("paused 60:", self.rules._status_var.get())
        self.rules.set_paused(False)
        self.assertFalse(self.rules.is_paused())
        self.rules._poll()
        self.assertTrue(self._fire())
        self.assertIsNone(self.rules.limit_reached())
        self.session._stop_session()
        block = self._summary()["training_clock"]
        self.assertEqual([p["cause"] for p in block["pauses"]], ["operator"])
        self.assertGreaterEqual(block["paused_s"], 3600)
        self.assertLess(block["training_s"], 60)
        self.assertEqual(block["counted"], 2)
        self.assertFalse(self.rules.pause_available())

    def test_resume_cannot_reopen_a_limit_that_ended_training(self):
        self._use_limit(max_rewards=1)
        self._ready()
        self.session._start_session()
        self._rule_reward()
        self.assertIsNotNone(self.rules.limit_reached())
        self.rules.set_paused(True)
        self.rules.set_paused(False)
        self.assertFalse(self._fire())
        self.assertIsNotNone(self.rules.limit_reached())

    def test_stop_while_paused_closes_the_pause(self):
        self._ready()
        self.session._start_session()
        self.rules.set_paused(True)
        self.session._stop_session()
        block = self._summary()["training_clock"]
        self.assertIsNotNone(block["pauses"][0]["end_s"])
        self.assertFalse(self.rules.is_paused())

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

    def test_a_limit_the_rig_cannot_read_prevents_start(self):
        self._use_limit(max_rewards=-1)
        self.assertIn("max_rewards", self.rules._load_error)
        self._ready()
        self.assertFalse(self.session.is_active())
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
        self._ready()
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
        # Design §6, ADR-0309: the top-up is not an event.
        self.assertEqual(limit["rewards"], 1)

    def test_the_clock_starts_at_session_start_not_at_preview(self):
        self._use_limit(max_minutes=45)
        self._ready()
        self.rules._limit.t0_mono = 0.0                 # a stale arm-time value
        time.sleep(0.01)
        self.session._start_session()
        t0 = self.session._manifest.t0["mono"]
        self.assertEqual(self.rules._limit.t0_mono, t0)
        self.rules._form_changed()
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
            self._press(2, 300)
            self._serial(f"{2000 + i},REWARD,2,MANUAL,300")
        self.assertEqual(self.rules._limit.rewards, 0)
        self.assertIsNone(self.rules.limit_reached())
        self.assertTrue(self._fire())

    def test_a_phase3_recording_never_shows_the_shaping_banner(self):
        self._use_limit(max_rewards=1)
        self._ready()
        self.assertFalse(self._fire())
        self._select_cued()
        self.session._start_session()
        self.assertTrue(self.session.is_active())
        self.assertFalse(self._fire())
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
        self.released = 0
        self.chosen = "never asked"

    def widget(self):
        return self._frame

    def apply(self, info):
        pass

    def release_for_switch(self):
        self.released += 1
        return True

    def prepare_shutdown(self):
        return True

    def procedure_choices(self):
        return [("p1", "Phase 1")]

    def choose_procedure(self, key):
        self.chosen = key


SHAPING_P1 = "Shaping: Phase 1"
CUED_STANDARD = "Cued: Standard (phase3.json)"
FREE_CHOICE_LABEL = "Free recording"


class TaskSelectorTest(unittest.TestCase):
    """The Task tab's procedure list is the session mode, is chosen afresh
    for every session (ADR-0332) and is locked while a session records
    (ADR-0245)."""

    def setUp(self):
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        _stub_dialogs(self)
        self.recording = False
        folder = tempfile.mkdtemp(prefix="test_task_selector_")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.task = TaskControlView(
            self.root, phase3_cls=_Child, rules_cls=_Child,
            session_active=lambda: self.recording,
            roster_path=os.path.join(folder, "animals.json"))

    def _pick(self, label):
        self.task._selector_var.set(label)
        self.task._on_select()

    def test_nothing_is_chosen_at_first(self):
        self.assertEqual(list(self.task._selector["values"]),
                         [SHAPING_P1, CUED_STANDARD, "Cued: Phase 1", "Free recording"])
        self.assertEqual(self.task._selector_var.get(), "")
        self.assertIsNone(self.task.choice())
        self.assertEqual(self.task.procedure_problem(),
                         "No procedure is chosen for this session.")
        self.assertTrue(self.task._choose_panel.widget().winfo_manager())

    def test_labels_and_modes(self):
        self._pick(CUED_STANDARD)
        self.assertEqual((self.task.session_mode(), self.task.choice()), ("phase3", ("phase3", "")))
        self.assertEqual((self.task.phase3.chosen, self.task.rules.chosen), ("", None))
        self._pick(SHAPING_P1)
        self.assertEqual((self.task.session_mode(), self.task.choice()), ("rules", ("rules", "p1")))
        self.assertEqual((self.task.phase3.chosen, self.task.rules.chosen), (None, "p1"))
        self.assertEqual(self.task.phase3.released, 1)
        self.assertIsNone(self.task.procedure_problem())
        self.assertFalse(self.task._choose_panel.widget().winfo_manager())

    def test_animal_change_and_stop_clear_the_choice(self):
        for clear in (lambda: self.task._animal_var.set("601"), self.task.clear_procedure):
            self._pick(SHAPING_P1)
            clear()
            self.assertIsNone(self.task.choice())
            self.assertEqual(self.task._selector_var.get(), "")
            self.assertIsNone(self.task.rules.chosen)
            self.assertTrue(self.task._choose_panel.widget().winfo_manager())
        # Never while a session records: its procedure is fixed until Stop.
        self._pick(SHAPING_P1)
        self.recording = True
        self.task.clear_procedure()
        self.task._animal_var.set("602")
        self.assertEqual(self.task.choice(), ("rules", "p1"))

    def test_a_controller_that_lost_its_choice_clears_the_list(self):
        chosen = {"now": True}
        self.task.rules.procedure_chosen = lambda: chosen["now"]
        self._pick(SHAPING_P1)
        self.assertIsNone(self.task.procedure_problem())
        chosen["now"] = False                 # e.g. a reload dropped the phase
        self.assertEqual(self.task.procedure_problem(),
                         "No procedure is chosen for this session.")
        self.assertIsNone(self.task.choice())
        self.assertEqual(self.task._selector_var.get(), "")
        chosen["now"] = True
        self._pick(SHAPING_P1)                # the same entry again works
        self.assertEqual((self.task.choice(), self.task.rules.chosen), (("rules", "p1"), "p1"))

    def test_clearing_does_not_wait_for_the_old_controller(self):
        """A cue still to silence holds the panel, never the choice."""
        self._pick(CUED_STANDARD)
        self.task.phase3.release_for_switch = lambda: False
        self.task.clear_procedure()
        self.assertIsNone(self.task.choice())
        self.assertIsNone(self.task.phase3.chosen)
        self.assertEqual(self.task.procedure_problem(),
                         "No procedure is chosen for this session.")
        self.assertTrue(self.task.phase3.widget().winfo_manager())
        self.task.clear_procedure()
        self.task._animal_var.set("601")
        self.showerror.assert_not_called()    # it may run from the Session poll
        # Choosing another kind still asks the old controller, out loud.
        self._pick(FREE_CHOICE_LABEL)
        self.showerror.assert_called_once()
        self.assertIsNone(self.task.choice())

    def test_procedures_sharing_a_label_stay_distinct(self):
        self.task.rules.procedure_choices = lambda: [("a", "Same"), ("b", "Same")]
        self.task.phase3.procedure_choices = lambda: [("x", "Standard (phase3.json)")]
        self.task._fill_choices()
        self.assertEqual(self.task._choices, {
            "Shaping: Same": ("rules", "a"), "Shaping: Same (b)": ("rules", "b"),
            CUED_STANDARD: ("phase3", ""), f"{CUED_STANDARD} (x)": ("phase3", "x"),
            "Free recording": ("free", "")})

    def test_an_alias_moved_to_another_rat_clears_the_choice(self):
        roster = os.path.join(tempfile.mkdtemp(prefix="test_alias_choice_"), "animals.json")
        self.addCleanup(shutil.rmtree, os.path.dirname(roster), ignore_errors=True)

        def owner(rat, pad=""):
            with open(roster, "w", encoding="utf-8") as fh:
                json.dump({"schema_version": 5, "animals": [
                    {"id": a, "aliases": ["pilot"] if a == rat else []}
                    for a in ("600", "601")]}, fh)
                fh.write(pad)

        owner("600")
        task = TaskControlView(self.root, phase3_cls=_Child, rules_cls=_Child,
                               roster_path=roster)
        task._animal_var.set("pilot")
        self.assertTrue(task.choose("free"))
        self.assertIsNone(task.procedure_problem())
        owner("601", pad="\n")
        self.assertEqual(task.procedure_problem(), "No procedure is chosen for this session.")
        self.assertIsNone(task.choice())

    def test_cannot_change_while_a_session_records(self):
        self._pick(SHAPING_P1)
        before = self.task.rules.released
        self.recording = True
        self._pick(CUED_STANDARD)
        self.assertEqual(self.task.session_mode(), "rules")
        self.assertEqual(self.task._selector_var.get(), SHAPING_P1)
        self.assertEqual(self.task.rules.released, before)  # not disarmed
        self.showinfo.assert_called_once()
        self.assertIn("Stop the session first", self.showinfo.call_args[0][1])
        # Re-picking the current one is not a change and shows nothing more.
        self._pick(SHAPING_P1)
        self.showinfo.assert_called_once()
        self.recording = False
        self._pick(CUED_STANDARD)
        self.assertEqual(self.task.session_mode(), "phase3")
        self.assertEqual(self.task.rules.released, before + 1)

    def test_no_getter_never_locks(self):
        task = TaskControlView(self.root, phase3_cls=_Child, rules_cls=_Child)
        self.assertTrue(task.choose("rules", "p1"))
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
        # Nothing chosen: Start is disabled, and refused if pressed anyway.
        session._update_start_ready()
        session._refresh_mode_readout()
        self.assertTrue(session._start_btn.instate(["disabled"]))
        self.assertEqual(session._mode_var.get(), "Mode: no procedure chosen")
        self.assertEqual((session.header_state()["mode"], session._stage_var.get()),
                         ("", ""))
        session._start_session()
        self.assertFalse(session.is_active())
        self.assertEqual(self.showwarning.call_args[0][0], "Session - no procedure chosen")
        self.assertTrue(task.choose("rules", "p1"))
        self.assertEqual(session._selected_mode(), "rules")
        session._update_start_ready()
        session._refresh_mode_readout()
        self.assertFalse(session._start_btn.instate(["disabled"]))
        self.assertTrue(session._mode_var.get().startswith("Mode: Rules Shaping"),
                        session._mode_var.get())
        self.assertEqual(session.header_state()["mode"], "rules")

        # While the panel records, the selector cannot be moved.
        session._active = True
        self.addCleanup(setattr, session, "_active", False)
        self.assertTrue(experiment_control.session_recording(session_ref))
        task._selector_var.set(CUED_STANDARD)
        task._on_select()
        self.assertEqual(task.session_mode(), "rules")
        self.showinfo.assert_called_once()

    def test_stop_clears_the_choice_and_disables_start(self):
        session_ref = {}
        task = TaskControlView(
            self.root, phase3_cls=_Child, rules_cls=_Child,
            session_active=lambda: experiment_control.session_recording(
                session_ref))
        session = session_ref["session"] = self._panel(task)
        self.assertTrue(task.choose("rules", "p1"))
        session._active = True
        self.addCleanup(setattr, session, "_active", False)
        session._update_start_ready()
        self.assertFalse(session._start_btn.instate(["disabled"]))
        session._release_stopped_task(mock.Mock())
        self.assertFalse(session.is_active())
        self.assertIsNone(task.choice())
        self.assertIsNone(task.rules.chosen)
        self.assertTrue(session._start_btn.instate(["disabled"]))

    def test_no_task_tab_means_phase3_sessions_only(self):
        self.assertEqual(experiment_control.session_task_wiring(None),
                         {"rules": None, "session_mode": None,
                          "procedure_problem": None, "session_ended": None})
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
