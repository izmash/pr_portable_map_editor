"""Niebo, słońce, mgła i woda: podmiana wartości w Sky.con i Water.con bez ruszania reszty pliku.

Lightmanager.sunDirection to kierunek, w którym biegnie światło, więc słońce stoi po przeciwnej stronie.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import dds

# wartości, które w pliku mają dwa zapisy: dla edytora i dla gry
PAIRS = {"terrain.sunColor": "LightSettings.TerrainSunColor", "terrain.GIColor": "LightSettings.TerrainSkyColor"}


def _rx(key: str):
    return re.compile(rf"(?im)^([ \t]*{re.escape(key)}[ \t]+)([^\r\n]*?)([ \t]*\r?)$")


def get(text: str, key: str, default=None):
    m = _rx(key).search(text)
    return m[2] if m else default


def nums(text: str, key: str, default=()) -> tuple[float, ...]:
    try:
        return tuple(float(q) for q in get(text, key, "").split("/"))
    except ValueError:
        return tuple(default)


def put(text: str, key: str, value) -> str:
    v = value if isinstance(value, str) else "/".join(f"{q:.6g}" for q in value) if isinstance(value, (tuple, list)) else f"{value:g}"
    for k in (key, PAIRS.get(key)):
        if k is None:
            continue
        if _rx(k).search(text):
            text = _rx(k).sub(lambda m: m[1] + v + m[3], text)
        elif k == key:
            nl = "\r\n" if "\r\n" in text else "\n"
            text += ("" if not text or text.endswith("\n") else nl) + f"{k} {v}{nl}"
    return text


def sun_angles(text: str) -> tuple[float, float]:
    """(azymut, wysokość) słońca w stopniach. Azymut jak na kompasie: 0 północ, 90 wschód."""
    d = -np.array(nums(text, "Lightmanager.sunDirection", (-0.45, -0.65, 0.61)))
    if len(d) != 3 or not np.linalg.norm(d):
        return 135.0, 45.0
    d /= np.linalg.norm(d)
    return float(np.degrees(np.arctan2(d[0], d[2])) % 360), float(np.degrees(np.arcsin(np.clip(d[1], -1, 1))))


def set_sun(text: str, azimuth: float, height: float) -> str:
    a, h = np.radians(azimuth), np.radians(height)
    d = tuple(float(q) + 0.0 for q in np.round([-np.sin(a) * np.cos(h), -np.sin(h), -np.cos(a) * np.cos(h)], 6))
    return put(put(text, "Lightmanager.sunDirection", d), "Skydome.flareDirection", d)


WIND = "windManager.globalWindSpeed", "windManager.globalWindDirection"


def wind(text: str) -> tuple[float, float] | None:
    """(strength, compass direction the wind blows to) from tmp.con, None: the map does not set it. PR maps write the direction as
    a vector of any length, so the strength is the speed times that length."""
    s, d = nums(text, WIND[0]), nums(text, WIND[1])
    if not s and not d:
        return None
    s, d = s[0] if s else 1.0, d if len(d) == 3 else (1.0, 0.0, 0.0)
    return float(s * np.hypot(d[0], d[2])), float(np.degrees(np.arctan2(d[0], d[2])) % 360)


def set_wind(text: str, value: tuple[float, float] | None) -> str:
    if value is None:
        return re.sub(r"(?im)^[ \t]*windManager\.globalWind(?:Speed|Direction)\b[^\n]*\n?", "", text)
    a = np.radians(value[1])
    return put(put(text, WIND[0], float(value[0])), WIND[1], tuple(float(q) + 0.0 for q in np.round([np.sin(a), 0, np.cos(a)], 4)))


def hook_tmp(init: str) -> str:
    """Init.con has to run tmp.con."""
    if re.search(r"(?im)^\s*run\s+tmp\.con", init):
        return init
    nl = "\r\n" if "\r\n" in init else "\n"
    return init.rstrip() + f"{nl}{nl}run tmp.con v_arg1{nl}"


def adopt(own: str, other: str, name: str) -> str:
    """Cudze ustawienia dla mapy name. Odwołania do plików tamtej mapy zostają takie, jak były u nas."""
    out = []
    for l in other.replace("\r\n", "\n").split("\n"):
        m = re.search(r"(?i)\blevels[/\\]([^/\\\s]+)", l)
        if m and m[1].lower() != name.lower():
            k = l.split()[0]
            v = get(own, k)
            if v is None:
                continue
            l = f"{k} {v}"
        out.append(l)
    return "\n".join(out).replace("\n", "\r\n" if "\r\n" in own else "\n")


def env(sky: str, water: str) -> dict:
    """Światło, mgła i woda dla podglądu 3D."""
    d = nums(sky, "Lightmanager.sunDirection", (-0.45, -0.65, 0.61))
    f = nums(sky, "Renderer.fogStartEndAndBase", (100, 750, 0, 1))
    c = lambda t, k, q, s=1.0: tuple(np.clip(np.array((nums(t, k, q) + (0, 0, 0))[:3]) / s, 0, 2))
    return {"sun_dir": tuple(-q for q in d), "sun": c(sky, "terrain.sunColor", (.91, .85, .72)),
            "sky": c(sky, "terrain.GIColor", (.97, .93, .84)), "osun": c(sky, "Lightmanager.staticSunColor", (.86, .82, .75)),
            "osky": c(sky, "Lightmanager.staticSkyColor", (.66, .62, .58)),
            "lamp": c(sky, "Lightmanager.singlePointColor", (0, 0, 0)),
            "tree_sun": c(sky, "Lightmanager.treeSunColor", (1.0, .94, .80)), "tree_amb": c(sky, "Lightmanager.treeAmbientColor", (.90, .90, .80)),
            "fog_color": c(sky, "Renderer.fogColor", (186, 204, 206), 255), "fog": (f[0], max(f[1], f[0] + 1)), "fog_on": True,
            "water": c(water, "renderer.waterColor", (.31, .27, .18)),
            "shine": (nums(water, "renderer.waterSpecularColor", (0,) * 4) + (0,) * 4)[:4], "shine_power": (nums(water, "renderer.waterSpecularPower", (2,)) or (2,))[0],
            "wave": (*(nums(water, "renderer.waterScroll", (0, 0)) + (0, 0))[:2], (nums(water, "renderer.waterAnimSpeed", (100,)) or (100,))[0])}


def texture(mod: Path, level: Path | None, name: str | None) -> Path | None:
    """Plik tekstury z Sky.con: zwykle z moda, czasem z folderu mapy."""
    n = (name or "").replace("\\", "/").strip().strip("/")
    if not n:
        return None
    n = n if n.lower().endswith(".dds") else n + ".dds"
    m = re.match(r"(?i)levels/[^/]+/(.+)", n)
    for f in ([level / m[1]] if m and level else []) + [mod / n]:
        if f.is_file():
            return f
    return None


def dome(text: str, mod: Path, level: Path | None = None) -> dict | None:
    """Kopuła nieba dla podglądu 3D albo None, gdy nie ma tekstury."""
    f = texture(mod, level, get(text, "Skydome.skyTexture"))
    if f is None:
        return None
    on = [get(text, f"Skydome.hasCloudLayer{k}") == "1" for k in ("", "2")]
    w = (nums(text, "Skydome.cloudLerpFactors", (.5, .5)) + (.5, .5))[:2] if all(on) else (1.0, 1.0)     # wagi działają tylko przy dwóch warstwach
    clouds = [(texture(mod, level, get(text, f"Skydome.cloudTexture{k}")), q) for k, q, i in zip(("", "2"), w, on) if i]
    fade = (nums(text, "Skydome.fadeCloudsDistances", (1000, 1100)) + (1100, 1100))[:2]
    return {"sky": f, "rot": (nums(text, "Skydome.domeRotation", (0,)) or (0,))[0], "clouds": [c for c in clouds if c[0]], "fade": fade}


def picture(f: Path, size: tuple[int, int], cloud: bool) -> np.ndarray:
    """(h, w, 3) for a list. A sky is the whole panorama with the horizon at the bottom, clouds lie on blue as they do in the game."""
    a = dds.read_small(f, max(size)).astype(np.float32)
    w, h = size
    if cloud:                                               # a strip of the tile, not a squeezed one
        n = max(round(a.shape[1] * h / w), 1)
        a = np.tile(a, (-(-n // a.shape[0]), 1, 1))[:n]
        al = np.clip(a[..., 3:] / 255 * 1.6, 0, 1)
        a = a[..., :3] * al + np.float32([84, 128, 178]) * (1 - al)
    y, x = (np.arange(h) + 0.5) * a.shape[0] / h, (np.arange(w) + 0.5) * a.shape[1] / w
    return np.ascontiguousarray(a[y.astype(int)][:, x.astype(int), :3].clip(0, 255).astype(np.uint8))


@lru_cache(4)
def suffixes(mod: Path) -> dict[str, int]:
    """Custom texture suffixes that PR maps use -> how many textures of the mod have such a version. Takes a second or two."""
    used = set()
    for f in (Path(mod) / "levels").glob("*/[Ii]nit.con"):
        try:
            used.update(m.lower() for m in re.findall(r'(?im)^[ \t]*texturemanager\.customTextureSuffix[ \t]+"?(\w+)', f.read_text("latin-1")))
        except OSError:
            pass
    count = dict.fromkeys(used, 0)
    for _, _, files in os.walk(Path(mod) / "objects"):
        names = {f[:-4].lower() for f in files if f[-4:].lower() == ".dds"}
        for n in names:
            for k, c in enumerate(n):
                if c == "_" and n[k + 1:] in count and n[:k] in names:
                    count[n[k + 1:]] += 1
    return dict(sorted(((k, v) for k, v in count.items() if v), key=lambda i: (-i[1], i[0])))


def textures(mod: Path, sub: str) -> list[str]:
    d = mod / "common" / "textures" / sub
    return sorted({f.stem.lower() for f in d.glob("*.dds")}) if d.exists() else []
