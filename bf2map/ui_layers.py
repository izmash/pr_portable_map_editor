"""Objects that stand only in one game mode: the choice of the layer where new objects go, and its files.

The visible objects (self.objs of ObjectTools) are those of every mode plus the ones of the chosen layer. The rest waits
in self.away, so no tool can touch it by accident.
"""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout

from . import gameplay as gp, modelayers as ml, objects as ob


class Placed(list):
    """The visible objects at one moment, with the hidden ones and the layer that was chosen."""
    away: tuple = ()
    layer: str = ""


class ObjectLayers:
    def _init_layers(self):
        self.away: list[ob.Obj] = []
        self.layer = ""                                 # "" is StaticObjects.con: every mode
        self.docs, self.disks, self.saved = {"": ob.Doc()}, {"": ""}, {}
        self.owners: dict[str, list[ml.ModeLayer]] = {}

    def _layer_box(self) -> QGroupBox:
        b = self.layer_box = QGroupBox("Object layer")
        v = QVBoxLayout(b)
        self.layers = QComboBox(toolTip="New objects go to this layer. Objects of the other modes are hidden meanwhile.")
        self.layers.activated.connect(lambda i: self.show_layer(self.layers.itemData(i)))
        v.addWidget(self.layers)
        self.layer_info = QLabel(objectName="hint", wordWrap=True)
        v.addWidget(self.layer_info)
        h = QHBoxLayout()
        h.addWidget(QPushButton("Add for a mode…", clicked=lambda: self.add_layer(),
                                toolTip="Objects that stand only e.g. in AAS Alt, for bases of another faction"))
        self.b_move = QPushButton("Move selected here", clicked=lambda: self.move_here(),
                                  toolTip="The selected objects will stand only where the chosen layer is loaded")
        h.addWidget(self.b_move)
        v.addLayout(h)
        return b

    # ---- data
    def _load_layers(self, lv, new: bool):
        self._init_layers()
        self.objs = []
        found = [] if new else ml.load(lv.path)
        names = {}
        for l in found:
            for s in l.statics:
                names.setdefault(s.lower(), s)
        for where in ["", *names.values()]:
            f = lv.path / (where or ob.FILE)
            text = f.read_bytes().decode("latin-1") if not new and f.exists() else ""
            if where:
                if not f.exists():
                    continue
                self.owners[where] = ml.owners(found, where)
            self.disks[where] = text
            self.docs[where], objs = ob.parse(text) if text else (ob.Doc(), [])
            objs = [ob.replace(o, where=where) for o in objs]
            (self.away if where else self.objs).extend(objs)
        self.saved = self._by_layer()
        self._fill_layers()

    def _stamp(self):
        """New objects belong to the chosen layer."""
        if any(o.where is None for o in self.objs):
            self.objs = [ob.replace(o, where=self.layer) if o.where is None else o for o in self.objs]

    def _by_layer(self) -> dict[str, list]:
        out = {}
        for o in (*self.objs, *self.away):
            out.setdefault(self.layer if o.where is None else o.where, []).append(o)
        return out

    def state(self) -> Placed:
        self._stamp()
        s = Placed(self.objs)
        s.away, s.layer = tuple(self.away), self.layer
        return s

    def restore(self, s):
        self.objs, self.sel = list(s), set()
        self.away = list(getattr(s, "away", ()))
        if getattr(s, "layer", "") != self.layer:       # the layer was changed since then
            self._split()
        self._fill_layers()
        self.refresh()

    def push(self, before, st=None):
        super().push(before, st)
        self._fill_layers()

    def _split(self):
        everything = [*self.objs, *self.away]
        self.objs = [o for o in everything if o.where in ("", None, self.layer)]
        self.away = [o for o in everything if o.where not in ("", None, self.layer)]

    @property
    def dirty(self) -> bool:
        return self._by_layer() != self.saved

    # ---- choice
    def layer_name(self, where: str) -> str:
        return ", ".join(l.label for l in self.owners.get(where, ())) or where if where else "All modes (default)"

    def _fill_layers(self):
        n = {k: len(v) for k, v in self._by_layer().items()}
        self.layers.clear()
        for w in ["", *self.owners]:
            self.layers.addItem(f"{self.layer_name(w)}: {n.get(w, 0)}", w)
        self.layers.setCurrentIndex(max(self.layers.findData(self.layer), 0))
        self.layer_info.setText("New objects stand in every mode." if not self.layer else
                                f"New objects stand only in {self.layer_name(self.layer)} ({self.layer}).")

    def show_layer(self, where: str):
        if where == self.layer:
            return
        self._stamp()
        self.sel, self.layer = set(), where
        self._split()
        self._fill_layers()
        self.refresh()

    def add_layer(self, mode: str | None = None, size: str | None = None):
        if self.lv is None:
            return
        if mode is None:
            G = self.win.ext[1]
            mine = [(l.modes[0], l.sizes[0]) for l in G.g.layers if len(l.modes) == 1 and len(l.sizes) == 1]
            opts = mine + [(m, s) for m in gp.MODES for s in gp.SIZES if (m, s) not in mine]
            names = [ml.ModeLayer(*o).label + (" (in the game)" if o in mine else "") for o in opts]
            t, ok = QInputDialog.getItem(self.win, "Objects for one mode", "Mode and size:", names, 0, False)
            if not ok:
                return
            mode, size = opts[names.index(t)]
        for w, L in self.owners.items():                # one mode has one file of its own
            if [l.key for l in L] == [(mode, size)]:
                return self.show_layer(w)
        l = ml.ModeLayer(mode, size)
        w = f"StaticObjects_{l.tag}.con"
        self.owners[w] = [l]
        self.docs[w], self.disks[w] = ob.Doc(), ""
        self.show_layer(w)

    def move_here(self):
        if not self.sel:
            return self.say("First select the objects")
        before = self.state()
        for i in self.sel:
            o = self.objs[i]
            if o.where != self.layer:
                self.objs[i] = ob.replace(o, where=self.layer, src=-1)
        if self.objs != before:
            self.push(before)
            self._fill_layers()
            self.refresh()
            self.say(f"The objects now stand in: {self.layer_name(self.layer)}. Ctrl+Z undoes it.")

    # ---- files
    def save(self, bk) -> str:
        now, out, hook = self._by_layer(), "", []
        for w in self.docs:
            objs = now.get(w, [])
            if objs == self.saved.get(w, []):
                continue
            f = self.lv.path / (w or ob.FILE)
            text = f.read_bytes().decode("latin-1") if f.exists() else ""
            if self.disks[w] and text != self.disks[w] and QMessageBox.question(
                    self.win, "Objects changed elsewhere", (f"{f.name} has changed since the map was opened, probably in BF2Editor. "
                                                            "Save my version? The other one goes to the backups.")) != QMessageBox.Yes:
                out += f" {f.name} was not saved."
                continue
            text = ob.dump(self.docs[w], objs, self.lib).replace("\r\n", "\n").replace("\n", "\r\n")
            bk.keep(f).write_bytes(text.encode("latin-1", "replace"))
            self.disks[w], self.saved[w] = text, list(objs)
            out += f" Objects{f' of {self.layer_name(w)}' if w else ''}: {len(objs)}."
            if w:
                hook.append(w)
        self.saved = {k: v for k, v in self.saved.items() if v}
        have = ml.load(self.lv.path) if hook else ()
        for w in hook:
            for l in self.owners[w] if not ml.owners(have, w) else ():
                l = ml.get(have, *l.key)
                have = ml.put(have, ml.replace(l, statics=l.statics + (w,)))
        if hook:
            ml.save(self.lv.path, have, bk)
        return out
