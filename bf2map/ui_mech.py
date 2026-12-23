"""Narzędzia ruchomych obiektów: windy, bramy, szlabany i ich przyciski."""
from __future__ import annotations

import math
import time
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .i18n import _t
from . import edit, mechanisms as me, objects as ob
from .ext import Ext
from .ui_shell import Fold

HOT, COLD, BTN = (1, .85, .1, 1), (1, .55, .2, 1), (.35, .9, 1, 1)
LOOKS = [(_t("Skrzynka z przełącznikiem"), "xp1_airtower_elevator_switch"), (_t("Mały przycisk"), "xp1_airtower_elevator_button"),
         (_t("Bez modelu (niewidoczny)"), "")]
FRONT = {"xp1_airtower_elevator_switch": 90.0, "xp1_airtower_elevator_button": 90.0}      # o ile obrócić, żeby przód szedł wzdłuż +z
BOX = np.full(3, -.5), np.full(3, .5)


class MechTools(Ext):
    SECTION, KEY = _t("Ruchome"), "mech"
    TOOLS = [("mech", _t("Zaznacz / przesuń"), _t("Klik wybiera ruchomą rzecz albo przycisk, przeciąganie przesuwa. Przecinek i kropka obracają, "
                                              "Delete usuwa. Spacja pokazuje ruch.")),
             ("mechadd", _t("Zrób ruchomy"), _t("Kliknij obiekt stojący na mapie: skrzydło bramy, drzwi, szlaban albo platformę. Jeśli go jeszcze "
                                            "nie ma, postaw go najpierw w dziale Obiekty.")),
             ("mechbtn", _t("Dodaj przycisk"), _t("Wybierz ruchomą rzecz, a potem kliknij miejsce na ścianie, słupku albo ziemi. Kolejne kliknięcia "
                                              "dodają następne przyciski do tej samej rzeczy."))]

    def __init__(self, win):
        self.g = self.saved = me.Mech()
        self.text, self.m, self.b, self.mv, self.filling, self.t0 = ("", ""), None, None, None, False, None
        super().__init__(win)
        self.clock = QTimer(self.page, interval=25, timeout=self._tick)

    # ---- panel
    def build(self):
        from .app import spin
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        b = self.box_m = QGroupBox(_t("Ruch"))
        f = self.mf = QFormLayout(b)
        self.info = QLabel(wordWrap=True)
        self.preset = QComboBox()
        self.preset.addItem(_t("Zastosuj gotowy ruch…"))
        self.preset.addItems(list(me.PRESETS))
        self.preset.activated.connect(self._preset)
        self.kind = QComboBox()
        self.kind.addItems([_t("przesuwa się"), _t("obraca się")])
        self.dir = QComboBox()
        self.dir.addItems(me.DIRS)
        self.dist = spin(3, 0.05, 500, 0.25, 2, " m")
        self.how = QComboBox()
        self.how.addItems(me.TURNS)
        self.hinge = QComboBox()
        self.hinge.addItems(me.HINGES)
        self.deg = spin(90, -175, 175, 5, 1, "°")
        self.deg.setToolTip(_t("Wartość ujemna obraca w drugą stronę"))
        self.secs = spin(3, 0.1, 600, 0.5, 1, " s")
        self.pace = QLabel()
        self.mode = QComboBox()
        self.mode.addItems([_t("Wraca po ponownym wciśnięciu"), _t("Wraca samo")])
        self.wait = spin(10, 0, 600, 1, 1, " s")
        self.start = spin(0, 0, 600, 0.5, 1, " s")
        self.ride = QComboBox()
        self.ride.addItems([_t("Przeszkoda (drzwi, brama)"), _t("Platforma (można na niej stać)")])
        self.y = spin(0, -999, 9999, 0.1, 2, " m")
        self.yaw = spin(0, -360, 360, 5, 1, "°")
        self.snd = self._sounds()
        self.b_play = QPushButton(_t("▶ Pokaż ruch (spacja)"), clicked=lambda: self.play())
        more = QWidget()
        f2 = QFormLayout(more)
        for n, q in ((_t("Rusza po"), self.start), (_t("Rodzaj"), self.ride), (_t("Wysokość"), self.y), (_t("Obrót"), self.yaw)):
            f2.addRow(n, q)
        for n, q in ((None, self.info), (None, self.preset), (_t("Co robi"), self.kind), (_t("Kierunek"), self.dir), (_t("O ile"), self.dist),
                     (_t("Obraca się"), self.how), (_t("Zawias"), self.hinge), (_t("O ile"), self.deg), (_t("Ruch trwa"), self.secs), (None, self.pace),
                     (_t("Powrót"), self.mode), (_t("Czeka"), self.wait), (_t("Dźwięk"), self.snd),
                     (None, Fold(self.win, _t("Opóźnienie, rodzaj i położenie"), more)), (None, self.b_play),
                     (None, QPushButton(_t("Dodaj przycisk"), clicked=lambda: self.win._select_tool("mechbtn"))),
                     (None, QPushButton(_t("Zamień z powrotem na zwykły obiekt"), clicked=lambda: self.back())),
                     (None, QPushButton(_t("Usuń z mapy"), clicked=lambda: self.delete(False)))):
            f.addRow(n, q) if n else f.addRow(q)
        lay.addWidget(b)
        b = self.box_b = QGroupBox(_t("Przycisk"))
        f = QFormLayout(b)
        self.binfo = QLabel(wordWrap=True)
        self.links = QListWidget()
        self.links.setFixedHeight(110)
        self.links.itemChanged.connect(self._linked)
        self.radius = spin(1.5, 0.5, 20, 0.5, 1, " m")
        self.bsnd = self._sounds()
        self.by = spin(0, -999, 9999, 0.1, 2, " m")
        f.addRow(self.binfo)
        f.addRow(QLabel(_t("Uruchamia:")))
        f.addRow(self.links)
        f.addRow(_t("Działa z odległości"), self.radius)
        f.addRow(_t("Dźwięk"), self.bsnd)
        f.addRow(_t("Wysokość"), self.by)
        f.addRow(QPushButton(_t("Usuń przycisk"), clicked=lambda: self.delete(True)))
        lay.addWidget(b)
        b = self.box_n = QGroupBox(_t("Nowy przycisk"))
        f = QFormLayout(b)
        self.look = QComboBox()
        for t, n in LOOKS:
            self.look.addItem(t, n)
        self.bh = spin(1.2, 0, 5, 0.1, 1, " m")
        self.bh.setToolTip(_t("Tylko przy kliknięciu w ziemię. Na ścianie przycisk staje tam, gdzie klikniesz"))
        f.addRow(_t("Wygląd"), self.look)
        f.addRow(_t("Nad ziemią"), self.bh)
        lay.addWidget(b)
        self.sum = QLabel(wordWrap=True)
        self.sum.setObjectName("hint")
        lay.addWidget(self.sum)
        lay.addStretch(1)
        for q in (self.dist, self.deg, self.secs, self.wait, self.start, self.y, self.yaw, self.radius, self.by):
            q.setKeyboardTracking(False)
            q.valueChanged.connect(lambda _, q=q: self._edited(q))
        for q in (self.kind, self.dir, self.how, self.hinge, self.mode, self.ride, self.snd, self.bsnd):
            q.activated.connect(lambda _, q=q: self._edited(q))
        return w

    def _sounds(self):
        c = QComboBox()
        c.addItem(_t("bez dźwięku"), "")
        for n, f in me.SOUNDS.items():
            c.addItem(n, f)
        return c

    @property
    def O(self):
        return self.win.ext[0]

    def box(self, m):
        return (self.O.lib and m.model and self.O.lib.bounds(m.model.lower())) or BOX

    # ---- dane
    def set_level(self, lv, new):
        self.stop()
        self.text, self.g = (("", ""), me.Mech()) if new else me.load(lv)
        self.saved, self.m, self.b = self.g, None, None
        self.models()

    def state(self):
        return self.g

    def restore(self, s):
        self.g = s
        self.m = self.m if s.mover(self.m) else None
        self.b = self.b if s.button(self.b) else None
        self.models()
        self.draw()

    @property
    def dirty(self):
        return self.g != self.saved

    def save(self, bk):
        if self.g == self.saved:
            return ""
        now = tuple(me._file(self.lv, f) for f in (me.TEMPLATES, me.PLACES))
        old = self.saved
        if now != self.text and any(self.text):             # zmienione w międzyczasie: moje zmiany na nowej wersji pliku
            old = g = me.parse(*now, me._own(self.lv))
            mine, was = ({x.name: x for x in q.movers + q.buttons} for q in (self.g, self.saved))
            for n, x in mine.items():
                if was.get(n) != x:
                    g = g.put(x)
            for n in was.keys() - mine.keys():
                x = g.mover(n) or g.button(n)
                g = g.drop(x) if x else g
            self.g = g
        self.text, self.g, notes = me.save(self.lv, self.O.lib, now, old, self.g, bk)
        self.saved = self.g
        return _t(" Ruchome: {0}, przyciski: {1}.").format(len(self.g.movers), len(self.g.buttons)) + "".join(_t(" Uwaga: {0}.").format(n) for n in notes)

    def change(self, g, objs=None):
        """Nowy stan razem ze zmianą zwykłych obiektów, jako jeden krok historii."""
        if g == self.g and objs is None:
            return
        before, st = self.g, edit.Stroke(self.lv)
        if objs is not None:
            o = self.O.state()
            self.O.objs, self.O.sel = list(objs), set()
            self.O.refresh()
            st.extra = {self.O.KEY: (o, self.O.state())}
        self.g = g
        self.push(before, st)
        self.models()
        self.draw()

    def problems(self):
        return me.check(self.lv, self.O.lib, self.g) if self.lv else []

    def models(self, t: float | None = None, only=()):
        self.view.set_always([m.pose(self._state(m, t) if m.name in only else 0.0) for m in self.g.movers if m.model])

    # ---- podgląd ruchu
    @staticmethod
    def _state(m, t):
        if t is None:
            return 0.0
        if m.cycles > 1 or t <= m.total + 1.5:
            return m.at(t)
        return 1.0 - min((t - m.total - 1.5) / max(m.time, 1e-6), 1.0)      # powrót po drugim wciśnięciu

    def _playing(self):
        b, m = self.g.button(self.b), self.g.mover(self.m)
        return tuple(q.name for t in b.targets if (q := self.g.mover(t))) if b else (m.name,) if m else ()

    def play(self):
        if self.t0 is not None:
            self.stop()
            return
        self.run = self._playing()
        if not self.run:
            self.say(_t("Wybierz ruchomą rzecz albo przycisk"))
            return
        self.t0 = time.perf_counter()
        self.end = max(m.total + (1.5 + m.time if m.cycles < 2 else 0) for m in map(self.g.mover, self.run)) + .5
        self.b_play.setText(_t("■ Zatrzymaj"))
        self.clock.start()
        self.draw()

    def _tick(self):
        t = time.perf_counter() - self.t0
        if t > self.end:
            self.stop()
        else:
            self.models(t, self.run)

    def stop(self):
        if self.t0 is None:
            return
        self.clock.stop()
        self.t0 = None
        self.b_play.setText(_t("▶ Pokaż ruch (spacja)"))
        self.models()
        self.draw()

    # ---- panel: odczyt i zmiana
    def _panel(self):
        self.filling = True
        m, b, tool = self.g.mover(self.m), self.g.button(self.b), self.tool
        self.box_m.setVisible(m is not None and tool != "mechbtn")
        self.box_b.setVisible(b is not None)
        self.box_n.setVisible(tool == "mechbtn")
        if m:
            x, turn = self.box(m), m.kind == me.TURN
            n = sum(m.name.lower() in {t.lower() for t in q.targets} for q in self.g.buttons)
            self.info.setText(f"<b>{m.model or _t('model wpisany ręcznie w pliku')}</b><br>{me.short(m.name)}<br>" +
                              (_t("Przyciski: {0}").format(n) if n else _t("<span style='color:#ff9060'>Nie ma jeszcze przycisku</span>")))
            for q, on in ((self.dir, not turn), (self.dist, not turn), (self.how, turn), (self.hinge, turn), (self.deg, turn),
                          (self.wait, m.cycles > 1)):
                self.mf.setRowVisible(q, on)
            self.kind.setCurrentIndex(m.kind)
            i, d = me.slide_info(m, x)
            self.dir.setCurrentIndex(i), self.dist.setValue(d or 0.05)
            how, deg = me.turn_info(m, x)
            self.how.setCurrentText(how), self.deg.setValue(deg)
            self.hinge.setCurrentText(me.hinge_name(x, m.pivot))
            ok = not m.model or me.can_pivot(self.O.lib, m.model) if self.O.lib else False
            self.hinge.setEnabled(bool(ok))
            self.hinge.setToolTip("" if ok else _t("Tego modelu nie umiem przestawić, obraca się wokół swojego punktu zaczepienia"))
            self.secs.setValue(m.time)
            self.pace.setText(_t("To {0:.2f} ").format(m.speed).replace(".", ",") + (_t("stopni na sekundę") if turn else "m/s"))
            self.mode.setCurrentIndex(int(m.cycles > 1)), self.wait.setValue(m.wait), self.start.setValue(m.start)
            self.ride.setCurrentIndex(int(m.ride))
            self._pick(self.snd, m.sound)
            self.y.setValue(m.pose(0).y), self.yaw.setValue(m.rot[0])
            self.preset.setCurrentIndex(0)
        if b:
            self.binfo.setText(_t("<b>{0}</b><br>Kolejne wciśnięcie działa po {1:g} s").format(me.short(b.name), b.pause))
            self.links.clear()
            low = {t.lower() for t in b.targets}
            for q in self.g.movers:
                i = QListWidgetItem(f"{q.model or me.short(q.name)}  ({me.short(q.name)})")
                i.setData(Qt.UserRole, q.name)
                i.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                i.setCheckState(Qt.Checked if q.name.lower() in low else Qt.Unchecked)
                self.links.addItem(i)
            self.radius.setValue(b.radius), self.by.setValue(b.pos[1])
            self._pick(self.bsnd, b.sound)
        t = _t("Ruchome rzeczy na mapie: {0}, przyciski: {1}.").format(len(self.g.movers), len(self.g.buttons))
        if tool == "mechbtn":
            t = (_t("Przycisk uruchomi: {0}. ").format(m.model) if m else _t("Najpierw kliknij ruchomą rzecz, którą ma uruchamiać. ")) + t
        elif not self.g.movers:
            t = _t("Na mapie nie ma jeszcze nic ruchomego. Zacznij od „Zrób ruchomy” i kliknij bramę, drzwi albo platformę.")
        self.sum.setText(t)
        self.filling = False

    @staticmethod
    def _pick(c, file):
        i = next((i for i in range(c.count()) if (c.itemData(i) or "").lower() == file.lower()), -1)
        if i < 0:
            c.addItem(file.rsplit("/", 1)[-1], file)
            i = c.count() - 1
        c.setCurrentIndex(i)

    def _preset(self, i):
        m = self.g.mover(self.m)
        if i and m:
            self.apply(list(me.PRESETS)[i - 1])

    def apply(self, name):
        m = self.g.mover(self.m)
        n = me.apply(me.with_pivot(m, (0, 0, 0)), self.box(m), name)
        if any(n.pivot) and not me.can_pivot(self.O.lib, m.model):
            h, d = me.turn_info(n, self.box(m))
            n = replace(me.turned(replace(me.with_pivot(n, (0, 0, 0)), pos2=m.pos), self.box(m), h, d), speed=n.speed)
            self.say(_t("Tego modelu nie umiem przestawić na zawias, więc obraca się wokół swojego punktu zaczepienia"))
        self.change(self.g.put(n).timed(n.name))

    def _edited(self, q):
        if self.filling:
            return
        g, b, m = self.g, self.g.button(self.b), self.g.mover(self.m)
        if q in (self.radius, self.bsnd, self.by):
            if not b:
                return
            if q is self.by:
                self._shift(b, (0, self.by.value() - b.pos[1], 0))
                return
            self.change(g.put(replace(b, radius=self.radius.value(), sound=self.bsnd.currentData())))
            return
        if not m:
            return
        x, T = self.box(m), self.secs.value()
        if q is self.kind:
            k = self.kind.currentIndex()
            if k == m.kind:
                return
            n = me.turned(m, x, me.TURNS[0], 90) if k else me.slid(me.with_pivot(replace(m, rot2=m.rot), (0, 0, 0)), 3, 2.0, x)
        elif q in (self.dir, self.dist):
            n = me.slid(m, self.dir.currentIndex(), self.dist.value(), x)
        elif q in (self.how, self.deg):
            n = me.turned(m, x, self.how.currentText(), self.deg.value() or 1)
        elif q is self.hinge:
            h, d = me.turn_info(m, x)
            n = me.turned(me.with_pivot(replace(m, rot2=m.rot), me.hinge(x, self.hinge.currentText())), x, h, d)
        elif q is self.secs:
            n = m
        elif q in (self.mode, self.wait):
            two = self.mode.currentIndex() == 1
            n = replace(m, cycles=2 if two else 1, wait=(self.wait.value() or 10.0) if two else 0.0)
        elif q is self.start:
            n = replace(m, start=self.start.value())
        elif q is self.ride:
            n = replace(m, ride=self.ride.currentIndex() == 1)
        elif q is self.snd:
            n = replace(m, sound=self.snd.currentData())
        elif q is self.y:
            n = me.moved(m, (0, self.y.value() - m.pose(0).y, 0))
        else:
            n = self._spin(m, self.yaw.value() - m.rot[0])
        if q in (self.kind, self.dir, self.dist, self.how, self.deg, self.hinge, self.secs):
            n = replace(n, speed=round(max(n.travel / max(T, .1), .001), 4))
        self.change(g.put(n).timed(n.name))

    def _spin(self, m, deg):
        """Obrót w miejscu: środek modelu zostaje, a zawias wędruje razem z nim."""
        x = self.box(m)
        c = (np.array(x[0]) + x[1]) / 2
        world = lambda o: np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ c
        n = me.spun(m, deg)
        d = world(m.pose(0)) - world(n.pose(0))
        return me.moved(n, (d[0], 0, d[2]))

    def _linked(self, *_):
        b = self.g.button(self.b)
        if self.filling or not b:
            return
        on = [self.links.item(i).data(Qt.UserRole) for i in range(self.links.count()) if self.links.item(i).checkState() == Qt.Checked]
        keep = [t for t in b.targets if t.lower() in {o.lower() for o in on} or not self.g.mover(t)]
        n = replace(b, targets=tuple(keep + [o for o in on if o.lower() not in {k.lower() for k in keep}]))
        n = replace(n, pause=self.g.need(n))
        QTimer.singleShot(0, lambda: self.change(self.g.put(n)))        # lista przebudowuje się po zakończeniu kliknięcia

    # ---- okno
    def select(self, tool):
        self.mv = None
        self.view.sky_clicks = True
        if tool != "mech" and not self.g.mover(self.m) and self.g.movers and tool == "mechbtn" and len(self.g.movers) == 1:
            self.m = self.g.movers[0].name
        if tool == "mechbtn":
            self.b = None
        self.draw()

    def leave(self):
        self.stop()
        self.view.sky_clicks = False
        self.view.labels, self.view.marks, self.view.lines = [], [], []
        self.view.set_ghost([])

    def center(self, m, f=0.0):
        o, x = m.pose(f), self.box(m)
        return np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ ((np.array(x[0]) + x[1]) / 2)

    def draw(self):
        if not self.active or self.lv is None:
            return
        L, M, T, V, ghost = [], [], [], self.view, []
        for m in self.g.movers:
            hot = m.name == self.m
            c = HOT if hot else COLD
            P = np.array([self.center(m, f) for f in np.linspace(0, 1, 13)])
            M.append((P[:1], c, 15.0 if hot else 11.0))
            L.append((P, c, False))
            T.append((tuple(P[0] + (0, .4, 0)), m.model or me.short(m.name), c[:3]))
            if hot and m.model and self.t0 is None:
                ghost.append(m.pose(1))
                if m.kind == me.TURN:
                    M.append((np.array([m.pos]), (1, .3, .3, 1), 10.0))
        for b in self.g.buttons:
            hot, p = b.name == self.b, np.array(b.pos)
            c = HOT if hot else BTN
            M.append((p[None], c, 13.0 if hot else 9.0))
            a = np.linspace(0, 2 * np.pi, 32, endpoint=False)
            L.append((p + np.stack([np.cos(a), 0 * a, np.sin(a)], -1) * b.radius, c, True))
            for t in b.targets:
                if q := self.g.mover(t):
                    L.append((np.array([p, self.center(q)]), (*BTN[:3], .6), False))
            if hot or np.linalg.norm(p - V.eye) < 120:
                T.append((tuple(p + (0, .25, 0)), _t("przycisk"), c[:3]))
        V.lines, V.marks, V.labels = L, M, T
        V.set_ghost(ghost)
        self._panel()

    def _near(self):
        """(ruchoma rzecz, przycisk) pod kursorem: jedno z nich albo nic."""
        X = [(b, np.array(b.pos)) for b in self.g.buttons] + [(m, self.center(m)) for m in self.g.movers]
        if not X:
            return None
        S, ok = self.view.screen(np.array([p for _, p in X]))
        q = self.view._last
        d = np.where(ok, np.hypot(S[:, 0] - q.x(), S[:, 1] - q.y()), 1e9)
        if d.min() < 14:
            return X[int(d.argmin())][0]
        h = self.view.hit(q, self.view._always)
        return [m for m in self.g.movers if m.model][h[0]] if h else None

    def press(self, x, z, mods):
        self.stop()
        tool = self.tool
        if tool == "mechadd":
            self._convert()
            return
        n = self._near()
        if tool == "mechbtn":
            if isinstance(n, me.Mover) and self.g.mover(self.m) is None:
                self.m, self.b = n.name, None
            elif isinstance(n, me.Button):
                self.b = n.name
            else:
                self._add_button(x, z)
                return
            self.draw()
            return
        if isinstance(n, me.Button):
            self.b = n.name
        elif n:
            self.m, self.b = n.name, None
        else:
            self.m = self.b = None
        if n:
            self.mv = {"n": n, "at": (x, z), "on": False, "px": QPointF(self.view._last), "g": self.g, "o": self.O.state()}
        self.draw()

    def _convert(self):
        i = None
        for dx, dy in ((0, 0), (0, -5), (0, 5), (-5, 0), (5, 0), (0, -10), (0, 10), (-10, 0), (10, 0)):   # cienkie szlabany
            i = self.view.pick_object(QPointF(self.view._last) + QPointF(dx, dy))
            if i is not None and not me.why_not(self.O.lib, self.O.objs[i].name) or self.O.lib is None:
                break
        else:
            i = self.view.pick_object(self.view._last)
        if i is None or self.O.lib is None:
            self.say(_t("Kliknij obiekt, który stoi na mapie"))
            return
        o = self.O.objs[i]
        why = me.why_not(self.O.lib, o.name)
        if why:
            self.say(_t("Z „{0}” nie zrobię ruchomego: {1}").format(o.name, why))
            return
        x = self.O.lib.bounds(o.name.lower())
        m = me.new_mover(self.g, o, x)
        if any(m.pivot) and not me.can_pivot(self.O.lib, o.name):
            m = me.new_mover(self.g, o, x, _t("Brama przesuwna"))
        self.m, self.b = m.name, None
        self.change(self.g.put(m), [q for k, q in enumerate(self.O.objs) if k != i])
        self.win._select_tool("mech")
        self.say(_t("„{0}” jest ruchomy, wybrałem: {1}. Zmień ustawienia po prawej i dodaj przycisk.").format(o.name, me.guess(x).lower()))

    def _add_button(self, x, z):
        m = self.g.mover(self.m)
        if m is None:
            self.say(_t("Najpierw kliknij ruchomą rzecz, którą przycisk ma uruchamiać"))
            return
        look = self.look.currentData()
        h = self.view.hit(self.view._last)
        k = self.view.hit(self.view._last, self.view._always)
        if k and (h is None or np.linalg.norm(k[1] - self.view.eye) < np.linalg.norm(h[1] - self.view.eye) - .01):
            h = k
        if h:
            p, n = h[1], h[2]
        elif math.isnan(x):
            return
        else:
            p, n = np.array([x, float(self.lv.height_at(x, z)) + self.bh.value(), z]), None
        if n is None or math.hypot(n[0], n[2]) < .3:            # ziemia albo podłoga: przodem do patrzącego
            if n is not None:
                p = p + (0, self.bh.value(), 0)
            n = self.view.eye - p
        yaw = math.degrees(math.atan2(n[0], n[2]))
        b = me.new_button(self.g, p + np.array([n[0], 0, n[2]]) / max(math.hypot(n[0], n[2]), 1e-6) * .03, (m.name,), me.SOUNDS[_t("przycisk")])
        objs = None
        if look and look in self.O.lib.templates:
            t = self.O.lib.templates[look].name
            objs = list(self.O.objs) + [ob.Obj(t, *b.pos, round((yaw + FRONT.get(look, 0) + 180) % 360 - 180, 3))]
        self.b = b.name
        self.change(self.g.put(b), objs)
        if k is h and h is not None:
            self.say(_t("Uwaga: przycisk stoi w miejscu i nie pojedzie z ruchomą rzeczą. Lepiej postaw go na ścianie obok, "
                        "po jednym na każdym piętrze"))
        else:
            self.say(_t("Przycisk uruchamia: {0}. Kliknij dalej, aby dodać kolejny.").format(m.model))

    def _look(self, b, objs=None):
        """Numery obiektów, które są wyglądem przycisku."""
        names = {n for _, n in LOOKS if n}
        return {i for i, o in enumerate(self.O.objs if objs is None else objs)
                if o.name.lower() in names and math.dist(o.pos, b.pos) < .05}

    def _shift(self, x, d, objs=None):
        """Przesuwa rzecz albo przycisk razem z jego modelem."""
        n = me.moved(x, d)
        if isinstance(x, me.Button):
            objs = list(self.O.objs if objs is None else objs)
            I = self._look(x, objs)
            for i in I:
                o = objs[i]
                objs[i] = o.moved(x=n.pos[0], y=n.pos[1], z=n.pos[2])
            self.change(self.g.put(n), objs if I else None)
        else:
            self.change(self.g.put(n))

    def drag(self, x, z, dt):
        m = self.mv
        if not m or math.isnan(x) or math.isnan(m["at"][0]):
            return
        if not m["on"] and (QPointF(self.view._last) - m["px"]).manhattanLength() < 5:
            return
        m["on"] = True
        a, b = m["at"], (x, z)
        dy = float(self.lv.height_at(*b)) - float(self.lv.height_at(*a)) if isinstance(m["n"], me.Mover) else 0.0
        m["d"] = b[0] - a[0], dy, b[1] - a[1]
        self.g = m["g"].put(me.moved(m["n"], m["d"]))
        self.models()
        self.draw()

    def release(self):
        m, self.mv = self.mv, None
        if m and m["on"]:
            self.g = m["g"]
            self._shift(m["n"], m["d"])

    def delete(self, button=None):
        """Bez podania czego: zaznaczony przycisk, a jeśli go nie ma, ruchoma rzecz."""
        b, m = self.g.button(self.b), self.g.mover(self.m)
        x = m if button is False else b or m
        if not x:
            return
        objs = None
        if x is b:
            I = self._look(b)
            objs = [o for i, o in enumerate(self.O.objs) if i not in I] if I else None
            self.b = None
        else:
            self.m = None
        self.change(self.g.drop(x), objs)

    def back(self):
        m = self.g.mover(self.m)
        if m and m.model:
            self.m = None
            o = m.pose(0)
            self.change(self.g.drop(m), list(self.O.objs) + [o.moved(x=o.x, y=o.y, z=o.z, yaw=o.yaw, pitch=o.pitch, roll=o.roll)])

    def key(self, e):
        k = e.key()
        turn = {Qt.Key_Comma: -1, Qt.Key_Less: -1, Qt.Key_Period: 1, Qt.Key_Greater: 1}.get(k)
        m = self.g.mover(self.m)
        if turn and m and not self.b:
            self.change(self.g.put(self._spin(m, turn * (1 if e.modifiers() & Qt.ShiftModifier else 15))))
        elif k == Qt.Key_Space:
            self.play()
        elif k == Qt.Key_Delete:
            self.delete()
        elif k == Qt.Key_Escape:
            self.m = self.b = None
            self.draw()
        else:
            return False
        return True
