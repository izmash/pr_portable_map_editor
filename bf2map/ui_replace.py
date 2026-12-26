"""Replacing objects: the selected ones, or all of a kind, with one object or a random one of several."""
from __future__ import annotations

from collections import Counter

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout)

from . import objects as ob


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
        self.find = QLineEdit(placeholderText="Search, e.g. house, fence, birch", clearButtonEnabled=True)
        f.addRow("With", self.find)
        r = QHBoxLayout()
        lay.addLayout(r)
        self.items, self.chosen = QListWidget(), QListWidget()
        for w in (self.items, self.chosen):
            w.setUniformItemSizes(True)
            w.setMinimumSize(250, 210)
        self.items.itemDoubleClicked.connect(lambda i: self.add(i.text()))
        self.chosen.itemDoubleClicked.connect(lambda i: self.drop())
        mid = QVBoxLayout()
        mid.addStretch(1)
        for t, fn in (("Add →", lambda: self.items.currentItem() and self.add(self.items.currentItem().text())), ("← Remove", self.drop)):
            b = QPushButton(t, clicked=lambda _=0, fn=fn: fn())
            b.setAutoDefault(False)
            mid.addWidget(b)
        mid.addStretch(1)
        self.pic = QLabel(alignment=Qt.AlignCenter)
        self.pic.setFixedSize(250, 140)
        right = QVBoxLayout()
        right.addWidget(self.chosen), right.addWidget(self.pic)
        r.addWidget(self.items, 1), r.addLayout(mid), r.addLayout(right)
        c = tools.win.cfg.get("replace", {})
        self.high = QCheckBox("Keep the height above the ground", checked=c.get("high", True))
        self.high.setToolTip("Without it the origin of the new object goes exactly where the origin of the old one was")
        self.mid = QCheckBox("Put the middle where the middle of the old object was", checked=c.get("mid", False))
        self.mid.setToolTip("For models whose origin lies in a corner")
        self.turn = QCheckBox("Random rotation", checked=c.get("turn", False))
        for w in (self.high, self.mid, self.turn):
            lay.addWidget(w)
        self.note = QLabel("Choose one object, or several to mix them at random.", objectName="hint", wordWrap=True)
        lay.addWidget(self.note)
        self.box = buttons(self, "Replace")
        lay.addWidget(self.box)
        self.wait = QTimer(self, interval=60, timeout=self._picture)
        self.find.textChanged.connect(self.fill)
        self.items.currentTextChanged.connect(self._look), self.chosen.currentTextChanged.connect(self._look)
        self.fill()
        if n := tools.name():
            self.add(n)
        self._ready()

    def fill(self) -> None:
        from .ui_objects import _mask
        text = self.find.text().strip()
        ok = _mask(text)
        self.items.clear()
        self.items.addItems([t.name for t in self.t.all if not text or ok(t.name.lower())][:800])

    def add(self, name: str) -> None:
        if not self.chosen.findItems(name, Qt.MatchFixedString):
            self.chosen.addItem(name)
        self.chosen.setCurrentRow(self.chosen.count() - 1)
        self._ready()

    def drop(self) -> None:
        self.chosen.takeItem(self.chosen.currentRow())
        self._ready()

    def _ready(self) -> None:
        self.box.button(QDialogButtonBox.Ok).setEnabled(self.chosen.count() > 0)

    def _look(self, name: str) -> None:
        self.want = name.lower()
        self.pic.setText("…" if name else "")
        self.wait.start()

    def _picture(self) -> None:
        p = self.t.view.thumbnail(self.want, 240, 135) if self.want else None
        if p is not None or not self.want or self.lib.bounds(self.want) is None:
            self.wait.stop()
            self.pic.setPixmap(QPixmap.fromImage(p)) if p is not None else self.pic.setText("")

    def accept(self) -> None:
        t, n = self.t, self.what.currentData()
        ids = sorted(t.sel) if n is None else [i for i, o in enumerate(t.objs) if o.name.lower() == n]
        names = [self.chosen.item(i).text() for i in range(self.chosen.count())]
        if not ids or not names:
            return
        t.win.cfg["replace"] = {"high": self.high.isChecked(), "mid": self.mid.isChecked(), "turn": self.turn.isChecked()}
        before = t.state()
        new = ob.replaced(t.lv, self.lib, [t.objs[i] for i in ids], names, self.high.isChecked(), self.mid.isChecked(), self.turn.isChecked(),
                          np.random.default_rng())
        for i, o in zip(ids, new):
            t.objs[i] = o
        t.sel = set(ids)
        if t.objs != before:
            t.push(before)
        t.refresh()
        t.say(f"Objects replaced: {len(ids)}. Ctrl+Z undoes it.")
        super().accept()

    def done(self, r) -> None:
        self.wait.stop()
        super().done(r)
