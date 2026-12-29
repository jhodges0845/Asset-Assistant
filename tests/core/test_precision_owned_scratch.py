# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic owned NTFS scratch tests: no worker/executable is launched."""
from contextlib import ExitStack
from dataclasses import replace
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from object_core.precision_fixture_registry import (
    SCHEMA, Resource, TrustAnchor, load_registry,
)
from object_core.precision_package_io import VerifiedResource, verify_installed_resources
from object_core.precision_worker_contract import (
    RuntimePin, WorkerLimits, TrustedWorkerPolicy, ObservedRuntime,
)
from object_core.precision_owned_scratch import _input_bytes, open_owned_scratch
from object_core.precision_win32_io import FileSafetyError, _Api, locked_directory
from object_core.precision_owned_scratch_win32 import _PrivateAcl


def digest(data):
    return hashlib.sha256(data).hexdigest()


def synthetic_policy():
    identity = {
        "provider": "synthetic", "recipe_sha256": "a" * 64,
        "content_sha256": "b" * 64, "ownership_sha256": "c" * 64,
        "source_sha256": "d" * 64, "engine_build": "synthetic-target",
    }
    document = {"schema": SCHEMA, "profiles": {"synthetic": {
        "backend": "direct_native_skin", "identity": identity,
        "proof_sha256": "e" * 64, "manifest_sha256": "f" * 64,
        "resources": {
            "runtime/input.bin": {"sha256": digest(b"input"), "size_bytes": 5},
            "meta.json": {"sha256": digest(b"{}"), "size_bytes": 2},
        },
    }}}
    data = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii")
    anchor = TrustAnchor(digest(data))
    registry = load_registry(data, anchor)
    fixture = registry.select("synthetic", registry.fixtures[0].identity)
    pin = RuntimePin("synthetic-build", "1" * 64, "2" * 64, "3" * 64)
    policy = TrustedWorkerPolicy(
        "synthetic-worker", r"C:\Trusted Apps\Runtime", r"C:\Trusted Code\Worker",
        r"C:\SyntheticSystem", pin, anchor.registry_sha256, fixture,
        (Resource("asset.bin", digest(b"asset"), 5),),
        WorkerLimits(10, 10, 1024 * 1024, 100, 100, 150, 100),
    )
    observed = ObservedRuntime(
        r"C:\Trusted Apps\Runtime\blender.exe",
        r"C:\Trusted Code\Worker\precision_worker_bootstrap.py", pin)
    return policy, observed


class ScratchBindingPolicyTests(unittest.TestCase):
    def test_verified_bytes_rehashed(self):
        policy, _ = synthetic_policy()
        first = VerifiedResource("runtime/input.bin", digest(b"input"), b"input")
        second = VerifiedResource("meta.json", digest(b"{}"), b"{}")
        self.assertEqual(_input_bytes(policy.fixture, (first, second)),
                         {"runtime/input.bin": b"input", "meta.json": b"{}"})
        for value in (
            (), (first,), [first, second], (first, first), (None, second),
            (replace(first, name="../escape"), second),
            (replace(first, name=[]), second),
            (replace(first, data=b"wrong"), second),
            (replace(first, data=b"longer"), second),
            (replace(first, data=bytearray(b"input")), second),
            (replace(first, sha256="0" * 64), second),
        ):
            with self.subTest(value=value), self.assertRaises(FileSafetyError):
                _input_bytes(policy.fixture, value)

    def test_non_windows_refuses_without_creation(self):
        with patch("object_core.precision_win32_io.os.name", "posix"):
            with self.assertRaises(FileSafetyError):
                with open_owned_scratch("unused"):
                    self.fail("Unsupported OS accepted")
            with ExitStack() as stack, self.assertRaises(FileSafetyError):
                _PrivateAcl(stack)


@unittest.skipUnless(os.name == "nt", "Windows local NTFS scratch only")
class WindowsScratchTests(unittest.TestCase):
    def setUp(self):
        parent = Path(tempfile.gettempdir()).resolve()
        temporary = tempfile.TemporaryDirectory(prefix="precision-scratch-test-", dir=parent)
        self.base = Path(temporary.name).resolve()
        if self.base.parent != parent or not self.base.name.startswith("precision-scratch-test-"):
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

    def test_exact_binding_layout_live_handles_and_cleanup(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            plan = self.bind(lease)
            self.assertEqual(plan.cwd, str(root))
            self.assertEqual(plan.input_directory, str(root / "inputs"))
            self.assertEqual(plan.output_directory, str(root / "outputs"))
            self.assertEqual(lease.verify_bound(), plan)
            self.assertEqual({p.name for p in root.iterdir()},
                             {"inputs", "outputs", "temp", "profile", "config",
                              "scripts", "datafiles", "request.json"})
            self.assertEqual(list((root / "outputs").iterdir()), [])
            self.assertFalse((root / "result.json").exists())
            with self.assertRaises(OSError):
                os.rename(root, self.scratch_parent / "swap-root")
            with self.assertRaises(OSError):
                os.rename(root / "inputs" / "runtime", root / "inputs" / "swapped")
            with self.assertRaises(OSError):
                (root / "inputs" / "runtime" / "input.bin").write_bytes(b"evil!")
            self.assertEqual(lease.verify_bound(), plan)
            with self.assertRaises(FileSafetyError):
                self.bind(lease)
        self.assertFalse(root.exists())
        with self.assertRaises(FileSafetyError):
            lease.verify_bound()
        with self.assertRaises(FileSafetyError):
            _ = lease.root

    def test_exclusive_create_collision_preserves_existing(self):
        fixed = "1" * 32
        collision = self.scratch_parent / ("precision-scratch-" + fixed)
        collision.mkdir()
        sentinel = collision / "keep.txt"
        sentinel.write_bytes(b"leave unchanged")
        with patch("object_core.precision_owned_scratch.uuid4",
                   return_value=SimpleNamespace(hex=fixed)):
            with self.assertRaises(FileSafetyError):
                with open_owned_scratch(self.scratch_parent):
                    self.fail("Existing directory accepted")
        self.assertEqual(sentinel.read_bytes(), b"leave unchanged")
        sentinel.unlink()
        collision.rmdir()
        collision.write_bytes(b"existing regular file")
        with patch("object_core.precision_owned_scratch.uuid4",
                   return_value=SimpleNamespace(hex=fixed)):
            with self.assertRaises(FileSafetyError):
                with open_owned_scratch(self.scratch_parent):
                    self.fail("Existing file accepted")
        self.assertEqual(collision.read_bytes(), b"existing regular file")

    def test_invalid_binding_fails_before_staging_and_is_one_shot(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            forged = (replace(self.inputs[0], data=b"bad"), self.inputs[1])
            with self.assertRaises(FileSafetyError):
                lease.bind(self.policy, self.policy.fixture, self.observed, forged)
            self.assertEqual(list(root.iterdir()), [])
            with self.assertRaises(FileSafetyError):
                self.bind(lease)
        self.assertFalse(root.exists())

    def test_unbound_lease_and_failed_write_cleanup(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            with self.assertRaises(FileSafetyError):
                lease.verify_bound()
        self.assertFalse(root.exists())
        original = _Api.write_exact

        def broken(api, handle, data):
            original(api, handle, data[:1])
            raise FileSafetyError("Injected partial scratch write")

        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            with patch.object(_Api, "write_exact", broken):
                with self.assertRaisesRegex(FileSafetyError, "Injected"):
                    self.bind(lease)
        self.assertFalse(root.exists())

    def test_unknown_insert_preserved_and_lease_poisoned(self):
        with self.assertRaisesRegex(FileSafetyError, "cleanup incomplete"):
            with open_owned_scratch(self.scratch_parent) as lease:
                root = lease.root
                self.bind(lease)
                unknown = root / "outputs" / "unexpected.bin"
                # Same-SID code can insert entries under an owned directory.
                # Verify must refuse, not claim an immutable namespace.
                unknown.write_bytes(b"unlisted test content")
                with self.assertRaises(FileSafetyError):
                    lease.verify_bound()
                with self.assertRaises(FileSafetyError):
                    lease.verify_bound()
        self.assertEqual(unknown.read_bytes(), b"unlisted test content")
        self.assertEqual({entry.name for entry in root.iterdir()}, {"outputs"})
        # Explicit cleanup of the test-created synthetic unknown, not product
        # cleanup; no recursive traversal or deletion.
        unknown.unlink()
        unknown.parent.rmdir()
        root.rmdir()

    def test_atomic_created_object_verification_failure_cleans_owned(self):
        # Actual new relative object, deliberately wrong expected volume.
        # The native helper must delete only its new handle after refusal.
        with ExitStack() as stack:
            api, parent = locked_directory(self.scratch_parent, stack)
            handle = api.lock_existing(parent, True, stack)
            acl = _PrivateAcl(stack)
            volume = api.inspect(handle, True).volume
            with self.assertRaisesRegex(FileSafetyError, "crosses volume"):
                acl.create_relative(api, handle, parent / "wrong-volume",
                                    True, volume + 1)
            self.assertEqual(list(parent.iterdir()), [])
        # A second failure after native verification, before lease registration,
        # must also clean the just-created object.
        original = _PrivateAcl.create_relative

        def fail_after_create(acl, api, *args):
            handle = original(acl, api, *args)
            inspect = api.inspect

            def fail_once(*args):
                api.inspect = inspect
                raise FileSafetyError("Injected registration observation failure")

            api.inspect = fail_once
            return handle

        with patch.object(_PrivateAcl, "create_relative", fail_after_create):
            with self.assertRaisesRegex(FileSafetyError, "registration observation"):
                with open_owned_scratch(self.scratch_parent):
                    self.fail("Unexpected lease")
        self.assertEqual(list(self.scratch_parent.iterdir()), [])

    def test_staged_readback_and_live_digest_fault(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            with patch.object(lease._api, "read_exact", return_value=b"wrong"):
                with self.assertRaisesRegex(FileSafetyError, "staged bytes"):
                    self.bind(lease)
        self.assertFalse(root.exists())
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            actual = lease._api.read_exact

            def wrong(handle, size):
                return b"x" * size if size == 5 else actual(handle, size)

            with patch.object(lease._api, "read_exact", side_effect=wrong):
                with self.assertRaisesRegex(FileSafetyError, "digest changed"):
                    lease.verify_bound()
            with self.assertRaises(FileSafetyError):
                lease.verify_bound()
        self.assertFalse(root.exists())

    def test_live_identity_or_security_query_fault_poisoned(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            actual = lease._api.inspect

            def wrong(handle, directory):
                info = actual(handle, directory)
                info.index_low ^= 1
                return info

            with patch.object(lease._api, "inspect", side_effect=wrong):
                with self.assertRaisesRegex(FileSafetyError, "identity changed"):
                    lease.verify_bound()
        self.assertFalse(root.exists())
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            with patch.object(lease._acl, "get_security", return_value=5):
                with self.assertRaisesRegex(FileSafetyError, "Cannot verify scratch owner"):
                    lease.verify_bound()
            with self.assertRaises(FileSafetyError):
                lease.verify_bound()
        self.assertFalse(root.exists())

    def test_close_is_idempotent(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            lease.close()
            lease.close()
        self.assertFalse(root.exists())

    def test_synthetic_acl_verifier_mismatch_poisoned(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            # Simulate a changed canonical ACL observation from the native
            # query, without granting or changing actual filesystem access.
            with patch.object(lease._acl, "canonical", return_value="different-protected-acl"):
                with self.assertRaisesRegex(FileSafetyError, "ACL does not match"):
                    lease.verify_bound()
            with self.assertRaises(FileSafetyError):
                lease.verify_bound()
        self.assertFalse(root.exists())

    def test_real_owner_dacl_mismatch_refused(self):
        with open_owned_scratch(self.scratch_parent) as lease:
            root = lease.root
            self.bind(lease)
            # Actual same-user DACL mutation of our own synthetic root only:
            # change the one full-access ACE to a more restrictive read ACE.
            # This proves the boundary detects an altered ACL rather than
            # promising to isolate same-SID code.
            api = lease._api
            acl = lease._acl
            original = acl.expected
            restrictive = original.replace(";;FA;;;", ";;FR;;;")
            self.assertNotEqual(restrictive, original)
            advapi = ctypes.WinDLL("advapi32", use_last_error=True)
            convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
            convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
            convert.restype = wintypes.BOOL
            get_dacl = advapi.GetSecurityDescriptorDacl
            get_dacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                 ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
            get_dacl.restype = wintypes.BOOL
            set_security = advapi.SetSecurityInfo
            set_security.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                     wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_void_p]
            set_security.restype = wintypes.DWORD
            descriptor = ctypes.c_void_p()
            _Api.check(convert(restrictive, 1, ctypes.byref(descriptor), None),
                       "Create restrictive test DACL")
            handle = None
            try:
                present, defaulted = wintypes.BOOL(), wintypes.BOOL()
                dacl = ctypes.c_void_p()
                _Api.check(get_dacl(descriptor, ctypes.byref(present), ctypes.byref(dacl),
                                    ctypes.byref(defaulted)), "Get restrictive test DACL")
                self.assertTrue(present.value)
                # WRITE_DAC metadata access, sharing existing held rights.
                handle = api.open(root, 0x40000, 7, 3, 0x02200000)
                status = set_security(handle, 1, 0x80000004, None, None, dacl, None)
                if status == 0:
                    with self.assertRaisesRegex(FileSafetyError, "ACL does not match"):
                        lease.verify_bound()
                else:
                    # Some Windows/sandbox policies refuse metadata mutation
                    # despite the same SID. Never bypass; verify unchanged.
                    self.assertEqual(status, 5)
                    self.assertIsNotNone(lease.verify_bound())
            finally:
                if handle is not None:
                    api.close_handle(handle)
                acl.release(descriptor)
        self.assertFalse(root.exists())


if __name__ == "__main__":
    unittest.main()
