"""Drogi BF2: krzywe z edytora (Editor/Splines.con, Editor/Roads.con) i skompilowane siatki dla gry.

Zasady odczytane z map Project Reality:
- krzywa to Catmull-Rom przez punkty kontrolne; pierwszy i ostatni punkt tylko nadają kierunek końcom,
- szerokość wynika z szablonu drogi, a wierzchołki leżą dokładnie na trójkątach terenu,
- plik *_compiled.mesh: nagłówek, wierzchołki (pozycja, uv0, uv1, alfa), indeksy u16, lista fragmentów.
"""
from __future__ import annotations

import json
import re
import struct
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import edit
from .level import Backup, Level

HEIGHTS = "Editor/bf2pme_road_heights.json"
SPLINES, ROADS, COMPILED = "Editor/Splines.con", "Editor/Roads.con", "CompiledRoads.con"


# ---------------------------------------------------------------- szablony
@dataclass(frozen=True)
class Template:
    name: str
    width: float
    blend: float
    material: str
    tex: tuple[str, str]
    scale: tuple[tuple[float, float], tuple[float, float]]
    mirror: tuple[int, int]

    def uv_rate(self, layer: int) -> tuple[float, float]:
        """Przyrost (u, v) na jedną szerokość drogi."""
        sx, sy = self.scale[layer]
        return (2 if self.mirror[layer] else 1) / sx, sx / sy

    def u(self, f, layer: int):
        """Współrzędna tekstury w poprzek drogi, f: 0 = lewy brzeg, 1 = prawy.

        Lustrzana idzie 0 -> 1 -> 0, tak jak w siatkach z BF2Editora. Gra przycina u do 0..1, więc 0 -> 2 rozmazałoby pół drogi.
        """
        f = np.asarray(f, float)
        return (1 - np.abs(2 * f - 1) if self.mirror[layer] else f) / self.scale[layer][0]


def load_templates(objects: str | Path) -> dict[str, Template]:
    """Klucz: nazwa małymi literami."""
    out = {}
    for f in sorted(Path(objects, "roads", "splines").glob("*.con")):
        if f.stem.lower().endswith("_compiled"):
            continue
        t = f.read_bytes().decode("latin-1")
        one = lambda pat, d: (re.search(pat, t, re.I) or [0, d])[1]
        name, tex = one(r'SetName\s+"([^"]+)"', ""), re.findall(r'SetTextureFile\s+"([^"]*)"', t, re.I)
        sc = [(float(a) or 1.0, float(b) or 1.0) for a, b in re.findall(r"SetScale\s+([\d.]+)/([\d.]+)", t, re.I)]
        mi = [int(v) for v in re.findall(r"SetMirror\s+(\d)", t, re.I)]
        if name and tex and sc:
            two = lambda a, d: tuple((list(a) + [d, d])[:2])
            out[name.lower()] = Template(name, float(one(r"SetWidth\s+([\d.]+)", 5)),
                                         float(one(r"SetBlendFactor\s+([\d.]+)", 0.85)),
                                         one(r"SetMaterial\s+(\S+)", "Default"), two(tex, tex[0]),
                                         two(sc, (1.0, 1.0)), two(mi, 0))
    return out


def surface_kind(t: Template) -> tuple[str, ...]:
    """Materiały terenu pasujące do drogi. Szablony gruntowe w PR mają zwykle materiał Default, więc decyduje nazwa."""
    n, m = (t.name + " " + t.tex[0].replace("\\", "/").rsplit("/", 1)[-1]).lower(), t.material.lower()
    if m in ("dirt", "sand") or re.search(r"dirt(?!y)|path_|mud|sand(?!y_)|trench|tracks|wetland", n) and "tarmac" not in n:
        return ("sand", "dirt", "gravel") if m == "sand" else ("dirt", "gravel", "sand")
    if m == "gravel" or "gravel" in n:
        return "gravel", "dirt", "sand"
    if m == "rock" or "stone" in n:
        return "rock", "gravel", "tarmac"
    return "tarmac", "rock", "gravel"


def texture_file(mod: Path, tex: str, suffix: str = "") -> Path:
    """suffix: the custom texture suffix of the map, used where the texture has such a version."""
    f = Path(mod, tex.replace("\\", "/") + ("" if tex.lower().endswith(".dds") else ".dds"))
    v = f.with_name(f"{f.stem}_{suffix}.dds")
    return v if suffix and v.is_file() else f


# ---------------------------------------------------------------- droga
@dataclass
class Road:
    name: str
    template: str
    ctrl: tuple[tuple[float, float], ...]      # (x, z) razem z dwoma punktami kierunkowymi na końcach
    prio: int = 0
    fade: tuple[float, float] = (3.0, 3.0)     # metry zanikania na początku i końcu
    spline: int = 0                            # numer krzywej w plikach mapy, 0 = nowa
    high: tuple[float | None, ...] = ()        # heights set by hand for pts, None: on the ground. Until the terrain is fitted
    saved: "Road | None" = field(default=None, repr=False, compare=False)   # stan z pliku

    @property
    def pts(self) -> tuple[tuple[float, float], ...]:
        """Punkty, przez które droga naprawdę przechodzi."""
        return self.ctrl[1:-1]

    @property
    def usable(self) -> bool:
        return len(self.ctrl) >= 4

    @property
    def changed(self) -> bool:
        return self.saved is None or self != self.saved

    @property
    def raised(self) -> bool:
        """Waits for the terrain to be fitted to the heights of its points."""
        return any(h is not None for h in self.high)

    def with_high(self, i: int, h: float | None) -> "Road":
        q = list(self.high) or [None] * len(self.pts)
        q[i] = h
        return replace(self, high=tuple(q) if any(v is not None for v in q) else ())

    def copy(self) -> "Road":
        return replace(self)

    def with_pts(self, pts, high=None) -> "Road":
        """Kopia o nowych punktach. Punkty kierunkowe idą za końcami drogi. high: wysokości, gdy zmienia się liczba punktów."""
        P = [tuple(map(float, p)) for p in pts]
        old = self.pts
        head = self.ctrl[0] if old and P[:2] == list(old[:2]) else _lead(P[0], P[1])
        tail = self.ctrl[-1] if old and P[-2:] == list(old[-2:]) else _lead(P[-1], P[-2])
        high = tuple(self.high if high is None else high)
        return replace(self, ctrl=(head, *P, tail), high=high if len(high) == len(P) and any(h is not None for h in high) else ())


def _lead(end, prev, dist=2.0):
    d = np.subtract(end, prev)
    d = d / max(float(np.hypot(*d)), 1e-6) * dist
    return float(end[0] + d[0]), float(end[1] + d[1])


def new_road(name: str, template: str, pts, **kw) -> Road:
    if len(pts) < 2:
        raise ValueError("A road needs at least 2 points")
    return Road(name, template, ()).with_pts(pts) if not kw else replace(Road(name, template, ()).with_pts(pts), **kw)


def unique_name(roads: list[Road]) -> str:
    used, i = {r.name.lower() for r in roads}, 1
    while f"road_{i}" in used:
        i += 1
    return f"road_{i}"


def curve(ctrl, step: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
    """Gęsta linia środkowa: punkty (k, 2) i długość łuku (k,)."""
    return _curve(ctrl, step)[:2]


def _curve(ctrl, step: float):
    """curve() i numery wierszy, w których droga przechodzi przez swoje punkty."""
    C = np.asarray(ctrl, float)
    out = []
    for a, b, c, d in zip(C[:-3], C[1:-2], C[2:-1], C[3:]):
        t = np.arange(max(int(np.hypot(*(c - b)) / step), 2))
        t = (t / len(t))[:, None]
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    P = np.concatenate(out + [C[-2:-1]])
    keep = np.r_[True, np.hypot(*np.diff(P, axis=0).T) > 1e-6]
    at = np.maximum(np.cumsum(keep)[np.cumsum([0] + [len(q) for q in out])] - 1, 0)
    P = P[keep]
    return P, np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))], at


def ribbon(r: Road, t: Template, max_len: float = 8.0, max_turn: float = 3.0):
    """Przekroje drogi: lewy brzeg, prawy brzeg (k, 2), długość s i alfa (k,)."""
    P, s = curve(r.ctrl, 0.25)
    if len(P) < 2:
        return None
    T = np.gradient(P, axis=0)
    T /= np.maximum(np.hypot(*T.T), 1e-9)[:, None]
    ang = np.unwrap(np.arctan2(T[:, 0], T[:, 1]))
    pick, last = [0], 0
    lim = np.radians(max_turn)
    fades = np.array([r.fade[0], s[-1] - r.fade[1]])
    force = set(np.searchsorted(s, fades[(fades > 0.05) & (fades < s[-1] - 0.05)]).tolist())
    for i in range(1, len(P) - 1):
        if i in force or s[i + 1] - s[last] > max_len or abs(ang[i + 1] - ang[last]) > lim:
            pick.append(i)
            last = i
    pick = np.array(pick + [len(P) - 1])
    P, T, s = P[pick], T[pick], s[pick]
    n = np.stack([-T[:, 1], T[:, 0]], 1) * t.width / 2           # w lewo od kierunku jazdy
    alpha = np.ones(len(s))
    if r.fade[0] > 0:
        alpha = np.minimum(alpha, s / r.fade[0])
    if r.fade[1] > 0:
        alpha = np.minimum(alpha, (s[-1] - s) / r.fade[1])
    return P + n, P - n, s, np.clip(alpha, 0, 1)


def tight_turn(r: Road, t: Template) -> bool:
    """Czy któryś zakręt jest ciaśniejszy niż pół szerokości drogi (brzeg się zawija)."""
    P, s = curve(r.ctrl, 0.5)
    if len(P) < 5:
        return False
    d = np.gradient(P, s, axis=0)
    a = np.unwrap(np.arctan2(d[:, 0], d[:, 1]))
    return bool(np.abs(np.gradient(a, s))[1:-1].max() * t.width / 2 > 1)


def preview(r: Road, t: Template, lv: Level | None = None, smooth: float = 12.0) -> np.ndarray:
    """Trójkąty do podglądu 3D: x, z, u0, v0, u1, v1, alfa. Wysokość dokłada karta graficzna,
    a przy punktach ustawionych ręcznie jest w ósmej kolumnie."""
    rb = ribbon(r, t, 1.5) if r.usable else None
    if rb is None:
        return np.zeros((0, 7), np.float32)
    L, R, s, a = rb
    k = max(int(np.ceil(t.width / 1.5)), 2)
    k += k % 2                                                   # wierzchołki na osi, bo tam zawraca lustrzana tekstura
    f = np.linspace(0, 1, k + 1)
    xz = L[:, None] + (R - L)[:, None] * f[None, :, None]
    v0, v1 = t.uv_rate(0)[1], t.uv_rate(1)[1]
    U, S = np.broadcast_to(f, xz.shape[:2]), np.broadcast_to(s[:, None] / t.width, xz.shape[:2])
    A = np.broadcast_to(a[:, None], xz.shape[:2])
    V = np.concatenate([xz, np.stack([t.u(U, 0), S * v0, t.u(U, 1), S * v1, A], -1)], -1).astype(np.float32)
    if r.raised and lv is not None:
        P, along, at = _curve(r.ctrl, 1.0)
        y = np.interp(s, along, grade(lv, r, P, along, at, smooth))
        V = np.concatenate([V, np.broadcast_to(y[:, None, None], (*V.shape[:2], 1)).astype(np.float32)], -1)
    q = [V[:-1, :-1], V[1:, :-1], V[:-1, 1:], V[:-1, 1:], V[1:, :-1], V[1:, 1:]]
    return np.stack(q, 2).reshape(-1, V.shape[-1])


# ---------------------------------------------------------------- kompilacja
def _clip(P: np.ndarray, cnt: np.ndarray, d: np.ndarray):
    """Obcina naraz wiele wielokątów wypukłych (n, m, c) do d >= 0 (n, m)."""
    n, m, c = P.shape
    idx = np.arange(m)[None]
    valid = idx < cnt[:, None]
    nxt = np.where(idx + 1 < cnt[:, None], idx + 1, 0)
    row = np.arange(n)[:, None]
    d2, Q = d[row, nxt], P[row, nxt]
    inside = d >= 0
    cross = valid & (inside != (d2 >= 0))
    den = np.where(cross, d - d2, 1.0)
    X = P + (Q - P) * (d / den)[..., None]
    out = np.empty((n, 2 * m, c))
    out[:, 0::2], out[:, 1::2] = P, X
    keep = np.empty((n, 2 * m), bool)
    keep[:, 0::2], keep[:, 1::2] = valid & inside, cross
    new = keep.sum(1)
    order = np.argsort(~keep, axis=1, kind="stable")[:, :max(int(new.max(initial=0)), 1)]
    ok = new >= 3
    return out[row, order][ok], new[ok], ok


def _slice(P, cnt, f):
    """Tnie wielokąty prostymi f = liczba całkowita."""
    v = f(P)
    far = np.arange(P.shape[1])[None] >= cnt[:, None]
    lo = np.floor(np.where(far, np.inf, v).min(1) + 1e-9)
    hi = np.maximum(np.ceil(np.where(far, -np.inf, v).max(1) - 1e-9), lo + 1)
    k = (hi - lo).astype(int)
    src = np.repeat(np.arange(len(P)), k)
    band = lo[src] + np.arange(k.sum()) - np.repeat(np.cumsum(k) - k, k)
    P, cnt = P[src], cnt[src]
    P, cnt, ok = _clip(P, cnt, f(P) - band[:, None])
    band = band[ok]
    P, cnt, _ = _clip(P, cnt, band[:, None] + 1 - f(P))
    return P, cnt


def surface(lv: Level, x, z) -> np.ndarray:
    """Wysokość na trójkątach terenu, z przekątną jak w grze."""
    u = np.clip((np.asarray(x, float) + lv.half) / lv.scale, 0, lv.n - 1)
    v = np.clip((np.asarray(z, float) + lv.half) / lv.scale, 0, lv.n - 1)
    j, i = np.minimum(u.astype(int), lv.n - 2), np.minimum(v.astype(int), lv.n - 2)
    a, b, h = u - j, v - i, lv.height
    A, B, C, D = h[i, j], h[i, j + 1], h[i + 1, j], h[i + 1, j + 1]
    return np.where(a + b <= 1, A + a * (B - A) + b * (C - A), D + (1 - a) * (C - D) + (1 - b) * (B - D))


@dataclass
class Mesh:
    pos: np.ndarray             # środek (absoluteposition)
    verts: np.ndarray           # (n, 8): x, y, z względem środka, u0, v0, u1, v1, alfa
    index: np.ndarray           # (t, 3)
    clusters: np.ndarray        # (k, 2): początek i liczba indeksów
    prio: int = 0

    def dump(self) -> bytes:
        V = self.verts.astype("<f4")
        if len(V) > 65535:
            raise ValueError("The road is too long for one file. Split it in two.")
        p = V[:, :3].astype(float)
        w = p + self.pos
        o = struct.pack("<2H", 4, 1) + np.r_[self.pos, np.linalg.norm(p, axis=1).max(), w.min(0), w.max(0)].astype(
            "<f4").tobytes()
        o += struct.pack("<iI", self.prio, len(V)) + V.tobytes()
        I = self.index.astype("<u2").ravel()
        o += struct.pack("<I", len(I)) + I.tobytes() + struct.pack("<I", len(self.clusters))
        for a, k in self.clusters:
            q = w[I[a:a + k]]
            c = (q.min(0) + q.max(0)) / 2
            o += struct.pack("<2I4f", a, k, np.linalg.norm(q - c, axis=1).max(), *c)
        return o


def parse_mesh(b: bytes) -> Mesh:
    if struct.unpack_from("<2H", b) != (4, 1):
        raise ValueError("Unknown road mesh version")
    prio, n = struct.unpack_from("<iI", b, 44)
    V, o = np.frombuffer(b, "<f4", n * 8, 52).reshape(n, 8), 52 + n * 32
    ni, = struct.unpack_from("<I", b, o)
    I, o = np.frombuffer(b, "<u2", ni, o + 4).reshape(-1, 3), o + 4 + 2 * ni
    k, = struct.unpack_from("<I", b, o)
    if len(b) != o + 4 + 24 * k:
        raise ValueError("Damaged road mesh")
    c = np.array([struct.unpack_from("<2I", b, o + 4 + 24 * i) for i in range(k)]).reshape(-1, 2)
    return Mesh(np.frombuffer(b, "<f4", 3, 4).astype(float), V, I, c, prio)


def _turn(q: np.ndarray) -> np.ndarray:
    return ((q[:, 1, 1] - q[:, 0, 1]) * (q[:, 2, 0] - q[:, 0, 0])
            - (q[:, 1, 0] - q[:, 0, 0]) * (q[:, 2, 1] - q[:, 0, 1]))


def cut(lv: Level, P: np.ndarray, extra=()) -> np.ndarray:
    """Tnie trójkąty (n, 3, c) o kolumnach x, z, ... wzdłuż trójkątów terenu i krawędzi mapy."""
    cnt = np.full(len(P), 3)
    gx, gz = (lambda q: (q[..., 0] + lv.half) / lv.scale), (lambda q: (q[..., 1] + lv.half) / lv.scale)
    for f in (gx, lambda q: lv.n - 1 - gx(q), gz, lambda q: lv.n - 1 - gz(q)):
        if len(P):
            P, cnt, _ = _clip(P, cnt, f(P))     # droga kończy się na krawędzi mapy
    for f in (*extra, gx, gz, lambda q: gx(q) + gz(q)):
        if len(P):
            P, cnt = _slice(P, cnt, f)
    tri = [P[cnt > k + 1][:, [0, k, k + 1]] for k in range(1, P.shape[1] - 1)] if len(P) else []
    tri = np.concatenate(tri) if tri else np.zeros((0, 3, P.shape[-1]))
    return tri[_turn(tri) > 1e-5]


def weld(lv: Level, tri: np.ndarray, part: np.ndarray, uva, prio: int) -> Mesh | None:
    """Skleja wierzchołki (pierwsze 4 kolumny to klucz) i kładzie siatkę na terenie. uva: kolumny -> u0 v0 u1 v1 alfa."""
    order = np.argsort(part, kind="stable")
    tri, part = tri[order], part[order]
    flat = tri.reshape(-1, tri.shape[-1])
    _, first, inv = np.unique(np.round(flat[:, :4] * 500).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    I = inv.reshape(-1, 3)
    good = (I[:, 0] != I[:, 1]) & (I[:, 1] != I[:, 2]) & (I[:, 0] != I[:, 2])
    I, part, V = I[good], part[good], flat[first]
    if not len(I):
        return None
    W = np.column_stack([V[:, 0], surface(lv, V[:, 0], V[:, 1]), V[:, 1]])
    pos = W.mean(0)
    start = np.r_[0, np.flatnonzero(np.diff(part)) + 1, len(part)] * 3
    return Mesh(pos, np.column_stack([W - pos, uva(V)]), I, np.column_stack([start[:-1], np.diff(start)]), prio)


def compile_mesh(lv: Level, r: Road, t: Template, chunk: float = 20.0, holes=()) -> Mesh | None:
    """Siatka drogi pocięta wzdłuż trójkątów terenu, więc nigdzie nie wisi ani nie tonie.

    holes: wielokąty skrzyżowań. Trójkąty leżące w nich w całości odpadają, bo przykrywa je skrzyżowanie.
    """
    rb = ribbon(r, t) if r.usable else None
    if rb is None:
        return None
    L, R, s, a = rb
    row = lambda p, f: np.column_stack([p, np.full(len(s), f), s, a])       # x, z, poprzecznie, wzdłuż, alfa
    A, B = row(L, 0.0), row(R, 1.0)
    P = np.concatenate([np.stack([A[:-1], A[1:], B[:-1]], 1), np.stack([B[:-1], A[1:], B[1:]], 1)])
    P = P[_turn(P) > 1e-6]                      # zawinięte trójkąty w za ciasnych zakrętach odpadają
    tri = cut(lv, P, (lambda q: q[..., 2] - 0.5,) if any(t.mirror) else ())
    for h in holes:
        if len(tri):
            tri = tri[~(edit.polygon_distance(tri[..., 0], tri[..., 1], h) > 0.02).all(1)]
    if not len(tri):
        return None
    v0, v1 = t.uv_rate(0)[1], t.uv_rate(1)[1]

    def uva(V):
        q = V[:, 3] / t.width
        return np.column_stack([t.u(V[:, 2], 0), q * v0, t.u(V[:, 2], 1), q * v1, V[:, 4]])
    return weld(lv, tri, np.minimum((tri[..., 3].mean(1) / chunk).astype(int), 10 ** 6), uva, r.prio)


# ---------------------------------------------------------------- teren i podłoże pod drogą
def _along(P, s, reach, n, step, half, off):
    """Dla punktów siatki w zasięgu drogi: odległość od osi i położenie wzdłuż niej."""
    lo = np.clip(np.floor((P.min(0) - reach + half) / step - off).astype(int), 0, n)
    hi = np.clip(np.ceil((P.max(0) + reach + half) / step - off).astype(int) + 1, 0, n)
    if (hi <= lo).any():
        return None
    c0, r0, c1, r1 = lo[0], lo[1], hi[0], hi[1]
    D, S = np.full((r1 - r0, c1 - c0), np.inf, np.float32), np.zeros((r1 - r0, c1 - c0), np.float32)
    ax = lambda k: (np.arange(k) + off) * step - half
    X, Z = ax(n)[c0:c1], ax(n)[r0:r1]
    for a, b, sa, sb in zip(P[:-1], P[1:], s[:-1], s[1:]):
        i0, i1 = np.searchsorted(X, [min(a[0], b[0]) - reach, max(a[0], b[0]) + reach])
        j0, j1 = np.searchsorted(Z, [min(a[1], b[1]) - reach, max(a[1], b[1]) + reach])
        if i0 == i1 or j0 == j1:
            continue
        d, x, z = b - a, X[None, i0:i1], Z[j0:j1, None]
        t = np.clip(((x - a[0]) * d[0] + (z - a[1]) * d[1]) / max(d @ d, 1e-9), 0, 1)
        e = np.hypot(x - a[0] - t * d[0], z - a[1] - t * d[1])
        box = np.s_[j0:j1, i0:i1]
        m = e < D[box]
        D[box][m], S[box][m] = e[m], (sa + t * (sb - sa))[m]
    return int(r0), int(r1), int(c0), int(c1), D, S


def profile(lv: Level, P, s, smooth: float) -> np.ndarray:
    """Wygładzona wysokość wzdłuż drogi. Końce zostają na swoim poziomie."""
    h = surface(lv, P[:, 0], P[:, 1])
    if smooth <= 0 or s[-1] < 1:
        return h
    q = np.linspace(0, s[-1], max(int(s[-1]), 2) + 1)
    y = np.interp(q, s, h)
    line = np.interp(q, [0, s[-1]], [y[0], y[-1]])
    y = y - line
    k = max(int(3 * smooth), 1)
    g = np.exp(-0.5 * (np.arange(-k, k + 1) / smooth) ** 2)
    while len(y) - 1 < k:                        # krótka droga: odbicie powtarzane tyle razy, ile trzeba
        k = len(y) - 1
        g = np.exp(-0.5 * (np.arange(-k, k + 1) / smooth) ** 2)
    pad = np.r_[-y[k:0:-1], y, -y[-2:-k - 2:-1]]
    return np.interp(s, q, np.convolve(pad, g / g.sum(), "valid") + line)


def grade(lv: Level, r: Road, P, s, at, smooth: float) -> np.ndarray:
    """Height along the road that the terrain is fitted to. at: rows of P with the points of the road.

    Between two points set by hand the road runs evenly, elsewhere it follows the smoothed terrain."""
    base = profile(lv, P, s, smooth)
    if not r.raised:
        return base
    S, G = s[at], base[at]
    H = np.array([g if h is None else h for h, g in zip(r.high, G)])
    d = np.diff(H) / np.maximum(np.diff(S), 1e-6)
    m = np.r_[d[0], [2 * a * b / (a + b) if a * b > 0 else 0.0 for a, b in zip(d[:-1], d[1:])], d[-1]]    # no humps between points
    y = base.copy()
    for i in range(len(at) - 1):
        q = np.s_[at[i]:at[i + 1] + 1]
        w = max(S[i + 1] - S[i], 1e-6)
        t = (s[q] - S[i]) / w
        a = t * t * (3 - 2 * t)
        if r.high[i] is not None and r.high[i + 1] is not None:
            y[q] = H[i] + (H[i + 1] - H[i]) * a + w * (m[i] * t * (1 - t) ** 2 - m[i + 1] * t * t * (1 - t))
        else:
            y[q] = base[q] + (H[i] - G[i]) * (1 - a) + (H[i + 1] - G[i + 1]) * a
    return y


def conform(st: edit.Stroke, r: Road, t: Template, shoulder: float = 4.0, smooth: float = 12.0,
            lock: np.ndarray | None = None):
    """Wyrównuje teren w poprzek drogi, wygładza wzdłuż i łagodzi pobocza.

    lock: wierzchołki zajęte przez ważniejsze drogi. Nie są ruszane, a ta droga dochodzi do ich poziomu.
    """
    lv = st.lv
    P, s, at = _curve(r.ctrl, 1.0)
    core = t.width / 2 + lv.scale * 0.75          # wierzchołki tuż za brzegiem też muszą być równe
    w = _along(P, s, core + shoulder, lv.n, lv.scale, lv.half, 0.0)
    if w is None:
        return None
    r0, r1, c0, c1, D, S = w
    prof = grade(lv, r, P, s, at, smooth)
    if lock is not None:
        g = np.clip(np.rint((P + lv.half) / lv.scale).astype(int), 0, lv.n - 1)
        near = lock[g[:, 1], g[:, 0]]
        if near.any():
            d = np.clip(np.abs(s[:, None] - s[near][None]).min(1) / 12, 0, 1)
            prof += (surface(lv, P[:, 0], P[:, 1]) - prof) * (1 - d * d * (3 - 2 * d))
    target = np.interp(S, s, prof).astype(np.float32)
    k = np.clip((core + shoulder - D) / max(shoulder, 1e-3), 0, 1)
    k = k * k * (3 - 2 * k)
    if lock is not None:
        k[lock[r0:r1, c0:c1]] = 0
        lock[r0:r1, c0:c1] |= D <= core
    st.touch("height", r0, r1, c0, c1)
    h = lv.height[r0:r1, c0:c1]
    h += (target - h) * k
    np.maximum(h, 0, out=h)
    lv.dirty.add("height")
    return r0, r1, c0, c1


def paint_under(st: edit.Stroke, r: Road, t: Template, layer=None, texture=None, margin: float = 1.0,
                feather: float = 1.5) -> list[tuple[int, int, int, int]]:
    """Maluje detal i kolor pod drogą. Zwraca zmienione prostokąty."""
    lv = st.lv
    P, s = curve(r.ctrl, 1.0)
    n, half = lv.color.shape[0], t.width / 2 + margin
    w = _along(P, s, half + feather, n, lv.px, lv.half, 0.5)
    if w is None:
        return []
    r0, r1, c0, c1, D, _ = w
    a = np.clip((half - D) / feather + 0.5, 0, 1)
    out, b = [], 256
    for i in range(0, r1 - r0, b):
        for j in range(0, c1 - c0, b):
            q = a[i:i + b, j:j + b]
            if q.any():
                box = r0 + i, r0 + i + q.shape[0], c0 + j, c0 + j + q.shape[1]
                edit.apply_alpha(st, *box, q, layer, texture)
                out.append(box)
    return out


# ---------------------------------------------------------------- wskazywanie
def without(r: Road, i: int) -> Road:
    """The road without one of its points. The last two stay."""
    if len(r.pts) < 3 or not 0 <= i < len(r.pts):
        return r
    return r.with_pts(r.pts[:i] + r.pts[i + 1:], r.high[:i] + r.high[i + 1:])


def thin(r: Road, tol: float = 0.4) -> Road:
    """Takes away the points the road can do without: it moves by at most tol metres. Points with a height of their own stay."""
    if not r.usable:
        return r
    P, s, at = _curve(r.ctrl, 0.5)
    where, now = list(np.asarray(at)[:len(r.pts)]), r

    def moves(q: Road, i: int) -> float:                # how far the road goes from where it was, near the point taken away
        C = np.array(without(q, i).ctrl)
        a, b = max(i - 2, 0), min(i + 2, len(C) - 3)    # the pieces of the curve that change
        new = _curve(C[a:b + 3], 0.5)[0]
        first, last = where[max(i - 3, 0)], where[min(i + 3, len(where) - 1)]
        old = P[first:last + 1]
        d = np.hypot(new[:, None, 0] - old[None, :, 0], new[:, None, 1] - old[None, :, 1])
        return float(max(d.min(1).max(), d[:, where[i] - first].min()))

    while len(now.pts) > 2:
        cost = [(moves(now, i), i) for i in range(1, len(now.pts) - 1) if not now.high or now.high[i] is None]
        gone = []
        for c, i in sorted(cost):                       # far enough apart, so that they do not add up
            if c <= tol and all(abs(i - j) > 3 for j in gone):
                gone.append(i)
        if not gone:
            break
        for i in sorted(gone, reverse=True):
            now = without(now, i)
            del where[i]
    return now


def nearest(r: Road, x: float, z: float) -> tuple[float, tuple[float, float], int]:
    """Odległość od osi drogi, najbliższy punkt osi i odcinek (numer punktu przed nim)."""
    if not r.usable:
        return float("inf"), (x, z), 0
    P, s = curve(r.ctrl, 1.0)
    i = int(np.hypot(P[:, 0] - x, P[:, 1] - z).argmin())
    best = (float("inf"), (x, z))
    for a, b in ((i - 1, i), (i, i + 1)):
        if 0 <= a and b < len(P):
            d = P[b] - P[a]
            t = np.clip(((x - P[a, 0]) * d[0] + (z - P[a, 1]) * d[1]) / max(d @ d, 1e-9), 0, 1)
            q = P[a] + t * d
            best = min(best, (float(np.hypot(q[0] - x, q[1] - z)), (float(q[0]), float(q[1]))))
    at = [int(np.hypot(P[:, 0] - p[0], P[:, 1] - p[1]).argmin()) for p in r.pts]
    seg = max(k for k in range(len(at) - 1) if at[k] <= i or k == 0)
    return best[0], best[1], seg


def snap(roads: list[Road], x: float, z: float, reach: float = 6.0, skip: Road | None = None):
    """Przyciąga punkt do końca albo osi innej drogi."""
    ends = [p for r in roads if r is not skip and r.usable for p in (r.pts[0], r.pts[-1])]
    if ends:
        d = [np.hypot(p[0] - x, p[1] - z) for p in ends]
        if min(d) <= reach:
            return ends[int(np.argmin(d))]
    near = [nearest(r, x, z) for r in roads if r is not skip and r.usable and _near_box(r, x, z, reach)]
    near = [q for q in near if q[0] <= reach]
    return min(near)[1] if near else (x, z)


def _near_box(r: Road, x, z, m) -> bool:
    P = np.asarray(r.ctrl)
    e = m + 0.3 * float(np.ptp(P, axis=0).max())     # krzywa może wyjść poza swoje punkty
    return bool((P.min(0) - e <= (x, z)).all() and (P.max(0) + e >= (x, z)).all())


# ---------------------------------------------------------------- pliki mapy
def _text(f: Path) -> str:
    return f.read_bytes().decode("latin-1").replace("\r\n", "\n") if f.exists() else ""


def _write(bk: Backup, f: Path, text: str) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    crlf = not f.exists() or b"\r\n" in f.read_bytes()
    bk.keep(f).write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("latin-1"))


def _blocks(text: str, start: str) -> list[str]:
    """Dzieli plik na bloki zaczynające się od wzorca. Element 0 to wszystko przed pierwszym blokiem."""
    return re.split(rf"(?im)^(?={start})", text)


_REM = r"rem \*\* \["
_SPLINE_ID = re.compile(r"SplineManager\.SetId\s+(\d+)", re.I)
_ROAD_ID = re.compile(r'Road\.CreateInstance\s+"([^"]+)"\s+(\d+)\s+"([^"]+)"', re.I)
_MESH_ID = re.compile(r"[\\/]([^\\/\s]+)_compiled\.mesh", re.I)


def load_state(lv: Level) -> list[Road]:
    """Wczytuje drogi z plików BF2Editora."""
    spl = {}
    try:
        heights = dict(json.loads((lv.path / HEIGHTS).read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        heights = {}
    for b in _blocks(_text(lv.path / SPLINES), _REM):
        m = _SPLINE_ID.search(b)
        if m:
            spl[int(m[1])] = tuple((float(x), float(z)) for x, z in re.findall(
                r"AddControlPoint\s+(-?[\d.eE+-]+)/-?[\d.eE+-]+/(-?[\d.eE+-]+)", b, re.I))
    out = []
    for b in _blocks(_text(lv.path / ROADS), _REM):
        m = _ROAD_ID.search(b)
        if not m:
            continue
        fade = [float(v[1]) if (v := re.search(rf"FadeDistAt{k}Left\s+[\d.]+/([\d.]+)", b, re.I)) else 0.0
                for k in ("Start", "End")]
        p = re.search(r"Road\.Prio\s+(-?\d+)", b, re.I)
        r = Road(m[1], m[3], spl.get(int(m[2]), ()), int(p[1]) if p else 0, tuple(fade), int(m[2]))
        h = heights.get(r.name)
        if h and len(h) == len(r.pts):
            r.high = tuple(None if v is None else float(v) for v in h)
        r.saved = r.copy()
        out.append(r)
    return out


def _spline_text(lv: Level, r: Road) -> str:
    C = np.asarray(r.ctrl)
    y = surface(lv, C[:, 0], C[:, 1])
    if r.raised:
        y[1:-1] = [g if h is None else h for h, g in zip(r.high, y[1:-1])]
    pts = "".join(f"SplineManager.AddControlPoint {x:.6g}/{h:.6g}/{z:.6g}\n" for (x, z), h in zip(C, y))
    return (f"rem ** [Spline] - {r.spline} **\nSplineManager.CreateInstance\nSplineManager.SetId {r.spline}\n"
            f"SplineManager.SetControlPointSnapModes 1\nSplineManager.setLineWidth 0.3\n"
            f"SplineManager.setStepSize 1\n{pts}SplineManager.End\n\n")


def _road_text(r: Road, old: str | None) -> str:
    fade = "".join(f"Road.FadeDistAt{k}{s} 0/{v:g}\n" for k, v in zip(("Start", "End"), r.fade)
                   for s in ("Left", "Right"))
    if old:
        old = _ROAD_ID.sub(lambda m: f'Road.CreateInstance "{r.name}" {r.spline} "{r.template}"', old, 1)
        old = re.sub(r"(?i)Road\.Prio\s+-?\d+", f"Road.Prio {r.prio}", old)
        if r.saved is None or r.fade != r.saved.fade:
            old = re.sub(r"(?im)^Road\.FadeDistAt.*\n?", "", old).rstrip() + "\n" + fade + "\n"
        return old
    return (f'rem ** [Road] - {r.name}**\nRoad.CreateInstance "{r.name}" {r.spline} "{r.template}" {int(time.time())}\n'
            f"Road.SetTextureScaleOffset 0/0\nRoad.SetPersistance 0.2\nRoad.SetRange -0.15/0.15\nRoad.SetOctaves 0\n"
            f"Road.Prio {r.prio}\n{fade}\n")


def _merge(blocks: list[str], ident, new: dict[str, str | None]) -> str:
    """Podmienia bloki o podanych kluczach, usuwa te z wartością None, a nowe dopisuje na końcu."""
    left, out = dict(new), [blocks[0]]
    for b in blocks[1:]:
        k = ident(b)
        b = left.pop(k) if k in left else b
        out.append(b or "")
    if any(left.values()) and "".join(out).strip() and not "".join(out).endswith("\n\n"):
        out.append("\n" if "".join(out).endswith("\n") else "\n\n")
    return "".join(out + [b for b in left.values() if b])


def touched(lv: Level, roads: list[Road], before: np.ndarray, templates: dict[str, Template]) -> set[str]:
    """Drogi, pod którymi zmienił się teren (ich siatki trzeba dopasować na nowo)."""
    if before.shape != lv.height.shape:
        return {r.name for r in roads}
    i, j = np.nonzero(np.abs(before - lv.height) > 1e-3)
    if not len(i):
        return set()
    mask = np.zeros(before.shape, bool)
    mask[i, j] = True
    out = set()
    for r in roads:
        t = templates.get(r.template.lower())
        if t is None or not r.usable:
            continue
        P, _ = curve(r.ctrl, lv.scale)
        g = np.rint((P + lv.half) / lv.scale).astype(int)
        m = int(np.ceil(t.width / 2 / lv.scale)) + 1
        g = g[((g >= -m) & (g < lv.n + m)).all(1)]
        if any(mask[max(b - m, 0):b + m + 1, max(a - m, 0):a + m + 1].any() for a, b in g):
            out.add(r.name)
    return out


def relink(roads: list[Road], disk: dict[str, Road]) -> None:
    """Po cofnięciach obiekty mogą pamiętać stary stan plików. Ustawia go według ostatniego zapisu."""
    for r in roads:
        r.saved = disk.get(r.name)
        r.spline = r.saved.spline if r.saved else 0


def smeared(lv: Level, roads: list[Road], templates: dict[str, Template]) -> set[str]:
    """Drogi zapisane przez wersje do 1.0.1, w których lustrzana tekstura miała u od 0 do 2. Trzeba je zapisać od nowa."""
    out = set()
    for r in roads:
        t, f = templates.get(r.template.lower()), lv.path / "Roads" / f"{r.name}_compiled.mesh"
        if t and t.mirror[0] and r.usable and f.exists():
            try:
                u = parse_mesh(f.read_bytes()).verts[:, 3] * t.scale[0][0]
            except (OSError, ValueError, struct.error):
                continue
            if (u > 1.05).mean() > 0.25 and (u > 1.999).mean() > 0.05:      # w siatkach BF2Editora to najwyżej pojedyncze strzępy
                out.add(r.name)
    return out


def export(lv: Level, roads: list[Road], templates: dict[str, Template], bk: Backup,
           redrape: set[str] = frozenset(), removed: set[str] = frozenset(), holes: dict | None = None) -> dict:
    """Zapisuje zmienione drogi: krzywe dla BF2Editora i siatki dla gry. Reszta plików zostaje bez zmian."""
    p = lv.path
    S, R = _blocks(_text(p / SPLINES), _REM), _blocks(_text(p / ROADS), _REM)
    C = _blocks(_text(p / COMPILED), r"object\.create\s")
    sid = lambda b: (_SPLINE_ID.search(b) or [0, None])[1]
    rid = lambda b: m[1].lower() if (m := _ROAD_ID.search(b)) else None
    cid = lambda b: m[1].lower() if (m := _MESH_ID.search(b)) else None
    oldroad = {rid(b): b for b in R[1:]}
    used = {int(v) for b in S[1:] if (v := sid(b))} | {r.spline for r in roads}
    share = {}
    for r in roads:
        share[r.spline] = share.get(r.spline, 0) + 1
    newS, newR, newC = {}, {}, {}
    res = {"count": 0, "skipped": [], "bytes": 0}
    todo = [r for r in roads if r.changed or r.name in redrape]
    meshes = {}
    for r in todo:                                  # najpierw cała kompilacja, żeby błąd niczego nie zapisał
        t = templates.get(r.template.lower())
        m = compile_mesh(lv, r, t, holes=(holes or {}).get(r.name, ())) if t else None
        if m is None:
            res["skipped"].append(r.name)
        else:
            meshes[r.name] = m.dump(), m
    for r in todo:
        if r.changed:
            if r.spline == 0 or (share[r.spline] > 1 and r.saved and r.ctrl != r.saved.ctrl):
                share[r.spline] -= 1                # krzywa wspólna z inną drogą: ta dostaje własną
                r.spline = max(used, default=0) + 1
                used.add(r.spline)
                share[r.spline] = 1
            newS[str(r.spline)] = _spline_text(lv, r)
            newR[r.name.lower()] = _road_text(r, oldroad.get(r.name.lower()))
        if r.name in meshes:
            data, m = meshes[r.name]
            f = p / "Roads" / f"{r.name}_compiled.mesh"
            f.parent.mkdir(exist_ok=True)
            bk.keep(f).write_bytes(data)
            res["count"] += 1
            res["bytes"] += len(data)
            t = templates[r.template.lower()]
            newC[r.name.lower()] = (f"object.create {t.name}\nobject.geometry.loadMesh Levels\\{lv.name}\\Roads\\"
                                    f"{r.name}_compiled.mesh\nobject.absoluteposition "
                                    + "/".join(f"{v:.6g}" for v in m.pos) + "\n\n")
    names = {r.name.lower() for r in roads}
    gone = {n.lower() for n in removed} - names
    for n in gone:
        newR[n] = newC[n] = None
        m = _ROAD_ID.search(oldroad.get(n, ""))
        if m and int(m[2]) not in share:
            newS[m[2]] = None
        f = p / "Roads" / f"{n}_compiled.mesh"
        if f.exists():
            bk.keep(f)                              # kopia zostaje w kopie_zapasowe
            f.unlink()
    for f, blocks, ident, new in ((SPLINES, S, sid, newS), (ROADS, R, rid, newR), (COMPILED, C, cid, newC)):
        if new:
            _write(bk, p / f, _merge(blocks, ident, new))
    high = {r.name: list(r.high) for r in roads if r.raised}
    if high or (p / HEIGHTS).exists():
        (p / HEIGHTS).parent.mkdir(parents=True, exist_ok=True)
        bk.keep(p / HEIGHTS).write_text(json.dumps(high), "utf-8")
    init = _text(p / "Init.con")
    if newC and init and not re.search(r"(?im)^\s*run\s+/?CompiledRoads\.con", init):
        m = re.search(r"(?im)^else\s*$.*?^run\s+Terrain\.con[^\n]*\n", init, re.S)
        at = m.end() if m else len(init)
        _write(bk, p / "Init.con", init[:at] + "run CompiledRoads.con\n" + init[at:])
    for r in todo:
        r.saved = r.copy()
    return res
