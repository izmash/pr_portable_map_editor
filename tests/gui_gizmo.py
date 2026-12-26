"""Gizmo, przyciąganie i okno wartości w oknie edytora, prawdziwymi zdarzeniami myszy. Użycie: gui_gizmo.py <kopia mapy> <folder zrzutów>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bf2map import app as A, objects as ob, snap, ui_objects

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "kopie", out / "settings.json", out / "grupy"
q = QApplication([])
q.setStyle("Fusion")
q.setStyleSheet(A.style())
w = A.MainWindow()
w.resize(1500, 900)
w.show()
V, O = w.view, w.ext[0]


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


def at(p):
    S, ok = V.screen(np.atleast_2d(np.asarray(p, float)))
    assert ok[0]
    return QPoint(*np.rint(S[0]).astype(int).tolist())


def pull(a, b, mod=Qt.NoModifier, steps=8, shot=None):
    QTest.mouseMove(V, a)
    spin(0.04)
    QTest.mousePress(V, Qt.LeftButton, mod, a)
    for k in range(1, steps + 1):
        QTest.mouseMove(V, a + (b - a) * k / steps)
        spin(0.03)
    spin(0.05)
    if shot:
        w.grab().save(str(out / shot))
    QTest.mouseRelease(V, Qt.LeftButton, mod, b)
    spin(0.05)


def look(x, z, d):
    """Z ukosa, żeby osie nie zachodziły na siebie."""
    V.yaw, V.pitch = 35.0, -32.0
    V.eye = np.array([x, float(w.lv.height_at(x, z)) + 2, z]) - V._axes()[2] * d
    V.update()


def ctrl(n):
    """Ctrl + cyfra; gdy okno nie jest aktywne (ktoś pracuje na komputerze), wprost przez skrót."""
    if q.focusWindow() is not None:
        QTest.keyClick(w, Qt.Key_0 + n, Qt.ControlModifier)
    else:
        next(s for s in w.findChildren(QShortcut) if s.key().toString() == f"Ctrl+{n}").activated.emit()
    spin(0.05)


def grip(k, f=0.8):
    P = V.gizmo.shapes()[k]
    return at(P[0] + (P[1] - P[0]) * f)


w.open_level(lvl)
until(lambda: w.lv is not None and O.lib is not None and len(O.objs))
V.grid = False
lv = w.lv
w._select_tool("obj")
house = next(o.name for o in O.objs if "house" in o.name.lower() and O.lib.bounds(o.name.lower()) is not None)
X, Z = 0.0, 0.0
flat = min(((x, z) for x in range(-600, 601, 60) for z in range(-600, 601, 60)),
           key=lambda p: np.ptp(lv.height_at(p[0] + np.array([-25, 25, 0, 0, 25.0]), p[1] + np.array([0, 0, -25, 25, 25.0])))
           + 30 * (np.hypot(O.pose[:, 0] - p[0], O.pose[:, 2] - p[1]).min() < 45))
X, Z = map(float, flat)
n0 = len(O.objs)
O.add([ob.place(lv, house, X, Z, 20.0)], select=True)
i = n0
look(X, Z, 45)
until(lambda: not V.loading, 20)
spin(0.3)
g = V.gizmo
# also on a map without a single orange label, such as every new one
L_, V.labels = V.labels, []; V.repaint(); one = V.grab().toImage(); V.gizmo = None; V.repaint(); two = V.grab().toImage(); V.gizmo, V.labels = g, L_
assert one != two, "no gizmo without labels"
assert g and g.mode == "move"
w.grab().save(str(out / "1_przesuwanie.png"))
get = lambda: O.objs[i]
hist = lambda: len(w.history.done) if hasattr(w.history, "done") else None

# strzałki: tylko jedna oś, jedno cofnięcie
O.follow.setChecked(False)
for k, f in (("x", "x"), ("z", "z"), ("y", "y")):
    a, p = get(), g.shapes()[k]
    pull(grip(k), grip(k) + (at(p[1]) - at(p[0])))
    b = get()
    ch = {n for n in ("x", "y", "z", "yaw", "pitch", "roll") if abs(getattr(a, n) - getattr(b, n)) > 2e-3}
    print("strzałka", k, ch, round(getattr(b, f) - getattr(a, f), 2))
    assert ch == {f} and getattr(b, f) - getattr(a, f) > 1
    w._undo(True)
    assert get() == a and O.tool == "obj"
    O.sel = {i}
    O._tint()

# obracanie: Ctrl+2, każdy okrąg zmienia tylko swój kąt
ctrl(2)
spin(0.1)
assert g.mode == "turn"
w.grab().save(str(out / "2_obracanie.png"))
for k, f in (("y", "yaw"), ("x", "pitch"), ("z", "roll")):
    a, P = get(), g.shapes()[k]
    S, _ = V.screen(P)
    eye = V.eye - g.pivot
    best = max(range(6, 60), key=lambda n: ((P[n] - g.pivot) @ eye) + (0 if g.find(QPointF(*S[n])) == k else -1e9))
    pull(at(P[best]), at(P[best + 5]))
    b = get()
    d = (getattr(b, f) - getattr(a, f) + 180) % 360 - 180
    ch = {n for n in ("x", "y", "z", "yaw", "pitch", "roll") if abs(getattr(a, n) - getattr(b, n)) > 2e-3}
    print("okrąg", k, ch, round(d, 1), "oczekiwane ok. 25")
    assert ch == {f} and 12 < d < 40
    w._undo(True)
    O.sel = {i}
    O._tint()

# siatka: kąt i położenie
ctrl(3)
assert O.snap_grid.isChecked()
P = g.shapes()["y"]
S, _ = V.screen(P)
best = next(n for n in range(30, 60) if g.find(QPointF(*S[n])) == "y")
pull(at(P[best]), at(P[best + 7]))
print("kąt co 15:", get().yaw)
assert abs(get().yaw / 15 - round(get().yaw / 15)) < 1e-6
ctrl(1)
assert g.mode == "move"
c = at(g.shapes()["xz"].mean(0))
pull(c, c + QPoint(70, 45))
print("siatka terenu:", get().x, get().z, "krok", O.grid_step())
assert get().x % lv.scale < 1e-6 and get().z % lv.scale < 1e-6
ctrl(3)

# obiekty: drugi dom dosunięty bokiem do pierwszego, także przy ciągnięciu bez gizma
ctrl(4)
assert O.snap_obj.isChecked() and not O.snap_grid.isChecked()
a = get()
box = O.lib.bounds(house.lower())
span = (box[1] - box[0])[0]
r = ob.rotation(a.yaw, 0, 0) @ np.array([1, 0, 0])
far = a.moved(x=a.x + r[0] * (span + 0.7), z=a.z + r[2] * (span + 0.7))
O.add([ob.replace(far, src=-1)], select=True)
j = len(O.objs) - 1
look((a.x + far.x) / 2, (a.z + far.z) / 2, 60)
until(lambda: not V.loading, 20)
spin(0.2)
c = at(g.shapes()["xz"].mean(0))
pull(c, c + QPoint(1, 1), shot="3_do_obiektu.png")
C1, C2 = snap.corners(O.pose[i], box), snap.corners(O.pose[j], box)
gap = np.hypot(*(C1[:, None] - C2[None])[..., [0, 2]].transpose(2, 0, 1)).min()
print("odstęp między rogami po dosunięciu [m]:", round(float(gap), 4))
assert gap < 0.01
O.snap_obj.setChecked(False)

# Ctrl + strzałka kopiuje; samo Ctrl + klik nic nie zostawia
n = len(O.objs)
pull(grip("x"), grip("x") + QPoint(60, 0), Qt.ControlModifier)
assert len(O.objs) == n + 1
w._undo(True)
assert len(O.objs) == n
O.sel = {j}
O._tint()

# dwuklik: okno wartości, Anuluj cofa, OK zapisuje jednym krokiem
seen = []


def values(ok, one=True):
    d = q.activeModalWidget()
    seen.append(d.windowTitle())
    d.num["x"].setValue(d.num["x"].value() + 5)
    d.num["yaw"].setValue(33.5)
    if one:
        d.above.setValue(1.25)
    spin(0.1)
    d.grab().save(str(out / f"4_wartosci_{'jeden' if one else 'kilka'}.png"))
    d.accept() if ok else d.reject()


a = O.objs[j]
QTimer.singleShot(500, lambda: values(False))
p = at(O.pose[j, :3] + (0, 1.5, 0))
p = next(p + QPoint(dx, dy) for dy in range(-60, 60, 8) for dx in range(-60, 60, 8)
         if V.pick_object(QPointF(p + QPoint(dx, dy))) == j and not g.find(QPointF(p + QPoint(dx, dy))))
QTest.mouseMove(V, p)
QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p)
QTest.mouseDClick(V, Qt.LeftButton, Qt.NoModifier, p)
until(lambda: len(seen) == 1 and q.activeModalWidget() is None, 5)
assert O.objs[j] == a, "Anuluj ma cofać"
QTimer.singleShot(300, lambda: values(True))
O.values()
b = O.objs[j]
print("okno:", seen, round(b.x - a.x, 3), b.yaw, round(b.y - float(lv.height_at(b.x, b.z)), 3))
assert abs(b.x - a.x - 5) < 2e-3 and b.yaw == 33.5 and abs(b.y - float(lv.height_at(b.x, b.z)) - 1.25) < 2e-3
w._undo(True)
assert O.objs[j] == a

# kilka naraz: obrót wokół wspólnego środka zachowuje odległości
O.sel = {i, j}
O._tint()
d0 = np.linalg.norm(O.pose[i, :3] - O.pose[j, :3])
QTimer.singleShot(300, lambda: values(True, False))
O.values()
print("kilka:", round(float(np.linalg.norm(O.pose[i, :3] - O.pose[j, :3]) - d0), 4), O.objs[i].yaw)
assert abs(np.linalg.norm(O.pose[i, :3] - O.pose[j, :3]) - d0) < 0.01
w._undo(True)
w.grab().save(str(out / "5_koniec.png"))

# skrót z innego działu; przełączenie narzędzia chowa gizmo
print("okno z klawiaturą:", q.focusWindow() is not None)
w._select_tool("raise")
assert V.gizmo is None
ctrl(2)
assert w.tool == "obj" and O.b_mode["turn"].isChecked()
t = time.perf_counter()
O.sel = {i}
O._tint()
for _ in range(30):
    V.update()
    q.processEvents()
print("klatek/s z gizmem:", round(30 / (time.perf_counter() - t)))
print("OK")
w.history = type(w.history)()
A.QMessageBox.exec = lambda self: 0
w._confirm_leave = lambda: True
w.close()
