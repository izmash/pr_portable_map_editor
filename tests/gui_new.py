"""Nowa mapa od zera w oknie: teren, obiekty, rozgrywka, niebo, dźwięk, minimapa. Użycie: gui_new.py <pusty folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, gameplay as G, level, minimap as mm, objects as ob, sky as sk, sounds as sd

out = Path(sys.argv[1]); out.mkdir(exist_ok=True); L = out / "levels" / "nowa_mapa"
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.critical = staticmethod(lambda *a, **k: sys.exit(f"błąd zapisu: {a[2]}"))
w = A.MainWindow(); w.show()
def wait(ok, s=40):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "czekanie"
lv = level.blank(L, 513, 2.0, base=20.0); x = np.linspace(-512, 512, 513, dtype=np.float32)
lv.height += 40 * np.exp(-((x[None] - 150) ** 2 + (x[:, None] - 120) ** 2) / 9000); lv.height[:, 60:80] = 8; lv.sea_level = 12
w.set_level(lv, True); O, T, S, M, D = w.ext[:5]; wait(lambda: O.lib is not None)
house = next(k for k in O.lib.usage if "house" in k and (b := O.lib.bounds(k)) and b[1][1] - b[0][1] > 4)
b = O.state(); O.objs = list(O.objs) + [ob.place(lv, O.lib.templates[house].name, i * 40 - 100, -50, 90 * i) for i in range(4)]; O.push(b)
T.make_layer("gpm_cq", "64"); l = T.cur(); g = T.g
for name, m, px, pz, o in (("a", 1, -300, -300, 0), ("b", 2, 300, 300, 0), ("mlyn", 0, -50, -50, 2), ("wzgorze", 0, 150, 120, 3)):
    from dataclasses import replace
    g = replace(g, items=g.items + (G.new_flag(g, lv, l, name, px, pz, m, None if m else o),))
for px, pz in ((-290, -300), (290, 300)):
    f = min((i for i in g.items if i.kind == "C"), key=lambda i: abs(i.pos[0] - px)); g = replace(g, items=g.items + (G.new_spawn(g, lv, l, f, px, pz),))
T.change(g); T.full_area(); print("kontrola:", [p.text for p in T.problems()])
b = S.state(); S.t = (sk.set_sun(S.t[0], 200, 35), *S.t[1:]); S.push(b)
D.change(D.s + (sd.Sound("S_Ambient_1", D.file() or "common/sound/cuckoo.ogg", (0.0, 22.0, 0.0), 60, .5),))
assert w.dirty, "czysta"
assert w.save(), "zapis"
assert not w.dirty, [(type(e).__name__, e.dirty) for e in w.ext] + [w.roads_dirty, w.fields_dirty, lv.dirty, w.new_level]; print(w.statusBar().currentMessage())
M.open(); d = M.dlg; assert d.style.currentIndex() == 0; d.style.setCurrentIndex(1); wait(lambda: d.info.text().startswith("Contours")); d.save(); print(d.info.text()); d.grab().save(str(out / "n1.png")); d.close()
# wczytanie od nowa
n, o, s0, t0, u0 = len(O.objs), T.g, S.t, D.s, T.setup
w.open_level(L); wait(lambda: w.lv is not lv and w.lv is not None)
assert len(O.objs) == n and set(T.g.items) == set(o.items) and T.g.areas == o.areas and D.s == t0 and T.setup == u0
assert abs(sk.sun_angles(S.t[0])[0] - 200) < .1 and not w.dirty, w.dirty
I = (L / "Init.con").read_text("latin-1").lower()
for f in ("staticobjects.con", "ambientobjects.con", "sky.con", "water.con", "gameplayobjects.con"): assert f in I, f
assert (L / "GameModes/gpm_cq/64/GamePlayObjects.con").exists() and (L / "Hud/Minimap/ingameMap.dds").stat().st_size == 2097280
print("ostrzeżenia:", w.lv.warnings); print("OK"); w._confirm_leave = lambda: True; w.close()
