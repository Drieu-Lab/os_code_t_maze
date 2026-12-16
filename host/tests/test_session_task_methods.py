"""
test_session_task_methods.py - every task tab answers the whole task
interface (WP-4G0, WP-4G7).

The Session panel (``session_controller``) records a session by asking the
task tab - Phase 3 or Rules - the questions written down once in
``task_interface.SessionTask`` (docs/decisions/0265). The panel no longer
checks whether a tab has a method before calling it, so a method renamed or
missing in a tab would now fail at Start. This file catches that first: the
Phase 3 tab, the Rules tab and the "no task" stand-in each have every name of
``task_interface.TASK_METHODS``, the list matches the Protocol, and the
panel asks no name that is not on it.

Pure stdlib + imports of the two UI modules; needs no Tk display.

Run from host/:  python -m unittest tests.test_session_task_methods
"""

from __future__ import annotations

import ast
import os
import unittest

from tmaze.core.session import session_meta, task_interface
from tmaze.ui import session_controller
from tmaze.ui.phase3_controller import Phase3ControlView
from tmaze.ui.rules_view import RulesControlView


class SessionTaskMethodsTest(unittest.TestCase):

    def test_the_list_is_the_protocol(self):
        declared = {name for name, value in vars(
            task_interface.SessionTask).items()
            if callable(value) and not name.startswith("_")}
        self.assertEqual(declared, set(task_interface.TASK_METHODS))
        self.assertEqual(len(task_interface.TASK_METHODS), 24)  # Start only (ADR-0299)

    def test_both_tabs_and_the_stand_in_answer_every_name(self):
        for task in (Phase3ControlView, RulesControlView,
                     task_interface.NoTask):
            for name in task_interface.TASK_METHODS:
                self.assertTrue(callable(getattr(task, name, None)),
                                msg=f"{task.__name__} has no method {name}")

    def test_each_tab_names_its_mode(self):
        self.assertEqual(Phase3ControlView.mode, session_meta.MODE_PHASE3)
        self.assertEqual(RulesControlView.mode, session_meta.MODE_RULES)

    def test_the_panel_asks_only_names_on_the_list(self):
        """The panel looks a method up before its error guard runs, so a
        name it asks that is not on the list would escape the click. It
        holds a task tab only in variables named ``task`` or ``tab``."""
        path = os.path.join(os.path.dirname(session_controller.__file__),
                            "session_controller.py")
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        asked = {node.attr for node in ast.walk(tree)
                 if isinstance(node, ast.Attribute)
                 and (isinstance(node.value, ast.Name) and node.value.id in ("task", "tab")
                      or ast.unparse(node.value) == "self._session_task()")}
        allowed = set(task_interface.TASK_METHODS) | {"mode"}
        self.assertEqual(asked - allowed, set())
        self.assertEqual(asked, allowed)   # and every name is still used


if __name__ == "__main__":
    unittest.main()
