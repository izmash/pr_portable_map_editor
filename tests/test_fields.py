"""Fields of single plants: cutting plants out of clumps, painting, rows, changing clumps, files."""
import json

import numpy as np
import pytest

from bf2map import fields as F, level, minimap as mm, staticmesh as sm

SQUARE = [(-100, -100), (100, -100), (100, 100), (-100, 100)]


def xz(f):
    return f.array()[:, :2]


def test_every_crop_gives_a_plant(crops):
    clumps, single = ({k: c for k, c in crops.items() if c.single == s} for s in (False, True))
    assert {"wheat_plant", "corn_maize_plant", "sunflower_plant"} <= single.keys() and not any("plant" in k for k in clumps)
    assert {c.texture.lower() for c in single.values()} == {c.texture.lower() for c in clumps.values()}
    for c in single.values():
        P = c.mesh.vertices[:, :3]
        assert c.verts == 8 and len(c.mesh.indices) == 12 and .4 < c.radius < 2.1 and 1 < P[:, 1].max() < 3 and abs(P[:, 1].min()) < .01, c.name
        sm.parse(sm.dump(c.mesh))
    assert single["wheat_plant"].wide and not single["corn_maize_plant"].wide


@pytest.mark.parametrize("name", ["wheat_plant", "corn_maize_plant"])
@pytest.mark.parametrize("rows, turn", [(False, 0), (True, 0), (True, 35)])
def test_outline_is_filled_evenly_and_to_the_edge(crops, name, rows, turn):
    c, f = crops[name], F.Field("a", name, rows=rows, turn=turn)
    n = F.fill_polygon(f, c, SQUARE, 1)
    assert n == len(f.clumps) and abs(f.area(c) - 198 ** 2 / 10000) < .12
    assert np.abs(xz(f)).max() <= 99 and all(np.abs(xz(f)[:, k]).max() > 98 for k in (0, 1))
    H = np.histogram2d(*xz(f).T, bins=8, range=((-96, 96), (-96, 96)))[0]
    assert H.min() > .8 * H.mean()
    assert F.fill_polygon(f, c, SQUARE, 1) == 0                                         # the same again adds nothing


def test_rows_are_straight(crops):
    c, f = crops["corn_maize_plant"], F.Field("a", "corn_maize_plant", spacing=2, rows=True, turn=30)
    F.fill_polygon(f, c, SQUARE, 0)
    a = np.radians(30)
    across = (xz(f) @ (np.cos(a), -np.sin(a))) / 2
    assert np.abs(across - np.rint(across)).max() < .05


def test_brush_adds_and_erases_exactly(crops):
    c, f = crops["wheat_plant"], F.Field("a", "wheat_plant")
    assert F.paint(f, c, 0, 0, 30) and not F.paint(f, c, 0, 0, 30)
    assert np.hypot(*xz(f).T).max() <= 30 - c.radius * .6 + 1e-3
    n = len(f.clumps)
    assert F.paint(f, c, 10, 0, 8, erase=True) and np.hypot(*(xz(f) - (10, 0)).T).min() > 8 and len(f.clumps) < n
    assert F.paint(f, c, 10, 0, 12) and not F.paint(f, c, 500, 0, 12, erase=True)
    g = F.Field("b", "wheat_plant")
    F.paint(g, c, 100, 0, 30, half=100)
    assert np.abs(xz(g)).max() < 100 - c.radius + 1e-3


def test_clumps_become_plants_in_the_same_place(crops):
    a, b = crops["wheat_clump_01"], crops["wheat_plant"]
    f, g = F.Field("a", a.name), F.Field("a", b.name)
    F.fill_polygon(f, a, SQUARE, 4)
    F.remake(g, b, f, a)
    assert np.abs(xz(g)).max() < 102 and .9 < g.area(b) / 4 < 1.03
    for spacing, rows, turn in ((2.5, True, 20), (0, False, 0), (1.2, True, 70), (0, False, 0)):    # changing it back and forth does not make it grow
        h = F.Field("a", b.name, spacing=spacing, rows=rows, turn=turn)
        F.remake(h, b, g, b)
        g = h
    assert np.abs(xz(g)).max() < 104 and .9 < g.area(b) / 4 < 1.03


def test_plants_survive_saving(fading, crops, tmp_path):
    lv = level.load(fading)
    (fading / "Fields.con").unlink(missing_ok=True)
    level.state_file(fading, F.STATE_FILE).unlink(missing_ok=True)
    f = F.Field("field_x_01", "corn_maize_plant", spacing=1.3, rows=True, turn=15)
    F.fill_polygon(f, crops[f.crop], SQUARE, 1, lv.half)
    F.paint(f, crops[f.crop], 0, 0, 20, erase=True)
    r = F.export(lv, [f], crops, level.Backup(tmp_path / "bk", fading))
    assert r["count"] == 1 and (fading / F.STATE_FILE).stat().st_size < 20 * len(f.clumps) / 10
    (g,) = F.load_state(lv, crops)
    assert (g.crop, g.spacing, g.rows, g.turn) == (f.crop, 1.3, True, 15) and g.clumps.keys() == f.clumps.keys()
    assert all(np.allclose(g.clumps[k], f.clumps[k]) for k in f.clumps)
    assert F.load_state(lv, {})[0].clumps.keys() == f.clumps.keys()                     # also when the mod has no such crop
    m, (px, py, pz) = F.build_mesh(lv, g, crops[g.crop])
    low = m.vertices.reshape(-1, 8, m.stride // 4)[:, :, :3]
    ground = lv.height_at(low[..., 0] + px, low[..., 2] + pz)
    assert np.abs((low[..., 1] + py - ground).min(1) + F.SINK).max() < .01              # every plant stands on the ground
    assert "runs" in json.loads((fading / F.STATE_FILE).read_text())[0]


def test_minimap_counts_plants_by_their_area(crops):
    c, f = crops["corn_maize_plant"], F.Field("a", "corn_maize_plant")
    F.fill_polygon(f, c, SQUARE, 0)
    from types import SimpleNamespace as N
    lv = N(world=512.0, half=256.0, layers=[], weights=np.zeros((8, 8, 6), np.uint8))
    a = mm.field_cover(lv, mm.Scene(fields=[xz(f)], field_areas=[f.step(c) ** 2]))
    n = a.shape[0]
    assert a[n // 2, n // 2] > .9 and a[4, 4] < .05 and .8 < (a > .5).sum() * 16 / 40000 < 1.2
