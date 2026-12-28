"""The 1 m heightmap, sculpting the surroundings with a small brush, and the field of view: gui_highres.py <map copy> <pictures>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, around, level

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS = out / "kopie", out / "settings.json"
q = QApplication([])
q.setStyle("Fusion")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
QMessageBox.critical = staticmethod(lambda *a, **k: print("BŁĄD:", a[1:]))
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


def at(x, z):
    S, ok = V.screen(np.array([[x, float(around.ground_at(lv, x, z)), z]]))
    assert ok[0], (x, z)
    return QPoint(*np.rint(S[0]).astype(int).tolist())


def pull(points, mods=Qt.NoModifier, hold=0.35):
    P = [at(*p) for p in points]
    QTest.mouseMove(V, P[0])
    QTest.mousePress(V, Qt.LeftButton, mods, P[0])
    for p in P:
        QTest.mouseMove(V, p)
        spin(hold)
    QTest.mouseRelease(V, Qt.LeftButton, mods, P[-1])


w.open_level(lvl)
t = time.time()
while w.lv is None and time.time() - t < 30:
    spin(0.05)
lv, V = w.lv, w.view
print("loaded", round(time.time() - t, 1), "s, changed:", w.dirty, "| grid outside:", around.step(lv), "m")
from bf2map import highres
from bf2map.ui_grid import CameraDialog, GridDialog
H = lv.half


def frame():
    """Milliseconds for one picture, with the graphics card finishing it."""
    V.grabFramebuffer()
    a = time.perf_counter()
    for _ in range(12):
        V.eye = V.eye + 1e-3
        V.grabFramebuffer()
    return round((time.perf_counter() - a) / 12 * 1000, 1)


V.eye, V.yaw, V.pitch = np.array([0.0, float(lv.height_at(0, 0)) + 60, 0.0]), 40.0, -12.0
spin(2)
shot("1_old")
EDGE = np.array([H - 90.0, float(around.ground_at(lv, H - 90, -200)) + 35, -200.0]), 75.0, -15.0
keep = V.eye, V.yaw, V.pitch
V.eye, V.yaw, V.pitch = EDGE
spin(1.5)
shot("1c_edge_old")
V.eye, V.yaw, V.pitch = keep
far0 = around.heights(lv).copy()
t0, old = frame(), lv.height.copy()
lv.dirty.clear()
d = GridDialog(w)
d.show(), spin(.3), d.grab().save(str(out / "1b_dialog.png"))
d.accept()
spin(2)
shot("2_fine")
print("grid", lv.n, lv.scale, lv.low_n, "| frame", t0, "->", frame(), "ms |", w.statusBar().currentMessage(), "| waiting:", w.changed())
far1, out_ = around.heights(lv), np.ones(far0.shape, bool)
out_[256:513, 256:513] = False
print("surroundings", around.side(lv), "points along a tile, one every", around.step(lv), "m")
assert around.side(lv) == 2049 and V._joined() and (far1[::8, ::8][out_] == far0[out_]).all() and (far1[2048:4097, 2048:4097] == lv.height).all()
V.eye, V.yaw, V.pitch = EDGE
spin(1.5)
shot("2b_edge_fine")
assert (lv.height[::2, ::2] == old).all() and "terrain" in w.changed()
V.eye, V.pitch = np.array([0.0, 900.0, -H * 1.1]), -30.0
spin(1)
shot("3_fine_from_afar")
print("from afar", frame(), "ms")
w.radius.setValue(3)
w.strength.setValue(60)
V.eye, V.yaw, V.pitch = np.array([H - 150.0, 330.0, -200.0]), 60.0, -35.0
spin(1)
s0 = around.heights(lv).copy()
for tool in ("raise", "flatten", "ramp"):
    w._select_tool(tool)
    b = around.heights(lv).copy()
    pull([(H + 100, 0), (H + 160, 40), (H + 220, 60)])
    moved = np.abs(around.heights(lv) - b)
    print(tool, "outside with a radius of", w.radius.value(), "m:", int((moved > .01).sum()), "points, up to", round(float(moved.max()), 2), "m; ring", V.far_least)
    assert (moved > .01).sum() > 3
w._select_tool("raise")
shot("4_outside")
for _ in range(3):
    w._undo(True)
assert np.array_equal(around.heights(lv), s0)
d = CameraDialog(w)
d.show()
d.bars[0].setValue(95)
spin(1)
shot("5_fov_95"), d.grab().save(str(out / "5b_dialog.png"))
p = V.pick(V.rect().center())
S, ok = V.screen(np.array([[p[0], float(around.ground_at(lv, *p)), p[1]]]))
print("the point under the middle of the view is drawn at", S[0].round(1), "of", V.width() / 2, V.height() / 2)
assert ok[0] and np.abs(S[0] - [V.width() / 2, V.height() / 2]).max() < 3
d.reject()
assert V.fov == 60
t = time.perf_counter()
print("saving:", w.save(), round(time.perf_counter() - t, 1), "s |", w.statusBar().currentMessage())

back = level.load(lv.path)
print("on disk", back.n, back.low_n, "legacy runs:", highres.runs_legacy(back.path), sorted(f.name for f in (back.path / "legacy").iterdir()), back.warnings, w.changed())
assert (back.n, back.low_n, back.low_sec, around.side(back)) == (2049, 1025, 257, 2049) and not w.changed()
new = level.blank(lv.path.parent / "four_km", 4097, 1, 60)
t = np.linspace(0, 60, 4097)
new.height[:] = 60 + 15 * np.sin(t)[None] * np.cos(1.3 * t)[:, None]
level.extend_secondary(new)
new.fit_height_range()
t = time.perf_counter()
w.set_level(new, True)
spin(1)
V.eye, V.yaw, V.pitch = np.array([100.0, 90.0, 0.0]), 30.0, -10.0
spin(1)
shot("6_four_km")
print("4 km opened in", round(time.perf_counter() - t - 2, 1), "s, frame", frame(), "ms")
w.radius.setValue(40)
w._select_tool("raise")
pull([(150, 150), (180, 200), (200, 260)])
shot("7_four_km_raised")
w.lv.dirty.clear()
w.new_level = False
print("OK")
w._confirm_leave = lambda: True; w.close()
