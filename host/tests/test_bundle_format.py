"""
test_bundle_format.py - the S/L sensor-polarity provenance in format.json, and
the format 8 file and column lists (docs/decisions/0252).

Covers the ADR-0164 provenance: the run's firmware serial proto (seen on the
``0,PROTO`` handshake) is recorded into the bundle's ``config/format.json`` and
mapped to the S/L state convention (proto >= 8 corrected, else legacy inverted,
else unknown when the handshake was not seen). The golden-fixture byte-diff lives
in test_golden_bundle; this pins the pure derivation + the manifest fields.

Run from host/:  python -m unittest tests.test_bundle_format
"""
from __future__ import annotations

import ast
import inspect
import textwrap
import unittest

from tmaze.core.phase3 import bundle_format as bf


class TestSensorPolarity(unittest.TestCase):
    def test_v8_and_above_is_corrected(self):
        self.assertEqual(bf.sensor_polarity_for(8), bf.POLARITY_CORRECTED)
        self.assertEqual(bf.sensor_polarity_for(9), bf.POLARITY_CORRECTED)

    def test_below_v8_is_legacy_inverted(self):
        self.assertEqual(bf.sensor_polarity_for(7), bf.POLARITY_LEGACY)
        self.assertEqual(bf.sensor_polarity_for(4), bf.POLARITY_LEGACY)

    def test_unseen_handshake_is_unknown(self):
        self.assertEqual(bf.sensor_polarity_for(None), bf.POLARITY_UNKNOWN)


class TestFormatManifestProvenance(unittest.TestCase):
    def test_records_firmware_proto_and_derived_polarity(self):
        man = bf.format_manifest(firmware_proto=8)
        self.assertEqual(man["format_version"], bf.FORMAT_VERSION)
        self.assertEqual(man["firmware_proto"], 8)
        self.assertEqual(man["sensor_polarity"], bf.POLARITY_CORRECTED)
        # The trial-CSV proto is a DIFFERENT number and must stay present.
        self.assertIn("proto", man)

    def test_missing_handshake_defaults_to_unknown(self):
        man = bf.format_manifest()
        self.assertIsNone(man["firmware_proto"])
        self.assertEqual(man["sensor_polarity"], bf.POLARITY_UNKNOWN)

    def test_legacy_firmware_marked_inverted(self):
        man = bf.format_manifest(firmware_proto=7)
        self.assertEqual(man["sensor_polarity"], bf.POLARITY_LEGACY)


class TestBackfillFirmwareProto(unittest.TestCase):
    """docs/decisions/0200: a version learned after Start fills an unset manifest."""

    def test_fills_an_unseen_proto_and_its_polarity(self):
        written = bf.format_manifest()
        out = bf.backfill_firmware_proto(written, 9)
        self.assertEqual(out["firmware_proto"], 9)
        self.assertEqual(out["sensor_polarity"], bf.POLARITY_CORRECTED)
        self.assertEqual(out, bf.format_manifest(firmware_proto=9))
        self.assertIsNone(written["firmware_proto"], "input must not be mutated")

    def test_never_overwrites_a_recorded_proto(self):
        self.assertIsNone(bf.backfill_firmware_proto(bf.format_manifest(7), 9))

    def test_nothing_learned_is_no_change(self):
        self.assertIsNone(bf.backfill_firmware_proto(bf.format_manifest(), None))


def _stream_keys_set_in(module) -> set:
    """String keys passed to ``_set_stream_path`` / ``set_stream`` in a module's
    source; a bare name is looked up on the module (constants like
    NOTES_STREAM_KEY), and names that aren't constants (loop variables) skipped."""
    tree = ast.parse(inspect.getsource(module))
    keys = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("_set_stream_path", "set_stream") and node.args):
            continue
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            keys.add(arg.value)
        elif isinstance(arg, ast.Name) and isinstance(getattr(module, arg.id, None), str):
            keys.add(getattr(module, arg.id))
    return keys


def _task_stream_keys() -> set:
    """The keys each task tab's ``stream_paths`` answer names (ADR-0265): the
    keys of a dict and the first item of each ``(key, getter)`` pair in the
    method's source, a bare name looked up on the tab's module."""
    from tmaze.ui import phase3_controller, rules_view
    keys = set()
    for module, cls in ((phase3_controller, phase3_controller.Phase3ControlView),
                        (rules_view, rules_view.RulesControlView)):
        tree = ast.parse(textwrap.dedent(inspect.getsource(cls.stream_paths)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                names = node.keys
            elif isinstance(node, ast.Tuple):
                names = node.elts[:1]
            else:
                continue
            for arg in names:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    keys.add(arg.value)
                elif isinstance(arg, ast.Name) and isinstance(
                        getattr(module, arg.id, None), str):
                    keys.add(getattr(module, arg.id))
    return keys


class TestFormatV8Contract(unittest.TestCase):
    """docs/decisions/0252: format.json lists every bundle file and its columns,
    and the hand-kept column lists equal the writers'."""

    @classmethod
    def setUpClass(cls):
        cls.man = bf.format_manifest(firmware_proto=9)

    def test_every_manifest_stream_key_is_documented(self):
        from tmaze.tools import sync_fit
        from tmaze.ui import session_controller as SC
        task_keys = _task_stream_keys()
        self.assertEqual(task_keys,
                         {"phase3_task", "phase3_excursions", "rules_task"})
        keys = (_stream_keys_set_in(SC) | _stream_keys_set_in(sync_fit)
                | {k for k, _ in SC._CAMERA_COMPANIONS} | task_keys)
        self.assertGreater(len(keys), 15)
        self.assertEqual(sorted(keys - set(self.man["files"])), [])
        self.assertEqual(sorted(set(self.man["files"]) - keys), [])

    def test_column_references_point_at_blocks_that_exist(self):
        for key, entry in self.man["files"].items():
            cols = entry.get("columns")
            if isinstance(cols, str):
                self.assertIn(cols, self.man, key)

    def test_sidecar_columns_match_the_camera_writer(self):
        from tmaze.ui import camera_view as CV
        self.assertEqual(list(self.man["sidecar_columns"]), list(CV.sidecar_header()))
        self.assertEqual(list(self.man["sidecar_columns"])[-1], "cam_block_id_unwrapped")

    def test_tracking_columns_match_the_tracking_writer(self):
        """format 12: the tracking file's column row (docs/decisions/0315)."""
        from tmaze.ui import camera_view as CV
        cols = list(self.man["tracking_columns"])
        self.assertEqual(cols, list(CV.tracking_header()))
        self.assertNotIn("track_src_block_id", cols)
        self.assertEqual(self.man["files"]["tracking"]["path"], "tracking/<id>_tracking.csv")

    def test_video_segments_reasons_match_the_layout_reader(self):
        from tmaze.core.session import recording_layout
        seg = self.man["video_segments"]
        self.assertEqual(seg["manifest_key"], "video")
        self.assertEqual(seg["started_by"], list(recording_layout.STARTED_BY))
        self.assertEqual(seg["ended_by"], list(recording_layout.ENDED_BY))
        self.assertEqual(self.man["format_version"], 12)

    def test_rules_columns_match_the_rules_writer(self):
        from tmaze.ui import rules_view
        self.assertEqual(self.man["files"]["rules_task"]["columns"],
                         list(rules_view.RULES_LOG_COLUMNS))

    def test_dlc_head_fixed_columns_match_the_writer(self):
        from tmaze.core import dlc_head
        cols = self.man["files"]["dlc_head"]["columns"]
        self.assertEqual(cols[:len(dlc_head.FIXED_COLUMNS)], list(dlc_head.FIXED_COLUMNS))
        self.assertEqual(dlc_head.columns(["nose"])[len(dlc_head.FIXED_COLUMNS):],
                         [c.replace("<part>", "nose") for c in bf.DLC_PART_COLUMNS])

    def test_excursions_proto_and_outcomes(self):
        ex = self.man["excursions"]
        self.assertEqual(ex["proto"], 2)
        self.assertEqual(ex["outcome_labels"], ["scored", "uncued", "denied"])

    def test_frame_counter_cycle_and_head_axes(self):
        self.assertEqual((self.man["cam_block_id"]["first"],
                          self.man["cam_block_id"]["cycle"]), (1, 65535))
        self.assertEqual(self.man["head_dir_deg"]["ninety"][:10], "image down")


if __name__ == "__main__":
    unittest.main()
