# SPDX-License-Identifier: GPL-3.0-or-later
"""Periodic authored body/guide interpolation paired with continuous analytical limb contacts."""
import math
import numpy as np
from . import rig as g
from .body import bell, about, forward_bias, swivel
from .guides import head_carriage, motion as fit_pose
from .rotations import quaternions

def periodic_slopes(t, y):
    n = np.roll(y, -1, axis=0)
    prv = np.roll(y, 1, axis=0)
    a = t - np.r_[t[-1] - 1, t[:-1]]
    b = np.r_[t[1:], 1] - t
    d0 = (y - prv) / a[:, None]
    d1 = (n - y) / b[:, None]
    w0 = (2 * b + a)[:, None]
    w1 = (b + 2 * a)[:, None]
    z = np.zeros_like(y)
    ok = d0 * d1 > 0
    np.divide(w0 + w1, np.divide(w0, d0, out=np.ones_like(d0), where=ok) + np.divide(w1, d1, out=np.ones_like(d1), where=ok), out=z, where=ok)
    return z

def qmat(q):
    q = q / np.linalg.norm(q)
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])

class BodyAndGuides:

    def evaluate(self, phase):
        p = phase % 1.0
        i = int(np.searchsorted(self.t, p, side='right') - 1)
        j = (i + 1) % len(self.t)
        h = self.t[j] + (1.0 if j == 0 else 0.0) - self.t[i]
        u = (p - self.t[i]) / h
        if not 0.0 <= u < 1.00000000000001:
            raise ValueError('Invalid canonical gallop geometry or pose.')
        y = (2 * u ** 3 - 3 * u * u + 1) * self.y[i] + (u ** 3 - 2 * u * u + u) * h * self.m[i] + (-2 * u ** 3 + 3 * u * u) * self.y[j] + (u ** 3 - u * u) * h * self.m[j]
        return y

    def motion(self, r, phase):
        p = phase % 1.0
        y = self.evaluate(p)
        I = r['I']
        body = {}
        for n, v in zip(self.body, y[:9].reshape(3, 3)):
            body[n] = g.trmat(v)
        B = body['trunk']
        Afore = body['rib_axis']
        Ahind = body['pelvis_axis']
        Q = np.repeat(B[None], len(r['names']), axis=0)
        for n in ('rib_axis', 'neck', 'head'):
            Q[I[n]] = Afore
        for n in ('pelvis_axis', 'tail.1', 'tail.2', 'tail.3'):
            Q[I[n]] = Ahind
        detail = {}
        for (role, side), a in r['limbs'].items():
            name = f'{role}.{side}'
            t = r['cycles'][name].target(p)
            fw = t.forward_cm + forward_bias(r, a)
            A = Afore if role == 'fore' else Ahind
            theta = math.atan2(A[2, 1], A[1, 1])
            F = np.array(a['mesh']['sk'][3])
            global_target = np.array([F[0], F[1] + fw, F[2] + t.lift_cm, 1.0])
            local = (np.linalg.inv(A) @ global_target)[:3]
            dy, dz = (local[1] - F[1], local[2] - F[2])
            tf = a['recipe'].motion(a['mesh'], float(dy), float(dz))
            T = [g.trmat(v) for v in tf]
            T[-1] = T[-1] @ about(F, -theta)
            if not np.max(abs((A @ T[-1])[:3, :3] - np.eye(3))) < 1e-12:
                raise ValueError('Invalid canonical gallop geometry or pose.')
            swivel(T, a, p)
            Q[a['indices'][:5]] = np.array([A @ v for v in T])
            detail[name] = dict(stance=t.in_stance, forward_cm=fw, world_lift_cm=t.lift_cm, local_forward_cm=float(dy), local_lift_cm=float(dz), axis_pitch_deg=math.degrees(theta))
        for k, h, v in zip(self.guide_ids, self.heads, y[9:].reshape(len(self.names), 7)):
            pos = v[:3]
            q = v[3:]
            if not np.linalg.norm(q) > 0.99:
                raise ValueError('quaternion normalization admissibility')
            rot = qmat(q)
            Q[k, :3, :3] = rot
            Q[k, :3, 3] = pos - rot @ h
        detail['head_carriage'] = head_carriage(r, Q, p)
        return (Q, detail, g.root_z(r['H'], p))

def profile(r):
    t = np.array(sorted(set((i / 128 for i in range(128))) | {0.08, 0.23, 0.31, 0.5, 0.58, 0.73, 0.81}))
    result = BodyAndGuides()
    result.names = [n for n in r['names'] if '.guide.' in n]
    result.guide_ids = [r['I'][n] for n in result.names]
    result.body = ('trunk', 'rib_axis', 'pelvis_axis')
    result.heads = np.array([r['sk'].bones[i].head for i in result.guide_ids])
    rows = []
    prior = None
    for p in t:
        Q, _, _ = fit_pose(r, float(p))
        values = []
        for n in result.body:
            M = Q[r['I'][n]]
            values.extend((math.atan2(M[2, 1], M[1, 1]), M[1, 3], M[2, 3]))
        G = Q[result.guide_ids]
        q = quaternions(G[:, :3, :3])
        q *= np.where(q[:, 3] < 0, -1.0, 1.0)[:, None] if prior is None else np.where(np.sum(q * prior, axis=1) < 0, -1.0, 1.0)[:, None]
        pos = np.einsum('bij,bj->bi', G[:, :3, :3], result.heads) + G[:, :3, 3]
        rows.append(np.r_[values, np.c_[pos, q].ravel()])
        prior = q
    result.t = t
    result.y = np.array(rows)
    result.m = periodic_slopes(t, result.y)
    if not np.isfinite(result.y).all() or not np.isfinite(result.m).all():
        raise ValueError('Nonfinite guide profile.')
    return result
