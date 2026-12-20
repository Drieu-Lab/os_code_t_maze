"""ADR-0343: synthetic profiles, withdrawn Tk and fake batch dispatch only."""

import json
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from tmaze import paths
from tmaze.core import protocol
from tmaze.ui import launcher, task_view


class LauncherTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.scratch = self.base / "scratch"
        self.profile = self.base / "RJ.json"
        self.put(recordings_base=str(self.scratch / "RJ"))
        for patch in (
            mock.patch.dict(os.environ, OS_CODE_T_MAZE_RESOURCES=str(self.scratch / "resources"),
                            TMAZE_EXPERIMENTER_PROFILE="GY", COMSPEC="cmd.exe"),
            mock.patch.object(paths, "is_worktree_checkout", return_value=True),
            mock.patch.object(paths, "experimenter_profiles_dir", return_value=self.base),
            mock.patch.object(launcher.operators, "load_operators", return_value=["RJ", "GY"]),
            mock.patch.object(launcher.subprocess, "CREATE_NEW_CONSOLE", 16, create=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.busy = self.enter_patch(mock.patch.object(
            launcher.single_instance, "unavailable", return_value=False))
        self.spawn = self.enter_patch(mock.patch.object(launcher.subprocess, "Popen"))

    def enter_patch(self, patch):
        value = patch.start()
        self.addCleanup(patch.stop)
        return value

    def put(self, **values):
        self.profile.write_text(json.dumps(values), encoding="utf-8")

    def window(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        return root

    def test_both_use_same_profile_without_changing_parent(self):
        w = launcher.workspace("RJ")
        self.assertEqual(w.destination, self.scratch / "RJ" / "phase3_recordings")
        launcher.launch(w, "both", "camera", "COM5")
        self.assertEqual([c.args[0][3:] for c in self.spawn.call_args_list], [
            ["start_rig.bat", "--profile", "RJ", "--layout", "camera", "COM5"],
            ["start_records.bat", "--profile", "RJ"]])
        self.assertEqual(self.spawn.call_args.kwargs["cwd"], paths.host_dir())
        self.assertEqual(paths.active_experimenter_profile_name(), "GY")

    def test_classic_only(self):
        launcher.launch(launcher.workspace("RJ"), "rig", "classic", "COM3")
        self.assertEqual(self.spawn.call_args.args[0][3:],
                         ["start_rig.bat", "--profile", "RJ", "--layout", "classic", "COM3"])

    def test_preview_honors_no_archive_override(self):
        self.put(recordings_base=str(self.scratch / "RJ"),
                 archives=[str(self.scratch / "archive")])
        with mock.patch.dict(os.environ, TMAZE_RECORDINGS_ARCHIVES=os.pathsep):
            selected = launcher.workspace("RJ")
            self.assertEqual(selected.archives, ())
            self.assertEqual(selected.search_text(), "Recordings folder")

    def test_changed_model_directory_requires_review_even_with_same_filename(self):
        def select(folder):
            model = str(self.scratch / folder / "same.npz")
            self.put(recordings_base=str(self.scratch), tracking_startup={"model": model})
            return model

        first = select("first")
        app = launcher.Launcher(self.window(), "COM3")
        app.profile.set("RJ")
        app.refresh()
        second = select("second")
        with mock.patch.object(launcher.messagebox, "showerror") as error, \
                mock.patch.object(app.root, "destroy"):
            app.open("both")
        self.spawn.assert_not_called()
        error.assert_called_once()
        self.assertNotIn(first, app.values[2].cget("text"))
        self.assertIn(second, app.values[2].cget("text"))
        launcher.launch(app.selected, "rig", "camera", "COM3")
        self.spawn.assert_called_once()

    def test_busy_rig_does_not_launch_helpers_but_records_can_open(self):
        w = launcher.workspace("RJ")
        self.busy.return_value = True
        with self.assertRaisesRegex(ValueError, "exclusive"):
            launcher.launch(w, "both", "classic", "COM3")
        self.spawn.assert_not_called()
        launcher.launch(w, "records", "camera", "COM3")
        self.assertEqual(self.spawn.call_args.args[0][3:], ["start_records.bat", "--profile", "RJ"])

    def test_missing_unlisted_changed_and_outside_profiles(self):
        with self.assertRaises(paths.ExperimenterProfileError):
            launcher.workspace("GY")
        with self.assertRaises(ValueError):
            launcher.workspace("ZZ")
        w = launcher.workspace("RJ")
        self.put(recordings_base=str(self.scratch / "changed"))
        with self.assertRaisesRegex(ValueError, "changed"):
            launcher.launch(w, "both", "classic", "COM3")
        self.put(recordings_base=str(self.scratch), archives=[str(self.base / "outside")])
        with self.assertRaisesRegex(paths.ExperimenterProfileError, "outside"):
            launcher.workspace("RJ")
        self.spawn.assert_not_called()

    def test_blank_until_chosen_and_invalid_tracking_does_not_block_records(self):
        app = launcher.Launcher(self.window(), "COM3")
        self.assertEqual(app.profile.get(), "")
        self.assertEqual(app.layout.get(), "camera")
        self.assertTrue(all(b.instate(["disabled"]) for b in app.buttons.values()))
        app.profile.set("GY")
        app.refresh()
        self.assertTrue(all(b.instate(["disabled"]) for b in app.buttons.values()))
        self.put(recordings_base=str(self.scratch), tracking_startup={"task_position": "head"})
        app.profile.set("RJ")
        app.refresh()
        self.assertTrue(app.buttons["rig"].instate(["disabled"]))
        self.assertTrue(app.buttons["records"].instate(["!disabled"]))
        self.assertIn("dlc_live", app.status.cget("text"))
        self.spawn.assert_not_called()

    def test_profiled_task_reads_active_roster_without_autoselect_or_handshake(self):
        roster = self.base / "animals.json"
        rows = [{"id": "812", "experimenter": "RJ"}, {"id": "813", "experimenter": "GY"},
                {"id": "814", "experimenter": "GY", "active": False}, {"id": "815"}]

        def save():
            roster.write_text(json.dumps({"schema_version": 7, "animals": rows}), encoding="utf-8")

        save()
        task = task_view.TaskControlView(self.window(), roster_path=str(roster))
        self.addCleanup(task.close)
        task.apply(protocol.classify("0,ANIMAL,812"))
        self.assertEqual(task.animal_id(), "")
        self.assertEqual(task._animal_box["values"], ("813", "000"))
        task.choose("free")
        self.assertIn("Animal ID", task.procedure_problem())
        task._animal_box.set("813")
        self.assertIsNone(task.choice())
        task.choose("free")
        rows.append({"id": "816", "experimenter": "GY"})
        save()
        task._fill_animals()
        self.assertEqual(task._animal_box["values"], ("813", "816", "000"))
        self.assertEqual(task.animal_id(), "813")
        self.assertIsNone(task.procedure_problem())
        task._animal_box.set("816")
        self.assertIsNone(task.choice())
