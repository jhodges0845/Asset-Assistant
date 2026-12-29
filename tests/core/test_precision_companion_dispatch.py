# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import json
import os
import tempfile
from pathlib import Path
import unittest
from dataclasses import replace
from unittest.mock import patch

from object_core import precision_companion_dispatch as dispatch
from object_core.precision_fixture_registry import FixtureIdentity, ManifestError, TrustAnchor
from object_core.precision_package_io import VerifiedResource


class PrecisionCompanionDispatchTests(unittest.TestCase):
    def setUp(self):
        self.identity = FixtureIdentity("quadruped", "a"*64, "b"*64, "c"*64,
                                        "d"*64, "godot-build")
        self.data = b"synthetic fixture bytes"
        self.digest = hashlib.sha256(self.data).hexdigest()
        identity = vars(self.identity)
        row = {"identity": identity, "proof_sha256": "e"*64,
               "manifest_sha256": "f"*64,
               "resources": {"fixture.bin": {"sha256": self.digest,
                                             "size_bytes": len(self.data)}}}
        profiles = {"walk": dict(row, backend="scalar64_raw_cubic"),
                    "law": dict(row, backend="deterministic_source_law"),
                    "skin": dict(row, backend="direct_native_skin")}
        data = json.dumps({"schema": "asset-assistant/precision-fixtures/v1",
                           "profiles": profiles}, sort_keys=True,
                          separators=(",", ":")).encode("ascii")
        self.binding = dispatch._InstalledBinding(
            data, TrustAnchor(hashlib.sha256(data).hexdigest()),
            Path("synthetic-installed"), frozenset(dispatch.CompanionBackend))
        self.resource = VerifiedResource("fixture.bin", self.digest, self.data)

    def test_inactive_no_resource_or_runtime_access(self):
        with patch.object(dispatch, "verify_installed_resources") as verify:
            with self.assertRaisesRegex(ManifestError, "unavailable"):
                dispatch.prepare_experimental_companion(
                    "walk", self.identity, dispatch.CompanionBackend.STORED_ACTION)
            verify.assert_not_called()

    def test_exact_routes_are_distinct(self):
        for profile, backend in (("walk", dispatch.CompanionBackend.STORED_ACTION),
                                 ("law", dispatch.CompanionBackend.SOURCE_LAW),
                                 ("skin", dispatch.CompanionBackend.DIRECT_NATIVE)):
            with self.subTest(profile=profile), patch.object(
                    dispatch, "verify_installed_resources",
                    return_value=(self.resource,)) as verify:
                result = dispatch._prepare(self.binding, profile, self.identity, backend)
                self.assertEqual(result.backend, backend)
                self.assertEqual(result.fixture.profile, profile)
                self.assertEqual(result.resources, (self.resource,))
                verify.assert_called_once_with(self.binding.resource_root / profile,
                                               result.fixture)

    def test_unknown_or_wrong_backend_never_consumes_resources(self):
        with patch.object(dispatch, "verify_installed_resources") as verify:
            for profile, backend in (("unknown", dispatch.CompanionBackend.STORED_ACTION),
                                     ("walk", dispatch.CompanionBackend.SOURCE_LAW),
                                     ("law", dispatch.CompanionBackend.STORED_ACTION),
                                     ("walk", "scalar64_raw_cubic")):
                with self.subTest(profile=profile, backend=backend):
                    with self.assertRaises(ManifestError):
                        dispatch._prepare(self.binding, profile, self.identity, backend)
            verify.assert_not_called()

    def test_edited_asset_identity_refused(self):
        with patch.object(dispatch, "verify_installed_resources") as verify:
            for key in ("provider", "recipe_sha256", "content_sha256", "ownership_sha256",
                        "source_sha256", "engine_build"):
                new = "edited" if key in ("provider", "engine_build") else "0"*64
                with self.subTest(field=key), self.assertRaises(ManifestError):
                    dispatch._prepare(self.binding, "walk", replace(self.identity, **{key: new}),
                                      dispatch.CompanionBackend.STORED_ACTION)
            verify.assert_not_called()

    def test_anchor_and_unavailable_backend_refusal(self):
        with patch.object(dispatch, "verify_installed_resources") as verify:
            for binding in (replace(self.binding, registry=self.binding.registry+b" "),
                            replace(self.binding, enabled_backends=frozenset())):
                with self.assertRaises(ManifestError):
                    dispatch._prepare(binding, "walk", self.identity,
                                      dispatch.CompanionBackend.STORED_ACTION)
            verify.assert_not_called()

    def test_bad_resource_inventory_or_bytes_refused(self):
        for rows in ((), (self.resource, self.resource),
                     (replace(self.resource, name="wrong.bin"),),
                     (replace(self.resource, data=b"wrong"),),
                     (replace(self.resource, data=b"x"*len(self.data)),),
                     (replace(self.resource, sha256="0"*64),),
                     (replace(self.resource, data=bytearray(self.data)),)):
            with self.subTest(rows=rows), patch.object(
                    dispatch, "verify_installed_resources", return_value=rows):
                with self.assertRaises(ManifestError):
                    dispatch._prepare(self.binding, "walk", self.identity,
                                      dispatch.CompanionBackend.STORED_ACTION)

    @unittest.skipUnless(os.name == "nt", "Native resource verification is Windows-only")
    def test_real_installed_bytes_and_tampered_file(self):
        # New synthetic fixture root only; the verifier returns immutable
        # bytes, so no backend can accidentally reopen an unchecked path.
        parent = Path(tempfile.gettempdir()).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="precision-dispatch-test-", dir=parent) as root:
            base = Path(root).resolve(strict=True)
            self.assertEqual(base.parent, parent)
            self.assertTrue(base.name.startswith("precision-dispatch-test-"))
            folder = base / "walk"
            folder.mkdir()
            source = folder / "fixture.bin"
            source.write_bytes(self.data)
            binding = replace(self.binding, resource_root=base)
            with patch.object(dispatch, "_INSTALLED_BINDING", binding):
                result = dispatch.prepare_experimental_companion(
                    "walk", self.identity, dispatch.CompanionBackend.STORED_ACTION)
                self.assertEqual(result.resources, (self.resource,))
                source.write_bytes(b"x" * len(self.data))
                from object_core.precision_win32_io import FileSafetyError
                with self.assertRaises(FileSafetyError):
                    dispatch.prepare_experimental_companion(
                        "walk", self.identity, dispatch.CompanionBackend.STORED_ACTION)
                self.assertEqual(result.resources, (self.resource,))


if __name__ == "__main__":
    unittest.main()
