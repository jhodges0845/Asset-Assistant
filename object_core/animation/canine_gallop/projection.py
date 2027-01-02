# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded least-norm guide adjustment with residual and KKT checks."""
import numpy as np

def minimum_norm(A, b, tol=1e-10, cap=160):
    A = np.asarray(A, dtype=float)
    b = np.asarray(b, dtype=float)
    if A.ndim != 2 or b.shape != (A.shape[0],) or (not np.isfinite(A).all()) or (not np.isfinite(b).all()):
        raise ValueError('invalid constraints')
    norm = np.linalg.norm(A, axis=1)
    nz = norm > 1e-15
    if np.any(~nz & (b < 0)):
        raise ValueError('infeasible zero plane')
    n = A[nz] / norm[nz, None]
    c = b[nz] / norm[nz]
    x = np.zeros(A.shape[1])
    W = []
    lam = np.zeros(0)
    for step in range(cap):
        slack = n @ x - c
        if not len(slack) or slack.max() <= tol:
            if len(b) and np.max(A @ x - b) > 1e-07:
                raise ValueError('infeasible residual')
            if len(W) and (min(lam) < -tol or np.max(abs(n[W] @ x - c[W])) > 12 * tol or np.linalg.norm(x + n[W].T @ lam) > tol * 16):
                raise ValueError('KKT check failed')
            return (x, step, len(W))
        k = int(np.argmax(slack))
        if k in W:
            raise ValueError('active residual')
        W.append(k)
        lam = np.r_[lam, 0.0]
        for _ in range(len(W) + 2):
            C = n[W]
            H = C @ C.T
            if np.linalg.matrix_rank(H, 1e-12) != len(W):
                raise ValueError('dependent active constraints')
            z = np.linalg.solve(H, -c[W])
            neg = z < -tol
            if not neg.any():
                lam = np.maximum(0.0, z)
                x = -C.T @ lam
                break
            delta = lam - z
            inds = np.flatnonzero(neg & (delta > 0))
            if not len(inds):
                raise ValueError('inconsistent active dual step')
            j = inds[int(np.argmin(lam[inds] / delta[inds]))]
            alpha = lam[j] / delta[j]
            lam += alpha * (z - lam)
            W.pop(j)
            lam = np.delete(lam, j)
        else:
            raise ValueError('active correction cap')
    raise ValueError('iteration cap')
