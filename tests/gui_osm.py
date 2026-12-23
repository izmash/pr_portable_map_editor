"""Import dróg z OpenStreetMap w oknie edytora. Użycie: gui_osm.py <kopia mapy> <folder zrzutów> <dane Overpass .json>

Pierwsza część działa na kopii mapy i zapisanych danych, druga tworzy nową mapę i pobiera wszystko z sieci."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); __import__("os").environ.setdefault("BF2MAP_LANG", "pl")
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

from bf2map import app as A, geo, level, osm, roads

lvl, out, data = map(Path, sys.argv[1:4])
out.mkdir(exist_ok=True)
A.BACKUPS, A.SETTINGS = out / "kopie", out / "ustawienia.json"
q = QApplication([])
q.setStyle("Fusion")
q.setStyleSheet(A.STYLE)
QMessageBox.critical = staticmethod(lambda *a, **k: print("BŁĄD:", a[1:]))
QMessageBox.warning = staticmethod(lambda *a, **k: print("UWAGA:", a[1:]))
w = A.MainWindow()
w.show()


def spin(until, limit=80):
    t = time.time()
    while time.time() - t < limit and not until():
        q.processEvents()
        time.sleep(0.004)
    if not until():
        raise SystemExit(f"przekroczony czas: {until}")
    return round(time.time() - t, 1)


def wait(s):
    t = time.time()
    spin(lambda: time.time() - t > s)


def shot(n, what=None):
    wait(0.2)
    (what or w).grab().save(str(out / f"{n}.png"))


def accept_osm(name, edit_dialog=lambda d: None):
    """Obsługuje okno importu, gdy się pojawi: czeka na dane, robi zrzut i klika Wczytaj."""
    def step():
        d = next((x for x in q.topLevelWidgets() if isinstance(x, A.OsmDialog) and x.isVisible()), None)
        if d is None or (d.net is None and "Nie udało" not in d.info.text()):
            QTimer.singleShot(50, step)
            return
        edit_dialog(d)
        print("okno:", d.info.text(), "|", {k: r[1].text() for k, r in d.rows.items() if r[1].text() != "–"})
        d.grab().save(str(out / f"{name}.png"))
        b = d.box.button(QDialogButtonBox.Ok)
        b.click() if b.isEnabled() else d.reject()
    QTimer.singleShot(50, step)


if lvl.exists():
    live, osm.fetch = osm.fetch, lambda fr, half, pr=None: json.loads(data.read_text("utf-8"))["elements"]
    w.open_level(lvl)
    spin(lambda: w.lv is not None and not w.worker.isRunning())
    lv, h0, w0, c0 = w.lv, w.lv.height.copy(), w.lv.weights.copy(), w.lv.color.copy()

    def choose(d):
        print("bez położenia nie pobiera sam:", d.coords.text() == "")

    def fill():
        d = next((x for x in q.topLevelWidgets() if isinstance(x, A.OsmDialog) and x.isVisible()), None)
        if d is None:
            return QTimer.singleShot(50, fill)
        choose(d)
        d.coords.setText("49.4773, 20.0322")
        d.download()
    QTimer.singleShot(50, fill)
    accept_osm("okno_kopia", lambda d: d.rows["street"][0].setChecked(False))
    w.import_osm()
    spin(lambda: len(w.roads) > 128)
    n = len(w.roads) - 128
    print("kopia mapy: nowych dróg", n, "| teren", bool((lv.height != h0).any()), "| kolor bez zmian", bool((lv.color == c0).all()))
    w._undo(True)
    print("jedno cofnięcie przywraca wszystko:", bool((lv.height == h0).all() and (lv.weights == w0).all()), len(w.roads))
    w._undo(False)
    t = time.time()
    print("zapis:", w.save(), round(time.time() - t, 1), "s |", w.statusBar().currentMessage())
    b = level.load(lvl)
    R = roads.load_state(b)
    print("po wczytaniu:", len(R), b.geo, "oryginalne zostały:", sum(not r.name.startswith("osm_") for r in R))
    accept_osm("okno_kopia2", lambda d: d.rows["dirt"][0].setChecked(False))
    w.import_osm()
    spin(lambda: not w.worker.isRunning() and len(w.roads) != 128 + n)
    wait(0.2)
    print("ponowny import zastępuje poprzedni:", len(w.roads), sum(r.name.startswith("osm_") for r in w.roads))
    w.save()
    print("pliki siatek zgodne:", {f.name[:-14] for f in (lvl / "Roads").glob("osm_*")} == {
        r.name for r in w.roads if r.name.startswith("osm_")})
    osm.fetch = live
else:
    path = out / f"nowa_{int(time.time())}"
    args = (path, 513, 2, 49.5237, 20.2755, 20, None)
    accept_osm("okno_nowa")
    t = time.time()
    w._run("Tworzę mapę…", lambda pr: A.build_real(*args, progress=pr), lambda r: (w._created(r), w.import_osm(True)))
    spin(lambda: bool(w.roads), 95)
    print("nowa mapa z drogami:", round(time.time() - t, 1), "s, dróg:", len(w.roads))
    lv = w.lv
    w.view.top_view()
    shot("nowa_z_gory")
    r = max(w.roads, key=lambda r: roads.curve(r.ctrl, 5)[1][-1])
    P = roads.curve(r.ctrl, 5)[0]
    w.view.look_at(*map(float, P[len(P) // 2]), 130)
    w._select_tool("raise")
    shot("nowa_blisko")
    print("zapis:", w.save(), w.statusBar().currentMessage())
    b = level.load(lv.path)
    print("po wczytaniu:", len(roads.load_state(b)), b.geo, b.warnings)
w.close()
