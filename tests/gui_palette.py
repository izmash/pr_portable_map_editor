"""Próba okna: malowanie detalem z kolorem z palety. Użycie: python tests/gui_palette.py <kopia mapy> <folder na zrzuty>"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from bf2map import app as A, level, ui_palette as up

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Podaj kopię mapy, nie oryginał"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"; A.SETTINGS.unlink(missing_ok=True)
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.STYLE)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w = A.MainWindow(); w.resize(1600, 950); w.show(); V = w.view

def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.003)
def shot(n): spin(.4); w.grab().save(str(out / f"{n}.png"))
def hold(p, s=.6, mods=Qt.NoModifier):
    QTest.mouseMove(V, p); spin(.05); QTest.mousePress(V, Qt.LeftButton, mods, p); spin(s); QTest.mouseRelease(V, Qt.LeftButton, mods, p); spin(.1)
def tool(k): w._select_tool(k); spin(.1)

w.open_level(L); t = time.time()
while w.lv is None and time.time() - t < 40: spin(.05)
lv = w.lv; V.objects_on = False; V.look_at(0, 0, 160); w.radius.setValue(12); w.strength.setValue(100); w.hard.setValue(90); spin(.3)
tool("layer"); P = w.palettes[0]
assert w.color_from.currentIndex() == 0 and w.tex.isVisible() and not P.isVisible(); shot("1_z_tekstury")
w.color_from.setCurrentIndex(1); w.color_from.activated.emit(1); spin(.1); assert P.isVisible() and not w.tex.isVisible() and not w.tex_view.isVisible()
w.paint_what.setCurrentIndex(1); spin(.05); assert not P.isVisible() and not w.color_from.isVisible(); w.paint_what.setCurrentIndex(0); spin(.05)
# kolor z palety i pędzel
i = (int(lv.weights[lv.weights.shape[0] // 2, lv.weights.shape[1] // 2].argmax()) + 2) % 6; w.layer_list.setCurrentRow(i)
QTest.mouseClick(P.cells[5], Qt.LeftButton); assert w.tint == up.START[5]
c = V.rect().center(); x, z = V.pick(c.toPointF()); px = w._px(x, z); was = lv.color.copy(), lv.weights.copy()
hold(c); assert tuple(lv.color[px]) == up.START[5] and lv.weights[px].argmax() == i, (lv.color[px], lv.weights[px]); shot("2_paleta")
g = P.now.grab().toImage(); k = g.pixelColor(12, g.height() // 2); assert (k.red(), k.green(), k.blue()) == up.START[5], k.getRgb()          # przycisk pokazuje dokładny kolor
ch = (lv.color != was[0]).any(-1); print("zmieniony kolor na %d px, warstwa na %d px" % (ch.sum(), (lv.weights != was[1]).any(-1).sum()))
w._undo(True); assert (lv.color == was[0]).all() and (lv.weights == was[1]).all(); w._undo(False); assert tuple(lv.color[px]) == up.START[5]
# pobieranie: detal i kolor, a przy teksturze sam detal
w._set_tint((1, 2, 3)); w.layer_list.setCurrentRow((i + 1) % 6); hold(c, .05, Qt.ControlModifier); assert w.tint == up.START[5] and w.layer_list.currentRow() == i
w.color_from.setCurrentIndex(0); w._set_tint((1, 2, 3)); hold(c, .05, Qt.ControlModifier); assert w.tint == (1, 2, 3); w.color_from.setCurrentIndex(1)
# dodawanie, wspólna paleta, usuwanie, zapis ustawień
n = len(P.cells); QTest.mouseClick(P.keep, Qt.LeftButton); spin(.1)
assert len(P.cells) == n + 1 == len(w.palettes[1].cells) and not P.keep.isEnabled(); cfg = json.loads(A.SETTINGS.read_text("utf-8")); assert cfg["paleta"][-1] == [1, 2, 3] and cfg["kolor_z_palety"] is True
tool("color"); shot("3_maluj_kolorem"); assert w.palettes[1].isVisible(); QTest.mouseClick(w.palettes[1].cells[0], Qt.LeftButton); assert w.tint == up.START[0]
hold(c, 1.0); assert np.abs(lv.color[px].astype(int) - up.START[0]).max() <= 1 and lv.weights[px].argmax() == i
P.remove((1, 2, 3)); spin(.1); assert len(P.cells) == n
# cała mapa według warunku
tool("layer"); QTest.mouseClick(P.cells[7], Qt.LeftButton); w.slope_on.setChecked(True); w.slope[0].setValue(30); b = lv.color.copy(); w.paint_all(); ch = (lv.color != b).any(-1)
print(w.statusBar().currentMessage(), "| px:", ch.sum()); assert ch.any() and not ch.all(); w.slope_on.setChecked(False); w._undo(True); assert (lv.color == b).all()
want = lv.color[px].copy(); assert w.save(); lv2 = level.load(L); print("po zapisie i wczytaniu:", lv2.color[px], "w edytorze:", want, "warstwa", lv2.weights[px].argmax(), i)
assert np.abs(lv2.color[px].astype(int) - want.astype(int)).max() <= 10 and lv2.weights[px].argmax() == i
w2 = A.MainWindow(); assert w2.color_from.currentIndex() == 1 and len(w2.palettes[0].cells) == n
print("OK"); w.close(); w2.close()
