# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone exact-fixture scalar worker, not enabled in any installed build.

The supervisor must independently establish immutable trusted code/runtime,
source ownership, held input identity, owned output identity and exit evidence.
This worker is not a sandbox or a parser for arbitrary uploaded Blend files.
No profile policy is configured; activation needs a separately reviewed build
anchor and actual Blender/supervisor qualification. Imports only stdlib and the
pinned Blender installation (NumPy, bpy, bpy_extras) at execution.
"""
from pathlib import Path
import hashlib
import hmac
import io
import json
import math
import re
import sys
import zipfile

POLICY_SHA256 = None  # Deliberately inert: reviewed build must supply an anchor.
MAX_RESOURCE = 64 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
MAX_PROTOCOL = 64 * 1024
REQUEST = "asset-assistant/precision-worker-request/v2"
RESULT = "asset-assistant/precision-worker-result/v2"
BACKEND = "scalar64_raw_cubic"
BASE = {"schema", "worker_id", "backend", "profile", "identity",
        "proof_sha256", "manifest_sha256", "registry_sha256",
        "runtime", "inputs", "outputs"}
STATIC_REQUIRED = {"content.json", "extraction.json", "curve_index.json", "curves.npz"}
RESERVED = { "con", "prn", "aux", "nul" } | {
    f"{prefix}{i}" for prefix in ("com", "lpt") for i in range(10)}
PATH = re.compile(r'pose\.bones\["([a-zA-Z0-9_.-]+)"\]\.(location|rotation_quaternion)\Z')


class WorkerError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise WorkerError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def exact_fields(value, fields):
    need(type(value) is dict and set(value) == set(fields),
         "Unexpected document fields")
    return value


def _unique(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "Duplicate JSON key")
        out[key] = value
    return out


def _bad_number(_):
    raise WorkerError("Invalid numeric constant")


def document(data, limit, *, canonical_only=False):
    need(type(data) is bytes and 0 < len(data) <= limit, "Document budget")
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=_unique,
                     parse_constant=_bad_number)
    need(type(obj) is dict, "Expected object")
    if canonical_only:
        need(hmac.compare_digest(canonical(obj), data), "Noncanonical document")
    return obj


def digest(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value),
         "Invalid digest")
    return value


def token(value):
    need(type(value) is str and re.fullmatch("[a-z0-9][a-z0-9_.-]{0,95}", value),
         "Invalid identifier")
    return value


def size(value, maximum=MAX_RESOURCE):
    need(type(value) is int and 0 < value <= maximum, "Outside size budget")
    return value


def name(value):
    # All reviewed worker resources are fixed flat portable names.
    need(type(value) is str and re.fullmatch("[a-z0-9][a-z0-9_.-]{0,95}", value)
         and not value.endswith(".") and value.split(".")[0] not in RESERVED,
         "Nonportable resource name")
    return value


def pin(row):
    exact_fields(row, {"sha256", "size_bytes"})
    digest(row["sha256"])
    size(row["size_bytes"])


def verified_bytes(path, row):
    pin(row)
    # Parent holds this exact file identity and forbids writes/replacement.
    with path.open("rb") as stream:
        data = stream.read(row["size_bytes"] + 1)
    need(len(data) == row["size_bytes"] and
         hmac.compare_digest(sha(data), row["sha256"]), "Resource bytes mismatch")
    return data


def policy_document(data, anchor):
    """The anchor comes only from installed code, never a candidate request."""
    need(anchor is not None and hmac.compare_digest(digest(anchor), sha(data)),
         "No reviewed worker policy or policy digest mismatch")
    policy = document(data, MAX_PROTOCOL, canonical_only=True)
    exact_fields(policy, BASE - {"schema"})
    need(policy["backend"] == BACKEND, "Wrong backend")
    token(policy["worker_id"]); token(policy["profile"])
    for key in ("proof_sha256", "manifest_sha256", "registry_sha256"):
        digest(policy[key])
    identity = exact_fields(policy["identity"], {"provider", "recipe_sha256",
        "content_sha256", "ownership_sha256", "source_sha256", "engine_build"})
    token(identity["provider"]); token(identity["engine_build"])
    for key in ("recipe_sha256", "content_sha256", "ownership_sha256", "source_sha256"):
        digest(identity[key])
    runtime = exact_fields(policy["runtime"], {
        "blender_build", "executable_sha256", "runtime_manifest_sha256"})
    token(runtime["blender_build"])
    digest(runtime["executable_sha256"]); digest(runtime["runtime_manifest_sha256"])
    inputs = policy["inputs"]
    need(type(inputs) is dict and STATIC_REQUIRED <= set(inputs) and
         len(inputs) < 64 and "snapshot.blend" not in inputs, "Static inventory")
    for key, row in inputs.items():
        name(key); pin(row)
    need(sum(row["size_bytes"] for row in inputs.values()) < MAX_TOTAL, "Input budget")
    exact_fields(policy["outputs"], {"raw.glb"})
    pin(policy["outputs"]["raw.glb"])
    return policy


def expected_documents(policy, worker_sha, snapshot):
    digest(worker_sha)
    exact_fields(snapshot, {"name", "size_bytes", "sha256"})
    need(snapshot["name"] == "snapshot.blend", "Snapshot name")
    digest(snapshot["sha256"]); size(snapshot["size_bytes"])
    need(sum(row["size_bytes"] for row in policy["inputs"].values()) +
         snapshot["size_bytes"] <= MAX_TOTAL, "Combined input budget")
    req = {**policy, "schema": REQUEST, "runtime": {
        **policy["runtime"], "worker_sha256": worker_sha}, "snapshot": snapshot}
    request = canonical(req)
    result = canonical({"schema": RESULT, "worker_id": req["worker_id"],
        "backend": BACKEND, "profile": req["profile"], "runtime": req["runtime"],
        "request_sha256": sha(request), "status": "ok", "outputs": req["outputs"]})
    need(len(request) <= MAX_PROTOCOL and len(result) <= MAX_PROTOCOL, "Protocol budget")
    return request, result


def prepare(policy, worker_sha, request, inputs):
    """Pure protocol/content validation against captured bytes; no request paths."""
    need(type(inputs) is dict and set(inputs) == set(policy["inputs"]) |
         {"snapshot.blend"}, "Unexpected input inventory")
    for key, row in policy["inputs"].items():
        data = inputs[key]
        need(type(data) is bytes and len(data) == row["size_bytes"] and
             hmac.compare_digest(sha(data), row["sha256"]), "Static input mismatch")
    snap = inputs["snapshot.blend"]
    need(type(snap) is bytes, "Immutable snapshot required")
    expected, result = expected_documents(policy, worker_sha, {
        "name": "snapshot.blend", "size_bytes": len(snap), "sha256": sha(snap)})
    need(type(request) is bytes and hmac.compare_digest(request, expected),
         "Request does not match independently rebuilt v2 bytes")
    return result


def curve_payload(policy, inputs, np):
    """Validate exact archived float32 arrays and fixed safe RNA paths."""
    ext = document(inputs["extraction.json"], MAX_RESOURCE)
    content = document(inputs["content.json"], MAX_RESOURCE)
    # The four separately reviewed scalar fixtures have two exact archival
    # encodings. The canonical content SHA is identical in either representation.
    if set(content) == {"sha", "content", "source_blend_sha256"}:
        digest(content["source_blend_sha256"])
        need(content["sha"] == sha(canonical(content["content"])), "Content wrapper mismatch")
        content = content["content"]
    exact_fields(content, {"recipe", "object_type", "preset", "scale", "rig_recipe",
        "generator", "counts", "vertices", "polygons", "edges", "uv", "bones",
        "weights", "transforms", "smooth", "bone_collections", "bone_records"})
    need(ext["kind"] == policy["profile"] and
         ext["content_sha"] == policy["identity"]["content_sha256"] ==
         sha(canonical(content)) and
         ext["curve_storage_sha"] == policy["identity"]["source_sha256"] and
         ext["idx_sha"] == sha(inputs["curve_index.json"]) and
         ext["curves_npz_sha"] == sha(inputs["curves.npz"]), "Fixture source binding")
    need(ext["curve_count"] == 308 and type(ext["scalar_keys"]) is int and
         0 < ext["scalar_keys"] <= 308 * 2048, "Curve inventory")
    names = ext["object_names"]
    need(type(names) is list and len(names) == len(set(names)) == 3 and
         all(type(n) is str and 0 < len(n) <= 128 for n in names), "Object identity")
    for n in ("source_action", "export_action"):
        need(type(ext[n]) is str and 0 < len(ext[n]) <= 128, "Action name")
    need(ext["source_action"] != ext["export_action"], "Action identity collision")
    idx = json.loads(inputs["curve_index.json"].decode("utf-8"),
                     object_pairs_hook=_unique, parse_constant=_bad_number)
    need(type(idx) is list and len(idx) == 308, "Index inventory")
    bones = {b[0] for b in content["bone_records"]}
    need(len(bones) == 52, "Expected exact rest hierarchy")
    payload, rolling = {}, hashlib.sha256()
    expected = {f"{prop}_{n:03d}" for n in range(len(idx))
                for prop in ("co", "left", "right")}
    # Inspect pinned ZIP headers before NumPy allocation; no executable pickle.
    with zipfile.ZipFile(io.BytesIO(inputs["curves.npz"])) as z:
        entries = z.infolist()
        need(len(entries) == len(expected) and
             {x.filename for x in entries} == {key + ".npy" for key in expected} and
             all(0 < x.file_size <= 2048 * 8 + 1024 and not x.flag_bits & 1
                 for x in entries), "NPZ member inventory/budget")
    with np.load(io.BytesIO(inputs["curves.npz"]), allow_pickle=False) as z:
        need(set(z.files) == expected, "Curve array inventory")
        for n, row in enumerate(idx):
            exact_fields(row, {"path", "index", "count"})
            match = PATH.fullmatch(row["path"]) if type(row["path"]) is str else None
            need(match and match[1] in bones and type(row["index"]) is int and
                 0 <= row["index"] < (3 if match[2] == "location" else 4),
                 "Unexpected RNA channel")
            count = size(row["count"], 2048)
            key = (row["path"], row["index"])
            need(key not in payload and count >= 2, "Duplicate or empty curve")
            arrays = []
            for prop in ("co", "left", "right"):
                arr = z[f"{prop}_{n:03d}"]
                need(arr.dtype == np.dtype("<f4") and arr.shape == (count, 2) and
                     np.isfinite(arr).all(), "Nonfinite or wrong curve storage")
                arrays.append(arr.copy()); rolling.update(arr.tobytes())
            co, left, right = arrays
            need(np.min(np.diff(co[:, 0].astype(float))) >= .0151 and
                 np.all(right[:-1, 0] >= co[:-1, 0]) and
                 np.all(left[1:, 0] <= co[1:, 0]) and
                 np.all(right[:-1, 0] <= left[1:, 0]), "Unsafe time handles")
            payload[key] = arrays
    order = tuple(tuple(row) for row in ext["original_curve_order"])
    need(len(order) == len(payload) and set(order) == set(payload) and
         sum(len(row[0]) for row in payload.values()) == ext["scalar_keys"] and
         rolling.hexdigest() == ext["curve_storage_sha"], "Curve exact byte/order pin")
    ranges = [min(a[0][0, 0] for a in payload.values()),
              max(a[0][-1, 0] for a in payload.values())]
    need(list(map(float, ranges)) == ext["source_action_range"] and ranges[0] == 1,
         "Exact source frame range")
    return ext, content, payload, order


def zero_origin(payload, np):
    shifted = {}
    for key, rows in payload.items():
        arrs = []
        for old in rows:
            arr = old.copy()
            x = old[:, 0].astype(float) - 1.
            arr[:, 0] = x.astype(np.float32)
            need(np.array_equal(arr[:, 0].astype(float), x), "Nonexact origin shift")
            arrs.append(arr)
        need(np.array_equal(np.diff(rows[0].astype(float), axis=0),
                            np.diff(arrs[0].astype(float), axis=0)) and
             all(np.array_equal(rows[k].astype(float) - rows[0],
                                arrs[k].astype(float) - arrs[0]) for k in (1, 2)) and
             np.min(np.diff(arrs[0][:, 0].astype(float))) >= .0151,
             "Shift changed duration, handles or spacing")
        shifted[key] = arrs
    return shifted


def _numbers(x, np):
    return np.asarray(x, dtype="<f4").tobytes()


def fingerprint(root, body, rig, np):
    # Exact byte contract from independently reviewed private fixture evidence.
    mesh = body.data
    vertices = np.empty(len(mesh.vertices)*3, dtype="<f4")
    mesh.vertices.foreach_get("co", vertices)
    faces = [list(p.vertices) for p in mesh.polygons]
    edges = sorted((min(e.vertices), max(e.vertices), bool(e.use_seam),
                    bool(e.use_edge_sharp)) for e in mesh.edges)
    uv = []
    for layer in mesh.uv_layers:
        a = np.empty(len(layer.data)*2, dtype="<f4")
        layer.data.foreach_get("uv", a)
        uv.append((layer.name, sha(a.tobytes())))
    bones = []
    for n in sorted(rig.data.bones.keys()):
        b = rig.data.bones[n]
        bones.append((n, b.parent.name if b.parent else None,
                      bool(b.use_deform), bool(b.use_connect),
                      sha(_numbers(b.matrix_local, np)),
                      sha(_numbers(b.head_local, np)), sha(_numbers(b.tail_local, np))))
    weights = [sorted((body.vertex_groups[g.group].name, float(g.weight).hex())
                      for g in v.groups) for v in mesh.vertices]
    transforms = {o.type: sha(_numbers(o.matrix_basis, np) +
                  _numbers(o.matrix_parent_inverse, np) +
                  _numbers(o.matrix_world, np)) for o in (root, body, rig)}
    return {"recipe": str(root.get("asset_assistant_canine_recipe_identity")),
            "object_type": str(root.get("object_type")),
            "preset": str(root.get("body_preset")),
            "scale": float(root.get("coordinate_scale", 0.)).hex(),
            "rig_recipe": str(rig.get("asset_assistant_canine_recipe_identity")),
            "generator": str(root.get("generator")),
            "counts": [len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(bones)],
            "vertices": sha(vertices.tobytes()), "polygons": sha(canonical(faces)),
            "edges": sha(canonical(edges)), "uv": uv, "bones": sha(canonical(bones)),
            "weights": sha(canonical(weights)), "transforms": transforms,
            "smooth": sha(canonical([bool(p.use_smooth) for p in mesh.polygons])),
            "bone_collections": len(rig.data.collections), "bone_records": bones}


BASE_ATTRIBUTES = {".select_vert", "position", ".corner_vert", ".corner_edge",
                   ".select_poly", "sharp_face", ".edge_verts", ".select_edge", "UVMap"}


def verify_neutral(root, body, rig, expected, np):
    """Independent narrow snapshot checks, in addition to parent ownership check."""
    need(root.type == "EMPTY" and root.parent is None and set(root.children) ==
         {body, rig} and body.type == "MESH" and rig.type == "ARMATURE" and
         all(not o.library and not o.override_library and not o.animation_data and
             not o.constraints for o in (root, body, rig)), "Owned object tree")
    need(root.get("asset_assistant_asset_id") and rig.get("asset_assistant_rig_id") and
         not root.get("asset_assistant_semantic_operations") and
         root.get("generator") in ("object_generator", "humanoid_blockout") and
         root.get("object_type") == "quadruped_v17_preview" and
         root.get("asset_assistant_canine_recipe_identity") == "canine/17/rig-17" and
         root.get("coordinate_scale") == .01, "Owned recipe metadata")
    need(all(np.array_equal(np.array(o.matrix_world), np.eye(4))
             for o in (root, body, rig)) and
         all(tuple(o.users_collection) == tuple(root.users_collection)
             for o in (body, rig)) and len(root.users_collection) == 1, "Neutral scope")
    mesh = body.data
    need(not mesh.library and not mesh.override_library and not mesh.animation_data and
         not mesh.shape_keys and not mesh.materials and not mesh.color_attributes and
         not mesh.has_custom_normals and not body.children and mesh.users == 1 and
         not mesh.keys() and not (set(body.keys()) - {"part_name", "body_part"}) and
         not ({a.name for a in mesh.attributes} - BASE_ATTRIBUTES) and
         len(mesh.uv_layers) == 1 and mesh.uv_layers[0].name == "UVMap" and
         not any(p.use_smooth or p.material_index for p in mesh.polygons) and
         not any(e.use_edge_sharp or e.use_seam for e in mesh.edges), "Owned mesh only")
    need(not rig.children and rig.data.users == 1 and not rig.data.library and
         not rig.data.override_library and not rig.data.animation_data and
         not rig.data.collections and not rig.data.keys() and
         not (set(rig.keys()) - {"asset_assistant_rig_id",
                                "asset_assistant_canine_recipe_identity"}) and
         not any(b.constraints or b.custom_shape or b.keys() or
                 not np.allclose(np.array(b.matrix_basis), np.eye(4), atol=1e-7, rtol=0)
                 for b in rig.pose.bones) and
         not any(b.keys() for b in rig.data.bones) and
         not any(g.lock_weight for g in body.vertex_groups), "Owned neutral rig only")
    need(len(body.modifiers) == 1, "Exact armature modifier")
    mod = body.modifiers[0]
    need(mod.type == "ARMATURE" and mod.object == rig and
         not mod.use_deform_preserve_volume and mod.use_vertex_groups and
         not mod.use_bone_envelopes and mod.show_viewport and mod.show_render,
         "Exact skin modifier")
    need(canonical(fingerprint(root, body, rig, np)) == canonical(expected),
         "Exact live snapshot geometry/rest/weights/UV fingerprint")


def capture(action, slot, action_bag, np):
    result = {}
    for fc in action_bag(action, slot).fcurves:
        key = (fc.data_path, fc.array_index)
        need(key not in result and fc.extrapolation == "CONSTANT" and
             not fc.modifiers and all(k.interpolation == "BEZIER" and
             k.handle_left_type == "FREE" and k.handle_right_type == "FREE"
             for k in fc.keyframe_points), "Native channel storage")
        arrs = []
        for prop in ("co", "handle_left", "handle_right"):
            arr = np.empty(len(fc.keyframe_points)*2, dtype="<f4")
            fc.keyframe_points.foreach_get(prop, arr)
            arrs.append(arr.reshape(-1,2))
        result[key] = arrs
    return result


def same(left, right, np):
    return left.keys() == right.keys() and all(
        a.shape == b.shape and a.dtype == b.dtype and a.tobytes() == b.tobytes()
        for key in left for a,b in zip(left[key],right[key]))


def export_raw(policy, ext, expected, payload, order, snapshot_path, output_path):
    import bpy
    import numpy as np
    from bpy_extras.anim_utils import action_ensure_channelbag_for_slot as bag
    need(bpy.app.version == (5,2,1) and
         bpy.app.build_hash.decode() == policy["runtime"]["blender_build"],
         "Exact Blender build")
    scene = bpy.context.scene
    for ob in list(scene.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    need(not bpy.data.actions, "Factory scene contains Action data")
    with bpy.data.libraries.load(str(snapshot_path), link=False) as (src, dest):
        need(sorted(src.objects) == sorted(ext["object_names"]) and not src.actions
             and not src.materials and not src.images and not src.texts,
             "Snapshot is not isolated owned object data")
        dest.objects = list(src.objects)
    need(len(dest.objects) == 3 and all(ob is not None for ob in dest.objects),
         "Incomplete snapshot objects")
    by_type = {ob.type: ob for ob in dest.objects}
    need(set(by_type) == {"EMPTY","MESH","ARMATURE"}, "Snapshot types")
    root, body, rig = (by_type[k] for k in ("EMPTY","MESH","ARMATURE"))
    for ob in dest.objects:
        scene.collection.objects.link(ob)
    bpy.context.view_layer.update()
    verify_neutral(root, body, rig, expected, np)
    need(not bpy.data.actions and not bpy.data.texts and not body.data.materials,
         "Unexpected action/text/material data")
    scene.render.fps = 24; scene.render.fps_base = 1.
    scene.frame_start = 1; scene.unit_settings.scale_length = 1.; scene.frame_set(1)
    shift = zero_origin(payload, np)
    action = bpy.data.actions.new(ext["source_action"])
    need(action.name == ext["source_action"], "Action name collision")
    slot = action.slots.new("OBJECT", rig.name)
    channels = bag(action, slot)
    for path, index in order:
        co, left, right = payload[path,index]
        fc = channels.fcurves.new(path,index=index); fc.extrapolation = "CONSTANT"
        fc.keyframe_points.add(len(co)); fc.keyframe_points.foreach_set("co",co.ravel())
        for k in fc.keyframe_points:
            k.interpolation = "BEZIER"; k.handle_left_type = k.handle_right_type = "FREE"
        fc.keyframe_points.foreach_set("handle_left",left.ravel())
        fc.keyframe_points.foreach_set("handle_right",right.ravel()); fc.update()
        rig.pose.bones[PATH.fullmatch(path)[1]].rotation_mode = "QUATERNION"
    need(same(capture(action,slot,bag,np),payload,np) and
         list(action.frame_range) == ext["source_action_range"], "Native exact readback")
    rig.animation_data_create().action = action; rig.animation_data.action_slot = slot
    scene.frame_set(1); action.use_fake_user = True
    copy = action.copy(); copy.name = ext["export_action"]; cs = copy.slots[0]
    need(copy.name == ext["export_action"], "Export Action name collision")
    for fc in bag(copy,cs).fcurves:
        for prop, row in zip(("co","handle_left","handle_right"),shift[fc.data_path,fc.array_index]):
            fc.keyframe_points.foreach_set(prop,row.ravel())
        fc.update()
    need(same(capture(copy,cs,bag,np),shift,np),"Shifted native readback")
    rig.animation_data.action = copy; rig.animation_data.action_slot = cs
    for ob in bpy.context.selected_objects: ob.select_set(False)
    for ob in (root, rig, body): ob.select_set(True)
    bpy.context.view_layer.objects.active = rig
    # Parent-created file and identity bridge; exact exporter behavior is a
    # mandatory later real-worker test. No private native .blend side output.
    need(output_path.is_file() and output_path.stat().st_size == 0,"Expected empty owned output")
    opts = dict(filepath=str(output_path),export_format="GLB",use_selection=True,
        use_active_scene=True,export_yup=True,export_apply=False,export_skins=True,
        export_animations=True,export_animation_mode="ACTIONS",
        export_anim_single_armature=False,export_force_sampling=False,
        export_frame_range=False,export_anim_slide_to_zero=False,
        export_optimize_animation_size=False,export_all_influences=True)
    need(bpy.ops.export_scene.gltf(**opts) == {"FINISHED"}, "Raw export failed")
    need(same(capture(copy,cs,bag,np),shift,np) and
         same(capture(action,slot,bag,np),payload,np), "Export mutated source curve storage")
    rig.animation_data.action = action; rig.animation_data.action_slot = slot
    bpy.data.actions.remove(copy); scene.frame_set(1)
    need(canonical(fingerprint(root,body,rig,np)) == canonical(expected),
         "Export mutated owned content")
    verified_bytes(output_path,policy["outputs"]["raw.glb"])


def main():
    # Deliberately no command-line policy, profile, code or input path.
    need(POLICY_SHA256 is not None,"No reviewed installed policy")
    scratch = Path.cwd()
    argv = sys.argv[sys.argv.index("--")+1:]
    request_path = scratch/"request.json"; result_path = scratch/"result.json"
    need(argv == ["--request",str(request_path),"--result",str(result_path)],
         "Unexpected worker arguments")
    with Path(__file__).with_name("precision_worker_policy.json").open("rb") as f:
        policy = policy_document(f.read(MAX_PROTOCOL+1),POLICY_SHA256)
    worker_sha = sha(Path(__file__).read_bytes())
    input_dir = scratch/"inputs"; output_dir = scratch/"outputs"
    need({p.name for p in input_dir.iterdir()} == set(policy["inputs"])|{"snapshot.blend"}
         and {p.name for p in output_dir.iterdir()} == {"raw.glb"}, "Fixed scratch inventory")
    inputs = {key: verified_bytes(input_dir/key,row) for key,row in policy["inputs"].items()}
    with (input_dir/"snapshot.blend").open("rb") as f:
        inputs["snapshot.blend"] = f.read(MAX_RESOURCE+1)
    with request_path.open("rb") as f:
        result = prepare(policy,worker_sha,f.read(MAX_PROTOCOL+1),inputs)
    import numpy as np
    ext,expected,payload,order = curve_payload(policy,inputs,np)
    zero_origin(payload,np)
    export_raw(policy,ext,expected,payload,order,input_dir/"snapshot.blend",output_dir/"raw.glb")
    # Result last, in-place in parent-owned empty file; parent independently
    # compares canonical bytes, actual output and owned terminated job evidence.
    with result_path.open("r+b") as f:
        need(f.read(1) == b"", "Expected empty owned result")
        need(f.write(result) == len(result), "Truncated result write")
        f.truncate(); f.flush()


if __name__ == "__main__":
    main()
