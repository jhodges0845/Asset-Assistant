# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic, standard-library tests. No real asset or trust key is bundled."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import unittest

from object_core.precision_fixture_registry import (
    BACKENDS, MAX_PROFILES, MAX_REGISTRY_BYTES, MAX_RESOURCE_BYTES,
    MAX_RESOURCES, MAX_TOTAL_RESOURCE_BYTES, SCHEMA, FixtureIdentity,
    ManifestError, TrustAnchor, load_registry,
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def trust(data):
    # Synthetic tests stand in for a release build's independently pinned digest.
    return TrustAnchor(hashlib.sha256(data).hexdigest())


def example():
    return {
        "schema": SCHEMA,
        "profiles": {
            "synthetic": {
                "backend": "direct_native_skin",
                "identity": {
                    "provider": "synthetic-provider",
                    "recipe_sha256": "a" * 64,
                    "content_sha256": "b" * 64,
                    "ownership_sha256": "c" * 64,
                    "source_sha256": "d" * 64,
                    "engine_build": "test-engine",
                },
                "proof_sha256": "e" * 64,
                "manifest_sha256": "f" * 64,
                "resources": {"runtime/fixture.bin": {
                    "sha256": "0" * 64, "size_bytes": 12,
                }},
            },
        },
    }


class FixtureRegistryTests(unittest.TestCase):
    def setUp(self):
        self.doc = example()
        self.profile = self.doc["profiles"]["synthetic"]

    def load(self):
        data = canonical(self.doc)
        return load_registry(data, trust(data))

    def reject(self, data=None):
        if data is None:
            data = canonical(self.doc)
        with self.assertRaises(ManifestError):
            load_registry(data, trust(data))

    def test_exact_identity_and_immutable_selection(self):
        registry = self.load()
        identity = FixtureIdentity(**self.profile["identity"])
        result = registry.select("synthetic", identity)
        self.assertEqual(result.backend, "direct_native_skin")
        self.assertEqual(result.resources[0].name, "runtime/fixture.bin")
        self.assertEqual(result.resources[0].size_bytes, 12)
        with self.assertRaises(FrozenInstanceError):
            result.profile = "other"
        with self.assertRaises(FrozenInstanceError):
            registry.fixtures = ()
        with self.assertRaises(FrozenInstanceError):
            result.resources[0].size_bytes = 15

    def test_unknown_or_mismatched_identity(self):
        registry = self.load()
        identity = FixtureIdentity(**self.profile["identity"])
        with self.assertRaises(ManifestError):
            registry.select("other", identity)
        with self.assertRaises(ManifestError):
            registry.select("synthetic", None)
        for field in self.profile["identity"]:
            with self.subTest(field=field), self.assertRaises(ManifestError):
                variant = "other" if field in {"provider", "engine_build"} else "0" * 64
                registry.select("synthetic", replace(identity, **{field: variant}))
        with self.assertRaises(ManifestError):
            registry.select("../synthetic", identity)

    def test_trust_must_be_external(self):
        original = canonical(self.doc)
        with self.assertRaises(ManifestError):
            load_registry(original)
        with self.assertRaises(ManifestError):
            load_registry(original, hashlib.sha256(original).hexdigest())
        self.profile["proof_sha256"] = "0" * 64
        with self.assertRaises(ManifestError):
            load_registry(canonical(self.doc), trust(original))
        for invalid in (None, "", "A" * 64, "x" * 64, "0" * 65):
            with self.subTest(invalid=invalid), self.assertRaises(ManifestError):
                TrustAnchor(invalid)

    def test_canonical_and_duplicate_json(self):
        exact = canonical(self.doc)
        for invalid in (exact + b"\n", b" " + exact, b"\xef\xbb\xbf" + exact,
                        json.dumps(self.doc).encode("ascii"),
                        b'{"schema":"a","schema":"b"}',
                        b'{"profiles":{"x":{"backend":"a","backend":"b"}}}',
                        b'{"a":"\xff"}', b'{', b'[' * 2000 + b']' * 2000):
            with self.subTest(invalid=invalid[:40]):
                self.reject(invalid)

    def test_numeric_tokens_and_budget(self):
        for value in (b"NaN", b"Infinity", b"-Infinity", b"1.0",
                      b"1e2", b"9999999999999999"):
            with self.subTest(value=value):
                self.reject(b'{"value":' + value + b'}')
        self.reject(b"x" * (MAX_REGISTRY_BYTES + 1))
        self.reject(b"")
        with self.assertRaises(ManifestError):
            load_registry("not bytes", trust(b"not bytes"))
        for size in (-1, 0, True, MAX_RESOURCE_BYTES + 1):
            with self.subTest(size=size):
                self.profile["resources"]["runtime/fixture.bin"]["size_bytes"] = size
                self.reject()
        self.profile["resources"] = {
            str(i): {"sha256": "0" * 64, "size_bytes": MAX_RESOURCE_BYTES}
            for i in range(MAX_TOTAL_RESOURCE_BYTES // MAX_RESOURCE_BYTES + 1)}
        self.reject()

    def test_schema_and_fields(self):
        for change in ("future-version", "", 1):
            self.doc["schema"] = change
            self.reject()
        self.doc = example()
        self.doc["extra"] = True
        self.reject()
        self.doc = example()
        del self.doc["profiles"]["synthetic"]["manifest_sha256"]
        self.reject()
        self.doc = example()
        self.doc["profiles"]["synthetic"]["identity"]["unexpected"] = True
        self.reject()
        self.doc = example()
        self.doc["profiles"] = []
        self.reject()

    def test_backend_allowlist(self):
        for supported in BACKENDS:
            self.profile["backend"] = supported
            self.assertEqual(self.load().fixtures[0].backend, supported)
        for invalid in ("unknown", "stock", "../backend", None):
            self.profile["backend"] = invalid
            self.reject()

    def test_profile_resource_count_and_collision(self):
        profile = self.profile
        self.doc["profiles"] = {}
        self.reject()
        self.doc["profiles"] = {str(i): profile for i in range(MAX_PROFILES + 1)}
        self.reject()
        self.doc = example()
        profile = self.doc["profiles"]["synthetic"]
        profile["resources"] = {}
        self.reject()
        profile["resources"] = {
            str(i): {"sha256": "0" * 64, "size_bytes": 1}
            for i in range(MAX_RESOURCES + 1)}
        self.reject()
        profile["resources"] = {
            name: {"sha256": "0" * 64, "size_bytes": 1}
            for name in ("a", "a/b")}
        self.reject()
        profile["resources"] = {"a": {"sha256": "0" * 64, "size_bytes": 1,
                                     "unexpected": 1}}
        self.reject()

    def test_portable_resource_names(self):
        value = self.profile["resources"]["runtime/fixture.bin"]
        for name in ("", ".", "..", "/root", "a//b", "a/../b", "a/./b",
                     "a\\b", "\\\\server\\x", "c:/x", "file:stream",
                     "trailing.", "a ", "UPPER", "a/CON", "nul.txt",
                     "lpt1.bin", "com9.txt", "é", "a\x00b",
                     "a" * 97, "/".join(["a" * 90] * 3)):
            with self.subTest(name=name):
                self.profile["resources"] = {name: value}
                self.reject()

    def test_invalid_hash_types_and_identifiers(self):
        for invalid in (None, 1, "A" * 64, "0" * 63, "z" * 64):
            self.profile["proof_sha256"] = invalid
            self.reject()
        self.profile["proof_sha256"] = "0" * 64
        self.profile["identity"]["provider"] = "UPPER"
        self.reject()
        self.doc = example()
        self.doc["profiles"]["synthetic"]["resources"]["runtime/fixture.bin"]["sha256"] = "x"
        self.reject()


if __name__ == "__main__":
    unittest.main()
