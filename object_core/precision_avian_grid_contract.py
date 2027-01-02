# SPDX-License-Identifier: GPL-3.0-or-later
"""Inert exact normal generated Avian source-grid backend data contract.

No bpy, Godot, filesystem access, publication, runtime registration or authority
from user input. A future reviewed installed host obtains actual observation,
selects via the common build-pinned registry, exports ordinary GLB into owned
scratch and independently validates and reopens the prepared scene. This pure
validator alone is not an authorization or runtime activation.
"""
from dataclasses import dataclass
import hashlib,hmac,json,re
from .precision_fixture_registry import FixtureIdentity,ManifestError,TrustAnchor,load_registry
from .precision_companion_dispatch import PreparedCompanion,CompanionBackend

SCHEMA="asset-assistant/avian-source-grid-runtime-data/v1"
PROFILES={"default":"avian-v17-default-source-grid","lean-torso":"avian-v17-lean-torso-source-grid"}
WALK_V2_MARKER="avian-walk-v2-swing-055"
WALK_V2_DEFAULT_PROFILE="avian-v2-default-source-grid"
FIXTURE_BASE_PROFILES={**{fixture:profile for profile,fixture in PROFILES.items()},WALK_V2_DEFAULT_PROFILE:"default"}
BUILD="blender-5.2.1-9e2066aef7ef"
GODOT_BUILD="6b1d9928daae3867beddb1110a99468b4b09cf34"
GODOT_SHA="8c7728414c31641c0ce9411dc0e00f2f06915890d7fbf94e63b6592379ee491c"
CLIPS=(("Walk",128,"0x1.3333340000000p+0",[6,5]),("Idle",16,"0x1.0000000000000p+2",[4,1]),("Flight",64,"0x1.3333340000000p+0",[6,5]))
HEX=re.compile(r"[0-9a-f]{64}\Z")
MAX_DOC=8*1024*1024
MAX_DATA=16*1024*1024
def need(ok,msg):
    if not ok:raise ManifestError(msg)
def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
def unique(pairs):
    d={}
    for k,v in pairs:
        need(k not in d,"Duplicate field")
        d[k]=v
    return d
def json_exact(data):
    need(type(data)is bytes and 0<len(data)<=MAX_DOC,"Canonical document bound")
    try:
        d=json.loads(data.decode("ascii"),object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("Nonfinite JSON")))
        need(type(d)is dict and canonical(d)==data,"Noncanonical document")
        return d
    except (ValueError,UnicodeError,TypeError,RecursionError) as e:
        if isinstance(e,ManifestError):raise
        raise ManifestError("Invalid document") from e
def digest(s):return type(s)is str and HEX.fullmatch(s) is not None
def fields(d,keys):return type(d)is dict and set(d)==set(keys)
@dataclass(frozen=True)
class ObservationBytes:
    """Canonical fresh observer bytes from the host; not a security capability."""
    recipe:bytes
    content:bytes
    ownership:bytes
    source:bytes
    blender_build:str
@dataclass(frozen=True)
class ExactGridInputs:
    """Private validated byte metadata; no worker or publication authority."""
    fixture_profile:str
    identity:FixtureIdentity
    source_glb:bytes
    expected_scene_sha256:str
    expected_scene_bytes:int
    clip_grid:tuple[tuple[str,int,str,tuple[int,int]],...]
    metadata_sha256:str
def observe_identity(o):
    need(type(o)is ObservationBytes and o.blender_build=="9e2066aef7ef","Exact observed Blender build required")
    r,c,w,s=(json_exact(getattr(o,n)) for n in ("recipe","content","ownership","source"))
    profile=r.get("profile")
    need(type(profile)is str and profile in PROFILES and r.get("provider")=="avian" and r.get("recipe_version")=="17","Unsupported live Avian profile")
    need(type(c.get("vertices"))is list and type(c.get("bones"))is list and len(c["vertices"])==312 and len(c["bones"])==16 and c.get("schema")==("asset-assistant/avian-source-content/v3" if profile=="default" else "asset-assistant/avian-source-content/v4-lean-host"),"Exact observed Avian structure differs")
    need(w.get("schema")==("asset-assistant/avian-source-ownership/v3" if profile=="default" else "asset-assistant/avian-source-ownership/v4-lean-host"),"Exact observed ownership schema differs")
    facts={n+"_sha256":sha(getattr(o,n)) for n in ("recipe","content","source")}
    need(all(w.get(k)==v for k,v in facts.items()),"Observed ownership linkage differs")
    clips=s.get("clips")
    need(type(clips)is list and len(clips)==3 and s.get("nominal_rational_requires_separate_glb_verification") is True,"Exact observed clip source missing")
    grid=[]
    for row,(label,n,duration,nominal) in zip(clips,CLIPS):
        need(type(row)is dict and row.get("name")==label and row.get("intervals")==n and row.get("duration_observed_hex")==duration and row.get("nominal_rational_duration")==nominal and row.get("loop") is True and bool(row.get("curves")),"Observed UI timing or source grid differs")
        grid.append(dict(name=label,intervals=n,duration_hex=duration,nominal_duration=nominal,clip_sha256=sha(canonical(row)),loop=True))
    fixture_profile=PROFILES[profile]
    revision_presence=tuple("avian_walk_revision" in row for row in clips)
    if any(revision_presence):
        need(profile=="default" and revision_presence==(True,False,False)
             and clips[0]["avian_walk_revision"]==WALK_V2_MARKER,
             "Unqualified or misplaced Avian Walk revision")
        fixture_profile=WALK_V2_DEFAULT_PROFILE
    identity=FixtureIdentity("avian",facts["recipe_sha256"],facts["content_sha256"],sha(o.ownership),facts["source_sha256"],BUILD)
    return fixture_profile,identity,grid
def validate_exact_grid(registry_data,anchor,observed,prepared,exported_glb):
    """The host supplies independent build anchor, live observation, and exact
    resources already verified by the common installed dispatch. No fallback.
    """
    profile,identity,grid=observe_identity(observed)
    registry=load_registry(registry_data,anchor)
    fixture=registry.select(profile,identity)
    need(type(prepared)is PreparedCompanion and prepared.backend is CompanionBackend.AVIAN_SOURCE_GRID and fixture==prepared.fixture and fixture.backend==CompanionBackend.AVIAN_SOURCE_GRID.value,"Explicit selected Avian grid backend required")
    need(len(fixture.resources)==len(prepared.resources)==1 and fixture.resources[0].name=="grid-profile.json" and prepared.resources[0].name=="grid-profile.json","Unexpected resource inventory")
    expected=fixture.resources[0];resource=prepared.resources[0];data=resource.data
    need(type(data)is bytes and len(data)==expected.size_bytes and digest(expected.sha256) and hmac.compare_digest(sha(data),expected.sha256) and resource.sha256==expected.sha256==fixture.manifest_sha256,"Exact grid manifest bytes differ")
    m=json_exact(data)
    need(fields(m,("schema","profile","backend","identity","clips","source_glb","standalone_scene","proof","godot","archive_code_allowed","stock30_qualified","qualification")) and m["schema"]==SCHEMA and m["profile"]==profile and m["backend"]==CompanionBackend.AVIAN_SOURCE_GRID.value and m["identity"]==vars(identity) and m["clips"]==grid and m["archive_code_allowed"] is False and m["stock30_qualified"] is False and m["qualification"]==("sampled_explicit_default_opt_in_only" if profile==WALK_V2_DEFAULT_PROFILE else "sampled_private_not_product_enabled"),"Trusted exact source-grid manifest differs")
    need(m["godot"]=={"build":GODOT_BUILD,"exe_sha256":GODOT_SHA},"Exact target build differs")
    proof=m["proof"]
    need(fields(proof,("native_result_sha256","headless_result_sha256","renderer_result_sha256","stock_red_result_sha256")) and all(digest(x)for x in proof.values()) and fixture.proof_sha256==sha(canonical(proof)),"Exact qualified evidence references differ")
    for name in ("source_glb","standalone_scene"):
        q=m[name]
        need(fields(q,("sha256","size_bytes")) and digest(q["sha256"]) and type(q["size_bytes"])is int and 1<=q["size_bytes"]<=MAX_DATA,"Exact output bytes contract differs")
    q=m["source_glb"]
    need(type(exported_glb)is bytes and len(exported_glb)==q["size_bytes"] and hmac.compare_digest(sha(exported_glb),q["sha256"]),"Fresh ordinary export is not exact qualified GLB; hold")
    scene=m["standalone_scene"]
    return ExactGridInputs(profile,identity,exported_glb,scene["sha256"],scene["size_bytes"],tuple((x["name"],x["intervals"],x["duration_hex"],tuple(x["nominal_duration"]))for x in grid),sha(data))

def require_exact_scene_bytes(grid,scene):
    """Check only bytes. Actual clean Godot reopen and atomic delivery remain
    separately required; this does not grant publication authority.
    """
    need(type(grid)is ExactGridInputs and type(scene)is bytes and len(scene)==grid.expected_scene_bytes and hmac.compare_digest(sha(scene),grid.expected_scene_sha256),"Fresh standalone scene not exact qualified bytes; hold")
    return scene