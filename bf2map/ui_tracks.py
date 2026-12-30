"""The tools “Railway track” and “Add to track”: drawing a line, a preview of the modules, and turnouts, crossings and platforms."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout, QWidget

from . import edit, tracks as tk
from .ext import Ext
from .ui_shell import Tip, beside

YELLOW = (1, .8, .2, 1)
GREEN = (.35, 1, .45, 1)
MISSING = ("The mod has no railway tracks: neither train_rail_24 of the game nor izmash_pack. For the second one copy the folder railway of izmash_pack to objects/staticobjects/izmash_pack in the mod, and the three files "
           "railway_01_*.dds to its folder textures. Then restart the program.")


class TrackTools(Ext):
    SECTION, KEY = "Objects", "tracks"
    TOOLS = [("objrail", "Railway track", ("Click point after point, double-click or Enter lays the track and fits the terrain. Backspace removes a point, Esc cancels. "
                                           "Start at a green point to continue a track that is there or to lead a branch from a turnout.")),
             ("objrailadd", "Add to track", ("Point at a straight track and click: a turnout, a crossing or a platform goes into it. R turns it to the other side."))]

    def __init__(self, win):
        self.pts, self.plan, self.flip = [], None, False
        super().__init__(win)
        self.timer = QTimer(win, singleShot=True, interval=25, timeout=self._preview)

    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        c = self.win.cfg.get("tracks", {})
        o = tk.Options()
        self.box_draw = QGroupBox("Track")
        f = QFormLayout(self.box_draw)
        self.kind, self.radius, self.first, self.last, self.signal = (QComboBox() for _ in range(5))
        for q, items, now in ((self.kind, {"single": "Single", "double": "Double", "game": "Single, from the game"}, c.get("kind", o.kind)), (self.radius, tk.RADII, c.get("radius", o.radius)),
                              (self.first, tk.ENDS, o.start), (self.last, tk.ENDS, o.end), (self.signal, tk.SIGNALS, c.get("signal", ""))):
            for k, name in items.items():
                q.addItem(name, k)
            q.setCurrentIndex(max(q.findData(now), 0))
            q.currentIndexChanged.connect(self._later)
        for q in (self.kind, self.radius, self.first, self.last, self.signal):
            q.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            q.setMinimumContentsLength(12)
        self.steep = spin(c.get("steep", o.steep), .5, 8, .5, 1, " %")
        self.stones = spin(c.get("stones", 0), 0, 1000, 50, 0, " m")
        self.stones.setSpecialValueText("none")
        self.every = spin(c.get("every", o.every), 50, 2000, 50, 0, " m")
        for q in (self.steep, self.stones, self.every):
            q.valueChanged.connect(self._later)
        self.kind.currentIndexChanged.connect(self._sets)
        f.addRow("Tracks", beside(self.kind, "Single and double tracks come from izmash_pack and have short pieces, three kinds of curves, buffer stops and signals. The "
                                             "tracks of the game (train_rail) are in every mod, but come only in 24, 48 and 96 m and in curves of 10° and 20°, so they "
                                             "keep to your line less closely. Both have the same ends, so they can be joined."))
        f.addRow("Curves", beside(self.radius, "Tracks bend only in the radii and angles of the modules, so the track may pass a corner a few metres away from your "
                                               "point. The yellow outline shows where it goes. Where a corner has no room, a tighter curve is used."))
        f.addRow("Start", self.first)
        f.addRow("End", self.last)
        f.addRow("Steepest gradient", beside(self.steep, "Real lines keep to about 2.5 %. A higher value follows the ground more closely, with lower embankments and cuttings."))
        f.addRow("Distance stones every", self.stones)
        f.addRow("Signals", self.signal)
        f.addRow("One every", self.every)
        self.box_add = QGroupBox("What to add")
        g = QFormLayout(self.box_add)
        self.item = QComboBox()
        for k in tk.ITEMS:
            self.item.addItem(k)
        self.item.currentIndexChanged.connect(self._item)
        self.size = spin(48, 12, 480, 12, 0, " m")
        self.size.valueChanged.connect(self._later)
        g.addRow("Object", self.item)
        g.addRow("Length", self.size)
        self.turn = QCheckBox("Turn to the other side (R)")
        self.turn.toggled.connect(self._turned)
        g.addRow(self.turn)
        self.form = g
        lay.addWidget(self.box_draw), lay.addWidget(self.box_add)
        self.terrain = QCheckBox("Fit the terrain to the track", checked=True)
        self.clear = QCheckBox("Remove trees and grass from here", checked=True)
        self.about = Tip("Makes an embankment where the ground is too low and a cutting where it is too high. Ctrl+Z takes back the track and the ground together.")
        lay.addWidget(beside(self.terrain, self.about)), lay.addWidget(self.clear)
        self.info = QLabel(wordWrap=True, objectName="hint")
        lay.addWidget(self.info)
        lay.addStretch(1)
        self._item()
        return w

    @property
    def objects(self):
        return self.win.ext[0]

    def options(self) -> tk.Options:
        o = tk.Options(self.kind.currentData(), self.radius.currentData(), self.first.currentData(), self.last.currentData(), self.steep.value(),
                       self.stones.value(), self.signal.currentData(), self.every.value())
        if self.objects.lib is not None and tk.FIRST not in self.objects.lib.templates:
            o.start = o.end = o.signal = ""
            o.stones = 0
        return o

    def _sets(self, *_):
        """Which tracks the mod has, and what makes sense for the chosen ones."""
        lib = self.objects.lib
        if lib is None:
            return
        pack, game = tk.FIRST in lib.templates, tk.FIRST_GAME in lib.templates
        for k, on in (("single", pack), ("double", pack), ("game", game)):
            i = self.kind.findData(k)
            self.kind.model().item(i).setEnabled(on)
            if not on and self.kind.currentIndex() == i and (pack or game):
                self.kind.setCurrentIndex(self.kind.findData("game" if game else "single"))
        self.radius.setEnabled(self.kind.currentData() != "game")
        for q in (self.first, self.last, self.stones, self.signal, self.every):
            q.setEnabled(pack)
        for i in range(self.item.count()):
            self.item.model().item(i).setEnabled(any(n in lib.templates for n in tk.ITEMS[self.item.itemText(i)]))
        if not self.item.model().item(self.item.currentIndex()).isEnabled():
            self.item.setCurrentIndex(next((i for i in range(self.item.count()) if self.item.model().item(i).isEnabled()), 0))

    def select(self, tool):
        self.box_draw.setVisible(tool == "objrail")
        self.box_add.setVisible(tool == "objrailadd")
        self._reset()
        self._ready()
        self._marks()

    def leave(self):
        self._reset()
        self.win.cfg["tracks"] = {k: v for k, v in self.options().__dict__.items() if k not in ("start", "end")}

    def set_level(self, lv, new):
        self.pts, self.plan = [], None

    def _item(self, *_):
        self.form.setRowVisible(self.size, self.item.currentText() == "Platform")
        self._later()

    def _turned(self, on):
        self.flip = on
        self._later()

    def _reset(self):
        self.pts, self.plan = [], None
        self.timer.stop()
        self.view.lines = []
        self.view.set_ghost([])

    def _ready(self) -> bool:
        lib = self.objects.lib
        if lib is None:
            self.info.setText("The object library is still loading")
            return False
        self._sets()
        if tk.FIRST not in lib.templates and tk.FIRST_GAME not in lib.templates:
            self.info.setText(MISSING)
            return False
        if not self.pts:
            self.info.setText("Green points are free ends of tracks. The terrain changes only after Enter." if self.tool == "objrail" else "")
        return True

    # ---- drawing
    def _marks(self) -> list:
        """Green crosses at the free ends."""
        out = []
        if self.lv is not None and (self.tool == "objrail" or self.tool == "objrailadd" and self.item.currentText().startswith("Y ")):
            for p, _, _, _, free in tk.sockets(tk.existing(self.objects.objs)):
                if free:
                    out += [(np.array([p + (0, .4, 0), p + (0, 6, 0)]), GREEN, False), (np.array([p + a for a in ((-3, .5, 0), (0, .5, -3), (3, .5, 0), (0, .5, 3))]), GREEN, True)]
        self.view.lines = out
        self.view.update()
        return out

    def _later(self, *_):
        if self.active and not self.timer.isActive():
            self.timer.start()

    def _preview(self):
        if not self.active or self.lv is None or self.objects.lib is None or not {tk.FIRST, tk.FIRST_GAME} & self.objects.lib.templates.keys():
            return
        t, p = time.perf_counter(), self.view.cursor3d
        if self.tool == "objrail":
            P = self.pts + ([p] if p and self.pts and math.dist(p, self.pts[-1]) > 1 else [])
            self.plan = tk.plan(self.lv, self.objects.objs, P, self.options()) if len(P) > 1 else None
        else:
            P, self.plan = [], None
            q = tk.add(self.objects.objs, self.item.currentText(), p, self.flip, self.size.value(), self.objects.lib.templates) if p else ""
            if isinstance(q, str):
                self.info.setText(q)
            else:
                self.plan = q
        self._show(P)
        self.timer.setInterval(int(np.clip((time.perf_counter() - t) * 1000, 25, 400)))

    def _show(self, P):
        lines = self._marks()
        if len(P) > 1:
            lines.append((self.win._drape([tuple(q) for q in P], False), (1, 1, 1, 1), False))
        if self.plan:
            for q in self.plan.pieces:
                o = q.outline
                y = q.plane(o[:, 0], o[:, 1]) + .4
                lines.append((np.column_stack([o[:, 0], y, o[:, 1]]), YELLOW, True))
            self.view.set_ghost(self.plan.objects())
            self.info.setText("\n".join([f"Modules: {len(self.plan.pieces)}" + (f", length {self.plan.length:.0f} m" if self.plan.length else "")] + self.plan.notes))
        else:
            self.view.set_ghost([])
        self.view.lines = lines
        self.view.update()

    def hover(self, p):
        if p:
            self._later()

    def press(self, x, z, mods):
        if not self._ready():
            self.say(self.info.text())
        elif self.tool == "objrailadd":
            self._add(x, z)
        elif not self.pts or math.dist((x, z), self.pts[-1]) > 1:
            self.pts.append((x, z))
            self._later()

    def double(self, x, z):
        if self.tool == "objrail":
            self.finish()

    def key(self, e):
        k = e.key()
        if k == Qt.Key_R and self.tool == "objrailadd":
            self.turn.toggle()
        elif k == Qt.Key_Escape:
            self._reset()
            self._ready()
            self._marks()
        elif self.tool != "objrail":
            return False
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self.plan = None
            self._show([])
            self._later()
        else:
            return False
        return True

    # ---- laying
    def _place(self, p: tk.Plan, text: str) -> None:
        T = self.objects
        st, before = edit.Stroke(self.lv), T.state()
        near = [q for i, q in tk.existing(T.objs).items() if i not in p.drop]
        if self.terrain.isChecked():
            self.win._inv("height", tk.fit(st, p.pieces, near))
        else:
            for q in p.props:
                q.pos = np.array([q.pos[0], float(self.lv.height_at(q.pos[0], q.pos[2])), q.pos[2]])
        if self.clear.isChecked():
            self.win._cleared(tk.clear_plants(st, p.pieces))
        T.objs = [q for i, q in enumerate(T.objs) if i not in p.drop] + p.objects()
        T.sel = set()
        T.push(before, st)
        T.refresh()
        self._reset()
        self._marks()
        self.info.setText("\n".join([text] + p.notes))
        self.say(text)

    def finish(self):
        pts = self.pts
        self._reset()
        if self.lv is None or not self._ready():
            return
        p = tk.plan(self.lv, self.objects.objs, pts, self.options()) if len(pts) > 1 else None
        if p is None:
            self._marks()
            self.say("A track needs at least 2 points and 12 m of length")
            return
        self._place(p, f"Track: {len(p.pieces)} modules, {p.length:.0f} m. Ctrl+Z undoes it.")

    def _add(self, x, z):
        k = self.item.currentText()
        p = tk.add(self.objects.objs, k, (x, z), self.flip, self.size.value(), self.objects.lib.templates)
        if isinstance(p, str):
            self.info.setText(p)
            self.say(p)
            return
        self._place(p, f"{k} added. Ctrl+Z undoes it." + (" Draw the branch from the green point with “Railway track”." if "turnout" in k.lower() else ""))
