# SPDX-License-Identifier: GPL-3.0-or-later
"""Private fixture resource verification and atomic one-file publication.

No resource is loaded as code, no worker or archive parser is invoked, and no
product export path calls this module. Only local fixed Windows NTFS is
supported. A future adapter must select from load_registry() with the
independent build trust anchor first; dataclass construction is not trust.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
from uuid import uuid4

from .precision_fixture_registry import (
    Fixture, Resource, MAX_RESOURCES, MAX_RESOURCE_BYTES,
    MAX_TOTAL_RESOURCE_BYTES, ManifestError, _digest, _integer, _path,
)
from .precision_win32_io import (
    FileSafetyError, locked_directory, _READ, _WRITE, _DELETE,
    _CREATE_NEW, _NORMAL, _OPEN_REPARSE,
)


@dataclass(frozen=True)
class VerifiedResource:
    """Bytes verified under the opened handle, never a trusted filesystem path."""
    name: str
    sha256: str
    data: bytes


@dataclass(frozen=True)
class PublishedPackage:
    """Identity of the immutable bytes atomically delivered at publication."""
    name: str
    sha256: str
    size_bytes: int


_MAX_DIRECTORIES = 512
_MAX_DEPTH = 16


def _inventory(resources: tuple[Resource, ...]) -> tuple[dict[str, Resource], set[str]]:
    if not isinstance(resources, tuple) or not 1 <= len(resources) <= MAX_RESOURCES:
        raise ManifestError("Invalid resource inventory")
    files: dict[str, Resource] = {}
    directories: set[str] = set()
    for resource in resources:
        if not isinstance(resource, Resource):
            raise ManifestError("Invalid resource inventory entry")
        name = _path(resource.name)
        _integer(resource.size_bytes, MAX_RESOURCE_BYTES)
        _digest(resource.sha256)
        if name in files:
            raise ManifestError("Duplicate resource name")
        files[name] = resource
        parts = name.split("/")
        if len(parts) > _MAX_DEPTH:
            raise ManifestError("Resource directory depth exceeds budget")
        directories.update("/".join(parts[:i]) for i in range(1, len(parts)))
    if len(directories) > _MAX_DIRECTORIES:
        raise ManifestError("Resource directory count exceeds budget")
    if set(files) & directories:
        raise ManifestError("Resource file/directory collision")
    if sum(resource.size_bytes for resource in files.values()) > MAX_TOTAL_RESOURCE_BYTES:
        raise ManifestError("Fixture resource budget exceeded")
    return files, directories


def _expected_children(names: set[str]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {"": set()}
    for name in names:
        parent, _, child = name.rpartition("/")
        result.setdefault(parent, set()).add(child)
    return result


def _check_entries(path: Path, expected: set[str]) -> None:
    # Do not inspect or follow unlisted entries. Stop at the first unexpected
    # entry instead of allocating memory proportional to an arbitrary folder.
    remaining = set(expected)
    with os.scandir(path) as entries:
        for entry in entries:
            if entry.name not in remaining:
                raise FileSafetyError("Installed resource inventory does not match exactly")
            remaining.remove(entry.name)
    if remaining:
        raise FileSafetyError("Installed resource inventory does not match exactly")


def verify_installed_resources(root: os.PathLike[str] | str,
                               fixture: Fixture) -> tuple[VerifiedResource, ...]:
    """Verify the full exact resource inventory and return immutable bytes.

    Locks root ancestry and every declared child before reading. No alternate data stream, symlink,
    junction, reparse point, hardlink, cross-volume resource, extra file/dir,
    or unexpected case is accepted. A second enumeration checks the inventory
    after reads. This does not promise a directory remains unchanged after
    handles close; consumers must use these verified bytes, not reopen paths.
    """
    if not isinstance(fixture, Fixture):
        raise ManifestError("Missing selected fixture")
    files, directories = _inventory(fixture.resources)
    expected = _expected_children(set(files) | directories)
    with ExitStack() as stack:
        api, path = locked_directory(root, stack)
        root_handle = api.lock_existing(path, True, stack)
        volume = api.inspect(root_handle, True).volume
        handles: dict[str, int] = {}
        dir_handles = {"": root_handle}
        sorted_dirs = sorted(directories, key=lambda item: (item.count("/"), item))
        # The root and each ancestor of every file is locked before traversing
        # it. No untrusted path is passed to the OS before this inventory check.
        for directory in ["", *sorted_dirs]:
            target = path.joinpath(*directory.split("/")) if directory else path
            if directory:
                handle = api.lock_existing(target, True, stack)
                dir_handles[directory] = handle
                if api.inspect(handle, True).volume != volume:
                    raise FileSafetyError("Resource directory crosses volume boundary")
            api.require_default_stream(dir_handles[directory], True)
            _check_entries(target, expected[directory])
        for name, resource in sorted(files.items()):
            handle = api.lock_existing(path.joinpath(*name.split("/")), False, stack)
            info = api.inspect(handle, False)
            if info.volume != volume or info.size != resource.size_bytes:
                raise FileSafetyError("Resource size or volume does not match")
            api.require_default_stream(handle, False)
            handles[name] = handle
        result = []
        for name, resource in sorted(files.items()):
            data = api.read_exact(handles[name], resource.size_bytes)
            api.require_default_stream(handles[name], False)
            observed = hashlib.sha256(data).hexdigest()
            if not hmac.compare_digest(observed, resource.sha256):
                raise FileSafetyError("Resource digest does not match")
            result.append(VerifiedResource(name, observed, data))
        for directory in ["", *sorted_dirs]:
            target = path.joinpath(*directory.split("/")) if directory else path
            api.require_default_stream(dir_handles[directory], True)
            _check_entries(target, expected[directory])
        return tuple(result)


def publish_package(parent: os.PathLike[str] | str, name: str,
                    data: bytes) -> PublishedPackage:
    """Write and flush one bounded byte payload, then atomically publish it.

    This deliberately supports a single package file instead of attempting
    atomic publication of a mutable directory tree. Windows no-replace rename
    acts on the exclusively owned temporary file handle. A preexisting or
    racing destination is never replaced. Failure cleans only that owned
    handle, not a path or a directory. After publication, normal filesystem
    ownership applies; no claim of future immutability or crash durability
    of the parent directory is made.
    """
    _path(name)
    if "/" in name:
        raise ManifestError("Package name must be a single portable filename")
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_TOTAL_RESOURCE_BYTES:
        raise ManifestError("Package payload outside byte budget")
    digest = hashlib.sha256(data).hexdigest()
    with ExitStack() as stack:
        api, path = locked_directory(parent, stack)
        # CREATE_NEW and deny sharing. No interval where a temporary file name
        # is trusted without an already-owned handle.
        temporary = path / (".precision-package-" + uuid4().hex + ".tmp")
        handle = api.open(temporary, _READ | _WRITE | _DELETE, 0, _CREATE_NEW,
                          _NORMAL | _OPEN_REPARSE)
        stack.callback(api.close_handle, handle)
        try:
            api.inspect(handle, False)
            api.write_exact(handle, data)
            api.rewind(handle)
            if api.read_exact(handle, len(data)) != data:
                raise FileSafetyError("Written package does not match exact bytes")
            api.require_default_stream(handle, False)
            api.rename_no_replace(handle, path / name)
            api.require_default_stream(handle, False)
        except BaseException:
            # If cleanup itself fails, surface it. Never delete a name which
            # could now identify a file we do not own.
            api.delete_owned(handle)
            raise
    return PublishedPackage(name, digest, len(data))



