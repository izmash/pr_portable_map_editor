"""Brush shapes: pictures, Photoshop files, and how they work on the terrain and the ground."""
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bf2map import brushes as B, edit

L = np.zeros((20, 30), np.uint8)                        # an L: a long upright on the left, a foot at the bottom
L[2:18, 3:8] = 255
L[14:18, 3:27] = 200


def packbits(a: np.ndarray) -> bytes:
    rows = []
    for r in a:
        out, i = b"", 0
        while i < len(r):
            n = 1
            while i + n < len(r) and r[i + n] == r[i] and n < 128:
                n += 1
            out += bytes([(257 - n) % 256, r[i]]) if n > 1 else bytes([0, r[i]])
            i += n
        rows.append(out)
    return struct.pack(f">{len(rows)}H", *map(len, rows)) + b"".join(rows)


def text(s: str) -> bytes:
    return struct.pack(">I", len(s) + 1) + (s + "\0").encode("utf-16-be")


def old_abr(version: int, packed: bool) -> bytes:
    body = struct.pack(">ih", 0, 40) + (text("Corner") if version == 2 else b"") + b"\1" + struct.pack(">4h", 0, 0, *L.shape)
    body += struct.pack(">4ihB", 0, 0, *L.shape, 8, packed) + (packbits(L) if packed else L.tobytes())
    computed = struct.pack(">hi", 1, 14) + b"\0" * 14
    return struct.pack(">hh", version, 2) + computed + struct.pack(">hi", 2, len(body)) + body


def new_abr(minor: int, deep: bool) -> bytes:
    key = b"$1234-abcd"
    a = (L.astype(">u2") * 257).tobytes() if deep else packbits(L)
    head = (bytes([len(key)]) + key).ljust(47 if minor == 1 else 301, b"\0")
    q = head + struct.pack(">4ihB", 0, 0, *L.shape, 16 if deep else 8, not deep) + a
    samp = struct.pack(">I", len(q)) + q + b"\0" * (-len(q) % 4)
    desc = b"Nm  TEXT" + text("Corner") + b"SpcnUntF#Prc" + struct.pack(">d", 40) + b"sampledDataTEXT" + text(key.decode())
    block = lambda k, d: b"8BIM" + k + struct.pack(">I", len(d)) + d + b"\0" * (-len(d) % 4)
    return struct.pack(">hh", 6, minor) + block(b"samp", samp) + block(b"desc", desc)


@pytest.mark.parametrize("data", [old_abr(1, False), old_abr(2, True), new_abr(1, False), new_abr(2, False), new_abr(2, True)])
def test_photoshop_files(tmp_path, data):
    f = tmp_path / "set.abr"
    f.write_bytes(data)
    (s,) = B.load(f)
    assert s.a.shape == (16, 24) and np.allclose(s.a, L[2:18, 3:27] / 255, atol=.003) and s.spacing == .4
    assert s.name == ("Corner" if data[1] > 1 else "set 2")


def test_broken_files_are_told(tmp_path):
    for n, d in (("a.abr", b"\0\6\0\2garbage"), ("b.abr", b"\0"), ("c.abr", old_abr(1, False)[:60]), ("d.png", b"no"), ("e.abr", b"\0\x20\0\0")):
        (tmp_path / n).write_bytes(d)
        with pytest.raises(ValueError):
            B.load(tmp_path / n)
    out, bad = B.folder(tmp_path)
    assert out == [] and len(bad) == 5 and B.folder(tmp_path / "none") == ([], [])


def test_pictures(tmp_path):
    rgba = np.zeros((*L.shape, 4), np.uint8)
    rgba[..., 3] = L
    for n, a in (("alpha.png", rgba), ("alpha.tga", rgba), ("white.png", L), ("black.png", 255 - L), ("deep.png", L.astype(np.uint16) * 257)):
        Image.fromarray(a).save(tmp_path / n)
        (s,) = B.load(tmp_path / n)
        assert np.allclose(s.a, L[2:18, 3:27] / 255, atol=.01), n
    Image.fromarray(np.full((3000, 1500), 255, np.uint8)).save(tmp_path / "big.png")
    big = np.zeros((3000, 1500), np.uint8)
    big[1:-1, 1:-1] = 255
    Image.fromarray(big).save(tmp_path / "big.png")
    assert max(B.load(tmp_path / "big.png")[0].a.shape) == B.MOST


def test_weight_follows_position_and_rotation():
    s = B.Shape("L", L[2:18, 3:27].astype(np.float32) / 255)
    at = lambda x, z, turn: float(B.Tip(s, turn).weight(np.array([x]), np.array([z]), 12.0, .1)[0])   # 1 m = 1 pixel
    assert at(-10, 6, 0) > .95 and at(10, 6, 0) == 0 and at(10, -6, 0) > .7 and at(-14, 0, 0) == 0
    for turn in (90, 215):                              # clockwise as seen from above, x to the right and z up
        c, q = np.cos(np.radians(turn)), np.sin(np.radians(turn))
        for x, z in ((-10, 6), (10, 6), (10, -6)):
            assert abs(at(x * c + z * q, -x * q + z * c, turn) - at(x, z, 0)) < .02
    g = np.arange(-15, 15, .25)
    fine = B.Tip(s, 30).weight(g[None], g[:, None], 12.0, .25).sum() * .25 ** 2
    g = np.arange(-15, 15.1, 3)
    coarse = B.Tip(s, 30).weight(g[None], g[:, None], 12.0, 3.0).sum() * 9
    assert .8 < coarse / fine < 1.2                      # the same amount on a coarse grid


def test_strokes():

    n = 128
    lv = SimpleNamespace(height=np.full((n + 1, n + 1), 50, np.float32), n=n + 1, scale=2.0, half=float(n), dirty=set(), dirty_tiles={},
                         color=np.zeros((n * 2, n * 2, 3), np.uint8), px=1.0, mark_px=lambda *a: None)
    tip = B.Tip(next(s for s in B.ready() if s.name == "Square"), 45)
    st = edit.Stroke(lv)
    r0, r1, c0, c1 = edit.sculpt(st, "raise", 0, 0, 20, 4, 0, dt=.25, tip=tip)
    h = lv.height - 50
    mid = n // 2
    assert abs(h[mid, mid] - 1) < .01 and h[mid + 13, mid] > .5 and h[mid + 8, mid + 8] < .2       # its corners look north and east
    assert h[r0:r1, c0:c1].sum() == h.sum()
    edit.paint(st, 0, 0, 20, .5, 0, tint=(200, 100, 0), tip=tip)
    assert abs(int(lv.color[n, n, 0]) - 100) <= 1 and lv.color[n + 26, n, 0] > 30 and lv.color[n + 18, n + 18, 0] < 30
    st.finish().apply(True)
    assert (lv.height == 50).all() and not lv.color.any()


def test_ready_shapes():
    S = B.ready()
    assert len(S) == 6 and all(0 <= s.a.min() and .9 < s.a.max() <= 1.001 and .02 < s.a.mean() < .99 for s in S)
