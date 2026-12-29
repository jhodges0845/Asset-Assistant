# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual NTFS read-lock transitions and a synthetic owned reader only."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path, PureWindowsPath
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from object_core.precision_owned_scratch import open_owned_scratch
from object_core.precision_package_io import verify_installed_resources
from object_core.precision_win32_io import (
    FileSafetyError, _Api, _READ, _DELETE, _OPEN_EXISTING, _OPEN_REPARSE,
)
from object_core.precision_owned_job_win32 import _Win32
from object_core.precision_synthetic_supervisor import _verify_pin
from test_precision_owned_scratch import synthetic_policy


@unittest.skipUnless(os.name == "nt", "Windows local NTFS read handoff only")
class ScratchReadHandoffTests(unittest.TestCase):
    def setUp(self):
        parent = Path(tempfile.gettempdir()).resolve()
        temporary = tempfile.TemporaryDirectory(prefix="precision-read-test-", dir=parent)
        self.base = Path(temporary.name).resolve()
        if self.base.parent != parent or not self.base.name.startswith("precision-read-test-"):
            raise RuntimeError("Unexpected test workspace")
        self.addCleanup(temporary.cleanup)
        self.scratch_parent = self.base / "scratch"
        self.scratch_parent.mkdir()
        installed = self.base / "installed"
        installed.mkdir()
        (installed / "runtime").mkdir()
        (installed / "runtime" / "input.bin").write_bytes(b"input")
        (installed / "meta.json").write_bytes(b"{}")
        self.policy, self.observed = synthetic_policy()
        self.inputs = verify_installed_resources(installed, self.policy.fixture)

    def bind(self, lease):
        return lease.bind(self.policy, self.policy.fixture, self.observed, self.inputs)

    def test_normal_read_after_seal_write_delete_denied_and_cleanup(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            target = root / "inputs" / "runtime" / "input.bin"
            with self.assertRaises(FileSafetyError):
                lease.seal_read_inputs()
            plan = self.bind(lease)
            with self.assertRaises(FileSafetyError):
                lease.verify_read_locked()
            with self.assertRaises(OSError):
                target.read_bytes()
            self.assertEqual(lease.seal_read_inputs(), plan)
            self.assertEqual(target.read_bytes(), b"input")
            self.assertEqual((root / "request.json").read_bytes(), plan.request_bytes)
            with self.assertRaises(OSError):
                target.write_bytes(b"evil!")
            # Actual new DELETE open denied, not merely a full-path rename
            # blocked by the held directory ancestry.
            with self.assertRaises(FileSafetyError):
                lease._api.open(target, _READ | _DELETE, 7, _OPEN_EXISTING, _OPEN_REPARSE)
            with self.assertRaises(OSError):
                os.rename(target, target.with_name("raced.bin"))
            self.assertEqual(lease.verify_read_locked(), plan)
            with self.assertRaises(FileSafetyError):
                lease.seal_read_inputs()
        self.assertFalse(root.exists())
        with self.assertRaises(FileSafetyError):
            lease.verify_read_locked()

    def _replace_same_name(self, api, path, original_open, moved):
        # Only our synthetic file in the owned test tree. A bridge allows
        # DELETE opens in the handoff gap; native same-directory rename makes
        # the race real despite locked parent directory paths.
        actor = original_open(api, path, _READ | _DELETE, 1, _OPEN_EXISTING, _OPEN_REPARSE)
        try:
            api.rename_no_replace(actor, moved)
        finally:
            api.close_handle(actor)
        path.write_bytes(b"input")  # same bytes, different physical identity

    def test_forward_same_name_equal_bytes_replacement_refused_and_preserved(self):
        actual_open = _Api.open
        attacked = []
        with self.assertRaisesRegex(FileSafetyError, "cleanup incomplete"):
            with open_owned_scratch(self.scratch_parent) as lease:
                root = lease.root
                self.bind(lease)
                target = root / "inputs/runtime/input.bin"
                moved = target.with_name("moved-original.bin")

                def open_with_race(api, path, access, share, disposition, flags):
                    if path == target and access == _READ and share == 1 and not attacked:
                        self._replace_same_name(api, path, actual_open, moved)
                        attacked.append(True)
                    return actual_open(api, path, access, share, disposition, flags)

                with patch.object(_Api, "open", open_with_race):
                    with self.assertRaisesRegex(FileSafetyError, "identity changed"):
                        lease.seal_read_inputs()
                with self.assertRaises(FileSafetyError):
                    lease.verify_read_locked()
        self.assertEqual(attacked, [True])
        self.assertEqual(target.read_bytes(), b"input")
        self.assertEqual(moved.read_bytes(), b"input")

    def test_forward_same_identity_changed_bytes_refused_and_preserved(self):
        actual_open = _Api.open
        attacked = []
        with self.assertRaisesRegex(FileSafetyError, "cleanup incomplete"):
            with open_owned_scratch(self.scratch_parent) as lease:
                root = lease.root
                self.bind(lease)
                target = root / "inputs/runtime/input.bin"

                def open_with_race(api, path, access, share, disposition, flags):
                    if path == target and access == _READ and share == 1 and not attacked:
                        path.write_bytes(b"wrong")
                        attacked.append(True)
                    return actual_open(api, path, access, share, disposition, flags)

                with patch.object(_Api, "open", open_with_race):
                    with self.assertRaisesRegex(FileSafetyError, "digest changed"):
                        lease.seal_read_inputs()
        self.assertEqual(attacked, [True])
        self.assertEqual(target.read_bytes(), b"wrong")

    def test_strict_open_fault_keeps_original_bridge_for_cleanup(self):
        actual_open = _Api.open
        attacked = []
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            target = root / "inputs/runtime/input.bin"

            def open_with_fault(api, path, access, share, disposition, flags):
                if path == target and access == _READ and share == 1 and not attacked:
                    attacked.append(True)
                    raise FileSafetyError("Injected strict open failure")
                return actual_open(api, path, access, share, disposition, flags)

            with patch.object(_Api, "open", open_with_fault):
                with self.assertRaisesRegex(FileSafetyError, "Injected"):
                    lease.seal_read_inputs()
            with self.assertRaises(FileSafetyError):
                lease.verify_read_locked()
        self.assertEqual(attacked, [True])
        self.assertFalse(root.exists())

    def test_reverse_same_name_equal_bytes_replacement_not_deleted(self):
        actual_open = _Api.open
        attacked = []
        target = None
        moved = None

        def open_with_race(api, path, access, share, disposition, flags):
            if target is not None and path == target and access == (_READ | _DELETE) and share == 1 and not attacked:
                self._replace_same_name(api, path, actual_open, moved)
                attacked.append(True)
            return actual_open(api, path, access, share, disposition, flags)

        with self.assertRaisesRegex(FileSafetyError, "cleanup incomplete"):
            with patch.object(_Api, "open", open_with_race):
                with open_owned_scratch(self.scratch_parent) as lease:
                    root = lease.root
                    self.bind(lease)
                    target = root / "inputs/runtime/input.bin"
                    moved = target.with_name("moved-original.bin")
                    lease.seal_read_inputs()
                    self.assertEqual(target.read_bytes(), b"input")
        self.assertEqual(attacked, [True])
        self.assertEqual(target.read_bytes(), b"input")
        self.assertEqual(moved.read_bytes(), b"input")

    def test_open_reader_at_cleanup_refuses_instead_of_path_delete(self):
        reader = None
        try:
            with self.assertRaisesRegex(FileSafetyError, "cleanup incomplete"):
                with open_owned_scratch(self.scratch_parent) as lease:
                    root = lease.root
                    self.bind(lease)
                    lease.seal_read_inputs()
                    target = root / "inputs/runtime/input.bin"
                    # Conventional reader does not share DELETE. A forgotten
                    # reader must not be overridden by a path deletion.
                    reader = target.open("rb")
                    self.assertEqual(reader.read(), b"input")
            self.assertIsNotNone(reader)
            reader.seek(0)
            self.assertEqual(reader.read(), b"input")
        finally:
            if reader is not None:
                reader.close()
        self.assertEqual(target.read_bytes(), b"input")

    def test_synthetic_owned_job_reads_normally_then_empty_before_release(self):
        # Trusted, static test-only script. No arbitrary candidate code/argv,
        # no Blender, no worker integration. Its exact bytes and the current
        # installed test interpreter are pinned under held handles before
        # CreateProcessW. The reviewed Win32 owned-job helper is reused.
        reader = self.base / "reader.py"
        data = (b"import sys,time\n"
                b"with open(sys.argv[1], 'rb') as source:\n"
                b"    sys.stdout.buffer.write(source.read())\n"
                b"    sys.stdout.buffer.flush()\n"
                b"    time.sleep(1)\n")
        reader.write_bytes(data)
        executable = Path(sys.executable).resolve()
        interpreter_sha = hashlib.sha256(executable.read_bytes()).hexdigest()
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            plan = self.bind(lease)
            lease.seal_read_inputs()
            target = root / "inputs/runtime/input.bin"
            with ExitStack() as stack:
                _verify_pin(PureWindowsPath(str(executable)), interpreter_sha,
                            64 * 1024 * 1024, stack)
                _verify_pin(PureWindowsPath(str(reader)), hashlib.sha256(data).hexdigest(),
                            64 * 1024, stack)
                api = _Win32()
                system = api.system_root()
                job = api.job(2, 128 * 1024 * 1024, stack)
                out_read, out_write = api.pipe(stack)
                err_read, err_write = api.pipe(stack)
                stdin = api.stdin_null(stack)
                environment = tuple(sorted((
                    ("SystemRoot", system), ("WINDIR", system),
                    ("PATH", str(executable.parent) + ";" + str(Path(system) / "System32")),
                    ("TEMP", str(root / "temp")), ("TMP", str(root / "temp")),
                ), key=lambda item: item[0].casefold()))
                process = None
                attached = False
                ended = False
                buffers = [bytearray(), bytearray()]
                eof = [False, False]
                saw_live_reader = False
                try:
                    process, thread = api.start_suspended(
                        str(executable),
                        (str(executable), "-I", "-S", "-B", str(reader), str(target)),
                        environment, str(root), stdin, out_write, err_write, stack)
                    stdin.close()
                    out_write.close()
                    err_write.close()
                    api.attach_before_resume(job, process, str(executable))
                    attached = True
                    api.resume_owned(thread)
                    thread.close()
                    deadline = time.monotonic() + 5
                    while True:
                        for i, handle in enumerate((out_read, err_read)):
                            if not eof[i]:
                                chunk, eof[i] = api.pipe_chunk(handle)
                                buffers[i].extend(chunk)
                        self.assertLessEqual(sum(map(len, buffers)), 128)
                        if buffers[0] and not saw_live_reader and not api.is_exited(process):
                            saw_live_reader = True
                            self.assertEqual(lease.verify_read_locked(), plan)
                            with self.assertRaises(OSError):
                                target.write_bytes(b"wrong")
                        if api.is_exited(process) and all(eof):
                            break
                        if time.monotonic() >= deadline:
                            raise RuntimeError("Synthetic normal-reader deadline")
                        time.sleep(.005)
                    api.wait_exited(process, 3000)
                    self.assertEqual(api.code(process), 0)
                    process.close()
                    self.assertEqual(api.wait_empty(job).active_processes, 0)
                    ended = True
                finally:
                    if attached and not ended:
                        api.stop_job(job)
                        if process is not None and process.value is not None:
                            api.wait_exited(process, 3000)
                            process.close()
                        api.wait_empty(job)
                    elif not attached and process is not None and process.value is not None:
                        api.stop_suspended(process)
                        process.close()
                self.assertEqual(bytes(buffers[0]), b"input")
                self.assertEqual(bytes(buffers[1]), b"")
                self.assertTrue(saw_live_reader)
            # Job was verified empty with lease/bridge/strict locks held.
            self.assertEqual(lease.verify_read_locked(), plan)
            self.assertEqual(target.read_bytes(), b"input")
        self.assertFalse(root.exists())


if __name__ == "__main__":
    unittest.main()
