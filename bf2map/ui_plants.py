"""Obrazki roślin: drzewa i krzaki z overgrowth oraz kępy z undergrowth, na listach zestawów i w tabeli roślin."""
from __future__ import annotations

import time
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

from . import grass, growth
from .i18n import _t

SMALL, BIG = (44, 44), (260, 260)
BACK = QColor(158, 172, 178)                                # jasne tło, bo rośliny są ciemne


def plant_key(kind: str, d: dict, level: str = "") -> tuple:
    """Co rozróżnia wygląd rośliny. level: mapa, z której atlasu bierze się tekstura trawy ("" = otwarta)."""
    if kind == "over":
        return "over", d.get("geometry", "").lower()
    own = min(max(grass._num(d.get("TerrainColorScale"), 1.0), 0.0), 1.0)
    return "under", level, d.get("Mesh", ""), d.get("Texture", ""), d.get("CrossSize", "1 1"), own


def plant_name(key: tuple) -> str:
    return key[1] if key[0] == "over" else key[3] or key[2]


def plant_keys(kind: str, mat: growth.Mat, level: str = "") -> list[tuple]:
    return list(dict.fromkeys(plant_key(kind, d, level) for _, d in mat.types))


def _icon(px: QPixmap) -> QIcon:
    i = QIcon(px)
    i.addPixmap(px, QIcon.Selected)
    return i


class PlantThumbs(QObject):
    """Obrazki robią się po kilka naraz, więc długie listy się nie zacinają. ready: doszły nowe."""
    ready = Signal()
    small, big = SMALL, BIG

    def __init__(self, win):
        super().__init__(win)
        self.win, self.done, self.size, self.want = win, {}, {}, {}
        self.meshes = growth.Meshes(win.mod / "objects")
        self.other: dict[str, grass.Grass] = {}
        self.timer = QTimer(self, interval=15, timeout=self._work)

    def forget_level(self):
        """Po otwarciu innej mapy tekstury traw mogą być inne."""
        self.done = {k: v for k, v in self.done.items() if not (k[0][0] == "under" and k[0][1] == "")}
        self.want.clear()

    def _parts(self, key):
        if key[0] == "over":
            if len(self.meshes.cache) > 40:                 # setki modeli zajęłyby gigabajty
                self.meshes.cache.clear(), self.meshes.tex.clear()
            return self.meshes.get(key[1], True), None
        g = self.win.grass
        if key[1]:
            g = self.other.get(key[1])
            if g is None:
                g = self.other[key[1]] = grass.Grass(self.win.mod.parent.parent)
                g.set_level(SimpleNamespace(path=self.win.mod / "levels" / key[1]))
        d = {"Mesh": key[2], "Texture": key[3], "CrossSize": key[4]}
        v, img = g.mesh(d), g.image(key[3])
        if key[1]:
            g._sheets.clear(), g.images.clear()
        return [(np.concatenate([v, np.tile(np.float32([0, 1, 0]), (len(v), 1))], 1), img)], tuple(0.5 + (c - 0.5) * key[5] for c in (0.42, 0.44, 0.28))

    def _work(self):
        t, n = time.perf_counter(), 0
        while self.want and time.perf_counter() - t < 0.04:
            key, size = next(reversed(self.want))           # najpierw to, na co użytkownik teraz patrzy
            try:
                parts, tint = self._parts(key)
                q = self.win.view.picture(parts, *size, (BACK.redF(), BACK.greenF(), BACK.blueF()), tint)
            except (OSError, ValueError):
                parts, q = [], QPixmap(*size).toImage()
                q.fill(BACK)
            if q is None:                                   # widok 3D jeszcze się nie narysował
                return
            del self.want[key, size]
            self.done[key, size] = QPixmap.fromImage(q)
            y = np.concatenate([p[:, 1] for p, _ in parts]) if parts else np.zeros(1)
            self.size[key] = float(y.max() - (y.min() if key[0] == "under" else 0))     # drzewa: tylko to, co nad ziemią
            n += 1
        if not self.want:
            self.timer.stop()
        if n:
            self.ready.emit()

    def get(self, key, size) -> QPixmap | None:
        """Obrazek albo None, dopóki się robi."""
        if not key:
            return None
        if isinstance(key, str):
            key = "over", key.lower()
        size = tuple(size)
        px = self.done.get((key, size))
        if px is None:
            self.want.pop((key, size), None)
            self.want[key, size] = None
            self.timer.start()
        return px

    def label(self, key) -> str:
        key = ("over", key.lower()) if isinstance(key, str) else key
        h = self.size.get(key)
        return plant_name(key) + (f"  ·  {h:.1f} m" if h else "")

    def strip(self, keys: list[tuple], color=None, most: int = 3) -> QIcon:
        """Ikona zestawu: pasek barwy z nakładki i pierwsze rośliny."""
        w, h = SMALL
        px = QPixmap(10 + most * (w + 2), h)
        px.fill(Qt.transparent)
        p = QPainter(px)
        if color is not None:
            p.fillRect(0, 0, 7, h, color)
        for i, k in enumerate(keys[:most]):
            q = self.get(k, SMALL)
            r = QRect(10 + i * (w + 2), 0, w, h)
            p.drawPixmap(r, q) if q else p.fillRect(r, BACK)
        p.end()
        return _icon(px)

    def sheet(self, keys: list[tuple], width: int, cols: int = 3, most: int = 6) -> QPixmap:
        """Wszystkie rośliny zestawu z nazwami i wysokością."""
        s, rows = (width - 6 * (cols - 1)) // cols, -(-min(len(keys), most) // cols)
        px = QPixmap(width, max(rows * (s + 36), 1))
        px.fill(Qt.transparent)
        p = QPainter(px)
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        for i, k in enumerate(keys[:most]):
            x, y = i % cols * (s + 6), i // cols * (s + 36)
            q = self.get(k, (s, s))
            p.drawPixmap(x, y, q) if q else p.fillRect(x, y, s, s, BACK)
            p.setPen(self.win.palette().windowText().color())
            p.drawText(QRect(x, y + s + 1, s, 15), Qt.AlignHCenter, p.fontMetrics().elidedText(plant_name(k), Qt.ElideMiddle, s))
            h = self.size.get(k)
            p.setPen(QColor(140, 152, 160))
            p.drawText(QRect(x, y + s + 15, s, 15), Qt.AlignHCenter, f"{h:.1f} m" if h else "")
        if len(keys) > most:
            r = QRect((cols - 1) * (s + 6), (rows - 1) * (s + 36), s, s)
            p.fillRect(r, QColor(20, 24, 28, 170))
            p.setPen(QColor("white"))
            p.drawText(r, Qt.AlignCenter, _t("i jeszcze {0}").format(len(keys) - most + 1))
        p.end()
        return px
