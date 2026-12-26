# SPDX-License-Identifier: GPL-3.0-or-later
"""Alternating Avian steps solved against the canonical weighted surface."""
from dataclasses import dataclass
from functools import lru_cache
from math import cos, pi, radians, sin, sqrt

from ..animation.contact import ContactCycle
from ..animation.idle import RotationTrack, TranslationTrack
from ..animation.walk import WalkClip
from ..animation.weighted_contact import LimbSurface


@dataclass(frozen=True)
class ContactWalkClip(WalkClip):
    translations: tuple


def requested_stride(height, strength):
    """Reference forward travel per cycle, before the skeleton reach limit."""
    return height * .20 * (min(strength, 1.) + .4 * max(strength - 1., 0.))


def stance_offset(height, strength, ankle_ahead):
    """Set the walking foot beneath the hip rather than ahead at rest."""
    return -min(height * .026, max(ankle_ahead - height * .105, 0.)) * min(strength, 1.)


def body_travel(height, strength, phase):
    """Small fore/aft transfer over the supporting leg, not world root motion."""
    return height * .006 * min(strength, 1.) * sin(4 * pi * (phase - .075))


def contact_schedule(duration, strength, height, skeleton=None):
    """Requested stepping cycle, bounded by the supplied canonical limb reach.

    The geometric bound avoids straight-leg singularities. The weighted-surface
    solver still validates every target; this is not a fallback around failures.
    """
    # Lift saturates before the ankle folds into the shin; strength still
    # increases stride within the limb reach bound.
    stride = requested_stride(height, strength)
    lift = height * .035 * min(strength, 1.)
    # On reach-limited shapes, retain some usable increase past normal strength.
    reach_fraction = .9 + .05 * strength
    if skeleton is not None:
        bones = {b.name:b for b in skeleton.bones}
        for side, phase in (('left',0.),('right',.5)):
            upper, lower, foot = (bones[name+'.'+side] for name in ('leg.upper','leg.lower','foot'))
            # Planar YZ reach matches the contact solver's X-axis rotations.
            reach = .999 * sum(sqrt(sum((b.tail[i]-b.head[i])**2 for i in (1,2)))
                               for b in (upper,lower))
            ankle_ahead = foot.head[1] - upper.head[1]
            dy = ankle_ahead + stance_offset(height, strength, ankle_ahead)
            unit = ContactCycle(duration,1.,.65,lift,phase)
            for i in range(128):
                target = unit.target(i/128)
                dz = foot.head[2]-upper.head[2]+body_crouch(height,strength,i/128)+target.lift_cm+.02
                if abs(dz) >= reach:
                    raise ValueError('Avian contact height exceeds the available limb reach')
                bound = sqrt(reach*reach-dz*dz)
                relative = dy - body_travel(height, strength, i/128)
                # Avoid folding the ankle back into the shin on tall, short-legged birds.
                rear = max(-bound, min(.028 * height, .22 * ankle_ahead))
                forward = target.forward_cm
                if abs(forward) > 1e-12:
                    limit = ((bound-relative) if forward > 0 else (rear-relative))/forward
                    stride = min(stride, reach_fraction * limit)
        if stride <= 0:
            raise ValueError('Avian limb proportions leave no forward stride clearance')
    return {name: ContactCycle(duration,stride,.65,lift,phase)
            for name,phase in (('leg.left',0.),('leg.right',.5))}


def body_crouch(height, strength, phase):
    """Small two-step vertical response; authored timing, not a balance simulation.

    Compress during double support and rise during single support. Preserve the
    proven 4% maximum compression even when the artist increases step strength.
    """
    compression = .5 + .5*cos(4*pi*((phase % 1.)-.075))
    return height * min(strength,1.) * (.028 + .012*compression)


@lru_cache(maxsize=24)
def generate_contact_walk(duration, strength, parameters):
    from .avian import AvianProvider
    provider = AvianProvider()
    values = dict(parameters)
    mesh, anatomy = provider.mesh(values), provider.anatomy(values)
    weights = provider.skin_weights(mesh, values)[0]
    skeleton = provider.skeleton(values)
    bones = {bone.name: bone for bone in skeleton.bones}
    regions = {region.name: region for region in anatomy.regions}
    height = values['body_height_cm']
    crouch = body_crouch(height, strength, 0.)
    schedules = contact_schedule(duration, strength, height, skeleton)
    tracks = []
    samples = 128
    for chain in anatomy.chains:
        if chain.name not in schedules:
            continue
        surface = LimbSurface(mesh, weights, regions[chain.name],
                              tuple(bones[name] for name in chain.bones), crouch)
        seed = (.25, -.5)
        keys = [[] for _ in chain.bones]
        ankle_ahead = bones[chain.bones[-1]].head[1] - bones[chain.bones[0]].head[1]
        center = surface.neutral_y + stance_offset(height, strength, ankle_ahead)
        for i in range(samples):
            surface.crouch = body_crouch(height, strength, i / samples)
            target = schedules[chain.name].target(i / samples)
            seed = surface.solve(center + target.forward_cm - body_travel(height, strength, i / samples),
                                 target.lift_cm + .02, seed)
            for row, angle in zip(keys, seed + (-sum(seed),)):
                row.append((duration * i / samples, angle))
        for name, row in zip(chain.bones, keys):
            row.append((duration, row[0][1]))
            tracks.append(RotationTrack(name, (1., 0., 0.), tuple(row)))
    # Only the root moves the non-leg influences on the legs. Both components
    # of its translation are accounted for by the weighted contact solve.
    root_keys = tuple((duration*i/samples, (0.,body_travel(height,strength,i/samples),-body_crouch(height,strength,i/samples)))
                      for i in range(samples))
    root = TranslationTrack('root',root_keys+((duration,root_keys[0][1]),))
    from .avian_posture import folded_wing_tracks
    # A restrained two-step neck nod with head counter-rotation and tail lag.
    response = min(strength, 1.)
    for name, degrees, phase in (('neck',1.2,0.), ('head',-1.2,0.),
                                 ('tail.1',.8,pi/2), ('tail.2',1.2,pi/2)):
        keys = tuple((duration*i/samples, radians(degrees)*response*cos(4*pi*i/samples+phase))
                     for i in range(samples))
        tracks.append(RotationTrack(name,(1.,0.,0.),keys+((duration,keys[0][1]),)))
    return ContactWalkClip(duration, tuple(tracks) + folded_wing_tracks(duration), (root,))
