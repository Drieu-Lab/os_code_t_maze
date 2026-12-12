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
    DEFAULT_MAX_TOPUPS, LIVE_APPLIED_KEYS, PRESET_KEYS, ROSTER_DAILY_WATER_ML,
    ROSTER_REWARD_UL, TAB_KEYS, check_unknown_keys, config_changes,
    config_from_bytes, default_config, default_reward_ul,
    load_phase3_config, resolve_seed,
    reward_max_topups, reward_min_interval_ms, save_phase3_config,
    settings_rows, to_cue_params, to_cue_stimulus, to_phase3_config,
    to_session_cap_config, to_trial_config, validate_phase3_config)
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

    def test_config_from_bytes_matches_the_file_loader(self):
        """docs/decisions/0277: the tab keeps the bytes it parsed, so both
        readings of one file must agree."""
        path = self._write({"reward": {"pulse_ms": 250}, "_schema": {"n": 1}})
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertEqual(config_from_bytes(data), load_phase3_config(path))
        with self.assertRaises(ValueError):
            config_from_bytes(b"[1, 2]")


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
        self._bad("session_cap", "max_minutes", float("nan"))
        self._bad("session_cap", "max_minutes", float("inf"))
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

    def test_default_reward_ul(self):
        """docs/decisions/0279: null (use pulse_ms) by default, else a
        volume above 0; known to the strict check."""
        cfg = default_config()
        self.assertIsNone(cfg["reward"]["reward_ul"])
        self.assertIsNone(default_reward_ul(cfg))
        self.assertIsNone(default_reward_ul({}))
        for bad in (0, -5, True, "70", float("nan"), float("inf")):
            self._bad("reward", "reward_ul", bad)
        cfg["reward"]["reward_ul"] = 70
        validate_phase3_config(cfg, strict_keys=True)
        self.assertEqual(default_reward_ul(cfg), 70.0)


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

    def test_archive_only_keys_of_older_bundles_pass(self):
        """A bundle made before docs/decisions/0277 carries, beside each
        value the roster, a preset or the probe tick decided, ``<key>_field``
        and ``<key>_source``; such a copy may still be dropped back in as
        host/phase3.json."""
        cfg = default_config()
        cfg["reward"].update(pulse_ms_field=470,
                             pulse_ms_source="animals.json:reward_ul")
        cfg["sequence"].update(high_tone_is_left_field=True,
                               high_tone_is_left_source="animals.json")
        cfg["sequence"]["probe_blocks"].update(
            enabled_field=True, enabled_source="tab:probe_this_session")
        for key in PRESET_KEYS:
            *parents, leaf = key.split(".")
            node = cfg
            for part in parents:
                node = node[part]
            node[leaf + "_field"] = node.get(leaf)
            node[leaf + "_source"] = "preset:c2"
        validate_phase3_config(cfg, strict_keys=True)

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
        # Only the reward gap is read at every reward; every other value is
        # fixed at a fresh Arm for the whole recording (docs/decisions/0279).
        self.assertEqual(LIVE_APPLIED_KEYS, {"reward.min_interval_ms"})
        for key in ("cue.min_confidence", "cue.choice_enabled",
                    "session_cap.max_minutes", "session_cap.max_trials",
                    "cue.stimulus", "reward.pulse_ms",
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


class TestSettingsRows(unittest.TestCase):
    """docs/decisions/0277: the rows of session_settings_used.json."""

    def _rows(self, used=None, **kw):
        args = dict(pulse_source="config", cue_source="config")
        args.update(kw)
        rows = settings_rows(used or default_config(), **args)
        return {r["setting"]: (r["value"], r["source"]) for r in rows}, rows

    def test_one_row_per_setting_in_file_order_without_the_seed(self):
        cfg = default_config()
        cfg["sequence"]["seed"] = 7
        by_key, rows = self._rows(cfg)
        self.assertNotIn("sequence.seed", by_key)
        self.assertFalse(any(k.startswith("_") for k in by_key))
        self.assertEqual(rows[0]["setting"], "reward.port")
        self.assertEqual([r["setting"] for r in rows[-2:]],
                         [ROSTER_REWARD_UL, ROSTER_DAILY_WATER_ML])
        flat = []

        def walk(block, prefix):
            for k, v in block.items():
                if isinstance(v, dict):
                    walk(v, f"{prefix}{k}.")
                else:
                    flat.append(f"{prefix}{k}")
        for sec in ("reward", "cue", "sequence", "session_cap"):
            walk(cfg[sec], f"{sec}.")
        flat.remove("sequence.seed")
        self.assertEqual([r["setting"] for r in rows[:-2]], flat)
        self.assertEqual(by_key["sequence.probe_blocks.windows"][0],
                         cfg["sequence"]["probe_blocks"]["windows"])

    def test_tab_keys_are_tab_and_the_rest_phase3_json(self):
        """Owner (2026-12-11): every value the tab holds is ``tab``, whether
        or not it equals the file."""
        by_key, _ = self._rows()
        for key, (_value, source) in by_key.items():
            if key.startswith("animals."):
                self.assertEqual(source, "animals.json")
            elif key in TAB_KEYS:
                self.assertEqual(source, "tab", key)
            else:
                self.assertEqual(source, "phase3.json", key)
        self.assertEqual(by_key["sequence.high_tone_hz"][1], "phase3.json")
        self.assertEqual(by_key["sequence.debias_blocks.signal"][1],
                         "phase3.json")

    def test_roster_reward_and_side(self):
        by_key, _ = self._rows(pulse_source="animals.json:reward_ul",
                               cue_source="animals.json", reward_ul=70.0,
                               daily_water_ml=None)
        self.assertEqual(by_key["reward.pulse_ms"][1], "animals.json")
        self.assertEqual(by_key["sequence.high_tone_is_left"][1],
                         "animals.json")
        self.assertEqual(by_key[ROSTER_REWARD_UL], (70.0, "animals.json"))
        self.assertEqual(by_key[ROSTER_DAILY_WATER_ML], (None, "animals.json"))

    def test_preset_keys_win(self):
        by_key, _ = self._rows(preset_name="c2", preset_keys=[
            "cue.stimulus", "session_cap.max_trials"])
        self.assertEqual(by_key["cue.stimulus"][1], "preset:c2")
        self.assertEqual(by_key["session_cap.max_trials"][1], "preset:c2")
        self.assertEqual(by_key["session_cap.max_minutes"][1], "phase3.json")

    def test_probe_row_is_the_tick_even_when_the_preset_sets_probe(self):
        """docs/decisions/0278: a preset's probe on/off is only the tick's
        default, so the row records the tick (``tab``)."""
        self.assertIn("sequence.probe_blocks.enabled", PRESET_KEYS)
        for tab_values in (True, False):
            by_key, _ = self._rows(
                preset_name="600", tab_values=tab_values,
                preset_keys=["sequence.probe_blocks.enabled",
                             "sequence.probe_blocks.windows"])
            self.assertEqual(by_key["sequence.probe_blocks.enabled"][1], "tab")
            self.assertEqual(by_key["sequence.probe_blocks.windows"][1],
                             "preset:600")

    def test_invalid_tab_value_records_the_file_except_the_probe_tick(self):
        by_key, _ = self._rows(tab_values=False)
        self.assertEqual(by_key["reward.max_topups"][1], "phase3.json")
        self.assertEqual(by_key["sequence.probe_blocks.enabled"][1], "tab")

    def test_archive_only_keys_get_no_row(self):
        cfg = default_config()
        cfg["reward"]["pulse_ms_source"] = "config"
        by_key, _ = self._rows(cfg)
        self.assertNotIn("reward.pulse_ms_source", by_key)


if __name__ == "__main__":
    unittest.main()
