# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimize guide offsets without changing the feet, and apply a raised, independently articulated head."""
import math
import numpy as np
from . import rig as g, body as m
from .projection import minimum_norm
MATERIAL_MARGIN = 0.002
GUIDE_MARGIN_CM = 0.002

def shape_has_margin(r, q):
    """No constraint gradient is needed when the current pose is strictly feasible.

    Check both diagonals and every interior ring (a conservative superset of
    the actual guide support). A borderline value always takes the full solve.
    """
    cushion = 1.e-8
    actual = g.skin(r, q)
    for tri, _, lengths, projections, _, heights, strict, _ in r['tri_data']:
        v = actual[tri]
        a = (v[:, 1] - v[:, 0]) / lengths[:, None]
        b = (v[:, 2] - v[:, 0] - a * projections[:, None]) / heights[:, None]
        aa = np.einsum('ij,ij->i', a, a)
        ab = np.einsum('ij,ij->i', a, b)
        bb = np.einsum('ij,ij->i', b, b)
        disc = np.hypot(aa - bb, 2 * ab)
        hi2 = (aa + bb + disc) * .5
        lo2 = (aa + bb - disc) * .5
        ceiling = np.where(strict, 1.30, 1.55) - MATERIAL_MARGIN - cushion
        floor = np.where(strict, .75, .55) + MATERIAL_MARGIN + cushion
        if not (np.all(hi2 < ceiling**2) and np.all(lo2 > floor**2)):
            return False
    base = g.skin(r, q, True)
    delta = actual - base
    def unit(vector):
        length = np.linalg.norm(vector, axis=-1, keepdims=True)
        if np.any(length < 1.e-12):
            raise ValueError('Degenerate motion guide frame.')
        return vector / length
    for limb in r['limbs'].values():
        rings = limb['rings']
        interior = rings[1:-1]
        u = unit(base[rings[2:]] - base[rings[:-2]])
        v = np.roll(base[interior], -1, axis=1) - np.roll(base[interior], 1, axis=1)
        v = unit(v - u*np.sum(u*v, axis=-1, keepdims=True))
        n = np.cross(u, v)
        d = delta[interior]
        h = np.sum(d*n, axis=-1, keepdims=True)
        tang = np.linalg.norm(d - h*n, axis=-1)
        if (not np.all(abs(h) < .01*r['H'] - GUIDE_MARGIN_CM - cushion)
                or not np.all(tang < .02*r['H'] - GUIDE_MARGIN_CM - cushion)):
            return False
    return True

def correction(r, Q):
    if shape_has_margin(r, Q):
        return Q, []
    Q = Q.copy()
    P = g.skin(r, Q, True)
    R = r['R']
    W = r['weights']
    H = r['H']
    result = []
    for (role, side), a in r['limbs'].items():
        Z = g.skin(r, Q)
        dp = Z - P
        ids = [k for k in a['indices'][5:] if np.any(W[:, k] > 1e-15)]
        dof = 6 * len(ids)
        J = np.zeros((len(R), 3, dof))
        centers = []
        rms = []
        for i, k in enumerate(ids):
            w = W[:, k]
            Y = R @ Q[k, :3, :3].T + Q[k, :3, 3]
            c = np.average(Y, axis=0, weights=w * w)
            d = Y - c
            s = float(np.sqrt(np.average(np.sum(d * d, axis=1), weights=w * w)))
            if not s > 1e-07:
                raise ValueError('Invalid canonical gallop geometry or pose.')
            centers.append(c)
            rms.append(s)
            j = 6 * i
            J[:, :, j:j + 3] = w[:, None, None] * np.eye(3)[None]
            for kax, ax in enumerate(np.eye(3)):
                J[:, :, j + 3 + kax] = w[:, None] * np.cross(ax, d) / s
        affected = np.any(J != 0, axis=(1, 2))
        G = []
        bounds = []
        for tr, pa, ll, qq, ar, hh, strict, quad0 in r['tri_data']:
            take = np.any(affected[tr], axis=1)
            tri = tr[take]
            ll = ll[take]
            qq = qq[take]
            hh = hh[take]
            strict = strict[take]
            v = Z[tri]
            A = (v[:, 1] - v[:, 0]) / ll[:, None]
            B = (v[:, 2] - v[:, 0] - A * qq[:, None]) / hh[:, None]
            ja = (J[tri[:, 1]] - J[tri[:, 0]]) / ll[:, None, None]
            jb = (J[tri[:, 2]] - J[tri[:, 0]] - ja * qq[:, None, None]) / hh[:, None, None]
            U, S, Vh = np.linalg.svd(np.stack([A, B], axis=-1), full_matrices=False)
            for i in (0, 1):
                grad = np.einsum('nc,nck->nk', U[:, :, i], ja) * Vh[:, i, 0, None] + np.einsum('nc,nck->nk', U[:, :, i], jb) * Vh[:, i, 1, None]
                if i == 0:
                    lim = np.where(strict, 1.3, 1.55) - MATERIAL_MARGIN
                    G.append(grad)
                    bounds.append(lim - S[:, i])
                else:
                    lim = np.where(strict, 0.75, 0.55) + MATERIAL_MARGIN
                    G.append(-grad)
                    bounds.append(S[:, i] - lim)
        arr = a['rings']
        for l in range(1, len(arr) - 1):
            for j, vi in enumerate(arr[l]):
                if not affected[vi]:
                    continue
                u = g.unit(P[arr[l + 1, j]] - P[arr[l - 1, j]])
                v0 = P[arr[l, (j + 1) % 16]] - P[arr[l, (j - 1) % 16]]
                v = g.unit(v0 - u * (v0 @ u))
                n = np.cross(u, v)
                nn = float(dp[vi] @ n)
                gn = n @ J[vi]
                limit = 0.01 * H - GUIDE_MARGIN_CM
                G.extend([gn[None], -gn[None]])
                bounds.extend([np.array([limit - nn]), np.array([limit + nn])])
                d = dp[vi] - nn * n
                mag = float(np.linalg.norm(d))
                if mag > 1e-12:
                    G.append((d / mag @ J[vi])[None])
                    bounds.append(np.array([0.02 * H - GUIDE_MARGIN_CM - mag]))
        M = np.concatenate(G, axis=0)
        b = np.concatenate(bounds)
        if b.min() >= 0:
            result.append(dict(role=role, side=side, needed=False, min_margin=float(b.min())))
            continue
        x, steps, active = minimum_norm(M, b)
        viol = float(np.max(M @ x - b))
        row = dict(role=role, side=side, needed=True, success=True, linear_violation=viol, iterations=steps, active_constraints=active)
        if viol > 1e-07:
            raise ValueError('Infeasible muscle-guide correction.')
        angle = []
        shift = []
        for i, k in enumerate(ids):
            d = x[6 * i:6 * i + 3]
            w = x[6 * i + 3:6 * i + 6] / rms[i]
            th = float(np.linalg.norm(w))
            K = np.array([[0.0, -w[2], w[1]], [w[2], 0.0, -w[0]], [-w[1], w[0], 0.0]])
            rot = np.eye(3) + (math.sin(th) / th if th > 1e-12 else 1.0) * K + ((1 - math.cos(th)) / th ** 2 if th > 1e-08 else 0.5) * (K @ K)
            if not (abs(np.linalg.det(rot) - 1) < 1e-10 and np.max(abs(rot.T @ rot - np.eye(3))) < 1e-10):
                raise ValueError('Invalid canonical gallop geometry or pose.')
            Q[k, :3, :3] = rot @ Q[k, :3, :3]
            Q[k, :3, 3] = centers[i] + d + rot @ (Q[k, :3, 3] - centers[i])
            angle.append(math.degrees(th))
            shift.append(float(np.linalg.norm(d)))
        row.update(max_angle_deg=max(angle), max_center_shift_cm=max(shift))
        result.append(row)
    return (Q, result)

def head_carriage(r, Q, p):
    ph = p % 1.0
    I = r['I']
    ni = I['neck']
    hi = I['head']
    if not np.array_equal(Q[ni], Q[hi]):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    nb = r['sk'].bones[ni]
    hb = r['sk'].bones[hi]
    n = np.array(nb.tail) - np.array(nb.head)
    h = np.array(hb.tail) - np.array(hb.head)
    angle = lambda v: math.atan2(v[2], v[1])
    wave = math.cos(2 * math.pi * (ph - 0.91))
    target_n = angle(n) + math.radians(8.0 + 2.0 * wave)
    target_h = angle(h) + math.radians(8.0 + 2.5 * wave)
    A = Q[ni].copy()
    nbase = (A @ np.r_[nb.head, 1.0])[:3]
    nturn = target_n - angle(A[:3, :3] @ n)
    N = m.about(nbase, nturn) @ A
    hbase = (N @ np.r_[hb.head, 1.0])[:3]
    hturn = target_h - angle(N[:3, :3] @ h)
    H = m.about(hbase, hturn) @ N
    if not np.linalg.norm((N @ np.r_[nb.head, 1.0])[:3] - nbase) < 1e-10:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    if not np.linalg.norm((N @ np.r_[nb.tail, 1.0])[:3] - hbase) < 1e-10:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    if not np.linalg.norm((H @ np.r_[hb.head, 1.0])[:3] - hbase) < 1e-10:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    Q[ni] = N
    Q[hi] = H
    return dict(neck_world_pitch_deg=math.degrees(angle(N[:3, :3] @ n)), head_world_pitch_deg=math.degrees(angle(H[:3, :3] @ h)), neck_target_deg=math.degrees(target_n), head_target_deg=math.degrees(target_h), neck_extra_rotation_deg=math.degrees(nturn), head_extra_rotation_deg=math.degrees(hturn))

def motion(r, p):
    Q, details, z = m.motion(r, p)
    Q0 = Q.copy()
    Q, first = correction(r, Q)
    Q, second = correction(r, Q)
    report = [dict(iteration=1, **x) for x in first] + [dict(iteration=2, **x) for x in second]
    base_ids = [j for j, n in enumerate(r['names']) if '.guide.' not in n]
    if not np.array_equal(Q[base_ids], Q0[base_ids]):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    details['transition_differential_correction'] = report
    details['head_carriage'] = head_carriage(r, Q, p)
    return (Q, details, z)
