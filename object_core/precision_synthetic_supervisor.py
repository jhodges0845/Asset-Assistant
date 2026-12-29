# SPDX-License-Identifier: GPL-3.0-or-later
"""Private synthetic-only Windows owned-child proof; no Blender/product API.

The caller is trusted test code, not a candidate manifest. Only the exact
reviewed synthetic test script is executable here; no API accepts arbitrary
argv, env, script bytes, or a candidate-supplied executable. The synthetic
interpreter is from a trusted test installation and pinned by digest, NOT a
qualified Blender dependency inventory. Windows Job Objects are process
resource supervision, not a filesystem/network/security sandbox.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import hmac
import os
import sys
from pathlib import PureWindowsPath
import threading
import time

from .precision_fixture_registry import _digest, _integer
from .precision_worker_contract import WorkerLimits
from .precision_win32_io import locked_directory, FileSafetyError
from .precision_owned_job_win32 import _Win32, _OwnedHandle, OwnedProcessError
from .precision_owned_job_guard import SoleOwnedRoot
from .precision_system_root import verify_system_root

# Exact reviewed tests/core/precision_synthetic_worker_fixture.py. This pin
# authorizes only this synthetic test script, not arbitrary Python source.
_SYNTHETIC_SCRIPT_SHA = "d756a4a63a1184a7f1f73b195bce75d2d12f34947e2cc426b2991b4075bc2677"
_MODES = frozenset({"success", "nonzero", "sleep", "stdout-overflow",
                    "stderr-overflow", "aggregate-overflow", "child",
                    "breakaway", "cpu", "memory"})


def _path(value: str) -> PureWindowsPath:
    if (not isinstance(value, str) or not 4 <= len(value) <= 240 or
            any(ord(char) < 32 or char in '<>:"/|?*;' for char in value[2:])):
        raise OwnedProcessError("Invalid trusted test path")
    path = PureWindowsPath(value)
    if (not path.is_absolute() or len(path.drive) != 2 or
            str(path) != value or ".." in path.parts):
        raise OwnedProcessError("Expected exact local absolute test path")
    return path


def _overlap(left: PureWindowsPath, right: PureWindowsPath) -> bool:
    return left == right or left in right.parents or right in left.parents


@dataclass(frozen=True)
class SyntheticPolicy:
    """Trusted test harness configuration only; never deserialize candidate data."""
    executable: str
    executable_sha256: str
    script: str
    scratch: str
    system_root: str

    def __post_init__(self) -> None:
        exe, script, scratch, system = map(_path, (
            self.executable, self.script, self.scratch, self.system_root))
        if exe.name.casefold() != "python.exe" or script.name != "precision_synthetic_worker_fixture.py":
            raise OwnedProcessError("Only the pinned synthetic interpreter/script are supported")
        parents = (exe.parent, script.parent, scratch, system)
        if any(_overlap(left, right) for i, left in enumerate(parents)
               for right in parents[i + 1:]):
            raise OwnedProcessError("Synthetic runtime, code, scratch and system roots overlap")
        _digest(self.executable_sha256)


@dataclass(frozen=True)
class SyntheticLimits:
    wall_seconds: int = 5
    cpu_seconds: int = 3
    memory_bytes: int = 128 * 1024 * 1024
    stdout_bytes: int = 1024
    stderr_bytes: int = 1024
    total_pipe_bytes: int = 2048

    def __post_init__(self) -> None:
        _integer(self.wall_seconds, 15)
        _integer(self.cpu_seconds, 10)
        _integer(self.memory_bytes, 512 * 1024 * 1024)
        _integer(self.stdout_bytes, 64 * 1024)
        _integer(self.stderr_bytes, 64 * 1024)
        _integer(self.total_pipe_bytes, 64 * 1024)
        if self.total_pipe_bytes < max(self.stdout_bytes, self.stderr_bytes):
            raise OwnedProcessError("Aggregate synthetic pipe budget is too small")


@dataclass(frozen=True)
class SyntheticResult:
    reason: str
    exit_code: int
    stdout: bytes
    stderr: bytes
    output_overflow: bool
    tree_empty: bool
    cpu_over_budget: bool
    elapsed_seconds: float
    user_cpu_seconds: float
    kernel_cpu_seconds: float
    peak_job_memory_bytes: int
    job_total_processes: int

    @property
    def success(self) -> bool:
        return (self.reason == "completed" and self.exit_code == 0 and
                not self.output_overflow and self.tree_empty and not self.cpu_over_budget)


def _verify_pin(path: PureWindowsPath, digest: str, maximum: int,
                stack: ExitStack) -> None:
    api, parent = locked_directory(str(path.parent), stack)
    handle = api.lock_existing(parent / path.name, False, stack)
    size = api.inspect(handle, False).size
    if not 1 <= size <= maximum:
        raise OwnedProcessError("Synthetic executable/script outside byte budget")
    api.require_default_stream(handle, False)
    data = api.read_exact(handle, size)
    api.require_default_stream(handle, False)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), digest):
        raise OwnedProcessError("Synthetic executable/script digest mismatch")
    # The file and ancestry locks remain held until the child is gone.


def _empty_scratch(path) -> None:
    with os.scandir(path) as entries:
        if next(entries, None) is not None:
            raise OwnedProcessError("Synthetic scratch must remain empty")


def _environment(policy: SyntheticPolicy) -> tuple[tuple[str, str], ...]:
    # Fixed allowlist, no ambient os.environ. Synthetic code emits only pipes.
    return tuple(sorted({
        "SystemRoot": policy.system_root, "WINDIR": policy.system_root,
        "PATH": str(PureWindowsPath(policy.executable).parent) + ";" +
                str(PureWindowsPath(policy.system_root) / "System32"),
        "TEMP": policy.scratch, "TMP": policy.scratch,
        "HOME": policy.scratch, "USERPROFILE": policy.scratch,
        "APPDATA": policy.scratch, "LOCALAPPDATA": policy.scratch,
    }.items(), key=lambda item: item[0].casefold()))


def _monitor_owned(api: _Win32, job: _OwnedHandle, process: _OwnedHandle,
                   readers: tuple[_OwnedHandle, _OwnedHandle],
                   limits: SyntheticLimits | WorkerLimits,
                   cancel: threading.Event | None, started: float,
                   sole: SoleOwnedRoot | None = None) -> SyntheticResult:
    """Bounded owned-job/pipe accounting; retained root handle is caller-owned."""
    buffers = [bytearray(), bytearray()]
    caps = [limits.stdout_bytes, limits.stderr_bytes]
    eof = [False, False]
    reason = "completed"
    overflow = False
    deadline = started + limits.wall_seconds
    cpu_budget_ticks = limits.cpu_seconds * 10_000_000
    while True:
        for i, reader in enumerate(readers):
            if eof[i]:
                continue
            chunk, eof[i] = api.pipe_chunk(reader)
            available = min(caps[i] - len(buffers[i]),
                            limits.total_pipe_bytes - sum(map(len, buffers)))
            if len(chunk) > available:
                buffers[i].extend(chunk[:available])
                overflow = True
                break
            buffers[i].extend(chunk)
        if overflow:
            reason = "output-limit"
            break
        if cancel is not None and cancel.is_set():
            reason = "cancelled"
            break
        if time.monotonic() >= deadline:
            reason = "timeout"
            break
        # The OS job user-time limit is periodic/coarse. Independently
        # poll total user+kernel time and stop at the configured
        # budget. This is not a precise hard CPU cutoff: scheduling
        # and accounting granularity may overshoot; final accounting
        # always refuses any over-budget success.
        observed = api.accounting(job)
        if sole is not None:
            sole.observe(observed)
        if (observed.total_user_time < 0 or observed.total_kernel_time < 0):
            raise OwnedProcessError("Invalid owned job CPU accounting")
        if observed.total_user_time + observed.total_kernel_time >= cpu_budget_ticks:
            reason = "cpu-limit"
            break
        if api.is_exited(process) and all(eof):
            break
        time.sleep(0.005)

    if reason != "completed":
        api.stop_job(job)
    api.wait_exited(process, 3000)
    code = api.code(process)
    accounting = api.wait_empty(job)
    if sole is not None:
        sole.finish(accounting, completed=(reason == "completed" and code == 0))
    peak = api.limits(job).peak_job_memory
    if accounting.total_user_time < 0 or accounting.total_kernel_time < 0:
        raise OwnedProcessError("Invalid final owned job CPU accounting")
    cpu_over_budget = (
        accounting.total_user_time + accounting.total_kernel_time > cpu_budget_ticks)
    elapsed = time.monotonic() - started
    if reason == "completed":
        if cpu_over_budget:
            reason = "cpu-limit"
        elif peak > limits.memory_bytes:
            reason = "memory-limit"
        elif elapsed > limits.wall_seconds:
            reason = "timeout"
        elif code != 0:
            reason = "exit-failure"
    return SyntheticResult(
        reason, code, bytes(buffers[0]), bytes(buffers[1]), overflow,
        accounting.active_processes == 0, cpu_over_budget, elapsed,
        accounting.total_user_time / 10_000_000,
        accounting.total_kernel_time / 10_000_000,
        peak, accounting.total_processes)


def run_synthetic_worker(policy: SyntheticPolicy, mode: str,
                         limits: SyntheticLimits,
                         cancel: threading.Event | None = None) -> SyntheticResult:
    """Run only the reviewed synthetic worker with proven owned-process limits.

    Trusted caller supplies an already-owned empty test scratch directory.
    This does not create a secure scratch tree or qualify actual installed
    Blender runtime dependencies. No existing process is located by PID/name
    or terminated. Output overflow, timeout or cancellation cannot be success.
    """
    if os.name != "nt":
        raise OwnedProcessError("Synthetic supervisor requires Windows")
    if (type(policy) is not SyntheticPolicy or type(limits) is not SyntheticLimits or
            not isinstance(mode, str) or mode not in _MODES):
        raise OwnedProcessError("Unsupported synthetic test policy or mode")
    if cancel is not None and not isinstance(cancel, threading.Event):
        raise OwnedProcessError("Expected trusted cancellation event")
    if cancel is not None and cancel.is_set():
        raise OwnedProcessError("Synthetic run cancelled before launch")

    # The synthetic proof can launch only the actual trusted test interpreter,
    # not even an arbitrary digest-pinned program named python.exe.
    if _path(policy.executable) != _path(sys.executable):
        raise OwnedProcessError("Synthetic executable is not the current test interpreter")
    api = _Win32()
    if _path(policy.system_root) != _path(api.system_root()):
        raise OwnedProcessError("Synthetic system root does not match Windows")
    with ExitStack() as stack:
        try:
            _verify_pin(_path(policy.executable), policy.executable_sha256,
                        64 * 1024 * 1024, stack)
            _verify_pin(_path(policy.script), _SYNTHETIC_SCRIPT_SHA, 64 * 1024, stack)
            _, scratch = locked_directory(policy.scratch, stack)
            verify_system_root(api, _environment(policy),
                               str(_path(policy.executable).parent), stack)
            _empty_scratch(scratch)
        except FileSafetyError as exc:
            raise OwnedProcessError("Cannot establish synthetic path safety") from exc

        if cancel is not None and cancel.is_set():
            raise OwnedProcessError("Synthetic run cancelled before launch")
        job = api.job(limits.cpu_seconds, limits.memory_bytes, stack)
        out_read, out_write = api.pipe(stack)
        err_read, err_write = api.pipe(stack)
        stdin = api.stdin_null(stack)
        process = None
        attached = False
        started = time.monotonic()
        try:
            argv = (policy.executable, "-I", "-S", "-B", policy.script, mode)
            process, thread = api.start_suspended(
                policy.executable, argv, _environment(policy), policy.scratch,
                stdin, out_write, err_write, stack)
            # Parent copies cannot hold the child's pipes open.
            stdin.close()
            out_write.close()
            err_write.close()
            api.attach_before_resume(job, process, policy.executable)
            attached = True
            sole = SoleOwnedRoot(api, job, process)
            if cancel is not None and cancel.is_set():
                raise OwnedProcessError("Synthetic run cancelled before resume")
            started = time.monotonic()
            api.resume_owned(thread)
            thread.close()
            result = _monitor_owned(api, job, process, (out_read, err_read),
                                    limits, cancel, started, sole=sole)
            process.close()
            _empty_scratch(scratch)
            return result
        except BaseException:
            # If the job assignment did not complete, our new root is still
            # suspended. After attachment, kill only the owned job.
            if attached:
                api.stop_job(job)
                if process is not None and process.value is not None:
                    api.wait_exited(process, 3000)
                    process.close()
                api.wait_empty(job)
            elif process is not None and process.value is not None:
                api.stop_suspended(process)
                process.close()
            raise
