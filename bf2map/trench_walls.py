"""Trenches from single walls: PR's own set, Ason's and the Ukrainian one.

These models are one side of a trench each: boards or earth with a bank behind them. Two rows stand face to face along
the drawn line and the floor between them is dug in the terrain. Heights of a wall are counted from the old ground level,
`ground` is where that level lies in the model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import edit, trenches as T
from .trenches import Part, Piece, _dir, _wrap

FILE = Path(__file__).parent / "trench_kit" / "walls.npz"
RAMP = 0.42                     # fall of the way down
SHARP = 50                      # from this turn on the banks of two walls would stick out into the trench
STYLES = {"round": "Rounded bends", "angular": "Angular bends"}


@dataclass(frozen=True)
class Wall:
    back: float                  # where the bank lies, degrees from the model's x towards its z
    face: tuple                  # middle of the front, model x and z
    ground: float                # height of the old ground level in the model
    length: float = 0.0          # width of the front


@dataclass(frozen=True)
class Set:
    label: str
    walls: tuple                 # longest first
    width: float
    depth: float
    deepest: float
    caps: dict
    versions: dict = field(default_factory=lambda: {"": "normal"})
    corner: tuple = ()           # (model, length of an arm) for right angles
    wedge: tuple = ()            # (model,): fills the gap between the banks outside a bend
    own: dict = field(default_factory=dict)      # sets of the user, see trench_own.py: model -> (Wall, its surface)
    whole: bool = False          # its models are sections with a floor and both banks
    names: dict = field(default_factory=dict)    # how the mod spells them

    def wall(self, name: str) -> Wall:
        return self.own[name][0] if self.own else _W[name]


_W = {
    "trench_15m": Wall(90, (0, 0), 1.6, 15.4), "trench_5m": Wall(90, (0, 0), 1.6, 5.15),
    "trench_end": Wall(180, (0, 0), 1.6, 2.9), "trench_corner": Wall(225, (0, 1.5), 1.6),
    "ason_trench_10m": Wall(0, (-3.05, 0), .70, 10.0), "ason_trench_5m": Wall(0, (-3.05, 0), .68, 5.0),
    "ason_trench_corner": Wall(45, (-3.05, -3.05), .70), "ason_trench_corner_inverted": Wall(-45, (-3.0, 3.1), .62),
    "ason_trench_bunker": Wall(0, (-2.1, -.1), -.45, 6.2),
    "ukraine_trench_4m": Wall(90, (0, -1.0), 0, 4.1), "ukraine_mg_nest_sandbags": Wall(90, (0, -1.1), 0, 4.1),
}
SETS = {
    "pr": Set("PR trenches", ("trench_15m", "trench_5m"), 3.0, 1.15, 1.5, {"cap": "trench_end"},
              {"_v2": "dark earth", "_v1": "light earth"}, ("trench_corner", 3.2), ("trench_end",)),
    "ason": Set("Ason's trenches", ("ason_trench_10m", "ason_trench_5m"), 1.5, .9, 1.6,
                {"cap": "ason_trench_5m", "bunker": "ason_trench_bunker"}, corner=("ason_trench_corner", 6.1),
                wedge=("ason_trench_corner_inverted",)),
    "ukraine": Set("Ukrainian trenches", ("ukraine_trench_4m",), 2.0, 1.2, 2.5,
                   {"cap": "ukraine_trench_4m", "nest": "ukraine_mg_nest_sandbags"}, wedge=("ukraine_trench_4m",)),
}
OWN: dict = {}                  # models of all the user's sets
_ENDS = {"ramp": "Ramp down", "cap": "Dead end", "bunker": "Bunker", "nest": "MG nest", "": "Open"}


def ends(kit: str) -> dict[str, str]:
    return {k: v for k, v in _ENDS.items() if k in ("", "ramp") or k in SETS[kit].caps}


def first_model(kit: str) -> str:
    s = SETS[kit]
    return s.walls[-1] + next(iter(s.versions))


def base_name(name: str) -> str | None:
    n = name.lower()
    n = n[:-3] if n.startswith("trench_") and n[-3:] in ("_v1", "_v2") else n
    return n if n in _W else name.lower() if name.lower() in OWN else None


@lru_cache(1)
def _surface() -> dict[str, np.ndarray]:
    """Top of the earth of each model: x, z, height."""
    with np.load(FILE) as f:
        return {k: f[k].astype(float) for k in f.files}


def _hull(P) -> np.ndarray:
    P = sorted(map(tuple, np.round(P, 3)))

    def half(Q):
        h = []
        for p in Q:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return np.array(half(P) + half(P[::-1]))


@lru_cache(256)
def part(name: str, depth: float, strip: float | None = None, own: bool = False, whole: bool = False) -> Part:
    """Shape of a wall for the terrain: a strip of floor in front of it, earth under its bank, ground over its far edge."""
    w, p = OWN[name] if own else (_W[name], _surface()[name])
    p = p.copy()
    p[:, 2] -= w.ground
    away = (p[:, :2] - w.face) @ _dir(w.back)
    if whole:
        along = (p[:, :2] - w.face) @ _dir(w.back + 90)
        # soil covers the outer edges of the banks, and the parts of them that go on under the ground do not push it down
        q = np.abs(away if w.length else along)
        rim = q.max() - q if w.length else np.minimum(q.max() - q, away.max() - away)
        joint = np.abs(along) > w.length / 2 - .4 if w.length else away < .4
        return Part(np.zeros((0, 3)), _hull(p[:, :2]), p[(rim > 1) | (p[:, 2] > .2)], p[(rim < .6) & ~joint & (p[:, 2] > -.3) & (p[:, 2] < .1)], w.ground)
    low = p[(p[:, 2] < 0) & (p[:, 2] > -.3) & (away > 1.6)]
    under = p[(p[:, 2] > .08) | (away < 1)]
    if name == "ason_trench_bunker" and not own:
        a, b = np.meshgrid(np.arange(-3, 1.9, .5), np.arange(-1.2, 1.9, .5))
        on = (a > -2) | (np.abs(b + .1) < .6)
        floor = np.column_stack([a[on], b[on]])
    elif w.length:
        half = w.length / 2 if strip is None else min(strip, w.length / 2)
        a, b = np.meshgrid(np.linspace(-half, half, max(int(half * 4), 3)), (.1, .5, .9))
        floor = np.asarray(w.face) + a.reshape(-1, 1) * _dir(w.back + 90) - b.reshape(-1, 1) * _dir(w.back)
    else:
        floor = np.zeros((0, 2))
    under = np.vstack([under, np.column_stack([floor, np.full(len(floor), -depth)])])
    return Part(np.zeros((0, 3)), _hull(p[:, :2]), under, low, w.ground if own or name != "ason_trench_bunker" else depth - 1.35)


def _floor(length: float, width: float, a: float, b: float) -> Part:
    """Dug floor from x = 0 to length, a metres deep at the beginning and b at the end."""
    h = width / 2
    x, y = np.meshgrid(np.linspace(0, length, max(int(length * 2), 2) + 1), np.linspace(-h + .05, h - .05, max(int(width * 2), 2) + 1))
    x, y = x.ravel(), y.ravel()
    box = np.array([(0, -h), (length, -h), (length, h), (0, h)], float)
    return Part(np.array([(0, 0, 180), (length, 0, 0)], float), box, np.column_stack([x, y, -(a + (b - a) * x / length)]), np.zeros((0, 3)))


# ---------------------------------------------------------------- lines
def _lengths(P) -> np.ndarray:
    return np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]


def _cut(P, a: float, b: float) -> np.ndarray:
    """Part of a polyline from a to b metres."""
    s = _lengths(P)
    a, b = max(a, 0), min(b, s[-1])
    t = np.r_[a, s[(s > a + 1e-6) & (s < b - 1e-6)], b]
    return np.column_stack([np.interp(t, s, P[:, k]) for k in (0, 1)])


def _angles(P) -> np.ndarray:
    d = np.diff(P, axis=0)
    return np.degrees(np.arctan2(d[:, 1], d[:, 0]))


def _offset(P, w: float, side: int) -> np.ndarray:
    """Line w metres to the left (side 1) or right (-1), without the loops it makes inside tight bends."""
    n = _dir(_angles(P) + 90 * side)
    m = n[:-1] + n[1:]
    k = np.maximum((m ** 2).sum(1), .35)
    Q = np.vstack([P[:1] + n[:1] * w, P[1:-1] + m * (2 * w / k)[:, None], P[-1:] + n[-1:] * w])
    a, b = P[:-1], np.diff(P, axis=0)
    t = np.clip(((Q[:, None] - a) * b).sum(-1) / (b ** 2).sum(-1), 0, 1)
    far = np.hypot(*(Q[:, None] - a - t[..., None] * b).transpose(2, 0, 1)).min(1)
    Q = Q[far > w - .08]
    return Q[np.r_[True, np.hypot(*np.diff(Q, axis=0).T) > .05]]


def _cover(P, sizes) -> list[tuple[int, np.ndarray, np.ndarray]]:
    """Walls standing end to end along a line: (which size, from, to). The last one goes back over the one before it."""
    s = _lengths(P)
    if s[-1] < .6:
        return []
    t = np.arange(0, s[-1], .1)
    Q = np.vstack([np.column_stack([np.interp(t, s, P[:, k]) for k in (0, 1)]), P[-1:]])
    out, i = [], 0
    while i < len(Q) - 1:
        d = np.hypot(*(Q[i:] - Q[i]).T)
        for k, size in enumerate(sizes):
            hit = np.flatnonzero(d >= size)
            if not len(hit):
                continue
            j = i + int(hit[0])
            u = (Q[j] - Q[i]) / d[hit[0]]
            off = np.abs((Q[i:j + 1] - Q[i]) @ (-u[1], u[0])).max()
            if off < .3 or k == len(sizes) - 1:
                out.append((k, Q[i], Q[i] + u * size))
                i = j
                break
        else:
            if d[-1] > .5 or not out:                        # the rest is shorter than a wall
                k = len(sizes) - 1
                back = np.hypot(*(Q[:i + 1] - Q[-1]).T)
                near = np.flatnonzero(back >= sizes[k])
                a = Q[near[-1]] if len(near) else Q[0] if i else None
                u = Q[-1] - (Q[i] if a is None else a)
                u /= np.hypot(*u)
                c = (Q[i] + Q[-1]) / 2 if a is None else Q[-1] - u * sizes[k] / 2
                out.append((k, c - u * sizes[k] / 2, c + u * sizes[k] / 2))
            break
    return out


# ---------------------------------------------------------------- planning
class _Layout:
    def __init__(self, o, P, ground):
        self.o, self.s, self.P = o, SETS[o.kit], P
        self.t = _lengths(P)
        k = max(int(self.t[-1] / 4), 1) + 1
        self.at = np.linspace(0, self.t[-1], k)
        self.h = np.array([ground(self.point(t))[0] for t in self.at])
        self.out: list[Piece] = []

    def point(self, t) -> np.ndarray:
        return np.array([np.interp(t, self.t, self.P[:, k]) for k in (0, 1)])

    def height(self, p) -> float:
        """Ground level at the nearest place of the middle line, so both sides of the trench are level."""
        a, b = self.P[:-1], np.diff(self.P, axis=0)
        t = np.clip(((p - a) * b).sum(-1) / (b ** 2).sum(-1), 0, 1)
        i = int(np.hypot(*(p - a - t[:, None] * b).T).argmin())
        return float(np.interp(self.t[i] + t[i] * np.hypot(*b[i]), self.at, self.h))

    def put(self, name: str, back: float, p, slope=(0.0, 0.0), h=None, strip=None) -> None:
        w = self.s.wall(name)
        shape = part(name, self.o.depth, strip, bool(self.s.own), self.s.whole)
        R = T._basis(back - w.back, slope)
        y = self.height(np.asarray(p)) if h is None else h
        pos = np.array([p[0], y, p[1]]) - R @ (w.face[0], 0, w.face[1])
        self.out.append(Piece(self.s.names.get(name, name) + self.o.version, R, pos, shape))

    def wall(self, name: str, a, b, side: int, behind=0.0) -> None:
        u = b - a
        size = np.hypot(*u)
        u /= size
        ha, hb = self.height(a), self.height(b)
        back = math.degrees(math.atan2(u[1], u[0])) + 90 * side
        self.put(name, back, (a + b) / 2 + _dir(back) * behind, u * float(np.clip((hb - ha) / size, -.45, .45)), (ha + hb) / 2)

    def side(self, P, side: int) -> None:
        s, w = self.s, self.o.width / 2
        Q = _offset(P, w, side)
        if len(Q) < 2:
            return
        k = _angles(Q)
        turn = _wrap(np.diff(k))
        at = np.flatnonzero(np.abs(turn) > SHARP) + 1
        runs = [Q[i:j + 1] for i, j in zip(np.r_[0, at], np.r_[at, len(Q) - 1])]
        L = [_lengths(r)[-1] for r in runs]
        trim = [[0.0, 0.0] for _ in runs]
        short = s.wall(s.walls[-1]).length
        for n, i in enumerate(at):
            a = float(turn[i - 1])
            middle = k[i] - a / 2                            # direction half way through the bend
            inner = a * side > 0
            room = min(L[n] / (2 if n else 1), L[n + 1] / (2 if n + 1 < len(at) else 1))
            if not inner:
                if s.wedge and 55 < abs(a) < 125:
                    self.put(s.wedge[0], middle + 90 * side, Q[i], strip=.1)
            elif s.corner and abs(abs(a) - 90) <= 12 and room > s.corner[1]:
                self.put(s.corner[0], middle + 90 * side, Q[i])
                trim[n][1] = trim[n + 1][0] = s.corner[1]
            else:                                            # a wall across the corner makes two gentler bends of it
                c = short / 2 / math.cos(math.radians(min(abs(a), 150) / 2))
                if room > c:
                    trim[n][1] = trim[n + 1][0] = c
                    self.wall(s.walls[-1], Q[i] - _dir(k[i - 1]) * c, Q[i] + _dir(k[i]) * c, side)
        for r, size, (a, b) in zip(runs, L, trim):
            if size - a - b > .3:
                self.row(_cut(r, a, size - b), side)

    def row(self, P, side: int) -> None:
        names = self.s.walls
        found = _cover(P, [self.s.wall(n).length - .1 * self.s.whole for n in names])          # in bends sections must overlap a little
        for i, (k, a, b) in enumerate(found):
            tail = i == len(found) - 1 and i and np.hypot(*(a - found[i - 1][2])) > .3
            self.wall(names[k], a, b, side, .05 if tail else 0)          # overlapping boards would flicker

    def sections(self, P) -> None:
        """Whole sections one after another along the middle line."""
        self.row(P, 1)

    def end(self, kind: str, start: bool) -> None:
        P = self.P if start else self.P[::-1]
        p, out = P[0], math.degrees(math.atan2(*(P[0] - P[1])[::-1]))
        if kind in self.s.caps:
            self.put(self.s.caps[kind], out, p, strip=self.o.width / 2)

    def floor(self, ramps) -> None:
        w, d, total = self.o.width, self.o.depth, self.t[-1]
        s, k = self.t, _angles(self.P)
        turn = np.r_[0, np.abs(_wrap(np.diff(k))), 0]
        long = np.where(turn > 20, w / 2 * np.tan(np.radians(np.minimum(turn, 100) / 2)), 0)
        r = d / RAMP
        deep = lambda t: d * min(1, t / r if ramps[0] else 1, (total - t) / r if ramps[1] else 1)
        for i in range(len(k)):
            stops = [s[i], *(q for q in (r * ramps[0], total - r * ramps[1]) if s[i] + .1 < q < s[i + 1] - .1), s[i + 1]]
            for a, b in zip(stops[:-1], stops[1:]):
                n = max(math.ceil((b - a) / 4), 1)
                if self.s.whole and not (ramps[0] and b <= r + .01 or ramps[1] and a >= total - r - .01):
                    continue                                 # sections have their own floor
                for u, v in zip(np.linspace(a, b, n + 1)[:-1], np.linspace(a, b, n + 1)[1:]):
                    u0, v0 = u - long[i] * (u == s[i]), v + long[i + 1] * (v == s[i + 1])
                    if v0 - u0 < .05:
                        continue
                    ha, hb = np.interp([u, v], self.at, self.h)
                    q = self.point(u) - _dir(k[i]) * (u - u0)
                    self.out.append(Piece("", T._basis(k[i], _dir(k[i]) * (hb - ha) / max(v - u, .5)), np.array([q[0], ha, q[1]]),
                                          _floor(v0 - u0, w, deep(u), deep(v))))


def _hidden(walls: list[Piece]) -> None:
    """Edges that lie under the bank of another wall need no soil over them."""
    C = np.array([q.outline.mean(0) for q in walls])
    r = np.array([np.hypot(*(q.outline - c).T).max() for q, c in zip(walls, C)])
    rim = [q.world(q.part.edge)[:, [0, 2]] for q in walls]
    for i, q in enumerate(walls):
        show = np.ones(len(rim[i]), bool)
        for j in np.flatnonzero(np.hypot(*(C - C[i]).T) < r + r[i]):
            if j != i:
                show &= edit.polygon_distance(rim[i][:, 0], rim[i][:, 1], walls[j].outline) < .1
        q.shape = replace(q.shape, edge=q.shape.edge[show])


def plan(lv, objs, pts, o) -> T.Plan | None:
    """Two rows of walls along a line. Changes nothing on the map."""
    pts = np.asarray(pts, float).reshape(-1, 2)
    if len(pts) < 2 or np.hypot(*np.diff(pts, axis=0).T).sum() < 6:
        return None
    P = pts[np.r_[True, np.hypot(*np.diff(pts, axis=0).T) > .5]]
    if o.style != "angular":
        P = T.rounded(P)
        t = _lengths(P)                                      # a bend is made of steps about a metre long
        P = np.column_stack([np.interp(np.linspace(0, t[-1], max(int(t[-1]), 2) + 1), t, P[:, k]) for k in (0, 1)])
    old = {i: q for i, q in T.existing(objs, True).items() if (np.abs(q.pos[[0, 2]] - (P.min(0) + P.max(0)) / 2) < np.ptp(P, axis=0) / 2 + 60).all()}
    lay = _Layout(o, P, T._ground(lv, old))
    ramps = [int(k == "ramp") for k in (o.start, o.end)]
    r, total = o.depth / RAMP, lay.t[-1]
    if sum(ramps) * r > total - 4:
        return None
    body = _cut(P, ramps[0] * r, total - ramps[1] * r)
    if lay.s.whole:
        lay.sections(body)
    for side in () if lay.s.whole else (1, -1):
        lay.side(body, side)
    lay.end(o.start, True)
    lay.end(o.end, False)
    solid = len(lay.out)
    _hidden(lay.out)
    lay.floor(ramps)
    out = T.Plan(lay.out, length=total)
    steep = max(np.hypot(*q.slope) for q in lay.out[:solid]) if solid else 0
    if steep > T.STEEP:
        out.notes.append("Steep ({0:.0f}°): better run the trench across the slope".format(math.degrees(math.atan(steep))))
    c = np.array([lay.point(t) for t in np.arange(1, total, 1.0)])
    if any((edit.polygon_distance(c[:, 0], c[:, 1], q.outline) > .4).any() for q in old.values()):
        out.notes.append("The line runs through an existing trench. These sets make no junctions: delete the walls that stand in the way")
    return out


def make(models: Path) -> None:
    """Rebuilds walls.npz from the models: python -m bf2map.trench_walls <mod>/objects/staticobjects"""
    from . import trench_data
    files = {f.stem.lower(): f for d in ("pr/trench", "ason_test/trenches_v2") for f in (models / d).rglob("*.staticmesh")}
    out = {}
    for n in _W:
        p = trench_data.top(files.get(n) or files[n + "_v1"], .5, None)
        out[n] = p.astype(np.float32)
        print(n, len(p), p.min(0).round(2), p.max(0).round(2))
    np.savez_compressed(FILE, **out)


if __name__ == "__main__":
    import sys
    make(Path(sys.argv[1]))
