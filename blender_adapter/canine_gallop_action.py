# SPDX-License-Identifier: GPL-3.0-or-later
"""Managed in-place gallop for one freshly generated revised canine rig."""
from math import ceil, isfinite
from .animation import (
    _GENERATED, _GENERATED_RIG, _RIG_ID, _GENERATED_CLIP, _EXPORT_NAME, _STRENGTH,
    _rig, generated_action, validate_clip_destination,
)
from .animation_records import persist_generated_animation
from .canine_identity import asset_recipe_identity, bind_new_action_to_recipe


def generate_run(root, scene, provider, duration, strength):
    """Create a separate Action; never convert another action or migrate an old rig."""
    import bpy
    import numpy as np
    from .modification import inspect_generated_asset
    from .canine_gallop_curves import write_detached, convert_graph
    from .workflow import _saved_values

    if asset_recipe_identity(root) != 'canine/18/rig-18' or provider.key != 'quadruped_v18_preview':
        raise ValueError('Generate a new revised quadruped before creating this gallop.')
    if (duration is not None and (not isfinite(duration) or abs(duration-.55) > 1e-6)
            or not isfinite(strength) or abs(strength-1.) > 1e-6):
        raise ValueError('This gallop is qualified only at its original 0.55-second timing and strength.')
    if generated_action(root, 'Run') is not None:
        raise ValueError('Run already exists: select it to preserve its authored keys.')
    validate_clip_destination(root)
    rig = _rig(root)
    snapshot = inspect_generated_asset(root)
    if not (snapshot.owns_geometry and snapshot.owns_rig) or rig.animation_data is not None:
        raise ValueError('This Run requires original mesh, skin, rig and rest pose. Existing work was preserved.')
    values = _saved_values(provider, root)
    fps = scene.render.fps / scene.render.fps_base
    start = scene.frame_start
    scale = float(root['coordinate_scale'])
    if not (isfinite(fps) and 1 <= fps <= 240 and isfinite(scale) and scale > 0):
        raise ValueError('Unsupported frame rate or scene scale.')
    names, basis, connected, frames, control = provider.run(.55, 1., values=values).channels(start, fps)
    bones = [rig.data.bones[n] for n in names]
    if not np.array_equal([i for i, b in enumerate(bones) if b.use_connect], connected):
        raise ValueError('Connected-bone topology differs from the source rig.')
    native = np.array([np.asarray(b.matrix_local, dtype=float) for b in bones])
    times, mapped = convert_graph(names, basis, native, frames, control, connected, scale)
    previous_modes = {b.name: b.rotation_mode for b in rig.pose.bones}
    previous_position = rig.data.pose_position
    previous_basis = {b.name: b.matrix_basis.copy() for b in rig.pose.bones}
    action = None
    try:
        action, slot = write_detached(bpy, rig, names, times, mapped, rig.name + '.Run')
        action[_GENERATED] = True
        action[_GENERATED_RIG] = rig.name
        action[_RIG_ID] = rig[_RIG_ID]
        action[_GENERATED_CLIP] = action[_EXPORT_NAME] = 'Run'
        action[_STRENGTH] = 1.
        bind_new_action_to_recipe(root, action)
        end = start + .55 * fps
        persist_generated_animation(root, action, display_name='Run', export_name='Run',
                                    frame_start=start, frame_end=end, fps=fps,
                                    provider_key=provider.key, capability='run')
        for bone in rig.pose.bones:
            bone.rotation_mode = 'QUATERNION'
        data = rig.animation_data_create()
        data.action = action
        data.action_slot = slot
        action.use_fake_user = True
        rig.data.pose_position = 'POSE'
        scene.frame_set(scene.frame_current, subframe=scene.frame_subframe)
        return action, max(start, ceil(end) - 1)
    except Exception:
        # Only an untouched, unanimated rig is accepted, and only a newly
        # allocated Action is rollback-owned. Existing artist work is never removed.
        if action is not None:
            rig.animation_data_clear()
            for name, mode in previous_modes.items():
                rig.pose.bones[name].rotation_mode = mode
                rig.pose.bones[name].matrix_basis = previous_basis[name]
            rig.data.pose_position = previous_position
            bpy.data.actions.remove(action)
        raise
