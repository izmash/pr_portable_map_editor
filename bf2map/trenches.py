"""Okopy z gotowych obiektów (izmash_pack/trenches): narysowana linia -> ciąg modułów i dopasowany do nich teren.

Moduł ma lokalnie x wzdłuż okopu, y w stronę nieprzyjaciela i 0 na poziomie terenu. Każdy koniec to takie samo złącze.
Teren pod modułem schodzi pod dno, a przy bokach podchodzi na nasyp, żeby nie było pod nim szpary.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np

from . import digging, edit, growth, objects as ob
from .level import Level

DATA = Path(__file__).parent / "trench_kit"
WINTER = "_zima"
STYLES = {"mixed": "Varied", "straight": "Straight", "zigzag": "Zigzag", "traverse": "Traverses (90° bends)"}
ENDS = {"okop_koniec_rampa": "Ramp down", "okop_koniec": "Dead end", "okop_bunkier_mg": "MG bunker",
        "okop_gniazdo_mg": "MG nest", "okop_mozdzierz": "Mortar pit", "okop_ziemianka_mala": "Dugout",
        "": "Open (to continue later)"}
JOINER = "okop_lacznik"
REACH = 6.0                     # z tej odległości linia łączy się z istniejącym okopem
ROOF, DEEP = .25, 5.0          # jak wysoko nad nasyp i jak głęboko pod teren może trafić wierzchołek
STEEP = 0.21                    # większy spadek źle wygląda i trudno po nim chodzić
# (moduł, wejście, wyjście, kara za użycie)
_BLOCKS = [("okop_prosty_8m", 0, 1, 0.0), ("okop_prosty_16m", 0, 1, 0.05), ("okop_prosty_4m", 0, 1, 0.1), ("okop_prosty_2m", 0, 1, 0.3)] + [
    (n, i, 1 - i, w) for n, w in (("okop_luk_15", .16), ("okop_luk_30", .12), ("okop_luk_45", .12), ("okop_luk_90", .1),
                                  ("okop_rog_90", .5), ("okop_esik_6m", .35)) for i in (0, 1)]
# proste odcinki, które można zamienić na inne o tych samych złączach
_SWAP = {"mixed": (.55, {"okop_prosty_4m": {"okop_strzelecki_4m": 1},
                         "okop_prosty_8m": {"okop_strzelecki_8m": 1, "okop_prosty_8m_deski": 1, "okop_zygzak_8m": 1, "okop_trawers_8m": 1},
                         "okop_prosty_16m": {"okop_zygzak_16m": 1, "okop_trawers_16m": 1}}),
         "zigzag": (.85, {"okop_prosty_4m": {"okop_strzelecki_4m": 1}, "okop_prosty_8m": {"okop_zygzak_8m": 6, "okop_strzelecki_8m": 1},
                          "okop_prosty_16m": {"okop_zygzak_16m": 1}}),
         "traverse": (.85, {"okop_prosty_4m": {"okop_strzelecki_4m": 1}, "okop_prosty_8m": {"okop_trawers_8m": 6, "okop_strzelecki_8m": 1},
                            "okop_prosty_16m": {"okop_trawers_16m": 1}}),
         "straight": (0, {})}


@dataclass(frozen=True)
class Part:
    """Opis modułu z zestawu."""
    sockets: np.ndarray          # (n, 3): x, y, kierunek na zewnątrz w stopniach
    outline: np.ndarray
    under: np.ndarray            # (n, 3): x, y, wysokość, powyżej której teren by przebijał
    edge: np.ndarray             # brzeg nasypu, który ma przykryć ziemia
    ground: float = 0.0          # height of the ground level in the model

    @property
    def depth(self) -> float:
        """Jak daleko moduł sięga od pierwszego złącza."""
        x, y, k = self.sockets[0]
        return float(-((self.outline - (x, y)) @ _dir(k)).min())


@lru_cache(1)
def kit() -> dict[str, Part]:
    d, z = json.loads((DATA / "kit.json").read_text("utf-8")), np.load(DATA / "kit.npz")
    return {n: Part(np.array(e["sockets"], float), np.array(e["outline"], float), z[n + "/under"].astype(float),
                    z[n + "/edge"].astype(float)) for n, e in d.items()}


def _dir(deg) -> np.ndarray:
    a = np.radians(deg)
    return np.stack([np.cos(a), np.sin(a)], -1)


def _wrap(a):
    return (a + 180) % 360 - 180


def _basis(rot: float, G) -> np.ndarray:
    """Macierz obrotu modułu skierowanego na rot (stopnie od +X w stronę +Z) i leżącego na płaszczyźnie o spadku G."""
    c, s = _dir(rot)
    ex, up = np.array([c, G[0] * c + G[1] * s, s]), np.array([-G[0], 1, -G[1]])
    ex, up = ex / np.linalg.norm(ex), up / np.linalg.norm(up)
    return np.stack([ex, up, np.cross(ex, up)], 1)


@dataclass
class Piece:
    name: str
    R: np.ndarray
    pos: np.ndarray
    shape: Part | None = None    # for walls and dug floors, which are not modules of the kit

    @property
    def part(self) -> Part:
        return self.shape or kit()[self.name]

    @property
    def slope(self) -> np.ndarray:
        u = self.R[:, 1]
        return np.array([-u[0], -u[2]]) / u[1]

    def world(self, p) -> np.ndarray:
        """(x, y, wysokość) modułu -> (X, Y, Z) mapy."""
        p = np.atleast_2d(p)
        return p[:, [0, 2, 1]] @ self.R.T + self.pos

    def flat(self, p) -> np.ndarray:
        p = np.atleast_2d(p)
        return self.world(np.column_stack([p, np.zeros(len(p))]))[:, [0, 2]]

    @cached_property
    def outline(self) -> np.ndarray:
        return self.flat(self.part.outline)

    def plane(self, X, Z):
        g = self.slope
        return self.pos[1] + (X - self.pos[0]) * g[0] + (Z - self.pos[2]) * g[1]

    def socket(self, j: int) -> tuple[np.ndarray, float]:
        """Położenie złącza i kierunek na zewnątrz."""
        x, y, k = self.part.sockets[j]
        c, s = _dir(k)
        d = self.R @ (c, 0, s)
        return self.world((x, y, 0))[0], math.degrees(math.atan2(d[2], d[0]))

    def obj(self, winter=False) -> ob.Obj:
        y, p, r = ob.angles(self.R)
        x = self.pos - self.R[:, 1] * (self.shape.ground if self.shape else 0)
        return ob.Obj(self.name + WINTER * (winter and self.shape is None), 0, 0, 0).moved(x=x[0], y=x[1], z=x[2], yaw=y, pitch=p, roll=r)


def existing(objs, walls=False) -> dict[int, Piece]:
    """Okopy, które już stoją na mapie: {numer obiektu: moduł}. Z walls także pojedyncze ściany innych zestawów."""
    from . import trench_walls as W
    out = {}
    for i, o in enumerate(objs):
        n = o.name.lower().removesuffix(WINTER)
        if n in kit():
            out[i] = Piece(n, ob.rotation(o.yaw, o.pitch, o.roll), np.array(o.pos, float))
        elif walls and (b := W.base_name(o.name)):
            R, s = ob.rotation(o.yaw, o.pitch, o.roll), W.part(b, 1.0, own=b not in W._W, whole=b not in W._W and any(s.whole and b in s.own for s in W.SETS.values()))
            out[i] = Piece(n, R, np.array(o.pos, float) + R[:, 1] * s.ground, s)
    return out


@dataclass
class Options:
    style: str = "mixed"
    right: bool = False          # nieprzyjaciel po prawej stronie linii
    start: str = "okop_koniec_rampa"
    end: str = "okop_koniec"
    winter: bool = False
    shoulder: float = 4.0        # na tylu metrach teren wraca do dawnej wysokości
    tuck: float = 0.08           # jak wysoko ziemia zachodzi na brzeg nasypu
    seed: int = 1
    kit: str = "izmash"          # or a set of trench_walls
    version: str = ""
    width: float = 3.0           # these two only for walls
    depth: float = 1.15


@dataclass
class Plan:
    pieces: list[Piece] = field(default_factory=list)
    joiners: list[Piece] = field(default_factory=list)
    drop: set[int] = field(default_factory=set)      # istniejące moduły zamieniane na skrzyżowania
    notes: list[str] = field(default_factory=list)
    length: float = 0.0
    joined: bool = False

    def objects(self, winter=False) -> list[ob.Obj]:
        return [p.obj(winter) for p in self.pieces + self.joiners if p.name]


# ---------------------------------------------------------------- linia
def rounded(pts, smooth: int = 3) -> np.ndarray:
    """Chaikin: ręczna kreska robi się łagodna."""
    P = np.asarray(pts, float)
    P = P[np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 0.05]]
    for _ in range(smooth if len(P) > 2 else 0):
        a, b = P[:-1], P[1:]
        Q = np.stack([a * .75 + b * .25, a * .25 + b * .75], 1).reshape(-1, 2)
        P = np.vstack([P[:1], Q[1:-1], P[-1:]])
    return P


class Line:
    def __init__(self, pts, smooth: int = 3):
        P = rounded(pts, smooth)
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        self.L = float(s[-1])
        self.step = 0.25
        self.s = np.arange(0, self.L + 24, self.step)        # za końcem linia biegnie prosto dalej
        e = (P[-1] - P[-2]) / max(np.hypot(*(P[-1] - P[-2])), 1e-9)
        s, P = np.r_[s, self.L + 40], np.vstack([P, P[-1] + e * 40])
        self.P = np.column_stack([np.interp(self.s, s, P[:, k]) for k in (0, 1)])
        d = np.column_stack([np.interp(self.s + 1.5, s, P[:, k]) - np.interp(np.maximum(self.s - 1.5, 0), s, P[:, k]) for k in (0, 1)])
        self.dir = np.degrees(np.arctan2(d[:, 1], d[:, 0]))

    def index(self, t):
        return np.clip(np.rint(np.asarray(t) / self.step).astype(int), 0, len(self.s) - 1)

    def at(self, t):
        i = self.index(t)
        return self.P[i], self.dir[i]


def _search(L: Line, P, h: float, t0: float, t1: float, width: int = 70) -> list[tuple[str, int, int]]:
    """Ciąg modułów od złącza (P, kierunek h), który najlepiej trzyma się linii między t0 a t1."""
    K = kit()
    A = []
    for n, i, j, w in _BLOCKS:
        (x, y, k), (u, v, m) = K[n].sockets[i], K[n].sockets[j]
        r = 180 - k                                          # układ, w którym wchodzimy do modułu w stronę +x
        c, s = _dir(r)
        dx, dy = u - x, v - y
        A.append((dx * c - dy * s, dx * s + dy * c, _wrap(m + r), math.hypot(dx, dy), w))
    dx, dy, turn, size, fee = np.array(A).T
    straight = np.array(["prosty" in b[0] for b in _BLOCKS])
    kind = np.array([sorted({b[0] for b in _BLOCKS}).index(b[0]) for b in _BLOCKS])
    W = np.arange(int((2.2 * size.max() + 1) / L.step) + 1)
    cost, t, X, Y, head, last = (np.array([v], float) for v in (0, t0, P[0], P[1], h, -1))
    chain, best = [()], (np.inf, ())
    for _ in range(int(max(t1 - t0, 0) / 1.6) + 6):
        c, s = np.cos(np.radians(head)), np.sin(np.radians(head))
        qx, qy = X[:, None] + np.outer(c, dx) - np.outer(s, dy), Y[:, None] + np.outer(s, dx) + np.outer(c, dy)
        i0 = L.index(t)
        I = np.minimum(i0[:, None] + W, len(L.s) - 1)        # szukamy tylko kawałek dalej, więc linia może wracać obok siebie
        D = np.hypot(L.P[I, 0][:, None] - qx[..., None], L.P[I, 1][:, None] - qy[..., None])
        far = W * L.step
        D[:, (far < .35 * size[:, None]) | (far > 2.2 * size[:, None] + 1)] = np.inf
        m = D.argmin(-1)
        tt, e = t[:, None] + m * L.step, np.take_along_axis(D, m[..., None], -1)[..., 0]
        hh = head[:, None] + turn
        ek = np.abs(_wrap(hh - L.dir[L.index(tt + 1.2)]))
        kk = cost[:, None] + e * e * .9 + (ek / 22) ** 2 * .55 + fee + .35 * ((last[:, None] == kind) & ~straight)
        done = tt >= t1 - .9
        f = np.where(done, kk + np.abs(tt - t1) * .8, np.inf)
        k = np.unravel_index(f.argmin(), f.shape)
        if f[k] < best[0]:
            best = float(f[k]), chain[k[0]] + (k[1],)
        a, b = np.nonzero(~done)
        if not len(a):
            break
        o = np.argsort(kk[a, b] - (tt[a, b] - t0) * .12, kind="stable")
        a, b = a[o], b[o]
        key = np.column_stack([np.round(tt[a, b]), np.round(qx[a, b] * 2), np.round(qy[a, b] * 2), np.round(hh[a, b] / 5)])
        _, u = np.unique(key, axis=0, return_index=True)
        u = np.sort(u)[:width]
        a, b = a[u], b[u]
        chain = [chain[i] + (j,) for i, j in zip(a, b)]
        cost, t, X, Y, head, last = kk[a, b], tt[a, b], qx[a, b], qy[a, b], hh[a, b], kind[b]
        if cost.min() > best[0] + 3:
            break
    return [_BLOCKS[i][:3] for i in best[1]]


# ---------------------------------------------------------------- łączenie z istniejącymi
def _turned(p: Piece, name: str, x: float = 0.0, back=False) -> Piece:
    """Inny moduł w miejscu p, przesunięty wzdłuż niego i ewentualnie obrócony tyłem."""
    R = p.R * [-1, 1, -1] if back else p.R
    return Piece(name, R, p.pos + p.R[:, 0] * x)


def _attach(old: dict[int, Piece], p, toward):
    """Złącze istniejącego okopu przy punkcie p: (do usunięcia, nowe moduły, złącze, jego moduł) albo None."""
    p, toward = np.asarray(p, float), np.asarray(toward, float)
    ends = [(q.socket(j), i) for i, q in old.items() for j in range(len(q.part.sockets))]
    if not ends:
        return None
    S = np.array([e[0][0][[0, 2]] for e in ends])
    owner = np.array([e[1] for e in ends])
    near = np.hypot(*(S - p).T)
    for k in np.argsort(near):                               # wolny koniec: ciągniemy okop dalej
        if near[k] > REACH:
            break
        if not ((np.hypot(*(S - S[k]).T) < 0.8) & (owner != owner[k])).any():
            return set(), [], ends[k][0], old[int(owner[k])]
    best = None
    for i, q in old.items():
        n = q.name
        s = q.part.sockets
        if n == "okop_t":
            half = [0.0]
        elif len(s) == 2 and not s[0][1] and not s[1][1] and s[0][2] == 180 and s[1][2] == 0 and s[1][0] in (4, 8):
            half = [0.0] if s[1][0] == 4 else [-4.0, 4.0]
        else:
            continue
        for x in half:
            c = q.flat((x, 0))[0]
            d = float(np.hypot(*(c - p)))
            side = float((toward - c) @ q.R[[0, 2], 2])      # po której stronie okopu leży odnoga
            if d < 14 and abs((p - c) @ q.R[[0, 2], 2]) < REACH + 1 and (n != "okop_t" or side > 0) and (best is None or d < best[0]):
                best = d, i, q, x, side
    if best is None:
        return None
    _, i, q, x, side = best
    if q.name == "okop_t":
        new = Piece("okop_x", q.R, q.pos)
        return {i}, [new], new.socket(3), new
    new = _turned(q, "okop_t", x, side > 0)
    rest = [_turned(q, "okop_prosty_8m", -x)] if x else []
    return {i}, [new] + rest, new.socket(2), new


# ---------------------------------------------------------------- układanie
def _ground(lv: Level, old: dict[int, Piece]):
    """Wygładzona wysokość i spadek terenu w punkcie. Wykopane okopy liczą się tak, jakby ich nie było."""
    a = np.linspace(-9, 9, 9)
    ox, oz = (v.ravel() for v in np.meshgrid(a, a))
    w = np.exp(-(ox ** 2 + oz ** 2) / 60)
    w /= w.sum()
    C = np.array([q.pos[[0, 2]] for q in old.values()]).reshape(-1, 2)
    Q, size = list(old.values()), np.array([np.abs(q.part.outline).max() for q in old.values()])

    def f(p):
        X, Z = p[0] + ox, p[1] + oz
        h = np.asarray(lv.height_at(X, Z), float)
        for k in np.flatnonzero(np.hypot(*(C - p).T) < size * 1.5 + 12) if len(C) else ():
            q = Q[k]
            on = edit.polygon_distance(X, Z, q.outline) > -1.5
            h[on] = q.plane(X, Z)[on]
        return float(w @ h), np.array([(w * ox) @ h, (w * oz) @ h]) / float(w @ ox ** 2)
    return f


def _put(name: str, i: int, j: int | None, P, h: float, ground, prev: Piece | None = None) -> Piece:
    """Dokłada moduł złączem i do złącza (P, kierunek h) i pochyla go ze spadkiem terenu."""
    s = kit()[name].sockets
    rot = h + 180 - s[i][2]
    v = s[j][:2] - s[i][:2] if j is not None else -_dir(s[i][2]) * max(kit()[name].depth, 1)
    c, q = _dir(rot)
    v = np.array([v[0] * c - v[1] * q, v[0] * q + v[1] * c])
    size = float(np.hypot(*v))
    u, n = v / size, np.array([-v[1], v[0]]) / size
    g = float(np.clip((ground(P[[0, 2]] + v)[0] - P[1]) / size, -.45, .45))
    side = float(np.clip((ground(P[[0, 2]] + v / 2)[1] @ n) * .5, -.1, .1))      # w poprzek stoku tylko lekki przechył
    if prev is not None:                                     # przechył zmienia się powoli, bo inaczej na stykach są uskoki
        side = float(np.clip(prev.slope @ n * .75 + side * .25, -.18, .18))
    R = _basis(rot, u * g + n * side)
    P = P - R @ (s[i][0], 0, s[i][1])
    if prev is not None:                                     # na załamaniu szpara otwiera się u góry albo przy dnie: moduły lekko zachodzą
        d, turn = _dir(h), (prev.slope - u * g - n * side) @ _dir(h)
        P[[0, 2]] -= d * min(max(turn * .45, -turn * 1.6) + .01, .15)
    return Piece(name, R, P)


def _variety(chain, o: Options):
    """Zamienia część prostych na ciekawsze moduły i ustawia ich przód w stronę nieprzyjaciela."""
    chance, table = _SWAP[o.style]
    out, prev = [], ""
    for k, (n, i, j) in enumerate(chain):
        if n in table:
            rng = np.random.default_rng((o.seed, k))     # rysowanie dalej nie zmienia początku
            if rng.random() < chance:
                # trawers wystaje poza złącza, więc przy łuku jego dno weszłoby pod nasyp sąsiada
                calm = all("prosty" in c[0] for c in chain[max(k - 1, 0):k + 2])
                names = [m for m in table[n] if calm or "trawers" not in m] or [n]
                w = np.array([table[n].get(m, 1) * (.1 if m == prev else 1) for m in names], float)
                n = prev = str(rng.choice(names, p=w / w.sum()))
        if o.right and kit()[n].sockets[0][2] == 180 and kit()[n].sockets[1][2] == 0 and "esik" not in n:
            i, j = 1, 0
        out.append((n, i, j))
    return out


def plan(lv: Level, objs, pts, o: Options) -> Plan | None:
    """Układa okop wzdłuż linii. Nic nie zmienia na mapie."""
    if o.kit != "izmash":
        from . import trench_walls
        return trench_walls.plan(lv, objs, pts, o)
    pts = np.asarray(pts, float).reshape(-1, 2)
    if len(pts) < 2 or np.hypot(*np.diff(pts, axis=0).T).sum() < 6:
        return None
    box = pts.min(0) - 60, pts.max(0) + 60
    old = existing(objs)
    old = {i: q for i, q in old.items() if (q.pos[[0, 2]] > box[0]).all() and (q.pos[[0, 2]] < box[1]).all()}
    out, ground = Plan(), _ground(lv, old)
    start, end, right = o.start, o.end, o.right
    a, b = _attach(old, pts[0], pts[1]), _attach(old, pts[-1], pts[-2])
    if a is None and b is not None:                          # od istniejącego okopu zawsze zaczynamy
        pts, a, b, start, end, right = pts[::-1], b, None, end, start, not right
    if b is not None:
        out.notes.append("Only the start of the line was connected. Draw the other end separately from the other side")
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
        t = np.linspace(0, s[-1], max(int(s[-1]), 2))
        P = np.column_stack([np.interp(t, s, pts[:, k]) for k in (0, 1)])
        c = b[2][0][[0, 2]]
        keep = np.hypot(*(P - c).T) > 7
        last = np.flatnonzero(~keep)[0] if (~keep).any() else len(P)
        pts = P[:max(last, 2)]
    o = Options(**{**o.__dict__, "right": right, "start": start, "end": end})
    if a is not None:
        out.drop, new, (P, h), last = a
        out.pieces, out.joined = list(new), True
        go = P[[0, 2]] + _dir(h) * 3
        rest = [q for q in pts[1:] if np.hypot(*(q - P[[0, 2]])) > 6]
        L, t = Line([P[[0, 2]], go] + (rest or [go + _dir(h) * 3])), 0.0
    else:
        L, last = Line(pts), None
        t = min(kit()[start].depth if start else 0.0, L.L * .45)
        q, h = L.at(t)
        h, P = float(h), np.array([q[0], ground(q)[0], q[1]])
        if start:
            out.pieces.append(_put(start, 0, None, P, h + 180, ground))
            last = out.pieces[-1]
            P, h = last.socket(0)
    fixed = len(out.pieces)
    stop = max(L.L - (kit()[end].depth if end else 0.0), t + 2)
    chain = _variety(_search(L, P[[0, 2]], h, t, stop), o)
    for n, i, j in chain:
        q = _put(n, i, j, P, h, ground, last)
        last = q
        out.pieces.append(q)
        P, h = q.socket(j)
    if end:
        out.pieces.append(_put(end, 0, None, P, h, ground, last))
    out.length = L.L
    _finish(out, old, fixed)
    return out


def _finish(p: Plan, old, fixed: int) -> None:
    """Ramy na załamaniach spadku i ostrzeżenia."""
    Q = p.pieces
    for a, b in zip(Q[:-1], Q[1:]):
        if np.hypot(*(a.slope - b.slope)) > math.tan(math.radians(5)):
            S = [a.socket(j) for j in range(len(a.part.sockets))]
            T = [b.socket(j)[0] for j in range(len(b.part.sockets))]
            at, h = min(S, key=lambda s: min(np.linalg.norm(s[0] - t) for t in T))
            p.joiners.append(Piece(JOINER, _basis(h, (a.slope + b.slope) / 2), at))
    if (steep := [q for q in Q if np.hypot(*q.slope) > STEEP]):
        q = max(steep, key=lambda q: np.hypot(*q.slope))
        p.notes.append("Steep ({0:.0f}°): better run the trench across the slope".format(math.degrees(math.atan(np.hypot(*q.slope)))))
    stay = [q for i, q in old.items() if i not in p.drop]
    if any(edit.polygon_distance(*np.meshgrid(q.pos[0], q.pos[2]), k.outline).max() > 0.5
           or edit.polygon_distance(*np.meshgrid(k.pos[0], k.pos[2]), q.outline).max() > 0.5 for q in Q[fixed:] for k in stay):
        p.notes.append("The line crosses an existing trench. A junction is made only where a line starts or ends")


# ---------------------------------------------------------------- teren
def _cells(x, z, lv: Level):
    """Dla punktów: wierzchołki i wagi przy obu możliwych podziałach oczka na trójkąty."""
    u, v = np.clip((x + lv.half) / lv.scale, 0, lv.n - 1.001), np.clip((z + lv.half) / lv.scale, 0, lv.n - 1.001)
    c, r = u.astype(int), v.astype(int)
    f, g = u - c, v - r
    a, b, d, e = r * lv.n + c, r * lv.n + c + 1, (r + 1) * lv.n + c, (r + 1) * lv.n + c + 1
    k, m = f + g <= 1, f >= g
    I = np.concatenate([np.column_stack([np.where(k, a, e), b, d]), np.column_stack([a, e, np.where(m, b, d)])])
    W = np.concatenate([np.column_stack([np.abs(1 - f - g), np.where(k, f, 1 - g), np.where(k, g, 1 - f)]),
                        np.column_stack([1 - np.maximum(f, g), np.minimum(f, g), np.abs(f - g)])])
    return I, W


def _limits(pieces, lv: Level, tuck: float):
    """Ograniczenia terenu: (wierzchołki, wagi, wysokość) z góry i z dołu."""
    up, lo = [], []
    for q in pieces:
        p = q.part.under.copy()
        p[:, 2] -= np.where(p[:, 2] < -.2, .12, .05)
        up.append(q.world(p))
        p = q.part.edge.copy()
        p[:, 2] += min(tuck, .04)
        lo.append(q.world(p))
    out = []
    for P in (np.concatenate(up), np.concatenate(lo)):
        P = P[(np.abs(P[:, [0, 2]]) < lv.half).all(1)]
        I, W = _cells(P[:, 0], P[:, 2], lv)
        out.append((I, W, np.tile(P[:, 1], 2)))
    return out


def fit(st: edit.Stroke, pieces: list[Piece], others: list[Piece], o: Options):
    """Podciąga i obniża teren do modułów. Zwraca (zmieniony prostokąt, uwagi)."""
    lv, notes = st.lv, []
    B = np.concatenate([q.outline for q in pieces])
    pad = o.shoulder * 2 + 12
    ij = lambda v: np.clip(np.round((v + lv.half) / lv.scale).astype(int), 0, lv.n)
    (c0, r0), (c1, r1) = ij(B.min(0) - pad), ij(B.max(0) + pad) + 1
    c1, r1 = min(c1, lv.n), min(r1, lv.n)
    if c1 - c0 < 2 or r1 - r0 < 2:
        return None, notes
    shape = r1 - r0, c1 - c0
    X, Z = np.meshgrid(np.arange(c0, c1) * lv.scale - lv.half, np.arange(r0, r1) * lv.scale - lv.half)
    H = lv.height[r0:r1, c0:c1].astype(float)
    dist, mass, level, floor = (np.full(shape, v) for v in (np.inf, 0.0, 0.0, np.inf))

    def window(q, reach):
        a, b = q.outline.min(0) - reach, q.outline.max(0) + reach
        i0, i1 = np.searchsorted(X[0], [a[0], b[0]])
        j0, j1 = np.searchsorted(Z[:, 0], [a[1], b[1]])
        return np.s_[j0:j1, i0:i1]
    for q in pieces:
        w = window(q, pad)
        d = -edit.polygon_distance(X[w], Z[w], q.outline)
        k = 1 / (np.maximum(d, 0) + .3) ** 3
        dist[w] = np.minimum(dist[w], d)
        mass[w] += k
        level[w] += k * q.plane(X[w], Z[w])
    B = [q for q in others if (q.outline.max(0) > (X[0, 0], Z[0, 0])).all() and (q.outline.min(0) < (X[0, -1], Z[-1, 0])).all()]
    keep = np.ones(shape)                                    # sąsiednich okopów nie zasypujemy
    for q in B:
        w = window(q, 3)
        if keep[w].size:
            keep[w] = np.minimum(keep[w], np.clip(-edit.polygon_distance(X[w], Z[w], q.outline) / 2, 0, 1))
    want = level / np.maximum(mass, 1e-12) + o.tuck
    far = np.maximum(o.shoulder, 2 * np.abs(want - H))       # duża różnica dostaje dłuższą skarpę
    f = np.clip((dist - .75 * lv.scale) / far, 0, 1)
    f = np.where(mass > 0, (1 - f * f * (3 - 2 * f)) * keep, 0)
    # granice ruchu wierzchołków: na rzadkiej siatce dna i boków nie da się pogodzić i bez nich poprawki by narastały
    roof = np.where(mass > 0, np.maximum(H, want) + ROOF, H)
    H += (want - H) * f
    deep = np.where(mass > 0, H - DEEP, H)
    # odległość wierzchołków od dna okopu: blisko dna kopiemy chętnie, na bokach niechętnie
    B = [q for q in B if q.shape is None]                    # single walls stood on the map before: only don't touch the ground there
    for q in pieces + B:
        p = q.part.under[q.part.under[:, 2] < (-.9 if q.shape is None else -.3)]
        w = window(q, 1)
        if len(p) and floor[w].size:
            P = q.world(p)
            d = np.hypot(X[w].reshape(-1, 1) - P[:, 0], Z[w].reshape(-1, 1) - P[:, 2]).min(1).reshape(X[w].shape)
            floor[w] = np.minimum(floor[w], d)
    dig, rise = 1 / (1 + (floor / 1.2) ** 2) ** 2 + 1e-4, 1 - np.exp(-(floor / 1.5) ** 2) + .02
    (I, W, top), (J, V, bottom) = (_local(q, lv.n, r0, c0, shape) for q in _limits(pieces + B, lv, o.tuck))
    if any(q.shape is not None for q in pieces):             # vertices that hold the floor can't cover a bank too: they would grow spikes and pits
        free = ~((floor.ravel()[J] < 1.25 * lv.scale) & (V > .02)).any(1)
        J, V, bottom = J[free], V[free], bottom[free]
        deep = np.where(mass > 0, np.maximum(deep, np.minimum(H, want) - 1.2 - 1.2 * o.depth), deep)
    h, dig, rise, deep, roof = (a.ravel().copy() for a in (H, dig, rise, deep, roof))

    def moves(I, W, z, ease, sign):
        """O ile ruszyć wierzchołki, żeby poprawić punkty po złej stronie."""
        most = np.zeros(len(h))
        over = np.maximum(((W * h[I]).sum(1) - z) * sign, 0)
        i = np.flatnonzero(over > 1e-4)
        E = ease[I[i]]
        move = over[i, None] * W[i] * E / np.maximum((W[i] ** 2 * E).sum(1), 1e-9)[:, None]
        np.maximum.at(most, I[i], np.minimum(move, 5))
        return most

    for n in range(150):
        if n < 120:
            np.clip(h + .6 * moves(J, V, bottom, rise, -1), deep, roof, out=h)
        np.clip(h - (.6 if n < 120 else 1) * moves(I, W, top, dig, 1), deep, roof, out=h)
    if h.min() < 0:
        notes.append("The floor is below the lowest height of the map. Raise the terrain or change the height range")
    st.touch("height", r0, r1, c0, c1)
    lv.height[r0:r1, c0:c1] = np.maximum(h.reshape(shape), 0)
    lv.dirty.add("height")
    if lv.scale > 2:
        notes.append("The {0:g} m terrain grid is coarse, so the dug area may show beyond the bank".format(lv.scale))
    return (int(r0), int(r1), int(c0), int(c1)), notes


def _local(limit, n, r0, c0, shape):
    """Te same ograniczenia z numerami wierzchołków w wycinku mapy."""
    I, W, z = limit
    r, c = I // n - r0, I % n - c0
    on = ((r >= 0) & (r < shape[0]) & (c >= 0) & (c < shape[1])).all(1)
    return (r * shape[1] + c)[on], W[on], z[on]


def leaks(lv: Level, pieces: list[Piece]) -> tuple[float, float, float]:
    """Kontrola dopasowania: (o ile teren przebija moduły, o ile najbardziej odsłania bok, jaka część boków wystaje ponad 5 cm)."""
    out = []
    for sign, kind in ((1, "under"), (-1, "edge")):
        P = np.concatenate([q.world(getattr(q.part, kind)) for q in pieces])
        I, W = _cells(P[:, 0], P[:, 2], lv)
        out.append((sign * ((W * lv.height.ravel()[I]).sum(1) - np.tile(P[:, 1], 2))).reshape(2, -1).max(0))
    return float(max(out[0].max(), 0)), float(max(out[1].max(), 0)), float((out[1] > .05).mean())


# ---------------------------------------------------------------- ziemia i rośliny
def paint(st: edit.Stroke, pieces: list[Piece], layer=None, texture=None, seed=0) -> list:
    lv = st.lv
    B = np.concatenate([q.outline for q in pieces])
    n = lv.color.shape[0]
    lo = np.clip(((B.min(0) - 3 + lv.half) / lv.px).astype(int), 0, n)
    hi = np.clip(((B.max(0) + 3 + lv.half) / lv.px).astype(int) + 1, 0, n)
    if (hi - lo < 2).any():
        return []
    X, Z = np.meshgrid(*((np.arange(lo[k], hi[k]) + .5) * lv.px - lv.half for k in (0, 1)))
    d = np.full(X.shape, -9.0)
    for q in pieces:
        a, b = q.outline.min(0) - 3, q.outline.max(0) + 3
        i0, i1 = np.searchsorted(X[0], [a[0], b[0]])
        j0, j1 = np.searchsorted(Z[:, 0], [a[1], b[1]])
        w = np.s_[j0:j1, i0:i1]
        if X[w].size:
            d[w] = np.maximum(d[w], edit.polygon_distance(X[w], Z[w], q.outline))
    d += digging._noise(np.random.default_rng(seed), d.shape, max(int(1.2 / lv.px), 1)) * .5
    return digging._paint(st, int(lo[1]), int(lo[0]), np.clip((d + .3) / 1.2, 0, 1), layer, texture)


def clear_plants(st: edit.Stroke, pieces: list[Piece]) -> list:
    kinds = set()
    for q in pieces:
        c = q.outline.mean(0)
        for j in range(len(q.part.sockets)):
            kinds.update(growth.clear_line(st, [q.socket(j)[0][[0, 2]], c + (0, .01)], 5.0))
    return sorted(kinds)
