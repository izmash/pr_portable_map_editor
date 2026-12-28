"""Water in the preview: what it reads from the files of the game and the map."""
import numpy as np
import pytest

from bf2map import dds, envmaps, objects as ob, sky, water


def test_cube_goes_there_and_back(tmp_path):
    F = [np.full((envmaps.SIZE, envmaps.SIZE, 3), (30 * i, 200 - 20 * i, 90), np.uint8) for i in range(6)]
    f = tmp_path / "EnvMap0.dds"
    f.write_bytes(envmaps.cube(F))
    G = water.faces(f)
    assert len(G) == 6 and all(g.shape == F[0].shape and np.abs(g.astype(int) - a).max() < 9 for g, a in zip(G, F))
    f.write_bytes(dds.dxt1_mips(F[0], 1))
    with pytest.raises(ValueError):
        water.faces(f)


def test_missing_waves_are_a_flat_surface(tmp_path):
    w = water.waves(tmp_path / "none.dds")
    n = w[0, 0, 0].astype(float) / 255 * 2 - 1
    assert w.shape[-1] == 3 and n[1] > .98 and abs(n[0]) < .02 and abs(n[2]) < .02


def test_water_material():
    assert water.is_water(["objects/water/textures/WaterTemp.dds"]) and not water.is_water(["wood.dds"]) and not water.is_water([])


def test_planes_that_the_game_does_not_show(tmp_path):
    """Baked while the ground was above the water: the depth is 0, and the game draws nothing."""
    d = tmp_path / "Lightmaps" / "Objects"
    d.mkdir(parents=True)
    a = np.full((64, 64, 3), 255, np.uint8)
    a[:32, :32, 0], a[:32, 32:, 0] = 0, 120
    (d / "LightmapAtlas0.dds").write_bytes(dds.dxt1_mips(a, 1))
    lines = "waterplane_32=00=10=5=20", "waterplane_32=00=-10=5=20"
    (d / "LightmapAtlas.tai").write_text("# a comment\n" + "".join(
        f"{n}.dds\t\tLightmapAtlas0.dds, 0, {x:.6f}, 0.000000, 0.500000, 0.500000\n" for n, x in zip(lines, (0, .5))), "latin-1")
    O = [ob.Obj("waterplane_32", x, 5.5, 20) for x in (10, -10, 300)] + [ob.Obj("house", 10, 5.5, 20)]
    assert water.unseen(tmp_path, O) == [(0, True), (2, False)]
    assert water.unseen(tmp_path / "other", O) == []


def test_colour_of_the_water_comes_from_the_map():
    t = "renderer.waterColor 0.31/0.27/0.18\nrenderer.waterSpecularColor 0.4/0.4/0.3/0\nrenderer.waterSpecularPower 40\n"
    e = sky.env("", t)
    assert np.allclose(e["water"], (.31, .27, .18)) and e["shine_power"] == 40 and "water_a" not in e
