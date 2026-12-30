"""Window check: railway tracks on a COPY of a map. The pack is copied into the map, because the mod need not have it.
Usage: python tests/gui_rail.py <copy> <folder for pictures> <izmash_pack with railway and textures>"""
import re, shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from bf2map import app as A, tracks as tk, ui_objects as U

L, out, pack = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
assert "Project Reality BF2" not in str(L), "Give a copy of the map, not the original"
out.mkdir(exist_ok=True)
to = L / "objects" / "staticobjects" / "izmash_pack"; shutil.copytree(pack / "railway", to / "railway"); (to / "textures").mkdir(exist_ok=True)
for f in (pack / "textures").glob("railway_01_*.dds"): shutil.copy(f, to / "textures")
so = L / "StaticObjects.con"; so.write_bytes(re.sub(rb"(?ims)^Object\.create (?:(?:xp2_)?train_|trail_)?rail_.*?(?=^Object\.create |^rem |^if |^endif|\Z)", b"", so.read_bytes()))      # tracks of the map itself would be counted too
A.SETTINGS, A.BACKUPS, U.GROUPS = out / "u.json", out / "backups", out / "groups"
q = QApplication([]); q.setStyle("Fusion"); q.setStyleSheet(A.style())
w = A.MainWindow(); w.resize(1600, 950); w.show(); V, T = w.view, w.ext[0]; X = w.owner["objrail"]

def until(ok, s=40):
    t = time.time()
    while not ok() and time.time() - t < s: q.processEvents(); time.sleep(.003)
    assert ok(), "waiting"
def spin(s): t = time.time(); until(lambda: time.time() - t > s)
def shot(n):
    t = time.time(); spin(.2)
    while V.loading and time.time() - t < 12: spin(.1); V.update()
    spin(.2); w.grab().save(str(out / f"{n}.png"))
def g(x, z):
    S, ok = V.screen(np.array([[x, float(w.lv.height_at(x, z)), z]])); assert ok[0], (x, z); return QPoint(*map(int, S[0]))
def move(p):                                            # sent straight to the view, so another window lying over it does not matter
    QApplication.sendEvent(V, QMouseEvent(QEvent.MouseMove, QPointF(p), QPointF(V.mapToGlobal(p)), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
def click(x, z):
    p = g(x, z); move(p); spin(.05); QTest.mouseClick(V, Qt.LeftButton, Qt.NoModifier, p); q.processEvents()
def key(k): V.setFocus(); QTest.keyClick(V, k); q.processEvents()

w.open_level(L); until(lambda: w.lv is not None and T.lib is not None and len(T.objs)); V.grid = False; lv, first, h0 = w.lv, list(T.objs), w.lv.height.copy()
assert tk.FIRST in T.lib.templates; gone = [n for n in tk.kit() if n not in T.lib.templates]; assert not gone, gone
shape = np.array([(-190, -60), (-40, -30), (60, 70), (190, 90)], float)
def relief(c): t = np.linspace(0, 3, 40); P = np.column_stack([np.interp(t, range(4), shape[:, k]) for k in (0, 1)]) + c; h = lv.height_at(P[:, 0], P[:, 1]); return np.ptp(h) + 99 * (h.min() < (lv.sea_level or 0) + 1)
x0, z0 = min(((float(a), float(b)) for a in range(-700, 701, 50) for b in range(-700, 701, 50)), key=relief); print("place", x0, z0, "relief", round(float(relief((x0, z0))), 1)); V.look_at(x0, z0, 330); w._select_tool("objrail"); spin(.3); assert w.head.text() == "Objects" and X.box_draw.isVisible() and not X.box_add.isVisible()
line = [(x0 - 190, z0 - 60), (x0 - 40, z0 - 30), (x0 + 60, z0 + 70), (x0 + 190, z0 + 90)]
for p in line[:3]: click(*p)
move(g(*line[3])); spin(.6); assert X.plan and len(X.plan.pieces) > 10 and (lv.height == h0).all() and T.objs == first; shot("1_preview")
click(*line[3]); key(Qt.Key_Backspace); assert len(X.pts) == 3; click(*line[3]); X.last.setCurrentIndex(X.last.findData("")); X.stones.setValue(100); X.signal.setCurrentIndex(1)
t = time.time(); key(Qt.Key_Return); print("laid in %.2f s |" % (time.time() - t), X.info.text().replace("\n", " | ")); n1 = len(T.objs) - len(first); assert n1 > 12 and not (lv.height == h0).all()
def gaps():
    E = tk.sockets(tk.existing(T.objs)); return sum(e[4] for e in E)
assert gaps() == 1; Q = [p for p in tk.existing(T.objs).values() if p.part.axes]
off = max(np.abs(A_[:, 1] - tk.SINK - lv.height_at(A_[:, 0], A_[:, 2])).max() for p in Q for A_ in tk.centre(p)); print("ground under the track within", round(float(off), 3), "m"); assert off < .15; shot("2_track")
# additions
w._select_tool("objrailadd"); assert X.box_add.isVisible()
S = sorted((p for p in Q if p.part.group == "straight"), key=lambda p: p.pos[0]); far = S[-3].pos; near = S[2].pos
X.item.setCurrentText("Turnout to the right"); move(g(near[0], near[2])); spin(.4); assert X.plan; key(Qt.Key_R); assert X.flip; key(Qt.Key_R); shot("3_turnout"); click(near[0], near[2]); assert gaps() == 2, X.info.text()
X.item.setCurrentText("Road crossing, barriers open"); click(far[0], far[2]); print(X.info.text()); assert any(o.name == "rail_crossing_road_barriers_open" for o in T.objs) and gaps() == 2
X.item.setCurrentText("Platform"); X.size.setValue(24); count = lambda: sum("platform" in o.name for o in T.objs)
for p in sorted(S, key=lambda p: -p.part.length):
    if not count(): click(p.pos[0], p.pos[2]); at = p.pos
assert count() == 4, X.info.text(); click(at[0], at[2]); assert count() == 4 and "already" in X.info.text(); key(Qt.Key_R); click(at[0], at[2]); assert count() == 8; key(Qt.Key_R)
w._select_tool("objrail"); e = next(e for e in tk.sockets(tk.existing(T.objs)) if e[4] and abs(e[0][0] - near[0]) < 60)[0]; d = next(e for e in tk.sockets(tk.existing(T.objs)) if e[4] and abs(e[0][0] - near[0]) < 60)[1]
u = tk._dir(d); X.last.setCurrentIndex(0); click(e[0], e[2]); click(e[0] + u[0] * 70, e[2] + u[1] * 70 ); key(Qt.Key_Return); print(X.info.text().replace("\n", " | ")); assert gaps() == 1
V.look_at(at[0], at[2], 45); spin(.3); shot("6_platform"); V.look_at(near[0], near[2], 75); spin(.3); shot("4_branch"); V.look_at(far[0], far[2], 45); spin(.3); shot("5_crossing")
n = len(T.objs)
while T.objs != first and n: w._undo(True); n -= 1
assert T.objs == first and (lv.height == h0).all()
# a mod without izmash_pack: only the tracks of the game are left
mine = {n: t for n, t in T.lib.templates.items() if n in tk.kit() and not tk.is_game(n)}; assert mine and tk.FIRST_GAME in T.lib.templates
for n in mine: del T.lib.templates[n]
w._select_tool("raise"); w._select_tool("objrail"); assert X.kind.currentData() == "game" and not X.radius.isEnabled() and not X.last.isEnabled(), X.kind.currentText()
V.look_at(x0, z0, 330); spin(.3); old = gaps()
for p in line: click(*p)
key(Qt.Key_Return); new = [o for o in T.objs if o not in first]; print(X.info.text().replace("\n", " | ")); assert len(new) > 5 and all(tk.is_game(o.name) for o in new) and gaps() == old + 2; shot("7_game")
w._select_tool("objrailadd"); X.item.setCurrentText("Road crossing, barriers open"); assert X.item.model().item(X.item.currentIndex()).isEnabled() and not X.item.model().item(X.item.findText("Platform")).isEnabled()
P = sorted((p for p in tk.existing(new).values() if p.part.group == "straight"), key=lambda p: p.pos[0]); c = P[len(P) // 2].pos; click(c[0], c[2]); assert any(o.name == "train_rail_crossing_open" for o in T.objs) and gaps() == old + 2, X.info.text()
X.item.setCurrentText(next(k for k in tk.ITEMS if k.startswith("Y "))); e = max((e for e in tk.sockets(tk.existing([o for o in T.objs if o not in first])) if e[4]), key=lambda e: e[0][0])[0]
V.look_at(e[0], e[2], 60); spin(.3)
move(g(e[0], e[2])); spin(.4); assert X.plan, X.info.text(); click(e[0], e[2]); assert any(o.name == "trail_rail_shift" for o in T.objs) and gaps() == old + 3, X.info.text()
V.look_at(e[0], e[2], 60); spin(.3); shot("9_y"); V.look_at(c[0], c[2], 45); spin(.3); shot("8_game_crossing")
T.lib.templates.update(mine); n = len(T.objs)
while T.objs != first and n: w._undo(True); n -= 1
assert T.objs == first and (lv.height == h0).all(); print(V.ctx.error, "OK"); w._confirm_leave = lambda: True; w.close()
