# SPDX-License-Identifier: GPL-3.0-or-later
"""Real installed import operator rejects unsupported files without losing artist state."""
import bpy
import pytest

import blender_adapter as addon
from blender_adapter import asset_file_import_ui as files, import_normalization as normalization
from blender_adapter import asset_inspection_ui as inspection
from blender_adapter.animation import action_curves


def _select(*objects):
    files._clear_selection(bpy.context)
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[-1] if objects else None


def _collection(scene, name):
    collection = bpy.data.collections.new(name)
    scene.collection.children.link(collection)
    return collection


def _mesh(collection, name):
    mesh = bpy.data.meshes.new(name + ".mesh")
    mesh.from_pydata([(-.5, 0, 0), (.5, 0, 0), (0, 0, 1)], [], [(0, 1, 2)])
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    material = bpy.data.materials.new(name + ".material")
    material.diffuse_color = (.2, .4, .6, 1)
    material["artist_note"] = "keep material"
    mesh.materials.append(material)
    return obj


def _keyed(obj, name, data_path="location"):
    from bpy_extras.anim_utils import action_ensure_channelbag_for_slot
    action = bpy.data.actions.new(name)
    slot = action.slots.new("OBJECT", obj.name)
    curve = action_ensure_channelbag_for_slot(action, slot).fcurves.new(data_path, index=0)
    curve.keyframe_points.insert(1, 0)
    curve.keyframe_points.insert(12, .25)
    obj.animation_data_create().action = action
    obj.animation_data.action_slot = slot
    action["artist_note"] = "keep curve"
    return action


def _rigged(collection, name, offset):
    armature = bpy.data.armatures.new(name + ".bones")
    rig = bpy.data.objects.new(name + ".rig", armature)
    collection.objects.link(rig)
    rig.location.x = offset
    _select(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    bone = armature.edit_bones.new(name + ".joint")
    bone.head = (0, 0, 0)
    bone.tail = (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    body = _mesh(collection, name + ".body")
    body.parent = rig
    modifier = body.modifiers.new("Skin", "ARMATURE")
    modifier.object = rig
    body.vertex_groups.new(name=name + ".joint").add([0, 1, 2], 1, "REPLACE")
    _keyed(rig, name + ".clip", f'pose.bones["{name}.joint"].location')
    return rig, body


def _write_asset(path, collection, objects):
    if path.suffix == ".blend":
        bpy.data.libraries.write(str(path), {collection})
    else:
        _select(*objects)
        assert bpy.ops.export_scene.gltf(
            filepath=str(path), export_format="GLB", use_selection=True,
            export_animations=True, use_active_scene=True) == {"FINISHED"}
    assert path.is_file()


def _remove_created(before):
    created = [item for item in bpy.data.all_ids if item not in before]
    if created:
        bpy.data.batch_remove(ids=created)


def _keys(action):
    return tuple((curve.data_path, curve.array_index, tuple(tuple(k.co) for k in curve.keyframe_points))
                 for slot in action.slots for curve in action_curves(action, slot))


@pytest.fixture
def installed_import_scene():
    before = set(bpy.data.all_ids)
    old_scene, old_layer = bpy.context.window.scene, bpy.context.window.view_layer
    scene = bpy.data.scenes.new("Normalized import transaction")
    bpy.context.window.scene = scene
    registered_here = not hasattr(bpy.types.Scene, "humanoid_settings")
    if registered_here:
        addon.register()
    try:
        assert files.ASSET_ASSISTANT_OT_import_preflight_asset.execute.__module__ == normalization.__name__
        assert files._mark_import_boundary.__module__ == normalization.__name__
        yield scene
    finally:
        bpy.context.window.scene = old_scene
        bpy.context.window.view_layer = old_layer
        _remove_created(before)
        if registered_here:
            addon.unregister()


@pytest.mark.parametrize("extension", ["blend", "glb"])
def test_normalized_rejection_rolls_back_and_valid_replacement_still_works(
        installed_import_scene, extension, tmp_path, monkeypatch):
    scene = installed_import_scene
    before_source = set(bpy.data.all_ids)
    unsupported = _collection(scene, "Two independent base rigs")
    first, first_body = _rigged(unsupported, "First", -2)
    second, second_body = _rigged(unsupported, "Second", 2)
    rejected_path = tmp_path / ("two-rigs." + extension)
    _write_asset(rejected_path, unsupported, (first, first_body, second, second_body))
    valid = _collection(scene, "Valid static asset")
    prop = _mesh(valid, "Replacement prop")
    valid_path = tmp_path / ("valid." + extension)
    _write_asset(valid_path, valid, (prop,))
    _select()
    _remove_created(before_source)

    artist_collection = _collection(scene, "Artist collection")
    artist = _mesh(artist_collection, "Artist mesh")
    neighbor = _mesh(artist_collection, "Neighbor")
    action = _keyed(artist, "Artist action")
    material = artist.data.materials[0]
    artist["artist_note"] = "keep"
    previous_mesh = _mesh(_collection(scene, "Previous import source"), "Previous mesh")
    previous_root = normalization.normalized_import_root((previous_mesh,), "BLEND", files)
    normalization.enroll_imported_working_asset(bpy.context, inspection.inspect_selected_asset(previous_root))
    previous_group = files._import_group(previous_root)
    scene[files._CURRENT_IMPORT_GROUP_KEY] = previous_group
    inspection.store_inspection_report(scene, inspection.inspect_selected_asset(previous_root))
    settings = scene.humanoid_settings
    row = settings.validation_results.add()
    row.code, row.status, row.message = "artist", "PASS", "Keep validation"
    settings.last_export = "Keep export"
    layer = bpy.context.view_layer
    layer.active_layer_collection = layer.layer_collection.children[artist_collection.name]
    _select(artist, neighbor)
    bpy.context.view_layer.update()
    assert bpy.ops.asset_assistant.preflight_asset_file(filepath=str(rejected_path)) == {"FINISHED"}
    before = set(bpy.data.all_ids)
    before_children = set(scene.collection.children)
    report_keys = files._PREFLIGHT_KEYS + inspection._INSPECTION_KEYS + (files._CURRENT_IMPORT_GROUP_KEY,)
    report = {key: scene[key] for key in report_keys if key in scene}
    original_keys = _keys(action)
    original_matrix = artist.matrix_world.copy()
    original_material_color = tuple(material.diffuse_color)
    original_checks = tuple((r.code, r.status, r.message) for r in settings.validation_results)
    observed = []
    finalize_calls = []
    inspect = inspection.inspect_selected_asset
    finalize = files._finalize_import_replacement

    def observe(root):
        result = inspect(root)
        observed.append((result["metrics"], result["can_adopt"], bool(root.get(files._IMPORT_ROOT_KEY))))
        return result

    def observe_finalize(*args, **kwargs):
        finalize_calls.append(True)
        return finalize(*args, **kwargs)

    # Observe production decisions without changing them or injecting an exception.
    monkeypatch.setattr(inspection, "inspect_selected_asset", observe)
    monkeypatch.setattr(files, "_finalize_import_replacement", observe_finalize)
    with pytest.raises(RuntimeError, match="could not be normalized"):
        bpy.ops.asset_assistant.import_preflight_asset()
    assert observed == [({"meshes": 2, "armatures": 2, "materials": 2, "animations": 2}, False, True)]
    assert finalize_calls == []
    assert set(bpy.data.all_ids) == before
    assert bpy.context.window.scene == scene
    assert bpy.context.window.view_layer == layer
    assert layer.active_layer_collection.collection == artist_collection
    assert set(bpy.context.selected_objects) == {artist, neighbor}
    assert layer.objects.active == neighbor
    assert set(scene.collection.children) == before_children
    assert {key: scene[key] for key in report_keys if key in scene} == report
    assert settings.target == previous_root
    assert settings.asset_use == "STATIC"
    assert settings.last_export == "Keep export"
    assert tuple((r.code, r.status, r.message) for r in settings.validation_results) == original_checks
    assert previous_mesh.parent == previous_root
    assert files._import_group(previous_mesh) == previous_group
    assert artist["artist_note"] == "keep"
    assert artist.matrix_world == original_matrix
    assert artist.data.materials[0] == material
    assert tuple(material.diffuse_color) == original_material_color
    assert material["artist_note"] == "keep material"
    assert artist.animation_data.action == action
    assert action["artist_note"] == "keep curve"
    assert _keys(action) == original_keys

    # A genuine subsequent successful replacement still commits exactly once.
    assert bpy.ops.asset_assistant.preflight_asset_file(filepath=str(valid_path)) == {"FINISHED"}
    assert bpy.ops.asset_assistant.import_preflight_asset() == {"FINISHED"}
    assert finalize_calls == [True]
    assert settings.target == layer.objects.active
    assert set(bpy.context.selected_objects) == {settings.target}
    assert settings.target.get("asset_assistant_external_asset")
    assert settings.target.get("asset_assistant_external_capability") == "STATIC"
    assert scene[files._CURRENT_IMPORT_GROUP_KEY] != previous_group
    assert not any(files._import_group(obj) == previous_group for obj in bpy.data.objects)
    assert not any(key in scene for key in files._PREFLIGHT_KEYS + inspection._INSPECTION_KEYS)
    assert artist.name in scene.objects and neighbor.name in scene.objects
    assert artist.animation_data.action == action and _keys(action) == original_keys


@pytest.mark.parametrize("reject", [False, True], ids=["success", "rejection"])
def test_glb_import_preserves_existing_empty_active_artist_collection(
        installed_import_scene, reject, tmp_path, monkeypatch):
    scene = installed_import_scene
    before_source = set(bpy.data.all_ids)
    source = _collection(scene, "Synthetic GLB source")
    if reject:
        first, first_body = _rigged(source, "First", -2)
        second, second_body = _rigged(source, "Second", 2)
        objects = (first, first_body, second, second_body)
    else:
        objects = (_mesh(source, "Valid prop"),)
    path = tmp_path / "asset.glb"
    _write_asset(path, source, objects)
    _select()
    _remove_created(before_source)

    parent = _collection(scene, "Artist parent")
    reserved = bpy.data.collections.new("Reserved artist collection")
    sibling = bpy.data.collections.new("Populated artist collection")
    parent.children.link(reserved)
    parent.children.link(sibling)
    reserved["artist_note"] = "Keep empty collection and hierarchy"
    reserved.color_tag = "COLOR_03"
    artist = _mesh(sibling, "Artist mesh")
    neighbor = _mesh(sibling, "Neighbor")
    action = _keyed(artist, "Artist action")
    material = artist.data.materials[0]
    original_keys = _keys(action)
    _select(artist, neighbor)
    layer = bpy.context.view_layer
    layer.update()
    layer.active_layer_collection = layer.layer_collection.children[parent.name].children[reserved.name]
    reserved_name, reserved_pointer = reserved.name, reserved.as_pointer()
    assert len(reserved.objects) == 0 and len(reserved.children) == 0
    assert layer.active_layer_collection.collection == reserved
    assert bpy.ops.asset_assistant.preflight_asset_file(filepath=str(path)) == {"FINISHED"}
    before = {item.as_pointer(): (item.bl_rna.identifier, item.name_full) for item in bpy.data.all_ids}
    report = {key: scene[key] for key in files._PREFLIGHT_KEYS if key in scene}
    settings = scene.humanoid_settings
    prior_target, prior_use = settings.target, settings.asset_use
    observed_import_collection = []
    inspect_calls = []
    finalize_calls = []
    organize = normalization._organize_import_collection
    inspect = inspection.inspect_selected_asset
    finalize = files._finalize_import_replacement

    def observe_organize(root, imported, *args, **kwargs):
        observed_import_collection.append(any(
            collection.as_pointer() == reserved_pointer
            for obj in imported for collection in obj.users_collection))
        return organize(root, imported, *args, **kwargs)

    def observe_inspect(root):
        result = inspect(root)
        inspect_calls.append((result["metrics"]["armatures"], result["can_adopt"]))
        return result

    def observe_finalize(*args, **kwargs):
        finalize_calls.append(True)
        return finalize(*args, **kwargs)

    monkeypatch.setattr(normalization, "_organize_import_collection", observe_organize)
    monkeypatch.setattr(inspection, "inspect_selected_asset", observe_inspect)
    monkeypatch.setattr(files, "_finalize_import_replacement", observe_finalize)
    if reject:
        with pytest.raises(RuntimeError, match="could not be normalized"):
            bpy.ops.asset_assistant.import_preflight_asset()
        assert inspect_calls == [(2, False)]
        assert finalize_calls == []
    else:
        assert bpy.ops.asset_assistant.import_preflight_asset() == {"FINISHED"}
        assert inspect_calls == [(0, True)]
        assert finalize_calls == [True]
    # Establish that the real importer used the existing empty collection.
    assert observed_import_collection == [True]
    after = {item.as_pointer(): (item.bl_rna.identifier, item.name_full) for item in bpy.data.all_ids}
    assert all(after.get(pointer) == identity for pointer, identity in before.items())
    assert bpy.data.collections[reserved_name].as_pointer() == reserved_pointer
    assert set(parent.children) == {reserved, sibling}
    assert set(sibling.objects) == {artist, neighbor}
    assert len(reserved.objects) == 0 and len(reserved.children) == 0
    assert reserved["artist_note"] == "Keep empty collection and hierarchy"
    assert reserved.color_tag == "COLOR_03"
    assert bpy.context.window.scene == scene and bpy.context.window.view_layer == layer
    assert layer.active_layer_collection.collection == reserved
    assert artist.animation_data.action == action and _keys(action) == original_keys
    assert artist.data.materials[0] == material and material["artist_note"] == "keep material"
    if reject:
        assert before == after
        assert layer.objects.active == neighbor
        assert set(bpy.context.selected_objects) == {artist, neighbor}
        assert settings.target == prior_target and settings.asset_use == prior_use
        assert {key: scene[key] for key in files._PREFLIGHT_KEYS if key in scene} == report
    else:
        root = settings.target
        assert root == layer.objects.active
        assert set(bpy.context.selected_objects) == {root}
        assert root.get("asset_assistant_external_capability") == "STATIC"
        assert scene[files._CURRENT_IMPORT_GROUP_KEY] == files._import_group(root)
        assert set(root.users_collection[0].objects) == {root, *root.children}
