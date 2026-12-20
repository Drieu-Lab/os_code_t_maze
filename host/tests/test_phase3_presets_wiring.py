"""
test_phase3_presets_wiring.py - per-rat cued presets applied, shown and
recorded by the Phase 3 tab (WP-4M5b, docs/decisions/0275).

Drives the real Phase 3 and Session shells with the harness of
``test_session_phase3_wiring`` (stub camera and pipeline, synthetic frames, a
temp phase3.json), so it needs a Tk display and skips itself without one.

Keep the original Cohort 1 fixture: the schedule, sound, limit and reward
must still match. WP-DC05d intentionally changes *how* they are recorded.
The procedure now declares the liquid and volume, the measured calibration
supplies the width and the roster's old volume is a compatibility check,
not a fallback. A daily target never sizes a reward. Settings v3 records
only actual session differences and saves the initial schedule, including
the probe draw (docs/decisions/0289, 0291, 0292, 0294).

Run from host/:  python -m unittest tests.test_phase3_presets_wiring
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import unittest

import tests.test_session_phase3_wiring as wiring
from tests.assigned_choice import operator_picks_assigned, operator_uses_own_plan
from tmaze.core.session import settings_used

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures",
                      "phase3_no_preset_golden.json")
_W = wiring.SessionPhase3WiringTest


def _marked(rows) -> set:
    """The settings marked as having had no effect (docs/decisions/0283)."""
    return {r["setting"] for r in rows if r.get("in_effect", True) is False}


def _procedure(golden: dict) -> dict:
    """Supply the two now-required declarations, not a legacy pulse fallback."""
    cfg = copy.deepcopy(golden["input_phase3"])
    cfg["reward_liquid"] = "sucrose_10pct"
    cfg["reward"]["reward_ul"] = golden["input_roster"][0]["reward_ul"]
    return cfg


# Header values that are clock readings, masked before comparing.
_CLOCK = re.compile(r"\b(session_t0_iso|session_t0_wall|session_t0_mono|"
                    r"session_start_iso)=\S+")


class _Harness(unittest.TestCase):
    """The wiring suite's fixture and helpers, without re-running its tests."""

    def setUp(self):
        wiring.SessionPhase3WiringTest.setUp(self)
        operator_picks_assigned(self.phase3)

    _prepare = _W._prepare
    _feed = _W._feed
    _settle = _W._settle
    _start_session = _W._start_session
    _start_at = _W._start_at
    _bundle_phase3 = _W._bundle_phase3
    _bundle_settings_used = _W._bundle_settings_used
    _by_setting = staticmethod(_W._by_setting)
    _assert_files_changed_refusal = _W._assert_files_changed_refusal
    _roster_file = _W._roster_file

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
        """Edit the actual temporary input; the displayed config is not input."""
        with open(self.phase3._config_path, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2)
        self.phase3._reload_settings()

    def _tick_probe(self, on: bool = True) -> None:
        """The operator sets "Probe this session" (docs/decisions/0276)."""
        self.phase3._probe_tick_var.set(on)
        self.phase3._refresh_preview()

    def _no_preset_outputs(self, golden: dict, *, probe: bool = True,
                           second: int | None = None) -> dict:
        """Prepare rat 600 (no preset) on the golden input config, with the probe
        tick as given, and start a session; return what it ran and saved,
        in JSON-comparable form."""
        p3 = self.phase3
        cfg = _procedure(golden)
        # Seed is read-only in the preview. Pin the old operator-entered
        # value in the temporary procedure, which v3 copies verbatim.
        cfg["sequence"]["seed"] = 12345
        self._roster_file(golden["input_roster"])
        self._use_config(cfg)
        p3._fw_proto = 13                       # AM noise needs protocol 11+
        self._tick_probe(probe)
        preview = p3._preview.current
        self._prepare()
        session_dir = self._start_session() if second is None else self._start_at(second)
        self.assertIs(p3._prepared, preview)
        snap = p3._act_snapshot
        self.assertTrue(self.session.is_active(), self.session._status_var.get())
        sid = os.path.basename(session_dir)
        header = [_CLOCK.sub(r"\1=<t>", line.replace(sid, "<sid>"))
                  for line in p3._log.render_csv().splitlines()
                  if line.startswith("#")]
        prov = self.session._manifest.provenance
        record = self._bundle_settings_used(session_dir)
        self.assertEqual((record["schema_version"], record["settings_from"],
                          record["procedure"], record["phase"]),
                         (3, "plan", "phase3.json", ""))
        self.assertEqual(record["edits"], {} if probe else
                         {"sequence.probe_blocks.enabled": False})
        self.assertEqual(record["levels"], {"noise_gain_pct": 46})
        schedule = record["initial_schedule"]
        self.assertEqual(schedule["seed"], 12345)
        self.assertEqual(schedule["probe_enabled"], probe)
        self.assertEqual(schedule["probe_draws"], [53] if probe else [])
        self.assertEqual(schedule["probe_windows"], [[40, 100]] if probe else [])
        self.assertEqual([r["correct_arm"] for r in schedule["trials"]],
                         [r.correct_arm for r in preview.schedule.state.rows])
        self.assertEqual(self._bundle_phase3(session_dir), cfg)
        self.assertNotIn("cued_preset", prov)
        return {
            "trial_config": repr(snap.trial_config),
            "stimulus": repr(snap.stimulus),
            "session_cap": repr(snap.session_cap),
            "reward": [snap.reward_pulse_ms, snap.reward_pulse_source, snap.daily_water_ml],
            "header": header,
            "provenance": {k: prov.get(k) for k in
                           ("cue_mapping", "session_cap", "reward_policy")},
            "settings_used": record["settings"],
            "presets_copied": os.path.exists(os.path.join(
                session_dir, "config", "phase3_presets.json")),
        }


    # ------------------------------------------------ presets fixture
    def _golden(self) -> dict:
        with open(GOLDEN, encoding="utf-8") as fh:
            return json.load(fh)

    def _presets(self, presets: dict) -> None:
        path = self.host / "phase3_presets.json"
        with path.open("w", encoding="utf-8") as fh:
            json.dump({"schema_version": 1, "presets": presets}, fh, indent=2)

    def _cohort(self) -> None:
        """Cohort 1's phase3.json (AM noise 32/2 Hz, limit 120 trials / 60
        min, probe 10 trials in 40-100), a presets file with a tone preset
        and a noise preset, and rats 600 (tones), 601 (noise) and 602 (none)
        sharing one Animal ID box."""
        self.phase3._fw_proto = 13
        self._presets(PRESETS)
        self._roster_file([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone"},
            {"id": "601", "high_tone_is_left": False,
             "task_preset": "c2_noise"},
            {"id": "602", "high_tone_is_left": True, "task_preset": ""}])
        self.box = "600"
        self.phase3._animal_id = lambda: self.box
        self.session._animal_id = lambda: self.box
        self._use_config(_procedure(self._golden()))
        self._select("600")

    def _select(self, rat):
        self.box = rat
        self.phase3.selection_changed()

    def _poll(self):
        self.phase3._refresh_preview()

    def _error_text(self) -> str:
        import tkinter.messagebox as mb
        if mb.showerror.called:
            return mb.showerror.call_args.args[1]
        return (self.phase3._problem or self.phase3.start_checks().problem or
                (mb.showwarning.call_args.args[1] if mb.showwarning.called else ""))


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
    def _assert_golden(self, *, probe=True, second=None):
        """Compare the operative values, allowing only the v3 changes below."""
        golden = self._golden()
        got = self._no_preset_outputs(golden, probe=probe, second=second)
        want = copy.deepcopy(golden["outputs"])
        self.maxDiff = None
        # The copied procedure (checked above) now has explicit declarations
        # and a pinned seed. Only the active sound gets calibration evidence.
        self.assertEqual(want.pop("bundle_phase3"), golden["input_phase3"])
        width_source = "reward_calibration.csv"
        want["reward"][1] = width_source
        want["provenance"]["reward_policy"]["source"] = width_source
        want["header"] = [
            line.replace("reward_pulse_source=animals.json:reward_ul",
                         f"reward_pulse_source={width_source}")
            for line in want["header"] if not line.startswith("# cue_calibration ")
        ]
        # A tick left at its usual value is not a session edit. The inactive
        # legacy roster volume trades places with the procedure volume.
        rows = {r["setting"]: r for r in want.pop("settings_used")}
        rows["reward.pulse_ms"]["source"] = width_source
        rows["reward.reward_ul"] = dict(setting="reward.reward_ul", source="phase3.json",
                                        value=rows["animals.reward_ul"]["value"])
        rows["animals.reward_ul"]["in_effect"] = False
        rows["protocol.reward_liquid"] = dict(setting="protocol.reward_liquid",
                                              source="phase3.json", value="sucrose_10pct")
        rows["sequence.probe_blocks.enabled"].update(
            value=probe, source="phase3.json" if probe else "session")
        if not probe:
            want["trial_config"] = want["trial_config"].split("probe=")[0] + "probe=None)"
            want["header"] = [line for line in want["header"] if "probe_blocks" not in line]
            for key in ("block_len", "windows"):
                rows[f"sequence.probe_blocks.{key}"]["in_effect"] = False
        actual = got.pop("settings_used")
        self.assertEqual(len(actual), len(rows))
        self.assertEqual({r["setting"]: r for r in actual}, rows)
        self.assertEqual(got, want)

    def test_a_rat_without_a_preset_keeps_the_golden_session_values(self):
        self._assert_golden()

    def test_a_session_after_stop_runs_and_saves_the_same(self):
        """Stop discards the draft; a file-pinned seed is reproducible."""
        self._assert_golden(second=0)
        first = self.phase3._prepared
        self.session._stop_session()
        self._settle()
        self.phase3._refresh_preview()
        self.assertIsNone(self.phase3._prepared)
        self._assert_golden(second=1)
        self.assertIsNot(self.phase3._prepared, first)

    def test_legacy_roster_volume_and_pulse_alone_no_longer_authorize_start(self):
        """Strict preparation refuses the historical input as-is (ADR-0289)."""
        golden = self._golden()
        self._roster_file(golden["input_roster"])
        self.phase3._fw_proto = 13
        cfg = golden["input_phase3"]
        self._use_config(cfg)
        self._prepare()
        self.assertFalse(self.session.is_active())
        self.assertIn("liquid", self._error_text().lower())
        cfg["reward_liquid"] = "sucrose_10pct"
        self._use_config(cfg)
        self._prepare()
        self.assertFalse(self.session.is_active())
        self.assertIn("reward_ul", self._error_text())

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
        self._assert_golden(probe=False)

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


class PresetAppliedAtStartTest(_Harness):
    def test_rats_in_turn_get_their_own_preset_then_phase3_json_again(self):
        p3 = self.phase3
        self._cohort()
        self._tick_probe()                       # probe day for all three
        self._prepare()
        self._start_at(0)
        self.assertEqual(p3._prepared.proposed.procedure, "c2_tone")
        snap = p3._act_snapshot
        st, tc, cap = snap.stimulus, snap.trial_config, snap.session_cap
        self.assertFalse(st.is_am)
        self.assertEqual((tc.high_tone_hz, tc.low_tone_hz), (8000, 4000))
        self.assertEqual((tc.probe.block_len, tc.probe.windows),
                         (8, ((20, 60),)))
        self.assertEqual((cap.max_trials, cap.max_minutes), (100, 40.0))
        p3._publish_snapshot()
        self.assertFalse(p3._act_snapshot.stimulus.is_am)
        self.assertEqual(p3._act_snapshot.session_cap.max_trials, 100)
        self.assertEqual(p3._stimulus_var.get(), "tone")  # boxes show the run

        self.session._stop_session()
        self.assertIsNone(p3._prepared)
        self._select("601")
        self._prepare()
        self._start_at(1)
        self.assertEqual(p3._prepared.proposed.procedure, "c2_noise")
        st, cap = p3._act_snapshot.stimulus, p3._act_snapshot.session_cap
        self.assertTrue(st.is_am)
        self.assertEqual((st.am_fast_hz, st.am_slow_hz), (40.0, 4.0))
        self.assertFalse(p3._act_snapshot.trial_config.high_tone_is_left)
        self.assertEqual(cap.max_trials, 120)            # not in the preset

        self.session._stop_session()
        self._select("602")
        self._prepare()
        self._start_at(2)
        self.assertEqual(p3._prepared.proposed.procedure, "phase3.json")
        snap = p3._act_snapshot
        st, tc, cap = snap.stimulus, snap.trial_config, snap.session_cap
        self.assertEqual((st.kind, st.am_fast_hz, st.am_slow_hz),
                         ("am_noise", 32.0, 2.0))
        self.assertEqual(tc.probe.windows, ((40, 100),))
        self.assertEqual((cap.max_trials, cap.max_minutes), (120, 60.0))

    def test_each_refusal_keeps_the_task_inactive(self):
        p3 = self.phase3
        self._cohort()
        cases = {
            "Unknown cued procedure": {"id": "600", "high_tone_is_left": True,
                                       "task_preset": "nope"},
            "cue side": {"id": "600", "task_preset": "c2_tone"},
            "may not hold": {"id": "600", "high_tone_is_left": True,
                             "task_preset": "bad_key"},
            "volume calibration": {"id": "600", "high_tone_is_left": True,
                                   "task_preset": "odd_tone"},
            "exceeds schedule length": {"id": "600", "high_tone_is_left": True,
                                        "task_preset": "too_long"},
            "Roster reward differs": {"id": "600", "high_tone_is_left": True,
                                      "task_preset": "c2_tone", "reward_ul": 80},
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
                self._roster_file([rec])
                self._prepare()
                self.session._start_session()
                self.assertFalse(self.session.is_active())
                self.assertIsNone(p3._prepared)
                self.assertIsNone(p3._preview.current)
                self.assertIn(words, self._error_text())

    def test_noise_preset_on_old_firmware_blocks_the_gate(self):
        p3 = self.phase3
        self._cohort()
        cfg = _procedure(self._golden())
        cfg["cue"]["stimulus"] = "tone"
        self._use_config(cfg)
        p3._fw_proto = 9
        self._select("602")                              # no preset: tones
        self._prepare()
        self._start_session()
        self.assertTrue(p3._gate_open())
        self.session._stop_session()
        self._select("601")                              # noise preset
        self._prepare()
        self._start_session()
        self.assertFalse(p3._gate_open())
        self.assertFalse(self.session.is_active())
        self.assertIn("AM noise needs firmware protocol", self._error_text())

    def test_daily_water_and_the_preset_limit_do_not_size_the_reward(self):
        """The protocol's 70 uL applies even with a target and a shorter cap."""
        p3 = self.phase3
        self._cohort()
        self._roster_file([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone",
             "daily_water_ml": 8.0},
            {"id": "602", "high_tone_is_left": True, "daily_water_ml": 9.0}])
        for rat, limit, daily in (("600", 100, 8.0), ("602", 120, 9.0)):
            with self.subTest(rat):
                self._select(rat)
                self._prepare()
                self._start_at(int(rat) - 600)
                self.assertTrue(self.session.is_active())
                snap = p3._act_snapshot
                self.assertEqual((snap.session_cap.max_trials, snap.daily_water_ml),
                                 (limit, daily))
                self.assertEqual(snap.reward_pulse_ms, self._golden()["outputs"]["reward"][0])
                self.assertEqual(p3._prepared.proposed.values()["config"]["reward"]["reward_ul"], 70)
                self.session._stop_session()

    def test_reload_keeps_the_presets_limit(self):
        p3 = self.phase3
        self._cohort()
        self._prepare()
        self._start_session()
        p3._reload_settings()
        p3._publish_snapshot()
        self.assertEqual(p3._act_snapshot.session_cap.max_trials, 100)

    def test_save_is_greyed_and_refused_while_a_preset_is_running(self):
        """The preset must not leak into phase3.json through Save."""
        p3 = self.phase3
        self._cohort()
        self._prepare()
        self._start_session()
        paths = [self.host / name for name in ("phase3.json", "phase3_presets.json")]
        before = [path.read_bytes() for path in paths]
        p3._edit_shared()
        self.assertIn("disabled", p3._save_btn.state())
        p3._save_settings()
        self.assertEqual([path.read_bytes() for path in paths], before)

    def test_a_refresh_during_a_recording_keeps_the_preset_until_stop(self):
        p3 = self.phase3
        self._cohort()
        self._prepare()
        self._start_session()
        prepared = p3._prepared
        self.phase3._refresh_preview()
        self.assertIs(p3._prepared, prepared)
        self.assertEqual(prepared.proposed.procedure, "c2_tone")
        self.assertFalse(p3._act_snapshot.stimulus.is_am)
        self._prepare()
        self.assertIs(p3._prepared, prepared)
        self.phase3._refresh_preview()
        self.session._stop_session()
        self._settle()
        self.assertIsNone(p3._prepared)


class PresetDuringARecordingTest(_Harness):
    def test_a_reload_during_a_preset_recording_cannot_change_the_plan(self):
        """Disk edits are not live edits. Only the inherited value changes
        at the next preparation, never the field supplied by the preset."""
        from tmaze.core.session.session_notes import AUTO_CONFIG_EDIT
        p3 = self.phase3
        self._cohort()
        self._prepare()
        folder = self._start_at(0)
        frozen = p3._prepared
        cfg = _procedure(self._golden())
        cfg["session_cap"]["max_minutes"] = 30
        cfg["cue"]["min_confidence"] = 0.9
        self._use_config(cfg)
        self._poll()
        self.session._drain_interventions()
        for note in self.session._notelog.entries():
            if note.tag == AUTO_CONFIG_EDIT:
                self.assertNotIn("applied now", note.text)
        self.assertIs(p3._prepared, frozen)
        p3._publish_snapshot()
        self.assertEqual(p3._act_snapshot.session_cap.max_minutes, 40.0)
        self.assertEqual(p3._act_snapshot.params.min_confidence, 0.0)
        self.assertEqual(self._used(folder)["cue.min_confidence"], (0.0, "phase3.json"))
        self.session._stop_session()
        self._settle()
        self._prepare()
        self._start_at(1)
        self.assertEqual(p3._act_snapshot.session_cap.max_minutes, 40.0)
        self.assertEqual(p3._act_snapshot.params.min_confidence, 0.9)

    def test_the_paused_line_shows_the_kept_preset_not_an_edited_file(self):
        p3 = self.phase3
        self._cohort()
        self._prepare()
        self._start_session()
        self.phase3._refresh_preview()
        edited = copy.deepcopy(PRESETS)
        edited["c2_tone"]["session_cap"]["max_trials"] = 90
        self._presets(edited)
        self._poll()
        self.assertIn("c2_tone", p3._preset_var.get())
        self.assertIn("8000/4000 Hz", p3._seq_info_var.get())
        self.assertIn("100 normal trials", p3._seq_info_var.get())
        self.assertEqual(p3._stimulus_var.get(), "tone")
        self._prepare()                                    # resumes the same run
        self.assertEqual(p3.resolved_session_cap()["max_trials"], 100)

    def test_a_conflicting_change_blocks_the_next_start_not_the_current_run(self):
        """WP-DC05d: resuming cannot recalculate the recorded procedure."""
        p3 = self.phase3
        self._cohort()
        self._prepare()
        self._start_at(0)
        frozen = p3._prepared
        self.phase3._refresh_preview()
        cfg = _procedure(self._golden())
        cfg["sequence"]["max_trials"] = 80             # below the preset's 100
        cfg["sequence"]["probe_blocks"]["windows"] = [[40, 60]]
        cfg["session_cap"]["max_trials"] = 60
        self._use_config(cfg)
        self._prepare()
        self.assertTrue(self.session.is_active())
        self.assertIs(p3._prepared, frozen)
        self.assertEqual(frozen.proposed.procedure, "c2_tone")
        self.session._stop_session()
        self._settle()
        self._prepare()
        self._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIn("exceeds schedule length", self._error_text())

    def test_two_sessions_back_to_back_each_record_their_own_preset(self):
        self._cohort()
        dirs = []
        for second, rat in enumerate(("600", "601", "602")):
            self.phase3._refresh_preview()
            self._select(rat)
            self._prepare()
            dirs.append(self._start_at(second))
            self.session._stop_session()
            self._settle()
        got = []
        for session_dir in dirs:
            sid = os.path.basename(session_dir)
            with open(os.path.join(session_dir, f"session_{sid}.json"),
                      encoding="utf-8") as fh:
                prov = json.load(fh)["provenance"]
            record = self._bundle_settings_used(session_dir)
            self.assertEqual((prov.get("cued_preset") or {}).get("name"),
                             record["phase"] or None)
            stimulus, source = self._used(session_dir)["cue.stimulus"]
            got.append((record["procedure"],
                        stimulus, source,
                        os.path.exists(os.path.join(
                            session_dir, "config", "phase3_presets.json"))))
        self.assertEqual(got, [
            ("c2_tone", "tone", "preset:c2_tone", True),
            ("c2_noise", "am_noise", "preset:c2_noise", True),
            ("phase3.json", "am_noise", "phase3.json", False)])

    def test_the_trial_header_and_the_bundle_agree(self):
        p3 = self.phase3
        self._cohort()
        self._tick_probe()
        self._prepare()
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
        record = self._bundle_settings_used(session_dir)
        self.assertEqual(header["probe_start_trials"],
                         ",".join(map(str, record["initial_schedule"]["probe_draws"])))
        for tone in ("high", "low"):
            level = record["levels"][header[f"{tone}_tone_hz"]]
            self.assertEqual(int(header[f"{tone}_cmd_hz"]), level["commanded_hz"])
            self.assertEqual(int(header[f"{tone}_gain_pct"]), level["gain_pct"])


class PresetStartBlockTest(_Harness):
    def test_a_presets_file_edited_after_preview_blocks_start(self):
        self._cohort()
        self._prepare()
        self._presets({**PRESETS, "extra": {}})
        self._assert_files_changed_refusal("phase3_presets.json")
        self.phase3._refresh_preview()
        self._prepare()
        self._start_session()
        self.assertTrue(self.session.is_active(),
                        self.session._status_var.get())

    def test_for_a_rat_without_a_preset_the_file_is_not_watched(self):
        self._cohort()
        self._select("602")
        self._prepare()
        self._presets({**PRESETS, "extra": {}})
        self._start_session()
        self.assertTrue(self.session.is_active())


class PresetRecordedTest(_Harness):
    def test_the_bundle_records_the_preset(self):
        self._cohort()
        self._prepare()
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
        # V3 owns the procedure key and hashes of the inputs it used.
        record = self._bundle_settings_used(session_dir)
        self.assertEqual((record["phase"], record["procedure"]), ("c2_tone", "c2_tone"))
        self.assertEqual(record["input_sha256"]["phase3_presets.json"], digest)
        self.assertEqual(record["edits"], {})
        self.assertEqual(self.session._manifest.provenance["cued_preset"],
                         {"name": "c2_tone", "file": "phase3_presets.json",
                          "sha256": digest})

    def test_a_session_without_a_preset_records_none(self):
        self._cohort()
        self._select("602")
        self._prepare()
        session_dir = self._start_session()
        self.assertNotIn("cued_preset", self.session._manifest.provenance)
        self.assertNotIn("phase3_presets.json",
                         self._bundle_settings_used(session_dir)["input_sha256"])
        self.assertFalse(os.path.exists(
            os.path.join(session_dir, "config", "phase3_presets.json")))
        self.assertEqual(self._used(session_dir)["cue.stimulus"][1],
                         "phase3.json")


class PresetShownTest(_Harness):
    def _radio_states(self):
        return {str(rb.cget("state")) for rb in self.phase3._stimulus_radios}

    def test_preview_follows_the_animal_id_and_start_shows_the_run(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertIn("c2_tone", p3._preset_var.get())
        self.assertIn("tones 8000/4000 Hz (HIGH=L)", p3._seq_info_var.get())
        self.assertEqual(p3._stimulus_var.get(), "tone")
        self.assertEqual(self._radio_states(), {"disabled"})
        self._select("602")
        self._poll()
        self.assertIn("phase3.json", p3._preset_var.get())
        self.assertIn("AM noise 32/2 Hz (FAST=L)", p3._seq_info_var.get())
        self.assertEqual(p3._stimulus_var.get(), "am_noise")
        self.assertEqual(self._radio_states(), {"disabled"})
        self._prepare()
        self._start_at(0)
        self._poll()
        self.assertEqual(p3._prepared.proposed.procedure, "phase3.json")
        self.session._stop_session()
        self._select("601")
        self._prepare()
        self._start_at(1)
        self._poll()
        self.assertIn("c2_noise", p3._preset_var.get())
        info = p3._seq_info_var.get()
        self.assertIn("AM noise 40/4 Hz (FAST=R)", info)
        self.assertIn("probe 10, start drawn in 40-100", info)
        self.assertIn("120 normal trials / 60 min", info)

    def test_preview_shows_the_daily_target_beside_the_calibrated_reward(self):
        p3 = self.phase3
        self._cohort()
        self._roster_file([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone",
             "daily_water_ml": 8.0},
            {"id": "601", "high_tone_is_left": False, "task_preset": "c2_noise",
             "daily_water_ml": 8.0, "reward_ul": 70.0}])
        for rat, limit in (("600", 100), ("601", 120)):
            with self.subTest(rat):
                self._select(rat)
                self._poll()
                text = p3._preset_var.get()
                self.assertIn("70 µL sucrose_10pct", text)
                self.assertIn("365 ms", text)
                self.assertIn("daily 8 mL", text)
                self.assertIn(f"{limit} normal trials", p3._seq_info_var.get())

    def test_pilot_selection_uses_the_key_and_discards_edits_without_a_poll(self):
        """A round trip through another procedure ends even an unsaved edit."""
        p3 = self.phase3
        p3._fw_proto = 13
        # Pilots inherit the choice-only cue gate, unlike the wiring
        # harness's built-in defaults, which also play a return cue.
        self._use_config(_procedure(self._golden()))
        p3._procedure_var.set("pilot_auditory_tones")
        self.assertIn("Auditory two-choice - tones", p3._preset_var.get())
        self._tick_probe(False)
        p3._edit_session()
        p3._reward_ul_var.set("80")
        p3._procedure_var.set("pilot_auditory_am")
        self.assertIn("AM noise 32/2 Hz", p3._seq_info_var.get())
        p3._procedure_var.set("pilot_auditory_tones")
        self._prepare()
        record = self._bundle_settings_used(self._start_at(0))
        self.assertTrue(p3._act_snapshot.trial_config.probe.enabled)
        self.assertEqual(record["procedure"], "pilot_auditory_tones")
        self.assertEqual(record["edits"], {})
        self.assertEqual(self._by_setting(record["settings"])["reward.reward_ul"],
                         (70, "preset:pilot_auditory_tones"))

    def test_preview_names_the_refusal(self):
        p3 = self.phase3
        self._cohort()
        self._roster_file([{"id": "600", "high_tone_is_left": True, "task_preset": "nope"}])
        self._poll()
        self.assertIsNone(p3._preview.current)
        self.assertIn("Unknown cued procedure 'nope'", p3._preset_var.get())
        self.assertEqual(p3._seq_info_var.get(), "")

    def test_preview_follows_an_edited_roster(self):
        p3 = self.phase3
        self._cohort()
        self._roster_file([{"id": "600", "high_tone_is_left": True,
                            "task_preset": "c2_tone"}])
        self._poll()
        self.assertIn("c2_tone", p3._preset_var.get())
        self._roster_file([{"id": "600", "high_tone_is_left": False,
                            "task_preset": "c2_noise"}])
        self._poll()
        self.assertIn("c2_noise", p3._preset_var.get())
        self.assertIn("AM noise 40/4 Hz (FAST=R)", p3._seq_info_var.get())

    def test_preview_follows_an_edited_presets_file(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertIn("100 normal trials", p3._seq_info_var.get())
        edited = copy.deepcopy(PRESETS)
        edited["c2_tone"]["session_cap"]["max_trials"] = 90
        self._presets(edited)
        self._poll()
        self.assertIn("90 normal trials", p3._seq_info_var.get())


class ProbeTickTest(_Harness):
    """The "Probe this session" tick (WP-4M5c, docs/decisions/0276)."""

    def _poll(self) -> None:
        self.phase3._refresh_preview()

    def test_a_preset_rat_gets_a_probe_only_when_ticked(self):
        p3 = self.phase3
        self._cohort()                           # 600: c2_tone, probe 8 in 20-60
        self._poll()
        self._tick_probe(False)                  # default on (phase3.json)
        self._prepare()
        self.assertIsNone(p3._current_trial_config().probe)
        self.phase3._refresh_preview()
        self._tick_probe()
        self._prepare()
        probe = p3._current_trial_config().probe
        self.assertEqual((probe.enabled, probe.block_len, probe.windows),
                         (True, 8, ((20, 60),)))
        session_dir = self._start_session()
        used = self._used(session_dir)
        self.assertEqual(
            (used["sequence.probe_blocks.enabled"],
             used["sequence.probe_blocks.windows"]),
            ((True, "phase3.json"), ([[20, 60]], "preset:c2_tone")))
        self.assertEqual(self._bundle_settings_used(session_dir)["edits"], {})

    def test_a_preset_with_probe_on_still_follows_the_tick(self):
        """V3 records only the changed tick as a session difference."""
        p3 = self.phase3
        self._cohort()
        presets = copy.deepcopy(PRESETS)
        presets["c2_tone"]["sequence"]["probe_blocks"]["enabled"] = True
        self._presets(presets)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())   # the preset's default
        self._tick_probe(False)
        self._prepare()
        session_dir = self._start_session()
        self.assertTrue(self.session.is_active())
        self.assertIsNone(p3._current_trial_config().probe)
        used = self._used(session_dir)
        self.assertEqual(
            (used["sequence.probe_blocks.enabled"],
             used["sequence.probe_blocks.windows"]),
            ((False, "session"), ([[20, 60]], "preset:c2_tone")))
        self.assertEqual(self._bundle_settings_used(session_dir)["edits"],
                         {"sequence.probe_blocks.enabled": False})

    def test_the_preview_follows_the_tick(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        initial = p3._preview.current.schedule
        self._tick_probe(False)
        self.assertIn("probe off", p3._seq_info_var.get())
        self.assertFalse(p3._preview.current.schedule.state.probe_start_trials)
        self._tick_probe()
        self.assertIn("probe 8, start drawn in 20-60", p3._seq_info_var.get())
        self.assertEqual(p3._preview.current.schedule, initial)
        draw, = initial.state.probe_start_trials
        self.assertIn(f"trial {draw}", p3._probe_start_var.get())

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
        self._select("601")
        self.assertTrue(p3._probe_tick_var.get())
        self._select("600")                             # no intervening poll
        self.assertTrue(p3._probe_tick_var.get())

    def test_the_tick_default_comes_from_the_preset_when_it_sets_one(self):
        p3 = self.phase3
        self._cohort()
        presets = copy.deepcopy(PRESETS)
        presets["c2_noise"]["sequence"] = {"probe_blocks": {"enabled": False}}
        self._presets(presets)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # 600: phase3.json
        self._select("601")
        self._poll()
        self.assertFalse(p3._probe_tick_var.get())       # 601: its preset

    def test_stop_resets_the_tick_before_another_poll(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self._tick_probe(False)
        self._prepare()
        self._start_session()
        self.session._stop_session()
        self.assertFalse(self.session.is_active())
        self.assertTrue(p3._probe_tick_var.get())        # the rat's default
        self.assertIsNone(p3._prepared)
        self.assertEqual(p3._preview.current.proposed.values()["edits"], {})
        self._prepare()
        self.assertIsNotNone(p3._current_trial_config().probe)

    def _bundle_probe(self, session_dir) -> dict:
        return self._used_nested(session_dir)["sequence"]["probe_blocks"]

    def test_rat_a_unticked_then_rat_b_records_its_default(self):
        """End to end: rat A's probe unticked by hand, Stop, the next rat
        recorded without touching the tick; B's bundle has the probe its
        default gives (on in this phase3.json; docs/decisions/0279)."""
        p3 = self.phase3
        self._cohort()
        self._select("602")
        self._poll()
        self._tick_probe(False)
        self._prepare()
        d_a = self._start_session()
        self.session._stop_session()
        self._settle()
        self.phase3._refresh_preview()
        self._select("600")
        self._poll()
        self._prepare()
        d_b = self._start_session()
        self.assertEqual(
            (self._bundle_probe(d_a)["enabled"],
             self._bundle_probe(d_b)["enabled"]), (False, True))
        self.assertIsNotNone(p3._seq.cfg.probe)

    def test_a_start_after_stop_uses_default_probe(self):
        """Stop resets the tick; the first bundle keeps the operator's choice."""
        p3 = self.phase3
        self._cohort()
        self._select("602")
        self._poll()
        self._tick_probe(False)
        self._prepare()
        d1 = self._start_at(0)
        seq = p3._seq
        self.session._stop_session()
        self._settle()
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # 602's default
        self._prepare()
        d2 = self._start_at(1)
        self.assertIsNot(p3._seq, seq)                   # a fresh run
        self.assertNotEqual(d1, d2)
        self.assertFalse(self._bundle_probe(d1)["enabled"])
        self.assertTrue(self._bundle_probe(d2)["enabled"])

    def test_the_tick_is_locked_while_recording_and_the_run_keeps_its_value(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "normal")
        self._tick_probe()
        self._prepare()
        self._start_session()
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "disabled")
        p3._probe_tick_box.invoke()              # a disabled tick cannot change
        self.assertIsNotNone(p3._current_trial_config().probe)
        self._poll()
        self.assertTrue(p3._probe_tick_var.get())        # shows the run's

    def test_a_paused_recording_keeps_its_start_value(self):
        p3 = self.phase3
        self._cohort()
        self._poll()
        self._tick_probe()
        self._prepare()
        self._start_session()
        p3.set_paused(True)
        self._poll()
        self.assertEqual(str(p3._probe_tick_box.cget("state")), "disabled")
        frozen = p3._prepared
        p3._probe_tick_box.invoke()
        p3.set_paused(False)
        self.assertIs(p3._prepared, frozen)
        self.assertTrue(p3._prepared.schedule.state.probe_enabled)
        self.assertIsNotNone(p3._current_trial_config().probe)
        p3._publish_snapshot()
        self._settle()
        self.assertTrue(p3._seq.cfg.probe.enabled)


class TaskTabChoiceTest(_Harness):
    """Inside the Task tab the procedure comes only from its list (ADR-0332)."""

    def setUp(self):
        super().setUp()
        operator_uses_own_plan(self.phase3)
        self._cohort()

    def test_nothing_is_prepared_until_a_procedure_is_chosen(self):
        p3 = self.phase3
        p3.adopt_procedure_choice()
        self.assertFalse(p3.procedure_chosen())
        self.assertIsNone(p3._preview.current)
        self.assertIn("Choose a procedure on the Task tab", p3._problem)
        self.assertEqual(p3.procedure_choices(), [("c2_tone", "c2_tone"),
                                                  ("c2_noise", "c2_noise")])
        p3.choose_procedure("")
        self.assertTrue(p3.procedure_chosen())
        self.assertEqual(p3._preview.current.proposed.procedure, "phase3.json")
        p3.choose_procedure("c2_noise")
        self.assertEqual(p3._preview.current.proposed.procedure, "c2_noise")
        p3.choose_procedure(None)
        self.assertFalse(p3.procedure_chosen())
        self.assertEqual(p3._procedure_var.get(), "")
        self.assertIsNone(p3._preview.current)

    def test_a_new_animal_loses_the_choice(self):
        p3 = self.phase3
        p3.adopt_procedure_choice()
        p3.choose_procedure("c2_tone")
        self._select("601")
        p3._refresh_preview()
        self.assertFalse(p3.procedure_chosen())
        self.assertIsNone(p3._preview.current)

    def test_standalone_keeps_the_roster_free_blank(self):
        p3 = self.phase3
        self.assertTrue(p3.procedure_chosen())
        p3._refresh_preview()
        self.assertEqual(p3._preview.current.proposed.procedure, "phase3.json")


if __name__ == "__main__":
    unittest.main()
