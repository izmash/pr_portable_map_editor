"""Overgrowth (drzewa i krzaki) i undergrowth (trawa): mapy materiałów i definicje roślin.

Bajt w .raw to numer materiału dla jednego wierzchołka siatki (wiersz 0 = południe). Zgodność sprawdzona
na położeniach drzew skompilowanych przez BF2Editor. Gęstość 1 to ok. 10 roślin overgrowth na hektar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .i18n import _t
from . import dds, edit, objects, roads
from . import staticmesh as sm
from .level import Backup, Level

FILES = {"over": ("Overgrowth/Overgrowth.con", "Overgrowth/Overgrowth.raw"), "under": ("Undergrowth.cfg", "Undergrowth.raw")}
NAMES = {"over": "Overgrowth", "under": "Undergrowth"}
KEYS = {"over": {"geometry": "", "density": "1", "normalScale": "0", "rotationScale": "0", "minRadiusToSame": "0.2",
                 "minRadiusToOthers": "0.2"},
        "under": {"Mesh": "hexagon", "Texture": "grass_mix3", "RandomSizeScale": "1 1", "Density": "0.5", "Variation": "1",
                  "TerrainColorScale": "1", "TypeSwayScale": "0.1", "Skew": "0"}}
LABELS = {"geometry": "Model", "density": _t("Gęstość"), "normalScale": _t("Pochylenie z terenem"), "rotationScale": _t("Losowe pochylenie"),
          "minRadiusToSame": _t("Odstęp od takich samych"), "minRadiusToOthers": _t("Odstęp od innych"), "Mesh": _t("Siatka"),
          "Texture": _t("Tekstura"), "RandomSizeScale": _t("Rozmiar od–do"), "Density": _t("Gęstość"), "Variation": _t("Zmienność"),
          "TerrainColorScale": _t("Kolor z terenu"), "TypeSwayScale": _t("Kołysanie"), "Skew": _t("Przekrzywienie")}
_HEAD = {"over": "Overgrowth.viewDistance 850\nOvergrowth.viewDistanceScale 1\nOvergrowth.closeDistPercentage 0.15\n",
         "under": "ViewDistance 150\nViewDistanceFadeScale 0.5\nViewDistanceHeightScale 0.4\nViewDistanceHeight2Scale 0.4\n"
                  "ViewDistanceStreamingScale 1\nPatchSubdivide 15\nSwayScale 0.1\nLightingScale 1.4\nAlphaRef 0.2\n"}
COLORS = np.array([[0, 0, 0], [70, 200, 80], [240, 170, 40], [70, 150, 255], [235, 70, 70], [190, 90, 240], [60, 220, 220],
                   [250, 240, 90], [255, 130, 190], [150, 110, 60], [130, 255, 170], [30, 110, 60], [160, 170, 255],
                   [255, 210, 160], [120, 120, 120], [200, 255, 60]], np.uint8)


@dataclass
class Mat:
    name: str
    id: int
    types: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    height: str = "0"                           # GeneralHeight, tylko undergrowth

    def copy(self) -> "Mat":
        return Mat(self.name, self.id, [(n, dict(k)) for n, k in self.types], self.height)


@dataclass
class Growth:
    mats: list[Mat]
    head: str
    tail: str = ""


def _ci(root: Path, rel: str) -> Path:
    """Plik bez względu na wielkość liter w nazwach."""
    return Path(root, rel)                      # Windows sam ignoruje wielkość liter


def parse(kind: str, text: str) -> Growth:
    text = text.replace("\r\n", "\n")
    head, tail, mats = [], [], []
    if kind == "over":
        cur = typ = None
        for l in text.split("\n"):
            w = l.split()
            k = w[0].lower() if w else ""
            if k == "overgrowth.addmaterial" and len(w) > 2:
                cur = Mat(w[1], int(w[2]))
                mats.append(cur)
            elif k == "overgrowth.setactivematerial":
                cur = next((m for m in reversed(mats) if m.name.lower() == w[1].lower()), cur)
            elif k == "overgrowth.addtype" and cur:
                typ = {}
                cur.types.append((w[1], typ))
            elif k == "overgrowth.setactivetype" and cur:
                typ = next((d for n, d in reversed(cur.types) if n.lower() == w[1].lower()), typ)
            elif k.startswith("overgrowthtype.") and typ is not None:
                key = next((q for q in KEYS["over"] if q.lower() == k[15:]), w[0][15:])
                typ[key] = " ".join(w[1:])
            elif l.strip():
                (tail if mats else head).append(l)
        return Growth(mats, "\n".join(head) + "\n" if head else _HEAD["over"], "\n".join(tail))
    first = re.search(r"(?m)^\s*Material\s", text)
    top = text[:first.start()] if first else text
    cur = typ = None
    for l in text[first.start():].split("\n") if first else []:
        w = l.split()
        if not w or w[0] == "{":
            continue
        if w[0] == "}":
            typ = None
        elif w[0] == "Material":
            cur = Mat(w[1], int(w[2]))
            mats.append(cur)
        elif w[0] == "Type":
            typ = {}
            cur.types.append((w[1], typ))
        elif typ is not None:
            typ[w[0]] = " ".join(w[1:])
        elif w[0] == "GeneralHeight":
            cur.height = w[1]
    return Growth(mats, top.strip("\n") + "\n" if top.strip() else _HEAD["under"])


def dump(kind: str, g: Growth) -> str:
    o = [g.head]
    for m in g.mats:
        if kind == "over":
            o.append(f"Overgrowth.addMaterial {m.name} {m.id}\nOvergrowth.setActiveMaterial {m.name}\n" + "".join(
                f"Overgrowth.addType {n}\nOvergrowth.setActiveType {n}\n"
                + "".join(f"OvergrowthType.{k} {v}\n" for k, v in d.items()) for n, d in m.types))
        else:
            o.append(f"Material {m.name} {m.id}\n{{\n\tGeneralHeight {m.height}\n\n" + "".join(
                f"\tType {n}\n\t{{\n" + "".join(f"\t\t{k} {v}\n" for k, v in d.items()) + "\t}\n"
                for n, d in m.types) + "}\n")
    return "\n".join(o) + (("\n" + g.tail + "\n") if g.tail else "")


def load(lv: Level) -> dict[str, Growth]:
    """Wczytuje obie mapy do lv.over i lv.under."""
    out = {}
    for kind, (con, raw) in FILES.items():
        f = _ci(lv.path, con)
        out[kind] = parse(kind, f.read_bytes().decode("latin-1") if f.exists() else "")
        f = _ci(lv.path, raw)
        a = np.fromfile(f, np.uint8) if f.exists() else np.zeros(0, np.uint8)
        n = int(round(a.size ** 0.5))
        setattr(lv, kind, a.reshape(n, n).copy() if n > 1 and n * n == a.size else np.zeros((lv.n, lv.n), np.uint8))
    return out


def save(lv: Level, growth: dict[str, Growth], bk: Backup) -> list[str]:
    """Zapisuje zmienione mapy i definicje. Zwraca nazwy tego, co się zmieniło."""
    out = []
    for kind, (con, raw) in FILES.items():
        if kind + "_def" in lv.dirty:
            f = bk.keep(_ci(lv.path, con))
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(dump(kind, growth[kind]).replace("\n", "\r\n").encode("latin-1"))
        if kind in lv.dirty or kind + "_def" in lv.dirty:
            f = bk.keep(_ci(lv.path, raw))
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(getattr(lv, kind).tobytes())
            out.append(NAMES[kind])
    lv.dirty -= {"over", "under", "over_def", "under_def"}
    return out


def library(levels: Path, kind: str) -> list[tuple[str, Mat]]:
    """Gotowe zestawy roślin ze wszystkich map moda."""
    out = []
    for d in sorted(p for p in Path(levels).iterdir() if p.is_dir()):
        f = _ci(d, FILES[kind][0])
        if f.exists():
            try:
                out += [(d.name, m) for m in parse(kind, f.read_bytes().decode("latin-1")).mats if m.types]
            except (ValueError, IndexError, AttributeError):
                continue
    return out


def add(g: Growth, src: Mat) -> Mat | None:
    """Dodaje zestaw pod pierwszym wolnym numerem (1–15)."""
    used, names = {m.id for m in g.mats}, {m.name.lower() for m in g.mats}
    free = next((i for i in range(1, 16) if i not in used), None)
    if free is None:
        return None
    m, i, base = src.copy(), 2, src.name
    while m.name.lower() in names:
        m.name, i = f"{base}_{i}", i + 1
    m.id = free
    g.mats.append(m)
    return m


# ---------------------------------------------------------------- malowanie
def grid(a: np.ndarray, lv: Level) -> tuple[int, float]:
    return a.shape[0], lv.world / (a.shape[0] - 1)


_THR: dict[int, np.ndarray] = {}


def _threshold(n: int) -> np.ndarray:
    """Stałe losowe progi: miękki brzeg pędzla daje rozproszone kępki, a nie zapełnia się przy powtórzeniach."""
    if n not in _THR:
        _THR[n] = np.random.default_rng(7).uniform(0.02, 1, (n, n)).astype(np.float32)
    return _THR[n]


def paint(st: edit.Stroke, kind: str, x, z, radius, value: int, hardness=1.0, mask=None, block=None):
    """Wpisuje numer materiału w obrębie pędzla. mask: funkcja (X, Z) -> 0..1, block: siatka miejsc zakazanych."""
    lv, a = st.lv, getattr(st.lv, kind)
    n, step = grid(a, lv)
    w = edit._window(n, step, lv.half, x, z, radius, False)
    if w is None:
        return None
    r0, r1, c0, c1, d = w
    f = edit.falloff(d, radius, hardness) if hardness < 0.95 else (d <= radius).astype(np.float32)
    if mask is not None and value:
        f = f * mask(np.arange(c0, c1) * step - lv.half, np.arange(r0, r1) * step - lv.half)
    on = f >= _threshold(n)[r0:r1, c0:c1]
    if block is not None and value:
        on &= ~block[r0:r1, c0:c1]
    if on.any():
        st.touch(kind, r0, r1, c0, c1)
        a[r0:r1, c0:c1][on] = value
        lv.dirty.add(kind)
    return r0, r1, c0, c1


def fill(st: edit.Stroke, kind: str, value: int, mask, block=None) -> int:
    """Cała mapa według warunków. Zwraca liczbę zmienionych punktów."""
    lv, a = st.lv, getattr(st.lv, kind)
    n, step = grid(a, lv)
    ax = np.arange(n) * step - lv.half
    on = np.concatenate([mask(ax, ax[i:i + 128]) for i in range(0, n, 128)]) >= _threshold(n)
    if block is not None:
        on &= ~block
    on &= a != value
    if on.any():
        st.touch(kind, 0, n, 0, n)
        a[on] = value
        lv.dirty.add(kind)
    return int(on.sum())


def clear(st: edit.Stroke, kind: str, block: np.ndarray) -> int:
    lv, a = st.lv, getattr(st.lv, kind)
    on = block & (a > 0)
    if on.any():
        st.touch(kind, 0, a.shape[0], 0, a.shape[0])
        a[on] = 0
        lv.dirty.add(kind)
    return int(on.sum())


def clear_line(st: edit.Stroke, pts, half: float) -> list:
    """Usuwa rośliny wzdłuż łamanej (droga, okop). Zwraca nazwy zmienionych map."""
    lv, P, out = st.lv, np.asarray(pts, float), []
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    for kind in FILES:
        a = getattr(lv, kind)
        if a is None:
            continue
        w = roads._along(P, s, half, *grid(a, lv), lv.half, 0.0)
        if w:
            r0, r1, c0, c1, D, _ = w
            on = (D <= half) & (a[r0:r1, c0:c1] > 0)
            if on.any():
                st.touch(kind, r0, r1, c0, c1)
                a[r0:r1, c0:c1][on] = 0
                lv.dirty.add(kind)
                out.append(kind)
    return out


def layer_mask(lv: Level, layer: int):
    """Tylko tam, gdzie przeważa dana warstwa detalu."""
    k, last = lv.color.shape[0] / lv.world, lv.color.shape[0] - 1

    def f(X, Z):
        c, r = (np.clip(((v + lv.half) * k).astype(int), 0, last) for v in (np.asarray(X), np.asarray(Z)))
        return (lv.weights[np.ix_(r, c)].argmax(-1) == layer).astype(np.float32)
    return f


def road_block(lv: Level, a: np.ndarray, rs, templates, margin: float = 1.5, outlines=(), clumps=()) -> np.ndarray:
    """Siatka miejsc zajętych przez drogi, skrzyżowania i pola."""
    n, step = grid(a, lv)
    out = np.zeros((n, n), bool)
    for r in rs:
        t = templates.get(r.template.lower())
        if t is None or not r.usable:
            continue
        P, s = roads.curve(r.ctrl, 2.0)
        w = roads._along(P, s, t.width / 2 + margin, n, step, lv.half, 0.0) if len(P) > 1 else None
        if w:
            out[w[0]:w[1], w[2]:w[3]] |= w[4] <= t.width / 2 + margin
    for o in outlines:
        lo = np.clip(np.floor((o.min(0) - margin + lv.half) / step).astype(int), 0, n)
        hi = np.clip(np.ceil((o.max(0) + margin + lv.half) / step).astype(int) + 1, 0, n)
        if (hi > lo).all():
            X, Z = np.meshgrid(np.arange(lo[0], hi[0]) * step - lv.half, np.arange(lo[1], hi[1]) * step - lv.half)
            out[lo[1]:hi[1], lo[0]:hi[0]] |= edit.polygon_distance(X, Z, o) > -margin
    if len(clumps):
        C, k = np.asarray(clumps, float)[:, :2], int(np.ceil(3.5 / step))
        g = np.rint((C + lv.half) / step).astype(int)
        for i in range(-k, k + 1):
            for j in range(-k, k + 1):
                q = np.clip(g + (j, i), 0, n - 1)
                m = np.hypot(*(q * step - lv.half - C).T) <= 3.5
                out[q[m, 1], q[m, 0]] = True
    return out


# ---------------------------------------------------------------- podgląd drzew
class Scatter:
    """Przybliżone rozstawienie drzew do podglądu. Gra i BF2Editor losują po swojemu, ale tak samo gęsto."""

    def __init__(self):
        self.cache = {}

    def place(self, lv: Level, g: Growth, radius=lambda geo: 0.0) -> dict[str, np.ndarray]:
        """radius: promień modelu w metrach. Odstępy roślin w grze liczą się w promieniach modelu."""
        a = lv.over
        n, step = grid(a, lv)
        out: dict[str, list] = {}
        flat = a.ravel()
        num = lambda d, k: float(v) if re.fullmatch(r"-?[\d.]+", v := d.get(k, "0")) else 0.0
        for m in g.mats:
            total = sum(num(d, "density") for _, d in m.types) / 1000
            for i, (_, d) in enumerate(m.types):
                geo, dens = d.get("geometry", "").lower(), num(d, "density")
                own, R = dens / 1000, 1.5 * radius(geo)
                x = np.pi * R * R * (own * max(num(d, "minRadiusToSame"), 0) ** 2
                                     + (total - own) * max(num(d, "minRadiusToOthers"), 0) ** 2)
                dens = round(dens * 1.15 * (-np.expm1(-x) / x if x > 1e-6 else 1.0), 4)       # za bliskie odpadają
                key = n, step, m.id, i, dens
                if key not in self.cache:
                    rng = np.random.default_rng([m.id, i])
                    want = rng.poisson(min(dens * 10 * step * step / 1e4, 4) * n * n)
                    idx = np.sort(rng.integers(0, n * n, want))
                    xz = np.stack([idx % n, idx // n], 1) * step - lv.half + rng.uniform(-step / 2, step / 2, (want, 2))
                    self.cache[key] = idx, np.column_stack([xz, rng.uniform(0, 360, want), np.zeros(want)]).astype(np.float32)
                idx, P = self.cache[key]
                if geo:
                    out.setdefault(geo, []).append(P[flat[idx] == m.id])
        return {k: np.concatenate(v) for k, v in out.items()}


class Meshes:
    """Modele drzew: pozycja + uv i tekstura dla każdego materiału najprostszego albo najdokładniejszego LOD-u."""

    def __init__(self, objects: Path):
        self.root, self.index, self.cache, self.tex, self._radius = Path(objects), None, {}, {}, {}
        self._cons, self._anchors = None, {}

    def names(self) -> list[str]:
        if self.index is None:
            d = self.root / "vegitation"
            self.index = {f.stem.lower(): f for f in d.rglob("*.staticmesh")} if d.exists() else {}
        return sorted(self.index)

    def radius(self, geo: str) -> float:
        if geo not in self._radius:
            self.names()
            r = 0.0
            if geo in self.index:
                try:
                    l = sm.load(self.index[geo]).geoms[0][0]
                    r = float(np.linalg.norm(l.bmax - l.bmin)) / 2
                except (OSError, ValueError, IndexError):
                    pass
            self._radius[geo] = r
        return self._radius[geo]

    def anchor(self, geo: str) -> np.ndarray:
        """Punkt modelu, w którym gra wbija roślinę w ziemię. Środek drzewa jest zwykle w połowie pnia."""
        geo = geo.lower()
        if geo not in self._anchors:
            if self._cons is None:
                self._cons = {f.stem.lower(): f for f in (self.root / "vegitation").rglob("*.con")}
            self._anchors[geo] = objects.anchor(self._cons[geo], geo) if geo in self._cons else np.zeros(3)
        return self._anchors[geo]

    def _texture(self, name: str):
        if name not in self.tex:
            try:
                img = dds.read(self.root.parent / name)
                while max(img.shape[:2]) > 512:
                    img = img[::2, ::2]
                self.tex[name] = np.ascontiguousarray(img)
            except (OSError, ValueError):
                self.tex[name] = None
        return self.tex[name]

    def file(self, geo: str) -> Path | None:
        self.names()
        return self.index.get(geo.lower())

    def get(self, geo: str, near: bool = False) -> list[tuple[np.ndarray, np.ndarray]]:
        """[(wierzchołki (n, 8): pozycja, uv, normalna, po trójkątach, tekstura rgba)]. Wysokość 0 to ziemia."""
        if (geo, near) in self.cache:
            return self.cache[geo, near]
        self.names()
        out, f, base = [], self.index.get(geo), self.anchor(geo)
        try:
            m = sm.load(f) if f else None
        except (OSError, ValueError):
            m = None
        if m:
            p = m.offset(sm.USAGE_POSITION)
            lod = m.geoms[0][0 if near else -1]
            for t in lod.materials:
                maps = [x.decode("latin-1").replace("\\", "/") for x in t.maps]
                k = next((i for i, x in enumerate(maps[:2]) if "null" not in x.lower() and "specularlut" not in x.lower()), 0)
                uv = m.offset(5 + 256 * k)
                if uv is None:
                    uv = m.offset(5)
                img = self._texture(maps[k]) if maps else None
                v = m.vertices[m.indices[t.istart:t.istart + t.inum].astype(int) + t.vstart]
                if t.technique in (b"BaseDetail", b"BaseDetailNDetail") and img is not None:
                    d = self._texture(maps[1]) if k == 0 and len(maps) > 1 and "null" not in maps[1].lower() else None
                    if d is not None and m.offset(5 + 256) is not None:
                        s = img[(v[:, uv + 1] % 1 * img.shape[0]).astype(int) % img.shape[0], (v[:, uv] % 1 * img.shape[1]).astype(int) % img.shape[1], :3]
                        # pierwsza tekstura to barwa, a kora jest w drugiej
                        uv, img = m.offset(5 + 256), (d * np.append(s.mean(0) / 255, 1)).astype(np.uint8)
                    img = img.copy()
                    img[..., 3] = 255                     # pień i kamień nie są przezroczyste
                nr = m.offset(sm.USAGE_NORMAL)
                n = np.nan_to_num(v[:, nr:nr + 3]) if nr is not None else np.tile([0.0, 1.0, 0.0], (len(v), 1))
                out.append((np.concatenate([v[:, p:p + 3] - base, v[:, uv:uv + 2], n], 1).astype(np.float32),
                            img if img is not None else np.full((4, 4, 4), (90, 120, 60, 255), np.uint8)))
        if not out:                                       # nieznany model: prosty ostrosłup
            q = np.array([[0, 5, 0], [-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]], np.float32)
            v = q[[0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 1]]
            out = [(np.concatenate([v, np.tile(np.float32([0, 0, 0, 1, 0]), (12, 1))], 1), np.full((4, 4, 4), (210, 60, 200, 255), np.uint8))]
        self.cache[geo, near] = out
        return out
