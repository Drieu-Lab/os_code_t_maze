"""
test_settings_source.py - headless tests for the "Settings from: Files / Tab"
core (core/phase3/settings_source.py; docs/decisions/0278).

Covers: under "Files" a rat without a preset gets exactly the values the
golden Cohort 1 session armed and saved; the source rules of each position
(preset, roster, probe tick, the settings with no box); and each refusal of
the "Tab" Arm check. Pure stdlib; no Tk / hardware.

Run from host/:  python -m unittest tests.test_settings_source
"""

from __future__ import annotations

import copy
import json
import os
import unittest

from tmaze.core.phase3.phase3_config import (
    PROBE_ENABLED_KEY, config_from_bytes, load_phase3_config,
    to_cue_stimulus, to_session_cap_config, to_trial_config)
from tmaze.core.phase3.settings_source import (
    NO_SIDE_TEXT, REWARD_UL_KEY, SIDE_KEY, TAB_BOX_KEYS, defaults_to_save,
    files_settings, format_probe_windows, parse_probe_windows,
    tab_arm_problem, tab_settings, tab_values_from)
from tmaze.core.reward.reward_volume import VolumeWidth
from tmaze.paths import host_dir

GOLDEN = os.path.join(os.path.dirname(__file__), "fixtures",
                      "phase3_no_preset_golden.json")

# Both tones of the golden config have a volume entry.
GAINS = {8000: 33, 4000: 10}


def _golden() -> dict:
    """The fixture, with ``input_phase3`` loaded the way the tab loads the
    file (merged over the built-in defaults)."""
    with open(GOLDEN, encoding="utf-8") as fh:
        golden = json.load(fh)
    golden["input_phase3"] = config_from_bytes(
        json.dumps(golden["input_phase3"]).encode("utf-8"))
    return golden


def _get(config: dict, path: str):
    node = config
    for part in path.split("."):
        node = node[part]
    return node


def _by_setting(rows) -> dict:
    return {r["setting"]: (r["value"], r["source"]) for r in rows}


def _marked(rows) -> set:
    """The settings marked as having had no effect (docs/decisions/0283)."""
    return {r["setting"] for r in rows if r.get("in_effect", True) is False}


def _unmarked(row) -> dict:
    return {k: v for k, v in row.items() if k != "in_effect"}


def _files_for_rat_600(config: dict, *, probe_on: bool = True, **kw):
    """Rat 600 of the golden roster: reward 70 uL -> 365 ms, daily water
    8 mL, HIGH = LEFT, no preset."""
    args = dict(probe_on=probe_on, pulse_ms=365,
                pulse_source="animals.json:reward_ul",
                roster_high_tone_is_left=True, reward_ul=70.0,
                daily_water_ml=8.0)
    args.update(kw)
    return files_settings(config, **args)


def _tab_values(config: dict, **changes) -> dict:
    """Every box of the tab, filled from ``config``, then ``changes``
    (dotted keys written with ``__`` for ``.``)."""
    values = {key: copy.deepcopy(_get(config, key)) for key in TAB_BOX_KEYS}
    for key, value in changes.items():
        values[key.replace("__", ".")] = value
    return values


class FilesNoPresetIsTodayTest(unittest.TestCase):
    """Cohort 1 safety: a rat with no preset, on the golden phase3.json."""

    def setUp(self):
        self.golden = _golden()
        self.config = self.golden["input_phase3"]
        self.want_rows = self.golden["outputs"]["settings_used"]

    def test_every_value_equals_the_golden_session(self):
        got = _files_for_rat_600(self.config)
        self.assertEqual(got.settings_from, "files")
        self.assertEqual(
            [(r["setting"], r["value"]) for r in got.rows],
            [(r["setting"], r["value"]) for r in self.want_rows])

    def test_armed_schedule_sound_and_limit_equal_the_golden_session(self):
        used = _files_for_rat_600(self.config).config
        out = self.golden["outputs"]
        self.assertEqual(repr(to_trial_config(used)), out["trial_config"])
        self.assertEqual(repr(to_cue_stimulus(used)), out["stimulus"])
        self.assertEqual(repr(to_session_cap_config(used)), out["session_cap"])
        self.assertEqual(used["reward"]["pulse_ms"], out["reward"][0])

    def test_sources_are_the_files_the_values_came_from(self):
        """In "Files" the boxes are locked to the file (WP-4M8c), so what
        today's bundle labels ``tab`` is ``phase3.json`` here; the probe tick
        stays ``tab``; everything else keeps its source."""
        got = _by_setting(_files_for_rat_600(self.config).rows)
        for row in self.want_rows:
            key, source = row["setting"], row["source"]
            if source == "tab" and key != PROBE_ENABLED_KEY:
                source = "phase3.json"
            self.assertEqual(got[key][1], source, key)

    def test_without_the_tick_no_probe_and_nothing_else_changes(self):
        on = _files_for_rat_600(self.config, probe_on=True)
        off = _files_for_rat_600(self.config, probe_on=False)
        self.assertIsNone(to_trial_config(off.config).probe)
        self.assertEqual(_by_setting(off.rows)[PROBE_ENABLED_KEY],
                         (False, "tab"))
        self.assertEqual(
            [_unmarked(r) for r in on.rows
             if r["setting"] != PROBE_ENABLED_KEY],
            [_unmarked(r) for r in off.rows
             if r["setting"] != PROBE_ENABLED_KEY])
        # docs/decisions/0283: only the probe's length and windows change
        # their mark.
        self.assertEqual(_marked(off.rows) - _marked(on.rows),
                         {"sequence.probe_blocks.block_len",
                          "sequence.probe_blocks.windows"})
        self.assertEqual(_marked(on.rows) - _marked(off.rows), set())

    def test_the_input_config_is_not_modified(self):
        before = copy.deepcopy(self.config)
        _files_for_rat_600(self.config, preset_name="p",
                           preset={"cue": {"stimulus": "tone"}})
        self.assertEqual(self.config, before)


_DEBIAS_NUMBERS = {
    f"sequence.debias_blocks.{k}" for k in (
        "window", "min_errors", "trigger_bias", "exit_consecutive",
        "max_block_len", "signal", "alt_veto_rate")}
_ALTERNATION_NUMBERS = {
    f"sequence.alternation_blocks.{k}" for k in (
        "window", "min_samples", "trigger_rate", "exit_repeats_per_side",
        "max_block_len", "signal")}
_TONES = {"sequence.high_tone_hz", "sequence.low_tone_hz"}
_AM_RATES = {"cue.am_fast_hz", "cue.am_slow_hz"}


def _with(config: dict, **changes) -> dict:
    """A copy of ``config`` with dotted keys (written ``__``) set."""
    out = copy.deepcopy(config)
    for key, value in changes.items():
        *parents, leaf = key.split("__")
        node = out
        for part in parents:
            node = node[part]
        node[leaf] = value
    return out


class InEffectTest(unittest.TestCase):
    """docs/decisions/0283: a row whose setting had no effect carries
    in_effect False, a row with an effect no field; values and sources do
    not change."""

    def setUp(self):
        self.config = _golden()["input_phase3"]

    def test_the_golden_session_marks_exactly_these_rows(self):
        """The golden (Cohort 1-style) session: intervention_blocks with both
        blocks off, AM noise, probe ticked, limit on, reward from the roster's
        reward_ul."""
        got = _files_for_rat_600(self.config)
        self.assertEqual(
            _marked(got.rows),
            _DEBIAS_NUMBERS | _ALTERNATION_NUMBERS | _TONES
            | {"session_cap.water_at_chance_fraction", "reward.reward_ul"})
        for row in got.rows:
            self.assertIn(row.get("in_effect", "absent"), ("absent", False))

    def test_the_live_file_marks_the_same_rows_plus_the_unticked_probe(self):
        config = load_phase3_config(os.path.join(str(host_dir()),
                                                 "phase3.json"))
        got = _files_for_rat_600(config, probe_on=False)
        self.assertEqual(
            _marked(got.rows),
            _DEBIAS_NUMBERS | _ALTERNATION_NUMBERS | _TONES
            | {"session_cap.water_at_chance_fraction", "reward.reward_ul",
               "sequence.probe_blocks.block_len",
               "sequence.probe_blocks.windows"})

    def test_marks_change_no_value_or_source(self):
        golden = _golden()
        got = _files_for_rat_600(self.config)
        self.assertEqual(
            [(r["setting"], r["value"]) for r in got.rows],
            [(r["setting"], r["value"])
             for r in golden["outputs"]["settings_used"]])
        self.assertEqual(
            {k for r in got.rows for k in r},
            {"setting", "value", "source", "in_effect"})

    def test_balanced_runs_no_block(self):
        cfg = _with(self.config, sequence__generator="balanced",
                    sequence__debias_blocks__enabled=True,
                    sequence__alternation_blocks__enabled=True)
        marked = _marked(_files_for_rat_600(cfg).rows)
        self.assertLessEqual(
            _DEBIAS_NUMBERS | _ALTERNATION_NUMBERS
            | {"sequence.debias_blocks.enabled",
               "sequence.alternation_blocks.enabled"}, marked)

    def test_the_debias_generator_ignores_enabled_and_runs_no_alternation(self):
        cfg = _with(self.config, sequence__generator="debias_blocks")
        marked = _marked(_files_for_rat_600(cfg).rows)
        self.assertIn("sequence.debias_blocks.enabled", marked)
        self.assertIn("sequence.debias_blocks.alt_veto_rate", marked)
        self.assertFalse(
            (_DEBIAS_NUMBERS - {"sequence.debias_blocks.alt_veto_rate"})
            & marked)
        self.assertLessEqual(_ALTERNATION_NUMBERS
                             | {"sequence.alternation_blocks.enabled"},
                             marked)

    def test_intervention_blocks_follow_their_enabled_boxes(self):
        both = _with(self.config, sequence__debias_blocks__enabled=True,
                     sequence__alternation_blocks__enabled=True)
        marked = _marked(_files_for_rat_600(both).rows)
        self.assertFalse((_DEBIAS_NUMBERS | _ALTERNATION_NUMBERS) & marked)
        debias_only = _with(self.config,
                            sequence__debias_blocks__enabled=True)
        marked = _marked(_files_for_rat_600(debias_only).rows)
        self.assertEqual(
            (_DEBIAS_NUMBERS | _ALTERNATION_NUMBERS) & marked,
            _ALTERNATION_NUMBERS | {"sequence.debias_blocks.alt_veto_rate"})
        self.assertFalse({"sequence.debias_blocks.enabled",
                          "sequence.alternation_blocks.enabled"} & marked)

    def test_tones_mark_the_am_rates_instead_of_the_pitches(self):
        cfg = _with(self.config, cue__stimulus="tone")
        marked = _marked(_files_for_rat_600(cfg).rows)
        self.assertLessEqual(_AM_RATES, marked)
        self.assertFalse(_TONES & marked)

    def test_limit_off_marks_its_minutes_and_trials(self):
        cfg = _with(self.config, session_cap__enabled=False)
        marked = _marked(_files_for_rat_600(cfg).rows)
        self.assertLessEqual({"session_cap.max_minutes",
                              "session_cap.max_trials"}, marked)
        self.assertNotIn("session_cap.enabled", marked)

    def test_a_daily_water_reward_keeps_the_trials_and_the_share(self):
        """The daily-water reward divides by the trial number, so with the
        limit off its trial number and the share at chance still count."""
        cfg = _with(self.config, session_cap__enabled=False)
        got = _files_for_rat_600(cfg, pulse_source="animals.json:daily_water_ml",
                                 reward_ul=None)
        marked = _marked(got.rows)
        self.assertIn("session_cap.max_minutes", marked)
        self.assertNotIn("session_cap.max_trials", marked)
        self.assertNotIn("session_cap.water_at_chance_fraction", marked)
        self.assertNotIn("reward.reward_ul", marked)

    def test_the_default_volume_counts_when_it_sized_the_reward(self):
        cfg = _with(self.config, reward__reward_ul=60.0)
        got = files_settings(cfg, probe_on=True, pulse_ms=320,
                             pulse_source="phase3.json:reward_ul")
        self.assertNotIn("reward.reward_ul", _marked(got.rows))

    def test_tab_marks_the_same_way(self):
        cfg = _with(self.config, sequence__high_tone_is_left=True)
        got = tab_settings(cfg, tab_values=_tab_values(cfg), probe_on=False)
        self.assertEqual(
            _marked(got.rows),
            _DEBIAS_NUMBERS | _ALTERNATION_NUMBERS | _TONES
            | {"session_cap.water_at_chance_fraction",
               "sequence.probe_blocks.block_len",
               "sequence.probe_blocks.windows"})


class LiveFileProbeTest(unittest.TestCase):
    """docs/decisions/0278: the shipped host/phase3.json has probe off, but
    the tick still decides, so the data change alters no run."""

    def test_the_tick_runs_the_probe_although_the_file_says_off(self):
        config = load_phase3_config(os.path.join(str(host_dir()),
                                                 "phase3.json"))
        self.assertIs(config["sequence"]["probe_blocks"]["enabled"], False)
        on = files_settings(config, probe_on=True)
        probe = to_trial_config(on.config).probe
        self.assertIsNotNone(probe)
        self.assertEqual(
            (probe.enabled, probe.block_len, probe.windows),
            (True, config["sequence"]["probe_blocks"]["block_len"],
             tuple(tuple(w) for w in
                   config["sequence"]["probe_blocks"]["windows"])))
        self.assertEqual(_by_setting(on.rows)[PROBE_ENABLED_KEY],
                         (True, "tab"))
        off = files_settings(config, probe_on=False)
        self.assertIsNone(to_trial_config(off.config).probe)


class FilesSourcesTest(unittest.TestCase):
    def setUp(self):
        self.config = _golden()["input_phase3"]

    def test_blank_roster_cells_keep_phase3_json(self):
        got = files_settings(self.config, probe_on=False)
        by = _by_setting(got.rows)
        self.assertEqual(by["reward.pulse_ms"],
                         (self.config["reward"]["pulse_ms"], "phase3.json"))
        self.assertEqual(by["sequence.high_tone_is_left"],
                         (self.config["sequence"]["high_tone_is_left"],
                          "phase3.json"))
        self.assertEqual(by["animals.reward_ul"], (None, "animals.json"))
        self.assertEqual(by["animals.daily_water_ml"], (None, "animals.json"))

    def test_a_roster_reward_needs_its_width(self):
        with self.assertRaises(ValueError):
            files_settings(self.config, probe_on=False,
                           pulse_source="animals.json:reward_ul")

    def test_preset_values_and_sources(self):
        preset = {"cue": {"stimulus": "tone"},
                  "sequence": {"high_tone_hz": 9000,
                               "probe_blocks": {"enabled": True}},
                  "session_cap": {"max_trials": 100}}
        got = _files_for_rat_600(self.config, probe_on=False,
                                 preset_name="700", preset=preset)
        by = _by_setting(got.rows)
        self.assertEqual(by["cue.stimulus"], ("tone", "preset:700"))
        self.assertEqual(by["sequence.high_tone_hz"], (9000, "preset:700"))
        self.assertEqual(by["session_cap.max_trials"], (100, "preset:700"))
        self.assertEqual(by["session_cap.max_minutes"][1], "phase3.json")

    def test_the_tick_decides_even_when_the_preset_sets_probe(self):
        """docs/decisions/0278: the preset's probe on/off is only the tick's
        default; the row records the tick, with source ``tab``."""
        preset = {"sequence": {"probe_blocks": {"enabled": True}}}
        got = _files_for_rat_600(self.config, probe_on=False,
                                 preset_name="700", preset=preset)
        self.assertEqual(_by_setting(got.rows)[PROBE_ENABLED_KEY],
                         (False, "tab"))
        self.assertIsNone(to_trial_config(got.config).probe)

    def test_a_named_preset_must_be_given(self):
        with self.assertRaises(ValueError):
            files_settings(self.config, probe_on=False, preset_name="700")

    def test_a_reward_from_the_phase3_default_volume(self):
        """docs/decisions/0279: a rat without a roster reward_ul sized from
        phase3.json's reward.reward_ul is recorded ``phase3.json``."""
        config = copy.deepcopy(self.config)
        config["reward"]["reward_ul"] = 55.0
        got = _by_setting(files_settings(
            config, probe_on=False, pulse_ms=300,
            pulse_source="phase3.json:reward_ul").rows)
        self.assertEqual(got["reward.pulse_ms"], (300, "phase3.json"))
        self.assertEqual(got[REWARD_UL_KEY], (55.0, "phase3.json"))
        self.assertEqual(got["animals.reward_ul"], (None, "animals.json"))


class TabValuesAndSaveTest(unittest.TestCase):
    """The helpers the Phase 3 tab shows and saves with (docs/decisions/0279)."""

    def setUp(self):
        self.config = _golden()["input_phase3"]

    def test_tab_values_from_a_files_config_start_the_tab_unchanged(self):
        files = _files_for_rat_600(self.config, probe_on=False,
                                   preset_name="700",
                                   preset={"session_cap": {"max_trials": 90}})
        values = tab_values_from(files.config)
        self.assertEqual(set(values), set(TAB_BOX_KEYS))
        self.assertEqual(values["session_cap.max_trials"], 90)
        self.assertEqual(values["reward.pulse_ms"], 365)
        got = tab_settings(self.config, tab_values=values, probe_on=False)
        self.assertEqual(repr(to_trial_config(got.config)),
                         repr(to_trial_config(files.config)))
        self.assertEqual(repr(to_session_cap_config(got.config)),
                         repr(to_session_cap_config(files.config)))

    def test_save_writes_the_boxes_and_the_default_reward(self):
        values = _tab_values(self.config, cue__stimulus="tone",
                             sequence__high_tone_hz=9000,
                             sequence__high_tone_is_left=False,
                             session_cap__max_minutes=30)
        out = defaults_to_save(self.config, tab_values=values, reward_ul=70)
        self.assertEqual(out["cue"]["stimulus"], "tone")
        self.assertEqual(out["sequence"]["high_tone_hz"], 9000)
        self.assertIs(out["sequence"]["high_tone_is_left"], False)
        self.assertEqual(out["session_cap"]["max_minutes"], 30)
        self.assertEqual(out["reward"]["reward_ul"], 70.0)
        ms = defaults_to_save(self.config, tab_values=values, reward_ul=None)
        self.assertIsNone(ms["reward"]["reward_ul"])

    def test_save_never_writes_the_seed_or_the_probe_tick(self):
        config = copy.deepcopy(self.config)
        config["sequence"]["seed"] = 1234
        values = _tab_values(config)
        out = defaults_to_save(config, tab_values=values, reward_ul=None)
        self.assertEqual(out["sequence"]["seed"], 1234)
        self.assertEqual(out["sequence"]["probe_blocks"]["enabled"],
                         config["sequence"]["probe_blocks"]["enabled"])
        self.assertNotIn(PROBE_ENABLED_KEY, TAB_BOX_KEYS)
        self.assertNotIn("sequence.seed", TAB_BOX_KEYS)

    def test_save_refuses_without_a_side_or_with_a_wrong_box_set(self):
        with self.assertRaisesRegex(ValueError, "No side"):
            defaults_to_save(self.config, tab_values=_tab_values(
                self.config, sequence__high_tone_is_left=None), reward_ul=None)
        values = _tab_values(self.config)
        del values["cue.am_slow_hz"]
        with self.assertRaisesRegex(ValueError, "cue.am_slow_hz"):
            defaults_to_save(self.config, tab_values=values, reward_ul=None)

    def test_the_input_config_is_not_modified(self):
        before = copy.deepcopy(self.config)
        defaults_to_save(self.config, tab_values=_tab_values(
            self.config, cue__stimulus="tone"), reward_ul=70)
        self.assertEqual(self.config, before)

    def test_probe_windows_text_round_trips(self):
        windows = [[40, 100], [150, 200]]
        self.assertEqual(format_probe_windows(windows), "40-100, 150-200")
        self.assertEqual(parse_probe_windows("40-100, 150-200"), windows)
        self.assertEqual(parse_probe_windows(" 40 - 100 ,"), [[40, 100]])
        self.assertEqual(parse_probe_windows(""), [])
        self.assertEqual(format_probe_windows([]), "")
        for bad in ("40", "40-", "a-b", "40-100-200", "-5-10"):
            with self.assertRaisesRegex(ValueError, "not like 40-100"):
                parse_probe_windows(bad)


class TabSettingsTest(unittest.TestCase):
    def setUp(self):
        self.config = _golden()["input_phase3"]

    def test_unchanged_boxes_give_the_file_values(self):
        """"Tab" starts from the file's values: flipping changes nothing
        until a box is edited (owner)."""
        got = tab_settings(self.config, tab_values=_tab_values(self.config),
                           probe_on=True)
        self.assertEqual(got.settings_from, "tab")
        files = files_settings(self.config, probe_on=True)
        want = {k: v for k, (v, _s) in _by_setting(files.rows).items()
                if not k.startswith("animals.")}
        values = {k: v for k, (v, _s) in _by_setting(got.rows).items()}
        # phase3.json's default volume and the tab's uL box share one key
        # (docs/decisions/0279); both null here.
        self.assertIsNone(values[REWARD_UL_KEY])
        self.assertEqual(values, want)

    def test_box_rows_are_tab_and_the_rest_phase3_json(self):
        got = _by_setting(tab_settings(
            self.config, tab_values=_tab_values(self.config),
            probe_on=False).rows)
        for key in TAB_BOX_KEYS | {PROBE_ENABLED_KEY, REWARD_UL_KEY}:
            self.assertEqual(got[key][1], "tab", key)
        for key in ("reward.port", "reward.min_interval_ms",
                    "sequence.max_trials", "sequence.block_size",
                    "sequence.max_same_run", "sequence.max_alt_run",
                    "sequence.debias_blocks.signal",
                    "sequence.alternation_blocks.signal",
                    "session_cap.water_at_chance_fraction"):
            self.assertEqual(got[key][1], "phase3.json", key)
        self.assertEqual(
            sorted(k for k, (_v, s) in got.items() if s == "tab"),
            sorted(TAB_BOX_KEYS | {PROBE_ENABLED_KEY, REWARD_UL_KEY}))

    def test_no_roster_rows(self):
        got = _by_setting(tab_settings(
            self.config, tab_values=_tab_values(self.config),
            probe_on=False).rows)
        self.assertFalse([k for k in got if k.startswith("animals.")])

    def test_the_tab_values_are_used(self):
        values = _tab_values(self.config, cue__stimulus="tone",
                             sequence__high_tone_is_left=False,
                             reward__pulse_ms=365,
                             session_cap__max_minutes=30)
        got = tab_settings(self.config, tab_values=values, probe_on=True,
                           reward_ul=70)
        by = _by_setting(got.rows)
        self.assertEqual(by["cue.stimulus"], ("tone", "tab"))
        self.assertEqual(by["sequence.high_tone_is_left"], (False, "tab"))
        self.assertEqual(by["reward.pulse_ms"], (365, "tab"))
        self.assertEqual(by[REWARD_UL_KEY], (70.0, "tab"))
        self.assertEqual(to_session_cap_config(got.config).max_minutes, 30.0)

    def test_the_tab_must_give_every_box_and_only_boxes(self):
        values = _tab_values(self.config)
        del values["cue.am_fast_hz"]
        with self.assertRaisesRegex(ValueError, "cue.am_fast_hz"):
            tab_settings(self.config, tab_values=values, probe_on=False)
        values = _tab_values(self.config, reward__port=3)
        with self.assertRaisesRegex(ValueError, "reward.port"):
            tab_settings(self.config, tab_values=values, probe_on=False)


class TabArmProblemTest(unittest.TestCase):
    def setUp(self):
        self.config = _golden()["input_phase3"]      # AM noise 32 / 2 Hz

    def _used(self, *, reward_ul=None, **changes) -> dict:
        return tab_settings(self.config,
                            tab_values=_tab_values(self.config, **changes),
                            probe_on=False, reward_ul=reward_ul).config

    def _problem(self, used, *, proto=13, width=None) -> str:
        return tab_arm_problem(used, tone_gains=GAINS, firmware_proto=proto,
                               reward_width=width, port=2,
                               liquid="sucrose_10pct")

    def test_clean_settings_arm(self):
        self.assertEqual(self._problem(self._used()), "")
        self.assertEqual(self._problem(self._used(cue__stimulus="tone"),
                                       proto=None), "")

    def test_a_tone_with_no_volume_calibration(self):
        text = self._problem(self._used(cue__stimulus="tone",
                                        sequence__high_tone_hz=6000))
        self.assertIn("6000 Hz", text)
        self.assertIn("cue_calibration.json", text)
        # Not checked when the sound is noise.
        self.assertEqual(self._problem(self._used(
            sequence__high_tone_hz=6000)), "")

    def test_a_noise_rate_out_of_range(self):
        self.assertIn("am_fast_hz", self._problem(self._used(
            cue__am_fast_hz=200.0)))
        self.assertIn("am_slow_hz", self._problem(self._used(
            cue__am_slow_hz=0.5)))

    def test_fast_not_above_slow(self):
        self.assertIn("greater than", self._problem(self._used(
            cue__am_fast_hz=4.0, cue__am_slow_hz=4.0)))

    def test_am_noise_on_old_or_unknown_firmware(self):
        """Owner (2026-12-11): refused below protocol 11 and while the board
        has not reported yet."""
        old = self._problem(self._used(), proto=10)
        self.assertIn("protocol 11", old)
        self.assertIn("board reports 10", old)
        unknown = self._problem(self._used(), proto=None)
        self.assertIn("board reports unknown", unknown)
        self.assertIn("wait a few seconds", unknown)

    def test_a_trial_limit_beyond_the_schedule(self):
        text = self._problem(self._used(session_cap__max_trials=250))
        self.assertIn("250", text)
        self.assertIn("200", text)
        self.assertEqual(self._problem(self._used(
            session_cap__max_trials=250, session_cap__enabled=False)), "")

    def test_a_volume_with_no_measured_curve(self):
        used = self._used(reward_ul=70)
        self.assertIn("no measured curve", self._problem(
            used, width=VolumeWidth(350, False)))
        self.assertEqual(self._problem(used, width=VolumeWidth(365, True)), "")

    def test_a_volume_must_be_above_zero_and_come_with_its_width(self):
        self.assertIn("above 0", self._problem(self._used(reward_ul=0),
                                               width=VolumeWidth(None, True)))
        with self.assertRaises(ValueError):
            self._problem(self._used(reward_ul=70), width=None)

    def test_no_side_selected_is_refused_first(self):
        """Owner, docs/decisions/0279: a blank roster side leaves both side
        buttons unselected in "Tab"; Arm refuses until one is picked."""
        used = self._used(sequence__high_tone_is_left=None,
                          cue__am_fast_hz=200.0)
        self.assertEqual(self._problem(used), NO_SIDE_TEXT)
        self.assertIsNone(used["sequence"]["high_tone_is_left"])
        self.assertEqual(SIDE_KEY, "sequence.high_tone_is_left")

    def test_the_ms_box_needs_no_width(self):
        self.assertEqual(self._problem(self._used(reward__pulse_ms=300)), "")


if __name__ == "__main__":
    unittest.main()
