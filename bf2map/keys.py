"""Keys that the user can change: flying, walking, the tools and the shortcuts of the menu.

The rest of the program keeps asking for the default keys: Map turns the key that was pressed into the default one it stands for."""
from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import QKeyCombination, Qt
from PySide6.QtGui import QKeySequence

K = Qt.Key
MODS = {K.Key_Shift: "Shift", K.Key_Control: "Ctrl", K.Key_Alt: "Alt"}
FLY, WALK, TOOL, APP = "Flying", "Walking as a soldier", "Tools", "Shortcuts"
# where a group is listened to: keys of groups that never work at the same time may be the same
WHERE = {FLY: {"view"}, WALK: {"walk"}, TOOL: {"view"}, APP: {"view", "walk"}}
# keys with a fixed meaning in the tools
FIXED = {"Esc", "Return", "Enter", "Backspace", "Del", "Home", "Tab", "Ctrl+C", "Ctrl+X", "Ctrl+V", "Ctrl+Shift+C", "Ctrl+Shift+V", "Ctrl+D"}
HELD = (                                                # (id, group, what it does, default key)
    ("fly_forward", FLY, "Forward", K.Key_W), ("fly_back", FLY, "Back", K.Key_S), ("fly_left", FLY, "Left", K.Key_A),
    ("fly_right", FLY, "Right", K.Key_D), ("fly_up", FLY, "Up", K.Key_E), ("fly_down", FLY, "Down", K.Key_Q),
    ("walk_forward", WALK, "Forward", K.Key_W), ("walk_back", WALK, "Back", K.Key_S), ("walk_left", WALK, "Left", K.Key_A),
    ("walk_right", WALK, "Right", K.Key_D), ("walk_sprint", WALK, "Sprint", K.Key_Shift), ("walk_jump", WALK, "Jump, stand up", K.Key_Space),
    ("walk_crouch", WALK, "Crouch", K.Key_Control), ("walk_prone", WALK, "Lie down", K.Key_Z),
    ("tool_left", TOOL, "Rotate left", K.Key_Comma), ("tool_right", TOOL, "Rotate right", K.Key_Period),
    ("tool_up", TOOL, "Raise the object", K.Key_PageUp), ("tool_down", TOOL, "Lower the object", K.Key_PageDown),
    ("tool_shuffle", TOOL, "Shuffle the fence", K.Key_R), ("tool_play", TOOL, "Show the movement (Moving)", K.Key_Space))


@dataclass
class Bind:
    id: str
    group: str
    text: str
    default: str
    key: str = ""

    @property
    def held(self) -> bool:
        return self.group != APP


def pressed(e) -> int:
    """The key of an event. With a Russian, Greek, Hebrew… keyboard Qt gives the letter of that alphabet, so the W key would
    no longer be W: then the key is taken from its code in Windows, which stays the same."""
    k, vk = int(e.key()), e.nativeVirtualKey()
    if sys.platform == "win32" and 0x7F < k < 0x01000000:
        if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
            return K(vk)
        return {0xBC: K.Key_Comma, 0xBE: K.Key_Period}.get(vk, e.key())
    return e.key()


def name(key, mods=Qt.NoModifier) -> str:
    """A key as it is saved and shown: “W”, “Shift”, “Ctrl+K”. Empty for keys that cannot be used."""
    try:
        key = K(key)
    except ValueError:
        return ""
    if key in MODS:
        return MODS[key]
    if key in (K.Key_unknown, K.Key_AltGr, K.Key_Meta, K.Key_CapsLock, K.Key_NumLock, K.Key_Dead_Circumflex):
        return ""
    return QKeySequence(QKeyCombination(mods & ~Qt.KeypadModifier, key)).toString(QKeySequence.PortableText)


def code(text: str) -> int:
    """The key of a held one, 0 if there is none."""
    for k, n in MODS.items():
        if n == text:
            return int(k)
    q = QKeySequence.fromString(text, QKeySequence.PortableText)
    return int(q[0].key()) if q.count() else 0


def held() -> list[Bind]:
    return [Bind(i, g, t, name(k), name(k)) for i, g, t, k in HELD]


def problem(b: Bind, key: str) -> str:
    """Why this key cannot be used here, or nothing."""
    if key in FIXED:
        return f"{key} always does the same in the tools, so it cannot be changed"
    if key in MODS.values() and b.group != WALK:
        return f"{key} alone works only for walking"
    if b.held and "+" in key and key != "+":
        return "This has to be a single key, because it is held down"
    return ""


def clash(binds: list[Bind], b: Bind, key: str) -> list[Bind]:
    """Others that use the key at the same time."""
    return [o for o in binds if key and o is not b and o.key == key and WHERE[o.group] & WHERE[b.group]]


def restore(binds: list[Bind], saved) -> None:
    """Sets the keys: the saved ones first, then the defaults that are still free."""
    saved = saved if isinstance(saved, dict) else {}
    for b in binds:
        b.key = ""
    mine = [b for b in binds if isinstance(saved.get(b.id), str)]
    for b in mine:
        if not problem(b, saved[b.id]) and not clash(binds, b, saved[b.id]):
            b.key = saved[b.id]
    for b in binds:
        if b not in mine and not clash(binds, b, b.default):
            b.key = b.default


def changed(binds: list[Bind]) -> dict[str, str]:
    return {b.id: b.key for b in binds if b.key != b.default}


class Map:
    """The pressed key -> the default key it stands for, separately for the editor and for walking."""

    def __init__(self, binds: list[Bind] | None = None):
        self.to = {"view": {}, "walk": {}}
        default = {i: int(k) for i, _, _, k in HELD}
        for b in binds or held():
            if not b.held:
                continue
            for w in WHERE[b.group]:
                if c := code(b.key):
                    self.to[w][c] = default[b.id]
        for w in self.to:                               # defaults that nobody uses any more do nothing
            for i, g, _, k in HELD:
                if w in WHERE[g]:
                    self.to[w].setdefault(int(k), 0)
        for a, b in ((K.Key_Less, K.Key_Comma), (K.Key_Greater, K.Key_Period)):                   # the same keys with Shift
            self.to["view"].setdefault(int(a), self.to["view"][int(b)])

    def __call__(self, key, where: str = "view") -> Qt.Key | int:
        c = self.to[where].get(int(key))
        return key if c is None else K(c) if c else 0
