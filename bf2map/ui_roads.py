"""Lista rodzajów dróg z obrazkami: mały przy każdej pozycji, duży obok rozwiniętej listy."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QSize, Qt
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

    def __init__(self, mod: Path, templates: dict[str, roads.Template]):
        self.mod, self.templates, self.done = mod, templates, {}

    def get(self, key: str, size: tuple[int, int]) -> QPixmap | None:
        t = self.templates.get(key or "")
        if t is None:
            return None
        if (key, size) not in self.done:
            tex = []
            for f in t.tex:
                try:
                    tex.append(dds.read_small(roads.texture_file(self.mod, f), 128 if size == SMALL else 512))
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
    def __init__(self, box: "RoadBox"):
        super().__init__(box)
        self.box = box

    def initStyleOption(self, o, i):
        super().initStyleOption(o, i)
        px = self.box.thumbs.get(i.data(Qt.UserRole), SMALL) if self.box.thumbs else None
        if px:
            o.icon, o.decorationSize = _icon(px), QSize(*SMALL)
            o.features |= o.ViewItemFeature.HasDecoration

    def sizeHint(self, o, i):
        s = super().sizeHint(o, i)
        return QSize(s.width(), SMALL[1] + 6)


class RoadBox(QComboBox):
    """Lista dróg. Dane pozycji to klucz szablonu; pusty klucz nie ma obrazka."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thumbs: Thumbs | None = None
        self.setItemDelegate(_Rows(self))
        self.setIconSize(QSize(66, 20))
        self.setMaxVisibleItems(18)
        self.setStyleSheet("QComboBox {combobox-popup: 0;}")     # zwykła lista z suwakiem zamiast menu na cały ekran
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(18)
        self.tip = QWidget(self, Qt.ToolTip)
        self.tip.setAttribute(Qt.WA_ShowWithoutActivating)
        lay = QVBoxLayout(self.tip)
        lay.setContentsMargins(6, 6, 6, 6)
        self.tip_px, self.tip_text = QLabel(), QLabel()
        lay.addWidget(self.tip_px), lay.addWidget(self.tip_text)
        self.highlighted.connect(self._big)
        self.currentIndexChanged.connect(self._mark)

    def set_thumbs(self, thumbs: Thumbs):
        self.thumbs = thumbs
        self._mark()

    def _mark(self, *_):
        """Obrazek wybranej drogi na zwiniętej liście."""
        i = self.currentIndex()
        px = self.thumbs.get(self.itemData(i), SMALL) if self.thumbs and i >= 0 else None
        if px and self.itemIcon(i).isNull():
            self.setItemIcon(i, _icon(px))

    def _big(self, i: int):
        px = self.thumbs.get(self.itemData(i), BIG) if self.thumbs else None
        if not px or not self.view().isVisible():
            self.tip.hide()
            return
        self.tip_px.setPixmap(px)
        self.tip_text.setText(self.itemText(i))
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

    def hidePopup(self):
        self.tip.hide()
        super().hidePopup()
