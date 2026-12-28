"""Replacing objects: the selected ones, or all of a kind, with another object."""
from __future__ import annotations

from collections import Counter

import numpy as np
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout

from . import objects as ob
from .ui_library import Library


class ReplaceDialog(QDialog):
    def __init__(self, tools):
        from .app import buttons
        super().__init__(tools.win)
        self.t, self.lib = tools, tools.lib
        self.setWindowTitle("Replace objects")
        lay = QVBoxLayout(self)
        f = QFormLayout()
        lay.addLayout(f)
        self.what = QComboBox()
        self.what.setMaxVisibleItems(30)
        sel = sorted(tools.sel)
        many = Counter(o.name.lower() for o in tools.objs)
        if sel:
            self.what.addItem(f"The selected objects ({len(sel)})", None)
        mine = {tools.objs[i].name.lower() for i in sel}
        for n in sorted(many, key=lambda n: (n not in mine, n)):
            self.what.addItem(f"All {n} on the map ({many[n]})", n)
        f.addRow("Replace", self.what)
        lay.addWidget(QLabel("With"))
        s = self.shelf = Library(tools.win, tall=True)
        s.set(self.lib, tools.view, tools.all, lambda: tools.names)
        s.setMinimumWidth(460)
        s.used.connect(self.accept)
        lay.addWidget(s, 1)
        c = tools.win.cfg.get("replace", {})
        self.high = QCheckBox("Keep the height above the ground", checked=c.get("high", True))
        self.high.setToolTip("Without it the origin of the new object goes exactly where the origin of the old one was")
        self.mid = QCheckBox("Put the middle where the middle of the old object was", checked=c.get("mid", False))
        self.mid.setToolTip("For models whose origin lies in a corner")
        self.turn = QCheckBox("Random rotation", checked=c.get("turn", False))
        for w in (self.high, self.mid, self.turn):
            lay.addWidget(w)
        self.box = buttons(self, "Replace")
        lay.addWidget(self.box)
        s.changed.connect(self._ready)
        if n := tools.name():
            s.choose(n)
        self._ready()

    def _ready(self) -> None:
        self.box.button(QDialogButtonBox.Ok).setEnabled(self.shelf.name() is not None)

    def accept(self) -> None:
        t, n = self.t, self.what.currentData()
        ids = sorted(t.sel) if n is None else [i for i, o in enumerate(t.objs) if o.name.lower() == n]
        name = self.shelf.name()
        if not ids or not name:
            return
        t.win.cfg["replace"] = {"high": self.high.isChecked(), "mid": self.mid.isChecked(), "turn": self.turn.isChecked()}
        before = t.state()
        new = ob.replaced(t.lv, self.lib, [t.objs[i] for i in ids], [name], self.high.isChecked(), self.mid.isChecked(), self.turn.isChecked(),
                          np.random.default_rng())
        for i, o in zip(ids, new):
            t.objs[i] = o
        t.sel = set(ids)
        if t.objs != before:
            t.push(before)
        t.refresh()
        t.say(f"Objects replaced: {len(ids)}. Ctrl+Z undoes it.")
        super().accept()
