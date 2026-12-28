# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicit separately versioned preview; no v16 default substitution."""
import hashlib
import struct
import unittest
from object_core.asset_recipe import (CANINE_PREVIEW_KEY, CANINE_PREVIEW_ASSET_IDENTITY,
                                      CANINE_V16_ASSET_IDENTITY, provider_for_recipe)
from object_core.objects import get_provider
from object_core.modification import AssetSnapshot, ModificationRequest, SemanticOperation, plan_modification
from object_core.modify_exchange import inspection_document, request_from_document


class CaninePreviewIdentityTests(unittest.TestCase):
    def test_qualified_mesh_and_bind(self):
        p=get_provider(CANINE_PREVIEW_KEY)
        cases={
            'standard':(3570,3648,'3e8c9c93f094fa4263f34b49983892c06b35f7fbddc17017e5c0317293ebf787'),
            'tall':(3634,3712,'bd357fab34650a5640c1f7af7cafd844f3de3b9463f2b44541df12cdd553655e'),
            'compact':(3538,3616,'c9835de7eae482eceab29578f41f42611a1f57f3baf6aa683568fb19e2d040d6'),
        }
        for preset,(nv,nf,digest) in cases.items():
            with self.subTest(preset=preset):
                v={'body_preset':preset};mesh=p.mesh(v);part=mesh.parts[0]
                self.assertEqual((len(part.vertices),len(part.faces)),(nv,nf))
                self.assertEqual(hashlib.sha256(b''.join(struct.pack('<fff',*x)for x in part.vertices)).hexdigest(),digest)
                bones=p.skeleton(v).bones;rows=p.skin_weights(mesh,v)[0].vertices
                self.assertEqual((len(bones),len(rows)),(52,nv))
                self.assertTrue(all(1<=len(row)<=4 and abs(sum(w.weight for w in row)-1)<1e-12 for row in rows))
                self.assertGreater(next(b.head[0]for b in bones if b.name=='fore.right.humerus'),0)
                self.assertLess(next(b.head[0]for b in bones if b.name=='fore.left.humerus'),0)
        self.assertFalse(p.supports_idle or p.supports_locomotion or p.supports_run or p.supports_materials)
        for bad in ({},{'body_preset':'custom'},{'body_preset':16},{'body_preset':'standard','body_width_cm':20}):
            with self.assertRaises(ValueError):p.mesh(bad)

    def test_identity_is_explicit(self):
        self.assertIs(provider_for_recipe('quadruped'),get_provider('quadruped'))
        self.assertIs(provider_for_recipe('dog',CANINE_V16_ASSET_IDENTITY),get_provider('quadruped'))
        self.assertIs(provider_for_recipe(CANINE_PREVIEW_KEY,CANINE_PREVIEW_ASSET_IDENTITY),get_provider(CANINE_PREVIEW_KEY))
        for k,i in ((CANINE_PREVIEW_KEY,None),(CANINE_PREVIEW_KEY,CANINE_V16_ASSET_IDENTITY),
                    ('quadruped',CANINE_PREVIEW_ASSET_IDENTITY),(CANINE_PREVIEW_KEY,'canine/17'),
                    ('human',CANINE_PREVIEW_ASSET_IDENTITY)):
            with self.subTest(key=k,identity=i),self.assertRaises(ValueError):provider_for_recipe(k,i)

    def test_modify_preview_only_known_preset(self):
        p=get_provider(CANINE_PREVIEW_KEY)
        snap=AssetSnapshot('preview',p.key,p.label,(('body_preset','standard'),),
                           owns_geometry=True,recipe_identity=CANINE_PREVIEW_ASSET_IDENTITY)
        doc=inspection_document(snap)['request_template']
        request=request_from_document(dict(doc,parameter_changes={'body_preset':'compact'}),snap)
        self.assertTrue(plan_modification(snap,request).safe_to_apply)
        for i in (None,CANINE_V16_ASSET_IDENTITY,'canine/17'):
            with self.assertRaises(ValueError):
                plan_modification(snap,ModificationRequest(parameter_changes=(('body_preset','compact'),),recipe_identity=i))
        omitted=dict(doc);del omitted['recipe_identity']
        with self.assertRaises(ValueError):request_from_document(omitted,snap)
        with self.assertRaises(ValueError):
            plan_modification(snap,ModificationRequest(parameter_changes=(('body_preset','custom'),),recipe_identity=CANINE_PREVIEW_ASSET_IDENTITY))
        semantic=ModificationRequest(semantic_operations=(SemanticOperation('scale','head',(('factor',1.2),)),),
                                     recipe_identity=CANINE_PREVIEW_ASSET_IDENTITY)
        self.assertFalse(plan_modification(snap,semantic).safe_to_apply)
