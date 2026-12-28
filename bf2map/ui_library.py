"""The list of objects to choose from: search, folders of the mod as on the disk, and either a list or a grid of pictures."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .ui_shell import BLUE, icon

ALL, HERE, EFFECTS = "", "*", "!"
MOST = 800                                              # as many are shown at once
PIC = 168, 112                                          # size of a picture in the grid
BIG = 230, 125
# szablony mają angielskie nazwy, a szuka się po polsku
WORDS = {"dom": "house", "płot": "fence", "mur": "wall", "ściana": "wall", "beczk": "barrel", "skrzyni": "crate",
         "kamie": "rock", "skał": "rock", "work": "sandbag", "most": "bridge", "kości": "church", "stodoł": "barn",
         "lamp": "lamp", "latarni": "lamp", "słup": "pole", "wrak": "wreck", "namiot": "tent", "sian": "hay",
         "bunkier": "bunker", "dym": "smoke", "ogie": "fire", "drut": "wire", "znak": "sign", "szop": "shed",
         "wież": "tower", "kontener": "container", "gruz": "rubble", "drzew": "tree", "krzak": "bush", "żywopłot": "hedge",
         "okno": "window", "drzwi": "door", "schod": "stair", "brama": "gate", "stół": "table", "krzesł": "chair",
         "opon": "tire", "śmie": "trash", "grob": "grave", "pociąg": "train", "tory": "rail", "studni": "well",
         "garaż": "garage", "szkoł": "school", "fabryk": "factory", "magazyn": "warehouse", "sklep": "shop"}


def _mask(text: str):
    """Funkcja sprawdzająca nazwę: wszystkie słowa, także polskie odpowiedniki."""
    alts = []
    for w in text.lower().split():
        alts.append([w] + [en for pl, en in WORDS.items() if w.startswith(pl) or (len(w) > 2 and pl.startswith(w))])
    return lambda s: all(any(a in s for a in q) for q in alts)


def folder(t) -> str:
    """Folder of the object below “objects”, without the one that is only named after it: water, staticobjects/pr/trench…"""
    p = [q for q in t.run.lower().replace("\\", "/").split("/")[:-1] if q]
    if p and p[0] == "objects":
        p = p[1:]
    if p and p[-1] == t.name.lower():
        p = p[:-1]
    return "/".join(p) or "other"


def is_effect(t) -> bool:
    return t.type == "effectbundle" or t.name.lower().startswith(("ambstat", "amdstat"))


def two_lines(fm, name: str, w: int) -> list[str]:
    """The name broken after an underscore when it is too long for one line."""
    if fm.horizontalAdvance(name) <= w:
        return [name]
    n = next((i for i in range(len(name), 1, -1) if fm.horizontalAdvance(name[:i]) <= w), 1)
    k = name.rfind("_", 1, n) + 1
    n = k if k > n // 3 else n
    return [name[:n], fm.elidedText(name[n:], Qt.ElideMiddle, w)]


class _Cells(QStyledItemDelegate):
    def __init__(self, box):
        super().__init__(box.items)
        self.box = box

    def sizeHint(self, o, i):
        return self.box.items.gridSize() if self.box.grid else super().sizeHint(o, i)

    def paint(self, p, o, i):
        if not self.box.grid:
            return super().paint(p, o, i)
        r, name = o.rect.adjusted(3, 3, -3, -3), i.data(Qt.UserRole)
        on = bool(o.state & QStyle.State_Selected)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(BLUE) if on else QColor(127, 140, 155, 60 if o.state & QStyle.State_MouseOver else 28))
        p.drawRoundedRect(r, 4, 4)
        f = p.font()
        f.setPointSizeF(max(f.pointSizeF() - 1, 7))
        p.setFont(f)
        fm = p.fontMetrics()
        q = QRect(r.x() + 3, r.y() + 3, r.width() - 6, r.height() - 2 * fm.height() - 9)
        px = self.box.pics.get(name.lower())
        p.setPen(QColor("white") if on else o.palette.text().color())
        if px:
            s = px.size().scaled(q.size(), Qt.KeepAspectRatio)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRect(q.center().x() - s.width() // 2, q.center().y() - s.height() // 2, s.width(), s.height()), px)
        else:
            p.drawText(q, Qt.AlignCenter, "…" if px is None else "no model")
        for k, t in enumerate(two_lines(fm, name, r.width() - 6)):
            p.drawText(QRect(r.x(), q.bottom() + 3 + k * fm.height(), r.width(), fm.height()), Qt.AlignCenter, t)
        p.restore()


class Library(QWidget):
    changed = Signal()                                  # another object is chosen
    used = Signal()                                     # double click

    def __init__(self, win, tall: bool = False):
        super().__init__()
        self.win, self.tall = win, tall
        self.lib = self.view = None
        self.all, self.here, self.pics, self.want, self.at = [], (lambda: ()), {}, "", ALL
        self.grid = bool(win.cfg.get("library_grid"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit(placeholderText="Search, e.g. house, fence, sandbag", clearButtonEnabled=True)
        self.search.textChanged.connect(self.fill)
        row = QHBoxLayout()
        row.setSpacing(3)
        row.addWidget(self.search, 1)
        g = QButtonGroup(self)
        self.modes = []
        for k, (i, tip) in enumerate((("lista", "List of names"), ("kafelki", "Grid of pictures"))):
            b = QToolButton(checkable=True, checked=self.grid == bool(k), icon=icon(i), toolTip=tip, objectName="tool", focusPolicy=Qt.NoFocus)
            b.clicked.connect(lambda _=0, k=k: self.show_grid(bool(k)))
            g.addButton(b), row.addWidget(b), self.modes.append(b)
        lay.addLayout(row)
        self.path = QToolButton(checkable=True, objectName="tool", icon=icon("otworz"), toolButtonStyle=Qt.ToolButtonTextBesideIcon,
                                toolTip="Shows or hides the folders of the mod", focusPolicy=Qt.NoFocus)
        self.path.setSizePolicy(self.path.sizePolicy().Policy.Ignored, self.path.sizePolicy().Policy.Fixed)
        self.path.toggled.connect(self._unfold)
        lay.addWidget(self.path)
        self.tree = QTreeWidget(headerHidden=True, uniformRowHeights=True, indentation=14, visible=False)
        self.tree.setFixedHeight(190)
        self.tree.currentItemChanged.connect(lambda i, _: i and self.go(i.data(0, Qt.UserRole)))
        lay.addWidget(self.tree)
        self.items = QListWidget(mouseTracking=True)
        self.items.setItemDelegate(_Cells(self))
        self.items.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.items.currentRowChanged.connect(self._picked)
        self.items.itemDoubleClicked.connect(lambda _: self.used.emit())
        self.items.verticalScrollBar().valueChanged.connect(lambda _: self.timer.start())
        lay.addWidget(self.items, 1)
        self.count = QLabel(objectName="hint", wordWrap=True)
        lay.addWidget(self.count)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedHeight(BIG[1] + 7)
        lay.addWidget(self.pic)
        self.timer = QTimer(self, interval=60, timeout=self._draw)
        self._mode()
        self._name_path()

    # ---- what there is
    def set(self, lib, view, all_, here) -> None:
        """New contents: templates in the order of the list and a function giving the names that stand on the map."""
        self.lib, self.view, self.all, self.here, self.pics = lib, view, list(all_), here, {}
        self.where = {t.name.lower(): folder(t) for t in self.all}
        n = Counter()
        for f in self.where.values():
            p = f.split("/")
            n.update("/".join(p[:k + 1]) for k in range(len(p)))
        self.tree.blockSignals(True)
        self.tree.clear()
        self.nodes = {}
        for t, k in (("All, most used on PR maps first", ALL), ("Already on this map", HERE), ("Effects (smoke, fire…)", EFFECTS)):
            self.nodes[k] = QTreeWidgetItem(self.tree, [t])
            self.nodes[k].setData(0, Qt.UserRole, k)
        for f in sorted(n, key=lambda f: f.split("/")):
            up, _, name = f.rpartition("/")
            i = self.nodes[f] = QTreeWidgetItem(self.nodes[up] if up else self.tree, [f"{name} ({n[f]})"])
            i.setData(0, Qt.UserRole, f)
        self.tree.blockSignals(False)
        self.at = self.at if self.at in self.nodes else ALL
        self._mark()
        self.fill()

    def _mark(self) -> None:
        self.tree.blockSignals(True)
        if i := self.nodes.get(self.at):
            self.tree.setCurrentItem(i)
        self.tree.blockSignals(False)
        self._name_path()

    def _name_path(self) -> None:
        t = {ALL: "All folders", HERE: "Already on this map", EFFECTS: "Effects (smoke, fire…)"}.get(self.at) or self.at.replace("/", " › ")
        self.path.setText(t + ("   ▴" if self.path.isChecked() else "   ▾"))

    def _unfold(self, on: bool) -> None:
        self.tree.setVisible(on)
        self._name_path()

    def go(self, key: str) -> None:
        """Shows one folder with everything below it."""
        if key != self.at and key in getattr(self, "nodes", {}):
            self.at = key
            self._mark()
            self.fill()

    def _pool(self) -> list:
        k = self.at
        if k == HERE:
            n = {q.lower() for q in self.here()}
            return [t for t in self.all if t.name.lower() in n]
        if k == EFFECTS:
            return [t for t in self.all if is_effect(t)]
        return [t for t in self.all if (self.where[t.name.lower()] + "/").startswith(k + "/")] if k else self.all

    def fill(self, *_) -> None:
        if self.lib is None:
            return
        text, note = self.search.text().strip(), ""
        ok = _mask(text)
        find = lambda pool: ([t for t in pool if ok(t.name.lower())] or [t for t in pool if ok(self.where[t.name.lower()])]) if text else pool
        hit = find(self._pool())
        if not hit and text and self.at != ALL and (hit := find(self.all)):
            note = "Nothing in this folder. In all folders: "
        cur = self.name()
        self.items.blockSignals(True)
        self.items.clear()
        for t in hit[:MOST]:
            i = QListWidgetItem(t.name)
            i.setData(Qt.UserRole, t.name)
            i.setToolTip(t.name + "\n" + t.run)
            self.items.addItem(i)
        self.items.setCurrentRow(next((i for i, t in enumerate(hit[:MOST]) if t.name == cur), 0))
        self.items.blockSignals(False)
        self.found = note + f"{len(hit)} objects" + (f", showing the {MOST} most common" if len(hit) > MOST else "")
        self.count.setText(self.found)
        self._picked()

    def name(self) -> str | None:
        i = self.items.currentItem()
        return i.data(Qt.UserRole) if i else None

    def choose(self, name: str) -> bool:
        """Selects this object, whatever folder and search are set."""
        t = next((t for t in self.all if t.name.lower() == name.lower()), None)
        self.search.clear()
        self.go(ALL)
        if t is None:
            return False
        if self.all.index(t) >= MOST:
            self.search.setText(t.name)
        for i in range(self.items.count()):
            if self.items.item(i).data(Qt.UserRole) == t.name:
                self.items.setCurrentRow(i)
                self.items.scrollToItem(self.items.item(i))
                return True
        return False

    # ---- how it looks
    def show_grid(self, on: bool) -> None:
        self.grid = on
        self.modes[on].setChecked(True)
        self.win.cfg["library_grid"] = on
        self.win._save_cfg()
        self._mode()
        self._picked(tell=False)

    def _mode(self) -> None:
        w, on = self.items, self.grid
        w.setViewMode(QListView.IconMode if on else QListView.ListMode)
        w.setMovement(QListView.Static)
        w.setResizeMode(QListView.Adjust)
        w.setWrapping(on)
        w.setUniformItemSizes(True)
        self.pic.setVisible(not on)
        h = QApplication.primaryScreen().availableGeometry().height() if QApplication.primaryScreen() else 900
        if self.tall:
            w.setMinimumHeight(min(int(h * 0.45), 460) if on else 260)
        else:
            w.setFixedHeight(min(max(int(h * 0.42), 300), 640) if on else 150)
        self._cells()

    def columns(self) -> int:
        w = self.items.viewport().width()
        return max(w // 175, 3) if w >= 330 else 2

    def _cells(self) -> None:
        w = self.items
        if not self.grid:
            w.setGridSize(QSize())
            return
        c = max((w.viewport().width() - 2) // self.columns(), 60)
        fm = w.fontMetrics()
        w.setGridSize(QSize(c, int((c - 12) * PIC[1] / PIC[0]) + 2 * fm.height() + 15))
        w.verticalScrollBar().setSingleStep(40)
        self.timer.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._cells)               # the list gets its own width only after this

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()

    # ---- pictures
    def _picked(self, *_, tell=True) -> None:
        self.want = self.name() or ""
        self.pic.setText("…" if self.want else "")
        self.count.setText(getattr(self, "found", ""))
        self.timer.start()
        if tell:
            self.changed.emit()

    def _picture(self, name: str, w: int, h: int):
        """A pixmap, False when there is nothing to show, None while it is loading."""
        q = self.view.thumbnail(name, w, h)
        if q is None:
            return None
        if self.lib.bounds(name) is None:
            q = self.view.effect_picture(name, w, h)
        return QPixmap.fromImage(q) if q else False

    def seen(self) -> list[str]:
        """Names in the visible part of the grid."""
        w, g = self.items, self.items.gridSize()
        if g.height() <= 0:
            return []
        c, y = max(w.viewport().width() // g.width(), 1), w.verticalScrollBar().value()
        return [w.item(i).data(Qt.UserRole).lower() for i in range(y // g.height() * c, min(((y + w.viewport().height()) // g.height() + 1) * c, w.count()))]

    def _draw(self) -> None:
        if self.lib is None or self.view is None or not self.isVisible():
            self.timer.stop()
            return
        busy, name = False, self.want.lower()
        if self.grid:
            new = False
            for n in [n for n in self.seen() if n not in self.pics][:6]:        # a few at a time, so that scrolling does not queue hundreds
                p = self._picture(n, *PIC)
                busy = True
                if p is not None:
                    self.pics[n] = p
                    new = True
            if new:
                self.items.viewport().update()
        if name:
            if self.grid and name not in self.pics:
                busy = busy or name in self.seen()
            else:
                p = True if self.grid else self._picture(name, *BIG)
                b = self.lib.bounds(name)
                d = b[1] - b[0] if b is not None else None
                size = "{0:.1f} × {1:.1f} m, height {2:.1f} m".format(d[0], d[2], d[1]) if d is not None else ""
                if self.grid:
                    self.count.setText(self.found + (f"\n{self.want}: {size}" if size else ""))
                elif p is None:
                    busy = True
                elif p is False:
                    self.pic.setText("Effect without a model.\nIt will be marked with a point on the map." if name in self.lib.templates else "No model")
                else:
                    if size:
                        q = QPainter(p)
                        q.setPen(QColor(235, 235, 235))
                        q.drawText(p.rect().adjusted(5, 3, -5, -3), Qt.AlignBottom | Qt.AlignLeft, size)
                        q.end()
                    self.pic.setPixmap(p)
        if not busy:
            self.timer.stop()
