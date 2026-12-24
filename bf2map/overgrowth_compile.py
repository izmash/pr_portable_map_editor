"""Where the game puts every tree, and Overgrowth/OvergrowthCollision.con.

Neither the game nor BF2Editor stores tree positions: both draw them from Overgrowth.raw with a random generator
seeded by the patch number, so the same map always gives the same forest. This is that recipe, read from
BF2Editor's own code. tests/test_compile.py checks it against a map compiled by BF2Editor.
"""
from __future__ import annotations

import re
import threading

import numpy as np

from . import staticmesh as sm
from .growth import FILL, Growth, _threshold

PRIME = 2 ** 31 - 1
BOOST = 25                              # a filling set is this many times denser
f32 = np.float32


def _num(d: dict, key: str) -> float:
    try:
        return float(d.get(key, 0))
    except ValueError:
        return 0.0


class Kind:
    """One plant of a material."""

    def __init__(self, d: dict, meshes):
        self.geo = d.get("geometry", "")
        key = self.geo.lower()
        self.density = _num(d, "density")
        self.normal, self.tilt = _num(d, "normalScale"), _num(d, "rotationScale")
        r = meshes.radius(key)
        self.same, self.other = r * _num(d, "minRadiusToSame"), r * _num(d, "minRadiusToOthers")
        self.cost = lod_size(meshes, key)           # None: there is no far model, so the game skips the plant
        self.anchor = meshes.anchor(key)


def lod_size(meshes, geo: str) -> tuple[int, int, int, int] | None:
    """(leaf, trunk vertices, leaf, trunk indices) of the far model; the game budgets each patch with them."""
    cache = meshes.__dict__.setdefault("_lod_size", {})
    if geo not in cache:
        cache[geo], f = None, meshes.file(geo + "_lod")
        if f:
            try:
                out = [0, 0, 0, 0]
                for m in sm.load(f).geoms[0][0].materials:
                    trunk = bool(m.maps) and m.maps[0].decode("latin-1").replace("\\", "/").rsplit("/", 1)[-1].lower().startswith("tile_")
                    out[trunk] += m.vnum
                    out[2 + trunk] += m.inum
                cache[geo] = tuple(out)
            except (OSError, ValueError, IndexError):
                pass
    return cache[geo]


def squares(g, world: float) -> tuple[int, float]:
    """(squares along the map, side in metres). The game draws trees separately for every square."""
    found = re.search(r"(?im)^\s*Overgrowth\.viewDistance\s+([\d.]+)", g.head)
    count = max(int(world / (max(float(found[1]) if found else 500.0, 1) / 4)), 1)
    return count, float(f32(world / count))


def even(g, over: np.ndarray, scale: float, meshes) -> tuple[Growth, np.ndarray]:
    """The same forest, prepared so that small and narrow spots get as many trees per area as big ones.

    The game picks random points in the whole square, 5 for every tree it wants. When only a part of the square is painted,
    most points miss and the tries run out: a spot covering 4% of the square gets a fifth of its trees. The number of tries
    comes from the densities, so a few cells of such a spot are painted with a copy of the set that is BOOST times denser.
    Trees grow no denser there, because the tries decide, not the plan. growth.load() turns the copies back."""
    n, world = len(over), len(over) * scale
    count, size = squares(g, world)
    used, sets = {m.id for m in g.mats}, {}
    for m in g.mats:
        kinds = [k for k in (Kind(d, meshes) for _, d in m.types) if k.density > 0]
        if not kinds or not 0 < m.id < 16 or m.id in sets:
            continue
        want = sum(k.density for k in kinds) / 1000             # trees per square metre
        near = sum(k.density * o.density * ((k.same + o.same) if k.geo.lower() == o.geo.lower() else (k.other + o.other)) ** 2
                   for k in kinds for o in kinds) / sum(k.density for k in kinds) ** 2
        full = min(want * np.pi * near * .8, .9)                # points lost because another tree stands too close
        sets[m.id] = want * size * size, 1.1 * (-np.log(1 - full) / full if full > 1e-6 else 1.0)
    if not sets:
        return g, over
    at = np.clip((np.arange(n) * scale / size).astype(int), 0, count - 1)
    start = np.searchsorted(at, np.arange(count + 1))
    todo, lost = [], {}
    for pz in range(count):
        for px in range(count):
            box = np.s_[start[pz]:start[pz + 1], start[px]:start[px + 1]]
            cells = np.bincount(over[box].ravel(), minlength=16)
            here = [i for i in sets if cells[i]]
            if not here:
                continue
            share = {i: cells[i] * (scale / size) ** 2 for i in here}
            have, need = sum(sets[i][0] * share[i] for i in here), max(sets[i][0] * sets[i][1] for i in here) / 5
            if need > have:
                todo.append((box, share, need - have))
                for i in here:
                    lost[i] = lost.get(i, 0) + sets[i][0] * share[i] * (1 - have / need)
    free = [i for i in range(15, 0, -1) if i not in used]
    copies = dict(zip(sorted((i for i in lost if lost[i] >= 1), key=lambda i: -lost[i]), free))
    if not copies:
        return g, over
    out, rank = over.copy(), _threshold(n)
    for box, share, more in todo:
        plan = sum((BOOST - 1) * sets[i][0] * share[i] for i in share if i in copies)
        part, a = min(more / plan, 1.0) if plan else 0.0, over[box]
        for i in share if part else ():
            if i in copies:
                cells = np.flatnonzero(a == i)
                q = cells[np.argsort(rank[box].ravel()[cells])[:int(np.ceil(part * len(cells)))]]
                out[box][np.unravel_index(q, a.shape)] = copies[i]
    mats = list(g.mats)
    for m in g.mats:
        if m.id in copies and np.any(out == copies[m.id]):
            c = m.copy()
            c.name, c.id = m.name + FILL, copies[m.id]
            for _, d in c.types:
                d["density"] = f"{_num(d, 'density') * BOOST:.6g}"
            mats.append(c)
    return Growth(mats, g.head, g.tail), out


class Forest:
    """All trees of a map. Patches that did not change are remembered, so it is fast enough to follow a brush."""

    def __init__(self):
        self.cache: dict = {}
        self.lock = threading.Lock()

    def place(self, lv, g, meshes, over: np.ndarray | None = None) -> dict[str, np.ndarray]:
        """Trees for the 3D view, where the game puts them: model -> rows of x, z, angle in degrees, 0."""
        over, out = lv.over if over is None else over, {}
        with self.lock:
            for _, _, trees in self.patches(over, lv.scale * lv.n / len(over), g, meshes, lv.even):
                for t in trees:
                    out.setdefault(t[0].geo.lower(), []).append((t[1], t[2], t[3], 0.0))
        return {k: np.array(v, np.float32) for k, v in out.items()}

    def patches(self, over: np.ndarray, scale: float, g, meshes, fill: bool = False) -> list[tuple[int, int, list]]:
        """[(patch x, patch z, [(kind, x, z, angle, tilt x, tilt z)])], in the order of the file. fill: with even()."""
        if fill:
            g, over = even(g, over, scale, meshes)
        n = len(over)
        world = n * scale
        count, size = squares(g, world)
        mats = {}
        for m in g.mats:
            mats.setdefault(m.id, [Kind(d, meshes) for _, d in m.types])
        plans, limit = [], np.full(4, 10)
        # the budget of a patch is the busiest patch of the map
        cost = {}
        for i, kinds in mats.items():
            c = np.zeros(4, int)
            for k in kinds:
                if k.cost:
                    c += int(size * size * k.density / 1000) * np.array(k.cost)
            cost[i] = c
        grid = count + count % 2
        for pz in range(grid):
            for px in range(grid):
                x0, z0 = float(f32(px * size - world / 2)), float(f32(pz * size - world / 2))
                a = [int(np.floor(v / scale)) + n // 2 for v in (x0, z0, x0 + size, z0 + size)]
                a = [v if 0 <= v <= n else 0 for v in a]
                area = max((a[2] - a[0] + 1) * (a[3] - a[1] + 1), 1)
                sub = over[a[1]:a[3] + 1, a[0]:a[2] + 1]
                share = np.bincount(sub.ravel(), minlength=16)[:16] / area
                limit = np.maximum(limit, sum((cost[i] * float(f32(share[i])) // 1 for i in cost if i < 16), np.zeros(4)))
                plans.append((px, pz, x0, z0, share, sub))
        limit = [int(v) for v in limit]
        sig = tuple((i, tuple((k.geo, k.density, k.same, k.other, k.tilt, k.cost) for k in ks)) for i, ks in mats.items())
        out, fresh = [], {}
        for px, pz, x0, z0, share, sub in plans:
            if not any(share[i] for i in mats if i < 16):
                out.append((px, pz, []))
                continue
            # the neighbours of the edge decide too, because a point is rounded to the nearest cell
            key = px, pz, size, scale, n, tuple(limit), sig, sub.tobytes()
            fresh[key] = self.cache.get(key) or self._patch(over, scale, mats, px, pz, x0, z0, size, share, limit)
            out.append((px, pz, fresh[key]))
        self.cache = fresh
        return out

    @staticmethod
    def _patch(over, scale, mats, px, pz, x0, z0, size, share, limit) -> list:
        n, state = len(over), (pz * 0x1267 + px * 13 + 0x17) & 0x7FFFFFFF
        half, left = n * scale / 2, list(limit)
        table, plan = {}, {}
        for i, kinds in mats.items():
            total = 0.0
            for k in kinds:
                total = float(f32(size * size * k.density / 1000 + total))
            plan[i] = int(total * float(f32(share[i]))) if i < 16 else 0
            s = float(f32(sum(k.density for k in kinds if k.cost)))
            table[i] = [(k, float(f32(k.density / s)) if s else 0.0) for k in kinds]
        rest, out, tries = sum(plan.values()), [], 5 * sum(plan.values())

        def rnd(a, b):
            nonlocal state
            state = state * 24112 % PRIME * 26143 % PRIME
            return (((state | 0x80) >> 7) + 1) * (b - a) * 2.0 ** -24 + a

        rows = over.tolist() if tries > n * 4 else over
        while tries and rest:
            tries -= 1
            x = float(f32(rnd(0, size) + x0))
            z = float(f32(rnd(0, size) + z0))
            i, j = int((x + half) / scale), int((z + half) / scale)
            m = int(rows[j][i]) if 0 <= i < n and 0 <= j < n and x >= -half and z >= -half else 0
            r = rnd(0, 1)
            if not plan.get(m):
                continue
            for k, share_k in table[m]:
                if not r < share_k:
                    r = float(f32(r - share_k))
                    continue
                if k.cost is None:
                    continue
                if any(c > l for c, l in zip(k.cost, left)):
                    return out
                angle = rnd(-180, 180)
                tx, tz = rnd(-k.tilt, k.tilt), rnd(-k.tilt, k.tilt)
                if any((x - o[1]) ** 2 + (z - o[2]) ** 2 < ((k.same + o[0].same) if o[0].geo.lower() == k.geo.lower() else (k.other + o[0].other)) ** 2
                       for o in out):
                    break
                left = [l - c for l, c in zip(left, k.cost)]
                plan[m] -= 1
                rest -= 1
                out.append((k, x, z, angle, tx, tz))
                break
        return out


def surface(height: np.ndarray, scale: float, x: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Height and normal of the terrain triangle under each point."""
    n = len(height)
    fx, fz = np.clip(x / scale + (n - 1) / 2, 0, n - 1.001), np.clip(z / scale + (n - 1) / 2, 0, n - 1.001)
    i, j = fx.astype(int), fz.astype(int)
    u, v = fx - i, fz - j
    a, b, c, d = height[j, i], height[j, i + 1], height[j + 1, i], height[j + 1, i + 1]
    low = u + v <= 1
    h = np.where(low, a + (b - a) * u + (c - a) * v, d + (c - d) * (1 - u) + (b - d) * (1 - v))
    N = np.stack([-np.where(low, b - a, d - c), np.full(len(x), float(scale)), -np.where(low, c - a, d - b)], 1)
    return h, N / np.linalg.norm(N, axis=1, keepdims=True)


def matrices(trees: list, height: np.ndarray, scale: float) -> np.ndarray:
    """(n, 4, 4) transformation of every tree, rows as in Object.absoluteTransformation."""
    x, z, ang, tx, tz = (np.array([t[i] for t in trees], float) for i in range(1, 6))
    ns, anchor = np.array([t[0].normal for t in trees]), np.array([t[0].anchor[1] for t in trees])
    h, N = surface(height, scale, x, z)
    up = np.stack([N[:, 0] * ns + tx, N[:, 1], N[:, 2] * ns + tz], 1)
    up /= np.linalg.norm(up, axis=1, keepdims=True)
    a = np.radians(ang)
    front = np.stack([np.sin(a), np.zeros(len(a)), np.cos(a)], 1)
    side = np.cross(up, front)                       # not brought to length 1, exactly like BF2Editor
    T = np.zeros((len(trees), 4, 4))
    T[:, 0, :3], T[:, 1, :3], T[:, 2, :3] = side, up, np.cross(side, up)
    T[:, 3] = np.stack([x, h - anchor, z, np.ones(len(x))], 1)
    return T


def collision(patches: list, height: np.ndarray, scale: float) -> str:
    """Text of OvergrowthCollision.con."""
    out = []
    for px, pz, trees in patches:
        if not trees:
            continue
        out.append(f"rem Patch: {px}, {pz}\n\n")
        for t, T in zip(trees, matrices(trees, height, scale)):
            m = "".join("[" + "/".join(f"{v + 0.0:.6g}" for v in row) + "]" for row in T)
            out.append(f"Object.create {t[0].geo}\nObject.absoluteTransformation {m}\nObject.isOvergrowth 1\n\n")
        out.append("\n")
    return "".join(out)
