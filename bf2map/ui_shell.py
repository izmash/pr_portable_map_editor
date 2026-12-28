"""Wspólne elementy okna: ikony, zwijane ustawienia, ekran startowy, wyszukiwarka i dział „Na koniec”."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QRectF, QSize, QStringListModel, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QCompleter, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
    QPushButton, QSlider, QTextEdit, QToolButton, QToolTip, QVBoxLayout, QWidget)

from shiboken6 import isValid

from . import keys, updates
from .ext import Ext

BLUE = "#2f7dd1"
STYLE = f"""
QCheckBox::indicator {{width: 13px; height: 13px; border: 1px solid #8a9097; border-radius: 3px;}}
QCheckBox::indicator:unchecked {{background: transparent;}}
QCheckBox::indicator:checked {{background: {BLUE}; border-color: #7fb6ee;}}
QSlider::groove:horizontal {{height: 3px; background: #6b7076; border-radius: 1px;}}
QSlider::sub-page:horizontal {{background: {BLUE}; border-radius: 1px;}}
QSlider::handle:horizontal {{width: 12px; margin: -5px 0; border-radius: 6px; background: #c9ced4;}}
QToolBar {{border: 0; spacing: 2px; padding: 2px;}}
QToolBar QToolButton {{border: 0; border-radius: 4px; padding: 4px 6px;}}
QToolBar QToolButton::menu-indicator {{image: none;}}
QToolBar QToolButton:hover {{background: rgba(127, 140, 155, 60);}}
QToolBar QToolButton:checked {{background: rgba(47, 125, 209, 110);}}
QToolBar#rail QToolButton {{padding: 5px 2px; min-width: 66px;}}
QToolBar#rail QToolButton:checked {{background: {BLUE}; color: white; font-weight: bold;}}
QToolButton#tool {{border: 1px solid rgba(127, 140, 155, 90); border-radius: 4px; padding: 5px 6px;}}
QToolButton#tool:hover {{background: rgba(127, 140, 155, 60);}}
QPushButton#update {{background: {BLUE}; color: white; font-weight: bold; border: none; border-radius: 4px; padding: 3px 12px; margin: 2px 8px;}}
QToolButton#tool:checked {{background: {BLUE}; border-color: {BLUE}; color: white; font-weight: bold;}}
QToolButton#fold {{border: 0; padding: 4px 2px; font-weight: bold;}}
QToolButton#fold:hover {{background: rgba(127, 140, 155, 45);}}
QToolButton#tip {{border: 1px solid #8a9097; border-radius: 3px; font-weight: bold; padding: 0; color: #a9b2bc;}}
QToolButton#tip:hover {{background: {BLUE}; border-color: {BLUE}; color: white;}}
QLabel#head {{font-size: 17px; font-weight: bold;}}
QLabel#hint {{color: #a9b2bc;}}
"""
LIGHT = f"""
QLabel#hint, QToolButton#tip {{color: #4b545e;}}
QToolBar QToolButton:checked {{background: {BLUE}; color: white;}}
QSlider::groove:horizontal {{background: #a4abb3;}}
QSlider::handle:horizontal {{background: #59626c;}}
"""


def dark() -> bool:
    """Whether Windows shows programs in the dark theme."""
    return QApplication.palette().color(QPalette.Window).lightness() < 128


def style() -> str:
    return STYLE + ("" if dark() else LIGHT)


def amber() -> str:
    """Orange that can be read on the present background."""
    return "#ffb347" if dark() else "#b04e00"

ICONS = {
    "Terrain": "M2 19 L9 7 L13 13 L16 9 L22 19 Z",
    "Ground": "M20 3 L11 12 M11 12 a3.5 3.5 0 0 0 -4 4 c0 2 -2 3 -4 3 c3 3 10 3 10 -2 a3.5 3.5 0 0 0 -2 -5",
    "Roads": "M8 3 L4 21 M16 3 L20 21 M12 3 v3.5 M12 10 v3.5 M12 17 v4",
    "Fields": "M12 22 V7 M12 7 c-2 -1 -2 -3 0 -5 c2 2 2 4 0 5 M12 12 c-4 0 -5 -2 -5 -5 c3 0 5 2 5 5 c0 -3 2 -5 5 -5 c0 3 -1 5 -5 5 "
            "M12 18 c-4 0 -5 -2 -5 -5 c3 0 5 2 5 5 c0 -3 2 -5 5 -5 c0 3 -1 5 -5 5",
    "Plants": "M12 22 v-5 M12 2 L6 10 h3 L5 17 h14 L15 10 h3 Z",
    "Objects": "M3 11 L12 4 L21 11 M5 10 V20 H19 V10 M10 20 v-6 h4 v6",
    "Moving": "M3 21 V3 h9 v18 Z M9 12 v1 M15 12 h6 M18.5 9 l3 3 l-3 3",
    "Gameplay": "M5 22 V3 M5 4 h14 l-3 4 l3 4 H5",
    "Sounds": "M3 9 h4 l5 -4 v14 l-5 -4 H3 Z M15.5 9 a4 4 0 0 1 0 6 M18 6 a8.5 8.5 0 0 1 0 12",
    "Finish": "M12 3 a9 9 0 1 0 .01 0 M8 12 l3 3 l5 -6",
    "nowa": "M12 5 v14 M5 12 h14", "otworz": "M3 6 h6 l2 2 h10 v11 H3 Z",
    "zapisz": "M4 4 h13 l3 3 v13 H4 Z M8 4 v5 h7 V4 M8 20 v-7 h8 v7",
    "cofnij": "M9 5 L4 10 l5 5 M4 10 h10 a5 5 0 0 1 0 10 h-4", "ponow": "M15 5 l5 5 l-5 5 M20 10 h-10 a5 5 0 0 0 0 10 h4",
    "sprawdz": "M10.5 4 a6.5 6.5 0 1 0 .01 0 M15.5 15.5 L21 21",
    "minimapa": "M3 6 l6 -2 l6 2 l6 -2 v14 l-6 2 l-6 -2 l-6 2 Z M9 4 v14 M15 6 v14",
    "lista": "M4 6 h16 M4 12 h16 M4 18 h16", "kafelki": "M4 4 h6 v6 H4 Z M14 4 h6 v6 h-6 Z M4 14 h6 v6 H4 Z M14 14 h6 v6 h-6 Z",
    "gora": "M12 3 v12 M7 10 l5 5 l5 -5 M4 20 h16", "siatka": "M4 4 h16 v16 H4 Z M4 12 h16 M12 4 v16",
    "trawa": "M12 21 C12 13 11 8 8 3 M12 21 C13 14 15 10 19 7 M12 21 C10 16 8 13 4 11 M3 21 h18",
    "zolnierz": "M12 2.5 a2.3 2.3 0 1 0 .01 0 M12 7.5 v7 M12 14.5 l-3.5 7 M12 14.5 l3.5 7 M6.5 13 l5.5 -5 l5.5 4",
    "swiatlo": "M12 7.5 a4.5 4.5 0 1 0 .01 0 M12 1.5 v2.5 M12 20 v2.5 M1.5 12 H4 M20 12 h2.5 M4.6 4.6 l1.7 1.7 M17.7 17.7 l1.7 1.7 "
               "M4.6 19.4 l1.7 -1.7 M17.7 6.3 l1.7 -1.7",
    "widok": "M2 12 c5 -8 15 -8 20 0 c-5 8 -15 8 -20 0 M12 9 a3 3 0 1 0 .01 0"}


def icon(name: str, color: str = "", on: str = "#ffffff") -> QIcon:
    """Ikona rysowana kreską, jasna albo ciemna zależnie od motywu; po włączeniu przycisku biała, wyłączona przygaszona."""
    out = QIcon()
    color = color or ("#d5dae0" if dark() else "#262c33")
    for c, mode, state in ((color, QIcon.Normal, QIcon.Off), (on, QIcon.Normal, QIcon.On), ("#6d737a" if dark() else "#a0a7af", QIcon.Disabled, QIcon.Off)):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{ICONS[name]}" fill="none" stroke="{c}" '
               'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>')
        px = QPixmap(64, 64)
        px.fill(Qt.transparent)
        p = QPainter(px)
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, 64, 64))
        p.end()
        out.addPixmap(px, mode, state)
    return out


_KEYS = re.compile(r"(Ctrl \+ (?:klik|przeciąganie|click|drag|wheel|D\b)|Shift \+ (?:kółko|wheel)|Kółko z Ctrl|Ctrl\+\w|[zZ] Ctrl|[wW]ith Ctrl|"
                   r"\bShift\b|\bEnter\b|\bEsc\b|\bDelete\b|\bBackspace\b|\bPageUp\b|\bPageDown\b|[Dd]wuklik\b|[Dd]ouble-click\b|"
                   r"\bSpacja\b|\bSpace\b|[Pp]rzecinek i kropka|[Cc]omma and period)")


def bold_keys(text: str) -> str:
    return _KEYS.sub(r"<b>\1</b>", text)


def fit(w: QListWidget, lo: int = 3, hi: int = 8) -> None:
    """Lista tak wysoka, jak trzeba, ale nie wyższa niż hi wierszy."""
    h = max(w.sizeHintForRow(0), 17)
    w.setFixedHeight(int(h * min(max(w.count(), lo), hi)) + 2 * w.frameWidth() + 2)


class Tip(QToolButton):
    """A small square question mark. Pointing at it or clicking it shows the explanation, which otherwise would take up the panel."""

    def __init__(self, words: str = ""):
        super().__init__(text="?", objectName="tip", focusPolicy=Qt.NoFocus, cursor=Qt.WhatsThisCursor)
        self.setFixedSize(17, 17)
        self.clicked.connect(self.show_words)
        self.tell(words)

    def tell(self, words: str) -> None:
        self.words = words
        self.setAccessibleDescription(re.sub("<[^>]+>", "", words))
        if self.parentWidget() or not words:            # without a parent it would open as a window
            self.setVisible(bool(words))

    def show_words(self) -> None:
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 2)), f"<div style='width: 320px'>{self.words}</div>", self, self.rect(), 120000)

    def enterEvent(self, e):
        super().enterEvent(e)
        self.show_words()


def beside(w: QWidget, tip: Tip | str) -> QWidget:
    """The widget with a question mark at its right."""
    out = QWidget()
    lay = QHBoxLayout(out)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(5)
    lay.addWidget(w)
    lay.addWidget(tip if isinstance(tip, Tip) else Tip(tip), 0, Qt.AlignVCenter)
    if isinstance(w, QLabel):
        lay.addStretch(1)
    return out


class Fold(QWidget):
    """Ustawienia zwinięte pod nagłówkiem. Pamięta, czy były rozwinięte."""

    def __init__(self, win, title: str, body: QWidget, tip: Tip | None = None):
        super().__init__()
        self.win, self.title, self.body = win, title, body
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.head = QToolButton(text=title, checkable=True, objectName="fold", toolButtonStyle=Qt.ToolButtonTextBesideIcon)
        self.head.setSizePolicy(self.head.sizePolicy().Policy.Expanding, self.head.sizePolicy().Policy.Fixed)
        self.head.toggled.connect(self._toggle)
        lay.addWidget(beside(self.head, tip) if tip else self.head)
        lay.addWidget(body)
        self._show(title in win.cfg.get("unfolded", []))

    def _show(self, on):
        self.head.blockSignals(True)
        self.head.setChecked(on)
        self.head.blockSignals(False)
        self.head.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self.body.setVisible(on)

    def _toggle(self, on):
        self._show(on)
        s = [t for t in self.win.cfg.get("unfolded", []) if t != self.title] + ([self.title] if on else [])
        self.win.cfg["unfolded"] = s
        self.win._save_cfg()

    def mark(self, on: bool) -> None:
        """Zaznacza, że w środku jest włączone coś, co działa także po zwinięciu."""
        self.head.setText(self.title + ("   ● on" if on else ""))
        self.marked = on
        self.head.setStyleSheet("color: " + amber() if on else "")


class Pages(QWidget):
    """Strony ustawień jedna pod drugą, z których widać jedną. QStackedWidget zostawiał wysokość najwyższej strony."""

    def __init__(self):
        super().__init__()
        self.lay, self.now, self.all = QVBoxLayout(self), 0, []
        self.lay.setContentsMargins(0, 0, 0, 0)

    def addWidget(self, w):
        self.all.append(w)
        self.lay.addWidget(w)
        w.setVisible(len(self.all) == 1)

    def indexOf(self, w) -> int:
        return self.all.index(w)

    def setCurrentIndex(self, i):
        self.now = i
        for k, w in enumerate(self.all):
            w.setVisible(k == i)


class NoWheel(QObject):
    """Kółko nad polem przewija panel, a nie zmienia przypadkiem wartości."""

    def eventFilter(self, w, e):
        if e.type() == QEvent.Wheel and not w.hasFocus():
            e.ignore()
            return True
        return False

    def cover(self, root: QWidget) -> None:
        for kind in (QAbstractSpinBox, QComboBox, QSlider):
            for w in root.findChildren(kind):
                w.setFocusPolicy(Qt.StrongFocus)
                w.installEventFilter(self)


class FlyKeys(QObject):
    """W A S D fly over the map also after a click in the panel. Without it the keys would go to the list or number clicked last."""

    def __init__(self, win):
        super().__init__(win)
        self.win, self.on = win, None
        QApplication.instance().focusChanged.connect(self.moved)

    def moved(self, old, new) -> None:
        if old is not None and old is self.on and isValid(old):
            old.removeEventFilter(self)
        self.on = None
        if isinstance(new, QWidget) and new is not self.win.view and new.window() is self.win:
            self.win.view._keys.clear()                     # a key still held comes back with its repeats
            new.installEventFilter(self)
            self.on = new

    @staticmethod
    def wants(w, e) -> bool:
        """Whether the widget needs this key itself."""
        if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)) or isinstance(w, QComboBox) and w.isEditable():
            return True
        return isinstance(w, (QAbstractSpinBox, QComboBox, QAbstractItemView, QSlider)) and not Qt.Key_A <= keys.pressed(e) <= Qt.Key_Z

    def eventFilter(self, w, e):
        if e.type() == QEvent.KeyPress:
            return not self.wants(w, e) and self.win.view.fly_key(e)
        if e.type() == QEvent.KeyRelease:
            self.win.view.keyReleaseEvent(e)
        return False


def plain(t: str) -> str:
    """Małe litery bez ogonków."""
    return "".join(c for c in unicodedata.normalize("NFD", t.lower().replace("ł", "l")) if not unicodedata.combining(c))


class Search(QLineEdit):
    """Szuka narzędzi i poleceń po nazwie i opisie, także bez polskich znaków."""

    def __init__(self, items):
        """items: [(napis, dodatkowe słowa, funkcja)]"""
        super().__init__(placeholderText="Search tools (Ctrl+F)", clearButtonEnabled=True)
        self.items = [(t, plain(t), plain(t + " " + w), fn) for t, w, fn in items]
        self.setFixedWidth(230)
        self.names = QStringListModel(self)
        c = QCompleter(self.names, self)
        c.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        c.setMaxVisibleItems(12)
        c.activated.connect(self.run)
        c.popup().setMinimumWidth(380)
        self.setCompleter(c)
        self.textEdited.connect(self.look)
        self.returnPressed.connect(lambda: self.run(self.names.stringList()[0]) if self.text() and self.names.stringList() else None)

    def found(self, text: str) -> list[str]:
        words = plain(text).split()
        hit = [(sum(w not in name for w in words), i, t) for i, (t, name, all_, _) in enumerate(self.items) if all(w in all_ for w in words)]
        return [t for _, _, t in sorted(hit)]

    def look(self, text):
        self.names.setStringList(self.found(text) if text.strip() else [])
        if text.strip():
            self.completer().complete()

    def run(self, name):
        fn = next((fn for t, _, _, fn in self.items if t == name), None)
        QTimer.singleShot(0, self.clear)
        self.names.setStringList([])
        if fn:
            fn()


class StartPage(QWidget):
    """Zakrywa pusty widok, dopóki nie ma otwartej mapy."""

    def __init__(self, win):
        super().__init__(win.view)
        self.win = win
        self.setAutoFillBackground(True)
        out = QVBoxLayout(self)
        out.addStretch(2)
        row = QHBoxLayout()
        out.addLayout(row)
        out.addStretch(3)
        box = QWidget()
        box.setFixedWidth(560)
        row.addStretch(1), row.addWidget(box), row.addStretch(1)
        lay = QVBoxLayout(box)
        lay.setSpacing(8)
        t = QLabel(alignment=Qt.AlignLeft)
        t.setPixmap(QIcon(str(Path(__file__).parent / "icon" / "excavator.ico")).pixmap(QSize(72, 72)))
        lay.addWidget(t)
        t = QLabel("PR Portable Map Editor")
        t.setStyleSheet("font-size: 24px; font-weight: bold")
        lay.addWidget(t)
        lay.addWidget(QLabel("Version {0}".format(updates.current()), objectName="hint"))
        lay.addSpacing(8)
        for name, text, tip, fn in (
                ("minimapa", "New map from a real place", ("You enter coordinates or a Google Maps link. Terrain, "
                                                                     "imagery and roads are downloaded for you."),
                 lambda: win.new_map(False)),
                ("Terrain", "New map from a heightmap", "From a .raw, .png or .tif file.", lambda: win.new_map(True)),
                ("nowa", "New blank map", "A level plain that you sculpt from scratch.", win.new_blank),
                ("otworz", "Open an existing map", "You choose the map folder in levels.", win.open_dialog)):
            b = QPushButton(icon(name), "  " + text)
            b.setProperty("pic", name)
            b.setIconSize(QSize(26, 26))
            b.setStyleSheet("text-align: left; padding: 10px; font-size: 15px; font-weight: bold")
            b.clicked.connect(lambda _=0, fn=fn: fn())
            n = QLabel(tip, objectName="hint")
            n.setContentsMargins(12, 0, 0, 6)
            lay.addWidget(b)
            lay.addWidget(n)
        self.recent = QVBoxLayout()
        lay.addLayout(self.recent)
        win.view.installEventFilter(self)
        self.fill()
        self.resize(win.view.size())

    def eventFilter(self, w, e):
        if e.type() == QEvent.Resize:
            self.resize(e.size())
        return False

    def fill(self):
        while self.recent.count():
            q = self.recent.takeAt(0).widget()
            if q:
                q.deleteLater()
        if not self.win.crops:
            self.recent.addWidget(QLabel("No Project Reality files found in {0}.".format(self.win.mod), wordWrap=True, styleSheet="color: " + amber()))
            self.recent.addWidget(QPushButton("Choose the mod folder (mods/pr_repo)…", clicked=lambda: self.win.choose_mod()))
        R = self.win.recent()
        if R:
            t = QLabel("Recently opened")
            t.setStyleSheet("font-weight: bold; margin-top: 8px")
            self.recent.addWidget(t)
        for p in R:
            where = "\\".join(p.parent.parts[-2:])         # osobno, bo Python 3.11 nie zna \\ wewnątrz f-stringa
            b = QPushButton(f"{p.name}    (…\\{where})", flat=True, toolTip=str(p),
                            clicked=lambda _=0, p=p: self.win.open_recent(p))
            b.setStyleSheet("text-align: left; padding: 5px 10px")
            b.setCursor(Qt.PointingHandCursor)
            self.recent.addWidget(b)


class FinishTools(Ext):
    """Ostatni etap: to, co robi się raz, gdy mapa jest gotowa."""
    SECTION = "Finish"
    TOOLS = [("finish", "Finish the map", ("What remains when terrain, objects and gameplay are ready. Go through the steps "
                                             "in order."))]

    def build(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        e = self.win.ext
        for i, (title, text, B) in enumerate((
                ("Sky and light", "Sun, fog, water colour. You can take ready settings from another PR map.",
                 [("Sky, sun, fog and water…", lambda: e[2].open()), ("Show or hide shadows", lambda: self.win.a_shade.trigger())]),
                ("Map check", "Looks for objects in the air and on roads, flag errors, missing files.",
                 [("Check map…", lambda: e[0].check()), ("Profiler: what costs the most…", self.profile)]),
                ("Reflections", "Environment maps for windows, vehicles and water: placed evenly and generated here.",
                 [("Reflections…", self.reflections)]),
                ("Minimap", "View from above or a topographic map, with the PR grid.", [("Minimap…", lambda: e[3].open())]),
                ("Saving and compiling", ("Saving also compiles what has changed: terrain, ground textures, trees and grass. "
                                          "Previous versions of the files go to the backups."),
                 [("Save map", self.win.save), ("Save selected parts…", self.win.save_as_parts),
                  ("Compile everything…", lambda: self.win.save_as_parts(True)), ("Show map folder", self.folder)]),
                ("Lightmaps", "The shadows in the game. Bake them after changing buildings, terrain or the sun.",
                 [("Bake shadows…", self.lightmaps), ("Show or hide baked lightmaps", lambda: self.win.a_baked.trigger())]),
                ("Once more here", ("If you saved the map in BF2Editor, open it in this program and save it again. BF2Editor may remove "
                                    "the junctions and fields entries from Init.con, and this save restores them."), []),
                ("Pack for players", ("Makes the archives of a finished PR map, together with the custom objects it uses, ready to copy to "
                                      "mods/pr/levels."), [("Pack map for the game…", self.pack)]))):
            f = QFrame()
            v = QVBoxLayout(f)
            v.setContentsMargins(2, 4, 2, 4)
            v.addWidget(beside(QLabel(f"<b>{i + 1}. {title}</b>"), text))
            for t, fn in B:
                v.addWidget(QPushButton(t, clicked=lambda _=0, fn=fn: fn()))
            lay.addWidget(f)
        lay.addStretch(1)
        return w

    def reflections(self):
        from .ui_envmaps import EnvDialog
        if not self.lv:
            self.say("First open or create a map")
        elif self.win.ext[0].lib is None:
            self.say("Object models are still loading")
        else:
            self.dlg = EnvDialog(self.win)
            self.dlg.show()

    bake_dlg = None

    def stop(self):
        w = self.bake_dlg and self.bake_dlg.worker
        if w:
            w.requestInterruption()
            w.wait()

    def lightmaps(self):
        from .ui_bake import BakeDialog
        if not self.lv:
            self.say("First open or create a map")
        elif self.win.ext[0].lib is None:
            self.say("Object models are still loading")
        else:
            if self.bake_dlg is None:
                self.bake_dlg = BakeDialog(self.win)
            self.bake_dlg.show()
            self.bake_dlg.raise_()

    def profile(self):
        from .ui_profile import ProfileDialog
        if not self.lv:
            self.say("First open or create a map")
        elif self.win.ext[0].lib is None:
            self.say("Object models are still loading")
        else:
            self.prof_dlg = ProfileDialog(self.win)
            self.prof_dlg.show()
            self.prof_dlg.look()

    def pack(self):
        from .ui_release import PackDialog
        if not self.lv:
            self.say("First open or create a map")
        elif self.win.ext[0].lib is None:
            self.say("Object models are still loading")
        elif not self.win.dirty or self.win.save():         # what is packed is what is on the disk
            self.pack_dlg = PackDialog(self.win)
            self.pack_dlg.show()
            self.pack_dlg.look()

    def problems(self):
        from . import envmaps
        from .objects import Problem
        objs = [o for o in self.win.ext[0].objs if envmaps.is_env(o)] if self.lv else []
        n = envmaps.missing(self.lv, objs)
        from . import water
        W = [Problem("Water", o.name + (": the game does not show it, because it was dry here when the shadows were baked. Finish > Bake shadows corrects it" if dry
                                         else ": has no lightmap in this place yet, so the game may show it differently. Finish > Bake shadows makes it"), o.x, o.z, i)
             for i, dry in (water.unseen(self.lv.path, self.win.ext[0].objs) if self.lv else ()) for o in [self.win.ext[0].objs[i]]]
        return W + ([Problem("Reflections", f"{n} of {len(objs)} environment maps have no picture from where they stand. Finish > Reflections generates them", objs[0].x, objs[0].z)] if n else [])

    def folder(self):
        if self.lv and Path(self.lv.path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.lv.path)))
        else:
            self.say("The map has no folder yet. Save it first.")


def group(title: str, actions) -> QGroupBox:
    """Ramka z poleceniami dla całej mapy."""
    b = QGroupBox(title)
    v = QVBoxLayout(b)
    for t, fn in actions:
        v.addWidget(QPushButton(t, clicked=lambda _=0, fn=fn: fn()))
    return b
