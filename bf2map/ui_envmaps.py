"""Window that places and generates environment maps (reflections)."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout

from . import envmaps as en
from . import objects as ob
from . import sky as sk
from .level import Backup

WAIT = 25                                               # seconds for the models around one place


class EnvDialog(QDialog):
    def __init__(self, win):
        from .app import spin
        super().__init__(win)
        self.win, self.O, self.S = win, win.ext[0], win.ext[2]
        self.setWindowTitle("Reflections (environment maps)")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(("Windows, vehicles and water reflect the nearest environment map. Place them evenly, then generate the pictures. "
                              "You can also move them by hand: they are ordinary objects called DefaultEnvMap."), wordWrap=True))
        f = QFormLayout()
        lay.addLayout(f)
        self.gap, self.high = spin(200, 25, 2000, 25, 0, " m"), spin(5, 0.5, 200, 1, 1, " m")
        self.fresh = QCheckBox("Remove the ones already on the map first")
        f.addRow("One every", self.gap)
        f.addRow("Height above ground", self.high)
        f.addRow(self.fresh)
        self.info = QLabel(wordWrap=True, objectName="hint")
        self.info.setMinimumWidth(380)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        lay.addLayout(row)
        self.b_place = QPushButton("Place", clicked=self.place, autoDefault=False)
        self.b_make = QPushButton("Generate pictures", clicked=self.generate, autoDefault=False)
        row.addWidget(self.b_place), row.addWidget(self.b_make), row.addWidget(QPushButton("Close", clicked=self.accept, autoDefault=False))
        self.boxes = en.Boxes(self.O.objs, self.O.lib) if self.O.lib else None
        for w in (self.gap, self.high):
            w.valueChanged.connect(self.count)
        self.fresh.toggled.connect(self.count)
        self.count()

    def old(self):
        return [o for o in self.O.objs if en.is_env(o)]

    def new(self, boxes=None):
        taken = () if self.fresh.isChecked() else [o.pos for o in self.old()]
        return en.places(self.win.lv, self.gap.value(), self.high.value(), taken, boxes)

    def count(self, *_):
        lv, old = self.win.lv, self.old()
        n, k = len(self.new()), 0 if self.fresh.isChecked() else len(old)
        t = f"On the map: {len(old)}, without a picture from where they stand: {en.missing(lv, old)}.<br>To add: {n}. Together {n + k}, {(n + k) * en.BYTES / 1e6:.1f} MB."
        if n + k > en.MOST:
            t += f"<br><b>That is a lot:</b> no PR map has more than {en.MOST}. Use a bigger distance to be safe."
        self.info.setText(t)
        self.b_place.setEnabled(n > 0), self.b_make.setEnabled(bool(old))

    def place(self):
        O = self.O
        new = [ob.Obj(en.NAME, *p) for p in self.new(self.boxes)]
        before = O.state()
        O.objs, O.sel = ([o for o in O.objs if not en.is_env(o)] if self.fresh.isChecked() else list(O.objs)) + new, set()
        O.push(before)
        O.refresh()
        self.fresh.setChecked(False)
        self.count()
        O.say(f"Environment maps placed: {len(new)}. Now generate the pictures. Ctrl+Z removes them.")

    def generate(self) -> bool:
        lv, V, pts = self.win.lv, self.win.view, [o.pos for o in self.old()]
        if not lv.path.exists():
            QMessageBox.information(self, "Reflections", "Save the map first, then generate the pictures.")
            return False
        S = self.S
        light = {**sk.env(*S.t[:2]), "dome": sk.dome(S.t[0], self.win.mod, lv.path)} if S.t[0] else None
        d = QProgressDialog("Generating reflections…", "Cancel", 0, len(pts), self)
        d.setWindowModality(Qt.WindowModal)
        d.setMinimumDuration(0)
        cubes, late = [], 0
        for i, p in enumerate(pts):
            d.setValue(i)
            d.setLabelText(f"Generating reflections… {i + 1} of {len(pts)}")
            t, a = time.monotonic(), None
            while a is None and not d.wasCanceled():
                force = time.monotonic() - t > WAIT
                late += force
                a = V.surroundings(p, en.FACES, en.SIZE, light, force)
                QApplication.processEvents()
                if a is None:
                    time.sleep(.005)
            if d.wasCanceled():
                self.O.say("Generating reflections cancelled. The files of the map were not changed.")
                return False
            cubes.append(en.cube(a))
        d.setValue(len(pts))
        from . import app
        bk = Backup(app.BACKUPS, lv.path)
        try:
            en.write(lv, bk, pts, cubes)
            V.water_changed()
        except OSError as e:
            QMessageBox.critical(self, "Saving failed", str(e))
            return False
        self.count()
        t = f"Reflections generated: {len(pts)}." + (f" {late} without some of the models around, which did not load in time." if late else "")
        self.O.say(t + (" Save the map too, because the places are its objects." if self.O.dirty else ""))
        return True
