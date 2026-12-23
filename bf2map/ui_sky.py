"""Okno nieba, słońca, mgły i wody z podglądem na żywo."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
    QWidget)

from . import sky as sk
from .ext import Ext

LIGHT = [("terrain.sunColor", "Słońce na terenie"), ("terrain.GIColor", "Cień na terenie"),
         ("Lightmanager.staticSunColor", "Słońce na budynkach"), ("Lightmanager.staticSkyColor", "Cień na budynkach"),
         ("Lightmanager.sunColor", "Słońce na żołnierzach i pojazdach"), ("Lightmanager.ambientcolor", "Cień na żołnierzach i pojazdach"),
         ("Lightmanager.treeSunColor", "Słońce na drzewach"), ("Lightmanager.treeAmbientColor", "Cień na drzewach")]


class SkyTools(Ext):
    KEY = "sky"

    def __init__(self, win):
        self.t = self.saved = ("", "")
        self.on, self.dlg = False, None
        super().__init__(win)
        self.plain = dict(win.view.env)

    def show_env(self, on=None):
        self.on = self.on if on is None else on
        if self.lv:
            self.view.env = sk.env(*self.t) if self.on and self.t[0] else dict(self.plain)
            self.view.update()

    def set_level(self, lv, new):
        from .newlevel import _SKY, _WATER
        r = lambda n, d: (lv.path / n).read_bytes().decode("latin-1") if not new and (lv.path / n).exists() else d
        self.t = self.saved = r("Sky.con", _SKY), r("Water.con", _WATER)
        self.show_env()

    @property
    def dirty(self):
        return self.t != self.saved

    def state(self):
        return self.t

    def restore(self, s):
        self.t = s
        self.show_env()

    def save(self, bk):
        out = ""
        for n, a, b in zip(("Sky.con", "Water.con"), self.t, self.saved):
            if a != b:
                bk.keep(self.lv.path / n).write_bytes(a.replace("\r\n", "\n").replace("\n", "\r\n").encode("latin-1", "replace"))
                out = " Zapisano niebo i wodę."
        self.saved = self.t
        return out

    def open(self):
        if not self.lv:
            self.say("Najpierw otwórz albo utwórz mapę")
            return
        before, was = self.t, self.on
        self.a_on.setChecked(True)
        d = self.dlg = SkyDialog(self)

        def done(ok):
            self.dlg = None
            if not ok:
                self.t = before
            elif self.t != before:
                self.push(before)
            self.a_on.setChecked(was)
            self.show_env(was)
        d.finished.connect(done)
        d.show()

    def problems(self):
        from .objects import Problem
        if not self.lv or not self.t[0]:
            return []
        end, view = sk.nums(self.t[0], "Renderer.fogStartEndAndBase", (0, 0)), self.win.ext[1].setup.view
        if view and len(end) > 1 and end[1] > view * 1.05:
            return [Problem("Niebo i mgła", f"mgła kończy się na {end[1]:.0f} m, a widok na {view} m, więc teren będzie się urywał", 0, 0)]
        return []


class SkyDialog(QDialog):
    def __init__(self, tools: SkyTools):
        from .app import buttons, spin
        super().__init__(tools.win)
        self.k, self.busy = tools, False
        self.setWindowTitle("Niebo, słońce, mgła i woda")
        outer = QVBoxLayout(self)
        row = QHBoxLayout()
        outer.addLayout(row)
        self.maps = QComboBox()
        self.maps.setMaxVisibleItems(25)
        for d in sorted((tools.win.mod / "levels").glob("*/Sky.con")):
            self.maps.addItem(d.parent.name.replace("_", " "), d.parent)
        row.addWidget(QLabel("Weź całość z mapy"))
        row.addWidget(self.maps, 1)
        row.addWidget(QPushButton("Wczytaj", clicked=self.copy, autoDefault=False))
        cols = QHBoxLayout()
        outer.addLayout(cols)
        a, b = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(a), cols.addLayout(b)

        g = QGroupBox("Słońce i światło")
        f = QFormLayout(g)
        self.az, self.hi = QSlider(Qt.Horizontal, minimum=0, maximum=359), QSlider(Qt.Horizontal, minimum=3, maximum=90)
        self.az_t, self.hi_t = QLabel(), QLabel()
        for s, l, n in ((self.az, self.az_t, "Strona świata"), (self.hi, self.hi_t, "Wysokość")):
            s.setMinimumWidth(170)
            l.setMinimumWidth(90)
            q = QWidget()
            h = QHBoxLayout(q)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(s), h.addWidget(l)
            f.addRow(n, q)
            s.valueChanged.connect(self._sun)
        self.colors = []
        for key, name in LIGHT:
            f.addRow(name, self._color(0, key, 1))
        a.addWidget(g)

        g = QGroupBox("Mgła i niebo")
        f = QFormLayout(g)
        f.addRow("Kolor mgły", self._color(0, "Renderer.fogColor", 255))
        self.f0, self.f1 = spin(0, 0, 5000, 10, 0, " m"), spin(0, 1, 9000, 25, 0, " m")
        f.addRow("Mgła zaczyna się od", self.f0)
        f.addRow("Nic nie widać od", self.f1)
        self.view_t = QLabel()
        f.addRow(self.view_t)
        self.dome = QComboBox()
        self.dome.addItems([f"common\\textures\\sky\\{n}" for n in sk.textures(tools.win.mod, "sky")])
        self.turn = spin(0, 0, 360, 5, 0, "°")
        self.cloud_on = QCheckBox("Ruchome chmury")
        self.cloud = QComboBox()
        self.cloud.addItems([f"common\\textures\\cloud\\{n}" for n in sk.textures(tools.win.mod, "cloud")])
        f.addRow("Tekstura nieba", self.dome)
        f.addRow("Obrót nieba", self.turn)
        f.addRow(self.cloud_on)
        f.addRow("Tekstura chmur", self.cloud)
        b.addWidget(g)

        g = QGroupBox("Woda")
        f = QFormLayout(g)
        f.addRow("Kolor wody", self._color(1, "renderer.waterColor", 1))
        f.addRow("Kolor pod wodą", self._color(1, "renderer.waterFogColor", 255))
        f.addRow("Kolor odblasku", self._color(1, "renderer.waterSpecularColor", 1))
        self.shine, self.speed = spin(2, 0, 200, 1, 0), spin(100, 0, 2000, 10, 0)
        self.sx, self.sy = spin(0, -50, 50, 0.1, 2), spin(0, -50, 50, 0.1, 2)
        f.addRow("Ostrość odblasku", self.shine)
        f.addRow("Szybkość fal", self.speed)
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("x")), h.addWidget(self.sx), h.addWidget(QLabel("z")), h.addWidget(self.sy)
        f.addRow("Prąd wody", q)
        b.addWidget(g)
        b.addStretch(1)
        a.addStretch(1)
        for w in (self.f0, self.f1, self.turn, self.shine, self.speed, self.sx, self.sy):
            w.valueChanged.connect(self._values)
        for w in (self.dome, self.cloud):
            w.setMinimumWidth(210)
            w.currentIndexChanged.connect(self._values)
        self.cloud_on.toggled.connect(self._values)
        note = QLabel("Podgląd 3D pokazuje światło, mgłę i kolor wody. Teksturę nieba, chmury i ruch wody zobaczysz w grze. "
                      "Po zmianie słońca policz lightmapy od nowa w BF2Editorze.", wordWrap=True)
        note.setStyleSheet("color:gray")
        outer.addWidget(note)
        outer.addWidget(buttons(self, "Zastosuj"))
        self.fill()

    def _color(self, which, key, scale):
        b = QPushButton(autoDefault=False)
        b.setMinimumWidth(110)
        b.clicked.connect(lambda: self._pick(which, key, scale))
        self.colors.append((b, which, key, scale))
        return b

    def _rgb(self, which, key, scale):
        v = (sk.nums(self.k.t[which], key, (0, 0, 0)) + (0, 0, 0))[:3]
        return tuple(int(max(0, min(255, round(q * 255 / scale)))) for q in v)

    def _pick(self, which, key, scale):
        c = QColorDialog.getColor(QColor(*self._rgb(which, key, scale)), self)
        if c.isValid():
            self.set_color(which, key, scale, (c.red(), c.green(), c.blue()))

    def set_color(self, which, key, scale, rgb):
        old = sk.nums(self.k.t[which], key)
        v = tuple(round(q * scale / 255, 4 if scale == 1 else 1) for q in rgb) + tuple(old[3:])
        self._store(which, sk.put(self.k.t[which], key, v))
        self.fill()

    def _store(self, which, text):
        t = list(self.k.t)
        t[which] = text
        self.k.t = tuple(t)
        self.k.show_env()

    def fill(self):
        self.busy = True
        s, w = self.k.t
        for b, which, key, scale in self.colors:
            r = self._rgb(which, key, scale)
            b.setText("{}, {}, {}".format(*r))
            b.setStyleSheet("background: rgb(%d,%d,%d); color: %s" % (*r, "black" if sum(r) > 380 else "white"))
        a, h = sk.sun_angles(s)
        self.az.setValue(int(round(a)) % 360), self.hi.setValue(int(round(h)))
        self._sun_text()
        f = sk.nums(s, "Renderer.fogStartEndAndBase", (100, 750, 0, 1))
        self.f0.setValue(f[0]), self.f1.setValue(f[1])
        v = self.k.win.ext[1].setup.view
        self.view_t.setText(f"Zasięg widzenia mapy: {v} m. Mgła powinna kończyć się najdalej tam." if v else "")
        for c, key in ((self.dome, "Skydome.skyTexture"), (self.cloud, "Skydome.cloudTexture")):
            n = (sk.get(s, key) or "").lower().replace("/", "\\").removesuffix(".dds")
            if c.findText(n) < 0:
                c.addItem(n)
            c.setCurrentIndex(c.findText(n))
        self.turn.setValue((sk.nums(s, "Skydome.domeRotation", (0,)) or (0,))[0])
        self.cloud_on.setChecked(sk.get(s, "Skydome.hasCloudLayer") == "1")
        self.shine.setValue((sk.nums(w, "renderer.waterSpecularPower", (2,)) or (2,))[0])
        self.speed.setValue((sk.nums(w, "renderer.waterAnimSpeed", (100,)) or (100,))[0])
        c = sk.nums(w, "renderer.waterScroll", (0, 0))
        self.sx.setValue(c[0]), self.sy.setValue(c[1])
        self.busy = False

    def _sun_text(self):
        a = self.az.value()
        self.az_t.setText(f"{a}° " + ("północ", "płn.-wsch.", "wschód", "płd.-wsch.", "południe", "płd.-zach.", "zachód", "płn.-zach.")[
            int((a + 22.5) // 45) % 8])
        self.hi_t.setText(f"{self.hi.value()}° nad ziemią")

    def _sun(self, *_):
        self._sun_text()
        if not self.busy:
            self._store(0, sk.set_sun(self.k.t[0], self.az.value(), self.hi.value()))

    def _values(self, *_):
        if self.busy:
            return
        s, w = self.k.t

        def upd(t, key, v, now):
            return t if v == now else sk.put(t, key, v)
        f = sk.nums(s, "Renderer.fogStartEndAndBase", (100, 750, 0, 1))
        s = upd(s, "Renderer.fogStartEndAndBase", (self.f0.value(), self.f1.value(), *f[2:]), f)
        s = upd(s, "Skydome.domeRotation", self.turn.value(), (sk.nums(s, "Skydome.domeRotation", (0,)) or (0,))[0])
        s = upd(s, "Skydome.hasCloudLayer", int(self.cloud_on.isChecked()), int(sk.get(s, "Skydome.hasCloudLayer") == "1"))
        for c, key in ((self.dome, "Skydome.skyTexture"), (self.cloud, "Skydome.cloudTexture")):
            s = upd(s, key, c.currentText(), (sk.get(s, key) or "").lower().replace("/", "\\").removesuffix(".dds"))
        w = upd(w, "renderer.waterSpecularPower", self.shine.value(), (sk.nums(w, "renderer.waterSpecularPower", (2,)) or (2,))[0])
        w = upd(w, "renderer.waterAnimSpeed", self.speed.value(), (sk.nums(w, "renderer.waterAnimSpeed", (100,)) or (100,))[0])
        w = upd(w, "renderer.waterScroll", (self.sx.value(), self.sy.value()), sk.nums(w, "renderer.waterScroll", (0, 0)))
        self._store(0, s), self._store(1, w)

    def copy(self):
        d = self.maps.currentData()
        if d:
            n = self.k.lv.name
            for i, name in enumerate(("Sky.con", "Water.con")):
                if (d / name).exists():
                    self._store(i, sk.adopt(self.k.t[i], (d / name).read_bytes().decode("latin-1"), n))
            self.fill()
