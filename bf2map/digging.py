"""Ostre cięcie terenu, okopy i kratery."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .i18n import _t
from . import edit, roads
from .level import Level

PATTERNS = {"zigzag": _t("Zygzak"), "traverse": _t("Blankowy (z poprzecznicami)"), "straight": _t("Prosty")}


def carve(st: edit.Stroke, base: np.ndarray, x, z, radius, depth, up=False):
    """Wycina (albo nasypuje) na stałą głębokość względem terenu sprzed pociągnięcia. Skarpa ma jedno oczko siatki."""
    lv = st.lv
    w = edit._window(lv.n, lv.scale, lv.half, x, z, radius + lv.scale, False)
    if w is None:
        return None
    r0, r1, c0, c1, d = w
    st.touch("height", r0, r1, c0, c1)
    f = np.clip((radius + lv.scale - d) / lv.scale, 0, 1).astype(np.float32) * depth
    h, b = lv.height[r0:r1, c0:c1], base[r0:r1, c0:c1]
    np.maximum(h, b + f, out=h) if up else np.minimum(h, b - f, out=h)
    np.maximum(h, 0, out=h)
    lv.dirty.add("height")
    return r0, r1, c0, c1


@dataclass
class Trench:
    pattern: str = "zigzag"
    width: float = 2.0          # dno
    depth: float = 1.8
    parapet: float = 0.6        # wysokość wału
    sides: str = "both"         # both, left, right
    length: float = 12.0        # długość jednego odcinka wzoru
    amp: float = 6.0            # wychylenie wzoru
    ramp: float = 5.0           # łagodne wyjścia na końcach
    rough: float = 0.15
    snap: bool = True


def trench_path(pts, t: Trench, scale: float) -> np.ndarray:
    """Załamana linia okopu wzdłuż narysowanej."""
    P = np.asarray(pts, float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    at = lambda v: np.column_stack([np.interp(v, s, P[:, k]) for k in (0, 1)])

    def off(v, o):
        v = np.asarray(v, float)
        d = at(np.minimum(v + 2, s[-1])) - at(np.maximum(v - 2, 0))
        d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
        return at(v) + np.stack([-d[:, 1], d[:, 0]], 1) * np.asarray(o, float)[:, None]

    if t.pattern == "straight" or s[-1] < t.length * 1.5:
        q = np.unique(np.r_[s, np.linspace(0, s[-1], max(int(s[-1] / 8), 1) + 1)])
        Q = at(q)
    elif t.pattern == "zigzag":
        k = max(int(round(s[-1] / t.length)), 2)
        o = np.where(np.arange(k + 1) % 2, 0.5, -0.5) * t.amp
        o[0] = o[-1] = 0
        Q = off(np.linspace(0, s[-1], k + 1), o)
    else:
        k = max(int(round(s[-1] / t.length)), 2)
        q = np.linspace(0, s[-1], k + 1)
        v, o = [0.0], [0.0]
        for i in range(1, k):                    # prostokątna fala: odcinki ognia i poprzecznice
            v += [q[i], q[i]]
            o += [t.amp * ((i - 1) % 2), t.amp * (i % 2)]
        Q = off(v + [s[-1]], o + [t.amp * ((k - 1) % 2)])
    if t.snap:
        Q = np.round(Q / scale) * scale          # wierzchołki siatki leżą wtedy na osi okopu
    return Q[np.r_[True, np.hypot(*np.diff(Q, axis=0).T) > 0.1]]


def _noise(rng, shape, cell: int) -> np.ndarray:
    """Gładki szum od -1 do 1."""
    g = rng.uniform(-1, 1, (shape[0] // cell + 3, shape[1] // cell + 3))
    v, u = np.arange(shape[0]) / cell, np.arange(shape[1]) / cell
    i, j = v.astype(int), u.astype(int)
    fv, fu = (v - i)[:, None], (u - j)[None]
    fv, fu = fv * fv * (3 - 2 * fv), fu * fu * (3 - 2 * fu)
    return ((g[np.ix_(i, j)] * (1 - fu) + g[np.ix_(i, j + 1)] * fu) * (1 - fv)
            + (g[np.ix_(i + 1, j)] * (1 - fu) + g[np.ix_(i + 1, j + 1)] * fu) * fv)


def _paint(st, r0, c0, a, layer, texture, tint=None):
    out, b = [], 256
    for i in range(0, a.shape[0], b):
        for j in range(0, a.shape[1], b):
            q = a[i:i + b, j:j + b].astype(np.float32)
            if q.any():
                box = r0 + i, r0 + i + q.shape[0], c0 + j, c0 + j + q.shape[1]
                edit.apply_alpha(st, *box, q, layer, texture, tint)
                out.append(box)
    return out


def trench(st: edit.Stroke, pts, t: Trench, layer=None, texture=None, seed=0):
    """Kopie okop. Zwraca (prostokąt wysokości, prostokąty malowania)."""
    lv, rng = st.lv, np.random.default_rng(seed)
    P = trench_path(pts, t, lv.scale)
    if len(P) < 2:
        return None, []
    Q = np.concatenate([a + (b - a) * np.linspace(0, 1, max(int(np.hypot(*(b - a))), 1), endpoint=False)[:, None]
                        for a, b in zip(P[:-1], P[1:])] + [P[-1:]])
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
    half, soft = max(t.width, lv.scale) / 2, lv.scale
    pw = max(1.5, lv.scale)
    reach = half + 2 * soft + pw
    w = roads._along(Q, s, reach, lv.n, lv.scale, lv.half, 0.0)
    if w is None:
        return None, []
    r0, r1, c0, c1, D, S = w
    prof = roads.profile(lv, Q, s, 4.0)
    ramp = np.clip(np.minimum(s, s[-1] - s) / max(min(t.ramp, s[-1] / 3), 1e-3), 0, 1) if t.ramp > 0 else np.ones(len(s))
    st.touch("height", r0, r1, c0, c1)
    h, near = lv.height[r0:r1, c0:c1], np.isfinite(D)
    k = np.interp(S, s, ramp)
    n = _noise(rng, h.shape, 2)
    floor = np.interp(S, s, prof) - t.depth * k + n * t.rough * 0.5 * k
    f = np.clip((half + soft - D) / soft, 0, 1)
    dug = np.minimum(h, h + (floor - h) * f)
    bump = np.clip(1.25 - np.abs(D - (half + soft + pw / 2)) / (pw / 2 + soft / 2) , 0, 1)
    if t.sides != "both":
        L = Q + np.gradient(Q, axis=0)[:, ::-1] * [-0.3, 0.3]
        v = roads._along(L, s, reach + 1, lv.n, lv.scale, lv.half, 0.0)
        full = np.full((lv.n, lv.n), np.inf, np.float32)
        full[v[0]:v[1], v[2]:v[3]] = v[4]
        bump = bump * ((full[r0:r1, c0:c1] < D) == (t.sides == "left"))
    up = t.parapet * k * bump * (1 + n * min(t.rough * 2, 0.6)) * (f <= 0)
    h[near] = np.maximum(dug + up, 0)[near]
    lv.dirty.add("height")
    boxes = []
    if layer is not None or texture is not None:
        m = lv.color.shape[0]
        v = roads._along(Q, s, reach, m, lv.px, lv.half, 0.5)
        if v:
            q0, _, p0, _, D, S = v
            D = D + _noise(rng, D.shape, max(int(1.2 / lv.px), 1)) * 0.6
            k = np.interp(S, s, 0.35 + 0.65 * ramp)
            wide = half + soft + (pw if t.parapet > 0 else 0)
            boxes = _paint(st, q0, p0, np.clip((wide - D) / 1.5, 0, 1) * k, layer, texture)
            _paint(st, q0, p0, np.clip((half + soft * 0.6 - D) / 1.0, 0, 1) * k * 0.5, None, None, (48, 38, 28))
    return (r0, r1, c0, c1), boxes


@dataclass
class Crater:
    rmin: float = 2.5
    rmax: float = 6.0
    depth: float = 0.35         # głębokość jako część promienia
    rim: float = 0.10           # wał wokół leja jako część promienia
    rough: float = 0.25
    scorch: float = 0.6         # siła ciemnego śladu


def crater(st: edit.Stroke, x, z, r, c: Crater, layer=None, texture=None, seed=0):
    """Jeden lej o nieregularnym brzegu. Zwraca (prostokąt wysokości, prostokąt malowania)."""
    lv, rng = st.lv, np.random.default_rng(seed)
    ph, am = rng.uniform(0, 2 * np.pi, 5), rng.uniform(0.3, 1, 5) * c.rough / np.arange(2, 7) * 1.3
    wob = lambda a: 1 + sum(m * np.sin((i + 2) * a + p) for i, (m, p) in enumerate(zip(am, ph)))
    rect = None
    w = edit._window(lv.n, lv.scale, lv.half, x, z, r * 2.2, False)
    if w is not None:
        r0, r1, c0, c1, d = w
        X, Z = np.arange(c0, c1) * lv.scale - lv.half, np.arange(r0, r1)[:, None] * lv.scale - lv.half
        q = d / (r * wob(np.arctan2(Z - z, X - x)))
        fit = np.clip((r / lv.scale - 0.5) / 0.8, 0, 1)      # lej mniejszy od oczka siatki tylko malujemy
        bowl = np.where(q < 1, (q * q - 1) * c.depth * r + c.rim * r * q ** 4, c.rim * r * np.clip((2 - q), 0, 1) ** 2)
        st.touch("height", r0, r1, c0, c1)
        h = lv.height[r0:r1, c0:c1]
        h += (bowl * fit * (1 + _noise(rng, h.shape, 2) * c.rough * 0.4)).astype(np.float32)
        np.maximum(h, 0, out=h)
        lv.dirty.add("height")
        rect = r0, r1, c0, c1
    box = None
    if layer is not None or texture is not None:
        w = edit._window(lv.color.shape[0], lv.px, lv.half, x, z, r * 2.4, True)
        if w is not None:
            r0, r1, c0, c1, d = w
            X, Z = (np.arange(c0, c1) + 0.5) * lv.px - lv.half, (np.arange(r0, r1)[:, None] + 0.5) * lv.px - lv.half
            a = np.arctan2(Z - z, X - x)
            rays = 1 + 0.35 * np.sin(a * rng.integers(7, 12) + ph[0]) * np.sin(a * rng.integers(3, 6) + ph[1])
            q = d / (r * wob(a)) + _noise(rng, d.shape, max(int(r * 0.25 / lv.px), 1)) * 0.18
            edit.apply_alpha(st, r0, r1, c0, c1, np.clip((1.45 * rays - q) / 0.45, 0, 1).astype(np.float32), layer, texture)
            if c.scorch > 0:
                edit.apply_alpha(st, r0, r1, c0, c1, (np.clip((1.25 * rays - q) / 1.0, 0, 1) * c.scorch).astype(np.float32),
                                 None, None, (34, 28, 23))
            box = r0, r1, c0, c1
    return rect, box


class CraterBrush:
    """Rozrzuca leje w obrębie pędzla tak, żeby nie wpadały na siebie."""

    def __init__(self, c: Crater, spacing: float, seed: int):
        self.c, self.spacing, self.rng, self.done = c, spacing, np.random.default_rng(seed), []

    def dab(self, st, x, z, radius, layer=None, texture=None, tries=12):
        out = []
        for _ in range(tries if radius > self.c.rmin else 1):
            r = self.c.rmin + (self.c.rmax - self.c.rmin) * self.rng.random() ** 2       # małych jest więcej
            a, d = self.rng.uniform(0, 2 * np.pi), max(radius - r * 0.5, 0) * self.rng.random() ** 0.5
            p = x + d * np.cos(a), z + d * np.sin(a)
            if max(map(abs, p)) > st.lv.half or any(
                    np.hypot(p[0] - q[0], p[1] - q[1]) < (r + q[2]) * self.spacing for q in self.done):
                continue
            self.done.append((*p, r))
            out.append(crater(st, *p, r, self.c, layer, texture, int(self.rng.integers(1 << 31))))
        return out
