"""Rurociągi z klocków PR: prosta trasa zamienia się w rury, kolana i podpory połączone kołnierzami.

Miejsca łączenia wziąłem z siatek i sprawdziłem na mapach PR, gdzie te same klocki stoją w tych samych odległościach. Rura jest sztywna,
więc teren goni małymi załamaniami na złączach, których nie widać spod kołnierza.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .i18n import _t
from . import objects as ob

Y = np.array([0.0, 1.0, 0.0])


@dataclass(frozen=True)
class Port:
    pos: tuple
    dir: tuple                                  # na zewnątrz


@dataclass(frozen=True)
class Kind:
    title: str
    straights: tuple                            # (nazwa, długość między złączami, pozycja lewego końca x)
    bends: dict                                 # kąt -> (nazwa, złącze, złącze)
    radius: float
    height: float                               # domyślna wysokość osi nad ziemią
    kink: float                                 # największe załamanie na złączu w stopniach
    slack: float                                # o tyle rura może wisieć wyżej, niż trzeba, zanim wezmę krótsze odcinki
    support: tuple | None = None                # (nazwa, oś rury nad punktem zaczepienia, spód, odstęp, obrót względem rury)
    extra: tuple | None = None                  # zawór: (nazwa, długość, przesunięcie osi)


_R = math.sqrt(0.5)
KINDS = {
    "wpipe": Kind(_t("Cienka rura z kołnierzami (0,5 m)"),
                  tuple((f"wpipe_{n:02d}m", n + 0.04, -n / 2 - 0.02) for n in (50, 30, 10, 6, 2)),
                  {90: ("wpipe_bend", Port((0.45, 0.19, 0.0), (1, 0, 0)), Port((-0.23, -0.41, 0.0), (0, -1, 0)))}, 0.27, 0.95, 5.0, 0.7,
                  ("wpipe_support", 0.55, -0.42, 9.0, 0.0), ("wpipe_valve", 1.24, (0.0, 0.27, -0.06))),
    "pipeline": Kind(_t("Gruby rurociąg (1,9 m)"), (("pipeline_60m", 60.0, -30.0), ("pipeline_30m", 30.0, -14.96)),
                     {90: ("pipeline_curve90deg", Port((-8.8, 0.0, 8.94), (0, 0, 1)), Port((10.4, 0.0, -8.05), (1, 0, 0))),
                      45: ("pipeline_curve45deg", Port((-5.62, 0.0, 13.4), (0, 0, 1)), Port((6.59, 0.0, -12.81), (_R, 0, -_R)))}, 1.07, 4.5, 4.0, 1.5,
                     ("pipeline_rig", 3.5, -5.79, 30.0, 90.0)),
    "vent": Kind(_t("Rura wentylacyjna (1,3 m)"), (("vent_pipe_10m", 10.0, -10.0), ("vent_pipe_5m", 5.0, -5.0)),
                 {90: ("vent_pipe_curve90deg", Port((0.0, 0.0, 0.0), (-1, 0, 0)), Port((1.0, 0.0, 1.0), (0, 0, 1)))}, 0.63, 0.68, 5.0, 0.4)}


@dataclass
class Plan:
    pipes: list = field(default_factory=list)
    supports: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    axis: list = field(default_factory=list)    # złącza po kolei, do podglądu
    length: float = 0.0

    def objects(self) -> list:
        return self.pipes + self.supports


def available(lib) -> list[str]:
    return [k for k, q in KINDS.items() if any(s[0] in lib.templates for s in q.straights)]


def _kit(k: Kind, lib) -> Kind:
    """Bez klocków, których mod nie ma."""
    T = lib.templates
    return replace(k, straights=tuple(s for s in k.straights if s[0] in T), bends={a: b for a, b in k.bends.items() if b[0] in T},
                   support=k.support if k.support and k.support[0] in T else None, extra=k.extra if k.extra and k.extra[0] in T else None)


def _ports(kind: Kind, name: str) -> tuple | None:
    for n, L, x in kind.straights:
        if n == name:
            return Port((x, 0, 0), (-1, 0, 0)), Port((x + L, 0, 0), (1, 0, 0))
    for n, a, b in kind.bends.values():
        if n == name:
            return a, b
    if kind.extra and kind.extra[0] == name:
        _, L, c = kind.extra
        return Port((-L / 2, c[1], c[2]), (-1, 0, 0)), Port((L / 2, c[1], c[2]), (1, 0, 0))
    return None


def open_ends(objs, key: str) -> list[tuple[np.ndarray, np.ndarray]]:
    """Wolne końce rur stojących na mapie: (miejsce, kierunek na zewnątrz)."""
    P, D = [], []
    for o in objs:
        for q in _ports(KINDS[key], o.name.lower()) or ():
            R = ob.rotation(o.yaw, o.pitch, o.roll)
            P.append(R @ np.array(q.pos, float) + o.pos)
            D.append(R @ np.array(q.dir, float))
    if not P:
        return []
    A = np.array(P)
    return [(p, d) for i, (p, d) in enumerate(zip(P, D)) if (np.linalg.norm(A - p, axis=1) < 0.6).sum() == 1]


def _frame(x, y) -> np.ndarray:
    """Kolumny: x, y poprawione do prostopadłego, x × y."""
    x = np.asarray(x, float) / np.linalg.norm(x)
    y = y - x * (x @ y)
    y = y / np.linalg.norm(y)
    return np.stack([x, y, np.cross(x, y)], 1)


def _obj(name: str, R, p, lib) -> ob.Obj:
    yaw, pitch, roll = ob.angles(R)
    t = lib.templates.get(name)
    return ob.Obj(t.name if t else name, 0, 0, 0).moved(x=p[0], y=p[1], z=p[2], yaw=yaw, pitch=pitch, roll=roll)


def _turned(b, t: float) -> tuple[Port, Port]:
    """Wejście i wyjście kolana dla skrętu t. To samo kolano wzięte od drugiej strony skręca w przeciwną."""
    _, p, q = b
    s = float(np.cross(-np.array(p.dir, float), q.dir)[1])
    return (q, p) if s * t < -0.1 else (p, q)


def _arms(p: Port, q: Port) -> tuple[float, float]:
    """Od złącza do punktu, w którym przecinają się osie obu ramion."""
    n = np.array
    a, da, c, dc = n(p.pos, float), n(p.dir, float), n(q.pos, float), n(q.dir, float)
    s = np.linalg.lstsq(np.stack([-da, dc], 1), c - a, rcond=None)[0]
    return float(s[0]), float(s[1])


def route(key: str, clicks, start=None) -> list[tuple[np.ndarray, float]]:
    """Odcinki [(kierunek poziomy, długość)] z zakrętami tylko takimi, na jakie są kolana."""
    legs, P = [], [np.array(c, float) for c in clicks]
    d = None
    if start is not None:
        P[0], v = np.array(start[0])[[0, 2]], np.array(start[1])[[0, 2]]
        d = v / np.linalg.norm(v) if np.linalg.norm(v) > 0.3 else None
    turns = [0] + [s * a for a in KINDS[key].bends for s in (1, -1)]
    at = P[0]
    for p in P[1:]:
        v = p - at
        if np.linalg.norm(v) < 0.5:
            continue
        if d is not None:
            opts = [(np.array([d[0] * math.cos(a) + d[1] * math.sin(a), d[1] * math.cos(a) - d[0] * math.sin(a)]), t)
                    for t in turns for a in (math.radians(t),)]
            e, t = max(opts, key=lambda q: q[0] @ v)
            L = float(e @ v)
            if L < 0.5:
                continue
            if t == 0 and legs:
                legs[-1] = legs[-1][0], legs[-1][1] + L, legs[-1][2]
            else:
                legs.append((e, L, t))
            d = e
        else:
            d, L = v / np.linalg.norm(v), float(np.linalg.norm(v))
            legs.append((d, L, 0))
        at = at + d * L
    return legs


def _fill(S: float, straights, longest: float) -> list[tuple]:
    """Klocki, których suma jest najbliższa S."""
    q = [s for s in straights if s[1] <= longest + 0.1] or [straights[-1]]
    out, low = [], q[-1][1]
    for s in q:
        while S >= s[1] - (low / 2 if s is q[-1] else 0):
            out.append(s)
            S -= s[1]
    return out


def _heights(x, g, kink: float, y0=None, slope0=None, corner=()) -> np.ndarray:
    """Linia jak najbliżej g i nie niżej, która na złączach załamuje się najwyżej o kink stopni.

    corner: punkty wewnątrz kolan. Tam oba ramiona mogą mieć różny spadek, bo biegną w różne strony.
    Kolejne rzuty na warunki: każde za duże załamanie prostuje się trzema sąsiednimi punktami, a potem linia wraca nad ziemię.
    """
    y, h = np.array(g, float), np.diff(x)
    if y0 is not None:
        if slope0 is not None:                  # istniejąca rura ma swój kierunek: traktuję ją jak odcinek przed początkiem
            y, g = np.r_[y0 - 10 * slope0, y0, g[1:]], np.r_[-1e9, -1e9, g[1:]]
            return _relax(y, g, np.r_[10, h], kink, [c + 1 for c in corner], 2)[1:]
        y[0] = y0
    return _relax(y, np.array(g, float), h, kink, corner, 0 if y0 is None else 1)


def _relax(y, g, h, kink, corner, fixed: int) -> np.ndarray:
    """fixed: ile pierwszych punktów ma zostać na miejscu."""
    n = len(y)
    k = np.full(n, math.tan(math.radians(kink)))
    k[list(corner)] = 1e9
    free = (np.arange(n) >= fixed).astype(float)
    w0, w2 = np.r_[0, 1 / h[:-1], 0] if n > 2 else np.zeros(n), np.r_[0, 1 / h[1:], 0] if n > 2 else np.zeros(n)
    for step in range(600):
        worst = 0.0
        for c in range(3):                      # co trzeci punkt, więc poprawki się nie zazębiają
            i = np.arange(1 + c, n - 1, 3)
            if not len(i):
                continue
            b = (y[i + 1] - y[i]) * w2[i] - (y[i] - y[i - 1]) * w0[i]
            v = np.clip(b, -k[i], k[i]) - b
            A = np.stack([w0[i] * free[i - 1], -(w0[i] + w2[i]) * free[i], w2[i] * free[i + 1]])
            q = v / np.maximum((A * A).sum(0), 1e-12)
            y[i - 1] += A[0] * q
            y[i] += A[1] * q
            y[i + 1] += A[2] * q
            worst = max(worst, float(np.abs(v).max()))
        low = np.where(free > 0, g - y, 0).max()
        if worst < 1e-4 and low < 0.05:
            break
        if step < 590:                          # na koniec ważniejsze są złącza
            y = np.where(free > 0, np.maximum(y, g), y)
    return y


def plan(lib, lv, clicks, key: str = "wpipe", height: float | None = None, supports: bool = True, valve: float = 0.0, follow: bool = True,
         start=None) -> Plan | None:
    """start: (miejsce, kierunek) wolnego końca istniejącej rury."""
    k = _kit(KINDS[key], lib)
    H = k.height if height is None else height
    if len(clicks) < 2 or not k.straights:
        return None
    legs = [q for q in route(key, clicks, start) if q[2] == 0 or abs(q[2]) in k.bends]
    if not legs:
        return None
    # klocki: ("p", rura) albo ("b", kąt), a w wyliczeniach wysokości kolano to dwa ramiona
    P0 = np.array(start[0])[[0, 2]] if start is not None else np.array(clicks[0], float)
    out, best = Plan(), None
    for longest in sorted({s[1] for s in k.straights}, reverse=True):
        items, X, at, corner = [], [P0], P0, []
        for i, (d, S, t) in enumerate(legs):
            a = _arms(*_turned(k.bends[abs(t)], t)) if t else (0, 0)
            nx = legs[i + 1][2] if i + 1 < len(legs) else 0
            z = _arms(*_turned(k.bends[abs(nx)], nx)) if nx else (0, 0)
            if t:
                items.append(("b", t, i))
                corner.append(len(X))
                X += [at + legs[i - 1][0] * a[0], at + legs[i - 1][0] * a[0] + d * a[1]]
                at = X[-1]
            S = max(S - a[1] - z[0], 0)
            q = at + d * S                      # na stoku rura sięga w poziomie krócej, niż ma długości
            S *= math.hypot(1, (float(lv.height_at(*q)) - float(lv.height_at(*at))) / max(S, 1.0))
            run = _fill(S, k.straights, longest)
            if not run and not t and not nx:
                run = [k.straights[-1]]
            if k.extra and valve and run:       # zawory mniej więcej co valve metrów, w złączach
                q, since = [], valve / 2
                for s in run:
                    q.append(s)
                    since += s[1]
                    if since >= valve:
                        q.append(None)
                        since = 0
                run = q if q[-1] is not None or len(q) > 1 else q[:-1]
            for s in run:
                items.append(("v", None, i) if s is None else ("p", s, i))
                L = k.extra[1] if s is None else s[1]
                q = at + d * L
                at = at + d * L / math.hypot(1, (float(lv.height_at(*q)) - float(lv.height_at(*at))) / L)
                X.append(at)
        X = np.array(X)
        x = np.r_[0, np.cumsum(np.linalg.norm(np.diff(X, axis=0), axis=1))]
        # najwyższy grunt pod każdym odcinkiem, nie tylko pod złączami
        T = np.linspace(0, 1, 13)
        Q = X[:-1, None] + (X[1:] - X[:-1])[:, None] * T[None, :, None]
        G = lv.height_at(Q[..., 0], Q[..., 1])
        g = lv.height_at(X[:, 0], X[:, 1]) + H
        bump = np.maximum((G - (G[:, :1] * (1 - T) + G[:, -1:] * T)).max(1) - max(H - k.radius, 0), 0)      # garb między złączami
        g = np.maximum(g + np.r_[bump, 0], g + np.r_[0, bump])
        y0 = float(start[0][1]) if start is not None else None
        s0 = None
        if start is not None:
            v = np.array(start[1])
            s0 = float(v[1] / max(np.hypot(v[0], v[2]), 1e-6))
        y = _heights(x, g, k.kink, y0, s0, corner) if follow else np.full(len(g), g.max() if y0 is None else y0)
        air = float((y - g).max())
        cost = len(items) + 60 * max(air - k.slack, 0)       # krótkie rury dopiero wtedy, gdy długie wisiałyby za wysoko
        if best is None or cost < best[0]:
            best = cost, items, X, x, y, air
        if not follow or air < k.slack:
            break
    _, items, X, x, y, air = best
    # ustawianie: każdy klocek zaczyna się tam, gdzie naprawdę skończył się poprzedni
    p, n = np.array([X[0][0], y[0], X[0][1]]), 0
    out.axis.append(p)
    under = 0
    for what, s, i in items:
        d = legs[i][0]
        rise = lambda j: (y[j + 1] - p[1]) / max(x[j + 1] - x[j], 1e-6)
        if what in "pv":
            m = rise(n)
            v = np.array([d[0], m, d[1]]) / math.sqrt(1 + m * m)
            R = _frame(v, Y)
            name, L, a = s if what == "p" else (k.extra[0], k.extra[1], None)
            local = np.array([a, 0, 0]) if what == "p" else np.array([-L / 2, *k.extra[2][1:]])
            out.pipes.append(_obj(name, R, p - R @ local, lib))
            e = p + v * L
            n += 1
        else:
            name, (a, b) = k.bends[abs(s)][0], _turned(k.bends[abs(s)], s)
            c, m = legs[i - 1][0], rise(n)
            v = np.array([c[0], m, c[1]]) / math.sqrt(1 + m * m)
            m2 = (y[n + 2] - y[n + 1]) / max(x[n + 2] - x[n + 1], 1e-6)
            w = np.array([d[0], m2, d[1]]) / math.sqrt(1 + m2 * m2)
            R = _frame(v, w) @ _frame(-np.array(a.dir, float), np.array(b.dir, float)).T
            o = p - R @ np.array(a.pos, float)
            out.pipes.append(_obj(name, R, o, lib))
            e = o + R @ np.array(b.pos, float)
            L = float(np.linalg.norm(e - p))
            n += 2
        for t in (0.25, 0.5, 0.75):
            c = p * (1 - t) + e * t
            under += what != "b" and c[1] - float(lv.height_at(c[0], c[2])) < -k.radius
        out.length += L
        p = e
        out.axis.append(p)
    if supports and k.support:
        _supports(out, items, k, lib, lv)
    if air > max(k.slack, 1.0) and follow:
        out.notes.append(_t("Miejscami rura wisi {0:.1f} m wyżej, niż ustawiono, bo teren jest nierówny").format(air))
    if under:
        out.notes.append(_t("Miejscami rura wchodzi pod ziemię"))
    return out


def _supports(out: Plan, items, k: Kind, lib, lv) -> None:
    name, up, base, gap, turn = k.support
    high, since = 0, gap
    for j, (what, s, _) in enumerate(items):
        a, b = out.axis[j], out.axis[j + 1]
        L = float(np.linalg.norm(b - a))
        if what != "p":
            since += L
            continue
        d = (b - a) / L
        t = max(gap - since, min(1.5, L * 0.25) if since >= gap or not j else 0.0)
        while t < L - min(0.4, L * 0.2):
            c = a + d * t
            y = c[1] - up
            if y + base - float(lv.height_at(c[0], c[2])) > 0.3:
                high += 1
            else:
                yaw = math.degrees(math.atan2(d[0], d[2])) - 90 + turn
                out.supports.append(_obj(name, ob.rotation(yaw, 0, 0), (c[0], y, c[2]), lib))
            t += gap
        since = L - (t - gap)
    if high:
        out.notes.append(_t("Podpory niesięgające ziemi, więc pominięte: {0}. Obniż rurę, jeśli mają stać.").format(high))
