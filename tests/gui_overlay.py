"""Colours of the detail layers and both themes in the window. Usage: gui_overlay.py <copy of a map> <folder for screenshots>"""
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, junctions

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS = out / "kopie", out / "settings.json"
q = QApplication([])
q.setStyle("Fusion")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
QMessageBox.critical = staticmethod(lambda *a, **k: print("BŁĄD:", a[1:]))
QMessageBox.warning = staticmethod(lambda *a, **k: asked.append(a[2]))
QMessageBox.information = staticmethod(lambda *a, **k: asked.append(a[2]))
con = lvl / "Junctions.con"
con.write_bytes(con.read_bytes().replace(b"shape %d " % junctions.VERSION, b"shape 2 "))        # as saved by version 2.4
w = A.MainWindow()
w.show()


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.004)


def shot(n):
    spin(0.15)
    w.grab().save(str(out / f"{n}.png"))


def picture():
    spin(0.3)
    i = w.view.grabFramebuffer().convertToFormat(QImage.Format_RGB888)
    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())[:, :i.width() * 3].reshape(i.height(), i.width(), 3).astype(int)


hints = QApplication.styleHints()
hints.setColorScheme(Qt.ColorScheme.Light)
spin(0.3)
shot("1_start_light")
w.open_level(lvl)
t = time.time()
while w.lv is None and time.time() - t < 30:
    spin(0.05)
lv, V = w.lv, w.view
warned = [str(i) for i in lv.warnings]
print("old junctions noticed:", any("junctions" in i for i in warned))
V.eye, V.yaw, V.pitch = np.array([300.0, 160.0, -560.0]), -20.0, -38.0
for a in (w.a_trees, w.a_grass):
    a.setChecked(False)
w._select_tool("layer")
spin(1)
print("off at the start:", not w.a_overlay.isChecked(), V.layer_tint == 0)
t = time.time()
while V.loading and time.time() - t < 30:                       # buildings that appear later would spoil the comparison
    spin(0.2)
spin(1)
p0 = picture()
shot("2_light_off")
QTest.keyClick(w, Qt.Key_F3, Qt.ShiftModifier)
w.overlay_strength.setValue(50)
p1 = picture()
shot("3_light_50")
w.overlay_strength.setValue(100)
p2 = picture()
shot("4_light_100")
d1, d2 = np.abs(p1 - p0).mean(), np.abs(p2 - p0).mean()
print("change of the picture at 50 and 100%:", round(d1, 1), round(d2, 1), d2 > d1 * 1.5 > 3)
old = V.layer_colors.copy()
a = old.copy()
a[1] = 255, 255, 255
V.set_layer_colors(a)
print("own colour shows:", np.abs(picture() - p2).mean() > 5)
V.set_layer_colors(old)
top = V.from_above(1024)
w._select_tool("raise")
shot("5_other_tool")
view = V.eye.copy(), V.yaw, V.pitch
V.eye, V.yaw, V.pitch = np.array([lv.half - 300.0, 300.0, 0.0]), 90.0, -20.0
p = picture()
g = (p[..., 1] > p[..., 0] * 1.4) & (p[..., 1] > p[..., 2] * 1.4)
print("the surroundings are coloured too:", round(float(g[g.shape[0] // 3:g.shape[0] // 2].mean()), 2))
shot("5b_around")
V.eye, V.yaw, V.pitch = view
w._select_tool("layer")
w.a_overlay.setChecked(False)
p3 = picture()
print("off again:", V.layer_tint == 0, p3.shape == p0.shape, "ground the same:", np.median(np.abs(p3 - p0)) == 0)       # buildings may still be loading
Image.fromarray(np.concatenate([p0, p3, np.clip(np.abs(p3 - p0) * 4, 0, 255)], 1).astype(np.uint8)).save(out / "7_before_after.png")
t = time.time()
while (top is None or V.from_above(1024) is None) and time.time() - t < 15:
    spin(0.2)
    top = V.from_above(1024)
plain = V.from_above(1024)
w.a_overlay.setChecked(True)
print("minimap without the colours:", np.abs(V.from_above(1024).astype(int) - plain).mean() < 1.5, V.layer_tint)
print("nothing to save because of it:", not w.lv.modified or sorted(lv.dirty))
hints.setColorScheme(Qt.ColorScheme.Dark)
spin(0.5)
w._select_tool("layer")
shot("6_dark")
js, bad = junctions.find(w.roads, w.templates, 6.0)
print("junctions:", len(w.junctions), "found from scratch:", len(js), "too tight:", bad)
before = {f.name: f.stat().st_size for f in (lvl / "Roads").glob("junction_*")}
print("save:", w.save(), "|", w.statusBar().currentMessage(), "| shape", re.search(rb"shape (\d+)", con.read_bytes())[1].decode(), "| meshes", len(before), len(list((lvl / "Roads").glob("junction_*"))),
      "smaller:", sum((lvl / "Roads" / n).exists() and (lvl / "Roads" / n).stat().st_size < s for n, s in before.items()), "| to save again:", w.dirty)
print("OK")
w._confirm_leave = lambda: True; w.close()
