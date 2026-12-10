"""
test_session_task_methods.py - every task tab answers the whole task
interface (WP-4G0, WP-4G7).

The Session panel (``session_controller``) records a session by asking the
task tab - Phase 3 or Rules - the questions written down once in
``task_interface.SessionTask`` (docs/decisions/0265). The panel no longer
checks whether a tab has a method before calling it, so a method renamed or
missing in a tab would now fail at Start. This file catches that first: the
Phase 3 tab, the Rules tab and the "no task" stand-in each have every name of
``task_interface.TASK_METHODS``, and the list matches the Protocol.

Pure stdlib + imports of the two UI modules; needs no Tk display.

Run from host/:  python -m unittest tests.test_session_task_methods
"""

from __future__ import annotations

import unittest

from tmaze.core.session import session_meta, task_interface
from tmaze.ui.phase3_controller import Phase3ControlView
from tmaze.ui.rules_view import RulesControlView


class SessionTaskMethodsTest(unittest.TestCase):

    def test_the_list_is_the_protocol(self):
        declared = {name for name, value in vars(
            task_interface.SessionTask).items()
            if callable(value) and not name.startswith("_")}
        self.assertEqual(declared, set(task_interface.TASK_METHODS))
        self.assertEqual(len(task_interface.TASK_METHODS), 16)

    def test_both_tabs_and_the_stand_in_answer_every_name(self):
        for task in (Phase3ControlView, RulesControlView,
                     task_interface.NoTask):
            for name in task_interface.TASK_METHODS:
                self.assertTrue(callable(getattr(task, name, None)),
                                msg=f"{task.__name__} has no method {name}")

    def test_each_tab_names_its_mode(self):
        self.assertEqual(Phase3ControlView.mode, session_meta.MODE_PHASE3)
        self.assertEqual(RulesControlView.mode, session_meta.MODE_RULES)


if __name__ == "__main__":
    unittest.main()
