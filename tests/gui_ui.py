"""Próba układu okna, tylko odczyt mapy. Użycie: python tests/gui_ui.py <folder mapy> <folder na zrzuty>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from bf2map import app as A

L, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS = out / "u.json", out / "kopie"
A.SETTINGS.write_text(json.dumps({"last": str(L)}), "utf-8")
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
w = A.MainWindow(); w.resize(1500, 900); w.show()
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.003)
def key(k, mod=Qt.NoModifier, to=None):
    if not w.isActiveWindow():                             # another program came to the front, and then shortcuts do not work
        print("window was not active before key", k); w.activateWindow(); w.raise_(); spin(.3)
    QTest.keyClick(to or w.view, k, mod); spin(.03)
spin(.4); w.activateWindow(); spin(.2)
# start: tylko ekran powitalny z ostatnią mapą
assert w.start.isVisible() and not w.dock.isVisible() and not w.rail.isVisible() and not w.a_save.isEnabled() and w.recent() == [L]
w.grab().save(str(out / "start.png"))
w.open_recent(L); t = time.time()
while (w.lv is None or w.ext[0].lib is None) and time.time() - t < 45: spin(.05)
assert w.lv and not w.start.isVisible() and w.dock.isVisible() and w.rail.isVisible() and w.a_save.isEnabled() and not w.a_undo.isEnabled()
# klawisze 1-0 wybierają działy, a dział pamięta ostatnie narzędzie
w.activateWindow(); w.raise_(); spin(.3); assert w.isActiveWindow(), 'another window took the focus'
w.view.setFocus(); names = list(w.sections)
for i, n in enumerate(names):
    key(getattr(Qt, f"Key_{(i + 1) % 10}")); assert w.head.text() == n and w.tool in w.sections[n], (n, w.head.text())
key(Qt.Key_1); w._select_tool("crater"); key(Qt.Key_3); key(Qt.Key_1); assert w.tool == "crater"
# cyfry wpisane w pole liczbowe nie przełączają działów
w.radius.setFocus(); w.radius.selectAll(); [QTest.keyClick(w.radius, c) for c in "35"]; spin(.05); assert w.radius.value() == 35 and w.tool == "crater", (w.radius.value(), w.tool)
# kółko nad polem, które nie jest wybrane, nic nie zmienia
w.view.setFocus(); v = w.cr_max.value(); c = QPointF(w.cr_max.rect().center())
q.sendEvent(w.cr_max, QWheelEvent(c, w.cr_max.mapToGlobal(c), QPoint(), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)); assert w.cr_max.value() == v
# każdy panel: widać swoją stronę, nie ma dziur, zawartość mieści się na szerokość
high = []
for k in w.tool_btns:
    w._select_tool(k); spin(.05); assert w.tool_btns[k].isChecked() and w.scroll.widget().minimumSizeHint().width() <= w.scroll.viewport().width() + 1, (k, w.scroll.widget().minimumSizeHint().width(), w.scroll.viewport().width())
    def loose():                                           # (największa przerwa między ramkami, nadmiar wysokości strony)
        lay = w.scroll.widget().layout(); S = [x for x in (lay.itemAt(i).widget() for i in range(lay.count())) if x and x.isVisible()]
        page = w.stack.all[w.stack.now]
        return max((b.y() - a.geometry().bottom() for a, b in zip(S, S[1:])), default=0), w.stack.height() - max(page.sizeHint().height(), page.heightForWidth(page.width()))
    t = time.time()
    while (loose()[0] > 25 or loose()[1] > 5) and time.time() - t < 1: spin(.02)
    assert loose()[0] <= 25 and loose()[1] <= 5, (k, loose())
    h = w.scroll.widget().sizeHint().height(); h > w.scroll.viewport().height() and high.append((k, h))
print("dłuższe niż okno:", high)
# wyszukiwarka: bez ogonków, po słowach i poleceniach
S = w.search
for text, want in (("junct", "Roads: Junction"), ("elevator", "Moving: Select / move"), ("wheat", "Fields: Outline field"), ("osm bui", "Objects, whole map: Place buildings from OpenStreetMap"), ("minimap", "Finish, whole map: Minimap"), ("spawner", "Gameplay: Vehicle spawner"), ("combat", "Gameplay: Combat area")):
    assert S.found(text)[:1] == [want] or want in S.found(text)[:3], (text, S.found(text)[:4])
key(Qt.Key_F, Qt.ControlModifier); assert S.hasFocus(); [QTest.keyClick(S, c) for c in "trenc"]; spin(.1); assert S.completer().popup().isVisible(); w.grab().save(str(out / "szukaj.png"))
QTest.keyClick(S.completer().popup(), Qt.Key_Return); spin(.2); assert w.tool == "trench", w.tool; assert S.text() == "" and not S.hasFocus()
# zwijanie jest pamiętane
F = w.dig_more; assert not F.body.isVisible(); F.head.click(); spin(.05); assert F.body.isVisible() and F.title in json.loads(A.SETTINGS.read_text("utf-8"))["unfolded"]; F.head.click()
# warunek działający w zwiniętej ramce jest oznaczony
w._select_tool("layer"); w.slope_on.setChecked(True); assert "on" in w.where_box.head.text(); w.slope_on.setChecked(False); assert "on" not in w.where_box.head.text()
# cofanie i niezapisane zmiany widać na pasku
i = w.a_save.icon().cacheKey(); w.smooth_all(); assert w.a_undo.isEnabled() and w.dirty and w.a_save.icon().cacheKey() != i; w._undo(True); assert not w.a_undo.isEnabled() and w.a_redo.isEnabled()
# przełączniki widoku
w.a_trees.setChecked(False); w.a_trees.setChecked(True); w.ext[2].a_on.setChecked(True); assert w.ext[2].on; w.ext[2].a_on.setChecked(False); w._mode(0)
w.resize(1280, 720); spin(.3); b = w.bar.widgetForAction(w.a_whole["Minimap…"]); assert b.isVisible() and b.geometry().right() < 1280; w._select_tool("finish"); spin(.2); w.grab().save(str(out / "male.png")); print("okno", w.width(), w.height())
w.lv.dirty.clear(); w.lv.dirty_tiles = {k: set() for k in w.lv.dirty_tiles}; assert not w.dirty; w._confirm_leave = lambda: True; w.close(); print("OK")
