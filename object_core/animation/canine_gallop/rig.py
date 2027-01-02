# SPDX-License-Identifier: GPL-3.0-or-later
"""Build motion inputs from the current stock mesh, rig and skin weights."""
import math
import numpy as np
from . import fore, hind
from ...providers.quadruped_preview import PREVIEW_PRESETS, REVISED_PREVIEW_KEY
from ...providers.quadruped_preview_geometry import build_complete
from ...providers.quadruped_preview_rig import build_rig, _limb_source, product_side
from ...providers import quadruped_preview_fore as current_fore, quadruped_preview_hind as current_hind
from ..contact import ContactCycle
MOTION = {'fore': fore, 'hind': hind}
CURRENT = {'fore': current_fore, 'hind': current_hind}
SETTINGS = {'duration_s': 0.55, 'stride_H': 0.95, 'duty': 0.23, 'touchdown': {'fore.left': 0.0, 'fore.right': 0.08, 'hind.right': 0.5, 'hind.left': 0.58}, 'fore_bias_H': 0.04, 'hind_bias_H': 0.07, 'fore_lift_H': 0.1, 'hind_lift_H': 0.13, 'root_stance_H': -0.015, 'root_flight_rise_H': 0.04, 'flight_windows': [[0.31, 0.5], [0.81, 1.0]]}
N = 16

def trmat(t):
    a, y, z = t
    c, s = (math.cos(a), math.sin(a))
    return np.array([[1.0, 0.0, 0.0, 0.0], [0.0, c, -s, y], [0.0, s, c, z], [0.0, 0.0, 0.0, 1.0]])

def unit(v):
    return v / np.linalg.norm(v)

def frame(v, l, j):
    a = unit(v[(l + 1) * N + j] - v[(l - 1) * N + j])
    b0 = v[l * N + (j + 1) % N] - v[l * N + (j - 1) % N]
    b = unit(b0 - b0 @ a * a)
    return np.stack([a, b, np.cross(a, b)], axis=1)

def root_z(H, p):
    phi = p % 1.0
    z = SETTINGS['root_stance_H'] * H
    for a, b in SETTINGS['flight_windows']:
        if a < phi < b:
            x = (phi - a) / (b - a)
            z += SETTINGS['root_flight_rise_H'] * H * math.sin(math.pi * x) ** 4
    return z

def cycles(H):
    return {name: ContactCycle(SETTINGS['duration_s'], SETTINGS['stride_H'] * H, SETTINGS['duty'], SETTINGS[role + '_lift_H'] * H, phase) for name, phase in SETTINGS['touchdown'].items() for role in [name.split('.')[0]]}

def skin(r, Q, ownbase=False):
    W = r['base'] if ownbase else r['weights']
    R = r['R']
    T = Q[:, :3, :3]
    loc = Q[:, :3, 3]
    return np.einsum('vb,bij,vj->vi', W, T, R, optimize=True) + W @ loc

def make_rig(preset):
    dim = PREVIEW_PRESETS[preset]
    src = build_complete(dim, revised=True)
    L, H, W = dim
    sk, skin = build_rig(src, REVISED_PREVIEW_KEY, revised=True)
    names = [b.name for b in sk.bones]
    I = {n: i for i, n in enumerate(names)}
    weights = np.zeros((len(src['vertices']), len(names)))
    for i, row in enumerate(skin[0].vertices):
        for bw in row:
            weights[i, I[bw.bone_name]] = bw.weight
    if not (len(names) == 52 and weights.sum(1).min() > 0.99999999 and ((weights > 1e-15).sum(1).max() <= 4)):
        raise ValueError('Invalid canonical gallop geometry or pose.')
    R = np.asarray(src['vertices'], float)
    F = [tuple(f) for f in src['faces']]
    limbs = {}
    base = weights.copy()
    for role in ('fore', 'hind'):
        recipe = MOTION[role]
        cur = CURRENT[role]
        for physical in ('left', 'right'):
            semantic = product_side(physical)
            prefix = f'{role}.{semantic}.'
            prior = cur.cage(dim, physical)
            points, pivots, guides, ln, corrW = _limb_source(src, role, physical)
            prior = dict(prior)
            prior['v'] = points
            prior['sk'] = pivots
            limb = {'role': role, 'physical': physical, 'side': semantic, 'prefix': prefix, 'recipe': recipe, 'mesh': prior, 'R': np.array(points), 'guide': guides, 'names': ln, 'indices': [I[prefix + n] for n in ln], 'rings': np.array(src['branches'][role + '-' + physical]['rings']), 'baseW': np.asarray(prior['w'])}
            limbs[role, semantic] = limb
    for i, key in enumerate(src['keys']):
        if key[0] not in ('fore', 'hind'):
            continue
        role, physical, region, row, j = key
        side = product_side(physical)
        a = limbs[role, side]
        base[i] = 0.0
        axial = 'rib_axis' if role == 'fore' else 'pelvis_axis'
        if region in ('lower', 'sole_cap'):
            k = row * N + j if region == 'lower' else len(a['baseW']) - 1
            base[i, a['indices'][:5]] = a['baseW'][k]
        elif region == 'transition':
            t = row / 8.0
            s = t * t * (3 - 2 * t)
            base[i, I[axial]] = 1 - s
            base[i, a['indices'][:5]] = a['baseW'][7 * N + j] * s
        else:
            raise ValueError(key)
    if not abs(base.sum(1) - 1).max() < 1e-12:
        raise ValueError('Invalid canonical gallop geometry or pose.')
    tri_data = []
    for diag in (0, 1):
        tr = []
        pa = []
        strict = []
        for i, f in enumerate(F):
            q = f[diag:] + f[:diag] if len(f) == 4 else f
            for k in range(1, len(q) - 1):
                tr.append([q[0], q[k], q[k + 1]])
                pa.append(i)
            ks = [src['keys'][v] for v in f]
            lk = [a for a in ks if a[0] in ('fore', 'hind') and a[2] == 'lower']
            strict.append('transition' in src['groups'][i] or any((a[3] <= (10 if a[0] == 'fore' else 13) for a in lk)))
        tr = np.asarray(tr)
        pa = np.asarray(pa)
        v = R[tr]
        e = v[:, 1] - v[:, 0]
        u = v[:, 2] - v[:, 0]
        ll = np.linalg.norm(e, axis=1)
        qq = (e * u).sum(1) / ll
        ar = np.linalg.norm(np.cross(e, u), axis=1)
        hh = ar / ll
        tri_data.append((tr, pa, ll, qq, ar, hh, np.asarray(strict)[pa], np.bincount(pa, weights=ar)))
    return dict(preset=preset, dim=dim, H=H, src=src, R=R, F=F, sk=sk, names=names, I=I, weights=weights, base=base, limbs=limbs, tri_data=tri_data, cycles=cycles(H))
