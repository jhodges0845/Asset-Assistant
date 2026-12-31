# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned, inert precision-companion fixture selection.

This contract neither loads nor executes resources. A future installed adapter
must supply its reviewed, build-pinned registry digest from trusted code, not
from the candidate registry, asset metadata or user input. No registry is
configured by default. Selection is not shipping or visual qualification.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import re
from typing import Any

SCHEMA = "asset-assistant/precision-fixtures/v1"
MAX_REGISTRY_BYTES = 256 * 1024
MAX_PROFILES = 64
MAX_RESOURCES = 64
MAX_RESOURCE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_RESOURCE_BYTES = 256 * 1024 * 1024
BACKENDS = frozenset({
    "direct_native_skin",
    "scalar64_raw_cubic",
    "deterministic_source_law",
    "avian_source_grid",
})
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}\Z")
_PATH_PART = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}\Z")
_RESERVED = frozenset({"con", "prn", "aux", "nul", "clock$"} |
                      {f"{prefix}{i}" for prefix in ("com", "lpt")
                       for i in range(1, 10)})


class ManifestError(ValueError):
    """Malformed, untrusted or unsupported fixture contract."""


def _digest(value: Any) -> str:
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise ManifestError("Expected a lowercase SHA-256 digest")
    return value


def _token(value: Any) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise ManifestError("Invalid fixture identifier")
    return value


def _fields(value: Any, names: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != names:
        raise ManifestError("Unexpected or missing document fields")
    return value


def _integer(value: Any, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ManifestError("Integer outside document limits")
    return value


def _path(value: Any) -> str:
    # Portable logical resource name, not a filesystem lookup or path check.
    # Installed path resolution, symlinks and races are a later boundary.
    if not isinstance(value, str) or len(value) > 240:
        raise ManifestError("Invalid resource name")
    parts = value.split("/")
    if any(not _PATH_PART.fullmatch(part) or part.endswith(".") or
           part.split(".")[0] in _RESERVED for part in parts):
        raise ManifestError("Resource name is not a portable relative path")
    return value


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError("Duplicate JSON field")
        result[key] = value
    return result


def _reject_number(value: str) -> Any:
    raise ManifestError("Floating-point values are not allowed")


def _bounded_int(value: str) -> int:
    if len(value) > 10:
        raise ManifestError("Integer token too large")
    return int(value)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


@dataclass(frozen=True)
class FixtureIdentity:
    """Observed, independently validated identity; never a caller's assertion.

    Digests bind canonical recipe, full generated asset content, ownership and
    the source export or source-law definition. The trusted adapter must compute
    these from live content in a later stage.
    """
    provider: str
    recipe_sha256: str
    content_sha256: str
    ownership_sha256: str
    source_sha256: str
    engine_build: str

    def __post_init__(self) -> None:
        _token(self.provider)
        _token(self.engine_build)
        for digest in (self.recipe_sha256, self.content_sha256,
                       self.ownership_sha256, self.source_sha256):
            _digest(digest)


@dataclass(frozen=True)
class Resource:
    name: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class Fixture:
    profile: str
    backend: str
    identity: FixtureIdentity
    proof_sha256: str
    manifest_sha256: str
    resources: tuple[Resource, ...]


@dataclass(frozen=True)
class TrustAnchor:
    """Digest supplied by reviewed installed code; no self-trust mechanism."""
    registry_sha256: str

    def __post_init__(self) -> None:
        _digest(self.registry_sha256)


@dataclass(frozen=True)
class FixtureRegistry:
    """Validated immutable data; use load_registry, not direct construction."""
    fixtures: tuple[Fixture, ...]

    def select(self, profile: str, identity: FixtureIdentity) -> Fixture:
        _token(profile)
        if not isinstance(identity, FixtureIdentity):
            raise ManifestError("Missing observed fixture identity")
        for fixture in self.fixtures:
            if fixture.profile == profile:
                if fixture.identity != identity:
                    raise ManifestError("Observed fixture identity does not match")
                return fixture
        raise ManifestError("Unknown fixture profile")


def _resource(name: str, document: Any) -> Resource:
    row = _fields(document, {"sha256", "size_bytes"})
    return Resource(_path(name), _digest(row["sha256"]),
                    _integer(row["size_bytes"], MAX_RESOURCE_BYTES))


def _fixture(profile: str, document: Any) -> Fixture:
    row = _fields(document, {"backend", "identity", "proof_sha256",
                             "manifest_sha256", "resources"})
    backend = _token(row["backend"])
    if backend not in BACKENDS:
        raise ManifestError("Unknown renderer backend")
    identity = _fields(row["identity"], {
        "provider", "recipe_sha256", "content_sha256", "ownership_sha256",
        "source_sha256", "engine_build",
    })
    resources = row["resources"]
    if not isinstance(resources, dict) or not 1 <= len(resources) <= MAX_RESOURCES:
        raise ManifestError("Invalid resource count")
    parsed = tuple(_resource(name, item) for name, item in resources.items())
    if sum(item.size_bytes for item in parsed) > MAX_TOTAL_RESOURCE_BYTES:
        raise ManifestError("Fixture resource budget exceeded")
    # A directory cannot simultaneously be a resource file.
    names = {item.name for item in parsed}
    for name in names:
        parts = name.split("/")
        if any("/".join(parts[:i]) in names for i in range(1, len(parts))):
            raise ManifestError("Resource file/directory collision")
    return Fixture(_token(profile), backend, FixtureIdentity(**identity),
                   _digest(row["proof_sha256"]), _digest(row["manifest_sha256"]),
                   parsed)


def load_registry(data: bytes, anchor: TrustAnchor | None = None) -> FixtureRegistry:
    """Accept exact canonical ASCII JSON only if independently pinned.

    Canonical encoding: sorted keys, compact separators, ASCII escapes, no
    whitespace or trailing newline. Floats and nonfinite constants are
    disallowed; schema v1 requires exact integers and ASCII identifiers/hashes.
    No filesystem, resource loading, settings or execution occurs here.
    """
    if not isinstance(anchor, TrustAnchor):
        raise ManifestError("No trusted precision fixture registry configured")
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_REGISTRY_BYTES:
        raise ManifestError("Registry byte budget exceeded")
    observed = hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(observed, anchor.registry_sha256):
        raise ManifestError("Registry digest does not match trusted build anchor")
    try:
        doc = json.loads(data.decode("ascii"), object_pairs_hook=_unique,
                         parse_float=_reject_number, parse_constant=_reject_number,
                         parse_int=_bounded_int)
        if _canonical(doc) != data:
            raise ManifestError("Registry is not canonically encoded")
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ManifestError("Invalid registry JSON") from exc
    row = _fields(doc, {"schema", "profiles"})
    if row["schema"] != SCHEMA:
        raise ManifestError("Unsupported fixture registry schema")
    profiles = row["profiles"]
    if not isinstance(profiles, dict) or not 1 <= len(profiles) <= MAX_PROFILES:
        raise ManifestError("Invalid fixture profile count")
    return FixtureRegistry(tuple(_fixture(name, fixture)
                                 for name, fixture in profiles.items()))
