"""
test_cued_presets.py - headless tests for the per-rat cued presets core.

Covers ``tmaze.core.phase3.cued_presets`` (docs/decisions/0274): a rat with a
blank preset cell gets phase3.json unchanged whatever state the presets file is
in; each refusal fires with a message naming the file and the cell; the overlay
leaves its input alone; and the shipped templates arm against the shipped
phase3.json. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest tests.test_cued_presets
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest

from tmaze.core.cue_calibration import load_gains
from tmaze.core.cue_command import STIM_AM_NOISE, STIM_TONE
from tmaze.core.phase3.cued_presets import (
    PRESET_KEYS, PresetFile, apply_preset, default_presets_path,
    describe_settings, disallowed_keys, load_presets, preset_arm_problem)
from tmaze.core.phase3.phase3_config import (
    default_config, load_phase3_config, to_cue_stimulus, to_session_cap_config,
    to_trial_config, validate_phase3_config)
from tmaze.paths import host_dir

_HOST_PHASE3 = os.path.join(str(host_dir()), "phase3.json")
_HOST_CUE_CAL = os.path.join(str(host_dir()), "cue_calibration.json")
_GAINS = {4000: 10, 8000: 33}

_TONES = {"cue": {"stimulus": "tone"},
          "sequence": {"high_tone_hz": 8000, "low_tone_hz": 4000},
          "session_cap": {"enabled": True, "max_trials": 120,
                          "max_minutes": 45}}


def _file(presets, path="presets.json"):
    return PresetFile(path=path, exists=True, presets=presets)


class _Base(unittest.TestCase):
    def setUp(self):
        self.config = load_phase3_config(_HOST_PHASE3)

    def problem(self, name="p", presets=None, side=True, gains=None,
                config=None):
        return preset_arm_problem(
            animal="700", preset_name=name,
            presets=presets if presets is not None else _file({"p": _TONES}),
            config=config if config is not None else self.config,
            high_tone_is_left=side,
            tone_gains=_GAINS if gains is None else gains)


class TestBlankCellIsToday(_Base):
    """Cohort 1 safety: no preset == phase3.json exactly as before."""

    def test_blank_cell_never_refused(self):
        broken = PresetFile(path="x.json", exists=True, problem="bad JSON")
        missing = PresetFile(path="x.json")
        for name in ("", "   ", None):
            for presets in (broken, missing, _file({})):
                self.assertEqual(
                    self.problem(name=name, presets=presets, side=None), "",
                    msg=repr((name, presets)))

    def test_empty_preset_changes_nothing(self):
        before = copy.deepcopy(self.config)
        merged, keys = apply_preset(self.config, {"_note": "nothing"})
        self.assertEqual(keys, [])
        self.assertEqual(merged, before)
        self.assertEqual(to_cue_stimulus(merged), to_cue_stimulus(before))
        self.assertEqual(to_trial_config(merged), to_trial_config(before))
        self.assertEqual(to_session_cap_config(merged),
                         to_session_cap_config(before))


class TestApplyPreset(_Base):
    def test_overlay_sets_only_preset_keys_and_leaves_input(self):
        before = copy.deepcopy(self.config)
        merged, keys = apply_preset(self.config, _TONES)
        self.assertEqual(self.config, before)                  # input untouched
        self.assertEqual(keys, sorted([
            "cue.stimulus", "sequence.high_tone_hz", "sequence.low_tone_hz",
            "session_cap.enabled", "session_cap.max_trials",
            "session_cap.max_minutes"]))
        self.assertEqual(merged["cue"]["stimulus"], STIM_TONE)
        self.assertEqual(merged["session_cap"]["max_minutes"], 45)
        # Everything else is phase3.json's.
        self.assertEqual(merged["reward"], before["reward"])
        self.assertEqual(merged["cue"]["am_fast_hz"], before["cue"]["am_fast_hz"])
        self.assertEqual(merged["sequence"]["probe_blocks"],
                         before["sequence"]["probe_blocks"])
        self.assertEqual(merged["session_cap"]["water_at_chance_fraction"],
                         before["session_cap"]["water_at_chance_fraction"])

    def test_probe_overlay_keeps_enabled_from_phase3(self):
        merged, keys = apply_preset(self.config, {"sequence": {"probe_blocks": {
            "block_len": 5, "windows": [[10, 20]]}}})
        pb = merged["sequence"]["probe_blocks"]
        self.assertEqual(pb["block_len"], 5)
        self.assertEqual(pb["windows"], [[10, 20]])
        self.assertEqual(pb["enabled"],
                         self.config["sequence"]["probe_blocks"]["enabled"])
        self.assertEqual(keys, ["sequence.probe_blocks.block_len",
                                "sequence.probe_blocks.windows"])

    def test_a_preset_may_set_probe_on_off(self):
        # docs/decisions/0278: probe on/off joined the keys a preset may hold.
        preset = {"sequence": {"probe_blocks": {"enabled": True}}}
        self.assertEqual(disallowed_keys(preset), [])
        self.assertEqual(self.problem(presets=_file({"p": preset})), "")
        merged, keys = apply_preset(self.config, preset)
        self.assertIs(merged["sequence"]["probe_blocks"]["enabled"], True)
        self.assertEqual(keys, ["sequence.probe_blocks.enabled"])


class TestDescribeSettings(unittest.TestCase):
    """The preset line on the Phase 3 tab (docs/decisions/0275)."""

    def _config(self, **cap):
        cfg = default_config()
        cfg["sequence"].update(high_tone_hz=8000, low_tone_hz=4000)
        cfg["sequence"]["probe_blocks"] = {
            "enabled": True, "block_len": 10, "windows": [[40, 100]]}
        cfg["session_cap"].update(cap)
        return cfg

    def test_tones(self):
        cfg = self._config(enabled=True, max_trials=120, max_minutes=45)
        cfg["cue"]["stimulus"] = STIM_TONE
        self.assertEqual(
            describe_settings(cfg, stimulus=to_cue_stimulus(cfg),
                              high_tone_is_left=True),
            "tones 8000/4000 Hz, HIGH = LEFT \u00b7 probe 10 trials, start "
            "in 40-100 \u00b7 limit 120 trials / 45 min")

    def test_noise_probe_off_no_limit(self):
        cfg = self._config(enabled=False)
        cfg["cue"].update(stimulus=STIM_AM_NOISE, am_fast_hz=32.0,
                          am_slow_hz=2.5)
        cfg["sequence"]["probe_blocks"]["enabled"] = False
        self.assertEqual(
            describe_settings(cfg, stimulus=to_cue_stimulus(cfg),
                              high_tone_is_left=False),
            "AM noise 32/2.5 Hz, FAST = RIGHT \u00b7 probe off \u00b7 "
            "no session limit")


class TestRefusals(_Base):
    def test_good_preset_with_any_name_arms(self):
        self.assertEqual(self.problem(name="700",
                                      presets=_file({"700": _TONES})), "")

    def test_unknown_name(self):
        msg = self.problem(name="nope")
        self.assertIn("'nope'", msg)
        self.assertIn("presets.json", msg)
        self.assertIn("task_preset", msg)
        self.assertIn("presets there: p", msg)

    def test_missing_or_broken_file(self):
        self.assertIn("does not exist",
                      self.problem(presets=PresetFile(path="presets.json")))
        msg = self.problem(presets=PresetFile(
            path="presets.json", exists=True, problem="it could not be read"))
        self.assertIn("cannot be used", msg)
        self.assertIn("task_preset", msg)

    def test_key_not_allowed(self):
        for bad in ({"reward": {"pulse_ms": 300}},
                    {"sequence": {"high_tone_is_left": False}},
                    {"sequence": {"max_trials": 300}},
                    {"cue": {"return_enabled": True}},
                    {"cue": "tone"}):
            msg = self.problem(presets=_file({"p": bad}))
            self.assertIn("may not hold", msg, msg=repr(bad))
            self.assertIn("presets.json", msg, msg=repr(bad))
            self.assertTrue(disallowed_keys(bad), msg=repr(bad))

    def test_bad_value(self):
        for bad in ({"cue": {"stimulus": "am_noise", "am_fast_hz": 2.0,
                             "am_slow_hz": 32.0}},           # fast not above slow
                    {"cue": {"am_fast_hz": 200.0}},          # above 128 Hz
                    {"cue": {"am_fast_hz": 32.0001}},        # 4 decimals
                    {"cue": {"stimulus": "chirp"}},
                    {"session_cap": {"max_minutes": 0}},
                    {"sequence": {"probe_blocks": {"windows": [[50, 40]]}}}):
            msg = self.problem(presets=_file({"p": bad}))
            self.assertIn("cannot use", msg, msg=repr(bad))

    def test_uncalibrated_tone(self):
        preset = copy.deepcopy(_TONES)
        preset["sequence"]["high_tone_hz"] = 12000
        msg = self.problem(presets=_file({"p": preset}))
        self.assertIn("12000 Hz", msg)
        self.assertIn("cue_calibration.json", msg)

    def test_uncalibrated_tone_from_phase3_counts_too(self):
        # The preset sets tones but leaves the pitches to phase3.json.
        msg = self.problem(presets=_file({"p": {"cue": {"stimulus": "tone"}}}),
                           gains={8000: 33})
        self.assertIn("4000 Hz", msg)

    def test_noise_preset_skips_the_tone_check(self):
        noise = {"cue": {"stimulus": "am_noise", "am_fast_hz": 32.0,
                         "am_slow_hz": 2.0}}
        self.assertEqual(self.problem(presets=_file({"p": noise}), gains={}), "")

    def test_wrong_types_are_refused(self):
        # Values phase3.json's loose loader would convert silently.
        for bad, key in (({"session_cap": {"enabled": "false"}},
                          "session_cap.enabled"),
                         ({"session_cap": {"max_trials": True}},
                          "session_cap.max_trials"),
                         ({"session_cap": {"max_trials": "120"}},
                          "session_cap.max_trials"),
                         ({"sequence": {"high_tone_hz": 8000.9}},
                          "sequence.high_tone_hz"),
                         ({"session_cap": {"max_minutes": False}},
                          "session_cap.max_minutes"),
                         ({"cue": {"stimulus": 1}}, "cue.stimulus"),
                         ({"sequence": {"probe_blocks": {"windows": [40, 100]}}},
                          "sequence.probe_blocks.windows"),
                         ({"sequence": {"probe_blocks": {"block_len": 10.0}}},
                          "sequence.probe_blocks.block_len"),
                         ({"sequence": {"probe_blocks": {"enabled": "true"}}},
                          "sequence.probe_blocks.enabled"),
                         ({"sequence": {"probe_blocks": {"enabled": 1}}},
                          "sequence.probe_blocks.enabled")):
            msg = self.problem(presets=_file({"p": bad}))
            self.assertIn("wrong type", msg, msg=repr(bad))
            self.assertIn(key, msg, msg=repr(bad))
            self.assertIn("presets.json", msg, msg=repr(bad))

    def test_every_allowed_key_has_a_type(self):
        from tmaze.core.phase3.cued_presets import _KEY_TYPES
        self.assertEqual(set(_KEY_TYPES), set(PRESET_KEYS))

    def test_invalid_phase3_is_named_not_the_preset(self):
        config = copy.deepcopy(self.config)
        config["session_cap"]["max_minutes"] = 0
        msg = self.problem(presets=_file({"p": {"cue": {"stimulus": "tone"}}}),
                           config=config)
        self.assertIn("phase3.json itself is invalid", msg)

    def test_trial_limit_beyond_schedule(self):
        preset = copy.deepcopy(_TONES)
        preset["session_cap"]["max_trials"] = 1200
        msg = self.problem(presets=_file({"p": preset}))
        self.assertIn("1200", msg)
        self.assertIn("sequence.max_trials", msg)
        self.assertIn("presets.json", msg)
        preset["session_cap"]["enabled"] = False             # limit off: no check
        self.assertEqual(self.problem(presets=_file({"p": preset})), "")
        preset["session_cap"]["enabled"] = True
        preset["session_cap"]["max_trials"] = \
            self.config["sequence"]["max_trials"]           # equal is fine
        self.assertEqual(self.problem(presets=_file({"p": preset})), "")

    def test_blank_side(self):
        msg = self.problem(side=None)
        self.assertIn("high_tone_is_left", msg)
        self.assertIn("animals.json", msg)
        self.assertIn("700", msg)
        self.assertEqual(self.problem(side=False), "")


class TestLoadPresets(unittest.TestCase):
    def _write(self, d, text):
        path = os.path.join(d, "phase3_presets.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_absent_is_not_a_problem(self):
        with tempfile.TemporaryDirectory() as d:
            pf = load_presets(os.path.join(d, "none.json"))
        self.assertFalse(pf.exists)
        self.assertEqual((pf.presets, pf.problem), ({}, ""))

    def test_broken_shapes_are_problems_not_exceptions(self):
        for text in ("{", "[]", '{"presets": []}', '{"presets": {}, "x": 1}',
                     '{"presets": {"p": 3}}'):
            with tempfile.TemporaryDirectory() as d:
                pf = load_presets(self._write(d, text))
            self.assertTrue(pf.problem, msg=text)
            self.assertEqual(pf.presets, {}, msg=text)

    def test_reads_presets(self):
        with tempfile.TemporaryDirectory() as d:
            pf = load_presets(self._write(d, json.dumps(
                {"_schema": {"note": "n"}, "schema_version": 1,
                 "presets": {"p": _TONES}})))
        self.assertEqual(pf.problem, "")
        self.assertEqual(pf.presets, {"p": _TONES})


class TestShippedFile(unittest.TestCase):
    """The shipped templates arm against the shipped phase3.json."""

    def setUp(self):
        self.presets = load_presets(default_presets_path())
        self.config = load_phase3_config(_HOST_PHASE3)
        self.gains = load_gains(_HOST_CUE_CAL)

    def test_two_templates_two_rats_two_pilots_and_no_problem(self):
        self.assertEqual(self.presets.problem, "")
        self.assertEqual(sorted(self.presets.presets),
                         ["600", "601", "pilot_auditory_am", "pilot_auditory_tones",
                          "template_am_noise", "template_tones"])
        for name in ("pilot_auditory_am", "pilot_auditory_tones"):
            problem = preset_arm_problem(
                animal="700", preset_name=name, presets=self.presets, config=self.config,
                high_tone_is_left=True, tone_gains=self.gains)
            self.assertIn("session preparation", problem)

    def test_each_template_arms_and_gives_the_owner_values(self):
        expected_sound = {"template_tones": (STIM_TONE, 8000, 4000),
                          "template_am_noise": (STIM_AM_NOISE, 32.0, 2.0)}
        for name in expected_sound:
            preset = self.presets.presets[name]
            self.assertEqual(disallowed_keys(preset), [], msg=name)
            self.assertEqual(preset_arm_problem(
                animal="700", preset_name=name, presets=self.presets,
                config=self.config, high_tone_is_left=True,
                tone_gains=self.gains), "", msg=name)
            merged, _ = apply_preset(self.config, preset)
            validate_phase3_config(merged, strict_keys=True)
            stim = to_cue_stimulus(merged)
            trials = to_trial_config(merged)
            cap = to_session_cap_config(merged)
            kind, high, low = expected_sound[name]
            self.assertEqual(stim.kind, kind, msg=name)
            if kind == STIM_TONE:
                self.assertEqual((trials.high_tone_hz, trials.low_tone_hz),
                                 (high, low))
            else:
                self.assertEqual((stim.am_fast_hz, stim.am_slow_hz), (high, low))
            self.assertEqual((cap.enabled, cap.max_trials, cap.max_minutes),
                             (True, 120, 45.0), msg=name)
            pb = merged["sequence"]["probe_blocks"]
            self.assertEqual((pb["block_len"], pb["windows"]),
                             (10, [[40, 100]]), msg=name)

    def test_rats_600_and_601_get_their_past_week_settings(self):
        # Owner, 2026-12-11: their sessions of 2026-12-04..09 all ran AM noise
        # 32 / 2 Hz, probe 10 trials in 40-100, limit 120 trials / 60 min.
        for name in ("600", "601"):
            preset = self.presets.presets[name]
            self.assertEqual(preset_arm_problem(
                animal=name, preset_name=name, presets=self.presets,
                config=self.config, high_tone_is_left=True,
                tone_gains=self.gains), "", msg=name)
            merged, _ = apply_preset(self.config, preset)
            stim = to_cue_stimulus(merged)
            cap = to_session_cap_config(merged)
            pb = merged["sequence"]["probe_blocks"]
            self.assertEqual(
                (stim.kind, stim.am_fast_hz, stim.am_slow_hz,
                 pb["block_len"], pb["windows"],
                 cap.enabled, cap.max_trials, cap.max_minutes),
                (STIM_AM_NOISE, 32.0, 2.0, 10, [[40, 100]], True, 120, 60.0),
                msg=name)

    def test_every_shipped_preset_has_probe_on_and_phase3_json_off(self):
        # Owner, 2026-12-11 (docs/decisions/0278): the probe on/off a preset
        # holds is the default of the "Probe this session" tick; phase3.json's
        # is the default for a rat without a preset.
        for name, preset in self.presets.presets.items():
            self.assertIs(
                preset["sequence"]["probe_blocks"]["enabled"], True, msg=name)
        self.assertIs(
            self.config["sequence"]["probe_blocks"]["enabled"], False)

    def test_allowed_keys_are_real_phase3_keys(self):
        # Every allowed key exists in phase3.json's layout, so an overlay can
        # never introduce a key the strict check would refuse.
        for key in PRESET_KEYS:
            node = self.config
            for part in key.split("."):
                self.assertIn(part, node, msg=key)
                node = node[part]


if __name__ == "__main__":
    unittest.main()
