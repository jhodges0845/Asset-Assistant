# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression: changing Box topology through Model JSON must preserve a single artist material."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


@unittest.skipIf(bpy is None, "requires Blender; use scripts/test_blender.py")
class StaticBoxMaterialModifyTests(unittest.TestCase):
    def setUp(self):
        import blender_adapter as addon
        self.addon = addon
        self.previous_scene = bpy.context.window.scene
        self.before = {k: set(getattr(bpy.data, k)) for k in ("objects", "meshes", "collections", "materials")}
        self.scene = bpy.data.scenes.new("StaticBoxMaterialModify")
        bpy.context.window.scene = self.scene
        addon.register()
        self.temp = TemporaryDirectory()
        settings = self.scene.humanoid_settings
        settings.object_type = "box"
        settings.box_width_cm, settings.box_depth_cm, settings.box_height_cm = 150, 100, 60
        settings.box_rock_shape = 0
        settings.output_target = "GODOT"
        settings.asset_use = "STATIC"
        self.assertEqual({"FINISHED"}, bpy.ops.humanoid.generate_blockout())
        self.root = settings.target
        self.assertEqual({"FINISHED"}, bpy.ops.humanoid.prepare_materials())

    def tearDown(self):
        try:
            self.addon.unregister()
        finally:
            bpy.context.window.scene = self.previous_scene
            bpy.data.scenes.remove(self.scene)
            for obj in tuple(set(bpy.data.objects) - self.before["objects"]):
                bpy.data.objects.remove(obj, do_unlink=True)
            for name in ("meshes", "collections", "materials"):
                collection = getattr(bpy.data, name)
                for item in tuple(set(collection) - self.before[name]):
                    if item.users == 0:
                        collection.remove(item)
            self.temp.cleanup()

    def source(self):
        meshes = [child for child in self.root.children if child.type == "MESH"]
        self.assertEqual(1, len(meshes))
        return meshes[0]

    def request_rock(self):
        from blender_adapter.lod import _signature
        before = _signature(self.source())
        context = Path(self.temp.name) / "context.json"
        request = Path(self.temp.name) / "change.json"
        self.assertEqual({"FINISHED"}, bpy.ops.asset_assistant.modify_export_inspection(filepath=str(context)))
        example = json.loads(context.read_text())["return_schema_example"]
        self.assertEqual({"rock_shape": .9}, example["parameter_changes"])
        request.write_text(json.dumps(example))
        self.assertEqual({"FINISHED"}, bpy.ops.asset_assistant.modify_import_request(filepath=str(request)))
        self.assertEqual(before, _signature(self.source()))
        return before

    def test_material_bearing_box_json_rock_retains_artist_datablock(self):
        from blender_adapter.lod import _triangles
        from blender_adapter.modification import inspect_generated_asset
        material = self.source().material_slots[0].material
        material.name = "Artist Owned Stone Material"
        shader = material.node_tree.nodes.get("Principled BSDF")
        shader.inputs["Base Color"].default_value = (.25, .42, .61, 1)
        shader.inputs["Roughness"].default_value = .73
        pointer, tree = material.as_pointer(), material.node_tree.as_pointer()
        shader_values = (tuple(shader.inputs["Base Color"].default_value), shader.inputs["Roughness"].default_value)
        self.request_rock()
        self.assertEqual({"FINISHED"}, bpy.ops.asset_assistant.modify_apply_imported())
        mesh = self.source()
        self.assertEqual(768, _triangles(mesh.data))
        self.assertEqual(1, len(mesh.material_slots))
        self.assertEqual("DATA", mesh.material_slots[0].link)
        self.assertEqual(pointer, mesh.material_slots[0].material.as_pointer())
        self.assertEqual(tree, material.node_tree.as_pointer())
        self.assertTrue(all(face.material_index == 0 for face in mesh.data.polygons))
        self.assertEqual(shader_values, (tuple(shader.inputs["Base Color"].default_value), shader.inputs["Roughness"].default_value))
        snapshot = inspect_generated_asset(self.root)
        self.assertTrue(snapshot.has_materials)
        self.assertFalse(snapshot.owns_materials)

    def test_per_face_artist_assignment_refused_without_mutation(self):
        from blender_adapter.lod import _signature, _triangles
        obj = self.source()
        obj.data.materials.append(bpy.data.materials.new("Second Artist Material"))
        obj.data.polygons[0].material_index = 1
        signature = self.request_rock()
        def state():
            mesh = self.source()
            return (mesh.as_pointer(), mesh.data.as_pointer(),
                    tuple(s.material.as_pointer() for s in mesh.material_slots),
                    tuple(f.material_index for f in mesh.data.polygons),
                    tuple(sorted(x.as_pointer() for x in bpy.data.objects)),
                    tuple(sorted(x.as_pointer() for x in bpy.data.materials)),
                    self.root["rock_shape"])
        before = state()
        with self.assertRaisesRegex(RuntimeError, "one uniformly assigned data material"):
            bpy.ops.asset_assistant.modify_apply_imported()
        self.assertEqual(before, state())
        self.assertEqual(signature, _signature(self.source()))
        self.assertEqual(12, _triangles(self.source().data))


if __name__ == "__main__":
    unittest.main()
