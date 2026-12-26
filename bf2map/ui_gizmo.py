"""Gizmo do przesuwania i obracania zaznaczonych obiektów oraz okno z dokładnymi wartościami."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QLabel, QVBoxLayout

from .objects import rotation

MOVE, TURN = "move", "turn"
COLOR = {"x": QColor(235, 75, 70), "y": QColor(110, 210, 70), "z": QColor(70, 140, 255), "xz": QColor(255, 205, 60)}
HOT = QColor(255, 240, 130)
SIZE = 0.15                                     # wielkość względem odległości od kamery
GRAB = 9.0                                      # piksele
ROT = {"y": "yaw", "x": "pitch", "z": "roll"}


class Gizmo:
    """pivot: środek, euler: obrót zaznaczenia (yaw, pitch, roll), local: osie obiektu zamiast osi mapy."""

    def __init__(self, view):
        self.view, self.mode, self.local, self.always = view, MOVE, False, False      # always: also with objects hidden
        self.pivot, self.euler = None, (0.0, 0.0, 0.0)
        self.hot = self.held = None
        self.text = ""
        self.own = False                                        # the pivot was put there by hand

    # ---- geometria
    @property
    def size(self) -> float:
        return float(np.linalg.norm(self.pivot - self.view.eye)) * SIZE

    def axis(self, k: str) -> np.ndarray:
        """Kierunek osi przesuwania. W osiach obiektu y też jest pionem, chyba że obiekt jest pochylony."""
        R = rotation(*self.euler) if self.local else np.eye(3)
        return R[:, "xyz".index(k)]

    def ring(self, k: str, deg) -> np.ndarray:
        """Punkt okręgu obrotu: rosnący kąt to rosnąca wartość yaw, pitch albo roll."""
        y, p, r = self.euler
        deg = np.asarray(deg, float)
        if k == "y":
            return rotation(y + deg, 0 * deg, 0 * deg) @ np.array([0, 0, 1.0])
        if k == "x":
            return rotation(y + 0 * deg, p + deg, 0 * deg) @ np.array([0, 0, 1.0])
        return rotation(y + 0 * deg, p + 0 * deg, r + deg) @ np.array([1.0, 0, 0])

    def _screen(self, P):
        S, ok = self.view.screen(np.atleast_2d(P))
        return S, ok

    def shapes(self) -> dict[str, np.ndarray]:
        """Łamane uchwytów w świecie."""
        c, L = self.pivot, self.size
        if self.mode == MOVE:
            u, v = self.axis("x"), self.axis("z")
            if self.local:                                  # płaszczyzna ruchu zostaje pozioma
                u, v = (np.array([a[0], 0, a[2]]) for a in (u, v))
            q = {k: np.stack([c + self.axis(k) * L * 0.18, c + self.axis(k) * L]) for k in "xyz"}
            q["xz"] = c + np.stack([u, u + v, v, u * 0]) * L * 0.3
            return q
        a = np.linspace(0, 360, 73)
        return {k: c + self.ring(k, a) * L * (0.95 if k == "y" else 0.85) for k in "yxz"}

    def find(self, pos: QPointF) -> str | None:
        """Uchwyt pod kursorem."""
        if self.pivot is None:
            return None
        p, best = np.array([pos.x(), pos.y()]), (GRAB, None)
        for k, P in self.shapes().items():
            S, ok = self._screen(P)
            if not ok.all():
                continue
            if k == "xz":
                if QPolygonF([QPointF(*s) for s in S]).containsPoint(pos, Qt.OddEvenFill):
                    return k
                continue
            a, d = S[:-1], np.diff(S, axis=0)
            t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0, 1)
            m = float(np.hypot(*(a + d * t[:, None] - p).T).min())
            if m < best[0]:
                best = m, k
        return best[1]

    # ---- przeciąganie
    def grab(self, k: str, pos: QPointF) -> None:
        self.held, self.at0 = k, pos
        self.c0, self.e0, self.text = self.pivot.copy(), self.euler, ""
        if self.mode == MOVE:
            self.k_axis = None if k == "xz" else self.axis(k)
            self.p0 = self._on(pos)
            return
        self.e = self.ring(k, 0.0), self.ring(k, 90.0)
        self.n = np.cross(*self.e)
        ray = self.view._ray(pos)
        self.flat = abs(float(self.n @ ray)) > 0.3
        self.a0 = self.last = self._angle(pos) if self.flat else 0.0
        self.turned = 0.0
        if not self.flat:                                   # okrąg prawie z boku: liczy się ruch wzdłuż niego na ekranie
            S, _ = self._screen(self.shapes()[k])
            i = int(np.hypot(*(S - (pos.x(), pos.y())).T).argmin())
            d = S[min(i + 1, 72)] - S[max(i - 1, 0)]
            self.tan = d / max(float(d @ d), 1e-6) * 5 * (min(i + 1, 72) - max(i - 1, 0))

    def _on(self, pos: QPointF) -> np.ndarray | None:
        """Punkt na osi albo na poziomej płaszczyźnie środka, najbliższy kursorowi."""
        d, o = self.view._ray(pos), self.view.eye - self.c0
        if self.k_axis is None:
            if abs(d[1]) < 0.02 or -o[1] / d[1] < 0:
                return None
            return o + d * (-o[1] / d[1])
        a = self.k_axis
        m = float(a @ d)
        if 1 - m * m < 1e-3:
            return None
        return a * float((o @ a - (o @ d) * m) / (1 - m * m))

    def _angle(self, pos: QPointF) -> float:
        d, o = self.view._ray(pos), self.view.eye - self.c0
        q = o - d * float(o @ self.n) / float(d @ self.n)
        return float(np.degrees(np.arctan2(q @ self.e[1], q @ self.e[0])))

    def moved(self, pos: QPointF) -> np.ndarray:
        """Przesunięcie od chwili złapania."""
        q = self._on(pos)
        if q is None or self.p0 is None:
            return np.zeros(3)
        d = q - self.p0
        far = 4000.0
        return d if np.abs(d).max() < far else np.zeros(3)

    def angle(self, pos: QPointF) -> float:
        """Obrót w stopniach od chwili złapania, także powyżej pełnego koła."""
        if self.flat:
            a = self._angle(pos)
            self.turned += (a - self.last + 180) % 360 - 180
            self.last = a
            return self.turned
        d = pos - self.at0
        return float(np.array([d.x(), d.y()]) @ self.tan)

    # ---- rysowanie
    def draw(self, q) -> None:
        if self.pivot is None:
            return
        P = self.shapes()
        order = [k for k in P if k != (self.held or self.hot)] + [k for k in P if k == (self.held or self.hot)]
        eye = self.view.eye - self.pivot
        for k in order:
            S, ok = self._screen(P[k])
            if not ok.all() or (self.held and k != self.held):
                continue
            col = HOT if k in (self.held, self.hot) else COLOR[k]
            pts = [QPointF(*s) for s in S]
            if k == "xz":
                f = QColor(col)
                f.setAlpha(110)
                q.setPen(QPen(col, 1.5))
                q.setBrush(f)
                q.drawPolygon(QPolygonF(pts))
                continue
            q.setBrush(Qt.NoBrush)
            if self.mode == TURN:
                front = ((P[k] - self.pivot) @ eye) > -0.02 * self.size * np.linalg.norm(eye)
                for w, c in ((5.5, QColor(0, 0, 0, 110)), (3.0, col)):
                    for i in range(len(pts) - 1):
                        faint = QColor(c)
                        if not front[i]:
                            faint.setAlpha(60)
                        q.setPen(QPen(faint, w if front[i] else w * 0.6, Qt.SolidLine, Qt.FlatCap))
                        q.drawLine(pts[i], pts[i + 1])
                continue
            d = S[1] - S[0]
            n = float(np.hypot(*d))
            for w, c in ((6.0, QColor(0, 0, 0, 110)), (3.2, col)):
                q.setPen(QPen(c, w, Qt.SolidLine, Qt.RoundCap))
                q.drawLine(*pts)
            if n > 6:
                u = d / n
                v = np.array([-u[1], u[0]])
                q.setPen(QPen(QColor(0, 0, 0, 140), 1))
                q.setBrush(col)
                q.drawPolygon(QPolygonF([QPointF(*(S[1] + u * 14)), QPointF(*(S[1] + v * 6)), QPointF(*(S[1] - v * 6))]))
        if self.own:
            (c,), ok = self._screen(self.pivot)
            for w, col in ((4.5, QColor(0, 0, 0, 170)), (2.0, COLOR["xz"])):
                q.setPen(QPen(col, w))
                q.setBrush(Qt.NoBrush)
                q.drawEllipse(QPointF(*c), 7, 7)
        if self.text:
            (c,), ok = self._screen(self.pivot)
            f = QFont(q.font())
            f.setPointSizeF(10)
            f.setBold(True)
            q.setFont(f)
            w = q.fontMetrics().horizontalAdvance(self.text) + 16
            r = QRectF(c[0] - w / 2, c[1] + 18, w, 24)
            path = QPainterPath()
            path.addRoundedRect(r, 4, 4)
            q.fillPath(path, QColor(20, 22, 26, 215))
            q.setPen(HOT)
            q.drawText(r, Qt.AlignCenter, self.text)


class ValuesDialog(QDialog):
    """Dokładne liczby po dwukliku. Zmiany widać od razu, Anuluj je cofa."""

    def __init__(self, tools):
        from .app import spin
        super().__init__(tools.win)
        self.t, self.filling = tools, True
        s = sorted(tools.sel)
        self.one = tools.objs[s[0]] if len(s) == 1 else None
        self.setWindowTitle(self.one.name if self.one else "Objects selected: {0}".format(len(s)))
        self.start = tools.state()
        lay = QVBoxLayout(self)
        if not self.one:
            lay.addWidget(QLabel("Values are added to the current positions and rotations.", objectName="hint"))
        g = QGridLayout()
        lay.addLayout(g)
        self.num = {}
        for i, (k, t, d, u) in enumerate((("x", "X", 3, " m"), ("yaw", "Rotation (yaw)", 2, "°"), ("y", "Y (height)", 3, " m"),
                                          ("pitch", "Tilt (pitch)", 2, "°"), ("z", "Z", 3, " m"), ("roll", "Roll", 2, "°"))):
            if not self.one and k in ("pitch", "roll"):
                continue
            q = self.num[k] = spin(getattr(self.one, k) if self.one else 0, -9999 if u == " m" else -360, 9999 if u == " m" else 360,
                                   0.1 if u == " m" else 1, d, u)
            q.valueChanged.connect(lambda _, k=k: self.apply(k))
            g.addWidget(QLabel(t if self.one else {"x": "Move in X", "y": "Raise", "z": "Move in Z", "yaw": "Rotate"}[k]), i // 2, i % 2 * 2)
            g.addWidget(q, i // 2, i % 2 * 2 + 1)
        if self.one:
            f = QFormLayout()
            self.above = spin(0, -999, 999, 0.1, 3, " m")
            self.above.valueChanged.connect(lambda _: self.apply("above"))
            f.addRow("Above ground", self.above)
            lay.addLayout(f)
            self._above()
        b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        b.button(QDialogButtonBox.Cancel).setText("Cancel")
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)
        self.num["x"].selectAll()
        self.filling = False

    def _above(self):
        o = self.one.moved(**{n: q.value() for n, q in self.num.items()})
        self.above.setValue(o.y - self.t._rest(o))

    def apply(self, k):
        if self.filling:
            return
        self.filling = True
        v = {n: q.value() for n, q in self.num.items()}
        if self.one:
            if k == "above":
                self.num["y"].setValue(self.above.value() + self.t._rest(self.one.moved(**v)))
                v["y"] = self.num["y"].value()
            else:
                self._above()
            self.t.put({min(self.t.sel): self.one.moved(**v)})
        else:
            self.t.put(self.t.shifted(self.start, (v["x"], v["y"], v["z"]), v["yaw"]))
        self.filling = False

    def accept(self):
        if self.t.objs != self.start:
            self.t.push(self.start)
        self.t.refresh()
        super().accept()

    def reject(self):
        self.t.put({i: self.start[i] for i in self.t.sel})
        self.t.refresh()
        super().reject()
