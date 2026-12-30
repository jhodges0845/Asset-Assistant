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
    def test_exact_standard_only_and_separate_cache(self):
        old=get_provider(CANINE_PREVIEW_KEY);new=get_provider(CANINE_REVISED_PREVIEW_KEY)
        v={'body_preset':'standard'}
        a=old.mesh(v);b=new.mesh(v)
        self.assertIs(old.mesh(v),a);self.assertIs(new.mesh(v),b);self.assertNotEqual(a,b)
        self.assertNotEqual(a.parts[0].vertices,b.parts[0].vertices)
        self.assertEqual(a.parts[0].faces,b.parts[0].faces)
        self.assertEqual(a.parts[0].uvs,b.parts[0].uvs)
        self.assertEqual(b.parts[0].name,CANINE_REVISED_PREVIEW_KEY)
        self.assertEqual(len(new.skeleton(v).bones),52)
        self.assertEqual(len(new.skin_weights(b,v)[0].vertices),len(b.parts[0].vertices))
        for provider,other in ((old,b),(new,a)):
            with self.assertRaises(ValueError):provider.skin_weights(other,v)
        self.assertTrue(new.supports_rig and new.uses_skin_weights)
        self.assertFalse(new.supports_idle or new.supports_locomotion or new.supports_run or new.supports_materials)
        self.assertEqual(new.semantic_apply_capabilities,())
        for bad in ({},{'body_preset':'compact'},{'body_preset':'tall'},{'body_preset':18},{'body_preset':'standard','body_width_cm':20}):
            for method in (new.mesh,new.skeleton):
                with self.subTest(bad=bad),self.assertRaises(ValueError):method(bad)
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
    def test_revised_modify_refused_even_noop(self):
        key=CANINE_REVISED_PREVIEW_KEY;identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY
        snap=AssetSnapshot('new',key,get_provider(key).label,(('body_preset','standard'),),owns_geometry=True,recipe_identity=identity)
        for change in ((),(('body_preset','standard'),)):
            plan=plan_modification(snap,ModificationRequest(parameter_changes=change,recipe_identity=identity))
            self.assertFalse(plan.safe_to_apply)
        with self.assertRaises(ValueError):plan_modification(snap,ModificationRequest(parameter_changes=(('body_preset','compact'),),recipe_identity=identity))
if __name__=='__main__':unittest.main()

