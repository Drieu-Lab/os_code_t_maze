"""
test_phase3_presets_wiring.py - per-rat cued presets applied, shown and
recorded by the Phase 3 tab (WP-4M5b, docs/decisions/0275).

Drives the real Phase 3 and Session shells with the harness of
``test_session_phase3_wiring`` (stub camera and pipeline, synthetic frames, a
temp phase3.json), so it needs a Tk display and skips itself without one.

The first test pins what a rat WITHOUT a preset arms and saves - the armed
schedule, cue and limit, the trial-file header, the manifest provenance and
the bundle's settings record - against
``fixtures/phase3_no_preset_golden.json``, captured from the code before
presets were wired in. A Cohort 1 session must stay exactly as it was. Since
docs/decisions/0277 the bundle records the settings used in
``config/session_settings_used.json`` and keeps phase3.json as loaded; the
fixture keeps the old rebuilt copy as ``bundle_phase3_before_wp4m8a`` so a
test can show the values did not change.

Run from host/:  python -m unittest tests.test_phase3_presets_wiring
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
import unittest

import tests.test_session_phase3_wiring as wiring
from tmaze.core.phase3 import session_cap
from tmaze.core.records.animals import AnimalRegistry
from tmaze.core.session import settings_used
from tmaze.core.reward.reward_volume import format_volume, width_for_volume

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures",
                      "phase3_no_preset_golden.json")
_W = wiring.SessionPhase3WiringTest


def _marked(rows) -> set:
    """The settings marked as having had no effect (docs/decisions/0283)."""
    return {r["setting"] for r in rows if r.get("in_effect", True) is False}


def _unmarked(row) -> dict:
    return {k: v for k, v in row.items() if k != "in_effect"}
# Header values that are clock readings, masked before comparing.
_CLOCK = re.compile(r"\b(session_t0_iso|session_t0_wall|session_t0_mono|"
                    r"session_start_iso)=\S+")


class _Harness(unittest.TestCase):
    """The wiring suite's fixture and helpers, without re-running its tests."""
    setUp = _W.setUp
    _open_gate = _W._open_gate
    _arm = _W._arm
    _feed = _W._feed
    _settle = _W._settle
    _start_session = _W._start_session
    _start_at = _W._start_at
    _rearm = _W._rearm
    _liquid_in_the_line = _W._liquid_in_the_line
    _bundle_phase3 = _W._bundle_phase3
    _bundle_settings_used = _W._bundle_settings_used
    _by_setting = staticmethod(_W._by_setting)
    _assert_files_changed_refusal = _W._assert_files_changed_refusal
    _roster_file = _W._roster_file
    _use_tab = _W._use_tab

    def _used(self, session_dir) -> dict:
        """``{setting: (value, source)}`` the bundle records as used
        (docs/decisions/0277)."""
        return self._by_setting(
            self._bundle_settings_used(session_dir)["settings"])

    def _used_nested(self, session_dir) -> dict:
        """The settings used, in phase3.json's layout."""
        return settings_used.rows_to_nested(
            self._bundle_settings_used(session_dir)["settings"])

    def _use_config(self, cfg: dict) -> None:
        """Write ``cfg`` as the tab's phase3.json and Reload it."""
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        self.phase3._reload_settings()
        self.assertEqual(self.phase3._config_error, "")

    def _tick_probe(self, on: bool = True) -> None:
        """The operator sets "Probe this session" (docs/decisions/0276)."""
        self.phase3._probe_tick_var.set(on)

    def _no_preset_outputs(self, golden: dict, *, probe: bool = True,
                           second: int | None = None) -> dict:
        """Arm rat 600 (no preset) on the golden input config, with the probe
        tick as given, and start a session; return what it armed and saved,
        in JSON-comparable form."""
        p3 = self.phase3
        self._use_config(golden["input_phase3"])
        p3._fw_proto = 13                       # AM noise needs protocol 11+
        self._tick_probe(probe)
        p3._seed_var.set("12345")
        p3._animal_registry = AnimalRegistry(golden["input_roster"])
        self._liquid_in_the_line("10% sucrose")
        self._arm()
        self.assertTrue(p3.is_armed())
        snap = p3._act_snapshot
        session_dir = self._start_session() if second is None else self._start_at(second)
        sid = os.path.basename(session_dir)
        header = [_CLOCK.sub(r"\1=<t>", line.replace(sid, "<sid>"))
                  for line in p3._log.render_csv().splitlines()
                  if line.startswith("#")]
        prov = json.loads(json.dumps(self.session._manifest.provenance,
                                     default=str))
        return {
            "trial_config": repr(snap.trial_config),
            "stimulus": repr(snap.stimulus),
            "session_cap": repr(snap.session_cap),
            "reward": list(p3._resolve_reward_pulse()),
            "header": header,
            "provenance": {k: prov.get(k) for k in
                           ("cue_mapping", "session_cap", "reward_policy")},
            "bundle_phase3": self._bundle_phase3(session_dir),
            "settings_used": self._bundle_settings_used(session_dir)["settings"],
            "presets_copied": os.path.exists(os.path.join(
                session_dir, "config", "phase3_presets.json")),
        }


    # ------------------------------------------------ presets fixture
    def _golden(self) -> dict:
        with open(GOLDEN, encoding="utf-8") as fh:
            return json.load(fh)

    def _presets(self, presets: dict) -> str:
        """Write a temp presets file the tab reads at arm; each write gets a
        newer modification time."""
        path = os.path.join(self.recordings, "phase3_presets.json")
        old = os.stat(path).st_mtime_ns if os.path.exists(path) else 0
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "presets": presets}, fh, indent=2)
        bumped = max(old + 1_000_000_000, time.time_ns())
        os.utime(path, ns=(bumped, bumped))
        self.phase3._presets_path = path
        return path

    def _cohort(self) -> None:
        """Cohort 1's phase3.json (AM noise 32/2 Hz, limit 120 trials / 60
        min, probe 10 trials in 40-100), a presets file with a tone preset
        and a noise preset, and rats 600 (tones), 601 (noise) and 602 (none)
        sharing one Animal ID box."""
        self._use_config(self._golden()["input_phase3"])
        self.phase3._fw_proto = 13
        self._presets(dict(PRESETS))
        self.phase3._animal_registry = AnimalRegistry([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone"},
            {"id": "601", "high_tone_is_left": False,
             "task_preset": "c2_noise"},
            {"id": "602", "high_tone_is_left": True, "task_preset": ""}])
        self.box = "600"
        self.phase3._animal_id = lambda: self.box
        self.session._animal_id = lambda: self.box
        self.phase3._probe_tick_animal = None    # next poll: rat's default

    def _untick(self) -> None:
        self.phase3._enable_var.set(False)

    def _error_text(self) -> str:
        import tkinter.messagebox as mb
        return mb.showerror.call_args.args[1] if mb.showerror.called else ""


del _W        # a TestCase class at module level would be run again here

PRESETS = {
    "c2_tone": {
        "cue": {"stimulus": "tone"},
        "sequence": {"high_tone_hz": 8000, "low_tone_hz": 4000,
                     "probe_blocks": {"block_len": 8, "windows": [[20, 60]]}},
        "session_cap": {"enabled": True, "max_trials": 100,
                        "max_minutes": 40}},
    "c2_noise": {
        "cue": {"stimulus": "am_noise", "am_fast_hz": 40.0,
                "am_slow_hz": 4.0}},
}


class NoPresetUnchangedTest(_Harness):
    def test_a_rat_without_a_preset_arms_and_saves_as_before(self):
        """docs/decisions/0275: rat 600 with a blank task_preset cell, on a
        Cohort 1 phase3.json, arms and saves byte for byte what it did before
        presets were wired in, with the shipped presets file present.

        Since docs/decisions/0276 the probe runs only with the "Probe this
        session" tick, so the golden run (probe on in phase3.json) is matched
        with the tick on. Since docs/decisions/0277 the bundle's phase3.json
        is the file as loaded and the settings used are listed beside it (the
        fixture was updated on purpose; the next test shows the values are
        the old ones)."""
        golden = self._golden()
        want = golden["outputs"]
        self.maxDiff = None
        got = self._no_preset_outputs(golden, probe=True)
        self.assertEqual(got, want)
        self.assertEqual(got["bundle_phase3"], golden["input_phase3"])

    def test_a_session_after_stop_and_re_arm_arms_and_saves_the_same(self):
        """Cohort 1 safety for WP-4M9 (docs/decisions/0285): rat 600 (no
        preset) armed, started, stopped, unticked, re-armed and started again
        gets the same armed and saved settings as the golden first session.
        The one difference is the seed, redrawn at the untick (owner
        2026-12-14), so the golden seed is typed back in before comparing."""
        golden = self._golden()
        want = golden["outputs"]
        self.maxDiff = None
        self.assertEqual(self._no_preset_outputs(golden, probe=True, second=0), want)
        self.session._stop_session()
        self._settle()
        self._untick()
        self.assertNotEqual(self.phase3._seed_box(), 12345)
        self.assertEqual(self._no_preset_outputs(golden, probe=True, second=1), want)

    def test_the_settings_used_hold_the_values_of_the_old_copy(self):
        """docs/decisions/0277: every value in the new list equals the value
        the old rebuilt config/phase3.json held at that key, and every value
        of the old copy has its row, except the dropped ``<key>_field`` /
        ``<key>_source`` keys and the seed (trial-file header only)."""
        golden = self._golden()
        old = golden["bundle_phase3_before_wp4m8a"]
        rows = {r["setting"]: r for r in golden["outputs"]["settings_used"]}
        old_leaves = {}

        def walk(block, prefix):
            for key, val in block.items():
                if key.startswith("_") or key.endswith(("_field", "_source")):
                    continue
                if isinstance(val, dict):
                    walk(val, f"{prefix}{key}.")
                else:
                    old_leaves[f"{prefix}{key}"] = val
        for sec in ("reward", "cue", "sequence", "session_cap"):
            walk(old[sec], f"{sec}.")
        del old_leaves["sequence.seed"]
        # phase3.json's default reward volume, added later (null;
        # docs/decisions/0279).
        old_leaves["reward.reward_ul"] = None
        self.assertEqual(
            {k: rows[k]["value"] for k in rows if not k.startswith("animals.")},
            old_leaves)
        self.assertEqual(
            (rows["reward.pulse_ms"]["source"],
             rows["sequence.high_tone_is_left"]["source"],
             rows["animals.reward_ul"]["value"]),
            ("animals.json", "animals.json", 70.0))

    def test_without_the_tick_the_same_rat_runs_no_probe(self):
        """docs/decisions/0276 (owner, 2026-12-11): a Cohort 1 rat with the
        tick off gets no probe, says so in the bundle, and is otherwise
        armed and saved as before."""
        golden = self._golden()
        got = self._no_preset_outputs(golden, probe=False)
        self.assertIn("probe=None", got["trial_config"])
        self.assertFalse(any("probe_blocks" in line for line in got["header"]))
        used = self._by_setting(got["settings_used"])
        self.assertEqual(
            (used["sequence.probe_blocks.enabled"],
             used["sequence.probe_blocks.block_len"][0],
             used["sequence.probe_blocks.windows"][0]),
            ((False, "tab"), 10, [[40, 100]]))
        want = golden["outputs"]
        for key in ("stimulus", "session_cap", "reward", "provenance",
                    "presets_copied", "bundle_phase3"):
            self.assertEqual(got[key], want[key], key)
        self.assertEqual(
            [_unmarked(r) for r in got["settings_used"]
             if r["setting"] != "sequence.probe_blocks.enabled"],
            [_unmarked(r) for r in want["settings_used"]
             if r["setting"] != "sequence.probe_blocks.enabled"])
        # docs/decisions/0283: with the tick off the probe's length and
        # windows had no effect; no other mark changes.
        self.assertEqual(
            _marked(got["settings_used"]),
            _marked(want["settings_used"])
            | {"sequence.probe_blocks.block_len",
               "sequence.probe_blocks.windows"})

    def test_the_in_effect_marks_are_the_only_addition(self):
        """docs/decisions/0283 (fixture updated on purpose): the golden
        record marks exactly the 17 settings that had no effect (both bias
        blocks off, AM noise so no tone pitch, the reward sized from the
        roster's reward_ul), with in_effect False and nothing else added;
        values and sources are the ones the previous test checks against the
        pre-WP-4M8a copy."""
        rows = self._golden()["outputs"]["settings_used"]
        debias = {f"sequence.debias_blocks.{k}" for k in (
            "window", "min_errors", "trigger_bias", "exit_consecutive",
            "max_block_len", "signal", "alt_veto_rate")}
        alternation = {f"sequence.alternation_blocks.{k}" for k in (
            "window", "min_samples", "trigger_rate", "exit_repeats_per_side",
            "max_block_len", "signal")}
        self.assertEqual(
            _marked(rows),
            debias | alternation
            | {"sequence.high_tone_hz", "sequence.low_tone_hz",
               "session_cap.water_at_chance_fraction", "reward.reward_ul"})
        for row in rows:
            extra = set(row) - {"setting", "value", "source"}
            self.assertEqual(
                {k: row[k] for k in extra},
                {"in_effect": False} if row["setting"] in _marked(rows)
                else {}, row["setting"])


class PresetAppliedAtArmTest(_Harness):
    def test_rats_in_turn_get_their_own_preset_then_phase3_json_again(self):
        p3 = self.phase3
        self._cohort()
        self._tick_probe()                       # probe day for all three
        self._arm()
        self.assertEqual(p3._armed_preset.name, "c2_tone")
        st, tc, cap = (p3._current_stimulus(), p3._current_trial_config(),
                       p3._current_session_cap())
        self.assertFalse(st.is_am)
        self.assertEqual((tc.high_tone_hz, tc.low_tone_hz), (8000, 4000))
        self.assertEqual((tc.probe.block_len, tc.probe.windows),
                         (8, ((20, 60),)))
        self.assertEqual((cap.max_trials, cap.max_minutes), (100, 40.0))
        p3._publish_snapshot()
        self.assertFalse(p3._act_snapshot.stimulus.is_am)
        self.assertEqual(p3._act_snapshot.session_cap.max_trials, 100)
        p3._show_in_boxes(p3._shown_values())
        self.assertEqual(p3._stimulus_var.get(), "tone")  # boxes show the run

        self._untick()
        self.assertIsNone(p3._armed_preset)
        self.box = "601"
        self._rearm()
        st, cap = p3._current_stimulus(), p3._current_session_cap()
        self.assertTrue(st.is_am)
        self.assertEqual((st.am_fast_hz, st.am_slow_hz), (40.0, 4.0))
        self.assertEqual(cap.max_trials, 120)            # not in the preset

        self._untick()
        self.box = "602"
        self._rearm()
        self.assertIsNone(p3._armed_preset)
        st, tc, cap = (p3._current_stimulus(), p3._current_trial_config(),
                       p3._current_session_cap())
        self.assertEqual((st.kind, st.am_fast_hz, st.am_slow_hz),
                         ("am_noise", 32.0, 2.0))
        self.assertEqual(tc.probe.windows, ((40, 100),))
        self.assertEqual((cap.max_trials, cap.max_minutes), (120, 60.0))

    def test_each_refusal_undoes_the_tick(self):
        p3 = self.phase3
        self._cohort()
        cases = {
            "not in": {"id": "600", "high_tone_is_left": True,
                       "task_preset": "nope"},
            "blank high_tone_is_left": {"id": "600", "task_preset": "c2_tone"},
            "may not hold": {"id": "600", "high_tone_is_left": True,
                             "task_preset": "bad_key"},
            "no volume entry": {"id": "600", "high_tone_is_left": True,
                                "task_preset": "odd_tone"},
            "beyond the schedule": {"id": "600", "high_tone_is_left": True,
                                    "task_preset": "too_long"},
        }
        self._presets({**PRESETS,
                       "bad_key": {"reward": {"pulse_ms": 10}},
                       "odd_tone": {"cue": {"stimulus": "tone"},
                                    "sequence": {"high_tone_hz": 12345}},
                       "too_long": {"session_cap": {"max_trials": 100000}}})
        for words, rec in cases.items():
            with self.subTest(words):
                import tkinter.messagebox as mb
                mb.showerror.reset_mock()
                p3._animal_registry = AnimalRegistry([rec])
                self._rearm()
                self.assertFalse(p3._enable_var.get())
                self.assertIsNone(p3._armed_preset)
                self.assertIn(words, self._error_text())
                self.assertIn("Phase 3 was not armed.", self._error_text())

    def test_noise_preset_on_old_firmware_blocks_the_gate(self):
        p3 = self.phase3
        self._cohort()
        cfg = self._golden()["input_phase3"]
        cfg["cue"]["stimulus"] = "tone"
        self._use_config(cfg)
        p3._fw_proto = 9
        self.box = "602"                                 # no preset: tones
        self._open_gate()
        self.assertNotIn("AM noise", p3._gate_reason())
        self._untick()
        self.box = "601"                                 # noise preset
        self._rearm()
        self.assertIn("AM noise needs firmware protocol", p3._gate_reason())

    def test_reward_from_daily_water_uses_the_preset_limit(self):
        p3 = self.phase3
        self._cohort()
        p3._animal_registry = AnimalRegistry([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone",
             "daily_water_ml": 8.0}])
        self._liquid_in_the_line("10% sucrose")
        self._arm()
        self.assertTrue(p3.is_armed())
        ul_100, _ = session_cap.resolve_reward_ul(
            8.0, None, session_cap.SessionCapConfig(True, 100, 40.0))
        ul_120, _ = session_cap.resolve_reward_ul(
            8.0, None, session_cap.SessionCapConfig(True, 120, 60.0))
        self.assertNotEqual(ul_100, ul_120)
        width = width_for_volume(ul_100, port=p3.reward_port(),
                                 liquid="10% sucrose")
        self.assertEqual(p3._armed_reward.pulse_ms, width.pulse_ms)

    def test_reload_keeps_the_presets_limit(self):
        p3 = self.phase3
        self._cohort()
        self._arm()
        p3._reload_settings()
        self.assertEqual(p3._current_session_cap().max_trials, 100)

    def test_save_is_greyed_and_refused_while_a_preset_is_armed(self):
        """docs/decisions/0279: nothing can be saved while armed, so the
        armed preset's values never reach phase3.json from a running run."""
        p3 = self.phase3
        self._cohort()
        self._arm()                                      # tone preset armed
        with open(p3._config_path, "rb") as fh:
            before = fh.read()
        p3._sync_settings_locks()
        self.assertIn("disabled", p3._save_btn.state())
        p3._save_settings()
        with open(p3._config_path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_an_untick_during_a_recording_keeps_the_preset_until_stop(self):
        p3 = self.phase3
        self._cohort()
        self._arm()
        self._start_session()
        self._untick()
        self.assertEqual(p3._armed_preset.name, "c2_tone")
        self.assertFalse(p3._current_stimulus().is_am)
        self._rearm()
        self.assertEqual(p3._armed_preset.name, "c2_tone")
        self._untick()
        self.session._stop_session()
        self._settle()
        self.assertIsNone(p3._armed_preset)


class PresetDuringARecordingTest(_Harness):
    def test_a_reload_during_a_preset_recording_is_noted_as_not_used(self):
        """The edit note must not say "applied now" for a value the preset
        decides; the bundle and its notes then agree. A value the preset
        leaves waits for the next Arm (docs/decisions/0279)."""
        import unittest.mock as mock
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        p3 = self.phase3
        self._cohort()
        self._arm()
        self._start_session()
        p3._watch_config_edits()                         # baseline
        cfg = self._golden()["input_phase3"]
        cfg["session_cap"]["max_minutes"] = 30
        cfg["cue"]["min_confidence"] = 0.9
        self._use_config(cfg)
        with mock.patch("tmaze.ui.phase3_controller.CONFIG_EDIT_SETTLE_S", 0.0):
            p3._watch_config_edits()
            p3._watch_config_edits()
        self.session._drain_interventions()
        texts = {n.text.split(":")[0]: n.text for n in
                 self.session._notelog.entries() if n.tag == AUTO_CONFIG_EDIT}
        self.assertIn("not used: preset 'c2_tone' sets it to 40",
                      texts["Phase 3 session_cap.max_minutes"])
        self.assertIn("applies only at the next Arm outside a recording",
                      texts["Phase 3 cue.min_confidence"])
        self.assertEqual(p3._current_session_cap().max_minutes, 40.0)

    def test_the_paused_line_shows_the_kept_preset_not_an_edited_file(self):
        p3 = self.phase3
        self._cohort()
        self._arm()
        self._start_session()
        self._untick()
        edited = json.loads(json.dumps(PRESETS))
        edited["c2_tone"]["session_cap"]["max_trials"] = 90
        self._presets(edited)
        p3._refresh_preset_line()
        p3._sync_stimulus_lock()
        self.assertTrue(p3._preset_var.get().startswith(
            "Preset 'c2_tone' (kept for this recording; re-tick Arm to "
            "resume): tones 8000/4000 Hz"))
        self.assertIn("limit 100 trials", p3._preset_var.get())
        self.assertEqual(p3._stimulus_badge_var.get(),
                         "set by preset 'c2_tone': Tone")
        self._rearm()                                    # resumes the same run
        self.assertEqual(p3._current_session_cap().max_trials, 100)

    def test_a_resume_rechecks_the_preset_and_can_be_refused(self):
        """Owner (2026-12-11): a re-tick inside a recording checks the preset
        again. A refusal leaves the task off with the reason shown; the
        recording and its preset stay."""
        p3 = self.phase3
        self._cohort()
        self._arm()
        self._start_session()
        self._untick()
        cfg = self._golden()["input_phase3"]
        cfg["sequence"]["max_trials"] = 80             # below the preset's 100
        cfg["session_cap"]["max_trials"] = 60
        self._use_config(cfg)
        self._rearm()
        self.assertFalse(p3._enable_var.get())
        self.assertIn("beyond the schedule length of 80", self._error_text())
        self.assertTrue(self.session.is_active())
        self.assertEqual(p3._armed_preset.name, "c2_tone")
        p3._refresh_preset_line()
        self.assertIn("kept for this recording", p3._preset_var.get())

    def test_two_sessions_back_to_back_each_record_their_own_preset(self):
        self._cohort()
        dirs = []
        for rat in ("600", "601", "602"):
            self.box = rat
            self._untick()
            self._arm()
            dirs.append(self._start_session())
            self.session._stop_session()
            self._settle()
        got = []
        for session_dir in dirs:
            sid = os.path.basename(session_dir)
            with open(os.path.join(session_dir, f"session_{sid}.json"),
                      encoding="utf-8") as fh:
                prov = json.load(fh)["provenance"]
            stimulus, source = self._used(session_dir)["cue.stimulus"]
            got.append(((prov.get("cued_preset") or {}).get("name"),
                        stimulus, source,
                        os.path.exists(os.path.join(
                            session_dir, "config", "phase3_presets.json"))))
        self.assertEqual(got, [
            ("c2_tone", "tone", "preset:c2_tone", True),
            ("c2_noise", "am_noise", "preset:c2_noise", True),
            (None, "am_noise", "phase3.json", False)])

    def test_the_trial_header_and_the_bundle_agree(self):
        p3 = self.phase3
        self._cohort()
        self._tick_probe()
        self._arm()
        session_dir = self._start_session()
        header = dict(re.findall(r"(\w+)=(\S+)", "\n".join(
            line for line in p3._log.render_csv().splitlines()
            if line.startswith("#"))))
        cfg = self._used_nested(session_dir)
        seq, cap = cfg["sequence"], cfg["session_cap"]
        probe = seq["probe_blocks"]
        self.assertEqual(header["cue_stimulus"], cfg["cue"]["stimulus"])
        self.assertEqual((header["high_tone_hz"], header["low_tone_hz"]),
                         (str(seq["high_tone_hz"]), str(seq["low_tone_hz"])))
        self.assertEqual((header["session_cap_trials"],
                          header["session_cap_minutes"]),
                         (str(cap["max_trials"]), f"{cap['max_minutes']:g}"))
        self.assertEqual(header["probe_block_len"], str(probe["block_len"]))
        self.assertEqual(header["probe_windows"],
                         ",".join(f"{a}-{b}" for a, b in probe["windows"]))


class PresetStartBlockTest(_Harness):
    def test_a_presets_file_edited_after_arm_blocks_start(self):
        self._cohort()
        self._arm()
        self._presets({**PRESETS, "extra": {}})
        self._assert_files_changed_refusal("phase3_presets.json")
        self._untick()
        self._arm()                                      # re-arm on the new file
        self._start_session()
        self.assertTrue(self.session.is_active(),
                        self.session._status_var.get())

    def test_for_a_rat_without_a_preset_the_file_is_not_watched(self):
        self._cohort()
        self.box = "602"
        self._arm()
        self._presets({**PRESETS, "extra": {}})
        self._start_session()
        self.assertTrue(self.session.is_active())


class PresetRecordedTest(_Harness):
    def test_the_bundle_records_the_preset(self):
        self._cohort()
        self._arm()
        session_dir = self._start_session()
        used = self._used(session_dir)
        self.assertEqual(used["cue.stimulus"], ("tone", "preset:c2_tone"))
        self.assertEqual(used["session_cap.max_trials"],
                         (100, "preset:c2_tone"))
        self.assertEqual(used["sequence.probe_blocks.windows"],
                         ([[20, 60]], "preset:c2_tone"))
        self.assertEqual(used["cue.am_fast_hz"][1], "phase3.json")  # not in c2_tone
        # The file as loaded still holds what the preset replaced.
        cfg = self._bundle_phase3(session_dir)
        self.assertEqual((cfg["session_cap"]["max_trials"],
                          cfg["sequence"]["probe_blocks"]["windows"]),
                         (120, [[40, 100]]))
        copied = os.path.join(session_dir, "config", "phase3_presets.json")
        with open(copied, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(self.session._manifest.provenance["cued_preset"],
                         {"name": "c2_tone", "file": "phase3_presets.json",
                          "sha256": digest})

    def test_a_session_without_a_preset_records_none(self):
        self._cohort()
        self.box = "602"
        self._arm()
        session_dir = self._start_session()
        self.assertNotIn("cued_preset", self.session._manifest.provenance)
        self.assertFalse(os.path.exists(
            os.path.join(session_dir, "config", "phase3_presets.json")))
        self.assertEqual(self._used(session_dir)["cue.stimulus"][1],
                         "phase3.json")


class PresetShownTest(_Harness):
    def _poll(self) -> None:
        self.phase3._sync_probe_tick()
        self.phase3._refresh_preset_line()
        self.phase3._sync_stimulus_lock()

    def _radio_states(self):
        return {str(rb.cget("state")) for rb in self.phase3._stimulus_radios}

    def test_preview_follows_the_animal_id_and_arm_shows_the_run(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertTrue(p3._preset_var.get().startswith(
            "Next arm: preset 'c2_tone': tones 8000/4000 Hz, HIGH = LEFT"))
        self.assertEqual(p3._stimulus_badge_var.get(),
                         "will be set by preset 'c2_tone': Tone")
        self.assertEqual(self._radio_states(), {"disabled"})
        self.box = "602"
        self._poll()
        self.assertEqual(p3._preset_var.get(),
                         "Next arm: no preset (phase3.json)")
        self.assertEqual(p3._stimulus_badge_var.get(), "")
        # Under Files the boxes only show values (docs/decisions/0279).
        self.assertEqual(self._radio_states(), {"disabled"})
        self._arm()
        self._poll()
        self.assertEqual(p3._preset_var.get(), "Preset: none (phase3.json)")
        self._untick()
        self.box = "601"
        self._rearm()
        self._poll()
        self.assertEqual(
            p3._preset_var.get(),
            "Preset 'c2_noise' (applied at arm): AM noise 40/4 Hz, "
            "FAST = RIGHT \u00b7 probe 10 trials, start in 40-100 \u00b7 "
            "limit 120 trials / 60 min")   # tick default on (ADR-0279)
        self.assertEqual(p3._stimulus_badge_var.get(),
                         "set by preset 'c2_noise': AM noise")
        self.assertIn("AM noise 40/4 Hz", p3._seq_info_var.get())

    def test_preview_shows_a_daily_water_reward_under_the_preset_limit(self):
        p3 = self.phase3
        self._cohort()
        p3._animal_registry = AnimalRegistry([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone",
             "daily_water_ml": 8.0},
            {"id": "601", "high_tone_is_left": False, "task_preset": "c2_noise",
             "daily_water_ml": 8.0, "reward_ul": 70.0}])
        ul, _ = session_cap.resolve_reward_ul(
            8.0, None, session_cap.SessionCapConfig(True, 100, 40.0))
        self._poll()
        self.assertTrue(p3._preset_var.get().endswith(
            f"limit 100 trials / 40 min \u00b7 reward {format_volume(ul)} "
            "(daily water 8 mL under this limit)"))
        self.box = "601"                       # an explicit reward_ul: no figure
        self._poll()
        self.assertNotIn("reward", p3._preset_var.get())

    def test_preview_names_the_refusal(self):
        p3 = self.phase3
        self._cohort()
        p3._animal_registry = AnimalRegistry(
            [{"id": "600", "high_tone_is_left": True, "task_preset": "nope"}])
        self._poll()
        self.assertTrue(p3._preset_var.get().startswith(
            "\u26a0 Next arm will be refused: Rat 600's task_preset cell"))

    def test_preview_follows_an_edited_roster(self):
        p3 = self.phase3
        self._cohort()
        self._roster_file([{"id": "600", "high_tone_is_left": True,
                            "task_preset": "c2_tone"}])
        self._poll()
        self.assertIn("preset 'c2_tone'", p3._preset_var.get())
        self._roster_file([{"id": "600", "high_tone_is_left": False,
                            "task_preset": "c2_noise"}])
        self._poll()
        self.assertTrue(p3._preset_var.get().startswith(
            "Next arm: preset 'c2_noise': AM noise 40/4 Hz, FAST = RIGHT"))

    def test_preview_follows_an_edited_presets_file(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertIn("limit 100 trials", p3._preset_var.get())
        edited = json.loads(json.dumps(PRESETS))
        edited["c2_tone"]["session_cap"]["max_trials"] = 90
        self._presets(edited)
        self._poll()
        self.assertIn("limit 90 trials", p3._preset_var.get())


class ProbeTickTest(_Harness):
    """The "Probe this session" tick (WP-4M5c, docs/decisions/0276)."""

    def _poll(self) -> None:
        self.phase3._sync_probe_tick()

    def test_a_preset_rat_gets_a_probe_only_when_ticked(self):
        p3 = self.phase3
        self._cohort()                           # 600: c2_tone, probe 8 in 20-60
        self._poll()
        self._tick_probe(False)                  # default on (phase3.json)
        self._arm()
        self.assertIsNone(p3._current_trial_config().probe)
        self._untick()
        self._tick_probe()
        self._arm()
        probe = p3._current_trial_config().probe
        self.assertEqual((probe.enabled, probe.block_len, probe.windows),
                         (True, 8, ((20, 60),)))
        session_dir = self._start_session()
        used = self._used(session_dir)
        self.assertEqual(
            (used["sequence.probe_blocks.enabled"],
             used["sequence.probe_blocks.windows"]),
            ((True, "tab"), ([[20, 60]], "preset:c2_tone")))

    def test_a_preset_with_probe_on_still_follows_the_tick(self):
        """docs/decisions/0278: probe on/off may sit in a preset, but the
        tick decides; the bundle records the tick, with source ``tab``."""
        p3 = self.phase3
        self._cohort()
        presets = copy.deepcopy(PRESETS)
        presets["c2_tone"]["sequence"]["probe_blocks"]["enabled"] = True
        self._presets(presets)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())   # the preset's default
        self._tick_probe(False)
        self._arm()
        self.assertTrue(p3.is_armed())
        self.assertIsNone(p3._current_trial_config().probe)
        session_dir = self._start_session()
        used = self._used(session_dir)
        self.assertEqual(
            (used["sequence.probe_blocks.enabled"],
             used["sequence.probe_blocks.windows"]),
            ((False, "tab"), ([[20, 60]], "preset:c2_tone")))

    def test_the_preview_follows_the_tick(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self._tick_probe(False)
        p3._refresh_preset_line()
        self.assertIn("probe off", p3._preset_var.get())
        self._tick_probe()
        p3._refresh_preset_line()
        self.assertIn("probe 8 trials, start in 20-60", p3._preset_var.get())
        p3._refresh_probe_start()
        self.assertIn("Probe start:", p3._probe_start_var.get())

    def test_the_tick_resets_when_the_animal_id_changes(self):
        """docs/decisions/0279: back to the rat's default, which here is
        phase3.json's probe on (c2_noise does not set it)."""
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # phase3.json: on
        self._tick_probe(False)
        self._poll()
        self.assertFalse(p3._probe_tick_var.get())       # same rat: kept
        self.box = "601"
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())

    def test_the_tick_default_comes_from_the_preset_when_it_sets_one(self):
        p3 = self.phase3
        self._cohort()
        presets = copy.deepcopy(PRESETS)
        presets["c2_noise"]["sequence"] = {"probe_blocks": {"enabled": False}}
        self._presets(presets)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # 600: phase3.json
        self.box = "601"
        self._poll()
        self.assertFalse(p3._probe_tick_var.get())       # 601: its preset

    def test_the_tick_resets_after_stop_once_arm_is_unticked(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self._tick_probe(False)
        self._arm()
        self._start_session()
        self.session._stop_session()
        self._settle()
        self._poll()                    # still armed across Stop (ADR-0060)
        self.assertFalse(p3._probe_tick_var.get())
        self.assertIsNone(p3._current_trial_config().probe)
        self._untick()
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # the rat's default
        self.assertIsNone(p3._armed_probe_on)
        self._arm()
        self.assertIsNotNone(p3._current_trial_config().probe)

    def _bundle_probe(self, session_dir) -> dict:
        return self._used_nested(session_dir)["sequence"]["probe_blocks"]

    def test_rat_a_unticked_then_rat_b_records_its_default(self):
        """End to end: rat A's probe unticked by hand, Stop, the next rat
        re-armed without touching the tick; B's bundle has the probe its
        default gives (on in this phase3.json; docs/decisions/0279)."""
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        self._poll()
        self._tick_probe(False)
        self._arm()
        d_a = self._start_session()
        self.session._stop_session()
        self._settle()
        self._untick()
        self.box = "600"
        self._poll()
        self._arm()
        d_b = self._start_session()
        self.assertEqual(
            (self._bundle_probe(d_a)["enabled"],
             self._bundle_probe(d_b)["enabled"]), (False, True))
        self.assertIsNotNone(p3._seq.cfg.probe)

    def test_a_start_after_stop_waits_for_a_re_arm_that_resets_the_tick(self):
        """Owner, 2026-12-14 (WP-4M9, docs/decisions/0285): Start after Stop
        with Arm still ticked is refused; the untick puts the probe tick back
        to the rat's default (on in this phase3.json), so the operator's
        choice for the first session does not carry over."""
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        self._poll()
        self._tick_probe(False)
        self._arm()
        seq = p3._seq
        d1 = self._start_at(0)
        self.session._stop_session()
        self._settle()
        self._poll()
        self.session._start_session()
        self._settle()
        self.assertFalse(self.session.is_active())       # refused
        self.assertIn("not re-armed since", self.session._status_var.get())
        self.assertFalse(p3._probe_tick_var.get())       # still the run's
        self._untick()
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # 602's default
        self._arm()
        d2 = self._start_at(1)
        self.assertIsNot(p3._seq, seq)                   # a fresh run
        self.assertNotEqual(d1, d2)
        self.assertFalse(self._bundle_probe(d1)["enabled"])
        self.assertTrue(self._bundle_probe(d2)["enabled"])

    def test_the_tick_is_locked_while_armed_and_the_run_keeps_its_value(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "normal")
        self._tick_probe()
        self._arm()
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "disabled")
        p3._probe_tick_var.set(False)            # not possible by hand
        self.assertIsNotNone(p3._current_trial_config().probe)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # shows the run's

    def test_a_paused_recording_and_a_restart_keep_the_first_arms_value(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self._tick_probe()
        self._arm()
        self._start_session()
        self._untick()                           # pause inside the recording
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "disabled")
        p3._probe_tick_var.set(False)
        self._rearm()                            # resume
        self.assertTrue(p3._armed_probe_on)
        self.assertIsNotNone(p3._current_trial_config().probe)
        p3._publish_snapshot()
        p3.restart_session()
        self._settle()
        self.assertTrue(p3._seq.cfg.probe.enabled)


if __name__ == "__main__":
    unittest.main()
