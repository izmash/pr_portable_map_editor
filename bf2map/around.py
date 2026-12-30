"""The surroundings of the playable area (secondary terrain): eight tiles, edited here as one picture with the map in the middle.
Their heights lie 8 or 16 m apart, or 1 m like those of the map (highres.py).

The game draws them without detail textures: colour map × low detail texture. That texture (lowdetailtexture.dds) is put together from
three grey pictures, one in each channel: red is type 2 (rock) seen from above, green type 2 on slopes, blue type 1 (grass, sand, dirt).
The LowDetailmaps tiles say what lies where: red for type 1, blue for type 2, black for smooth ground.
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path

import numpy as np

from . import dds, edit
from .level import SEC_COLOR_ORDER, SECONDARY, Backup, Level, _read, _resize, _sub

PX = 512                                         # pixels of one tile
LOW_FILE, RECIPE = "lowdetailtexture.dds", "Editor/bf2pme_low_detail.json"
DEFAULT_LOW = "bf2editor/RawData/Common/Terrain/Textures/LowDetail/defaultLowDetail.dds"
LOW = np.array([[0, 0, 0], [255, 0, 0], [0, 0, 255]], np.uint8)      # colours of types 0, 1 and 2 in LowDetailmaps
LOW_NAMES = ("Smooth", "Slightly bumpy (grass, sand, dirt)", "Rocky")
TILING = ((2.0, 2.0), 16.0)                      # farSideTiling, farTopTilingHi


# ---------------------------------------------------------------- heights
def side(lv: Level) -> int:
    """Vertices along one tile, or 0 when the map has no complete surroundings."""
    n = {a.shape for a in lv.secondary.values()}
    return n.pop()[0] if len(lv.secondary) == 8 and len(n) == 1 else 0


def step(lv: Level) -> float:
    return lv.world / max(side(lv) - 1, 1)


def heights(lv: Level) -> np.ndarray:
    """All tiles as one array, the map in the middle."""
    if lv.sec_height is None:
        k = side(lv) - 1
        a = np.zeros((3 * k + 1, 3 * k + 1), np.float32)
        for key, (x, z) in SECONDARY.items():
            r, c = (z + 1) * k, (x + 1) * k
            a[r:r + k + 1, c:c + k + 1] = lv.secondary[key]
        if k == lv.n - 1:
            a[k + 1:2 * k, k + 1:2 * k] = lv.height[1:-1, 1:-1]
        else:
            p = np.arange(1, k) * step(lv) - lv.half
            a[k + 1:2 * k, k + 1:2 * k] = lv.height_at(p, p[:, None])      # hidden under the map, but smoothing looks at it
        lv.sec_height, lv.sec_bound = a, False
    return lv.sec_height


def bind(lv: Level) -> np.ndarray:
    """From now on the tiles are windows of the common array, so neighbours cannot come apart."""
    a = heights(lv)
    if not lv.sec_bound:
        k = side(lv) - 1
        for key, (x, z) in SECONDARY.items():
            r, c = (z + 1) * k, (x + 1) * k
            lv.secondary[key] = a[r:r + k + 1, c:c + k + 1]
        lv.sec_bound = True
    return a


def adopt(lv: Level, a: np.ndarray) -> None:
    """New heights for all the surroundings: three by three tiles together."""
    k = (a.shape[0] - 1) // 3
    lv.secondary = {key: a[(z + 1) * k:(z + 2) * k + 1, (x + 1) * k:(x + 2) * k + 1] for key, (x, z) in SECONDARY.items()}
    if k == lv.n - 1:
        a[k + 1:2 * k, k + 1:2 * k] = lv.height[1:-1, 1:-1]
    lv.sec_height, lv.sec_bound = a, True


def split(lv: Level) -> None:
    """Separate tiles again, before something replaces or rescales them."""
    if lv.sec_bound:
        lv.secondary = {k: v.copy() for k, v in lv.secondary.items()}
    lv.sec_height, lv.sec_bound = None, False


def ground_at(lv: Level, x, z) -> np.ndarray:
    """Height on the map and around it."""
    x, z = np.broadcast_arrays(np.asarray(x, np.float64), np.asarray(z, np.float64))
    out = lv.height_at(x, z)
    if not side(lv):
        return out
    a, s = heights(lv), step(lv)
    n = a.shape[0]
    u, v = (np.clip((q + 1.5 * lv.world) / s, 0, n - 1.000001) for q in (x, z))
    i, j = v.astype(int), u.astype(int)
    fu, fv = u - j, v - i
    far = (a[i, j] * (1 - fu) + a[i, j + 1] * fu) * (1 - fv) + (a[i + 1, j] * (1 - fu) + a[i + 1, j + 1] * fu) * fv
    return np.where(np.maximum(np.abs(x), np.abs(z)) <= lv.half, out, far)


def join(lv: Level, r0: int, r1: int, c0: int, c1: int) -> None:
    """The edge of the map leads: vertices shared with it (and those hidden under it) take its height."""
    a, s, k = bind(lv), step(lv), lv.n - 1
    if side(lv) == lv.n:
        r0, r1, c0, c1 = max(r0, k), min(r1, 2 * k + 1), max(c0, k), min(c1, 2 * k + 1)
        if r0 < r1 and c0 < c1:
            a[r0:r1, c0:c1] = lv.height[r0 - k:r1 - k, c0 - k:c1 - k]
        return
    X, Z = np.arange(c0, c1) * s - 1.5 * lv.world, np.arange(r0, r1) * s - 1.5 * lv.world
    c, r = np.flatnonzero(np.abs(X) <= lv.half + 1e-6), np.flatnonzero(np.abs(Z) <= lv.half + 1e-6)
    if len(c) and len(r):
        a[np.ix_(r + r0, c + c0)] = lv.height_at(X[c], Z[r][:, None])


def reaches(lv: Level, x: float, z: float, radius: float) -> bool:
    return max(abs(x), abs(z)) + radius >= lv.half and side(lv) > 0


def least(lv: Level) -> float:
    """Smallest radius that is sure to move a few vertices. On the old grid a brush of 2–10 m would slip between them."""
    return 1.5 * step(lv)


def sculpt(st: edit.Stroke, mode, x, z, radius, strength, hardness, target=0.0, dt=1 / 60, seed=0, tip=None):
    """Like edit.sculpt, outside the map."""
    lv = st.lv
    a, radius = bind(lv), max(radius, least(lv))
    rect = edit.shape(st, "sec_height", a, step(lv), 1.5 * lv.world, mode, x, z, radius, strength, hardness, target, dt, seed, tip)
    if rect:
        join(lv, *rect)
        lv.dirty.add("secondary")
    return rect


def ramp(st: edit.Stroke, a, b, width, hardness=0.5, ends=None):
    """Like edit.ramp, outside the map. Its ends may lie on the map."""
    lv = st.lv
    h = bind(lv)
    rect = edit.slope(st, "sec_height", h, step(lv), 1.5 * lv.world, a, b, *(ends or (float(ground_at(lv, *p)) for p in (a, b))), max(width, least(lv)), hardness)
    if rect:
        join(lv, *rect)
        lv.dirty.add("secondary")
    return rect


def smooth(st: edit.Stroke, passes: int = 4):
    a = bind(st.lv)
    n = a.shape[0]
    st.touch("sec_height", 0, n, 0, n)
    if st.lv.low_sec:                           # as far in metres as on the old grid
        w = int((st.lv.n - 1) / (st.lv.low_sec - 1) * passes ** .5) | 1
        for _ in range(2):
            _box(a, w), _box(a.T, w)
        join(st.lv, 0, n, 0, n)
    for _ in range(0 if st.lv.low_sec else passes):
        a[:] = edit._blur(a)
        join(st.lv, 0, n, 0, n)
    st.lv.dirty.add("secondary")
    return 0, n, 0, n


def _box(a: np.ndarray, w: int) -> None:
    """Average of w rows in place of each row."""
    h = w // 2
    for c in range(0, a.shape[1], 512):
        q = np.pad(a[:, c:c + 512].astype(np.float64), ((h + 1, h), (0, 0)), mode="edge").cumsum(0)
        a[:, c:c + 512] = (q[w:] - q[:-w]) / w


def follow_edges(st: edit.Stroke, metres: float):
    """Draws the surroundings to the map: full at its edge, fading out with distance."""
    lv = st.lv
    a, s = bind(lv), step(lv)
    n = a.shape[0]
    st.touch("sec_height", 0, n, 0, n)
    p = np.arange(n) * s - 1.5 * lv.world
    q = np.clip(p, -lv.half, lv.half)
    for r in range(0, n, 512):                  # a fine grid has 150 million points
        z = np.s_[r:r + 512]
        k = np.clip(1 - np.hypot((p - q)[None], (p - q)[z][:, None]) / max(metres, 1e-3), 0, 1)
        k = k * k * (3 - 2 * k)
        a[z] += ((lv.height_at(q, q[z][:, None]) - a[z]) * k).astype(np.float32)
    lv.dirty.add("secondary")
    return 0, n, 0, n


# ---------------------------------------------------------------- colour and roughness
def load(lv: Level) -> None:
    """Pictures of the surroundings. A missing tile gets the average colour of the map."""
    lv.sec_color = np.empty((3 * PX, 3 * PX, 3), np.uint8)
    lv.sec_color[:] = lv.color[::16, ::16].reshape(-1, 3).mean(0).round()
    lv.sec_low = np.empty_like(lv.sec_color)
    lv.sec_low[:] = LOW[1]
    for i, (x, z) in enumerate(SEC_COLOR_ORDER):
        box = np.s_[(z + 1) * PX:(z + 2) * PX, (x + 1) * PX:(x + 2) * PX]
        for a, folder in ((lv.sec_color, "Colormaps"), (lv.sec_low, "LowDetailmaps")):
            img = _tile(lv, folder, i)
            if img is not None:
                a[box] = _resize(img, PX)


def _tile(lv: Level, folder: str, i: int) -> np.ndarray | None:
    """Source picture of a tile. A few maps have only the compiled one: turned, and with the light painted in."""
    f = lv.path / "Editor" / folder / f"tx_s{i}.dds"
    if f.exists():
        return dds.read(f)[..., :3]
    f = lv.path / folder / f"tx_s{i}.dds"
    if not f.exists():
        return None
    from .compiler import TURNS, light
    img = np.rot90(dds.read(f)[..., :3], -TURNS[i])
    if folder == "Colormaps":
        img = (img / np.maximum(sum(light(lv)), .05)).clip(0, 255)
    return np.ascontiguousarray(img).astype(np.uint8)


def tile(i: int) -> tuple[int, int]:
    """Row and column of tile tx_s{i} in the common picture."""
    x, z = SEC_COLOR_ORDER[i]
    return z + 1, x + 1


def tile_name(lv: Level, x: float, z: float) -> str:
    """Name of the files with the ground at this place, without _1 and _2 of the Detailmaps."""
    if max(abs(x), abs(z)) <= lv.half:
        c, r = (int(np.clip((v + lv.half) / lv.world * lv.tiles, 0, lv.tiles - 1)) for v in (x, z))
        return f"tx{c:02d}x{r:02d}"
    k = tuple(int(np.clip(np.floor(v / lv.world + .5), -1, 1)) for v in (x, z))
    return f"tx_s{SEC_COLOR_ORDER.index(k)}" if k in SEC_COLOR_ORDER else ""


def changed(lv: Level) -> set[int]:
    """Numbers of the tiles with unsaved painting."""
    t = lv.dirty_tiles["sec_color"] | lv.dirty_tiles["sec_low"]
    return {i for i in range(8) if tile(i) in t}


def save(lv: Level, bk: Backup) -> None:
    for i in range(8):
        r, c = tile(i)
        box = np.s_[r * PX:(r + 1) * PX, c * PX:(c + 1) * PX]
        for name, folder, alpha in (("sec_color", "Colormaps", 255), ("sec_low", "LowDetailmaps", 0)):
            if (r, c) in lv.dirty_tiles[name]:
                dds.write32(bk.keep(lv.path / "Editor" / folder / f"tx_s{i}.dds"), getattr(lv, name)[box], alpha)


def _outside(lv: Level, X, Z) -> np.ndarray:
    return ~((np.abs(X)[None] < lv.half) & (np.abs(Z)[:, None] < lv.half))


def _apply(st: edit.Stroke, r0, r1, c0, c1, a, layer=None, texture=None, tint=None) -> None:
    lv = st.lv
    mix = lambda dst, src: np.floor(dst + (src - dst) * a[..., None] + edit._rng.random(a.shape, np.float32)[..., None] * .9998).clip(0, 255).astype(np.uint8)
    if layer is not None:
        st.touch("sec_low", r0, r1, c0, c1)
        q = lv.sec_low[r0:r1, c0:c1]
        q[:] = mix(q, LOW[lv.layers[layer].low_detail if lv.layers[layer].low_detail in (1, 2) else 0].astype(np.float32))
        lv.mark_px("sec_low", r0, r1, c0, c1)
    if texture is not None or tint is not None:
        st.touch("sec_color", r0, r1, c0, c1)
        q = lv.sec_color[r0:r1, c0:c1]
        if texture is not None:                          # the same size on the ground as on the map, so much smaller in pixels
            from PIL import Image
            k = lv.world / PX / lv.px
            h, w = (max(round(v / k), 1) for v in texture.shape[:2])
            t = np.asarray(Image.fromarray(texture).resize((w, h), Image.BOX))
            src = t[np.ix_((np.arange(r0, r1) - PX) % h, (np.arange(c0, c1) - PX) % w)].astype(np.float32)
        else:
            src = np.array(tint, np.float32)
        q[:] = mix(q, src)
        lv.mark_px("sec_color", r0, r1, c0, c1)


def paint(st: edit.Stroke, x, z, radius, strength, hardness, layer=None, texture=None, tint=None, mask=None, tip=None):
    """Like edit.paint, outside the map. A detail layer leaves its low detail type here."""
    lv = st.lv
    s, half = lv.world / PX, 1.5 * lv.world
    w = edit._window(3 * PX, s, half, x, z, edit._reach(radius, tip), True)
    if w is None:
        return None
    r0, r1, c0, c1, d = w
    X, Z = (np.arange(c0, c1) + 0.5) * s - half, (np.arange(r0, r1) + 0.5) * s - half
    a = edit._weight(w, s, half, x, z, radius, hardness, True, tip) * float(np.clip(strength, 0, 1)) * _outside(lv, X, Z)
    if mask is not None:
        a = a * mask(X, Z)
    if not a.any():
        return None
    _apply(st, r0, r1, c0, c1, a, layer, texture, tint)
    return r0, r1, c0, c1


def paint_everywhere(st: edit.Stroke, mask=None, layer=None, texture=None, tint=None) -> int:
    """Paints all the surroundings where the mask allows. Returns the percentage painted."""
    lv, done = st.lv, 0.0
    s, half = lv.world / PX, 1.5 * lv.world
    for i in range(8):
        r, c = (PX * v for v in tile(i))
        X, Z = (np.arange(c, c + PX) + 0.5) * s - half, (np.arange(r, r + PX) + 0.5) * s - half
        a = mask(X, Z) if mask else np.ones((PX, PX), np.float32)
        if a.any():
            _apply(st, r, r + PX, c, c + PX, a, layer, texture, tint)
            done += float(a.mean())
    return round(100 * done / 8)


def picture(lv: Level, img: np.ndarray, metres: float | None = None) -> np.ndarray:
    """Colours of the whole 3 x 3 area made from an image, row 0 in the south like the image. Without metres it is stretched over the area,
    with them it is a texture repeated every so many metres, from the corner of the map."""
    from PIL import Image
    if metres is None:
        return np.asarray(Image.fromarray(img).resize((3 * PX, 3 * PX), Image.LANCZOS))
    k = metres / lv.world * PX
    w, h = max(round(k), 1), max(round(k * img.shape[0] / img.shape[1]), 1)
    t = np.asarray(Image.fromarray(img).resize((w, h), Image.BOX if w < img.shape[1] else Image.BICUBIC))
    return t[np.ix_((np.arange(3 * PX) - PX) % h, (np.arange(3 * PX) - PX) % w)]


def put_picture(st: edit.Stroke, a: np.ndarray, blend: float = 0.0) -> None:
    """Gives the surroundings the colours of picture(). blend: metres from the edge of the map over which its own colours fade into them."""
    lv, n = st.lv, 3 * PX
    a = a.astype(np.float32)
    if blend > 0:
        s = lv.world / PX
        p = (np.arange(n) + .5) * s - 1.5 * lv.world
        q = np.clip(p, -lv.half, lv.half)                    # the nearest point of the map
        d = np.hypot((p - q)[None], (p - q)[:, None])
        i = np.clip(((q + lv.half) / lv.px).astype(int), 0, lv.color.shape[0] - 1)
        k = np.clip(d / blend, 0, 1)
        k = (k * k * (3 - 2 * k))[..., None]
        a = lv.color[np.ix_(i, i)] * (1 - k) + a * k
    out = a.round().clip(0, 255).astype(np.uint8)
    for i in range(8):
        r, c = (PX * v for v in tile(i))
        st.touch("sec_color", r, r + PX, c, c + PX)
        lv.sec_color[r:r + PX, c:c + PX] = out[r:r + PX, c:c + PX]
        lv.mark_px("sec_color", r, r + PX, c, c + PX)


def at(lv: Level, x: float, z: float) -> tuple[int, int]:
    k = lambda v: int(np.clip((v + 1.5 * lv.world) / lv.world * PX, 0, 3 * PX - 1))
    return k(z), k(x)


def type_at(lv: Level, x: float, z: float) -> int:
    r, _, b = lv.sec_low[at(lv, x, z)].astype(int)
    return 0 if max(r, b) < 100 else 1 if r >= b else 2


# ---------------------------------------------------------------- the low detail texture
def low_texture(lv: Level, game: Path) -> np.ndarray | None:
    """Red, green and blue channel: rock from above, rock on slopes, flat ground."""
    if lv.low_texture is not None:
        return lv.low_texture
    for f in (lv.path / LOW_FILE, Path(game) / DEFAULT_LOW):
        if f.exists():
            return dds.read(f)[..., :3]
    return None


def channel(first: np.ndarray, second: np.ndarray | None = None, share: float = 0.0, contrast: float = 1.0, even: bool = True, size: int = 512) -> np.ndarray:
    """One channel from a detail texture, or from two mixed. The game multiplies the ground colour by twice this value, so with an average
    of one half (even) the ground keeps its brightness."""
    from PIL import Image
    grey = lambda a: np.asarray(Image.fromarray(a[..., :3]).convert("L").resize((size, size), Image.BILINEAR), np.float32)
    g = grey(first)
    if second is not None and share > 0:
        g = g * (1 - share) + grey(second) * share
    m = float(g.mean())
    return np.rint((g - m) * contrast + (127.5 if even else m)).clip(0, 255).astype(np.uint8)


def dump_low(rgb: np.ndarray) -> bytes:
    """16 bits, five mipmaps: with any other number the ground turns black in the game."""
    h, w = rgb.shape[:2]
    top = struct.pack("<4s7I44x", b"DDS ", 124, 0xA1007, h, w, w * h * 2, 0, 5)
    top += struct.pack("<8I", 32, 0x40, 0, 16, 0xF800, 0x7E0, 0x1F, 0) + struct.pack("<5I", 0x401008, 0, 0, 0, 0)
    for a in dds.halves(rgb)[:5]:
        q = np.rint(a * (31 / 255, 63 / 255, 31 / 255)).astype("<u2")
        top += ((q[..., 0] << 11) | (q[..., 1] << 5) | q[..., 2]).astype("<u2").tobytes()
    return top


def tiling(lv: Level) -> tuple[tuple[float, float], float]:
    if lv.far_tiling is not None:
        return lv.far_tiling
    t = _read(lv.path / "Terrain.con")
    a = re.search(r"(?i)terrain\.farSideTiling\s+([\d.]+)/([\d.]+)", t)
    b = re.search(r"(?i)terrain\.farTopTilingHi\s+([\d.]+)", t)
    return (float(a[1]), float(a[2])) if a else TILING[0], float(b[1]) if b else TILING[1]


def save_low(lv: Level, bk: Backup) -> None:
    """The texture and its size, if they were changed."""
    p = lv.path
    if lv.low_texture is not None:
        bk.keep(p / LOW_FILE).write_bytes(dump_low(lv.low_texture))
    if lv.low_recipe is not None:
        f = p / RECIPE
        f.parent.mkdir(parents=True, exist_ok=True)
        bk.keep(f).write_text(json.dumps(lv.low_recipe), "utf-8")
    if lv.far_tiling is not None:
        (sx, sy), top = lv.far_tiling
        for f, a, b in ((p / "Terrain.con", r"terrain\.farSideTiling", r"terrain\.farTopTilingHi"),
                        (p / "Editor/GroundProperties.con", r"MiscGroundProperties\.SetFarSideTiling", r"MiscGroundProperties\.SetFarTopTilingHi")):
            t = _read(f)
            if t:
                t = _sub(_sub(t, rf"({a}[ \t]+)[^\r\n]+", f"{sx:g}/{sy:g}"), rf"({b}[ \t]+)[^\r\n]+", f"{top:g}")
                bk.keep(f).write_bytes(t.encode("latin-1"))
    lv.low_texture = lv.low_recipe = lv.far_tiling = None


def recipe(lv: Level) -> dict:
    if lv.low_recipe is not None:
        return lv.low_recipe
    try:
        return dict(json.loads((lv.path / RECIPE).read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        return {}
