# SPDX-License-Identifier: GPL-3.0-or-later
"""Truthful read-only observations for imported/artist-owned model advice."""

from math import isfinite

from .asset_structure import logical_asset
from .components import component_records, inspect_component
from .core import AttachmentMode
from .skinned_components import inspect_skinned_component

_SCHEMA = "asset-assistant.artist-model-context/v1"


def _finite_vector(vector):
    values = tuple(float(value) for value in vector)
    if not all(isfinite(value) for value in values):
        raise ValueError("Artist context cannot describe non-finite geometry or transforms.")
    return values


def _finite_matrix(matrix):
    for row in matrix:
        _finite_vector(row)
    if not isfinite(matrix.determinant()) or abs(matrix.determinant()) < 1e-12:
        raise ValueError("Artist context requires finite, invertible asset transforms.")


def _bounds(vertices, transform, scale):
    low, high = None, None
    for vertex in vertices:
        point = _finite_vector(transform @ vertex.co)
        if low is None:
            low, high = list(point), list(point)
        else:
            for axis in range(3):
                low[axis] = min(low[axis], point[axis])
                high[axis] = max(high[axis], point[axis])
    if low is None:
        raise ValueError("Artist context requires usable mesh geometry.")
    dimensions = [hi - lo for lo, hi in zip(low, high)]
    _finite_vector(dimensions)
    return {"min_blender_units": low, "max_blender_units": high,
            "dimensions_blender_units": dimensions,
            "dimensions_scaled_metres": list(_finite_vector(d * scale for d in dimensions))}


def build_artist_model_context(root, scene, *, addon_version):
    """Describe actual protected source geometry. No provider or edit capability is inferred."""
    if root is None or root.get("asset_assistant_source") not in ("IMPORTED", "ADOPTED"):
        raise ValueError("Choose an enrolled imported or artist-owned working asset.")
    asset_id = root.get("asset_assistant_asset_id")
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise ValueError("Artist context requires a stable asset identity.")
    structure = logical_asset(root)
    if structure["root"] != root or not structure["meshes"]:
        raise ValueError("Artist context requires a valid normalized mesh boundary.")
    _finite_matrix(root.matrix_world)
    inverse = root.matrix_world.inverted()
    scale = float(scene.unit_settings.scale_length)
    if not isfinite(scale) or scale <= 0:
        raise ValueError("Artist context requires a finite positive scene unit scale.")
    meshes = []
    for mesh in structure["meshes"]:
        _finite_matrix(mesh.matrix_world)
        meshes.append({
            "name": mesh.name,
            "ownership": "ARTIST_PROTECTED",
            "vertex_count": len(mesh.data.vertices),
            "polygon_count": len(mesh.data.polygons),
            "bounds": _bounds(mesh.data.vertices, inverse @ mesh.matrix_world, scale),
            "material_slots": [slot.material.name if slot.material else None for slot in mesh.material_slots],
            "uv_layers": [layer.name for layer in mesh.data.uv_layers],
            "vertex_group_names": [group.name for group in mesh.vertex_groups],
            "armature_bindings": [{"rig": modifier.object.name if modifier.object else None,
                                   "enabled": bool(modifier.show_viewport and modifier.show_render)}
                                  for modifier in mesh.modifiers if modifier.type == "ARMATURE"],
        })
    lows = [row["bounds"]["min_blender_units"] for row in meshes]
    highs = [row["bounds"]["max_blender_units"] for row in meshes]
    low, high = [min(v[i] for v in lows) for i in range(3)], [max(v[i] for v in highs) for i in range(3)]
    overall = (hi-lo for lo, hi in zip(low, high))
    dimensions = list(_finite_vector(overall))
    rigs = []
    for rig in structure["rigs"]:
        _finite_matrix(rig.matrix_world)
        to_root = inverse @ rig.matrix_world
        rigs.append({"name": rig.name, "ownership": "ARTIST_PROTECTED",
                     "rest_bone_landmarks": [
                         {"name": bone.name, "parent": bone.parent.name if bone.parent else None,
                          "head_asset_local": list(_finite_vector(to_root @ bone.head_local)),
                          "tail_asset_local": list(_finite_vector(to_root @ bone.tail_local)),
                          "deform": bool(bone.use_deform)}
                         for bone in rig.data.bones]})
    components = []
    for record in component_records(root):
        if record.attachment_mode == AttachmentMode.SKINNED:
            inspect_skinned_component(root, record.component_id)
        else:
            inspect_component(root, record.component_id)
        components.append({
            "component_id": record.component_id,
            "kind": record.kind.value,
            "provider_key": record.provider_key,
            "attachment_target": record.attachment_target,
            "attachment_mode": record.attachment_mode.value,
            "geometry_owned_by_component": record.owns_geometry,
            "materials_owned_by_component": record.owns_materials,
            "rig_owned_by_component": record.owns_rig,
        })
    return {
        "schema": _SCHEMA,
        "asset_assistant": {"product": "Asset Assistant",
                            "addon_version": ".".join(str(value) for value in addon_version),
                            "repository": "https://github.com/jhodges0845/Asset-Assistant"},
        "asset": {"asset_id": asset_id, "name": root.name, "source": root.get("asset_assistant_source"),
                  "type": "UNKNOWN",
                  "capability": str(root.get("asset_assistant_external_capability") or "UNKNOWN"),
                  "provider_parameters": None,
                  "ownership": {"base_geometry": "ARTIST_PROTECTED", "rig": "ARTIST_PROTECTED",
                                "materials": "ARTIST_PROTECTED", "animations": "ARTIST_PROTECTED"}},
        "coordinate_conventions": {"measurement_space": "asset-root local Blender units",
                                   "scene_unit_system": scene.unit_settings.system,
                                   "scene_scale_length": scale, "world_up_axis": "+Z",
                                   "character_forward_axis": "UNKNOWN", "character_right_axis": "UNKNOWN",
                                   "scene_units_declared": scene.unit_settings.system != "NONE",
                                   "physical_scale_confirmed": False},
        "base_measurements": {"min_blender_units": low, "max_blender_units": high,
                              "dimensions_blender_units": dimensions,
                              "dimensions_scaled_metres": list(_finite_vector(d * scale for d in dimensions))},
        "base_meshes": meshes,
        "rigs": rigs,
        "registered_components": components,
        "animation_count": structure["animation_count"],
        "authoring_contract": {
            "workflow": "READ_ONLY_ADVICE",
            "supported_model_mutations": [],
            "return_schema": None,
            "instructions": [
                "Describe a manual Blender editing plan by referring to the measured mesh boundaries and named rest-bone landmarks.",
                "Do not infer unknown anatomy, forward direction, generator parameters or semantic regions.",
                "Do not supply raw replacement vertices, retarget rigs, remove or overwrite artist geometry, materials, weights or Actions.",
                "The response is advisory text only. No imported Model Change JSON is accepted for this asset in this workflow.",
            ],
        },
    }
