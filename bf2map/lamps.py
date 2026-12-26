"""Lamps of a map: objects with a LightSource template, e.g. houselight_big. BF2Editor bakes them into the red channel of the lightmaps
of objects, and the game colours that light with Lightmanager.singlePointColor from Sky.con."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import objects as ob

_LINE = re.compile(r"(?im)^[ \t]*ObjectTemplate\.(\w+)[ \t]+(.+?)[ \t]*\r?$")


@dataclass(frozen=True)
class Source:
    """reach: (full light up to here, no light from here) in metres. cone: half angles (full, none) of a spotlight, () of a bulb."""
    reach: tuple[float, float] = (4.0, 5.0)
    color: tuple[float, float, float] = (1.0, 1.0, 1.0)
    cone: tuple = ()
    way: tuple[float, float, float] = (0.0, 0.0, 1.0)

    def glow(self, strength: float = 1.0) -> tuple[float, float]:
        """(full light up to here, nothing from here). Between them light fades with the square of the distance, as measured on kozelsk,
        fools_road and goose_green. The reach in the template is only a guide there: every map had its own strength."""
        d = max(self.reach[1], .5) * .4 * strength ** .5
        return d, 5 * d

    @property
    def power(self) -> float:
        return float(np.clip(max(self.color), 0, 1))


@dataclass(frozen=True)
class Lamp:
    at: tuple[float, float, float]
    source: Source
    way: tuple[float, float, float] = (0.0, -1.0, 0.0)
    only: str = ""                              # stands only in this mode


def templates(text: str) -> dict[str, dict]:
    """name -> {type, settings, kids: [(name, position, rotation)]} of all templates in a .con with its .tweak."""
    out, now = {}, None
    for k, v in _LINE.findall(text):
        k, q = k.lower(), v.split()
        if k == "create" and len(q) > 1 or k.startswith("active"):
            now = out.setdefault(q[-1].lower(), {"type": "", "kids": []})
            if len(q) > 1:
                now["type"] = q[0].lower()
        elif now is None or not q:
            continue
        elif k == "addtemplate":
            now["kids"].append([q[0].lower(), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)])
        elif k in ("setposition", "setrotation") and now["kids"]:
            now["kids"][-1][1 if k == "setposition" else 2] = ob._vec(q[0])
        else:
            now[k] = q[0].strip('"')
    return out


def _source(t: dict) -> Source:
    f = lambda k, d: float(t[k]) if re.fullmatch(r"-?[\d.]+", t.get(k, "")) else d
    far = f("attenuationrange2", 5.0)
    near = min(f("attenuationrange1", 0.0), far)
    cone = tuple(sorted((f("coneangle1", 45.0) / 2, f("coneangle2", f("coneangle1", 45.0)) / 2))) if t.get("lighttype", "point").lower() == "spot" else ()
    return Source((near, far), ob._vec(t.get("color", "1/1/1")), cone, ob._vec(t.get("direction", "0/0/1")))


class Finder:
    """Which lamps an object has. Reads the templates only once."""

    def __init__(self, lib: ob.Library):
        self.lib, self.files, self.known = lib, {}, {}

    def _of(self, name: str) -> dict:
        t = self.lib.templates.get(name)
        if t is None:
            return {}
        if t.con not in self.files:
            text = ""
            for f in (Path(t.con), Path(t.con).with_suffix(".tweak")):
                try:
                    text += f.read_bytes().decode("latin-1") + "\n"
                except OSError:
                    pass
            self.files[t.con] = templates(text)
        return self.files[t.con].get(name, {})

    def sources(self, name: str, depth: int = 0, home: str = "") -> list[tuple[np.ndarray, Source]]:
        """[(4 x 4 matrix in the object, source)]."""
        name = name.lower()
        if depth == 0 and name in self.known:
            return self.known[name]
        t = self._of(name) or self.files.get(home, {}).get(name, {})
        out = [(np.eye(4), _source(t))] if t.get("type") == "lightsource" else []
        con = self.lib.templates[name].con if name in self.lib.templates else home
        for c, p, r in t.get("kids", ()) if depth < 4 and t.get("type") != "playercontrolobject" else ():
            m = ob.matrix(*p, *r)
            out += [(m @ q, s) for q, s in self.sources(c, depth + 1, con)]
        if depth == 0:
            self.known[name] = out
        return out

    def lamps(self, objs) -> list[Lamp]:
        out = []
        for o in objs:
            for m, s in self.sources(o.name):
                w = ob.matrix(*o.pos, o.yaw, o.pitch, o.roll) @ m
                d = w[:3, :3] @ np.asarray(s.way, float)
                out.append(Lamp(tuple(map(float, w[:3, 3])), s, tuple(map(float, d / max(np.linalg.norm(d), 1e-6))), getattr(o, "where", None) or ""))
        return out
