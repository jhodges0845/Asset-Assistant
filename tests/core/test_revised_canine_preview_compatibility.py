# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure compatibility tests; no Blender, worker, or profile authority."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import sys
from object_core.asset_recipe import (
    CANINE_PREVIEW_KEY, CANINE_PREVIEW_ASSET_IDENTITY,
    CANINE_REVISED_PREVIEW_KEY, CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
    CANINE_V16_ASSET_IDENTITY, effective_recipe_identity,
    provider_for_recipe, preview_recipe_identity, is_canine_preview_provider,
    is_canine_preview_identity,
)
from object_core.objects import get_provider
from object_core.modification import AssetSnapshot, ModificationRequest, plan_modification
from blender_adapter.canine_identity import (
    CANINE_IDENTITY_KEY, mark_new_canine_asset, asset_recipe_identity,
    preserve_recipe_on_staged_asset, validate_recipe_ancestors,
)
class Root(dict):
    def __init__(self,provider,identity=None):
        super().__init__(generator='object_generator',object_type=provider)
        if identity is not None:self[CANINE_IDENTITY_KEY]=identity
        self.children=()
        self.parent=None
    __hash__=object.__hash__
class RevisedPreviewCompatibilityTests(unittest.TestCase):
    def test_explicit_provider_and_identity_matrix(self):
        pairs=((CANINE_PREVIEW_KEY,CANINE_PREVIEW_ASSET_IDENTITY),
               (CANINE_REVISED_PREVIEW_KEY,CANINE_REVISED_PREVIEW_ASSET_IDENTITY))
        for key,identity in pairs:
            self.assertEqual(preview_recipe_identity(key),identity)
            self.assertTrue(is_canine_preview_provider(key))
            self.assertTrue(is_canine_preview_identity(identity))
            self.assertIs(provider_for_recipe(key,identity),get_provider(key))
            for wrong in (None,'',CANINE_V16_ASSET_IDENTITY,'canine/18',next(v for k,v in pairs if k!=key)):
                with self.subTest(key=key,wrong=wrong),self.assertRaises(ValueError):effective_recipe_identity(key,wrong)
        self.assertEqual(effective_recipe_identity('dog'),CANINE_V16_ASSET_IDENTITY)
        self.assertFalse(is_canine_preview_provider('dog'))
        self.assertFalse(is_canine_preview_identity(CANINE_V16_ASSET_IDENTITY))
        for key in ('human','avian','quadruped','box'):
            for _,identity in pairs:
                with self.subTest(key=key,identity=identity),self.assertRaises(ValueError):effective_recipe_identity(key,identity)
    def test_exact_three_presets_and_separate_cache(self):
        old = get_provider(CANINE_PREVIEW_KEY)
        new = get_provider(CANINE_REVISED_PREVIEW_KEY)
        cases = {'standard': (3570, 3648), 'tall': (3634, 3712),
                 'compact': (3538, 3616)}
        self.assertEqual(tuple(value for value, _ in new.parameters[0].choices),
                         tuple(cases))
        meshes = {}
        for preset, counts in cases.items():
            with self.subTest(preset=preset):
                values = {'body_preset': preset}
                a = old.mesh(values)
                b = new.mesh(values)
                self.assertIs(old.mesh(values), a)
                self.assertIs(new.mesh(values), b)
                self.assertNotEqual(a.parts[0].vertices, b.parts[0].vertices)
                self.assertEqual(a.parts[0].faces, b.parts[0].faces)
                self.assertEqual(a.parts[0].uvs, b.parts[0].uvs)
                self.assertEqual(b.parts[0].name, CANINE_REVISED_PREVIEW_KEY)
                self.assertEqual((len(b.parts[0].vertices), len(b.parts[0].faces)), counts)
                self.assertEqual(len(new.skeleton(values).bones), 52)
                rows = new.skin_weights(b, values)[0].vertices
                self.assertEqual(len(rows), counts[0])
                self.assertTrue(all(1 <= len(row) <= 4 and
                                    abs(sum(w.weight for w in row) - 1) < 1e-12
                                    for row in rows))
                for provider, other in ((old, b), (new, a)):
                    with self.assertRaises(ValueError):
                        provider.skin_weights(other, values)
                meshes[preset] = b
        for preset in cases:
            for other in cases:
                if preset != other:
                    with self.subTest(preset=preset, other=other), self.assertRaises(ValueError):
                        new.skin_weights(meshes[other], {'body_preset': preset})
        self.assertTrue(new.supports_rig and new.uses_skin_weights)
        self.assertTrue(new.supports_run)
        self.assertEqual(new.fixed_run_parameters, (.55, 1.))
        self.assertFalse(old.supports_run)
        self.assertFalse(new.supports_idle or new.supports_locomotion or new.supports_materials)
        self.assertEqual(new.semantic_apply_capabilities, ())
        for bad in ({}, {'body_preset': 'custom'}, {'body_preset': 18},
                    {'body_preset': 'standard', 'body_width_cm': 20}):
            for method in (new.mesh, new.skeleton):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    method(bad)

    @patch.dict(sys.modules, {'bpy': SimpleNamespace()})
    def test_revised_observers_are_explicit_single_preset_v2_only(self):
        from blender_adapter import precision_neutral_observer as observer
        root, scene = object(), object()
        for preset, method in (
                ('standard', observer.observe_revised_neutral_preview_v2),
                ('tall', observer.observe_revised_tall_neutral_preview_v2),
                ('compact', observer.observe_revised_compact_neutral_preview_v2)):
            with self.subTest(preset=preset), patch.object(observer, '_observe_neutral_preview') as observe:
                self.assertIs(method(root, scene), observe.return_value)
                observe.assert_called_once_with(
                    root, scene, version=2,
                    expected_provider=CANINE_REVISED_PREVIEW_KEY,
                    expected_identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
                    expected_presets=(preset,))
        with patch.dict(sys.modules, {'bpy': SimpleNamespace()}):
            for version, presets in ((1, ('standard',)), (1, ('tall',)),
                                     (1, ('compact',)), (2, ('standard', 'tall')),
                                     (2, ('standard', 'tall', 'compact')), (2, ('custom',))):
                with self.subTest(version=version, presets=presets), self.assertRaisesRegex(
                        observer.NeutralObservationError, 'Unsupported neutral observation profile'):
                    observer._observe_neutral_preview(
                        None, None, version=version,
                        expected_provider=CANINE_REVISED_PREVIEW_KEY,
                        expected_identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
                        expected_presets=presets)

    @patch.dict(sys.modules, {"blender_adapter.animation": SimpleNamespace(generated_actions=lambda root: ())})
    def test_readonly_stamps_and_refuses_cross_revision(self):
        old=Root(CANINE_PREVIEW_KEY);new=Root(CANINE_REVISED_PREVIEW_KEY)
        for root,identity in ((old,CANINE_PREVIEW_ASSET_IDENTITY),(new,CANINE_REVISED_PREVIEW_ASSET_IDENTITY)):
            with self.assertRaises(ValueError):asset_recipe_identity(root)
            mark_new_canine_asset(root);before=dict(root)
            self.assertEqual(asset_recipe_identity(root),identity)
            self.assertEqual(dict(root),before)
            with self.assertRaises(ValueError):validate_recipe_ancestors([root])
            staged=Root(root['object_type'])
            preserve_recipe_on_staged_asset(root,staged)
            self.assertEqual(staged[CANINE_IDENTITY_KEY],identity)
        for src,dst in ((old,new),(new,old),(old,Root('quadruped')),(Root('quadruped'),new)):
            before=dict(dst)
            with self.assertRaises(ValueError):preserve_recipe_on_staged_asset(src,dst)
            self.assertEqual(dict(dst),before)
    @patch.dict(sys.modules, {'blender_adapter.animation': SimpleNamespace(generated_actions=lambda root: ())})
    def test_revised_stock_export_remains_refused(self):
        from blender_adapter.targets import recipe_export_issues
        for key, identity in ((CANINE_PREVIEW_KEY, CANINE_PREVIEW_ASSET_IDENTITY),
                              (CANINE_REVISED_PREVIEW_KEY, CANINE_REVISED_PREVIEW_ASSET_IDENTITY)):
            root = Root(key, identity)
            before = dict(root)
            issues = recipe_export_issues(root)
            self.assertEqual(len(issues), 1)
            self.assertEqual(issues[0].code, 'export_recipe_identity')
            self.assertEqual(issues[0].status, 'ERROR')
            self.assertEqual(dict(root), before)
    def test_revised_modify_refused_even_noop(self):
        key=CANINE_REVISED_PREVIEW_KEY;identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY
        snap=AssetSnapshot('new',key,get_provider(key).label,(('body_preset','standard'),),owns_geometry=True,recipe_identity=identity)
        for change in ((), (('body_preset', 'standard'),), (('body_preset', 'compact'),),
                       (('body_preset', 'tall'),)):
            plan = plan_modification(snap, ModificationRequest(parameter_changes=change, recipe_identity=identity))
            self.assertFalse(plan.safe_to_apply)
            self.assertTrue(any('neutral/manual rig only' in blocker for blocker in plan.blockers))
        with self.assertRaises(ValueError):
            plan_modification(snap, ModificationRequest(parameter_changes=(('body_preset', 'custom'),), recipe_identity=identity))
if __name__=='__main__':unittest.main()

