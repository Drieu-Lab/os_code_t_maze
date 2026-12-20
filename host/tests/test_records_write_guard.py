"""Shared records saves (ADR-0341). All paths are synthetic and temporary."""

import multiprocessing
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tmaze.core.records import (
    NO_MTIME_CHECK, RecordsFileError, animals, daily_log, file_mtime,
    identity_corrections, records_changelog, rig_log, session_annotations,
)
from tmaze.core.records.write_guard import records_write


ROW = {"animal_id": "000", "date": "2026-12-20"}


def _save_then_exit(path, ready, finish):
    # Simulate a window closing without running the guard's finally block.
    with records_write(path):
        daily_log.write_rows([dict(ROW, weight_g="305")], path, expect_mtime=None)
        ready.set()
        if finish.wait(15):
            os._exit(0)
        os._exit(1)


class TestRecordsWriteGuard(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.daily = str(self.root / "daily_log.csv")
        self.roster = str(self.root / "animals.json")
        self.annot = str(self.root / "session_annotations.csv")
        self.changes = str(self.root / "records_changes.csv")

    def test_competing_save_after_final_check_cannot_erase_weight(self):
        daily_log.write_rows([ROW], self.daily)
        seen = file_mtime(self.daily)
        checked, finish = threading.Event(), threading.Event()
        original = os.replace

        def pause_first(temp, destination):
            if not checked.is_set():
                checked.set()
                self.assertTrue(finish.wait(10))
            original(temp, destination)

        with patch.object(os, "replace", pause_first), ThreadPoolExecutor(1) as pool:
            first = pool.submit(daily_log.write_rows, [dict(ROW, weight_g="305")],
                                self.daily, seen)
            try:
                self.assertTrue(checked.wait(10))
                with self.assertRaises(RecordsFileError):
                    daily_log.write_rows([dict(ROW, notes="stale")], self.daily, seen)
            finally:
                finish.set()
            first.result()
        # A delayed retry of the same snapshot also has to fail.
        with self.assertRaises(RecordsFileError):
            daily_log.write_rows([dict(ROW, notes="stale")], self.daily, seen)
        self.assertEqual(daily_log.load_rows(self.daily)[0]["weight_g"], "305")

    def test_process_exclusion_survives_nested_save_and_ends_on_exit(self):
        ctx = multiprocessing.get_context("spawn")
        ready, finish = ctx.Event(), ctx.Event()
        process = ctx.Process(target=_save_then_exit, args=(self.daily, ready, finish))
        process.start()
        try:
            self.assertTrue(ready.wait(15))
            with self.assertRaises(RecordsFileError):
                animals.write_records([{"id": "000"}], self.roster)
            self.assertFalse(Path(self.roster).exists())
            # A separate records folder remains usable.
            animals.write_records([{"id": "000"}], str(self.root / "other" / "animals.json"))
        finally:
            finish.set()
            process.join(15)
            if process.is_alive():
                process.terminate()
                process.join()
        self.assertEqual(process.exitcode, 0)
        animals.write_records([{"id": "000"}], self.roster)
        self.assertCountEqual(os.listdir(self.root), ["other", "daily_log.csv", "animals.json"])

    def test_roster_check_can_enclose_daily_save_and_excludes_other_writers(self):
        event = {"session_id": "000_x", "status": "cleared", "operator": "T"}
        corrections = str(self.root / "identity_corrections.csv")
        notes = str(self.root / "rig_log.jsonl")
        with ThreadPoolExecutor(1) as pool, records_write(self.roster):
            daily_log.write_rows([ROW], self.daily, expect_mtime=None)
            for fn, args in (
                (animals.write_records, ([{"id": "000"}], self.roster)),
                (session_annotations.write_rows, ([], self.annot)),
                (identity_corrections.append_event, (event, corrections)),
                (rig_log.save, (rig_log.RigLog(), notes)),
            ):
                with self.subTest(writer=fn.__module__), self.assertRaises(RecordsFileError):
                    pool.submit(fn, *args).result(timeout=5)
            self.assertEqual(os.listdir(self.root), ["daily_log.csv"])

    def test_builder_merges_without_explicit_stamp_reject_a_newer_csv(self):
        for module, path, row in (
            (daily_log, self.daily, ROW),
            (session_annotations, self.annot, {"session_id": "000_x"}),
        ):
            with self.subTest(path=path), ThreadPoolExecutor(1) as pool:
                module.write_rows([row], path)
                # The builders reconstruct lists/dicts and omit expect_mtime.
                before = module.load_rows_for_write(path)
                merged = [dict(r, notes="workbook") for r in before]
                pool.submit(module.write_rows, [dict(row, notes="newer")], path,
                            file_mtime(path)).result()
                self.assertEqual(module.load_rows(path)[0]["notes"], "newer")
                with self.assertRaises(RecordsFileError):
                    module.write_rows(merged, path)
                fresh = module.load_rows_for_write(path)
                module.write_rows(fresh, path)
                self.assertEqual(module.load_rows(path), fresh)

    def test_annotation_migration_skipping_absent_read_cannot_overwrite_new_file(self):
        with ThreadPoolExecutor(1) as pool:
            pool.submit(session_annotations.write_rows,
                        [{"session_id": "000_x"}], self.annot).result()
        with self.assertRaises(RecordsFileError):
            session_annotations.write_rows([], self.annot)
        self.assertEqual(session_annotations.load_rows(self.annot)[0]["session_id"], "000_x")

    def test_explicit_save_does_not_authorize_an_older_implicit_draft(self):
        for module, path, row in (
            (daily_log, self.daily, ROW),
            (session_annotations, self.annot, {"session_id": "000_x"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(module.load_rows_for_write(path), [])
                module.write_rows([row], path, expect_mtime=None)
                with self.assertRaises(RecordsFileError):
                    module.write_rows([], path)
                module.write_rows([dict(row, notes="replacement")], path,
                                  expect_mtime=NO_MTIME_CHECK)
                self.assertEqual(module.load_rows(path)[0]["notes"], "replacement")

    def test_failed_publish_removes_only_its_temp_and_releases_guard(self):
        daily_log.write_rows([ROW], self.daily)
        original = Path(self.daily).read_bytes()
        unrelated = Path(self.daily + ".tmp")
        unrelated.write_bytes(b"other")
        with patch.object(os, "replace", side_effect=PermissionError) as publish:
            for _ in range(2):
                with self.assertRaises(PermissionError):
                    daily_log.write_rows([], self.daily)
            first, second = publish.call_args_list
            self.assertNotEqual(first.args[0], second.args[0])
        self.assertEqual(unrelated.read_bytes(), b"other")
        self.assertEqual(Path(self.daily).read_bytes(), original)
        self.assertEqual(len(os.listdir(self.root)), 2)
        with ThreadPoolExecutor(1) as pool:
            pool.submit(daily_log.write_rows, [ROW], self.daily).result()

    def test_clock_not_advancing_does_not_reuse_a_stamp(self):
        daily_log.write_rows([ROW], self.daily)
        ahead = file_mtime(self.daily) + 10_000_000_000
        os.utime(self.daily, ns=(ahead, ahead))
        seen = file_mtime(self.daily)
        daily_log.write_rows([dict(ROW, weight_g="305")], self.daily, seen)
        self.assertGreater(file_mtime(self.daily), seen)

    def test_concurrent_first_appends_write_one_header_and_intact_batches(self):
        start = threading.Barrier(2)

        def append(operator):
            start.wait(timeout=5)
            batch = [(f"000|{n}", "notes", "", operator * 500) for n in range(50)]
            return records_changelog.append(batch, operator, "test", "daily_log.csv",
                                            path=self.changes)

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(append, ["A", "B"])), [50, 50])
        entries = records_changelog.load_entries(self.changes)
        operators = "".join(e.operator for e in entries)
        self.assertIn(operators, ["A" * 50 + "B" * 50, "B" * 50 + "A" * 50])
        self.assertTrue(all(e.new == e.operator * 500 for e in entries))
        self.assertEqual(Path(self.changes).read_bytes().count(b"# schema_version="), 1)

    def test_busy_change_log_uses_saved_but_not_logged_error_contract(self):
        with ThreadPoolExecutor(1) as pool, records_write(self.daily):
            with self.assertRaises(OSError):
                pool.submit(records_changelog.append, [("000", "notes", "", "x")],
                            "T", "test", "daily_log.csv", self.changes).result(timeout=5)
        self.assertFalse(Path(self.changes).exists())
