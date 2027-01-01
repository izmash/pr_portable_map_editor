"""Główne okno edytora."""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QProcess, QSize, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QIcon, QImage, QKeyEvent, QKeySequence, QPainter, QPalette,
                           QPen, QPixmap, QPolygonF, QShortcut)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QTableWidget, QTableWidgetItem, QToolBar, QToolButton, QVBoxLayout, QWidget)

from . import archives, around, compiler, dds, digging, edit, fields, geo, grass, growth, highres, junctions, keys, level, osm, roads, updates
from .overgrowth_compile import Forest
from .ui_game import GameTools
from .ui_grid import SIZE_TIP, SIZES, CameraDialog, GridDialog
from .ui_map import MapTools
from .ui_mech import MechTools
from .ui_objects import ObjectTools
from .ui_sky import SkyTools
from .ui_plants import GrassBox, PlantThumbs, plant_key, plant_keys
from .ui_place import PlaceFit, Sources
from .ui_preview import AreaPreview
from .ui_roads import BIG, PictureBox, RoadBox, Thumbs
from .ui_around import LowDetailDialog
from .ui_fields import CropPanel, nice
from . import ui_ground
from .ui_overlay import Overlays
from .ui_keys import KeysDialog
from .ui_brush import SHAPED, BrushShape
from .ui_gizmo import Gizmo
from .ui_shell import FinishTools, FlyKeys, Fold, NoWheel, Pages, Search, StartPage, Tip, amber, beside, bold_keys, fit, group, icon, style
from .ui_palette import Palette
from .ui_save import Saving
from .ui_sound import SoundTools
from .ui_trench import TrenchTools
from .ui_lines import LineTools
from .ui_fences import FenceTools
from .ui_tracks import TrackTools
from .view3d import View3D

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "settings.json"
ICON = Path(__file__).parent / "icon" / "excavator.ico"
APP_ID = "izmash.bf2map"                                 # osobna pozycja na pasku zadań, a nie wspólna z Pythonem
BACKUPS = ROOT / "backups"
NAME = "PR Portable Map Editor"
DEFAULT_MOD = Path(r"C:\Program Files (x86)\Project Reality\Project Reality BF2\mods\pr_repo")

TOOLS = [("raise", "Raise / lower", "Left button raises, with Ctrl lowers."),
         ("smooth", "Smooth", "Removes bumps. Use it before placing a field."),
         ("flatten", "Flatten", "Levels the terrain to the height of the point you click."),
         ("noise", "Roughen", "Adds small random bumps."),
         ("ramp", "Even ramp", "Drag from point A to B to make an even slope."),
         ("cut", "Sharp cut", "Cuts a ditch with constant depth and steep walls. With Ctrl builds a bank."),
         ("trench", "Trench", ("Click point after point. Double-click or Enter digs the trench, Backspace removes a point, "
                                 "Esc cancels.")),
         ("crater", "Craters", "Click or drag to scatter explosion craters within the brush."),
         ("layer", "Paint detail", ("Paints the detail texture seen up close, together with a colour texture or a palette "
                                         "colour. Ctrl + click picks the detail under the cursor, and with the palette also the "
                                         "colour.")),
         ("color", "Paint colour", "Tints the colormap. Ctrl + click picks a colour from the terrain."),
         ("road", "Draw road", ("Click point after point. Double-click or Enter finishes, Backspace removes a point, Esc "
                                      "cancels.")),
         ("roadedit", "Edit road", ("Click a road to select it, then a point and move it with the arrows, also up and down. The terrain changes only when "
                                           "you press Enter. Ctrl + click on the road adds a point, on a point removes it. Delete removes the selected point or, when none is selected, the road.")),
         ("junction", "Junction", "Click where roads meet. Click an existing junction to change it. Delete removes it."),
         ("field", "Paint field", "Adds plants to the selected field, with Ctrl removes them."),
         ("poly", "Outline field", "Click the corners, double-click or Enter fills the field. Esc cancels."),
         ("over", "Trees (overgrowth)", "Paints the selected set of trees and bushes, with Ctrl removes them."),
         ("under", "Grass (undergrowth)", "Paints the selected set of grass, with Ctrl removes it.")]

# Działy w kolejności pracy nad mapą. Puste uzupełniają moduły ui_*.
SECTIONS = {"Terrain": ("raise", "smooth", "flatten", "noise", "ramp", "cut", "trench", "crater"), "Ground": ("layer", "color"),
            "Roads": ("road", "roadedit", "junction"), "Fields": ("poly", "field"), "Plants": ("over", "under"),
            "Objects": (), "Moving": (), "Gameplay": (), "Sounds": (), "Finish": ()}
FAR = ("raise", "smooth", "flatten", "noise", "ramp", "layer", "color")      # brushes that also work in the surroundings
ABOUT = {"Terrain": "heights, trenches, craters", "Ground": "ground detail and colour", "Roads": "roads and junctions", "Fields": "crops",
         "Plants": "trees and grass", "Objects": "buildings, fences, clutter", "Moving": "elevators, gates, buttons",
         "Gameplay": "flags, bases, vehicles, borders", "Sounds": "ambient sounds", "Finish": "sky, check, minimap, saving"}
# dodatkowe słowa dla wyszukiwarki
WORDS = {"raise": "up down hill sculpt surroundings surrounding secondary", "smooth": "even soften", "flatten": "flat level plaza", "ramp": "ramp bank slope", "cut": "ditch bank",
         "trench": "dugout", "crater": "shell hole explosion", "layer": "brush abr photoshop alpha stamp texture painting detail surroundings surrounding secondary", "color": "tint colormap",
         "road": "street path spline", "roadedit": "street points delete", "junction": "roundabout exit crossroads", "poly": "crop wheat corn",
         "field": "crop wheat corn clumps", "over": "forest bushes", "under": "bushes", "obj": "statics building house delete rotate gizmo pivot replace swap",
         "objadd": "statics building house library model smoke fire effect", "objfence": "wall barrier hesco gate broken wooden wire village randomise", "objline": "fence wall poles hedge", "objbrush": "stones rubble trash", "objtrench": "trench bunker dugout", "objpoles": ("cable wire power electricity line pole "
                                                                                                                                                                                                                              "pylon"), "objpipes": "pipe pipes gas oil bend elbow valve",
         "objgroup": "farm set prefab", "objrail": "railway rails train line embankment", "objrailadd": "railway rails train turnout switch points crossing barrier platform station", "gp": "flag vehicle spawn delete", "gpflag": "aas insurgency cp cap base main", "gpcar": "tank crate truck",
         "gpspawn": "spawn respawn", "gparea": "combat area no entry dome", "snd": "ambient", "sndadd": "ambient forest river", "mech": "elevator lift gate",
         "mechadd": "elevator lift gate door barrier bridge", "mechbtn": "elevator gate switch trigger", "finish": "bf2editor lightmaps lightmap bake baking shadows shadow atlas compile zip pack release archive profiler performance fps lag draw calls materials memory", "gpdrop": "paradrop plane paratrooper airborne"}


class Worker(QThread):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except InterruptedError:                     # przerwane na życzenie, np. przy zamykaniu programu
            pass
        except Exception as e:                       # błąd trafia do okna komunikatu
            traceback.print_exc()
            self.failed.emit(str(e) or type(e).__name__)


def spin(v, lo, hi, step=1.0, dec=1, suffix="") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(v)
    s.setSuffix(suffix)
    return s


def buttons(dlg: QDialog, ok: str) -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    b.button(QDialogButtonBox.Ok).setText(ok)
    b.button(QDialogButtonBox.Cancel).setText("Cancel")
    b.accepted.connect(dlg.accept)
    b.rejected.connect(dlg.reject)
    return b


def pixmap(img: np.ndarray, side: int) -> QPixmap:
    a = np.ascontiguousarray(img[::-1])
    q = QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy()).scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def read_heightmap(path: Path) -> np.ndarray:
    """Wczytuje obraz lub .raw jako float32 0..1 (albo metry dla float TIFF), wiersz 0 na południu."""
    if path.suffix.lower() == ".raw":
        d = path.read_bytes()
        for dtype in ("<u2", "u1"):
            n = len(d) // np.dtype(dtype).itemsize
            s = int(round(n ** 0.5))
            if s * s * np.dtype(dtype).itemsize == len(d):
                return np.frombuffer(d, dtype).reshape(s, s).astype(np.float32) / np.iinfo(dtype).max
        raise ValueError("The .raw file must be square, 16- or 8-bit, without a header")
    im = Image.open(path)
    if im.mode.startswith("I;16") or im.mode == "I":
        a = np.asarray(im).astype(np.float32) / 65535
    elif im.mode == "F":
        a = np.asarray(im, np.float32)
        a = np.where(np.isfinite(a) & (a > -1000), a, np.nan)
        a = np.nan_to_num(a, nan=float(np.nanmin(a)))
    else:
        a = np.asarray(im.convert("L")).astype(np.float32) / 255
    return a[::-1].copy()


class BlankDialog(QDialog):
    """Pusta, płaska mapa do rzeźbienia od zera."""

    def __init__(self, win, levels: Path):
        super().__init__(win)
        self.win, self.levels = win, levels
        self.setWindowTitle("New empty map")
        f = QFormLayout(self)
        self.name = QLineEdit("my_map")
        self.name.setMinimumWidth(240)
        f.addRow("Map name", self.name)
        self.size = QComboBox()
        self.size.addItems([t for t, *_ in SIZES])
        self.size.setCurrentIndex(2)
        f.addRow(beside(QLabel("Size"), SIZE_TIP), self.size)
        self.base = spin(50, 0, 2000, 1, 1, " m")
        self.base.setToolTip("Room below for valleys, rivers and trenches. Terrain cannot go below 0 m.")
        f.addRow("Terrain height", self.base)
        self.ground = QComboBox()
        for l in level.DEFAULT_LAYERS:
            px = QPixmap(16, 16)
            px.fill(QColor(*l.color))
            self.ground.addItem(QIcon(px), l.name)
        self.ground.setCurrentIndex(1)
        f.addRow("Ground", self.ground)
        self.sea_on, self.sea = QCheckBox("Water at level"), spin(40, 0, 2000, 0.25, 2, " m")
        self.sea.setEnabled(False)
        self.sea_on.toggled.connect(self.sea.setEnabled)
        f.addRow(self.sea_on, self.sea)
        f.addRow(buttons(self, "Create map"))
        self.name.selectAll()

    def accept(self):
        try:
            check_name(self.levels, self.name.text())
        except ValueError as e:
            QMessageBox.warning(self, "Check the data", str(e))
            return
        super().accept()

    def job(self):
        _, n, s = SIZES[self.size.currentIndex()]
        path, base, i = self.levels / self.name.text(), self.base.value(), self.ground.currentIndex()
        sea = self.sea.value() if self.sea_on.isChecked() else None
        tex = self.win.texture(Path(level.DEFAULT_LAYERS[i].color_texture.replace("\\", "/")).stem)

        def run(progress):
            lv = level.blank(path, n, s, base, max(100.0, base * 2))
            level.fill_ground(lv, i, tex)
            if sea is not None:
                lv.sea_level = sea
            return lv, "blank map"
        return run


def check_name(levels: Path, name: str):
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("The map name may contain only lowercase letters a-z, digits and underscores.")
    if (levels / name).exists():
        raise ValueError("Folder {0} already exists. Choose another name.".format(name))


class LocationDialog(QDialog):
    """Nowa mapa z prawdziwego miejsca albo z pliku heightmapy."""

    def __init__(self, parent, levels: Path, from_file: bool):
        super().__init__(parent)
        self.from_file, self.levels, self.worker = from_file, levels, None
        self.setWindowTitle("New map from a heightmap" if from_file else "New map from a real place")
        lay = QHBoxLayout(self)
        f = QFormLayout()
        lay.addLayout(f)
        self.name = QLineEdit("my_map")
        f.addRow("Map name", self.name)
        if from_file:
            self.file = QLineEdit()
            b = QPushButton("Browse…", clicked=self._browse)
            r = QHBoxLayout()
            r.addWidget(self.file), r.addWidget(b)
            f.addRow("File (.raw .png .tif)", r)
            self.flip = QCheckBox("Flip north and south")
            f.addRow("", self.flip)
        else:
            self.coords = QLineEdit(placeholderText="52.2297, 21.0122 or a Google Maps link")
            self.coords.setMinimumWidth(300)
            f.addRow("Map centre", self.coords)
            self.fit = PlaceFit(f)
            self.sources = Sources(f, parent.cfg)
            self.sources.placed.connect(lambda c: self.coords.text().strip() or self.coords.setText("{:.6f}, {:.6f}".format(*c)))
        self.size = QComboBox()
        for t, *_ in SIZES:
            self.size.addItem(t)
        self.size.setCurrentIndex(2)
        f.addRow(beside(QLabel("Size"), SIZE_TIP), self.size)
        self.auto = QCheckBox("Keep real height differences")
        self.auto.setChecked(not from_file)
        self.auto.setVisible(not from_file)
        f.addRow("", self.auto)
        if not from_file:
            self.slopes = QCheckBox("Scale the heights like the map", checked=True)
            self.slopes.setToolTip("Hills keep their shape. Without it a map with a scale of 1:2 has slopes twice as steep as in reality.")
            self.slopes.setEnabled(False)
            on = lambda *_: self.slopes.setEnabled(self.auto.isChecked() and self.fit.scale.value() != 1)
            self.auto.toggled.connect(on), self.fit.changed.connect(on)
            f.addRow("", self.slopes)
        self.hmin = spin(20, 0, 5000, 1, 1, " m")
        self.hmax = spin(80, 1, 8000, 1, 1, " m")
        f.addRow("Lowest point", self.hmin)
        f.addRow("Highest point", self.hmax)
        self.auto.toggled.connect(lambda v: self.hmax.setEnabled(not v))
        self.hmax.setEnabled(from_file)
        self.photo = QCheckBox("Download imagery as terrain colour")
        self.classify = QCheckBox("Detect grass, soil and rock from the imagery")
        self.osm = QCheckBox("Then load roads from OpenStreetMap")
        self.sat = spin(0.9, 0, 2, 0.05, 2)
        self.bri = spin(0.85, 0.2, 2, 0.05, 2)
        self.preview = AreaPreview()
        self.preview.clear("Enter coordinates\nand click Preview")
        self.shown = None                               # współrzędne i rozmiar, dla których pobrano podgląd
        if not from_file:
            for w in (self.photo, self.classify, self.osm):
                w.setChecked(True)
                f.addRow("", w)
            f.addRow("Imagery brightness", self.bri)
            f.addRow("Imagery saturation", self.sat)
            self.pv = QPushButton("Preview", clicked=self._preview)
            f.addRow("", self.pv)
            side = QVBoxLayout()
            lay.addLayout(side)
            side.addWidget(self.preview)
            self.far = QCheckBox("Show surroundings (secondary)", checked=True)
            self.far.toggled.connect(self.preview.set_far)
            side.addWidget(self.far)
            side.addStretch(1)
            self.size.currentIndexChanged.connect(self._resized)
            self.later = QTimer(self, singleShot=True, interval=900)        # waits for further clicks before it downloads again
            self.later.timeout.connect(lambda: self.shown and self.pv.isEnabled() and self._preview())
            self.fit.changed.connect(self._fitted), self.sources.changed.connect(lambda: self.later.start(200))
            self._resized()
            f.addRow("", beside(QLabel("How sharp is it?"), "Poland: 1 m terrain and orthophoto from Geoportal. USA, Spain, France, Switzerland, the Netherlands and Czechia: "
                            "sharp imagery of those countries. Rest of the world: approx. 10–30 m, Sentinel-2 imagery."))
        f.addRow(buttons(self, "Create map"))

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, "Heightmap", "", "Heightmaps (*.raw *.png *.tif *.tiff *.bmp *.jpg)")
        if p:
            self.file.setText(p)

    def _key(self):
        return self.coords.text(), self.size.currentIndex(), self.fit.value(), self.sources.key()

    def _fitted(self):
        _, n, s = SIZES[self.size.currentIndex()]
        self.fit.tell((n - 1) * s)
        self.preview.set_fit(*self.fit.value())
        self.later.start()

    def _resized(self, *_):
        _, n, s = SIZES[self.size.currentIndex()]
        self.preview.set_world((n - 1) * s)
        self.fit.tell((n - 1) * s)
        if self.shown and self.pv.isEnabled():
            self._preview()

    def _preview(self):
        try:
            lat, lon = geo.parse_coords(self.coords.text())
            ground, pic = self.sources.get()
        except ValueError as e:
            self.preview.clear(str(e))
            return
        _, n, s = SIZES[self.size.currentIndex()]
        w = (n - 1) * s
        self.pv.setEnabled(False)
        fit, key = self.fit.value(), self._key()
        if not self.shown or self.shown[:2] != key[:2]:
            self.preview.clear("Downloading preview…")
        self.preview.busy(True)

        def job(progress):
            fr = geo.Frame(lat, lon, *fit)
            with ThreadPoolExecutor(3) as ex:           # serwery odpowiadają wolno, więc wszystko naraz
                h = ex.submit(geo.elevation, fr, -1.5 * w, -1.5 * w, 3 * w, 289, progress, False, ground)
                far = ex.submit(geo.photo, fr, -1.5 * w, -1.5 * w, 3 * w, 512, progress, pic)
                near = ex.submit(geo.photo, fr, -w / 2, -w / 2, w, 512, progress, pic, True)
                return near.result(), far.result()[0], h.result()[0]

        def ok(res):
            (img, src), far, h = res
            self.pv.setEnabled(True)
            if key != self._key():                      # something changed while it was downloading
                self._preview()
                return
            self.shown, near = key, h[96:193, 96:193]
            self.preview.show_data(img, far, near, h, fit)
            self.preview.setToolTip(src)
            self.setWindowTitle("{0}. Terrain approx. {1:.0f}–{2:.0f} m a.s.l.".format(src, near.min(), near.max()))

        def bad(msg):
            self.preview.clear(msg)
            self.pv.setEnabled(True)
        self.worker = Worker(job, self)
        self.worker.done.connect(ok)
        self.worker.failed.connect(bad)
        self.worker.start()

    def done(self, r):
        if self.worker:
            self.worker.wait()
        super().done(r)

    def accept(self):
        try:
            check_name(self.levels, self.name.text())
            if self.from_file:
                if not Path(self.file.text()).is_file():
                    raise ValueError("Choose a heightmap file.")
            else:
                geo.parse_coords(self.coords.text())
                self.sources.get()
            if not self.auto.isChecked() and self.hmax.value() <= self.hmin.value():
                raise ValueError("The highest point must be above the lowest one.")
        except ValueError as e:
            QMessageBox.warning(self, "Check the data", str(e))
            return
        super().accept()

    def job(self):
        """Funkcja dla wątku roboczego: zwraca gotowy Level (jeszcze niezapisany)."""
        _, n, s = SIZES[self.size.currentIndex()]
        path, lo, hi = self.levels / self.name.text(), self.hmin.value(), self.hmax.value()
        if self.from_file:
            src, flip = Path(self.file.text()), self.flip.isChecked()

            def run(progress):
                progress("Loading heightmap")
                a = read_heightmap(src)
                if flip:
                    a = a[::-1]
                lv = level.blank(path, n, s)
                if a.shape != (n, n):
                    a = np.asarray(Image.fromarray(np.ascontiguousarray(a)).resize((n, n), Image.BICUBIC))
                lv.height[:] = a
                if a.max() > a.min():
                    lv.remap_heights(lo, hi)
                else:
                    lv.height[:] = lo
                level.extend_secondary(lv)
                lv.fit_height_range()
                return lv, "file " + src.name
            return run
        lat, lon = geo.parse_coords(self.coords.text())
        auto, want_photo, want_cls = self.auto.isChecked(), self.photo.isChecked(), self.classify.isChecked()
        bri, sat, fit, own = self.bri.value(), self.sat.value(), self.fit.value(), self.sources.get()
        steep = 1 / fit[0] if self.slopes.isChecked() else 1.0
        self.sources.remember()

        def run(progress):
            return build_real(path, n, s, lat, lon, lo, None if auto else hi, want_photo, want_cls, bri, sat, progress, fit, own, steep)
        return run


def build_real(path, n, s, lat, lon, lo, hi, want_photo=True, want_cls=True, bri=0.85, sat=0.9,
               progress=lambda t: None, fit=(1.0, 0.0), own=(None, None), steep=1.0):
    """Makes a map from geographic data. hi=None keeps the real height differences, multiplied by steep.
    fit: scale and rotation as in geo.Frame, own: (terrain, imagery) of the user, see georaster.py."""
    lv, fr, w = level.blank(path, n, s), geo.Frame(lat, lon, *fit), (n - 1) * s
    h, src = geo.elevation(fr, -w / 2, -w / 2, w, n, progress, own=own[0])
    m = min(n, 513) if lv.low_sec else level.SEC_N        # a finer grid outside the map is filled in between below
    big, _ = geo.elevation(fr, -1.5 * w, -1.5 * w, 3 * w, 3 * (m - 1) + 1, progress, bool(lv.low_sec), own[0])
    idx = np.linspace(0, n - 1, m).round().astype(int)
    coarse = h[np.ix_(idx, idx)]
    mid = big[m - 1:2 * m - 1, m - 1:2 * m - 1]
    big += np.median(coarse - mid)            # wspólny poziom odniesienia obu źródeł
    r = np.arange(big.shape[0])
    edge = lambda a: np.clip(a - (m - 1), 0, m - 1)
    dist = np.maximum(np.maximum((m - 1) - r, r - 2 * (m - 1)), 0)
    D = np.maximum(dist[:, None], dist[None])
    fix = (coarse - big[m - 1:2 * m - 1, m - 1:2 * m - 1])[np.ix_(edge(r), edge(r))]
    big += fix * np.clip(1 - D * (w / (m - 1)) / (w * 40 / 256), 0, 1).astype(np.float32)    # dopasowuje otoczenie do krawędzi mapy
    lv.height[:] = h
    if lv.low_sec:
        under = min(float(big.min()), float(h.min()), 0.0)          # places below the sea level
        big -= under
        lv.height -= under
        highres.surround(lv, big)
    else:
        for k, (x, z) in level.SECONDARY.items():
            a, b = (z + 1) * (m - 1), (x + 1) * (m - 1)
            lv.secondary[k] = big[a:a + m, b:b + m].copy()
    lv.remap_heights(lo, lo + max(float(h.max() - h.min()) * steep, 1.0) if hi is None else hi)
    note = src
    if want_photo:
        c = lv.color.shape[0]
        img, psrc = geo.photo(fr, -w / 2, -w / 2, w, c, progress, own[1], True)
        note += ", " + psrc
        if want_cls:
            progress("Detecting ground types")
            lv.weights[:] = geo.classify(img, lv.height, lv.scale)
            lv.update_materials()
        lv.color[:] = geo.grade(img, bri, 1.0, sat)
        far, _ = geo.photo(fr, -1.5 * w, -1.5 * w, 3 * w, 1536, progress, own[1])
        lv.photo = img, far
        far = geo.grade(far, bri, 1.0, sat)
        lv.sec_color[:] = far
    lv.mark_all()
    lv.geo, lv.geo_fit = (lat, lon), tuple(map(float, fit))
    lv.dirty.add("geo")
    return lv, note


KIND_COLORS = {"main": "#ffffff", "local": "#ffe14d", "street": "#d0d4d8", "cobble": "#ff9b3d", "gravel": "#8fb7ff",
               "dirt": "#d98a4e", "drive": "#9aa0a6", "path": "#7fd07f"}


class OsmDialog(QDialog):
    """Pobiera drogi z OpenStreetMap i pozwala dobrać do nich rodzaje dróg z moda."""

    def __init__(self, win: "MainWindow", auto: bool):
        super().__init__(win)
        self.win, self.lv, self.net, self.worker = win, win.lv, None, None
        self.setWindowTitle("Roads from OpenStreetMap")
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        lay.addLayout(left)
        f = QFormLayout()
        left.addLayout(f)
        self.coords = QLineEdit(placeholderText="52.2297, 21.0122 or a Google Maps link")
        if self.lv.geo:
            self.coords.setText("{:.6f}, {:.6f}".format(*self.lv.geo))
        f.addRow("Map centre", self.coords)
        self.fit = PlaceFit(f, self.lv.geo_fit)
        self.get = QPushButton("Download roads", clicked=self.download)
        f.addRow("", self.get)
        self.info = QLabel(wordWrap=True)
        self.info.setText("" if self.lv.geo else ("This map has no saved location. Enter the centre of the real place, "
                                                  "and the scale and rotation if the map is not 1:1 with north at the top."))
        f.addRow(self.info)
        g = QGridLayout()
        left.addLayout(g)
        for c, t in enumerate(("Roads in reality", "Found", "Road type in game")):
            g.addWidget(QLabel(f"<b>{t}</b>"), 0, c)
        self.rows = {}
        for r, k in enumerate(osm.KINDS, 1):
            px = QPixmap(14, 14)
            px.fill(QColor(KIND_COLORS[k.key]))
            on, n, combo = QCheckBox(k.label), QLabel("–"), RoadBox()
            on.setIcon(QIcon(px))
            n.setMinimumWidth(n.fontMetrics().horizontalAdvance("9999, total 999.9 km") + 8)
            on.setChecked(k.on)
            on.toggled.connect(self.redraw)
            for i in range(win.road_type.count()):
                combo.addItem(win.road_type.itemText(i), win.road_type.itemData(i))
            combo.setCurrentIndex(max(combo.findData(k.template.lower()), 0))
            combo.set_thumbs(win.thumbs)
            combo.setMinimumContentsLength(27)
            for c, w in enumerate((on, n, combo)):
                g.addWidget(w, r, c)
            self.rows[k.key] = on, n, combo
        self.level_on, self.paint_on = QCheckBox("Level the terrain under roads"), QCheckBox(
            "Paint detail under roads (terrain colour stays)")
        self.junc_on = QCheckBox("Make junctions")
        for c in (self.level_on, self.paint_on, self.junc_on):
            c.setChecked(True)
            left.addWidget(c)
        self.old = [r for r in win.roads if r.name.lower().startswith(osm.PREFIX)]
        self.replace = QCheckBox("Replace roads loaded earlier from OpenStreetMap ({0})".format(len(self.old)))
        self.replace.setChecked(True)
        self.replace.setVisible(bool(self.old))
        left.addWidget(self.replace)
        note = QLabel(osm.ATTRIBUTION + ". Credit this source in the map description.", wordWrap=True)
        note.setObjectName("hint")
        left.addWidget(note)
        left.addStretch(1)
        self.box = buttons(self, "Load roads")
        self.box.button(QDialogButtonBox.Ok).setEnabled(False)
        self.get.setAutoDefault(False)
        left.addWidget(self.box)
        side, n = 560, self.lv.color.shape[0]
        self.back = pixmap(self.lv.color[::max(n // 1024, 1), ::max(n // 1024, 1)], side)
        self.view = QLabel()
        self.view.setPixmap(self.back)
        lay.addWidget(self.view)
        if auto and self.lv.geo:
            self.download()

    def download(self):
        try:
            self.geo = geo.parse_coords(self.coords.text())
        except ValueError as e:
            self.info.setText(str(e))
            return
        self.get.setEnabled(False)
        self.info.setText("Downloading roads…")
        fr, half = geo.Frame(*self.geo, *self.fit.value()), self.lv.half
        self.worker = Worker(lambda pr: osm.build(osm.fetch(fr, half, pr), fr, half), self)
        self.worker.progress.connect(self.info.setText)
        self.worker.done.connect(self.ready)
        self.worker.failed.connect(lambda m: (self.info.setText(m), self.get.setEnabled(True)))
        self.worker.start()

    def ready(self, net):
        self.net = net
        self.get.setEnabled(True)
        s = net.summary()
        for k, (_, n, _) in self.rows.items():
            c, d = s.get(k, (0, 0))
            n.setText("{0}, total {1:.1f} km".format(c, d / 1000) if c else "–")
        self.redraw()

    def redraw(self, *_):
        if self.net is None:
            return
        px = QPixmap(self.back)
        p, k, h = QPainter(px), px.width() / self.lv.world, self.lv.half
        p.setRenderHint(QPainter.Antialiasing)
        n = 0
        for l in self.net.lines:
            if self.rows[l.kind][0].isChecked():
                n += 1
                line = QPolygonF([QPointF((x + h) * k, (h - z) * k) for x, z in l.pts])
                for color, w in (("#101418", 4.0), (KIND_COLORS[l.kind], 2.2 if l.kind == "main" else 1.5)):
                    p.setPen(QPen(QColor(color), w))
                    p.drawPolyline(line)
        p.setPen(QPen(QColor("#ff3b3b"), 2))
        for x, z in self.net.bridges:
            p.drawEllipse(QPointF((x + h) * k, (h - z) * k), 6, 6)
        p.end()
        self.view.setPixmap(px)
        t = "To load: {0} roads.".format(n) if self.net.lines else "OpenStreetMap has no roads here."
        if n > 380:
            t += " That is more than on any PR map (the most, 383, is on Muttrah). Turn off less important types."
        if self.net.bridges:
            t += " Skipped bridges: {0} (red circles). Place a bridge object there.".format(len(self.net.bridges))
        self.info.setText(t)
        self.box.button(QDialogButtonBox.Ok).setEnabled(n > 0)

    def done(self, r):
        if self.worker:
            self.worker.wait()
        super().done(r)

    def job(self):
        """Funkcja dla wątku roboczego: (drogi po zmianie, pociągnięcie terenu, ile nowych, skrzyżowania, ile za ciasnych)."""
        win, net, lv, T = self.win, self.net, self.lv, self.win.templates
        choice = {k: combo.currentData() for k, (on, _, combo) in self.rows.items() if on.isChecked()}
        drop = {id(r) for r in self.old} if self.replace.isChecked() else set()
        keep = [r for r in win.roads if id(r) not in drop]
        level_on = self.level_on.isChecked()
        layers = {k: win.layer_for(T[k]) for k in choice.values()} if self.paint_on.isChecked() else None
        junc_on, have, radius = self.junc_on.isChecked(), list(win.junctions), win.junc_radius.value()
        shoulder, smooth, band = win.shoulder.value(), win.road_smooth.value(), win.road_band.value() / 100

        def run(progress):
            progress("Working out road paths")
            new = osm.to_roads(net, choice, T, {r.name for r in keep})
            st = edit.Stroke(lv)
            osm.shape(st, new, T, level_on, shoulder, smooth, layers, band, progress)
            js, bad = have, 0
            if junc_on:
                progress("Making junctions")
                js, bad = junctions.find(keep + new, T, radius)
                js = have + [j for j in js if all(np.hypot(j.x - h.x, j.z - h.z) > 9 for h in have)]
                sh, gone = junctions.shapes(js, keep + new, T, win.look)
                js = [j for j in js if j in sh]                 # po podmianie dróg część starych znika
                if level_on:
                    for j in js:
                        if j not in have:
                            junctions.level_ground(st, sh[j], shoulder)
            return keep + new, st, len(new), js, bad
        return run


class LibraryDialog(QDialog):
    """Zestawy roślin z innych map moda."""

    def __init__(self, parent, kind, items):
        super().__init__(parent)
        self.setWindowTitle("{0}: sets from PR maps".format(growth.NAMES[kind]))
        self.resize(1080, 620)
        self.items, self.kind, self.plants = items, kind, parent.plants
        lay = QVBoxLayout(self)
        self.find = QLineEdit(placeholderText="Search by map, name or plant, e.g. kassel, fir, birch")
        self.find.textChanged.connect(self.filter)
        lay.addWidget(self.find)
        self.list = QListWidget()
        self.list.setIconSize(QSize(148, 44))
        self.list.setUniformItemSizes(True)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        r = QHBoxLayout()
        lay.addLayout(r, 1)
        r.addWidget(self.list, 1)
        self.view = QLabel(alignment=Qt.AlignTop | Qt.AlignLeft)
        self.view.setFixedWidth(420)
        r.addWidget(self.view)
        self.list.currentRowChanged.connect(self.show_plants)
        self.list.verticalScrollBar().valueChanged.connect(self.icons)
        self.plants.ready.connect(self.show_plants)
        lay.addWidget(buttons(self, "Add"))
        self.filter()

    def filter(self):
        q = self.find.text().lower().split()
        self.list.clear()
        for i, (lvl, m) in enumerate(self.items):
            what = list(dict.fromkeys(d.get("geometry") or d.get("Texture", "?") for _, d in m.types))
            text = f"{lvl}  ·  {m.name}\n{', '.join(what)}"
            if all(w in text.lower() for w in q):
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, i)
                it.setSizeHint(QSize(200, 50))
                self.list.addItem(it)
        self.list.setCurrentRow(0)
        self.icons()

    def keys(self, it):
        lvl, m = self.items[it.data(Qt.UserRole)]
        return plant_keys(self.kind, m, lvl)

    def icons(self, *_):
        """Obrazki tylko dla widocznych wierszy."""
        a = self.list.indexAt(QPoint(5, 5)).row()
        for i in range(max(a, 0), min(max(a, 0) + self.list.height() // 50 + 2, self.list.count())):
            self.list.item(i).setIcon(self.plants.strip(self.keys(self.list.item(i))))

    def show_plants(self, *_):
        it = self.list.currentItem()
        self.view.setPixmap(self.plants.sheet(self.keys(it), 414, 3, 9) if it else QPixmap())
        self.icons()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.icons()

    def chosen(self):
        it = self.list.currentItem()
        return self.items[it.data(Qt.UserRole)][1] if it else None


class PlantsDialog(QDialog):
    """Tabela roślin jednego zestawu."""

    def __init__(self, parent, kind, mat, names):
        super().__init__(parent)
        self.setWindowTitle("Plants in set {0}".format(mat.name))
        self.resize(1060, 520)
        self.keys, self.kind, self.plants = list(growth.KEYS[kind]), kind, parent.plants
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, len(self.keys) + 1)
        self.table.setHorizontalHeaderLabels(["Name"] + [growth.LABELS[k] for k in self.keys])
        self.extra = [{k: v for k, v in d.items() if k not in self.keys} for _, d in mat.types]
        self.names = names
        self.no_wheel = NoWheel(self)
        for n, d in mat.types:
            self.row(n, d)
        self.table.setIconSize(QSize(64, 64))
        self.table.verticalHeader().setDefaultSectionSize(70)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 210)
        if kind == "over":
            self.table.setColumnWidth(1, 270)
        else:
            self.table.setColumnWidth(1, 180), self.table.setColumnWidth(2, 180)
        self.table.itemChanged.connect(self.pictures)
        self.plants.ready.connect(self.pictures)
        self.pictures()
        lay.addWidget(self.table)
        r = QHBoxLayout()
        r.addWidget(QPushButton("Add plant", clicked=self.add, autoDefault=False))
        r.addWidget(QPushButton("Remove selected", clicked=self.remove, autoDefault=False))
        r.addStretch(1)
        lay.addLayout(r)
        if kind == "over":
            lay.addWidget(QLabel("Density 1 is approx. 10 plants per hectare. Distances are measured in model radii."))
        else:
            q = beside(QLabel("About Grid and Texture"), "Grid is the shape of a clump and Texture the picture on it. Both come from BF2Editor. A new grid also brings the texture "
                       "that PR maps use with it, if yours was not made for that shape. You can change it afterwards."
                       ) if parent.grass.files else QLabel("BF2Editor was not found in this game folder, so there are no grids to choose from.", objectName="hint", wordWrap=True)
            lay.addWidget(q)
        lay.addWidget(buttons(self, "Apply"))

    def row(self, name, d):
        i = self.table.rowCount()
        self.table.insertRow(i)
        self.table.setItem(i, 0, QTableWidgetItem(name))
        for c, k in enumerate(self.keys, 1):
            v = d.get(k, "" if k in ("Mesh", "Texture") else growth.KEYS[self.kind][k])
            if k in ("Mesh", "Texture"):
                w = GrassBox(k, v, self.plants, d)
                self.table.setCellWidget(i, c, w)
                if k == "Texture":
                    w.other = self.table.cellWidget(i, self.keys.index("Mesh") + 1)
                    w.other.other = w
                w.currentIndexChanged.connect(self.pictures)
            elif k == "geometry":
                w = PictureBox()
                w.setEditable(True)
                w.setIconSize(QSize(32, 32))
                for n in self.names:
                    w.addItem(n, n)
                w.setCurrentIndex(w.findText(v, Qt.MatchFixedString))
                w.setCurrentText(v)
                w.set_thumbs(self.plants)
                w.currentTextChanged.connect(self.pictures)
                self.table.setCellWidget(i, c, w)
            else:
                self.table.setItem(i, c, QTableWidgetItem(v))
        self.no_wheel.cover(self.table)

    def _text(self, r: int, c: int) -> str:
        w, it = self.table.cellWidget(r, c), self.table.item(r, c)
        return w.value() if isinstance(w, GrassBox) else w.currentText() if w else it.text() if it else ""

    def pictures(self, *_):
        """Obrazek rośliny przy jej nazwie, także po zmianie modelu albo tekstury."""
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            d = dict(self.extra[r]) if r < len(self.extra) else {}
            for c, k in enumerate(self.keys, 1):
                d[k] = self._text(r, c)
            px = self.plants.get(plant_key(self.kind, d), (64, 64))
            if px and self.table.item(r, 0):
                self.table.item(r, 0).setIcon(QIcon(px))
        self.table.blockSignals(False)

    def add(self):
        used, i = {self.table.item(r, 0).text() for r in range(self.table.rowCount())}, 1
        while f"plant_{i}" in used:
            i += 1
        self.extra.append({})
        self.row(f"plant_{i}", {"geometry": self.names[0] if self.names else ""} if self.kind == "over" else dict(growth.KEYS["under"]))
        self.pictures()

    def remove(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            del self.extra[r]

    def types(self):
        out = []
        for r in range(self.table.rowCount()):
            d = {}
            for c, k in enumerate(self.keys, 1):
                v = self._text(r, c).strip()
                if v or k not in ("Mesh", "Texture"):               # no grid means crossed planes
                    d[k] = v or growth.KEYS[self.kind][k]
            name = re.sub(r"\W+", "_", self.table.item(r, 0).text().strip()) or f"plant_{r + 1}"
            out.append((name, d | self.extra[r]))
        return out

    def accept(self):
        for n, d in self.types():
            for k, v in d.items():
                if k in growth.KEYS[self.kind] and k not in ("geometry", "Mesh", "Texture") and not re.fullmatch(
                        r"-?[\d.]+( -?[\d.]+)?", v):
                    QMessageBox.warning(self, "Invalid value", "{0}: “{1}” must be a number, with a decimal point.".format(n, growth.LABELS[k]))
                    return
            if self.kind == "over" and not d["geometry"]:
                QMessageBox.warning(self, "No model", "{0}: choose a model.".format(n))
                return
        super().accept()


class HeightDialog(QDialog):
    def __init__(self, parent, lv):
        super().__init__(parent)
        self.setWindowTitle("Height range")
        f = QFormLayout(self)
        lo, hi = float(lv.height.min()), float(lv.height.max())
        f.addRow(QLabel("Now: from {0:.1f} m to {1:.1f} m".format(lo, hi)))
        self.lo, self.hi = spin(lo, 0, 5000, 1, 1, " m"), spin(hi, 1, 8000, 1, 1, " m")
        self.sea_on = QCheckBox("Water at level")
        self.sea_on.setChecked(lv.sea_level > -1000)
        self.sea = spin(max(lv.sea_level, 0), 0, 5000, 0.25, 2, " m")
        f.addRow("Lowest point", self.lo)
        f.addRow("Highest point", self.hi)
        f.addRow(self.sea_on, self.sea)
        f.addRow(buttons(self, "Apply"))


class MainWindow(QMainWindow, Saving):
    trees_ready = Signal(object)

    @property
    def backups(self) -> Path:
        return BACKUPS

    def __init__(self):
        super().__init__()
        p = QApplication.palette()                       # barwa zaznaczeń taka sama jak reszty okna, a nie z ustawień Windows
        for role in (QPalette.Highlight, QPalette.Accent):
            p.setColor(role, QColor("#2f7dd1"))
        p.setColor(QPalette.HighlightedText, QColor("white"))
        QApplication.setPalette(p)
        QApplication.styleHints().colorSchemeChanged.connect(lambda *_: QTimer.singleShot(0, self.retheme))
        self.cfg = json.loads(SETTINGS.read_text("utf-8")) if SETTINGS.exists() else {}
        self.mod = Path(self.cfg.get("mod", DEFAULT_MOD))
        self.lv, self.history, self.stroke = None, edit.History(), None
        self.fields: list[fields.Field] = []
        self.fields_dirty, self.new_level, self.worker = False, False, None
        self.pictures, self.grab_clicks = Overlays(self), None       # grab_clicks: takes the clicks on the map instead of the tool
        self.crops, self.textures, self.details, self.templates = {}, {}, {}, {}
        self.roads: list[roads.Road] = []
        self.road_disk: dict[str, roads.Road] = {}
        self.road_pts, self.held, self._ribbons, self._filling = [], None, {}, False
        self._pt_road = None
        self.road_pt, self.road_giz, self.road_drag = None, None, None      # numer wybranego punktu drogi, jego uchwyty i trwające przeciąganie
        self.h_saved = None
        self.junctions: list[junctions.Junction] = []
        self.junc_disk, self._shapes, self._looks, self.junc_sel = {}, {}, {}, None
        self.growth: dict[str, growth.Growth] = {}
        self.suffix = ""                                    # customTextureSuffix of the open map
        self.forest, self.meshes, self._block, self.trees_on = Forest(), None, {}, True
        self._grown, self._growing = None, False
        self.trees_ready.connect(self._trees_done)
        self.trench_pts = []
        self.tool, self.tint, self.poly, self.ramp_a, self.target = "raise", (110, 95, 60), [], None, 0.0
        self.palettes: list[Palette] = []
        self.view = View3D()
        self.view.road_loader = self._road_images
        self.ext, self.owner = [], {}
        self.setCentralWidget(self.view)
        self.binds, self.bound = keys.held(), {}
        self.ext = [ObjectTools(self), GameTools(self), SkyTools(self), MapTools(self), SoundTools(self), MechTools(self), TrenchTools(self), LineTools(self), FenceTools(self), TrackTools(self)]
        self.ext.append(FinishTools(self))
        self.owner = {t[0]: e for e in self.ext for t in e.TOOLS}
        self._build_menu()
        self._build_panel()
        v = self.view
        v.hovered.connect(self._hover)
        v.pressed.connect(self._press)
        v.dragged.connect(self._drag)
        v.released.connect(self._release)
        v.double_clicked.connect(lambda x, z: None if self.grab_clicks else self.owner[self.tool].double(x, z) if self.tool in self.owner else {
            "poly": self._finish_poly, "road": self._finish_road, "trench": self._finish_trench}.get(self.tool, lambda: None)())
        v.resize_brush.connect(lambda k: self.tool in self.owner and self.owner[self.tool].wheel(k)
                               or self.radius.setValue(self.radius.value() * k))
        v.set_pace(float(self.cfg.get("pace", 1)))
        v.paced.connect(lambda k: self.cfg.update(pace=round(k, 3)))
        self._load_mod()
        self.wheel = NoWheel(self)
        self.wheel.cover(self.dock)
        self.fly_keys = FlyKeys(self)
        for q in self.dock.findChildren(QListWidget):
            q.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._select_tool("raise")
        self.start = StartPage(self)
        self._title()
        self.resize(1500, 900)

    # ---- budowa okna ----
    def whole_map(self) -> dict[str, list]:
        """Polecenia działające na całej mapie, według działów. Są w panelu, w menu Mapa i w wyszukiwarce."""
        O, S, M, D = self.ext[0], self.ext[2], self.ext[3], self.ext[4]
        return {"Terrain": [("Height range and water level…", self.heights), ("Heightmap resolution…", self.resolution), ("Smooth the whole map", self.smooth_all),
                            ("Smooth the surroundings", self.smooth_far), ("Fit the surroundings to the map edges", self.join_far)],
                "Ground": [("Apply an image as ground colour…", self.import_image), ("Apply an image to the surroundings…", self.import_far_image),
                           ("Low detail texture (view from afar)…", self.low_detail), ("Overlay pictures…", self.pictures.open)],
                "Roads": [("Load roads from OpenStreetMap…", self.import_osm), ("Make missing junctions", self.all_junctions)],
                "Fields": [("Merge fields into objects and save", self.export_fields)],
                "Plants": [("Remove plants from roads and fields", self.clear_growth)],
                "Objects": [("Place buildings from OpenStreetMap…", O.osm_buildings), ("Replace objects…", O.replace_dialog)],
                "Sounds": [("Place sounds automatically…", D.auto)],
                "Finish": [("Sky, sun, fog and water…", S.open), ("Check map…", O.check), ("Profiler…", self.ext[-1].profile), ("Reflections…", self.ext[-1].reflections), ("Lightmaps…", self.ext[-1].lightmaps), ("Minimap…", M.open),
                           ("Pack map for the game…", self.ext[-1].pack)]}

    def _build_menu(self):
        def act(menu, text, fn, key=None, pic=None, on=None):
            """on: przełącznik z podanym stanem początkowym."""
            a = QAction(text, self)
            if on is None:
                a.triggered.connect(lambda *_: fn())
            else:
                a.setCheckable(True)
                a.setChecked(on)
                a.toggled.connect(fn)
            self._bind(f"{menu.title()}/{text.rstrip('…')}", f"{menu.title()}: {text.rstrip('…')}", key or "", a)
            if pic:
                a.setIcon(icon(pic))
                a.setProperty("pic", pic)
            menu.addAction(a)
            return a
        S = self.ext[2]
        m = self.menuBar().addMenu("File")
        a_real = act(m, "New map from a real place…", lambda: self.new_map(False), "Ctrl+N")
        a_file = act(m, "New map from a heightmap…", lambda: self.new_map(True))
        a_blank = act(m, "New blank map…", self.new_blank)
        m.addSeparator()
        a_open = act(m, "Open map…", self.open_dialog, "Ctrl+O", "otworz")
        self.m_recent = m.addMenu("Recently opened")
        self.m_recent.aboutToShow.connect(self._fill_recent)
        self.a_save = act(m, "Save", self.save, "Ctrl+S", "zapisz")
        a_parts = act(m, "Save selected parts…", self.save_as_parts, "Ctrl+Shift+S")
        a_comp = act(m, "Compile map…", lambda: self.save_as_parts(True), "Ctrl+B")
        self.a_compile = act(m, "Compile when saving", lambda on: (self.cfg.update(compile=on), self._save_cfg()), on=self.cfg.get("compile", True))
        m.addSeparator()
        act(m, "Show backups", lambda: (BACKUPS.mkdir(exist_ok=True), QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(BACKUPS)))))
        act(m, "Choose mod folder…", self.choose_mod)
        m = self.menuBar().addMenu("Edit")
        self.a_undo = act(m, "Undo", lambda: self._undo(True), "Ctrl+Z", "cofnij")
        self.a_redo = act(m, "Redo", lambda: self._undo(False), "Ctrl+Y", "ponow")
        m = self.m_map = self.menuBar().addMenu("Map")
        short = {"Replace objects…": ("Ctrl+H",), "Profiler…": ("Ctrl+P",), "Check map…": ("Ctrl+K", "sprawdz"), "Minimap…": ("Ctrl+M", "minimapa")}
        self.a_whole = {}
        for sec, A in self.whole_map().items():
            m.addSection(sec)
            for t, fn in A:
                self.a_whole[t] = act(m, t, fn, *short.get(t, ()))
        m = self.menuBar().addMenu("View")
        g, modes = QActionGroup(self), []
        for k, (i, t) in enumerate(((0, "Colour and detail"), (4, "Colour alone"), (1, "Detail layers"),
                                    (2, "Heights with contours"), (3, "Relief only"))):
            a = act(m, t, lambda on, i=i: on and self._mode(i), f"F{k + 1}", on=i == 0)
            g.addAction(a)
            modes.append(a)
        self.a_overlay = act(m, "Colours of detail layers", lambda on: None, "Shift+F3", on=False)
        try:
            self.view.set_layer_colors(np.reshape(self.cfg["layer_colors"], (6, 3)))
        except (KeyError, TypeError, ValueError):
            pass
        m.addSeparator()
        self.toggles = []
        self.a_trees = act(m, "Trees", self._trees_toggled, "F6", "Plants", True)
        self.a_grass = act(m, "Grass", lambda on: (setattr(self.view, "grass_on", on), self.view.update()), "F9", "trawa", True)
        self.a_around = act(m, "Surrounding terrain", self._around_toggled, "Shift+F6", on=self.cfg.get("around", True) is not False)
        self.a_around.setToolTip("Draws the terrain around the map. It stays in the map also when hidden.")
        self.view.around_on = self.a_around.isChecked()
        self.a_pictures = act(m, "Overlay pictures", lambda on: self.pictures.show(), "Shift+F2", on=True)
        self.a_pictures.setToolTip("Old maps or photos laid over the terrain. You choose them in Ground > Overlay pictures…")
        a_objs = act(m, "Objects", lambda on: (setattr(self.view, "objects_on", on), self.view.update()), "F7", "Objects", True)
        self.a_fx = act(m, "Smoke and fire", lambda on: (setattr(self.view, "effects_on", on), self.view.update()), "Shift+F7", on=True)
        self.a_sway = act(m, "Sway in the wind", lambda on: (setattr(self.view, "sway_on", on), self.cfg.update(sway=on), self._save_cfg(), self.view.update()),
                          "Shift+F9", on=self.cfg.get("sway", True) is not False)
        self.view.sway_on = self.a_sway.isChecked()
        self.a_gusts = act(m, "Gusts of wind (experimental)", lambda on: (setattr(self.view, "gusts_on", on), self.cfg.update(gusts=on), self._save_cfg(), self.view.update()),
                           on=self.cfg.get("gusts") is True)
        self.a_gusts.setToolTip("An experiment, only in this preview: waves of wind travel over the grass, crops and trees. The game cannot do that. Turned off, plants move as in PR.")
        self.view.gusts_on = self.a_gusts.isChecked()
        self.a_sound = act(m, "Ambient sounds", self.ext[4].hear, "M", on=False)
        self.a_shade = act(m, "Shadows of the sun (preview only)", self._shade_toggled, "Shift+F8", on=False)
        self.a_shade.setToolTip("Light and shadows counted live in the same way as baking does it. They are not saved in the map.")
        self.a_dome = act(m, "Soft light of the sky with them", self._dome_toggled, on=self.cfg.get("sky_light", True) is not False)
        self.a_dome.setToolTip("Darkens places that see little of the sky: beside walls, under roofs and trees. Turn it off on a slow graphics card.")
        self.view.sky_light = self.a_dome.isChecked()
        self.a_baked = act(m, "Baked lightmaps", self._baked_toggled, "Ctrl+F8", on=False)
        self.a_baked.setToolTip("The shadows the game will show: from the files of the map or from the last baking.")
        S.a_on = act(m, "In-game lighting", S.show_env, "F8", "swiatlo", False)
        a_grid = act(m, "Grid", lambda on: (setattr(self.view, "grid", on), self.view.update()), "G", "siatka", True)
        m.addSeparator()
        a_top = act(m, "Top view", self.view.top_view, "T", "gora")
        act(m, "Field of view…", lambda: CameraDialog(self).exec())
        try:
            self.view.set_fov(*map(float, self.cfg["fov"]))
        except (KeyError, TypeError, ValueError):
            pass
        self.a_walk = act(m, "Walk as a soldier", self._walk_toggled, "C", "zolnierz", False)
        self.a_walk.setIconText("Soldier")
        self.view.walking.connect(self.a_walk.setChecked)
        m = self.menuBar().addMenu("Help")
        act(m, "Controls and shortcuts", self.help, "F12")
        act(m, "Change keys…", self.edit_keys)
        act(m, "Create desktop shortcut", self.shortcut)
        m.addSeparator()
        act(m, "Check for updates…", self.check_updates)
        self.a_auto = act(m, "Check for updates at startup", self._auto_updates, on=self.cfg.get("updates", True))
        self.b_update = QPushButton(objectName="update", clicked=lambda: self.offer_update(self.news))
        self.b_update.hide()
        self.menuBar().setCornerWidget(self.b_update)
        self.news: list[dict] = []

        bar = QToolBar("Toolbar", self)
        bar.setMovable(False)
        bar.setIconSize(QSize(20, 20))
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        bar.toggleViewAction().setEnabled(False)
        self.addToolBar(Qt.TopToolBarArea, bar)

        def drop(text, pic, *acts, menu=None, main=None):
            b = QToolButton(text=text, icon=icon(pic), toolButtonStyle=Qt.ToolButtonTextBesideIcon)
            b.setProperty("pic", pic)
            if main:
                b.setPopupMode(QToolButton.MenuButtonPopup)
                b.clicked.connect(main.trigger)
            else:
                b.setPopupMode(QToolButton.InstantPopup)
            q = menu or QMenu(b)
            for a in acts:
                q.addAction(a)
            b.setMenu(q)
            bar.addWidget(b)
            return b
        drop("New ▾", "nowa", a_real, a_file, a_blank)
        drop("Open", "otworz", menu=self.m_recent, main=a_open)
        bar.addAction(self.a_save)
        bar.addSeparator()
        for a in (self.a_undo, self.a_redo):
            bar.addAction(a)
            bar.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly)
        bar.addSeparator()
        self.b_mode = drop("View ▾", "widok", *modes)
        self.toggles = [self.a_trees, self.a_grass, a_objs, S.a_on, a_grid, a_top, self.a_walk]
        for a in self.toggles:
            bar.addAction(a)
        q = QWidget()
        q.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(q)
        self.map_only = [self.a_save, a_parts, a_comp, self.b_mode, self.a_trees, self.a_grass, a_objs, S.a_on, a_grid, a_top, self.a_walk, self.a_overlay, *modes, *self.a_whole.values()]
        self.bar = bar

    def _build_panel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.sections = {n: list(v) for n, v in SECTIONS.items()}
        self.tips = {t[0]: t for t in TOOLS}
        for e in filter(lambda e: e.TOOLS, self.ext):
            self.sections.setdefault(e.SECTION, []).extend(t[0] for t in e.TOOLS)
            self.tips.update({t[0]: t for t in e.TOOLS})
        self.last_tool: dict[str, str] = {}
        # działy: pasek po lewej
        rail = self.rail = QToolBar("Sections", self, objectName="rail")
        rail.setMovable(False)
        rail.setIconSize(QSize(24, 24))
        rail.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        rail.toggleViewAction().setEnabled(False)
        self.addToolBar(Qt.LeftToolBarArea, rail)
        grp, self.sec_btns = QActionGroup(self), {}
        for i, n in enumerate(self.sections):
            a = QAction(icon(n), n, self, checkable=True)
            a.setProperty("pic", n)
            a.setToolTip(f"{n}: {ABOUT.get(n, '')}")
            self._bind(f"Section/{n}", f"Section {n}", str((i + 1) % 10), a)
            a.triggered.connect(lambda _=0, n=n: self._select_tool(self.last_tool.get(n, self.sections[n][0])))
            grp.addAction(a)
            rail.addAction(a)
            self.sec_btns[n] = a
        # narzędzia działu
        self.head, self.hint = QLabel(objectName="head"), Tip()
        lay.addWidget(beside(self.head, self.hint))
        self.tool_btns, self.tool_boxes = {}, {}
        for n, keys in self.sections.items():
            box, grp = QWidget(), QButtonGroup(self)
            g = QGridLayout(box)
            g.setContentsMargins(0, 2, 0, 2)
            g.setSpacing(4)
            for i, k in enumerate(keys):
                b = QToolButton(text=self.tips[k][1], checkable=True, toolTip=self.tips[k][2], objectName="tool")
                b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                b.clicked.connect(lambda _=0, k=k: self._select_tool(k))
                grp.addButton(b)
                self.tool_btns[k] = b
                g.addWidget(b, i // 2, i % 2, 1, 2 if i == len(keys) - 1 and i % 2 == 0 else 1)
            self.tool_boxes[n] = box
            lay.addWidget(box)
        lay.addWidget(self.ext[0].layer_box)

        box = self.brush_box = QGroupBox("Brush")
        f = QFormLayout(box)
        self.radius = spin(20, 1, 1500, 1, 1, " m")
        self.strength = QSlider(Qt.Horizontal, minimum=1, maximum=100, value=35)
        self.hard = QSlider(Qt.Horizontal, minimum=0, maximum=95, value=30)
        self.radius.valueChanged.connect(self._brush)
        self.hard.valueChanged.connect(self._brush)
        f.addRow("Radius", self.radius)
        f.addRow("Strength", self.strength)
        self.shape = None                                   # shape_changed() is called while it is being made
        self.shape = BrushShape(self)
        f.addRow(self.shape)
        f.addRow("Hardness", self.hard)
        self.far_on = QCheckBox("Affect surrounding terrain")
        self.far_on.setToolTip("The same brush shapes and paints the surroundings. Their grid is coarser, so a small brush grows there\n"
                               "to reach its points. The game draws them without detail textures, only with the low detail texture.")
        self.far_on.setChecked(self.cfg.get("beyond_edge", True))
        self.far_on.toggled.connect(self._far_changed)
        f.addRow(self.far_on)
        lay.addWidget(box)

        self.stack = Pages()
        self.stack.addWidget(QWidget())
        # --- detal
        p = QWidget()
        f = self.layer_form = QFormLayout(p)
        self.layer_list = QListWidget()
        self.layer_list.setIconSize(QSize(64, 30))
        self.layer_list.currentRowChanged.connect(self._layer_changed)
        f.addRow(self.layer_list)
        row = QHBoxLayout()
        c = QCheckBox("Show on the map")
        c.setToolTip("Colours the ground by detail layer, in the colours from the list above (Shift+F3)")
        c.toggled.connect(self.a_overlay.setChecked), self.a_overlay.toggled.connect(c.setChecked)
        self.overlay_strength = QSlider(Qt.Horizontal, minimum=10, maximum=100, value=int(self.cfg.get("layer_overlay", 50)))
        self.overlay_strength.setToolTip("How strongly the colours cover the ground: left see-through, right solid")
        self.overlay_strength.setEnabled(False)
        self.overlay_strength.valueChanged.connect(self._overlay), self.overlay_strength.sliderReleased.connect(self._overlay_kept)
        self.a_overlay.toggled.connect(self._overlay)
        b = QPushButton("Colour…", clicked=self.layer_color)
        b.setToolTip("Changes the preview colour of the selected layer. The map itself does not change.")
        row.addWidget(c), row.addWidget(self.overlay_strength, 1), row.addWidget(b)
        f.addRow(row)
        self.slot_name = QLabel()
        f.addRow(beside(self.slot_name, ui_ground.SLOTS_TIP))
        self.detail = ui_ground.box("The pattern seen up close. Another one changes this slot on the whole map at once.")
        f.addRow("Detail texture", self.detail)
        self.tex = ui_ground.box("The colour this slot paints with. The slot keeps it. Ground already painted does not change.")
        f.addRow("Colour texture", self.tex)
        self.tex_view = QLabel(alignment=Qt.AlignCenter)
        f.addRow(self.tex_view)
        self.slot_auto = QCheckBox("Set the rest as on PR maps", checked=self.cfg.get("slot_auto", True) is not False)
        self.slot_auto.setToolTip("With another detail texture the slot also gets the colour texture, surface, size and look from afar that PR maps use with it")
        self.slot_auto.toggled.connect(lambda on: (self.cfg.update(slot_auto=on), self._save_cfg()))
        f.addRow(self.slot_auto)
        self.paint_what = QComboBox()
        self.paint_what.addItems(["Detail and colour", "Detail only", "Colour only"])
        f.addRow("Paint", self.paint_what)
        self.color_from = QComboBox()
        self.color_from.addItems(["from a texture", "from the palette"])
        self.color_from.setCurrentIndex(int(self.cfg.get("palette_colour") is True))
        f.addRow("Colour", self.color_from)
        self.palettes.append(Palette(self))
        f.addRow(self.palettes[0])
        self.paint_what.currentIndexChanged.connect(self._color_rows)
        self.color_from.currentIndexChanged.connect(self._color_rows)
        self.color_from.activated.connect(self._color_from_kept)
        self._color_rows()
        box = QWidget()
        self.where_info = Tip()
        self.where_box = Fold(self, "Only in chosen places", box, self.where_info)
        g = QGridLayout(box)
        self.slope_on, self.height_on = QCheckBox("slope"), QCheckBox("height")
        self.slope = spin(25, 0, 90, 1, 0, "°"), spin(90, 0, 90, 1, 0, "°")
        self.hband = spin(0, 0, 8000, 1, 1, " m"), spin(100, 0, 8000, 1, 1, " m")
        for i, (c, (lo, hi)) in enumerate(((self.slope_on, self.slope), (self.height_on, self.hband))):
            g.addWidget(c, i, 0), g.addWidget(lo, i, 1), g.addWidget(hi, i, 2)
        for t, L in (("Only ground this steep: 0° is flat, 45° a steep hill, 90° a wall.\nExample: from 25° to 90° paints only slopes, "
                      "from 0° to 10° only flat ground.", (self.slope_on, *self.slope)),
                     ("Only ground between these two heights, in metres.\nThe height under the cursor is shown at the bottom of the window.\n"
                      "Example: a narrow range just above the water paints only the shore.", (self.height_on, *self.hband))):
            for q in L:
                q.setToolTip(t)
        self.everywhere = QPushButton("Apply to the whole map using these conditions", clicked=self.paint_all)
        self.on_layer = QComboBox()
        self.on_layer.setToolTip("Only where this painted detail is the strongest one, e.g. grass only on a meadow and not on rock.\n“any” turns this condition off.")
        self.on_layer_label = QLabel("detail", toolTip=self.on_layer.toolTip())
        g.addWidget(self.on_layer_label, 2, 0), g.addWidget(self.on_layer, 2, 1, 1, 2)
        g.addWidget(self.everywhere, 3, 0, 1, 3)
        self.far_all = QPushButton("Apply to the surroundings", clicked=self.paint_far)
        self.far_all.setToolTip("Paints everything outside the map, or only the places that meet the conditions above")
        g.addWidget(self.far_all, 4, 0, 1, 3)
        for q in (self.slope_on, self.height_on):
            q.toggled.connect(self._where_marked)
        self.on_layer.currentIndexChanged.connect(self._where_marked)
        box = QWidget()
        fold = Fold(self, "More settings of this slot, on the whole map", box)
        g = QFormLayout(box)
        self.tiling = spin(4, 0.5, 256, 0.5, 2, " m")
        g.addRow("Size of one texture", self.tiling)
        self.material = QComboBox()
        self.material.addItems(list(level.MATERIAL_NAMES))
        g.addRow("In-game surface", self.material)
        self.low = QComboBox()
        self.low.addItems(list(around.LOW_NAMES))
        self.low.setToolTip("Which part of the low detail texture the layer uses from afar and in the surroundings")
        g.addRow("Seen from afar", self.low)
        self.low.activated.connect(lambda i: self._layer_edit(low=i))
        self.sides = QCheckBox("Also lay it on slopes from the side")
        self.sides.setToolTip("For rock: without it the texture is stretched on steep slopes. The guides advise it for everything that looks rocky from afar.")
        g.addRow(self.sides)
        self.side_size = spin(8, .5, 256, .5, 1, " m"), spin(16, .5, 256, .5, 1, " m")
        r = QHBoxLayout()
        r.addWidget(self.side_size[0]), r.addWidget(QLabel("×")), r.addWidget(self.side_size[1])
        g.addRow("Size on slopes", r)
        self.sides.toggled.connect(lambda _: self._layer_edit(sides=True))
        for q in self.side_size:
            q.editingFinished.connect(lambda: self._layer_edit(sides=True))
        g.addRow(QPushButton("Low detail texture…", clicked=self.low_detail))
        self.detail.currentTextChanged.connect(lambda n: self._slot_detail(n))
        self.tex.currentTextChanged.connect(lambda n: self._layer_edit(color=n))
        self.tiling.editingFinished.connect(lambda: self._layer_edit(tiling=self.tiling.value()))
        self.material.activated.connect(lambda _: self._layer_edit(material=self.material.currentText()))
        f.addRow(fold)
        self.stack.addWidget(p)
        # --- kolor
        p = QWidget()
        f = QFormLayout(p)
        self.palettes.append(Palette(self))
        f.addRow(self.palettes[1])
        self.stack.addWidget(p)
        # --- pola
        p = QWidget()
        f = QFormLayout(p)
        self.field_list = QListWidget()
        self.field_list.currentRowChanged.connect(self._field_picked)
        self.field_list.itemDoubleClicked.connect(self._goto_field)
        f.addRow(self.field_list)
        r = QHBoxLayout()
        r.addWidget(QPushButton("New field", clicked=self.add_field))
        r.addWidget(QPushButton("Delete field", clicked=self.del_field))
        f.addRow(r)
        self.crop = CropPanel()
        f.addRow(self.crop)
        self.crop.changed.connect(self._crop_changed)
        self.crop.kind.currentIndexChanged.connect(lambda i: self.margin.setValue((2, 4)[i]))
        self.crop.apply.connect(self.restyle_field), self.crop.apply_all.connect(self.all_single)
        self.margin = spin(2, 0, 20, 0.5, 1, " m")
        f.addRow("Gap from outline", self.margin)
        self.field_form = f
        box = QWidget()
        f.addRow(Fold(self, "Ground under the field", box))
        g = QFormLayout(box)
        self.ground = QCheckBox("Also paint the ground under the field")
        self.ground.setChecked(True)
        g.addRow(self.ground)
        self.ground_tex = ui_ground.box("Colour painted under the crops")
        g.addRow("Ground texture", self.ground_tex)
        self.ground_view = QLabel(alignment=Qt.AlignCenter)
        g.addRow(self.ground_view)
        self.ground_tex.currentTextChanged.connect(lambda n: self._show_tex(n, self.ground_view))
        self.field_info = QLabel(wordWrap=True)
        f.addRow(self.field_info)
        self.stack.addWidget(p)
        # --- drogi
        p = QWidget()
        f = self.road_form = QFormLayout(p)
        self.road_list = QListWidget()
        self.road_list.currentRowChanged.connect(self._road_selected)
        self.road_list.itemDoubleClicked.connect(self._goto_road)
        f.addRow(self.road_list)
        self.road_type = RoadBox()
        self.road_type.currentIndexChanged.connect(self._road_type_changed)
        f.addRow("Road type", self.road_type)
        self.road_view = QLabel(alignment=Qt.AlignCenter)
        f.addRow(self.road_view)
        box = QWidget()
        self.road_new = Fold(self, "Junctions and ground under the road", box)
        f.addRow(self.road_new)
        g = QFormLayout(box)
        extra = QWidget()
        f.addRow(Fold(self, "Road ends and order", extra))
        f = QFormLayout(extra)
        self.fade_a, self.fade_b = spin(3, 0, 50, 1, 1, " m"), spin(3, 0, 50, 1, 1, " m")
        self.road_prio = spin(0, 0, 20, 1, 0)
        self.road_prio.setToolTip("At a junction the road with the higher value lies on top")
        for w_, name in ((self.fade_a, "Fade at the start"), (self.fade_b, "Fade at the end"),
                         (self.road_prio, "Order at junctions")):
            w_.valueChanged.connect(self._road_params)
            f.addRow(name, w_)
        self.road_snap = QCheckBox("Snap points to other roads")
        self.road_snap.setChecked(True)
        g.addRow(self.road_snap)
        self.road_junc = QCheckBox("Make junctions with other roads")
        self.road_junc.setChecked(True)
        g.addRow(self.road_junc)
        self.road_clear = QCheckBox("Remove trees and grass from under the road")
        self.road_clear.setChecked(True)
        self.road_now = QCheckBox("Change the ground as soon as the road is drawn")
        self.road_now.setToolTip("Turned off, a new road lies on the map as it is. “Edit road” moves its points, and the ground\n"
                                 "changes when you confirm with “Fit the terrain to this road”.")
        self.road_level = QCheckBox("Level the terrain under the road")
        self.road_paint = QCheckBox("Paint detail and colour under the road")
        self.road_level.setChecked(True), self.road_paint.setChecked(True)
        self.shoulder, self.road_smooth = spin(4, 0, 50, 1, 1, " m"), spin(12, 0, 100, 1, 0, " m")
        self.road_layer = QComboBox()
        g.addRow(self.road_now)
        g.addRow(self.road_level)
        g.addRow("Shoulder width", self.shoulder)
        g.addRow("Smoothing along the road", self.road_smooth)
        g.addRow(self.road_paint)
        g.addRow("Detail", self.road_layer)
        self.road_band = spin(70, 10, 300, 5, 0, "% of road")
        g.addRow("Painting width", self.road_band)
        g.addRow(self.road_clear)
        f = self.road_form
        box = self.pt_box = QWidget()
        q = QFormLayout(box)
        q.setContentsMargins(0, 0, 0, 0)
        self.pt_info = QLabel(wordWrap=True, objectName="hint")
        q.addRow(self.pt_info)
        self.pt_high = spin(0, 0, 9999, 0.1, 2, " m")
        self.pt_high.setKeyboardTracking(False)
        self.pt_high.valueChanged.connect(self._point_height)
        q.addRow("Height of the point", self.pt_high)
        self.b_ground = QPushButton("On the ground", clicked=lambda: self._point_height(None))
        self.b_ground.setToolTip("The selected point follows the terrain again")
        self.b_slope = QPushButton("Even slope", clicked=self.road_slope)
        self.b_slope.setToolTip("Sets the heights of all points so that the road climbs evenly from its start to its end")
        r = QHBoxLayout()
        r.addWidget(self.b_ground), r.addWidget(self.b_slope)
        q.addRow(r)
        self.b_delpt = QPushButton("Remove this point (Del)", clicked=self.road_del_point)
        self.b_thin = QPushButton("Fewer points", clicked=self.road_thin)
        self.b_thin.setToolTip("Takes away the points this road can do without. Its shape changes by less than half a metre")
        r = QHBoxLayout()
        r.addWidget(self.b_delpt), r.addWidget(self.b_thin)
        q.addRow(r)
        f.addRow(self.pt_box)
        self.b_fit = QPushButton("Fit the terrain to this road (Enter)", clicked=self.road_terrain)
        self.b_fit.setToolTip("Raises or lowers the ground to the road, and paints it and removes plants, as set in “Junctions and ground under the road”")
        self.b_delroad = QPushButton("Delete this road", clicked=self.del_road)
        f.addRow(self.b_fit)
        f.addRow(self.b_delroad)
        self.stack.addWidget(p)
        # --- okopy i ostre cięcie
        p = QWidget()
        f = self.dig_form = QFormLayout(p)
        t = digging.Trench()
        box = QWidget()
        self.dig_more, self.dig_form2 = Fold(self, "More about shape and ground", box), QFormLayout(box)
        self.cut_depth = spin(1.8, 0.2, 20, 0.1, 1, " m")
        f.addRow("Cut depth", self.cut_depth)
        self.tr_pattern = QComboBox()
        for k, name in digging.PATTERNS.items():
            self.tr_pattern.addItem(name, k)
        self.tr_width, self.tr_depth = spin(t.width, 1, 12, 0.5, 1, " m"), spin(t.depth, 0.3, 8, 0.1, 1, " m")
        self.tr_par, self.tr_sides = spin(t.parapet, 0, 3, 0.1, 1, " m"), QComboBox()
        for k, name in (("both", "on both sides"), ("left", "on the left"), ("right", "on the right")):
            self.tr_sides.addItem(name, k)
        self.tr_len, self.tr_amp = spin(t.length, 4, 60, 1, 0, " m"), spin(t.amp, 1, 30, 1, 0, " m")
        self.tr_ramp, self.tr_rough = spin(t.ramp, 0, 30, 1, 0, " m"), spin(15, 0, 100, 5, 0, "%")
        self.tr_snap = QCheckBox("Snap corners to the grid (sharper shape)")
        self.tr_snap.setChecked(True)
        for name, w_ in (("Pattern", self.tr_pattern), ("Bottom width", self.tr_width), ("Depth", self.tr_depth),
                         ("Bank height", self.tr_par), ("Bank", self.tr_sides), ("Section length", self.tr_len),
                         ("Offset", self.tr_amp), ("Exits at the ends", self.tr_ramp), ("Roughness", self.tr_rough)):
            (f if w_ in (self.tr_pattern, self.tr_width, self.tr_depth, self.tr_par) else self.dig_form2).addRow(name, w_)
        self.dig_form2.addRow(self.tr_snap)
        self.cr_min, self.cr_max = spin(2.5, 0.5, 40, 0.5, 1, " m"), spin(6, 0.5, 60, 0.5, 1, " m")
        self.cr_depth, self.cr_rim = spin(35, 5, 80, 5, 0, "% of radius"), spin(10, 0, 40, 1, 0, "% of radius")
        self.cr_gap, self.cr_rough = spin(110, 40, 400, 10, 0, "%"), spin(25, 0, 100, 5, 0, "%")
        self.cr_scorch = spin(60, 0, 100, 5, 0, "%")
        for name, w_ in (("Smallest radius", self.cr_min), ("Largest radius", self.cr_max), ("Depth", self.cr_depth),
                         ("Rim", self.cr_rim), ("Gap between craters", self.cr_gap), ("Irregularity", self.cr_rough),
                         ("Scorching", self.cr_scorch)):
            (f if w_ in (self.cr_min, self.cr_max, self.cr_depth) else self.dig_form2).addRow(name, w_)
        self.dig_paint, self.dig_layer = QCheckBox("Paint the ground"), QComboBox()
        self.dig_paint.setChecked(True)
        self.dig_form2.addRow(self.dig_paint)
        self.dig_form2.addRow("Detail", self.dig_layer)
        self.dig_clear = QCheckBox("Remove trees and grass from here")
        self.dig_clear.setChecked(True)
        self.dig_form2.addRow(self.dig_clear)
        f.addRow(self.dig_more)
        self.dig_info = QLabel(wordWrap=True)
        self.dig_info.setObjectName("hint")
        f.addRow(self.dig_info)
        self.dig_rows = {"cut": [self.cut_depth],
                         "trench": [self.tr_pattern, self.tr_width, self.tr_depth, self.tr_par, self.tr_sides, self.tr_len,
                                    self.tr_amp, self.tr_ramp, self.tr_rough, self.tr_snap, self.dig_paint, self.dig_layer, self.dig_clear],
                         "crater": [self.cr_min, self.cr_max, self.cr_depth, self.cr_rim, self.cr_gap, self.cr_rough,
                                    self.cr_scorch, self.dig_paint, self.dig_layer, self.dig_clear]}
        self.tr_width.valueChanged.connect(self._dig_info)
        self.stack.addWidget(p)
        # --- skrzyżowania
        p = QWidget()
        f = QFormLayout(p)
        self.junc_info = QLabel(wordWrap=True)
        f.addRow(self.junc_info)
        self.junc_radius = spin(6, 0, 40, 1, 1, " m")
        self.junc_radius.valueChanged.connect(self._junc_params)
        f.addRow("Corner radius", self.junc_radius)
        self.junc_type = RoadBox()
        self.junc_type.currentIndexChanged.connect(self._junc_params)
        f.addRow("Surface", self.junc_type)
        self.junc_level = QCheckBox("Level the terrain at new junctions")
        self.junc_level.setChecked(True)
        f.addRow(self.junc_level)
        f.addRow(QPushButton("Delete selected", clicked=self.del_junction))
        f.addRow(QPushButton("Delete all", clicked=lambda: self._set_junctions([])))
        self.stack.addWidget(p)
        # --- roślinność
        p = QWidget()
        f = QFormLayout(p)
        self.mat_list = QListWidget()
        self.mat_list.setIconSize(QSize(148, 44))
        self.mat_list.currentRowChanged.connect(self._plant_view)
        self.mat_list.itemDoubleClicked.connect(lambda _: self.edit_plants())
        f.addRow(self.mat_list)
        self.plant_view = QLabel(alignment=Qt.AlignLeft, wordWrap=True)
        f.addRow(self.plant_view)
        f.addRow(QPushButton("Add a set from another map…", clicked=self.add_plants))
        r = QHBoxLayout()
        r.addWidget(QPushButton("Edit plants…", clicked=self.edit_plants))
        r.addWidget(QPushButton("Delete set", clicked=self.del_plants))
        f.addRow(r)
        self.even = QCheckBox("Even density, no empty spots", clicked=self._even_changed)
        self.even.setToolTip("The game leaves small or narrow woods half empty and drops rare grass. Turned on, the map is saved so that every painted\n"
                             "spot gets the density you set. Your sets stay as they are. Applies to trees and grass on the whole map.")
        f.addRow(self.even)
        box = QWidget()
        f.addRow(Fold(self, "Avoiding roads and fields", box))
        g = QFormLayout(box)
        self.avoid = QCheckBox("Avoid roads, junctions and fields")
        self.avoid.setChecked(True)
        g.addRow(self.avoid)
        self.avoid_m = spin(1.5, 0, 30, 0.5, 1, " m")
        self.avoid_m.valueChanged.connect(lambda _: self._block.clear())
        g.addRow("Distance from road", self.avoid_m)
        box = self.sway_box = QWidget()
        self.sway_info = Tip()
        f.addRow(Fold(self, "Sway in the wind", box, self.sway_info))
        g = self.sway_form = QFormLayout(box)
        self.sway = spin(0.1, 0, 5, 0.05, 3)
        self.sway.setKeyboardTracking(False)
        self.sway.setToolTip("SwayScale in Undergrowth.cfg. Most PR maps have 0.15, 0 means that no grass on the map moves.")
        self.sway.valueChanged.connect(self._sway_changed)
        g.addRow("Grass on the whole map", self.sway)
        q = QPushButton("Show it in the preview", checkable=True, checked=self.a_sway.isChecked(), clicked=self.a_sway.setChecked)
        self.a_sway.toggled.connect(q.setChecked)
        g.addRow(q)
        c = QCheckBox("Gusts of wind (experimental)", checked=self.a_gusts.isChecked(), toolTip=self.a_gusts.toolTip(), clicked=self.a_gusts.setChecked)
        self.a_gusts.toggled.connect(c.setChecked)
        self.a_gusts.toggled.connect(lambda on: self.sway_trees.setDisabled(on))
        g.addRow(c)
        self.sway_trees = QCheckBox("Move overgrowth trees too", enabled=not self.a_gusts.isChecked())
        self.sway_trees.toggled.connect(lambda on: (setattr(self.view, "sway_trees", on), self.view.update()))
        g.addRow(self.sway_trees)
        self.stack.addWidget(p)
        for e in filter(lambda e: e.TOOLS, self.ext):
            self.stack.addWidget(e.page)
        lay.addWidget(self.stack)
        lay.addWidget(self.where_box)
        self.whole_boxes = {n: group("Whole map", A) for n, A in self.whole_map().items() if n != "Finish"}
        for b in self.whole_boxes.values():
            lay.addWidget(b)
        self.ground_box = QGroupBox("Textures in the game")
        v = QVBoxLayout(self.ground_box)
        self.ground_auto = QCheckBox("Compile them on every save", checked=self.cfg.get("compile_ground", True))
        self.ground_auto.setToolTip("The game does not read the painted ground itself, but textures compiled from it.\n"
                                    "Turned off, saving in this section is faster, and the textures are compiled when you go to another section,\n"
                                    "leave the map or press the button below. Until then the game shows the old ground.")
        self.ground_auto.toggled.connect(lambda on: (self.cfg.update(compile_ground=on), self._save_cfg()))
        self.ground_auto.setEnabled(self.a_compile.isChecked())
        self.a_compile.toggled.connect(self.ground_auto.setEnabled)
        v.addWidget(self.ground_auto)
        v.addWidget(QPushButton("Save and compile them now", clicked=lambda: self.compile_ground()))
        lay.addWidget(self.ground_box)
        lay.addStretch(1)
        sc = QScrollArea(widgetResizable=True, frameShape=QScrollArea.NoFrame)
        sc.setWidget(w)
        sc.setMinimumWidth(365)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        d = self.dock = QDockWidget("Tools", self)
        d.setFeatures(QDockWidget.NoDockWidgetFeatures)
        d.setTitleBarWidget(QWidget())
        d.setWidget(sc)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        self.scroll = sc
        self.pos = QLabel()
        self.statusBar().addPermanentWidget(self.pos)
        # wyszukiwarka i skróty na końcu górnego paska
        items = [(f"{n}: {self.tips[k][1]}", f"{self.tips[k][2]} {WORDS.get(k, '')}", lambda k=k: self._select_tool(k))
                 for n, v in self.sections.items() for k in v]
        items += [("{0}, whole map: {1}".format(n, t.rstrip('…')), "osm minimap sky check", fn) for n, A in self.whole_map().items() for t, fn in A]
        self.search = Search([(t, words, lambda fn=fn: self._go(fn)) for t, words, fn in items])
        self.bar.addWidget(self.search)
        for t in ("Check map…", "Minimap…"):
            self.bar.addAction(self.a_whole[t])
        for i in range(1, 6):
            self._bind(f"Objects/{i}", "Objects: " + ("move", "rotate", "snap to grid", "snap to objects", "own pivot")[i - 1], f"Ctrl+{i}",
                       QShortcut(QKeySequence(), self, lambda i=i: self.ext[0].shortcut(i)))
        self._bind("Search", "Search for a tool", "Ctrl+F", QShortcut(QKeySequence(), self, lambda: (self.search.setFocus(), self.search.selectAll())))
        for n, v in self.sections.items():
            for k in v:
                self._bind(f"Tool/{k}", f"{n}: {self.tips[k][1]}", "", QShortcut(QKeySequence(), self, lambda k=k: self.lv and self._select_tool(k)), self.tool_btns[k])
        self._set_keys(self.cfg.get("keys"))

    # ---- keys ----
    def _bind(self, id, text, key, target, show=None):
        """target: an action or a shortcut that gets the key. show: a button that tells the key in its tooltip."""
        self.binds.append(keys.Bind(id, keys.APP, text, key))
        q = show or target
        self.bound[id] = [target, q, None]

    def _set_keys(self, saved):
        keys.restore(self.binds, saved)
        for b in self.binds:
            if b.id in self.bound:
                t, q, tip = self.bound[b.id]
                s = QKeySequence.fromString(b.key, QKeySequence.PortableText)
                t.setShortcut(s) if isinstance(t, QAction) else t.setKey(s)
                if hasattr(q, "setToolTip"):
                    if tip is None:                         # some are set after the action is made
                        tip = self.bound[b.id][2] = q.toolTip()
                    q.setToolTip(tip + (f" ({b.key})" if b.key else ""))
        self.view.keymap = keys.Map(self.binds)
        self.view._keys.clear()

    def _latin(self, key, mods) -> bool:
        """A shortcut pressed with a keyboard of another alphabet, when Qt did not recognise it."""
        n = keys.name(key, mods)
        b = next((b for b in self.binds if n and b.key == n and b.id in self.bound), None)
        if b:
            t = self.bound[b.id][0]
            t.trigger() if isinstance(t, QAction) else t.activated.emit()
        return b is not None

    def keyReleaseEvent(self, e):
        self.view.keyReleaseEvent(e)

    def key_of(self, id: str) -> str:
        return next((b.key for b in self.binds if b.id == id), "") or "no key"

    def edit_keys(self):
        d = KeysDialog(self, self.binds)
        if d.exec():
            self.cfg["keys"] = keys.changed(d.binds)
            self._set_keys(self.cfg["keys"])
            self._save_cfg()
            self.statusBar().showMessage("Keys saved")

    def _go(self, fn):
        """Polecenie z wyszukiwarki. Klawiatura wraca do widoku mapy."""
        self.view.setFocus()
        if self.lv:
            fn()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        short = self.width() < 1640                      # na wąskim ekranie przełączniki mają same ikony
        for a in self.toggles:
            self.bar.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly if short else Qt.ToolButtonTextBesideIcon)

    def _where_marked(self, *_):
        plants = self.tool in ("over", "under")
        self.where_box.mark(self.slope_on.isChecked() or self.height_on.isChecked() or plants and self.on_layer.currentIndex() > 0)

    def _load_mod(self):
        self._tex_cache: dict[str, np.ndarray] = {}
        self.crops = fields.load_crops(self.mod / "objects")
        tex = {}
        for k, c in self.crops.items():
            f = self.mod / c.texture
            try:
                tex[k] = dds.read(f)
            except (OSError, ValueError):
                pass
        self.view.set_crops(self.crops, tex)
        self.crop.set_crops(self.mod, self.crops)
        self.textures, self.details = {}, {}
        self._ground_files()
        self.ground_tex.setCurrentText("wheatfield")
        self.templates = roads.load_templates(self.mod / "objects")
        self.view._road_tex.clear()
        self.thumbs = Thumbs(self.mod, self.templates, self.suffix)
        self.road_type.set_thumbs(self.thumbs)
        self._fill_road_types()
        self._filling = True
        self.junc_type.clear()
        self.junc_type.addItem("same as the most important road", "")
        for k in sorted(self.templates):
            self.junc_type.addItem(self.templates[k].name, k)
        self.junc_type.set_thumbs(self.thumbs)
        self._filling = False
        self._looks.clear()
        self.meshes = growth.Meshes(self.mod / "objects")
        self.grass = grass.Grass(self.mod.parent.parent)
        self.plants = PlantThumbs(self)
        self.plants.ready.connect(self._plant_icons)
        self.view._trees = {}
        for e in self.ext:
            if hasattr(e, "load_library"):
                e.load_library()
        if not self.crops:
            self.statusBar().showMessage("No field clumps found. Choose the mod folder in the File menu.")

    def _ground_files(self, level_path: Path | None = None) -> None:
        """Ground textures of the mod, and those the map brings itself."""
        out = []
        for kind in ("Color", "Detail"):
            D = {}
            for root in (self.mod, *((level_path / "Editor", level_path) if level_path else ())):
                d = root / "common" / "Terrain" / "Textures" / kind
                for f in d.glob("*.dds") if d.is_dir() else ():
                    D = {k: v for k, v in D.items() if k.lower() != f.stem.lower()} if any(k.lower() == f.stem.lower() for k in D) else D
                    D[f.stem] = f
            out.append(dict(sorted(D.items(), key=lambda q: q[0].lower())))
        if out == [self.textures, self.details]:
            return
        self.textures, self.details = out
        self._tex_cache = {}
        self.ground_thumbs = ui_ground.GroundThumbs(self)
        self._filling = True
        for q, kind, names in ((self.tex, "color", self.textures), (self.ground_tex, "color", self.textures), (self.detail, "detail", self.details)):
            ui_ground.fill(q, kind, names)
            q.set_thumbs(self.ground_thumbs)
        self._filling = False

    def texture(self, name: str) -> np.ndarray | None:
        if name not in self.textures:
            return None
        if name not in self._tex_cache:
            try:
                self._tex_cache[name] = dds.read(self.textures[name])[..., :3]
            except (OSError, ValueError):
                return None
        return self._tex_cache[name]

    def _detail_image(self, name: str) -> np.ndarray:
        """Tekstura detalu 512 × 512; szara, gdy nie ma jej w modzie."""
        key = "detal/" + name.lower()
        if key not in self._tex_cache:
            f = next((v for k, v in self.details.items() if k.lower() == name.lower()), None)
            try:
                img = dds.read(f)[..., :3]
                self._tex_cache[key] = np.asarray(Image.fromarray(img).resize((512, 512), Image.BILINEAR))
            except (OSError, ValueError, TypeError):
                self._tex_cache[key] = np.full((512, 512, 3), 128, np.uint8)
        return self._tex_cache[key]

    def set_suffix(self, suffix: str):
        """Shows the textures the game takes with this custom texture suffix."""
        suffix = suffix.lower()
        if suffix != self.suffix:
            self.suffix = suffix
            self.view.set_suffix(suffix)
            self.view.drop_roads()
            self.thumbs.suffix, self.thumbs.done = suffix, {}
            self.road_type.redraw(), self.junc_type.redraw()

    def _road_images(self, name: str, shown: bool = True):
        t = self.templates.get(name)
        out = []
        for tex in t.tex if t else (None, None):
            try:
                out.append(dds.read(roads.texture_file(self.mod, tex, self.suffix if shown else "")))
            except (OSError, ValueError, TypeError):
                out.append(None)
        return (*out, t.blend if t else 1.0)

    def look(self, name: str) -> junctions.Look:
        """Czysty pasek i marginesy tekstury drogi, liczone raz."""
        if name not in self._looks:
            self._looks[name] = junctions.look(self._road_images(name, False)[0], self.templates[name])
        return self._looks[name]

    def _show_tex(self, name, label):
        t = self.texture(name)
        label.setPixmap(pixmap(t, 120) if t is not None else QPixmap())

    # ---- ustawienia narzędzi ----
    def _select_tool(self, k):
        old, new = self.owner.get(self.tool), self.owner.get(k)
        old_sec = next((n for n, v in self.sections.items() if self.tool in v), "")
        if old and old is not new:
            old.leave()
        self.tool, self.poly, self.ramp_a, self.road_pts, self.held = k, [], None, [], None
        self.road_pt = self.road_drag = None
        if old is None:
            self.view.gizmo = None
        if new is None:
            self.view.sky_clicks = k == "roadedit"                  # uchwyt punktu może być na tle nieba
        self.view.lines = []
        self.tool_btns[k].setChecked(True)
        self.pictures.release()
        self.view.brush_visible = self.brush_wanted()
        self._about(k)
        sec = next(n for n, v in self.sections.items() if k in v)
        if self.head.text() != sec:
            self.scroll.verticalScrollBar().setValue(0)
        self.last_tool[sec] = k
        self.sec_btns[sec].setChecked(True)
        self.head.setText(sec)
        for n, b in self.tool_boxes.items():
            b.setVisible(n == sec and len(self.sections[n]) > 1)
        for n, b in self.whole_boxes.items():
            b.setVisible(n == sec)
        self.ext[0].layer_box.setVisible(sec == "Objects")
        self.stack.setCurrentIndex({"layer": 1, "color": 2, "field": 3, "poly": 3, "road": 4, "roadedit": 4, "cut": 5,
                                    "trench": 5, "crater": 5, "junction": 6, "over": 7, "under": 7}.get(k, 0)
                                   if not new else self.stack.indexOf(new.page))
        paints = k in ("raise", "smooth", "flatten", "noise", "layer", "color")
        self.brush_box.layout().setRowVisible(self.strength, paints)
        self.shape.show_for(k)
        for q in (self.road_list, self.pt_box, self.b_fit, self.b_delroad):
            self.road_form.setRowVisible(q, k == "roadedit")
        self.field_form.setRowVisible(self.margin, k == "poly")
        self.trench_pts, self.junc_sel = [], None
        self.where_box.setVisible(k in ("layer", "over", "under"))
        for w in (self.on_layer, self.on_layer_label):
            w.setVisible(k in ("over", "under"))
        far = k in FAR
        for w in (self.far_on, self.far_all):
            w.setVisible(far if w is self.far_on else k == "layer")
        self._far_changed()
        self._where_marked()
        what = {"over": "trees", "under": "grass"}.get(k, "the detail")
        self.where_info.tell(f"Limits where {what} may appear. The brush skips places that do not meet every ticked condition, and the button "
                                f"above fills all places that meet them. With nothing ticked the brush paints everywhere.")
        self.everywhere.setToolTip(f"Puts {what} at once in every place on the map that meets the ticked conditions, without painting by hand.\n"
                                   + ("Replaces other sets there, but keeps off roads and fields if that is turned on. " if k in ("over", "under") else "") + "Ctrl+Z takes it back.")
        self.ground_box.setVisible(sec == "Ground")
        if old_sec == "Ground" != sec:
            QTimer.singleShot(0, lambda lv=self.lv: lv is self.lv and self.compile_ground_left())
        if k in self.dig_rows:
            for row in self.dig_rows.values():
                for w in row:
                    (self.dig_form if self.dig_form.indexOf(w) >= 0 else self.dig_form2).setRowVisible(w, w in self.dig_rows[k])
            self.dig_form.setRowVisible(self.dig_more, k != "cut")
            self._dig_info()
        self._show_growth()
        self.brush_box.setVisible(self.view.brush_visible)
        self._draw_roads()
        if new:
            new.select(k)
        self.view.update()

    def brush_wanted(self) -> bool:
        """Whether the tool in use shows the circle of a brush."""
        own = self.owner.get(self.tool)
        return self.tool in own.BRUSH if own else self.tool not in ("poly", "road", "roadedit", "trench", "junction")

    def shape_changed(self):
        """Hardness is only for the round brush."""
        if self.shape is not None:
            k = self.tool
            self.brush_box.layout().setRowVisible(self.hard, k == "ramp" or k in SHAPED and self.shape.shape() is None)

    def _brush(self, *_):
        self.view.brush_radius, self.view.brush_hard = self.radius.value(), self.hard.value() / 100
        self.view.update()

    def retheme(self):
        """Icons and colours for the light or the dark theme, also when Windows changes it while the program runs."""
        QApplication.instance().setStyleSheet(style())
        for b in (*self.findChildren(QAction), *self.findChildren(QToolButton), *self.findChildren(QPushButton)):
            if b.property("pic"):
                b.setIcon(icon(b.property("pic")))
        for f in self.findChildren(Fold):
            if getattr(f, "marked", False):
                f.mark(True)
        self._star = None                                   # the colour of the save icon
        self._title()

    def _overlay(self, *_):
        """Colours of the detail layers over the ground."""
        self.view.layer_tint = self.overlay_strength.value() / 100 if self.a_overlay.isChecked() else 0.0
        self.overlay_strength.setEnabled(self.a_overlay.isChecked())
        self.view.update()

    def _overlay_kept(self):
        self.cfg["layer_overlay"] = self.overlay_strength.value()
        self._save_cfg()

    def layer_color(self):
        """Colour of the selected layer in the preview, kept for all maps."""
        i = self.layer_list.currentRow()
        if not self.lv or i < 0:
            return
        c = QColorDialog.getColor(QColor(*self.view.layer_colors[i].astype(int).tolist()), self, "Colour of the layer in the preview")
        if c.isValid():
            a = self.view.layer_colors.copy()
            a[i] = c.red(), c.green(), c.blue()
            self.view.set_layer_colors(a)
            self.cfg["layer_colors"] = a.astype(int).tolist()
            self._save_cfg()
            self._refresh_layers(i)
            self.a_overlay.setChecked(True)

    def _mode(self, i):
        self.view.mode = i
        self.view.update()

    def _layer_changed(self, i):
        if self.lv and 0 <= i < 6:
            l = self.lv.layers[i]
            self._filling = True
            self.detail.setCurrentIndex(self.detail.findText(l.detail_name, Qt.MatchFixedString))
            self.tex.setCurrentIndex(self.tex.findText(Path(l.color_texture.replace("\\", "/")).stem, Qt.MatchFixedString))
            self.sides.setChecked(l.plane_map > 0)
            for q, v in zip(self.side_size, l.side_tiling):
                q.setValue(self.lv.patch_m / max(v, .01))
                q.setEnabled(l.plane_map > 0)
            self.tiling.setValue(self.lv.patch_m / max(l.top_tiling, 1))
            self.material.setCurrentIndex(self.material.findText(l.material, Qt.MatchFixedString))
            self.low.setCurrentIndex(l.low_detail if l.low_detail in (1, 2) else 0)
            self._filling = False
            self.slot_name.setText(f"<b>Slot {i + 1}</b>, usually {ui_ground.ORDER[i]}")
            img = self._detail_image(l.detail_name)
            self.tex_view.setPixmap(ui_ground.together(img, self.texture(self.tex.currentText())))
            self.tex_view.setToolTip("This detail texture has a colour of its own, which tints the colour texture." if ui_ground.tinted(img) else "")

    def _slot_detail(self, name):
        if self._filling or not name:
            return
        if not self.slot_auto.isChecked() or not self.lv:
            self._layer_edit(detail=name)
            return
        a = ui_ground.advice(name)
        have = {n.lower(): n for n in self.textures}
        color = next((have[c] for c in a["colors"] if c in have), None)
        material = next((m for m in level.MATERIAL_NAMES if m.lower() == a["material"]), None)
        m = self.lv.patch_m
        self._layer_edit(name, max(m / max(round(m / a["metres"]), 1), .5), material, a["low"], color, (m / 8, m / 16) if a["low"] == 2 else False)
        self.statusBar().showMessage(f"Slot {self.layer_list.currentRow() + 1} is now {name}" + (f" with the colour {color}" if color else "") + ", on the whole map")

    def _layer_edit(self, detail=None, tiling=None, material=None, low=None, color=None, sides=None):
        i = self.layer_list.currentRow()
        if self._filling or not self.lv or not 0 <= i < 6:
            return
        if tiling:
            tiling = max(round(self.lv.patch_m / tiling), 1)
            if tiling == self.lv.layers[i].top_tiling and not detail:
                return
        if sides is True:
            sides = tuple(self.lv.patch_m / q.value() for q in self.side_size) if self.sides.isChecked() else False
        self.lv.set_layer(i, detail, material, tiling, low, color, sides)
        self._refresh_layers(i)
        self._title()

    def _refresh_layers(self, row=1):
        lv = self.lv
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        self.road_layer.clear(), self.dig_layer.clear(), self.on_layer.clear()
        self.on_layer.addItem("any")
        for i, l in enumerate(lv.layers):
            img = np.asarray(Image.fromarray(self._detail_image(l.detail_name)).resize((60, 60)).convert("RGB")).copy()
            t = self.texture(next((n for n in self.textures if n.lower() == Path(l.color_texture.replace("\\", "/")).stem.lower()), ""))
            t = np.asarray(Image.fromarray(t).resize((60, 60)).convert("RGB")).copy() if t is not None else np.full((60, 60, 3), 90, np.uint8)
            img = np.concatenate([np.tile(self.view.layer_colors[i].astype(np.uint8), (60, 14, 1)), img, t], 1)
            text = f"{re.sub('(?i)^detail_', '', l.detail_name)}  ({l.material})"
            self.layer_list.addItem(QListWidgetItem(QIcon(pixmap(img, 64)), f"{i + 1}  {text}"))
            self.road_layer.addItem(text), self.dig_layer.addItem(text), self.on_layer.addItem(text)
        self.layer_list.blockSignals(False)
        fit(self.layer_list, 6, 6)
        self.layer_list.setCurrentRow(row)
        self._layer_changed(row)
        self.view.set_details([self._detail_image(l.detail_name) for l in lv.layers],
                              [l.top_tiling for l in lv.layers],
                              [(*l.side_tiling, float(l.plane_map > 0)) for l in lv.layers])
        self.view.low_types = [l.low_detail for l in lv.layers]
        self._road_layer_default()
        mats = [l.material.lower() for l in lv.layers]
        self.dig_layer.setCurrentIndex(next((mats.index(m) for m in ("dirt", "mud", "sand") if m in mats), 2))

    def _around_toggled(self, on: bool) -> None:
        self.view.around_on = on
        self.view._shade_new += 1
        self.cfg["around"] = on
        self._save_cfg()
        self._far_changed()

    def _far_changed(self, *_):
        ok = self.lv is not None and around.side(self.lv) > 0
        self.far_on.setEnabled(ok), self.far_all.setEnabled(ok)
        self.view.far = ok and self.view.around_on and self.tool in FAR and self.far_on.isChecked()
        self.view.far_least = around.least(self.lv) if self.view.far and self.tool not in ("layer", "color") else 0.0
        if self.sender() is self.far_on:
            self.cfg["beyond_edge"] = self.far_on.isChecked()
            self._save_cfg()
        self.view.update()

    def _far_mask(self):
        """The same conditions as _mask(), measured on the coarser grid outside the map."""
        s = tuple(v.value() for v in self.slope) if self.slope_on.isChecked() else None
        h = tuple(v.value() for v in self.hband) if self.height_on.isChecked() else None
        return edit.terrain_mask(self.lv, s, h, lambda x, z: around.ground_at(self.lv, x, z), around.step(self.lv)) if s or h else None

    def _far_stroke(self, fn, text):
        """A command for the whole surroundings, with undo."""
        if not self.lv:
            return
        if not around.side(self.lv):
            self.statusBar().showMessage("This map has no surroundings")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        st = edit.Stroke(self.lv)
        r = fn(st)
        QApplication.restoreOverrideCursor()
        if st.before:
            self.history.push(st)
            for name in {k[0] for k in st.before}:
                n = getattr(self.lv, name).shape[0]
                self.view.invalidate(name, 0, n, 0, n)
        self._title()
        self.statusBar().showMessage(text.format(r))

    def paint_far(self):
        self._far_stroke(lambda st: around.paint_everywhere(st, self._far_mask(), *self._paint_with()), "Painted {0}% of the surroundings")

    def smooth_far(self):
        self._far_stroke(around.smooth, "Smoothed the surroundings")

    def join_far(self):
        if self.lv:
            self._far_stroke(lambda st: around.follow_edges(st, self.lv.world / 4), "The surroundings now meet the edges of the map")

    def low_detail(self):
        if self.lv:
            LowDetailDialog(self).exec()

    def _mask(self):
        s = tuple(v.value() for v in self.slope) if self.slope_on.isChecked() else None
        h = tuple(v.value() for v in self.hband) if self.height_on.isChecked() else None
        m = edit.terrain_mask(self.lv, s, h) if s or h else None
        i = self.on_layer.currentIndex() - 1
        if self.tool in ("over", "under") and i >= 0:
            q = growth.layer_mask(self.lv, i)
            return (lambda X, Z: m(X, Z) * q(X, Z)) if m else q
        return m

    def paint_all(self):
        if not self.lv:
            return
        mask = self._mask()
        if self.tool in ("over", "under"):
            self._fill_growth(mask)
            return
        if mask is None:
            self.statusBar().showMessage("Tick slope or height to set where to paint")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        st = edit.Stroke(self.lv)
        done = edit.paint_everywhere(st, mask, 1.0, *self._paint_with())
        QApplication.restoreOverrideCursor()
        if st.before:
            self.history.push(st)
            c = self.lv.color.shape[0]
            self._inv("weights", (0, c, 0, c)), self._inv("color", (0, c, 0, c))
        self._title()
        self.statusBar().showMessage("Painted {0}% of the map".format(done))

    def _paint_with(self):
        """Czym maluje „Maluj detalem”: (warstwa, tekstura koloru, jednolity kolor)."""
        what, flat = self.paint_what.currentIndex(), self.color_from.currentIndex() == 1
        return (self.layer_list.currentRow() if what != 2 else None, self.texture(self.tex.currentText()) if what != 1 and not flat else None,
                self.tint if what != 1 and flat else None)

    def _color_rows(self, *_):
        on, flat = self.paint_what.currentIndex() != 1, self.color_from.currentIndex() == 1
        for q, show in ((self.color_from, on), (self.palettes[0], on and flat)):
            self.layer_form.setRowVisible(q, show)

    def _color_from_kept(self, i):
        self.cfg["palette_colour"] = i == 1
        self._save_cfg()

    def _set_tint(self, rgb):
        self.tint = tuple(int(v) for v in rgb)
        for p in self.palettes:
            p.mark()

    def _title(self):
        star = "*" if self.dirty else ""
        self.setWindowTitle(f"{self.lv.name}{star} – {NAME}" if self.lv else NAME)
        on = self.lv is not None
        for a in self.map_only:
            a.setEnabled(on)
        self.rail.setVisible(on), self.dock.setVisible(on), self.search.setEnabled(on)
        self.a_undo.setEnabled(bool(self.history.undo_stack)), self.a_redo.setEnabled(bool(self.history.redo_stack))
        if bool(star) != getattr(self, "_star", None):       # niezapisane zmiany widać też na pasku
            self._star = bool(star)
            self.a_save.setIcon(icon("zapisz", amber() if star else ""))
        self.start.setVisible(not on)

    @property
    def dirty(self) -> bool:
        return self.lv is not None and (self.road_lag or self.field_lag or self.lv.modified or self.fields_dirty or self.roads_dirty or self.junc_dirty
                                        or any(e.dirty for e in self.ext))

    @property
    def roads_dirty(self) -> bool:
        return {r.name: r for r in self.roads} != self.road_disk

    @property
    def junc_dirty(self) -> bool:
        return set(self.junctions) != set(self.junc_disk)

    # ---- mapy ----
    def _run(self, text, fn, ok):
        dlg = QProgressDialog(text, None, 0, 0, self)
        dlg.setWindowTitle("Working")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()
        w = self.worker = Worker(fn, self)
        w.progress.connect(dlg.setLabelText)
        w.done.connect(lambda r: (dlg.close(), ok(r)))
        w.failed.connect(lambda m: (dlg.close(), QMessageBox.critical(self, "Something went wrong", m)))
        w.start()

    def _confirm_leave(self) -> bool:
        ok = self._ask_to_save()
        if ok:
            self.compile_ground_left()
        return ok

    def _ask_to_save(self) -> bool:
        if not self.dirty:
            return True
        b = QMessageBox(QMessageBox.Question, "Unsaved changes", "Save changes to map {0}?".format(self.lv.name),
                        parent=self)
        s = b.addButton("Save", QMessageBox.AcceptRole)
        n = b.addButton("Don’t save", QMessageBox.DestructiveRole)
        b.addButton("Cancel", QMessageBox.RejectRole)
        b.exec()
        return self.save() if b.clickedButton() is s else b.clickedButton() is n

    def new_map(self, from_file):
        if not self._confirm_leave():
            return
        dlg = LocationDialog(self, Path(self.cfg.get("levels", self.mod / "levels")), from_file)
        if dlg.exec():
            then = dlg.osm.isChecked() and not from_file
            self._run("Creating map…", dlg.job(), lambda res: (self._created(res), then and self.import_osm(True)))

    def new_blank(self):
        if self._confirm_leave():
            dlg = BlankDialog(self, Path(self.cfg.get("levels", self.mod / "levels")))
            if dlg.exec():
                self._run("Creating map…", dlg.job(), self._created)

    def _created(self, res):
        lv, note = res
        self.set_level(lv, True)
        self.statusBar().showMessage("Done: {0}. Save the map (Ctrl+S) to create the files.".format(note))

    def open_dialog(self):
        if not self._confirm_leave():
            return
        p = QFileDialog.getExistingDirectory(self, "Map folder", str(self.cfg.get("last", self.mod / "levels")))
        if p:
            self.open_level(Path(p))

    def recent(self) -> list[Path]:
        R = self.cfg.get("recent") or [self.cfg[k] for k in ("last",) if k in self.cfg]
        return [p for p in map(Path, R) if p.exists()][:6]

    def _remember(self, path: Path):
        self.cfg["last"] = str(path)
        self.cfg["recent"] = [str(path)] + [str(p) for p in self.recent() if p != Path(path)][:5]
        self._save_cfg()

    def _fill_recent(self):
        self.m_recent.clear()
        for p in self.recent():
            self.m_recent.addAction(p.name).triggered.connect(lambda _=0, p=p: self.open_recent(p))
        self.m_recent.setToolTipsVisible(True)
        if self.m_recent.isEmpty():
            self.m_recent.addAction("Nothing yet").setEnabled(False)

    def open_recent(self, path: Path):
        if self._confirm_leave():
            self.open_level(path)

    def open_level(self, path: Path):
        def ok(lv):
            self.set_level(lv, False)
            self._remember(path)
            if lv.warnings:
                QMessageBox.information(self, "Notes about the map", "\n".join(lv.warnings))
        self._run("Loading {0}…".format(path.name), lambda pr: level.load(path), ok)

    def _save_cfg(self):
        SETTINGS.write_text(json.dumps(self.cfg, indent=1, ensure_ascii=False), "utf-8")

    def choose_mod(self):
        p = QFileDialog.getExistingDirectory(self, "Mod folder (e.g. mods/pr_repo)", str(self.mod))
        if p:
            self.mod = Path(p)
            self.cfg["mod"] = p
            self._save_cfg()
            self._load_mod()
            self.start.fill()

    def set_level(self, lv, new):
        self.lv, self.new_level, self.history = lv, new, edit.History()
        self._ground_files(lv.path)
        self.pictures.set_level(lv, new, lv.photo)
        lv.photo = None
        self.poly, self.stroke = [], None
        self.fields = [] if new else fields.load_state(lv, self.crops)
        self.fields_dirty = self.road_lag = self.field_lag = False
        self.view.set_level(lv)
        self._refresh_layers()
        self.view.set_low(around.low_texture(lv, self.mod.parent.parent), around.tiling(lv))
        self._far_changed()
        self.roads = [] if new else roads.load_state(lv)
        self.growth = growth.load(lv)
        self.grass.set_level(lv)
        self.view.set_grass(self.grass.bind(lv, self.growth))
        self.plants.forget_level()
        self._shapes, self._block, self.junc_sel = {}, {}, None
        self.junctions = [] if new else junctions.load_state(lv)
        self._road_sync()
        if not new and junctions.hook_missing(lv):
            lv.warnings.append(("The junctions entry in Init.con is missing, BF2Editor may have removed it, or it is outside the part for the game. "
                                "Save the map here once more to put it right."))
            lv.dirty.add("junctions")
        if not new and junctions.outdated(lv):
            lv.warnings.append(("The junctions on this map have meshes from an older version of the editor, with wedges at "
                                "bends or sharp forks paved too far. Save the map to fix them."))
            lv.dirty.add("junctions")
        if not new and fields.hook_missing(lv):
            lv.warnings.append("BF2Editor removed the fields entry from Init.con. Save the map here once more to bring it back.")
            lv.dirty.add("fields_hook")
        if not new and fields.outdated(lv) and all(f.crop in self.crops for f in self.fields):
            lv.warnings.append(("The fields on this map were saved by an older version of the editor. In the game they are solid walls without "
                                "transparency. Save the map (Ctrl+S) with the game closed to fix them."))
            self.field_lag = True
        old = compiler.outdated(lv) if not new else {}
        if old:
            lv.warnings.append(("The game still has older versions of: {0}. They were saved without compiling, so in the game you would not "
                                "see your changes. Save the map (Ctrl+S) to compile them.").format(", ".join(compiler.NAMES[k] for k in old)))
        if not new and archives.missing(lv):
            lv.warnings.append(("The fields or moving objects of this map are not in the archives the game reads, so they would not show "
                                "up in the game. Save the map to fix that."))
            lv.dirty.add("archives")
        self.hband[0].setValue(float(lv.height.min())), self.hband[1].setValue(float(lv.height.max()))
        self._ribbons = {}
        self._fill_road_types()
        self._refresh_roads(0)
        self._refresh_fields()
        self._refresh_growth()
        self._trees()
        for e in self.ext:
            e.set_level(lv, new)
        self._title()
        self.statusBar().showMessage("{0}: {1:g} × {2:g} m, grid {3:g} m, heights {4:.1f}–{5:.1f} m".format(lv.name, lv.world, lv.world, lv.scale, lv.height.min(), lv.height.max()))

    def _legacy(self) -> int:
        return sum(1 for f in self.fields for k in f.clumps if k[0] <= -10**6)

    def shortcut(self):
        try:
            p = make_shortcut(Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)))
            self.statusBar().showMessage("The shortcut “{0}” is on the desktop.".format(p.stem))
        except (OSError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, "Create desktop shortcut", "Could not create the shortcut: {0}".format(e))

    def _restart(self):
        path = [str(self.lv.path)] if self.lv and Path(self.lv.path).exists() else []
        QProcess.startDetached(sys.executable, [str(ROOT / "main.py"), *path], str(ROOT))

    # ---- aktualizacje ----
    def _auto_updates(self, on: bool):
        self.cfg["updates"] = bool(on)
        self._save_cfg()

    def watch_updates(self):
        """Ciche sprawdzenie przy starcie. Brak internetu nie przeszkadza, a zamknięcie okna na nic nie czeka."""
        if not self.a_auto.isChecked():
            return
        got = []

        def ask():
            try:
                got.append(updates.check())
            except Exception:                           # bez sieci po prostu nie ma wiadomości
                got.append([])

        def look():
            if got:
                t.stop()
                self._news(got[0])
        t = QTimer(self, interval=500, timeout=look)
        threading.Thread(target=ask, daemon=True).start()
        t.start()

    def _news(self, new: list[dict]):
        self.news = new
        self.b_update.setVisible(bool(new))
        if new:
            self.b_update.setText("New version {0}".format(new[0]["version"]))
            self.menuBar().setCornerWidget(self.b_update)     # bez tego pasek nie robi miejsca na ukryty dotąd przycisk
            self.b_update.show()

    def check_updates(self):
        def ok(new):
            self._news(new)
            if new:
                self.offer_update(new)
            else:
                QMessageBox.information(self, "Update", "You have the latest version ({0}).".format(updates.current()))
        self._run("Checking for updates…", lambda say: updates.check(), ok)

    def offer_update(self, new: list[dict]):
        b = QMessageBox(QMessageBox.Question, "Update", "Version {0} is available. You have {1}.".format(new[0]["version"], updates.current()), parent=self)
        b.setTextFormat(Qt.PlainText)
        b.setInformativeText("\n".join("• " + str(t) for h in new for t in h.get("changes") or [])
                             + "\n\n" + "Maps, backups and settings stay. The program restarts by itself.")
        now = b.addButton("Update now", QMessageBox.AcceptRole)
        b.addButton("Later", QMessageBox.RejectRole)
        b.exec()
        if b.clickedButton() is now:
            self._run("Downloading the new version…", updates.prepare, self._install)

    def _install(self, new: Path):
        app = QApplication.instance()
        app.setQuitOnLastWindowClosed(False)            # po zamknięciu okna trzeba jeszcze podmienić pliki
        if not self.close():
            app.setQuitOnLastWindowClosed(True)
            self.statusBar().showMessage("Update cancelled. You can run it later.")
            return
        try:
            updates.apply(new)
        except OSError as e:
            QMessageBox.critical(None, "Update", "The files could not be replaced, so the previous version stays.\n\n{0}".format(e))
        self._restart()
        app.quit()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.wait()
        if not self._confirm_leave():
            e.ignore()
            return
        for x in self.ext:
            if hasattr(x, "stop"):
                x.stop()
        self.ext[4].ambient.stop()
        self._save_cfg()                                    # the flying speed, the brush and the like
        e.accept()

    # ---- malowanie ----
    def _hover(self, p):
        if p and self.lv and max(map(abs, p)) > self.lv.half:
            self.pos.setText("x {0:.1f}   z {1:.1f}   height {2:.2f} m   surroundings, {5}, grid {3:g} m   from afar: {4}".format(
                p[0], p[1], float(around.ground_at(self.lv, *p)), around.step(self.lv), around.LOW_NAMES[around.type_at(self.lv, *p)].split(" (")[0].lower(), around.tile_name(self.lv, *p)))
        elif p and self.lv:
            i = np.rint((np.array(p) + self.lv.half) / self.lv.scale).astype(int)
            self.pos.setText("x {0:.1f}   z {1:.1f}   height {2:.2f} m   {6}   vertex {3}, {4}   detail: {5}".format(
                p[0], p[1], float(self.lv.height_at(*p)), i[0], i[1], self._detail_at(*p), around.tile_name(self.lv, *p)))
            if self.poly:
                self._poly_lines(p)
            if self.trench_pts:
                self._trench_lines(p)
            if self.road_pts:
                self._draw_roads(self._snapped(*p))
            if self.tool == "roadedit" and self.view.gizmo and not self.road_drag:
                hot = self.road_giz.find(QPointF(self.view._last))
                if hot != self.road_giz.hot:
                    self.road_giz.hot = hot
                    self.view.update()
            if self.tool in self.owner:
                self.owner[self.tool].hover(p)

    def _px(self, x, z):
        n = self.lv.color.shape[0]
        return tuple(int(np.clip((v + self.lv.half) / self.lv.px, 0, n - 1)) for v in (z, x))

    def _detail_at(self, x, z) -> str:
        w = self.lv.weights[self._px(x, z)]
        i = int(w.argmax())
        return f"{re.sub('(?i)^detail_', '', self.lv.layers[i].detail_name)} {w[i] / 2.55:.0f}%"

    def _press(self, x, z, mods):
        if self.grab_clicks:
            if not np.isnan(x):
                self.grab_clicks.press(x, z)
            return
        self.invert = bool(mods & Qt.ControlModifier)
        if self.tool in self.owner:
            self.owner[self.tool].press(x, z, mods)
            return
        if self.tool == "road":
            if not self.templates:
                QMessageBox.warning(self, "No roads", "No road templates found. Choose the mod folder in the File menu.")
                return
            p = self._snapped(x, z)
            if not self.road_pts or np.hypot(p[0] - self.road_pts[-1][0], p[1] - self.road_pts[-1][1]) > 1:
                self.road_pts.append(p)
            self._draw_roads()
            return
        if self.tool == "roadedit":
            self._grab_road(x, z)
            return
        if self.tool == "junction":
            self._click_junction(x, z)
            return
        if self.tool == "trench":
            self.trench_pts.append((x, z))
            self._trench_lines()
            return
        if self.tool in ("over", "under") and not self.invert and self._mat() is None:
            self.statusBar().showMessage("First add a plant set or select one from the list")
            return
        if self.tool in ("layer", "color") and self.invert and max(abs(x), abs(z)) > self.lv.half:
            c, kinds = self.lv.sec_color[around.at(self.lv, x, z)], [l.low_detail for l in self.lv.layers]
            t = around.type_at(self.lv, x, z)
            if self.tool == "layer" and t in kinds and kinds[self.layer_list.currentRow()] != t:
                self.layer_list.setCurrentRow(kinds.index(t))
            if self.tool == "color" or self._paint_with()[2]:
                self._set_tint(c)
            return
        if self.tool == "layer" and self.invert:
            self.layer_list.setCurrentRow(int(self.lv.weights[self._px(x, z)].argmax()))
            if self._paint_with()[2]:
                self._set_tint(self.lv.color[self._px(x, z)])
            return
        if self.tool == "poly":
            self.poly.append((x, z))
            self._poly_lines(None)
            return
        if self.tool == "color" and self.invert:
            self._set_tint(self.lv.color[self._px(x, z)])
            return
        if self.tool == "field" and not self._need_field():
            return
        self.stroke = edit.Stroke(self.lv)
        self.target, self.ramp_a, self.last_dab = float(around.ground_at(self.lv, x, z)), (x, z), (x, z)
        if self.tool == "field":
            self.before = self._snapshot()
        if self.tool == "cut":
            self.base = self.lv.height.copy()
        if self.tool == "crater":
            c = digging.Crater(min(self.cr_min.value(), self.cr_max.value()), max(self.cr_min.value(), self.cr_max.value()),
                               self.cr_depth.value() / 100, self.cr_rim.value() / 100, self.cr_rough.value() / 100,
                               self.cr_scorch.value() / 100)
            self.craters = digging.CraterBrush(c, self.cr_gap.value() / 100, int(time.time() * 1000) % (1 << 31))
            self.crater_at = None
        self._dab_now(x, z)

    def _dab_now(self, x, z):
        """Narzędzia, które działają już od samego kliknięcia."""
        if self.tool in ("cut", "crater", "over", "under") or self.shape.stamps():
            self._dab(x, z, 1 / 60)
        if self.shape.stamps():
            self.shape.next()

    def _drag(self, x, z, dt):
        if self.grab_clicks:
            if not np.isnan(x):
                self.grab_clicks.drag(x, z)
            return
        if self.tool in self.owner:
            self.owner[self.tool].drag(x, z, dt)
            return
        if self.road_drag:
            self._drag_handle()
            return
        if self.held:
            if not np.isnan(x):
                self._move_point(x, z)
            return
        if self.stroke is None:
            return
        way = x - self.last_dab[0], z - self.last_dab[1]
        if self.shape.stamps():
            for p in self.shape.places(self.last_dab, (x, z), self.radius.value()):
                if self.shape.turning.currentData() == "along":
                    self.shape.next(way)
                self._dab(*p, dt)
                self.shape.next(way)
                self.last_dab = p
            return
        if self.shape.shape() and self.shape.turning.currentData() == "along" and np.hypot(*way) > self.radius.value() * .02:
            self.shape.next(way)
        if self.tool in ("layer", "color", "field", "cut", "over", "under"):          # szybki ruch myszy nie zostawia dziur
            a, b = np.array(self.last_dab), np.array([x, z])
            n = min(max(int(np.ceil(np.hypot(*(b - a)) / (self.radius.value() * 0.35))), 1), 60)
            for k in range(1, n + 1):
                self._dab(*map(float, a + (b - a) * k / n), dt)
        else:
            self._dab(x, z, dt)
        self.last_dab = x, z

    def _dab(self, x, z, dt):
        st = self.stroke
        r, s, h = self.radius.value(), self.strength.value() / 100, self.hard.value() / 100
        k = self.tool
        tip, one = self.shape.tip(), self.shape.stamps()
        far = self.view.far and around.reaches(self.lv, x, z, edit._reach(r, tip))
        if one:                                             # a whole imprint at once, not a part for every frame
            dt = {"smooth": 1 / 14, "flatten": 1 / 14, "layer": 1 / 20, "color": 1 / 12}.get(k, .25)
        if k in ("raise", "smooth", "flatten", "noise"):
            mode = "lower" if k == "raise" and self.invert else k
            power = s * {"raise": max(r * 0.6, 6), "smooth": 14, "flatten": 14, "noise": 12}[k]
            seed = int(time.time() * 20)
            self._inv("height", edit.sculpt(st, mode, x, z, r, power, h, self.target, dt, seed, tip))
            if far:
                self._inv("sec_height", around.sculpt(st, mode, x, z, r, power, h, self.target, dt, seed, tip))
        elif k == "cut":
            self._inv("height", digging.carve(st, self.base, x, z, r, self.cut_depth.value(), self.invert))
        elif k == "crater":
            if self.crater_at is None or np.hypot(x - self.crater_at[0], z - self.crater_at[1]) > max(r * 0.5, 1):
                self.crater_at = x, z
                old = len(self.craters.done)
                for a, b in self.craters.dab(st, x, z, r, *self._dig_ground()):
                    self._inv("height", a), self._inv("weights", b), self._inv("color", b)
                if self.dig_clear.isChecked():
                    self._cleared([q for cx, cz, cr in self.craters.done[old:] for q in
                                   growth.clear_line(st, [(cx - .1, cz), (cx + .1, cz)], cr * 1.2)])
        elif k in ("over", "under"):
            m = self._mat()
            self._inv(k, growth.paint(st, k, x, z, r, 0 if self.invert else m.id, h, self._mask(), self._blocked(k), tip))
            if k == "over":
                self._trees()
        elif k == "ramp":
            self.view.lines = [(self._drape([self.ramp_a, (x, z)]), (1, .8, .2, 1), False)]
        elif k == "layer":
            rect = edit.paint(st, x, z, r, min(s * dt * 20, 1), h, *self._paint_with(), mask=self._mask(), tip=tip)
            self._inv("weights", rect), self._inv("color", rect)
            if far:
                rect = around.paint(st, x, z, r, min(s * dt * 20, 1), h, *self._paint_with(), mask=self._far_mask(), tip=tip)
                self._inv("sec_low", rect), self._inv("sec_color", rect)
        elif k == "color":
            self._inv("color", edit.paint(st, x, z, r, min(s * dt * 12, 1), h, tint=self.tint, tip=tip))
            if far:
                self._inv("sec_color", around.paint(st, x, z, r, min(s * dt * 12, 1), h, tint=self.tint, tip=tip))
        elif k == "field":
            f = self._field()
            if fields.paint(f, self.crops[f.crop], x, z, r, self.invert, self.lv.half):
                self._clumps()
            if self.ground.isChecked() and not self.invert:
                rect = edit.paint(st, x, z, r, 1, 0.85, 2, self.texture(self.ground_tex.currentText()))
                self._inv("weights", rect), self._inv("color", rect)

    def _inv(self, name, rect):
        if rect:
            self.view.invalidate(name, *rect)

    def _release(self):
        if self.grab_clicks:
            self.grab_clicks.release()
            return
        if self.tool in self.owner:
            self.owner[self.tool].release()
            return
        if self.road_drag:
            before, self.road_drag = self.road_drag["before"], None
            self.road_giz.held, self.road_giz.text = None, ""
            self._road_push(before)
            return
        if self.held:
            before, self.held = self.held[2], None
            self._road_push(before)
            return
        st, self.stroke = self.stroke, None
        if st is None:
            return
        if self.tool == "ramp":
            self.view.lines = []
            if self.view.cursor3d:
                a, b, r, h = self.ramp_a, self.view.cursor3d, self.radius.value(), self.hard.value() / 100
                ends = [float(around.ground_at(self.lv, *p)) for p in (a, b)]
                self._inv("height", edit.ramp(st, a, b, r, h, ends))
                if self.view.far and any(around.reaches(self.lv, *p, r) for p in (a, b)):
                    self._inv("sec_height", around.ramp(st, a, b, r, h, ends))
        if self.tool == "field":
            st.extra = {"fields": (self.before, self._snapshot())}
            self.fields_dirty = True
            self._refresh_fields()
        if st.before or st.extra:
            self.history.push(st)
        self._title()

    def _undo(self, undo):
        if self.stroke or self.held or self.road_drag or not self.lv:
            return
        st = self.history.undo() if undo else self.history.redo()
        if st is None:
            return
        for name, *rect in st.apply(undo):
            if name in ("height", "color", "weights", "over", "under", "sec_height", "sec_color", "sec_low"):
                self.view.invalidate(name, *rect)
        if any(k[0] == "over" for k in st.before):
            self._trees()
        extra = st.extra or {}
        for e in self.ext:
            if e.KEY in extra:
                e.restore(extra[e.KEY][0 if undo else 1])
        if "fields" in extra:
            self.fields = [f.copy() for f in extra["fields"][0 if undo else 1]]
            self.fields_dirty = True
            self._refresh_fields()
        if "junctions" in extra:
            self.junctions, self.junc_sel = list(extra["junctions"][0 if undo else 1]), None
            self._draw_roads()
        if "roads" in extra:
            self.roads = list(extra["roads"][0 if undo else 1])
            self._refresh_roads()
        if "growth" in extra:
            kind, *states = extra["growth"]
            self.growth[kind].mats = [m.copy() for m in states[0 if undo else 1]]
            if "growth_head" in extra:
                self.growth[kind].head = extra["growth_head"][0 if undo else 1]
            self.lv.dirty.add(kind + "_def")
            self._refresh_growth()
            self._trees()
        self._title()

    # ---- drogi ----
    def _road_sync(self):
        """Zapamiętuje stan dróg i terenu zgodny z plikami."""
        self.road_disk = {r.name: r.copy() for r in self.roads}
        self.h_saved = highres.played(self.lv).height.copy()
        self._junction_shapes()
        self.junc_disk = {j: self._shapes[j][0] if j in self._shapes else None for j in self.junctions}

    def _road(self) -> roads.Road | None:
        i = self.road_list.currentRow()
        return self.roads[i] if 0 <= i < len(self.roads) else None

    def _tpl(self, r=None) -> roads.Template | None:
        return self.templates.get(r.template.lower() if r else self.road_type.currentData())

    def _fill_road_types(self):
        """Najpierw rodzaje użyte już na mapie, potem reszta alfabetycznie."""
        used = {}
        for r in self.roads:
            used[r.template.lower()] = used.get(r.template.lower(), 0) + 1
        cur, self._filling = self.road_type.currentData(), True
        self.road_type.clear()
        for k in sorted(self.templates, key=lambda k: (-used.get(k, 0), k)):
            t = self.templates[k]
            self.road_type.addItem(f"{t.name}  ·  {t.width:g} m" + ("  ·  used {0}×".format(used[k]) if k in used else ""), k)
        i = self.road_type.findData(cur or ("dirt_road_dry" if not used else None))
        self.road_type.setCurrentIndex(max(i, 0))
        self._filling = False
        self._show_road_type()

    def _show_road_type(self):
        t = self._tpl()
        self.road_view.clear()
        if t:
            self.road_view.setPixmap(self.thumbs.get(t.name.lower(), BIG).scaledToWidth(300, Qt.SmoothTransformation))
        self._road_layer_default()

    def _road_layer_default(self):
        """Podpowiada detal o takiej samej powierzchni jak droga."""
        t = self._tpl()
        if t and self.lv:
            self.road_layer.setCurrentIndex(self.layer_for(t))

    def layer_for(self, t: roads.Template) -> int:
        """Warstwa detalu o powierzchni takiej jak droga."""
        want = roads.surface_kind(t)
        fit = [(want.index(l.material.lower()), "field" in l.detail_name.lower(), i)
               for i, l in enumerate(self.lv.layers) if l.material.lower() in want]
        return min(fit)[2] if fit else 2

    def _road_type_changed(self, *_):
        if self._filling:
            return
        self._show_road_type()
        r, k = self._road(), self.road_type.currentData()
        if self.tool == "roadedit" and r and k and r.template.lower() != k:
            before = list(self.roads)
            self._replace_road(r, roads.replace(r, template=self.templates[k].name))
            self._road_push(before)

    def _road_params(self, *_):
        r = self._road()
        if self._filling or self.tool != "roadedit" or r is None:
            return
        before = list(self.roads)
        self._replace_road(r, roads.replace(r, prio=int(self.road_prio.value()),
                                            fade=(self.fade_a.value(), self.fade_b.value())))
        self._road_push(before)

    def _replace_road(self, old, new):
        self.roads[next(i for i, r in enumerate(self.roads) if r is old)] = new
        self._draw_roads()

    def _road_push(self, before, st=None, row=None, before_j=None):
        self._block.clear()
        if before != self.roads or (st and st.before) or before_j not in (None, self.junctions):
            st = st or edit.Stroke(self.lv)
            st.extra = {"roads": (before, list(self.roads))}
            if before_j is not None:
                st.extra["junctions"] = before_j, list(self.junctions)
            self.history.push(st)
        self._refresh_roads(row)
        self._title()

    def _refresh_roads(self, row=None):
        row = self.road_list.currentRow() if row is None else row
        self.road_list.blockSignals(True)
        self.road_list.clear()
        for r in self.roads:
            n = roads.curve(r.ctrl, 4)[1][-1] if r.usable else 0
            self.road_list.addItem(f"{r.name}  ·  {r.template}  ·  {n:.0f} m" + ("  ·  terrain not fitted" if r.raised else ""))
        self.road_list.setCurrentRow(min(max(row, 0), len(self.roads) - 1))
        self.road_list.blockSignals(False)
        fit(self.road_list, 3, 9)
        self._road_selected()

    def _road_selected(self, *_):
        r = self._road()
        if (r.name if r else None) != self._pt_road:        # a point belongs to the road it was chosen on
            self._pt_road, self.road_pt = r.name if r else None, None
        if r and self.tool == "roadedit":
            self._filling = True
            self.road_type.setCurrentIndex(self.road_type.findData(r.template.lower()))
            self.fade_a.setValue(r.fade[0]), self.fade_b.setValue(r.fade[1]), self.road_prio.setValue(r.prio)
            self._filling = False
            self._show_road_type()
        self._draw_roads()
        self._point_panel()

    def _goto_road(self, *_):
        r = self._road()
        if r and r.usable:
            P = np.array(r.pts)
            self.view.look_at(*map(float, (P.min(0) + P.max(0)) / 2), float(np.ptp(P, 0).max()) + 60)

    def _snapped(self, x, z, skip=None):
        return roads.snap(self.roads, x, z, 6.0, skip) if self.road_snap.isChecked() else (x, z)

    def _draw_roads(self, cursor=None):
        """Odświeża wstęgi dróg i punkty kontrolne w podglądzie."""
        if self.lv is None:
            return
        cur = self._road() if self.tool == "roadedit" else None
        todo, data = [(r, r is cur) for r in self.roads], {}
        pts = self.road_pts + ([cursor] if cursor else [])
        P = [p for i, p in enumerate(pts) if i == 0 or np.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 0.5]
        t = self._tpl()
        if len(P) > 1 and t:
            todo.append((roads.new_road(" new", t.name, P, prio=99), False))
        for r, sel in todo:
            t, key = self._tpl(r), (r.ctrl, r.template, r.fade)
            if r.raised:                                # wysokość zależy też od terenu między punktami
                C = np.asarray(r.ctrl)
                key += r.high, self.lv.height_at(C[:, 0], C[:, 1]).tobytes(), self.road_smooth.value()
            if t and r.usable:
                old = self._ribbons.get(r.name)
                if old is None or old[0] != key:
                    self._ribbons[r.name] = old = key, roads.preview(r, t, self.lv, self.road_smooth.value())
                data[r.name] = r.template.lower(), r.prio, old[1], sel
        for i, (j, sh) in enumerate(self._junction_shapes().items()):
            data[f"\0{i}"] = sh.t.name.lower(), sh.prio, self._shapes[j][2], j == self.junc_sel
        self.view.set_roads(data)
        if self.tool == "junction":
            ok = [j for j in self.junctions if self._shapes.get(j, (0, None))[1] is not None]
            at = lambda q: np.array([[j.x, float(self.lv.height_at(j.x, j.z)) + 0.3, j.z] for j in q]).reshape(-1, 3)
            self.view.lines = []
            self.view.marks = [(at(q), c, 11.0) for q, c in (
                (ok, (.3, .8, 1, 1)), ([j for j in self.junctions if j not in ok], (1, .25, .2, 1)),
                ([self.junc_sel] if self.junc_sel else [], (1, .8, .2, 1))) if q]
            self._junc_text()
        elif self.tool in ("road", "roadedit"):
            show = self.road_pts if self.tool == "road" else (list(cur.pts) if cur and cur.usable else [])
            at = lambda q: np.array([[x, float(self.lv.height_at(x, z)) + 0.3, z] for x, z in q]).reshape(-1, 3)
            top = self._points(cur) if cur and cur.usable else at(show)
            self.view.marks = [(top, (1, .8, .2, 1), 11.0)] if show else []
            self.view.lines = []
            if cur and cur.usable:
                c, s, k = roads._curve(cur.ctrl, 3)
                y = roads.grade(self.lv, cur, c, s, k, self.road_smooth.value()) if cur.raised else self.lv.height_at(c[:, 0], c[:, 1])
                self.view.lines = [(np.stack([c[:, 0], y + 0.3, c[:, 1]], 1), (1, .8, .2, 1), False)]
                self.view.lines += [(np.stack([a, b]), (.45, .85, 1, 1), False)          # od punktu do ziemi
                                    for a, b, h in zip(top, at(show), cur.high) if h is not None]
                if self.road_pt is not None and self.road_pt < len(top):
                    self.view.marks.append((top[self.road_pt:self.road_pt + 1], (.45, .85, 1, 1), 14.0))
            self._road_handles(cur)
        elif self.tool not in self.owner:
            self.view.marks = []
        self.view.update()

    def _finish_road(self):
        pts, self.road_pts = self.road_pts, []
        t = self._tpl()
        if len(pts) < 2 or t is None:
            self._draw_roads()
            self.statusBar().showMessage("A road needs at least 2 points")
            return
        r = roads.new_road(roads.unique_name(self.roads + list(self.road_disk.values())), t.name, pts,
                           prio=int(self.road_prio.value()), fade=(self.fade_a.value(), self.fade_b.value()))
        before, st = list(self.roads), edit.Stroke(self.lv)
        self.roads.append(r)
        now = self.road_now.isChecked()
        if now:
            self._shape_under(st, r, t, self.road_level.isChecked(), self.road_paint.isChecked())
        before_j = list(self.junctions)
        if self.road_junc.isChecked():
            self._add_junctions(st, r.name, now and self.road_level.isChecked())
        if now:
            self._clear_under(st, r, t)
        self._road_push(before, st, len(self.roads) - 1, before_j)
        warn = " The bend is tighter than the road is wide." if roads.tight_turn(r, t) else ""
        if not now:
            warn += " The ground is as it was. Edit road moves the points, Enter fits the terrain."
        self.statusBar().showMessage(f"{r.name}: {roads.curve(r.ctrl)[1][-1]:.0f} m, {t.name}.{warn}")

    def _clear_under(self, st, r, t):
        if self.road_clear.isChecked():
            self._cleared(growth.clear_line(st, roads.curve(r.ctrl, 2.0)[0], t.width / 2 + self.avoid_m.value()))

    def _shape_under(self, st, r, t, terrain, paint):
        if terrain:
            self._inv("height", roads.conform(st, r, t, self.shoulder.value(), self.road_smooth.value()))
        if paint:
            i = self.road_layer.currentIndex()
            band = t.width / 2 * (self.road_band.value() / 100 - 1)
            for q in roads.paint_under(st, r, t, i, self._layer_texture(i), band):
                self._inv("weights", q), self._inv("color", q)

    def _layer_texture(self, i):
        stem = Path(self.lv.layers[i].color_texture.replace("\\", "/")).stem.lower()
        return self.texture(next((n for n in self.textures if n.lower() == stem), ""))

    def import_osm(self, auto=False):
        if not self.lv:
            self.statusBar().showMessage("First open or create a map")
            return
        if not self.templates:
            QMessageBox.warning(self, "No roads", "No road templates found. Choose the mod folder in the File menu.")
            return
        dlg = OsmDialog(self, auto or self.lv.geo is not None)
        if not dlg.exec():
            return
        if (dlg.geo, dlg.fit.value()) != (self.lv.geo, self.lv.geo_fit):
            self.lv.geo, self.lv.geo_fit = dlg.geo, dlg.fit.value()
            self.lv.dirty.add("geo")
        before = list(self.roads)

        def ok(res):
            self.roads, st, n, js, bad = res
            before_j, self.junctions = list(self.junctions), js
            for name in {k[0] for k in st.before}:
                c = getattr(self.lv, name).shape[0]
                self._inv(name, (0, c, 0, c))
            self._select_tool("roadedit")
            self._fill_road_types()
            self._road_push(before, st, len(self.roads) - n, before_j)
            tight = " In {0} tight spots the junctions do not fit.".format(bad) if bad else ""
            self.statusBar().showMessage("Loaded {0} roads from OpenStreetMap, junctions: {1}.{2} Ctrl+Z undoes everything.".format(n, len(js), tight))
        self._run("Loading roads…", dlg.job(), ok)

    def road_terrain(self):
        r = self._road() if self.lv else None
        t = self._tpl(r) if r else None
        if t is None or not r.usable:
            self.statusBar().showMessage("First select a road from the list")
            return
        st, before = edit.Stroke(self.lv), list(self.roads)
        self._shape_under(st, r, t, True, self.road_paint.isChecked())
        self._clear_under(st, r, t)
        if r.raised:                                    # teren jest już na wysokości punktów, więc droga znów leży na nim
            self._replace_road(r, roads.replace(r, high=()))
        for j, sh in self._junction_shapes().items():
            if roads.nearest(r, j.x, j.z)[0] < t.width / 2 + 1:
                self._inv("height", junctions.level_ground(st, sh, self.shoulder.value()))
        self._road_push(before, st)
        self.statusBar().showMessage("Fitted the terrain to road {0}. Ctrl+Z undoes it.".format(r.name))

    # ---- punkty drogi ----
    def _points(self, r) -> np.ndarray:
        """Miejsca punktów drogi w przestrzeni."""
        P = np.asarray(r.pts, float)
        y = self.lv.height_at(P[:, 0], P[:, 1]) + 0.3
        for i, h in enumerate(r.high):
            if h is not None:
                y[i] = h
        return np.column_stack([P[:, 0], y, P[:, 1]])

    def _road_handles(self, r):
        """Uchwyty przy wybranym punkcie."""
        i = self.road_pt
        if self.tool != "roadedit" or r is None or not r.usable or i is None or i >= len(r.pts):
            self.road_pt = None
            if self.tool in ("road", "roadedit"):
                self.view.gizmo = None
            return
        if self.road_giz is None:
            self.road_giz = Gizmo(self.view)
            self.road_giz.always = True
        self.road_giz.pivot = self._points(r)[i]
        self.view.gizmo = self.road_giz

    def _point_panel(self):
        r, i = self._road(), self.road_pt
        on = r is not None and r.usable and i is not None and i < len(r.pts)
        for w in (self.pt_high, self.b_ground):
            w.setEnabled(on)
        self.b_delpt.setEnabled(on and len(r.pts) > 2)
        self.b_thin.setEnabled(r is not None and len(r.pts) > 2)
        self.b_slope.setEnabled(r is not None and r.usable)
        t = "Click a point of the road, then pull its arrows or type a height."
        if on:
            y = self._points(r)[i][1]
            d = y - float(self.lv.height_at(*r.pts[i]))
            up = r.high[i] is not None if r.high else False
            t = f"Point {i + 1} of {len(r.pts)}: " + (f"{abs(d):.2f} m {'above' if d >= 0 else 'below'} the ground." if up else "on the ground.")
            self.pt_high.blockSignals(True)
            self.pt_high.setValue(y if up else y - 0.3)
            self.pt_high.blockSignals(False)
        if r is not None and r.raised:
            t += " The terrain is not fitted yet: press Enter."
        self.pt_info.setText(t)

    def _point_height(self, h):
        r, i = self._road(), self.road_pt
        if r is None or i is None:
            return
        before = list(self.roads)
        self._replace_road(r, r.with_high(i, h))
        self._road_push(before)

    def road_slope(self):
        r = self._road() if self.lv else None
        if r is None or not r.usable:
            return
        s, y, before = None, self._points(r)[:, 1] - 0.3, list(self.roads)
        a, b = (h if h is not None else g for h, g in zip((r.high or [None] * len(y))[::len(y) - 1], y[[0, -1]]))
        _, s, at = roads._curve(r.ctrl, 1.0)
        self._replace_road(r, roads.replace(r, high=tuple(float(v) for v in np.interp(s[at], [0, s[-1]], [a, b]))))
        self._road_push(before)

    def _grab_handle(self) -> bool:
        """Kliknięcie w uchwyt albo w punkt wybranej drogi, liczone na ekranie, bo punkt może wisieć nad ziemią."""
        r, pos = self._road(), QPointF(self.view._last)
        if r is None or not r.usable:
            return False
        k = self.road_giz.find(pos) if self.view.gizmo else None
        if k is None:
            S, ok = self.view.screen(self._points(r))
            d = np.where(ok, np.hypot(S[:, 0] - pos.x(), S[:, 1] - pos.y()), 1e9)
            i = int(d.argmin())
            if d[i] > 11:
                return False
            self.road_pt = i
            self._draw_roads()
            self._point_panel()
            if not r.high or r.high[i] is None:
                self.held = [r, i, list(self.roads)]            # punkt na ziemi idzie za kursorem po terenie
                return True
            k = "xz"
        self.road_giz.grab(k, pos)
        self.road_drag = {"before": list(self.roads), "road": r, "k": k, "at": self.road_giz.pivot.copy()}
        self.view.update()
        return True

    def _drag_handle(self):
        g, m, i = self.road_giz, self.road_drag, self.road_pt
        r, p = m["road"], m["at"] + g.moved(QPointF(self.view._last))
        if m["k"] == "y":
            new = r.with_high(i, round(max(float(p[1]), 0.0), 3))
        else:
            q = self._snapped(float(p[0]), float(p[2]), r) if i in (0, len(r.pts) - 1) else (float(p[0]), float(p[2]))
            others = r.pts[:i] + r.pts[i + 1:]
            if min(np.hypot(q[0] - o[0], q[1] - o[1]) for o in others) < 1:
                return
            new = r.with_pts(r.pts[:i] + (q,) + r.pts[i + 1:])
        if new != r:
            self._replace_road(r, new)
            m["road"] = new
            self._point_panel()
            q = self._points(new)[i]
            d = q[1] - float(self.lv.height_at(q[0], q[2]))
            g.text = f"{q[1]:.1f} m, {d:+.1f} m from the ground" if m["k"] == "y" else f"x {q[0]:.1f}   z {q[2]:.1f}"
            self.view.update()

    def road_del_point(self):
        r, i = self._road() if self.lv else None, self.road_pt
        if r is None or i is None or len(r.pts) < 3:
            return
        before, self.road_pt = list(self.roads), None
        self._replace_road(r, roads.without(r, i))
        self._road_push(before)

    def road_thin(self):
        r = self._road() if self.lv else None
        if r is None or not r.usable:
            return
        before, self.road_pt, new = list(self.roads), None, roads.thin(r)
        n = len(r.pts) - len(new.pts)
        if n:
            self._replace_road(r, new)
            self._road_push(before)
        self.statusBar().showMessage(f"Points taken away: {n}, left: {len(new.pts)}. The road keeps its shape." if n else "This road needs all its points.")

    def del_road(self):
        r = self._road() if self.lv else None
        if r:
            before = list(self.roads)
            self.roads = [q for q in self.roads if q is not r]
            self._road_push(before)

    def _grab_road(self, x, z):
        if not self.invert and self._grab_handle() or np.isnan(x):
            return
        reach = max(float(np.linalg.norm(self.view.eye - [x, float(self.lv.height_at(x, z)), z])) * 0.018, 1.5)
        r, before = self._road(), list(self.roads)
        if r and r.usable:
            d = [np.hypot(p[0] - x, p[1] - z) for p in r.pts]
            i = int(np.argmin(d))
            if self.invert and d[i] <= reach:
                self.road_pt = i
                self.road_del_point()
                return
            dist, p, seg = roads.nearest(r, x, z)
            if self.invert:
                if dist <= reach + 5:
                    new = r.with_pts(r.pts[:seg + 1] + ((x, z),) + r.pts[seg + 1:], r.high and r.high[:seg + 1] + (None,) + r.high[seg + 1:])
                    self.road_pt = seg + 1
                    self._replace_road(r, new)
                    self.held = [new, seg + 1, before]
                return
        found = [(roads.nearest(q, x, z)[0], i) for i, q in enumerate(self.roads) if q.usable]
        d, i = min(found, default=(1e9, 0))
        t = self._tpl(self.roads[i]) if found else None
        self.road_pt = None
        if d <= max((t.width if t else 5) / 2, reach) and i != self.road_list.currentRow():
            self.road_list.setCurrentRow(i)
        else:
            self._draw_roads()
            self._point_panel()

    def _move_point(self, x, z):
        r, i, _ = self.held
        p = self._snapped(x, z, r) if i in (0, len(r.pts) - 1) else (x, z)
        others = r.pts[:i] + r.pts[i + 1:]
        if p != r.pts[i] and min(np.hypot(p[0] - q[0], p[1] - q[1]) for q in others) > 1:
            new = r.with_pts(r.pts[:i] + (p,) + r.pts[i + 1:])
            self._replace_road(r, new)
            self.held[0] = new

    # ---- skrzyżowania ----
    def _junction_shapes(self) -> dict:
        """Kształty skrzyżowań; liczy od nowa tylko te, wokół których zmieniły się drogi."""
        if not self.junctions:
            self._shapes = {}
            return {}
        net = junctions.Network(self.roads, self.templates)
        pos = np.array([(j.x, j.z) for j in self.junctions])
        out, cache = {}, {}
        for j in self.junctions:
            key, old = net.key(j, pos), self._shapes.get(j)
            if old is None or old[0] != key:
                try:
                    sh = junctions.build(j, net, pos, self.templates, self.look)
                    old = key, sh, junctions.preview(sh, self.look(sh.t.name.lower()).strip)
                except junctions.TooTight:
                    old = key, None, None
            cache[j] = old
            if old[1] is not None:
                out[j] = old[1]
        self._shapes = cache
        return out

    def _add_junctions(self, st, only=None, level=True) -> tuple[int, int]:
        """Dokłada brakujące skrzyżowania (wszędzie albo przy jednej drodze) i wyrównuje pod nimi teren."""
        new, bad = junctions.find(self.roads, self.templates, self.junc_radius.value(), self.junctions, only)
        self.junctions = self.junctions + new
        sh = self._junction_shapes()
        new = [j for j in new if j in sh]
        self.junctions = [j for j in self.junctions if j in sh or j in self.junc_disk]
        if level and self.junc_level.isChecked():
            for j in new:
                self._inv("height", junctions.level_ground(st, sh[j], self.shoulder.value()))
        return len(new), bad

    def all_junctions(self):
        if not self.lv or not self.roads:
            self.statusBar().showMessage("There are no roads on the map yet")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        before, st = list(self.junctions), edit.Stroke(self.lv)
        n, bad = self._add_junctions(st)
        QApplication.restoreOverrideCursor()
        self._junc_push(before, st)
        self.statusBar().showMessage("New junctions: {0}.".format(n) + (
            " In {0} places they do not fit because the roads are too close together.".format(bad) if bad else ""))

    def _junc_push(self, before, st=None):
        self._block.clear()
        if before != self.junctions or (st and st.before):
            st = st or edit.Stroke(self.lv)
            st.extra = {"junctions": (before, list(self.junctions))}
            self.history.push(st)
        self._draw_roads()
        self._title()

    def _set_junctions(self, js):
        if self.lv:
            before, self.junctions, self.junc_sel = list(self.junctions), js, None
            self._junc_push(before)

    def del_junction(self):
        if self.junc_sel:
            self._set_junctions([j for j in self.junctions if j != self.junc_sel])

    def _click_junction(self, x, z):
        near = min(self.junctions, key=lambda j: np.hypot(j.x - x, j.z - z), default=None)
        if near and np.hypot(near.x - x, near.z - z) < 12:
            self.junc_sel, self._filling = near, True
            self.junc_radius.setValue(near.radius)
            self.junc_type.setCurrentIndex(max(self.junc_type.findData(near.template), 0))
            self._filling = False
            self._draw_roads()
            return
        net = junctions.Network(self.roads, self.templates)
        spots = [p for p in net.nodes() if np.hypot(p[0] - x, p[1] - z) < 15]
        spots = [p for p in spots if len(net.arms(*p)) >= 3]
        if not spots:
            self.statusBar().showMessage("Fewer than three road arms meet here (a dirt road simply runs up to the asphalt)")
            return
        p = min(spots, key=lambda p: np.hypot(p[0] - x, p[1] - z))
        j = junctions.Junction(round(p[0], 2), round(p[1], 2), self.junc_radius.value(), self.junc_type.currentData() or "")
        before, st = list(self.junctions), edit.Stroke(self.lv)
        self.junctions = [k for k in self.junctions if np.hypot(k.x - j.x, k.z - j.z) >= 9] + [j]    # w tym miejscu może być tylko jedno
        sh = self._junction_shapes().get(j)
        if sh is None:
            self.junctions = before
            self.statusBar().showMessage("The junction does not fit here. Move the roads apart or change the angle.")
            self._draw_roads()
            return
        if self.junc_level.isChecked():
            self._inv("height", junctions.level_ground(st, sh, self.shoulder.value()))
        self.junc_sel = j
        self._junc_push(before, st)

    def _junc_params(self, *_):
        old = self.junc_sel
        if self._filling or old is None or self.tool != "junction":
            return
        new = junctions.Junction(old.x, old.z, self.junc_radius.value(), self.junc_type.currentData() or "")
        if new != old:
            before = list(self.junctions)
            self.junctions, self.junc_sel = [new if j == old else j for j in self.junctions], new
            self._junc_push(before)

    def _junc_text(self):
        bad = sum(self._shapes.get(j, (0, None))[1] is None for j in self.junctions)
        self.junc_info.setText("Junctions on the map: {0}.".format(len(self.junctions)) + (
            "\nRed points ({0}): the roads no longer meet here or there is too little room.".format(bad) if bad else "")
            + ("\nSelected: you can change its radius and surface." if self.junc_sel else ""))

    # ---- okopy i kratery ----
    def _dig_ground(self):
        i = self.dig_layer.currentIndex()
        return (i, self._layer_texture(i)) if self.dig_paint.isChecked() else (None, None)

    def _about(self, k: str) -> None:
        """The question mark by the name of the section explains the tool in use."""
        s = self.lv.scale if self.lv else 2.0
        more = {"cut": f"The slope takes one grid cell ({s:g} m). BF2 terrain cannot show a sharper edge.",
                "crater": f"Craters smaller than approx. {s:g} m in radius are only painted, because they do not fit in the {s:g} m grid.",
                "over": "Trees in the preview stand where they are compiled for the game.",
                "under": "Grass clumps are visible up close, from afar only the colour. They stand where the game puts them. "
                         "Holes between clumps? Lower Variation in “Edit plants…”: 0.5 spreads them evenly, 1 at random."}.get(k, "")
        t = self.tips[k][2] + (" Shift + wheel changes the brush size." if self.view.brush_visible else "")
        self.hint.tell(f"<b>{self.tips[k][1]}</b><br>" + bold_keys(t) + (f"<br><br>{more}" if more else ""))

    def _dig_info(self, *_):
        s = self.lv.scale if self.lv else 2.0
        w = max(self.tr_width.value(), s)
        self.dig_info.setText({
            "trench": "On a {0:g} m grid this trench is {1:g} m wide at the bottom and {2:g} m at the top. ".format(s, w, w + 2 * s)
                      + ("For narrow trenches use a 2 m grid or ready-made trench objects." if s > 2 else ""),
        }.get(self.tool, ""))
        self.dig_info.setVisible(self.tool == "trench")

    def _trench(self) -> digging.Trench:
        return digging.Trench(self.tr_pattern.currentData(), self.tr_width.value(), self.tr_depth.value(), self.tr_par.value(),
                              self.tr_sides.currentData(), self.tr_len.value(), self.tr_amp.value(), self.tr_ramp.value(),
                              self.tr_rough.value() / 100, self.tr_snap.isChecked())

    def _trench_lines(self, p=None):
        pts = self.trench_pts + ([p] if p else [])
        pts = [q for i, q in enumerate(pts) if i == 0 or np.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 0.5]
        self.view.lines = [(self._drape(digging.trench_path(pts, self._trench(), self.lv.scale).tolist()),
                            (1, .8, .2, 1), False)] if len(pts) > 1 else []
        self.view.update()

    def _finish_trench(self):
        pts, self.trench_pts, self.view.lines = self.trench_pts, [], []
        pts = [q for i, q in enumerate(pts) if i == 0 or np.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 0.5]
        self.view.update()
        if len(pts) < 2:
            self.statusBar().showMessage("A trench needs at least 2 points")
            return
        st = edit.Stroke(self.lv)
        rect, boxes = digging.trench(st, pts, self._trench(), *self._dig_ground(), int(time.time() * 1000) % (1 << 31))
        self._inv("height", rect)
        for q in boxes:
            self._inv("weights", q), self._inv("color", q)
        if self.dig_clear.isChecked():
            t = self._trench()
            self._cleared(growth.clear_line(st, digging.trench_path(pts, t, self.lv.scale), t.width / 2 + 2 * self.lv.scale))
        if st.before:
            self.history.push(st)
        self._title()
        self.statusBar().showMessage("Trench: {0:.0f} m".format(float(np.hypot(*np.diff(np.array(pts), axis=0).T).sum())))

    # ---- roślinność ----
    def _kind(self) -> str:
        return "under" if self.tool == "under" else "over"

    def _mat(self) -> growth.Mat | None:
        g, i = self.growth.get(self._kind()), self.mat_list.currentRow()
        return g.mats[i] if g and 0 <= i < len(g.mats) else None

    def _show_growth(self):
        """Kolorowa nakładka tylko przy narzędziach roślinności."""
        on = self.lv is not None and self.tool in ("over", "under")
        self.view.set_growth(getattr(self.lv, self.tool) if on else None)
        if on:
            self._refresh_growth()

    def _refresh_growth(self, row=None):
        if self._kind() == "under":
            self.view.grass_changed()
        g = self.growth.get(self._kind())
        if g is None:
            return
        row = self.mat_list.currentRow() if row is None else row
        self.view.palette = growth.COLORS.astype(np.float32) / 255
        self.mat_list.clear()
        for m in g.mats:
            what = list(dict.fromkeys(d.get("geometry") or d.get("Texture", "?") for _, d in m.types))
            self.mat_list.addItem(QListWidgetItem(f"{m.name}\n{', '.join(what)}"))
            self.mat_list.item(self.mat_list.count() - 1).setToolTip("Number {0}: ".format(m.id) + ", ".join(what))
        self.mat_list.setCurrentRow(min(max(row, 0), len(g.mats) - 1))
        self._plant_icons()
        fit(self.mat_list, 2, 6)
        self.even.setChecked(self.lv.even)
        under = self._kind() == "under"
        self.sway_form.setRowVisible(self.sway, under)
        self.sway_form.setRowVisible(self.sway_trees, not under)
        self.sway_info.tell("Each plant has its own sway too: Edit plants, column Sway. 0 there keeps it still." if under else
                               "In the game overgrowth stands still: its shader has no wind. Bushes and trees placed as objects do move. "
                               "The gusts are an experiment, a picture of what a new shader could do. Their direction and strength: Finish > Sky, sun, fog and water.")
        if under:
            self.sway.blockSignals(True)
            self.sway.setValue(grass.head(g, "SwayScale", 0.0))
            self.sway.blockSignals(False)

    def _even_changed(self, on):
        self.lv.even = on
        self.lv.dirty |= {k + "_def" for k in growth.FILES if self.growth[k].mats}
        self._trees()
        self.view.grass_changed()
        self._title()
        self.statusBar().showMessage("Even density: save the map to use it in the game" if on else "Density as BF2Editor makes it")

    def _plant_icons(self):
        g = self.growth.get(self._kind()) if self.lv else None
        for i, m in enumerate(g.mats if g else ()):
            if i < self.mat_list.count():
                self.mat_list.item(i).setIcon(self.plants.strip(plant_keys(self._kind(), m), QColor(*map(int, growth.COLORS[m.id & 15]))))
        self._plant_view()

    def _plant_view(self, *_):
        """Rośliny wybranego zestawu pod listą."""
        m = self._mat() if self.lv else None
        if m and m.types:
            px = self.plants.sheet(plant_keys(self._kind(), m), 312)
            self.plant_view.setPixmap(px)
            self.plant_view.setMinimumHeight(px.height())   # przy zawijaniu tekstu etykieta nie pilnuje wysokości obrazka
        else:
            self.plant_view.setMinimumHeight(0)
            self.plant_view.setText("This set is empty. Add plants with “Edit plants…”." if m else
                                    "This map has no plant sets yet. Add a ready-made one from another map.")

    def _cleared(self, kinds):
        if kinds:
            self.view.set_growth(self.view.growth)
        if "over" in kinds:
            self._trees()

    def _walk_toggled(self, on):
        if not on:
            self.view.stop_walk()
            self.statusBar().clearMessage()
        elif not self.view.soldier:
            if self.lv is None:
                self.a_walk.setChecked(False)
                return
            self.view.start_walk(self.ext[0].lib, self.meshes.file, self.meshes.anchor)
            self.statusBar().showMessage("You are walking as a soldier. Esc ends it" + (
                "" if self.ext[0].lib else ". The object library is still loading, so for now you walk through walls"))

    def _shade_toggled(self, on: bool) -> None:
        self.view.shadows_on = on
        if on and not self.ext[2].a_on.isChecked():
            self.ext[2].a_on.setChecked(True)            # the sun of the map, not the plain light of the editor
        self.view.update()
        if on:
            self.statusBar().showMessage("Shadows are only a preview. Those in the game are lightmaps: Finish > Lightmaps bakes them")

    def _dome_toggled(self, on: bool) -> None:
        self.view.sky_light = self.cfg["sky_light"] = on
        self._save_cfg()
        self.view.update()

    def show_lightmaps(self, on: bool) -> None:
        """Turns the view of lightmaps on or off without reading the files again."""
        self.a_baked.blockSignals(True)
        self.a_baked.setChecked(on)
        self.a_baked.blockSignals(False)
        self.view.baked_on, self.view._obj_dirty = on, True
        if on and not self.ext[2].a_on.isChecked():
            self.ext[2].a_on.setChecked(True)
        self.view.update()

    def _baked_toggled(self, on: bool) -> None:
        if not on or self.view._lights is not None or self.lv is None:
            self.show_lightmaps(on)
            return
        from . import bake
        lv = self.lv

        def ok(r):
            if lv is self.lv and r is not None:
                self.view.set_lights(r)
            self.show_lightmaps(lv is self.lv and r is not None)
            self.statusBar().showMessage("Lightmaps from the files of the map. They do not follow later changes" if r else "This map has no lightmaps yet. Finish > Lightmaps bakes them")
        self._run("Reading lightmaps…", lambda say: bake.read(lv.path), ok)

    def _trees_toggled(self, on):
        self.trees_on = on
        self._trees()

    def _trees(self):
        """Works out the trees in the background; while painting only the newest request counts."""
        ok = self.lv is not None and self.trees_on and self.growth
        self._grown = (self.lv, self.lv.over.copy(), copy.deepcopy(self.growth["over"])) if ok else None
        if not ok:
            self.view.set_trees({}, self.meshes.get)
        elif not self._growing:
            self._growing = True
            threading.Thread(target=self._grow, args=(*self._grown, self.meshes), daemon=True).start()

    def _grow(self, lv, over, g, meshes):
        try:
            out = self.forest.place(lv, g, meshes, over)
        except Exception as e:                          # a strange plant definition must not stop the program
            print("trees:", e)
            out = {}
        try:
            self.trees_ready.emit((lv, over, out))
        except (RuntimeError, TypeError):               # the window was closed meanwhile
            pass

    def _trees_done(self, r):
        lv, over, out = r
        self._growing, want = False, self._grown
        if want is None:
            return
        if want[0] is lv:
            self.view.set_trees(out, self.meshes.get)
        if want[1] is not over:                         # painted in the meantime
            self._growing = True
            threading.Thread(target=self._grow, args=(*want, self.meshes), daemon=True).start()

    def _blocked(self, kind):
        if not self.avoid.isChecked():
            return None
        if kind not in self._block:
            single = lambda f: f.crop in self.crops and self.crops[f.crop].single
            c = [np.column_stack([f.array()[:, :2], np.full(len(f.clumps), .8 * f.step(self.crops[f.crop]) if single(f) else 3.5)]) for f in self.fields if f.clumps]
            self._block[kind] = growth.road_block(
                self.lv, getattr(self.lv, kind), self.roads, self.templates, self.avoid_m.value(),
                [s.outline for s in self._junction_shapes().values()], np.concatenate(c) if c else ())
        return self._block[kind]

    def _fill_growth(self, mask):
        m = self._mat()
        if m is None or mask is None:
            self.statusBar().showMessage("Choose a plant set and tick a condition: detail, slope or height")
            return
        k, st = self._kind(), edit.Stroke(self.lv)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        n = growth.fill(st, k, m.id, mask, self._blocked(k))
        QApplication.restoreOverrideCursor()
        self._growth_push(st, k)
        self.statusBar().showMessage("{0}: {1:.1f}% of the map".format(m.name, 100 * n / getattr(self.lv, k).size))

    def _growth_push(self, st, kind):
        if st.before or st.extra:
            self.history.push(st)
        self._show_growth()
        if kind == "over":
            self._trees()
        self._title()

    def clear_growth(self):
        if self.lv:
            st, n, was = edit.Stroke(self.lv), {}, self.avoid.isChecked()
            self.avoid.setChecked(True)
            for k in ("over", "under"):
                n[k] = growth.clear(st, k, self._blocked(k))
            self.avoid.setChecked(was)
            self._growth_push(st, "over")
            self.statusBar().showMessage("Cleared grid points: overgrowth {0}, undergrowth {1}".format(n['over'], n['under']))

    def _change_plants(self, fn, row=None):
        """Zmiana definicji zestawów z cofaniem."""
        k, st = self._kind(), edit.Stroke(self.lv)
        g = self.growth[k]
        before = [m.copy() for m in g.mats]
        if fn(g, st) is False:
            return
        self.lv.dirty.add(k + "_def")
        st.extra = {"growth": (k, before, [m.copy() for m in g.mats])}
        self._refresh_growth(row)
        self._growth_push(st, k)

    def _sway_changed(self, v):
        """SwayScale of the map. The number of every plant is in the plant table."""
        g = self.growth.get("under") if self.lv else None
        if g is None or abs(grass.head(g, "SwayScale", 0.0) - v) < 1e-6:
            return
        st, was = edit.Stroke(self.lv), g.head
        grass.set_head(g, "SwayScale", f"{v:g}")
        M = [m.copy() for m in g.mats]
        st.extra = {"growth": ("under", M, M), "growth_head": (was, g.head)}
        self.lv.dirty.add("under_def")
        self._growth_push(st, "under")
        self.view.update()

    def ambient_failed(self, text):
        self.a_sound.setChecked(False)
        self.statusBar().showMessage(text)

    def add_plants(self):
        if not self.lv:
            return
        k = self._kind()
        d = LibraryDialog(self, k, growth.library(self.mod / "levels", k))
        if d.exec() and d.chosen():
            def fn(g, st):
                if growth.add(g, d.chosen()) is None:
                    QMessageBox.information(self, "No room", "A map can have at most 15 sets. Delete one.")
                    return False
            self._change_plants(fn, 99)

    def del_plants(self):
        m = self._mat() if self.lv else None
        if m:
            def fn(g, st):
                g.mats.remove(m)
                a = getattr(self.lv, self._kind())
                growth.clear(st, self._kind(), a == m.id)
            self._change_plants(fn)

    def edit_plants(self):
        m = self._mat() if self.lv else None
        if m:
            d = PlantsDialog(self, self._kind(), m, self.meshes.names() if self._kind() == "over" else [])
            if d.exec():
                def fn(g, st):
                    m.types = d.types()
                self._change_plants(fn)

    # ---- pola ----
    def _snapshot(self):
        return [f.copy() for f in self.fields]

    def _field(self):
        i = self.field_list.currentRow()
        return self.fields[i] if 0 <= i < len(self.fields) else None

    def _need_field(self) -> bool:
        if not self.crops:
            QMessageBox.warning(self, "No clumps", "No crops found. Choose the mod folder in the File menu.")
            return False
        if self._field() is None or (not self.crop.fits(self._field()) and not self.invert):
            self.add_field()
        return self._field() is not None

    def add_field(self):
        if self.lv is None or not self.crops:
            return
        self.fields.append(self.crop.new_field(fields.unique_name(self.lv.name, self.fields)))
        self._refresh_fields(len(self.fields) - 1)

    def _field_picked(self, *_):
        f = self._field()
        if f:
            self.crop.show_field(f)
        self._clumps()

    def _crop_changed(self):
        f = self._field()
        self.crop.b_apply.setEnabled(bool(f and f.clumps and f.crop in self.crops and self.crop.key() in self.crops and not self.crop.fits(f)
                                          and self.crops[self.crop.key()].single))
        self.crop.b_all.setVisible(any(f.clumps and f.crop in self.crops and not self.crops[f.crop].single and self.crop.like(f.crop, True) for f in self.fields))

    def _replant(self, todo: dict, said: str):
        """todo: number of a field -> the empty field to take its place."""
        st, before = edit.Stroke(self.lv), self._snapshot()
        for i, new in todo.items():
            fields.remake(new, self.crops[new.crop], self.fields[i], self.crops[self.fields[i].crop])
            self.fields[i] = new
        st.extra = {"fields": (before, self._snapshot())}
        self.history.push(st)
        self.fields_dirty = True
        self._refresh_fields()
        self._title()
        self.statusBar().showMessage(said + ". Ctrl+Z takes it back.")

    def restyle_field(self):
        f = self._field()
        if f and f.clumps:
            self._replant({self.field_list.currentRow(): self.crop.new_field(f.name)}, "The field was planted again")

    def all_single(self):
        todo = {i: fields.Field(f.name, k) for i, f in enumerate(self.fields)
                if f.clumps and f.crop in self.crops and not self.crops[f.crop].single and (k := self.crop.like(f.crop, True))}
        if todo:
            self._replant(todo, f"{len(todo)} fields changed from clumps to single plants")
            self._field_picked()

    def del_field(self):
        f = self._field()
        if f:
            st, before = edit.Stroke(self.lv), self._snapshot()
            self.fields.remove(f)
            st.extra = {"fields": (before, self._snapshot())}
            self.history.push(st)
            self.fields_dirty = True
            self._refresh_fields()
            self._title()

    def _refresh_fields(self, row=None):
        row = self.field_list.currentRow() if row is None else row
        self.field_list.blockSignals(True)
        self.field_list.clear()
        for f in self.fields:
            self.field_list.addItem("Field {0}  ·  {1}  ·  {2} {3}".format(f.name.rsplit('_', 1)[-1], nice(f.crop.replace('_clump', '')), len(f.clumps),
                                                                           "plants" if f.crop.endswith(fields.PLANT) else "clumps"))
            self.field_list.item(self.field_list.count() - 1).setToolTip(f.name)
        self.field_list.setCurrentRow(min(max(row, 0), len(self.fields) - 1))
        self.field_list.blockSignals(False)
        fit(self.field_list, 3, 9)
        self._clumps()

    def _clumps(self):
        cur, data = self._field(), {}
        for f in self.fields:
            a = f.array()
            data.setdefault(f.crop, []).append(np.concatenate([a, np.full((len(a), 1), float(f is cur), np.float32)], 1))
        self.view.set_clumps({k: np.concatenate(v) for k, v in data.items()} |
                             {k: np.zeros((0, 4), np.float32) for k in self.crops if k not in data})
        if cur and cur.clumps:
            c = self.crops[cur.crop]
            v = len(cur.clumps) * c.verts
            x, _, z = fields.pivot(self.lv, cur)
            t = ("{0} {6}, approx. {1:.2f} ha, {2:.0f} k vertices, {3:.1f} MB.\nCentre on vertex x {4:g}, z {5:g}.".format(
                len(cur.clumps), cur.area(c), v / 1000, v * 72 / 1e6, x, z, "plants" if c.single else "clumps"))
            if v > 300_000:
                t += "\nLarge field: split it" + (" or make the spacing bigger." if c.single else " or change it to single plants.")
            self.field_info.setText(t)
        else:
            self.field_info.setText("Choose a crop, then paint or outline a field.")
        self._crop_changed()

    def _goto_field(self, *_):
        f = self._field()
        if f and f.clumps:
            x, _, z = fields.pivot(self.lv, f)
            self.view.look_at(x, z, float(np.ptp(f.array()[:, :2], 0).max()) + 60)

    def _drape(self, pts, loop=False):
        P = np.array(list(pts) + ([pts[0]] if loop else []), float)
        out = []
        for a, b in zip(P[:-1], P[1:]):
            k = max(int(np.hypot(*(b - a)) / 4), 1)
            out.append(a + (b - a) * (np.arange(k) / k)[:, None])
        q = np.concatenate(out + [P[-1:]])
        return np.stack([q[:, 0], around.ground_at(self.lv, q[:, 0], q[:, 1]) + 0.5, q[:, 1]], 1)

    def _poly_lines(self, p):
        pts = self.poly + ([p] if p else [])
        self.view.lines = [(self._drape(pts, len(pts) > 2), (1, .8, .2, 1), False)] if len(pts) > 1 else []
        self.view.update()

    def _finish_poly(self):
        pts, self.poly = self.poly, []
        self.view.lines = []
        P = [p for i, p in enumerate(pts) if i == 0 or np.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 0.5]
        self.view.update()
        if len(P) < 3:
            self.statusBar().showMessage("A field outline needs at least 3 corners")
            return
        self.invert, before = False, self._snapshot()
        if self._field() is None or self._field().clumps:
            self.add_field()                       # każdy obrys to osobne pole
        elif not self._need_field():
            return
        f = self._field()
        if f is None:
            return
        n = fields.fill_polygon(f, self.crops[f.crop], P, self.margin.value(), self.lv.half)
        st = edit.Stroke(self.lv)
        if self.ground.isChecked():
            r = edit.polygon_alpha(self.lv, P, 1.5)
            if r:
                edit.apply_alpha(st, *r, 2, self.texture(self.ground_tex.currentText()))
                self._inv("color", r[:4]), self._inv("weights", r[:4])
        st.extra = {"fields": (before, self._snapshot())}
        self.history.push(st)
        self.fields_dirty = True
        self._refresh_fields()
        self._title()
        self.statusBar().showMessage("{0}: {1} {2}. Saving will merge them into one object.".format(f.name, n, "plants" if self.crops[f.crop].single else "clumps"))

    def export_fields(self):
        if self.lv and any(f.clumps for f in self.fields):
            self.fields_dirty = True
            self.save()

    def keyPressEvent(self, e):
        if self.view.fly_key(e):                            # nothing else has the keyboard
            return
        q = keys.pressed(e)
        if q != e.key() and self._latin(q, e.modifiers()):
            return
        k = self.view.keymap(q)
        if k != e.key():                                    # the tools know only the default keys
            e = QKeyEvent(e.type(), int(k), e.modifiers(), e.text(), e.isAutoRepeat(), e.count())
        done = e.key() in (Qt.Key_Return, Qt.Key_Enter)
        if self.grab_clicks and e.key() == Qt.Key_Escape:
            self.pictures.release()
            return
        if self.tool in self.owner and self.lv:
            if not self.owner[self.tool].key(e):
                super().keyPressEvent(e)
            return
        if self.tool == "poly" and done:
            self._finish_poly()
        elif self.tool == "trench" and done:
            self._finish_trench()
        elif self.tool == "trench" and e.key() == Qt.Key_Backspace:
            self.trench_pts = self.trench_pts[:-1]
            self._trench_lines()
        elif self.tool == "junction" and e.key() == Qt.Key_Delete:
            self.del_junction()
        elif self.tool == "road" and done:
            self._finish_road()
        elif self.tool == "road" and e.key() == Qt.Key_Backspace:
            self.road_pts = self.road_pts[:-1]
            self._draw_roads(self.view.cursor3d if self.road_pts else None)
        elif self.tool == "roadedit" and done:
            self.road_terrain()
        elif self.tool == "roadedit" and e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self.road_pt is not None:
                self.road_del_point()
            elif e.key() == Qt.Key_Delete:
                self.del_road()
        elif self.tool in ("road", "roadedit") and e.key() == Qt.Key_Escape:
            self.road_pts, self.road_pt = [], None
            self._draw_roads()
            self._point_panel()
        elif e.key() == Qt.Key_Escape:
            self.poly, self.trench_pts = [], []
            self.view.lines = []
            self.view.update()
        else:
            super().keyPressEvent(e)

    # ---- operacje na całej mapie ----
    def _whole_height(self, fn):
        st = edit.Stroke(self.lv)
        st.touch("height", 0, self.lv.n, 0, self.lv.n)
        fn(st)
        self.lv.dirty.add("height")
        self.history.push(st)
        self.view.invalidate("height", 0, self.lv.n, 0, self.lv.n)
        self._title()

    def smooth_all(self):
        if self.lv:
            r = self.lv.world * 2
            self._whole_height(lambda st: edit.sculpt(st, "smooth", 0, 0, r, 1, 0.95, dt=1))

    def resolution(self):
        if self.lv:
            GridDialog(self).exec()

    def heights(self):
        if not self.lv:
            return
        d = HeightDialog(self, self.lv)
        if not d.exec():
            return
        sea = d.sea.value() if d.sea_on.isChecked() else -10000.0
        if sea != self.lv.sea_level:
            self.lv.sea_level = sea
            self.lv.dirty.add("sea")
        lo, hi = float(self.lv.height.min()), float(self.lv.height.max())
        if abs(d.lo.value() - lo) > 0.05 or abs(d.hi.value() - hi) > 0.05:
            try:
                self.lv.remap_heights(d.lo.value(), d.hi.value())
            except ValueError as e:
                QMessageBox.warning(self, "Height range", str(e))
                return
            self.history = edit.History()          # otoczenie też się zmienia, więc cofanie zaczyna się od nowa
            self.view.invalidate_all()
        self.view.update()
        self._title()

    def import_image(self):
        if not self.lv:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Image (north at the top)", "", "Images (*.png *.jpg *.tif *.bmp)")
        if not p:
            return
        Image.MAX_IMAGE_PIXELS = 20000 * 20000
        c = self.lv.color.shape[0]
        img = np.asarray(Image.open(p).convert("RGB").resize((c, c), Image.LANCZOS))[::-1]
        st = edit.Stroke(self.lv)
        st.touch("color", 0, c, 0, c)
        self.lv.color[:] = img
        self.lv.mark_px("color", 0, c, 0, c)
        self.history.push(st)
        self.view.invalidate("color", 0, c, 0, c)
        self._title()

    def import_far_image(self):
        if not self.lv:
            return
        if not around.side(self.lv):
            self.statusBar().showMessage("This map has no surroundings")
            return
        p, _ = QFileDialog.getOpenFileName(self, "Image or texture for the surroundings", "", "Images (*.png *.jpg *.jpeg *.tif *.bmp *.dds *.tga)")
        if not p:
            return
        Image.MAX_IMAGE_PIXELS = 20000 * 20000
        try:
            img = np.asarray(Image.open(p).convert("RGB"))[::-1]
        except Exception as e:                                  # PIL raises many kinds of errors for damaged files
            QMessageBox.warning(self, "This image cannot be read", f"{Path(p).name}\n{e}")
            return
        from .ui_around import FarImageDialog
        d = FarImageDialog(self, img, Path(p).name)
        if d.exec():
            self._far_stroke(d.apply, "The surroundings have the colours of the image")

    def help(self):
        QMessageBox.information(self, "Controls", (
            ("Every key below except Esc, Enter, Backspace, Delete and copying can be changed in Help > Change keys. These are the default ones.\n\n"
             "The sections on the left follow the order of work on a map. Keys 1–9 and 0 switch sections, Ctrl+F searches for a "
             "tool\n\nRight button + mouse: rotate the camera\nMiddle button: pan\nW A S D, Q E: fly the camera\nWheel: how fast it flies\nShift + "
             "wheel: brush size\nLeft button: use the tool\nCtrl + left: reverse action (lower, build a bank, remove clumps or "
             "plants, pick a colour or detail)\nRoads and trenches: Enter finishes, Backspace removes a point, Ctrl + click adds "
             "or removes a point, Delete removes the selected point or, without one, the road\nJunction: click creates or selects, Delete removes\nObjects, gameplay, "
             "sounds: click selects, dragging moves, Delete removes, comma and period rotate\nObjects: Ctrl+1 move, Ctrl+2 "
             "rotate, Ctrl+3 snap to grid, Ctrl+4 to objects, Ctrl+5 own pivot, Ctrl+H replace, double-click for exact values\nObjects: Ctrl+C and Ctrl+V copy and "
             "paste, Ctrl+Shift+C and Ctrl+Shift+V the position with rotation, Ctrl while rotating jumps by 45°\nPlacing an "
             "object: the middle button rotates, clicking it changes the axis\nCtrl+K: check map, Ctrl+M: minimap\nMoving: “Make "
             "movable” and click an object, then “Add button”, Space shows the movement\nF1–F5: view modes, F6: trees, F7: "
             "objects, Shift+F6: surrounding terrain, F8: in-game light and fog, Shift+F8: shadows, F9: grass, Shift+F9: sway, M: ambient sounds, G: grid, T: top view\nC: walk as a soldier where the centre of the "
             "view points. W A S D, mouse, Shift sprint, Space jump, Ctrl crouch, Z prone, Esc ends\nCtrl+Z / Ctrl+Y: undo / "
             "redo\n\nCtrl+S saves what has changed and compiles it for the game. Ctrl+Shift+S: only chosen parts, Ctrl+B: "
             "compile everything. Finish > Lightmaps bakes the shadows.\n\n")
            + geo.ATTRIBUTION + "\n" + osm.ATTRIBUTION))


def make_shortcut(folder: Path) -> Path:
    """Skrót z ikoną koparki. Plik .bat nie może mieć własnej ikony."""
    link = Path(folder) / f"{NAME}.lnk"
    exe = Path(sys.executable)
    exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    # ścieżki idą przez zmienne środowiskowe, więc apostrofy i polskie litery w nich nie szkodzą
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L_LINK); $s.TargetPath = $env:L_EXE; "
              "$s.Arguments = '\"' + $env:L_MAIN + '\"'; $s.WorkingDirectory = $env:L_DIR; $s.IconLocation = $env:L_ICON; $s.Save()")
    env = {**os.environ, "L_LINK": str(link), "L_EXE": str(exe), "L_MAIN": str(ROOT / "main.py"), "L_DIR": str(ROOT), "L_ICON": str(ICON)}
    subprocess.run(["powershell", "-NoProfile", "-Command", "$ErrorActionPreference = 'Stop'; " + script], env=env, check=True, timeout=30,
                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return link


def main():
    updates.rename_old_files()
    for n in ("Edytor map BF2.lnk", "BF2 map editor.lnk", "BF2 Portable Map Editor.lnk"):      # its icon file has moved
        old = Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)) / n
        try:
            if old.exists():
                make_shortcut(old.parent)
                old.unlink()
        except (OSError, subprocess.SubprocessError):
            pass
    try:                                                # bez tego pasek zadań pokazuje ikonę Pythona
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setStyle("Fusion")
    app.setStyleSheet(style())
    w = MainWindow()
    w.show()
    w.watch_updates()
    if len(sys.argv) > 1:
        w.open_level(Path(sys.argv[1]))
    return app.exec()
