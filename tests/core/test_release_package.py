# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts.build_blender_addon import build_addon


class ReleasePackageTests(unittest.TestCase):
    def test_addon_zip_contains_runtime_docs_and_license_only(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "asset_assistant.zip"
            result = build_addon(output)
            self.assertEqual(result, output)
            self.assertTrue(output.is_file())

            with ZipFile(output) as archive:
                names = archive.namelist()

            with ZipFile(output) as archive:
                expected_data={
                    "humanoid_blender/avian_grid_data/registry.json":"a7b47bdbb8a95c865436e90f5d1b7629d568671900b0e9e1d7ea867360ddbfc0",
                    "humanoid_blender/avian_grid_data/profiles/avian-v17-default-source-grid/grid-profile.json":"9078f3452489f8d489811150002d838e2f4ef05cf341d0e9f378d9cba162deb6",
                    "humanoid_blender/avian_grid_data/profiles/avian-v17-lean-torso-source-grid/grid-profile.json":"c73a062a1a975edbeb335bd3d3384989e1fb9ba40a7d68cfcc62ed920e6b1c7e",
                    "humanoid_blender/avian_grid_data/profiles/avian-v2-default-source-grid/grid-profile.json":"f9d931c4133e86277fc7429c9e8be700e26777ad188e0152f266aa02d0bdfee6",
                }
                expected_scripts={
                    "humanoid_blender/avian_grid_runtime/canine_import.gd":"42c86310694f9c649d6c968f61fbfecad16da0f6d7d0da618c1a4fa51e385074",
                    "humanoid_blender/avian_grid_runtime/prepare.gd":"e729da31c2f130a181784da2233f77ae6f8d33bc2154a5f67dc83a47047bc7d6",
                    "humanoid_blender/avian_grid_runtime/project.godot":"87f35cd9fa8bd52d26097c239fdd54a8d48ff5bd4ff02c78a4809174fcd2bb72",
                    "humanoid_blender/avian_grid_runtime/semantic.gd":"82750f1f1ae3c0cad7e467ea442a3b03ed61dbf1afbf69aa145fa8e52655b728",
                }
                for prefix,expected in (("humanoid_blender/avian_grid_data/",expected_data),("humanoid_blender/avian_grid_runtime/",expected_scripts)):
                    self.assertEqual({n for n in names if n.startswith(prefix)},set(expected))
                    self.assertEqual({n:hashlib.sha256(archive.read(n)).hexdigest() for n in expected},expected)
                self.assertFalse(any(n.endswith((".exe",".dll",".glb",".scn",".zip")) for n in names))

            required = {
                "humanoid_blender/__init__.py",
                "humanoid_blender/object_core/__init__.py",
                "humanoid_blender/README.md",
                "humanoid_blender/rigging.md",
                "humanoid_blender/workflow.md",
                "humanoid_blender/animation.md",
                "humanoid_blender/LICENSE",
                "humanoid_blender/NOTICE",
            }
            self.assertTrue(required.issubset(names))
            self.assertTrue(all(name.startswith("humanoid_blender/") for name in names))
            self.assertFalse(any("__pycache__" in name for name in names))
            self.assertFalse(any(name.endswith((".pyc", ".pyo")) for name in names))
            self.assertFalse(any(name.startswith("tests/") for name in names))
            self.assertFalse(any(name.startswith(".github/") for name in names))

    def test_release_zip_is_byte_for_byte_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.zip"
            second = Path(directory) / "second.zip"
            build_addon(first)
            build_addon(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

            with ZipFile(first) as archive:
                infos = archive.infolist()
            self.assertEqual([info.filename for info in infos], sorted(info.filename for info in infos))
            self.assertTrue(all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in infos))
            self.assertTrue(all((info.external_attr >> 16) & 0o777 == 0o644 for info in infos))


if __name__ == "__main__":
    unittest.main()
