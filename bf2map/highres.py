"""Heightmaps with one vertex every metre: 1025 on a 1 km map, 2049 on 2 km and 4097 on 4 km.

The game of 2005 draws at most 8 x 8 patches of 128 cells, so a 2 km map had one vertex every 2 m and a 4 km map every 4 m. The PR team wants
1 m on every map, with the old files still read when there is nothing better. A map with a fine grid therefore holds two sets:

    HeightmapPrimary.raw, HeightmapPrimary.mat, Heightdata.con       1 m, what the editor reads and a new engine should look for first
    legacy/HeightmapPrimary.raw, .mat, legacy/Heightdata.con         the old grid: every second or fourth vertex of the fine one

Init.con says which Heightdata.con the game runs: the legacy one until the game can read the other. terraindata.raw, what the present renderer
draws, is always made from the old grid. The surroundings are the same for both. All names are here, in one place, in case the engine decides
on others.
"""
from __future__ import annotations

import re
from dataclasses import replace

import numpy as np

from .level import PATCH, Backup, Level, _read

LEGACY = "legacy"
BIGGEST = 4096                          # metres: larger maps stay as they are
_RUN = re.compile(rb"(?im)^([ \t]*run[ \t]+)(legacy[/\\])?(Heightdata\.con)")


def target(lv: Level) -> int:
    """Vertices along the side with a 1 m grid, 0 when the map has it already or is too big."""
    w = round(lv.world)
    return w + 1 if lv.scale > 1 and w <= BIGGEST and w % PATCH == 0 and abs(lv.world - w) < 1e-6 else 0


def coarse(lv: Level) -> Level:
    """The map with the old grid, as the present game sees it. Shares everything but the heights and materials."""
    if not lv.low_n:
        return lv
    k = (lv.n - 1) // (lv.low_n - 1)
    return replace(lv, n=lv.low_n, scale=lv.scale * k, height=lv.height[::k, ::k].copy(), mat=lv.mat[::k, ::k].copy(), low_n=0)


def played(lv: Level) -> Level:
    """The ground that the game has under roads, fields and junctions."""
    return lv if lv.fine_game else coarse(lv)


# ---------------------------------------------------------------- a finer grid
def _linear(h: np.ndarray, k: int) -> np.ndarray:
    """The same surface with more vertices: every cell is two triangles, divided from its south-east to its north-west corner as in the game."""
    a, b, c, d = h[:-1, :-1], h[:-1, 1:], h[1:, :-1], h[1:, 1:]
    m = h.shape[0] - 1
    out = np.empty((m * k + 1, m * k + 1), np.float32)
    for i in range(k):
        for j in range(k):
            u, v = j / k, i / k
            out[i:-1:k, j:-1:k] = a + u * (b - a) + v * (c - a) if u + v <= 1 else d + (1 - u) * (c - d) + (1 - v) * (b - d)
    t = np.arange(m * k + 1) / k
    out[-1], out[:, -1] = np.interp(t, np.arange(m + 1), h[-1]), np.interp(t, np.arange(m + 1), h[:, -1])
    return out


def _curve(h: np.ndarray, k: int) -> np.ndarray:
    """A smooth curve through the rows of h. It never leaves the range between two neighbours, so flat ground stays flat next to a scarp."""
    d = np.diff(h, axis=0)
    m = np.zeros_like(h)
    a, b = d[:-1], d[1:]
    m[1:-1] = np.where(a * b > 0, np.sign(a) * np.minimum(np.abs(a + b) / 2, 3 * np.minimum(np.abs(a), np.abs(b))), 0)
    m[0], m[-1] = d[0], d[-1]
    out = np.empty(((h.shape[0] - 1) * k + 1, h.shape[1]), np.float32)
    out[-1] = h[-1]
    for i in range(k):
        t = i / k
        out[i:-1:k] = h[:-1] + (3 * t * t - 2 * t ** 3) * d + (t - 2 * t * t + t ** 3) * m[:-1] + (t ** 3 - t * t) * m[1:]
    return out


def refine(h: np.ndarray, k: int, smooth: bool = True) -> np.ndarray:
    """k times more cells. The old vertices keep their heights exactly."""
    if k == 1:
        return h.astype(np.float32)
    if not smooth:
        return _linear(h.astype(np.float32), k)
    return _curve(_curve(h.astype(np.float32), k).T, k).T.copy()


def _materials(lv: Level, n: int, k: int) -> np.ndarray:
    """Physical materials of the fine grid: from the painted detail, unless the map had its own."""
    old, c = lv.mat, lv.color.shape[0]
    ids = np.array([l.material_id for l in lv.layers], np.uint8)

    def painted(side):
        at = np.minimum((np.arange(side) * (c / (side - 1))).astype(int), c - 1)
        return np.concatenate([ids[lv.weights[np.ix_(r, at)].argmax(-1)] for r in np.array_split(at, 16)])
    if (painted(lv.n) == old).mean() > .98:
        new = painted(n)
        new[::k, ::k] = old
        return new
    at = (np.arange(n) + k // 2) // k                   # the nearest old vertex
    return old[np.ix_(at, at)]


def upgrade(lv: Level, smooth: bool = True) -> np.ndarray:
    """Gives the map a 1 m grid. Nothing is written until the map is saved. Returns the old surface on the new grid."""
    n = target(lv)
    if not n:
        raise ValueError("This map already has a 1 m grid" if lv.scale <= 1 else "Only maps up to 4 km can have a 1 m grid")
    k = (n - 1) // (lv.n - 1)
    same = refine(lv.height, k, False)
    mat = _materials(lv, n, k)
    new = refine(lv.height, k) if smooth else same.copy()
    lv.low_n, lv.n, lv.scale, lv.height, lv.mat = lv.n, n, lv.world / (n - 1), new, mat
    lv.dirty |= {"height", "mat"}
    return same


# ---------------------------------------------------------------- files
def con(text: str, low: Level) -> str:
    """Heightdata.con of the legacy folder, made from the one of the fine grid."""
    from .level import _grid
    return re.sub(r"(?i)([/\\])(HeightmapPrimary\.(?:raw|mat))", lambda m: f"{m[1]}{LEGACY}{m[1]}{m[2]}", _grid(text, low.n, low.scale))


def write(lv: Level, bk: Backup, text: str, ys: float) -> None:
    """The legacy folder. text: the new Heightdata.con of the map."""
    low, d = coarse(lv), lv.path / LEGACY
    d.mkdir(exist_ok=True)
    bk.keep(d / "HeightmapPrimary.raw").write_bytes(np.clip(np.rint(low.height / ys), 0, 65535).astype("<u2").tobytes())
    bk.keep(d / "Heightdata.con").write_bytes(con(text, low).encode("latin-1"))


def write_materials(lv: Level, bk: Backup) -> None:
    bk.keep(lv.path / "HeightmapPrimary.mat").write_bytes(lv.mat.tobytes())
    if lv.low_n:
        d = lv.path / LEGACY
        d.mkdir(exist_ok=True)
        bk.keep(d / "HeightmapPrimary.mat").write_bytes(coarse(lv).mat.tobytes())


def runs_legacy(lv_path) -> bool:
    f = lv_path / "Init.con"
    m = _RUN.search(f.read_bytes()) if f.exists() else None
    return bool(m and m[2])


def hook(lv: Level, bk: Backup) -> None:
    """Init.con runs the heights that the game can read."""
    f = lv.path / "Init.con"
    if not f.exists():
        return
    old = f.read_bytes()
    new = _RUN.sub(lambda m: m[1] + (b"" if lv.fine_game or not lv.low_n else LEGACY.encode() + b"/") + m[3], old)
    if new != old:
        bk.keep(f).write_bytes(new)


def old_side(path, n: int, patch: int) -> int:
    """Side of the old grid of a map whose main heightmap has n vertices, 0 when that is the only one."""
    m = re.search(r"(?i)heightmap\.setSize\s+(\d+)", _read(path / LEGACY / "Heightdata.con"))
    k = int(m[1]) if m else 0
    if 1 < k < n and (n - 1) % (k - 1) == 0:
        return k
    if n <= 8 * patch + 1:
        return 0
    # a fine map from another program, without the legacy folder: the tiles of the ground textures show the old grid
    tiles = max((int(t[1]) + 1 for f in (path / "Colormaps", path / "Editor" / "Colormaps") if f.is_dir()
                 for q in f.iterdir() if (t := re.fullmatch(r"(?i)tx(\d+)x\d+\.dds", q.name))), default=8)
    return tiles * patch + 1 if tiles * patch < n - 1 and (n - 1) % (tiles * patch) == 0 else 0
