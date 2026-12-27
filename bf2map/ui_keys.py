"""The window where the user sets the keys."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import keys


class KeysDialog(QDialog):
    wait = None                                         # the row that waits for a key; Qt asks before __init__ ends

    def __init__(self, win, binds: list[keys.Bind]):
        from .app import buttons
        super().__init__(win)
        self.setWindowTitle("Keys")
        self.resize(560, 640)
        self.binds = [replace(b) for b in binds]
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Double-click a row and press the new key, or a combination such as Ctrl+Shift+K.", wordWrap=True))
        self.find = QLineEdit(placeholderText="Search, e.g. forward, grid, smooth", clearButtonEnabled=True)
        self.find.textChanged.connect(self._filter)
        lay.addWidget(self.find)
        self.tree = QTreeWidget(columnCount=2)
        self.tree.setHeaderLabels(["Action", "Key"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        self.tree.setExpandsOnDoubleClick(False)
        lay.addWidget(self.tree, 1)
        self.rows, tops = [], {}
        for b in self.binds:
            if b.group not in tops:
                tops[b.group] = QTreeWidgetItem(self.tree, [b.group])
                tops[b.group].setFlags(Qt.ItemIsEnabled)
            self.rows.append(QTreeWidgetItem(tops[b.group], [b.text, ""]))
        self.tree.expandAll()
        self.tree.itemDoubleClicked.connect(lambda i, _: self.listen(i))
        r = QHBoxLayout()
        self.b_set, self.b_none, self.b_def = (QPushButton(t, autoDefault=False, clicked=lambda _=0, f=f: f()) for t, f in (
            ("Change…", lambda: self.listen(self.tree.currentItem())), ("No key", lambda: self.give("")), ("Default", self.default)))
        for q in (self.b_set, self.b_none, self.b_def):
            r.addWidget(q)
        r.addStretch(1)
        r.addWidget(QPushButton("Restore all defaults", autoDefault=False, clicked=lambda: self.defaults()))
        lay.addLayout(r)
        self.note = QLabel(" ", objectName="hint", wordWrap=True)
        self.note.setMinimumHeight(34)
        lay.addWidget(self.note)
        self.box = buttons(self, "Save")
        self.box.button(QDialogButtonBox.Ok).setAutoDefault(False)
        lay.addWidget(self.box)
        self.tree.currentItemChanged.connect(lambda *_: self._stop())
        self.tree.viewport().installEventFilter(self), self.tree.installEventFilter(self)
        self.show_keys()

    def bind(self) -> keys.Bind | None:
        i = self.tree.currentItem()
        return self.binds[self.rows.index(i)] if i in self.rows else None

    def show_keys(self) -> None:
        for i, b in zip(self.rows, self.binds):
            i.setText(1, "Press a key…" if i is self.wait else b.key or "–")
            f = i.font(1)
            f.setBold(b.key != b.default)               # what the user has changed
            i.setFont(1, f)
        b = self.bind()
        for q in (self.b_set, self.b_none, self.b_def):
            q.setEnabled(b is not None)

    def _filter(self, text: str) -> None:
        t = text.lower().split()
        for i, b in zip(self.rows, self.binds):
            i.setHidden(not all(w in f"{b.group} {b.text} {b.key}".lower() for w in t))
        for k in range(self.tree.topLevelItemCount()):
            g = self.tree.topLevelItem(k)
            g.setHidden(all(g.child(c).isHidden() for c in range(g.childCount())))

    # ---- changing ----
    def listen(self, item) -> None:
        if item not in self.rows:
            return
        self.tree.setCurrentItem(item)
        self.wait = item
        self.note.setText("Press the new key. Esc leaves the old one.")
        self.tree.setFocus()
        self.show_keys()

    def _stop(self) -> None:
        self.wait = None
        self.show_keys()

    def event(self, e) -> bool:
        if self.wait is not None and e.type() == QEvent.ShortcutOverride:
            e.accept()
            return True
        return super().event(e)

    def eventFilter(self, o, e) -> bool:
        if self.wait is not None and e.type() in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
            e.accept()
            if not e.isAutoRepeat():
                k = keys.pressed(e)
                alone = k in keys.MODS            # Ctrl may be the beginning of a combination: it counts when released
                if e.type() == (QEvent.KeyRelease if alone else QEvent.KeyPress):
                    self.pressed(k, Qt.NoModifier if alone else e.modifiers())
            return True
        return super().eventFilter(o, e)

    def pressed(self, key, mods) -> None:
        if key == Qt.Key_Escape:
            self.note.setText(" ")
            self._stop()
        elif n := keys.name(key, mods):
            self.give(n)
        else:
            self.note.setText("This key cannot be used")

    def give(self, key: str) -> None:
        b = self.bind()
        if b is None:
            return
        if why := keys.problem(b, key):
            self.note.setText(why + ".")
            return                                      # still waiting for another key
        lost = keys.clash(self.binds, b, key)
        for o in lost:
            o.key = ""
        b.key = key
        self.note.setText(" " if not lost else f"{key} was used by “" + "”, “".join(f"{o.group}: {o.text}" for o in lost) + "”, which has no key now.")
        self._stop()

    def default(self) -> None:
        if b := self.bind():
            self.give(b.default)

    def defaults(self) -> None:
        for b in self.binds:
            b.key = b.default
        self.note.setText("All keys are the default ones again. Save keeps them.")
        self._stop()
