"""Fields of single plants in the window: outline, brush, rows, changing clumps, saving. Usage: gui_fields.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, fields, ui_objects

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "backups", out / "s.json", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), sys.exit(3)))
for k in ("question", "information", "warning"): setattr(QMessageBox, k, staticmethod(lambda *a, **k: (print("BOX", a[1:3]), QMessageBox.Yes)[1]))
w = A.MainWindow(); w.resize(1500, 950); w.show(); w._confirm_leave = lambda: True; V, O = w.view, w.ext[0]
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None and len(O.objs)); lv, C = w.lv, w.crop
def look(x, z, d, yaw=0.0, pitch=-35.0):
    V.yaw, V.pitch = yaw, pitch; V.eye = np.array([x, float(lv.height_at(x, z)), z]) - V._axes()[2] * d; V.update(); spin(.3)
def at(x, z):
    S, ok = V.screen(np.array([[x, float(lv.height_at(x, z)), z]])); assert ok[0]; return QPoint(*np.rint(S[0]).astype(int).tolist())
def send(kind, x, z, b=Qt.NoButton, held=Qt.NoButton, mod=Qt.NoModifier):
    p = at(x, z); QApplication.sendEvent(V, QMouseEvent(kind, QPointF(p), QPointF(V.mapToGlobal(p)), b, held, mod)); spin(.06)
def click(x, z): send(QEvent.MouseMove, x, z); send(QEvent.MouseButtonPress, x, z, Qt.LeftButton, Qt.LeftButton); send(QEvent.MouseButtonRelease, x, z, Qt.LeftButton)
def stroke(pts, mod=Qt.NoModifier):
    send(QEvent.MouseMove, *pts[0]); send(QEvent.MouseButtonPress, *pts[0], Qt.LeftButton, Qt.LeftButton, mod)
    for p in pts: send(QEvent.MouseMove, *p, Qt.NoButton, Qt.LeftButton, mod)
    send(QEvent.MouseButtonRelease, *pts[-1], Qt.LeftButton, Qt.NoButton, mod)
def shot(n): w.grab().save(str(out / f"{n}.png"))

V.objects_on, V.grid = False, False; w.a_trees.setChecked(False); w.a_sway.setChecked(False)
n0 = len(w.fields); old = [len(f.clumps) for f in w.fields]; big = max(w.fields, key=lambda f: len(f.clumps)); print("fields", n0, "clumps", sum(old), w._legacy())
B = np.concatenate([f.array()[:, :2] for f in w.fields])
X, Z = min(((x, z) for x in range(-800, 801, 40) for z in range(-800, 801, 40) if np.hypot(*(B - (x, z)).T).min() > 75), key=lambda p: np.ptp(lv.height_at(p[0] + np.arange(-60, 61, 20.0), np.full(7, p[1] + 0.0))))
w._select_tool("poly"); assert C.isVisible() and C.key() == "wheat_plant" and C.crop.count() == sum(c.single for c in w.crops.values()) and not C.crop.itemIcon(C.crop.currentIndex()).isNull()
look(X, Z, 130); P = [(X - 40, Z - 25), (X + 20, Z - 25), (X + 20, Z + 25), (X - 40, Z + 25)]; C.rows.setChecked(True); C.turn.setValue(20)
for p in P: click(*p)
QTest.keyClick(V, Qt.Key_Return); spin(.2); f = w._field(); a = f.array(); print("outlined", w.field_info.text().replace("\n", " | "), w.field_list.currentItem().text())
assert len(w.fields) == n0 + 1 and f.rows and f.turn == 20 and abs(f.area(w.crops[f.crop]) * 10000 - 56 * 46) < 200 and not C.b_apply.isEnabled(); shot("1_rows")
# another crop goes into a field of its own, the brush and Ctrl
C.choose("corn_maize_plant"); C.rows.setChecked(False); assert C.b_apply.isEnabled(); w._select_tool("field"); w.radius.setValue(10); stroke([(X + 38, Z - 20), (X + 38, Z), (X + 38, Z + 20)])
g = w._field(); assert g is not f and g.crop == "corn_maize_plant" and len(w.fields) == n0 + 2; n = len(g.clumps); stroke([(X + 38, Z), (X + 39, Z)], Qt.ControlModifier); m = len(w._field().clumps); print("corn", n, "after erasing", m); assert 0 < m < n
d = np.hypot(*(w._field().array()[:, :2] - (X + 38, Z)).T); assert d.min() > 9.9; w._undo(True); assert len(w._field().clumps) == n; w._undo(False); assert len(w._field().clumps) == m
look(X + 15, Z, 75, 20, -25); w.brush_visible = False; shot("2_corn")
# going back to the first field brings its settings back, then it gets other ones
w.field_list.setCurrentRow(n0); assert C.key() == "wheat_plant" and C.rows.isChecked() and C.turn.value() == 20; C.choose("sunflower_plant"); C.gap.setValue(2.2); assert C.b_apply.isEnabled(); C.b_apply.click(); spin(.2)
f = w._field(); print("planted again", w.field_info.text().split("\n")[0]); assert f.crop == "sunflower_plant" and f.spacing == 2.2 and abs(f.area(w.crops[f.crop]) * 10000 - 56 * 46) < 200; look(X, Z, 60, 20, -25); shot("3_sunflowers"); w._undo(True); assert w._field().crop == "wheat_plant"
# clumps of the whole map
c0 = np.ptp(big.array()[:, :2], 0); i = w.fields.index(next(x for x in w.fields if x.name == big.name)); w.field_list.setCurrentRow(i); w._goto_field(); spin(.5); V.brush_visible = False; shot("4_clumps")
assert C.b_all.isVisible(); t = time.time(); C.b_all.click(); print("changed all", round(time.time() - t, 2), "s", w.statusBar().currentMessage()); spin(.3); assert not C.b_all.isVisible() and all(x.crop.endswith("_plant") for x in w.fields)
shot("5_plants"); big = w.fields[i]; print("largest field", c0, np.ptp(big.array()[:, :2], 0), "plants", sum(len(x.clumps) for x in w.fields))
def ms():
    t = time.time(); k = 0
    while time.time() - t < 1: V.grabFramebuffer(); k += 1
    return 1000 / k
new = ms(); w._undo(True); spin(.2); was = ms(); w._undo(False); spin(.2); print(f"ms a picture: clumps {was:.1f}, plants {new:.1f}")
t = time.time(); w.save(); print("saved", round(time.time() - t, 1), "s", w.statusBar().currentMessage()); S = [(x.name, x.crop, x.spacing, x.rows, x.turn, np.sort(x.array(), 0)) for x in w.fields if x.clumps]
print("state file", round((lvl / fields.STATE_FILE).stat().st_size / 1e6, 2), "MB")
L = [(x.name, x.crop, x.spacing or w.crops[x.crop].spacing, x.rows, x.turn, np.sort(x.array(), 0)) for x in fields.load_state(lv, w.crops)]
assert len(L) == len(S) and all(a[:2] == b[:2] and a[3:5] == b[3:5] and np.allclose(a[5], b[5], atol=1e-3) for a, b in zip(S, L)); w.close(); print("OK")
