# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from dataclasses import replace

from object_core.asset_recipe import CANINE_V16_ASSET_IDENTITY, effective_recipe_identity
from object_core.modification import AssetSnapshot, ModificationRequest, plan_modification
from object_core.modify_exchange import inspection_document, request_from_document
from object_core.objects import get_provider
from blender_adapter.model_json_contract import enhance_inspection_document


class CaninePersistedIdentityTests(unittest.TestCase):
    def snapshot(self, identity=None):
        p = get_provider('quadruped')
        return AssetSnapshot('asset', p.key, p.label, tuple((f.key, f.default) for f in p.parameters),
                             owns_geometry=True, recipe_identity=identity)

    def test_model_and_legacy_request_bind_same_recipe(self):
        for identity in (None, CANINE_V16_ASSET_IDENTITY):
            source = self.snapshot(identity)
            doc = enhance_inspection_document(inspection_document(source))
            self.assertEqual(doc['asset']['recipe_identity'], CANINE_V16_ASSET_IDENTITY)
            for key in ('request_template', 'return_schema_example'):
                req = request_from_document(dict(doc[key], parameter_changes={'body_length_cm': 72}), source)
                self.assertEqual(req.recipe_identity, CANINE_V16_ASSET_IDENTITY)
                plan = plan_modification(source, req)
                self.assertEqual(plan.recipe_identity, req.recipe_identity)
                self.assertTrue(plan.safe_to_apply)
            older = dict(doc['request_template'], parameter_changes={'body_width_cm': 25})
            del older['recipe_identity']
            for schema in ('asset-assistant.modify-request/v1', 'asset-assistant.modify-request/v2',
                           'asset-assistant.modify-request/v3'):
                req = request_from_document(dict(older, schema=schema), source)
                self.assertEqual(plan_modification(source, req).recipe_identity, CANINE_V16_ASSET_IDENTITY)

    def test_wrong_and_partial_identities_are_not_legacy(self):
        snapshot = self.snapshot(CANINE_V16_ASSET_IDENTITY)
        doc = inspection_document(snapshot)['request_template']
        for identity in ('canine/17/rig-17', 'canine/16/rig-17', 'canine/16', 'avian/16/rig-16',
                         '', None, 16, ['canine', '16']):
            with self.subTest(identity=identity):
                with self.assertRaises(ValueError):
                    request_from_document(dict(doc, recipe_identity=identity), snapshot)
                if identity is not None:
                    with self.assertRaises(ValueError):
                        plan_modification(snapshot, ModificationRequest(recipe_identity=identity))
                    with self.assertRaises(ValueError):
                        inspection_document(replace(snapshot, recipe_identity=identity))
        context = inspection_document(snapshot)
        context['request_template']['recipe_identity'] = 'canine/17/rig-17'
        with self.assertRaises(ValueError):
            enhance_inspection_document(context)

    def test_other_providers_keep_old_document_shape(self):
        p = get_provider('human')
        snap = AssetSnapshot('human', p.key, p.label, tuple((f.key, f.default) for f in p.parameters))
        doc = inspection_document(snap)
        self.assertNotIn('recipe_identity', doc['asset'])
        self.assertNotIn('recipe_identity', doc['request_template'])
        self.assertIsNone(plan_modification(snap, ModificationRequest()).recipe_identity)
        with self.assertRaises(ValueError):
            effective_recipe_identity('human', CANINE_V16_ASSET_IDENTITY)
