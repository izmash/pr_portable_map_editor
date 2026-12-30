"""Windows for the look of the surroundings: an image as their colour, and the low detail texture used there and from afar."""
from __future__ import annotations

import re
from dataclasses import replace

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QRadioButton, QSlider, QVBoxLayout,
                               QWidget)

from . import around, edit

ROWS = (("flat", "Flat ground (type 1)", "Grass, sand and dirt. This lies on most of the map, so choose the texture you painted most."),
        ("top", "Rock seen from above (type 2)", "Usually the same picture as the detail texture of your rock."),
        ("slope", "Rock on slopes (type 2)", "The same rock, projected from the sides so that it does not stretch."))
CHANNEL = {"top": 0, "slope": 1, "flat": 2}
AS_IS = "as it is now"


class FarImageDialog(QDialog):
    """An image as the colour of the surroundings."""

    def __init__(self, win, img: np.ndarray, name: str):
        from .app import buttons, spin
        super().__init__(win)
        self.setWindowTitle("Colour of the surroundings")
        self.lv, self.img = win.lv, img
        lay = QHBoxLayout(self)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedSize(384, 384)
        lay.addWidget(self.pic)
        side = QVBoxLayout()
        lay.addLayout(side)
        side.addWidget(QLabel(f"<b>{name}</b>, {img.shape[1]} × {img.shape[0]} px"))
        self.whole = QRadioButton("A picture of the map with its surroundings, north at the top")
        self.whole.setToolTip(f"It is stretched over {3 * win.lv.world:g} × {3 * win.lv.world:g} m. The map lies in the middle, in the yellow square.")
        self.tiled = QRadioButton("A texture that repeats")
        side.addWidget(self.whole), side.addWidget(self.tiled)
        f = QFormLayout()
        self.every = spin(100, 4, 3 * win.lv.world, 10, 0, " m")
        f.addRow("Repeats every", self.every)
        self.middle = QCheckBox("Colour the map with it too")
        self.middle.setToolTip("Its middle becomes the colour of the map. For a sharp map use a separate image: Ground > Apply an image as ground colour.")
        f.addRow(self.middle)
        self.blend = spin(0, 0, win.lv.world, 25, 0, " m")
        self.blend.setToolTip("The colours of the map run out into the surroundings over this distance, so the edge does not show. 0: a sharp edge.")
        f.addRow("Blend with the map over", self.blend)
        side.addLayout(f)
        t = QLabel(f"One pixel covers {win.lv.world / around.PX:g} m there, so finer patterns turn into a plain colour. The game adds the low detail texture on top.",
                   objectName="hint", wordWrap=True)
        side.addWidget(t)
        side.addStretch(1)
        side.addWidget(buttons(self, "Use it"))
        big = min(img.shape[:2]) >= 1024 and img.shape[0] == img.shape[1]
        (self.whole if big else self.tiled).setChecked(True)
        for s in (self.whole.toggled, self.every.valueChanged, self.middle.toggled, self.blend.valueChanged):
            s.connect(self.show_it)
        self.show_it()

    def result(self) -> np.ndarray:
        return around.picture(self.lv, self.img, None if self.whole.isChecked() else self.every.value())

    def show_it(self, *_) -> None:
        from .app import pixmap
        lv, on = self.lv, self.whole.isChecked()
        self.every.setEnabled(not on)
        self.blend.setEnabled(not self.middle.isChecked())
        look = replace(lv, sec_color=lv.sec_color.copy(), dirty=set(), dirty_tiles={k: set() for k in lv.dirty_tiles})
        a = self.result()
        around.put_picture(edit.Stroke(look), a, 0 if self.middle.isChecked() else self.blend.value())
        p, n = look.sec_color, around.PX
        from PIL import Image
        p[n:2 * n, n:2 * n] = a[n:2 * n, n:2 * n] if self.middle.isChecked() else np.asarray(Image.fromarray(lv.color).resize((n, n), Image.BOX))
        q = pixmap(p, 384)
        d = QPainter(q)
        d.setPen(QPen(QColor(255, 210, 60), 2))
        d.drawRect(128, 128, 128, 128)
        d.end()
        self.pic.setPixmap(q)

    def apply(self, st) -> None:
        a = self.result()
        if self.middle.isChecked():
            from PIL import Image
            c, n = self.lv.color.shape[0], around.PX
            st.touch("color", 0, c, 0, c)
            if self.whole.isChecked():                       # from the image itself, sharper than from the picture of the surroundings
                h, w = self.img.shape[:2]
                self.lv.color[:] = np.asarray(Image.fromarray(self.img).resize((c, c), Image.LANCZOS, box=(w / 3, h / 3, w * 2 / 3, h * 2 / 3)))
            else:
                k = max(round(self.every.value() / self.lv.px), 1)
                t = np.asarray(Image.fromarray(self.img).resize((k, max(round(k * self.img.shape[0] / self.img.shape[1]), 1)), Image.LANCZOS))
                self.lv.color[:] = t[np.ix_(np.arange(c) % t.shape[0], np.arange(c) % t.shape[1])]
            self.lv.mark_px("color", 0, c, 0, c)
        around.put_picture(st, a, 0 if self.middle.isChecked() else self.blend.value())


class LowDetailDialog(QDialog):
    def __init__(self, win):
        from .app import buttons, spin
        super().__init__(win)
        self.setWindowTitle("Low detail texture")
        self.win, self.lv = win, win.lv
        self.base = around.low_texture(self.lv, win.mod.parent.parent)
        if self.base is None:
            self.base = np.full((512, 512, 3), 127, np.uint8)
        self.side, self.top = around.tiling(self.lv)
        self.result_img = None
        old = around.recipe(self.lv)
        lay = QVBoxLayout(self)
        t = QLabel("From afar and in the surroundings the game does not draw detail textures. It uses this one texture instead, made of three "
                   "grey pictures. The layer you paint with decides which of them you see: its setting “Seen from afar” is smooth, slightly "
                   "bumpy or rocky.", wordWrap=True)
        lay.addWidget(t)
        names = sorted(win.details, key=str.lower)
        label = lambda n: re.sub("(?i)^detail_", "", n)
        g, self.rows = QGridLayout(), {}
        for i, (key, title, tip) in enumerate(ROWS):
            box = QWidget()
            f = QFormLayout(box)
            f.addRow(QLabel(f"<b>{title}</b>", toolTip=tip))
            a, b = QComboBox(toolTip=tip), QComboBox(toolTip="For a map with two kinds of ground, e.g. half grass and half gravel")
            a.addItem(AS_IS, "")
            b.addItem("nothing", "")
            for q in (a, b):
                q.setMaxVisibleItems(25)
                for n in names:
                    q.addItem(label(n), n)
            s = QSlider(Qt.Horizontal, minimum=0, maximum=100, value=40)
            was = old.get(key) or ["", "", 40]
            a.setCurrentIndex(max(a.findData(was[0]), 0)), b.setCurrentIndex(max(b.findData(was[1]), 0)), s.setValue(int(was[2]))
            f.addRow("Texture", a)
            f.addRow("Mixed with", b)
            f.addRow("Share of the second", s)
            pic = QLabel(alignment=Qt.AlignCenter)
            g.addWidget(box, i, 0), g.addWidget(pic, i, 1)
            self.rows[key] = a, b, s, pic
            a.currentIndexChanged.connect(self.later), b.currentIndexChanged.connect(self.later), s.valueChanged.connect(self.later)
        lay.addLayout(g)
        f = QFormLayout()
        self.contrast = QSlider(Qt.Horizontal, minimum=20, maximum=250, value=int(old.get("contrast", 100)))
        f.addRow("Contrast", self.contrast)
        self.even = QCheckBox("Keep the brightness of the ground")
        self.even.setToolTip("Without this a dark texture darkens the ground from afar and a light one brightens it")
        self.even.setChecked(bool(old.get("even", True)))
        f.addRow(self.even)
        self.size = spin(self.top, 1, 64, 1, 0, " × on a tile")
        self.size.setToolTip("Far top tiling. More repeats look sharper, but the pattern shows from a helicopter. For maps with aircraft 6 to 10.")
        f.addRow("Repeats of flat ground", self.size)
        self.sides = spin(self.side[0], 1, 64, 1, 0, " × on a tile")
        self.sides.setToolTip("Far side tiling, for rock on slopes")
        f.addRow("Repeats on slopes", self.sides)
        self.note = QLabel(objectName="hint", wordWrap=True)
        f.addRow(self.note)
        lay.addLayout(f)
        lay.addWidget(buttons(self, "Use this texture"))
        self.timer = QTimer(self, singleShot=True, interval=120, timeout=self.show_it)
        self.contrast.valueChanged.connect(self.later), self.even.toggled.connect(self.later)
        self.size.valueChanged.connect(self.later), self.sides.valueChanged.connect(self.later)
        self.show_it()

    def later(self, *_):
        self.timer.start()

    def make(self) -> np.ndarray:
        """The texture as set now. Channels left as they are come from the present one."""
        out, k = self.base.copy(), self.base.shape[0]
        for key, (a, b, s, _) in self.rows.items():
            if a.currentData():
                second = self.win._detail_image(b.currentData()) if b.currentData() else None
                out[..., CHANNEL[key]] = around.channel(self.win._detail_image(a.currentData()), second, s.value() / 100,
                                                        self.contrast.value() / 100, self.even.isChecked(), k)
        return out

    def tiles(self) -> tuple:
        x = self.sides.value()
        return (x, x if x != self.side[0] else self.side[1]), self.size.value()

    def show_it(self):
        from .app import pixmap
        img = self.make()
        for key, (a, b, s, pic) in self.rows.items():
            pic.setPixmap(pixmap(np.repeat(img[..., CHANNEL[key], None], 3, -1).copy(), 110))
            on = bool(a.currentData())
            b.setEnabled(on), s.setEnabled(on and bool(b.currentData()))
        self.note.setText(f"One picture covers {self.lv.patch_m / max(self.size.value(), 1):.0f} m of flat ground. The 3D view shows the change at once. "
                          "Ctrl+Z does not take it back.")
        self.result_img = img
        self.win.view.set_low(img, self.tiles())

    def done(self, r):
        self.timer.stop()
        if r:
            self.show_it()
            self.lv.low_texture = self.result_img
            if self.tiles() != (self.side, self.top):
                self.lv.far_tiling = self.tiles()
            self.lv.low_recipe = {**{k: [a.currentData(), b.currentData(), s.value()] for k, (a, b, s, _) in self.rows.items()},
                                  "contrast": self.contrast.value(), "even": self.even.isChecked()}
            self.win._title()
        else:
            self.win.view.set_low(self.base, (self.side, self.top))
        super().done(r)
