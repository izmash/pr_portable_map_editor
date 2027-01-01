"""Saving the map in parts and compiling it for the game, like "Choose Items To Save" in BF2Editor."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout)

from . import archives, around, compiler, fields, growth, junctions, level, newlevel, plant_atlas, roads
from .highres import played
from .terrain_compile import _vec
from .ui_shell import beside

PARTS = {"terrain": ("Terrain", "Heights, surroundings and water level"),
         "textures": ("Terrain textures", "Painted detail and colour, ground layers, material map"),
         "roads": ("Roads and junctions", "Road shapes and their meshes"),
         "fields": ("Fields", "Crops merged into objects"),
         "overgrowth": ("Overgrowth", "Trees and bushes: the painted map and the sets"),
         "undergrowth": ("Undergrowth", "Grass: the painted map and the sets"),
         "objects": ("Objects", "Static objects of all modes"),
         "moving": ("Moving objects", "Elevators, gates, doors and buttons"),
         "gameplay": ("Gameplay", "Flags, spawners, combat areas, factions and tickets"),
         "sky": ("Sky, fog and water", "Light, fog, sky, view distance, texture suffix and the look of water"),
         "sounds": ("Sounds", "Ambient sounds")}
COMPILED = {"terrain": ("Compiled terrain", "terraindata.raw: what the game draws and what soldiers walk on"),
            "textures": ("Compiled terrain textures", "Colormaps, Detailmaps and LowDetailmaps"),
            "overgrowth": ("Overgrowth atlas and collisions", "Tree textures in one image and the position of every tree"),
            "undergrowth": ("Undergrowth atlas", "Grass textures in one image and the grass models")}


class SaveDialog(QDialog):
    def __init__(self, win, compile_all: bool = False):
        super().__init__(win)
        self.setWindowTitle("Compile map" if compile_all else "Save selected parts")
        changed, waiting = win.changed(), compiler.waiting(win.lv) if not win.new_level else dict.fromkeys(compiler.PARTS)
        later = {"textures"} if win.ground_later() and not compile_all else set()
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        lay.addLayout(row)
        self.boxes: dict[str, dict[str, QCheckBox]] = {}
        for title, table, on, note in (("Save", PARTS, set() if compile_all and not win.new_level else changed, "changed"),
                                       ("Compile for the game", COMPILED, set(COMPILED) if compile_all else set(waiting) - later, "needs compiling")):
            g = QGroupBox(title)
            v = QVBoxLayout(g)
            B = self.boxes[title] = {}
            have = changed if table is PARTS else set(waiting)
            for k, (name, about) in table.items():
                b = B[k] = QCheckBox(name + (f"  ({note})" if k in have else ""), checked=k in on, toolTip=about)
                b.setEnabled(not win.new_level and (table is COMPILED or k in have))
                v.addWidget(beside(b, about))
            v.addStretch(1)
            q = QHBoxLayout()
            for t, x in (("All", True), ("None", False)):
                q.addWidget(QPushButton(t, autoDefault=False, enabled=not win.new_level,
                                        clicked=lambda _=0, B=B, x=x: [b.setChecked(x) for b in B.values() if b.isEnabled()]))
            v.addLayout(q)
            row.addWidget(g)
        # compiled files are made from saved ones
        S, C = self.boxes.values()
        if not compile_all and win.cfg.get("compile", True):
            for k in {q for p, L in {"terrain": ("terrain", "overgrowth"), "textures": ("textures",), "overgrowth": ("overgrowth",), "undergrowth": ("undergrowth",)}.items()
                      if p in changed for q in L} - later:
                C[k].setChecked(True)
        for k, need in (("terrain", ("terrain",)), ("textures", ("textures",)), ("overgrowth", ("terrain", "overgrowth")), ("undergrowth", ("undergrowth",))):
            def link(on, need=need):
                for n in need if on else ():
                    if n in changed:
                        S[n].setChecked(True)
            C[k].toggled.connect(link)
            link(C[k].isChecked())
        lay.addWidget(QLabel("A new map is always saved whole." if win.new_level else
                             "Previous versions of the files go to the backups. Lightmaps are baked separately, in Finish > Bake shadows.", wordWrap=True))
        b = QDialogButtonBox()
        b.addButton("Save" if not compile_all else "Compile", QDialogButtonBox.AcceptRole)
        b.addButton("Cancel", QDialogButtonBox.RejectRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)

    def picked(self) -> tuple[set[str], set[str]]:
        return tuple({k for k, b in B.items() if b.isChecked()} for B in self.boxes.values())


class Saving:
    """The part of the main window that saves and compiles."""
    road_lag = field_lag = False                        # the terrain was saved, but roads or fields still follow the old one

    def changed(self) -> set[str]:
        """Parts with unsaved changes."""
        lv = self.lv
        if lv is None:
            return set()
        if self.new_level:
            return set(PARTS)
        out = {e.PART for e in self.ext if e.PART and e.dirty}
        D, T = lv.dirty, lv.dirty_tiles
        if D & {"height", "secondary", "sea", "geo", "game"}:
            out.add("terrain")
        if D & {"ground", "mat", "slots"} or lv.low_changed or any(T.values()):
            out.add("textures")
        if self.roads_dirty or self.junc_dirty or self.road_lag or "junctions" in D or junctions.outdated(lv):
            out.add("roads")
        if self.fields_dirty or self.field_lag or D & {"fields_hook", "archives"}:
            out.add("fields")
        for k, n in (("over", "overgrowth"), ("under", "undergrowth")):
            if D & {k, k + "_def"}:
                out.add(n)
        return out

    def ground_later(self) -> bool:
        """The user paints the ground and does not want to wait for its textures after every save."""
        return self.cfg.get("compile", True) and not self.cfg.get("compile_ground", True) and self.tool in self.sections["Ground"] and not self.new_level

    def compile_ground_left(self) -> None:
        """Compiles ground textures that saving left out. They are made from the saved files, so unsaved painting does not matter,
        but changed layers do: those wait for the next save."""
        lv = self.lv
        if lv is None or self.new_level or "ground" in lv.dirty or not self.cfg.get("compile", True) or self.cfg.get("compile_ground", True):
            return
        todo = {k: v for k, v in compiler.waiting(lv).items() if k == "textures"}
        if todo:
            notes = self.compile(level.Backup(self.backups, lv.path), todo)
            self.statusBar().showMessage("Compiled the ground textures for the game.")
            if notes:
                QMessageBox.information(self, "Compiling", "\n\n".join(notes))

    def compile_ground(self) -> bool:
        """Saves and compiles only the ground textures."""
        if self.lv is None:
            return False
        if self.new_level:
            return self.save(None, set(compiler.PARTS))
        if "textures" not in self.changed() and "textures" not in compiler.waiting(self.lv):
            self.statusBar().showMessage("The game already has the current ground textures.")
            return True
        return self.save({"textures"}, {"textures"})

    def save_as_parts(self, compile_all: bool = False) -> bool:
        if self.lv is None:
            return False
        d = SaveDialog(self, compile_all)
        return bool(d.exec()) and self.save(*d.picked())

    def save(self, parts: set[str] | None = None, comp: set[str] | None = None) -> bool:
        """parts: what to save, None: everything that changed. comp: what to compile fully, None: what has changed, if the user wants it."""
        lv = self.lv
        if lv is None:
            return False
        parts, later = set(PARTS) if parts is None or self.new_level else set(parts), self.ground_later()      # a new map is compiled whole
        if "fields" in parts and self.fields_dirty and self._legacy() and not level.state_file(lv.path, fields.STATE_FILE).exists():
            n = self._legacy()
            if QMessageBox.question(self, "Merge fields?", (
                    f"Fields.con of this map has {n} separate clumps. They will be merged into objects: {len(self.fields)}. "
                    "The old file goes to the backups. Continue?")) != QMessageBox.Yes:
                return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            bk, msg = self._write(parts)
        except (OSError, ValueError) as e:
            hint = "\n\nNo permission to write to this folder." if isinstance(e, PermissionError) else ""
            QMessageBox.critical(self, "Saving failed", f"{e}{hint}")
            return False
        finally:
            QApplication.restoreOverrideCursor()
        notes = []
        if comp is None:
            if self.cfg.get("compile", True):
                notes = self.compile(bk, {k: v for k, v in compiler.waiting(lv).items() if not later or k != "textures"})
        elif comp:
            left = compiler.waiting(lv)
            notes = self.compile(bk, {k: left.get(k, ["all"]) for k in comp})
        if bk.count:
            msg += f" Backup: {bk.count} files."
        left = compiler.waiting(lv)
        if left:
            msg += " Not compiled yet: " + ", ".join(compiler.NAMES[k] for k in left) + "."
            if comp is None and "textures" in left and later:
                msg += " The textures will be compiled when you leave the Ground section."
        self.statusBar().showMessage(msg)
        if notes:
            QMessageBox.information(self, "Compiling", "\n\n".join(notes))
        self._remember(lv.path)
        self._title()
        return True

    def _write(self, parts: set[str]) -> tuple[level.Backup, str]:
        lv = self.lv
        if self.new_level:
            newlevel.write_skeleton(lv)
            self.new_level = False
            self.pictures.saved()
        bk = level.Backup(self.backups, lv.path)
        old = level.rename_old_files(lv.path, bk)
        D, T = set(lv.dirty), {k: set(v) for k, v in lv.dirty_tiles.items()}
        far, size = around.changed(lv), lv.far_tiling is not None
        has_fields = level.state_file(lv.path, fields.STATE_FILE).exists()
        sun = lambda: [_vec(level._read(lv.path / "Sky.con"), k, ()) for k in ("terrain.sunColor", "terrain.GIColor")]
        plants = lambda: plant_atlas.placed_plants(level._read(lv.path / "StaticObjects.con"))
        light, by_hand = sun(), plants()

        road_msg = ""
        if "roads" in parts:                            # before the terrain, which forgets what has changed
            moved = roads.touched(played(lv), self.roads, self.h_saved, self.templates) if "height" in D or self.road_lag else set()
            shapes = self._junction_shapes()
            now = {j: self._shapes[j][0] for j in shapes}
            redo = {j for j in now.keys() | self.junc_disk.keys() if now.get(j) != self.junc_disk.get(j)}
            if junctions.outdated(lv):
                redo |= now.keys()
            under = {n for j in redo for k in (now.get(j), self.junc_disk.get(j)) if k for n in (q[0] for q in k[1])}
            moved |= under & {r.name for r in self.roads}       # a road is cut out under a junction
            moved |= roads.smeared(lv, self.roads, self.templates)
            road_work = self.roads_dirty or moved
            junc_work = redo or self.junc_dirty or "junctions" in D or old or any(q[0] in moved for k in now.values() for q in k[1])
        saved = level.save(lv, self.backups, parts, bk)
        assert saved is bk
        names = [n for k, n in (("terrain", "terrain"), ("textures", "terrain textures")) if k in parts]
        if "terrain" in parts and D & {"height", "secondary", "sea"}:
            compiler.mark(lv, "terrain")
            if "height" in D:
                compiler.mark(lv, "overgrowth", "places")
                self.road_lag, self.field_lag = "roads" not in parts and bool(self.roads), "fields" not in parts and has_fields
        if "textures" in parts:
            tiles = {f"tx{c:02d}x{r:02d}" for k in ("color", "weights") for r, c in T.get(k, ())}
            if "ground" in D:
                compiler.mark(lv, "terrain")
                tiles |= set(compiler.tile_names(lv))
            tiles |= {f"tx_s{i}" for i in far}
            if size:                                    # the size of the low detail texture is a part of the compiled terrain
                compiler.mark(lv, "terrain")
            if tiles:
                compiler.mark(lv, "textures", *tiles)
        kinds = {k for k, n in (("over", "overgrowth"), ("under", "undergrowth")) if n in parts}
        done = growth.save(lv, self.growth, bk, kinds, self.meshes)
        if "overgrowth" in parts:
            if "over_def" in D:
                compiler.mark(lv, "overgrowth")
            elif "over" in D:
                compiler.mark(lv, "overgrowth", "places")
        if "undergrowth" in parts and "under_def" in D:
            compiler.mark(lv, "undergrowth")
        if "roads" in parts:
            lv.dirty.discard("junctions")
            if road_work:
                roads.relink(self.roads, self.road_disk)
                r = roads.export(played(lv), self.roads, self.templates, bk, moved, set(self.road_disk), junctions.holes(shapes))
                road_msg += f" Roads: {r['count']} meshes."
                wait = [q.name for q in self.roads if q.raised]
                if wait:
                    road_msg += " In the game these still lie on the old terrain, because it is not fitted to them: " + ", ".join(wait[:5]) + ("…" if len(wait) > 5 else "") + "."
                if r["skipped"]:
                    road_msg += " Without a mesh (no template or outside the map): " + ", ".join(r["skipped"]) + "."
            if junc_work:
                road_msg += f" Junctions: {junctions.export(played(lv), self.junctions, shapes, self.look, bk)}."
        if "fields" in parts:
            lv.dirty.discard("fields_hook")
        if fields.hook_missing(lv):
            fields._hook_init(lv, bk)
        msg = ""
        for e in self.ext:
            if e.PART in parts:
                msg += e.save(bk)
        if "roads" in parts:
            self._road_sync()
            self.road_lag = False
        if "fields" in parts and (self.fields_dirty or self.field_lag or "height" in D and "terrain" in parts and has_fields):
            r = fields.export(played(lv), self.fields, self.crops, bk)
            self.fields_dirty = self.field_lag = False
            msg += f" Fields: {r['count']} objects from {r['clumps']} plants and clumps ({r['bytes'] / 1e6:.1f} MB)."
        notes = archives.pack(lv, bk)
        if not notes:
            lv.dirty.discard("archives")
        msg += "".join(f" Note: {n}." for n in notes)
        if sun() != light:                              # the light is a part of the compiled terrain
            compiler.mark(lv, "terrain")
            if (lv.path / "Editor" / "Colormaps" / "tx_s0.dds").exists():
                compiler.mark(lv, "textures", *(f"tx_s{i}" for i in range(8)))
        if plants() != by_hand:
            compiler.mark(lv, "overgrowth")
        if done:
            msg += " Saved: " + " and ".join(done) + "."
        whole = parts == set(PARTS)
        return bk, f"Saved {lv.name}." + ("" if whole or not names else " Saved: " + " and ".join(names) + ".") + road_msg + msg

    def compile(self, bk: level.Backup, todo: dict[str, list[str]]) -> list[str]:
        """Compiles in the background and waits, showing the progress. The window cannot be used in the meantime."""
        if not todo:
            return []
        from .app import Worker
        lv, box, loop = self.lv, {}, QEventLoop()
        d = QProgressDialog("Compiling…", None, 0, 100, self)
        d.setWindowTitle("Compiling the map for the game")
        d.setWindowModality(Qt.WindowModal)
        d.setMinimumDuration(0)
        d.setAutoReset(False)
        d.setValue(0)
        state = ["", 0.0]

        def work(say):
            def step(text, f):
                state[:] = text, f
                say(text)
            return compiler.run(lv, self.growth, self.meshes, Path(self.mod), bk, todo, step)
        w = self.worker = Worker(work, self)
        w.progress.connect(lambda t: (d.setLabelText(t), d.setValue(int(min(state[1], .99) * 100))))
        w.done.connect(lambda r: (box.update(notes=r), loop.quit()))
        w.failed.connect(lambda m: (box.update(notes=["Compiling failed: " + m]), loop.quit()))
        w.start()
        loop.exec(QEventLoop.AllEvents)
        w.wait()
        d.close()
        d.deleteLater()
        return box.get("notes", [])
