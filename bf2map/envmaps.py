"""Environment maps: cubes of six pictures that windows, cars and water reflect. The game uses the nearest one.

BF2Editor keeps their places as DefaultEnvMap objects and writes Envmaps/EnvMap0.dds, EnvMap1.dds… with a list in
EnvironmentMapInfo.emi. The order and rotation of the faces were checked against the ones it made for Fading Reach."""
from __future__ import annotations

import re
import struct
from math import floor
from pathlib import Path

import numpy as np

from . import dds
from . import objects as ob
from .level import Backup, Level

NAME, SIZE, LEVELS = "DefaultEnvMap", 128, 8
MOST = 134                                              # on one PR map (The Falklands)
# (right, up, ahead) of the faces in the order of the file: east, west, up, down, north, south
FACES = (((0, 0, -1), (0, 1, 0), (1, 0, 0)), ((0, 0, 1), (0, 1, 0), (-1, 0, 0)), ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
         ((1, 0, 0), (0, 0, 1), (0, -1, 0)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 1, 0), (0, 0, -1)))
BYTES = 128 + 6 * sum(max(SIZE >> i, 4) ** 2 // 2 for i in range(LEVELS))


def is_env(o: ob.Obj) -> bool:
    return o.name.lower() == "defaultenvmap"


def cube(faces) -> bytes:
    """Six SIZE x SIZE pictures as a DDS cube with smaller copies."""
    h = [124, 0x21007, SIZE, SIZE, 0, 0, LEVELS] + [0] * 11 + [32, 4, struct.unpack("<I", b"DXT1")[0], 0, 0, 0, 0, 0, 0x401008, 0xFE00, 0, 0, 0]
    return b"DDS " + struct.pack("<31I", *h) + b"".join(dds.dxt1_mips(np.asarray(f), LEVELS)[128:] for f in faces)


def places(lv: Level, spacing: float, height: float, taken=(), boxes=None) -> list[tuple[float, float, float]]:
    """A grid over the playable area, height metres above the ground or water. A place already served by one of taken is left out,
    and a place inside an object moves to the nearest free one."""
    n = max(int(round(lv.world / spacing)), 1)
    c = (np.arange(n) + 0.5) * lv.world / n - lv.half
    near, T, out = lv.world / n * 0.5, np.asarray(taken, float).reshape(-1, 3), []
    ways = [(0.0, 0.0)] + [(r * np.cos(a), r * np.sin(a)) for r in (3, 6, 10, 15, 22, 30) if r < near for a in np.arange(8) * np.pi / 4]
    for z in c:
        for x in c:
            if len(T) and np.hypot(T[:, 0] - x, T[:, 2] - z).min() < near:
                continue
            for dx, dz in ways:
                p = x + dx, max(float(lv.height_at(x + dx, z + dz)), lv.sea_level) + height, z + dz
                if boxes is None or not boxes.inside(p):
                    break
            else:
                p = x, max(float(lv.height_at(x, z)), lv.sea_level) + height, z
            out.append(tuple(round(float(v), 3) for v in p))
    return out


class Boxes:
    """Boxes around the objects, to keep the camera out of buildings and tree crowns."""

    def __init__(self, objs, lib, margin: float = 1.0):
        k = [(o, lib.bounds(o.name.lower())) for o in objs if not is_env(o)]
        k = [(o, b) for o, b in k if b is not None]
        self.A = ob.arrays([o for o, _ in k])
        E = np.array([b for _, b in k], float).reshape(-1, 2, 3)
        self.lo, self.hi = E[:, 0] - margin, E[:, 1] + margin
        self.r = np.linalg.norm(np.maximum(abs(self.lo), abs(self.hi)), axis=1) if len(k) else np.zeros(0)

    def inside(self, p) -> bool:
        d = np.asarray(p, float) - self.A[:, :3]
        i = np.flatnonzero((d * d).sum(1) < self.r ** 2)
        if not len(i):
            return False
        q = np.einsum("nji,nj->ni", ob.rotation(*self.A[i, 3:6].T).reshape(-1, 3, 3), d[i])
        return bool(((q > self.lo[i]) & (q < self.hi[i])).all(1).any())


def folder(lv: Level) -> Path:
    return next((d for d in lv.path.iterdir() if d.is_dir() and d.name.lower() == "envmaps"), lv.path / "Envmaps")


def listed(lv: Level) -> np.ndarray:
    """Places that have generated pictures, (n, 3), in whole metres."""
    f = folder(lv) / "EnvironmentMapInfo.emi" if lv.path.is_dir() else None
    t = f.read_text("latin-1") if f and f.exists() else ""
    return np.array([[float(v) for v in m] for m in re.findall(r"(?m)^EnvMap\d+[ \t]+(-?\d+),(-?\d+),(-?\d+)", t)]).reshape(-1, 3)


def missing(lv: Level, objs) -> int:
    """How many places on the map have no picture."""
    have = {tuple(p) for p in listed(lv)}
    return sum(tuple(float(np.floor(v)) for v in o.pos) not in have for o in objs if is_env(o))


def write(lv: Level, bk: Backup, points, cubes: list[bytes]) -> None:
    d = folder(lv)
    d.mkdir(parents=True, exist_ok=True)
    for i, b in enumerate(cubes):
        bk.keep(d / f"EnvMap{i}.dds").write_bytes(b)
    for f in d.glob("*.dds"):                           # left over from a bigger number
        m = re.fullmatch(r"(?i)envmap(\d+)\.dds", f.name)
        if m and int(m[1]) >= len(cubes):
            bk.keep(f).unlink()
    head = [f"# EnvironmentMapInformation file Levels/{lv.name}/Envmaps/EnvironmentMapInfo.emi ", "# Version 0. ", "# "]
    rows = [f"EnvMap{i} {floor(x)},{floor(y)},{floor(z)},1 " for i, (x, y, z) in enumerate(points)]
    bk.keep(d / "EnvironmentMapInfo.emi").write_bytes(("\n".join(head + rows) + "\n").encode("latin-1"))
