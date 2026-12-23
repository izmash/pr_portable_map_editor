"""Ruchome obiekty na przycisk: windy, bramy, szlabany (Triggerable i TriggerableTarget silnika BF2).

TriggerableTemplates.con opisuje przyciski i ruchome rzeczy, a Triggerables.con ich położenie. Ten drugi plik gra wczytuje
sama. Rzecz jeździ między położeniem pierwszym i drugim (movementType 0, prędkość w m/s) albo obraca się wokół swojego
punktu zaczepienia (movementType 1, stopnie na sekundę). Zawias w innym miejscu wymaga kopii modelu z przesuniętym
punktem zaczepienia: tworzę ją razem z siatką kolizji w folderze mapy.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .i18n import _t
from . import colmesh, fields, objects as ob, staticmesh as sm
from .level import Backup, Level

TEMPLATES, PLACES, STATE = "TriggerableTemplates.con", "Triggerables.con", "Editor/mechanizmy_map_edytor.json"
FOLDER = "objects/staticobjects/mechanizmy"
MOVE, TURN = 0, 1
AXES = np.array([[0, 1, 0], [0, -1, 0], [-1, 0, 0], [1, 0, 0], [0, 0, 1], [0, 0, -1]], float)
DIRS = (_t("w górę"), _t("w dół"), _t("w lewo"), _t("w prawo"), _t("do przodu"), _t("do tyłu"))

# dźwięki: napis -> plik; te z Vadso City kopiuję do mapy
SOUNDS = {_t("brama"): "common/sound/gateOpening.ogg", _t("winda"): "common/sound/elevator.ogg",
          _t("drzwi windy"): "common/sound/elevatordoorOpening.ogg", _t("drzwi windy, cicho"): "common/sound/elevatordoor.ogg",
          _t("metalowe drzwi"): "common/sound/door_metal_manual.wav", _t("przełącznik"): "common/sound/gateswitchsound.ogg",
          _t("przycisk"): "common/sound/elevatorTrigger.ogg"}


@dataclass(frozen=True)
class Mover:
    name: str
    model: str                                          # model oryginalny, taki jak w bibliotece
    pos: tuple[float, float, float]                     # położenie punktu obrotu (dla przesuwania: punktu zaczepienia)
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0)
    pos2: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rot2: tuple[float, float, float] = (0.0, 0.0, 0.0)
    kind: int = MOVE
    speed: float = 1.0
    start: float = 0.0                                  # zwłoka po wciśnięciu
    wait: float = 0.0                                   # ile stoi otwarte, gdy samo wraca
    cycles: int = 1                                     # 1: jeden ruch na wciśnięcie, 2: tam i z powrotem
    ride: bool = False                                  # można na tym jeździć
    sound: str = ""
    pivot: tuple[float, float, float] = (0.0, 0.0, 0.0)    # punkt obrotu w układzie modelu
    own: str = ""                                       # nazwa kopii modelu, jeśli jest potrzebna

    @property
    def travel(self) -> float:
        """Metry albo stopnie."""
        if self.kind == MOVE:
            return math.dist(self.pos, self.pos2)
        c = (np.trace(ob.rotation(*self.rot).T @ ob.rotation(*self.rot2)) - 1) / 2
        return math.degrees(math.acos(max(-1.0, min(1.0, c))))

    @property
    def time(self) -> float:
        return self.travel / max(self.speed, 1e-6)

    @property
    def total(self) -> float:
        return self.start + self.time * self.cycles + self.wait * max(self.cycles - 1, 0)

    def pose(self, f: float) -> ob.Obj:
        """Gdzie jest model: f = 0 położenie pierwsze, 1 drugie."""
        if self.kind == MOVE:
            r, p = self.rot, np.array(self.pos) + f * (np.array(self.pos2) - self.pos)
        else:
            r, p = tuple(a + f * (b - a) for a, b in zip(self.rot, near(self.rot2, self.rot))), np.array(self.pos)
        q = p - ob.rotation(*r) @ self.pivot
        return ob.Obj(self.model, *map(float, q), *map(float, r))

    def at(self, t: float) -> float:
        """Stan 0-1 po t sekundach od wciśnięcia przycisku."""
        t -= self.start
        d = max(self.time, 1e-6)
        if t <= 0:
            return 0.0
        if t <= d or self.cycles < 2:
            return min(t / d, 1.0)
        return 1.0 - min(max(t - d - self.wait, 0) / d, 1.0)


@dataclass(frozen=True)
class Button:
    name: str
    pos: tuple[float, float, float]
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0)
    radius: float = 1.5
    events: int = 1                                     # 1 = klawisz użycia
    pause: float = 1.0                                  # po tylu sekundach działa znowu
    targets: tuple[str, ...] = ()
    sound: str = ""


@dataclass(frozen=True)
class Mech:
    movers: tuple[Mover, ...] = ()
    buttons: tuple[Button, ...] = ()

    def mover(self, name):
        return next((m for m in self.movers if m.name.lower() == str(name).lower()), None)

    def button(self, name):
        return next((b for b in self.buttons if b.name.lower() == str(name).lower()), None)

    def put(self, x) -> "Mech":
        f = lambda t: tuple(x if q.name == x.name else q for q in t) if any(q.name == x.name for q in t) else t + (x,)
        return replace(self, movers=f(self.movers)) if isinstance(x, Mover) else replace(self, buttons=f(self.buttons))

    def drop(self, x) -> "Mech":
        g = replace(self, movers=tuple(m for m in self.movers if m is not x), buttons=tuple(b for b in self.buttons if b is not x))
        if isinstance(x, Mover):
            g = replace(g, buttons=tuple(replace(b, targets=tuple(t for t in b.targets if t.lower() != x.name.lower())) for b in g.buttons))
        return g

    def need(self, b: Button) -> float:
        """Po ilu sekundach wszystko, co uruchamia przycisk, na pewno stoi."""
        return float(math.ceil(max([m.total for t in b.targets if (m := self.mover(t))] or [0]) + 0.5))

    def timed(self, *names) -> "Mech":
        """Ustawia przerwę przycisków podłączonych do tych rzeczy tak, żeby nie dało się przerwać ruchu."""
        low = {n.lower() for n in names}
        return replace(self, buttons=tuple(replace(b, pause=self.need(b)) if low & {t.lower() for t in b.targets} else b
                                           for b in self.buttons))


def near(a, b):
    """Kąty a zapisane tak, żeby różniły się od b najwyżej o 180 stopni."""
    return tuple(q + (x - q + 180) % 360 - 180 for x, q in zip(a, b))


# ---------------------------------------------------------------- tworzenie
def width_axis(b) -> int:
    """Oś, wzdłuż której model jest szerszy: 0 = x, 2 = z."""
    return 0 if b[1][0] - b[0][0] >= b[1][2] - b[0][2] else 2


HINGES = (_t("lewa krawędź"), _t("prawa krawędź"), _t("dolna krawędź"), _t("górna krawędź"), _t("środek"), _t("punkt zaczepienia modelu"))
TURNS = (_t("jak drzwi"), _t("jak szlaban"), _t("jak klapa"))


def hinge(b, which: str) -> tuple[float, float, float]:
    lo, hi = np.array(b[0], float), np.array(b[1], float)
    if which == HINGES[5]:
        return 0.0, 0.0, 0.0
    c, w = (lo + hi) / 2, width_axis(b)
    if which == HINGES[0]:
        c[w] = lo[w]
    elif which == HINGES[1]:
        c[w] = hi[w]
    elif which == HINGES[2]:
        c[1] = lo[1]
    elif which == HINGES[3]:
        c[1] = hi[1]
    return tuple(round(float(q), 4) for q in c)


def hinge_name(b, pivot) -> str:
    order = (HINGES[5],) + HINGES[:5]
    return min(order, key=lambda h: round(math.dist(hinge(b, h), pivot), 3))


def turn_axis(b, how: str, pivot=(0.0, 0.0, 0.0)) -> np.ndarray:
    """Oś w układzie modelu. Kąt dodatni podnosi wolny koniec szlabanu albo klapy."""
    w = width_axis(b)
    a = np.eye(3)[1 if how == TURNS[0] else (2 - w) if how == TURNS[1] else w]
    far = (np.array(b[0]) + b[1]) / 2 - np.array(pivot)
    return -a if how != TURNS[0] and np.cross(a, far)[1] < -1e-3 else a


def rot_about(axis, deg: float) -> np.ndarray:
    a = math.radians(deg)
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def turned(m: Mover, b, how: str, deg: float) -> Mover:
    """Ustawia obrót o deg stopni sposobem how. Zawias i czas ruchu zostają."""
    t = m.time if m.kind == TURN and m.travel > 0.5 else 3.0
    ax = turn_axis(b, how, m.pivot)
    if abs(ax[1]) > 0.5 and abs(m.rot[1]) < 0.01 and abs(m.rot[2]) < 0.01:
        r = m.rot[0] + deg, 0.0, 0.0                    # sam obrót wokół pionu, bez zmiany zapisu kątów
    else:
        r = near(ob.angles(ob.rotation(*m.rot) @ rot_about(ax, deg)), m.rot)
    n = replace(m, kind=TURN, rot2=tuple(round(float(q), 3) for q in r), pos2=m.pos)
    return replace(n, speed=round(max(n.travel / t, 0.01), 4))


def turn_info(m: Mover, b) -> tuple[str, float]:
    """(sposób, kąt) odczytane z zapisanych położeń."""
    D = ob.rotation(*m.rot).T @ ob.rotation(*m.rot2)
    v = np.array([D[2, 1] - D[1, 2], D[0, 2] - D[2, 0], D[1, 0] - D[0, 1]])
    if np.linalg.norm(v) < 1e-6:
        return TURNS[0], 0.0
    v /= np.linalg.norm(v)
    how = max(TURNS, key=lambda h: abs(turn_axis(b, h, m.pivot) @ v))
    return how, m.travel * float(np.sign(turn_axis(b, how, m.pivot) @ v))


def slid(m: Mover, direction: int, dist: float, b=None) -> Mover:
    """Przesuwa o dist metrów w kierunku liczonym względem modelu (lewo i prawo wzdłuż jego szerokości)."""
    t = m.time if m.kind == MOVE and m.travel > 0.01 else 3.0
    d = local_dir(direction, b)
    p = np.array(m.pos) + ob.rotation(*m.rot) @ d * dist if direction > 1 else np.array(m.pos) + d * dist
    n = replace(m, kind=MOVE, pos2=tuple(round(float(q), 3) for q in p), rot2=m.rot)
    return replace(n, speed=round(max(n.travel / t, 0.001), 4))


def local_dir(i: int, b) -> np.ndarray:
    d = AXES[i]
    if i > 1 and b is not None and width_axis(b) == 2:       # model szerszy wzdłuż z: lewo i prawo to jego oś z
        d = np.array([d[2], 0, d[0]])
    return d


def slide_info(m: Mover, b) -> tuple[int, float]:
    v = np.array(m.pos2) - m.pos
    n = float(np.linalg.norm(v))
    if n < 1e-6:
        return 0, 0.0
    R = ob.rotation(*m.rot)
    return int(np.argmax([(local_dir(i, b) if i < 2 else R @ local_dir(i, b)) @ v for i in range(6)])), n


def with_pivot(m: Mover, pivot) -> Mover:
    """Zmienia punkt obrotu, a model zostaje tam, gdzie stał."""
    o = m.pose(0)
    p = np.array(o.pos) + ob.rotation(*m.rot) @ np.array(pivot, float)
    d = p - m.pos
    f = lambda q: tuple(round(float(v), 3) for v in np.array(q) + d)
    return replace(m, pos=f(m.pos), pos2=f(m.pos2), pivot=tuple(float(v) for v in pivot), own="")


def moved(m, d):
    f = lambda q: tuple(round(float(a + b), 3) for a, b in zip(q, d))
    return replace(m, pos=f(m.pos), **({"pos2": f(m.pos2)} if isinstance(m, Mover) else {}))


def spun(m: Mover, deg: float) -> Mover:
    """Obraca całość w miejscu, wokół środka modelu w poziomie."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    d = np.array(m.pos2) - m.pos
    q = np.array(m.pos) + (d[0] * c + d[2] * s, d[1], -d[0] * s + d[2] * c)
    return replace(m, rot=(round(m.rot[0] + deg, 3), *m.rot[1:]), rot2=(round(m.rot2[0] + deg, 3), *m.rot2[1:]),
                   pos2=tuple(round(float(v), 3) for v in q))


PRESETS = {
    _t("Drzwi albo furtka"): dict(turn=TURNS[0], hinge=HINGES[0], deg=90, time=2.0, sound=_t("metalowe drzwi")),
    _t("Szlaban"): dict(turn=TURNS[1], hinge=HINGES[0], deg=80, time=5.0, sound=""),
    _t("Klapa albo most zwodzony"): dict(turn=TURNS[2], hinge=HINGES[2], deg=80, time=8.0, sound=_t("brama")),
    _t("Brama przesuwna"): dict(slide=3, time=6.0, sound=_t("brama")),
    _t("Brama podnoszona"): dict(slide=0, time=6.0, sound=_t("brama")),
    _t("Winda"): dict(slide=0, dist=5.0, time=6.0, sound=_t("winda"), ride=True),
}


def guess(b) -> str:
    """Pasujący szablon na podstawie samych rozmiarów modelu."""
    d = np.array(b[1]) - b[0]
    w, t = max(d[0], d[2]), min(d[0], d[2])
    if t > w * 0.4 and w > 1.2:                         # podłoga albo cała kabina
        return _t("Winda")
    if d[1] < w * 0.35:
        return _t("Szlaban")
    return _t("Drzwi albo furtka") if w < 1.8 else _t("Brama przesuwna")


def apply(m: Mover, b, preset: str) -> Mover:
    p = PRESETS[preset]
    d = np.array(b[1]) - b[0]
    m = replace(m, ride=p.get("ride", False), sound=SOUNDS.get(p["sound"], ""), start=0.0, wait=0.0, cycles=1)
    if "turn" in p:
        m = with_pivot(replace(m, rot2=m.rot, pos2=m.pos, kind=TURN), hinge(b, p["hinge"]))
        m = turned(m, b, p["turn"], p["deg"])
    else:
        dist = p.get("dist") or round(float(d[1] if p["slide"] < 2 else max(d[0], d[2])) * 0.95, 2)
        m = slid(with_pivot(m, (0, 0, 0)), p["slide"], dist, b)
    return replace(m, speed=round(max(m.travel / p["time"], 0.001), 4))


def why_not(lib: ob.Library, name: str) -> str:
    """Dlaczego z tego obiektu nie da się zrobić ruchomego. Pusty tekst = można."""
    t = lib.templates.get(name.lower())
    if t is None:
        return _t("nie ma go w bibliotece")
    if t.type not in ("simpleobject", "bundle", "destroyableobject"):
        return _t("to nie jest zwykły obiekt statyczny")
    if t.children:
        return _t("składa się z kilku części. Użyj samego skrzydła albo platformy")
    f = _files(lib, name)
    if f is None:
        return _t("nie ma siatki .staticmesh")
    if f[1] is None:
        return _t("nie ma siatki kolizji, więc gracze przez niego przejdą")
    return ""


def can_pivot(lib: ob.Library, name: str) -> bool:
    f = _files(lib, name)
    try:
        if not f or not f[1] or not colmesh.load(f[1]).geoms:
            return False
        m = sm.load(f[0])                               # części obrócone względem siebie nie dałyby się tak przesunąć
        return m.writable and all(np.allclose(n.reshape(4, 4)[:3, :3], np.eye(3), atol=1e-4) for g in m.geoms for l in g for n in l.nodes)
    except (OSError, ValueError):
        return False


def _files(lib, name) -> tuple[Path, Path | None] | None:
    """(siatka, kolizja)"""
    P = lib.parts(name.lower())
    if len(P) != 1 or not P[0][0].lower().endswith(".staticmesh"):
        return None
    f = Path(P[0][0])
    c = f.with_suffix(".collisionmesh")
    if not c.exists():
        n = _col_name(lib, name)
        c = next((q for q in f.parent.glob("*.collisionmesh") if q.stem.lower() == n.lower()), None)
    return f, c


def _con_text(lib, name) -> str:
    f = Path(lib.templates[name.lower()].con)
    t = f.read_bytes().decode("latin-1") if f.exists() else ""
    w = f.with_suffix(".tweak")
    return t.replace("\r", "") + "\n" + (w.read_bytes().decode("latin-1").replace("\r", "") if w.exists() else "")


def _col_name(lib, name) -> str:
    q = re.findall(r"(?im)^\s*ObjectTemplate\.(?:set)?CollisionMesh\s+(\S+)", _con_text(lib, name))
    return q[-1] if q else name


def new_mover(mech: Mech, o: ob.Obj, b, preset: str | None = None) -> Mover:
    m = Mover(unique(mech, "TriggerableTarget_" + clean(o.name)), o.name, tuple(map(float, o.pos)), (o.yaw, o.pitch, o.roll))
    return apply(replace(m, pos2=m.pos, rot2=m.rot), b, preset or guess(b))


def new_button(mech: Mech, pos, targets=(), sound: str = "") -> Button:
    b = Button(unique(mech, "Triggerable_przycisk"), tuple(round(float(v), 3) for v in pos), targets=tuple(targets), sound=sound)
    return replace(b, pause=mech.need(b))


def clean(n: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "", n)[:32] or "obiekt"


def unique(mech: Mech, base: str) -> str:
    used = {q.name.lower() for q in mech.movers + mech.buttons}
    i = 1
    while f"{base}_{i}".lower() in used:
        i += 1
    return f"{base}_{i}"


# ---------------------------------------------------------------- odczyt
_TPL = re.compile(r"(?ims)(?:^[ \t]*rem \[Triggerable[^\n]*\n)?^[ \t]*ObjectTemplate\.create[ \t]+(Triggerable|TriggerableTarget|Sound)[ \t]+(\S+)"
                  r"[^\n]*\n.*?(?=^[ \t]*(?:rem \[|rem -{5}|ObjectTemplate\.create |if )|\Z)")
_OBJ = re.compile(r"(?im)(?:^[ \t]*rem \[Triggerable[^\n]*\n)?^[ \t]*Object\.create[ \t]+(\S+)[^\n]*\n(?:[ \t]*Object\.(?!create)[^\n]*(?:\n|\Z))*")


def _get(b, key, default=None):
    q = re.search(rf"(?im)^[ \t]*Object(?:Template)?\.{key}[ \t]+([^\n]*?)[ \t]*$", b)
    return q[1].strip().strip('"') if q else default


def _num(b, key, default=0.0) -> float:
    try:
        return float(_get(b, key, default))
    except ValueError:
        return float(default)


def _vec(s, default=None):
    try:
        v = tuple(float(q) for q in s.split("/"))
        return v if len(v) == 3 else default
    except (ValueError, AttributeError):
        return default


def parse(templates: str, places: str, own: dict | None = None) -> Mech:
    """own: kopie modeli z STATE, nazwa -> [model, punkt obrotu]."""
    T, P = templates.replace("\r", ""), places.replace("\r", "")
    own = {k.lower(): v for k, v in (own or {}).items()}
    at = {m[1].lower(): m[0] for m in _OBJ.finditer(P)}
    S = {m[2].lower(): _get(m[0], "soundFilename", "") for m in _TPL.finditer(T) if m[1].lower() == "sound"}
    movers, buttons, seen = [], [], set()
    for m in _TPL.finditer(T):
        b, n, k = m[0], m[2], m[1].lower()
        o = at.get(n.lower())
        pos = _vec(_get(o or "", "absolutePosition"))
        if k == "sound" or pos is None or n.lower() in seen:
            continue
        seen.add(n.lower())
        rot = _vec(_get(o, "rotation"), (0.0, 0.0, 0.0))
        adds = re.findall(r"(?im)^[ \t]*ObjectTemplate\.addTemplate[ \t]+(\S+)", b)
        snd = next((S[a.lower()] for a in adds if S.get(a.lower())), "")
        if k == "triggerable":
            buttons.append(Button(n, pos, rot, _num(b, "radius", 1), int(_num(b, "events", 1)), _num(b, "minimumTimeBetweenTriggering", 1),
                                  tuple(re.findall(r"(?im)^[ \t]*ObjectTemplate\.addTriggerableTarget[ \t]+(\S+)", b)), snd))
            continue
        model = _get(b, "geometry") or next((a for a in adds if not a.lower().startswith("s_")), "")
        orig = own.get(model.lower())
        kind = int(_num(b, "movementType", 0))
        movers.append(Mover(n, orig[0] if orig else model, pos, rot,
                            _vec(_get(o, "absolutePositionSecondary"), pos) if kind == MOVE else pos,
                            _vec(_get(o, "rotationSecondary"), rot) if kind == TURN else rot, kind, _num(b, "movementSpeed", 1),
                            _num(b, "delayBeforeStart"), _num(b, "delayBeforeCycle"), int(_num(b, "cycles", 1)),
                            _num(b, "hasMobilePhysics") == 1, snd, tuple(orig[1]) if orig else (0.0, 0.0, 0.0), model if orig else ""))
    return Mech(tuple(movers), tuple(buttons))


# ---------------------------------------------------------------- zapis
_BAR = "rem " + "-" * 77 + "\n"
_HEAD_BTN = _BAR + "rem T R I G G E R A B L E S\n" + _BAR
_HEAD_TGT = _BAR + "rem T R I G G E R A B L E      T A R G E T S\n" + _BAR
_EMPTY_T = ("rem *** Generated by map_edytor ***\n" + _BAR + "rem T R I G G E R A B L E      P R E C A C H E S     F O R      E D I T O R\n" + _BAR
            + "\nif v_arg1 == BF2Editor\n\nendIf\n\n" + _HEAD_BTN + "\n\n" + _HEAD_TGT + "\n")
_EMPTY_P = "rem *** Generated by map_edytor ***\n" + _HEAD_BTN + "\n\n" + _HEAD_TGT + "\n"
_TARGETS = re.compile(r"(?im)^[ \t]*rem -{5,}[ \t]*\n[ \t]*rem T R I G G E R A B L E[ \t]+T A R G E T S")


def _v(p) -> str:
    return "/".join(f"{q + 0.0:.6g}" if abs(q) < 1000 else f"{q:.3f}" for q in p)


def _sound(name: str, file: str, loud: bool) -> str:
    return "\n".join([f"ObjectTemplate.create Sound {name}", f"ObjectTemplate.activeSafe Sound {name}", "ObjectTemplate.modifiedByUser map_edytor",
                      f'ObjectTemplate.soundFilename "{file}"', "ObjectTemplate.loopCount 1", "ObjectTemplate.is3dSound 1",
                      "ObjectTemplate.stopType 1", f"ObjectTemplate.volume {9 if loud else 2}", "ObjectTemplate.pitch 1", "ObjectTemplate.pan 0.5",
                      "ObjectTemplate.reverbLevel 0.3", "ObjectTemplate.minDistance 2", f"ObjectTemplate.halfVolumeDistance {15 if loud else 4}"]) + "\n\n"


def _tpl_mover(m: Mover, col: str) -> str:
    """Ustawienia fizyki takie, jak mają winda i drzwi na Vadso City."""
    n, g = m.name, m.own or m.model
    o = [f"rem [TriggerableTarget Template: {n}]", f"ObjectTemplate.create TriggerableTarget {n}", f"ObjectTemplate.activeSafe TriggerableTarget {n}",
         "ObjectTemplate.setNetworkableInfo BasicInfo"]
    if m.ride:
        o += ["ObjectTemplate.hasMobilePhysics 1", "ObjectTemplate.gravityModifier 0.0", "ObjectTemplate.mass 1999999",
              "ObjectTemplate.physicsType Platform", "ObjectTemplate.hasCollisionPhysics 1", f"ObjectTemplate.addTemplate {g}",
              f"ObjectTemplate.setCollisionMesh {col}"]
    else:
        o += ["ObjectTemplate.hasMobilePhysics 0", "ObjectTemplate.hasCollisionPhysics 1", "ObjectTemplate.mass 1999999",
              f"ObjectTemplate.addTemplate {g}", f"ObjectTemplate.setCollisionMesh {col}", "ObjectTemplate.physicsType Mesh"]
    o += [f"ObjectTemplate.movementSpeed {m.speed:g}", f"ObjectTemplate.movementType {m.kind}", f"ObjectTemplate.delayBeforeStart {m.start:g}",
          f"ObjectTemplate.delayBeforeCycle {m.wait:g}", "ObjectTemplate.delayBeforeEnd 0", f"ObjectTemplate.cycles {m.cycles}"]
    if m.sound:
        o.append(f"ObjectTemplate.addTemplate S_{n}_Startup")
    return "\n".join(o) + "\n\n"


def _tpl_button(b: Button) -> str:
    n = b.name
    o = [f"rem [Triggerable Template: {n}]", f"ObjectTemplate.create Triggerable {n}", f"ObjectTemplate.activeSafe Triggerable {n}",
         "ObjectTemplate.setNetworkableInfo BasicInfo", "ObjectTemplate.hasMobilePhysics 0", "ObjectTemplate.hasCollisionPhysics 0",
         f"ObjectTemplate.events {b.events}", f"ObjectTemplate.minimumTimeBetweenTriggering {b.pause:g}", f"ObjectTemplate.radius {b.radius:g}",
         "ObjectTemplate.notCycledIfOccupied 0"] + [f"ObjectTemplate.addTriggerableTarget {t}" for t in b.targets]
    if b.sound:
        o.append(f"ObjectTemplate.addTemplate S_{n}_Startup")
    return "\n".join(o) + "\n\n"


def _place(x) -> str:
    mover = isinstance(x, Mover)
    o = [f"rem [{'TriggerableTarget' if mover else 'Triggerable'} Object: {x.name}]", f"Object.create {x.name}"]
    if mover:
        o.append(f"Object.name {x.name}")
    o.append(f"Object.absolutePosition {_v(x.pos)}")
    if mover:
        o.append(f"Object.absolutePositionSecondary {_v(x.pos2)}")
    o.append(f"Object.rotation {_v(x.rot)}")
    if mover:
        o.append(f"Object.rotationSecondary {_v(x.rot2)}")
    return "".join(f"\t{q}\n" for q in o + ["Object.layer 1"]) + "\n"


def _set(b: str, key: str, value) -> str:
    rx = re.compile(rf"(?im)^([ \t]*Object(?:Template)?\.{key}[ \t]+)[^\n]*$")
    return rx.sub(lambda q: q[1] + value, b)


def _links(b: str, targets) -> str:
    """Podmienia listę uruchamianych rzeczy, zachowując resztę bloku."""
    rx = re.compile(r"(?im)^[ \t]*ObjectTemplate\.addTriggerableTarget[^\n]*\n")
    new = "".join(f"ObjectTemplate.addTriggerableTarget {t}\n" for t in targets)
    q = rx.search(b)
    if q:
        return b[:q.start()] + new + rx.sub("", b[q.start():])
    at = [q.end() for q in re.finditer(r"(?im)^[ \t]*ObjectTemplate\.(?:notCycledIfOccupied|radius|events)[^\n]*\n", b)]
    i = at[-1] if at else len(b)
    return b[:i] + new + b[i:]


NUMS = {"speed": "movementSpeed", "kind": "movementType", "start": "delayBeforeStart", "wait": "delayBeforeCycle", "cycles": "cycles",
        "radius": "radius", "events": "events", "pause": "minimumTimeBetweenTriggering"}
WHERE = {"pos": "absolutePosition", "pos2": "absolutePositionSecondary", "rot": "rotation", "rot2": "rotationSecondary"}
SHAPE = ("model", "own", "ride", "sound", "pivot")          # zmiana wymaga napisania szablonu od nowa


def dump(templates: str, places: str, old: Mech, new: Mech, col=lambda m: m.own or m.model, run=lambda m: "") -> tuple[str, str]:
    """Oba pliki po zmianach. To, czego nie zmieniono, zostaje co do bajtu."""
    if old == new:
        return templates, places
    nt, np_ = ("\r\n" if "\r\n" in s or not s.strip() else "\n" for s in (templates, places))
    T, P = templates.replace("\r", ""), places.replace("\r", "")
    if not _TARGETS.search(T):
        T = T.rstrip("\n") + "\n\n" + _HEAD_BTN + "\n\n" + _HEAD_TGT + "\n" if T.strip() else _EMPTY_T
    if not _TARGETS.search(P):
        P = P.rstrip("\n") + "\n\n" + _HEAD_BTN + "\n\n" + _HEAD_TGT + "\n" if P.strip() else _EMPTY_P
    was, now = ({x.name.lower(): x for x in g.movers + g.buttons} for g in (old, new))
    redo, runs = [], []
    for k, o in was.items():
        x = now.get(k)
        if x == o:
            continue
        shape = x is not None and any(getattr(x, f, None) != getattr(o, f, None) for f in SHAPE)
        if x is None or shape:
            T = _TPL.sub(lambda q: "" if q[2].lower() in (k, f"s_{k}_startup") and _mine(q, k, T) else q[0], T)
            if shape:
                redo.append(x)
        else:
            def tpl(q):
                if q[2].lower() != k or q[1].lower() == "sound":
                    return q[0]
                b = q[0]
                for f, key in NUMS.items():
                    if hasattr(x, f) and getattr(x, f) != getattr(o, f):
                        b = _set(b, key, f"{getattr(x, f):g}")
                return _links(b, x.targets) if isinstance(x, Button) and x.targets != o.targets else b
            T = _TPL.sub(tpl, T)

        def obj(q):
            if q[1].lower() != k:
                return q[0]
            if x is None:
                return ""
            b = q[0]
            for f, key in WHERE.items():
                if hasattr(x, f) and getattr(x, f) != getattr(o, f):
                    b = _set(b, key, _v(getattr(x, f)))
            return b
        P = _OBJ.sub(obj, P)
    fresh = [x for k, x in now.items() if k not in was]
    for x in redo + fresh:
        body = _tpl_mover(x, col(x)) if isinstance(x, Mover) else _tpl_button(x)
        T = _insert(T, body, isinstance(x, Mover))
        if x.sound:
            q = re.search(r"(?im)^[ \t]*rem -{5,}[ \t]*\n[ \t]*rem T R I G G E R A B L E S\b", T)
            i = q.start() if q else _TARGETS.search(T).start()
            T = T[:i] + _sound(f"S_{x.name}_Startup", x.sound, isinstance(x, Mover)) + T[i:]
        if isinstance(x, Mover) and run(x) and run(x).lower() not in T.lower():
            runs.append(run(x))
    for x in fresh:
        P = _insert(P, _place(x), isinstance(x, Mover))
    if runs:
        q = re.search(r"(?im)^[ \t]*if v_arg1 == BF2Editor[ \t]*\n", T)
        text = "".join(r + "\n" for r in dict.fromkeys(runs))
        T = T[:q.end()] + "\n" + text + T[q.end():].lstrip("\n") if q else "if v_arg1 == BF2Editor\n\n" + text + "\nendIf\n\n" + T
    return T.replace("\n", nt), P.replace("\n", np_)


def _mine(q, k: str, text: str) -> bool:
    """Dźwięku używanego też przez inną rzecz nie usuwam (na Vadso kilka drzwi ma wspólny)."""
    return q[1].lower() != "sound" or len(re.findall(rf"(?im)^[ \t]*ObjectTemplate\.addTemplate[ \t]+{re.escape(q[2])}[ \t]*$", text)) < 2


def _insert(t: str, body: str, mover: bool) -> str:
    """Rzeczy na koniec pliku, przyciski przed nagłówkiem rzeczy."""
    if mover:
        return t.rstrip("\n") + "\n\n" + body
    i = _TARGETS.search(t).start()
    return t[:i].rstrip("\n") + "\n\n" + body + "\n" + t[i:]


# ---------------------------------------------------------------- pliki mapy
def _file(lv: Level, name: str) -> str:
    f = lv.path / name
    return f.read_bytes().decode("latin-1") if f.exists() else ""


def _own(lv: Level) -> dict:
    f = lv.path / STATE
    try:
        return json.loads(f.read_text("utf-8")) if f.exists() else {}
    except ValueError:
        return {}


def load(lv: Level) -> tuple[tuple[str, str], Mech]:
    t = _file(lv, TEMPLATES), _file(lv, PLACES)
    return t, parse(*t, _own(lv))


def needs_copy(lib: ob.Library, m: Mover) -> bool:
    t = lib.templates.get(m.model.lower())
    return any(abs(v) > 1e-4 for v in m.pivot) or t is not None and t.type != "simpleobject"


def own_name(lv: Level, m: Mover) -> str:
    h = hashlib.md5(f"{m.model.lower()}{m.pivot}".encode()).hexdigest()[:6]
    return f"mech_{clean(lv.name)[:24]}_{clean(m.model)}_{h}".lower()


def _copy_model(lv: Level, lib: ob.Library, m: Mover, name: str, bk: Backup) -> None:
    """Kopia modelu, w której punkt obrotu leży w (0, 0, 0)."""
    mesh, col = _files(lib, m.model)
    d = -np.array(m.pivot, np.float32)
    s = sm.load(mesh)
    p = s.offset(sm.USAGE_POSITION)
    s.vertices[:, p:p + 3] += d
    for g in s.geoms:
        for l in g:
            l.bmin, l.bmax = l.bmin + d, l.bmax + d
            if l.mid:                                   # starsze siatki: promienie liczone od punktu zaczepienia
                far = float(np.linalg.norm(np.maximum(np.abs(l.bmin), np.abs(l.bmax))))
                l.mid = np.array([far, far], "<f4").tobytes() + l.mid[8:]
            for t in l.materials:
                t.bmin, t.bmax = t.bmin + d, t.bmax + d
    r = lv.path / FOLDER / name
    (r / "Meshes").mkdir(parents=True, exist_ok=True)
    bk.keep(r / "Meshes" / f"{name}.staticmesh").write_bytes(sm.dump(s))
    bk.keep(r / "Meshes" / f"{name}.collisionmesh").write_bytes(colmesh.dump(colmesh.load(col).moved(d)))
    src = _con_text(lib, m.model)
    mats = {q[1]: q[0].strip() for q in re.finditer(r"(?im)^[ \t]*ObjectTemplate\.mapMaterial[ \t]+(\d+)[^\n]*", src)}
    con = fields._con(name).replace("\n\nObjectTemplate.create", f"\nCollisionManager.createTemplate {name}\n\nObjectTemplate.create", 1).replace(
        f"ObjectTemplate.geometry {name}\n", f"ObjectTemplate.collisionMesh {name}\n" + "".join(v + "\n" for v in mats.values())
        + f"ObjectTemplate.hasCollisionPhysics 1\nObjectTemplate.physicsType 3\nObjectTemplate.geometry {name}\n")
    tweak = fields._tweak(name) + f"ObjectTemplate.setCollisionMesh {name}\n" + "".join(v + "\n" for v in mats.values()) + \
        "ObjectTemplate.hasCollisionPhysics 1\nObjectTemplate.physicsType Mesh\n"
    for ext, text in (("con", con), ("tweak", tweak)):
        bk.keep(r / f"{name}.{ext}").write_bytes(text.replace("\n", "\r\n").encode("latin-1"))


def save(lv: Level, lib: ob.Library, text: tuple[str, str], old: Mech, new: Mech, bk: Backup) -> tuple[tuple[str, str], Mech, list[str]]:
    """Zwraca nowe teksty plików, mechanizmy z nazwami kopii i listę uwag."""
    notes, had = [], _own(lv)
    own = {}
    for m in new.movers:
        o = old.mover(m.name)
        if m == o:
            if m.own:
                own[m.own] = [m.model, list(m.pivot)]
            continue
        if m.model and lib.templates.get(m.model.lower()) and needs_copy(lib, m) and not (o and o.model == m.model and o.pivot == m.pivot and o.own == m.own):
            n = own_name(lv, m)
            if not (lv.path / FOLDER / n / f"{n}.con").exists():
                _copy_model(lv, lib, m, n, bk)
            new = new.put(replace(m, own=n))
            own[n] = [m.model, list(m.pivot)]
        elif m.own:
            own[m.own] = [m.model, list(m.pivot)]

    def run(m):
        if m.own:
            return f"run {FOLDER}/{m.own}/{m.own}.con"
        t = lib.templates.get(m.model.lower())
        return "run " + t.run.lstrip("/") if t else ""
    out = dump(*text, old, new, lambda m: m.own or (_col_name(lib, m.model) if m.model.lower() in lib.templates else m.model), run)
    for f, t, was in zip((TEMPLATES, PLACES), out, text):
        if t != was or not (lv.path / f).exists():
            bk.keep(lv.path / f).write_bytes(t.encode("latin-1", "replace"))
    for n in had.keys() - own.keys():                   # kopie modeli, których już nic nie używa
        r = lv.path / FOLDER / n
        for g in list(r.rglob("*")) if n.startswith("mech_") and r.exists() else []:
            if g.is_file() and g.name.lower().startswith(n + "."):
                bk.keep(g).unlink()
    if own or had:
        f = lv.path / STATE
        f.parent.mkdir(parents=True, exist_ok=True)
        bk.keep(f).write_text(json.dumps(own), "utf-8")
    if own:
        fields._hook_archives(lv, bk)
    sounds = {x.sound for x in new.movers + new.buttons if x.sound}
    copied = [s for s in sorted(sounds) if _bring_sound(lv, lib.mod, s, bk)]
    if copied:
        _hook_common(lv, bk)
    for s in sorted(sounds):
        if not sound_file(lv.path, lib.mod, s):
            notes.append(_t("nie ma pliku dźwięku {0}").format(s))
    if not re.search(r"(?im)^\s*run\s+TriggerableTemplates\.con", _file(lv, "Init.con")):
        notes.append("Init.con nie wczytuje TriggerableTemplates.con" if not _hook_templates(lv, bk) else "")
    return out, new, [n for n in notes if n]


def sound_file(level: Path, mod: Path, s: str) -> Path | None:
    s = s.lstrip("/")
    return next((q for q in (Path(level) / s, Path(mod) / s) if q.exists()), None)


def _bring_sound(lv: Level, mod: Path, s: str, bk: Backup) -> bool:
    """Dźwięk, który ma tylko inna mapa, kopiuje do tej."""
    if sound_file(lv.path, mod, s):
        return False
    src = next(iter(sorted((Path(mod) / "levels").glob("*/" + s))), None)
    if src is None:
        return False
    dst = lv.path / s
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, bk.keep(dst))
    return True


def _hook_common(lv: Level, bk: Backup) -> None:
    f = lv.path / "ClientArchives.con"
    t = f.read_bytes().decode("latin-1") if f.exists() else ""
    line = f"fileManager.mountArchive Levels/{lv.name}/common_client.zip Common"
    if line.lower() not in t.lower():
        bk.keep(f).write_bytes(((t.rstrip() + "\r\n" if t.strip() else "") + line + "\r\n").encode("latin-1"))


def _hook_templates(lv: Level, bk: Backup) -> bool:
    """Dopisuje wczytywanie szablonów po dźwiękach otoczenia, osobno dla edytora i dla gry."""
    f = lv.path / "Init.con"
    if not f.exists():
        return False
    t = f.read_bytes().decode("latin-1")
    n = 0

    def add(q):
        nonlocal n
        n += 1
        return q[0] + "\r\nrun TriggerableTemplates.con" + (" BF2Editor" if "bf2editor" in q[0].lower() else "")
    u = re.sub(r"(?im)^[ \t]*run AmbientObjects\.con[^\r\n]*", add, t)
    if n:
        bk.keep(f).write_bytes(u.encode("latin-1"))
    return bool(n)


def check(lv: Level, lib: ob.Library | None, g: Mech) -> list[ob.Problem]:
    out = []
    P = lambda text, x: out.append(ob.Problem(_t("Mechanizmy"), f"{short(x.name)}: {text}", x.pos[0], x.pos[2]))
    used = {t.lower() for b in g.buttons for t in b.targets}
    for m in g.movers:
        if m.name.lower() not in used:
            P(_t("żaden przycisk tego nie uruchamia"), m)
        if m.travel < 0.01:
            P(_t("nie ma ustawionego ruchu"), m)
        if m.kind == TURN and m.travel > 175:
            P(_t("obrót bliski 180° może pójść w dowolną stronę"), m)
        if m.model and lib and (w := why_not(lib, m.model)):
            P(f"{m.model} {w}", m)
        if m.ride and m.kind == MOVE and m.speed > 4:
            P(_t("jedzie {0:.1f} m/s, gracze mogą spadać").format(m.speed), m)
    for b in g.buttons:
        miss = [t for t in b.targets if not g.mover(t)]
        if miss:
            P(_t("uruchamia nieistniejące {0}").format(', '.join(map(short, miss))), b)
        elif not b.targets and not b.sound:
            P(_t("przycisk do niczego nie jest podłączony"), b)
    for x in g.movers + g.buttons:
        if x.sound and lib and not sound_file(lv.path, lib.mod, x.sound) and not list((Path(lib.mod) / "levels").glob("*/" + x.sound)):
            P(_t("nie ma pliku dźwięku {0}").format(x.sound), x)
    return out


def short(n: str) -> str:
    return re.sub(r"(?i)^Triggerable(Target)?_", "", n)
