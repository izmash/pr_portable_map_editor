"""Detal i drogi w oknie edytora, prawdziwymi zdarzeniami myszy. Użycie: gui_roads.py <kopia mapy> <folder zrzutów>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, roads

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
V.look_at(-540, 600, 230)
shot("1_istniejace_drogi")
V.look_at(-300, -700, 28)
shot("2_detal_z_bliska")
w._mode(4)
shot("2b_sam_kolor")
w._mode(0)

w0, c0, h0 = lv.weights.copy(), lv.color.copy(), lv.height.copy()
w._select_tool("layer")
w.layer_list.setCurrentRow(4)
w.paint_what.setCurrentIndex(1)
w.radius.setValue(4)
w.strength.setValue(100)
pull((-306, -700), (-296, -698))
print("tylko detal: warstwa zmieniona", bool((lv.weights != w0).any()), "kolor bez zmian", bool((lv.color == c0).all()))
shot("3_malowanie_detalem")
w.layer_list.setCurrentRow(1)
click(-303, -700, Qt.ControlModifier)
print("pipeta detalu wybrała warstwę 5:", w.layer_list.currentRow() == 4)
w._undo(True)
w.slope_on.setChecked(True)
w.layer_list.setCurrentRow(0)
QTest.mouseClick(w.everywhere, Qt.LeftButton)
print(w.statusBar().currentMessage(), "| kolor bez zmian", bool((lv.color == c0).all()))
w.slope_on.setChecked(False)
w._undo(True)
print("cofnięcie detalu:", bool((lv.weights == w0).all()))

w._select_tool("road")
k = w.road_type.findData("dirt_road_dry")
w.road_type.setCurrentIndex(k)
V.look_at(-300, -700, 260)
spin(0.1)
P = [(-400, -720), (-340, -680), (-290, -730), (-230, -690)]
for p in P[:-1]:
    click(*p)
QTest.mouseMove(V, at(*P[-1]))
shot("4_rysowanie_drogi")
click(*P[-1])
QTest.keyClick(V, Qt.Key_Return)
r = w.roads[-1]
print("nowa droga:", r.name, r.template, [tuple(round(v) for v in p) for p in r.pts], "|", w.statusBar().currentMessage())
print("terrain untouched:", bool((lv.height == h0).all()), "ground untouched:", bool((lv.weights == w0).all()))
shot("5_nowa_droga")
V.look_at(-320, -700, 45)
shot("5b_nowa_droga_blisko")
V.look_at(-300, -700, 260)
w._select_tool("roadedit")
w.road_list.setCurrentRow(0)
click(*roads.curve(r.ctrl, 1)[0][30])
print("klik wybiera drogę:", w._road() is r)
pull(P[1], (-345, -650))
print("punkt przeciągnięty:", [round(v) for v in w._road().pts[1]])
pull(roads.curve(w._road().ctrl, 1)[0][-30], (-255, -670), Qt.ControlModifier)
print("punktów po dodaniu:", len(w._road().pts))
shot("6_poprawianie")
click(*w._road().pts[3], Qt.ControlModifier)
print("punktów po usunięciu:", len(w._road().pts))
b = w._road()
click(*b.pts[1])
g = V.gizmo
print("point selected:", w.road_pt == 1, g is not None, "|", w.pt_info.text())
y0 = float(lv.height_at(*b.pts[1]))
S, _ = V.screen(g.shapes()["y"])
top = QPoint(*np.rint(S[1]).astype(int).tolist())
drag([(top.x(), top.y()), (top.x(), top.y() - 15), (top.x(), top.y() - 30)])
b = w._road()
print("raised with the arrow:", b.raised, round(b.high[1] - y0, 1), "m, xz same:", b.pts[1] == w._road().pts[1], "terrain untouched:", bool((lv.height == h0).all()))
shot("6b_point_in_the_air")
w.pt_high.setValue(y0 + 6)
print("typed height:", round(w._road().high[1] - y0, 2), "|", w.pt_info.text(), "|", w.road_list.currentItem().text())
S, _ = V.screen(g.shapes()["x"])
a, c = (QPoint(*np.rint(k).astype(int).tolist()) for k in S)
drag([(c.x(), c.y()), (c.x() + 12, c.y()), (c.x() + 25, c.y())])
print("moved along x:", round(w._road().pts[1][0] - b.pts[1][0], 1), "z same:", abs(w._road().pts[1][1] - b.pts[1][1]) < 1e-6, "height kept:", w._road().high[1] == w.pt_high.value())
shot("6c_point_moved")
w._undo(True)
print("undo of the move:", w._road().pts[1] == b.pts[1])
QTest.keyClick(V, Qt.Key_Return)
b = w._road()
print("Enter fits the terrain:", round(float(lv.height_at(*b.pts[1])) - y0, 1), "waiting:", b.raised, "|", w.statusBar().currentMessage())
print("ground painted:", bool((lv.weights != w0).any()))
shot("6d_terrain_fitted")
w._undo(True)
print("undo:", w._road().raised, bool((lv.height == h0).all()))
w.b_slope.click()
q_ = w._road()
w._undo(True); k = len(w._road().pts); w.road_pt = 1; w._draw_roads(); w._point_panel(); assert w.b_delpt.isEnabled()
QTest.keyClick(V, Qt.Key_Delete); print("Delete takes away the point:", k, "->", len(w._road().pts)); assert len(w._road().pts) == k - 1 and w.road_pt is None
w._undo(True); assert len(w._road().pts) == k; w.b_slope.click()
print("even slope:", [round(v, 1) for v in q_.high])
w._undo(True)
w.road_terrain()
n = len(w.roads)
w.road_list.setCurrentRow(3)
name = w._road().name
QTest.keyClick(V, Qt.Key_Delete)
print("usunięta", name, len(w.roads) == n - 1)
for _ in range(9):
    w._undo(True)
print("cofnięcie wszystkiego:", bool((lv.height == h0).all() and (lv.color == c0).all() and (lv.weights == w0).all()),
      len(w.roads), "drogi jak w pliku:", not w.roads_dirty)
for _ in range(9):
    w._undo(False)
t0 = time.time()
print("zapis:", w.save(), round(time.time() - t0, 1), "s |", w.statusBar().currentMessage(), "| zmieniona:", w.dirty)
b = roads.load_state(lv)
print("ponowne wczytanie zgodne:", len(b), all(np.allclose(x.ctrl, y.ctrl, atol=2e-3) for x, y in zip(
    sorted(b, key=lambda r: r.name), sorted(w.roads, key=lambda r: r.name))), name in {r.name for r in b})
m = roads.parse_mesh((lvl / "Roads" / "road_1_compiled.mesh").read_bytes())
W = m.verts[:, :3] + m.pos
print("siatka na terenie, błąd [m]:", round(float(np.abs(W[:, 1] - roads.surface(lv, W[:, 0], W[:, 2])).max()), 4))
t0 = time.perf_counter()
for i in range(60):
    V.yaw += 1
    V.repaint()
    q.processEvents()
print("klatki/s:", round(60 / (time.perf_counter() - t0)))
w._confirm_leave = lambda: True; w.close()
