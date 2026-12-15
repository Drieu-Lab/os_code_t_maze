"""Small copied-bundle cases for R6. No live inputs, widgets or current defaults."""

import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_bundle_audit import SID, iso, trial
from tmaze.core.records import parse_commented_csv
from tmaze.core.session import bundle_audit, task_summary
from tmaze.core.session.bundle_audit_inputs import load_inputs


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def historical_run(root, *, restart=False, continued=False):
    """DC11 inputs: two runs in one folder, or the same first trial in two.

    A Restart starts at trial 1 again. A recording resumed at +30 s instead
    carries the first row but only the second pulse is in its own capture.
    """
    sid = "600_20260901_120030" if continued else SID
    folder = root / sid
    for sub in ("task", "serial", "summary"):
        (folder / sub).mkdir(parents=True)
    first, second = trial(1, 10), trial(1 if restart else 2, 40)
    runs = [[first], [second]] if restart else [[first, second] if continued else [first]]
    for n, rows in enumerate(runs):
        suffix = f"_r{n}" if n else ""
        with (folder / "task" / f"phase3_{sid}{suffix}.csv").open(
                "w", newline="", encoding="utf-8") as fh:
            fh.write(f"# session_id={sid}\n")
            writer = csv.DictWriter(fh, fieldnames=list(first))
            writer.writeheader()
            writer.writerows(rows)
    start = 30 if continued else 0
    end = 60 if continued or restart else 30
    write_json(folder / f"session_{sid}.json", {
        "session_id": sid, "animal": "600", "t0": {"iso": iso(start)},
        "t_end": {"iso": iso(end)}, "streams": {
            "phase3_task": f"task/phase3_{sid}{'_r1' if restart else ''}.csv",
            "serial_full": f"serial/serial_{sid}.csv"}})
    capture = "".join(f"{iso(t)},{t*1000},REWARD,2,MANUAL,365\n"
                      for t in (14, 44) if start < t < end)
    (folder / "serial" / f"serial_{sid}.csv").write_text(capture, encoding="utf-8")
    pulses = sum(map(len, runs))
    water = {"ul": 70 * pulses, "pulses": pulses}
    if restart:
        water["earlier_runs"] = {"runs": 1, "pulses": 1, "ul": 70}
    write_json(folder / "summary" / f"session_summary_{sid}.json", {
        "schema_version": 11 if restart else 10, "session_id": sid,
        "cued_task": {"correct": len(runs[-1]), "completed": len(runs[-1])},
        "estimated_water": water, "manual_water": {"pulses": 0},
        "pre_start_trials": int(continued)})
    return folder


class HistoricalInputs(unittest.TestCase):
    def test_restart_keeps_two_distinct_decisions_and_two_pulses(self):
        with tempfile.TemporaryDirectory() as root:
            folder = historical_run(Path(root), restart=True)
            rows = [parse_commented_csv(p.read_text(encoding="utf-8")).rows[0]
                    for p in sorted((folder / "task").glob("*.csv"))]
            self.assertEqual([r["outcome"] for r in rows], ["CORRECT", "CORRECT"])
            self.assertEqual({r["trial_start_iso"] for r in rows}, {iso(10), iso(40)})
            b = load_inputs(folder)
            self.assertEqual(len(b.serial_rows), 2)
            self.assertEqual(b.summary["estimated_water"]["earlier_runs"]["pulses"], 1)

    def test_continued_recording_repeats_a_row_but_not_the_device_echo(self):
        with tempfile.TemporaryDirectory() as root:
            a = load_inputs(historical_run(Path(root)))
            b = load_inputs(historical_run(Path(root), continued=True))
            self.assertEqual(bundle_audit.carried_over(
                b.trial_rows, bundle_audit.audit_bundle(b).t0_s), a.trial_rows)
            self.assertEqual(len(b.trial_rows), 2)
            self.assertEqual([line for _, _, line in a.serial_rows + b.serial_rows],
                             ["14000,REWARD,2,MANUAL,365", "44000,REWARD,2,MANUAL,365"])


class SettingsEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name, "relocated", SID)
        self.cfg = self.folder / "config"
        self.cfg.mkdir(parents=True)
        self.record = self.cfg / "session_settings_used.json"
        self.index = self.cfg / "config_snapshot.json"
        golden = Path(__file__).parent / "fixtures" / "phase3_no_preset_golden.json"
        self.golden = json.loads(golden.read_text(encoding="utf-8"))
        write_json(self.cfg / "phase3.json", self.golden["outputs"]["bundle_phase3"])
        self.rows = self.golden["outputs"]["settings_used"]
        self.header = dict(schema_version=2, session_id=SID, stage="Phase 3",
                           session_mode="phase3", settings_from="files", task_label="cued task")

    def _audit(self, mode="phase3", provenance=None):
        write_json(self.folder / f"session_{SID}.json",
                   {"session_id": SID, "session_mode": mode, "provenance": provenance or {}})
        return bundle_audit.audit_bundle(load_inputs(self.folder))

    def _errors(self, mode="phase3", provenance=None):
        return [i.text for i in self._audit(mode, provenance).issues
                if i.check == "config" and i.severity == bundle_audit.ERROR]

    def _index(self, path, present=True):
        write_json(self.index, {"session_id": SID, "schema_version": 1, "files": [{
            "name": path.name, "filename": path.name if present else None,
            "present": present, "rewritten": True,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if present else None}]})

    def _summary(self, version):
        (self.folder / "summary").mkdir()
        write_json(self.folder / "summary" / f"session_summary_{SID}.json",
                   {"session_id": SID, "schema_version": version})

    def test_legacy_copy_and_both_record_versions_without_current_settings(self):
        write_json(self.cfg / "phase3.json", self.golden["bundle_phase3_before_wp4m8a"])
        self._index(self.cfg / "phase3.json")
        old = task_summary.task_params_from_bundle(self.folder)
        self.assertEqual(old["reward_pulse_ms"], 365)
        self.assertEqual(task_summary.task_params_from_bundle(self.folder, current=True), {})
        self._summary(11)
        self.assertEqual(self._errors(), [])
        for version in (1, 2):
            rows = [dict(r) for r in self.rows]
            if version == 1:
                for row in rows:
                    row.pop("in_effect", None)
                rows = [r for r in rows if r["setting"] != "reward.reward_ul"]
            write_json(self.record, dict(self.header, schema_version=version, settings=rows))
            self._index(self.record)
            self.assertEqual(self._errors(), [])
            self.assertEqual(task_summary.task_params_from_bundle(self.folder), old)
        self.record.unlink()
        self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
        self.assertTrue(self._errors())

    def test_manifest_can_disprove_a_legacy_copy_before_stop(self):
        tab = {"cue_mapping": {"source": "tab"}}
        self.assertTrue(self._errors(provenance=tab))  # even with a plain copy
        write_json(self.cfg / "phase3.json", self.golden["bundle_phase3_before_wp4m8a"])
        self._index(self.cfg / "phase3.json")
        self._summary(11)
        self.assertEqual(self._errors(provenance=self.golden["outputs"]["provenance"]), [])
        self.assertEqual(task_summary.task_params_from_bundle(self.folder)["reward_pulse_ms"], 365)
        for evidence in (tab, {"cued_preset": {"used": False}},
                         {"session_cap": {"max_trials": 93, "max_minutes": 40}},
                         {"reward_policy": {"pulse_ms": 500}},
                         {"cue_mapping": {"high_tone_is_left": False}}):
            with self.subTest(evidence=evidence):
                self.assertTrue(self._errors(provenance=evidence))
                self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})

    def test_modern_summary_excludes_old_looking_copy_even_without_an_index_entry(self):
        write_json(self.cfg / "phase3.json", self.golden["bundle_phase3_before_wp4m8a"])
        self._index(self.cfg / "phase3.json")
        self._summary(14)
        self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
        self.assertTrue(self._errors())

    def test_v13_spans_both_writers_and_does_not_identify_the_copy(self):
        self._summary(13)
        task = self.folder / "task"
        task.mkdir()
        for preset in (True, False):
            with self.subTest(preset=preset):
                old = self.golden["bundle_phase3_before_wp4m8a"]
                old["sequence"]["probe_blocks"]["enabled"] = False
                write_json(self.cfg / "phase3.json", old)
                self._index(self.cfg / "phase3.json")
                prov = dict(self.golden["outputs"]["provenance"])
                header = "# probe_blocks probe_enabled=True probe_block_len=10\n"
                if preset:
                    prov["cued_preset"] = {"name": "noise"}
                    header = "# cue_stimulus cue_stimulus=am_noise cue_am_fast_hz=40 cue_am_slow_hz=4\n"
                (task / f"phase3_{SID}.csv").write_text(header, encoding="utf-8")
                audit = self._audit(provenance=prov)
                self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
                self.assertIn("settings", audit.not_checked)
        # A genuine settings record remains authoritative during the transition.
        write_json(self.record, dict(self.header, settings=self.rows))
        self._index(self.record)
        self.assertEqual(self._errors(), [])
        self.assertEqual(task_summary.task_params_from_bundle(self.folder)["reward_pulse_ms"], 365)

    def test_overrides_outlive_the_switch_and_the_preset_file(self):
        no_box = {"reward.port", "reward.min_interval_ms", "sequence.max_trials",
                  "sequence.block_size", "sequence.max_same_run", "sequence.max_alt_run",
                  "sequence.debias_blocks.signal", "sequence.alternation_blocks.signal",
                  "session_cap.water_at_chance_fraction"}
        for origin in ("files", "tab"):
            with self.subTest(origin=origin):
                rows = []
                for row in self.rows:
                    key = row["setting"]
                    if origin == "tab" and key.startswith("animals."):
                        continue
                    if origin == "tab" and key not in no_box:
                        row = dict(row, source="tab")
                    limits = {"session_cap.max_trials": 93, "session_cap.max_minutes": 40}
                    if key in limits:
                        row = dict(row, value=limits[key],
                                   source="tab" if origin == "tab" else "preset:example")
                    rows.append(row)
                write_json(self.record, dict(self.header, settings_from=origin, settings=rows))
                self._index(self.record)
                self.assertEqual(self._errors(), [])
                cap = task_summary.task_params_from_bundle(self.folder)["session_cap"]
                self.assertEqual((cap["max_trials"], cap["max_minutes"]), (93, 40))
                # Even a well-formed record cannot override a failed fingerprint.
                write_json(self.record, dict(self.header, settings=self.rows))
                self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
                self.assertTrue(self._errors())

    def test_foreign_or_broken_index_does_not_grant_legacy_fallback(self):
        write_json(self.cfg / "phase3.json", self.golden["bundle_phase3_before_wp4m8a"])
        for change in ({"session_id": "another"}, {"files": [None]}, {"files": None}):
            self._index(self.cfg / "phase3.json")
            index = json.loads(self.index.read_text(encoding="utf-8"))
            write_json(self.index, {**index, **change})
            self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
            self.assertTrue(self._errors())

    def test_rewritten_alone_is_not_evidence_of_legacy_values(self):
        self._index(self.cfg / "phase3.json")
        self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
        self.assertIn("settings", self._audit().not_checked)
        self._index(self.record, present=False)
        self.assertTrue(self._errors())

    def test_invalid_records_even_with_matching_fingerprints(self):
        probe = "sequence.probe_blocks.enabled"
        bad_probe = [dict(r, value="false") if r["setting"] == probe else r for r in self.rows]
        for change in ({"session_id": "another"}, {"session_mode": "rules"},
                       {"schema_version": 99}, {"settings_from": "unknown"},
                       {"task_label": "shaping"}, {"settings": []},
                       {"settings": self.rows[:-1]}, {"settings": self.rows[1:]},
                       {"settings": self.rows + self.rows[:1]}, {"settings": bad_probe},
                       {"settings": [None]}, {"settings": [{"setting": "reward.pulse_ms"}]}):
            with self.subTest(change=str(change)[:65]):
                write_json(self.record, {**self.header, "settings": self.rows, **change})
                self._index(self.record)
                self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})
                self.assertTrue(self._errors())
        self.record.write_text("{broken", encoding="utf-8")
        self._index(self.record)
        self.assertTrue(self._errors())

    def test_checked_reward_must_agree_with_the_manifest_even_at_stop(self):
        provenance = self.golden["outputs"]["provenance"]
        for source, width in (("tab", 500), ("tab", 365), ("phase3.json", 500),
                              ("phase3.json", 365), ("animals.json", 500)):
            with self.subTest(source=source, width=width):
                rows = [dict(r, source=source, value=width) if r["setting"] == "reward.pulse_ms"
                        else r for r in self.rows]
                write_json(self.record, dict(self.header, settings=rows))
                self._index(self.record)
                self.assertTrue(self._errors(provenance=provenance))
                self.assertEqual(task_summary.task_params_from_bundle(self.folder, current=True), {})
                self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})

    def test_early_files_record_can_attribute_the_pulse_to_the_tab(self):
        rows = [dict(r) for r in self.rows if r["setting"] != "reward.reward_ul"]
        for row in rows:
            row.pop("in_effect", None)
            if row["setting"] == "reward.pulse_ms":
                row["source"] = "tab"
        write_json(self.record, dict(self.header, schema_version=1, settings=rows))
        self._index(self.record)
        self.assertEqual(self._errors(provenance={"reward_policy": {"pulse_ms": 365,
                                                                   "source": "config"}}), [])
        self.assertEqual(task_summary.task_params_from_bundle(self.folder)["reward_pulse_ms"], 365)

    def test_reward_width_cannot_be_inactive_or_come_from_a_preset(self):
        for change in ({"in_effect": False}, {"source": "preset:example"}):
            rows = [dict(r, **change) if r["setting"] == "reward.pulse_ms" else r
                    for r in self.rows]
            write_json(self.record, dict(self.header, settings=rows))
            self._index(self.record)
            self.assertTrue(self._errors())
            self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})

    def test_free_means_an_explicit_empty_list(self):
        header = dict(self.header, session_mode="free", task_label="free recording", stage="Free")
        self.assertTrue(self._errors("free"))
        write_json(self.record, dict(header, settings=[]))
        self.assertEqual(self._errors("free"), [])
        write_json(self.record, dict(header, settings=self.rows))
        self.assertTrue(self._errors("free"))

    def test_a_profile_label_alone_is_not_a_shaping_record(self):
        write_json(self.record, dict(self.header, session_mode="rules", task_label="shaping",
                                     settings=[{"setting": "rules.active_profile",
                                                "value": "phase1", "source": "tab"}]))
        self._index(self.record)
        self.assertTrue(self._errors("rules"))

    def test_truncated_record_is_not_a_sparse_input_to_prepare(self):
        rows = [r for r in self.rows if r["setting"] != "sequence.debias_blocks.signal"]
        write_json(self.record, dict(self.header, settings=rows))
        self._index(self.record)
        self.assertTrue(self._errors())
        self.assertEqual(task_summary.task_params_from_bundle(self.folder), {})

    def _shaping_record(self, profile="phase1", limit=None, **changes):
        rows = [r for r in self.rows if r["setting"].startswith("animals.")]
        if profile:
            rows.append(dict(setting="rules.active_profile", value=profile, source="tab"))
        for name, value in (limit or {}).items():
            rows.append(dict(setting=f"session_limit.{name}", value=value, source="rules.json"))
        rule = dict(template="well_reward_with_excursion", pulse_ms=300, reward_ul=None,
                    first_reward=True)
        for name, value in {**rule, **changes}.items():
            rows.append(dict(setting=f"rules.well.{name}", value=value, source="rules.json"))
        write_json(self.record, dict(self.header, schema_version=1, session_mode="rules",
                                     task_label="shaping", stage="Phase 1", settings=rows))
        self._index(self.record)

    def test_shaping_ports_and_first_reward_modes(self):
        for port in (0, 1, 2):
            for mode in ("well_arrival", "well_lick"):
                self._shaping_record(port=port, first_reward_on=mode, prime_on="credential")
                self.assertEqual(self._errors("rules"), [])
        for bad in (dict(first_reward_on="credential"), dict(port=42), dict(port=True)):
            with self.subTest(bad=bad):
                self._shaping_record(**bad)
                self.assertTrue(self._errors("rules"))

    def test_shaping_manifest_agrees_with_separately_recorded_values(self):
        limit = dict(max_rewards=4, max_minutes=20)
        reward = dict(rule_id="well", pulse_ms=300, port=2, reward_ul=None)
        manifest = dict(profile="phase1", session_limit=limit, rewards=[reward])
        self._shaping_record(limit=limit, port=2)
        self.assertEqual(self._errors("rules", {"rules": manifest}), [])
        for change in (dict(profile="phase2a"), dict(session_limit=dict(limit, max_rewards=100)),
                       dict(rewards=[]), dict(rewards=[dict(reward, port=1)]),
                       dict(rewards=[dict(reward, reward_ul=70)]),
                       dict(rewards=[dict(reward, pulse_ms=500)])):
            with self.subTest(change=change):
                self.assertTrue(self._errors("rules", {"rules": {**manifest, **change}}))
        self._shaping_record()
        self.assertTrue(self._errors("rules", {"rules": manifest}))
        for profile in ("phase1", None):
            self._shaping_record(profile=profile)
            unlimited = dict(manifest, profile=profile, session_limit=None)
            self.assertEqual(self._errors("rules", {"rules": unlimited}), [])

    def test_old_rules_allow_sparse_fields_but_need_the_armed_width(self):
        self.assertIn("settings", self._audit("rules").not_checked)
        rows = [r for r in self.rows if r["setting"].startswith("animals.")]
        # A count-only limit still records both cells (ADR-0273).
        rows.extend([dict(setting="session_limit.max_rewards", value=50, source="rules.json"),
                     dict(setting="session_limit.max_minutes", value=None, source="rules.json")])
        for key, value in (("template", "well_reward_with_excursion"), ("reward_ul", None),
                           ("pulse_ms", 300)):
            rows.append(dict(setting=f"rules.well.{key}", value=value, source="rules.json"))
        header = dict(self.header, schema_version=1, session_mode="rules", task_label="shaping")
        write_json(self.record, dict(header, settings=rows))
        self.assertEqual(self._errors("rules"), [])
        for key, bad in (("port", [2]), ("credential", None), ("prime_on", False),
                         ("first_reward_max_topups", "bad")):
            with self.subTest(key=key):
                extra = dict(setting=f"rules.well.{key}", value=bad, source="rules.json")
                write_json(self.record, dict(header, settings=rows + [extra]))
                self._index(self.record)
                self.assertTrue(self._errors("rules"))
        write_json(self.record, dict(header, settings=rows[:-1]))
        self._index(self.record)
        self.assertTrue(self._errors("rules"))
