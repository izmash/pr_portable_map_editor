"""Przyciąganie obiektów: do siatki i do krawędzi sąsiadów. Sama geometria, bez okna."""
from __future__ import annotations

import numpy as np

from .objects import rotation

TALL = 6.0                                      # metry: obiekty wyżej albo niżej nie przyciągają w poziomie
NEAR = 3.0                                      # przy ruchu po osi liczą się krawędzie najwyżej tak daleko w bok


def corners(pose, box) -> np.ndarray:
    """Cztery rogi podstawy obiektu po kolei. pose: x, y, z, yaw, pitch, roll; box: (dół, góra) w układzie obiektu."""
    (x0, y0, z0), (x1, _, z1) = box
    q = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]], float)
    return np.asarray(pose[:3], float) + q @ rotation(*pose[3:6]).T


def anchors(C: np.ndarray) -> np.ndarray:
    """Rogi podstawy i środki jej boków."""
    return np.concatenate([C, (C + np.roll(C, -1, 0)) / 2])


def to_grid(v, step: float):
    return np.round(np.asarray(v, float) / step) * step if step > 0 else np.asarray(v, float)


def points(A: np.ndarray, B: np.ndarray, reach: float):
    """(przesunięcie, punkt) łączące najbliższą parę punktów w poziomie albo None."""
    if not len(A) or not len(B):
        return None
    D = B[None] - A[:, None]
    d = np.where(np.abs(D[..., 1]) < TALL, np.hypot(D[..., 0], D[..., 2]), np.inf)
    i, k = np.unravel_index(int(d.argmin()), d.shape)
    return (D[i, k] * (1, 0, 1), B[k]) if d[i, k] <= reach else None


def faces(A: np.ndarray, sides: list[np.ndarray], reach: float):
    """Dosuwa bok do równoległego boku sąsiada, bez przesuwania wzdłuż niego. A i sides: rogi podstaw."""
    best = None
    for C in sides:
        for i in range(4):
            a, da = A[i], A[(i + 1) % 4] - A[i]
            la = np.hypot(da[0], da[2])
            if la < 0.05:
                continue
            t = da / la
            for k in range(4):
                b, db = C[k], C[(k + 1) % 4] - C[k]
                lb = np.hypot(db[0], db[2])
                if lb < 0.05 or abs(t[0] * db[2] - t[2] * db[0]) / lb > 0.035 or abs(b[1] - a[1]) > TALL:
                    continue
                off = (b[0] - a[0]) * -t[2] + (b[2] - a[2]) * t[0]
                s = sorted(((q - a)[[0, 2]] @ t[[0, 2]]) for q in (b, b + db))
                if abs(off) <= reach and s[1] > 0 and s[0] < la and (best is None or abs(off) < abs(best[0])):
                    m = np.clip(sum(s) / 2, max(s[0], 0), min(s[1], la))
                    best = off, np.array([-t[2] * off, 0, t[0] * off]), a + t * m + np.array([-t[2] * off, 0, t[0] * off])
    return best and best[1:]


def along(A: np.ndarray, B: np.ndarray, axis, reach: float):
    """Jak points(), ale przesuwa tylko wzdłuż podanej osi."""
    if not len(A) or not len(B):
        return None
    D = B[None] - A[:, None]
    s = D @ np.asarray(axis, float)
    side = np.linalg.norm(D - s[..., None] * axis, axis=-1)
    d = np.where(side < NEAR, np.abs(s) + side * 1e-3, np.inf)
    i, k = np.unravel_index(int(d.argmin()), d.shape)
    return (np.asarray(axis) * s[i, k], B[k]) if d[i, k] <= reach + NEAR * 1e-3 and abs(s[i, k]) <= reach else None


def height(pose, box, others, reach: float):
    """Stawia spód (albo wierzch) obiektu na wierzchu lub spodzie sąsiada, nad którym stoi. others: [(pose, box)]."""
    lo, hi = pose[1] + box[0][1], pose[1] + box[1][1]
    best = None
    for p, b in others:
        q = (np.asarray(pose[:3], float) - p[:3]) @ rotation(*p[3:6])
        if not ((q[[0, 2]] > np.array(b[0])[[0, 2]] - 0.5).all() and (q[[0, 2]] < np.array(b[1])[[0, 2]] + 0.5).all()):
            continue
        for y in (p[1] + b[1][1], p[1] + b[0][1]):
            for me in (lo, hi):
                if abs(y - me) <= reach and (best is None or abs(y - me) < abs(best[0][1])):
                    best = np.array([0, y - me, 0]), np.array([pose[0], y, pose[2]])
    return best
