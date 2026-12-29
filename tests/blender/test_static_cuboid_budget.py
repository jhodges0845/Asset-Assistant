# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact cuboid preservation through the real static LOD UI and export."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import struct
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None


@unittest.skipIf(bpy is None, "requires Blender")
class StaticCuboidBudgetTests(unittest.TestCase):
    def setUp(self):
        import humanoid_blender
        self.previous = bpy.context.window.scene
        self.before = {kind:set(getattr(bpy.data,kind)) for kind in
                       ('objects','meshes','armatures','collections','materials','images','actions')}
        self.scene = bpy.data.scenes.new('Exact cuboid LOD test')
        bpy.context.window.scene = self.scene
        humanoid_blender.register()
        self.settings = self.scene.humanoid_settings
        self.temp = TemporaryDirectory(dir=os.environ.get('ASSET_ASSISTANT_LOD_TEST_OUTPUT'))

    def tearDown(self):
        import humanoid_blender
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        humanoid_blender.unregister()
        bpy.context.window.scene = self.previous
        bpy.data.scenes.remove(self.scene)
        for kind, before in self.before.items():
            data = getattr(bpy.data,kind)
            for item in set(data)-before:
                data.remove(item,do_unlink=True)
        self.temp.cleanup()

    def box(self, dimensions=(100,100,100)):
        self.settings.object_type = 'box'
        self.settings.box_width_cm,self.settings.box_depth_cm,self.settings.box_height_cm=dimensions
        self.assertEqual(bpy.ops.humanoid.generate_blockout(),{'FINISHED'})
        root=self.settings.target
        return root,next(obj for obj in root.children if obj.type=='MESH')

    def inventory(self):
        return {kind:set(getattr(bpy.data,kind)) for kind in ('objects','meshes','collections')}

    def test_managed_box_preview_refuses_before_staging_and_original_exports(self):
        from blender_adapter.lod import _signature,_triangles
        from blender_adapter.lod_ui import _previews
        root,source=self.box()
        before=self.inventory();signature=_signature(source)
        selection=tuple(bpy.context.selected_objects)
        active=bpy.context.active_object
        self.assertEqual(_triangles(source.data),12)
        with self.assertRaisesRegex(RuntimeError,'at least 12 triangles'):
            bpy.ops.asset_assistant.lod_preview()
        self.assertEqual(self.inventory(),before)
        self.assertEqual(_signature(source),signature)
        self.assertEqual(tuple(bpy.context.selected_objects),selection)
        self.assertEqual(bpy.context.active_object,active)
        self.assertFalse(_previews(self.scene))
        self.settings.output_target='GODOT'
        self.settings.asset_use='STATIC'
        bpy.ops.humanoid.prepare_materials()
        bpy.ops.humanoid.validate_character()
        self.assertTrue(bpy.ops.humanoid.export_asset.poll())
        path=Path(self.temp.name)/'box.glb'
        self.assertEqual(bpy.ops.humanoid.export_asset(filepath=str(path)),{'FINISHED'})
        self.assertEqual(self.glb_triangles(path),12)
        self.assertEqual(_triangles(source.data),12)

    @staticmethod
    def glb_triangles(path):
        data=path.read_bytes()
        assert data[:4]==b'glTF'
        n,kind=struct.unpack_from('<II',data,12)
        assert kind==0x4e4f534a
        doc=json.loads(data[20:20+n])
        return sum(doc['accessors'][p['indices']]['count']//3
                   for mesh in doc['meshes'] for p in mesh['primitives'])

    def test_transformed_renamed_cuboid_and_mixed_selection_are_atomic(self):
        from blender_adapter.lod import _signature
        from blender_adapter.lod_sets import preview_static_lod_set
        root,source=self.box((150,80,45))
        source.name='Artist renamed prop'
        root.rotation_euler.z=.73
        root.scale=(1.2,.8,1.1)
        bpy.context.view_layer.update()
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=12)
        sphere=bpy.context.object
        before=self.inventory();sigs=tuple(map(_signature,(sphere,source)))
        with self.assertRaisesRegex(ValueError,'at least 12 triangles'):
            preview_static_lod_set((sphere,source),self.scene)
        self.assertEqual(self.inventory(),before)
        self.assertEqual(tuple(map(_signature,(sphere,source))),sigs)

    def legacy_collection(self,source,state):
        """Represent a genuine version-1 applied/preview record from old code."""
        from blender_adapter.lod import _signature
        collection=bpy.data.collections.new('Historical cuboid reduction')
        self.scene.collection.children.link(collection)
        mesh=bpy.data.meshes.new('Old four-triangle reduction')
        mesh.from_pydata([(-.5,-.5,.33),(-.5,.5,.67),(.5,-.5,.67),(.5,.5,.33)],
                         [],[(0,1,2),(0,2,3),(0,3,1),(1,3,2)])
        mesh.update()
        level=bpy.data.objects.new('Historical LOD2',mesh)
        collection.objects.link(level)
        level.matrix_world=source.matrix_world.copy()
        collection['asset_assistant_lod_state']=state
        collection['lod_source']=source
        collection['lod_object_0']=level
        collection['lod_mesh_0']=mesh
        collection['lod_manifest']=json.dumps({
            'version':1,'source_signature':_signature(source),
            'levels':[{'index':1,'ratio':.25,'triangle_budget':4}],
            'preview_signatures':[_signature(level)]})
        return collection,level

    def test_legacy_preview_rejects_apply_but_can_cancel(self):
        from blender_adapter.lod import _signature
        _,source=self.box()
        original=_signature(source)
        c,level=self.legacy_collection(source,'PREVIEW')
        before=self.inventory();signature=_signature(level)
        with self.assertRaisesRegex(RuntimeError,'at least 12 triangles'):
            bpy.ops.asset_assistant.lod_finish(collection_name=c.name,action='APPLY')
        self.assertEqual(c['asset_assistant_lod_state'],'PREVIEW')
        self.assertEqual(self.inventory(),before)
        self.assertEqual(_signature(level),signature)
        self.assertEqual(bpy.ops.asset_assistant.lod_finish(collection_name=c.name,action='CANCEL'),{'FINISHED'})
        self.assertEqual(_signature(source),original)

    def test_legacy_applied_export_refuses_without_deleting_artist_data(self):
        from blender_adapter.lod import _signature
        _,source=self.box()
        c,level=self.legacy_collection(source,'APPLIED')
        before=self.inventory();sigs=(_signature(source),_signature(level))
        with self.assertRaisesRegex(RuntimeError,'at least 12 triangles'):
            bpy.ops.asset_assistant.lod_export_bundle(collection_name=c.name,
                directory=self.temp.name,bundle_name='refused')
        self.assertFalse((Path(self.temp.name)/'refused').exists())
        self.assertEqual(c['asset_assistant_lod_state'],'APPLIED')
        self.assertEqual(self.inventory(),before)
        self.assertEqual((_signature(source),_signature(level)),sigs)

    def test_actual_high_poly_rock_keeps_preview_cancel_apply_export_workflow(self):
        from blender_adapter.adapter import create_asset
        from blender_adapter.materials import prepare_materials
        from blender_adapter.lod import _signature,_triangles,recover_static_lod_preview
        from blender_adapter.lod_ui import _previews
        from object_core.objects import get_provider
        values=dict(width_cm=150,depth_cm=100,height_cm=60,rock_shape=.6)
        root=create_asset(get_provider('box').mesh(values),name='rock',scene=self.scene)
        root['object_type']='box'
        for key,value in values.items():root[key]=value
        self.settings.target=root
        prepare_materials(root)
        for obj in bpy.context.selected_objects:obj.select_set(False)
        root.select_set(True);bpy.context.view_layer.objects.active=root
        source=next(obj for obj in root.children if obj.type=='MESH')
        bpy.context.view_layer.update()
        start=_signature(source);before=self.inventory()
        self.assertEqual(_triangles(source.data),768)
        self.assertEqual(bpy.ops.asset_assistant.lod_preview(),{'FINISHED'})
        c,=_previews(self.scene)
        self.assertEqual(bpy.ops.asset_assistant.lod_finish(collection_name=c.name,action='CANCEL'),{'FINISHED'})
        self.assertEqual(self.inventory(),before)
        self.assertEqual(_signature(source),start)
        self.assertEqual(bpy.ops.asset_assistant.lod_preview(),{'FINISHED'})
        c,=_previews(self.scene)
        preview=recover_static_lod_preview(c)
        actual=[_triangles(source.data)]+[_triangles(obj.data) for obj in preview.objects]
        self.assertEqual(actual,[768,384,192])
        self.assertEqual(bpy.ops.asset_assistant.lod_finish(collection_name=c.name,action='APPLY'),{'FINISHED'})
        self.assertEqual(bpy.ops.asset_assistant.lod_export_bundle(collection_name=c.name,
            directory=self.temp.name,bundle_name='rock'),{'FINISHED'})
        bundle=Path(self.temp.name)/'rock'
        self.assertEqual([self.glb_triangles(bundle/f'LOD{i}.glb') for i in range(3)],actual)
        self.assertEqual(_signature(source),start)
