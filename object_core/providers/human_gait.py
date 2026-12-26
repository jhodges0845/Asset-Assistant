# SPDX-License-Identifier: GPL-3.0-or-later
"""Human contact motion solved against the canonical weighted leg surface."""
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, cos, pi, radians
from ..animation.contact import ContactCycle
from ..animation.idle import IdleClip, RotationTrack, TranslationTrack
from ..animation.walk import WalkClip, generate_walk
from ..animation.run import generate_run
from ..animation.weighted_contact import LimbSurface


@dataclass(frozen=True)
class HumanIdleClip(IdleClip):
    translations: tuple


@dataclass(frozen=True)
class HumanContactClip(WalkClip):
    translations: tuple


def body_crouch(height, strength, running, phase):
    response = min(strength, 1.)
    oscillation = .5 + .5*cos(4*pi*phase)
    if running:
        # Running compresses after touchdown and extends again before liftoff.
        # Flight does not inherit the Walk compression curve or foot targets.
        half = phase % .5
        points = ((0., .015), (.16, .044), (.36, .014), (.43, .009), (.5, .015))
        for (a, lo), (b, hi) in zip(points, points[1:]):
            if half <= b:
                u = (half-a)/(b-a)
                compression = lo + (hi-lo)*u*u*(3.-2.*u)
                break
        exaggerated = max(0., strength-1.)
        old = .045 + .008*oscillation
        return height * response * (compression + exaggerated*(old-compression))
    # Twice per stride: accept weight after contact, then rise over the
    # supporting leg. The floor-contact solver still owns the feet.
    half = phase % .5
    points = ((0., .008), (.12, .012), (.31, .0035), (.5, .008))
    for (a, lo), (b, hi) in zip(points, points[1:]):
        if half <= b:
            u = (half-a)/(b-a)
            low_walk = lo + (hi-lo)*u*u*(3.-2.*u)
            break
    # Preserve reach progressively in exaggerated, long-step tuning.
    exaggerated = max(0., strength-1.)
    return height * response * (low_walk + exaggerated*(.020+.008*oscillation-low_walk))


def contact_schedule(duration, strength, height, running=False):
    # Raising the pelvis alone would flatten early swing into a shuffle.
    # Preserve swing flexion at ordinary strength; keep extended tuning intact.
    lift = .05 if running else .025 + .018 * (1.-max(0., strength-1.))
    return {side: ContactCycle(duration, height*(.30 if running else .22)*strength,
                              .36 if running else .65,
                              height*lift*min(strength,1.), phase)
            for side,phase in (('left',0.),('right',.5))}


def upper_body_tracks(duration, strength, running, samples):
    """Smooth alternating arm motion, with upper-body movement only.

    Root/pelvic rotation remains excluded from the planar contact solver.
    Positive arm X rotates its downward rest direction forward (+Y);
    a negative torso X leans its upward rest direction forward.
    """
    response = min(strength, 1.)
    def track(bone, axis, degrees):
        values = tuple((duration*i/samples, radians(degrees(i/samples)*response))
                       for i in range(samples))
        return RotationTrack(bone,axis,values+((duration,values[0][1]),))

    tracks = []
    for side, sign in (('left', -1.), ('right', 1.)):
        tracks.append(track('upper_arm.'+side, (1.,0.,0.),
                            lambda p: sign*(34. if running else 18.)*cos(2*pi*p)))
        tracks.append(track('forearm.'+side, (1.,0.,0.),
                            lambda p: (46. if running else 12.)
                            + sign*(8. if running else 4.)*cos(2*pi*p)))
    if running:
        tracks.append(track('torso',(1.,0.,0.),lambda p: -7.-cos(4*pi*p)))
    else:
        tracks.append(track('torso',(0.,0.,1.),lambda p: -3.*cos(2*pi*p)))
    return tracks


@lru_cache(maxsize=24)
def generate_contact_motion(duration, strength, running, parameters, recipe_version):
    # Existing generators remain the single settings-validation boundary.
    # Anatomy-specific contact replaces their leg tracks.
    generator = generate_run if running else generate_walk
    generator(duration, strength)
    from .human import HumanProvider, _human_anatomy
    provider = HumanProvider()
    values = dict(parameters)
    anatomy = _human_anatomy(**values)
    if anatomy.recipe_version != recipe_version:
        raise ValueError('Human gait recipe identity mismatch')
    mesh = provider.mesh(values)
    weights = provider.skin_weights(mesh, values)[0]
    bones = {b.name:b for b in provider.skeleton(values).bones}
    regions = {r.name:r for r in anatomy.regions}
    height = values['height_cm']
    schedules = contact_schedule(duration, strength, height, running)
    samples = 128 * ceil(max(1.,strength))
    tracks = upper_body_tracks(duration, strength, running, samples)
    # Include liftoff explicitly so interpolation never spans a stance/swing boundary.
    phases = sorted({i/samples for i in range(samples)} |
                    {(c.touchdown_phase+c.duty_factor)%1. for c in schedules.values()})
    for side in ('left','right'):
        names = tuple(name+'.'+side for name in ('upper_leg','lower_leg','foot'))
        surface = LimbSurface(mesh, weights, regions['leg.'+side],
                              tuple(bones[n] for n in names), 0.)
        seed = (.3,-.6)
        keys = [[] for _ in names]
        for phase in phases:
            surface.crouch = body_crouch(height,strength,running,phase)
            target = schedules[side].target(phase)
            seed = surface.solve(surface.neutral_y+target.forward_cm, target.lift_cm+.02, seed)
            if seed[1] > 1e-7:
                raise ValueError('Human contact solver reversed knee flexion')
            for row,angle in zip(keys,seed+(-sum(seed),)):
                row.append((duration*phase,angle))
        for name,row in zip(names,keys):
            tracks.append(RotationTrack(name,(1.,0.,0.),tuple(row)+((duration,row[0][1]),)))
    roots = tuple((duration*i/samples,(0.,0.,-body_crouch(height,strength,running,i/samples)))
                  for i in range(samples))
    return HumanContactClip(duration,tuple(tracks),
                            (TranslationTrack('root',roots+((duration,roots[0][1]),)),))
