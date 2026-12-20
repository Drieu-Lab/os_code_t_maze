"""Tests for the Rig-view trial-control bar's enable rules (tmaze.ui.trial_control_bar).

Focus: which buttons exist and when they are enabled. Repeat and Back were
removed (docs/decisions/0304, 0305), so the ADR-0187 block guard no longer has
a button to disable.

These drive the pure ``_refresh()`` against a fake published snapshot, so they
assert the button state without a live session. Skipped cleanly when Tk has no
display (headless CI)."""

from __future__ import annotations

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import tkinter as tk

from tmaze.ui.trial_control_bar import TrialControlBar


def _state(**over):
    """A fake Phase3StateSnapshot with the fields _refresh reads (defaults =
    an armed, mid-run, balanced, no-block session)."""
    base = dict(
        armed=True,
        current_index=2,
        generator="balanced",
        debias_state="NORMAL",
        active_kind="",
        probe_enabled=False,
        probe_armed=True,
        probe_state="NORMAL",
    )
    base.update(over)
    return types.SimpleNamespace(**base)


class TestTrialControlBarEnable(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:            # no display (headless CI)
            raise unittest.SkipTest(f"Tk unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self._snap = _state()
        # No-op callbacks; poll disabled (we call _refresh directly).
        self.bar = TrialControlBar(
            self.root,
            callbacks={k: (lambda: None) for k in
                       ("skip", "extend",
                        "pause", "debias", "alt", "probe")},
            state_getter=lambda: self._snap,
            paused_getter=lambda: False,
            poll_ms=10_000_000)
        self.addCleanup(self.bar.close)

    def _btn_state(self, key: str) -> str:
        return str(self.bar._buttons[key].cget("state"))

    def _refresh_with(self, **over) -> None:
        self._snap = _state(**over)
        self.bar._refresh()

    def test_normal_balanced_run_allows_skip_and_extend(self):
        self._refresh_with()  # armed, balanced, NORMAL
        self.assertEqual(self._btn_state("skip"), "normal")
        self.assertEqual(self._btn_state("extend"), "normal")

    def test_final_results_disable_every_edit(self):
        self._refresh_with(armed=False, finished=True, probe_enabled=True)
        for name in self.bar._buttons:
            self.assertEqual(self._btn_state(name), "disabled", name)

    def test_there_is_no_restart_button(self):
        """DC06c (docs/decisions/0298): Stop then Start replaces Restart."""
        self.assertNotIn("restart", self.bar._buttons)

    def test_active_block_keeps_skip_and_extend(self):
        # Skip / +Trials stay live so the operator can still steer a block.
        self._refresh_with(generator="intervention_blocks",
                           debias_state="INTERVENTION", active_kind="side_bias")
        self.assertEqual(self._btn_state("skip"), "normal")
        self.assertEqual(self._btn_state("extend"), "normal")

    def test_there_is_no_back_or_repeat_button(self):
        """Back and Repeat were removed (owner, 2026-12-16; docs/decisions/0304,
        0305): each could replace an attempt whose return or collection was
        still going on."""
        self.assertNotIn("back", self.bar._buttons)
        self.assertNotIn("repeat", self.bar._buttons)

    def test_disarmed_disables_edits_regardless(self):
        self._refresh_with(armed=False)
        self.assertEqual(self._btn_state("skip"), "disabled")
        self.assertEqual(self._btn_state("extend"), "disabled")

    def test_horizontal_bar_has_the_same_buttons_pause_last(self):
        """ADR-0330: the camera layout's action bar uses the same buttons and
        enable rules in one row, Pause last beside Stop."""
        row = TrialControlBar(
            self.root, callbacks={k: (lambda: None) for k in self.bar._buttons},
            state_getter=lambda: self._snap, paused_getter=lambda: True,
            poll_ms=10_000_000, horizontal=True)
        self.addCleanup(row.close)
        self.assertEqual(set(row._buttons), set(self.bar._buttons))
        columns = {k: int(b.grid_info()["column"]) for k, b in row._buttons.items()}
        self.assertEqual(max(columns, key=columns.get), "pause")
        self.assertEqual({int(b.grid_info()["row"]) for b in row._buttons.values()},
                         {0})
        row._refresh()
        self.assertEqual(str(row._buttons["skip"].cget("state")), "normal")
        self.assertEqual(row._buttons["pause"].cget("text"), "Resume")


if __name__ == "__main__":
    unittest.main()
