"""Trawa 3D do podglądu: siatki i tekstury undergrowth oraz rozstawienie kęp wokół kamery.

Gra losuje kępy sama, więc miejsca są przybliżone. Przyjmuję, że Density to liczba kęp na metr kwadratowy
(plik .cfg tego nie opisuje). Siatki .obj i tekstury daje BF2Editor, a brakujące biorę z plików mapy.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import numpy as np

from . import dds
from .growth import Growth, grid
from .level import Level

SUB = "bf2editor/Content/Terrain/Undergrowth"
TILE = 64.0                                     # co tyle metrów powtarza się losowy wzór kęp
FULL = 80.0                                     # metry: dalej rysuję co drugą kępę
MOST = 160_000                                  # tyle kęp naraz; gęstszą trawę rysuję w mniejszym promieniu


def _num(s, default: float) -> float:
    m = re.match(r"\s*(-?\d+\.?\d*|-?\.\d+)", s or "")
    return float(m[1]) if m else default


def head(g: Growth, key: str, default: float) -> float:
    m = re.search(rf"(?im)^\s*{key}\s+(\S+)", g.head)
    return _num(m[1], default) if m else default


def set_head(g: Growth, key: str, value: str) -> None:
    rx = re.compile(rf"(?im)^(\s*{key}\s+)\S+")
    g.head = rx.sub(lambda m: m[1] + value, g.head, count=1) if rx.search(g.head) else g.head.rstrip("\n") + f"\n{key} {value}\n"


def read_obj(text: str, fans: bool = True) -> np.ndarray:
    """(n, 5) po trójkątach: pozycja i uv z v liczonym od góry obrazka."""
    v, t, out = [], [], []
    for l in text.splitlines():
        p = l.split()
        if not p:
            continue
        if p[0] == "v":
            v.append([float(x) for x in p[1:4]])
        elif p[0] == "vt":
            t.append([float(x) for x in p[1:3]])
        elif p[0] == "f":
            q = []
            for c in p[1:]:
                a = c.split("/")
                i, k = int(a[0]), int(a[1]) if len(a) > 1 and a[1] else 0
                q.append((i - 1 if i > 0 else i, k - 1 if k > 0 else k if k else None))
            for j in range(1, len(q) - 1 if fans else 2):          # BF2Editor bierze z każdej ścianki tylko trzy pierwsze rogi
                out += [q[0], q[j], q[j + 1]]
    rows = [[*v[i], *((t[k][0], 1 - t[k][1]) if k is not None and t else (0.0, 0.0))] for i, k in out]
    return np.array(rows, np.float32).reshape(-1, 5)


def cross(w: float, h: float) -> np.ndarray:
    """Dwie skrzyżowane płaszczyzny (CrossSize)."""
    q = [(-w / 2, 0, 0, 1), (w / 2, 0, 1, 1), (w / 2, h, 1, 0), (-w / 2, 0, 0, 1), (w / 2, h, 1, 0), (-w / 2, h, 0, 0)]
    return np.array([[a, y, 0, u, v] for a, y, u, v in q] + [[0, y, a, u, v] for a, y, u, v in q], np.float32)


class Grass:
    def __init__(self, game: Path):
        d = Path(game) / SUB
        self.files = {f.name.lower(): f for f in d.iterdir()} if d.exists() else {}
        self.tiles: dict = {}
        self.set_level(None)

    def set_level(self, lv: Level | None) -> None:
        self.meshes, self.images, self.atlas, self.dat, self._sheets = {}, {}, {}, b"", {}
        if lv is None:
            return
        f = lv.path / "UndergrowthAtlas.tai"
        if f.exists():
            for m in re.finditer(r"(?m)^\s*([^#\t\n][^\t\n]*?\.dds)\s+(\S.*?\.dds)\s*,([^\n]+)", f.read_text("latin-1")):
                q = [_num(x, 0) for x in m[3].split(",")]
                if len(q) >= 5:
                    self.atlas[Path(m[1].replace("\\", "/")).stem.lower()] = (Path(m[2].replace("\\", "/")).name, *q[1:5])
        f = lv.path / "Undergrowth.dat"
        if f.exists():
            self.dat = f.read_bytes()
        self.path = lv.path

    def bind(self, lv: Level, growths: dict) -> "Bound":
        return Bound(self, lv, growths)

    # ---- zasoby
    def _compiled(self, mesh: str, tex: str) -> np.ndarray | None:
        """Siatka z Undergrowth.dat: 24 bajty na wierzchołek, uv w układzie atlasu."""
        m = re.search(re.escape(struct.pack("<I", len(mesh))) + re.escape(mesh.encode("latin-1"))
                      + re.escape(struct.pack("<I", len(tex))) + re.escape(tex.encode("latin-1")), self.dat, re.I | re.S)
        if not m or tex.lower() not in self.atlas:
            return None
        _, x, y, w, h = self.atlas[tex.lower()]
        try:
            p = m.end() + 41                            # bajt znacznika i 10 liczb z definicji typu
            n = struct.unpack_from("<I", self.dat, p)[0]
            if not 0 < n < 20000:
                return None
            a = np.frombuffer(self.dat, np.dtype([("p", "<f4", 3), ("uv", "<i2", 2), ("rest", "V8")]), n, p + 4)
            p += 4 + 24 * n
            k = struct.unpack_from("<I", self.dat, p)[0]
            idx = np.frombuffer(self.dat, "<u2", k, p + 4)
        except (struct.error, ValueError):
            return None
        if k % 3 or not k or idx.max() >= n or not np.isfinite(a["p"]).all():
            return None
        uv = (a["uv"] / 32767.0 - (x, y)) / (max(w, 1e-6), max(h, 1e-6))
        return np.concatenate([a["p"], uv], 1).astype(np.float32)[idx]

    def mesh(self, d: dict[str, str]) -> np.ndarray:
        name, tex, size = d.get("Mesh", ""), d.get("Texture", ""), d.get("CrossSize", "1 1")
        key = (name.lower(), tex.lower(), size)
        if key not in self.meshes:
            v, f = None, self.files.get(name.lower() + ".obj") if name else None
            if f:
                try:
                    v = read_obj(f.read_text("latin-1"))
                except (OSError, ValueError, IndexError):
                    v = None
            if (v is None or not len(v)) and name:
                v = self._compiled(name, tex)
            if v is None or not len(v):
                q = [_num(x, 1.0) for x in size.split()] or [1.0]
                v = cross(q[0], q[-1])
            self.meshes[key] = v
        return self.meshes[key]

    def image(self, name: str) -> np.ndarray:
        k = name.lower()
        if k not in self.images:
            img = None
            try:
                if k in self.atlas:                       # to samo, co wczyta gra
                    file, x, y, w, h = self.atlas[k]
                    if file not in self._sheets:
                        self._sheets[file] = dds.read(self.path / file)
                    a = self._sheets[file]
                    H, W = a.shape[:2]
                    img = a[round(y * H):round((y + h) * H), round(x * W):round((x + w) * W)]
            except (OSError, ValueError):
                img = None
            if (img is None or not img.size) and k + ".dds" in self.files:
                try:
                    img = dds.read(self.files[k + ".dds"])
                except (OSError, ValueError):
                    img = None
            if img is None or not img.size:
                img = np.full((4, 4, 4), (120, 120, 120, 255), np.uint8)
            while max(img.shape[:2]) > 512:
                img = img[::2, ::2]
            self.images[k] = np.ascontiguousarray(img)
        return self.images[k]

    # ---- rozstawienie
    def _tile(self, mat: int, i: int, dens: float) -> np.ndarray:
        """Losowe kępy na kwadracie TILE: x, z, obrót, liczba losowa."""
        key = mat, i, round(dens, 4)
        if key not in self.tiles:
            r = np.random.default_rng([77, mat, i])
            n = r.poisson(min(max(dens, 0), 12) * TILE * TILE)
            self.tiles[key] = np.column_stack([r.uniform(0, TILE, (n, 2)), r.uniform(0, 360, n), r.uniform(0, 1, n)]).astype(np.float32)
        return self.tiles[key]

    def place(self, lv: Level, g: Growth, eye, most: int = MOST) -> tuple[float, list]:
        """(promień, [(typ, (n, 7): x, z, obrót, skala, kolor z terenu, wysokość, kołysanie)])."""
        a = lv.under
        R = min(head(g, "ViewDistance", 100.0), 200.0)
        up = float(eye[1]) - float(lv.height_at(eye[0], eye[2]))
        if a is None or up > R:
            return R, []
        n, step = grid(a, lv)
        lo, hi = np.floor((np.array([eye[0], eye[2]]) - R) / TILE).astype(int), np.floor((np.array([eye[0], eye[2]]) + R) / TILE).astype(int)
        tiles = np.stack(np.meshgrid(np.arange(lo[0], hi[0] + 1), np.arange(lo[1], hi[1] + 1)), -1).reshape(-1, 2) * TILE
        c0, c1 = (np.clip(np.round((np.array([eye[0], eye[2]]) + s * (R + step) + lv.half) / step).astype(int), 0, n) for s in (-1, 1))
        here = set(np.unique(a[c0[1]:c1[1] + 1, c0[0]:c1[0] + 1]).tolist())
        out = []
        for m in g.mats:
            if m.id not in here or not m.id:
                continue
            for i, (_, d) in enumerate(m.types):
                T = self._tile(m.id, i, _num(d.get("Density"), 0.0))
                if not len(T):
                    continue
                xz = (T[None, :, :2] + tiles[:, None].astype(np.float32)).reshape(-1, 2)
                D = np.hypot(xz[:, 0] - eye[0], xz[:, 1] - eye[2])
                k = np.flatnonzero(D < R)
                k = k[np.abs(xz[k]).max(1) < lv.half] if len(k) else k
                q = np.clip(np.round((xz[k] + lv.half) / step).astype(int), 0, n - 1)
                k = k[a[q[:, 1], q[:, 0]] == m.id]
                # daleko i tak widać tylko barwę, więc co druga kępa wystarczy; bliskie najpierw, bo zasłaniają dalsze
                k = k[(D[k] < FULL) | (T[k % len(T), 3] < 0.5)]
                if not len(k):
                    continue
                k = k[np.argsort(D[k])]
                t = T[k % len(T)]
                s = [_num(x, 1.0) for x in d.get("RandomSizeScale", "1 1").split()] or [1.0]
                scale = s[0] + (s[-1] - s[0]) * (t[:, 3] * 7.0 % 1.0)      # rozmiar nie może zależeć od przerzedzania
                row = np.column_stack([xz[k], t[:, 2], scale, np.full(len(k), np.clip(_num(d.get("TerrainColorScale"), 1.0), 0, 1)),
                                       np.full(len(k), _num(m.height, 0.0)), np.full(len(k), _num(d.get("TypeSwayScale"), 0.0))]).astype(np.float32)
                out.append((d, row, D[k]))
        total = sum(len(r) for _, r, _ in out)
        if total > most:
            R = float(np.partition(np.concatenate([q for *_, q in out]), most)[most])
            out = [(d, r[q < R], q) for d, r, q in out]
        return R, [(d, r) for d, r, _ in out if len(r)]


class Bound:
    """Trawa jednej mapy w postaci, jakiej chce View3D.set_grass()."""

    def __init__(self, grass: Grass, lv: Level, growths: dict):
        self.grass, self.lv, self.growths = grass, lv, growths
        self.mesh, self.image = grass.mesh, grass.image

    @property
    def sway(self) -> float:
        g = self.growths.get("under")
        return head(g, "SwayScale", 0.0) if g else 0.0

    def place(self, eye):
        g = self.growths.get("under")
        return self.grass.place(self.lv, g, eye) if g else (0.0, [])
