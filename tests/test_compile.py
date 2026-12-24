"""Compiled files compared with the ones BF2Editor made for PR maps. The originals are only read."""
import re
import shutil

import numpy as np
import pytest

from bf2map import compiler as C, dds, growth, level, terrain_compile as T
from bf2map.overgrowth_compile import Forest
from conftest import MOD

LEVELS = MOD / "levels"


@pytest.fixture(scope="module")
def meshes():
    if not (MOD / "objects").exists():
        pytest.skip("no Project Reality files")
    return growth.Meshes(MOD / "objects")


def copy(name, to, folders):
    src, dst = LEVELS / name, to / name
    if not (src / "terraindata.raw").exists():
        pytest.skip(f"no map {name}")
    dst.mkdir()
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() in (".con", ".raw", ".mat", ".cfg", ".tai") and f.name.lower() != "terraindata.raw" or f.name.lower().startswith("undergrowth"):
            shutil.copy2(f, dst / f.name)
    for d in folders:
        shutil.copytree(src / d, dst / d)
    return src, dst


def test_terrain_like_bf2editor(tmp_path):
    src, dst = copy("fields_of_kassel", tmp_path, ("Editor",))
    a, b = T.compile_terrain(level.load(dst)), (src / "terraindata.raw").read_bytes()
    assert len(a) == len(b)
    x, y = np.frombuffer(a, np.uint8), np.frombuffer(b, np.uint8)
    assert (x[:2000] == y[:2000]).mean() > .98 and (x == y).mean() > .7      # the rest: last bits of floats


def test_same_trees_as_bf2editor(meshes):
    p = LEVELS / "reichswald"
    if not p.exists():
        pytest.skip("no map reichswald")
    lv = level.load(p)
    g = growth.load(lv)["over"]
    F = Forest()
    mine = [(t[0].geo.lower(), t[1], t[2]) for _, _, trees in F.patches(lv.over, lv.scale * lv.n / len(lv.over), g, meshes) for t in trees]
    text = (p / "Overgrowth" / "OvergrowthCollision.con").read_text("latin-1")
    real = [(n.lower(), float(x), float(z)) for n, x, z in re.findall(r"Object\.create (\S+)\s+Object\.absoluteTransformation \S*\[([-\d.e]+)/[-\d.e]+/([-\d.e]+)/[-\d.e]+\]", text)]
    assert len(mine) == len(real) > 5000
    assert all(a[0] == b[0] and abs(a[1] - b[1]) < .02 and abs(a[2] - b[2]) < .02 for a, b in zip(mine, real))
    n = sum(map(len, F.place(lv, g, meshes).values()))
    assert n == len(real)


def test_ground_textures_like_bf2editor(tmp_path):
    src, dst = copy("ascheberg", tmp_path, ("Editor",))
    lv = level.load(dst)
    names = ["tx00x00", "tx03x04", "tx07x07", "tx_s0", "tx_s3", "tx_s6"]
    C.textures(lv, level.Backup(tmp_path / "bk", dst), names)
    for d, limit in (("Colormaps", 10), ("Detailmaps", 2), ("LowDetailmaps", 1)):
        for f in (dst / d).glob("*.dds"):
            a, b = dds.read(f)[..., :3].astype(float), dds.read(src / d / f.name)[..., :3].astype(float)
            assert a.shape == b.shape and np.abs(a - b).mean() < limit, (d, f.name)


def test_new_map_gets_every_file(tmp_path, meshes):
    from bf2map import newlevel
    lv = level.blank(tmp_path / "my_map", 257, 2.0)
    newlevel.write_skeleton(lv)
    bk = level.save(lv, tmp_path / "bk")
    g = growth.load(lv)
    assert set(C.waiting(lv)) == set(C.PARTS)
    assert C.run(lv, g, meshes, MOD, bk) == []
    assert C.waiting(lv) == {} and not (lv.path / C.STATE).exists()
    for f in ("terraindata.raw", "Colormaps/tx01x01.dds", "Colormaps/tx_s7.dds", "Detailmaps/tx00x01_1.dds", "LowDetailmaps/tx_s0.dds", "lowdetailtexture.dds",
              "groundhemi.dds", "Undergrowth.dat", "UndergrowthAtlas0.dds", "Overgrowth/OvergrowthCollision.con", "Overgrowth/OvergrowthAtlas.tai"):
        assert (lv.path / f).exists(), f


def test_waiting_list_survives(tmp_path):
    from bf2map import newlevel
    lv = level.blank(tmp_path / "my_map", 257, 2.0)
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "bk")
    C.mark(lv, "textures", "tx00x01")
    C.mark(lv, "textures", "tx01x01")
    C.mark(lv, "overgrowth", "places")
    assert C._state(lv) == {"textures": ["tx00x01", "tx01x01"], "overgrowth": ["places"]}


def test_old_polish_names_are_replaced(tmp_path):
    p = tmp_path / "m"
    for f, t in {"Editor/pola_map_edytor.json": "[]", "Skrzyzowania.con": "object.geometry.loadMesh Levels\\m\\Roads\\skrzyzowanie_1_compiled.mesh\r\n",
                 "Roads/skrzyzowanie_1_compiled.mesh": "x", "Init.con": "run Skrzyzowania.con\r\n", "objects/staticobjects/pola/a/a.con": "a",
                 "Fields.con": "run /objects/staticobjects/pola/a/a.con\r\n"}.items():
        (p / f).parent.mkdir(parents=True, exist_ok=True)
        (p / f).write_text(t, newline="")
    assert level.state_file(p, "Editor/bf2pme_fields.json").name == "pola_map_edytor.json"
    level.rename_old_files(p, level.Backup(tmp_path / "bk", p))
    left = {str(f.relative_to(p)).replace("\\", "/"): f.read_text() for f in p.rglob("*") if f.is_file()}
    assert set(left) == {"Editor/bf2pme_fields.json", "Junctions.con", "Roads/junction_1_compiled.mesh", "Init.con", "objects/staticobjects/fields/a/a.con", "Fields.con"}
    assert "junction_1_compiled" in left["Junctions.con"] and "Junctions.con" in left["Init.con"] and "staticobjects/fields/a" in left["Fields.con"]


def test_older_than_the_painted_ground(tmp_path, meshes):
    """The user painted in a version without compiling: the tiles in Editor are newer than those of the game."""
    import os
    src, dst = copy("operation_fading_reach", tmp_path, ("Editor", "Colormaps", "Detailmaps", "LowDetailmaps", "overgrowth"))
    for f in dst.rglob("*"):
        if f.is_file():
            os.utime(f, (1e9, 1e9))
    shutil.copy2(src / "terraindata.raw", dst / "terraindata.raw")
    os.utime(dst / "terraindata.raw", (1e9, 1e9))
    lv = level.load(dst)
    assert C.outdated(lv) == {} and C.waiting(lv) == {}
    now = 1e9 + 3600
    os.utime(dst / "Editor/Colormaps/tx02x03.dds", (now, now))
    os.utime(dst / "Editor/Detailmaps/tx04x05_2.dds", (now, now))
    assert set(C.outdated(lv)["textures"]) == {"tx02x03", "tx04x05"}
    os.utime(dst / "HeightmapPrimary.raw", (now, now))
    assert C.waiting(lv).keys() == {"terrain", "textures", "overgrowth"} and C.waiting(lv)["overgrowth"] == ["places"]
    notes = C.run(lv, growth.load(lv), meshes, MOD, level.Backup(tmp_path / "bk", dst))
    assert not notes and C.outdated(lv) == {} and C.waiting(lv) == {}
    a = dds.read(dst / "Colormaps/tx02x03.dds")[..., :3].astype(int)
    b = dds.read(dst / "Editor/Colormaps/tx02x03.dds")[..., :3].astype(int)
    k = b.shape[0] // a.shape[0]
    b = b.reshape(a.shape[0], k, a.shape[1], k, 3).mean((1, 3)) if k > 1 else b
    assert np.abs(a - b).mean() < 6                                       # the game now has what was painted
