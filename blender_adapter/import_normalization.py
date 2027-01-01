# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn explicit file imports into first-class Asset Assistant working assets.

Import-group metadata remains useful for transaction/replacement provenance, but it
is not the user-facing runtime model. A file explicitly imported through Asset
Assistant gets one canonical Blender collection/root, one current target, stable rig
identity, and imported animation records so downstream workspaces do not need to
understand importer-specific hierarchies.
"""

from uuid import uuid4
from math import isfinite

import bpy

from .animation_lifecycle import register_animation_action
from .animation_records import has_animation_record
from .asset_structure import asset_rigs
from .core import AnimationSource, RootMotionIntent


_ASSET_ID_KEY = "asset_assistant_asset_id"
_EXTERNAL_ASSET_KEY = "asset_assistant_external_asset"
_EXTERNAL_CAPABILITY_KEY = "asset_assistant_external_capability"
_RIG_ID_KEY = "asset_assistant_rig_id"
_FBX_FRESH_ACTION_KEY = "asset_assistant_fbx_import_recovered_action"

_ORIGINAL_EXECUTE = None


def _asset_collection_name(root):
    name = str(getattr(root, "name", "") or "Imported Asset").strip()
    return name or "Imported Asset"


def _remove_empty_import_collections(collection_names):
    """Remove importer-created collection shells only after their objects moved out.

    Keep names rather than Collection RNA references here. Removing one collection can
    invalidate Blender RNA objects that were cached earlier, especially when importers
    created nested collection shells. Re-resolving by name on every pass keeps cleanup
    safe after Blender mutates the collection datablocks.
    """
    pending = set(collection_names)
    changed = True
    while changed:
        changed = False
        for name in tuple(pending):
            collection = bpy.data.collections.get(name)
            if collection is None:
                pending.discard(name)
                continue
            if len(collection.objects) or len(collection.children):
                continue
            bpy.data.collections.remove(collection)
            pending.discard(name)
            changed = True


def _organize_import_collection(root, objects, *, created_collections=()):
    """Put one imported working asset in one Blender collection without changing parenting."""
    scene = bpy.context.scene
    collection = bpy.data.collections.new(_asset_collection_name(root))
    scene.collection.children.link(collection)

    imported_objects = (root,) + tuple(objects)
    # Only the file importer knows which collection IDs it created. An exchange
    # importer can place objects in an artist's existing empty active collection.
    # Moving those objects must not make that collection eligible for deletion.
    created_collections = set(created_collections)
    previous_collection_names = set()
    for obj in imported_objects:
        current = tuple(getattr(obj, "users_collection", ()))
        previous_collection_names.update(old.name for old in current if old in created_collections)
        if collection not in current:
            collection.objects.link(obj)
        for old in current:
            if old is collection:
                continue
            old.objects.unlink(obj)

    _remove_empty_import_collections(previous_collection_names)
    return collection


def normalized_import_root(objects, source, import_ui, *, created_collections=()):
    """Create one canonical Blender root/collection without disturbing internal relations."""
    objects = tuple(objects)
    if not objects:
        return None

    group = uuid4().hex
    root = bpy.data.objects.new("Imported Asset", None)
    bpy.context.scene.collection.objects.link(root)
    root.empty_display_type = "PLAIN_AXES"
    root[import_ui._IMPORT_GROUP_KEY] = group
    root[import_ui._IMPORT_SOURCE_KEY] = source
    root[import_ui._IMPORT_ROOT_KEY] = True

    members = set(objects)
    top_level = tuple(obj for obj in objects if getattr(obj, "parent", None) not in members)
    for obj in objects:
        obj[import_ui._IMPORT_GROUP_KEY] = group
        obj[import_ui._IMPORT_SOURCE_KEY] = source
        if import_ui._IMPORT_ROOT_KEY in obj:
            del obj[import_ui._IMPORT_ROOT_KEY]

    # Reparent only importer-level roots. Existing armature/mesh parenting remains
    # untouched, and matrix_world is restored so the imported asset does not move.
    for obj in top_level:
        world = obj.matrix_world.copy()
        obj.parent = root
        obj.matrix_world = world

    _organize_import_collection(root, objects, created_collections=created_collections)
    return root


def _rig_actions(rig):
    animation_data = getattr(rig, "animation_data", None)
    if animation_data is None:
        return ()
    result = []
    active = getattr(animation_data, "action", None)
    if active is not None:
        result.append(active)
    for track in tuple(getattr(animation_data, "nla_tracks", ())):
        for strip in tuple(getattr(track, "strips", ())):
            action = getattr(strip, "action", None)
            if action is not None and action not in result:
                result.append(action)
    return tuple(result)


def _fresh_fbx_rig_actions(root, rig, fresh_actions):
    """Identify only unambiguous newly imported, unbound single-rig FBX takes.

    Modern Blender's FBX importer retains secondary stacks as fake-user Actions
    without assigning them. Scope is the current file-import transaction and the
    sole imported armature; never search old unassigned Actions globally.
    """
    if root.get("asset_assistant_import_source") != "FBX":
        return ()
    data = rig.animation_data
    active = data.action if data else None
    slot = getattr(data, "action_slot", None)
    if active is None or active not in fresh_actions or slot is None:
        return ()
    if len(active.slots) != 1 or slot.target_id_type != "OBJECT":
        return ()
    from .animation import action_curves
    from .animation_lifecycle import _assigned_objects
    channels = (("location", 3), ("scale", 3), ("rotation_euler", 3),
                ("rotation_quaternion", 4), ("rotation_axis_angle", 4))
    bone_paths = {bone.path_from_id(channel): width for bone in rig.pose.bones
                  for channel, width in channels}
    allowed = dict(channels)
    allowed.update(bone_paths)
    result = []
    linked = set(_rig_actions(rig))
    for action in fresh_actions:
        if (action in linked or has_animation_record(action) or action.get("asset_assistant_generated")
                or not action.use_fake_user or action.users != 1 or _assigned_objects(action)):
            continue
        slots = tuple(action.slots)
        if len(slots) != 1 or slots[0].target_id_type != "OBJECT":
            continue
        candidate_slot = slots[0]
        if candidate_slot.identifier != slot.identifier or tuple(candidate_slot.users()):
            continue
        curves = action_curves(action, candidate_slot)
        if not any(curve.data_path in bone_paths and len(curve.keyframe_points) for curve in curves):
            continue
        if any(curve.data_path not in allowed or not 0 <= curve.array_index < allowed[curve.data_path]
               or not len(curve.keyframe_points)
               or any(not isfinite(value) for key in curve.keyframe_points
                      for point in (key.co, key.handle_left, key.handle_right) for value in point)
               for curve in curves):
            continue
        result.append(action)
    return tuple(result)


def enroll_imported_working_asset(context, inspection, *, fresh_actions=()):
    """Make an explicit file import immediately usable across Asset Assistant."""
    if not inspection:
        return None
    root = inspection.get("root")
    metrics = inspection.get("metrics") or {}
    if root is None or not metrics.get("meshes"):
        return None
    if int(metrics.get("armatures", 0)) > 1:
        raise ValueError("Imported working assets currently support at most one base armature.")

    rigs = asset_rigs(root)
    recovered = _fresh_fbx_rig_actions(root, rigs[0], fresh_actions) if len(rigs) == 1 else ()
    # Only enrollment-owned scalar metadata is transactional. Artist curves,
    # transforms, references and unrelated custom properties are never rewritten.
    keys = (_EXTERNAL_ASSET_KEY, _ASSET_ID_KEY, _EXTERNAL_CAPABILITY_KEY,
            _RIG_ID_KEY, "asset_assistant_source", "coordinate_scale",
            "asset_assistant_animation_record", "asset_assistant_animation_id",
            "asset_assistant_export_name", _FBX_FRESH_ACTION_KEY)
    touched = [root, *rigs, *recovered]
    for rig in rigs:
        touched.extend(_rig_actions(rig))
    snapshots = {item: {key: item[key] for key in keys if key in item}
                 for item in touched}
    try:
        root[_EXTERNAL_ASSET_KEY] = True
        root["asset_assistant_source"] = "IMPORTED"
        if not root.get(_ASSET_ID_KEY):
            root[_ASSET_ID_KEY] = uuid4().hex

        unit_settings = getattr(context.scene, "unit_settings", None)
        meters_per_unit = float(getattr(unit_settings, "scale_length", 1.0) or 1.0)
        if meters_per_unit <= 0:
            meters_per_unit = 1.0
        if not isinstance(root.get("coordinate_scale"), (int, float)) or root.get("coordinate_scale") <= 0:
            root["coordinate_scale"] = 0.01 / meters_per_unit

        registered = 0
        if len(rigs) == 1:
            rig = rigs[0]
            if not str(rig.get(_RIG_ID_KEY) or "").strip():
                rig[_RIG_ID_KEY] = uuid4().hex
            fps = float(context.scene.render.fps) / max(float(context.scene.render.fps_base), 1e-9)
            source_reference = str(root.get("asset_assistant_import_source") or "import")
            for action in (*_rig_actions(rig), *recovered):
                if has_animation_record(action) or action.get("asset_assistant_generated"):
                    continue
                register_animation_action(
                    root,
                    action,
                    source=AnimationSource.IMPORTED,
                    display_name=action.name,
                    export_name=action.name,
                    fps=fps,
                    looping=False,
                    root_motion=RootMotionIntent.NONE,
                    source_reference=source_reference,
                )
                if action in recovered:
                    action[_FBX_FRESH_ACTION_KEY] = True
                registered += 1

        animation_count = max(int(metrics.get("animations", 0)), registered)
        capability = "ANIMATED" if animation_count else ("RIGGED" if rigs else "STATIC")
        root[_EXTERNAL_CAPABILITY_KEY] = capability

    except Exception:
        for item, previous in snapshots.items():
            for key in keys:
                if key in previous:
                    item[key] = previous[key]
                elif key in item:
                    del item[key]
        raise

    settings = getattr(context.scene, "humanoid_settings", None)
    if settings is not None:
        settings.target = root
        settings.asset_use = capability
        settings.validation_results.clear()

    return root


def install(import_ui):
    """Install canonical import normalization before Blender registers operators."""
    global _ORIGINAL_EXECUTE

    def mark_import_boundary(objects, source, *, created_collections=()):
        return normalized_import_root(objects, source, import_ui, created_collections=created_collections)

    import_ui._mark_import_boundary = mark_import_boundary

    if _ORIGINAL_EXECUTE is not None:
        return
    _ORIGINAL_EXECUTE = import_ui.ASSET_ASSISTANT_OT_import_preflight_asset.execute

    def execute(operator, context):
        previous_group = import_ui._previous_import_group(context.scene, context)
        # The file helper's transaction ends when it returns the canonical root.
        # Inspection/enrollment can still reject that root before replacement.
        before = set(bpy.data.all_ids)
        snapshot = import_ui._import_context_snapshot(context)
        settings = getattr(context.scene, "humanoid_settings", None)
        if settings is not None:
            target, asset_use, last_export = settings.target, settings.asset_use, settings.last_export
            validation = tuple((row.code, row.status, row.message) for row in settings.validation_results)
        try:
            active = import_ui.import_preflight_asset(context.scene, context)
            if active is None:
                raise RuntimeError("The import finished without creating an Asset Assistant working asset.")
            from .asset_inspection_ui import clear_inspection_report, inspect_selected_asset

            inspection = inspect_selected_asset(active)
            if not inspection.get("can_adopt") and inspection.get("status") not in {"READY", "EXTERNAL_READY"}:
                raise ValueError("Imported file could not be normalized into a usable Asset Assistant asset.")
            # Bind candidates only from the currently imported file and only
            # when the sole armature itself was created by that same import.
            rig_candidates = asset_rigs(inspection.get("root"))
            fresh = tuple(a for a in bpy.data.actions if a not in before) if (
                len(rig_candidates) == 1 and rig_candidates[0] not in before) else ()
            root = enroll_imported_working_asset(context, inspection, fresh_actions=fresh)
            if root is None:
                raise ValueError("Imported file does not contain usable mesh geometry.")
            if not import_ui._import_group(root):
                raise ValueError("Imported asset is missing its stable import boundary.")
        except (ValueError, RuntimeError, OSError, AttributeError, TypeError) as error:
            created = [item for item in bpy.data.all_ids if item not in before]
            import_ui._rollback_failed_import(context, snapshot, created)
            if settings is not None:
                # Only enrollment changes these fields. Restore them if it made
                # partial progress; the setters clear validation/export state.
                if settings.target != target:
                    settings.target = target
                if settings.asset_use != asset_use:
                    settings.asset_use = asset_use
                if settings.last_export != last_export:
                    settings.last_export = last_export
                if tuple((row.code, row.status, row.message) for row in settings.validation_results) != validation:
                    settings.validation_results.clear()
                    for code, status, message in validation:
                        row = settings.validation_results.add()
                        row.code, row.status, row.message = code, status, message
            operator.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        # Replacement is the commit boundary: the previous imported asset can
        # now be removed. Do not attempt precommit rollback after that deletion.
        try:
            import_ui._finalize_import_replacement(context.scene, root, previous_group)
            clear_inspection_report(context.scene)
            import_ui._clear_selection(context)
            root.select_set(True)
            context.view_layer.objects.active = root
        except (ValueError, RuntimeError, OSError, AttributeError, TypeError) as error:
            operator.report({"ERROR"}, str(error))
            return {"CANCELLED"}

        operator.report({"INFO"}, "Imported file is ready as the current Asset Assistant working asset.")
        return {"FINISHED"}

    import_ui.ASSET_ASSISTANT_OT_import_preflight_asset.execute = execute
    import_ui.ASSET_ASSISTANT_OT_import_preflight_asset.bl_description = (
        "Import the inspected file and normalize it into the current editable Asset Assistant working asset"
    )


__all__ = ["enroll_imported_working_asset", "install", "normalized_import_root"]
