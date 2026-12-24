"""What BF2Editor makes from the plant settings: OvergrowthAtlas, UndergrowthAtlas (.dds + .tai) and Undergrowth.dat.

The game reads the place of every texture from the .tai file, so any packing works as long as the textures don't overlap.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import numpy as np

from . import dds, staticmesh as sm
from .grass import SUB, density, read_obj

BIGGEST = 2048
UNDER = "Content/Terrain/Undergrowth/"
TAI = """# {file}\r
# \r
# \r
# <filename>\t\t<atlas filename>, <atlas idx>, <woffset>, <hoffset>, <width>, <height>\r
# \r
# Texture <filename> can be found in texture atlas <atlas filename>, i.e.,\r
# <group><idx>.dds with texture coordinates boundary given by:\r
#   A = ( <woffset>, <hoffset> )\r
#   B = ( <woffset> + <width>, <hoffset> + <height> )\r
# \r
# where coordinates (0,0) and (1,1) of the original texture map correspond\r
# to coordinates A and B, respectively, in the texture atlas.\r
\r
\r
"""


class MissingPlants(ValueError):
    pass


def pack(sizes: list[tuple[int, int]]) -> tuple[int, int, list[tuple[int, int]]]:
    """Smallest power-of-two sheet and the corner of every texture. Each one lies on a multiple of its own size,
    so the smaller mipmaps stay clean too."""
    order = sorted(range(len(sizes)), key=lambda i: (-sizes[i][0] * sizes[i][1], -sizes[i][1]))
    up = lambda v: 1 << max(int(v) - 1, 0).bit_length()
    unit = max(min(min(up(w), up(h)) for w, h in sizes), 4)
    sheets = sorted(((w, h) for w in (256, 512, 1024, 2048) for h in (64, 128, 256, 512, 1024, 2048) if w >= h),
                    key=lambda s: (s[0] * s[1], s[0]))
    for W, H in sheets:
        if any(w > W or h > H for w, h in sizes) or sum(w * h for w, h in sizes) > W * H:
            continue
        busy, spots = np.zeros((H // unit, W // unit), bool), [None] * len(sizes)
        for i in order:
            w, h = up(sizes[i][0]), up(sizes[i][1])
            a, b = max(w // unit, 1), max(h // unit, 1)
            spots[i] = next(((x * unit, y * unit) for x in range(0, W // unit - a + 1, a) for y in range(0, H // unit - b + 1, b)
                             if not busy[y:y + b, x:x + a].any()), None)
            if spots[i] is None:
                break
            x, y = spots[i][0] // unit, spots[i][1] // unit
            busy[y:y + b, x:x + a] = True
        else:
            return W, H, spots
    raise OverflowError


def build(files: list[tuple[str, Path | np.ndarray]]) -> tuple[bytes, dict[str, tuple[float, float, float, float]]]:
    """(DXT5 sheet with mipmaps, {name: (x, y, width, height) as parts of the sheet})."""
    if not files:
        return b"", {}
    chains = [dds.dxt5_chain(f) if isinstance(f, (str, Path)) else [(dds.dxt5_block(a), a.shape[1], a.shape[0]) for a in dds.halves(f)]
              for _, f in files]
    while True:
        try:
            W, H, spots = pack([(c[0][1], c[0][2]) for c in chains])
            break
        except OverflowError:                       # too many: the largest textures give up their first mipmap
            big = max(c[0][1] * c[0][2] for c in chains)
            if big <= 64 * 64:
                raise MissingPlants("The plant textures do not fit in one 2048 × 2048 atlas") from None
            chains = [c[1:] if c[0][1] * c[0][2] == big and len(c) > 1 else c for c in chains]
    levels = min(max(int(np.log2(max(W, H))) + 1, 1), 10)
    out, w, h = [], W, H
    for k in range(levels):
        bw, bh = max(w // 4, 1), max(h // 4, 1)
        sheet = np.zeros((bh, bw, 16), np.uint8)
        for (x, y), c in zip(spots, chains):
            if k >= len(c):
                continue
            data, tw, th = c[k]
            x0, y0, nx, ny = (x >> k) // 4, (y >> k) // 4, max(tw // 4, 1), max(th // 4, 1)
            if x0 + nx > bw or y0 + ny > bh:
                continue
            if (x >> k) % 4 or (y >> k) % 4 or tw < 4 or th < 4:
                if sheet[y0, x0].any():             # smaller than one block: the first texture there stays
                    continue
            sheet[y0:y0 + ny, x0:x0 + nx] = np.frombuffer(data, np.uint8).reshape((max(th, 4) + 3) // 4, -1, 16)[:ny, :nx]
        out.append(sheet.tobytes())
        w, h = max(w // 2, 1), max(h // 2, 1)
    rect = {n: (x / W, y / H, c[0][1] / W, c[0][2] / H) for (n, _), (x, y), c in zip(files, spots, chains)}
    return dds.head(W, H, b"DXT5", levels, W * H) + b"".join(out), rect


def tai(title: str, sheet: str, rects: dict) -> str:
    return TAI.format(file=title) + "".join(f"{n}\t\t{sheet}, 0, " + ", ".join(f"{v:.6g}" for v in r) + "\r\n" for n, r in rects.items())


# ---- overgrowth

def overgrowth_textures(meshes, g, placed: set[str] = frozenset()) -> tuple[list[tuple[str, Path]], list[str]]:
    """Textures of the far models (…_lod) of all plants. placed: models put on the map by hand, marked as overgrowth."""
    names = {d.get("geometry", "").lower() for m in g.mats for _, d in m.types} | {n.lower() for n in placed}
    tex, missing = {}, []
    for n in sorted(names - {""}):
        f = meshes.file(n + "_lod")
        if not f:
            missing.append(n)
            continue
        for m in sm.load(f).geoms[0][0].materials:
            if m.maps:
                t = m.maps[0].decode("latin-1").replace("\\", "/").lower().lstrip("/")
                if (meshes.root.parent / t).exists():
                    tex[t] = meshes.root.parent / t
                else:
                    missing.append(t)
    return sorted(tex.items()), missing


def placed_plants(static_objects: str) -> set[str]:
    """Models from StaticObjects.con that the game draws together with the overgrowth."""
    return {m[1].lower() for m in re.finditer(r"(?im)^\s*Object\.create\s+(\S+)((?:(?!^\s*Object\.create)[^\n]*\n)*?)\s*Object\.isOvergrowth 1", static_objects)}


def overgrowth(meshes, g, level: str, mod: str = "pr_repo", placed: set[str] = frozenset()) -> tuple[bytes, str, list[str]]:
    """(OvergrowthAtlas0.dds, OvergrowthAtlas.tai, missing models or textures)."""
    files, missing = overgrowth_textures(meshes, g, placed)
    sheet, rects = build(files)
    base = f"levels\\{level}\\overgrowth\\OvergrowthAtlas"
    return sheet, tai(f"mods/{mod}/{base}.tai", base + "0.dds", rects), missing


# ---- undergrowth

def _numbers(d: dict, key: str, default: tuple) -> tuple:
    try:
        v = [float(x) for x in d.get(key, "").split()]
    except ValueError:
        v = []
    return tuple(v[:len(default)]) + tuple(default[len(v):])


VERTEX = np.dtype([("p", "<f4", 3), ("uv", "<i2", 2), ("free", "u1"), ("ground", "u1"), ("free2", "u1", 2), ("sway", "<f4")])


def grass_mesh(d: dict, rect: tuple, files: dict[str, Path]) -> tuple[bytes, bytes]:
    """Vertices and indices of one kind of grass, as BF2Editor writes them."""
    ground = int((1 - _numbers(d, "TerrainColorScale", (1.0,))[0]) * 255) & 255
    sway, name = _numbers(d, "TypeSwayScale", (0.0,))[0], d.get("Mesh", "")
    x, y, w, h = rect
    if name:
        f = files.get(name.lower() + ".obj")
        if not f:
            raise MissingPlants(f"BF2Editor has no grass model {name}.obj")
        a = read_obj(f.read_text("latin-1"), False).astype(np.float64)
        a[:, 2] *= -1
        row = np.empty(len(a), np.dtype([("p", "<f4", 3), ("uv", "<i2", 2)]))
        row["p"] = a[:, :3]
        row["uv"] = np.clip(np.trunc(np.stack([a[:, 3] * w + x, a[:, 4] * h + y], 1) * 32767), -32768, 32767).astype(np.int16)
        seen, idx, keep = {}, [], []
        for i, r in enumerate(row):
            k = r.tobytes()
            if k not in seen:
                seen[k] = len(keep)
                keep.append(i)
            idx.append(seen[k])
        row = row[keep]
        lo, hi = float(row["p"][:, 1].min()), float(row["p"][:, 1].max())
        bend = (row["p"][:, 1] - lo) / max(hi - lo, 1e-6) * sway
    else:
        cw, ch = _numbers(d, "CrossSize", (1.0, 1.0))
        q = [(-cw / 2, 0, 0), (cw / 2, 0, 0), (cw / 2, ch, 0), (-cw / 2, ch, 0), (0, 0, -cw / 2), (0, 0, cw / 2), (0, ch, cw / 2), (0, ch, -cw / 2)]
        row = np.empty(8, np.dtype([("p", "<f4", 3), ("uv", "<i2", 2)]))
        row["p"] = q
        u0, v0, u1, v1 = (int(v * 32767) for v in (x, y, x + w, y + h))
        row["uv"] = [(u0, v1), (u1, v1), (u1, v0), (u0, v0)] * 2
        bend, idx = np.array([0, 0, sway, sway] * 2), [0, 1, 3, 1, 2, 3, 4, 5, 7, 5, 6, 7]
    v = np.zeros(len(row), VERTEX)
    v["p"], v["uv"], v["ground"], v["sway"] = row["p"], row["uv"], ground, bend
    return v.tobytes(), np.array(idx, "<u2").tobytes()


def grass_files(game: Path) -> dict[str, Path]:
    d = Path(game) / SUB
    return {f.name.lower(): f for f in d.iterdir()} if d.exists() else {}


def undergrowth(g, game: Path, level: str, mod: str = "pr_repo", old=lambda name: None, side: float = 0.0) -> tuple[bytes, str, bytes]:
    """(UndergrowthAtlas0.dds, UndergrowthAtlas.tai, Undergrowth.dat).

    old(name): picture of a texture from the atlas the map already has, for textures BF2Editor does not come with.
    side: metres of a grass square, to keep the set density in spite of the rounding in the game. 0: as BF2Editor."""
    files = grass_files(game)
    if not files:
        raise MissingPlants("BF2Editor is not installed in this game folder, and the grass textures come from it")
    want = {}
    for m in g.mats:
        for _, d in m.types:
            t = d.get("Texture") or d.get("Mesh") or "default"
            f = files.get(t.lower() + ".dds")
            if f is None:
                f = old(t)
            if f is None:
                raise MissingPlants(f"BF2Editor has no grass texture {t}.dds")
            want.setdefault(t.lower(), (UNDER + t + ".dds", f))
    if not want:
        want["default"] = UNDER + "default.dds", files.get("default.dds") or next(f for n, f in sorted(files.items()) if n.endswith(".dds"))
    order = [want[k] for k in sorted(want)]
    sheet, rects = build(order)
    text = lambda s: struct.pack("<I", len(s)) + s.encode("latin-1")
    out = [struct.pack("<2I", 2, len(g.mats))]
    for m in g.mats:
        try:
            height = float(m.height)
        except (TypeError, ValueError):
            height = 0.0
        out.append(text(m.name) + struct.pack("<ifI", m.id, height, len(m.types)))
        for n, d in m.types:
            tex = d.get("Texture", "")
            v, i = grass_mesh(d, rects[want[(tex or d.get("Mesh") or "default").lower()][0]], files)
            one = lambda k, a: _numbers(d, k, (a,))[0]
            out.append(text(n) + text(d.get("Mesh", "")) + text(tex) + struct.pack(
                "<6f4fB", *_numbers(d, "CrossSize", (1.0, 1.0)), *_numbers(d, "RandomSizeScale", (1.0, 1.0)), 0.0, 1.0,
                density(d, side, True) if side else one("Density", 1.0), one("Variation", 1.0), one("TerrainColorScale", 1.0), one("TypeSwayScale", 0.0), int(one("Skew", 0.0)) & 255))
            out.append(struct.pack("<I", len(v) // 24) + v + struct.pack("<I", len(i) // 2) + i + struct.pack("<I", 0))
    base = f"Levels\\{level}/UndergrowthAtlas"
    return sheet, tai(f"mods/{mod}\\{base}.tai", base + "0.dds", rects), b"".join(out)
