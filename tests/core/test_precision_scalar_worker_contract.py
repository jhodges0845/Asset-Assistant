# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure scalar v2 protocol tests, no actual process, runtime or filesystem."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from object_core.precision_fixture_registry import (
    SCHEMA, Resource, TrustAnchor, load_registry,
)
from object_core.precision_worker_contract import (
    REQUEST_SCHEMA, RESULT_SCHEMA, SCALAR_REQUEST_SCHEMA, SCALAR_RESULT_SCHEMA,
    ExitEvidence, ObservedLiveSnapshot, ObservedOutput, ObservedRuntime,
    RuntimePin, TrustedWorkerPolicy, WorkerContractError, WorkerLimits,
    build_launch_plan, build_scalar_launch_plan, validate_scalar_request,
    validate_scalar_result,
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def fixture_policy(*, backend="scalar64_raw_cubic", resources=None, outputs=None):
    resources = resources or {"curves.npz": {"sha256": digest(b"curve"), "size_bytes": 5}}
    identity = {"provider": "synthetic-quad", "recipe_sha256": "a" * 64,
                "content_sha256": "b" * 64, "ownership_sha256": "c" * 64,
                "source_sha256": "d" * 64, "engine_build": "synthetic-target"}
    doc = {"schema": SCHEMA, "profiles": {"exact-synthetic-walk": {
        "backend": backend, "identity": identity, "proof_sha256": "e" * 64,
        "manifest_sha256": "f" * 64, "resources": resources}}}
    blob = canonical(doc)
    anchor = TrustAnchor(digest(blob))
    registry = load_registry(blob, anchor)
    fixture = registry.select("exact-synthetic-walk", registry.fixtures[0].identity)
    runtime = RuntimePin("synthetic-build", "1" * 64, "2" * 64, "3" * 64)
    limits = WorkerLimits(10, 10, 1024 * 1024, 100, 100, 150, 100)
    policy = TrustedWorkerPolicy(
        "scalar-synthetic", r"C:\Trusted Apps\Runtime", r"C:\Trusted Code\Worker",
        r"C:\SyntheticSystem", runtime, anchor.registry_sha256, fixture,
        outputs or (Resource("raw.glb", digest(b"exact-raw"), 9),), limits)
    observed = ObservedRuntime(r"C:\Trusted Apps\Runtime\blender.exe",
                               r"C:\Trusted Code\Worker\precision_worker_bootstrap.py", runtime)
    return policy, observed


class ScalarWorkerProtocolTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.observed = fixture_policy()
        self.scratch = r"C:\Scratch Area\job"
        self.snapshot = ObservedLiveSnapshot(b"private live owned neutral bytes")
        self.plan = self.build()
        self.evidence = ExitEvidence(0, False, False, False, False, True, True, 10, 10)
        self.outputs = (ObservedOutput("raw.glb", b"exact-raw"),)

    def build(self, policy=None, observed=None, snapshot=None):
        policy = self.policy if policy is None else policy
        return build_scalar_launch_plan(policy, policy.fixture,
            self.observed if observed is None else observed, self.scratch,
            self.snapshot if snapshot is None else snapshot)

    def test_exact_dynamic_snapshot_and_static_resources(self):
        request = json.loads(self.plan.request_bytes)
        result = json.loads(self.plan.expected_result_bytes)
        self.assertEqual(request["schema"], SCALAR_REQUEST_SCHEMA)
        self.assertEqual(result["schema"], SCALAR_RESULT_SCHEMA)
        self.assertEqual(request["snapshot"], {"name": "snapshot.blend",
            "size_bytes": len(self.snapshot.data), "sha256": digest(self.snapshot.data)})
        self.assertEqual(request["inputs"], {"curves.npz": {"sha256": digest(b"curve"), "size_bytes": 5}})
        self.assertEqual(request["outputs"], {"raw.glb": {"sha256": digest(b"exact-raw"), "size_bytes": 9}})
        self.assertEqual(result["request_sha256"], digest(self.plan.request_bytes))
        self.assertEqual(self.plan.request_bytes, canonical(request))
        self.assertEqual(self.plan.expected_result_bytes, canonical(result))
        self.assertNotIn(self.snapshot.data, self.plan.request_bytes)
        self.assertNotIn(self.snapshot.data.decode(), repr(self.snapshot))
        self.assertEqual(self.plan.live_snapshot, self.snapshot.resource)
        self.assertEqual(self.plan.input_directory, self.scratch + r"\inputs")
        self.assertEqual(self.plan.output_directory, self.scratch + r"\outputs")
        validate_scalar_request(self.plan.request_bytes, self.plan, self.snapshot)
        self.assertEqual(validate_scalar_result(self.plan.expected_result_bytes, self.plan,
            self.evidence, self.outputs, self.snapshot), self.policy.outputs)

    def test_v1_unchanged_and_cannot_pass_scalar_validation(self):
        v1 = build_launch_plan(self.policy, self.policy.fixture, self.observed, self.scratch)
        self.assertEqual(json.loads(v1.request_bytes)["schema"], REQUEST_SCHEMA)
        self.assertEqual(json.loads(v1.expected_result_bytes)["schema"], RESULT_SCHEMA)
        self.assertIsNone(v1.live_snapshot)
        with self.assertRaises(WorkerContractError):
            validate_scalar_request(v1.request_bytes, v1, self.snapshot)
        with self.assertRaises(WorkerContractError):
            validate_scalar_result(v1.expected_result_bytes, v1, self.evidence, self.outputs, self.snapshot)

    def test_snapshot_exact_immutable_bytes_and_bounded(self):
        for data in (b"", bytearray(b"x"), memoryview(b"x"), "path.blend", None):
            with self.subTest(data=data), self.assertRaises(WorkerContractError):
                ObservedLiveSnapshot(data)
        with patch("object_core.precision_worker_contract.MAX_SNAPSHOT_BYTES", 2):
            with self.assertRaises(WorkerContractError):
                ObservedLiveSnapshot(b"abc")
        with self.assertRaises(FrozenInstanceError):
            self.snapshot.data = b"changed"
        for wrong in (self.snapshot.resource, b"snapshot", "C:\\asset.blend"):
            with self.subTest(wrong=wrong), self.assertRaises(WorkerContractError):
                self.build(snapshot=wrong)

    def test_combined_input_budget_and_snapshot_name_collision(self):
        with patch("object_core.precision_worker_contract.MAX_TOTAL_RESOURCE_BYTES", 31):
            with self.assertRaisesRegex(WorkerContractError, "Combined"):
                self.build()
        for name in ("snapshot.blend", "snapshot.blend/child"):
            policy, observed = fixture_policy(resources={name: {"sha256": digest(b"s"), "size_bytes": 1}})
            with self.assertRaises(WorkerContractError):
                self.build(policy=policy, observed=observed)

    def test_only_scalar_and_exact_fixed_raw_output(self):
        for backend in ("deterministic_source_law", "direct_native_skin"):
            policy, observed = fixture_policy(backend=backend)
            with self.assertRaises(WorkerContractError):
                self.build(policy=policy, observed=observed)
        for outputs in ((Resource("other.glb", digest(b"x"), 1),),
                        (Resource("raw.glb", digest(b"x"), 1), Resource("extra", digest(b"x"), 1))):
            policy, observed = fixture_policy(outputs=outputs)
            with self.assertRaises(WorkerContractError):
                self.build(policy=policy, observed=observed)

    def test_altered_snapshot_request_and_result_refused(self):
        other = ObservedLiveSnapshot(b"other exact bytes")
        other_plan = self.build(snapshot=other)
        self.assertNotEqual(self.plan.request_bytes, other_plan.request_bytes)
        self.assertNotEqual(self.plan.expected_result_bytes, other_plan.expected_result_bytes)
        self.assertEqual(self.plan.outputs, other_plan.outputs)
        with self.assertRaises(WorkerContractError):
            validate_scalar_request(self.plan.request_bytes, self.plan, other)
        with self.assertRaises(WorkerContractError):
            validate_scalar_request(other_plan.request_bytes, self.plan, self.snapshot)
        with self.assertRaises(WorkerContractError):
            validate_scalar_result(other_plan.expected_result_bytes, self.plan, self.evidence, self.outputs, self.snapshot)
        for field, value in (("name", "evil.blend"), ("sha256", "0" * 64), ("size_bytes", 1)):
            doc = json.loads(self.plan.request_bytes)
            doc["snapshot"][field] = value
            with self.subTest(field=field), self.assertRaises(WorkerContractError):
                validate_scalar_request(canonical(doc), self.plan, self.snapshot)
        with self.assertRaises(WorkerContractError):
            validate_scalar_request(self.plan.request_bytes + b"\n", self.plan, self.snapshot)

    def test_wrong_observed_raw_and_job_status_fail(self):
        for outputs in ((ObservedOutput("raw.glb", b"wrong-raw"),),
                        (ObservedOutput("other.glb", b"exact-raw"),), (),
                        (*self.outputs, ObservedOutput("extra", b"1"))):
            with self.subTest(outputs=outputs), self.assertRaises(WorkerContractError):
                validate_scalar_result(self.plan.expected_result_bytes, self.plan, self.evidence, outputs, self.snapshot)
        for change in ({"exit_code": 1}, {"timed_out": True}, {"owned_tree_empty": False},
                       {"runtime_verified": False}, {"output_limit_exceeded": True}, {"output_truncated": True}):
            with self.subTest(change=change), self.assertRaises(WorkerContractError):
                validate_scalar_result(self.plan.expected_result_bytes, self.plan,
                                       replace(self.evidence, **change), self.outputs, self.snapshot)

    def test_v2_clean_sorted_environment_no_ambient_paths(self):
        with patch.dict(os.environ, {"PYTHONPATH": "untrusted", "PXR_USD_WINDOWS_DLL_PATH": "untrusted",
                                    "BLENDER_SYSTEM_SCRIPTS": "untrusted", "MATERIALX_SEARCH_PATH": "untrusted"}):
            self.assertEqual(self.build(), self.plan)
        pairs = self.plan.environment
        env = dict(pairs)
        self.assertEqual(tuple(sorted(pairs, key=lambda row: row[0].casefold())), pairs)
        self.assertEqual(env["BLENDER_USER_RESOURCES"], self.scratch + r"\profile")
        self.assertEqual(env["BLENDER_USER_EXTENSIONS"], self.scratch + r"\extensions")
        self.assertNotIn("untrusted", repr(pairs))
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("BLENDER_SYSTEM_SCRIPTS", env)
        self.assertNotIn("--python-use-system-env", self.plan.argv)


if __name__ == "__main__":
    unittest.main()
