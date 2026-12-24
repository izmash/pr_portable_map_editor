"""All settings of a vehicle spawner, a player spawn point, a flag or a combat area, like the Tweaker panel of BF2Editor."""
from __future__ import annotations

import re
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget)

from . import gameplay as gp

# (key, name, kind, value the game assumes when the line is missing, hint)
# kinds: int, sec (seconds), flag (1 or no line), bool (written as 0 and 1), text, team
FIELDS = {
    "O": [("minSpawnDelay", "Respawns after at least", "sec", 0, "Time from the loss of the vehicle. 99999 means it never comes back."),
          ("maxSpawnDelay", "Respawns after at most", "sec", 0, "The game draws a time between these two"),
          ("spawnDelayAtStart", "Wait for it at the start of the round too", "flag", 0, "Otherwise the first vehicle stands there from the beginning"),
          ("TimeToLive", "Abandoned vehicle disappears after", "sec", 0, "Counted when nobody is near it. 99999 means never."),
          ("Distance", "How far away counts as abandoned", "int", 0, "Metres from the spawner"),
          ("maxNrOfObjectSpawned", "How many may exist at once", "int", 1, "E.g. supply crates: 3"),
          ("team", "Works for", "team", 0, "Only while this team holds the flag"),
          ("teamOnVehicle", "Only its team may use the vehicle", "flag", 0, ""),
          ("holdObject", "Holds the object in place", "flag", 0, "")],
    "S": [("setGroup", "Group", "int", 0, "Spawn points of one flag that belong together, 0 means none"),
          ("setSpawnPositionOffset", "Shift from the point", "text", "0/1.25/0", "x/height/z, so that soldiers do not appear inside the ground"),
          ("setAllowSpawnCloseToVehicle", "May appear next to a vehicle", "flag", 0, ""),
          ("setScatterSpawnPositions", "Scatter the soldiers around the point", "flag", 0, ""),
          ("setOnlyForAI", "Only for bots", "flag", 0, ""), ("setOnlyForHuman", "Only for people", "flag", 0, ""),
          ("setEnterOnSpawn", "The soldier appears inside the nearest vehicle", "flag", 0, ""),
          ("setAIEnterOnSpawn", "Bots appear inside the nearest vehicle", "flag", 0, ""),
          ("setSpawnAsParaTroper", "Appears with a parachute", "flag", 0, "Put the point high in the air"),
          ("setSpawnPreventionDelay", "Pause between two soldiers", "sec", 0, "")],
    "C": [("radius", "Capture radius", "int", 10, "Metres"),
          ("team", "Belongs at the start to", "team", 0, ""), ("unableToChangeTeam", "Cannot be captured (main base)", "flag", 0, ""),
          ("onlyTakeableByTeam", "Can be captured only by", "team", 0, ""),
          ("timeToGetControl", "Capture time", "sec", 0, ""), ("timeToLoseControl", "Loss time", "sec", 0, ""),
          ("minNrToTakeControl", "Soldiers needed to capture it", "int", 1, ""),
          ("areaValueTeam1", "Value for team 1", "int", 0, "Once the flags of a team add up to 100, the enemy starts losing tickets"),
          ("areaValueTeam2", "Value for team 2", "int", 0, ""),
          ("enemyTicketLossWhenCaptured", "Tickets the enemy loses on capture", "int", 0, ""),
          ("showOnMinimap", "Visible on the minimap", "bool", 1, ""), ("hoistFlag", "The flag goes up and down the pole", "bool", 1, ""),
          ("loseControlWhenEnemyClose", "Lost when only enemies are near", "bool", 1, ""),
          ("disableIfEnemyInsideRadius", "Nobody spawns while an enemy is inside", "flag", 0, ""),
          ("disableWhenLosingControl", "Nobody spawns while it is being lost", "flag", 0, ""),
          ("isHemisphere", "The radius counts only upwards", "flag", 0, ""),
          ("radiusOffset", "Shift of the capture area", "text", "", "x/height/z"),
          ("minimapNameOffset", "Shift of the name on the map", "text", "", "x/y in pixels")]}
WHO = [(4, "everyone"), (0, "land vehicles"), (1, "boats"), (2, "planes"), (3, "helicopters"), (5, "special (value 5, used by PR scripts)")]
AREAS = ["map border for everyone", "no entry for team 1", "no entry for team 2"]


def _find(names: list[str], box: QLineEdit):
    c = QCompleter(names, box)
    c.setFilterMode(Qt.MatchContains)
    c.setCaseSensitivity(Qt.CaseInsensitive)
    c.setMaxVisibleItems(14)
    box.setCompleter(c)


class ItemDialog(QDialog):
    """Everything about one flag, spawner or spawn point. Applied with OK as one step of the history."""

    def __init__(self, tools, item: gp.Item):
        from .app import buttons, spin
        super().__init__(tools.win)
        self.t, self.item, self.w = tools, item, {}
        self.setWindowTitle({"O": "Vehicle spawner", "S": "Player spawn point", "C": "Flag or base"}[item.kind])
        self.resize(560, 640)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        lay.addLayout(f)
        self.name = QLineEdit(item.name)
        f.addRow("Name", self.name)
        if item.kind == "C":
            self.id = spin(item.id, 1, 9999, 1, 0)
            f.addRow("Number", self.id)
        else:
            self.cp = QComboBox()
            for c in tools.g.of(tools.lid, "C"):
                self.cp.addItem(f"{tools.short(c)} ({c.id})", c.id)
            if self.cp.findData(item.id) < 0:
                self.cp.addItem(f"number {item.id}, which this mode does not have" if item.id else "no flag", item.id)
            self.cp.setCurrentIndex(self.cp.findData(item.id))
            f.addRow("Belongs to", self.cp)
        self.cars = {}
        if item.kind == "O":
            lib = tools.win.ext[0].lib
            names = sorted(lib.templates[k].name for k in lib.vehicles if k in lib.templates) if lib else []
            for t in (1, 2):
                q = self.cars[t] = QLineEdit(item.vehicles.get(t, ""), placeholderText="nothing for this team", clearButtonEnabled=True)
                _find(names, q)
                f.addRow(f"When {tools.team(t)} holds it", q)
        P, R = item.pos, item.rot or (0.0, 0.0, 0.0)
        g, self.num = QGridLayout(), {}
        for i, (k, v) in enumerate(zip(("x", "height", "z", "rotation", "pitch", "roll"), (*P, *R))):
            q = self.num[k] = spin(v, -9999, 9999, .5 if i < 3 else 5, 3 if i < 3 else 1, " m" if i < 3 else "°")
            g.addWidget(QLabel(k), i // 3 * 2, i % 3)
            g.addWidget(q, i // 3 * 2 + 1, i % 3)
        f.addRow("Position", g)
        f.addRow("", QPushButton("Put on the ground", autoDefault=False, clicked=self._ground))

        b = QGroupBox("Settings")
        f = QFormLayout(b)
        f.setLabelAlignment(Qt.AlignLeft)
        for key, text, kind, base, hint in FIELDS[item.kind]:
            v = item.get(key)
            if kind in ("flag", "bool"):
                q = QCheckBox(text, checked=item.num(key, base) == 1)
                f.addRow(q)
            elif kind == "team":
                q = QComboBox()
                q.addItems(["both teams" if key != "team" or item.kind == "O" else "nobody", tools.team(1), tools.team(2)])
                q.setCurrentIndex(item.num(key) if item.num(key) in (1, 2) else 0)
                f.addRow(text, q)
            elif kind == "text":
                q = QLineEdit(v or "", placeholderText=str(base))
                f.addRow(text, q)
            else:
                q = spin(item.num(key, base), -99999, 999999, 10 if kind == "sec" else 1, 0, " s" if kind == "sec" else "")
                f.addRow(text, q)
            q.setToolTip(hint)
            self.w[key] = q
        lay.addWidget(b)
        known = {k.lower() for k, *_ in FIELDS[item.kind]} | {"setcontrolpointid", "controlpointid", "setobjecttemplate", "setcontrolpointname"}
        self.known = lambda l: (m := re.match(r"(?i)ObjectTemplate\.(\w+)", l)) and m[1].lower() in known
        self.rest = QPlainTextEdit("\n".join(l for l in item.props if not self.known(l)))
        self.rest.setFixedHeight(84)
        self.rest.setToolTip("Lines of the template without a field above. Change them only if you know what they do.")
        lay.addWidget(QLabel("Other lines of the template"))
        lay.addWidget(self.rest)
        lay.addWidget(buttons(self, "OK"))

    def _ground(self):
        self.num["height"].setValue(float(self.t.lv.height_at(self.num["x"].value(), self.num["z"].value())))

    def result_item(self) -> gp.Item:
        i = n = self.item
        rest = [l.strip() for l in self.rest.toPlainText().split("\n") if l.strip()]
        if rest != [l for l in i.props if not self.known(l)]:       # typed lines first, then the fields take their usual places
            keep = [l for l in i.props if self.known(l)]
            n = replace(n, props=tuple(rest))
            for l in keep:
                k, _, v = l.partition(" ")
                if k.lower().endswith("setobjecttemplate"):
                    t, car = v.split(None, 1)
                    n = n.with_vehicle(int(t), car)
                else:
                    n = n.put(k.split(".")[1], v)
        for key, _, kind, base, _ in FIELDS[i.kind]:
            q = self.w[key]
            if kind == "flag":
                v, was = int(q.isChecked()) or None, int(i.num(key, base) == 1) or None
            elif kind == "bool":
                v, was = int(q.isChecked()), int(i.num(key, base) == 1)
            elif kind == "team":
                v, was = q.currentIndex() or None, i.num(key) or None
            elif kind == "text":
                v, was = q.text().strip() or None, i.get(key)
            else:
                v, was = int(q.value()), i.num(key, base)
            if v != was:
                n = n.put(key, v)
        for t, q in self.cars.items():
            if q.text().strip() != i.vehicles.get(t, ""):
                n = n.with_vehicle(t, q.text().strip() or None)
        name = re.sub(r"\s+", "_", self.name.text().strip()) or i.name
        if name != i.name:
            name = gp.unique(self.t.g, name)
            n = replace(n, name=name)
            if n.kind == "C":
                n = n.put("setControlPointName", name)
        if n.kind == "C":
            if int(self.id.value()) != i.id:
                n = n.put("controlPointId", int(self.id.value()))
        elif self.cp.currentData() != i.id:
            n = replace(n, cp=self.cp.currentData()) if n.kind == "O" else n.put("setControlPointId", self.cp.currentData())
        v = [q.value() for q in self.num.values()]
        near = lambda a, b, e: all(abs(x - y) < e for x, y in zip(a, b))
        if not near(v[:3], i.pos, 6e-4):
            n = replace(n, pos=tuple(round(x, 3) for x in v[:3]))
        if not near(v[3:], i.rot or (0, 0, 0), .06):
            n = replace(n, rot=tuple(round(x, 3) for x in v[3:]))
        return n


class AreaBox(QWidget):
    """Settings of the selected combat area, and of combat areas on the whole map."""

    def __init__(self, tools):
        from .app import spin
        super().__init__()
        self.t, self.filling = tools, False
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit()
        self.team = QComboBox()
        self.team.addItems(["everyone", "team 1", "team 2"])
        self.closed = QComboBox()
        self.closed.addItems(["must stay inside", "must stay out"])
        self.who = QComboBox()
        for v, n in WHO:
            self.who.addItem(n, v)
        for q in (self.team, self.closed, self.who):
            q.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            q.setMinimumContentsLength(8)
        self.outside = spin(10, 0, 999, 1, 0, " s")
        self.outside.setToolTip("How long a soldier can break the rule before he dies. The same for all areas of the map.")
        self.use = QCheckBox("Combat areas work on this map")
        self.info = QLabel(objectName="hint", wordWrap=True)
        f.addRow("Name", self.name)
        f.addRow("Who", self.team)
        f.addRow("Rule", self.closed)
        f.addRow("On foot or in", self.who)
        f.addRow(self.info)
        f.addRow("Time to come back", self.outside)
        f.addRow(self.use)
        h = QHBoxLayout()
        h.addWidget(QPushButton("Copy to another mode…", clicked=lambda: tools.copy_area()))
        f.addRow(h)
        self.name.editingFinished.connect(self._changed)
        for q in (self.team, self.closed, self.who):
            q.activated.connect(self._changed)
        self.outside.setKeyboardTracking(False)
        self.outside.valueChanged.connect(self._rules)
        self.use.toggled.connect(self._rules)

    def show_area(self, a: gp.Area):
        self.filling = True
        self.name.setText(a.name)
        self.team.setCurrentIndex(a.team if a.team < 3 else 0)
        self.closed.setCurrentIndex(int(a.inverted))
        if self.who.findData(a.vehicles) < 0:
            self.who.addItem(f"value {a.vehicles}", a.vehicles)
        self.who.setCurrentIndex(self.who.findData(a.vehicles))
        self.outside.setValue(float(gp.manager(self.t.g, "timeAllowedOutside", 10)))
        self.use.setChecked(int(gp.manager(self.t.g, "use", 1)) == 1)
        x = [p[0] for p in a.pts]
        z = [p[1] for p in a.pts]
        s = abs(sum(x[i - 1] * z[i] - x[i] * z[i - 1] for i in range(len(x)))) / 2e6
        self.info.setText(f"{len(a.pts)} corners, {s:.2f} km²" + (", in every mode" if a.layer == 1 else ""))
        self.filling = False

    def _changed(self, *_):
        a = self.t._get()
        if self.filling or not isinstance(a, gp.Area):
            return
        n = replace(a, team=self.team.currentIndex(), inverted=bool(self.closed.currentIndex()), vehicles=self.who.currentData())
        name = re.sub(r"\s+", "_", self.name.text().strip()) or a.name
        if name != a.name and all(name.lower() != q.name.lower() for q in self.t.g.areas):
            n = replace(n, name=name)
        if n != a:
            self.t.swap(a, n)

    def _rules(self, *_):
        if not self.filling and self.t.lv:
            g = gp.set_manager(self.t.g, "use", int(self.use.isChecked()))
            self.t.change(gp.set_manager(g, "timeAllowedOutside", f"{self.outside.value():.6f}"))
