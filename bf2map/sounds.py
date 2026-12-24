"""Dźwięki otoczenia z AmbientObjects.con. Reszta pliku (wyzwalacze, ptaki) zostaje bez zmian."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .level import Backup, Level

FILE, ROOT = "AmbientObjects.con", "common/sound"
WORDS = {"las": "forest", "lasy": "forest", "rzeka": "river", "potok": "river", "woda": "water", "morze": "sea", "wybrzeże": "coast",
         "wiatr": "wind", "miasto": "city", "pole": "field", "pustynia": "desert", "dżungla": "jungle", "bagno": "wetland",
         "bitwa": "battle", "wojna": "battle", "noc": "night", "żaby": "frog", "ptaki": "bird", "kaczki": "duck", "muchy": "flies",
         "ogień": "fire", "burza": "thunder", "deszcz": "rain", "góry": "mountain", "fabryka": "plant", "śnieg": "snow"}


@dataclass(frozen=True)
class Sound:
    name: str
    file: str                                           # kilka plików po przecinku = gra losuje
    pos: tuple[float, float, float] | None              # None: słychać na całej mapie
    radius: float = 50.0
    volume: float = 0.5
    loop: int = 0                                       # 0 = w kółko

    @property
    def label(self) -> str:
        n = self.file.split(",")
        return Path(n[0]).stem.replace("_", " ") + (f" (+{len(n) - 1})" if len(n) > 1 else "")


_BLOCK = re.compile(r"(?ms)(?:^[ \t]*rem \[SoundObjectTemplate:[^\n]*\n)?^[ \t]*ObjectTemplate\.create Sound (\S+)[^\n]*\n"
                    r".*?(?=^[ \t]*rem [\[*]|^[ \t]*ObjectTemplate\.create |^[ \t]*if |\Z)")
_INST = r"(?ms)^[ \t]*Object\.create {}[ \t]*\n.*?(?=^[ \t]*(?:Object\.create|endIf|rem)\b|\Z)"


def _get(b: str, key: str, default=None):
    m = re.search(rf"(?im)^[ \t]*ObjectTemplate\.{key}[ \t]+(.*?)[ \t]*$", b)
    return m[1].strip().strip('"') if m else default


def _num(b, key, default) -> float:
    try:
        return float(_get(b, key, default))
    except ValueError:
        return float(default)


def _vec(s: str | None):
    try:
        v = tuple(float(q) for q in s.split("/"))
        return v if len(v) == 3 else None
    except (ValueError, AttributeError):
        return None


def parse(text: str) -> list[Sound]:
    text = text.replace("\r", "")
    inst = {m[1].lower(): m[2] for m in re.finditer(
        r"(?im)^[ \t]*Object\.create (\S+)[ \t]*\n[ \t]*Object\.absolutePosition (\S+)", text)}
    out, seen = [], set()
    for m in _BLOCK.finditer(text):
        b, n = m[0], m[1]
        f = _get(b, "soundFilename")
        if f is None or n.lower() in seen:
            continue
        seen.add(n.lower())
        at = _get(b, "position", inst.get(n.lower()))
        pos = _vec(at)
        if at is not None and pos is None:                  # literówka w pliku: nie ruszamy
            continue
        out.append(Sound(n, f.replace("\\", "/").replace('"', ""), pos, _num(b, "minDistance", 50), _num(b, "volume", 1),
                         int(_num(b, "loopCount", 0))))
    return out


def _v(p) -> str:
    return "/".join(f"{q:.3f}" for q in p)


def _template(s: Sound) -> str:
    o = [f"rem [SoundObjectTemplate: {s.name}]", f"ObjectTemplate.create Sound {s.name}", f"ObjectTemplate.activeSafe Sound {s.name}",
         'ObjectTemplate.modifiedByUser "bf2pme"', "ObjectTemplate.isNotSaveable 1", "ObjectTemplate.lowSamples 2147483647",
         "ObjectTemplate.mediumSamples 2147483647", f'ObjectTemplate.soundFilename "{s.file}"', f"ObjectTemplate.loopCount {s.loop}",
         "ObjectTemplate.is3dSound 0", "ObjectTemplate.stopType 0", f"ObjectTemplate.volume {s.volume:g}", "ObjectTemplate.pitch 1",
         "ObjectTemplate.pan 0.5", "ObjectTemplate.reverbLevel 0"]
    if s.pos:
        o.append(f"ObjectTemplate.position {_v(s.pos)}")
    o += [f"ObjectTemplate.minDistance {s.radius:g}"] + ([f"ObjectTemplate.soundRadius {s.radius:g}"] if s.pos else [])
    return "\n".join(o) + f"\n\nSound.addTrigger {s.name}\n\n"


def _instance(s: Sound) -> str:
    return f"Object.create {s.name}\nObject.absolutePosition {_v(s.pos)}\nObject.rotation 0.000/0.000/0.000\nObject.layer 1\n\n"


def _set(b: str, key: str, value: str) -> str:
    rx = re.compile(rf"(?im)^([ \t]*ObjectTemplate\.{key}[ \t]+)[^\n]*$")
    return rx.sub(lambda m: m[1] + value, b, count=1)


def dump(text: str, sounds: list[Sound]) -> str:
    """Wprowadza zmiany do tekstu pliku. Bez zmian zwraca go co do bajtu."""
    old = {s.name.lower(): s for s in parse(text)}
    new = {s.name.lower(): s for s in sounds}
    if old == new:
        return text
    nl = "\r\n" if "\r\n" in text or not text else "\n"
    t = text.replace("\r", "")
    for k, o in old.items():
        s = new.get(k)
        if s == o:
            continue
        inst = re.compile(_INST.format(re.escape(o.name)), re.I)

        def block(m):
            if m[1].lower() != k:
                return m[0]
            if s is None:
                return ""
            b = m[0]
            if s.file != o.file:
                b = _set(b, "soundFilename", f'"{s.file}"')
            for key, a, z in (("volume", o.volume, s.volume), ("loopCount", o.loop, s.loop), ("minDistance", o.radius, s.radius),
                              ("soundRadius", o.radius, s.radius)):
                if a != z:
                    b = _set(b, key, f"{z:g}")
            return _set(b, "position", _v(s.pos)) if s.pos and s.pos != o.pos else b
        t = _BLOCK.sub(block, t)
        if s is None:
            t = inst.sub("", t)
        elif s.pos and s.pos != o.pos:
            t = inst.sub(lambda m: re.sub(r"(?im)^([ \t]*Object\.absolutePosition )\S+", lambda q: q[1] + _v(s.pos), m[0]), t)
    add = [s for k, s in new.items() if k not in old]
    if add:
        at = re.search(r"(?im)^[ \t]*if v_arg1 == BF2Editor[ \t]*$", t)
        if not at:
            t = t.rstrip("\n") + ("\n\n" if t.strip() else "") + "if v_arg1 == BF2Editor\n\nendIf\n"
            at = re.search(r"(?im)^if v_arg1 == BF2Editor[ \t]*$", t)
        head, tail = t[:at.start()], t[at.start():]
        if "* AmbientSounds *" not in head and not re.search(r"(?i)rem \*+ *AmbientSounds", head):
            head += "rem *********** AmbientSounds ***********\n\n"
        end = [m.start() for m in re.finditer(r"(?im)^[ \t]*endIf\b", tail)][-1]
        t = head + "".join(map(_template, add)) + tail[:end] + "".join(_instance(s) for s in add if s.pos) + tail[end:]
    return t.replace("\n", nl)


def load(lv: Level) -> tuple[str, list[Sound]]:
    f = lv.path / FILE
    t = f.read_bytes().decode("latin-1") if f.exists() else ""
    return t, parse(t)


def hook_missing(lv: Level) -> bool:
    f = lv.path / "Init.con"
    return f.exists() and not re.search(r"(?im)^\s*run\s+\S*AmbientObjects\.con", f.read_text("latin-1"))


def save(lv: Level, text: str, sounds: list[Sound], bk: Backup) -> str:
    out = dump(text, sounds)
    bk.keep(lv.path / FILE).write_bytes(out.encode("latin-1", "replace"))
    if hook_missing(lv):                                # tak jak na mapach PR: osobno dla edytora i dla gry
        f = lv.path / "Init.con"
        t = f.read_bytes().decode("latin-1")
        nl = "\r\n" if "\r\n" in t else "\n"
        bk.keep(f).write_bytes((t.rstrip() + f"{nl}{nl}if v_arg1 == BF2Editor{nl}run {FILE} BF2Editor{nl}else{nl}run {FILE}{nl}"
                                f"endIf{nl}").encode("latin-1"))
    return out


def unique(sounds, n: int = 1) -> str:
    used = {s.name.lower() for s in sounds}
    while f"s_ambient_{n}" in used:
        n += 1
    return f"S_Ambient_{n}"


def files(mod: Path) -> list[str]:
    """Pliki dźwięków z common/sound bez głosów żołnierzy."""
    r = mod / ROOT
    F = [p for q in ("*.ogg", "*.wav") for p in (list((r / "levelambients").rglob(q)) if (r / "levelambients").exists() else []) + list(r.glob(q))]
    return sorted({p.relative_to(mod).as_posix().lower() for p in F})


def locate(mod: Path, level: Path, f: str) -> Path | None:
    f = f.strip().strip('"').replace("\\", "/").lstrip("/")
    m = re.match(r"(?i)levels/[^/]+/(.*)", f)
    return next((p for p in ([mod / f] if f else []) + ([level / m[1]] if m else []) if p.is_file()), None)


def heard(eye, right, ambients, pos: np.ndarray, effects: list, most: int = 16) -> list[tuple[str, str, float, float, bool]]:
    """What can be heard at eye: [(key, file, left, right, loop)], the loudest first.

    An ambient sound (is3dSound 0) has no direction. It has its full volume inside the range and fades near its edge; how exactly
    the game does that is not documented. An effect is quieter with distance: half as loud at halfVolumeDistance."""
    out, eye = [], np.asarray(eye, float)
    for s in ambients:
        k = 1.0
        if s.pos is not None:
            k = np.clip((1 - np.linalg.norm(eye - s.pos) / max(s.radius, 0.1)) / 0.25, 0, 1)
        if k * s.volume > 0.002:
            out.append((s.name.lower(), s.file, float(k * s.volume), 0.0, s.loop == 0))
    if len(effects):
        V = np.asarray(pos, float) - eye
        d = np.linalg.norm(V, axis=1)
        vol, near, half = np.array([e[1:4] for e in effects], float).T
        g = vol / (1 + np.maximum(d - near, 0) / np.maximum(half - near, 0.1))
        side = np.where(d > near, V @ np.asarray(right, float) / np.maximum(d, 1e-6), 0)
        out += [(f"fx{i}", effects[i][0], float(g[i]), float(side[i]), effects[i][4]) for i in np.flatnonzero(g > 0.01)]
    out.sort(key=lambda v: -v[2])
    return [(k, f, g * min((1 - side) ** 0.5, 1), g * min((1 + side) ** 0.5, 1), loop) for k, f, g, side, loop in out[:most]]


def missing(mod: Path, level: Path, s: Sound) -> list[str]:
    out = []
    for f in s.file.split(","):
        if f.strip() and locate(mod, level, f) is None:
            out.append(f.strip().lstrip("/"))
    return out


def auto(lv: Level, forest: np.ndarray, have: list[Sound], kinds: dict[str, tuple[str, float, float]], limit: int = 250) -> list[Sound]:
    """Rozstawia dźwięki wody, lasu i otwartego terenu.

    forest: pokrycie drzewami 0-1 (dowolna siatka, wiersz 0 = południe). kinds: rodzaj -> (plik, promień, głośność).
    """
    out: list[Sound] = []
    g = np.arange(-lv.half + 12, lv.half - 11, 12.0)
    X, Z = (a.ravel() for a in np.meshgrid(g, g))
    wet = lv.height_at(X, Z) < lv.sea_level
    at = lambda v: np.clip(((v + lv.half) / lv.world * len(forest)).astype(int), 0, len(forest) - 1)
    wood = forest[at(Z), at(X)]
    n = len(g)
    W = wet.reshape(n, n)
    shore = W.copy()                                    # woda słyszana jest przy brzegu, a nie na środku jeziora
    if n > 8:
        inner = W[4:-4, 4:-4] & W[:-8, 4:-4] & W[8:, 4:-4] & W[4:-4, :-8] & W[4:-4, 8:]
        shore[4:-4, 4:-4] &= ~inner
    masks = {"water": shore.ravel(), "forest": (wood > 0.45) & ~wet, "open ground": (wood < 0.2) & ~wet}
    order = np.random.default_rng(5).permutation(len(X))
    for kind in ("water", "forest", "open ground"):
        if kind not in kinds or not kinds[kind][0]:
            continue
        f, r, v = kinds[kind]
        old = [(s.pos[0], s.pos[2], s.radius) for s in have if s.pos]
        P = np.array(old + [(s.pos[0], s.pos[2], s.radius) for s in out]).reshape(-1, 3)
        for i in order[masks[kind][order]]:
            if len(out) >= limit:
                break
            if len(P) and (np.hypot(P[:, 0] - X[i], P[:, 1] - Z[i]) < (P[:, 2] + r) * 0.62).any():
                continue
            y = max(float(lv.height_at(X[i], Z[i])), lv.sea_level if kind == "water" else -1e9) + 2
            s = Sound(unique(have + out, len(have) + len(out) + 1), f, (round(float(X[i]), 3), round(y, 3), round(float(Z[i]), 3)), r, v)
            out.append(s)
            P = np.r_[P, [[s.pos[0], s.pos[2], r]]]
    return out


def moved(s: Sound, **k) -> Sound:
    return replace(s, **k)
