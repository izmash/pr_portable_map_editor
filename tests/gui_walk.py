"""Próba w oknie: trawa 3D i chodzenie jako żołnierz. Użycie: gui_walk.py <kopia mapy> <folder zrzutów>

Uruchamiać bez innych okien obok: utrata klawiatury kończy chodzenie, tak samo jak u użytkownika."""
import sys, time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bf2map import app as A, walk

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([])
q.setStyle("Fusion")
w = A.MainWindow()
w.resize(1500, 900)
w.show()
V = w.view


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.002)


def shot(n):
    e = time.time()
    spin(0.3)
    while V.loading and time.time() - e < 10:
        spin(0.05)
    spin(0.2)
    V.grabFramebuffer().save(str(out / f"{n}.png"))


w.open_level(src)
t = time.time()
while (w.lv is None or w.ext[0].lib is None) and time.time() - t < 45:
    spin(0.05)
lv = w.lv
assert not w.bar.widgetForAction(w.a_whole["Minimap…"]).isHidden()

# wejście klawiszem C z lotu ptaka: żołnierz staje tam, gdzie patrzy środek
V.setFocus()
V.look_at(-50, 150, 60)
spin(0.3)
grid = V.grid
QTest.keyClick(w, Qt.Key_C)
spin(0.2)
s = V.soldier
assert s and w.a_walk.isChecked() and np.hypot(s.pos[0] + 50, s.pos[2] - 150) < 8, (s, s and s.pos)
assert abs(V.eye[1] - s.pos[1] - 1.47) < 0.05
# marsz z klawisza; skróty okna w tym czasie śpią
p = s.pos.copy()
QTest.keyPress(V, Qt.Key_W)
t = time.time()
spin(1.0)
t = time.time() - t
QTest.keyRelease(V, Qt.Key_W)
d = np.hypot(*(s.pos - p)[[0, 2]])
print("marsz m/s", round(d / t, 2))
assert 1.5 < d / t < 4.3
QTest.keyClick(V, Qt.Key_G)
QTest.keyClick(V, Qt.Key_3)
assert V.grid == grid and w.tool != "road" and V.soldier
shot("1_stoi")
V.repaint()
spin(0.3)
QTest.keyClick(V, Qt.Key_Control)
spin(0.7)
assert s.pose == walk.CROUCH and abs(V.eye[1] - s.pos[1] - 0.95) < 0.02, (s.pose, V.eye[1] - s.pos[1], s.head, s.lift, s.ground, V.soldier is s, w.isActiveWindow(), V.hasFocus())
QTest.keyClick(V, Qt.Key_Z)
spin(0.7)
assert s.pose == walk.PRONE and abs(V.eye[1] - s.pos[1] - 0.37) < 0.02
shot("2_lezy")
QTest.keyClick(V, Qt.Key_Space)
spin(0.7)
assert s.pose == walk.STAND
y = s.pos[1]
QTest.keyClick(V, Qt.Key_Space)
spin(0.25)
assert s.pos[1] > y + 0.5
spin(1)
assert s.ground
QTest.keyClick(V, Qt.Key_Escape)
assert V.soldier is None and not w.a_walk.isChecked() and V.cursor().shape() == Qt.ArrowCursor
assert not lv.dirty

# budynki: przez ściany się nie przechodzi, a do części da się wejść
lib, O = w.ext[0].lib, w.ext[0].objs
houses = [o for o in O if (k := lib.templates.get(o.name.lower())) and "/buildings/" in k.run.lower()]
inside, n = None, 0
for o in houses[:14]:
    V.eye = np.array([o.x, float(lv.height_at(o.x, o.z)) + 1.5, o.z])
    assert V.start_walk(lib, w.meshes.file, w.meshes.anchor)
    s, W = V.soldier, V.soldier.world
    b = lib.bounds(o.name.lower())
    r = float(np.hypot(*np.abs(np.array(b)[:, [0, 2]]).max(0))) + 2
    roof = 0
    for a in np.linspace(0, 2 * np.pi, 6, endpoint=False):
        k = np.array([np.cos(a), np.sin(a)])
        s.place(o.x - k[0] * r, o.z - k[1] * r)
        for i in range(150):
            s.step(1 / 60, k)
            c = W.ceiling(*s.pos[[0, 2]], s.pos[1] + 1.0)
            if s.ground and 2.0 < c - s.pos[1] < 5 and inside is None and np.hypot(s.pos[0] - o.x, s.pos[2] - o.z) < r * 0.6:
                inside = o.name
                V.eye, V.yaw, V.pitch = s.eye, float(np.degrees(np.arctan2(k[0], k[1]))) + 150, 0.0
                shot("3_w_budynku")
        assert np.isfinite(s.pos).all() and s.pos[1] > float(lv.height_at(s.pos[0], s.pos[2])) - 6
        n += 1
    V.stop_walk()
print("budynki", len(houses), "prób", n, "wnętrze:", inside)

# malowanie trawy od razu zmienia kępy
w._select_tool("under")
x, z = -50.0, 150.0
V.eye = np.array([x, float(lv.height_at(x, z)) + 3, z])
count = lambda: sum(len(r) for _, r in V.grass_source.place(V.eye)[1])
a = count()
st, w.mat_list = None, w.mat_list
w.mat_list.setCurrentRow(0)
w.avoid.setChecked(False)
w.radius.setValue(40)
w.invert = False
V.pressed.emit(x, z, Qt.ControlModifier)
V.released.emit()
V.repaint()
b, drawn = count(), sum(g[3] for g in V._grass.values())
w._undo(True)
V.repaint()
print("kęp przed", a, "po usunięciu", b, "narysowanych", drawn, "po cofnięciu", count())
assert b < a * 0.95 and drawn == b and count() == a
w.a_grass.setChecked(False)
assert not V.grass_on
w.a_grass.setChecked(True)
shot("4_trawa_pedzel")
w.grab().save(str(out / "5_okno.png"))
assert w.changed() <= {"undergrowth"}, w.changed()
w.lv.dirty.clear()
print("OK")
w._confirm_leave = lambda: True; w.close()
