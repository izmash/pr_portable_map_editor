"""What the map asks of the graphics card, estimated from its files: draw calls, triangles, texture memory and collisions.

The game draws every material of every visible object separately. A model has versions (LODs) for further distances, set in its .tweak by
GeometryTemplate.setSubGeometryLodDistance <geom> <lod> <metres>. An object disappears further than its size times cullRadiusScale: a LAV III
with the scale 1 does so at about 105 m, with 5 at about 534 m (Rhino, forum.realitymod.org, "Cull & LOD Switching Distances").
Not counted: terrain, sky, players, effects, and buildings that hide what stands behind them. Texture memory follows the guide
"Selecting Statics to Optimize Performance": textures are the biggest cost, above all those loaded for a single object."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import colmesh, objects as ob, staticmesh as sm

CULL = 28.0                                             # metres per metre of radius at cullRadiusScale 1, from the LAV III above
LODS = (50.0, 150.0, 300.0, 600.0)                      # what BF2Editor writes when nobody changes it
MANY, HEAVY_COL, WASTE = 10, 3000, 3e6                  # materials of one object, faces of a collision, bytes of textures


@dataclass
class Part:
    """One mesh of an object."""
    draws: tuple[int, ...]                              # materials of each LOD
    tris: tuple[int, ...]
    until: tuple[float, ...]                            # LOD k is drawn up to this distance


@dataclass
class Cost:
    name: str
    parts: list[Part] = field(default_factory=list)
    radius: float = 1.0
    reach: float = 1e9                                  # further than this it is not drawn
    textures: dict[Path, int] = field(default_factory=dict)     # file -> bytes
    soldier: int = 0                                    # faces of the collision meshes
    vehicle: int = 0

    @property
    def materials(self) -> int:
        return sum(p.draws[0] for p in self.parts)

    @property
    def tris(self) -> int:
        return sum(p.tris[0] for p in self.parts)

    @property
    def lods(self) -> int:
        return max((len(p.draws) for p in self.parts), default=0)

    @property
    def far(self) -> int:
        return sum(p.draws[-1] for p in self.parts)

    @property
    def memory(self) -> int:
        return sum(self.textures.values())

    def table(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distances, draw calls, triangles): value k holds up to distance k, the last one up to where the object disappears."""
        D = sorted({u for p in self.parts for u in p.until[:len(p.draws) - 1] if u < self.reach}) + [self.reach]
        at = lambda p, d: min(sum(u < d - 1e-6 for u in p.until[:len(p.draws) - 1]), len(p.draws) - 1)
        return (np.array(D, np.float32), np.array([sum(p.draws[at(p, d)] for p in self.parts) for d in D] + [0], np.float32),
                np.array([sum(p.tris[at(p, d)] for p in self.parts) for d in D] + [0], np.float32))


def _settings(mesh: Path) -> tuple[dict[int, dict[int, float]], float]:
    """({geom: {lod: metres}}, cullRadiusScale) of the object a mesh belongs to."""
    lods, cull = defaultdict(dict), 0.0
    for e in (".con", ".tweak"):
        try:
            t = (mesh.parent.parent / (mesh.stem + e)).read_bytes().decode("latin-1")
        except OSError:
            continue
        for g, l, d in re.findall(r"(?im)^\s*GeometryTemplate\.setSubGeometryLodDistance\s+(\d+)\s+(\d+)\s+([\d.]+)", t):
            lods[int(g)][int(l)] = float(d)
        m = re.search(r"(?im)^\s*ObjectTemplate\.cullRadiusScale\s+([\d.]+)", t)
        cull = float(m[1]) if m else cull
    return lods, cull or 1.0


class Costs:
    """Costs of templates, counted once and kept."""

    def __init__(self, lib: ob.Library, models: ob.Models):
        self.lib, self.models, self.known, self.sizes = lib, models, {}, {}

    def size(self, tex: str) -> tuple[Path, int] | None:
        if "null_" in tex.lower() or "specularlut" in tex.lower():
            return None
        f = self.models.file(tex, self.models.suffix)
        if f is not None and f not in self.sizes:
            self.sizes[f] = f.stat().st_size
        return None if f is None else (f, self.sizes[f])

    def get(self, name: str) -> Cost:
        k = name.lower()
        if k not in self.known:
            self.known[k] = self._count(k)
        return self.known[k]

    def _count(self, k: str) -> Cost:
        t = self.lib.templates.get(k)
        c = Cost(t.name if t else k)
        car = t is not None and t.type == "playercontrolobject"
        P = [(f, M) for f, M, *_ in self.lib.rig(k)] if car else self.lib.parts(k)
        cull = 0.0
        for f, _ in P:
            f = Path(f)
            try:
                m = sm.load(f)
            except (OSError, ValueError, IndexError):
                continue
            G = ob.outside(m) if m.geoms else []
            if not G or not any(l.materials for l in G):
                continue
            lods, scale = _settings(f)
            i = next((n for n, g in enumerate(m.geoms) if g is G), 0)
            use = [[x for x in l.materials if x.inum] for l in G]
            c.parts.append(Part(tuple(len(u) for u in use), tuple(sum(x.inum for x in u) // 3 for u in use),
                                tuple(lods[i].get(n, LODS[min(n, 3)]) for n in range(len(G)))))
            cull = max(cull, scale)
            for x in {q for l in G for a in l.materials for q in a.maps}:
                if s := self.size(x.decode("latin-1")):
                    c.textures[s[0]] = s[1]
        b = self.lib.bounds(k)
        if b is not None:
            c.radius = float(np.linalg.norm(b[1] - b[0])) / 2
        c.reach = max(c.radius * cull * CULL, 1.0) if cull else 1.0
        if not car:
            for f in {p for f, _ in P for p in Path(f).parent.glob(Path(f).stem + ".collisionmesh")}:
                try:
                    for col in (q for g in colmesh.load(f).geoms[:1] for s in g[:1] for q in s):
                        if col.kind == 2:
                            c.soldier += len(col.faces)
                        elif col.kind == 1:
                            c.vehicle += len(col.faces)
                except (OSError, ValueError, IndexError):
                    pass
        return c


@dataclass
class Row:
    """One kind of object on the map."""
    cost: Cost
    where: np.ndarray                                   # (n, 3)
    own: int = 0                                        # bytes of textures only this object uses
    hints: list[str] = field(default_factory=list)

    @property
    def copies(self) -> int:
        return len(self.where)

    @property
    def total(self) -> int:
        """Draw calls if all copies were seen from close."""
        return self.copies * self.cost.materials


@dataclass
class Palette:
    """Textures of one folder."""
    folder: str
    files: dict[Path, int]
    users: Counter                                      # object -> copies

    @property
    def size(self) -> int:
        return sum(self.files.values())

    @property
    def hint(self) -> str:
        n = sum(self.users.values())
        if self.size < WASTE or n > 3:
            return ""
        return f"Loaded only for {n} object{'s' if n > 1 else ''}: {', '.join(self.users)}"


class Profile:
    """objs: (name, position) of everything that stands on the map; extra: rows already counted, e.g. fields and roads;
    vehicles: names in the chosen mode, which matter for memory only."""

    def __init__(self, costs: Costs, objs, extra: list[Row] = (), vehicles=(), view: float = 1000.0, say=lambda s: None, stop=lambda: False):
        by = defaultdict(list)
        for n, p in objs:
            by[n.lower()].append(p)
        self.rows, self.view, self.vehicles = [], view, []
        for i, (n, P) in enumerate(by.items()):
            if stop():
                raise InterruptedError
            if i % 25 == 0:
                say(f"Counting models ({i} of {len(by)})")
            c = costs.get(n)
            if c.parts:
                self.rows.append(Row(c, np.array(P, np.float32).reshape(-1, 3)))
        self.rows += extra
        for n in sorted({v.lower() for v in vehicles}):
            c = costs.get(n)
            if c.parts:
                self.vehicles.append(c)
        users = defaultdict(set)
        for c in [r.cost for r in self.rows] + self.vehicles:
            for f in c.textures:
                users[f].add(c.name)
        for r in self.rows:
            r.own = sum(s for f, s in r.cost.textures.items() if len(users[f]) == 1)
            r.hints = hints(r)
        self.rows.sort(key=lambda r: -r.total)
        T = [r.cost.table() for r in self.rows]
        self._t, k = T, [r.copies for r in self.rows]
        self.pos = np.concatenate([r.where for r in self.rows]) if self.rows else np.zeros((0, 3), np.float32)
        self.kind = np.repeat(np.arange(len(self.rows)), k)
        self.start = np.concatenate([[0], np.cumsum(k)]).astype(int)

    # ---- memory
    def memory(self) -> tuple[int, int]:
        """Bytes of textures of (objects, vehicles that nothing else needs)."""
        a = {f: s for r in self.rows for f, s in r.cost.textures.items()}
        b = {f: s for c in self.vehicles for f, s in c.textures.items() if f not in a}
        return sum(a.values()), sum(b.values())

    def palettes(self) -> list[Palette]:
        out = {}
        for r in self.rows:
            for f, s in r.cost.textures.items():
                P = f.parent
                q = [x.lower() for x in P.parts]
                k = "/".join(P.parts[q.index("objects") + 1:] if "objects" in q else P.parts[-2:]).lower().removesuffix("/textures") or "textures"
                p = out.setdefault(k, Palette(k, {}, Counter()))
                p.files[f] = s
                p.users[r.cost.name] = r.copies
        return sorted(out.values(), key=lambda p: -p.size)

    # ---- what is drawn
    def _drawn(self, k: int, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        D, n, t = self._t[k]
        i = np.searchsorted(D, d)
        i = np.where(d > self.view, len(n) - 1, i)
        return n[i], t[i]

    def here(self, eye, yaw: float | None = None, fov: float = 90.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(draw calls, triangles, copies seen) of each row from one place. yaw in degrees: only in that direction."""
        out = np.zeros((3, len(self.rows)))
        if not len(self.pos):
            return out[0], out[1], out[2]
        v = self.pos - np.asarray(eye, np.float32)
        d = np.linalg.norm(v, axis=1)
        see = np.ones(len(d), bool)
        if yaw is not None:
            off = (np.degrees(np.arctan2(v[:, 0], v[:, 2])) - yaw + 180) % 360 - 180
            wide = np.degrees(np.arcsin(np.minimum(np.repeat([r.cost.radius for r in self.rows], np.diff(self.start)) / np.maximum(d, 1e-3), 1)))
            see = np.abs(off) - wide < fov / 2
        for k in range(len(self.rows)):
            s = slice(self.start[k], self.start[k + 1])
            n, t = self._drawn(k, d[s])
            out[:, k] = (n * see[s]).sum(), (t * see[s]).sum(), ((n > 0) & see[s]).sum()
        return out[0], out[1], out[2]

    def heat(self, half: float, cells: int = 64, height=lambda x, z: np.zeros_like(x), stop=lambda: False) -> np.ndarray:
        """Draw calls in the busiest 90 degrees from the middle of each cell, seen by a standing soldier. Row 0 is the south edge."""
        c = (np.arange(cells) + .5) / cells * 2 * half - half
        X, Z = [a.ravel().astype(np.float32) for a in np.meshgrid(c, c)]
        Y = np.asarray(height(X, Z), np.float32) + 1.5
        S = np.zeros((len(X), 8), np.float32)
        near = np.array([min(r.cost.reach, self.view) for r in self.rows])
        me = np.arange(len(X))
        for k in range(len(self.rows)):
            if stop():
                raise InterruptedError
            P = self.rows[k].where
            for a in range(0, len(P), 256):
                q = P[a:a + 256]
                dx, dz = q[:, 0][None] - X[:, None], q[:, 2][None] - Z[:, None]
                d2 = dx * dx + dz * dz
                i, j = np.nonzero(d2 < near[k] ** 2)
                if not len(i):
                    continue
                d = np.sqrt(d2[i, j] + (q[j, 1] - Y[i]) ** 2)
                n, _ = self._drawn(k, d)
                o = ((np.arctan2(dx[i, j], dz[i, j]) + math.pi) / (math.pi / 4)).astype(int) % 8
                S += np.bincount(me[i] * 8 + o, n, len(X) * 8).reshape(-1, 8).astype(np.float32)
        return (S + np.roll(S, -1, 1)).max(1).reshape(cells, cells)


def hints(r: Row) -> list[str]:
    c, out = r.cost, []
    if c.materials >= MANY:
        out.append(f"{c.materials} materials, so {c.materials} draw calls for every copy close by")
    if c.lods == 1 and c.tris > 500 and r.copies * c.materials > 3:
        out.append(f"No simpler version (LOD) for further away: always {c.tris} triangles")
    elif c.lods > 1 and c.far >= 5 and r.copies > 3:
        out.append(f"Still {c.far} materials far away")
    if r.own >= WASTE and r.copies <= 3:
        out.append(f"Loads {r.own / 1e6:.1f} MB of textures that nothing else uses, for {r.copies} cop{'ies' if r.copies > 1 else 'y'}")
    if c.soldier >= HEAVY_COL or c.vehicle >= HEAVY_COL:
        out.append(f"Complicated collision: {c.soldier} faces for soldiers, {c.vehicle} for vehicles")
    return out
