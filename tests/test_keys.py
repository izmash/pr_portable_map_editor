"""Changeable keys: saving, conflicts, and what the tools get to see."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from PySide6.QtCore import Qt

from bf2map import keys as K

Key = Qt.Key


def binds():
    return K.held() + [K.Bind("grid", K.APP, "Grid", "G"), K.Bind("save", K.APP, "Save", "Ctrl+S"), K.Bind("walk", K.APP, "Walk", "C"), K.Bind("free", K.APP, "Other", "")]


def get(b, i):
    return next(x for x in b if x.id == i)


def test_names_and_codes():
    assert K.name(Key.Key_W) == "W" and K.name(Key.Key_Shift, Qt.ShiftModifier) == "Shift" and K.name(Key.Key_K, Qt.ControlModifier | Qt.ShiftModifier) == "Ctrl+Shift+K"
    assert K.name(Key.Key_unknown) == "" and K.name(0) == "" and K.name(Key.Key_8, Qt.KeypadModifier) == "8"
    for k in (Key.Key_W, Key.Key_Control, Key.Key_Space, Key.Key_Comma, Key.Key_PageUp, Key.Key_Up, Key.Key_Plus, Key.Key_F4):
        assert K.code(K.name(k)) == int(k)
    assert K.code("") == 0


def test_defaults_do_not_clash_and_change_nothing():
    b = binds()
    K.restore(b, None)
    assert all(x.key == x.default for x in b) and K.changed(b) == {} and not any(K.clash(b, x, x.key) for x in b) and not any(K.problem(x, x.key) for x in b)
    m = K.Map(b)
    for w in ("view", "walk"):
        for k in (Key.Key_W, Key.Key_D, Key.Key_Escape, Key.Key_Return, Key.Key_J):
            assert m(k, w) == k
    assert m(Key.Key_Less) == Key.Key_Comma or m(Key.Key_Less) == Key.Key_Less


def test_other_keys():
    b = binds()
    K.restore(b, {"fly_forward": "Up", "walk_crouch": "X", "tool_left": "J", "grid": "W", "save": "", "nonsense": "Q", "fly_back": 5})
    assert get(b, "fly_forward").key == "Up" and get(b, "grid").key == "W" and get(b, "save").key == "" and get(b, "fly_back").key == "S"
    assert get(b, "walk_forward").key == ""                # W went to the grid, which also works while walking
    m = K.Map(b)
    assert m(Key.Key_Up) == Key.Key_W and m(Key.Key_W) == 0 and m(Key.Key_Up, "walk") == Key.Key_Up
    assert m(Key.Key_X, "walk") == Key.Key_Control and m(Key.Key_Control, "walk") == 0 and m(Key.Key_X) == Key.Key_X
    assert m(Key.Key_J) == Key.Key_Comma and m(Key.Key_Comma) == 0 and m(Key.Key_Less) == 0 and m(Key.Key_Period) == Key.Key_Period
    again = binds()
    K.restore(again, K.changed(b))
    assert [x.key for x in again] == [x.key for x in b]


def test_swapped_keys():
    b = binds()
    K.restore(b, {"fly_left": "D", "fly_right": "A"})
    m = K.Map(b)
    assert m(Key.Key_D) == Key.Key_A and m(Key.Key_A) == Key.Key_D and m(Key.Key_A, "walk") == Key.Key_A


def test_conflicts_and_forbidden():
    b = binds()
    K.restore(b, {})
    f, w, g = get(b, "fly_forward"), get(b, "walk_jump"), get(b, "grid")
    assert [x.id for x in K.clash(b, f, "G")] == ["grid"] and K.clash(b, w, "Q") == [] and [x.id for x in K.clash(b, g, "Space")] == ["walk_jump", "tool_play"]
    assert K.problem(f, "Shift") and not K.problem(w, "Shift") and K.problem(f, "Ctrl+W") and not K.problem(g, "Ctrl+W") and K.problem(g, "Del") and not K.problem(f, "+")
    K.restore(b, {"fly_forward": "Shift", "grid": "Esc"})
    assert get(b, "fly_forward").key == "" and get(b, "grid").key == ""
    K.restore(b, "broken")
    assert f.key == "W"


def event(key, vk=0, kind=None, mods=Qt.NoModifier):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    return QKeyEvent(kind or QEvent.KeyPress, int(key), mods, 0, vk, 0, "")


@pytest.mark.skipif(sys.platform != "win32", reason="codes of keys in Windows")
def test_keyboards_of_other_alphabets():
    assert K.pressed(event(0x426, 0x57)) == Key.Key_W and K.pressed(event(0x3A3, 0x53)) == Key.Key_S and K.pressed(event(0x5D9, 0x48)) == Key.Key_H
    assert K.pressed(event(0x411, 0xBC)) == Key.Key_Comma and K.pressed(event(0x42E, 0xBE)) == Key.Key_Period
    for k, vk in ((Key.Key_W, 0x57), (Key.Key_Z, 0x57), (Key.Key_Shift, 0x10), (Key.Key_F3, 0x72), (Key.Key_Delete, 0x2E), (0xD6, 0xC0), (0x426, 0)):
        assert K.pressed(event(k, vk)) == k                # AZERTY keeps its own letters
