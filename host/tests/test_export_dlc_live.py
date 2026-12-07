"""
test_export_dlc_live.py - the default training folder comes from
host/dlc_offline.json, not a path of its own (docs/decisions/0258). No torch:
only the folder lookup is tested.

Run from host/:  python -m unittest tests.test_export_dlc_live
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from tmaze.tools import export_dlc_live as E


class TestDefaultTrainDir(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.root = self._dir.name
        self.project = os.path.join(self.root, "proj")
        os.makedirs(self.project)
        self.dlc_config = os.path.join(self.project, "config.yaml")
        self._yaml(iteration=1)
        for it, name in ((1, "mOct7-trainset95shuffle1"), (1, "mOct7-trainset95shuffle10"),
                         (0, "mOct7-trainset95shuffle1")):
            os.makedirs(os.path.join(self.project, "dlc-models-pytorch",
                                     f"iteration-{it}", name, "train"))

    def _yaml(self, iteration):
        with open(self.dlc_config, "w", encoding="utf-8") as fh:
            fh.write(f"Task: m\niteration: {iteration}\nsnapshotindex: -1\n")

    def _offline(self, **kw):
        path = os.path.join(self.root, "dlc_offline.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(dict({"dlc_config": self.dlc_config, "shuffle": 1}, **kw), fh)
        return path

    def test_current_iteration_and_shuffle(self):
        got = E.default_train_dir(self._offline())
        self.assertEqual(got, os.path.join(self.project, "dlc-models-pytorch",
                                           "iteration-1", "mOct7-trainset95shuffle1",
                                           "train"))
        self.assertIn("shuffle10", E.default_train_dir(self._offline(shuffle=10)))

    def test_none_when_it_cannot_tell(self):
        self._yaml(iteration=2)                                  # no such folder
        self.assertIsNone(E.default_train_dir(self._offline()))
        self.assertIsNone(E.default_train_dir(
            self._offline(dlc_config=os.path.join(self.root, "gone.yaml"))))
        self.assertIsNone(E.default_train_dir(os.path.join(self.root, "none.json")))

    def test_no_personal_path_in_the_tool(self):
        with open(E.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("Ravi", src)
        self.assertNotIn("Celine", src)


if __name__ == "__main__":
    unittest.main()
