"""Teren i zdjęcia z prawdziwego świata.

Polska: Geoportal (GUGiK) - model terenu 1 m oraz ortofotomapa.
Świat:  AWS Terrain Tiles (Terrarium) oraz mozaika Sentinel-2 cloudless (EOX).
"""
from __future__ import annotations

import io
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

import numpy as np
import requests
from PIL import Image

from .i18n import _t

NMT = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/NMT/GRID1/WCS/DigitalTerrainModelFormatTIFF"
ORTO = "https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/"
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
S2 = "https://tiles.maps.eox.at/wms"
HEADERS = {"User-Agent": "bf2-map-editor/1.0"}
ATTRIBUTION = (_t("Dane: Geoportal/GUGiK; Terrain Tiles (AWS); Sentinel-2 cloudless by EOX (Copernicus Sentinel data)"))
Progress = Callable[[str], None]


class GeoError(RuntimeError):
    pass


# ---------------------------------------------------------------- współrzędne
def parse_coords(text: str) -> tuple[float, float]:
    """'52.1, 19.3', '52°06'30"N 19°18'0"E' albo link z Map Google -> (szer., dł.)."""
    m = re.search(r"@(-?\d+\.\d+),(-?\d+\.\d+)", text)
    if m:
        lat, lon = float(m[1]), float(m[2])
    elif re.search(r"[NSEW°]", text, re.I):
        part = r"(\d+(?:[.,]\d+)?)\s*°?\s*(?:(\d+(?:[.,]\d+)?)\s*['′’]\s*)?(?:(\d+(?:[.,]\d+)?)\s*(?:\"|″|”|'')\s*)?"
        ms = re.findall(part + r"([NSEW])", text, re.I)
        if len(ms) != 2:
            raise ValueError(_t("Nie rozumiem współrzędnych"))
        v = {}
        for d, mi, s, h in ms:
            f = lambda q: float(q.replace(",", ".")) if q else 0.0
            a = f(d) + f(mi) / 60 + f(s) / 3600
            v["lat" if h.upper() in "NS" else "lon"] = -a if h.upper() in "SW" else a
        if len(v) != 2:
            raise ValueError(_t("Podaj szerokość i długość geograficzną"))
        lat, lon = v["lat"], v["lon"]
    else:
        m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*", text)
        if not m:
            raise ValueError(_t("Podaj współrzędne w postaci: 52.2297, 21.0122"))
        lat, lon = float(m[1]), float(m[2])
    if not (-80 <= lat <= 80 and -180 <= lon <= 180):
        raise ValueError(_t("Współrzędne poza zakresem"))
    return lat, lon


class TM:
    """Odwzorowanie poprzeczne Merkatora na elipsoidzie GRS80 (szereg Krügera)."""
    A, F = 6378137.0, 1 / 298.257222101

    def __init__(self, lon0: float, k: float = 1.0, fe: float = 0.0, fn: float = 0.0):
        n = self.F / (2 - self.F)
        self.lon0, self.k, self.fe, self.fn = math.radians(lon0), k, fe, fn
        self.R = self.A / (1 + n) * (1 + n**2 / 4 + n**4 / 64)
        self.al = (n / 2 - 2 * n**2 / 3 + 5 * n**3 / 16, 13 * n**2 / 48 - 3 * n**3 / 5, 61 * n**3 / 240)
        self.be = (n / 2 - 2 * n**2 / 3 + 37 * n**3 / 96, n**2 / 48 + n**3 / 15, 17 * n**3 / 480)
        self.e = math.sqrt(self.F * (2 - self.F))

    def fwd(self, lat, lon):
        p, l = np.radians(lat), np.radians(lon) - self.lon0
        t = np.sinh(np.arctanh(np.sin(p)) - self.e * np.arctanh(self.e * np.sin(p)))
        xi, eta = np.arctan2(t, np.cos(l)), np.arctanh(np.sin(l) / np.sqrt(1 + t * t))
        x, y = eta, xi
        for j, a in enumerate(self.al, 1):
            y = y + a * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
            x = x + a * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        return self.fe + self.k * self.R * x, self.fn + self.k * self.R * y

    def inv(self, e, n):
        xi, eta = (np.asarray(n) - self.fn) / (self.k * self.R), (np.asarray(e) - self.fe) / (self.k * self.R)
        x, y = eta, xi
        for j, b in enumerate(self.be, 1):
            y = y - b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
            x = x - b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
        tc = np.sin(y) / np.hypot(np.sinh(x), np.cos(y))      # tan szerokości konforemnej
        t = tc
        for _ in range(4):
            s = np.sinh(self.e * np.arctanh(self.e * t / np.sqrt(1 + t * t)))
            f = t * np.sqrt(1 + s * s) - s * np.sqrt(1 + t * t) - tc
            t = t - f * (1 + (1 - self.e**2) * t * t) / (
                (1 - self.e**2) * np.sqrt(1 + t * t) * np.sqrt(1 + (t * np.sqrt(1 + s * s) - s * np.sqrt(1 + t * t))**2))
        return np.degrees(np.arctan(t)), np.degrees(self.lon0 + np.arctan2(np.sinh(x), np.cos(y)))


PL1992 = TM(19.0, 0.9993, 500000.0, -5300000.0)


@dataclass
class Frame:
    """Lokalny układ metryczny ze środkiem mapy w (0, 0) i północą w górę."""
    lat: float
    lon: float

    def __post_init__(self):
        self.tm = TM(self.lon)
        self.e0, self.n0 = map(float, self.tm.fwd(self.lat, self.lon))

    def lonlat(self, x, z):
        lat, lon = self.tm.inv(np.asarray(x) + self.e0, np.asarray(z) + self.n0)
        return lon, lat


def in_poland(lat: float, lon: float) -> bool:
    return 49.0 <= lat <= 54.9 and 14.1 <= lon <= 24.2


# ---------------------------------------------------------------- sieć
def _get(url: str, params: dict | list | None = None, tries: int = 3) -> bytes:
    err = None
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=(10, 45))
            if r.status_code == 404:
                raise GeoError(_t("Brak danych (404): {0}").format(url))
            r.raise_for_status()
            if "image" not in r.headers.get("content-type", ""):
                raise requests.RequestException(_t("serwer zwrócił komunikat zamiast obrazu"))
            return r.content
        except requests.RequestException as e:
            err = e
            time.sleep(1 + i)
    raise GeoError(_t("Nie udało się pobrać danych z {0}: {1}").format(url.split('/')[2], err))


def _bilinear(img: np.ndarray, col: np.ndarray, row: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    col, row = np.clip(col, 0, w - 1.001), np.clip(row, 0, h - 1.001)
    j, i = col.astype(np.int32), row.astype(np.int32)
    fx, fy = (col - j).astype(np.float32), (row - i).astype(np.float32)
    if img.ndim == 3:
        fx, fy = fx[..., None], fy[..., None]
    return ((img[i, j] * (1 - fx) + img[i, j + 1] * fx) * (1 - fy)
            + (img[i + 1, j] * (1 - fx) + img[i + 1, j + 1] * fx) * fy)


def _mosaic(boxes, fetch, workers, progress, label):
    done, out = 0, []
    with ThreadPoolExecutor(workers) as ex:
        for r in ex.map(fetch, boxes):
            done += 1
            progress(f"{label}: {done}/{len(boxes)}")
            out.append(r)
    return out


def _grid(x0: float, z0: float, size: float, n: int, centers: bool):
    s = size / n if centers else size / (n - 1)
    a = np.arange(n) * s + (s / 2 if centers else 0)
    return np.meshgrid(x0 + a, z0 + a)


# ---------------------------------------------------------------- Polska
def _raster2180(e, n, res, tile, fetch, workers, progress, label, bands):
    """Składa raster EPSG:2180 (wiersz 0 na północy) pokrywający punkty i go próbkuje."""
    e0, n1 = math.floor(e.min() / res - 2) * res, math.ceil(n.max() / res + 2) * res
    w, h = math.ceil((e.max() - e0) / res) + 3, math.ceil((n1 - n.min()) / res) + 3
    boxes = [(c, r, min(tile, w - c), min(tile, h - r)) for r in range(0, h, tile) for c in range(0, w, tile)]
    img = np.zeros((h, w, bands) if bands > 1 else (h, w), np.uint8 if bands > 1 else np.float32)
    parts = _mosaic(boxes, lambda b: fetch(e0 + b[0] * res, n1 - (b[1] + b[3]) * res,
                                           e0 + (b[0] + b[2]) * res, n1 - b[1] * res, b[2], b[3]),
                    workers, progress, label)
    for (c, r, bw, bh), p in zip(boxes, parts):
        img[r:r + bh, c:c + bw] = p
    return img, (e - e0) / res - 0.5, (n1 - n) / res - 0.5


def _nmt_tile(e0, n0, e1, n1, w, h):
    q = [("SERVICE", "WCS"), ("VERSION", "2.0.1"), ("REQUEST", "GetCoverage"),
         ("COVERAGEID", "DTM_PL-KRON86-NH_TIFF"), ("FORMAT", "image/tiff"),
         ("SUBSET", f"x({e0:.2f},{e1:.2f})"), ("SUBSET", f"y({n0:.2f},{n1:.2f})"),
         ("SCALESIZE", f"x({w}),y({h})")]
    im = Image.open(io.BytesIO(_get(NMT, q)))
    a = np.asarray(im, np.float32)
    return a if a.shape == (h, w) else np.asarray(im.resize((w, h), Image.NEAREST), np.float32)


def _orto_tile(e0, n0, e1, n1, w, h):
    q = {"SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "LAYERS": "Raster", "STYLES": "",
         "SRS": "EPSG:2180", "BBOX": f"{e0:.2f},{n0:.2f},{e1:.2f},{n1:.2f}", "WIDTH": w, "HEIGHT": h,
         "FORMAT": "image/jpeg"}
    # Żadna z usług nie pokrywa wszystkiego: poza swoim zakresem skali lub obszaru zwracają biel
    best, white = None, 2.0
    for service in ("HighResolution", "StandardResolution"):
        try:
            img = np.asarray(Image.open(io.BytesIO(_get(ORTO + service, q))).convert("RGB"))
        except GeoError:
            continue
        w_ = float((img.min(-1) > 252).mean())
        if w_ < white:
            best, white = img, w_
        if white < 0.05:
            break
    if best is None:
        raise GeoError(_t("Ortofotomapa nie odpowiada"))
    return best


# ---------------------------------------------------------------- świat
def _merc(lon, lat, z):
    s = 2**z * 256
    r = np.radians(lat)
    return (lon + 180) / 360 * s, (1 - np.arcsinh(np.tan(r)) / math.pi) / 2 * s


def _terrarium_tile(z, x, y):
    """Kafel wysokości. Puste miejsca (zdarzają się w źródle) uzupełnia mniej dokładnym poziomem."""
    a = np.asarray(Image.open(io.BytesIO(_get(TERRARIUM.format(z=z, x=x, y=y)))).convert("RGB"), np.float32)
    h = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    bad = h < -12000
    if bad.any():
        if z <= 5:
            raise GeoError(_t("Brak danych wysokościowych dla tego miejsca"))
        up = _terrarium_tile(z - 1, x // 2, y // 2)[(y % 2) * 128:(y % 2) * 128 + 128, (x % 2) * 128:(x % 2) * 128 + 128]
        h[bad] = np.asarray(Image.fromarray(up).resize((256, 256), Image.BILINEAR))[bad]
    return h


def _world_height(lon, lat, step, progress):
    z = int(np.clip(round(math.log2(156543.03 * math.cos(math.radians(float(lat.mean()))) / max(step, 8))), 6, 14))
    px, py = _merc(lon, lat, z)
    tx0, ty0 = int(px.min() // 256), int(py.min() // 256)
    tx1, ty1 = int((px.max() + 1) // 256), int((py.max() + 1) // 256)
    keys = [(x, y) for y in range(ty0, ty1 + 1) for x in range(tx0, tx1 + 1)]

    def one(k):
        return _terrarium_tile(z, k[0] % 2**z, k[1])

    img = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256), np.float32)
    for (x, y), a in zip(keys, _mosaic(keys, one, 8, progress, _t("Wysokości (świat)"))):
        img[(y - ty0) * 256:(y - ty0 + 1) * 256, (x - tx0) * 256:(x - tx0 + 1) * 256] = a
    return _bilinear(img, px - tx0 * 256 - 0.5, py - ty0 * 256 - 0.5).astype(np.float32)


def _world_photo(lon, lat, progress):
    lo0, lo1, la0, la1 = float(lon.min()), float(lon.max()), float(lat.min()), float(lat.max())
    pad = (la1 - la0) * 0.01
    lo0, lo1, la0, la1 = lo0 - pad, lo1 + pad, la0 - pad, la1 + pad
    n = int(np.clip((la1 - la0) * 111320 / 5, 256, 2048))     # źródło ma ok. 10 m na piksel
    progress(_t("Zdjęcie satelitarne Sentinel-2"))
    q = {"service": "WMS", "version": "1.1.1", "request": "GetMap", "layers": "s2cloudless-2020", "styles": "",
         "srs": "EPSG:4326", "bbox": f"{lo0},{la0},{lo1},{la1}", "width": n, "height": n, "format": "image/jpeg"}
    img = np.asarray(Image.open(io.BytesIO(_get(S2, q))).convert("RGB"))
    return _bilinear(img, (lon - lo0) / (lo1 - lo0) * n - 0.5, (la1 - lat) / (la1 - la0) * n - 0.5)


# ---------------------------------------------------------------- interfejs publiczny
def _smooth(a: np.ndarray, sigma: float) -> np.ndarray:
    r = max(1, int(sigma * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma)**2)
    k = (k / k.sum()).astype(np.float32)
    for ax in (0, 1):
        p = np.pad(a, [(r, r) if i == ax else (0, 0) for i in range(2)], mode="edge")
        a = sum(w * np.take(p, np.arange(a.shape[ax]) + i, axis=ax) for i, w in enumerate(k))
    return a.astype(np.float32)


def elevation(fr: Frame, x0, z0, size, n, progress: Progress = lambda s: None, detailed=True):
    """Wysokości n.p.m. w węzłach siatki n×n. Zwraca (tablica z wierszem 0 na południu, źródło)."""
    X, Z = _grid(x0, z0, size, n, False)
    lon, lat = fr.lonlat(X, Z)
    step = size / (n - 1)
    if detailed and in_poland(fr.lat, fr.lon):
        try:
            e, nn = PL1992.fwd(lat, lon)
            img, c, r = _raster2180(e, nn, max(1.0, step / 2), 1024, _nmt_tile, 4, progress, _t("Teren z Geoportalu"), 1)
            h = _bilinear(img, c, r).astype(np.float32)
            j = np.clip(np.rint(c), 0, img.shape[1] - 1).astype(int)
            i = np.clip(np.rint(r), 0, img.shape[0] - 1).astype(int)
            near = img[i, j]
            bad = ~np.isfinite(h) | (near <= -50) | (near == 0) | (h < near - 60)
            if bad.mean() < 0.5:
                if bad.any():        # np. teren za granicą: uzupełnij danymi globalnymi
                    w = _world_height(lon, lat, step, progress)
                    h[bad] = w[bad] + (np.median((h - w)[~bad]))
                return h, "Geoportal 1 m"
        except GeoError as ex:
            progress(_t("Geoportal nie odpowiada ({0}), używam danych globalnych").format(ex))
    h = _world_height(lon, lat, step, progress)
    if step < 10:
        h = _smooth(h, 8 / step)     # wygładza schodki po powiększeniu danych ~10-30 m
    return h, _t("Terrain Tiles (ok. 10-30 m)")


def photo(fr: Frame, x0, z0, size, n, progress: Progress = lambda s: None):
    """Zdjęcie n×n RGB uint8 z wierszem 0 na południu. Zwraca (obraz, źródło)."""
    X, Z = _grid(x0, z0, size, n, True)
    lon, lat = fr.lonlat(X, Z)
    if in_poland(fr.lat, fr.lon):
        try:
            e, nn = PL1992.fwd(lat, lon)
            img, c, r = _raster2180(e, nn, size / n, 2048, _orto_tile, 4, progress, _t("Ortofotomapa"), 3)
            out = np.clip(_bilinear(img, c, r), 0, 255).astype(np.uint8)
            blank = out.min(-1) > 252
            if blank.mean() < 0.02:
                return out, _t("Ortofotomapa Geoportal")
            if blank.mean() < 0.7:       # np. teren za granicą: dziury uzupełnia zdjęcie satelitarne
                far = np.clip(_world_photo(lon, lat, progress), 0, 255).astype(np.uint8)
                out[blank] = far[blank]
                return out, _t("Ortofotomapa Geoportal + Sentinel-2")
        except GeoError as ex:
            progress(_t("Ortofotomapa niedostępna ({0}), używam Sentinel-2").format(ex))
    return np.clip(_world_photo(lon, lat, progress), 0, 255).astype(np.uint8), _t("Sentinel-2 (ok. 10 m)")


def grade(img: np.ndarray, brightness=1.0, contrast=1.0, saturation=1.0) -> np.ndarray:
    a = img.astype(np.float32)
    g = a.mean(-1, keepdims=True)
    a = g + (a - g) * saturation
    m = a.mean()
    return np.clip(((a - m) * contrast + m) * brightness, 0, 255).astype(np.uint8)


def classify(img: np.ndarray, height: np.ndarray, scale: float) -> np.ndarray:
    """Wstępny podział zdjęcia na warstwy: trawa, ziemia/pole i skała na stromiznach."""
    n = img.shape[0]
    a = np.asarray(Image.fromarray(img).resize((n // 4, n // 4), Image.BOX), np.float32)
    green = _smooth(a[..., 1] - a[..., 0], 1.5)
    soil = np.clip((-green + 3) / 8, 0, 1)
    gy, gx = np.gradient(height, scale)
    slope = np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)
    s = np.asarray(Image.fromarray(slope).resize((n // 4, n // 4), Image.BILINEAR))
    rock = np.clip((s - 38) / 8, 0, 1)
    w = np.zeros((n // 4, n // 4, 6), np.float32)
    w[..., 0], w[..., 2], w[..., 1] = rock, soil * (1 - rock), (1 - soil) * (1 - rock)
    out = np.zeros((n, n, 6), np.uint8)
    for k in (0, 2):
        out[..., k] = np.asarray(Image.fromarray((w[..., k] * 255).astype(np.uint8)).resize((n, n), Image.BILINEAR))
    out[..., 0] = np.minimum(out[..., 0], 255 - out[..., 2])
    out[..., 1] = 255 - out[..., 0] - out[..., 2]
    return out
