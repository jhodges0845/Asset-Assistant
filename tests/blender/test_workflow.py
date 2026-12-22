# SPDX-License-Identifier: GPL-3.0-or-later
"""Existing-character operations and read-only material/texture inspection."""

from dataclasses import replace
import unittest
import warnings
from unittest.mock import patch

try:
    import bpy
except ModuleNotFoundError:
    bpy = None

from object_core import BodyType, HumanoidSpec, generate_mesh, generate_proportions
from humanoid_blender.adapter import create_character
from humanoid_blender.validation import inspect_character
from humanoid_blender.workflow import add_basic_rig


@unittest.skipIf(bpy is None, "requires Blender")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.previous_scene = bpy.context.window.scene
        self.before = {name: set(getattr(bpy.data, name)) for name in
                       ("objects", "meshes", "armatures", "collections", "materials", "images", "actions")}
        self.scene = bpy.data.scenes.new("WorkflowTest")
        bpy.context.window.scene = self.scene
        spec = HumanoidSpec(180, 95, BodyType.AVERAGE)
        self.root = create_character(generate_mesh(generate_proportions(spec)), scene=self.scene)
        self.root["height_cm"], self.root["weight_kg"], self.root["body_type"] = 180, 95, "average"

    def tearDown(self):
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.window.scene = self.previous_scene
        bpy.data.scenes.remove(self.scene)
        for name, original in self.before.items():
            data = getattr(bpy.data, name)
            for item in set(data) - original:
                data.remove(item, do_unlink=True)

    def test_rig_existing_character_keeps_mesh_and_cannot_duplicate_rig(self):
        before = {obj.data for obj in self.root.children}
        self.root.location = (2, 3, 4)
        self.scene.unit_settings.scale_length = 0.01
        rig = add_basic_rig(self.root, bpy.context)
        self.assertEqual({obj.data for obj in self.root.children if obj.type == "MESH"}, before)
        self.assertAlmostEqual(rig.data.bones['head'].tail_local.z, 1.8, places=5)
        with self.assertRaisesRegex(ValueError, "already"):
            add_basic_rig(self.root, bpy.context)

    def test_weight_failure_restores_existing_character(self):
        import humanoid_blender.rigging as rigging
        original = rigging._assign_weights
        count = [0]

        def fail_second(*args):
            count[0] += 1
            if count[0] == 2:
                raise RuntimeError("weight failure")
            return original(*args)

        with patch.object(rigging, "_assign_weights", side_effect=fail_second):
            with self.assertRaisesRegex(RuntimeError, "weight failure"):
                add_basic_rig(self.root, bpy.context)
        self.assertEqual(len(self.root.children), 15)
        self.assertTrue(all(not obj.modifiers and not obj.vertex_groups for obj in self.root.children))
        self.assertEqual(self.root["stage"], "blockout")

    def test_readonly_material_uv_and_texture_checks(self):
        initial = inspect_character(self.root)
        self.assertEqual(initial.mesh_count, 15)
        self.assertFalse(initial.invalid_meshes)
        self.assertEqual(len(initial.missing_materials), 15)
        material = bpy.data.materials.new("ValidationMaterial")
        material.use_nodes = True
        for obj in self.root.children:
            obj.data.materials.append(material)
            obj.data.uv_layers.new()
        texture = material.node_tree.nodes.new("ShaderNodeTexImage")
        shader = material.node_tree.nodes.get("Principled BSDF")
        material.node_tree.links.new(texture.outputs['Color'], shader.inputs['Base Color'])
        self.assertTrue(inspect_character(self.root).missing_images)
        image = bpy.data.images.new("TextureCheck", width=8, height=8)
        texture.image = image
        generated = inspect_character(self.root)
        self.assertEqual(generated.texture_count, 1)
        self.assertFalse(generated.missing_materials)
        self.assertFalse(generated.missing_uvs)
        self.assertTrue(generated.texture_warnings)
        image.pixels[0] = 1.0
        image.update()
        image.pack()
        packed = inspect_character(self.root)
        self.assertFalse(packed.missing_images)
        self.assertFalse(packed.texture_warnings)
        missing = bpy.data.images.new("MissingExternal", width=8, height=8)
        missing.source = 'FILE'
        missing.filepath = '//definitely-not-present/texture.png'
        texture.image = missing
        broken = inspect_character(self.root)
        self.assertTrue(broken.missing_images)
        self.assertEqual(broken, inspect_character(self.root))
        self.assertEqual(texture.image, missing)

    def test_material_buttons_validate_only_active_artist_graphs(self):
        import humanoid_blender

        artist = bpy.data.materials.new("Artist texture")
        if artist.node_tree is None:  # On 4.x, opt this artist material into nodes.
            artist.use_nodes = True
        tree = artist.node_tree
        image_node = tree.nodes.new("ShaderNodeTexImage")
        tree.links.new(image_node.outputs["Color"], tree.nodes["Principled BSDF"].inputs["Base Color"])
        mesh = next(obj for obj in self.root.children if obj.type == "MESH")
        mesh.data.materials.append(artist)

        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.target = self.root
            settings.output_target = "UNITY"
            settings.asset_use = "STATIC"

            def missing_artist_image():
                self.assertEqual(bpy.ops.humanoid.validate_character(), {"FINISHED"})
                return any(row.code == "textures" and row.status == "ERROR"
                           and artist.name in row.message for row in settings.validation_results)

            with warnings.catch_warnings():
                warnings.filterwarnings("error", message=r".*Material[.]use_nodes.*",
                                        category=DeprecationWarning)
                self.assertEqual(bpy.ops.humanoid.prepare_materials(), {"FINISHED"})
                self.assertTrue(missing_artist_image())
                if bpy.app.version < (5, 0, 0):
                    artist.use_nodes = False
                    self.assertIsNotNone(artist.node_tree)
                    self.assertFalse(missing_artist_image())
                    self.assertFalse(artist.use_nodes)
                    artist.use_nodes = True
                    self.assertTrue(missing_artist_image())

            self.assertEqual(mesh.material_slots[0].material, artist)
            self.assertEqual(image_node.outputs["Color"].links[0].to_socket,
                             tree.nodes["Principled BSDF"].inputs["Base Color"])
            self.assertIsNone(image_node.image)
        finally:
            humanoid_blender.unregister()

    def test_pose_button_and_animated_validation_requirement(self):
        import humanoid_blender
        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.target = self.root
            self.assertEqual(bpy.ops.humanoid.add_basic_rig(), {'FINISHED'})
            rig = bpy.context.object
            self.assertFalse(inspect_character(self.root).rig_errors)
            self.assertEqual(bpy.ops.humanoid.enter_pose_mode(), {'FINISHED'})
            self.assertEqual(bpy.context.mode, 'POSE')
            bpy.ops.object.mode_set(mode='OBJECT')
            settings.asset_use = 'ANIMATED'
            bpy.ops.humanoid.validate_character()
            self.assertTrue(any(row.code == 'animation' and row.status == 'ERROR' for row in settings.validation_results))
            rig.pose.bones['head'].keyframe_insert(data_path='rotation_quaternion', frame=1)
            self.assertFalse(inspect_character(self.root).has_animation)
            rig.pose.bones['head'].rotation_quaternion = (0.99, 0.1, 0, 0)
            rig.pose.bones['head'].keyframe_insert(data_path='rotation_quaternion', frame=10)
            self.assertTrue(inspect_character(self.root).has_animation)
        finally:
            humanoid_blender.unregister()

    def test_idle_moves_upper_body_loops_and_preserves_existing_action(self):
        from humanoid_blender.animation import add_idle, action_curves
        rig = add_basic_rig(self.root, bpy.context)
        self.scene.render.fps = 30
        self.scene.render.fps_base = 1.001
        action, end = add_idle(self.root, self.scene)
        period = 4 * self.scene.render.fps / self.scene.render.fps_base
        for curve in action_curves(action, getattr(rig.animation_data, 'action_slot', None)):
            self.assertAlmostEqual(curve.keyframe_points[-1].co.x, 1 + period, places=4)
            self.assertAlmostEqual(curve.evaluate(12), curve.evaluate(12 + period), places=5)
        self.scene.frame_set(1)
        first = rig.pose.bones['head'].matrix.copy()
        foot = rig.pose.bones['foot.left'].matrix.copy()
        self.scene.frame_set(60)
        self.assertNotEqual(first, rig.pose.bones['head'].matrix)
        self.assertEqual(foot, rig.pose.bones['foot.left'].matrix)
        self.assertTrue(inspect_character(self.root).has_animation)
        actions = set(bpy.data.actions)
        with self.assertRaisesRegex(ValueError, 'Existing animation'):
            add_idle(self.root, self.scene)
        self.assertEqual(rig.animation_data.action, action)
        self.assertEqual(actions, set(bpy.data.actions))

    def test_idle_rejects_pose_and_rolls_back_creation_failure(self):
        from humanoid_blender.animation import add_idle, action_curves
        rig = add_basic_rig(self.root, bpy.context)
        bone = rig.pose.bones['head']
        bone.rotation_quaternion = (0.99, 0.1, 0, 0)
        with self.assertRaisesRegex(ValueError, 'rest pose'):
            add_idle(self.root, self.scene)
        bone.rotation_quaternion = (1, 0, 0, 0)
        before = set(bpy.data.actions)
        with patch('mathutils.Quaternion', side_effect=RuntimeError('injected failure')):
            with self.assertRaisesRegex(RuntimeError, 'injected failure'):
                add_idle(self.root, self.scene)
        self.assertEqual(before, set(bpy.data.actions))
        self.assertIsNone(rig.animation_data)

    def test_visible_mesh_motion_and_preview_controls(self):
        from humanoid_blender.animation import action_curves
        import humanoid_blender
        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.target = self.root
            rig = add_basic_rig(self.root, bpy.context)
            rig.data.pose_position = 'REST'
            self.scene.use_preview_range = True
            self.scene.frame_preview_start = self.scene.frame_preview_end = 1
            self.assertEqual(bpy.ops.humanoid.generate_idle(), {'FINISHED'})
            self.assertFalse(self.scene.use_preview_range)
            self.assertEqual(rig.data.pose_position, 'POSE')

            def points(part):
                obj = next(o for o in self.root.children if o.get('part_name') == part)
                evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
                return [evaluated.matrix_world @ v.co for v in evaluated.data.vertices]

            self.scene.frame_set(1)
            hand, foot = points('hand.left'), points('foot.left')
            self.assertEqual(bpy.ops.humanoid.preview_idle(), {'FINISHED'})
            scale = self.scene.unit_settings.scale_length
            self.assertGreater(max((a-b).length for a, b in zip(hand, points('hand.left'))) * scale, 0.02)
            self.assertLess(max((a-b).length for a, b in zip(foot, points('foot.left'))) * scale, 1e-5)
            settings.asset_use = 'ANIMATED'
            bpy.ops.humanoid.prepare_materials()
            bpy.ops.humanoid.validate_character()
            self.assertFalse(any(row.status == 'ERROR' for row in settings.validation_results))
            rig.data.pose_position = 'REST'
            bpy.ops.humanoid.validate_character()
            self.assertTrue(any(row.code == 'animation' and row.status == 'ERROR' for row in settings.validation_results))
            for curve in action_curves(rig.animation_data.action, getattr(rig.animation_data, 'action_slot', None)):
                curve.mute = True
            self.assertFalse(inspect_character(self.root).has_animation)
        finally:
            humanoid_blender.unregister()

    def test_box_uses_shared_generation_and_static_validation(self):
        import humanoid_blender
        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.object_type = 'box'
            settings.box_width_cm = 200
            self.assertEqual(bpy.ops.humanoid.generate_blockout(), {'FINISHED'})
            root = settings.target
            self.assertEqual(root['object_type'], 'box')
            self.assertEqual(len(root.children), 1)
            self.assertEqual(settings.asset_use, 'STATIC')
            self.assertAlmostEqual(root.children[0].dimensions.x, 2)
            bpy.ops.humanoid.prepare_materials()
            bpy.ops.humanoid.validate_character()
            self.assertFalse(any(row.status == 'ERROR' for row in settings.validation_results))
            with self.assertRaisesRegex(ValueError, 'static object'):
                add_basic_rig(root, bpy.context)
        finally:
            humanoid_blender.unregister()

    def test_validation_reports_missing_target_and_zero_influence(self):
        from humanoid_blender.animation import add_idle, action_curves
        rig = add_basic_rig(self.root, bpy.context)
        action, _ = add_idle(self.root, self.scene)
        rig.animation_data.action_influence = 0
        self.assertTrue(any('influence' in e for e in inspect_character(self.root).animation_errors))
        rig.animation_data.action_influence = 1
        action_curves(action, getattr(rig.animation_data, 'action_slot', None))[0].data_path = 'pose.bones["missing"].rotation_quaternion'
        self.assertTrue(any('target' in e for e in inspect_character(self.root).animation_errors))
        action_curves(action, getattr(rig.animation_data, 'action_slot', None))[1].keyframe_points[0].co.y = float('nan')
        self.assertTrue(any('non-finite' in e for e in inspect_character(self.root).animation_errors))

    def test_validation_ignores_unassigned_action_slots(self):
        from humanoid_blender.animation import add_idle
        rig = add_basic_rig(self.root, bpy.context)
        action, _ = add_idle(self.root, self.scene)
        if not hasattr(action, 'slots'):
            self.skipTest('requires layered actions')
        animated_slot = rig.animation_data.action_slot
        empty_slot = action.slots.new('OBJECT', 'Unanimated')
        rig.animation_data.action_slot = empty_slot
        self.assertFalse(inspect_character(self.root).has_animation)
        rig.animation_data.action_slot = animated_slot
        self.assertTrue(inspect_character(self.root).has_animation)

    def test_operator_capabilities_follow_selected_asset(self):
        import humanoid_blender
        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.object_type = 'box'
            bpy.ops.humanoid.generate_blockout()
            self.assertFalse(bpy.ops.humanoid.add_basic_rig.poll())
            self.assertFalse(bpy.ops.humanoid.generate_idle.poll())
            settings.target = self.root
            self.assertTrue(bpy.ops.humanoid.add_basic_rig.poll())
            self.assertFalse(bpy.ops.humanoid.generate_idle.poll())
            bpy.ops.humanoid.add_basic_rig()
            self.assertFalse(bpy.ops.humanoid.add_basic_rig.poll())
            self.assertTrue(bpy.ops.humanoid.generate_idle.poll())
            self.root['object_type'] = 'missing_provider'
            self.assertFalse(bpy.ops.humanoid.add_basic_rig.poll())
            self.assertFalse(bpy.ops.humanoid.generate_idle.poll())
        finally:
            humanoid_blender.unregister()

    def test_invalid_provider_is_rejected_before_scene_changes(self):
        import humanoid_blender
        from types import SimpleNamespace
        from object_core.objects import OBJECT_TYPES
        humanoid_blender.register()
        try:
            settings = self.scene.humanoid_settings
            settings.object_type = 'box'
            before = set(bpy.data.objects)
            invalid = SimpleNamespace(key='box', label='Broken Box', parameters=(),
                                      supports_rig=False, supports_idle=True,
                                      uses_skin_weights=False,
                                      mesh=lambda values: self.fail('invalid provider generated a mesh'))
            with patch.dict(OBJECT_TYPES, {'box': invalid}):
                with self.assertRaisesRegex(RuntimeError, 'idle support requires rig support'):
                    bpy.ops.humanoid.generate_blockout()
            self.assertEqual(set(bpy.data.objects), before)
        finally:
            humanoid_blender.unregister()

    def test_nonhumanoid_provider_rigs_animates_and_exports(self):
        from types import SimpleNamespace
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from object_core.objects import OBJECT_TYPES, get_provider
        from object_core.models.skeleton import Bone, Skeleton
        from object_core.animation.idle import IdleClip, RotationTrack
        from humanoid_blender.animation import add_idle
        from humanoid_blender.materials import prepare_materials
        from humanoid_blender.targets import get_adapter
        box = get_provider('box')
        values = {p.key: p.default for p in box.parameters}
        root = create_character(box.mesh(values), name='Rotor', scene=self.scene)
        root['object_type'] = 'test_rotor'
        part = root.children[0]
        del part['body_part']
        provider = SimpleNamespace(
            key='test_rotor', label='Rotor', parameters=(), mesh=box.mesh,
            supports_rig=True, supports_idle=True, uses_skin_weights=False,
            skeleton=lambda values: Skeleton((Bone('spindle', (0, 0, 0), (0, 0, 100), part_name='box'),)),
            idle=lambda duration, strength: IdleClip(duration, (
                RotationTrack('spindle', (0, 0, 1), ((0, 0), (duration/2, 0.5), (duration, 0))),)))
        with patch.dict(OBJECT_TYPES, {provider.key: provider}):
            rig = add_basic_rig(root, bpy.context)
            add_idle(root, self.scene)
            self.scene.frame_set(1)
            before = rig.pose.bones['spindle'].matrix.copy()
            self.scene.frame_set(49)
            self.assertNotEqual(before, rig.pose.bones['spindle'].matrix)
            self.assertTrue(inspect_character(root).has_animation)
            prepare_materials(root)
            with TemporaryDirectory() as directory:
                result = get_adapter('GODOT').export(root, bpy.context, Path(directory) / 'rotor.glb')
                self.assertTrue(result.success, result.issues)

    def test_legacy_humanoid_root_remains_supported(self):
        from humanoid_blender.workflow import find_character
        self.root['generator'] = 'humanoid_blockout'
        for part in self.root.children:
            del part['part_name']
        rig = add_basic_rig(self.root, bpy.context)
        self.assertEqual(find_character(rig), self.root)