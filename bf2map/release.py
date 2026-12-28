"""A map packed the way released PR maps are: server.zip, client.zip, the info folder and archives with custom content.

Checked against the 87 maps released with PR, 60 of which also exist unpacked in pr_repo. Every name in the archives is lowercase.
The game mounts custom content from what clientarchives.con and serverarchives.con in server.zip name."""
from __future__ import annotations

import os
import re
import shutil
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import archives, staticmesh as sm
from .level import Level

TOPS = re.compile(r"^(?:ai|aipathfinding|envmaps|gamemodes|overgrowth|hud|roads|water|sky|effects|(?:colormaps|detailmaps|lowdetailmaps|lightmaps)(?:_\w+)?|legacy)$")
SERVER = {"con", "raw", "mat", "emi", "ai", "ahm", "clb", "qtr", "json", "tweak", "inc"}
CLIENT = {"dds", "tga", "tai", "mesh", "cfg", "dat", "ogg", "wav"}
CLIENT_RAW = re.compile(r"^(?:terraindata\w*|undergrowth)\.raw$")
SKIP = re.compile(r"(?i)\bcopy\b|копия|\bkopia\b|backup|\.tmp$|^readme|scratch\.|desktop\.ini|thumbs\.db")
CUSTOM = ("objects_server.zip", "objects_client.zip", "common_server.zip", "common_client.zip")
_REF = re.compile(r"(?i)[\w][\w /\\.()+-]*\.(?:dds|tga|ogg|wav)\b")


def place(rel: str) -> str | None:
    """Where a file of an unpacked map belongs: server.zip, client.zip, info, or None: not in the game."""
    rel = rel.lower()
    parts = rel.split("/")
    name, kind = parts[-1], parts[-1].rsplit(".", 1)[-1] if "." in parts[-1] else ""
    if parts[0] == "info":
        return "info" if kind in ("desc", "png", "dds") else None
    if len(parts) > 1 and not TOPS.match(parts[0]) or SKIP.search(name):
        return None
    if name in ("clientarchives.con", "serverarchives.con"):
        return None                                     # written anew for the archives that are really there
    if parts[0] == "envmaps" and kind == "json":
        return None
    if CLIENT_RAW.match(name):
        return "client.zip"
    return "server.zip" if kind in SERVER else "client.zip" if kind in CLIENT else None


@dataclass
class Content:
    """One custom thing with its files: archive -> name inside -> file."""
    name: str
    why: str
    files: dict[str, dict[str, Path]] = field(default_factory=dict)

    def add(self, archive: str, inside: str, f: Path):
        self.files.setdefault(archive, {})[inside.replace("\\", "/").lower().lstrip("/")] = f

    @property
    def size(self) -> int:
        return sum(p.stat().st_size for d in self.files.values() for p in d.values() if p.exists())

    @property
    def count(self) -> int:
        return sum(map(len, self.files.values()))


@dataclass
class Plan:
    files: dict[str, dict[str, Path]] = field(default_factory=dict)         # server.zip, client.zip, info
    custom: list[Content] = field(default_factory=list)
    left: list[str] = field(default_factory=list)                           # files of the map that stay out
    notes: list[str] = field(default_factory=list)                          # what the player will miss
    compared: bool = False                                                  # custom content was looked for


def released(pr: Path) -> dict[str, set[str]]:
    """Names of all files in the archives of the released mod, as {"objects": …, "common": …}."""
    out = {"objects": set(), "common": set()}
    for con in ("clientarchives.con", "serverarchives.con"):
        f = pr / con
        for z, mount in re.findall(r"(?im)^\s*fileManager\.mountArchive\s+(\S+)\s+(\w+)", f.read_bytes().decode("latin-1")) if f.exists() else ():
            if mount.lower() in out and (pr / z).exists():
                with zipfile.ZipFile(pr / z) as a:
                    out[mount.lower()].update(n.replace("\\", "/").lower() for n in a.namelist())
    return out


def pr_folder(mod: Path) -> Path | None:
    """The mod players have, next to the one the map is made in."""
    f = mod.parent / "pr"
    return f if (f / "content").is_dir() and (f / "clientarchives.con").exists() else None


def _side(f: Path) -> str | None:
    k = f.suffix.lower().lstrip(".")
    return "server" if k in archives.SERVER else "client" if k in archives.CLIENT else None


def used_templates(lv: Level) -> set[str]:
    """Everything the map creates: statics, also those of single modes, sounds, moving things, vehicles and roads."""
    out = set()
    for f in [*lv.path.glob("*.con"), *(lv.path / "GameModes").rglob("*.con")]:
        t = f.read_bytes().decode("latin-1")
        out.update(x.lower() for x in re.findall(r"(?im)^[ \t]*Object\.create[ \t]+(\S+)", t))
        out.update(x.lower() for x in re.findall(r"(?im)^[ \t]*ObjectTemplate\.(?:setObjectTemplate[ \t]+\d|addTemplate)[ \t]+(\S+)", t))
    f = lv.path / "Overgrowth" / "Overgrowth.con"
    if f.exists():
        out.update(x.lower() for x in re.findall(r"(?im)^[ \t]*OvergrowthType\.geometry[ \t]+(\S+)", f.read_bytes().decode("latin-1")))
    return out


def find_custom(lv: Level, lib, models, names: dict[str, set[str]], roads=None, progress=lambda s: None, stop=lambda: False) -> tuple[list[Content], list[str]]:
    """What the map uses but the released mod does not have. names: see released(); models: objects.Models of this map and suffix."""
    mod, out, notes, done = Path(models.mod), {}, [], set()
    roots = {"objects": mod / "objects", "common": mod / "common"}

    def inside(f: Path):
        """(mount, name in the archive) of a file of the mod, None for files that come with the map."""
        for m, r in roots.items():
            try:
                return m, f.relative_to(r).as_posix().lower()
            except ValueError:
                continue
        return None

    def take(name: str, why: str, f: Path | None) -> bool:
        if f is None or not (q := inside(f)) or q[1] in names[q[0]] or not (s := _side(f)):
            return False
        c = out.setdefault(name, Content(name, why))
        c.add(f"{q[0]}_{s}.zip", q[1], f)
        return True

    def text(f: Path) -> str:
        try:
            return f.read_bytes().decode("latin-1")
        except OSError:
            return ""

    def textures(maps, name: str, why: str):
        for m in dict.fromkeys(maps):
            for s in dict.fromkeys(("", models.suffix)):
                take(name, why, models.file(m, s))

    def template(k: str, depth=0):
        if k in done or depth > 6 or stop():
            return
        done.add(k)
        t = lib.templates.get(k)
        if t is None:
            return
        con = Path(t.con)
        if t.run.lower().startswith("/levels/"):
            notes.append(f"{t.name} comes from the folder staticobjects of the map, which the game does not read. Move it to {lv.name}/objects/staticobjects")
        q, name = inside(con), con.stem.lower()
        fresh = q is not None and q[1] not in names[q[0]]
        why = "not in the released mod" if fresh else "files the released mod does not have"
        if fresh:
            folder = con.parent
            whole = folder.name.lower() == con.stem.lower()
            for f in folder.rglob("*") if whole else [p for p in folder.rglob("*") if p.stem.lower().startswith(con.stem.lower())]:
                if f.is_file():
                    take(name, why, f)
        for f in {p for p, _ in lib.parts(k)} if depth == 0 or t.geometry else ():
            f = Path(f)
            take(name, why, f)
            if f not in done:
                done.add(f)
                try:
                    M = [m for g in sm.load(f).geoms for lod in g for m in lod.materials]
                except (OSError, ValueError, IndexError):
                    continue
                textures([x.decode("latin-1") for m in M for x in m.maps], name, why)
        if con not in done:
            done.add(con)
            for f in (con, con.with_suffix(".tweak")):
                body = text(f)
                textures([m[0] for m in _REF.finditer(body)], name, why)
                for x in re.findall(r"(?im)^[ \t]*ObjectTemplate\.(?:addTemplate|\w*(?:template|effect)\w*)[ \t]+(\S+)[ \t]*$", body):
                    template(x.lower(), depth + 1)
        for c in t.children:
            template(c[0], depth + 1)

    T = sorted(used_templates(lv))
    for i, k in enumerate(T):
        if i % 40 == 0:
            progress(f"Looking for custom objects ({i} of {len(T)})")
        template(k)
    progress("Looking for custom textures of the ground, the sky and roads")
    for f in [*lv.path.glob("*.con"), lv.path / "Undergrowth.cfg"]:
        for m in _REF.finditer(text(f)):
            n = m[0].replace("\\", "/").lower().lstrip("/")
            if n.startswith("levels/"):
                continue
            take("textures and sounds of the map", "named in " + f.name, models.file(n))
        for m in re.findall(r'(?i)[ "/](common/[\w/ .-]+)', text(f)):
            base = m.strip().strip('"').split(" ")[0]
            for e in ("", ".dds", ".tga", ".con"):
                q = mod / (base + e)
                if q.is_file():
                    take("textures and sounds of the map", "named in " + f.name, q)
    for r in {x.lower() for x in re.findall(r"(?im)^object\.create[ \t]+(\S+)", text(lv.path / "CompiledRoads.con") + text(lv.path / "Junctions.con"))}:
        t = (roads or {}).get(r)
        if t is None:
            continue
        name = f"road {t.name}"
        for f in (mod / "objects" / "roads").rglob("*"):
            if f.is_file() and re.fullmatch(rf"{re.escape(r)}(?:_compiled)?", f.stem.lower()):
                take(name, "not in the released mod", f)
        textures([x if x.lower().endswith(".dds") else x + ".dds" for x in t.tex], name, "not in the released mod")
    return sorted(out.values(), key=lambda c: c.name), notes


def folder_content(folder: Path) -> Content:
    """Files the user adds by hand. The path has to go through a folder named objects or common, as in a mod."""
    folder = Path(folder)
    F = [folder] if folder.is_file() else [p for p in folder.rglob("*") if p.is_file()]
    c = Content(folder.name, "added by hand")
    for f in F:
        parts = [p.lower() for p in f.parts]
        at = max((i for i, p in enumerate(parts[:-1]) if p in ("objects", "common") and (i == 0 or parts[i - 1] != "objects")), default=None)
        s = _side(f)
        if at is None:
            raise ValueError(f"{f}\nis not inside a folder named objects or common, so its place in the archive is not known")
        if s:
            c.add(f"{parts[at]}_{s}.zip", "/".join(parts[at + 1:]), f)
    if not c.count:
        raise ValueError("There is nothing in this folder that the game reads")
    return c


def plan(lv: Level) -> Plan:
    """The files of the map itself."""
    p = Plan({"server.zip": {}, "client.zip": {}, "info": {}})
    music = Content("sound folder of the map", "comes with the map")
    for w, dirs, F in os.walk(lv.path, followlinks=True):
        top = Path(w) == lv.path
        if top:
            dirs[:] = [d for d in dirs if d.lower() not in ("editor", "objects", "common")]
        for f in F:
            f = Path(w) / f
            rel = f.relative_to(lv.path).as_posix()
            where = place(rel)
            if where:
                p.files[where][rel.lower() if where != "info" else rel.split("/", 1)[1]] = f
            elif rel.lower().startswith("sound/") and f.suffix.lower() in (".ogg", ".wav"):
                music.add("common_client.zip", rel, f)          # e.g. music of the loading screen, common/sound/… in the .desc
            elif f.suffix.lower() != ".zip" and f.name.lower() not in ("clientarchives.con", "serverarchives.con"):
                p.left.append(rel)
    for name in ("objects", "common"):
        d = archives._folder(lv, name)
        c = Content(f"{name} folder of the map", "comes with the map")
        for s, kinds in (("server", archives.SERVER), ("client", archives.CLIENT)):
            for k, f in archives._files(d, kinds).items():
                c.add(f"{name}_{s}.zip", k, f)
        if c.count:
            p.custom.append(c)
    if music.count:
        p.custom.append(music)
    S, C, I = p.files["server.zip"], p.files["client.zip"], [k.lower() for k in p.files["info"]]
    say = p.notes.append
    if "init.con" not in S or "heightdata.con" not in S:
        say("Init.con or Heightdata.con is missing. The game cannot load this map")
    if "terrain.con" not in S or not any(re.fullmatch(r"terraindata\w*\.raw", k) for k in C):
        say("The terrain is not compiled. Compile the map first (Ctrl+B)")
    if not any(k.startswith("lightmaps/objects/") for k in C):
        say("There are no lightmaps of objects, so buildings will have no baked shadows. Finish > Bake shadows makes them")
    if "hud/minimap/ingamemap.dds" not in C:
        say("There is no minimap. Make one in Finish → Minimap")
    if not any(k.endswith(".desc") for k in I):
        say("There is no description in Info (.desc), so the map will not appear in the list of maps")
    if not any(k.startswith("loadbackground") for k in I):
        say("There is no loading screen in Info (loadBackground1.png)")
    M = sorted({(k.split("/")[1], k.split("/")[2]) for k, f in S.items() if k.endswith("/gameplayobjects.con") and k.count("/") == 3
                and re.search(rb"(?im)^\s*Object\.create", f.read_bytes())})
    if not M:
        say("No game mode has any flags yet, so the map cannot be played")
    pic = [f"{m} {s}" for m, s in M if f"mapoverview_{m}_{s}.png" not in I]
    if pic:
        say("The picture of the map in the menu is missing for: " + ", ".join(pic))
    return p


def _mount(lv: Level, side: str, zips) -> bytes:
    f = next((p for p in lv.path.iterdir() if p.name.lower() == f"{side}archives.con"), None)
    lines = [l.strip() for l in f.read_bytes().decode("latin-1").splitlines() if l.strip()] if f else []
    mine = re.compile(r"(?i)^fileManager\.mountArchive\s+levels/")
    lines = [l for l in lines if not mine.match(l)]
    lines += [f"fileManager.mountArchive Levels/{lv.name}/{z} {z.split('_')[0].capitalize()}" for z in CUSTOM if z in zips and z.endswith(f"_{side}.zip")]
    return ("\r\n".join(lines) + "\r\n").encode("latin-1") if lines else b""


def contents(lv: Level, p: Plan, chosen: list[Content]) -> dict[str, dict[str, Path | bytes]]:
    """Archive -> name inside -> file or its text."""
    out = {k: dict(v) for k, v in p.files.items() if k != "info"}
    for z in CUSTOM:
        have = {}
        old = next((q for q in lv.path.glob("*.zip") if q.name.lower() == z), None)
        if old:                                         # what someone put only into the archive stays, except our own deleted fields
            for k, i in archives._entries(old).items():
                if not archives.OURS.match(k):
                    have[k] = old, i.filename
        for c in chosen:
            have.update(c.files.get(z, {}))
        if have:
            out[z] = have
    for side in ("client", "server"):
        b = _mount(lv, side, out)
        if b:
            out["server.zip"][f"{side}archives.con"] = b
    return out


def write(lv: Level, p: Plan, chosen: list[Content], dst: Path, progress=lambda s: None, stop=lambda: False) -> dict[str, int]:
    """Makes the whole map in a new folder and only then gives it its name, so that a broken map never stays behind.
    dst must not exist. Returns the sizes of the archives."""
    if dst.exists():
        raise FileExistsError(dst)
    tmp, sizes = dst.with_name(f".{dst.name}_{int(time.time())}.part"), {}
    tmp.mkdir(parents=True)
    try:
        for z, files in contents(lv, p, chosen).items():
            with zipfile.ZipFile(tmp / z, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as a:
                for i, (k, f) in enumerate(sorted(files.items())):
                    if stop():
                        raise InterruptedError
                    if i % 25 == 0:
                        progress(f"Packing {z} ({i} of {len(files)} files)")
                    if isinstance(f, tuple):
                        with zipfile.ZipFile(f[0]) as was:
                            f = was.read(f[1])
                    a.writestr(zipfile.ZipInfo(k, time.localtime()[:6]), f if isinstance(f, bytes) else f.read_bytes(), zipfile.ZIP_DEFLATED)
            sizes[z] = (tmp / z).stat().st_size
        progress("Checking the archives")
        for z in sizes:
            with zipfile.ZipFile(tmp / z) as a:
                bad = a.testzip()
            if bad:
                raise OSError(f"{z}: {bad} was not written correctly")
        for k, f in p.files["info"].items():
            q = tmp / "info" / k
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, q)
        os.rename(tmp, dst)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return sizes
