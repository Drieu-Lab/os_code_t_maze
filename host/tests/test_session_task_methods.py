"""
test_session_task_methods.py - the methods the Session panel asks of each
task tab (WP-4G0).

The Session panel (``session_controller``) records a session by asking the
Phase 3 tab or the Rules tab for things: is it armed, for which rat, where is
its data file, what settings ran. Today it asks cautiously - "does this tab
have a method of this name?" (``hasattr``) - and quietly skips the call when
the answer is no. That keeps the panel usable without a tab, but it also means
a method renamed in a tab would be skipped in silence: the bundle would simply
lack that piece, and no test would fail.

This file writes the list down and checks it both ways:

- every name on the list is a real method of the real tab, so a rename fails
  here;
- the list is complete: it is compared with the names ``session_controller.py``
  itself asks for, read from its source text, so a new call fails here until
  the list is updated.

WP-4G7 replaces the ``hasattr`` checks with one written task interface; the
lists below are its starting point, and the source-text check goes away with
the checks it reads.

Pure stdlib + imports of the three UI modules; needs no Tk display.

Run from host/:  python -m unittest tests.test_session_task_methods
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from tmaze.ui import session_controller
from tmaze.ui.phase3_controller import Phase3ControlView
from tmaze.ui.rules_view import RulesControlView

# Asked of both tabs, under the same name.
SHARED = (
    "is_armed", "armed_animal", "files_changed_since_arm",
    "set_session_context", "current_log_path", "archived_config")
# Asked of the Phase 3 tab only.
PHASE3_ONLY = (
    "set_intervention_sink", "cap_reached", "rearm_pending", "published_state",
    "armed_registry", "resolved_cue_mapping", "resolved_session_cap",
    "resolved_reward_policy", "current_excursion_path", "water_target",
    "restart_water", "reward_port")
# Asked of the Rules tab only.
RULES_ONLY = (
    "active_profile", "resolved_settings", "disarm", "session_reward_pulses",
    "pre_session_reward_pulses")

PHASE3_METHODS = SHARED + PHASE3_ONLY
RULES_METHODS = SHARED + RULES_ONLY

# The names session_controller.py uses for a tab: its two attributes, ``p3``
# (the Phase 3 tab, or None in a Rules session) and ``source`` (whichever tab
# the session's config copy comes from).
_TAB = {"self._phase3": ("phase3",), "p3": ("phase3",),
        "self._rules": ("rules",), "source": ("phase3", "rules")}
_TAB_RE = r"(self\._phase3|self\._rules|\bp3|\bsource)"
_ASKED = re.compile(_TAB_RE + r'\s*,\s*"(\w+)"\s*\)')     # hasattr(tab, "name")
_CALLED = re.compile(_TAB_RE + r"\.(\w+)\(")              # tab.name(
# Stop calls two Rules methods by name from a short list.
_BY_NAME = re.compile(
    r"for call in \(([^)]*)\):\s*try:\s*getattr\(self\._rules, call\)\(\)")
_ANY_GETATTR = re.compile(r"getattr\(\s*" + _TAB_RE + r"\b")


def _names_the_panel_asks_for() -> dict:
    """``{"phase3": {...}, "rules": {...}}``: every method name the Session
    panel's source asks a tab for or calls on it."""
    text = Path(session_controller.__file__).read_text(encoding="utf-8")
    found = {"phase3": set(), "rules": set()}
    for pattern in (_ASKED, _CALLED):
        for tab, name in pattern.findall(text):
            for which in _TAB[tab]:
                found[which].add(name)
    by_name = _BY_NAME.findall(text)
    for group in by_name:
        found["rules"].update(re.findall(r'"(\w+)"', group))
    # Exactly the one by-name loop above: another ``getattr`` on a tab would
    # be a call this reader cannot see.
    if len(by_name) != 1 or len(_ANY_GETATTR.findall(text)) != 1:
        raise AssertionError(
            "session_controller.py reaches a tab method through getattr in a "
            "way this test does not read; update _names_the_panel_asks_for")
    return found


class SessionTaskMethodsTest(unittest.TestCase):

    def test_the_lists_have_the_counted_sizes(self):
        # 18 of Phase 3 and 11 of Rules, 23 names in all (counted 2026-12-09).
        self.assertEqual(len(set(PHASE3_METHODS)), 18)
        self.assertEqual(len(set(RULES_METHODS)), 11)
        self.assertEqual(len(set(PHASE3_METHODS) | set(RULES_METHODS)), 23)

    def test_every_name_is_a_method_of_the_real_phase3_tab(self):
        for name in PHASE3_METHODS:
            self.assertTrue(callable(getattr(Phase3ControlView, name, None)),
                            msg=f"Phase3ControlView has no method {name}")

    def test_every_name_is_a_method_of_the_real_rules_tab(self):
        for name in RULES_METHODS:
            self.assertTrue(callable(getattr(RulesControlView, name, None)),
                            msg=f"RulesControlView has no method {name}")

    def test_the_lists_hold_every_name_the_panel_asks_for(self):
        found = _names_the_panel_asks_for()
        self.assertEqual(found["phase3"], set(PHASE3_METHODS))
        self.assertEqual(found["rules"], set(RULES_METHODS))


if __name__ == "__main__":
    unittest.main()
