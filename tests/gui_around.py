"""The surroundings and vehicles in the window, with real mouse events. Usage: gui_around.py <copy of a map> <folder for screenshots>"""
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
H = lv.half
V.eye, V.yaw, V.pitch = np.array([H - 500.0, 420.0, -100.0]), 90.0, -22.0
spin(1.5)
shot("1_edge")
h0, s0, c0, p0 = lv.height.copy(), around.heights(lv).copy(), lv.sec_color.copy(), lv.sec_low.copy()
w._select_tool("raise")
print("far brush:", V.far, w.far_on.isVisible(), "| pick outside:", V.pick(at(H + 300, 0)) is not None)
w.radius.setValue(120)
w.strength.setValue(70)
pull([(H, -50), (H + 60, 0), (H, 50)])
s1 = around.heights(lv)
k = (s1.shape[0] - 1) // 3
e = np.arange(k + 1) * around.step(lv) - H
near = np.abs(e) < 150
gap = np.abs(s1[k:2 * k + 1, 2 * k] - lv.height_at(np.full(k + 1, H), e))[near].max()
print("raised inside:", round(float((lv.height - h0).max()), 1), "outside:", round(float((s1 - s0).max()), 1), "gap at the edge:", round(float(gap), 3), "|", w.pos.text())
shot("2_raised")
w._select_tool("layer")
rock = [l.low_detail for l in lv.layers].index(2)
w.layer_list.setCurrentRow(rock)
w.strength.setValue(100)
w.radius.setValue(90)
pull([(H - 40, 0), (H + 40, 0), (H + 200, 60)])
print("painted outside:", int((lv.sec_low != p0).any(-1).sum()), int((lv.sec_color != c0).any(-1).sum()), "px, tiles", around.changed(lv), "|", w.pos.text())
shot("3_painted")
V.mode = 1
shot("3b_layers")
V.mode = 0
w.far_on.setChecked(False)
q1 = lv.sec_color.copy()
print("off: no pick outside:", V.pick(at(H + 300, 0)) is None, "brush stays inside:", bool((lv.sec_color == q1).all()))
w.far_on.setChecked(True)
w.slope_on.setChecked(True)
w.slope[0].setValue(18)
w.far_all.click()
print(w.statusBar().currentMessage())
V.eye, V.yaw, V.pitch = np.array([0.0, 900.0, -H * 1.2]), 0.0, -25.0
shot("4_rock_on_slopes")
n = len(w.history.undo_stack)
for _ in range(n):
    w._undo(True)
print("undo", n, bool((lv.height == h0).all() and (around.heights(lv) == s0).all() and (lv.sec_color == c0).all() and (lv.sec_low == p0).all()))
for _ in range(n):
    w._undo(False)
from bf2map.ui_around import LowDetailDialog
d = LowDetailDialog(w)
d.show()
a, b, s, _ = d.rows["flat"]
a.setCurrentIndex(a.findData(lv.layers[1].detail_name) if a.findData(lv.layers[1].detail_name) >= 0 else 5)
b.setCurrentIndex(12)
a = d.rows["slope"][0]
a.setCurrentIndex(max(a.findText("rock", Qt.MatchContains), 1))
d.size.setValue(8)
spin(0.4)
d.grab().save(str(out / "5_low_dialog.png"))
d.accept()
shot("5b_low_view")
print("low texture waits:", lv.low_changed, w.dirty, lv.far_tiling)
t0 = time.time()
print("save:", w.save(), round(time.time() - t0, 1), "s |", w.statusBar().currentMessage(), "| changed:", w.dirty)
b = level.load(lvl)
print("different after loading, the hidden middle first:", {n: [int((getattr(b, n)[r * 512:(r + 1) * 512, c * 512:(c + 1) * 512] != getattr(lv, n)[r * 512:(r + 1) * 512, c * 512:(c + 1) * 512]).sum())
                       for r, c in ((1, 1), *map(around.tile, range(8)))] for n in ("sec_color", "sec_low")}, "heights within",
      round(float(np.abs(around.heights(b) - around.heights(lv)).max()), 2), "m, step", round(b.sec_height_max / 256, 2), "| tiling", around.tiling(b), "| low file",
      (lvl / around.LOW_FILE).stat().st_size)
print("compiled:", sorted(f.name for f in (lvl / "Colormaps").glob("tx_s*.dds") if f.stat().st_mtime > t0), (lvl / "terraindata.raw").stat().st_mtime > t0)
t0 = time.perf_counter()
for i in range(60):
    V.yaw += 1
    V.repaint()
    q.processEvents()
print("frames/s:", round(60 / (time.perf_counter() - t0)))
G = w.ext[1]
w._select_tool("gp")
t = time.time()
while (G.g is None or V.loading or w.ext[0].lib is None) and time.time() - t < 25:
    spin(0.1)
spots = [i for i in G.g.items if getattr(i, "vehicles", None)] if G.g else []
print("vehicle spawners:", len(spots))
if spots:
    best = max(spots, key=lambda i: sum(np.hypot(i.pos[0] - o.pos[0], i.pos[2] - o.pos[2]) < 40 for o in spots))
    V.look_at(best.pos[0], best.pos[2], 45)
    V.pitch = -25.0
    V.eye = np.array([best.pos[0], best.pos[1] + 16, best.pos[2] - 34])
    spin(3)
    shot("6_vehicles")
w.lv.dirty.clear()
print("OK")
# an image as the colour of the surroundings, the names of the tiles, and hiding the surroundings
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog
from bf2map import ui_around
g = np.zeros((1200, 1200, 3), np.uint8)
g[..., 0], g[..., 1], g[..., 2] = np.linspace(60, 200, 1200), np.linspace(180, 90, 1200)[:, None], 60
Image.fromarray(g).save(out / "far.png")
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(out / "far.png"), ""))
was, inner = lv.sec_color.copy(), lv.color.copy()


def answer():
    d = QApplication.activeModalWidget()
    assert isinstance(d, ui_around.FarImageDialog) and d.whole.isChecked()
    d.blend.setValue(200)
    d.grab().save(str(out / "far_dialog.png"))
    d.accept()


QTimer.singleShot(400, answer)
w.import_far_image()
c = lambda x, z: lv.sec_color[around.at(lv, x * lv.world, z * lv.world)].astype(int)
assert abs(c(-1.3, 1.3) - (69, 174, 60)).max() < 12 and abs(c(1.3, -1.3) - (190, 96, 60)).max() < 12, (c(-1.3, 1.3), c(1.3, -1.3))
assert np.array_equal(lv.color, inner)
w._select_tool("raise")
V.top_view()
V.eye[1] = lv.world * 3.2
V.update()
shot("names_far")
N = {n: p for n, p, _ in V.tile_labels()}
assert {f"tx_s{i}" for i in range(8)} <= set(N), sorted(N)
x0, y0 = V.screen(np.array([[-1.5 * lv.world, 0, 1.5 * lv.world]]))[0][0]
assert np.hypot(*(N["tx_s0"][0] - (x0, y0))) < 40 and N["tx_s0"][0][0] < N["tx_s0"][1][0] and N["tx_s0"][0][1] < N["tx_s0"][1][1]
V.eye[1] = lv.world * .5
V.update()
shot("names_near")
print("names:", sorted(n for n, *_ in V.tile_labels())[:40])
assert V.far and w.a_around.isChecked()
w.a_around.trigger()
assert not V.around_on and not V.far and not any(n.startswith("tx_s") for n, *_ in V.tile_labels())
V.eye, V.yaw, V.pitch = np.array([H - 500.0, 420.0, -100.0]), 90.0, -22.0
shot("hidden")
w.a_around.trigger()
shot("shown")
assert V.around_on and V.far
w._undo(True)
assert np.array_equal(lv.sec_color, was)
print("image of the surroundings, names and hiding: fine")
w._confirm_leave = lambda: True; w.close()
