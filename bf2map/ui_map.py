"""Okno generatora minimapy."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout)

from .i18n import _t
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
            self.say(_t("Najpierw otwórz albo utwórz mapę"))
            return
        self.dlg = MapDialog(self)
        self.dlg.finished.connect(lambda *_: setattr(self, "dlg", None))
        self.dlg.show()

    def scene(self) -> mm.Scene:
        w, o = self.win, self.win.ext[0]
        trees = w.scatter.place(w.lv, w.growth["over"], w.meshes.radius) if w.growth else {}
        return mm.collect(w.lv, o.lib, o.objs, trees, w.meshes.radius, [f.array() for f in w.fields], w.roads, w.templates)


class MapDialog(QDialog):
    def __init__(self, tools: MapTools):
        from .app import spin
        super().__init__(tools.win)
        self.k, self.raw, self.data = tools, {}, None
        self.setWindowTitle(_t("Minimapa"))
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
        self.style.addItems([_t("Mapa topograficzna"), _t("Widok z góry")])
        self.size = QComboBox()
        for n in (2048, 1024):
            self.size.addItem(f"{n} × {n}", n)
        f.addRow(_t("Styl"), self.style)
        f.addRow(_t("Rozmiar w grze"), self.size)
        self.grid = QCheckBox(_t("Siatka PR (A–M, 1–13) i podziałka"), checked=True)
        f.addRow(self.grid)
        self.step = spin(0, 0, 100, 1, 1, " m")
        self.step.setSpecialValueText(_t("automatycznie"))
        f.addRow(_t("Poziomnice co"), self.step)
        self.opts = {}
        for k, n in (("contours", _t("Poziomnice")), ("heights", _t("Opisy wysokości i szczyty")), ("forest", _t("Lasy i drzewa")), ("fields", _t("Pola")),
                     ("roads", _t("Drogi, tory i mosty")), ("buildings", _t("Budynki, płoty i mury"))):
            self.opts[k] = q = QCheckBox(n, checked=True)
            f.addRow(q)
            q.toggled.connect(self.later)
        self.trees, self.objects = QCheckBox(_t("Drzewa"), checked=True), QCheckBox(_t("Budynki i inne obiekty"), checked=True)
        f.addRow(self.trees)
        f.addRow(self.objects)
        self.shade, self.bright, self.contrast = (QSlider(Qt.Horizontal, minimum=a, maximum=b, value=v) for a, b, v in (
            (0, 100, 35), (50, 300, 120), (50, 200, 130)))
        for q, n in ((self.shade, _t("Cieniowanie zboczy")), (self.bright, _t("Jasność")), (self.contrast, _t("Kontrast"))):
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
        self.b_save = QPushButton(_t("Zapisz jako minimapę tej mapy"), clicked=self.save, autoDefault=False)
        side.addWidget(self.b_save)
        side.addWidget(QPushButton(_t("Zapisz obrazek PNG…"), clicked=self.export, autoDefault=False))
        side.addWidget(QPushButton(_t("Zamknij"), clicked=self.close, autoDefault=False))
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self.preview)
        self.later()

    @property
    def topo(self) -> bool:
        return self.style.currentIndex() == 0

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
            self.info.setText(_t("Wczytuję listę modeli…"))
            self.timer.start()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            a = self.render(1024)
        finally:
            QApplication.restoreOverrideCursor()
        if a is None:
            self.info.setText(_t("Wczytuję modele: {0}").format(self.k.view.loading))
            self.timer.start()
            return
        if self.grid.isChecked():
            a = mm.grid(a, self.k.lv.world)
        h, w = a.shape[:2]
        self.pic.setPixmap(QPixmap.fromImage(QImage(a.tobytes(), w, h, 3 * w, QImage.Format_RGB888)).scaled(
            self.pic.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        t = _t("Kwadrat siatki ma {0:g} m.").format(mm.cell_m(self.k.lv.world))
        if self.topo and self.opts["contours"].isChecked():
            t = _t("Poziomnice co {0:g} m, grubsza co piąta. ").format(self.step.value() or mm.pick_step(self.k.lv)) + t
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
            self.info.setText(_t("Najpierw zapisz nową mapę (Ctrl+S)."))
            return
        r = self.full()
        if r is None:
            self.info.setText(_t("Modele jeszcze się wczytują. Spróbuj za chwilę."))
            return
        bk = Backup(app.BACKUPS, self.k.lv.path)
        n = mm.save(self.k.lv, *r, bk)
        self.info.setText(_t("Zapisano {0} plików minimapy.").format(len(n)) + (_t(" Poprzednie są w kopiach zapasowych ({0}).").format(bk.count) if bk.count else ""))

    def export(self):
        from PIL import Image
        f, _ = QFileDialog.getSaveFileName(self, _t("Zapisz obrazek"), str(Path.home() / f"{self.k.lv.name}.png"), "PNG (*.png)")
        if f and (r := self.full()):
            Image.fromarray(r[0]).save(f)
            self.info.setText(_t("Zapisano {0}").format(f))
