"""Przejście przez okno edytora prawdziwymi zdarzeniami myszy. Użycie: gui_smoke.py <kopia mapy> <folder zrzutów>"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from bf2map import app as A, fields

lvl, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS = out / "kopie", out / "ustawienia.json"
q = QApplication([])
q.setStyle("Fusion")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.Yes)[1])
QMessageBox.critical = staticmethod(lambda *a, **k: print("BŁĄD:", a[1:]))
w = A.MainWindow()
w.show()


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.004)


def shot(n):
    spin(0.15)
    w.grab().save(str(out / f"{n}.png"))


def drag(path, mods=Qt.NoModifier, hold=0.25):
    P = [QPoint(*p) for p in path]
    QTest.mouseMove(w.view, P[0])
    QTest.mousePress(w.view, Qt.LeftButton, mods, P[0])
    for p in P:
        QTest.mouseMove(w.view, p)
        spin(hold)
    QTest.mouseRelease(w.view, Qt.LeftButton, mods, P[-1])
    spin(0.05)


w.open_level(lvl)
t = time.time()
while w.lv is None and time.time() - t < 30:
    spin(0.05)
print("wczytanie", round(time.time() - t, 1), "s, pola:", len(w.fields))
w._goto_field()
shot("1_istniejace_pola")
w.view.look_at(-300, -700, 320)
spin(0.2)
cx, cy = w.view.width() // 2, w.view.height() // 2
h0, c0 = w.lv.height.copy(), w.lv.color.copy()
w.radius.setValue(35)
drag([(cx - 180, cy), (cx - 160, cy)], hold=0.5)
print("podnoszenie, max zmiana [m]:", round(float((w.lv.height - h0).max()), 2))
drag([(cx - 180, cy)], Qt.ControlModifier, 0.3)
w._select_tool("layer")
w.layer_list.setCurrentRow(3)
drag([(cx + 150, cy - 90), (cx + 250, cy - 60)], hold=0.4)
print("zmienione piksele koloru:", int((w.lv.color != c0).any(-1).sum()))
w._select_tool("poly")
n = len(w.fields)
for p in [(cx - 60, cy - 20), (cx + 170, cy + 10), (cx + 140, cy + 160), (cx - 110, cy + 130)]:
    QTest.mouseMove(w.view, QPoint(*p))
    QTest.mouseClick(w.view, Qt.LeftButton, Qt.NoModifier, QPoint(*p))
    spin(0.05)
shot("2_obrys")
QTest.keyClick(w.view, Qt.Key_Return)
print("nowe pole:", len(w.fields) - n, "kęp:", len(w.fields[-1].clumps))
shot("3_pole")
w._select_tool("field")
w.radius.setValue(14)
k = len(w.fields[-1].clumps)
drag([(cx + 230, cy + 60), (cx + 250, cy + 110)])
print("pędzel dodał kęp:", len(w.fields[-1].clumps) - k)
for m in (1, 2):
    w._mode(m)
    shot(f"4_tryb{m}")
w._mode(0)
for _ in range(5):
    w._undo(True)
print("cofnięcie oddaje oryginał:", bool((w.lv.height == h0).all() and (w.lv.color == c0).all()), len(w.fields) == n)
for _ in range(5):
    w._undo(False)
t0 = time.perf_counter()
for i in range(60):
    w.view.yaw += 1
    w.view.update()
    w.view.repaint()
    q.processEvents()
print("klatki/s:", round(60 / (time.perf_counter() - t0)))
print("zapis:", w.save(), "|", w.statusBar().currentMessage(), "| pytania:", len(asked), "| zmieniona:", w.dirty)
b = fields.load_state(w.lv, w.crops)
print("po ponownym wczytaniu pól:", len(b), sum(len(f.clumps) for f in b) == sum(len(f.clumps) for f in w.fields))
w.view.top_view()
shot("5_z_gory")
w.close()
