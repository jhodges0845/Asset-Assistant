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


def restore_fbx_playback_rate(filepath, fps):
    """Keep sampling density separate from the file's declared playback rate.

    Patch only the two fixed-width GlobalSettings values written by Blender.
    Animation timestamps, compressed arrays, offsets and every other byte stay
    untouched. Validate both locations before replacing the output atomically.
    """
    import os
    from pathlib import Path
    import struct
    import tempfile

    if not isfinite(fps) or fps <= 0:
        raise ValueError('FBX playback rate must be positive and finite')
    path = Path(filepath)
    payload = bytearray(path.read_bytes())
    magic = b'Kaydara FBX Binary  \x00\x1a\x00'
    if payload[:23] != magic or len(payload) < 27:
        raise ValueError('Expected Blender binary FBX output')
    version = struct.unpack_from('<I', payload, 23)[0]
    if version not in (7400, 7500):
        raise ValueError('Unsupported binary FBX version')
    header = struct.Struct('<QQQB' if version >= 7500 else '<IIIB')

    def elements(start, limit):
        while start + header.size <= limit:
            end, count, size, name_size = header.unpack_from(payload, start)
            if end == 0:
                return
            prop_start = start + header.size + name_size
            prop_end = prop_start + size
            if not (prop_start <= prop_end <= end <= limit and end > start):
                raise ValueError('Invalid FBX element bounds')
            name = bytes(payload[start + header.size:prop_start])
            yield name, count, prop_start, prop_end, end
            start = end

    def child(parent, name):
        found = [item for item in elements(*parent) if item[0] == name]
        if len(found) != 1:
            raise ValueError('Missing or ambiguous FBX timing settings')
        return found[0]

    global_settings = child((27, len(payload)), b'GlobalSettings')
    properties = child((global_settings[3], global_settings[4]), b'Properties70')
    locations = {}
    for name, count, start, end, _ in elements(properties[3], properties[4]):
        if name != b'P':
            continue
        fields = []
        cursor = start
        for _ in range(4):
            if cursor + 5 > end or payload[cursor] != ord('S'):
                raise ValueError('Unexpected FBX property layout')
            size = struct.unpack_from('<I', payload, cursor + 1)[0]
            cursor += 5
            if cursor + size > end:
                raise ValueError('Invalid FBX property string')
            fields.append(bytes(payload[cursor:cursor + size]))
            cursor += size
        key = fields[0]
        if key not in (b'TimeMode', b'CustomFrameRate'):
            continue
        kind, fmt, value = ('I', '<i', 14) if key == b'TimeMode' else ('D', '<d', fps)
        if key in locations or count != 5 or cursor + 1 + struct.calcsize(fmt) != end or payload[cursor] != ord(kind):
            raise ValueError('Unexpected FBX timing property')
        locations[key] = (cursor + 1, fmt, value)
    if len(locations) != 2:
        raise ValueError('Missing FBX playback rate properties')
    for offset, fmt, value in locations.values():
        struct.pack_into(fmt, payload, offset, value)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
