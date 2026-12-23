"""Próba okna: obiekty na KOPII mapy. Użycie: python tests/gui_objects.py <kopia mapy> <folder na zrzuty>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as O, ui_objects as U

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS, U.GROUPS = out / "u.json", out / "kopie", out / "grupy"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.show(); V, T = w.view, w.ext[0]

def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents(); time.sleep(.003)
    assert ok(), "czekanie"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def shot(n):
    spin(.25); w.grab().save(str(out / f"{n}.png"))
def at(x, y, z):
    S, ok = V.screen(np.array([[x, y, z]], float)); assert ok[0]; return QPoint(*map(int, S[0]))
def g(x, z): return at(x, float(w.lv.height_at(x, z)), z)
def click(p, mod=Qt.NoModifier):
    QTest.mouseMove(V, p); QTest.mouseClick(V, Qt.LeftButton, mod, p); q.processEvents()
def drag(a, b, mod=Qt.NoModifier):
    QTest.mouseMove(V, a); QTest.mousePress(V, Qt.LeftButton, mod, a)
    for k in range(1, 9):
        QTest.mouseMove(V, a + (b - a) * k / 8); spin(.03)
    QTest.mouseRelease(V, Qt.LeftButton, mod, b); q.processEvents()
def key(k, mod=Qt.NoModifier): V.setFocus(); QTest.keyClick(V, k, mod); q.processEvents()

w.open_level(L); wait(lambda: w.lv is not None and T.lib is not None and len(T.objs)); V.grid = False
n0, first = len(T.objs), list(T.objs)
V.look_at(200, 150, 90); spin(.5); wait(lambda: not V.loading)
w._select_tool("obj")
i = next(i for i, o in enumerate(T.objs) if "church" in o.name.lower() and abs(o.x - 200) < 60 and abs(o.z - 150) < 60)
o = T.objs[i]; b = T.lib.bounds(o.name.lower()); c = O.rotation(o.yaw, o.pitch, o.roll) @ ((b[0] + b[1]) / 2) + o.pos
V.look_at(c[0], c[2], 70); spin(.3)
click(at(c[0], c[1], c[2]))
assert T.sel == {i}, (T.sel, i); shot("1_zaznaczony")
p = at(*c); drag(p, p + QPoint(120, 40)); assert T.objs[i].x != o.x and abs((T.objs[i].y - w.lv.height_at(T.objs[i].x, T.objs[i].z)) - (o.y - w.lv.height_at(o.x, o.z))) < .02
key(Qt.Key_Period); assert abs(((T.objs[i].yaw - o.yaw + 180) % 360 - 180) - 15) < .01
key(Qt.Key_PageUp); w._undo(True); w._undo(True); w._undo(True); assert T.objs == first, "cofanie"
drag(at(*c), at(*c) + QPoint(100, 60), Qt.ControlModifier) if T.sel == {i} else (click(at(*c)), drag(at(*c), at(*c) + QPoint(100, 60), Qt.ControlModifier))
assert len(T.objs) == n0 + 1 and T.objs[i] == o; w._undo(True); assert len(T.objs) == n0
drag(QPoint(20, 12), QPoint(900, 500)); assert len(T.sel) > 5; print("ramka", len(T.sel)); shot("2_ramka")
T.make_group("probna")
# biblioteka
w._select_tool("objadd"); T.search.setText("stodoła"); spin(.2); print("stodoła:", T.items.count(), T.name()); assert T.items.count() > 5
T.search.setText("sandbags"); wait(lambda: not T.thumb.isActive())
V.look_at(-300, -300, 60); spin(.3); QTest.mouseMove(V, g(-300, -300)); spin(.3); shot("3_biblioteka")
click(g(-300, -300)); assert len(T.objs) == n0 + 1
w._select_tool("objline"); assert T.choose("bg_fence_wood_long") or T.choose("mi_sandbags_12m_green"); print("rząd z", T.name())
for x, z in ((-330, -310), (-300, -290), (-275, -310)): click(g(x, z)); spin(.05)
QTest.mouseMove(V, g(-270, -290)); spin(.2); shot("4_rzad"); key(Qt.Key_Return); print("rząd", len(T.objs) - n0 - 1); assert len(T.objs) > n0 + 5
w._select_tool("objbrush"); T.search.setText("rock"); spin(.2); T._pal(True); T.items.setCurrentRow(3); T._pal(True); print(T.pal_names())
n = len(T.objs); drag(g(-320, -330), g(-290, -330)); print("pędzel", len(T.objs) - n); assert len(T.objs) > n; shot("5_pedzel")
drag(g(-320, -330), g(-290, -330), Qt.ControlModifier); assert len(T.objs) < n + 3
w._select_tool("objgroup"); n = len(T.objs); QTest.mouseMove(V, g(-300, -260)); spin(.3); wait(lambda: not V.loading); shot("6_grupa"); click(g(-300, -260)); assert len(T.objs) > n + 5
# kontrola
T.check(); spin(.2); print(T.report.windowTitle()); T.report.grab().save(str(out / "7_kontrola.png")); T.report.go(0); T.report.close()
# zapis i ponowne wczytanie
want = [(o.name, *o.pos, o.yaw, o.pitch, o.roll) for o in T.objs]
assert w.save() and not w.dirty; print(w.statusBar().currentMessage())
w._undo(True); w._undo(False); assert not T.dirty or T.objs == T.saved
d, objs = O.load(A.level.load(L)); assert [(o.name, *o.pos, o.yaw, o.pitch, o.roll) for o in objs] == want
w._select_tool("raise"); shot("8_teren"); assert not w.dirty
print("OK"); w.close()
