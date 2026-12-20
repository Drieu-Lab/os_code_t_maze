"""WP-DC05b: exercise the future recording contract without switching Start."""

import json
import shutil
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

from tests.assigned_choice import assigned
from tests.test_historical_settings import write_json
from tests.test_session_plan import (
    AM, CUED, GUIDED, HAB, INDEPENDENT, PROBE, SHAPING, TONES, PlanFiles, rows,
)
from tmaze.core.phase3 import phase3_config as p3
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.phase3_task import Phase3Task
from tmaze.core.phase3.trial_sequence import TrialSequence
from tmaze.core.session import (
    bundle_audit, plan_record, session_config, session_registry, session_serial,
    settings_evidence, settings_used, task_summary,
)
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tmaze.core.session.session_plan import Selection
from tmaze.core.session.session_preview import SessionPreview


def trial_log(preview, sid):
    """Real CSV writer, separate trial sequence. No simulated controller needed."""
    values = preview.proposed.values()
    cfg, levels = values["config"], values["levels"]
    seq = TrialSequence(p3.to_trial_config(cfg), seed=preview.schedule.state.seed)
    corrections = {}
    if cfg["cue"]["stimulus"] == "tone":
        for pitch in ("high", "low"):
            level = levels[str(cfg["sequence"][pitch + "_tone_hz"])]
            corrections[pitch + "_cmd_hz"] = level["commanded_hz"]
            corrections[pitch + "_gain_pct"] = level["gain_pct"]
    table = Phase3Log(seq, animal=preview.proposed.selection.animal, session_id=sid,
                      session_start_iso="", stimulus=p3.to_cue_stimulus(cfg),
                      cue_calibration=corrections, noise_gain_pct=levels.get("noise_gain_pct"),
                      high_tone_is_left_source=preview.schedule.state.high_tone_is_left_source,
                      reward_incorrect=cfg["reward"]["reward_incorrect"], max_topups=cfg["reward"]["max_topups"],
                      daily_water_ml=preview.proposed.daily_water_ml,
                      reward_pulse_ms=cfg["reward"]["pulse_ms"], reward_pulse_source="reward_calibration.csv",
                      return_enabled=cfg["cue"]["return_enabled"], session_cap=p3.to_session_cap_config(cfg))
    return seq, table


class PlanRecordTests(PlanFiles):
    def setUp(self):
        super().setUp()
        self.number = 0

    def preview(self, who, edits=None):
        draft = SessionPreview(host=self.host, roster=self.roster, draw_seed=lambda: 42)
        draft.select(assigned(who, self.roster))
        ports = {2: "10% sucrose"}
        shown = draft.refresh(loaded=ports)
        if edits:
            draft.edit(shown, edits)
            shown = draft.refresh(loaded=ports)
        return shown

    def save(self, shown):
        self.number += 1
        selected = shown.proposed.selection
        self.mode = selected.task
        self.sid = f"{selected.animal}_20261215_1100{self.number:02d}"
        self.folder = self.host / "bundles" / self.sid
        self.cfg = self.folder / "config"
        self.record = self.cfg / settings_used.FILE_NAME
        self.index = self.cfg / "config_snapshot.json"
        self.manifest = self.folder / f"session_{self.sid}.json"
        frozen = plan_record.frozen_files(shown, session_id=self.sid, stage="Same display label")
        result = session_config.write_config_snapshot(
            str(self.cfg), session_id=self.sid, host_dir=str(self.host), frozen_files=frozen)
        write_json(self.manifest, dict(session_mode=self.mode, session_id=self.sid, animal=selected.animal))
        if shown.schedule:
            self.trial = self.folder / "task" / f"phase3_{self.sid}.csv"
            self.trial.parent.mkdir()
            _, table = trial_log(shown, self.sid)
            self.trial.write_text(table.render_csv(), encoding="utf-8")
            self.summary = self.folder / "summary" / f"session_summary_{self.sid}.json"
            self.summary.parent.mkdir()
            write_json(self.summary, dict(session_id=self.sid, session_mode=self.mode,
                                          seed=shown.schedule.state.seed, schema_version=14,
                                          tones=task_summary.tones_from_snapshot(shown.schedule.state)))
        return result

    def evidence(self):
        return settings_evidence.read_evidence(
            self.folder, self.mode, settings_evidence.read_snapshot(self.folder))

    def errors(self):
        report = bundle_audit.audit_bundle(load_inputs(self.folder))
        return [i.text for i in report.issues if i.check == "config" and i.severity == bundle_audit.ERROR]

    def reindex(self, path):
        index = json.loads(self.index.read_bytes())
        entry = next(f for f in index["files"] if f["name"] == path.name)
        entry.update(sha256=sha256(path.read_bytes()).hexdigest(), bytes=path.stat().st_size)
        write_json(self.index, index)

    def reject(self, record):
        write_json(self.record, record)
        self.reindex(self.record)  # simulate a writer mistake, not just a damaged file
        with self.assertRaises(ValueError):
            self.evidence()
        self.assertTrue(self.errors())
        if self.mode == "phase3":
            self.assertIsNone(task_summary.phase3_settings(self.folder, current=True))

    def test_five_pilots_and_legacy_inputs_survive_relocation_without_host_or_roster(self):
        choices = [CUED, Selection("601", "phase3"), SHAPING, HAB, GUIDED, INDEPENDENT, AM, TONES,
                   Selection("601", "phase3", TONES.phase), Selection("600", "rules", "phase2b")]
        for who in choices:
            with self.subTest(who=who):
                shown = self.preview(who)
                self.save(shown)
                moved = self.host / "relocated" / self.sid
                moved.parent.mkdir(exist_ok=True)
                shutil.move(self.folder, moved)
                self.folder = moved
                with patch("tmaze.core.session.session_plan._read", side_effect=AssertionError):
                    evidence = self.evidence()
                    self.assertEqual(self.errors(), [])
                record = evidence.plan
                self.assertEqual(record["schema_version"], 3)
                self.assertEqual(record["procedure"], shown.proposed.procedure)
                self.assertEqual(record["settings"], shown.proposed.values()["settings"])
                self.assertEqual(record["edits"], {})
                self.assertEqual(record["loaded"], {"2": "10% sucrose"})
                self.assertEqual(record["animal_inputs"]["id"], who.animal)
                self.assertFalse((moved / "config" / "animals.json").exists())
                for name, data in shown.proposed.inputs:
                    self.assertEqual((moved / "config" / name).read_bytes(), data)
                    self.assertEqual(record["input_sha256"][name], sha256(data).hexdigest())
                if who.task == "rules":
                    self.assertIsNone(record["initial_schedule"])
                    self.assertEqual(evidence.effective["rules"]["active_profile"], who.phase)
                else:
                    self.assertEqual(len(record["initial_schedule"]["trials"]), 200)
                    self.assertEqual(task_summary.task_params_from_bundle(moved)["reward_pulse_ms"], 365)
                    self.assertEqual(evidence.effective["sequence"]["high_tone_is_left"], who.animal == "600")
                if who in (CUED, AM):
                    cue = evidence.effective["cue"]
                    self.assertEqual((cue["am_slow_hz"], cue["am_fast_hz"]), (2, 32))

    def test_guidance_and_comparison_window_are_not_labels_limits_or_current_defaults(self):
        edits = {"rules.guided_choice.reward_ul": 50, "session_limit.max_minutes": 30}
        first = self.preview(GUIDED, edits)
        raw = self.read("rules.json")
        raw["profiles"][GUIDED.phase]["guidance"].update(benchmark_earned=90, benchmark_minutes=40)
        self.write("rules.json", raw)
        second = self.preview(GUIDED)
        for shown, count, minutes, width in ((first, 105, 45, 275), (second, 90, 40, 365)):
            self.save(shown)
            evidence = self.evidence()
            guidance = evidence.plan["guidance"]
            self.assertEqual((guidance["benchmark_earned"], guidance["benchmark_minutes"]), (count, minutes))
            self.assertEqual(guidance["return_arms"], "may_block")
            self.assertEqual(evidence.plan["edits"], edits if shown is first else {})
            self.assertEqual(evidence.effective["rules"]["guided_choice"]["pulse_ms"], width)
            self.assertEqual(self.errors(), [])
        self.save(self.preview(INDEPENDENT))
        self.assertEqual(self.evidence().plan["guidance"]["return_arms"], "unblocked")
        self.save(self.preview(HAB))
        self.assertEqual(self.evidence().plan["guidance"]["training_days"], 2)
        self.assertIsNone(self.evidence().effective["session_limit"]["max_rewards"])

    def test_original_bytes_win_even_when_the_host_changes_before_saving(self):
        shown = self.preview(AM, {PROBE + "enabled": False, "session_cap.max_minutes": 45})
        for name, _ in shown.proposed.inputs:
            (self.host / name).write_bytes(b"later revision")
        self.roster.unlink()
        self.save(shown)
        e = self.evidence()
        self.assertEqual(self.errors(), [])
        self.assertEqual(e.plan["initial_schedule"]["probe_draws"], [])
        self.assertFalse(e.plan["initial_schedule"]["probe_enabled"])
        self.assertEqual(e.plan["levels"], {"noise_gain_pct": 46})
        settings = rows(e.plan["settings"])
        self.assertEqual(settings[PROBE + "enabled"]["source"], "session")
        self.assertFalse(settings[PROBE + "windows"]["in_effect"])
        self.assertEqual(settings["reward.pulse_ms"]["source"], "reward_calibration.csv")
        self.assertEqual(task_summary.task_params_from_bundle(self.folder, current=True)["session_cap"]["max_minutes"], 45)

    def test_no_disk_substitution_after_a_failed_frozen_write(self):
        shown = self.preview(AM)
        original = session_config._atomic_bytes
        for failed in ("reward_calibration.csv", "phase3_presets.json", settings_used.FILE_NAME):
            def fail(path, data):
                if path.endswith(failed):
                    raise OSError("simulated failure")
                original(path, data)

            with self.subTest(failed=failed), patch.object(session_config, "_atomic_bytes", fail):
                result = self.save(shown)
                self.assertIn(failed, result["missing"])
                self.assertFalse((self.cfg / failed).exists())
                self.assertTrue(self.errors())
                self.assertIsNone(task_summary.phase3_settings(self.folder, current=True))

    def test_missing_or_reindexed_substitutions_are_not_the_prepared_inputs(self):
        shown = self.preview(TONES)
        for name, data in shown.proposed.inputs:
            with self.subTest(name=name):
                self.save(shown)
                path = self.cfg / name
                path.unlink()
                self.assertTrue(self.errors())
                path.write_bytes(data + b"\n")  # still parses and gives the same calibration
                self.reindex(path)
                self.assertTrue(self.errors())
                self.assertIsNone(task_summary.phase3_settings(self.folder, current=True))
        self.save(shown)
        self.index.unlink()
        self.assertTrue(self.errors())

    def test_contradictory_settings_sources_edits_and_inactive_fields(self):
        self.save(self.preview(AM, {"session_cap.max_trials": 93}))
        saved = self.evidence().plan
        for key, patch_row in (("sequence.high_tone_is_left", {"in_effect": False}),
                               ("cue.stimulus", {"in_effect": False}),
                               ("reward.pulse_ms", {"source": "phase3.json"}),
                               ("session_cap.max_trials", {"value": 120}),
                               ("sequence.probe_blocks.enabled", {"value": 1})):
            record = json.loads(self.record.read_bytes())
            record["settings"] = [dict(r, **patch_row) if r["setting"] == key else r for r in saved["settings"]]
            self.reject(record)
        for changes in (dict(settings=saved["settings"][:-1]), dict(edits={}), dict(levels={}),
                        dict(procedure=TONES.phase), dict(loaded={"2": "water"}),
                        dict(session_id="foreign"), dict(session_mode="rules"), dict(input_sha256={})):
            self.reject(dict(saved, **changes))
        self.save(self.preview(GUIDED))
        saved = self.evidence().plan
        self.reject(dict(saved, guidance=None))
        self.reject(dict(saved, guidance=dict(saved["guidance"], benchmark_minutes=30)))
        self.reject(dict(saved, procedure=INDEPENDENT.phase))

    def test_probe_adaptation_is_not_a_change_to_the_initial_schedule(self):
        shown = self.preview(AM, {PROBE + "windows": [[2, 2]]})
        self.save(shown)
        original = self.evidence().plan["initial_schedule"]
        self.assertEqual(original["probe_draws"], [2])
        seq, log = trial_log(shown, self.sid)
        task = Phase3Task(seq, p3.to_phase3_config(shown.proposed.values()["config"]))
        for i in range(4):
            seq.commit(i)
            side = ("left", "right")[seq.correct_arm(i)]
            task.update(SimpleNamespace(valid=True, trial_trip=True, choice_committed=side))
            task.update(SimpleNamespace(valid=True, loop_closed=side))
        self.assertEqual(seq.probe_fired_trials, (2,))
        log.refresh_provisional(4)
        self.assertTrue(any(r.choice_cue != before["choice_cue"]
                            for r, before in zip(log.snapshot(4, armed=True).rows, original["trials"])))
        self.trial.write_text(log.render_csv(), encoding="utf-8")
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.evidence().plan["initial_schedule"], original)

    def test_compare_fixed_rows_and_schedule_controls_but_allow_extension(self):
        original = self.preview(CUED)
        cfg = self.read("phase3.json")
        cfg["sequence"]["block_size"] = 10
        self.write("phase3.json", cfg)
        small = self.preview(CUED)
        self.save(small)
        self.assertEqual(self.errors(), [])
        _, other = trial_log(original, self.sid)
        self.trial.write_text(other.render_csv(), encoding="utf-8")
        self.assertTrue(any("block_size" in s for s in self.errors()))
        self.assertTrue(any("initial trials" in s for s in self.errors()))
        seq, table = trial_log(small, self.sid)
        seq.extend(20)
        table.extend_to(seq)
        self.trial.write_text(table.render_csv(), encoding="utf-8")
        self.assertEqual(self.errors(), [])

    def test_both_corrective_headers_and_summary_are_checked_independently(self):
        both = self.preview(CUED, {"sequence.debias_blocks.enabled": True,
                                   "sequence.alternation_blocks.enabled": True})
        self.save(both)
        clean = self.trial.read_text(encoding="utf-8")
        self.assertEqual(self.errors(), [])
        for section in ("debias_blocks", "alternation_blocks"):
            key = f"# {section} window="
            self.assertIn(key, clean)
            self.trial.write_text(clean.replace(key, key + "9"), encoding="utf-8")
            self.assertTrue(any(section in s for s in self.errors()))
        _, other = trial_log(self.preview(CUED), self.sid)
        self.trial.write_text(other.render_csv(), encoding="utf-8")
        self.assertTrue(self.errors())
        self.trial.write_text(clean, encoding="utf-8")
        params = task_summary.task_params_from_bundle(self.folder)
        summary = json.loads(self.summary.read_bytes())
        for key, value in (("generator", "balanced"), ("require_up_stem", True),
                           ("min_confidence", .8), ("max_alt_run", 5),
                           ("debias_blocks", {"enabled": False}),
                           ("alternation_blocks", {"enabled": False})):
            write_json(self.summary, dict(summary, task_params={**params, key: value}))
            self.assertTrue(any(key in s for s in self.errors()))

    def test_dummy_mapping_is_explicit_and_replayable_only_for_isolated_dummy(self):
        for key in (AM.phase, TONES.phase):
            draft = SessionPreview(host=self.host, roster=self.roster, dry_run=True)
            draft.select(Selection("000", "phase3", key))
            with self.assertRaises(ValueError):
                draft.refresh(loaded={2: "10% sucrose"})
            for side in (False, True):
                draft.select(Selection("000", "phase3", key, side))
                shown = draft.refresh(loaded={2: "10% sucrose"})
                self.save(shown)
                self.assertEqual(self.errors(), [])
                self.assertIs(self.evidence().plan["animal_inputs"]["dry_run_side"], side)
                self.assertIs(shown.schedule.state.high_tone_is_left, side)
            draft.select(Selection("600", "phase3", key, False))
            with self.assertRaises(ValueError):
                draft.refresh(loaded={2: "10% sucrose"})

    def test_named_variant_is_independent_but_keeps_all_pilot_checks(self):
        file = "phase3_presets.json"
        data = self.read(file)
        presets = data["presets"]
        variant = json.loads(json.dumps(presets[AM.phase]))
        variant["pilot_type"] = AM.phase
        variant["session_cap"]["max_minutes"] = 30
        presets["short"] = variant
        self.write(file, data)
        self.animals[0]["task_preset"] = "short"
        self.animals[1]["task_preset"] = AM.phase
        self.save_roster()
        self.save(self.preview(CUED, {"sequence.probe_blocks.enabled": False}))
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.evidence().plan["procedure"], "short")
        self.assertEqual(self.evidence().effective["session_cap"]["max_minutes"], 30)
        other = self.preview(Selection("601", "phase3"))
        self.assertEqual(other.proposed.values()["config"]["session_cap"]["max_minutes"], 60)
        self.assertTrue(other.schedule.state.probe_enabled)
        for edit in ({"reward.reward_incorrect": True}, {"cue.stimulus": "tone"}):
            with self.assertRaises(ValueError):
                self.preview(CUED, edit)
        variant["pilot_type"] = "unknown"
        self.write(file, data)
        with self.assertRaises(ValueError):
            self.preview(CUED)

    def test_mismatched_schedule_header_and_summary_seed(self):
        # A pre-ADR-0326 pilot must still audit against its own 24 Hz, not today's 2 Hz.
        presets = self.read("phase3_presets.json")
        presets["presets"][AM.phase]["cue"]["am_slow_hz"] = 24.0
        self.write("phase3_presets.json", presets)
        self.save(self.preview(AM))
        saved = self.evidence().plan
        initial = saved["initial_schedule"]
        for change in (dict(seed=43), dict(probe_draws=[79]), dict(probe_enabled=False),
                       dict(trials=initial["trials"][:-1]), dict(trials=list(reversed(initial["trials"])))):
            self.reject(dict(saved, initial_schedule=dict(initial, **change)))
        self.save(self.preview(AM))
        text = self.trial.read_text(encoding="utf-8")
        for before, after in (("seed=42", "seed=43"), ("probe_start_trials=78", "probe_start_trials=79"),
                              ("cue_am_slow_hz=24", "cue_am_slow_hz=2"), ("cue_am_gain_pct=46", "cue_am_gain_pct=0"),
                              ("high_tone_is_left=True", "high_tone_is_left=False")):
            self.assertIn(before, text)
            self.trial.write_text(text.replace(before, after), encoding="utf-8")
            self.assertTrue(self.errors(), before)
        self.trial.write_text(text, encoding="utf-8")
        self.assertEqual(self.errors(), [])
        summary = json.loads(self.summary.read_bytes())
        write_json(self.summary, dict(summary, seed=43))
        self.assertTrue(any("seed" in message for message in self.errors()))
        summary["tones"]["am_slow_hz"] = 2
        write_json(self.summary, summary)
        self.assertTrue(any("cues" in message for message in self.errors()))

    def test_interrupted_recording_does_not_fall_back_to_its_input_file(self):
        self.save(self.preview(AM))
        self.summary.unlink()
        manifest = json.loads(self.manifest.read_bytes())
        stamp = self.evidence().plan["input_sha256"]["phase3_presets.json"]
        write_json(self.manifest, dict(manifest, provenance={
            "reward_policy": dict(pulse_ms=365, reward_ul=70, daily_water_ml=8, source="reward_calibration.csv"),
            "cue_mapping": dict(high_tone_is_left=True, source="animals.json"),
            "cued_preset": dict(name=AM.phase, file="phase3_presets.json", sha256=stamp),
        }))
        self.assertEqual(self.errors(), [])
        self.record.unlink()
        self.assertTrue(self.errors())
        self.index.unlink()
        self.assertTrue(self.errors())
        self.assertIsNone(task_summary.phase3_settings(self.folder, current=False))

    def test_canonical_id_survives_alias_lookup_and_header_spaces(self):
        for name in ("A.600", "Rat 600", "A_600"):
            self.animals[0].update(id=name, aliases=["cage7"])
            self.save_roster()
            for who in (GUIDED, AM):
                shown = self.preview(Selection("cage7", who.task, who.phase))
                self.save(shown)
                self.assertEqual(self.evidence().plan["animal_inputs"]["id"], name)
                serial = self.folder / "serial" / session_serial.capture_filename(self.sid)
                serial.parent.mkdir()
                serial.write_text(f"# session_id={self.sid}\n", encoding="utf-8")
                self.assertEqual(self.errors(), [])
                self.assertEqual(bundle_audit.check_identity(load_inputs(self.folder), self.sid), [])
                serial.write_text(f"# session_id=Other {self.sid}\n", encoding="utf-8")
                self.assertTrue(bundle_audit.check_identity(load_inputs(self.folder), self.sid))
                with self.assertRaises(ValueError):
                    plan_record.frozen_files(shown, session_id="cage7_20261215_110000", stage="")

    def test_registry_and_audit_reject_conflicting_liquids(self):
        for who in (GUIDED, AM):
            self.save(self.preview(who))
            meta = self.cfg / "session_meta.json"
            summary = self.folder / "summary" / f"session_summary_{self.sid}.json"
            summary.parent.mkdir(exist_ok=True)
            base = json.loads(summary.read_bytes()) if summary.exists() else {}
            for field, liquid, conflict in (("reward_type", "10% sucrose", False),
                                            ("reward_type", "water", True),
                                            ("reward_type", "sucrose", True),
                                            ("reward_liquid", "water", True)):
                with self.subTest(task=who.task, field=field, liquid=liquid):
                    write_json(meta, dict(session_mode=who.task, reward_type=(
                        liquid if field == "reward_type" else "10% sucrose")))
                    write_json(summary, dict(base, reward_liquid=(
                        liquid if field == "reward_liquid" else "sucrose_10pct")))
                    self.assertEqual(bool(self.errors()), conflict, self.errors())
                    row, _ = session_registry.bundle_row(str(self.folder))
                    self.assertEqual(row["reward_type"], None if conflict else "sucrose_10pct")

    def test_cued_header_and_summary_reward_and_limits(self):
        self.save(self.preview(CUED, {"reward.reward_incorrect": True, "reward.max_topups": 2,
                                      "session_cap.max_trials": 93, "session_cap.max_minutes": 40}))
        text = self.trial.read_text(encoding="utf-8")
        self.assertEqual(self.errors(), [])
        for before, after in (("reward_incorrect=True", "reward_incorrect=False"),
                              ("max_topups=2", "max_topups=0"), ("daily_water_ml=8", "daily_water_ml=")):
            self.assertIn(before, text)
            self.trial.write_text(text.replace(before, after), encoding="utf-8")
            self.assertTrue(self.errors(), before)
        self.trial.write_text(text, encoding="utf-8")
        params = task_summary.task_params_from_bundle(self.folder)
        summary = dict(json.loads(self.summary.read_bytes()), task_params=params,
                       session_cap=dict(max_trials=93, max_minutes=40, enabled=True, fired=False),
                       water_target=dict(daily_water_ml=8), reward_port="center", animal="600")
        write_json(self.summary, summary)
        self.assertEqual(self.errors(), [])
        for changes in (dict(session_cap={"max_trials": 120}), dict(task_params={"session_cap": {"max_minutes": 60}}),
                        dict(task_params={"reward_pulse_ms": 300}), dict(task_params={"max_topups": 0}),
                        dict(task_params={"reward_incorrect": False}), dict(water_target={"daily_water_ml": 9}),
                        dict(reward_port="right"), dict(animal="601")):
            write_json(self.summary, dict(summary, **changes))
            self.assertTrue(self.errors(), changes)

    def test_shaping_reward_provenance_and_summary_limit(self):
        self.save(self.preview(GUIDED))
        cfg = self.evidence().effective
        manifest = json.loads(self.manifest.read_bytes())
        reward = dict(rule_id="guided_choice", animal="600", liquid=cfg["protocol"]["reward_liquid"],
                      source="reward_calibration.csv", port=2, pulse_ms=365, reward_ul=70)
        for change in ({}, dict(animal="601"), dict(liquid="water"), dict(source="animals.json")):
            provenance = {"rules": {"rewards": [dict(reward, **change)]}}
            write_json(self.manifest, dict(manifest, provenance=provenance))
            self.assertEqual(bool(self.errors()), bool(change), change)
        write_json(self.manifest, manifest)
        path = self.folder / "summary" / f"session_summary_{self.sid}.json"
        path.parent.mkdir()
        write_json(path, dict(session_limit=cfg["session_limit"]))
        self.assertEqual(self.errors(), [])
        write_json(path, dict(session_limit=dict(max_minutes=15)))
        self.assertTrue(self.errors())

    def test_manifest_is_independent_evidence_for_both_tasks(self):
        for who, provenance in ((GUIDED, {"rules": {"profile": INDEPENDENT.phase}}),
                                (AM, {"reward_policy": {"pulse_ms": 300}}),
                                (AM, {"reward_policy": {"source": "animals.json"}}),
                                (AM, {"cue_mapping": {"source": "phase3.json"}}),
                                (AM, {"cued_preset": {"name": TONES.phase}})):
            self.save(self.preview(who))
            manifest = json.loads(self.manifest.read_bytes())
            write_json(self.manifest, dict(manifest, provenance=provenance))
            self.assertTrue(self.errors())
