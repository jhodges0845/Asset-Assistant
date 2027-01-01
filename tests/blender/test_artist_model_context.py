# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


@unittest.skipIf(bpy is None, "requires Blender")
class ArtistModelContextTests(unittest.TestCase):
    def test_adopted_context_is_measured_and_not_executable(self):
        import blender_adapter as addon
        from blender_adapter.components import attach_rigid_component
        from blender_adapter.core import (AttachmentMode, ComponentBehavior, ComponentKind,
                                          ComponentRecord, RigBinding, ring_mesh)
        from blender_adapter.artist_model_context import build_artist_model_context
        previous = bpy.context.window.scene
        scene = bpy.data.scenes.new("ArtistContextTest")
        bpy.context.window.scene = scene
        registered = not hasattr(bpy.types.Scene, 'humanoid_settings')
        if registered:
            addon.register()
        try:
            group = "artist-context-test"
            root = bpy.data.objects.new("Artist", None)
            scene.collection.objects.link(root)
            root["asset_assistant_import_group"] = group
            root["asset_assistant_import_root"] = True
            root["asset_assistant_external_asset"] = True
            root["asset_assistant_source"] = "ADOPTED"
            root["asset_assistant_asset_id"] = "artist-context-test-id"
            root["asset_assistant_external_capability"] = "RIGGED"
            root["coordinate_scale"] = .01
            root.location = (3, 2, 1)
            mesh_data = bpy.data.meshes.new("ArtistBody")
            mesh_data.from_pydata([(-1,-2,0),(1,-2,0),(1,2,1),(-1,2,1)],[],[(0,1,2,3)])
            mesh = bpy.data.objects.new("ArtistBody",mesh_data)
            scene.collection.objects.link(mesh)
            mesh.parent = root
            mesh["asset_assistant_import_group"] = group
            rig = bpy.data.objects.new("ArtistRig",bpy.data.armatures.new("ArtistArmature"))
            scene.collection.objects.link(rig)
            rig.parent = root
            rig["asset_assistant_import_group"] = group
            bpy.context.view_layer.objects.active = rig
            rig.select_set(True)
            bpy.ops.object.mode_set(mode="EDIT")
            bone = rig.data.edit_bones.new("spine")
            bone.head,bone.tail = (0,0,0),(0,0,1)
            bpy.ops.object.mode_set(mode="OBJECT")
            modifier = mesh.modifiers.new("ArtistSkin","ARMATURE")
            modifier.object = rig
            record = ComponentRecord(component_id="context-ring",kind=ComponentKind.ACCESSORY,
                provider_key="primitive.ring",attachment_target="asset_root",attachment_mode=AttachmentMode.RIGID,
                owns_geometry=True,owns_materials=False,owns_rig=False,rig_binding=RigBinding.NONE,
                behavior=ComponentBehavior.RIGID)
            attach_rigid_component(root,ring_mesh(3.0,.45),record,name="Context Ring")
            scene.humanoid_settings.target = root
            bpy.context.view_layer.objects.active = root
            root.select_set(True)
            bpy.context.view_layer.update()
            before=(tuple(tuple(v.co) for v in mesh.data.vertices),tuple(root.location),tuple(rig.data.bones.keys()))
            with TemporaryDirectory() as directory:
                path=Path(directory)/"context.json"
                self.assertEqual({"FINISHED"},bpy.ops.asset_assistant.modify_export_inspection(filepath=str(path)))
                data=json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual("asset-assistant.artist-model-context/v1",data["schema"])
                self.assertEqual([2.0,4.0,1.0],data["base_measurements"]["dimensions_blender_units"])
                self.assertEqual(1,len(data["base_meshes"]))
                self.assertEqual([0,0,1],data["rigs"][0]["rest_bone_landmarks"][0]["tail_asset_local"])
                self.assertEqual("context-ring",data["registered_components"][0]["component_id"])
                self.assertEqual("UNKNOWN",data["coordinate_conventions"]["character_forward_axis"])
                self.assertIsNone(data["asset"]["provider_parameters"])
                self.assertEqual("UNKNOWN",data["asset"]["type"])
                self.assertEqual("RIGGED",data["asset"]["capability"])
                self.assertFalse(data["coordinate_conventions"]["physical_scale_confirmed"])
                self.assertEqual([],data["authoring_contract"]["supported_model_mutations"])
                self.assertIsNone(data["authoring_contract"]["return_schema"])
                with self.assertRaises(RuntimeError):
                    bpy.ops.asset_assistant.modify_import_request(filepath=str(path))
                self.assertEqual(before,(tuple(tuple(v.co) for v in mesh.data.vertices),tuple(root.location),tuple(rig.data.bones.keys())))
                root.scale.x=0
                bpy.context.view_layer.update()
                with self.assertRaisesRegex(ValueError,"invertible"):
                    build_artist_model_context(root,scene,addon_version=addon.bl_info["version"])
        finally:
            if registered:
                addon.unregister()
            bpy.context.window.scene=previous
            for obj in tuple(scene.objects):
                bpy.data.objects.remove(obj,do_unlink=True)
            bpy.data.scenes.remove(scene)

    def test_actual_imported_context_does_not_change_artist_curves(self):
        from tests.blender import test_fbx_imported_clip_ownership as fixtures
        from blender_adapter.asset_structure import logical_asset
        from blender_adapter.animation_lifecycle import managed_actions
        fixture=fixtures.FbxImportedClipOwnershipTests();fixture.setUp()
        try:
            file=fixture._source(ancestor_motion=True)
            fixture._scene('Actual imported artist advice')
            self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(file)),{'FINISHED'})
            self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(),{'FINISHED'})
            root=bpy.context.scene.humanoid_settings.target
            mesh,=logical_asset(root)['meshes']
            rig,=logical_asset(root)['rigs']
            actions=managed_actions(root)
            before=(tuple(tuple(v.co) for v in mesh.data.vertices),tuple((b.name,tuple(b.head_local),tuple(b.tail_local)) for b in rig.data.bones),{a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in actions})
            path=Path(fixture.temp.name)/'artist-advice.json'
            self.assertEqual(bpy.ops.asset_assistant.modify_export_inspection(filepath=str(path)),{'FINISHED'})
            data=json.loads(path.read_text())
            self.assertEqual('IMPORTED',data['asset']['source'])
            self.assertEqual('UNKNOWN',data['asset']['type'])
            self.assertEqual('ANIMATED',data['asset']['capability'])
            self.assertEqual(2,data['animation_count'])
            self.assertEqual(1,len(data['rigs']))
            self.assertEqual(1,len(data['base_meshes']))
            self.assertEqual('READ_ONLY_ADVICE',data['authoring_contract']['workflow'])
            self.assertIsNone(data['authoring_contract']['return_schema'])
            self.assertEqual(before,(tuple(tuple(v.co) for v in mesh.data.vertices),tuple((b.name,tuple(b.head_local),tuple(b.tail_local)) for b in rig.data.bones),{a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in actions}))
        finally:fixture.tearDown()
