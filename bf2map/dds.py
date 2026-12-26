"""Tekstury DDS: zapis nieskompresowany 32-bit (format folderu Editor/) i odczyt dowolnych."""
from __future__ import annotations

import io
import struct
from pathlib import Path

import numpy as np
from PIL import Image



def read(src: str | Path | bytes) -> np.ndarray:
    """Zwraca obraz RGBA uint8 (wiersze w kolejności pliku)."""
    data = src if isinstance(src, bytes) else Path(src).read_bytes()
    if data[:4] != b"DDS ":
        raise ValueError("This is not a DDS file")
    h, w = struct.unpack_from("<2I", data, 12)
    flags, _, bits, rm, gm, bm, _ = struct.unpack_from("<7I", data, 80)
    if flags & 0x40 and bits == 32 and (rm, gm, bm) == (0xFF0000, 0xFF00, 0xFF):
        bgra = np.frombuffer(data, np.uint8, w * h * 4, 128).reshape(h, w, 4)
        return bgra[..., [2, 1, 0, 3]].copy()
    if flags & 0x40 and bits == 16 and gm == 0x7E0:
        v = np.frombuffer(data, "<u2", w * h, 128).reshape(h, w).astype(np.uint32)
        r, g, b = (v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31
        return np.stack([r, g, b, np.full_like(r, 255)], -1).astype(np.uint8)
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGBA")).copy()


def read_small(path: str | Path, limit: int = 256) -> np.ndarray:
    """RGBA z pierwszej mipmapy nie większej niż limit. Dużo szybsze od rozpakowania całej tekstury."""
    data = Path(path).read_bytes()
    if data[:4] != b"DDS ":
        raise ValueError("This is not a DDS file")
    h, w = struct.unpack_from("<2I", data, 12)
    mips = struct.unpack_from("<I", data, 28)[0]
    flags, code = struct.unpack_from("<I4s", data, 80)
    unit = {b"DXT1": 8, b"DXT3": 16, b"DXT5": 16}.get(code) if flags & 4 else None
    p, k = 128, 0
    if unit:
        while max(h, w) > limit and k + 1 < mips and min(h, w) > 4:
            p += ((w + 3) // 4) * ((h + 3) // 4) * unit
            h, w, k = max(h // 2, 1), max(w // 2, 1), k + 1
        size = ((w + 3) // 4) * ((h + 3) // 4) * unit
        if k and p + size <= len(data):
            head = bytearray(data[:128])
            struct.pack_into("<2I", head, 12, h, w)
            struct.pack_into("<I", head, 28, 1)
            data = bytes(head) + data[p:p + size]
    img = read(data)
    while max(img.shape[:2]) > limit * 2:
        img = img[::2, ::2]
    return np.ascontiguousarray(img)


def leaf_mips(img: np.ndarray, ref: float) -> list[np.ndarray]:
    """Pomniejszenia tekstury z dziurami, bez pierwszego poziomu.

    Zwykłe uśrednianie rozlewa przezroczystość, więc daleka gałąź robi się pełnym kwadratem albo znika. Tu każdy poziom ma
    tyle samo widocznych pikseli co oryginał, a kolor liczę tylko z widocznych, żeby liście nie dostawały jasnych obwódek.
    """
    a = img[..., 3:].astype(np.float32) / 255
    rgb = img[..., :3].astype(np.float32)
    want, out = float((a > ref).mean()), []
    while max(a.shape[:2]) > 1:
        h, w = max(a.shape[0] // 2, 1), max(a.shape[1] // 2, 1)
        ky, kx = a.shape[0] // h, a.shape[1] // w
        cut = lambda q: q[:h * ky, :w * kx].reshape(h, ky, w, kx, -1).mean((1, 3))
        weight = a + 0.1                                   # reszta koloru tła przygasza dalekie liście, jak w grze
        rgb, a = cut(rgb * weight) / cut(weight), cut(a)
        s = 1.0
        if 0 < want < 1 and h * w >= 16:
            edge = float(np.quantile(a, 1 - want))
            s = float(np.clip(ref / max(edge, 1e-3), 0.5, 6.0))
        out.append(np.ascontiguousarray(np.concatenate([rgb, np.clip(a * s, 0, 1) * 255], -1).round().astype(np.uint8)))
    return out


def _dxt1(rgb: np.ndarray) -> bytes:
    """Kompresja DXT1: skrajne kolory bloku wzdłuż przekątnej jego zakresu."""
    h, w = rgb.shape[:2]
    b = rgb[:h // 4 * 4, :w // 4 * 4].astype(np.float32).reshape(h // 4, 4, w // 4, 4, 3).transpose(0, 2, 1, 3, 4)
    b = b.reshape(-1, 16, 3)
    mean = b.mean(1, keepdims=True)
    d = b - mean
    cov = np.einsum("nij,nik->njk", d, d)
    ax = np.ones((len(b), 3), np.float32) + cov[:, 1] * 1e-3
    for _ in range(4):                                       # główna oś kolorów bloku
        ax = np.einsum("njk,nk->nj", cov, ax)
        ax /= np.maximum(np.abs(ax).max(1, keepdims=True), 1e-6)
    ax /= np.maximum(np.linalg.norm(ax, axis=1, keepdims=True), 1e-6)
    t = np.einsum("nij,nj->ni", d, ax)
    ends = mean[:, 0, None] + np.stack([t.max(1), t.min(1)], 1)[..., None] * ax[:, None]
    q = np.clip(np.rint(ends * (31, 63, 31) / 255), 0, (31, 63, 31)).astype(np.uint32)
    c = (q[..., 0] << 11) | (q[..., 1] << 5) | q[..., 2]
    swap = c[:, 0] < c[:, 1]
    c[swap], q[swap] = c[swap][:, ::-1], q[swap][:, ::-1]
    e = q * (255 / np.array([31, 63, 31]))
    pal = np.stack([e[:, 0], e[:, 1], (2 * e[:, 0] + e[:, 1]) / 3, (e[:, 0] + 2 * e[:, 1]) / 3], 1)
    idx = ((b[:, :, None] - pal[:, None]) ** 2).sum(-1).argmin(-1).astype(np.uint32)
    idx[c[:, 0] == c[:, 1]] = 0
    out = np.empty((len(b), 2), "<u4")
    out[:, 0] = c[:, 0] | (c[:, 1] << 16)
    out[:, 1] = (idx << (2 * np.arange(16, dtype=np.uint32))).sum(1, dtype=np.uint32)
    return out.tobytes()


def write_dxt1(path: str | Path, rgb: np.ndarray) -> None:
    """DXT1 bez mipmap, jak minimapy w PR."""
    h, w = rgb.shape[:2]
    head = struct.pack("<4s7I44x", b"DDS ", 124, 0x81007, h, w, h * w // 2, 0, 0)
    head += struct.pack("<2I4s5I", 32, 4, b"DXT1", 0, 0, 0, 0, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    data = b"".join(_dxt1(rgb[i:i + 256]) for i in range(0, h, 256))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(head + data)


def bytes32(rgb: np.ndarray, alpha: int = 255) -> bytes:
    """RGB as X8R8G8B8 without mipmaps, as BF2Editor writes its sources."""
    h, w = rgb.shape[:2]
    head = struct.pack("<4s7I44x", b"DDS ", 124, 0x1007, h, w, 0, 0, 0)
    head += struct.pack("<8I", 32, 0x41, 0, 32, 0xFF0000, 0xFF00, 0xFF, 0xFF000000)
    head += struct.pack("<5I", 0x1002, 0, 0, 0, 0)
    assert len(head) == 128
    out = np.empty((h, w, 4), np.uint8)
    out[..., :3] = rgb[..., ::-1]
    out[..., 3] = alpha
    return head + out.tobytes()


def write32(path: str | Path, rgb: np.ndarray, alpha: int = 255) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes32(rgb, alpha))


def head(w: int, h: int, code: bytes, mips: int, size: int) -> bytes:
    """Header of a compressed texture, field by field like BF2Editor's."""
    return (struct.pack("<4s7I44x", b"DDS ", 124, 0xA1007 if mips > 1 else 0x81007, h, w, size, 0, mips if mips > 1 else 0)
            + struct.pack("<2I4s5I", 32, 4, code, 0, 0, 0, 0, 0) + struct.pack("<5I", 0x401008 if mips > 1 else 0x1000, 0, 0, 0, 0))


def halves(img: np.ndarray) -> list[np.ndarray]:
    """The image and all its halves down to one pixel."""
    out = [img.astype(np.float32)]
    while max(out[-1].shape[:2]) > 1:
        a = out[-1]
        a = a[: a.shape[0] // 2 * 2 or 1, : a.shape[1] // 2 * 2 or 1]
        a = (a[::2] + a[1::2]) / 2 if a.shape[0] > 1 else a
        out.append((a[:, ::2] + a[:, 1::2]) / 2 if a.shape[1] > 1 else a)
    return out


def _full(a: np.ndarray) -> np.ndarray:
    """Pads to whole 4 × 4 blocks by repeating the last pixels."""
    h, w = a.shape[:2]
    return np.pad(a, ((0, -h % 4), (0, -w % 4), (0, 0)), "edge") if h % 4 or w % 4 else a


def dxt1_mips(rgb: np.ndarray, levels: int) -> bytes:
    h, w = rgb.shape[:2]
    return head(w, h, b"DXT1", levels, w * h // 2) + b"".join(_dxt1(_full(a)) for a in halves(rgb[..., :3])[:levels])


def _alpha(a: np.ndarray) -> np.ndarray:
    """The 8-byte alpha half of DXT5 blocks."""
    h, w = a.shape
    b = a.reshape(h // 4, 4, w // 4, 4).transpose(0, 2, 1, 3).reshape(-1, 16)
    hi, lo = np.rint(b.max(1)), np.rint(b.min(1))
    span = np.maximum(hi - lo, 1)
    k = np.rint((hi[:, None] - b) / span[:, None] * 7).clip(0, 7).astype(np.uint64)
    code = np.array([0, 2, 3, 4, 5, 6, 7, 1], np.uint64)[k.astype(int)]
    code[hi == lo] = 0
    bits = (code << (3 * np.arange(16, dtype=np.uint64))).sum(1, dtype=np.uint64)
    return (hi.astype(np.uint64) | (lo.astype(np.uint64) << np.uint64(8)) | (bits << np.uint64(16))).astype("<u8")


def dxt5_block(rgba: np.ndarray) -> bytes:
    a = _full(np.asarray(rgba, np.float32))
    c = np.frombuffer(b"".join(_dxt1(a[i:i + 256, :, :3]) for i in range(0, len(a), 256)), "<u8")
    return np.stack([_alpha(a[..., 3]), c], 1).tobytes()


def dxt5_chain(path: str | Path) -> list[tuple[bytes, int, int]]:
    """[(DXT5 blocks, width, height)] of every mipmap. DXT5 files are copied without loss."""
    data = Path(path).read_bytes()
    h, w = struct.unpack_from("<2I", data, 12)
    mips, (flags, code) = max(struct.unpack_from("<I", data, 28)[0], 1), struct.unpack_from("<I4s", data, 80)
    out, p = [], 128
    if flags & 4 and code == b"DXT5":
        a, b = w, h
        for _ in range(mips):
            n = max((a + 3) // 4, 1) * max((b + 3) // 4, 1) * 16
            if p + n > len(data):
                break
            out.append((data[p:p + n], a, b))
            p, a, b = p + n, max(a // 2, 1), max(b // 2, 1)
        if len(out) > 1 or max(w, h) <= 4:
            return out
    return [(dxt5_block(a), a.shape[1], a.shape[0]) for a in halves(read(data))]


def r5g6b5(rgb: np.ndarray) -> bytes:
    """16-bit texture without mipmaps, as in the compiled Detailmaps folder."""
    h, w = rgb.shape[:2]
    top = struct.pack("<4s7I44x", b"DDS ", 124, 0x81007, h, w, w * h * 2, 0, 0)
    top += struct.pack("<8I", 32, 0x40, 0, 16, 0xF800, 0x7E0, 0x1F, 0) + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    q = np.rint(np.asarray(rgb, np.float32) * (31 / 255, 63 / 255, 31 / 255)).astype("<u2")
    return top + ((q[..., 0] << 11) | (q[..., 1] << 5) | q[..., 2]).astype("<u2").tobytes()
