"""
test_experimenter_profiles.py - headless tests for experimenter launch profiles.

Covers ``host/experimenter_profiles/<INITIALS>.json`` in ``tmaze.paths``
(docs/decisions/0319): without a profile nothing changes; a profile's write,
scan and archive folders replace rig_prefs.json and recordings_roots.json; a
named profile that cannot be used never falls back to the shared folders; the
registry has one folder per profile; and the launch check.

The profile folder, the roots config and rig_prefs.json are redirected to a
temp dir so the dev machine's real files can't leak in.

Run from host/:  python -m unittest tests.test_experimenter_profiles
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tmaze import paths


class _ProfileFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        d = Path(self._tmp.name)
        self._dir = d / "experimenter_profiles"
        self._dir.mkdir()
        self._cfg = d / "recordings_roots.json"
        self._prefs = d / "rig_prefs.json"
        self._patches = [
            mock.patch.object(paths, "experimenter_profiles_dir",
                              return_value=self._dir),
            mock.patch.object(paths, "recordings_roots_config_path",
                              return_value=self._cfg),
            mock.patch.object(paths, "prefs_path", return_value=self._prefs),
            # As on the live checkout; TestLaunchCheck covers the dev worktree.
            mock.patch.object(paths, "is_worktree_checkout", return_value=False),
        ]
        for p in self._patches:
            p.start()
        self._saved = {k: os.environ.pop(k, None)
                       for k in (paths._RECORDINGS_ENV,
                                 paths._RECORDINGS_ARCHIVES_ENV,
                                 paths._PROFILE_ENV)}
        os.environ[paths._RECORDINGS_ENV] = r"D:\shared"
        paths.clear_experimenter_profile_cache()
        # The shared settings a profile must replace.
        self._prefs.write_text(json.dumps({"recordings_base": r"D:\pref"}),
                               encoding="utf-8")
        self._cfg.write_text(json.dumps({"primary": r"E:\shared_scan",
                                         "archives": [r"Z:\shared_arch"]}),
                             encoding="utf-8")

    def tearDown(self):
        for p in self._patches:
            p.stop()
        for k, v in self._saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        paths.clear_experimenter_profile_cache()
        self._tmp.cleanup()

    def _profile(self, name, obj):
        (self._dir / f"{name}.json").write_text(
            obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")

    def _launch(self, name):
        os.environ[paths._PROFILE_ENV] = name
        paths.clear_experimenter_profile_cache()


class TestNoProfile(_ProfileFixture):
    def test_shared_settings_apply_unchanged(self):
        self.assertIsNone(paths.active_experimenter_profile())
        self.assertEqual(paths.active_experimenter_profile_name(), "")
        self.assertEqual(str(paths.camera_output_dir()), r"D:\pref")
        self.assertEqual(str(paths.scan_primary_root()), r"E:\shared_scan")
        self.assertEqual([str(p) for p in paths.phase3_recordings_archives()],
                         [r"Z:\shared_arch"])
        self.assertEqual(paths.registry_output_dir(),
                         paths.host_dir() / "data" / "phase3_recordings")
        self.assertIsNone(paths.experimenter_profile_problem())

    def test_blank_variable_is_no_profile(self):
        self._launch("  ")
        self.assertIsNone(paths.active_experimenter_profile())


class TestProfileFolders(_ProfileFixture):
    def test_profile_replaces_write_scan_and_archives(self):
        self._profile("GY", {"recordings_base": r"G:\gy",
                             "scan_primary": r"G:\gy_scan",
                             "archives": [r"Y:\gy_old"]})
        self._launch("GY")
        self.assertEqual(str(paths.camera_output_dir()), r"G:\gy")
        self.assertEqual(str(paths.phase3_recordings_root()),
                         os.path.join(r"G:\gy", "phase3_recordings"))
        self.assertEqual(str(paths.scan_primary_root()), r"G:\gy_scan")
        self.assertEqual([str(p) for p in paths.phase3_recordings_roots()],
                         [r"G:\gy_scan",
                          os.path.join(r"G:\gy", "phase3_recordings"),
                          r"Y:\gy_old"])

    def test_records_manager_integrity_scan_sees_the_write_folder_too(self):
        """A profile whose scan folder differs from its write folder: the
        Records Manager's on-disk inventory holds the sessions of both, as
        the registry builder does."""
        from tmaze.ui import records_manager as RM
        base = Path(self._tmp.name)
        write = base / "gy" / "phase3_recordings" / "600_20261217_090000"
        scan = base / "gy_scan" / "600_20261217_130000"
        for bundle in (write, scan):
            bundle.mkdir(parents=True)
            (bundle / f"session_{bundle.name}.json").write_text("{}", encoding="utf-8")
        self._profile("GY", {"recordings_base": str(base / "gy"),
                             "scan_primary": str(base / "gy_scan")})
        self._launch("GY")
        self.assertEqual(RM.RecordsManager._scan_on_disk(object()),
                         {write.name, scan.name})

    def test_no_scan_primary_scans_the_write_folder_and_no_shared_archives(self):
        self._profile("GY", {"recordings_base": r"G:\gy"})
        self._launch("GY")
        self.assertEqual(str(paths.scan_primary_root()),
                         os.path.join(r"G:\gy", "phase3_recordings"))
        self.assertEqual(paths.phase3_recordings_archives(), [])

    def test_archives_env_override_still_wins(self):
        self._profile("GY", {"recordings_base": r"G:\gy",
                             "archives": [r"Y:\gy_old"]})
        self._launch("GY")
        os.environ[paths._RECORDINGS_ARCHIVES_ENV] = ""
        self.assertEqual(paths.phase3_recordings_archives(), [])

    def test_registry_has_its_own_folder(self):
        self._profile("GY", {"recordings_base": r"G:\gy"})
        self._launch("GY")
        self.assertEqual(paths.registry_output_dir(),
                         paths.host_dir() / "data" / "phase3_recordings" / "GY")

    def test_an_edited_file_applies_at_the_next_launch(self):
        self._profile("GY", {"recordings_base": r"G:\gy"})
        self._launch("GY")
        self.assertEqual(str(paths.camera_output_dir()), r"G:\gy")
        self._profile("GY", {"recordings_base": r"G:\moved"})
        self.assertEqual(str(paths.camera_output_dir()), r"G:\gy")
        paths.clear_experimenter_profile_cache()
        self.assertEqual(str(paths.camera_output_dir()), r"G:\moved")


class TestUnusableProfile(_ProfileFixture):
    def _assert_refused(self, name, needle):
        self._launch(name)
        with self.assertRaises(paths.ExperimenterProfileError) as ctx:
            paths.camera_output_dir()
        self.assertIn(needle, str(ctx.exception))
        # Never the shared folders instead.
        with self.assertRaises(paths.ExperimenterProfileError):
            paths.phase3_recordings_roots()
        problem = paths.experimenter_profile_problem()
        self.assertIsNotNone(problem)
        self.assertIn(needle, problem)

    def test_missing_file(self):
        self._assert_refused("GY", "does not exist")

    def test_unreadable_file(self):
        self._profile("GY", "{nope")
        self._assert_refused("GY", "could not be read")

    def test_not_an_object(self):
        self._profile("GY", ["G:\\gy"])
        self._assert_refused("GY", "not a JSON object")

    def test_missing_write_folder(self):
        self._profile("GY", {"archives": []})
        self._assert_refused("GY", "'recordings_base' is missing")

    def test_relative_folder(self):
        self._profile("GY", {"recordings_base": r"G:\gy",
                             "archives": ["old_sessions"]})
        self._assert_refused("GY", "full folder path")

    def test_archives_not_a_list(self):
        self._profile("GY", {"recordings_base": r"G:\gy", "archives": r"Y:\a"})
        self._assert_refused("GY", "must be a list")

    def test_name_that_is_not_initials(self):
        self._assert_refused(r"..\GY", "initials")


class TestLaunchCheck(_ProfileFixture):
    def setUp(self):
        super().setUp()
        self._profile("GY", {"recordings_base": r"G:\gy"})
        self._ops = mock.patch(
            "tmaze.core.records.operators.load_operators",
            return_value=["RJ", "GY"])
        self._ops.start()

    def tearDown(self):
        self._ops.stop()
        super().tearDown()

    def test_listed_operator_passes_case_insensitively(self):
        self._launch("GY")
        self.assertIsNone(paths.experimenter_profile_problem())
        self._profile("gy", {"recordings_base": r"G:\gy"})
        self._launch("gy")
        self.assertIsNone(paths.experimenter_profile_problem())

    def test_initials_not_in_operators_are_refused(self):
        self._profile("ZZ", {"recordings_base": r"G:\zz"})
        self._launch("ZZ")
        self.assertIn("not in", paths.experimenter_profile_problem())

    def test_dev_worktree_refuses_folders_outside_scratch(self):
        from tmaze.core.records.animals import RESOURCES_ENV
        scratch = os.path.join(self._tmp.name, "_dev_scratch")
        with mock.patch.object(paths, "is_worktree_checkout",
                               return_value=True), \
                mock.patch.dict(os.environ, {RESOURCES_ENV: os.path.join(
                    scratch, "os_code_t_maze_resources")}):
            self._launch("GY")
            self.assertIn("outside the dev scratch",
                          paths.experimenter_profile_problem())
            # Tools started without a launcher are refused the same way.
            with self.assertRaises(paths.ExperimenterProfileError):
                paths.camera_output_dir()
            self._profile("GY", {"recordings_base": os.path.join(scratch, "gy")})
            self._launch("GY")
            self.assertIsNone(paths.experimenter_profile_problem())
            self.assertEqual(str(paths.camera_output_dir()),
                             os.path.join(scratch, "gy"))


if __name__ == "__main__":
    unittest.main()
