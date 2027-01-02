# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic host-independent validation; no saved mesh, scene or private receipt."""
import dataclasses
import hashlib
import json
import unittest
from pathlib import Path
from object_core.precision_fixture_registry import TrustAnchor, ManifestError, load_registry
from object_core.precision_companion_dispatch import CompanionBackend, PreparedCompanion, prepare_experimental_companion
from object_core.precision_package_io import VerifiedResource
from object_core import precision_avian_grid_contract as grid

DATA=Path(__file__).resolve().parents[2]/"blender_adapter"/"avian_grid_data"
ANCHOR=TrustAnchor("a7b47bdbb8a95c865436e90f5d1b7629d568671900b0e9e1d7ea867360ddbfc0")


def synthetic(case="default"):
    """Purpose-built fake observations, with an entirely synthetic trust anchor."""
    revised=case=="v2-default"
    base_case="default" if revised else case
    own=base_case=="default"
    profile=grid.WALK_V2_DEFAULT_PROFILE if revised else grid.PROFILES[base_case]
    recipe=grid.canonical(dict(profile=base_case,provider="avian",recipe_version="17"))
    content=grid.canonical(dict(vertices=[None]*312,bones=[None]*16,
        schema="asset-assistant/avian-source-content/v3" if own else "asset-assistant/avian-source-content/v4-lean-host"))
    source=grid.canonical(dict(nominal_rational_requires_separate_glb_verification=True,
        clips=[dict(name=name,intervals=n,duration_observed_hex=dur,nominal_rational_duration=nom,loop=True,curves=[{"synthetic":True}],**({"avian_walk_revision":grid.WALK_V2_MARKER} if revised and name=="Walk" else {})) for name,n,dur,nom in grid.CLIPS]))
    ownership=grid.canonical(dict(schema="asset-assistant/avian-source-ownership/v3" if own else "asset-assistant/avian-source-ownership/v4-lean-host",
        recipe_sha256=grid.sha(recipe),content_sha256=grid.sha(content),source_sha256=grid.sha(source)))
    obs=grid.ObservationBytes(recipe,content,ownership,source,"9e2066aef7ef")
    actual_profile,identity,clips=grid.observe_identity(obs)
    assert actual_profile==profile
    fake_glb=b"synthetic GLB payload";fake_scene=b"synthetic scene payload"
    proof={k:"a"*64 for k in ("native_result_sha256","headless_result_sha256","renderer_result_sha256","stock_red_result_sha256")}
    metadata=dict(schema=grid.SCHEMA,profile=profile,backend="avian_source_grid",identity=vars(identity),clips=clips,
        source_glb=dict(sha256=grid.sha(fake_glb),size_bytes=len(fake_glb)),standalone_scene=dict(sha256=grid.sha(fake_scene),size_bytes=len(fake_scene)),proof=proof,
        godot=dict(build=grid.GODOT_BUILD,exe_sha256=grid.GODOT_SHA),archive_code_allowed=False,stock30_qualified=False,qualification="sampled_explicit_default_opt_in_only" if revised else "sampled_private_not_product_enabled")
    return obs,metadata,fake_glb,fake_scene


def assemble(obs,metadata,glb,scene):
    """Synthetic caller anchor exercises validators; NOT the product build anchor."""
    profile,identity,_=grid.observe_identity(obs)
    data=grid.canonical(metadata)
    digest=grid.sha(data)
    registry_data=grid.canonical(dict(schema="asset-assistant/precision-fixtures/v1",profiles={profile:
        dict(backend="avian_source_grid",identity=vars(identity),manifest_sha256=digest,proof_sha256=grid.sha(grid.canonical(metadata["proof"])),
             resources={"grid-profile.json":{"size_bytes":len(data),"sha256":digest}})}))
    anchor=TrustAnchor(grid.sha(registry_data))
    selected=load_registry(registry_data,anchor).select(profile,identity)
    prepared=PreparedCompanion(selected,CompanionBackend.AVIAN_SOURCE_GRID,(VerifiedResource("grid-profile.json",digest,data),))
    return registry_data,anchor,obs,prepared,glb,scene


def qualified_synthetic(case="default"):
    values=assemble(*synthetic(case))
    return grid.validate_exact_grid(*values[:-1]),values


class AvianGridContractTests(unittest.TestCase):
    def test_exact_build_owned_data_inventory(self):
        registry=load_registry((DATA/"registry.json").read_bytes(),ANCHOR)
        self.assertEqual({f.profile for f in registry.fixtures},set(grid.FIXTURE_BASE_PROFILES))
        for f in registry.fixtures:
            blob=(DATA/"profiles"/f.profile/"grid-profile.json").read_bytes()
            metadata=grid.json_exact(blob)
            self.assertEqual(grid.sha(blob),f.manifest_sha256)
            self.assertEqual(vars(f.identity),metadata["identity"])
            self.assertEqual(metadata["profile"],f.profile)
            self.assertEqual(metadata["backend"],"avian_source_grid")
            self.assertFalse(metadata["archive_code_allowed"])
            self.assertFalse(metadata["stock30_qualified"])
            self.assertEqual(metadata["qualification"],"sampled_explicit_default_opt_in_only" if f.profile==grid.WALK_V2_DEFAULT_PROFILE else "sampled_private_not_product_enabled")
            self.assertEqual([(r["name"],r["intervals"],r["duration_hex"],r["nominal_duration"]) for r in metadata["clips"]],list(grid.CLIPS))
            self.assertEqual(f.proof_sha256,grid.sha(grid.canonical(metadata["proof"])))
    def test_synthetic_positive_and_anchor_separation(self):
        for case in (*grid.PROFILES,"v2-default"):
            with self.subTest(case=case):
                trust,values=qualified_synthetic(case)
                self.assertEqual(grid.require_exact_scene_bytes(trust,values[-1]),values[-1])
                with self.assertRaises(ManifestError):
                    grid.validate_exact_grid(values[0],ANCHOR,*values[2:-1])
    def test_revised_default_only_and_v17_preserved(self):
        for case in grid.PROFILES:
            obs,metadata,_,_=synthetic(case)
            self.assertEqual(grid.observe_identity(obs)[0],grid.PROFILES[case])
            self.assertEqual(metadata["qualification"],"sampled_private_not_product_enabled")
        obs,metadata,glb,scene=synthetic("v2-default")
        self.assertEqual(grid.observe_identity(obs)[0],grid.WALK_V2_DEFAULT_PROFILE)
        self.assertEqual(metadata["qualification"],"sampled_explicit_default_opt_in_only")
        # Even a caller-created test-only anchor cannot mislabel V2 as legacy.
        bad=dict(metadata,qualification="sampled_private_not_product_enabled")
        with self.assertRaises(ManifestError):
            grid.validate_exact_grid(*assemble(obs,bad,glb,scene)[:-1])
        for case,index,revision in (("lean-torso",0,grid.WALK_V2_MARKER),
                                    ("default",0,"unknown"),
                                    ("default",1,grid.WALK_V2_MARKER),
                                    ("default",2,grid.WALK_V2_MARKER)):
            obs,_,_,_=synthetic(case)
            doc=grid.json_exact(obs.source);doc["clips"][index]["avian_walk_revision"]=revision
            source=grid.canonical(doc);ownership=grid.json_exact(obs.ownership)
            ownership["source_sha256"]=grid.sha(source)
            changed=dataclasses.replace(obs,source=source,ownership=grid.canonical(ownership))
            with self.assertRaises(ManifestError):
                grid.observe_identity(changed)

    def test_malformed_canonical_values(self):
        for bad in (b"",b"{}",b'{"x":1,"x":1}',b'{"x":NaN}',b'{"x":1 }',b'[]',b"\xff"):
            if bad==b"{}":
                self.assertEqual(grid.json_exact(bad),{})
            else:
                with self.subTest(bad=bad),self.assertRaises(ManifestError):
                    grid.json_exact(bad)
        self.assertFalse(grid.digest(None))
        self.assertFalse(grid.digest("x"*64))
    def test_live_source_mutation_refused(self):
        obs,metadata,glb,scene=synthetic()
        for name,value in (("blender_build","other"),("recipe",b'{}'),("content",b'{}'),("ownership",b'{}'),("source",b'{}')):
            with self.subTest(name=name),self.assertRaises(ManifestError):
                grid.observe_identity(dataclasses.replace(obs,**{name:value}))
        s=json.loads(obs.source);s["clips"][0]["duration_observed_hex"]="0x1.3333333333333p+0"
        source=grid.canonical(s);ownership=json.loads(obs.ownership);ownership["source_sha256"]=grid.sha(source)
        with self.assertRaises(ManifestError):
            grid.observe_identity(dataclasses.replace(obs,source=source,ownership=grid.canonical(ownership)))
    def test_metadata_backend_proof_and_bytes_refused(self):
        for key,value in (("stock30_qualified",True),("archive_code_allowed",True),("qualification","other"),("godot",{}),("source_glb",{}),("proof",{"wrong":"a"*64})):
            obs,m,glb,scene=synthetic();m[key]=value
            with self.subTest(key=key),self.assertRaises(ManifestError):
                grid.validate_exact_grid(*assemble(obs,m,glb,scene)[:-1])
        result,values=qualified_synthetic()
        prepared=values[3];resource=prepared.resources[0]
        for altered in (dataclasses.replace(prepared,backend=CompanionBackend.DIRECT_NATIVE),
                        dataclasses.replace(prepared,resources=prepared.resources+prepared.resources),
                        dataclasses.replace(prepared,resources=(dataclasses.replace(resource,data=resource.data+b" "),))):
            with self.assertRaises(ManifestError):
                grid.validate_exact_grid(values[0],values[1],values[2],altered,values[4])
        with self.assertRaises(ManifestError):
            grid.validate_exact_grid(*values[:4],b"changed")
        with self.assertRaises(ManifestError):
            grid.require_exact_scene_bytes(result,b"changed")
    def test_global_default_binding_unavailable(self):
        registry=load_registry((DATA/"registry.json").read_bytes(),ANCHOR)
        fixture=registry.fixtures[0]
        with self.assertRaisesRegex(ManifestError,"unavailable"):
            prepare_experimental_companion(fixture.profile,fixture.identity,CompanionBackend.AVIAN_SOURCE_GRID)