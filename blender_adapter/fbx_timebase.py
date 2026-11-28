# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, temporary FBX timebase staging; never edits source actions."""
from contextlib import contextmanager
from fractions import Fraction
from math import gcd, isfinite, floor, ceil


def timebase_scale(ranges, fps, max_scale=100):
    """Find a bounded integral sample grid, allowing Blender float32 noise."""
    scale = 1
    for start, end in ranges:
        for value in (start, end):
            if not isfinite(value):
                raise ValueError('FBX action bounds must be finite')
            rational = Fraction(float(value)).limit_denominator(max_scale)
            if abs(float(rational) - value) > 1e-4:
                raise ValueError('FBX fractional timing exceeds the supported sample grid')
            scale = scale * rational.denominator // gcd(scale, rational.denominator)
            if scale > max_scale or fps * scale > 32767:
                raise ValueError('FBX fractional timing requires excessive sampling')
    return scale


@contextmanager
def staged_timebase(scene, actions):
    """Yield copied actions and scale, restoring scene timing on every exit.

    Caller owns binding copies to objects/NLA and must unbind them before exit.
    Only plain keyed actions are supported: time-dependent modifiers must not
    silently change meaning under time scaling.
    """
    import bpy
    from .animation import action_curves
    actions = tuple(actions)
    scale = timebase_scale([tuple(a.frame_range) for a in actions], scene.render.fps)
    if scale == 1:
        yield actions, 1
        return
    for action in actions:
        slots = tuple(action.slots) if hasattr(action, 'slots') else (None,)
        for slot in slots:
            if any(mod.type != 'CYCLES' or mod.use_restricted_range
                   for curve in action_curves(action, slot) for mod in curve.modifiers):
                raise ValueError('Preserve action modifiers; fractional FBX staging needs plain keyed actions')
    previous = (scene.render.fps, scene.frame_start, scene.frame_end,
                scene.frame_current, scene.frame_subframe)
    copies = []
    try:
        for action in actions:
            copy = action.copy()
            copies.append(copy)
            slots = tuple(copy.slots) if hasattr(copy, 'slots') else (None,)
            for slot in slots:
                for curve in action_curves(copy, slot):
                    for key in curve.keyframe_points:
                        key.co.x *= scale
                        key.handle_left.x *= scale
                        key.handle_right.x *= scale
                    curve.update()
            if copy.use_frame_range:
                start, end = copy.frame_start * scale, copy.frame_end * scale
                copy.frame_end = end
                copy.frame_start = start
        scene.render.fps = previous[0] * scale
        scene.frame_start = floor(previous[1] * scale)
        scene.frame_end = ceil(previous[2] * scale)
        yield tuple(copies), scale
    finally:
        scene.render.fps, scene.frame_start, scene.frame_end = previous[:3]
        scene.frame_set(previous[3], subframe=previous[4])
        for copy in reversed(copies):
            bpy.data.actions.remove(copy)
