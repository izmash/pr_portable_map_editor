"""More sources for a map of a real place: GeoTIFF files, e.g. saved from QGIS, open imagery of several countries, and an address of
a map server typed by the user."""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlunsplit

import numpy as np
from PIL import Image

from .geo import PL1992, TM, _bilinear, _get, _mosaic, _raster2180

EARTH, MOST = 6378137.0, 400_000_000                    # radius of the Web Mercator sphere, pixels of the largest file


class Degrees:
    fwd = staticmethod(lambda lat, lon: (np.asarray(lon, float), np.asarray(lat, float)))
    inv = staticmethod(lambda x, y: (np.asarray(y, float), np.asarray(x, float)))


class Mercator:
    fwd = staticmethod(lambda lat, lon: (np.radians(lon) * EARTH, np.arcsinh(np.tan(np.radians(lat))) * EARTH))
    inv = staticmethod(lambda x, y: (np.degrees(np.arctan(np.sinh(np.asarray(y) / EARTH))), np.degrees(np.asarray(x) / EARTH)))


def crs(code: int):
    """The projection of an EPSG code: fwd(lat, lon) -> x, y and inv(x, y) -> lat, lon."""
    if code in (4326, 4258, 4269, 4979):
        return Degrees
    if code in (3857, 3785, 900913, 102100):
        return Mercator
    if code == 2180:
        return PL1992
    if 2176 <= code <= 2179:
        k = code - 2171
        return TM(3.0 * k, 0.999923, k * 1e6 + 5e5, 0.0)
    for first, last, north in ((32601, 32660, True), (32701, 32760, False), (25828, 25838, True), (26901, 26923, True)):
        if first <= code <= last:
            return TM((code % 100) * 6 - 183.0, 0.9996, 5e5, 0.0 if north else 1e7)
    raise ValueError(f"The coordinate system EPSG:{code} is not supported. In QGIS export the layer again with EPSG:4326 (WGS 84).")


class Raster:
    """A picture or a terrain model with its place in the world."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.name = self.path.name
        old, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None
        try:
            im = Image.open(self.path)
            if im.width * im.height > MOST:
                raise ValueError(f"{self.name} has {im.width} × {im.height} pixels, which is too many. Export a smaller area or a larger pixel size.")
            tags = dict(getattr(im, "tag_v2", {}))
            im.load()
        except OSError as e:
            raise ValueError(f"Cannot read {self.name}: {e}") from None
        finally:
            Image.MAX_IMAGE_PIXELS = old
        self.im, self.nodata = im, None
        try:
            self.nodata = float(str(tags[42113]).strip("\x00 "))
        except (KeyError, ValueError):
            pass
        M, code = self._place(tags)
        self.crs, self.inv = crs(code), np.linalg.inv(M)
        lat, lon = self.crs.inv(*(M @ (im.width / 2, im.height / 2, 1))[:2])
        self.center = float(lat), float(lon)
        if not (-80 <= self.center[0] <= 80 and -180 <= self.center[1] <= 180):
            raise ValueError(f"{self.name}: its place in the world makes no sense. In QGIS export the layer again with EPSG:4326 (WGS 84).")

    def _place(self, tags) -> tuple[np.ndarray, int]:
        """(matrix from pixels to coordinates, with 0, 0 in the outer corner of the first pixel; EPSG code)."""
        lost = ValueError(f"{self.name} does not say where in the world it lies. In QGIS use Export > Save As, format GeoTIFF.")
        keys = {}
        if 34735 in tags:
            k = tags[34735]
            keys = {k[i]: k[i + 3] for i in range(4, len(k) - 3, 4) if k[i + 1] == 0}
        code = next((int(keys[i]) for i in (3072, 2048) if 0 < keys.get(i, 0) < 32767), 0)
        if 34264 in tags:
            t = np.array(tags[34264], float).reshape(4, 4)
            M = np.array([[t[0, 0], t[0, 1], t[0, 3]], [t[1, 0], t[1, 1], t[1, 3]], [0, 0, 1]])
        elif 33550 in tags and 33922 in tags:
            (sx, sy), (i, j, _, x, y) = tags[33550][:2], tags[33922][:5]
            M = np.array([[sx, 0, x - i * sx], [0, -sy, y + j * sy], [0, 0, 1.0]])
        else:
            s = self.path.suffix
            f = next((p for p in (self.path.with_suffix(s[:2] + s[-1:] + "w"), self.path.with_suffix(".wld"), Path(f"{self.path}w")) if p.exists()), None)
            if f is None:
                raise lost
            a, d, b, e, c, g = (float(v) for v in f.read_text().split()[:6])
            M = np.array([[a, b, c - (a + b) / 2], [d, e, g - (d + e) / 2], [0, 0, 1.0]])
        if keys.get(1025) == 2:                         # the coordinates are those of the middle of a pixel
            M[:2, 2] -= M[:2, 0] / 2 + M[:2, 1] / 2
        if not code:
            for p in (self.path.with_suffix(".prj"), Path(f"{self.path}.aux.xml")):
                if p.exists() and (q := re.findall(r'(?:AUTHORITY|ID)\["EPSG",\s*"?(\d+)"?\]', p.read_text("utf-8", "replace").replace("&quot;", '"'))):
                    code = int(q[-1])
                    break
        if not code:
            x, y = (M @ (self.im.width / 2, self.im.height / 2, 1))[:2]
            if 34735 in tags or abs(x) > 180 or abs(y) > 90:
                raise ValueError(f"{self.name} has a coordinate system of its own. In QGIS export the layer again with EPSG:4326 (WGS 84).")
            code = 4326
        return M, code

    def _sample(self, lat, lon, read) -> tuple[np.ndarray, np.ndarray]:
        x, y = self.crs.fwd(lat, lon)
        c, r = (self.inv[i, 0] * x + self.inv[i, 1] * y + self.inv[i, 2] for i in (0, 1))
        k = max(1, int(np.hypot(c[0, 1] - c[0, 0], r[0, 1] - r[0, 0])))          # averages when the file is finer than the map
        W, H = self.im.size
        c0, r0 = (max(0, int(math.floor(v.min() / k)) - 1) * k for v in (c, r))
        c1, r1 = (min(n, (int(math.ceil(v.max() / k)) + 1) * k) for v, n in ((c, W), (r, H)))
        c1, r1 = c0 + (c1 - c0) // k * k, r0 + (r1 - r0) // k * k
        if c1 - c0 < 2 * k or r1 - r0 < 2 * k:
            return None, np.zeros(lat.shape, bool)
        a, on = read(self.im.crop((c0, r0, c1, r1)))
        on = on.astype(np.float32)
        if k > 1:
            block = lambda v: v.reshape(v.shape[0] // k, k, v.shape[1] // k, k, *v.shape[2:]).mean((1, 3), dtype=np.float32)
            a, on = block(a * (on if a.ndim == 2 else on[..., None])), block(on)
        else:
            a = a * (on if a.ndim == 2 else on[..., None])
        u, v = (c - c0) / k - .5, (r - r0) / k - .5
        w = _bilinear(on, u, v)
        inside = (c >= 0) & (r >= 0) & (c <= W) & (r <= H) & (w > .5)
        out = _bilinear(a, u, v)
        return out / np.maximum(w if a.ndim == 2 else w[..., None], 1e-3), inside

    def heights(self, lat, lon) -> tuple[np.ndarray | None, np.ndarray]:
        """(metres, where the file has data)."""
        if self.im.mode not in ("F", "I", "L") and not self.im.mode.startswith("I;16"):
            raise ValueError(f"{self.name} is a coloured picture, not a terrain model. Export the raw data of the layer, not the rendered image.")

        def read(im):
            a = np.asarray(im).astype(np.float32)
            on = np.isfinite(a) & (np.abs(a) < 12000)
            if self.nodata is not None and np.isfinite(self.nodata):
                on &= a != np.float32(self.nodata)
            return np.where(on, a, 0), on
        return self._sample(lat, lon, read)

    def colors(self, lat, lon, res=1.0, progress=None) -> tuple[np.ndarray | None, np.ndarray]:
        if self.im.mode in ("F", "I") or self.im.mode.startswith("I;16"):
            raise ValueError(f"{self.name} is a terrain model, not a picture.")

        def read(im):
            a = np.asarray(im.convert("RGBA"))
            return a[..., :3].astype(np.float32), a[..., 3] > 127
        return self._sample(lat, lon, read)


# ---------------------------------------------------------------- servers
@dataclass(frozen=True)
class Server:
    """Imagery from an address with {z}/{x}/{y}, or from a WMS service."""
    name: str
    url: str
    layers: str = ""
    styles: str = ""
    credit: str = ""
    box: tuple = ()                                     # south, west, north, east
    version: str = "1.1.1"

    def has(self, lat: float, lon: float) -> bool:
        return bool(self.box) and self.box[0] <= lat <= self.box[2] and self.box[1] <= lon <= self.box[3]

    def colors(self, lat, lon, res=1.0, progress=lambda s: None) -> tuple[np.ndarray, np.ndarray]:
        """res: metres on the ground for one pixel of the map."""
        x, y = Mercator.fwd(lat, lon)
        res = res / math.cos(math.radians(float(lat.mean())))
        img, c, r = (self._tiles if "{z}" in self.url else self._wms)(x, y, res, progress)
        img = _bilinear(img, c, r)
        return img, (img.min(-1) < 253) & (img.max(-1) > 2)

    def _wms(self, x, y, res, progress):
        def one(x0, y0, x1, y1, w, h):
            q = {"SERVICE": "WMS", "VERSION": self.version, "REQUEST": "GetMap", "LAYERS": self.layers, "STYLES": self.styles,
                 "CRS" if self.version >= "1.3" else "SRS": "EPSG:3857",
                 "BBOX": f"{x0:.2f},{y0:.2f},{x1:.2f},{y1:.2f}", "WIDTH": w, "HEIGHT": h, "FORMAT": "image/jpeg"}
            return np.asarray(Image.open(io.BytesIO(_get(self.url, q))).convert("RGB").resize((w, h)))
        return _raster2180(x, y, res, 1024, one, 4, progress, self.name, 3)

    def _tiles(self, x, y, res, progress):
        world = 2 * math.pi * EARTH
        z = int(np.clip(round(math.log2(world / 256 / res)), 1, 20))
        while True:
            s = world / 2 ** z                          # side of a tile in metres
            i0, i1 = int((x.min() + world / 2) / s), int((x.max() + world / 2) / s)
            j0, j1 = int((world / 2 - y.max()) / s), int((world / 2 - y.min()) / s)
            if (i1 - i0 + 1) * (j1 - j0 + 1) <= 700:    # do not flood the server
                break
            z -= 1

        def one(k):
            u = self.url.replace("{x}", str(k[0] % 2 ** z)).replace("{-y}", str(2 ** z - 1 - k[1])).replace("{y}", str(k[1])).replace("{z}", str(z))
            return np.asarray(Image.open(io.BytesIO(_get(u))).convert("RGB").resize((256, 256)))
        keys = [(i, j) for j in range(j0, j1 + 1) for i in range(i0, i1 + 1)]
        img = np.zeros(((j1 - j0 + 1) * 256, (i1 - i0 + 1) * 256, 3), np.uint8)
        for (i, j), a in zip(keys, _mosaic(keys, one, 6, progress, self.name)):
            img[(j - j0) * 256:(j - j0 + 1) * 256, (i - i0) * 256:(i - i0 + 1) * 256] = a
        return img, (x + world / 2) / s * 256 - i0 * 256 - .5, (world / 2 - y) / s * 256 - j0 * 256 - .5


OPEN = [
    Server("USA: USGS", "https://basemap.nationalmap.gov/arcgis/services/USGSImageryOnly/MapServer/WMSServer", "0",
           credit="USGS The National Map", box=(24.4, -125.0, 49.4, -66.9)),
    Server("Spain: PNOA", "https://www.ign.es/wms-inspire/pnoa-ma", "OI.OrthoimageCoverage", credit="PNOA, CC BY 4.0 scne.es", box=(35.9, -9.4, 43.8, 4.4)),
    Server("Switzerland: swisstopo", "https://wms.geo.admin.ch/", "ch.swisstopo.swissimage", credit="© swisstopo", box=(45.8, 5.95, 47.82, 10.5)),
    Server("Netherlands: PDOK", "https://service.pdok.nl/hwh/luchtfotorgb/wms/v1_0", "Actueel_orthoHR", credit="Beeldmateriaal.nl, CC BY 4.0", box=(50.75, 3.3, 53.6, 7.25)),
    Server("Czechia: ČÚZK", "https://ags.cuzk.gov.cz/arcgis1/services/ORTOFOTO/MapServer/WMSServer", "0", credit="© ČÚZK, CC BY 4.0", box=(48.55, 12.1, 51.06, 18.87)),
    Server("France: IGN", "https://data.geopf.fr/wms-r", "ORTHOIMAGERY.ORTHOPHOTOS", credit="© IGN, Etalab 2.0", box=(41.3, -5.2, 51.1, 9.6), version="1.3.0"),
]


def server(text: str) -> Server:
    """A server from an address the user typed: tiles with {z}, {x} and {y}, or WMS with layers=."""
    text = text.strip().strip('"')
    u = urlsplit(text)
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError("The address of a map server starts with https://")
    if re.search(r"google|bing\.|virtualearth|apple", u.netloc, re.I):
        raise ValueError("Google, Bing and Apple do not allow copying their imagery. Choose an open source, e.g. a national map service.")
    if "{z}" in text and "{x}" in text and re.search(r"\{-?y\}", text):
        return Server(u.netloc, text, credit=u.netloc)
    q = {k.lower(): v for k, v in parse_qsl(u.query)}
    if not q.get("layers"):
        raise ValueError("The address needs {z}/{x}/{y} for tiles, or layers=… for WMS.")
    rest = "&".join(f"{k}={v}" for k, v in parse_qsl(u.query) if k.lower() not in (
        "service", "version", "request", "layers", "styles", "srs", "crs", "bbox", "width", "height", "format"))
    return Server(u.netloc, urlunsplit((u.scheme, u.netloc, u.path, rest, "")), q["layers"], q.get("styles", ""), credit=u.netloc, version=q.get("version", "1.1.1"))
