"""Próba okna: niebo w widoku 3D i ustawianie słońca wzrokiem. Użycie: python tests/gui_sky.py <kopia mapy> <folder na zrzuty>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
from bf2map import app as A, sky as sk

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.resize(1600, 950); w.show(); V, T = w.view, w.ext[2]

def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.003)
def shot(n): spin(.4); q.primaryScreen(); w.grab().save(str(out / f"{n}.png"))
def pixels():
    V.sun_mark, was = False, V.sun_mark; V.update(); spin(.2)
    i = V.grabFramebuffer().convertToFormat(V.grabFramebuffer().Format.Format_RGB888); V.sun_mark = was
    return np.frombuffer(i.constBits(), np.uint8).reshape(i.height(), i.bytesPerLine())[:, :i.width() * 3].reshape(i.height(), i.width(), 3).astype(float)
def press(text): next(b for b in T.dlg.findChildren(QPushButton) if b.text() == text).click(); spin(.2)
apart = lambda a, b: abs((a - b + 180) % 360 - 180)

w.open_level(L); t = time.time()
while w.lv is None and time.time() - t < 40: spin(.05)
V.objects_on = False; V.look_at(0, 0, 200); V.eye[1] = w.lv.height.max() + 60
first = T.t; plain = pixels(); T.open(); d = T.dlg; d.move(20, 20); spin(.3); assert V.env.get("dome"), "niebo"
print("niebo:", V.env["dome"])
press("Pokaż słońce"); a, h = sk.sun_angles(T.t[0]); assert apart(V.facing()[0], a) < .1 and abs(V.facing()[1] - h) < .1
I = pixels(); g = I.mean(-1); y, x = np.nonzero(g >= g.max() - 4); off = np.hypot(x.mean() - g.shape[1] / 2, y.mean() - g.shape[0] / 2) / g.shape[0] * 60
print("namalowane słońce %.1f° od znacznika, jasność %.0f, reszta nieba %.0f" % (off, g.max(), np.median(g))); assert off < 6; shot("1_slonce"); d.grab().save(str(out / "1_okno.png"))
# obrót myszą i ustawienie słońca wzrokiem
c = V.rect().center(); QTest.mousePress(V, Qt.RightButton, Qt.NoModifier, c)
for k in range(1, 9): QTest.mouseMove(V, c + QPoint(-40 * k, 12 * k)); spin(.02)
QTest.mouseRelease(V, Qt.RightButton, Qt.NoModifier, c + QPoint(-320, 96)); spin(.2)
look = V.facing(); assert apart(look[0], a) > 30; print("patrzę:", d.look.text()); shot("2_obrocony")
press("Słońce tam, gdzie patrzę"); b = sk.sun_angles(T.t[0]); print("słońce:", [round(v, 2) for v in b], "suwaki", d.az.value(), d.hi.value())
assert apart(b[0], look[0]) < .01 and abs(b[1] - look[1]) < .01 and d.az.value() == round(look[0]) % 360 and np.allclose(V.sun(), V._axes()[2], atol=1e-4); shot("3_slonce_wzrokiem")
V.face(200, -20); spin(.2); keep = T.t; press("Słońce tam, gdzie patrzę"); assert T.t == keep; print(w.statusBar().currentMessage(), "|", d.look.text())
# obrót nieba i inne tekstury z chmurami
V.face(120, 25); r = pixels(); d.turn.setValue((d.turn.value() + 90) % 360); assert np.abs(pixels() - r).mean() > 2
n = d.dome.findText("common\\textures\\sky\\skysunset11"); d.dome.setCurrentIndex(max(n, 0)); d.cloud_on.setChecked(True); d.cloud.setCurrentIndex(2); d.cloud_on.setChecked(True); spin(.3); print(V.env["dome"]["clouds"]); shot("4_chmury")
t = time.time()
for k in range(12): d.dome.setCurrentIndex(k * 4 % d.dome.count()); V.repaint(); q.processEvents()
print("zmiana tekstury %.0f ms, w pamięci %d" % ((time.time() - t) / 12 * 1000, len(V._sky_tex))); assert len(V._sky_tex) < 6
d.reject(); spin(.2); assert T.t == first and not V.sun_mark and not V.env.get("dome"); print("anulowanie przywraca")
T.open(); V.face(250, 35); press("Słońce tam, gdzie patrzę"); T.dlg.accept(); spin(.2); new = T.t; assert new != first and T.dirty
w._undo(True); assert T.t == first; w._undo(False); assert T.t == new
T.a_on.setChecked(True); V.face(sk.sun_angles(new[0])[0] + 25, 12); spin(.3); assert V.env.get("dome") and not V.sun_mark; V.objects_on = True; shot("5_F8"); T.a_on.setChecked(False)
assert w.save(); s = (L / "Sky.con").read_bytes().decode("latin-1"); assert [round(v, 1) for v in sk.sun_angles(s)] == [250.0, 35.0]
img = V.from_above(1024, trees=False, objects=False); assert img is not None and img.std() > 1
e = V.ctx.error; print("OpenGL:", e); assert e == "GL_NO_ERROR"
print("OK"); w.close()
