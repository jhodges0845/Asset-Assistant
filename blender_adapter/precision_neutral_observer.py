# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only observations for an isolated, generated canine preview neutral.

This is not a profile selector, a source-law/Action validator, or a security
capability. The future trusted adapter must compare all returned digests with
its independently verified build registry. Ordinary animation/export guards
are unchanged. In particular an ownership check with numerical tolerances is
not an exact content match; the canonical content digest records actual
stored values, including sub-tolerance changes.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import struct

from .canine_identity import asset_recipe_identity, provider_for_asset
from .core import (CANINE_PREVIEW_ASSET_IDENTITY, CANINE_PREVIEW_KEY,
                   CANINE_REVISED_PREVIEW_ASSET_IDENTITY, CANINE_REVISED_PREVIEW_KEY)
from .modification import inspect_generated_asset


class NeutralObservationError(ValueError):
    """The scene is not an eligible isolated generated neutral."""


@dataclass(frozen=True)
class NeutralObservation:
    """Versioned observed bytes only, deliberately no profile/source authority."""

    recipe: bytes
    content: bytes
    ownership: bytes

    @property
    def recipe_sha256(self) -> str:
        return hashlib.sha256(self.recipe).hexdigest()

    @property
    def content_sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()

    @property
    def ownership_sha256(self) -> str:
        return hashlib.sha256(self.ownership).hexdigest()


def _require(condition, message: str) -> None:
    if not condition:
        raise NeutralObservationError(message)


def _canonical(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _float(value) -> str:
    value = float(value)
    _require(math.isfinite(value), "Nonfinite generated content")
    # Exact underlying scalar representation, not tolerance or rounding.
    return value.hex()


def _vector(values) -> list[str]:
    return [_float(value) for value in values]


def _matrix(value) -> list[list[str]]:
    return [_vector(row) for row in value]


def _identity(value) -> bool:
    return all(value[row][col] == float(row == col)
               for row in range(4) for col in range(4))


def _f32(value) -> bytes:
    return struct.pack("<f", float(value))


def _edge_rows_v2(mesh) -> list[list[int | bool]]:
    from .core import (
        NeutralEdgeObservationError, canonical_directed_edge_rows,
    )
    try:
        return canonical_directed_edge_rows(mesh)
    except NeutralEdgeObservationError as exc:
        raise NeutralObservationError(str(exc)) from exc


def _content(root, body, rig, *, version: int = 1) -> bytes:
    mesh = body.data
    bones = []
    for bone in sorted(rig.data.bones, key=lambda item: item.name):
        pose = rig.pose.bones[bone.name]
        bones.append({
            "name": bone.name,
            "parent": bone.parent.name if bone.parent else None,
            "deform": bool(bone.use_deform),
            "connected": bool(bone.use_connect),
            "rest": _matrix(bone.matrix_local),
            "head": _vector(bone.head_local),
            "tail": _vector(bone.tail_local),
            "pose_basis": _matrix(pose.matrix_basis),
            "inherit_scale": bone.inherit_scale,
        })
    groups = [group.name for group in body.vertex_groups]
    document = {
        "schema": f"asset-assistant/precision-neutral-content/v{version}",
        "objects": [{"name": obj.name, "type": obj.type,
                     "parent": obj.parent.name if obj.parent else None,
                     "basis": _matrix(obj.matrix_basis),
                     "parent_inverse": _matrix(obj.matrix_parent_inverse),
                     "world": _matrix(obj.matrix_world)}
                    for obj in (root, body, rig)],
        "vertices": [_vector(vertex.co) for vertex in mesh.vertices],
        "edges": (_edge_rows_v2(mesh) if version == 2 else
                  [[*edge.vertices, bool(edge.use_seam), bool(edge.use_edge_sharp)]
                   for edge in mesh.edges]),
        "faces": [[list(face.vertices), bool(face.use_smooth), face.material_index]
                  for face in mesh.polygons],
        "uv": [{"name": layer.name, "values": [_vector(item.uv) for item in layer.data]}
               for layer in mesh.uv_layers],
        "vertex_groups": groups,
        "weights": [sorted((groups[item.group], _float(item.weight))
                           for item in vertex.groups) for vertex in mesh.vertices],
        "bones": bones,
        "modifier": {"name": body.modifiers[0].name,
                     "viewport": bool(body.modifiers[0].show_viewport),
                     "render": bool(body.modifiers[0].show_render),
                     "target": body.modifiers[0].object.name},
    }
    return _canonical(document)


def _observe_neutral_preview(
        root, scene, *, version: int,
        expected_provider: str = CANINE_PREVIEW_KEY,
        expected_identity: str = CANINE_PREVIEW_ASSET_IDENTITY,
        expected_presets: tuple[str, ...] = ("standard", "compact", "tall"),
) -> NeutralObservation:
    """Measure an untouched neutral in an isolated Blender scene, without edits.

    Refuse arbitrary/extra scene objects, Actions and unsupported providers.
    The caller must not interpret an observation as a qualified profile.
    Exact expected fingerprints, source law/curve and runtime build checks
    belong to the later trusted prepared-companion boundary.
    """
    import bpy

    _require(version in (1, 2), "Unsupported neutral observation version")
    allowed = ((CANINE_PREVIEW_KEY, CANINE_PREVIEW_ASSET_IDENTITY,
                ("standard", "compact", "tall"), version),
               (CANINE_REVISED_PREVIEW_KEY, CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
                ("standard",), 2),
               (CANINE_REVISED_PREVIEW_KEY, CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
                ("tall",), 2),
               (CANINE_REVISED_PREVIEW_KEY, CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
                ("compact",), 2))
    _require((expected_provider, expected_identity, expected_presets, version) in allowed,
             "Unsupported neutral observation profile")
    _require(root is not None and scene is not None and root.type == "EMPTY"
             and root.parent is None and root.get("object_type") == expected_provider,
             "Unsupported neutral preview provider")
    _require(asset_recipe_identity(root) == expected_identity,
             "Unexpected generated recipe identity")
    _require(bpy.context.mode == "OBJECT" and bpy.context.scene == scene,
             "Expected current isolated scene in Object mode")
    children = tuple(root.children)
    meshes = [obj for obj in children if obj.type == "MESH"]
    rigs = [obj for obj in children if obj.type == "ARMATURE"]
    _require(len(children) == 2 and len(meshes) == len(rigs) == 1,
             "Expected exactly one generated mesh and rig")
    body, rig = meshes[0], rigs[0]
    _require(set(scene.objects) == {root, body, rig} and not bpy.data.actions,
             "Expected isolated neutral objects and no Actions")
    _require(not root.library and not body.library and not rig.library
             and not body.data.library and not rig.data.library
             and not any(obj.override_library for obj in (root, body, rig)),
             "Linked or overridden data is unsupported")
    _require(len(root.users_collection) == 1 and
             all(tuple(obj.users_collection) == tuple(root.users_collection)
                 for obj in (body, rig)), "Unexpected object collection ownership")
    _require(all(_identity(obj.matrix_basis) and _identity(obj.matrix_parent_inverse)
                 and _identity(obj.matrix_world) for obj in (root, body, rig)),
             "Generated neutral object transforms differ")
    scale = root.get("coordinate_scale")
    _require(type(scale) in (int, float) and math.isfinite(scale)
             and scale > 0 and scene.unit_settings.scale_length == 1.0
             and scale == 0.01, "Unsupported neutral coordinate scale")
    _require(scene.render.fps == 24 and scene.render.fps_base == 1.0,
             "Unsupported neutral timing")
    # The read-only resolver is intentional: workflow.provider_for may
    # migrate legacy metadata, which is inappropriate for an observer.
    provider = provider_for_asset(root)
    snapshot = inspect_generated_asset(root)
    _require(provider.key == snapshot.provider_key == expected_provider
             and snapshot.recipe_identity == expected_identity
             and snapshot.owns_geometry and snapshot.owns_rig
             and snapshot.has_rig and not snapshot.has_animations
             and not snapshot.has_materials and not snapshot.semantic_operations
             and not snapshot.warnings, "Neutral differs from generated ownership")
    values = dict(snapshot.parameters)
    _require(set(values) == {"body_preset"} and
             values["body_preset"] in expected_presets,
             "Unsupported preview neutral recipe")
    # The existing ownership helper tolerates small coordinate deviations.
    # Actual positional content must match exact stored provider float32s.
    expected_mesh = provider.mesh(values)
    part, = expected_mesh.parts
    _require(len(body.data.vertices) == len(part.vertices) and all(
        _f32(actual.co[axis]) == _f32(expected[axis] * scale)
        for actual, expected in zip(body.data.vertices, part.vertices)
        for axis in range(3)), "Stored generated vertices differ")
    uv = body.data.uv_layers[0].data
    _require(len(part.uvs) == len(body.data.polygons) and
             len(uv) == sum(len(face_uv) for face_uv in part.uvs) and
             all(face.loop_total == len(face_uv)
                 for face, face_uv in zip(body.data.polygons, part.uvs)),
             "Stored generated UV topology differs")
    _require(all(_f32(uv[index].uv[axis]) == _f32(expected[axis])
                 for face, face_uv in zip(body.data.polygons, part.uvs)
                 for index, expected in zip(face.loop_indices, face_uv)
                 for axis in range(2)), "Stored generated UV coordinates differ")
    expected_weights, = provider.skin_weights(expected_mesh, values)
    _require(len(expected_weights.vertices) == len(body.data.vertices),
             "Stored generated skin weight coverage differs")
    _require(all(
        {body.vertex_groups[item.group].name: _f32(item.weight) for item in vertex.groups}
        == {item.bone_name: _f32(item.weight) for item in expected}
        for vertex, expected in zip(body.data.vertices, expected_weights.vertices)),
        "Stored generated skin weights differ")
    _require(all(_identity(bone.matrix_basis) for bone in rig.pose.bones),
             "Stored neutral pose differs")
    # A single expected armature modifier was established by strict preview
    # ownership. No hidden modifier-disable state is accepted.
    modifier = body.modifiers[0]
    _require(modifier.show_viewport and modifier.show_render,
             "Generated armature modifier is disabled")

    recipe = _canonical({
        "schema": "asset-assistant/precision-neutral-recipe/v1",
        "provider": snapshot.provider_key,
        "identity": snapshot.recipe_identity,
        "parameters": values,
        "coordinate_scale": _float(scale),
        "fps": 24,
    })
    content = _content(root, body, rig, version=version)
    ownership = _canonical({
        "schema": f"asset-assistant/precision-neutral-ownership/v{version}",
        "provider": snapshot.provider_key,
        "identity": snapshot.recipe_identity,
        "objects": sorted(obj.name for obj in (root, body, rig)),
        "owns_geometry": snapshot.owns_geometry,
        "owns_rig": snapshot.owns_rig,
        "no_actions": True,
        "recipe_sha256": hashlib.sha256(recipe).hexdigest(),
        "content_sha256": hashlib.sha256(content).hexdigest(),
    })
    return NeutralObservation(recipe, content, ownership)


def observe_neutral_preview(root, scene) -> NeutralObservation:
    """Frozen v1 observation; never silently upgrade or fall back."""
    return _observe_neutral_preview(root, scene, version=1)


def observe_neutral_preview_v2(root, scene) -> NeutralObservation:
    """Explicit v2 observation with canonical directed edge enumeration.

    New content/ownership domains require separately reviewed registry
    identity and proof. Recipe bytes are unchanged; no authority is granted.
    This function never loads, modifies, or selects any registry.
    """
    return _observe_neutral_preview(root, scene, version=2)


def observe_revised_neutral_preview_v2(root, scene) -> NeutralObservation:
    """Explicit revised Standard-only neutral observation, never a fallback.

    Uses the exact v2 directed-edge and stored-content schema. Provider and
    recipe identities are distinct from v17, so all resulting fixture and
    ownership digests require new independent measurement and proof. No
    registry selection, export or execution authority is granted.
    """
    return _observe_neutral_preview(
        root, scene, version=2,
        expected_provider=CANINE_REVISED_PREVIEW_KEY,
        expected_identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
        expected_presets=("standard",),
    )


def observe_revised_tall_neutral_preview_v2(root, scene) -> NeutralObservation:
    """Explicit revised Tall-only neutral; no Standard observer fallback or authority."""
    return _observe_neutral_preview(
        root, scene, version=2,
        expected_provider=CANINE_REVISED_PREVIEW_KEY,
        expected_identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
        expected_presets=("tall",),
    )


def observe_revised_compact_neutral_preview_v2(root, scene) -> NeutralObservation:
    """Explicit revised Compact-only neutral; no Standard/Tall fallback or authority."""
    return _observe_neutral_preview(
        root, scene, version=2,
        expected_provider=CANINE_REVISED_PREVIEW_KEY,
        expected_identity=CANINE_REVISED_PREVIEW_ASSET_IDENTITY,
        expected_presets=("compact",),
    )
