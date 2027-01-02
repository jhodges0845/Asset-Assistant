# SPDX-License-Identifier: GPL-3.0-or-later
"""Private opt-in exact current Avian source-grid scene trust rule.

This is a pure validator, NOT authority to launch Godot, install, publish or
accept a user-submitted witness. The future reviewed host must first validate
normal live source + ordinary GLB + build-owned registry via validate_exact_grid,
validate exact generated scene BEFORE resource loading, run the pinned reader
on owned scratch bytes (no GLB/oracle), independently check child ownership /
runtime, pre/post file identity and atomic delivery. No scene is rewritten.
Only the exact six observed PackedScene node_ids are variable.
"""
from dataclasses import dataclass
import struct
from types import MappingProxyType
from .precision_avian_grid_contract import ExactGridInputs,need,sha,canonical,unique,GODOT_BUILD
import json

@dataclass(frozen=True)
class SceneRule:
    metadata_sha256:str
    original_sha256:str
    fresh_sha256:str
    size:int
    offset:int
    prefix_sha256:str
    suffix_sha256:str
    graph_sha256:str
    semantic_result_sha256:str
    renderer_result_sha256:str

_RULES=MappingProxyType({
    "avian-v17-default-source-grid":SceneRule(
        "9078f3452489f8d489811150002d838e2f4ef05cf341d0e9f378d9cba162deb6",
        "4fe8e3fa9893508c8d0cbd72e83fd2d5a41b0649d120281f44164c974baaae52",
        "587be9192b667143d76d557e0621b52601d8e9e43d6a0df5e1c47c19c9be7196",139551,139355,
        "c0dbea59323d4c35b32893749b39d9fd60e91738699bcf064f314ce08e4af54a",
        "faddda7c0eb57f0ed0c04658daa3aa76b483d973d37811df430881ab2ab36848",
        "0b22be1649c539621f952443ab0d99965377463a60978beb3df63d2b8c39794d",
        "302bf62626b8f1bf2b312941a24fe9295e1584a63ad5d5983c44a99ec59a88ef",
        "6d6dec4e565a1e15e380d9f66b4b244a4a77a3848f4418ac5bacdfcc249f237d"),
    "avian-v17-lean-torso-source-grid":SceneRule(
        "c73a062a1a975edbeb335bd3d3384989e1fb9ba40a7d68cfcc62ed920e6b1c7e",
        "8465283195eac3719107dbf23852f86747b271384d7a5fe8aa47b633d49c33d8",
        "f30ab69dada37f3d8443e7f214cdafd0c347552806f5efd8694fbc9c4f3ef63e",139495,139299,
        "bf9d5b61d0904fd402b76b51585b6e10a5a59b70908bc118128841f64106ff87",
        "faddda7c0eb57f0ed0c04658daa3aa76b483d973d37811df430881ab2ab36848",
        "9cb71be7418ee063219a5411e17fbaaa2c49e821cf6db78304ca1cffaed2b70e",
        "3f03f9dc1905b61721cfbace488648fe1776f30f0389e7fffb83224b60e97d29",
        "0717234ff2817e276078d26b4942238c6288dfa5b38171ece36598c9817fe353"),
    "avian-v2-default-source-grid":SceneRule(
        "f9d931c4133e86277fc7429c9e8be700e26777ad188e0152f266aa02d0bdfee6",
        "28ad39f9ce4f1a1d27c01ebe2e7ff748db05f72933bf8276a6dfd5402375359e",
        "c74a9e9adef002a03979f755cf4d4a384aad806d31b9980a4d6b7d50c2c98e4b",139535,139339,
        "903799f3f574f50f5e4b3ab199ee248a177920035f96d665503457f55a953c16",
        "faddda7c0eb57f0ed0c04658daa3aa76b483d973d37811df430881ab2ab36848",
        "74ff8622fc2fef4e89ba32c891384fdb87b764174dcc9543d7b051cf34c1d6b0",
        "13f0eb6239d391aac2e6a025162acaf666856ca905b38d5380e5dec44ce4f8b5",
        "f1d7732f2d07fece175459c2d6f448379a471cc88c597d076364fe0bbc0d1f27"),
})

@dataclass(frozen=True)
class ScenePreload:
    profile:str
    scene_sha256:str
    ids:tuple[int,...]

@dataclass(frozen=True)
class SceneObservation:
    """Sample-qualified scoped graph matching, no publication authority."""
    profile:str
    scene_sha256:str
    graph_sha256:str
    witness_sha256:str

def _rule(grid):
    need(type(grid)is ExactGridInputs and grid.fixture_profile in _RULES,"Exact selected Avian grid required")
    rule=_RULES[grid.fixture_profile]
    need(grid.metadata_sha256==rule.metadata_sha256 and grid.expected_scene_sha256==rule.original_sha256 and grid.expected_scene_bytes==rule.size,"Only exact build-pinned metadata and original scene contract accepted")
    return rule

def check_scene_before_load(grid,scene):
    rule=_rule(grid)
    need(type(scene)is bytes and len(scene)==rule.size,"Exact scene size required")
    i=rule.offset
    need(sha(scene[:i])==rule.prefix_sha256 and sha(scene[i+24:])==rule.suffix_sha256,"Non-ID scene bytes differ")
    need(scene[i-17:i-8]==b"node_ids\0" and struct.unpack_from("<II",scene,i-8)==(32,6),"Exact known node ID property differs")
    ids=struct.unpack_from("<6i",scene,i)
    need(all(x>0 for x in ids) and len(set(ids))==6,"Invalid six scene node IDs")
    return ScenePreload(grid.fixture_profile,sha(scene),ids)

def check_owned_reader_output(grid,scene,witness):
    """Caller MUST obtain witness from the pinned actual owned Godot reader
    on the identical prevalidated bytes; not a witness/receipt security token."""
    prior=check_scene_before_load(grid,scene);rule=_rule(grid)
    need(type(witness)is bytes and 0<len(witness)<=32*1024*1024,"Bounded actual witness required")
    try:
        w=json.loads(witness.decode("utf8"),object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("Nonfinite")))
        need(type(w)is dict and set(w)=={"schema","godot","scene_sha256","node_ids","id_paths_count","nonempty_id_paths","dependencies","graph"},"Actual graph receipt fields differ")
        need(w["schema"]=="asset-assistant/private-avian-packed-semantic-witness/v1" and type(w["godot"])is dict and w["godot"].get("hash")==GODOT_BUILD and w["scene_sha256"]==prior.scene_sha256,"Wrong exact build or fresh scene receipt")
        need(type(w["node_ids"])is list and len(w["node_ids"])==6 and all(type(x)is int for x in w["node_ids"]) and tuple(w["node_ids"])==prior.ids and type(w["id_paths_count"])is int and w["id_paths_count"]==0 and type(w["nonempty_id_paths"])is int and w["nonempty_id_paths"]==0 and w["dependencies"]==[],"Actual six IDs or dependency/ID recovery changed")
        g=w["graph"]
        need(type(g)is dict and set(g)=={"packed_root_storage","resources","node_relationships","geometry","skin_binds","skeleton","animations"} and sha(canonical(g))==rule.graph_sha256,"Exact complete actual graph differs")
    except (ValueError,UnicodeError,TypeError,RecursionError) as e:
        from .precision_fixture_registry import ManifestError
        if isinstance(e,ManifestError):raise
        raise ManifestError("Malformed graph receipt") from e
    return SceneObservation(prior.profile,prior.scene_sha256,rule.graph_sha256,sha(witness))
