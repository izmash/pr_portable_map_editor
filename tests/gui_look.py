"""Window check: view distance, pictures of skies and clouds, texture suffix. Usage: python tests/gui_look.py <copy of a map> <folder>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, gameplay as gp

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "backups"
q = QApplication([])
q.setStyle("Fusion"), q.setStyleSheet(A.style())
for n in ("question", "warning", "information"):
    setattr(QMessageBox, n, staticmethod(lambda *a, **k: QMessageBox.Yes))
w = A.MainWindow()
w.resize(1600, 950), w.show()
V, T, G = w.view, w.ext[2], w.ext[1]


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(.003)


def loaded(n=25):
    t = time.time()
    spin(.3)
    while V.loading and time.time() - t < n:
        spin(.1)
    spin(.4)


def pixels():
    V.update()
    spin(.3)
    i = V.grabFramebuffer().convertToFormat(V.grabFramebuffer().Format.Format_RGB888)
    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())[:, :i.width() * 3].reshape(i.height(), i.width(), 3).astype(float)


w.open_level(L)
t = time.time()
while (w.lv is None or w.ext[0].lib is None) and time.time() - t < 60:
    spin(.05)
first = T.state()
print("map:", first[1], "shown with", repr(w.suffix), V._models.suffix)
assert w.suffix == V._models.suffix == first[1][1].lower() and not T.dirty

M = V._models
V.effects_on = False
V.look_at(0, 0, 120)
loaded()
changes = lambda s: [k for k in V._otex if k.split("|")[0] and M.file(k.split("|")[0], s) != M.file(k.split("|")[0], w.suffix)]
print("textures on the card:", len(V._otex), "with a snow version:", len(changes("snow")), "plain ones that differ:", len(changes("")))

T.open()
d = T.dlg
d.move(20, 20)
t = time.time()
while d.counts is None and time.time() - t < 15:
    spin(.05)
print("suffixes:", d.counts, "|", d.sfx_t.text(), "|", d.view_t.text())
assert d.counts and d.far.value() == first[1][0] and d.sfx.currentText() == first[1][1]
d.grab().save(str(out / "1_window.png"))
d.dome.showPopup()
spin(.4)
d.dome.view().setCurrentIndex(d.dome.model().index(30, 0))
d.dome._big(30)
spin(.3)
d.dome.view().window().grab().save(str(out / "2_skies.png")), d.dome.tip.grab().save(str(out / "2_sky_big.png"))
print("the list is", d.dome.view().window().height(), "px high; big picture:", d.dome.tip.isVisible(), d.dome.tip_text.text())
assert d.dome.tip.isVisible()
d.dome.hidePopup()
d.cloud.showPopup()
spin(.3)
d.cloud._big(9)
spin(.2)
d.cloud.view().window().grab().save(str(out / "3_clouds.png")), d.cloud.tip.grab().save(str(out / "3_cloud_big.png"))
d.cloud.hidePopup()
assert T.state() == first

V.env = {**V.env, "fog_on": False}
a = pixels()
roads0 = len(V._road_tex)
t = time.time()
d.sfx.setCurrentText("snow")
ms = (time.time() - t) * 1000
b = pixels()
print("snow: %.0f ms, picture changed by %.1f, roads read again: %d of %d" % (ms, np.abs(a - b).mean(), len(V._road_tex), roads0), "|", d.sfx_t.text())
assert w.suffix == "snow" and V.ctx.error == "GL_NO_ERROR"
w.grab().save(str(out / "4_snow.png"))
d.sfx.setCurrentText("nosuch thing")
assert T.look[1] == "nosuch" and "No texture" in d.sfx_t.text()
d.sfx.setCurrentText("")
assert T.look[1] == "" and w.suffix == ""
w.grab().save(str(out / "5_none.png"))
d.far.setValue(400)
print(d.view_t.text())
d.grab().save(str(out / "6_warning.png"))
d.reject()
spin(.2)
c = pixels()
assert T.state() == first and w.suffix == first[1][1].lower() and not T.dirty and not G.dirty
print("cancelling brings the textures back:", len(changes("snow")) > 0 or "none loaded")

T.open()
d = T.dlg
d.far.setValue(900), d.sfx.setCurrentText("snow")
n = next(i for i in range(d.maps.count()) if "omaha" in d.maps.itemText(i))
d.accept()
spin(.2)
new = T.state()
assert new[1] == (900, "snow") and T.dirty and w.changed() >= {"sky"}
w._undo(True)
assert T.state() == first and w.suffix == first[1][1].lower()
w._undo(False)
assert T.state() == new and w.suffix == "snow"
assert G.setup.view == 900 and gp.read_setup((L / "Init.con").read_bytes().decode("latin-1")).view == first[1][0]
before = (L / "Init.con").read_bytes().decode("latin-1")
assert w.save()
print(w.statusBar().currentMessage())
s = gp.read_setup((L / "Init.con").read_bytes().decode("latin-1"))
diff = [(x, y) for x, y in zip(before.splitlines(), (L / "Init.con").read_bytes().decode("latin-1").splitlines()) if x != y]
print("changed lines:", diff)
assert (s.view, s.suffix) == (900, "snow") and len(diff) == 3 and not T.dirty and not G.dirty

# taking the sky of another map takes its view distance too, not the suffix
T.open()
d = T.dlg
d.maps.setCurrentIndex(n)
d.copy()
print("from", d.maps.currentText(), T.look, d.view_t.text())
assert T.look[1] == "snow" and T.look[0] != 900
d.reject()
assert V.ctx.error == "GL_NO_ERROR"
print("OK")
w.close()
