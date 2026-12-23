"""Próba okna: ruchome obiekty na KOPII mapy. Użycie: python tests/gui_mech.py <kopia mapy> <folder na zrzuty> [folder Vadso do odczytu]"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from bf2map import app as A, mechanisms as me, objects as ob

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O, T = w.view, w.ext[0], w.ext[5]

def wait(ok, s=40):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.003)
    assert ok(), "czekanie"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def shot(n, crop=False):
    spin(.15); wait(lambda: not V.loading); spin(.15); (V.grabFramebuffer() if crop else w.grab()).save(str(out / f"{n}.png"))
def at(p):
    S, ok = V.screen(np.array([p], float)); assert ok[0]; return QPoint(*map(int, S[0]))
def click(p, mod=Qt.NoModifier): QTest.mouseMove(V, p); QTest.mouseClick(V, Qt.LeftButton, mod, p); q.processEvents()
def cam(x, z, d, yaw=0, pitch=-15, h=1.5):
    V.yaw, V.pitch = yaw, pitch; y = float(w.lv.height_at(x, z)) + h; V.eye = np.array([x, y, z]) - V._axes()[2] * d; V.update(); spin(.2)

w.open_level(L); wait(lambda: w.lv is not None and O.lib is not None and len(O.objs)); V.grid = False
lv = w.lv
def flat():                                                # sucha, płaska łąka bez obiektów i drzew w zasięgu 25 m
    P = np.array([o.pos for o in O.objs])[:, [0, 2]]; r = np.random.default_rng(2); best = None
    for x, z in r.uniform(-700, 700, (4000, 2)):
        gx, gz = np.meshgrid(np.linspace(x - 6, x + 28, 9), np.linspace(z - 20, z + 6, 7)); h = lv.height_at(gx.ravel(), gz.ravel())
        d = np.hypot(*(P - (x + 9, z)).T).min(); s = float(np.ptp(h))
        if d > 25 and h.min() > lv.sea_level + 1 and (best is None or s < best[0]): best = s, x, z
    return best
s_, X, Z = flat(); print("łąka", round(s_, 2), round(X), round(Z))
n0 = len(O.objs); b = O.state(); y = lambda x, z: float(lv.height_at(x, z))
lo = lambda n: -float(O.lib.bounds(n)[0][1])
def put(n, x, z, yaw=0, up=0): O.objs = O.objs + [ob.Obj(O.lib.templates[n].name, x, y(x, z) + lo(n) + up, z, yaw)]
put("gate_boom", X, Z, 90); put("bunker_door2", X + 8, Z); put("w_gate_01", X + 13, Z); put("xp1_airtower_elevator", X + 18, Z); O.push(b); O.refresh()
cam(X + 9, Z, 17, 0, -14); wait(lambda: not V.loading); shot("m0", True)
def convert(n):
    w._select_tool("mechadd"); o = next(o for o in O.objs if o.name.lower() == n and abs(o.z - Z) < 1); x = O.lib.bounds(n)
    c = np.array(o.pos) + ob.rotation(o.yaw, 0, 0) @ np.array([(x[0][0] + x[1][0]) / 2, x[1][1] - .06 if n == "gate_boom" else (x[0][1] + x[1][1]) / 2, (x[0][2] + x[1][2]) / 2]); click(at(c)); m = T.g.mover(T.m); assert m and m.model.lower() == n, (n, m, w.statusBar().currentMessage()); return m
m = convert("gate_boom"); assert m.kind == me.TURN and any(m.pivot) and len(O.objs) == n0 + 3; shot("m1")
T.deg.setValue(60); m = T.g.mover(T.m); assert T.center(m, 1)[1] > T.center(m)[1] + 1 and abs(m.travel - 60) < .1 and abs(m.time - 5) < .05
T.mode.setCurrentIndex(1); T.mode.activated.emit(1); T.wait.setValue(4); assert T.g.mover(T.m).cycles == 2
w._select_tool("mechbtn"); click(at((X + 2, y(X + 2, Z - 3), Z - 3))); k = T.g.button(T.b); assert k and k.targets == (m.name,) and k.pause == 15 and len(O.objs) == n0 + 4, k
print("przycisk", k.pos, O.objs[-1])
convert("bunker_door2"); g = convert("w_gate_01"); assert g.kind == me.TURN and T.tool == "mech"
e = convert("xp1_airtower_elevator"); assert e.ride and e.kind == me.MOVE
T.dist.setValue(6); shot("m2"); T.play(); spin(2.2); shot("m3"); f = time.time(); N = 0
while time.time() - f < 1: V.repaint(); q.processEvents(); N += 1
print("klatki w ruchu:", N); T.stop()
w._select_tool("mechbtn"); d = T.g.mover(next(m.name for m in T.g.movers if m.model == "bunker_door2")); click(at(T.center(e) + (0, 0, -2)));  # przycisk na ścianie windy
k2 = T.g.button(T.b); assert k2 and k2.name != k.name, w.statusBar().currentMessage(); print("na ścianie", k2.pos); cam(k2.pos[0], k2.pos[2], 2.2, 0, -5, k2.pos[1] - y(k2.pos[0], k2.pos[2])); shot("m4", True)
i = next(i for i in range(T.links.count()) if T.links.item(i).data(Qt.UserRole) == d.name); T.links.item(i).setCheckState(Qt.Checked); spin(.1)
assert set(T.g.button(k2.name).targets) == {e.name, d.name}
g1 = T.g; o1 = O.state(); w._select_tool("mech"); T.b = k2.name; T.m = None; T.delete(); assert not T.g.button(k2.name) and len(O.objs) == len(o1) - 1; w._undo(True); assert T.g == g1 and O.state() == o1
print("kontrola:", [p.text for p in T.problems()])
assert w.dirty and w.save() and not w.dirty; print(w.statusBar().currentMessage())
t, r = me.load(lv); assert r == T.g and len(r.movers) == 4 and len(r.buttons) == 2 and r.mover(m.name).own
want = T.g; w.open_level(L); wait(lambda: w.lv is not lv and w.lv is not None); assert T.g == want and not w.dirty; cam(X + 9, Z, 17, 0, -14); shot("m5", True)
if len(sys.argv) > 3:
    w.open_level(Path(sys.argv[3])); wait(lambda: w.lv.name == Path(sys.argv[3]).name); w._select_tool("mech"); T.b = "Triggerable_elevatorSwitch"; p = T.g.button(T.b).pos; V.yaw, V.pitch = 60, -10; V.eye = np.array(p) - V._axes()[2] * 9; V.update(); shot("v1"); assert len(T._playing()) > 4; T.play(); spin(1.2); shot("v2", True); T.stop(); assert not w.dirty
print("OK"); w.close()
