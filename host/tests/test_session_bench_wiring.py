"""
test_session_bench_wiring.py - the Session panel's Bench / Test Run switch
(docs/decisions/0254).

A bench, demo or dry run used to land among the real sessions, and was kept
out of the records only by typing its id into host/session_ignore.json. With
the switch ticked, Start writes the bundle under ``bench_tests/`` beside the
recordings root and labels it ``test: true``. These tests drive the real
``SessionControlView`` (no camera, Phase 3 tab or serial link) and then read
the bundle with the same readers the records tools use.

Needs a Tk display; skips itself without one.

Run from host/:  python -m unittest tests.test_session_bench_wiring
"""

from __future__ import annotations

import gc
import json
import os
import shutil
import tempfile
import tkinter as tk
import unittest
import unittest.mock as mock
from pathlib import Path

from tmaze.core import protocol
from tmaze.core.reward import valve_liquids
from tmaze.core.records import daily_log, records_audit
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.session import session_registry
from tmaze.io import derivatives_io
from tmaze.tools import dlc_offline
from tmaze.ui import session_controller
from tmaze.ui.session_controller import SessionControlView


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:                # no display (headless CI)
        raise unittest.SkipTest(f"Tk unavailable: {exc}")
    root.withdraw()
    return root


class SessionBenchWiringTest(unittest.TestCase):

    def setUp(self):
        # Free earlier suites' Tk variables now, on the main thread: left to a
        # garbage collection on a session's worker thread they abort the whole
        # run ("Tcl_AsyncDelete: ... wrong thread"), as test_tracker_view_options
        # found.
        gc.collect()
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        for name in ("showwarning", "showerror", "showinfo"):
            p = mock.patch(f"tkinter.messagebox.{name}")
            p.start()
            self.addCleanup(p.stop)
        self.base = tempfile.mkdtemp(prefix="test_bench_wiring_")
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.recordings = os.path.join(self.base, "phase3_recordings")
        self.bench = os.path.join(self.base, "bench_tests")
        os.makedirs(self.recordings)
        # Never the rig's own prefs, session_meta defaults or daily table.
        from tmaze.core import config_problems
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        prefs = os.path.join(self.base, "rig_prefs_test.json")
        for target, new in (
                ("tmaze.paths.prefs_path", lambda: Path(prefs)),
                ("tmaze.ui.session_controller.SESSION_META_DEFAULTS_PATH",
                 os.path.join(self.base, "session_meta_test.json"))):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(session_controller.daily_log, "load",
                              lambda *a, **k: daily_log.DailyLog([]))
        p.start()
        self.addCleanup(p.stop)

        self.animal = "000"
        # No task tab is wired in this fixture. Use a real Free recording
        # instead of accepting a missing Phase 3 writer (ADR-0297).
        self.mode = "free"
        self.weights_asked = []
        self.answers = []
        self.asked = []

        def ask_weight(animal):
            self.weights_asked.append(animal)
            return None

        def confirm(title, message):
            self.asked.append(message)
            return self.answers.pop(0)

        from tests.test_session_rules_wiring import _FakeCamera
        self.session = SessionControlView(
            self.root, camera=_FakeCamera(self.base),
            send=lambda _cmd: None, recordings_root=self.recordings,
            animal_id=lambda: self.animal, ask_weight=ask_weight,
            session_mode=lambda: self.mode, confirm=confirm)
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        self.addCleanup(self.session.close)
        # 600 active, 601 retired; 000 is not on the roster (as on the rig).
        self.session._animals = AnimalRegistry(
            [{"id": "600"}, {"id": "601", "active": False}])

    # ------------------------------------------------------------- helpers
    def _run(self, bench):
        if self.mode == "rules":
            # Use an actual prepared dummy run, including for the shared
            # destination-collision tests. No physical sender or live roster.
            from tests.test_session_rules_wiring import _FakePipeline, _FakeTracker
            from tmaze.ui.rules_view import RulesControlView
            if self.session._rules is None:
                roster = Path(self.base) / "animals.json"
                roster.write_text('{"schema_version":5,"animals":[{"id":"600"}]}')
                rules = self.session._rules = RulesControlView(
                    self.root, tracker=_FakeTracker(), pipeline=_FakePipeline(),
                    animal_id=lambda: self.animal, animals_path=roster, send=lambda _: True)
                self.addCleanup(rules.close)
                self.session.reward_declaration().set(valve_liquids.default_grid("10% sucrose"))
                rules.bind_liquid(self.session.reward_declaration())
            rules = self.session._rules
            rules._form_changed()
            self.assertIsNotNone(rules._shown, rules._reward_var.get())
        self.session._bench_var.set(bench)
        self.session._refresh_bench_banner()
        self.session._start_session()
        started = self.session._active
        if started:
            self.session._stop_session()
        return started

    def _read(self, *parts):
        with open(os.path.join(self.session._session_dir, *parts),
                  encoding="utf-8") as fh:
            return json.load(fh)

    def _labels(self):
        sid = self.session._session_id
        return (self._read(f"session_{sid}.json"),
                self._read("config", "session_meta.json"))

    # --------------------------------------------------------------- tests
    def test_bench_run_is_written_to_bench_tests_and_labelled_test(self):
        self.assertTrue(self._run(bench=True))
        sid = self.session._session_id
        self.assertEqual(os.path.normpath(self.session._session_dir),
                         os.path.normpath(os.path.join(self.bench, sid)))
        manifest, meta = self._labels()
        self.assertIs(manifest["test"], True)
        self.assertIs(meta["test"], True)
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertEqual(self.weights_asked, [])     # no weight on the bench
        self.assertEqual(self.asked, [])             # 000 is not a rat

    def test_switch_off_records_as_before(self):
        self.animal = "600"
        self.assertTrue(self._run(bench=False))
        self.assertEqual(
            os.path.normpath(os.path.dirname(self.session._session_dir)),
            os.path.normpath(self.recordings))
        manifest, meta = self._labels()
        self.assertIs(manifest["test"], False)
        self.assertIs(meta["test"], False)
        self.assertFalse(os.path.exists(self.bench))
        self.assertEqual(self.weights_asked, ["600"])

    def test_rules_shaping_bench_run(self):
        self.mode = "rules"
        self.session.apply(protocol.classify("0,MODE,FREEROAM"))
        self.assertTrue(self._run(bench=True))
        manifest, meta = self._labels()
        self.assertEqual(manifest["session_mode"], "rules")
        self.assertIs(manifest["test"], True)
        self.assertIs(meta["test"], True)
        self.assertTrue(self.session._session_dir.startswith(self.bench))

    def test_rostered_rat_is_asked_and_no_leaves_nothing(self):
        self.animal = "600"
        self.answers = [False]
        self.assertFalse(self._run(bench=True))
        self.assertEqual(len(self.asked), 1)
        self.assertIn("rat 600", self.asked[0])
        self.assertFalse(os.path.exists(self.bench))
        self.assertEqual(os.listdir(self.recordings), [])
        self.assertEqual(self.weights_asked, [])

    def test_rostered_rat_yes_records_a_bench_run(self):
        self.animal = "600"
        self.answers = [True]
        self.assertTrue(self._run(bench=True))
        self.assertTrue(self.session._session_dir.startswith(self.bench))

    def test_retired_rat_is_asked_too(self):
        self.animal = "601"
        self.answers = [False]
        self.assertFalse(self._run(bench=True))
        self.assertEqual(len(self.asked), 1)

    def test_unknown_id_is_not_asked(self):
        self.animal = "bench_rig"
        self.assertTrue(self._run(bench=True))
        self.assertEqual(self.asked, [])

    def test_switch_locked_while_recording(self):
        s = self.session
        s._bench_var.set(True)
        s._refresh_bench_banner()
        self.assertEqual(str(s._bench_cb.cget("state")), "normal")
        self.assertEqual(s._bench_banner.winfo_manager(), "grid")
        self.assertIn("BENCH", s._mode_var.get())
        s._start_session()
        self.assertTrue(s._active)
        self.assertEqual(str(s._bench_cb.cget("state")), "disabled")
        s._stop_session()
        self.assertEqual(str(s._bench_cb.cget("state")), "normal")
        s._bench_var.set(False)
        s._refresh_bench_banner()
        self.assertEqual(s._bench_banner.winfo_manager(), "")
        self.assertNotIn("BENCH", s._mode_var.get())

    def test_switch_starts_off(self):
        self.assertFalse(self.session._bench_var.get())

    def test_000_without_switch_shows_hint(self):
        self.session._bench_var.set(False)
        self.session._start_session()
        self.assertIn("session_ignore.json", self.session._status_base)
        self.session._stop_session()

    def test_bench_folder_follows_a_recordings_folder_change(self):
        # What the Storage dialog does to the live panel on Save.
        new_base = os.path.join(self.base, "other_drive")
        self.session._recordings_root = os.path.join(new_base,
                                                     "phase3_recordings")
        self.assertTrue(self._run(bench=True))
        self.assertEqual(
            os.path.normpath(os.path.dirname(self.session._session_dir)),
            os.path.normpath(os.path.join(new_base, "bench_tests")))

    def _add_video(self, bundle, sid):
        os.makedirs(os.path.join(bundle, "video"), exist_ok=True)
        with open(os.path.join(bundle, "video", sid + ".mkv"), "wb") as fh:
            fh.write(b"placeholder")

    def test_bench_bundle_never_reaches_the_records(self):
        # A bench run left under a real rat's id (the review's worry, [A-20]),
        # next to a real session that must stay.
        self.animal = "601"
        self.assertTrue(self._run(bench=False))
        real_sid, real = self.session._session_id, self.session._session_dir
        self._add_video(real, real_sid)
        self.animal = "600"
        self.answers = [True]
        self.assertTrue(self._run(bench=True))
        sid, bundle = self.session._session_id, self.session._session_dir
        self._add_video(bundle, sid)

        # Not scanned where it is...
        rows, _tags = session_registry.build(self.recordings)
        self.assertEqual([r["session_id"] for r in rows], [real_sid])
        # ...and still left out if someone moves it among the real sessions:
        # the registry, the integrity check's session list (records_check
        # works from the registry) and the DLC queue keep only the real one.
        moved = os.path.join(self.recordings, sid)
        shutil.copytree(bundle, moved)
        rows, _tags = session_registry.build(self.recordings)
        self.assertEqual([r["session_id"] for r in rows], [real_sid])
        self.assertEqual(
            [t[0] for t in records_audit.session_triples(rows, [], set())],
            [real_sid])
        self.assertEqual(
            list(dlc_offline.dlc_sessions({real_sid: real, sid: moved})),
            [real_sid])
        self.assertEqual(list(derivatives_io.session_bundles(
            [self.recordings])), [real_sid])


if __name__ == "__main__":
    unittest.main()
