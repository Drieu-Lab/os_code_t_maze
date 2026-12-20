"""``host/make_desktop_shortcuts.ps1``: each shortcut runs a launcher, with
``--profile`` when one is given (docs/decisions/0319)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tmaze import paths

SCRIPT = paths.host_dir() / "make_desktop_shortcuts.ps1"
ENV = Path(sys.prefix)
CONDA_ROOT = ENV.parent.parent


def _runnable() -> bool:
    return (os.name == "nt" and shutil.which("powershell") is not None
            and ENV.parent.name == "envs"
            and (CONDA_ROOT / "Scripts" / "activate.bat").is_file())


def _run(desktop: str, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-Desktop", desktop, "-CondaRoot", str(CONDA_ROOT), "-CondaEnv", ENV.name, *extra],
        capture_output=True, text=True, timeout=60)


def _shortcuts(desktop: str) -> dict:
    script = ("$s = New-Object -ComObject WScript.Shell; $o = @{}; "
              f"Get-ChildItem '{desktop}' -Filter *.lnk | ForEach-Object "
              "{ $o[$_.BaseName] = $s.CreateShortcut($_.FullName).Arguments }; "
              "$o | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                         capture_output=True, text=True, timeout=60, check=True).stdout
    return json.loads(out) if out.strip() else {}


@unittest.skipUnless(_runnable(), "needs Windows PowerShell and a conda env")
class MakeDesktopShortcutsTest(unittest.TestCase):
    def setUp(self):
        self.desktop = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.desktop, True)

    def test_shared_launcher_chooses_profile_at_runtime(self):
        proc = _run(self.desktop, "-Launcher", "-Port", "COM5")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = _shortcuts(self.desktop)
        self.assertEqual(list(got), ["T-maze"])
        self.assertIn(f'activate.bat" {ENV.name} && python -m tmaze.ui.launcher --port COM5',
                      got["T-maze"])
        self.assertNotIn("--profile", got["T-maze"])

    def test_launcher_refuses_fixed_profile(self):
        proc = _run(self.desktop, "-Launcher", "-Profile", "RJ")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(os.listdir(self.desktop), [])

    def test_a_profile_set_passes_the_initials_to_both_launchers(self):
        proc = _run(self.desktop, "-Profile", "RJ", "-Port", "COM5")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = _shortcuts(self.desktop)
        self.assertEqual(sorted(got), ["T-maze Records Manager (RJ)", "T-maze Rig (RJ)"])
        self.assertIn('start_rig.bat" --profile RJ COM5 ||', got["T-maze Rig (RJ)"])
        self.assertIn('start_records.bat" --profile RJ ||', got["T-maze Records Manager (RJ)"])
        self.assertIn(f"activate.bat\" {ENV.name} &&", got["T-maze Rig (RJ)"])

    def test_without_a_profile_the_launchers_get_none(self):
        proc = _run(self.desktop)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = _shortcuts(self.desktop)
        self.assertEqual(sorted(got), ["T-maze Records Manager", "T-maze Rig"])
        self.assertNotIn("--profile", got["T-maze Rig"] + got["T-maze Records Manager"])
        self.assertIn('start_records.bat" ||', got["T-maze Records Manager"])

    def test_initials_that_a_launcher_would_refuse_make_no_shortcut(self):
        proc = _run(self.desktop, "-Profile", "G Y")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(os.listdir(self.desktop), [])


if __name__ == "__main__":
    unittest.main()
