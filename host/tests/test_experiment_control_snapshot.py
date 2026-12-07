"""Headless tests for experiment_control.gather_config_inputs: what Experiment
Control hands the session config snapshot at Start (ADR-0072, WP-3C4).

Run from host/:  python -m unittest tests.test_experiment_control_snapshot
"""

import dataclasses
import os
import tempfile
import unittest
from unittest import mock

from tmaze.core.maze_state import MazeStateParams
from tmaze.core.session import session_config
from tmaze.ui.experiment_control import gather_config_inputs
from tmaze.vision.maze_pipeline import MazeStatePipeline


def _touch(path: str) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("x")
    return path


@dataclasses.dataclass
class _TrackerParams:
    threshold: int = 10


class _Cam:
    def __init__(self, calib, pfs):
        self._calib, self._pfs = calib, pfs

    def current_calibration_path(self):
        return self._calib

    def camera_settings(self):
        return {"packet_size": 9000, "acquisition": {"ExposureTime": 4000.0}}

    def current_pfs_path(self):
        return self._pfs


class _Tracker:
    def __init__(self, head):
        self._head = head

    def get_params(self):
        return _TrackerParams()

    def get_head(self):
        return self._head


class _TrackerView:
    def __init__(self, model, blocker):
        self._model, self._blocker = model, blocker

    def active_model_path(self):
        return self._model

    def active_blocker_model_path(self):
        return self._blocker


class GatherConfigInputsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.calib = _touch(os.path.join(self.root, "calib.json"))
        self.pfs = _touch(os.path.join(self.root, "cam.pfs"))
        self.model = _touch(os.path.join(self.root, "rat.npz"))
        self.blocker = _touch(os.path.join(self.root, "blk.npz"))
        self.head_dir = os.path.join(self.root, "head")
        os.makedirs(self.head_dir)
        _touch(os.path.join(self.head_dir, "head_net.json"))
        self.pipeline = MazeStatePipeline(None, MazeStateParams())

    def tearDown(self):
        self._tmp.cleanup()

    def _gather(self, head=object()):
        with mock.patch("tmaze.vision.head_live.default_model_path",
                        return_value=os.path.join(self.head_dir, "head.onnx")):
            return gather_config_inputs(
                _Cam(self.calib, self.pfs), _Tracker(head), self.pipeline,
                _TrackerView(self.model, self.blocker))

    def test_everything_the_rig_runs_with_is_gathered(self):
        out = self._gather()
        self.assertEqual(out["files"], {
            "camera_calibration.json": self.calib,
            "pfs_cam.pfs": self.pfs,
            "head_net.json": os.path.join(self.head_dir, "head_net.json"),
            "model_rat.npz": self.model,
            "blocker_model_blk.npz": self.blocker,
        })
        p = out["params"]
        self.assertEqual(p["camera"]["settings"]["acquisition"]["ExposureTime"],
                         4000.0)
        self.assertEqual(p["tracker"], {"threshold": 10})
        self.assertEqual(p["maze_state"],
                         dataclasses.asdict(self.pipeline.params))
        self.assertEqual(p["maze_state_fast"],
                         dataclasses.asdict(self.pipeline.fast_params))

    def test_no_head_network_means_no_head_net_json(self):
        self.assertNotIn("head_net.json", self._gather(head=None)["files"])

    def test_missing_files_are_skipped(self):
        os.remove(self.pfs)
        os.remove(self.blocker)
        files = self._gather()["files"]
        self.assertNotIn("pfs_cam.pfs", files)
        self.assertNotIn("blocker_model_blk.npz", files)
        self.assertIn("model_rat.npz", files)

    def test_nothing_built_still_gives_a_snapshot(self):
        out = gather_config_inputs(None, None, None, None)
        self.assertIn("orientation", out["params"]["camera"])
        self.assertNotIn("settings", out["params"]["camera"])
        self.assertEqual(set(out["files"]) - {"camera_calibration.json"}, set())

    def test_every_expected_file_lands_in_config(self):
        """WP-3C4 acceptance, end to end: what Experiment Control gathers plus
        every host file ends up in config/. session_meta.json and
        animal_state.json are written into config/ separately by the session
        controller (tested there), so they are not part of this list."""
        host = os.path.join(self.root, "host")
        os.makedirs(host)
        for name in session_config.HOST_CONFIG_FILES:
            _touch(os.path.join(host, name))
        out = self._gather()
        dest = os.path.join(self.root, "config")
        res = session_config.write_config_snapshot(
            dest, extra_sources=out["files"], runtime_params=out["params"],
            format_manifest={"format_version": 0}, host_dir=host)
        self.assertEqual(res["missing"], [])
        self.assertEqual(set(os.listdir(dest)),
                         set(session_config.HOST_CONFIG_FILES) | {
                             "camera_calibration.json", "pfs_cam.pfs",
                             "head_net.json", "model_rat.npz",
                             "blocker_model_blk.npz", "config_snapshot.json",
                             "runtime_params.json", "format.json"})


if __name__ == "__main__":
    unittest.main()
