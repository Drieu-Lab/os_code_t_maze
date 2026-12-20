"""Rig-note drafts across Records Manager refreshes and saves (ADR-0346)."""

import os
import unittest
from unittest import mock

from tests.records_manager_fixture import RecordsManagerFixture
from tmaze.core.records import RecordsFileError, rig_log
from tmaze.ui import records_manager as RM


class RigNoteDraftTest(unittest.TestCase):
    def setUp(self):
        self.f = RecordsManagerFixture(self)
        categories = os.path.join(self.f.tmp.name, "categories.json")
        with mock.patch.object(rig_log, "default_categories_path", return_value=categories):
            self.rm = self.f.open()
        self.tab = self.rm.rig_tab
        self.assertEqual(self.tab.path, os.path.join(
            self.f.resources, "records", "rig", "rig_log.jsonl"))
        dialogs = mock.patch("tmaze.ui.rig_log_tab.messagebox", self.f.box)
        dialogs.start()
        self.addCleanup(dialogs.stop)
        self.f.box.askyesno.return_value = False
        self.tab.e_category.set("bug")
        self.tab.e_text.insert("1.0", "original")
        self.tab._on_save()
        self.f.root.update()
        self.nid = self.tab._editing_id
        self.assertIsNotNone(self.nid)
        self.assertFalse(self.rm._has_unsaved())

    def text(self):
        return self.tab.e_text.get("1.0", "end-1c")

    def test_report_success_and_failure_keep_intervening_draft(self):
        for ok in (True, False):
            with self.subTest(ok=ok), mock.patch.object(self.rm, "_show_result_dialog") as result:
                self.rm._busy = True
                self.tab.e_text.insert("end", " edit")
                draft = self.text()
                self.rm._async_done(RM._ChainOutcome(steps=[RM._StepResult("test", ok, "")]))
                self.f.root.update()
                self.assertEqual(self.text(), draft)
                self.assertIn("Unsaved edits kept", result.call_args.args[0])
                self.assertIn(self.nid, self.rm._unsaved_summary())
        self.assertFalse(self.rm._confirm_job_with_drafts("Generate"))
        self.rm._on_close()
        self.assertIn(self.nid, self.f.box.askyesno.call_args.args[1])

    def test_reload_needs_consent_even_for_new_note_and_non_text_edits(self):
        self.tab._clear_editor()
        self.tab.e_category.set("procedure")
        self.assertTrue(self.rm._has_unsaved())
        self.assertIn("rig note", self.rm._unsaved_summary().lower())
        self.rm._on_reload()
        self.assertEqual(self.tab.e_category.get(), "procedure")
        self.f.box.askyesno.return_value = True
        self.rm._on_reload()
        self.assertEqual(self.tab.e_category.get(), "")
        for field in (self.tab.e_animals, self.tab.e_from, self.tab.e_to):
            field.insert(0, "8")
            self.assertTrue(self.rm._has_unsaved())
            field.delete(0, "end")
            self.assertFalse(self.rm._has_unsaved())

    def test_refresh_and_refused_navigation_keep_selection_and_draft(self):
        other = self.other_note()
        self.tab.e_text.insert("end", " draft")
        self.tab.reload()
        self.tab._refresh_table()
        self.f.root.update()
        self.f.box.askyesno.assert_not_called()
        self.tab.tree.selection_set(other)
        self.f.root.update()
        self.assertEqual(self.tab.tree.selection(), (self.nid,))
        self.tab._clear_editor()
        self.tab._on_resolve()
        self.tab._on_delete()
        self.f.root.update()
        self.assertEqual(self.text(), "original draft")
        self.assertTrue(rig_log.load(self.tab.path).get(self.nid).is_open())
        self.f.box.askyesno.return_value = True
        self.tab.tree.selection_set(other)
        self.f.root.update()
        self.assertEqual(self.text(), "other")
        self.assertFalse(self.rm._has_unsaved())

    def test_refused_edit_and_write_failure_keep_draft_for_retry(self):
        self.tab.e_text.insert("end", " draft")
        self.tab.e_to.insert(0, "not a date")
        self.tab._on_save()
        self.f.root.update()
        self.assertEqual(self.tab.e_to.get(), "not a date")
        self.tab.e_to.delete(0, "end")
        history = self.f.change_log()
        for error in (RecordsFileError("busy"), OSError("full")):
            with mock.patch.object(rig_log, "save", side_effect=error):
                self.tab._on_save()
            self.f.root.update()
            self.assertEqual(self.text(), "original draft")
            self.assertTrue(self.rm._has_unsaved())
            self.assertEqual(self.f.change_log(), history)
        self.tab._on_save()
        self.assertEqual(rig_log.load(self.tab.path).get(self.nid).text, "original draft")
        self.assertFalse(self.rm._has_unsaved())

    def test_failed_confirmed_reload_keeps_draft_and_original_for_retry(self):
        self.tab.e_text.insert("end", " draft")
        self.f.box.askyesno.return_value = True
        with mock.patch.object(rig_log, "load_for_write", side_effect=RecordsFileError("busy")):
            self.rm._on_reload()
        self.f.root.update()
        self.assertEqual(self.text(), "original draft")
        self.assertTrue(self.rm._has_unsaved())
        self.assertIn("rig note kept", self.rm.status_var.get().lower())

    def test_stale_status_and_delete_refused_before_reload(self):
        disk = rig_log.load(self.tab.path)
        disk.edit(self.nid, edited_iso="2026-12-20T10:00", text="changed elsewhere")
        rig_log.save(disk, self.tab.path)
        history = self.f.change_log()
        self.f.box.askyesno.return_value = True
        self.tab._on_resolve()
        self.tab._on_delete()
        self.assertEqual(self.f.box.showerror.call_count, 2)
        self.assertEqual(rig_log.load(self.tab.path).render_jsonl(), disk.render_jsonl())
        self.assertEqual(self.f.change_log(), history)
        self.rm._on_reload()
        self.assertEqual(self.text(), "changed elsewhere")

    def test_changed_then_deleted_note_cannot_be_overwritten_even_after_table_refresh(self):
        self.tab.e_text.insert("end", " draft")
        disk = rig_log.load(self.tab.path)
        disk.edit(self.nid, edited_iso="2026-12-20T10:00", animals=["813"])
        rig_log.save(disk, self.tab.path)
        history = self.f.change_log()
        for step in ("before refresh", "after refresh", "deleted"):
            if step == "deleted":
                disk.delete(self.nid)
                rig_log.save(disk, self.tab.path)
            if step != "before refresh":
                self.tab.reload()
                self.f.root.update()
            self.tab._on_save()
            self.f.root.update()
            self.assertIn("changed or deleted", self.f.box.showerror.call_args.args[1])
            self.assertEqual(rig_log.load(self.tab.path).render_jsonl(), disk.render_jsonl())
            self.assertEqual(self.f.change_log(), history)
            self.assertEqual(self.text(), "original draft")
            self.assertTrue(self.rm._has_unsaved())
        self.f.box.askyesno.return_value = True
        self.rm._on_reload()
        self.assertIsNone(self.tab._editing_id)
        self.assertFalse(self.rm._has_unsaved())

    def test_unrelated_note_survives_and_race_during_save_still_refuses(self):
        self.tab.e_text.insert("end", " draft")
        save = rig_log.save

        def racing_save(log, path, **kwargs):
            other = rig_log.load(path)
            other.add("other", category="bug", operator="GY", created_iso="2026-12-19")
            save(other, path)
            save(log, path, **kwargs)

        with mock.patch.object(rig_log, "save", side_effect=racing_save):
            self.tab._on_save()
        self.f.root.update()
        self.assertEqual(self.text(), "original draft")
        self.assertEqual(rig_log.load(self.tab.path).get(self.nid).text, "original")
        self.tab._on_save()
        self.assertEqual([n.text for n in rig_log.load(self.tab.path).notes()],
                         ["original draft", "other"])
        self.assertFalse(self.rm._has_unsaved())

    def test_saved_but_history_failed_is_not_an_unsaved_note(self):
        self.tab.e_text.insert("end", " draft")
        with mock.patch.object(RM.records_changelog, "append", side_effect=OSError("full")):
            self.tab._on_save()
        self.assertIn("change log not written", self.rm.status_var.get().lower())
        self.assertEqual(rig_log.load(self.tab.path).get(self.nid).text, "original draft")
        self.assertFalse(self.rm._has_unsaved())

    def other_note(self):
        log = rig_log.load(self.tab.path)
        note = log.add("other", category="bug", operator="GY", created_iso="2026-12-19")
        rig_log.save(log, self.tab.path)
        return note.id
