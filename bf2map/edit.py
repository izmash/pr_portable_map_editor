"""Pędzle terenu i tekstur oraz cofanie zmian."""
from __future__ import annotations

import numpy as np

from .level import Level

TILE = 128


class Stroke:
    """Jedno pociągnięcie: zapamiętuje kafelki tablic przed pierwszą zmianą."""

    def __init__(self, lv: Level):
        self.lv, self.before, self.after, self.extra = lv, {}, {}, None

    def touch(self, name: str, r0: int, r1: int, c0: int, c1: int) -> None:
        a = getattr(self.lv, name)
        for i in range(r0 // TILE, (r1 - 1) // TILE + 1):
            for j in range(c0 // TILE, (c1 - 1) // TILE + 1):
                if (name, i, j) not in self.before:
                    self.before[name, i, j] = a[i * TILE:(i + 1) * TILE, j * TILE:(j + 1) * TILE].copy()

    def finish(self) -> "Stroke":
        for (name, i, j) in self.before:
            self.after[name, i, j] = getattr(self.lv, name)[i * TILE:(i + 1) * TILE, j * TILE:(j + 1) * TILE].copy()
        return self

    def apply(self, undo: bool) -> list[tuple[str, int, int, int, int]]:
        """Przywraca stan i zwraca zmienione prostokąty."""
        out = []
        for (name, i, j), img in (self.before if undo else self.after).items():
            h, w = img.shape[:2]
            r, c = i * TILE, j * TILE
            getattr(self.lv, name)[r:r + h, c:c + w] = img
            if name in self.lv.dirty_tiles:
                self.lv.mark_px(name, r, r + h, c, c + w)
            elif name == "sec_height":
                self.lv.dirty.add("secondary")
            else:
                self.lv.dirty.add(name)
            out.append((name, r, r + h, c, c + w))
        return out

    @property
    def bytes(self) -> int:
        return sum(a.nbytes for a in self.before.values()) * 2


class History:
    LIMIT = 1_500_000_000      # bajtów

    def __init__(self):
        self.undo_stack: list[Stroke] = []
        self.redo_stack: list[Stroke] = []

    def push(self, s: Stroke) -> None:
        self.undo_stack.append(s.finish())
        self.redo_stack.clear()
        while len(self.undo_stack) > 1 and sum(x.bytes for x in self.undo_stack) > self.LIMIT:
            self.undo_stack.pop(0)

    def undo(self) -> Stroke | None:
        if not self.undo_stack:
            return None
        s = self.undo_stack.pop()
        self.redo_stack.append(s)
        return s

    def redo(self) -> Stroke | None:
        if not self.redo_stack:
            return None
        s = self.redo_stack.pop()
        self.undo_stack.append(s)
        return s


def falloff(d: np.ndarray, radius: float, hardness: float) -> np.ndarray:
    """1 w środku, 0 na brzegu. hardness 0-1 to część promienia z pełną siłą."""
    t = np.clip((radius - d) / max(radius * (1 - hardness), 1e-6), 0, 1)
    return (t * t * (3 - 2 * t)).astype(np.float32)


def _window(n, step, half, x, z, radius, centers):
    off = 0.5 if centers else 0.0
    c0 = max(int(np.floor((x - radius + half) / step - off)), 0)
    c1 = min(int(np.ceil((x + radius + half) / step - off)) + 1, n)
    r0 = max(int(np.floor((z - radius + half) / step - off)), 0)
    r1 = min(int(np.ceil((z + radius + half) / step - off)) + 1, n)
    if r0 >= r1 or c0 >= c1:
        return None
    X = (np.arange(c0, c1) + off) * step - half
    Z = (np.arange(r0, r1) + off) * step - half
    return r0, r1, c0, c1, np.hypot(X[None] - x, Z[:, None] - z)


def _weight(w, step, half, x, z, radius, hardness, centers, tip) -> np.ndarray:
    """How strongly the brush works in the window w: round, or with the shape tip (brushes.Tip)."""
    r0, r1, c0, c1, d = w
    if tip is None:
        return falloff(d, radius, hardness)
    off = 0.5 if centers else 0.0
    X, Z = (np.arange(c0, c1) + off) * step - half, (np.arange(r0, r1) + off) * step - half
    return tip.weight(X[None] - x, Z[:, None] - z, radius, step)


def _reach(radius, tip) -> float:
    return radius if tip is None else radius * 1.415       # the corners of a turned picture


def _blur(a: np.ndarray) -> np.ndarray:
    p = np.pad(a, 1, mode="edge")
    p = (p[:-2] + 2 * p[1:-1] + p[2:]) / 4
    return (p[:, :-2] + 2 * p[:, 1:-1] + p[:, 2:]) / 4


def sculpt(st: Stroke, mode: str, x, z, radius, strength, hardness, target=0.0, dt=1 / 60, seed=0, tip=None):
    """mode: raise, lower, smooth, flatten, noise. Siła w m/s dla raise/lower/noise."""
    lv = st.lv
    rect = shape(st, "height", lv.height, lv.scale, lv.half, mode, x, z, radius, strength, hardness, target, dt, seed, tip)
    if rect:
        lv.dirty.add("height")
    return rect


def shape(st: Stroke, name: str, a: np.ndarray, step: float, half: float, mode: str, x, z, radius, strength, hardness, target, dt, seed, tip=None):
    """The sculpting brush on any height grid. name: the field of the level that holds the grid a."""
    w = _window(a.shape[0], step, half, x, z, _reach(radius, tip), False)
    if w is None:
        return None
    r0, r1, c0, c1, d = w
    st.touch(name, r0, r1, c0, c1)
    f = _weight(w, step, half, x, z, radius, hardness, False, tip)
    h = a[r0:r1, c0:c1]
    if mode in ("raise", "lower"):
        h += f * (strength * dt * (1 if mode == "raise" else -1))
    elif mode == "smooth":
        k = min(strength * dt, 1.0)
        src = a[max(r0 - 1, 0):r1 + 1, max(c0 - 1, 0):c1 + 1]
        s = src
        for _ in range(4):
            s = _blur(s)
        s = s[r0 - max(r0 - 1, 0):, c0 - max(c0 - 1, 0):][:r1 - r0, :c1 - c0]
        h += (s - h) * f * k
    elif mode == "flatten":
        h += (target - h) * f * min(strength * dt, 1.0)
    elif mode == "noise":
        rng = np.random.default_rng(seed)
        g = rng.standard_normal(((r1 - r0) // 3 + 3, (c1 - c0) // 3 + 3)).astype(np.float32)
        g = np.kron(_blur(g), np.ones((3, 3), np.float32))[:r1 - r0, :c1 - c0]
        h += g * f * strength * dt
    else:
        raise ValueError(mode)
    np.maximum(h, 0, out=h)
    return r0, r1, c0, c1


def ramp(st: Stroke, a, b, width, hardness=0.5, ends=None):
    """An even slope from point a to b: (x, z), e.g. for a road. ends: their heights, None: as the ground is there."""
    lv = st.lv
    rect = slope(st, "height", lv.height, lv.scale, lv.half, a, b, *(ends or (float(lv.height_at(*p)) for p in (a, b))), width, hardness)
    if rect:
        lv.dirty.add("height")
    return rect


def slope(st: Stroke, name: str, grid: np.ndarray, step: float, half: float, a, b, ha: float, hb: float, width, hardness):
    """The slope on any height grid, see shape()."""
    n = grid.shape[0]
    ax, az = a
    dx, dz = b[0] - ax, b[1] - az
    L2 = dx * dx + dz * dz
    if L2 < 1e-6:
        return None
    ij = lambda v: (v + half) / step
    c0, c1 = max(int(ij(min(ax, b[0]) - width)), 0), min(int(ij(max(ax, b[0]) + width)) + 2, n)
    r0, r1 = max(int(ij(min(az, b[1]) - width)), 0), min(int(ij(max(az, b[1]) + width)) + 2, n)
    if c0 >= c1 or r0 >= r1:
        return None
    X = np.arange(c0, c1) * step - half
    Z = np.arange(r0, r1)[:, None] * step - half
    t = np.clip(((X - ax) * dx + (Z - az) * dz) / L2, 0, 1)
    f = falloff(np.hypot(X - ax - t * dx, Z - az - t * dz), width, hardness)
    st.touch(name, r0, r1, c0, c1)
    h = grid[r0:r1, c0:c1]
    h += ((ha + (hb - ha) * t) - h) * f
    return r0, r1, c0, c1


_rng = np.random.default_rng()


def _blend_weights(w: np.ndarray, layer: int, a: np.ndarray) -> None:
    f = w.astype(np.float32) * (1 - a[..., None])
    new = np.floor(f).astype(np.uint8)
    new[..., layer] = 0
    new[..., layer] = 255 - new.sum(-1, dtype=np.int32)
    w[:] = new


def paint(st: Stroke, x, z, radius, strength, hardness, layer=None, texture=None, tint=None, mask=None, tip=None):
    """Maluje warstwę (detailmap) i/albo kolor. mask: dodatkowa funkcja (X, Z) -> 0..1."""
    lv = st.lv
    n = lv.color.shape[0]
    w = _window(n, lv.px, lv.half, x, z, _reach(radius, tip), True)
    if w is None:
        return None
    r0, r1, c0, c1, d = w
    a = _weight(w, lv.px, lv.half, x, z, radius, hardness, True, tip) * float(np.clip(strength, 0, 1))
    if mask is not None:
        a = a * mask((np.arange(c0, c1) + 0.5) * lv.px - lv.half, (np.arange(r0, r1) + 0.5) * lv.px - lv.half)
    apply_alpha(st, r0, r1, c0, c1, a, layer, texture, tint)
    return r0, r1, c0, c1


def apply_alpha(st: Stroke, r0, r1, c0, c1, a, layer=None, texture=None, tint=None) -> None:
    lv = st.lv
    if layer is not None:
        st.touch("weights", r0, r1, c0, c1)
        _blend_weights(lv.weights[r0:r1, c0:c1], layer, a)
        lv.mark_px("weights", r0, r1, c0, c1)
        k = lv.color.shape[0] / (lv.n - 1)
        m = (int(r0 / k), min(int(r1 / k) + 2, lv.n), int(c0 / k), min(int(c1 / k) + 2, lv.n))
        st.touch("mat", *m)
        lv.update_materials(*m)
    if texture is not None or tint is not None:
        st.touch("color", r0, r1, c0, c1)
        dst = lv.color[r0:r1, c0:c1]
        if texture is not None:
            th, tw = texture.shape[:2]
            src = texture[np.ix_(np.arange(r0, r1) % th, np.arange(c0, c1) % tw)].astype(np.float32)
        else:
            src = np.array(tint, np.float32)
        new = dst + (src - dst) * a[..., None]
        # zwykłe zaokrąglanie gubi małe przyrosty, więc słaby pędzel nigdy nie dochodziłby do wybranego koloru
        dst[:] = np.floor(new + _rng.random(a.shape, np.float32)[..., None] * .9998).clip(0, 255).astype(np.uint8) if tint is not None else np.rint(new).astype(np.uint8)
        lv.mark_px("color", r0, r1, c0, c1)


def terrain_mask(lv: Level, slope=None, height=None, at=None, e: float = 0.0):
    """Funkcja (X, Z) -> 0..1: tylko zbocza o danym nachyleniu (stopnie) i dany zakres wysokości (metry).
    at: skąd brać wysokość, e: krok w metrach do liczenia nachylenia (domyślnie sama mapa)."""
    at, e = at or lv.height_at, e or lv.scale

    def band(v, lo, hi, soft):
        return np.clip((v - lo) / soft + 0.5, 0, 1) * np.clip((hi - v) / soft + 0.5, 0, 1)

    def f(X, Z):
        X, Z = np.meshgrid(X, Z)
        m = np.ones(X.shape, np.float32)
        if slope:
            gx = (at(X + e, Z) - at(X - e, Z)) / (2 * e)
            gz = (at(X, Z + e) - at(X, Z - e)) / (2 * e)
            m = m * band(np.degrees(np.arctan(np.hypot(gx, gz))), *slope, 3.0)
        if height:
            m = m * band(at(X, Z), *height, 1.0)
        return m.astype(np.float32)
    return f


def paint_everywhere(st: Stroke, mask, strength=1.0, layer=None, texture=None, tint=None, block=256) -> int:
    """Nakłada warstwę na całą mapę tam, gdzie pozwala maska. Zwraca procent zmienionej powierzchni."""
    lv, n, done = st.lv, st.lv.color.shape[0], 0.0
    ax = (np.arange(n) + 0.5) * lv.px - lv.half
    for r in range(0, n, block):
        for c in range(0, n, block):
            a = mask(ax[c:c + block], ax[r:r + block]) * strength
            if a.any():
                apply_alpha(st, r, r + a.shape[0], c, c + a.shape[1], a, layer, texture, tint)
                done += float(a.sum())
    return round(100 * done / n / n)


def polygon_alpha(lv: Level, pts, feather: float = 1.0):
    """Maska wielokąta na siatce colormapy: (r0, r1, c0, c1, alfa)."""
    P = np.asarray(pts, float)
    n = lv.color.shape[0]
    ij = lambda v: int((v + lv.half) / lv.px)
    c0, c1 = max(ij(P[:, 0].min() - feather), 0), min(ij(P[:, 0].max() + feather) + 2, n)
    r0, r1 = max(ij(P[:, 1].min() - feather), 0), min(ij(P[:, 1].max() + feather) + 2, n)
    if r0 >= r1 or c0 >= c1:
        return None
    X, Z = np.meshgrid((np.arange(c0, c1) + 0.5) * lv.px - lv.half, (np.arange(r0, r1) + 0.5) * lv.px - lv.half)
    s = polygon_distance(X, Z, P)
    return r0, r1, c0, c1, np.clip(s / feather + 0.5, 0, 1).astype(np.float32)


def polygon_distance(X, Z, P) -> np.ndarray:
    """Odległość od brzegu wielokąta: dodatnia wewnątrz, ujemna na zewnątrz."""
    P = np.asarray(P, float)
    inside = np.zeros(np.shape(X), bool)
    dist = np.full(np.shape(X), np.inf)
    for (x1, z1), (x2, z2) in zip(P, np.roll(P, -1, 0)):
        dx, dz = x2 - x1, z2 - z1
        t = np.clip(((X - x1) * dx + (Z - z1) * dz) / max(dx * dx + dz * dz, 1e-9), 0, 1)
        dist = np.minimum(dist, np.hypot(X - x1 - t * dx, Z - z1 - t * dz))
        if z1 != z2:
            inside ^= ((z1 > Z) != (z2 > Z)) & (X < (Z - z1) * dx / dz + x1)
    return np.where(inside, dist, -dist)
