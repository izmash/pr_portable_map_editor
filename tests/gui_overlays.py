"""Overlay pictures in the window. Usage: gui_overlays.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image, ImageDraw
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, level, overlays, ui_objects

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "backups", out / "s.json", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
for k in ("critical", "warning", "question", "information"): setattr(QMessageBox, k, staticmethod(lambda *a, **k: (print("BOX", a[1:3]), QMessageBox.Yes)[1]))
w = A.MainWindow(); w.resize(1500, 950); w.show(); w._confirm_leave = lambda: True; V, O = w.view, w.ext[0]
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None); lv = w.lv
def pic(n): w.grab().save(str(out / f"{n}.png"))
def see():
    f = V.grabFramebuffer(); return np.frombuffer(f.constBits(), np.uint8).reshape(f.height(), f.bytesPerLine() // 4, 4)[..., :3].astype(int)
def click(x, z):
    S, ok = V.screen(np.array([[x, float(lv.height_at(x, z)), z]])); assert ok[0]; p = QPointF(*map(float, np.rint(S[0])))
    for kind, b in ((QEvent.MouseMove, Qt.NoButton), (QEvent.MouseButtonPress, Qt.LeftButton), (QEvent.MouseButtonRelease, Qt.LeftButton)):
        QApplication.sendEvent(V, QMouseEvent(kind, p, QPointF(V.mapToGlobal(p.toPoint())), b, b if kind == QEvent.MouseButtonPress else Qt.NoButton, Qt.NoModifier)); spin(.05)
# an "old map" drawn from the real ground, but turned, scaled and moved
c = lv.color[::4, ::4][::-1]; n = c.shape[0]; im = Image.fromarray(np.uint8(np.clip(c.mean(2, keepdims=True) * (1.5, 1.35, 1.0), 0, 255))); d = ImageDraw.Draw(im)
d.ellipse([n * .3 - 8, n * .3 - 8, n * .3 + 8, n * .3 + 8], fill=(255, 0, 0)); d.ellipse([n * .7 - 8, n * .65 - 8, n * .7 + 8, n * .65 + 8], fill=(0, 0, 255)); im.save(out / "old.png")
w.a_trees.setChecked(False); w.a_sway.setChecked(False); w.a_fx.setChecked(False); V.objects_on = V.grid = False; w._select_tool("raise"); h0 = lv.height.copy(); V.top_view(); spin(.5); a = see()
w.pictures.open(); P = w.pictures.dlg.pages; assert len(P) == 3 and not P[0].o.file; P[0].load(out / "old.png"); spin(.4); b = see(); print("changed by the overlay", np.abs(a - b).mean().round(2)); assert np.abs(a - b).mean() > 3
o = P[0].o; assert o.width == lv.world and (lvl / overlays.FOLDER / "overlay_1.png").exists(); pic("1_fitted")
P[0].x.setValue(120), P[0].z.setValue(-60), P[0].turn.setValue(25), P[0].width_.setValue(1500); P[0].strength.setValue(80); spin(.3); assert (o.x, o.z, o.turn, o.width, o.strength) == (120, -60, 25, 1500, .8); pic("2_wrong")
true = overlays.Overlay(width=lv.world); spot = lambda o, u, v: np.array([o.x, o.z]) + o.axes()[0] * (u - .5) * o.width + o.axes()[1] * (v - .5) * o.height
P[0].b_align.click(); assert w.grab_clicks and not V.brush_visible; u = len(w.history.undo_stack)
for s in ((.3, .7), (.7, .35)): click(*spot(o, *s)); click(*spot(true, *s))
spin(.3); print("aligned", round(o.x, 1), round(o.z, 1), round(o.width, 1), round(o.turn, 2), "|", P[0].note.text()); assert abs(o.x) < 8 and abs(o.z) < 8 and abs(o.width - lv.world) < 15 and abs(o.turn) < .5
assert w.grab_clicks is None and V.brush_visible and (lv.height == h0).all() and len(w.history.undo_stack) == u and not w.dirty; pic("3_aligned")
P[0].b_move.click(); g = w.grab_clicks; g.press(0, 0); g.drag(30, 10); g.release(); assert abs(o.x - 30) < 8 and w.grab_clicks; QTest.keyClick(w, Qt.Key_Escape); assert w.grab_clicks is None and not P[0].b_move.isChecked()
P[1].load(out / "old.png"); P[2].load(out / "old.png"); P[1].fit(3); spin(.2); assert P[1].o.width == 3 * lv.world; t = time.time(); [V.grabFramebuffer() for _ in range(20)]; print("ms with three", round((time.time() - t) * 50, 1))
w.a_pictures.setChecked(False); spin(.2); assert np.abs(see() - a).mean() < .3; w.a_pictures.setChecked(True); spin(.2)
m = None; t = time.time()
while m is None and time.time() - t < 40: m = V.from_above(1024, False, False); spin(.1)
P[1].drop(), P[2].drop(); assert not P[1].o.file; spin(.2)
m2 = V.from_above(1024, False, False); k = np.abs(m.astype(int) - m2).max(-1); print("minimap differs in", (k > 2).sum(), "pixels, at most", k.max()); assert (k > 2).mean() < .01 and np.ptp(np.nonzero(k > 2)[1]) < 200; # only the waves of the river
e = V._overlays; assert len(e) == 1; V.eye = np.array([-300., 220., -700.]); V.yaw, V.pitch = 20, -25; V.update(); spin(.3); w.pictures.dlg.hide(); pic("4_from_the_side"); w.pictures.dlg.show()
w.pictures.dlg.close(); w.open_level(lvl); until(lambda: w.lv is not lv and w.lv is not None); spin(.3); o2 = w.pictures.store.slots[0]; assert o2 == o and len(V._overlays) == 1; print("kept after opening again", o2.title)
# a new map keeps the imagery it was made from
n = level.blank(out / "levels" / "my_map", 513, 2); n.photo = np.full((256, 256, 3), 90, np.uint8), np.full((128, 128, 3), 60, np.uint8); w.set_level(n, True); spin(.3); assert w.pictures.store.slots[0].file == overlays.PHOTO and not V._overlays and not n.path.exists()
(out / "levels").mkdir(exist_ok=True); w.save(); spin(.2); print(sorted(p.name for p in (n.path / overlays.FOLDER).iterdir())); assert (n.path / overlays.FOLDER / overlays.PHOTO).exists(); V.makeCurrent(); print(V.ctx.error); V.doneCurrent(); w.close(); print("OK")
