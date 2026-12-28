"""Placing and generating reflections in the window. Usage: gui_envmaps.py <copy of a map> <folder>"""
import faulthandler
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, envmaps as en, objects as ob

faulthandler.dump_traceback_later(150, exit=True)
src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "bk"
A.SETTINGS.unlink(missing_ok=True)
q = QApplication([])
q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a: (print("ERROR", a[-1]), sys.exit(1)))
w = A.MainWindow()
w.a_auto.setChecked(False)
w.resize(1300, 800), w.show()
V, O = w.view, w.ext[0]


def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents()
        time.sleep(.004)
    return ok()


def faces(b):
    """First level of each face, through Pillow."""
    n, r = (len(b) - 128) // 6, []
    for i in range(6):
        (out / "f.dds").write_bytes(b[:108] + b"\0" * 8 + b[116:128] + b[128 + i * n:128 + (i + 1) * n])
        r.append(np.asarray(Image.open(out / "f.dds").convert("L"), float))
    return r


assert wait(lambda: O.lib is not None)
w.open_level(src)
assert wait(lambda: w.lv is not None and V._tree_data)
old = [o for o in O.objs if en.is_env(o)]
theirs = [faces((src / "Envmaps" / f"EnvMap{i}.dds").read_bytes()) for i in range(len(old))]
print("without a picture from where they stand now:", en.missing(w.lv, old))
assert old
F = w.ext[-1]
F.reflections()
d = F.dlg
eye, env = V.eye.copy(), V.env
t = time.time()
assert d.generate()
print(f"{len(old)} pictures in {time.time() - t:.1f} s")
assert (V.eye == eye).all() and V.env is env and not w.changed()
c = []
for i, r in enumerate(theirs):
    m = faces((src / "Envmaps" / f"EnvMap{i}.dds").read_bytes())
    c += [np.corrcoef(a.ravel(), b.ravel())[0, 1] for a, b in zip(r, m)]
print("likeness to BF2Editor's pictures: median %.2f, lowest %.2f" % (np.nanmedian(c), np.nanmin(c)))
assert np.nanmedian(c) > .75
d.gap.setValue(400)
n = len(O.objs)
print(d.info.text())
d.place()
mine = [o for o in O.objs if en.is_env(o)]
assert len(O.objs) - n == len(mine) - len(old) > 0 and w.changed() == {"objects"}
assert any("have no picture" in p.text for p in F.problems()) and sum("dry here" in p.text for p in F.problems()) == 2
d.grab().save(str(out / "window.png"))
d.fresh.setChecked(True), d.gap.setValue(100)
print(d.info.text())
assert "That is a lot" in d.info.text()
d.gap.setValue(500)
d.place()
mine = [o for o in O.objs if en.is_env(o)]
assert len(mine) == 16
B = en.Boxes(O.objs, O.lib)
assert not any(B.inside(o.pos) for o in mine)
assert d.generate() and not any("have no picture" in p.text for p in F.problems()) and sum("dry here" in p.text for p in F.problems()) == 2
w.a_compile.setChecked(False)
assert w.save()
back = [o for o in ob.load(w.lv)[1] if en.is_env(o)]
assert [o.pos for o in back] == [o.pos for o in mine] and len(en.listed(w.lv)) == 16
assert len(list((src / "Envmaps").glob("*.dds"))) == 16
w._undo(True), w._undo(True)
assert len([o for o in O.objs if en.is_env(o)]) == len(old)
print("OK")
