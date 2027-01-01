import hashlib
import shutil

import numpy as np
import pytest

from bf2map import dds, edit, fields, level, newlevel, staticmesh


def digest(root):
    return {str(f.relative_to(root)): hashlib.md5(f.read_bytes()).hexdigest() for f in root.rglob("*") if f.is_file()}


@pytest.fixture()
def lv(tmp_path):
    a = level.blank(tmp_path / "test_map", 257, 2, 20, 100)
    y, x = np.mgrid[0:257, 0:257]
    a.height[:] = 20 + 8 * np.sin(x / 20) + 6 * np.cos(y / 27)
    return a


def test_dds_roundtrip(tmp_path):
    a = np.random.default_rng(1).integers(0, 256, (64, 64, 3), np.uint8)
    dds.write32(tmp_path / "a.dds", a)
    assert (dds.read(tmp_path / "a.dds")[..., :3] == a).all()


def test_new_level_roundtrip(lv, tmp_path):
    newlevel.write_skeleton(lv)
    lv.weights[10, 20] = (0, 0, 55, 0, 200, 0)
    lv.color[5, 7] = (1, 2, 3)
    lv.secondary["U1"][:] = 33
    level.save(lv, tmp_path / "bk")
    b = level.load(lv.path)
    assert (b.n, b.scale, b.tiles) == (257, 2, 2)
    assert np.abs(b.height - lv.height).max() < 0.002
    assert tuple(b.weights[10, 20]) == (0, 0, 55, 0, 200, 0) and tuple(b.color[5, 7]) == (1, 2, 3)
    assert abs(b.secondary["U1"].mean() - 33) < 0.3 and not b.warnings
    with pytest.raises(FileExistsError):
        newlevel.write_skeleton(lv)


def test_high_terrain_extends_range(lv, tmp_path):
    newlevel.write_skeleton(lv)
    lv.height[100, 100] = 500
    level.save(lv, tmp_path / "bk")
    assert abs(level.load(lv.path).height[100, 100] - 500) < 0.01


def test_remap(lv):
    lv.remap_heights(5, 65)
    assert abs(lv.height.min() - 5) < 1e-3 and abs(lv.height.max() - 65) < 1e-3
    with pytest.raises(ValueError):
        lv.remap_heights(50, 50)


@pytest.mark.parametrize("mode", ["raise", "lower", "smooth", "flatten", "noise"])
def test_sculpt_local_and_undo(lv, mode):
    lv.height += np.random.default_rng(3).normal(0, 0.5, lv.height.shape).astype(np.float32)
    before, h = lv.height.copy(), edit.History()
    st = edit.Stroke(lv)
    for _ in range(10):
        edit.sculpt(st, mode, 10, -30, 25, 5, 0.3, target=22, dt=0.1)
    h.push(st)
    after = lv.height.copy()
    y, x = np.mgrid[0:257, 0:257] * 2 - 256
    far = np.hypot(x - 10, y + 30) > 27
    assert (after[far] == before[far]).all() and np.abs(after - before).max() > 0.05
    h.undo().apply(True)
    assert (lv.height == before).all()
    h.redo().apply(False)
    assert (lv.height == after).all()


def test_sculpt_at_edges(lv):
    for x, z in ((-256, -256), (256, 256), (-256, 256), (900, 900)):
        edit.sculpt(edit.Stroke(lv), "smooth", x, z, 30, 5, 0.3)
        edit.sculpt(edit.Stroke(lv), "noise", x, z, 30, 5, 0.3)


def test_paint_weights_sum(lv):
    st = edit.Stroke(lv)
    for i in range(6):
        for _ in range(7):
            edit.paint(st, i * 20 - 50, 0, 30, 0.37, 0.2, layer=i, tint=(200, 10, 10))
    assert (lv.weights.sum(-1) == 255).all()
    assert lv.mat[128, 128] != 0


def test_ramp(lv):
    a, b = (-100, 0), (100, 40)
    ha, hb = float(lv.height_at(*a)), float(lv.height_at(*b))
    edit.ramp(edit.Stroke(lv), a, b, 12)
    assert abs(float(lv.height_at(0, 20)) - (ha + hb) / 2) < 0.1


def test_field_mesh_drapes_on_terrain(lv, crops):
    c = crops["wheat_clump_01"]
    f = fields.Field("field_test_01", c.name)
    assert fields.fill_polygon(f, c, [(-150, -120), (140, -100), (120, 130), (-130, 110)], 4) > 1000
    m, (px, py, pz) = fields.build_mesh(lv, f, c)
    assert ((np.array([px, pz]) + lv.half) % lv.scale == 0).all()             # środek na wierzchołku siatki
    V = m.vertices
    ground = lv.height_at(V[:, 0] + px, V[:, 2] + pz) - py
    d = V[:, 1] - ground
    assert d.min() > -0.27 and d.min() < -0.23 and d.max() < 1.3
    L = m.geoms[0][0]
    assert len(m.vertices) > 65535 and len(L.materials) > 1                    # podział na porcje 16-bit
    for t in L.materials:
        q = m.indices[t.istart:t.istart + t.inum]
        assert q.max() == t.vnum - 1 and t.vnum <= 65535
    assert sum(t.vnum for t in L.materials) == len(V)
    assert staticmesh.dump(staticmesh.parse(staticmesh.dump(m))) == staticmesh.dump(m)


def test_all_crops_build(lv, crops):
    for c in crops.values():
        f = fields.Field("field_x", c.name)
        fields.paint(f, c, 0, 0, 20)
        assert f.clumps, c.name
        fields.build_mesh(lv, f, c)


def test_painting_is_idempotent(crops):
    c = crops["wheat_clump_01"]
    f = fields.Field("a", c.name)
    assert fields.paint(f, c, 0, 0, 30) and not fields.paint(f, c, 0, 0, 30)
    n = len(f.clumps)
    fields.paint(f, c, 10, 0, 10, erase=True)
    assert 0 < len(f.clumps) < n
    a = f.array()[:, :2]
    d = np.hypot(*(a[:, None] - a[None]).transpose(2, 0, 1)) + np.eye(len(a)) * 99
    assert d.min() > c.spacing * 0.6


def test_fading_load_save_only_touches_changes(fading, tmp_path):
    before = digest(fading)
    lv = level.load(fading)
    assert not lv.warnings and lv.layers[1].material.lower() == "grass" and lv.sea_level == 10.25
    level.save(lv, tmp_path / "bk")
    assert digest(fading) == before                       # zapis bez zmian niczego nie rusza
    st = edit.Stroke(lv)
    edit.paint(st, -900, -900, 20, 1, 0.5, layer=2, tint=(90, 80, 40))
    edit.sculpt(st, "raise", -900, -900, 20, 5, 0.5, dt=1)
    raw = np.fromfile(fading / "HeightmapPrimary.raw", "<u2")
    bk = level.save(lv, tmp_path / "bk")
    now = digest(fading)
    assert {k.replace("\\", "/") for k in now if now[k] != before.get(k)} <= {
        "HeightmapPrimary.raw", "HeightmapPrimary.mat", "Heightdata.con", "Terrain.con",
        "Editor/Colormaps/tx00x00.dds", "Editor/Detailmaps/tx00x00_1.dds", "Editor/Detailmaps/tx00x00_2.dds"}
    diff = np.fromfile(fading / "HeightmapPrimary.raw", "<u2") != raw
    assert 0 < diff.sum() < 600                           # zmienione tylko pod pędzlem
    for k in now:                                         # kopia zapasowa oddaje oryginał
        if now[k] != before[k]:
            assert hashlib.md5((bk.dir / k).read_bytes()).hexdigest() == before[k]


def test_fading_fields_become_objects(fading, crops, tmp_path):
    lv = level.load(fading)
    fs = fields.load_state(lv, crops)
    n = sum(len(f.clumps) for f in fs)
    assert n >= 13335                                       # the map it is copied from is still being worked on
    bk = level.Backup(tmp_path / "bk", lv.path)
    r = fields.export(lv, fs, crops, bk)
    print("pola:", r)
    t = (fading / "Fields.con").read_text("latin-1")
    assert t.count("Object.create") == len(fs) < 200 and "wheat_clump_01" not in t
    init = (fading / "Init.con").read_text("latin-1")
    assert init.count("run Fields.con") == 1 and init.index("else") < init.index("run Fields.con") < init.index("endIf")
    again = fields.load_state(lv, crops)                  # ponowne wczytanie bez dublowania
    assert sum(len(f.clumps) for f in again) == n
    fields.export(lv, again[1:], crops, bk)
    assert not (fading / "objects/vegitation/fields" / fs[0].name).exists()
    assert (fading / "Init.con").read_text("latin-1").count("run Fields.con") == 1


def test_empty_elevation_tiles_use_coarser_level(monkeypatch):
    import io

    from PIL import Image

    from bf2map import geo

    def fake(url, *a, **k):
        z = int(url.split("/")[-3])
        rgb = (0, 0, 0) if z > 10 else (130, 88, 0)          # 130*256 + 88 - 32768 = 600 m
        b = io.BytesIO()
        Image.new("RGB", (256, 256), rgb).save(b, "PNG")
        return b.getvalue()
    monkeypatch.setattr(geo, "_get", fake)
    assert np.allclose(geo._terrarium_tile(13, 4551, 2800), 600)


def test_fields_are_leaves_in_the_game(fading, crops, tmp_path):
    """See-through, evenly lit and still: what the engine and RaShaderLeaf.fx make of the files."""
    lv = level.load(fading)
    X, Z = np.meshgrid(np.arange(lv.n), np.arange(lv.n))
    lv.height[:] = 40 + 0.1 * X                                                 # a slope, 5% on a 2 m grid
    c = crops["wheat_clump_01"]
    f, g = fields.Field("field_a", c.name), fields.Field("field_b", c.name)
    fields.paint(f, c, 0, 0, 20), fields.paint(g, c, 0, 200, 150)
    for q, most in ((f, .05), (g, .1)):
        m, (_, py, _) = fields.build_mesh(lv, q, c)
        y, n = m.vertices[:, m.offset(staticmesh.USAGE_POSITION) + 1], m.offset(staticmesh.USAGE_NORMAL)
        assert (m.vertices[:, n:n + 3] == (0, 1, 0)).all()
        assert ((2 + y) ** 2 / 1024).max() < most and np.abs(2 + y).min() > .002
        a = q.array()
        assert abs(y.min() + py + fields.SINK - lv.height_at(a[:, 0] - c.radius, a[:, 1]).min()) < .3        # still on the ground
        for t in m.geoms[0][0].materials:
            assert np.allclose(t.bmin[1], y[t.vstart:t.vstart + t.vnum].min())
    # a map saved by 2.2.0
    bk = level.Backup(tmp_path / "bk", lv.path)
    fields.export(lv, [f], crops, bk)
    new, old = fading / "objects/vegitation/fields/field_a", fading / "objects/staticobjects/fields/field_a"
    old.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(new, old)
    (old.parent / "mine.txt").write_text("x")
    k = fading / "Fields.con"
    k.write_bytes(k.read_bytes().replace(b"/vegitation/", b"/staticobjects/"))
    assert fields.outdated(lv)
    fields.export(lv, fields.load_state(lv, crops), crops, bk)
    assert not fields.outdated(lv) and not old.exists() and (old.parent / "mine.txt").exists() and (new / "Meshes/field_a.staticmesh").exists()
    assert b"run /objects/vegitation/fields/field_a/field_a.con" in k.read_bytes()


def test_field_hook_lost_in_bf2editor(fading, crops, tmp_path):
    lv = level.load(fading)
    f = fields.Field("field_1", next(iter(crops)))
    fields.paint(f, crops[f.crop], 0, 0, 20, False, lv.half)
    bk = level.save(lv, tmp_path / "bk")
    fields.export(lv, [f], crops, bk)
    assert not fields.hook_missing(lv)
    init = lv.path / "Init.con"
    init.write_bytes(init.read_bytes().replace(b"run Fields.con", b""))        # tak robi BF2Editor
    assert fields.hook_missing(lv) and fields._hook_init(lv, bk) and not fields.hook_missing(lv)
