"""Contain each browser-enabled worker and its descendants on Windows x64."""

import ctypes
from ctypes import wintypes
from platform import machine
import sys

WINDOWS_BROWSER = sys.platform == "win32" and machine().lower() in {"amd64", "x86_64"}

_KILL_ON_JOB_CLOSE = 0x2000
_BASIC_ACCOUNTING = 1
_EXTENDED_LIMITS = 9
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong),
        ("job_time", ctypes.c_longlong),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io_counters", ctypes.c_ulonglong * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("user_time", ctypes.c_longlong),
        ("kernel_time", ctypes.c_longlong),
        ("period_user_time", ctypes.c_longlong),
        ("period_kernel_time", ctypes.c_longlong),
        ("page_faults", wintypes.DWORD),
        ("total_processes", wintypes.DWORD),
        ("active_processes", wintypes.DWORD),
        ("terminated_processes", wintypes.DWORD),
    ]


class JobProcess:
    def __init__(self, pid: int):
        if not WINDOWS_BROWSER:
            raise OSError("Browser process containment is unavailable.")
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        handle, pointer, size = wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD
        signatures = {
            "CreateJobObjectW": ([pointer, wintypes.LPCWSTR], handle),
            "SetInformationJobObject": ([handle, size, pointer, size], wintypes.BOOL),
            "OpenProcess": ([size, wintypes.BOOL, size], handle),
            "AssignProcessToJobObject": ([handle, handle], wintypes.BOOL),
            "TerminateJobObject": ([handle, wintypes.UINT], wintypes.BOOL),
            "QueryInformationJobObject": ([handle, size, pointer, size, pointer], wintypes.BOOL),
            "CloseHandle": ([handle], wintypes.BOOL),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(api, name)
            function.argtypes = arguments
            function.restype = result
        self._api = api
        self._handle = _checked(api.CreateJobObjectW(None, None))
        try:
            limits = _ExtendedLimits()
            limits.basic.flags = _KILL_ON_JOB_CLOSE
            _checked(api.SetInformationJobObject(self._handle, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))
            process = _checked(api.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA, False, pid))
            try:
                _checked(api.AssignProcessToJobObject(self._handle, process))
            finally:
                api.CloseHandle(process)
        except BaseException:
            self.close()
            raise

    def terminate(self) -> None:
        _checked(self._api.TerminateJobObject(self._handle, 1))

    def active(self) -> int:
        accounting = _Accounting()
        _checked(self._api.QueryInformationJobObject(
            self._handle, _BASIC_ACCOUNTING, ctypes.byref(accounting), ctypes.sizeof(accounting), None,
        ))
        return accounting.active_processes

    def close(self) -> None:
        if self._handle:
            self._api.CloseHandle(self._handle)
            self._handle = None


def _checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result
