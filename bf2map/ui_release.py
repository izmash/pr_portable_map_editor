"""Window that packs the map into the archives of a released PR map."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import objects as ob
from . import release as rl


def mb(n: float) -> str:
    return f"{n / 1e6:.1f} MB" if n < 1e8 else f"{n / 1e6:.0f} MB"


def group(c: rl.Content) -> str:
    """Pack the content comes from: the first folders of its path."""
    k = next(iter(next(iter(c.files.values()))))
    p = k.split("/")
    return "/".join(p[:2]) if len(p) > 2 else p[0]


class PackDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.plan = win, None
        self.setWindowTitle("Pack the map for the game")
        self.resize(760, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(("Makes server.zip, client.zip and archives with custom content, like the maps released with PR. "
                              "The map you work on stays as it is."), wordWrap=True))
        row = QHBoxLayout()
        lay.addLayout(row)
        row.addWidget(QLabel("Put it in"))
        pr = rl.pr_folder(win.mod)
        self.where = QLineEdit(str(win.cfg.get("packed") or (pr / "levels" if pr else win.mod.parent)))
        row.addWidget(self.where)
        row.addWidget(QPushButton("Choose…", clicked=self.choose, autoDefault=False))
        self.target = QLabel(objectName="hint", wordWrap=True)
        lay.addWidget(self.target)
        self.where.textChanged.connect(self.count)
        self.head = QLabel("<b>Custom content</b>", wordWrap=True)
        lay.addWidget(self.head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Content", "Size", "Files", "Why"])
        self.tree.setColumnWidth(0, 330)
        self.tree.itemChanged.connect(self.count)
        lay.addWidget(self.tree, 3)
        row = QHBoxLayout()
        lay.addLayout(row)
        row.addWidget(QPushButton("Add folder…", clicked=lambda: self.add(True), autoDefault=False))
        row.addWidget(QPushButton("Add file…", clicked=lambda: self.add(False), autoDefault=False))
        row.addStretch(1)
        lay.addWidget(QLabel("<b>Before you give the map to others</b>"))
        self.notes = QListWidget(wordWrap=True)
        lay.addWidget(self.notes, 1)
        self.sum = QLabel(wordWrap=True)
        lay.addWidget(self.sum)
        row = QHBoxLayout()
        lay.addLayout(row)
        self.b_open = QPushButton("Show folder", clicked=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.dst()))), autoDefault=False)
        self.b_pack = QPushButton("Pack", clicked=self.pack)
        row.addWidget(self.b_open), row.addStretch(1), row.addWidget(self.b_pack), row.addWidget(QPushButton("Close", clicked=self.close, autoDefault=False))

    # ---- what goes in
    def look(self):
        """Reads the map and the released mod in the background, then fills the lists."""
        w = self.win
        lv, mod, lib, roads, suffix = w.lv, w.mod, w.ext[0].lib, dict(w.templates), w.ext[1].setup.suffix

        def job(say):
            say("Reading the map")
            p = rl.plan(lv)
            pr = rl.pr_folder(mod)
            if pr:
                say("Reading what the released mod has")
                more, notes = rl.find_custom(lv, lib, ob.Models(lib, mod, lv.path, suffix), rl.released(pr), roads, say)
                p.custom += more
                p.notes += notes
                p.compared = True
            return p
        w._run("Looking at the map…", job, self.fill)

    def fill(self, p: rl.Plan):
        self.plan = p
        self.tree.clear()
        self.groups = {}
        for c in p.custom:
            self._item(c)
        self.notes.clear()
        if not p.compared:
            self.notes.addItem("The released mod (mods/pr) was not found, so custom objects could not be looked for. Add them by hand")
        self.notes.addItems(p.notes)
        if p.left:
            tops = sorted({r if "/" not in r or rl.TOPS.match(r.split("/")[0].lower()) else f"folder {r.split('/')[0]}" for r in p.left})
            self.notes.addItem(f"Not packed, because the game does not read it there: {', '.join(tops[:12])}" + (" and more" if len(tops) > 12 else ""))
        if not self.notes.count():
            self.notes.addItem("Nothing is missing")
        self.count()

    def _item(self, c: rl.Content):
        g = "Files of this map" if c.why == "comes with the map" else group(c)
        if g not in self.groups:
            q = self.groups[g] = QTreeWidgetItem(self.tree, [g])
            q.setFlags(q.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate)
        i = QTreeWidgetItem(self.groups[g], [c.name, mb(c.size), str(c.count), c.why])
        i.setData(0, Qt.UserRole, c)
        i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
        i.setCheckState(0, Qt.Checked)

    def items(self):
        return [self.tree.topLevelItem(a).child(b) for a in range(self.tree.topLevelItemCount()) for b in range(self.tree.topLevelItem(a).childCount())]

    def chosen(self) -> list[rl.Content]:
        return [i.data(0, Qt.UserRole) for i in self.items() if i.checkState(0) == Qt.Checked]

    def dst(self) -> Path:
        return Path(self.where.text().strip() or ".") / self.win.lv.name

    def count(self, *_):
        d = self.dst()
        self.b_open.setEnabled(d.exists())
        self.target.setText(f"The map will be in {d}" + (". There already is a map with this name: it will be moved to the backups" if d.exists() else ""))
        if self.plan is None:
            return
        C = self.chosen()
        files = {(z, k): p for c in C for z, m in c.files.items() for k, p in m.items()}
        own = {k: v for k, v in self.plan.files.items()}
        n = sum(map(len, own.values()))
        self.sum.setText(f"Map: {n} files, {mb(sum(p.stat().st_size for m in own.values() for p in m.values()))}. Custom content: {len(files)} files, "
                         f"{mb(sum(p.stat().st_size for p in files.values()))}. The archives will be smaller.")
        self.head.setText("<b>Custom content</b>: what the released mod does not have. Players need it, or they cannot load the map." if self.items() else
                          "<b>Custom content</b>: this map uses only what the released mod has.")

    def add(self, folder: bool):
        start = str(self.win.mod / "objects")
        f = QFileDialog.getExistingDirectory(self, "Folder with custom content", start) if folder else \
            QFileDialog.getOpenFileName(self, "Custom file", start, "BF2 files (*.con *.tweak *.staticmesh *.bundledmesh *.skinnedmesh *.collisionmesh *.dds *.tga *.ogg *.wav *.dat)")[0]
        if f:
            self.put(Path(f))

    def put(self, f: Path):
        try:
            c = rl.folder_content(f)
        except ValueError as e:
            QMessageBox.information(self, "Pack the map for the game", str(e))
            return
        self._item(c)
        self.count()

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for the packed map", self.where.text())
        if d:
            self.where.setText(d)

    # ---- packing
    def pack(self):
        from .app import BACKUPS
        lv, dst, p, C = self.win.lv, self.dst(), self.plan, self.chosen()
        if p is None:
            return
        me, it = lv.path.resolve(), dst.resolve()
        if it == me or me in it.parents or it in me.parents:
            QMessageBox.information(self, "Pack the map for the game", "This is the map you are working on. Choose another folder, so that the packed map does not replace it.")
            return
        old = None
        if dst.exists():
            old = BACKUPS / lv.name / time.strftime("packed_%Y-%m-%d_%H-%M-%S")
            if QMessageBox.question(self, "Pack the map for the game", f"{dst}\nalready exists. Move it to the backups and put the packed map there?\n\n{old}") != QMessageBox.Yes:
                return
        self.win.cfg["packed"] = self.where.text().strip()
        self.win._save_cfg()

        def job(say):
            made = dst if old is None else dst.with_name(f".{dst.name}_new_{int(time.time())}")
            sizes = rl.write(lv, p, C, made, say)
            if old is not None:
                old.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.move(str(dst), str(old))
                except OSError as e:
                    shutil.rmtree(made, ignore_errors=True)
                    raise OSError(f"The old map could not be moved. Close the game and try again.\n{e}") from e
                made.rename(dst)
            return sizes
        self.win._run("Packing the map…", job, self.done_)

    def done_(self, sizes: dict[str, int]):
        self.sizes = sizes
        self.sum.setText("<b>Done.</b> " + ", ".join(f"{k} {mb(v)}" for k, v in sizes.items()) + f"<br>{self.dst()}")
        self.b_open.setEnabled(True)
        self.win.statusBar().showMessage(f"The map is packed in {self.dst()}")
