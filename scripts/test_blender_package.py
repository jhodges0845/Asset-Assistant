# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the Asset Assistant release ZIP in a fresh headless Blender process."""

from pathlib import Path
import json
import math
import sys
import tempfile
from zipfile import ZipFile

import bpy

root = Path(__file__).resolve().parents[1]
sys.path[:] = [entry for entry in sys.path
               if Path(entry or ".").resolve() not in (root, root / "scripts")]
assert "object_core" not in sys.modules
assert "humanoid_blender" not in sys.modules

with tempfile.TemporaryDirectory() as directory:
    with ZipFile(root / "dist" / "asset_assistant.zip") as archive:
        assert b"GNU GENERAL PUBLIC LICENSE" in archive.read("humanoid_blender/LICENSE")
        assert b"GPL-3.0-or-later" in archive.read("humanoid_blender/NOTICE")
        archive.extractall(directory)
    sys.path.insert(0, directory)
    import humanoid_blender
    from humanoid_blender import core
    Path(core._core.__file__).resolve().relative_to(Path(directory).resolve())
    assert core._core.__name__ == "humanoid_blender.object_core"
    assert humanoid_blender.bl_info["name"] == "Asset Assistant"
    humanoid_blender.register()
    try:
        scene = bpy.data.scenes.new("Asset Assistant Package Test")
        bpy.context.window.scene = scene
        scene.unit_settings.system = "METRIC"
        scene.humanoid_settings.body_type = "average"

        assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
        assert bpy.context.view_layer.objects.active.type == "EMPTY"

        scene.humanoid_settings.workflow_tab = "RIGGING"
        assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
        rig = bpy.context.view_layer.objects.active
        assert rig.type == "ARMATURE"
        assert len(rig.data.bones) == 16

        character = rig.parent
        meshes = [obj for obj in character.children if obj.type == "MESH"]
        assert character["object_type"] == "human"
        assert len(meshes) == 1
        assert meshes[0]["body_part"] == "human"
        assert len(meshes[0].data.vertices) > 0
        bpy.context.view_layer.update()
        heights = [(obj.matrix_world @ vertex.co).z
                   for obj in meshes for vertex in obj.data.vertices]
        assert abs(max(heights) - min(heights) - 1.8) < 1e-5
        assert all(not obj.data.validate() for obj in meshes)

        scene.humanoid_settings.workflow_tab = "ANIMATION"
        assert bpy.ops.humanoid.generate_idle() == {"FINISHED"}
        assert rig.animation_data.action is not None
        assert bpy.ops.humanoid.preview_idle() == {"FINISHED"}
        assert scene.frame_current > scene.frame_start
        for clip in ("WALK", "RUN"):
            scene.humanoid_settings.animation_clip = clip
            assert bpy.ops.humanoid.select_animation_clip() == {"FINISHED"}, clip
            assert bpy.ops.humanoid.preview_idle() == {"FINISHED"}
            posed = meshes[0].evaluated_get(bpy.context.evaluated_depsgraph_get())
            assert all(math.isfinite(c) for vertex in posed.data.vertices for c in vertex.co)

        scene.humanoid_settings.asset_use = "ANIMATED"
        scene.humanoid_settings.workflow_tab = "VALIDATION"
        assert bpy.ops.humanoid.prepare_materials() == {"FINISHED"}
        assert bpy.ops.humanoid.validate_character() == {"FINISHED"}
        assert not any(row.status == "ERROR" for row in scene.humanoid_settings.validation_results)

        # Exercise the installed provider and external-file workflow, with no
        # source-tree imports available to conceal missing packaged modules.
        scene.humanoid_settings.object_type = "avian"
        assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
        bird = scene.humanoid_settings.target
        assert bird["object_type"] == "avian"
        assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
        bird_rig = next(obj for obj in bird.children if obj.type == "ARMATURE")
        body = next(obj for obj in bird.children if obj.type == "MESH")
        assert "wing.upper.left" in bird_rig.data.bones
        assert all(face.use_smooth for face in body.data.polygons)
        sharp = {edge.key for edge in body.data.edges if edge.use_edge_sharp}
        assert 0 < len(sharp) < len(body.data.edges)
        body.data.polygons[0].use_smooth = False
        shading = tuple(face.use_smooth for face in body.data.polygons)
        original = tuple(tuple(vertex.co) for vertex in body.data.vertices)
        inspection = Path(directory) / "avian-inspection.json"
        request_path = Path(directory) / "avian-request.json"
        assert bpy.ops.asset_assistant.modify_export_inspection(filepath=str(inspection)) == {"FINISHED"}
        template = json.loads(inspection.read_text(encoding="utf-8"))["request_template"]
        template["semantic_operations"] = [dict(operation="shape", target="chest",
            arguments=dict(profile="powerful", amount=.6))]
        request_path.write_text(json.dumps(template), encoding="utf-8")
        assert bpy.ops.asset_assistant.modify_import_request(filepath=str(request_path)) == {"FINISHED"}
        assert bpy.ops.asset_assistant.model_preview_imported() == {"FINISHED"}
        assert tuple(tuple(vertex.co) for vertex in body.data.vertices) == original
        preview = bpy.data.objects[scene["asset_assistant_model_preview_root"]]
        preview_body = next(obj for obj in preview.children if obj.type == "MESH")
        assert tuple(face.use_smooth for face in preview_body.data.polygons) == shading
        assert {e.key for e in preview_body.data.edges if e.use_edge_sharp} == sharp
        expected = tuple(tuple(vertex.co) for vertex in preview_body.data.vertices)
        assert expected != original
        assert bpy.ops.asset_assistant.model_apply_previewed() == {"FINISHED"}
        assert tuple(tuple(vertex.co) for vertex in body.data.vertices) == expected
        assert tuple(face.use_smooth for face in body.data.polygons) == shading
        assert {e.key for e in body.data.edges if e.use_edge_sharp} == sharp
        assert next(obj for obj in bird.children if obj.type == "ARMATURE") == bird_rig
        assert any(mod.type == "ARMATURE" and mod.object == bird_rig for mod in body.modifiers)
        assert len(body.vertex_groups) > 0
        actions = []
        scene.humanoid_settings.workflow_tab = "ANIMATION"
        for clip in ("IDLE", "WALK", "FLIGHT"):
            scene.humanoid_settings.animation_clip = clip
            assert bpy.ops.humanoid.select_animation_clip() == {"FINISHED"}, clip
            action = bird_rig.animation_data.action
            assert action is not None and action not in actions, clip
            actions.append(action)
            assert bpy.ops.humanoid.preview_idle() == {"FINISHED"}
            evaluated = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
            assert all(math.isfinite(value) for vertex in evaluated.data.vertices for value in vertex.co)
        scene.humanoid_settings.asset_use = "ANIMATED"
        scene.humanoid_settings.workflow_tab = "VALIDATION"
        assert bpy.ops.humanoid.prepare_materials() == {"FINISHED"}
        assert bpy.ops.humanoid.validate_character() == {"FINISHED"}
        assert not any(row.status == "ERROR" for row in scene.humanoid_settings.validation_results)
        print("PACKAGED_AVIAN_OK: semantic preview/apply, preserved rig, Idle/Walk/Flight and validation")

        scene.humanoid_settings.object_type = "box"
        assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
        box = scene.humanoid_settings.target
        assert box["object_type"] == "box"
        # Resolve the real generated Box while its workflow root is active;
        # a simple box may not admit every requested reduction budget.
        from humanoid_blender.lod_ui import _resolve_static_source
        from humanoid_blender.asset_structure import asset_meshes
        bpy.context.view_layer.objects.active = box
        assert _resolve_static_source(bpy.context) in asset_meshes(box)
        assert bpy.ops.humanoid.prepare_materials() == {"FINISHED"}
        assert bpy.ops.humanoid.validate_character() == {"FINISHED"}
        assert not any(row.status == "ERROR" for row in scene.humanoid_settings.validation_results)

        paths = []
        for target_key, extension in (("GODOT", ".glb"), ("GODOT", ".gltf"), ("UNITY", ".fbx"),
                                      ("UNREAL", ".fbx"), ("CURA", ".stl")):
            scene.humanoid_settings.output_target = target_key
            # Changing the export target intentionally invalidates the cached
            # validation snapshot. Refresh it explicitly before exercising the
            # packaged add-on's lightweight export poll.
            assert bpy.ops.humanoid.validate_character() == {"FINISHED"}
            assert not any(row.status == "ERROR" for row in scene.humanoid_settings.validation_results)
            assert bpy.ops.humanoid.export_asset.poll(), target_key
            export_path = Path(directory) / (target_key + extension)
            if extension == ".gltf":
                export_path = Path(directory) / "separate" / export_path.name
                export_path.parent.mkdir()
            assert bpy.ops.humanoid.export_asset(filepath=str(export_path)) == {"FINISHED"}
            assert export_path.stat().st_size > 0
            paths.append(export_path)

        from humanoid_blender.asset_file_import_ui import _import_external
        for path in paths:
            before = set(bpy.data.objects)
            if path.suffix == ".stl":
                assert bpy.ops.wm.stl_import(filepath=str(path)) == {"FINISHED"}
            else:
                _import_external(str(path), path.suffix, bpy.context)
            meshes = [obj for obj in set(bpy.data.objects) - before if obj.type == "MESH"]
            assert len(meshes) == 1, path.name
            geometry = meshes[0].data
            geometry.calc_loop_triangles()
            assert len(geometry.loop_triangles) == 12, path.name
            assert all(math.isfinite(v) for vertex in geometry.vertices for v in vertex.co), path.name

        print("PACKAGED_ADDON_OK: Asset Assistant isolated ZIP loaded, generated, rigged, animated, validated, and exported successfully")
    finally:
        humanoid_blender.unregister()
