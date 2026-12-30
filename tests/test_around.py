"""The surroundings of the map: heights, painting, the low detail texture, saving and compiling."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import around, compiler, dds, edit, level, newlevel


@pytest.fixture
def lv(tmp_path):
    lv = level.blank(tmp_path / "test_map", 257, 2, base=50)
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "bk")
    return level.load(lv.path)


def test_sculpt_across_the_edge(lv, tmp_path):
    h0, s0 = lv.height.copy(), {k: v.copy() for k, v in lv.secondary.items()}
    H, st = edit.History(), edit.Stroke(lv)
    x, z, r = lv.half, 40.0, 60
    assert around.reaches(lv, x, z, r) and not around.reaches(lv, 0, 0, r)
    for _ in range(30):
        edit.sculpt(st, "raise", x, z, r, 40, .3, dt=1 / 30)
        around.sculpt(st, "raise", x, z, r, 40, .3, dt=1 / 30)
    H.push(st)
    p = np.arange(-lv.half, lv.half + 1, around.step(lv))
    assert np.allclose(lv.secondary["R1"][:, 0], lv.height_at(np.full(len(p), lv.half), p), atol=1e-3)       # no gap at the edge
    assert lv.secondary["R1"].max() > 75 and (lv.secondary["L1"] == s0["L1"]).all()
    assert abs(float(around.ground_at(lv, lv.half + 20, 40)) - float(lv.secondary["R1"][148, 10])) < 1
    assert {"height", "secondary"} <= lv.dirty and lv.modified
    H.undo().apply(True)
    assert (lv.height == h0).all() and all((lv.secondary[k] == s0[k]).all() for k in s0)
    H.redo().apply(False)
    level.save(lv, tmp_path / "bk")
    b = level.load(lv.path)
    assert np.abs(b.secondary["R1"] - lv.secondary["R1"]).max() <= b.sec_height_max / 256


def test_corner_belongs_to_all_neighbours(lv):
    st = edit.Stroke(lv)
    e = 1.5 * lv.world
    around.sculpt(st, "raise", -lv.half, -lv.half, 40, 100, .5, dt=.1)
    around.sculpt(st, "raise", lv.half + 100, lv.half, 40, 100, .5, dt=.1)
    assert (lv.secondary["R1"][-1] == lv.secondary["R1D1"][0]).all() and lv.secondary["R1"][-1].max() > 55
    assert (lv.secondary["L1U1"][-1, -1] == lv.height[0, 0]) and e == 768
    around.smooth(st), around.follow_edges(st, 200)
    lv.remap_heights(10, 60)                                       # rescaling must not touch shared edges twice
    assert lv.secondary["R1"][-1].tolist() == lv.secondary["R1D1"][0].tolist()


def test_paint(lv, tmp_path):
    kinds = [l.low_detail for l in lv.layers]
    rock, flat, tar = kinds.index(2), kinds.index(1), kinds.index(0)
    st, x = edit.Stroke(lv), lv.half + 100
    assert around.type_at(lv, x, 0) == 1
    around.paint(st, x, 0, 40, 1, .9, layer=rock, tint=(200, 10, 20))
    assert around.type_at(lv, x, 0) == 2 and np.abs(lv.sec_color[around.at(lv, x, 0)].astype(int) - (200, 10, 20)).max() <= 1
    around.paint(st, x, 0, 10, 1, .9, layer=tar)
    assert around.type_at(lv, x, 0) == 0
    c0 = lv.color.copy()
    around.paint(st, lv.half, 0, 30, 1, .9, tint=(1, 2, 3))
    a, b = around.at(lv, lv.half + 5, 0), around.at(lv, lv.half - 5, 0)
    assert lv.sec_color[a].tolist() == [1, 2, 3] and lv.sec_color[b].tolist() != [1, 2, 3] and (lv.color == c0).all()
    assert around.changed(lv) == {3}                               # tx_s3 lies to the east
    H = edit.History()
    H.push(st)
    want = lv.sec_color.copy(), lv.sec_low.copy()
    level.save(lv, tmp_path / "bk")
    b = level.load(lv.path)
    E = np.s_[512:1024, 1024:]
    assert (b.sec_color[E] == want[0][E]).all() and (b.sec_low[E] == want[1][E]).all() and not b.modified and not lv.modified
    H.undo().apply(True)
    assert around.type_at(lv, x, 0) == 1 and around.changed(lv) == {3}
    # rock only on slopes, everywhere outside
    k = around.bind(lv)
    k[:] = 50
    k[:, :100] += np.arange(100, 0, -1) * 2
    st = edit.Stroke(lv)
    m = edit.terrain_mask(lv, (25, 90), None, lambda x, z: around.ground_at(lv, x, z), around.step(lv))
    done = around.paint_everywhere(st, m, layer=rock)
    assert 5 < done < 30 and around.type_at(lv, -700, 0) == 2 and around.type_at(lv, 700, 0) == 1
    assert flat != rock


def test_texture_has_the_same_size_outside(lv):
    """Stripes 32 m wide stay 32 m wide."""
    t = np.zeros((512, 512, 3), np.uint8)
    t[:, (np.arange(512) // round(32 / lv.px)) % 2 == 1] = 240
    st = edit.Stroke(lv)
    around.paint(st, lv.half + 128, 0, 120, 1, .95, texture=t)
    r = around.at(lv, 0, 0)[0]
    row = lv.sec_color[r, around.at(lv, lv.half + 40, 0)[1]:around.at(lv, lv.half + 220, 0)[1], 0].astype(int)
    edges = np.flatnonzero(np.abs(np.diff((row > 120).astype(int)))) * lv.world / 512
    assert len(edges) >= 4 and np.allclose(np.diff(edges), 32, atol=2)


def test_low_detail_texture(lv, tmp_path):
    rng = np.random.default_rng(1)
    rock, sand = (np.repeat(rng.integers(a, b, (512, 512, 1), np.uint8), 3, -1) for a, b in ((0, 120), (150, 250)))
    img = np.stack([around.channel(rock), around.channel(rock, contrast=.5), around.channel(sand, rock, .4)], -1)
    assert np.abs(img.reshape(-1, 3).mean(0) - 127.5).max() < 1.5 and img[..., 1].std() < img[..., 0].std() * .6
    assert abs(around.channel(rock, even=False).mean() - rock.mean()) < 2
    lv.low_texture, lv.far_tiling, lv.low_recipe = img, ((4.0, 2.0), 8.0), {"flat": ["a", "", 40]}
    assert lv.modified
    level.save(lv, tmp_path / "bk")
    data = (lv.path / around.LOW_FILE).read_bytes()
    assert len(data) == 698496 and data[28] == 5                   # as defaultLowDetail.dds
    assert np.abs(dds.read(data)[..., :3].astype(int) - img).max() <= 8
    assert not lv.modified and around.tiling(lv) == ((4.0, 2.0), 8.0) and around.recipe(lv)["flat"][0] == "a"
    assert "SetFarTopTilingHi 8" in (lv.path / "Editor/GroundProperties.con").read_text("latin-1")
    f = MOD.parent.parent / around.DEFAULT_LOW
    if f.exists():
        assert f.read_bytes()[:128] == data[:128]


def test_layer_type_is_saved(lv, tmp_path):
    i = [l.low_detail for l in lv.layers].index(1)
    lv.set_layer(i, low=2)
    level.save(lv, tmp_path / "bk")
    assert level.load(lv.path).layers[i].low_detail == 2


def test_compiled_for_the_game(lv, tmp_path):
    """The painted corner lands in the right place of the compiled, turned tile."""
    st = edit.Stroke(lv)
    lv.sec_color[:] = 100
    around.paint(st, lv.half + 40, -lv.half + 40, 38, 1, .95, layer=[l.low_detail for l in lv.layers].index(2), tint=(250, 0, 0))
    level.save(lv, tmp_path / "bk")
    out = compiler.around(lv, 3)
    c, low = (dds.read(out[f"{k}/tx_s3.dds"])[..., :3].astype(int) for k in ("Colormaps", "LowDetailmaps"))
    for a in (c, low):
        assert a.shape[0] in (256, 512)
    flat = np.rot90(low, -compiler.TURNS[3])                       # back to north at the high rows
    assert flat[20, 20, 2] > 200 and flat[-20, 20, 0] > 200
    want = lv.sec_color[512:1024, 1024:].copy()
    (lv.path / "Editor/Colormaps/tx_s3.dds").unlink()              # a map without the source picture
    level_file = lv.path / "Colormaps/tx_s3.dds"
    level_file.parent.mkdir(exist_ok=True)
    level_file.write_bytes(out["Colormaps/tx_s3.dds"])
    around.load(lv)
    got = lv.sec_color[512:1024, 1024:].astype(int)
    assert abs(got[400, 400] - want[400, 400]).max() < 14 and got[20, 20, 0] > 100 > got[20, 20, 1] + 60      # bright colours are cut off by the light


@pytest.mark.parametrize("name", ("operation_fading_reach", "carentan"))
def test_untouched_map_is_not_changed(name):
    p = MOD / "levels" / name
    if not (p / "HeightmapSecondary_R1.raw").exists():
        pytest.skip()
    lv = level.load(p)
    s = {k: v.copy() for k, v in lv.secondary.items()}
    around.ground_at(lv, np.array([0.0, lv.half * 2]), np.array([0.0, 0.0]))
    assert not lv.modified and all((lv.secondary[k] == s[k]).all() for k in s)
    f = p / "Editor/Colormaps/tx_s0.dds"
    if f.exists():
        a = dds.read(f)[..., :3]
        assert a.shape[0] != 512 or (lv.sec_color[1024:, :512] == a).all()


@pytest.mark.parametrize("n, scale, radius", ((1025, 2, 1), (1025, 2, 5), (1025, 4, 2), (1025, 4, 15), (2049, 1, 3)))
def test_a_small_brush_shapes_the_coarse_surroundings(n, scale, radius):
    lv = level.blank("x", n, scale, 50)
    rng = np.random.default_rng(5)
    for x, z in lv.half + rng.uniform(40, 400, (8, 2)):                 # wherever it lands between the points
        st = edit.Stroke(lv)
        for _ in range(30):
            around.sculpt(st, "raise", x, z, radius, 6, .3)
        assert (around.heights(lv) > 50.05).sum() >= 3
        hist = edit.History()
        hist.push(st)
        hist.undo().apply(True)
        assert (around.heights(lv) == 50).all()


def test_a_ramp_outside_the_map():
    lv = level.blank("x", 1025, 2, 50)
    H = lv.half
    st = edit.Stroke(lv)
    around.ramp(st, (H + 50, 0), (H + 250, 0), 20, .5, (50, 90))
    x = np.array([H + 50, H + 150, H + 250])
    assert np.allclose(around.ground_at(lv, x, 0 * x), (50, 70, 90), atol=1.5) and (lv.height == 50).all() and "secondary" in lv.dirty
    st = edit.Stroke(lv)
    around.ramp(st, (H - 100, 300), (H + 100, 300), 20, .5, (50, 60))       # its part on the map belongs to the other grid
    assert abs(float(around.ground_at(lv, H + 60, 300)) - 58) < 1.5 and around.heights(lv)[:, 2 * 256][300 // 8 + 128 + 256] == 50


def test_image_as_colour_of_the_surroundings(lv, tmp_path):
    img = np.zeros((300, 300, 3), np.uint8)
    img[:, :, 0] = np.linspace(0, 250, 300)              # brighter to the east
    img[200:, :, 1] = 200                                # green in the north
    before = lv.color.copy(), lv.sec_color.copy()
    st, h = edit.Stroke(lv), edit.History()
    around.put_picture(st, around.picture(lv, img))
    h.push(st)
    c = lambda x, z: lv.sec_color[around.at(lv, x * lv.world, z * lv.world)].astype(int)
    assert c(-1.2, 0)[0] < 60 < 200 < c(1.2, 0)[0] and c(0, 1)[1] > 190 and c(0, -1)[1] == 0
    n = around.PX
    assert np.array_equal(lv.color, before[0]) and np.array_equal(lv.sec_color[n:2 * n, n:2 * n], before[1][n:2 * n, n:2 * n])
    assert around.changed(lv) == set(range(8))
    level.save(lv, tmp_path / "b")
    again = level.load(lv.path).sec_color
    o = np.ones((3 * n, 3 * n), bool)
    o[n:2 * n, n:2 * n] = False
    assert np.array_equal(again[o], lv.sec_color[o])
    h.undo().apply(True)
    assert np.array_equal(lv.sec_color, before[1])


def test_texture_repeated_in_the_surroundings(lv):
    img = np.zeros((64, 64, 3), np.uint8)
    img[:, :32] = 255
    a = around.picture(lv, img, lv.world / 4)
    k = around.PX // 4
    assert a.shape == (3 * around.PX,) * 2 + (3,) and np.array_equal(a[:, k:], a[:, :-k]) and a[0, 5, 0] > 250 and a[0, k - 5, 0] < 5
    lv.color[:] = 40
    around.put_picture(edit.Stroke(lv), np.full_like(a, 200), blend=lv.world / 4)
    c = lambda x: int(lv.sec_color[around.at(lv, x * lv.world, 0)][0])
    assert c(.502) < 45 < c(.6) < c(.7) < 200 == c(.8)


def test_tile_names(lv):
    e = lv.half - 1
    assert around.tile_name(lv, -e, -e) == "tx00x00" and around.tile_name(lv, e, -e) == f"tx{lv.tiles - 1:02d}x00"
    for i, (x, z) in enumerate(level.SEC_COLOR_ORDER):
        assert around.tile_name(lv, x * lv.world, z * lv.world) == f"tx_s{i}"
