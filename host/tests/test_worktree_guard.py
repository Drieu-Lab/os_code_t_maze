"""
test_worktree_guard.py - the records lookup refuses the live records when the
dev copy of the code (a git worktree) runs without its isolation settings
(docs/decisions/0260).

The default records folder is the code repo's sibling; for the dev worktree that
sibling is the LIVE records repo. A normal clone (the live rig checkout) must
resolve exactly as before.

Run from host/:  python -m unittest tests.test_worktree_guard
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tmaze import paths
from tmaze.core.records import animals


class WorktreeGuardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._saved = os.environ.pop(animals.RESOURCES_ENV, None)

    def tearDown(self):
        os.environ.pop(animals.RESOURCES_ENV, None)
        if self._saved is not None:
            os.environ[animals.RESOURCES_ENV] = self._saved
        self._tmp.cleanup()

    def _checkout(self, git: str) -> Path:
        root = self.base / git
        root.mkdir()
        if git == "worktree":
            (root / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        elif git == "clone":
            (root / ".git").mkdir()
        return root

    def _as(self, git: str):
        return mock.patch.object(animals, "is_worktree_checkout",
                                 return_value=(git == "worktree"))

    def test_is_worktree_checkout(self):
        self.assertTrue(paths.is_worktree_checkout(self._checkout("worktree")))
        self.assertFalse(paths.is_worktree_checkout(self._checkout("clone")))
        self.assertFalse(paths.is_worktree_checkout(self._checkout("no_git")))

    def test_live_clone_keeps_default_sibling(self):
        with self._as("clone"):
            self.assertIsNone(animals.dev_isolation_problem())
            self.assertEqual(animals.resources_root(), animals._DEFAULT_RESOURCES)

    def test_live_clone_with_override_unchanged(self):
        os.environ[animals.RESOURCES_ENV] = str(self.base / "elsewhere")
        with self._as("clone"):
            self.assertEqual(animals.resources_root(), str(self.base / "elsewhere"))

    def test_worktree_without_override_refuses(self):
        with self._as("worktree"):
            self.assertIn("dev_preflight.ps1", animals.dev_isolation_problem())
            with self.assertRaises(RuntimeError) as cm:
                animals.resources_root()
            self.assertIn("LIVE records", str(cm.exception))
            with self.assertRaises(RuntimeError):
                animals.animals_json_path()

    def test_worktree_with_override_uses_it(self):
        os.environ[animals.RESOURCES_ENV] = str(self.base / "scratch_res")
        with self._as("worktree"):
            self.assertIsNone(animals.dev_isolation_problem())
            self.assertEqual(animals.resources_root(), str(self.base / "scratch_res"))

    def test_empty_override_counts_as_unset(self):
        os.environ[animals.RESOURCES_ENV] = ""
        with self._as("clone"):
            self.assertEqual(animals.resources_root(), animals._DEFAULT_RESOURCES)
        with self._as("worktree"), self.assertRaises(RuntimeError):
            animals.resources_root()

    def test_real_git_check_through_the_lookup(self):
        # No stub of is_worktree_checkout: the code repo root itself is faked.
        for git, refuses in (("worktree", True), ("clone", False), ("no_git", False)):
            root = self._checkout(git)
            with mock.patch.object(paths, "repo_root", return_value=root), \
                    mock.patch.object(animals, "repo_root", return_value=root):
                if refuses:
                    with self.assertRaises(RuntimeError):
                        animals.resources_root()
                else:
                    self.assertEqual(animals.resources_root(),
                                     animals._DEFAULT_RESOURCES)


def _start_rig_check_line() -> str:
    bat = paths.host_dir() / "start_rig.bat"
    lines = [l for l in bat.read_text(encoding="utf-8").splitlines()
             if "dev_isolation_problem" in l and l.startswith("python -c")]
    assert len(lines) == 1, lines
    return lines[0]


@unittest.skipUnless(os.name == "nt", "start_rig.bat is Windows-only")
class StartRigPreCheckTest(unittest.TestCase):
    """The exact pre-check line from start_rig.bat, run in cmd: silent with exit
    0 when there is no problem, the message with exit 1 in a worktree without
    the variable. On the live clone the 'unset' case must also be silent."""

    def _run(self, resources):
        env = dict(os.environ)
        env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
        env["PYTHONPATH"] = str(paths.host_dir())
        env.pop(animals.RESOURCES_ENV, None)
        if resources is not None:
            env[animals.RESOURCES_ENV] = resources
        with tempfile.TemporaryDirectory() as d:
            bat = Path(d) / "precheck.bat"
            bat.write_text("@echo off\r\n" + _start_rig_check_line() + "\r\n",
                           encoding="utf-8")
            return subprocess.run(["cmd", "/c", str(bat)], cwd=str(paths.host_dir()),
                                  env=env, capture_output=True, timeout=60)

    def test_silent_when_variable_set(self):
        proc = self._run(str(Path(tempfile.gettempdir()) / "scratch_res"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout, b"")

    def test_unset_variable(self):
        proc = self._run(None)
        if paths.is_worktree_checkout():
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn(b"dev_preflight.ps1", proc.stdout)
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, b"")


if __name__ == "__main__":
    unittest.main()
