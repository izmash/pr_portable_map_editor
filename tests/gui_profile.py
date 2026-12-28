"""Window check: the profiler. Usage: python tests/gui_profile.py <copy of a map> <folder>"""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"
q = QApplication([]); q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), os._exit(3)))
w = A.MainWindow(); w.show(); V, O = w.view, w.ext[0]
def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "waiting"
def spin(s): t = time.time(); wait(lambda: time.time() - t > s)

w.open_level(L); wait(lambda: w.lv is not None and O.lib is not None and w.fields is not None); spin(1)
before = O.objs, w.dirty
w.ext[-1].profile(); D = w.ext[-1].prof_dlg; t = time.time(); wait(lambda: D.p is not None); print("counted in", round(time.time() - t, 1), "s"); print(D.sum.text())
D.go_worst(); V.eye[1] = float(w.lv.height_at(V.eye[0], V.eye[2])) + 2; V.pitch = 0; spin(.5); print(D.now.text()); assert D.near.rowCount() > 5
D.grab().save(str(out / "p1.png")); D.tabs.setCurrentIndex(1); spin(.1); D.grab().save(str(out / "p2.png"))
assert D.table.item(0, 3).data(Qt.DisplayRole) >= D.table.item(1, 3).data(Qt.DisplayRole)
n = D.table.rowCount(); D.only.setChecked(True); assert 0 < D.table.rowCount() < n; D.only.setChecked(False)
k = D.table.key(0); r = D.p.rows[k]; D.go(k); D.go(k); assert D.step[k] == 1 % r.copies; print(r.cost.name, w.statusBar().currentMessage())
o = next(i for i, x in enumerate(D.p.rows) if D._copies(x.cost.name)); D.go(o); assert len(O.sel) == 1
D.filter(); row = next(i for i in range(D.table.rowCount()) if D.table.key(i) == o); D.table.selectRow(row); D.mark(); assert len(O.sel) == D.p.rows[o].copies
D.tabs.setCurrentIndex(2); spin(.1); D.grab().save(str(out / "p3.png")); D.go_users(0); assert D.tabs.currentIndex() == 1 and sum(not D.table.isRowHidden(i) for i in range(D.table.rowCount())) == len(D.pal[0].users)
D.tabs.setCurrentIndex(3); spin(.4); e = V.eye.copy(); b = D.heat._box(); QTest.mouseClick(D.heat, Qt.LeftButton, Qt.NoModifier, QPoint(int(b.x() + b.width() * .25), int(b.y() + b.height() * .75))); spin(.4)
assert abs(V.eye[0] + w.lv.half / 2) < 60 and V.eye[2] < -w.lv.half / 2 + 20; D.grab().save(str(out / "p4.png"))
t = time.time(); [D.p.here(V.eye, V.yaw) for _ in range(5)]; print("one look", round((time.time() - t) * 200, 1), "ms")
assert (O.objs, w.dirty) == before; print("OK"); D.close(); w._confirm_leave = lambda: True; w.close()
