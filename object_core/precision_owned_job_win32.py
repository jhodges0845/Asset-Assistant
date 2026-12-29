# SPDX-License-Identifier: GPL-3.0-or-later
"""Private Win32 owned-process primitives for a synthetic supervisor proof.

A Job Object bounds process resources, not filesystem/network access or
same-user code execution. No arbitrary candidate program is exposed here.
No process is created on import. Fail closed if nested jobs are unavailable.
"""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import ntpath
import os
import subprocess
import time

_HANDLE = wintypes.HANDLE
_DWORD = wintypes.DWORD
_BOOL = wintypes.BOOL
_PTR = ctypes.c_void_p
_SIZE = ctypes.c_size_t
_LONGLONG = ctypes.c_longlong
_INVALID_HANDLE = ctypes.c_void_p(-1).value
_WAIT_OBJECT = 0
_WAIT_TIMEOUT = 258
_TERMINATION_CODE = 0xE0000001
_LIMIT_FLAGS = 0x2 | 0x4 | 0x8 | 0x100 | 0x200 | 0x2000
# PROCESS_TIME | JOB_TIME | ACTIVE_PROCESS | PROCESS_MEMORY |
# JOB_MEMORY | KILL_ON_JOB_CLOSE; neither breakaway flag is present.
_CREATE_FLAGS = 0x4 | 0x400 | 0x80000 | 0x00000008
# SUSPENDED | UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT | DETACHED_PROCESS.


class OwnedProcessError(RuntimeError):
    """The required ownership or resource guarantees could not be established."""


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [("length", _DWORD), ("descriptor", _PTR), ("inherit", _BOOL)]


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", _DWORD), ("reserved", wintypes.LPWSTR),
        ("desktop", wintypes.LPWSTR), ("title", wintypes.LPWSTR),
        ("x", _DWORD), ("y", _DWORD), ("x_size", _DWORD), ("y_size", _DWORD),
        ("x_chars", _DWORD), ("y_chars", _DWORD), ("fill", _DWORD),
        ("flags", _DWORD), ("show", wintypes.WORD), ("reserved2_size", wintypes.WORD),
        ("reserved2", _PTR), ("stdin", _HANDLE), ("stdout", _HANDLE),
        ("stderr", _HANDLE),
    ]


class _StartupInfoEx(ctypes.Structure):
    _fields_ = [("startup", _StartupInfo), ("attributes", _PTR)]


class _ProcessInfo(ctypes.Structure):
    _fields_ = [("process", _HANDLE), ("thread", _HANDLE),
                ("pid", _DWORD), ("tid", _DWORD)]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_user_time", _LONGLONG), ("per_job_user_time", _LONGLONG),
        ("flags", _DWORD), ("minimum_working_set", _SIZE),
        ("maximum_working_set", _SIZE), ("active_process_limit", _DWORD),
        ("affinity", _SIZE), ("priority_class", _DWORD), ("scheduling_class", _DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in
                ("read_ops", "write_ops", "other_ops", "read_bytes",
                 "write_bytes", "other_bytes")]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits), ("io", _IoCounters),
        ("process_memory_limit", _SIZE), ("job_memory_limit", _SIZE),
        ("peak_process_memory", _SIZE), ("peak_job_memory", _SIZE),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("total_user_time", _LONGLONG), ("total_kernel_time", _LONGLONG),
        ("period_user_time", _LONGLONG), ("period_kernel_time", _LONGLONG),
        ("page_faults", _DWORD), ("total_processes", _DWORD),
        ("active_processes", _DWORD), ("terminated_processes", _DWORD),
    ]


class _OwnedHandle:
    def __init__(self, api: _Win32, value: int | None, stack: ExitStack):
        if value in (None, 0, _INVALID_HANDLE):
            raise OwnedProcessError(f"Invalid owned handle (Win32 {ctypes.get_last_error()})")
        self.api = api
        self.value = value
        stack.callback(self.close)

    def close(self) -> None:
        if self.value is not None:
            value, self.value = self.value, None
            self.api.check(self.api.close_handle(value), "Close owned handle")


class _Win32:
    def __init__(self) -> None:
        if os.name != "nt":
            raise OwnedProcessError("Owned process proof requires Windows")
        dll = ctypes.WinDLL("kernel32", use_last_error=True)

        def bind(name, args, result):
            function = getattr(dll, name)
            function.argtypes = args
            function.restype = result
            return function

        self.close_handle = bind("CloseHandle", [_HANDLE], _BOOL)
        self.windows_directory = bind("GetWindowsDirectoryW", [wintypes.LPWSTR, _DWORD], _DWORD)
        self.create_job = bind("CreateJobObjectW", [_PTR, wintypes.LPCWSTR], _HANDLE)
        self.set_job = bind("SetInformationJobObject", [_HANDLE, ctypes.c_int,
                                                       _PTR, _DWORD], _BOOL)
        self.query_job = bind("QueryInformationJobObject", [_HANDLE, ctypes.c_int,
                      _PTR, _DWORD, ctypes.POINTER(_DWORD)], _BOOL)
        self.assign_job = bind("AssignProcessToJobObject", [_HANDLE, _HANDLE], _BOOL)
        self.in_job = bind("IsProcessInJob", [_HANDLE, _HANDLE, ctypes.POINTER(_BOOL)], _BOOL)
        self.terminate_job = bind("TerminateJobObject", [_HANDLE, _DWORD], _BOOL)
        self.terminate_process = bind("TerminateProcess", [_HANDLE, _DWORD], _BOOL)
        self.wait = bind("WaitForSingleObject", [_HANDLE, _DWORD], _DWORD)
        self.exit_code = bind("GetExitCodeProcess", [_HANDLE, ctypes.POINTER(_DWORD)], _BOOL)
        self.resume = bind("ResumeThread", [_HANDLE], _DWORD)
        self.query_image = bind("QueryFullProcessImageNameW", [_HANDLE, _DWORD,
                       wintypes.LPWSTR, ctypes.POINTER(_DWORD)], _BOOL)
        self.create_pipe = bind("CreatePipe", [ctypes.POINTER(_HANDLE),
                      ctypes.POINTER(_HANDLE), ctypes.POINTER(_SecurityAttributes), _DWORD], _BOOL)
        self.handle_info = bind("SetHandleInformation", [_HANDLE, _DWORD, _DWORD], _BOOL)
        self.create_file = bind("CreateFileW", [wintypes.LPCWSTR, _DWORD, _DWORD,
                        ctypes.POINTER(_SecurityAttributes), _DWORD, _DWORD, _HANDLE], _HANDLE)
        self.peek = bind("PeekNamedPipe", [_HANDLE, _PTR, _DWORD, ctypes.POINTER(_DWORD),
                     ctypes.POINTER(_DWORD), ctypes.POINTER(_DWORD)], _BOOL)
        self.read = bind("ReadFile", [_HANDLE, _PTR, _DWORD, ctypes.POINTER(_DWORD), _PTR], _BOOL)
        self.init_attrs = bind("InitializeProcThreadAttributeList", [_PTR, _DWORD,
                                       _DWORD, ctypes.POINTER(_SIZE)], _BOOL)
        self.update_attr = bind("UpdateProcThreadAttribute", [_PTR, _DWORD, _SIZE,
                               _PTR, _SIZE, _PTR, ctypes.POINTER(_SIZE)], _BOOL)
        self.delete_attrs = bind("DeleteProcThreadAttributeList", [_PTR], None)
        self.create_process = bind("CreateProcessW", [wintypes.LPCWSTR, wintypes.LPWSTR,
                    _PTR, _PTR, _BOOL, _DWORD, _PTR, wintypes.LPCWSTR,
                    ctypes.POINTER(_StartupInfo), ctypes.POINTER(_ProcessInfo)], _BOOL)

    @staticmethod
    def check(ok: int, action: str) -> None:
        if not ok:
            raise OwnedProcessError(f"{action} failed (Win32 {ctypes.get_last_error()})")

    def system_root(self) -> str:
        path = ctypes.create_unicode_buffer(32768)
        length = self.windows_directory(path, len(path))
        if not 0 < length < len(path):
            raise OwnedProcessError("Cannot verify actual Windows system root")
        return path.value

    def job(self, cpu_seconds: int, memory_bytes: int, stack: ExitStack) -> _OwnedHandle:
        handle = _OwnedHandle(self, self.create_job(None, None), stack)
        limits = _ExtendedLimits()
        limits.basic.flags = _LIMIT_FLAGS
        limits.basic.active_process_limit = 1
        limits.basic.per_process_user_time = cpu_seconds * 10_000_000
        limits.basic.per_job_user_time = cpu_seconds * 10_000_000
        limits.process_memory_limit = memory_bytes
        limits.job_memory_limit = memory_bytes
        self.check(self.set_job(handle.value, 9, ctypes.byref(limits),
                                ctypes.sizeof(limits)), "Set owned job limits")
        actual = self.limits(handle)
        if (actual.basic.flags != _LIMIT_FLAGS or actual.basic.active_process_limit != 1 or
                actual.basic.per_process_user_time != limits.basic.per_process_user_time or
                actual.basic.per_job_user_time != limits.basic.per_job_user_time or
                actual.process_memory_limit != memory_bytes or
                actual.job_memory_limit != memory_bytes):
            raise OwnedProcessError("Owned job limits did not round-trip exactly")
        return handle

    def limits(self, job: _OwnedHandle) -> _ExtendedLimits:
        value = _ExtendedLimits()
        self.check(self.query_job(job.value, 9, ctypes.byref(value),
                                  ctypes.sizeof(value), None), "Query owned job limits")
        return value

    def accounting(self, job: _OwnedHandle) -> _Accounting:
        value = _Accounting()
        self.check(self.query_job(job.value, 1, ctypes.byref(value),
                                  ctypes.sizeof(value), None), "Query owned job accounting")
        return value

    def pipe(self, stack: ExitStack) -> tuple[_OwnedHandle, _OwnedHandle]:
        read, write = _HANDLE(), _HANDLE()
        security = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
        self.check(self.create_pipe(ctypes.byref(read), ctypes.byref(write),
                                    ctypes.byref(security), 4096), "Create owned pipe")
        reader = _OwnedHandle(self, read.value, stack)
        writer = _OwnedHandle(self, write.value, stack)
        self.check(self.handle_info(reader.value, 1, 0), "Clear read handle inheritance")
        return reader, writer

    def stdin_null(self, stack: ExitStack) -> _OwnedHandle:
        security = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
        return _OwnedHandle(self, self.create_file(
            "NUL", 0x80000000, 3, ctypes.byref(security), 3, 0x80, None), stack)

    def start_suspended(self, executable: str, argv: tuple[str, ...],
                        environment: tuple[tuple[str, str], ...], cwd: str,
                        stdin: _OwnedHandle, stdout: _OwnedHandle,
                        stderr: _OwnedHandle, stack: ExitStack
                        ) -> tuple[_OwnedHandle, _OwnedHandle]:
        size = _SIZE()
        result = self.init_attrs(None, 1, 0, ctypes.byref(size))
        if result or ctypes.get_last_error() != 122 or not 0 < size.value <= 1024 * 1024:
            raise OwnedProcessError("Cannot size explicit handle inheritance list")
        buffer = ctypes.create_string_buffer(size.value)
        self.check(self.init_attrs(buffer, 1, 0, ctypes.byref(size)),
                   "Initialize explicit handle inheritance")
        stack.callback(self.delete_attrs, buffer)
        handles = (_HANDLE * 3)(stdin.value, stdout.value, stderr.value)
        self.check(self.update_attr(buffer, 0, 0x00020002, handles,
                                    ctypes.sizeof(handles), None, None),
                   "Set explicit standard-handle inheritance")
        startup = _StartupInfoEx()
        startup.startup.cb = ctypes.sizeof(startup)
        startup.startup.flags = 0x100  # STARTF_USESTDHANDLES
        startup.startup.stdin = stdin.value
        startup.startup.stdout = stdout.value
        startup.startup.stderr = stderr.value
        startup.attributes = ctypes.addressof(buffer)
        information = _ProcessInfo()
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        env = ctypes.create_unicode_buffer(
            "\x00".join(f"{key}={value}" for key, value in environment) + "\x00\x00")
        self.check(self.create_process(
            executable, command, None, None, True, _CREATE_FLAGS, env, cwd,
            ctypes.byref(startup.startup), ctypes.byref(information)),
            "Create trusted worker suspended")
        process = _OwnedHandle(self, information.process, stack)
        try:
            thread = _OwnedHandle(self, information.thread, stack)
        except BaseException:
            # CreateProcess succeeded, so never abandon the suspended root.
            self.stop_suspended(process)
            process.close()
            raise
        return process, thread

    def attach_before_resume(self, job: _OwnedHandle, process: _OwnedHandle,
                             executable: str) -> None:
        self.check(self.assign_job(job.value, process.value), "Assign suspended process to owned job")
        member = _BOOL()
        self.check(self.in_job(process.value, job.value, ctypes.byref(member)),
                   "Verify owned job membership")
        if not member.value:
            raise OwnedProcessError("Suspended process is not in owned job")
        image = ctypes.create_unicode_buffer(32768)
        length = _DWORD(len(image))
        self.check(self.query_image(process.value, 0, image, ctypes.byref(length)),
                   "Query suspended executable path")
        if ntpath.normcase(image.value) != ntpath.normcase(executable):
            raise OwnedProcessError("Suspended process image path differs from pin")

    def resume_owned(self, thread: _OwnedHandle) -> None:
        if self.resume(thread.value) != 1:
            raise OwnedProcessError("Expected exactly one suspended primary thread")

    def is_exited(self, process: _OwnedHandle) -> bool:
        result = self.wait(process.value, 0)
        if result not in (_WAIT_OBJECT, _WAIT_TIMEOUT):
            raise OwnedProcessError("Cannot inspect owned process state")
        return result == _WAIT_OBJECT

    def wait_exited(self, process: _OwnedHandle, milliseconds: int) -> None:
        if self.wait(process.value, milliseconds) != _WAIT_OBJECT:
            raise OwnedProcessError("Owned process did not terminate within cleanup bound")

    def code(self, process: _OwnedHandle) -> int:
        code = _DWORD()
        self.check(self.exit_code(process.value, ctypes.byref(code)), "Read owned process exit code")
        return code.value

    def stop_suspended(self, process: _OwnedHandle) -> None:
        # Failure before job association: terminate only our new process handle.
        if not self.is_exited(process):
            self.check(self.terminate_process(process.value, _TERMINATION_CODE),
                       "Terminate owned suspended process")
        self.wait_exited(process, 3000)

    def stop_job(self, job: _OwnedHandle) -> None:
        self.check(self.terminate_job(job.value, _TERMINATION_CODE), "Terminate owned job")

    def wait_empty(self, job: _OwnedHandle) -> _Accounting:
        deadline = time.monotonic() + 3
        while True:
            accounting = self.accounting(job)
            if accounting.active_processes == 0:
                return accounting
            if time.monotonic() >= deadline:
                raise OwnedProcessError("Owned job did not become empty")
            time.sleep(0.01)

    def pipe_chunk(self, reader: _OwnedHandle) -> tuple[bytes, bool]:
        # Only this one loop reads each owned anonymous pipe. Peek first,
        # then read no more than known available bytes; no blocking read or
        # reader thread on this private handle.
        available = _DWORD()
        if not self.peek(reader.value, None, 0, None, ctypes.byref(available), None):
            if ctypes.get_last_error() in (109, 232):
                return b"", True
            raise OwnedProcessError("Owned pipe peek failed")
        if available.value == 0:
            return b"", False
        requested = min(4096, available.value)
        buffer = ctypes.create_string_buffer(requested)
        count = _DWORD()
        if not self.read(reader.value, buffer, requested, ctypes.byref(count), None):
            if ctypes.get_last_error() in (109, 232):
                return b"", True
            raise OwnedProcessError("Owned pipe read failed")
        if not 0 < count.value <= requested:
            raise OwnedProcessError("Unexpected owned pipe read length")
        return buffer.raw[:count.value], False
