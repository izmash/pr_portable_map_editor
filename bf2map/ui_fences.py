"""The “Fence” tool: click the route, and pieces of different lengths, broken ones, posts and gates join on their own."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import fences, growth
from .ext import Ext

WHITE, GREEN = (1, 1, 1, 1), (.3, 1, .5, 1)


class FenceTools(Ext):
    SECTION, KEY = "Objects", "fences"
    TOOLS = [("objfence", "Fence", ("Click the route of the fence: pieces, posts and broken parts join on their own. Ctrl + click leaves an "
                                    "opening, with a gate if the fence has one. R shuffles. Double click or Enter places, Backspace "
                                    "removes a point, Esc cancels."))]

    def __init__(self, win):
        self.pts, self.kits, self.lib, self.plan, self.seed, self.want, self.block = [], [], None, None, 1, "", None
        super().__init__(win)
        self.timer = QTimer(win, singleShot=True, interval=25, timeout=self._preview)
        self.thumb = QTimer(win, interval=60, timeout=self._thumb)

    def build(self):
        from .app import spin
        w, c = QWidget(), self.win.cfg.get("fence", {})
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        f = QFormLayout()
        lay.addLayout(f)
        self.kind = QComboBox()
        self.kind.setMaxVisibleItems(24)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedHeight(130)
        num = lambda k, v, lo, hi, step, dec, unit, tip: (q := spin(c.get(k, v), lo, hi, step, dec, unit), q.setToolTip(tip))[0]
        self.broken = num("broken", 10, 0, 100, 5, 0, " %", "How much of the length is made of broken pieces, if the fence has them")
        self.missing = num("missing", 0, 0, 80, 5, 0, " %", "How much of the length is left empty")
        self.uneven = num("uneven", 30, 0, 100, 10, 0, " %", "0: straight as a ruler. More: pieces lean and stray by a few centimetres.")
        self.longest = num("longest", 20, 2, 72, 2, 0, " m", "Longer pieces are cheaper to draw, shorter ones follow the terrain and the bends better.\n"
                           "On uneven ground the program takes shorter ones anyway.")
        self.lift = num("lift", 0, -5, 20, .05, 2, " m", "")
        self.slope = QCheckBox("Tilt along the terrain slope", checked=c.get("slope", True))
        self.flip = QCheckBox("Turn the front to the other side", checked=c.get("flip", False))
        self.roads = QCheckBox("Leave roads free", checked=c.get("roads", True))
        f.addRow("Type", self.kind)
        f.addRow(self.pic)
        for t, q in (("Broken", self.broken), ("Missing", self.missing), ("Unevenness", self.uneven), ("Longest piece", self.longest), ("Above ground", self.lift)):
            f.addRow(t, q)
            q.valueChanged.connect(self._changed)
        for q in (self.slope, self.flip, self.roads):
            f.addRow(q)
            q.toggled.connect(self._changed)
        f.addRow(QPushButton("Shuffle (R)", clicked=self.shuffle, toolTip="Another random arrangement"))
        self.info = QLabel(wordWrap=True, objectName="hint")
        lay.addWidget(self.info)
        lay.addStretch(1)
        self.kind.currentIndexChanged.connect(self._kind)
        return w

    @property
    def objects(self):
        return self.win.ext[0]

    # ---- the panel ----
    def select(self, tool):
        self._reset()
        self._ready()

    def leave(self):
        self._reset()
        self.thumb.stop()

    def set_level(self, lv, new):
        self.pts, self.plan, self.block = [], None, None

    def _ready(self) -> bool:
        lib = self.objects.lib
        if lib is None:
            self.info.setText("The object library is still loading")
            return False
        if self.lib is not lib:
            self.lib, self.kits = lib, fences.available(lib)
            want = self.kind.currentText() or self.win.cfg.get("fence", {}).get("kind", "")
            self.kind.blockSignals(True)
            self.kind.clear()
            self.kind.addItems([k.title for k in self.kits])
            self.kind.setCurrentIndex(max(self.kind.findText(want), 0))
            self.kind.blockSignals(False)
            self._kind()
        if not self.kits:
            self.info.setText("This mod has none of the fences that the program knows")
        return bool(self.kits)

    def kit(self) -> fences.Kit | None:
        i = self.kind.currentIndex()
        return self.kits[i] if 0 <= i < len(self.kits) else None

    def _kind(self, *_):
        k = self.kit()
        if k is None:
            return
        self.broken.setEnabled(bool(k.broken))
        n = sorted(k.whole, key=lambda n: k.whole[n][1] - k.whole[n][0])
        self.want = next((q for q in n if k.whole[q][1] - k.whole[q][0] >= 8), n[-1])
        self.pic.setText("…")
        self.thumb.start()
        self._changed()

    def _thumb(self):
        q = self.view.thumbnail(self.want.lower(), 230, 125) if self.want else None
        if q is not None:
            self.thumb.stop()
            self.pic.setPixmap(QPixmap.fromImage(q))

    def style(self) -> fences.Style:
        return fences.Style(self.broken.value() / 100, self.missing.value() / 100, self.uneven.value() / 100, self.lift.value(),
                            self.slope.isChecked(), self.flip.isChecked(), self.longest.value())

    def _changed(self, *_):
        self.win.cfg["fence"] = {"kind": self.kind.currentText(), "broken": self.broken.value(), "missing": self.missing.value(),
                                 "uneven": self.uneven.value(), "longest": self.longest.value(), "lift": self.lift.value(),
                                 "slope": self.slope.isChecked(), "flip": self.flip.isChecked(), "roads": self.roads.isChecked()}
        self._later()

    def shuffle(self, *_):
        self.seed += 1
        self._later()

    # ---- drawing ----
    def _reset(self):
        self.pts, self.plan, self.block = [], None, None
        self.view.lines, self.view.marks = [], []
        self.view.set_ghost([])
        self.info.setText("")
        self.view.update()

    def _later(self, *_):
        if self.active and not self.timer.isActive():
            self.timer.start()

    def _blocked(self):
        if not self.roads.isChecked():
            return None
        if self.block is None:                          # once for each fence: roads do not change while it is drawn
            s = [q.outline for q in self.win._junction_shapes().values()]
            self.block = growth.road_block(self.lv, self.lv.height, self.win.roads, self.win.templates, 0.3, s)
        n, lv = self.block.shape[0], self.lv

        def at(x, z):
            i, j = (int(np.clip(round((v + lv.half) / lv.world * (n - 1)), 0, n - 1)) for v in (z, x))
            return bool(self.block[i, j])
        return at

    def _make(self, P) -> fences.Plan | None:
        return fences.plan(self.lv, self.lib, self.kit(), P, self.style(), self.seed, self._blocked()) if len(P) > 1 else None

    def _preview(self):
        if not self.active or self.lv is None or not self._ready():
            return
        t, cur = time.perf_counter(), self.view.cursor3d
        ctrl = bool(self.view.mods & Qt.ControlModifier)
        P = self.pts + ([(*cur, ctrl)] if cur and self.pts and math.dist(cur, self.pts[-1][:2]) > 1 else [])
        self.plan = self._make(P)
        self.view.set_ghost(self.plan.objs if self.plan else [])
        A = np.array([p[:2] for p in P], float).reshape(-1, 2)
        self.view.lines = [(self.ground(A[:, 0], A[:, 1], .3), WHITE, False)] if len(P) > 1 else []
        self.view.marks = [(self.ground(A[:, 0], A[:, 1], .3), GREEN, 7.0)] if len(P) else []
        self.info.setText(self._count(self.plan) if self.plan else "")
        self.view.update()
        self.timer.setInterval(int(np.clip((time.perf_counter() - t) * 1500, 25, 400)))

    @staticmethod
    def _count(p) -> str:
        return f"Objects: {len(p.objs)}, broken pieces: {p.broken}, openings: {p.gates}, length {p.length:.0f} m"

    def hover(self, p):
        self._later()

    def press(self, x, z, mods):
        if not self._ready():
            self.say(self.info.text())
            return
        if not self.pts or math.dist((x, z), self.pts[-1][:2]) > 1:
            self.pts.append((x, z, bool(mods & Qt.ControlModifier)))
        self._later()

    def double(self, x, z):
        self.finish()

    def key(self, e):
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self._later()
        elif k == Qt.Key_Escape:
            self._reset()
        elif k == Qt.Key_R and not e.modifiers():
            self.shuffle()
        else:
            return False
        return True

    def finish(self):
        p = self._make(self.pts) if self.lv and self._ready() else None
        had = bool(self.pts)
        self._reset()
        if p is None or not p.objs:
            if had:
                self.say("Mark at least 2 points")
            return
        T = self.objects
        T.add(p.objs)
        self.seed += 1
        text = self._count(p) + ". Ctrl+Z undoes it."
        self.info.setText(text)
        self.say(text)
