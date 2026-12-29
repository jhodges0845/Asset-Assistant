# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual synthetic scalar v2 static+snapshot to owned result; no Blender."""
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from object_core.precision_owned_job_win32 import _Win32, OwnedProcessError
from object_core.precision_owned_scratch import OwnedScratch, open_owned_scratch
from object_core.precision_package_io import verify_installed_resources
from object_core.precision_scalar_synthetic_supervisor import (
    ScalarSyntheticPolicy, run_synthetic_scalar_worker,
)
from object_core.precision_worker_contract import (
    ObservedLiveSnapshot, ObservedRuntime, RuntimePin, WorkerLimits, WorkerContractError,
)
from object_core.precision_win32_io import FileSafetyError
from test_precision_scalar_worker_contract import fixture_policy


@unittest.skipUnless(os.name == "nt", "Actual Windows owned scalar fixture")
class ScalarOwnedIntegrationTests(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.gettempdir()).resolve()
        folder = tempfile.TemporaryDirectory(prefix="scalar-owned-", dir=root)
        self.base = Path(folder.name).resolve()
        if self.base.parent != root or not self.base.name.startswith("scalar-owned-"):
            raise RuntimeError("Unexpected test scratch")
        self.addCleanup(folder.cleanup)
        self.scratch = self.base / "scratch"
        self.scratch.mkdir()
        installed = self.base / "static"
        installed.mkdir()
        (installed / "curves.npz").write_bytes(b"curve")
        interpreter = Path(sys.executable).resolve()
        self.script = Path(__file__).resolve().with_name("precision_scalar_synthetic_fixture.py")
        exe_sha = hashlib.sha256(interpreter.read_bytes()).hexdigest()
        script_sha = hashlib.sha256(self.script.read_bytes()).hexdigest()
        self.harness = ScalarSyntheticPolicy(exe_sha, str(self.script))
        original, _ = fixture_policy()
        pin = RuntimePin("synthetic-scalar-owned", exe_sha, "2" * 64, script_sha)
        self.policy = replace(original, runtime_root=str(interpreter.parent),
                              worker_root=str(self.script.parent),
                              system_root=_Win32().system_root(), runtime=pin,
                              limits=WorkerLimits(3, 3, 128 * 1024 * 1024,
                                                  100, 100, 150, 100))
        self.observed = ObservedRuntime(
            str(interpreter.parent / "blender.exe"),
            str(self.script.parent / "precision_worker_bootstrap.py"), pin)
        self.inputs = verify_installed_resources(installed, self.policy.fixture)
        self.snapshot = ObservedLiveSnapshot(b"synthetic independent snapshot")

    def bind(self, lease, snapshot=None):
        return lease.bind_scalar(self.policy, self.policy.fixture, self.observed,
                                 self.inputs, self.snapshot if snapshot is None else snapshot)

    def test_scalar_success_exact_snapshot_and_result(self):
        with open_owned_scratch(self.scratch) as lease:
            root = lease.root
            plan = self.bind(lease)
            self.assertEqual(lease.seal_read_inputs(), plan)
            self.assertEqual((root / "inputs/snapshot.blend").read_bytes(), self.snapshot.data)
            self.assertTrue((root / "extensions").is_dir())
            self.assertTrue((root / "profile/local").is_dir())
            with self.assertRaises(OSError):
                (root / "inputs/snapshot.blend").write_bytes(b"changed")
            result = run_synthetic_scalar_worker(lease, self.harness, "success")
            self.assertEqual([(x.name,x.data) for x in result], [("raw.glb",b"exact-raw")])
        self.assertFalse(root.exists())

    def test_v1_and_bad_harness_refused_before_spawn(self):
        with open_owned_scratch(self.scratch) as lease:
            lease.bind(self.policy,self.policy.fixture,self.observed,self.inputs)
            lease.seal_read_inputs()
            with self.assertRaises(OwnedProcessError):
                run_synthetic_scalar_worker(lease,self.harness,"success")
        with open_owned_scratch(self.scratch) as lease:
            self.bind(lease)
            lease.seal_read_inputs()
            bad=replace(self.harness,interpreter_sha256="0"*64)
            with self.assertRaises(OwnedProcessError):
                run_synthetic_scalar_worker(lease,bad,"success")
            event=threading.Event()
            event.set()
            with self.assertRaises(OwnedProcessError):
                run_synthetic_scalar_worker(lease,self.harness,"success",event)

    def test_attached_cancellation_stops_suspended_owned_root(self):
        event = threading.Event()
        original = OwnedScratch.bind_output_process

        def bind_and_cancel(lease, process):
            original(lease, process)
            event.set()

        with open_owned_scratch(self.scratch) as lease:
            root = lease.root
            self.bind(lease)
            lease.seal_read_inputs()
            with patch.object(OwnedScratch, "bind_output_process", bind_and_cancel):
                with self.assertRaisesRegex(OwnedProcessError, "cancelled before resume"):
                    run_synthetic_scalar_worker(lease, self.harness, "success", event)
        self.assertTrue(event.is_set())
        self.assertFalse(root.exists())

    def test_bad_snapshot_rejected(self):
        with open_owned_scratch(self.scratch) as lease:
            with self.assertRaises(FileSafetyError):
                self.bind(lease,b"not-observed")
            changed=ObservedLiveSnapshot(b"changed")
            object.__setattr__(changed,"resource",self.snapshot.resource)
            with self.assertRaises(WorkerContractError):
                self.bind(lease,changed)

    def exercise_failure(self,mode):
        with self.assertRaises((OwnedProcessError, FileSafetyError)) as caught:
            with open_owned_scratch(self.scratch) as lease:
                root = lease.root
                self.bind(lease)
                lease.seal_read_inputs()
                run_synthetic_scalar_worker(lease, self.harness, mode)
        # Require the actual worker to have written the fixed file before the
        # specific failure; an early unrelated rejection cannot pass this.
        self.assertTrue(root.exists())
        expected = b"wrong-raw" if mode == "wrong" else b"exact-raw"
        self.assertEqual((root / "outputs/raw.glb").read_bytes(), expected)
        diagnostic = caught.exception
        messages = []
        while diagnostic is not None:
            messages.append(str(diagnostic))
            diagnostic = diagnostic.__context__
        required = {"wrong": "digest does not match", "overflow": "output-limit",
                    "sleep": "timeout", "nonzero": "exit-failure"}[mode]
        self.assertTrue(any(required in message for message in messages), messages)

    def test_wrong_raw_refused(self): self.exercise_failure("wrong")
    def test_pipe_overflow_refused(self): self.exercise_failure("overflow")
    def test_timeout_refused(self): self.exercise_failure("sleep")
    def test_nonzero_refused(self): self.exercise_failure("nonzero")


if __name__ == "__main__":
    unittest.main()
