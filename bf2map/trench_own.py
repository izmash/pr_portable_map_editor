"""Trench sets put together by the user from any models of the mod.

A piece is either one side of a trench, like PR's walls, or a whole section with the floor and both banks. The program measures the model
and the user may correct it. The sets lie in the settings of the program and work like the built-in ones in trench_walls.py.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import staticmesh as sm, trench_data, trench_walls as tw
from .trenches import _dir, _wrap

ROLES = {"straight": "Straight piece", "corner": "Corner, 90°", "cap": "Dead end", "nest": "Nest or bunker at the end"}
KINDS = {"walls": "Single walls, one row on each side", "whole": "Whole sections with the floor and both banks"}
KEY = "own:"


@dataclass
class Model:
    """One model of a set, in its own coordinates."""
    name: str
    role: str = "straight"
    back: float = 90.0              # walls: towards the bank; whole sections: across the trench; degrees from x towards z
    face: tuple = (0.0, 0.0)        # middle of the front, or of the section
    ground: float = 0.0             # height of the old ground level
    length: float = 4.0


@dataclass
class OwnSet:
    label: str = "My trenches"
    kind: str = "walls"
    width: float = 2.0
    depth: float = 1.2
    models: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return KEY + self.label.lower()

    def problem(self) -> str:
        """What is missing, empty when the set can be used."""
        if not self.label.strip():
            return "Give the set a name."
        if not any(m.role == "straight" for m in self.models):
            return "Add at least one straight piece."
        names = [m.name.lower() for m in self.models]
        if len(set(names)) < len(names):
            return "Every model may be in the set only once."
        return next((f"{m.name}: the length must be at least 0.5 m." for m in self.models if m.length < .5), "")

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "OwnSet":
        ms = [Model(str(m["name"]), m["role"] if m["role"] in ROLES else "straight", float(m["back"]), tuple(map(float, m["face"])), float(m["ground"]), float(m["length"]))
              for m in d["models"]]
        return cls(str(d["label"]), d["kind"] if d["kind"] in KINDS else "walls", float(d["width"]), float(d["depth"]), ms)


# ---------------------------------------------------------------- measuring
def triangles(f: Path) -> np.ndarray:
    """(n, 3, 3) of the detailed model."""
    m = sm.load(f)
    o, out = m.offset(0), []
    for t in m.geoms[0][0].materials:
        i = m.indices[t.istart:t.istart + t.inum].astype(int) + t.vstart
        out.append(m.vertices[i, o:o + 3].reshape(-1, 3, 3).astype(float))
    T = np.concatenate(out) if out else np.zeros((0, 3, 3))
    if not len(T):
        raise ValueError("the model has no triangles")
    return T


def _normals(T) -> tuple[np.ndarray, np.ndarray]:
    c = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    a = np.linalg.norm(c, axis=1)
    return c / np.maximum(a, 1e-9)[:, None], a / 2


def _far_ground(T, back: float) -> float:
    """Height of the ground: where the bank ends furthest from the trench."""
    P = T.reshape(-1, 3)
    q = P[:, [0, 2]] @ _dir(back)
    n, a = _normals(T)
    flat = np.repeat(n[:, 1] > .5, 3)
    rim = flat & (q > q[flat].max() - .35) if flat.any() else q > q.max() - .35
    return _not_a_skirt(float(np.median(P[rim, 1])), P)


def _not_a_skirt(ground: float, P) -> float:
    """Many banks go on far under the ground. Then the ground is guessed from the top of the bank."""
    top = float(P[:, 1].max())
    return ground if top - ground < 1.2 else top - .6


def measure(f: Path, role: str = "straight", kind: str = "walls") -> tuple[Model, float]:
    """The model with everything that can be read from its shape, and the depth of the trench it was made for."""
    T = triangles(f)
    return (_whole if kind == "whole" else _wall)(T, f.stem, role)


def _wall(T, name: str, role: str) -> tuple[Model, float]:
    n, a = _normals(T)
    steep, side = np.abs(n[:, 1]) < .35, np.arange(4) * 90
    s = np.array([(a * steep * np.maximum(n[:, [0, 2]] @ _dir(d), 0) ** 2).sum() for d in side])
    best = int(s.argmax())
    other = (best + 2) % 4
    if s[other] > .3 * s[best]:                         # what is buried behind the bank may be larger than the boards, but lies lower
        top = [np.average(T[..., 1].max(1), weights=a * steep * np.maximum(n[:, [0, 2]] @ _dir(d * 90), 0) ** 2) for d in (best, other)]
        best = best if top[0] >= top[1] else other
    front = float(side[best])
    if role == "corner":                                # the front has two faces
        front = float(max(side, key=lambda d: s[d // 90] + s[(d // 90 + 1) % 4])) + 45
    back = _wrap(front + 180)
    looks = steep & (n[:, [0, 2]] @ _dir(front) > .6)
    P, w = T[looks].mean(1), a[looks]
    if not len(P):
        raise ValueError("no upright face, so this does not look like a wall of a trench")
    d = P[:, [0, 2]] @ _dir(back)
    order = np.argsort(d)
    front_line = float(d[order][np.searchsorted(np.cumsum(w[order]), w.sum() / 2)])
    near = np.abs(d - front_line) < .6
    V = T[looks][near].reshape(-1, 3)
    along = V[:, [0, 2]] @ _dir(back + 90)
    lo, hi = float(along.min()), float(along.max())
    face = _dir(back) * front_line + _dir(back + 90) * (lo + hi) / 2
    if role == "corner":                                # the point where both fronts meet, and how far they reach from it
        reach, face = 0.0, np.zeros(2)
        for d in (front - 45, front + 45):
            on = steep & (n[:, [0, 2]] @ _dir(d) > .8)
            q, order = T[on].mean(1)[:, [0, 2]] @ _dir(d), np.argsort(T[on].mean(1)[:, [0, 2]] @ _dir(d))
            line = float(q[order][np.searchsorted(np.cumsum(a[on][order]), a[on].sum() / 2)])
            face = face + _dir(d) * line
        for d in (front - 45, front + 45):
            on = steep & (n[:, [0, 2]] @ _dir(d) > .8)
            V2 = T[on].reshape(-1, 3)[:, [0, 2]]
            V2 = V2[np.abs((V2 - face) @ _dir(d)) < .6]
            reach = max(reach, float(np.abs((V2 - face) @ _dir(d + 90)).max())) if len(V2) else reach
        lo, hi = 0.0, reach
    ground = _far_ground(T, back)
    depth = float(np.clip(ground - V[:, 1].min() - .1, .5, 2.5))
    return Model(name, role, back, tuple(face.round(2).tolist()), round(ground, 2), round(hi - lo, 2)), round(depth, 2)


def _whole(T, name: str, role: str) -> tuple[Model, float]:
    P = T.reshape(-1, 3)
    lo, hi = P.min(0), P.max(0)
    mid = (lo + hi) / 2
    mid[np.abs(mid) < .25] = 0                          # grass or a post on one side only
    n, a = _normals(T)
    steep = np.abs(n[:, 1]) < .5
    # both side walls look at the middle: they lie across the trench
    s = [float((a * steep * np.abs(n[:, k])).sum()) for k in (0, 2)]
    across = 0.0 if s[0] > s[1] else 90.0
    k = 0 if across == 0 else 2
    q = np.abs(P[:, k] - mid[k])
    ground = _not_a_skirt(float(np.median(P[q > q.max() - .35, 1])), P)
    middle = q < max(q.max() * .25, .3)
    floor = float(P[middle, 1].min()) if middle.any() else float(lo[1])
    c = T.mean(1)
    up = (n[:, 1] > .7) & (np.abs(c[:, k] - mid[k]) < max(q.max() * .25, .3))
    if up.any():                                        # the floor itself, not the bottom of a post below it
        order = np.argsort(c[up, 1])
        floor = float(c[up, 1][order][np.searchsorted(np.cumsum(a[up][order]), a[up].sum() * .3)])
    m = 2 - k
    face, back = np.array([mid[0], mid[2]]), across
    if role in ("cap", "nest"):                         # it begins where its floor is open
        top_y = float(hi[1])
        V = T[n[:, 1] > .5].reshape(-1, 3)
        V = V[np.abs(V[:, k] - mid[k]) < max(q.max() * .25, .3)]
        low = [float(np.r_[V[np.abs(V[:, m] - e) < .3, 1], top_y].min()) for e in (lo[m], hi[m])]
        closed = 1 if low[0] <= low[1] else 0
        face[m // 2], back = (lo[m], hi[m])[1 - closed], (0.0 if m == 0 else 90.0) + 180 * (1 - closed)
    return (Model(name, role, _wrap(back), tuple(face.round(2).tolist()), round(ground, 2), round(float(hi[m] - lo[m]), 2)),
            round(float(np.clip(ground - floor, .3, 4)), 2))


# ---------------------------------------------------------------- use
def register(sets: list[OwnSet], find) -> list[str]:
    """Adds the sets to those of the program. find: name of a model -> its file or None. Returns what could not be read."""
    for k in [k for k in tw.SETS if k.startswith(KEY)]:
        del tw.SETS[k]
    tw.OWN.clear(), tw.part.cache_clear()
    bad = []
    for s in sets:
        if s.problem():
            bad.append(f"{s.label}: {s.problem()}")
            continue
        own, lost = {}, []
        for m in s.models:
            f = find(m.name)
            try:
                if f is None:
                    raise ValueError("no such model in the mod")
                own[m.name.lower()] = tw.Wall(m.back, tuple(m.face), m.ground, m.length if s.kind == "walls" or m.role == "straight" else 0.0), _surface(f, f.stat().st_mtime)
            except (OSError, ValueError) as e:
                lost.append(f"{s.label}, {m.name}: {e}")
        bad += lost
        if lost:
            continue
        of = lambda role: sorted((m for m in s.models if m.role == role), key=lambda m: -m.length)
        caps = {r: of(r)[0].name.lower() for r in ("cap", "nest") if of(r)}
        if s.kind == "walls":
            caps.setdefault("cap", of("straight")[-1].name.lower())
        corner = of("corner")
        tw.SETS[s.key] = tw.Set(s.label, tuple(m.name.lower() for m in of("straight")), s.width, s.depth, 4.0, caps,
                                corner=(corner[0].name.lower(), corner[0].length) if corner else (), own=own, whole=s.kind == "whole",
                                names={m.name.lower(): m.name for m in s.models})
        tw.OWN.update(own)
    return bad


_TOPS: dict = {}


def _surface(f: Path, stamp: float) -> np.ndarray:
    if (f, stamp) not in _TOPS:
        p = trench_data.top(f, .5, None)
        if not len(p):
            raise ValueError("the model has no surface to lie on")
        _TOPS[f, stamp] = p
    return _TOPS[f, stamp]
