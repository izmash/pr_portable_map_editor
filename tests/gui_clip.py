"""Obracanie środkowym przyciskiem, skok co 45° i schowek obiektów, prawdziwymi zdarzeniami. Użycie: gui_clip.py <kopia mapy> <folder zrzutów>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bf2map import app as A, objects as ob, ui_objects

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "kopie", out / "ustawienia.json", out / "grupy"
clip = [""]                                             # bez ruszania prawdziwego schowka
ui_objects.clip_get, ui_objects.clip_set = lambda: clip[0], lambda t: clip.__setitem__(0, t)
q = QApplication([])
q.setStyle("Fusion")
q.setStyleSheet(A.STYLE)
w = A.MainWindow()
w.resize(1500, 900)
w.show()
V, O = w.view, w.ext[0]
C, S, L, M, N = Qt.ControlModifier, Qt.ShiftModifier, Qt.LeftButton, Qt.MiddleButton, Qt.NoModifier


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.004)


def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s:
        spin(0.02)
    assert f()


def mouse(kind, p, b=Qt.NoButton, mods=N):
    held = Qt.NoButton if kind == QEvent.MouseButtonRelease else b
    q.sendEvent(V, QMouseEvent(kind, QPointF(p), QPointF(V.mapToGlobal(p)), Qt.NoButton if kind == QEvent.MouseMove else b, held, mods))


def pull(a, b, button=L, mods=N, shot=None):
    mouse(QEvent.MouseMove, a, mods=mods)
    mouse(QEvent.MouseButtonPress, a, button, mods)
    for k in range(1, 9):
        mouse(QEvent.MouseMove, a + (b - a) * k / 8, button, mods)
        spin(0.03)
    if shot:
        w.grab().save(str(out / shot))
    mouse(QEvent.MouseButtonRelease, b, button, mods)


def key(k, mods=N):
    QTest.keyClick(V, k, mods)
    spin(0.05)


def at(p):
    s, ok = V.screen(np.atleast_2d(np.asarray(p, float)))
    assert ok[0]
    return QPoint(*np.rint(s[0]).astype(int).tolist())


def hover(p):
    mouse(QEvent.MouseMove, p)
    spin(0.03)


w.open_level(lvl)
until(lambda: w.lv is not None and O.lib is not None and len(O.objs))
lv = w.lv
V.isActiveWindow = lambda: False                        # test nie rusza kursorem użytkownika
house = next(o.name for o in O.objs if "house" in o.name.lower() and O.lib.bounds(o.name.lower()) is not None)
X, Z = map(float, min(((x, z) for x in range(-600, 601, 60) for z in range(-600, 601, 60)),
                      key=lambda p: np.ptp(lv.height_at(p[0] + np.array([-25, 25, 0, 0, 25.0]), p[1] + np.array([0, 0, -25, 25, 25.0])))
                      + 30 * (np.hypot(O.pose[:, 0] - p[0], O.pose[:, 2] - p[1]).min() < 45)))
V.yaw, V.pitch = 35.0, -32.0
V.eye = np.array([X, float(lv.height_at(X, Z)) + 2, Z]) - V._axes()[2] * 55
w._select_tool("objadd")
O.snap_grid.setChecked(False)
O.snap_obj.setChecked(False)
assert O.choose(house)
until(lambda: not V.loading, 20)
mid = at((X, float(lv.height_at(X, Z)), Z))

# środkowy przycisk obraca podgląd, a kamera stoi
hover(mid)
eye = V.eye.copy()
pull(mid, mid + QPoint(80, 5), M, shot="1_yaw.png")
print("środkowy 80 px:", O.yaw)
assert O.yaw == 40 and np.array_equal(eye, V.eye) and O.turned is None
O.yaw = 10.0
hover(mid)
pull(mid, mid + QPoint(100, 0), M, C)
print("z Ctrl:", O.yaw)
assert O.yaw == 55
# klik zmienia oś
for k in ("pitch", "roll"):
    hover(mid)
    mouse(QEvent.MouseButtonPress, mid, M)
    mouse(QEvent.MouseButtonRelease, mid, M)
    assert O.spin_axis.currentData() == k
    pull(mid, mid + QPoint(-60, 0), M, shot=f"2_{k}.png")
    assert O.bank[k] == -30 and O.yaw == 55
# Shift + środkowy dalej przesuwa widok
pull(mid, mid + QPoint(40, 0), M, S)
assert not np.array_equal(eye, V.eye) and O.bank["roll"] == -30
V.eye = eye
hover(mid)
n = len(O.objs)
mouse(QEvent.MouseButtonPress, mid, L)
mouse(QEvent.MouseButtonRelease, mid, L)
spin(0.05)
a = O.objs[-1]
print("postawiony:", a)
assert len(O.objs) == n + 1 and (a.yaw, a.pitch, a.roll) == (55, -30, -30)
w._undo(True)
# Esc zeruje, kółko z Ctrl skacze o 45
key(Qt.Key_Escape)
assert O.yaw == 0 and not any(O.bank.values())
q.sendEvent(V, QWheelEvent(QPointF(mid), QPointF(V.mapToGlobal(mid)), QPoint(), QPoint(0, 120), Qt.NoButton, C, Qt.NoScrollPhase, False))
assert O.yaw == 45 and np.array_equal(eye, V.eye)
key(Qt.Key_Period, C)
assert O.yaw == 90
O.yaw = 0.0
# przeciągnięcie przy stawianiu z Ctrl
hover(mid)
pull(mid, mid + QPoint(90, 37), L, C)
spin(0.05)
print("stawianie z Ctrl:", O.objs[-1].yaw)
assert len(O.objs) == n + 1 and O.objs[-1].yaw % 45 == 0
O.spin_axis.setCurrentIndex(0)

# gizmo z Ctrl
w._select_tool("obj")
i = n
O.put({i: O.objs[i].moved(yaw=20)})
O.sel = {i}
O.set_mode("turn")
O._tint()
g = V.gizmo
P = g.shapes()["y"]
s, _ = V.screen(P)
best = next(k for k in range(30, 60) if g.find(QPointF(*s[k])) == "y")
pull(at(P[best]), at(P[best + 8]), L, C, "3_gizmo45.png")
spin(0.05)
print("gizmo z Ctrl od 20°:", O.objs[i].yaw)
assert O.objs[i].yaw == 65

# kopiuj i wklej jeden, dwa razy w to samo miejsce
O.sel = {i}
O._tint()
O.objs[i] = O.objs[i].moved(y=O.objs[i].y + 1.25)
O.refresh()
key(Qt.Key_C, C)
assert not V.soldier and clip[0].count("Object.create") == 1
p = mid + QPoint(160, 60)
hover(p)
at0 = V.cursor3d
n = len(O.objs)
key(Qt.Key_V, C)
b, a = O.objs[-1], O.objs[i]
print("wklejony:", b, "kursor", at0)
assert len(O.objs) == n + 1 and O.sel == {n} and np.allclose((b.x, b.z), at0, atol=2e-3) and b.yaw == 65 and b.name == a.name
assert abs((b.y - lv.height_at(b.x, b.z)) - (a.y - lv.height_at(a.x, a.z))) < 5e-3
key(Qt.Key_V, C)
assert len(O.objs) == n + 2 and abs(O.objs[-1].x - b.x - 3) < 2e-3
w.grab().save(str(out / "4_wklejone.png"))
w._undo(True)
assert len(O.objs) == n + 1

# transformacja: pełna, samo położenie, sam obrót
O.sel = {i}
O._tint()
key(Qt.Key_C, C | S)
O.sel = {n}
O._tint()
key(Qt.Key_V, C | S)
assert ob.replace(O.objs[n], src=0) == ob.replace(O.objs[i], src=0)
w._undo(True)
assert O.objs[n] == b
O.objs[n] = b.moved(yaw=5)
O.sel = {n}
O.refresh()
O.paste_pose(turn=False)
assert O.objs[n].pos == O.objs[i].pos and O.objs[n].yaw == 5
w._undo(True)
O.sel = {n}
O.paste_pose(move=False)
assert O.objs[n].pos == b.pos and O.objs[n].yaw == 65

# wytnij kilka i wklej z innego narzędzia, układ zostaje
O.sel = {i, n}
O._tint()
d = np.subtract(O.objs[n].pos, O.objs[i].pos)
key(Qt.Key_X, C)
assert len(O.objs) == n - 1 and not O.sel
w._select_tool("objadd")
hover(mid)
key(Qt.Key_V, C)
e = np.subtract(O.objs[-1].pos, O.objs[-2].pos)
print("układ:", d.round(3), e.round(3), w.tool)
assert w.tool == "obj" and len(O.sel) == 2 and not len(V._ghost[0]) and np.allclose(d[[0, 2]], e[[0, 2]], atol=3e-3)
w.grab().save(str(out / "5_panel.png"))
clip[0] = "zwykły tekst"
n = len(O.objs)
key(Qt.Key_V, C)
key(Qt.Key_V, C | S)
assert len(O.objs) == n
# w innym dziale środkowy przycisk znowu przesuwa widok
w._select_tool("raise")
assert V.turner is None
eye = V.eye.copy()
pull(mid, mid + QPoint(40, 0), M)
assert not np.array_equal(eye, V.eye)
print("OK")
w.history = type(w.history)()
A.QMessageBox.exec = lambda self: 0
w._confirm_leave = lambda: True
w.close()
