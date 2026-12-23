"""Próba okna: okopy z obiektów na KOPII mapy, która ma je w <mapa>/objects/staticobjects/izmash_pack.
Użycie: python tests/gui_trench.py <kopia mapy> <folder na zrzuty> [pamięć podręczna obiektów]"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as O, trenches as tr, ui_objects as U

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS, U.GROUPS = out / "u.json", out / "kopie", out / "grupy"
if len(sys.argv) > 3:
    U.CACHE = Path(sys.argv[3])
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.resize(1600, 950); w.show(); V, T = w.view, w.ext[0]
X = w.owner["objtrench"]

def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents(); time.sleep(.003)
    assert ok(), "czekanie"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def settle():
    t = time.time()
    while V.loading and time.time() - t < 25: spin(.1); V.update()
    if V.loading: print("nie wczytane:", V._wait, len(V._ready))
def shot(n):
    spin(.3); settle(); spin(.2); w.grab().save(str(out / f"{n}.png"))
def g(x, z):
    S, ok = V.screen(np.array([[x, float(w.lv.height_at(x, z)), z]])); assert ok[0], (x, z); return QPoint(*map(int, S[0]))
def click(x, z):
    p = g(x, z); QTest.mouseMove(V, p); spin(.04); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p); q.processEvents()
def key(k, mod=Qt.NoModifier): V.setFocus(); QTest.keyClick(V, k, mod); q.processEvents()

w.open_level(L); wait(lambda: w.lv is not None and T.lib is not None and len(T.objs)); V.grid = False
lv, first = w.lv, list(T.objs)
arr = lambda: {k: getattr(lv, k).copy() for k in ("height", "color", "weights", "over", "under")}
same = lambda a: all((a[k] == getattr(lv, k)).all() for k in a)
A0 = arr()
x0, z0 = map(float, sys.argv[4:6]) if len(sys.argv) > 5 else (-60.0, -700.0)
V.look_at(x0, z0, 95); w._select_tool("objtrench"); spin(.5); shot("1_przed")
line = [(x0 - 48, z0 - 14), (x0 - 18, z0 + 6), (x0 + 14, z0 - 8), (x0 + 46, z0 + 10)]
for p in line[:3]: click(*p)
QTest.mouseMove(V, g(*line[3])); spin(.6); assert X.plan and len(X.plan.pieces) > 5 and w.lv.height is lv.height and same(A0); shot("2_podglad")
click(*line[3]); key(Qt.Key_Backspace); assert len(X.pts) == 3; click(*line[3])
t = time.time(); key(Qt.Key_Return); print("postawienie %.2f s |" % (time.time() - t), w.statusBar().currentMessage(), "|", X.info.text())
n1 = len(T.objs) - len(first); assert n1 > 8 and not same(A0) and not X.pts
Q = list(tr.existing(T.objs).values()); print("dopasowanie", [round(v, 3) for v in tr.leaks(lv, Q)]); shot("3_okop")
# odnoga
m = next(p for p in Q if p.name.endswith("_8m") and abs(p.pos[0] - x0) < 25 and abs(p.part.sockets[1][0]) == 4)
c = m.pos[[0, 2]]; s = -np.sign(m.R[2, 2]); X.last.setCurrentIndex(X.last.findData("okop_bunkier_mg"))
for d in ((0, 1), (3, 22), (-2, 42)): click(c[0] + d[0], c[1] - d[1])
key(Qt.Key_Return); print(w.statusBar().currentMessage(), "|", X.info.text()); names = [p.name for p in tr.existing(T.objs).values()]
assert "okop_t" in names and "okop_bunkier_mg" in names
Q = list(tr.existing(T.objs).values()); print("dopasowanie razem", [round(v, 3) for v in tr.leaks(lv, Q)]); shot("4_odnoga")
for i, (yaw, pitch, d) in enumerate(((None, None, 38), (None, None, 20))):
    V.look_at(c[0], c[1] - 4, d); shot(f"5_blisko_{i}")
# kontrola mapy nie narzeka na okopy
bad = [r for r in O.check(lv, T.lib, T.objs) if r.text.startswith("okop_")]; print("kontrola:", [r.text for r in bad]); assert not bad
B = arr(); O2 = list(T.objs)
w._undo(True); w._undo(True); assert same(A0) and T.objs == first, "cofanie"; w._undo(False); w._undo(False); assert same(B) and T.objs == O2, "ponowienie"
# zapis i ponowne wczytanie
assert w.save() and not w.dirty; lv2 = A.level.load(L); _, objs = O.load(lv2)
assert len(tr.existing(objs)) == len(Q); print("po zapisie", [round(v, 3) for v in tr.leaks(lv2, list(tr.existing(objs).values()))])
con = (L / "StaticObjects.con").read_text("latin-1").lower(); print([l for l in con.splitlines() if "okop_" in l][:3])
key(Qt.Key_Escape); print("OK"); w.close()
