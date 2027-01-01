"""Lista rodzajów dróg z obrazkami: mały przy każdej pozycji, duży obok rozwiniętej listy."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QLabel, QStyledItemDelegate, QVBoxLayout, QWidget

from . import dds, roads

GROUND = np.array([74, 82, 52], np.float32)                 # ziemia widoczna przez przezroczyste brzegi
SMALL, BIG = (96, 28), (420, 150)


def strip(t: roads.Template, tex, w: int, h: int, sharp: int = 3) -> np.ndarray:
    """Kawałek drogi z góry (h, w, 3), jazda w prawo. Ten sam rozkład tekstur co w roads.preview i w shaderze podglądu."""
    H, W = h * sharp, w * sharp
    edge = 0.06                                             # pasek ziemi po bokach
    across = ((np.arange(H) + 0.5) / H - edge) / (1 - 2 * edge)
    along = (np.arange(W) + 0.5) / H / (1 - 2 * edge)       # w szerokościach drogi

    def pick(img, layer, k, clamp):
        n, m = img.shape[:2]
        u = np.floor(t.u(np.clip(across, 0, 1), layer) * k * m).astype(int)
        v = np.floor(along * t.uv_rate(layer)[1] * k * n).astype(int) % n
        return img[v[None], (np.clip(u, 0, m - 1) if clamp else u % m)[:, None]].astype(np.float32)
    a, b = tex
    if a is None:
        a = np.full((1, 1, 4), (150, 140, 125, 255), np.uint8)
    top = pick(a, 0, 1.0, True)
    c = top[..., :3]
    if b is not None:
        c = c * t.blend + pick(b, 1, 0.1, False)[..., :3] * (1 - t.blend)
    al = top[..., 3:] / 255 * ((across >= 0) & (across <= 1))[:, None, None]
    c = c * al + GROUND * (1 - al)
    return c.reshape(h, sharp, w, sharp, 3).mean((1, 3)).round().astype(np.uint8)


class Thumbs:
    """Obrazki dróg robione dopiero wtedy, gdy mają się pokazać."""
    small, big = SMALL, BIG

    def __init__(self, mod: Path, templates: dict[str, roads.Template], suffix: str = ""):
        self.mod, self.templates, self.suffix, self.done = mod, templates, suffix, {}

    def get(self, key: str, size: tuple[int, int]) -> QPixmap | None:
        t = self.templates.get(key or "")
        if t is None:
            return None
        if (key, size) not in self.done:
            tex = []
            for f in t.tex:
                try:
                    tex.append(dds.read_small(roads.texture_file(self.mod, f, self.suffix), 128 if size == SMALL else 512))
                except (OSError, ValueError):
                    tex.append(None)
            a = np.ascontiguousarray(strip(t, tex, *size, sharp=3 if size == SMALL else 2))
            q = QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888)
            self.done[key, size] = QPixmap.fromImage(q.copy())
        return self.done[key, size]


def _icon(px: QPixmap) -> QIcon:
    """Ten sam obrazek także na zaznaczonym wierszu, bez niebieskiego nalotu."""
    i = QIcon(px)
    i.addPixmap(px, QIcon.Selected)
    return i


class _Rows(QStyledItemDelegate):
    def __init__(self, box: "PictureBox"):
        super().__init__(box)
        self.box, self.measuring = box, False

    def initStyleOption(self, o, i):
        super().initStyleOption(o, i)
        if self.box.thumbs and self.box.key(i.row()) and not self.measuring:
            px = self.box.thumbs.get(self.box.key(i.row()), self.box.thumbs.small)
            if px is None:                                  # jeszcze się robi, ale miejsce już jest
                px = QPixmap(*self.box.thumbs.small)
                px.fill(Qt.transparent)
            o.icon, o.decorationSize = _icon(px), QSize(*self.box.thumbs.small)
            o.features |= o.ViewItemFeature.HasDecoration

    def sizeHint(self, o, i):
        self.measuring = True                               # mierzenie listy nie zamawia obrazków wszystkich pozycji
        s = super().sizeHint(o, i)
        self.measuring = False
        return QSize(s.width() + (self.box.thumbs.small[0] + 6 if self.box.thumbs else 0), (self.box.thumbs.small[1] if self.box.thumbs else 20) + 6)


class PictureBox(QComboBox):
    """Lista z obrazkami. Dane pozycji to klucz dla thumbs.get(klucz, rozmiar); pusty klucz nie ma obrazka."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thumbs = None
        self.setItemDelegate(_Rows(self))
        self.setMaxVisibleItems(18)
        self.setStyleSheet("QComboBox {combobox-popup: 0;}")     # zwykła lista z suwakiem zamiast menu na cały ekran
        self.tip = QWidget(self, Qt.ToolTip)
        self.tip.setAttribute(Qt.WA_ShowWithoutActivating)
        lay = QVBoxLayout(self.tip)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tip_px, self.tip_text = QLabel(), QLabel()
        lay.addWidget(self.tip_px), lay.addWidget(self.tip_text)
        self.at = -1
        self.highlighted.connect(self._big)
        self.currentIndexChanged.connect(self._mark)

    def key(self, i: int):
        return self.itemData(i)

    def label(self, i: int) -> str:
        """Text under the large picture."""
        return self.thumbs.label(self.key(i)) if hasattr(self.thumbs, "label") else self.itemText(i)

    def redraw(self):
        """The pictures have changed, the items have not."""
        for i in range(self.count()):
            self.setItemIcon(i, QIcon())
        self._mark()

    def set_thumbs(self, thumbs):
        self.thumbs = thumbs
        if hasattr(thumbs, "ready"):
            thumbs.ready.connect(self._ready)
        self._mark()

    def _ready(self):
        self._mark()
        if self.view().isVisible():
            self.view().viewport().update()
            self._big(self.at)

    def _mark(self, *_):
        """Obrazek wybranej pozycji na zwiniętej liście."""
        i = self.currentIndex()
        if self.thumbs and i >= 0 and self.itemIcon(i).isNull():
            px = self.thumbs.get(self.key(i), self.thumbs.small)
            if px:
                self.setItemIcon(i, _icon(px))

    def _big(self, i: int):
        self.at = i
        px = self.thumbs.get(self.key(i), self.thumbs.big) if self.thumbs and i >= 0 else None
        if not px or not self.view().isVisible():
            self.tip.hide()
            return
        self.tip_px.setPixmap(px)
        self.tip_text.setText(self.label(i))
        self.tip.adjustSize()
        v, s = self.view(), self.screen().availableGeometry()
        row = v.visualRect(self.model().index(i, self.modelColumn(), self.rootModelIndex()))
        at = v.viewport().mapToGlobal(QPoint(0, row.center().y() - self.tip.height() // 2))
        left, right = v.window().frameGeometry().left() - self.tip.width() - 6, v.window().frameGeometry().right() + 6
        x = right if right + self.tip.width() <= s.right() else max(left, s.left())
        self.tip.move(x, min(max(at.y(), s.top()), s.bottom() - self.tip.height()))
        self.tip.show()

    def showPopup(self):
        self.view().setMinimumWidth(self.view().sizeHintForColumn(self.modelColumn()) + 30)
        super().showPopup()
        self._big(self.currentIndex())
        QTimer.singleShot(220, lambda: self.view().isVisible() and not self.tip.isVisible() and self._big(self.currentIndex()))      # the list unrolls first

    def hidePopup(self):
        self.tip.hide()
        super().hidePopup()


class RoadBox(PictureBox):
    """Lista rodzajów dróg."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIconSize(QSize(66, 20))
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
