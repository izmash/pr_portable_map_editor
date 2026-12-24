"""Wspólna podstawa dodatkowych zestawów narzędzi okna (obiekty, rozgrywka, dźwięki)."""
from __future__ import annotations

import numpy as np

from . import edit


class Ext:
    TOOLS: list[tuple[str, str, str]] = []      # (klucz, napis, podpowiedź)
    SECTION = ""
    BRUSH: set[str] = set()                     # narzędzia z okręgiem pędzla
    PART = ""                                   # which part of the map its save() writes, see ui_save.PARTS
    KEY = ""                                    # nazwa stanu w historii zmian

    def __init__(self, win):
        self.win = win
        self.page = self.build()

    # ---- do nadpisania
    def build(self): ...
    def select(self, tool: str): ...
    def leave(self): ...
    def set_level(self, lv, new: bool): ...
    def press(self, x, z, mods): ...
    def drag(self, x, z, dt): ...
    def release(self): ...
    def hover(self, p): ...
    def double(self, x, z): ...
    def wheel(self, k: float) -> bool: return False
    def key(self, e) -> bool: return False
    def state(self): ...
    def restore(self, s): ...
    def save(self, bk) -> str: return ""

    @property
    def dirty(self) -> bool:
        return False

    @property
    def lv(self):
        return self.win.lv

    @property
    def view(self):
        return self.win.view

    @property
    def tool(self) -> str:
        return self.win.tool

    @property
    def active(self) -> bool:
        return any(t[0] == self.tool for t in self.TOOLS)

    def say(self, text: str) -> None:
        self.win.statusBar().showMessage(text)

    def push(self, before, st: edit.Stroke | None = None) -> None:
        """Zapisuje zmianę w historii razem z ewentualną zmianą terenu."""
        st = st or edit.Stroke(self.lv)
        st.extra = {**(st.extra or {}), self.KEY: (before, self.state())}
        self.win.history.push(st)
        self.win._title()

    def ground(self, x, z, lift=0.0) -> np.ndarray:
        x, z = np.asarray(x, float), np.asarray(z, float)
        return np.stack([x, self.lv.height_at(x, z) + lift, z], -1)

    def circle(self, x, z, r, color, n=48):
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        return self.ground(x + r * np.cos(a), z + r * np.sin(a), 0.4), color, True
