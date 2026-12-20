"""Short, reentrant records saves on one PC (ADR-0341).

Lock the folder, not the file: a replace changes the file's identity, and a
Daily save must also be able to check the roster while holding this lock.
Never wait for an operator while inside ``records_write``.
"""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from contextlib import contextmanager
from typing import Iterator, TextIO

from tmaze.core.records import (
    NO_MTIME_CHECK, RecordsFileError, check_unchanged, file_mtime,
)

_local = threading.local()
USE_CSV_READ = object()  # Distinguish omitted stamps from explicit NO_MTIME_CHECK.


def _busy(folder: str) -> RecordsFileError:
    return RecordsFileError(
        f"Another save is in progress in {folder}. Reload and reapply your edit.")


@contextmanager
def _windows_lock(folder: str) -> Iterator[None]:
    """Only the creator of the machine-wide name may proceed (as in ADR-0330)."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    name = "Global\\TMazeRecords-" + hashlib.sha256(os.fsencode(folder)).hexdigest()
    handle = kernel.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        raise RecordsFileError(
            f"Cannot lock {folder} for saving: {ctypes.WinError(error)}")
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise _busy(folder)
        yield
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def _posix_lock(folder: str) -> Iterator[None]:
    """Use the directory itself; no lock file to leave behind or unlink."""
    import fcntl

    fd = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise _busy(folder) from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def records_write(path: str) -> Iterator[None]:
    """Reserve the parent of any records file, or raise RecordsFileError if busy.

    Nesting is allowed only on the owning thread in the same process. Both OS
    guards are released by closing the handle, including at process exit.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    folder = os.path.normcase(os.path.realpath(parent))
    key = (os.getpid(), folder)
    if not hasattr(_local, "held"):
        _local.held = set()
    if key in _local.held:
        yield
        return
    lock = _windows_lock if os.name == "nt" else _posix_lock
    with lock(folder):
        _local.held.add(key)
        try:
            yield
        finally:
            _local.held.remove(key)


def _advance_stamp(temp: str, path: str) -> None:
    """Don't publish two versions with the same modification time (ADR-0341)."""
    previous = file_mtime(path)
    stat = os.stat(temp)
    if previous is not None and stat.st_mtime_ns <= previous:
        # One microsecond is representable on NTFS, even within one clock tick.
        os.utime(temp, ns=(stat.st_atime_ns, previous + 1_000))
        if os.stat(temp).st_mtime_ns <= previous:
            raise RecordsFileError(f"Cannot distinguish a new save of {path}. Retry later.")


@contextmanager
def replace_records(path: str, expect_mtime=NO_MTIME_CHECK) -> Iterator[TextIO]:
    """Check and publish as one operation. Only ever clean up our own temp."""
    path = os.path.abspath(path)
    with records_write(path):
        check_unchanged(path, expect_mtime)
        temp = f"{path}.{uuid.uuid4().hex}.tmp"
        stream = open(temp, "x", encoding="utf-8", newline="")
        try:
            with stream:
                yield stream
            _advance_stamp(temp, path)
            check_unchanged(path, expect_mtime)
            os.replace(temp, path)
        except BaseException:
            try:
                os.unlink(temp)
            except FileNotFoundError:
                pass
            raise


class CsvReadStamp(threading.local):
    """Bridge the single-read, single-save Excel builders (ADR-0341).

    They turn the rows into new lists/dicts and pass no stamp to write_rows.
    Remember the strict read on this thread, never a background display read.
    Callers managing multiple drafts must pass their own explicit stamps.
    """

    def __init__(self, *, if_unread=NO_MTIME_CHECK) -> None:
        self._stamps = {}
        self._if_unread = if_unread

    def remember(self, path: str) -> None:
        self._stamps[os.path.normcase(os.path.realpath(path))] = file_mtime(path)

    @contextmanager
    def replace(self, path: str, expected) -> Iterator[TextIO]:
        if expected is not USE_CSV_READ:
            with replace_records(path, expected) as stream:
                yield stream
            return
        with records_write(path):
            key = os.path.normcase(os.path.realpath(path))
            with replace_records(path, self._stamps.get(key, self._if_unread)) as stream:
                yield stream
            # A second implicit save must compare against what we just wrote,
            # not the version we replaced or another editor's subsequent save.
            self.remember(path)
