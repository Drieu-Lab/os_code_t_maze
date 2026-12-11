"""
test_cue_calibration_view.py - the Cue calibration page names a phase3.json it
could not use, instead of silently showing defaults (docs/decisions/0271).

Run from host/:  python -m unittest tests.test_cue_calibration_view
"""

from __future__ import annotations

import os
import shutil
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tmaze.core import config_problems
from tmaze.core.cue_command import CueStimulus
from tmaze.core.phase3.phase3_config import default_config, save_phase3_config
from tmaze.ui import cue_calibration_view as view_mod

_MISSING = ("the file is missing (restore it with: git checkout -- "
            "host/phase3.json)")


class ReadPhase3ForCuesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_cue_cal_view_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = os.path.join(self.tmp, "phase3.json")

    def test_a_good_file_has_no_problem_and_its_tones(self):
        cfg = default_config()
        cfg["sequence"]["high_tone_hz"] = 9000
        cfg["sequence"]["low_tone_hz"] = 3000
        cfg["cue"]["am_fast_hz"] = 16.0
        save_phase3_config(self.path, cfg)
        loaded, problem = view_mod.read_phase3_for_cues(self.path)
        self.assertEqual(problem, "")
        self.assertEqual(view_mod._phase3_cue_freqs(loaded),
                         [("HIGH", 9000), ("LOW", 3000)])
        self.assertEqual(view_mod.phase3_am_rates(loaded)[0], 16.0)

    def test_a_missing_file_is_named_and_gives_the_defaults(self):
        loaded, problem = view_mod.read_phase3_for_cues(self.path)
        self.assertEqual(problem, _MISSING)
        seq = default_config()["sequence"]
        self.assertEqual(view_mod._phase3_cue_freqs(loaded),
                         [("HIGH", int(seq["high_tone_hz"])),
                          ("LOW", int(seq["low_tone_hz"]))])

    def test_a_broken_file_is_named_and_gives_the_firmware_tones(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("{oops")
        loaded, problem = view_mod.read_phase3_for_cues(self.path)
        self.assertIsNone(loaded)
        self.assertTrue(problem.startswith("JSONDecodeError: "), msg=problem)
        self.assertEqual(view_mod._phase3_cue_freqs(loaded or {}),
                         [("HIGH", 8000), ("LOW", 4000)])
        st = CueStimulus()
        self.assertEqual(view_mod.phase3_am_rates(loaded or {}),
                         (st.am_fast_hz, st.am_slow_hz))

    def test_a_file_phase3_would_refuse_is_named_and_keeps_its_tones(self):
        """A file that parses but fails Phase 3's strict check (a bad value,
        an unknown key) is named, and the page still offers the file's tones,
        as it did before the warning existed."""
        cfg = default_config()
        cfg["sequence"]["high_tone_hz"] = 9000
        cfg["cue"]["min_confidense"] = 0.5                 # a typo
        save_phase3_config(self.path, cfg)
        loaded, problem = view_mod.read_phase3_for_cues(self.path)
        self.assertIn("cue.min_confidense", problem)
        self.assertEqual(view_mod._phase3_cue_freqs(loaded)[0], ("HIGH", 9000))

        cfg = default_config()
        cfg["cue"]["am_fast_hz"] = 500                     # out of range
        save_phase3_config(self.path, cfg)
        loaded, problem = view_mod.read_phase3_for_cues(self.path)
        self.assertEqual(problem,
                         "ValueError: cue.am_fast_hz must be in [1, 128] Hz")
        st = CueStimulus()
        self.assertEqual(view_mod.phase3_am_rates(loaded),
                         (st.am_fast_hz, st.am_slow_hz))

    def test_the_manual_cue_buttons_read_the_same_rates_as_before(self):
        """phase3_am_rates() with no argument (the manual AM buttons) still
        reads the file and falls back to the built-in rates without a word."""
        with mock.patch.object(view_mod, "host_dir", lambda: Path(self.tmp)):
            st = CueStimulus()
            self.assertEqual(view_mod.phase3_am_rates(),
                             (st.am_fast_hz, st.am_slow_hz))
            with open(self.path, "w", encoding="utf-8") as fh:
                fh.write("{oops")
            self.assertEqual(view_mod.phase3_am_rates(),
                             (st.am_fast_hz, st.am_slow_hz))
        self.assertEqual(config_problems.get("phase3.json"), None)

    def test_the_warning_line(self):
        self.assertEqual(
            view_mod.phase3_problem_line(_MISSING),
            f"\u26a0 phase3.json could not be used ({_MISSING}). Phase 3 will "
            "not arm until it is fixed; the tones and AM rates shown here may "
            "not be the ones it plays.")


class CueCalibrationPageTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:            # no display (headless CI)
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.tmp = tempfile.mkdtemp(prefix="test_cue_cal_page_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = mock.patch.object(view_mod, "host_dir", lambda: Path(self.tmp))
        p.start()
        self.addCleanup(p.stop)

    def _page(self):
        page = view_mod.CueCalibrationView(
            self.root, send=lambda _cmd: None,
            config_path=os.path.join(self.tmp, "cue_calibration.json"))
        self.addCleanup(page.close)
        return page

    def test_a_missing_phase3_json_is_named_on_the_page(self):
        page = self._page()
        self.assertEqual(page._phase3_warn_var.get(),
                         view_mod.phase3_problem_line(_MISSING))

    def test_a_broken_phase3_json_is_named_on_the_page(self):
        with open(os.path.join(self.tmp, "phase3.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{oops")
        page = self._page()
        self.assertTrue(page._phase3_warn_var.get().startswith(
            "\u26a0 phase3.json could not be used (JSONDecodeError: "))
        self.assertEqual([hz for _label, hz in page._cues], [8000, 4000])

    def test_a_good_phase3_json_shows_no_warning(self):
        save_phase3_config(os.path.join(self.tmp, "phase3.json"),
                           default_config())
        self.assertEqual(self._page()._phase3_warn_var.get(), "")


if __name__ == "__main__":
    unittest.main()
