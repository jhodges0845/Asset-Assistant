# SPDX-License-Identifier: GPL-3.0-or-later
"""Inert worker launch and exact-fixture protocol contract.

No files are opened, environment inherited, process launched or worker code
loaded here. A future trusted supervisor must independently verify the actual
installed runtime, live fixture identity, owned scratch and process results.
These dataclasses are not a security boundary and the launch plan is not a
sandbox. No real build policy is configured. Candidate bytes never select
an executable, script, argument, environment variable, or path.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict, field, replace
import hashlib
import hmac
import json
from pathlib import PureWindowsPath
import re
from typing import Any

from .precision_fixture_registry import (
    BACKENDS, Fixture, FixtureIdentity, Resource, MAX_RESOURCES,
    MAX_RESOURCE_BYTES, MAX_TOTAL_RESOURCE_BYTES, ManifestError,
    _digest, _integer, _path, _token,
)

REQUEST_SCHEMA = "asset-assistant/precision-worker-request/v1"
RESULT_SCHEMA = "asset-assistant/precision-worker-result/v1"
SCALAR_REQUEST_SCHEMA = "asset-assistant/precision-worker-request/v2"
SCALAR_RESULT_SCHEMA = "asset-assistant/precision-worker-result/v2"
MAX_SNAPSHOT_BYTES = MAX_RESOURCE_BYTES
SNAPSHOT_NAME = "snapshot.blend"
SCALAR_OUTPUT_NAME = "raw.glb"
MAX_PROTOCOL_BYTES = 64 * 1024
_MAX_PIPE_BYTES = 4 * 1024 * 1024
_MAX_MEMORY_BYTES = 8 * 1024 * 1024 * 1024
_PATH_COMPONENT = re.compile(r"[A-Za-z0-9_. ()-]+\Z")
_RESERVED = frozenset({"con", "prn", "aux", "nul"} |
                      {f"{prefix}{i}" for prefix in ("com", "lpt")
                       for i in range(10)})


class WorkerContractError(ManifestError):
    """Untrusted, unsupported or mismatched inert worker contract."""


def _directory(value: Any) -> PureWindowsPath:
    # Lexical scope only. A future supervisor independently locks/verifies
    # the physical root, every ancestor and filesystem object.
    if not isinstance(value, str) or not 4 <= len(value) <= 240:
        raise WorkerContractError("Invalid trusted absolute path")
    if not re.fullmatch(r"[A-Za-z]:\\.*", value):
        raise WorkerContractError("A local absolute Windows path is required")
    for component in value[3:].split("\\"):
        if (not _PATH_COMPONENT.fullmatch(component) or
                component.startswith(" ") or component.endswith((" ", ".")) or
                component.split(".")[0].rstrip(" ").casefold() in _RESERVED):
            raise WorkerContractError("Ambiguous or unsafe trusted path")
    return PureWindowsPath(value)


def _overlaps(left: PureWindowsPath, right: PureWindowsPath) -> bool:
    return left == right or left in right.parents or right in left.parents


def _child(root: PureWindowsPath, *parts: str) -> str:
    value = str(root.joinpath(*parts))
    _directory(value)
    return value


def _canonical(document: dict[str, Any]) -> bytes:
    data = json.dumps(document, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")
    if not 1 <= len(data) <= MAX_PROTOCOL_BYTES:
        raise WorkerContractError("Protocol exceeds the byte budget")
    return data


def _exact_document(data: bytes, expected: bytes) -> None:
    # Exact canonical bytes are determined independently from trusted pins.
    # Do not parse candidate JSON at all: duplicate keys, floats, NaN, extra
    # fields, invalid encoding and noncanonical whitespace cannot be accepted.
    if (not isinstance(data, bytes) or not 1 <= len(data) <= MAX_PROTOCOL_BYTES or
            not hmac.compare_digest(data, expected)):
        raise WorkerContractError("Protocol does not match the exact canonical document")


def _resources(rows: tuple[Resource, ...], budget: int) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, tuple) or not 1 <= len(rows) <= MAX_RESOURCES:
        raise WorkerContractError("Invalid resource inventory")
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if type(row) is not Resource:
            raise WorkerContractError("Invalid resource inventory entry")
        name = _path(row.name)
        if any(part.split(".")[0] in _RESERVED for part in name.split("/")):
            raise WorkerContractError("Unsupported reserved resource name")
        if name in result:
            raise WorkerContractError("Duplicate resource name")
        result[name] = {"sha256": _digest(row.sha256),
                        "size_bytes": _integer(row.size_bytes, MAX_RESOURCE_BYTES)}
    names = set(result)
    for name in names:
        parts = name.split("/")
        if any("/".join(parts[:i]) in names for i in range(1, len(parts))):
            raise WorkerContractError("Resource file/directory collision")
    if sum(row["size_bytes"] for row in result.values()) > budget:
        raise WorkerContractError("Resource inventory exceeds byte budget")
    return result


@dataclass(frozen=True)
class RuntimePin:
    """Reviewed Blender execution identity, distinct from target engine."""
    blender_build: str
    executable_sha256: str
    runtime_manifest_sha256: str
    worker_sha256: str

    def __post_init__(self) -> None:
        _token(self.blender_build)
        for value in (self.executable_sha256, self.runtime_manifest_sha256,
                      self.worker_sha256):
            _digest(value)


@dataclass(frozen=True)
class WorkerLimits:
    """Build-controlled limits for a future supervisor, not enforced here."""
    wall_seconds: int
    cpu_seconds: int
    memory_bytes: int
    stdout_bytes: int
    stderr_bytes: int
    total_pipe_bytes: int
    output_bytes: int

    def __post_init__(self) -> None:
        _integer(self.wall_seconds, 300)
        _integer(self.cpu_seconds, 360)
        _integer(self.memory_bytes, _MAX_MEMORY_BYTES)
        _integer(self.stdout_bytes, _MAX_PIPE_BYTES)
        _integer(self.stderr_bytes, _MAX_PIPE_BYTES)
        _integer(self.total_pipe_bytes, _MAX_PIPE_BYTES)
        _integer(self.output_bytes, MAX_TOTAL_RESOURCE_BYTES)
        if self.total_pipe_bytes < max(self.stdout_bytes, self.stderr_bytes):
            raise WorkerContractError("Aggregate pipe budget smaller than stream budget")


@dataclass(frozen=True)
class TrustedWorkerPolicy:
    """Build-owned policy only; never construct it from a candidate document.

    The trusted caller selects the exact reviewed Fixture via Stage A's
    load_registry with TrustAnchor(registry_sha256) from the reviewed build.
    This expected fixture,
    code/runtime pins and resource/output identities must be build controlled.
    """
    worker_id: str
    runtime_root: str
    worker_root: str
    system_root: str
    runtime: RuntimePin
    registry_sha256: str
    fixture: Fixture
    outputs: tuple[Resource, ...]
    limits: WorkerLimits

    def __post_init__(self) -> None:
        _token(self.worker_id)
        _digest(self.registry_sha256)
        roots = tuple(_directory(value) for value in (
            self.runtime_root, self.worker_root, self.system_root))
        if any(_overlaps(left, right) for i, left in enumerate(roots)
               for right in roots[i + 1:]):
            raise WorkerContractError("Trusted runtime, code and system roots overlap")
        if type(self.runtime) is not RuntimePin or type(self.limits) is not WorkerLimits:
            raise WorkerContractError("Missing trusted runtime or limits")
        if type(self.fixture) is not Fixture or type(self.fixture.identity) is not FixtureIdentity:
            raise WorkerContractError("Missing trusted fixture identity")
        _token(self.fixture.profile)
        if _token(self.fixture.backend) not in BACKENDS:
            raise WorkerContractError("Unknown fixture backend")
        _digest(self.fixture.proof_sha256)
        _digest(self.fixture.manifest_sha256)
        _resources(self.fixture.resources, MAX_TOTAL_RESOURCE_BYTES)
        _resources(self.outputs, self.limits.output_bytes)


@dataclass(frozen=True)
class ObservedRuntime:
    """Independent supervisor observation; never accept from worker JSON."""
    executable_path: str
    worker_path: str
    pin: RuntimePin

    def __post_init__(self) -> None:
        _directory(self.executable_path)
        _directory(self.worker_path)
        if type(self.pin) is not RuntimePin:
            raise WorkerContractError("Missing independently observed runtime pin")


@dataclass(frozen=True)
class LaunchPlan:
    """Inert output of build_launch_plan, not a constructor trust boundary."""
    executable: str
    argv: tuple[str, ...]
    environment: tuple[tuple[str, str], ...]
    cwd: str
    input_directory: str
    output_directory: str
    limits: WorkerLimits
    runtime: ObservedRuntime
    request_bytes: bytes
    expected_result_bytes: bytes
    outputs: tuple[Resource, ...]
    # No process is launched. These are fixed requirements for a later
    # independently qualified Windows supervisor.
    active_process_limit: int = 1
    allow_breakaway: bool = False
    # Only build_scalar_launch_plan supplies this separately observed input.
    live_snapshot: Resource | None = None


def build_launch_plan(policy: TrustedWorkerPolicy, selected: Fixture,
                      observed: ObservedRuntime, scratch_root: str) -> LaunchPlan:
    """Build fixed argv/env/protocol from reviewed policy and trusted evidence.

    No arbitrary arguments, caller env mappings, manifest paths or real
    execution. Scratch path is supplied only by a future trusted supervisor
    after it has separately established exclusive physical ownership.
    """
    if type(policy) is not TrustedWorkerPolicy:
        raise WorkerContractError("Missing trusted worker policy")
    if type(selected) is not Fixture or selected != policy.fixture:
        raise WorkerContractError("Selected fixture does not match trusted policy")
    runtime_root = _directory(policy.runtime_root)
    worker_root = _directory(policy.worker_root)
    system_root = _directory(policy.system_root)
    scratch = _directory(scratch_root)
    if any(_overlaps(scratch, root) for root in (runtime_root, worker_root, system_root)):
        raise WorkerContractError("Scratch overlaps a trusted installation")
    executable = _child(runtime_root, "blender.exe")
    script = _child(worker_root, "precision_worker_bootstrap.py")
    if (type(observed) is not ObservedRuntime or observed.pin != policy.runtime or
            observed.executable_path != executable or observed.worker_path != script):
        raise WorkerContractError("Observed executable or trusted worker identity mismatch")
    inputs = _resources(selected.resources, MAX_TOTAL_RESOURCE_BYTES)
    outputs = _resources(policy.outputs, policy.limits.output_bytes)
    request = _canonical({
        "schema": REQUEST_SCHEMA,
        "worker_id": policy.worker_id,
        "backend": selected.backend,
        "profile": selected.profile,
        "identity": asdict(selected.identity),
        "proof_sha256": selected.proof_sha256,
        "manifest_sha256": selected.manifest_sha256,
        "registry_sha256": policy.registry_sha256,
        "runtime": asdict(policy.runtime),
        "inputs": inputs,
        "outputs": outputs,
    })
    result = _canonical({
        "schema": RESULT_SCHEMA,
        "worker_id": policy.worker_id,
        "backend": selected.backend,
        "profile": selected.profile,
        "runtime": asdict(policy.runtime),
        "request_sha256": hashlib.sha256(request).hexdigest(),
        "status": "ok",
        "outputs": outputs,
    })
    # The later supervisor must prove these choices on the exact installed
    # Blender build. Paths here are lexical and not filesystem verification.
    argv = (
        executable, "--background", "--factory-startup", "--disable-autoexec",
        "--python-exit-code", "1", "-t", "2", "--python", script, "--",
        "--request", _child(scratch, "request.json"),
        "--result", _child(scratch, "result.json"),
    )
    profile = _child(scratch, "profile")
    temporary = _child(scratch, "temp")
    environment = (
        ("SystemRoot", str(system_root)), ("WINDIR", str(system_root)),
        ("PATH", str(runtime_root) + ";" + _child(system_root, "System32")),
        ("TEMP", temporary), ("TMP", temporary),
        ("HOME", profile), ("USERPROFILE", profile),
        ("APPDATA", _child(scratch, "profile", "roaming")),
        ("LOCALAPPDATA", _child(scratch, "profile", "local")),
        ("BLENDER_USER_CONFIG", _child(scratch, "config")),
        ("BLENDER_USER_SCRIPTS", _child(scratch, "scripts")),
        ("BLENDER_USER_DATAFILES", _child(scratch, "datafiles")),
    )
    return LaunchPlan(executable, argv, environment, str(scratch),
                      _child(scratch, "inputs"), _child(scratch, "outputs"),
                      policy.limits, observed, request, result, policy.outputs)


def validate_request(data: bytes, plan: LaunchPlan) -> None:
    """Compare with independently rebuilt expected bytes, not a candidate plan."""
    if type(plan) is not LaunchPlan:
        raise WorkerContractError("Missing independently built launch plan")
    _exact_document(data, plan.request_bytes)


@dataclass(frozen=True)
class ExitEvidence:
    """Trusted supervisor observation, NOT a worker-supplied result field."""
    exit_code: int
    timed_out: bool
    cancelled: bool
    output_limit_exceeded: bool
    output_truncated: bool
    owned_tree_empty: bool
    runtime_verified: bool
    stdout_bytes: int
    stderr_bytes: int


@dataclass(frozen=True)
class ObservedOutput:
    """Independently captured immutable bytes, never a reopened trusted path."""
    name: str
    data: bytes


def validate_result(data: bytes, plan: LaunchPlan, evidence: ExitEvidence,
                    observed: tuple[ObservedOutput, ...]) -> tuple[Resource, ...]:
    """Require exact success, external evidence, and independently hashed bytes.

    The future supervisor must verify process ownership and output capture.
    A worker's self-report (even exact canonical bytes) is never sufficient.
    No file or process is accessed by this validator.
    """
    if type(plan) is not LaunchPlan or type(evidence) is not ExitEvidence:
        raise WorkerContractError("Missing trusted launch or exit evidence")
    flags = (evidence.timed_out, evidence.cancelled, evidence.output_limit_exceeded,
             evidence.output_truncated, evidence.owned_tree_empty,
             evidence.runtime_verified)
    if (type(evidence.exit_code) is not int or evidence.exit_code != 0 or
            any(type(value) is not bool for value in flags) or
            any(flags[:4]) or not all(flags[4:])):
        raise WorkerContractError("Worker execution did not complete safely")
    for count, cap in ((evidence.stdout_bytes, plan.limits.stdout_bytes),
                       (evidence.stderr_bytes, plan.limits.stderr_bytes)):
        if type(count) is not int or not 0 <= count <= cap:
            raise WorkerContractError("Worker stream exceeds byte budget")
    if evidence.stdout_bytes + evidence.stderr_bytes > plan.limits.total_pipe_bytes:
        raise WorkerContractError("Worker aggregate stream exceeds byte budget")
    _exact_document(data, plan.expected_result_bytes)
    expected = _resources(plan.outputs, plan.limits.output_bytes)
    if not isinstance(observed, tuple) or len(observed) != len(expected):
        raise WorkerContractError("Missing or extra observed outputs")
    found: dict[str, Resource] = {}
    for item in observed:
        if type(item) is not ObservedOutput:
            raise WorkerContractError("Invalid observed output")
        name = _path(item.name)
        if name not in expected or name in found:
            raise WorkerContractError("Unexpected or duplicate observed output")
        pinned = expected[name]
        if not isinstance(item.data, bytes) or len(item.data) != pinned["size_bytes"]:
            raise WorkerContractError("Observed output size or type mismatch")
        digest = hashlib.sha256(item.data).hexdigest()
        if not hmac.compare_digest(digest, pinned["sha256"]):
            raise WorkerContractError("Observed output digest mismatch")
        found[name] = Resource(name, digest, len(item.data))
    return tuple(found[name] for name in sorted(found))

@dataclass(frozen=True)
class ObservedLiveSnapshot:
    """Immutable bytes independently captured by the trusted live adapter.

    Not a constructor trust boundary. The later supervisor must prove the live
    owned selection and capture the snapshot using its owned/locked handles.
    No filesystem path, externally asserted hash, or arbitrary dynamic name.
    """
    data: bytes = field(repr=False)
    resource: Resource = field(init=False)

    def __post_init__(self) -> None:
        if type(self.data) is not bytes or not 1 <= len(self.data) <= MAX_SNAPSHOT_BYTES:
            raise WorkerContractError("Live snapshot outside exact byte budget")
        object.__setattr__(self, "resource", Resource(
            SNAPSHOT_NAME, hashlib.sha256(self.data).hexdigest(), len(self.data)))


def _snapshot_resource(snapshot: ObservedLiveSnapshot) -> Resource:
    if type(snapshot) is not ObservedLiveSnapshot:
        raise WorkerContractError("Missing independently captured live snapshot bytes")
    # Recompute rather than trust a supplied digest/dataclass field. No I/O.
    observed = ObservedLiveSnapshot(snapshot.data).resource
    if type(snapshot.resource) is not Resource or observed != snapshot.resource:
        raise WorkerContractError("Live snapshot identity mismatch")
    return observed


def build_scalar_launch_plan(policy: TrustedWorkerPolicy, selected: Fixture,
                             observed: ObservedRuntime, scratch_root: str,
                             snapshot: ObservedLiveSnapshot) -> LaunchPlan:
    """Inert scalar v2 only: exactly one dynamic live-owned snapshot.

    The immutable registered fixture inputs and pinned raw GLB output remain
    unchanged. The parent supplies actual snapshot bytes captured under its
    own handles, not an independently chosen path or digest. A future exact
    scalar supervisor must stage the bytes under a fixed verified read lock
    and use this v2 contract (never the inert v1 plan for real scalar launch).
    """
    base = build_launch_plan(policy, selected, observed, scratch_root)
    if selected.backend != "scalar64_raw_cubic":
        raise WorkerContractError("Scalar live snapshot requires scalar64_raw_cubic")
    if (len(base.outputs) != 1 or base.outputs[0].name != SCALAR_OUTPUT_NAME):
        raise WorkerContractError("Scalar worker must have exactly one pinned raw.glb output")
    resource = _snapshot_resource(snapshot)
    names = {r.name for r in selected.resources}
    if SNAPSHOT_NAME in names or any(name.startswith(SNAPSHOT_NAME + "/") for name in names):
        raise WorkerContractError("Static resources conflict with fixed live snapshot name")
    if (len(names) + 1 > MAX_RESOURCES or
            sum(r.size_bytes for r in selected.resources) + resource.size_bytes > MAX_TOTAL_RESOURCE_BYTES):
        raise WorkerContractError("Combined immutable static and live snapshot input budget exceeded")
    # Base documents originate only from the independently validated policy,
    # not from worker/candidate bytes. v1 remains unchanged for existing tests.
    request_doc = json.loads(base.request_bytes)
    request_doc["schema"] = SCALAR_REQUEST_SCHEMA
    request_doc["snapshot"] = asdict(resource)
    request = _canonical(request_doc)
    result_doc = json.loads(base.expected_result_bytes)
    result_doc["schema"] = SCALAR_RESULT_SCHEMA
    result_doc["request_sha256"] = hashlib.sha256(request).hexdigest()
    # Exact-version support and actual startup/module origins remain real
    # supervisor prerequisites. This fixed allowlist adds isolated user root
    # and extensions; no caller environment, system overrides, or user site.
    env = dict(base.environment)
    scratch = _directory(scratch_root)
    env["BLENDER_USER_RESOURCES"] = _child(scratch, "profile")
    env["BLENDER_USER_EXTENSIONS"] = _child(scratch, "extensions")
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # defense in depth, not runtime immutability
    environment = tuple(sorted(env.items(), key=lambda item: item[0].casefold()))
    return replace(base, environment=environment, request_bytes=request,
                   expected_result_bytes=_canonical(result_doc), live_snapshot=resource)


def validate_scalar_request(data: bytes, plan: LaunchPlan,
                            snapshot: ObservedLiveSnapshot) -> None:
    """Check staged request and separately retained live bytes against a v2 plan."""
    if (type(plan) is not LaunchPlan or type(plan.live_snapshot) is not Resource or
            plan.live_snapshot != _snapshot_resource(snapshot)):
        raise WorkerContractError("Live snapshot does not match independently built scalar plan")
    # Inspect only the trusted plan bytes, never parse the candidate document.
    if any(type(blob) is not bytes or not 1 <= len(blob) <= MAX_PROTOCOL_BYTES
           for blob in (plan.request_bytes, plan.expected_result_bytes)):
        raise WorkerContractError("Scalar plan protocol exceeds byte budget")
    try:
        doc = json.loads(plan.request_bytes)
        result = json.loads(plan.expected_result_bytes)
    except (UnicodeError, ValueError, TypeError) as exc:
        raise WorkerContractError("Invalid independently built scalar plan") from exc
    if (not isinstance(doc, dict) or not isinstance(result, dict) or
            doc.get("schema") != SCALAR_REQUEST_SCHEMA or
            result.get("schema") != SCALAR_RESULT_SCHEMA or
            doc.get("backend") != "scalar64_raw_cubic" or
            doc.get("snapshot") != asdict(plan.live_snapshot) or
            result.get("request_sha256") != hashlib.sha256(plan.request_bytes).hexdigest() or
            len(plan.outputs) != 1 or plan.outputs[0].name != SCALAR_OUTPUT_NAME):
        raise WorkerContractError("Missing exact scalar v2 snapshot/output binding")
    validate_request(data, plan)


def validate_scalar_result(data: bytes, plan: LaunchPlan, evidence: ExitEvidence,
                           observed: tuple[ObservedOutput, ...],
                           snapshot: ObservedLiveSnapshot) -> tuple[Resource, ...]:
    """Validate exact result and independent observed output for retained v2 input.

    No real launch or profile trust is created here. The future supervisor must
    use its independently rebuilt plan and verify physical held inputs/output.
    """
    if type(plan) is not LaunchPlan:
        raise WorkerContractError("Missing independently built scalar plan")
    validate_scalar_request(plan.request_bytes, plan, snapshot)
    return validate_result(data, plan, evidence, observed)
