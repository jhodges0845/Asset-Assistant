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


def _fbx_slot_owners(root, rig, *, require_shared_active=False):
    """Resolve actual bound rig and optional ancestor slots, never by name alone.

    The modern FBX importer can assign one Action to both the sole armature
    and its imported transform-only EMPTY ancestor. Require exact active slot
    references and a single unambiguous ancestor owner within this import.
    """
    from .asset_structure import base_asset_members
    data = rig.animation_data
    action = data.action if data else None
    slot = getattr(data, "action_slot", None)
    if action is None or slot is None or slot.target_id_type != "OBJECT":
        return ()
    slots = tuple(action.slots)
    if slot not in slots or len(slots) not in (1, 2) or any(s.target_id_type != "OBJECT" for s in slots):
        return ()
    if len(slots) == 1:
        return ((rig, slot.identifier),)
    other = next(s for s in slots if s != slot)
    members = set(base_asset_members(root))
    ancestors = []
    candidate = rig.parent
    while candidate is not None and candidate in members:
        d = candidate.animation_data
        a = d.action if d else None
        sl = getattr(d, "action_slot", None)
        if (candidate.type == "EMPTY" and a is not None and sl is not None
                and sl in tuple(a.slots) and sl.target_id_type == "OBJECT"
                and sl.identifier == other.identifier
                and {s.identifier for s in a.slots} == {s.identifier for s in slots}
                and (not require_shared_active or a == action)):
            ancestors.append(candidate)
        candidate = candidate.parent
    if len(ancestors) != 1:
        return ()
    return ((rig, slot.identifier), (ancestors[0], other.identifier))


def _fbx_slot_signature(action, bindings, *, require_unassigned=False):
    """Verify slot ownership and supported keyed channels, return exact signature."""
    from .animation import action_curves
    from .animation_lifecycle import _assigned_objects
    if not bindings or any(obj.animation_data and (obj.animation_data.nla_tracks or obj.animation_data.drivers)
                           for obj, _ in bindings):
        return None
    owners = {obj for obj, _ in bindings}
    assigned = set(_assigned_objects(action))
    if assigned - owners or (require_unassigned and assigned):
        return None
    slots = tuple(action.slots)
    if len(slots) != len(bindings) or len({s.identifier for s in slots}) != len(slots):
        return None
    by_id = {s.identifier: s for s in slots}
    channels = (("location", 3), ("scale", 3), ("rotation_euler", 3),
                ("rotation_quaternion", 4), ("rotation_axis_angle", 4))
    signature = []
    for obj, identifier in bindings:
        slot = by_id.get(identifier)
        if slot is None or slot.target_id_type != "OBJECT" or set(slot.users()) - {obj}:
            return None
        if require_unassigned and tuple(slot.users()):
            return None
        allowed = dict(channels)
        bone_paths = {bone.path_from_id(channel): width for bone in obj.pose.bones
                      for channel, width in channels} if obj.type == "ARMATURE" else {}
        allowed.update(bone_paths)
        curves = action_curves(action, slot)
        if not curves or (bone_paths and not any(c.data_path in bone_paths for c in curves)):
            return None
        keys = [(c.data_path, c.array_index) for c in curves]
        if len(keys) != len(set(keys)) or any(
                c.data_path not in allowed or not 0 <= c.array_index < allowed[c.data_path]
                or not len(c.keyframe_points) or any(m.type != "CYCLES" for m in c.modifiers)
                or any(not isfinite(v) for k in c.keyframe_points
                       for point in (k.co, k.handle_left, k.handle_right) for v in point)
                for c in curves):
            return None
        signature.append((identifier, tuple(sorted(keys))))
    return tuple(signature)


def _fresh_fbx_rig_actions(root, rig, fresh_actions):
    """Identify only unambiguous new unbound stacks of this FBX import."""
    if root.get("asset_assistant_import_source") != "FBX":
        return ()
    active = rig.animation_data.action if rig.animation_data else None
    if active is None or active not in fresh_actions:
        return ()
    bindings = _fbx_slot_owners(root, rig, require_shared_active=True)
    signature = _fbx_slot_signature(active, bindings)
    if signature is None:
        return ()
    from .animation_lifecycle import _assigned_objects
    if set(_assigned_objects(active)) != {obj for obj, _ in bindings}:
        return ()
    linked = set(_rig_actions(rig))
    return tuple(action for action in fresh_actions
                 if action not in linked and not has_animation_record(action)
                 and not action.get("asset_assistant_generated") and action.use_fake_user and action.users == 1
                 and _fbx_slot_signature(action, bindings, require_unassigned=True) == signature)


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
