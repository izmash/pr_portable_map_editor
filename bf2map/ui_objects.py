"""Narzędzia obiektów: zaznaczanie, stawianie z biblioteki, rzędy, pędzel, grupy, budynki z OSM i kontrola mapy."""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSizePolicy, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from . import edit, effects, geo, growth, objects as ob, osm, snap
from .ext import Ext
from .ui_gizmo import COLOR, MOVE, ROT, TURN, Gizmo, ValuesDialog
from .ui_layers import ObjectLayers
from .ui_place import PlaceFit
from .ui_replace import ReplaceDialog
from .ui_shell import Fold

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache" / "objects.json"
GROUPS = ROOT / "groups"
YELLOW = (1, .8, .2, 1)
# szablony mają angielskie nazwy, a szuka się po polsku
WORDS = {"dom": "house", "płot": "fence", "mur": "wall", "ściana": "wall", "beczk": "barrel", "skrzyni": "crate",
         "kamie": "rock", "skał": "rock", "work": "sandbag", "most": "bridge", "kości": "church", "stodoł": "barn",
         "lamp": "lamp", "latarni": "lamp", "słup": "pole", "wrak": "wreck", "namiot": "tent", "sian": "hay",
         "bunkier": "bunker", "dym": "smoke", "ogie": "fire", "drut": "wire", "znak": "sign", "szop": "shed",
         "wież": "tower", "kontener": "container", "gruz": "rubble", "drzew": "tree", "krzak": "bush", "żywopłot": "hedge",
         "okno": "window", "drzwi": "door", "schod": "stair", "brama": "gate", "stół": "table", "krzesł": "chair",
         "opon": "tire", "śmie": "trash", "grob": "grave", "pociąg": "train", "tory": "rail", "studni": "well",
         "garaż": "garage", "szkoł": "school", "fabryk": "factory", "magazyn": "warehouse", "sklep": "shop"}


def clip_get() -> str:
    return QApplication.clipboard().text()[:20_000_000]


def clip_set(text: str) -> None:
    QApplication.clipboard().setText(text)


def _mask(text: str):
    """Funkcja sprawdzająca nazwę: wszystkie słowa, także polskie odpowiedniki."""
    alts = []
    for w in text.lower().split():
        alts.append([w] + [en for pl, en in WORDS.items() if w.startswith(pl) or (len(w) > 2 and pl.startswith(w))])
    return lambda s: all(any(a in s for a in q) for q in alts)


class ObjectTools(ObjectLayers, Ext):
    PART = "objects"
    SECTION, KEY, BRUSH = "Objects", "objects", {"objbrush"}
    TOOLS = [("obj", "Select / move", ("Click selects, arrows and rings move and rotate (Ctrl+1, Ctrl+2), double-click "
                                               "opens a window with exact values. Dragging the object moves it over the "
                                               "terrain, with Ctrl it copies. Shift adds to the selection, a box from an empty "
                                               "spot selects many. Comma and full stop rotate (with Shift by 1°), PageUp and "
                                               "PageDown change the height, Delete removes, Ctrl+D duplicates. Rotating with "
                                               "Ctrl jumps by 45°. Ctrl+C and Ctrl+V copy and paste objects under the cursor, "
                                               "Ctrl+Shift+C and Ctrl+Shift+V only the position with rotation.")),
             ("objadd", "Place object", ("Choose an object from the list and click the place. Dragging with the middle "
                                              "button rotates the object before you place it, and a middle click changes the "
                                              "rotation axis. Comma and period, Shift + wheel and dragging while placing rotate "
                                              "too. With Ctrl the rotation jumps by 45°, Esc resets it. Shift + middle button "
                                              "pans the view.")),
             ("objline", "Row of objects", ("Fences, walls, hedges, poles: click points, double-click or Enter places them, "
                                               "Backspace removes a point, Esc cancels.")),
             ("objbrush", "Scatter with brush", "Randomly scatters objects from the brush list. With Ctrl removes them."),
             ("objgroup", "Insert group", ("Inserts a saved set of objects, e.g. a whole farm. You save one in “Select / "
                                              "move”. Dragging with the middle button, comma and period rotate, with Ctrl by "
                                              "45°."))]

    def __init__(self, win):
        self.lib, self.objs, self.sel = None, [], set()
        self.own, self.placing = None, False            # a pivot put by hand: (ids, place in the first of them); waiting for the click
        self._init_layers()
        self.pose, self.kind, self.names = np.zeros((0, 6)), np.zeros(0, int), []
        self.pts, self.yaw, self.mv, self.band0, self.groups = [], 0.0, None, None, {}
        self.scatter, self.busy, self.filling, self.want, self.worker = None, None, False, "", None
        self.gizmo, self.giz, self.snapped = None, None, None
        self.bank, self.turned = {"pitch": 0.0, "roll": 0.0}, None
        super().__init__(win)

    # ---- panel ----
    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self._layer_box()                               # okno pokazuje ją nad każdym narzędziem działu
        # zaznaczenie
        b = self.box_sel = QGroupBox("Selection")
        f = QFormLayout(b)
        self.info = QLabel("Nothing selected", wordWrap=True)
        f.addRow(self.info)
        f.addRow(self._gizmo_box(spin))
        self.sel_body = QWidget()                       # liczby i przyciski dopiero, gdy jest co zmieniać
        f.addRow(self.sel_body)
        f = QFormLayout(self.sel_body)
        f.setContentsMargins(0, 0, 0, 0)
        self.num, g = {}, QGridLayout()
        for i, (k, t, lo, hi, d, s) in enumerate((("x", "x", -9999, 9999, 2, " m"), ("yaw", "rotation", -360, 360, 1, "°"),
                                                  ("y", "height", -999, 9999, 2, " m"), ("pitch", "pitch", -180, 180, 1, "°"),
                                                  ("z", "z", -9999, 9999, 2, " m"), ("roll", "roll", -180, 180, 1, "°"))):
            q = self.num[k] = spin(0, lo, hi, 0.5 if i % 2 == 0 else 5, d, s)
            q.setKeyboardTracking(False)
            q.valueChanged.connect(lambda v, k=k: self._typed(k, v))
            g.addWidget(QLabel(t), i // 2, i % 2 * 2)
            g.addWidget(q, i // 2, i % 2 * 2 + 1)
        f.addRow(g)
        self.follow = QCheckBox("Follow the terrain when moving", checked=True)
        f.addRow(self.follow)
        g, more = QGridLayout(), QWidget()
        g2 = QGridLayout(more)
        g2.setContentsMargins(0, 0, 0, 0)
        for i, (t, fn, tip) in enumerate((
                ("To the ground", self.to_ground, "Puts the object’s anchor point on the terrain"),
                ("Fit to slope", self.to_slope, "Tilts the object with the terrain"),
                ("Copy (Ctrl+C)", self.copy, "To paste here or on another map"),
                ("Paste (Ctrl+V)", self.paste, "Pastes the copied objects under the cursor"),
                ("Copy transform", self.copy_pose, "Position and rotation of this object (Ctrl+Shift+C)"),
                ("Paste transform", self.paste_pose, ("Gives the selected objects the copied position and rotation "
                                                              "(Ctrl+Shift+V)")),
                ("Duplicate (Ctrl+D)", self.duplicate, ""), ("Delete (Delete)", self.delete, ""),
                ("Select the same kind", self.select_same, "All such objects on the map"),
                ("Save as group…", self.save_group, "To insert it with one click"),
                ("Paste position only", lambda: self.paste_pose(turn=False), "The rotation stays the same"),
                ("Paste rotation only", lambda: self.paste_pose(move=False), "The position stays the same"),
                ("Replace… (Ctrl+H)", self.replace_dialog, "Swaps the selected objects, or all of a kind, for others"),
                ("Exact values…", self.values, "Double-clicking the object opens the same window"),
                ("Straighten", self.upright, "Removes pitch and roll"),
                ("Pick for placing", self.pick_up, "Selects the same object in the library"),
                ("Level terrain under it", self.level_under, "Raises or lowers the ground to the height of the object"))):
            p = QPushButton(t, toolTip=tip, clicked=lambda _=0, fn=fn: fn())
            (g if i < 11 else g2).addWidget(p, i // 2, i % 2)
        f.addRow(g)
        f.addRow(Fold(self.win, "More for the selected", more))
        lay.addWidget(b)
        # biblioteka
        b = self.box_lib = QGroupBox("Object library")
        f = QVBoxLayout(b)
        self.search = QLineEdit(placeholderText="Search, e.g. house, fence, sandbag", clearButtonEnabled=True)
        self.search.textChanged.connect(self._filter)
        self.cat = QComboBox()
        self.cat.setMaxVisibleItems(30)
        self.cat.currentIndexChanged.connect(self._filter)
        self.items = QListWidget()
        self.items.setFixedHeight(150)
        self.items.setUniformItemSizes(True)
        self.items.currentRowChanged.connect(self._picked)
        self.count = QLabel()
        self.count.setObjectName("hint")
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedHeight(132)
        for q in (self.search, self.cat, self.items, self.count, self.pic):
            f.addWidget(q)
        self.thumb = QTimer(interval=60, timeout=self._thumb)
        lay.addWidget(b)
        # opcje stawiania
        b = self.box_opt = QGroupBox("Settings")
        f = self.form = QFormLayout(b)
        self.rand = QCheckBox("Random rotation after each placement")
        self.lean = QCheckBox("Tilt with the slope")
        self.spin_axis = QComboBox(toolTip="The middle mouse button rotates this axis. Clicking it changes the axis.")
        for k, t in (("yaw", "horizontal (yaw)"), ("pitch", "tilt (pitch)"), ("roll", "bank (roll)")):
            self.spin_axis.addItem(t, k)
        self.lift = spin(0, -50, 100, 0.1, 2, " m")
        self.gap = spin(0, 0, 200, 1, 1, " m")
        self.gap.setSpecialValueText("touching")
        self.slope = QCheckBox("Tilt along the terrain slope", checked=True)
        self.flip = QCheckBox("Turn the front to the other side")
        self.palette = QListWidget()
        self.palette.setFixedHeight(84)
        row = QHBoxLayout()
        row.addWidget(QPushButton("Add from library", clicked=lambda: self._pal(True)))
        row.addWidget(QPushButton("Remove from list", clicked=lambda: self._pal(False)))
        self.pal_btns = QWidget()
        self.pal_btns.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.space = spin(4, 0.3, 200, 0.5, 1, " m")
        self.avoid = QCheckBox("Avoid roads", checked=True)
        self.group = QComboBox()
        self.group.currentIndexChanged.connect(lambda *_: self._ghost())
        self.each = QCheckBox("Each object at its own terrain height", checked=True)
        self.del_group = QPushButton("Delete this group from disk", clicked=self.remove_group)
        f.addRow("Group", self.group)
        f.addRow(self.each)
        f.addRow(self.del_group)
        f.addRow("Brush objects", self.palette)
        f.addRow(self.pal_btns)
        f.addRow("Gap between them", self.space)
        f.addRow(self.avoid)
        f.addRow("Gap", self.gap)
        f.addRow(self.slope)
        f.addRow(self.flip)
        f.addRow("Rotate", self.spin_axis)
        f.addRow(self.rand)
        f.addRow(self.lean)
        f.addRow("Above ground", self.lift)
        for q in (self.gap, self.lift):
            q.valueChanged.connect(lambda *_: self._ghost())
        for q in (self.slope, self.flip, self.lean, self.each):
            q.toggled.connect(lambda *_: self._ghost())
        lay.addWidget(b)
        lay.addStretch(1)
        self._load_groups()
        return w

    ROWS = {"objadd": ("spin_axis", "rand", "lean", "lift"), "objline": ("gap", "slope", "flip", "lift"),
            "objbrush": ("palette", "pal_btns", "space", "avoid", "lean", "lift"), "objgroup": ("group", "each", "del_group")}

    def select(self, tool):
        self.pts, self.mv, self.band0, self.giz, self.snapped = [], None, None, None, None
        self.view.sky_clicks = tool == "obj"
        self.view.turner = self if tool in ("objadd", "objgroup") else None
        self.view.set_ghost([])                         # podgląd z poprzedniego narzędzia
        self.bank, self.turned = {"pitch": 0.0, "roll": 0.0}, None
        self.box_sel.setVisible(tool == "obj")
        self.box_lib.setVisible(tool in ("objadd", "objline", "objbrush"))
        self.box_opt.setVisible(tool != "obj")
        for names in self.ROWS.values():
            for n in names:
                self.form.setRowVisible(getattr(self, n), n in self.ROWS.get(tool, ()))
        self.yaw = 0.0
        if tool == "objbrush" and self.view.brush_radius > 60:
            self.win.radius.setValue(15)
        self._marks()

    def leave(self):
        self.view.sky_clicks, self.view.band, self.pts = False, None, []
        self.view.labels, self.view.gizmo, self.giz = [], None, None
        self.view.turner = self.view._turn = self.turned = None
        self.view.set_ghost([])
        self.sel = set()
        self._tint()
        self.thumb.stop()

    # ---- biblioteka ----
    def load_library(self):
        from .app import Worker
        self.stop()
        mod = self.win.mod
        self.lib = None
        self.count.setText("Loading the object library…")
        w = self.worker = Worker(lambda pr: ob.Library(mod).load(CACHE, pr, w.isInterruptionRequested), self.win)
        w.progress.connect(self.count.setText)
        w.done.connect(self._library)
        w.failed.connect(lambda m: self.count.setText("Could not load the library: {0}".format(m)))
        w.start()

    def stop(self):
        """Przerywa wczytywanie. Program zamknięty w jego trakcie kończyłby się awarią (QThread zniszczony w biegu)."""
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait()

    def _library(self, lib):
        self.lib = lib
        self._attach()

    def _attach(self):
        """Łączy bibliotekę z otwartą mapą, gdy jedno i drugie jest gotowe."""
        if self.lib is None:
            return
        path = self.lv.path if self.lv else None
        self.lib.set_level(path)
        self.view.set_models(ob.Models(self.lib, self.win.mod, path, self.win.suffix))
        self.view.set_effects(effects.Source(self.lib))
        self.all = sorted(self.lib.placeable(), key=lambda t: (-self.lib.usage[t.name.lower()], t.name.lower()))
        cats = {}
        for t in self.all:
            c = "Effects (smoke, fire…)" if t.type == "effectbundle" or t.name.lower().startswith(("ambstat", "amdstat")) else t.category
            cats.setdefault(c, []).append(t)
        self.cats = cats
        self.filling = True
        cur = self.cat.currentData()
        self.cat.clear()
        for t, d in (("Most used on PR maps", ""), ("Already on this map", "*")):
            self.cat.addItem(t, d)
        for c in sorted(cats, key=lambda c: (not c.startswith("Effects"), c)):
            self.cat.addItem(f"{c} ({len(cats[c])})", c)
        self.cat.setCurrentIndex(max(self.cat.findData(cur), 0))
        self.filling = False
        self._filter()
        self.refresh()

    def _filter(self, *_):
        if self.lib is None or self.filling:
            return
        c, text = self.cat.currentData(), self.search.text().strip()
        if c == "*":
            here = {n: 0 for n in self.names}
            pool = [t for t in self.all if t.name.lower() in here]
        else:
            pool = self.cats.get(c, self.all)
        ok = _mask(text)
        hit = [t for t in pool if ok(t.name.lower())] if text else pool
        cur = self.name()
        self.items.blockSignals(True)
        self.items.clear()
        for t in hit[:800]:
            i = QListWidgetItem(t.name)
            i.setData(Qt.UserRole, t.name)
            i.setToolTip(t.run)
            self.items.addItem(i)
        self.items.blockSignals(False)
        row = next((i for i, t in enumerate(hit[:800]) if t.name == cur), 0)
        self.items.setCurrentRow(row)
        self.count.setText("{0} objects".format(len(hit)) + (", showing the 800 most common" if len(hit) > 800 else ""))
        self._picked()

    def name(self) -> str | None:
        i = self.items.currentItem()
        return i.data(Qt.UserRole) if i else None

    def choose(self, name: str):
        self.search.clear()
        self.cat.setCurrentIndex(0)
        t = next((t for t in self.all if t.name.lower() == name.lower()), None)
        if t is None:
            return False
        for i in range(self.items.count()):
            if self.items.item(i).data(Qt.UserRole) == t.name:
                self.items.setCurrentRow(i)
                return True
        self.search.setText(t.name)
        return self.name() == t.name

    def _picked(self, *_):
        self.want = self.name() or ""
        self.pic.setText("…" if self.want else "")
        self.thumb.start()
        self._ghost()

    def _thumb(self):
        if not self.want or self.lib is None:
            self.thumb.stop()
            return
        q = self.view.thumbnail(self.want.lower(), 230, 125)
        if q is None:
            return
        self.thumb.stop()
        b = self.lib.bounds(self.want.lower())
        if b is None and (q := self.view.effect_picture(self.want.lower(), 230, 125)):
            self.pic.setPixmap(QPixmap.fromImage(q))
            return
        if b is None:
            t = self.lib.templates.get(self.want.lower())
            self.pic.setText("Effect without a model.\nIt will be marked with a point on the map." if t else "No model")
            return
        px, d = QPixmap.fromImage(q), b[1] - b[0]
        p = QPainter(px)
        p.setPen(QColor(235, 235, 235))
        p.drawText(px.rect().adjusted(5, 3, -5, -3), Qt.AlignBottom | Qt.AlignLeft,
                   "{0:.1f} × {1:.1f} m, height {2:.1f} m".format(d[0], d[2], d[1]))
        p.end()
        self.pic.setPixmap(px)

    # ---- gizmo i przyciąganie ----
    STEPS = (("teren", 1.0), ("teren", 0.5), ("", 0.1), ("", 0.25), ("", 0.5), ("", 1.0), ("", 2.0), ("", 4.0), ("", 8.0))

    def _gizmo_box(self, spin):
        cfg = {"mode": MOVE, "axes": False, "grid": False, "step": 0, "angle": 15.0, "objects": False, **self.win.cfg.get("gizmo", {})}
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(0, 4, 0, 4)
        self.b_mode = {}
        for i, (k, t, tip) in enumerate(((MOVE, "Move", "Ctrl+1"), (TURN, "Rotate", "Ctrl+2"))):
            b = self.b_mode[k] = QToolButton(text=t, checkable=True, toolTip=tip, objectName="tool", clicked=lambda _=0, k=k: self.set_mode(k))
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setChecked(k == cfg["mode"])
            g.addWidget(b, 0, i)
        self.local = QCheckBox("Object axes", checked=cfg["axes"], toolTip=("Arrows follow the object's walls instead of "
                                                                                 "the map axes"))
        g.addWidget(self.local, 1, 0)
        self.snap_obj = QCheckBox("Snap to objects", checked=cfg["objects"], toolTip=("Brings corners and sides up to "
                                                                                                 "neighbouring objects (Ctrl+4)"))
        g.addWidget(self.snap_obj, 1, 1)
        self.snap_grid = QCheckBox("Snap to grid", checked=cfg["grid"], toolTip=("Position and angle move in the chosen "
                                                                                               "steps (Ctrl+3)"))
        g.addWidget(self.snap_grid, 2, 0, 1, 2)
        self.step = QComboBox()
        for k, v in self.STEPS:
            self.step.addItem("{0:g} m".format(v) if not k else "Terrain grid" if v == 1 else "Half terrain grid")
        self.step.setCurrentIndex(cfg["step"])
        self.turn = spin(cfg["angle"], 0.5, 90, 5, 1, "°")
        g.addWidget(self.step, 3, 0)
        g.addWidget(self.turn, 3, 1)
        for q in (self.local, self.snap_obj, self.snap_grid):
            q.toggled.connect(self._gizmo_set)
        self.step.currentIndexChanged.connect(self._gizmo_set)
        self.turn.valueChanged.connect(self._gizmo_set)
        self.b_pivot = QToolButton(text="Own pivot (Ctrl+5)", checkable=True, objectName="tool", clicked=lambda: self.pivot_button())
        self.b_pivot.setToolTip("A temporary pivot: click any place, e.g. a corner of a house or a hinge, and the selected objects\n"
                                "move and rotate around it until you select something else")
        self.b_pivot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        g.addWidget(self.b_pivot, 4, 0, 1, 2)
        self._gizmo_rows()
        return w

    def _gizmo_rows(self):
        self.step.setEnabled(self.snap_grid.isChecked())
        self.turn.setEnabled(self.snap_grid.isChecked())

    def _gizmo_set(self, *_):
        self._gizmo_rows()
        self.win.cfg["gizmo"] = {"mode": next(k for k, b in self.b_mode.items() if b.isChecked()), "axes": self.local.isChecked(),
                                 "grid": self.snap_grid.isChecked(), "step": self.step.currentIndex(), "angle": self.turn.value(),
                                 "objects": self.snap_obj.isChecked()}
        self.win._save_cfg()
        self._gizmo()

    def set_mode(self, k):
        for n, b in self.b_mode.items():
            b.setChecked(n == k)
        self._gizmo_set()

    def shortcut(self, i):
        """Ctrl+1 przesuwanie, Ctrl+2 obracanie, Ctrl+3 siatka, Ctrl+4 obiekty, z każdego narzędzia."""
        if self.lv is None or self.giz or self.mv or self.view.soldier:
            return
        if not self.active:
            self.win._select_tool("obj")
        elif i in (1, 2, 5) and self.tool != "obj":
            self.win._select_tool("obj")
        if i < 3:
            self.set_mode((MOVE, TURN)[i - 1])
            return
        if i == 5:
            self.pivot_button()
            return
        q = (self.snap_grid, self.snap_obj)[i - 3]
        q.toggle()
        self.say(f"{q.text()}: " + ("on" if q.isChecked() else "off"))

    def grid_step(self) -> float:
        k, v = self.STEPS[max(self.step.currentIndex(), 0)]
        return v * self.lv.scale if k else v

    def _gizmo(self):
        """Ustawia uchwyty na środku zaznaczenia."""
        if self.own is not None and self.sel and self.own[0] != self.sel and not self.giz:
            self.own = None                                 # it was only for the objects selected then
        self.placing = self.placing and self.tool == "obj" and bool(self.sel)
        self._pivot_state()
        if self.tool != "obj" or not self.sel or self.lv is None:
            self.view.gizmo = None
            self.view.overlay.update()
            return
        if self.gizmo is None:
            self.gizmo = Gizmo(self.view)
        g, s = self.gizmo, sorted(self.sel)
        A = self.pose[s]
        g.mode = next(k for k, b in self.b_mode.items() if b.isChecked())
        g.local = self.local.isChecked()
        if not (self.giz and g.mode == TURN):               # podczas obracania środek nie ucieka
            own = self.pivot()
            g.own = own is not None
            g.pivot = own if own is not None else A[0, :3].copy() if len(s) == 1 else np.array([(A[:, 0].min() + A[:, 0].max()) / 2, A[:, 1].mean(), (A[:, 2].min() + A[:, 2].max()) / 2])
        g.euler = tuple(A[0, 3:6]) if len(s) == 1 else (0.0, 0.0, 0.0)
        self.view.gizmo = g
        self.view.update()

    def put(self, new: dict):
        """Podmienia obiekty bez wpisu w historii, np. w trakcie przeciągania."""
        for i, o in new.items():
            self.objs[i] = o
            self.pose[i] = (*o.pos, o.yaw, o.pitch, o.roll)
        self._tint()

    def _pivot_of(self, start):
        """The pivot put by hand, as it lay in the state start."""
        if self.own is None or self.own[0] != self.sel:
            return None
        o = start[min(self.sel)]
        return np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ self.own[1]

    def shifted(self, start, move, yaw=0.0, turn=None) -> dict:
        """Zaznaczone obiekty ze stanu start przesunięte i obrócone wokół wspólnego środka. turn: macierz zamiast yaw."""
        s = sorted(self.sel)
        P = np.array([start[i].pos for i in s])
        c = np.array([(P[:, 0].min() + P[:, 0].max()) / 2, P[:, 1].mean(), (P[:, 2].min() + P[:, 2].max()) / 2])
        own = self._pivot_of(start)
        c = c if own is None else own
        R, out = ob.rotation(yaw, 0, 0) if turn is None else turn, {}
        for i, p in zip(s, P):
            o = start[i]
            q = c + R @ (p - c) + move
            if turn is None and self.follow.isChecked() and own is None:
                q[1] += float(self.lv.height_at(q[0], q[2]) - self.lv.height_at(p[0], p[2]))
            if turn is None and not (o.pitch or o.roll):
                a = (o.yaw + yaw + 180) % 360 - 180, 0.0, 0.0
            else:
                a = ob.angles(R @ ob.rotation(o.yaw, o.pitch, o.roll))
            out[i] = o.moved(x=q[0], y=q[1], z=q[2], yaw=a[0], pitch=a[1], roll=a[2])
        return out

    def _reach(self, p) -> float:
        """Z jak daleka przyciąga: ok. 14 pikseli, ale nie więcej niż 3 m."""
        px = 2 * math.tan(math.radians(30)) * float(np.linalg.norm(np.asarray(p) - self.view.eye)) / max(self.view.height(), 1)
        return float(np.clip(14 * px, 0.15, 3.0))

    def _around(self, P, skip):
        """Sąsiednie obiekty z modelem: [(pozycja, pudełko)]."""
        if not len(self.pose) or self.lib is None:
            return []
        d = np.hypot(self.pose[:, 0] - P[:, 0].mean(), self.pose[:, 2] - P[:, 2].mean())
        r = float(np.hypot(P[:, 0] - P[:, 0].mean(), P[:, 2] - P[:, 2].mean()).max())
        out = []
        for i in np.argsort(d)[:400]:
            if d[i] > r + 80 or len(out) >= 60:
                break
            b = None if i in skip else self.lib.bounds(self.names[self.kind[i]])
            if b is not None and d[i] <= r + 5 + float(np.hypot(*np.abs(np.array(b))[:, [0, 2]].max(0))):
                out.append((self.pose[i], b))
        return out

    def _snap(self, poses, names, axis=None, skip=frozenset()) -> np.ndarray:
        """Poprawka przesunięcia dla obiektów w nowych miejscach. axis: tylko wzdłuż tej osi."""
        self.snapped, fix = None, np.zeros(3)
        c = np.asarray(poses, float)
        if self.snap_obj.isChecked() and self.lib is not None:
            mine = [(p, b) for p, b in ((p, self.lib.bounds(n.lower())) for p, n in zip(c, names)) if b is not None][:30]
            if mine:
                C = [snap.corners(p, b) for p, b in mine]
                P, reach = np.concatenate(C), self._reach(c[0, :3])
                near = self._around(P, skip)
                if axis is not None and abs(axis[1]) > 0.99:
                    hit = snap.height(*mine[0], near, reach)
                else:
                    A = np.concatenate([snap.anchors(q) for q in C])
                    D = [snap.corners(p, b) for p, b in near]
                    B = np.concatenate([snap.anchors(q) for q in D]) if D else np.zeros((0, 3))
                    if axis is not None:
                        hit = snap.along(A, B, axis, reach)
                    else:
                        hit = snap.points(A, B, reach) or (snap.faces(C[0], D, reach) if len(C) == 1 else None)
                if hit:
                    self.snapped = np.asarray(hit[1], float)
                    return np.asarray(hit[0], float)
        if self.snap_grid.isChecked():
            q = c[0, :3] if len(c) == 1 else np.array([(c[:, 0].min() + c[:, 0].max()) / 2, c[:, 1].mean(), (c[:, 2].min() + c[:, 2].max()) / 2])
            fix = snap.to_grid(q, self.grid_step()) - q
            if axis is None:
                fix[1] = 0
            else:                                           # na skośnej osi liczy się odległość od środka mapy wzdłuż niej
                s = float(q @ axis)
                fix = np.asarray(axis) * float(snap.to_grid(s, self.grid_step()) - s)
        return fix

    def _step(self, a: float, base: float) -> float:
        """Obrót o a stopni od kąta base: z Ctrl co 45°, z siatką na wielokrotnościach jej kąta."""
        if self.view.mods & Qt.ControlModifier:
            return round(a / 45) * 45.0
        return float(snap.to_grid(base + a, self.turn.value())) - base if self.snap_grid.isChecked() else a

    def _gizmo_drag(self):
        g, m = self.gizmo, self.giz
        s, start = m["ids"], m["before"]
        if g.mode == MOVE:
            d = g.moved(self._cursor())
            P = m["pose"].copy()
            P[:, :3] += d
            axis = g.k_axis
            d = d + self._snap(P, [start[i].name for i in s], axis, set(s))
            new = {}
            for i, p in zip(s, m["pose"]):
                q = p[:3] + d
                if self.follow.isChecked() and (axis is None or abs(axis[1]) < 0.5):
                    q[1] += float(self.lv.height_at(q[0], q[2]) - self.lv.height_at(p[0], p[2])) - (0 if axis is None else d[1])
                new[i] = start[i].moved(x=q[0], y=q[1], z=q[2])
            g.text = (f"{d @ axis:+.2f} m" if axis is not None else f"{d[0]:+.2f}, {d[2]:+.2f} m")
        else:
            a, k, one = g.angle(self._cursor()), ROT[g.held], start[s[0]] if len(s) == 1 and self.pivot() is None else None
            a = self._step(a, getattr(one, k) if one else 0.0)
            if one:
                v = (getattr(one, k) + a + 180) % 360 - 180
                new = {s[0]: one.moved(**{k: v})}
                g.text = f"{v:.1f}°  ({a:+.1f}°)"
            elif len(s) == 1 and k != "yaw":                # around a pivot put by hand, on the axis of the ring that is held
                n, u = g.n * math.radians(a), np.eye(3)
                K = np.array([[0, -n[2], n[1]], [n[2], 0, -n[0]], [-n[1], n[0], 0]])
                t = max(abs(math.radians(a)), 1e-9)
                new = self.shifted(start, 0, turn=u + math.sin(t) / t * K + (1 - math.cos(t)) / t ** 2 * K @ K)
                g.text = f"{a:+.1f}°"
            else:
                new = self.shifted(start, 0, a) if k == "yaw" else self.shifted(start, 0, turn=ob.rotation(0, *((a, 0) if k == "pitch" else (0, a))))
                g.text = f"{a:+.1f}°"
        self.put(new)

    # ---- dane ----
    def set_level(self, lv, new):
        self._load_layers(lv, new)
        self.sel, self.pts = set(), []
        self._attach() if self.lib else self.refresh()

    def refresh(self):
        self._stamp()
        at, self.names, k = {}, [], []
        for o in self.objs:
            n = o.name.lower()
            if n not in at:
                at[n] = len(at)
                self.names.append(n)
            k.append(at[n])
        self.pose, self.kind = ob.arrays(self.objs), np.array(k, int)
        self.sel = {i for i in self.sel if i < len(self.objs)}
        self._tint()

    def _tint(self):
        t = np.zeros(len(self.objs), np.float32)
        t[list(self.sel)] = 1
        self.view.set_objects(self.pose, self.kind, self.names, t)
        if self.active:
            self._marks()
        self._panel()

    def _marks(self):
        """Obiekty bez modelu (dym, ogień) pokazujemy punktami z nazwą."""
        self.view.lines = []
        self._gizmo()
        if self.lib is None or self.lv is None or not self.active:
            return
        bare = [k for k, n in enumerate(self.names) if self.lib.bounds(n) is None]
        i = np.flatnonzero(np.isin(self.kind, bare)) if bare else np.zeros(0, int)
        self.view.marks = [(self.pose[i, :3] + (0, 0.5, 0), (1, .5, .15, 1), 9.0)] if len(i) else []
        if self.snapped is not None:
            self.view.marks = self.view.marks + [(self.snapped[None] + (0, 0.05, 0), (.3, 1, .5, 1), 10.0)]
        self.view.labels = [(self.pose[j, :3] + (0, 1, 0), self.objs[j].name, (1, .75, .4)) for j in i[:200]]
        self.view.update()

    def _panel(self):
        self.filling = True
        s = sorted(self.sel)
        one = self.objs[s[0]] if len(s) == 1 else None
        for k, q in self.num.items():
            q.setEnabled(one is not None)
            q.setValue(getattr(one, k) if one else 0)
        if one:
            g = one.y - self._rest(one)
            t = "<b>{0}</b><br>{1:+.2f} m relative to the ground".format(one.name, g)
            if one.where:
                t += "<br>Only in: " + self.layer_name(one.where)
            if self.lib and one.name.lower() not in self.lib.templates:
                t += "<br>Unknown template. The object will stay in the file unchanged."
        elif s:
            t = "<b>{0} selected</b>, kinds: {1}".format(len(s), len({self.objs[i].name.lower() for i in s}))
        else:
            t = "Click an object or select several with a box.<br>Ctrl+V pastes the copied objects.<br>Objects on the map: {0}".format(len(self.objs))
        self.info.setText(t)
        self.sel_body.setVisible(bool(s))
        self.filling = False

    # ---- zmiany zaznaczenia ----
    def change(self, fn):
        """fn(obiekt) -> obiekt dla każdego zaznaczonego, z cofaniem."""
        if not self.sel:
            self.say("First select an object")
            return
        before = self.state()
        for i in self.sel:
            self.objs[i] = fn(self.objs[i])
        if self.objs != before:
            self.push(before)
        self.refresh()

    def add(self, new, st=None, select=False):
        if not new:
            return
        before, n = self.state(), len(self.objs)
        self.objs = self.objs + list(new)
        if select:
            self.sel = set(range(n, len(self.objs)))
        self.push(before, st)
        self.refresh()

    def _typed(self, k, v):
        if not self.filling and len(self.sel) == 1:
            self.change(lambda o: o.moved(**{k: v}))

    def rotate(self, deg):
        if self.pivot() is not None:
            before = self.state()
            self.put(self.shifted(before, 0, deg))
            self.push(before)
            self.refresh()
            return
        s = sorted(self.sel)
        A = self.pose[s]
        c = (A[:, [0, 2]].min(0) + A[:, [0, 2]].max(0)) / 2
        R = ob.rotation(deg, 0, 0)

        def fn(o):
            q = R @ np.array([o.x - c[0], 0, o.z - c[1]])
            if not (o.pitch or o.roll):
                a = (o.yaw + deg + 180) % 360 - 180, 0.0, 0.0
            else:
                a = ob.angles(R @ ob.rotation(o.yaw, o.pitch, o.roll))
            if len(s) == 1:
                return o.moved(yaw=a[0], pitch=a[1], roll=a[2])
            x, z = c[0] + q[0], c[1] + q[2]
            y = o.y + (float(self.lv.height_at(x, z)) - float(self.lv.height_at(o.x, o.z)) if self.follow.isChecked() else 0)
            return o.moved(x=x, y=y, z=z, yaw=a[0], pitch=a[1], roll=a[2])
        self.change(fn)

    def to_ground(self):
        self.change(lambda o: o.moved(y=self._rest(o)))

    def _rest(self, o) -> float:
        return ob.rest(self.lv, o, self.lib.base(o.name) if self.lib else 0.0)

    def _size(self, name):
        b = self.lib.bounds(name.lower()) if self.lib else None
        return float(np.ptp(b, axis=0)[[0, 2]].min()) if b else 2.0

    def to_slope(self):
        def fn(o):
            a = ob.tilt(self.lv, o.x, o.z, o.yaw, self._size(o.name))
            o = o.moved(yaw=a[0], pitch=a[1], roll=a[2])
            return o.moved(y=self._rest(o))
        self.change(fn)

    def upright(self):
        self.change(lambda o: o.moved(pitch=0, roll=0))

    def duplicate(self):
        new = [ob.replace(self.objs[i], src=-1, where=None).moved(x=self.objs[i].x + 3) for i in sorted(self.sel)]
        self.add([o.moved(y=o.y + float(self.lv.height_at(o.x, o.z) - self.lv.height_at(o.x - 3, o.z))) for o in new], select=True)

    # ---- schowek ----
    def copy(self):
        if not self.sel:
            self.say("First select an object")
            return False
        clip_set(ob.clip_dump(self.lv, [self.objs[i] for i in sorted(self.sel)]))
        self.say("Objects copied: {0}. Ctrl+V pastes them under the cursor.".format(len(self.sel)))
        return True

    def cut(self):
        if self.copy():
            self.delete()

    def paste(self):
        """Środek skopiowanych obiektów trafia pod kursor, a gdy kursor nie wskazuje mapy, na środek widoku."""
        if self.giz or self.mv or self.busy or self.lib is None:
            return
        objs, h = ob.clip_load(clip_get())
        if not objs:
            self.say("There are no objects in the clipboard. Select some and press Ctrl+C.")
            return
        p = self.view.cursor3d or self.view.pick(QPointF(self.view.width() / 2, self.view.height() / 2))
        if self.tool != "obj":
            self.win._select_tool("obj")
        c = ob.centre(objs)
        x, z = p or (c[0], c[2])
        make = lambda: ob.clip_place(self.lv, objs, h, x, z, self.follow.isChecked(), self.lib.base)
        new = make()
        if self.snap_grid.isChecked() or self.snap_obj.isChecked():
            d = self._snap(ob.arrays(new), [o.name for o in new])
            self.snapped = None
            x, z = x + d[0], z + d[2]
            new = make()
        at = {(o.name.lower(), round(o.x, 1), round(o.z, 1)) for o in self.objs}
        while any((o.name.lower(), round(o.x, 1), round(o.z, 1)) in at for o in new):      # drugi raz w to samo miejsce: obok
            x += 3
            new = make()
        self.add(new, select=True)
        self.say("Objects pasted: {0}. Ctrl+Z undoes it.".format(len(new)))

    def copy_pose(self):
        if len(self.sel) != 1:
            self.say("Select one object to copy the position and rotation from")
            return
        o = self.objs[min(self.sel)]
        clip_set(f"Object.absolutePosition {o.x:.3f}/{o.y:.3f}/{o.z:.3f}\nObject.rotation {o.yaw:.3f}/{o.pitch:.3f}/{o.roll:.3f}\n")
        self.say("Transform copied. Select another object and press Ctrl+Shift+V.")

    def paste_pose(self, move=True, turn=True):
        """Kilka zaznaczonych trafia tam środkiem i zachowuje swój układ, a obrót dostaje każdy z osobna."""
        if self.giz or self.mv or self.busy:
            return
        v = ob.pose_load(clip_get())
        if v is None:
            self.say("There is no transform in the clipboard. Select an object and press Ctrl+Shift+C.")
            return
        if not self.sel:
            self.say("First select an object")
            return
        d = np.array(v[0]) - ob.centre([self.objs[i] for i in self.sel])

        def fn(o):
            if move:
                q = np.array(o.pos) + d if len(self.sel) > 1 else v[0]
                o = o.moved(x=q[0], y=q[1], z=q[2])
            return o.moved(yaw=v[1][0], pitch=v[1][1], roll=v[1][2]) if turn else o
        self.change(fn)
        self.say("Transform pasted. Ctrl+Z undoes it.")

    def delete(self):
        if self.sel:
            before = self.state()
            self.objs = [o for i, o in enumerate(self.objs) if i not in self.sel]
            self.sel = set()
            self.push(before)
            self.refresh()

    def select_same(self):
        n = {self.objs[i].name.lower() for i in self.sel}
        self.sel = {i for i, o in enumerate(self.objs) if o.name.lower() in n}
        self._tint()

    def replace_dialog(self):
        if self.lv is None or self.lib is None or self.giz or self.mv or self.busy:
            return
        if self.tool != "obj":
            self.win._select_tool("obj")
        if not self.objs:
            self.say("There are no objects on this map yet")
            return
        ReplaceDialog(self).exec()
        self.view.setFocus()

    # ---- a pivot put by hand ----
    def pivot(self):
        """Its place in the world, or None. It is kept in the first of the objects, so it follows them, also when undoing."""
        if self.own is None or self.own[0] != self.sel:
            return None
        o = self.objs[min(self.sel)]
        return np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ self.own[1]

    def set_pivot(self, p):
        """p: a place in the world, None: back to the middle of the selection."""
        self.placing = False
        if p is None or not self.sel:
            self.own = None
        else:
            o = self.objs[min(self.sel)]
            self.own = set(self.sel), ob.rotation(o.yaw, o.pitch, o.roll).T @ (np.asarray(p, float) - o.pos)
        self._gizmo()

    def pivot_button(self):
        """Ctrl+5: the next click puts the pivot. Pressed again: back to the middle."""
        if self.placing or self.pivot() is not None:
            self.set_pivot(None)
            self.say("The arrows are back in the middle of the selection")
        elif not self.sel:
            self.say("First select an object")
        else:
            self.placing = True
            self.say("Click where the pivot should be. Near a corner of an object it snaps to it. Esc cancels.")
        self._pivot_state()

    def _pivot_state(self):
        on = self.placing or self.pivot() is not None
        self.b_pivot.setChecked(on)
        self.b_pivot.setText("Click the new pivot…" if self.placing else "Own pivot: back to the middle" if on else "Own pivot (Ctrl+5)")

    def pivot_at(self, pos):
        """The corner of a model near the cursor, else the point of the object or of the ground under it."""
        h = self.view.hit(pos)
        if h is None:
            p = self.view.pick(pos)
            return None if p is None else self.ground(*p)
        T = self.view._kinds[self.names[self.kind[h[0]]]][3]
        if T:
            P = np.concatenate(T).reshape(-1, 3) @ ob.rotation(*self.pose[h[0], 3:6]).T + self.pose[h[0], :3]
            S, ok = self.view.screen(P)
            d, eye = np.hypot(S[:, 0] - pos.x(), S[:, 1] - pos.y()), self.view.eye
            d[~ok | (np.linalg.norm(P - eye, axis=1) > np.linalg.norm(h[1] - eye) + 0.4)] = 1e9       # not those behind the wall
            if d.min() < 14:
                return P[d.argmin()]
        return h[1]

    def pick_up(self):
        if self.sel and self.lib:
            o = self.objs[min(self.sel)]
            if self.choose(o.name):
                self.win._select_tool("objadd")
                self.yaw, self.bank = o.yaw, {"pitch": o.pitch, "roll": o.roll}
            else:
                self.say("Object {0} is not in the placement library".format(o.name))

    def level_under(self):
        s = [self.objs[i] for i in self.sel]
        if s and self.lib:
            st = edit.Stroke(self.lv)
            self.win._inv("height", ob.flatten(st, s, self.lib))
            if st.before:
                self.win.history.push(st)
                self.win._title()

    # ---- grupy ----
    def _load_groups(self, cur=None):
        self.groups = {}
        for f in sorted(GROUPS.glob("*.json")):
            try:
                self.groups[f.stem] = json.loads(f.read_text("utf-8"))
            except ValueError:
                pass
        self.group.clear()
        self.group.addItems(list(self.groups))
        if cur:
            self.group.setCurrentText(cur)

    def save_group(self):
        if not self.sel:
            self.say("First select the objects that should form the group")
            return
        name, ok = QInputDialog.getText(self.win, "New group", "Name of the set of {0} objects:".format(len(self.sel)))
        name = re.sub(r'[\\/:*?"<>|]', "_", name).strip(" .")
        if not ok or not name:
            return
        f = GROUPS / f"{name}.json"
        if f.exists() and QMessageBox.question(self.win, "Replace?", "Group “{0}” already exists. Replace it?".format(name)) != QMessageBox.Yes:
            return
        self.make_group(name)

    def make_group(self, name):
        GROUPS.mkdir(exist_ok=True)
        (GROUPS / f"{name}.json").write_text(json.dumps(
            ob.group_dump(self.lv, [self.objs[i] for i in sorted(self.sel)]), indent=1), "utf-8")
        self._load_groups(name)
        self.say("Saved group “{0}”. Insert it with the “Insert group” tool, on other maps too.".format(name))

    def remove_group(self):
        n = self.group.currentText()
        if n and QMessageBox.question(self.win, "Delete group?", "Delete group “{0}” from disk? Objects on maps will stay.".format(n)
                                      ) == QMessageBox.Yes:
            (GROUPS / f"{n}.json").unlink(missing_ok=True)
            self._load_groups()

    # ---- mysz ----
    def _made(self, p) -> list:
        """Co powstałoby po kliknięciu w p."""
        n = self.name()
        if self.lv is None or self.lib is None:
            return []
        if self.tool == "objgroup":
            g = self.groups.get(self.group.currentText())
            return ob.group_place(self.lv, g, *p, self.yaw, self.each.isChecked()) if g else []
        if not n:
            return []
        if self.tool == "objadd":
            how = self.yaw, self.lift.value(), self.lean.isChecked(), self._size(n), self.lib.base(n), (self.bank["pitch"], self.bank["roll"])
            o = ob.place(self.lv, n, *p, *how)
            if not self.busy and (self.snap_grid.isChecked() or self.snap_obj.isChecked()):
                d = self._snap(ob.arrays([o]), [n])
                o = ob.place(self.lv, n, o.x + d[0], o.z + d[2], *how)
            return [o]
        if self.tool == "objline":
            P = self.pts + ([p] if p and (not self.pts or math.dist(p, self.pts[-1]) > 0.5) else [])
            return ob.along(self.lv, self.lib, n, P, self.gap.value(), self.slope.isChecked(), self.flip.isChecked(),
                            self.lift.value()) if len(P) > 1 else []
        return []

    def _ghost(self, p=None):
        p = p or self.view.cursor3d
        if self.active and self.busy is None:
            made = self._made(p) if self.tool in ("objadd", "objgroup", "objline") and (p or self.pts) else []
            self.view.set_ghost(made)
            if self.tool == "objline":
                P = np.array(self.pts + ([p] if p else [])).reshape(-1, 2)
                self.view.lines = [(self.ground(P[:, 0], P[:, 1], 0.5), YELLOW, False)] if len(P) > 1 else []
                if made:
                    self.say("{0} objects, {1:.0f} m".format(len(made), np.hypot(*np.diff(P, axis=0).T).sum()))

    def hover(self, p):
        if self.view.gizmo and not self.giz:
            hot = self.gizmo.find(self._cursor())
            if hot != self.gizmo.hot:
                self.gizmo.hot = hot
                self.view.update()
        if p:
            self._ghost(p)

    def _cursor(self):
        q = self.view._last
        return QPointF(q.x(), q.y())

    def press(self, x, z, mods):
        t, ctrl, shift = self.tool, bool(mods & Qt.ControlModifier), bool(mods & Qt.ShiftModifier)
        if self.lib is None:
            self.say("The object library is still loading")
            return
        if t == "obj" and self.placing:
            p = self.pivot_at(self._cursor())
            if p is not None:
                self.set_pivot(p)
                self.say("The selected objects now move and rotate around this point. Ctrl+5 brings the arrows back to the middle.")
            return
        if t == "obj":
            k = self.gizmo.find(self._cursor()) if self.view.gizmo and not shift else None
            if k:
                s = sorted(self.sel)
                if ctrl and self.gizmo.mode == MOVE:        # kopia zostaje w ręku, oryginał na miejscu
                    before, n = self.state(), len(self.objs)
                    self.objs = self.objs + [ob.replace(self.objs[i], src=-1, where=None) for i in s]
                    self.sel = set(range(n, len(self.objs)))
                    self.own = self.own and (set(self.sel), self.own[1])
                    self.refresh()
                    s = sorted(self.sel)
                else:
                    before = self.state()
                self.gizmo.grab(k, self._cursor())
                self.giz = {"undo": before, "before": self.state(), "ids": s, "pose": self.pose[s].copy()}
                self.view.update()
                return
            i = self.view.pick_object(self._cursor())
            if i is None:
                self.band0 = self._cursor(), set(self.sel) if shift else set()
                self.sel = set(self.band0[1])
            elif shift:
                self.sel ^= {i}
            else:
                if i not in self.sel:
                    self.sel = {i}
                if not math.isnan(x):
                    self.mv = {"at": (x, z), "px": self._cursor(), "before": self.state(), "copy": ctrl, "on": False}
            self._tint()
        elif t in ("objadd", "objgroup"):
            new = self._made((x, z))
            if new:
                self.busy = {"at": (x, z), "before": self.state(), "n": len(self.objs), "yaw": self.yaw}
                self.objs = self.objs + new
                self.view.set_ghost([])
                self.refresh()
            else:
                self.say("First choose something from the list")
        elif t == "objline":
            if not self.pts or math.dist((x, z), self.pts[-1]) > 0.5:
                self.pts.append((x, z))
            self._ghost((x, z))
        elif t == "objbrush":
            self.busy = {"before": self.state(), "erase": ctrl, "last": None}
            names = self.pal_names()
            if not names:
                self.busy = None
                self.say("Add at least one object to the brush list")
                return
            low = {n.lower() for n in names}
            near = [i for i, n in enumerate(self.names) if n in low]
            self.scatter = ob.Scatter(self.pose[np.isin(self.kind, near)][:, [0, 2]], int(time.time() * 1000) % (1 << 31))
            self.block = None
            if self.avoid.isChecked():
                s = [q.outline for q in self.win._junction_shapes().values()]
                self.block = growth.road_block(self.lv, self.lv.height, self.win.roads, self.win.templates, 0.5, s)
            self._brush(x, z)

    def _free(self, x, z):
        if self.block is None:
            return True
        n = self.block.shape[0]
        i, j = (int(np.clip(round((v + self.lv.half) / self.lv.world * (n - 1)), 0, n - 1)) for v in (z, x))
        return not self.block[i, j]

    def _brush(self, x, z):
        b, r = self.busy, self.win.radius.value()
        if b["last"] and math.dist(b["last"], (x, z)) < r * 0.4:
            return
        b["last"] = x, z
        names = self.pal_names()
        if b["erase"]:
            low = {n.lower() for n in names}
            hit = np.hypot(self.pose[:, 0] - x, self.pose[:, 2] - z) < r
            keep = [o for o, h in zip(self.objs, hit) if not (h and o.name.lower() in low)]
            new = len(keep) != len(self.objs)
            self.objs = keep
        else:
            new = self.scatter.dab(self.lv, names, x, z, r, self.space.value(), self.lean.isChecked(), self.lift.value(), self._free, self.lib.base)
            self.objs = self.objs + new
        if new:
            self.refresh()

    def drag(self, x, z, dt):
        if self.giz:
            self._gizmo_drag()
        elif self.tool == "obj" and self.band0:
            a, b = self.band0[0], self._cursor()
            if (a - b).manhattanLength() > 4:
                self.view.band = (a.x(), a.y()), (b.x(), b.y())
                self.view.update()
        elif math.isnan(x):
            return
        elif self.mv:
            self._move(x, z)
        elif self.busy and self.tool in ("objadd", "objgroup"):
            a = self.busy["at"]
            if math.dist(a, (x, z)) > 1:
                self.yaw = math.degrees(math.atan2(x - a[0], z - a[1]))
                if self.view.mods & Qt.ControlModifier:
                    b = self.busy["yaw"]
                    self.yaw = b + self._step((self.yaw - b + 180) % 360 - 180, b)
                self.objs = self.objs[:self.busy["n"]] + self._made(a)
                self.refresh()
        elif self.busy:
            self._brush(x, z)

    def _move(self, x, z):
        m = self.mv
        if not m["on"]:
            if (self._cursor() - m["px"]).manhattanLength() < 5:
                return
            m["on"] = True
            if m["copy"]:
                s, n = sorted(self.sel), len(self.objs)
                self.objs = self.objs + [ob.replace(self.objs[i], src=-1, where=None) for i in s]
                self.sel = set(range(n, len(self.objs)))
                self.refresh()
            m["ids"] = np.array(sorted(self.sel))
            m["pose"] = self.pose[m["ids"]].copy()
        P = m["pose"].copy()
        P[:, 0] += x - m["at"][0]
        P[:, 2] += z - m["at"][1]
        if self.snap_grid.isChecked() or self.snap_obj.isChecked():
            P[:, [0, 2]] += self._snap(P, [self.objs[i].name for i in m["ids"]], None, set(m["ids"].tolist()))[[0, 2]]
        if self.follow.isChecked():
            P[:, 1] += self.lv.height_at(P[:, 0], P[:, 2]) - self.lv.height_at(m["pose"][:, 0], m["pose"][:, 2])
        self.pose[m["ids"]] = P
        for i, q in zip(m["ids"], P):
            self.objs[i] = self.objs[i].moved(x=q[0], y=q[1], z=q[2])
        self._tint()

    def release(self):
        self.snapped = None
        if self.giz:
            m, self.giz = self.giz, None
            self.gizmo.held, self.gizmo.text = None, ""
            if self.objs != m["before"]:
                self.push(m["undo"])
            elif self.objs != m["undo"]:                    # Ctrl i samo kliknięcie: bez kopii w tym samym miejscu
                self.objs, self.sel = list(m["undo"]), set()
            self.refresh()
        elif self.band0:
            band, self.view.band = self.view.band, None
            base = self.band0[1]
            self.band0 = None
            if band:
                (a, b), (c, d) = band
                S, ok = self.view.screen(self.pose[:, :3]) if len(self.objs) else (np.zeros((0, 2)), np.zeros(0, bool))
                far = np.linalg.norm(self.pose[:, :3] - self.view.eye, axis=1) < 1500
                hit = ok & far & (S[:, 0] > min(a, c)) & (S[:, 0] < max(a, c)) & (S[:, 1] > min(b, d)) & (S[:, 1] < max(b, d))
                self.sel = base | set(np.flatnonzero(hit).tolist())
            self._tint()
        elif self.mv:
            m, self.mv = self.mv, None
            if m["on"] and self.objs != m["before"]:
                self.push(m["before"])
                self.refresh()
        elif self.busy:
            b, self.busy = self.busy, None
            if self.objs != b["before"]:
                self.push(b["before"])
            if self.tool == "objadd" and self.rand.isChecked():
                self.yaw = float(np.random.default_rng().uniform(-180, 180))
            self._panel()

    def finish(self):
        new = self._made(None) if len(self.pts) > 1 else []
        self.pts = []
        self.view.lines = []
        self.view.set_ghost([])
        if new:
            self.add(new)
            self.say("Placed {0} objects. Ctrl+Z undoes it.".format(len(new)))
        self.view.update()

    def double(self, x, z):
        if self.tool == "objline":
            self.finish()
        elif self.tool == "obj":
            i = self.view.pick_object(self._cursor())
            if i is not None:
                if i not in self.sel:
                    self.sel = {i}
                    self._tint()
                QTimer.singleShot(0, self.values)

    def values(self):
        """Okno z dokładnymi wartościami zaznaczonych obiektów."""
        if self.sel and self.tool == "obj":
            ValuesDialog(self).exec()
            self.view.setFocus()                            # klawisze WASD i skróty wracają do mapy

    # ---- obracanie środkowym przyciskiem przed postawieniem ----
    def turn_start(self) -> bool:
        p = self.view.cursor3d
        if self.busy or not p or not self._made(p):
            return False
        k = self.spin_axis.currentData() if self.tool == "objadd" else "yaw"
        self.turned = {"at": p, "k": k, "base": self.yaw if k == "yaw" else self.bank[k], "px": 0, "way": 0}
        self._turn_show()
        return True

    def turn_move(self, dx):
        t = self.turned
        if not t:
            return
        t["px"] += dx
        t["way"] += abs(dx)
        v = (t["base"] + self._step(t["px"] * 0.5, t["base"]) + 180) % 360 - 180
        if t["k"] == "yaw":
            self.yaw = v
        else:
            self.bank[t["k"]] = v
        self._ghost(t["at"])
        self._turn_show()

    def turn_end(self):
        t, self.turned = self.turned, None
        if t and t["way"] < 4 and self.tool == "objadd":    # samo kliknięcie: następna oś
            self.spin_axis.setCurrentIndex((self.spin_axis.currentIndex() + 1) % 3)
            self.say("Rotation axis: {0}".format(self.spin_axis.currentText()))
        self._marks()
        self._ghost()

    def _turn_show(self):
        """Oś obrotu i kąt przy obracanym obiekcie."""
        self._marks()
        made, k = self._made(self.turned["at"]), self.turned["k"]
        if not made:
            return
        o = made[0]
        c = np.array(o.pos) if self.tool == "objadd" else self.ground(*self.turned["at"])
        b = self.lib.bounds(o.name.lower())
        r = max(float(np.abs(np.array(b)).max()) * 1.3, 1.0) if b is not None and self.tool == "objadd" else 5.0
        a = {"yaw": np.eye(3)[:, 1], "pitch": ob.rotation(self.yaw, 0, 0)[:, 0], "roll": ob.rotation(self.yaw, self.bank["pitch"], 0)[:, 2]}[k]
        col = COLOR[{v: n for n, v in ROT.items()}[k]].getRgbF()
        v = self.yaw if k == "yaw" else self.bank[k]
        self.view.lines = [(np.stack([c - a * r, c + a * r]), col, False)]
        self.view.labels = self.view.labels + [(c + (0, r, 0), f"{v:.1f}°", (1, .94, .5))]
        self.view.update()

    def wheel(self, k):
        if self.tool in ("objadd", "objgroup"):
            d = 45 if self.view.mods & Qt.ControlModifier else 5
            self.yaw = (self.yaw + (d if k > 1 else -d) + 180) % 360 - 180
            self._ghost()
            return True
        return False

    def key(self, e):
        k, shift, ctrl = e.key(), bool(e.modifiers() & Qt.ShiftModifier), bool(e.modifiers() & Qt.ControlModifier)
        if ctrl and k in (Qt.Key_C, Qt.Key_X, Qt.Key_V) and not e.modifiers() & Qt.AltModifier:
            if k == Qt.Key_V and not shift:
                self.paste()
            elif self.tool != "obj":
                return False
            elif k == Qt.Key_C:
                self.copy_pose() if shift else self.copy()
            elif k == Qt.Key_V:
                self.paste_pose()
            else:
                self.cut()
            return True
        turn = {Qt.Key_Comma: -1, Qt.Key_Less: -1, Qt.Key_Period: 1, Qt.Key_Greater: 1}.get(k)
        if turn:
            d = turn * (45 if ctrl else 1 if shift else 15)
            if self.tool == "obj" and self.sel:
                self.rotate(d)
            else:
                self.yaw = (self.yaw + d + 180) % 360 - 180
                self._ghost()
            return True
        if self.tool == "obj" and k == Qt.Key_Escape and self.placing:
            self.pivot_button()
            return True
        if self.tool == "objline" and k in (Qt.Key_Return, Qt.Key_Enter):
            self.finish()
        elif self.tool == "objline" and k == Qt.Key_Backspace:
            self.pts = self.pts[:-1]
            self._ghost()
        elif self.tool == "obj" and k in (Qt.Key_PageUp, Qt.Key_PageDown):
            d = (1 if shift else 0.1) * (1 if k == Qt.Key_PageUp else -1)
            self.change(lambda o: o.moved(y=o.y + d))
        elif self.tool == "obj" and k == Qt.Key_Delete:
            self.delete()
        elif self.tool == "obj" and k == Qt.Key_Home:
            self.to_ground()
        elif self.tool == "obj" and k == Qt.Key_D and e.modifiers() & Qt.ControlModifier:
            self.duplicate()
        elif k == Qt.Key_Escape:
            self.pts, self.sel = [], set()
            self.yaw, self.bank = 0.0, {"pitch": 0.0, "roll": 0.0}
            self.view.set_ghost([])
            self._tint()
            if self.tool in ("objadd", "objgroup"):
                self._ghost()
        else:
            return False
        return True

    # ---- pędzel ----
    def pal_names(self):
        return [self.palette.item(i).text() for i in range(self.palette.count())]

    def _pal(self, on):
        if on and self.name() and self.name() not in self.pal_names():
            self.palette.addItem(self.name())
            b = self.lib.bounds(self.name().lower())
            if b:                                           # odstęp taki, żeby największe się nie przenikały
                s = float(np.ptp(b, axis=0)[[0, 2]].max()) * 0.9
                self.space.setValue(max(s, self.space.value() if self.palette.count() > 1 else 0.5))
        elif not on:
            self.palette.takeItem(self.palette.currentRow())

    # ---- duże operacje ----
    def _ready(self):
        if not self.lv:
            self.say("First open or create a map")
        elif self.lib is None:
            self.say("The object library is still loading")
        else:
            return True
        return False

    def osm_buildings(self):
        if self._ready():
            d = BuildingsDialog(self)
            if d.exec():
                d.apply()

    def check(self):
        if self._ready():
            QApplication.setOverrideCursor(Qt.WaitCursor)
            s = [q.outline for q in self.win._junction_shapes().values()]
            self.block = growth.road_block(self.lv, self.lv.height, self.win.roads, self.win.templates, -0.5, s)
            found = ob.check(self.lv, self.lib, self.objs, lambda x, z: not self._free(x, z))
            for e in self.win.ext:
                found += e.problems() if hasattr(e, "problems") else []
            QApplication.restoreOverrideCursor()
            self.report = CheckDialog(self, found)
            self.report.show()


class CheckDialog(QDialog):
    """Lista problemów. Dwuklik przenosi kamerę na miejsce."""

    def __init__(self, tools: ObjectTools, found):
        super().__init__(tools.win)
        self.t, self.found = tools, found
        self.setWindowTitle("Map check: {0} issues".format(len(found)))
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        kinds = {}
        for p in found:
            kinds[p.kind] = kinds.get(p.kind, 0) + 1
        self.kind = QComboBox()
        self.kind.addItem("Everything ({0})".format(len(found)), "")
        for k in kinds:
            self.kind.addItem(f"{k} ({kinds[k]})", k)
        self.kind.currentIndexChanged.connect(self.fill)
        lay.addWidget(self.kind)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Type", "What", "Where"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(lambda r, _: self.go(r))
        lay.addWidget(self.table)
        lay.addWidget(QLabel("Double-click shows the place. These are hints: an object may hang on purpose, e.g. on a wall.", wordWrap=True))
        row = QHBoxLayout()
        self.fix = QPushButton("Select all from the list", clicked=self.mark)
        row.addWidget(self.fix)
        row.addStretch(1)
        row.addWidget(QPushButton("Close", clicked=self.close))
        lay.addLayout(row)
        self.src = list(tools.objs)
        self.fill()

    def fill(self, *_):
        k = self.kind.currentData()
        self.rows = [p for p in self.found if not k or p.kind == k]
        self.table.setRowCount(min(len(self.rows), 2000))
        for r, p in enumerate(self.rows[:2000]):
            for c, t in enumerate((p.kind, p.text, f"{p.x:.0f}, {p.z:.0f}" if p.x or p.z else "")):
                self.table.setItem(r, c, QTableWidgetItem(t))
        self.table.resizeColumnsToContents()

    def _now(self, p):
        """Indeks obiektu także po późniejszych zmianach mapy."""
        if p.index < 0:
            return None
        o = self.src[p.index]
        if p.index < len(self.t.objs) and self.t.objs[p.index] == o:
            return p.index
        return self.t.objs.index(o) if o in self.t.objs else None

    def mark(self):
        ids = {self._now(p) for p in self.rows} - {None}
        self.t.win._select_tool("obj")
        self.t.sel = ids
        self.t._tint()

    def go(self, r):
        p = self.rows[r]
        i = self._now(p)
        if i is not None:
            self.t.win._select_tool("obj")
            self.t.sel = {i}
            self.t._tint()
        if p.x or p.z:
            self.t.view.look_at(p.x, p.z, 30)


class BuildingsDialog(QDialog):
    """Obrysy budynków z OpenStreetMap zamienione na modele z PR o podobnych wymiarach."""

    def __init__(self, tools: ObjectTools):
        from .app import buttons, pixmap
        super().__init__(tools.win)
        self.t, self.lv, self.lib, self.out, self.worker = tools, tools.lv, tools.lib, [], None
        self.setWindowTitle("Buildings from OpenStreetMap")
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        lay.addLayout(left)
        f = QFormLayout()
        left.addLayout(f)
        self.coords = QLineEdit(placeholderText="52.2297, 21.0122 or a Google Maps link")
        if self.lv.geo:
            self.coords.setText("{:.6f}, {:.6f}".format(*self.lv.geo))
        f.addRow("Map centre", self.coords)
        self.fit = PlaceFit(f, self.lv.geo_fit)
        self.get = QPushButton("Download outlines", clicked=self.download)
        self.get.setAutoDefault(False)
        f.addRow("", self.get)
        self.style = QComboBox()
        n = {k: len(ob.house_palette(self.lib, v)) for k, v in self.lib.by_level.items()}
        for k in sorted((k for k in n if n[k] >= 8), key=lambda k: k):
            self.style.addItem("{0} ({1} buildings)".format(k.replace('_', ' '), n[k]), k)
        i = self.style.findData("operation_fading_reach")
        self.style.setCurrentIndex(max(i, 0))
        self.style.currentIndexChanged.connect(self._style)
        f.addRow("Buildings as on map", self.style)
        self.info = QLabel("" if self.lv.geo else ("This map has no saved location. Enter the centre of the real place, "
                                                   "and the scale and rotation if the map is not 1:1 with north at the top."), wordWrap=True)
        self.pal = QListWidget()
        self.pal.itemChanged.connect(lambda *_: self.redraw())
        left.addWidget(QLabel("Untick the buildings you do not want:"))
        left.addWidget(self.pal)
        self.flat = QCheckBox("Level the terrain under buildings", checked=True)
        self.clear = QCheckBox("Remove trees and grass from there", checked=True)
        self.free = QCheckBox("Skip places where something already stands", checked=True)
        self.free.toggled.connect(lambda *_: self.redraw())
        for c in (self.flat, self.clear, self.free):
            left.addWidget(c)
        left.addWidget(self.info)
        note = QLabel("Outlines: © OpenStreetMap contributors, ODbL licence. Credit this source in the map description.", wordWrap=True)
        note.setObjectName("hint")
        left.addWidget(note)
        self.box = buttons(self, "Place buildings")
        self.box.button(QDialogButtonBox.Ok).setEnabled(False)
        left.addWidget(self.box)
        n = self.lv.color.shape[0]
        self.back = pixmap(self.lv.color[::max(n // 1024, 1), ::max(n // 1024, 1)], 560)
        self.view = QLabel()
        self.view.setPixmap(self.back)
        lay.addWidget(self.view)
        self._style()

    def _style(self, *_):
        self.pal.blockSignals(True)
        self.pal.clear()
        for n in sorted(ob.house_palette(self.lib, self.lib.by_level.get(self.style.currentData(), ()))):
            d = np.ptp(self.lib.bounds(n), axis=0)
            i = QListWidgetItem(f"{self.lib.templates[n].name}  ({d[0]:.0f} × {d[2]:.0f} m)")
            i.setData(Qt.UserRole, n)
            i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
            bad = re.search(r"dest|ruin|pier\b|windmill|tent|_dol|interior|mill", n)
            i.setCheckState(Qt.Unchecked if bad else Qt.Checked)
            self.pal.addItem(i)
        self.pal.blockSignals(False)
        self.redraw()

    def download(self):
        from .app import Worker
        try:
            self.geo = geo.parse_coords(self.coords.text())
        except ValueError as e:
            self.info.setText(str(e))
            return
        self.get.setEnabled(False)
        fr, half = geo.Frame(*self.geo, *self.fit.value()), self.lv.half
        self.worker = Worker(lambda pr: osm.outlines(osm.fetch(fr, half, pr, "building"), fr, half), self)
        self.worker.progress.connect(self.info.setText)
        self.worker.done.connect(self.ready)
        self.worker.failed.connect(lambda m: (self.info.setText(m), self.get.setEnabled(True)))
        self.worker.start()

    def ready(self, out):
        self.out = out
        self.get.setEnabled(True)
        self.redraw()

    def redraw(self):
        if not self.out:
            if self.worker and self.get.isEnabled():
                self.info.setText("OpenStreetMap has no buildings here.")
            return
        names = [self.pal.item(i).data(Qt.UserRole) for i in range(self.pal.count()) if self.pal.item(i).checkState() == Qt.Checked]
        self.objs, skip = ob.buildings(self.lv, self.lib, self.out, names)
        busy = 0
        if self.free.isChecked() and len(self.t.objs):
            big = [i for i, o in enumerate(self.t.objs) if (b := self.lib.bounds(o.name.lower())) and np.ptp(b, axis=0)[[0, 2]].min() > 2]
            P = self.t.pose[big][:, [0, 2]]
            keep = [o for o in self.objs if not len(P) or np.hypot(P[:, 0] - o.x, P[:, 1] - o.z).min() > 5]
            busy, self.objs = len(self.objs) - len(keep), keep
        px, h = QPixmap(self.back), self.lv.half
        p, k = QPainter(px), px.width() / self.lv.world
        p.setRenderHint(QPainter.Antialiasing)
        poly = lambda P: QPolygonF([QPointF((x + h) * k, (h - z) * k) for x, z in P])
        p.setPen(QPen(QColor("#ff5050"), 1))
        for P in self.out:
            p.drawPolygon(poly(P))
        p.setPen(QPen(QColor("#101418"), 0.6))
        p.setBrush(QColor("#ffd24a"))
        for o in self.objs:
            p.drawPolygon(poly(ob.footprint(o, self.lib.bounds(o.name.lower()))))
        p.end()
        self.view.setPixmap(px)
        self.info.setText("Outlines: {0}. {1} buildings will be placed. No matching model: {2} (red outline).".format(len(self.out), len(self.objs), skip) + (" Occupied places: {0}.".format(busy) if busy else ""))
        self.box.button(QDialogButtonBox.Ok).setEnabled(bool(self.objs))

    def done(self, r):
        if self.worker:
            self.worker.wait()
        super().done(r)

    def apply(self):
        t, lv, st = self.t, self.lv, edit.Stroke(self.lv)
        if (self.geo, self.fit.value()) != (lv.geo, lv.geo_fit):
            lv.geo, lv.geo_fit = self.geo, self.fit.value()
            lv.dirty.add("geo")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        if self.flat.isChecked():
            t.win._inv("height", ob.flatten(st, self.objs, self.lib))
        if self.clear.isChecked():
            kinds = set()
            for o in self.objs:
                F = ob.footprint(o, self.lib.bounds(o.name.lower()))
                a, b = (F[0] + F[1]) / 2, (F[2] + F[3]) / 2
                kinds |= set(growth.clear_line(st, [tuple(a), tuple(b)], float(np.hypot(*(F[1] - F[0]))) / 2 + 1))
            t.win._cleared(kinds)
        QApplication.restoreOverrideCursor()
        t.win._select_tool("obj")
        t.add(self.objs, st, select=True)
        t.say("Placed {0} buildings. Ctrl+Z undoes everything.".format(len(self.objs)))
