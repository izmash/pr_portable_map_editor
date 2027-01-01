"""Window of the pictures laid over the terrain. It stays open next to the map while working."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSlider,
                               QTabWidget, QVBoxLayout, QWidget)

from . import around, overlays
from .overlays import COUNT, Overlay

KINDS = "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.dds *.tga *.gif)"


class Overlays:
    """Keeps the overlays of the open map and shows them in the view."""

    def __init__(self, win):
        self.win, self.store, self.images, self.dlg = win, None, {}, None

    def set_level(self, lv, new: bool, photo=None) -> None:
        self.release()
        self.store, self.images = overlays.Store(lv.path, new), {}
        if photo:
            self.store.keep_photo(*photo, lv.world)
        if self.store.problem:
            self.win.statusBar().showMessage(self.store.problem)
        self.show()
        if self.dlg:
            self.dlg.fill()

    def saved(self) -> None:
        """The map has its folder now."""
        if self.store:
            self.store.new = False
            self.store.save()

    def image(self, i: int) -> np.ndarray | None:
        o = self.store.slots[i]
        if o.file and (i, o.file) not in self.images:
            self.images = {k: v for k, v in self.images.items() if k[0] != i}
            try:
                d = self.store.data(o.file)
                self.images[i, o.file] = overlays.open_picture(d) if d else None
            except Exception:                               # PIL raises many kinds of errors for damaged files
                self.images[i, o.file] = None
        return self.images.get((i, o.file))

    def show(self) -> None:
        out = []
        for i, o in enumerate(self.store.slots if self.store else ()):
            if o.file and o.on and self.win.a_pictures.isChecked() and (a := self.image(i)) is not None:
                out.append((a, o))
        self.win.view.set_overlays(out)

    def open(self) -> None:
        if self.store is None:
            return
        if self.dlg is None:
            self.dlg = OverlayDialog(self)
            self.dlg.finished.connect(self._closed)
        self.dlg.show(), self.dlg.raise_()

    def _closed(self, *_):
        self.release()
        self.dlg = None

    def release(self) -> None:
        """Clicks on the map belong to the tools again."""
        if self.win.grab_clicks is not None:
            self.win.grab_clicks = None
            self.win.view.brush_visible = self.win.brush_wanted()
            self.win.view.lines = []
            self.win.view.update()
        if self.dlg:
            self.dlg.let_go()


class Mover:
    """Dragging on the map moves the picture."""
    tip = "Drag on the map to move the picture. Esc ends it."

    def __init__(self, page):
        self.page, self.at = page, None

    def press(self, x, z):
        self.at = x, z

    def drag(self, x, z):
        if self.at:
            o = self.page.o
            o.x, o.z, self.at = o.x + x - self.at[0], o.z + z - self.at[1], (x, z)
            self.page.fill()
            self.page.S.show()

    def release(self):
        self.at = None
        self.page.S.store.save()


class Aligner:
    """Four clicks: a spot on the picture, where it belongs, and the same again."""
    steps = ("1 of 4: click a spot on the picture that you can also recognise on the map, for example a crossroads",
             "2 of 4: click where this spot should be on the map", "3 of 4: click another spot on the picture, far from the first one",
             "4 of 4: click where the second spot should be")

    def __init__(self, page):
        self.page, self.pts = page, []
        self.tip = self.steps[0]

    def press(self, x, z):
        self.pts.append((x, z))
        V, win = self.page.S.win.view, self.page.S.win
        h = lambda p: (p[0], float(around.ground_at(win.lv, *p)) + .5, p[1])
        mark = lambda p: [[h((p[0] - 4, p[1])), h((p[0] + 4, p[1]))], [h((p[0], p[1] - 4)), h((p[0], p[1] + 4))]]
        V.lines = [(np.array(s, float), (1, .4, .2, 1) if i % 2 == 0 else (.3, .9, 1, 1), True) for i, p in enumerate(self.pts) for s in mark(p)]
        V.update()
        if len(self.pts) < 4:
            self.tip = self.steps[len(self.pts)]
            self.page.hint(self.tip)
            return
        a, p, b, q = self.pts
        try:
            self.page.o.align((a, b), (p, q))
        except ValueError as e:
            self.page.S.release()
            self.page.hint(str(e))
            return
        self.page.S.store.save()
        self.page.S.release()
        self.page.fill()
        self.page.S.show()
        self.page.hint("Aligned. If it is still a little off, repeat it or move the picture.")

    def drag(self, x, z): ...
    def release(self): ...


class Page(QWidget):
    def __init__(self, S: Overlays, i: int):
        from .app import spin
        super().__init__()
        self.S, self.i, self.filling = S, i, False
        lay = QVBoxLayout(self)
        self.picture = QLabel(alignment=Qt.AlignCenter, minimumHeight=150)
        lay.addWidget(self.picture)
        row = QHBoxLayout()
        self.b_pick = QPushButton("Choose picture…", clicked=self.pick, autoDefault=False)
        self.b_drop = QPushButton("Remove", clicked=self.drop, autoDefault=False)
        row.addWidget(self.b_pick), row.addWidget(self.b_drop)
        lay.addLayout(row)
        self.rest = QWidget()
        lay.addWidget(self.rest)
        f = QFormLayout(self.rest)
        f.setContentsMargins(0, 0, 0, 0)
        self.on = QCheckBox("Show on the map")
        f.addRow(self.on)
        self.strength = QSlider(Qt.Horizontal, minimum=5, maximum=100)
        f.addRow("Opacity", self.strength)
        self.width_ = spin(2048, 1, 100000, 10, 1, " m")
        self.width_.setToolTip("How many metres of the map the picture covers from its left to its right edge. Its proportions stay.")
        f.addRow("Width", self.width_)
        self.x, self.z = spin(0, -50000, 50000, 1, 1, " m"), spin(0, -50000, 50000, 1, 1, " m")
        r = QHBoxLayout()
        r.addWidget(QLabel("x")), r.addWidget(self.x, 1), r.addWidget(QLabel("z")), r.addWidget(self.z, 1)
        f.addRow("Middle", r)
        self.turn = spin(0, -180, 180, 1, 1, "°")
        self.turn.setWrapping(True)
        f.addRow("Rotation", self.turn)
        r = QHBoxLayout()
        r.addWidget(QPushButton("Fit to the map", clicked=lambda: self.fit(1), autoDefault=False))
        r.addWidget(QPushButton("With the surroundings", clicked=lambda: self.fit(3), autoDefault=False))
        f.addRow(r)
        r = QHBoxLayout()
        self.b_move = QPushButton("Move with the mouse", checkable=True, autoDefault=False, clicked=lambda on: self.grab_clicks(Mover if on else None))
        self.b_align = QPushButton("Align by two points", checkable=True, autoDefault=False, clicked=lambda on: self.grab_clicks(Aligner if on else None))
        self.b_align.setToolTip("You click two spots on the picture and where they belong on the map. It is moved, turned and scaled to fit.")
        r.addWidget(self.b_move), r.addWidget(self.b_align)
        f.addRow(r)
        self.note = QLabel(wordWrap=True, minimumHeight=34)
        f.addRow(self.note)
        lay.addStretch(1)
        self.later = QTimer(self, singleShot=True, interval=400, timeout=lambda: S.store and S.store.save())
        for w, s in ((self.on, self.on.toggled), (self.strength, self.strength.valueChanged), *((q, q.valueChanged) for q in (self.width_, self.x, self.z, self.turn))):
            s.connect(self.edited)
        self.fill()

    @property
    def o(self) -> Overlay:
        return self.S.store.slots[self.i]

    def hint(self, text: str):
        self.note.setText(text)

    def fill(self):
        o, self.filling = self.o, True
        a = self.S.image(self.i) if o.file else None
        self.rest.setVisible(bool(o.file)), self.b_drop.setEnabled(bool(o.file))
        self.b_pick.setText("Change picture…" if o.file else "Choose picture…")
        if a is not None:
            k = max(a.shape[1] // 320, a.shape[0] // 150, 1)
            b = np.ascontiguousarray(a[::k, ::k, :3])
            self.picture.setPixmap(QPixmap.fromImage(QImage(b.tobytes(), b.shape[1], b.shape[0], 3 * b.shape[1], QImage.Format_RGB888).copy()).scaled(
                320, 150, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.picture.setToolTip(o.title)
        else:
            self.picture.setPixmap(QPixmap())
            self.picture.setText(f"{o.title} cannot be read" if o.file else "Empty.\nAn old map, an aerial photo or a sketch, north at the top.")
        self.on.setChecked(o.on), self.strength.setValue(round(o.strength * 100)), self.width_.setValue(o.width)
        self.x.setValue(o.x), self.z.setValue(o.z), self.turn.setValue(o.turn)
        self.filling = False

    def edited(self, *_):
        if self.filling:
            return
        o = self.o
        o.on, o.strength, o.width = self.on.isChecked(), self.strength.value() / 100, self.width_.value()
        o.x, o.z, o.turn = self.x.value(), self.z.value(), self.turn.value()
        self.S.show()
        self.later.start()

    def pick(self):
        p, _ = QFileDialog.getOpenFileName(self, "Picture to lay over the terrain", "", KINDS)
        if p:
            self.load(Path(p))

    def load(self, p: Path):
        self.S.release()
        try:
            self.S.store.put(self.i, p.name, p.read_bytes(), self.S.win.lv.world)
        except Exception as e:                              # PIL raises many kinds of errors for damaged files
            QMessageBox.warning(self, "This picture cannot be read", f"{p.name}\n{e}")
            return
        self.S.images.pop((self.i, self.o.file), None)
        self.S.win.a_pictures.setChecked(True)
        self.fill()
        self.S.show()
        self.hint("Align by two points places an old map quickly.")

    def drop(self):
        self.S.release()
        self.S.store.drop(self.i)
        self.S.images = {k: v for k, v in self.S.images.items() if k[0] != self.i}
        self.hint("")
        self.fill()
        self.S.show()

    def fit(self, k: int):
        o, world = self.o, self.S.win.lv.world
        o.x, o.z, o.turn, o.width = 0.0, 0.0, 0.0, k * world
        self.fill()
        self.S.show(), self.S.store.save()

    def grab_clicks(self, kind):
        self.S.release()
        win = self.S.win
        if kind is None:
            self.hint("")
            return
        self.on.setChecked(True), win.a_pictures.setChecked(True)
        g = win.grab_clicks = kind(self)
        (self.b_move if kind is Mover else self.b_align).setChecked(True)
        win.view.brush_visible = False
        win.view.update()
        self.hint(g.tip)


class OverlayDialog(QDialog):
    def __init__(self, S: Overlays):
        super().__init__(S.win)
        self.S = S
        self.setWindowTitle("Overlay pictures")
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.pages = [Page(S, i) for i in range(COUNT)]
        for i, p in enumerate(self.pages):
            self.tabs.addTab(p, f"Overlay {i + 1}")
        lay.addWidget(self.tabs)
        lay.addWidget(QLabel("Only a help in the 3D view: the game never shows these pictures.\nThey are kept in Editor/tmp of the map."))
        lay.addWidget(QPushButton("Close", clicked=self.close, autoDefault=False))
        self.tabs.currentChanged.connect(lambda *_: S.release())
        self.tabs.setCurrentIndex(next((i for i, o in enumerate(S.store.slots) if o.file), 0))

    def fill(self):
        for p in self.pages:
            p.hint("")
            p.fill()

    def let_go(self):
        for p in self.pages:
            p.b_move.setChecked(False), p.b_align.setChecked(False)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.S.win.grab_clicks is not None:
            self.S.release()
            return
        super().keyPressEvent(e)
