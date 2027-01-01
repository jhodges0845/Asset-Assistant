# SPDX-License-Identifier: GPL-3.0-or-later
"""Persist import-time NLA provenance; never infer it from track names alone."""
import json
from uuid import uuid4

_STASH = 'asset_assistant_gltf_import_stash'
_ACTION = 'asset_assistant_gltf_import_action'


def _scalar_state(value):
    # Capture every scalar RNA setting, including timing, blending and slots.
    # Selection/active flags are editor navigation, not animation arrangement.
    return {prop.identifier: getattr(value, prop.identifier)
            for prop in value.bl_rna.properties
            if prop.type in {'BOOLEAN', 'INT', 'FLOAT', 'STRING', 'ENUM'}
            and not getattr(prop, 'is_array', False) and prop.identifier not in {'select', 'active'}
            and isinstance(getattr(value, prop.identifier), (bool, int, float, str))}


def _snapshot(obj):
    data = obj.animation_data
    if data is None or not data.nla_tracks or data.drivers or data.use_tweak_mode:
        return None
    tracks = []
    for track in data.nla_tracks:
        if not track.mute or not track.lock or track.is_solo or len(track.strips) != 1:
            return None
        strip = track.strips[0]
        action = strip.action
        if action is None or strip.mute or not action.get(_ACTION):
            return None
        if strip.modifiers or strip.fcurves:
            return None
        tracks.append({'track': _scalar_state(track), 'strip': _scalar_state(strip),
                       'action': [action.name, action.get(_ACTION)],
                       'range': list(action.frame_range)})
    if data.action is not None and not any(
        strip.action == data.action and strip.action_slot == data.action_slot
        for track in data.nla_tracks for strip in track.strips
    ):
        return None
    settings = {key: getattr(data, key) for key in
                ('use_nla', 'action_blend_type', 'action_extrapolation', 'action_influence')}
    return json.dumps({'version': 1, 'tracks': tracks, 'settings': settings}, sort_keys=True)


def record_import_stashes(objects, new_actions):
    """Called only after successful glTF import, on newly created data."""
    for action in new_actions:
        action[_ACTION] = uuid4().hex
    for obj in objects:
        snapshot = _snapshot(obj)
        if snapshot is not None:
            obj[_STASH] = snapshot


def has_unchanged_import_stash(obj):
    """Fail closed after edits, missing provenance or unsupported arrangements."""
    stored = obj.get(_STASH)
    return isinstance(stored, str) and stored == _snapshot(obj)


def has_import_stash_record(obj):
    return _STASH in obj


def verified_two_owner_bindings(root, rig, library, action=None):
    """Resolve only two actual owners from unchanged importer-created stashes.

    Both the base armature and one imported EMPTY ancestor must have exact
    registered Action/slot references from their original glTF NLA stashes.
    Never infer ownership from an Action or object name alone.
    """
    from .asset_structure import base_asset_members
    from .animation import action_curves
    from .animation_lifecycle import _assigned_objects
    from math import isfinite

    def stash_slots(obj):
        if not has_unchanged_import_stash(obj) or obj.constraints:
            return None
        data = obj.animation_data
        result = {}
        for track in data.nla_tracks:
            strip = track.strips[0]
            clip, slot = strip.action, strip.action_slot
            if (clip not in library or clip in result or slot is None
                    or slot not in tuple(clip.slots) or slot.target_id_type != 'OBJECT'):
                return None
            result[clip] = slot
        return result if set(result) == set(library) else None

    rig_slots = stash_slots(rig)
    if rig_slots is None or any(b.constraints for b in rig.pose.bones):
        return None
    members = set(base_asset_members(root))
    ancestors = []
    ancestor = rig.parent
    while ancestor is not None and ancestor in members:
        if ancestor.type == 'EMPTY':
            slots = stash_slots(ancestor)
            if slots is not None:
                ancestors.append((ancestor, slots))
        ancestor = ancestor.parent
    if len(ancestors) != 1:
        return None
    owner, owner_slots = ancestors[0]
    channels = {'location': 3, 'scale': 3, 'rotation_euler': 3,
                'rotation_quaternion': 4, 'rotation_axis_angle': 4}
    bone_paths = {bone.path_from_id(channel): width for bone in rig.pose.bones
                  for channel, width in channels.items()}
    allowed_rig = dict(channels, **bone_paths)
    for clip in library:
        expected = ((rig, rig_slots[clip], allowed_rig), (owner, owner_slots[clip], channels))
        if (len(clip.slots) != 2 or rig_slots[clip] == owner_slots[clip]
                or set(_assigned_objects(clip)) != {rig, owner}):
            return None
        for obj, slot, allowed in expected:
            if set(slot.users()) - {obj}:
                return None
            curves = action_curves(clip, slot)
            if not curves or (obj == rig and not any(c.data_path in bone_paths for c in curves)):
                return None
            keys = [(c.data_path, c.array_index) for c in curves]
            if len(keys) != len(set(keys)) or any(
                    c.data_path not in allowed or not 0 <= c.array_index < allowed[c.data_path]
                    or not len(c.keyframe_points) or c.modifiers
                    or any(not isfinite(v) for k in c.keyframe_points
                           for point in (k.co, k.handle_left, k.handle_right) for v in point)
                    for c in curves):
                return None
    selected = action if action is not None else rig.animation_data.action or library[0]
    if selected not in rig_slots:
        return None
    return ((rig, rig_slots[selected].identifier), (owner, owner_slots[selected].identifier))
