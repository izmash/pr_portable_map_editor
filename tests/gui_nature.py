"""Skrzyżowania, okopy, kratery i roślinność w oknie edytora. Użycie: gui_nature.py <kopia mapy> <folder zrzutów>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, growth, junctions, roads

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS = out / "kopie", out / "settings.json"
q = QApplication([])
q.setStyle("Fusion")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
QMessageBox.critical = staticmethod(lambda *a, **k: print("BŁĄD:", a[1:]))
w = A.MainWindow()
w.show()


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.004)


def shot(n):
    spin(0.15)
    w.grab().save(str(out / f"{n}.png"))


def drag(path, mods=Qt.NoModifier, hold=0.25):
    P = [QPoint(*p) for p in path]
    QTest.mouseMove(w.view, P[0])
    QTest.mousePress(w.view, Qt.LeftButton, mods, P[0])
    for p in P:
        QTest.mouseMove(w.view, p)
        spin(hold)
    QTest.mouseRelease(w.view, Qt.LeftButton, mods, P[-1])
    spin(0.05)


def at(x, z):
    """Piksel, w którym widać punkt terenu."""
    v = w.view
    p = v._mvp() @ np.array([x, float(w.lv.height_at(x, z)), z, 1])
    return QPoint(round((p[0] / p[3] + 1) * v.width() / 2), round((1 - p[1] / p[3]) * v.height() / 2))


def click(x, z, mods=Qt.NoModifier):
    QTest.mouseMove(w.view, at(x, z))
    spin(0.03)
    QTest.mouseClick(w.view, Qt.LeftButton, mods, at(x, z))
    spin(0.05)


def pull(a, b, mods=Qt.NoModifier):
    drag([(at(*a).x(), at(*a).y()), (at(*b).x(), at(*b).y())], mods, 0.1)


w.open_level(lvl)
t = time.time()
while w.lv is None and time.time() - t < 30:
    spin(0.05)
print("wczytanie", round(time.time() - t, 1), "s, drogi:", len(w.roads), "zmieniona:", w.dirty)
lv, V = w.lv, w.view
arr = lambda: {k: getattr(lv, k).copy() for k in ("height", "color", "weights", "over", "under")}
same = lambda a: [k for k in a if not (a[k] == getattr(lv, k)).all()]
A0 = arr()

# --- skrzyżowania
w._select_tool("junction")
V.look_at(-300, -700, 420)
shot("1_przed_skrzyzowaniami")
t0 = time.time()
w.all_junctions()
print("skrzyżowania:", len(w.junctions), round(time.time() - t0, 1), "s |", w.statusBar().currentMessage())
if w.junctions:
    j = w.junctions[0]
    V.look_at(j.x, j.z, 60)
    shot("2_skrzyzowanie_z_gry")
w._select_tool("road")
w.road_now.setChecked(True)
w.road_type.setCurrentIndex(w.road_type.findData("paved1lane"))
V.look_at(-300, -700, 260)
spin(0.1)
n = len(w.junctions)
for P in ([(-400, -720), (-300, -700), (-200, -690)], [(-310, -800), (-300, -700), (-280, -620)]):
    for p in P:
        click(*p)
    QTest.keyClick(V, Qt.Key_Return)
print("nowe drogi zrobiły skrzyżowań:", len(w.junctions) - n)
V.look_at(-302, -702, 45)
shot("3_nowe_skrzyzowanie")
w._select_tool("junction")
j = w.junctions[-1]
click(j.x, j.z)
print("zaznaczone:", w.junc_sel == j)
w.junc_radius.setValue(12)
print("promień po zmianie:", w.junctions[-1].radius, "kształt jest:", w.junctions[-1] in w._junction_shapes())
shot("4_promien_12")
t0 = time.time()
w._draw_roads()
print("odświeżenie dróg:", round(time.time() - t0, 2), "s")

# --- cięcie, okop, kratery
V.look_at(-60, -700, 130)
trees = lv.over.copy()
w._select_tool("cut")
w.radius.setValue(2)
h = lv.height.copy()
pull((-110, -740), (-60, -745))
print("cięcie, najgłębiej:", round(float((h - lv.height).max()), 2))
for i, (pat, z) in enumerate((("zigzag", -715), ("traverse", -685), ("straight", -660))):
    w._select_tool("trench")
    w.tr_pattern.setCurrentIndex(w.tr_pattern.findData(pat))
    for x in (-110, -60, -10):
        click(x, z + (4 if x == -60 else 0))
    if not i:
        shot("5_rysowanie_okopu")
    QTest.keyClick(V, Qt.Key_Return)
    print(pat, w.statusBar().currentMessage())
shot("6_okopy")
V.look_at(-60, -712, 28)
shot("6b_okop_blisko")
V.look_at(60, -700, 110)
w._select_tool("crater")
w.radius.setValue(25)
drag([(at(30, -700).x(), at(30, -700).y()), (at(60, -690).x(), at(60, -690).y()), (at(90, -705).x(), at(90, -705).y())], hold=0.1)
print("lejów:", len(w.craters.done))
shot("7_kratery")
V.look_at(60, -697, 40)
shot("7b_kratery_blisko")

print("drzewa usunięte z okopów i lejów:", int((trees != lv.over).sum()), "punktów")
w.a_trees.setChecked(False)
shot("7c_bez_drzew")
V.look_at(-60, -712, 60)
shot("7d_okopy_bez_drzew")
w.a_trees.setChecked(True)

# --- roślinność
w._select_tool("over")
print("zestawy drzew:", [m.name for m in w.growth["over"].mats], "trawy:", [m.name for m in w.growth["under"].mats])
V.look_at(-300, -700, 300)
spin(1)
shot("8_drzewa_przed")
lib = growth.library(w.mod / "levels", "over")
src = next(m for l, m in lib if l == "fields_of_kassel" and m.name.lower() == "woods")
w._change_plants(lambda g, st: growth.add(g, src) and None, 99)
print("dodany:", w._mat().name, w._mat().id)
w.radius.setValue(60)
a = lv.over.copy()
drag([(at(-380, -760).x(), at(-380, -760).y()), (at(-300, -700).x(), at(-300, -700).y()), (at(-230, -640).x(), at(-230, -640).y())], hold=0.1)
print("pomalowanych punktów:", int((lv.over != a).sum()))
shot("9_drzewa_po")
V.look_at(-302, -702, 70)
shot("9b_drzewa_przy_drodze")
count = lambda: sum(len(v) for v in w.forest.place(lv, w.growth["over"], w.meshes).values())
n0 = count()
print("even density off on an old map:", not lv.even and not w.even.isChecked(), "| trees:", n0)
w.even.click()
spin(8)
print("even density on:", lv.even, "| trees:", count(), "| painted map as before:", all(m.id < 16 and not m.name.endswith("_fill") for m in w.growth["over"].mats), "|", w.statusBar().currentMessage())
shot("9c_even")
w._select_tool("under")
w.mat_list.setCurrentRow(0)
print("grass clumps, even:", sum(len(r) for _, r in V.grass_source.place(np.array([-300, float(lv.height_at(-300, -700)) + 2, -700]))[1]))
V.look_at(-300, -700, 300)
w.radius.setValue(40)
if w._mat():
    pull((-300, -800), (-220, -790))
shot("10_trawa")
d = A.PlantsDialog(w, "over", src, w.meshes.names())
assert d.types() == src.types, (d.types(), src.types)
d.show()
spin(0.2)
d.grab().save(str(out / "11_rosliny.png"))
d.close()
# grid and texture of grass
P = growth.Mat("test", 9, [("stone", {"Mesh": "smallrocks03", "Texture": "ME_genrock01", "Density": "0.01"}),
                           ("blade", {"Mesh": "HEXAGON", "Texture": "own_missing", "Density": "0.2"}), ("planes", {"Texture": "cattails2", "CrossSize": "1 2"})])
d = A.PlantsDialog(w, "under", P, [])
got = [x for _, x in d.types()]
assert all({k: x.get(k) for k in ("Mesh", "Texture", "CrossSize")} == {k: y.get(k) for k in ("Mesh", "Texture", "CrossSize")} for x, (_, y) in zip(got, P.types)), got
mesh, tex = (d.table.cellWidget(0, c) for c in (1, 2))
print("grids", mesh.count(), "textures", tex.count(), "| usual of smallrocks03:", w.plants.usual("smallrocks03"))
assert mesh.count() > 40 and tex.count() > 60


def pick(box, name):
    i = box.findData(name)
    assert i >= 0, name
    box.setCurrentIndex(i)
    box.activated.emit(i)


pick(tex, "Rocks"), pick(mesh, "ME_genrock03")
assert tex.value() == "Rocks"                               # PR maps use it with this grid too
pick(mesh, "deadgrass")
assert tex.value() == "deadgrass", tex.value()              # a picture of rocks does not suit grass
pick(tex, "fieldgrass"), pick(mesh, "hexagon")
assert tex.value() == "fieldgrass" and d.types()[0][1]["Mesh"] == "hexagon"
pick(mesh, "")
assert "Mesh" not in d.types()[0][1] and d.types()[0][1]["Texture"] == "fieldgrass"
pick(mesh, "thistle")
d.add()
assert d.types()[-1][1]["Mesh"] == "hexagon" and d.types()[-1][1]["Texture"] == "grass_mix3"
d.show()
for box, n in ((mesh, "grid"), (tex, "texture")):
    box.showPopup()
    box.view().setCurrentIndex(box.model().index(20, 0))
    box.highlighted.emit(20)
    t0 = time.time()
    while (w.plants.want or time.time() - t0 < .5) and time.time() - t0 < 15:
        spin(.05)
    assert not w.plants.want
    box.highlighted.emit(20)
    spin(.2)
    box.view().window().grab().save(str(out / f"11_{n}_list.png")), box.tip.grab().save(str(out / f"11_{n}_big.png"))
    print(n, box.tip_text.text())
    box.hidePopup()
d.grab().save(str(out / "11_grass_plants.png"))
d.close()
d = A.LibraryDialog(w, "under", growth.library(w.mod / "levels", "under"))
d.show()
spin(0.2)
d.grab().save(str(out / "12_biblioteka.png"))
d.close()

# --- cofanie i zapis
now, js, rs = arr(), list(w.junctions), list(w.roads)
for _ in range(40):
    w._undo(True)
print("po cofnięciu inne:", same(A0), "skrzyżowań:", len(w.junctions), "dróg:", len(w.roads))
for _ in range(40):
    w._undo(False)
print("po ponowieniu inne:", same(now), w.junctions == js, len(w.roads) == len(rs))
t0 = time.time()
print("zapis:", w.save(), round(time.time() - t0, 1), "s |", w.statusBar().currentMessage(), "| zmieniona:", w.dirty)
print("wczytane z pliku:", junctions.load_state(lv) == w.junctions, "wpis w Init:", not junctions.hook_missing(lv))
fresh = A.level.load(lvl)
g = growth.load(fresh)
text = (lvl / "Overgrowth" / "Overgrowth.con").read_text("latin-1")
print("filling sets in the file:", text.count("_fill "), "even after loading:", fresh.even)
print("rośliny z pliku:", bool((fresh.over == lv.over).all()), bool((fresh.under == lv.under).all()), g["over"].mats == w.growth["over"].mats)
worst = 0
for f in (lvl / "Roads").glob("*_compiled.mesh"):
    if not (f.stem.startswith("skrz") or f.stem.startswith("road_")):
        continue
    m = roads.parse_mesh(f.read_bytes())
    W = m.verts[:, :3] + m.pos
    if len(W):
        worst = max(worst, float(np.abs(W[:, 1] - roads.surface(lv, W[:, 0], W[:, 2])).max()))
print("siatki na terenie, błąd [m]:", round(worst, 4))
t0 = time.time()
print("drugi zapis bez zmian:", w.save(), round(time.time() - t0, 1), "s |", w.statusBar().currentMessage())
w._select_tool("raise")
V.look_at(-300, -700, 300)
t0 = time.perf_counter()
for i in range(60):
    V.yaw += 1
    V.repaint()
    q.processEvents()
print("klatki/s z drzewami:", round(60 / (time.perf_counter() - t0)))
w._confirm_leave = lambda: True; w.close()
