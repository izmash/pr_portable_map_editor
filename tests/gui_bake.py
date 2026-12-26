"""Window check: baking lightmaps, showing and saving them. Usage: python tests/gui_bake.py <copy of a map> <folder>"""
import os, sys, time
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, bake

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"
q = QApplication([]); q.setStyle("Fusion"), q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), os._exit(3)))
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O, S, F = w.view, w.ext[0], w.ext[2], w.ext[-1]
def wait(ok, s=60):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "waiting"
def spin(s): t = time.time(); wait(lambda: time.time() - t > s)
def shot(name=None):
    V.update(); spin(.4); i = V.grabFramebuffer()
    if name: i.save(str(out / name))
    i = i.convertToFormat(i.Format.Format_RGB888)
    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())[:, :i.width() * 3].reshape(i.height(), i.width(), 3).astype(float)

w.open_level(L); wait(lambda: w.lv is not None and O.lib is not None and len(O.objs) and V._tree_data); w.a_sway.setChecked(False); w.a_fx.setChecked(False)
o = next(o for o in O.objs if "house" in o.name.lower() and abs(o.pos[0]) < w.lv.half * .8); x, _, z = o.pos
V.eye[:] = x - 40, float(w.lv.height_at(x, z)) + 30, z - 40; V.yaw, V.pitch = 45, -35; spin(1); wait(lambda: not V.loading, 30)
files = lambda: {f.relative_to(L).as_posix(): f.stat().st_mtime_ns for f in (L / "Lightmaps").rglob("*") if f.is_file()}
was = files()
# what is in the files now
w.a_baked.trigger(); wait(lambda: w.a_baked.isChecked() and V.baked_on and V._lights is not None); shot("b0.png"); print("in the files", len(V._lights.where), V.ctx.error)
w.a_baked.trigger(); assert not V.baked_on; plain = shot("b1.png")
# two lamps in front of the house, and the colour of their light, which is black on this map
before = O.state(); g = float(w.lv.height_at(x - 5, z - 5))
O.objs += [type(o)("houselight_big", x - 9 + 3 * k, g + 3, z - 9) for k in (0, 1)]; O.push(before); O.refresh(); V.env["lamp"] = (1.0, .8, .5); spin(.3)
# bake
F.lightmaps(); D = F.bake_dlg; D.quality.setCurrentText("Quick look"); print("lamps:", D.info.text()); assert "Lamps on this map: 2" in D.info.text(); D.size.setCurrentIndex(0); D.shrink.setCurrentIndex(0)
D.bake(); spin(3); D.bake(); wait(lambda: D.worker is None); print("stop:", D.info.text()); assert "Stopped" in D.info.text() and D.result is None and not D.b_save.isEnabled()
t = time.time(); slow = 0; D.bake()
while D.worker and time.time() - t < 130:
    a = time.time(); q.processEvents(); slow = max(slow, time.time() - a); time.sleep(.004)
spin(.3); print("baked:", D.info.text(), "| longest wait of the window", round(slow, 2), "s"); assert D.result and D.b_save.isEnabled() and V.baked_on and files() == was
D.grab().save(str(out / "dialog.png")); got = shot("b2.png"); assert V.ctx.error == "GL_NO_ERROR" and np.abs(got - plain).mean() > 1
P = V._light_spots(); print("objects with a lightmap", int((P[:, 0, 4] >= 0).sum()), "of", len(P)); assert (P[:, 0, 4] >= 0).sum() > 500
w.a_shade.trigger(); live = shot("b3.png"); w.a_baked.trigger(); live = shot("b4.png"); c = np.corrcoef(live.mean(2).ravel(), got.mean(2).ravel())[0, 1]; print("like the live shadows", round(float(c), 3)); assert c > .8; w.a_baked.trigger(); w.a_shade.trigger()
reds = int((V._lights.sheets[..., 2] > 40).sum()); print("pixels lit by lamps", reds, "surroundings", V._lights.around.shape, round(float(V._lights.around[:512, :, 0].mean()))); assert reds > 50 and V._lights.around[:512].std() > 3
eye, yp = V.eye.copy(), (V.yaw, V.pitch); V.eye[:] = 0, 700, -w.lv.half * 2.6; V.yaw, V.pitch = 0, -25; fog = V.env["fog_on"]; V.env["fog_on"] = False; far = shot("b6.png"); w.a_baked.trigger(); assert np.abs(shot("b7.png") - far).mean() > .5; w.a_baked.trigger(); V.env["fog_on"] = fog; V.eye[:], (V.yaw, V.pitch) = eye, yp
col = {i: (L / f"Colormaps/tx_s{i}.dds").read_bytes() for i in range(8)}
# save, read again
D.save(); wait(lambda: D.result is None, 90); spin(.3); now = files(); print(D.info.text()); print("unsaved:", w.dirty, "| unchanged tiles:", [k for k, v in was.items() if "/tx" in k and now.get(k) == v][:4]); assert "saved" in D.info.text() and w.dirty and all(now[k] != v for k, v in was.items() if "/tx" in k and k in now)
assert all((L / f"Editor/Lightmaps/tx_s{i}.dds").stat().st_size == 128 + 512 * 512 * 4 and (L / f"Colormaps/tx_s{i}.dds").read_bytes() != col[i] for i in range(8)) and not (L / "Editor/bf2pme_uncompiled.json").exists()
r = bake.read(L); m = V._lights; assert np.abs(r.around.astype(int) - m.around)[:512].max() <= 1; assert r.where == m.where and np.abs(r.ground.astype(int) - m.ground).mean() < 3 and np.abs(r.sheets.astype(int) - m.sheets).mean() < 4
assert list((out / "backups").rglob("tx00x00.dds")) and (out / "backups").exists()
V.set_lights(None); w.show_lightmaps(False); w.a_baked.trigger(); wait(lambda: V.baked_on and V._lights is not None); again = shot("b5.png"); assert np.abs(again - got).mean() < 1.5
# a moved object has no lightmap until the next baking; closing while baking is safe
i = int(np.argmax(P[:, 0, 4] >= 0)); O.sel = {i}; before = O.state(); O.objs[i] = replace(O.objs[i], x=O.objs[i].x + 5); O.push(before); O.refresh(); spin(.3); assert V._light_spots()[i, 0, 4] < 0
D.bake(); spin(2); F.stop(); assert not (D.worker and D.worker.isRunning())
w._confirm_leave = lambda: True; print("OK"); w.close()
