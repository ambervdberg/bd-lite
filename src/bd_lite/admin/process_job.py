"""Run a child inside a Windows Job Object, so caps on processes and memory hold for all it starts.

Windows only (ctypes). A timeout, or the end of the run, kills every process in the job, orphans included:
`taskkill /T` cannot reach a process whose parent already died.
"""

import ctypes
import functools
import subprocess
from dataclasses import dataclass

from ..proc import NO_WINDOW

# Job limit flags, the info class that sets them, and the exit code a terminated job's processes get.
_LIMIT_ACTIVE_PROCESS = 0x8
_LIMIT_JOB_MEMORY = 0x200
_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMIT_INFORMATION = 9
_TERMINATED_EXIT_CODE = 1

# The rights that assigning to a job and resuming the process need.
_PROCESS_TERMINATE = 0x1
_PROCESS_SET_QUOTA = 0x100
_PROCESS_SUSPEND_RESUME = 0x800

_CREATE_SUSPENDED = 0x4


@dataclass(frozen=True)
class JobLimits:
    """How many processes may live in the job at once, and how much memory they may commit together."""

    processes: int
    memory_bytes: int


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def run_in_job(argv: list[str], timeout: float, limits: JobLimits, **popen_args) -> subprocess.CompletedProcess:
    """`run_killing_tree_on_timeout` with the child and everything it starts inside one Job Object.

    A spawn past `limits.processes` or an allocation past `limits.memory_bytes` fails inside the child.
    Raises TimeoutExpired like `subprocess.run`, after the whole job is dead.
    """
    kernel32 = _kernel32()
    job = _create_job(kernel32, limits)

    try:
        child = _start_in_job(kernel32, job, argv, popen_args)

        try:
            stdout, stderr = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            kernel32.TerminateJobObject(job, _TERMINATED_EXIT_CODE)
            _drain(child)
            raise
    finally:
        # KILL_ON_JOB_CLOSE: closing the last handle kills whatever the run left behind.
        kernel32.CloseHandle(job)

    return subprocess.CompletedProcess(argv, child.returncode, stdout, stderr)


# A new job with the limits set and kill-on-close turned on.
def _create_job(kernel32, limits: JobLimits):
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())

    info = _ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = _LIMIT_ACTIVE_PROCESS | _LIMIT_JOB_MEMORY | _LIMIT_KILL_ON_JOB_CLOSE
    info.BasicLimitInformation.ActiveProcessLimit = limits.processes
    info.JobMemoryLimit = limits.memory_bytes

    if not kernel32.SetInformationJobObject(job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel32.CloseHandle(job)
        raise error

    return job


# Start the child suspended, put it in the job, then let it run, so nothing it spawns escapes the job.
def _start_in_job(kernel32, job, argv: list[str], popen_args: dict) -> subprocess.Popen:
    child = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=NO_WINDOW | _CREATE_SUSPENDED, **popen_args)

    try:
        _assign_and_resume(kernel32, job, child.pid)
    except OSError:
        child.kill()
        _drain(child)
        raise

    return child


# Popen hands back no thread handle, so NtResumeProcess resumes the suspended main thread.
def _assign_and_resume(kernel32, job, pid: int) -> None:
    handle = kernel32.OpenProcess(_PROCESS_TERMINATE | _PROCESS_SET_QUOTA | _PROCESS_SUSPEND_RESUME, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not kernel32.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())

        status = _ntdll().NtResumeProcess(handle)
        if status != 0:
            raise OSError(f"NtResumeProcess failed with status {status & 0xFFFFFFFF:#010x}")
    finally:
        kernel32.CloseHandle(handle)


@functools.cache
def _kernel32():
    # Typed once: the default int return type would cut a 64-bit handle.
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


@functools.cache
def _ntdll():
    from ctypes import wintypes

    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    ntdll.NtResumeProcess.restype = ctypes.c_long
    return ntdll


# Read what a killed child left in its pipes for a short while, then give up on an orphan's pipe.
def _drain(child: subprocess.Popen) -> None:
    try:
        child.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        pass
