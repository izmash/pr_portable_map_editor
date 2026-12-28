"""Compiles the terrain for the game: terraindata.raw and the compressed color, detail and low detail textures.

This is what BF2Editor does under "Compiled Terrain" and "Compiled Detail- and ColorTextures". The layout and every formula
here were checked against terraindata.raw files compiled by BF2Editor (see tests/test_compile.py).
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import numpy as np

from .highres import coarse
from .level import SECONDARY, SEC_COLOR_ORDER, Level

VERSION, PATCH, V = 0x1001A, 128, 129
MIN_NODE, CULL_NODE = 32, 64          # metres: smallest quad tree node and the size marked as a culling node
VERTEX = np.dtype([("morph", "u1", 4), ("h", "<f4"), ("d", "<f4", 4)])
NODE = np.dtype([("near", "<u2", 8), ("lo", "<f4", 3), ("hi", "<f4", 3), ("flags", "u1", 3), ("patch", "u1")])
# strips of a surrounding sector: x0, z0, x1, z1 as fractions of its side, step in cells, which seams are averaged
_CORNER = ((0, 0, .25, .25, 1, 3), (.25, 0, .5, .25, 2, 2), (0, .25, .5, .5, 2, 3), (.5, 0, 1, .5, 4, 0), (0, .5, 1, 1, 4, 0))
_SIDE = ((0, 0, 1, .25, 1, 1), (0, .25, 1, .5, 2, 1), (0, .5, 1, 1, 4, 0))
_BASE = Path(__file__).with_name("data") / "terrain_base.npz"


def _unit(a: np.ndarray) -> np.ndarray:
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


class Ground:
    """Heights as the game reads them back from the .raw files, also outside the playable area."""

    def __init__(self, lv: Level):
        self.lv, self.ys, self.ss = lv, np.float32(lv.height_max / 65536), np.float32(lv.sec_height_max / 256)
        self.q = np.clip(np.rint(lv.height / (lv.height_max / 65536)), 0, 65535).astype(np.float64)
        self.h = self.q * float(self.ys)
        self.sec = {SECONDARY[k]: np.clip(np.rint(s / (lv.sec_height_max / 256)), 0, 255).astype(np.float64) * float(self.ss)
                    for k, s in lv.secondary.items()}
        e = (np.arange(lv.n) - (lv.n - 1) / 2) * lv.scale
        self.top = self.h.copy()
        if self.sec:
            self.top[-1], self.top[:, -1] = self.at(e, np.full(lv.n, e[-1])), self.at(np.full(lv.n, e[-1]), e)

    def at(self, x: np.ndarray, z: np.ndarray) -> np.ndarray:
        w = self.lv.world
        x, z = np.broadcast_arrays(np.asarray(x, np.float64), np.asarray(z, np.float64))
        dx, dz = np.floor(x / w + 0.5).astype(int), np.floor(z / w + 0.5).astype(int)      # the east edge belongs to the next tile
        out, inside = np.zeros(x.shape), np.maximum(np.abs(x), np.abs(z)) < 1.5 * w
        for key in {(int(a), int(b)) for a, b in zip(dx.ravel(), dz.ravel())}:
            a = self.h if key == (0, 0) else self.sec.get(key)
            if a is None:
                continue
            m = (dx == key[0]) & (dz == key[1]) & inside
            n = a.shape[0] - 1
            u = np.clip((x[m] - key[0] * w) / w + 0.5, 0, 1) * n
            v = np.clip((z[m] - key[1] * w) / w + 0.5, 0, 1) * n
            j, i = np.minimum(u.astype(int), n - 1), np.minimum(v.astype(int), n - 1)
            fu, fv = u - j, v - i
            out[m] = (a[i, j] * (1 - fu) + a[i, j + 1] * fu) * (1 - fv) + (a[i + 1, j] * (1 - fu) + a[i + 1, j + 1] * fu) * fv
        return out


def normals(g: Ground) -> np.ndarray:
    """Unit normals of all primary vertices."""
    lv, s = g.lv, g.lv.scale
    c = np.pad(g.h, 1)
    p = (np.arange(-1, lv.n + 1) - (lv.n - 1) / 2) * s
    for sl in (np.s_[0], np.s_[-1]):
        c[sl] = g.at(p, np.full(len(p), p[sl]))
        c[:, sl] = g.at(np.full(len(p), p[sl]), p)
    c[1:-1, 1:-1] = g.top                        # the two far edges take their height from the surroundings
    m, l, r = c[1:-1, 1:-1], c[1:-1, :-2], c[1:-1, 2:]
    u, d, ur, dl = c[:-2, 1:-1], c[2:, 1:-1], c[:-2, 2:], c[2:, :-2]
    y = np.full_like(m, s)
    return _unit(2 * _unit(np.stack([m - r, y, m - d], -1)) + _unit(np.stack([u - ur, y, u - m], -1))
                 + _unit(np.stack([l - m, y, l - dl], -1)))


def _pack(n: np.ndarray) -> np.ndarray:
    v = np.trunc(n * 127).astype(np.int64) + 127
    return ((v[..., 2] & 255) | (v[..., 1] & 255) << 8 | (v[..., 0] & 255) << 16 | 0xFF000000).astype(np.uint32)


def _vertices(q: np.ndarray, scale: float) -> np.ndarray:
    """One 129 x 129 patch: height plus the two offsets the game blends in when it drops detail."""
    v = np.zeros((V, V), VERTEX)
    k = np.arange(V)
    v["morph"][..., 1], v["morph"][..., 2] = k[:, None], k
    step = max(int(CULL_NODE / scale), 1)
    m = np.array([0, 1, 2, 1])[k % 4]
    f = np.where((k % step == 0)[:, None], m[None], 0)
    v["morph"][..., 0] = np.where((k % step == 0)[None], m[:, None], f)
    v["h"] = q
    for i, s in enumerate((2, 4)):
        o, h = s // 2, s // 2
        a, e = np.arange(h, V, s), np.arange(0, V, s)
        d = np.zeros((V, V))
        d[np.ix_(e, a)] = q[np.ix_(e, a)] - (q[np.ix_(e, a - o)] + q[np.ix_(e, a + o)]) / 2
        d[np.ix_(a, e)] = q[np.ix_(a, e)] - (q[np.ix_(a - o, e)] + q[np.ix_(a + o, e)]) / 2
        d[np.ix_(a, a)] = q[np.ix_(a, a)] - (q[np.ix_(a - o, a + o)] + q[np.ix_(a + o, a - o)]) / 2
        v["d"][..., i] = d
    return v


def _cover(alpha: np.ndarray) -> np.ndarray:
    """128 x 128 cells where a layer is painted, with a two pixel margin."""
    k = alpha.shape[0] // PATCH
    on = np.zeros(np.array(alpha.shape) + 1, np.int32)
    on[1:, 1:] = (alpha > 0).cumsum(0).cumsum(1)
    a = np.arange(PATCH) * k
    lo, hi = np.maximum(a - 2, 0), np.minimum(a + k + 2, alpha.shape[0])
    return on[np.ix_(hi, hi)] - on[np.ix_(lo, hi)] - on[np.ix_(hi, lo)] + on[np.ix_(lo, lo)] > 0


def _chart(layer: int, tris: np.ndarray, scale: float) -> bytes:
    """Index list of one layer sorted into nested quads. tris: (t, 3) vertex numbers of a patch."""
    levels, half = 0, PATCH // 2
    while half * scale >= MIN_NODE:
        levels, half = levels + 1, half // 2
    x, z = (tris % V).min(1), tris.min(1) // V
    key = np.zeros(len(tris), np.int64)
    for k in range(levels):
        b = PATCH >> (k + 1)
        key = key * 4 + (x // b % 2) + 2 * (z // b % 2)
    o = np.argsort(key, kind="stable")
    key, tris = key[o], tris[o]
    sub = []
    for k in range(levels):
        n = np.bincount(key >> 2 * (levels - 1 - k), minlength=4 ** (k + 1)) * 3
        sub.append(np.stack([np.concatenate([[0], n.cumsum()[:-1]]), n], 1))
    sub = np.concatenate([[[0, len(tris) * 3]], *sub]) if levels else np.array([[0, len(tris) * 3]])
    # the file holds one entry per child node; the root is entry 0 and the last level's tail is left out
    sub = sub[:sum(4 ** (k + 1) for k in range(levels))]
    rows = np.zeros((len(sub), 6), "<i4")
    rows[:, :2] = sub
    head = struct.pack("<Ii4f2I2i", 0xEEEEEEEE, layer, 0, 0, 0, 0, tris.size, len(tris), 4, len(sub))
    return head + rows.tobytes() + tris.astype("<u2").tobytes()


def _grid(cells: np.ndarray) -> np.ndarray:
    """Two triangles for every marked cell."""
    z, x = np.nonzero(cells)
    a = z * V + x
    return np.stack([a, a + 1, a + V, a + V, a + 1, a + V + 1], 1).reshape(-1, 3)


def _tree(g: Ground) -> bytes:
    lv = g.lv
    levels, w = 1, lv.world
    while w > MIN_NODE:
        levels, w = levels + 1, w / 2
    side = 2 ** (levels - 1)
    k = (lv.n - 1) // side                          # cells in a leaf
    blocks = g.h[:-1, :-1].reshape(side, k, side, k)
    lo, hi = [blocks.min((1, 3))], [blocks.max((1, 3))]
    for _ in range(levels - 1):
        s = lo[0].shape[0] // 2
        lo.insert(0, lo[0].reshape(s, 2, s, 2).min((1, 3)))
        hi.insert(0, hi[0].reshape(s, 2, s, 2).max((1, 3)))
    out, ids = [], np.zeros((1, 1), int)
    for d in range(levels):
        s, w = 2 ** d, lv.world / 2 ** d
        if d:
            z, x = np.mgrid[0:s, 0:s]
            ids = ids[z // 2, x // 2] * 4 + 1 + x % 2 + 2 * (z % 2)
        z, x = np.mgrid[0:s, 0:s]
        node = np.zeros((s, s), NODE)
        pad = np.pad(ids, 1, constant_values=0xFFFF)
        for i, (dz, dx) in enumerate(((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))):
            node["near"][..., i] = pad[1 + dz:1 + dz + s, 1 + dx:1 + dx + s]
        for f, y, e in (("lo", lo[d], 0), ("hi", hi[d], 1)):
            node[f][..., 0], node[f][..., 1], node[f][..., 2] = (x + e) * w - lv.half, y, (z + e) * w - lv.half
        node["flags"][..., 0], node["flags"][..., 1], node["flags"][..., 2] = w < lv.patch_m, w == lv.patch_m, w == CULL_NODE
        per = lv.patch_m / w
        node["patch"] = (z // per * lv.tiles + x // per) if w <= lv.patch_m else 0xFF
        level = np.zeros(s * s, NODE)
        level[(ids - ids.min()).ravel()] = node.ravel()
        out.append(level.tobytes())
    return struct.pack("<i", len(b"".join(out)) // NODE.itemsize) + b"".join(out)


def _turn(dx: int, dz: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """World position of a sector's local origin (in half worlds) and its local x and z axes."""
    if dx and dz:
        ax = {(1, 1): ((1, 0), (0, 1)), (-1, 1): ((0, 1), (-1, 0)), (-1, -1): ((-1, 0), (0, -1)), (1, -1): ((0, -1), (1, 0))}[dx, dz]
        return np.array([dx, dz]), np.array(ax[0]), np.array(ax[1])
    ax = {(0, 1): ((-1, 1), (1, 0), (0, 1)), (1, 0): ((1, 1), (0, -1), (1, 0)),
          (0, -1): ((1, -1), (-1, 0), (0, -1)), (-1, 0): ((-1, -1), (0, 1), (-1, 0))}[dx, dz]
    return tuple(np.array(a) for a in ax)


def sector(g: Ground, i: int, turn=_turn) -> bytes:
    """One of the eight sectors around the map, coarser the further it is from the playable area."""
    lv = g.lv
    dx, dz = SEC_COLOR_ORDER[i]
    n = SEC_CELLS = 256
    cell = lv.world / n
    o, ax, az = turn(dx, dz)
    H, N = [], []
    for x0, z0, x1, z1, s, seam in _CORNER if dx and dz else _SIDE:
        lx, lz = np.arange(int(x0 * n) - s, int(x1 * n) + s + 1, s), np.arange(int(z0 * n) - s, int(z1 * n) + s + 1, s)
        X, Z = np.meshgrid(lx, lz)
        P = o * lv.half + (X[..., None] * ax + Z[..., None] * az) * cell
        h = g.at(P[..., 0], P[..., 1])
        m = h[1:-1, 1:-1].copy()
        if seam & 1:                                # the last row lies on a coarser strip
            m[-1, 1::2] = (h[-2, 1:-2:2] + h[-2, 3::2])[:len(m[-1, 1::2])] / 2
        if seam & 2:
            m[1::2, -1] = (h[1:-2:2, -2] + h[3::2, -2])[:len(m[1::2, -1])] / 2
        H.append((m / float(g.ss)).astype("<f4").ravel())
        p = np.stack([P[..., 0], h, P[..., 1]], -1)
        c = p[1:-1, 1:-1]
        ring = [p[:-2, 1:-1], p[:-2, 2:], p[1:-1, 2:], p[2:, 1:-1], p[2:, :-2], p[1:-1, :-2]]
        e = [q - c for q in ring]
        t = [np.cross(e[k], e[(k + 1) % 6]) for k in range(6)]
        t = [_unit(q * np.where(q[..., 1:2] < 0, -1, 1)) for q in t]
        N.append(_unit(sum(t)).astype("<f4").reshape(-1, 3))
    e = (np.arange(n + 1) - n / 2) * cell
    a = g.at(e[None] + dx * lv.world, e[:, None] + dz * lv.world)
    lo, hi = float(a.min()), float(a.max())
    span = lv.world * cell                          # BF2Editor scales the centre twice, the game expects it that way
    c = np.array([dx * span, float(a.mean()), dz * span])
    return (struct.pack("<i6f", i, hi, lo, *c, span / 2 * 2 ** 0.5)
            + np.concatenate(H).tobytes() + np.concatenate(N).tobytes())


def _con(p: Path) -> str:
    return p.read_bytes().decode("latin-1") if p.exists() else ""


def _vec(text: str, key: str, default: tuple) -> tuple:
    m = re.search(rf"(?im)^\s*{re.escape(key)}\s+(-?[\d.]+)(?:/(-?[\d.]+))?(?:/(-?[\d.]+))?", text)
    return tuple(float(x) for x in m.groups() if x is not None) if m else default


def compile_terrain(lv: Level, progress=lambda f: None) -> bytes:
    """Contents of terraindata.raw for the level as it is in memory."""
    lv = coarse(lv)                                 # the format has no room for more than 255 patches
    if lv.tiles * PATCH != lv.n - 1:
        raise ValueError("Only maps with 128 x 128 terrain patches can be compiled")
    g, p, name = Ground(lv), lv.path, lv.path.name
    con = _con(p / "Terrain.con")
    ground = _con(p / "Editor" / "GroundProperties.con")
    sky = next((_con(f) for f in (p / "Sky.con", p / "sky.con") if f.exists()), "")
    ss = float(g.ss)
    sec_cell = lv.world / 256
    out = [struct.pack("<I6fI2f", VERSION, lv.scale, g.ys, lv.scale, sec_cell, ss, sec_cell, 0xCDCDCDCD, g.top.max(), g.top.min()),
           struct.pack("<iB3i", PATCH, 1, lv.tiles, lv.tile_px, 512)]
    for key in ("Colormaps", "Detailmaps", "LowDetailmaps", "Lightmaps"):
        out.append(f"Levels/{name}/{key}/tx\n".encode("latin-1"))
    out.append(struct.pack("<5f", *_vec(con, "terrain.farSideTiling", (2.0, 2.0)), *_vec(con, "terrain.farTopTilingHi", (16.0,)),
                           *_vec(con, "terrain.farTopTilingLow", (32.0,)), *_vec(con, "terrain.farYOffset", (0.0,))))
    out.append(struct.pack("<9f", *_vec(sky, "terrain.sunColor", (0.97, 0.81, 0.57)), *_vec(sky, "terrain.GIColor", (0.63, 0.7, 0.75)),
                           *_vec(con, "terrain.terrainWaterColor", (0.0, 0.0, 0.0))))
    out.append(struct.pack("<i", 6))
    for i, l in enumerate(lv.layers[:6]):
        used = re.search(rf'(?im)^\s*GroundProperties\.SetDetailTexture\s+{i}\s+"([^"]+)"', ground) or not ground
        tex = re.sub(r"(?i)\.dds$", "", l.detail_texture) if used else ""
        env = re.search(rf"(?im)^\s*GroundProperties\.SetEnvMap\s+{i}\s+(\d)", ground)
        off = re.search(rf"(?im)^\s*GroundProperties\.SetYOffset\s+{i}\s+(-?[\d.]+)", ground)
        plane, side, top = (l.plane_map, l.side_tiling, l.top_tiling) if used else (0, (2.0, 2.0), 32)
        out.append(tex.encode("latin-1") + b"\n" + struct.pack("<b4fB", plane, *side, top,
                                                               float(off[1]) if off else 0.0, int(env[1]) if env else 0))
    out.append(np.load(_BASE)["base"].tobytes())
    nrm, t, q = _pack(normals(g)), lv.tile_px, g.top / float(g.ys)
    axis = (np.arange(V) - PATCH / 2) * lv.scale
    under = g.top - lv.sea_level
    for k in range(lv.tiles ** 2):
        r, c = divmod(k, lv.tiles)
        box = np.s_[r * PATCH:(r + 1) * PATCH + 1, c * PATCH:(c + 1) * PATCH + 1]
        h, v = g.top[box], _vertices(q[box], lv.scale)
        v["d"][..., 3] = nrm[box].view("<f4")
        centre = (np.array([c, r]) + 0.5 - lv.tiles / 2) * lv.patch_m
        y = float(h.mean())
        out.append(struct.pack("<2i6f", c - lv.tiles // 2, r - lv.tiles // 2, h.max(), h.min(), centre[0], y, centre[1],
                               float(np.sqrt(axis[None] ** 2 + axis[:, None] ** 2 + (h - y) ** 2).max())))
        out.append(v.tobytes())
        w, u = lv.weights[r * t:(r + 1) * t, c * t:(c + 1) * t], under[box]
        corner = np.stack([u[:-1, :-1], u[:-1, 1:], u[1:, :-1], u[1:, 1:]])
        dry = corner > -3                           # ground deeper than three metres gets no detail
        first, second = dry[0] | dry[1] | dry[2], dry[2] | dry[1] | dry[3]
        for layer in range(6):
            cells = _cover(w[..., layer])
            if cells.any():
                tris = _grid(cells).reshape(-1, 2, 3)
                keep = np.stack([first[cells], second[cells]], 1)
                if keep.any():
                    out.append(_chart(layer, tris[keep], lv.scale))
        wet = corner < 0
        first, second = wet[0] | wet[1] | wet[2], wet[2] | wet[1] | wet[3]
        cells = first | second
        if cells.any():
            tris = _grid(cells).reshape(-1, 2, 3)
            out.append(_chart(6, tris[np.stack([first[cells], second[cells]], 1)], lv.scale))
        out.append(struct.pack("<I", 0xFFFFFFFF))
        progress((k + 1) / lv.tiles ** 2)
    for i, key in enumerate(SEC_COLOR_ORDER):
        if key in g.sec:
            out.append(sector(g, i))
    out.append(struct.pack("<i", -1))
    out.append(_tree(g))
    return b"".join(out)
