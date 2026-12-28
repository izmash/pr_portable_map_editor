"""Obiekty statyczne: biblioteka szablonów moda, StaticObjects.con, stawianie i kontrola.

Obrót w BF2 to yaw/pitch/roll w stopniach, macierz Ry(yaw) @ Rx(pitch) @ Rz(roll). Sprawdzone na pochylonych
obiektach z Operation Fading Reach: przy tej kolejności i znakach ich spód najlepiej przylega do terenu.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import dds, edit
from . import staticmesh as sm
from .level import Backup, Level

CACHE_VERSION = 5
_RX = re.compile(rb"(?im)^[ \t]*(?:ObjectTemplate\.(create|activeSafe)[ \t]+(\w+)[ \t]+(\S+)|ObjectTemplate\.(geometry|addTemplate|"
                 rb"setPosition|setRotation|geometryPart)[ \t]+(\S+)|GeometryTemplate\.create[ \t]+(\w+)[ \t]+(\S+))")
PLACEABLE = {"simpleobject", "bundle", "destroyableobject", "rotationalbundle", "effectbundle", "decal", "playercontrolobject"}


@dataclass(frozen=True)
class Tpl:
    name: str
    type: str
    con: str                                    # pełna ścieżka pliku .con
    run: str                                    # ścieżka do polecenia run, np. /objects/staticobjects/...
    geometry: str = ""
    children: tuple = ()                        # (nazwa, (x, y, z), (yaw, pitch, roll))
    part: int = 0                               # which moving part of the vehicle's mesh this is, 0: the hull

    @property
    def main(self) -> bool:
        """Główny szablon pliku, a nie jego część."""
        return Path(self.con).stem.lower() == self.name.lower()

    @property
    def category(self) -> str:
        p = [q for q in self.run.lower().split("/")[2:-1]]
        if p and p[0] == "staticobjects":
            p = p[1:]
        if p and p[-1] == self.name.lower():
            p = p[:-1]
        return "/".join(p[:3]) or "other"


def anchor(con: Path, name: str) -> np.ndarray:
    """Punkt modelu, który ma leżeć na ziemi: anchor + anchorOffset z .con i .tweak. Zgadza się co do 3 mm z drzewami
    skompilowanymi przez BF2Editor (161 modeli) i z tym, jak BF2Editor stawia pojedyncze obiekty."""
    out, now, name = {"objecttemplate.anchor": (0.0, 0.0, 0.0), "objecttemplate.anchoroffset": (0.0, 0.0, 0.0)}, "", name.lower()
    for f in (Path(con), Path(con).with_suffix(".tweak")):
        try:
            text = f.read_bytes().decode("latin-1")
        except OSError:
            continue
        for line in text.splitlines():
            q = line.split()
            k = q[0].lower() if len(q) > 1 else ""
            if k == "objecttemplate.create" or k.startswith("objecttemplate.active"):
                now = q[-1].lower()
            elif k in out and now == name:
                out[k] = _vec(q[1])
    return np.sum(list(out.values()), axis=0)


def _vec(s: str) -> tuple[float, float, float]:
    try:
        v = [float(q) for q in s.split("/")]
        return (v + [0, 0, 0])[0], (v + [0, 0, 0])[1], (v + [0, 0, 0])[2]
    except ValueError:
        return 0.0, 0.0, 0.0


def _parse_con(data: bytes) -> list:
    """[(nazwa, typ, geometria, dzieci, numer części)] ze szablonami w kolejności pliku."""
    out, cur = {}, None
    for a, kind, name, key, val, _, _ in _RX.findall(data):
        if a:
            k = name.decode("latin-1")
            cur = out.setdefault(k.lower(), [k, kind.decode("latin-1").lower(), "", [], 0])
        elif key and cur is not None:
            key, val = key.lower(), val.decode("latin-1").strip('"')
            if key == b"geometry":
                cur[2] = val.lower()
            elif key == b"geometrypart":
                cur[4] = int(val) if val.isdigit() else 0
            elif key == b"addtemplate":
                cur[3].append([val.lower(), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)])
            elif cur[3]:
                cur[3][-1][1 if key == b"setposition" else 2] = _vec(val)
    return list(out.values())


def _scan(root: Path, stop=lambda: False) -> tuple[list, dict[str, str]]:
    """Pliki .con z rozmiarem i datą oraz siatki po nazwie."""
    cons, meshes, stack = [], {}, [str(root)]
    while stack:
        if stop():
            raise InterruptedError
        d = stack.pop()
        try:
            it = list(os.scandir(d))
        except OSError:
            continue
        for e in it:
            if e.is_dir():
                stack.append(e.path)
                continue
            n = e.name.lower()
            if n.endswith(".con"):
                s = e.stat()
                cons.append((e.path, s.st_size, int(s.st_mtime)))
            elif n.endswith((".staticmesh", ".bundledmesh")):
                k = n.rsplit(".", 1)[0]
                if k not in meshes or n.endswith(".staticmesh"):
                    meshes[k] = e.path
    return cons, meshes


# Models with the origin in the middle, whose files do not say which point stands on the ground. The heights of the origin come from
# how these objects stand on the maps of PR.
MIDDLE = {"fencenew": 1.54, "fence_wide": 1.54, "fence_corr_destroyable": 1.3, "fence_wire_destroyable": 1.5, "fence_wood_nondestroyable": .55,
          "fence_wood_destroyable": .55, "jersey_barrier_1": .61, "jersey_barrier_2": .61, "jersey_barrier_plain": .61, "jersey_barrier_striped": .61,
          "conc_barrier_dest": .47, "wirefence_3m": 1.25, "hesco_low_nowire_20m": .7, "sleeper_wall_6m": .65,
          **{f"hesco_l_{k}{n}m": 1.6 for k in ("", "nowire_") for n in ("05", "10", "20", "50")}}


class Library:
    """Szablony obiektów moda i mapy. Pierwsze czytanie trwa kilkanaście sekund, potem działa pamięć podręczna."""

    def __init__(self, mod: Path):
        self.mod = Path(mod)
        self.templates: dict[str, Tpl] = {}
        self.meshes: dict[str, str] = {}
        self.usage: Counter = Counter()                     # na ilu mapach występuje szablon
        self.by_level: dict[str, dict[str, int]] = {}
        self.vehicles: Counter = Counter()                  # co stawiają spawnery i na ilu mapach
        self._local: set[str] = set()
        self._bounds: dict[str, tuple | None] = {}
        self._anchors: dict[str, float] = {}

    def _add(self, root: Path, prefix: str, old: dict, progress=lambda s: None, stop=lambda: False) -> dict:
        cons, meshes = _scan(root, stop)
        new = {}
        miss = [c for c in cons if old.get(c[0], [None])[0] != [c[1], c[2]]]
        if miss:
            progress("Reading object templates ({0} files)".format(len(miss)))

        def one(c):
            if stop():
                return c, []
            try:
                return c, _parse_con(Path(c[0]).read_bytes())
            except OSError:
                return c, []
        with ThreadPoolExecutor(8) as ex:
            fresh = {c[0]: r for c, r in ex.map(one, miss)}
        if stop():
            raise InterruptedError
        n = len(str(root))
        for path, size, mt in cons:
            items = fresh.get(path)
            if items is None:
                items = old[path][1]
            new[path] = [[size, mt], items]
            run = prefix + path[n:].replace("\\", "/")
            stem = Path(path).stem.lower()
            for name, kind, geo, kids, part in items:
                k = name.lower()
                if k in self.templates and stem != k:
                    continue
                self.templates[k] = Tpl(name, kind, path, run, geo, tuple((a, tuple(b), tuple(c)) for a, b, c in kids), part)
        self.meshes.update(meshes)
        return new

    def load(self, cache: Path | None = None, progress=lambda s: None, stop=lambda: False) -> "Library":
        """stop: gdy zwróci True, wczytywanie kończy się wyjątkiem InterruptedError i nie zapisuje niepełnej pamięci podręcznej."""
        old = {}
        if cache and cache.exists():
            try:
                d = json.loads(cache.read_text("utf-8"))
                old = d if d.get("v") == CACHE_VERSION and d.get("mod") == str(self.mod) else {}
            except ValueError:
                pass
        new = self._add(self.mod / "objects", "/objects", old.get("con", {}), progress, stop)
        progress("Checking what PR maps use")
        lv, was = {}, old.get("levels", {})
        files = [d / "StaticObjects.con" for d in sorted((self.mod / "levels").glob("*")) if d.is_dir()]

        def count(f):
            if stop():
                return None
            try:
                s = f.stat()
            except OSError:
                return None
            g = f.parent / "Editor" / "GamePlayObjects.con"
            q = g.stat() if g.exists() else None
            sig, o = [s.st_size, int(s.st_mtime), q.st_size if q else 0], was.get(f.parent.name)
            if o and o[0] == sig:
                return f.parent.name, o
            names = Counter(x.lower().decode("latin-1")
                            for x in re.findall(rb"(?im)^[ \t]*Object\.create[ \t]+(\S+)", f.read_bytes()))
            cars = {x.lower().decode("latin-1") for x in re.findall(rb"(?i)setObjectTemplate[ \t]+\d[ \t]+(\S+)", g.read_bytes())} if q else ()
            return f.parent.name, [sig, dict(names), sorted(cars)]
        with ThreadPoolExecutor(4) as ex:
            lv = dict(r for r in ex.map(count, files) if r)
        if stop():
            raise InterruptedError
        self.by_level = {k: v[1] for k, v in lv.items()}
        for v in lv.values():
            self.vehicles.update(v[2])
        for names in self.by_level.values():
            self.usage.update(names.keys())
        if cache and (new != old.get("con") or lv != was):
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"v": CACHE_VERSION, "mod": str(self.mod), "con": new, "levels": lv}), "utf-8")
        self._base = dict(self.templates), dict(self.meshes)
        return self

    def set_level(self, path: Path | None) -> None:
        """Dokłada obiekty dostarczone z samą mapą (foldery objects i staticobjects)."""
        self.templates, self.meshes = dict(self._base[0]), dict(self._base[1])
        for k in self._local:
            self._bounds.pop(k, None)
            self._anchors.pop(k, None)
        self._local = set()
        for sub in ("objects", "staticobjects"):
            if path and (path / sub).is_dir():
                before = dict(self.templates)
                self._add(path / sub, "/objects" if sub == "objects" else f"/levels/{path.name}/staticobjects", {})
                self._local |= {k for k, t in self.templates.items() if before.get(k) is not t}

    # ---- siatki
    def parts(self, name: str, depth: int = 0) -> list[tuple[str, np.ndarray]]:
        """[(plik siatki, macierz 4x4)] razem z częściami złożonego obiektu."""
        t = self.templates.get(name)
        if t is None:
            f = self.meshes.get(name)
            return [(f, np.eye(4))] if f else []
        out = []
        f = self.meshes.get(t.geometry or name)
        if f:
            out.append((f, np.eye(4)))
        if depth < 4 and t.type != "playercontrolobject":
            for c, p, r in t.children:
                m = matrix(*p, *r)
                out += [(g, m @ q) for g, q in self.parts(c, depth + 1)]
        return out

    def rig(self, name: str) -> list[tuple[str, np.ndarray, dict[int, np.ndarray], bool]]:
        """A vehicle put together: [(mesh file, 4x4 matrix, {moving part: its matrix}, is a rotor)].
        The turret, wheels and guns stand as when it spawns."""
        t = self.templates.get(name)
        f = t and self.meshes.get(t.geometry or name)
        if not f:
            return []
        out, more = [(f, np.eye(4), {0: np.eye(4)}, False)], {}

        def kids(t):                                    # rotors and guns are often added in the .tweak
            if t.con not in more:
                try:
                    more[t.con] = {n.lower(): c for n, _, _, c, _ in _parse_con(Path(t.con).with_suffix(".tweak").read_bytes())}
                except OSError:
                    more[t.con] = {}
            have = {c[0] for c in t.children}
            return [*t.children, *(c for c in more[t.con].get(t.name.lower(), ()) if c[0] not in have)]

        def walk(t, m, at, depth):
            for c, p, r in kids(t) if depth < 10 else ():
                k = self.templates.get(c)
                if k is None:
                    continue
                q, own = m @ matrix(*p, *r), at
                g = self.meshes.get(k.geometry) if k.geometry else None
                if g and g != out[at][0]:
                    if "/handheld/" in g.replace("\\", "/").lower():      # weapons the crew sees only from inside
                        continue
                    own = len(out)
                    out.append((g, out[at][1] @ q, {0: np.eye(4)}, k.type == "rotor"))
                    q = np.eye(4)
                elif k.part:
                    out[at][2].setdefault(k.part, q)
                walk(k, q, own, depth + 1)
        walk(t, np.eye(4), 0, 0)
        return out

    def bounds(self, name: str) -> tuple[np.ndarray, np.ndarray] | None:
        """Pudełko obiektu w jego układzie."""
        if name not in self._bounds:
            lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
            for f, m in self.parts(name):
                try:
                    b = _head_bounds(f)
                except (OSError, ValueError, IndexError):
                    continue
                c = np.array([[b[i][0], b[j][1], b[k][2], 1] for i in (0, 1) for j in (0, 1) for k in (0, 1)]) @ m.T
                lo, hi = np.minimum(lo, c[:, :3].min(0)), np.maximum(hi, c[:, :3].max(0))
            self._bounds[name] = (lo, hi) if np.isfinite(lo).all() else None
        return self._bounds[name]

    def base(self, name: str) -> float:
        """Wysokość punktu modelu, który ma leżeć na ziemi. Zwykle ujemna, bo środek modelu bywa w połowie wysokości."""
        name = name.lower()
        if name not in self._anchors:
            t = self.templates.get(name)
            self._anchors[name] = (float(anchor(t.con, name)[1]) if t else 0.0) or -MIDDLE.get(name, 0.0)
        return self._anchors[name]

    def placeable(self) -> list[Tpl]:
        out = []
        for k, t in self.templates.items():
            r = t.run.lower()
            if t.main and t.type in PLACEABLE and re.search("/(staticobjects|water)/", r) or t.main and "/vegitation/" in r:
                out.append(t)
            elif t.type == "effectbundle" and t.main and re.match(r"am[bd]stat", k):
                out.append(t)
            elif k in self.usage and t.type in PLACEABLE:
                out.append(t)
        return out


def outside(m: sm.StaticMesh) -> list:
    """The model as others see it. In a .bundledmesh geom 0 is the view of the crew, geom 1 the view from outside and geom 2 the wreck.
    A few objects have only an empty geom 1: these are drawn from geom 0."""
    if m.writable or len(m.geoms) < 2 or not m.geoms[1]:
        return m.geoms[0]
    a, b = (sum(t.inum for t in g[0].materials) if g else 0 for g in m.geoms[:2])
    return m.geoms[1] if b > a * 0.05 else m.geoms[0]


def _head_bounds(f: str) -> tuple[np.ndarray, np.ndarray]:
    m = sm.load(f)
    l = outside(m)[0]
    return l.bmin, l.bmax


def rotation(yaw, pitch, roll) -> np.ndarray:
    """(…, 3, 3) dla tablic albo liczb."""
    y, p, r = (np.radians(np.asarray(v, float)) for v in (yaw, pitch, roll))
    cy, sy, cp, sp, cr, sr = np.cos(y), np.sin(y), np.cos(p), np.sin(p), np.cos(r), np.sin(r)
    return np.stack([np.stack([cy * cr + sy * sp * sr, -cy * sr + sy * sp * cr, sy * cp], -1),
                     np.stack([cp * sr, cp * cr, -sp], -1),
                     np.stack([-sy * cr + cy * sp * sr, sy * sr + cy * sp * cr, cy * cp], -1)], -2)


def matrix(x, y, z, yaw, pitch, roll) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = rotation(yaw, pitch, roll), (x, y, z)
    return m


def angles(R: np.ndarray) -> tuple[float, float, float]:
    """Odwrotność rotation()."""
    p = np.arcsin(np.clip(-R[1, 2], -1, 1))
    if abs(R[1, 2]) > 0.9999:
        return float(np.degrees(np.arctan2(-R[2, 0], R[0, 0]))), float(np.degrees(p)), 0.0
    return (float(np.degrees(np.arctan2(R[0, 2], R[2, 2]))), float(np.degrees(p)),
            float(np.degrees(np.arctan2(R[1, 0], R[1, 1]))))


# ---------------------------------------------------------------- plik
@dataclass(frozen=True)
class Obj:
    name: str
    x: float
    y: float
    z: float
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    layer: int = 1
    src: int = -1                               # numer bloku w StaticObjects.con albo -1 dla nowych
    where: str | None = None                    # plik warstwy trybu, "" to StaticObjects.con, None: jeszcze nieustalony

    def moved(self, **k) -> "Obj":
        return replace(self, **{a: round(float(v), 3) for a, v in k.items()})

    @property
    def pos(self):
        return self.x, self.y, self.z


@dataclass
class Doc:
    """StaticObjects.con pocięty na bloki, żeby niezmienione zostały co do znaku."""
    chunks: list = field(default_factory=list)  # tekst albo numer obiektu
    text: dict[int, str] = field(default_factory=dict)
    first: dict[int, Obj] = field(default_factory=dict)


_START = re.compile(r"(?im)^[ \t]*(?:rem \*\*\*[^\n]*\*\*\*[ \t]*\n[ \t]*)?Object\.create[ \t]+(\S+)[^\n]*\n(?:[ \t]*Object\.(?!create)[^\n]*(?:\n|\Z))*")


def parse(text: str) -> tuple[Doc, list[Obj]]:
    text = text.replace("\r\n", "\n")
    if text and not text.endswith("\n"):
        text += "\n"
    d, out, p = Doc(), [], 0
    for m in _START.finditer(text):
        if m.start() > p:
            d.chunks.append(text[p:m.start()])
        p, i, b = m.end(), len(out), m[0]
        v = {"absoluteposition": (0.0, 0.0, 0.0), "rotation": (0.0, 0.0, 0.0), "layer": 1}
        for k, s in re.findall(r"(?i)Object\.(absolutePosition|rotation|layer)[ \t]+(\S+)", b):
            v[k.lower()] = int(s) if k.lower() == "layer" and s.isdigit() else _vec(s) if k.lower() != "layer" else 1
        o = Obj(m[1], *v["absoluteposition"], *v["rotation"], v["layer"], i)
        out.append(o)
        d.chunks.append(i)
        d.text[i], d.first[i] = b, o
    if p < len(text):
        d.chunks.append(text[p:])
    return d, out


def _pose(o: Obj) -> str:
    s = f"Object.absolutePosition {o.x:.3f}/{o.y:.3f}/{o.z:.3f}\n"
    if o.yaw or o.pitch or o.roll:
        s += f"Object.rotation {o.yaw:.3f}/{o.pitch:.3f}/{o.roll:.3f}\n"
    return s


def dump(d: Doc, objs: list[Obj], lib: Library | None = None) -> str:
    by = {o.src: o for o in objs if o.src >= 0}
    out = []
    for c in d.chunks:
        if isinstance(c, str):
            out.append(c)
        elif c in by:
            o, t = by[c], d.text[c]
            if replace(o, where=None) != d.first[c]:
                ind = re.match(r"[ \t]*", t)[0]
                lines = [l for l in t.split("\n") if not re.match(r"(?i)\s*Object\.(absolutePosition|rotation|layer)\b", l)]
                i = next(i for i, l in enumerate(lines) if re.match(r"(?i)\s*Object\.create", l)) + 1
                new = [ind + l for l in (_pose(o) + f"Object.layer {o.layer}").split("\n")]
                t = "\n".join(lines[:i] + new + lines[i:])
            out.append(t)
    text = "".join(out)
    if len(by) < len(d.text):                               # a deleted environment map leaves its condition empty
        text = re.sub(r"(?mi)^if v_arg1 == BF2Editor[ \t]*\nendIf[ \t]*\n\n?", "", text)
    new = [o for o in objs if o.src < 0]
    if new:
        text = text.rstrip("\n") + "\n\n" if text.strip() else ""
        only = lambda o, t: f"if v_arg1 == BF2Editor\n{t}endIf\n" if o.name.lower() == "defaultenvmap" else t      # as BF2Editor writes them
        text += "\n".join(only(o, f"rem *** {o.name} ***\nObject.create {o.name}\n{_pose(o)}Object.layer {o.layer}\n") for o in new)
        text = _runs(text, {o.name.lower() for o in new}, lib)
    return text


def _runs(text: str, names: set[str], lib: Library | None) -> str:
    """BF2Editor musi mieć na początku pliku wczytany szablon każdego obiektu."""
    if lib is None:
        return text
    have = {m.lower() for m in re.findall(r"(?im)^[ \t]*run[ \t]+(\S+)", text)}
    add = sorted({t.run for n in names if (t := lib.templates.get(n)) and t.run.lower() not in have})
    env = "/bf2editor/Content/Objects/Common/DefaultEnvMap.con"
    if "defaultenvmap" in names and env.lower() not in have:
        add.append(env)
    if not add:
        return text
    lines = "".join(f"run {r}\n" for r in add)
    m = re.search(r"(?im)^if v_arg1 == BF2Editor[ \t]*\n[ \t]*console\.allowMultipleFileLoad 0[ \t]*\n", text)
    if m:
        return text[:m.end()] + lines + text[m.end():]
    return (f"if v_arg1 == BF2Editor\nconsole.allowMultipleFileLoad 0\n{lines}console.allowMultipleFileLoad 1\nendIf\n\n"
            + text)


FILE = "StaticObjects.con"


def load(lv: Level) -> tuple[Doc, list[Obj]]:
    f = lv.path / FILE
    return parse(f.read_bytes().decode("latin-1")) if f.exists() else (Doc(), [])


def save(lv: Level, d: Doc, objs: list[Obj], lib: Library, bk: Backup) -> tuple[Doc, list[Obj]]:
    f = lv.path / FILE
    text = dump(d, objs, lib)
    bk.keep(f).write_bytes(text.replace("\n", "\r\n").encode("latin-1", "replace"))
    return parse(text)


def arrays(objs: list[Obj]) -> np.ndarray:
    """(n, 6): x, y, z, yaw, pitch, roll."""
    return np.array([(o.x, o.y, o.z, o.yaw, o.pitch, o.roll) for o in objs], np.float64).reshape(-1, 6)


# ---------------------------------------------------------------- stawianie
def tilt(lv: Level, x: float, z: float, yaw: float, size: float = 2.0) -> tuple[float, float, float]:
    """Obrót, przy którym obiekt leży na stoku i patrzy w stronę yaw."""
    s = max(size, lv.scale) / 2
    gx = (float(lv.height_at(x + s, z)) - float(lv.height_at(x - s, z))) / (2 * s)
    gz = (float(lv.height_at(x, z + s)) - float(lv.height_at(x, z - s))) / (2 * s)
    up = np.array([-gx, 1, -gz]) / np.sqrt(gx * gx + gz * gz + 1)
    f = np.array([np.sin(np.radians(yaw)), 0, np.cos(np.radians(yaw))])
    f -= up * (f @ up)
    f /= np.linalg.norm(f)
    return angles(np.stack([np.cross(up, f), up, f], 1))


def rest(lv: Level, o: Obj, base: float) -> float:
    """Wysokość, na której obiekt stoi na ziemi. base: Library.base()."""
    v = rotation(o.yaw, o.pitch, o.roll) @ np.array([0, base, 0])
    return float(lv.height_at(o.x + v[0], o.z + v[2])) - float(v[1])


def place(lv: Level, name: str, x: float, z: float, yaw: float = 0.0, lift: float = 0.0, lean: bool = False,
          size: float = 2.0, base: float = 0.0, bank: tuple[float, float] = (0.0, 0.0)) -> Obj:
    """bank: dodatkowe pochylenie i przechył."""
    a = tilt(lv, x, z, yaw, size) if lean else (yaw, *bank)
    if lean and any(bank):
        a = angles(rotation(*a) @ rotation(0, *bank))
    o = Obj(name, 0, 0, 0).moved(x=x, z=z, yaw=(a[0] + 180) % 360 - 180, pitch=a[1], roll=a[2])
    return o.moved(y=rest(lv, o, base) + lift)


def replaced(lv: Level, lib: Library, objs: list[Obj], names: list[str], high: bool = True, middle: bool = False, turn: bool = False, rng=None) -> list[Obj]:
    """Other models in the places of the given objects, a random one of names each. high: the same height above the ground, middle: the
    middles of the models match instead of their origins, turn: random rotation."""
    rng, out = rng or np.random.default_rng(), []
    for o in objs:
        n = names[int(rng.integers(len(names)))]
        q = replace(o, name=n, src=-1)
        if turn:
            q = q.moved(yaw=float(rng.uniform(-180, 180)))
        a, b = lib.bounds(o.name.lower()), lib.bounds(n.lower())
        if middle and a is not None and b is not None:
            d = rotation(o.yaw, o.pitch, o.roll) @ ((a[0] + a[1]) / 2) - rotation(q.yaw, q.pitch, q.roll) @ ((b[0] + b[1]) / 2)
            q = q.moved(x=q.x + d[0], z=q.z + d[2])
        if high:
            q = q.moved(y=rest(lv, q, lib.base(n)) + o.y - rest(lv, o, lib.base(o.name)))
        out.append(q)
    return out


def along(lv: Level, lib: Library, name: str, pts, spacing: float = 0.0, slope: bool = True, flip: bool = False,
          lift: float = 0.0) -> list[Obj]:
    """Rząd obiektów wzdłuż łamanej: płoty stykają się końcami, a przy podanym odstępie stoją co tyle metrów."""
    b = lib.bounds(name.lower())
    if b is None:
        return []
    lo, hi = b
    d = hi - lo
    ax = 0 if d[0] >= d[2] else 2
    size, mid = max(float(d[ax]), 0.3), (lo + hi) / 2
    P, out = np.asarray(pts, float), []
    if spacing > 0:                                        # słupy, latarnie: równo po całej długości
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
        n = max(int(round(s[-1] / spacing)), 1)
        at = lambda v: np.array([np.interp(v, s, P[:, k]) for k in (0, 1)])
        for v in np.linspace(0, s[-1], n + 1):
            q, e = at(v), at(min(v + 1, s[-1])) - at(max(v - 1, 0))
            yaw = np.degrees(np.arctan2(e[0], e[1])) if ax == 2 else np.degrees(np.arctan2(-e[1], e[0]))
            out.append(place(lv, name, *q, yaw + 180 * flip, lift, base=lib.base(name)))
        return out
    for a, c in zip(P[:-1], P[1:]):
        e = c - a
        L = float(np.hypot(*e))
        if L < size * 0.3:
            continue
        n = max(int(round(L / size)), 1)
        e /= L
        for i in range(n):
            p0, p1 = a + e * L * i / n, a + e * L * (i + 1) / n
            h0, h1 = float(lv.height_at(*p0)), float(lv.height_at(*p1))
            g = np.degrees(np.arctan2(h1 - h0, L / n)) if slope else 0.0
            sg = -1 if flip else 1
            if ax == 2:
                rot = np.degrees(np.arctan2(sg * e[0], sg * e[1])), -g * sg, 0.0
            else:
                rot = np.degrees(np.arctan2(-sg * e[1], sg * e[0])), 0.0, g * sg
            m = mid.copy()
            m[1] = lib.base(name)
            c0 = (p0 + p1) / 2
            k = np.linspace(0, 1, 9)                        # na garbie element idzie trochę wyżej, w dołku niżej
            mean = float(np.mean(lv.height_at(p0[0] + (p1[0] - p0[0]) * k, p0[1] + (p1[1] - p0[1]) * k)))
            q = np.array([c0[0], mean if slope else min(h0, h1), c0[1]]) - rotation(*rot) @ m
            out.append(Obj(name, 0, 0, 0).moved(x=q[0], y=q[1] + lift, z=q[2], yaw=rot[0], pitch=rot[1], roll=rot[2]))
    return out


class Scatter:
    """Pędzel obiektów: losuje z listy, trzyma odstęp i omija zajęte miejsca."""

    def __init__(self, taken: np.ndarray, seed: int):
        self.rng, self.taken = np.random.default_rng(seed), [tuple(p) for p in np.asarray(taken, float).reshape(-1, 2)]

    def dab(self, lv: Level, names: list[str], x, z, radius, gap: float, lean=True, lift=0.0, ok=lambda x, z: True,
            base=lambda name: 0.0) -> list[Obj]:
        out = []
        for _ in range(int(np.clip((radius / max(gap, 0.5)) ** 2 * 2, 1, 60))):
            a, r = self.rng.uniform(0, 2 * np.pi), radius * self.rng.random() ** 0.5
            p = x + r * np.cos(a), z + r * np.sin(a)
            near = np.asarray(self.taken, float).reshape(-1, 2)
            if max(map(abs, p)) > lv.half or (len(near) and np.hypot(near[:, 0] - p[0], near[:, 1] - p[1]).min() < gap) or not ok(*p):
                continue
            self.taken.append(p)
            n = names[int(self.rng.integers(len(names)))]
            out.append(place(lv, n, *p, float(self.rng.uniform(-180, 180)), lift, lean, base=base(n)))
        return out


# ---------------------------------------------------------------- grupy
def group_dump(lv: Level, objs: list[Obj]) -> list[dict]:
    """Zaznaczone obiekty względem ich środka, z wysokością nad terenem."""
    A = arrays(objs)
    c = (A[:, [0, 2]].min(0) + A[:, [0, 2]].max(0)) / 2
    return [{"name": o.name, "x": round(o.x - c[0], 3), "z": round(o.z - c[1], 3),
             "y": round(o.y - float(lv.height_at(o.x, o.z)), 3), "base": round(o.y - float(lv.height_at(*c)), 3),
             "rot": [o.yaw, o.pitch, o.roll]} for o in objs]


def group_place(lv: Level, items: list[dict], x: float, z: float, yaw: float = 0.0, follow: bool = True) -> list[Obj]:
    """follow: każdy obiekt na swoim kawałku terenu. Inaczej grupa zachowuje wzajemne wysokości."""
    R, h, out = rotation(yaw, 0, 0), float(lv.height_at(x, z)), []
    for g in items:
        q = R @ np.array([g["x"], 0, g["z"]]) + (x, 0, z)
        y = float(lv.height_at(q[0], q[2])) + g["y"] if follow else h + g["base"]
        a = angles(R @ rotation(*g["rot"]))
        out.append(Obj(g["name"], 0, 0, 0).moved(x=q[0], y=y, z=q[2], yaw=a[0], pitch=a[1], roll=a[2]))
    return out


# ---------------------------------------------------------------- schowek
_CLIP = "rem bf2map"


def centre(objs: list[Obj]) -> np.ndarray:
    A = arrays(objs)
    return np.array([(A[:, 0].min() + A[:, 0].max()) / 2, A[:, 1].mean(), (A[:, 2].min() + A[:, 2].max()) / 2])


def clip_dump(lv: Level, objs: list[Obj]) -> str:
    """Tekst do schowka: zwykły zapis .con, a w pierwszym wierszu teren pod środkiem i wysokości obiektów nad ziemią."""
    c = centre(objs)
    h = [float(lv.height_at(c[0], c[2]))] + [o.y - float(lv.height_at(o.x, o.z)) for o in objs]
    return f"{_CLIP} {' '.join(f'{v:.3f}' for v in h)}\n" + dump(Doc(), [replace(o, src=-1) for o in objs])


def clip_load(text: str) -> tuple[list[Obj], list[float] | None]:
    """Obiekty ze schowka, także skopiowane wprost z pliku .con. Bez wysokości, gdy ich tam nie ma."""
    try:
        objs = [replace(o, src=-1) for o in parse(text)[1]]
        m = re.match(re.escape(_CLIP) + r"([ \t].*)", text)
        h = [float(v) for v in m[1].split()] if m else []
    except (ValueError, TypeError):
        return [], None
    if not np.isfinite(arrays(objs)).all() or not np.isfinite(h).all():
        return [], None
    return objs, h if len(h) == len(objs) + 1 else None


def clip_place(lv: Level, objs: list[Obj], h: list[float] | None, x: float, z: float, follow: bool, base) -> list[Obj]:
    """Skopiowane obiekty ze środkiem w (x, z). follow: każdy na swoim kawałku terenu. base: Library.base."""
    c, out = centre(objs), []
    for i, o in enumerate(objs):
        q = o.moved(x=o.x - c[0] + x, z=o.z - c[2] + z)
        if h is None:
            y = rest(lv, q, base(q.name))
        else:
            y = float(lv.height_at(q.x, q.z)) + h[i + 1] if follow else o.y - h[0] + float(lv.height_at(x, z))
        out.append(q.moved(y=y))
    return out


def pose_load(text: str) -> tuple[tuple, tuple] | None:
    """Położenie i obrót pierwszego obiektu ze schowka."""
    p = re.search(r"(?im)^[ \t]*Object\.absolutePosition[ \t]+([-+.\deE/]+)", text)
    if not p:
        return None
    r = re.search(r"(?im)^[ \t]*Object\.rotation[ \t]+(\S+)", re.split(r"(?i)Object\.create", text[p.end():])[0])
    v = _vec(p[1]), _vec(r[1]) if r else (0.0, 0.0, 0.0)
    return v if np.isfinite(v).all() else None


# ---------------------------------------------------------------- budynki
_HOUSE = re.compile(r"house|haus|building|barn|shop|store|church|factory|warehouse|garage|shed|apartment|hotel|school|office|"
                    r"farm|cottage|villa|block|dom_|blok|scheune|stadt|dorf|hangar|kirche|mosque|hut\b|residen", re.I)
_ON_ROAD = re.compile(r"bridge|cross|rail|barri|block|wreck|road|gate|cable|wire|power|arch|tunnel|check|rubble", re.I)
_NOT_HOUSE = re.compile(r"fence|wall|road|bridge|wreck|ruin|rubble|sign|lamp|pole|tank|tower|stair|door|window|interior|"
                        r"props?\b|_prop|bunker|crane|pipe|roof|floor|plate|wood_?pile|ladder|gate|tent|camp|track|rail|curb|sidewalk", re.I)


def house_palette(lib: Library, names) -> list[str]:
    """Z podanych szablonów te, które wyglądają na budynki."""
    out = []
    for n in names:
        t = lib.templates.get(n)
        if t is None or t.type not in PLACEABLE or not _HOUSE.search(t.run + " " + t.name) or _NOT_HOUSE.search(t.name):
            continue
        b = lib.bounds(n)
        if b is None:
            continue
        d = b[1] - b[0]
        if b[0][1] < 1.2 and 2.4 < d[1] < 60 and min(d[0], d[2]) > 2.5 and 12 < d[0] * d[2] < 6000:
            out.append(n)
    return out


def min_rect(P: np.ndarray) -> tuple[np.ndarray, float, float, float]:
    """Najmniejszy prostokąt obrysu: środek, dłuższy bok, krótszy bok, kąt dłuższego boku (od osi z, w stopniach)."""
    P = np.asarray(P, float)
    e = np.diff(np.r_[P, P[:1]], axis=0)
    best = None
    for a in np.unique(np.round(np.arctan2(e[:, 0], e[:, 1]) % (np.pi / 2), 4)):
        f = np.array([np.sin(a), np.cos(a)])
        r = np.array([f[1], -f[0]])
        u, v = P @ f, P @ r
        A, B = np.ptp(u), np.ptp(v)
        if best is None or A * B < best[0]:
            c = f * (u.max() + u.min()) / 2 + r * (v.max() + v.min()) / 2
            best = (A * B, c, A, B, a) if A >= B else (A * B, c, B, A, a + np.pi / 2)
    return best[1], float(best[2]), float(best[3]), float(np.degrees(best[4]))


def buildings(lv: Level, lib: Library, outlines: list[np.ndarray], palette: list[str], seed: int = 1,
              tolerance: float = 1.7) -> tuple[list[Obj], int]:
    """Do każdego obrysu dobiera budynek o najbliższych wymiarach. Zwraca obiekty i liczbę obrysów bez pasującego."""
    rng, out, skip = np.random.default_rng(seed), [], 0
    B = [(n, *lib.bounds(n)) for n in palette if lib.bounds(n)]
    if not B:
        return [], len(outlines)
    D = np.array([(max(h[0] - l[0], h[2] - l[2]), min(h[0] - l[0], h[2] - l[2])) for _, l, h in B])
    for P in outlines:
        c, a, b, yaw = min_rect(P)
        if a * b < 14 or np.abs(c).max() > lv.half - 2:
            continue
        cost = np.abs(np.log(D[:, 0] / a)) + np.abs(np.log(D[:, 1] / max(b, 0.5)))
        k = np.flatnonzero(cost <= min(cost.min() + 0.12, 2 * np.log(tolerance)))
        if not len(k):
            skip += 1
            continue
        n, lo, hi = B[int(rng.choice(k))]
        mid = (lo + hi) / 2
        if hi[0] - lo[0] > hi[2] - lo[2]:
            yaw += 90                                       # dłuższy bok modelu leży wzdłuż x
        yaw += 180 * int(rng.integers(2))
        q = np.array([c[0], 0, c[1]]) - rotation(yaw, 0, 0) @ np.array([mid[0], 0, mid[2]])
        o = place(lv, lib.templates[n].name, q[0], q[2], yaw)
        out.append(o.moved(y=float(lv.height_at(*c)) - lib.base(n)))
    return out, skip


def footprint(o: Obj, b) -> np.ndarray:
    """Obrys pudełka obiektu z góry, (4, 2)."""
    lo, hi = b
    c = np.array([[lo[0], 0, lo[2]], [hi[0], 0, lo[2]], [hi[0], 0, hi[2]], [lo[0], 0, hi[2]]])
    return (c @ rotation(o.yaw, o.pitch, o.roll).T + o.pos)[:, [0, 2]]


def flatten(st: edit.Stroke, objs: list[Obj], lib: Library, shoulder: float = 4.0):
    """Wyrównuje teren pod obiektami do ich wysokości. Zwraca wspólny prostokąt zmian."""
    lv, box = st.lv, None
    for o in objs:
        b = lib.bounds(o.name.lower())
        if b is None:
            continue
        P = footprint(o, b)
        lo = np.clip(np.floor((P.min(0) - shoulder + lv.half) / lv.scale).astype(int), 0, lv.n)
        hi = np.clip(np.ceil((P.max(0) + shoulder + lv.half) / lv.scale).astype(int) + 1, 0, lv.n)
        if (hi <= lo).any():
            continue
        X, Z = np.meshgrid(np.arange(lo[0], hi[0]) * lv.scale - lv.half, np.arange(lo[1], hi[1]) * lv.scale - lv.half)
        d = -edit.polygon_distance(X, Z, P)                 # dodatnie na zewnątrz
        f = np.clip(1 - (d - lv.scale * 0.5) / shoulder, 0, 1)
        f = f * f * (3 - 2 * f)
        st.touch("height", lo[1], hi[1], lo[0], hi[0])
        h = lv.height[lo[1]:hi[1], lo[0]:hi[0]]
        h += (o.y + lib.base(o.name) - h) * f.astype(np.float32)
        lv.dirty.add("height")
        r = (lo[1], hi[1], lo[0], hi[0])
        box = r if box is None else (min(box[0], r[0]), max(box[1], r[1]), min(box[2], r[2]), max(box[3], r[3]))
    return box


# ---------------------------------------------------------------- kontrola
@dataclass(frozen=True)
class Problem:
    kind: str
    text: str
    x: float
    z: float
    index: int = -1


_CABLE = re.compile(r"cables?[_\d]")                       # kable wiszą na słupach, a słup to cablepole


def check(lv: Level, lib: Library, objs: list[Obj], road_mask=None) -> list[Problem]:
    """Obiekty wiszące, zakopane, zdublowane, poza mapą, na drodze i bez modelu."""
    out, seen, A = [], {}, arrays(objs)
    B = [lib.bounds(o.name.lower()) for o in objs]
    E = np.array([(b if b else np.zeros((2, 3))) for b in B], float).reshape(-1, 2, 3)

    def supported(i, y):
        """Czy pod spodem albo wokół stoi inny obiekt, np. krzesło w domu."""
        near = np.flatnonzero(np.hypot(*(A[:, [0, 2]] - A[i, [0, 2]]).T) < np.abs(E[:, :, [0, 2]]).max((1, 2)) * 1.5 + 0.5)
        near = near[near != i]
        if not len(near):
            return False
        q = np.einsum("nji,nj->ni", rotation(*A[near, 3:6].T), (A[i, 0], y, A[i, 2]) - A[near, :3])
        return bool(((q > E[near, 0] - 0.6) & (q < E[near, 1] + 0.6)).all(1).any())
    for i, o in enumerate(objs):
        n = o.name.lower()
        p = lambda kind, text: out.append(Problem(kind, f"{o.name}: {text}", o.x, o.z, i))
        if n == "defaultenvmap" or n.startswith(("30x30_water", "waterplane", "supply_", "base_protection")):
            continue
        t = lib.templates.get(n)
        if t is None:
            p("No template", "there is no such object in the mod or on the map")
            continue
        k = (n, round(o.x, 1), round(o.y, 1), round(o.z, 1), round(o.yaw))
        if k in seen:
            p("Two in one place", "stands exactly on an identical object")
        seen[k] = i
        if max(abs(o.x), abs(o.z)) > lv.half:              # dalej jest otoczenie mapy, tam obiekty stoją celowo
            if max(abs(o.x), abs(o.z)) > lv.half * 3:
                p("Outside the map", "lies far outside the map and its surroundings")
            continue
        b = B[i]
        if b is None or t.type == "effectbundle":
            continue
        lo, hi = b
        g = np.array([[x, y, z] for x in np.linspace(lo[0], hi[0], 3) for z in np.linspace(lo[2], hi[2], 3) for y in (lo[1], hi[1])])
        q = g @ rotation(o.yaw, o.pitch, o.roll).T + o.pos
        gap = q[:, 1] - lv.height_at(np.clip(q[:, 0], -lv.half, lv.half), np.clip(q[:, 2], -lv.half, lv.half))
        size = float((hi - lo).max())
        if gap.min() > max(0.35, size * 0.02) and not _CABLE.match(n) and not supported(i, float(q[:, 1].min())):
            p("Hangs in the air", "{0:.1f} m above the ground".format(gap.min()))
        elif gap.max() < -0.1:
            p("Buried", "completely underground, {0:.1f} m".format(-gap.max()))
        elif lib.base(n) < -1 and "trench" not in n and abs(o.y - float(lv.height_at(o.x, o.z))) < 0.3 \
                and o.y - rest(lv, o, lib.base(n)) < lib.base(n) * 0.7:
            p("Too low", ("the middle of the model is at ground level, it should stand {0:.1f} m higher (To the ground "
                               "button)").format(-lib.base(n)))
        elif road_mask is not None and hi[1] - lo[1] > 1.2 and 7 < size < 60 and not _ON_ROAD.search(n) and road_mask(o.x, o.z):
            p("On a road", "stands on a road")
    return out


# ---------------------------------------------------------------- modele do podglądu
LEAF = 3                                                 # numer materiału liści w Models.load()


class Models:
    """Siatki i tekstury do karty graficznej. load() można wołać z innego wątku."""

    def __init__(self, lib: Library, mod: Path, level: Path | None = None, suffix: str = ""):
        self.lib, self.mod, self.level, self.suffix = lib, Path(mod), level, suffix
        self.images: dict[Path, np.ndarray | None] = {}
        self.files: dict[tuple[str, str], Path | None] = {}

    def image(self, name: str, limit: int = 256) -> np.ndarray | None:
        f = self.file(name, self.suffix)
        if f is None:
            return None
        if limit == 256 and f in self.images:
            return self.images[f]
        try:
            img = dds.read_small(f, limit)
        except (OSError, ValueError):
            img = None
        if limit == 256:
            self.images[f] = img
        return img

    def file(self, name: str, suffix: str = "") -> Path | None:
        """The file of a texture. Like the game it prefers name_suffix.dds next to name.dds."""
        k = name.replace("\\", "/").lower().lstrip("/")
        if (k, suffix) not in self.files:
            self.files[k, suffix] = self._variant(k, suffix) or self._find(k)
        return self.files[k, suffix]

    def _variant(self, k: str, suffix: str) -> Path | None:
        return self._find(f"{k.removesuffix('.dds')}_{suffix.lower()}.dds") if suffix else None

    def _find(self, k: str) -> Path | None:
        for root in (self.level, self.level and self.level / "objects", self.mod, self.mod / "objects"):
            for q in (k, k.removeprefix("objects/")) if root else ():
                if (root / q).is_file():
                    return root / q
        return None

    def load(self, name: str) -> list[list[tuple]]:
        """[szczegółowy, uproszczony]: listy (wierzchołki (n, 14), indeksy, (mapa, detal, brud), przezroczystość)."""
        lods = [[], []]
        t = self.lib.templates.get(name)
        car = t is not None and t.type == "playercontrolobject"
        whole = self.lib.rig(name) if car else [(f, M, {}, False) for f, M in self.lib.parts(name)]
        for f, M, rig, rotor in whole:
            try:
                m = sm.load(f)
            except (OSError, ValueError):
                continue
            g = m.geoms[0] if rotor else outside(m)      # geom 1 of a rotor is the blur of a spinning one
            p, nr = m.offset(0), m.offset(3)
            uv = [m.offset(5 + 256 * k) for k in range(4)]
            if p is None or not g:
                continue
            part = None
            if f.lower().endswith(".bundledmesh"):
                k = m.offset(2)                             # numer ruchomej części
                part = m.vertices[:, k].copy().view(np.uint8).reshape(-1, 4)[:, 0] if k is not None else None
            from .bake import light_uv
            lm = light_uv(m) if part is None and f is whole[0][0] and np.allclose(M, np.eye(4)) else None      # where its lightmap lies
            for i, lod in enumerate((g[0], g[-1])):
                for t in lod.materials:
                    if not t.inum:
                        continue
                    maps = [x.decode("latin-1") for x in t.maps]
                    tech = t.technique.decode("latin-1").lower()
                    v = m.vertices[t.vstart:t.vstart + t.vnum]
                    idx = m.indices[t.istart:t.istart + t.inum].astype(np.uint32)
                    own = part[t.vstart:t.vstart + t.vnum] if part is not None and len(np.unique(part)) > 1 else None
                    if own is not None and car:             # parts the .con does not place stay hidden
                        tri = idx.reshape(-1, 3)
                        idx = tri[np.isin(own[tri], list(rig)).all(1)].reshape(-1)
                    if not len(idx) or idx.max() >= len(v):
                        continue
                    V = np.zeros((len(v), 14), np.float32)
                    V[:, 12:14] = v[:, lm:lm + 2] if lm is not None else -9
                    v = np.nan_to_num(v, posinf=0.0, neginf=0.0)      # część modeli PR ma zepsute normalne
                    V[:, :3] = v[:, p:p + 3] @ M[:3, :3].T + M[:3, 3]
                    V[:, 3:6] = v[:, nr:nr + 3] @ M[:3, :3].T if nr is not None else (0, 1, 0)
                    for k in np.unique(own) if own is not None else ():
                        if k and k in rig:
                            s, q = own == k, M @ rig[k]
                            V[s, :3] = v[s, p:p + 3] @ q[:3, :3].T + q[:3, 3]
                            if nr is not None:
                                V[s, 3:6] = v[s, nr:nr + 3] @ q[:3, :3].T
                    det, dirt = "detail" in tech.replace("ndetail", "") and len(maps) > 1, "dirt" in tech and len(maps) > 2
                    if uv[0] is not None:
                        V[:, 6:8] = v[:, uv[0]:uv[0] + 2]
                    if det and uv[1] is not None:
                        V[:, 8:10] = v[:, uv[1]:uv[1] + 2]
                    if dirt and uv[2] is not None:
                        V[:, 10:12] = v[:, uv[2]:uv[2] + 2]
                    names = (maps[0] if maps else "", maps[1] if det else "", maps[2] if dirt else "")
                    for q in names:
                        q and self.image(q)
                    # liście: gra poznaje je po folderze i technice, w samej siatce nie są oznaczone jako przezroczyste
                    leaf = tech == "base" and "/vegitation/" in f.replace("\\", "/").lower()
                    lods[i].append((V, idx, names, LEAF if leaf else t.alphamode))
        return lods
