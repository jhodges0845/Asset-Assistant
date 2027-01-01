# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify generated animation libraries survive engine export."""

import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

try:
    import bpy
except ModuleNotFoundError:
    bpy = None

from blender_adapter.adapter import create_character
from blender_adapter.animation import (
    action_curves,
    add_idle,
    add_run,
    add_locomotion,
    activate_generated_action,
    clip_export_name,
    generated_action,
    generated_actions,
    set_clip_export_name,
)
from blender_adapter.materials import prepare_materials
from blender_adapter.self_rigged_accessory import create_self_rigged_gauntlet
from blender_adapter.targets import _stage_generated_animation_tracks, asset_objects, get_adapter
from blender_adapter.workflow import add_basic_rig
from object_core.objects import get_provider


def read_glb(path):
    data = Path(path).read_bytes()
    magic, version, length = struct.unpack_from('<4sII', data)
    assert magic == b'glTF' and version == 2 and length == len(data)
    size, kind = struct.unpack_from('<II', data, 12)
    assert kind == 0x4E4F534A
    return json.loads(data[20:20 + size].decode('utf8'))


def fbx_key_durations(path):
    from io_scene_fbx import parse_fbx
    tree, _ = parse_fbx.parse(str(path))
    durations = set()
    def visit(element):
        if element.id == b'KeyTime' and element.props and len(element.props[0]):
            times = element.props[0]
            durations.add(round((max(times) - min(times)) / 46186158000, 5))
        for child in element.elems:
            visit(child)
    visit(tree)
    return durations


def animation_duration(document, animation):
    """Return the longest exported animation input time in seconds."""
    accessors = document['accessors']
    maxima = []
    for sampler in animation.get('samplers', []):
        accessor = accessors[sampler['input']]
        values = accessor.get('max', ())
        if values:
            maxima.append(float(values[0]))
    if not maxima:
        raise AssertionError('Exported animation has no time accessor maxima.')
    return max(maxima)


@unittest.skipIf(bpy is None, 'requires Blender; use scripts/test_blender.py')
class AnimationExportTests(unittest.TestCase):
    def setUp(self):
        self.previous_scene = bpy.context.window.scene
        self.before = {name: set(getattr(bpy.data, name)) for name in
                       ('objects', 'meshes', 'armatures', 'collections', 'materials', 'images', 'actions')}
        self.scene = bpy.data.scenes.new('AnimationExportTest')
        bpy.context.window.scene = self.scene
        provider = get_provider('human')
        values = {field.key: field.default for field in provider.parameters}
        self.root = create_character(provider.mesh(values), name='AnimatedHuman', scene=self.scene)
        self.root['object_type'] = provider.key
        for key, value in values.items():
            self.root[key] = value
        self.rig = add_basic_rig(self.root, bpy.context)
        prepare_materials(self.root)
        generated_images = set(bpy.data.images) - self.before['images']
        self.assertTrue(generated_images)
        self.assertTrue(all(image.packed_file or getattr(image, 'packed_files', ())
                            for image in generated_images))
        self.temp = TemporaryDirectory()

    def tearDown(self):
        if bpy.context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.window.scene = self.previous_scene
        bpy.data.scenes.remove(self.scene)
        for name, original in self.before.items():
            data = getattr(bpy.data, name)
            for item in set(data) - original:
                data.remove(item, do_unlink=True)
        self.temp.cleanup()

    def _generate_library(self):
        add_idle(self.root, self.scene)
        add_locomotion(self.root, self.scene)
        return activate_generated_action(self.root, 'Idle')

    def test_generated_clips_define_every_bone_rotation(self):
        self._generate_library()
        expected = {bone.path_from_id('rotation_quaternion') for bone in self.rig.pose.bones}
        self.assertTrue(expected)

        for clip_name in ('Idle', 'Walk'):
            action = generated_action(self.root, clip_name)
            self.assertIsNotNone(action)
            slot = action.slots[0] if hasattr(action, 'slots') and len(action.slots) else None
            paths = {curve.data_path for curve in action_curves(action, slot)}
            self.assertTrue(expected.issubset(paths),
                            clip_name + ' must explicitly define every bone rotation to prevent cross-clip pose leakage.')

    def test_generated_actions_ignore_stale_action_with_reused_rig_name(self):
        self._generate_library()
        self.assertTrue(self.rig.get('asset_assistant_rig_id'))
        stale = bpy.data.actions.new('Stale.Rig.Idle')
        stale['asset_assistant_generated'] = True
        stale['asset_assistant_rig'] = self.rig.name
        stale['asset_assistant_rig_id'] = 'stale-deleted-rig'
        stale['asset_assistant_clip'] = 'Idle'

        owned = generated_actions(self.root)

        self.assertNotIn(stale, owned)
        self.assertEqual({action.get('asset_assistant_clip') for action in owned}, {'Idle', 'Walk'})

    def test_component_owned_rig_does_not_disable_base_clip_staging(self):
        active = self._generate_library()
        component_root, _record = create_self_rigged_gauntlet(self.root)
        component_rig = next(child for child in component_root.children if child.type == 'ARMATURE')
        component_action = component_rig.animation_data.action
        self.assertIsNotNone(component_action)
        self.assertTrue(component_action.get('asset_assistant_component_animation'))
        self.assertEqual(2, len([obj for obj in asset_objects(self.root) if obj.type == 'ARMATURE']))

        with _stage_generated_animation_tracks(self.root) as staged:
            self.assertTrue(staged)
            self.assertEqual({'Idle', 'Walk'}, {track.name for track in self.rig.animation_data.nla_tracks})
            self.assertIs(component_rig.animation_data.action, component_action)
            self.assertEqual(0, len(component_rig.animation_data.nla_tracks))

        self.assertIs(self.rig.animation_data.action, active)
        self.assertEqual(0, len(self.rig.animation_data.nla_tracks))
        self.assertIs(component_rig.animation_data.action, component_action)

    def test_zero_based_staging_restores_actions_when_export_fails(self):
        self.scene.frame_start = 37
        active = self._generate_library()
        before = set(bpy.data.actions)
        slot = getattr(self.rig.animation_data, 'action_slot', None)
        def snapshot(action):
            return tuple((tuple(key.co), tuple(key.handle_left), tuple(key.handle_right))
                         for curve in action_curves(action, action.slots[0] if hasattr(action, 'slots') else None)
                         for key in curve.keyframe_points)
        originals = {action: snapshot(action) for action in generated_actions(self.root)}
        with self.assertRaisesRegex(RuntimeError, 'simulated exporter failure'):
            with _stage_generated_animation_tracks(self.root, zero_start=True) as staged:
                self.assertTrue(staged)
                for track in self.rig.animation_data.nla_tracks:
                    copied = track.strips[0].action
                    self.assertNotIn(copied, before)
                    self.assertAlmostEqual(copied.frame_range[0], 0.)
                raise RuntimeError('simulated exporter failure')
        self.assertEqual(set(bpy.data.actions), before)
        self.assertIs(self.rig.animation_data.action, active)
        self.assertEqual(getattr(self.rig.animation_data, 'action_slot', None), slot)
        self.assertEqual(len(self.rig.animation_data.nla_tracks), 0)
        for action, keys in originals.items():
            self.assertEqual(snapshot(action), keys)

    def test_all_generated_clips_are_exported_to_glb(self):
        active = self._generate_library()
        unrelated = active.copy()
        unrelated.name = 'UnassignedArtistTake'
        for key in list(unrelated.keys()):
            if key.startswith('asset_assistant_'):
                del unrelated[key]
        adapter = get_adapter('GODOT', asset_use='ANIMATED')
        path = Path(self.temp.name) / 'library.glb'

        result = adapter.export(self.root, bpy.context, path)

        self.assertTrue(result.success, result.issues)
        document = read_glb(result.filepath)
        animations = document.get('animations', [])
        self.assertEqual(len(animations), 2)
        self.assertEqual({animation.get('name') for animation in animations}, {'Idle', 'Walk'})
        durations = sorted(animation_duration(document, animation) for animation in animations)
        self.assertAlmostEqual(durations[0], 1.2, delta=1e-5)
        self.assertAlmostEqual(durations[1], 4.0, delta=1e-5)
        self.assertIs(bpy.data.actions.get('UnassignedArtistTake'), unrelated)
        self.assertIs(self.rig.animation_data.action, active)
        self.assertEqual(len(self.rig.animation_data.nla_tracks), 0)

    def _registered_json_action(self):
        from blender_adapter.animation_json_ui import (_ANIMATION_SCHEMA, _rig_signature,
                                                       create_action_from_payload, validate_animation_payload)
        from blender_adapter.animation_records import animation_record
        add_idle(self.root, self.scene)
        idle = generated_action(self.root, 'Idle')
        bone = self.rig.pose.bones['head']
        payload = {
            'schema': _ANIMATION_SCHEMA,
            'target': {'rig_signature': _rig_signature(self.rig)},
            'clip': {'name': 'JSON Artist Motion', 'fps': self.scene.render.fps / self.scene.render.fps_base,
                     'looping': True},
            'keyframes': [
                {'frame': f, 'bones': {bone.name: {'rotation_quaternion': q, 'location': loc}}}
                for f, q, loc in [(1, [1, 0, 0, 0], [0, 0, 0]),
                                  (12, [0.9968017063, 0.079914694, 0, 0], [0.015, 0, 0]),
                                  (24, [1, 0, 0, 0], [0, 0, 0])]]
        }
        action = create_action_from_payload(self.root, self.rig, self.scene,
                                            validate_animation_payload(payload, self.rig))
        self.assertTrue(action.use_fake_user)
        self.assertTrue(animation_record(action).looping)
        self.assertTrue(all(any(mod.type == 'CYCLES' for mod in curve.modifiers)
                            for curve in action_curves(action, action.slots[0])))
        return idle, action

    @staticmethod
    def _action_snapshot(action):
        return (action.name, action.use_fake_user, tuple(sorted((k, str(action[k])) for k in action.keys())),
                tuple((curve.data_path, curve.array_index, curve.mute,
                       tuple((tuple(key.co), tuple(key.handle_left), tuple(key.handle_right),
                              key.interpolation) for key in curve.keyframe_points),
                       tuple(mod.type for mod in curve.modifiers))
                      for slot in action.slots for curve in action_curves(action, slot)))

    def test_registered_json_artist_action_godot_library_and_restore(self):
        idle, artist = self._registered_json_action()
        raw = idle.copy()
        raw.name = 'Unrelated Unassigned Artist Take'
        for key in list(raw.keys()):
            if key.startswith('asset_assistant_'):
                del raw[key]
        original_actions = set(bpy.data.actions)
        snapshots = {action: self._action_snapshot(action) for action in (idle, artist, raw)}
        rig_data = self.rig.animation_data
        active_slot = rig_data.action_slot
        frame_state = (self.scene.frame_start, self.scene.frame_end,
                       self.scene.frame_current, self.scene.frame_subframe)
        def pose_snapshot():
            return tuple((bone.name, bone.rotation_mode, tuple(bone.location), tuple(bone.scale),
                          tuple(bone.rotation_quaternion), tuple(bone.rotation_euler),
                          tuple(bone.rotation_axis_angle), tuple(tuple(row) for row in bone.matrix_basis))
                         for bone in self.rig.pose.bones)
        pose_before = pose_snapshot()
        adapter = get_adapter('GODOT', asset_use='ANIMATED')
        for extension in ('glb', 'gltf'):
            directory = Path(self.temp.name) / extension
            directory.mkdir()
            result = adapter.export(self.root, bpy.context, directory / ('library.' + extension))
            self.assertTrue(result.success, result.issues)
            document = (read_glb(result.filepath) if extension == 'glb'
                        else json.loads(Path(result.filepath).read_text(encoding='utf-8')))
            clips = document.get('animations', [])
            self.assertEqual({clip['name'] for clip in clips}, {'Idle', 'JSON Artist Motion'})
            new = next(clip for clip in clips if clip['name'] == 'JSON Artist Motion')
            self.assertEqual({channel['target']['path'] for channel in new['channels']}, {'translation', 'rotation'})
            self.assertAlmostEqual(animation_duration(document, new), 23.0 / self.scene.render.fps, delta=1e-5)
            self.assertEqual(set(bpy.data.actions), original_actions)
            self.assertIs(rig_data.action, artist)
            self.assertEqual(rig_data.action_slot, active_slot)
            self.assertEqual(len(rig_data.nla_tracks), 0)
            self.assertEqual(pose_snapshot(), pose_before)
            self.assertEqual((self.scene.frame_start, self.scene.frame_end,
                              self.scene.frame_current, self.scene.frame_subframe), frame_state)
            for action, snapshot in snapshots.items():
                self.assertEqual(self._action_snapshot(action), snapshot)
        # Simulate a staging/export failure AFTER a source pose channel has
        # been touched. This exercises the adapter's real finally path.
        from contextlib import contextmanager
        from unittest.mock import patch
        @contextmanager
        def interrupted_staging(*args, **kwargs):
            with _stage_generated_animation_tracks(*args, **kwargs):
                self.rig.pose.bones['torso'].location.x += 0.25
                raise RuntimeError("simulated pose-changing exporter failure")
                yield
        failed_path = Path(self.temp.name) / 'failed.glb'
        with patch('blender_adapter.targets._stage_generated_animation_tracks', interrupted_staging):
            failed = adapter.export(self.root, bpy.context, failed_path)
        self.assertFalse(failed.success)
        self.assertFalse(failed_path.exists())
        self.assertIn('simulated pose-changing exporter failure', ' '.join(issue.message for issue in failed.issues))
        self.assertEqual(pose_snapshot(), pose_before)
        self.assertEqual((self.scene.frame_start, self.scene.frame_end,
                          self.scene.frame_current, self.scene.frame_subframe), frame_state)
        self.assertIs(rig_data.action, artist)
        self.assertEqual(rig_data.action_slot, active_slot)
        self.assertEqual(len(rig_data.nla_tracks), 0)
        self.assertEqual(set(bpy.data.actions), original_actions)
        for action, snapshot in snapshots.items():
            self.assertEqual(self._action_snapshot(action), snapshot)
        # The reimport exercises the actual Blender glTF importer, not just a JSON parse.
        before_objects = set(bpy.data.objects)
        before_actions = set(bpy.data.actions)
        self.assertEqual(bpy.ops.import_scene.gltf(filepath=str(Path(self.temp.name) / 'gltf' / 'library.gltf')),
                         {'FINISHED'})
        imported = set(bpy.data.actions) - before_actions
        self.assertEqual(len(imported), 2)
        imported_rigs = [obj for obj in set(bpy.data.objects) - before_objects if obj.type == 'ARMATURE']
        self.assertEqual(len(imported_rigs), 1)
        self.assertEqual({track.name for track in imported_rigs[0].animation_data.nla_tracks},
                         {'Idle', 'JSON Artist Motion'})
        self.assertEqual(self._action_snapshot(artist), snapshots[artist])
        self.assertEqual(self._action_snapshot(raw), snapshots[raw])

    def test_registered_artist_staging_failures_preserve_actions(self):
        from blender_adapter.targets import _registered_godot_library
        idle, artist = self._registered_json_action()
        data = self.rig.animation_data
        slot = data.action_slot
        all_before = set(bpy.data.actions)
        before = {action: self._action_snapshot(action) for action in (idle, artist)}
        library = _registered_godot_library(self.root, can_author=True)
        self.assertEqual(set(library), {idle, artist})
        with self.assertRaisesRegex(RuntimeError, 'simulated exporter failure'):
            with _stage_generated_animation_tracks(self.root, zero_start=True, actions=library):
                self.assertEqual({track.name for track in data.nla_tracks}, {'Idle', 'JSON Artist Motion'})
                raise RuntimeError('simulated exporter failure')
        self.assertEqual(set(bpy.data.actions), all_before)
        self.assertIs(data.action, artist)
        self.assertEqual(data.action_slot, slot)
        self.assertEqual(len(data.nla_tracks), 0)
        for action, snapshot in before.items():
            self.assertEqual(self._action_snapshot(action), snapshot)
        # Reject a newly shared Action and retain every binding.
        other = bpy.data.objects.new('Unrelated Action Owner', None)
        self.scene.collection.objects.link(other)
        other.animation_data_create().action = artist
        with self.assertRaisesRegex(ValueError, 'shared with another object'):
            _registered_godot_library(self.root, can_author=True)
        self.assertIs(other.animation_data.action, artist)
        self.assertIs(data.action, artist)
        other.animation_data_clear()
        old_fps = self.scene.render.fps
        self.scene.render.fps = old_fps + 1
        try:
            with self.assertRaisesRegex(RuntimeError, 'FPS differs'):
                _registered_godot_library(self.root, can_author=True)
        finally:
            self.scene.render.fps = old_fps
        track = data.nla_tracks.new()
        try:
            with self.assertRaisesRegex(RuntimeError, 'Existing NLA'):
                _registered_godot_library(self.root, can_author=True)
            self.assertEqual(tuple(data.nla_tracks), (track,))
        finally:
            data.nla_tracks.remove(track)
        self.assertEqual(set(bpy.data.actions), all_before)
        for action, snapshot in before.items():
            self.assertEqual(self._action_snapshot(action), snapshot)

    def test_json_artist_clip_checkpoint_survives_inactive(self):
        from blender_adapter.animation_names_ui import _activate_action
        from pathlib import Path
        import subprocess
        idle, artist = self._registered_json_action()
        name = artist.name
        _activate_action(self.root, idle, self.scene)
        self.assertTrue(artist.use_fake_user)
        checkpoint = Path(self.temp.name) / 'inactive-artist.blend'
        self.assertEqual(bpy.ops.wm.save_as_mainfile(filepath=str(checkpoint), copy=True), {'FINISHED'})
        source = str(Path(__file__).resolve().parents[2])
        expression = (
            'import bpy,sys; sys.path.insert(0,' + repr(source) + '); '
            'from blender_adapter.animation_records import animation_record; '
            'a=bpy.data.actions[' + repr(name) + ']; '
            'assert a.use_fake_user and animation_record(a).looping; '
            'print("INACTIVE_JSON_ARTIST_REOPEN_OK")')
        result = subprocess.run([bpy.app.binary_path, '--background', '--disable-autoexec', str(checkpoint),
                                 '--python-exit-code', '1', '--python-expr', expression],
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('INACTIVE_JSON_ARTIST_REOPEN_OK', result.stdout)

    def test_artist_export_name_is_written_to_glb(self):
        self._generate_library()
        action = set_clip_export_name(self.root, 'Walk', 'Sneak')
        self.assertEqual(clip_export_name(action), 'Sneak')
        adapter = get_adapter('GODOT', asset_use='ANIMATED')
        path = Path(self.temp.name) / 'renamed.glb'

        result = adapter.export(self.root, bpy.context, path)

        self.assertTrue(result.success, result.issues)
        names = {animation.get('name') for animation in read_glb(result.filepath).get('animations', [])}
        self.assertEqual(names, {'Idle', 'Sneak'})

    def test_all_generated_clips_are_named_in_unity_fbx(self):
        active = self._generate_library()
        add_run(self.root, self.scene)
        activate_generated_action(self.root, 'Idle')
        timing = (self.scene.render.fps, self.scene.frame_start, self.scene.frame_end,
                  self.scene.frame_current, self.scene.frame_subframe)
        actions_before = set(bpy.data.actions)
        adapter = get_adapter('UNITY', asset_use='ANIMATED')
        path = Path(self.temp.name) / 'library.fbx'

        result = adapter.export(self.root, bpy.context, path)

        self.assertTrue(result.success, result.issues)
        payload = Path(result.filepath).read_bytes()
        self.assertIn(b'Idle', payload)
        self.assertIn(b'Walk', payload)
        self.assertIn(1.2, fbx_key_durations(path))
        self.assertIn(0.72, fbx_key_durations(path))
        self.assertIs(self.rig.animation_data.action, active)
        self.assertEqual(len(self.rig.animation_data.nla_tracks), 0)
        self.assertEqual(set(bpy.data.actions), actions_before)
        self.assertEqual((self.scene.render.fps, self.scene.frame_start, self.scene.frame_end,
                          self.scene.frame_current, self.scene.frame_subframe), timing)

    def test_unreal_writes_model_and_one_fbx_per_generated_clip(self):
        active = self._generate_library()
        add_run(self.root, self.scene)
        activate_generated_action(self.root, 'Idle')
        timing = (self.scene.render.fps, self.scene.frame_start, self.scene.frame_end,
                  self.scene.frame_current, self.scene.frame_subframe)
        actions_before = set(bpy.data.actions)
        adapter = get_adapter('UNREAL', asset_use='ANIMATED')
        path = Path(self.temp.name) / 'Human_Unreal.fbx'
        mesh_names = tuple(obj.name.encode('utf8') for obj in asset_objects(self.root) if obj.type == 'MESH')

        result = adapter.export(self.root, bpy.context, path)

        self.assertTrue(result.success, result.issues)
        model = Path(result.filepath)
        idle = model.with_name(model.stem + '_Idle.fbx')
        walk = model.with_name(model.stem + '_Walk.fbx')
        for exported in (model, idle, walk):
            self.assertTrue(exported.is_file())
            self.assertGreater(exported.stat().st_size, 0)

        model_payload = model.read_bytes()
        self.assertTrue(mesh_names)
        for name in mesh_names:
            self.assertIn(name, model_payload)
        self.assertIn(self.rig.name.encode('utf8'), model_payload)
        self.assertIn(b'Geometry', model_payload)
        self.assertIn(b'Deformer', model_payload)
        self.assertIn(b'Cluster', model_payload)

        idle_payload = idle.read_bytes()
        walk_payload = walk.read_bytes()
        for payload in (idle_payload, walk_payload):
            self.assertIn(self.rig.name.encode('utf8'), payload)
            self.assertIn(b'Geometry', payload)
            self.assertIn(b'Deformer', payload)
            self.assertIn(b'Cluster', payload)
            self.assertIn(b'AnimationStack', payload)
            self.assertIn(b'AnimationCurve', payload)
            for name in mesh_names:
                self.assertIn(name, payload)
        self.assertIn(1.2, fbx_key_durations(walk))
        self.assertIn(0.72, fbx_key_durations(model.with_name(model.stem + '_Run.fbx')))
        self.assertFalse(idle.with_suffix('.fbm').exists())
        self.assertFalse(walk.with_suffix('.fbm').exists())
        self.assertIs(self.rig.animation_data.action, active)
        self.assertEqual(len(self.rig.animation_data.nla_tracks), 0)
        self.assertEqual(set(bpy.data.actions), actions_before)
        self.assertEqual((self.scene.render.fps, self.scene.frame_start, self.scene.frame_end,
                          self.scene.frame_current, self.scene.frame_subframe), timing)


if __name__ == '__main__':
    unittest.main()
