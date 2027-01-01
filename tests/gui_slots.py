"""Textures of the ground slots in the window. Usage: gui_slots.py <copy of a map> <folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, level, ui_objects

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "backups", out / "s.json", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
for k in ("critical", "warning", "question", "information"): setattr(QMessageBox, k, staticmethod(lambda *a, **k: (print("BOX", a[1:3]), QMessageBox.Yes)[1]))
w = A.MainWindow(); w.resize(1500, 1000); w.show(); w._confirm_leave = lambda: True; V = w.view
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
def see(n=None):
    if n: w.grab().save(str(out / f"{n}.png"))
    f = V.grabFramebuffer(); return np.frombuffer(f.constBits(), np.uint8).reshape(f.height(), f.bytesPerLine() // 4, 4)[..., :3].astype(int)
w.open_level(lvl); until(lambda: w.lv is not None and w.ext[0].lib is not None); lv = w.lv; spin(.3); w._select_tool("layer")
assert w.detail.count() == len(w.details) > 100 and w.tex.count() == len(w.textures) > 80 and w.layer_list.count() == 6 and not w.dirty
w.a_trees.setChecked(False); w.a_sway.setChecked(False); w.a_fx.setChecked(False); V.objects_on = V.grid = False
i = int(lv.weights.reshape(-1, 6)[::97].sum(0).argmax()); r, c = (int(v) for v in np.argwhere(lv.weights[::16, ::16, i] == 255)[500] * 16); k = lv.world / lv.weights.shape[0]; x, z = c * k - lv.half, r * k - lv.half
w.layer_list.setCurrentRow(i); spin(.1); l = lv.layers[i]; assert w.detail.currentText().lower() == l.detail_name.lower() and w.tex.currentText().lower() == Path(l.color_texture.replace("\\", "/")).stem and f"Slot {i + 1}" in w.slot_name.text()
V.look_at(x, z, 14); spin(.5); a = see("1_before"); color = lv.color.copy()
# choosing a detail texture changes the slot at once, with what PR maps use with it
w.detail.setCurrentText("Detail_Rock06"); spin(.4); b = see("2_rock"); l = lv.layers[i]; print("slot", i + 1, l.detail_name, l.color_texture, l.material, l.top_tiling, l.low_detail, l.plane_map, l.side_tiling, "|", w.statusBar().currentMessage())
assert l.material == "rock" and l.low_detail == 2 and l.plane_map == 1 and "mountains" in l.color_texture and w.tex.currentText() == "mountains" and w.sides.isChecked() and np.abs(a - b).mean() > 1 and (lv.color == color).all() and w.dirty
assert w.layer_list.currentRow() == i and w.layer_list.currentItem().text().startswith(f"{i + 1}  ")
# without the help only the texture changes; the colour of the slot is what it paints with
w.slot_auto.setChecked(False); w.detail.setCurrentText("fields01"); assert lv.layers[i].material == "rock" and lv.layers[i].detail_name == "fields01"
w.tex.setCurrentText("grass01"); assert lv.layers[i].color_texture.endswith("grass01.dds") and np.array_equal(w._paint_with()[1], w.texture("grass01"))
w.side_size[0].setValue(10); w.side_size[0].editingFinished.emit(); assert abs(lv.layers[i].side_tiling[0] - lv.patch_m / 10) < 1e-6; w.sides.setChecked(False); assert lv.layers[i].plane_map == 0
for c in (w.detail, w.tex):
    c.showPopup(); spin(.6); tip = c.tip_text.text(), c.tip.isVisible(), c.view().isVisible(), w.isActiveWindow(); c.tip.grab().save(str(out / f"tip_{c.key(0)[0]}.png")); c.hidePopup(); print("large picture:", tip); assert tip[0] and tip[1] or not tip[2]
px = w.ground_thumbs.get(("color", "grass"), w.ground_thumbs.big); assert px.width() == 256 and not w.ground_thumbs.get(("color", "grass"), w.ground_thumbs.small).isNull()
w.detail.setCurrentText("Detail_Rock06"); assert "PR maps use it" in w.ground_thumbs.label(("color", "mountains")) and w.ground_thumbs.label(("color", "grass")) == "grass"; w.detail.setCurrentText("fields01")
want = [(x.detail_name, x.color_texture, x.material, x.top_tiling, x.low_detail, x.plane_map) for x in lv.layers]; t = time.time(); assert w.save(); print("saved", round(time.time() - t, 1), "s", w.statusBar().currentMessage())
assert [(x.detail_name, x.color_texture, x.material, x.top_tiling, x.low_detail, x.plane_map) for x in level.load(lvl).layers] == want and not w.dirty
w.tex.setCurrentText("grass"); assert w.dirty; t = time.time(); w.save(); s = time.time() - t; print("only the colour saved in", round(s, 1), "s"); assert s < 3 and not w.dirty
# a map with textures of its own
own = Path(sys.argv[3]) if len(sys.argv) > 3 else None
if own and own.exists():
    w.open_level(own); until(lambda: w.lv is not None and w.lv.path == own); spin(.5); print("own textures:", [n for n, f in w.details.items() if own in f.parents]); w.layer_list.setCurrentRow(1); spin(.3); assert w.detail.currentText().lower() == "detail_dovre_snow_1"; see("3_own")
w.close(); print("OK")
