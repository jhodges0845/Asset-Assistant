# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
import hashlib
from io import BytesIO
import json
import struct
import unittest
import warnings
import zipfile

from object_core.precision_action_source import observe_stored_action_source
from object_core.precision_fixture_registry import Fixture, FixtureIdentity, ManifestError, Resource
from object_core.precision_package_io import VerifiedResource


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def npy(raw, count=2, dtype="<f4"):
    header = ("{'descr': '" + dtype + "', 'fortran_order': False, 'shape': (" +
              str(count) + ", 2), }").encode("ascii")
    header += b" " * ((64 - (10 + len(header) + 1) % 64) % 64) + b"\n"
    return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header)) + header + raw


class StoredActionSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bones = [f"bone{i}" for i in range(52)]
        cls.index = [{"path": f'pose.bones["{bone}"].{prop}', "index": i, "count": 2}
                     for bone in bones[:44]
                     for prop, count in (("location", 3), ("rotation_quaternion", 4))
                     for i in range(count)]
        cls.content = {key: None for key in (
            "recipe", "object_type", "preset", "scale", "rig_recipe", "generator",
            "counts", "vertices", "polygons", "edges", "uv", "bones", "weights",
            "transforms", "smooth", "bone_collections")}
        cls.content["bone_records"] = [[name] for name in bones]
        cls.content_data = canonical(cls.content)
        cls.raw = {}
        for i in range(len(cls.index)):
            y = i/1024
            for prop, times in (("co", (1., 2.)), ("left", (.9, 1.9)), ("right", (1.1, 2.1))):
                cls.raw[f"{prop}_{i:03d}.npy"] = struct.pack("<4f", times[0], y, times[1], y)
        cls.legacy_sha = sha(b"".join(cls.raw.values()))
        cls.base_npz = cls.zip_arrays(cls.raw)

    @staticmethod
    def zip_arrays(raw, *, malformed=None):
        out = BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            warnings.simplefilter("ignore", UserWarning)
            for name, data in raw.items():
                archive.writestr(name, npy(data) if malformed is None or name not in malformed
                                 else malformed[name])
        return out.getvalue()

    def fixture(self, *, index=None, npz=None, legacy=None, change_ext=None, extra=None):
        index = self.index if index is None else index
        npz = self.base_npz if npz is None else npz
        legacy = self.legacy_sha if legacy is None else legacy
        index_data = canonical(index)
        ext = {"content_sha": sha(self.content_data), "curve_count": 308,
               "curve_storage_sha": legacy, "curves_npz_sha": sha(npz),
               "export_action": "Synthetic Export", "idx_sha": sha(index_data),
               "kind": "synthetic-action", "object_names": ["Root", "Mesh", "Rig"],
               "original_curve_order": [[row["path"], row["index"]] for row in index],
               "scalar_keys": 616, "source_action": "Synthetic Source",
               "source_action_range": [1., 2.], "source_blend_sha": "0"*64,
               "source_verified_prior_live": True}
        if change_ext:
            ext.update(change_ext)
        files = {"content.json": self.content_data, "extraction.json": canonical(ext),
                 "curve_index.json": index_data, "curves.npz": npz}
        if extra:
            files.update(extra)
        rows = tuple(VerifiedResource(n, sha(b), b) for n, b in sorted(files.items()))
        identity = FixtureIdentity("quadruped", "a"*64, sha(self.content_data), "b"*64,
                                   legacy, "godot-build")
        fixture = Fixture("synthetic-action", "scalar64_raw_cubic", identity,
                          "c"*64, "d"*64, tuple(Resource(v.name, v.sha256, len(v.data)) for v in rows))
        return fixture, rows

    def test_exact_source_observation(self):
        fixture, rows = self.fixture()
        measured = observe_stored_action_source(fixture, rows)
        self.assertEqual(measured, observe_stored_action_source(fixture, rows))
        self.assertEqual(measured.channel_count, 308)
        self.assertEqual(measured.scalar_keys, 616)
        self.assertEqual(measured.legacy_storage_sha256, self.legacy_sha)
        self.assertNotEqual(measured.source_sha256, self.legacy_sha)
        source = json.loads(measured.canonical)
        self.assertEqual(source["channels"][0]["path"], self.index[0]["path"])
        self.assertEqual(source["channels"][0]["co_sha256"], sha(self.raw["co_000.npy"]))
        self.assertEqual(source["handle_left_type"], "FREE")

    def test_channel_identity_is_bound_beyond_legacy_byte_digest(self):
        fixture, rows = self.fixture()
        old = observe_stored_action_source(fixture, rows)
        # Move the semantic labels of two scalar channels while keeping every
        # exact raw array byte and legacy digest unchanged.
        changed = [dict(row) for row in self.index]
        changed[0]["index"], changed[1]["index"] = changed[1]["index"], changed[0]["index"]
        a, b = self.fixture(index=changed)
        measured = observe_stored_action_source(a, b)
        self.assertEqual(measured.legacy_storage_sha256, old.legacy_storage_sha256)
        self.assertNotEqual(measured.source_sha256, old.source_sha256)

    def test_backend_resource_and_external_hash_refusal(self):
        fixture, rows = self.fixture()
        for f, r in ((replace(fixture, backend="deterministic_source_law"), rows),
                     (fixture, rows[:-1]), (fixture, rows[:-1] + (rows[0],)),
                     (fixture, (replace(rows[0], data=b"tampered"),) + rows[1:]),
                     (replace(fixture, identity=replace(fixture.identity, source_sha256="e"*64)), rows)):
            with self.subTest(backend=f.backend), self.assertRaises(ManifestError):
                observe_stored_action_source(f, r)

    def test_order_duplicate_channel_wrong_path_and_range(self):
        changed = [dict(row) for row in self.index]
        changed[0]["path"] = 'object.location'
        duplicate = [dict(row) for row in self.index]
        duplicate[0] = dict(duplicate[1])
        order = [[x["path"], x["index"]] for x in self.index]
        order[0], order[1] = order[1], order[0]
        for args in ({"index": changed}, {"index": duplicate},
                     {"change_ext": {"original_curve_order": order}},
                     {"change_ext": {"source_action_range": [0, 2]}}):
            with self.subTest(args=list(args)), self.assertRaises(ManifestError):
                observe_stored_action_source(*self.fixture(**args))

    def test_exact_npy_format_and_member_inventory(self):
        bad_dtype = self.zip_arrays(self.raw, malformed={"co_000.npy": npy(self.raw["co_000.npy"], dtype="|O")})
        wrong_shape = self.zip_arrays(self.raw, malformed={"co_000.npy": npy(self.raw["co_000.npy"], count=3)})
        changed = dict(self.raw)
        changed["../escape.npy"] = changed.pop("co_000.npy")
        for data in (bad_dtype, wrong_shape, self.zip_arrays(changed), self.base_npz+b"trailing"):
            with self.subTest(size=len(data)), self.assertRaises(ManifestError):
                observe_stored_action_source(*self.fixture(npz=data))

    def test_nonfinite_and_unsafe_times_even_with_recomputed_legacy_digest(self):
        for value in (struct.pack("<4f", 1., float("nan"), 2., 0.),
                      struct.pack("<4f", 1., 0., 1.001, 0.)):
            raw = dict(self.raw)
            raw["co_000.npy"] = value
            legacy = sha(b"".join(raw.values()))
            with self.assertRaises(ManifestError):
                observe_stored_action_source(*self.fixture(npz=self.zip_arrays(raw), legacy=legacy))

    def test_legacy_digest_cannot_substitute_for_measured_arrays(self):
        with self.assertRaises(ManifestError):
            observe_stored_action_source(*self.fixture(legacy="0"*64))
        with self.assertRaises(ManifestError):
            observe_stored_action_source(*self.fixture(change_ext={"source_action_range": [float("inf"), 2]}))

    def test_duplicate_json_keys_refused_even_if_hashes_match(self):
        ext = canonical({"kind": "synthetic-action"}).replace(b"}", b',"kind":"synthetic-action"}')
        with self.assertRaises(ManifestError):
            observe_stored_action_source(*self.fixture(extra={"extraction.json": ext}))


if __name__ == "__main__":
    unittest.main()
