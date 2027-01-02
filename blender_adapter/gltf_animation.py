# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve Blender linear quaternion motion in temporary glTF export Actions."""
from math import acos, ceil, isfinite
from struct import pack, unpack
from mathutils import Quaternion


def finish_generated_curve(curve, *, exact_run):
    """Sort and refresh without merging distinct Human Run contact keys."""
    if not exact_run:
        curve.update()
        return
    points = curve.keyframe_points
    points.sort()
    previous = float("-inf")
    for point in points:
        frame, value = point.co
        if not (isfinite(frame) and isfinite(value) and frame > previous):
            raise ValueError("Generated Run contains nonfinite or indistinguishable keys.")
        previous = frame
    points.handles_recalc()


def _append_exact_samples(ordered, samples):
    """Bulk append: FAST insertion can overwrite a nearby authored knot."""
    if not samples:
        return
    for index, curve in enumerate(ordered):
        points = curve.keyframe_points
        before = len(points)
        points.add(len(samples))
        for offset, (frame, values) in enumerate(samples):
            point = points[before + offset]
            point.co = (frame, values[index])
            point.interpolation = 'LINEAR'
        finish_generated_curve(curve, exact_run=True)


def densify_linear_quaternions(curves, *, exact_run=False):
    """Bound spherical interpolation differences without editing source Actions.

    Call only on temporary export copies. Blender interpolates quaternion
    components; glTF interpolates rotations. Subdivide large linear rotations
    into at most .005-radian arcs, evaluating the original component curves.
    Other interpolation and modifier types are left untouched.
    """
    groups = {}
    for curve in curves:
        if curve.data_path.endswith('rotation_quaternion'):
            groups.setdefault(curve.data_path, {})[curve.array_index] = curve
    for group in groups.values():
        if set(group) != {0, 1, 2, 3}:
            continue
        ordered = [group[index] for index in range(4)]
        if any(key.interpolation != 'LINEAR' for curve in ordered for key in curve.keyframe_points):
            continue
        if any(modifier.type != 'CYCLES' for curve in ordered for modifier in curve.modifiers):
            continue
        times = sorted({float(key.co.x) for curve in ordered for key in curve.keyframe_points})
        samples = []
        for start, end in zip(times, times[1:]):
            left = Quaternion(tuple(curve.evaluate(start) for curve in ordered)).normalized()
            right = Quaternion(tuple(curve.evaluate(end) for curve in ordered)).normalized()
            # Use the signed dot: opposite quaternion signs traverse a different
            # component path and must not be treated as an identical rotation.
            angle = 2 * acos(max(-1., min(1., left.dot(right))))
            steps = max(1, ceil(angle / .005))
            previous = start
            for step in range(1, steps):
                frame = start + (end-start) * step / steps
                if exact_run:
                    frame = unpack('<f', pack('<f', frame))[0]
                    if not previous < frame < end:
                        raise ValueError("Generated Run subdivision exceeds Blender frame precision.")
                    previous = frame
                samples.append((frame, tuple(curve.evaluate(frame) for curve in ordered)))
        if exact_run:
            _append_exact_samples(ordered, samples)
            continue
        for frame, values in samples:
            for index, curve in enumerate(ordered):
                key = curve.keyframe_points.insert(frame, values[index], options={'FAST'})
                key.interpolation = 'LINEAR'
        for curve in ordered:
            curve.update()
