"""Trawa 3D: siatki, tekstury i rozstawienie."""
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import MOD

from bf2map import grass, growth as G

LEVELS = MOD / "levels"

CFG = "ViewDistance 60\nMaterial a 1\n{\n GeneralHeight 0\n Type t\n {\n Mesh hexagon\n Texture x\n RandomSizeScale 0.5 1\n Density 0.5\n TerrainColorScale 1\n }\n}\n"


def level(under):
    n = under.shape[0]
    return SimpleNamespace(under=under, half=128.0, world=256.0, scale=256 / (n - 1), n=n, path=None, height=np.zeros((n, n), np.float32),
                           height_at=lambda x, z: 0.0)


def test_obj_and_cross():
    v = grass.read_obj("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1/1 2/2/1 3/3/1 4/4/1\n")
    assert v.shape == (6, 5) and v[2].tolist() == [1, 1, 0, 1, 0]          # czubek trawy to góra obrazka
    c = grass.cross(2, 0.5)
    assert c[:, 1].max() == 0.5 and c[c[:, 1] == 0.5][:, 4].max() == 0


def test_place(tmp_path):
    a = np.zeros((129, 129), np.uint8)
    a[:, 65:] = 1                                          # trawa tylko na wschodzie
    lv, g, T = level(a), G.parse("under", CFG), grass.Grass(tmp_path)
    R, out = T.place(lv, g, (0, 2, 0))
    P = out[0][1]
    assert R == 60 and P[:, 0].min() >= 0 and np.hypot(P[:, 0], P[:, 1]).max() < 60
    assert abs(len(P) / (np.pi * 3600 / 2) - 36 / (128 / 15) ** 2) < 0.04 and 0.5 <= P[:, 3].min() and P[:, 3].max() <= 1
    Q = T.place(lv, g, (10, 2, 3))[1][0][1]                # po ruchu kamery te same kępy stoją w tych samych miejscach
    key = lambda A, c: {tuple(r) for r in A[np.hypot(A[:, 0] - c[0], A[:, 1] - c[1]) < 40].round(3).tolist()}
    assert key(P, (5, 2)) == key(Q, (5, 2))
    assert T.place(lv, g, (0, 100, 0))[1] == []            # z wysoka trawy nie widać
    R, out = T.place(lv, g, (0, 2, 0), most=500)
    assert R < 60 and sum(len(r) for _, r in out) == 500


def test_random_numbers_of_the_game():
    """The game multiplies twice, 24112 and 26143, modulo 2^31 - 1."""
    s, seed = 777, np.uint64(777)
    for p in grass._powers(300):
        s = s * 24112 % grass.PRIME * 26143 % grass.PRIME
        assert int(seed * p % np.uint64(grass.PRIME)) == s


@pytest.mark.parametrize("dens", [0.005, 0.012, 0.05, 0.4, 0.9, 2])
def test_even_density(tmp_path, dens):
    """The game rounds clumps per side down. With even density every plant appears, in about the number that was set."""
    a = np.ones((129, 129), np.uint8)
    lv, g, T = level(a), G.parse("under", CFG.replace("Density 0.5", f"Density {dens}").replace("ViewDistance 60", "ViewDistance 90")), grass.Grass(tmp_path)
    got, lv.tiles = {}, 2                                       # two terrain patches along the map, as on a 1 km map
    for lv.even in (False, True):
        out = T.place(lv, g, (0, 2, 0))[1]
        P = out[0][1] if out else np.zeros((0, 7))
        got[lv.even] = (np.hypot(P[:, 0], P[:, 1]) < 60).sum() / (np.pi * 3600)
    want, side = max(dens, .01), 128 / 15
    assert got[False] <= want * 1.05 and (side * want ** .5 >= 1 or got[False] == 0)
    assert abs(got[True] - want) <= abs(got[False] - want) + want * .05 and got[True] > .6 * want


def test_low_variation_leaves_no_holes(tmp_path):
    a = np.ones((129, 129), np.uint8)
    lv, T, holes = level(a), grass.Grass(tmp_path), {}
    lv.tiles = 2
    for var in (0.5, 1):
        P = T.place(lv, G.parse("under", CFG.replace("Density 0.5", f"Density 0.5\n Variation {var}")), (0, 2, 0))[1][0][1]
        s = 128 / 15 / 6                                        # every clump starts in the middle of such a field
        have = {(int(np.floor(x / s + .5)), int(np.floor(z / s + .5))) for x, z in P[:, :2]}
        holes[var] = np.mean([(i, j) not in have for i in range(-20, 20) for j in range(-20, 20)])
    assert holes[1] > .15 and holes[.5] < holes[1] / 2


def test_choice_of_grids_and_textures(tmp_path):
    d = tmp_path / grass.SUB
    d.mkdir(parents=True)
    for n in ("hexagon.obj", "ME_rock.obj", "Fern.dds", "fieldgrass.dds", "seaplant02 .dds", "test.tga"):
        (d / n).touch()
    T = grass.Grass(tmp_path)
    assert T.grids() == ["hexagon", "ME_rock"] and T.textures() == ["Fern", "fieldgrass"]       # no name that ends with a space
    T.atlas = {"fern": (), "own_grass": ()}
    assert T.textures() == ["Fern", "fieldgrass", "own_grass"]                                  # also the ones only the map has
    g = G.parse("under", CFG + CFG.replace("Texture x", "Texture X").replace("a 1", "b 2") + "Material c 3\n{\n Type t\n {\n Density 1\n }\n}\n")
    assert grass.pairs(g.mats) == {"hexagon": {"x": 2}}


@pytest.mark.skipif(not (LEVELS / "operation_fading_reach").exists(), reason="brak PR")
def test_real_resources():
    from bf2map.level import Level
    lv = SimpleNamespace(path=LEVELS / "operation_fading_reach")
    T = grass.Grass(MOD.parent.parent)
    T.set_level(lv)
    full = T.mesh({"Mesh": "hexagon", "Texture": "grass_mix3"})
    dat = T._compiled("hexagon", "grass_mix3")
    assert dat.shape == full.shape == (54, 5) and T.image("grass_mix3").shape == (256, 512, 4)
    s = lambda v: v[np.lexsort(v.round(2).T)]
    assert np.allclose(s(dat)[:, :3], s(full)[:, :3], atol=2e-3)            # skompilowana siatka = siatka z BF2Editora
    assert dat[:, 3:].min() > -0.01 and dat[:, 3:].max() < 1.01
    top = lambda v: v[v[:, 1] > 0.3][:, 4].mean()
    assert abs(top(dat) - top(full)) < 0.05
