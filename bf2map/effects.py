"""Dym, ogień, para i kurz z efektów BF2 w podglądzie 3D.

Obiekt (np. ambStat_chimneysmoke) to Bundle z efektem e_..., a w nim emitery cząstek opisane w pliku .tweak. Wykresy gry to
wielomiany a·t³ + b·t² + c·t + d, gdzie t to wiek cząstki od 0 do 1 (Particles.fx). Położenie nie zależy od poprzedniej klatki:
z wieku cząstki i losu przypisanego do jej numeru, więc efekt można narysować dla dowolnej chwili.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import objects as ob

STEPS = 48                                      # próbek toru cząstki
LIMIT = 8000                                    # cząstek naraz; pierwszeństwo mają bliższe efekty
_SPRITES = {"spriteparticlesystem", "nonscreenalignedparticlesystem"}


@dataclass(frozen=True)
class Emitter:
    name: str
    rot: np.ndarray                             # układ emitera w układzie obiektu
    pos: np.ndarray
    p: dict                                     # parametry liczbowe i tekstura


def _nums(s, n: int, default=0.0) -> np.ndarray:
    try:
        v = [float(q) for q in str(s).split("/")]
    except ValueError:
        v = []
    return np.array((v + [default] * n)[:n], float)


def _span(s) -> tuple[float, float]:
    """Rozkład CRD_UNIFORM/od/do albo CRD_NONE/wartość."""
    kind, *v = str(s or "").split("/")
    v = _nums("/".join(v) or "0", 2)
    return (float(v[0]), float(v[1])) if kind.upper() == "CRD_UNIFORM" else (float(v[0]), float(v[0]))


def _read(path: Path, out: dict, depth: int = 0) -> None:
    try:
        text = path.read_bytes().decode("latin-1")
    except OSError:
        return
    cur = None
    for line in text.splitlines():
        q = line.split(None, 1)
        if not q:
            continue
        k, v = q[0].lower(), q[1].strip() if len(q) > 1 else ""
        if k == "include" and v and depth < 3:
            _read(path.parent / v.split()[0].strip('"'), out, depth + 1)
        if not k.startswith("objecttemplate."):
            continue
        k = k[15:]
        if k in ("create", "active", "activesafe"):
            w = v.split()
            if not w:
                cur = None
                continue
            cur = out.setdefault(w[-1].lower(), {"type": "", "kids": []})
            cur["type"] = w[0].lower() if len(w) > 1 else cur["type"]
        elif cur is None:
            continue
        elif k == "addtemplate":
            cur["kids"].append([v.split()[0].lower() if v else "", np.zeros(3), np.zeros(3)])
        elif k in ("setposition", "setrotation") and cur["kids"]:
            cur["kids"][-1][1 if k == "setposition" else 2] = _nums(v, 3)
        else:
            cur[k] = v.strip('"')


def _poly(g: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.minimum(((g[..., 0] * t + g[..., 1]) * t + g[..., 2]) * t + g[..., 3], 1.0)


def _param(t: dict) -> dict:
    """Parametry emitera policzone tak, żeby klatka była samą tablicą."""
    n = lambda k, d=0.0: float(_nums(t.get(k, d), 1, d)[0])
    v = lambda k, d: _nums(t.get(k, d), len(d.split("/")))
    life, more = max(n("timetolive", 1), 0.03), max(n("randomtimetolive"), 0.0)
    start = float(v("emitspeedgraph", "0/0/0/1")[3])                        # emiter działa bez końca, więc liczy się początek wykresu
    # tor: przesunięcie na jednostkę prędkości początkowej i przesunięcie od ciążenia
    T = life + more / 2
    dt, age = T / (STEPS - 1), np.linspace(0, 1, STEPS)
    k = np.maximum(n("airresistance") * _poly(v("airresistancegraph", "0/0/0/1"), age), 0)
    g = n("gravity") * _poly(v("gravitygraph", "0/0/0/1"), age)
    way, fall, a, b, x, y = np.zeros(STEPS), np.zeros(STEPS), 1.0, 0.0, 0.0, 0.0
    for i in range(1, STEPS):
        q = k[i - 1] * dt
        e, m = np.exp(-q), dt if q < 1e-6 else (1 - np.exp(-q)) / k[i - 1]
        x, y = x + a * m, y + b * m + g[i - 1] * (dt * dt / 2 if q < 1e-4 else (dt - m) / k[i - 1])
        a, b = a * e, b * e + g[i - 1] * m
        way[i], fall[i] = x, y
    f = max(n("emitfrequency", 1), 0.02)
    sheet = t.get("animationenable", "0") == "1"
    cx = max(int(n("animationframecountx", 1)), 1) if sheet else 1
    box = t.get("emittertype", "").lower() == "box"
    lo, hi = np.array([_span(t.get(f"emitrange{q}")) for q in "xyz"]).T
    return {"flat": float(t["type"] == "nonscreenalignedparticlesystem"), "add": float(t.get("particletype", "").lower() == "additive"),
            "life": life, "more": more, "freq": f, "slots": min(int(np.ceil(f * (life + more))) + 1, 600),
            "speed": n("emitspeed") * start, "speed_r": n("randomspeed") * start, "dir": v("emitdirection", "0/1/0"),
            "cone": np.radians(v("randomdirectionangle", "0/0/0")), "radius": v("emitradius", "0/0/0"),
            "lo": lo if box else np.zeros(3), "hi": hi if box else np.zeros(3), "way": way, "fall": fall,
            "local": float(t.get("islocalsystem", "0") == "1"), "size": n("particlemaxsize", 1), "size_r": n("randomsize"),
            "gsize": v("sizegraph", "0/0/0/1"), "galpha": v("transparencygraph", "0/0/0/1"), "gcolor": v("colorblendgraph", "0/0/1/0"),
            "c1": v("color1", "1/1/1"), "c2": v("color2", "1/1/1"), "light_r": n("randomintensity"),
            "turn0": np.radians(n("randomrotation")), "turn": n("rotationspeed"), "turn_r": n("randomrotationspeed"),
            "fps": n("animationspeed", 1) if sheet else 0.0, "frames": max(int(n("animationframecount", 1)), 1) if sheet else 1, "cols": cx,
            "once": float(t.get("animationplayonce", "0") == "1"), "any": float(t.get("animationrandomizedstartframe", "0") == "1"),
            "fw": n("setanimationframewidthrelative", 1) if sheet else 1.0, "fh": n("setanimationframeheightrelative", 1) if sheet else 1.0,
            "texture": t.get("texturename", "").replace("\\", "/").lower()}


class Source:
    """Emitery obiektów mapy. lib: objects.Library."""

    def __init__(self, lib):
        self.lib = lib
        self.t: dict[str, dict] = {}
        self.known: dict[str, list[Emitter]] = {}
        self.heard: dict[str, list[tuple]] = {}
        self.files: set[str] = set()

    def _get(self, name: str) -> dict | None:
        if name not in self.t and (q := self.lib.templates.get(name)) and q.con not in self.files:
            self.files.add(q.con)
            _read(Path(q.con), self.t)
        return self.t.get(name)

    def _walk(self, name, R, p, depth):
        """Emitters, and sounds as (position, file, volume, minDistance, halfVolumeDistance, loop)."""
        t = self._get(name)
        if t is None or depth > 5 or t.get("startatcreation") == "0":
            return
        if t["type"] in _SPRITES:
            if t.get("texturename"):
                yield Emitter(name, R, p, _param(t))
        elif t["type"] == "sound":
            if t.get("soundfilename", "").strip():
                n = lambda k, d: float(_nums(t.get(k, d), 1, d)[0])
                near = max(n("mindistance", 1), 0.1)
                yield p, t["soundfilename"], n("volume", 1), near, max(n("halfvolumedistance", 2 * near), near + 0.1), n("loopcount", 0) == 0
        elif t["type"] in ("bundle", "effectbundle", "simpleobject", "animatedbundle", ""):      # efekty zniszczeń innych obiektów na mapie nie działają
            for k, q, r in t["kids"]:
                yield from self._walk(k, R @ ob.rotation(*r), p + R @ q, depth + 1)

    def emitters(self, name: str) -> list[Emitter]:
        if name not in self.known:
            q = self.lib.templates.get(name)
            ok = q is not None and q.type in ("bundle", "effectbundle", "simpleobject", "animatedbundle")
            L = list(self._walk(name, np.eye(3), np.zeros(3), 0)) if ok else []
            self.known[name] = [e for e in L if isinstance(e, Emitter)]
            self.heard[name] = [e for e in L if not isinstance(e, Emitter)]
        return self.known[name]

    def sounds(self, name: str) -> list[tuple]:
        self.emitters(name)
        return self.heard[name]


_DTYPE = np.dtype([("pos", "3f4"), ("size", "f4"), ("col", "3f4"), ("alpha", "f4"), ("uv", "4f4"), ("cell", "2f4"), ("mix", "f4"), ("turn", "f4"),
                   ("layer", "f4"), ("add", "f4"), ("flat", "f4")])
FORMAT = "3f 1f 3f 1f 4f 2f 1f 1f 1f 1f 1f/i"
NAMES = ("pos", "size", "col", "alpha", "uv", "cell", "mix", "turn", "layer", "add", "flat")


class Field:
    """Wszystkie emitery ustawione na mapie. frame() liczy cząstki dla danej chwili."""

    def __init__(self, src: Source, sets):
        """sets: [(pozy (n, 6), numer nazwy (n,), nazwy)]"""
        P, R, kind, defs, index = [], [], [], [], {}
        for pose, k, names in sets:
            for i, n in enumerate(names):
                E = src.emitters(n)
                q = np.flatnonzero(np.asarray(k) == i) if E else []
                if not len(q):
                    continue
                M = ob.rotation(*np.asarray(pose)[q, 3:6].T)
                for e in E:
                    if id(e) not in index:
                        index[id(e)] = len(defs)
                        defs.append(e.p)
                    R.append(M @ e.rot)
                    P.append(np.asarray(pose)[q, :3] + M @ e.pos)
                    kind.append(np.full(len(q), index[id(e)]))
        self.defs = defs
        self.textures = sorted({d["texture"] for d in defs})
        self.n = 0
        if not defs:
            return
        self.R, self.P, self.kind = np.concatenate(R).astype(np.float32), np.concatenate(P), np.concatenate(kind)
        self.n = len(self.P)
        self.c = {k: np.array([d[k] for d in defs], np.float32) for k in defs[0] if k != "texture"}
        self.c["layer"] = np.array([self.textures.index(d["texture"]) for d in defs], np.float32)
        self.slots = np.array([d["slots"] for d in defs])
        # jak daleko sięga efekt: do odrzucania niewidocznych
        self.reach = np.array([(abs(d["speed"]) + abs(d["speed_r"])) * d["way"].max() + np.abs(d["fall"]).max() + np.abs(d["radius"]).max()
                               + max(np.abs(d["lo"]).max(), np.abs(d["hi"]).max()) + 1.4 * (d["size"] * max(_poly(d["gsize"], np.linspace(0, 1, 9)).max(), 0)
                                                                                          + d["size_r"]) for d in defs])
        self.big = np.array([d["size"] * max(_poly(d["gsize"], np.linspace(0, 1, 9)).max(), 0) + d["size_r"] for d in defs])

    def visible(self, eye: np.ndarray, planes: np.ndarray | None = None) -> np.ndarray:
        """Numery emiterów w zasięgu wzroku, od najbliższego. planes: (k, 4), do środka dodatnie."""
        if not self.n:
            return np.zeros(0, int)
        r, d = self.reach[self.kind], np.linalg.norm(self.P - eye, axis=1)
        ok = self.big[self.kind] / np.maximum(d - r, 1.0) > 0.0012                      # mniejsze niż ok. 1 piksel
        if planes is not None:
            ok &= (self.P @ planes[:, :3].T + planes[:, 3] > -r[:, None]).all(1)
        i = np.flatnonzero(ok)
        i = i[np.argsort(d[i])]
        return i[np.cumsum(self.slots[self.kind[i]]) <= LIMIT]

    def frame(self, t: float, eye: np.ndarray, planes: np.ndarray | None = None) -> np.ndarray:
        who = self.visible(eye, planes)
        if not len(who):
            return np.zeros(0, _DTYPE)
        n = self.slots[self.kind[who]]
        e = np.repeat(who, n)
        slot = np.arange(len(e)) - np.repeat(np.cumsum(n) - n, n)
        k = self.kind[e]
        N, freq = self.slots[k], self.c["freq"].astype(float)[k]
        born = t * freq + (e * 0.6180339887) % 1.0
        turn = np.floor((born - slot) / N)                                              # która z kolei cząstka w tym miejscu
        rnd = _random(e, slot, turn.astype(np.int64), 12)
        age = ((born - slot - turn * N) / freq).astype(np.float32)
        life = self.c["life"][k] + self.c["more"][k] * rnd[0]
        ok = np.flatnonzero(age < life)
        e, k, age, life, rnd = e[ok], k[ok], age[ok], life[ok], rnd[:, ok]
        c = {q: np.take(v, k, 0) for q, v in self.c.items() if q not in ("way", "fall")}
        a = age / life
        # kierunek w stożku i miejsce startu, w układzie emitera
        w = c["cone"] * (2 * rnd[1:4].T - 1)
        d = c["dir"] + np.cross(w, c["dir"])
        s = c["speed"] + c["speed_r"] * rnd[4]
        o = c["radius"] * (2 * rnd[5:8].T - 1) + c["lo"] + (c["hi"] - c["lo"]) * rnd[5:8].T
        x = a * (STEPS - 1)
        i = np.minimum(x.astype(int), STEPS - 2)
        x -= i
        way, fall = (self.c[q][k, i] * (1 - x) + self.c[q][k, i + 1] * x for q in ("way", "fall"))
        R = np.take(self.R, e, 0)
        up = np.where(c["local"][:, None] > 0, R[:, :, 1], np.array([0, 1, 0], np.float32))      # układ lokalny obraca też ciążenie: dym skręca w bok
        pos = np.take(self.P, e, 0) + (R @ (o + d * (s * way)[:, None])[:, :, None])[:, :, 0] + up * fall[:, None]
        out = np.zeros(len(e), _DTYPE)
        out["pos"], out["flat"], out["add"], out["layer"] = pos, c["flat"], c["add"], c["layer"]
        out["size"] = 2 * np.maximum(_poly(c["gsize"], a) * c["size"] + c["size_r"] * rnd[8], 0)      # rozmiar gry to połowa boku: inaczej w słupach dymu są przerwy
        out["alpha"] = np.clip(_poly(c["galpha"], a), 0, 1)
        m = np.clip(_poly(c["gcolor"], a), 0, 1)[:, None]
        out["col"] = c["c1"] * (1 - m) + c["c2"] * m + (c["light_r"] * rnd[9])[:, None]
        out["turn"] = c["turn0"] * rnd[10] + (c["turn"] + c["turn_r"] * rnd[11]) * age
        f = age * c["fps"] + c["any"] * np.floor(rnd[10] * c["frames"])
        f = np.where((c["once"] > 0) & (c["any"] == 0), np.minimum(f, c["frames"] - 1), f)
        for j, g in enumerate((np.floor(f), np.floor(f) + 1)):
            g = g % c["frames"]
            out["uv"][:, 2 * j], out["uv"][:, 2 * j + 1] = g % c["cols"] * c["fw"], g // c["cols"] * c["fh"]
        out["mix"] = f - np.floor(f)
        out["cell"] = np.stack([c["fw"], c["fh"]], 1)
        i = np.flatnonzero((out["alpha"] > 0.004) & (out["size"] > 0))
        return out[i[np.argsort(-((pos[i] - eye) ** 2).sum(1))]]                       # od najdalszej, żeby dym dobrze się nakładał


def _random(e, slot, turn, n) -> np.ndarray:
    """(n, len) liczb 0-1 zależnych tylko od numeru cząstki."""
    h = (e.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)) ^ (slot.astype(np.uint64) * np.uint64(0xC2B2AE3D27D4EB4F)) ^ (
        turn.astype(np.uint64) * np.uint64(0x165667B19E3779F9))
    out = np.empty((n, len(h)), np.float32)
    for i in range(n):
        h = (h ^ (h >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9) + np.uint64(0x9E3779B97F4A7C15)
        h ^= h >> np.uint64(27)
        out[i] = (h >> np.uint64(40)).astype(np.float32) / 2 ** 24
    return out


def planes(mvp: np.ndarray) -> np.ndarray:
    """Boki i przód ostrosłupa widzenia z macierzy (4x4, mnożonej przez kolumnę)."""
    P = np.stack([mvp[3] + mvp[0], mvp[3] - mvp[0], mvp[3] + mvp[1], mvp[3] - mvp[1], mvp[3]])
    return P / np.linalg.norm(P[:, :3], axis=1, keepdims=True)


def is_effect(name: str) -> bool:
    return bool(re.match(r"am[bd]stat|e_", name.lower()))
