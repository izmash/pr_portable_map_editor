"""Próba angielskiej wersji w oknie: żaden widoczny tekst nie może być po polsku.
Użycie: gui_lang.py <folder mapy (tylko odczyt)> <folder zrzutów>"""
import os
import re
import sys
import time
from pathlib import Path

os.environ["BF2MAP_LANG"] = "en"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QGroupBox, QLabel, QLineEdit, QListWidget, QMessageBox, QWidget

from bf2map import app as A

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
A.SETTINGS.unlink(missing_ok=True)
q = QApplication([])
q.setStyle("Fusion")
q.setStyleSheet(A.STYLE)
POLISH = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]|\b(nie|jest|oraz|mapa|mapy|drogi|drogami|pole|pola|teren|terenu|obiekt\w*|kolor|usuń|dodaj|wybierz|klik\w*|brak|"
                    r"rodzaj|zapis\w*|dla|lub|albo|od|po|przy|na|ze)\b", re.I)
SKIP = {"Język / Language", "Polski"}
seen, bad = set(), {}


def spin(s):
    t = time.time()
    while time.time() - t < s:
        q.processEvents()
        time.sleep(0.002)


def look(w, where):
    L = []
    for c in [w, *w.findChildren(QWidget)]:
        L += [c.toolTip(), c.windowTitle()]
        if isinstance(c, (QLabel, QAbstractButton)):
            L.append(c.text())
        elif isinstance(c, QGroupBox):
            L.append(c.title())
        elif isinstance(c, QLineEdit):
            L.append(c.placeholderText())
        elif isinstance(c, QComboBox) and c.count() < 60:
            L += [c.itemText(i) for i in range(c.count())]
        elif isinstance(c, QListWidget) and c.count() < 60:
            L += [c.item(i).toolTip() for i in range(c.count())]
        for f in ("suffix", "prefix", "specialValueText"):
            if hasattr(c, f):
                L.append(getattr(c, f)())
        L += [x for a in c.actions() for x in (a.text(), a.toolTip())]
    for t in L:
        if t and t not in SKIP and t not in seen:
            seen.add(t)
            if POLISH.search(re.sub(r"[\w/\\.]*[_/\\][\w/\\.]*", "", t)):
                bad.setdefault(where, []).append(t[:140])


w = A.MainWindow()
w.resize(1700, 950)
w.show()
spin(0.5)
look(w, "start")
w.grab().save(str(out / "0_start.png"))
w.open_level(src)
t = time.time()
while (w.lv is None or w.ext[0].lib is None) and time.time() - t < 45:
    spin(0.05)
spin(0.5)
for i, (sec, tools) in enumerate(w.sections.items()):
    for k in tools:
        w._select_tool(k)
        spin(0.05)
        look(w, k)
    spin(0.3)
    w.grab().save(str(out / f"{i + 1}_{tools[-1]}.png"))
for m in w.menuBar().actions():
    look(m.menu(), "menu")


def dialog(name, fn):
    """Otwiera okno (także modalne), czyta je i zamyka."""
    done = []

    def read():
        d = q.activeModalWidget() or next((x for x in q.topLevelWidgets() if x.isVisible() and x is not w and x.windowTitle()), None)
        if d:
            spin(0.4)
            look(d, name)
            d.grab().save(str(out / f"okno_{name}.png"))
            done.append(1)
            d.close()
    QTimer.singleShot(900, read)
    fn()
    e = time.time()
    while not done and time.time() - e < 6:
        spin(0.05)
    print("okno", name, bool(done))


O, G, S, M, D = w.ext[:5]
dialog("heights", w.heights)
dialog("sky", S.open)
dialog("check", O.check)
dialog("minimap", M.open)
dialog("auto", D.auto)
dialog("help", w.help)
dialog("new", lambda: w.new_map(True))
dialog("blank", w.new_blank)
dialog("place", lambda: w.new_map(False))
dialog("osm", w.import_osm)

# zmiana języka: zapis w ustawieniach i ponowne uruchomienie tylko po zgodzie
started = []
A.QProcess = type("P", (), {"startDetached": staticmethod(lambda *a: started.append(a))})


def press(role):
    b = q.activeModalWidget()
    look(b, "język") if role == "en" else None
    b.grab().save(str(out / "jezyk.png"))
    b.buttons()[role].click()


import json
QTimer.singleShot(400, lambda: press(1))
w.set_language("pl")
assert json.loads(A.SETTINGS.read_text("utf-8"))["jezyk"] == "pl" and not started and w.isVisible()
QTimer.singleShot(400, lambda: press(0))
w.set_language("pl")
assert started and not w.isVisible() and started[0][1][0].endswith("main.py"), started
print("tekstów", len(seen))
for k, v in bad.items():
    print("PO POLSKU", k, v)
print("OK" if not bad else "ŹLE")
