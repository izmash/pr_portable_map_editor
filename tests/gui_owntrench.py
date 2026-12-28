"""Window check: trench sets made by the user, on a COPY of a map inside a mod's folder structure.
Usage: python tests/gui_owntrench.py <copy of a map> <folder for pictures>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as O, trench_own as own, trench_walls as W, trenches as tr, ui_objects as U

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

from bf2map.ui_trench_own import OwnDialog, PickModel
w.open_level(L); wait(lambda: w.lv is not None and T.lib is not None and len(T.objs)); V.grid = False
lv, first = w.lv, list(T.objs); A0 = lv.height.copy()
x0, z0 = -60.0, -700.0
w._select_tool("objtrench"); assert X.known is T.lib and X.kit.count() == 4
d = OwnDialog(X); d.show(); s = d.set(); d.label.setText("Mixed walls"); print("empty set:", d.info.text())
for n in ("ason_trench_10m", "ason_trench_5m", "ason_trench_corner"): assert d.take(n), d.info.text()
assert not d.take("ASON_trench_5m") and [m.role for m in s.models] == ["straight", "straight", "corner"]
d.table.setCurrentCell(0, 0); spin(.2); d.grab().save(str(out / "1_walls_dialog.png")); m = d.model()
print("measured:", m, "depth", s.depth); d.ground.setValue(m.ground + .05); assert abs(s.models[0].ground - .68) < .02
f = np.dot(m.face, tr._dir(m.back)); d.front.setValue(f - .1); assert abs(np.dot(m.face, tr._dir(m.back)) - f + .1) < .01; d.again()
for _ in range(4): d.turn()
d.again(); assert abs(m.length - 9.96) < .05
d.wide.setValue(1.5); d.deep.setValue(.9)
d.new(); s = d.set(); d.label.setText("Whole sections"); d.kind.setCurrentIndex(1); d.kind.activated.emit(1)
for n in ("okop_prosty_8m", "okop_prosty_2m", "okop_koniec"): assert d.take(n), d.info.text()
print("whole:", s.models, "depth", s.depth); assert s.models[2].role == "cap"
d.table.setCurrentCell(0, 0); spin(.2); d.grab().save(str(out / "2_whole_dialog.png"))
p = PickModel(X.objects, d); p.show(); spin(1); p.grab().save(str(out / "2b_pick.png")); p.close()
box = {}; OwnDialog.exec = lambda self: (setattr(self, "sets", d.sets), self._list(1), 1)[2]
X.edit_own(); assert X.kit.count() == 6 and X.kit.currentText() == "Whole sections"
made = 0
for n, (name, dz) in enumerate((("Mixed walls", 0), ("Whole sections", 45)), 3):
    V.look_at(x0, z0 + dz, 95); X.kit.setCurrentText(name); X.style.setCurrentIndex(X.style.findData("round")); spin(.2); before = len(T.objs)
    for p in [(x0 - 42, z0 + dz - 6), (x0 - 12, z0 + dz + 5), (x0 + 14, z0 + dz - 5), (x0 + 40, z0 + dz + 6)]: click(*p)
    spin(.5); assert X.plan; P = tr.plan(lv, T.objs, X.pts, X.options()); F = [k for k in P.pieces if not k.name or X.kit.currentText() == "Whole sections"]
    key(Qt.Key_Return); print(name, "|", X.info.text().replace("\n", " | ")); new = T.objs[before:]
    print("  ", sorted({o.name for o in new}), "leaks", [round(v, 3) for v in tr.leaks(lv, P.pieces)]); assert len(new) > 5 and tr.leaks(lv, P.pieces)[0] < .05 and tr.leaks(lv, P.pieces)[2] < .2
    V.look_at(x0, z0 + dz, 55); shot(f"{n}_{n}_above")
    m = F[len(F) // 2]; c = m.pos[[0, 2]]; k = m.R[[0, 2], 0]; V.eye = np.array([c[0], float(lv.height_at(*c)) + 1.6, c[1]]); V.yaw, V.pitch = float(np.degrees(np.arctan2(k[0], k[1]))), 0.0
    V.update(); shot(f"{n}_{n}_inside")
for _ in range(2): w._undo(True)
assert (lv.height == A0).all() and T.objs == first, "undo"
w._save_cfg(); import json; C = json.loads(A.SETTINGS.read_text("utf-8"))["trench_sets"]; assert [own.OwnSet.from_json(c) for c in C] == X.own and len(C) == 2
lv.dirty.clear(); [e.__setattr__("dirty", False) for e in w.ext if getattr(e, "dirty", False)]; w._confirm_leave = lambda: True; print("OK"); w.close()
