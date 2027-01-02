# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic finite scene-byte and witness validator tests; no actual scene files."""
import dataclasses
import json
import struct
import unittest
from unittest.mock import patch
from object_core.precision_fixture_registry import ManifestError
from object_core import precision_avian_scene_trust as trust
from object_core.precision_avian_grid_contract import canonical, sha, GODOT_BUILD
from test_avian_grid_product_contract import qualified_synthetic


def synthetic_scene(case="default"):
    grid,_=qualified_synthetic(case)
    prefix=b"synthetic test prefix"+b"node_ids\0"+struct.pack("<II",32,6)
    suffix=b"synthetic suffix"
    ids=(1,2,3,4,5,6)
    scene=prefix+struct.pack("<6i",*ids)+suffix
    graph={k:[] for k in ("packed_root_storage","resources","node_relationships","geometry","skin_binds","skeleton","animations")}
    witness=dict(schema="asset-assistant/private-avian-packed-semantic-witness/v1",godot={"hash":GODOT_BUILD},scene_sha256=sha(scene),node_ids=list(ids),id_paths_count=0,nonempty_id_paths=0,dependencies=[],graph=graph)
    grid=dataclasses.replace(grid,expected_scene_sha256=sha(scene),expected_scene_bytes=len(scene))
    rule=trust.SceneRule(grid.metadata_sha256,sha(scene),sha(scene),len(scene),len(prefix),sha(prefix),sha(suffix),sha(canonical(graph)),"a"*64,"b"*64)
    return grid,scene,witness,rule


class AvianScopedSceneTrust(unittest.TestCase):
    def test_actual_rule_constants_stay_distinct(self):
        self.assertEqual(set(trust._RULES),{"avian-v17-default-source-grid","avian-v17-lean-torso-source-grid","avian-v2-default-source-grid"})
        self.assertEqual(len({v.graph_sha256 for v in trust._RULES.values()}),3)
        self.assertEqual(len({v.original_sha256 for v in trust._RULES.values()}),3)
    def test_synthetic_positive_and_byte_and_graph_refusals(self):
        g,s,w,r=synthetic_scene()
        # Test-only synthetic rule; production rule hashes never changed.
        with patch.object(trust,"_RULES",{g.fixture_profile:r}):
            self.assertEqual(trust.check_scene_before_load(g,s).ids,(1,2,3,4,5,6))
            self.assertEqual(trust.check_owned_reader_output(g,s,canonical(w)).graph_sha256,r.graph_sha256)
            for bad in (s+b"\0",bytes([s[0]^1])+s[1:],s[:-1]+bytes([s[-1]^1])):
                with self.assertRaises(ManifestError):trust.check_scene_before_load(g,bad)
            with self.assertRaises(ManifestError):trust.check_scene_before_load(dataclasses.replace(g,metadata_sha256="0"*64),s)
            for ids in ((0,2,3,4,5,6),(1,1,3,4,5,6),(-1,2,3,4,5,6)):
                b=bytearray(s);struct.pack_into("<6i",b,r.offset,*ids)
                with self.assertRaises(ManifestError):trust.check_scene_before_load(g,bytes(b))
            b=bytearray(s);struct.pack_into("<6i",b,r.offset,7,8,9,10,11,12)
            self.assertEqual(trust.check_scene_before_load(g,bytes(b)).ids,(7,8,9,10,11,12))
            with self.assertRaises(ManifestError):trust.check_owned_reader_output(g,bytes(b),canonical(w))
            for k,v in (("dependencies",["res://extra"]),("id_paths_count",1),("nonempty_id_paths",1),("node_ids",[7]*6),("scene_sha256","0"*64),("graph",{})):
                j=dict(w);j[k]=v
                with self.assertRaises(ManifestError):trust.check_owned_reader_output(g,s,canonical(j))
            for malformed in (b"",b"{",b'{"x":NaN}',b'{"x":1,"x":2}'):
                with self.assertRaises(ManifestError):trust.check_owned_reader_output(g,s,malformed)