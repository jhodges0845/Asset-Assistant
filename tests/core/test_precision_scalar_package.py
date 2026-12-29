# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import json
from dataclasses import replace
from io import BytesIO
import os
from pathlib import Path
import struct
import tempfile
import unittest
import warnings
import zipfile

from object_core.precision_companion_dispatch import CompanionBackend, PreparedCompanion
from object_core.precision_fixture_registry import Fixture, FixtureIdentity, ManifestError, Resource
from object_core.precision_package_io import VerifiedResource, publish_package
from object_core.precision_scalar_package import (
    INDEX, RUNTIME_NAMES, pack_scalar_companion, read_scalar_companion,
)


class ScalarPackageTests(unittest.TestCase):
    def setUp(self):
        self.rows = tuple(VerifiedResource(name, hashlib.sha256(name.encode()).hexdigest(),
                                           name.encode()) for name in sorted(RUNTIME_NAMES))
        identity = FixtureIdentity("quadruped", "a"*64, "b"*64, "c"*64,
                                   "d"*64, "godot-build")
        self.fixture = Fixture("synthetic-walk", "scalar64_raw_cubic", identity,
                               "e"*64, "f"*64, tuple(
                                   Resource(row.name, row.sha256, len(row.data)) for row in self.rows))
        self.prepared = PreparedCompanion(self.fixture, CompanionBackend.STORED_ACTION, self.rows)
        self.data = pack_scalar_companion(self.prepared)

    def test_deterministic_roundtrip_and_immutable_resources(self):
        self.assertEqual(self.data, pack_scalar_companion(self.prepared))
        actual = read_scalar_companion(self.data, self.fixture)
        self.assertEqual(actual, self.rows)
        self.assertTrue(all(type(row.data) is bytes for row in actual))
        with zipfile.ZipFile(BytesIO(self.data)) as archive:
            self.assertEqual(set(archive.namelist()), RUNTIME_NAMES | {INDEX})
            index = archive.read(INDEX)
            self.assertIn(b'"qualification":"experimental_unqualified"', index)
            self.assertNotIn(b"proof_sha256", index)
            self.assertNotIn(b"manifest_sha256", index)
            self.assertEqual(json.loads(index)["identity"], vars(self.fixture.identity))

    def test_unknown_backend_and_identity_refusal(self):
        unsupported = replace(self.fixture, backend="deterministic_source_law")
        with self.assertRaises(ManifestError):
            read_scalar_companion(self.data, unsupported)
        with self.assertRaises(ManifestError):
            pack_scalar_companion(replace(self.prepared, backend=CompanionBackend.SOURCE_LAW))
        with self.assertRaises(ManifestError):
            read_scalar_companion(self.data, replace(self.fixture, profile="different"))
        for key in ("provider", "recipe_sha256", "source_sha256", "content_sha256",
                    "ownership_sha256", "engine_build"):
            change = "different" if key in ("provider", "engine_build") else "0"*64
            fixture = replace(self.fixture, identity=replace(self.fixture.identity, **{key: change}))
            with self.subTest(field=key), self.assertRaises(ManifestError):
                read_scalar_companion(self.data, fixture)

    def test_resource_missing_extra_duplicate_wrong_size_or_hash(self):
        first = self.fixture.resources[0]
        for rows in (self.fixture.resources[:-1], self.fixture.resources + (first,),
                     self.fixture.resources[:-1] + (replace(first, name="preview.gd"),),
                     (replace(first, size_bytes=0),) + self.fixture.resources[1:],
                     (replace(first, sha256="0"*64),) + self.fixture.resources[1:]):
            with self.subTest(rows=rows), self.assertRaises(ManifestError):
                pack_scalar_companion(replace(self.prepared, fixture=replace(self.fixture, resources=rows)))
        first = self.rows[0]
        for rows in (self.rows[:-1], self.rows[:-1] + (first,),
                     (replace(first, data=b"x" * len(first.data)),) + self.rows[1:],
                     (replace(first, data=b"short"),) + self.rows[1:],
                     (replace(first, sha256="0"*64),) + self.rows[1:]):
            with self.subTest(rows=rows), self.assertRaises(ManifestError):
                pack_scalar_companion(replace(self.prepared, resources=rows))

    def _rewrite(self, change):
        """Synthetic malformed archives with valid ZIP CRCs, not extracted."""
        with zipfile.ZipFile(BytesIO(self.data)) as source:
            entries = [(item, source.read(item)) for item in source.infolist()]
        stream = BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(stream, "w") as dest:
            warnings.simplefilter("ignore", UserWarning)
            for info, raw in change(entries):
                dest.writestr(info, raw)
        return stream.getvalue()

    def test_unknown_directory_traversal_duplicates_and_symlink_metadata(self):
        def rename(entries, name):
            entries[0][0].filename = name
            return entries

        def symlink(entries):
            entries[0][0].external_attr = 0o120777 << 16
            return entries

        for change in (lambda x: x + [x[0]], lambda x: x[:-1],
                       lambda x: rename(x, "../escape"),
                       lambda x: rename(x, "unknown.gd"),
                       lambda x: rename(x, "folder/"), symlink):
            with self.subTest(change=change), self.assertRaises(ManifestError):
                read_scalar_companion(self._rewrite(change), self.fixture)

    def test_compression_index_and_payload_tamper(self):
        def compressed(entries):
            entries[0][0].compress_type = zipfile.ZIP_DEFLATED
            return entries

        def changed_payload(entries):
            info, raw = entries[0]
            entries[0] = (info, b"x" * len(raw))
            return entries

        def changed_index(entries):
            return [(info, raw.replace(b"experimental_unqualified", b"experimental_unqualifieX")
                     if info.filename == INDEX else raw) for info, raw in entries]

        for change in (compressed, changed_payload, changed_index):
            with self.subTest(change=change), self.assertRaises(ManifestError):
                read_scalar_companion(self._rewrite(change), self.fixture)

    def test_footer_corrupted_extra_and_noncanonical_metadata(self):
        modified = bytearray(self.data)
        struct.pack_into("<H", modified, len(modified) - 12, 4000)
        for data in (self.data[:-1], self.data + b"trailing", b"prefix" + self.data,
                     bytes(modified), b"invalid", bytearray(self.data)):
            with self.subTest(data_type=type(data)), self.assertRaises(ManifestError):
                read_scalar_companion(data, self.fixture)

        def different_date(entries):
            entries[0][0].date_time = (2000, 1, 1, 0, 0, 0)
            return entries

        with self.assertRaises(ManifestError):
            read_scalar_companion(self._rewrite(different_date), self.fixture)

    @unittest.skipUnless(os.name == "nt", "Native atomic publication is Windows-only")
    def test_actual_atomic_publication_and_independent_reopen(self):
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="precision-scalar-package-test-", dir=parent) as root:
            base = Path(root).resolve(strict=True)
            self.assertEqual(base.parent, parent)
            self.assertTrue(base.name.startswith("precision-scalar-package-test-"))
            receipt = publish_package(base, "companion.zip", self.data)
            target = base / "companion.zip"
            # Independently reopen our newly owned test file. The decoder trusts
            # only the expected fixture and immutable bytes, not the filename.
            observed = target.read_bytes()
            self.assertEqual(hashlib.sha256(observed).hexdigest(), receipt.sha256)
            self.assertEqual(read_scalar_companion(observed, self.fixture), self.rows)
            with self.assertRaises(OSError):
                publish_package(base, "companion.zip", b"replacement")
            self.assertEqual(target.read_bytes(), self.data)
            self.assertEqual({p.name for p in base.iterdir()}, {"companion.zip"})


if __name__ == "__main__":
    unittest.main()
