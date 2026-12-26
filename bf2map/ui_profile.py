"""Window that shows what costs the most frames and memory on the map."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import objects as ob
from . import profiler as pf

RAMP = np.array([(28, 28, 60), (74, 40, 110), (140, 50, 110), (205, 75, 80), (245, 135, 50), (252, 220, 110)], float)     # dark: light, bright: heavy


def ramp(v: np.ndarray) -> np.ndarray:
    t = np.clip(v, 0, 1) * (len(RAMP) - 1)
    i = np.minimum(t.astype(int), len(RAMP) - 2)
    return RAMP[i] + (RAMP[i + 1] - RAMP[i]) * (t - i)[..., None]


def num(n: float) -> str:
    return f"{n / 1e6:.2f} M" if n >= 1e6 else f"{n / 1e3:.0f} k" if n >= 1e4 else f"{n:.0f}"


class HeatMap(QWidget):
    """The map from above. A click moves the camera there."""
    picked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 460)
        self.setMouseTracking(True)
        self.img, self.v, self.half, self.eye = None, None, 1.0, None

    def show_map(self, v: np.ndarray, relief: np.ndarray, half: float):
        self.v, self.half, self.top = v, half, max(float(v.max()), 1.0)
        n = len(relief)
        i = (np.arange(n) + .5) / n * len(v) - .5
        a = np.clip(np.floor(i).astype(int), 0, len(v) - 2)
        f = np.clip(i - a, 0, 1)
        w = v[a] * (1 - f)[:, None] + v[a + 1] * f[:, None]
        w = w[:, a] * (1 - f) + w[:, a + 1] * f
        c = np.clip(ramp(w / self.top) * (.65 + .35 * relief[..., None]), 0, 255).astype(np.uint8)[::-1].copy()
        self.img = QImage(c.tobytes(), n, n, 3 * n, QImage.Format_RGB888).copy()
        self.update()

    def _box(self) -> QRectF:
        s = min(self.width() - 8, self.height() - 48)
        return QRectF((self.width() - s) / 2, 4, s, s)

    def _at(self, p):
        b = self._box()
        u, v = (p.x() - b.x()) / b.width(), 1 - (p.y() - b.y()) / b.height()
        return ((u * 2 - 1) * self.half, (v * 2 - 1) * self.half) if self.img is not None and 0 <= u < 1 and 0 <= v < 1 else None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.img is None:
            return
        b = self._box()
        p.drawImage(b, self.img)
        if self.eye is not None:
            x, z, yaw = self.eye
            c = b.x() + (x / self.half + 1) / 2 * b.width(), b.y() + (1 - z / self.half) / 2 * b.height()
            p.setPen(QPen(QColor("white"), 2))
            p.drawEllipse(QRectF(c[0] - 5, c[1] - 5, 10, 10))
            a = math.radians(yaw)
            p.drawLine(int(c[0]), int(c[1]), int(c[0] + 18 * math.sin(a)), int(c[1] - 18 * math.cos(a)))
        g = QRectF(b.x(), b.bottom() + 8, b.width(), 10)
        q = QLinearGradient(g.topLeft(), g.topRight())
        for i, c in enumerate(RAMP):
            q.setColorAt(i / (len(RAMP) - 1), QColor(*map(int, c)))
        p.fillRect(g, q)
        p.setPen(self.palette().text().color())
        for t, f in ((0, Qt.AlignLeft), (.5, Qt.AlignHCenter), (1, Qt.AlignRight)):
            p.drawText(QRectF(g.x(), g.bottom() + 2, g.width(), 18), f, f"{t * self.top:.0f}" + (" draw calls" if t == 1 else ""))

    def mouseMoveEvent(self, e):
        q = self._at(e.position())
        if q and self.v is not None:
            n = len(self.v)
            i, j = (min(int((c / self.half + 1) / 2 * n), n - 1) for c in (q[1], q[0]))
            self.setToolTip(f"{self.v[i, j]:.0f} draw calls at {q[0]:.0f}, {q[1]:.0f}")

    def mousePressEvent(self, e):
        q = self._at(e.position())
        if q:
            self.picked.emit(*q)


class Table(QTableWidget):
    def __init__(self, heads, tips=()):
        super().__init__(0, len(heads))
        self.setHorizontalHeaderLabels(heads)
        for i, t in enumerate(tips):
            self.horizontalHeaderItem(i).setToolTip(t)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.verticalHeader().hide()
        self.horizontalHeader().setStretchLastSection(True)

    def fill(self, rows, keys, sort: int | None = None):
        """rows: values, numbers stay numbers so that sorting works; keys: what a row stands for."""
        self.setSortingEnabled(False)
        self.setRowCount(len(rows))
        for r, (row, k) in enumerate(zip(rows, keys)):
            for c, v in enumerate(row):
                i = QTableWidgetItem()
                i.setData(Qt.DisplayRole, v)
                if not isinstance(v, str):
                    i.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                else:
                    i.setToolTip(v)
                if c == 0:
                    i.setData(Qt.UserRole, k)
                self.setItem(r, c, i)
        self.setSortingEnabled(True)
        if sort is not None:
            self.sortByColumn(sort, Qt.DescendingOrder)
        self.horizontalHeader().resizeSections(QHeaderView.ResizeToContents)
        self.setColumnWidth(0, min(self.columnWidth(0), 260))

    def key(self, row: int):
        return self.item(row, 0).data(Qt.UserRole)


class ProfileDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.O, self.p, self.step = win, win.ext[0], None, {}
        self.setWindowTitle("Profiler")
        self.resize(860, 640)
        lay = QVBoxLayout(self)
        self.sum = QLabel(wordWrap=True)
        lay.addWidget(self.sum)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        w = QWidget()
        v = QVBoxLayout(w)
        self.now = QLabel(wordWrap=True)
        v.addWidget(self.now)
        self.near = Table(["Object", "Seen", "Draw calls", "Triangles"])
        self.near.cellDoubleClicked.connect(lambda r, _: self.go(self.near.key(r)))
        v.addWidget(self.near)
        self.tabs.addTab(w, "Where you stand")

        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        v.addLayout(row)
        self.find = QLineEdit(placeholderText="Search", clearButtonEnabled=True)
        self.only = QCheckBox("Only with hints")
        self.find.textChanged.connect(self.filter)
        self.only.toggled.connect(self.filter)
        row.addWidget(self.find), row.addWidget(self.only)
        self.table = Table(["Object", "Copies", "Materials", "All draw calls", "Triangles", "LODs", "Textures MB", "Only its own MB", "Collision", "Hints"],
                           ("", "How many stand on the map", "Every material is one draw call of each visible copy", "Copies × materials: the weight of this object on the whole map",
                            "Of one copy seen from close", "Versions for further distances. One means full detail everywhere", "All textures it needs",
                            "Textures no other object on the map uses", "Faces of the collision for soldiers", ""))
        self.table.cellDoubleClicked.connect(lambda r, _: self.go(self.table.key(r)))
        v.addWidget(self.table)
        row = QHBoxLayout()
        v.addLayout(row)
        row.addWidget(QLabel("Double-click shows a copy, again: the next one.", objectName="hint"))
        row.addStretch(1)
        row.addWidget(QPushButton("Select all copies", clicked=self.mark, autoDefault=False))
        self.tabs.addTab(w, "Objects")

        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(("Objects share textures of their folder. A folder loaded for one or two objects takes memory for little use: "
                            "replace them with something from the folders you already use."), wordWrap=True, objectName="hint"))
        self.tex = Table(["Folder of textures", "MB", "Textures", "Kinds of objects", "Copies", "Hints"])
        self.tex.cellDoubleClicked.connect(lambda r, _: self.go_users(self.tex.key(r)))
        v.addWidget(self.tex)
        self.tabs.addTab(w, "Textures")

        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("Draw calls of objects in the busiest direction, for a soldier standing in each place. Click to go there.", wordWrap=True, objectName="hint"))
        self.heat = HeatMap()
        self.heat.picked.connect(lambda x, z: self.win.view.look_at(x, z, 60))
        v.addWidget(self.heat, 1)
        row = QHBoxLayout()
        v.addLayout(row)
        self.worst = QLabel()
        row.addWidget(self.worst), row.addStretch(1), row.addWidget(QPushButton("Go to the heaviest place", clicked=self.go_worst, autoDefault=False))
        self.tabs.addTab(w, "Heavy places")

        row = QHBoxLayout()
        lay.addLayout(row)
        row.addWidget(QLabel(("An estimate from the files, not a measurement: it shows what weighs the most, not how many frames the game will have. "
                              "Terrain, players, effects and walls that hide things are not counted."), wordWrap=True, objectName="hint"), 1)
        row.addWidget(QPushButton("Count again", clicked=self.look, autoDefault=False)), row.addWidget(QPushButton("Close", clicked=self.close, autoDefault=False))
        self.timer = QTimer(self, interval=300, timeout=self.here)
        self.last = None

    # ---- counting
    def look(self):
        w, O = self.win, self.O
        lv, lib, G = w.lv, O.lib, w.ext[1]
        models = ob.Models(lib, w.mod, lv.path, G.setup.suffix)
        objs = [(o.name, o.pos) for o in O.objs]
        cars = [v for i in G.g.of(G.lid, "O") for v in i.vehicles.values()] if G.cur() else []
        view = float(G.setup.view or 1000)
        fields = []
        for f in w.fields:
            a = f.array()
            if len(a) and f.name.lower() in lib.templates:
                x, z = a[:, 0].mean(), a[:, 1].mean()
                fields.append((f.name, (x, float(lv.height_at(x, z)), z)))
        self.left = len(w.fields) - len(fields)
        relief = self._relief(lv)

        def job(say):
            c = pf.Costs(lib, models)
            p = pf.Profile(c, objs + fields, vehicles=cars, view=view, say=say)
            say("Looking for heavy places")
            return p, p.heat(lv.half, 64, lv.height_at), relief
        w._run("Counting…", job, self.fill)

    @staticmethod
    def _relief(lv, n=384):
        c = np.linspace(-lv.half, lv.half, n)
        X, Z = np.meshgrid(c, c)
        h = lv.height_at(X, Z)
        gz, gx = np.gradient(h, c[1] - c[0])
        return np.clip(.75 - gx * .9 + gz * .9, 0, 1)

    def fill(self, res):
        self.p, self.hot, relief = res
        p = self.p
        a, b = p.memory()
        t = f"<b>{sum(r.copies for r in p.rows)}</b> objects of <b>{len(p.rows)}</b> kinds. Textures: <b>{a / 1e6:.0f} MB</b> for objects"
        if p.vehicles:
            t += f", <b>{b / 1e6:.0f} MB</b> more for {len(p.vehicles)} kinds of vehicles in {self.win.ext[1].cur().name}"
        self.sum.setText(t + (f". Fields not saved yet, so not counted: {self.left}" if self.left else "") + ".")
        self.filter()
        P = p.palettes()
        self.tex.fill([(q.folder, round(q.size / 1e6, 1), len(q.files), len(q.users), sum(q.users.values()), q.hint) for q in P], list(range(len(P))), 1)
        self.pal = P
        self.heat.show_map(self.hot, relief, self.win.lv.half)
        i, j = np.unravel_index(self.hot.argmax(), self.hot.shape)
        self.top = tuple(((k + .5) / len(self.hot) * 2 - 1) * self.win.lv.half for k in (j, i))
        self.worst.setText(f"Heaviest: about {self.hot.max():.0f} draw calls at {self.top[0]:.0f}, {self.top[1]:.0f}")
        self.last = None
        self.timer.start()
        self.here()

    def filter(self, *_):
        if self.p is None:
            return
        words = self.find.text().lower().split()
        R = [(k, r) for k, r in enumerate(self.p.rows) if all(w in r.cost.name.lower() for w in words) and (r.hints or not self.only.isChecked())]
        self.table.fill([(r.cost.name, r.copies, r.cost.materials, r.total, r.cost.tris, r.cost.lods, round(r.cost.memory / 1e6, 2), round(r.own / 1e6, 2),
                          r.cost.soldier, ". ".join(r.hints)) for _, r in R], [k for k, _ in R], 3)

    def here(self):
        V, lv = self.win.view, self.win.lv
        if self.p is None or lv is None or not self.isVisible():
            return
        now = (*np.round(V.eye, 0), round(V.yaw), self.tabs.currentIndex())
        if now == self.last:
            return
        self.last = now
        self.heat.eye = V.eye[0], V.eye[2], V.yaw
        self.heat.update()
        if self.tabs.currentIndex() != 0:
            return
        n, t, s = self.p.here(V.eye, V.yaw)
        every = self.p.here(V.eye)[0].sum()
        R = self.p.view
        roads = sum(1 for r in self.win.roads if min(math.dist(q[:2], (V.eye[0], V.eye[2])) for q in self._points(r)) < R)
        up = V.eye[1] - float(lv.height_at(V.eye[0], V.eye[2]))
        self.now.setText(f"In the direction you look: <b>{n.sum():.0f}</b> draw calls, <b>{num(t.sum())}</b> triangles, {s.sum():.0f} objects. All around: {every:.0f} draw calls. "
                         f"Roads within {R:.0f} m: {roads}, about one draw call each. {self._trees(V, R)}" + (
                             "<br>You are high above the ground. Press C to stand there as a soldier, or come closer, to see what a player gets." if up > 40 else ""))
        K = [k for k in np.argsort(-n)[:40] if n[k] > 0]
        self.near.fill([(self.p.rows[k].cost.name, int(s[k]), int(n[k]), int(t[k])) for k in K], [int(k) for k in K], 2)

    @staticmethod
    def _trees(V, reach) -> str:
        """Trees of the overgrowth in the direction of the camera. How the game groups them is not known, so only their number."""
        n = kinds = 0
        for d in V._tree_data.values():
            x, z = d[:, 0] - V.eye[0], d[:, 1] - V.eye[2]
            see = (np.hypot(x, z) < reach) & (np.abs((np.degrees(np.arctan2(x, z)) - V.yaw + 180) % 360 - 180) < 45)
            n, kinds = n + int(see.sum()), kinds + bool(see.any())
        return f"Overgrowth: {n} trees of {kinds} kinds, not in the draw calls." if n else ""

    @staticmethod
    def _points(r):
        return [(q[0], q[-1]) for q in r.pts]

    # ---- going there
    def _copies(self, name: str) -> list[int]:
        return [i for i, o in enumerate(self.O.objs) if o.name.lower() == name.lower()]

    def go(self, k: int):
        r = self.p.rows[k]
        i = self.step[k] = (self.step.get(k, -1) + 1) % r.copies
        x, y, z = map(float, r.where[i])
        own = [q for q in self._copies(r.cost.name) if math.dist(self.O.objs[q].pos, (x, y, z)) < .1]
        if own:
            self.win._select_tool("obj")
            self.O.sel = {own[0]}
            self.O._tint()
        self.win.view.look_at(x, z, max(20.0, min(r.cost.radius * 3, 200)))
        self.win.statusBar().showMessage(f"{r.cost.name}: {i + 1} of {r.copies}")

    def go_users(self, k: int):
        """Shows in the list of objects what uses the textures of a folder."""
        q = self.pal[k]
        self.tabs.setCurrentIndex(1)
        self.only.setChecked(False), self.find.clear()
        for r in range(self.table.rowCount()):
            self.table.setRowHidden(r, self.p.rows[self.table.key(r)].cost.name not in q.users)

    def go_worst(self):
        self.win.view.look_at(*self.top, 60)

    def mark(self):
        names = {self.p.rows[self.table.key(i.row())].cost.name for i in self.table.selectionModel().selectedRows()}
        if names:
            self.win._select_tool("obj")
            self.O.sel = {i for n in names for i in self._copies(n)}
            self.O._tint()
            self.win.statusBar().showMessage(f"Selected: {len(self.O.sel)}")
