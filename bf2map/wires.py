"""Linie słupów z kablami: miejsca mocowania na słupach, dobór długości kabli i rozstawianie słupów.

Mocowania słupów z PR sprawdziłem na mapach: w ich układzie kończy się tam ok. 12 tysięcy kabli postawionych ręcznie. Dla innych słupów
szukam w siatce izolatorów: małych osobnych brył u góry. Modelu w BF2 nie da się rozciągnąć, więc o rozstawie decydują długości kabli.
"""
from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from .i18n import _t
from . import objects as ob, staticmesh as sm

FIT = 0.16                                      # o tyle kabel może nie sięgać izolatora albo wystawać
SNAP = 7.0                                      # klik tak blisko słupa oznacza ten słup

_T = ((-1.45, 7.2, 0.0), (0.0, 7.2, 0.0), (1.45, 7.2, 0.0))
_FOUR = ((-0.56, 8.03, 0.12), (-0.25, 8.03, 0.12), (0.25, 8.03, 0.12), (0.56, 8.03, 0.12))
_SIDE = ((-0.2, 5.65, -0.7), (-0.2, 5.65, 0.7), (-0.2, 5.65, 2.15))
# (mocowania, mocowania na boczną linię, wysokość punktu zaczepienia nad ziemią)
KNOWN = {"cablepole": (((0.44, 4.45, 0.0),), (), 4.84), "cablepole_v2": (_T, (), 4.9), "cablepole_v2b": (_T, (), 4.9), "cablepole_v2b_alt": (_T, (), 4.9),
         "cablepole_v2b_alt2": (_T, _SIDE, 4.9), "cablepole_v2b_anchoralt": (_T, (), 4.9), "cablepole_v2b_alt_anchoralt": (_T, (), 4.9),
         "cablepole_v2b_alt2_anchoralt": (_T, _SIDE, 4.9), "cablepole_single": (((0.0, 7.25, -0.62),), (), 0.0),
         "cablepole_ukraine": (_FOUR, (), 0.0), "cablepole2_ukraine": (_FOUR, (), 0.0), "cablepole3_ukraine": (_FOUR, (), 0.0),
         "powerline": (((0.0, 5.6, 0.0),), (), 10.88)}
BUNDLE = {"powerline": "cable100m_powerline"}   # słup wysokiego napięcia ma cały pęk przewodów w jednym modelu
_POLE = re.compile(r"(cable|power|tele|electric|utility)_?(pole|line)|powerlines?_\d+$|^powerline$")
_NOT = re.compile(r"_cable\d|_lod|cable\d+m|cables_|_(dest|wreck|upper|lower|end|left|right)$")


@dataclass(frozen=True)
class Pole:
    name: str
    mounts: np.ndarray                          # (k, 3) od lewej do prawej
    side: np.ndarray
    lift: float


@dataclass(frozen=True)
class Cable:
    name: str
    length: float
    a: np.ndarray                               # końce w układzie modelu
    b: np.ndarray
    wires: tuple = (0.0,)                       # przesunięcia drutów w bok


@dataclass
class Plan:
    poles: list = field(default_factory=list)   # nowe słupy
    cables: list = field(default_factory=list)
    moved: dict = field(default_factory=dict)   # numer istniejącego słupa -> słup po dosunięciu
    notes: list = field(default_factory=list)
    joints: list = field(default_factory=list)  # miejsca zaczepienia, do podglądu
    length: float = 0.0

    def objects(self) -> list:
        return self.poles + self.cables


def _triangles(lib, name: str):
    """(wierzchołki, trójkąty) dokładnego modelu w układzie obiektu."""
    V, F, n = [], [], 0
    for f, m in lib.parts(name):
        s = sm.load(f)
        p = s.offset(0)
        for t in s.geoms[0][0].materials:
            v = s.vertices[t.vstart:t.vstart + t.vnum, p:p + 3].astype(float)
            V.append(v @ m[:3, :3].T + m[:3, 3])
            F.append(s.indices[t.istart:t.istart + t.inum].astype(int).reshape(-1, 3) + n)
            n += len(v)
    return (np.concatenate(V), np.concatenate(F)) if V else (np.zeros((0, 3)), np.zeros((0, 3), int))


def _pieces(V, F) -> list[np.ndarray]:
    """Osobne bryły siatki: wierzchołki każdej z nich."""
    U, inv = np.unique(np.round(V, 3), axis=0, return_inverse=True)
    F = np.asarray(inv).reshape(-1)[F]
    lab = np.arange(len(U))
    while True:                                 # numer bryły rozlewa się po trójkątach
        m = lab[F].min(1)
        new = lab.copy()
        for k in range(3):
            np.minimum.at(new, F[:, k], m)
        new = new[new]
        if (new == lab).all():
            break
        lab = new
    used = np.unique(F)
    return [U[used[lab[used] == k]] for k in np.unique(lab[used])]


def insulators(lib, name: str) -> np.ndarray:
    """Zgadnięte mocowania: małe bryły w górnej części słupa, zaczep tuż pod ich szczytem."""
    try:
        V, F = _triangles(lib, name)
    except (OSError, ValueError, IndexError):
        return np.zeros((0, 3))
    if not len(V):
        return np.zeros((0, 3))
    lo, hi, out = V[:, 1].min(), V[:, 1].max(), []
    for q in _pieces(V, F):
        a, b = q.min(0), q.max(0)
        d = b - a
        if max(d[0], d[2]) < 0.35 and 0.05 < d[1] < 0.6 and b[1] > lo + (hi - lo) * 0.7:
            out.append(((a[0] + b[0]) / 2, b[1] - 0.25 * d[1], (a[2] + b[2]) / 2))
    out.sort(key=lambda p: -p[1])               # izolator bywa z dwóch brył: trzonka i kapturka
    out = [p for i, p in enumerate(out) if all(math.hypot(p[0] - r[0], p[2] - r[2]) > 0.12 for r in out[:i])]
    return np.array(sorted(out), float).reshape(-1, 3)


class Kit:
    """Słupy i kable, które ma mod."""

    def __init__(self, lib):
        self.lib, self._poles = lib, {}

    def names(self) -> list[str]:
        L = self.lib
        ok = [k for k, t in L.templates.items() if (k in KNOWN or (_POLE.search(k) and not _NOT.search(k))) and t.main and self.pole(k)]
        return sorted(ok, key=lambda k: (-L.usage[k], k))

    def pole(self, name: str) -> Pole | None:
        k = name.lower()
        if k not in self._poles:
            r = None
            if k in KNOWN and k in self.lib.templates:
                m, s, h = KNOWN[k]
                r = Pole(k, np.array(m), np.array(s).reshape(-1, 3), h)
            elif k in self.lib.templates and _POLE.search(k) and not _NOT.search(k):
                m = insulators(self.lib, k)
                r = Pole(k, m, np.zeros((0, 3)), self._anchor(k)) if 0 < len(m) <= 8 else None
            self._poles[k] = r
        return self._poles[k]

    def _anchor(self, k: str) -> float:
        """Autorzy modeli zapisują w .con punkt, który ma leżeć na ziemi."""
        try:
            m = re.search(r"(?im)^\s*ObjectTemplate\.anchor\s+(\S+)", Path(self.lib.templates[k].con).read_bytes().decode("latin-1"))
        except OSError:
            m = None
        return -float(ob._vec(m[1])[1]) if m else 0.0

    @lru_cache(maxsize=None)
    def _cable(self, name: str) -> Cable | None:
        try:
            V, F = _triangles(self.lib, name)
        except (OSError, ValueError, IndexError):
            return None
        if not len(V):
            return None
        d = np.ptp(V, axis=0)
        a = 0 if d[0] > d[2] else 2
        lo, hi = V[:, a].min(), V[:, a].max()
        A, B = (V[np.abs(V[:, a] - e) < 0.05] for e in (lo, hi))
        P, Q = A.mean(0), B.mean(0)
        P[a], Q[a] = lo, hi
        side = 2 - a
        w = np.unique(np.round(A[:, side] / 0.2) * 0.2)
        if len(w) > 1 and (len(w) != 3 or abs(d[side] - 2.94) > 0.2):
            return None                         # np. cable40mtwo: dwa kable jeden nad drugim
        P[side] = Q[side] = (A[:, side].min() + A[:, side].max()) / 2
        return Cable(name, float(hi - lo), P, Q, (-1.44, 0.0, 1.44) if len(w) == 3 else (0.0,))

    @lru_cache(maxsize=None)
    def cables(self, family: str) -> tuple:
        rx = {"cables_v2": r"cables_v2_1x_\d+-\dm$", "cables_v2_3x": r"cables_v2_3x_\d+-\dm_00deg$", "cable": r"cable\d+m$"}.get(family)
        q = [family] if rx is None else [k for k in self.lib.templates if re.match(rx, k)]
        return tuple(sorted(filter(None, map(self._cable, q)), key=lambda c: c.length))

    def families(self) -> list[str]:
        return [f for f in ("cables_v2", "cable") if self.cables(f)]


def world(o, P) -> np.ndarray:
    return np.asarray(P, float).reshape(-1, 3) @ ob.rotation(o.yaw, o.pitch, o.roll).T + np.array(o.pos)


def lay(c: Cable, p, q, layer: int = 1) -> ob.Obj:
    """Kabel między dwoma punktami. Różnica długości rozkłada się po równo na oba końce."""
    d, long_x = np.asarray(q, float) - p, abs(c.b[0] - c.a[0]) > 1
    f = d / np.linalg.norm(d)
    s = np.cross([0, 1.0, 0], f)
    s /= max(np.linalg.norm(s), 1e-9)
    u = np.cross(f, s)
    R = np.stack([f, u, np.cross(f, u)], 1) if long_x else np.stack([s, u, f], 1)
    x, y, z = (np.asarray(p, float) + q) / 2 - R @ ((c.a + c.b) / 2)
    yaw, pitch, roll = ob.angles(R)
    return ob.Obj(c.name, 0, 0, 0, layer=layer).moved(x=x, y=y, z=z, yaw=yaw, pitch=pitch, roll=roll)


def nearest_pole(kit: Kit, objs, x: float, z: float, reach: float = SNAP) -> int | None:
    best = None
    for i, o in enumerate(objs):
        d = math.hypot(o.x - x, o.z - z)
        if d < reach and (best is None or d < best[0]) and kit.pole(o.name):
            best = d, i
    return best[1] if best else None


def _spans(S: float, nominal: float, lens: list[float], free: bool) -> list[float]:
    """Długości przęseł na odcinku S. free: koniec odcinka można przesunąć, żeby zostały równe przęsła."""
    sets = [[lens[0]]]                          # długości stopniowane co 20 cm tworzą grupę, w której kabel da się dobrać dokładnie
    for q in lens[1:]:
        sets[-1].append(q) if q - sets[-1][-1] < 0.3 else sets.append([q])
    main = min(sets, key=lambda s: min(abs(q - nominal) for q in s))
    lo, hi, mid = main[0], main[-1], min(main, key=lambda q: abs(q - nominal))
    if free:                                    # zapas na zakręty: tam skrajne druty są krótsze i dłuższe od środkowego
        lo, hi = max(lo, mid - 0.3), min(hi, mid + 0.3)
    odd = [(q, 0.4 if len(s) > 3 else 1.0) for s in sets if s is not main for q in s if q <= max(nominal * 1.6, 12.1)]
    best = None
    for more in itertools.chain([()], ((q,) for q in odd), itertools.combinations_with_replacement(odd, 2)):
        extra, stiff = [q for q, _ in more], sum(p for _, p in more)
        r = S - sum(extra)
        for n in {max(round(r / mid), 0), max(math.floor(r / mid), 0), max(math.ceil(r / mid), 0)}:
            if n + len(extra) == 0:
                continue
            each = float(np.clip(r / n, lo, hi)) if n else 0.0
            err = abs(S - sum(extra) - n * each)
            cost = err * (1 if free else 40) + (6.0 if free else 1.5) * stiff + 0.3 * n + (25 if stiff >= 1 and n < 2 else 0)
            if best is None or cost < best[0]:  # nietypowe przęsła w środku, bo na zakrętach każdy drut ma inną długość
                best = cost, [each] * (n - n // 2) + extra + [each] * (n // 2)
    return best[1]


def plan(kit: Kit, lv, objs, clicks, pole: str, nominal: float = 40.0, family: str = "cables_v2", height: float = 0.0, flip: bool = False,
         nudge: bool = True, wires: bool = True, reach: float = SNAP) -> Plan | None:
    """clicks: [(x, z)]. Klik przy istniejącym słupie znaczy ten słup, także w środku linii."""
    out, spec = Plan(), kit.pole(pole)
    if spec is None or not clicks:
        return None
    stops = []                                  # (numer istniejącego słupa albo None, (x, z))
    for x, z in clicks:
        i = nearest_pole(kit, objs, x, z, reach)
        s = (i, (objs[i].x, objs[i].z)) if i is not None else (None, (x, z))
        if not stops or (s[0] is None or s[0] != stops[-1][0]) and math.dist(s[1], stops[-1][1]) > 3:
            stops.append(s)
    bundle = BUNDLE.get(spec.name)
    cables = kit.cables(bundle or family)
    if not cables:
        return None
    lens = [c.length for c in cables]
    drop = spec.lift + height
    mid = spec.mounts.mean(0)

    def top(x, z):
        return float(lv.height_at(x, z)) + drop + mid[1]

    def far(p, q):
        """Odległość mocowań dwóch słupów. Wysokość mocowania istniejącego słupa bierze się z niego samego."""
        h = []
        for i, (x, z) in (p, q):
            s = kit.pole(objs[i].name) if i is not None else None
            h.append(float(world(objs[i], s.mounts)[:, 1].mean()) if s else top(x, z))
        return math.hypot(q[1][0] - p[1][0], q[1][1] - p[1][1], h[1] - h[0])
    # rozstaw: kolejne słupy w odległościach, na które są kable
    line = [stops[0]]
    for k in range(1, len(stops)):
        a, b = line[-1], stops[k]
        S = math.dist(a[1], b[1])
        d = (np.array(b[1]) - a[1]) / S
        slope = far(a, b) / S                   # pod górę kabel musi być dłuższy niż rzut z góry
        spans = _spans(S * slope, nominal, lens, b[0] is None)
        rows = [a]
        for i, L in enumerate(spans):
            p, s = rows[-1], L / slope
            for _ in range(6):                  # poziomy krok, przy którym odległość w przestrzeni równa się długości kabla
                q = (None, tuple(np.array(p[1]) + d * s))
                s += (L - far(p, q)) * s / L
            q = (None, tuple(np.array(p[1]) + d * s))
            rows.append(q)
        if b[0] is not None:
            rows[-1] = b
            if len(rows) > 2:                   # reszta błędu idzie w słupy pośrednie: szukam układu z najlepszym dopasowaniem
                rows = _even(rows, spans, far, lens)
        line += rows[1:]
    # słupy
    P = np.array([p for _, p in line], float)
    seg = np.diff(P, axis=0)
    seg = seg / np.maximum(np.linalg.norm(seg, axis=1, keepdims=True), 1e-9)
    made = []
    for k, (i, (x, z)) in enumerate(line):
        if i is not None:
            made.append(objs[i])
            continue
        d = seg[min(k, len(seg) - 1)] + seg[max(k - 1, 0)] if len(seg) else np.array([0.0, 1.0])
        if np.linalg.norm(d) < 0.2:
            d = seg[max(k - 1, 0)]
        yaw = math.degrees(math.atan2(d[0], d[1])) + (180 if flip else 0)
        o = ob.Obj(spec.name, 0, 0, 0).moved(x=x, y=float(lv.height_at(x, z)) + drop, z=z, yaw=(yaw + 180) % 360 - 180)
        made.append(replace_name(o, kit))
        out.poles.append(made[-1])
    out.length = float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum()) if len(P) > 1 else 0.0
    if not wires or len(made) < 2:
        return out
    triple = {round(c.length, 1): c for c in kit.cables("cables_v2_3x")} if family == "cables_v2" and not bundle else {}
    miss, low = [], 0
    for k in range(len(made) - 1):
        a, b, d = made[k], made[k + 1], seg[k]
        pairs = _pairs(kit, a, b, d)
        want = np.array([np.linalg.norm(q - p) for p, q in pairs])
        err = want.mean() - min(lens, key=lambda L: abs(L - want.mean()))
        i = line[k + 1][0]
        if abs(err) > FIT and nudge and i is not None and k + 1 == len(made) - 1 and i not in out.moved and abs(err) < 6 and not _wired(kit, objs, i):
            x, z = b.x - d[0] * err, b.z - d[1] * err
            b = made[k + 1] = b.moved(x=x, z=z, y=b.y + float(lv.height_at(x, z)) - float(lv.height_at(b.x, b.z)))
            out.moved[i] = b
            out.notes.append(_t("Ostatni słup dosunąłem o {0:.1f} m, żeby pasował kabel").format(abs(err)))
            pairs = _pairs(kit, a, b, d)
            want = np.array([np.linalg.norm(q - p) for p, q in pairs])
        out.joints += [p for q in pairs for p in q]
        t = triple.get(round(float(want.mean()), 1))
        if t and len(pairs) == 3 and np.abs(want - t.length).max() < 0.06 and _level(pairs):
            out.cables.append(lay(t, *pairs[1]))
        else:
            for (p, q), w in zip(pairs, want):
                c = min(cables, key=lambda c: abs(c.length - w))
                if abs(c.length - w) > FIT:
                    miss.append((float(w), c.length))
                out.cables.append(lay(c, p, q))
        p, q = pairs[len(pairs) // 2]
        m = (p + q) / 2
        low += m[1] - 0.8 - float(lv.height_at(m[0], m[2])) < 3.0
    if miss:
        w, L = max(miss, key=lambda t: abs(t[0] - t[1]))
        out.notes.append(_t("Kable niedopasowane: {0}. Najgorszy ma {1:.1f} m, a między słupami jest {2:.1f} m.").format(len(miss), L, w))
    if low:
        out.notes.append(_t("Przęsła niżej niż 3 m nad ziemią: {0}").format(low))
    return out


def replace_name(o: ob.Obj, kit: Kit) -> ob.Obj:
    """Nazwa z biblioteki, z zachowaniem wielkich liter."""
    from dataclasses import replace
    t = kit.lib.templates.get(o.name.lower())
    return replace(o, name=t.name) if t else o


def _even(rows, spans, far, lens):
    """Słupy między dwoma stałymi końcami: przesuwa je wzdłuż linii, aż każde przęsło trafi w długość kabla."""
    A, B = np.array(rows[0][1]), np.array(rows[-1][1])
    S = np.linalg.norm(B - A)
    s = np.cumsum([0.0] + list(spans))
    s = s / s[-1] * S

    def at(v):
        return [rows[0]] + [(None, tuple(A + (B - A) * q / S)) for q in v[1:-1]] + [rows[-1]]
    n = len(spans)
    for _ in range(12):
        R = at(s)
        D = np.array([far(R[i], R[i + 1]) for i in range(n)])
        s[1:-1] += (np.cumsum(np.array(spans) - D) - np.arange(1, n + 1) / n * (np.sum(spans) - D.sum()))[:-1]
    return at(s)


def _pairs(kit: Kit, a, b, d) -> list[tuple[np.ndarray, np.ndarray]]:
    """Mocowania dwóch słupów połączone od lewej do prawej względem kierunku linii."""
    side = np.array([d[1], 0.0, -d[0]])
    ends = []
    for o in (a, b):
        s = kit.pole(o.name)
        M = s.mounts
        if len(s.side) and abs(ob.rotation(o.yaw, 0, 0)[:, 2] @ [d[0], 0, d[1]]) < 0.5:
            M = s.side                          # linia odchodzi w bok
        W = world(o, M)
        ends.append(W[np.argsort(W @ side, kind="stable")])
    p, q = ends
    if len(p) == len(q):
        return list(zip(p, q))
    if len(p) > len(q):
        return [(p[i], r) for i, r in zip(_closest(p, q), q)]
    return [(r, q[i]) for i, r in zip(_closest(q, p), p)]


def _closest(many, few) -> list[int]:
    n, k = len(many), len(few)
    return list(min(itertools.combinations(range(n), k), key=lambda c: sum(np.linalg.norm(many[i] - few[j]) for j, i in enumerate(c))))


def _level(pairs) -> bool:
    """Czy trzy druty leżą obok siebie prosto, więc można dać jeden potrójny kabel."""
    A, B = (np.array(q) for q in zip(*pairs))
    f = B[1] - A[1]
    f /= np.linalg.norm(f)
    return all(abs((Q[2] - Q[0]) @ f) < 0.08 and abs(np.linalg.norm(Q[2] - Q[0]) - 2.9) < 0.1 and abs(Q[2][1] - Q[0][1]) < 0.08 for Q in (A, B))


def _wired(kit: Kit, objs, i: int) -> bool:
    """Czy na słupie wisi już jakiś kabel."""
    o, s = objs[i], kit.pole(objs[i].name)
    W = np.concatenate([world(o, s.mounts), world(o, s.side)])
    for q in objs:
        if q.name.lower().startswith("cable") and math.hypot(q.x - o.x, q.z - o.z) < 70 and not kit.pole(q.name):
            c = kit._cable(q.name.lower())
            if c and any(np.linalg.norm(W - e, axis=1).min() < 0.8 for e in world(q, [c.a, c.b])):
                return True
    return False
