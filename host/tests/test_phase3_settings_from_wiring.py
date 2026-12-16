"""One cued preview replaces the two Files/Tab paths (ADR-0294).

Run from host/: python -m unittest tests.test_phase3_settings_from_wiring
"""
import json
from pathlib import Path
from unittest.mock import patch

from tests import test_phase3_presets_wiring as pw
from tests.test_session_phase3_wiring import SessionPhase3WiringTest as _W
from tmaze.core.session import bundle_audit, bundle_audit_inputs
from tmaze.core.reward import valve_liquids
from tmaze.paths import host_dir


class _Harness(pw._Harness):
    _run_correct_trial = _W._run_correct_trial
    _run_full_trial = _W._run_full_trial

    def setUp(self):
        super().setUp()
        self._cohort()
        self.p = self.phase3

    def _read(self, name="phase3.json"):
        return json.loads((self.host / name).read_bytes())

    def _refused(self, words):
        self._prepare()
        self.session._start_session()
        self.assertFalse(self.session.is_active())
        self.assertIsNone(self.p._prepared)
        self.assertFalse(self.p._act_snapshot.gate_open)
        self.assertIn(words, self._error_text())

    def _pilot(self, key="pilot_auditory_am"):
        data = json.loads((host_dir() / "phase3_presets.json").read_bytes())
        self._presets({**pw.PRESETS, **data["presets"]})
        self.p._procedure_var.set(key)
        self.assertTrue(self.p._preview.current, self.p._preset_var.get())


del _W


class PreviewTest(_Harness):
    def test_explicit_procedure_and_dummy_side_do_not_follow_animal_changes(self):
        p = self.p
        p._procedure_var.set("c2_noise")
        self._select("601")
        self._select("600")
        self.assertEqual(p._procedure_var.get(), "")
        self.assertEqual(p._preview.current.usual.procedure, "c2_tone")
        self._select("000")
        p._dummy_side_var.set("left")
        self._pilot("pilot_auditory_tones")
        self._select("601")
        self.assertEqual(p._preview.current.usual.procedure, "c2_noise")
        self.assertFalse(p._current_trial_config().high_tone_is_left)
        self._select("000")
        self.assertEqual(p._dummy_side_var.get(), "")

    def test_edit_and_arm_locks(self):
        p = self.p
        self.assertTrue(all(w.instate(["disabled"]) for w in p._tab_widgets))
        self.assertFalse(p._probe_tick_box.instate(["disabled"]))
        p._edit_session()
        self.assertTrue(all(w.instate(["!disabled"]) for w in p._tab_widgets))
        self._prepare()
        self._start_session()
        self.assertTrue(self.session.is_active(), self._error_text())
        self._assert_locked()

    def _assert_locked(self):
        p = self.p
        p._sync_settings_locks()
        for w in (*p._tab_widgets, *p._panel._buttons, p._save_btn, p._edit_shared_btn,
                  p._procedure_box, p._new_btn, p._reload_btn, p._probe_tick_box):
            self.assertTrue(w.instate(["disabled"]), w)

    def test_a_stray_restart_command_and_paused_retick_keep_every_setting_locked(self):
        p = self.p
        p._edit_session()
        p._cap_trials_var.set("90")
        self._prepare()
        self._start_at(0)
        run = p._run
        p._process_act_item(("cmd", "restart"), p._act_snapshot)
        self.assertIs(p._run, run)
        self.phase3._refresh_preview()
        self._assert_locked()
        p._cap_trials_var.set("50")
        self._prepare()
        self.assertIs(p._run, run)
        self.assertEqual(p._current_session_cap().max_trials, 90)

    def test_open_edit_without_changes_keeps_exact_proposal(self):
        p = self.p
        self._select("602")
        cfg = self._read()
        cfg["reward"]["reward_ul"] = 67.123456
        self._use_config(cfg)
        shown = p._preview.current
        p._edit_session()
        self.assertEqual(float(p._reward_ul_var.get()), 67.123456)
        self._prepare()
        self._start_session()
        self.assertIs(p._prepared, shown)
        self.assertEqual(p._act_snapshot.seed, shown.schedule.state.seed)
        self.assertEqual(p._act_snapshot.reward_pulse_ms,
                         shown.proposed.values()["config"]["reward"]["pulse_ms"])

    def test_preset_side_is_not_a_session_override(self):
        self._select("601")
        p = self.p
        p._edit_session()
        self.assertEqual((p._stimulus_var.get(), p._am_fast_var.get(), p._side_var.get()),
                         ("am_noise", "40", "right"))
        self.assertEqual(p._side_source_var.get(), "(from animals.json)")
        p._dummy_side_var.set("left")
        self._prepare()
        self._start_session()
        self.assertFalse(p._act_snapshot.trial_config.high_tone_is_left)

    def test_edit_undo_reset_and_new_sequence(self):
        p = self.p
        shown = p._preview.current
        self.assertIs(p.ribbon_state(), shown.schedule.state)
        self.assertIsNone(p.published_state())
        self.assertEqual(p._seq_list.size(), shown.schedule.state.total)
        p._edit_session()
        p._cap_trials_var.set("90")
        self._tick_probe(False)
        self.assertEqual(p._panel.table.set("session_cap.max_trials", "usual"), "100")
        self.assertEqual(p._panel.table.set("session_cap.max_trials", "session"), "90")
        p._panel.table.focus("session_cap.max_trials")
        p._panel._buttons[1].invoke()
        self.assertEqual(p._cap_trials_var.get(), "100")
        self.assertFalse(p._probe_tick_var.get())
        self.assertEqual(p._current_seed(), shown.schedule.state.seed)
        p._reset_edits()
        self.assertTrue(p._probe_tick_var.get())
        self.assertEqual(p._preview.current.proposed, shown.usual)
        p._new_btn.invoke()
        self.assertNotEqual(p._current_seed(), shown.schedule.state.seed)
        self.assertEqual(p._current_seed(), p.ribbon_state().seed)

    def test_id_away_and_back_discards_even_unpolled_changes(self):
        p = self.p
        p._edit_session()
        p._cap_trials_var.set("90")
        self._select("601")
        self._select("600")
        self._prepare()
        self._start_session()
        self.assertEqual(p._prepared.proposed.values()["edits"], {})
        self.assertEqual(p._current_session_cap().max_trials, 100)

    def test_procedure_away_and_back_and_task_switch(self):
        p = self.p
        for switch in ("procedure", "task"):
            self._tick_probe(False)
            if switch == "procedure":
                p._procedure_var.set("c2_noise")
                p._procedure_var.set("")
            else:
                self.assertTrue(p.release_for_switch())
            self.assertTrue(p._probe_tick_var.get())
            self.assertEqual(p._preview.current.proposed.values()["edits"], {})

    def test_reload_keeps_session_probe_but_takes_new_usual_limit(self):
        self._select("602")
        self._tick_probe(False)
        cfg = self._read()
        cfg["session_cap"]["max_trials"] = 80
        self._use_config(cfg)
        self.assertEqual(self.p._cap_trials_var.get(), "80")
        self.assertFalse(self.p._probe_tick_var.get())

    def test_edits_and_unchanged_sources_are_recorded_separately(self):
        p = self.p
        p._edit_session()
        p._am_fast_var.set("48")
        p._probe_windows_var.set("10-30, 50-70")
        p._cap_trials_var.set("90")
        self._prepare()
        folder = self._start_at(0)
        used = self._used(folder)
        self.assertEqual(used["cue.am_fast_hz"], (48.0, "session"))
        self.assertEqual(used["sequence.probe_blocks.windows"], ([[10, 30], [50, 70]], "session"))
        self.assertEqual(used["session_cap.max_trials"], (90, "session"))
        self.assertEqual(used["sequence.high_tone_is_left"], (True, "animals.json"))
        self.assertEqual(used["cue.stimulus"], ("tone", "preset:c2_tone"))
        self.assertEqual(self.session._manifest.provenance["cued_preset"]["name"], "c2_tone")
        self.assertTrue((Path(folder) / "config" / "phase3_presets.json").exists())

    def test_used_preset_still_guarded_after_a_session_edit(self):
        self._tick_probe(False)
        self._prepare()
        self._presets({**pw.PRESETS, "extra": {}})
        self._assert_files_changed_refusal("phase3_presets.json")

    def test_untouched_preset_also_guarded(self):
        self._prepare()
        self._presets({**pw.PRESETS, "extra": {}})
        self._assert_files_changed_refusal("phase3_presets.json")


class RefusalTest(_Harness):
    def test_missing_base_is_reported_even_before_an_animal_is_selected(self):
        from tmaze.core import config_problems
        self._select("")
        path = self.host / "phase3.json"
        data = path.read_bytes()
        path.unlink()
        self.p._reload_settings()
        self.assertIn("missing", config_problems.get(path.name).error)
        path.write_bytes(data)
        self.p._reload_settings()
        self.assertIsNone(config_problems.get(path.name))

    def test_tone_without_calibration(self):
        self.p._edit_session()
        self.p._high_hz_var.set("12345")
        self._refused("12345")

    def test_all_active_tones_must_remain_ordered_on_both_mappings(self):
        p = self.p
        self._pilot("pilot_auditory_tones")
        cfg = self._read()
        cfg["cue"]["stimulus"] = "tone"
        cfg["sequence"].update(high_tone_hz=8000, low_tone_hz=4000)
        self._use_config(cfg)
        path = self.host / "cue_calibration.json"
        original = path.read_bytes()
        reversed_cal = dict(json.loads(original), commanded_hz={"8000": 4100, "4000": 8100})
        self._roster_file([dict(id=a, high_tone_is_left=a == "600") for a in ("600", "601")])
        for animal in ("600", "601"):
            self._select(animal)
            for key in ("", "c2_tone", "pilot_auditory_tones"):
                with self.subTest(animal=animal, procedure=key):
                    path.write_bytes(original)
                    p._procedure_var.set(key)
                    self._prepare()
                    self.assertFalse(p.start_checks().problem, self._error_text())
                    self.assertEqual(p._current_trial_config().high_tone_is_left, animal == "600")
                    self.phase3._refresh_preview()
                    p._edit_session()
                    p._high_hz_var.set("4000")
                    p._low_hz_var.set("8000")
                    self._refused("higher")
                    p._reset_edits()
                    path.write_text(json.dumps(reversed_cal))
                    self._refused("higher")
                    p._procedure_var.set("c2_noise")
                    self._prepare()  # tone calibration is inactive for AM
                    self.assertFalse(p.start_checks().problem, self._error_text())
                    self.phase3._refresh_preview()

    def test_am_requires_supported_board(self):
        self._select("601")
        self.p._fw_proto = None
        self._refused("board reports unknown")
        self.p._fw_proto = 10
        self._refused("AM noise needs firmware protocol")

    def test_limit_must_fit(self):
        self.p._edit_session()
        self.p._cap_trials_var.set("100000")
        self._refused("schedule length")

    def test_no_measured_curve(self):
        cfg = self._read()
        cfg["reward_liquid"] = "water"
        self._use_config(cfg)
        self.session.reward_declaration().set(valve_liquids.default_grid("water"))
        self._refused("water")

    def test_non_numeric_minutes_do_not_run_previous_good_settings(self):
        self.p._edit_session()
        for text in ("nan", "inf", ""):
            self.p._cap_minutes_var.set(text)
            self._refused("is not a number")
            self.assertIsNone(self.p.ribbon_state())
        self.p._cap_minutes_var.set("35")
        self._prepare()
        self.assertEqual(self.p._current_session_cap().max_minutes, 35)

    def test_no_real_side_cannot_be_filled_from_dummy(self):
        self._roster_file([{"id": "600", "task_preset": "c2_tone"}])
        self.p._dummy_side_var.set("right")
        self._refused("cue side")

    def test_zero_volume(self):
        self.p._edit_session()
        self.p._reward_ul_var.set("0")
        self._refused("positive reward_ul")

    def test_conflict_instead_of_legacy_reward_precedence(self):
        self._roster_file([{"id": "600", "reward_ul": 60}])
        self._refused("Roster reward differs")

    def test_dry_run_requires_own_side_and_rejects_roster_collision(self):
        self._pilot()
        self._select("000")
        self.p._procedure_var.set("pilot_auditory_am")
        self._refused("cue side")
        self.p._dummy_side_var.set("right")
        self._prepare()
        self.assertEqual(self.p.resolved_cue_mapping(), dict(high_tone_is_left=False, source="dry_run"))
        self.phase3._refresh_preview()
        self._roster_file([{"id": "600", "aliases": ["000"]}])
        self._refused("conflicts")


class SharedTest(_Harness):
    def test_shared_save_refuses_reversed_tone_pair(self):
        self.p._edit_shared()
        self.p._high_hz_var.set("4000")
        self.p._low_hz_var.set("8000")
        self.p._save_settings()
        self.assertIn("higher", self._error_text())
        self.assertFalse(self.askokcancel.called)
        self.assertEqual(self._read("phase3_presets.json")["presets"], pw.PRESETS)

    def test_separate_confirmation_names_assignments_never_copies_session(self):
        p = self.p
        self._roster_file([{"id": i, "task_preset": "c2_tone", "high_tone_is_left": i == "600",
                            "daily_water_ml": 8} for i in ("600", "601")])
        self._poll()
        before = self._read()
        p._edit_session()
        p._reward_ul_var.set("60")
        self._tick_probe(False)
        p._save_settings()
        self.assertFalse(self.askokcancel.called)
        p._edit_shared()
        self.assertEqual(p._reward_ul_var.get(), "70")
        self.assertTrue(p._probe_tick_var.get())
        p._cap_trials_var.set("93")
        with patch("tkinter.messagebox.askokcancel", return_value=False):
            p._save_settings()
        self.assertEqual(self._read("phase3_presets.json")["presets"], pw.PRESETS)
        p._save_settings()
        listed = self.askokcancel.call_args.args[1]
        for text in ("600", "601", "session_cap.max_trials", "100", "93"):
            self.assertIn(text, listed)
        self.assertNotIn("reward.reward_ul", listed)
        self.assertEqual(self._read(), before)
        self.assertEqual(p._current_session_cap().max_trials, 93)
        self.assertEqual(p._resolve_reward_pulse()[2], 8)
        self.assertNotEqual(p._resolve_reward_pulse()[0], 365)
        self._select("601")
        self.assertEqual(p._current_session_cap().max_trials, 93)
        self.assertEqual(p._resolve_reward_pulse(), (365, "reward_calibration.csv", 8))
        self.assertTrue(p._probe_tick_var.get())

    def test_stale_base_refused_reload_control_preserves_disk_edit(self):
        self._select("602")
        p = self.p
        p._edit_shared()
        p._cap_trials_var.set("93")
        cfg = self._read()
        cfg["sequence"]["block_size"] = 10
        (self.host / "phase3.json").write_text(json.dumps(cfg))
        p._save_settings()
        self.assertFalse(self.askokcancel.called)
        self.assertEqual(self._read(), cfg)
        p._reload_settings()
        p._edit_shared()
        p._cap_trials_var.set("93")
        p._save_settings()
        self.assertEqual(self._read()["sequence"]["block_size"], 10)
        self.assertEqual(self._read()["session_cap"]["max_trials"], 93)

    def test_edit_during_confirmation_blocks_save(self):
        p = self.p
        p._edit_shared()
        p._cap_trials_var.set("93")
        newer = {**pw.PRESETS, "another": {}}
        self.askokcancel.side_effect = lambda *_: self._presets(newer) or True
        p._save_settings()
        self.assertIn("changed", self._error_text())
        self.assertEqual(self._read("phase3_presets.json")["presets"], newer)

    def test_editor_cannot_arm_or_save_an_invalid_change(self):
        self.p._edit_shared()
        self.p._cap_trials_var.set("9999")
        self._refused("shared")
        self.p._save_settings()
        self.assertFalse(self.askokcancel.called)
        self.assertEqual(self._read("phase3_presets.json")["presets"], pw.PRESETS)

    def test_named_one_animal_variant_and_one_session_exception(self):
        p = self.p
        self._pilot()
        presets = self._read("phase3_presets.json")["presets"]
        key = "pilot_auditory_am"
        presets["short"] = dict(presets[key], label="Short", pilot_type=key,
                                session_cap=dict(presets[key]["session_cap"], max_minutes=30))
        self._presets(presets)
        self._roster_file([dict(id="600", high_tone_is_left=True, task_preset="short"),
                           dict(id="601", high_tone_is_left=False, task_preset=key)])
        p._procedure_var.set("")
        self.assertEqual(p._current_session_cap().max_minutes, 30)
        self._tick_probe(False)
        self._prepare()
        folder = self._start_at(1)
        self.assertEqual(self._bundle_settings_used(folder)["procedure"], "short")
        self.session._stop_session()
        self.assertTrue(p._probe_tick_var.get())
        self.assertEqual(p._current_session_cap().max_minutes, 30)
        self._select("601")
        self.assertTrue(p._probe_tick_var.get())
        self.assertEqual(p._current_session_cap().max_minutes, 60)


class ConnectedPilotTest(_Harness):
    def test_zero_gain_blocks_each_active_cue_but_not_the_other_procedure(self):
        path = self.host / "cue_calibration.json"
        original = path.read_bytes()
        for mute in ("4000", "8000", "am"):
            cal = json.loads(original)
            if mute == "am":
                cal["noise_gain_pct"] = 0
            else:
                cal["gain_pct"][mute] = 0
            path.write_text(json.dumps(cal))
            self._presets(json.loads((host_dir() / "phase3_presets.json").read_bytes())["presets"])
            active = "pilot_auditory_am" if mute == "am" else "pilot_auditory_tones"
            other = "pilot_auditory_tones" if mute == "am" else "pilot_auditory_am"
            self.p._procedure_var.set(active)
            self._refused("muted")
            self.p._procedure_var.set(other)
            self._prepare()
            self.assertFalse(self.p.start_checks().problem, self._error_text())
            self.phase3._refresh_preview()

    def test_dummy_bench_record_preserves_explicit_mapping(self):
        self._select("000")
        self.p._dummy_side_var.set("left")
        self._pilot("pilot_auditory_tones")
        # Bench writes beside the normal root. Keep both inside this test.
        self.session._recordings_root = str(Path(self.recordings) / "normal")
        self.session._bench_var.set(True)
        self._prepare()
        folder = self._start_at(1)
        self.assertEqual(Path(folder).parent, Path(self.recordings) / "bench_tests")
        record = self._bundle_settings_used(folder)
        self.assertIs(record["animal_inputs"]["dry_run_side"], True)
        self.assertEqual(self._used(folder)["sequence.high_tone_is_left"], (True, "dry_run"))
        self.session._stop_session()
        self.assertEqual(bundle_audit.check_config(bundle_audit_inputs.load_inputs(folder),
                                                   Path(folder).name), [])

    def test_incorrect_then_probe_trigger_then_ten_further_omissions(self):
        self._pilot()
        p = self.p
        p._edit_session()
        p._probe_windows_var.set("1-1")
        commands = []
        p._send = lambda cmd: commands.append(cmd) or True
        self._prepare()
        self._start_session()
        self._run_full_trial("right" if p._seq.correct_arm(0) == 0 else "left")
        self.assertEqual(p._incorrect, 1)
        for _ in range(11):
            self._run_correct_trial()
        self.assertEqual(p._seq.probe_fired_trials, (2,))
        self.assertEqual(p._probe_done, 10)
        self.assertFalse(any(c.startswith("R21,") for c in commands))
        self._run_correct_trial(return_home=False)
        self.assertEqual(commands.count("R21,365"), 1)

    def _exercise(self, key, left):
        self._pilot(key)
        p = self.p
        self._roster_file([dict(id="600", high_tone_is_left=left, daily_water_ml=8)])
        self._poll()
        p._edit_session()
        p._reward_ul_var.set("60")
        self._poll()
        preview = p._preview.current
        values = preview.proposed.values()
        commands = []
        p._send = lambda cmd: commands.append(cmd) or True
        self._prepare()
        folder = self._start_at(2)
        self.assertIs(p._prepared, preview)
        self._run_correct_trial(return_home=False)
        cue, = [c for c in commands if c.startswith("CUE_ON,CHOICE,")]
        high = p._seq.choice_cue(0) == "HIGH"
        if key == "pilot_auditory_am":
            self.assertEqual(cue, f"CUE_ON,CHOICE,{32 if high else 24},46,AM")
        else:
            tone = values["levels"]["8000" if high else "4000"]
            self.assertEqual(cue, f"CUE_ON,CHOICE,{tone['commanded_hz']},{tone['gain_pct']}")
        width = values["config"]["reward"]["pulse_ms"]
        self.assertNotEqual(width, 365)
        self.assertEqual([c for c in commands if c.startswith("R21,")], [f"R21,{width}"])
        self.assertEqual(p._correct, 1)
        self.session._stop_session()
        record = self._bundle_settings_used(folder)
        self.assertEqual(record["initial_schedule"]["seed"], preview.schedule.state.seed)
        self.assertEqual(record["levels"], values["levels"])
        self.assertEqual(record["settings"], values["settings"])
        self.assertEqual(record["animal_inputs"]["daily_water_ml"], 8)
        self.assertEqual(record["animal_inputs"]["high_tone_is_left"], left)
        self.assertEqual(p._resolve_reward_pulse()[0], 365)
        issues = bundle_audit.check_config(bundle_audit_inputs.load_inputs(Path(folder)),
                                           Path(folder).name)
        self.assertEqual(issues, [])

    def test_tones_high_left(self):
        self._exercise("pilot_auditory_tones", True)

    def test_tones_high_right(self):
        self._exercise("pilot_auditory_tones", False)

    def test_am_fast_left(self):
        self._exercise("pilot_auditory_am", True)

    def test_am_fast_right(self):
        self._exercise("pilot_auditory_am", False)
