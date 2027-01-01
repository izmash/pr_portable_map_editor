"""A map of a real place in another scale and rotated, with its roads and buildings from OpenStreetMap. Needs the internet.
Usage: gui_place.py <empty folder>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, geo, level, ui_objects as UO

out = Path(sys.argv[1]); out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), sys.exit(3)))
w = A.MainWindow(); w.resize(1500, 900); w.show()
def wait(ok, s=60, what=""):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.004)
    assert ok(), "waiting: " + what
wait(lambda: w.ext[0].lib is not None)
d = A.LocationDialog(w, out, False); d.show(); d.name.setText("place"); d.coords.setText("49.4775, 20.0320"); d.size.setCurrentIndex(0)
d._preview(); wait(lambda: d.shown and d.pv.isEnabled(), what="preview"); d.grab().save(str(out / "p1.png")); near = d.preview.range[False]
d.fit.out.click(); d.fit.out.click(); d.fit.out.click(); d.fit.bar.setValue(37); assert d.fit.deg.value() == 37 and d.fit.value() == (2.0, 37.0) and d.slopes.isEnabled() and d.fit.real.isVisibleTo(d)
d.preview.set_far(False); d.grab().save(str(out / "p2.png")); wait(lambda: d.shown and d.shown[2] == (2.0, 37.0), what="second preview"); d.grab().save(str(out / "p3.png"))
print("preview", d.preview.toolTip(), near, d.preview.range[False]); d.osm.setChecked(False)
job = d.job(); d.accept(); lv, note = job(lambda t: None); print(note, lv.world, lv.geo, lv.geo_fit, "heights", round(float(np.ptp(lv.height)), 1), "in reality", round(float(np.ptp(d.preview.range[False])), 1))
assert lv.geo_fit == (2.0, 37.0) and abs(np.ptp(lv.height) - np.ptp(d.preview.range[False]) / 2) < 3
w.set_level(lv, True); wait(lambda: w.ext[0].lib is not None)
o = A.OsmDialog(w, True); o.show(); wait(lambda: o.net is not None or o.get.isEnabled(), 100, "roads"); print(o.info.text()); assert o.net and len(o.net.lines) > 5; o.grab().save(str(out / "p4.png")); assert o.fit.value() == (2.0, 37.0); o.reject()
b = UO.BuildingsDialog(w.ext[0]); b.show(); b.download(); wait(lambda: b.out or b.get.isEnabled(), 100, "buildings"); print(b.info.text()); b.grab().save(str(out / "p5.png")); assert len(b.out) > 20; b.reject()
assert w.save(); assert level.load(out / "place").geo_fit == (2.0, 37.0); P = sorted(p.name for p in (out / "place/Editor/tmp").iterdir()); print("backup of the imagery:", P); assert P == ["satellite.jpg", "satellite_surroundings.jpg"] and w.pictures.store.slots[0].file == P[0] and not w.pictures.store.slots[0].on; print("OK"); w._confirm_leave = lambda: True; w.close()
