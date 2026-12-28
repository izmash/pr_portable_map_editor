"""Okno nieba, słońca, mgły i wody z podglądem na żywo."""
from __future__ import annotations

import threading
from dataclasses import replace

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
    QWidget)

from . import sky as sk
from . import gameplay as gp
from .ext import Ext
from .ui_roads import PictureBox
from .ui_shell import Tip, amber, beside

LIGHT = [("terrain.sunColor", "Sun on terrain"), ("terrain.GIColor", "Shade on terrain"),
         ("Lightmanager.staticSunColor", "Sun on buildings"), ("Lightmanager.staticSkyColor", "Shade on buildings"),
         ("Lightmanager.sunColor", "Sun on soldiers and vehicles"), ("Lightmanager.ambientcolor", "Shade on soldiers and vehicles"),
         ("Lightmanager.treeSunColor", "Sun on trees"), ("Lightmanager.treeAmbientColor", "Shade on trees"), ("Lightmanager.singlePointColor", "Baked lamps on objects")]


class SkyThumbs:
    """Pictures of sky or cloud textures. The key is the name of the texture as Sky.con has it."""

    def __init__(self, mod, level, cloud: bool):
        self.mod, self.level, self.cloud, self.done = mod, level, cloud, {}
        self.small, self.big = (96, 28), ((420, 210) if cloud else (480, 135))

    def get(self, key, size):
        if not key:
            return None
        if (key, size) not in self.done:
            f, px = sk.texture(self.mod, self.level, key), None
            try:
                a = sk.picture(f, size, self.cloud) if f else None
            except (OSError, ValueError):
                a = None
            if a is not None:
                px = QPixmap.fromImage(QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888).copy())
            self.done[key, size] = px
        return self.done[key, size]


class SkyTools(Ext):
    PART = "sky"
    KEY = "sky"

    def __init__(self, win):
        self.t = self.saved = ("", "", "")
        self.on, self.dlg = False, None
        super().__init__(win)
        self.plain = dict(win.view.env)

    def show_env(self, on=None):
        self.on = self.on if on is None else on
        if self.lv:
            self.win.set_suffix(self.look[1])
            self.view.env = {**sk.env(*self.t[:2]), "dome": sk.dome(self.t[0], self.win.mod, self.lv.path)} if self.on and self.t[0] else dict(self.plain)
            if self.t[1]:                                       # water looks as on the map even when its sky and light are not shown
                self.view.env.update({k: v for k, v in sk.env("", self.t[1]).items() if k.startswith(("water", "shine", "wave"))})
            self.view.wind, self.view.water_clear = sk.wind(self.t[2]), self.win.cfg.get("bake", {}).get("clear", 3.0)
            self.view.update()

    def set_level(self, lv, new):
        from .newlevel import _SKY, _WATER
        r = lambda n, d: (lv.path / n).read_bytes().decode("latin-1") if not new and (lv.path / n).exists() else d
        self.t = self.saved = r("Sky.con", _SKY), r("Water.con", _WATER), r("tmp.con", "rem Extra settings of this map, run by Init.con\r\n")
        self.show_env()

    # The view distance and the texture suffix stand in Init.con next to the factions, so the gameplay tools keep them
    @property
    def look(self) -> tuple[int, str]:
        s = self.win.ext[1].setup
        return s.view, s.suffix

    @look.setter
    def look(self, v: tuple[int, str]):
        g = self.win.ext[1]
        g.setup = replace(g.setup, view=int(v[0]), suffix=v[1])

    @property
    def dirty(self):
        s = self.win.ext[1].setup0
        return self.t != self.saved or self.look != (s.view, s.suffix)

    def state(self):
        return self.t, self.look

    def restore(self, s):
        self.t, self.look = s
        self.show_env()

    def save(self, bk):
        out, p = "", self.lv.path
        for n, a, b in zip(("Sky.con", "Water.con", "tmp.con"), self.t, self.saved):
            if a != b:
                bk.keep(p / n).write_bytes(a.replace("\r\n", "\n").replace("\n", "\r\n").encode("latin-1", "replace"))
                out = " Saved sky, water and wind."
        g = self.win.ext[1]
        if self.look != (g.setup0.view, g.setup0.suffix):
            f, new = p / "Init.con", replace(g.setup0, view=self.look[0], suffix=self.look[1])
            t = f.read_bytes().decode("latin-1")
            bk.keep(f).write_bytes(gp.write_setup(t, new).encode("latin-1"))
            g.setup0 = new
            out += f" View distance {new.view} m, texture suffix: {new.suffix or 'none'}."
        if self.t[2] != self.saved[2] and (p / "Init.con").exists():
            t = (p / "Init.con").read_bytes().decode("latin-1")
            if sk.hook_tmp(t) != t:
                bk.keep(p / "Init.con").write_bytes(sk.hook_tmp(t).encode("latin-1"))
        self.saved = self.t
        return out

    def open(self):
        if not self.lv:
            self.say("First open or create a map")
            return
        before, was = self.state(), self.on
        self.a_on.setChecked(True)
        d = self.dlg = SkyDialog(self)

        self.view.sun_mark = True

        def done(ok):
            self.dlg, self.view.sun_mark = None, False
            d.watch.stop()
            if not ok:
                self.t, self.look = before
            elif self.state() != before:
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
            return [Problem("Sky and fog", "the fog ends at {0:.0f} m but the view at {1} m, so the terrain will be cut off".format(end[1], view), 0, 0)]
        return []


class SkyDialog(QDialog):
    counted = Signal(object)

    def __init__(self, tools: SkyTools):
        from .app import buttons, spin
        super().__init__(tools.win)
        self.k, self.busy = tools, False
        self.setWindowTitle("Sky, sun, fog and water")
        outer = QVBoxLayout(self)
        row = QHBoxLayout()
        outer.addLayout(row)
        self.maps = QComboBox()
        self.maps.setMaxVisibleItems(25)
        for d in sorted((tools.win.mod / "levels").glob("*/Sky.con")):
            self.maps.addItem(d.parent.name.replace("_", " "), d.parent)
        row.addWidget(QLabel("Take everything from map"))
        row.addWidget(self.maps, 1)
        row.addWidget(QPushButton("Load", clicked=self.copy, autoDefault=False))
        cols = QHBoxLayout()
        outer.addLayout(cols)
        a, b = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(a), cols.addLayout(b)

        g = QGroupBox("Sun and light")
        f = QFormLayout(g)
        self.az, self.hi = QSlider(Qt.Horizontal, minimum=0, maximum=359), QSlider(Qt.Horizontal, minimum=3, maximum=90)
        self.az_t, self.hi_t = QLabel(), QLabel()
        for s, l, n in ((self.az, self.az_t, "Direction"), (self.hi, self.hi_t, "Height")):
            s.setMinimumWidth(170)
            l.setMinimumWidth(90)
            q = QWidget()
            h = QHBoxLayout(q)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(s), h.addWidget(l)
            f.addRow(n, q)
            s.valueChanged.connect(self._sun)
        self.look = QLabel()
        f.addRow("Looking at", self.look)
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QPushButton("Sun where I look", clicked=self.sun_here, autoDefault=False,
                                toolTip=("Puts the sun at the cross in the middle of the 3D view. The right mouse button turns "
                                         "the view.")))
        h.addWidget(QPushButton("Show the sun", clicked=self.show_sun, autoDefault=False, toolTip="Turns the view towards the sun"))
        f.addRow(q)
        self.watch = QTimer(self, interval=100, timeout=self._looking)
        self.watch.start()
        self.colors = []
        for key, name in LIGHT:
            f.addRow(name, self._color(0, key, 1))
        a.addWidget(g)

        g = QGroupBox("Textures of objects, vehicles and roads")
        f = QFormLayout(g)
        self.sfx = QComboBox(editable=True, insertPolicy=QComboBox.NoInsert)
        self.sfx.lineEdit().setPlaceholderText("none")
        self.sfx.setToolTip("customTextureSuffix in Init.con. With “woodland” the game takes house_c_woodland.dds instead of house_c.dds, "
                            "but only where the mod has such a file.")
        f.addRow("Texture suffix", self.sfx)
        self.sfx_t = QLabel(objectName="hint", wordWrap=True)
        f.addRow(self.sfx_t)
        self.counts = None
        self.counted.connect(self._counted)
        self._counted(None)
        a.addWidget(g)
        threading.Thread(target=self._count, args=(tools.win.mod,), daemon=True).start()

        g = QGroupBox("View distance, fog and sky")
        f = QFormLayout(g)
        self.far = spin(0, 100, max(5000, tools.look[0]), 25, 0, " m")
        self.far.setToolTip("GameLogic.MaximumLevelViewDistance in Init.con: nothing further away is drawn. A mode with its own file, "
                            "e.g. Init_night.con, can have another one.")
        f.addRow("View distance", self.far)
        f.addRow("Fog colour", self._color(0, "Renderer.fogColor", 255))
        self.f0, self.f1 = spin(0, 0, 5000, 10, 0, " m"), spin(0, 1, 9000, 25, 0, " m")
        f.addRow("Fog starts at", self.f0)
        f.addRow("Nothing visible from", self.f1)
        self.view_t = QLabel(wordWrap=True)
        f.addRow(self.view_t)
        self.dome, self.cloud = PictureBox(), PictureBox()
        for c, sub in ((self.dome, "sky"), (self.cloud, "cloud")):
            c.setIconSize(QSize(64, 19))
            for n in sk.textures(tools.win.mod, sub):
                c.addItem(n, f"common\\textures\\{sub}\\{n}")
            c.set_thumbs(SkyThumbs(tools.win.mod, tools.lv.path, sub == "cloud"))
        self.turn = spin(0, 0, 360, 5, 0, "°")
        self.cloud_on = QCheckBox("Moving clouds")
        f.addRow("Sky texture", self.dome)
        f.addRow("Sky rotation", self.turn)
        f.addRow(self.cloud_on)
        f.addRow("Cloud texture", self.cloud)
        b.addWidget(g)

        g = QGroupBox("Water")
        f = QFormLayout(g)
        f.addRow("Water colour", self._color(1, "renderer.waterColor", 1))
        f.addRow("Underwater colour", self._color(1, "renderer.waterFogColor", 255))
        f.addRow("Reflection colour", self._color(1, "renderer.waterSpecularColor", 1))
        self.shine, self.speed = spin(2, 0, 200, 1, 0), spin(100, 0, 2000, 10, 0)
        self.sx, self.sy = spin(0, -50, 50, 0.1, 2), spin(0, -50, 50, 0.1, 2)
        f.addRow("Reflection sharpness", self.shine)
        f.addRow("Wave speed", self.speed)
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("x")), h.addWidget(self.sx), h.addWidget(QLabel("z")), h.addWidget(self.sy)
        f.addRow("Water current", q)
        b.addWidget(g)

        g = self.wind_box = QGroupBox("Wind set on this map", checkable=True, checked=False)
        g.setToolTip("windManager in tmp.con. Few PR maps set it, e.g. Omaha Beach (3) and Stalingrad (8).")
        f = QFormLayout(g)
        self.wind_v, self.wind_a = spin(1, 0, 50, 0.25, 2), QSlider(Qt.Horizontal, minimum=0, maximum=359)
        self.wind_t = QLabel()
        self.wind_t.setMinimumWidth(90)
        q = QWidget()
        h = QHBoxLayout(q)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.wind_a), h.addWidget(self.wind_t)
        f.addRow("Strength", self.wind_v)
        f.addRow("Blows towards", q)
        b.addWidget(g)
        b.addStretch(1)
        g.toggled.connect(self._wind), self.wind_v.valueChanged.connect(self._wind), self.wind_a.valueChanged.connect(self._wind)
        a.addStretch(1)
        self.far.valueChanged.connect(self._look), self.sfx.currentTextChanged.connect(self._look)
        for w in (self.f0, self.f1, self.turn, self.shine, self.speed, self.sx, self.sy):
            w.valueChanged.connect(self._values)
        for w in (self.dome, self.cloud):
            w.setMinimumWidth(210)
            w.currentIndexChanged.connect(self._values)
        self.cloud_on.toggled.connect(self._values)
        note = Tip(("The yellow circle in the 3D view is the sun. It should cover the sun painted on the sky. Clouds do not "
                       "move in the preview and moving water shows only in the game. After changing the sun, compute the "
                       "lightmaps again (Finish > Bake shadows). It is not known yet what the wind moves in the game: certainly not the grass."))
        outer.addWidget(beside(QLabel("About the preview"), note))
        outer.addWidget(buttons(self, "Apply"))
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
        s, w, more = self.k.t
        v = sk.wind(more)
        self.wind_box.setChecked(v is not None)
        self.wind_v.setValue(v[0] if v else 1), self.wind_a.setValue(int(round(v[1] if v else 90)) % 360)
        self.wind_t.setText(self._side(self.wind_a.value()))
        for b, which, key, scale in self.colors:
            r = self._rgb(which, key, scale)
            b.setText("{}, {}, {}".format(*r))
            b.setStyleSheet("background: rgb(%d,%d,%d); color: %s" % (*r, "black" if sum(r) > 380 else "white"))
        a, h = sk.sun_angles(s)
        self.az.setValue(int(round(a)) % 360), self.hi.setValue(int(round(h)))
        self._sun_text()
        f = sk.nums(s, "Renderer.fogStartEndAndBase", (100, 750, 0, 1))
        self.f0.setValue(f[0]), self.f1.setValue(f[1])
        v, x = self.k.look
        self.far.setValue(v or 700)
        self.sfx.setCurrentText(x)
        self._look_text()
        for c, key in ((self.dome, "Skydome.skyTexture"), (self.cloud, "Skydome.cloudTexture")):
            n = (sk.get(s, key) or "").lower().replace("/", "\\").removesuffix(".dds")
            if c.findData(n) < 0:
                c.addItem(n, n)
            c.setCurrentIndex(c.findData(n))
        self.turn.setValue((sk.nums(s, "Skydome.domeRotation", (0,)) or (0,))[0])
        self.cloud_on.setChecked(sk.get(s, "Skydome.hasCloudLayer") == "1")
        self.shine.setValue((sk.nums(w, "renderer.waterSpecularPower", (2,)) or (2,))[0])
        self.speed.setValue((sk.nums(w, "renderer.waterAnimSpeed", (100,)) or (100,))[0])
        c = sk.nums(w, "renderer.waterScroll", (0, 0))
        self.sx.setValue(c[0]), self.sy.setValue(c[1])
        self.busy = False

    @staticmethod
    def _side(a) -> str:
        return f"{a:.0f}° " + ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")[
            int((a + 22.5) // 45) % 8]

    def _looking(self):
        a, h = self.k.view.facing()
        self.look.setText("{0}, {1:.0f}° above the horizon".format(self._side(a), h) if h >= 0 else "{0}, below the horizon".format(self._side(a)))

    def sun_here(self):
        a, h = self.k.view.facing()
        if h < 3:
            self.k.say("Look higher: the sun must be at least 3° above the horizon")
            return
        self._store(0, sk.set_sun(self.k.t[0], a, h))
        self.fill()

    def show_sun(self):
        self.k.view.face(*sk.sun_angles(self.k.t[0]))

    def _sun_text(self):
        self.az_t.setText(self._side(self.az.value()))
        self.hi_t.setText("{0}° above ground".format(self.hi.value()))

    def _sun(self, *_):
        self._sun_text()
        if not self.busy:
            self._store(0, sk.set_sun(self.k.t[0], self.az.value(), self.hi.value()))

    def _wind(self, *_):
        self.wind_t.setText(self._side(self.wind_a.value()))
        if not self.busy:
            self._store(2, sk.set_wind(self.k.t[2], (self.wind_v.value(), self.wind_a.value()) if self.wind_box.isChecked() else None))

    def _values(self, *_):
        if self.busy:
            return
        s, w = self.k.t[:2]

        def upd(t, key, v, now):
            return t if v == now else sk.put(t, key, v)
        f = sk.nums(s, "Renderer.fogStartEndAndBase", (100, 750, 0, 1))
        s = upd(s, "Renderer.fogStartEndAndBase", (self.f0.value(), self.f1.value(), *f[2:]), f)
        s = upd(s, "Skydome.domeRotation", self.turn.value(), (sk.nums(s, "Skydome.domeRotation", (0,)) or (0,))[0])
        s = upd(s, "Skydome.hasCloudLayer", int(self.cloud_on.isChecked()), int(sk.get(s, "Skydome.hasCloudLayer") == "1"))
        for c, key in ((self.dome, "Skydome.skyTexture"), (self.cloud, "Skydome.cloudTexture")):
            s = upd(s, key, c.currentData(), (sk.get(s, key) or "").lower().replace("/", "\\").removesuffix(".dds"))
        w = upd(w, "renderer.waterSpecularPower", self.shine.value(), (sk.nums(w, "renderer.waterSpecularPower", (2,)) or (2,))[0])
        w = upd(w, "renderer.waterAnimSpeed", self.speed.value(), (sk.nums(w, "renderer.waterAnimSpeed", (100,)) or (100,))[0])
        w = upd(w, "renderer.waterScroll", (self.sx.value(), self.sy.value()), sk.nums(w, "renderer.waterScroll", (0, 0)))
        self._store(0, s), self._store(1, w)
        self._look_text()

    def _look(self, *_):
        if not self.busy:
            x = "".join(c for c in self.sfx.currentText().split(" ")[0] if c.isalnum() or c == "_")
            v = int(self.far.value())
            old = self.k.look
            self.k.look = v if old[0] or v != 700 else 0, old[1] if x.lower() == old[1].lower() else x
            self.k.show_env()
            self._look_text()

    def _look_text(self):
        far, x = int(self.far.value()), self.k.look[1].lower()
        late = self.f1.value() > far * 1.05
        self.view_t.setText(f"The fog ends {self.f1.value() - far:.0f} m behind the view distance, so you will see where the terrain ends." if late
                            else "The fog hides the end of the view.")
        self.view_t.setStyleSheet(f"color: {amber()}" if late else "")
        n = None if self.counts is None else self.counts.get(x, 0)
        self.sfx_t.setText("Every texture as it is." if not x else f"Textures with “_{x}” at the end, where there are any." if n is None else
                           f"{n} textures of the mod have a version with “_{x}”." if n else f"No texture of the mod has a version with “_{x}”.")

    def _count(self, mod):
        try:
            n = sk.suffixes(mod)
            self.counted.emit(n)
        except (OSError, RuntimeError):                     # the window may be closed by now
            pass

    def _counted(self, counts):
        self.counts, was, self.busy = counts, self.busy, True
        self.sfx.clear()
        for n in ["", *(counts or ("woodland", "snow"))]:
            self.sfx.addItem(n)
        self.sfx.setCurrentText(self.k.look[1])
        self.busy = was
        if counts is not None:
            self._look_text()

    def copy(self):
        d = self.maps.currentData()
        if d:
            n = self.k.lv.name
            for i, name in enumerate(("Sky.con", "Water.con")):
                if (d / name).exists():
                    self._store(i, sk.adopt(self.k.t[i], (d / name).read_bytes().decode("latin-1"), n))
            f = d / "tmp.con"
            self._store(2, sk.set_wind(self.k.t[2], sk.wind(f.read_bytes().decode("latin-1")) if f.exists() else None))
            f = d / "Init.con"                              # the fog of that map fits its view distance. The suffix stays
            v = gp.read_setup(f.read_bytes().decode("latin-1")).view if f.exists() else 0
            self.k.look = v or self.k.look[0], self.k.look[1]
            self.far.setMaximum(max(self.far.maximum(), v))
            self.fill()
