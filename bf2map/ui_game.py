"""Narzędzia rozgrywki: warstwy trybów, flagi z trasami AASv4, pojazdy, punkty odrodzenia i granice mapy."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from . import factions, gameplay as gp, modelayers as ml, newlevel
from .ext import Ext
from .ui_spawner import AREAS, AreaBox, ItemDialog
from .objects import Obj, Problem
from .ui_shell import beside

TEAM = {0: (.92, .92, .92, 1), 1: (.35, .65, 1, 1), 2: (1, .35, .3, 1)}
ROUTE = [(1, .85, .2, 1), (.3, .9, .5, 1), (.95, .5, .95, 1), (1, .6, .2, 1), (.4, .85, 1, 1), (.75, .6, 1, 1), (.7, 1, .3, 1),
         (1, .5, .6, 1), (.6, .9, .8, 1), (.9, .8, .6, 1)]



def wrap(name: str) -> str:
    """A long name may break after each underscore, or it would push the panel wider than its place."""
    return name.replace("_", "_\u200b")


class GameTools(Ext):
    PART = "gameplay"
    SECTION, KEY = "Gameplay", "game"
    TOOLS = [("gp", "Select / move", ("Click selects a flag, vehicle, spawn point or area corner, dragging moves it. "
                                              "Double-click opens all its settings. Comma and period rotate, Delete removes. Ctrl + click on an area edge adds a "
                                              "corner, on a corner removes it.")),
             ("gpflag", "Flag / base", "Set the name and order, then click the place."),
             ("gpcar", "Vehicle spawner", ("Choose a vehicle and click the place, drag to set its direction. The vehicle belongs to "
                                      "the nearest flag or base.")),
             ("gpdrop", "Parachute drop", ("Click where the planes appear, then where they end their flight. The line shows the way they fly. "
                                           "Esc cancels.")),
             ("gpspawn", "Player spawn", ("Click the place, drag to set the direction. The point belongs to the nearest "
                                                  "flag or base.")),
             ("gparea", "Combat area", ("Click the corners, double-click or Enter finishes, Backspace removes a "
                                                 "corner, Esc cancels."))]

    def __init__(self, win):
        self.g, self.saved, self.setup, self.setup0 = gp.Game(), gp.Game(), gp.Setup(), gp.Setup()
        self.modes = self.modes0 = ()                   # factions and tickets of single modes
        self.sel, self.pts, self.mv, self.filling, self.disk = None, [], None, False, ""
        super().__init__(win)

    # ---- panel ----
    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        b = QGroupBox("Mode and size")
        f = QVBoxLayout(b)
        self.layer = QComboBox()
        self.layer.currentIndexChanged.connect(self._layer_changed)
        self.route = QComboBox()
        self.route.currentIndexChanged.connect(lambda *_: self.draw())
        g = QGridLayout()
        for i, (t, fn) in enumerate((("Add mode…", self.add_layer), ("Copy from another…", self.copy_layer),
                                     ("Factions and tickets…", self.edit_setup), ("Whole map as border", self.full_area))):
            g.addWidget(QPushButton(t, clicked=lambda _=0, fn=fn: fn()), i // 2, i % 2)
        self.teams = QLabel(objectName="hint", wordWrap=True)
        for q in (self.layer, self.teams, self.route):
            f.addWidget(q)
        f.addLayout(g)
        lay.addWidget(b)

        b = self.box_new = QGroupBox("New")
        f = self.nf = QFormLayout(b)
        self.n_name = QLineEdit("flag", toolTip="Working name. The file will contain cpname_map_mode_name")
        self.n_main = QComboBox()
        self.n_main.addItems(["ordinary flag", "team 1 main base", "team 2 main base"])
        self.n_main.currentIndexChanged.connect(lambda i: self.n_seq.setEnabled(i == 0))
        self.n_order, self.n_route, self.n_draw = self._seq()
        self.n_seq = self._row(self.n_order, self.n_route, self.n_draw)
        self.n_find = QLineEdit(placeholderText="Search, e.g. t72, logistics, supply", clearButtonEnabled=True)
        self.n_find.textChanged.connect(self._cars)
        self.n_cars = QListWidget()
        self.n_cars.setFixedHeight(170)
        self.n_cars.currentRowChanged.connect(self._car_picked)
        self.n_pic = QLabel(alignment=Qt.AlignCenter)
        self.n_pic.setFixedHeight(130)
        self.n_delay = spin(10, 0, 240, 1, 1, " min")
        self.n_start = QCheckBox("The first one also only after this time")
        self.n_team = QComboBox()
        self.n_team.addItems(AREAS)
        self.n_cp = QComboBox(toolTip="The flag whose owner uses the new spawner")
        self.d_team = QComboBox(toolTip="The drop belongs to the main base of this team")
        self.d_team.addItems(["team 1", "team 2"])
        self.d_planes = spin(1, 1, 50, 1, 0)
        self.d_planes.setToolTip("PR maps use 1, 2, 9 or even 24 planes, one after another on the same way")
        self.d_every = spin(10, 5, 600, 5, 0, " s")
        self.d_above = spin(500, 150, 1500, 50, 0, " m")
        self.d_above.setToolTip("Over the highest ground on the way. PR maps use about 500 to 1000 m")
        self.d_info = QLabel(objectName="hint", wordWrap=True)
        f.addRow("Soldiers of", self.d_team)
        f.addRow("Planes", self.d_planes)
        f.addRow("One every", self.d_every)
        f.addRow("Height above ground", self.d_above)
        f.addRow(self.d_info)
        f.addRow("Name", self.n_name)
        f.addRow("Type", self.n_main)
        f.addRow(self.n_seq)
        f.addRow(self.n_find)
        f.addRow(self.n_cars)
        f.addRow(self.n_pic)
        f.addRow("Belongs to", self.n_cp)
        f.addRow("Respawns after", self.n_delay)
        f.addRow(self.n_start)
        f.addRow("Area", self.n_team)
        lay.addWidget(b)
        self.thumb = QTimer(interval=60, timeout=self._thumb)

        b = self.box_sel = QGroupBox("Selected")
        f = self.sf = QFormLayout(b)
        self.s_info = QLabel("Click a flag, vehicle, spawn point or area corner.", wordWrap=True)
        self.s_main = QComboBox()
        self.s_main.addItems(["ordinary flag", "team 1 main base", "team 2 main base"])
        self.s_order, self.s_route, self.s_draw = self._seq()
        self.s_seq = self._row(self.s_order, self.s_route, self.s_draw)
        self.s_radius = spin(50, 1, 1000, 5, 0, " m")
        self.s_get, self.s_lose = spin(30, 1, 999, 5, 0, " s"), spin(30, 1, 999, 5, 0, " s")
        self.s_v1, self.s_v2 = spin(0, 0, 99999, 5, 0), spin(0, 0, 99999, 5, 0)
        self.s_values = self._row(QLabel("team 1"), self.s_v1, QLabel("team 2"), self.s_v2)
        self.s_values.setToolTip("When a team’s flag values add up to 100, the enemy starts losing tickets")
        self.s_car1, self.s_car2 = QLineEdit(), QLineEdit()
        self.s_cp = QComboBox()
        self.s_min, self.s_max = spin(10, 0, 600, 1, 1, " min"), spin(20, 0, 600, 1, 1, " min")
        self.s_start = QCheckBox("At the start you have to wait for it")
        self.s_group = spin(0, 0, 20, 1, 0)
        self.s_yaw = spin(0, -360, 360, 5, 1, "°")
        self.s_planes, self.s_every = spin(1, 1, 50, 1, 0), spin(10, 5, 600, 5, 0, " s")
        self.s_dist = spin(2000, 100, 12000, 50, 0, " m")
        self.s_alt = spin(500, 0, 3000, 25, 0, " m")
        self.s_alt.setToolTip("Over the highest ground on the way")
        self.s_area = AreaBox(self)
        self.s_more = QPushButton("All settings…", clicked=lambda: self.settings(), toolTip="Double-clicking the object opens the same window")
        self.s_del = QPushButton("Delete", clicked=lambda: self.delete())
        self.rows = {"C": (self.s_main, self.s_seq, self.s_radius, self.s_get, self.s_lose, self.s_values),
                     "O": (self.s_car1, self.s_car2, self.s_cp, self.s_min, self.s_max, self.s_start, self.s_yaw),
                     "S": (self.s_cp, self.s_group, self.s_yaw), "A": (self.s_area,),
                     "P": (self.s_planes, self.s_every, self.s_dist, self.s_alt, self.s_yaw)}
        f.addRow(self.s_info)
        for t, q in (("Type", self.s_main), (None, self.s_seq), ("Capture radius", self.s_radius), ("Capture time", self.s_get),
                     ("Loss time", self.s_lose), ("Value", self.s_values), ("Team 1 vehicle", self.s_car1),
                     ("Team 2 vehicle", self.s_car2), ("Belongs to", self.s_cp), ("Respawns from", self.s_min),
                     ("to", self.s_max), (None, self.s_start), ("Group", self.s_group), ("Planes", self.s_planes),
                     ("One every", self.s_every), ("Flies for", self.s_dist), ("Height above ground", self.s_alt), ("Direction", self.s_yaw), (None, self.s_area)):
            f.addRow(t, q) if t else f.addRow(q)
        f.addRow(self.s_more)
        f.addRow(self.s_del)
        for q in (self.s_order, self.s_draw, self.s_radius, self.s_get, self.s_lose, self.s_v1, self.s_v2, self.s_min, self.s_max,
                  self.s_group, self.s_yaw, self.s_planes, self.s_every, self.s_dist, self.s_alt):
            q.setKeyboardTracking(False)
            q.valueChanged.connect(self._edited)
        for q in (self.s_main, self.s_route, self.s_cp):
            q.currentIndexChanged.connect(self._edited)
        for q in (self.s_car1, self.s_car2):
            q.editingFinished.connect(self._edited)
        self.s_start.toggled.connect(self._edited)
        lay.addWidget(b)

        b = self.box_err = QGroupBox("AASv4 check")
        f = QVBoxLayout(b)
        self.errors = QListWidget(wordWrap=True)
        self.errors.itemClicked.connect(lambda i: i.data(Qt.UserRole) and self.view.look_at(*i.data(Qt.UserRole), 90))
        f.addWidget(self.errors)
        self.b_fix = QPushButton("Fix names and settings", clicked=lambda: self.fix(), toolTip=(
            "Names the flags of this mode the way PR expects, so that it can show their names, stops vehicles left far away from disappearing and lets soldiers appear next to parked vehicles"))
        f.addWidget(self.b_fix)
        lay.addWidget(b)
        lay.addStretch(1)
        return w

    def _seq(self):
        from .app import spin
        o, r, d = spin(2, 1, 99, 1, 0), QComboBox(), spin(0, 0, 9, 1, 0)
        o.setToolTip("Order from the team 1 side. When team 1 has a base numbered 1, the first flag is 2")
        r.addItem("every", 0)
        for i in range(1, 10):
            r.addItem(str(i), i)
        r.setToolTip("At the start of the round the game picks one route at random")
        d.setSpecialValueText("all")
        d.setToolTip("How many flags with the same step and route the game should pick. “all” means every one")
        return o, r, d

    def _row(self, *w):
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        if len(w) == 3:
            w = QLabel("Step"), w[0], QLabel("Route"), w[1], QLabel("Pick"), w[2]
        for x in w:
            h.addWidget(x)
        return q

    ROWS = {"gpflag": ("n_name", "n_main", "n_seq"), "gpcar": ("n_find", "n_cars", "n_pic", "n_cp", "n_delay", "n_start"), "gpspawn": ("n_cp",), "gparea": ("n_team",),
            "gpdrop": ("d_team", "d_planes", "d_every", "d_above", "d_info")}

    def select(self, tool):
        self.pts, self.mv = [], None
        self.box_new.setVisible(tool in self.ROWS)
        for v in self.ROWS.values():
            for n in v:
                self.nf.setRowVisible(getattr(self, n), n in self.ROWS.get(tool, ()))
        if tool == "gpcar" and not self.n_cars.count():
            self._cars()
        self.draw()

    def leave(self):
        self.view.labels, self.view.marks, self.view.lines, self.pts = [], [], [], []
        self.view.set_extra([])
        self.view.set_ghost([])
        self.thumb.stop()

    def _cars(self, *_):
        lib = self.win.ext[0].lib
        if lib is None:
            return
        words = self.n_find.text().lower().split()
        pool = sorted(((-lib.vehicles[k], k) for k, t in lib.templates.items()
                       if k in lib.vehicles or t.type == "playercontrolobject" and t.main and "/vehicles/" in t.run.lower()))
        self.n_cars.clear()
        self.n_cars.addItems([lib.templates[k].name for _, k in pool if all(q in k for q in words)][:500])
        self.n_cars.setCurrentRow(0)

    def _car(self):
        i = self.n_cars.currentItem()
        return i.text() if i else None

    def _car_picked(self, *_):
        self.n_pic.setText("…")
        self.thumb.start()

    def _thumb(self):
        from PySide6.QtGui import QPixmap
        n, lib = self._car(), self.win.ext[0].lib
        if not n or lib is None:
            self.thumb.stop()
            return
        q = self.view.thumbnail(n.lower(), 230, 125)
        if q is not None:
            self.thumb.stop()
            self.n_pic.setPixmap(QPixmap.fromImage(q)) if lib.bounds(n.lower()) else self.n_pic.setText("No model to show")

    # ---- dane ----
    def set_level(self, lv, new):
        self.g = gp.Game() if new else gp.load(lv)
        self.saved, self.sel, self.pts = self.g, None, []
        f = lv.path / gp.FILE
        self.disk = f.read_bytes() if not new and f.exists() else b""
        i = lv.path / "Init.con"
        text = newlevel._init(lv) if new else i.read_bytes().decode("latin-1") if i.exists() else ""
        self.setup = self.setup0 = gp.read_setup(text) if text else gp.Setup()
        self.modes = self.modes0 = () if new else ml.load(lv.path)
        self._fill_layers()

    def state(self):
        return self.g, self.setup, self.modes

    def restore(self, s):
        self.g, self.setup, self.modes = s
        if self.sel and not self._get():
            self.sel = None
        self._fill_layers(self.lid)

    @property
    def dirty(self):
        return self.g != self.saved or self.setup != self.setup0 or self.modes != self.modes0

    def save(self, bk):
        out, p = "", self.lv.path
        if self.setup != self.setup0:
            f = p / "Init.con"
            t = f.read_bytes().decode("latin-1")
            bk.keep(f).write_bytes(gp.write_setup(t, self.setup).encode("latin-1"))
            self.setup0 = self.setup
        if self.modes != self.modes0:
            have = ml.load(p)
            for l in self.modes:
                if (l.faction, l.tickets) != ((q := ml.get(self.modes0, *l.key)).faction, q.tickets):
                    have = ml.put(have, replace(ml.get(have, *l.key), faction=l.faction, tickets=l.tickets))
            out += "".join(f" Settings of {n}." for n in ml.save(p, have, bk))
            self.modes = self.modes0 = ml.load(p)
        if self.g != self.saved:
            f = p / gp.FILE
            now = f.read_bytes() if f.exists() else b""
            why = ("The gameplay files have changed since the map was opened, probably in BF2Editor." if self.disk and now != self.disk else
                   "The gameplay file has unusual lines that cannot be preserved." if gp.odd(now.decode("latin-1")) else "")
            if why and QMessageBox.question(self.win, "Saving gameplay", why + (" Save my version? The current one goes to "
                                                                                    "the backups.")) != QMessageBox.Yes:
                return " Gameplay was not saved."
            n, skipped = gp.save(self.lv, self.g, bk, self.saved)
            self.saved, self.disk = self.g, f.read_bytes()
            out += " Gameplay: {0} mode files.".format(n)
            if skipped:
                out += " Unchanged, because of unusual contents: " + ", ".join(skipped) + "."
        return out

    def change(self, g):
        if g != self.g:
            before = self.state()
            self.g = g
            self.push(before)
            self.draw()

    # ---- warstwy ----
    @property
    def lid(self) -> int:
        return self.layer.currentData() or 0

    def cur(self) -> gp.Layer | None:
        return next((l for l in self.g.layers if l.id == self.lid), None)

    def _fill_layers(self, keep=None):
        self.filling = True
        self.layer.clear()
        for l in self.g.layers:
            n = sum(i.layer == l.id for i in self.g.items)
            self.layer.addItem(f"{l.label}: {n}" if n else "{0}: empty".format(l.label), l.id)
        if not self.g.layers:
            self.layer.addItem("No modes. Add the first one.", 0)
        i = self.layer.findData(keep) if keep else -1
        if i < 0 and self.g.layers:                         # na start najpełniejszy tryb AAS
            best = max(self.g.layers, key=lambda l: ("gpm_cq" in l.modes, sum(q.layer == l.id for q in self.g.items)))
            i = self.layer.findData(best.id)
        self.layer.setCurrentIndex(max(i, 0))
        self.filling = False
        self._layer_changed()

    def _layer_changed(self, *_):
        if self.filling:
            return
        self.filling = True
        self.route.clear()
        self.route.addItem("Show all routes", -1)
        for r, s in gp.routes(self.g.of(self.lid, "C")).items():
            if r:
                self.route.addItem("Route {0}: {1} steps".format(r, len(s)), r)
        self.n_cp.clear()
        self.n_cp.addItem("the nearest flag or base", None)
        for c in self.g.of(self.lid, "C"):
            self.n_cp.addItem(self.short(c), c.id)
        self.teams.setText("<br>".join(f"Team {t}: {self.team(t)}" for t in (1, 2)))
        self.filling = False
        self.draw()

    def add_layer(self):
        if not self.lv:
            return
        opts = [(m, s) for m in gp.MODES for s in gp.SIZES]
        name = lambda m, s: f"{gp.MODES[m][0]} {gp.SIZES[s]} ({s})"
        t, ok = QInputDialog.getItem(self.win, "Add mode", "Mode and size:", [name(*o) for o in opts], 2, False)
        if ok:
            self.make_layer(*next(o for o in opts if name(*o) == t))

    def make_layer(self, mode, size):
        g, l = gp.new_layer(self.g, mode, size)
        self.change(g)
        self._fill_layers(l.id)
        return l

    def copy_layer(self):
        dst = self.cur()
        src = [l for l in self.g.layers if l is not dst and any(i.layer == l.id for i in self.g.items)]
        if not dst or not src:
            self.say("A second mode is needed to copy from")
            return
        t, ok = QInputDialog.getItem(self.win, "Copy mode", "Add to “{0}” the contents of:".format(dst.label), [l.label for l in src], 0, False)
        if ok:
            self.change(gp.copy_layer(self.g, next(l for l in src if l.label == t), dst))
            self._fill_layers(dst.id)

    def _need_layer(self):
        if self.cur() is None:
            self.make_layer("gpm_cq", "64")
            self.say("Added mode AAS Std (64)")
        return self.cur()

    def full_area(self):
        if self.lv:
            l, h = self._need_layer(), self.lv.half - 1
            old = [a for a in self.g.areas if a.layer in (l.id, 1) and a.team == 0 and not a.inverted]
            if old:
                self.say("This mode already has a map border")
                return
            self.change(replace(self.g, areas=self.g.areas + (gp.new_area(self.g, l, [(-h, -h), (-h, h), (h, h), (h, -h)]),)))

    def edit_setup(self):
        if self.lv:
            d = SetupDialog(self)
            if d.exec():
                before = self.state()
                self.setup, self.modes = d.result_setup()
                if self.state() != before:
                    self.push(before)
                    self._layer_changed()

    def team(self, t: int) -> str:
        """The faction of a team in the chosen mode, as players see it."""
        l = self.cur()
        m = next((ml.get(self.modes, a, b) for a in (l.modes if l else ()) for b in (l.sizes if l else ()) if ml.get(self.modes, a, b).faction[t - 1]), None)
        code = m.faction[t - 1] if m else self.setup.faction[t - 1]
        if code:
            return factions.label(self.win.mod, code)
        hand = self.setup.manual[t - 1]                 # a name written straight into Init.con
        return f"{factions.table(self.win.mod).get(hand.lower(), hand)} (set by hand)" if hand else f"team {t}"

    def settings(self):
        q = self._get()
        if isinstance(q, gp.Item):
            d = ItemDialog(self, q)
            if d.exec():
                self.swap(q, d.result_item())

    def swap(self, old, new):
        """Replaces a flag, spawner or area, also under a new name or number."""
        if new == old:
            return
        k = "areas" if isinstance(old, gp.Area) else "items"
        g = replace(self.g, **{k: tuple(new if q is old else q for q in getattr(self.g, k))})
        if isinstance(old, gp.Item) and old.kind == "C" and new.id != old.id:       # what belongs to the flag follows its number
            own = lambda i: i.kind != "C" and i.id == old.id and i.layer == old.layer
            g = replace(g, items=tuple((replace(i, cp=new.id) if i.kind == "O" else i.put("setControlPointId", new.id)) if own(i) else i for i in g.items))
        self.sel = (self.sel[0], new.name, *self.sel[2:]) if self.sel else None
        self.change(g)
        self._layer_changed()

    def copy_area(self):
        a, L = self._get(), [l for l in self.g.layers if l.id != self.lid]
        if not isinstance(a, gp.Area) or not L:
            self.say("A second mode is needed to copy to")
            return
        t, ok = QInputDialog.getItem(self.win, "Copy combat area", "To the mode:", [l.label for l in L], 0, False)
        if ok:
            l = next(l for l in L if l.label == t)
            n = gp.new_area(self.g, l, a.pts, a.team)
            self.change(replace(self.g, areas=self.g.areas + (replace(n, vehicles=a.vehicles, inverted=a.inverted, extra=a.extra),)))
            self.say(f"The combat area is now also in {t}")

    # ---- wybrany obiekt ----
    def _get(self):
        if not self.sel:
            return None
        k, n = self.sel[:2]
        return next((i for i in (self.g.areas if k == "A" else self.g.items) if i.name == n), None)

    def _put(self, new):
        k, n = self.sel[:2]
        f = lambda t: tuple(new if q.name == n else q for q in t)
        self.g = replace(self.g, areas=f(self.g.areas)) if k == "A" else replace(self.g, items=f(self.g.items))

    def fix(self):
        l = self.cur()
        if l is None:
            return
        n = [len(q) for q in (gp.misnamed(self.g, self.lv, l), gp.decaying(self.g, l), gp.blocked(self.g, l))]
        self.sel = None
        self.change(gp.fix(self.g, self.lv, l))
        self.say("Renamed flags: {0}. Vehicles that no longer disappear: {1}. Spawn points unblocked: {2}".format(*n))

    def _edited_drop(self, q):
        """A parachute drop: the way of the planes stays a level line from its start."""
        a, d, yaw = (q.pos[0], q.pos[2]), self.s_dist.value(), math.radians(self.s_yaw.value())
        n = q
        if int(self.s_planes.value()) != max(q.num("maxNrOfObjectSpawned", 1), 1) or q.num("maxNrOfObjectSpawned") > 1 and int(self.s_every.value()) != q.num("minSpawnDelay"):
            n = gp.planes_of(n, int(self.s_planes.value()), int(self.s_every.value()))
        turned = abs(d - q.num("Distance")) > .6 or abs(self.s_yaw.value() - q.rot[0]) > .06
        if turned or abs(self.s_alt.value() - self._over(q)) > .6:
            n = gp.aim_drop(n, self.lv, a, (a[0] + d * math.sin(yaw), a[1] + d * math.cos(yaw)), self.s_alt.value())
        return n

    def _over(self, q) -> float:
        """Metres between the planes and the highest ground on their way."""
        return q.pos[1] - gp._line_top(self.lv, (q.pos[0], q.pos[2]), gp.drop_end(q))

    def _edited(self, *_):
        q = self._get()
        if self.filling or q is None:
            return
        n = q
        if self.sel[0] == "A":
            return
        drop = q.kind == "O" and gp.is_drop(q)
        if drop:
            n = self._edited_drop(q)
        elif q.kind == "C":
            m = self.s_main.currentIndex()
            if m != (q.num("team") if q.main else 0):
                n = n.put("unableToChangeTeam", 1 if m else None).put("team", m or None)
                n = n.put("supplyGroupId", {0: 2, 1: 1, 2: -1}[m])
            if not m:
                sg = gp.join(int(self.s_order.value()), int(self.s_draw.value()), self.s_route.currentData())
                if m == (q.num("team") if q.main else 0) and sg != q.sgid:
                    n = n.put("supplyGroupId", sg)
                for k, w in (("timeToGetControl", self.s_get), ("timeToLoseControl", self.s_lose)):
                    if int(w.value()) != q.num(k, 30):
                        n = n.put(k, int(w.value()))
            if int(self.s_radius.value()) != q.num("radius", 50):
                n = n.put("radius", int(self.s_radius.value()))
            for k, w in (("areaValueTeam1", self.s_v1), ("areaValueTeam2", self.s_v2)):
                if int(w.value()) != q.num(k):
                    n = n.put(k, int(w.value()) or None)
        else:
            c = self.s_cp.currentData()
            if q.kind == "O":
                for t, w in ((1, self.s_car1), (2, self.s_car2)):
                    if w.text().strip() != q.vehicles.get(t, ""):
                        n = n.with_vehicle(t, w.text().strip() or None)
                for k, w, d in (("minSpawnDelay", self.s_min, 0), ("maxSpawnDelay", self.s_max, 0)):
                    if abs(w.value() - q.num(k, d) / 60) > 0.05:
                        n = n.put(k, int(round(w.value() * 60)))
                if self.s_start.isChecked() != (q.num("spawnDelayAtStart") == 1):
                    n = n.put("spawnDelayAtStart", 1 if self.s_start.isChecked() else None)
                if c is not None and c != q.cp:
                    n = replace(n, cp=c)
                    cp = next((i for i in self.g.of(self.lid, "C") if i.id == c), None)
                    n = n.put("team", cp.num("team") or None) if cp else n
            else:
                if c is not None and c != q.id:
                    n = n.put("setControlPointId", c)
                if int(self.s_group.value()) != q.num("setGroup"):
                    n = n.put("setGroup", int(self.s_group.value()) or None)
            if abs(self.s_yaw.value() - (q.rot or (0,))[0]) > 0.06:
                n = replace(n, rot=(round(self.s_yaw.value(), 3), *(q.rot or (0, 0, 0))[1:]))
        if n != q:
            before = self.state()
            self._put(n)
            self.push(before)
            self._layer_changed()

    def _panel(self):
        self.filling = True
        q = self._get()
        kind = None if q is None else "P" if self.sel[0] == "O" and gp.is_drop(q) else self.sel[0]
        for v in self.rows.values():
            for w in v:
                self.sf.setRowVisible(w, bool(kind) and w in self.rows[kind])
        self.sf.setRowVisible(self.s_del, bool(kind))
        self.sf.setRowVisible(self.s_more, bool(kind) and kind != "A")
        self.box_sel.setVisible(bool(kind) or self.tool == "gp")
        if kind == "A":
            self.s_info.setText("<b>Combat area</b><br>Ctrl + click on an edge adds a corner, on a corner removes it.")
            self.s_area.show_area(q)
        elif kind:
            self.s_info.setText(f"<b>{wrap(q.name)}</b>" + ("<br>number {0}, supplyGroupId {1}".format(q.id, q.sgid) if kind == "C" else ""))
            self.s_cp.clear()
            for c in self.g.of(self.lid, "C"):
                self.s_cp.addItem(f"{self.short(c)} ({c.id})", c.id)
            self.s_cp.setCurrentIndex(self.s_cp.findData(q.id))
            self.s_yaw.setValue((q.rot or (0,))[0])
            if kind == "C":
                m, s = q.num("team") if q.main else 0, gp.split(q.sgid)
                self.s_main.setCurrentIndex(m)
                self.s_seq.setEnabled(not m)
                self.s_order.setValue(s[0] if s else 1), self.s_draw.setValue(s[1] if s else 0)
                self.s_route.setCurrentIndex(self.s_route.findData(s[2] if s else 0))
                self.s_radius.setValue(q.num("radius", 50))
                self.s_get.setValue(q.num("timeToGetControl", 30)), self.s_lose.setValue(q.num("timeToLoseControl", 30))
                self.s_v1.setValue(q.num("areaValueTeam1")), self.s_v2.setValue(q.num("areaValueTeam2"))
            elif kind == "P":
                n = max(q.num("maxNrOfObjectSpawned", 1), 1)
                self.s_planes.setValue(n), self.s_every.setValue(q.num("minSpawnDelay") if n > 1 else 10), self.s_every.setEnabled(n > 1)
                self.s_dist.setValue(q.num("Distance")), self.s_alt.setValue(self._over(q))
                self.s_info.setText(f"<b>{wrap(q.name)}</b><br>" + self._flight(n, q.num("minSpawnDelay"), q.num("Distance")))
            elif kind == "O":
                self.s_car1.setText(q.vehicles.get(1, "")), self.s_car2.setText(q.vehicles.get(2, ""))
                self.s_min.setValue(q.num("minSpawnDelay") / 60), self.s_max.setValue(q.num("maxSpawnDelay") / 60)
                self.s_start.setChecked(q.num("spawnDelayAtStart") == 1)
            else:
                self.s_group.setValue(q.num("setGroup"))
        else:
            self.s_info.setText("Click a flag, vehicle, spawn point or area corner.")
        self.filling = False

    def delete(self):
        q = self._get()
        if q is None:
            return
        g = self.g
        if self.sel[0] == "A":
            g = replace(g, areas=tuple(a for a in g.areas if a is not q))
        else:
            tied = [i for i in g.of(self.lid) if i.kind != "C" and i.id == q.id] if q.kind == "C" else []
            if tied and QMessageBox.question(self.win, "Delete flag?", ("This flag has {0} vehicles and spawn points. "
                                                                             "Delete them together with it?").format(len(tied))) != QMessageBox.Yes:
                return
            g = replace(g, items=tuple(i for i in g.items if i is not q and i not in tied))
        self.sel = None
        self.change(g)
        self._layer_changed()

    # ---- rysowanie ----
    def short(self, i):
        return gp.label(i.name, self.cur())

    @staticmethod
    def _flight(n, every, dist) -> str:
        return f"{n} plane{'s' if n > 1 else ''}, {dist:.0f} m, about {dist / gp.SPEED:.0f} s in the air" + (f", one every {every} s" if n > 1 else "")

    def _way(self, a, b, y, c, lines, marks):
        """The flight on the screen: a level line with an arrow, and where it lies on the ground."""
        A, B = np.array([a[0], y, a[1]], float), np.array([b[0], y, b[1]], float)
        u = (B - A) / max(np.linalg.norm(B - A), 1e-6)
        s, k = np.array([u[2], 0, -u[0]]), min(np.linalg.norm(B - A) * .06, 60)
        lines += [(np.array([A, B]), c, False), (np.array([B - u * k + s * k * .5, B, B - u * k - s * k * .5]), c, False),
                  (self._edge(np.array([a, b], float), False), (*c[:3], .45), False)]
        lines += [(np.array([q, self.ground(q[0], q[2], 0)]), (*c[:3], .45), False) for q in (A, B)]
        marks.append((np.array([A, B]), c, 12.0))

    def _visible(self, f):
        r = self.route.currentData()
        s = gp.split(f.sgid)
        return r in (-1, None) or f.main or s is None or s[2] in (0, r)

    def draw(self, p=None):
        if self.lv is None or not self.active or self.filling:
            return
        I, V = self.g.of(self.lid), self.view
        lines, marks, labels, cars = [], [], [], []
        flags = [i for i in I if i.kind == "C" and self._visible(i)]
        up = lambda i, h: (i.pos[0], i.pos[1] + h, i.pos[2])
        for f in flags:
            c = TEAM[f.num("team") if f.num("team") in TEAM else 0]
            lines.append(self.circle(f.pos[0], f.pos[2], f.num("radius", 10), c))
            lines.append((np.array([f.pos, up(f, 12)], float), c, False))
            s = gp.split(f.sgid)
            t = "BASE" if f.main else "step {0}".format(s[0]) + (", route {0}".format(s[2]) if s[2] else "") + (", pick {0}".format(s[1]) if s[1] else "") if s \
                else "no order"
            labels.append((up(f, 12), f"{self.short(f)}\n{t}", c[:3]))
            marks.append((np.array([up(f, .5)], float), c, 14.0))
        M, only = gp.mains(flags), self.route.currentData()
        for r, steps in gp.routes(flags).items():
            if only not in (-1, None) and r not in (0, only):
                continue
            G = [M[1]] + steps + [M[2]]
            C = [np.mean([i.pos for i in s], 0) + (0, 9 + r * 1.5, 0) for s in G if s]
            if len(C) > 1:
                lines.append((np.array(C), ROUTE[r % 10], False))
        for i in I:
            if i.kind == "C":
                continue
            c = (.45, 1, .5, 1) if i.kind == "S" else (1, .8, .3, 1)
            if gp.is_drop(i) and i.num("Distance") > 0:
                c = TEAM.get(i.num("team"), TEAM[0])
                self._way((i.pos[0], i.pos[2]), gp.drop_end(i), i.pos[1], c, lines, marks)
                labels.append((up(i, 12), "Parachute drop\n" + self._flight(max(i.num("maxNrOfObjectSpawned", 1), 1), i.num("minSpawnDelay"), i.num("Distance")), c[:3]))
                continue
            a = math.radians((i.rot or (0,))[0])
            q = np.array(i.pos) + (0, .6, 0)
            marks.append((q[None], c, 9.0))
            lines.append((np.array([q, q + (4 * math.sin(a), 0, 4 * math.cos(a))]), c, False))
            if i.kind == "O":
                v = next(iter(i.vehicles.values()), None)
                if v:
                    cars.append(Obj(v, *i.pos, *(i.rot or (0, 0, 0))))
                if np.linalg.norm(np.array(i.pos) - V.eye) < 260:
                    labels.append((up(i, 3.5), v or "no vehicle", c[:3]))
        for a in self.g.areas:
            if a.layer in (self.lid, 1) and len(a.pts) > 1:
                P = np.array(a.pts)
                c = (1, 1, 1, 1) if a.team == 0 else TEAM.get(a.team, TEAM[0])
                lines.append((self._edge(P, True), c, False))
                marks.append((self.ground(P[:, 0], P[:, 1], 1), c, 9.0))
                if a.team or a.inverted:
                    m = P.mean(0)
                    labels.append((self.ground(*m, 15), ("no entry for " if a.inverted else "only here: ") + (self.team(a.team) if a.team else "everyone"), c[:3]))
        q = self._get()
        if q is not None:
            at = self.ground(*np.array(q.pts).T, 1) if self.sel[0] == "A" else np.array([up(q, .6)])
            marks.append((at, (1, .85, .1, 1), 17.0))
        if self.pts and self.tool == "gpdrop":
            b = p or self.pts[0]
            top = gp._line_top(self.lv, self.pts[0], b)
            c = TEAM[self.d_team.currentIndex() + 1]
            if p:
                self._way(self.pts[0], b, top + self.d_above.value(), c, lines, marks)
            marks.append((self.ground(*self.pts[0], 1)[None], c, 14.0))
            self.d_info.setText(self._flight(int(self.d_planes.value()), int(self.d_every.value()), math.dist(self.pts[0], b)))
        elif self.pts:
            P = np.array(self.pts + ([p] if p else []))
            marks.append((self.ground(P[:, 0], P[:, 1], 1), (1, .8, .2, 1), 11.0))
            if len(P) > 1:
                lines.append((self._edge(P, False), (1, .8, .2, 1), False))
        V.lines, V.marks, V.labels = lines, marks, labels
        V.set_extra(cars)
        self._panel()
        if p is None:
            self._check()

    def _edge(self, P, loop):
        """Linia po terenie, a nie przez niego."""
        if loop:
            P = np.r_[P, P[:1]]
        out = [P[:1]]
        for a, b in zip(P[:-1], P[1:]):
            n = max(int(np.hypot(*(b - a)) / 12), 1)
            out.append(a + (b - a) * np.linspace(0, 1, n + 1)[1:, None])
        Q = np.concatenate(out)
        return self.ground(Q[:, 0], Q[:, 1], 1.0)

    def problems(self):
        lib = self.win.ext[0].lib
        hand = [Problem("Factions", f"Team {i + 1} has the army “{n}” set by hand in Init.con. Choose a PR faction in Factions and tickets.", 0.0, 0.0)
                for i, n in enumerate(self.setup.manual) if n]
        return hand + gp.check(self.g, (lambda v: v.lower() in lib.templates or v.lower() in lib.vehicles) if lib else None, self.lv)

    def _check(self):
        l = self.cur()
        self.errors.clear()
        if l is None:
            return
        P = [p for p in self.problems() if p.kind == "Gameplay {0}".format(l.name)]
        for p in P:
            i = QListWidgetItem(p.text)
            i.setData(Qt.UserRole, (p.x, p.z) if p.x or p.z else None)
            self.errors.addItem(i)
        if not P:
            self.errors.addItem("No issues" if any(i.layer == l.id for i in self.g.items) else "This mode is still empty")
        self.errors.setFixedHeight(min(26 + 34 * len(P), 170))
        self.b_fix.setVisible(bool(gp.misnamed(self.g, self.lv, l) or gp.decaying(self.g, l) or gp.blocked(self.g, l)))

    # ---- mysz ----
    def _near(self):
        """Najbliższy kursorowi obiekt albo róg strefy: (rodzaj, nazwa[, róg])."""
        m, c = [], []
        for i in self.g.of(self.lid):
            if i.kind != "C" or self._visible(i):
                m.append((i.kind, i.name))
                c.append((i.pos[0], i.pos[1] + .6, i.pos[2]))
                if i.kind == "O" and gp.is_drop(i) and i.num("Distance") > 0:
                    e = gp.drop_end(i)
                    m.append(("O", i.name, "end"))
                    c.append((e[0], i.pos[1], e[1]))
        for a in self.g.areas:
            if a.layer in (self.lid, 1):
                for k, p in enumerate(a.pts):
                    m.append(("A", a.name, k))
                    c.append(self.ground(*p, 1))
        if not m:
            return None
        S, ok = self.view.screen(np.array(c, float))
        q = self.view._last
        d = np.where(ok, np.hypot(S[:, 0] - q.x(), S[:, 1] - q.y()), 1e9)
        k = int(d.argmin())
        return m[k] if d[k] < 16 else None

    def owner(self, x, z):
        """Flaga, do której należy nowy pojazd albo punkt: wybrana na liście albo najbliższa."""
        F, want = self.g.of(self.lid, "C"), self.n_cp.currentData()
        if want is not None and (f := next((f for f in F if f.id == want), None)):
            return f
        return min(F, key=lambda f: math.dist((f.pos[0], f.pos[2]), (x, z)), default=None)

    def press(self, x, z, mods):
        t, ctrl = self.tool, bool(mods & Qt.ControlModifier)
        if math.isnan(x):
            return
        if t == "gp":
            n = self._near()
            q = None
            if ctrl:
                if n and n[0] == "A":
                    self.sel = n
                    q = self._get()
                    if len(q.pts) > 3:
                        before = self.state()
                        self._put(replace(q, pts=q.pts[:n[2]] + q.pts[n[2] + 1:]))
                        self.push(before)
                elif self.sel and self.sel[0] == "A" and (q := self._get()):
                    before = self.state()
                    P = np.array(q.pts)
                    A, B, C = P, np.roll(P, -1, 0), np.array([x, z])
                    u = np.clip(((C - A) * (B - A)).sum(1) / np.maximum(((B - A) ** 2).sum(1), 1e-9), 0, 1)
                    k = int(np.hypot(*(A + u[:, None] * (B - A) - C).T).argmin()) + 1
                    self._put(replace(q, pts=q.pts[:k] + ((round(float(x), 3), round(float(z), 3)),) + q.pts[k:]))
                    self.push(before)
            else:
                self.sel = n
                if n:
                    self.mv = {"before": self.state(), "px": QPointF(self.view._last), "at": (x, z), "q": self._get(), "on": False}
                    if n[0] == "O" and gp.is_drop(self.mv["q"]):
                        self.mv["over"] = self._over(self.mv["q"])
            self.draw()
            return
        l = self._need_layer()
        if t == "gparea":
            self.pts.append((x, z))
            self.draw((x, z))
            return
        if t == "gpdrop":
            self._drop(l, x, z)
            return
        before, F = self.state(), self.owner(x, z)
        if t == "gpflag":
            m = self.n_main.currentIndex()
            o, r = int(self.n_order.value()), self.n_route.currentData()
            new = gp.new_flag(self.g, self.lv, l, self.n_name.text(), x, z, m, None if m else gp.join(o, int(self.n_draw.value()), r))
        elif F is None:
            self.say("First place the flag or main base this will belong to")
            return
        elif t == "gpcar":
            v = self._car()
            if not v:
                return
            if v.lower() == gp.CACHE and gp.mains(self.g.of(self.lid, "C"))[1]:
                F = gp.mains(self.g.of(self.lid, "C"))[1][0]           # caches belong to the base of team 1, wherever they lie
            s = int(self.n_delay.value() * 60)
            new = gp.new_spawner(self.g, self.lv, l, F, v, x, z, 0, (s, s), self.n_start.isChecked())
        else:
            new = gp.new_spawn(self.g, self.lv, l, F, x, z)
        self.g = replace(self.g, items=self.g.items + (new,))
        self.sel = new.kind, new.name
        self.mv = {"before": before, "turn": True, "at": (x, z), "on": True}
        self._fill_layers(l.id)
        if t != "gpflag":
            self.say("Belongs to: {0}".format(self.short(F)))

    def _drop(self, l, x, z):
        t, h = self.d_team.currentIndex() + 1, self.lv.half
        base = next(iter(gp.mains(self.g.of(self.lid, "C"))[t]), None)
        if base is None:
            self.say(f"First place the main base of team {t}. The planes belong to it")
            return
        p = tuple(float(np.clip(v, -h, h)) for v in (x, z))
        if not self.pts:
            self.pts = [p]
            self.draw(p)
            return
        if math.dist(self.pts[0], p) < 100:
            self.say("The planes have to fly at least 100 m")
            return
        i = gp.new_drop(self.g, self.lv, l, base, self.pts[0], p, int(self.d_planes.value()), int(self.d_every.value()), self.d_above.value())
        self.pts, self.sel = [], ("O", i.name)
        self.change(replace(self.g, items=self.g.items + (i,)))
        self._fill_layers(l.id)

    def drag(self, x, z, dt):
        m, q = self.mv, self._get()
        if not m or q is None or math.isnan(x):
            return
        if m.get("turn"):
            if q.kind != "C" and math.dist(m["at"], (x, z)) > 1:
                self._put(replace(q, rot=(round(math.degrees(math.atan2(x - m["at"][0], z - m["at"][1])), 3), 0.0, 0.0)))
                self.draw((x, z))
            return
        if not m["on"] and (QPointF(self.view._last) - m["px"]).manhattanLength() < 5:
            return
        m["on"] = True
        o = m["q"]
        if self.sel[0] == "A":
            k, h = self.sel[2], self.lv.half
            p = tuple(round(float(np.clip(v, -h, h)), 3) for v in (x, z))
            self._put(replace(o, pts=o.pts[:k] + (p,) + o.pts[k + 1:]))
        else:
            if o.kind == "O" and gp.is_drop(o) and o.num("Distance") > 0:
                a, b, d = (o.pos[0], o.pos[2]), gp.drop_end(o), (x - m["at"][0], z - m["at"][1])
                put = lambda q: tuple(float(np.clip(v + w, -self.lv.half, self.lv.half)) for v, w in zip(q, d))
                if len(self.sel) > 2:
                    a, b = a, put(b)
                else:
                    a, b = put(a), put(b)
                if math.dist(a, b) >= 100:
                    self._put(gp.aim_drop(o, self.lv, a, b, m["over"]))
                self.draw((x, z))
                return
            nx, nz = o.pos[0] + x - m["at"][0], o.pos[2] + z - m["at"][1]
            y = o.pos[1] + float(self.lv.height_at(nx, nz)) - float(self.lv.height_at(o.pos[0], o.pos[2]))
            self._put(replace(o, pos=(round(nx, 3), round(y, 3), round(nz, 3))))
        self.draw((x, z))

    def release(self):
        m, self.mv = self.mv, None
        if m and m["on"] and self.state() != m["before"]:
            self.push(m["before"])
            self.draw()

    def hover(self, p):
        if self.pts and p:
            self.draw(p)

    def double(self, x, z):
        if self.tool == "gparea":
            self.finish()
        elif self.tool == "gp" and self.sel and self.sel[0] != "A":
            self.mv = None
            self.settings()

    def finish(self):
        P, self.pts = self.pts, []
        P = [p for i, p in enumerate(P) if i == 0 or math.dist(p, P[i - 1]) > 1]
        if len(P) > 2:
            a = gp.new_area(self.g, self._need_layer(), P, self.n_team.currentIndex())
            self.sel = "A", a.name, 0
            self.change(replace(self.g, areas=self.g.areas + (a,)))
        self.draw()

    def key(self, e):
        k, shift = e.key(), bool(e.modifiers() & Qt.ShiftModifier)
        turn = {Qt.Key_Comma: -1, Qt.Key_Less: -1, Qt.Key_Period: 1, Qt.Key_Greater: 1}.get(k)
        q = self._get()
        if turn and q is not None and self.sel[0] in "OS":
            r = q.rot or (0.0, 0.0, 0.0)
            before = self.state()
            self._put(replace(q, rot=(round((r[0] + turn * (1 if shift else 15) + 180) % 360 - 180, 3), *r[1:])))
            self.push(before)
            self.draw()
        elif k == Qt.Key_Delete:
            self.delete()
        elif self.tool == "gparea" and k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif self.tool == "gparea" and k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self.draw()
        elif k == Qt.Key_Escape:
            self.pts, self.sel = [], None
            self.draw()
        else:
            return False
        return True


class SetupDialog(QDialog):
    """Factions, tickets and view distance of the whole map, and factions of the chosen mode only."""

    def __init__(self, t: GameTools):
        from .app import buttons, spin
        super().__init__(t.win)
        self.old, self.modes, l = t.setup, t.modes, t.cur()
        s = self.old
        self.setWindowTitle("Factions and tickets")
        lay = QVBoxLayout(self)
        b = QGroupBox("Whole map")
        lay.addWidget(b)
        f = QFormLayout(b)
        table = factions.table(t.win.mod)

        def box(first: str, code: str):
            c = QComboBox(editable=True, insertPolicy=QComboBox.NoInsert, minimumWidth=380)
            c.addItem(first, "")
            for k, n in table.items():
                c.addItem(f"{n} ({k})", k)
            if code and c.findData(code) < 0:
                c.addItem(f"{code} (unknown to this mod)", code)
            c.setCurrentIndex(max(c.findData(code), 0))
            c.completer().setFilterMode(Qt.MatchContains)
            c.completer().setCompletionMode(QCompleter.PopupCompletion)
            c.setMaxVisibleItems(25)
            return c
        self.f = [box(f"{s.manual[i]}: set by hand in Init.con" if s.manual[i] else "not set", s.faction[i]) for i in (0, 1)]
        for i, c in enumerate(self.f):
            f.addRow(f"Team {i + 1}", c)
        g = QGridLayout()
        for c, h in enumerate(("Size", "Team 1 tickets", "Team 2 tickets")):
            g.addWidget(QLabel(h), 0, c)
        self.t = {}
        for r, (a, n) in enumerate(gp.SIZES.items(), 1):
            g.addWidget(QLabel(f"{n} ({a})"), r, 0)
            for k in (1, 2):
                q = self.t[a, k] = spin(s.tickets.get((a, k), 500), 1, 9999, 50, 0)
                g.addWidget(q, r, k)
        f.addRow(g)
        self.b = [spin(v, 0, 1000, 5, 0, " per minute") for v in s.bleed]
        f.addRow("Team 1 ticket loss", self.b[0])
        f.addRow("Team 2 ticket loss", self.b[1])
        self.v = spin(s.view or 700, 100, max(5000, s.view), 25, 0, " m")
        f.addRow("View distance", self.v)
        self.one = None
        if l and len(l.modes) == 1 and len(l.sizes) == 1:
            m = self.one = ml.get(t.modes, l.modes[0], l.sizes[0])
            b = QGroupBox(f"Only in {m.label}")
            lay.addWidget(b)
            f = QFormLayout(b)
            self.mf = [box("as in the whole map", m.faction[i]) for i in (0, 1)]
            self.mt = [spin(m.tickets[i], 0, 9999, 50, 0) for i in (0, 1)]
            for i in (0, 1):
                self.mt[i].setSpecialValueText("as above")
                f.addRow(f"Team {i + 1}", self.mf[i])
            f.addRow("Team 1 tickets", self.mt[0])
            f.addRow("Team 2 tickets", self.mt[1])
            f.addRow(beside(QLabel("Bases of another faction"), "They usually need other objects too: Objects → Object layer → Add for a mode."))
        lay.addWidget(beside(QLabel("About the names"), "These are the names and codes of Project Reality, not of BF2: “us” is the Marine Corps, “usa” the Army. "
                             "CO-OP versions are only for the CO-OP mode."))
        lay.addWidget(buttons(self, "Apply"))

    @staticmethod
    def _code(c: QComboBox) -> str:
        i = c.findText(c.currentText())                 # the text may be typed
        return c.itemData(i) if i >= 0 else c.currentData() or ""

    def result_setup(self) -> tuple[gp.Setup, tuple]:
        s = gp.Setup(tuple(map(self._code, self.f)), {k: int(q.value()) for k, q in self.t.items()},
                     tuple(int(q.value()) for q in self.b), int(self.v.value()), self.old.suffix)
        s = replace(s, manual=tuple("" if a else m for a, m in zip(s.faction, self.old.manual)))
        M = self.modes
        if self.one:
            F = [self._code(c) for c in self.mf]
            if any(F):                                  # the game needs both teams here
                F = [a or b for a, b in zip(F, s.faction)]
            elif any(self.one.faction):                 # there is no way back but naming the factions of the whole map
                F = list(s.faction)
            n = replace(self.one, faction=tuple(F), tickets=tuple(int(q.value()) for q in self.mt))
            if n != self.one:
                M = ml.put(M, n)
        return s, M
