"""Paleta kolorów do malowania, wspólna dla „Maluj detalem” i „Maluj kolorem”. Pamięta ją ustawienia.json."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QGridLayout, QHBoxLayout, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget

from .i18n import _t

START = [(78, 88, 48), (104, 104, 58), (136, 124, 78), (110, 95, 60), (92, 74, 54), (62, 50, 38), (176, 156, 116), (128, 122, 112),
         (84, 82, 78), (216, 220, 224)]          # trawa, sucha trawa, ścierń, ziemia, glina, błoto, piasek, skała, asfalt, śnieg
ROW, LIMIT = 8, 40


def colors(cfg: dict) -> list[tuple[int, int, int]]:
    """Zapisana paleta. Zepsute wpisy są pomijane, a bez zapisu zostają kolory na start."""
    out = []
    for c in cfg["paleta"] if isinstance(cfg.get("paleta"), list) else START:
        if isinstance(c, (list, tuple)) and len(c) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in c):
            out.append(tuple(c))
    return out[:LIMIT]


class Palette(QWidget):
    """Bieżący kolor i zapisane kolory. Wszystkie palety okna pokazują to samo."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        lay, row = QVBoxLayout(self), QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        self.now = QPushButton(_t("Wybierz kolor…"), clicked=self.pick)
        self.keep = QPushButton(_t("Dodaj do palety"), clicked=self.add)
        row.addWidget(self.now), row.addWidget(self.keep)
        lay.addLayout(row)
        self.grid = QGridLayout()
        self.grid.setSpacing(3)
        self.grid.setColumnStretch(ROW, 1)
        lay.addLayout(self.grid)
        self.cells: list[QToolButton] = []
        self.fill()

    def fill(self):
        for b in self.cells:
            self.grid.removeWidget(b)
            b.deleteLater()
        self.cells = []
        C = colors(self.win.cfg)
        for i, c in enumerate(C):
            b = QToolButton(toolTip=_t("{0}, {1}, {2}. Prawy przycisk usuwa z palety.").format(*c))
            b.setFixedSize(30, 24)
            b.clicked.connect(lambda _=0, c=c: self.win._set_tint(c))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda p, b=b, c=c: self._menu(b.mapToGlobal(p), c))
            self.grid.addWidget(b, i // ROW, i % ROW)
            self.cells.append(b)
        self.mark()

    def mark(self):
        """Bieżący kolor na przycisku i ramka wokół niego w palecie."""
        t = tuple(self.win.tint)
        self.now.setStyleSheet("background: rgb(%d,%d,%d); color: %s; border: 1px solid #303030; border-radius: 3px; padding: 4px" % (*t, "black" if sum(t) > 380 else "white"))
        C = colors(self.win.cfg)
        self.keep.setEnabled(t not in C and len(C) < LIMIT)
        for b, c in zip(self.cells, C):
            b.setStyleSheet("QToolButton { background: rgb(%d,%d,%d); border: %s; border-radius: 3px; }" % (*c, "2px solid #ffffff" if c == t else "1px solid #303030"))

    def pick(self):
        c = QColorDialog.getColor(QColor(*self.win.tint), self, _t("Kolor pędzla"))
        if c.isValid():
            self.win._set_tint((c.red(), c.green(), c.blue()))

    def add(self):
        self._store(colors(self.win.cfg) + [tuple(self.win.tint)])

    def remove(self, c):
        self._store([k for k in colors(self.win.cfg) if k != tuple(c)])

    def _menu(self, at, c):
        m = QMenu(self)
        m.addAction(_t("Usuń z palety"), lambda: self.remove(c))
        m.exec(at)

    def _store(self, C):
        self.win.cfg["paleta"] = [list(c) for c in C]
        self.win._save_cfg()
        for p in self.win.palettes:
            p.fill()
