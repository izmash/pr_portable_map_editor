"""Trawa 3D do podglądu: siatki i tekstury undergrowth oraz rozstawienie kęp wokół kamery.

The game cuts the map into small squares (terrain patch / PatchSubdivide) and puts k x k clumps of every plant in each,
where k is the side of the square times the root of Density, rounded down. Variation then moves each clump by up to that
part of the spacing. The random numbers start from the number of the square, so the preview can repeat them.
The .obj meshes and textures come from BF2Editor, missing ones from the files of the map.
"""
from __future__ import annotations

import re
import struct
from collections import Counter
from pathlib import Path

import numpy as np

from . import dds
from .growth import Growth, grid
from .level import Level

SUB = "bf2editor/Content/Terrain/Undergrowth"
PRIME, STEP = 2 ** 31 - 1, 24112 * 26143        # the random generator of the game
FULL = 80.0                                     # metry: dalej rysuję co drugą kępę
MOST = 160_000                                  # tyle kęp naraz; gęstszą trawę rysuję w mniejszym promieniu


def _num(s, default: float) -> float:
    m = re.match(r"\s*(-?\d+\.?\d*|-?\.\d+)", s or "")
    return float(m[1]) if m else default


def head(g: Growth, key: str, default: float) -> float:
    m = re.search(rf"(?im)^\s*{key}\s+(\S+)", g.head)
    return _num(m[1], default) if m else default


def squares(lv: Level, g: Growth) -> tuple[int, float]:
    """(squares along the map, side of a square in metres). Every square gets its own grass."""
    n = max(getattr(lv, "tiles", 0) or round((lv.n - 1) / 128), 1) * max(int(head(g, "PatchSubdivide", 15.0)), 1)
    return n, lv.world / n


def density(d: dict[str, str], side: float, even: bool = False) -> float:
    """Clumps per square metre given to the game, which allows 0.01 to 10.

    even: the nearest value that gives the number set by the user. The game rounds clumps per side down, so a plant
    with 1.9 per side gets 1 clump instead of 3.6, and one below 1 never appears."""
    v = min(max(_num(d.get("Density"), 1.0), .01), 10.0)
    if not even:
        return v
    x = side * v ** .5
    k = int(x)
    if not k or (k + 1) ** 2 - x * x < x * x - k * k:
        k += 1
    return min(max((k + .02) ** 2 / side ** 2, .01), 10.0)


_POW = np.ones(1, np.uint64)


def _powers(n: int) -> np.ndarray:
    """STEP to the power 1, 2, … n modulo PRIME."""
    global _POW
    while len(_POW) <= n:                       # doubling: the second half is the first one times its last power
        last = int(_POW[-1]) * STEP % PRIME
        _POW = np.concatenate([_POW, _POW * np.uint64(last) % np.uint64(PRIME)])
    return _POW[1:n + 1]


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


def pairs(mats) -> dict[str, Counter]:
    """How often sets of plants use each texture with each grid, names in small letters."""
    out: dict[str, Counter] = {}
    for m in mats:
        for _, d in m.types:
            if d.get("Mesh") and d.get("Texture"):
                out.setdefault(d["Mesh"].lower(), Counter())[d["Texture"].lower()] += 1
    return out


class Grass:
    def __init__(self, game: Path):
        d = Path(game) / SUB
        self.files = {f.name.lower(): f for f in d.iterdir()} if d.exists() else {}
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

    def _names(self, ending: str) -> list[str]:
        """Names as in BF2Editor. A name that ends with a space cannot be written in Undergrowth.cfg."""
        s = (f.stem for n, f in self.files.items() if n.endswith(ending))
        return sorted((n for n in s if n == n.strip()), key=str.lower)

    def grids(self) -> list[str]:
        return self._names(".obj")

    def textures(self) -> list[str]:
        """Textures that can be compiled: the ones of BF2Editor and those in the atlas of the map."""
        have = self._names(".dds")
        low = {n.lower() for n in have}
        return sorted(have + [n for n in self.atlas if n not in low], key=str.lower)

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

    # ---- placement
    def place(self, lv: Level, g: Growth, eye, most: int = MOST) -> tuple[float, list]:
        """(radius, [(type, (n, 7): x, z, rotation, scale, colour from terrain, height, sway)]), clumps where the game puts them."""
        a = lv.under
        R = min(head(g, "ViewDistance", 100.0), 200.0)
        up = float(eye[1]) - float(lv.height_at(eye[0], eye[2]))
        if a is None or up > R:
            return R, []
        n, step = grid(a, lv)
        N, S = squares(lv, g)
        c = (np.array([eye[0], eye[2]]) + lv.half) / S
        lo, hi = np.clip(np.floor(c - R / S), 0, N).astype(int), np.clip(np.floor(c + R / S) + 1, 0, N).astype(int)
        PX, PZ = (v.ravel() for v in np.meshgrid(np.arange(lo[0], hi[0]), np.arange(lo[1], hi[1])))
        near = np.hypot(*(np.maximum(np.abs((np.stack([PX, PZ]) + .5) * S - lv.half - np.array([[eye[0]], [eye[2]]])) - S / 2, 0))) < R
        groups: dict = {}                                       # squares with the same sets draw the same number of times
        for px, pz in zip(PX[near].tolist(), PZ[near].tolist()):
            i, j = int(px * S / step), int(pz * S / step)
            i1, j1 = int(np.ceil((px + 1) * S / step)), int(np.ceil((pz + 1) * S / step))
            have = np.flatnonzero(np.bincount(a[j:max(j1, j + 1), i:max(i1, i + 1)].ravel(), minlength=1))
            groups.setdefault(tuple(have.tolist()), []).append((px, pz))
        got: dict = {}
        for have, P in groups.items():
            P = np.array(P)
            seed = (P[:, 1] * N + P[:, 0]).astype(np.uint64)[:, None]
            x0, z0, at = (P[:, :1] - N // 2) * S, (P[:, 1:] - N // 2) * S, 0
            for mi, m in enumerate(g.mats):
                if m.id not in have or not m.id:
                    continue
                for ti, (_, d) in enumerate(m.types):
                    dens, var = density(d, S, getattr(lv, "even", False)), float(np.clip(_num(d.get("Variation"), 1.0), -1, 1))
                    k = int(S * dens ** .5)
                    if not k:
                        continue
                    r = (seed * _powers(at + k * k)[at:] % PRIME).astype(np.int64)
                    at += k * k
                    bx, bz = r & 255, r >> 8 & 255
                    if var < 0:
                        x, z = x0 + bx * S / 256, z0 + bz * S / 256
                    else:
                        i = np.arange(k * k)
                        x = x0 + i % k / k * S + (bx / 128 - 1) * var / dens ** .5
                        z = z0 + i // k / k * S + (bz / 128 - 1) * var / dens ** .5
                        x += S * ((x < x0).astype(int) - (x > x0 + S))
                        z += S * ((z < z0).astype(int) - (z > z0 + S))
                    x, z, r = x.ravel(), z.ravel(), r.ravel()
                    i, j = np.floor(x / step).astype(int) + n // 2, np.floor(z / step).astype(int) + n // 2
                    D = np.hypot(x - eye[0], z - eye[2])
                    # far away only the colour can be seen, so every second clump is enough
                    q = np.flatnonzero((i >= 0) & (i < n) & (j >= 0) & (j < n) & (D < R) & ((D < FULL) | (r % 97 % 2 == 0)))
                    q = q[a[j[q], i[q]] == m.id]
                    if len(q):
                        s = [_num(v, 1.0) for v in d.get("RandomSizeScale", "1 1").split()] or [1.0]
                        got.setdefault((mi, ti), []).append((np.column_stack(
                            [x[q], z[q], (r[q] >> 26 & 31) * 11.25, s[0] + (s[-1] - s[0]) * (r[q] >> 16 & 63) / 64]), D[q]))
        out = []
        for (mi, ti), parts in sorted(got.items()):
            m, d = g.mats[mi], g.mats[mi].types[ti][1]
            T, D = np.concatenate([p for p, _ in parts]), np.concatenate([q for _, q in parts])
            k = np.argsort(D, kind="stable")                    # near ones first, because they cover the far ones
            T, D, one = T[k], D[k], np.ones(len(k))
            out.append((d, np.column_stack([T, one * np.clip(_num(d.get("TerrainColorScale"), 1.0), 0, 1), one * _num(m.height, 0.0),
                                            one * _num(d.get("TypeSwayScale"), 0.0)]).astype(np.float32), D))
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
