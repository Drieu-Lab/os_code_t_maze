"""Synthetic workbook bytes, real Records Manager and stub builders (ADR-0347)."""

import os
from pathlib import Path
import unittest
from unittest import mock

from tests.records_manager_fixture import RecordsManagerFixture
from tmaze.ui import records_manager as rm


class WorkbookGuardTest(unittest.TestCase):
    def setUp(self):
        self.f = RecordsManagerFixture(self)
        self.daily = Path(self.f.records, "daily_log.xlsx")
        self.session = Path(self.f.records, "session_training_log.xlsx")
        self.m = self.f.open()
        self.m._show_result_dialog = mock.Mock()
        self.m._build_registry_inprocess = mock.Mock(return_value=mock.Mock(
            ok=True, refused_shrink=False, unknown_animals=[]))
        self.m._run_async = mock.Mock(side_effect=lambda label, work: self.m._async_done(work()))
        self.m._run_script = mock.Mock(side_effect=self.build)
        self.f.box.askyesno.return_value = False

    def build(self, name, args):
        book = self.daily if name == "build_daily_log.py" else self.session
        book.write_bytes(b"built")
        return rm._StepResult(name, True)

    def test_unknown_workbooks_require_consent_even_with_legacy_daily_pref(self):
        self.daily.write_bytes(b"weight")
        self.session.write_bytes(b"notes")
        self.m._save_prefs(daily_xlsx_synced_mtime=self.daily.stat().st_mtime)
        self.m._on_generate()
        self.m._run_async.assert_not_called()
        question = self.f.box.askyesno.call_args
        self.assertEqual(question.kwargs["default"], "no")
        for name in (self.daily.name, self.session.name, "Entry", "Annotations"):
            self.assertIn(name, question.args[1])
        self.f.box.askyesno.return_value = True
        self.m._on_generate()
        self.assertEqual(self.m._run_script.call_count, 2)
        self.assertFalse(self.m._excel_has_unsynced_edits())

    def test_annotation_edit_with_same_size_and_timestamp_is_not_overwritten(self):
        self.m._on_generate()
        self.f.box.askyesno.assert_not_called()
        stamp = self.session.stat().st_mtime_ns
        self.session.write_bytes(b"notes")
        os.utime(self.session, ns=(stamp, stamp))
        self.m._on_generate()
        self.assertEqual(self.session.read_bytes(), b"notes")
        question = self.f.box.askyesno.call_args.args[1]
        self.assertIn(self.session.name, question)
        self.assertNotIn(self.daily.name, question)
        self.assertTrue(self.m._excel_has_unsynced_edits())

    def test_late_change_before_second_builder_halts_without_overwriting(self):
        def changed(name, args):
            step = self.build(name, args)
            self.session.write_bytes(b"late note")
            return step

        self.m._run_script.side_effect = changed
        self.m._on_generate()
        self.m._run_script.assert_called_once()
        self.assertEqual(self.session.read_bytes(), b"late note")
        text, ok = self.m._show_result_dialog.call_args.args
        self.assertFalse(ok)
        self.assertIn(self.session.name, text)
        self.assertTrue(self.m._excel_has_unsynced_edits())

    def test_shrink_confirmation_does_not_authorize_workbook_replacement(self):
        self.m._build_registry_inprocess.return_value.refused_shrink = True
        self.m._build_registry_inprocess.return_value.ok = False

        def confirm(report):
            self.session.write_bytes(b"late note")
            self.m._build_registry_inprocess.return_value.refused_shrink = False
            return True

        self.m._confirm_shrink = confirm
        self.m._on_generate()
        self.m._build_registry_inprocess.assert_called_once()
        self.m._run_script.assert_not_called()
        self.assertIn(self.session.name, self.f.box.askyesno.call_args.args[1])

    def test_import_only_marks_the_actual_builder_outputs(self):
        self.session.write_bytes(b"notes")
        self.m._on_import()
        self.assertFalse(self.m._excel_has_unsynced_edits())

        def late(name, args):
            if name == "build_session_training_log.py":
                self.daily.write_bytes(b"new weight")
            return self.build(name, args)

        self.m._run_script.side_effect = late
        self.m._on_import()
        self.assertTrue(self.m._excel_has_unsynced_edits())

    def test_unreadable_workbook_is_not_treated_as_absent(self):
        self.session.mkdir()
        self.m._on_generate()
        self.m._run_async.assert_not_called()
        self.f.box.showerror.assert_called_once()
        self.assertTrue(self.m._excel_has_unsynced_edits())
