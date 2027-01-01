# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual GLB/glTF imported multi-owner clips preserve original NLA stash ownership."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import bpy

from tests.blender import test_fbx_imported_clip_ownership as fixtures
from blender_adapter import animation_names_ui as ui, animation_json_ui as exchange
from blender_adapter.animation_lifecycle import managed_actions
from blender_adapter.asset_structure import logical_asset
from blender_adapter.gltf_import_stash import has_unchanged_import_stash, _snapshot
from blender_adapter.targets import get_adapter


class GltfTwoOwnerAnimationUITests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.FbxImportedClipOwnershipTests();self.fixture.setUp()
        source=self.fixture._source(ancestor_motion=True)
        self.fixture._scene('Independent artist exchange fixture')
        self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(source)),{'FINISHED'})
        self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(),{'FINISHED'})
        root=bpy.context.scene.humanoid_settings.target
        self.files=[]
        for ext in ('glb','gltf'):
            directory=Path(self.fixture.temp.name)/ext;directory.mkdir()
            file=directory/('artist.'+ext)
            result=get_adapter('GODOT',asset_use='ANIMATED').export(root,bpy.context,file)
            self.assertTrue(result.success,result.issues)
            self.files.append(file)

    def tearDown(self):
        if bpy.context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        self.fixture.tearDown()

    def test_glb_and_gltf_actual_shared_clip_switch_and_refusals(self):
        for file in self.files:
            with self.subTest(format=file.suffix):
                scene=self.fixture._scene('Imported '+file.suffix)
                self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(file)),{'FINISHED'})
                self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(),{'FINISHED'})
                root=scene.humanoid_settings.target
                rig,=logical_asset(root)['rigs']
                actions=managed_actions(root)
                self.assertEqual(len(actions),2)
                original=rig.animation_data.action
                other,=[a for a in actions if a!=original]
                bindings=ui._two_owner_import_bindings(root,other)
                self.assertEqual(len(bindings),2)
                owner=next(obj for obj,_ in bindings if obj!=rig)
                state={a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in actions}
                stashes={o:_snapshot(o) for o,_ in bindings}
                self.assertTrue(all(has_unchanged_import_stash(o) for o,_ in bindings))
                def active(action):
                    current=ui._two_owner_import_bindings(root,action)
                    return all(o.animation_data.action==action and o.animation_data.action_slot.identifier==identifier
                               for o,identifier in current)
                self.assertTrue(active(original))
                self.assertEqual(bpy.ops.asset_assistant.preview_animation_clip(action_name=other.name),{'FINISHED'})
                self.assertTrue(active(other));self.assertTrue(bpy.context.screen.is_animation_playing)
                self.assertEqual(bpy.ops.asset_assistant.preview_animation_clip(action_name=other.name),{'FINISHED'})
                self.assertFalse(bpy.context.screen.is_animation_playing)
                self.assertTrue(active(other));self.assertEqual(stashes,{o:_snapshot(o) for o,_ in bindings})
                scene.frame_set(scene.frame_start)
                start=(owner.location.copy(),rig.pose.bones['Tip'].matrix_basis.to_quaternion())
                scene.frame_set((scene.frame_start+scene.frame_end)//2)
                self.assertGreater((owner.location-start[0]).length,.01)
                self.assertGreater(start[1].rotation_difference(rig.pose.bones['Tip'].matrix_basis.to_quaternion()).angle,.02)
                frame=(scene.frame_start,scene.frame_end,scene.frame_current,scene.frame_subframe)
                pose=lambda:[(o.rotation_mode,tuple(o.location),tuple(o.scale),tuple(o.rotation_quaternion),
                              tuple(o.rotation_euler),tuple(o.rotation_axis_angle)) for o in (rig,owner,*rig.pose.bones)]
                saved_pose=pose()
                slot_state=[(o,o.animation_data.action,o.animation_data.action_slot) for o,_ in bindings]
                real_set=ui._set_clip_frame
                def fail(s,a):
                    real_set(s,a)
                    raise RuntimeError('injected frame-set failure')
                with patch.object(ui,'_set_clip_frame',fail),self.assertRaisesRegex(RuntimeError,'injected frame-set failure'):
                    ui._activate_action(root,original,scene)
                self.assertEqual(slot_state,[(o,o.animation_data.action,o.animation_data.action_slot) for o,_ in bindings])
                self.assertEqual(frame,(scene.frame_start,scene.frame_end,scene.frame_current,scene.frame_subframe))
                self.assertEqual(saved_pose,pose());self.assertEqual(stashes,{o:_snapshot(o) for o,_ in bindings})
                # Any artist change to the exact importer arrangement blocks
                # automatic multi-owner activation without mutating that change.
                track=owner.animation_data.nla_tracks[0]
                track.mute=False
                with self.assertRaisesRegex(RuntimeError,'unchanged, unambiguous importer NLA'):
                    bpy.ops.asset_assistant.preview_animation_clip(action_name=original.name)
                self.assertFalse(track.mute);self.assertEqual(slot_state,[(o,o.animation_data.action,o.animation_data.action_slot) for o,_ in bindings])
                track.mute=True
                self.assertTrue(has_unchanged_import_stash(owner))
                foreign=bpy.data.objects.new('Unrelated glTF Action owner',None);scene.collection.objects.link(foreign)
                foreign.animation_data_create().action=original
                with self.assertRaisesRegex(RuntimeError,'unchanged, unambiguous importer NLA'):
                    bpy.ops.asset_assistant.preview_animation_clip(action_name=original.name)
                self.assertIs(foreign.animation_data.action,original);foreign.animation_data_clear()
                # Both real operators and direct creation reject partial bone-only authorship.
                out=file.parent/'context.json'
                self.assertEqual(bpy.ops.asset_assistant.export_animation_context_json(filepath=str(out)),{'FINISHED'})
                doc=json.loads(out.read_text())
                self.assertIs(doc['authoring_supported'],False)
                self.assertIsNone(doc['instructions']['return_schema']);self.assertNotIn('return_schema_example',doc)
                bone=rig.pose.bones[0].name
                payload={'schema':exchange._ANIMATION_SCHEMA,'target':{'rig_signature':exchange._rig_signature(rig)},
                         'clip':{'name':'Rejected partial clip','fps':24,'looping':False},
                         'keyframes':[{'frame':1,'bones':{bone:{'rotation_quaternion':[1,0,0,0]}}},
                                      {'frame':12,'bones':{bone:{'rotation_quaternion':[.999,.02,0,0]}}}]}
                out.write_text(json.dumps(payload));before=set(bpy.data.actions)
                with self.assertRaisesRegex(RuntimeError,'Multi-owner glTF animation JSON is read-only'):
                    bpy.ops.asset_assistant.import_animation_json(filepath=str(out))
                scene[exchange._PENDING_PATH]=str(out)
                with self.assertRaisesRegex(RuntimeError,'Multi-owner glTF animation JSON is read-only'):
                    bpy.ops.asset_assistant.apply_animation_json()
                with self.assertRaisesRegex(ValueError,'Multi-owner glTF animation JSON is read-only'):
                    exchange.create_action_from_payload(root,rig,scene,exchange.validate_animation_payload(payload,rig))
                with self.assertRaises(RuntimeError):
                    bpy.ops.asset_assistant.duplicate_animation_clip(action_name=other.name)
                self.assertEqual(before,set(bpy.data.actions))
                self.assertEqual(bpy.ops.asset_assistant.edit_animation_clip(action_name=original.name),{'FINISHED'})
                self.assertTrue(active(original));bpy.ops.object.mode_set(mode='OBJECT')
                reexport=file.parent/'roundtrip.glb'
                result=get_adapter('GODOT',asset_use='ANIMATED').export(root,bpy.context,reexport)
                self.assertTrue(result.success,result.issues)
                self.assertEqual(len(fixtures._document(reexport)['animations']),2)
                self.assertEqual(state,{a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in actions})
                self.assertEqual(stashes,{o:_snapshot(o) for o,_ in bindings})


class NativeSharedActionRefusalTests(unittest.TestCase):
    def test_native_blend_shared_slots_do_not_switch_one_owner_or_create_partial_clip(self):
        import hashlib
        from blender_adapter.animation_records import animation_record
        fixture=fixtures.FbxImportedClipOwnershipTests();fixture.setUp()
        try:
            fixture._source(ancestor_motion=False)
            scene=bpy.context.scene
            rig,=[o for o in scene.objects if o.type=='ARMATURE']
            data=rig.animation_data
            actions=tuple(dict.fromkeys(t.strips[0].action for t in data.nla_tracks))
            self.assertEqual(len(actions),2)
            ancestor=bpy.data.objects.new('Native artist ancestor',None)
            scene.collection.objects.link(ancestor);rig.parent=ancestor
            parent_data=ancestor.animation_data_create()
            for index,action in enumerate(actions):
                parent_data.action=action
                parent_data.action_slot=action.slots.new('OBJECT',ancestor.name)
                for frame,value in [(1,0),(12,.2*(index+1)),(24,0)]:
                    ancestor.location.x=value
                    ancestor.keyframe_insert(data_path='location',frame=frame)
            data.action=actions[0]
            data.action_slot=next(s for s in actions[0].slots if s.identifier=='OB'+rig.name)
            parent_data.action=actions[0]
            parent_data.action_slot=next(s for s in actions[0].slots if s.identifier=='OB'+ancestor.name)
            collection=bpy.data.collections.new('Native shared owner artist')
            scene.collection.children.link(collection)
            for obj in tuple(scene.objects):
                collection.objects.link(obj)
                for old in tuple(obj.users_collection):
                    if old!=collection:old.objects.unlink(obj)
            path=Path(fixture.temp.name)/'native-shared.blend'
            bpy.data.libraries.write(str(path),{collection},fake_user=True)
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            fixture._scene('Imported native shared Action')
            self.assertEqual(bpy.ops.asset_assistant.preflight_asset_file(filepath=str(path)),{'FINISHED'})
            self.assertEqual(bpy.ops.asset_assistant.choose_blend_asset_candidate(collection_name=collection.name),{'FINISHED'})
            self.assertEqual(bpy.ops.asset_assistant.import_preflight_asset(),{'FINISHED'})
            scene=bpy.context.scene;root=scene.humanoid_settings.target
            structure=logical_asset(root);rig,=structure['rigs']
            ancestor,=[o for o in structure['base_objects'] if o.type=='EMPTY' and o.animation_data and o.animation_data.action]
            actions=managed_actions(root);self.assertEqual(len(actions),2)
            active=rig.animation_data.action;target,=[a for a in actions if a!=active]
            self.assertEqual(len(target.slots),2);self.assertIs(ancestor.animation_data.action,active)
            scene.frame_set(7,subframe=.25)
            def snapshot():
                return (set(bpy.data.actions),{a:(fixtures._keys(a),dict(a.items()),a.use_fake_user) for a in actions},
                        [(o.animation_data.action,o.animation_data.action_slot,
                          tuple((t.name,t.mute,t.lock,tuple((s.action,s.action_slot,s.frame_start,s.frame_end,s.mute) for s in t.strips))
                                for t in o.animation_data.nla_tracks),tuple(o.location),tuple(o.rotation_quaternion)) for o in (rig,ancestor)],
                        (scene.frame_start,scene.frame_end,scene.frame_current,scene.frame_subframe))
            before=snapshot()
            for op,kwargs in [(bpy.ops.asset_assistant.preview_animation_clip,{'action_name':target.name}),
                              (bpy.ops.asset_assistant.edit_animation_clip,{'action_name':target.name}),
                              (bpy.ops.asset_assistant.duplicate_animation_clip,{'action_name':target.name}),
                              (bpy.ops.asset_assistant.new_animation_clip,{'name':'Unsafe partial'}),
                              (bpy.ops.asset_assistant.remove_animation_clip,{'action_name':target.name,'animation_id':animation_record(target).animation_id})]:
                with self.assertRaisesRegex(RuntimeError,'Native .blend shared Action slots require manual Blender editing'):
                    op(**kwargs)
                self.assertEqual(before,snapshot())
            context_file=Path(fixture.temp.name)/'advice.json'
            self.assertEqual(bpy.ops.asset_assistant.export_animation_context_json(filepath=str(context_file)),{'FINISHED'})
            doc=json.loads(context_file.read_text());self.assertIs(doc['authoring_supported'],False)
            self.assertIsNone(doc['instructions']['return_schema'])
            bone=rig.pose.bones[0].name
            payload={'schema':exchange._ANIMATION_SCHEMA,'target':{'rig_signature':exchange._rig_signature(rig)},
                     'clip':{'name':'Unsafe partial','fps':24,'looping':False},
                     'keyframes':[{'frame':1,'bones':{bone:{'rotation_quaternion':[1,0,0,0]}}},
                                  {'frame':12,'bones':{bone:{'rotation_quaternion':[.999,.02,0,0]}}}]}
            context_file.write_text(json.dumps(payload))
            with self.assertRaisesRegex(RuntimeError,'Multi-owner native .blend animation JSON is read-only'):
                bpy.ops.asset_assistant.import_animation_json(filepath=str(context_file))
            self.assertEqual(before,snapshot())
            self.assertEqual(digest,hashlib.sha256(path.read_bytes()).hexdigest())
        finally:
            fixture.tearDown()
