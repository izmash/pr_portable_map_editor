"""Compiles a saved map for the game, as BF2Editor does when it saves "Compiled Terrain", "Compiled Detail- and ColorTextures",
"Undergrowth" and the overgrowth, and in Compile > Generate Overgrowth Atlas.

The sources are the files in the Editor folder and the heights, plants and settings of the level. What was saved but not compiled
yet is remembered in the map itself (Editor/bf2pme_uncompiled.json), so nothing is lost when the program is closed in between.
Lightmaps are not made here, but in bake.py.
"""
from __future__ import annotations

import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import dds, plant_atlas
from .grass import squares
from .highres import coarse
from .level import _CH, Backup, Level, _read, _resize
from .overgrowth_compile import Forest, collision
from .terrain_compile import _vec, compile_terrain

STATE = "Editor/bf2pme_uncompiled.json"
PARTS = ("terrain", "textures", "overgrowth", "undergrowth")
NAMES = {"terrain": "terrain", "textures": "terrain textures", "overgrowth": "overgrowth", "undergrowth": "undergrowth"}
# quarter turns between the editor's picture of a surrounding tile and the compiled one, by tile number
TURNS = (1, 0, 0, 3, 3, 2, 2, 1)
HEMI = 1024


def _state(lv: Level) -> dict:
    try:
        d = json.loads((lv.path / STATE).read_text("utf-8"))
        return {k: d[k] for k in PARTS if d.get(k)}
    except (OSError, ValueError, AttributeError):
        return {}


def _write_state(lv: Level, d: dict) -> None:
    f = lv.path / STATE
    if d:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d), "utf-8")
    else:
        f.unlink(missing_ok=True)


def mark(lv: Level, part: str, *what) -> None:
    """Remembers that something was saved and waits for compiling. what: names of tiles for textures, a mark for the rest."""
    d = _state(lv)
    d[part] = sorted(set(d.get(part, [])) | {str(w) for w in what or ("all",)})
    _write_state(lv, d)


def tile_names(lv: Level) -> list[str]:
    return [f"tx{c:02d}x{r:02d}" for r in range(lv.tiles) for c in range(lv.tiles)]


def _newer(p: Path, sources, compiled, most: float = 120) -> bool:
    """A source was saved after the compiled files were made. Two minutes of difference may come from copying the map."""
    t = lambda names: [(p / n).stat().st_mtime for n in names if (p / n).exists()]
    a, b = t(sources), t(compiled)
    return bool(a and b) and max(a) > min(b) + most


def outdated(lv: Level) -> dict[str, list[str]]:
    """Parts whose compiled files are older than what they are made from: saved in a version of this program that did not compile
    yet, or in BF2Editor without compiling."""
    d, p, heights = {}, lv.path, ["HeightmapPrimary.raw"]
    if _newer(p, heights + [f.name for f in p.glob("HeightmapSecondary_*.raw")], ["terraindata.raw"]):
        d["terrain"] = ["all"]
    old = [t for t in tile_names(lv) if _newer(p, [f"Editor/Colormaps/{t}.dds"], [f"Colormaps/{t}.dds"])
           or _newer(p, [f"Editor/Detailmaps/{t}_1.dds", f"Editor/Detailmaps/{t}_2.dds"], [f"Detailmaps/{t}_1.dds"])]
    old += [f"tx_s{i}" for i in range(8) if _newer(p, [f"Editor/Colormaps/tx_s{i}.dds"], [f"Colormaps/tx_s{i}.dds"])]
    if old:
        d["textures"] = old
    if _newer(p, ["Overgrowth/Overgrowth.con"], ["Overgrowth/OvergrowthAtlas.tai"]):
        d["overgrowth"] = ["all"]
    elif _newer(p, ["Overgrowth/Overgrowth.raw"] + heights, ["Overgrowth/OvergrowthCollision.con"]):
        d["overgrowth"] = ["places"]
    if _newer(p, ["Undergrowth.cfg"], ["Undergrowth.dat"]):
        d["undergrowth"] = ["all"]
    return d


def waiting(lv: Level) -> dict[str, list[str]]:
    """Parts to compile: changed since the last compiling, older than their sources, or never compiled at all."""
    d, p = _state(lv), lv.path
    for k, v in outdated(lv).items():
        d[k] = sorted(set(d.get(k, [])) | set(v))
    if not (p / "terraindata.raw").exists():
        d["terrain"] = ["all"]
    new = {t for t in tile_names(lv) if not (p / "Colormaps" / f"{t}.dds").exists() or not (p / "Detailmaps" / f"{t}_1.dds").exists()}
    new |= {f"tx_s{i}" for i in range(8) if not (p / "Colormaps" / f"tx_s{i}.dds").exists()}
    if new:
        d["textures"] = sorted(new | set(d.get("textures", [])))
    if not (p / "Overgrowth" / "OvergrowthCollision.con").exists() or not (p / "Overgrowth" / "OvergrowthAtlas.tai").exists():
        d["overgrowth"] = ["all"]
    if not (p / "Undergrowth.dat").exists():
        d["undergrowth"] = ["all"]
    return {k: d[k] for k in PARTS if k in d}


# ---------------------------------------------------------------- ground textures
def _source(folder: Path, name: str, channels, size: int = 512) -> np.ndarray | None:
    f = folder / f"{name}.dds"
    return _resize(dds.read(f)[..., channels], size) if f.exists() else None


def _low(weights: np.ndarray, layers) -> np.ndarray:
    """Which of the two low detail textures the ground uses: red for type 1, blue for type 2."""
    out = np.zeros(weights.shape[:2] + (3,), np.float32)
    for i, l in enumerate(layers[:6]):
        if l.low_detail in (1, 2):
            out[..., 0 if l.low_detail == 1 else 2] += weights[..., i]
    return np.clip(out, 0, 255)


def _half(a: np.ndarray, size: int) -> np.ndarray:
    k = a.shape[0] // size
    return a.reshape(size, k, size, k, -1).mean((1, 3), dtype=np.float32) if k > 1 else a.astype(np.float32)


def tile_textures(lv: Level, name: str) -> dict[str, bytes | None]:
    """Compiled files of one tile of the playable area. None: a file the tile does not need."""
    E, out = lv.path / "Editor", {}
    color = _source(E / "Colormaps", name, [0, 1, 2])
    if color is not None:
        out[f"Colormaps/{name}.dds"] = dds.dxt1_mips(color, 10)
    halves = [_source(E / "Detailmaps", f"{name}_{k}", _CH) for k in (1, 2)]
    if halves[0] is not None:
        w = np.concatenate([halves[0], halves[1] if halves[1] is not None else np.zeros_like(halves[0])], -1)
        small = _half(w, 256)
        out[f"Detailmaps/{name}_1.dds"] = dds.r5g6b5(small[..., :3][..., _CH])
        out[f"Detailmaps/{name}_2.dds"] = dds.r5g6b5(small[..., 3:][..., _CH]) if w[..., 3:].any() else None
        out[f"LowDetailmaps/{name}.dds"] = dds.dxt1_mips(_low(small, lv.layers), 9)
    return out


def light(lv: Level) -> tuple[np.ndarray, np.ndarray]:
    """Colours of the sun and the shade on the ground."""
    sky = _read(lv.path / "Sky.con")
    return tuple(np.float32(_vec(sky, k, d)) for k, d in (("terrain.sunColor", (.97, .81, .57)), ("terrain.GIColor", (.63, .7, .75))))


def around(lv: Level, i: int) -> dict[str, bytes | None]:
    """Compiled files of tile i of the surroundings. The game does not light them, so the light is painted in."""
    E, name, out = lv.path / "Editor", f"tx_s{i}", {}
    color = _source(E / "Colormaps", name, [0, 1, 2])
    if color is not None:
        sun, shade = light(lv)
        baked = _source(E / "Lightmaps", name, [0, 1, 2])
        lit = shade + sun if baked is None else baked[..., 2:3] / 255 * shade + baked[..., 1:2] / 255 * sun
        out[f"Colormaps/{name}.dds"] = dds.dxt1_mips(np.clip(np.rot90(color * lit, TURNS[i]), 0, 255), 10)
    low = _source(E / "LowDetailmaps", name, [0, 1, 2])
    if low is not None:
        out[f"LowDetailmaps/{name}.dds"] = dds.dxt1_mips(np.rot90(_half(low, 256), TURNS[i]), 9)
    return out


def textures(lv: Level, bk: Backup, names: list[str], progress=lambda f: None) -> int:
    names = tile_names(lv) + [f"tx_s{i}" for i in range(8)] if "all" in names else names
    done = 0
    with ThreadPoolExecutor(4) as pool:
        for k, files in enumerate(pool.map(lambda n: around(lv, int(n[4:])) if n.startswith("tx_s") else tile_textures(lv, n), names)):
            for f, data in files.items():
                f = lv.path / f
                if data is None:
                    if f.exists():
                        bk.keep(f).unlink()
                    continue
                f.parent.mkdir(parents=True, exist_ok=True)
                bk.keep(f).write_bytes(data)
                done += 1
            progress((k + 1) / len(names))
    return done


def ground_hemi(lv: Level) -> bytes:
    """Colour of the ground seen by objects and vehicles from below, north at the top. Alpha is the light: full here."""
    from PIL import Image
    a = np.asarray(Image.fromarray(lv.color[::-1]).resize((HEMI, HEMI), Image.BOX))
    return dds.head(HEMI, HEMI, b"DXT5", 1, HEMI * HEMI) + dds.dxt5_block(np.dstack([a, np.full((HEMI, HEMI), 255, np.uint8)]))


# ---------------------------------------------------------------- everything together
def run(lv: Level, growth: dict, meshes, mod: Path, bk: Backup, only: dict[str, list[str]] | None = None, progress=lambda s, f: None) -> list[str]:
    """Compiles the waiting parts, or the given ones. Returns what the user should know.

    A part that cannot be compiled (e.g. a plant model is missing) leaves its old files alone and stays on the waiting list."""
    todo, p, notes = waiting(lv) if only is None else only, lv.path, []
    game, d = Path(mod).parent.parent, _state(lv)
    crlf = lambda t: t.replace("\r\n", "\n").replace("\n", "\r\n").encode("latin-1", "replace")

    def put(name: str, data: bytes):
        f = p / name
        f.parent.mkdir(parents=True, exist_ok=True)
        bk.keep(f).write_bytes(data)

    for part in PARTS:
        if part not in todo:
            continue
        progress(f"Compiling {NAMES[part]}…", 0.0)
        step = lambda f, s=f"Compiling {NAMES[part]}…": progress(s, f)
        try:
            if part == "terrain":
                put("terraindata.raw", compile_terrain(lv, step))
            elif part == "textures":
                if not (p / "Editor" / "Colormaps").is_dir():
                    raise ValueError("the Editor folder of this map has no ground textures")
                textures(lv, bk, todo[part], step)
                src = game / "bf2editor/RawData/Common/Terrain/Textures/LowDetail/defaultLowDetail.dds"
                if not (p / "lowdetailtexture.dds").exists() and src.exists():
                    shutil.copyfile(src, p / "lowdetailtexture.dds")
                if not (p / "groundhemi.dds").exists():
                    put("groundhemi.dds", ground_hemi(lv))
            elif part == "overgrowth":
                g = growth["over"]
                if "all" in todo[part] or not (p / "Overgrowth" / "OvergrowthAtlas.tai").exists():
                    statics = _read(p / "StaticObjects.con")
                    sheet, tai, missing = plant_atlas.overgrowth(meshes, g, p.name, Path(mod).name, plant_atlas.placed_plants(statics))
                    put("Overgrowth/OvergrowthAtlas0.dds", sheet)
                    put("Overgrowth/OvergrowthAtlas.tai", crlf(tai))
                    if missing:
                        notes.append("Overgrowth atlas without: " + ", ".join(missing) + ".")
                step(.4)
                trees = Forest().patches(lv.over, lv.plant_step(len(lv.over)), g, meshes, lv.even)
                low = coarse(lv)
                put("Overgrowth/OvergrowthCollision.con", crlf(collision(trees, low.height, low.scale)))
                if not (p / "Overgrowth" / "OvergrowthShadowmap.raw").exists():
                    put("Overgrowth/OvergrowthShadowmap.raw", b"\xff" * lv.over.size)
            else:
                old = _old_grass(p)
                g = growth["under"]
                side = squares(lv, g)[1] if lv.even else 0.0
                sheet, tai, dat = plant_atlas.undergrowth(g, game, p.name, Path(mod).name, old, side)
                put("UndergrowthAtlas0.dds", sheet)
                put("UndergrowthAtlas.tai", crlf(tai))
                put("Undergrowth.dat", dat)
        except (OSError, ValueError, KeyError) as e:
            notes.append(f"Not compiled – {NAMES[part]}: {e}.")
            d[part] = sorted(set(d.get(part, [])) | set(todo[part]))
            continue
        if part in d:
            left = set(d[part]) - set(todo[part]) if part == "textures" and "all" not in todo[part] else set()
            d[part] = sorted(left)
    _write_state(lv, {k: v for k, v in d.items() if v})
    return notes


def _old_grass(path: Path):
    """Pictures of grass textures cut out of the atlas the map already has. Read before the new atlas replaces it."""
    f, sheet = path / "UndergrowthAtlas0.dds", None
    rows = re.findall(r"(?m)^([^#\s]\S*)\s+[^,\r\n]+,\s*0,\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)", _read(path / "UndergrowthAtlas.tai"))
    where = {Path(n.replace("\\", "/")).stem.lower(): [float(v) for v in r] for n, *r in rows}
    if f.exists() and where:
        sheet = dds.read(f)

    def old(name: str):
        r = where.get(name.lower())
        if sheet is None or r is None:
            return None
        h, w = sheet.shape[:2]
        x, y, dx, dy = r[0] * w, r[1] * h, r[2] * w, r[3] * h
        return sheet[round(y):round(y + dy), round(x):round(x + dx)]
    return old
