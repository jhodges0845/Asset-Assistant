# SPDX-License-Identifier: GPL-3.0-or-later
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
try:
    import bpy
except ModuleNotFoundError:
    bpy = None

from blender_adapter.adapter import create_character
from blender_adapter.animation import add_idle, add_run, activate_generated_action, generated_actions, set_clip_export_name
from blender_adapter.canine_identity import CANINE_IDENTITY_KEY, asset_recipe_identity
from blender_adapter.materials import prepare_materials
from blender_adapter.modification import inspect_generated_asset, apply_parameter_modification, apply_semantic_modification
from blender_adapter.targets import get_adapter
from blender_adapter.workflow import add_basic_rig
from object_core.asset_recipe import CANINE_V16_ASSET_IDENTITY
from object_core.modification import ModificationRequest, SemanticOperation, plan_modification
from object_core.modify_exchange import inspection_document, request_from_document
from object_core.objects import get_provider


@unittest.skipIf(bpy is None, 'requires Blender')
class CaninePersistedBlenderTests(unittest.TestCase):
    def setUp(self):
        import blender_adapter
        self.registered = not hasattr(bpy.types.Scene, 'humanoid_settings')
        if self.registered:
            blender_adapter.register()
        self.previous = bpy.context.window.scene
        self.before = {name: set(getattr(bpy.data, name)) for name in
                       ('objects', 'meshes', 'armatures', 'collections', 'materials', 'images', 'actions')}
        self.scene = bpy.data.scenes.new('CanineVersionTest')
        bpy.context.window.scene = self.scene

    def tearDown(self):
        import blender_adapter
        bpy.context.window.scene = self.previous
        bpy.data.scenes.remove(self.scene)
        for name, before in self.before.items():
            data = getattr(bpy.data, name)
            for item in set(data) - before:
                data.remove(item, do_unlink=True)
        if self.registered:
            blender_adapter.unregister()

    def generate(self, explicit=True, animate=False):
        p = get_provider('quadruped')
        values = {x.key: x.default for x in p.parameters}
        if explicit:
            s = self.scene.humanoid_settings
            s.object_type = 'quadruped'
            for key, value in values.items():
                setattr(s, 'quadruped_' + key, value)
            self.assertEqual(bpy.ops.humanoid.generate_blockout(), {'FINISHED'})
            root = s.target
        else:
            root = create_character(p.mesh(values), scene=self.scene)
            root['object_type'] = 'quadruped'
            for key, value in values.items():
                root[key] = value
            self.scene.humanoid_settings.target = root
        self.assertEqual(asset_recipe_identity(root), CANINE_V16_ASSET_IDENTITY)
        rig = add_basic_rig(root, bpy.context)
        if animate:
            add_idle(root, self.scene)
            add_run(root, self.scene)
        self.assertEqual(CANINE_IDENTITY_KEY in root, explicit)
        self.assertEqual(CANINE_IDENTITY_KEY in rig, explicit)
        for action in generated_actions(root):
            self.assertEqual(CANINE_IDENTITY_KEY in action, explicit)
        return root, rig

    def test_staged_modify_preserves_explicit_or_legacy_identity(self):
        from blender_adapter.model_json_preview_ui import _build_preview, _walk
        for explicit in (False, True):
            root, rig = self.generate(explicit, animate=True)
            snapshot = inspect_generated_asset(root)
            self.assertEqual(snapshot.recipe_identity, CANINE_V16_ASSET_IDENTITY)
            doc = inspection_document(snapshot)['request_template']
            req = request_from_document(dict(doc, parameter_changes={'body_length_cm': 72}), snapshot)
            plan = plan_modification(snapshot, req)
            self.assertTrue(plan.safe_to_apply, plan.blockers)
            preview, preview_plan = _build_preview(bpy.context, root, req)
            self.assertEqual(preview_plan.recipe_identity, snapshot.recipe_identity)
            self.assertEqual(CANINE_IDENTITY_KEY in preview, explicit)
            for obj in reversed(tuple(_walk(preview))):
                bpy.data.objects.remove(obj, do_unlink=True)
            with self.assertRaises(ValueError):
                apply_parameter_modification(root, replace(plan, recipe_identity='canine/17/rig-17'))
            action_set = set(generated_actions(root))
            result = apply_parameter_modification(root, plan)
            self.assertEqual(result.recipe_identity, CANINE_V16_ASSET_IDENTITY)
            self.assertEqual(root['body_length_cm'], 72)
            self.assertEqual(set(generated_actions(root)), action_set)
            new_rig = next(o for o in root.children if o.type == 'ARMATURE')
            self.assertEqual(CANINE_IDENTITY_KEY in new_rig, explicit)
            self.assertEqual(asset_recipe_identity(root), CANINE_V16_ASSET_IDENTITY)
            self.assertEqual(CANINE_IDENTITY_KEY in root, explicit)
            # Semantic edits update coordinates in-place; existing artist weight
            # changes are not re-bound merely because identity was validated.
            body = next(o for o in root.children if o.type == 'MESH')
            g = body.data.vertices[0].groups[0].group
            body.vertex_groups[g].add([0], .37, 'REPLACE')
            def weights():
                return tuple((v.index, tuple((w.group, w.weight) for w in v.groups))
                             for v in body.data.vertices)
            artist_weights = weights()
            semantic = SemanticOperation('shape', 'chest', (('profile', 'broad'),))
            semantic_plan = plan_modification(result, ModificationRequest(semantic_operations=(semantic,)))
            after = apply_semantic_modification(root, semantic_plan)
            self.assertEqual(after.recipe_identity, CANINE_V16_ASSET_IDENTITY)
            self.assertIs(next(o for o in root.children if o.type == 'ARMATURE'), new_rig)
            self.assertEqual(weights(), artist_weights)

    def test_unknown_or_mixed_identity_blocks_edits_and_export_without_changes(self):
        root, rig = self.generate(animate=True)
        body = next(o for o in root.children if o.type == 'MESH')
        snapshot = inspect_generated_asset(root)
        plan = plan_modification(snapshot, ModificationRequest(parameter_changes=(('body_length_cm', 74),)))
        action = generated_actions(root)[0]
        for owner, wrong in ((root, 'canine/17/rig-17'), (rig, 'canine/16/rig-17'),
                             (action, 'canine/17/rig-17')):
            original = owner[CANINE_IDENTITY_KEY]
            owner[CANINE_IDENTITY_KEY] = wrong
            old_objects, old_actions = set(bpy.data.objects), set(bpy.data.actions)
            old_active = rig.animation_data.action
            try:
                for run in (lambda: inspect_generated_asset(root), lambda: add_idle(root, self.scene),
                            lambda: activate_generated_action(root, 'Run'),
                            lambda: set_clip_export_name(root, 'Run', 'Changed'),
                            lambda: apply_parameter_modification(root, plan), lambda: prepare_materials(root)):
                    with self.assertRaises(ValueError):
                        run()
                with TemporaryDirectory() as folder:
                    for key in ('GODOT', 'UNITY', 'UNREAL'):
                        result = get_adapter(key, asset_use='ANIMATED').export(root, bpy.context,
                                                                           Path(folder) / ('blocked-' + key))
                        self.assertFalse(result.success)
                        self.assertTrue(any(i.code == 'export_recipe_identity' for i in result.issues))
                    self.assertEqual(list(Path(folder).iterdir()), [])
                self.assertEqual(set(bpy.data.objects), old_objects)
                self.assertEqual(set(bpy.data.actions), old_actions)
                self.assertIs(rig.animation_data.action, old_active)
                self.assertIs(body.parent, root)
                self.assertEqual(root['body_length_cm'], 70)
                self.assertEqual(owner[CANINE_IDENTITY_KEY], wrong)
            finally:
                owner[CANINE_IDENTITY_KEY] = original
        del rig[CANINE_IDENTITY_KEY]
        with self.assertRaises(ValueError):
            asset_recipe_identity(root)
        self.assertNotIn(CANINE_IDENTITY_KEY, rig)
        rig[CANINE_IDENTITY_KEY] = CANINE_V16_ASSET_IDENTITY
        self.assertEqual(asset_recipe_identity(root), CANINE_V16_ASSET_IDENTITY)

    def test_unknown_root_cannot_be_rigged_or_replaced(self):
        s = self.scene.humanoid_settings
        s.object_type = 'quadruped'
        self.assertEqual(bpy.ops.humanoid.generate_blockout(), {'FINISHED'})
        root = s.target
        root[CANINE_IDENTITY_KEY] = 'canine/17/rig-17'
        before = set(bpy.data.objects)
        with self.assertRaises(ValueError):
            add_basic_rig(root, bpy.context)
        with self.assertRaises(RuntimeError):
            bpy.ops.asset_assistant.generate_replace_current()
        self.assertEqual(set(bpy.data.objects), before)
        self.assertIs(s.target, root)
        self.assertEqual(root[CANINE_IDENTITY_KEY], 'canine/17/rig-17')

    def test_artist_action_and_geometry_remain_owned_by_artist(self):
        root, rig = self.generate(animate=True)
        data = rig.animation_data
        artist = data.action.copy()
        for key in tuple(artist.keys()):
            del artist[key]
        data.action = artist
        result = inspect_generated_asset(root)
        self.assertFalse(result.owns_rig)
        plan = plan_modification(result, ModificationRequest(parameter_changes=(('body_length_cm', 74),)))
        self.assertTrue(plan.blockers)
        with self.assertRaises(ValueError):
            apply_parameter_modification(root, plan)
        self.assertIs(data.action, artist)
        self.assertNotIn(CANINE_IDENTITY_KEY, artist)
        body = next(o for o in root.children if o.type == 'MESH')
        body.data.vertices[0].co.x += .02
        self.assertFalse(inspect_generated_asset(root).owns_geometry)

    def test_animation_exchanges_and_lod_source_use_same_recipe_guard(self):
        from types import SimpleNamespace
        from blender_adapter.animation_json_ui import build_context_payload, validate_animation_payload, create_action_from_payload
        from blender_adapter.animation_json_contract import enhance_context_payload
        from blender_adapter.animation_tuning import animation_inspection_document, preview_animation_request
        from blender_adapter.lod_skin_export import stage_skin_lod_level
        root, rig = self.generate(animate=True)
        body = next(o for o in root.children if o.type == 'MESH')
        context = enhance_context_payload(build_context_payload(root, rig, self.scene))
        self.assertEqual(context['rig']['recipe_identity'], CANINE_V16_ASSET_IDENTITY)
        tuning = animation_inspection_document(root)
        self.assertEqual(tuning['request_template']['recipe_identity'], CANINE_V16_ASSET_IDENTITY)
        wrong = dict(tuning['request_template'], recipe_identity='canine/17/rig-17')
        with self.assertRaises(ValueError):
            preview_animation_request(root, wrong)
        payload = {'schema': 'asset_assistant.animation.v1', 'target': {
            'rig_signature': context['rig']['signature'], 'recipe_identity': CANINE_V16_ASSET_IDENTITY},
            'clip': {'name': 'Synthetic', 'fps': 24},
            'keyframes': [{'frame': 1, 'bones': {'root': {'location': [0, 0, 0]}}}]}
        normalized = validate_animation_payload(payload, rig)
        self.assertEqual(normalized['recipe_identity'], CANINE_V16_ASSET_IDENTITY)
        with self.assertRaises(ValueError):
            validate_animation_payload(dict(payload, target=dict(payload['target'], recipe_identity='canine/16/rig-17')), rig)
        root[CANINE_IDENTITY_KEY] = 'canine/17/rig-17'
        before_objects, before_actions = set(bpy.data.objects), set(bpy.data.actions)
        with self.assertRaises(ValueError):
            create_action_from_payload(root, rig, self.scene, normalized)
        level = SimpleNamespace(index=0, meshes=(body,), armatures=(rig,))
        with self.assertRaisesRegex(ValueError, 'Unsupported canine recipe'):
            with stage_skin_lod_level(level, self.scene):
                self.fail('Unsupported version cannot be staged')
        self.assertEqual(set(bpy.data.objects), before_objects)
        self.assertEqual(set(bpy.data.actions), before_actions)

    def test_independent_component_rig_does_not_inherit_base_recipe(self):
        root, rig = self.generate(animate=True)
        action = generated_actions(root)[0]
        data = bpy.data.armatures.new('ArtistComponentRig')
        component = bpy.data.objects.new('ArtistComponentRig', data)
        self.scene.collection.objects.link(component)
        component.parent = root
        component['asset_assistant_component_rig'] = True
        self.assertNotIn(CANINE_IDENTITY_KEY, component)
        self.assertEqual(asset_recipe_identity(root), CANINE_V16_ASSET_IDENTITY)
        action[CANINE_IDENTITY_KEY] = 'canine/17/rig-17'
        with self.assertRaises(ValueError):
            asset_recipe_identity(root)
        self.assertNotIn(CANINE_IDENTITY_KEY, component)

    def test_wrong_recipe_model_request_keeps_prior_preview_and_source(self):
        import json
        from blender_adapter.modify_ui import _IMPORTED_REQUEST_KEY
        from blender_adapter.model_json_preview_ui import _PREVIEW_ROOT_KEY, clear_preview
        root, _ = self.generate()
        doc = inspection_document(inspect_generated_asset(root))['request_template']
        self.scene[_IMPORTED_REQUEST_KEY] = json.dumps(dict(doc, parameter_changes={'body_length_cm': 72}))
        self.assertEqual(bpy.ops.asset_assistant.model_preview_imported(), {'FINISHED'})
        previous = self.scene[_PREVIEW_ROOT_KEY]
        source_hidden = root.hide_viewport
        try:
            wrong = dict(doc, recipe_identity='canine/17/rig-17', parameter_changes={'body_length_cm': 90})
            self.scene[_IMPORTED_REQUEST_KEY] = json.dumps(wrong)
            with self.assertRaises(RuntimeError):
                bpy.ops.asset_assistant.model_preview_imported()
            self.assertEqual(self.scene[_PREVIEW_ROOT_KEY], previous)
            self.assertIn(previous, bpy.data.objects)
            self.assertEqual(root.hide_viewport, source_hidden)
            self.assertEqual(root['body_length_cm'], 70)
            with self.assertRaises(RuntimeError):
                bpy.ops.asset_assistant.model_apply_previewed()
            self.assertEqual(self.scene[_PREVIEW_ROOT_KEY], previous)
            self.assertEqual(root['body_length_cm'], 70)
        finally:
            clear_preview(self.scene)
