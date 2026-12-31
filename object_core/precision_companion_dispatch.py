# SPDX-License-Identifier: GPL-3.0-or-later
"""Separate opt-in precision companion selection; not an ordinary export route.

The installed binding remains absent until a reviewed registry and complete
backend implementation can be shipped. A prepared request does not confer
authority to execute a worker. Never accept registry, handler or runtime
authority from scene metadata, UI input, or a candidate package.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import hmac
from pathlib import Path

from .precision_fixture_registry import (
    Fixture, FixtureIdentity, ManifestError, TrustAnchor, load_registry,
)
from .precision_package_io import VerifiedResource, verify_installed_resources


class CompanionBackend(str, Enum):
    """Exact backend names from the versioned registry, not fallback choices."""

    DIRECT_NATIVE = "direct_native_skin"
    STORED_ACTION = "scalar64_raw_cubic"
    SOURCE_LAW = "deterministic_source_law"
    AVIAN_SOURCE_GRID = "avian_source_grid"


@dataclass(frozen=True)
class PreparedCompanion:
    """Validated immutable inputs for one explicitly selected backend.

    Identity must be observed by the trusted asset adapter before calling
    selection. Neither this dataclass nor an observed identity alone is a
    security capability or evidence of release qualification.
    """

    fixture: Fixture
    backend: CompanionBackend
    resources: tuple[VerifiedResource, ...]


@dataclass(frozen=True)
class _InstalledBinding:
    # A future reviewed installer binds exact registry bytes and resources to
    # the build. No scene or caller-supplied authority is accepted here.
    registry: bytes
    anchor: TrustAnchor
    resource_root: Path
    enabled_backends: frozenset[CompanionBackend]


_INSTALLED_BINDING: _InstalledBinding | None = None


def _prepare(binding: _InstalledBinding, profile: str,
             identity: FixtureIdentity, backend: CompanionBackend) -> PreparedCompanion:
    if not isinstance(backend, CompanionBackend):
        raise ManifestError("An explicit precision backend is required")
    fixture = load_registry(binding.registry, binding.anchor).select(profile, identity)
    if fixture.backend != backend.value:
        raise ManifestError("Selected precision backend does not match the fixture")
    if backend not in binding.enabled_backends:
        raise ManifestError("Selected precision backend is unavailable")
    # Profile comes from the verified registry (a portable token). The native
    # verifier inspects exact inventory, identities, bytes and root ancestry;
    # no resource path is returned to the future consumer.
    resources = verify_installed_resources(binding.resource_root / fixture.profile, fixture)
    expected = {item.name: item for item in fixture.resources}
    if len(resources) != len(expected):
        raise ManifestError("Verified precision resource inventory does not match")
    seen = set()
    for resource in resources:
        item = expected.get(resource.name)
        if item is None or resource.name in seen or type(resource.data) is not bytes:
            raise ManifestError("Invalid verified precision resource")
        seen.add(resource.name)
        observed = hashlib.sha256(resource.data).hexdigest()
        if (len(resource.data) != item.size_bytes
                or not hmac.compare_digest(resource.sha256, item.sha256)
                or not hmac.compare_digest(observed, item.sha256)):
            raise ManifestError("Verified precision resource digest or size does not match")
    return PreparedCompanion(fixture, backend, resources)


def prepare_experimental_companion(profile: str, identity: FixtureIdentity,
                                   backend: CompanionBackend) -> PreparedCompanion:
    """Prepare only the explicit exact profile; never run or fall back.

    The product adapter must independently measure live recipe, generated
    content, ownership, selected action/source law and engine build. This API
    is currently deliberately unavailable in released installations.
    """
    binding = _INSTALLED_BINDING
    if binding is None:
        raise ManifestError("Experimental precision companion is unavailable")
    return _prepare(binding, profile, identity, backend)
