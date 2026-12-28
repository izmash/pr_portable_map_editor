"""Heightmaps with a 1 m grid and their legacy copy."""
import re

import numpy as np
import pytest

from bf2map import compiler, growth, highres, level, newlevel, terrain_compile
from bf2map.view3d import patches


def made(tmp_path, n=2049, scale=1, name="fine"):
    """A saved map with hills."""
    lv = level.blank(tmp_path / name, n, scale, 50)
    t = np.linspace(0, 9, n)
    lv.height[:] = 60 + 20 * np.sin(t)[None] * np.cos(1.3 * t)[:, None]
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
    assert "legacy" not in re.findall(r"(?i)\S*HeightmapSecondary\S*", text)[0].lower()
    assert "run legacy/Heightdata.con" in (p / "Init.con").read_text("latin-1")
    assert re.search(rf"(?i)primaryWorldScale {k}/\S+/{k}", (p / "Terrain.con").read_text("latin-1"))
    back = level.load(p)
    assert (back.n, back.low_n, back.tiles, back.scale, back.fine_game) == (n, 1025, 8, 1, False) and not back.warnings and not back.dirty
    assert np.abs(back.height - lv.height).max() < .01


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
    assert (old.n, old.low_n) == (1025, 0) and "height" in old.dirty and any("BF2Editor" in w for w in old.warnings)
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
