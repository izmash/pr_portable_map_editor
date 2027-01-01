"""Okno generatora minimapy."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout)

from . import minimap as mm
from .ext import Ext
from .level import Backup


class MapTools(Ext):
    KEY = "minimap"

    def __init__(self, win):
        self.dlg = None
        super().__init__(win)

    def open(self):
        if not self.lv:
            self.say("First open or create a map")
            return
        self.dlg = MapDialog(self)
        self.dlg.finished.connect(lambda *_: setattr(self, "dlg", None))
        self.dlg.show()

    def scene(self) -> mm.Scene:
        w, o = self.win, self.win.ext[0]
        trees = w.forest.place(w.lv, w.growth["over"], w.meshes) if w.growth else {}
        return mm.collect(w.lv, o.lib, [q for q in o.objs if not q.where], trees, w.meshes.radius, [f.array() for f in w.fields], w.roads, w.templates,
                          [f.step(w.crops[f.crop]) ** 2 if f.crop in w.crops and w.crops[f.crop].single else 27.8 for f in w.fields])


class MapDialog(QDialog):
    def __init__(self, tools: MapTools):
        from .app import spin
        super().__init__(tools.win)
        self.k, self.raw, self.data = tools, {}, None
        self.setWindowTitle("Minimap")
        row = QHBoxLayout(self)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedSize(640, 640)
        row.addWidget(self.pic)
        side = QVBoxLayout()
        row.addLayout(side)
        f = QFormLayout()
        side.addLayout(f)
        self.f = f
        self.style = QComboBox()
        self.style.addItems(["View from above", "Topographic map"])
        self.size = QComboBox()
        for n in (2048, 1024):
            self.size.addItem(f"{n} × {n}", n)
        f.addRow("Style", self.style)
        f.addRow("Size in game", self.size)
        self.grid = QCheckBox("PR grid (A–M, 1–13) and scale bar", checked=True)
        f.addRow(self.grid)
        self.step = spin(0, 0, 100, 1, 1, " m")
        self.step.setSpecialValueText("automatic")
        f.addRow("Contours every", self.step)
        self.opts = {}
        for k, n in (("contours", "Contours"), ("heights", "Height labels and peaks"), ("forest", "Forests and trees"), ("fields", "Fields"),
                     ("roads", "Roads, railways and bridges"), ("buildings", "Buildings, fences and walls")):
            self.opts[k] = q = QCheckBox(n, checked=True)
            f.addRow(q)
            q.toggled.connect(self.later)
        self.trees, self.objects = QCheckBox("Trees", checked=True), QCheckBox("Buildings and other objects", checked=True)
        f.addRow(self.trees)
        f.addRow(self.objects)
        self.shade, self.bright, self.contrast = (QSlider(Qt.Horizontal, minimum=a, maximum=b, value=v) for a, b, v in (
            (0, 100, 35), (50, 300, 120), (50, 200, 130)))
        for q, n in ((self.shade, "Hill shading"), (self.bright, "Brightness"), (self.contrast, "Contrast")):
            q.setMinimumWidth(150)
            f.addRow(n, q)
            q.valueChanged.connect(self.later)
        for q in (self.style, self.size):
            q.currentIndexChanged.connect(self.later)
        for q in (self.grid, self.trees, self.objects):
            q.toggled.connect(self.later)
        self.step.valueChanged.connect(self.later)
        self.info = QLabel(wordWrap=True, alignment=Qt.AlignTop)
        self.info.setMinimumHeight(70)
        side.addWidget(self.info)
        side.addStretch(1)
        self.b_save = QPushButton("Save as this map’s minimap", clicked=self.save, autoDefault=False)
        side.addWidget(self.b_save)
        side.addWidget(QPushButton("Save PNG image…", clicked=self.export, autoDefault=False))
        side.addWidget(QPushButton("Close", clicked=self.close, autoDefault=False))
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self.preview)
        self.later()

    @property
    def topo(self) -> bool:
        return self.style.currentIndex() == 1

    def later(self, *_):
        for q in (self.step, self.shade, *self.opts.values()):
            self.f.setRowVisible(q, self.topo)
        for q in (self.trees, self.objects, self.bright, self.contrast):
            self.f.setRowVisible(q, not self.topo)
        self.timer.start()

    def render(self, size: int) -> np.ndarray | None:
        """Obraz bez siatki albo None, gdy modele jeszcze się wczytują."""
        if self.topo:
            if self.data is None:
                self.data = self.k.scene()
            return mm.topo(self.k.lv, self.data, mm.Style(size=size, step=self.step.value(), shade=self.shade.value() / 100,
                                                         **{k: q.isChecked() for k, q in self.opts.items()}))
        key = size, self.trees.isChecked(), self.objects.isChecked()
        if key not in self.raw:
            a = self.k.view.from_above(size, key[1], key[2])
            if a is None:
                return None
            self.raw = {key: a}
        return mm.adjust(self.raw[key], self.bright.value() / 100, self.contrast.value() / 100)

    def preview(self):
        if self.k.win.ext[0].lib is None:
            self.info.setText("Loading the model list…")
            self.timer.start()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            a = self.render(1024)
        finally:
            QApplication.restoreOverrideCursor()
        if a is None:
            self.info.setText("Loading models: {0}".format(self.k.view.loading))
            self.timer.start()
            return
        if self.grid.isChecked():
            a = mm.grid(a, self.k.lv.world)
        h, w = a.shape[:2]
        self.pic.setPixmap(QPixmap.fromImage(QImage(a.tobytes(), w, h, 3 * w, QImage.Format_RGB888)).scaled(
            self.pic.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        t = "A grid square is {0:g} m.".format(mm.cell_m(self.k.lv.world))
        if self.topo and self.opts["contours"].isChecked():
            t = "Contours every {0:g} m, every fifth one thicker. ".format(self.step.value() or mm.pick_step(self.k.lv)) + t
        self.info.setText(t)

    def full(self) -> tuple[np.ndarray, np.ndarray] | None:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            a = self.render(self.size.currentData())
            return None if a is None else (mm.grid(a, self.k.lv.world) if self.grid.isChecked() else a, a)
        finally:
            QApplication.restoreOverrideCursor()

    def save(self):
        from . import app
        if not self.k.lv.path.exists():
            self.info.setText("First save the new map (Ctrl+S).")
            return
        r = self.full()
        if r is None:
            self.info.setText("Models are still loading. Try again in a moment.")
            return
        bk = Backup(app.BACKUPS, self.k.lv.path)
        n = mm.save(self.k.lv, *r, bk)
        self.info.setText("Saved {0} minimap files.".format(len(n)) + (" The previous ones are in the backups ({0}).".format(bk.count) if bk.count else ""))

    def export(self):
        from PIL import Image
        f, _ = QFileDialog.getSaveFileName(self, "Save image", str(Path.home() / f"{self.k.lv.name}.png"), "PNG (*.png)")
        if f and (r := self.full()):
            Image.fromarray(r[0]).save(f)
            self.info.setText("Saved {0}".format(f))
