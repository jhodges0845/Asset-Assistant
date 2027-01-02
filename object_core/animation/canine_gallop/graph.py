# SPDX-License-Identifier: GPL-3.0-or-later
"""Construct adaptive float32 editable cubic channels from freshly generated geometry."""
import numpy as np
from functools import lru_cache
from .profile import profile
from . import rig as g
from .rig import make_rig as rig
from .rotations import matrices, quaternions

class PhaseContext:

    def __init__(self, preset, frame_start, length):
        self.start = frame_start
        self.length = length
        self.r = r = rig(preset)
        self.h = profile(r)
        self.n = len(r['names'])
        self.B = np.repeat(np.eye(4)[None], self.n, axis=0)
        self.par = []
        self.conn = np.array([i for i, b in enumerate(r['sk'].bones) if b.parent and np.linalg.norm(np.array(b.head) - np.array(r['sk'].bones[r['I'][b.parent]].tail)) * 0.01 < 1e-08], dtype=int)
        for i, b in enumerate(r['sk'].bones):
            y = np.asarray(b.tail) - np.asarray(b.head)
            y /= np.linalg.norm(y)
            k = np.eye(3)[np.argmin(abs(y))]
            x = np.cross(y, k)
            x /= np.linalg.norm(x)
            zz = np.cross(x, y)
            self.B[i, :3, :3] = np.stack([x, y, zz], axis=1)
            self.B[i, :3, 3] = b.head
            self.par.append(r['I'][b.parent] if b.parent else -1)
            if not self.par[-1] < i:
                raise ValueError('Invalid canonical gallop geometry or pose.')
        self.Bi = np.linalg.inv(self.B)
        self.pr = np.maximum(self.par, 0)
        self.roots = np.flatnonzero(np.array(self.par) < 0)
        self.pick = np.asarray([a['rings'][-1] for a in r['limbs'].values()])
        self.V = r['R'][self.pick]
        self.W = r['weights'][self.pick]
        if not np.allclose(self.W.sum(-1), 1, atol=1e-12, rtol=0):
            raise ValueError('Invalid canonical gallop geometry or pose.')
        self.cache = {}

    def oracle(self, p):
        pp = float(p) % 1.0
        if pp not in self.cache:
            Q, d, _ = self.h.motion(self.r, pp)
            self.cache[pp] = (Q, d)
        return self.cache[pp]

    def recover(self, loc, q):
        M = np.repeat(np.eye(4)[None], self.n, axis=0)
        M[:, :3, :3] = matrices(q)
        M[:, :3, 3] = loc * 100
        W = self.B @ M @ self.Bi
        for i, j in enumerate(self.par):
            if j >= 0:
                W[i] = W[j] @ W[i]
        return W

    def keyframe(self, p):
        return float(np.float32(self.start + self.length * float(p)))

    def feet(self, p, Q):
        r = self.r
        _, d = self.oracle(p)
        Z = np.einsum('lvb,bij,lvj->lvi', self.W, Q[:, :3, :3], self.V, optimize=True) + np.einsum('lvb,bi->lvi', self.W, Q[:, :3, 3], optimize=True)
        delta = np.array([[0, d[f'{k[0]}.{k[1]}']['forward_cm'], d[f'{k[0]}.{k[1]}']['world_lift_cm']] for k in r['limbs']])
        return (float(np.linalg.norm(Z[:, 4] - self.V[:, 4] - delta, axis=1).max()), float(np.max(abs(Z[:, :, 2] - (0.02 + delta[:, 2, None])))))

class Bezier:

    def __init__(self, trial):
        self.t = trial
        self.cache = {}
        self.ds = {}
        self.segments = {}

    def at(self, p):
        if p not in self.cache:
            Q, _ = self.t.oracle(p)
            pp = np.linalg.inv(Q[self.t.pr])
            pp[self.t.roots] = np.eye(4)
            basis = self.t.Bi @ pp @ Q @ self.t.B
            loc = basis[:, :3, 3].copy()
            if abs(loc[self.t.conn]).max() > 2e-09:
                raise ValueError('connected bone location')
            loc[self.t.conn] = 0
            q = quaternions(basis[:, :3, :3])
            self.cache[p] = np.c_[loc * 0.01, q]
        return self.cache[p]

    @staticmethod
    def align(x, ref):
        v = x.copy()
        v[:, 3:] *= np.where(np.sum(ref[:, 3:] * v[:, 3:], axis=1) < 0, -1.0, 1.0)[:, None]
        return v

    def d(self, p):
        pp = p % 1.0
        if pp not in self.ds:
            h = 2e-06
            ref = self.at(pp)
            d1 = (self.align(self.at((pp + h) % 1), ref) - self.align(self.at((pp - h) % 1), ref)) / (2 * h * self.t.length)
            d2 = (self.align(self.at((pp + h / 2) % 1), ref) - self.align(self.at((pp - h / 2) % 1), ref)) / (h * self.t.length)
            if not np.isfinite(d2).all():
                raise ValueError('nonfinite derivative')
            self.ds[pp] = (4 * d2 - d1) / 3
        v = self.ds[pp].copy()
        v[:, 3:] *= np.where(np.sum(self.at(pp)[:, 3:] * self.at(p)[:, 3:], axis=1) < 0, -1.0, 1.0)[:, None]
        return v

    def segment(self, a, b):
        if (a, b) not in self.segments:
            F = self.t.keyframe
            fa, fb = (F(a), F(b))
            dt = fb - fa
            x = np.array([fa, fa + dt / 3, fb - dt / 3, fb], dtype='f4').astype('f8')
            if not (np.all(np.diff(x) > 0) and x[1] - x[0] + x[3] - x[2] < dt):
                raise ValueError('Invalid canonical gallop geometry or pose.')
            A = self.at(a)
            B = self.at(b)
            za = A.astype('f4').astype('f8')
            zb = B.astype('f4').astype('f8')
            D = self.d(a)
            E = self.d(b)
            sig = np.where((A[:, 3:] * B[:, 3:]).sum(1) < 0, -1.0, 1.0)[:, None]
            zb[:, 3:] *= sig
            E[:, 3:] *= sig
            y = np.stack((za, za + D * (x[1] - x[0]), zb - E * (x[3] - x[2]), zb)).astype('f4').astype('f8')
            self.segments[a, b] = (x, y)
        return self.segments[a, b]

    def approx(self, p, a, b):
        x, y = self.segment(a, b)
        f = np.clip(self.t.start + self.t.length * p, x[0], x[3])
        u = (f - x[0]) / (x[3] - x[0])
        for _ in range(3):
            v = 1 - u
            v2 = v * v
            u2 = u * u
            x0 = v2 * v * x[0] + 3 * v2 * u * x[1] + 3 * v * u2 * x[2] + u2 * u * x[3]
            dx = 3 * (v2 * (x[1] - x[0]) + 2 * v * u * (x[2] - x[1]) + u2 * (x[3] - x[2]))
            u = np.clip(u - (x0 - f) / dx, 0.0, 1.0)
        v = 1 - u
        v2 = v * v
        u2 = u * u
        w = v2 * v * y[0] + 3 * v2 * u * y[1] + 3 * v * u2 * y[2] + u2 * u * y[3]
        return self.t.recover(w[:, :3], w[:, 3:])

def editable_graph(preset, frame_start=1.0, length=13.2):
    if preset not in ('standard', 'tall', 'compact') or not np.isfinite(frame_start) or (not np.isfinite(length)) or (length <= 0) or (length > 12000):
        raise ValueError('Unsupported gallop source or timing')
    ctx = PhaseContext(preset, float(frame_start), float(length))
    curve = Bezier(ctx)
    ks = sorted({*ctx.h.t, 1.0})
    todo = list(zip(ks, ks[1:], [0] * len(ks)))
    leaves = []
    while todo:
        a, b, depth = todo.pop()
        probes = (a + (b - a) * u for u in (0.25, 0.5, 0.75))
        if max((max(ctx.feet(p, curve.approx(p, a, b))) for p in probes)) > 0.00055:
            if depth >= 4:
                raise ValueError('Unable to maintain contact within editable limits.')
            mid = (a + b) * 0.5
            todo.extend([(a, mid, depth + 1), (mid, b, depth + 1)])
        else:
            leaves.append((a, b))
    leaves.sort()
    segments = [curve.segment(a, b) for a, b in leaves]
    f = np.asarray([a for a, b in segments], dtype='f4')
    y = np.asarray([b for a, b in segments], dtype='f4')
    for i in range(1, len(y)):
        sign = np.where(np.sum(y[i - 1, -1, :, 3:] * y[i, 0, :, 3:], axis=1) < 0, -1.0, 1.0)
        y[i, :, :, 3:] *= sign[None, :, None]
    if not np.all(np.diff(f, axis=1) > 0) or not np.array_equal(y[:-1, 3], y[1:, 0]) or (not np.array_equal(y[0, 0], y[-1, -1])):
        raise ValueError('Nonperiodic or uneditable cubic graph')
    return (tuple(ctx.r['names']), ctx.B, ctx.conn, f, y)
