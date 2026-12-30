"""Window check: live shadows of the sun. Usage: python tests/gui_shadows.py <copy of a map> <folder>"""
import os, sys, time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"
q = QApplication([]); q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), os._exit(3)))
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O, S = w.view, w.ext[0], w.ext[2]
def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "waiting"
def spin(s): t = time.time(); wait(lambda: time.time() - t > s)
def shot(name=None):
    V.update(); spin(.3); wait(lambda: not V.sky_left, 10); V.update(); spin(.1); i = V.grabFramebuffer()
    if name: i.save(str(out / name))
    i = i.convertToFormat(i.Format.Format_RGB888)
    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())[:, :i.width() * 3].reshape(i.height(), i.width(), 3).astype(float)
def cost(n=20):
    V.makeCurrent(); V.ctx.finish(); t = time.time()
    for _ in range(n): V.paintGL()
    V.ctx.finish(); r = (time.time() - t) * 1000 / n; V.doneCurrent(); return r

w.open_level(L); wait(lambda: w.lv is not None and O.lib is not None and len(O.objs) and V._tree_data); w.a_sway.setChecked(False); w.a_fx.setChecked(False)
assert not V.shadows_on and not V._shade
o = next(o for o in O.objs if "house" in o.name.lower() and abs(o.pos[0]) < w.lv.half * .8); x, _, z = o.pos
V.eye[:] = x - 40, float(w.lv.height_at(x, z)) + 30, z - 40; V.yaw, V.pitch = 45, -35; spin(1); wait(lambda: not V.loading, 30); spin(.3)
S.a_on.setChecked(True); off = shot("s0.png"); a = cost()
w.a_shade.trigger(); assert V.shadows_on and S.a_on.isChecked(); on = shot("s1.png"); b = cost(); d = off.mean(2) - on.mean(2)
print("darker pixels", round(float((d > 8).mean()), 3), "brighter", round(float((d < -8).mean()), 4), "frame", round(a, 2), "->", round(b, 2), "ms", V.ctx.error)
assert (d > 8).mean() > .03 and (d < -8).mean() < .002 and V.ctx.error == "GL_NO_ERROR"
# the light of the sky: darker beside walls and under trees, never brighter, and drawn again only after a change
assert V._dome and V._dome[5] and not V.sky_left; V.sky_light = False; bare = shot("s4.png"); V.sky_light = True; full = shot(); d = bare.mean(2) - full.mean(2)
print("darker where less sky is seen", round(float((d > 5).mean()), 3), "brighter", round(float((d < -5).mean()), 4)); assert (d > 5).mean() > .05 and (d < -5).mean() < .002 and np.abs(full - on).mean() < .5
k = list(V._dome[2]); spin(.5); assert V._dome[2] == k and not V.sky_left; V._shade_new += 1; V.update(); spin(.05); assert V.sky_left > 0; shot(); assert all(a != b for a, b in zip(k, V._dome[2]))
# crops only receive shadows: without them the picture of depth is the same
def depth(): return [np.frombuffer(h[0].read(), np.uint8) for h in V._shade]
V.makeCurrent(); a = depth(); V.doneCurrent(); keep, V._clump_data = V._clump_data, {}; assert sum(map(len, keep.values())) > 1000; V._shade_new += 1; shot()
V.makeCurrent(); b = depth(); V.doneCurrent(); assert all(np.array_equal(x, y) for x, y in zip(a, b)); V._clump_data = keep; print("crops throw no shadow")
# the same for a single clump standing as an object, while a house throws one
was = V._extra
for name, same in ((next(iter(V._crops)), True), (o.name, False)):
    V.set_extra([replace(o, name=name, x=x - 12, y=float(w.lv.height_at(x - 12, z - 12)), z=z - 12)]); shot(); wait(lambda: not V.loading, 20); shot()
    V.makeCurrent(); b = depth(); V.doneCurrent(); assert all(np.array_equal(p, r) for p, r in zip(a, b)) == same, name
V._extra, V._obj_dirty = was, True; shot()
k = [h[2] for h in V._shade]; spin(.3); assert all(h[2] is c for h, c in zip(V._shade, k))
sun = V.env; V.env = {**sun, "sun_dir": (-V.sun()[0], V.sun()[1], -V.sun()[2])}; turned = shot("s2.png"); assert V._shade[0][2] != k[0] and np.abs(turned - on).mean() > 1; V.env = sun
V.env = {**sun, "sun_dir": (0, 1, 0)}; shot("s3.png"); V.env = {**sun, "sun_dir": (.7, -.2, .7)}; shot(); assert not V._shade_use; V.env = sun
back = shot(); assert np.abs(back - on).mean() < .5
w.a_shade.trigger(); assert np.abs(shot() - off).mean() < .5 and not w.dirty
V.shadows_on = True; m = V.from_above(1024); V.shadows_on = False; n = V.from_above(1024); assert m is None or np.array_equal(m, n) or np.abs(m.astype(float) - n).mean() < .2; print("minimap without shadows")
print("OK"); w._confirm_leave = lambda: True; w.close()
