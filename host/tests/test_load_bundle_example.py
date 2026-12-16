"""
test_load_bundle_example.py - tests for examples/load_bundle_minimal.py, the
stand-alone bundle reader handed to analysts (WP-1F-b).

The example must run without the rig package, so it is loaded from its file
path and checked never to import ``tmaze``. Each test class covers one trap in
docs/bundle-data-dictionary.md, on three kinds of data:

- the golden fixture (``fixtures/600_20260101_120000``, synthetic);
- a real Cohort 1 bundle cut down by ``tools/trim_real_bundle.py``
  (``fixtures/real_trimmed/600_20261204_152407``, see its README);
- small files written here by the rig's own writers, for traps no real
  Cohort 1 bundle contains (superseded/UNCUED trials, the 65535 -> 1 frame
  counter restart, old beam/lick polarity, excursions proto 2).

Where the rig code already solves a trap, the example's answer is compared with
it. Run from host/:  python -m unittest tests.test_load_bundle_example
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from tmaze.core.dlc_frame_pick import unwrap_block_ids as rig_unwrap
from tmaze.core.phase3 import bundle_format
from tmaze.core.phase3.excursion_log import ExcursionLog
from tmaze.core.phase3.phase3_log import Phase3Log
from tmaze.core.phase3.trial_sequence import LEFT, TrialConfig, TrialSequence
from tmaze.core.session.bundle_audit import rebase_stream as rig_rebase
from tmaze.core.sync import clockfit, spans
from tmaze.core.sync.clockfit import ClockFit
from tmaze.tools import sync_fit
from tests.test_sync_fit import TWO_SEG_HOST0, two_segment_run, two_segment_serial_lines

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(os.path.dirname(HOST), "examples", "load_bundle_minimal.py")
FIXTURES = os.path.join(HOST, "tests", "fixtures")
GOLDEN = os.path.join(FIXTURES, "600_20260101_120000")
REAL_SID = "600_20261204_152407"
REAL = os.path.join(FIXTURES, "real_trimmed", REAL_SID)


def _load_example():
    spec = importlib.util.spec_from_file_location("load_bundle_minimal", EXAMPLE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


L = _load_example()


def _write(folder: str, name: str, text: str) -> str:
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


class TestStandalone(unittest.TestCase):
    def test_imports_only_the_standard_library(self):
        with open(EXAMPLE, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module.split(".")[0])
        self.assertNotIn("tmaze", names)
        self.assertEqual(names - set(sys.stdlib_module_names), set())

    def _run(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with tempfile.TemporaryDirectory() as cwd:
            return subprocess.run([sys.executable, EXAMPLE, *args], cwd=cwd, env=env,
                                  capture_output=True, text=True, timeout=60)

    def test_command_line_on_the_real_fixture(self):
        r = self._run(REAL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"session {REAL_SID}", r.stdout)
        self.assertIn("verdict=ok", r.stdout)
        self.assertIn("DLC head rows joined to frames: 297", r.stdout)

    def test_command_line_on_the_golden_fixture(self):
        r = self._run(GOLDEN)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("trials: 6 counted, 0 superseded, 0 UNCUED", r.stdout)

    def test_usage_without_a_bundle(self):
        self.assertEqual(self._run().returncode, 2)


class TestCommentedCsv(unittest.TestCase):
    """Trap 1: '#' metadata lines, two header styles."""

    def test_trial_file_header_and_rows(self):
        header, rows = L.read_commented_csv(
            os.path.join(GOLDEN, "task", "phase3_600_20260101_120000.csv"))
        self.assertEqual(header["proto"], "14")
        self.assertEqual(header["session_id"], "600_20260101_120000")
        self.assertEqual(header["high_tone_is_left"], "True")
        self.assertEqual([r["trial"] for r in rows], ["1", "2", "3", "4", "5", "6"])

    def test_sidecar_key_colon_value_header(self):
        header, rows = L.read_commented_csv(os.path.join(REAL, "video", f"{REAL_SID}.csv"))
        self.assertEqual(header["session_id"], REAL_SID)
        self.assertEqual(header["cam_timestamp_tick_hz"], "1000000000")
        self.assertEqual(len(rows), 297)
        self.assertTrue(all(r["frame_idx"].isdigit() for r in rows))

    def test_file_without_header_lines(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write(d, "rules.csv", "idx,host_unix_s,firmware_mode,event,rule_id,"
                                       "port,pulse_ms,detail\n1,1.0,FREE,REWARD,r1,2,300,\n")
            header, rows = L.read_commented_csv(p)
        self.assertEqual(header, {})
        self.assertEqual(rows[0]["event"], "REWARD")


class TestRebase(unittest.TestCase):
    """Trap 4: absolute rig-PC paths in manifest.streams."""

    def test_real_manifest_paths_are_absolute_and_rebased_into_the_copy(self):
        with open(os.path.join(REAL, f"session_{REAL_SID}.json"), encoding="utf-8") as fh:
            streams = json.load(fh)["streams"]
        self.assertTrue(streams["phase3_task"].startswith("C:\\"))
        resolved = L.resolve_streams({"streams": streams}, REAL, REAL_SID)
        for key in ("phase3_task", "camera_sidecar", "serial_full", "phase3_excursions"):
            self.assertTrue(resolved[key].startswith(REAL), key)

    def test_matches_the_rig_rule(self):
        with open(os.path.join(REAL, f"session_{REAL_SID}.json"), encoding="utf-8") as fh:
            streams = json.load(fh)["streams"]
        cases = [v for k, v in streams.items() if k not in L.NOT_A_PATH]
        cases += ["sync/clock_fit_x.json", "D:\\other\\999_20260101_000000\\task\\a.csv"]
        for path in cases:
            self.assertEqual(L.rebase_stream(path, REAL, REAL_SID),
                             rig_rebase(path, REAL, REAL_SID), path)

    def test_unregistered_files_found_by_name(self):
        streams = L.resolve_streams({"streams": {}}, REAL, REAL_SID)
        self.assertIn("dlc_head", streams)
        self.assertIn("camera_stats", streams)


class TestPolarity(unittest.TestCase):
    """Trap 3: what a beam/lick 1 means depends on the firmware version."""

    def _serial(self, body: str):
        with tempfile.TemporaryDirectory() as d:
            return L.read_serial(_write(d, "serial.csv", "# wall_clock_iso,firmware_line\n" + body))

    def test_real_bundle_is_corrected_from_format_json(self):
        b = L.load_bundle(REAL)
        self.assertEqual((b["polarity"], b["polarity_source"]), ("corrected", "format.json"))

    def test_unknown_resolved_from_version_line(self):
        rows = self._serial("2026-09-21T15:17:43.1-04:00,100,VERSION,11,unknown,Sep 1 2026\n")
        pol, source = L.resolve_polarity({"sensor_polarity": "unknown"}, rows)
        self.assertEqual(pol, "corrected")
        self.assertIn("serial", source)

    def test_unknown_resolved_from_boot_proto_line(self):
        rows = self._serial("2026-08-01T10:00:00.0-04:00,0,PROTO,7\n")
        self.assertEqual(L.resolve_polarity({"sensor_polarity": "unknown"}, rows)[0],
                         "legacy_inverted")

    def test_same_answer_as_the_rig_for_each_proto(self):
        for proto in (5, 7, 8, 11):
            rows = self._serial(f"2026-08-01T10:00:00.0-04:00,0,PROTO,{proto}\n")
            self.assertEqual(L.resolve_polarity({}, rows)[0],
                             bundle_format.sensor_polarity_for(proto), proto)

    def test_unknown_without_a_version_inferred_like_the_rig(self):
        start = datetime(2026, 8, 1, 10, 0, tzinfo=timezone(timedelta(hours=-4)))
        for active, expected in (("1", "corrected"), ("0", "legacy_inverted")):
            rest = "0" if active == "1" else "1"
            text, ms = "", 1000
            for _ in range(3):                    # 0.2 s crossings between 30 s rests
                for bit, hold in ((active, 200), (rest, 30000)):
                    iso = (start + timedelta(milliseconds=ms)).isoformat(timespec="milliseconds")
                    text += f"{iso},{ms},S,2,{bit}\n"
                    ms += hold
            pol, source = L.resolve_polarity({"sensor_polarity": "unknown"}, self._serial(text))
            self.assertEqual(pol, expected)
            self.assertIn("inferred", source)
            rig = spans.infer_polarity(spans.serial_spans(spans.parse_serial_csv(text.splitlines())))
            self.assertEqual(rig.polarity, expected)

    def test_unknown_without_a_version_refuses(self):
        rows = self._serial("2026-08-01T10:00:00.0-04:00,10,S,2,1\n")
        with self.assertRaises(ValueError):
            L.resolve_polarity({"sensor_polarity": "unknown"}, rows)

    def test_active_state_flips_with_polarity(self):
        rows = self._serial("2026-08-01T10:00:00.0-04:00,10,S,2,0\n"
                            "2026-08-01T10:00:00.2-04:00,210,S,2,1\n")
        legacy = [e["active"] for e in L.sensor_events(rows, "legacy_inverted")]
        corrected = [e["active"] for e in L.sensor_events(rows, "corrected")]
        self.assertEqual(legacy, [True, False])
        self.assertEqual(corrected, [False, True])


def _trap_trial_csv() -> str:
    """A trial file from the rig's writer with every edit kind: an uncued trip
    re-run, an operator Repeat, a still-UNCUED trial, and an unplayed trial."""
    seq = TrialSequence(TrialConfig(max_trials=4, block_size=4, max_same_run=3), seed=7)
    log = Phase3Log(seq, animal="600", session_start_iso="2026-01-01T12:00:00-05:00",
                    session_id="600_20260101_130000")
    side = lambda i, right: ("left" if (seq.correct_arm(i) == LEFT) == right else "right")
    log.choice_scored(0, "left", "UNCUED", "2026-01-01T12:00:01-05:00")
    log.supersede_trial(0, "uncued")
    log.choice_scored(0, side(0, True), "CORRECT", "2026-01-01T12:00:02-05:00")
    log.choice_scored(1, side(1, False), "INCORRECT", "2026-01-01T12:00:03-05:00")
    log.supersede_trial(1, "repeat")
    log.choice_scored(1, side(1, True), "CORRECT", "2026-01-01T12:00:04-05:00")
    log.choice_scored(2, "left", "UNCUED", "2026-01-01T12:00:05-05:00")
    return log.render_csv()


class TestTrials(unittest.TestCase):
    """Trap 2: superseded attempts and UNCUED trials."""

    def test_superseded_rows_are_dropped_and_uncued_kept_apart(self):
        with tempfile.TemporaryDirectory() as d:
            _, rows = L.read_commented_csv(_write(d, "t.csv", _trap_trial_csv()))
        counted, superseded = L.counting_trials(rows)
        self.assertEqual([r["trial"] for r in counted], ["1", "2", "3", "4"])
        self.assertEqual(sorted(r["outcome"] for r in superseded), ["INCORRECT", "UNCUED"])
        self.assertEqual([r["outcome"] for r in counted], ["CORRECT", "CORRECT", "UNCUED", ""])
        self.assertEqual(L.accuracy(counted), 1.0)
        self.assertEqual(L.accuracy(rows), 2 / 3)       # the mistake the filter prevents

    def test_excursion_proto_versions(self):
        log = ExcursionLog(animal="600", session_id="600_20260101_130000",
                           session_start_iso="2026-01-01T12:00:00-05:00")
        log.append(iso="2026-01-01T12:00:01-05:00", type="up-stem", side="left",
                   outcome="uncued", linked_trial=1)
        with tempfile.TemporaryDirectory() as d:
            header, rows = L.read_commented_csv(_write(d, "e.csv", log.render_csv()))
        self.assertEqual(L.excursion_proto(header), 2)
        self.assertEqual(rows[0]["outcome"], "uncued")
        real, _ = L.read_commented_csv(
            os.path.join(REAL, "task", f"phase3_{REAL_SID}_excursions.csv"))
        self.assertEqual(L.excursion_proto(real), 1)


class TestBlockIdWrap(unittest.TestCase):
    """Trap 5: cam_block_id runs 1..65535 then restarts at 1."""

    def test_unwrap_counts_frames_across_the_restart(self):
        out = L.unwrap_block_ids([65533, 65534, 65535, 1, 2])
        self.assertEqual([b - a for a, b in zip(out, out[1:])], [1, 1, 1, 1])

    def test_join_across_the_restart_matches_the_rig(self):
        ids = list(range(65530, 65536)) + list(range(1, 6))
        frames = [{"frame_idx": str(i), "cam_block_id": str(b)} for i, b in enumerate(ids)]
        dlc = [{"cam_block_id": str(b), "x": str(b)} for b in ids[2:] if b != 3]
        joined = L.join_dlc_to_sidecar(frames, dlc)
        self.assertEqual(sorted(joined), [2, 3, 4, 5, 6, 7, 9, 10])
        self.assertEqual(joined[6]["x"], "1")
        rig_f, rig_d = rig_unwrap(ids), rig_unwrap([int(r["cam_block_id"]) for r in dlc])
        rig_join = sorted(i for i, u in enumerate(rig_f) if u in set(rig_d))
        self.assertEqual(sorted(joined), rig_join)

    def test_late_row_at_the_restart_matches_the_rig(self):
        # 3 Cohort 1 head files have this; the old rule lost every later row (ADR-0250).
        dlc_ids = [65533, 1, 65535, 3, 2, 5]
        self.assertEqual(L.unwrap_block_ids(dlc_ids), rig_unwrap(dlc_ids))
        ids = [65533, 65534, 65535, 1, 2, 3, 4, 5]
        frames = [{"frame_idx": str(i), "cam_block_id": str(b)} for i, b in enumerate(ids)]
        dlc = [{"cam_block_id": str(b)} for b in dlc_ids]
        self.assertEqual(sorted(L.join_dlc_to_sidecar(frames, dlc)), [0, 2, 3, 4, 5, 7])

    def test_written_unwrapped_column_gives_the_same_join(self):
        dlc_ids = [65533, 1, 65535, 3, 2, 5]
        ids = [65533, 65534, 65535, 1, 2, 3, 4, 5]
        frames = [{"frame_idx": str(i), "cam_block_id": str(b)} for i, b in enumerate(ids)]
        plain = [{"cam_block_id": str(b)} for b in dlc_ids]
        with_col = [{"cam_block_id": str(b), "cam_block_id_unwrapped": str(u)}
                    for b, u in zip(dlc_ids, rig_unwrap(dlc_ids))]
        self.assertEqual(L.join_dlc_to_sidecar(frames, with_col).keys(),
                         L.join_dlc_to_sidecar(frames, plain).keys())

    def test_format_8_joins_on_both_written_columns(self):
        # ADR-0252: the video started at 65534 and the sidecar's first row (2) is
        # past the restart. Unwrapping the sidecar on its own would call it 2
        # and miss the DLC row, which says 65537 like the sidecar's column.
        frames = [{"frame_idx": "0", "cam_block_id": "2", "cam_block_id_unwrapped": "65537"},
                  {"frame_idx": "1", "cam_block_id": "3", "cam_block_id_unwrapped": "65538"}]
        dlc = [{"cam_block_id": "65535", "cam_block_id_unwrapped": "65535", "x": "a"},
               {"cam_block_id": "3", "cam_block_id_unwrapped": "65538", "x": "b"}]
        joined = L.join_dlc_to_sidecar(frames, dlc)
        self.assertEqual({k: v["x"] for k, v in joined.items()}, {1: "b"})

    def test_real_fixture_join_matches_the_rig(self):
        b = L.load_bundle(REAL)
        frames, dlc = b["camera_sidecar"][1], b["dlc_head"][1]
        joined = L.join_dlc_to_sidecar(frames, dlc)
        f_ids = rig_unwrap([int(r["cam_block_id"]) for r in frames])
        d_ids = set(rig_unwrap([int(r["cam_block_id"]) for r in dlc]))
        expected = {int(r["frame_idx"]) for r, u in zip(frames, f_ids) if u in d_ids}
        self.assertEqual(set(joined), expected)
        self.assertEqual(len(joined), 297)


class TestClockFit(unittest.TestCase):
    """Trap 6: firmware ms <-> camera ticks through sync/clock_fit."""

    def setUp(self):
        self.b = L.load_bundle(REAL)
        self.fit = self.b["clock_fit"]

    def test_reproduces_every_recorded_residual(self):
        _, rows = self.b["sync_led_events"]
        matched = [r for r in rows if r["firmware_ms"]]
        self.assertGreater(len(matched), 5)
        for r in matched:
            pred = L.fw_ms_to_cam_ticks(float(r["firmware_ms"]), 0, self.fit)
            self.assertAlmostEqual((int(r["cam_timestamp"]) - pred) / self.fit["rate"],
                                   float(r["residual_ms"]), delta=0.01)

    def test_same_prediction_as_the_rig(self):
        rig = ClockFit(rate=self.fit["rate"], offsets=self.fit["offsets"], n_pairs=0,
                       residuals=None)
        for fw in (4894643, 4900000.5):
            self.assertEqual(L.fw_ms_to_cam_ticks(fw, 0, self.fit), rig.predict(fw, 0))

    def test_round_trip_and_frame_lookup(self):
        _, rows = self.b["sync_led_events"]
        r = rows[0]
        ticks = int(r["cam_timestamp"])
        fw = L.cam_ticks_to_fw_ms(ticks, 0, self.fit)
        self.assertAlmostEqual(L.fw_ms_to_cam_ticks(fw, 0, self.fit), ticks, delta=4)
        self.assertEqual(L.nearest_frame(self.b["camera_sidecar"][1], ticks),
                         int(r["frame_idx"]))
        self.assertEqual(self.fit["verdict"], "ok")

    def test_old_fit_without_bounds_needs_no_segment(self):
        self.assertEqual(self.fit["segment_bounds"], [])
        for fw in (4894643, 4900000.5):
            self.assertEqual(L.apply_clock_fit(self.fit, fw), L.fw_ms_to_cam_ticks(fw, 0, self.fit))
            self.assertEqual(L.apply_clock_fit(self.fit, fw, host_unix_s=0.0),
                             L.fw_ms_to_cam_ticks(fw, 0, self.fit))

    def test_segments_count_firmware_clock_restarts(self):
        with tempfile.TemporaryDirectory() as d:
            rows = L.read_serial(_write(d, "s.csv", (
                "2026-08-01T10:00:00.0-04:00,5000,S,2,1\n"
                "2026-08-01T10:00:01.0-04:00,6000,S,2,0\n"
                "2026-08-01T10:00:02.0-04:00,12,MODE,FREE\n"
                "2026-08-01T10:00:03.0-04:00,1012,S,2,1\n")))
        self.assertEqual([r["segment"] for r in rows], [0, 0, 1, 1])


class TestMultiSegmentClockFit(unittest.TestCase):
    """Trap 6 with a firmware reboot: a bundle whose serial file and clock fit
    are written by the rig's own code (no recorded bundle has a reset yet)."""

    SID = "000_20261206_120000"

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = os.path.join(cls.tmp.name, cls.SID)
        os.makedirs(os.path.join(root, "serial"))
        os.makedirs(os.path.join(root, "sync"))
        _write(root, f"session_{cls.SID}.json", json.dumps({"session_id": cls.SID}))
        _write(os.path.join(root, "serial"), f"serial_{cls.SID}.csv",
               "# wall_clock_iso,firmware_line\n" + "\n".join(two_segment_serial_lines()) + "\n")
        run = two_segment_run()
        cls.path = os.path.join(root, "sync", f"clock_fit_{cls.SID}.json")
        sync_fit.write_clock_fit(cls.path, run)
        with open(cls.path, encoding="utf-8") as fh:
            cls.doc = json.load(fh)
        cls.b = L.load_bundle(root)
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_example_count_matches_the_fit_segment_list(self):
        self.assertEqual(1 + max(r["segment"] for r in self.b["serial"]),
                         len(self.b["clock_fit"]["segment_bounds"]))
        text = "\n".join(L.summarize(self.b))
        self.assertIn("segment 1:", text)
        self.assertNotIn("WARNING", text)

    def test_same_placement_as_the_rig(self):
        fit = self.b["clock_fit"]
        cases = ((TWO_SEG_HOST0 + 3.0, 3000.0, 0), (TWO_SEG_HOST0 + 105.8, 5800.0, 1),
                 (TWO_SEG_HOST0 - 0.1, 900.0, 0),
                 # decided by the PC just before the boot line arrived
                 (TWO_SEG_HOST0 + 99.9, 300.0, 1),
                 # fits no segment: neither range holds 51000 ms
                 (TWO_SEG_HOST0 + 50.0, 51000.0, None))
        for host, fw, want in cases:
            self.assertEqual(L.segment_of_event(fit, fw, host), want)
            self.assertEqual(clockfit.segment_of_event(self.doc, fw, host), want)
            rig = clockfit.apply_clock_fit(self.doc, fw, host_unix_s=host)
            self.assertEqual(L.apply_clock_fit(fit, fw, host_unix_s=host), rig)
            if rig is None:
                continue
            ex_fw, ex_seg = L.invert_clock_fit(fit, rig, host_unix_s=host)
            rig_fw, rig_seg = clockfit.invert_clock_fit(self.doc, rig, host_unix_s=host)
            self.assertEqual((ex_seg, rig_seg), (want, want))
            self.assertAlmostEqual(ex_fw, rig_fw, places=6)

    def test_trial_row_iso_picks_the_segment(self):
        iso_after_reboot = datetime.fromtimestamp(TWO_SEG_HOST0 + 105.8).isoformat(
            timespec="milliseconds")
        fit = self.b["clock_fit"]
        self.assertEqual(L.segment_of_event(fit, 5800.0, L.host_iso_to_unix(iso_after_reboot)), 1)

    def test_summary_warns_when_its_count_disagrees(self):
        b = dict(self.b)
        b["clock_fit"] = dict(b["clock_fit"])
        b["clock_fit"]["segment_bounds"] = b["clock_fit"]["segment_bounds"][:1]
        text = "\n".join(L.summarize(b))
        self.assertIn("WARNING: the serial file has 2 segment(s)", text)

    def test_several_segments_refuse_a_guess(self):
        with self.assertRaises(ValueError):
            L.apply_clock_fit(self.b["clock_fit"], 100.0)

    def test_unfitted_segment_gives_none_in_both(self):
        fit = dict(self.b["clock_fit"])
        fit["offsets"] = {0: fit["offsets"][0]}
        doc = json.loads(json.dumps(self.doc))
        del doc["fit"]["offsets"]["1"]
        host = TWO_SEG_HOST0 + 105.0
        self.assertIsNone(L.apply_clock_fit(fit, 10.0, host_unix_s=host))
        self.assertIsNone(clockfit.apply_clock_fit(doc, 10.0, host_unix_s=host))


class TestAnglesAndTime(unittest.TestCase):
    """Trap 7: head_dir_deg is image-clockwise; time comes from the sidecar."""

    def test_heading_conversion(self):
        for image, maths in ((0, 0), (90, -90), (-90, 90), (180, 180), (45, -45)):
            self.assertAlmostEqual(L.image_heading_to_math_deg(image), maths)

    def test_frame_times_use_the_camera_clock(self):
        header, frames = L.load_bundle(REAL)["camera_sidecar"]
        times = L.frame_times_s(frames, header)
        self.assertEqual(times[0], int(frames[0]["cam_timestamp"]) / 1e9)
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(all(0.02 < g < 0.2 for g in gaps))


class TestGoldenBundle(unittest.TestCase):
    def test_streams_and_defaults(self):
        b = L.load_bundle(GOLDEN)
        self.assertEqual(b["session_mode"], "phase3")
        self.assertEqual(set(b["streams"]), {"phase3_task", "camera_sidecar", "format"})
        self.assertIsNone(b["serial"])
        self.assertIsNone(b["clock_fit"])
        self.assertEqual(len(b["trials"]), 6)


if __name__ == "__main__":
    unittest.main()
