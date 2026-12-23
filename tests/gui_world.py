"""Próba okna: dźwięki i minimapa na KOPII mapy. Użycie: python tests/gui_world.py <kopia mapy> <folder na zrzuty>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from bf2map import app as A, sounds as sd

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
w = A.MainWindow(); w.show(); V, T = w.view, w.ext[4]

def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents(); time.sleep(.003)
    assert ok(), "czekanie"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def drag(a, b):
    QTest.mouseMove(V, a); QTest.mousePress(V, Qt.LeftButton, Qt.NoModifier, a)
    for k in range(1, 7): QTest.mouseMove(V, a + (b - a) * k / 6); spin(.03)
    QTest.mouseRelease(V, Qt.LeftButton, Qt.NoModifier, b); q.processEvents()
def at(p):
    S, ok = V.screen(np.array([p], float)); assert ok[0]; return QPoint(*map(int, S[0]))

w.open_level(L); wait(lambda: w.lv is not None and w.ext[0].lib is not None and len(w.ext[0].objs)); V.grid = False
w._select_tool("snd"); s0 = T.s; print("dźwięków:", len(s0)); s = next(x for x in s0 if x.pos and abs(x.pos[0]) < 400 and abs(x.pos[2]) < 400)
V.look_at(s.pos[0], s.pos[2], 260); spin(.3); wait(lambda: not V.loading); spin(.2)
p = at((s.pos[0], max(s.pos[1], float(w.lv.height_at(s.pos[0], s.pos[2])) + 1), s.pos[2]))
drag(p, p + QPoint(70, 0)); assert T.sel == s.name and T._get().pos[0] > s.pos[0] + 5, (T.sel, s)
T.radius.setValue(77); assert T._get().radius == 77; w.grab().save(str(out / "s1.png"))
w._select_tool("sndadd"); T.find.setText("rzeka"); assert T.list.count() > 5
T.play(); spin(2.5); assert T.player.state() == T.player.ProcessState.Running, T.player.readAllStandardError(); T.stop()
c = at((s.pos[0] - 60, float(w.lv.height_at(s.pos[0] - 60, s.pos[2])), s.pos[2])); drag(c, c + QPoint(50, 0)); n = T._get(); assert n.name.startswith("S_Ambient") and n.radius > 8 and "river" in n.file
n0 = len(T.s); T.run_auto({"las": ("common/sound/levelambients/dragon_valley/forest_2.ogg", 60, .4)}); print(w.statusBar().currentMessage())
if len(T.s) != n0: w._undo(True)
T.background(); assert T.s[-1].pos is None
want = T.s; assert w.dirty and w.save() and not w.dirty; print(w.statusBar().currentMessage()); t, r = sd.load(w.lv); assert sorted(r, key=str) == sorted(want, key=str)
w._undo(True); assert w.dirty; w._undo(False); assert not w.dirty
print("OK"); w.close()
