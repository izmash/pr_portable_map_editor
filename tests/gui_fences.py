"""The fence tool in the window, and pictures of all kits. Usage: gui_fences.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, fences, ui_objects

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
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None and len(O.objs)); lv = w.lv
def look(x, z, d, yaw=0.0, pitch=-35.0):
    V.yaw, V.pitch = yaw, pitch; V.eye = np.array([x, float(lv.height_at(x, z)), z]) - V._axes()[2] * d; V.update(); spin(.1)
def at(x, z):
    S, ok = V.screen(np.array([[x, float(lv.height_at(x, z)), z]])); assert ok[0]; return QPoint(*np.rint(S[0]).astype(int).tolist())
def click(x, z, mod=Qt.NoModifier): P = at(x, z); QTest.mouseMove(V, P); spin(.05); QTest.mouseClick(V, Qt.LeftButton, mod, P); spin(.45)
X, Z = map(float, min(((x, z) for x in range(-600, 601, 50) for z in range(-600, 601, 50)), key=lambda p: np.ptp(lv.height_at(p[0] + np.arange(-60, 61, 20.0), np.full(7, p[1] + 0.0))) + 60 * (np.hypot(O.pose[:, 0] - p[0], O.pose[:, 2] - p[1]).min() < 60)))
V.grid = False; V.trees_on = False; w._select_tool("objfence"); F = next(e for e in w.ext if e.KEY == "fences"); assert F.kits and len(F.kits) == F.kind.count(); print("kits", len(F.kits), "of", len(fences.KITS), "missing", [k.title for k in fences.KITS if k.title not in [q.title for q in F.kits]])
look(X, Z, 60); n = len(O.objs)
F.uneven.setValue(30); F.broken.setValue(30); F.roads.setChecked(False)
click(X - 25, Z); click(X, Z, Qt.ControlModifier); click(X + 25, Z); QTest.mouseMove(V, at(X + 25, Z + 20)); spin(.3); assert F.plan and F.plan.gates == 1 and len(V._ghosts if hasattr(V, "_ghosts") else F.plan.objs); until(lambda: not V.loading, 30); spin(.3); w.grab().save(str(out / "f1.png"))
a = list(F.plan.objs); QTest.keyClick(V, Qt.Key_R); spin(.3); assert F.plan.objs != a; QTest.keyClick(V, Qt.Key_Backspace); spin(.2); assert len(F.pts) == 2; click(X + 25, Z + 1)
QTest.keyClick(V, Qt.Key_Return); spin(.1); k = len(O.objs) - n; print("placed", k, "|", F.info.text()); assert k > 6 and not F.pts; w._undo(True); assert len(O.objs) == n; w._undo(False); assert len(O.objs) == n + k; w._undo(True)
# the ground under the real models: every kit in its own row
P, m = [], {}
for i, kit in enumerate(F.kits):
    c, r = i % 3, i // 3; x, z = X - 78 + c * 55, Z + 75 - r * 11.0
    p = fences.plan(lv, O.lib, kit, [(x, z), (x + 34, z), (x + 44, z - 7)], fences.Style(broken=.25, uneven=.3, longest=12), 4); P += p.objs; m[kit.title] = p
O.add(P); until(lambda: not V.loading, 30); w._select_tool("obj"); V.marks = []
for name, (x, z, d, y, t) in {"all": (X, Z, 125, 0, -40), "near": (X - 50, Z + 45, 45, 20, -25), "mid": (X - 50, Z - 5, 45, 20, -25), "right": (X + 30, Z + 45, 45, 20, -25), "low": (X + 10, Z - 10, 45, 20, -25)}.items():
    look(x, z, d, y, t); until(lambda: not V.loading, 30); spin(.3); V.grab().save(str(out / f"k_{name}.png"))
low = {}
for kit, p in m.items():
    for o in p.objs:
        b = O.lib.bounds(o.name.lower()); g = o.y - float(lv.height_at(o.x, o.z)); low.setdefault(o.name, (kit, round(g + b[0][1], 2), round(g + b[1][1], 2)))
print("under the ground or above it:", {k: v for k, v in low.items() if v[1] < -1.3 or v[1] > .25})
w._undo(True); assert len(O.objs) == n
print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close()
