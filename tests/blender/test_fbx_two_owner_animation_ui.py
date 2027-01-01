# SPDX-License-Identifier: GPL-3.0-or-later
"""Installed clip controls keep verified multi-owner FBX Actions synchronized."""
import unittest
from unittest.mock import patch

import bpy

from tests.blender import test_fbx_imported_clip_ownership as fixtures
from blender_adapter import animation_names_ui as ui
from blender_adapter.animation_lifecycle import managed_actions
from blender_adapter.animation_records import animation_record
from blender_adapter.asset_structure import logical_asset
from blender_adapter.import_normalization import _fbx_slot_owners


class TwoOwnerFBXAnimationUITests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.FbxImportedClipOwnershipTests()
        self.fixture.setUp()
        file = self.fixture._source(ancestor_motion=True)
        self.fixture._scene('Actual two-owner clip controls')
        self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(file)), {'FINISHED'})
        self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(), {'FINISHED'})
        self.scene = bpy.context.scene
        self.root = self.scene.humanoid_settings.target
        self.rig, = logical_asset(self.root)['rigs']
        self.bindings = _fbx_slot_owners(self.root,self.rig)
        self.assertEqual(len(self.bindings),2)
        self.actions = managed_actions(self.root)
        self.assertEqual(len(self.actions),2)
        self.original = self.rig.animation_data.action
        self.other, = [a for a in self.actions if a != self.original]
        self.owner = next(o for o,_ in self.bindings if o != self.rig)

    def tearDown(self):
        if bpy.context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        self.fixture.tearDown()

    def _owner_state(self):
        return [(obj, obj.animation_data.action, obj.animation_data.action_slot,
                 tuple(obj.animation_data.nla_tracks)) for obj,_ in self.bindings]

    def _pose(self):
        return [(obj.rotation_mode,tuple(obj.location),tuple(obj.scale),tuple(obj.rotation_quaternion),
                 tuple(obj.rotation_euler),tuple(obj.rotation_axis_angle)) for obj in
                (*(obj for obj,_ in self.bindings),*self.rig.pose.bones)]

    def _source(self):
        return {a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in self.actions}

    def _assert_active(self,action):
        self.assertTrue(ui._is_active_action(self.root,action))
        for obj,identifier in self.bindings:
            self.assertIs(obj.animation_data.action,action)
            self.assertEqual(obj.animation_data.action_slot.identifier,identifier)
            self.assertEqual(len(obj.animation_data.nla_tracks),0)

    def test_real_play_pause_and_edit_keep_both_owner_slots(self):
        source=self._source()
        self.assertTrue(ui._is_active_action(self.root,self.original))
        self.assertEqual(bpy.ops.asset_assistant.preview_animation_clip(action_name=self.other.name),{'FINISHED'})
        self._assert_active(self.other)
        self.assertTrue(bpy.context.screen.is_animation_playing)
        self.assertEqual(bpy.ops.asset_assistant.preview_animation_clip(action_name=self.other.name),{'FINISHED'})
        self.assertFalse(bpy.context.screen.is_animation_playing)
        self._assert_active(self.other)
        self.scene.frame_set(self.scene.frame_start)
        start=(self.owner.location.copy(),self.rig.pose.bones['Tip'].matrix_basis.to_quaternion())
        self.scene.frame_set((self.scene.frame_start+self.scene.frame_end)//2)
        self.assertGreater((self.owner.location-start[0]).length,0.01)
        # The FBX importer may represent pose rotations in Euler or quaternion mode.
        bone=self.rig.pose.bones['Tip']
        self.assertGreater(start[1].rotation_difference(bone.matrix_basis.to_quaternion()).angle,0.02)
        self.assertEqual(bpy.ops.asset_assistant.edit_animation_clip(action_name=self.original.name),{'FINISHED'})
        self._assert_active(self.original)
        self.assertEqual(self._source(),source)

    def test_invalid_shared_owner_or_transaction_failure_preserves_source(self):
        self.scene.frame_set(7,subframe=.25)
        source=self._source(); previous=self._owner_state(); pose=self._pose()
        frame=(self.scene.frame_start,self.scene.frame_end,self.scene.frame_current,self.scene.frame_subframe)
        actions=set(bpy.data.actions)
        real_set=ui._set_clip_frame
        def fail(scene,action):
            real_set(scene,action)
            raise RuntimeError('injected frame-set failure')
        with patch.object(ui,'_set_clip_frame',fail):
            with self.assertRaisesRegex(RuntimeError,'injected frame-set failure'):
                ui._activate_action(self.root,self.other,self.scene)
        self.assertEqual(previous,self._owner_state());self.assertEqual(pose,self._pose())
        self.assertEqual(frame,(self.scene.frame_start,self.scene.frame_end,self.scene.frame_current,self.scene.frame_subframe))
        self.assertEqual(source,self._source());self.assertEqual(actions,set(bpy.data.actions))
        foreign=bpy.data.objects.new('Unrelated owner',None)
        self.scene.collection.objects.link(foreign)
        foreign.animation_data_create().action=self.other
        with self.assertRaisesRegex(RuntimeError,'slot, channel or owner identity changed'):
            bpy.ops.asset_assistant.preview_animation_clip(action_name=self.other.name)
        self.assertEqual(previous,self._owner_state())
        self.assertIs(foreign.animation_data.action,self.other)
        foreign.animation_data_clear()
        for operator,kwargs in [(bpy.ops.asset_assistant.duplicate_animation_clip,{'action_name':self.other.name}),
                                (bpy.ops.asset_assistant.new_animation_clip,{'name':'Forbidden'}),
                                (bpy.ops.asset_assistant.remove_animation_clip,{'action_name':self.other.name,
                                                                              'animation_id':animation_record(self.other).animation_id})]:
            with self.assertRaises(RuntimeError): operator(**kwargs)
        self.assertEqual(actions,set(bpy.data.actions));self.assertEqual(source,self._source())
        self.assertEqual(previous,self._owner_state());self.assertEqual(pose,self._pose())
        self.assertEqual(frame,(self.scene.frame_start,self.scene.frame_end,self.scene.frame_current,self.scene.frame_subframe))

    def test_animation_json_is_advisory_and_refuses_partial_rig_only_action(self):
        import json
        from pathlib import Path
        from blender_adapter import animation_json_ui as exchange
        self.scene.frame_set(7,subframe=.25)
        source=self._source(); previous=self._owner_state(); pose=self._pose()
        frame=(self.scene.frame_start,self.scene.frame_end,self.scene.frame_current,self.scene.frame_subframe)
        actions=set(bpy.data.actions)
        context_path=Path(self.fixture.temp.name)/'read-only-animation-context.json'
        self.assertEqual(bpy.ops.asset_assistant.export_animation_context_json(filepath=str(context_path)),{'FINISHED'})
        document=json.loads(context_path.read_text())
        self.assertIs(document['authoring_supported'],False)
        self.assertIsNone(document['instructions']['return_schema'])
        self.assertIsNone(document['asset_assistant']['return_schema'])
        self.assertNotIn('return_schema_example',document)
        self.assertIn('Advisory text',document['authoring_contract']['output'])
        bone=self.rig.pose.bones[0].name
        payload={'schema':exchange._ANIMATION_SCHEMA,'target':{'rig_signature':exchange._rig_signature(self.rig)},
                 'clip':{'name':'Forbidden partial Action','fps':24,'looping':False},
                 'keyframes':[{'frame':1,'bones':{bone:{'rotation_quaternion':[1,0,0,0]}}},
                              {'frame':12,'bones':{bone:{'rotation_quaternion':[.999,.02,0,0]}}}]}
        path=Path(self.fixture.temp.name)/'partial.json';path.write_text(json.dumps(payload))
        with self.assertRaisesRegex(RuntimeError,'Multi-owner FBX animation JSON is read-only'):
            bpy.ops.asset_assistant.import_animation_json(filepath=str(path))
        self.assertIsNone(self.scene.get(exchange._PENDING_PATH))
        # A previously validated file (e.g. from another asset selection) must
        # still be refused by the actual create operator and underlying service.
        self.scene[exchange._PENDING_PATH]=str(path)
        with self.assertRaisesRegex(RuntimeError,'Multi-owner FBX animation JSON is read-only'):
            bpy.ops.asset_assistant.apply_animation_json()
        normalized=exchange.validate_animation_payload(payload,self.rig)
        with self.assertRaisesRegex(ValueError,'Multi-owner FBX animation JSON is read-only'):
            exchange.create_action_from_payload(self.root,self.rig,self.scene,normalized)
        self.assertEqual(actions,set(bpy.data.actions));self.assertEqual(source,self._source())
        self.assertEqual(previous,self._owner_state());self.assertEqual(pose,self._pose())
        self.assertEqual(frame,(self.scene.frame_start,self.scene.frame_end,self.scene.frame_current,self.scene.frame_subframe))
