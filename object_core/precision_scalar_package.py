# SPDX-License-Identifier: GPL-3.0-or-later
"""Canonical inert scalar-companion resource bundles, not executable projects.

The caller must already have an independently verified exact fixture from a
reviewed installed registry. Neither this archive, its index nor a directly
constructed Fixture grants authority to execute a script. No extraction,
Godot launch or source/renderer qualification occurs here.
"""
from __future__ import annotations

from io import BytesIO
import hashlib
import hmac
import json
import struct
import zipfile

from .precision_companion_dispatch import CompanionBackend, PreparedCompanion
from .precision_fixture_registry import (
    Fixture, FixtureIdentity, ManifestError, MAX_RESOURCE_BYTES, MAX_TOTAL_RESOURCE_BYTES,
    Resource, _digest, _integer, _token,
)
from .precision_package_io import VerifiedResource


INDEX = "package-index.json"
RUNTIME_NAMES = frozenset({
    "candidate.glb",
    "direct-source-timeline.json",
    "direct_evaluator.gd",
    "precision_scalar_skin.gd",
    "expected-balanced-u16.bin",
})
_NAME_ORDER = tuple(sorted(RUNTIME_NAMES | {INDEX}))
_MAX_INDEX_BYTES = 16 * 1024
_MAX_CENTRAL_BYTES = 16 * 1024
# Publication has the same cap, including ZIP headers and index.
MAX_PACKAGE_BYTES = MAX_TOTAL_RESOURCE_BYTES


def _expected(fixture: Fixture) -> dict[str, Resource]:
    if (not isinstance(fixture, Fixture)
            or not isinstance(fixture.identity, FixtureIdentity)
            or fixture.backend != CompanionBackend.STORED_ACTION.value):
        raise ManifestError("Unsupported scalar companion backend")
    _token(fixture.profile)
    _token(fixture.identity.provider)
    _token(fixture.identity.engine_build)
    for digest in (fixture.identity.recipe_sha256, fixture.identity.source_sha256,
                   fixture.identity.content_sha256, fixture.identity.ownership_sha256):
        _digest(digest)
    if not isinstance(fixture.resources, tuple):
        raise ManifestError("Expected exact resource inventory")
    rows = {}
    for item in fixture.resources:
        if (not isinstance(item, Resource) or not isinstance(item.name, str)
                or item.name not in RUNTIME_NAMES or item.name in rows):
            raise ManifestError("Unexpected or duplicate scalar runtime resource")
        _digest(item.sha256)
        _integer(item.size_bytes, MAX_RESOURCE_BYTES)
        rows[item.name] = item
    if set(rows) != RUNTIME_NAMES:
        raise ManifestError("Incomplete scalar runtime resource inventory")
    if sum(row.size_bytes for row in rows.values()) > MAX_PACKAGE_BYTES - 2 * _MAX_INDEX_BYTES:
        raise ManifestError("Scalar bundle resource budget exceeded")
    return rows


def _index(fixture: Fixture, expected: dict[str, Resource]) -> bytes:
    data = {
        "schema": "asset-assistant/scalar-companion-resource-bundle/v1",
        "profile": fixture.profile,
        "backend": fixture.backend,
        "identity": {
            "provider": fixture.identity.provider,
            "recipe_sha256": fixture.identity.recipe_sha256,
            "source_sha256": fixture.identity.source_sha256,
            "content_sha256": fixture.identity.content_sha256,
            "ownership_sha256": fixture.identity.ownership_sha256,
            "engine_build": fixture.identity.engine_build,
        },
        "qualification": "experimental_unqualified",
        "resources": {name: {"sha256": item.sha256, "size_bytes": item.size_bytes}
                      for name, item in expected.items()},
    }
    result = json.dumps(data, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(result) > _MAX_INDEX_BYTES:
        raise ManifestError("Scalar bundle index exceeds budget")
    return result


def _verified(rows: tuple[VerifiedResource, ...],
              expected: dict[str, Resource]) -> dict[str, bytes]:
    if not isinstance(rows, tuple) or len(rows) != len(expected):
        raise ManifestError("Expected exact verified scalar runtime inventory")
    result = {}
    for row in rows:
        if (not isinstance(row, VerifiedResource) or not isinstance(row.name, str)
                or row.name not in expected or row.name in result):
            raise ManifestError("Unexpected or duplicate verified runtime resource")
        item = expected[row.name]
        _digest(row.sha256)
        if (type(row.data) is not bytes or len(row.data) != item.size_bytes
                or not hmac.compare_digest(row.sha256, item.sha256)
                or not hmac.compare_digest(hashlib.sha256(row.data).hexdigest(), item.sha256)):
            raise ManifestError("Scalar runtime bytes do not match trusted inventory")
        result[row.name] = row.data
    return result


def _encode(index: bytes, resources: dict[str, bytes]) -> bytes:
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED,
                         allowZip64=False) as archive:
        for name in _NAME_ORDER:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, index if name == INDEX else resources[name])
    data = stream.getvalue()
    if not 1 <= len(data) <= MAX_PACKAGE_BYTES:
        raise ManifestError("Scalar companion bundle exceeds byte budget")
    return data


def pack_scalar_companion(prepared: PreparedCompanion) -> bytes:
    """Serialize only separately selected exact runtime resources, no proof assets."""
    if (not isinstance(prepared, PreparedCompanion)
            or prepared.backend is not CompanionBackend.STORED_ACTION):
        raise ManifestError("Expected selected scalar companion")
    expected = _expected(prepared.fixture)
    return _encode(_index(prepared.fixture, expected),
                   _verified(prepared.resources, expected))


def _check_footer(data: bytes) -> None:
    # Reject huge/malformed central directories before zipfile allocates
    # members. This canonical format never uses ZIP64, comments or disks.
    if type(data) is not bytes or not 22 <= len(data) <= MAX_PACKAGE_BYTES:
        raise ManifestError("Scalar bundle outside byte budget")
    signature, disk, cd_disk, count_disk, count, size, offset, comment = struct.unpack(
        "<4s4H2IH", data[-22:])
    if (signature != b"PK\x05\x06" or disk or cd_disk or comment
            or count_disk != len(_NAME_ORDER) or count != len(_NAME_ORDER)
            or not 0 < size <= _MAX_CENTRAL_BYTES or offset + size != len(data) - 22):
        raise ManifestError("Scalar bundle has invalid central directory")


def read_scalar_companion(data: bytes, expected_fixture: Fixture) -> tuple[VerifiedResource, ...]:
    """Read inert immutable bytes; the expected fixture is external to the ZIP.

    The independently trusted inventory determines every entry, its size and
    hash. ZIP metadata, paths, hidden additions, appended/prefixed bytes and
    noncanonical encodings are rejected. No arbitrary extraction occurs.
    """
    expected = _expected(expected_fixture)
    index = _index(expected_fixture, expected)
    _check_footer(data)
    resources = []
    try:
        with zipfile.ZipFile(BytesIO(data), "r", allowZip64=False) as archive:
            members = archive.infolist()
            if tuple(info.filename for info in members) != _NAME_ORDER or archive.comment:
                raise ManifestError("Scalar bundle entry inventory differs")
            for info in members:
                size = len(index) if info.filename == INDEX else expected[info.filename].size_bytes
                if (info.is_dir() or info.compress_type != zipfile.ZIP_STORED
                        or info.file_size != size or info.compress_size != size
                        or info.extra or info.comment or info.flag_bits
                        or info.create_system != 3 or info.external_attr != 0o100644 << 16):
                    raise ManifestError("Scalar bundle has noncanonical entry metadata")
                raw = archive.read(info)
                if info.filename == INDEX:
                    if raw != index:
                        raise ManifestError("Scalar bundle index differs from trusted inventory")
                else:
                    resources.append(VerifiedResource(info.filename, hashlib.sha256(raw).hexdigest(), raw))
    except (zipfile.BadZipFile, ValueError, OSError, EOFError, RuntimeError) as exc:
        if isinstance(exc, ManifestError):
            raise
        raise ManifestError("Invalid scalar companion archive") from exc
    rows = tuple(resources)
    verified = _verified(rows, expected)
    # Full canonical reserialization proves there were no hidden/local-header
    # extras, ambiguous ZIP metadata or byte ranges outside the exact payload.
    if _encode(index, verified) != data:
        raise ManifestError("Scalar bundle bytes are not canonical")
    return rows
