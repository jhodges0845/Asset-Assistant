# SPDX-License-Identifier: GPL-3.0-or-later
"""Human weighted surface and clip switching survive the actual GLB path."""
from tests.blender import test_canine_glb_playback as playback


class HumanGLBPlaybackTests(playback.CanineGLBPlaybackTests):
    provider_key = "human"
    run_duration = .72

    def test_idle_resets_root_after_each_contact_clip(self):
        import bpy
        from blender_adapter.animation import add_idle, add_locomotion, add_run, activate_generated_action
        provider = playback.get_provider('human')
        values = {p.key:p.default for p in provider.parameters}
        mesh = provider.mesh(values)
        root = playback.create_character(mesh, scene=self.scene,
            skeleton=provider.skeleton(values), skin_weights=provider.skin_weights(mesh,values))
        root['object_type'] = 'human'
        for key,value in values.items(): root[key] = value
        add_idle(root,self.scene)
        add_locomotion(root,self.scene)
        add_run(root,self.scene)
        rig = next(o for o in root.children if o.type=='ARMATURE')
        for label in ('Walk','Run'):
            activate_generated_action(root,label)
            self.scene.frame_set(37)
            bpy.context.view_layer.update()
            self.assertGreater(rig.pose.bones['root'].location.length,.01)
            activate_generated_action(root,'Idle')
            self.scene.frame_set(37)
            bpy.context.view_layer.update()
            self.assertLess(rig.pose.bones['root'].location.length,1e-8)

    def test_short_human_run_retains_nearby_contact_keys_in_actual_glb(self):
        """A supported 0.36 s Run has distinct liftoff keys only 0.0054 frames apart."""
        from bisect import bisect_left
        import json
        import struct
        from pathlib import Path
        from tempfile import TemporaryDirectory

        import bpy
        from mathutils import Quaternion
        from blender_adapter.animation import action_curves, add_run, set_clip_export_name

        def f32(number):
            return struct.unpack('<f', struct.pack('<f', number))[0]

        provider = playback.get_provider('human')
        values = {p.key: p.default for p in provider.parameters}
        mesh = provider.mesh(values)
        root = playback.create_character(mesh, scene=self.scene, skeleton=provider.skeleton(values),
                                         skin_weights=provider.skin_weights(mesh, values))
        root['object_type'] = 'human'
        for key, value in values.items():
            root[key] = value
        playback.prepare_materials(root)
        portable = provider.run(.36, 1., values=values)
        action, _ = add_run(root, self.scene, .36, 1.)
        set_clip_export_name(root, 'Run', 'Fast stride')
        rig = next(o for o in root.children if o.type == 'ARMATURE')
        slot = action.slots[0]
        curves = action_curves(action, slot)
        bone = 'lower_leg.left'
        path = rig.pose.bones[bone].path_from_id('rotation_quaternion')
        group = sorted((c for c in curves if c.data_path == path), key=lambda c: c.array_index)
        self.assertEqual([c.array_index for c in group], [0, 1, 2, 3])
        times = [f32(self.scene.frame_start + 24 * seconds)
                 for tr in portable.tracks if tr.bone == bone for seconds, _ in tr.keys]
        self.assertTrue(any(0 < b-a < .01 for a, b in zip(times, times[1:])))
        for curve in group:
            self.assertEqual([k.co.x for k in curve.keyframe_points], times)
        source_values = [Quaternion(tuple(c.keyframe_points[i].co.y for c in group)).normalized()
                         for i in range(len(times))]
        self.assertGreater(max(q.rotation_difference(source_values[0]).angle for q in source_values), .1)
        def snapshot():
            return tuple((c.data_path, c.array_index, tuple((tuple(k.co), k.interpolation) for k in c.keyframe_points))
                         for c in action_curves(action, slot))
        before = snapshot()
        before_actions = set(bpy.data.actions)
        with TemporaryDirectory() as directory:
            dest = Path(directory) / 'short-run.glb'
            result = playback.get_adapter('GODOT', asset_use='ANIMATED').export(root, bpy.context, dest)
            self.assertTrue(result.success, result.issues)
            payload = dest.read_bytes()
        self.assertIs(rig.animation_data.action, action)
        self.assertEqual(rig.animation_data.action_slot, slot)
        self.assertEqual(len(rig.animation_data.nla_tracks), 0)
        self.assertEqual(set(bpy.data.actions), before_actions)
        self.assertEqual(snapshot(), before)
        size, kind = struct.unpack_from('<II', payload, 12)
        self.assertEqual(kind, 0x4E4F534A)
        doc = json.loads(payload[20:20+size])
        buffer = memoryview(payload)[28+size:]

        def rows(index, width):
            a = doc['accessors'][index]
            view = doc['bufferViews'][a['bufferView']]
            self.assertEqual(a['componentType'], 5126)
            self.assertEqual(a['type'], {1: 'SCALAR', 4: 'VEC4'}[width])
            base = view.get('byteOffset', 0) + a.get('byteOffset', 0)
            stride = view.get('byteStride', 4*width)
            return [struct.unpack_from('<'+'f'*width, buffer, base+i*stride) for i in range(a['count'])]

        clip, = [a for a in doc['animations'] if a['name'] == 'Fast stride']
        channel, = [c for c in clip['channels'] if c['target']['path'] == 'rotation'
                    and doc['nodes'][c['target']['node']]['name'] == bone]
        sampler = clip['samplers'][channel['sampler']]
        self.assertEqual(sampler.get('interpolation','LINEAR'), 'LINEAR')
        frames = [r[0] for r in rows(sampler['input'], 1)]
        rotations = rows(sampler['output'], 4)
        self.assertEqual(len(frames), len(rotations))
        self.assertTrue(all(b > a for a, b in zip(frames, frames[1:])))
        node = doc['nodes'][channel['target']['node']]
        x, y, z, w = node.get('rotation', (0., 0., 0., 1.))
        rest = Quaternion((w, x, y, z)).normalized()
        for frame, expected in zip(times, source_values):
            seconds = f32((frame - self.scene.frame_start) / 24)
            i = bisect_left(frames, seconds - 2e-6)
            self.assertLess(i, len(frames))
            self.assertAlmostEqual(frames[i], seconds, delta=2e-6)
            x, y, z, w = rotations[i]
            observed = Quaternion((w, x, y, z)).normalized()
            expected = (rest @ expected).normalized()
            if expected.dot(observed) < 0:
                observed.negate()
            self.assertLess(sum((a-b)**2 for a,b in zip(observed, expected))**.5, 2e-5)
