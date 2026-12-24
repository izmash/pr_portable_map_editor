"""Narzędzia „Linia słupów” i „Rurociąg”: klikasz trasę, a słupy, kable, rury, kolana i podpory ustawiają się same."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from . import pipes, wires
from .ext import Ext

WHITE, GREEN, YELLOW = (1, 1, 1, 1), (.3, 1, .5, 1), (1, .8, .2, 1)


class LineTools(Ext):
    SECTION, KEY = "Objects", "lines"
    TOOLS = [("objpoles", "Power line", ("Click the corners of the line: poles are spaced to fit the cables and the "
                                               "cables attach to the insulators. A click near an existing pole connects to it. "
                                               "Double click or Enter places, Backspace removes a point, Esc cancels.")),
             ("objpipes", "Pipeline", ("Click the corners of the pipeline: pipes, bends and supports join on their own. "
                                           "Start near the open end of an existing pipe to extend it. Double click or Enter "
                                           "places, Backspace removes a point, Esc cancels."))]

    def __init__(self, win):
        self.pts, self.plan, self.start, self.kit, self.ends, self.want = [], None, None, None, [], ""
        super().__init__(win)
        self.timer = QTimer(win, singleShot=True, interval=25, timeout=self._preview)
        self.thumb = QTimer(win, interval=60, timeout=self._thumb)

    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self.box_poles, self.box_pipes = QWidget(), QWidget()
        f = QFormLayout(self.box_poles)
        self.pole, self.family, self.dist = QComboBox(), QComboBox(), QComboBox()
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedHeight(150)
        self.up = spin(0, -5, 10, 0.25, 2, " m")
        self.flip = QCheckBox("Turn poles to the other side")
        self.nudge = QCheckBox("Move the last pole if no cable fits", checked=True)
        self.nudge.setToolTip(("A cable model cannot be stretched. An existing pole without other cables moves along the line "
                               "by 6 m at most."))
        f.addRow("Pole", self.pole)
        f.addRow(self.pic)
        f.addRow("Cables", self.family)
        f.addRow("Pole spacing", self.dist)
        f.addRow("Raise by", self.up)
        f.addRow(self.flip)
        f.addRow(self.nudge)
        f = QFormLayout(self.box_pipes)
        self.kind = QComboBox()
        self.height = spin(0.95, -10, 60, 0.25, 2, " m")
        self.follow = QCheckBox("Follow the terrain", checked=True)
        self.follow.setToolTip("The pipe bends slightly at the joints. Off: all of it is level.")
        self.props = QCheckBox("Place supports", checked=True)
        self.valve = spin(0, 0, 500, 10, 0, " m")
        self.valve.setSpecialValueText("no valves")
        f.addRow("Type", self.kind)
        f.addRow("Axis above ground", self.height)
        f.addRow(self.follow)
        f.addRow(self.props)
        f.addRow("Valve every", self.valve)
        lay.addWidget(self.box_poles)
        lay.addWidget(self.box_pipes)
        self.info = QLabel(wordWrap=True, objectName="hint")
        lay.addWidget(self.info)
        lay.addStretch(1)
        self.pole.currentIndexChanged.connect(self._pole)
        self.family.currentIndexChanged.connect(self._distances)
        self.kind.currentIndexChanged.connect(self._kind)
        for q in (self.dist,):
            q.currentIndexChanged.connect(self._later)
        for q in (self.up, self.height, self.valve):
            q.valueChanged.connect(self._later)
        for q in (self.flip, self.nudge, self.follow, self.props):
            q.toggled.connect(self._later)
        return w

    @property
    def objects(self):
        return self.win.ext[0]

    @property
    def poles(self) -> bool:
        return self.tool == "objpoles"

    # ---- listy ----
    def select(self, tool):
        self.box_poles.setVisible(self.poles)
        self.box_pipes.setVisible(not self.poles)
        self._reset()
        self._ready()

    def leave(self):
        self._reset()
        self.thumb.stop()

    def set_level(self, lv, new):
        self.pts, self.plan, self.start = [], None, None

    def _ready(self) -> bool:
        lib = self.objects.lib
        if lib is None:
            self.info.setText("The object library is still loading")
            return False
        if self.kit is None or self.kit.lib is not lib:
            self.kit = wires.Kit(lib)
            for q in (self.pole, self.family, self.kind):
                q.blockSignals(True)
                q.clear()
            for n in self.kit.names():
                self.pole.addItem(lib.templates[n].name, n)
            titles = {"cables_v2": "cables_v2 (many lengths)", "cable": "old cable (12–60 m)"}
            for k in self.kit.families():
                self.family.addItem(titles[k], k)
            self.family.addItem("no cables", "")
            for k in pipes.available(lib):
                self.kind.addItem(pipes.KINDS[k].title, k)
            for q in (self.pole, self.family, self.kind):
                q.blockSignals(False)
            self._distances()
            self._kind()
        if self.poles and self.pole.count():
            self._pole()
        if not (self.pole if self.poles else self.kind).count():
            self.info.setText("The mod has no poles with insulators" if self.poles else "The mod has no pipe pieces")
            return False
        if not self.pts:
            self.info.setText("Click where the line starts. Green points are the cable mounts." if self.poles else
                              "Click where the pipeline starts. Green points are open pipe ends you can extend.")
        return True

    def _pole(self, *_):
        bundle = self.pole.currentData() in wires.BUNDLE
        self.family.setEnabled(not bundle)
        self.dist.setEnabled(not bundle)
        self.want = self.pole.currentData() or ""
        self.pic.setText("…")
        self.thumb.start()
        self._later()

    def _thumb(self):
        if not self.want or not self.active:
            self.thumb.stop()
            return
        q = self.view.thumbnail(self.want, 200, 146)
        if q is not None:
            self.thumb.stop()
            self.pic.setPixmap(QPixmap.fromImage(q))

    def _distances(self, *_):
        now, k = self.dist.currentData() or 40.0, self.family.currentData() or (self.family.itemData(0) or "")
        L = [c.length for c in self.kit.cables(k)] if k and self.kit else [30.0, 40.0]
        near = sorted({round(q) for q in L if abs(q - round(q)) < 0.06 and round(q) in (12, 16, 20, 24, 30, 40, 60, 130)})
        self.dist.blockSignals(True)
        self.dist.clear()
        for q in near:
            self.dist.addItem("about {0} m".format(q), float(q))
        if near:
            self.dist.setCurrentIndex(min(range(len(near)), key=lambda i: abs(near[i] - now)))
        self.dist.blockSignals(False)
        self._later()

    def _kind(self, *_):
        k = pipes.KINDS.get(self.kind.currentData())
        if k:
            self.height.setValue(k.height)
            self.props.setEnabled(k.support is not None)
            self.valve.setEnabled(k.extra is not None)
        self._later()

    # ---- rysowanie ----
    def _reset(self):
        self.pts, self.plan, self.start = [], None, None
        self.timer.stop()
        self.view.lines, self.view.marks = [], []
        self.view.set_ghost([])

    def _later(self, *_):
        if self.active and not self.timer.isActive():
            self.timer.start()

    def _line(self, p=None) -> list:
        return self.pts + ([p] if p and (not self.pts or math.dist(p, self.pts[-1]) > 1) else [])

    def _make(self, P):
        """Plan dla punktów P albo None."""
        O = self.objects
        if self.poles:
            wire = self.family.currentData() or ""
            return wires.plan(self.kit, self.lv, O.objs, P, self.pole.currentData(), self.dist.currentData() or 40.0, wire or self.family.itemData(0),
                              self.up.value(), self.flip.isChecked(), self.nudge.isChecked(), bool(wire) or self.pole.currentData() in wires.BUNDLE)
        if len(P) < 2:
            return None
        return pipes.plan(O.lib, self.lv, P, self.kind.currentData(), self.height.value(), self.props.isChecked(), self.valve.value(), self.follow.isChecked(),
                          self.start)

    def _hooks(self, p) -> list:
        """Zielone punkty pod ręką: izolatory słupa albo wolny koniec rury pod kursorem."""
        if p is None:
            return []
        O = self.objects
        if self.poles:
            i = wires.nearest_pole(self.kit, O.objs, *p)
            return list(wires.world(O.objs[i], self.kit.pole(O.objs[i].name).mounts)) if i is not None else []
        return [e[0] for e in self._ends(p, 60)]

    def _ends(self, p, reach):
        near = [o for o in self.objects.objs if math.hypot(o.x - p[0], o.z - p[1]) < reach + 70]
        E = pipes.open_ends(near, self.kind.currentData())
        return sorted((e for e in E if math.hypot(e[0][0] - p[0], e[0][2] - p[1]) < reach), key=lambda e: math.hypot(e[0][0] - p[0], e[0][2] - p[1]))

    def _preview(self):
        if not self.active or self.lv is None or not self._ready():
            return
        t = time.perf_counter()
        cur = self.view.cursor3d
        P = self._line(cur)
        self.plan = self._make(P) if P and self.pts else None
        marks = [(np.array(h), GREEN, 9.0)] if len(h := self._hooks(cur)) else []
        if self.plan:
            A = np.array(P, float)
            self.view.lines = [(self.ground(A[:, 0], A[:, 1], 0.3), WHITE, False)] if self.poles else [(np.array(self.plan.axis), YELLOW, False)]
            if self.poles and self.plan.joints:
                marks.append((np.array(self.plan.joints), GREEN, 5.0))
            moved = list(self.plan.moved.values()) if self.poles else []
            self.view.set_ghost(self.plan.objects() + moved)
            self.info.setText("\n".join([self._count(self.plan)] + self.plan.notes))
        else:
            self.view.lines = []
            self.view.set_ghost([])
        self.view.marks = marks
        self.view.update()
        self.timer.setInterval(int(np.clip((time.perf_counter() - t) * 1500, 25, 400)))

    def _count(self, p) -> str:
        if self.poles:
            return "New poles: {0}, cables: {1}, length {2:.0f} m".format(len(p.poles), len(p.cables), p.length)
        return "Pipes and bends: {0}, supports: {1}, length {2:.0f} m".format(len(p.pipes), len(p.supports), p.length)

    def hover(self, p):
        self._later()

    def press(self, x, z, mods):
        if not self._ready():
            self.say(self.info.text())
            return
        if not self.pts and not self.poles:
            e = self._ends((x, z), 4)
            self.start = e[0] if e else None
        if not self.pts or math.dist((x, z), self.pts[-1]) > 1:
            self.pts.append((x, z))
        self._later()

    def double(self, x, z):
        self.finish()

    def key(self, e):
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self.start = self.start if self.pts else None
            self._later()
        elif k == Qt.Key_Escape:
            self._reset()
            self._ready()
        else:
            return False
        return True

    def finish(self):
        pts = self.pts
        p = self._make(pts) if pts and self.lv and self._ready() else None
        self._reset()
        if p is None or not p.objects():
            if pts:
                self.say("Mark at least 2 points")
            return
        T = self.objects
        before = T.state()
        if self.poles and p.moved:
            T.objs = [p.moved.get(i, o) for i, o in enumerate(T.objs)]
        T.objs = T.objs + p.objects()
        T.sel = set()
        T.push(before)
        T.refresh()
        text = self._count(p) + ". Ctrl+Z undoes it."
        self.info.setText("\n".join([text] + p.notes))
        self.say(text)
        self.view.update()
