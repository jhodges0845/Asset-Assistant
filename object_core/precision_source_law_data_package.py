# SPDX-License-Identifier: GPL-3.0-or-later
"""Inert exact data-only deterministic source-law transport.

A reviewed, independently verified fixture is required. Neither a fixture
object, index, manifest nor archive grants authority to execute anything.
The build-owned target controller and elementary evaluator are NOT archive
resources; their installation, hash and semantic validation are separate.
This module never interprets source laws, opens paths or runs code.
"""
from __future__ import annotations

import hashlib
import hmac
from io import BytesIO
import json
import struct
import zipfile

from .precision_companion_dispatch import CompanionBackend, PreparedCompanion
from .precision_fixture_registry import (
    Fixture, FixtureIdentity, ManifestError, Resource, MAX_RESOURCE_BYTES,
    MAX_TOTAL_RESOURCE_BYTES, _digest, _integer, _token,
)
from .precision_package_io import VerifiedResource

_SCHEMA = "asset-assistant/source-law-data-bundle/v1"
_INDEX = "package-index.json"
_MANIFEST = "source-law-manifest.json"
DATA_NAMES = frozenset({
    "authored-source.json",
    "compiled-expression-graphs.json",
    "geometry.f64",
    "topology.json",
    _MANIFEST,
})
_NAMES = tuple(sorted(DATA_NAMES | {_INDEX}))
_MAX_INDEX = 16 * 1024
_MAX_CENTRAL = 16 * 1024
_MAX_BYTES = MAX_TOTAL_RESOURCE_BYTES


def _expected(fixture: Fixture) -> dict[str, Resource]:
    if (not isinstance(fixture, Fixture)
            or not isinstance(fixture.identity, FixtureIdentity)
            or fixture.backend != CompanionBackend.SOURCE_LAW.value):
        raise ManifestError("Unsupported source-law data backend")
    _token(fixture.profile)
    _token(fixture.identity.provider)
    _token(fixture.identity.engine_build)
    for digest in (fixture.identity.recipe_sha256, fixture.identity.content_sha256,
                   fixture.identity.ownership_sha256, fixture.identity.source_sha256,
                   fixture.manifest_sha256, fixture.proof_sha256):
        _digest(digest)
    if not isinstance(fixture.resources, tuple):
        raise ManifestError("Expected exact source-law data inventory")
    expected: dict[str, Resource] = {}
    for resource in fixture.resources:
        if (not isinstance(resource, Resource) or not isinstance(resource.name, str)
                or resource.name not in DATA_NAMES
                or resource.name in expected):
            raise ManifestError("Unexpected or duplicate source-law resource")
        _digest(resource.sha256)
        _integer(resource.size_bytes, MAX_RESOURCE_BYTES)
        expected[resource.name] = resource
    if set(expected) != DATA_NAMES:
        raise ManifestError("Incomplete source-law data inventory")
    if not hmac.compare_digest(expected[_MANIFEST].sha256, fixture.manifest_sha256):
        raise ManifestError("Runtime manifest does not match expected fixture")
    if sum(x.size_bytes for x in expected.values()) > _MAX_BYTES - 2 * _MAX_INDEX:
        raise ManifestError("Source-law data budget exceeded")
    return expected


def _index(fixture: Fixture, resources: dict[str, Resource]) -> bytes:
    identity = fixture.identity
    data = {
        "schema": _SCHEMA,
        "backend": fixture.backend,
        "profile": fixture.profile,
        "qualification": "experimental_unqualified",
        "identity": {
            "provider": identity.provider, "recipe_sha256": identity.recipe_sha256,
            "content_sha256": identity.content_sha256,
            "ownership_sha256": identity.ownership_sha256,
            "source_sha256": identity.source_sha256,
            "engine_build": identity.engine_build,
        },
        "resources": {name: {"sha256": resource.sha256, "size_bytes": resource.size_bytes}
                      for name, resource in resources.items()},
    }
    result = json.dumps(data, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=True, allow_nan=False).encode("ascii")
    if len(result) > _MAX_INDEX:
        raise ManifestError("Source-law index outside budget")
    return result


def _verify(rows: tuple[VerifiedResource, ...],
            expected: dict[str, Resource]) -> dict[str, bytes]:
    if not isinstance(rows, tuple) or len(rows) != len(expected):
        raise ManifestError("Expected verified source-law data resources")
    values: dict[str, bytes] = {}
    for row in rows:
        if (not isinstance(row, VerifiedResource) or not isinstance(row.name, str)
                or row.name not in expected
                or row.name in values):
            raise ManifestError("Unexpected or duplicate verified data resource")
        resource = expected[row.name]
        _digest(row.sha256)
        if (type(row.data) is not bytes or len(row.data) != resource.size_bytes
                or not hmac.compare_digest(row.sha256, resource.sha256)
                or not hmac.compare_digest(hashlib.sha256(row.data).hexdigest(), resource.sha256)):
            raise ManifestError("Source-law data resource digest or size differs")
        values[row.name] = row.data
    return values


def _encode(index: bytes, resources: dict[str, bytes]) -> bytes:
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_STORED,
                         allowZip64=False) as archive:
        for name in _NAMES:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, index if name == _INDEX else resources[name])
    result = stream.getvalue()
    if not 1 <= len(result) <= _MAX_BYTES:
        raise ManifestError("Source-law data bundle exceeds byte budget")
    return result


def pack_source_law_data(prepared: PreparedCompanion) -> bytes:
    """Pack only the fixed data inventory from an external trusted selection."""
    if (not isinstance(prepared, PreparedCompanion)
            or prepared.backend is not CompanionBackend.SOURCE_LAW):
        raise ManifestError("Expected selected source-law data")
    expected = _expected(prepared.fixture)
    return _encode(_index(prepared.fixture, expected), _verify(prepared.resources, expected))


def _check_footer(data: bytes) -> None:
    if type(data) is not bytes or not 22 <= len(data) <= _MAX_BYTES:
        raise ManifestError("Source-law data bundle outside byte budget")
    signature, disk, cd_disk, count_disk, count, size, offset, comment = struct.unpack(
        "<4s4H2IH", data[-22:])
    if (signature != b"PK\x05\x06" or disk or cd_disk or comment
            or count_disk != len(_NAMES) or count != len(_NAMES)
            or not 0 < size <= _MAX_CENTRAL or offset + size != len(data) - 22):
        raise ManifestError("Invalid source-law central directory")


def read_source_law_data(data: bytes, expected_fixture: Fixture) -> tuple[VerifiedResource, ...]:
    """Return immutable bytes only, never interpret or extract archive entries."""
    expected = _expected(expected_fixture)
    index = _index(expected_fixture, expected)
    _check_footer(data)
    rows = []
    try:
        with zipfile.ZipFile(BytesIO(data), "r", allowZip64=False) as archive:
            infos = archive.infolist()
            if tuple(info.filename for info in infos) != _NAMES or archive.comment:
                raise ManifestError("Source-law data inventory differs")
            for info in infos:
                size = len(index) if info.filename == _INDEX else expected[info.filename].size_bytes
                if (info.is_dir() or info.compress_type != zipfile.ZIP_STORED
                        or info.file_size != size or info.compress_size != size
                        or info.extra or info.flag_bits or info.comment
                        or info.create_system != 3 or info.external_attr != 0o100644 << 16):
                    raise ManifestError("Noncanonical source-law entry metadata")
                value = archive.read(info)
                if info.filename == _INDEX:
                    if value != index:
                        raise ManifestError("Source-law index differs from expected fixture")
                else:
                    rows.append(VerifiedResource(info.filename, hashlib.sha256(value).hexdigest(), value))
    except (zipfile.BadZipFile, ValueError, OSError, EOFError, RuntimeError) as exc:
        if isinstance(exc, ManifestError):
            raise
        raise ManifestError("Invalid source-law data archive") from exc
    result = tuple(rows)
    if _encode(index, _verify(result, expected)) != data:
        raise ManifestError("Source-law data bundle bytes are not canonical")
    return result


