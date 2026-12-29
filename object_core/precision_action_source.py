# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only exact stored-Action source observation for the scalar backend.

The expected Fixture must have been selected from an independently trusted
registry and the resources read by its verifier. This module revalidates
those bytes; it never opens resource paths, imports NumPy, extracts an
archive, creates an Action or confers authority. The old raw-array digest is
checked for compatibility only. The new versioned observation also binds
ordered channel identity and the fixed archival storage contract. The NPZ
contains only coordinate and handle arrays; BEZIER, FREE and CONSTANT in the
observation describe expected archive semantics, not independently measured
live FCurve modes. Actual native Action mode readback is a separate test.
Deterministic source-law backends require a separate observer.
"""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import hashlib
import hmac
import json
import math
import re
import struct
import zipfile
import zlib

from .precision_fixture_registry import Fixture, FixtureIdentity, ManifestError, Resource, _digest
from .precision_package_io import VerifiedResource

_NAMES = frozenset({"content.json", "extraction.json", "curve_index.json", "curves.npz"})
_FIELDS = frozenset({
    "content_sha", "curve_count", "curve_storage_sha", "curves_npz_sha",
    "export_action", "idx_sha", "kind", "object_names", "original_curve_order",
    "scalar_keys", "source_action", "source_action_range", "source_blend_sha",
    "source_verified_prior_live",
})
_CONTENT_FIELDS = frozenset({
    "recipe", "object_type", "preset", "scale", "rig_recipe", "generator",
    "counts", "vertices", "polygons", "edges", "uv", "bones", "weights",
    "transforms", "smooth", "bone_collections", "bone_records",
})
_PATH = re.compile(r'pose\.bones\["([a-zA-Z0-9_.-]+)"\]\.(location|rotation_quaternion)\Z')
_MAX_JSON = 64 * 1024
_MAX_NPZ = 64 * 1024 * 1024
_MAX_HEADER = 1024
_MAX_CURVES = 308
_MAX_KEYS = 2048
_PROPS = ("co", "left", "right")


@dataclass(frozen=True)
class StoredActionObservation:
    """Measured source bytes only; not live ownership or export qualification."""

    canonical: bytes
    legacy_storage_sha256: str
    archived_content_sha256: str
    channel_count: int
    scalar_keys: int

    @property
    def source_sha256(self) -> str:
        return hashlib.sha256(self.canonical).hexdigest()


def _need(ok, message: str) -> None:
    if not ok:
        raise ManifestError(message)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(document) -> bytes:
    try:
        return json.dumps(document, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError) as exc:
        raise ManifestError("Invalid finite canonical Action source metadata") from exc


def _unique(rows):
    result = {}
    for key, value in rows:
        _need(key not in result, "Duplicate Action source JSON key")
        result[key] = value
    return result


def _nonfinite(_):
    raise ManifestError("Nonfinite Action source metadata")


def _json(data: bytes):
    _need(type(data) is bytes and 0 < len(data) <= _MAX_JSON, "Action source JSON budget")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ManifestError("Malformed Action source JSON") from exc


def _resources(fixture, resources) -> dict[str, bytes]:
    _need(isinstance(fixture, Fixture) and isinstance(fixture.identity, FixtureIdentity)
          and fixture.backend == "scalar64_raw_cubic", "Expected exact scalar stored-Action fixture")
    _need(isinstance(fixture.resources, tuple) and len(fixture.resources) == len(_NAMES)
          and isinstance(resources, tuple) and len(resources) == len(_NAMES),
          "Unexpected Action source resource inventory")
    expected = {}
    for item in fixture.resources:
        _need(isinstance(item, Resource) and isinstance(item.name, str)
              and item.name in _NAMES and item.name not in expected,
              "Unexpected Action source resource")
        _digest(item.sha256)
        cap = _MAX_NPZ if item.name == "curves.npz" else _MAX_JSON
        _need(type(item.size_bytes) is int and 0 < item.size_bytes <= cap,
              "Action source resource size exceeds budget")
        expected[item.name] = item
    data = {}
    for row in resources:
        _need(isinstance(row, VerifiedResource) and isinstance(row.name, str)
              and row.name in expected and row.name not in data,
              "Unexpected verified Action source resource")
        item = expected[row.name]
        _digest(row.sha256)
        _need(type(row.data) is bytes and len(row.data) == item.size_bytes
              and hmac.compare_digest(row.sha256, item.sha256)
              and hmac.compare_digest(_sha(row.data), item.sha256),
              "Verified Action source bytes differ")
        data[row.name] = row.data
    _need(set(data) == _NAMES, "Incomplete verified Action source inventory")
    return data


def _array(raw: bytes, count: int) -> bytes:
    # Exact observed NPY v1 format: little-endian float32, C order, two columns.
    # Explicit grammar avoids evaluating even literal header code.
    _need(len(raw) >= 10 and raw[:8] == b"\x93NUMPY\x01\x00",
          "Unsupported NPY format")
    header_size = struct.unpack_from("<H", raw, 8)[0]
    _need(0 < header_size <= _MAX_HEADER and (10 + header_size) % 16 == 0
          and len(raw) == 10 + header_size + count * 8,
          "NPY size or header exceeds exact budget")
    header = raw[10:10 + header_size]
    pattern = (rb"\{'descr': '<f4', 'fortran_order': False, 'shape': \("
               + str(count).encode("ascii") + rb", 2\), \}[ ]*\n")
    _need(re.fullmatch(pattern, header) is not None,
          "Unexpected NPY dtype, shape, order or header")
    return raw[10 + header_size:]


def _xy(data: bytes):
    points = list(struct.iter_unpack("<ff", data))
    _need(all(math.isfinite(x) and math.isfinite(y) for x, y in points),
          "Nonfinite Action source key or handle")
    return points


def _check_npz_footer(data: bytes, expected_count: int) -> None:
    _need(22 <= len(data) <= _MAX_NPZ, "NPZ outside exact byte budget")
    sig, disk, cd_disk, count_disk, count, size, offset, comment = struct.unpack(
        "<4s4H2IH", data[-22:])
    _need(sig == b"PK\x05\x06" and disk == cd_disk == comment == 0
          and count_disk == count == expected_count
          and 0 < size <= 1024 * 1024 and offset + size == len(data) - 22,
          "Unexpected NPZ central-directory inventory")


def observe_stored_action_source(fixture: Fixture,
                                 resources: tuple[VerifiedResource, ...]) -> StoredActionObservation:
    """Observe one exact archived scalar Action, not generic live Action validity."""
    data = _resources(fixture, resources)
    ext = _json(data["extraction.json"])
    content = _json(data["content.json"])
    _need(type(ext) is dict and set(ext) == _FIELDS, "Unexpected extraction document")
    if type(content) is dict and set(content) == {"sha", "content", "source_blend_sha256"}:
        _digest(content["source_blend_sha256"])
        _need(content["sha"] == _sha(_canonical(content["content"])), "Archived content wrapper differs")
        content = content["content"]
    _need(type(content) is dict and set(content) == _CONTENT_FIELDS, "Unexpected archived content fields")
    content_sha = _sha(_canonical(content))
    _need(ext["kind"] == fixture.profile and ext["content_sha"] == content_sha == fixture.identity.content_sha256
          and ext["curve_storage_sha"] == fixture.identity.source_sha256
          and ext["idx_sha"] == _sha(data["curve_index.json"])
          and ext["curves_npz_sha"] == _sha(data["curves.npz"]),
          "Archived Action source/content binding differs")
    _digest(ext["source_blend_sha"])
    _need(ext["source_verified_prior_live"] is True and type(ext["curve_count"]) is int
          and ext["curve_count"] == _MAX_CURVES and type(ext["scalar_keys"]) is int
          and 2 * _MAX_CURVES <= ext["scalar_keys"] <= _MAX_CURVES * _MAX_KEYS,
          "Unexpected prior stored-Action inventory")
    names = ext["object_names"]
    _need(type(names) is list and len(names) == 3
          and all(type(n) is str and 0 < len(n) <= 128 for n in names)
          and len(set(names)) == 3, "Unexpected archived object names")
    _need(all(type(ext[n]) is str and 0 < len(ext[n]) <= 128
              for n in ("source_action", "export_action"))
          and ext["source_action"] != ext["export_action"], "Unexpected archived Action names")
    bones = content["bone_records"]
    _need(type(bones) is list and len(bones) == 52
          and all(type(row) is list and row and isinstance(row[0], str) for row in bones),
          "Unexpected archived bone inventory")
    bone_names = {row[0] for row in bones}
    _need(len(bone_names) == 52, "Duplicate archived bone name")
    index = _json(data["curve_index.json"])
    _need(type(index) is list and len(index) == _MAX_CURVES, "Unexpected Action channel inventory")
    order, channel_sets = [], {}
    for row in index:
        _need(type(row) is dict and set(row) == {"path", "index", "count"},
              "Unexpected Action channel fields")
        match = _PATH.fullmatch(row["path"]) if isinstance(row["path"], str) else None
        _need(match and match[1] in bone_names and type(row["index"]) is int
              and 0 <= row["index"] < (3 if match[2] == "location" else 4)
              and type(row["count"]) is int and 2 <= row["count"] <= _MAX_KEYS,
              "Unexpected Action RNA channel or key count")
        key = (row["path"], row["index"])
        _need(key not in order, "Duplicate Action channel")
        order.append(key)
        channel_sets.setdefault(match[1], set()).add((match[2], row["index"]))
    full_set = {("location", i) for i in range(3)} | {("rotation_quaternion", i) for i in range(4)}
    _need(len(channel_sets) == 44 and all(channels == full_set for channels in channel_sets.values())
          and ext["original_curve_order"] == [list(row) for row in order]
          and sum(row["count"] for row in index) == ext["scalar_keys"],
          "Action channel order or coverage differs")

    expected_names = {f"{prop}_{n:03d}.npy" for n in range(len(index)) for prop in _PROPS}
    _check_npz_footer(data["curves.npz"], len(expected_names))
    rolling = hashlib.sha256()
    observed = []
    start, end = math.inf, -math.inf
    try:
        with zipfile.ZipFile(BytesIO(data["curves.npz"])) as archive:
            entries = archive.infolist()
            _need(len(entries) == len(expected_names)
                  and {entry.filename for entry in entries} == expected_names
                  and not archive.comment
                  and all(not entry.is_dir() and not entry.flag_bits and not entry.extra
                          and not entry.comment
                          and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                          and 0 < entry.file_size <= 10 + _MAX_HEADER + _MAX_KEYS * 8
                          for entry in entries), "Unexpected NPZ member inventory or byte budget")
            for n, row in enumerate(index):
                arrays = []
                for prop in _PROPS:
                    raw = _array(archive.read(f"{prop}_{n:03d}.npy"), row["count"])
                    rolling.update(raw)
                    arrays.append(raw)
                co, left, right = map(_xy, arrays)
                _need(all(co[i+1][0] - co[i][0] >= .0151
                          and right[i][0] >= co[i][0]
                          and left[i+1][0] <= co[i+1][0]
                          and right[i][0] <= left[i+1][0] for i in range(len(co)-1)),
                      "Unsafe Action time handles or key spacing")
                start = min(start, co[0][0])
                end = max(end, co[-1][0])
                observed.append({"path": row["path"], "index": row["index"], "count": row["count"],
                                 "co_sha256": _sha(arrays[0]), "left_sha256": _sha(arrays[1]),
                                 "right_sha256": _sha(arrays[2])})
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, struct.error, zlib.error) as exc:
        raise ManifestError("Invalid stored-Action NPZ") from exc
    legacy = rolling.hexdigest()
    _need(legacy == ext["curve_storage_sha"] and start == 1.0
          and ext["source_action_range"] == [start, end], "Stored Action range or legacy raw-byte digest differs")
    document = {
        "schema": "asset-assistant/stored-action-source-observation/v1",
        "source_action": ext["source_action"], "export_action": ext["export_action"],
        "source_frame_range": [start.hex(), end.hex()],
        "scalar_keys": ext["scalar_keys"], "channel_count": len(observed),
        "interpolation": "BEZIER", "handle_left_type": "FREE",
        "handle_right_type": "FREE", "extrapolation": "CONSTANT",
        "channels": observed,
    }
    return StoredActionObservation(_canonical(document), legacy, content_sha, len(observed), ext["scalar_keys"])
