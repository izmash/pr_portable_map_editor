"""The window in which the user puts together a set of trenches from models of the mod."""
from __future__ import annotations

import copy

import numpy as np
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import trench_own as own
from .trenches import _dir, _wrap
from .ui_library import Library
from .ui_shell import beside

ABOUT = ("<b>Single walls</b> are one side of a trench: boards or earth with a bank behind. The program puts them on both sides of the line and digs the floor. "
         "<b>Whole sections</b> have the floor and both banks in one model and stand one after another along the line.<br><br>"
         "Add straight pieces of different lengths: short ones are used in bends. A corner, a dead end and a nest are optional.<br><br>"
         "The program measures every model. Check it in the picture: the green line should lie where the ground around the trench is, and the blue one on the boards.")


class Section(QWidget):
    """The model seen along the trench, with the ground, the floor and the front."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(330, 240)
        self.tris, self.model, self.set = None, None, None

    def show_model(self, tris, model, of):
        self.tris, self.model, self.set = tris, model, of
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), self.palette().base())
        text = self.palette().text().color()
        if self.tris is None:
            p.setPen(text)
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, "Add a model and select it\nto see it from the side")
            return
        m, s = self.model, self.set
        end = s.kind == "whole" and m.role != "straight"
        P = self.tris.reshape(-1, 3)
        x, y = (P[:, [0, 2]] - m.face) @ _dir(m.back), P[:, 1] - m.ground
        side = s.kind == "whole" and not end
        left = -s.width / 2 - .6 if side else -max(s.width, 1.5)
        lo, hi = np.array([min(x.min(), left), min(y.min(), -s.depth) - .3]), np.array([max(x.max(), .6) + .3, max(y.max(), 0) + .3])
        k = min((self.width() - 20) / (hi[0] - lo[0]), (self.height() - 64) / (hi[1] - lo[1]))
        at = lambda u, v: QPointF(10 + (u - lo[0]) * k, self.height() - 30 - (v - lo[1]) * k)
        grey = QColor(text)
        grey.setAlpha(95)
        p.setPen(QPen(grey, .8))
        Q = np.column_stack([x, y]).reshape(-1, 3, 2)
        p.drawLines([QLineF(at(*t[i]), at(*t[(i + 1) % 3])) for t in Q[:6000] for i in range(3)])
        f = [(-s.width / 2, s.width / 2)] if side else [(lo[0], 0)]
        p.setPen(QPen(QColor("#b5651d"), 2.5))
        for a, b in f:
            p.drawLine(at(a, -s.depth), at(b, -s.depth))
        p.setPen(QPen(QColor("#2e9e4f"), 2.5))
        for a, b in ((lo[0], -s.width / 2), (s.width / 2, hi[0])) if side else ((0, hi[0]),):
            if b > a:
                p.drawLine(at(a, 0), at(b, 0))
        p.setPen(QPen(QColor("#2f7dd1"), 2, Qt.DashLine))
        p.drawLine(at(0, lo[1]), at(0, hi[1]))
        x0 = 10.0
        for color, word in (("#2e9e4f", "ground"), ("#b5651d", "floor"), ("#2f7dd1", "middle" if side else "opening" if end else "front")):
            p.setPen(QColor(color))
            p.drawText(QRectF(x0, self.height() - 22, 80, 18), Qt.AlignLeft | Qt.AlignVCenter, word)
            x0 += p.fontMetrics().horizontalAdvance(word) + 16
        p.setPen(text)
        p.drawText(QRectF(10, 6, self.width() - 20, 18), Qt.AlignLeft | Qt.AlignVCenter, "" if side or end else "Trench on the left, bank on the right")


class PickModel(QDialog):
    def __init__(self, tools, parent):
        from .app import buttons
        super().__init__(parent)
        self.setWindowTitle("Model for the trench")
        lay = QVBoxLayout(self)
        s = self.shelf = Library(tools.win, tall=True)
        s.set(tools.lib, tools.view, tools.all, lambda: tools.names)
        s.setMinimumWidth(460)
        s.search.setText("trench")
        s.used.connect(self.accept)
        lay.addWidget(s, 1)
        self.box = buttons(self, "Add")
        lay.addWidget(self.box)
        ready = lambda: self.box.button(QDialogButtonBox.Ok).setEnabled(s.name() is not None)
        s.changed.connect(ready), ready()


class OwnDialog(QDialog):
    def __init__(self, tools, now: str = ""):
        """tools: the trench tool. now: key of the set to show."""
        from .app import spin
        super().__init__(tools.win)
        self.t, self.sets, self.busy, self.tris = tools, copy.deepcopy(tools.own), False, {}
        self.setWindowTitle("Own sets of trenches")
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.which = QComboBox()
        self.which.currentIndexChanged.connect(self._load)
        row.addWidget(self.which, 1)
        for t, fn in (("New", self.new), ("Delete", self.delete)):
            row.addWidget(QPushButton(t, autoDefault=False, clicked=lambda _=0, fn=fn: fn()))
        lay.addLayout(row)
        self.body = QWidget()
        main = QHBoxLayout(self.body)
        main.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.body, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        main.addLayout(left, 3), main.addLayout(right, 2)
        f = QFormLayout()
        left.addLayout(f)
        self.label, self.kind = QLineEdit(), QComboBox()
        for k, name in own.KINDS.items():
            self.kind.addItem(name, k)
        self.wide, self.deep = spin(2, .6, 12, .1, 1, " m"), spin(1.2, .3, 4, .05, 2, " m")
        self.wide.setToolTip("Between the two walls. In whole sections: width of the ramp that leads down")
        self.deep.setToolTip("From the ground to the floor")
        f.addRow("Name", self.label)
        f.addRow("Models", beside(self.kind, ABOUT))
        f.addRow("Width of the floor", self.wide)
        f.addRow("Depth", self.deep)
        self.table = T = QTableWidget(0, 2)
        T.setHorizontalHeaderLabels(["Model", "Used as"])
        T.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        T.setColumnWidth(1, 190)
        T.verticalHeader().hide()
        T.setSelectionBehavior(QAbstractItemView.SelectRows), T.setSelectionMode(QAbstractItemView.SingleSelection)
        T.setEditTriggers(QAbstractItemView.NoEditTriggers)
        T.setMinimumSize(430, 200)
        T.currentCellChanged.connect(lambda r, *_: self._picked())
        left.addWidget(T, 1)
        row = QHBoxLayout()
        self.b_add, self.b_del = QPushButton("Add model…", autoDefault=False, clicked=self.add), QPushButton("Remove", autoDefault=False, clicked=self.remove)
        row.addWidget(self.b_add), row.addWidget(self.b_del), row.addStretch(1)
        left.addLayout(row)
        self.pic = Section()
        right.addWidget(self.pic, 1)
        self.fix = QWidget()
        g = QFormLayout(self.fix)
        g.setContentsMargins(0, 0, 0, 0)
        self.ground, self.front, self.length = spin(0, -20, 20, .05, 2, " m"), spin(0, -50, 50, .05, 2, " m"), spin(4, .5, 60, .1, 2, " m")
        self.ground.setToolTip("Height in the model at which the ground around the trench lies: the green line")
        self.front.setToolTip("Where the boards stand in the model, or the middle of the trench, or the open end: the blue line")
        self.length.setToolTip("How much of the trench one piece takes. In a corner: from the corner to the end of one side")
        self.front_name = QLabel("Front")
        g.addRow("Ground level", self.ground), g.addRow(self.front_name, self.front), g.addRow("Length", self.length)
        r = QHBoxLayout()
        r.addWidget(QPushButton("Turn by 90°", autoDefault=False, clicked=self.turn))
        r.addWidget(QPushButton("Measure again", autoDefault=False, clicked=self.again))
        g.addRow(r)
        right.addWidget(self.fix)
        self.info = QLabel(wordWrap=True, objectName="hint")
        lay.addWidget(self.info)
        b = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        b.button(QDialogButtonBox.Save).setAutoDefault(False)
        b.accepted.connect(self.accept), b.rejected.connect(self.reject)
        lay.addWidget(b)
        for q in (self.wide, self.deep, self.ground, self.front, self.length):
            q.valueChanged.connect(self._edited)
        self.label.textChanged.connect(self._edited)
        self.kind.activated.connect(self._kind)
        self._list(next((i for i, s in enumerate(self.sets) if s.key == now), 0))
        if not self.sets:
            self.new()

    # ---- sets
    def set(self) -> own.OwnSet | None:
        i = self.which.currentIndex()
        return self.sets[i] if 0 <= i < len(self.sets) else None

    def model(self) -> own.Model | None:
        s, r = self.set(), self.table.currentRow()
        return s.models[r] if s and 0 <= r < len(s.models) else None

    def _list(self, i: int):
        self.busy = True
        self.which.clear()
        self.which.addItems([s.label for s in self.sets])
        self.which.setCurrentIndex(min(i, len(self.sets) - 1))
        self.busy = False
        self._load()

    def new(self):
        taken, n = {s.label for s in self.sets}, 1
        while (name := "My trenches" + (f" {n}" if n > 1 else "")) in taken:
            n += 1
        self.sets.append(own.OwnSet(name))
        self._list(len(self.sets) - 1)

    def delete(self):
        if self.set():
            del self.sets[self.which.currentIndex()]
            self._list(0)

    def _load(self, *_):
        if self.busy:
            return
        s = self.set()
        self.body.setEnabled(s is not None)
        self.busy = True
        if s:
            self.label.setText(s.label)
            self.kind.setCurrentIndex(self.kind.findData(s.kind))
            self.wide.setValue(s.width), self.deep.setValue(s.depth)
        self.busy = False
        self._rows(0)

    def _rows(self, at: int):
        s, T = self.set(), self.table
        self.busy = True
        T.setRowCount(len(s.models) if s else 0)
        for r, m in enumerate(s.models if s else ()):
            T.setItem(r, 0, QTableWidgetItem(m.name))
            c = QComboBox()
            for k, name in own.ROLES.items():
                if not (k == "corner" and s.kind == "whole"):
                    c.addItem(name, k)
            c.setCurrentIndex(c.findData(m.role))
            c.activated.connect(lambda _=0, r=r, c=c: self._role(r, c.currentData()))
            T.setCellWidget(r, 1, c)
        if s and s.models:
            T.setCurrentCell(min(at, len(s.models) - 1), 0)
        self.busy = False
        self._picked()

    # ---- models
    def _measure(self, name: str, role: str):
        f = self.t.file(name)
        if f is None:
            raise ValueError("it has no single mesh")
        return own.measure(f, role, self.set().kind)

    def add(self):
        d = PickModel(self.t.objects, self)
        if d.exec() and d.shelf.name():
            self.take(d.shelf.name())

    def take(self, name: str) -> bool:
        s = self.set()
        if any(m.name.lower() == name.lower() for m in s.models):
            self.info.setText(f"{name} is already in the set.")
            return False
        low = name.lower()
        role = next((r for r, words in (("corner", ("corner", "rog_90")), ("nest", ("nest", "bunker")), ("cap", ("end", "koniec"))) if any(w in low for w in words)), "straight")
        role = "straight" if role == "corner" and s.kind == "whole" else role
        try:
            m, depth = self._measure(name, role)
        except (OSError, ValueError) as e:
            self.info.setText(f"{name} cannot be used: {e}.")
            return False
        m.name = name
        if role == "straight" and not any(q.role == "straight" for q in s.models):
            s.depth = depth if s.kind == "whole" else min(depth, 1.2)
            self.busy = True
            self.deep.setValue(s.depth)
            self.busy = False
        s.models.append(m)
        self._rows(len(s.models) - 1)
        return True

    def remove(self):
        r = self.table.currentRow()
        if self.model():
            del self.set().models[r]
            self._rows(max(r - 1, 0))

    def _role(self, r: int, role: str):
        self.set().models[r].role = role
        self.table.setCurrentCell(r, 0)
        self.again()

    def _kind(self, *_):
        s = self.set()
        if s is None or s.kind == self.kind.currentData():
            return
        s.kind = self.kind.currentData()
        for m in s.models:
            m.role = "straight" if m.role == "corner" and s.kind == "whole" else m.role
            self._again(m)
        self._rows(self.table.currentRow())

    def _again(self, m: own.Model):
        try:
            q, _ = self._measure(m.name, m.role)
        except (OSError, ValueError) as e:
            self.info.setText(f"{m.name}: {e}.")
            return
        m.back, m.face, m.ground, m.length = q.back, q.face, q.ground, q.length

    def again(self):
        if m := self.model():
            self._again(m)
            self._picked()

    def turn(self):
        if m := self.model():
            m.back = float(_wrap(m.back + 90))
            T = self._tris(m.name)
            if T is not None and self.set().kind == "walls":      # the front of the box on the side of the trench
                d = T.reshape(-1, 3)[:, [0, 2]]
                u, v = _dir(m.back), _dir(m.back + 90)
                m.face = tuple((u * float((d @ u).min()) + v * float((d @ v).min() + (d @ v).max()) / 2).round(2).tolist())
                m.length = round(float(np.ptp(d @ v)), 2)
            self._picked()

    def _tris(self, name: str):
        if name not in self.tris:
            f = self.t.file(name)
            try:
                self.tris[name] = own.triangles(f) if f else None
            except (OSError, ValueError):
                self.tris[name] = None
        return self.tris[name]

    def _picked(self):
        if self.busy:
            return
        s, m = self.set(), self.model()
        self.fix.setEnabled(m is not None), self.b_del.setEnabled(m is not None)
        self.busy = True
        if m:
            self.ground.setValue(m.ground), self.length.setValue(m.length)
            self.front.setValue(float(np.dot(m.face, _dir(m.back))))
        self.busy = False
        self.front_name.setText("Front" if not s or s.kind == "walls" else "Middle" if not m or m.role == "straight" else "Opening")
        self.pic.show_model(self._tris(m.name) if m else None, m, s)
        self.info.setText(s.problem() if s else "No sets yet. Choose New to make one.")

    def _edited(self, *_):
        s, m = self.set(), self.model()
        if self.busy or s is None:
            return
        if s.label != self.label.text():
            s.label = self.label.text()
            self.which.setItemText(self.which.currentIndex(), s.label)
        s.width, s.depth = self.wide.value(), self.deep.value()
        if m:
            m.ground, m.length = self.ground.value(), self.length.value()
            u = _dir(m.back)
            m.face = tuple((np.asarray(m.face) + u * (self.front.value() - float(np.dot(m.face, u)))).round(3).tolist())
        self.pic.update()
        self.info.setText(s.problem())

    def accept(self):
        bad = next((f"{s.label or 'A set without a name'}: {s.problem()}" for s in self.sets if s.problem()), "")
        if not bad and len({s.key for s in self.sets}) < len(self.sets):
            bad = "Two sets have the same name."
        if bad:
            QMessageBox.warning(self, "Own sets of trenches", bad)
            return
        super().accept()
