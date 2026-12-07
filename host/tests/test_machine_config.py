"""
test_machine_config.py - this PC's interpreter paths and CPU avoid-list
(docs/decisions/0258): the git-ignored host/machine_local.json, the same-named
conda env lookup, and the two DLC config loaders and the CPU list that use them.

Every test points TMAZE_MACHINE_LOCAL at a temporary file, so a real
host/machine_local.json on the machine running the tests is never read.

Run from host/:  python -m unittest tests.test_machine_config
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from tmaze.core import config_problems, cpu_policy
from tmaze.core import machine_config as MC
from tmaze.io import dlc_head_client
from tmaze.tools import dlc_offline


class _LocalFile(unittest.TestCase):
    """A temporary machine_local.json (absent until ``write``)."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = os.path.join(self._dir.name, "machine_local.json")
        env = mock.patch.dict(os.environ, {MC.LOCAL_ENV: self.path})
        env.start()
        self.addCleanup(env.stop)
        config_problems.clear()
        self.addCleanup(config_problems.clear)
        quiet = contextlib.redirect_stderr(io.StringIO())
        self.stderr = quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def write(self, data):
        with open(self.path, "w", encoding="utf-8") as fh:
            if isinstance(data, str):
                fh.write(data)
            else:
                json.dump(data, fh)


class TestLoadLocal(_LocalFile):
    def test_absent_file_is_empty_and_not_a_problem(self):
        self.assertEqual(MC.load_local(), {})
        self.assertIsNone(config_problems.get(MC.LOCAL_FILENAME))

    def test_allowed_keys_are_read_and_notes_skipped(self):
        self.write({"_note": "rig PC", "dlc_head_python": " D:/envs/dlc/python.exe ",
                    "avoid_cpus": []})
        self.assertEqual(MC.load_local(), {"dlc_head_python": "D:/envs/dlc/python.exe",
                                           "avoid_cpus": []})
        self.assertIsNone(config_problems.get(MC.LOCAL_FILENAME))

    def test_settings_that_change_a_recording_are_refused(self):
        self.write({"model_path": "other.pt", "pcutoff": 0.1,
                    "dlc_offline_python": "D:/py.exe"})
        self.assertEqual(MC.load_local(), {"dlc_offline_python": "D:/py.exe"})
        problem = config_problems.get(MC.LOCAL_FILENAME)
        self.assertIn("model_path", problem.error)
        self.assertIn("pcutoff", problem.error)

    def test_wrong_types_are_refused(self):
        self.write({"avoid_cpus": [10, "11"], "dlc_head_python": 3})
        self.assertEqual(MC.load_local(), {})
        self.assertIn("avoid_cpus", config_problems.get(MC.LOCAL_FILENAME).error)

    def test_broken_file_is_reported_and_ignored(self):
        self.write('{"avoid_cpus": [10,}')
        self.assertEqual(MC.load_local(), {})
        self.assertIn("tracked settings are used",
                      config_problems.get(MC.LOCAL_FILENAME).error)
        self.assertIn("machine_local", self.stderr.getvalue())

    def test_fixing_the_file_clears_the_report(self):
        self.write("[]")
        MC.load_local()
        self.assertIsNotNone(config_problems.get(MC.LOCAL_FILENAME))
        self.write({"avoid_cpus": [3]})
        MC.load_local()
        self.assertIsNone(config_problems.get(MC.LOCAL_FILENAME))


class TestResolvePython(unittest.TestCase):
    TRACKED = r"C:\Users\Celine\anaconda3\envs\dlclivegui\python.exe"
    OTHER_ENV = r"C:\Users\GY\miniconda3\envs\drieu_t_maze\python.exe"
    OTHER_BASE = r"C:\Users\GY\miniconda3\python.exe"
    FOUND = os.path.join(r"C:\Users\GY\miniconda3\envs", "dlclivegui", "python.exe")

    def test_override_wins(self):
        self.assertEqual(MC.resolve_python(self.TRACKED, "D:/py.exe",
                                           exists=lambda p: True), "D:/py.exe")

    def test_existing_tracked_path_is_kept(self):
        self.assertEqual(MC.resolve_python(self.TRACKED, None, self.OTHER_ENV,
                                           exists=lambda p: True), self.TRACKED)

    def test_missing_tracked_path_finds_the_same_env_on_this_conda(self):
        for exe in (self.OTHER_ENV, self.OTHER_BASE):
            got = MC.resolve_python(self.TRACKED, None, exe,
                                    exists=lambda p: p == self.FOUND)
            self.assertEqual(got, self.FOUND, exe)

    def test_nothing_found_keeps_the_tracked_path_for_the_error(self):
        self.assertEqual(MC.resolve_python(self.TRACKED, None, self.OTHER_ENV,
                                           exists=lambda p: False), self.TRACKED)

    def test_forward_slashes_and_non_env_paths(self):
        tracked = "C:/Users/Celine/anaconda3/envs/dlclivegui/python.exe"
        self.assertEqual(MC.sibling_env_python(tracked, self.OTHER_ENV), self.FOUND)
        self.assertIsNone(MC.sibling_env_python(r"C:\Python313\python.exe",
                                                self.OTHER_ENV))


class TestUsers(_LocalFile):
    def test_cpu_list_default_and_override(self):
        self.assertEqual(cpu_policy.avoid_cpus(), (10, 11))
        self.write({"avoid_cpus": []})
        self.assertEqual(cpu_policy.avoid_cpus(), ())
        self.write({"avoid_cpus": [4, 5]})
        self.assertEqual(cpu_policy.avoid_cpus(), (4, 5))
        self.assertEqual(dlc_offline.OfflineConfig(
            pipeline="p_iter1", python="py", dlc_config="c").avoid_cpus, [4, 5])

    def test_dlc_head_python_override(self):
        self.write({"dlc_head_python": "D:/dlc/python.exe"})
        cfg = dlc_head_client.load_config()
        self.assertEqual(cfg.python, "D:/dlc/python.exe")
        with open(os.path.join(dlc_offline.HOST_DIR, dlc_head_client.CONFIG_FILE),
                  encoding="utf-8") as fh:
            tracked = json.load(fh)
        self.assertEqual(cfg.crop_px, tracked["crop_px"])   # the rest is the tracked file

    def test_machine_cpu_list_beats_dlc_offline_json(self):
        path = self._config({"pipeline": "p_iter1", "python": "py",
                             "dlc_config": "c", "avoid_cpus": [1]})
        self.assertEqual(dlc_offline.load_config(path).avoid_cpus, [1])
        self.write({"avoid_cpus": [4, 5]})
        self.assertEqual(dlc_offline.load_config(path).avoid_cpus, [4, 5])

    def test_missing_gpu_folder_is_named(self):
        cfg = dlc_offline.OfflineConfig(pipeline="p_iter1", python="py", dlc_config="c",
                                        extra_site_packages=os.path.join(
                                            self._dir.name, "no_venv"))
        self.assertIn("machine_local.json", dlc_offline.gpu_folder_problem(cfg))
        cfg.extra_site_packages = self._dir.name
        self.assertIsNone(dlc_offline.gpu_folder_problem(cfg))
        cfg.extra_site_packages = ""
        self.assertIsNone(dlc_offline.gpu_folder_problem(cfg))

    def _config(self, data):
        path = os.path.join(self._dir.name, f"cfg_{len(os.listdir(self._dir.name))}.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def test_both_loaders_find_the_same_named_env_on_a_new_account(self):
        """The tracked interpreters are missing; envs of the same names exist on
        the running conda (another account), with no machine file."""
        new_conda = os.path.join(self._dir.name, "Users", "GY", "miniconda3")
        found = {}
        for env in ("dlclivegui", "DEEPLABCUT", "drieu_t_maze"):
            os.makedirs(os.path.join(new_conda, "envs", env))
            found[env] = os.path.join(new_conda, "envs", env, "python.exe")
            open(found[env], "w").close()
        old = os.path.join(self._dir.name, "Users", "Celine", "anaconda3", "envs")
        head = self._config({"python": os.path.join(old, "dlclivegui", "python.exe"),
                             "model_path": "m.pt"})
        offline = self._config({"pipeline": "p_iter1", "dlc_config": "c",
                                "python": os.path.join(old, "DEEPLABCUT", "python.exe")})
        with mock.patch.object(sys, "executable", found["drieu_t_maze"]):
            self.assertEqual(dlc_head_client.load_config(head).python,
                             found["dlclivegui"])
            self.assertEqual(dlc_offline.load_config(offline).python,
                             found["DEEPLABCUT"])

    def test_dlc_offline_overrides(self):
        self.write({"dlc_offline_python": "D:/dlc/python.exe",
                    "dlc_offline_extra_site_packages": "D:/venv/Lib/site-packages"})
        cfg = dlc_offline.load_config()
        self.assertEqual(cfg.python, "D:/dlc/python.exe")
        self.assertEqual(cfg.extra_site_packages, "D:/venv/Lib/site-packages")
        self.assertEqual(cfg.pipeline, "dlc_best_iter1")

    def test_without_a_local_file_the_tracked_offline_venv_is_kept(self):
        cfg = dlc_offline.load_config()
        with open(dlc_offline.DEFAULT_CONFIG, encoding="utf-8") as fh:
            tracked = json.load(fh)
        self.assertEqual(cfg.extra_site_packages, tracked["extra_site_packages"])


if __name__ == "__main__":
    unittest.main()
