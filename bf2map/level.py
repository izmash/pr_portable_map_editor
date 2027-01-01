"""Mapa BF2: wczytywanie, zapis z kopią zapasową i tworzenie nowej.

Układ współrzędnych jak w grze: x na wschód, z na północ, środek mapy w (0, 0).
Wszystkie tablice mają wiersz 0 na południu, dokładnie tak jak pliki BF2.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from . import dds

# Nazwy z plików BF2: "U" to południe, a "D" północ.
SECONDARY = {"L1U1": (-1, -1), "U1": (0, -1), "R1U1": (1, -1), "L1": (-1, 0),
             "R1": (1, 0), "L1D1": (-1, 1), "D1": (0, 1), "R1D1": (1, 1)}
# Tekstury otoczenia tx_s0..tx_s7: od północnego zachodu zgodnie z ruchem wskazówek zegara
SEC_COLOR_ORDER = [(-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1), (-1, 0)]
SEC_N = 257
PATCH = 128                                   # cells along one patch of the terrain
GEO_FILE = "Editor/bf2pme_location.json"
MATERIALS = {"sand": 2, "gravel": 3, "tarmac": 4, "grass": 5, "grass_tall": 6, "dirt": 8, "rock": 12}
MATERIAL_NAMES = ("Grass", "Grass_tall", "Dirt", "Sand", "Gravel", "Tarmac", "rock")
# Warstwy 1-6 to kolejno kanały B, G, R pliku _1.dds oraz B, G, R pliku _2.dds
_CH = [2, 1, 0]


@dataclass
class Layer:
    name: str
    color_texture: str
    detail_texture: str
    material: str
    color: tuple[int, int, int]
    color_tiling: float = 1.0
    top_tiling: int = 32
    plane_map: int = 0
    low_detail: int = 1
    side_tiling: tuple[float, float] = (2.0, 2.0)

    @property
    def material_id(self) -> int:
        return MATERIALS.get(self.material.lower(), 0)

    @property
    def detail_name(self) -> str:
        return Path(self.detail_texture.replace("\\", "/")).stem


_T = "common\\terrain\\textures\\"
DEFAULT_LAYERS = [
    Layer("Rock", _T + "color\\mountains.dds", _T + "detail\\detail_rock09.dds", "rock", (112, 112, 112), 1, 32, 1, 2,
          (32.0, 16.0)),
    Layer("Grass", _T + "color\\grass.dds", _T + "detail\\detail_grass05.dds", "Grass", (62, 78, 36), 1, 64),
    Layer("Soil / field", _T + "color\\ad_beach.dds", _T + "detail\\fields01.dds", "Dirt", (140, 118, 85), 1, 64),
    Layer("Asphalt", _T + "color\\tarmac01.dds", _T + "detail\\detail_tarmac01.dds", "Tarmac", (72, 72, 72), 1, 64, 0, 0),
    Layer("Cobblestone", _T + "color\\asphalt.dds", _T + "detail\\detail_cobble3.dds", "rock", (102, 102, 102), 1, 48, 0, 0),
    Layer("Dark soil", _T + "color\\tarmac02.dds", _T + "detail\\detail_darkdirt01.dds", "Dirt", (68, 58, 43), 1, 64),
]


def _num(text: str, pattern: str, cast=float, default=None):
    m = re.search(pattern, text, re.I)
    if not m:
        if default is None:
            raise ValueError("No entry matching: {0}".format(pattern))
        return default
    return cast(m.group(1))


def _read(p: Path) -> str:
    return p.read_bytes().decode("latin-1") if p.exists() else ""


@dataclass
class Level:
    path: Path
    n: int                      # vertices along the side: 257, 513, 1025, or 2049 and 4097 with a 1 m grid (highres.py)
    scale: float                # metry na oczko siatki
    height_max: float           # wysokość dla wartości 65536
    height: np.ndarray          # (n, n) float32, metry
    mat: np.ndarray             # (n, n) uint8
    color: np.ndarray           # (c, c, 3) uint8
    weights: np.ndarray         # (c, c, 6) uint8, suma 255
    tiles: int
    layers: list[Layer]
    secondary: dict[str, np.ndarray]
    sec_height_max: float
    sec_color: np.ndarray | None = None         # the surroundings as one 3 × 3 picture with the map in the middle, see around.py
    sec_low: np.ndarray | None = None           # which part of the low detail texture lies there
    sec_height: np.ndarray | None = None        # heights of all eight tiles together, made when needed
    photo: tuple | None = None                  # imagery a new map is made from: (map, with surroundings), until overlays.py keeps it
    sec_bound: bool = False                     # secondary holds windows of sec_height
    low_texture: np.ndarray | None = None       # new low detail texture, its recipe and size, until saved
    low_recipe: dict | None = None
    far_tiling: tuple | None = None
    sea_level: float = -10000.0
    geo: tuple[float, float] | None = None     # the middle of the map in the real world (latitude, longitude)
    geo_fit: tuple[float, float] = (1.0, 0.0)  # metres in reality for one metre of the map, where its top points: degrees clockwise from north
    over: np.ndarray | None = None              # numery materiałów overgrowth i undergrowth (bf2map/growth.py)
    under: np.ndarray | None = None
    even: bool = False                          # rośliny bez pustych miejsc: grass.density() i overgrowth_compile.even()
    low_n: int = 0                              # side of the old grid kept in the legacy folder, 0: the map has only one grid
    low_sec: int = 0                            # side of the old tiles of the surroundings kept there, 0: the only ones are in the main folder
    fine_game: bool = False                     # Init.con lets the game run the fine grid instead of the old one
    dirty: set[str] = field(default_factory=set)
    dirty_tiles: dict[str, set[tuple[int, int]]] = field(
        default_factory=lambda: {"color": set(), "weights": set(), "sec_color": set(), "sec_low": set()})
    warnings: list[str] = field(default_factory=list)

    # ---- geometria ----
    @property
    def name(self) -> str:
        return self.path.name

    @property
    def has_legacy(self) -> bool:
        """Whether some heights have a finer version and an old one in the legacy folder."""
        return bool(self.low_n or self.low_sec)

    @property
    def world(self) -> float:
        return (self.n - 1) * self.scale

    @property
    def half(self) -> float:
        return self.world / 2

    @property
    def px(self) -> float:
        """Metry na piksel colormapy."""
        return self.world / self.color.shape[0]

    @property
    def tile_px(self) -> int:
        return self.color.shape[0] // self.tiles

    def plant_step(self, k: int) -> float:
        """Metres for one cell of a plant map with k cells along its side. Plant maps always have the old grid."""
        n = self.low_n or self.n
        return self.world / (n - 1) * n / k

    def height_at(self, x, z) -> np.ndarray:
        """Wysokość interpolowana dwuliniowo (działa na liczbach i tablicach)."""
        u = np.clip((np.asarray(x, np.float64) + self.half) / self.scale, 0, self.n - 1.000001)
        v = np.clip((np.asarray(z, np.float64) + self.half) / self.scale, 0, self.n - 1.000001)
        i, j = v.astype(int), u.astype(int)
        fu, fv, h = u - j, v - i, self.height
        return ((h[i, j] * (1 - fu) + h[i, j + 1] * fu) * (1 - fv)
                + (h[i + 1, j] * (1 - fu) + h[i + 1, j + 1] * fu) * fv)

    def mark_px(self, kind: str, r0: int, r1: int, c0: int, c1: int) -> None:
        far = kind.startswith("sec_")
        t = 512 if far else self.tile_px
        for r in range(r0 // t, (max(r1, r0 + 1) - 1) // t + 1):
            for c in range(c0 // t, (max(c1, c0 + 1) - 1) // t + 1):
                if not far or (r, c) != (1, 1):             # the middle is the map itself
                    self.dirty_tiles[kind].add((r, c))

    def mark_all(self) -> None:
        self.dirty |= {"height", "mat", "secondary"}
        for k in self.dirty_tiles:
            n = 1536 if k.startswith("sec_") else self.color.shape[0]
            self.mark_px(k, 0, n, 0, n)

    @property
    def modified(self) -> bool:
        return bool(self.dirty) or any(self.dirty_tiles.values()) or self.low_changed

    @property
    def low_changed(self) -> bool:
        return self.low_texture is not None or self.far_tiling is not None

    @property
    def patch_m(self) -> float:
        """Bok kafla terenu w metrach. Powtórzenia tekstury detalu liczą się na jeden kafel."""
        return self.world / self.tiles

    def set_layer(self, i: int, detail: str | None = None, material: str | None = None, tiling: int | None = None,
                  low: int | None = None, color: str | None = None, sides: tuple[float, float] | bool | None = None):
        """Zmienia teksturę detalu, materiał fizyczny albo gęstość warstwy na całej mapie.
        sides: repeats on a tile along slopes, False: the texture is laid only from above."""
        l = self.layers[i] = replace(self.layers[i])
        if detail:
            l.detail_texture = _T + "detail\\" + detail + ".dds"
        if tiling:
            l.top_tiling = int(tiling)
        if low is not None:
            l.low_detail = low
        if color:
            l.color_texture = _T + "color\\" + color + ".dds"
            l.name = color
        if sides is not None:
            l.plane_map, l.side_tiling = int(bool(sides)), tuple(map(float, sides)) if sides else l.side_tiling
        if material and material != l.material:
            l.material = material
            k = self.color.shape[0] / (self.n - 1)
            at = np.minimum((np.arange(self.n) * k).astype(int), self.color.shape[0] - 1)
            self.mat[self.weights[np.ix_(at, at)].argmax(-1) == i] = l.material_id
            self.dirty.add("mat")
        self.dirty.add("ground" if detail or material or tiling or low is not None or sides is not None else "slots")      # the game does not need the colour of a slot

    # ---- wysokości ----
    def fit_height_range(self, margin: float = 1.02) -> None:
        """Podnosi zakres zapisu, gdy teren wystaje ponad obecne maksimum."""
        top = float(self.height.max())
        if top > self.height_max * 65535 / 65536:
            self.height_max = float(np.ceil(top * margin + 1))
            self.dirty.add("height")
        stop = max((float(s.max()) for s in self.secondary.values()), default=0)
        if stop > self.sec_height_max * 255 / 256:
            self.sec_height_max = float(np.ceil(stop * margin + 1))
            self.dirty.add("secondary")

    def remap_heights(self, new_min: float, new_max: float) -> None:
        """Liniowo przeskalowuje teren (z otoczeniem) do podanego zakresu metrów."""
        if not 0 <= new_min < new_max:
            raise ValueError("Required: 0 ≤ minimum < maximum")
        from . import around
        whole = [around.bind(self)] if self.low_sec else None      # its tiles share their edges
        if not whole:
            around.split(self)
        lo, hi = float(self.height.min()), float(self.height.max())
        k = (new_max - new_min) / (hi - lo) if hi > lo else 0.0
        self.height[:] = (self.height - lo) * k + new_min
        for s in whole or self.secondary.values():
            s -= lo
            s *= k
            s += new_min
            np.maximum(s, 0, out=s)
        self.height_max = float(np.ceil(new_max * 1.02 + 1))
        self.sec_height_max = max(self.height_max, max(
            (float(np.ceil(s.max() * 1.02 + 1)) for s in self.secondary.values()), default=0))
        self.dirty |= {"height", "secondary"}

    def update_materials(self, r0=0, r1=None, c0=0, c1=None) -> None:
        """Przelicza materiał fizyczny (HeightmapPrimary.mat) z dominującej warstwy."""
        r1, c1 = r1 or self.n, c1 or self.n
        k = self.color.shape[0] / (self.n - 1)
        last = self.color.shape[0] - 1
        rr = np.minimum((np.arange(r0, r1) * k).astype(int), last)
        cc = np.minimum((np.arange(c0, c1) * k).astype(int), last)
        ids = np.array([l.material_id for l in self.layers], np.uint8)
        self.mat[r0:r1, c0:c1] = ids[self.weights[np.ix_(rr, cc)].argmax(-1)]
        self.dirty.add("mat")


# ---------------------------------------------------------------- wczytywanie
def _load_layers(text: str) -> list[Layer]:
    out = []
    for i, d in enumerate(DEFAULT_LAYERS):
        s = lambda key, pat, cast=str, dflt="": _num(
            text, rf"GroundProperties\.{key}\s+{i}\s+{pat}", cast, dflt)
        ct = s("SetColorTexture", r'"([^"]*)"', str, d.color_texture)
        rgb = re.search(rf"GroundProperties\.SetColor\s+{i}\s+(\d+)\s+(\d+)\s+(\d+)", text, re.I)
        out.append(Layer(
            Path(ct.replace("\\", "/")).stem or d.name, ct,
            s("SetDetailTexture", r'"([^"]*)"', str, d.detail_texture),
            s("SetMaterial", r"(\S+)", str, d.material),
            tuple(map(int, rgb.groups())) if rgb else d.color,
            s("SetColorTiling", r"([\d.]+)", float, d.color_tiling),
            int(s("SetTopTiling", r"([\d.]+)", float, d.top_tiling)), s("SetPlaneMap", r"(\d+)", int, d.plane_map),
            s("SetLowDetailType", r"(\d+)", int, d.low_detail),
            (s("SetSideTiling", r"([\d.]+)/", float, d.side_tiling[0]),
             s("SetSideTiling", r"[\d.]+/([\d.]+)", float, d.side_tiling[1]))))
    return out


def _grid(text: str, n: int, scale: float) -> str:
    """Heightdata.con with another size of the playable area."""
    head, mark, tail = text.partition("loadHeightData")
    head = _sub(head, r"(heightmap\.setSize\s+)\d+\s+\d+", f"{n} {n}")
    head = re.sub(r"(?i)(heightmap\.setScale\s+)[\d.eE+-]+/([\d.eE+-]+)/[\d.eE+-]+", lambda m: f"{m[1]}{scale:g}/{m[2]}/{scale:g}", head, count=1)
    return head + mark + tail


def load(path: str | Path) -> Level:
    from . import highres
    path = Path(path)
    hd, base, warnings = _read(path / "Heightdata.con"), path, []
    old = _read(path / highres.LEGACY / "Heightdata.con")
    side = _num(hd, r"heightmap\.setSize\s+(\d+)", int, 0)
    f = path / "HeightmapPrimary.raw"
    if old and (path / highres.LEGACY / f.name).exists() and (not side or not f.exists() or f.stat().st_size != side * side * 2):
        hd, base = old, path / highres.LEGACY           # the fine grid is missing or damaged
        warnings.append("The 1 m heightmap could not be read, so the one from the legacy folder was loaded.")
    if not hd:
        raise FileNotFoundError(f"The folder {path} has no Heightdata.con file")
    prim = hd.partition("loadHeightData")[0]
    n = _num(prim, r"heightmap\.setSize\s+(\d+)", int)
    m = re.search(r"heightmap\.setScale\s+([\d.eE+-]+)/([\d.eE+-]+)/", prim, re.I)
    if not m:
        raise ValueError("Heightdata.con has no heightmap.setScale")
    scale, ys = float(m[1]), float(m[2])
    if _num(prim, r"heightmap\.setBitResolution\s+(\d+)", int, 16) != 16:
        raise ValueError("Only 16-bit primary heightmaps are supported")
    raw = np.fromfile(base / "HeightmapPrimary.raw", "<u2")
    if raw.size != n * n:
        raise ValueError("HeightmapPrimary.raw has {0} samples instead of {1}".format(raw.size, n * n))
    tc = _read(path / "Terrain.con")
    patch = _num(tc, r"terrain\.patchSize\s+(\d+)", int, PATCH)
    low_n = highres.old_side(path, n, patch) if base == path else 0
    tiles = ((low_n or n) - 1) // patch
    tpx = _num(tc, r"terrain\.patchColormapSize\s+(\d+)", int, 512)
    color = np.full((tiles * tpx, tiles * tpx, 3), 110, np.uint8)
    weights = np.zeros((tiles * tpx, tiles * tpx, 6), np.uint8)
    weights[..., 1] = 255
    missing = fallback = 0
    for r in range(tiles):
        for c in range(tiles):
            box = np.s_[r * tpx:(r + 1) * tpx, c * tpx:(c + 1) * tpx]
            f = path / "Editor" / "Colormaps" / f"tx{c:02d}x{r:02d}.dds"
            if not f.exists():
                f = path / "Colormaps" / f.name
                fallback += f.exists()
            if f.exists():
                img = dds.read(f)[..., :3]
                color[box] = _resize(img, tpx)
            else:
                missing += 1
            for half in (0, 1):
                f = path / "Editor" / "Detailmaps" / f"tx{c:02d}x{r:02d}_{half + 1}.dds"
                if f.exists():
                    weights[box][..., half * 3:half * 3 + 3] = _resize(dds.read(f)[..., _CH], tpx)
    if missing:
        warnings.append("{0} colormap tiles are missing, grey was used instead.".format(missing))
    if fallback:
        warnings.append("Editor/Colormaps is missing, compiled (lossy) textures were loaded.")
    secondary, whole, sec_max, bits = highres.read_far(path, hd, base != path)
    low_sec = 0
    if bits == 16 and len(secondary) < 8:
        warnings.append("The 1 m surroundings could not be read, so the old ones from the legacy folder were loaded.")
        secondary, whole, sec_max, _ = highres.read_far(path, old, True)
    elif bits == 16:
        low_sec = min(_num(old.partition("loadHeightData")[2], r"heightmap\.setSize\s+(\d+)", int, SEC_N), SEC_N)
    mf = base / "HeightmapPrimary.mat"
    mat = np.fromfile(mf, np.uint8) if mf.exists() else np.zeros(0, np.uint8)
    layers = _load_layers(_read(path / "Editor" / "GroundProperties.con"))
    lv = Level(path, n, scale, ys * 65536, raw.reshape(n, n).astype(np.float32) * np.float32(ys),
               mat.reshape(n, n).copy() if mat.size == n * n else np.zeros((n, n), np.uint8),
               color, weights, tiles, layers, secondary, sec_max,
               sea_level=_num(hd, r"setSeaWaterLevel\s+(-?[\d.eE+]+)", float, -10000.0),
               warnings=warnings, low_n=low_n, low_sec=low_sec, fine_game=bool(low_n or low_sec) and not highres.runs_legacy(path))
    if not lv.has_legacy and base == path and highres.runs_legacy(path):
        warnings.append("Another program, probably BF2Editor, saved an old heightmap over the 1 m one, and Init.con still runs the files in the legacy folder. "
                        "Save the map here once to put it right. The 1 m version may be in the backups.")
        lv.dirty.add("height")
    from . import around
    if whole is not None:
        around.adopt(lv, whole)
    around.load(lv)
    if mat.size != n * n:
        lv.update_materials()
    f = state_file(path, GEO_FILE)
    if f.exists():
        try:
            d = json.loads(f.read_text("utf-8"))
            lv.geo = float(d["lat"]), float(d["lon"])
            lv.geo_fit = float(d.get("scale", 1)), float(d.get("turn", 0))
        except (ValueError, KeyError, TypeError):
            warnings.append("Could not read {0}.".format(GEO_FILE))
    return lv


def _resize(img: np.ndarray, size: int) -> np.ndarray:
    if img.shape[0] == size:
        return img
    from PIL import Image
    return np.asarray(Image.fromarray(img).resize((size, size), Image.BILINEAR))


# ---------------------------------------------------------------- zapis
# files of maps saved by versions up to 1.5, which had Polish names
OLD_FILES = {GEO_FILE: "Editor/polozenie_map_edytor.json", "Editor/bf2pme_fields.json": "Editor/pola_map_edytor.json",
             "Editor/bf2pme_junctions.json": "Editor/skrzyzowania_map_edytor.json",
             "Editor/bf2pme_moving.json": "Editor/mechanizmy_map_edytor.json", "Junctions.con": "Skrzyzowania.con"}


OLD_FOLDERS = {"pola": "fields", "mechanizmy": "moving"}


def state_file(path: Path, name: str) -> Path:
    """The file to read: under its present name or, on a map saved by an older version, under the old one."""
    f, old = path / name, OLD_FILES.get(name)
    return path / old if old and not f.exists() and (path / old).exists() else f


def rename_old_files(path: Path, bk: "Backup") -> int:
    """Gives the files written by versions up to 1.5 their present names."""
    done = 0
    for new, old in OLD_FILES.items():
        a, b = path / old, path / new
        if not a.exists():
            continue
        bk.keep(a)
        if not b.exists():
            data = a.read_bytes()
            b.write_bytes(re.sub(rb"(?i)skrzyzowanie_(\d)", rb"junction_\1", data) if new.endswith(".con") else data)
            done += 1
        a.unlink()
    for a in list((path / "Roads").glob("skrzyzowanie_*_compiled.mesh")):
        bk.keep(a)
        a.replace(a.with_name(a.name.lower().replace("skrzyzowanie_", "junction_")))
    folder = path / "objects" / "staticobjects"
    for old, new in OLD_FOLDERS.items():
        if (folder / old).is_dir() and not (folder / new).exists():
            for a in (folder / old).rglob("*"):
                if a.is_file():
                    bk.keep(a)
            (folder / old).rename(folder / new)
    for f in path.glob("*.con"):
        data = f.read_bytes()
        out = re.sub(rb"(?i)(objects[/\\]+staticobjects[/\\]+)(pola|mechanizmy)(?=[/\\])", lambda m: m[1] + OLD_FOLDERS[m[2].decode().lower()].encode(), data)
        if out != data:
            bk.keep(f).write_bytes(out)
    f = path / "Init.con"
    if f.exists() and re.search(rb"(?i)Skrzyzowania\.con", f.read_bytes()):
        bk.keep(f).write_bytes(re.sub(rb"(?i)Skrzyzowania\.con", b"Junctions.con", f.read_bytes()))
    return done


class Backup:
    """Kopiuje każdy plik przed pierwszym nadpisaniem."""

    def __init__(self, root: Path, level: Path):
        self.level = level
        self.dir = root / level.name / time.strftime("%Y-%m-%d_%H-%M-%S")
        self.count = 0

    def keep(self, f: Path) -> Path:
        if f.exists():
            dst = self.dir / f.relative_to(self.level)
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                self.count += 1
        return f


def _sub(text: str, pattern: str, value: str, count: int = 1) -> str:
    return re.sub(pattern, lambda m: m.group(1) + value, text, count=count, flags=re.I)


def save(lv: Level, backup_root: Path, parts=("terrain", "textures"), bk: Backup | None = None) -> Backup:
    """parts: terrain (heights, water level, place in the world) and textures (painted ground and its settings)."""
    bk = bk or Backup(Path(backup_root), lv.path)
    p = lv.path
    p.mkdir(parents=True, exist_ok=True)
    if "terrain" in parts:
        _save_heights(lv, bk)
        lv.dirty -= {"height", "secondary", "sea", "geo", "game"}
    if "textures" in parts:
        _save_ground(lv, bk)
        lv.dirty -= {"ground", "mat", "slots"}
        for s in lv.dirty_tiles.values():
            s.clear()
    return bk


def _save_heights(lv: Level, bk: Backup) -> None:
    p = lv.path
    lv.fit_height_range()
    from . import highres
    if "game" in lv.dirty:
        highres.hook(lv, bk)
    if {"height", "secondary", "sea"} & lv.dirty:
        if not lv.low_sec and re.search(r"(?i)setBitResolution\s+16", _read(p / "Heightdata.con").partition("loadHeightData")[2]):
            lv.dirty.add("secondary")               # the old surroundings were loaded, because the files of the 1 m ones are damaged
        ys, ss = lv.height_max / 65536, lv.sec_height_max / 256
        a = np.clip(np.rint(lv.height / ys), 0, 65535).astype("<u2")
        bk.keep(p / "HeightmapPrimary.raw").write_bytes(a.tobytes())
        if "secondary" in lv.dirty:
            highres.write_far(lv, bk, p, 16 if lv.low_sec else 8)
        f = p / "Heightdata.con"
        head, mark, tail = _read(f).partition("loadHeightData")
        num = r"[\d.eE+-]+"
        head = _sub(head, rf"(heightmap\.setScale\s+{num}/){num}", f"{ys:.9g}")
        if "secondary" in lv.dirty:
            if lv.low_sec or re.search(r"(?i)setBitResolution\s+16", tail):
                tail = highres.far_con(tail, lv, 16 if lv.low_sec else 8)
            else:
                tail = _sub(tail, rf"(heightmap\.setScale\s+{num}/){num}", f"{ss:.9g}", 0)
        tail = _sub(tail, rf"(setSeaWaterLevel\s+){num}", f"{lv.sea_level:g}")
        text = _grid(head + mark + tail, lv.n, lv.scale)
        if lv.has_legacy:
            highres.write(lv, bk, text, ys)
        bk.keep(f).write_bytes(text.encode("latin-1"))
        mat = p / "HeightmapPrimary.mat"
        if not mat.exists() or mat.stat().st_size != lv.mat.size or lv.low_n and not (p / highres.LEGACY / mat.name).exists():
            highres.write_materials(lv, bk)
        highres.hook(lv, bk)
        f = p / "Terrain.con"
        t = _sub(_read(f), rf"(terrain\.primaryWorldScale\s+{num}/){num}", f"{ys:.9g}")
        if "secondary" in lv.dirty:
            t = _sub(t, rf"(terrain\.secondaryWorldScale\s+{num}/){num}", f"{ss:.9g}")
        bk.keep(f).write_bytes(t.encode("latin-1"))
    if "geo" in lv.dirty and lv.geo:
        f = p / GEO_FILE
        f.parent.mkdir(parents=True, exist_ok=True)
        bk.keep(f).write_text(json.dumps({"lat": lv.geo[0], "lon": lv.geo[1], "scale": lv.geo_fit[0], "turn": lv.geo_fit[1]}), "utf-8")


def _save_ground(lv: Level, bk: Backup) -> None:
    p = lv.path
    if {"ground", "slots"} & lv.dirty:
        f = p / "Editor" / "GroundProperties.con"
        t = _read(f)
        if t:
            was = _load_layers(t)
            for i, l in enumerate(lv.layers):
                for key, val in (("DetailTexture", f'"{l.detail_texture}"'), ("Material", l.material),
                                 ("TopTiling", str(l.top_tiling)), ("LowDetailType", str(l.low_detail)), ("ColorTexture", f'"{l.color_texture}"'),
                                 ("PlaneMap", str(l.plane_map)), ("SideTiling", "{:g}/{:g}".format(*l.side_tiling))) if was[i] != l else ():
                    if not re.search(rf"GroundProperties\.Set{key}[ \t]+{i}[ \t]", t, re.I):       # some maps do not name every setting
                        t = t.rstrip() + f"\r\nGroundProperties.Set{key} {i} {val}\r\n"
                    t = _sub(t, rf"(GroundProperties\.Set{key}[ \t]+{i}[ \t]+)[^\r\n]+", val)
        else:
            from .newlevel import _ground
            t = _ground(lv).replace("\n", "\r\n")
            f.parent.mkdir(parents=True, exist_ok=True)
        bk.keep(f).write_bytes(t.encode("latin-1"))
    if "mat" in lv.dirty:
        from . import highres
        highres.write_materials(lv, bk)
    t = lv.tile_px
    for r, c in lv.dirty_tiles["color"]:
        f = p / "Editor" / "Colormaps" / f"tx{c:02d}x{r:02d}.dds"
        dds.write32(bk.keep(f), lv.color[r * t:(r + 1) * t, c * t:(c + 1) * t])
    for r, c in lv.dirty_tiles["weights"]:
        w = lv.weights[r * t:(r + 1) * t, c * t:(c + 1) * t]
        for half in (0, 1):
            f = p / "Editor" / "Detailmaps" / f"tx{c:02d}x{r:02d}_{half + 1}.dds"
            dds.write32(bk.keep(f), w[..., half * 3:half * 3 + 3][..., _CH], 0)
    from . import around
    around.save(lv, bk)
    around.save_low(lv, bk)


# ---------------------------------------------------------------- nowa mapa
def blank(path: str | Path, n: int, scale: float, base: float = 20.0, height_max: float = 100.0) -> Level:
    """Płaska mapa w pamięci. Pliki powstają dopiero w write_skeleton() i save()."""
    path = Path(path)
    if not re.fullmatch(r"[a-z0-9_]+", path.name):
        raise ValueError("Map name: only lowercase letters a-z, digits and underscores")
    if n not in (257, 513, 1025, 2049, 4097):
        raise ValueError("The grid size must be 257, 513, 1025, 2049 or 4097")
    low_n = 1025 if n > 1025 else 0
    tiles = ((low_n or n) - 1) // PATCH
    c = tiles * 512
    color = np.empty((c, c, 3), np.uint8)
    color[:] = DEFAULT_LAYERS[1].color
    weights = np.zeros((c, c, 6), np.uint8)
    weights[..., 1] = 255
    lv = Level(path, n, scale, height_max, np.full((n, n), base, np.float32),
               np.full((n, n), 5, np.uint8), color, weights, tiles, list(DEFAULT_LAYERS),
               {k: np.full((SEC_N, SEC_N), base, np.float32) for k in SECONDARY}, height_max, low_n=low_n)
    if scale == 1 and n > SEC_N:                # the surroundings have the grid of the map
        from . import around
        lv.low_sec = SEC_N
        around.adopt(lv, np.full((3 * n - 2, 3 * n - 2), base, np.float32))
    lv.sec_color = np.empty((1536, 1536, 3), np.uint8)
    lv.sec_color[:] = DEFAULT_LAYERS[1].color
    lv.sec_low = np.empty_like(lv.sec_color)
    lv.sec_low[:] = 255, 0, 0                   # slightly bumpy, like most ground
    lv.mark_all()
    return lv


def fill_ground(lv: Level, layer: int, texture: np.ndarray | None = None) -> None:
    """Jedna warstwa detalu na całej mapie. texture: powtarzana tekstura koloru, bez niej jednolita barwa warstwy."""
    lv.weights[:] = 0
    lv.weights[..., layer] = 255
    lv.sec_low[:] = {1: (255, 0, 0), 2: (0, 0, 255)}.get(lv.layers[layer].low_detail, (0, 0, 0))
    n = lv.color.shape[0]
    if texture is None:
        lv.color[:] = lv.sec_color[:] = lv.layers[layer].color
    else:
        lv.color[:] = texture[np.ix_(np.arange(n) % texture.shape[0], np.arange(n) % texture.shape[1])]
        lv.sec_color[:] = texture.reshape(-1, 3).mean(0).round()
    lv.update_materials()
    lv.mark_all()


def extend_secondary(lv: Level) -> None:
    """Otoczenie z przedłużonych krawędzi mapy (gdy nie ma danych rzeczywistych)."""
    from . import around
    if lv.low_sec:
        around.adopt(lv, np.pad(lv.height, lv.n - 1, mode="edge"))
        lv.dirty.add("secondary")
        return
    around.split(lv)
    idx = np.linspace(0, lv.n - 1, SEC_N).round().astype(int)
    e = lv.height[np.ix_(idx, idx)]
    for k, (dx, dz) in SECONDARY.items():
        r = {-1: np.zeros(SEC_N, int), 0: np.arange(SEC_N), 1: np.full(SEC_N, SEC_N - 1)}[dz]
        c = {-1: np.zeros(SEC_N, int), 0: np.arange(SEC_N), 1: np.full(SEC_N, SEC_N - 1)}[dx]
        lv.secondary[k] = e[np.ix_(r, c)].copy()
    lv.dirty.add("secondary")
