# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic-only tests for inert worker contracts; no process or filesystem."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from object_core.precision_fixture_registry import (
    SCHEMA, MAX_RESOURCES, MAX_RESOURCE_BYTES, ManifestError, Resource,
    TrustAnchor, load_registry,
)
from object_core.precision_worker_contract import (
    MAX_PROTOCOL_BYTES, ExitEvidence, ObservedOutput, ObservedRuntime,
    RuntimePin, TrustedWorkerPolicy, WorkerLimits, WorkerContractError,
    build_launch_plan, validate_request, validate_result,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def synthetic_policy():
    identity = {
        "provider": "synthetic", "recipe_sha256": "a" * 64,
        "content_sha256": "b" * 64, "ownership_sha256": "c" * 64,
        "source_sha256": "d" * 64, "engine_build": "synthetic-target",
    }
    doc = {"schema": SCHEMA, "profiles": {"synthetic": {
        "backend": "direct_native_skin", "identity": identity,
        "proof_sha256": "e" * 64, "manifest_sha256": "f" * 64,
        "resources": {"input.bin": {"sha256": digest(b"input"), "size_bytes": 5}},
    }}}
    blob = canonical(doc)
    anchor = TrustAnchor(digest(blob))
    registry = load_registry(blob, anchor)
    fixture = registry.select("synthetic", registry.fixtures[0].identity)
    pin = RuntimePin("synthetic-build", "1" * 64, "2" * 64, "3" * 64)
    limits = WorkerLimits(10, 10, 1024 * 1024, 100, 100, 150, 100)
    policy = TrustedWorkerPolicy(
        "synthetic-worker", r"C:\Trusted Apps\Runtime", r"C:\Trusted Code\Worker",
        r"C:\SyntheticSystem", pin, anchor.registry_sha256, fixture,
        (Resource("asset.bin", digest(b"asset"), 5),
         Resource("meta.json", digest(b"{}"), 2)), limits,
    )
    observed = ObservedRuntime(
        r"C:\Trusted Apps\Runtime\blender.exe",
        r"C:\Trusted Code\Worker\precision_worker_bootstrap.py", pin)
    return policy, observed


class WorkerContractTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.runtime = synthetic_policy()
        self.selected = self.policy.fixture
        self.scratch = r"C:\Scratch Area\job"
        self.plan = self.build()
        self.evidence = ExitEvidence(0, False, False, False, False, True, True, 10, 10)
        self.outputs = (ObservedOutput("asset.bin", b"asset"),
                        ObservedOutput("meta.json", b"{}"))

    def build(self, policy=None, selected=None, runtime=None, scratch=None):
        return build_launch_plan(
            self.policy if policy is None else policy,
            self.selected if selected is None else selected,
            self.runtime if runtime is None else runtime,
            self.scratch if scratch is None else scratch)

    def test_fixed_argv_environment_and_protocol(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "SECRET",
                                    "PYTHONPATH": "UNTRUSTED",
                                    "BLENDER_SYSTEM_SCRIPTS": "UNTRUSTED"}):
            plan = self.build()
        self.assertEqual(plan, self.plan)
        self.assertEqual(plan.argv, (
            self.runtime.executable_path, "--background", "--factory-startup",
            "--disable-autoexec", "--python-exit-code", "1", "-t", "2",
            "--python", self.runtime.worker_path, "--", "--request",
            self.scratch + r"\request.json", "--result", self.scratch + r"\result.json"))
        self.assertEqual(plan.executable, self.runtime.executable_path)
        self.assertEqual(plan.cwd, self.scratch)
        self.assertEqual(plan.input_directory, self.scratch + r"\inputs")
        self.assertEqual(plan.output_directory, self.scratch + r"\outputs")
        self.assertEqual(plan.active_process_limit, 1)
        self.assertFalse(plan.allow_breakaway)
        env = dict(plan.environment)
        self.assertEqual(set(env), {"SystemRoot", "WINDIR", "PATH", "TEMP", "TMP",
                                   "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                   "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS",
                                   "BLENDER_USER_DATAFILES"})
        self.assertNotIn("SECRET", repr(plan))
        self.assertNotIn("UNTRUSTED", repr(plan))
        self.assertEqual(env["TEMP"], self.scratch + r"\temp")
        self.assertEqual(env["PATH"], self.policy.runtime_root + ";" +
                         self.policy.system_root + r"\System32")
        request = json.loads(plan.request_bytes)
        self.assertEqual(plan.request_bytes, canonical(request))
        self.assertEqual(request["registry_sha256"], self.policy.registry_sha256)
        self.assertEqual(request["identity"]["engine_build"], "synthetic-target")
        self.assertEqual(request["runtime"]["blender_build"], "synthetic-build")
        self.assertEqual(request["inputs"]["input.bin"]["sha256"], digest(b"input"))
        result = json.loads(plan.expected_result_bytes)
        self.assertEqual(result["request_sha256"], digest(plan.request_bytes))
        self.assertEqual(result["outputs"], request["outputs"])
        validate_request(plan.request_bytes, plan)
        with self.assertRaises(FrozenInstanceError):
            plan.argv = ("evil",)

    def test_no_policy_or_fixture_mismatch(self):
        with self.assertRaises(WorkerContractError):
            build_launch_plan(None, self.selected, self.runtime, self.scratch)
        for selected in (
            False, replace(self.selected, profile="unknown"),
            replace(self.selected, backend="scalar64_raw_cubic"),
            replace(self.selected, manifest_sha256="0" * 64),
            replace(self.selected, proof_sha256="0" * 64),
            replace(self.selected, identity=replace(self.selected.identity,
                                                   source_sha256="0" * 64)),
            replace(self.selected, resources=(Resource("other", "0" * 64, 1),)),
        ):
            with self.subTest(selected=selected), self.assertRaises(WorkerContractError):
                self.build(selected=selected)

    def test_runtime_mismatch_and_trust(self):
        for runtime in (
            False,
            replace(self.runtime, executable_path=r"C:\Other\blender.exe"),
            replace(self.runtime, worker_path=r"C:\Other\evil.py"),
            replace(self.runtime, pin=replace(self.runtime.pin, blender_build="other")),
            replace(self.runtime, pin=replace(self.runtime.pin, executable_sha256="0" * 64)),
            replace(self.runtime, pin=replace(self.runtime.pin, runtime_manifest_sha256="0" * 64)),
            replace(self.runtime, pin=replace(self.runtime.pin, worker_sha256="0" * 64)),
        ):
            with self.subTest(runtime=runtime), self.assertRaises(WorkerContractError):
                self.build(runtime=runtime)
        with self.assertRaises(WorkerContractError):
            ObservedRuntime(self.runtime.executable_path, self.runtime.worker_path, None)
        with self.assertRaises(ManifestError):
            replace(self.policy.runtime, executable_sha256="unverified")

    def test_path_injection_and_scope(self):
        for bad in (
            "", "relative", "C:", "C:\\", r"C:relative",
            r"\\server\share", r"\\?\C:\x", r"C:\a\..\b", r"C:\a\.\b",
            r"C:\a\stream:evil", r"C:\a\x.", "C:\\a\\x ",
            "C:\\a\\ x", r"C:\a\con.txt", r"C:\a\COM0", r"C:\a\con .txt",
            "C:\\a\\x;evil", 'C:\\a\\x" --python-expr',
            "C:\\a\\x\n", "C:\\a\\é", "C:\\" + "x" * 238,
            self.policy.runtime_root, self.policy.runtime_root + r"\inside",
            r"C:\Trusted Apps", r"c:\trusted code\worker",
            self.policy.system_root, self.policy.system_root + r"\inside",
        ):
            with self.subTest(bad=bad), self.assertRaises(WorkerContractError):
                self.build(scratch=bad)
        with self.assertRaises(WorkerContractError):
            replace(self.policy, worker_root=self.policy.runtime_root + r"\worker")
        with self.assertRaises(WorkerContractError):
            self.build(scratch="C:\\" + "x" * 230)

    def test_policy_and_limits_validation(self):
        for field, value in (
            ("wall_seconds", 0), ("wall_seconds", True), ("wall_seconds", 301),
            ("cpu_seconds", 361), ("memory_bytes", -1),
            ("memory_bytes", 9 * 1024**3), ("stdout_bytes", 0),
            ("stderr_bytes", 4 * 1024**2 + 1), ("total_pipe_bytes", 99),
            ("output_bytes", MAX_RESOURCE_BYTES * 5),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ManifestError):
                replace(self.policy.limits, **{field: value})
        for field, value in (
            ("worker_id", "bad path"), ("registry_sha256", "bad"),
            ("runtime", None), ("limits", None), ("fixture", None),
            ("fixture", replace(self.selected, backend="stock")),
            ("fixture", replace(self.selected, identity=None)),
            ("fixture", replace(self.selected, proof_sha256="bad")),
            ("fixture", replace(self.selected, manifest_sha256="bad")),
        ):
            with self.subTest(field=field), self.assertRaises(ManifestError):
                replace(self.policy, **{field: value})

    def test_bounded_resource_inventory(self):
        row = self.policy.outputs[0]
        for rows in (
            [], (), (None,), (row, row), (replace(row, name="../outside"),),
            (replace(row, name="com0.bin"),), (replace(row, sha256="bad"),), (replace(row, size_bytes=0),),
            (replace(row, size_bytes=MAX_RESOURCE_BYTES + 1),),
            (replace(row, size_bytes=101),),
            (replace(row, name="a"), replace(row, name="a/b")),
            tuple(replace(row, name=str(i)) for i in range(MAX_RESOURCES + 1)),
        ):
            with self.subTest(rows=rows), self.assertRaises(ManifestError):
                replace(self.policy, outputs=rows)
        with self.assertRaises(WorkerContractError):
            replace(self.policy, fixture=replace(self.selected, resources=()))

    def test_request_rejects_candidate_documents(self):
        request = json.loads(self.plan.request_bytes)
        variants = [
            self.plan.request_bytes + b"\n", b" " + self.plan.request_bytes,
            b"", b"\xff", b"x" * (MAX_PROTOCOL_BYTES + 1), bytearray(self.plan.request_bytes),
            b'{"schema":"a","schema":"b"}', b'{"x":NaN}', b'{"x":1.0}',
            canonical({**request, "argv": ["evil.exe"]}),
            canonical({**request, "environment": {"TOKEN": "secret"}}),
            canonical({**request, "script": "evil.py"}),
            canonical({**request, "inputs": {"../escape": {}}}),
            canonical({**request, "profile": "unknown"}),
        ]
        for data in variants:
            with self.subTest(data=repr(data)[:100]), self.assertRaises(WorkerContractError):
                validate_request(data, self.plan)
        with self.assertRaises(WorkerContractError):
            validate_request(self.plan.request_bytes, None)

    def test_exact_result_with_independent_output_bytes(self):
        pins = validate_result(self.plan.expected_result_bytes, self.plan,
                               self.evidence, tuple(reversed(self.outputs)))
        self.assertEqual(pins, self.policy.outputs)

    def test_result_cannot_override_protocol(self):
        result = json.loads(self.plan.expected_result_bytes)
        for data in (
            b"", b"\xff", b"x" * (MAX_PROTOCOL_BYTES + 1),
            self.plan.expected_result_bytes + b"\n", b'{"x":Infinity}',
            b'{"status":"ok","status":"ok"}',
            canonical({**result, "status": "failed"}),
            canonical({**result, "request_sha256": "0" * 64}),
            canonical({**result, "runtime": {"blender_build": "untrusted"}}),
            canonical({**result, "extra": "output"}),
            canonical({**result, "profile": "unknown"}),
            canonical({**result, "outputs": {"../escape": {}}}),
        ):
            with self.subTest(data=repr(data)[:100]), self.assertRaises(WorkerContractError):
                validate_result(data, self.plan, self.evidence, self.outputs)

    def test_exit_evidence_fail_closed(self):
        for field, value in (
            ("exit_code", 1), ("exit_code", False), ("timed_out", True),
            ("cancelled", True), ("output_limit_exceeded", True),
            ("output_truncated", True), ("owned_tree_empty", False),
            ("runtime_verified", False), ("timed_out", 0),
            ("stdout_bytes", -1), ("stderr_bytes", 101), ("stdout_bytes", True),
        ):
            with self.subTest(field=field), self.assertRaises(WorkerContractError):
                validate_result(self.plan.expected_result_bytes, self.plan,
                                replace(self.evidence, **{field: value}), self.outputs)
        with self.assertRaises(WorkerContractError):
            validate_result(self.plan.expected_result_bytes, self.plan,
                            replace(self.evidence, stdout_bytes=80, stderr_bytes=80), self.outputs)
        with self.assertRaises(WorkerContractError):
            validate_result(self.plan.expected_result_bytes, self.plan, None, self.outputs)

    def test_output_hash_inventory_and_type_fail_closed(self):
        first, second = self.outputs
        variants = (
            (), [first, second], (first,), (first, second, first),
            (first, first), (None, second), (replace(first, name="other.bin"), second),
            (replace(first, name="../escape"), second),
            (replace(first, data=b"wrong"), second),
            (replace(first, data=b"extra!"), second),
            (replace(first, data=bytearray(b"asset")), second),
        )
        for outputs in variants:
            with self.subTest(outputs=outputs), self.assertRaises(ManifestError):
                validate_result(self.plan.expected_result_bytes, self.plan, self.evidence, outputs)


if __name__ == "__main__":
    unittest.main()

