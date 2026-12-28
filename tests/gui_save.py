"""Saving in parts and compiling, in the window. Usage: gui_save.py <copy of a map> <folder>"""
import faulthandler
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, compiler, level
from bf2map.ui_save import SaveDialog

faulthandler.dump_traceback_later(110, exit=True)
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "bk"
A.SETTINGS.unlink(missing_ok=True)
q = QApplication([])
q.setStyle("Fusion"), q.setStyleSheet(A.style())
told = []
QMessageBox.information = staticmethod(lambda *a: told.append(a[-1]))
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


wait(lambda: w.ext[0].lib is not None)
w.open_level(src)
wait(lambda: w.lv is not None and w.view._tree_data)
print("trees", sum(map(len, w.view._tree_data.values())))
assert not w.dirty and w.changed() == set(), w.changed()
stamp = lambda n: (src / n).stat().st_mtime_ns if (src / n).exists() else 0
files = ("HeightmapPrimary.raw", "terraindata.raw", "Editor/Colormaps/tx00x00.dds", "Colormaps/tx00x00.dds", "Colormaps/tx05x05.dds", "Overgrowth/OvergrowthCollision.con")
S = lambda: {n: stamp(n) for n in files}
a = S()
w.lv.height[500:520, 500:520] += 3
w.lv.dirty.add("height")
w.lv.color[:200, :200] = 90
w.lv.dirty_tiles["color"].add((0, 0))
assert w.changed() == {"terrain", "textures"}
d = SaveDialog(w)
d.show(), q.processEvents()
d.grab().save(str(out / "save_parts.png"))
print("dialog", d.picked())
d.close()
assert w.save({"textures"}, set())
b = S()
assert {n for n in files if a[n] != b[n]} == {"Editor/Colormaps/tx00x00.dds"} and w.changed() == {"terrain"} and w.dirty
assert compiler.waiting(w.lv)["textures"] == ["tx00x00"]
assert w.save()
c = S()
assert {n for n in files if b[n] != c[n]} == {"HeightmapPrimary.raw", "terraindata.raw", "Colormaps/tx00x00.dds", "Overgrowth/OvergrowthCollision.con"}, (b, c)
print("status:", w.statusBar().currentMessage(), "| told", told, "| left", w.changed())
assert not w.dirty and not compiler.waiting(w.lv) and not told
assert np.allclose(level.load(src).height, w.lv.height, atol=.01)
w.lv.height[500:520, 500:520] -= 3
w.lv.dirty.add("height")
w.cfg["compile"] = False
assert w.save({"terrain"}) and set(compiler.waiting(w.lv)) == {"terrain", "overgrowth"}
print("without compiling:", w.changed(), w.statusBar().currentMessage())
assert w.save(set(), set(compiler.PARTS)) and not compiler.waiting(w.lv)
# ground textures compiled later, when the user leaves the section
w.cfg["compile"] = True
w._select_tool("layer")
paint = lambda v: (w.lv.color.__setitem__((slice(0, 200), slice(0, 200)), v), w.lv.dirty_tiles["color"].add((0, 0)))
w.ground_auto.setChecked(False)
assert w.cfg["compile_ground"] is False and w.ground_box.isVisible()
one, src_one = "Colormaps/tx00x00.dds", "Editor/Colormaps/tx00x00.dds"
a = S()
paint(120)
assert "textures" not in SaveDialog(w).picked()[1]
assert w.save()
b = S()
assert a[src_one] != b[src_one] and a[one] == b[one] and compiler.waiting(w.lv) == {"textures": ["tx00x00"]}
print("later:", w.statusBar().currentMessage())
w._select_tool("color"), q.processEvents()
assert S()[one] == b[one]                                   # still the same section
w.grab().save(str(out / "ground.png"))
w._select_tool("raise")
wait(lambda: not compiler.waiting(w.lv))
assert S()[one] != b[one] and not w.ground_box.isVisible()
print("left the section:", w.statusBar().currentMessage())
c = S()
paint(130)
assert w.save() and S()[one] != c[one]                      # in other sections saving compiles everything
w._select_tool("layer")
c = S()
paint(140)
w.lv.height[500:520, 500:520] += 1
w.lv.dirty.add("height")
assert w.compile_ground() and S()[one] != c[one] and w.changed() == {"terrain"}
assert w.save({"terrain"}, set()) and w.compile_ground() and "already" in w.statusBar().currentMessage()
c = S()
paint(150)
assert w.save({"textures"}) and S()[one] == c[one]
w._ask_to_save = lambda: True                               # roads and fields still wait for the new terrain
assert w._confirm_leave() and S()[one] != c[one] and not compiler.waiting(w.lv)
w.ground_auto.setChecked(True)
paint(160)
assert w.save({"textures"}) and not compiler.waiting(w.lv)
w.a_compile.setChecked(False)
assert not w.ground_auto.isEnabled()
w.a_compile.setChecked(True)
w.where_box._show(True)
for k in ("layer", "over", "under"):
    w._select_tool(k), q.processEvents()
    w.scroll.verticalScrollBar().setValue(w.where_box.y() - 40), q.processEvents()
    w.dock.grab().save(str(out / f"where_{k}.png"))
    print(k, "|", w.where_info.text()[:60], "|", w.everywhere.toolTip().replace("\n", " / "))
w.grab().save(str(out / "window.png"))
w.lv.dirty.clear()
w.road_lag = w.field_lag = False
w.close()
print("OK")
