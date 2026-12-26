"""Rozgrywka: flagi, spawny, pojazdy i granice z Editor/GamePlayObjects.con, warstwy trybów, frakcje i tickety.

Każdy obiekt ma w BF2 własny szablon, więc tutaj jest jednym Item. Zapis tworzy plik edytora i osobny plik dla każdego
trybu i rozmiaru, tak jak robi to BF2Editor.

Kolejność flag AASv4 siedzi w supplyGroupId = ABC: A kolejność od strony drużyny 1, B ile flag z tej kolejności losuje
gra, C numer trasy. Dwie cyfry AB: flaga wspólna dla tras. Jedna cyfra A: na każdej trasie. 1 i -1 to bazy główne.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from .level import Backup, Level
from .objects import Problem

FILE, LAYER = "Editor/GamePlayObjects.con", "Editor/Layer.con"
KIND = {"O": "ObjectSpawner", "S": "SpawnPoint", "C": "ControlPoint"}
SIZES = {"16": "Inf", "32": "Alt", "64": "Std", "128": "Lrg"}
MODES = {"gpm_cq": ("AAS", "aas"), "gpm_insurgency": ("Insurgency", "ins"), "gpm_skirmish": ("Skirmish", "skirmish"),
         "gpm_cnc": ("CNC", "aascnc"), "gpm_vehicles": ("Vehicle Warfare", "vw"), "gpm_coop": ("CO-OP", "coop")}
_TYPE = {"gpm_insurgency": "insurgency", "gpm_skirmish": "skirmish", "gpm_cnc": "cnc", "gpm_vehicles": "vehiclewarfare",
         "gpm_coop": "coop"}
_AAS = {"16": "aasinfantry", "32": "aasalternative", "64": "aasfullassets", "128": "aaslarge"}
ORDER = {
    "C": ["modifiedByUser", "setNetworkableInfo", "isNotSaveable", "hasMobilePhysics", "hasCollisionPhysics", "physicsType",
          "setControlPointName", "radius", "team", "controlPointId", "unableToChangeTeam", "timeToGetControl",
          "timeToLoseControl", "areaValueTeam1", "areaValueTeam2", "MinimapNameOffset", "supplyGroupId", "hoistMinMax"],
    "O": ["modifiedByUser", "isNotSaveable", "hasMobilePhysics", "setObjectTemplate", "minSpawnDelay", "maxSpawnDelay",
          "spawnDelayAtStart", "TimeToLive", "Distance", "maxNrOfObjectSpawned", "holdObject", "team", "teamOnVehicle"],
    "S": ["modifiedByUser", "isNotSaveable", "setSpawnPositionOffset", "setGroup", "setControlPointId",
          "setAIEnterOnSpawn", "setOnlyForAI", "setOnlyForHuman", "setEnterOnSpawn", "setSpawnAsParaTroper", "setScatterSpawnPositions",
          "setSpawnPreventionDelay", "setAllowSpawnCloseToVehicle"]}


@dataclass(frozen=True)
class Item:
    kind: str                       # O pojazd, S punkt odrodzenia, C flaga lub baza
    name: str
    props: tuple[str, ...]          # wiersze szablonu bez create i activeSafe
    pos: tuple[float, float, float]
    rot: tuple[float, float, float] | None = None
    cp: int | None = None           # tylko pojazdy: przypisana flaga
    layer: int = 1

    def get(self, key: str, default=None):
        k = "objecttemplate." + key.lower() + " "
        return next((l[len(k):].strip() for l in self.props if l.lower().startswith(k)), default)

    def num(self, key: str, default=0):
        v = self.get(key)
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default

    def put(self, key: str, value) -> "Item":
        """Zmienia własność, a przy None ją usuwa. Nową wstawia tam, gdzie dałby ją BF2Editor."""
        k, line = "objecttemplate." + key.lower() + " ", f"ObjectTemplate.{key} {value}"
        P = list(self.props)
        i = next((i for i, l in enumerate(P) if l.lower().startswith(k)), None)
        if value is None:
            P = [l for l in P if not l.lower().startswith(k)]
        elif i is not None:
            P[i] = line
        else:
            o = [q.lower() for q in ORDER[self.kind]]
            r = o.index(key.lower()) if key.lower() in o else len(o)
            at = max((j + 1 for j, l in enumerate(P) if (n := l.split(" ")[0].split(".")[-1].lower()) in o and o.index(n) < r),
                     default=0)
            P.insert(at, line)
        return replace(self, props=tuple(P))

    # ---- flaga
    @property
    def id(self) -> int:
        return self.num("controlPointId") if self.kind == "C" else self.cp or 0 if self.kind == "O" else self.num("setControlPointId")

    @property
    def main(self) -> bool:
        return self.kind == "C" and self.num("unableToChangeTeam") == 1

    @property
    def sgid(self) -> int | None:
        return self.num("supplyGroupId", None)

    # ---- pojazd
    @property
    def vehicles(self) -> dict[int, str]:
        return {int(a): b for a, b in (re.findall(r"(?i)^ObjectTemplate\.setObjectTemplate (\d) (\S+)", "\n".join(self.props), re.M))}

    def with_vehicle(self, team: int, name: str | None) -> "Item":
        P = [l for l in self.props if not re.match(rf"(?i)ObjectTemplate\.setObjectTemplate {team} ", l)]
        q = replace(self, props=tuple(P))
        if not name:
            return q
        i = next((i + 1 for i, l in enumerate(P) if re.match(r"(?i)ObjectTemplate\.hasMobilePhysics ", l)), len(P))
        while i < len(P) and (m := re.match(r"(?i)ObjectTemplate\.setObjectTemplate (\d)", P[i])) and int(m[1]) < team:
            i += 1
        P.insert(i, f"ObjectTemplate.setObjectTemplate {team} {name}")
        return replace(q, props=tuple(P))


@dataclass(frozen=True)
class Area:
    name: str
    pts: tuple[tuple[float, float], ...]
    team: int = 0
    vehicles: int = 4               # 4 wszyscy, inne wartości: tylko część (np. samoloty)
    layer: int = 1
    inverted: bool = False          # True: obszar zamknięty dla drużyny, False: granica mapy
    lo: str = "0.000000/0.000000"
    hi: str = "0.000000/0.000000"
    extra: tuple[str, ...] = ()     # nieznane wiersze, np. usedByPathFinding


@dataclass(frozen=True)
class Layer:
    name: str
    id: int
    modes: tuple[str, ...] = ()
    sizes: tuple[str, ...] = ()
    head: str = ""                  # wiersze jak w pliku
    rest: tuple[str, ...] = ()

    def fits(self, mode: str, size: str) -> bool:
        return (not self.modes or mode in self.modes) and (not self.sizes or size in self.sizes)

    @property
    def label(self) -> str:
        m = "/".join(MODES.get(q, (q,))[0] for q in self.modes)
        return f"{m} {'/'.join(SIZES.get(s, s) for s in self.sizes)} ({self.name})" if m else self.name


@dataclass(frozen=True)
class Game:
    items: tuple[Item, ...] = ()
    areas: tuple[Area, ...] = ()
    layers: tuple[Layer, ...] = ()
    manager: tuple[str, ...] = ("CombatAreaManager.use 1", "CombatAreaManager.timeAllowedOutside 10.000000")

    def of(self, layer: int, kind: str | None = None) -> list[Item]:
        """Obiekty widoczne w warstwie, razem ze wspólnymi (warstwa 1 trafia do każdego trybu)."""
        return [i for i in self.items if i.layer in (layer, 1) and (kind is None or i.kind == kind)]


def _nums(s: str, n: int = 0) -> tuple[float, ...]:
    out = []                                    # w plikach PR trafiają się literówki typu -180.0.000
    for q in s.split("/"):
        m = re.match(r"\s*-?\d*\.?\d+(?:[eE][+-]?\d+)?", q)
        out.append(float(m[0]) if m else 0.0)
    return tuple(out + [0.0] * (n - len(out)))


def parse(text: str) -> Game:
    text = text.replace("\r\n", "\n")
    tpl, order, inst, areas, man, cur, obj, area = {}, [], {}, [], [], None, None, None
    for raw in text.split("\n"):
        l = raw.strip()
        if not l:
            cur = None
            continue
        a, _, v = l.partition(" ")
        k, v = a.lower(), v.strip()
        if k == "objecttemplate.create":
            kind, name = v.split()[:2]
            cur = name
            tpl[name] = next((q for q, n in KIND.items() if n.lower() == kind.lower()), kind), []
            order.append(name)
        elif k == "objecttemplate.activesafe":
            continue
        elif cur and (k.startswith("objecttemplate.") or l.startswith("rem ---")):
            tpl[cur][1].append(l)
        elif k == "object.create":
            obj = inst.setdefault(v, {})
        elif k.startswith("object.") and obj is not None:
            obj[k[7:]] = v
        elif k == "combatarea.create":
            area = {"name": v, "pts": []}
            areas.append(area)
        elif k == "combatarea.addareapoint":
            area["pts"].append(_nums(v))
        elif k.startswith("combatarea.") and area is not None:
            area[k[11:]] = v
            if k[11:] not in ("min", "max", "team", "vehicles", "layer", "inverted"):
                area.setdefault("extra", []).append(l)
        elif k.startswith("combatareamanager."):
            man.append(l)
    items = []
    for n in order:
        kind, props = tpl[n]
        o = inst.get(n)
        if kind in KIND and o and "absoluteposition" in o:
            items.append(Item(kind, n, tuple(props), _nums(o["absoluteposition"], 3), _nums(o["rotation"], 3) if "rotation" in o else None,
                              int(o["setcontrolpointid"]) if "setcontrolpointid" in o else None, int(o.get("layer", 1))))
    A = [Area(a["name"], tuple(a["pts"]), int(a.get("team", 0)), int(a.get("vehicles", 4)), int(a.get("layer", 1)),
              a.get("inverted") == "1", a.get("min", "0/0"), a.get("max", "0/0"), tuple(a.get("extra", ()))) for a in areas]
    return Game(tuple(items), tuple(A), (), tuple(man) or Game.manager)


def _v(t) -> str:
    return "/".join(f"{q:.3f}" for q in t)


def _tpl(i: Item) -> str:
    k = KIND[i.kind]
    return (f"rem [{k}Template: {i.name}]\nObjectTemplate.create {k} {i.name}\nObjectTemplate.activeSafe {k} {i.name}\n"
            + "".join(l + "\n" for l in i.props) + "\n")


def _inst(i: Item, ind: str) -> str:
    L = [f"rem [{KIND[i.kind]}: {i.name}]", f"Object.create {i.name}", f"Object.absolutePosition {_v(i.pos)}"]
    if i.rot is not None:
        L.append(f"Object.rotation {_v(i.rot)}")
    if i.cp is not None:
        L.append(f"Object.setControlPointId {i.cp}")
    return "".join(ind + l + "\n" for l in L + [f"Object.layer {i.layer}"]) + "\n"


def dump(g: Game, layers: set[int] | None = None) -> str:
    """Tekst pliku. layers: numery warstw danego trybu, None: wszystko (plik edytora)."""
    ok = lambda q: layers is None or q.layer in layers
    I = {k: [i for i in g.items if i.kind == k and ok(i)] for k in KIND}
    out = ["rem ********** Object Spawner **********\n", *map(_tpl, I["O"]), "if v_arg1 == host\n\n",
           *(_inst(i, "   ") for i in I["O"]), "endIf\n\n", "rem ********** Spawn Points **********\n"]
    for i in I["S"]:
        out += [_tpl(i), _inst(i, "")]
    out += ["rem ********** Control Points **********\n", *map(_tpl, I["C"]), "if v_arg1 == host\n\n",
            *(_inst(i, "   ") for i in I["C"]), "endIf\n\n"]
    out += [l + "\n" for l in g.manager]
    for a in filter(ok, g.areas):
        out.append(f"CombatArea.create {a.name}\nCombatArea.min {a.lo}\nCombatArea.max {a.hi}\n"
                   + "".join(f"CombatArea.addAreaPoint {x:.6f}/{z:.6f}\n" for x, z in a.pts)
                   + f"CombatArea.team {a.team}\nCombatArea.vehicles {a.vehicles}\nCombatArea.layer {a.layer}\n"
                   + ("CombatArea.Inverted 1\n" if a.inverted else "") + "".join(q + "\n" for q in a.extra) + "\n")
    return "".join(out)


# ---------------------------------------------------------------- warstwy
def parse_layers(text: str) -> tuple[Layer, ...]:
    out = []
    for b in re.split(r"(?m)^(?=LayerManager\.AddUserLayer)", text.replace("\r\n", "\n"))[1:]:
        L = [l for l in b.split("\n") if l.startswith("LayerManager.")]
        m = re.match(r'LayerManager\.AddUserLayer "([^"]*)" (\d+) (\d+)', L[0])
        if m:
            f = lambda k: tuple(re.findall(rf'{k} "([^"]*)"', "\n".join(L)))
            out.append(Layer(m[1], int(m[3]), f("AddGameModeFilter"), f("AddPlayerFilter"), L[0], tuple(L[1:])))
    return tuple(out)


def dump_layers(layers) -> str:
    return "".join(f"rem ******** {l.name} ********\n{l.head}\n" + "".join(r + "\n" for r in l.rest) + "\n" for l in layers)


def new_layer(g: Game, mode: str, size: str) -> tuple[Game, Layer]:
    old = next((l for l in g.layers if l.modes == (mode,) and l.sizes == (size,)), None)
    if old:
        return g, old
    i = max((l.id for l in g.layers), default=1) + 1
    n = MODES[mode][1] + size
    while any(l.name.lower() == n for l in g.layers):
        n += "_2"
    first = int(not g.layers)
    l = Layer(n, i, (mode,), (size,), f'LayerManager.AddUserLayer "{n}" {1 << i} {i} {first} 1',
              ("LayerManager.SetLocked 0", "LayerManager.SetDisabled 0", f'LayerManager.AddGameModeFilter "{mode}"',
               f'LayerManager.AddPlayerFilter "{size}"'))
    return replace(g, layers=g.layers + (l,)), l


def _maptypes(desc: str, g: Game) -> str:
    """Dopisuje do Info/*.desc tryby, które mają flagi, a nie ma ich na liście map w grze."""
    for l in g.layers:
        if not any(i.layer == l.id and i.kind == "C" for i in g.items):
            continue
        for m in l.modes:
            for s in l.sizes:
                b = re.search(rf'<mode type="{m}">.*?</mode>', desc, re.S)
                if b and f'players="{s}"' in b[0]:
                    continue
                t = _AAS[s] if m == "gpm_cq" and s in _AAS else _TYPE.get(m)
                if t is None:
                    continue
                row = f'\t\t\t<maptype players="{s}" type="{t}" locid="GAMEMODE_DESCRIPTION_{t}"></maptype>\n'
                if b:
                    end = b.end() - len("</mode>")
                    at = desc.rfind("\n", 0, end) + 1
                    desc = desc[:at] + row + desc[at:]
                elif "</modes>" in desc:
                    at = desc.rfind("\n", 0, desc.index("</modes>")) + 1
                    desc = desc[:at] + f'\t\t<mode type="{m}">\n{row}\t\t</mode>\n' + desc[at:]
    return desc


# ---------------------------------------------------------------- pliki mapy
def load(lv: Level) -> Game:
    r = lambda n: (lv.path / n).read_bytes().decode("latin-1") if (lv.path / n).exists() else ""
    return replace(parse(r(FILE)), layers=parse_layers(r(LAYER)))


def _plain_lines(text: str) -> list[str]:
    """Wiersze bez komentarzy i z liczbami w jednym zapisie, do porównań."""
    num = lambda m: f"{float(m[0]):.3f}"
    L = (l.strip() for l in text.replace("\r\n", "\n").split("\n"))
    return [re.sub(r"-?\d+(?:\.\d+)?(?=/|$)", num, l) if re.match(r"(?i)\w+\.(absolutePosition|rotation|addAreaPoint|min|max)\b", l)
            else l for l in L if l and not l.lower().startswith("rem ")]


def odd(text: str) -> bool:
    """Czy plik ma coś, czego nie umiem odtworzyć bez strat."""
    return bool(_objects(text)) and _plain_lines(dump(parse(text))) != _plain_lines(text)


def _patch(text: str, old: Game, new: Game) -> str | None:
    """Przenosi do pliku same różnice między old i new. None, gdy pliku nie umiem odtworzyć bez strat."""
    m = re.search(r"(?im)^if v_arg1 == host[ \t]*\r?\n\s*CombatAreaPython\.", text)      # dopiski dla skryptów PR na końcu
    text, tail = (text[:m.start()], text[m.start():].replace("\r\n", "\n")) if m else (text, "")
    if odd(text):
        return None
    g = parse(text)

    def merge(have, a, b):
        A, B = {i.name: i for i in a}, {i.name: i for i in b}
        gone = {n for n in A if n not in B}
        diff = {n: i for n, i in B.items() if A.get(n) != i}
        out = [diff.pop(i.name, i) for i in have if i.name not in gone]
        return tuple(out) + tuple(diff.values())
    return dump(replace(g, manager=new.manager if new.manager != old.manager else g.manager, items=merge(g.items, old.items, new.items), areas=merge(g.areas, old.areas, new.areas))) + tail


def _objects(text: str) -> list[str]:
    return sorted(re.findall(r"(?im)^[ \t]*Object\.create[ \t]+(\S+)", text))


def save(lv: Level, g: Game, bk: Backup, base: Game | None = None) -> tuple[int, list[str]]:
    """Plik edytora, warstwy, pliki trybów i lista trybów. Zwraca liczbę zapisanych plików trybów i pominięte.

    Wiele map PR ma pliki trybów (zwłaszcza CO-OP) robione osobno, bez odpowiednika w pliku edytora. Takich nie wolno
    nadpisać: w istniejących zmieniam same obiekty, które różnią się od stanu sprzed zmian (base).
    """
    def put(f: Path, text: str):
        f.parent.mkdir(parents=True, exist_ok=True)
        data = text.replace("\n", "\r\n").encode("latin-1", "replace")
        if not f.exists() or f.read_bytes().replace(b"\r\n", b"\n") != data.replace(b"\r\n", b"\n"):
            bk.keep(f).write_bytes(data)
            return 1
        return 0
    put(lv.path / FILE, dump(g))
    put(lv.path / LAYER, dump_layers(g.layers))
    modes = set(MODES) | {m for l in g.layers for m in l.modes} | {p.name for p in (lv.path / "GameModes").glob("gpm_*")}
    n, skipped, made = 0, [], lambda q, m, s: dump(q, {1} | {l.id for l in q.layers if l.fits(m, s)})
    for m in modes:
        for s in SIZES:
            f, new, old = lv.path / "GameModes" / m / s / "GamePlayObjects.con", made(g, m, s), made(base or Game(), m, s)
            if new == old and f.exists():
                continue
            now = f.read_bytes().decode("latin-1") if f.exists() else ""
            if _objects(now):
                t = _patch(now, parse(old), parse(new))
                if t is None:
                    skipped.append(f"{MODES.get(m, (m,))[0]} {SIZES[s]}")
                else:
                    n += put(f, t)
            elif f.exists() or _objects(new):
                n += put(f, new)
    f = next(iter(sorted((lv.path / "Info").glob("*.desc"))), None)
    if f:
        old = f.read_bytes().decode("latin-1").replace("\r\n", "\n")
        new = _maptypes(old, g)
        if new != old:
            put(f, new)
    return n, sorted(skipped)


# ---------------------------------------------------------------- kolejność flag
def split(sg: int | None) -> tuple[int, int, int] | None:
    """(kolejność, ile losować, trasa); trasa 0 = każda. None, gdy flaga jest poza kolejnością."""
    if sg is None or sg <= 0:
        return None
    return (sg, 0, 0) if sg < 10 else (sg // 10, sg % 10, 0) if sg < 100 else (sg // 100, sg // 10 % 10, sg % 10)


def join(order: int, draw: int = 0, route: int = 0) -> int:
    return order * 100 + draw * 10 + route if route else order * 10 + draw if draw else order


def routes(flags: list[Item]) -> dict[int, list[list[Item]]]:
    """Trasa -> kolejne kroki od drużyny 1 do 2, każdy krok to flagi z tą samą kolejnością."""
    F = [(split(f.sgid), f) for f in flags if not f.main and split(f.sgid)]
    out = {}
    for c in sorted({s[2] for s, _ in F} - {0}) or ([0] if F else []):
        steps = {}
        for s, f in F:
            if s[2] in (0, c):
                steps.setdefault(s[0], []).append(f)
        out[c] = [steps[k] for k in sorted(steps)]
    return out


def mains(flags: list[Item]) -> dict[int, list[Item]]:
    return {t: [f for f in flags if f.main and f.num("team") == t] for t in (1, 2)}


# ---------------------------------------------------------------- nowe obiekty
def code(g: Game, lv: Level) -> str:
    """Skrót mapy używany w nazwach, np. ofr w cpname_ofr_aas64_mill."""
    for i in g.items:
        m = re.match(r"(?i)cpname_(.+?)_(?:aas|ins|sk|cnc|vw|coop|gpm)", i.name)
        if m:
            return m[1].lower()
    w = [p for p in re.split(r"[_\W]+", lv.name.lower()) if p]
    return "".join(p[0] for p in w) if len(w) > 1 else lv.name.lower()


def unique(g: Game, base: str) -> str:
    used, n, i = {q.name.lower() for q in g.items}, base, 2
    while n.lower() in used:
        n, i = f"{base}_{i}", i + 1
    return n


def free_id(g: Game, start: int, layer: int) -> int:
    used = {i.id for i in g.of(layer, "C")}          # warstwy nie grają razem, więc numery mogą się powtarzać
    while start in used:
        start += 1
    return start


def _plain(s: str) -> str:
    s = s.lower().translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))
    return re.sub(r"[^a-z0-9]+", "", s) or "flag"


def new_flag(g: Game, lv: Level, l: Layer, label: str, x, z, main: int = 0, sgid: int | None = None, radius: int = 50) -> Item:
    n = unique(g, f"cpname_{code(g, lv)}_{l.name.lower()}_{_plain(label)}")
    P = ["ObjectTemplate.setNetworkableInfo ControlPointInfo", "ObjectTemplate.isNotSaveable 1", "ObjectTemplate.hasMobilePhysics 0",
         "ObjectTemplate.hasCollisionPhysics 1", "ObjectTemplate.physicsType Mesh", "rem -------------------------------------",
         "ObjectTemplate.addTemplate flagpole", "rem -------------------------------------",
         f"ObjectTemplate.setControlPointName {n}", f"ObjectTemplate.radius {radius}"]
    if main:
        P.append(f"ObjectTemplate.team {main}")
    P.append(f"ObjectTemplate.controlPointId {free_id(g, main or 101, l.id)}")
    P += ["ObjectTemplate.unableToChangeTeam 1"] if main else ["ObjectTemplate.timeToGetControl 30",
                                                              "ObjectTemplate.timeToLoseControl 30"]
    P += [f"ObjectTemplate.supplyGroupId {sgid if sgid is not None else (1 if main == 1 else -1 if main == 2 else 1)}",
          "ObjectTemplate.hoistMinMax 0.2/0.9"]
    return Item("C", n, tuple(P), (round(x, 3), round(float(lv.height_at(x, z)), 3), round(z, 3)), None, None, l.id)


def _stem(cp: Item) -> str:
    return re.sub(r"_\d+$", "", cp.name)


def new_spawner(g: Game, lv: Level, l: Layer, cp: Item, vehicle: str, x, z, yaw=0.0, delay=(600, 1200), start=False) -> Item:
    t = cp.num("team")
    P = ["ObjectTemplate.isNotSaveable 1", "ObjectTemplate.hasMobilePhysics 0"]
    P += [f"ObjectTemplate.setObjectTemplate {q} {vehicle}" for q in ((t,) if t else (1, 2))]
    P += [f"ObjectTemplate.minSpawnDelay {delay[0]}", f"ObjectTemplate.maxSpawnDelay {delay[1]}"]
    P += ["ObjectTemplate.spawnDelayAtStart 1"] if start else []
    P += ["ObjectTemplate.TimeToLive 12000", "ObjectTemplate.Distance 100"] + ([f"ObjectTemplate.team {t}"] if t else [])
    P += ["ObjectTemplate.teamOnVehicle 1"]
    short = re.sub(r"^[a-z0-9]+_", "", vehicle.lower())
    return Item("O", unique(g, f"{_stem(cp)}_{short}"), tuple(P), _at(lv, x, z), (round(yaw, 3), 0.0, 0.0), cp.id, l.id)


def new_spawn(g: Game, lv: Level, l: Layer, cp: Item, x, z, yaw=0.0, group: int = 0) -> Item:
    P = ["ObjectTemplate.isNotSaveable 1", "ObjectTemplate.setSpawnPositionOffset 0/1.25/0"]
    P += [f"ObjectTemplate.setGroup {group}"] if group else []
    P += [f"ObjectTemplate.setControlPointId {cp.id}", "ObjectTemplate.setAllowSpawnCloseToVehicle 1"]
    return Item("S", unique(g, f"{_stem(cp)}_spawn"), tuple(P), _at(lv, x, z), (round(yaw, 3), 0.0, 0.0), None, l.id)


def _at(lv, x, z):
    return round(x, 3), round(float(lv.height_at(x, z)), 3), round(z, 3)


def new_area(g: Game, l: Layer, pts, team: int = 0) -> Area:
    used, i = {a.name.lower() for a in g.areas}, 0
    while f"combatarea_{i}_{l.name.lower()}" in used:
        i += 1
    return Area(f"CombatArea_{i}_{l.name}", tuple((round(float(x), 3), round(float(z), 3)) for x, z in pts), team, 4, l.id, team > 0)


def manager(g: Game, key: str, default):
    """Setting of all combat areas of the map, e.g. timeAllowedOutside."""
    return next((l.split()[1] for l in g.manager if l.lower().startswith(f"combatareamanager.{key.lower()} ") and len(l.split()) > 1), default)


def set_manager(g: Game, key: str, value) -> Game:
    line, k = f"CombatAreaManager.{key} {value}", f"combatareamanager.{key.lower()} "
    if any(l.lower().startswith(k) for l in g.manager):
        return replace(g, manager=tuple(line if l.lower().startswith(k) else l for l in g.manager))
    return replace(g, manager=g.manager + (line,))


def copy_layer(g: Game, src: Layer, dst: Layer) -> Game:
    """Kopiuje całą zawartość warstwy do innej, z nowymi nazwami. Numery flag zostają, bo warstwy nie grają razem."""
    ren = lambda n: re.sub(re.escape(src.name), dst.name.lower(), n, flags=re.I) if src.name.lower() in n.lower() else f"{n}_{dst.name.lower()}"
    new = g
    for i in (i for i in g.items if i.layer == src.id):
        n = unique(new, ren(i.name))
        q = replace(i, name=n, layer=dst.id)
        new = replace(new, items=new.items + (q.put("setControlPointName", n) if i.kind == "C" else q,))
    A = [replace(a, name=ren(a.name), layer=dst.id) for a in g.areas if a.layer == src.id]
    return replace(new, areas=new.areas + tuple(A))


def reaches(poly, x: float, z: float) -> bool:
    c = False
    for (x0, z0), (x1, z1) in zip(poly, poly[1:] + poly[:1]):
        if (z0 > z) != (z1 > z) and x < (x1 - x0) * (z - z0) / (z1 - z0) + x0:
            c = not c
    return c


# ---------------------------------------------------------------- kontrola AASv4
def check(g: Game, known=None) -> list[Problem]:
    """Błędy warstw według poradnika AASv4. known(nazwa) sprawdza, czy pojazd istnieje w modzie."""
    out = []
    for l in g.layers:
        own = [i for i in g.items if i.layer == l.id]
        if not own or not l.modes:
            continue
        flags = g.of(l.id, "C")
        ids = {f.id for f in flags}

        def say(text, i=None):
            out.append(Problem("Gameplay {0}".format(l.name), text, *((i.pos[0], i.pos[2]) if i else (0.0, 0.0))))
        if not flags:
            say("there is not a single flag")
            continue
        dup = {f.id for f in flags if sum(q.id == f.id for q in flags) > 1}
        for f in flags:
            if f.id in dup:
                say("{0}: flag number {1} is used more than once".format(f.name, f.id), f)
            if f.name != f.name.lower() or not f.name.startswith("cpname_"):
                say("{0}: the flag name should be lowercase and start with cpname_".format(f.name), f)
        for i in g.of(l.id):
            if i.kind != "C" and i.id not in ids:
                say("{0}: assigned to flag no. {1}, which is not in this layer".format(i.name, i.id), i)
            if i.kind == "O" and known:
                for v in i.vehicles.values():
                    if not known(v):
                        say("{0}: the mod has no vehicle {1}".format(i.name, v), i)
        M = mains(flags)
        if set(l.modes) & {"gpm_cq", "gpm_skirmish", "gpm_insurgency", "gpm_vehicles"}:
            for t in (1, 2):
                if not M[t] and not (l.modes == ("gpm_insurgency",)):
                    say("team {0} has no main base".format(t))
                for m in M[t]:
                    if not any(i.kind == "S" and i.id == m.id for i in g.of(l.id)):
                        say("{0}: the main base has no spawn point".format(m.name), m)
        areas = [a for a in g.areas if a.layer in (l.id, 1)]
        if not any(a.team == 0 or not a.inverted for a in areas):
            say("there is no map border (area for both teams)")
        if "gpm_cq" not in l.modes:
            continue
        R = routes(flags)
        if not R:
            say("no flag has its order set")
            continue
        first = min((s[0] for f in flags if not f.main and (s := split(f.sgid))), default=0)
        for m in M[1]:
            if m.sgid != 1 and not (first == 1 and m.sgid == -1):
                say("{0}: the team 1 base should have supplyGroupId 1 (it has {1})".format(m.name, m.sgid), m)
        for m in M[2]:
            if m.sgid not in (-1, None):
                say("{0}: the team 2 base should have supplyGroupId -1 (it has {1})".format(m.name, m.sgid), m)
        for f in flags:
            if not f.main and split(f.sgid) is None:
                say("{0}: the flag has no order (supplyGroupId), so it will not be in play".format(f.name), f)
        start = 1 if M[1] and all(m.sgid == -1 for m in M[1]) else 2
        long = {}
        for c, steps in R.items():
            have = [split(s[0].sgid)[0] for s in steps]
            name = "route {0}".format(c) if c else "flag order"
            long[c] = have[-1]
            miss = sorted(set(range(start, have[-1] + 1)) - set(have))
            if miss:
                say("{0}: step {1} is missing".format(name, ', '.join(map(str, miss))), steps[0][0])
            for s in steps:
                for f in s:
                    b = split(f.sgid)[1]
                    if b > sum(split(q.sgid)[1:] == split(f.sgid)[1:] for q in s):
                        say("{0}: the game should pick {1} flags at random, but this step has fewer".format(f.name, b), f)
        if any(split(f.sgid)[2] == 0 and split(f.sgid)[0] == max(long.values()) for f in flags if not f.main and split(f.sgid)) \
                and len(set(long.values())) > 1:
            say("the last flag is shared, so all routes must have the same number of steps")
        if 0 < len(R) < 3:
            say("there are {0} routes, but the guide recommends at least 3".format(len(R)) if 0 not in R else ("there is only one route, but the guide "
                                                                                                        "recommends at least 3"))
    return out


# ---------------------------------------------------------------- frakcje i tickety
@dataclass(frozen=True)
class Setup:
    faction: tuple[str, str] = ("", "")                 # puste: mapa ma własne, ręczne ustawienia
    tickets: dict = field(default_factory=dict)         # (rozmiar, drużyna) -> liczba
    bleed: tuple[int, int] = (10, 10)
    view: int = 0
    suffix: str = ""                                    # "woodland": the game takes x_woodland.dds instead of x.dds where there is one
    manual: tuple[str, str] = field(default=("", ""), compare=False)                  # team names of BF2 written by hand, when there is no PR faction


_SUFFIX = re.compile(r'(?im)^([ \t]*texturemanager\.customTextureSuffix[ \t]+)"?([^"\s]*)"?')
_SUFFIX_ED = re.compile(r'(?im)^([ \t]*LevelSettings\.CustomTextureSuffix[ \t]+)"?([^"\s]*)"?')


def _put_suffix(text: str, s: str) -> str:
    """The first line for the game and the first one for BF2Editor. Later ones stand in conditions of single modes and stay."""
    if not _SUFFIX.search(text):
        text = _SUFFIX_ED.sub(lambda m: "rem " + m[0], text)
        m = re.search(r"(?im)^[ \t]*GameLogic\.MaximumLevelViewDistance", text)
        if not m and not text.endswith("\n"):
            text += "\n"
        at = m.start() if m else len(text)
        return text[:at] + (f'if v_arg1 == BF2Editor\nLevelSettings.CustomTextureSuffix "{s}"\nelse\n'
                            f'texturemanager.customTextureSuffix "{s}"\nendIf\n\n') + text[at:]
    for rx in (_SUFFIX, _SUFFIX_ED):
        text = rx.sub(lambda m: f'{m[1]}"{s}"', text, count=1)
    return text


def read_setup(text: str) -> Setup:
    F = dict(re.findall(r'(?im)^[ \t]*run[ \t]+\S*faction_init\.con[ \t]+([12])[ \t]+"?(\w+)"?', text))
    N = dict(re.findall(r'(?im)^[ \t]*gameLogic\.setTeamName[ \t]+([12])[ \t]+"?(\w+)"?', text))
    T = {(a, int(b)): int(c) for a, b, c in re.findall(r"(?im)^[ \t]*gameLogic\.setDefaultNumberOfTicketsEx[ \t]+(\d+)[ \t]+([12])[ \t]+(\d+)", text)}
    B = dict(re.findall(r"(?im)^[ \t]*gameLogic\.setTicketLossPerMin[ \t]+([12])[ \t]+(\d+)", text))
    v = re.search(r"(?im)^[ \t]*GameLogic\.MaximumLevelViewDistance[ \t]+(\d+)", text)
    s = _SUFFIX.search(text)
    return Setup((F.get("1", ""), F.get("2", "")), T, (int(B.get("1", 10)), int(B.get("2", 10))), int(v[1]) if v else 0, s[2] if s else "",
                 tuple("" if F.get(t) else N.get(t, "") for t in "12"))


def write_setup(text: str, s: Setup) -> str:
    """Podmienia wartości w Init.con. Frakcja z gry zastępuje ręczne nazwy, flagi i kity tej drużyny."""
    nl = "\r\n" if "\r\n" in text else "\n"
    text, old = text.replace("\r\n", "\n"), read_setup(text)
    for t in (1, 2):
        f = s.faction[t - 1]
        if not f or f == old.faction[t - 1]:
            continue
        line = f'run ../../Factions/faction_init.con {t} "{f}"\n'
        rx = re.compile(rf"(?im)^[ \t]*(?:run[ \t]+\S*faction_init\.con[ \t]+{t}\b|gameLogic\.set(?:TeamName|TeamLanguage|TeamFlag|Kit)[ \t]+{t}\b)[^\n]*\n")
        m = rx.search(text)
        if m:
            text = text[:m.start()] + "\0" + rx.sub("", text[m.start():])
            text = text.replace("\0", line)
        else:
            m = re.search(r"(?im)^[ \t]*gameLogic\.setBeforeSpawnCamera", text)
            at = m.start() if m else len(text)
            text = text[:at] + line + text[at:]

    def put(text, key, args, val):
        rx = re.compile(rf"(?im)^([ \t]*{re.escape(key)}{''.join(rf'[ 	]+{a}' for a in args)}[ \t]+)-?\d+")
        if rx.search(text):
            return rx.sub(lambda m: m[1] + str(val), text)
        same = list(re.finditer(rf"(?im)^[ \t]*{re.escape(key)}\b[^\n]*\n", text))
        at = same[-1].end() if same else len(text)
        if not same and not text.endswith("\n"):
            text += "\n"
            at = len(text)
        return text[:at] + " ".join([key, *map(str, args), str(val)]) + "\n" + text[at:]
    for (a, t), v in s.tickets.items():
        if old.tickets.get((a, t)) != v:
            text = put(text, "gameLogic.setDefaultNumberOfTicketsEx", (a, t), v)
    for t in (1, 2):
        if s.bleed[t - 1] != old.bleed[t - 1]:
            text = put(text, "gameLogic.setTicketLossPerMin", (t,), s.bleed[t - 1])
    if s.view and s.view != old.view:
        text = put(text, "GameLogic.MaximumLevelViewDistance", (), s.view)
    if s.suffix.lower() != old.suffix.lower():
        text = _put_suffix(text, s.suffix)
    return text.replace("\n", nl)
