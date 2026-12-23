"""Narzędzie „Okop z obiektów”: rysowanie linii, podgląd modułów i dopasowanie terenu."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QLabel, QPushButton, QWidget

from .i18n import _t
from . import edit, trenches as tr
from .ext import Ext
from .ui_shell import Fold

YELLOW = (1, .8, .2, 1)


class TrenchTools(Ext):
    SECTION, KEY = _t("Obiekty"), "trenches"
    TOOLS = [("objtrench", _t("Okop z obiektów"), _t("Klikaj kolejne punkty okopu. Dwuklik lub Enter stawia moduły i dopasowuje teren, Backspace cofa "
                                                  "punkt, Esc anuluje. Zacznij albo skończ na istniejącym okopie, żeby zrobić odnogę."))]

    def __init__(self, win):
        self.pts, self.plan, self.seed = [], None, 1
        super().__init__(win)
        self.timer = QTimer(win, singleShot=True, interval=25, timeout=self._preview)

    def build(self):
        from .app import spin
        w = QWidget()
        f = QFormLayout(w)
        o = tr.Options()
        self.style, self.front, self.first, self.last, self.season = (QComboBox() for _ in range(5))
        for q, items, now in ((self.style, tr.STYLES, o.style), (self.front, {False: _t("po lewej stronie linii"), True: _t("po prawej stronie linii")}, o.right),
                              (self.first, tr.ENDS, o.start), (self.last, tr.ENDS, o.end), (self.season, {False: _t("zwykła"), True: _t("zimowa")}, o.winter)):
            for k, name in items.items():
                q.addItem(name, k)
            q.setCurrentIndex(q.findData(now))
            q.currentIndexChanged.connect(self._later)
        f.addRow(_t("Układ"), self.style)
        f.addRow(_t("Nieprzyjaciel"), self.front)
        f.addRow(_t("Początek"), self.first)
        f.addRow(_t("Koniec"), self.last)
        f.addRow(_t("Wersja"), self.season)
        f.addRow(QPushButton(_t("Wylosuj inny układ"), clicked=self._again))
        self.shoulder, self.tuck = spin(o.shoulder, 1, 20, 1, 0, " m"), spin(o.tuck * 100, 0, 30, 1, 0, " cm")
        self.terrain, self.paint, self.clear = (QCheckBox(t, checked=True) for t in (
            _t("Dopasuj teren do okopu"), _t("Maluj ziemię"), _t("Usuń stąd drzewa i trawę")))
        self.layer = QComboBox()
        f.addRow(self.terrain)
        body = QWidget()
        g = QFormLayout(body)
        g.addRow(_t("Szerokość skarpy"), self.shoulder)
        g.addRow(_t("Ziemia zachodzi na nasyp"), self.tuck)
        g.addRow(self.paint)
        g.addRow(_t("Detal"), self.layer)
        g.addRow(self.clear)
        f.addRow(Fold(self.win, _t("Więcej o terenie"), body))
        self.info = QLabel(wordWrap=True, objectName="hint")
        f.addRow(self.info)
        return w

    @property
    def objects(self):
        return self.win.ext[0]

    def options(self) -> tr.Options:
        return tr.Options(self.style.currentData(), self.front.currentData(), self.first.currentData(), self.last.currentData(),
                          self.season.currentData(), self.shoulder.value(), self.tuck.value() / 100, self.seed)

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
            self.info.setText(_t("Biblioteka obiektów jeszcze się wczytuje"))
            return False
        if "okop_prosty_8m" not in lib.templates:
            self.info.setText(_t("W modzie nie ma okopów. Skopiuj foldery trenches i textures z izmash_pack do objects/staticobjects/izmash_pack w modzie "
                                 "i uruchom program ponownie."))
            return False
        if not self.pts:
            self.info.setText(_t("Żółty obrys pokazuje moduły. Teren zmieni się dopiero po Enterze."))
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
            self.view.lines += [(self.ground_line(q.outline, True), YELLOW, True) for q in self.plan.pieces]
            self.view.set_ghost(self.plan.objects(self.season.currentData()))
            self.info.setText("\n".join([_t("Moduły: {0}, długość {1:.0f} m").format(len(self.plan.pieces), self.plan.length)] + self.plan.notes))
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
            self.say(_t("Okop musi mieć co najmniej 2 punkty i 6 m długości"))
            return
        st, before, notes = edit.Stroke(self.lv), T.state(), list(p.notes)
        near = [q for i, q in tr.existing(T.objs).items() if i not in p.drop]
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
        T.objs = [q for i, q in enumerate(T.objs) if i not in p.drop] + p.objects(o.winter)
        T.sel = set()
        T.push(before, st)
        T.refresh()
        self.seed += 1
        text = _t("Okop: {0} modułów, {1:.0f} m. Ctrl+Z cofa.").format(len(p.pieces), p.length)
        self.info.setText("\n".join([text] + notes))
        self.say(text)
        self.view.update()
