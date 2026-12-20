"""
single_instance.py - one controlling Experiment Control per PC.

Experiment Control drives the rig (cues, rewards, recordings). Two copies
would both act on the same broker, so the second refuses to start
(docs/decisions/0330). The guard is a named Windows mutex taken before any
window is built: Windows releases it when the process ends, even after a
crash, so a stale lock never blocks the next start. On other systems the
guard always succeeds (the rig PC is Windows).

The rig is shared even across Windows logins and Remote Desktop sessions.
Use a machine-wide name and refuse control if the guard is unavailable
(docs/decisions/0343).
"""

from __future__ import annotations

import sys
from typing import Optional

MUTEX_NAME = "Global\\TMazeExperimentControl"
_ERROR_FILE_NOT_FOUND = 2
_ERROR_ALREADY_EXISTS = 183


def _kernel32():
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL,
                                      wintypes.LPCWSTR)
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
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


def unavailable(name: str = MUTEX_NAME) -> bool:
    """Launcher pre-check only. Never create a mutex that could deny a real Start."""
    if sys.platform != "win32":
        return False
    import ctypes
    kernel32 = _kernel32()
    handle = kernel32.OpenMutexW(0x00100000, False, name)  # SYNCHRONIZE
    if not handle:
        return ctypes.get_last_error() != _ERROR_FILE_NOT_FOUND
    kernel32.CloseHandle(handle)
    return True


def acquire(name: str = MUTEX_NAME) -> Optional[InstanceLock]:
    """The lock, or None if exclusive control cannot be established."""
    if sys.platform != "win32":
        return InstanceLock(None)
    import ctypes
    kernel32 = _kernel32()
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()
    if not handle:
        return None
    if error == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return InstanceLock(handle)
