# SPDX-License-Identifier: GPL-3.0-or-later
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None

from blender_adapter.animation import generated_action


@unittest.skipIf(bpy is None, "requires Blender; use scripts/test_blender.py")
class AvianAnimationBlenderTests(unittest.TestCase):
    def setUp(self):
        import blender_adapter as addon
        self.addon = addon
        self.previous_scene = bpy.context.window.scene
        self.scene = bpy.data.scenes.new("AvianAnimationTest")
        bpy.context.window.scene = self.scene
        self.before = {name: set(getattr(bpy.data, name)) for name in
                       ("objects", "meshes", "armatures", "collections", "actions")}
        addon.register()

        settings = self.scene.humanoid_settings
        settings.object_type = "avian"
        self.assertEqual(bpy.ops.humanoid.generate_blockout(), {"FINISHED"})
        self.root = settings.target
        self.assertEqual(bpy.ops.humanoid.add_basic_rig(), {"FINISHED"})
        self.settings = settings

    def tearDown(self):
        self.addon.unregister()
        bpy.context.window.scene = self.previous_scene
        bpy.data.scenes.remove(self.scene)
        for name, original in self.before.items():
            data = getattr(bpy.data, name)
            for item in set(data) - original:
                data.remove(item, do_unlink=True)

    def test_idle_walk_and_flight_generate_as_separate_editable_actions(self):
        self.settings.animation_clip = "IDLE"
        self.assertTrue(bpy.ops.humanoid.select_animation_clip.poll())
        self.assertEqual(bpy.ops.humanoid.select_animation_clip(), {"FINISHED"})
        idle = generated_action(self.root, "Idle")
        self.assertIsNotNone(idle)

        self.settings.animation_clip = "WALK"
        self.settings.walk_duration = 1.2
        self.settings.walk_strength = 1.0
        self.assertTrue(bpy.ops.humanoid.select_animation_clip.poll())
        self.assertEqual(bpy.ops.humanoid.select_animation_clip(), {"FINISHED"})
        walk = generated_action(self.root, "Walk")
        self.assertIsNotNone(walk)
        from blender_adapter.core import AVIAN_WALK_REVISION_PROPERTY
        self.assertNotIn(AVIAN_WALK_REVISION_PROPERTY,walk)
        self.assertIsNone(generated_action(self.root, "Flight"))

        self.settings.animation_clip = "FLIGHT"
        self.settings.walk_duration = 0.9
        self.settings.walk_strength = 1.0
        self.assertTrue(bpy.ops.humanoid.select_animation_clip.poll())
        self.assertEqual(bpy.ops.humanoid.select_animation_clip(), {"FINISHED"})
        flight = generated_action(self.root, "Flight")
        self.assertIsNotNone(flight)
        self.assertIsNot(idle, walk)
        self.assertIsNot(walk, flight)
        self.assertEqual(walk.get("asset_assistant_export_name"), "Walk")
        self.assertEqual(flight.get("asset_assistant_export_name"), "Flight")

        rig = next(obj for obj in self.root.children if obj.type == "ARMATURE")
        self.assertIs(rig.animation_data.action, flight)
        self.assertGreater(flight.frame_range[1], flight.frame_range[0])
        # Reuse already-created actions: no generator reset may mask stale crouch.
        for action in (walk, idle, walk, flight, idle):
            rig.animation_data.action = action
            self.scene.frame_set(3)
            bpy.context.view_layer.update()
            from mathutils import Euler
            from object_core.providers.avian_posture import COMPACT_FOLD_ROTATIONS
            expected = {}
            for name, axis, angle in COMPACT_FOLD_ROTATIONS:
                expected.setdefault(name, [0.,0.,0.])['xyz'.index(axis)] = angle
            for name, angles in expected.items():
                target = Euler(angles, 'XYZ').to_quaternion()
                actual = rig.pose.bones[name].rotation_quaternion
                difference = 1-abs(target.dot(actual))
                if action in (walk, idle):
                    self.assertLess(abs(difference),1e-6)
                else:
                    self.assertGreater(difference,.001)
            offset = rig.pose.bones['root'].location.length
            if action == walk:
                self.assertGreater(offset, .001)
            else:
                self.assertLess(offset, 1e-7)


    def test_explicit_revised_default_walk_ui_does_not_replace_artist_or_existing_actions(self):
        # Test-only binding eligibility patch: verifies registered UI behavior,
        # not authority to launch a Godot runtime.
        from unittest.mock import patch
        from blender_adapter import precision_avian_grid_host as host
        from blender_adapter.core import AVIAN_WALK_REVISION_PROPERTY,AVIAN_WALK_V2
        self.settings.output_target="GODOT"
        self.settings.walk_duration=1.2
        self.settings.walk_strength=1.0
        self.assertFalse(bpy.ops.humanoid.generate_revised_avian_walk.poll())
        rig=next(obj for obj in self.root.children if obj.type=="ARMATURE")
        with patch.object(host,"revised_default_available",return_value=True):
            self.assertTrue(bpy.ops.humanoid.generate_revised_avian_walk.poll())
            rig.animation_data_create()
            artist=bpy.data.actions.new("Artist Test Action");artist["test_marker"]="preserve"
            rig.animation_data.action=artist
            try:
                with self.assertRaisesRegex(RuntimeError,"Existing animation preserved"):
                    bpy.ops.humanoid.generate_revised_avian_walk()
                self.assertIs(rig.animation_data.action,artist)
                self.assertEqual(artist["test_marker"],"preserve")
                self.assertIsNone(generated_action(self.root,"Walk"))
            finally:
                rig.animation_data.action=None
                bpy.data.actions.remove(artist)
            self.assertEqual(bpy.ops.humanoid.generate_revised_avian_walk(),{"FINISHED"})
            walk=generated_action(self.root,"Walk")
            self.assertEqual(walk[AVIAN_WALK_REVISION_PROPERTY],AVIAN_WALK_V2)
            self.assertFalse(bpy.ops.humanoid.generate_revised_avian_walk.poll())
            self.settings.animation_clip="WALK"
            self.assertEqual(bpy.ops.humanoid.select_animation_clip(),{"FINISHED"})
            self.assertIs(generated_action(self.root,"Walk"),walk)

    def test_selected_walk_visibly_alternates_feet_at_30fps_without_running_idle(self):
        from math import floor
        from object_core.objects import get_provider
        from scripts.review_semantic_deformation import evaluated

        self.scene.render.fps = 30
        self.scene.render.fps_base = 1.
        rig = next(obj for obj in self.root.children if obj.type == 'ARMATURE')
        body = next(obj for obj in self.root.children if obj.type == 'MESH')
        provider = get_provider('avian')
        values = {param.key: param.default for param in provider.parameters}
        rest = provider.mesh(values).parts[0].vertices
        soles = {region.name: [i for i in region.vertex_indices if abs(rest[i][2]) < 1e-8]
                 for region in provider.anatomy(values).regions if region.name.startswith('leg.')}
        self.assertEqual(set(soles), {'leg.left', 'leg.right'})
        for kind in ('Idle', 'Walk', 'Idle', 'Walk'):
            self.settings.animation_clip = kind.upper()
            self.assertEqual(bpy.ops.humanoid.select_animation_clip(), {'FINISHED'})
            action = generated_action(self.root, kind)
            self.assertIs(rig.animation_data.action, action)
            start, end = action.frame_range
            if kind == 'Walk':
                self.assertAlmostEqual(end-start, 30 * self.settings.walk_duration, places=4)
            y = {side: [] for side in soles}
            z = {side: [] for side in soles}
            for i in range(65):
                frame = start + (end-start)*i/64
                self.scene.frame_set(floor(frame), subframe=frame % 1)
                points = evaluated(body)
                for side, indices in soles.items():
                    y[side].append(sum(points[j][1] for j in indices) / len(indices))
                    z[side].append(min(points[j][2] for j in indices))
            for side in soles:
                travel = max(y[side])-min(y[side])
                self.assertAlmostEqual(y[side][0], y[side][-1], places=5)
                if kind == 'Walk':
                    self.assertGreater(travel, 2.5)  # baseline used to move only 1.07 cm
                    self.assertGreater(max(z[side]), .65)
                else:
                    self.assertLess(travel, 1e-4)
                    self.assertLess(max(z[side]), 1e-4)
            if kind == 'Walk':
                for i in range(64):
                    self.assertLess(min(z['leg.left'][i], z['leg.right'][i]), .025)
                    self.assertAlmostEqual(z['leg.left'][i], z['leg.right'][(i+32)%64], places=4)
                    self.assertAlmostEqual(y['leg.left'][i], y['leg.right'][(i+32)%64], places=4)

    def test_run_remains_unavailable_to_avian(self):
        self.settings.animation_clip = "RUN"
        self.assertFalse(bpy.ops.humanoid.select_animation_clip.poll())

    def test_flight_option_is_not_available_to_human_provider(self):
        self.settings.animation_clip = "FLIGHT"
        self.assertTrue(bpy.ops.humanoid.select_animation_clip.poll())

        human_scene = bpy.data.scenes.new("HumanFlightCapabilityTest")
        try:
            bpy.context.window.scene = human_scene
            settings = human_scene.humanoid_settings
            settings.object_type = "human"
            self.assertEqual(bpy.ops.humanoid.generate_blockout(), {"FINISHED"})
            self.assertEqual(bpy.ops.humanoid.add_basic_rig(), {"FINISHED"})
            settings.animation_clip = "FLIGHT"
            self.assertFalse(bpy.ops.humanoid.select_animation_clip.poll())
        finally:
            bpy.context.window.scene = self.scene
            bpy.data.scenes.remove(human_scene)


if __name__ == "__main__":
    unittest.main()
