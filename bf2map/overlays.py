"""Pictures laid over the terrain in the 3D view: old maps, aerial photos, sketches. Three places for them.

They only help while working. The pictures are copied into Editor/tmp of the map and the settings into Editor/bf2pme_overlays.json;
packing for players leaves the Editor folder out. Editor/tmp also keeps the imagery a map was made from."""
from __future__ import annotations

import io
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import dds

COUNT, LARGEST = 3, 6144                                    # pixels of the longer side kept on the graphics card
STATE_FILE, FOLDER = "Editor/bf2pme_overlays.json", "Editor/tmp"
PHOTO, FAR_PHOTO = "satellite.jpg", "satellite_surroundings.jpg"


@dataclass
class Overlay:
    file: str = ""                                          # in Editor/tmp, "" when the place is empty
    title: str = ""                                         # the name it had
    on: bool = True
    strength: float = 0.5
    x: float = 0.0                                          # middle, in metres of the map
    z: float = 0.0
    width: float = 2048.0                                   # metres from its left to its right edge
    shape: float = 1.0                                      # height divided by width
    turn: float = 0.0                                       # degrees clockwise

    @property
    def height(self) -> float:
        return self.width * self.shape

    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        """Directions of its right edge and of its top on the map (x, z)."""
        a = math.radians(self.turn)
        return np.array([math.cos(a), -math.sin(a)]), np.array([math.sin(a), math.cos(a)])

    def align(self, now, want) -> None:
        """Moves, turns and scales the picture so that two spots seen now at these places of the map come to the wanted ones."""
        (a, b), (p, q) = (np.asarray(v, float) for v in (now, want))
        u, v = b - a, q - p
        if min(np.hypot(*u), np.hypot(*v)) < 1:
            raise ValueError("The two points are too close to each other.")
        k = float(np.hypot(*v) / np.hypot(*u))
        w = math.atan2(v[0], v[1]) - math.atan2(u[0], u[1])          # clockwise from north
        c, s = math.cos(w), math.sin(w)
        d = (np.array([self.x, self.z]) - a) * k
        self.x, self.z = float(p[0] + d[0] * c + d[1] * s), float(p[1] - d[0] * s + d[1] * c)
        self.width, self.turn = self.width * k, (self.turn + math.degrees(w) + 180) % 360 - 180


def open_picture(data: bytes) -> np.ndarray:
    """(height, width, 3 or 4), the first row at the top, not larger than LARGEST."""
    if data[:4] == b"DDS ":
        im = Image.fromarray(dds.read(data)[..., :3])
    else:
        old, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, 30000 * 30000
        try:
            im = Image.open(io.BytesIO(data))
            im.draft("RGB", (LARGEST, LARGEST)) if im.format == "JPEG" else None
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
        finally:
            Image.MAX_IMAGE_PIXELS = old
    k = LARGEST / max(im.size)
    if k < 1:
        im = im.resize((max(round(im.width * k), 1), max(round(im.height * k), 1)), Image.LANCZOS)
    return np.asarray(im)


class Store:
    """The three overlays of a map and the pictures that wait for its folder: a new map has none until the first save."""

    def __init__(self, path: Path, new: bool = False):
        self.path, self.new = Path(path), new
        self.slots = [Overlay() for _ in range(COUNT)]
        self.waiting: dict[str, bytes] = {}
        self.problem = ""
        f = self.path / STATE_FILE
        if not new and f.exists():
            try:
                for i, d in enumerate(json.loads(f.read_text("utf-8"))[:COUNT]):
                    self.slots[i] = Overlay(**{k: type(getattr(Overlay, k))(v) for k, v in d.items() if k in Overlay.__dataclass_fields__})
            except (ValueError, TypeError, AttributeError):
                self.problem = f"Could not read {STATE_FILE}."

    def data(self, name: str) -> bytes | None:
        if name in self.waiting:
            return self.waiting[name]
        f = self.path / FOLDER / Path(name).name
        return f.read_bytes() if name and f.is_file() else None

    def put(self, i: int, name: str, data: bytes, width: float) -> Overlay:
        """Puts a picture into place i, over the whole map."""
        a = open_picture(data)
        file = f"overlay_{i + 1}{Path(name).suffix.lower() or '.png'}"
        self.drop(i)
        self.waiting[file] = data
        o = self.slots[i] = Overlay(file, Path(name).name, width=width, shape=a.shape[0] / a.shape[1])
        self.save()
        return o

    def drop(self, i: int) -> None:
        o, self.slots[i] = self.slots[i], Overlay()
        if o.file.startswith("overlay_"):                   # a copy made here; the imagery of the map stays
            self.waiting.pop(o.file, None)
            if not self.new:
                (self.path / FOLDER / Path(o.file).name).unlink(missing_ok=True)
        self.save()

    def keep_photo(self, near: np.ndarray, far: np.ndarray, world: float) -> None:
        """The imagery a map is made from, as downloaded, first row in the south. It is the first overlay, turned off."""
        for name, a in ((PHOTO, near), (FAR_PHOTO, far)):
            b = io.BytesIO()
            Image.fromarray(np.ascontiguousarray(a[::-1])).save(b, "JPEG", quality=95, subsampling=0)
            self.waiting[name] = b.getvalue()
        self.slots[0] = Overlay(PHOTO, "Imagery of the place", False, width=world)

    def save(self) -> None:
        if self.new:
            return
        d = self.path / FOLDER
        if self.waiting:
            d.mkdir(parents=True, exist_ok=True)
        for name in list(self.waiting):
            (d / name).write_bytes(self.waiting[name])
            del self.waiting[name]
        f = self.path / STATE_FILE
        if any(o.file for o in self.slots):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps([asdict(o) for o in self.slots], indent=1), "utf-8")
        else:
            f.unlink(missing_ok=True)
