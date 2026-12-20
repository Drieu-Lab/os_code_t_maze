"""The Animal roster tab in a real window over synthetic records.

New animal and Edit animal are distinct; Add to list and Apply edit to list
change only the pending list, and Save roster writes it once
(docs/decisions/0337). Synthetic animals only (``records_manager_fixture``).
"""

from __future__ import annotations

import json
import os
import unittest

from tests.records_manager_fixture import RecordsManagerFixture


def _bump_mtime(path: str) -> None:
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


class RosterFormTest(unittest.TestCase):

    def setUp(self):
        self.f = RecordsManagerFixture(self)
        self.rm = self.f.open()

    def _saved_ids(self):
        with open(self.f.animals_path, encoding="utf-8") as fh:
            return [a["id"] for a in json.load(fh)["animals"]]

    def _new(self, rid, **values):
        self.rm._roster_new()
        self.rm.r_id.set(rid)
        for name, value in values.items():
            getattr(self.rm, name).set(value)
        self.rm._roster_add()

    def test_two_new_animals_saved_once_survive_reopening(self):
        self._new("820", r_experimenter="RJ", r_cohort="Pilot C")
        self._new("821", r_experimenter="RJ")
        self.assertIn("Not saved \u00b7 2 animals changed", self.rm.r_pending.get())
        self.assertIn("820 (new)", self.rm.r_pending.get())
        self.assertNotIn("820", self._saved_ids())
        self.rm._roster_save()
        self.assertEqual(self.rm.r_pending.get(), "")
        rm = self.f.reopen()
        self.assertIn("820", rm.animal_ids)
        self.assertIn("821", rm.animal_ids)
        logged = {(e.key, e.operator) for e in self.f.change_log()}
        self.assertIn(("820", "RJ"), logged)

    def test_an_unset_side_and_target_can_be_registered(self):
        self._new("822")
        self.rm._roster_save()
        with open(self.f.animals_path, encoding="utf-8") as fh:
            rec = next(a for a in json.load(fh)["animals"] if a["id"] == "822")
        self.assertIsNone(rec.get("high_tone_is_left"))
        self.assertIsNone(rec.get("daily_water_ml"))

    def test_a_new_animal_with_an_existing_id_is_refused(self):
        before = [dict(r) for r in self.rm.roster]
        self._new("812", r_cohort="Somewhere else")
        self.assertEqual(self.rm.roster, before)
        self.assertEqual(self.f.box.showwarning.call_args.args[0], "Not added")

    def test_a_retired_id_is_refused_too(self):
        self.rm.roster = [dict(r, active=False) if r["id"] == "813" else r
                          for r in self.rm.roster]
        self.rm._roster_save()
        before = [dict(r) for r in self.rm.roster]
        self._new("813")
        self.assertEqual(self.rm.roster, before)
        self.assertIn("(retired)", self.f.box.showwarning.call_args.args[1])

    def test_editing_the_loaded_animal_applies_to_it(self):
        iid = next(i for i in self.rm.r_tree.get_children()
                   if str(self.rm.r_tree.item(i, "values")[0]) == "812")
        self.rm.r_tree.selection_set(iid)
        self.rm._load_selected_roster()
        self.assertEqual(self.rm.r_form_title.get(), "Edit animal 812")
        self.assertEqual(self.rm.r_apply_btn.cget("text"), "Apply edit to list")
        self.rm.r_cohort.set("Pilot C")
        self.rm._roster_add()
        rec = next(r for r in self.rm.roster if r["id"] == "812")
        self.assertEqual(rec["cohort"], "Pilot C")
        self.assertIn("812 (edited)", self.rm.r_pending.get())

    def test_an_unapplied_form_is_named_before_saving(self):
        self.rm._roster_new()
        self.rm.r_id.set("823")
        self.f.box.askyesno.return_value = False
        self.rm._roster_save()
        self.assertIn("new animal 823", self.f.box.askyesno.call_args.args[1])
        self.assertNotIn("823", self._saved_ids())

    def test_failed_validation_changes_nothing(self):
        before = [dict(r) for r in self.rm.roster]
        self._new("824", r_dob="2026-13-40")
        self.assertEqual(self.rm.roster, before)

    def test_another_editors_save_refuses_and_keeps_the_pending_list(self):
        self._new("825", r_experimenter="RJ")
        with open(self.f.animals_path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["animals"].append({"id": "826"})
        with open(self.f.animals_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        _bump_mtime(self.f.animals_path)
        self.rm._roster_save()
        title, body = self.f.box.showerror.call_args.args[:2]
        self.assertEqual(title, "Roster not saved")
        self.assertIn("Another editor changed it", body)
        self.assertIn("825", body)
        self.assertIn("825", [r["id"] for r in self.rm.roster])
        self.assertIn("826", self._saved_ids())
        self.assertNotIn("825", self._saved_ids())

    def test_removal_asks_with_no_as_the_default(self):
        iid = next(i for i in self.rm.r_tree.get_children()
                   if str(self.rm.r_tree.item(i, "values")[0]) == "813")
        self.rm.r_tree.selection_set(iid)
        self.f.box.askyesno.return_value = False
        self.rm._roster_remove()
        self.assertEqual(self.f.box.askyesno.call_args.kwargs["default"],
                         self.f.box.NO)
        self.assertIn("813", [r["id"] for r in self.rm.roster])


if __name__ == "__main__":
    unittest.main()
