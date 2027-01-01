"""Panel of the crop that fields are painted with: single plants or PR's clumps, how far apart they stand, rows."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QWidget

from . import dds, fields
from .ui_roads import PictureBox
from .ui_shell import beside

GROUND = np.array((104, 92, 68), np.float32)


def nice(name: str) -> str:
    return name.removesuffix(fields.PLANT).replace("_", " ")


class CropThumbs:
    """Pictures of the crops, made when they are shown."""
    small, big = (52, 30), (300, 170)

    def __init__(self, mod, crops):
        self.mod, self.crops, self.done = mod, crops, {}

    def get(self, key: str, size) -> QPixmap | None:
        c = self.crops.get(key or "")
        if c is None:
            return None
        if (key, size) not in self.done:
            try:
                a = dds.read_small(self.mod / c.texture, 256 if size == self.small else 1024).astype(np.float32)
            except (OSError, ValueError):
                a = np.full((2, 4, 4), (200, 180, 80, 255), np.float32)
            w, h = size
            n, m = a.shape[:2]
            W = max(round(m * h / n), 1)                    # as many repeats side by side as fit
            a = a[(np.arange(h * 2) * n // (h * 2))][:, (np.arange(w * 2) * m // (W * 2)) % m]
            k = a[..., 3:] / 255
            a = (a[..., :3] * k + GROUND * (1 - k)).reshape(h, 2, w, 2, 3).mean((1, 3)).astype(np.uint8)
            a = np.ascontiguousarray(a)
            self.done[key, size] = QPixmap.fromImage(QImage(a.tobytes(), w, h, 3 * w, QImage.Format_RGB888).copy())
        return self.done[key, size]


class CropPanel(QWidget):
    apply = Signal()                                        # give the selected field these settings
    apply_all = Signal()                                    # change every field of clumps into single plants
    changed = Signal()

    def __init__(self):
        from .app import spin
        super().__init__()
        self.crops: dict[str, fields.Crop] = {}
        f = self.form = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.kind = QComboBox()
        self.kind.addItems(["Single plants", "PR clumps"])
        f.addRow(beside(QLabel("Paint with"), "<b>Single plants</b> follow the edge of the field to a metre, can stand in rows, and you choose how dense they are. "
                        "Corn and cannabis then need about a third of the vertices.<br><br><b>PR clumps</b> are the ready bunches, about 9.5 m wide, made for placing by hand in "
                        "BF2Editor.<br><br>Either way the whole field becomes one object when you save."), self.kind)
        self.crop = PictureBox()
        self.crop.setIconSize(QSize(*CropThumbs.small))
        self.crop.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.crop.setMinimumContentsLength(14)
        f.addRow("Crop", self.crop)
        self.gap = spin(1.6, .5, 8, .1, 1, " m")
        self.gap.setToolTip("Metres between plants, and between rows. Smaller is denser and heavier for the game.")
        f.addRow("Spacing", self.gap)
        self.rows = QCheckBox("In rows, direction")
        self.turn = spin(0, 0, 179, 5, 0, "°")
        self.turn.setToolTip("Direction of the rows: 0° runs north to south, 90° west to east")
        self.turn.setWrapping(True)
        f.addRow(self.rows, self.turn)
        self.b_apply = QPushButton("Apply to the selected field", clicked=lambda: self.apply.emit())
        self.b_apply.setToolTip("Plants the selected field again with this crop, spacing and rows. Its outline stays.")
        f.addRow(self.b_apply)
        self.b_all = QPushButton("Change all clumps to single plants", clicked=lambda: self.apply_all.emit())
        self.b_all.setToolTip("Every field painted with clumps gets single plants of the same crop, with their usual spacing")
        f.addRow(self.b_all)
        self.kind.currentIndexChanged.connect(self._fill)
        self.crop.currentIndexChanged.connect(self._picked)
        self.rows.toggled.connect(self._rows)
        for s in (self.gap.valueChanged, self.turn.valueChanged):
            s.connect(lambda *_: self.changed.emit())
        self._rows()

    def set_crops(self, mod, crops: dict[str, fields.Crop]) -> None:
        self.crops = crops
        self.crop.set_thumbs(CropThumbs(mod, crops))
        self._fill()
        self.choose("wheat" + fields.PLANT)

    def _fill(self, *_):
        single, was = self.kind.currentIndex() == 0, self.key()
        self.crop.blockSignals(True)
        self.crop.clear()
        for k, c in self.crops.items():
            if c.single == single:
                self.crop.addItem(nice(k), k)
        self.crop.setMaxVisibleItems(18)
        self.crop.blockSignals(False)
        self.choose(self.like(was, single) or next((k for k, c in self.crops.items() if c.single == single), ""))
        for q in (self.gap, self.rows):
            self.form.setRowVisible(q, single)
        self._picked()

    def like(self, name: str, single: bool) -> str:
        """The same crop as single plants or as clumps."""
        c = self.crops.get(name)
        if c is None or c.single == single:
            return name if c else ""
        return next((k for k, q in self.crops.items() if q.single == single and q.texture.lower() == c.texture.lower()), "")

    def choose(self, name: str) -> None:
        c = self.crops.get(name)
        if c is None:
            return
        if (self.kind.currentIndex() == 0) != c.single:
            self.kind.setCurrentIndex(0 if c.single else 1)
        self.crop.setCurrentIndex(max(self.crop.findData(name), 0))

    def key(self) -> str:
        return self.crop.currentData() or ""

    def _picked(self, *_):
        c = self.crops.get(self.key())
        if c and c.single:
            self.gap.setValue(c.spacing)
        self.crop._mark()
        self.changed.emit()

    def _rows(self, *_):
        self.turn.setEnabled(self.rows.isChecked())
        self.changed.emit()

    def style(self) -> tuple:
        c = self.crops.get(self.key())
        return (round(self.gap.value(), 1), self.rows.isChecked(), self.turn.value() if self.rows.isChecked() else 0.0) if c and c.single else (0.0, False, 0.0)

    def fits(self, f: fields.Field) -> bool:
        """Whether painting with these settings belongs to the field f."""
        c = self.crops.get(self.key())
        return c is not None and f.crop == self.key() and (not c.single or (round(f.step(c), 1), f.rows, f.turn) == self.style())

    def show_field(self, f: fields.Field) -> None:
        """Takes over the settings of a field."""
        c = self.crops.get(f.crop)
        if c is None:
            return
        self.choose(f.crop)
        if c.single:
            self.rows.setChecked(f.rows)
            self.gap.setValue(f.step(c)), self.turn.setValue(f.turn)

    def new_field(self, name: str) -> fields.Field:
        return fields.Field(name, self.key(), {}, *self.style())
