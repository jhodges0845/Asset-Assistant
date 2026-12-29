# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual Windows synthetic owned-child proof, plus portable refusal tests."""
from contextlib import ExitStack
from dataclasses import replace
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from object_core.precision_owned_job_win32 import (
    OwnedProcessError, _Win32, _SecurityAttributes, _OwnedHandle,
)
from object_core.precision_synthetic_supervisor import (
    SyntheticLimits, SyntheticPolicy, _SYNTHETIC_SCRIPT_SHA,
    run_synthetic_worker,
)


class SyntheticPolicyTests(unittest.TestCase):
    def test_unsupported_os_refuses_without_launch(self):
        with patch("object_core.precision_synthetic_supervisor.os.name", "posix"):
            with self.assertRaises(OwnedProcessError):
                run_synthetic_worker(None, "success", SyntheticLimits())

    def test_invalid_policy_and_limits(self):
        base = SyntheticPolicy(r"C:\Trusted\python.exe", "a" * 64,
                               r"C:\Code\precision_synthetic_worker_fixture.py",
                               r"C:\Scratch", r"C:\System")
        for field, value in (("executable", r"C:\Trusted\evil.exe"),
                             ("script", r"C:\Code\evil.py"),
                             ("scratch", r"C:\Trusted\inside"),
                             ("scratch", "relative"),
                             ("executable", r"C:\Trusted;Other\python.exe"),
                             ("scratch", r"\\server\share"),
                             ("scratch", r"C:\a\..\b")):
            with self.subTest(field=field), self.assertRaises(OwnedProcessError):
                replace(base, **{field: value})
        for field, value in (("wall_seconds", 0), ("cpu_seconds", 11),
                             ("memory_bytes", 0), ("stdout_bytes", True),
                             ("stderr_bytes", 65537), ("total_pipe_bytes", 100)):
            with self.subTest(field=field), self.assertRaises((ValueError, OwnedProcessError)):
                replace(SyntheticLimits(), **{field: value})


@unittest.skipUnless(os.name == "nt", "Windows owned-child proof only")
class WindowsSyntheticSupervisorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.executable = Path(sys.executable).resolve()
        cls.executable_sha = hashlib.sha256(cls.executable.read_bytes()).hexdigest()
        # Normalize Git checkout line endings before writing the exact
        # reviewed synthetic fixture into a unique owned test directory.
        fixture = Path(__file__).with_name("precision_synthetic_worker_fixture.py")
        cls.script_bytes = fixture.read_text("utf8").encode("utf8")
        if hashlib.sha256(cls.script_bytes).hexdigest() != _SYNTHETIC_SCRIPT_SHA:
            raise RuntimeError("Synthetic worker fixture pin differs")

    def setUp(self):
        parent = Path(tempfile.gettempdir()).resolve()
        self.temporary = tempfile.TemporaryDirectory(prefix="precision-b2b-test-", dir=parent)
        self.base = Path(self.temporary.name).resolve()
        if self.base.parent != parent or not self.base.name.startswith("precision-b2b-test-"):
            raise RuntimeError("Unexpected test workspace")
        self.addCleanup(self.temporary.cleanup)
        code = self.base / "code"
        code.mkdir()
        self.script = code / "precision_synthetic_worker_fixture.py"
        self.script.write_bytes(self.script_bytes)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        self.policy = SyntheticPolicy(
            str(self.executable), self.executable_sha, str(self.script),
            str(self.scratch), os.environ["SystemRoot"])

    def run_worker(self, mode, limits=None, cancel=None):
        limits = limits or SyntheticLimits()
        result = run_synthetic_worker(self.policy, mode, limits, cancel)
        self.assertTrue(result.tree_empty)
        self.assertLessEqual(len(result.stdout), limits.stdout_bytes)
        self.assertLessEqual(len(result.stderr), limits.stderr_bytes)
        self.assertLessEqual(len(result.stdout) + len(result.stderr),
                             limits.total_pipe_bytes)
        self.assertEqual(list(self.scratch.iterdir()), [])
        return result

    def test_native_status_and_job_readback_fail_closed(self):
        api = _Win32.__new__(_Win32)
        with self.assertRaises(OwnedProcessError):
            api.check(0, "injected Win32 error")
        with ExitStack() as stack:
            with self.assertRaises(OwnedProcessError):
                _OwnedHandle(api, 0, stack)
        with patch("object_core.precision_owned_job_win32.os.name", "posix"):
            with self.assertRaises(OwnedProcessError):
                _Win32()

        actual_limits = _Win32.limits

        def wrong_limits(native, job):
            limits = actual_limits(native, job)
            limits.basic.active_process_limit = 2
            return limits

        with patch.object(_Win32, "limits", wrong_limits), \
                patch.object(_Win32, "start_suspended", side_effect=AssertionError("must not launch")):
            with self.assertRaisesRegex(OwnedProcessError, "round-trip"):
                self.run_worker("success")

    def test_native_membership_image_and_wait_faults(self):
        api = _Win32.__new__(_Win32)
        owned = SimpleNamespace(value=1)
        api.assign_job = lambda *args: 1
        api.in_job = lambda *args: 1  # returned membership flag stays false
        with self.assertRaisesRegex(OwnedProcessError, "not in owned job"):
            api.attach_before_resume(owned, owned, self.policy.executable)

        def member(process, job, flag):
            flag._obj.value = 1
            return 1

        def wrong_image(process, flag, image, length):
            image.value = "unexpected.exe"
            return 1

        api.in_job = member
        api.query_image = wrong_image
        with self.assertRaisesRegex(OwnedProcessError, "image path differs"):
            api.attach_before_resume(owned, owned, self.policy.executable)
        api.resume = lambda value: 0
        with self.assertRaises(OwnedProcessError):
            api.resume_owned(owned)
        api.wait = lambda *args: 0xFFFFFFFF
        with self.assertRaises(OwnedProcessError):
            api.is_exited(owned)
        api.wait = lambda *args: 258
        with self.assertRaises(OwnedProcessError):
            api.wait_exited(owned, 1)

    def test_native_pipe_failure_statuses(self):
        api = _Win32.__new__(_Win32)
        owned = SimpleNamespace(value=1)

        def denied(*args):
            ctypes.set_last_error(5)
            return 0

        api.peek = denied
        with self.assertRaisesRegex(OwnedProcessError, "peek failed"):
            api.pipe_chunk(owned)

        def available(handle, buffer, size, read, count, left):
            count._obj.value = 5
            return 1

        def broken(*args):
            ctypes.set_last_error(109)
            return 0

        api.peek = available
        api.read = broken
        self.assertEqual(api.pipe_chunk(owned), (b"", True))
        api.read = denied
        with self.assertRaisesRegex(OwnedProcessError, "read failed"):
            api.pipe_chunk(owned)
        api.read = lambda *args: 1
        with self.assertRaisesRegex(OwnedProcessError, "read length"):
            api.pipe_chunk(owned)

    def test_success_exact_streams_and_no_ambient_environment(self):
        with patch.dict(os.environ, {"PRECISION_PARENT_SECRET": "SECRET",
                                    "PYTHONPATH": "UNTRUSTED"}):
            result = self.run_worker("success")
        self.assertTrue(result.success)
        self.assertEqual(result.stdout, b"ok\n")
        self.assertEqual(result.stderr, b"note\n")
        self.assertFalse(result.cpu_over_budget)
        self.assertLessEqual(result.peak_job_memory_bytes, SyntheticLimits().memory_bytes)

    def test_invalid_runtime_code_mode_and_scratch_before_spawn(self):
        with patch.object(_Win32, "start_suspended", side_effect=AssertionError("must not start")):
            with self.assertRaisesRegex(OwnedProcessError, "current test interpreter"):
                run_synthetic_worker(replace(self.policy, executable=r"C:\Other\python.exe"),
                                     "success", SyntheticLimits())
            with self.assertRaisesRegex(OwnedProcessError, "system root"):
                run_synthetic_worker(replace(self.policy, system_root=r"C:\OtherSystem"),
                                     "success", SyntheticLimits())
            with self.assertRaises(OwnedProcessError):
                run_synthetic_worker(replace(self.policy, executable_sha256="0" * 64),
                                     "success", SyntheticLimits())
            with self.assertRaises(OwnedProcessError):
                run_synthetic_worker(self.policy, "--python-expr", SyntheticLimits())
            self.script.write_bytes(b"invalid candidate code")
            with self.assertRaises(OwnedProcessError):
                run_synthetic_worker(self.policy, "success", SyntheticLimits())
            self.script.write_bytes(self.script_bytes)
            unrelated = self.scratch / "unrelated.bin"
            unrelated.write_bytes(b"preserve")
            with self.assertRaises(OwnedProcessError):
                run_synthetic_worker(self.policy, "success", SyntheticLimits())
            self.assertEqual(unrelated.read_bytes(), b"preserve")

    def test_nonzero_exit_not_success(self):
        result = self.run_worker("nonzero")
        self.assertEqual(result.exit_code, 7)
        self.assertEqual(result.reason, "exit-failure")
        self.assertFalse(result.success)

    def test_timeout_and_cancel_do_not_kill_unrelated_process(self):
        # Separate owned sentinel (never attached to the tested job), using
        # the same independently pinned test interpreter and fixed script.
        sentinel = subprocess.Popen(
            [str(self.executable), "-I", "-S", "-B", str(self.script), "sleep"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

        def cleanup_sentinel():
            if sentinel.poll() is None:
                sentinel.terminate()
                sentinel.wait(timeout=3)

        self.addCleanup(cleanup_sentinel)
        result = self.run_worker("sleep", SyntheticLimits(wall_seconds=1))
        self.assertEqual(result.reason, "timeout")
        self.assertFalse(result.success)
        self.assertIsNone(sentinel.poll())
        cancelled = threading.Event()
        original_resume = _Win32.resume_owned

        def resume_then_cancel(api, thread):
            original_resume(api, thread)
            cancelled.set()

        with patch.object(_Win32, "resume_owned", resume_then_cancel):
            result = self.run_worker("sleep", cancel=cancelled)
        self.assertEqual(result.reason, "cancelled")
        self.assertFalse(result.success)
        self.assertIsNone(sentinel.poll())

    def test_prelaunch_and_preresume_cancellation(self):
        cancelled = threading.Event()
        cancelled.set()
        with patch.object(_Win32, "start_suspended", side_effect=AssertionError("must not start")):
            with self.assertRaisesRegex(OwnedProcessError, "cancelled before launch"):
                self.run_worker("success", cancel=cancelled)
        cancelled.clear()
        attach = _Win32.attach_before_resume
        original_stop = _Win32.stop_job
        stopped = []

        def attach_then_cancel(api, job, process, executable):
            attach(api, job, process, executable)
            cancelled.set()

        def stop(api, job):
            original_stop(api, job)
            stopped.append(True)

        with patch.object(_Win32, "attach_before_resume", attach_then_cancel), \
                patch.object(_Win32, "resume_owned", side_effect=AssertionError("must not resume")), \
                patch.object(_Win32, "stop_job", stop):
            with self.assertRaisesRegex(OwnedProcessError, "cancelled before resume"):
                self.run_worker("success", cancel=cancelled)
        self.assertEqual(stopped, [True])

    def test_limits_output_streams_and_aggregate(self):
        limits = SyntheticLimits(stdout_bytes=128, stderr_bytes=128, total_pipe_bytes=150)
        for mode, out, err in (
            ("stdout-overflow", 128, 0),
            ("stderr-overflow", 0, 128),
            ("aggregate-overflow", 100, 50),
        ):
            with self.subTest(mode=mode):
                result = self.run_worker(mode, limits)
                self.assertEqual(result.reason, "output-limit")
                self.assertTrue(result.output_overflow)
                self.assertFalse(result.success)
                self.assertEqual((len(result.stdout), len(result.stderr)), (out, err))

    def test_child_spawn_and_breakaway_denied(self):
        for mode in ("child", "breakaway"):
            with self.subTest(mode=mode):
                result = self.run_worker(mode)
                self.assertTrue(result.success)
                self.assertEqual(result.stdout, b"child-denied\n")
                self.assertNotIn(b"child-ran", result.stdout)

    def test_cpu_and_memory_limits(self):
        result = self.run_worker("cpu", SyntheticLimits(wall_seconds=5, cpu_seconds=1))
        self.assertEqual(result.reason, "cpu-limit")
        self.assertFalse(result.success)
        self.assertGreaterEqual(result.user_cpu_seconds + result.kernel_cpu_seconds, 1)
        # Polling/OS scheduling bounds are not an exact hard CPU promise.
        result = self.run_worker("memory", SyntheticLimits(memory_bytes=64 * 1024 * 1024))
        self.assertEqual(result.reason, "exit-failure")
        self.assertFalse(result.success)
        self.assertEqual(result.stdout, b"memory-denied\n")
        self.assertLessEqual(result.peak_job_memory_bytes, 64 * 1024 * 1024)

    def test_final_accounting_overrun_rejects_even_zero_exit(self):
        wait_empty = _Win32.wait_empty

        def observed_overrun(api, job):
            value = wait_empty(api, job)
            value.total_user_time = 50_000_000  # synthetic observation over3s budget
            return value

        with patch.object(_Win32, "wait_empty", observed_overrun):
            result = self.run_worker("success")
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.reason, "cpu-limit")
        self.assertTrue(result.cpu_over_budget)
        self.assertFalse(result.success)

    def test_assignment_failure_terminates_only_owned_suspended_root(self):
        stopped = []
        original = _Win32.stop_suspended

        def stop(api, process):
            original(api, process)
            self.assertTrue(api.is_exited(process))
            self.assertNotEqual(api.code(process), 0)
            stopped.append(True)

        with patch.object(_Win32, "attach_before_resume",
                          side_effect=OwnedProcessError("injected nested job refusal")), \
                patch.object(_Win32, "resume_owned", side_effect=AssertionError("must not resume")), \
                patch.object(_Win32, "stop_suspended", stop):
            with self.assertRaisesRegex(OwnedProcessError, "nested job refusal"):
                self.run_worker("success")
        self.assertEqual(stopped, [True])

    def test_capture_fault_terminates_owned_job(self):
        actual_stop = _Win32.stop_job
        wait_empty = _Win32.wait_empty
        stopped = []
        emptied = []

        def stop(api, job):
            actual_stop(api, job)
            stopped.append(True)

        def empty(api, job):
            result = wait_empty(api, job)
            self.assertEqual(result.active_processes, 0)
            emptied.append(True)
            return result

        with patch.object(_Win32, "pipe_chunk", side_effect=OwnedProcessError("injected pipe fault")), \
                patch.object(_Win32, "stop_job", stop), \
                patch.object(_Win32, "wait_empty", empty):
            with self.assertRaisesRegex(OwnedProcessError, "pipe fault"):
                self.run_worker("sleep")
        self.assertEqual(stopped, [True])
        self.assertEqual(emptied, [True])

    def test_unlisted_inheritable_handle_is_not_inherited(self):
        # Actual inheritable exclusive handle, separate from the three listed
        # standard handles. Without the explicit list the sleeping child would
        # retain the file handle and deletion after parent close would fail.
        path = self.base / "handle-sentinel.bin"
        api = _Win32()
        security = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), None, True)
        handle = api.create_file(str(path), 0x80000000 | 0x40000000,
                                 0, ctypes.byref(security), 1, 0x80, None)
        if handle in (None, 0, ctypes.c_void_p(-1).value):
            self.fail("Could not create owned synthetic handle sentinel")
        closed = False

        def cleanup():
            nonlocal closed
            if not closed:
                api.check(api.close_handle(handle), "Close synthetic sentinel handle")
                closed = True

        self.addCleanup(cleanup)
        with self.assertRaises(OSError):
            path.unlink()
        original = _Win32.resume_owned

        def resume_and_close(api, thread):
            original(api, thread)
            cleanup()
            path.unlink()  # must succeed while worker remains alive

        with patch.object(_Win32, "resume_owned", resume_and_close):
            result = self.run_worker("sleep", SyntheticLimits(wall_seconds=1))
        self.assertEqual(result.reason, "timeout")
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()

