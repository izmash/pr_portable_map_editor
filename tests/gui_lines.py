"""Dym, linie słupów i rurociągi w oknie edytora. Użycie: gui_lines.py <kopia mapy> <folder zrzutów>"""
import sys, time, math
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, objects as ob, ui_objects, wires as W, pipes as P

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "kopie", out / "ustawienia.json", out / "grupy"
QMessageBox.information = staticmethod(lambda *a, **k: None)
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
w = A.MainWindow(); w.resize(1500, 900); w.show()
V, O, T = w.view, w.ext[0], w.ext[7]

def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
def settle():
    t = time.time()
    while V.loading and time.time() - t < 25: spin(.1); V.update()
def shot(n): spin(.25); settle(); spin(.2); w.grab().save(str(out / f"{n}.png"))
def look(x, z, d, pitch=-40, yaw=20):
    V.yaw, V.pitch = float(yaw), float(pitch); V.eye = np.array([x, float(w.lv.height_at(x, z)) + 3, z]) - V._axes()[2] * d; V.update(); spin(.05)
def at(x, z):
    S, ok = V.screen(np.array([[x, float(w.lv.height_at(x, z)), z]])); assert ok[0], (x, z); return QPoint(*map(int, S[0]))
def click(x, z):
    p = at(x, z); QTest.mouseMove(V, p); spin(.04); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p); spin(.05)
def key(k, mod=Qt.NoModifier): V.setFocus(); QTest.keyClick(V, k, mod); spin(.05)
def ms(n=20):
    t = time.time()
    for _ in range(n): V.repaint(); q.processEvents()
    return (time.time() - t) / n * 1000

w.open_level(lvl) if hasattr(w, "open_level") else w._load(lvl)
until(lambda: w.lv is not None and O.lib is not None); spin(.5)
# 1. dym
smoke = [o for o in O.objs if o.name.lower().startswith("ambstat")]
print("efekty na mapie:", len(smoke), sorted({o.name for o in smoke}))
w._select_tool("obj")
s = smoke[0]; V.yaw, V.pitch = 30., -8.; V.eye = np.array([s.x, s.y + 5, s.z]) - V._axes()[2] * 28; V.update(); shot("1_dym")
assert V._fx.n and V._fx_seen, "nie widać dymu"
a = V.grabFramebuffer(); spin(.5); b = V.grabFramebuffer(); assert a != b, "dym stoi"
on = ms(); w.a_fx.setChecked(False); spin(.05); assert not V._fx_seen; off = ms(); w.a_fx.setChecked(True); print(f"klatka z dymem {on:.1f} ms, bez {off:.1f} ms, cząstek {len(V._fx.frame(500, V.eye))}")
w._select_tool("objadd"); assert O.choose("ambStat_OnlySmoke"); until(lambda: not O.thumb.isActive(), 10); shot("2_obrazek_efektu")
# 2. słupy: najbardziej płaskie wolne miejsce
R = np.random.default_rng(3); X = np.array([(o.x, o.z) for o in O.objs]); best = None
for x, z in R.uniform(-w.lv.half * .7, w.lv.half * .7, (900, 2)):
    G = np.array([float(w.lv.height_at(x + i, z + j)) for i in (-110, 0, 110) for j in (-60, 0, 60)]); d = np.hypot(*(X - (x, z)).T)
    c = np.ptp(G) + .5 * (d < 100).sum() + (50 if G.min() < w.lv.sea_level + 1 else 0)
    if best is None or c < best[0]: best = c, x, z
_, x, z = best; print("miejsce", best); w.a_trees.setChecked(False)
w._select_tool("objpoles"); spin(.2); n = len(O.objs)
T.pole.setCurrentIndex(T.pole.findData("cablepole_v2")); look(x, z, 190, -48, 0); 
for p in ((x - 100, z - 30), (x + 10, z - 25), (x + 85, z + 45)): click(*p)
QTest.mouseMove(V, at(x + 90, z + 47)); spin(.4); shot("3_slupy_podglad"); print(T.info.text())
key(Qt.Key_Return); new = O.objs[n:]; print("słupy:", w.statusBar().currentMessage()); assert len(new) > 8
poles = [o for o in new if T.kit.pole(o.name)]; mid = poles[len(poles) // 2]
V.yaw, V.pitch = 60., -4.; V.eye = np.array([mid.x, mid.y + 8, mid.z]) - V._axes()[2] * 9; V.update(); shot("4_mocowanie")
look(x, z, 120, -12, 10); shot("5_linia")
# podłączenie do istniejącego słupa
m = len(O.objs); e = poles[-1]; look(e.x, e.z, 150, -50, 0); click(e.x, e.z); click(e.x + 5, e.z + 38); QTest.mouseMove(V, at(e.x + 6, e.z + 38)); spin(.3)
key(Qt.Key_Return); more = O.objs[m:]; assert sum(T.kit.pole(o.name) is not None for o in more) == 1, [o.name for o in more]
key(Qt.Key_Z, Qt.ControlModifier) if q.focusWindow() else w.a_undo.trigger(); spin(.1); assert len(O.objs) == m
# 3. rury
w._select_tool("objpipes"); spin(.2)
for i, (k, h) in enumerate((("wpipe", 60), ("pipeline", 170), ("vent", 60))):
    j = T.kind.findData(k)
    if j < 0: continue
    T.kind.setCurrentIndex(j); T.valve.setValue(20 if k == "wpipe" else 0); r = h / 60; dz = {"wpipe": -50, "pipeline": 20, "vent": -20}[k]; n = len(O.objs)
    look(x, z + dz, h * 1.1, -45, 0)
    for p in ((x - 28 * r, z + dz - 6 * r), (x + 4 * r, z + dz - 6 * r), (x + 6 * r, z + dz + 12 * r)): click(*p)
    QTest.mouseMove(V, at(x + 28 * r, z + dz + 14 * r)); spin(.4); shot(f"6_{k}_podglad"); click(x + 28 * r, z + dz + 14 * r); key(Qt.Key_Return)
    new = O.objs[n:]; print(k, len(new), w.statusBar().currentMessage(), T.info.text().split("\n")[1:]); assert len(new) > 4
    look(x + 5 * r, z + dz, h * .45, -18, -25); shot(f"7_{k}")
    if k == "wpipe":                           # przedłużenie od wolnego końca
        E = P.open_ends(new, k); e = max(E, key=lambda e: e[0][0])[0]; n = len(O.objs); look(e[0], e[2], 50, -50, 0)
        S, _ = V.screen(np.array([[e[0], float(w.lv.height_at(e[0], e[2])), e[2]]])); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, QPoint(*map(int, S[0]))); spin(.1); assert T.start is not None
        click(e[0] + 14, e[2]); key(Qt.Key_Return); assert len(P.open_ends(O.objs[n - len(new):], k)) == 2, "przedłużenie nie łączy się"
# 4. zapis i ponowne otwarcie
total = len(O.objs); assert w.save() is not False; spin(.3)
_, objs = ob.parse((lvl / "StaticObjects.con").read_bytes().decode("latin-1")); assert len(objs) == total, (len(objs), total)
text = (lvl / "StaticObjects.con").read_text("latin-1").lower(); assert "cables_v2_1x" in text and "run /objects/staticobjects/pr/common/cables_v2/" in text
print("OK, obiektów", total); w.close()
