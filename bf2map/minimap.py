"""Minimapa: styl mapy topograficznej, siatka PR i zapis plików Hud/Minimap.

Obraz ma północ u góry i pokrywa dokładnie całą mapę. Siatka A-M / 1-13 jest w PR narysowana na samym obrazku:
kwadrat ma 150/2048 boku mapy, a pierwsza linia leży 51/2048 od lewej i od góry.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPolygonF

from . import dds, objects as ob, roads as rd
from .geo import _smooth
from .level import Backup, Level

FILES = {"Hud/Minimap/ingameMap.dds": 0, "Hud/Minimap/commanderMap.dds": 512, "Hud/Minimap/commanderMicromap.dds": 128}
PAPER, FOREST, FIELD, WATER = (243, 239, 224), (186, 212, 158), (248, 233, 184), (168, 205, 228)
EDGE, SHORE, BROWN = (120, 158, 98), (70, 122, 165), (176, 122, 74)


@dataclass(frozen=True)
class Style:
    size: int = 2048
    step: float = 0.0           # odstęp poziomnic w metrach, 0 = dobierz
    contours: bool = True
    heights: bool = True        # opisy poziomnic i szczyty
    forest: bool = True
    fields: bool = True
    roads: bool = True
    buildings: bool = True
    shade: float = 0.35         # siła cieniowania zboczy
    grid: bool = True


@dataclass
class Scene:
    """To, co ma trafić na mapę, w metrach mapy."""
    trees: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))      # x, z, promień korony
    fields: list[np.ndarray] = field(default_factory=list)                   # (n, 2) kępy każdego pola
    field_areas: list[float] = field(default_factory=list)                   # m² taken by one clump or plant, without it 27.8
    roads: list[tuple[str, np.ndarray, float]] = field(default_factory=list)   # rodzaj, oś (n, 2), szerokość
    houses: list[np.ndarray] = field(default_factory=list)                   # (4, 2)
    walls: list[np.ndarray] = field(default_factory=list)                    # (2, 2) płoty i mury
    bridges: list[np.ndarray] = field(default_factory=list)                  # (4, 2)
    rails: list[np.ndarray] = field(default_factory=list)                    # (2, 2)


# ---------------------------------------------------------------- zbieranie danych
def road_class(t: rd.Template) -> str | None:
    """main, road, dirt, path albo None dla plam, pasów i innych malunków na ziemi."""
    n = t.name.lower()
    if re.search(r"crater|explosion|stain|manhole|leaf_|line|arrow|crossing|matting|helipad|court|parking|skidmark|edge|trench|gasst", n):
        return None
    if re.search(r"runway|taxiway|airport", n):
        return "runway"
    if rd.surface_kind(t)[0] in ("dirt", "gravel", "sand"):
        return "path" if re.search(r"path|stig|track", n) or t.width < 4 else "dirt"
    return "main" if t.width >= 9 else "road"


_TREE = re.compile(r"vegitation|vegetation|/trees?|bush|hedge")
_NOT_HOUSE = re.compile(r"vehicle|wreck|prop|fence|wall|crate|sign|light|pole|rock|stone|cliff|effect|clutter|furniture|gate|"
                        r"barrier|sandbag|road|rail|track|pipe|cable|wire|tank_|car|grave|haybale|ambient|interior|decal|field|ladder")
_WALL = re.compile(r"fence|wall|hedge|barrier")


def _box(o: ob.Obj, b) -> np.ndarray:
    return ob.footprint(o, b)


def collect(lv: Level, lib: ob.Library | None, objs, trees: dict[str, np.ndarray], radius, crops, roads, templates, areas=()) -> Scene:
    """trees: jak z growth.Scatter.place, radius(nazwa): promień modelu, crops: lista tablic (n, 2+)."""
    s = Scene()
    pts = [np.column_stack([a[:, :2], np.full(len(a), min(max(radius(n) * 0.45, 0.6), 5.0))]) for n, a in trees.items()
           if len(a) and radius(n) > 1.8]
    H = lv.half * 1.02
    single = []
    for o in objs if lib else ():
        if max(abs(o.x), abs(o.z)) > H:
            continue
        k = o.name.lower()
        t, b = lib.templates.get(k), lib.bounds(k)
        if t is None or b is None:
            continue
        c = (t.category + "/" + k).lower()
        dx, dy, dz = b[1] - b[0]
        lo, hi = sorted((dx, dz))
        if _TREE.search(c):
            if dy > 3:
                single.append((o.x, o.z, min(max(hi * 0.42, 1.0), 6.0)))
        elif "bridge" in c and hi > 8:
            s.bridges.append(_box(o, b))
        elif re.search(r"rail|train_?track", c) and hi > 4 and lo < 9 and dy < 3 and not re.search(r"station|wagon|car|fence|signal", k):
            p = _box(o, b)
            s.rails.append(np.array([(p[0] + p[1]) / 2, (p[2] + p[3]) / 2]) if dz >= dx else np.array([(p[1] + p[2]) / 2, (p[3] + p[0]) / 2]))
        elif _WALL.search(c) and lo < 2.5 and hi > 2:
            p = _box(o, b)
            s.walls.append(np.array([(p[0] + p[1]) / 2, (p[2] + p[3]) / 2]) if dz >= dx else np.array([(p[1] + p[2]) / 2, (p[3] + p[0]) / 2]))
        elif lo > 3 and hi > 4 and dy > 2.2 and hi < 160 and not _NOT_HOUSE.search(c):
            s.houses.append(_box(o, b))
    if single:
        pts.append(np.array(single))
    if pts:
        s.trees = np.concatenate(pts)
        s.trees = s.trees[lv.height_at(s.trees[:, 0], s.trees[:, 1]) > lv.sea_level]
    s.fields = [np.asarray(a, float)[:, :2] for a in crops if len(a)]
    s.field_areas = [m for a, m in zip(crops, areas) if len(a)]
    for r in roads:
        t = templates.get(r.template.lower())
        k = road_class(t) if t and r.usable else None
        if k:
            s.roads.append((k, rd.curve(r.ctrl, 2.0)[0], t.width))
    return s


# ---------------------------------------------------------------- rastry
def _up(a: np.ndarray, size: int) -> np.ndarray:
    """Siatka wierzchołków (wiersz 0 = południe) -> obraz z północą u góry, próbkowany w środkach pikseli."""
    n = a.shape[0]
    q = (np.arange(size) + 0.5) / size * (n - 1)
    i = np.minimum(q.astype(int), n - 2)
    f = (q - i).astype(np.float32)
    a = a.astype(np.float32)
    r = a[i] * (1 - f)[:, None] + a[i + 1] * f[:, None]
    return (r[:, i] * (1 - f) + r[:, i + 1] * f)[::-1]


def _density(xz: np.ndarray, weight, half: float, n: int) -> np.ndarray:
    c = np.floor((xz + half) / (2 * half) * n).astype(int)
    ok = ((c >= 0) & (c < n)).all(1)
    w = np.broadcast_to(weight, len(xz))[ok]
    return np.bincount(c[ok, 1] * n + c[ok, 0], w, n * n).reshape(n, n)


def _cover(xz, area, half: float, blur: float) -> np.ndarray:
    """Jaka część ziemi jest zakryta, w komórkach 4 m, wygładzona na blur metrów."""
    n = max(int(round(2 * half / 4)), 8)
    cell = (2 * half / n) ** 2
    return _smooth((_density(xz, area, half, n) / cell).astype(np.float32), blur / (2 * half / n))


def _cells_up(a: np.ndarray, size: int) -> np.ndarray:
    n = a.shape[0]
    q = np.clip((np.arange(size) + 0.5) / size * n - 0.5, 0, n - 1)
    i = np.minimum(q.astype(int), n - 2)
    f = (q - i).astype(np.float32)
    r = a[i] * (1 - f)[:, None] + a[i + 1] * f[:, None]
    return (r[:, i] * (1 - f) + r[:, i + 1] * f)[::-1]


def _mix(img, color, a) -> None:
    img += (np.array(color, np.float32) - img) * a[..., None]


def _iso(v: np.ndarray, level: float, width: float) -> tuple[np.ndarray, np.ndarray]:
    """(wypełnienie, brzeg): wygładzony obszar v > level i linia o danej szerokości na jego granicy."""
    g = np.hypot(*np.gradient(v)) + 1e-6
    d = (v - level) / g
    return np.clip(d + 0.5, 0, 1), np.clip(width / 2 + 0.5 - np.abs(d), 0, 1) * (g > 1e-4)


def pick_step(lv: Level) -> float:
    span = float(np.percentile(lv.height, 99.5) - np.percentile(lv.height, 0.5))
    return next((s for s in (1, 2, 2.5, 5, 10, 20, 25, 50) if span / s <= 22), 100)


def contour_lines(h: np.ndarray, step: float, width: float) -> np.ndarray:
    """Pokrycie 0-1 liniami co step metrów. Płaski teren leżący równo na poziomnicy nie robi plamy."""
    q = (h + 0.004) / step
    f = np.floor(q).astype(np.int32)
    e = np.zeros(h.shape, bool)
    a, b = f[:, 1:] != f[:, :-1], f[1:] != f[:-1]
    e[:, 1:] |= a
    e[:, :-1] |= a
    e[1:] |= b
    e[:-1] |= b
    for _ in range(int(math.ceil(width / 2))):
        e[1:] |= e[:-1].copy()
        e[:-1] |= e[1:].copy()
        e[:, 1:] |= e[:, :-1].copy()
        e[:, :-1] |= e[:, 1:].copy()
    g = np.hypot(*np.gradient(q)) + 1e-6
    return np.where(e, np.clip(width / 2 + 0.5 - np.abs(q - np.round(q)) / g, 0, 1), 0).astype(np.float32)


# ---------------------------------------------------------------- mapa topograficzna
def topo(lv: Level, s: Scene, st: Style = Style()) -> np.ndarray:
    """Obraz (size, size, 3) uint8 w stylu mapy topograficznej."""
    N, k = st.size, st.size / lv.world                       # k: piksele na metr
    u = N / 1024                                             # grubość kreski rośnie razem z obrazem
    img = np.empty((N, N, 3), np.float32)
    img[:] = PAPER
    raw = _up(lv.height, N)
    h = _up(_smooth(lv.height.astype(np.float32), max(5.0 / lv.scale, 0.8)), N)
    a = field_cover(lv, s) if st.fields else None
    if a is not None:
        fill, edge = _iso(_cells_up(a, N), 0.45, 0.9 * u)
        _mix(img, FIELD, fill)
        _mix(img, (205, 180, 120), edge * 0.8)
    if st.forest and len(s.trees):
        a = _cells_up(_cover(s.trees[:, :2], np.pi * s.trees[:, 2] ** 2 * 1.6, lv.half, 10.0), N)
        fill, edge = _iso(a, 0.32, 1.0 * u)
        _mix(img, FOREST, fill)
        _mix(img, EDGE, edge * 0.8)
    if st.shade:
        gz, gx = np.gradient(h, 1 / k)
        n = np.stack([-gx, np.ones_like(gx), gz], -1)       # wiersze idą na południe
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        light = n @ (np.array([-0.5, 0.7, 0.5], np.float32) / np.linalg.norm([-0.5, 0.7, 0.5]))
        img *= np.clip(1 + (light - light.mean() if light.std() < 1e-6 else light - 0.7035) * st.shade * 1.6, 0.55, 1.12)[..., None]
    step = st.step or pick_step(lv)
    wet = np.clip((lv.sea_level - raw) * 4 + 0.5, 0, 1) if lv.sea_level > float(lv.height.min()) else None
    if st.contours:
        dry = 1 if wet is None else 1 - wet
        _mix(img, BROWN, contour_lines(h, step, 0.8 * u) * 0.62 * dry)
        _mix(img, BROWN, contour_lines(h, step * 5, 1.5 * u) * 0.9 * dry)
    if wet is not None:
        _mix(img, WATER, wet)
        g = np.hypot(*np.gradient(raw)) + 1e-6
        near = np.zeros(raw.shape, bool)
        w = raw < lv.sea_level
        near[:, 1:] |= w[:, 1:] != w[:, :-1]
        near[1:] |= w[1:] != w[:-1]
        _mix(img, SHORE, np.maximum(near * 0.55, np.clip(0.6 * u + 0.5 - np.abs(raw - lv.sea_level) / g, 0, 1) * (g > 0.02)))
    a = np.clip(img, 0, 255).astype(np.uint8)
    q = QImage(a.tobytes(), N, N, 3 * N, QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32)
    p = QPainter(q)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    P = lambda v: QPolygonF([QPointF((x + lv.half) * k, (lv.half - z) * k) for x, z in v])
    if st.forest and len(s.trees):                          # pojedyncze drzewa poza lasem
        d = _cover(s.trees[:, :2], np.pi * s.trees[:, 2] ** 2 * 1.6, lv.half, 10.0)
        c = np.clip(((s.trees[:, :2] + lv.half) / lv.world * len(d)).astype(int), 0, len(d) - 1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*EDGE))
        for x, z, r in s.trees[d[c[:, 1], c[:, 0]] < 0.32]:
            r = max(r * k * 0.55, 0.9 * u)
            p.drawEllipse(QPointF((x + lv.half) * k, (lv.half - z) * k), r, r)
    if st.roads:
        _roads(p, s, P, k, u)
    if st.buildings:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(110, 104, 98), 0.8 * u))
        for v in s.walls:
            p.drawPolyline(P(v))
        p.setPen(QPen(QColor(70, 70, 74), 0.7 * u, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
        p.setBrush(QColor(138, 138, 142))
        for v in s.houses:
            p.drawPolygon(P(v))
    if st.contours and st.heights:
        _heights(p, lv, h, step, k, u, wet)
    p.end()
    return to_array(q)


def field_cover(lv: Level, s: Scene) -> np.ndarray | None:
    """Pola: posadzone kępy i miejsca pomalowane detalem pola. Komórki 4 m, wiersz 0 = południe."""
    n = max(int(round(lv.world / 4)), 8)
    a = np.zeros((n, n), np.float32)
    if s.fields:
        areas = np.repeat(s.field_areas or [27.8] * len(s.fields), [len(q) for q in s.fields])
        a = np.maximum(a, np.minimum(_cover(np.concatenate(s.fields), areas, lv.half, 7.0), 1))
    own = [i for i, l in enumerate(lv.layers[:lv.weights.shape[-1]]) if re.search(r"field|plow|plough|crop|wheat", l.detail_name, re.I)]
    if own:
        c = lv.weights.shape[0]
        i = ((np.arange(n) + 0.5) / n * c).astype(int)
        w = sum(lv.weights[i[:, None], i, k].astype(np.float32) for k in own) / 255
        a = np.maximum(a, _smooth(np.minimum(w, 1), 1.2))
    return a if a.max() > 0.45 else None


def _roads(p: QPainter, s: Scene, P, k: float, u: float) -> None:
    def stroke(pts, color, width, style=Qt.SolidLine, cap=Qt.RoundCap, dash=None):
        n = QPen(QColor(*color), width, style, cap, Qt.RoundJoin)
        if dash:
            n.setDashPattern(dash)
        p.setPen(n)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.addPolygon(P(pts))
        p.drawPath(path)
    look = {"dirt": ((132, 104, 74), (255, 250, 236), 2.2), "road": ((92, 84, 76), (255, 236, 150), 3.0),
            "main": ((96, 60, 44), (240, 156, 92), 3.8), "runway": ((90, 90, 96), (206, 206, 210), 5.0)}
    for kind, pts, w in s.roads:
        if kind == "path":
            stroke(pts, (120, 88, 58), 1.1 * u, Qt.CustomDashLine, Qt.FlatCap, [4, 2.5])
    order = [x for q in ("runway", "dirt", "road", "main") for x in s.roads if x[0] == q]
    for casing in (True, False):
        for kind, pts, w in order:
            c, f, least = look[kind]
            w = max(w * k * 0.85, least * u)
            stroke(pts, c if casing else f, w + 1.3 * u if casing else w)
    for v in s.rails:
        stroke(v, (40, 40, 44), 1.7 * u, cap=Qt.FlatCap)
    if s.rails:                                             # podkłady co ok. 14 m
        for a, b in s.rails:
            d = b - a
            m, l = (a + b) / 2, max(float(np.hypot(*d)), 1e-6)
            t = np.array([-d[1], d[0]]) / l * 3.2 * u / k / 1.4
            stroke([m - t, m + t], (40, 40, 44), 1.0 * u, cap=Qt.FlatCap)
    for v in s.bridges:                                     # most: dwie kreski po bokach
        e = [v[1] - v[0], v[2] - v[1]]
        long = int(np.hypot(*e[1]) > np.hypot(*e[0]))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 246, 236))
        p.drawPolygon(P(v))
        for a, b in (((1, 2), (3, 0)) if long else ((0, 1), (2, 3))):
            stroke(v[[a, b]], (50, 46, 44), 1.5 * u, cap=Qt.FlatCap)


def _font(px: float, bold=False) -> QFont:
    f = QFont("Arial")
    f.setPixelSize(max(int(round(px)), 6))
    f.setBold(bold)
    return f


def _halo(p: QPainter, text: str, f: QFont, color, u: float, halo=(243, 239, 224, 220)) -> None:
    """Tekst wyśrodkowany w początku układu, z jasną obwódką."""
    m, path = QFontMetricsF(f), QPainterPath()
    path.addText(-m.horizontalAdvance(text) / 2, m.capHeight() / 2, f, text)
    p.strokePath(path, QPen(QColor(*halo), 2.6 * u, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, QBrush(QColor(*color)))


def peaks(h: np.ndarray, reach: int, least: float, limit: int = 12) -> list[tuple[int, int]]:
    """Szczyty: najwyższe punkty w promieniu reach pikseli, wyższe od otoczenia o co najmniej least."""
    s = max(reach // 8, 1)
    a = h[::s, ::s]
    r = max(reach // s, 2)
    out = []
    for i in np.argsort(a, axis=None)[::-1]:
        y, x = divmod(int(i), a.shape[1])
        if len(out) >= limit or a[y, x] < np.median(a):
            break
        if min(x, y, a.shape[1] - 1 - x, a.shape[0] - 1 - y) < 2 or any(math.hypot(y - b, x - c) < 1.6 * r for b, c in out):
            continue
        w = a[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1]
        ring = np.concatenate([w[0], w[-1], w[:, 0], w[:, -1]])      # brzeg płaskiego terenu to nie szczyt
        if a[y, x] >= w.max() and a[y, x] - np.median(ring) >= least:
            out.append((y, x))
    return [(y * s, x * s) for y, x in out]


def _heights(p: QPainter, lv: Level, h, step: float, k: float, u: float, wet) -> None:
    N, big = h.shape[0], step * 5
    taken = []
    f = _font(11 * u, True)
    for y, x in peaks(h, int(N / 14), step * 2):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 44, 32))
        r = 2.6 * u
        p.drawPolygon(QPolygonF([QPointF(x, y - r), QPointF(x + r, y + r), QPointF(x - r, y + r)]))
        p.save()
        p.translate(x, y - 9 * u)
        _halo(p, f"{h[y, x]:.0f}", f, (60, 44, 32), u)
        p.restore()
        taken.append((y, x))
    q = (h + 0.004) / big
    fl = np.floor(q)
    e = np.zeros(h.shape, bool)
    e[:, 1:] = fl[:, 1:] != fl[:, :-1]
    gy, gx = np.gradient(h)
    g = np.hypot(gx, gy) * k                                # nachylenie w metrach na metr
    e &= (g > 0.03) & (g < 0.9)
    if wet is not None:
        e &= wet < 0.5
    m = int(20 * u)
    e[:m] = e[-m:] = False
    e[:, :m] = e[:, -m:] = False
    ys, xs = np.nonzero(e)
    f = _font(8.5 * u)
    for i in np.random.default_rng(3).permutation(len(ys))[:4000]:
        y, x = int(ys[i]), int(xs[i])
        if len(taken) > 70:
            break
        if any(math.hypot(y - a, x - b) < N / 11 for a, b in taken):
            continue
        taken.append((y, x))
        a = math.degrees(math.atan2(gx[y, x], -gy[y, x]))   # wzdłuż poziomnicy
        a = (a + 90) % 180 - 90
        p.save()
        p.translate(x, y)
        p.rotate(a)
        _halo(p, f"{round(q[y, x]) * big:g}", f, (140, 88, 46), u)
        p.restore()


def to_array(q: QImage) -> np.ndarray:
    q = q.convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(q.constBits(), np.uint8).reshape(q.height(), q.bytesPerLine())[:, :q.width() * 3].reshape(
        q.height(), q.width(), 3).copy()


# ---------------------------------------------------------------- siatka PR
def cell_m(world: float) -> float:
    return world * 150 / 2048


def grid(rgb: np.ndarray, world: float) -> np.ndarray:
    """Dorysowuje siatkę PR: kwadraty A-M / 1-13, podział na 9 pól jak klawiatura numeryczna i podziałkę."""
    N = rgb.shape[0]
    q = QImage(rgb.tobytes(), N, N, 3 * N, QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32)
    p, s = QPainter(q), N / 2048
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setPen(Qt.NoPen)
    a0, d = 51 * s, 150 * s
    thick = max(round(2 * s), 1)
    for i in range(-1, 42):
        v, main = round(a0 + i * d / 3), i % 3 == 0
        if not 0 <= v < N:
            continue
        c = QColor(0, 0, 0, 135 if main else 55)
        p.fillRect(QRectF(v, 0, thick if main else max(thick - 1, 1), N), c)
        p.fillRect(QRectF(0, v, N, thick if main else max(thick - 1, 1)), c)
    lum = rgb.reshape(-1, 3).mean()
    ink, back = ((20, 20, 20, 255), (255, 255, 255, 170)) if lum > 75 else ((240, 240, 240, 255), (0, 0, 0, 170))

    def text(x, y, t, size):
        f, path = _font(size * s, True), QPainterPath()
        path.addText(x, y + QFontMetricsF(f).capHeight(), f, t)
        p.setRenderHint(QPainter.Antialiasing)
        p.strokePath(path, QPen(QColor(*back), 3 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(path, QColor(*ink))
        p.setRenderHint(QPainter.Antialiasing, False)
    for i in range(13):
        text(a0 + i * d + 6 * s, a0 + 7 * s, "A1" if i == 0 else chr(65 + i), 28)
        if i:
            text(a0 + 6 * s, a0 + i * d + 7 * s, str(i + 1), 28)
    for i in range(9):
        text(a0 + (i % 3) * d / 3 + 33 * s, a0 + (i // 3) * d / 3 + 31 * s, "789456123"[i], 20)
    x0, x1, y = a0 + 11 * d, a0 + 12 * d, N - 48 * s
    for g, c in ((2 * s, back), (0, ink)):
        for r in (QRectF(x0, y - 2 * s, x1 - x0, 5 * s), QRectF(x0 - 1 * s, y - 13 * s, 4 * s, 27 * s), QRectF(x1 - 1 * s, y - 13 * s, 4 * s, 27 * s)):
            p.fillRect(r.adjusted(-g, -g, g, g), QColor(*c))
    text(x1 + 10 * s, y - 11 * s, f"{cell_m(world):g}m", 28)
    p.end()
    return to_array(q)


# ---------------------------------------------------------------- zapis
def shrink(rgb: np.ndarray, n: int) -> np.ndarray:
    return rgb if rgb.shape[0] == n else np.asarray(Image.fromarray(rgb).resize((n, n), Image.LANCZOS))


def adjust(rgb: np.ndarray, bright: float = 1.0, contrast: float = 1.0) -> np.ndarray:
    a = rgb.astype(np.float32)
    return np.clip((a - a.mean()) * contrast + a.mean() * bright, 0, 255).astype(np.uint8)


def save(lv: Level, rgb: np.ndarray, plain: np.ndarray, bk: Backup) -> list[str]:
    """rgb: z siatką, do gry. plain: bez siatki, na małe obrazki i do BF2Editora."""
    out = []
    for f, n in FILES.items():
        dds.write_dxt1(bk.keep(lv.path / f), shrink(rgb if not n else plain, n or rgb.shape[0]))
        out.append(f)
    if (lv.path / "Editor/minimap.dds").exists():
        dds.write_dxt1(bk.keep(lv.path / "Editor/minimap.dds"), shrink(plain, 1024))
        out.append("Editor/minimap.dds")
    return out
