"""Packing in the window: python tests/gui_pack.py <copy of a map> <folder for pictures>"""
import sys, time, zipfile, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A
L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map"
out.mkdir(exist_ok=True); A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"; asked = []
q = QApplication([]); q.setStyle("Fusion"), q.setStyleSheet(A.style())
def say(*a, **k): asked.append(a[2]); return QMessageBox.Yes
for n in ("question", "warning", "information"): setattr(QMessageBox, n, staticmethod(say))
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), os._exit(3)))
w = A.MainWindow(); w.show()
def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "waiting"
w.open_level(L); wait(lambda: w.lv is not None and w.ext[0].lib is not None)
F = w.ext[-1]; F.pack(); D = F.pack_dlg; wait(lambda: D.plan is not None)
D.where.setText(str(L.parent)); D.pack(); assert asked and "working on" in asked.pop()
D.where.setText(str(out / "levels")); D.grab().save(str(out / "k1.png"))
G = [D.tree.topLevelItem(i) for i in range(D.tree.topLevelItemCount())]; print([(g.text(0), g.childCount()) for g in G]); print([D.notes.item(i).text() for i in range(D.notes.count())]); print(D.sum.text())
assert any(g.text(0) == "staticobjects/izmash_pack" for g in G)
one = next(g for g in G if g.childCount() > 3); one.child(0).setCheckState(0, Qt.Unchecked); off = one.child(0).data(0, Qt.UserRole); n = len(D.chosen()); assert n == len(D.items()) - 1
t = time.time(); D.sizes = None; D.pack(); wait(lambda: D.sizes, 150); print("packed", round(time.time() - t, 1), "s", {k: round(v / 1e6, 1) for k, v in D.sizes.items()})
P = out / "levels" / L.name; print(sorted(p.name for p in P.iterdir())); S = zipfile.ZipFile(P / "server.zip"); print(S.read("clientarchives.con").decode(), S.read("serverarchives.con").decode())
con = next(k for k in off.files["objects_server.zip"] if k.endswith(".con")); O = zipfile.ZipFile(P / "objects_server.zip").namelist(); assert con not in O and any("pole_" in k for k in O)
assert (L / "Init.con").exists() and not w.dirty
D.grab().save(str(out / "k2.png")); assert not asked; S.close()
if len(sys.argv) > 3:                       # again, over the old one
    D.sizes = None; D.pack(); wait(lambda: D.sizes, 150); assert len(asked) == 1 and list((out / "backups" / L.name).glob("packed_*/server.zip"))
print("OK"); D.close(); w._confirm_leave = lambda: True; w.close()
