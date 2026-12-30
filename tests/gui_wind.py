"""Sway and ambient sounds in the window. Usage: gui_wind.py <copy of a map> <folder>"""
import faulthandler
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, grass, ui_ambient

faulthandler.dump_traceback_later(110, exit=True)
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "bk"
A.SETTINGS.unlink(missing_ok=True)
q = QApplication([])
q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a: (print("ERROR", a[-1]), sys.exit(1)))
w = A.MainWindow()
w.a_auto.setChecked(False)
w.resize(1500, 900), w.show(), w.activateWindow()
V, O, D = w.view, w.ext[0], w.ext[4]


def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents()
        time.sleep(.004)
    return ok()


def pause(s):
    wait(lambda: False, s)


def image():
    a = V.grabFramebuffer()
    return np.frombuffer(a.constBits(), np.uint8).reshape(a.height(), a.width(), 4)[..., :3].astype(int)


def moving():
    a = image()
    pause(.5)
    return float((np.abs(image() - a).max(2) > 12).mean())


count = [0]
draw = V._draw_grass                                     # called once in every frame
V._draw_grass = lambda m: (count.__setitem__(0, count[0] + 1), draw(m))
print("window really active:", w.isActiveWindow())
pause(.3)
V.isActiveWindow = lambda: False                         # another program is in front: no redrawing


def frames(s=1.5):
    count[0] = 0
    pause(s)
    return count[0] / s


assert wait(lambda: O.lib is not None)
w.open_level(src)
assert wait(lambda: w.lv is not None and V.grass_source is not None)
w._select_tool("under")
w.a_fx.setChecked(False)
V.brush_visible = False
# a place with a lot of grass
lv = w.lv
n, step = grass.grid(lv.under, lv)
j, i = np.argwhere(lv.under > 0)[len(np.argwhere(lv.under > 0)) // 2]
x, z = i * step - lv.half, j * step - lv.half
V.eye = np.array([x, float(lv.height_at(x, z)) + 1.5, z])
V.pitch = -8.0
V.update()
print("loaded", wait(lambda: V._tree_data and not V.loading and not V._ready, 40), V.loading)
pause(1)
f = frames()
print("in the background: frames/s %.1f, loading %d, trees %s" % (f, V.loading, bool(V._tree_data)))
assert f < 2
V.isActiveWindow = lambda: True                          # somebody may be working on the computer during the test
ui_ambient.QApplication = type("Q", (), {"activeWindow": staticmethod(lambda: w)})
assert not w.a_gusts.isChecked() and not V.gusts_on and w.sway_trees.isEnabled()      # as in PR until somebody turns the experiment on
for on in (False, True):
    w.a_sway.setChecked(on)
    pause(.3)
    print("sway", on, "moving pixels %.4f" % moving(), "frames/s %.0f" % frames())
w.grab().save(str(out / "grass.png"))
w.a_sway.setChecked(False)
pause(.3)
still, idle = moving(), frames()
w.a_sway.setChecked(True)
pause(.3)
low, busy = moving(), frames()
w.sway.setValue(1.0)
pause(.3)
high = moving()
assert still == 0 and idle < 2, (still, idle)
assert low > 0 and high > low * 1.3 and 15 < busy < 40, (low, high, busy)
assert w.changed() == {"undergrowth"}
w._undo(True)
assert w.sway.value() == .1 and grass.head(w.growth["under"], "SwayScale", 0) == .1
w._undo(False)
assert w.sway.value() == 1.0
# bushes and trees placed as objects, then overgrowth
w._select_tool("over")
names = [o.name for o in O.objs]
veg = next((o for o in O.objs if "vegitation" in str(getattr(O.lib.templates.get(o.name.lower()), "con", "")).lower()), None)
print("plant object:", veg and veg.name)
w.a_grass.setChecked(False), w.a_trees.setChecked(False)
if veg:
    V.look_at(veg.x, veg.z, 14)
    wait(lambda: not V.loading, 20)
    pause(.5)
    print("moving pixels of objects %.4f" % moving(), "seen", V._sway_seen)
    w.grab().save(str(out / "bush.png"))
w.a_trees.setChecked(True)
assert wait(lambda: V._tree_data, 30)
name, T = max(((k, v) for k, v in V._tree_data.items() if len(v)), key=lambda k: len(k[1]))
V.look_at(float(T[0, 0]), float(T[0, 1]), 25)
V.objects_on = False
pause(1)
a = moving()
w.sway_trees.setChecked(True)
pause(.3)
b = moving()
print("overgrowth %.4f -> %.4f" % (a, b))
assert a == 0 and b > 0
w.sway_trees.setChecked(False)
V.objects_on = True
# gusts travel over the grass, and the wind of the map turns them
w.a_grass.setChecked(True)
w.sway.setValue(.15)
V.eye = np.array([x, float(lv.height_at(x, z)) + 6, z])
V.yaw, V.pitch = 20.0, -22.0
w.a_gusts.setChecked(True)
pause(1)
S = w.ext[2]
assert S.t == S.saved and V.wind is None and V._gust()[3] > 0
gusty = moving()
w.grab().save(str(out / "gusts.png"))
w.a_gusts.setChecked(False)
pause(.3)
print("gusts %.4f, as in the game %.4f" % (gusty, moving()))
assert V._gust()[3] == -1 and gusty > .02
w.a_gusts.setChecked(True)
w.sway.setValue(1.0)
w.a_trees.setChecked(True)
S.open()
d = S.dlg
d.wind_box.setChecked(True), d.wind_v.setValue(4), d.wind_a.setValue(180)
pause(.2)
d.grab().save(str(out / "wind.png"))
assert V.wind[0] == 4 and abs(V.wind[1] - 180) < .1 and V._gust()[1] < -.99
d.accept()
assert "sky" in w.changed()
w.a_compile.setChecked(False)
assert w.save()
T, I = (src / "tmp.con").read_text("latin-1"), (src / "Init.con").read_text("latin-1")
assert "globalWindSpeed 4" in T and "globalWindDirection 0/0/-1" in T and I.lower().count("run tmp.con") == 1, T
# speed of one frame
w.a_grass.setChecked(True)
V.eye = np.array([x, float(lv.height_at(x, z)) + 1.5, z])
pause(1)
for on in (False, True):
    w.a_sway.setChecked(on)
    V.makeCurrent()
    t = time.perf_counter()
    for _ in range(60):
        V.paintGL()
        V.ctx.finish()
    V.doneCurrent()
    print("sway", on, "ms per frame %.2f" % ((time.perf_counter() - t) / 60 * 1000))
# ---- sounds
w._select_tool("snd")
D.loud.setValue(1)
D.ambient.volume = .004
assert D.ambient.proc is None and not D.ambient.timer.isActive()
s = next(s for s in D.s if s.pos and D.ambient._file(s.file))
V.eye = np.array([s.pos[0], s.pos[1] + 1, s.pos[2]])
w.a_sound.trigger()
active = wait(lambda: D.ambient.proc is not None and D.ambient.proc.state() == QProcess.Running and D.ambient.now, 10)
print("window active", w.isActiveWindow(), "| heard:", [(k, round(l, 3), round(r, 3)) for k, _, l, r, _ in D.ambient.now], "|", D.near.text())
assert active and any(k == s.name.lower() for k, *_ in D.ambient.now) and D.b_hear.isChecked()
w.grab().save(str(out / "sounds.png"))
P, S = D.ambient._effects()
print("effects with sound:", len(S))
if len(S):
    V.eye = P[0] + (0, 1, 0)
    assert wait(lambda: any(k.startswith("fx") for k, *_ in D.ambient.now), 5)
t = time.perf_counter()
for _ in range(50):
    D.ambient.heard()
print("ms per look around %.2f" % ((time.perf_counter() - t) * 20))
pause(1.5)
assert D.ambient.proc.state() == QProcess.Running
V.eye = np.array([0, 5000., 0])
wait(lambda: not [k for k, *_ in D.ambient.now if k.startswith("fx")], 3)
w.a_sound.trigger()
assert D.ambient.proc is None and not D.ambient.timer.isActive() and not D.b_hear.isChecked()
# saved for the game
w.cfg["compile"] = True
assert w.save({"undergrowth"}, {"undergrowth"}) and not w.changed(), w.changed()
assert "SwayScale 1" in (src / "Undergrowth.cfg").read_text("latin-1")
w._confirm_leave = lambda: True; w.close()
print("OK")
