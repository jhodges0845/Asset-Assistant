# SPDX-License-Identifier: GPL-3.0-or-later
"""Portable source law and exact explicit default selection; not native proof."""
import unittest
from object_core.objects import get_provider
from object_core.providers.avian_walk_revision import (
    AVIAN_WALK_V2,generate_versioned_avian_walk,supports_prepared_v2_default_walk,
)
class ExplicitAvianWalkTests(unittest.TestCase):
    def setUp(self):
        self.provider=get_provider("avian")
        self.default={p.key:p.default for p in self.provider.parameters}
        self.lean=dict(self.default,body_width_cm=14,body_height_cm=18)

    def test_legacy_default_lean_and_edited_walk_source_unchanged(self):
        for values in (self.default,self.lean,dict(self.default,body_width_cm=17)):
            old=self.provider.locomotion(1.2,1.,values=values)
            self.assertEqual(generate_versioned_avian_walk(1.2,1.,values,None),old)
        self.assertTrue(supports_prepared_v2_default_walk(1.2,1.,self.default))
        self.assertFalse(supports_prepared_v2_default_walk(1.2,1.,self.lean))

    def test_explicit_revised_default_only_changes_swing_keys(self):
        old=self.provider.locomotion(1.2,1.,values=self.default)
        new=generate_versioned_avian_walk(1.2,1.,self.default,AVIAN_WALK_V2)
        self.assertEqual(old.translations,new.translations)
        a={t.bone:t.keys for t in old.tracks};b={t.bone:t.keys for t in new.tracks}
        self.assertEqual(set(a),set(b))
        changed={n:sum(x!=y for x,y in zip(a[n],b[n])) for n in a if a[n]!=b[n]}
        self.assertEqual(set(changed),{"leg.upper.left","leg.lower.left","foot.left","leg.upper.right","leg.lower.right","foot.right"})
        self.assertTrue(all(k==44 for k in changed.values()))
        for n in changed:
            self.assertEqual(a[n][0],b[n][0])
            self.assertEqual(a[n][-1],b[n][-1])
        with self.assertRaises(ValueError):
            generate_versioned_avian_walk(1.2,1.,self.default,"unknown")
        for d,strength,values in ((1.1,1.,self.default),(1.2,.9,self.default),(1.2,1.,dict(self.default,body_width_cm=17))):
            self.assertFalse(supports_prepared_v2_default_walk(d,strength,values))
            with self.assertRaises(ValueError):
                generate_versioned_avian_walk(d,strength,values,AVIAN_WALK_V2)
