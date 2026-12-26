"""Podgląd nowej mapy: zdjęcie z zaznaczonym obszarem gry (primary) i otoczeniem (secondary) oraz podziałką w metrach."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget


YELLOW, WHITE, GREY = QColor("#ffcc33"), QColor("#e8eef2"), QColor("#9aa7b0")


def tick_step(length: float, most: int = 8) -> int:
    """Okrągły odstęp podziałki; rozmiary map BF2 to potęgi dwójki, więc krawędzie trafiają w kreski."""
    s = 32
    while length / s > most:
        s *= 2
    return s


class AreaPreview(QWidget):
    """Obrazy i wysokości podaje się dla dwóch zasięgów: samej mapy (w) i mapy z otoczeniem (3w)."""
    LEFT, BOTTOM, TOP, RIGHT = 54, 44, 8, 8

    def __init__(self, side: int = 500):
        super().__init__()
        self.setFixedSize(side + self.LEFT + self.RIGHT, side + self.TOP + self.BOTTOM)
        self.side, self.world, self.far = side, 2048.0, True
        self.img: dict[bool, QImage] = {}                   # klucz: czy z otoczeniem
        self.range: dict[bool, tuple[float, float]] = {}
        self.text = ""
        self.fit, self.got, self.waits = (1.0, 0.0), (1.0, 0.0), False       # scale and rotation: wanted, those of the picture

    def set_fit(self, scale: float, turn: float):
        """The old picture is moved into place until the new one comes."""
        self.fit = scale, turn
        self.update()

    def busy(self, on: bool):
        self.waits = on
        self.update()

    def set_world(self, w: float):
        self.world = w
        self.clear()

    def clear(self, text: str | None = None):
        self.img, self.range, self.waits = {}, {}, False
        if text is not None:
            self.text = text
        self.update()

    def show_data(self, near: np.ndarray, far: np.ndarray, h_near, h_far, fit=(1.0, 0.0)):
        """Obrazy mają wiersz 0 na południu, wysokości są w metrach n.p.m."""
        for k, a in ((False, near), (True, far)):
            a = np.ascontiguousarray(a[::-1])
            self.img[k] = QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888).copy()
        self.fit, self.got, self.waits = fit, fit, False
        self.range = {False: (float(h_near.min()), float(h_near.max())), True: (float(h_far.min()), float(h_far.max()))}
        self.update()

    def set_far(self, on: bool):
        self.far = on
        self.update()

    def span(self) -> float:
        return self.world * (3 if self.far else 1)

    def at(self, x: float, z: float) -> QPointF:
        k = self.side / self.span()
        return QPointF(self.LEFT + self.side / 2 + x * k, self.TOP + self.side / 2 - z * k)

    def _label(self, p: QPainter, corner: QPointF, lines: list[str], color: QColor):
        m = p.fontMetrics()
        r = QRectF(corner.x() + 6, corner.y() + 6, max(m.horizontalAdvance(s) for s in lines) + 12, m.height() * len(lines) + 6)
        p.fillRect(r, QColor(16, 20, 24, 200))
        p.setPen(color)
        p.drawText(r, Qt.AlignCenter, "\n".join(lines))

    def _info(self, name: str, w: float, far: bool) -> list[str]:
        out = [f"{name}: {w:.0f} × {w:.0f} m"]
        if self.fit[0] != 1:
            out.append(f"in reality {w * self.fit[0]:.0f} m")
        if far in self.range and self.fit == self.got:
            lo, hi = self.range[far]
            out += ["{0:.0f}–{1:.0f} m a.s.l.".format(lo, hi), "difference {0:.0f} m".format(hi - lo)]
        return out

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        w, W = self.world, self.span()
        box = QRectF(self.at(-W / 2, W / 2), self.at(W / 2, -W / 2))
        inner = QRectF(self.at(-w / 2, w / 2), self.at(w / 2, -w / 2))
        p.fillRect(box, QColor("#20262a"))
        if self.far in self.img:
            if self.fit == self.got:
                p.drawImage(box, self.img[self.far])
            else:
                p.save()
                p.setClipRect(box)
                p.translate(box.center())
                p.rotate(self.got[1] - self.fit[1])
                for far in (True, False):               # the picture of the surroundings under the sharper one of the map
                    q = box.width() * (3 if far else 1) / (3 if self.far else 1) * self.got[0] / self.fit[0]
                    p.drawImage(QRectF(-q / 2, -q / 2, q, q), self.img[far])
                p.restore()
            if self.waits:
                self._label(p, QPointF(box.left(), box.bottom() - 34), ["Downloading…"], WHITE)
        elif self.text:
            p.setPen(GREY)
            p.drawText(inner if self.far else box, Qt.AlignCenter | Qt.TextWordWrap, self.text)
        if self.far:
            p.setPen(QPen(QColor(232, 238, 242, 120), 1, Qt.DashLine))      # osiem kafli secondary
            for v in (-w / 2, w / 2):
                p.drawLine(self.at(v, -W / 2), self.at(v, W / 2))
                p.drawLine(self.at(-W / 2, v), self.at(W / 2, v))
            p.setPen(QPen(WHITE, 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
            self._label(p, box.topLeft(), self._info("Secondary (surroundings)", W, True), WHITE)
        p.setPen(QPen(YELLOW, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRect(inner)
        self._label(p, inner.topLeft(), self._info("Primary" if self.far else "Primary (playable area)", w, False), YELLOW)
        self._rulers(p, w, W)
        self._north(p, box)
        p.end()

    def _north(self, p: QPainter, box: QRectF):
        p.save()
        p.translate(box.right() - 30, box.top() + 30)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(16, 20, 24, 200))
        p.drawEllipse(QPointF(0, 0), 22, 22)
        p.rotate(-self.fit[1])
        p.setBrush(WHITE)
        p.drawPolygon(QPolygonF([QPointF(0, -9), QPointF(5.5, 10), QPointF(0, 6), QPointF(-5.5, 10)]))
        p.setPen(WHITE)
        p.drawText(QRectF(-8, -22, 16, 13), Qt.AlignCenter, "N")
        p.restore()

    def _rulers(self, p: QPainter, w: float, W: float):
        """Współrzędne jak w grze i w pasku stanu: 0 na środku mapy. Odcinek primary jest żółty."""
        x0, y0 = self.LEFT, self.TOP + self.side
        for far, a, c, t in ((True, W, WHITE, 1.5), (False, w, YELLOW, 3)):
            if far and not self.far:
                continue
            p.setPen(QPen(c, t))
            p.drawLine(QPointF(self.at(-a / 2, 0).x(), y0 + 5), QPointF(self.at(a / 2, 0).x(), y0 + 5))
            p.drawLine(QPointF(x0 - 5, self.at(0, -a / 2).y()), QPointF(x0 - 5, self.at(0, a / 2).y()))
        step, m = tick_step(W, 6 if self.far else 8), p.fontMetrics()
        marks = sorted({v * s for v in np.arange(0, W / 2 + 1, step) for s in (-1, 1)} | {-w / 2, w / 2, -W / 2, W / 2})
        for v in marks:
            edge = abs(v) in (w / 2, W / 2)
            p.setPen(QPen(YELLOW if abs(v) <= w / 2 else WHITE, 1.5 if edge else 1))
            x, y, s, n = self.at(v, 0).x(), self.at(0, v).y(), f"{v + 0.0:.0f}", 6 if edge else 4
            p.drawLine(QPointF(x, y0 + 5), QPointF(x, y0 + 5 + n))
            p.drawLine(QPointF(x0 - 5, y), QPointF(x0 - 5 - n, y))
            tw = m.horizontalAdvance(s)
            p.drawText(QPointF(min(max(x - tw / 2, 2), self.width() - tw - 1), y0 + 13 + m.ascent()), s)
            p.drawText(QPointF(x0 - 13 - tw, min(max(y + m.ascent() / 2 - 1, m.ascent()), y0)), s)
        p.setPen(GREY)
        p.drawText(QRectF(x0, y0 + 27, self.side, 16), Qt.AlignCenter, "metres of the map from its centre" + (", north at the top" if self.fit[1] == 0 else ""))
