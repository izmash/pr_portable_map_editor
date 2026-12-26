"""Flying speed with the wheel, a pivot put by hand, replacing objects, with real events. Usage: gui_edit.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as ob, ui_objects, ui_replace

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "backups", out / "s.json", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), sys.exit(3)))
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O = w.view, w.ext[0]
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
def at(p):
    S, ok = V.screen(np.atleast_2d(np.asarray(p, float))); assert ok[0]
    return QPoint(*np.rint(S[0]).astype(int).tolist())
def pull(a, b, n=8):
    QTest.mouseMove(V, a); spin(.04); QTest.mousePress(V, Qt.LeftButton, Qt.NoModifier, a)
    for k in range(1, n + 1): QTest.mouseMove(V, a + (b - a) * k / n); spin(.03)
    QTest.mouseRelease(V, Qt.LeftButton, Qt.NoModifier, b); spin(.05)
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None and len(O.objs)); lv = w.lv

# the wheel changes the speed, not the place
def wheel(n, mod=Qt.NoModifier):
    c = QPointF(V.width() / 2, V.height() / 2)
    for _ in range(abs(n)): q.sendEvent(V, QWheelEvent(c, V.mapToGlobal(c), QPoint(), QPoint(0, 120 if n > 0 else -120), Qt.NoButton, mod, Qt.NoScrollPhase, False))
def fly(s=.5):
    e = V.eye.copy(); V._keys.add(Qt.Key_W); V._clock.restart(); t = time.time(); spin(s); V._keys.discard(Qt.Key_W); return float(np.linalg.norm(V.eye - e)) / (time.time() - t)
V.eye[:] = 0, float(lv.height.max()) + 100, 0; V.pitch = 0; V.yaw = 0
e, a = V.eye.copy(), V.fly_speed(); wheel(4); assert (V.eye == e).all() and abs(V.fly_speed() / a - 1.25 ** 4) < .01; spin(.1); w.grab().save(str(out / "e1.png"))
f1 = fly(); V.eye[:] = e; wheel(-8); f2 = fly(); V.eye[:] = e; print("flying", round(f1), "and", round(f2), "m/s"); assert 3 < f1 / f2 < 9
wheel(4); assert V.pace == 1 and w.cfg["pace"] == 1; r = w.radius.value(); w._select_tool("raise"); wheel(1, Qt.ShiftModifier); assert w.radius.value() > r and V.pace == 1

# a pivot at a corner of a house
w._select_tool("obj"); O.follow.setChecked(False)
house = next(o.name for o in O.objs if "house" in o.name.lower() and O.lib.bounds(o.name.lower()) is not None)
X, Z = min(((x, z) for x in range(-600, 601, 60) for z in range(-600, 601, 60)), key=lambda p: np.ptp(lv.height_at(p[0] + np.array([-25, 25, 0, 0, 25.0]), p[1] + np.array([0, 0, -25, 25, 25.0])))
           + 30 * (np.hypot(O.pose[:, 0] - p[0], O.pose[:, 2] - p[1]).min() < 45))
O.add([ob.place(lv, house, float(X), float(Z), 20.0)], select=True); i = len(O.objs) - 1
V.yaw, V.pitch = 35.0, -32.0; V.eye = np.array([X, float(lv.height_at(X, Z)) + 2, Z]) - V._axes()[2] * 45; V.update(); until(lambda: not V.loading, 30); spin(.3)
g, o = V.gizmo, O.objs[i]; assert not g.own
T = np.concatenate(V._kinds[house.lower()][3]).reshape(-1, 3) @ ob.rotation(o.yaw, o.pitch, o.roll).T + o.pos
S, ok = V.screen(T); order = np.argsort(np.linalg.norm(T - V.eye, axis=1))
corner = next(k for k in order if (h := V.hit(QPointF(*(S[k] + (3, 3))))) and h[0] == i and np.linalg.norm(h[1] - T[k]) < 1)
O.b_pivot.click(); assert O.placing; p = QPoint(*np.rint(S[corner] + (3, 3)).astype(int).tolist()); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p); spin(.1)
P = O.pivot(); print("pivot", P.round(2), "corner", T[corner].round(2)); assert np.linalg.norm(P - T[corner]) < .3 and g.own and np.allclose(g.pivot, P) and O.sel == {i}
w.grab().save(str(out / "e2.png")); O.set_mode("turn"); spin(.05)
for k in "yxz":
    a = O.objs[i]; C = g.shapes()[k]; S, _ = V.screen(C); n = next(n for n in range(20, 65) if g.find(QPointF(*S[n])) == k); pull(at(C[n]), at(C[n + 5])); b = O.objs[i]
    moved = np.linalg.norm(np.array(a.pos) - b.pos); print("ring", k, "moved", round(float(moved), 2), "pivot stays", np.abs(O.pivot() - P).max() < .01); assert moved > .5 and np.abs(O.pivot() - P).max() < .01
    w._undo(True); O.sel = {i}; O._tint(); assert O.objs[i] == a
O.sel = {i}; O.own = (set(O.sel), O.own[1]) if O.own else None
if O.pivot() is None: O.set_pivot(P)
a = O.objs[i]; O.rotate(90); assert np.abs(O.pivot() - P).max() < .01 and np.linalg.norm(np.array(a.pos) - O.objs[i].pos) > 1; O.set_mode("move"); spin(.05)
s = g.shapes()["x"]; pull(at(s[0] + (s[1] - s[0]) * .8), at(s[0] + (s[1] - s[0]) * 1.5)); assert O.pivot()[0] - P[0] > 1 and abs(O.pivot()[2] - P[2]) < .01
O.sel = {0}; O._tint(); assert O.pivot() is None and not O.b_pivot.isChecked(); O.sel = {i}; O._tint(); assert not V.gizmo.own
QTest.keyClick(V, Qt.Key_Escape); O.sel = {i}; O._tint(); O.pivot_button(); QTest.keyClick(V, Qt.Key_Escape); assert not O.placing

# replacing
kinds = sorted(O.names, key=lambda n: -sum(o.name.lower() == n for o in O.objs)); old = next(k for k in kinds if "fence" in k or "house" in k); m = [k for k, o in enumerate(O.objs) if o.name.lower() == old]
new = [t.name for t in O.all if "wall" in t.name.lower() and O.lib.bounds(t.name.lower()) is not None][:2]; before = O.state()
O.sel = {m[0]}; O._tint(); d = ui_replace.ReplaceDialog(O); d.show(); d.what.setCurrentIndex(d.what.findData(old)); d.chosen.clear(); [d.add(n) for n in new]; d.find.setText("wall"); spin(1); d.grab().save(str(out / "e3.png"))
d.accept(); got = [O.objs[k] for k in m]; print("replaced", len(m), old, "with", {o.name for o in got}); assert {o.name for o in got} <= set(new) and O.sel == set(m) and len(O.objs) == len(before)
hi = lambda o: o.y - O._rest(o)
assert all(abs(hi(a) - hi(before[k])) < .01 and (a.x, a.z, a.yaw) == (before[k].x, before[k].z, before[k].yaw) and a.where == before[k].where for a, k in zip(got, m)); w._undo(True); assert O.objs == before
O.sel = {m[0]}; O._tint(); d = ui_replace.ReplaceDialog(O); d.chosen.clear(); d.add(new[0]); d.mid.setChecked(True); d.accept(); a, b = before[m[0]], O.objs[m[0]]
c = lambda o: np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ np.mean(O.lib.bounds(o.name.lower()), axis=0); assert sum(x != y for x, y in zip(O.objs, before)) == 1 and np.abs(c(a) - c(b))[[0, 2]].max() < .01
print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close()
