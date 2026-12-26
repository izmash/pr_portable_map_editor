"""The shape of the brush in the panel: round, or a picture from the user's folder, with rotation and separate imprints."""
from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QMessageBox, QPushButton, QWidget

from . import brushes

BRUSHES = Path(__file__).resolve().parents[1] / "brushes"
SHAPED = ("raise", "smooth", "flatten", "noise", "layer", "color", "over", "under")
TURNS = (("Fixed", "fixed"), ("Random", "random"), ("Along the stroke", "along"))


def thumb(a: np.ndarray, size: int = 40) -> QIcon:
    from PIL import Image
    im = Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))
    im.thumbnail((size, size))
    q = np.full((size, size), 40, np.uint8)
    v = np.asarray(im)
    r, c = (size - v.shape[0]) // 2, (size - v.shape[1]) // 2
    q[r:r + v.shape[0], c:c + v.shape[1]] = 40 + v.astype(int) * 215 // 255
    q = np.ascontiguousarray(q)
    return QIcon(QPixmap.fromImage(QImage(q.data, size, size, size, QImage.Format_Grayscale8).copy()))


class BrushShape(QWidget):
    def __init__(self, win):
        from .app import spin
        super().__init__(win)
        self.win, self.view, self.cfg = win, win.view, win.cfg.setdefault("brush", {})
        self.shapes, self.loaded, self.on, self.angle = [], False, False, 0.0
        self.rng = np.random.default_rng()
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.form = f
        self.pick = QComboBox(toolTip="The shape that the brush leaves. Add your own from a picture or from a Photoshop file (.abr).")
        self.pick.setIconSize(QSize(40, 40))
        self.pick.setMaxVisibleItems(12)
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pick.setMinimumContentsLength(12)
        f.addRow("Shape", self.pick)
        r = QHBoxLayout()
        r.addWidget(QPushButton("Add brush…", clicked=lambda: self.add(), toolTip="Photoshop brushes (.abr) or pictures: the alpha channel "
                                "or the shades of grey\nsay how strongly each place paints"))
        r.addWidget(QPushButton("Folder", clicked=lambda: (BRUSHES.mkdir(exist_ok=True), QDesktopServices.openUrl(QUrl.fromLocalFile(str(BRUSHES)))),
                                toolTip="Your brushes. Delete a file there to remove it from the list."))
        f.addRow(r)
        self.turning = QComboBox()
        for t, k in TURNS:
            self.turning.addItem(t, k)
        f.addRow("Rotation", self.turning)
        self.deg = spin(0, -180, 180, 5, 0, "°")
        f.addRow("Angle", self.deg)
        self.stamp = QCheckBox("Separate imprints", toolTip="Like in Photoshop: the shape is printed again every so often.\n"
                               "Without it the brush works all the time while the button is held.")
        f.addRow(self.stamp)
        self.gap = spin(25, 2, 400, 5, 0, " %")
        self.gap.setToolTip("Distance between the imprints as a part of the brush size")
        f.addRow("Spacing", self.gap)
        self.turning.setCurrentIndex(max(self.turning.findData(self.cfg.get("turning", "fixed")), 0))
        self.deg.setValue(self.cfg.get("deg", 0))
        self.stamp.setChecked(self.cfg.get("stamp", True))
        self.pick.addItem(thumb(self._round()), "Round")
        self.pick.currentIndexChanged.connect(self._picked)
        for s in (self.turning.currentIndexChanged, self.deg.valueChanged, self.stamp.toggled, self.gap.valueChanged):
            s.connect(self._changed)
        self._rows()

    @staticmethod
    def _round() -> np.ndarray:
        g = np.linspace(-1, 1, 64)
        return np.clip((1 - np.hypot(g[None], g[:, None])) * 1.6, 0, 1).astype(np.float32)

    # ---- the list ----
    def load(self, choose: str | None = None) -> None:
        """Reads the folder. Called when the brush is shown for the first time and after adding files."""
        self.loaded = True
        want = choose or self.cfg.get("shape", "")
        mine, bad = brushes.folder(BRUSHES)
        self.shapes = brushes.ready() + mine
        self.pick.blockSignals(True)
        while self.pick.count() > 1:
            self.pick.removeItem(1)
        for i, s in enumerate(self.shapes):
            self.pick.addItem(thumb(s.level(max(s.a.shape) / 40)), s.name, self._key(s))
            self.pick.setItemData(i + 1, f"{s.name}, {s.a.shape[1]} × {s.a.shape[0]} px" + (f"\n{Path(s.file).name}" if s.file else ""), Qt.ToolTipRole)
        self.pick.setCurrentIndex(max(self.pick.findData(want), 0) if want else 0)
        self.pick.blockSignals(False)
        self._picked(keep=choose is None)
        if bad:
            self.win.statusBar().showMessage("Some brushes were left out. " + "; ".join(bad[:3]))

    def _key(self, s) -> str:
        same = [q for q in self.shapes if q.file == s.file and q.name == s.name]
        return f"{Path(s.file).name}|{s.name}|{next(i for i, q in enumerate(same) if q is s)}"

    def add(self, files=None) -> int:
        """Copies the chosen files to the folder of the program. Returns how many brushes came with them."""
        if files is None:
            files, _ = QFileDialog.getOpenFileNames(self, "Add brushes", self.cfg.get("from", ""),
                                                    "Brushes and pictures (*.abr " + " ".join("*" + e for e in brushes.PICTURES) + ")")
        n, first, bad = 0, None, []
        for f in map(Path, files):
            self.cfg["from"] = str(f.parent)
            try:
                got = brushes.load(f)
            except ValueError as e:
                bad.append(str(e))
                continue
            to, k = BRUSHES / f.name, 2
            while to.exists() and to.read_bytes() != f.read_bytes():
                to, k = BRUSHES / f"{f.stem} {k}{f.suffix}", k + 1
            BRUSHES.mkdir(exist_ok=True)
            if not to.exists():
                shutil.copyfile(f, to)
            n += len(got)
            name = got[0].name if got[0].name != f.stem else to.stem
            first = first or f"{to.name}|{name}|0"
        if n:
            self.load(first)
            self.win.statusBar().showMessage(f"Brushes added: {n}")
        if bad:
            QMessageBox.warning(self, "Add brushes", "\n".join(bad))
        return n

    # ---- state ----
    def shape(self):
        i = self.pick.currentIndex()
        return self.shapes[i - 1] if self.on and 0 < i <= len(self.shapes) else None

    def tip(self) -> brushes.Tip | None:
        s = self.shape()
        return s and brushes.Tip(s, self.angle)

    def stamps(self) -> bool:
        return self.shape() is not None and self.stamp.isChecked()

    def show_for(self, tool: str) -> None:
        self.on = tool in SHAPED
        self.setVisible(self.on)
        if self.on and not self.loaded:
            self.load()
        self._rows()
        self.next()

    def _picked(self, *_, keep=False) -> None:
        self.cfg["shape"] = self.pick.currentData() or ""
        s = self.shape()
        if s:
            self.gap.blockSignals(True)
            self.gap.setValue(self.cfg.get("gap", s.spacing * 100) if keep else s.spacing * 100)
            self.gap.blockSignals(False)
        self._changed()

    def _changed(self, *_) -> None:
        self.cfg.update(turning=self.turning.currentData(), deg=self.deg.value(), stamp=self.stamp.isChecked(), gap=self.gap.value())
        self._rows()
        self.next()

    def _rows(self) -> None:
        on = self.shape() is not None
        for w in (self.turning, self.deg, self.stamp, self.gap):
            self.form.setRowVisible(w, on and (w is not self.gap or self.stamp.isChecked()) and (w is not self.deg or self.turning.currentData() != "random"))
        self.win.shape_changed()

    def next(self, way=None) -> None:
        """The rotation of the next imprint. way: the direction of the stroke in metres."""
        k = self.turning.currentData()
        if k == "random":
            self.angle = float(self.rng.uniform(0, 360))
        elif k == "fixed":
            self.angle = float(self.deg.value())
        elif way is not None and math.hypot(*way) > 1e-6:
            self.angle = math.degrees(math.atan2(way[0], way[1])) + self.deg.value()
        self.view.brush_tip = self.tip()
        self.view.update()

    def places(self, a, b, radius: float) -> list[tuple[float, float]]:
        """Where the imprints fall between the last one at a and the cursor at b."""
        gap, d = max(self.gap.value() / 100 * 2 * radius, .05), math.dist(a, b)
        n = min(int(d / gap), 200)
        return [(a[0] + (b[0] - a[0]) * gap * k / d, a[1] + (b[1] - a[1]) * gap * k / d) for k in range(1, n + 1)]
