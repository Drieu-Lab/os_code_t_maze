"""
test_dev_isolation.py - the dev worktree's isolation from live data
(docs/decisions/0259).

``paths.paths_outside`` is the pure check behind ``host/dev_preflight.ps1``'s
last step. The preflight test runs the real script in a fresh PowerShell with
the isolation variables removed, so it proves the script itself sets them; it
skips on the live checkout and off Windows.

Run from host/:  python -m unittest tests.test_dev_isolation
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tmaze import paths

_ISOLATION_VARS = ("PYTHONPATH", "OS_CODE_T_MAZE_RESOURCES", "TMAZE_RECORDINGS_DIR",
                   "TMAZE_RECORDINGS_ARCHIVES", "TMAZE_DERIVATIVES_DIR",
                   "OS_CODE_T_MAZE")


class PathsOutsideTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.dev = base / "os_code_t_maze_dev"
        self.scratch = base / "_dev_scratch"
        self.live = base / "os_code_t_maze_resources"

    def tearDown(self):
        self._tmp.cleanup()

    def test_inside_either_root_is_allowed(self):
        locs = [("write", self.scratch / "recordings" / "phase3_recordings"),
                ("records", self.scratch / "os_code_t_maze_resources"),
                ("dev", self.dev / "host")]
        self.assertEqual(paths.paths_outside(locs, [self.dev, self.scratch]), [])

    def test_root_itself_is_inside(self):
        self.assertEqual(paths.paths_outside([("x", self.scratch)], [self.scratch]), [])

    def test_sibling_with_shared_prefix_is_outside(self):
        # "os_code_t_maze_dev_old" starts with the dev folder's name but is not in it.
        other = Path(str(self.dev) + "_old") / "host"
        self.assertEqual(paths.paths_outside([("x", other)], [self.dev]),
                         [("x", other)])

    def test_live_records_are_outside(self):
        bad = ("records", self.live)
        self.assertEqual(paths.paths_outside([bad], [self.dev, self.scratch]), [bad])

    @unittest.skipUnless(os.name == "nt", "drive letters are Windows-only")
    def test_other_drive_is_outside(self):
        bad = ("scan", Path(r"Z:\Ravi\phase3_recordings"))
        self.assertEqual(paths.paths_outside([bad], [r"C:\work"]), [bad])

    def test_blank_roots_allow_nothing(self):
        loc = ("x", self.scratch)
        self.assertEqual(paths.paths_outside([loc], ["", "  "]), [loc])


_PROBE = """\
import json, os
from tmaze import paths
from tmaze.core.records import animals
print("PROBE " + json.dumps({
    "env": {k: os.environ.get(k) for k in %r},
    "scan": [str(p) for p in paths.phase3_recordings_roots()],
    "derived": str(paths.derivatives_root()),
    "records": animals.resources_root(),
}))
""" % (_ISOLATION_VARS,)


def _skip_reason(repo: Path, scratch: Path):
    if os.name != "nt" or shutil.which("powershell") is None:
        return "Windows PowerShell only"
    if not (repo / ".git").is_file():
        return "not the dev worktree (the preflight refuses the live checkout)"
    if not (scratch / "recordings").is_dir():
        return "no _dev_scratch next to this worktree"
    return None


class PreflightScriptTest(unittest.TestCase):
    def test_preflight_sets_every_isolation_variable(self):
        repo = paths.repo_root()
        scratch = repo.parent / "_dev_scratch"
        why = _skip_reason(repo, scratch)
        if why:
            self.skipTest(why)
        with tempfile.TemporaryDirectory() as d:
            probe = Path(d) / "probe.py"
            probe.write_text(_PROBE, encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if k not in _ISOLATION_VARS}
            script = (f". '{repo / 'host' / 'dev_preflight.ps1'}' -AllowDirty "
                      f"-CondaEnv '{Path(sys.executable).parent}'; "
                      f"python '{probe}'")
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-Command", script],
                cwd=str(repo), env=env, capture_output=True, text=True, timeout=120)
        self.assertIn("PREFLIGHT OK", proc.stdout, proc.stdout + proc.stderr)
        line = next(l for l in proc.stdout.splitlines() if l.startswith("PROBE "))
        got = json.loads(line[len("PROBE "):])

        def same(a, b):
            return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

        env_out = got["env"]
        self.assertTrue(same(env_out["OS_CODE_T_MAZE"], repo))
        self.assertTrue(same(env_out["TMAZE_DERIVATIVES_DIR"], scratch / "derivatives"))
        self.assertTrue(same(env_out["OS_CODE_T_MAZE_RESOURCES"],
                             scratch / "os_code_t_maze_resources"))
        self.assertIsNotNone(env_out["TMAZE_RECORDINGS_ARCHIVES"])
        self.assertEqual(len(got["scan"]), 1, got["scan"])
        self.assertTrue(same(got["scan"][0], scratch / "recordings" / "phase3_recordings"))
        self.assertTrue(same(got["derived"], scratch / "derivatives"))
        self.assertTrue(same(got["records"], scratch / "os_code_t_maze_resources"))


if __name__ == "__main__":
    unittest.main()
