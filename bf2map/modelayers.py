"""Things a map has only in one mode and size: extra static objects, other factions and tickets.

PR maps choose them at the end of Init.con, after setLayerMode.tweak has set v_mode and v_layer:

    if v_mode == "gpm_cq"
        if v_layer == "32"
            include Init_aas32.con          -> run StaticObjects_aas32.con, run ../../Factions/faction_init.con 1 "ru" …

BF2 can only add objects this way. What is in StaticObjects.con stands in every mode.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from .gameplay import MODES, SIZES
from .level import Backup

_TWEAK = "include ../../Factions/setLayerMode.tweak v_arg7 v_arg8"
_RUN = re.compile(r'(?i)^(?:run|include)\s+"?([^\s"]+\.con)"?\s*$')
_FACTION = re.compile(r'(?i)^run\s+\S*faction_init\.con\s+([12])\s+"?(\w+)"?')
_TICKETS = re.compile(r"(?i)^gameLogic\.setDefaultNumberOfTicketsEx\s+(\d+)\s+([12])\s+(\d+)")
_STATICS = re.compile(r"(?i)^static[\w-]*\.con$")


@dataclass(frozen=True)
class ModeLayer:
    mode: str
    size: str
    inits: tuple[str, ...] = ()                 # files Init.con loads for this mode and size
    statics: tuple[str, ...] = ()               # extra files with static objects
    faction: tuple[str, str] = ("", "")         # empty: as in the other modes
    tickets: tuple[int, int] = (0, 0)           # 0: as set for the whole map

    @property
    def key(self) -> tuple[str, str]:
        return self.mode, self.size

    @property
    def tag(self) -> str:
        return MODES.get(self.mode, (self.mode, self.mode.removeprefix("gpm_")))[1] + self.size

    @property
    def label(self) -> str:
        return f"{MODES.get(self.mode, (self.mode,))[0]} {SIZES.get(self.size, self.size)}"


def _text(f: Path) -> str:
    return f.read_bytes().decode("latin-1").replace("\r\n", "\n") if f.exists() else ""


def _blocks(text: str):
    """(line number, line, conditions that hold there) of every line; a condition is (variable, value) or None if unknown."""
    stack = []
    for n, raw in enumerate(text.split("\n")):
        l = raw.strip()
        k = l.lower()
        m = re.match(r'(?i)^(?:if|elseif)\s+(\S+)\s*==\s*"?([^\s"]+)"?\s*$', l)
        cond = (m[1].lower(), m[2]) if m else None
        if k.startswith("if "):
            stack.append(cond)
        elif k.startswith("elseif") and stack:
            stack[-1] = cond
        elif k == "else" and stack:
            stack[-1] = None
        elif k == "endif" and stack:
            stack.pop()
        else:
            yield n, l, tuple(stack)


def _where(conds) -> tuple[str, str] | None:
    d = dict(c for c in conds if c)
    return (d["v_mode"].lower(), d["v_layer"]) if "v_mode" in d and "v_layer" in d else None


def _read_init(text: str, l: ModeLayer) -> ModeLayer:
    f, t, s = list(l.faction), list(l.tickets), list(l.statics)
    for _, line, conds in _blocks(text):
        if any(c and c[0] in ("v_mode", "v_layer") and c[1].lower() not in (l.mode, l.size) for c in conds):
            continue
        if m := _FACTION.match(line):
            f[int(m[1]) - 1] = m[2]
        elif (m := _TICKETS.match(line)) and m[1] == l.size:
            t[int(m[2]) - 1] = int(m[3])
        elif (m := _RUN.match(line)) and _STATICS.match(n := Path(m[1]).name) and n.lower() != "staticobjects.con" and n.lower() not in map(str.lower, s):
            s.append(n)
    return replace(l, faction=tuple(f), tickets=tuple(t), statics=tuple(s))


def load(path: Path) -> tuple[ModeLayer, ...]:
    out: dict[tuple[str, str], ModeLayer] = {}
    text = _text(path / "Init.con")
    for _, line, conds in _blocks(text):
        k = _where(conds)
        if k is None:
            continue
        l = out.get(k) or ModeLayer(*k)
        if (m := _RUN.match(line)) and "/" not in m[1]:
            if _STATICS.match(m[1]):
                l = replace(l, statics=l.statics + (m[1],))
            else:
                l = _read_init(_text(path / m[1]), replace(l, inits=l.inits + (m[1],)))
        elif _FACTION.match(line) or _TICKETS.match(line):
            l = _read_init(line, l)
        out[k] = l
    for f in path.glob("GameModes/*/*/GamePlayObjects.con"):        # the older way: from the mode's own file
        k = f.parent.parent.name.lower(), f.parent.name
        for name in re.findall(r"(?im)^[ \t]*run[ \t]+(?:\.\./){3}(init_\w+\.con)", _text(f)):
            l = out.get(k) or ModeLayer(*k)
            if name.lower() not in map(str.lower, l.inits):
                out[k] = _read_init(_text(path / name), replace(l, inits=l.inits + (name,)))
    return tuple(sorted(out.values(), key=lambda l: (list(MODES).index(l.mode) if l.mode in MODES else 99, int(l.size) if l.size.isdigit() else 0)))


def get(layers, mode: str, size: str) -> ModeLayer:
    return next((l for l in layers if l.key == (mode, size)), None) or ModeLayer(mode, size)


def put(layers, l: ModeLayer) -> tuple[ModeLayer, ...]:
    return tuple(q for q in layers if q.key != l.key) + (l,)


def with_statics(layers, mode: str, size: str) -> tuple[tuple[ModeLayer, ...], str]:
    """Gives the mode its own file with objects. Returns the layers and the name of the file."""
    l = get(layers, mode, size)
    n = f"StaticObjects_{l.tag}.con"
    own = next((s for s in l.statics if sum(s.lower() in map(str.lower, q.statics) for q in layers) == 1), None)
    if own:
        return layers, own
    return put(layers, replace(l, statics=l.statics + (n,))), n


def owners(layers, name: str) -> list[ModeLayer]:
    return [l for l in layers if name.lower() in map(str.lower, l.statics)]


def _set(text: str, rx: re.Pattern, line: str, first: bool = False) -> str:
    L = text.split("\n")
    at = [i for i, l in enumerate(L) if rx.match(l.strip())]
    if at:
        ind = re.match(r"\s*", L[at[-1]])[0]
        L[at[-1]] = ind + line
    elif first:
        L.insert(next((i for i, l in enumerate(L) if l.strip() and not l.strip().lower().startswith("rem")), len(L)), line)
    else:
        while L and not L[-1].strip():
            L.pop()
        L += [line, ""]
    return "\n".join(L)


def _hook(text: str, l: ModeLayer, name: str) -> str:
    """Adds the file of a mode to the block after setLayerMode.tweak, creating the block if the map has none."""
    new = f'if v_mode == "{l.mode}"\n\tif v_layer == "{l.size}"\n\t\tinclude {name}\n\tendIf\nendIf'
    L = text.split("\n")
    at = next((i for i, q in enumerate(L) if re.match(r"(?i)^\s*(?:include|run)\s+\S*setLayerMode\.tweak", q)), None)
    if at is None:
        return text.rstrip("\n") + f"\n\nif v_arg1 != BF2Editor\n{_TWEAK}\n{new}\nendIf\n"
    depth = 0
    for i in range(at + 1, len(L)):
        k = L[i].strip().lower()
        depth += k.startswith("if ")
        if k == "endif":
            depth -= 1
            if depth < 0:
                return "\n".join(L[:i] + [new] + L[i:])
    return "\n".join(L).rstrip("\n") + "\n" + new + "\n"


def save(path: Path, new: tuple[ModeLayer, ...], bk: Backup) -> list[str]:
    """Writes the layers that differ from what is on the disk. Returns their names."""
    old, done = load(path), []

    def write(f: Path, text: str):
        bk.keep(f).write_bytes(text.replace("\r\n", "\n").replace("\n", "\r\n").encode("latin-1", "replace"))
    for l in new:
        was = get(old, *l.key)
        if (l.statics, l.faction, l.tickets) == (was.statics, was.faction, was.tickets):
            continue
        used = lambda n: sum(n.lower() in map(str.lower, q.inits) for q in old)
        name = next((n for n in reversed(was.inits) if used(n) == 1 and (path / n).exists()), None)
        if name is None:
            name = f"Init_{l.tag}.con"
            write(path / "Init.con", _hook(_text(path / "Init.con"), l, name))
        text = _text(path / name) or f"rem *** Settings of {l.label} only ***\n"
        for s in l.statics:
            if s.lower() not in map(str.lower, was.statics):
                text = _set(text, re.compile(rf"(?i)^(?:run|include)\s+{re.escape(s)}\s*$"), f"run {s}", True)
        for t in (1, 2):
            if l.faction[t - 1] and l.faction != was.faction:       # the game needs both teams, also when only one changes
                text = _set(text, re.compile(rf"(?i)^run\s+\S*faction_init\.con\s+{t}\b"), f'run ../../Factions/faction_init.con {t} "{l.faction[t - 1]}"')
            if l.tickets[t - 1] and l.tickets[t - 1] != was.tickets[t - 1]:
                text = _set(text, re.compile(rf"(?i)^gameLogic\.setDefaultNumberOfTicketsEx\s+{l.size}\s+{t}\b"),
                            f"gameLogic.setDefaultNumberOfTicketsEx {l.size} {t} {l.tickets[t - 1]}")
        write(path / name, text)
        old = load(path)
        done.append(l.label)
    return done
