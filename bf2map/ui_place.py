"""Rows of windows for a real place: scale and rotation, and where the terrain and the imagery come from."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QSpinBox

from .georaster import OPEN, Raster, server

WAYS = {0: "north", 45: "north-east", 90: "east", 135: "south-east", 180: "south", 225: "south-west", 270: "west", 315: "north-west"}


class PlaceFit(QObject):
    """How much of the real place the map shows and where its top points."""
    changed = Signal()

    def __init__(self, form: QFormLayout, fit=(1.0, 0.0)):
        super().__init__(form.parentWidget())
        self.scale = QDoubleSpinBox(minimum=.1, maximum=16, singleStep=.25, decimals=2, prefix="1 : ")
        self.scale.setValue(fit[0])
        self.scale.setToolTip("1 : 2 shows an area twice as wide, so everything on the map is half its real size. 1 : 0.5 enlarges the place twice.")
        self.turn = float(fit[1]) % 360
        self.bar = QSlider(Qt.Horizontal, minimum=-180, maximum=180, singleStep=1, pageStep=15, tickInterval=45, tickPosition=QSlider.TicksBelow)
        self.bar.setMinimumWidth(170)
        self.bar.setToolTip("Turns the map over the real place, one degree at a time. The arrow keys move it by 1°, Page Up and Page Down by 15°")
        self.deg = QSpinBox(minimum=-180, maximum=180, suffix="°", wrapping=True)
        self.deg.setToolTip("To the right of north, below zero to the left")
        self.way, self.real = QLabel(), QLabel(objectName="hint")
        out, near = QPushButton("Farther", clicked=lambda: self._zoom(1)), QPushButton("Closer", clicked=lambda: self._zoom(-1))
        zero = QPushButton("Reset", clicked=lambda: self.set_turn(0))
        for text, row in (("Scale", (self.scale, near, out)), ("Rotation", (self.bar, self.deg, zero))):
            r = QHBoxLayout()
            for b in row:
                r.addWidget(b, 1 if b is self.bar else 0)
                if isinstance(b, QPushButton):
                    b.setAutoDefault(False)
            r.addStretch(0 if self.bar in row else 1)
            form.addRow(text, r)
        form.addRow("", self.way)
        form.addRow("", self.real)
        self.real.hide()
        self.out, self.near, self.zero = out, near, zero
        self.bar.valueChanged.connect(self.set_turn), self.deg.valueChanged.connect(self.set_turn)
        self.scale.valueChanged.connect(self.changed)
        self._say()

    def _zoom(self, way: int) -> None:
        steps = [.25, .5, .75, 1, 1.25, 1.5, 2, 2.5, 3, 4, 6, 8, 12, 16]
        v = self.scale.value()
        self.scale.setValue(next((s for s in steps if s > v + .005), v) if way > 0 else next((s for s in reversed(steps) if s < v - .005), v))

    def set_turn(self, deg: float) -> None:
        if float(deg) % 360 != self.turn:
            self.turn = float(deg) % 360
            self._say()
            self.changed.emit()

    def _say(self) -> None:
        d = self.turn if self.turn <= 180 else self.turn - 360
        for w in (self.bar, self.deg):
            w.blockSignals(True)
            if w.value() % 360 != round(d) % 360:           # -180 and 180 are the same
                w.setValue(round(d))
            w.blockSignals(False)
        self.way.setText("Top of the map: " + (WAYS[self.turn] if self.turn in WAYS else f"{abs(d):g}° {'right' if d > 0 else 'left'} of north"))

    def tell(self, world: float) -> None:
        self.real.setVisible(self.scale.value() != 1)
        self.real.setText(f"{world:.0f} m of the map show {world * self.scale.value():.0f} m of the real place")

    def value(self) -> tuple[float, float]:
        return round(self.scale.value(), 2), self.turn


class Sources(QObject):
    """Terrain and imagery: from the internet, from files of the user (GeoTIFF from QGIS), or from an own map server."""
    changed = Signal()
    placed = Signal(object)                             # (latitude, longitude) of the middle of a chosen file

    def __init__(self, form: QFormLayout, cfg: dict):
        super().__init__(form.parentWidget())
        self.cfg, self.files = cfg, {}
        self.ground, self.pic = QComboBox(), QComboBox()
        self.ground.addItem("From the internet", "")
        self.ground.addItem("Own GeoTIFF file…", "file")
        self.pic.addItem("Best for this place", "")
        for s in OPEN:
            self.pic.addItem(s.name, s)
        self.pic.addItem("Own GeoTIFF file…", "file")
        self.pic.addItem("Own map server…", "url")
        self.url = QLineEdit(cfg.get("map_server", ""), placeholderText="https://…/{z}/{x}/{y}.jpg or a WMS address with layers=…")
        self.url.setToolTip("Use only maps whose licence allows it. Google, Bing and Apple do not.")
        self.url.hide()
        self.url.editingFinished.connect(self.changed)
        for box, text in ((self.ground, "Terrain"), (self.pic, "Imagery")):
            box.setMinimumContentsLength(24)
            form.addRow(text, box)
            box.activated.connect(lambda _, b=box: self._chosen(b))
        form.addRow("", self.url)

    def _chosen(self, box: QComboBox) -> None:
        self.url.setVisible(self.pic.currentData() == "url")
        if box.currentData() == "file":
            f, _ = QFileDialog.getOpenFileName(box, "Terrain model" if box is self.ground else "Imagery", self.cfg.get("geo_dir", ""),
                                               "Files with a place in the world (*.tif *.tiff *.png *.jpg *.jpeg)")
            self.load(box, f)
        self.changed.emit()

    def load(self, box: QComboBox, f: str) -> bool:
        """Reads a file for the terrain or the imagery. An empty name or a bad file goes back to the internet."""
        from PySide6.QtWidgets import QMessageBox
        i, r = box.findData("file"), None
        if f:
            self.cfg["geo_dir"] = str(Path(f).parent)
            try:
                r = Raster(f)
                (r.heights if box is self.ground else r.colors)(*self._probe(r))
            except (ValueError, OSError, MemoryError) as e:
                QMessageBox.warning(box, "This file cannot be used", str(e) or type(e).__name__)
                r = None
        self.files[box] = r
        box.setItemText(i, f"File: {r.name}" if r else "Own GeoTIFF file…")
        box.setCurrentIndex(i if r else 0)
        if r:
            self.placed.emit(r.center)
        return r is not None

    @staticmethod
    def _probe(r: Raster):
        import numpy as np
        d = np.array([[0, 1e-5], [0, 1e-5]])
        return r.center[0] + d.T, r.center[1] + d

    def key(self):
        g, p = self.ground.currentData(), self.pic.currentData()
        return str(g and self.files[self.ground].path), str(self.files[self.pic].path if p == "file" else self.url.text() if p == "url" else p and p.name)

    def get(self) -> tuple:
        """(terrain, imagery), None for what the program chooses itself."""
        p = self.pic.currentData()
        return (self.files.get(self.ground) if self.ground.currentData() == "file" else None,
                self.files.get(self.pic) if p == "file" else server(self.url.text()) if p == "url" else p or None)

    def remember(self) -> None:
        if self.pic.currentData() == "url":
            self.cfg["map_server"] = self.url.text().strip()
