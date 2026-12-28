"""Narzędzia dźwięków otoczenia."""
from __future__ import annotations

import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QProcess, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout, QWidget)

from . import minimap, sounds as sd
from .ext import Ext
from .ui_ambient import Ambient
from .ui_shell import beside

HOT, COLD = (1, .85, .1, 1), (.45, .8, 1, 1)
DEFAULT = {"water": ("common/sound/levelambients/dragon_valley/small_river_1.ogg", 45, .5),
           "forest": ("common/sound/levelambients/dragon_valley/forest_2.ogg", 120, .4),
           "open ground": ("common/sound/levelambients/korengal_field.ogg", 150, .3)}


class SoundTools(Ext):
    PART = "sounds"
    SECTION, KEY = "Sounds", "sound"
    TOOLS = [("snd", "Select / move", ("Click selects a sound, dragging moves it. Ctrl + wheel changes the range, "
                                               "Delete removes.")),
             ("sndadd", "Add sound", "Choose a sound from the list and click the place. Drag to set the range.")]

    def __init__(self, win):
        self.text, self.s, self.saved, self.sel, self.mv, self.filling = "", (), (), None, None, False
        self.player, self.ambient = None, Ambient(win, self)
        super().__init__(win)

    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        b = self.box_hear = QGroupBox("Listen to the map")
        f = QFormLayout(b)
        self.b_hear = QPushButton("▶ Play what is heard here", checkable=True, clicked=lambda on: self.win.a_sound.setChecked(on),
                                  toolTip="Ambient sounds and the sounds of ambStat effects around the camera, also while walking (M)")
        self.loud = spin(round(self.ambient.volume * 100), 0, 100, 5, 0, "%")
        self.loud.valueChanged.connect(self._loudness)
        self.near = QLabel(objectName="hint", wordWrap=True, alignment=Qt.AlignTop)
        self.near.setMinimumHeight(3 * self.near.fontMetrics().lineSpacing())
        f.addRow(self.b_hear)
        f.addRow("Preview volume", self.loud)
        f.addRow(self.near)
        lay.addWidget(b)
        b = self.box_lib = QGroupBox("Sounds in PR")
        f = QVBoxLayout(b)
        self.find = QLineEdit(placeholderText="Search, e.g. forest, river, city", clearButtonEnabled=True)
        self.find.textChanged.connect(self.fill)
        self.list = QListWidget()
        self.list.setFixedHeight(220)
        self.list.itemDoubleClicked.connect(lambda *_: self.play())
        self.list.currentRowChanged.connect(lambda *_: self.stop())
        h = QHBoxLayout()
        h.addWidget(QPushButton("▶ Listen", clicked=lambda: self.play()))
        h.addWidget(QPushButton("■ Stop", clicked=lambda: self.stop()))
        f.addWidget(self.find), f.addWidget(self.list), f.addLayout(h)
        self.b_use = QPushButton("Swap the selected one for this", clicked=self.swap)
        self.b_bg = QPushButton("Add as background for the whole map", clicked=self.background)
        f.addWidget(self.b_use), f.addWidget(self.b_bg)
        lib = b
        b = QGroupBox("Range and volume")
        f = QFormLayout(b)
        self.info = QLabel(wordWrap=True)
        self.radius, self.volume = spin(50, 1, 5000, 5, 0, " m"), spin(50, 1, 100, 5, 0, "%")
        for q in (self.radius, self.volume):
            q.setKeyboardTracking(False)
            q.valueChanged.connect(self._edited)
        f.addRow(self.info)
        f.addRow("Range", self.radius)
        f.addRow("Volume", self.volume)
        self.b_del = QPushButton("Delete", clicked=lambda: self.delete())
        f.addRow(self.b_del)
        lay.addWidget(b)
        lay.addWidget(lib)
        self.back = QLabel(wordWrap=True)
        lay.addWidget(self.back)
        lay.addWidget(beside(QLabel("Looking for smoke or fire?"), "Smoke, fire and other effects are placed in the Objects section, in the folder “Effects (smoke, fire…)”."))
        lay.addStretch(1)
        return w

    # ---- biblioteka
    def fill(self, *_):
        words = [sd.WORDS.get(q, q) for q in self.find.text().lower().split()]
        F = [f for f in sd.files(self.win.mod) if all(q in f for q in words)]
        now = self.file()
        self.list.clear()
        for f in F:
            self.list.addItem(f.removeprefix("common/sound/").removeprefix("levelambients/"))
            self.list.item(self.list.count() - 1).setData(Qt.UserRole, f)
        self.list.setCurrentRow(F.index(now) if now in F else 0)

    def file(self):
        i = self.list.currentItem()
        return i.data(Qt.UserRole) if i else None

    def play(self):
        f = self.file()
        if not f:
            return
        self.stop()
        self.player = QProcess(self.win)
        self.player.finished.connect(self._played)
        self.player.start(sys.executable, [str(Path(__file__).with_name("play.py")), str(self.win.mod / f), str(self.volume.value() / 100)])

    def _played(self, code, status):
        if status == QProcess.NormalExit and code:
            self.say("This file cannot be played")

    def stop(self):
        p, self.player = self.player, None
        if p is not None:
            p.finished.disconnect(self._played)
            p.kill()
            p.waitForFinished(1000)
            p.deleteLater()

    # ---- the map as it sounds
    def hear(self, on: bool):
        self.b_hear.setChecked(on)
        self.b_hear.setText("■ Stop" if on else "▶ Play what is heard here")
        self.ambient.set_on(on)
        self.near.setText("")

    def _loudness(self, v):
        self.ambient.volume = v / 100
        self.win.cfg["ambient_volume"] = int(v)
        self.win._save_cfg()

    # ---- dane
    def set_level(self, lv, new):
        self.text, s = ("", []) if new else sd.load(lv)
        self.s = self.saved = tuple(s)
        self.sel = None

    def state(self):
        return self.s

    def restore(self, s):
        self.s = s
        self.sel = self.sel if self._get() else None
        self.draw()

    @property
    def dirty(self):
        return self.s != self.saved

    def save(self, bk):
        if self.s == self.saved:
            return ""
        f = self.lv.path / sd.FILE
        now = f.read_bytes().decode("latin-1") if f.exists() else ""
        if now != self.text:                                # plik zmieniony poza programem: moje zmiany na jego nowej wersji
            mine, was = {s.name: s for s in self.s}, {s.name: s for s in self.saved}
            disk = {s.name: s for s in sd.parse(now)}
            disk.update({n: s for n, s in mine.items() if was.get(n) != s})
            self.s = tuple(s for n, s in disk.items() if n in mine or n not in was)
        self.text = sd.save(self.lv, now, list(self.s), bk)
        self.saved = self.s
        return " Sounds: {0}.".format(len(self.s))

    def change(self, s):
        if s != self.s:
            before, self.s = self.s, tuple(s)
            self.push(before)
            self.draw()

    def _get(self):
        return next((s for s in self.s if s.name == self.sel), None)

    def _put(self, new):
        self.s = tuple(new if s.name == new.name else s for s in self.s)

    def problems(self):
        from .objects import Problem
        out = []
        for s in self.s if self.lv else ():
            for f in sd.missing(self.win.mod, self.lv.path, s):
                out.append(Problem("Sounds", "{0}: file {1} is missing".format(s.name, f), *((s.pos[0], s.pos[2]) if s.pos else (0, 0))))
        return out

    # ---- okno
    def select(self, tool):
        self.mv = None
        if not self.list.count():
            self.fill()
        self.draw()

    def leave(self):
        self.view.labels, self.view.marks, self.view.lines = [], [], []
        self.stop()

    def draw(self):
        if not self.active or self.lv is None:
            return
        L, M, T, V = [], [], [], self.view
        for s in self.s:
            if s.pos is None:
                continue
            hot = s.name == self.sel
            c = HOT if hot else COLD
            y = max(s.pos[1], float(self.lv.height_at(s.pos[0], s.pos[2])) + 1)
            M.append((np.array([[s.pos[0], y, s.pos[2]]]), c, 14.0 if hot else 10.0))
            L.append(self.circle(s.pos[0], s.pos[2], s.radius, c if hot else (*COLD[:3], .45)))
            if hot or math.dist((s.pos[0], s.pos[2]), (V.eye[0], V.eye[2])) < 350 or len(self.s) < 40:
                T.append(((s.pos[0], y + 3, s.pos[2]), s.label, c[:3]))
        V.lines, V.marks, V.labels = L, M, T
        V.update()
        self.filling = True
        s = self._get()
        self.b_del.setVisible(s is not None), self.b_use.setVisible(s is not None)
        for q in (self.radius, self.volume):
            q.setEnabled(s is not None or self.tool == "sndadd")
        self.box_lib.setVisible(s is not None or self.tool == "sndadd")
        self.info.setText(f"<b>{s.label}</b><br>{s.name}" if s else "New sound settings" if self.tool == "sndadd" else
                          "Click a sound on the map.")
        if s:
            self.radius.setValue(s.radius), self.volume.setValue(round(s.volume * 100))
        g = [s for s in self.s if s.pos is None]
        self.back.setText("Sounds on the map: {0}. ".format(len(self.s) - len(g)) + ("Background: " + ", ".join(s.label for s in g) if g else "No background sound."))
        self.filling = False

    def _edited(self, *_):
        s = self._get()
        if self.filling or s is None:
            return
        n = sd.moved(s, radius=self.radius.value())
        if round(s.volume * 100) != round(self.volume.value()):
            n = sd.moved(n, volume=round(self.volume.value() / 100, 2))
        if n != s:
            before = self.s
            self._put(n)
            self.push(before)
            self.draw()

    def swap(self):
        s, f = self._get(), self.file()
        if s and f:
            self.change(sd.moved(s, file=f) if q.name == s.name else q for q in self.s)

    def background(self):
        f = self.file()
        if f and self.lv:
            self.change(self.s + (sd.Sound(sd.unique(self.s), f, None, 1000, round(self.volume.value() / 100, 2)),))

    def delete(self):
        s = self._get()
        if s:
            self.sel = None
            self.change(tuple(q for q in self.s if q is not s))

    def _near(self):
        P = [s for s in self.s if s.pos]
        if not P:
            return None
        S, ok = self.view.screen(np.array([(s.pos[0], max(s.pos[1], float(self.lv.height_at(s.pos[0], s.pos[2])) + 1), s.pos[2]) for s in P]))
        q = self.view._last
        d = np.where(ok, np.hypot(S[:, 0] - q.x(), S[:, 1] - q.y()), 1e9)
        return P[int(d.argmin())] if d.min() < 16 else None

    def press(self, x, z, mods):
        if math.isnan(x):
            return
        if self.tool == "sndadd":
            f = self.file()
            if not f:
                return
            before = self.s
            s = sd.Sound(sd.unique(self.s), f, tuple(round(float(v), 3) for v in self.ground(x, z, 2)), self.radius.value(),
                         round(self.volume.value() / 100, 2))
            self.s, self.sel = self.s + (s,), s.name
            self.mv = {"before": before, "at": (x, z), "size": True, "on": True}
        else:
            s = self._near()
            self.sel = s.name if s else None
            if s:
                self.mv = {"before": self.s, "at": (x, z), "s": s, "on": False, "px": QPointF(self.view._last)}
        self.draw()

    def drag(self, x, z, dt):
        m, s = self.mv, self._get()
        if not m or not s or math.isnan(x):
            return
        if m.get("size"):
            r = math.dist(m["at"], (x, z))
            if r > 5:
                self._put(sd.moved(s, radius=float(round(r))))
        else:
            if not m["on"] and (QPointF(self.view._last) - m["px"]).manhattanLength() < 5:
                return
            m["on"], o = True, m["s"].pos
            nx, nz = o[0] + x - m["at"][0], o[2] + z - m["at"][1]
            y = o[1] + float(self.lv.height_at(nx, nz)) - float(self.lv.height_at(o[0], o[2]))
            self._put(sd.moved(s, pos=tuple(round(float(v), 3) for v in (nx, y, nz))))
        self.draw()

    def release(self):
        m, self.mv = self.mv, None
        if m and m["on"] and self.s != m["before"]:
            self.push(m["before"])

    def wheel(self, k):
        if self._get() is None:
            return False
        self.radius.setValue(max(1, round(self.radius.value() * (1.1 if k > 0 else 1 / 1.1))))
        return True

    def key(self, e):
        if e.key() == Qt.Key_Delete:
            self.delete()
        elif e.key() == Qt.Key_Escape:
            self.sel = None
            self.draw()
        else:
            return False
        return True

    # ---- automat
    def cover(self):
        w = self.win
        t = w.forest.place(w.lv, w.growth["over"], w.meshes) if w.growth else {}
        P = [np.column_stack([a[:, :2], np.full(len(a), min(w.meshes.radius(n) * .45, 5))]) for n, a in t.items() if len(a) and w.meshes.radius(n) > 1.8]
        if not P:
            return np.zeros((8, 8), np.float32)
        P = np.concatenate(P)
        return minimap._cover(P[:, :2], np.pi * P[:, 2] ** 2 * 1.6, w.lv.half, 20.0)

    def auto(self):
        if self.lv:
            d = AutoDialog(self)
            if d.exec():
                self.run_auto(d.kinds())

    def run_auto(self, kinds):
        new = sd.auto(self.lv, self.cover(), list(self.s), kinds)
        self.change(self.s + tuple(new))
        c = Counter(s.file for s in new)
        self.say("Added sounds: " + (", ".join(f"{k} {c[kinds[k][0]]}" for k in kinds if c[kinds[k][0]]) or "no free places")
                 + ". Ctrl+Z undoes it.")


class AutoDialog(QDialog):
    def __init__(self, t: SoundTools):
        from .app import buttons, spin
        super().__init__(t.win)
        self.setWindowTitle("Automatic sound placement")
        f = QFormLayout(self)
        F = sd.files(t.win.mod)
        self.rows = {}
        for k, n in (("water", "Near water"), ("forest", "In the forest"), ("open ground", "On open ground")):
            on, c = QCheckBox(n, checked=k != "water" or t.lv.sea_level > float(t.lv.height.min())), QComboBox()
            for q in F:
                c.addItem(q.removeprefix("common/sound/").removeprefix("levelambients/"), q)
            file, r, v = DEFAULT[k]
            c.setCurrentIndex(max(c.findData(file), 0))
            c.setMinimumWidth(280)
            r, v = spin(r, 10, 500, 10, 0, " m"), spin(v * 100, 1, 100, 5, 0, "%")
            q = QWidget()
            h = QHBoxLayout(q)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(c, 1), h.addWidget(r), h.addWidget(v)
            f.addRow(on, q)
            self.rows[k] = on, c, r, v
        f.addRow(QLabel("Skips places where something can already be heard. Forests come from the painted trees.", wordWrap=True))
        f.addRow(buttons(self, "Place"))

    def kinds(self):
        return {k: (c.currentData(), r.value(), round(v.value() / 100, 2)) for k, (on, c, r, v) in self.rows.items() if on.isChecked()}
