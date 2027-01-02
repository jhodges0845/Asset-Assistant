# SPDX-License-Identifier: GPL-3.0-or-later
"""Analytic sagittal inverse kinematics for the hindlimb."""
from math import sin, cos, pi, sqrt, atan2, acos

def norm(x):
    return sqrt(sum((t * t for t in x)))

def rot(y, a):
    c, s = (cos(a), sin(a))
    return (c * y[0] - s * y[1], s * y[0] + c * y[1])

def apply(T, v):
    a, y, z = T
    rr = rot(v[1:], a)
    return (v[0], rr[0] + y, rr[1] + z)

def about(rest, dst, a):
    y, z = rot(rest[1:], a)
    return (a, dst[1] - y, dst[2] - z)

def motion(m, forward, lift):
    G, E, B, F, T = m['sk']
    Fp = (F[0], F[1] + forward, F[2] + lift)
    axis = lambda a, b: atan2(b[2] - a[2], b[1] - a[1])
    dr = axis(G, Fp) - axis(G, F)
    h = max(-pi / 18, min(pi / 18, 0.5 * dr))
    dy, dz = rot((F[1] - B[1], F[2] - B[2]), h)
    Bp = (B[0], Fp[1] - dy, Fp[2] - dz)
    dy, dz = (Bp[1] - G[1], Bp[2] - G[2])
    d = sqrt(dy * dy + dz * dz)
    l1 = norm(tuple((b - a for a, b in zip(G, E))))
    l2 = norm(tuple((b - a for a, b in zip(E, B))))
    if not abs(l1 - l2) < d < l1 + l2:
        raise ValueError('unreachable native hock target')
    along = (d * d + l1 * l1 - l2 * l2) / (2 * d)
    off = sqrt(max(0, l1 * l1 - along * along))
    uy, uz = (dy / d, dz / d)
    cand = [(G[0], G[1] + along * uy + sg * off * -uz, G[2] + along * uz + sg * off * uy) for sg in (-1, 1)]
    Ep = max(cand, key=lambda q: q[1])
    fa = axis(G, Ep) - axis(G, E)
    ta = axis(Ep, Bp) - axis(E, B)
    return [(0, 0, 0), about(G, G, fa), about(E, Ep, ta), about(B, Bp, h), (0, forward, lift)]
