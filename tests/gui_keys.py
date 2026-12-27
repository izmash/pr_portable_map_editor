"""Changing keys in the window and using them. Usage: gui_keys.py <copy of a map> <folder>"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QDialogButtonBox, QLineEdit, QMessageBox, QWidget
from bf2map import app as A, ui_objects, walk
from bf2map.ui_keys import KeysDialog

lvl, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(exist_ok=True)
assert "Project Reality BF2" not in str(lvl), "Give a copy of the map"
A.BACKUPS, A.SETTINGS, ui_objects.GROUPS = out / "backups", out / "s.json", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
QMessageBox.critical = staticmethod(lambda *a, **k: (print("ERROR", a[2]), sys.exit(3)))
w = A.MainWindow(); w.resize(1500, 900); w.show(); V, O = w.view, w.ext[0]
def spin(s):
    t = time.time()
    while time.time() - t < s: q.processEvents(); time.sleep(.004)
def until(f, s=60):
    t = time.time()
    while not f() and time.time() - t < s: spin(.02)
    assert f()
w.open_level(lvl); until(lambda: w.lv is not None and O.lib is not None and len(O.objs)); lv = w.lv
seqs = [b.key for b in w.binds if b.group == "Shortcuts" and b.key]; print("shortcuts", len(seqs), "that can be set", len(w.binds)); assert len(set(seqs)) == len(seqs)
assert w.a_save.shortcut().toString() == "Ctrl+S" and "(Ctrl+S)" in w.a_save.toolTip() and "game cannot" in w.a_gusts.toolTip()
def moved(key, s=.25):
    V.eye[:] = 0, 300, 0; V.yaw = V.pitch = 0; e = V.eye.copy(); V.setFocus(); QTest.keyPress(V, key); spin(s); QTest.keyRelease(V, key); d = V.eye - e; e = V.eye.copy(); spin(.05); assert (V.eye == e).all(); return d
assert moved(Qt.Key_W)[2] > 3 and moved(Qt.Key_E)[1] > 3 and not moved(Qt.Key_Up).any()

# flying works wherever the keyboard is: after clicks in the panel, with other alphabets and after a release that got lost
def fly(key=Qt.Key_W, vk=0x57, text="w", mods=Qt.NoModifier):
    V.eye[:] = 0, 300, 0; V.yaw = V.pitch = 0; e = V.eye.copy(); o = q.focusWidget() or w
    ev = lambda t: q.sendEvent(o, QKeyEvent(t, int(key), mods, 17, vk, 0, text)); ev(QEvent.KeyPress); spin(.08); ev(QEvent.KeyRelease); d = V.eye - e; e = V.eye.copy(); spin(.04)
    assert (V.eye == e).all() and not V._keys, "still flies"; return float(np.linalg.norm(d)) > 1
V.setFocus(); assert fly() and fly(0x426, text="ц") and fly(0x3a3, text="ς") and fly(text="W", mods=Qt.ShiftModifier) and not fly(mods=Qt.ControlModifier)
bad, seen = [], set()
for sec, tools in w.sections.items():
    for k in tools:
        w._select_tool(k)
        if w.tool_btns[k].isVisible(): V.setFocus(); QTest.mouseClick(w.tool_btns[k], Qt.LeftButton); bad += [] if fly() else [k]
        for c in w.dock.findChildren(QWidget):
            if type(c) not in seen and c.isVisible() and c.isEnabled() and c.focusPolicy() & Qt.ClickFocus:
                c.setFocus()
                if q.focusWidget() is c: seen.add(type(c)); types = isinstance(c, QLineEdit) or isinstance(c, QComboBox) and c.isEditable(); bad += [] if fly() != types else [type(c).__name__]
print("keyboard in", sorted(t.__name__ for t in seen)); assert not bad, bad
w._select_tool("raise"); s = next(c for c in w.dock.findChildren(QAbstractSpinBox) if c.isVisible()); s.setFocus(); s.selectAll(); QTest.keyClicks(s, "25"); assert s.value() == 25; assert fly() and s.value() == 25; QTest.keyClick(s, Qt.Key_Up); assert s.value() > 25
w.search.setFocus(); QTest.keyClicks(w.search, "sawed"); assert w.search.text() == "sawed" and not V._keys; w.search.clear(); w.search.completer().popup().hide()
if sys.platform == "win32":
    V.setFocus(); V._keys.add(Qt.Key_S); V._codes[Qt.Key_S] = 0x87; assert fly(); print("a lost release does not hold back")   # F24: nobody presses it
V.set_pace(.001); V._pace_seen = 0; assert V.pace == .1 and fly() and V._pace_seen > time.monotonic(); V.set_pace(1)
grid = V.grid; q.sendEvent(w, QKeyEvent(QEvent.KeyPress, 0x41f, Qt.NoModifier, 0, 0x47, 0, "п")); assert V.grid != grid; q.sendEvent(w, QKeyEvent(QEvent.KeyPress, 0x41f, Qt.NoModifier, 0, 0x47, 0, "п")); assert V.grid == grid

# the window: rows get keys by real key presses
done = []
def drive():
    d = q.activeModalWidget(); assert isinstance(d, KeysDialog)
    row = lambda i: d.rows[next(k for k, b in enumerate(d.binds) if b.id == i)]
    def give(i, *ks, mod=Qt.NoModifier):
        d.listen(row(i)); assert "Press" in row(i).text(1); [QTest.keyClick(d.tree, k, mod) for k in ks]; return row(i).text(1)
    assert give("fly_forward", Qt.Key_Up) == "Up"; assert give("fly_back", Qt.Key_Down) == "Down"
    assert "Press" in give("fly_left", Qt.Key_Control) and "alone" in d.note.text(); assert "Press" in give("fly_left", Qt.Key_Delete); QTest.keyClick(d.tree, Qt.Key_Escape); assert row("fly_left").text(1) == "A" and d.isVisible()
    assert give("Tool/smooth", Qt.Key_G) == "G" and row("View/Grid").text(1) == "–" and "Grid" in d.note.text(); assert give("walk_crouch", Qt.Key_X) == "X"
    assert give("Objects/1", Qt.Key_M, mod=Qt.ControlModifier | Qt.ShiftModifier) == "Ctrl+Shift+M"; assert give("tool_left", Qt.Key_J) == "J"
    d.find.setText("grid"); shown = [i.text(0) for i in d.rows if not i.isHidden()]; assert "View: Grid" in shown and len(shown) < 6, shown; d.find.setText(""); spin(.1); d.tree.scrollToTop(); d.grab().save(str(out / "k1.png"))
    done.append(1); d.box.button(QDialogButtonBox.Ok).click()
QTimer.singleShot(400, drive); w.edit_keys(); assert done
saved = json.loads(A.SETTINGS.read_text("utf-8"))["keys"]; print(saved); assert saved["fly_forward"] == "Up" and saved["View/Grid"] == "" and len(saved) == 7
assert moved(Qt.Key_Up)[2] > 3 and moved(Qt.Key_Down)[2] < -3 and not moved(Qt.Key_W).any()
act = lambda t: next(a for a in w.findChildren(QAction) if a.text() == t); assert act("Grid").shortcut().isEmpty() and "(" not in act("Grid").toolTip() and "(G)" in w.tool_btns["smooth"].toolTip()
w._select_tool("obj"); O.sel = {0}; O._tint(); y = O.objs[0].yaw; QTest.keyClick(V, Qt.Key_Comma); assert O.objs[0].yaw == y; QTest.keyClick(V, Qt.Key_J); assert O.objs[0].yaw != y; w._undo(True)
if q.focusWindow() is not None:
    QTest.keyClick(w, Qt.Key_G); spin(.1); assert w.tool == "smooth"; print("shortcut of a tool works")

# walking with the new crouch key
V.eye[:] = 0, float(lv.height_at(0, 0)) + 30, 0; V.yaw, V.pitch = 0, -60; w.a_walk.setChecked(True); spin(.3)
if V.soldier:
    s = V.soldier; QTest.keyClick(V, Qt.Key_X); assert s.pose == walk.CROUCH; QTest.keyClick(V, Qt.Key_X); QTest.keyClick(V, Qt.Key_Control); assert s.pose == walk.STAND; p = np.array(s.pos, float); QTest.keyPress(V, Qt.Key_W); spin(.4); QTest.keyRelease(V, Qt.Key_W); print("walked", round(float(np.linalg.norm(np.array(s.pos) - p)), 2)); QTest.keyClick(V, Qt.Key_Escape); spin(.05); assert not V.soldier
else: print("walking not checked: the window has no focus")
# back to the defaults
def back(): d = q.activeModalWidget(); d.defaults(); d.box.button(QDialogButtonBox.Ok).click()
QTimer.singleShot(300, back); w.edit_keys(); assert json.loads(A.SETTINGS.read_text("utf-8"))["keys"] == {} and moved(Qt.Key_W)[2] > 3 and act("Grid").shortcut().toString() == "G"
print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close()
