# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic scalar v2 lease-to-supervisor integration.

No production runtime or Blender launch entry exists here. The actual worker
needs an independently qualified, held official runtime closure and reviewed
installed bootstrap policy anchor. This exact synthetic current-interpreter
fixture proves owned protocol/pipe/input/output integration only, not a
filesystem/network sandbox or Blender exporter compatibility.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import os
from pathlib import PureWindowsPath
import sys
import threading
import time

from .precision_fixture_registry import _digest
from .precision_owned_scratch import OwnedScratch
from .precision_owned_job_guard import SoleOwnedRoot
from .precision_system_root import verify_system_root
from .precision_owned_job_win32 import _Win32, OwnedProcessError
from .precision_synthetic_supervisor import (
    _path, _overlap, _verify_pin, _monitor_owned, SyntheticLimits,
)
from .precision_worker_contract import ExitEvidence, ObservedOutput
from .precision_win32_io import locked_directory


_FIXTURE_SHA = "c59909917d80b8864ae473d69c72e136caa6cea944c5c44fa769d819b5ee77b1"
_MODES = frozenset({"success", "wrong", "overflow", "sleep", "nonzero"})


@dataclass(frozen=True)
class ScalarSyntheticPolicy:
    """Trusted test harness only, not candidate input or a real launch policy."""
    interpreter_sha256: str
    fixture_script: str

    def __post_init__(self) -> None:
        _digest(self.interpreter_sha256)
        if _path(self.fixture_script).name != "precision_scalar_synthetic_fixture.py":
            raise OwnedProcessError("Only exact synthetic scalar fixture is supported")


def run_synthetic_scalar_worker(lease: OwnedScratch, policy: ScalarSyntheticPolicy,
                                mode: str, cancel: threading.Event | None = None
                                ) -> tuple[ObservedOutput, ...]:
    """Run fixed synthetic v2 worker; return validated immutable output only.

    The lease stays live, and caller owns subsequent package publication. Any
    failed or unsupported run raises rather than permitting stock fallback.
    """
    if (os.name != "nt" or type(lease) is not OwnedScratch or
            type(policy) is not ScalarSyntheticPolicy or
            type(mode) is not str or mode not in _MODES):
        raise OwnedProcessError("Unsupported synthetic scalar invocation")
    if cancel is not None and not isinstance(cancel, threading.Event):
        raise OwnedProcessError("Expected trusted cancellation event")
    if cancel is not None and cancel.is_set():
        raise OwnedProcessError("Synthetic scalar cancelled before launch")

    plan = lease.verify_read_locked()
    executable = _path(sys.executable)
    script = _path(policy.fixture_script)
    scratch = _path(str(lease.root))
    api = _Win32()
    system = _path(api.system_root())
    parents = (executable.parent, script.parent, scratch, system)
    if any(_overlap(left, right) for i, left in enumerate(parents)
           for right in parents[i + 1:]):
        raise OwnedProcessError("Synthetic scalar roots overlap")
    # Bind exclusively to a nonproduction synthetic fixture policy. The real
    # Blender.exe/bootstrap paths in the inert plan are never executed.
    if (plan.live_snapshot is None or
            plan.runtime.pin.blender_build != "synthetic-scalar-owned" or
            plan.runtime.pin.executable_sha256 != policy.interpreter_sha256 or
            plan.runtime.pin.worker_sha256 != _FIXTURE_SHA or
            plan.executable != str(executable.parent / "blender.exe") or
            plan.runtime.worker_path != str(script.parent / "precision_worker_bootstrap.py") or
            _path(dict(plan.environment).get("SystemRoot")) != system or
            plan.cwd != str(scratch)):
        raise OwnedProcessError("Scalar plan is not the exact synthetic harness")
    limits = SyntheticLimits(
        plan.limits.wall_seconds, plan.limits.cpu_seconds, plan.limits.memory_bytes,
        plan.limits.stdout_bytes, plan.limits.stderr_bytes, plan.limits.total_pipe_bytes)

    with ExitStack() as stack:
        _verify_pin(executable, policy.interpreter_sha256, 64 * 1024 * 1024, stack)
        _verify_pin(script, _FIXTURE_SHA, 64 * 1024, stack)
        verify_system_root(api, plan.environment, str(executable.parent), stack)
        if cancel is not None and cancel.is_set():
            raise OwnedProcessError("Synthetic scalar cancelled before launch")
        job = api.job(limits.cpu_seconds, limits.memory_bytes, stack)
        # Job must outlive the outer lease cleanup, including failure. The
        # inner operation closes the lease only after independently verified
        # empty, before the local ExitStack releases the exact job handles.
        process = None
        attached = False
        monitor_finished = False
        try:
            lease.prepare_outputs(api, job)
            out_read, out_write = api.pipe(stack)
            err_read, err_write = api.pipe(stack)
            stdin = api.stdin_null(stack)
            argv = (str(executable), "-I", "-S", "-B", str(script), mode)
            process, thread = api.start_suspended(
                str(executable), argv, plan.environment, str(scratch),
                stdin, out_write, err_write, stack)
            stdin.close()
            out_write.close()
            err_write.close()
            api.attach_before_resume(job, process, str(executable))
            attached = True
            sole = SoleOwnedRoot(api, job, process)
            lease.bind_output_process(process)
            if cancel is not None and cancel.is_set():
                raise OwnedProcessError("Synthetic scalar cancelled before resume")
            started = time.monotonic()
            api.resume_owned(thread)
            thread.close()
            result = _monitor_owned(api, job, process, (out_read, err_read),
                                    limits, cancel, started, sole=sole)
            monitor_finished = True
            if not result.success:
                raise OwnedProcessError("Synthetic scalar worker failed: " + result.reason)
            evidence = ExitEvidence(
                result.exit_code, False, False, False, False,
                result.tree_empty, True, len(result.stdout), len(result.stderr))
            return lease.finalize_outputs(evidence)
        finally:
            # Cleanup never relies on PID/name. If wait-empty cannot be
            # established, lease.close refuses all file deletion and raises.
            try:
                if attached:
                    if not monitor_finished:
                        api.stop_job(job)
                    if process is not None and process.value is not None:
                        api.wait_exited(process, 3000)
                    api.wait_empty(job)
                elif process is not None and process.value is not None:
                    api.stop_suspended(process)
            finally:
                lease.close()
