"""Window that bakes the shadows of the map: bake, look at them in the 3D view, save them into the map."""
from __future__ import annotations

import copy
import time

import numpy as np
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from . import bake, objects as ob
from . import sky as sk
from .level import Backup

QUALITY = {"Quick look": (4, 32), "Normal": (16, 96), "High": (48, 256)}      # directions of the sun and of the sky


class BakeDialog(QDialog):
    def __init__(self, win):
        from .app import spin
        super().__init__(win)
        self.win, self.O, self.S = win, win.ext[0], win.ext[2]
        self.worker = self.result = self.of = None
        self.setWindowTitle("Lightmaps (baked shadows)")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(("Counts the shadows of terrain, objects and trees for the game. First bake and look around in the 3D view: "
                              "nothing in the map changes until you save them."), wordWrap=True))
        f, c = QFormLayout(), win.cfg.get("bake", {})
        lay.addLayout(f)
        self.ground, self.objects, self.trees = QCheckBox("Terrain"), QCheckBox("Objects, packed into atlases"), QCheckBox("Trees from overgrowth throw shadows")
        for w, k in ((self.ground, "terrain"), (self.objects, "objects"), (self.trees, "trees")):
            w.setChecked(c.get(k, True) is not False)
            f.addRow(w)
        self.quality, self.size, self.shrink = QComboBox(), QComboBox(), QComboBox()
        self.quality.addItems(list(QUALITY))
        self.quality.setCurrentText(c.get("quality", "Normal"))
        self.size.addItem("Automatic, 2 pixels a metre", 0)
        for s in (512, 1024, 2048):
            self.size.addItem(f"{s} × {s} pixels", s)
        self.size.setCurrentIndex(max(self.size.findData(c.get("size", 0)), 0))
        for t, k in (("Automatic", 0), ("Full, as set in the models", 1), ("Half", 2), ("A quarter", 4)):
            self.shrink.addItem(t, k)
        self.shrink.setCurrentIndex(max(self.shrink.findData(c.get("shrink", 0)), 0))
        self.ambient, self.soft = spin(c.get("ambient", 40), 0, 95, 5, 0, " %"), spin(c.get("softness", 2), 0, 15, .5, 1, "°")
        self.ambient.setToolTip("How bright places are where no sky is seen, for example inside buildings")
        self.power, self.clear = spin(c.get("strength", 1), 1, 2, .1, 1), spin(c.get("clear", 3), .5, 20, .5, 1, " m")
        self.power.setToolTip("1 is what BF2Editor makes. Up to 2 for a very sunny map. Make a map darker with the colours of the sun instead")
        self.clear.setToolTip("Depth at which the bottom is no longer seen")
        self.soft.setToolTip("The bigger the sun, the softer the edges of shadows")
        f.addRow("Quality", self.quality)
        f.addRow("One tile of terrain", self.size)
        f.addRow("Size for objects", self.shrink)
        f.addRow("Light in closed places", self.ambient)
        f.addRow("Size of the sun", self.soft)
        f.addRow("Strength of the sun", self.power)
        f.addRow("Water is clear down to", self.clear)
        self.info = QLabel(("Lamps inside buildings are not baked. If the map has such light from BF2Editor or Blender, saving replaces it. "
                            "The old files go to the backups."), wordWrap=True, objectName="hint")
        self.info.setMinimumWidth(400)
        lay.addWidget(self.info)
        self.bar = QProgressBar(textVisible=False)
        self.bar.setRange(0, 0)
        self.bar.hide()
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        lay.addLayout(row)
        self.b_bake = QPushButton("Bake", clicked=self.bake, autoDefault=False)
        self.b_save = QPushButton("Save into the map", clicked=self.save, autoDefault=False, enabled=False)
        self.b_close = QPushButton("Close", clicked=self.close, autoDefault=False)
        for b in (self.b_bake, self.b_save, self.b_close):
            row.addWidget(b)

    def options(self) -> bake.Options:
        sun, sky = QUALITY[self.quality.currentText()]
        return bake.Options(self.ground.isChecked(), self.objects.isChecked(), self.size.currentData(), self.shrink.currentData(), ambient=self.ambient.value() / 100,
                            softness=self.soft.value(), strength=self.power.value(), clear=self.clear.value(), trees=self.trees.isChecked(),
                            sun_rays=sun if self.soft.value() else 1, sky_rays=sky)

    def bake(self):
        from .app import Worker
        if self.worker:                                 # the same button stops it
            self.worker.requestInterruption()
            self.b_bake.setEnabled(False)
            self.info.setText("Stopping…")
            return
        win, O = self.win, self.O
        o = self.options()
        if not (o.terrain or o.objects):
            self.info.setText("Choose terrain, objects or both.")
            return
        win.cfg["bake"] = {"terrain": o.terrain, "objects": o.objects, "trees": o.trees, "quality": self.quality.currentText(), "size": o.size,
                           "shrink": o.shrink, "ambient": self.ambient.value(), "softness": o.softness, "strength": o.strength, "clear": o.clear}
        win._save_cfg()
        sun = sk.env(*self.S.t[:2])["sun_dir"] if self.S.t[0] else win.view.sun()
        lv = copy.copy(win.lv)                          # the map as it is now, so that work on it may go on
        lv.height, lv.secondary, lv.over = lv.height.copy(), {k: np.array(v) for k, v in lv.secondary.items()}, lv.over.copy()
        j = bake.job(lv, sun, [ob.replace(q, where=O.layer) if q.where is None else q for q in (*O.objs, *O.away)], O.lib, copy.deepcopy(win.growth), win.mod, o)
        self.of, t0, box = win.lv, time.monotonic(), []

        def job(say):
            r = bake.start(j, say, box[0].isInterruptionRequested)
            return r, bake.shown(r), time.monotonic() - t0
        self.worker = w = Worker(job, win)
        box.append(w)
        w.progress.connect(self.info.setText)
        w.done.connect(self.done_)
        w.failed.connect(lambda m: QMessageBox.critical(self, "Baking failed", m))
        w.finished.connect(self.finished_)
        self.bar.show(), self.b_bake.setText("Stop"), self.b_save.setEnabled(False)
        self.info.setText("Starting…")
        w.start()

    def finished_(self):
        self.worker = None
        self.bar.hide(), self.b_bake.setText("Bake"), self.b_bake.setEnabled(True)
        if self.info.text().startswith(("Starting", "Reading", "Placing", "Baking: ", "Stopping")):
            self.info.setText("Stopped. The files of the map were not changed.")
        self.b_save.setEnabled(self.result is not None)

    def done_(self, r):
        if self.of is not self.win.lv:                  # another map was opened meanwhile
            self.info.setText("Another map was opened, so the result was dropped.")
            return
        self.result, lights, s = r
        self.win.view.set_lights(lights)
        self.win.show_lightmaps(True)
        n = len(self.result.atlases)
        self.info.setText(f"Done in {s:.0f} s" + (f": {len(self.result.keys)} pictures of objects in {n} atlases" if n else "") +
                          ". You see them in the 3D view now (View > Baked lightmaps). If they look right, save them into the map.")

    def save(self) -> bool:
        lv, r = self.win.lv, self.result
        if r is None or self.of is not lv:
            return False
        if not lv.path.exists():
            QMessageBox.information(self, "Lightmaps", "Save the map first, then the lightmaps.")
            return False
        from . import app

        def job(say):
            return bake.write(lv.path, Backup(app.BACKUPS, lv.path), r.files(say))

        def ok(n):
            self.result = None
            self.b_save.setEnabled(False)
            self.info.setText(f"Lightmaps saved: {n} files. Bake them again after changing buildings, terrain or the sun.")
            self.O.say("Lightmaps saved" + (". Save the map too, because it has changes the shadows already count with." if self.win.dirty else ""))
        self.win._run("Saving lightmaps…", job, ok)
        return True

    def closeEvent(self, e):
        if self.worker:
            self.worker.requestInterruption()
        super().closeEvent(e)
