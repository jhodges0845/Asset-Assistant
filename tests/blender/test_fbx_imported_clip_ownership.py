# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual modern FBX secondary-take ownership and Godot round trip."""
import json
import math
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

from blender_adapter.animation import action_curves, clip_export_name
from blender_adapter.animation_lifecycle import managed_actions
from blender_adapter.asset_structure import logical_asset
from blender_adapter.import_normalization import _fresh_fbx_rig_actions


def _keys(action):
    return tuple((curve.data_path, curve.array_index, curve.mute,
                  tuple((tuple(key.co), tuple(key.handle_left), tuple(key.handle_right), key.interpolation)
                        for key in curve.keyframe_points))
                 for slot in action.slots for curve in action_curves(action, slot))


def _document(path):
    if path.suffix == '.gltf':
        return json.loads(path.read_text(encoding='utf-8'))
    payload = path.read_bytes()
    magic, version, length = struct.unpack_from('<4sII', payload, 0)
    assert magic == b'glTF' and version == 2 and length == len(payload)
    count, kind = struct.unpack_from('<II', payload, 12)
    assert kind == 0x4E4F534A
    return json.loads(payload[20:20+count])


class FbxImportedClipOwnershipTests(unittest.TestCase):
    def setUp(self):
        import humanoid_blender
        self.addon = humanoid_blender
        self.registered = not hasattr(bpy.types.Scene, 'humanoid_settings')
        if self.registered:
            self.addon.register()
        self.previous_scene = bpy.context.window.scene
        self.before = set(bpy.data.all_ids)
        self.temp = TemporaryDirectory()

    def tearDown(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.window.scene = self.previous_scene
        bpy.data.batch_remove(ids=[x for x in bpy.data.all_ids if x not in self.before])
        self.temp.cleanup()
        if self.registered:
            self.addon.unregister()

    def _scene(self, name):
        s = bpy.data.scenes.new(name)
        bpy.context.window.scene = s
        s.unit_settings.system = 'METRIC'
        s.unit_settings.scale_length = 1.0
        return s

    def _source(self, *, ancestor_motion=False):
        s = self._scene('Independent FBX artist')
        bpy.ops.mesh.primitive_cube_add(size=1., location=(0, 0, .5))
        mesh = bpy.context.object
        armature = bpy.data.armatures.new('Independent artist bones')
        rig = bpy.data.objects.new('Independent artist armature', armature)
        s.collection.objects.link(rig)
        ancestor = None
        if ancestor_motion:
            ancestor = bpy.data.objects.new('Independent artist motion root', None)
            s.collection.objects.link(ancestor)
            rig.parent = ancestor
            # A source-authored independent motion root is baked into both
            # physical takes without making extra source Action stacks.
            curve = ancestor.driver_add('location', 0)
            curve.driver.expression = '0.2*sin(frame*0.15)'
        mesh.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='EDIT')
        root = armature.edit_bones.new('Root')
        root.head, root.tail = (0,0,0), (0,0,1)
        tip = armature.edit_bones.new('Tip')
        tip.head, tip.tail, tip.parent = (0,0,1), (0,0,2), root
        bpy.ops.object.mode_set(mode='OBJECT')
        mesh.parent = rig
        mesh.modifiers.new('Artist skin', 'ARMATURE').object = rig
        lo, hi = [mesh.vertex_groups.new(name=name) for name in ('Root','Tip')]
        for vertex in mesh.data.vertices:
            (lo if vertex.co.z < 0 else hi).add([vertex.index], 1.0, 'REPLACE')
        material = bpy.data.materials.new('Artist textured material')
        material.use_nodes = True
        image = bpy.data.images.new('Artist image', width=2, height=2)
        image.pixels[:] = [1,0,0,1,0,1,0,1,0,0,1,1,1,1,1,1]
        image.filepath_raw = str(Path(self.temp.name) / 'source texture.png')
        image.file_format = 'PNG'
        image.save()
        image.pack()
        texture = material.node_tree.nodes.new('ShaderNodeTexImage')
        texture.image = image
        shader = next(node for node in material.node_tree.nodes if node.type == 'BSDF_PRINCIPLED')
        material.node_tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
        mesh.data.materials.append(material)
        data = rig.animation_data_create()
        bone = rig.pose.bones['Tip']
        bone.rotation_mode = 'QUATERNION'
        authored = []
        for name, angle in [('Artist Idle', .1), ('Artist Turn', .3)]:
            data.action = None
            for frame, value in ((1,0),(12,angle),(24,0)):
                bone.rotation_quaternion = (math.cos(value/2),math.sin(value/2),0,0)
                bone.keyframe_insert(data_path='rotation_quaternion', frame=frame)
            action = data.action
            action.name = name
            action.use_fake_user = True
            track = data.nla_tracks.new()
            track.strips.new(name, 1, action)
            track.mute = not ancestor_motion
            authored.append(action)
        data.action = authored[0]
        if ancestor is not None:
            ancestor.select_set(True)
        s.frame_set(1)
        mesh.select_set(True)
        file = Path(self.temp.name) / 'artist.fbx'
        self.assertEqual(bpy.ops.export_scene.fbx(filepath=str(file), use_selection=True,
                         add_leaf_bones=False, bake_anim_use_all_actions=not ancestor_motion,
                         bake_anim_use_nla_strips=ancestor_motion, path_mode='COPY', embed_textures=True), {'FINISHED'})
        from io_scene_fbx import parse_fbx
        tree, _ = parse_fbx.parse(str(file))
        def walk(node):
            yield node
            for child in node.elems:
                yield from walk(child)
        nodes = tuple(walk(tree))
        self.assertEqual(sum(node.id == b'AnimationStack' for node in nodes), 2)
        self.assertTrue(any(node.id == b'Content' and node.props and node.props[0] for node in nodes))
        return file

    def test_two_owner_artist_fbx_actions_preserve_both_slots(self):
        from blender_adapter.import_normalization import _fbx_slot_owners
        from blender_adapter.targets import get_adapter, _registered_godot_library, _stage_generated_animation_tracks
        from blender_adapter.animation_lifecycle import _assigned_objects
        file = self._source(ancestor_motion=True)
        self._scene('Installed two-owner FBX asset')
        self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(file)), {'FINISHED'})
        self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(), {'FINISHED'})
        scene = bpy.context.scene
        root = scene.humanoid_settings.target
        rig, = logical_asset(root)['rigs']
        bindings = _fbx_slot_owners(root, rig)
        self.assertEqual(len(bindings), 2)
        actions = managed_actions(root)
        self.assertEqual(len(actions), 2)
        self.assertEqual(logical_asset(root)['animation_count'], 2)
        self.assertEqual({len(a.slots) for a in actions}, {2})
        owners = tuple(obj for obj, _ in bindings)
        active = rig.animation_data.action
        inactive, = [a for a in actions if a != active]
        self.assertEqual(set(_assigned_objects(active)), set(owners))
        self.assertFalse(_assigned_objects(inactive))
        state = {a: (_keys(a), dict(a.items()), a.use_fake_user) for a in actions}
        def owner_state():
            return [(o, o.animation_data.action, o.animation_data.action_slot,
                     tuple(o.location), tuple(o.rotation_quaternion), tuple(o.scale),
                     tuple(o.animation_data.nla_tracks)) for o in owners]
        before = owner_state()
        raw = inactive.copy()
        for key in list(raw.keys()):
            if key.startswith('asset_assistant_'):
                del raw[key]
        raw.use_fake_user = True
        self.assertEqual(_fresh_fbx_rig_actions(root, rig, (active,raw)), (raw,))
        other = bpy.data.objects.new('Foreign owner of candidate',None)
        scene.collection.objects.link(other)
        other.animation_data_create().action = raw
        self.assertEqual(_fresh_fbx_rig_actions(root, rig, (active,raw)), ())
        other.animation_data_clear()
        raw.slots.new('OBJECT','Third ambiguous slot')
        self.assertEqual(_fresh_fbx_rig_actions(root, rig, (active,raw)), ())
        bpy.data.actions.remove(raw)
        library = _registered_godot_library(root, can_author=True)
        with self.assertRaisesRegex(RuntimeError,'simulated export failure'):
            with _stage_generated_animation_tracks(root, zero_start=True, actions=library, bindings=bindings):
                for obj, identifier in bindings:
                    self.assertEqual({strip.action_slot.identifier for track in obj.animation_data.nla_tracks
                                      for strip in track.strips}, {identifier})
                raise RuntimeError('simulated export failure')
        self.assertEqual(before, owner_state())
        for ext in ('.glb','.gltf'):
            destination = Path(self.temp.name) / ext[1:]
            destination.mkdir()
            output = destination / ('two-owner' + ext)
            result = get_adapter('GODOT', asset_use='ANIMATED').export(root,bpy.context,output)
            self.assertTrue(result.success,result.issues)
            doc = _document(output)
            self.assertEqual({a['name'] for a in doc['animations']}, {clip_export_name(a) for a in actions})
            # Both clips must carry the actual EMPTY root translation and bone rotation.
            for animation in doc['animations']:
                self.assertTrue(any(ch['target']['path']=='translation' and 'Independent artist motion root' in
                                    doc['nodes'][ch['target']['node']].get('name','') for ch in animation['channels']))
                self.assertTrue(any(ch['target']['path']=='rotation' and doc['nodes'][ch['target']['node']].get('name')=='Tip'
                                    for ch in animation['channels']))
            self.assertEqual(before, owner_state())
            self.assertEqual(state,{a: (_keys(a),dict(a.items()),a.use_fake_user) for a in actions})

    def test_fresh_secondary_fbx_clip_ownership_and_godot_export(self):
        file = self._source()
        self._scene('Unrelated compatible preceding import')
        before = set(bpy.data.actions)
        self.assertEqual(bpy.ops.wm.fbx_import(filepath=str(file)), {'FINISHED'})
        foreign = set(bpy.data.actions) - before
        self.assertEqual(len(foreign), 2)
        foreign_state = {a: (_keys(a), dict(a.items()), a.use_fake_user) for a in foreign}
        scene = self._scene('Installed FBX working asset')
        self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(file)), {'FINISHED'})
        self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(), {'FINISHED'})
        root = scene.humanoid_settings.target
        structure = logical_asset(root)
        rig, = structure['rigs']
        mesh, = structure['meshes']
        actions = managed_actions(root)
        self.assertEqual(len(actions), 2)
        self.assertFalse(set(actions) & foreign)
        self.assertEqual(structure['animation_count'], 2)
        recovered = [a for a in actions if a.get('asset_assistant_fbx_import_recovered_action')]
        self.assertEqual(len(recovered), 1)
        self.assertEqual(sorted([_keys(a) for a in actions], key=repr),
                         sorted([_keys(a) for a in foreign], key=repr))
        for obj in structure['base_objects']:
            self.assertEqual(logical_asset(obj)['animation_count'], 2)
        data = rig.animation_data
        active, active_slot = data.action, data.action_slot
        source = recovered[0]
        # Existing action metadata is not a substitute for fresh transaction
        # provenance. Use detached copies solely as negative test fixtures.
        raw = source.copy()
        for key in list(raw.keys()):
            if key.startswith('asset_assistant_'):
                del raw[key]
        raw.use_fake_user = True
        self.assertNotIn(raw, _fresh_fbx_rig_actions(root, rig, (active,)))
        self.assertEqual(_fresh_fbx_rig_actions(root, rig, (active, raw)), (raw,))
        other = bpy.data.objects.new('Foreign owner', None)
        scene.collection.objects.link(other)
        other.animation_data_create().action = raw
        self.assertNotIn(raw, _fresh_fbx_rig_actions(root, rig, (active, raw)))
        other.animation_data_clear()
        raw_slot, = raw.slots
        one_curve = next(c for c in action_curves(raw, raw_slot) if c.data_path.startswith('pose.bones'))
        old_path = one_curve.data_path
        one_curve.data_path = 'pose.bones["Unknown"].location'
        self.assertNotIn(raw, _fresh_fbx_rig_actions(root, rig, (active, raw)))
        one_curve.data_path = old_path
        raw.slots.new('OBJECT', 'Ambiguous second slot')
        self.assertNotIn(raw, _fresh_fbx_rig_actions(root, rig, (active, raw)))
        bpy.data.actions.remove(raw)
        action_set = set(bpy.data.actions)
        action_state = {a: (_keys(a),dict(a.items()),a.use_fake_user) for a in actions}
        def pose():
            return tuple((o.rotation_mode,tuple(o.location),tuple(o.scale),tuple(o.rotation_quaternion),
                          tuple(o.rotation_euler),tuple(o.rotation_axis_angle),
                          tuple(tuple(row) for row in o.matrix_basis)) for o in (rig,*rig.pose.bones))
        def geometry():
            return (tuple(tuple(row) for row in root.matrix_world),
                    tuple(tuple(row) for row in rig.matrix_world),tuple(tuple(row) for row in mesh.matrix_world),
                    tuple((tuple(v.co),tuple((g.group,g.weight) for g in v.groups)) for v in mesh.data.vertices))
        pose_before, geo_before = pose(),geometry()
        frame = (scene.frame_start,scene.frame_end,scene.frame_current,scene.frame_subframe)
        settings = scene.humanoid_settings
        settings.output_target = 'GODOT'
        settings.asset_use = 'ANIMATED'
        self.assertEqual(bpy.ops.asset_assistant.generate_ring_component(component_name='Attached artist ring',
                         attachment_target='asset_root'), {'FINISHED'})
        from blender_adapter.components import component_records, inspect_component
        record, = component_records(root)
        inspect_component(root, record.component_id)
        component_objects = tuple(o for o in logical_asset(root)['objects']
                                  if o.get('asset_assistant_component_id') == record.component_id)
        ring, = [o for o in component_objects if o.type == 'MESH']
        self.assertIs(logical_asset(ring)['root'],root)
        self.assertEqual(logical_asset(ring)['animation_count'],2)
        self.assertEqual(logical_asset(ring)['meshes'],(mesh,))
        ring_geometry = tuple(tuple(v.co) for v in ring.data.vertices)
        self.assertEqual(bpy.ops.humanoid.prepare_materials(), {'FINISHED'})
        from blender_adapter.targets import get_adapter
        flat = ring.data.materials[0]
        self.assertIsNotNone(flat)
        self.assertIsNone(ring.data.uv_layers.active)
        def uv_refused(issues):
            return any(i.code == 'uvs' and i.status == 'ERROR' and ring.name in i.message for i in issues)
        self.assertTrue(uv_refused(get_adapter('GODOT', asset_use='ANIMATED', require_textures=True).validate(root,bpy.context)))
        ring.data.materials[0] = mesh.data.materials[0]
        try:
            self.assertTrue(uv_refused(get_adapter('GODOT', asset_use='ANIMATED').validate(root,bpy.context)))
        finally:
            ring.data.materials[0] = flat
        ring.data.materials.clear()
        try:
            problems = get_adapter('GODOT', asset_use='ANIMATED').validate(root,bpy.context)
            self.assertTrue(uv_refused(problems))
            self.assertTrue(any(i.code == 'materials' and i.status == 'ERROR' for i in problems))
        finally:
            ring.data.materials.append(flat)
        component_root, = [o for o in component_objects if o.get('asset_assistant_component_record')]
        duplicate = component_root.copy()
        scene.collection.objects.link(duplicate)
        duplicate.parent = root
        try:
            self.assertNotIn(ring, logical_asset(root)['objects'])
            self.assertTrue(any(i.code == 'export_scope' and i.status == 'ERROR'
                                for i in get_adapter('GODOT', asset_use='ANIMATED').validate(root,bpy.context)))
        finally:
            bpy.data.objects.remove(duplicate, do_unlink=True)
        self.assertIn(ring, logical_asset(root)['objects'])
        for kind, extension in [('GLB','glb'),('GLTF_SEPARATE','gltf')]:
            settings.godot_format = kind
            self.assertEqual(bpy.ops.humanoid.validate_character(), {'FINISHED'})
            destination = Path(self.temp.name)/extension
            destination.mkdir()
            output = destination/('asset.'+extension)
            self.assertTrue(bpy.ops.humanoid.export_asset.poll(),
                            [(x.code,x.status,x.message) for x in settings.validation_results])
            self.assertEqual(bpy.ops.humanoid.export_asset(filepath=str(output)), {'FINISHED'})
            doc = _document(output)
            self.assertEqual({a['name'] for a in doc['animations']}, {clip_export_name(a) for a in actions})
            self.assertTrue(doc.get('images'))
            self.assertEqual(len(doc.get('meshes',[])),2)
            self.assertTrue(any('Attached artist ring' in node.get('name','') and 'mesh' in node
                                for node in doc.get('nodes',[])))
            self.assertEqual(tuple(tuple(v.co) for v in ring.data.vertices),ring_geometry)
            self.assertEqual(pose(),pose_before)
            self.assertEqual(geometry(),geo_before)
            self.assertIs(data.action,active)
            self.assertEqual(data.action_slot,active_slot)
            self.assertEqual(len(data.nla_tracks),0)
            self.assertEqual(frame,(scene.frame_start,scene.frame_end,scene.frame_current,scene.frame_subframe))
            self.assertEqual(set(bpy.data.actions),action_set)
            self.assertEqual(action_state,{a: (_keys(a),dict(a.items()),a.use_fake_user) for a in actions})
            self.assertEqual(foreign_state,{a: (_keys(a),dict(a.items()),a.use_fake_user) for a in foreign})


    def test_generated_rigid_component_material_preparation_preserves_assigned_base_faces(self):
        scene = self._scene('Generated component material regression')
        settings = scene.humanoid_settings
        settings.object_type = 'human'
        self.assertEqual(bpy.ops.humanoid.generate_blockout(), {'FINISHED'})
        root = settings.target
        self.assertEqual(bpy.ops.humanoid.add_basic_rig(), {'FINISHED'})
        settings.animation_clip = 'IDLE'
        self.assertEqual(bpy.ops.humanoid.select_animation_clip(), {'FINISHED'})
        body, = logical_asset(root)['meshes']
        self.assertEqual(bpy.ops.humanoid.prepare_materials(), {'FINISHED'})
        self.assertTrue(body.data.materials)
        artist_material = bpy.data.materials.new('Protected artist base material')
        if artist_material.node_tree is None:
            artist_material.use_nodes = True
        body.data.materials.append(artist_material)
        body.data.polygons[0].material_index = len(body.data.materials)-1
        materials = tuple(material.as_pointer() for material in body.data.materials)
        face_indices = tuple(face.material_index for face in body.data.polygons)
        self.assertEqual(bpy.ops.asset_assistant.generate_ring_component(component_name='Generated attached ring',
                         attachment_target='asset_root'), {'FINISHED'})
        ring, = [o for o in logical_asset(root)['objects']
                 if o.type == 'MESH' and o.get('asset_assistant_component_id')]
        self.assertFalse(ring.data.materials)
        self.assertEqual(bpy.ops.humanoid.prepare_materials(), {'FINISHED'})
        self.assertTrue(ring.data.materials and ring.data.materials[0])
        self.assertEqual(tuple(material.as_pointer() for material in body.data.materials), materials)
        self.assertEqual(tuple(face.material_index for face in body.data.polygons),face_indices)
        settings.output_target='GODOT';settings.asset_use='ANIMATED';settings.godot_format='GLB'
        self.assertEqual(bpy.ops.humanoid.validate_character(), {'FINISHED'})
        self.assertTrue(bpy.ops.humanoid.export_asset.poll(),
                        [(x.code,x.status,x.message) for x in settings.validation_results])
        destination=Path(self.temp.name)/'generated.glb'
        self.assertEqual(bpy.ops.humanoid.export_asset(filepath=str(destination)), {'FINISHED'})
        self.assertEqual(len(_document(destination)['meshes']),2)
        self.assertEqual(tuple(material.as_pointer() for material in body.data.materials), materials)
        self.assertEqual(tuple(face.material_index for face in body.data.polygons),face_indices)
