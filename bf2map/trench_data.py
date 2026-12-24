"""Dane zestawu okopów dla trenches.py: złącza, obrysy i punkty, do których dopasowuje się teren.

Po zmianie modeli: python -m bf2map.trench_data <folder trenches> <folder ze skryptami okopów>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from . import staticmesh as sm

OUT = Path(__file__).parent / "trench_kit"


def top(f: Path, step: float = 0.25, only: bytes | None = b"okop_ziemia"):
    """Najwyższa powierzchnia ziemi modułu: (x, y, wysokość)."""
    m = sm.load(f)
    o, rows = m.offset(0), {}
    for t in m.geoms[0][0].materials:
        if only is not None and only not in t.maps[0] or only is None and b"common_01" in t.maps[0]:      # boards are not earth
            continue
        idx = m.indices[t.istart:t.istart + t.inum].astype(int) + t.vstart
        T = m.vertices[idx, o:o + 3].reshape(-1, 3, 3)[:, :, [0, 2, 1]].astype(float)
        n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
        for q in T[np.abs(n[:, 2]) > 0.45 * np.maximum(np.linalg.norm(n, axis=1), 1e-9)]:
            a, b, c = q
            d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(d) < 1e-9:
                continue
            lo, hi = np.ceil(q.min(0)[:2] / step - 1e-6).astype(int), np.floor(q.max(0)[:2] / step + 1e-6).astype(int)
            for i in range(lo[0], hi[0] + 1):
                for j in range(lo[1], hi[1] + 1):
                    x, y = i * step, j * step
                    u = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / d
                    v = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / d
                    if min(u, v, 1 - u - v) > -1e-6:
                        h = u * a[2] + v * b[2] + (1 - u - v) * c[2]
                        rows[i, j] = max(rows.get((i, j), -99), h)
    return np.array([(i * step, j * step, h) for (i, j), h in rows.items()])


def free_edge(outline, sockets, step: float = 0.2) -> np.ndarray:
    """Punkty obrysu bez końców, do których dochodzi następny moduł."""
    P = np.asarray(outline, float)
    q = np.concatenate([a + (b - a) * np.linspace(0, 1, max(int(np.hypot(*(b - a)) / step), 1), endpoint=False)[:, None]
                        for a, b in zip(P, np.roll(P, -1, 0))])
    keep = np.ones(len(q), bool)
    for x, y, k in sockets:
        c, s = np.cos(np.radians(k)), np.sin(np.radians(k))
        d = q - (x, y)
        keep &= ~((np.abs(d @ (c, s)) < 0.2) & (np.abs(d @ (-s, c)) < 4.3))
    return q[keep]


def build(meshes: Path, src: Path) -> None:
    E = json.loads((src / "okopy_system.json").read_text("utf-8"))["elementy"]
    low = np.load(src / "okopy_wysokosci.npz")
    kit, pts = {}, {}
    near = lambda p, e: np.sqrt(((p[:, None, :2] - e[None]) ** 2).sum(-1)).min(1)
    for n, e in E.items():
        if not e.get("zlacza"):
            continue
        z = [[s["x"], s["y"], s["kat"]] for s in e["zlacza"]]
        outline = max(e["obrys"], key=len)[:-1]
        kit[n] = {"sockets": z, "outline": outline}
        edge = free_edge(outline, z)
        x0, y0, st = e["raster"]
        A = low[n].astype(float)
        j, i = np.nonzero(~np.isnan(A))
        p = np.column_stack([x0 + i * st, y0 + j * st, A[j, i]])
        even = (np.round(p[:, 0] / st) % 2 == 0) & (np.round(p[:, 1] / st) % 2 == 0)
        # pod dnem gęsto, pod nasypem rzadziej, a samego brzegu nie pilnujemy, bo tam ma wejść ziemia
        pts[n + "/under"] = p[((p[:, 2] < -0.2) | even) & ((p[:, 2] < -0.2) | (near(p, edge) > 1.3))].astype(np.float32)
        t = top(meshes / n / "Meshes" / f"{n}.staticmesh")
        d = near(t, edge)
        pts[n + "/edge"] = t[(d > 0.1) & (d < 0.7) & (np.abs(t[:, 2]) < 0.35)].astype(np.float32)
    OUT.mkdir(exist_ok=True)
    (OUT / "kit.json").write_text(json.dumps(kit, separators=(",", ":")), "utf-8")
    np.savez_compressed(OUT / "kit.npz", **pts)
    print(len(kit), {k: len(v) for k, v in pts.items() if k.startswith(("okop_prosty_8m/", "okop_koniec_rampa/", "okop_outpost"))})


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
