"""Pola uprawne: malowanie kępami i scalanie całego pola w jeden obiekt .staticmesh."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import staticmesh as sm
from .edit import polygon_distance
from .level import Backup, Level, state_file

SINK = 0.25                    # kępy PR są zagłębione o 25 cm (sprawdzone na Fading Reach)
MAX_CHUNK = 65535              # indeksy 16-bitowe: limit wierzchołków na materiał
STATE_FILE = "Editor/bf2pme_fields.json"
# The engine draws models as leaves (see-through, no shine, RaShaderLeaf.fx) only when their path has "vegitation" in it.
# Elsewhere the same material is a solid wall. Up to 2.2.0 fields were in the second place.
FOLDER, OLD_FOLDER = "vegitation/fields", "staticobjects/fields"
CALM = 7.0                     # RaShaderLeaf.fx moves vertices by (2 + y)^2 / 1024 m: at most 5 cm this far from y = -2


@dataclass
class Crop:
    name: str
    mesh_path: Path
    mesh: sm.StaticMesh
    radius: float
    texture: str

    @property
    def spacing(self) -> float:
        return self.radius * 1.2     # 5,7 m dla kęp o promieniu 4,75 m, jak na mapach PR

    @property
    def verts(self) -> int:
        return sum(m.vnum for m in self.mesh.geoms[0][0].materials)


def load_crops(objects: Path) -> dict[str, Crop]:
    """Katalog kęp z objects/vegitation/pr/fields danego moda."""
    out = {}
    root = Path(objects) / "vegitation" / "pr" / "fields"
    for f in sorted(root.rglob("*.staticmesh")):
        name = f.stem.lower()
        if "clump" not in name or name.endswith("_lod"):
            continue
        try:
            m = sm.load(f)
        except (ValueError, OSError):
            continue
        lod = m.geoms[0][0]
        r = float(max(np.abs(lod.bmin[[0, 2]]).max(), np.abs(lod.bmax[[0, 2]]).max()))
        out[name] = Crop(name, f, m, r, lod.materials[0].maps[0].decode("latin-1"))
    return out


@dataclass
class Field:
    name: str
    crop: str
    clumps: dict[tuple[int, int], tuple[float, float, float]] = field(default_factory=dict)  # x, z, obrót

    def array(self) -> np.ndarray:
        return np.array(list(self.clumps.values()), np.float32).reshape(-1, 3)

    @property
    def area(self) -> float:
        """Przybliżona powierzchnia w hektarach."""
        return self._cell_area * len(self.clumps) / 10000

    _cell_area: float = 27.8


def cell_clump(i: int, j: int, spacing: float) -> tuple[float, float, float]:
    """Stałe, pseudolosowe położenie kępy w komórce, niezależne od kolejności malowania."""
    rng = np.random.default_rng([i & 0xFFFFFFFF, j & 0xFFFFFFFF, 7])
    a, b, c = rng.random(3)
    x = (i + (0.5 if j & 1 else 0.0) + (a - 0.5) * 0.25) * spacing
    z = (j * 0.866 + (b - 0.5) * 0.25) * spacing
    return float(x), float(z), float(c * 360)


def _cells(x0, x1, z0, z1, s):
    for j in range(int(np.floor(z0 / (s * 0.866))) - 1, int(np.ceil(z1 / (s * 0.866))) + 2):
        for i in range(int(np.floor(x0 / s)) - 1, int(np.ceil(x1 / s)) + 2):
            yield i, j


def paint(f: Field, crop: Crop, x, z, radius, erase=False, half=1e9) -> bool:
    """Dodaje lub usuwa kępy w kole. Zwraca True, gdy coś się zmieniło."""
    if erase:
        gone = [k for k, (a, b, _) in f.clumps.items() if (a - x)**2 + (b - z)**2 <= radius**2]
        for k in gone:
            del f.clumps[k]
        return bool(gone)
    changed = False
    # Kępa ma własny promień, więc jej środek trzymamy wewnątrz pędzla
    r = max(radius - crop.radius * 0.5, crop.spacing * 0.45)
    for k in _cells(x - r, x + r, z - r, z + r, crop.spacing):
        if k in f.clumps:
            continue
        a, b, c = cell_clump(*k, crop.spacing)
        if (a - x)**2 + (b - z)**2 <= r * r and max(abs(a), abs(b)) < half - crop.radius:
            f.clumps[k] = (a, b, c)
            changed = True
    return changed


def fill_polygon(f: Field, crop: Crop, pts, margin: float, half=1e9) -> int:
    """Wypełnia wielokąt kępami, zostawiając margines od brzegu."""
    P = np.asarray(pts, float)
    keys = list(_cells(P[:, 0].min(), P[:, 0].max(), P[:, 1].min(), P[:, 1].max(), crop.spacing))
    if not keys:
        return 0
    C = np.array([cell_clump(*k, crop.spacing) for k in keys])
    ok = (polygon_distance(C[:, 0], C[:, 1], P) >= margin) & (np.abs(C[:, :2]).max(1) < half - crop.radius)
    before = len(f.clumps)
    for k, c, o in zip(keys, C, ok):
        if o:
            f.clumps.setdefault(k, tuple(map(float, c)))
    return len(f.clumps) - before


def pivot(lv: Level, f: Field) -> tuple[float, float, float]:
    """Najbliższy środkowi pola wierzchołek siatki terenu."""
    a = f.array()
    c = (a[:, :2].min(0) + a[:, :2].max(0)) / 2
    i = np.clip(np.rint((c + lv.half) / lv.scale), 0, lv.n - 1)
    x, z = i * lv.scale - lv.half
    return float(x), float(lv.height[int(i[1]), int(i[0])]), float(z)


def _calm_height(y: float, lo: float, hi: float) -> float:
    """The height of the pivot nearest to y at which a field between lo and hi does not slide in the wind. On high slopes: the least."""
    a, b = hi + 2 - CALM, lo + 2 + CALM
    return float(np.clip(y, a, b)) if a <= b else (lo + hi) / 2 + 2


def build_mesh(lv: Level, f: Field, crop: Crop) -> tuple[sm.StaticMesh, tuple[float, float, float]]:
    """Scala kępy w jeden mesh. Każdy wierzchołek opada na teren, więc nic nie wisi w powietrzu."""
    if not f.clumps:
        raise ValueError("Field {0} is empty".format(f.name))
    src, (px, py, pz) = crop.mesh, pivot(lv, f)
    lod = src.geoms[0][0]
    P, N, T = (src.offset(u) for u in (sm.USAGE_POSITION, sm.USAGE_NORMAL, sm.USAGE_TANGENT))
    C = f.array().astype(np.float64)
    ang = np.radians(C[:, 2])
    co, si = np.cos(ang)[:, None], np.sin(ang)[:, None]
    verts, idx, mats, vbase, ibase = [], [], [], 0, 0
    for m in lod.materials:
        v = src.vertices[m.vstart:m.vstart + m.vnum]
        tri = src.indices[m.istart:m.istart + m.inum].astype(np.int64)
        per = MAX_CHUNK // m.vnum
        for s in range(0, len(C), per):
            c, cs, sn = C[s:s + per], co[s:s + per], si[s:s + per]
            k = len(c)
            out = np.repeat(v[None], k, 0)
            for o in (P, N, T):
                if o is not None:
                    a, b = v[None, :, o].astype(np.float64), v[None, :, o + 2].astype(np.float64)
                    out[..., o], out[..., o + 2] = a * cs + b * sn, -a * sn + b * cs
            if N is not None:                               # up, as the ground: all sides equally bright, whatever the sun
                out[..., N:N + 3] = 0, 1, 0
            wx, wz = out[..., P] + c[:, None, 0], out[..., P + 2] + c[:, None, 1]
            out[..., P + 1] = v[None, :, P + 1] + lv.height_at(wx, wz) - SINK - py
            out[..., P], out[..., P + 2] = wx - px, wz - pz
            out = out.reshape(-1, src.stride // 4)
            pos = out[:, P:P + 3]
            verts.append(out)
            idx.append((tri[None] + np.arange(k)[:, None] * m.vnum).reshape(-1).astype(np.uint16))
            mats.append(sm.Material(m.alphamode, m.fx, m.technique, m.maps, vbase, ibase, k * m.inum,
                                    k * m.vnum, m.tail, pos.min(0), pos.max(0)))
            vbase += k * m.vnum
            ibase += k * m.inum
    V = np.concatenate(verts).astype(np.float32)
    calm = round(_calm_height(py, py + float(V[:, P + 1].min()), py + float(V[:, P + 1].max())), 3)
    V[:, P + 1] += py - calm
    V[np.abs(V[:, P + 1] + 2) < .003, P + 1] = -1.997       # the shader divides by y + 2
    for m in mats:
        q = V[m.vstart:m.vstart + m.vnum, P:P + 3]
        m.bmin, m.bmax = q.min(0), q.max(0)
    py = calm
    lo, hi = V[:, P:P + 3].min(0), V[:, P:P + 3].max(0)
    out = sm.StaticMesh(src.head, src.attribs, src.vertformat, src.stride, V, np.concatenate(idx), src.u2,
                        [[sm.Lod(lo, hi, lod.nodes, mats)]])
    return out, (px, py, pz)


def _con(name: str) -> str:
    return f"""GeometryTemplate.create StaticMesh {name}

ObjectTemplate.create SimpleObject {name}
ObjectTemplate.saveInSeparateFile 1
ObjectTemplate.creator "bf2pme"
ObjectTemplate.geometry {name}

include {name}.tweak
"""


def _tweak(name: str) -> str:
    return f"""GeometryTemplate.doNotGenerateLightmaps 1
GeometryTemplate.lightmapOverride 0
GeometryTemplate.compressVertexData 1
GeometryTemplate.maxTextureRepeat 16
GeometryTemplate.glowing 0
GeometryTemplate.noLighting 0
ObjectTemplate.activeSafe SimpleObject {name}
ObjectTemplate.creator "bf2pme"
ObjectTemplate.modifiedByUser "bf2pme"
ObjectTemplate.saveInSeparateFile 1
ObjectTemplate.cullRadiusScale 7
ObjectTemplate.geometry {name}
ObjectTemplate.hasMobilePhysics 0
"""


_BLOCK = re.compile(r"(?:^rem[^\n]*\n)?^Object\.create\s+(\S+)[^\n]*\n(?:^(?!Object\.create|rem |if |run )[^\n]*\n?)*",
                    re.I | re.M)


def read_clumps(text: str, crops: dict[str, Crop]) -> tuple[dict[str, np.ndarray], str]:
    """Wyciąga pojedyncze kępy z Fields.con. Zwraca je oraz resztę obiektów bez zmian."""
    found, rest = {}, []
    for m in _BLOCK.finditer(text.replace("\r\n", "\n")):
        name = m[1].lower()
        p = re.search(r"absolutePosition\s+([-\d.eE]+)/([-\d.eE]+)/([-\d.eE]+)", m[0], re.I)
        if name in crops and p:
            r = re.search(r"rotation\s+([-\d.eE]+)/", m[0], re.I)
            found.setdefault(name, []).append((float(p[1]), float(p[3]), float(r[1]) if r else 0.0))
        elif not name.startswith(("pole_", "field_")):
            rest.append(m[0].strip())
    return {k: np.array(v) for k, v in found.items()}, "\n\n".join(rest)


def cluster(pts: np.ndarray, dist: float) -> np.ndarray:
    """Numer grupy dla każdego punktu (punkty bliższe niż dist należą do jednego pola)."""
    parent = np.arange(len(pts))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cells: dict[tuple[int, int], list[int]] = {}
    for i, (a, b) in enumerate(np.floor(pts[:, :2] / dist).astype(int)):
        for da in (-1, 0, 1):
            for db in (-1, 0, 1):
                for j in cells.get((a + da, b + db), ()):
                    if (pts[i, 0] - pts[j, 0])**2 + (pts[i, 1] - pts[j, 1])**2 <= dist * dist:
                        parent[root(i)] = root(j)
        cells.setdefault((a, b), []).append(i)
    return np.unique([root(i) for i in range(len(pts))], return_inverse=True)[1]


def unique_name(level: str, fields: list[Field]) -> str:
    used = {f.name for f in fields}
    i = 1
    while f"field_{level}_{i:02d}" in used:
        i += 1
    return f"field_{level}_{i:02d}"


def load_state(lv: Level, crops: dict[str, Crop]) -> list[Field]:
    """Pola zapisane przez edytor albo pojedyncze kępy z istniejącego Fields.con."""
    out: list[Field] = []
    f = state_file(lv.path, STATE_FILE)
    if f.exists():
        for d in json.loads(f.read_text("utf-8")):
            out.append(Field(d["name"], d["crop"], {tuple(c[:2]): tuple(c[2:]) for c in d["clumps"]}))
    src = lv.path / "Fields.con"
    if src.exists():
        found, _ = read_clumps(src.read_bytes().decode("latin-1"), crops)
        for crop, pts in found.items():
            g = cluster(pts, crops[crop].spacing * 1.75)
            for k in range(g.max() + 1):
                sel = pts[g == k]
                # Ujemny pierwszy klucz odróżnia wczytane kępy od siatki malowania
                out.append(Field(unique_name(lv.name, out), crop,
                                 {(-10**6 - i, k): tuple(map(float, p)) for i, p in enumerate(sel)}))
    return out


def _remove(root: Path, name: str, bk: Backup) -> None:
    """Deletes the files made for a field, and the folders if nothing else is in them."""
    d = root / name
    for g in list(d.rglob("*")):
        if g.is_file() and g.name.startswith(name + "."):
            bk.keep(g).unlink()
    for g in (d / "Meshes", d, root):
        if g.is_dir() and not any(g.iterdir()):
            g.rmdir()


def outdated(lv: Level) -> bool:
    """Fields saved up to 2.2.0, which the game draws as solid walls."""
    f = lv.path / "Fields.con"
    return (state_file(lv.path, STATE_FILE).exists() and f.exists()
            and f"run /objects/{OLD_FOLDER}/" in f.read_bytes().decode("latin-1").lower())


def export(lv: Level, fields: list[Field], crops: dict[str, Crop], bk: Backup, layer: int = 6) -> dict:
    """Zapisuje każde pole jako jeden obiekt i Fields.con z ich położeniem."""
    fields = [f for f in fields if f.clumps]
    built = [(f, *build_mesh(lv, f, crops[f.crop])) for f in fields]   # najpierw policz, potem zapisuj
    p = lv.path
    src = p / "Fields.con"
    rest = read_clumps(src.read_bytes().decode("latin-1"), crops)[1] if src.exists() else ""
    old = p / STATE_FILE
    base = p / "objects" / FOLDER
    if old.exists():
        keep = {f.name for f in fields}
        for d in json.loads(old.read_text("utf-8")):      # usuwa tylko pliki, które sam utworzył
            for root in [p / "objects" / OLD_FOLDER] + [base] * (d["name"] not in keep):
                _remove(root, d["name"], bk)
    runs, objs, total = [], [], 0
    for f, mesh, (x, y, z) in built:
        d = base / f.name
        (d / "Meshes").mkdir(parents=True, exist_ok=True)
        data = sm.dump(mesh)
        total += len(data)
        bk.keep(d / "Meshes" / f"{f.name}.staticmesh").write_bytes(data)
        for ext, text in (("con", _con(f.name)), ("tweak", _tweak(f.name))):
            bk.keep(d / f"{f.name}.{ext}").write_bytes(text.replace("\n", "\r\n").encode("latin-1"))
        runs.append(f"run /objects/{FOLDER}/{f.name}/{f.name}.con")
        objs.append(f"rem *** {f.name} ***\nObject.create {f.name}\nObject.absolutePosition {x:.3f}/{y:.3f}/{z:.3f}\n"
                    f"Object.rotation 0.0/0.0/0.0\nObject.layer {layer}\n")
    text = "if v_arg1 == BF2Editor\nconsole.allowMultipleFileLoad 0\n" + "\n".join(runs)
    text += "\nconsole.allowMultipleFileLoad 1\nendIf\n\n" + "\n".join(objs) + ("\n" + rest + "\n" if rest else "")
    bk.keep(src).write_bytes(text.replace("\n", "\r\n").encode("latin-1"))
    added = _hook_init(lv, bk)
    _hook_archives(lv, bk)
    old.parent.mkdir(parents=True, exist_ok=True)
    bk.keep(old).write_text(json.dumps([{"name": f.name, "crop": f.crop, "clumps": [
        [*k, *(round(c, 3) for c in v)] for k, v in f.clumps.items()]} for f in fields]), "utf-8")
    return {"count": len(fields), "clumps": sum(len(f.clumps) for f in fields), "bytes": total, "init_changed": added}


def hook_missing(lv: Level) -> bool:
    """Pola zrobione tutaj, ale BF2Editor usunął z Init.con ich wczytywanie."""
    f = lv.path / "Init.con"
    return ((lv.path / "Fields.con").exists() and state_file(lv.path, STATE_FILE).exists() and f.exists()
            and not re.search(r"^\s*run\s+Fields\.con", f.read_bytes().decode("latin-1"), re.I | re.M))


def _hook_init(lv: Level, bk: Backup) -> bool:
    """Dopisuje 'run Fields.con' w części Init.con wykonywanej przez grę (za 'else')."""
    f = lv.path / "Init.con"
    if not f.exists():
        return False
    t = f.read_bytes().decode("latin-1")
    if re.search(r"^\s*run\s+Fields\.con", t, re.I | re.M):
        return False
    m = re.search(r"^else\b.*?^run\s+TriggerableTemplates\.con[^\r\n]*", t, re.I | re.M | re.S)
    if not m:
        return False
    bk.keep(f).write_bytes((t[:m.end()] + "\r\nrun Fields.con" + t[m.end():]).encode("latin-1"))
    return True


def _hook_archives(lv: Level, bk: Backup) -> None:
    for side in ("client", "server"):
        f = lv.path / f"{side}archives.con"
        t = f.read_bytes().decode("latin-1") if f.exists() else ""
        line = f"fileManager.mountArchive Levels/{lv.name}/objects_{side}.zip Objects"
        if line.lower() not in t.lower():
            bk.keep(f).write_bytes(((t.rstrip() + "\r\n" if t.strip() else "") + line + "\r\n").encode("latin-1"))
