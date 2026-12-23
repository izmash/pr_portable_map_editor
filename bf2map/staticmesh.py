"""Odczyt i zapis plików .staticmesh silnika Refractor 2 (Battlefield 2 / Project Reality)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .i18n import _t

# Rozmiar (w bajtach) typów atrybutów wierzchołka D3DDECLTYPE
_TYPE_SIZE = {0: 4, 1: 8, 2: 12, 3: 16, 4: 4}
USAGE_POSITION, USAGE_NORMAL, USAGE_TANGENT = 0, 3, 6
FLAG_UNUSED = 255


@dataclass
class Attrib:
    flag: int
    offset: int
    vartype: int
    usage: int


@dataclass
class Material:
    alphamode: int
    fx: bytes
    technique: bytes
    maps: list[bytes]
    vstart: int
    istart: int
    inum: int
    vnum: int
    tail: bytes          # 8 bajtów o nieznanym znaczeniu, zachowywane bez zmian
    bmin: np.ndarray
    bmax: np.ndarray


@dataclass
class Lod:
    bmin: np.ndarray
    bmax: np.ndarray
    nodes: np.ndarray    # (n, 16) float32
    materials: list[Material] = field(default_factory=list)
    mid: bytes = b""     # tylko wersje 4 i 6: trzy liczby po pudełku


@dataclass
class StaticMesh:
    head: bytes
    attribs: list[Attrib]
    vertformat: int
    stride: int
    vertices: np.ndarray  # (n, stride // 4) float32
    indices: np.ndarray   # uint16
    u2: int
    geoms: list[list[Lod]]
    writable: bool = True          # .bundledmesh tylko czytamy

    def offset(self, usage: int) -> int | None:
        """Przesunięcie atrybutu w liczbach float albo None."""
        for a in self.attribs:
            if a.flag != FLAG_UNUSED and a.usage == usage:
                return a.offset // 4
        return None


class _Reader:
    def __init__(self, data: bytes):
        self.b, self.p = data, 0

    def raw(self, n: int) -> bytes:
        if self.p + n > len(self.b):
            raise ValueError(_t("Nieoczekiwany koniec pliku .staticmesh"))
        s = self.b[self.p:self.p + n]
        self.p += n
        return s

    def u32(self) -> int:
        return struct.unpack("<I", self.raw(4))[0]

    def arr(self, dtype: str, n: int) -> np.ndarray:
        return np.frombuffer(self.raw(np.dtype(dtype).itemsize * n), dtype).copy()

    def string(self) -> bytes:
        return self.raw(self.u32())


def parse(data: bytes, bundled: bool = False) -> StaticMesh:
    """Wersje 4–11 .staticmesh, a z bundled=True także .bundledmesh (pojazdy, skrzynie)."""
    r = _Reader(data)
    head = r.raw(21)
    version = struct.unpack_from("<I", head, 4)[0]
    if version not in (4, 6, 10, 11):
        raise ValueError(_t("Nieobsługiwana wersja .staticmesh: {0}").format(version))
    lodnums = [r.u32() for _ in range(r.u32())]
    attribs = [Attrib(*struct.unpack("<4H", r.raw(8))) for _ in range(r.u32())]
    vertformat, stride, vnum = r.u32(), r.u32(), r.u32()
    vertices = r.arr("<f4", vnum * stride // 4).reshape(vnum, stride // 4)
    indices = r.arr("<u2", r.u32())
    u2 = r.u32()
    geoms = []
    for n in lodnums:
        lods = []
        for _ in range(n):
            bmin, bmax = r.arr("<f4", 3), r.arr("<f4", 3)
            mid = r.raw(12) if version <= 6 else b""
            nodes = r.u32()
            lods.append(Lod(bmin, bmax, r.arr("<f4", 0 if bundled else 16 * nodes).reshape(-1, 16), mid=mid))
        geoms.append(lods)
    for lods in geoms:
        for lod in lods:
            for _ in range(r.u32()):
                alpha, fx, tech = r.u32(), r.string(), r.string()
                maps = [r.string() for _ in range(r.u32())]
                vs, is_, inum, vn = struct.unpack("<4I", r.raw(16))
                lod.materials.append(Material(alpha, fx, tech, maps, vs, is_, inum, vn,
                                              r.raw(8), *((r.arr("<f4", 3), r.arr("<f4", 3)) if version >= 11
                                                          else (lod.bmin, lod.bmax))))
    if r.p != len(data):
        raise ValueError(_t("Zostało {0} nieodczytanych bajtów .staticmesh").format(len(data) - r.p))
    return StaticMesh(head, attribs, vertformat, stride, vertices, indices, u2, geoms, not bundled)


def dump(m: StaticMesh) -> bytes:
    if not m.writable:
        raise ValueError(_t("Tej siatki nie zapisuję"))
    version = struct.unpack_from("<I", m.head, 4)[0]
    u32 = lambda v: struct.pack("<I", v)
    s = lambda b: u32(len(b)) + b
    f = lambda a: np.asarray(a, "<f4").tobytes()
    o = [m.head, u32(len(m.geoms))] + [u32(len(g)) for g in m.geoms]
    o.append(u32(len(m.attribs)))
    o += [struct.pack("<4H", a.flag, a.offset, a.vartype, a.usage) for a in m.attribs]
    o += [u32(m.vertformat), u32(m.stride), u32(len(m.vertices)), f(m.vertices),
          u32(len(m.indices)), np.asarray(m.indices, "<u2").tobytes(), u32(m.u2)]
    for g in m.geoms:
        for lod in g:
            o += [f(lod.bmin), f(lod.bmax), lod.mid, u32(len(lod.nodes)), f(lod.nodes)]
    for g in m.geoms:
        for lod in g:
            o.append(u32(len(lod.materials)))
            for t in lod.materials:
                o += [u32(t.alphamode), s(t.fx), s(t.technique), u32(len(t.maps))]
                o += [s(x) for x in t.maps]
                o += [struct.pack("<4I", t.vstart, t.istart, t.inum, t.vnum), t.tail]
                o += [f(t.bmin), f(t.bmax)] if version >= 11 else []
    return b"".join(o)


def load(path: str | Path) -> StaticMesh:
    return parse(Path(path).read_bytes(), str(path).lower().endswith(".bundledmesh"))
