"""Object layers, spawner settings, combat areas and factions in the window. Usage: gui_layers.py <copy of a map> <folder>"""
import faulthandler
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from bf2map import app as A, gameplay as gp, modelayers as ml, objects as ob
from bf2map import ui_game as U, ui_spawner as S

faulthandler.dump_traceback_later(80, exit=True)
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "bk"
A.SETTINGS.unlink(missing_ok=True)
q = QApplication([])
q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.information = staticmethod(lambda *a: print("TOLD", a[-1]))
QMessageBox.critical = staticmethod(lambda *a: (print("ERROR", a[-1]), sys.exit(1)))
w = A.MainWindow()
w.a_auto.setChecked(False)
w.resize(1700, 1000), w.show()


def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents()
        time.sleep(.01)
    assert ok()


O, T = w.ext[0], w.ext[1]
wait(lambda: O.lib is not None)
w.open_level(src)
wait(lambda: w.lv is not None)
n = len(O.objs)
main = (src / "StaticObjects.con").read_bytes()
# ---- objects of one mode
w._select_tool("obj")
assert O.layer_box.isVisible() and O.layer == ""
O.add_layer("gpm_cq", "32")
O.add([ob.place(w.lv, "hesco_wall_4m", 10 * i, 0) if "hesco_wall_4m" in O.lib.templates else ob.place(w.lv, O.objs[0].name, 10 * i, 0) for i in range(3)], select=True)
assert len(O.objs) == n + 3 and w.changed() == {"objects"} and [o.where for o in O.objs[-3:]] == ["StaticObjects_aas32.con"] * 3
q.processEvents()
w.grab().save(str(out / "layer.png"))
O.show_layer("")
assert len(O.objs) == n and len(O.away) == 3 and O.dirty
w._undo(True)
assert not O.away and not O.dirty, (len(O.away), O.dirty)
w._undo(False)
assert len(O.objs) + len(O.away) == n + 3 and O.dirty
O.show_layer("StaticObjects_aas32.con")
O.sel = {0}
one = O.objs[0]
O.move_here()
assert O.objs[0].where == "StaticObjects_aas32.con"
w._undo(True)
assert O.objs[0] == one and len(O.objs) == n + 3
# ---- factions of one mode
g, l = gp.new_layer(T.g, "gpm_cq", "32")
T.change(g)
T._fill_layers(l.id)
d = U.SetupDialog(T)
d.show(), q.processEvents()
d.grab().save(str(out / "factions.png"))
d.mf[0].setCurrentIndex(d.mf[0].findData("ru")), d.mf[1].setCurrentIndex(d.mf[1].findData("usa")), d.mt[0].setValue(350)
before = T.state()
T.setup, T.modes = d.result_setup()
T.push(before)
T._layer_changed()
d.close()
print("teams:", T.team(1), "|", T.team(2))
assert T.team(1) == "Russian Armed Forces (ru)" and T.team(2) == "United States Army (usa)"
# ---- flag, spawners, combat area
w._select_tool("gpflag")
T.n_main.setCurrentIndex(1)
T.press(100.0, 100.0, Qt.NoModifier), T.release()
w._select_tool("gpcar")
T.n_find.setText("_trk_")
assert T.n_cars.count()
T.press(110.0, 100.0, Qt.NoModifier), T.release()
car = T._get()
d = S.ItemDialog(T, car)
d.show(), q.processEvents()
d.grab().save(str(out / "spawner.png"))
assert d.result_item() == car, (d.result_item(), car)
d.w["TimeToLive"].setValue(99999), d.w["maxNrOfObjectSpawned"].setValue(3), d.w["spawnDelayAtStart"].setChecked(True), d.num["rotation"].setValue(45)
d.cars[2].setText("ru_jep_uaz")
new = d.result_item()
T.swap(car, new)
d.close()
assert (new.num("TimeToLive"), new.num("maxNrOfObjectSpawned"), new.num("spawnDelayAtStart"), new.rot[0], new.vehicles[2]) == (99999, 3, 1, 45, "ru_jep_uaz")
w._select_tool("gpspawn")
T.press(105.0, 110.0, Qt.NoModifier), T.release()
sp = T._get()
d = S.ItemDialog(T, sp)
d.show(), q.processEvents()
d.grab().save(str(out / "spawn.png"))
assert d.result_item() == sp
d.w["setOnlyForAI"].setChecked(True), d.name.setText("my spawn")
T.swap(sp, d.result_item())
d.close()
assert T._get().name == "my_spawn" and T._get().num("setOnlyForAI") == 1
w._select_tool("gparea")
T.n_team.setCurrentIndex(1)
for p in ((-300.0, -300.0), (-100.0, -300.0), (-100.0, -100.0), (-300.0, -100.0)):
    T.press(*p, Qt.NoModifier)
T.finish()
a = T._get()
assert a.team == 1 and a.inverted and a.layer == l.id
w._select_tool("gp")
T.sel = "A", a.name, 0
T.draw()
w.view.look_at(-200, -200, 400)
for _ in range(20):
    q.processEvents(), time.sleep(.01)
w.grab().save(str(out / "area.png"))
T.s_area.team.setCurrentIndex(2), T.s_area._changed()
T.s_area.outside.setValue(25)
assert T._get().team == 2 and gp.manager(T.g, "timeAllowedOutside", 0) == "25.000000"
assert w.changed() == {"objects", "gameplay"}
w.cfg["compile"] = False
assert w.save({"gameplay"}) and w.changed() == {"objects"} and w.save()
assert (src / "StaticObjects.con").read_bytes() == main
m = ml.get(ml.load(src), "gpm_cq", "32")
print(m)
assert m.statics == ("StaticObjects_aas32.con",) and m.faction == ("ru", "usa") and m.tickets == (350, 0)
t = (src / "GameModes/gpm_cq/32/GamePlayObjects.con").read_text("latin-1")
assert "ObjectTemplate.maxNrOfObjectSpawned 3" in t and "CombatArea.team 2" in t and "Object.create my_spawn" in t and "ru_jep_uaz" in t
print((src / "StaticObjects_aas32.con").read_text("latin-1")[:420])
w.open_level(src)
wait(lambda: len(O.away) == 3)
assert not w.dirty and not w.changed(), w.changed()
w._confirm_leave = lambda: True; w.close()
print("OK")
