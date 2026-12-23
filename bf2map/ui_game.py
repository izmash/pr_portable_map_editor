"""Narzędzia rozgrywki: warstwy trybów, flagi z trasami AASv4, pojazdy, punkty odrodzenia i granice mapy."""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .i18n import _t
from . import gameplay as gp, newlevel
from .ext import Ext
from .objects import Obj

TEAM = {0: (.92, .92, .92, 1), 1: (.35, .65, 1, 1), 2: (1, .35, .3, 1)}
ROUTE = [(1, .85, .2, 1), (.3, .9, .5, 1), (.95, .5, .95, 1), (1, .6, .2, 1), (.4, .85, 1, 1), (.75, .6, 1, 1), (.7, 1, .3, 1),
         (1, .5, .6, 1), (.6, .9, .8, 1), (.9, .8, .6, 1)]


class GameTools(Ext):
    SECTION, KEY = _t("Rozgrywka"), "game"
    TOOLS = [("gp", _t("Zaznacz / przesuń"), _t("Klik wybiera flagę, pojazd, punkt odrodzenia albo róg strefy, przeciąganie przesuwa. Przecinek i "
                                            "kropka obracają, Delete usuwa. Ctrl + klik na krawędzi strefy dodaje róg, na rogu go usuwa.")),
             ("gpflag", _t("Flaga / baza"), _t("Ustaw nazwę i kolejność, potem kliknij miejsce.")),
             ("gpcar", _t("Pojazd"), _t("Wybierz pojazd i kliknij miejsce, a przeciągając ustaw kierunek. Pojazd należy do najbliższej flagi "
                                    "lub bazy.")),
             ("gpspawn", _t("Punkt odrodzenia"), _t("Kliknij miejsce, przeciągając ustaw kierunek. Punkt należy do najbliższej flagi lub bazy.")),
             ("gparea", _t("Granica / strefa"), _t("Klikaj rogi, dwuklik lub Enter kończy, Backspace cofa róg, Esc anuluje."))]

    def __init__(self, win):
        self.g, self.saved, self.setup, self.setup0 = gp.Game(), gp.Game(), gp.Setup(), gp.Setup()
        self.sel, self.pts, self.mv, self.filling, self.disk = None, [], None, False, ""
        super().__init__(win)

    # ---- panel ----
    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        b = QGroupBox(_t("Tryb i rozmiar"))
        f = QVBoxLayout(b)
        self.layer = QComboBox()
        self.layer.currentIndexChanged.connect(self._layer_changed)
        self.route = QComboBox()
        self.route.currentIndexChanged.connect(lambda *_: self.draw())
        g = QGridLayout()
        for i, (t, fn) in enumerate(((_t("Dodaj tryb…"), self.add_layer), (_t("Skopiuj z innego…"), self.copy_layer),
                                     (_t("Frakcje i tickety…"), self.edit_setup), (_t("Cała mapa jako granica"), self.full_area))):
            g.addWidget(QPushButton(t, clicked=lambda _=0, fn=fn: fn()), i // 2, i % 2)
        for q in (self.layer, self.route):
            f.addWidget(q)
        f.addLayout(g)
        lay.addWidget(b)

        b = self.box_new = QGroupBox(_t("Nowe"))
        f = self.nf = QFormLayout(b)
        self.n_name = QLineEdit(_t("flaga"), toolTip=_t("Nazwa robocza. W pliku powstanie cpname_mapa_tryb_nazwa"))
        self.n_main = QComboBox()
        self.n_main.addItems([_t("zwykła flaga"), _t("baza główna drużyny 1"), _t("baza główna drużyny 2")])
        self.n_main.currentIndexChanged.connect(lambda i: self.n_seq.setEnabled(i == 0))
        self.n_order, self.n_route, self.n_draw = self._seq()
        self.n_seq = self._row(self.n_order, self.n_route, self.n_draw)
        self.n_find = QLineEdit(placeholderText=_t("Szukaj, np. t72, logistics, supply"), clearButtonEnabled=True)
        self.n_find.textChanged.connect(self._cars)
        self.n_cars = QListWidget()
        self.n_cars.setFixedHeight(170)
        self.n_cars.currentRowChanged.connect(self._car_picked)
        self.n_pic = QLabel(alignment=Qt.AlignCenter)
        self.n_pic.setFixedHeight(130)
        self.n_delay = spin(10, 0, 240, 1, 1, " min")
        self.n_start = QCheckBox(_t("Pierwszy też dopiero po tym czasie"))
        self.n_team = QComboBox()
        self.n_team.addItems([_t("granica mapy dla wszystkich"), _t("zakaz wejścia dla drużyny 1"), _t("zakaz wejścia dla drużyny 2")])
        f.addRow(_t("Nazwa"), self.n_name)
        f.addRow(_t("Rodzaj"), self.n_main)
        f.addRow(self.n_seq)
        f.addRow(self.n_find)
        f.addRow(self.n_cars)
        f.addRow(self.n_pic)
        f.addRow(_t("Odradza się po"), self.n_delay)
        f.addRow(self.n_start)
        f.addRow(_t("Strefa"), self.n_team)
        lay.addWidget(b)
        self.thumb = QTimer(interval=60, timeout=self._thumb)

        b = self.box_sel = QGroupBox(_t("Wybrane"))
        f = self.sf = QFormLayout(b)
        self.s_info = QLabel(_t("Kliknij flagę, pojazd, punkt odrodzenia albo róg strefy."), wordWrap=True)
        self.s_main = QComboBox()
        self.s_main.addItems([_t("zwykła flaga"), _t("baza główna drużyny 1"), _t("baza główna drużyny 2")])
        self.s_order, self.s_route, self.s_draw = self._seq()
        self.s_seq = self._row(self.s_order, self.s_route, self.s_draw)
        self.s_radius = spin(50, 1, 1000, 5, 0, " m")
        self.s_get, self.s_lose = spin(30, 1, 999, 5, 0, " s"), spin(30, 1, 999, 5, 0, " s")
        self.s_v1, self.s_v2 = spin(0, 0, 99999, 5, 0), spin(0, 0, 99999, 5, 0)
        self.s_values = self._row(QLabel(_t("dr. 1")), self.s_v1, QLabel(_t("dr. 2")), self.s_v2)
        self.s_values.setToolTip(_t("Gdy suma wartości flag drużyny dojdzie do 100, przeciwnik zaczyna tracić tickety"))
        self.s_car1, self.s_car2 = QLineEdit(), QLineEdit()
        self.s_cp = QComboBox()
        self.s_min, self.s_max = spin(10, 0, 600, 1, 1, " min"), spin(20, 0, 600, 1, 1, " min")
        self.s_start = QCheckBox(_t("Na początku trzeba na niego czekać"))
        self.s_group = spin(0, 0, 20, 1, 0)
        self.s_yaw = spin(0, -360, 360, 5, 1, "°")
        self.s_team = QComboBox()
        self.s_team.addItems([_t("granica mapy dla wszystkich"), _t("zakaz wejścia dla drużyny 1"), _t("zakaz wejścia dla drużyny 2")])
        self.s_del = QPushButton(_t("Usuń"), clicked=lambda: self.delete())
        self.rows = {"C": (self.s_main, self.s_seq, self.s_radius, self.s_get, self.s_lose, self.s_values),
                     "O": (self.s_car1, self.s_car2, self.s_cp, self.s_min, self.s_max, self.s_start, self.s_yaw),
                     "S": (self.s_cp, self.s_group, self.s_yaw), "A": (self.s_team,)}
        f.addRow(self.s_info)
        for t, q in ((_t("Rodzaj"), self.s_main), (None, self.s_seq), (_t("Promień przejęcia"), self.s_radius), (_t("Czas przejęcia"), self.s_get),
                     (_t("Czas utraty"), self.s_lose), (_t("Wartość"), self.s_values), (_t("Pojazd drużyny 1"), self.s_car1),
                     (_t("Pojazd drużyny 2"), self.s_car2), (_t("Należy do"), self.s_cp), (_t("Odradza się od"), self.s_min),
                     (_t("do"), self.s_max), (None, self.s_start), (_t("Grupa"), self.s_group), (_t("Kierunek"), self.s_yaw), (_t("Strefa"), self.s_team)):
            f.addRow(t, q) if t else f.addRow(q)
        f.addRow(self.s_del)
        for q in (self.s_order, self.s_draw, self.s_radius, self.s_get, self.s_lose, self.s_v1, self.s_v2, self.s_min, self.s_max,
                  self.s_group, self.s_yaw):
            q.setKeyboardTracking(False)
            q.valueChanged.connect(self._edited)
        for q in (self.s_main, self.s_route, self.s_cp, self.s_team):
            q.currentIndexChanged.connect(self._edited)
        for q in (self.s_car1, self.s_car2):
            q.editingFinished.connect(self._edited)
        self.s_start.toggled.connect(self._edited)
        lay.addWidget(b)

        b = self.box_err = QGroupBox(_t("Kontrola AASv4"))
        f = QVBoxLayout(b)
        self.errors = QListWidget(wordWrap=True)
        self.errors.itemClicked.connect(lambda i: i.data(Qt.UserRole) and self.view.look_at(*i.data(Qt.UserRole), 90))
        f.addWidget(self.errors)
        lay.addWidget(b)
        lay.addStretch(1)
        return w

    def _seq(self):
        from .app import spin
        o, r, d = spin(2, 1, 99, 1, 0), QComboBox(), spin(0, 0, 9, 1, 0)
        o.setToolTip(_t("Kolejność od strony drużyny 1. Gdy drużyna 1 ma bazę z numerem 1, pierwsza flaga ma 2"))
        r.addItem(_t("każda"), 0)
        for i in range(1, 10):
            r.addItem(str(i), i)
        r.setToolTip(_t("Na początku rundy gra losuje jedną trasę"))
        d.setSpecialValueText(_t("wsz."))
        d.setToolTip(_t("Ile flag z tym samym krokiem i trasą ma wylosować gra. „wsz.” oznacza wszystkie"))
        return o, r, d

    def _row(self, *w):
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        if len(w) == 3:
            w = QLabel(_t("Krok")), w[0], QLabel(_t("Trasa")), w[1], QLabel(_t("Losuj")), w[2]
        for x in w:
            h.addWidget(x)
        return q

    ROWS = {"gpflag": ("n_name", "n_main", "n_seq"), "gpcar": ("n_find", "n_cars", "n_pic", "n_delay", "n_start"), "gparea": ("n_team",)}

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
            self.n_pic.setPixmap(QPixmap.fromImage(q)) if lib.bounds(n.lower()) else self.n_pic.setText(_t("Bez modelu do pokazania"))

    # ---- dane ----
    def set_level(self, lv, new):
        self.g = gp.Game() if new else gp.load(lv)
        self.saved, self.sel, self.pts = self.g, None, []
        f = lv.path / gp.FILE
        self.disk = f.read_bytes() if not new and f.exists() else b""
        i = lv.path / "Init.con"
        text = newlevel._init(lv) if new else i.read_bytes().decode("latin-1") if i.exists() else ""
        self.setup = self.setup0 = gp.read_setup(text) if text else gp.Setup()
        self._fill_layers()

    def state(self):
        return self.g, self.setup

    def restore(self, s):
        self.g, self.setup = s
        if self.sel and not self._get():
            self.sel = None
        self._fill_layers(self.lid)

    @property
    def dirty(self):
        return self.g != self.saved or self.setup != self.setup0

    def save(self, bk):
        out, p = "", self.lv.path
        if self.setup != self.setup0:
            f = p / "Init.con"
            t = f.read_bytes().decode("latin-1")
            bk.keep(f).write_bytes(gp.write_setup(t, self.setup).encode("latin-1"))
            self.setup0 = self.setup
        if self.g != self.saved:
            f = p / gp.FILE
            now = f.read_bytes() if f.exists() else b""
            why = (_t("Pliki rozgrywki zmieniły się od otwarcia mapy, pewnie w BF2Editorze.") if self.disk and now != self.disk else
                   _t("Plik rozgrywki ma nietypowe wiersze, których nie umiem zachować.") if gp.odd(now.decode("latin-1")) else "")
            if why and QMessageBox.question(self.win, _t("Zapis rozgrywki"), why + _t(" Zapisać moją wersję? Obecna trafi do kopii zapasowych.")) != QMessageBox.Yes:
                return _t(" Rozgrywki nie zapisałem.")
            n, skipped = gp.save(self.lv, self.g, bk, self.saved)
            self.saved, self.disk = self.g, f.read_bytes()
            out = _t(" Rozgrywka: {0} plików trybów.").format(n)
            if skipped:
                out += _t(" Bez zmian, bo mają nietypową zawartość: ") + ", ".join(skipped) + "."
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
            self.layer.addItem(f"{l.label}: {n}" if n else _t("{0}: pusto").format(l.label), l.id)
        if not self.g.layers:
            self.layer.addItem(_t("Brak trybów. Dodaj pierwszy."), 0)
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
        self.route.addItem(_t("Pokaż wszystkie trasy"), -1)
        for r, s in gp.routes(self.g.of(self.lid, "C")).items():
            if r:
                self.route.addItem(_t("Trasa {0}: {1} kroków").format(r, len(s)), r)
        self.filling = False
        self.draw()

    def add_layer(self):
        if not self.lv:
            return
        opts = [(m, s) for m in gp.MODES for s in gp.SIZES]
        name = lambda m, s: f"{gp.MODES[m][0]} {gp.SIZES[s]} ({s})"
        t, ok = QInputDialog.getItem(self.win, _t("Dodaj tryb"), _t("Tryb i rozmiar:"), [name(*o) for o in opts], 2, False)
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
            self.say(_t("Potrzebny jest drugi tryb, z którego można skopiować"))
            return
        t, ok = QInputDialog.getItem(self.win, _t("Skopiuj tryb"), _t("Dodaj do „{0}” zawartość z:").format(dst.label), [l.label for l in src], 0, False)
        if ok:
            self.change(gp.copy_layer(self.g, next(l for l in src if l.label == t), dst))
            self._fill_layers(dst.id)

    def _need_layer(self):
        if self.cur() is None:
            self.make_layer("gpm_cq", "64")
            self.say(_t("Dodałem tryb AAS Std (64)"))
        return self.cur()

    def full_area(self):
        if self.lv:
            l, h = self._need_layer(), self.lv.half - 1
            old = [a for a in self.g.areas if a.layer in (l.id, 1) and a.team == 0 and not a.inverted]
            if old:
                self.say(_t("Ten tryb ma już granicę mapy"))
                return
            self.change(replace(self.g, areas=self.g.areas + (gp.new_area(self.g, l, [(-h, -h), (-h, h), (h, h), (h, -h)]),)))

    def edit_setup(self):
        if self.lv:
            d = SetupDialog(self)
            if d.exec():
                before = self.state()
                self.setup = d.result_setup()
                if self.setup != before[1]:
                    self.push(before)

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

    def _edited(self, *_):
        q = self._get()
        if self.filling or q is None:
            return
        n = q
        if self.sel[0] == "A":
            t = self.s_team.currentIndex()
            n = replace(q, team=t, inverted=t > 0)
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
        kind = None if q is None else self.sel[0]
        for v in self.rows.values():
            for w in v:
                self.sf.setRowVisible(w, bool(kind) and w in self.rows[kind])
        self.sf.setRowVisible(self.s_del, bool(kind))
        self.box_sel.setVisible(bool(kind) or self.tool == "gp")
        if kind == "A":
            self.s_info.setText(_t("<b>{0}</b><br>{1} rogów").format(q.name, len(q.pts)) + (_t(", wspólna dla wszystkich trybów") if q.layer == 1 else ""))
            self.s_team.setCurrentIndex(q.team if q.team < 3 else 0)
        elif kind:
            self.s_info.setText(f"<b>{q.name}</b>" + (_t("<br>numer {0}, supplyGroupId {1}").format(q.id, q.sgid) if kind == "C" else ""))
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
            elif kind == "O":
                self.s_car1.setText(q.vehicles.get(1, "")), self.s_car2.setText(q.vehicles.get(2, ""))
                self.s_min.setValue(q.num("minSpawnDelay") / 60), self.s_max.setValue(q.num("maxSpawnDelay") / 60)
                self.s_start.setChecked(q.num("spawnDelayAtStart") == 1)
            else:
                self.s_group.setValue(q.num("setGroup"))
        else:
            self.s_info.setText(_t("Kliknij flagę, pojazd, punkt odrodzenia albo róg strefy."))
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
            if tied and QMessageBox.question(self.win, _t("Usunąć flagę?"), _t("Do tej flagi należy {0} pojazdów i punktów odrodzenia. Usunąć je razem z nią?").format(len(tied))) != QMessageBox.Yes:
                return
            g = replace(g, items=tuple(i for i in g.items if i is not q and i not in tied))
        self.sel = None
        self.change(g)
        self._layer_changed()

    # ---- rysowanie ----
    def short(self, i):
        l = self.cur()
        n = i.name
        if l and (k := n.lower().find(l.name.lower() + "_")) >= 0:
            n = n[k + len(l.name) + 1:]
        return n.removeprefix("cpname_")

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
            t = _t("BAZA") if f.main else _t("krok {0}").format(s[0]) + (_t(", trasa {0}").format(s[2]) if s[2] else "") + (_t(", losuj {0}").format(s[1]) if s[1] else "") if s \
                else _t("bez kolejności")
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
            a = math.radians((i.rot or (0,))[0])
            q = np.array(i.pos) + (0, .6, 0)
            marks.append((q[None], c, 9.0))
            lines.append((np.array([q, q + (4 * math.sin(a), 0, 4 * math.cos(a))]), c, False))
            if i.kind == "O":
                v = next(iter(i.vehicles.values()), None)
                if v:
                    cars.append(Obj(v, *i.pos, *(i.rot or (0, 0, 0))))
                if np.linalg.norm(np.array(i.pos) - V.eye) < 260:
                    labels.append((up(i, 3.5), v or _t("brak pojazdu"), c[:3]))
        for a in self.g.areas:
            if a.layer in (self.lid, 1) and len(a.pts) > 1:
                P = np.array(a.pts)
                c = (1, 1, 1, 1) if a.team == 0 else TEAM.get(a.team, TEAM[0])
                lines.append((self._edge(P, True), c, False))
                marks.append((self.ground(P[:, 0], P[:, 1], 1), c, 9.0))
                if a.team:
                    m = P.mean(0)
                    labels.append((self.ground(*m, 15), _t("zakaz dla drużyny {0}").format(a.team), c[:3]))
        q = self._get()
        if q is not None:
            at = self.ground(*np.array(q.pts).T, 1) if self.sel[0] == "A" else np.array([up(q, .6)])
            marks.append((at, (1, .85, .1, 1), 17.0))
        if self.pts:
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
        return gp.check(self.g, (lambda v: v.lower() in lib.templates or v.lower() in lib.vehicles) if lib else None)

    def _check(self):
        l = self.cur()
        self.errors.clear()
        if l is None:
            return
        P = [p for p in self.problems() if p.kind == _t("Rozgrywka {0}").format(l.name)]
        for p in P:
            i = QListWidgetItem(p.text)
            i.setData(Qt.UserRole, (p.x, p.z) if p.x or p.z else None)
            self.errors.addItem(i)
        if not P:
            self.errors.addItem(_t("Bez uwag") if any(i.layer == l.id for i in self.g.items) else _t("Ten tryb jest jeszcze pusty"))
        self.errors.setFixedHeight(min(26 + 34 * len(P), 170))

    # ---- mysz ----
    def _near(self):
        """Najbliższy kursorowi obiekt albo róg strefy: (rodzaj, nazwa[, róg])."""
        m, c = [], []
        for i in self.g.of(self.lid):
            if i.kind != "C" or self._visible(i):
                m.append((i.kind, i.name))
                c.append((i.pos[0], i.pos[1] + .6, i.pos[2]))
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
        """Flaga, do której należy nowy pojazd albo punkt: najbliższa."""
        F = self.g.of(self.lid, "C")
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
            self.draw()
            return
        l = self._need_layer()
        if t == "gparea":
            self.pts.append((x, z))
            self.draw((x, z))
            return
        before, F = self.state(), self.owner(x, z)
        if t == "gpflag":
            m = self.n_main.currentIndex()
            o, r = int(self.n_order.value()), self.n_route.currentData()
            new = gp.new_flag(self.g, self.lv, l, self.n_name.text(), x, z, m, None if m else gp.join(o, int(self.n_draw.value()), r))
        elif F is None:
            self.say(_t("Najpierw postaw flagę albo bazę główną, do której będzie to należeć"))
            return
        elif t == "gpcar":
            v = self._car()
            if not v:
                return
            s = int(self.n_delay.value() * 60)
            new = gp.new_spawner(self.g, self.lv, l, F, v, x, z, 0, (s, s), self.n_start.isChecked())
        else:
            new = gp.new_spawn(self.g, self.lv, l, F, x, z)
        self.g = replace(self.g, items=self.g.items + (new,))
        self.sel = new.kind, new.name
        self.mv = {"before": before, "turn": True, "at": (x, z), "on": True}
        self._fill_layers(l.id)
        if t != "gpflag":
            self.say(_t("Należy do: {0}").format(self.short(F)))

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
    """Frakcje, tickety i zasięg widzenia z Init.con."""

    def __init__(self, t: GameTools):
        from .app import buttons, spin
        super().__init__(t.win)
        self.old = s = t.setup
        self.setWindowTitle(_t("Frakcje i tickety"))
        f = QFormLayout(self)
        self.f = []
        for i in (0, 1):
            c = QComboBox()
            c.addItem(_t("bez zmian (ustawienia ręczne w Init.con)") if not s.faction[i] else _t("bez zmian"), s.faction[i])
            for n in gp.factions(t.win.mod):
                c.addItem(n, n)
            c.setCurrentIndex(max(c.findData(s.faction[i]), 0))
            c.setMaxVisibleItems(25)
            self.f.append(c)
            f.addRow(_t("Drużyna {0}").format(i + 1), c)
        g = QGridLayout()
        for c, h in enumerate((_t("Rozmiar"), _t("Tickety drużyny 1"), _t("Tickety drużyny 2"))):
            g.addWidget(QLabel(h), 0, c)
        self.t = {}
        for r, (a, n) in enumerate(gp.SIZES.items(), 1):
            g.addWidget(QLabel(f"{n} ({a})"), r, 0)
            for k in (1, 2):
                q = self.t[a, k] = spin(s.tickets.get((a, k), 500), 1, 9999, 50, 0)
                g.addWidget(q, r, k)
        f.addRow(g)
        self.b = [spin(v, 0, 1000, 5, 0, _t(" na minutę")) for v in s.bleed]
        f.addRow(_t("Utrata ticketów drużyny 1"), self.b[0])
        f.addRow(_t("Utrata ticketów drużyny 2"), self.b[1])
        self.v = spin(s.view or 700, 100, 3000, 50, 0, " m")
        f.addRow(_t("Zasięg widzenia"), self.v)
        f.addRow(QLabel(_t("Końcówki: _sp siły specjalne, _night noc, ww2… II wojna."), wordWrap=True))
        f.addRow(buttons(self, _t("Zastosuj")))

    def result_setup(self) -> gp.Setup:
        return gp.Setup(tuple(c.currentData() or "" for c in self.f), {k: int(q.value()) for k, q in self.t.items()},
                        tuple(int(q.value()) for q in self.b), int(self.v.value()))
