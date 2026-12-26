# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify generated canine hocks, weights and animation survive save/reopen."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_adapter
from blender_adapter.modification import inspect_generated_asset
from blender_adapter.canine_identity import CANINE_IDENTITY_KEY, asset_recipe_identity
from object_core.asset_recipe import CANINE_V16_ASSET_IDENTITY
from object_core.objects import get_provider

blender_adapter.register()
try:
    settings = bpy.context.scene.humanoid_settings
    settings.object_type = "quadruped"
    assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
    root = settings.target
    asset_id = root["asset_assistant_asset_id"]
    assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
    assert bpy.ops.humanoid.generate_idle() == {"FINISHED"}
    rig = next(obj for obj in root.children if obj.type == "ARMATURE")
    hock = rig.pose.bones["hind_pastern.left"]
    hock.rotation_mode = "XYZ"
    hock.rotation_euler.x = .3
    action_name = rig.animation_data.action.name
    with TemporaryDirectory() as directory:
        path = str(Path(directory) / "canine.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        root = bpy.context.scene.humanoid_settings.target
        assert root["asset_assistant_asset_id"] == asset_id
        assert root["object_type"] == "quadruped"
        rig = next(obj for obj in root.children if obj.type == "ARMATURE")
        body = next(obj for obj in root.children if obj.type == "MESH")
        assert len(rig.data.bones) == 19
        assert all("fore_pastern." + side in rig.data.bones for side in ("left", "right"))
        assert rig.animation_data.action.name == action_name
        assert abs(rig.pose.bones["hind_pastern.left"].rotation_euler.x - .3) < 1e-6
        assert any(mod.type == "ARMATURE" and mod.object == rig for mod in body.modifiers)
        provider = get_provider("quadruped")
        values = {field.key: root[field.key] for field in provider.parameters}
        mesh = provider.mesh(values)
        assert tuple(tuple(face.vertices) for face in body.data.polygons) == mesh.parts[0].faces
        assert len(body.data.vertices) == mesh.vertex_count
        for side in ("left", "right"):
            for segment in ("fore_pastern", "hind_pastern"):
                group = body.vertex_groups[segment + "." + side]
                assert any(item.group == group.index and item.weight > 0
                           for vertex in body.data.vertices for item in vertex.groups)
        assert inspect_generated_asset(root).owns_geometry
        action = rig.animation_data.action
        for owner in (root, rig, action):
            assert owner[CANINE_IDENTITY_KEY] == CANINE_V16_ASSET_IDENTITY
        assert asset_recipe_identity(root) == CANINE_V16_ASSET_IDENTITY
        # Simulate an entirely unlabelled legacy v16 project, not a mixed schema.
        for owner in (root, rig, action):
            del owner[CANINE_IDENTITY_KEY]
        legacy_path = str(Path(directory) / "legacy-canine.blend")
        bpy.ops.wm.save_as_mainfile(filepath=legacy_path)
        bpy.ops.wm.open_mainfile(filepath=legacy_path)
        legacy_root = bpy.context.scene.humanoid_settings.target
        legacy_rig = next(obj for obj in legacy_root.children if obj.type == "ARMATURE")
        assert inspect_generated_asset(legacy_root).recipe_identity == CANINE_V16_ASSET_IDENTITY
        assert inspect_generated_asset(legacy_root).owns_geometry
        for owner in (legacy_root, legacy_rig, legacy_rig.animation_data.action):
            assert CANINE_IDENTITY_KEY not in owner
        print("CANINE_PLUGIN_REOPEN_OK")
finally:
    blender_adapter.unregister()
