"""Próba okna: rozgrywka na KOPII mapy. Użycie: python tests/gui_game.py <kopia mapy> <folder na zrzuty>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, gameplay as G, ui_game as U

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.show(); V, T = w.view, w.ext[1]

def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents(); time.sleep(.003)
    assert ok(), "czekanie"
def spin(s):
    t = time.time(); wait(lambda: time.time() - t > s)
def shot(n):
    spin(.3); wait(lambda: not V.loading); spin(.1); w.grab().save(str(out / f"{n}.png"))
def g(x, z, h=.6):
    S, ok = V.screen(np.array([[x, float(w.lv.height_at(x, z)) + h, z]], float)); assert ok[0]; return QPoint(*map(int, S[0]))
def click(p, mod=Qt.NoModifier): QTest.mouseMove(V, p); QTest.mouseClick(V, Qt.LeftButton, mod, p); q.processEvents()
def drag(a, b):
    QTest.mouseMove(V, a); QTest.mousePress(V, Qt.LeftButton, Qt.NoModifier, a)
    for k in range(1, 7): QTest.mouseMove(V, a + (b - a) * k / 6); spin(.03)
    QTest.mouseRelease(V, Qt.LeftButton, Qt.NoModifier, b); q.processEvents()
def key(k, mod=Qt.NoModifier): V.setFocus(); QTest.keyClick(V, k, mod); q.processEvents()

w.open_level(L); wait(lambda: w.lv is not None and w.ext[0].lib is not None and len(T.g.items)); V.grid = False
g0 = T.g; w._select_tool("gp"); assert T.cur().name == "aas64"
print("kontrola Fading Reach:", [T.errors.item(i).text() for i in range(T.errors.count())])
V.top_view(); shot("g1_z_gory"); T.errors.grab().save(str(out / "g5_lista.png")); print(T.errors.item(0).foreground().color().name(), T.errors.visualItemRect(T.errors.item(0)), T.errors.viewport().size())
f = next(i for i in T.g.of(T.lid, "C") if "eastvillage1" in i.name); V.look_at(f.pos[0], f.pos[2], 160); spin(.3)
S, _ = V.screen(np.array([[f.pos[0], f.pos[1] + .6, f.pos[2]]])); p = QPoint(*map(int, S[0])); click(p); assert T.sel == ("C", f.name), T.sel
T.s_order.setValue(4); assert T._get().sgid == 411, T._get().sgid; T.s_radius.setValue(80)
drag(p, p + QPoint(60, 20)); assert T._get().pos[0] > f.pos[0] + 5; shot("g2_flaga")
for _ in range(3): w._undo(True)
assert T.g == g0, "cofanie"
# nowy tryb od zera
l = T.make_layer("gpm_skirmish", "16"); V.look_at(-300, -300, 330); spin(.2)
w._select_tool("gpflag")
for name, m, x, z, o in (("baza a", 1, -430, -330, 0), ("baza b", 2, -170, -330, 0), ("mlyn", 0, -330, -260, 2), ("wies", 0, -270, -260, 3)):
    T.n_name.setText(name); T.n_main.setCurrentIndex(m); T.n_order.setValue(o or 2); click(g(x, z))
w._select_tool("gpspawn"); click(g(-425, -320)); drag(g(-175, -320), g(-190, -320))
w._select_tool("gpcar"); T.n_find.setText("ru_jep_tigr"); spin(.1); assert T.n_cars.count(); wait(lambda: not T.thumb.isActive()); drag(g(-420, -345), g(-400, -345)); c = T._get(); assert c.cp == 1 and abs(c.rot[0] - 90) < 15, c
w._select_tool("gparea")
for x, z in ((-470, -390), (-130, -390), (-130, -210), (-470, -210)): click(g(x, z))
key(Qt.Key_Return); assert len(T.g.areas) == len(g0.areas) + 1
shot("g3_nowy_tryb"); print("nowy tryb:", [T.errors.item(i).text() for i in range(T.errors.count())])
# parachute drop: two clicks, then the panel and the end point
w._select_tool("gpdrop"); T.d_team.setCurrentIndex(1); T.d_planes.setValue(3); area = T.sel; click(g(-300, -380)); QTest.mouseMove(V, g(-300, -215)); spin(.1); click(g(-300, -215))
i = T._get(); assert G.is_drop(i) and i.num("maxNrOfObjectSpawned") == 3 and i.num("team") == 2 and 130 < i.num("Distance") < 200, i
w._select_tool("gp"); T.sel = ("O", i.name); T.draw(); T.s_dist.setValue(200); assert T._get().num("Distance") == 200 and abs(T._get().rot[0] - i.rot[0]) < .1
T.s_alt.setValue(300); assert abs(T._over(T._get()) - 300) < 1; T.s_planes.setValue(1); assert T._get().num("minSpawnDelay") == 99999
V.look_at(-320, -300, 900); shot("g6_spadochrony"); V.look_at(-300, -300, 330); spin(.2)
assert not any("arachute" in T.errors.item(k).text() or "paradrop" in T.errors.item(k).text() for k in range(T.errors.count())), [T.errors.item(k).text() for k in range(T.errors.count())]
T.sel = area; T.draw()
w._select_tool("gp"); n = len(T._get().pts); click(g(-300, -210, 1), Qt.ControlModifier); assert len(T._get().pts) == n + 1
d = U.SetupDialog(T); d.f[0].setCurrentIndex(d.f[0].findData("pl")); d.t["64", 1].setValue(444); d.grab().save(str(out / "g4_frakcje.png")); b = T.state(); T.setup, T.modes = d.result_setup(); T.push(b)
keep = T.lid; T._fill_layers(next(q.id for q in T.g.layers if q.name == "aas64")); assert T.b_fix.isVisible(); T.fix(); assert not T.b_fix.isVisible()
assert any(i.name.startswith("cpname_operation_fading_reach_aas64_") for i in T.g.items) and not G.misnamed(T.g, w.lv, T.cur()); T._fill_layers(keep)
want = T.g; assert w.dirty and w.save() and not w.dirty; print(w.statusBar().currentMessage())
r = G.load(w.lv); print([(a, b) for a, b in zip(sorted(r.items, key=lambda i: i.name), sorted(want.items, key=lambda i: i.name)) if a != b][:2], [(a, b) for a, b in zip(r.areas, want.areas) if a != b][:1]); assert set(r.items) == set(want.items) and r.areas == want.areas
t = (L / "GameModes/gpm_skirmish/16/GamePlayObjects.con").read_text("latin-1"); assert "skirmish16_mlyn" in t and "ru_jep_tigr" in t
t = (L / "GameModes/gpm_cq/64/GamePlayObjects.con").read_text("latin-1"); assert "mlyn" not in t
assert G.read_setup((L / "Init.con").read_text("latin-1")).faction[0] == "pl" and "gpm_skirmish" in next((L / "Info").glob("*.desc")).read_text("latin-1")
print("OK"); w._confirm_leave = lambda: True; w.close()
