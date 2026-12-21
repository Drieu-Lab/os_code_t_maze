"""
test_session_registry.py - join-fixture tests for the session-registry core.

The registry is where "coordinated records" actually happens - it joins each
bundle's summary + animal_state + session_meta + notes into one row (and folds
the daily table for older bundles). These tests build a few synthetic bundles on
a temp recordings root and assert the join, the graceful-degradation blanks, the
four provenance-labelled water channels, and the per-tag tallies (wide + tidy).
See docs/decisions/0081. Pure stdlib; no hardware/Tk.

Run from host/:  python -m unittest test_session_registry
"""

from __future__ import annotations

import csv
import io
import json
import os
import tempfile
import unittest

from tmaze.core.records import daily_log
from tmaze.core.session import session_registry


def _make_bundle(root: str, session_id: str, *, summary=None,
                 animal_state=None, session_meta=None, notes_lines=None,
                 manifest=None):
    """Write a synthetic bundle under ``root`` with the given (optional) files.

    Always writes the manifest so :func:`session_registry.is_bundle` sees it
    (``manifest`` adds keys to it); each of summary / animal_state /
    session_meta / notes is written only when provided, so a test can exercise
    a bundle that lacks one."""
    bundle = os.path.join(root, session_id)
    os.makedirs(os.path.join(bundle, "summary"), exist_ok=True)
    os.makedirs(os.path.join(bundle, "config"), exist_ok=True)
    # Manifest (bundle marker).
    with open(os.path.join(bundle, f"session_{session_id}.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"session_id": session_id, **(manifest or {})}, fh)
    if summary is not None:
        with open(os.path.join(bundle, "summary",
                               f"session_summary_{session_id}.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(summary, fh)
    if animal_state is not None:
        with open(os.path.join(bundle, "config", "animal_state.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(animal_state, fh)
    if session_meta is not None:
        with open(os.path.join(bundle, "config", "session_meta.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(session_meta, fh)
    if notes_lines is not None:
        with open(os.path.join(bundle, "summary", f"notes_{session_id}.jsonl"),
                  "w", encoding="utf-8") as fh:
            for obj in notes_lines:
                fh.write(json.dumps(obj) + "\n")
    return bundle


def _summary(animal="600", **over):
    s = {
        "session_id": "x", "animal": animal, "seed": 123,
        "tones": {"high_tone_is_left": True, "high_tone_hz": 8000,
                  "low_tone_hz": 2000},
        "t0": {"iso": "2026-08-06T12:00:00.000", "wall": 1000.0},
        "duration_s": 123.0,
        "cued_task": {"total": 40, "completed": 30, "correct": 24,
                      "incorrect": 6, "accuracy_cum": 0.8,
                      "high_accuracy": 0.9, "low_accuracy": 0.7,
                      "reward_rate": 0.8, "lr_bias": [0.55, 0.45]},
        "estimated_water": {"ul": 1500.0, "pulses": 30},
        "manual_water": {"ul": 120.0, "pulses": 2},
        "locomotion": {"total_choices": 64, "stem_choices": 18,
                       "nonstem_choices": 46, "compliance_cum": 0.28},
    }
    s.update(over)
    return s


def _row_by_id(rows, session_id):
    for r in rows:
        if r["session_id"] == session_id:
            return r
    raise KeyError(session_id)


class TestJoinPrefersBundleState(unittest.TestCase):
    def test_full_bundle_row(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(
                root, "600_20260806_120000",
                summary=_summary(),
                animal_state={"animal": "600", "date": "2026-08-06",
                              "source": "daily_table",
                              "pre_session_weight_g": 330, "baseline_g": 348,
                              "pct_baseline": 0.9483, "last_water_on": "5:30pm",
                              "last_water_off": "6pm"},
                session_meta={"trainer": "Celine", "stage": "Phase 3",
                              "stage_source": "auto", "reward_type": "sucrose"},
                notes_lines=[
                    {"id": 0, "iso": "t", "text": "", "tag": "lift-backs",
                     "count": 1},
                    {"id": 1, "iso": "t", "text": "", "tag": "lift-backs",
                     "count": 1},
                    {"id": 2, "iso": "t", "text": "hi", "tag": None,
                     "count": 1}])
            rows, tag_rows = session_registry.build(root)
            self.assertEqual(len(rows), 1)
            r = rows[0]
            # Identity + husbandry from the bundle's frozen state.
            self.assertEqual(r["animal"], "600")
            self.assertEqual(r["date"], "2026-08-06")
            self.assertEqual(r["husbandry_source"], "daily_table")
            self.assertEqual(r["weight_g"], 330)
            self.assertEqual(r["pct_baseline"], 0.9483)
            # Behaviour verbatim from the summary (not recomputed).
            self.assertEqual(r["accuracy_cum"], 0.8)
            self.assertEqual(r["high_accuracy"], 0.9)
            self.assertEqual(r["side_bias_left"], 0.55)
            self.assertEqual(r["side_bias_right"], 0.45)
            # WS8 mapping: total_choices -> total_excursions, compliance_cum ->
            # stem_compliance.
            self.assertEqual(r["total_excursions"], 64)
            self.assertEqual(r["nonstem_choices"], 46)
            self.assertEqual(r["stem_compliance"], 0.28)
            # Metadata.
            self.assertEqual(r["trainer"], "Celine")
            self.assertEqual(r["reward_type"], "sucrose")

    def test_four_water_channels_separate(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(
                root, "600_20260806_120000", summary=_summary(),
                animal_state={"animal": "600", "date": "2026-08-06",
                              "source": "daily_table", "last_water_on": "5:30pm",
                              "last_water_off": "6pm"})
            # supp_water comes from the daily table (post-session), joined here.
            daily = daily_log.DailyLog([
                {"animal_id": "600", "date": "2026-08-06", "weight_g": "330",
                 "baseline_g": "348", "pct_baseline": "0.9483",
                 "water_on": "5:30pm", "water_off": "6pm", "bottle_water_ml": "",
                 "supp_water": "2 min", "notes": "",
                 "supp_water_ml": "2.5", "supp_access_min": "2"}])
            rows, _ = session_registry.build(root, daily=daily)
            r = rows[0]
            self.assertEqual(r["task_reward_ml"], 1.5)      # 1500 uL
            self.assertEqual(r["manual_reward_ml"], 0.12)   # 120 uL
            self.assertEqual(r["supp_water"], "2 min")      # legacy text kept
            # The v4 split cells ride along as their own columns (ADR-0160).
            self.assertEqual(r["supp_water_ml"], "2.5")
            self.assertEqual(r["supp_access_min"], "2")
            self.assertIn("supp_water_ml", session_registry.REGISTRY_COLUMNS)
            self.assertEqual(session_registry.SCHEMA_VERSION, 10)
            self.assertEqual(r["water_on"], "5:30pm")
            self.assertEqual(r["water_off"], "6pm")


_AM = {"high_tone_is_left": True, "high_tone_hz": 8000, "low_tone_hz": 4000,
       "cue_stimulus": "am_noise", "am_fast_hz": 32.0, "am_slow_hz": 2.0}
_TONE = {"high_tone_is_left": False, "high_tone_hz": 8000,
         "low_tone_hz": 4000, "cue_stimulus": "tone"}


class TestCueSet(unittest.TestCase):
    """docs/decisions/0283: one cue_set word per session, described once in
    the lookup table; no column per cue type."""

    def _rows(self, *tones_list):
        with tempfile.TemporaryDirectory() as root:
            for n, tones in enumerate(tones_list):
                _make_bundle(root, f"600_2026080{n + 1}_120000",
                             summary=_summary(tones=tones))
            rows, _ = session_registry.build(root)
        return rows

    def test_columns(self):
        cols = list(session_registry.REGISTRY_COLUMNS)
        self.assertEqual(cols[cols.index("seed") + 1:cols.index("seed") + 3],
                         ["cue_set", "high_tone_is_left"])
        for gone in ("high_tone_hz", "low_tone_hz", "cue_stimulus",
                     "am_fast_hz", "am_slow_hz"):
            self.assertNotIn(gone, cols)

    def test_words_come_from_the_values(self):
        am, tone = self._rows(_AM, _TONE)
        self.assertEqual(am["cue_set"], "am_noise_32_2")
        self.assertIs(am["high_tone_is_left"], True)
        self.assertEqual(tone["cue_set"], "tone_8000_4000")
        self.assertIs(tone["high_tone_is_left"], False)
        self.assertEqual(
            session_registry.cue_set_of(dict(_AM, am_fast_hz=12.5))[0],
            "am_noise_12.5_2")

    def test_summary_before_am_noise_played_tones(self):
        (row,) = self._rows({"high_tone_is_left": True, "high_tone_hz": 8000,
                             "low_tone_hz": 2000})
        self.assertEqual(row["cue_set"], "tone_8000_2000")

    def test_no_cue_recorded_leaves_it_blank(self):
        for tones in ({}, {"cue_stimulus": "am_noise", "am_fast_hz": 32.0},
                      dict(_AM, cue_stimulus="click")):
            self.assertIsNone(session_registry.cue_set_of(tones), msg=tones)
        (row,) = self._rows({})
        self.assertIsNone(row["cue_set"])

    def test_lookup_table_lists_each_set_once(self):
        rows = self._rows(_AM, _TONE, _AM)
        self.assertEqual(session_registry.cue_set_rows(rows), [
            ("am_noise_32_2", "HIGH", "am_noise", "rate_hz", 32.0),
            ("am_noise_32_2", "LOW", "am_noise", "rate_hz", 2.0),
            ("tone_8000_4000", "HIGH", "tone", "tone_hz", 8000.0),
            ("tone_8000_4000", "LOW", "tone", "tone_hz", 4000.0)])
        text = session_registry.render_cue_sets_csv(
            session_registry.cue_set_rows(rows))
        self.assertTrue(text.startswith(
            f"# schema_version={session_registry.SCHEMA_VERSION}\n"))
        self.assertIn("\ncue_set,cue,stimulus,parameter,value\n", text)
        self.assertIn("\nam_noise_32_2,HIGH,am_noise,rate_hz,32\n", text)

    def test_registry_csv_holds_the_word_only(self):
        rows = self._rows(_AM)
        text = session_registry.render_registry_csv(rows, tag_names=[])
        body = [ln for ln in text.splitlines() if not ln.startswith("#")]
        r = next(csv.DictReader(io.StringIO("\n".join(body))))
        self.assertEqual(r["cue_set"], "am_noise_32_2")
        self.assertNotIn("_cue_set", r)


class TestRigNotes(unittest.TestCase):
    """docs/decisions/0235: rig-wide notes join by period overlap."""

    def _log(self):
        from tmaze.core.records.rig_log import RigLog
        log = RigLog()
        self.drip = log.add("left port drips", category="bug", operator="RJ",
                            created_iso="2026-08-06T11:00:00")
        self.bedding = log.add("new bedding", category="environment",
                               operator="CD", created_iso="2026-08-06T09:00:00",
                               animals=["601"])
        self.later = log.add("speaker loose", category="rig_hardware",
                             operator="CD", created_iso="2026-08-06T12:30:00")
        return log

    def test_notes_in_effect_during_the_session(self):
        # Session 600 runs 12:00:00 .. 12:02:03 (duration 123 s).
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root, rig_notes=self._log())
            r = rows[0]
            self.assertEqual(r["rig_notes_n"], 1)       # bedding is 601-only;
            self.assertEqual(r["rig_bugs_n"], 1)        # speaker starts later
            self.assertEqual(r["rig_note_ids"], self.drip.id)
            text = session_registry.render_registry_csv(rows)
            header = list(csv.reader(io.StringIO(text.split("\n", 1)[1])))[0]
            self.assertLess(header.index("rig_note_ids"), header.index("bundle"))

    def test_resolved_before_the_session_does_not_count(self):
        log = self._log()
        log.resolve(self.drip.id, resolved_iso="2026-08-06T11:30:00",
                    resolved_by="RJ")
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            r = session_registry.build(root, rig_notes=log)[0][0]
            self.assertEqual((r["rig_notes_n"], r["rig_bugs_n"],
                              r["rig_note_ids"]), (0, 0, ""))

    def test_blank_without_a_log_and_zero_without_a_start(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            _make_bundle(root, "601_20260806_130000")          # no summary
            rows, _ = session_registry.build(root)
            self.assertIsNone(rows[0]["rig_notes_n"])
            rows, _ = session_registry.build(root, rig_notes=self._log())
            no_start = _row_by_id(rows, "601_20260806_130000")
            self.assertEqual(no_start["rig_notes_n"], 0)


class TestDailyTableFallback(unittest.TestCase):
    def test_join_by_date_when_no_animal_state(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "601_20260806_090000",
                         summary=_summary(animal="601"))  # no animal_state
            daily = daily_log.DailyLog([
                {"animal_id": "601", "date": "2026-08-06", "weight_g": "300",
                 "baseline_g": "320", "pct_baseline": "0.9375",
                 "water_on": "4pm", "water_off": "5pm", "bottle_water_ml": "",
                 "supp_water": "1 min", "notes": ""}])
            rows, _ = session_registry.build(root, daily=daily)
            r = rows[0]
            self.assertEqual(r["husbandry_source"], "daily_table_join")
            self.assertEqual(r["weight_g"], "300")
            self.assertEqual(r["water_on"], "4pm")
            self.assertEqual(r["supp_water"], "1 min")
            self.assertIsNone(r["supp_water_ml"])   # unsplit legacy: blank


class TestGracefulDegradation(unittest.TestCase):
    def test_missing_everything_leaves_blanks(self):
        with tempfile.TemporaryDirectory() as root:
            # Only a manifest - no summary/state/meta/notes, and no daily table.
            _make_bundle(root, "602_20260806_100000")
            rows, tag_rows = session_registry.build(root)
            self.assertEqual(len(rows), 1)
            r = rows[0]
            # Identity still recovered from the folder name.
            self.assertEqual(r["animal"], "602")
            self.assertEqual(r["date"], "2026-08-06")
            self.assertEqual(r["husbandry_source"], "none")
            self.assertIsNone(r["weight_g"])
            self.assertIsNone(r["accuracy_cum"])
            self.assertIsNone(r["task_reward_ml"])
            # No sync/ artifact -> host-t0, blank residual (docs/decisions/0188).
            self.assertEqual(r["sync_method"], session_registry.SYNC_HOST_T0)
            self.assertIsNone(r["sync_residual_ms"])
            self.assertEqual(tag_rows, [])

    def test_non_bundle_dirs_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "not_a_bundle"))
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root)
            self.assertEqual([r["session_id"] for r in rows],
                             ["600_20260806_120000"])


def _write_clock_fit(bundle: str, sid: str, doc: dict) -> None:
    """Drop a ``sync/clock_fit_<id>.json`` into an existing bundle (docs/decisions/0188)."""
    os.makedirs(os.path.join(bundle, "sync"), exist_ok=True)
    with open(os.path.join(bundle, "sync", f"clock_fit_{sid}.json"), "w",
              encoding="utf-8") as fh:
        json.dump(doc, fh)


class TestSyncColumns(unittest.TestCase):
    """The v4 sync columns read the bundle's clock-fit artifact, not the manifest
    (docs/decisions/0188): a usable OK fit is led-fit + its MAD; an unusable fit
    is failed; no artifact is host-t0."""

    def test_good_fit_is_led_fit_with_residual(self):
        with tempfile.TemporaryDirectory() as root:
            sid = "600_20260903_120000"
            b = _make_bundle(root, sid, summary=_summary())
            _write_clock_fit(b, sid, {"verdict": "ok",
                                      "fit": {"rate": 1e6,
                                              "residual_ms": {"mad_ms": 9.4}}})
            r = _row_by_id(session_registry.build(root)[0], sid)
            self.assertEqual(r["sync_method"], session_registry.SYNC_LED_FIT)
            self.assertEqual(r["sync_residual_ms"], 9.4)

    def test_unusable_fit_is_failed_blank_residual(self):
        with tempfile.TemporaryDirectory() as root:
            sid = "601_20260903_120000"
            b = _make_bundle(root, sid, summary=_summary(animal="601"))
            # fiducials were seen but the fit didn't take (null fit / bad verdict).
            _write_clock_fit(b, sid, {"verdict": "too_few_events", "fit": None})
            r = _row_by_id(session_registry.build(root)[0], sid)
            self.assertEqual(r["sync_method"], session_registry.SYNC_FAILED)
            self.assertIsNone(r["sync_residual_ms"])

    def test_ok_verdict_but_null_fit_is_failed(self):
        with tempfile.TemporaryDirectory() as root:
            sid = "602_20260903_120000"
            b = _make_bundle(root, sid, summary=_summary(animal="602"))
            _write_clock_fit(b, sid, {"verdict": "ok", "fit": None})
            r = _row_by_id(session_registry.build(root)[0], sid)
            self.assertEqual(r["sync_method"], session_registry.SYNC_FAILED)


class TestTagOutputs(unittest.TestCase):
    def test_tidy_and_wide_tags(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(
                root, "600_20260806_120000", summary=_summary(),
                notes_lines=[
                    {"id": 0, "iso": "t", "text": "", "tag": "lift-backs",
                     "count": 1},
                    {"id": 1, "iso": "t", "text": "", "tag": "lift-backs",
                     "count": 1},
                    {"id": 2, "iso": "t", "text": "", "tag": "non-stem",
                     "count": 1}])
            rows, tag_rows = session_registry.build(root)
            # Tidy long rows: one per (session, tag) with summed counts.
            self.assertIn(("600_20260806_120000", "lift-backs", 2), tag_rows)
            self.assertIn(("600_20260806_120000", "non-stem", 1), tag_rows)
            # Wide projection uses the CURRENT vocabulary; a session without a
            # vocab tag gets 0, and a vocab tag not present is a 0 column.
            text = session_registry.render_registry_csv(
                rows, tag_names=["lift-backs", "non-stem", "unused"])
            body = [ln for ln in text.splitlines() if not ln.startswith("#")]
            reader = csv.DictReader(io.StringIO("\n".join(body)))
            r = next(reader)
            self.assertEqual(r["tag_lift-backs"], "2")
            self.assertEqual(r["tag_non-stem"], "1")
            self.assertEqual(r["tag_unused"], "0")

    def test_registry_csv_has_schema_comment_and_header(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root)
            text = session_registry.render_registry_csv(rows, tag_names=[])
            self.assertTrue(text.startswith(
                f"# schema_version={session_registry.SCHEMA_VERSION}\n"))
            header = text.splitlines()[1]
            self.assertTrue(header.startswith("session_id,animal,date,"))


class TestSchemaV2Provenance(unittest.TestCase):
    """Schema v2 (ADR-0157): a self-describing header, root-relative bundle
    paths + a root column, and the shrink check."""

    def test_bundle_is_root_relative_with_root_column(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root)
            r = rows[0]
            self.assertEqual(r["bundle"], "600_20260806_120000")
            self.assertEqual(r["root"], os.path.abspath(root))
            # And the helper re-joins them to the folder that exists on disk.
            self.assertTrue(os.path.isdir(session_registry.bundle_path(r)))
            self.assertEqual(
                session_registry.bundle_path(r),
                os.path.normpath(os.path.join(root, "600_20260806_120000")))

    def test_root_column_records_which_root_won(self):
        with tempfile.TemporaryDirectory() as tmp:
            primary = os.path.join(tmp, "rig")
            archive = os.path.join(tmp, "archive")
            os.makedirs(primary)
            os.makedirs(archive)
            _make_bundle(primary, "600_20260201_120000")
            _make_bundle(archive, "600_20260101_120000")
            _make_bundle(archive, "600_20260201_120000")   # duplicate id
            rows, _ = session_registry.build([primary, archive])
            by_id = {r["session_id"]: r for r in rows}
            self.assertEqual(by_id["600_20260201_120000"]["root"],
                             os.path.abspath(primary))   # first root wins
            self.assertEqual(by_id["600_20260101_120000"]["root"],
                             os.path.abspath(archive))

    def test_unreadable_first_copy_cannot_override_a_readable_bench_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            primary = os.path.join(tmp, "primary")
            archive = os.path.join(tmp, "archive")
            sid = "600_20260201_120000"
            folder = _make_bundle(primary, sid)
            with open(os.path.join(folder, f"session_{sid}.json"), "w") as f:
                f.write("{")
            _make_bundle(archive, sid, manifest={"test": True})
            self.assertEqual(session_registry.build([primary, archive]), ([], []))
            # Raw discovery still finds the damaged copy for inspection.
            self.assertIn(folder, session_registry.scan(primary))

    def test_bundle_path_understands_v1_absolute_rows(self):
        # A v1 registry stored the absolute path in `bundle` and had no root.
        v1 = {"bundle": r"C:\rec\600_20260807_164732"}
        self.assertEqual(session_registry.bundle_path(v1),
                         r"C:\rec\600_20260807_164732")
        # An absolute bundle beats a stray root; blanks give "".
        self.assertEqual(session_registry.bundle_path(
            {"bundle": r"C:\rec\x", "root": r"D:\other"}), r"C:\rec\x")
        self.assertEqual(session_registry.bundle_path({}), "")
        self.assertEqual(session_registry.bundle_path({"root": "C:\\r"}), "")

    def test_meta_header_round_trips(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root)
            meta = session_registry.BuildMeta(
                built_at="2026-09-11T10:00:00", code_commit="abc1234",
                roots=[root, r"Z:\Ravi\phase3_recordings"],
                inputs={"daily_log": "deadbeef", "note_tags": "absent",
                        "session_ignore": "cafe"})
            text = session_registry.render_registry_csv(rows, tag_names=[],
                                                        meta=meta)
            lines = text.splitlines()
            self.assertEqual(lines[0],
                             f"# schema_version={session_registry.SCHEMA_VERSION}")
            self.assertEqual(lines[1], "# built_at=2026-09-11T10:00:00")
            self.assertEqual(lines[2], "# code_commit=abc1234")
            self.assertTrue(lines[3].startswith("# roots=["))
            self.assertEqual(lines[4], "# daily_log_sha=deadbeef")
            self.assertEqual(lines[5], "# note_tags_sha=absent")
            self.assertEqual(lines[6], "# session_ignore_sha=cafe")
            self.assertTrue(lines[7].startswith("session_id,"))
            # Parses back (roots as a real list, Windows backslashes intact).
            version, back = session_registry.registry_meta(text)
            self.assertEqual(version, session_registry.SCHEMA_VERSION)
            self.assertEqual(back, meta)
            # The data rows still read normally past the extra comment lines.
            self.assertEqual(session_registry.registry_ids(text),
                             ["600_20260806_120000"])

    def test_meta_defaults_and_tolerant_parse(self):
        meta = session_registry.BuildMeta()
        lines = meta.comment_lines()
        self.assertEqual(lines, ["# built_at=", "# code_commit=unknown",
                                 "# roots=[]"])
        # Unknown keys, malformed roots and a v1 file (no meta) are harmless.
        back = session_registry.BuildMeta.from_comments(
            ["# schema_version=1", "# roots=not json", "# who=cares",
             "# daily_log_sha=1234"])
        self.assertEqual(back.roots, [])
        self.assertEqual(back.code_commit, "unknown")
        self.assertEqual(back.inputs, {"daily_log": "1234"})
        self.assertEqual(session_registry.registry_meta("")[0], None)
        self.assertEqual(session_registry.registry_ids(""), [])

    def test_shrink_check(self):
        rep = session_registry.shrink_check(
            ["a", "b", "c"], ["b", "c", "d"])
        self.assertEqual(rep.vanished, ["a"])
        self.assertEqual(rep.added, ["d"])
        self.assertFalse(rep.ok)
        # Growth / identical sets are fine; blanks are ignored.
        self.assertTrue(session_registry.shrink_check(
            ["a", ""], ["a", "b", " "]).ok)
        self.assertTrue(session_registry.shrink_check([], ["a"]).ok)
        self.assertTrue(session_registry.shrink_check(["a"], ["a"]).ok)
        # An empty new scan against a populated previous build: everything
        # vanished (the "drive not mounted" case).
        rep = session_registry.shrink_check(["a", "b"], [])
        self.assertEqual(rep.vanished, ["a", "b"])

    def test_unindexed_sessions(self):
        # On disk: a, b, c, junk. Indexed: a. Ignored: junk -> b, c to add.
        self.assertEqual(
            session_registry.unindexed_sessions(
                ["a", "b", "c", "junk"], ["a"], ignore={"junk"}),
            ["b", "c"])
        self.assertEqual(session_registry.unindexed_sessions(
            ["a"], ["a", "gone"]), [])          # a vanished id is NOT "unindexed"
        self.assertEqual(session_registry.unindexed_sessions([], []), [])


class TestIgnoreList(unittest.TestCase):
    """Non-real sessions in the ignore-list are skipped without a trace (ADR-0097)."""

    def test_ignored_bundles_skipped(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            _make_bundle(root, "000_20260727_132752", summary=_summary(),
                         notes_lines=[{"id": 0, "iso": "t", "text": "",
                                       "tag": "lift-backs", "count": 1}])
            rows, tag_rows = session_registry.build(
                root, ignore={"000_20260727_132752"})
            self.assertEqual([r["session_id"] for r in rows],
                             ["600_20260806_120000"])
            # The ignored session contributes no tag rows either (its only tag
            # was on the skipped bundle; the kept bundle has no notes).
            self.assertEqual(tag_rows, [])

    def test_empty_ignore_keeps_all(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root, ignore=None)
            self.assertEqual(len(rows), 1)


class TestSessionLabels(unittest.TestCase):
    """Registry v6 session-label columns (docs/decisions/0244)."""

    def test_columns_follow_rig_notes(self):
        cols = list(session_registry.REGISTRY_COLUMNS)
        i = cols.index("rig_note_ids")
        self.assertEqual(cols[i + 1:i + 5],
                         ["session_mode", "epoch", "session_group", "test"])
        self.assertEqual(cols[-2:], ["bundle", "root"])

    def test_cohort1_bundle_reads_phase3_task(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary(),
                         session_meta={"trainer": "RJ", "schema_version": 1})
            r = session_registry.build(root)[0][0]
            self.assertEqual(r["session_mode"], "phase3")
            self.assertEqual(r["epoch"], "task")
            self.assertIsNone(r["session_group"])
            self.assertIs(r["test"], False)

    def test_labels_from_manifest_and_meta(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20261210_090000",
                         manifest={"session_mode": "passive",
                                   "epoch": "pre_sleep",
                                   "session_group": "600_20261210"})
            _make_bundle(root, "601_20261210_090000",
                         session_meta={"session_mode": "rules", "epoch": "task",
                                       "session_group": "601_20261210"})
            rows, _ = session_registry.build(root)
            a = _row_by_id(rows, "600_20261210_090000")
            self.assertEqual((a["session_mode"], a["epoch"], a["session_group"]),
                             ("passive", "pre_sleep", "600_20261210"))
            b = _row_by_id(rows, "601_20261210_090000")
            self.assertEqual(b["session_mode"], "rules")

    def test_free_recording_is_kept_with_its_label(self):
        # docs/decisions/0284: a real rat's recording, listed like any other.
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20261213_090000",
                         manifest={"session_mode": "free"},
                         session_meta={"session_mode": "free", "stage": "Free"})
            rows, _ = session_registry.build(root)
            r = _row_by_id(rows, "600_20261213_090000")
            self.assertEqual((r["session_mode"], r["stage"]), ("free", "Free"))

    def test_test_bundles_left_out(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20261210_090000", summary=_summary())
            _make_bundle(root, "600_20261210_100000", summary=_summary(),
                         manifest={"test": True},
                         notes_lines=[{"id": 0, "iso": "t", "text": "",
                                       "tag": "lift-backs", "count": 1}])
            rows, tag_rows = session_registry.build(root)
            self.assertEqual([r["session_id"] for r in rows],
                             ["600_20261210_090000"])
            self.assertEqual(tag_rows, [])

    def test_rendered_csv_has_label_cells(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000", summary=_summary())
            rows, _ = session_registry.build(root)
            text = session_registry.render_registry_csv(rows)
            body = [ln for ln in text.splitlines() if not ln.startswith("#")]
            rec = next(csv.DictReader(io.StringIO("\n".join(body))))
            self.assertEqual(rec["session_mode"], "phase3")
            self.assertEqual(rec["epoch"], "task")
            self.assertEqual(rec["session_group"], "")
            self.assertEqual(rec["test"], "False")


def _write_trials(bundle: str, rows) -> None:
    """The bundle's ``task/phase3_<id>.csv`` holding ``rows`` (dicts)."""
    sid = os.path.basename(bundle)
    os.makedirs(os.path.join(bundle, "task"), exist_ok=True)
    with open(os.path.join(bundle, "task", f"phase3_{sid}.csv"), "w",
              newline="", encoding="utf-8") as fh:
        fh.write(f"# phase3_session animal=600 session_id={sid} seed=1\n")
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class TestRepeatedTrials(unittest.TestCase):
    """A recording continued mid-task repeats the earlier recording's trials
    (ADR-0198). Each trial and its water count once, in the bundle where it
    first appears (docs/decisions/0311)."""

    FIRST, SECOND = "600_20260901_120000", "600_20260901_120100"

    def _day(self, root, *, second_water=None, first_animal="600",
             first_id=None, first_summary=True, first_cued=None, after_stop=()):
        """First recording 0-60 s: trials 1 (rewarded) and 2. Second 60-130 s
        repeats them, then trials 3 (one top-up) and 4. ``after_stop`` rows
        reach the first file after its Stop, as on the pre-DC06 rig."""
        from tests.test_bundle_audit import iso, trial
        first_id = first_id or self.FIRST
        carried = [trial(1, 10), trial(2, 40, rewarded=False)]
        own = [trial(3, 70, topups=1), trial(4, 100)]
        b1 = _make_bundle(root, first_id, manifest={"t_end": {"iso": iso(60)}},
                          summary=_summary(
            animal=first_animal,
            cued_task=first_cued or {"total": 200, "completed": 2, "correct": 1,
                                     "incorrect": 1, "accuracy_cum": 0.5},
            estimated_water={"ul": 70.0, "pulses": 1, "per_pulse_ul": 70.0})
                          if first_summary else None)
        _write_trials(b1, carried + list(after_stop))
        b2 = _make_bundle(root, self.SECOND, manifest={"t_end": {"iso": iso(130)}},
                          summary=_summary(
            cued_task={"total": 200, "completed": 4, "correct": 3,
                       "incorrect": 1, "accuracy_cum": 0.75},
            estimated_water=second_water or {"ul": 280.0, "pulses": 4,
                                             "per_pulse_ul": 70.0},
            pre_start_trials=2))
        _write_trials(b2, carried + own)

    def test_row_written_to_the_first_file_after_its_stop_counts_later(self):
        # Review P0: trial 3 reached the stopped first file; only the second
        # summary counted it.
        from tests.test_bundle_audit import trial
        with tempfile.TemporaryDirectory() as root:
            self._day(root, after_stop=[trial(3, 70, topups=1)])
            rows, _ = session_registry.build(root)
            first = _row_by_id(rows, self.FIRST)
            second = _row_by_id(rows, self.SECOND)
            self.assertEqual(second["history_flag"], f"repeats:{self.FIRST}:2")
            self.assertEqual((first["correct"], second["correct"]), (1, 2))
            self.assertAlmostEqual(first["task_reward_ml"]
                                   + second["task_reward_ml"], 0.28)

    def test_chain_of_three_with_a_row_after_the_middle_stop(self):
        # Correction review P1: trial 5 reached the middle file after its
        # Stop; only the third summary counted it.
        from tests.test_bundle_audit import iso, trial
        third = "600_20260901_120300"
        with tempfile.TemporaryDirectory() as root:
            self._day(root)
            t5 = trial(5, 135)
            mid = os.path.join(root, self.SECOND)
            _write_trials(mid, [trial(1, 10), trial(2, 40, rewarded=False),
                                trial(3, 70, topups=1), trial(4, 100), t5])
            b3 = _make_bundle(root, third, manifest={"t_end": {"iso": iso(200)}},
                              summary=_summary(
                cued_task={"total": 200, "completed": 5, "correct": 4,
                           "incorrect": 1},
                estimated_water={"ul": 350.0, "pulses": 5, "per_pulse_ul": 70.0}))
            _write_trials(b3, [trial(1, 10), trial(2, 40, rewarded=False),
                               trial(3, 70, topups=1), trial(4, 100), t5])
            rows, _ = session_registry.build(root)
            got = [_row_by_id(rows, s) for s in (self.FIRST, self.SECOND, third)]
            self.assertEqual([r["completed"] for r in got], [2, 2, 1])
            self.assertEqual(sum(r["correct"] for r in got), 4)
            self.assertAlmostEqual(sum(r["task_reward_ml"] for r in got), 0.35)
            self.assertEqual(got[2]["history_flag"],
                             f"repeats:{self.FIRST}:2;repeats:{self.SECOND}:2")

    def test_later_summary_that_disagrees_with_its_own_file_withholds_the_water(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, second_water={"ul": 350.0, "pulses": 5,
                                          "per_pulse_ul": 70.0})
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertEqual(second["history_flag"],
                             f"repeats:{self.FIRST}:2;unverified:{self.SECOND};water_unknown")
            self.assertIsNone(second["task_reward_ml"])

    def test_earlier_recording_without_a_summary_is_not_a_source(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, first_summary=False)
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertIsNone(second["history_flag"])
            self.assertEqual(second["correct"], 3)
            self.assertEqual(second["task_reward_ml"], 0.28)

    def test_earlier_summary_that_disagrees_with_its_file_withholds_the_water(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, first_cued={"total": 200, "completed": 5,
                                        "correct": 1, "incorrect": 4})
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertEqual(second["history_flag"],
                             f"unverified:{self.FIRST};water_unknown")
            self.assertEqual(second["correct"], 3)
            self.assertIsNone(second["task_reward_ml"])

    def test_no_repeated_pulse_keeps_a_zero_total(self):
        self.assertEqual(session_registry._own_ul({"ul": 0.0, "pulses": 0}, 0), 0.0)

    def test_continued_recording_counts_each_trial_once(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root)
            rows, _ = session_registry.build(root)
            first = _row_by_id(rows, self.FIRST)
            second = _row_by_id(rows, self.SECOND)
            self.assertIsNone(first["history_flag"])
            self.assertEqual((first["completed"], first["correct"]), (2, 1))
            self.assertEqual(first["task_reward_ml"], 0.07)
            self.assertEqual((second["completed"], second["correct"],
                              second["incorrect"]), (2, 2, 0))
            self.assertEqual(second["accuracy_cum"], 1.0)
            self.assertEqual(second["trials_total"], 200)
            self.assertEqual(second["task_reward_ml"], 0.21)
            self.assertEqual(second["history_flag"], f"repeats:{self.FIRST}:2")
            # Four pulses were delivered that day: 1 + 2 + 1.
            self.assertAlmostEqual(first["task_reward_ml"]
                                   + second["task_reward_ml"], 0.28)

    def test_pre_start_trial_without_an_earlier_recording_stays_counted(self):
        from tests.test_bundle_audit import trial
        with tempfile.TemporaryDirectory() as root:
            b = _make_bundle(root, self.SECOND, summary=_summary(
                cued_task={"total": 200, "completed": 2, "correct": 2,
                           "incorrect": 0},
                estimated_water={"ul": 140.0, "pulses": 2,
                                 "per_pulse_ul": 70.0},
                pre_start_trials=1))
            _write_trials(b, [trial(1, 10), trial(2, 70)])
            r = session_registry.build(root)[0][0]
            self.assertIsNone(r["history_flag"])
            self.assertEqual((r["completed"], r["correct"]), (2, 2))
            self.assertEqual(r["task_reward_ml"], 0.14)

    def test_unknown_volume_per_pulse_withholds_the_water(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, second_water={"ul": 280.0, "pulses": 4,
                                          "by_ms": {"300": 2, "365": 2}})
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertIsNone(second["task_reward_ml"])
            self.assertEqual(second["history_flag"],
                             f"repeats:{self.FIRST}:2;water_unknown")
            self.assertEqual(second["correct"], 2)

    def test_one_width_without_per_pulse_uses_the_mean(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, second_water={"ul": 280.0, "pulses": 4,
                                          "by_ms": {"365": 4}})
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertEqual(second["task_reward_ml"], 0.21)

    def test_rounded_total_with_every_pulse_repeated_is_zero(self):
        # Live 602_20261119: 209.9 uL stored for three 70 uL pulses.
        from tests.test_bundle_audit import iso, trial
        with tempfile.TemporaryDirectory() as root:
            rows = [trial(1, 10), trial(2, 40), trial(3, 70)]
            water = {"ul": 209.9, "pulses": 3, "per_pulse_ul": 70.0}
            cued = {"total": 200, "completed": 3, "correct": 3, "incorrect": 0}
            for sid, end in ((self.FIRST, 80), (self.SECOND, 120)):
                b = _make_bundle(root, sid, manifest={"t_end": {"iso": iso(end)}},
                                 summary=_summary(estimated_water=water, cued_task=cued))
                _write_trials(b, rows)
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertEqual(second["task_reward_ml"], 0.0)
            self.assertEqual(second["completed"], 0)
            self.assertEqual(second["history_flag"], f"repeats:{self.FIRST}:3")

    def test_more_repeated_pulses_than_recorded_withholds_the_water(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, second_water={"ul": 0.0, "pulses": 0})
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertIsNone(second["task_reward_ml"])
            self.assertTrue(second["history_flag"].endswith(";water_unknown"))

    def test_another_animals_recording_is_not_a_source(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root, first_animal="601",
                      first_id="601_20260901_120000")
            second = _row_by_id(session_registry.build(root)[0], self.SECOND)
            self.assertIsNone(second["history_flag"])
            self.assertEqual(second["correct"], 3)
            self.assertEqual(second["task_reward_ml"], 0.28)

    def test_ignored_earlier_recording_is_not_a_source(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root)
            rows, _ = session_registry.build(root, ignore=[self.FIRST])
            (second,) = rows
            self.assertIsNone(second["history_flag"])
            self.assertEqual(second["task_reward_ml"], 0.28)

    def test_order_comes_from_the_id_not_the_summary(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root)
            path = os.path.join(root, self.FIRST, "summary",
                                f"session_summary_{self.FIRST}.json")
            with open(path, encoding="utf-8") as fh:
                s = json.load(fh)
            del s["t0"]
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(s, fh)
            rows, _ = session_registry.build(root)
            self.assertIsNone(_row_by_id(rows, self.FIRST)["history_flag"])
            self.assertEqual(_row_by_id(rows, self.SECOND)["history_flag"],
                             f"repeats:{self.FIRST}:2")

    def test_rendered_flag_and_blank(self):
        with tempfile.TemporaryDirectory() as root:
            self._day(root)
            text = session_registry.render_registry_csv(
                session_registry.build(root)[0])
            body = [ln for ln in text.splitlines() if not ln.startswith("#")]
            recs = {r["session_id"]: r for r in csv.DictReader(io.StringIO("\n".join(body)))}
            self.assertEqual(recs[self.FIRST]["history_flag"], "")
            self.assertEqual(recs[self.SECOND]["history_flag"], f"repeats:{self.FIRST}:2")
            self.assertEqual(recs[self.SECOND]["task_reward_ml"], "0.21")

    def test_column_and_schema(self):
        cols = list(session_registry.REGISTRY_COLUMNS)
        self.assertEqual(cols[cols.index("test") + 1], "history_flag")
        self.assertEqual(session_registry.SCHEMA_VERSION, 10)


class TestAnimalSource(unittest.TestCase):
    """DC05b-SERIAL-ID: a summary never relabels the session's animal."""

    def test_conflicting_summary_does_not_relabel(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "600_20260806_120000",
                         summary=_summary(animal="601"),
                         manifest={"animal": "600"})
            self.assertEqual(session_registry.build(root)[0][0]["animal"], "600")

    def test_manifest_before_folder_name(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "Rat 600_20260806_120000",
                         summary=_summary(animal="601"),
                         manifest={"animal": "600"})
            self.assertEqual(session_registry.build(root)[0][0]["animal"], "600")

    def test_summary_only_when_nothing_else_names_the_animal(self):
        with tempfile.TemporaryDirectory() as root:
            _make_bundle(root, "oddname", summary=_summary(animal="601"))
            self.assertEqual(session_registry.build(root)[0][0]["animal"], "601")


if __name__ == "__main__":
    unittest.main()
