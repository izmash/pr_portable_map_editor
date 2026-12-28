"""Window check: the object library, folders, the grid of pictures and the question marks, on a COPY of a map. Usage: python tests/gui_library.py <copy> <folder for pictures>"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip
from bf2map import app as A, ui_objects as U, ui_replace
from bf2map.ui_shell import Tip

L, out = Path(sys.argv[1]), Path(sys.argv[2])
assert "Project Reality BF2" not in str(L), "Give a copy of the map, not the original"
out.mkdir(exist_ok=True)
A.SETTINGS, A.BACKUPS, U.GROUPS = out / "u.json", out / "backups", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
w = A.MainWindow(); w.show(); V, T = w.view, w.ext[0]

def until(ok, s=40):
    t = time.time()
    while not ok() and time.time() - t < s:
        q.processEvents(); time.sleep(.003)
    assert ok(), "waiting"
def spin(s): t = time.time(); until(lambda: time.time() - t > s)

w.open_level(L); until(lambda: w.lv is not None and T.lib is not None and len(T.objs)); w._select_tool("objadd"); B = T.shelf; spin(.3)
print("top folders:", [B.tree.topLevelItem(i).text(0) for i in range(B.tree.topLevelItemCount())])
assert "water" in B.nodes and "staticobjects/pr" in B.nodes
B.path.setChecked(True); B.tree.setCurrentItem(B.nodes["water"]); spin(.2)
names = [B.items.item(i).text() for i in range(B.items.count())]; print("water:", len(names), names); assert len(names) >= 15 and all("/water/" in T.lib.templates[n.lower()].run.lower() for n in names)
assert B.at == "water" and T.name() == names[0]; until(lambda: not B.timer.isActive()); assert B.pic.pixmap().width() > 100; w.grab().save(str(out / "1_list.png"))
B.modes[1].click(); spin(.1); until(lambda: not B.timer.isActive()); assert B.grid and w.cfg["library_grid"] and all(n in B.pics for n in B.seen()); print("columns", B.columns()); w.grab().save(str(out / "2_grid.png"))
B.search.setText("house"); assert B.items.count() > 50 and "Nothing in this folder" in B.count.text(); B.go("staticobjects"); B.path.setChecked(False); B.search.clear(); assert B.items.count() == 800
spin(.1); until(lambda: not B.timer.isActive()); print("houses", B.count.text().replace("\n", " | ")); w.grab().save(str(out / "3_grid.png"))
B.items.verticalScrollBar().setValue(4000); spin(.1); t = time.time(); until(lambda: not B.timer.isActive()); print("pictures after scrolling:", round(time.time() - t, 1), "s, total", len(B.pics)); w.grab().save(str(out / "4_scrolled.png"))
r = B.items.visualItemRect(B.items.item(B.items.row(B.items.itemAt(QPoint(150, 150))))); QTest.mouseClick(B.items.viewport(), Qt.LeftButton, Qt.NoModifier, r.center()); assert T.name() == B.items.itemAt(QPoint(150, 150)).text() and T.want is not None
B.go("*"); assert {B.items.item(i).text().lower() for i in range(B.items.count())} <= set(T.names); assert B.choose("waterplane_128") and T.name() == "waterplane_128"; assert B.at == ""
# the question marks
for k in w.tips:
    w._select_tool(k); assert w.tips[k][1] in w.hint.words and w.hint.isVisible(), k
w._select_tool("over"); QTest.mouseClick(w.hint, Qt.LeftButton); spin(.2); assert QToolTip.isVisible() and "Trees in the preview" in QToolTip.text(); w.grab().save(str(out / "5_tip.png")); QToolTip.hideText()
print("question marks:", len(w.findChildren(Tip))); assert not [x for x in q.topLevelWidgets() if isinstance(x, Tip)]
# replacing uses the same list
w._select_tool("obj"); T.sel = {0}; d = ui_replace.ReplaceDialog(T); d.show(); assert d.shelf.name() == "waterplane_128"; d.shelf.go("staticobjects/pr"); spin(.2); until(lambda: not d.shelf.timer.isActive()); d.grab().save(str(out / "6_replace.png"))
n = d.shelf.name(); d.shelf.used.emit(); assert T.objs[0].name == n; w._undo(True)
print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close()
