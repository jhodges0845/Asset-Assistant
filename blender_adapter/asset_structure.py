# SPDX-License-Identifier: GPL-3.0-or-later
"""Normalized logical structure for generated and imported Asset Assistant assets.

Blender importers are allowed to create different raw object hierarchies. Downstream
Asset Assistant workflows should ask this module for an asset boundary, base meshes,
base rigs, and animation-bearing objects instead of assuming direct children of one
particular importer root.
"""

import bpy
import json


_IMPORT_GROUP_KEY = "asset_assistant_import_group"
_IMPORT_ROOT_KEY = "asset_assistant_import_root"
_COMPONENT_ID_KEY = "asset_assistant_component_id"
_COMPONENT_RIG_KEY = "asset_assistant_component_rig"
_COMPONENT_RECORD_KEY = "asset_assistant_component_record"
_COMPONENTS_KEY = "asset_assistant_components"


def _metadata(obj, key, default=None):
    """Read Blender custom properties without requiring a real bpy object.

    Host-side contract tests intentionally use lightweight namespaces. Treat objects
    without Blender's ``get`` API as unmarked scene objects so normalized traversal
    keeps the same recursive fallback behavior outside Blender.
    """
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    return getter(key, default) if callable(getter) else default


def _import_group(obj):
    return str(_metadata(obj, _IMPORT_GROUP_KEY, ""))


def _hierarchy_root(obj):
    root = obj
    while root is not None and getattr(root, "parent", None) is not None:
        root = root.parent
    return root


def _walk_hierarchy(root):
    if root is None:
        return
    yield root
    for child in tuple(getattr(root, "children", ())):
        yield from _walk_hierarchy(child)


def _is_component_member(obj):
    """Return whether an object belongs to a first-class component, not the base asset."""
    return bool(_metadata(obj, _COMPONENT_ID_KEY)) or bool(_metadata(obj, _COMPONENT_RIG_KEY, False))


def _registered_import_components(root, members, universe, group):
    """Include only registry-matched attached component trees of this import.

    New components are not importer-created objects and deliberately have no
    import-group marker. Neither a matching component ID alone nor arbitrary
    hierarchy descendants are evidence of ownership.
    """
    try:
        documents = json.loads(_metadata(root, _COMPONENTS_KEY, "[]"))
    except (TypeError, ValueError):
        return ()
    if not isinstance(documents, list):
        return ()
    registered = {}
    duplicates = set()
    for document in documents:
        if not isinstance(document, dict) or not isinstance(document.get("component_id"), str):
            continue
        component_id = document["component_id"]
        if not component_id.strip():
            continue
        if component_id in registered:
            duplicates.add(component_id)
        registered[component_id] = document
    descendants = tuple(_walk_hierarchy(root))
    universe_set = set(universe)
    group_members = set(members)
    result = []
    for component_id, document in registered.items():
        if component_id in duplicates:
            continue
        roots = []
        for obj in descendants:
            if (obj not in universe_set or _metadata(obj, _COMPONENT_ID_KEY) != component_id
                    or _import_group(obj) not in ("", group)):
                continue
            raw = _metadata(obj, _COMPONENT_RECORD_KEY)
            if not isinstance(raw, str):
                continue
            try:
                matched = json.loads(raw) == document
            except (TypeError, ValueError):
                matched = False
            if matched:
                roots.append(obj)
        if len(roots) != 1:
            continue
        component_root = roots[0]
        parent = getattr(component_root, "parent", None)
        target = document.get("attachment_target")
        if target == "asset_root":
            if parent != root:
                continue
        elif isinstance(target, str) and target.startswith("bone:"):
            if (parent not in group_members or getattr(parent, "type", None) != "ARMATURE"
                    or _is_component_member(parent) or not target[5:]
                    or getattr(component_root, "parent_type", None) != "BONE"
                    or getattr(component_root, "parent_bone", None) != target[5:]):
                continue
            bones = getattr(getattr(parent, "data", None), "bones", None)
            if bones is not None and target[5:] not in bones:
                continue
        else:
            continue

        def owned_subtree(obj):
            if (obj not in universe_set or _metadata(obj, _COMPONENT_ID_KEY) != component_id
                    or _import_group(obj) not in ("", group)
                    or (obj != component_root and _metadata(obj, _COMPONENT_RECORD_KEY) is not None)):
                return
            yield obj
            for child in tuple(getattr(obj, "children", ())):
                yield from owned_subtree(child)

        result.extend(owned_subtree(component_root))
    return tuple(result)


def asset_boundary(selected, objects=None):
    """Return ``(logical_root, members)`` for one asset candidate.

    Imported files use the non-owning import-group metadata established at import
    time, so sibling meshes/rigs remain in one logical asset even when Blender's
    importer did not parent them under the same Empty. Ordinary/generated assets
    fall back to their complete parent hierarchy.
    """
    if selected is None:
        return None, ()

    group = _import_group(selected)
    universe = tuple(objects) if objects is not None else tuple(bpy.data.objects)
    # A registered component may have no import-group marker of its own.
    # Resolve its actual imported ancestor, then require verified membership.
    ancestor = selected
    while not group and getattr(ancestor, "parent", None) is not None:
        ancestor = ancestor.parent
        group = _import_group(ancestor)
    if group:
        members = tuple(obj for obj in universe if _import_group(obj) == group)
        if members:
            root = next(
                (obj for obj in members if bool(_metadata(obj, _IMPORT_ROOT_KEY, False))),
                None,
            )
            if root is None:
                roots = tuple(
                    obj for obj in members if getattr(obj, "parent", None) not in members
                )
                root = roots[0] if roots else selected
            components = _registered_import_components(root, members, universe, group)
            complete = tuple(dict.fromkeys((*members, *components)))
            if selected in complete:
                return root, complete
            # An unregistered or foreign child attached below an imported
            # asset is not permission to operate on that asset's boundary.
            return selected, tuple(_walk_hierarchy(selected))

    root = _hierarchy_root(selected)
    return root, tuple(_walk_hierarchy(root))


def asset_members(root, objects=None):
    """Return every Blender object in the logical asset boundary, including components."""
    _logical_root, members = asset_boundary(root, objects=objects)
    return members


def base_asset_members(root, objects=None):
    """Return base-asset objects while keeping first-class components in a separate scope."""
    return tuple(
        obj for obj in asset_members(root, objects=objects)
        if not _is_component_member(obj)
    )


def asset_meshes(root, objects=None):
    return tuple(
        obj for obj in base_asset_members(root, objects=objects)
        if getattr(obj, "type", None) == "MESH"
    )


def asset_rigs(root, objects=None):
    """Return unique base armatures, including modifier-referenced imported rigs.

    Component-owned armatures intentionally stay out of the base-rig set. A generated
    asset may legally contain a self-rigged component, and that must not make base
    animation validation look like the character suddenly has multiple rigs.
    """
    members = base_asset_members(root, objects=objects)
    rigs = {
        id(obj): obj
        for obj in members
        if getattr(obj, "type", None) == "ARMATURE" and not _is_component_member(obj)
    }
    for mesh in (obj for obj in members if getattr(obj, "type", None) == "MESH"):
        for modifier in tuple(getattr(mesh, "modifiers", ())):
            if getattr(modifier, "type", None) != "ARMATURE":
                continue
            rig = getattr(modifier, "object", None)
            if rig is not None and not _is_component_member(rig):
                rigs[id(rig)] = rig
    return tuple(rigs.values())


def _action_references(obj):
    """Collect unique animation Actions referenced by one Blender object.

    Blender's GLB importer can expose the same clip both as the active Action and as
    an NLA strip. Counting the active slot plus NLA tracks therefore over-reports
    clips after a round trip. Asset Assistant cares about distinct editable clips,
    so deduplicate by Action identity across both locations.
    """
    animation_data = getattr(obj, "animation_data", None)
    if animation_data is None:
        return ()
    actions = {}
    active = getattr(animation_data, "action", None)
    if active is not None:
        actions[_action_identity(active)] = active
    for track in tuple(getattr(animation_data, "nla_tracks", ())):
        for strip in tuple(getattr(track, "strips", ())):
            action = getattr(strip, "action", None)
            if action is not None:
                actions[_action_identity(action)] = action
    return tuple(actions.values())


def _action_identity(action):
    pointer = getattr(action, "as_pointer", None)
    return pointer() if callable(pointer) else id(action)


def animation_count_for_object(obj):
    return len(_action_references(obj))


def asset_animation_count(root, objects=None):
    logical_root, _ = asset_boundary(root, objects=objects)
    members = base_asset_members(logical_root, objects=objects)
    rigs = asset_rigs(logical_root, objects=objects)
    relevant = (*members, *(rig for rig in rigs if rig not in members))
    linked = {_action_identity(action) for obj in relevant for action in _action_references(obj)}
    if len(rigs) == 1 and _metadata(rigs[0], "asset_assistant_rig_id"):
        # Explicit same-rig clip records are ownership evidence even when an
        # inactive Action is not linked to an active slot or NLA strip.
        from .animation_lifecycle import managed_actions
        linked.update(_action_identity(action) for action in managed_actions(logical_root))
    return len(linked)


def logical_asset(root, objects=None):
    """Return one normalized base-asset view consumed by UI/workflow code.

    ``objects`` retains the complete boundary for ownership/traversal work, while
    ``meshes``, ``rigs``, and ``animation_count`` describe the base asset only.
    First-class components remain a separate concern and cannot create false
    multi-rig or extra-animation results for the character itself.
    """
    logical_root, members = asset_boundary(root, objects=objects)
    base_members = tuple(obj for obj in members if not _is_component_member(obj))
    meshes = tuple(obj for obj in base_members if getattr(obj, "type", None) == "MESH")
    rigs = asset_rigs(logical_root, objects=objects) if logical_root is not None else ()
    return {
        "root": logical_root,
        "objects": members,
        "base_objects": base_members,
        "meshes": meshes,
        "rigs": rigs,
        "animation_count": asset_animation_count(logical_root, objects=objects) if logical_root is not None else 0,
    }


__all__ = [
    "animation_count_for_object",
    "asset_animation_count",
    "asset_boundary",
    "asset_members",
    "asset_meshes",
    "asset_rigs",
    "base_asset_members",
    "logical_asset",
]
