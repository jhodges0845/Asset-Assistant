# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual Blender-only read-only neutral observer tests in a disposable scene.

Run in a fresh background Blender with --factory-startup --disable-autoexec.
Never run this script in an artist's current interactive session.
"""
import sys
sys.dont_write_bytecode = True

from pathlib import Path
import hashlib
import json
import struct
import tempfile
import bpy
import bmesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_adapter
from blender_adapter.precision_neutral_observer import (
    NeutralObservationError, observe_neutral_preview, observe_neutral_preview_v2,
)
from blender_adapter.targets import recipe_export_issues

assert bpy.app.background
# This process is an explicitly isolated disposable factory scene.
bpy.ops.wm.read_factory_settings(use_empty=True)
blender_adapter.register()


def fresh(preset="standard"):
    # Remove only objects and actions created inside this test process.
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    scene = bpy.context.scene
    scene.render.fps = 24
    scene.render.fps_base = 1
    scene.unit_settings.scale_length = 1
    scene.frame_set(1)
    scene.cursor.location = (0, 0, 0)
    settings = scene.humanoid_settings
    settings.object_type = "quadruped_v17_preview"
    settings.quadruped_v17_preview_body_preset = preset
    assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
    root = settings.target
    assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
    body, = (obj for obj in root.children if obj.type == "MESH")
    rig, = (obj for obj in root.children if obj.type == "ARMATURE")
    bpy.context.view_layer.update()
    return root, body, rig, scene


def state():
    """Independent before/after readback including identity/content/selection."""
    rows = []
    for obj in sorted(bpy.data.objects, key=lambda item: item.name):
        row = [obj.name, obj.as_pointer(), obj.type, obj.select_get(),
               obj.parent.name if obj.parent else None,
               [(key, repr(obj[key])) for key in sorted(obj.keys())],
               [tuple(line) for line in obj.matrix_basis],
               [tuple(line) for line in obj.matrix_world],
               [(col.name, col.as_pointer()) for col in obj.users_collection],
               obj.animation_data.action.as_pointer()
               if obj.animation_data and obj.animation_data.action else None]
        if obj.type == "MESH":
            row.extend([obj.data.as_pointer(),
                        [tuple(v.co) for v in obj.data.vertices],
                        [tuple(p.vertices) for p in obj.data.polygons],
                        [(tuple(e.vertices), e.use_seam, e.use_edge_sharp) for e in obj.data.edges],
                        [(loop.vertex_index, loop.edge_index) for loop in obj.data.loops],
                        [[(g.group, g.weight) for g in v.groups] for v in obj.data.vertices],
                        [(u.name, [tuple(e.uv) for e in u.data]) for u in obj.data.uv_layers],
                        [(m.name, m.type, m.show_viewport, m.show_render) for m in obj.modifiers]])
        if obj.type == "ARMATURE":
            row.extend([obj.data.as_pointer(),
                        [(b.name, b.use_deform, [tuple(m) for m in b.matrix_local])
                         for b in obj.data.bones],
                        [(b.name, [tuple(m) for m in b.matrix_basis]) for b in obj.pose.bones]])
        rows.append(row)
    actions = []
    for action in bpy.data.actions:
        channels = []
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for curve in bag.fcurves:
                        channels.append((curve.data_path, curve.array_index,
                                         [(tuple(key.co), tuple(key.handle_left),
                                           tuple(key.handle_right)) for key in curve.keyframe_points]))
        actions.append((action.name, action.as_pointer(), action.users,
                        len(action.slots), channels))
    return hashlib.sha256(repr((rows, actions, bpy.context.scene.frame_current,
                                bpy.context.view_layer.objects.active.as_pointer()
                                if bpy.context.view_layer.objects.active else None)).encode()).hexdigest()


def rejected(root, scene):
    before = state()
    for observer in (observe_neutral_preview, observe_neutral_preview_v2):
        try:
            observer(root, scene)
        except (NeutralObservationError, ValueError):
            pass
        else:
            raise AssertionError("Edited or unsupported fixture was accepted")
        assert state() == before, "Observer mutated rejected scene"


try:
    root, body, rig, scene = fresh()
    before = state()
    first = observe_neutral_preview(root, scene)
    second = observe_neutral_preview(root, scene)
    assert first == second and state() == before
    assert recipe_export_issues(root)[0].status == "ERROR"
    assert not bpy.ops.humanoid.export_asset.poll()
    assert not bpy.ops.humanoid.select_animation_clip.poll()
    digest = [first.recipe_sha256, first.content_sha256, first.ownership_sha256]
    assert all(len(item) == 64 for item in digest)
    print("untouched and repeated: PASS")

    root, body, rig, scene = fresh()
    before = state()
    assert observe_neutral_preview(root, scene) == first and state() == before
    print("independent fresh generation observation: PASS")

    # Same neutral serialized to a newly owned private library and appended.
    # V1 bytes remain explicit; v2 alone canonicalizes the directed edge order.
    first_v2 = observe_neutral_preview_v2(root, scene)
    assert first_v2.recipe == first.recipe
    assert first_v2.content_sha256 != first.content_sha256
    assert first_v2.ownership_sha256 != first.ownership_sha256
    before = state()
    with tempfile.TemporaryDirectory(prefix="asset-assistant-neutral-v2-") as directory:
        snapshot = Path(directory) / "neutral.blend"
        names = sorted(obj.name for obj in (root, body, rig))
        bpy.data.libraries.write(str(snapshot), {root, body, rig})
        assert state() == before, "Library write changed disposable neutral"
        for obj in (root, body, rig):
            bpy.data.objects.remove(obj, do_unlink=True)
        with bpy.data.libraries.load(str(snapshot), link=False) as (source, dest):
            assert sorted(source.objects) == names and not source.actions
            dest.objects = list(source.objects)
        for obj in dest.objects:
            scene.collection.objects.link(obj)
        root, = (obj for obj in dest.objects if obj.type == "EMPTY")
        body, = (obj for obj in dest.objects if obj.type == "MESH")
        rig, = (obj for obj in dest.objects if obj.type == "ARMATURE")
        scene.humanoid_settings.target = root
        bpy.context.view_layer.update()
        before = state()
        captured_v1 = observe_neutral_preview(root, scene)
        captured_v2 = observe_neutral_preview_v2(root, scene)
        assert captured_v2 == first_v2 and state() == before
        assert json.loads(captured_v1.content)["schema"].endswith("/v1")
        assert json.loads(captured_v2.content)["schema"].endswith("/v2")
        assert json.loads(captured_v2.ownership)["schema"].endswith("/v2")
    print("explicit v2 save/append edge order parity and frozen v1 domain: PASS")

    root, body, rig, scene = fresh("compact")
    before = state()
    compact = observe_neutral_preview(root, scene)
    assert compact.recipe_sha256 != first.recipe_sha256 and state() == before
    print("separate Compact neutral observation: PASS")

    root, body, rig, scene = fresh()
    body.data.vertices[0].co.x += 0.001
    rejected(root, scene)
    print("edited vertex: PASS")

    root, body, rig, scene = fresh()
    vertex = next(vertex for vertex in body.data.vertices if vertex.groups)
    group = body.vertex_groups[vertex.groups[0].group]
    group.add([vertex.index], 0.25 if vertex.groups[0].weight != 0.25 else 0.75, "REPLACE")
    rejected(root, scene)
    print("edited weights: PASS")

    root, body, rig, scene = fresh()
    vertex = next(v for v in body.data.vertices if any(0.01 < g.weight < 0.5 for g in v.groups))
    influence = next(g for g in vertex.groups if 0.01 < g.weight < 0.5)
    raw = struct.unpack("<I", struct.pack("<f", influence.weight))[0]
    tiny = struct.unpack("<f", struct.pack("<I", raw + 1))[0]
    assert 0 < tiny - influence.weight < 1e-7
    body.vertex_groups[influence.group].add([vertex.index], tiny, "REPLACE")
    rejected(root, scene)
    print("one-ULP weight edit: PASS")

    root, body, rig, scene = fresh()
    mesh = bmesh.new()
    mesh.from_mesh(body.data)
    mesh.faces.ensure_lookup_table()
    bmesh.ops.delete(mesh, geom=[mesh.faces[0]], context="FACES_ONLY")
    mesh.to_mesh(body.data)
    mesh.free()
    rejected(root, scene)
    print("edited topology: PASS")

    root, body, rig, scene = fresh()
    body.data.uv_layers[0].data[0].uv.x += 0.01
    rejected(root, scene)
    print("edited UV: PASS")

    root, body, rig, scene = fresh()
    body.modifiers[0].show_viewport = False
    rejected(root, scene)
    assert not body.modifiers[0].show_viewport
    print("disabled modifier: PASS")

    root, body, rig, scene = fresh()
    rig.pose.bones[0].location.x += 0.01
    rejected(root, scene)
    assert rig.pose.bones[0].location.x != 0
    print("edited pose: PASS")

    root, body, rig, scene = fresh()
    rig.data.bones[0].use_deform = False
    rejected(root, scene)
    print("edited rig: PASS")

    root, body, rig, scene = fresh()
    action = bpy.data.actions.new("Artist")
    slot = action.slots.new("OBJECT", "Artist")
    layer = action.layers.new("Artist Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    curve = bag.fcurves.new("location", index=0)
    curve.keyframe_points.insert(1, 0.125)
    curve.keyframe_points.insert(8, 0.25)
    rig.animation_data_create()
    rig.animation_data.action = action
    rig.animation_data.action_slot = slot
    rejected(root, scene)
    assert rig.animation_data.action == action
    assert rig.animation_data.action_slot == slot
    print("artist action preserved: PASS")

    root, body, rig, scene = fresh()
    extra = bpy.data.objects.new("Unrelated", None)
    scene.collection.objects.link(extra)
    rejected(root, scene)
    print("extra object: PASS")

    root, body, rig, scene = fresh()
    extra = body.copy()
    scene.collection.objects.link(extra)
    rejected(root, scene)
    print("duplicate mesh: PASS")

    root, body, rig, scene = fresh()
    root["object_type"] = "quadruped"
    rejected(root, scene)
    print("unsupported provider: PASS")
    print("PRECISION_NEUTRAL_OBSERVER_PASS", json.dumps({"cases": 16, "v2_content": first_v2.content_sha256, "v2_ownership": first_v2.ownership_sha256, "digests": digest, "compact_recipe": compact.recipe_sha256}))
    # Explicit next-revision observation only. Keep old V1/V2 fixtures and
    # protocol above unchanged; never infer a source-law or export authority.
    from blender_adapter.precision_neutral_observer import observe_revised_neutral_preview_v2
    from blender_adapter.canine_identity import CANINE_IDENTITY_KEY
    from blender_adapter import core

    def clear_disposable_fixture(previous_root):
        # Remove only the exact three objects and two owned datablocks from
        # the preceding test fixture. Never purge unrelated orphan data.
        scene = bpy.context.scene
        previous_body, = (obj for obj in previous_root.children if obj.type == "MESH")
        previous_rig, = (obj for obj in previous_root.children if obj.type == "ARMATURE")
        assert scene.humanoid_settings.target == previous_root
        assert set(scene.objects) == {previous_root, previous_body, previous_rig}
        assert not bpy.data.actions
        mesh, armature = previous_body.data, previous_rig.data
        assert mesh.users == armature.users == 1
        scene.humanoid_settings.target = None
        for obj in (previous_body, previous_rig, previous_root):
            bpy.data.objects.remove(obj, do_unlink=True)
        assert mesh.users == armature.users == 0
        bpy.data.meshes.remove(mesh)
        bpy.data.armatures.remove(armature)
        bpy.context.view_layer.update()

    def fresh_revised(previous_root):
        # The entire process is an isolated disposable factory test.
        clear_disposable_fixture(previous_root)
        scene = bpy.context.scene
        scene.render.fps = 24
        scene.render.fps_base = 1
        scene.unit_settings.scale_length = 1
        scene.frame_set(1)
        scene.cursor.location = (0, 0, 0)
        settings = scene.humanoid_settings
        settings.object_type = core.CANINE_REVISED_PREVIEW_KEY
        settings.quadruped_v18_preview_body_preset = "standard"
        assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
        root = settings.target
        assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
        body, = (obj for obj in root.children if obj.type == "MESH")
        rig, = (obj for obj in root.children if obj.type == "ARMATURE")
        bpy.context.view_layer.update()
        assert root[CANINE_IDENTITY_KEY] == rig[CANINE_IDENTITY_KEY] == core.CANINE_REVISED_PREVIEW_ASSET_IDENTITY
        return root, body, rig, scene

    def revised_rejected(root, scene, observer=observe_revised_neutral_preview_v2):
        before = state()
        try:
            observer(root, scene)
        except (NeutralObservationError, ValueError):
            pass
        else:
            raise AssertionError("Edited or unsupported revised fixture was accepted")
        assert state() == before, "Revised observer mutated rejected scene"

    root, body, rig, scene = fresh()
    revised_rejected(root, scene)
    root, body, rig, scene = fresh_revised(root)
    before = state()
    revised = observe_revised_neutral_preview_v2(root, scene)
    assert revised == observe_revised_neutral_preview_v2(root, scene) and state() == before
    assert json.loads(revised.recipe)["provider"] == core.CANINE_REVISED_PREVIEW_KEY
    assert json.loads(revised.recipe)["identity"] == core.CANINE_REVISED_PREVIEW_ASSET_IDENTITY
    assert json.loads(revised.content)["schema"].endswith("/v2")
    assert json.loads(revised.ownership)["schema"].endswith("/v2")
    assert revised.recipe_sha256 != first_v2.recipe_sha256
    assert revised.content_sha256 != first_v2.content_sha256
    assert revised.ownership_sha256 != first_v2.ownership_sha256
    for observer in (observe_neutral_preview, observe_neutral_preview_v2):
        revised_rejected(root, scene, observer)
    assert recipe_export_issues(root)[0].status == "ERROR"
    assert not bpy.ops.humanoid.export_asset.poll()
    assert not bpy.ops.humanoid.select_animation_clip.poll()

    before = state()
    with tempfile.TemporaryDirectory(prefix="asset-assistant-revised-neutral-v2-") as directory:
        snapshot = Path(directory) / "neutral.blend"
        names = sorted(obj.name for obj in (root, body, rig))
        bpy.data.libraries.write(str(snapshot), {root, body, rig})
        assert snapshot.is_file() and not (Path(directory) / "neutral.blend@").exists()
        assert state() == before, "Library write changed disposable revised neutral"
        clear_disposable_fixture(root)
        with bpy.data.libraries.load(str(snapshot), link=False) as (source, dest):
            assert sorted(source.objects) == names and not source.actions
            dest.objects = list(source.objects)
        for obj in dest.objects:
            scene.collection.objects.link(obj)
        root, = (obj for obj in dest.objects if obj.type == "EMPTY")
        scene.humanoid_settings.target = root
        bpy.context.view_layer.update()
        assert observe_revised_neutral_preview_v2(root, scene) == revised

    root, body, rig, scene = fresh_revised(root)
    before = state()
    assert observe_revised_neutral_preview_v2(root, scene) == revised
    assert state() == before
    vertex = next(v for v in body.data.vertices if any(0.01 < g.weight < 0.5 for g in v.groups))
    influence = next(g for g in vertex.groups if 0.01 < g.weight < 0.5)
    vertex_index, group_index = int(vertex.index), int(influence.group)
    original = float(influence.weight)
    del vertex, influence
    raw = struct.unpack("<I", struct.pack("<f", original))[0]
    tiny = struct.unpack("<f", struct.pack("<I", raw + 1))[0]
    assert 0 < tiny - original < 1e-7
    body.vertex_groups[group_index].add([vertex_index], tiny, "REPLACE")
    revised_rejected(root, scene)

    root, body, rig, scene = fresh_revised(root)
    body.modifiers[0].show_viewport = False
    revised_rejected(root, scene)
    root, body, rig, scene = fresh_revised(root)
    rig.pose.bones[0].location.x += 0.01
    revised_rejected(root, scene)
    root, body, rig, scene = fresh_revised(root)
    root["body_preset"] = "compact"
    revised_rejected(root, scene)
    root, body, rig, scene = fresh_revised(root)
    rig[CANINE_IDENTITY_KEY] = core.CANINE_PREVIEW_ASSET_IDENTITY
    revised_rejected(root, scene)
    root, body, rig, scene = fresh_revised(root)
    extra = bpy.data.objects.new("Unrelated revised observer sentinel", None)
    scene.collection.objects.link(extra)
    revised_rejected(root, scene)
    bpy.data.objects.remove(extra, do_unlink=True)

    root, body, rig, scene = fresh_revised(root)
    action = bpy.data.actions.new("Artist revised observer sentinel")
    slot = action.slots.new("OBJECT", "Artist")
    layer = action.layers.new("Artist Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    curve = bag.fcurves.new("location", index=0)
    curve.keyframe_points.insert(1, 0.125)
    curve.keyframe_points.insert(8, 0.25)
    rig.animation_data_create()
    rig.animation_data.action = action
    rig.animation_data.action_slot = slot
    revised_rejected(root, scene)
    assert rig.animation_data.action == action and rig.animation_data.action_slot == slot
    rig.animation_data_clear()
    bpy.data.actions.remove(action)
    clear_disposable_fixture(root)
    print("PRECISION_REVISED_NEUTRAL_OBSERVER_PASS")
finally:
    blender_adapter.unregister()
