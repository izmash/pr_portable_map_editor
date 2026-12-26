"""Skrzyżowania. Silnik BF2 ich nie zna, więc edytor buduje własne siatki w formacie dróg.

Każde skrzyżowanie to łata na terenie: brzegi z prawdziwej krawędzi tekstury drogi idą łukiem od ramienia
do ramienia, a środek wypełnia kawałek tej samej tekstury bez linii. Łata leży nad drogami (najwyższy priorytet),
a trójkąty dróg schowane pod nią są usuwane. Lista skrzyżowań jest osobno od plików BF2Editora, więc ich nie nadpisuje.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import NamedTuple

import numpy as np

from . import edit, roads
from .level import Backup, Level, state_file

STATE_FILE, CON = "Editor/bf2pme_junctions.json", "Junctions.con"
PREFIX = "junction_"
VERSION = 3                                     # rośnie, gdy zmienia się sposób liczenia siatek
FADE = 2.5                                      # metry, na których łata przechodzi w drogę


@dataclass(frozen=True)
class Junction:
    x: float
    z: float
    radius: float = 6.0                         # promień łuków w narożnikach
    template: str = ""                          # rodzaj nawierzchni; pusty = jak najważniejsza z dróg


@dataclass
class Arm:
    road: roads.Road
    t: roads.Template
    pts: np.ndarray                             # oś od środka skrzyżowania na zewnątrz
    s: np.ndarray
    limit: float                                # tyle metrów drogi może zająć skrzyżowanie
    fwd: bool = True                            # czy oś biegnie zgodnie z kierunkiem drogi

    def at(self, d) -> np.ndarray:
        return np.column_stack([np.interp(np.atleast_1d(d), self.s, self.pts[:, k]) for k in (0, 1)])

    def dir(self, d) -> np.ndarray:
        d = np.atleast_1d(np.asarray(d, float))
        v = self.at(np.minimum(d + 0.75, self.s[-1])) - self.at(np.maximum(d - 0.75, 0))
        return v / np.maximum(np.hypot(*v.T), 1e-9)[:, None]

    def edge(self, d, side: int, half: float | None = None) -> np.ndarray:
        """Brzeg drogi: side 1 = po lewej patrząc od środka, -1 = po prawej. half: odległość od osi, zwykle pół szerokości."""
        v = self.dir(d)
        return self.at(d) + np.stack([-v[:, 1], v[:, 0]], 1) * (side * (self.t.width / 2 if half is None else half))


class TooTight(ValueError):
    pass


class Look(NamedTuple):
    """Co widać na teksturze drogi: czysty pasek (u od, u do) i pusty margines z lewej i prawej w metrach."""
    strip: tuple[float, float] = (0.2, 0.4)
    left: float = 0.0
    right: float = 0.0


@lru_cache(maxsize=4096)
def _axis(ctrl):
    return roads.curve(ctrl, 2.0)


# ---------------------------------------------------------------- wykrywanie
def _soft(t: roads.Template) -> bool:
    return roads.surface_kind(t)[0] in ("dirt", "sand", "gravel")


def _cross(P, Q) -> np.ndarray:
    """Punkty przecięcia dwóch łamanych."""
    a, r = P[:-1, None], np.diff(P, axis=0)[:, None]
    b, s = Q[None, :-1], np.diff(Q, axis=0)[None]
    d = b - a
    den = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    ok = np.abs(den) > 1e-9
    den = np.where(ok, den, 1)
    t = (d[..., 0] * s[..., 1] - d[..., 1] * s[..., 0]) / den
    u = (d[..., 0] * r[..., 1] - d[..., 1] * r[..., 0]) / den
    i, j = np.nonzero(ok & (t >= 0) & (t < 1) & (u >= 0) & (u < 1))
    return P[i] + np.diff(P, axis=0)[i] * t[i, j][:, None]


class Network:
    """Osie dróg przygotowane do szukania skrzyżowań."""

    def __init__(self, rs: list[roads.Road], templates: dict[str, roads.Template]):
        self.items = []
        for r in rs:
            t = templates.get(r.template.lower())
            if t is not None and r.usable:
                P, s = _axis(r.ctrl)
                if s[-1] > 4:
                    self.items.append((r, t, P, s, P.min(0), P.max(0)))
        self.box = np.array([[*i[4], *i[5]] for i in self.items]).reshape(-1, 4)

    def near(self, x: float, z: float, m: float) -> list[int]:
        b = self.box
        return np.flatnonzero((b[:, 0] - m <= x) & (b[:, 1] - m <= z) & (b[:, 2] + m >= x) & (b[:, 3] + m >= z)).tolist()

    def key(self, j: Junction, others: np.ndarray) -> tuple:
        """Wszystko, od czego zależy kształt skrzyżowania. Bez zmian nie trzeba go liczyć od nowa."""
        d = np.hypot(others[:, 0] - j.x, others[:, 1] - j.z)
        return (j, tuple((r.name, r.ctrl, r.template, r.prio) for r in (self.items[i][0] for i in self.near(j.x, j.z, 20))),
                tuple(map(tuple, others[d < 150])))

    def nodes(self, merge: float = 9.0, only: str | None = None) -> list[tuple[float, float]]:
        """Miejsca, w których drogi się przecinają albo jedna dochodzi do drugiej. only: tylko z udziałem tej drogi."""
        found = []
        for i, (r, t, P, s, lo, hi) in enumerate(self.items):
            b = self.box[i + 1:]
            hit = np.flatnonzero((b[:, :2] - 14 <= hi).all(1) & (b[:, 2:] + 14 >= lo).all(1)) + i + 1
            for q, tq, Q, sq, lq, hq in (self.items[k] for k in hit):
                m = max(t.width, tq.width) / 2 + 2
                if only and only not in (r.name, q.name):
                    continue
                if (lo - m > hq).any() or (lq - m > hi).any():
                    continue
                X = _cross(P, Q)
                found += [(0, *x) for x in X]
                for A, B in ((P, Q), (Q, P)):                       # koniec jednej drogi przy drugiej
                    for e in (A[0], A[-1]):
                        d = np.hypot(*(B - e).T)
                        k = int(d.argmin())
                        if d[k] <= m and not (len(X) and np.hypot(*(X - e).T).min() < merge):
                            found.append((1, *B[k]))
        out: list[list] = []
        for _, x, z in sorted(found):
            for g in out:
                if np.hypot(g[0] / g[2] - x, g[1] / g[2] - z) < merge:
                    g[0], g[1], g[2] = g[0] + x, g[1] + z, g[2] + 1
                    break
            else:
                out.append([x, z, 1])
        return [(float(a / n), float(b / n)) for a, b, n in out]

    def arms(self, x: float, z: float, others=()) -> list[Arm]:
        """Ramiona skrzyżowania w punkcie. others: sąsiednie skrzyżowania, w które nie wolno wejść."""
        out, c = [], np.array([x, z])
        o = np.asarray(others, float).reshape(-1, 2)
        d = np.hypot(o[:, 0] - x, o[:, 1] - z)
        near = o[(d > 1) & (d < 150)]
        for r, t, P, s, lo, hi in (self.items[i] for i in self.near(x, z, 15)):
            m = t.width / 2 + 5
            if (lo - m > c).any() or (hi + m < c).any():
                continue
            d = np.hypot(*(P - c).T)
            k = int(d.argmin())
            if d[k] > m:
                continue
            for Q, S, fwd in ((P[k:], s[k:] - s[k], True), (P[k::-1], s[k] - s[k::-1], False)):
                if S[-1] < 7:
                    continue
                lim = float(S[-1])
                for o in near:
                    e = np.hypot(*(Q - o).T)
                    j = int(e.argmin())
                    if e[j] < m and S[j] > 1:
                        lim = min(lim, float(S[j]) / 2)
                out.append(Arm(r, t, Q, S, lim, fwd))
        if any(not _soft(a.t) for a in out):                        # polna droga po prostu dochodzi do asfaltu
            out = [a for a in out if not _soft(a.t)]
        return out


def find(rs, templates, radius: float = 6.0, have: list[Junction] = (), only: str | None = None) -> tuple[list[Junction], int]:
    """Nowe skrzyżowania (bez tych, które już są) i liczba miejsc, w których się nie mieszczą."""
    net = Network(rs, templates)
    nodes = [n for n in net.nodes(only=only) if len(net.arms(*n)) >= 3]
    near = nodes + [(j.x, j.z) for j in have]
    out, bad = [], 0
    for x, z in nodes:
        if any(np.hypot(j.x - x, j.z - z) < 9 for j in have):
            continue
        j = Junction(round(x, 2), round(z, 2), radius)
        try:
            build(j, net, near)
            out.append(j)
        except TooTight:
            bad += 1
    return out, bad


# ---------------------------------------------------------------- kształt
def clean_strip(img: np.ndarray | None, mirror: bool) -> tuple[float, float]:
    """Kawałek szerokości tekstury (u od, u do) bez linii, pęknięć i przezroczystości."""
    if img is None:
        return (0.5, 0.9) if mirror else (0.2, 0.4)
    a = img[:: max(img.shape[0] // 128, 1)].astype(np.float32)
    k = 64
    cols = np.stack([a[:, int(i * a.shape[1] / k):max(int((i + 1) * a.shape[1] / k), int(i * a.shape[1] / k) + 1)].mean(1)
                     for i in range(k)], 1)
    lum = cols[..., :3].mean(-1)
    solid = cols[..., 3].mean(0) / 255
    ref = np.median(lum.mean(0)[solid > 0.9]) if (solid > 0.9).any() else lum.mean()
    cost = np.abs(lum.mean(0) - ref) + lum.std(0) + 300 * (1 - solid)
    last = k if mirror else k // 2
    n = 10
    best = min(range(5, last - n + 1 - (0 if mirror else 2)), key=lambda i: cost[i:i + n].mean() + 0.6 * cost[i:i + n].max()
               + (0.03 if mirror else 0.12) * i)
    end = best + n
    while end < last - (0 if mirror else 3) and cost[end] < cost[best:best + n].max() * 1.05 + 0.5:
        end += 1
    return best / k, end / k


def look(img: np.ndarray | None, t: roads.Template) -> Look:
    strip = clean_strip(img, bool(t.mirror[0]))
    if img is None:
        return Look(strip)
    solid = img[..., 3].mean(0) / 255 > 0.5
    if not solid.any():
        return Look(strip)
    n, rate = len(solid), t.uv_rate(0)[0]
    u0, u1 = int(solid.argmax()) / n, 1 - int(solid[::-1].argmax()) / n
    left = u0 / rate * t.width
    return Look(strip, left, left if t.mirror[0] else max((rate - u1) / rate * t.width, 0.0))


def _meet(a: Arm, b: Arm, ha: float, hb: float) -> tuple[float, float] | None:
    """Gdzie lewy brzeg a przecina prawy brzeg b (metry wzdłuż osi). Drogi mogą skręcać. ha, hb: pół widocznej szerokości."""
    def line(r, side, h):
        d = np.arange(0.0, min(r.s[-1], 60.0) + 0.25, 0.5)
        P = r.edge(d, side, h)
        return np.r_[-20.0, d], np.concatenate([P[:1] - r.dir(0) * 20, P])      # droga może kończyć się tuż przed drugą
    (da, P), (db, Q) = line(a, 1, ha), line(b, -1, hb)
    u, v = np.diff(P, axis=0)[:, None], np.diff(Q, axis=0)[None]
    d = Q[None, :-1] - P[:-1, None]
    den = u[..., 0] * v[..., 1] - u[..., 1] * v[..., 0]
    ok = np.abs(den) > 1e-9
    den = np.where(ok, den, 1)
    p, q = (d[..., 0] * v[..., 1] - d[..., 1] * v[..., 0]) / den, (d[..., 0] * u[..., 1] - d[..., 1] * u[..., 0]) / den
    i, k = np.nonzero(ok & (p >= 0) & (p <= 1) & (q >= 0) & (q <= 1))
    if not len(i):
        return None
    A, B = da[i] + np.diff(da)[i] * p[i, k], db[k] + np.diff(db)[k] * q[i, k]
    n = int((np.abs(A) + np.abs(B)).argmin())
    return float(A[n]), float(B[n])


def _corner(a: Arm, b: Arm, gap: float, radius: float, ha: float, hb: float):
    """Gdzie na ramionach a i b zaczyna się łuk narożnika. gap: kąt od a do b przeciwnie do zegara."""
    if gap > np.radians(168) or (a.road is b.road and a.fwd != b.fwd):
        w = max(a.t.width, b.t.width) / 2
        return min(w * 0.6 + 1, a.limit - 0.5), min(w * 0.6 + 1, b.limit - 0.5)
    at = _meet(a, b, ha, hb)
    if at:
        ta, tb = at
        va, vb = a.dir(max(ta, 0) + 1)[0], b.dir(max(tb, 0) + 1)[0]
        gap = float(np.clip(np.arccos(np.clip(va @ vb, -1, 1)), np.radians(12), np.radians(168)))
    else:
        s, c = np.sin(gap), np.cos(gap)
        ta, tb = (hb + ha * c) / s, (ha + hb * c) / s
    ta, tb = max(ta, 0.0), max(tb, 0.0)
    if ta + 0.8 > a.limit - 0.5 or tb + 0.8 > b.limit - 0.5 or max(ta, tb) > 45:
        raise TooTight
    # The radius is meant for a right angle. A curve that touches both edges would run far up a sharp fork and pave it over,
    # so there it gets tighter, like a real kerb, and at a wide angle it gets gentler.
    room = min(a.limit - 0.5 - ta, b.limit - 0.5 - tb, 40)
    leg = max(min(radius * float(np.clip(1 / np.tan(gap / 2), 0.7, 1)), room), 0.8)
    if at:                                                          # roads that part slowly: the point between them starts where it is wide enough to see
        k = np.arange(leg, max(room, leg) + 0.25, 0.5)
        wide = np.hypot(*(a.edge(ta + k, 1, ha) - b.edge(tb + k, -1, hb)).T) >= min(radius, 1.2)
        if not wide.any():
            raise TooTight
        leg = float(k[wide.argmax()])
    return ta + leg, tb + leg


def _offset(E: np.ndarray, b: float) -> np.ndarray:
    """Linia przesunięta w lewo o b."""
    v = np.gradient(E, axis=0)
    v /= np.maximum(np.hypot(*v.T), 1e-9)[:, None]
    return E + np.stack([-v[:, 1], v[:, 0]], 1) * b


def _ears(P: np.ndarray) -> np.ndarray:
    """Triangulacja wielokąta prostego (przeciwnie do zegara)."""
    P = np.asarray(P, float)
    idx, out = list(range(len(P))), []
    cr = lambda a, b, c: (b[..., 0] - a[..., 0]) * (c[..., 1] - a[..., 1]) - (b[..., 1] - a[..., 1]) * (c[..., 0] - a[..., 0])
    while len(idx) > 3:
        best = None
        for k in range(len(idx)):
            i, j, l = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            ar = cr(P[i], P[j], P[l])
            if ar <= 1e-9:
                if abs(ar) <= 1e-9:
                    best = k, None
                    break
                continue
            R = P[[q for q in idx if q not in (i, j, l)]]
            if ((cr(P[i], P[j], R) > -1e-9) & (cr(P[j], P[l], R) > -1e-9) & (cr(P[l], P[i], R) > -1e-9)).any():
                continue
            best = k, (i, j, l)
            break
        if best is None:
            raise TooTight                      # wielokąt się przecina
        if best[1]:
            out.append(best[1])
        idx.pop(best[0])
    out.append(tuple(idx))
    return np.array(out)


@dataclass
class Shape:
    outline: np.ndarray                         # obrys pełnej łaty (bez zanikania), przeciwnie do zegara
    tri: np.ndarray                             # (n, 3, 5): x, z, odległość od brzegu, długość wzdłuż, alfa
    inner: np.ndarray                           # (m, 3, 3): x, z, alfa
    band: float                                 # szerokość brzegu
    axis: np.ndarray                            # kierunek najważniejszej drogi
    t: roads.Template
    prio: int
    arms: list[Arm]
    ends: list[float]                           # dokąd sięga pełna łata na każdym ramieniu


def build(j: Junction, net: Network, nodes=(), templates=None, looks=lambda name: Look()) -> Shape:
    """Liczy kształt skrzyżowania z obecnego przebiegu dróg."""
    arms = net.arms(j.x, j.z, nodes)
    if len(arms) < 3:
        raise TooTight
    far = lambda a: a.at(min(max(a.t.width, 10.0), a.s[-1]))[0] - a.at(0)[0]
    ang = [float(np.arctan2(*far(a)[::-1])) for a in arms]
    order = np.argsort(ang)
    arms, ang = [arms[i] for i in order], [ang[i] for i in order]
    n = len(arms)
    gaps = [(ang[(i + 1) % n] - ang[i]) % (2 * np.pi) for i in range(n)]
    if min(gaps) < np.radians(18):
        raise TooTight
    main = max(range(n), key=lambda i: (arms[i].road.prio, arms[i].t.width, arms[i].s[-1]))
    t = (templates or {}).get(j.template.lower()) or arms[main].t
    mine = looks(t.name.lower())

    def half(a: Arm, side: int) -> float:
        """Od osi do widocznego brzegu drogi, bez przezroczystego marginesu tekstury."""
        k = looks(a.t.name.lower())
        return max(a.t.width / 2 - (k.left if (side > 0) == a.fwd else k.right), a.t.width * 0.2)
    cs = [_corner(arms[i], arms[(i + 1) % n], gaps[i], j.radius, half(arms[i], 1), half(arms[(i + 1) % n], -1)) for i in range(n)]
    ends = [min(max(cs[i][0], cs[i - 1][1]) + 0.3, arms[i].s[-1] - 0.3) for i in range(n)]
    # obrys idzie widocznym brzegiem dróg; na zewnątrz zostaje wąski pas marginesu tekstury, a do środka pas z linią
    pad = min(mine.left, 0.5)
    band = min(mine.strip[0] * t.width / (2 if t.mirror[0] else 1), 0.42 * min(a.t.width for a in arms))
    band = min(max(band - mine.left, 0.15), 0.8 * min(half(a, k) for a in arms for k in (1, -1)))
    bands, inner_poly, outline, inner = [], [], [], []
    for i in range(n):
        a, b = arms[i], arms[(i + 1) % n]
        fa, fb = cs[i]
        ea, eb = ends[i], ends[(i + 1) % n]
        ha, hb = half(a, 1), half(b, -1)
        A = a.edge(np.linspace(ea, fa, max(int((ea - fa) / 1.5), 1) + 1), 1, ha) if ea - fa > 0.05 else a.edge(fa, 1, ha)
        B = b.edge(np.linspace(fb, eb, max(int((eb - fb) / 1.5), 1) + 1), -1, hb) if eb - fb > 0.05 else b.edge(fb, -1, hb)
        p0, p3, da, db = A[-1], B[0], -a.dir(fa)[0], -b.dir(fb)[0]
        den = da[0] * db[1] - da[1] * db[0]
        chord = float(np.hypot(*(p3 - p0)))
        la = lb = 0.0
        if gaps[i] < np.radians(168) and abs(den) > 1e-6:
            d = p3 - p0
            la, lb = (d[0] * db[1] - d[1] * db[0]) / den, (d[0] * da[1] - d[1] * da[0]) / den
        if la > 0 and lb > 0:
            phi = np.pi - gaps[i]
            k = 4 / 3 * np.tan(phi / 4) / np.tan(phi / 2)
            la, lb = min(la * k, chord * 0.6), min(lb * k, chord * 0.6)       # a long handle would make a bump on the road
        else:
            la = lb = chord / 3
        q = np.linspace(0, 1, max(int(chord / 0.8), 6) + 1)[:, None]
        C = (1 - q) ** 3 * p0 + 3 * q * (1 - q) ** 2 * (p0 + da * la) + 3 * q * q * (1 - q) * (p3 + db * lb) + q ** 3 * p3
        E = np.concatenate([A[:-1], C, B[1:]])
        E = E[np.r_[True, np.hypot(*np.diff(E, axis=0).T) > 1e-3]]
        # zanikanie wzdłuż obu ramion
        ta = np.array([min(ea + FADE, a.s[-1])])
        tb = np.array([min(eb + FADE, b.s[-1])])
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(E, axis=0).T))]
        full = np.concatenate([a.edge(ta, 1, ha), E, b.edge(tb, -1, hb)])
        wa, wb = a.dir(ta)[0], b.dir(tb)[0]
        va, vb = a.dir(ea)[0], b.dir(eb)[0]    # końce równo w poprzek dróg, żeby pasy sąsiadów się stykały

        def moved(by):
            """Obrys odsunięty o by metrów do środka (obrys biegnie do środka ramieniem a, wnętrze jest po lewej)."""
            I = _offset(E, by)
            I[0], I[-1] = E[0] + np.array([va[1], -va[0]]) * by, E[-1] + np.array([-vb[1], vb[0]]) * by
            return I, np.concatenate([[full[0] + np.array([wa[1], -wa[0]]) * by], I, [full[-1] + np.array([-wb[1], wb[0]]) * by]])
        (I, out_i), (O, out_o) = moved(band), moved(-pad)
        vb = wb
        S = np.r_[s[0] - np.hypot(*(full[1] - full[0])), s, s[-1] + np.hypot(*(full[-1] - full[-2]))]
        al = np.r_[0.0, np.ones(len(E)), 0.0]
        X = np.column_stack([out_o, np.full(len(S), mine.left - pad), S, al])
        Y = np.column_stack([out_i, np.full(len(S), mine.left + band), S, al])
        bands += [np.stack([X[:-1], X[1:], Y[:-1]], 1), np.stack([Y[:-1], X[1:], Y[1:]], 1)]
        outline.append(O)
        inner_poly.append(I)
        # środek pasa zanikania na ramieniu b (między pasami brzegowymi)
        hl = half(b, 1)
        r0 = b.edge(eb, -1, hb)[0] + np.array([-b.dir(eb)[0][1], b.dir(eb)[0][0]]) * band
        l0 = b.edge(eb, 1, hl)[0] - np.array([-b.dir(eb)[0][1], b.dir(eb)[0][0]]) * band
        r1 = b.edge(tb, -1, hb)[0] + np.array([-vb[1], vb[0]]) * band
        l1 = b.edge(tb, 1, hl)[0] - np.array([-vb[1], vb[0]]) * band
        r0, l0, r1, l1 = np.r_[r0, 1], np.r_[l0, 1], np.r_[r1, 0], np.r_[l1, 0]
        inner += [np.stack([r0, r1, l0])[None], np.stack([l0, r1, l1])[None]]
    # obrys: ramię a (lewy brzeg) -> ramię b (prawy brzeg) i dalej, czyli przeciwnie do zegara
    loop = np.concatenate(inner_poly)
    loop = loop[np.hypot(*(loop - np.roll(loop, 1, 0)).T) > 1e-3]
    f = _ears(loop)
    inner.insert(0, np.concatenate([loop[f], np.ones((*f.shape, 1))], -1))
    axis = arms[main].dir(min(ends[main], arms[main].s[-1]))[0]
    return Shape(np.concatenate(outline), np.concatenate(bands), np.concatenate(inner), band, axis, t,
                 max(a.road.prio for a in arms) + 1, arms, ends)


def _facing(P: np.ndarray) -> np.ndarray:
    P = P.copy()
    m = roads._turn(P) < 0
    P[m] = P[m][:, [0, 2, 1]]
    return P[np.abs(roads._turn(P)) > 1e-6]


def _columns(sh: Shape, strip: tuple[float, float]) -> tuple[np.ndarray, np.ndarray, list]:
    """Trójkąty brzegu i środka z kolumnami x, z, u0, v0, u1, v1, alfa oraz cięcia środka na paski tekstury."""
    t, (u_a, u_b), w = sh.t, strip, sh.t.width
    (ru0, rv0), (ru1, rv1) = t.uv_rate(0), t.uv_rate(1)
    ax, c = sh.axis, sh.outline.mean(0)
    across = lambda P: (P[..., 0] - c[0]) * ax[1] - (P[..., 1] - c[1]) * ax[0]
    along = lambda P: (P[..., 0] - c[0]) * ax[0] + (P[..., 1] - c[1]) * ax[1]
    over = lambda P: [(across(P) / w + 0.5) * ru1, along(P) / w * rv1]
    B = _facing(sh.tri)
    B = np.stack([B[..., 0], B[..., 1], np.where(B[..., 2] > 0, np.minimum(B[..., 2] * ru0 / w, u_a), B[..., 2] * ru0 / w), B[..., 3] / w * rv0,
                  *over(B), B[..., 4]], -1)
    step = (u_b - u_a) * w / ru0                                    # szerokość paska czystej nawierzchni w metrach
    return B, _facing(sh.inner), [lambda P: across(P) / step, step, across, along, over]


def _fold(P, sh, strip, fn) -> np.ndarray:
    """Współrzędne tekstury środka: czysty pasek odbijany na przemian. Trójkąty są już pocięte na paski."""
    (u_a, u_b), (_, step, across, along, over) = strip, fn
    q = across(P) / step
    k = np.floor(q.mean(1, keepdims=True))
    f = np.clip(q - k, 0, 1)
    f = np.where(k % 2 == 0, f, 1 - f)
    return np.stack([P[..., 0], P[..., 1], u_a + f * (u_b - u_a), along(P) / sh.t.width * sh.t.uv_rate(0)[1],
                     *over(P), P[..., 2]], -1)


def preview(sh: Shape, strip: tuple[float, float]) -> np.ndarray:
    """Trójkąty do podglądu 3D, w formacie roads.preview."""
    B, I, fn = _columns(sh, strip)
    P, cnt = roads._slice(I, np.full(len(I), 3), fn[0])
    F = np.concatenate([P[cnt > k + 1][:, [0, k, k + 1]] for k in range(1, P.shape[1] - 1)])
    T = np.concatenate([B, _fold(F, sh, strip, fn)])
    for _ in range(3):                                              # drobne trójkąty, żeby podgląd nie tonął w terenie
        e = np.hypot(*(T[:, [1, 2, 0], :2] - T[:, :, :2]).transpose(2, 0, 1))
        big = e.max(1) > 2.5
        if not big.any():
            break
        Q, k = T[big], e[big].argmax(1)
        r = np.arange(len(Q))
        a, b, c = Q[r, k], Q[r, (k + 1) % 3], Q[r, (k + 2) % 3]
        m = (a + b) / 2
        T = np.concatenate([T[~big], np.stack([a, m, c], 1), np.stack([m, b, c], 1)])
    return T.reshape(-1, 7).astype(np.float32)


def compile_mesh(lv: Level, sh: Shape, strip) -> roads.Mesh | None:
    B, I, fn = _columns(sh, strip)
    T = np.concatenate([roads.cut(lv, B), _fold(roads.cut(lv, I, (fn[0],)), sh, strip, fn)])
    if not len(T):
        return None
    part = (T[..., 0].mean(1) // 25).astype(int) * 10000 + (T[..., 1].mean(1) // 25).astype(int)
    return roads.weld(lv, T, np.unique(part, return_inverse=True)[1], lambda V: V[:, 2:7], sh.prio)


# ---------------------------------------------------------------- teren
def level_ground(st: edit.Stroke, sh: Shape, shoulder: float = 4.0):
    """Łączy wysokości wszystkich ramion w jedną gładką płaszczyznę."""
    lv = st.lv
    ref, h = [], []
    for a, e in zip(sh.arms, sh.ends):
        d = min(e + 2, a.s[-1])
        for k in (-0.4, 0, 0.4):
            v = a.dir(d)[0]
            p = a.at(d)[0] + np.array([-v[1], v[0]]) * k * a.t.width
            ref.append(p)
            h.append(float(lv.height_at(*a.at(d)[0])))
    ref, h = np.array(ref), np.array(h)
    pad = lv.scale * 0.75
    lo = np.clip(np.floor((sh.outline.min(0) - pad - shoulder + lv.half) / lv.scale).astype(int), 0, lv.n)
    hi = np.clip(np.ceil((sh.outline.max(0) + pad + shoulder + lv.half) / lv.scale).astype(int) + 1, 0, lv.n)
    if (hi <= lo).any():
        return None
    X, Z = np.meshgrid(np.arange(lo[0], hi[0]) * lv.scale - lv.half, np.arange(lo[1], hi[1]) * lv.scale - lv.half)
    D = edit.polygon_distance(X, Z, sh.outline)
    w = 1 / ((X[..., None] - ref[:, 0]) ** 2 + (Z[..., None] - ref[:, 1]) ** 2 + 0.5) ** 1.5
    target = (w * h).sum(-1) / w.sum(-1)
    k = np.clip(1 + (D + pad) / max(shoulder, 1e-3), 0, 1)
    k = k * k * (3 - 2 * k)
    # na samych drogach poza skrzyżowaniem profil drogi zostaje
    for a, e in zip(sh.arms, sh.ends):
        P = a.at(np.arange(e, min(e + shoulder + 8, a.s[-1]), 1.0))
        if len(P):
            d = np.sqrt(((X[..., None] - P[:, 0]) ** 2 + (Z[..., None] - P[:, 1]) ** 2).min(-1))
            k = np.where((D < -0.5) & (d < a.t.width / 2 + pad), k * np.clip(1 + (D + 0.5) / 3, 0, 1), k)
    r0, r1, c0, c1 = int(lo[1]), int(hi[1]), int(lo[0]), int(hi[0])
    st.touch("height", r0, r1, c0, c1)
    q = lv.height[r0:r1, c0:c1]
    q += ((target - q) * k).astype(np.float32)
    np.maximum(q, 0, out=q)
    lv.dirty.add("height")
    return r0, r1, c0, c1


# ---------------------------------------------------------------- pliki
def load_state(lv: Level) -> list[Junction]:
    f = state_file(lv.path, STATE_FILE)
    if not f.exists():
        return []
    out = []
    for d in json.loads(f.read_text("utf-8")):
        j = Junction(float(d["x"]), float(d["z"]), float(d.get("radius", 6)), str(d.get("template", "")))
        if all(np.hypot(j.x - k.x, j.z - k.z) > 1 for k in out):    # dwa w jednym punkcie migotałyby w grze
            out.append(j)
    return out


def outdated(lv: Level) -> bool:
    """Siatki z wcześniejszej wersji edytora, do policzenia od nowa przy zapisie."""
    f = state_file(lv.path, CON)
    return f.exists() and "loadMesh" in (t := f.read_text("latin-1")) and not re.search(rf"(?:ksztalt|shape) {VERSION} ", t)


def shapes(js: list[Junction], rs, templates, looks) -> tuple[dict[Junction, Shape], list[Junction]]:
    """Kształty wszystkich skrzyżowań i lista tych, których drogi już nie tworzą. looks: nazwa szablonu -> Look."""
    net, nodes = Network(rs, templates), [(j.x, j.z) for j in js]
    out, bad = {}, []
    for j in js:
        try:
            out[j] = build(j, net, nodes, templates, looks)
        except TooTight:
            bad.append(j)
    return out, bad


def holes(sh: dict[Junction, Shape]) -> dict[str, list[np.ndarray]]:
    """Obrysy skrzyżowań według nazw dróg, które pod nimi przechodzą."""
    out: dict[str, list[np.ndarray]] = {}
    for s in sh.values():
        for name in {a.road.name for a in s.arms}:
            out.setdefault(name, []).append(s.outline)
    return out


_HOOK = re.compile(r"^[ \t]*run[ \t]+/?(?:Skrzyzowania|Junctions)\.con", re.I | re.M)


def _game_part(t: str) -> tuple[int, int]:
    """Where Init.con keeps the lines that only the game runs: the else part of the BF2Editor condition."""
    m = re.search(r"^[ \t]*if\s+v_arg1\s*==\s*BF2Editor\b.*?^[ \t]*else\b(.*?)(?=^[ \t]*endif\b)", t, re.I | re.M | re.S)
    return m.span(1) if m else (0, 0)


def hook_missing(lv: Level) -> bool:
    """BF2Editor pisze Init.con od nowa i gubi wpis o skrzyżowaniach. The entry may stand only in the part for the game: run in
    BF2Editor, the junctions would lie over the ground while the lightmaps are made and leave black patches under them."""
    f = lv.path / "Init.con"
    if not state_file(lv.path, CON).exists() or not f.exists():
        return False
    t = f.read_bytes().decode("latin-1")
    a, b = _game_part(t)
    at = [m.start() for m in _HOOK.finditer(t)]
    return not at or b > 0 and not all(a <= k < b for k in at)


def hook(lv: Level, bk: Backup) -> bool:
    f = lv.path / "Init.con"
    if not hook_missing(lv):
        return False
    t = re.sub(_HOOK.pattern + r"[^\r\n]*(?:\r?\n)?", "", f.read_bytes().decode("latin-1"), flags=re.I | re.M)
    m = re.search(r"^else\b.*?^run\s+CompiledRoads\.con[^\r\n]*", t, re.I | re.M | re.S)
    if not m:
        return False
    bk.keep(f).write_bytes((t[:m.end()] + "\r\nrun " + CON + t[m.end():]).encode("latin-1"))
    return True


def export(lv: Level, js: list[Junction], sh: dict[Junction, Shape], looks, bk: Backup) -> int:
    """Zapisuje siatki skrzyżowań i ich listę dla gry."""
    built = []
    for j in js:
        if j in sh:
            m = compile_mesh(lv, sh[j], looks(sh[j].t.name.lower()).strip)
            if m is not None:
                built.append((sh[j].t.name, m, m.dump()))
    p = lv.path
    if not built and not (p / CON).exists() and not js:
        return 0
    text, keep = f"rem *** Junctions made by PR Portable Map Editor, shape {VERSION} ***\n\n", set()
    (p / "Roads").mkdir(exist_ok=True)
    for i, (name, m, data) in enumerate(built, 1):
        f = p / "Roads" / f"{PREFIX}{i}_compiled.mesh"
        bk.keep(f).write_bytes(data)
        keep.add(f.name)
        text += (f"object.create {name}\nobject.geometry.loadMesh Levels\\{lv.name}\\Roads\\{f.name}\n"
                 "object.absoluteposition " + "/".join(f"{v:.6g}" for v in m.pos) + "\n\n")
    for f in (p / "Roads").glob(PREFIX + "*_compiled.mesh"):       # tylko pliki, które sam utworzył
        if f.name not in keep:
            bk.keep(f)
            f.unlink()
    bk.keep(p / CON).write_bytes(text.replace("\n", "\r\n").encode("latin-1"))
    f = p / STATE_FILE
    f.parent.mkdir(parents=True, exist_ok=True)
    bk.keep(f).write_text(json.dumps([j.__dict__ for j in js]), "utf-8")
    hook(lv, bk)
    return len(built)
