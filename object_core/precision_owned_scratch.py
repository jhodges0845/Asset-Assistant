# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned local NTFS scratch lifecycle and inert exact worker binding.

This creates only an explicitly authorized, unique private scratch root and
fixed request/input layout. It never launches a worker or grants execution
authority. Held handles, current-user-only protected ACLs and exact checks
constrain ordinary path races and other-user access, not hostile same-SID
code, administrators or the OS. The caller must maintain the trusted-process
premise. Unknown files are preserved and incomplete cleanup is a hard error.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import os
from pathlib import Path
from uuid import uuid4
from typing import Iterator

from .precision_fixture_registry import Fixture
from .precision_package_io import VerifiedResource, _inventory, _check_entries
from .precision_worker_contract import (
    TrustedWorkerPolicy, ObservedRuntime, LaunchPlan, build_launch_plan,
    ExitEvidence, ObservedOutput, validate_result, ObservedLiveSnapshot,
    build_scalar_launch_plan, validate_scalar_request, validate_scalar_result,
    SNAPSHOT_NAME, MAX_SNAPSHOT_BYTES, WorkerLimits,
)
from .precision_win32_io import (
    FileSafetyError, _Api, locked_directory, _READ, _DELETE,
    _OPEN_EXISTING, _OPEN_REPARSE, _BACKUP_SEMANTICS, _READ_ATTRIBUTES, _LIST_DIRECTORY,
)
from .precision_owned_scratch_win32 import _PrivateAcl
from .precision_owned_job_win32 import _Win32, _OwnedHandle, _LIMIT_FLAGS


_FIXED_DIRECTORIES = (
    "inputs", "outputs", "temp", "profile", "profile/roaming",
    "profile/local", "config", "scripts", "datafiles",
)


@dataclass
class _Node:
    path: Path
    handle: int | None
    directory: bool
    identity: tuple[int, int, int]
    size: int = 0
    sha256: str = ""
    bridge: int | None = None
    acl: _PrivateAcl | None = None


def _identity(info) -> tuple[int, int, int]:
    return info.volume, info.index_high, info.index_low


def _input_bytes(fixture: Fixture,
                 verified: tuple[VerifiedResource, ...]) -> dict[str, bytes]:
    """Rehash independent immutable B1 bytes against the selected fixture."""
    files, _ = _inventory(fixture.resources)
    if not isinstance(verified, tuple) or len(verified) != len(files):
        raise FileSafetyError("Missing or extra verified scratch inputs")
    result: dict[str, bytes] = {}
    for item in verified:
        if (type(item) is not VerifiedResource or type(item.name) is not str or
                item.name not in files or item.name in result):
            raise FileSafetyError("Unexpected or duplicate verified scratch input")
        pin = files[item.name]
        if type(item.data) is not bytes or len(item.data) != pin.size_bytes:
            raise FileSafetyError("Verified scratch input size/type mismatch")
        digest = hashlib.sha256(item.data).hexdigest()
        if item.sha256 != digest or not hmac.compare_digest(digest, pin.sha256):
            raise FileSafetyError("Verified scratch input digest mismatch")
        result[item.name] = item.data
    return result


class OwnedScratch:
    """Live context-managed lease. Not serializable authorization.

    Only open_owned_scratch creates this lease from a trusted parent. A plan
    returned by bind/verify_bound is inert; future supervisor integration
    must use the live held identity and separately prove runtime trust and
    safe consumption of immutable inputs. Never reopen arbitrary paths or
    treat this object as a security permit.
    """

    def __init__(self, api: _Api, parent: int, parent_path: Path,
                 acl: _PrivateAcl) -> None:
        self._api = api
        self._acl = acl
        self._volume = api.inspect(parent, True).volume
        self._nodes: dict[str, _Node] = {}
        self._closed = False
        self._attempted = False
        self._failed = False
        self._read_sealed = False
        self._plan: LaunchPlan | None = None
        self._snapshot: ObservedLiveSnapshot | None = None
        self._output_job: tuple[_Win32, _OwnedHandle] | None = None
        self._output_process: _OwnedHandle | None = None
        self._output_pins: dict[str, tuple[int, str]] = {}
        self._outputs_finalized = False
        self._snapshot_capture_mode = False
        path = parent_path / ("precision-scratch-" + uuid4().hex)
        if len(str(path)) > 240:
            raise FileSafetyError("Owned scratch root exceeds supported path length")
        self._add("", parent, path, True)

    @property
    def root(self) -> Path:
        """Lexical location for inspection/plan construction, not reopen trust."""
        self._require_live()
        return self._nodes[""].path

    def _require_live(self) -> None:
        if self._closed or self._failed:
            raise FileSafetyError("Owned scratch lease is closed or failed")

    def _add(self, name: str, parent: int, path: Path, directory: bool, *, acl: _PrivateAcl | None = None) -> _Node:
        if name in self._nodes:
            raise FileSafetyError("Owned scratch object already registered")
        if len(str(path)) > 240:
            raise FileSafetyError("Owned scratch child exceeds supported path length")
        handle = (acl or self._acl).create_relative(self._api, parent, path, directory, self._volume)
        try:
            info = self._api.inspect(handle, directory)
            node = _Node(path, handle, directory, _identity(info), acl=acl)
            self._nodes[name] = node
            return node
        except BaseException:
            try:
                self._api.delete_owned(handle)
            finally:
                self._api.close_handle(handle)
            raise

    def _child(self, name: str, directory: bool, *, acl: _PrivateAcl | None = None) -> _Node:
        parent, _, child = name.rpartition("/")
        owner = self._nodes[parent]
        if not owner.directory:
            raise FileSafetyError("Scratch parent is not an owned directory")
        path = owner.path / child
        self._check_identity(owner)
        (owner.acl or self._acl).verify(owner.handle)
        return self._add(name, owner.handle, path, directory, acl=acl)

    def _file(self, name: str, data: bytes) -> None:
        node = self._child(name, False)
        self._api.write_exact(node.handle, data)
        self._api.rewind(node.handle)
        if self._api.read_exact(node.handle, len(data)) != data:
            raise FileSafetyError("Owned staged bytes do not match exactly")
        node.size = len(data)
        node.sha256 = hashlib.sha256(data).hexdigest()

    def _check_identity(self, node: _Node, handle: int | None = None) -> None:
        actual = node.handle if handle is None else handle
        if actual is None:
            raise FileSafetyError("Missing held scratch object")
        info = self._api.inspect(actual, node.directory)
        if _identity(info) != node.identity:
            raise FileSafetyError("Owned scratch object identity changed")
        self._api.require_exact_path(actual, node.path)
        self._api.require_default_stream(actual, node.directory)

    def _verify_file_handle(self, node: _Node, handle: int) -> None:
        self._check_identity(node, handle)
        (node.acl or self._acl).verify(handle)
        if self._api.inspect(handle, False).size != node.size:
            raise FileSafetyError("Owned staged file size changed")
        self._api.rewind(handle)
        data = self._api.read_exact(handle, node.size)
        if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), node.sha256):
            raise FileSafetyError("Owned staged file digest changed")
        self._check_identity(node, handle)
        (node.acl or self._acl).verify(handle)

    def _verify(self, *, atomic_final: bool = False, cache_present: bool = False) -> None:
        # Exact before/after directory inventory, not an atomic namespace
        # snapshot. Same-SID insertion remains possible between observations;
        # no unlisted path is read or followed. Staged bytes use held handles.
        expected: dict[str, set[str]] = {"": set()}
        for name, node in self._nodes.items():
            active = node.handle if node.handle is not None else node.bridge
            self._check_identity(node, active)
            (node.acl or self._acl).verify(active)
            if name:
                parent, _, child = name.rpartition("/")
                expected.setdefault(parent, set()).add(child)
            if node.directory:
                expected.setdefault(name, set())
        if atomic_final:
            expected["snapshot-output"] = {"snapshot.blend"}
            expected["extensions/.cache"] = {"compat.dat"} if cache_present else set()
        for name, children in expected.items():
            _check_entries(self._nodes[name].path, children)
        for name, node in self._nodes.items():
            if name in self._output_pins and not self._outputs_finalized:
                self._check_identity(node, node.bridge)
                self._acl.verify(node.bridge)
                continue
            if not node.directory:
                self._verify_file_handle(node, node.handle)
                if node.bridge is not None:
                    self._verify_file_handle(node, node.bridge)
            else:
                self._check_identity(node)
                (node.acl or self._acl).verify(node.handle)
        for name, children in expected.items():
            _check_entries(self._nodes[name].path, children)

    def bind(self, policy: TrustedWorkerPolicy, selected: Fixture,
             observed: ObservedRuntime,
             verified_inputs: tuple[VerifiedResource, ...]) -> LaunchPlan:
        """One-shot stage of exact request + inputs; leaves outputs empty.

        Internally rebuild B2a plan from trusted caller evidence. Candidate
        bytes cannot supply paths/arguments; each B1 input is independently
        rehashed. No actual worker, real payload authorization or result file.
        """
        return self._bind(policy, selected, observed, verified_inputs, None)

    def bind_scalar(self, policy: TrustedWorkerPolicy, selected: Fixture,
                    observed: ObservedRuntime,
                    verified_inputs: tuple[VerifiedResource, ...],
                    snapshot: ObservedLiveSnapshot) -> LaunchPlan:
        """Stage v2 exact independent live bytes at the single fixed path."""
        if type(snapshot) is not ObservedLiveSnapshot:
            raise FileSafetyError("Missing independently observed scalar snapshot")
        return self._bind(policy, selected, observed, verified_inputs, snapshot)

    def _bind(self, policy: TrustedWorkerPolicy, selected: Fixture,
              observed: ObservedRuntime, verified_inputs: tuple[VerifiedResource, ...],
              snapshot: ObservedLiveSnapshot | None) -> LaunchPlan:
        self._require_live()
        if self._attempted:
            raise FileSafetyError("Owned scratch binding is one-shot")
        self._attempted = True
        try:
            self._verify()  # root must be empty before creating known layout
            if snapshot is None:
                plan = build_launch_plan(policy, selected, observed, str(self.root))
            else:
                plan = build_scalar_launch_plan(policy, selected, observed,
                                                str(self.root), snapshot)
                validate_scalar_request(plan.request_bytes, plan, snapshot)
            inputs = _input_bytes(selected, verified_inputs)
            _, directories = _inventory(selected.resources)
            for name in _FIXED_DIRECTORIES:
                self._child(name, True)
            for name in sorted(directories, key=lambda item: (item.count("/"), item)):
                self._child("inputs/" + name, True)
            self._file("request.json", plan.request_bytes)
            if snapshot is not None:
                self._child("extensions", True)
                self._file("inputs/" + SNAPSHOT_NAME, snapshot.data)
                self._snapshot = snapshot
            for name, data in sorted(inputs.items()):
                self._file("inputs/" + name, data)
            self._verify()
            self._plan = plan
            return plan
        except BaseException:
            self._failed = True
            raise

    def verify_bound(self) -> LaunchPlan:
        """Recheck live binding; returned plan still has no launch authority."""
        self._require_live()
        if self._plan is None:
            raise FileSafetyError("Scratch has no bound plan")
        try:
            self._verify()
            if self._snapshot is not None:
                validate_scalar_request(self._plan.request_bytes, self._plan, self._snapshot)
            return self._plan
        except BaseException:
            self._failed = True
            raise

    def _seal_file(self, node: _Node) -> None:
        # A conventional read-only consumer does not share DELETE, so cannot
        # read the original write/delete handle's path. Establish a permissive
        # READ bridge while the exact original writer is still held; its file
        # object identity cannot be recycled even across the sharing change.
        # The bridge alone is not a lock against same-SID writes or rename.
        self._verify_file_handle(node, node.handle)
        bridge = self._api.open(node.path, _READ, 7, _OPEN_EXISTING, _OPEN_REPARSE)
        try:
            self._verify_file_handle(node, bridge)
        except BaseException:
            self._api.close_handle(bridge)
            raise
        node.bridge = bridge
        original = node.handle
        node.handle = None
        self._api.close_handle(original)
        # No consumer runs during this transition. A replacement can occur
        # in the gap; exact original identity and content must match AGAIN
        # after the strict read/share-read lock is held. Never delete a path
        # opened here unless its owned identity has been independently proven.
        strict = self._api.open(node.path, _READ, 1, _OPEN_EXISTING, _OPEN_REPARSE)
        try:
            self._verify_file_handle(node, strict)
        except BaseException:
            self._api.close_handle(strict)
            raise
        node.handle = strict

    def seal_read_inputs(self) -> LaunchPlan:
        """Switch staged request/input files to normal-reader-compatible locks.

        Inert handoff only. The trusted caller must keep this live lease open
        until its independently supervised consumer job is proven empty.
        This is not a worker API, nor a hostile-same-SID namespace guarantee.
        Directory ancestors and an exact original READ bridge remain held;
        the strict READ/share-read handle denies new ordinary writes/deletes.
        """
        self._require_live()
        if self._plan is None or self._read_sealed:
            raise FileSafetyError("Scratch must be bound and read handoff is one-shot")
        try:
            self._verify()
            for node in self._nodes.values():
                if not node.directory:
                    self._seal_file(node)
            self._verify()
            self._read_sealed = True
            return self._plan
        except BaseException:
            self._failed = True
            raise

    def verify_read_locked(self) -> LaunchPlan:
        """Verify a live sealed binding, not a launch or path-reopen permit."""
        self._require_live()
        if not self._read_sealed:
            raise FileSafetyError("Scratch request/inputs are not sealed for reading")
        if any(node.bridge is None or node.handle is None
               for name, node in self._nodes.items()
               if not node.directory and name not in self._output_pins):
            self._failed = True
            raise FileSafetyError("Scratch read-lock or original bridge is missing")
        return self.verify_bound()

    def verify_scalar_plan(self, policy: TrustedWorkerPolicy,
                           observed: ObservedRuntime) -> LaunchPlan:
        """Rebuild sealed v2 plan against independently observed live runtime.

        Retained snapshot bytes are never reopened or supplied by a caller
        during verification. This is a live binding, not execution authority.
        """
        plan = self.verify_read_locked()
        if self._snapshot is None:
            raise FileSafetyError("Missing retained scalar v2 snapshot")
        rebuilt = build_scalar_launch_plan(policy, policy.fixture, observed,
                                           str(self.root), self._snapshot)
        if rebuilt != plan:
            self._failed = True
            raise FileSafetyError("Rebuilt scalar plan differs from sealed binding")
        validate_scalar_request(plan.request_bytes, rebuilt, self._snapshot)
        return rebuilt

    def prepare_outputs(self, api: _Win32, job: _OwnedHandle) -> LaunchPlan:
        """Precreate fixed output files for one trusted in-place writer.

        The trusted supervisor supplies its own live, empty job before attaching
        the child, and must keep it and this lease alive until proven empty.
        This does not authorize launch or certify executable/runtime trust.
        """
        plan = self.verify_read_locked()
        if self._output_job is not None:
            raise FileSafetyError("Scratch output handoff is one-shot")
        if (type(api) is not _Win32 or type(job) is not _OwnedHandle or
                job.api is not api):
            raise FileSafetyError("Missing owned supervisor job")
        account = api.accounting(job)
        if account.active_processes != 0 or account.total_processes != 0:
            raise FileSafetyError("Output job is not fresh")
        self._output_job = (api, job)
        try:
            _, directories = _inventory(plan.outputs)
            for name in sorted(directories, key=lambda item: (item.count("/"), item)):
                self._child("outputs/" + name, True)
            pins = {"result.json": (len(plan.expected_result_bytes),
                                    hashlib.sha256(plan.expected_result_bytes).hexdigest())}
            pins.update({"outputs/" + row.name: (row.size_bytes, row.sha256)
                         for row in plan.outputs})
            for name in sorted(pins):
                self._stage_writable_file(name, pins[name])
            self._verify()
            return plan
        except BaseException:
            self._failed = True
            raise

    def _stage_writable_file(self, name: str, pin: tuple[int, str]) -> None:
        self._file(name, b"")
        node = self._nodes[name]
        self._verify_file_handle(node, node.handle)
        bridge = self._api.open(node.path, _READ, 7, _OPEN_EXISTING, _OPEN_REPARSE)
        try:
            self._verify_file_handle(node, bridge)
        except BaseException:
            self._api.close_handle(bridge)
            raise
        node.bridge = bridge
        original = node.handle
        node.handle = None
        self._api.close_handle(original)
        self._output_pins[name] = pin

    def _seal_atomic_directory(self, node: _Node) -> None:
        """Retain original directory identity while permitting child renames."""
        access = _READ_ATTRIBUTES | _LIST_DIRECTORY | 0x20000  # READ_CONTROL
        flags = _OPEN_REPARSE | _BACKUP_SEMANTICS
        bridge = self._api.open(node.path, access, 7, _OPEN_EXISTING, flags)
        try:
            self._check_identity(node, bridge)
            node.acl.verify(bridge)
        except BaseException:
            self._api.close_handle(bridge)
            raise
        node.bridge = bridge
        original = node.handle
        node.handle = None
        self._api.close_handle(original)
        strict = self._api.open(node.path, access, 3, _OPEN_EXISTING, flags)
        try:
            self._check_identity(node, strict)
            node.acl.verify(strict)
        except BaseException:
            self._api.close_handle(strict)
            raise
        node.handle = strict

    def _close_atomic_directory(self, node: _Node) -> None:
        """Exact held directory only; unknown children make delete fail closed."""
        bridge = node.bridge
        if bridge is None:
            raise FileSafetyError("Missing original atomic directory bridge")
        try:
            with ExitStack() as stack:
                stack.callback(self._api.close_handle, bridge)
                if node.handle is not None:
                    handle = node.handle
                    node.handle = None
                    try:
                        self._check_identity(node, handle)
                        node.acl.verify(handle)
                    finally:
                        self._api.close_handle(handle)
                self._check_identity(node, bridge)
                node.acl.verify(bridge)
                cleanup = self._api.open(node.path, _READ_ATTRIBUTES | _LIST_DIRECTORY |
                                         _DELETE | 0x20000, 3, _OPEN_EXISTING,
                                         _OPEN_REPARSE | _BACKUP_SEMANTICS)
                stack.callback(self._api.close_handle, cleanup)
                self._check_identity(node, cleanup)
                node.acl.verify(cleanup)
                self._api.delete_owned(cleanup)
        finally:
            node.bridge = None

    def prepare_atomic_snapshot_capture(self, api: _Win32, job: _OwnedHandle,
                                        stack: ExitStack) -> None:
        """Fresh trusted generator may atomically rename only its fixed output."""
        self._require_live()
        if self._attempted or self._output_job is not None:
            raise FileSafetyError("Snapshot generator scratch is one-shot")
        if type(api) is not _Win32 or type(job) is not _OwnedHandle or job.api is not api:
            raise FileSafetyError("Missing owned snapshot job")
        account = api.accounting(job)
        if account.active_processes or account.total_processes:
            raise FileSafetyError("Snapshot job is not fresh")
        self._attempted = True
        self._output_job = (api, job)
        self._snapshot_capture_mode = True
        self._atomic_file_acl = _PrivateAcl(stack, layout="atomic_file")
        directory_acl = _PrivateAcl(stack, layout="atomic_directory")
        try:
            self._verify()
            for name in (*_FIXED_DIRECTORIES, "extensions"):
                self._child(name, True)
            self._seal_atomic_directory(self._child("snapshot-output", True, acl=directory_acl))
            self._seal_atomic_directory(self._child("extensions/.cache", True, acl=directory_acl))
            # Exact empty child namespaces, including final and @ absent.
            self._verify()
        except BaseException:
            self._failed = True
            raise

    def _capture_atomic_child(self, name: str, maximum: int) -> tuple[_Node, bytes]:
        """Read only the exact approved final names after trusted job completion."""
        if name not in ("snapshot-output/snapshot.blend", "extensions/.cache/compat.dat"):
            raise FileSafetyError("Unexpected atomic output name")
        parent, _, child = name.rpartition("/")
        directory = self._nodes[parent]
        self._check_identity(directory)
        (directory.acl or self._acl).verify(directory.handle)
        path = directory.path / child
        handle = self._api.open(path, _READ | _DELETE, 1, _OPEN_EXISTING, _OPEN_REPARSE)
        try:
            info = self._api.inspect(handle, False)
            if info.volume != self._volume or not 1 <= info.size <= maximum:
                raise FileSafetyError("Atomic child outside bounded physical inventory")
            node = _Node(path, handle, False, _identity(info), size=info.size,
                         acl=self._atomic_file_acl)
            self._check_identity(node)
            self._atomic_file_acl.verify(handle)
            self._api.rewind(handle)
            value = self._api.read_exact(handle, info.size)
            node.sha256 = hashlib.sha256(value).hexdigest()
            self._verify_file_handle(node, handle)
            return node, value
        except BaseException:
            self._api.close_handle(handle)
            raise

    def finalize_atomic_snapshot_capture(self, stdout: bytes, evidence: ExitEvidence,
                                         source_sha256: str, ownership_sha256: str,
                                         content_sha256: str, limits: WorkerLimits,
                                         audit: list[dict] | None = None
                                         ) -> ObservedLiveSnapshot:
        """Bound atomic output provenance to exact fresh directory + owned job."""
        from .precision_snapshot_receipt import validate_snapshot_receipt
        self._require_live()
        if (not self._snapshot_capture_mode or not hasattr(self, "_atomic_file_acl")
                or self._output_job is None or self._output_process is None
                or self._outputs_finalized):
            raise FileSafetyError("Atomic snapshot capture not pending")
        api, job = self._output_job
        if api.accounting(job).active_processes or not api.is_exited(self._output_process):
            raise FileSafetyError("Owned snapshot writer not completed")
        if type(evidence) is not ExitEvidence or api.code(self._output_process) != evidence.exit_code:
            self._failed = True
            raise FileSafetyError("Snapshot root exit differs from supervisor evidence")
        captured_nodes: dict[str, _Node] = {}
        try:
            account = api.accounting(job)
            job_limits = api.limits(job).basic
            if (account.total_processes != 1 or account.active_processes or
                    account.terminated_processes or evidence.exit_code != 0 or
                    job_limits.flags != _LIMIT_FLAGS or job_limits.active_process_limit != 1):
                raise FileSafetyError("Atomic snapshot owned job/exit/limits differ")
            # Directory names are observed only under held parent identity.
            cache_dir = self._nodes["extensions/.cache"]
            self._check_identity(cache_dir)
            cache_dir.acl.verify(cache_dir.handle)
            cache_names = set(os.listdir(cache_dir.path))
            if cache_names not in (set(), {"compat.dat"}):
                raise FileSafetyError("Unexpected atomic cache inventory")
            cache_present = bool(cache_names)
            self._verify(atomic_final=True, cache_present=cache_present)
            name = "snapshot-output/snapshot.blend"
            node, data = self._capture_atomic_child(name, min(MAX_SNAPSHOT_BYTES, limits.output_bytes))
            captured_nodes[name] = node
            captured = ObservedLiveSnapshot(data)
            cache = None
            if cache_present:
                cache_name = "extensions/.cache/compat.dat"
                cache_node, _ = self._capture_atomic_child(cache_name, 1024)
                captured_nodes[cache_name] = cache_node
                # Opaque hash/length only; never load, retain as input, or deserialize.
                cache = {"size_bytes": cache_node.size, "sha256": cache_node.sha256}
            validate_snapshot_receipt(captured, stdout, evidence, source_sha256,
                                      ownership_sha256, content_sha256, limits)
            self._verify(atomic_final=True, cache_present=cache_present)
            for child in captured_nodes.values():
                self._verify_file_handle(child, child.handle)
            if api.accounting(job).active_processes:
                raise FileSafetyError("Atomic snapshot writer no longer empty")
            # Adopt only these exact successful, sealed, independently observed
            # files for cleanup by retained native handles. No cache reuse.
            self._nodes.update(captured_nodes)
            self._outputs_finalized = True
            self._verify()
            if audit is not None:
                audit.append({"atomic_snapshot": {"size_bytes": node.size, "sha256": node.sha256},
                              "opaque_extension_cache": cache,
                              "exact_final_inventory": True})
            return captured
        except BaseException:
            self._failed = True
            for name, child in captured_nodes.items():
                self._nodes.pop(name, None)
                self._api.close_handle(child.handle)
            raise

    def bind_output_process(self, process: _OwnedHandle) -> None:
        """Bind the trusted supervisor's already attached, still suspended root.

        The existing supervisor verifies the executable image and sets job
        limits before resume. Retain this exact process handle through capture.
        """
        self._require_live()
        if self._output_job is None or self._output_process is not None:
            raise FileSafetyError("Output process binding is not pending")
        api, job = self._output_job
        if type(process) is not _OwnedHandle or process.api is not api:
            raise FileSafetyError("Missing exact owned root process")
        member = wintypes.BOOL()
        api.check(api.in_job(process.value, job.value, ctypes.byref(member)),
                  "Verify output root job membership")
        if (not member.value or api.is_exited(process) or
                api.accounting(job).active_processes != 1 or
                api.limits(job).basic.active_process_limit != 1):
            raise FileSafetyError("Output root is not the sole active owned process")
        if self._snapshot_capture_mode:
            self._verify()
        else:
            self.verify_read_locked()
        if api.limits(job).basic.flags != _LIMIT_FLAGS:
            raise FileSafetyError("Owned job limits changed")
        for name in self._output_pins:
            node = self._nodes[name]
            self._verify_file_handle(node, node.bridge)
        self._output_process = process

    def finalize_outputs(self, evidence: ExitEvidence) -> tuple[ObservedOutput, ...]:
        """Capture exact immutable outputs only after the bound owned job is empty.

        A trusted worker must write the precreated files in place, not replace
        them. Unknown inventory, identity changes and any unsafe exit fail
        closed; no unknown file is adopted. Publication is a separate step.
        """
        self._require_live()
        if (self._output_job is None or self._output_process is None or
                self._outputs_finalized or self._plan is None):
            raise FileSafetyError("Scratch outputs not pending")
        api, job = self._output_job
        account = api.accounting(job)
        # TotalProcesses is not an identity/authorization receipt. This build
        # reports 2 at exit for the one bound root, despite active limit 1.
        # The exact retained root handle, prior membership and actual emptiness
        # are required, plus independent trusted supervisor exit evidence.
        if account.active_processes != 0 or not api.is_exited(self._output_process):
            raise FileSafetyError("Owned writer job/root is not completed")
        if (type(evidence) is not ExitEvidence or
                api.code(self._output_process) != evidence.exit_code):
            self._failed = True
            raise FileSafetyError("Owned root exit code differs from supervisor evidence")
        plan = self._plan
        try:
            if (api.limits(job).basic.flags != _LIMIT_FLAGS or
                    api.limits(job).basic.active_process_limit != 1):
                raise FileSafetyError("Owned job limits changed")
            self.verify_read_locked()
            captured: dict[str, bytes] = {}
            for name, (size, digest) in self._output_pins.items():
                node = self._nodes[name]
                handle = self._api.open(node.path, _READ, 1, _OPEN_EXISTING, _OPEN_REPARSE)
                try:
                    self._check_identity(node, handle)
                    self._acl.verify(handle)
                    if self._api.inspect(handle, False).size != size:
                        raise FileSafetyError("Owned output size does not match exact pin")
                    self._api.rewind(handle)
                    data = self._api.read_exact(handle, size)
                    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), digest):
                        raise FileSafetyError("Owned output digest does not match exact pin")
                    self._check_identity(node, handle)
                    self._acl.verify(handle)
                except BaseException:
                    self._api.close_handle(handle)
                    raise
                node.handle, node.size, node.sha256 = handle, size, digest
                captured[name] = data
            self._outputs_finalized = True
            self._verify()
            if api.accounting(job).active_processes != 0:
                raise FileSafetyError("Owned writer job no longer empty")
            observed = tuple(ObservedOutput(row.name, captured["outputs/" + row.name])
                             for row in plan.outputs)
            if self._snapshot is None:
                validate_result(captured["result.json"], plan, evidence, observed)
            else:
                validate_scalar_result(captured["result.json"], plan, evidence,
                                       observed, self._snapshot)
            return observed
        except BaseException:
            self._failed = True
            raise

    def _close_handoff(self, node: _Node) -> None:
        # Called only by the trusted lease owner after any consumer is empty.
        # A READ lock lacks DELETE rights. Keep the original bridge across the
        # reverse handoff, reopen only this exact staged path, and check the
        # original file identity + immutable bytes before marking for delete.
        # On mismatch, close handles and leave unrelated/uncertain content.
        bridge = node.bridge
        if bridge is None:
            raise FileSafetyError("Missing original read bridge")

        def close_active() -> None:
            if node.handle is not None:
                handle = node.handle
                node.handle = None
                self._api.close_handle(handle)

        try:
            with ExitStack() as stack:
                stack.callback(self._api.close_handle, bridge)
                stack.callback(close_active)
                self._verify_file_handle(node, bridge)
                if node.handle is not None:
                    self._verify_file_handle(node, node.handle)
                    close_active()
                cleanup = self._api.open(node.path, _READ | _DELETE, 1,
                                         _OPEN_EXISTING, _OPEN_REPARSE)
                stack.callback(self._api.close_handle, cleanup)
                self._verify_file_handle(node, cleanup)
                self._api.delete_owned(cleanup)
        finally:
            node.bridge = None

    def close(self) -> None:
        """Delete by verified owned handle only; preserve all unknown entries."""
        if self._closed:
            return
        # If the trusted supervisor violates its empty-job lifetime contract,
        # do not delete any files while a writer may still be running.
        if self._output_job is not None:
            api, job = self._output_job
            try:
                empty = api.accounting(job).active_processes == 0
            except (OSError, RuntimeError):
                empty = False
            if not empty:
                self._closed = True
                for node in reversed(tuple(self._nodes.values())):
                    for handle in (node.handle, node.bridge):
                        if handle is not None:
                            self._api.close_handle(handle)
                self._nodes.clear()
                raise FileSafetyError("Owned writer not verified empty; scratch preserved")
        self._closed = True
        errors = []
        # Reverse insertion order: every created child is handled before its
        # owner. A nonempty owned directory (unknown child) refuses disposal.
        # Never recurse or visit unlisted objects. Reopen only the fixed staged
        # path under its retained bridge, then verify owned identity and bytes.
        for node in reversed(tuple(self._nodes.values())):
            if node.bridge is not None:
                try:
                    if node.directory:
                        self._close_atomic_directory(node)
                    else:
                        self._close_handoff(node)
                except (OSError, RuntimeError) as exc:
                    errors.append(exc)
                continue
            try:
                self._check_identity(node)
                if node.acl is not None and not node.directory:
                    self._verify_file_handle(node, node.handle)
                self._api.delete_owned(node.handle)
            except (OSError, RuntimeError) as exc:
                errors.append(exc)
            finally:
                try:
                    self._api.close_handle(node.handle)
                except OSError as exc:
                    errors.append(exc)
        self._nodes.clear()
        if errors:
            raise FileSafetyError("Owned scratch cleanup incomplete; unknown content preserved") from errors[0]


@contextmanager
def open_owned_scratch(parent: os.PathLike[str] | str) -> Iterator[OwnedScratch]:
    """Atomically create an owner-only root beneath a trusted authorized parent."""
    with ExitStack() as stack:
        api, path = locked_directory(parent, stack)
        parent_handle = api.lock_existing(path, True, stack)
        acl = _PrivateAcl(stack)
        lease = OwnedScratch(api, parent_handle, path, acl)
        try:
            yield lease
        finally:
            lease.close()
