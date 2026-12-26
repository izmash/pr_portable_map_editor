"""Packing into the archives of a released map."""
import zipfile

import pytest

from bf2map import level, release as R
from bf2map.app import DEFAULT_MOD as MOD

PR = MOD.parent / "pr"


@pytest.mark.skipif(not (PR / "levels").exists(), reason="PR is not installed")
def test_every_released_map_is_split_the_same_way():
    n, bad = 0, []
    for d in sorted((PR / "levels").iterdir()):
        for z in ("server.zip", "client.zip"):
            if (d / z).exists():
                with zipfile.ZipFile(d / z) as a:
                    for k in a.namelist():
                        if k.lower() not in ("clientarchives.con", "serverarchives.con"):
                            n += 1
                            bad += [(d.name, z, k)] * (R.place(k) != z)
    print(n, bad)
    assert n > 20000 and len(bad) <= 5                      # a readme and three atlas lists in the wrong archive


@pytest.mark.skipif(not (MOD / "levels/deagle5").exists() or not (PR / "levels/deagle5").exists(), reason="PR is not installed")
def test_packed_map_has_the_files_of_the_released_one(tmp_path):
    lv = level.load(MOD / "levels/deagle5")
    p = R.plan(lv)
    R.write(lv, p, p.custom, tmp_path / "deagle5")
    names = lambda f: set(zipfile.ZipFile(f).namelist()) if f.exists() else set()
    for z in ("server.zip", "client.zip"):
        a, b = names(tmp_path / "deagle5" / z), {k.lower() for k in names(PR / "levels/deagle5" / z)}
        print(z, "only here", sorted(a - b)[:10], "only in PR", sorted(b - a)[:10])
        assert a == {k.lower() for k in a} and len(a ^ b) <= .1 * len(b)
    assert {f.name.lower() for f in (tmp_path / "deagle5/info").iterdir()} >= {"deagle5.desc"}


def small(tmp_path):
    lv = level.blank(tmp_path / "little_map", 257, 4)
    files = {"Init.con": "run x", "Heightdata.con": "x", "clientarchives.con": "fileManager.mountArchive Levels/old_name/objects_client.zip Objects\nrem mine\n",
             "Editor/GamePlayObjects.con": "x", "GameModes/gpm_cq/64/GamePlayObjects.con": "Object.create a", "Colormaps/tx00x00.dds": "d", "TerrainData.raw": "t",
             "Hud/Minimap/original.png": "p", "HeightmapPrimary.raw": "h", "HeightmapPrimary copy.raw": "h", "Undergrowth.raw": "u", "Info/little_map.desc": "<map>",
             "bf2_tpaint/x.exe": "x", "Lightmaps_night/tx00x00.dds": "d", "objects/StaticObjects/my/thing/thing.con": "c",
             "objects/StaticObjects/my/thing/Meshes/thing.staticmesh": "m", "objects/StaticObjects/my/thing/Textures/thing.psd": "no", "common/sound/a.ogg": "s", "sound/menu/music/Unicode_little.ogg": "s", "sound/notes.txt": "x"}
    for k, v in files.items():
        f = lv.path / k
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(v)
    return lv


def test_small_map(tmp_path):
    lv = small(tmp_path)
    p = R.plan(lv)
    R.write(lv, p, p.custom, tmp_path / "out/little_map")
    d = tmp_path / "out/little_map"
    Z = {f.name: set(zipfile.ZipFile(f).namelist()) for f in d.glob("*.zip")}
    assert Z["server.zip"] == {"init.con", "heightdata.con", "heightmapprimary.raw", "gamemodes/gpm_cq/64/gameplayobjects.con", "clientarchives.con", "serverarchives.con"}
    assert Z["client.zip"] == {"colormaps/tx00x00.dds", "terraindata.raw", "undergrowth.raw", "lightmaps_night/tx00x00.dds"}
    assert Z["objects_server.zip"] == {"staticobjects/my/thing/thing.con"} and Z["objects_client.zip"] == {"staticobjects/my/thing/meshes/thing.staticmesh"}
    assert Z["common_client.zip"] == {"sound/a.ogg", "sound/menu/music/unicode_little.ogg"} and [f.name for f in (d / "info").iterdir()] == ["little_map.desc"]
    s = zipfile.ZipFile(d / "server.zip")
    assert s.read("clientarchives.con").decode().split("\r\n") == ["rem mine", "fileManager.mountArchive Levels/little_map/objects_client.zip Objects",
                                                                 "fileManager.mountArchive Levels/little_map/common_client.zip Common", ""]
    assert s.read("serverarchives.con").decode().strip() == "fileManager.mountArchive Levels/little_map/objects_server.zip Objects"
    t = " | ".join(p.notes)
    assert "not compiled" in t and "no minimap" in t and "gpm_cq 64" in t
    assert not [f for f in (tmp_path / "out").iterdir() if f.name.startswith(".")]
    with pytest.raises(FileExistsError):
        R.write(lv, p, p.custom, d)
    # nothing half made is left behind
    with pytest.raises(InterruptedError):
        R.write(lv, p, p.custom, tmp_path / "out/other", stop=lambda: True)
    assert [f.name for f in (tmp_path / "out").iterdir()] == ["little_map"]


def test_folder_added_by_hand(tmp_path):
    f = tmp_path / "mod/objects/StaticObjects/pack/a/a.con"
    f.parent.mkdir(parents=True)
    f.write_text("x")
    assert R.folder_content(f.parent).files == {"objects_server.zip": {"staticobjects/pack/a/a.con": f}} == R.folder_content(f).files
    g = tmp_path / "elsewhere/a.con"
    g.parent.mkdir()
    g.write_text("x")
    with pytest.raises(ValueError, match="objects or common"):
        R.folder_content(g.parent)


def test_custom_objects_are_found(tmp_path):
    """An object of the mod that the released one does not have goes with its mesh, its texture and the version of the suffix."""
    from types import SimpleNamespace as N
    from bf2map import objects as ob, staticmesh as sm
    mod = tmp_path / "mod"
    src = next((MOD / "objects/staticobjects/common").rglob("*.staticmesh"), None) if MOD.exists() else None
    if src is None:
        pytest.skip("PR is not installed")
    tex = [x.decode("latin-1").lower().replace("\\", "/") for lod in sm.load(src).geoms[0] for m in lod.materials for x in m.maps][0]
    d = mod / "objects/staticobjects/my/box"
    (d / "meshes").mkdir(parents=True)
    (d / "meshes/box.staticmesh").write_bytes(src.read_bytes()), (d / "meshes/box.collisionmesh").write_bytes(b"c")
    (d / "box.con").write_text("ObjectTemplate.create SimpleObject box\nObjectTemplate.geometry box\n"), (d / "box.tweak").write_text("rem")
    t = mod / tex if tex.startswith("objects/") else mod / "objects" / tex
    t.parent.mkdir(parents=True)
    t.write_bytes(b"1"), t.with_name(t.stem + "_snow.dds").write_bytes(b"2")
    lv = level.blank(mod / "levels/m", 257, 4)
    lv.path.mkdir(parents=True)
    (lv.path / "StaticObjects.con").write_text("Object.create box\nObject.create known\n")
    lib = ob.Library(mod).load()
    C, notes = R.find_custom(lv, lib, ob.Models(lib, mod, lv.path, "snow"), {"objects": set(), "common": set()})
    assert [c.name for c in C] == ["box"] and not notes
    k = tex.removeprefix("objects/")
    assert set(C[0].files["objects_server.zip"]) == {"staticobjects/my/box/box.con", "staticobjects/my/box/box.tweak", "staticobjects/my/box/meshes/box.collisionmesh"}
    assert set(C[0].files["objects_client.zip"]) == {"staticobjects/my/box/meshes/box.staticmesh", k, k.replace(".dds", "_snow.dds")}
    names = {"objects": {x for f in C[0].files.values() for x in f}, "common": set()}
    assert R.find_custom(lv, lib, ob.Models(lib, mod, lv.path, "snow"), names)[0] == [], N
