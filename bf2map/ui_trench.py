"""Narzędzie „Okop z obiektów”: rysowanie linii, podgląd modułów i dopasowanie terenu."""
from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QWidget

from . import edit, trench_own, trench_walls as tw, trenches as tr
from .ext import Ext
from .ui_shell import Fold
from .ui_trench_own import OwnDialog

YELLOW = (1, .8, .2, 1)
KITS = {"izmash": "izmash_pack modules", **{k: s.label for k, s in tw.SETS.items()}}


class TrenchTools(Ext):
    SECTION, KEY = "Objects", "trenches"
    TOOLS = [("objtrench", "Trench from objects", ("Click point after point. Double-click or Enter places the modules and fits "
                                                   "the terrain, Backspace removes a point, Esc cancels. Start or end on an "
                                                   "existing trench to make a branch (izmash_pack only)."))]

    def __init__(self, win):
        self.pts, self.plan, self.seed = [], None, 1
        self.own, self.known = [], None                 # sets of the user, and the library they were looked up in
        for d in win.cfg.get("trench_sets", []):
            try:
                self.own.append(trench_own.OwnSet.from_json(d))
            except (KeyError, TypeError, ValueError):
                continue
        super().__init__(win)
        self.timer = QTimer(win, singleShot=True, interval=25, timeout=self._preview)

    def build(self):
        from .app import spin
        w = QWidget()
        f = self.form = QFormLayout(w)
        o = tr.Options()
        self.kit = QComboBox(toolTip="izmash_pack has whole trench sections. The other sets are single walls: the program puts\n"
                                     "them on both sides of the line and digs the floor between them.")
        for k, name in KITS.items():
            self.kit.addItem(name, k)
        self.kit.setCurrentIndex(max(self.kit.findData(self.win.cfg.get("trench_kit", "izmash")), 0))
        self.kit.currentIndexChanged.connect(self._kit)
        f.addRow("Set", self.kit)
        f.addRow("", QPushButton("Own sets…", clicked=self.edit_own, toolTip="Make a set of trenches from any models of the mod"))
        self.style, self.front, self.first, self.last, self.season = boxes = [QComboBox() for _ in range(5)]
        for k, name in {False: "left of the line", True: "right of the line"}.items():
            self.front.addItem(name, k)
        for q in boxes:
            q.currentIndexChanged.connect(self._later)
        f.addRow("Layout", self.style)
        f.addRow("Enemy", self.front)
        f.addRow("Start", self.first)
        f.addRow("End", self.last)
        f.addRow("Version", self.season)
        self.width, self.depth = spin(3, 1, 8, .1, 1, " m"), spin(1.15, .5, 2.5, .05, 2, " m")
        self.width.setToolTip("Between the walls")
        self.depth.setToolTip("From the ground to the floor. The usual depth lets a standing soldier shoot over the bank")
        for q in (self.width, self.depth):
            q.valueChanged.connect(self._later)
        f.addRow("Width", self.width)
        f.addRow("Depth", self.depth)
        self.shuffle = QPushButton("Shuffle the layout", clicked=self._again)
        f.addRow(self.shuffle)
        self.shoulder, self.tuck = spin(o.shoulder, 1, 20, 1, 0, " m"), spin(o.tuck * 100, 0, 30, 1, 0, " cm")
        self.terrain, self.paint, self.clear = (QCheckBox(t, checked=True) for t in (
            "Fit the terrain to the trench", "Paint the ground", "Remove trees and grass from here"))
        self.layer = QComboBox()
        f.addRow(self.terrain)
        body = QWidget()
        g = QFormLayout(body)
        g.addRow("Slope width", self.shoulder)
        g.addRow("Soil overlaps the bank by", self.tuck)
        g.addRow(self.paint)
        g.addRow("Detail", self.layer)
        g.addRow(self.clear)
        f.addRow(Fold(self.win, "More about the terrain", body))
        self.info = QLabel(wordWrap=True, objectName="hint")
        f.addRow(self.info)
        self._fill()
        return w

    def file(self, name: str):
        """The mesh of a model made of one part."""
        p = self.objects.lib.parts(name.lower())
        return Path(p[0][0]) if len(p) == 1 else None

    def _own_sets(self, choose: str | None = None):
        """Adds the user's sets to the list, once the library is loaded."""
        self.known = self.objects.lib
        bad = trench_own.register(self.own, self.file)
        want = choose or self.win.cfg.get("trench_kit", "izmash")
        self.kit.blockSignals(True)
        while self.kit.count() > len(KITS):
            self.kit.removeItem(self.kit.count() - 1)
        for k, s in tw.SETS.items():
            if k not in KITS:
                self.kit.addItem(s.label, k)
        self.kit.setCurrentIndex(max(self.kit.findData(want), 0))
        self.kit.blockSignals(False)
        self._fill()
        if bad:
            self.say("Own trench sets that cannot be used: " + "; ".join(bad))

    def edit_own(self):
        if self.objects.lib is None:
            self.say("The object library is still loading")
            return
        d = OwnDialog(self, self.kit.currentData() or "")
        if d.exec():
            self.own = d.sets
            self.win.cfg["trench_sets"] = [s.to_json() for s in self.own]
            s = d.set()
            self._own_sets(s.key if s else None)
            self._kit()
            self.win._save_cfg()

    def _fill(self):
        """Choices of the selected set."""
        k = self.kit.currentData()
        s, o = tw.SETS.get(k), tr.Options()
        ends = tw.ends(k) if s else tr.ENDS
        for q, items, now in ((self.style, tw.STYLES if s else tr.STYLES, "round" if s else o.style),
                              (self.first, ends, "ramp" if s else o.start), (self.last, ends, "cap" if s else o.end),
                              (self.season, s.versions if s else {False: "normal", True: "winter"}, None)):
            q.blockSignals(True)
            q.clear()
            for key, name in items.items():
                q.addItem(name, key)
            q.setCurrentIndex(max(q.findData(now), 0))
            q.blockSignals(False)
        for q in (self.width, self.depth):
            q.blockSignals(True)
        if s:
            self.depth.setMaximum(s.deepest)
            self.width.setValue(s.width)
            self.depth.setValue(s.depth)
        for q in (self.width, self.depth):
            q.blockSignals(False)
            self.form.setRowVisible(q, bool(s))
        self.form.setRowVisible(self.front, not s)
        self.form.setRowVisible(self.shuffle, not s)
        self.form.setRowVisible(self.season, self.season.count() > 1)

    def _kit(self):
        self.win.cfg["trench_kit"] = self.kit.currentData()
        self._fill()
        self.plan = None
        self.view.set_ghost([])
        if self._ready():
            self._later()

    @property
    def objects(self):
        return self.win.ext[0]

    def options(self) -> tr.Options:
        k, v = self.kit.currentData(), self.season.currentData()
        walls = k in tw.SETS
        return tr.Options(self.style.currentData(), self.front.currentData(), self.first.currentData(), self.last.currentData(),
                          False if walls else v, self.shoulder.value(), self.tuck.value() / 100, self.seed,
                          k, v if walls else "", self.width.value(), self.depth.value())

    def select(self, tool):
        i = self.layer.currentIndex()
        self.layer.clear()
        if self.lv:
            names = [q.detail_name for q in self.lv.layers]
            self.layer.addItems(names)
            dirt = max(range(len(names)), key=lambda k: 2 * ("dirt" in names[k].lower() or "mud" in names[k].lower())
                       + (self.lv.layers[k].material.lower() == "dirt"))
            self.layer.setCurrentIndex(i if 0 <= i < len(names) else dirt)
        self._reset()
        self._ready()

    def leave(self):
        self._reset()

    def set_level(self, lv, new):
        self.pts, self.plan = [], None

    def _reset(self):
        self.pts, self.plan = [], None
        self.timer.stop()
        self.view.lines = []
        self.view.set_ghost([])

    def _ready(self) -> bool:
        """Czy mod ma modele okopów."""
        lib = self.objects.lib
        if lib is None:
            self.info.setText("The object library is still loading")
            return False
        if self.known is not lib:
            self._own_sets()
        k = self.kit.currentData()
        if k in tw.SETS and tw.first_model(k) not in lib.templates and not tw.SETS[k].own:
            self.info.setText("The mod does not have this set ({0})".format(tw.first_model(k)))
            return False
        if k == "izmash" and "okop_prosty_8m" not in lib.templates:
            self.info.setText(("The mod has no trenches. Copy the trenches and textures folders of izmash_pack to "
                               "objects/staticobjects/izmash_pack in the mod and restart the program, or choose another set."))
            return False
        if not self.pts:
            self.info.setText("The yellow outline shows the modules. The terrain changes only after Enter.")
        return True

    # ---- rysowanie ----
    def _again(self):
        self.seed += 1
        self._later()

    def _later(self, *_):
        if self.pts and not self.timer.isActive():
            self.timer.start()

    def _line(self, p=None) -> list:
        return self.pts + ([p] if p and (not self.pts or math.dist(p, self.pts[-1]) > 1) else [])

    def _preview(self):
        if not self.active or not self.pts or self.lv is None:
            return
        t = time.perf_counter()
        P = self._line(self.view.cursor3d)
        self.plan = tr.plan(self.lv, self.objects.objs, P, self.options()) if len(P) > 1 else None
        self._show(P)
        self.timer.setInterval(int(np.clip((time.perf_counter() - t) * 1000, 25, 400)))      # długi okop odświeża się rzadziej

    def _show(self, P):
        A = np.array(P, float).reshape(-1, 2)
        self.view.lines = [(self.ground_line(A), (1, 1, 1, 1), False)] if len(A) > 1 else []
        if self.plan:
            O = self.plan.objects(self.options().winter)
            self.view.lines += [(self.ground_line(q.outline, True), YELLOW, True) for q in self.plan.pieces if q.name]
            self.view.set_ghost(O)
            self.info.setText("\n".join(["Modules: {0}, length {1:.0f} m".format(len(O), self.plan.length)] + self.plan.notes))
        else:
            self.view.set_ghost([])
        self.view.update()

    def ground_line(self, P, loop=False):
        return self.win._drape(np.asarray(P).tolist(), loop)

    def hover(self, p):
        if p:
            self._later()

    def press(self, x, z, mods):
        if not self._ready():
            self.say(self.info.text())
            return
        if not self.pts or math.dist((x, z), self.pts[-1]) > 1:
            self.pts.append((x, z))
        self._later()

    def double(self, x, z):
        self.finish()

    def key(self, e):
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self._show(self.pts) if len(self.pts) < 2 else None
            self.plan = None
            self._later()
        elif k == Qt.Key_Escape:
            self._reset()
            self._ready()
        else:
            return False
        return True

    def finish(self):
        pts = self.pts
        self._reset()
        if self.lv is None or not self._ready():
            return
        o, T = self.options(), self.objects
        p = tr.plan(self.lv, T.objs, pts, o) if len(pts) > 1 else None
        if p is None:
            self.say("A trench needs at least 2 points and 6 m of length")
            return
        st, before, notes = edit.Stroke(self.lv), T.state(), list(p.notes)
        near = [q for i, q in tr.existing(T.objs, True).items() if i not in p.drop]
        if self.terrain.isChecked():
            rect, more = tr.fit(st, p.pieces, near, o)
            notes += more
            self.win._inv("height", rect)
        if self.paint.isChecked():
            i = self.layer.currentIndex()
            for q in tr.paint(st, p.pieces, i, self.win._layer_texture(i), self.seed):
                self.win._inv("weights", q), self.win._inv("color", q)
        if self.clear.isChecked():
            self.win._cleared(tr.clear_plants(st, p.pieces))
        O = p.objects(o.winter)
        T.objs = [q for i, q in enumerate(T.objs) if i not in p.drop] + O
        T.sel = set()
        T.push(before, st)
        T.refresh()
        self.seed += 1
        text = "Trench: {0} modules, {1:.0f} m. Ctrl+Z undoes it.".format(len(O), p.length)
        self.info.setText("\n".join([text] + notes))
        self.say(text)
        self.view.update()
