# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict sole-root detached Job receipt guard; no process launch."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt
import hashlib

from .precision_owned_job_win32 import _Win32, _OwnedHandle, OwnedProcessError


class _PidList(ctypes.Structure):
    _fields_ = [("assigned", wt.DWORD), ("listed", wt.DWORD),
                ("ids", ctypes.c_size_t * 128)]


class SoleOwnedRoot:
    """Retain exact root handle and reject every observed unexpected Job member."""

    def __init__(self, api: _Win32, job: _OwnedHandle, process: _OwnedHandle):
        self.api, self.job, self.process = api, job, process
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetProcessId.argtypes = [wt.HANDLE]
        kernel.GetProcessId.restype = wt.DWORD
        self.root_pid = int(kernel.GetProcessId(process.value))
        if self.root_pid <= 0:
            raise OwnedProcessError("Cannot identify held owned root")
        image = ctypes.create_unicode_buffer(32768)
        size = wt.DWORD(len(image))
        api.check(api.query_image(process.value, 0, image, ctypes.byref(size)),
                  "Query held sole root image")
        self.root_image = image.value
        self.samples = 0
        self.max_active = 0
        self.final_row = None
        self.initial_row = self.observe()
        if (self.initial_row["active"] != 1 or self.initial_row["total"] != 1 or
                self.initial_row["terminated"] != 0 or
                self.initial_row["ids"] != [self.root_pid]):
            raise OwnedProcessError("Exact suspended sole-root Job not established")

    def observe(self, accounting=None):
        a = self.api.accounting(self.job) if accounting is None else accounting
        pids = _PidList()
        length = wt.DWORD()
        self.api.check(self.api.query_job(self.job.value, 3, ctypes.byref(pids),
                       ctypes.sizeof(pids), ctypes.byref(length)),
                       "Query exact owned Job process IDs")
        if pids.listed > 128 or pids.assigned < pids.listed:
            raise OwnedProcessError("Invalid owned Job process list")
        row = {"total": int(a.total_processes), "active": int(a.active_processes),
               "terminated": int(a.terminated_processes),
               "user_ticks": int(a.total_user_time), "kernel_ticks": int(a.total_kernel_time),
               "list_assigned": int(pids.assigned), "list_listed": int(pids.listed),
               "ids": [int(pid) for pid in pids.ids[:pids.listed]]}
        if (row["total"] != 1 or row["active"] > 1 or row["terminated"] > 1 or
                row["user_ticks"] < 0 or row["kernel_ticks"] < 0 or
                row["list_assigned"] > 1 or row["list_listed"] > 1 or
                any(pid != self.root_pid for pid in row["ids"])):
            raise OwnedProcessError("Unexpected owned Job membership/accounting")
        self.samples += 1
        self.max_active = max(self.max_active, row["active"])
        return row

    def finish(self, accounting, *, completed: bool):
        row = self.observe(accounting)
        if (row["active"] != 0 or row["ids"] or row["list_assigned"] or
                row["list_listed"] or (completed and row["terminated"] != 0)):
            raise OwnedProcessError("Owned Job did not finish as exact sole root")
        self.final_row = row

    def receipt(self, result) -> dict:
        if self.final_row is None:
            raise OwnedProcessError("No independently observed exact Job completion")
        return {
            "root_pid": self.root_pid, "root_image": self.root_image,
            "initial": self.initial_row, "final": self.final_row,
            "sample_count": self.samples, "max_sampled_active": self.max_active,
            "reason": result.reason, "exit_code": result.exit_code,
            "owned_tree_empty": result.tree_empty, "cpu_over_budget": result.cpu_over_budget,
            "output_overflow": result.output_overflow, "wall_seconds": result.elapsed_seconds,
            "user_cpu_seconds": result.user_cpu_seconds, "kernel_cpu_seconds": result.kernel_cpu_seconds,
            "peak_job_memory_bytes": result.peak_job_memory_bytes,
            "stdout_size": len(result.stdout), "stderr_size": len(result.stderr),
            "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
            "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
            "job_total_processes": result.job_total_processes,
        }
