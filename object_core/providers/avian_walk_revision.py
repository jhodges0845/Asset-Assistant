# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned Avian Walk refinement for the two qualified profile tuples.

The legacy provider stays unchanged. A new generated Action can explicitly
identify the revised gait; missing revision metadata remains the original law.
No prepared-grid trust or runtime authorization is implied by this module.
"""
from dataclasses import replace
from functools import lru_cache
from math import isfinite
from struct import pack, unpack

from ..animation.weighted_contact import LimbSurface
from .avian_animation import generate_avian_walk
from .avian_gait import body_crouch, body_travel, contact_schedule, stance_offset

AVIAN_WALK_REVISION_PROPERTY = "asset_assistant_avian_walk_revision"
AVIAN_WALK_V2 = "avian-walk-v2-swing-055"
_DIMENSION_KEYS = ("body_length_cm", "body_width_cm", "body_height_cm",
                   "wingspan_cm", "tail_length_cm")
_V2_DIMENSIONS = ((42, 16, 20, 90, 22), (42, 14, 18, 90, 22))
_V2_DURATIONS = (1.2, unpack("<f", pack("<f", 1.2))[0])
_KNOTS = 128


def supports_revised_avian_walk(duration, strength, values):
    """Only the exact previously qualified controls choose the revised law."""
    return (type(duration) is float and duration in _V2_DURATIONS
            and type(strength) in (int, float) and strength == 1.
            and isinstance(values, dict) and set(values) == set(_DIMENSION_KEYS)
            and all(type(values[key]) in (int, float) for key in _DIMENSION_KEYS)
            and tuple(values[key] for key in _DIMENSION_KEYS) in _V2_DIMENSIONS)


def supports_prepared_v2_default_walk(duration, strength, values):
    """Explicit prepared V2 is qualified for the default profile only."""
    return (supports_revised_avian_walk(duration, strength, values)
            and tuple(values[key] for key in _DIMENSION_KEYS) == _V2_DIMENSIONS[0])


def _determinant(surface, angles):
    y, z = surface.measure(angles)
    eps = 1e-5
    a, c = surface.measure((angles[0] + eps, angles[1]))
    b, d = surface.measure((angles[0], angles[1] + eps))
    return ((a-y)*(d-z)-(b-y)*(c-z))/(eps*eps)


@lru_cache(maxsize=8)
def _generate_v2(duration, parameters):
    from .avian import AvianProvider
    provider = AvianProvider()
    values = dict(parameters)
    strength = 1.
    baseline = generate_avian_walk(duration, strength, values)
    mesh, anatomy = provider.mesh(values), provider.anatomy(values)
    weights, = provider.skin_weights(mesh, values)
    skeleton = provider.skeleton(values)
    bones = {bone.name: bone for bone in skeleton.bones}
    regions = {region.name: region for region in anatomy.regions}
    height = values["body_height_cm"]
    schedules = contact_schedule(duration, strength, height, skeleton)
    original = {track.bone: track for track in baseline.tracks}
    revised = {}
    for chain in anatomy.chains:
        if chain.name not in schedules:
            continue
        old = schedules[chain.name]
        new = replace(old, swing_height_cm=height*.055)
        surface = LimbSurface(mesh, weights, regions[chain.name],
                              tuple(bones[name] for name in chain.bones),
                              body_crouch(height,strength,0.))
        ankle_ahead = bones[chain.bones[-1]].head[1]-bones[chain.bones[0]].head[1]
        center = surface.neutral_y+stance_offset(height,strength,ankle_ahead)
        tracks = [original[name] for name in chain.bones]
        if any(len(t.keys) != _KNOTS+1 for t in tracks):
            raise ValueError("Revised Avian Walk requires exact original key grid")
        rows = [[] for _ in tracks]
        changed = 0
        for i in range(_KNOTS):
            phase = i/_KNOTS
            a, b = old.target(phase), new.target(phase)
            if (a.in_stance,a.forward_cm) != (b.in_stance,b.forward_cm):
                raise ValueError("Revised Avian Walk changed the original contact schedule")
            if a.in_stance or a.lift_cm == 0.:
                if b.lift_cm != 0.:
                    raise ValueError("Revised Avian Walk changed contact endpoints")
                for row, track in zip(rows,tracks):
                    row.append(track.keys[i])
                continue
            surface.crouch = body_crouch(height,strength,phase)
            target_y = center+b.forward_cm-body_travel(height,strength,phase)
            target_z = b.lift_cm+.02
            seed = tuple(t.keys[i][1] for t in tracks[:2])
            angles = surface.solve(target_y,target_z,seed)
            det_old, det_new = _determinant(surface,seed), _determinant(surface,angles)
            if (not all(isfinite(d) and abs(d)>=1e-9 for d in (det_old,det_new))
                    or det_old*det_new<=0.):
                raise ValueError("Revised Avian Walk changed contact branch")
            y,z = surface.measure(angles)
            if max(abs(y-target_y),abs(z-target_z))>=1e-6:
                raise ValueError("Revised Avian Walk contact residual exceeded")
            angles += (-sum(angles),)
            if not all(isfinite(a) and abs(a)<=2.6 for a in angles):
                raise ValueError("Revised Avian Walk joint angle exceeded")
            for row,track,angle in zip(rows,tracks,angles):
                row.append((track.keys[i][0],angle))
            changed += 1
        if changed!=44:
            raise ValueError("Unexpected revised Avian Walk swing key count")
        for track,row in zip(tracks,rows):
            row.append(track.keys[-1])
            if row[0]!=track.keys[0] or row[0][1]!=row[-1][1]:
                raise ValueError("Revised Avian Walk changed original loop seam")
            revised[track.bone] = replace(track, keys=tuple(row))
    if len(revised)!=6:
        raise ValueError("Unexpected revised Avian Walk leg track inventory")
    return replace(baseline,tracks=tuple(revised.get(t.bone,t) for t in baseline.tracks))


def generate_versioned_avian_walk(duration, strength, values, revision=None):
    """Absent revision reconstructs old source exactly; never fall back on v2."""
    if revision is None:
        return generate_avian_walk(duration,strength,values)
    if type(revision) is not str or revision != AVIAN_WALK_V2:
        raise ValueError("Unsupported generated Avian Walk revision")
    if not supports_revised_avian_walk(duration,strength,values):
        raise ValueError("Revised Avian Walk requires its exact profile and controls")
    return _generate_v2(duration,tuple(sorted(values.items())))
