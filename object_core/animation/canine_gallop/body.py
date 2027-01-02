# SPDX-License-Identifier: GPL-3.0-or-later
"""Pose axial sections, solve contact targets, and preserve joint support through gather and push-off."""
import math
import numpy as np
from . import rig as g
SETTINGS = dict(g.SETTINGS)
SETTINGS.update({'pelvis_pitch_broad_deg': 8.0, 'pelvis_extension_deg': 20.0, 'pelvis_extension_center': 0.88, 'pelvis_extension_power': 3, 'rib_pitch_deg': 8.0, 'rib_pitch_center': 0.91, 'pelvic_gather_lift_H': 0.045, 'pelvic_gather_center': 0.17, 'rib_swing_lift_H': 0.025, 'rib_swing_center': 0.68, 'gather_lift_power': 4, 'guide_correction_sweeps': 1, 'local_center_forward_H': 0.05, 'local_lift_center_H': 0.035, 'local_lift_transfer_cap_H': 0.065, 'relative_body_transfer_span_fraction': 0.28, 'fore_contact_center_relative_rest_shoulder_H': 0.12, 'hind_contact_center_relative_rest_hip_H': -0.02, 'gather_swivel_deg': 12.0, 'gather_swivel_center': 0.455, 'gather_swivel_power': 6, 'axial_spectral_target': 1.545, 'elbow_spectral_min_target': 0.752})

def bell(phi, center, power):
    return ((1 + math.cos(2 * math.pi * (phi - center))) / 2) ** power

def correct_guides(r, Q):
    """One linear-residual weighted proper-rigid fit sweep, actual influence support.
 Each fit minimizes guide contribution error against own-base LBS; no mesh
 edits, weights, duration, contacts or limb pivots change. This is exploratory
 source-law math; derivative and stable representation are not certified.
 """
    P = g.skin(r, Q, True)
    Z = g.skin(r, Q)
    V = r['R']
    W = r['weights']
    initial = float(np.sum((P - Z) ** 2))
    max_angle = 0.0
    max_shift = 0.0
    min_singular = math.inf
    for a in r['limbs'].values():
        for k in a['indices'][5:]:
            idx = np.flatnonzero(W[:, k] > 1e-15)
            w = W[idx, k]
            X = V[idx]
            if len(idx) == 0:
                continue
            if len(idx) < 3:
                raise ValueError('nonzero guide has insufficient support')
            old = X @ Q[k, :3, :3].T + Q[k, :3, 3]
            Y = old + (P[idx] - Z[idx]) / w[:, None]
            w2 = w * w
            sw = w2.sum()
            xm = (w2[:, None] * X).sum(0) / sw
            ym = (w2[:, None] * Y).sum(0) / sw
            cov = ((X - xm) * w2[:, None]).T @ (Y - ym)
            U, S, Vt = np.linalg.svd(cov, full_matrices=True)
            C = np.eye(3)
            C[2, 2] = 1.0 if np.linalg.det(Vt.T @ U.T) > 0 else -1.0
            rot = Vt.T @ C @ U.T
            loc = ym - rot @ xm
            if abs(np.linalg.det(rot) - 1) > 1e-10 or np.max(abs(rot.T @ rot - np.eye(3))) > 1e-10:
                raise ValueError('guide fit not proper rigid')
            new = X @ rot.T + loc
            old_err = float(np.sum((P[idx] - Z[idx]) ** 2))
            Z[idx] += w[:, None] * (new - old)
            new_err = float(np.sum((P[idx] - Z[idx]) ** 2))
            if new_err > old_err + 1e-10:
                raise ValueError('rigid fit unexpectedly increased objective')
            pivot = np.asarray(r['sk'].bones[k].head)
            old_p = Q[k, :3, :3] @ pivot + Q[k, :3, 3]
            new_p = rot @ pivot + loc
            rel = rot @ Q[k, :3, :3].T
            angle = math.degrees(math.acos(np.clip((np.trace(rel) - 1) / 2, -1, 1)))
            max_angle = max(max_angle, angle)
            max_shift = max(max_shift, float(np.linalg.norm(new_p - old_p)))
            min_singular = min(min_singular, float(S[-1]))
            Q[k, :3, :3] = rot
            Q[k, :3, 3] = loc
    final = float(np.sum((P - Z) ** 2))
    direct = g.skin(r, Q)
    if not (float(abs(direct - Z).max()) < 1e-09 and final <= initial + 1e-10):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    return dict(initial_sse_cm2=initial, final_sse_cm2=final, max_guide_reorientation_deg=max_angle, max_guide_pivot_displacement_cm=max_shift, min_support_cov_singular=min_singular, correction_sweeps=1, all_proper_rigid=True)

def about(p, theta):
    a = np.eye(4)
    c, s = (math.cos(theta), math.sin(theta))
    a[:3, :3] = [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]
    a[:3, 3] = p - a[:3, :3] @ p
    return a

def to_tf(M):
    theta = math.atan2(M[2, 1], M[1, 1])
    if not abs(M[0, 3]) < 1e-12:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    return (theta, float(M[1, 3]), float(M[2, 3]))

def forward_bias(r, limb):
    role = limb['role']
    toe = r['R'][limb['rings'][-1, 4]]
    joint = np.array(limb['mesh']['sk'][1 if role == 'fore' else 0])
    center = SETTINGS['fore_contact_center_relative_rest_shoulder_H' if role == 'fore' else 'hind_contact_center_relative_rest_hip_H'] * r['H']
    return float(joint[1] + center - toe[1])

def transform_point(T, v):
    return (T @ np.r_[v, 1.0])[:3]

def swivel(T, a, phi):
    role = a['role']
    sk = np.array(a['mesh']['sk'])
    if role == 'fore':
        ji = [1, 2, 3]
        bi = [2, 3, 4]
        rotate_indices = (2, 3)
    else:
        ji = [0, 1, 2]
        bi = [1, 2, 3]
        rotate_indices = (1, 2)
    G, E, F = [transform_point(T[b], sk[j]) for j, b in zip(ji, bi)]
    u = g.unit(F - G)
    rad = E - G - u * ((E - G) @ u)
    vel = np.cross(u, rad)[0]
    if abs(vel) < 1e-08:
        raise ValueError('swivel branch singular')
    outward = 1 if a['physical'] == 'left' else -1
    desired = outward * (-1 if role == 'fore' else 1)
    angle = math.copysign(1.0, desired * vel) * math.radians(SETTINGS['gather_swivel_deg']) * bell(phi, SETTINGS['gather_swivel_center'], SETTINGS['gather_swivel_power'])
    K = np.array([[0.0, -u[2], u[1]], [u[2], 0.0, -u[0]], [-u[1], u[0], 0.0]])
    rot = np.eye(3) + math.sin(angle) * K + (1.0 - math.cos(angle)) * (K @ K)
    M = np.eye(4)
    M[:3, :3] = rot
    M[:3, 3] = G - rot @ G
    for k in rotate_indices:
        T[k] = M @ T[k]
    if not (np.linalg.norm(transform_point(M, G) - G) < 1e-10 and np.linalg.norm(transform_point(M, F) - F) < 1e-10):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    return dict(swivel_deg=math.degrees(angle), mid_lateral_excursion_cm=float(transform_point(M, E)[0] - E[0]))

def project_axial_transfer(r, B, section, common, limited):
    I = r['I']
    W = r['weights']
    n = len(r['names'])
    Q = np.repeat(B[None], n, axis=0)
    Q[:, :3, 3] += common
    fore = ['rib_axis', 'neck', 'head']
    hind = ['pelvis_axis', 'tail.1', 'tail.2', 'tail.3']
    for role, ns in [('fore', fore), ('hind', hind)]:
        A = section[role][0].copy()
        A[:3, 3] += common
        for name in ns:
            Q[I[name]] = A
    F = np.array([I[name] for name in fore])
    H = np.array([I[name] for name in hind])
    direction = 0.5 * (W[:, F].sum(1) - W[:, H].sum(1))[:, None] * limited
    Z0 = g.skin(r, Q)
    parts = []
    for tr, pa, ll, qq, ar, hh, strict, quad0 in r['tri_data']:
        k = np.array([r['src']['groups'][i] == 'trunk' for i in pa])
        a = tr[k]
        if not not strict[k].any():
            raise ValueError('Invalid canonical gallop geometry or pose.')
        used = np.unique(a)
        permitted = np.r_[F, H, I['trunk']]
        if not np.max(np.abs(W[used].sum(1) - W[used][:, permitted].sum(1))) < 1e-10:
            raise ValueError('nonaxial support in torso material field')
        R0 = Z0[a]
        D0 = direction[a]
        L = ll[k]
        x = qq[k]
        Y = hh[k]
        A0 = (R0[:, 1] - R0[:, 0]) / L[:, None]
        B0 = (R0[:, 2] - R0[:, 0] - A0 * x[:, None]) / Y[:, None]
        Ad = (D0[:, 1] - D0[:, 0]) / L[:, None]
        Bd = (D0[:, 2] - D0[:, 0] - Ad * x[:, None]) / Y[:, None]
        parts.append((A0, B0, Ad, Bd))

    def peak(alpha):
        out = []
        for A0, B0, Ad, Bd in parts:
            A = A0 + alpha * Ad
            B = B0 + alpha * Bd
            aa = (A * A).sum(1)
            bb = (B * B).sum(1)
            ab = (A * B).sum(1)
            out.append(float(np.sqrt(0.5 * (aa + bb + np.sqrt((aa - bb) ** 2 + 4 * ab ** 2))).max()))
        return max(out)
    v0 = peak(0.0)
    v1 = peak(1.0)
    target = SETTINGS['axial_spectral_target']
    if v0 > target:
        raise ValueError('torso axial rotation-only strain exceeds objective')
    alpha = 1.0
    if v1 > target:
        lo = 0.0
        hi = 1.0
        for _ in range(40):
            mid = (lo + hi) * 0.5
            if peak(mid) <= target:
                lo = mid
            else:
                hi = mid
        alpha = lo
    return (limited * alpha, dict(alpha=alpha, zero_transfer_peak=v0, prior_transfer_peak=v1, projected_peak=peak(alpha), target=target))

def fore_elbow_constraint(r, A, phi, elev):
    AA = A.copy()
    AA[2, 3] += elev
    Ai = np.linalg.inv(AA)
    worst = math.inf
    reach = math.inf
    for (role, side), a in r['limbs'].items():
        if role != 'fore':
            continue
        t = r['cycles'][f'{role}.{side}'].target(phi)
        F = np.array(a['mesh']['sk'][3])
        target = np.array([F[0], F[1] + t.forward_cm + forward_bias(r, a), F[2] + t.lift_cm, 1.0])
        local = (Ai @ target)[:3]
        tf = a['recipe'].motion(a['mesh'], float(local[1] - F[1]), float(local[2] - F[2]))
        T = np.asarray([g.trmat(z) for z in tf])
        sk = np.array(a['mesh']['sk'])
        G = (T[2] @ np.r_[sk[1], 1.0])[:3]
        span = np.linalg.norm(local - G)
        l1 = np.linalg.norm(sk[2] - sk[1])
        l2 = np.linalg.norm(sk[3] - sk[2])
        reach = min(reach, float(l1 + l2 - span))
        ids = a['indices'][2:4]
        WW = r['weights'][:, ids]
        vertex = np.abs(WW.sum(1) - 1.0) < 1e-12
        for tr, pa, ll, qq, ar, hh, strict, quad0 in r['tri_data']:
            take = strict & np.all(vertex[tr], axis=1)
            tri = tr[take]
            if not len(tri):
                continue
            X = r['R'][tri]
            pos = np.einsum('tvi,bji->btvj', X, T[2:4, :3, :3]) + T[2:4, :3, 3][:, None, None, :]
            Z = np.einsum('tvb,btvj->tvj', WW[tri], pos)
            U = (Z[:, 1] - Z[:, 0]) / ll[take, None]
            V = (Z[:, 2] - Z[:, 0] - U * qq[take, None]) / hh[take, None]
            sv = np.linalg.svd(np.stack([U, V], axis=-1), compute_uv=False)
            worst = min(worst, float(sv[:, 1].min()))
    if not (math.isfinite(worst) and reach > 0.0):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    return (worst, reach)

def torso_peak_with_elevation(r, B, section, elev):
    I = r['I']
    Q = np.repeat(B[None], len(r['names']), axis=0)
    for role, names in [('fore', ('rib_axis', 'neck', 'head')), ('hind', ('pelvis_axis', 'tail.1', 'tail.2', 'tail.3'))]:
        M = section[role][0].copy()
        if role == 'fore':
            M[2, 3] += elev
        for name in names:
            Q[I[name]] = M
    Z = g.skin(r, Q)
    top = -math.inf
    for tr, pa, ll, qq, ar, hh, strict, quad0 in r['tri_data']:
        k = np.array([r['src']['groups'][i] == 'trunk' for i in pa])
        X = Z[tr[k]]
        A = (X[:, 1] - X[:, 0]) / ll[k, None]
        B = (X[:, 2] - X[:, 0] - A * qq[k, None]) / hh[k, None]
        sv = np.linalg.svd(np.stack([A, B], axis=-1), compute_uv=False)
        top = max(top, float(sv[:, 0].max()))
    return top

def elevate_for_elbow(r, B, section, phi):
    A, theta, Ai = section['fore']
    initial, reach = fore_elbow_constraint(r, A, phi, 0.0)
    target = SETTINGS['elbow_spectral_min_target']
    h = 0.0
    if initial < target:
        hi = 0.5 * reach
        lo = 0.0
        high, remain = fore_elbow_constraint(r, A, phi, hi)
        if high < target:
            raise ValueError(f'fore own-base elbow constraint infeasible at half-reach bracket: {initial} -> {high}')
        for _ in range(35):
            mid = 0.5 * (lo + hi)
            v, _ = fore_elbow_constraint(r, A, phi, mid)
            if v >= target:
                hi = mid
            else:
                lo = mid
        h = hi
        peak = torso_peak_with_elevation(r, B, section, h)
        if peak > SETTINGS['axial_spectral_target'] + 1e-12:
            raise ValueError(f'fore elbow elevation conflicts with torso objective: {peak}')
        A = A.copy()
        A[2, 3] += h
        section['fore'] = (A, theta, np.linalg.inv(A))
    achieved, _ = fore_elbow_constraint(r, section['fore'][0], phi, 0.0)
    return dict(initial_min=initial, achieved_min=achieved, elevation_cm=h, half_reach_bracket_cm=0.5 * reach, torso_peak=torso_peak_with_elevation(r, B, section, 0.0))

def motion(r, phi):
    phi = phi % 1.0
    H = r['H']
    L = r['dim'][0]
    z = g.root_z(H, phi)
    B = np.eye(4)
    B[2, 3] = z
    thetaF = math.radians(SETTINGS['rib_pitch_deg']) * math.cos(2 * math.pi * (phi - SETTINGS['rib_pitch_center']))
    thetaH = math.radians(SETTINGS['pelvis_pitch_broad_deg'] - SETTINGS['pelvis_extension_deg'] * bell(phi, SETTINGS['pelvis_extension_center'], SETTINGS['pelvis_extension_power']))
    section = {}
    for role, y, theta in [('fore', 0.16 * L, thetaF), ('hind', -0.24 * L, thetaH)]:
        axis = B @ about(np.array([0.0, y, 0.89 * H]), theta)
        if role == 'hind':
            axis[2, 3] += SETTINGS['pelvic_gather_lift_H'] * H * bell(phi, SETTINGS['pelvic_gather_center'], SETTINGS['gather_lift_power'])
        else:
            axis[2, 3] += SETTINGS['rib_swing_lift_H'] * H * bell(phi, SETTINGS['rib_swing_center'], SETTINGS['gather_lift_power'])
        section[role] = (axis, theta, np.linalg.inv(axis))
    desired = {}
    for role in ('fore', 'hind'):
        A, theta, Ai = section[role]
        local_offsets = []
        for (rr, side), limb in r['limbs'].items():
            if rr != role:
                continue
            t = r['cycles'][f'{role}.{side}'].target(phi)
            F = np.array(limb['mesh']['sk'][3])
            fw = t.forward_cm + forward_bias(r, limb)
            local = (Ai @ np.array([F[0], F[1] + fw, F[2] + t.lift_cm, 1.0]))[:3] - F
            local_offsets.append(local)
        mean = np.mean(local_offsets, axis=0)
        ycenter = SETTINGS['local_center_forward_H'] * H
        dy = mean[1] - ycenter * math.tanh(mean[1] / ycenter)
        zerr = mean[2] - SETTINGS['local_lift_center_H'] * H
        eps = 0.002 * H
        zpositive = 0.5 * (zerr + math.sqrt(zerr * zerr + eps * eps))
        capz = SETTINGS['local_lift_transfer_cap_H'] * H
        dz = capz * math.tanh(zpositive / capz)
        desired[role] = A[:3, :3] @ np.array([0.0, dy, dz])
    R = r['R']
    keys = r['src']['keys']
    span = abs(np.mean([R[i, 1] for i, k in enumerate(keys) if k[0] == 'trunk' and k[1] == 14]) - np.mean([R[i, 1] for i, k in enumerate(keys) if k[0] == 'trunk' and k[1] == 10]))
    if not span > 0:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    common = 0.5 * (desired['fore'] + desired['hind'])
    diff = desired['fore'] - desired['hind']
    dn = np.linalg.norm(diff)
    cap = SETTINGS['relative_body_transfer_span_fraction'] * span
    limited = diff * (math.tanh(dn / cap) / (dn / cap)) if dn > 0.0 else diff
    limited, axial_receipt = project_axial_transfer(r, B, section, common, limited)
    B[:3, 3] += common
    for role, sign in [('fore', 1), ('hind', -1)]:
        A, theta, _ = section[role]
        A = A.copy()
        A[:3, 3] += common + sign * 0.5 * limited
        section[role] = (A, theta, np.linalg.inv(A))
    elbow_receipt = elevate_for_elbow(r, B, section, phi)
    Q = np.repeat(B[None, :, :], len(r['names']), axis=0)
    I = r['I']
    for n in ('rib_axis', 'neck', 'head'):
        Q[I[n]] = section['fore'][0]
    for n in ('pelvis_axis', 'tail.1', 'tail.2', 'tail.3'):
        Q[I[n]] = section['hind'][0]
    detail = {}
    for (role, side), a in r['limbs'].items():
        name = f'{role}.{side}'
        t = r['cycles'][name].target(phi)
        fw = t.forward_cm + forward_bias(r, a)
        A, theta, Ai = section[role]
        F = np.array(a['mesh']['sk'][3])
        global_target = np.array([F[0], F[1] + fw, F[2] + t.lift_cm, 1.0])
        local = (Ai @ global_target)[:3]
        dy, dz = (local[1] - F[1], local[2] - F[2])
        try:
            tf = a['recipe'].motion(a['mesh'], dy, dz)
        except ValueError as exc:
            raise ValueError(f"{r['preset']} {name} phase {phi:.9f} globalfw={fw:.6f} localfw={dy:.6f}, locallift={dz:.6f}: {exc}")
        T = [g.trmat(t) for t in tf]
        T[-1] = T[-1] @ about(F, -theta)
        tf[-1] = to_tf(T[-1])
        if not np.max(abs((A @ T[-1])[:3, :3] - np.eye(3))) < 1e-12:
            raise ValueError('Invalid canonical gallop geometry or pose.')
        swivel_info = swivel(T, a, phi)
        R = a['R']
        Z = np.einsum('vb,bvc->vc', a['baseW'], np.einsum('bij,vj->bvi', np.asarray(T)[:, :3, :3], R) + np.asarray(T)[:, :3, 3][:, None, :])
        for l, j in a['guide']:
            k = l * 16 + j
            rot = g.frame(Z, l, j) @ g.frame(R, l, j).T
            M = np.eye(4)
            M[:3, :3] = rot
            M[:3, 3] = Z[k] - rot @ R[k]
            T.append(M)
        Q[a['indices']] = np.array([A @ x for x in T])
        detail[name] = dict(stance=t.in_stance, forward_cm=fw, world_lift_cm=t.lift_cm, local_forward_cm=float(dy), local_lift_cm=float(dz), axis_pitch_deg=math.degrees(theta), **swivel_info)
    detail['body_transfer'] = {'common_cm': common.tolist(), 'relative_cm': limited.tolist(), 'raw_relative_cm': diff.tolist(), 'relative_bound_cm': float(cap), 'trunk_span_cm': float(span), 'axial_projection': axial_receipt, 'fore_elbow_constraint': elbow_receipt}
    detail['guide_correction'] = correct_guides(r, Q)
    return (Q, detail, z)
