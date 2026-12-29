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
)
from .precision_win32_io import FileSafetyError, _Api, locked_directory
from .precision_owned_scratch_win32 import _PrivateAcl


_FIXED_DIRECTORIES = (
    "inputs", "outputs", "temp", "profile", "profile/roaming",
    "profile/local", "config", "scripts", "datafiles",
)


@dataclass
class _Node:
    path: Path
    handle: int
    directory: bool
    identity: tuple[int, int, int]
    size: int = 0
    sha256: str = ""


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
        self._plan: LaunchPlan | None = None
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

    def _add(self, name: str, parent: int, path: Path, directory: bool) -> _Node:
        if name in self._nodes:
            raise FileSafetyError("Owned scratch object already registered")
        if len(str(path)) > 240:
            raise FileSafetyError("Owned scratch child exceeds supported path length")
        handle = self._acl.create_relative(self._api, parent, path, directory, self._volume)
        try:
            info = self._api.inspect(handle, directory)
            node = _Node(path, handle, directory, _identity(info))
            self._nodes[name] = node
            return node
        except BaseException:
            try:
                self._api.delete_owned(handle)
            finally:
                self._api.close_handle(handle)
            raise

    def _child(self, name: str, directory: bool) -> _Node:
        parent, _, child = name.rpartition("/")
        owner = self._nodes[parent]
        if not owner.directory:
            raise FileSafetyError("Scratch parent is not an owned directory")
        path = owner.path / child
        self._check_identity(owner)
        self._acl.verify(owner.handle)
        return self._add(name, owner.handle, path, directory)

    def _file(self, name: str, data: bytes) -> None:
        node = self._child(name, False)
        self._api.write_exact(node.handle, data)
        self._api.rewind(node.handle)
        if self._api.read_exact(node.handle, len(data)) != data:
            raise FileSafetyError("Owned staged bytes do not match exactly")
        node.size = len(data)
        node.sha256 = hashlib.sha256(data).hexdigest()

    def _check_identity(self, node: _Node) -> None:
        info = self._api.inspect(node.handle, node.directory)
        if _identity(info) != node.identity:
            raise FileSafetyError("Owned scratch object identity changed")
        self._api.require_exact_path(node.handle, node.path)
        self._api.require_default_stream(node.handle, node.directory)

    def _verify(self) -> None:
        # Exact before/after directory inventory, not an atomic namespace
        # snapshot. Same-SID insertion remains possible between observations;
        # no unlisted path is read or followed. Staged bytes use held handles.
        expected: dict[str, set[str]] = {"": set()}
        for name, node in self._nodes.items():
            self._check_identity(node)
            self._acl.verify(node.handle)
            if name:
                parent, _, child = name.rpartition("/")
                expected.setdefault(parent, set()).add(child)
            if node.directory:
                expected.setdefault(name, set())
        for name, children in expected.items():
            _check_entries(self._nodes[name].path, children)
        for node in self._nodes.values():
            if not node.directory:
                if self._api.inspect(node.handle, False).size != node.size:
                    raise FileSafetyError("Owned staged file size changed")
                self._api.rewind(node.handle)
                data = self._api.read_exact(node.handle, node.size)
                if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), node.sha256):
                    raise FileSafetyError("Owned staged file digest changed")
            self._check_identity(node)
            self._acl.verify(node.handle)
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
        self._require_live()
        if self._attempted:
            raise FileSafetyError("Owned scratch binding is one-shot")
        self._attempted = True
        try:
            self._verify()  # root must be empty before creating known layout
            plan = build_launch_plan(policy, selected, observed, str(self.root))
            inputs = _input_bytes(selected, verified_inputs)
            _, directories = _inventory(selected.resources)
            for name in _FIXED_DIRECTORIES:
                self._child(name, True)
            for name in sorted(directories, key=lambda item: (item.count("/"), item)):
                self._child("inputs/" + name, True)
            self._file("request.json", plan.request_bytes)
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
            return self._plan
        except BaseException:
            self._failed = True
            raise

    def close(self) -> None:
        """Delete by verified owned handle only; preserve all unknown entries."""
        if self._closed:
            return
        self._closed = True
        errors = []
        # Reverse insertion order: every created child is handled before its
        # owner. A nonempty owned directory (unknown child) refuses disposal.
        # Never rmtree, reopen a path for disposal, or visit unlisted objects.
        for node in reversed(tuple(self._nodes.values())):
            try:
                self._check_identity(node)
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
