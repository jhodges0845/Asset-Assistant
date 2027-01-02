# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytic sagittal inverse kinematics for the forelimb."""
from math import sin, cos, pi, sqrt, atan2, acos

def norm(v):
    return sqrt(sum((x * x for x in v)))

def rot(y, a):
    c, s = (cos(a), sin(a))
    return (c * y[0] - s * y[1], s * y[0] + c * y[1])

def apply(T, v):
    a, y, z = T
    rr = rot((v[1], v[2]), a)
    return (v[0], rr[0] + y, rr[1] + z)

def about(rest, dst, a):
    y, z = rot(rest[1:], a)
    return (a, dst[1] - y, dst[2] - z)

def motion(mesh, forward, lift):
    S, G, E, F, T = mesh['sk']
    Fp = (F[0], F[1] + forward, F[2] + lift)
    axis = lambda a, b: atan2(b[2] - a[2], b[1] - a[1])
    dr = axis(S, Fp) - axis(S, F)
    sang = max(-pi / 30, min(pi / 30, 0.25 * dr))
    Ts = about(S, S, sang)
    G1 = apply(Ts, G)
    dy, dz = (Fp[1] - G1[1], Fp[2] - G1[2])
    d = sqrt(dy * dy + dz * dz)
    l1 = norm(tuple((b - a for a, b in zip(G, E))))
    l2 = norm(tuple((b - a for a, b in zip(E, F))))
    if not abs(l1 - l2) < d < l1 + l2:
        raise ValueError('unreachable carpus for original lengths')
    along = (d * d + l1 * l1 - l2 * l2) / (2 * d)
    off = sqrt(max(0, l1 * l1 - along * along))
    uy, uz = (dy / d, dz / d)
    eb = [(G1[0], G1[1] + along * uy + sg * off * -uz, G1[2] + along * uz + sg * off * uy) for sg in (-1, 1)]
    E1 = min(eb, key=lambda p: p[1])
    ua = axis(G1, E1) - axis(G, E)
    fa = axis(E1, Fp) - axis(E, F)
    return [(0, 0, 0), Ts, about(G, G1, ua), about(E, E1, fa), (0, forward, lift)]
