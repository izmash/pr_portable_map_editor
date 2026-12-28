"""Window check: trenches from PR's, Ason's and Ukrainian walls on a COPY of a map inside a mod's folder structure.
Usage: python tests/gui_walls.py <copy of a map> <folder for pictures>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as O, trench_walls as W, trenches as tr, ui_objects as U

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map, not the original"
out.mkdir(exist_ok=True, parents=True)
A.SETTINGS, A.BACKUPS, U.GROUPS = out / "s.json", out / "backups", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.resize(1600, 950); w.show(); V, T = w.view, w.ext[0]
X = w.owner["objtrench"]

def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.003)
    assert ok(), "waiting"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def shot(n):
    spin(.3); t = time.time()
    while V.loading and time.time() - t < 15: spin(.1); V.update()
    spin(.2); w.grab().save(str(out / f"{n}.png"))
def click(x, z):
    S, ok = V.screen(np.array([[x, float(w.lv.height_at(x, z)), z]])); assert ok[0], (x, z)
    p = QPoint(*map(int, S[0])); QTest.mouseMove(V, p); spin(.04); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p); q.processEvents()
def key(k): V.setFocus(); QTest.keyClick(V, k); q.processEvents()

w.open_level(L); wait(lambda: w.lv is not None and T.lib is not None and len(T.objs)); V.grid = False
lv, first = w.lv, list(T.objs); A0 = lv.height.copy()
x0, z0 = -60.0, -700.0
for n, (kit, dz, style) in enumerate((("pr", 0, "angular"), ("ason", 45, "round"), ("ukraine", -45, "round"))):
    V.look_at(x0, z0 + dz, 95); w._select_tool("objtrench")
    X.kit.setCurrentIndex(X.kit.findData(kit)); X.style.setCurrentIndex(X.style.findData(style))
    if kit == "ason": X.last.setCurrentIndex(X.last.findData("bunker"))
    if kit == "ukraine": X.last.setCurrentIndex(X.last.findData("nest"))
    assert X.width.isVisible() and not X.front.isVisible() and X.season.isVisible() == (kit == "pr")
    spin(.2); before = len(T.objs)
    line = [(x0 - 40, z0 + dz - 8), (x0 - 8, z0 + dz - 8), (x0 - 8, z0 + dz + 9), (x0 + 34, z0 + dz + 9)] if kit == "pr" else \
           [(x0 - 42, z0 + dz - 6), (x0 - 12, z0 + dz + 5), (x0 + 14, z0 + dz - 5), (x0 + 40, z0 + dz + 6)]
    for p in line: click(*p)
    spin(.5); assert X.plan; h = lv.height.copy()
    P = tr.plan(lv, T.objs, X.pts, X.options()); F = [k for k in P.pieces if not k.name]      # dug floor pieces: the middle line
    if not n: shot("0_preview")
    t = time.time(); key(Qt.Key_Return); print(kit, "%.2f s |" % (time.time() - t), X.info.text().replace("\n", " | "))
    new = T.objs[before:]; assert len(new) > 8 and all(W.base_name(o.name) for o in new) and (lv.height != h).any()
    bad = [r.text for r in O.check(lv, T.lib, T.objs) if any(o.name in r.text for o in new)]; print("  check:", bad[:4], len(bad))
    print('  fit', [round(v, 3) for v in tr.leaks(lv, P.pieces)]); assert tr.leaks(lv, P.pieces)[0] < .03
    s = sum(k.outline.mean(0)[0] < x0 + 14 for k in F); m, d = F[s].pos[[0, 2]], F[s].R[[0, 2], 0]; d = d / np.hypot(*d)
    V.look_at(x0, z0 + dz, 55); shot(f"{n + 1}_{kit}_above")
    # a soldier's look along the trench
    p = m; V.eye = np.array([p[0], float(lv.height_at(*p)) + 1.6, p[1]]); V.yaw, V.pitch = float(np.degrees(np.arctan2(d[0], d[1]))), 0.0
    V.update(); shot(f"{n + 1}_{kit}_inside")
for _ in range(3): w._undo(True)
assert (lv.height == A0).all() and T.objs == first, "undo"
for _ in range(3): w._undo(False)
n = len(T.objs); assert w.save() and not w.dirty; lv2 = A.level.load(L); assert len(O.load(lv2)[1]) == n and n > len(first)
key(Qt.Key_Escape); print("OK"); w._confirm_leave = lambda: True; w.close()
