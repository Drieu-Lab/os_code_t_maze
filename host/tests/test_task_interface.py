"""
test_task_interface.py - the Session panel's task interface and the
summary inputs each task gives (WP-4G7, docs/decisions/0265).

Pure: no Tk, no files except a temp bundle config copy.

Run from host/:  python -m unittest tests.test_task_interface
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from tmaze.core import runtime_errors
from tmaze.core.session import task_interface, task_summary
from tmaze.core.session.task_interface import (
    NoTask, SessionTask, StartChecks, SummaryContext, TASK_METHODS)


class TaskListTest(unittest.TestCase):

    def test_the_name_list_is_the_protocol(self):
        declared = [name for name, _ in inspect.getmembers(SessionTask,
                                                           inspect.isfunction)
                    if not name.startswith("_")]
        self.assertEqual(sorted(declared), sorted(TASK_METHODS))
        self.assertEqual(len(set(TASK_METHODS)), len(TASK_METHODS))

    def test_no_task_answers_every_name(self):
        for mode in ("phase3", "rules"):
            stand_in = NoTask(mode)
            for name in TASK_METHODS:
                self.assertTrue(callable(getattr(stand_in, name, None)),
                                msg=f"NoTask has no {name}")


class NoTaskTest(unittest.TestCase):
    """The stand-in keeps what the panel did without a tab: never refuses or
    asks at Start, ties nothing, records nothing of a task."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_task_interface_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_empty_answers(self):
        task = NoTask("phase3")
        self.assertIsNone(task.is_armed())
        self.assertIsNone(task.armed_animal())
        self.assertIsNone(task.armed_registry())
        self.assertEqual(task.start_checks(), StartChecks([], False))
        self.assertIsNone(task.set_session_context("s", out_dir="x"))
        self.assertIsNone(task.on_stop())
        self.assertIsNone(task.after_stop())
        self.assertEqual(task.stream_paths(), {})
        self.assertEqual(task.manifest_provenance(), {})
        self.assertIsNone(task.config_copy())
        self.assertIsNone(task.settings_used())
        self.assertIsNone(task.current_trial_index())
        self.assertIsNone(task.limit_reached())
        self.assertEqual(task.pre_start_rewards(), [])
        self.assertTrue(task_interface.is_no_task(task))

    def test_stage(self):
        self.assertEqual(NoTask("phase3").stage_label(), "")
        self.assertEqual(NoTask("rules").stage_label(), "rules")

    def test_phase3_summary_is_a_session_without_task_data(self):
        calls = []
        ctx = SummaryContext(t0_iso=None, session_dir=None,
                             locomotor=lambda: calls.append(1) or "loco")
        self.assertEqual(NoTask("phase3").summary_inputs(ctx), {
            "cued": None, "locomotor": "loco", "seed": None, "tones": {},
            "params": {}, "reward_port": 2, "pre_start_trials": None,
            "session_cap": None, "water_target": None,
            "restart_water": None})
        self.assertEqual(calls, [1])

    def test_rules_summary_has_no_pulses_and_never_asks_for_locomotion(self):
        ctx = SummaryContext(t0_iso=None, session_dir=self.tmp,
                             locomotor=lambda: self.fail("asked"))
        self.assertEqual(NoTask("rules").summary_inputs(ctx), {
            "reward_port": 2, "session_mode": "rules", "rules_pulses": [],
            "rules_first_reward_pulses": 0, "session_limit": None})


class FreeTaskTest(unittest.TestCase):
    """A Free Recording's task (docs/decisions/0284): nothing to arm or tie,
    stage "Free", a settings record with no settings, no locomotion asked."""

    def test_answers_every_name_and_is_not_the_stand_in(self):
        task = task_interface.FreeTask()
        for name in TASK_METHODS:
            self.assertTrue(callable(getattr(task, name, None)), msg=name)
        self.assertFalse(task_interface.is_no_task(task))
        self.assertIsNone(task.is_armed())
        self.assertEqual(task.start_checks(), StartChecks([], False))
        self.assertEqual(task.stream_paths(), {})
        self.assertEqual(task.manifest_provenance(), {})
        self.assertIsNone(task.config_copy())

    def test_stage_settings_and_summary(self):
        task = task_interface.FreeTask()
        self.assertEqual(task.stage_label(), "Free")
        self.assertEqual(task.settings_used(),
                         {"settings_from": "files", "settings": []})
        ctx = SummaryContext(t0_iso=None, session_dir=None,
                             locomotor=lambda: self.fail("asked"))
        expected = {"session_mode": "free", "reward_port": 2}
        self.assertEqual(task.summary_inputs(ctx), expected)
        # The stand-in for a free label answers the same summary.
        self.assertEqual(NoTask("free").summary_inputs(ctx), expected)
        self.assertEqual(NoTask("free").stage_label(), "Free")

    def test_error_source_is_named(self):
        self.assertEqual(task_interface.TASK_ERROR_SOURCE["free"], "free_task")


class CollectPartsTest(unittest.TestCase):

    def setUp(self):
        runtime_errors.clear()
        self.addCleanup(runtime_errors.clear)
        quiet = mock.patch("sys.stderr")       # the report's console line
        quiet.start()
        self.addCleanup(quiet.stop)

    def _boom(self):
        raise ValueError("boom")

    def test_a_failing_part_is_left_out_and_counted(self):
        out = task_interface.collect_parts(
            "phase3", [("a", lambda: 1), ("b", self._boom), ("c", lambda: 3)])
        self.assertEqual(out, {"a": 1, "c": 3})
        self.assertEqual(list(out), ["a", "c"])
        err = runtime_errors.get("phase3_task")
        self.assertEqual(err.count, 1)
        self.assertEqual(err.first_text, "b: ValueError: boom")

    def test_keep_failed_keeps_the_key_as_none(self):
        out = task_interface.collect_parts(
            "rules", [("a", self._boom), ("b", lambda: 2)], keep_failed=True)
        self.assertEqual(out, {"a": None, "b": 2})
        self.assertIsNotNone(runtime_errors.get("rules_task"))


class TaskSummaryTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_task_summary_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _snap(self, stimulus=None):
        rows = [SimpleNamespace(trial_start_iso="2026-12-10T10:00:00"),
                SimpleNamespace(trial_start_iso="2026-12-10T10:05:00")]
        return SimpleNamespace(
            seed=42, rows=rows, high_tone_is_left=True,
            high_tone_is_left_source="animals.json", high_tone_hz=12000,
            low_tone_hz=4000, stimulus=stimulus)

    def test_tones_of_a_tone_run(self):
        self.assertEqual(task_summary.tones_from_snapshot(self._snap()), {
            "high_tone_is_left": True,
            "high_tone_is_left_source": "animals.json",
            "high_tone_hz": 12000, "low_tone_hz": 4000})

    def test_tones_of_an_am_noise_run(self):
        st = SimpleNamespace(kind="am_noise", is_am=True, am_fast_hz=20,
                             am_slow_hz=5)
        tones = task_summary.tones_from_snapshot(self._snap(st))
        self.assertEqual((tones["cue_stimulus"], tones["am_fast_hz"],
                          tones["am_slow_hz"]), ("am_noise", 20, 5))

    def test_trials_before_t0(self):
        self.assertEqual(task_summary.pre_start_trial_count(
            self._snap(), "2026-12-10T10:01:00"), 1)
        self.assertIsNone(task_summary.pre_start_trial_count(None, "x"))

    def test_phase3_kwargs_from_a_snapshot(self):
        snap = self._snap()
        with mock.patch.object(task_summary.phase3_stats, "compute",
                               return_value="stats") as compute:
            out = task_summary.phase3_summary_kwargs(
                snapshot=snap, t0_iso="2026-12-10T10:01:00", locomotor="loco",
                params={"p": 1}, reward_port=0, session_cap={"enabled": True},
                water_target={"w": 1}, restart_water=None)
        compute.assert_called_once_with(snap)
        self.assertEqual(out["cued"], "stats")
        self.assertEqual(out["seed"], 42)
        self.assertEqual(out["pre_start_trials"], 1)
        self.assertEqual(out["reward_port"], 0)
        self.assertEqual(out["session_cap"], {"enabled": True})
        self.assertEqual(out["tones"]["high_tone_hz"], 12000)

    def test_rules_kwargs_name_the_first_pulse_port(self):
        self.assertEqual(task_summary.rules_summary_kwargs([(1, 300), (2, 300)]),
                         {"reward_port": 1, "session_mode": "rules",
                          "rules_pulses": [(1, 300), (2, 300)],
                          "rules_first_reward_pulses": 0,
                          "session_limit": None})
        self.assertEqual(task_summary.rules_summary_kwargs(
            [(2, 300)], first_reward_pulses=1)["rules_first_reward_pulses"], 1)
        self.assertEqual(task_summary.rules_summary_kwargs(
            [], session_limit={"max_rewards": 150})["session_limit"],
            {"max_rewards": 150})

    def test_only_an_identifiable_old_copy_supplies_task_params(self):
        self.assertEqual(task_summary.task_params_from_bundle(None), {})
        # No surviving settings are not evidence of today's defaults (ADR-0288).
        self.assertEqual(task_summary.task_params_from_bundle(self.tmp), {})
        os.makedirs(os.path.join(self.tmp, "config"))
        path = os.path.join(self.tmp, "config", "phase3.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{broken")
        self.assertEqual(task_summary.task_params_from_bundle(self.tmp), {})
        copy = {"sequence": {"block_size": 10}, "reward": {"pulse_ms": 365}}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(copy, fh)
        self.assertEqual(task_summary.task_params_from_bundle(self.tmp), {})
        copy["reward"].update(pulse_ms_source="animals.json:reward_ul", pulse_ms_field=470)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(copy, fh)
        params = task_summary.task_params_from_bundle(self.tmp)
        self.assertEqual(params["block_size"], 10)
        self.assertEqual(params["reward_pulse_ms"], 365)
        self.assertIsNone(params.get("session_cap"))
        self.assertIsNone(params.get("max_topups"))

    def _bundle(self, name: str) -> str:
        config = os.path.join(self.tmp, name, "config")
        os.makedirs(config)
        return config

    def test_the_settings_record_gives_the_same_params_as_the_old_copy(self):
        """docs/decisions/0277: one session's settings, recorded the old way
        (a rebuilt phase3.json with _field / _source keys) and the new way
        (the file as loaded + session_settings_used.json), summarise alike."""
        from tmaze.core.phase3 import phase3_config
        from tmaze.core.session import settings_used
        used = phase3_config.default_config()
        used["reward"]["pulse_ms"] = 365
        used["sequence"].update(block_size=10, generator="debias_blocks")
        used["session_cap"]["max_trials"] = 120
        old_copy = json.loads(json.dumps(used))
        old_copy["reward"].update(pulse_ms_field=500,
                                  pulse_ms_source="animals.json:reward_ul")
        old = self._bundle("old")
        with open(os.path.join(old, "phase3.json"), "w", encoding="utf-8") as fh:
            json.dump(old_copy, fh)
        new = self._bundle("new")
        with open(os.path.join(new, "phase3.json"), "w", encoding="utf-8") as fh:
            json.dump(phase3_config.default_config(), fh)   # file as loaded
        rows = phase3_config.settings_rows(
            used, pulse_source="animals.json:reward_ul", cue_source="config", tab_values=False)
        with open(os.path.join(new, settings_used.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            json.dump(settings_used.build_record(
                session_id="new", session_mode="phase3", stage="Phase 3",
                settings_from="files", settings=rows), fh)
        got_old = task_summary.task_params_from_bundle(os.path.dirname(old))
        got_new = task_summary.task_params_from_bundle(os.path.dirname(new))
        self.assertEqual(got_new, got_old)
        self.assertEqual(got_new["reward_pulse_ms"], 365)
        self.assertEqual(got_new["block_size"], 10)

    def test_a_marked_record_summarises_like_an_unmarked_one(self):
        """docs/decisions/0283: the in_effect marks of a schema-2 record do
        not change what the summary reads."""
        from tmaze.core.phase3 import phase3_config
        from tmaze.core.phase3.settings_source import not_in_effect
        from tmaze.core.session import settings_used
        used = phase3_config.default_config()
        rows = phase3_config.settings_rows(
            used, pulse_source="config", cue_source="config", tab_values=False)
        marked = settings_used.mark_not_in_effect(rows, not_in_effect(used))
        self.assertTrue(any("in_effect" in r for r in marked))
        got = []
        for name, settings in (("plain", rows), ("marked", marked)):
            config = self._bundle(name)
            with open(os.path.join(config, settings_used.FILE_NAME), "w",
                      encoding="utf-8") as fh:
                json.dump(settings_used.build_record(
                    session_id=name, session_mode="phase3", stage="Phase 3",
                    settings_from="files", settings=settings), fh)
            got.append(task_summary.task_params_from_bundle(
                os.path.dirname(config)))
        self.assertEqual(got[0], got[1])
        self.assertTrue(got[1])

    def test_a_broken_settings_record_omits_the_section(self):
        from tmaze.core.session import settings_used
        config = self._bundle("broken")
        with open(os.path.join(config, settings_used.FILE_NAME), "w",
                  encoding="utf-8") as fh:
            fh.write("{broken")
        self.assertEqual(task_summary.task_params_from_bundle(
            os.path.dirname(config)), {})


if __name__ == "__main__":
    unittest.main()
