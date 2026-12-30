"""Railway tracks from ready-made modules (izmash_pack/railway or the train_rail objects of the game): a drawn line -> straights and curves, terrain fitted to them, and things added later.

A module runs along its +Z (y in the kit), 0 is the height at which the objects are placed, SINK above the ground. Curves come only in a few
radii and angles, so the track is built like a real one: straights and arcs, chosen so that it passes the drawn points as closely as it can.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import edit, growth, objects as ob
from .level import Level
from .trenches import Part, Piece, _basis, _dir, _wrap

SINK = .22                                              # the origin of a module lies so high above the ground: the bottom of the ballast is just below it
HALF, SPACING = 2.483, 4.5                              # half of the ballast at the bottom, distance of double tracks
REACH = 9.0                                             # a line starting so near a free end continues that track
SLOPE = 1.5                                             # embankments and cuttings: metres sideways per metre of height
FIRST, FIRST_GAME = "rail_straight_12m", "train_rail_24"   # is the set there?
RADII = {150: "Gentle (150 m)", 70: "Normal (70 m)", 40: "Tight (40 m)"}
ENDS = {"rail_end_buffer_6m": "Buffer stop", "rail_end_ramp_9m": "Sinks into the ground", "": "Open (to continue later)"}
_ARCS = {"single": {150: ((10, "rail_curve_r150_10deg"), (5, "rail_curve_r150_5deg")),
                    70: ((45, "rail_curve_r70_45deg"), (20, "rail_curve_r70_20deg"), (10, "rail_curve_r70_10deg")),
                    40: ((45, "rail_curve_r40_45deg"), (22.5, "rail_curve_r40_22_5deg"))},
         "double": {150: ((10, "rail_double_curve_r150_10deg"),),
                    70: ((45, "rail_double_curve_r70_45deg"), (20, "rail_double_curve_r70_20deg"), (10, "rail_double_curve_r70_10deg"))},
         "game": {70: ((20, "train_rail_bend_v2_20degs"), (10, "train_rail_bend_v2_10degs"))}}
_STRAIGHT = {"single": {n: f"rail_straight_{n}m" for n in (48, 24, 12, 6, 3)}, "double": {n: f"rail_double_straight_{n}m" for n in (48, 24, 12, 6)},
             "game": {n: f"train_rail_{n}" for n in (96, 48, 24)}}
UNIT = {"single": 3, "double": 6, "game": 24}            # game: a single track with the same ends, so both sets can be mixed
# what can be added to a track: name -> (module for a single track, for a double one, the one of the game)
ITEMS = {"Turnout to the left": ("rail_switch_r70_20deg_left", "", ""), "Turnout to the right": ("rail_switch_r70_20deg_right", "", ""),
         "Y turnout at the end of a track": ("", "", "trail_rail_shift"),
         "Road crossing": ("rail_crossing_road", "rail_double_crossing_road", ""),
         "Road crossing with signs": ("rail_crossing_road_signs", "rail_double_crossing_road_signs", "xp2_train_rail_crossing"),
         "Road crossing with lights": ("rail_crossing_road_lights", "rail_double_crossing_road_lights", ""),
         "Road crossing, barriers open": ("rail_crossing_road_barriers_open", "rail_double_crossing_road_barriers_open", "train_rail_crossing_open"),
         "Road crossing, barriers closed": ("rail_crossing_road_barriers_closed", "rail_double_crossing_road_barriers_closed", ""),
         "Road crossing, one barrier open": ("", "", "train_rail_crossing_open_oneside"), "Road crossing, barriers without bars": ("", "", "train_rail_crossing"),
         "Farm track crossing": ("rail_crossing_farm", "", ""), "Footpath crossing": ("rail_crossing_footpath", "", ""),
         "Platform": ("rail_platform_12m", "rail_platform_12m", "")}
SIGNALS = {"": "None", "rail_signal_light_green": "Colour light, green", "rail_signal_light_red": "Colour light, red",
           "rail_signal_semaphore_clear": "Semaphore, clear", "rail_signal_semaphore_stop": "Semaphore, stop"}


@dataclass(frozen=True)
class Module(Part):
    group: str = ""
    types: tuple = ()                                   # of the sockets: single, double or "" where nothing can be joined
    axes: tuple = ()                                    # middle lines of its tracks
    length: float = 0.0

    @property
    def double(self) -> bool:
        return "double" in self.types


def _offset(P: np.ndarray, d: float) -> np.ndarray:
    t = np.gradient(P, axis=0)
    t /= np.hypot(*t.T)[:, None]
    return P + np.column_stack([t[:, 1], -t[:, 0]]) * d


@lru_cache(1)
def kit() -> dict[str, Module]:
    out, no = {}, np.zeros((0, 3))
    for n, e in json.loads((Path(__file__).parent / "track_kit.json").read_text("utf-8")).items():
        S, L = e.get("connectors", []), float(e.get("length") or 0)
        if e["group"] in ("end", "platform"):           # a second, false socket, so that they can be laid like the others
            S = S or [[0, -L / 2, -90, ""]]
            S = S + [[0, L / 2, 90, ""]]
        A = tuple(np.array(a, float) for a in e.get("axis", []))
        x0, y0, x1, y1 = e["bounds"]
        box = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)
        if "curve" in e["group"]:                       # the box of a curve would be far too wide
            box = np.vstack([_offset(A[-1], HALF), _offset(A[0], -HALF)[::-1]])
        out[n] = Module(np.array([s[:3] for s in S], float).reshape(-1, 3), box, no, no, 0.0, e["group"], tuple(s[3] for s in S), A, L)
    return out


def is_game(name: str) -> bool:
    return name.startswith(("train_rail_", "trail_rail_", "xp2_train_rail_"))


def _piece(name: str, R, pos) -> Piece:
    return Piece(name, R, np.asarray(pos, float), kit()[name])


def existing(objs) -> dict[int, Piece]:
    """The track modules that stand on the map: {number of the object: module}."""
    K = kit()
    return {i: _piece(o.name.lower(), ob.rotation(o.yaw, o.pitch, o.roll), o.pos) for i, o in enumerate(objs) if o.name.lower() in K and K[o.name.lower()].axes}


@dataclass
class Options:
    kind: str = "single"
    radius: int = 70
    start: str = "rail_end_buffer_6m"
    end: str = "rail_end_buffer_6m"
    steep: float = 2.5                                  # per cent
    stones: float = 0                                   # one every so many metres, 0: none
    signal: str = ""
    every: float = 300


@dataclass
class Plan:
    pieces: list[Piece] = field(default_factory=list)
    props: list[Piece] = field(default_factory=list)
    drop: set[int] = field(default_factory=set)
    notes: list[str] = field(default_factory=list)
    length: float = 0.0

    def objects(self) -> list[ob.Obj]:
        return [p.obj() for p in self.pieces + self.props]


# ---------------------------------------------------------------- the line
@lru_cache(None)
def _turns(kind: str, radius: int) -> dict[float, tuple[str, ...]]:
    """Every angle that can be made of the curves with this radius or gentler ones -> the modules, gentle ones first."""
    own = _ARCS[kind].get(radius, ())
    more = [a for r in sorted(_ARCS[kind], reverse=True) if r > radius for a in _ARCS[kind][r][-1:]]
    parts = [(a, n, 1.0) for a, n in own] + [(a, n, 1.6) for a, n in more]
    best = {0.0: (0.0, ())}
    for t in np.arange(2.5, 172.5, 2.5):
        q = [(best[t - a][0] + w, best[t - a][1] + ((a, n),)) for a, n, w in parts if t - a in best]
        if q:
            best[float(t)] = min(q, key=lambda c: c[0])
    gentle = {n for _, n in more}
    return {t: tuple(n for _, n in sorted(c, key=lambda x: (x[1] not in gentle, -x[0]))) for t, (_, c) in best.items() if t}


def _walk(P, h: float, name: str, i: int, j: int):
    """Where one goes out of a module entered by socket i at P in the direction h."""
    s = kit()[name].sockets
    rot = h + 180 - s[i][2]
    c, q = _dir(rot)
    v = s[j][:2] - s[i][:2]
    return np.array([P[0] + v[0] * c - v[1] * q, P[1] + v[0] * q + v[1] * c]), float(rot + s[j][2])


@lru_cache(None)
def _arc(kind: str, radius: int, t: float):
    P, h = np.zeros(2), 0.0
    for n in _turns(kind, radius)[abs(t)]:
        P, h = _walk(P, h, n, *((0, 1) if t > 0 else (1, 0)))
    return P


def _straights(kind: str, L: float) -> list[tuple[str, int, int]]:
    out, L = [], int(round(L))
    for n, name in _STRAIGHT[kind].items():
        out += [(name, 0, 1)] * (L // n)
        L %= n
    return out


def _angle(v) -> float:
    return math.degrees(math.atan2(v[1], v[0]))


def _route(pts, P, h: float, o: Options, free: bool, tail: float):
    """Modules from P in the direction h past the drawn points. With free the first point is a joint, so the first curve may lie anywhere."""
    q, out, notes = UNIT[o.kind], [], []
    radii = [r for r in sorted(_ARCS[o.kind], reverse=True) if r <= max(o.radius, min(_ARCS[o.kind]))]
    for k in range(0 if free else 1, len(pts) - 1):
        C, Q = np.asarray(pts[k], float), np.asarray(pts[k + 1], float)
        u = _dir(h)
        D = 0.0 if free and k == 0 else float((C - P) @ u)
        way = Q - (P if free and k == 0 else C)
        need = _wrap(_angle(way) - h)
        if k + 2 < len(pts):
            nxt = abs(_wrap(_angle(np.subtract(pts[k + 2], Q)) - _angle(way)))
            room = min(radii) * math.tan(math.radians(min(nxt, 150) / 2))
        else:
            room = tail
        best = None
        cross = lambda E, v: abs((Q - E)[..., 0] * v[1] - (Q - E)[..., 1] * v[0])
        if abs(need) < 6:                               # going straight on may be the best
            best = float(cross(P, u)) ** 2, 0, None, None
        for rank, r in enumerate(radii):
            for t in _turns(o.kind, r):
                t = math.copysign(t, need)
                if abs(t - need) > 13:
                    continue
                L = np.arange(0, max(D, 0) + 90, q, dtype=float)
                c, s = u
                d = _arc(o.kind, r, t)
                E = P + L[:, None] * u + (d[0] * c - d[1] * s, d[0] * s + d[1] * c)
                v = _dir(h + t)
                short = np.maximum(room - (Q - E) @ v, 0)
                shift = L - (D - r * math.tan(math.radians(abs(t) / 2)))
                cost = cross(E, v) ** 2 + (.004 if free and k == 0 else .12) * shift ** 2 + 300 * rank + 40 * short + short ** 2 + .3 * len(_turns(o.kind, r)[abs(t)])
                i = int(cost.argmin())
                if best is None or cost[i] < best[0]:
                    best = float(cost[i]), float(L[i]), (r, t), float(short[i])
        if best is None:
            notes.append(f"Corner {k + 1} turns back too sharply. Add points and make it rounder")
            continue
        _, L, arc, short = best
        if arc is None:
            continue
        if short > 1:
            notes.append(f"Corner {k + 1} is too sharp or too close to the next one, so the track leaves the line there")
        elif arc[0] < o.radius:
            notes.append(f"Corner {k + 1} has room only for a curve of {arc[0]} m")
        add = _straights(o.kind, L) + [(n, *((0, 1) if arc[1] > 0 else (1, 0))) for n in _turns(o.kind, arc[0])[abs(arc[1])]]
        for m in add:
            P, h = _walk(P, h, *m)
        out += add
    L = float((np.asarray(pts[-1], float) - P) @ _dir(h)) - tail
    return out + _straights(o.kind, max(round(L / q), 0) * q), notes


# ---------------------------------------------------------------- heights
def _axis(P, h: float, name: str, i: int, j: int, step: float = 2.0) -> np.ndarray:
    """The middle line of a module entered at P in the direction h."""
    m = kit()[name]
    s = m.sockets
    if m.group in ("curve", "double_curve"):
        A = m.axes[0] if len(m.axes) == 1 else (m.axes[0] + _same(m.axes[1], len(m.axes[0]))) / 2
        A = A if i == 0 else A[::-1]
    else:
        n = max(int(m.length / step), 1) + 1
        A = np.linspace(s[i][:2], s[j][:2], n)
    c, q = _dir(h + 180 - s[i][2])
    V = A - s[i][:2]
    return np.column_stack([P[0] + V[:, 0] * c - V[:, 1] * q, P[1] + V[:, 0] * q + V[:, 1] * c])


def _same(A, n):
    t = np.linspace(0, 1, len(A))
    return np.column_stack([np.interp(np.linspace(0, 1, n), t, A[:, k]) for k in (0, 1)])


def _profile(lv: Level, chain, P, h: float, o: Options, pin: float | None):
    """Height of the track above the sea along the chain: (metres along it, height of the ground, height of the track)."""
    A = [np.array([P])]
    for m in chain:
        A.append(_axis(P, h, *m)[1:])
        P, h = _walk(P, h, *m)
    A = np.vstack(A)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(A, axis=0).T))]
    S = np.linspace(0, s[-1], min(max(int(s[-1] / 3), 2), 1200))
    X, Z = np.interp(S, s, A[:, 0]), np.interp(S, s, A[:, 1])
    g = np.mean([lv.height_at(X + a, Z + b) for a, b in ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3))], 0)
    d = np.abs(S[:, None] - S[None])
    w = np.exp(-(d / 18) ** 2)
    z = w @ g / w.sum(1)
    m = o.steep / 100
    z = ((z[None] + m * d).min(1) + (z[None] - m * d).max(1)) / 2         # as near the ground as this gradient lets it be
    if pin is not None:
        z = np.clip(z, pin - m * S, pin + m * S)
    return S, g, z


def _fine(chain, S, z) -> list:
    """Long straights are divided where the height would bend under them."""
    out, at = [], 0.0
    K = kit()

    def cut(name, i, j, a):
        L, kind = K[name].length, "game" if is_game(name) else "double" if K[name].double else "single"
        half = _STRAIGHT[kind].get(L / 2)
        y = np.interp((a, a + L / 2, a + L), S, z)
        if K[name].group.endswith("straight") and half and L > 6 and abs(y[1] - (y[0] + y[2]) / 2) > .05:
            return cut(half, i, j, a) + cut(half, i, j, a + L / 2)
        return [(name, i, j)]
    for m in chain:
        out += cut(*m, at)
        at += K[m[0]].length
    return out


def _lay(chain, P, h: float, height, kind: str) -> list[Piece]:
    """Puts the modules one after another. height(metres) is the height of their origins."""
    K, out, at = kit(), [], 0.0
    P, y = np.asarray(P, float), float(height(0.0))
    for name, i, j in chain:
        s, L = K[name].sockets, K[name].length
        v = s[j][:2] - s[i][:2]
        size = float(np.hypot(*v))
        rot = h + 180 - s[i][2]
        c, q = _dir(rot)
        u = np.array([v[0] * c - v[1] * q, v[0] * q + v[1] * c]) / size
        g = (float(height(at + L)) - y) / size
        R = _basis(rot, u * g)
        side = [0.0]
        if K[name].group == "end" and kind == "double":
            side = [-SPACING / 2, SPACING / 2]
        for d in side:
            pos = np.array([P[0], y, P[1]]) - R @ (s[i][0] + d, 0, s[i][1])
            out.append(_piece(name, R, pos))
        p = R @ (v[0], 0, v[1])
        P, y, at, h = P + p[[0, 2]], y + float(p[1]), at + L, float(rot + s[j][2])
    return out


# ---------------------------------------------------------------- joining
def sockets(old: dict[int, Piece]):
    """[(place, direction outwards, type, number of the object, free?)] of all sockets."""
    E = [(*q.socket(k), t, i) for i, q in old.items() for k, t in enumerate(q.part.types) if t]
    if not E:
        return []
    S, own = np.array([e[0] for e in E]), np.array([e[3] for e in E])
    out = []
    for k, e in enumerate(E):
        near = np.flatnonzero((np.abs(S - S[k]) < .6).all(1) & (own != own[k]))
        out.append((*e, not any(abs(_wrap(E[n][1] - e[1] - 180)) < 6 and E[n][2] == e[2] for n in near)))
    return out


def _free(old, p, reach=REACH):
    c = [(float(np.hypot(*(e[0][[0, 2]] - p))), n, e) for n, e in enumerate(sockets(old)) if e[4]]
    c = min(c, default=None)
    return c[2] if c and c[0] < reach else None


def plan(lv: Level, objs, pts, o: Options) -> Plan | None:
    """Lays a track along the line. Changes nothing on the map."""
    pts = [np.asarray(p, float) for p in pts]
    if len(pts) < 2 or sum(np.hypot(*(b - a)) for a, b in zip(pts[:-1], pts[1:])) < 12:
        return None
    o = Options(**o.__dict__)
    if o.kind == "game":
        o.radius = 70
    old, out, K = existing(objs), Plan(), kit()
    a, b = _free(old, pts[0]), _free(old, pts[-1])
    if a is None and b is not None:                     # it always starts at the track that is there
        pts, a, b, o.start, o.end = pts[::-1], b, None, o.end, o.start
    if b is not None:
        out.notes.append("Only the start was joined. The curves have fixed angles, so two ends seldom meet: draw from both sides to a turnout")
    chain, pin = [], None
    if a is not None:
        P, h, pin = a[0][[0, 2]], a[1], float(a[0][1])
        if a[2] != ("single" if o.kind == "game" else o.kind):      # from one track to two or back
            u, v = _dir(h), pts[1] - P
            name = "rail_switch_double_" + ("left" if u[0] * v[1] - u[1] * v[0] >= 0 else "right")
            chain.append((name, 0, 1) if o.kind == "double" else (name, 1, 0))
            if o.kind == "game":
                out.notes.append("The double track ends in a turnout of izmash_pack")
        o.start = ""
    else:
        P, h = pts[0], _angle(pts[1] - pts[0])
        if o.start:
            chain.append((o.start, 1, 0))
    A, d = P, h
    for m in chain:
        A, d = _walk(A, d, *m)
    more, notes = _route(pts, A, d, o, a is not None, K[o.end].length if o.end else 0.0)
    chain += more
    out.notes += notes
    if o.end:
        chain.append((o.end, 0, 1))
    if not chain:
        return None
    S, g, z = _profile(lv, chain, P, h, o, None if pin is None else pin - SINK)
    out.pieces = _lay(_fine(chain, S, z), P, h, lambda t: np.interp(t, S, z) + SINK, o.kind)
    out.length = float(S[-1])
    out.props = _props(out.pieces, o)
    up, down = float((z - g).max()), float((g - z).max())
    if max(up, down) > 3:
        out.notes.append(f"Embankment up to {max(up, 0):.0f} m, cutting up to {max(down, 0):.0f} m. A steeper gradient makes them lower")
    if z.min() < 0:
        out.notes.append("The track goes below the lowest height of the map")
    return out


def centre(q: Piece, step: float = 1.0) -> list[np.ndarray]:
    """Middle lines of the tracks of a module on the map, (n, 3)."""
    out = []
    for A in q.part.axes or ((q.part.outline.mean(0) + [[0, -q.part.length / 2], [0, q.part.length / 2]]),):
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(A, axis=0).T))]
        t = np.linspace(0, s[-1], max(int(s[-1] / step), 1) + 1)
        P = np.column_stack([np.interp(t, s, A[:, 0]), np.interp(t, s, A[:, 1]), np.zeros(len(t))])
        out.append(q.world(P))
    return out


def _props(pieces, o: Options) -> list[Piece]:
    """Kilometre stones on the right and signals on the right of the way the line was drawn."""
    out = []
    for name, gap, first in (("rail_marker_km", o.stones, o.stones), (o.signal, o.every, min(o.every, 40))):
        if not name or gap <= 0:
            continue
        at, want = 0.0, first
        for q in pieces:
            m = q.part
            if m.group == "end" or not m.length:
                continue
            while at <= want < at + m.length:
                A = centre(q)[-1]
                fwd = np.hypot(*(A[0] - pieces[0].pos)[[0, 2]]) <= np.hypot(*(A[-1] - pieces[0].pos)[[0, 2]])
                A = A if fwd else A[::-1]
                k = min(int((want - at) / m.length * (len(A) - 1)), len(A) - 2)
                d = A[k + 1] - A[k]
                h = _angle(d[[0, 2]])
                c = A[k] + np.r_[_dir(h - 90), 0][[0, 2, 1]] * (HALF + .9 + (SPACING if m.double and not fwd else 0))
                out.append(_piece(name, _basis(h - 90, np.zeros(2)), (c[0], A[k][1] - SINK, c[2])))
                want += gap
            at += m.length
    return out


# ---------------------------------------------------------------- adding to a track that is there
def _run(old: dict[int, Piece], i: int):
    """The straight track around module i: [(number, start, end)] along it, direction, places of the joints."""
    q = old[i]
    link = {}
    E = [(q2.socket(k), n, k) for n, q2 in old.items() if q2.part.group.endswith("straight") and q2.part.double == q.part.double for k in (0, 1)]
    P = np.array([e[0][0] for e in E])

    def beside(n, k):
        p, h = old[n].socket(k)
        for m in np.flatnonzero((np.abs(P - p) < .3).all(1)):
            (_, h2), n2, k2 = E[m]
            if n2 != n and abs(_wrap(h2 - h - 180)) < 1.5:
                return n2, k2
        return None
    first, seen = (i, 0), {i}
    while (b := beside(*first)) and b[0] not in seen:
        seen.add(b[0])
        first = b[0], 1 - b[1]
    n, k = first
    p, h = old[n].socket(k)
    out, at, G, seen = [], 0.0, [p], set()
    while n not in seen:
        seen.add(n)
        L = old[n].part.length
        out.append((n, at, at + L))
        at += L
        G.append(old[n].socket(1 - k)[0])
        b = beside(n, 1 - k)
        if not b:
            break
        n, k = b
    return out, _wrap(h + 180), np.array(G)


def _y_turnout(old: dict[int, Piece], p, flip: bool) -> Plan | str:
    """The turnout of the game splits evenly to both sides, so it cannot replace a straight track, only end it."""
    e = _free(old, p, 25.0)
    if e is None or e[2] != "single":
        return "Point at a green point: the free end of a single track"
    out, y = Plan(), float(e[0][1])
    out.pieces = _lay([("trail_rail_shift", *((1, 0) if flip else (0, 1)))], e[0][[0, 2]], e[1], lambda t: y, "game")
    return out


def add(objs, item: str, p, flip: bool = False, length: float = 48, have=None) -> Plan | str:
    """Puts one of ITEMS into the straight track at p. Returns what to change, or why it cannot be done. have: names of the objects in the mod."""
    old, p = existing(objs), np.asarray(p, float)
    if ITEMS[item][2] == "trail_rail_shift":
        return _y_turnout(old, p, flip)
    best = None
    for i, q in old.items():
        if q.part.group.endswith("straight"):
            d = q.R[[0, 2]].T @ (p - q.pos[[0, 2]])     # model x, up, along
            off = max(abs(d[0]) - (SPACING / 2 if q.part.double else 0), 0) + max(abs(d[2]) - q.part.length / 2, 0)
            if off < 6 and (best is None or off < best[0]):
                best = off, i
    if best is None:
        return "Point at a straight piece of track"
    double = old[best[1]].part.double
    kind, own = "double" if double else "single", not double and is_game(old[best[1]].name)
    has = lambda n: bool(n) and (have is None or n in have)
    pack = has(FIRST)
    name = next(filter(has, ITEMS[item][1:2] if double else ITEMS[item][::-2] if own else ITEMS[item][::2]), "")
    if not name:
        return "There is no such module for a double track" if double else "The mod has no such module"
    game = own or is_game(name) and not pack             # what fills the rest of the track that is replaced
    if own and not pack and kit()[name].length % UNIT["game"]:
        return "This needs the short tracks of izmash_pack"
    run, h, G = _run(old, best[1])
    A, Y = G[0][[0, 2]], G[:, 1]
    J, u, total = np.array([0.0] + [r[2] for r in run]), _dir(h), run[-1][2]
    height = lambda t: np.interp(t, J, Y)
    place = lambda t: np.array([np.interp(t, J, G[:, 0]), np.interp(t, J, G[:, 2])])    # sloping modules cover a little less than their length
    s, unit, K = float((p - A) @ u), UNIT["game" if game and not pack else kind], kit()
    out = Plan()
    if item == "Platform":
        n = max(int(round(length / 12)), 1)
        chain = [("rail_platform_ramp_start", 0, 1)] + [(name, 0, 1)] * n + [("rail_platform_ramp_end", 0, 1)]
        L = 12 * n + 8
        if total < L:
            return f"The platform needs {L} m of straight track and there are {total:.0f} m here"
        a = float(np.clip(s - L / 2, 0, total - L))
        if flip:                                        # the other side: the same seen from the other end
            a = total - a - L
            h, back, where = _wrap(h + 180), height, place
            height, place = (lambda t: back(total - t)), (lambda t: where(total - t))
        side = _dir(h - 90) * (SPACING / 2 if double else 0)
        out.pieces = _lay(chain, place(a) + side, h, lambda t: height(a + t), kind)
        middle = lambda x: x.world((*x.part.outline.mean(0), 0))[0]
        there = np.array([middle(_piece(o.name.lower(), ob.rotation(o.yaw, o.pitch, o.roll), o.pos)) for o in objs if "rail_platform" in o.name.lower()]).reshape(-1, 3)
        if len(there) and min(np.linalg.norm(there - middle(x), axis=1).min() for x in out.pieces) < 3.9:
            return "There is a platform here already. R turns the new one to the other side"
        return out
    L = K[name].length
    if total < L:
        return f"This needs {L:.0f} m of straight track and there are {total:.0f} m here"
    a = float(np.clip(round((s - L / 2) / unit) * unit, 0, total - L))
    hit = [r for r in run if r[1] < a + L - .1 and r[2] > a + .1]
    b0, b1 = hit[0][1], hit[-1][2]
    if own:                                             # whole tracks of the game stay as they are
        a = float(np.clip(b0 + round((a - b0) / 24) * 24, 0, total - L)) if L == 24 else a
        hit = [r for r in run if r[1] < a + L - .1 and r[2] > a + .1]
        b0, b1 = hit[0][1], hit[-1][2]

    def fill(d):
        n = int(round(d)) // 24 * 24 if game else 0
        return (_straights("game", n) if n else []) + _straights(kind, d - n)
    left, right = fill(a - b0), fill(b1 - a - L)
    chain = left + [(name, 1, 0) if flip else (name, 0, 1)] + right[::-1]
    if not pack and abs(sum(K[n].length for n, *_ in chain) - (b1 - b0)) > .1 or have is not None and any(n not in have for n, *_ in chain):
        return "This needs the short tracks of izmash_pack"
    out.pieces = _lay(chain, place(b0), h, lambda t: height(b0 + t), kind)
    out.drop = {r[0] for r in hit}
    return out


# ---------------------------------------------------------------- terrain
def fit(st: edit.Stroke, pieces: list[Piece], others: list[Piece]):
    """Embankments and cuttings under the pieces. Returns the changed rectangle."""
    lv = st.lv
    reach = 60.0
    Q = [(q, centre(q)) for q in pieces]
    B = np.vstack([a for _, c in Q for a in c])[:, [0, 2]]
    lo, hi = B.min(0) - reach, B.max(0) + reach
    Q += [(q, centre(q)) for q in others if ((q.pos[[0, 2]] > lo) & (q.pos[[0, 2]] < hi)).all()]
    ij = lambda v: np.clip(np.round((v + lv.half) / lv.scale).astype(int), 0, lv.n)
    (c0, r0), (c1, r1) = ij(lo), ij(hi) + 1
    c1, r1 = min(c1, lv.n), min(r1, lv.n)
    if c1 - c0 < 2 or r1 - r0 < 2:
        return None
    x, z = np.arange(c0, c1) * lv.scale - lv.half, np.arange(r0, r1) * lv.scale - lv.half
    dist, want = np.full((len(z), len(x)), np.inf), np.zeros((len(z), len(x)))
    for q, C in Q:
        half = 7.0 if q.part.group == "crossing" and is_game(q.name) else {"crossing": 6.0 + (SPACING / 2 if q.part.double else 0), "platform": 1.6}.get(q.part.group, HALF)
        for A in C:
            i0, i1 = np.searchsorted(x, [A[:, 0].min() - reach, A[:, 0].max() + reach])
            j0, j1 = np.searchsorted(z, [A[:, 2].min() - reach, A[:, 2].max() + reach])
            if i1 <= i0 or j1 <= j0:
                continue
            X, Z = np.meshgrid(x[i0:i1], z[j0:j1])
            d2 = (X[..., None] - A[:, 0]) ** 2 + (Z[..., None] - A[:, 2]) ** 2
            k = d2.argmin(-1)
            d = np.sqrt(np.take_along_axis(d2, k[..., None], -1)[..., 0]) - half - .75 * lv.scale
            w = np.s_[j0:j1, i0:i1]
            m = d < dist[w]
            dist[w] = np.where(m, d, dist[w])
            want[w] = np.where(m, A[k, 1] - SINK, want[w])
    H = lv.height[r0:r1, c0:c1]
    e = np.maximum(dist, 0) / SLOPE
    new = np.where(dist < reach - 12, np.clip(H, want - e, want + e), H)
    st.touch("height", r0, r1, c0, c1)
    lv.height[r0:r1, c0:c1] = np.maximum(new, 0)
    lv.dirty.add("height")
    return int(r0), int(r1), int(c0), int(c1)


def clear_plants(st: edit.Stroke, pieces: list[Piece]) -> list:
    kinds = set()
    for q in pieces:
        for A in centre(q, 4):
            kinds.update(growth.clear_line(st, A[:, [0, 2]], 5.0))
    return sorted(kinds)
