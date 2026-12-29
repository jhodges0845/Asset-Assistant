# SPDX-License-Identifier: GPL-3.0-or-later
"""Fixed synthetic atomic snapshot proof only; no actual application launcher."""
from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import PureWindowsPath
import sys
import threading
import time

from .precision_owned_job_win32 import _Win32, OwnedProcessError
from .precision_owned_job_guard import SoleOwnedRoot
from .precision_owned_scratch import OwnedScratch
from .precision_synthetic_supervisor import _path, _overlap, _verify_pin, _monitor_owned
from .precision_system_root import verify_system_root
from .precision_worker_contract import WorkerLimits, ExitEvidence, ObservedLiveSnapshot

_ATOMIC_SYNTHETIC_SHA = "9ae6712e56f5013f73c186b42dd0a1b660bd08d127709554e8da9bf1f330cd67"
_ATOMIC_MODES = frozenset({"success","missing","leftover","extra","hardlink","hardlink-only","oversize","wrong","nonzero","sleep","cache","cache-extra","cache-large","default-owner"})
_SYNTHETIC_LIMITS = WorkerLimits(3, 3, 128*1024*1024, 4096, 4096, 8192, 64*1024*1024)
_SYNTHETIC_PINS = ("1"*64, "2"*64, "3"*64)

def _environment(base, scratch):
    env = dict(base)
    env["BLENDER_USER_RESOURCES"] = str(PureWindowsPath(scratch) / "profile")
    env["BLENDER_USER_EXTENSIONS"] = str(PureWindowsPath(scratch) / "extensions")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return tuple(sorted(env.items(), key=lambda row: row[0].casefold()))


def _validate_cancel(cancel):
    if cancel is not None and not isinstance(cancel, threading.Event):
        raise OwnedProcessError("Expected trusted cancellation event")
    if cancel is not None and cancel.is_set():
        raise OwnedProcessError("Snapshot generator cancelled before launch")


def _run_snapshot_bound(lease, api, argv, environment, limits, pins, cancel, stack,
                        *, audit=None):
    """Internal process path for the exact synthetic writer only."""
    if (len(argv) != 6 or argv[:4] != (str(_path(sys.executable)), "-I", "-S", "-B")
            or _path(argv[4]).name != "precision_atomic_snapshot_synthetic_fixture.py"
            or argv[5] not in _ATOMIC_MODES or pins != _SYNTHETIC_PINS or limits != _SYNTHETIC_LIMITS):
        raise OwnedProcessError("Only fixed synthetic atomic snapshot argv is supported")
    _validate_cancel(cancel)
    job = api.job(limits.cpu_seconds, limits.memory_bytes, stack)
    process = None
    attached = False
    finished = False
    try:
        lease.prepare_atomic_snapshot_capture(api, job, stack)
        out_read, out_write = api.pipe(stack)
        err_read, err_write = api.pipe(stack)
        stdin = api.stdin_null(stack)
        process, thread = api.start_suspended(
            argv[0], argv, environment, str(lease.root),
            stdin, out_write, err_write, stack)
        stdin.close()
        out_write.close()
        err_write.close()
        api.attach_before_resume(job, process, argv[0])
        attached = True
        sole = SoleOwnedRoot(api, job, process)
        lease.bind_output_process(process)
        _validate_cancel(cancel)
        started = time.monotonic()
        api.resume_owned(thread)
        thread.close()
        result = _monitor_owned(api, job, process, (out_read, err_read),
                                limits, cancel, started, sole=sole)
        finished = True
        if audit is not None:
            audit.append(sole.receipt(result))
            # Bounded evidence only, returned to trusted test caller; no file/log publication.
            audit[-1]["stdout_hex"] = result.stdout.hex()
            audit[-1]["stderr_hex"] = result.stderr.hex()
        if not result.success:
            raise OwnedProcessError("Snapshot generator failed: " + result.reason)
        evidence = ExitEvidence(result.exit_code, False, False, False, False,
                                result.tree_empty, True, len(result.stdout), len(result.stderr))
        observed = lease.finalize_atomic_snapshot_capture(result.stdout, evidence, *pins, limits, audit)
        return observed
    finally:
        try:
            if attached:
                if not finished:
                    api.stop_job(job)
                if process is not None and process.value is not None:
                    api.wait_exited(process, 3000)
                api.wait_empty(job)
            elif process is not None and process.value is not None:
                api.stop_suspended(process)
        finally:
            lease.close()


def run_synthetic_atomic_snapshot_capture(lease: OwnedScratch, interpreter_sha256: str,
                                   script_path: str, mode: str,
                                   cancel: threading.Event | None = None, *,
                                   audit: list[dict] | None = None) -> ObservedLiveSnapshot:
    """Exact test-only current interpreter and fixed pinned synthetic writer."""
    if os.name != "nt" or type(lease) is not OwnedScratch or mode not in _ATOMIC_MODES:
        raise OwnedProcessError("Unsupported synthetic snapshot invocation")
    _validate_cancel(cancel)
    exe, script, scratch = _path(sys.executable), _path(script_path), _path(str(lease.root))
    api = _Win32()
    system = _path(api.system_root())
    parents = (exe.parent, script.parent, scratch, system)
    if script.name != "precision_atomic_snapshot_synthetic_fixture.py" or any(
            _overlap(left, right) for i, left in enumerate(parents) for right in parents[i+1:]):
        raise OwnedProcessError("Synthetic snapshot code/root mismatch")
    with ExitStack() as stack:
        _verify_pin(exe, interpreter_sha256, 64*1024*1024, stack)
        _verify_pin(script, _ATOMIC_SYNTHETIC_SHA, 64*1024, stack)

        base = (("SystemRoot", str(system)), ("WINDIR", str(system)),
                ("PATH", str(exe.parent) + ";" + str(system/"System32")),
                ("TEMP", str(scratch/"temp")), ("TMP", str(scratch/"temp")),
                ("HOME", str(scratch/"profile")), ("USERPROFILE", str(scratch/"profile")))
        verify_system_root(api,base,str(exe.parent),stack)
        argv = (str(exe), "-I", "-S", "-B", str(script), mode)
        return _run_snapshot_bound(lease, api, argv, _environment(base, str(scratch)),
                                   _SYNTHETIC_LIMITS, _SYNTHETIC_PINS, cancel, stack, audit=audit)
