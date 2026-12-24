"""Overgrowth i undergrowth: pliki, malowanie, podgląd."""
import re

import numpy as np
import pytest
from conftest import MOD

from bf2map import edit, growth as G, level, newlevel, roads

LEVELS = MOD / "levels"


def test_every_pr_map_roundtrips():
    if not LEVELS.exists():
        pytest.skip("brak plików Project Reality")
    n = 0
    for d in LEVELS.iterdir():
        for kind in G.FILES:
            f = d / G.FILES[kind][0]
            if f.exists():
                t = f.read_bytes().decode("latin-1")
                g = G.parse(kind, t)
                words = lambda s: [w for l in s.splitlines() if (w := l.lower().split())]
                a, b = words(t), words(G.dump(kind, g))
                assert sorted(map(tuple, a)) == sorted(map(tuple, b)), (d.name, kind)
                assert G.parse(kind, G.dump(kind, g)).mats == g.mats
                n += len(g.mats)
    assert n > 600


@pytest.fixture
def lv(tmp_path):
    lv = level.blank(tmp_path / "test_map", 257, 2)
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "bk")
    G.load(lv)
    return lv


def test_paint_block_undo(lv):
    st = edit.Stroke(lv)
    block = np.zeros((257, 257), bool)
    block[:, 128] = True
    G.paint(st, "over", 0, 0, 20, 3, 1.0, None, block)
    assert lv.over[128, 120] == 3 and lv.over[128, 128] == 0 and lv.over[128, 139] == 0
    a = lv.over.copy()
    G.paint(st, "over", 0, 0, 20, 3, 1.0, None, block)
    assert (lv.over == a).all()
    G.paint(st, "over", 0, 0, 6, 0)
    assert lv.over[128, 127] == 0
    h = edit.History()
    h.push(st)
    h.undo().apply(True)
    assert not lv.over.any() and "over" in lv.dirty
    soft = edit.Stroke(lv)
    G.paint(soft, "under", 0, 0, 60, 1, 0.0)
    r = np.hypot(*(np.mgrid[0:257, 0:257] - 128)) * 2
    inside, edge = (lv.under[r < 15] == 1).mean(), (lv.under[(r > 40) & (r < 60)] == 1).mean()
    assert inside > 0.9 and 0 < edge < 0.5                       # rozproszony brzeg


def test_fill_by_detail_and_roads(lv):
    lv.weights[:, :512] = [0, 0, 255, 0, 0, 0]
    st = edit.Stroke(lv)
    t = {"d": roads.Template("d", 6, .85, "Default", ("a", "a"), ((1, 1), (1, 1)), (0, 0))}
    r = [roads.new_road("x", "d", [(-200, 0), (200, 0)])]
    block = G.road_block(lv, lv.under, r, t, 1.0)
    G.fill(st, "under", 4, G.layer_mask(lv, 2), block)
    assert (lv.under[60:120, 2:120] == 4).all() and not lv.under[:, 135:].any() and not lv.under[127:130, 60:120].any()
    lv.under[:] = 4
    assert G.clear(st, "under", block) > 100 and lv.under[128, 100] == 0 and lv.under[140, 100] == 4


def test_clear_line(lv):
    lv.over[:], lv.under[:] = 2, 3
    st = edit.Stroke(lv)
    assert set(G.clear_line(st, [(-100, 0), (0, 0), (0, 100)], 5)) == {"over", "under"}
    assert not lv.over[126:131, 80:128].any() and lv.over[132, 100] == 2 and not lv.under[128:178, 128].any()
    h = edit.History()
    h.push(st)
    h.undo().apply(True)
    assert (lv.over == 2).all() and (lv.under == 3).all()


def test_save_and_reload(lv, tmp_path):
    assert lv.even                                                # a new map starts with even density
    g = G.load(lv)
    src = G.Mat("las", 9, [("s", {"geometry": "fir_tall", "density": "4", "normalScale": "0", "rotationScale": "0",
                                  "minRadiusToSame": "0.2", "minRadiusToOthers": "0.2"})])
    a, b = G.add(g["over"], src), G.add(g["over"], src)
    assert (a.id, b.id, a.name, b.name) == (1, 2, "las", "las_2")
    G.paint(edit.Stroke(lv), "over", 0, 50, 20, 2)
    lv.dirty.add("over_def")
    bk = level.save(lv, tmp_path / "bk")
    assert "over" in lv.dirty and G.save(lv, g, bk) == ["Overgrowth"] and not lv.dirty
    new = level.load(lv.path)
    h = G.load(new)
    assert h["over"].mats == g["over"].mats and (new.over == lv.over).all() and new.over[128 + 25, 128] == 2
    assert (lv.path / "Overgrowth/Overgrowth.raw").stat().st_size == 257 ** 2


def test_bark_comes_from_the_second_texture():
    d = MOD / "objects"
    if not (d / "vegitation").exists():
        pytest.skip("brak moda PR")
    m = G.Meshes(d)
    parts = m.get("me_palmtree01", True)
    bark = next(i for _, i in parts if (i[..., 3] == 255).all())
    assert 20 < bark[..., :3].mean() < 110                  # sama barwa z mecolor.dds jest prawie biała


def test_trees_stand_where_the_game_puts_them():
    """Punkt zaczepienia modelu w podglądzie leży na ziemi tak samo jak w plikach skompilowanych przez BF2Editor."""
    d = MOD / "levels" / "belyaevo"
    if not (d / "Overgrowth/OvergrowthCollision.con").exists():
        pytest.skip("brak plików Project Reality")
    lv, m, gap = level.load(d), G.Meshes(MOD / "objects"), {}
    rx = r"(?i)Object\.create\s+(\S+)\s+Object\.absoluteTransformation\s+\[[^\]]+\]\[([^\]]+)\]\[[^\]]+\]\[([^\]]+)\]"
    for n, up, p in re.findall(rx, (d / "Overgrowth/OvergrowthCollision.con").read_text("latin-1"))[:3000]:
        x, y, z = map(float, p.split("/")[:3])
        if float(up.split("/")[1]) > 0.999 and max(abs(x), abs(z)) < lv.half - 5:
            gap.setdefault(n.lower(), []).append(y - float(lv.height_at(x, z)))
    gap = {n: np.median(v) for n, v in gap.items() if len(v) > 20}
    assert {"fir_tall", "fir_medium"} <= set(gap)
    for n, v in gap.items():
        assert abs(v + m.anchor(n)[1]) < 0.05, n
    y = np.concatenate([v[:, 1] for v, _ in m.get("fir_tall")])
    assert 25 < y.max() < 28 and -11 < y.min() < -9         # model 37 m, z czego 10 m korzeni pod ziemią


class Plants:
    """Stand-in for growth.Meshes: trees with a crown of 3 m and a small far model."""
    def __init__(self):
        self._lod_size = {k: (20, 10, 30, 15) for k in ("oak", "fir")}

    radius = staticmethod(lambda geo: 3.0)
    anchor = staticmethod(lambda geo: np.zeros(3))


def test_small_woods_are_not_empty(lv, tmp_path):
    from bf2map.overgrowth_compile import Forest
    d = {"density": "8", "normalScale": "0", "rotationScale": "0", "minRadiusToSame": "0.2", "minRadiusToOthers": "0.2"}
    wood = G.Mat("wood", 4, [("a", {"geometry": "oak", **d}), ("b", {"geometry": "fir", **d})])
    g = G.Growth([wood], "Overgrowth.viewDistance 850\n")
    n = 1025
    lv.over = np.zeros((n, n), np.uint8)
    lv.over[40:70, 40:70] = 4                                     # 60 x 60 m
    lv.over[600:604, 100:300] = 4                                 # a belt 8 m wide
    lv.over[800:1000, 700:900] = 4                                # a big one, good as it is
    spots = {"small": (60 * 60, (-950, -880, -950, -880)), "belt": (400 * 8, (-830, -420, 170, 190)), "big": (400 * 400, (370, 790, 570, 990))}

    def per_ha(fill):
        T = [t for *_, q in Forest().patches(lv.over, 2.0, g, Plants(), fill) for t in q]
        P = np.array([(t[1], t[2]) for t in T])
        inside = lambda b: ((P[:, 0] > b[0]) & (P[:, 0] < b[1]) & (P[:, 1] > b[2]) & (P[:, 1] < b[3])).sum()
        assert sum(inside(b) for _, b in spots.values()) == len(P)    # nothing outside the painted ground
        return {k: inside(b) / a * 1000 for k, (a, b) in spots.items()}
    old, new = per_ha(False), per_ha(True)
    assert old["small"] < 8 and old["belt"] < 5
    assert 12 < new["small"] < 21 and 12 < new["belt"] < 21 and abs(new["big"] - old["big"]) < 1.5

    # the file has a filling set, the editor does not show it
    G_ = {"over": g, "under": G.Growth([], "")}
    painted, lv.even = lv.over.copy(), True
    lv.dirty = {"over", "over_def"}
    G.save(lv, G_, level.Backup(tmp_path / "bk", lv.path), meshes=Plants())
    text = (lv.path / "Overgrowth" / "Overgrowth.con").read_text("latin-1")
    assert "addMaterial wood_fill 15" in text and 15 in np.fromfile(lv.path / "Overgrowth" / "Overgrowth.raw", np.uint8)
    lv.over = None
    back = G.load(lv)["over"]
    assert [m.name for m in back.mats] == ["wood"] and (lv.over == painted).all() and lv.even
    lv.over[:] = 0                                                # nothing painted, so the copy goes away
    lv.dirty = {"over"}
    G.save(lv, {"over": back, "under": G_["under"]}, level.Backup(tmp_path / "bk", lv.path), meshes=Plants())
    assert "_fill" not in (lv.path / "Overgrowth" / "Overgrowth.con").read_text("latin-1")
