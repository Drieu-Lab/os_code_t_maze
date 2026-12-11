"""
test_phase3_config.py - headless tests for the config-driven Phase 3 core
(phase3_config.py; FW-0024 / docs/decisions/0070).

Covers: defaults derived from the dataclasses, partial-file merge over defaults,
unknown-key (_schema) preservation, load/save round-trip, the resolvers +
range validation, and the optional-seed policy. Pure stdlib; no Tk / hardware.

Run from host/:  python -m unittest test_phase3_config
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tmaze.core.cue_command import STIM_AM_NOISE, STIM_TONE, CueStimulus
from tmaze.core.cue_gate import CueParams
from tmaze.core.phase3.phase3_config import (
    DEFAULT_MAX_TOPUPS, LIVE_APPLIED_KEYS, PRESET_KEYS, PROBE_TICK_SOURCE,
    check_unknown_keys, config_changes,
    default_config, load_phase3_config, resolve_seed, reward_max_topups,
    reward_min_interval_ms, save_phase3_config, to_cue_params, to_cue_stimulus,
    to_phase3_config, to_session_cap_config, to_trial_config,
    validate_phase3_config, with_cue_mapping_used, with_preset_used,
    with_probe_tick_used, with_reward_pulse_used)
from tmaze.core.reward.reward_dispatcher import DEFAULT_GLOBAL_MIN_INTERVAL_MS
from tmaze.core.phase3.session_cap import SessionCapConfig
from tmaze.core.phase3.phase3_task import Phase3Config
from tmaze.core.phase3.trial_sequence import TrialConfig


class TestDefaults(unittest.TestCase):
    def test_defaults_match_dataclasses(self):
        cfg = default_config()
        pc, cp, tc = Phase3Config(), CueParams(), TrialConfig()
        self.assertEqual(cfg["reward"]["port"], pc.reward_port)
        self.assertEqual(cfg["reward"]["pulse_ms"], pc.reward_pulse_ms)
        self.assertEqual(cfg["reward"]["max_topups"], DEFAULT_MAX_TOPUPS)
        self.assertEqual(cfg["reward"]["reward_incorrect"], pc.reward_incorrect)
        self.assertEqual(cfg["cue"]["min_confidence"], cp.min_confidence)
        self.assertEqual(cfg["cue"]["require_up_stem"], cp.require_up_stem)
        self.assertEqual(cfg["sequence"]["block_size"], tc.block_size)
        self.assertEqual(cfg["sequence"]["high_tone_hz"], tc.high_tone_hz)
        self.assertIsNone(cfg["sequence"]["seed"])

    def test_defaults_validate_and_resolve(self):
        cfg = default_config()
        validate_phase3_config(cfg)              # must not raise
        self.assertEqual(to_phase3_config(cfg), Phase3Config())
        self.assertEqual(to_cue_params(cfg), CueParams())
        self.assertEqual(to_trial_config(cfg), TrialConfig())
        self.assertEqual(reward_max_topups(cfg), DEFAULT_MAX_TOPUPS)

    def test_max_alt_run_round_trips(self):
        cfg = default_config()
        self.assertEqual(cfg["sequence"]["max_alt_run"], TrialConfig().max_alt_run)
        cfg["sequence"]["max_alt_run"] = 4
        self.assertEqual(to_trial_config(cfg).max_alt_run, 4)

    def test_session_cap_defaults_and_resolve(self):
        """The session_cap section (ADR-0190) mirrors SessionCapConfig and a file
        without it (pre-cap phase3.json) resolves to the defaults."""
        cfg = default_config()
        sc = SessionCapConfig()
        self.assertEqual(cfg["session_cap"],
                         {"enabled": sc.enabled, "max_trials": sc.max_trials,
                          "max_minutes": sc.max_minutes,
                          "water_at_chance_fraction": sc.water_at_chance_fraction})
        self.assertEqual(to_session_cap_config(cfg), sc)
        self.assertEqual(to_session_cap_config({}), sc)
        cfg["session_cap"].update({"enabled": False, "max_trials": 80,
                                   "max_minutes": 30, "water_at_chance_fraction": 0.6})
        got = to_session_cap_config(cfg)
        self.assertEqual(got, SessionCapConfig(enabled=False, max_trials=80,
                                               max_minutes=30.0,
                                               water_at_chance_fraction=0.6))


class TestLoadMerge(unittest.TestCase):
    def _write(self, obj) -> str:
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        self.addCleanup(lambda: os.remove(path))
        return path

    def test_missing_file_returns_defaults(self):
        cfg = load_phase3_config(os.path.join(tempfile.gettempdir(), "nope_p3.json"))
        self.assertEqual(cfg, default_config())

    def test_partial_file_merges_over_defaults(self):
        path = self._write({"reward": {"pulse_ms": 250}})
        cfg = load_phase3_config(path)
        self.assertEqual(cfg["reward"]["pulse_ms"], 250)          # overridden
        self.assertEqual(cfg["reward"]["max_topups"], DEFAULT_MAX_TOPUPS)  # default
        self.assertEqual(cfg["cue"], default_config()["cue"])     # section default

    def test_unknown_keys_preserved(self):
        path = self._write({"_schema": {"note": "hi"}, "extra": 7})
        cfg = load_phase3_config(path)
        self.assertEqual(cfg["_schema"], {"note": "hi"})
        self.assertEqual(cfg["extra"], 7)

    def test_non_object_rejected(self):
        path = self._write([1, 2, 3])
        with self.assertRaises(ValueError):
            load_phase3_config(path)

    def test_round_trip(self):
        path = self._write({})
        cfg = load_phase3_config(path)
        cfg["reward"]["pulse_ms"] = 333
        save_phase3_config(path, cfg)
        again = load_phase3_config(path)
        self.assertEqual(again["reward"]["pulse_ms"], 333)
        self.assertIn("_schema", again)          # doc block survived the write

    def test_with_reward_pulse_used(self):
        """docs/decisions/0223: the bundle copy records the pulse used, keeps the
        ignored field value beside it, still validates, and leaves the input
        alone."""
        cfg = default_config()
        cfg["reward"]["pulse_ms"] = 470
        out = with_reward_pulse_used(cfg, 365, "animals.json:reward_ul")
        self.assertEqual(out["reward"]["pulse_ms"], 365)
        self.assertEqual(out["reward"]["pulse_ms_field"], 470)
        self.assertEqual(out["reward"]["pulse_ms_source"], "animals.json:reward_ul")
        self.assertEqual(cfg["reward"]["pulse_ms"], 470)
        self.assertNotIn("pulse_ms_source", cfg["reward"])
        validate_phase3_config(out)
        self.assertEqual(to_phase3_config(out).reward_pulse_ms, 365)


class TestSeedPolicy(unittest.TestCase):
    def test_null_seed_is_none(self):
        self.assertIsNone(resolve_seed(default_config()))

    def test_int_seed_masked(self):
        cfg = default_config()
        cfg["sequence"]["seed"] = 0x1_0000_0007      # > 32 bits
        self.assertEqual(resolve_seed(cfg), 7)


class TestValidation(unittest.TestCase):
    def _bad(self, section, key, value):
        cfg = default_config()
        cfg[section][key] = value
        with self.assertRaises((ValueError, TypeError)):
            validate_phase3_config(cfg)

    def test_bad_pulse(self):
        self._bad("reward", "pulse_ms", 0)

    def test_bad_topups(self):
        self._bad("reward", "max_topups", -1)

    def test_bad_confidence(self):
        self._bad("cue", "min_confidence", 1.5)

    def test_bad_block_size(self):
        self._bad("sequence", "block_size", 0)

    def test_bad_max_alt_run(self):
        self._bad("sequence", "max_alt_run", -1)

    def test_bad_alt_exit_repeats_per_side(self):
        # Zero, and greater than max_block_len, are both out of range (ADR-0129).
        for bad in (0, 999):
            cfg = default_config()
            cfg["sequence"]["alternation_blocks"]["exit_repeats_per_side"] = bad
            with self.assertRaises((ValueError, TypeError)):
                validate_phase3_config(cfg)

    def test_bad_debias_alt_veto_rate(self):
        # A rate in [0, 1]; 0 is allowed (veto off, ADR-0149), out-of-range is not.
        for bad in (-0.1, 1.5):
            cfg = default_config()
            cfg["sequence"]["debias_blocks"]["alt_veto_rate"] = bad
            with self.assertRaises((ValueError, TypeError)):
                validate_phase3_config(cfg)
        cfg = default_config()
        cfg["sequence"]["debias_blocks"]["alt_veto_rate"] = 0
        validate_phase3_config(cfg)                    # off is valid

    def test_bad_tone(self):
        self._bad("sequence", "high_tone_hz", -1)

    def test_bad_cue_stimulus(self):
        # docs/decisions/0222: unknown kind, out-of-range / over-precise rates, and
        # fast <= slow are rejected - even for a tone session.
        self._bad("cue", "stimulus", "chirp")
        self._bad("cue", "am_fast_hz", 200)
        self._bad("cue", "am_slow_hz", 0.5)
        self._bad("cue", "am_slow_hz", 2.0005)
        self._bad("cue", "am_fast_hz", 2)

    def test_non_numeric_pulse_raises(self):
        self._bad("reward", "pulse_ms", "abc")

    def test_bad_session_cap(self):
        # Validated even when disabled (ADR-0190), so a bad value is caught on
        # Save rather than the day the cap is switched on.
        self._bad("session_cap", "max_trials", 0)
        self._bad("session_cap", "max_minutes", 0)
        self._bad("session_cap", "water_at_chance_fraction", 0)
        self._bad("session_cap", "water_at_chance_fraction", 1.5)
        cfg = default_config()
        cfg["session_cap"]["enabled"] = False
        cfg["session_cap"]["max_trials"] = -1
        with self.assertRaises(ValueError):
            validate_phase3_config(cfg)

    def test_bad_reward_min_interval(self):
        # docs/decisions/0243: a whole number of ms >= 0; 0 = no gap.
        for bad in (-1, 1.5, True, "500"):
            self._bad("reward", "min_interval_ms", bad)
        cfg = default_config()
        cfg["reward"]["min_interval_ms"] = 0
        validate_phase3_config(cfg)
        self.assertEqual(reward_min_interval_ms(cfg), 0)
        self.assertEqual(reward_min_interval_ms({}),
                         DEFAULT_GLOBAL_MIN_INTERVAL_MS)


class TestStrictKeys(unittest.TestCase):
    """docs/decisions/0243: a key the code does not know (a typo) is rejected
    in the live file, at any depth, but the tolerant loader keeps it."""

    def _strict_raises(self, cfg, needle):
        with self.assertRaises(ValueError) as ctx:
            validate_phase3_config(cfg, strict_keys=True)
        self.assertIn(needle, str(ctx.exception))

    def test_defaults_and_doc_keys_pass(self):
        cfg = default_config()
        cfg["_note"] = "hand note"
        validate_phase3_config(cfg, strict_keys=True)

    def test_typo_at_each_level_is_rejected(self):
        cfg = default_config()
        cfg["rewrad"] = {}
        self._strict_raises(cfg, "rewrad")
        cfg = default_config()
        cfg["reward"]["pulse_msx"] = 300
        self._strict_raises(cfg, "reward.pulse_msx")
        for block in ("debias_blocks", "alternation_blocks", "probe_blocks"):
            cfg = default_config()
            cfg["sequence"].setdefault(block, {})["typo_key"] = 1
            self._strict_raises(cfg, f"sequence.{block}.typo_key")

    def test_non_strict_and_loader_stay_tolerant(self):
        cfg = default_config()
        cfg["reward"]["pulse_msx"] = 300
        validate_phase3_config(cfg)                    # not strict: ignored
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "phase3.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"reward": {"pulse_msx": 300}}, fh)
            self.assertEqual(load_phase3_config(path)["reward"]["pulse_msx"], 300)

    def test_archive_only_keys_pass(self):
        # A bundle's own copy carries the resolved values and their sources.
        cfg = with_reward_pulse_used(default_config(), 365, "animals.json:reward_ul")
        cfg = with_cue_mapping_used(cfg, False, "animals.json")
        validate_phase3_config(cfg, strict_keys=True)
        self.assertIs(cfg["sequence"]["high_tone_is_left"], False)
        self.assertEqual(cfg["sequence"]["high_tone_is_left_source"],
                         "animals.json")
        self.assertIs(cfg["sequence"]["high_tone_is_left_field"],
                      default_config()["sequence"]["high_tone_is_left"])

    def test_preset_record_keys_pass(self):
        # docs/decisions/0275: each value a cued preset set, with what
        # phase3.json held and where the value came from.
        before = default_config()
        cfg = with_preset_used(before, "c2", {
            "cue.stimulus": STIM_AM_NOISE,
            "sequence.probe_blocks.windows": [[20, 60]],
            "session_cap.max_trials": 100})
        validate_phase3_config(cfg, strict_keys=True)
        self.assertEqual(
            (cfg["cue"]["stimulus"], cfg["cue"]["stimulus_field"],
             cfg["cue"]["stimulus_source"]),
            (STIM_AM_NOISE, before["cue"]["stimulus"], "preset:c2"))
        probe = cfg["sequence"]["probe_blocks"]
        self.assertEqual(probe["windows"], [[20, 60]])
        self.assertEqual(probe["windows_field"],
                         before["sequence"]["probe_blocks"]["windows"])
        self.assertEqual(cfg["session_cap"]["max_trials_source"], "preset:c2")
        self.assertNotIn("max_minutes_source", cfg["session_cap"])
        self.assertEqual(before, default_config())      # input not modified

    def test_probe_tick_record_keys_pass(self):
        # docs/decisions/0276: the probe tick as armed, with phase3.json's
        # own value kept beside it.
        before = default_config()
        before["sequence"]["probe_blocks"]["enabled"] = True
        cfg = with_probe_tick_used(before, False)
        validate_phase3_config(cfg, strict_keys=True)
        pb = cfg["sequence"]["probe_blocks"]
        self.assertEqual((pb["enabled"], pb["enabled_field"],
                          pb["enabled_source"]),
                         (False, True, PROBE_TICK_SOURCE))
        self.assertTrue(before["sequence"]["probe_blocks"]["enabled"])
        self.assertNotIn("enabled_source", before["sequence"]["probe_blocks"])
        self.assertIsNone(to_trial_config(cfg).probe)
        self.assertTrue(to_trial_config(
            with_probe_tick_used(before, True)).probe.enabled)

    def test_every_preset_key_can_be_recorded(self):
        before = default_config()
        values = {}
        for key in PRESET_KEYS:
            node = before
            for part in key.split("."):
                node = node.get(part, {}) if isinstance(node, dict) else {}
            values[key] = node if node != {} else 1
        validate_phase3_config(with_preset_used(before, "all", values),
                               strict_keys=True)

    def test_check_unknown_keys_names_every_typo(self):
        cfg = default_config()
        cfg["reward"]["a"] = 1
        cfg["cue"]["b"] = 2
        with self.assertRaises(ValueError) as ctx:
            check_unknown_keys(cfg)
        self.assertIn("reward.a", str(ctx.exception))
        self.assertIn("cue.b", str(ctx.exception))


class TestConfigChanges(unittest.TestCase):
    def test_lists_changed_leaves_only(self):
        before = default_config()
        after = default_config()
        after["reward"]["pulse_ms"] = 321
        after["cue"]["min_confidence"] = 0.9
        after["_schema"] = {"note": "edited doc"}
        self.assertEqual(
            config_changes(before, after),
            [("cue.min_confidence", before["cue"]["min_confidence"], 0.9),
             ("reward.pulse_ms", before["reward"]["pulse_ms"], 321)])
        self.assertEqual(config_changes(before, default_config()), [])

    def test_live_applied_keys(self):
        # Read every frame / every reward: cue gating, reward gap, cap limits.
        for key in ("cue.min_confidence", "reward.min_interval_ms",
                    "session_cap.max_minutes"):
            self.assertIn(key, LIVE_APPLIED_KEYS)
        # Fixed at arm (ADR-0210): stimulus, pulse, reward sizing.
        for key in ("cue.stimulus", "reward.pulse_ms",
                    "session_cap.water_at_chance_fraction"):
            self.assertNotIn(key, LIVE_APPLIED_KEYS)
        flat = set()
        for section, body in default_config().items():
            if isinstance(body, dict):
                flat.update(f"{section}.{k}" for k in body)
        self.assertLessEqual(LIVE_APPLIED_KEYS, flat)


class TestCueStimulus(unittest.TestCase):
    def test_default_is_tone_at_32_and_2(self):
        st = to_cue_stimulus(default_config())
        self.assertEqual(st, CueStimulus())
        self.assertEqual((st.kind, st.am_fast_hz, st.am_slow_hz), (STIM_TONE, 32.0, 2.0))

    def test_missing_keys_mean_tone(self):
        # An older phase3.json without the new keys keeps today's behaviour.
        self.assertEqual(to_cue_stimulus({"cue": {"choice_enabled": True}}), CueStimulus())

    def test_am_with_fractional_rates(self):
        cfg = default_config()
        cfg["cue"].update(stimulus=STIM_AM_NOISE, am_fast_hz=32.5, am_slow_hz=2.125)
        validate_phase3_config(cfg)
        st = to_cue_stimulus(cfg)
        self.assertTrue(st.is_am)
        self.assertEqual((st.am_fast_hz, st.am_slow_hz), (32.5, 2.125))


if __name__ == "__main__":
    unittest.main()
