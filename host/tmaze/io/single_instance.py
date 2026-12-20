"""
single_instance.py - one controlling Experiment Control per PC.

Experiment Control drives the rig (cues, rewards, recordings). Two copies
would both act on the same broker, so the second refuses to start
(docs/decisions/0330). The guard is a named Windows mutex taken before any
window is built: Windows releases it when the process ends, even after a
crash, so a stale lock never blocks the next start. On other systems the
guard always succeeds (the rig PC is Windows).

The name is per Windows session (``Local\\``): the rig PC runs one logged-in
operator, and Remote Desktop into that same session shares the name.
"""

from __future__ import annotations

import sys
from typing import Optional

MUTEX_NAME = "Local\\TMazeExperimentControl"
_ERROR_ACCESS_DENIED = 5        # held by an elevated copy of the program
_ERROR_ALREADY_EXISTS = 183


def _kernel32():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL,
                                      wintypes.LPCWSTR)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


class InstanceLock:
    """Held for the life of the process; :meth:`release` is for tests."""

    def __init__(self, handle) -> None:
        self._handle = handle

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            _kernel32().CloseHandle(self._handle)
        self._handle = None


def acquire(name: str = MUTEX_NAME) -> Optional[InstanceLock]:
    """The lock, or None when another process already holds ``name``."""
    if sys.platform != "win32":
        return InstanceLock(None)
    import ctypes
    kernel32 = _kernel32()
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        if error == _ERROR_ACCESS_DENIED:
            return None
        # The mutex could not be created at all; do not block the rig on it.
        return InstanceLock(None)
    if error == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return InstanceLock(handle)
