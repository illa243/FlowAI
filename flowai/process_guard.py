"""Tie child process lifetime to the lifetime of FlowAI.

Codex app-server leaves one ``node_repl.exe`` per agent turn. On Windows,
``Popen.terminate()`` only stops the app server. Its children
can survive client shutdown or a FlowAI crash. A job object with
the ``KILL_ON_JOB_CLOSE`` flag handles both cases. The handle closes
explicitly or when Windows tears down the FlowAI process.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Any

LOGGER = logging.getLogger(__name__)

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001

_DWORD = ctypes.c_uint32
_HANDLE = ctypes.c_void_p


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", _DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", _DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", _DWORD),
        ("SchedulingClass", _DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _kernel32() -> Any:
    """Use explicit kernel32 signatures so ctypes preserves 64-bit handles."""
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    library.CreateJobObjectW.restype = _HANDLE
    library.SetInformationJobObject.argtypes = [
        _HANDLE,
        _DWORD,
        ctypes.c_void_p,
        _DWORD,
    ]
    library.SetInformationJobObject.restype = ctypes.c_int
    library.OpenProcess.argtypes = [_DWORD, ctypes.c_int, _DWORD]
    library.OpenProcess.restype = _HANDLE
    library.AssignProcessToJobObject.argtypes = [_HANDLE, _HANDLE]
    library.AssignProcessToJobObject.restype = ctypes.c_int
    library.CloseHandle.argtypes = [_HANDLE]
    library.CloseHandle.restype = ctypes.c_int
    return library


class ProcessTreeGuard:
    """Hold the job object. ``close()`` stops the entire process tree."""

    def __init__(self, job_handle: int = 0) -> None:
        self._job_handle = job_handle

    @property
    def active(self) -> bool:
        return bool(self._job_handle)

    def close(self) -> None:
        if not self._job_handle:
            return
        handle, self._job_handle = self._job_handle, 0
        try:
            _kernel32().CloseHandle(_HANDLE(handle))
        except Exception:
            # Cleanup failures must not interrupt Flow shutdown.
            LOGGER.exception("Could not close the job object for the process tree")


def guard_process_tree(pid: int) -> ProcessTreeGuard:
    """Assign process ``pid`` and its future children to a kill-on-close job."""
    if sys.platform != "win32" or pid <= 0:
        return ProcessTreeGuard()
    try:
        kernel32 = _kernel32()
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            LOGGER.warning(
                "CreateJobObject failed (code %s)", ctypes.get_last_error()
            )
            return ProcessTreeGuard()
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configured = kernel32.SetInformationJobObject(
            _HANDLE(job),
            JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        )
        process = kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE, 0, int(pid)
        )
        assigned = 0
        if configured and process:
            assigned = kernel32.AssignProcessToJobObject(_HANDLE(job), _HANDLE(process))
        if process:
            kernel32.CloseHandle(_HANDLE(process))
        if not assigned:
            LOGGER.warning(
                "Could not assign process %s to a job object (code %s). "
                "Child processes must be cleaned up manually",
                pid,
                ctypes.get_last_error(),
            )
            kernel32.CloseHandle(_HANDLE(job))
            return ProcessTreeGuard()
        return ProcessTreeGuard(int(job))
    except Exception:
        # The guard must not prevent the agent from starting.
        LOGGER.exception("Could not create a job object for process %s", pid)
        return ProcessTreeGuard()


def guard_subprocess_tree(process: Any) -> ProcessTreeGuard:
    """Accept an object with a ``pid`` attribute, such as ``Popen``."""
    pid = int(getattr(process, "pid", 0) or 0)
    return guard_process_tree(pid)
