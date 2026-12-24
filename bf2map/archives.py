"""A map's own models and sounds in the archives the game reads.

The game does not look into the folders objects and common of a map. It mounts what clientarchives.con and serverarchives.con name:
objects_server.zip has the templates and collisions, objects_client.zip the meshes and textures, common_client.zip the sounds.
On the maps released with PR they hold exactly the files of those folders."""
from __future__ import annotations

import os
import re
import zipfile
import zlib
from pathlib import Path

from .level import Backup, Level, state_file

SERVER = {"con", "tweak", "collisionmesh", "inc", "ske", "baf"}
CLIENT = {"staticmesh", "bundledmesh", "skinnedmesh", "dds", "tga", "png", "dat", "occ", "ogg", "wav"}
OURS = re.compile(r"^(?:staticobjects|vegitation)/(?:.+/)?(?:field|pole|mech)_[^/]+/")
MADE = ("Editor/bf2pme_fields.json", "Editor/bf2pme_moving.json")
LOCKED = "{0} could not be written, so the game will not show the map's own objects. Close the game and save again"


def _folder(lv: Level, name: str) -> Path | None:
    return next((d for d in lv.path.iterdir() if d.is_dir() and d.name.lower() == name), None) if lv.path.is_dir() else None


def _files(root: Path | None, kinds: set[str]) -> dict[str, Path]:
    if root is None:
        return {}
    return {p.relative_to(root).as_posix().lower(): p for p in sorted(root.rglob("*"))
            if p.suffix.lower().lstrip(".") in kinds and p.is_file()}


def _wanted(lv: Level) -> dict[str, dict[str, Path]]:
    """Archive -> files that belong in it. Empty when nothing on the map was made here."""
    out = {}
    if any(state_file(lv.path, f).exists() for f in MADE):
        d = _folder(lv, "objects")
        out = {"objects_server.zip": _files(d, SERVER), "objects_client.zip": _files(d, CLIENT)}
    t = lv.path / "TriggerableTemplates.con"
    d = _folder(lv, "common")
    if d is not None and t.exists() and b"triggerable" in t.read_bytes().lower():
        s = {k: p for k, p in _files(d, {"ogg", "wav"}).items() if k.startswith("sound/")}
        if s:
            out["common_client.zip"] = s
    return out


def _entries(f: Path) -> dict[str, zipfile.ZipInfo]:
    if not f.exists():
        return {}
    with zipfile.ZipFile(f) as z:
        return {i.filename.replace("\\", "/").lower(): i for i in z.infolist() if not i.is_dir()}


def missing(lv: Level) -> bool:
    """Something made here is not in the archives, e.g. on maps saved by versions that did not make them."""
    for name, files in _wanted(lv).items():
        if name.startswith("common"):                   # PR's own unpacked maps have such sounds too
            continue
        try:
            have = _entries(lv.path / name)
        except (OSError, zipfile.BadZipFile):
            return True
        if any(OURS.match(k) and (k not in have or have[k].file_size != p.stat().st_size) for k, p in files.items()):
            return True
    return False


def pack(lv: Level, bk: Backup) -> list[str]:
    """Brings the archives up to date with the folders. What is only in an archive stays there, unless it is an object made and
    then deleted here. Returns notes for the user."""
    notes = []
    for name, files in _wanted(lv).items():
        f = lv.path / name
        try:
            have = _entries(f)
        except zipfile.BadZipFile:
            have = {}
        foreign = {k: i for k, i in have.items() if k not in files and not OURS.match(k)}
        data, same = {}, len(have) == len(files) + len(foreign)
        for k, p in files.items():
            b = p.read_bytes()
            old = have.get(k)
            if old is None or old.file_size != len(b) or old.CRC != zlib.crc32(b):
                same = False
            data[k] = b
        if same or not data and not have:
            continue
        tmp = f.with_name(name + ".tmp")
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
                if foreign:
                    with zipfile.ZipFile(f) as was:
                        for k, i in foreign.items():
                            z.writestr(k, was.read(i))
                for k, b in data.items():
                    z.writestr(k, b)
            if foreign:                                 # made by somebody else, so worth a copy; ours can be made again
                bk.keep(f)
            os.replace(tmp, f)
        except OSError:
            tmp.unlink(missing_ok=True)
            notes.append(LOCKED.format(name))
    return notes
