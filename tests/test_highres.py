"""Heightmaps with a 1 m grid and their legacy copy."""
import re

import numpy as np
import pytest

from bf2map import around, compiler, edit, growth, highres, level, newlevel, terrain_compile
from bf2map.view3d import patches


def made(tmp_path, n=2049, scale=1, name="fine"):
    """A saved map with hills."""
    lv = level.blank(tmp_path / name, n, scale, 50)
    t = np.linspace(0, 9, n)
    lv.height[:] = 60 + 20 * np.sin(t)[None] * np.cos(1.3 * t)[:, None]
    if lv.low_sec:
        level.extend_secondary(lv)
    lv.fit_height_range()
    growth.load(lv)
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "bk")
    return lv


def con(p):
    t = p.read_text("latin-1")
    head = t.partition("loadHeightData")[0]
    return int(re.search(r"(?i)setSize (\d+)", head)[1]), re.search(r"(?i)setScale (\S+)", head)[1].split("/")


@pytest.fixture(scope="module")
def fine(tmp_path_factory):
    return made(tmp_path_factory.mktemp("fine"))


@pytest.mark.parametrize("n", (2049, 4097))
def test_a_new_map_has_a_metre_grid_and_an_old_one(tmp_path, n):
    lv = made(tmp_path, n)
    p, k = lv.path, (n - 1) // 1024
    assert (p / "HeightmapPrimary.raw").stat().st_size == n * n * 2 and (p / "HeightmapPrimary.mat").stat().st_size == n * n
    assert (p / "legacy/HeightmapPrimary.raw").stat().st_size == 1025 ** 2 * 2 and (p / "legacy/HeightmapPrimary.mat").stat().st_size == 1025 ** 2
    a, b = con(p / "Heightdata.con"), con(p / "legacy/Heightdata.con")
    assert (a[0], a[1][0], a[1][2]) == (n, "1", "1") and (b[0], b[1][0], b[1][2]) == (1025, str(k), str(k)) and a[1][1] == b[1][1]
    big, small = (np.fromfile(p / q / "HeightmapPrimary.raw", "<u2").reshape(m, m) for q, m in (("", n), ("legacy", 1025)))
    assert (big[::k, ::k] == small).all()
    text = (p / "legacy/Heightdata.con").read_text("latin-1")
    assert f"Levels/{lv.name}/legacy/HeightmapPrimary.raw".lower() in text.replace("\\", "/").lower()
    for t, size, bits, folder, step in ((text, 257, 8, "legacy/", 4 * k), ((p / "Heightdata.con").read_text("latin-1"), n, 16, "", 1)):
        far = t.partition("loadHeightData")[2]
        assert re.findall(r"(?i)setSize (\S+ \S+)", far) == [f"{size} {size}"] * 8 and re.findall(r"(?i)setBitResolution (\d+)", far) == [str(bits)] * 8
        assert {s.split("/")[0] for s in re.findall(r"(?i)setScale (\S+)", far)} == {str(step)}
        assert len(re.findall(rf"(?i)Levels/{lv.name}/{folder}HeightmapSecondary_\w+\.raw", far)) == 8
        assert all((p / folder / f"HeightmapSecondary_{q}.raw").stat().st_size == size * size * bits // 8 for q in level.SECONDARY)
    assert "run legacy/Heightdata.con" in (p / "Init.con").read_text("latin-1")
    assert re.search(rf"(?i)primaryWorldScale {k}/\S+/{k}", (p / "Terrain.con").read_text("latin-1"))
    back = level.load(p)
    assert (back.n, back.low_n, back.low_sec, back.tiles, back.scale, back.fine_game) == (n, 1025, 257, 8, 1, False) and not back.warnings and not back.dirty
    assert np.abs(back.height - lv.height).max() < .01 and np.abs(around.heights(back) - around.heights(lv)).max() < .01


def test_the_game_gets_the_old_grid(fine):
    low = highres.coarse(fine)
    assert (low.n, low.scale, low.world, low.half) == (1025, 2, fine.world, fine.half) and (low.height == fine.height[::2, ::2]).all()
    assert terrain_compile.compile_terrain(fine) == terrain_compile.compile_terrain(low)
    assert fine.over.shape == (1025, 1025) and fine.plant_step(1025) == low.plant_step(1025)
    assert len(compiler.tile_names(fine)) == 64


def test_the_fine_grid_comes_first_and_the_old_one_is_the_reserve(tmp_path):
    lv = made(tmp_path)
    (lv.path / "HeightmapPrimary.raw").unlink()
    old = level.load(lv.path)
    assert (old.n, old.scale, old.low_n) == (1025, 2, 0) and any("legacy" in w for w in old.warnings)
    assert np.abs(old.height - lv.height[::2, ::2]).max() < .01


def test_a_heightmap_saved_by_an_old_editor_is_noticed(tmp_path):
    lv = made(tmp_path)
    p = lv.path
    for f in ("HeightmapPrimary.raw", "HeightmapPrimary.mat"):
        (p / f).write_bytes((p / "legacy" / f).read_bytes())
    (p / "Heightdata.con").write_bytes((p / "legacy/Heightdata.con").read_bytes().replace(b"legacy/", b"").replace(b"legacy\\", b""))
    old = level.load(p)
    assert (old.n, old.low_n, old.low_sec) == (1025, 0, 0) and "height" in old.dirty and any("BF2Editor" in w for w in old.warnings)
    level.save(old, tmp_path / "bk")
    assert not highres.runs_legacy(p) and not level.load(p).warnings


def test_a_fine_map_without_the_folder(tmp_path):
    lv = made(tmp_path)
    for f in (lv.path / "legacy").iterdir():
        f.unlink()
    (lv.path / "Init.con").write_bytes((lv.path / "Init.con").read_bytes().replace(b"legacy/", b""))
    q = level.load(lv.path)
    assert (q.n, q.low_n, q.tiles, q.fine_game) == (2049, 1025, 8, True)


@pytest.mark.parametrize("smooth", (True, False))
@pytest.mark.parametrize("n, scale", ((1025, 2), (1025, 4), (513, 2), (257, 2)))
def test_upgrade(tmp_path, n, scale, smooth):
    lv = made(tmp_path, n, scale, "old")
    before, mats, raw = lv.height.copy(), lv.mat.copy(), (lv.path / "HeightmapPrimary.raw").read_bytes()
    same = highres.upgrade(lv, smooth)
    assert (lv.scale, lv.n, lv.low_n) == (1, (n - 1) * scale + 1, n)
    assert (lv.height[::scale, ::scale] == before).all() and (lv.mat[::scale, ::scale] == mats).all() and (same[::scale, ::scale] == before).all()
    assert (lv.height == same).all() != smooth and np.abs(lv.height - same).max() < .2
    assert (lv.path / "HeightmapPrimary.raw").read_bytes() == raw                   # nothing written yet
    level.save(lv, tmp_path / "bk")
    assert (lv.path / "legacy/HeightmapPrimary.raw").read_bytes() == raw
    back = level.load(lv.path)
    assert (back.n, back.low_n, back.tiles) == (lv.n, n, (n - 1) // 128) and not highres.target(back)


def test_finer_ground_keeps_flats_and_scarps():
    h = np.full((9, 9), 10, np.float32)
    h[:, 5:] = 14
    q = highres.refine(h, 4)
    assert q.min() == 10 and q.max() == 14 and (q[:, :17] == 10).all() and (q[:, 20:] == 14).all() and (np.diff(q, axis=1) >= 0).all()


def test_same_shape_is_the_triangles_of_the_game():
    rng = np.random.default_rng(3)
    h = rng.uniform(0, 9, (5, 5)).astype(np.float32)
    q = highres.refine(h, 2, False)
    assert np.allclose(q[1::2, 1::2], (h[:-1, 1:] + h[1:, :-1]) / 2)
    assert np.allclose(q[::2, 1::2], (h[:, :-1] + h[:, 1:]) / 2) and np.allclose(q[1::2, ::2], (h[:-1] + h[1:]) / 2)


def test_which_grid_the_game_runs(tmp_path):
    lv = made(tmp_path)
    assert highres.played(lv).n == 1025
    lv.fine_game = True
    lv.dirty.add("game")
    level.save(lv, tmp_path / "bk")
    assert not highres.runs_legacy(lv.path) and level.load(lv.path).fine_game and highres.played(lv).n == 2049


def test_both_heightmaps_are_packed():
    from bf2map import release
    assert {release.place(f) for f in ("Heightdata.con", "HeightmapPrimary.raw", "legacy/Heightdata.con", "legacy/HeightmapPrimary.raw", "legacy/HeightmapPrimary.mat")} == {"server.zip"}


def test_surroundings_join_the_map_without_a_step(tmp_path):
    lv = made(tmp_path, 1025, 2, "old")
    rng = np.random.default_rng(1)
    lv.height += rng.uniform(0, 6, lv.height.shape).astype(np.float32)          # rough, so the old coarse edge misses it by metres
    a = around.bind(lv)
    a += rng.uniform(0, 3, a.shape).astype(np.float32)
    a[256:513, 256:513] = lv.height[::4, ::4]
    lv.dirty |= {"height", "secondary"}
    level.save(lv, tmp_path / "bk")
    lv = level.load(lv.path)
    old, raw = around.heights(lv).copy(), {q: (lv.path / f"HeightmapSecondary_{q}.raw").read_bytes() for q in level.SECONDARY}
    assert highres.far_target(lv) == 2049
    highres.upgrade(lv)
    a = around.heights(lv)
    assert around.side(lv) == 2049 and lv.low_sec == 257 and not highres.far_target(lv) and all(np.shares_memory(a, s) for s in lv.secondary.values())
    b, out = a[::8, ::8], np.ones((769, 769), bool)
    out[256:513, 256:513] = False
    assert (b[out] == old[out]).all()                                          # old points keep their heights
    assert (a[2048:4097, 2048:4097] == lv.height).all()
    inside, across = np.abs(np.diff(lv.height[:, -9:], axis=1)).max(), np.abs(np.diff(a[2048:4097, 4096:4106], axis=1)).max()
    assert across < inside + 1                                                 # nothing like a wall at the edge
    level.save(lv, tmp_path / "bk")
    small = {q: np.frombuffer(raw[q], np.uint8).astype(int) - np.fromfile(lv.path / f"legacy/HeightmapSecondary_{q}.raw", np.uint8) for q in raw}
    assert all(np.abs(d).max() <= 1 and (d.reshape(257, 257)[1:-1, 1:-1] == 0).all() for d in small.values())
    back = level.load(lv.path)
    assert np.abs(around.heights(back) - a).max() < .01 and not back.warnings and not back.dirty


def test_only_the_surroundings_are_left_to_upgrade(tmp_path):
    """A map from version 2.11.0: the fine map in the old surroundings. Also one of 1 km, which never had an old grid."""
    for n in (2049, 1025):
        lv = made(tmp_path, n, 1, f"m{n}")
        lv.low_sec = 0
        lv.secondary = {q: a[::(n - 1) // 256, ::(n - 1) // 256].copy() for q, a in lv.secondary.items()}
        lv.sec_height, lv.sec_bound = None, False
        for f in (lv.path / "legacy").glob("*Secondary*"):
            f.unlink()
        lv.dirty |= {"height", "secondary"}
        level.save(lv, tmp_path / "bk")
        lv = level.load(lv.path)
        assert (around.side(lv), lv.low_sec, lv.low_n) == (257, 0, 1025 if n > 1025 else 0) and not lv.warnings
        assert not highres.target(lv) and highres.far_target(lv) == n
        h = lv.height.copy()
        highres.upgrade(lv)
        level.save(lv, tmp_path / "bk")
        lv = level.load(lv.path)
        assert (around.side(lv), lv.low_sec) == (n, 257) and np.abs(lv.height - h).max() < .01 and highres.runs_legacy(lv.path)
        t = (lv.path / "legacy/Heightdata.con").read_text("latin-1")
        assert ("legacy/HeightmapPrimary.raw" in t) == (n > 1025) and t.count("legacy/HeightmapSecondary") == 8
        assert terrain_compile.compile_terrain(lv) == terrain_compile.compile_terrain(highres.coarse(lv))


def test_damaged_surroundings_come_from_the_legacy_folder(tmp_path):
    lv = made(tmp_path, 1025, 1)
    (lv.path / "HeightmapSecondary_L1.raw").write_bytes(b"123")
    old = level.load(lv.path)
    assert around.side(old) == 257 and not old.low_sec and any("surroundings" in w for w in old.warnings)
    old.dirty.add("height")
    level.save(old, tmp_path / "bk")
    back = level.load(lv.path)
    assert around.side(back) == 257 and not back.warnings and not highres.runs_legacy(lv.path)


def test_tools_on_fine_surroundings(tmp_path):
    lv = made(tmp_path, 1025, 1)
    H, a = lv.half, around.heights(lv)
    before, st = a.copy(), edit.Stroke(lv)
    for _ in range(30):
        edit.sculpt(st, "raise", H, 100, 3, 6, .3)
        around.sculpt(st, "raise", H, 100, 3, 6, .3)                           # three metres, across the edge
    moved = np.argwhere(np.abs(a - before) > .05)
    assert 20 < len(moved) < 60 and (a[1024:2049, 1024:2049] == lv.height).all() and around.least(lv) == 1.5
    st = edit.Stroke(lv)
    around.follow_edges(st, 100)
    around.smooth(st)
    assert (a[1024:2049, 1024:2049] == lv.height).all() and np.isfinite(a).all()
    hist = edit.History()
    hist.push(st)
    hist.undo().apply(True)
    lo, hi = float(lv.height.min()), float(lv.height.max())
    v = around.ground_at(lv, H + 40, 7.0)
    lv.remap_heights(20, 20 + 2 * (hi - lo))
    assert abs(float(around.ground_at(lv, H + 40, 7.0)) - (20 + 2 * (float(v) - lo))) < .01


def test_all_nine_tiles_are_divided_together():
    for n, low, eye in ((2048, 1024, (3000, 20, 2100)), (4096, 1024, (9000, 5, 100)), (1024, 0, (1500, 300, 1500)), (512, 0, (0, 0, 0))):
        p = patches(n, low, np.array(eye, float), min(16, n // 128))
        S = np.zeros((3 * n // 128,) * 2, int)
        for c, r, s in p[:, :3]:
            b = np.s_[r // 128:r // 128 + s, c // 128:c // 128 + s]
            assert (S[b] == 0).all() and c // n == (c + 128 * s - 1) // n and r // n == (r + 128 * s - 1) // n       # no patch lies on two tiles
            S[b] = s
        k = n // 128
        assert S.all() and S[k:2 * k, k:2 * k].max() <= (n // low if low else 1) and len(p) < 700
        print(n, len(p))


def test_no_size_above_a_metre():
    assert highres.target(level.blank("x", 1025, 1)) == 0 and highres.target(level.blank("x", 2049, 1)) == 0
    with pytest.raises(ValueError):
        highres.upgrade(level.blank("x", 1025, 1))


@pytest.mark.parametrize("n, low", ((1024, 0), (2048, 1024), (4096, 1024)))
def test_patches_cover_the_ground_once(n, low):
    rng = np.random.default_rng(1)
    for eye in [None] if not low else [*(rng.uniform((-300, 0, -300), (n + 300, 500, n + 300)) for _ in range(12)), np.array([0., 1e5, 0.])]:
        P = patches(n, low, eye)
        S = np.zeros((n // 128, n // 128), int)
        for c, r, s, _, *_ in P:
            q = S[r // 128:r // 128 + s, c // 128:c // 128 + s]
            assert q.shape == (s, s) and not q.any()
            q[:] = s
        assert S.all() and len(P) <= 400
        for c, r, s, _, *side in P:                      # no neighbour is more than twice as coarse where the patch pretends otherwise
            c, r, m = c // 128, r // 128, len(S)
            for v, (i, j) in zip(side, ((r, c - 1), (r, c + s), (r - 1, c), (r + s, c))):
                assert v == (S[i, j] if 0 <= i < m and 0 <= j < m else 1)
