"""Brush shapes in the window: adding files, imprints, rotation, all brush tools. Usage: gui_brush.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, ui_brush, ui_objects
from test_brushes import new_abr

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS, ui_brush.BRUSHES = out / "backups", out / "s.json", out / "groups", out / "brushes"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), sys.exit(3)))
told = []; QMessageBox.warning = staticmethod(lambda *a, **k: told.append(a[2]))
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O, B = w.view, w.ext[0], w.shape
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None and len(O.objs)); lv = w.lv
def look(x, z, h):
    V.yaw, V.pitch = 0.0, -89.0; V.eye = np.array([x, float(lv.height_at(x, z)) + h, z]); V.update(); spin(.1)
def at(x, z):
    S, ok = V.screen(np.array([[x, float(lv.height_at(x, z)), z]])); return QPoint(*np.rint(S[0]).astype(int).tolist())
def stroke(P, mod=Qt.NoModifier, shot=None):
    P = [at(*p) for p in P]; QTest.mouseMove(V, P[0]); spin(.05); QTest.mousePress(V, Qt.LeftButton, mod, P[0]); spin(.04)
    for a, b in zip(P, P[1:]):
        for k in range(1, 9): QTest.mouseMove(V, a + (b - a) * k / 8); spin(.03)
    if shot: w.grab().save(str(out / shot))
    QTest.mouseRelease(V, Qt.LeftButton, mod, P[-1]); spin(.05)
X, Z = min(((x, z) for x in range(-600, 601, 50) for z in range(-600, 601, 50)), key=lambda p: np.ptp(lv.height_at(p[0] + np.arange(-60, 61, 20.0), np.full(7, p[1] + 0.0))) + 60 * (np.hypot(O.pose[:, 0] - p[0], O.pose[:, 2] - p[1]).min() < 60))
V.objects_on = V.trees_on = False; look(X, Z, 190)

# adding files
(out / "in").mkdir(exist_ok=True); (out / "in" / "set.abr").write_bytes(new_abr(2, False)); (out / "in" / "bad.abr").write_bytes(b"\0\6\0\2nothing")
a = np.zeros((90, 60, 4), np.uint8); a[..., 3][5:85, 5:55] = 255; Image.fromarray(a).save(out / "in" / "plate.png")
w._select_tool("raise"); assert B.isVisible() and B.pick.count() == 7 and B.shape() is None and w.hard.isVisible()
assert B.add([str(out / "in" / n) for n in ("set.abr", "bad.abr")]) == 1 and len(told) == 1 and B.shape().name == "Corner" and B.gap.value() == 40; assert not w.hard.isVisible() and B.gap.isVisible()
assert B.add([str(out / "in" / "plate.png")]) == 1 and B.shape().name == "plate" and B.pick.count() == 9; B.add([str(out / "in" / "plate.png")]); assert B.pick.count() == 9
QTest.mouseMove(V, at(X, Z)); spin(.2); w.grab().save(str(out / "b1.png"))

# one click: one imprint, holding still adds nothing
w.radius.setValue(20); w.strength.setValue(50); h0 = lv.height.copy(); P = at(X, Z); QTest.mouseMove(V, P); QTest.mousePress(V, Qt.LeftButton, Qt.NoModifier, P); spin(.1); h1 = lv.height.copy(); spin(.4); assert (lv.height == h1).all(); QTest.mouseRelease(V, Qt.LeftButton, Qt.NoModifier, P); spin(.05)
d = h1 - h0; r, c = np.nonzero(d > d.max() / 2); print("imprint", round(float(d.max()), 2), "m,", np.ptp(c) * lv.scale, "x", np.ptp(r) * lv.scale, "m"); assert np.ptp(r) > np.ptp(c) * 1.3 and d.max() > .5
w._undo(True); assert (lv.height == h0).all()
B.deg.setValue(90); stroke([(X + 12, Z)]); d = lv.height - h0; r, c = np.nonzero(d > d.max() / 2); assert np.ptp(c) > np.ptp(r) * 1.3; w._undo(True)
B.deg.setValue(0); B.gap.setValue(150); stroke([(X - 60, Z), (X + 60, Z)], shot="b2.png"); d = lv.height - h0; line = d[int(round((Z + lv.half) / lv.scale))] > d.max() / 2; n = int((np.diff(line.astype(int)) == 1).sum()); print("separate imprints", n); assert n == 3; w._undo(True)

# without imprints it works all the time; along the stroke; every tool; undo
B.stamp.setChecked(False); assert not B.gap.isVisible(); P = at(X, Z); QTest.mouseMove(V, P); QTest.mousePress(V, Qt.LeftButton, Qt.NoModifier, P); spin(.1); h1 = lv.height.copy(); spin(.2); assert lv.height.max() > h1.max() or (lv.height - h1).max() > .1; QTest.mouseRelease(V, Qt.LeftButton, Qt.NoModifier, P); w._undo(True); assert (lv.height == h0).all()
B.stamp.setChecked(True); B.turning.setCurrentIndex(2); B.gap.setValue(30); stroke([(X, Z), (X + 50, Z)]); print("along", round(B.angle)); assert abs(B.angle - 90) < 4; w._undo(True)
B.pick.setCurrentIndex(next(i for i in range(B.pick.count()) if B.pick.itemText(i) == "Blotches")); B.turning.setCurrentIndex(1); w.strength.setValue(100)
from bf2map import growth
for t, name in (("layer", "weights"), ("color", "color"), ("noise", "height"), ("smooth", "height"), ("flatten", "height"), ("over", "over"), ("under", "under")):
    w._select_tool(t); spin(.05)
    if t == "layer": w.layer_list.setCurrentRow(int(lv.weights[w._px(X, Z)].argmin())); w.paint_what.setCurrentIndex(1)
    if t == "under": m = lv.under; m[:] = 0
    if t == "color": w._set_tint((255, 0, 0))
    old = getattr(lv, name).copy(); stroke([(X - 50, Z - 20), (X + 50, Z + 25)], shot=f"b_{t}.png"); ch = (getattr(lv, name) != old).sum(); print(t, "changed", ch); assert ch > 20; w._undo(True); assert (getattr(lv, name) == old).all()
w._select_tool("cut"); assert V.brush_tip is None; w._select_tool("poly"); w._select_tool("layer"); assert B.shape().name == "Blotches"
w._select_tool("raise"); t = time.time(); w.radius.setValue(300); B.gap.setValue(10); stroke([(X - 60, Z), (X + 60, Z)]); print("a wide stroke", round(time.time() - t, 2), "s"); w._undo(True)
B.pick.setCurrentIndex(0); assert w.hard.isVisible() and V.brush_tip is None; spin(.1); B.pick.setCurrentIndex(3)
print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close(); import json; assert json.loads(A.SETTINGS.read_text("utf-8"))["brush"]["shape"]
