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

faulthandler.dump_traceback_later(50, exit=True)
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
w.grab().save(str(out / "window.png"))
w.lv.dirty.clear()
w.road_lag = w.field_lag = False
w.close()
print("OK")
