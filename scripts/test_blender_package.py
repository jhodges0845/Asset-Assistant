# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the Asset Assistant release ZIP in a fresh headless Blender process."""

from pathlib import Path
import json
import math
import sys
import tempfile
from zipfile import ZipFile
from types import SimpleNamespace
from unittest.mock import Mock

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
        # Draw the installed Create renderer into a recording layout. This checks
        # what the registered add-on asks Blender to show, not on-screen pixels.
        from humanoid_blender import presentation_registry, ui, workflow_ui
        def recording_layout():
            layout = Mock()
            for control in ("box", "row", "column", "split"):
                getattr(layout, control).return_value = layout
            return layout

        for key in ("avian", "box", "human", "quadruped", "avian"):
            scene.humanoid_settings.object_type = key
            layout = recording_layout()
            presentation_registry.registry.resolve("workspace.create")(
                SimpleNamespace(layout=layout), bpy.context, ui, None, None)
            labels = [call.kwargs.get("text", "") for call in layout.label.call_args_list]
            assert any("low-poly Avian" in text for text in labels) == (key == "avian")
            assert any("Beta" in text for text in labels) == (key == "avian")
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
            settings = scene.humanoid_settings
            layout = recording_layout()
            workflow_ui._draw_destination(layout, settings)
            assert any(call.args[1] == "godot_format" for call in layout.prop.call_args_list) == (target_key == "GODOT")
            if target_key == "GODOT":
                if extension == ".glb":
                    assert settings.godot_format == "GLB"
                else:
                    settings.godot_format = "GLTF_SEPARATE"
            # Headless Blender has no native picker. Exercise the real invoke path
            # through filename construction; capture only the OS picker handoff.
            picker = SimpleNamespace(scene=scene, object=bpy.context.object, window_manager=Mock())
            operator = SimpleNamespace()
            assert ui.HUMANOID_OT_export.invoke(operator, picker, None) == {"RUNNING_MODAL"}
            picker.window_manager.fileselect_add.assert_called_once_with(operator)
            assert operator.filepath == box.name + extension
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
            # A basename with no extension must produce the selected container.
            assert bpy.ops.humanoid.export_asset(filepath=str(export_path.with_suffix(""))) == {"FINISHED"}
            if extension == ".glb":
                assert export_path.read_bytes()[:4] == b"glTF"
            elif extension == ".gltf":
                document = json.loads(export_path.read_text())
                assert document["buffers"] and all((export_path.parent / item["uri"]).is_file()
                                                   for item in document["buffers"])
                # Preserve existing callers that explicitly pass .glb even when
                # the saved scene currently prefers separate glTF.
                explicit = Path(directory) / "explicit.glb"
                assert bpy.ops.humanoid.export_asset(filepath=str(explicit)) == {"FINISHED"}
                assert explicit.read_bytes()[:4] == b"glTF"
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

        # Exercise new preview in the isolated installed ZIP; never invoke
        # the replacement operator against a previously generated asset.
        from humanoid_blender.canine_identity import asset_recipe_identity
        from humanoid_blender.modification import inspect_generated_asset
        from humanoid_blender.targets import recipe_export_issues
        preview_key = core.CANINE_PREVIEW_KEY
        scene.humanoid_settings.object_type = preview_key
        layout = recording_layout()
        presentation_registry.registry.resolve("workspace.create")(
            SimpleNamespace(layout=layout), bpy.context, ui, None, None)
        labels = [call.kwargs.get("text", "") for call in layout.label.call_args_list]
        assert any("no generated clips or managed export" in text for text in labels)
        assert bpy.ops.humanoid.generate_blockout() == {"FINISHED"}
        experimental = scene.humanoid_settings.target
        assert experimental != box and bpy.data.objects.get(box.name) == box
        assert asset_recipe_identity(experimental) == core.CANINE_PREVIEW_ASSET_IDENTITY
        assert bpy.ops.humanoid.add_basic_rig() == {"FINISHED"}
        assert len(next(obj for obj in experimental.children if obj.type == "ARMATURE").data.bones) == 52
        assert inspect_generated_asset(experimental).owns_rig
        # The explicitly versioned edge observer must use the installed core,
        # not a checkout-only top-level module or an injected alias.
        from humanoid_blender.precision_neutral_observer import _edge_rows_v2
        from humanoid_blender.object_core.precision_neutral_edges import (
            canonical_directed_edge_rows, NeutralEdgeObservationError)
        assert "object_core" not in sys.modules
        assert core.canonical_directed_edge_rows is canonical_directed_edge_rows
        assert core.NeutralEdgeObservationError is NeutralEdgeObservationError
        mesh = next(obj.data for obj in experimental.children if obj.type == "MESH")
        assert _edge_rows_v2(mesh) == sorted(
            ([*edge.vertices, bool(edge.use_seam), bool(edge.use_edge_sharp)]
             for edge in mesh.edges), key=lambda row: (row[0], row[1]))
        setattr(scene.humanoid_settings, preview_key + "_body_preset", "compact")
        assert bpy.ops.asset_assistant.modify_preview() == {"FINISHED"}
        assert bpy.ops.asset_assistant.modify_apply() == {"FINISHED"}
        assert experimental["body_preset"] == "compact"
        assert recipe_export_issues(experimental)[0].status == "ERROR"
        print("PACKAGED_QUADRUPED_PREVIEW_OK: explicit create, rig, Modify; no managed export")

        print("PACKAGED_ADDON_OK: Asset Assistant isolated ZIP loaded, generated, rigged, animated, validated, and exported successfully")
    finally:
        humanoid_blender.unregister()
