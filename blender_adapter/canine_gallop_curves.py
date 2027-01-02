# SPDX-License-Identifier: GPL-3.0-or-later
"""Convert source rest axes into native roll bases and author an editable detached Action."""
import numpy as np

def convert_graph(names, rest_source, rest_native, frames, controls, connected, scale=0.01):
    B = np.asarray(rest_source, dtype=float)
    C = np.asarray(rest_native, dtype=float)
    f = np.asarray(frames, dtype='f4')
    y = np.asarray(controls, dtype='f4')
    n = len(names)
    s = len(f)
    N = 52
    if n != N or len(set(names)) != N or (not all((isinstance(x, str) and x.isascii() and x for x in names))):
        raise ValueError('bone schema')
    if not np.isfinite(scale) or scale <= 0 or (not 1 < s < 2000) or (B.shape != (n, 4, 4)) or (C.shape != B.shape) or (f.shape != (s, 4)) or (y.shape != (s, 4, n, 7)):
        raise ValueError('data dimensions')
    if not all((np.isfinite(a).all() for a in (B, C, f, y))):
        raise ValueError('nonfinite data')
    if not np.array_equal(f[:-1, 3], f[1:, 0]) or np.any(np.diff(f, axis=1) <= 0) or (not np.array_equal(y[:-1, 3], y[1:, 0])) or (not np.array_equal(y[-1, 3], y[0, 0])):
        raise ValueError('handle/time continuity or loop')
    for mat in (B, C):
        R = mat[:, :3, :3]
        if abs(R.transpose(0, 2, 1) @ R - np.eye(3)).max() > 2e-06 or np.max(abs(np.linalg.det(R) - 1.0)) > 2e-06 or np.max(abs(mat[:, 3, :] - [0, 0, 0, 1])) > 1e-07:
            raise ValueError('nonrigid basis')
    if abs(B[:, :3, 3] * scale - C[:, :3, 3]).max() > 1e-05:
        raise ValueError('rest position mismatch')
    if abs(B[:, :3, 1] - C[:, :3, 1]).max() > 2e-06:
        raise ValueError('rest direction mismatch')
    con = np.asarray(connected)
    if con.ndim != 1 or con.dtype.kind not in 'iu' or np.any(con < 0) or np.any(con >= n) or (len(np.unique(con)) != len(con)):
        raise ValueError('connected schema')
    if np.any(abs(y[:, :, con, :3]) > 2e-08):
        raise ValueError('connected child translation')
    if abs(np.linalg.norm(y[:, [0, 3], :, 3:], axis=-1) - 1.0).max() > 2e-06:
        raise ValueError('nonunit quaternion')
    if (y[:, 0, :, 3:] * y[:, 3, :, 3:]).sum(-1).min() <= 0:
        raise ValueError('non-shortest quaternion graph')
    H = C[:, :3, :3].transpose(0, 2, 1) @ B[:, :3, :3]
    o = np.empty_like(y)
    o[:, :, :, :3] = np.einsum('nij,sanj->sani', H, y[:, :, :, :3]) * (scale / 0.01)
    o[:, :, :, 3] = y[:, :, :, 6]
    o[:, :, :, 4:] = np.einsum('nij,sanj->sani', H, y[:, :, :, 3:6])
    if not np.array_equal(o[:-1, 3], o[1:, 0]) or not np.array_equal(o[-1, 3], o[0, 0]):
        raise ValueError('cast broke joins')
    return (f, o)

def curve_points(F, Y):
    if Y.ndim != 2 or Y.shape != F.shape:
        raise ValueError('bad channel')
    co = np.stack([np.r_[F[:, 0], F[-1, -1]], np.r_[Y[:, 0], Y[-1, -1]]], axis=1).astype('f4')
    left = np.stack([F[:, 2], Y[:, 2]], axis=1)
    right = np.stack([F[:, 1], Y[:, 1]], axis=1)
    left = np.vstack((co[0] + (left[-1] - co[-1]), left)).astype('f4')
    right = np.vstack((right, co[-1] + (right[0] - co[0]))).astype('f4')
    return (co, left, right)

def write_detached(bpy, rig, names, frames, controls, action_name):
    from bpy_extras.anim_utils import action_ensure_channelbag_for_slot
    if not isinstance(action_name, str) or not action_name or bpy.data.actions.get(action_name) is not None:
        raise ValueError('A new, unused action name is required.')
    if set(names) != {p.name for p in rig.pose.bones} or len(names) != 52 or rig.type != 'ARMATURE':
        raise ValueError('wrong rig')
    if rig.animation_data is not None or any((b.constraints for b in rig.pose.bones)):
        raise ValueError('unowned or animated rig')
    action = bpy.data.actions.new(action_name)
    try:
        slot = action.slots.new('OBJECT', rig.name)
        curves = action_ensure_channelbag_for_slot(action, slot).fcurves
        for j, name in enumerate(names):
            bone = rig.pose.bones[name]
            for i, prop in enumerate(['location'] * 3 + ['rotation_quaternion'] * 4):
                cc = curves.new(bone.path_from_id(prop), index=i if i < 3 else i - 3, group_name=name)
                k = cc.keyframe_points
                co, left, right = curve_points(frames, controls[:, :, j, i])
                k.add(len(co))
                for p in k:
                    p.interpolation = 'BEZIER'
                    p.handle_left_type = 'FREE'
                    p.handle_right_type = 'FREE'
                for field, v in [('co', co), ('handle_left', left), ('handle_right', right)]:
                    k.foreach_set(field, v.ravel())
                k.sort()
                k.handles_recalc()
                if len(k) != len(co):
                    raise ValueError('key loss')
                for field, v in [('co', co), ('handle_left', left), ('handle_right', right)]:
                    check = np.empty(v.size, dtype='f4')
                    k.foreach_get(field, check)
                    if not np.array_equal(v.ravel(), check):
                        raise ValueError('native control point mismatch: ' + field)
                cc.modifiers.new('CYCLES')
        if len(curves) != 7 * len(names):
            raise ValueError('incomplete channel inventory')
        return (action, slot)
    except BaseException:
        if action.users == 0:
            bpy.data.actions.remove(action)
        raise
