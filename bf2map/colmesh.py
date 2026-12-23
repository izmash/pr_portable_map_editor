"""Siatki kolizji .collisionmesh: odczyt i przesunięcie modelu względem punktu zaczepienia."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .i18n import _t

NODE = np.dtype([("v", "<f4"), ("flags", "u1"), ("rest", "V11")])      # dwa najniższe bity flag: oś podziału


@dataclass
class Col:
    kind: int | None            # 0 pociski, 1 pojazdy, 2 żołnierze, 3 AI
    faces: np.ndarray           # (n, 4): trzy wierzchołki i materiał
    verts: np.ndarray
    ids: np.ndarray
    box: np.ndarray             # (2, 3)
    bsp: tuple | None           # (pudełko, węzły, numery ścian)
    adj: np.ndarray | None


@dataclass
class ColMesh:
    head: tuple[int, int]
    geoms: list[list[list[Col]]]

    def moved(self, d) -> "ColMesh":
        d = np.asarray(d, np.float32)
        out = []
        for g in self.geoms:
            out.append([])
            for s in g:
                out[-1].append([])
                for c in s:
                    bsp = c.bsp
                    if bsp:
                        n = bsp[1].copy()
                        n["v"] += d[n["flags"] & 3]
                        bsp = bsp[0] + d, n, bsp[2]
                    out[-1][-1].append(Col(c.kind, c.faces, c.verts + d, c.ids, c.box + d, bsp, c.adj))
        return ColMesh(self.head, out)


def parse(b: bytes) -> ColMesh:
    p = 0

    def u32():
        nonlocal p
        p += 4
        return struct.unpack_from("<I", b, p - 4)[0]

    def arr(t, n):
        nonlocal p
        t = np.dtype(t)
        if p + t.itemsize * n > len(b):
            raise ValueError(_t("Nieoczekiwany koniec pliku .collisionmesh"))
        p += t.itemsize * n
        return np.frombuffer(b, t, n, p - t.itemsize * n).copy()
    head = u32(), u32()
    if head[0] != 0 or head[1] not in (8, 9, 10):
        raise ValueError(_t("Nieobsługiwana wersja .collisionmesh: {0}").format(head))
    geoms = []
    for _ in range(u32()):
        subs = []
        for _ in range(u32()):
            cols = []
            for _ in range(u32()):
                kind = u32() if head[1] >= 9 else None
                faces = arr("<u2", 4 * u32()).reshape(-1, 4)
                n = u32()
                verts, ids, box = arr("<f4", 3 * n).reshape(-1, 3), arr("<u2", n), arr("<f4", 6).reshape(2, 3)
                bsp = None
                if arr("u1", 1)[0] == 0x31:
                    bb = arr("<f4", 6).reshape(2, 3)
                    nodes = arr(NODE, u32())
                    bsp = bb, nodes, arr("<u2", u32())
                cols.append(Col(kind, faces, verts, ids, box, bsp, arr("<i4", u32()) if head[1] >= 10 else None))
            subs.append(cols)
        geoms.append(subs)
    if p != len(b):
        raise ValueError(_t("Zostało {0} nieodczytanych bajtów .collisionmesh").format(len(b) - p))
    return ColMesh(head, geoms)


def dump(m: ColMesh) -> bytes:
    u = lambda v: struct.pack("<I", v)
    f = lambda a: np.asarray(a, "<f4").tobytes()
    o = [u(m.head[0]), u(m.head[1]), u(len(m.geoms))]
    for g in m.geoms:
        o.append(u(len(g)))
        for s in g:
            o.append(u(len(s)))
            for c in s:
                if c.kind is not None:
                    o.append(u(c.kind))
                o += [u(len(c.faces)), c.faces.tobytes(), u(len(c.verts)), f(c.verts), c.ids.tobytes(), f(c.box)]
                o.append(b"1" if c.bsp else b"0")
                if c.bsp:
                    o += [f(c.bsp[0]), u(len(c.bsp[1])), c.bsp[1].tobytes(), u(len(c.bsp[2])), c.bsp[2].tobytes()]
                if c.adj is not None:
                    o += [u(len(c.adj)), c.adj.tobytes()]
    return b"".join(o)


def load(path: str | Path) -> ColMesh:
    return parse(Path(path).read_bytes())
