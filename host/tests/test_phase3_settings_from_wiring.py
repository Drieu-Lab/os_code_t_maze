"""
test_phase3_settings_from_wiring.py - the "Settings from: Files / Tab" switch
on the Phase 3 tab (WP-4M8c, docs/decisions/0279).

Drives the real Phase 3 and Session shells with the harness of
``test_phase3_presets_wiring`` (Cohort 1's phase3.json, a presets file and
rats 600 / 601 / 602 sharing one Animal ID box), so it needs a Tk display and
skips itself without one.

Run from host/:  python -m unittest tests.test_phase3_settings_from_wiring
"""

from __future__ import annotations

import json
import os
import unittest
import unittest.mock as mock

import tests.test_phase3_presets_wiring as pw
from tmaze.core.phase3 import session_cap
from tmaze.core.phase3.settings_source import NO_SIDE_TEXT
from tmaze.core.records.animals import AnimalRegistry


class _Harness(pw._Harness):
    def _state(self, widget) -> str:
        return "disabled" if "disabled" in widget.state() else "normal"

    def _box_states(self) -> set:
        p3 = self.phase3
        p3._sync_settings_locks()
        return {self._state(w) for w in p3._tab_widgets}

    def _unlocked_states(self) -> set:
        self.phase3._sync_settings_locks()
        return {self._state(w) for w in self.phase3._unlocked_widgets}

    def _saved(self) -> dict:
        with open(self.phase3._config_path, encoding="utf-8") as fh:
            return json.load(fh)


class LocksTest(_Harness):
    def test_files_shows_tab_edits_and_arm_locks_everything(self):
        p3 = self.phase3
        self._cohort()
        self.assertEqual(p3._settings_from_var.get(), "files")
        self.assertEqual(self._box_states(), {"disabled"})
        self.assertEqual(self._unlocked_states(), {"normal"})
        self._use_tab()
        self.assertEqual(self._box_states(), {"normal"})
        self._arm()
        self.assertTrue(p3.is_armed())
        self.assertEqual(self._box_states(), {"disabled"})
        self.assertEqual(self._unlocked_states(), {"disabled"})

    def test_files_boxes_show_the_rats_preset_and_side(self):
        p3 = self.phase3
        self._cohort()
        self.box = "601"                                 # c2_noise, FAST = RIGHT
        p3._show_in_boxes(p3._next_values())
        self.assertEqual((p3._stimulus_var.get(), p3._am_fast_var.get(),
                          p3._side_var.get()), ("am_noise", "40", "right"))
        self.assertEqual(p3._side_source_var.get(), "(from animals.json)")


class UneditedTabTest(_Harness):
    def test_unedited_tab_arms_what_files_arms(self):
        """A Cohort 1 rat (no preset): flipping to Tab without editing a box
        arms the same schedule, cue, sound, limit and valve time."""
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        p3._animal_registry = AnimalRegistry([
            {"id": "602", "high_tone_is_left": True, "reward_ul": 70.0}])
        self._liquid_in_the_line("10% sucrose")

        def armed():
            self._arm()
            self.assertTrue(p3.is_armed(), self._error_text())
            snap = p3._act_snapshot
            got = (snap.trial_config, snap.stimulus, snap.session_cap,
                   snap.params, snap.max_topups, snap.reward_incorrect,
                   p3._resolve_reward_pulse()[0],
                   p3._resolve_cue_mapping()[0])
            self._untick()
            return got

        files = armed()
        self._use_tab(side="")                  # keeps the roster's side
        self.assertEqual(p3._side_var.get(), "left")
        self.assertEqual(armed(), files)

    def test_flipping_keeps_a_calculated_volume_exactly(self):
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        p3._animal_registry = AnimalRegistry([
            {"id": "602", "high_tone_is_left": True, "daily_water_ml": 8.0}])
        self._liquid_in_the_line("10% sucrose")
        files_ul = p3._files_values(p3._next_preset()).sizing.volume_ul
        self.assertNotEqual(files_ul, round(files_ul, 3))   # not a short number
        self._use_tab()
        self.assertEqual(float(p3._reward_ul_var.get()), files_ul)


class TabArmTest(_Harness):
    def _refused(self, words: str) -> None:
        self._arm()
        self.assertFalse(self.phase3.is_armed())
        self.assertIn(words, self._error_text())

    def test_an_uncalibrated_tone_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        p3._stimulus_var.set("tone")
        p3._high_hz_var.set("12345")
        self._refused("12345 Hz with no volume entry")

    def test_am_noise_before_the_board_reports_protocol_11_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        p3._stimulus_var.set("am_noise")
        p3._fw_proto = None
        self._refused("wait a few seconds for the board")
        p3._fw_proto = 10
        self._refused("AM noise needs firmware protocol")

    def test_a_limit_beyond_the_schedule_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        p3._cap_on_var.set(True)
        p3._cap_trials_var.set("100000")
        self._refused("beyond the schedule length")

    def test_a_ul_reward_with_no_measured_curve_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self._liquid_in_the_line("water")
        self._use_tab()
        p3._reward_by_var.set("ul")
        p3._reward_ul_var.set("70")
        self._refused("no measured curve for water")

    def test_nan_or_inf_minutes_refuse_arm(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        for text in ("nan", "inf"):
            with self.subTest(text):
                p3._cap_minutes_var.set(text)
                self._refused("is not a number")

    def test_no_side_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        p3._animal_registry = AnimalRegistry([{"id": "602"}])  # no side
        self._use_tab(side="")
        self.assertEqual(p3._side_var.get(), "")
        self._arm()
        self.assertFalse(p3.is_armed())
        self.assertIn(NO_SIDE_TEXT, self._error_text())

    def test_tab_starts_from_the_rats_side(self):
        p3 = self.phase3
        self._cohort()
        self.box = "601"
        self._use_tab(side="")
        self.assertEqual(p3._side_var.get(), "right")

    def test_a_zero_ul_reward_refuses_arm(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        p3._reward_by_var.set("ul")
        p3._reward_ul_var.set("0")
        self._arm()
        self.assertFalse(p3.is_armed())
        self.assertIn("must be above 0 uL", self._error_text())

    def test_a_ul_reward_is_sized_and_has_no_water_target(self):
        """The typed volume is turned into a width on the measured curve;
        Tab never reads the roster, so there is no daily water target."""
        p3 = self.phase3
        self._cohort()
        p3._animal_registry = AnimalRegistry([
            {"id": "600", "high_tone_is_left": True, "daily_water_ml": 8.0}])
        self._liquid_in_the_line("10% sucrose")
        self._use_tab()
        p3._reward_by_var.set("ul")
        p3._reward_ul_var.set("70")
        self._arm()
        self.assertTrue(p3.is_armed(), self._error_text())
        self.assertEqual(p3._resolve_reward_pulse(),
                         (365, session_cap.SOURCE_TAB_UL, None))
        self.assertIsNone(p3.water_target())

    def test_tab_values_are_recorded_with_source_tab(self):
        p3 = self.phase3
        self._cohort()
        self._use_tab(side="right")
        p3._am_fast_var.set("48")
        p3._probe_windows_var.set("10-30, 50-70")
        p3._cap_trials_var.set("90")
        self._arm()
        used = self._used(self._start_session())
        self.assertEqual(used["cue.am_fast_hz"], (48.0, "tab"))
        self.assertEqual(used["sequence.probe_blocks.windows"],
                         ([[10, 30], [50, 70]], "tab"))
        self.assertEqual(used["session_cap.max_trials"], (90, "tab"))
        self.assertEqual(used["sequence.high_tone_is_left"], (False, "tab"))
        self.assertEqual(
            self._bundle_settings_used(
                self.session._session_dir)["settings_from"], "tab")


class PresetUnderTabTest(_Harness):
    def test_a_preset_rat_under_tab_records_the_preset_as_not_used(self):
        p3 = self.phase3
        self._cohort()                                   # 600: c2_tone
        self._use_tab()
        self._arm()
        self.assertIsNone(p3._armed_preset)
        session_dir = self._start_session()
        cued = self.session._manifest.provenance["cued_preset"]
        self.assertEqual((cued["name"], cued["used"]), ("c2_tone", False))
        self.assertTrue(os.path.exists(
            os.path.join(session_dir, "config", "phase3_presets.json")))
        # Tab started from what Files showed (the preset's tone); the run
        # holds the boxes, recorded as typed on the tab.
        self.assertEqual(self._used(session_dir)["cue.stimulus"],
                         ("tone", "tab"))
        p3._refresh_preset_line()
        self.assertEqual(p3._preset_var.get(),
                         "Preset 'c2_tone' not used (Settings from: Tab)")


class UnusedPresetFileTest(_Harness):
    def test_an_edit_after_arm_does_not_block_start_under_tab(self):
        """Owner (review): an unused preset cannot change what the rat ran
        on, so its file changing after Arm does not block Start; the
        manifest's sha256 is the copy's."""
        import hashlib
        self._cohort()                                   # 600: c2_tone
        self._use_tab()
        self._arm()
        self._presets({**pw.PRESETS, "extra": {}})
        session_dir = self._start_session()
        self.assertTrue(self.session.is_active(),
                        self.session._status_var.get())
        with open(os.path.join(session_dir, "config",
                               "phase3_presets.json"), "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        cued = self.session._manifest.provenance["cued_preset"]
        self.assertEqual((cued["sha256"], cued["used"]), (digest, False))

    def test_an_edit_after_arm_still_blocks_start_under_files(self):
        self._cohort()
        self._arm()
        self._presets({**pw.PRESETS, "extra": {}})
        self._assert_files_changed_refusal("phase3_presets.json")


class FrozenRunTest(_Harness):
    def test_everything_stays_locked_while_paused_in_a_recording(self):
        self._cohort()
        self._use_tab()
        self._arm()
        self._start_session()
        self._untick()
        self.assertEqual(self._box_states(), {"disabled"})
        self.assertEqual(self._unlocked_states(), {"disabled"})

    def test_a_restart_and_a_re_tick_keep_the_runs_values(self):
        """Owner, docs/decisions/0279: inside a recording a Restart or a
        re-tick runs on the values taken at the fresh tick of Arm."""
        p3 = self.phase3
        self._cohort()
        self._use_tab()
        p3._cap_trials_var.set("90")
        self._arm()
        self._start_session()
        run = p3._run
        p3._process_act_item(("cmd", "restart"), p3._act_snapshot)
        self.assertIs(p3._run, run)
        self._untick()
        p3._cap_trials_var.set("50")                    # greyed; set anyway
        p3._enable_var.set(True)
        self.assertIs(p3._run, run)
        self.assertEqual(p3._current_session_cap().max_trials, 90)

    def test_files_reload_outside_a_run_shows_the_new_file(self):
        p3 = self.phase3
        self._cohort()
        self.box = "602"                                 # no preset
        cfg = self._golden()["input_phase3"]
        cfg["session_cap"]["max_trials"] = 80
        self._use_config(cfg)
        self.assertEqual(p3._cap_trials_var.get(), "80")


class SwitchResetTest(_Harness):
    def test_the_switch_goes_back_to_files_on_a_new_rat_and_after_stop(self):
        p3 = self.phase3
        self._cohort()
        p3._sync_probe_tick()
        self._use_tab()
        p3._sync_probe_tick()
        self.assertEqual(p3._settings_from_var.get(), "tab")   # same rat
        self.box = "601"
        p3._sync_probe_tick()
        self.assertEqual(p3._settings_from_var.get(), "files")

        self._use_tab()
        self._arm()
        self._start_session()
        self.session._stop_session()
        self._settle()
        self._untick()
        p3._sync_probe_tick()
        self.assertEqual(p3._settings_from_var.get(), "files")


class ReloadTest(_Harness):
    def test_reload_leaves_the_probe_tick(self):
        """Owner (review): only a new Animal ID or a Stop resets the tick."""
        p3 = self.phase3
        self._cohort()
        for on in (True, False):
            with self.subTest(on=on):
                p3._probe_tick_var.set(on)
                self._use_config(self._golden()["input_phase3"])
                p3._sync_probe_tick()
                self.assertIs(bool(p3._probe_tick_var.get()), on)


class SaveTest(_Harness):
    def test_save_under_files_writes_the_rats_roster_reward_and_preset(self):
        """Decision 9: under Files, Save writes what the boxes show, so a
        roster reward and the preset's values become the defaults (the
        confirm list names them)."""
        import tkinter.messagebox as mb
        p3 = self.phase3
        self._cohort()                                   # 600: c2_tone
        p3._animal_registry = AnimalRegistry([
            {"id": "600", "high_tone_is_left": True, "task_preset": "c2_tone",
             "reward_ul": 70.0}])
        self._liquid_in_the_line("10% sucrose")
        p3._show_in_boxes(p3._next_values(), force=True)
        mb.askokcancel.reset_mock()
        p3._save_settings()
        listed = mb.askokcancel.call_args.args[1]
        self.assertIn("reward.reward_ul", listed)
        self.assertIn("cue.stimulus", listed)
        saved = self._saved()
        self.assertEqual(saved["reward"]["reward_ul"], 70.0)
        self.assertEqual(saved["cue"]["stimulus"], "tone")
        self.assertEqual(saved["session_cap"]["max_trials"], 100)

    def test_save_asks_then_writes_every_box_and_the_reward_unit(self):
        import tkinter.messagebox as mb
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        self._use_tab(side="right")
        p3._reward_by_var.set("ul")
        p3._reward_ul_var.set("70")
        p3._low_hz_var.set("3000")
        before = self._saved()
        with mock.patch.object(mb, "askokcancel", return_value=False) as ask:
            p3._save_settings()
        self.assertTrue(ask.called)
        self.assertIn("sequence.low_tone_hz", ask.call_args.args[1])
        self.assertEqual(self._saved(), before)          # cancelled
        p3._save_settings()                              # setUp answers OK
        saved = self._saved()
        self.assertEqual(saved["reward"]["reward_ul"], 70.0)
        self.assertEqual(saved["sequence"]["low_tone_hz"], 3000)
        self.assertIs(saved["sequence"]["high_tone_is_left"], False)

    def test_save_refuses_without_a_side(self):
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        p3._animal_registry = AnimalRegistry([{"id": "602"}])
        self._use_tab(side="")
        before = self._saved()
        p3._save_settings()
        self.assertIn(NO_SIDE_TEXT, self._error_text())
        self.assertEqual(self._saved(), before)


class FilesRewardOrderTest(_Harness):
    def test_phase3_json_reward_ul_comes_after_the_roster(self):
        """docs/decisions/0279: under Files a roster reward_ul wins, then
        phase3.json's reward_ul, then a daily water target, then pulse_ms."""
        p3 = self.phase3
        self._cohort()
        self.box = "602"
        cfg = self._golden()["input_phase3"]
        cfg["reward"]["reward_ul"] = 70.0
        self._use_config(cfg)
        self._liquid_in_the_line("10% sucrose")
        p3._animal_registry = AnimalRegistry([{"id": "602",
                                               "high_tone_is_left": True}])
        self.assertEqual(p3._resolve_reward_pulse(),
                         (365, session_cap.SOURCE_CONFIG_UL, None))
        p3._animal_registry = AnimalRegistry([
            {"id": "602", "high_tone_is_left": True, "daily_water_ml": 8.0}])
        self.assertEqual(p3._resolve_reward_pulse(),
                         (365, session_cap.SOURCE_CONFIG_UL, 8.0))
        p3._animal_registry = AnimalRegistry([
            {"id": "602", "high_tone_is_left": True, "reward_ul": 60.0}])
        self.assertEqual(p3._resolve_reward_pulse()[1],
                         session_cap.SOURCE_REWARD_UL)


if __name__ == "__main__":
    unittest.main()
