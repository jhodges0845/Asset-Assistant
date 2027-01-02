# SPDX-License-Identifier: GPL-3.0-or-later
"""Stable, vectorized XYZW unit-quaternion conversions. No third-party rotation package."""
import numpy as np

def quaternions(m):
    m = np.asarray(m, dtype=float)
    if m.ndim != 3 or m.shape[1:] != (3, 3) or (not np.isfinite(m).all()):
        raise ValueError('Invalid rotation input')
    x, y, z = (m[:, 0, 0], m[:, 1, 1], m[:, 2, 2])
    trace = x + y + z
    scores = np.stack((x, y, z, trace), axis=1)
    axis = scores.argmax(1)
    q = np.empty((len(m), 4))
    for a in range(4):
        hit = axis == a
        if not hit.any():
            continue
        b = m[hit]
        u = np.empty((len(b), 4))
        if a == 3:
            u[:, 3] = 1 + np.trace(b, axis1=1, axis2=2)
            u[:, 0] = b[:, 2, 1] - b[:, 1, 2]
            u[:, 1] = b[:, 0, 2] - b[:, 2, 0]
            u[:, 2] = b[:, 1, 0] - b[:, 0, 1]
        else:
            j = (a + 1) % 3
            k = (a + 2) % 3
            u[:, a] = 1 + b[:, a, a] - b[:, j, j] - b[:, k, k]
            u[:, j] = b[:, j, a] + b[:, a, j]
            u[:, k] = b[:, k, a] + b[:, a, k]
            u[:, 3] = b[:, k, j] - b[:, j, k]
        q[hit] = u
    n = np.linalg.norm(q, axis=1)
    if np.any(n < 1e-12):
        raise ValueError('Degenerate rotation')
    return q / n[:, None]

def matrices(q):
    q = np.asarray(q, dtype=float)
    n = np.linalg.norm(q, axis=-1)
    if not np.isfinite(q).all() or np.any(n < 1e-09):
        raise ValueError('Degenerate quaternion')
    x, y, z, w = (q / n[..., None]).T
    return np.stack((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)), axis=-1).reshape((-1, 3, 3))
