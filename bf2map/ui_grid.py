"""Windows for the resolution of the heightmap and for the camera."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton, QSlider,
                               QVBoxLayout, QWidget)

from . import around, edit, highres, view3d
from .ui_shell import beside

# (text, vertices along the side, metres between them)
SIZES = [("512 × 512 m", 513, 1), ("1024 × 1024 m", 1025, 1), ("2048 × 2048 m", 2049, 1), ("4096 × 4096 m", 4097, 1),
         ("512 × 512 m, legacy 2 m grid", 257, 2), ("1024 × 1024 m, legacy 2 m grid", 513, 2),
         ("2048 × 2048 m, legacy 2 m grid", 1025, 2), ("4096 × 4096 m, legacy 4 m grid", 1025, 4)]
SIZE_TIP = ("The first sizes have a height every metre: 1025 × 1025 points on 1 km, 2049 on 2 km and 4097 on 4 km. On 2 and 4 km maps the "
            "editor also writes the old 1025 × 1025 heightmap to the folder <b>legacy</b>, because the present game can read only that one.<br><br>"
            "The surroundings get the same grid. Eight tiles around a 4 km map take 270 MB on the disk, around a 2 km map 67 MB.<br><br>"
            "<b>Legacy</b> sizes have only the old grid.")


class GridDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, lv = win, win.lv
        self.setWindowTitle("Heightmap resolution")
        lay = QVBoxLayout(self)
        n, far, side = highres.target(lv), highres.far_target(lv), around.side(lv)
        text = f"This map: {lv.n} × {lv.n} points, one every {lv.scale:g} m."
        if lv.low_n:
            text += f" The folder legacy holds the old {lv.low_n} × {lv.low_n} heightmap."
        if side:
            text += f"\nEach tile of the surroundings: {side} × {side} points, one every {around.step(lv):g} m."
        lay.addWidget(QLabel(text, wordWrap=True))
        self.smooth = QRadioButton("Smooth between the old points", checked=True)
        self.same = QRadioButton("Exactly the same shape")
        self.game = None
        if n or far:
            what = "it and its surroundings" if n and far else "it" if n else "the surroundings"
            lay.addWidget(QLabel(f"Upgrade {what} to {n or far} × {n or far} points, one every metre:"))
            lay.addWidget(beside(self.smooth, "Hills become round. The old points keep their heights, so today's game shows the same terrain as before."))
            lay.addWidget(beside(self.same, "The flat faces of the old terrain stay as they were, only divided into smaller ones."))
            lay.addWidget(QLabel("The old heightmaps go to the folder legacy. Nothing is written until you save the map.", wordWrap=True))
        elif lv.has_legacy:
            self.game = QCheckBox("The game reads the 1 m heightmap", checked=lv.fine_game)
            lay.addWidget(beside(self.game, "Leave it off for the present Project Reality. It cannot draw such a grid, so Init.con runs legacy/Heightdata.con. "
                                 "Turn it on only for a game that can: Init.con will run the new Heightdata.con, and roads, fields and junctions will be laid on the 1 m terrain."))
        else:
            lay.addWidget(QLabel("It already has the full resolution." if lv.scale <= 1 else "Maps larger than 4 km cannot be upgraded.", wordWrap=True))
        b = QDialogButtonBox()
        if n or far or self.game:
            b.addButton("Upgrade" if n or far else "OK", QDialogButtonBox.AcceptRole)
        b.addButton("Cancel" if n or far or self.game else "Close", QDialogButtonBox.RejectRole)
        b.accepted.connect(self.accept), b.rejected.connect(self.reject)
        lay.addWidget(b)

    def accept(self):
        win, lv = self.win, self.win.lv
        if self.game is not None:
            if self.game.isChecked() != lv.fine_game:
                lv.fine_game = self.game.isChecked()
                lv.dirty.add("game")
                win.road_lag, win.field_lag = bool(win.roads), bool(win.fields)
                lv.dirty.add("junctions")
            return super().accept()
        n, far = highres.target(lv), highres.far_target(lv)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        same = highres.upgrade(lv, self.smooth.isChecked())
        win.history = edit.History()                    # older steps belong to the old grid
        win.view.invalidate_all()
        win._brush(), win._title()
        QApplication.restoreOverrideCursor()
        win._far_changed()
        d = float(np.abs(lv.height - same).max())
        win.statusBar().showMessage(f"{'The heightmap and each tile of its surroundings now have' if n and far else 'The heightmap now has' if n else 'Each tile of the surroundings now has'} {lv.n} × {lv.n} points." + (f" Between the old points the ground moved by up to {d:.1f} m." if d > .05 else "")
                                    + " Save the map to write it.")
        super().accept()


class CameraDialog(QDialog):
    """Angles of view, shown at once in the 3D window."""

    def __init__(self, win):
        super().__init__(win)
        self.win, v = win, win.view
        self.old = v.fov, v.walk_fov
        self.setWindowTitle("Field of view")
        f = QFormLayout(self)
        self.bars = []
        for text, now, base, tip in (("Flying camera", v.fov, view3d.FOV, "From the bottom to the top of the view. A smaller angle brings distant things closer."),
                                     ("Walking as a soldier", v.walk_fov, view3d.WALK_FOV, "The game uses 63°. With another angle things look closer or further away than in the game.")):
            s, num = QSlider(Qt.Horizontal, minimum=int(view3d.FOV_RANGE[0]), maximum=int(view3d.FOV_RANGE[1]), value=round(now)), QLabel(f"{now:.0f}°")
            s.setMinimumWidth(240), num.setMinimumWidth(34)
            s.valueChanged.connect(lambda x, num=num: (num.setText(f"{x}°"), self._show()))
            w = QWidget()
            r = QHBoxLayout(w)
            r.setContentsMargins(0, 0, 0, 0)
            r.addWidget(s, 1), r.addWidget(num)
            r.addWidget(QPushButton("Reset", autoDefault=False, clicked=lambda _=0, s=s, base=base: s.setValue(int(base))))
            f.addRow(beside(QLabel(text), tip), w)
            self.bars.append(s)
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.accepted.connect(self.accept), b.rejected.connect(self.reject)
        f.addRow(b)

    def _show(self):
        self.win.view.set_fov(*(s.value() for s in self.bars))

    def accept(self):
        self.win.cfg["fov"] = [s.value() for s in self.bars]
        self.win._save_cfg()
        super().accept()

    def reject(self):
        self.win.view.set_fov(*self.old)
        super().reject()
