"""Shapes of the brush: pictures (alpha or shades of grey) and Photoshop brush files (.abr)."""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

PICTURES = (".png", ".tga", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff", ".dds")
MOST = 1024                                             # pixels of the longer side that are kept


@dataclass(eq=False)
class Shape:
    """a: how strongly each place paints, 0 to 1, with row 0 at the top."""
    name: str
    a: np.ndarray
    spacing: float = 0.25                               # distance of imprints as a part of the size
    file: str = ""
    _less: list = field(default_factory=list, repr=False)

    def level(self, k: float) -> np.ndarray:
        """The picture made smaller by about k, so that a fine brush does not flicker on a coarse grid."""
        if not self._less:
            self._less.append(np.pad(self.a, 1))        # an empty rim, so that nothing smears beyond the edge
        n = max(int(math.log2(max(k, 1)) + .35), 0)
        while len(self._less) <= n and min(self._less[-1].shape) > 3:
            q = self._less[-1]
            q = np.pad(q, ((0, q.shape[0] % 2), (0, q.shape[1] % 2)))
            self._less.append(q.reshape(q.shape[0] // 2, 2, q.shape[1] // 2, 2).mean((1, 3), dtype=np.float32))
        return self._less[min(n, len(self._less) - 1)]


@dataclass(frozen=True)
class Tip:
    """A shape turned by some degrees clockwise, as one stroke uses it."""
    shape: Shape
    turn: float = 0.0

    def weight(self, dx: np.ndarray, dz: np.ndarray, radius: float, step: float) -> np.ndarray:
        """dx, dz: metres from the middle of the brush (they broadcast), step: metres between them."""
        h, w = self.shape.a.shape
        a = self.shape.level(max(h, w) * step / (2 * radius))
        c, s = math.cos(math.radians(self.turn)), math.sin(math.radians(self.turn))
        k = max(h, w) / (2 * radius)                    # the longer side fits the circle of the brush
        x, y = (dx * c - dz * s) * k + w / 2, h / 2 - (dx * s + dz * c) * k
        H, W = a.shape
        u, v = (x + 1) * W / (w + 2) - .5, (y + 1) * H / (h + 2) - .5
        on = (u >= 0) & (v >= 0) & (u < W - 1) & (v < H - 1)
        u, v = np.where(on, u, 0), np.where(on, v, 0)
        i, j = v.astype(np.int32), u.astype(np.int32)
        fu, fv = u - j, v - i
        out = (a[i, j] * (1 - fu) + a[i, j + 1] * fu) * (1 - fv) + (a[i + 1, j] * (1 - fu) + a[i + 1, j + 1] * fu) * fv
        return np.where(on, out, 0).astype(np.float32)


def _shape(name: str, a: np.ndarray, spacing: float = 0.25, file: str = "") -> Shape | None:
    """Cuts off the empty rim and keeps the size reasonable."""
    from PIL import Image
    a = np.asarray(a, np.float32)
    on = np.argwhere(a > .004)
    if not len(on):
        return None
    (r0, c0), (r1, c1) = on.min(0), on.max(0) + 1
    a = a[r0:r1, c0:c1]
    k = max(a.shape) / MOST
    if k > 1:
        a = np.asarray(Image.fromarray(a).resize((max(int(a.shape[1] / k), 1), max(int(a.shape[0] / k), 1)), Image.BOX))
    return Shape(name, np.ascontiguousarray(a), float(np.clip(spacing, .02, 4)), file)


def picture(path: Path) -> list[Shape]:
    """The alpha channel, or the shades of grey: what differs from the rim paints."""
    from PIL import Image
    from . import dds
    if path.suffix.lower() == ".dds":
        im = Image.fromarray(dds.read(path))
    else:
        im = Image.open(path)
        im.load()
    if im.mode.startswith("I") or im.mode == "F":
        g = np.asarray(im, np.float32)
        g = (g - g.min()) / max(float(np.ptp(g)), 1e-6)
    else:
        q = np.asarray(im.convert("RGBA"), np.float32) / 255
        g = q[..., 3] if np.ptp(q[..., 3]) > .02 else q[..., :3] @ np.float32([.299, .587, .114])
        if np.ptp(q[..., 3]) > .02:
            return [s for s in [_shape(path.stem, g, file=str(path))] if s]
    rim = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    g = 1 - g if np.median(rim) > .5 else g              # black on white, as brushes are drawn for Photoshop
    return [s for s in [_shape(path.stem, g, file=str(path))] if s]


# ---------------------------------------------------------------- Photoshop
def _unpack(b: bytes, h: int, row: int) -> bytes:
    """PackBits, with the lengths of the rows before the data."""
    n = struct.unpack_from(f">{h}H", b)
    out, p = bytearray(), 2 * h
    for size in n:
        end, line = p + size, bytearray()
        while p < end:
            c = b[p]
            p += 1
            if c < 128:
                line += b[p:p + c + 1]
                p += c + 1
            elif c > 128:
                line += b[p:p + 1] * (257 - c)
                p += 1
        out += line[:row].ljust(row, b"\0")
        p = end
    return bytes(out)


def _sampled(b: bytes, p: int, end: int) -> np.ndarray | None:
    """The picture after its position (four long numbers), depth and compression."""
    top, left, bottom, right = struct.unpack_from(">4i", b, p)
    depth, packed = struct.unpack_from(">hB", b, p + 16)
    h, w, k = bottom - top, right - left, depth // 8
    if not (0 < h <= 20000 and 0 < w <= 20000 and k in (1, 2)):
        return None
    raw = b[p + 19:end]
    raw = _unpack(raw, h, w * k) if packed else raw[:h * w * k]
    if len(raw) < h * w * k:
        return None
    return np.frombuffer(raw, ">u2" if k == 2 else np.uint8).reshape(h, w).astype(np.float32) / (65535 if k == 2 else 255)


def _text(b: bytes, p: int) -> str:
    n = struct.unpack_from(">I", b, p)[0]
    return b[p + 4:p + 4 + 2 * min(n, 400)].decode("utf-16-be", "replace").rstrip("\0")


def _described(b: bytes) -> dict[str, tuple[str, float]]:
    """key of the picture -> (name, spacing), from the block with the settings of the brushes."""
    out, name, gap = {}, "", .25
    for m in re.finditer(rb"Nm  TEXT|SpcnUntF#Prc|sampledDataTEXT", b):
        if m[0].startswith(b"Nm"):
            name = _text(b, m.end())
        elif m[0].startswith(b"Spcn"):
            gap = struct.unpack_from(">d", b, m.end())[0] / 100
        else:
            out.setdefault(_text(b, m.end()), (name.split("=")[-1] if name.startswith("$$$") else name, gap))
    return out


def photoshop(path: Path) -> list[Shape]:
    """All brushes of an .abr file that have a picture. Round ones, described only by numbers, are left out."""
    b, out = Path(path).read_bytes(), []
    version, count = struct.unpack_from(">hh", b)
    if version in (1, 2):
        p = 4
        for i in range(count):
            kind, size = struct.unpack_from(">hi", b, p)
            q, end = p + 6, p + 6 + size
            p = end
            if kind != 2:
                continue
            gap, name = struct.unpack_from(">h", b, q + 4)[0] / 100, ""
            q += 6
            if version == 2:
                name = _text(b, q)
                q += 4 + 2 * struct.unpack_from(">I", b, q)[0]
            a = _sampled(b, q + 9, end)                 # after smoothing and the position in short numbers
            s = a is not None and _shape(name or f"{path.stem} {i + 1}", a, gap, str(path))
            if s:
                out.append(s)
        return out
    if version not in (6, 7, 9, 10):
        raise ValueError(f"{path.name}: this version of the format ({version}) is not supported")
    blocks, p = {}, 4
    while p + 12 <= len(b) and b[p:p + 4] == b"8BIM":
        n = struct.unpack_from(">I", b, p + 8)[0]
        blocks[b[p + 4:p + 8]] = b[p + 12:p + 12 + n]
        p += 12 + n + (-n) % 4
        if p < len(b) and b[p:p + 4] != b"8BIM":         # some files do not fill up to four
            p -= (-n) % 4
    s, told, p = blocks.get(b"samp", b""), _described(blocks.get(b"desc", b"")), 0
    while p + 4 < len(s):
        n = struct.unpack_from(">I", s, p)[0]
        q, end = p + 4, p + 4 + n
        p = end + (-n) % 4
        key = s[q + 1:q + 1 + s[q]].decode("latin-1") if q < len(s) else ""
        a = _sampled(s, q + (47 if count == 1 else 301), end) if n > 320 or count == 1 and n > 66 else None
        name, gap = told.get(key, ("", .25))
        k = a is not None and _shape(name or f"{path.stem} {len(out) + 1}", a, gap, str(path))
        if k:
            out.append(k)
    return out


def load(path: str | Path) -> list[Shape]:
    path = Path(path)
    try:
        out = photoshop(path) if path.suffix.lower() == ".abr" else picture(path)
    except (OSError, struct.error, IndexError, SyntaxError) as e:
        raise ValueError(f"Cannot read {path.name}: {e}") from None
    if not out:
        raise ValueError(f"{path.name} has no brush with a shape of its own")
    return out


def folder(path: Path) -> tuple[list[Shape], list[str]]:
    """All brushes from the folder with the user's files, and what could not be read."""
    out, bad = [], []
    for f in sorted(path.glob("*")) if path.is_dir() else ():
        if f.suffix.lower() in (*PICTURES, ".abr"):
            try:
                out += load(f)
            except ValueError as e:
                bad.append(str(e))
    return out, bad


def ready() -> list[Shape]:
    """A few shapes that come with the program."""
    n = 256
    g = (np.arange(n) + .5) / n * 2 - 1
    X, Y = np.meshgrid(g, g)
    R = np.hypot(X, Y)

    def noise(seed: int, sizes) -> np.ndarray:
        from PIL import Image
        rng, out = np.random.default_rng(seed), np.zeros((n, n), np.float32)
        for k, w in sizes:
            out += w * np.asarray(Image.fromarray(rng.random((k, k), np.float32)).resize((n, n), Image.BICUBIC))
        return (out - out.min()) / np.ptp(out)
    rim = np.clip((1 - R) * 3, 0, 1)
    soft = lambda a, lo, hi: np.clip((a - lo) / (hi - lo), 0, 1)
    one = lambda a: a / a.max()
    ridge = 1 - np.abs(noise(5, ((5, 1), (11, .5), (24, .25))) * 2 - 1)
    return [s for s in (
        _shape("Square", np.clip((1 - np.maximum(abs(X), abs(Y))) * 12, 0, 1)),
        _shape("Rough edge", soft(1 - R + (noise(1, ((9, 1), (20, .6), (44, .4))) - .5) * .7, .12, .35), .2),
        _shape("Blotches", soft(noise(2, ((10, 1), (22, .5))), .5, .68) * rim, .5),
        _shape("Fine grains", soft(noise(3, ((64, 1), (128, .6))), .6, .78) * rim, .4),
        _shape("Rocky", one(noise(4, ((6, 1), (13, .6), (29, .35), (61, .2))) ** 1.6 * rim), .5),
        _shape("Ridges", one(ridge ** 5 * rim), .6)) if s]
