"""Drogi i detal: zgodność z plikami BF2Editora, zapis, cofanie."""
import re
import shutil

import numpy as np
import pytest
from conftest import MOD
from test_core import digest

from bf2map import edit, level, newlevel, roads

T5 = roads.Template("test_road", 5, .85, "Gravel", ("a", "b"), ((1, 1), (1, .5)), (0, 0))


@pytest.fixture(scope="module")
def templates():
    t = roads.load_templates(MOD / "objects")
    if not t:
        pytest.skip("brak plików Project Reality")
    return t


@pytest.fixture()
def lv(tmp_path):
    a = level.blank(tmp_path / "test_map", 257, 2, 20, 100)
    y, x = np.mgrid[0:257, 0:257]
    a.height[:] = 20 + 8 * np.sin(x / 9) + 6 * np.cos(y / 7)
    return a


@pytest.fixture()
def fading_roads(fading):
    shutil.copytree(MOD / "levels" / "operation_fading_reach" / "Roads", fading / "Roads")
    return fading


def area(m):
    q = m.verts[m.index][..., [0, 2]].astype(float)
    a, b = q[:, 1] - q[:, 0], q[:, 2] - q[:, 0]
    return a[:, 1] * b[:, 0] - a[:, 0] * b[:, 1]


def test_mesh_lies_on_terrain(lv):
    r = roads.new_road("a", "test_road", [(-200, -150), (-40, 60), (90, -30), (210, 190)])
    m = roads.compile_mesh(lv, r, T5)
    b = roads.parse_mesh(m.dump())
    W = b.verts[:, :3] + b.pos
    assert np.abs(W[:, 1] - roads.surface(lv, W[:, 0], W[:, 2])).max() < 2e-3
    q = W[b.index]                       # środek każdego trójkąta też leży na terenie, czyli siatka nie ścina wzgórz
    c = q.mean(1)
    assert np.abs(c[:, 1] - roads.surface(lv, c[:, 0], c[:, 2])).max() < 5e-3
    assert (area(b) > 0).all()
    length = roads.curve(r.ctrl)[1][-1]
    assert abs(area(b).sum() / 2 / (length * 5) - 1) < 0.01
    assert b.clusters[:, 1].sum() == b.index.size and (b.verts[:, 7] <= 1).all() and b.verts[:, 7].min() == 0
    e = np.sort(np.concatenate([b.index[:, [0, 1]], b.index[:, [1, 2]], b.index[:, [2, 0]]]), 1)
    n = np.unique(e, axis=0, return_counts=True)[1]
    assert n.max() == 2 and (n == 1).sum() < 0.35 * len(n)      # brak pęknięć: wewnętrzne krawędzie są wspólne


def test_road_clipped_at_map_edge(lv):
    r = roads.new_road("a", "test_road", [(200, 0), (300, 10)])
    m = roads.compile_mesh(lv, r, T5)
    assert (m.verts[:, 0] + m.pos[0]).max() <= lv.half + 1e-3
    assert roads.compile_mesh(lv, roads.new_road("b", "test_road", [(300, 0), (400, 10)]), T5) is None


def test_matches_bf2editor(fading_roads, templates):
    """Nasze siatki mają tę samą szerokość, orientację tekstury i wysokość co zrobione przez BF2Editor."""
    lv, n, ratio, du, dy = level.load(fading_roads), 0, [], [], []
    for r in roads.load_state(lv)[:60]:
        o = roads.parse_mesh((fading_roads / "Roads" / f"{r.name}_compiled.mesh").read_bytes())
        if len(o.verts) > 3000:
            continue
        m = roads.compile_mesh(lv, r, templates[r.template.lower()])
        ratio.append(area(m).sum() / np.abs(area(o)).sum())
        O, W = o.verts[:, :3] + o.pos, m.verts[:, :3] + m.pos
        D = np.hypot(O[:, None, 0] - W[None, :, 0], O[:, None, 2] - W[None, :, 2])
        j = D.argmin(1)
        ok = D[np.arange(len(O)), j] < 0.03
        if ok.sum() > 10:
            du.append(np.median(np.abs(o.verts[ok, 3] - m.verts[j[ok], 3])))
            dy.append(np.median(np.abs(O[ok, 1] - W[j[ok], 1])))
        n += 1
    assert n > 30 and abs(np.median(ratio) - 1) < 0.02
    assert np.median(du) < 0.02 and np.median(dy) < 0.005


def test_export_changes_only_edited(fading_roads, templates, tmp_path):
    lv = level.load(fading_roads)
    R, before = roads.load_state(lv), digest(fading_roads)
    disk = {r.name: r.copy() for r in R}
    n = len(R)                                          # mapa jest w budowie, więc dróg przybywa
    assert n >= 100 and not any(r.changed for r in R)
    a, gone = R[4], R[7]
    p = a.pts
    R[4] = a.with_pts(p[:1] + ((p[1][0] + 3, p[1][1]),) + p[2:])
    R.remove(gone)
    R.append(roads.new_road("droga_testowa", "dirt_road_dry", [(0, 0), (60, 20), (120, 0)], prio=2, fade=(0, 5)))
    roads.relink(R, disk)
    bk = level.Backup(tmp_path / "bk", fading_roads)
    res = roads.export(lv, R, templates, bk, set(), set(disk))
    assert res["count"] == 2 and not res["skipped"]
    after = digest(fading_roads)
    diff = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    assert {k.replace("\\", "/") for k in diff} == {
        "CompiledRoads.con", "Editor/Roads.con", "Editor/Splines.con", f"Roads/{a.name}_compiled.mesh",
        f"Roads/{gone.name}_compiled.mesh", "Roads/droga_testowa_compiled.mesh"}
    B = {r.name: r for r in roads.load_state(lv)}
    assert set(B) == {r.name for r in R}
    assert np.allclose(B[a.name].ctrl, R[4].ctrl, atol=2e-3) and B["droga_testowa"].prio == 2
    assert B["droga_testowa"].fade == (0, 5) and B["droga_testowa"].spline not in {r.spline for r in disk.values()}
    c = (fading_roads / "CompiledRoads.con").read_text()
    assert c.lower().count("object.create") == n and gone.name + "_compiled" not in c
    for k in ("CompiledRoads.con", "Editor\\Roads.con"):
        assert re.sub(r"\r\n", "", (fading_roads / k).read_bytes().decode()).count("\n") == 0
    assert not roads.export(lv, R, templates, bk, set(), {r.name for r in R})["count"]


def test_terrain_edit_redrapes_only_touched(fading_roads, templates):
    lv = level.load(fading_roads)
    R, h = roads.load_state(lv), lv.height.copy()
    assert roads.touched(lv, R, h, templates) == set()
    r = R[0]
    edit.sculpt(edit.Stroke(lv), "raise", *r.pts[3], 10, 5, .5, dt=1)
    t = roads.touched(lv, R, h, templates)
    assert r.name in t and len(t) < 10


def test_conform_makes_level_cross_section(lv):
    lv.height += np.random.default_rng(5).normal(0, 0.4, lv.height.shape).astype(np.float32)
    r = roads.new_road("a", "test_road", [(-150, -100), (0, 40), (160, 90)])
    ends = [float(lv.height_at(*p)) for p in (r.pts[0], r.pts[-1])]
    before, h, st = lv.height.copy(), edit.History(), edit.Stroke(lv)
    bumps = lambda: np.abs(np.diff(lv.height_at(*roads.curve(r.ctrl, 2)[0].T), 2)).max()
    rough = bumps()
    roads.conform(st, r, T5, 4, 12)
    L, Rr, s, _ = roads.ribbon(r, T5)
    mid = (s > 5) & (s < s[-1] - 5)
    assert np.abs(lv.height_at(*L.T) - lv.height_at(*Rr.T))[mid].max() < 0.35
    assert bumps() < rough * 0.2
    assert np.abs(np.subtract(ends, [float(lv.height_at(*p)) for p in (r.pts[0], r.pts[-1])])).max() < 0.6
    far = np.ones_like(before, bool)
    P = roads.curve(r.ctrl, 1)[0]
    g = np.rint((P + lv.half) / 2).astype(int)
    for a, b in g:
        far[max(b - 7, 0):b + 8, max(a - 7, 0):a + 8] = False
    assert (lv.height == before)[far].all() and (lv.height != before).any()
    h.push(st)
    h.undo().apply(True)
    assert (lv.height == before).all()


def test_paint_under(lv):
    r, st = roads.new_road("a", "test_road", [(-100, 0), (100, 0)]), edit.Stroke(lv)
    w = lv.weights.copy()
    assert roads.paint_under(st, r, T5, 3, np.full((8, 8, 3), 90, np.uint8))
    n = lv.color.shape[0]
    assert lv.weights[n // 2, n // 2, 3] == 255 and (lv.weights[n // 2 + 20] == w[n // 2 + 20]).all()
    assert (lv.weights.sum(-1, dtype=int) == 255).all()


def test_nearest_and_snap():
    a = roads.new_road("a", "x", [(0, 0), (50, 0), (100, 0)])
    d, p, seg = roads.nearest(a, 70, 4)
    assert abs(d - 4) < 0.1 and abs(p[0] - 70) < 0.1 and seg == 1 and roads.nearest(a, 10, 0)[2] == 0
    assert roads.snap([a], 101, 3) == (100, 0) and roads.snap([a], 30, 40) == (30, 40)
    x, z = roads.snap([a], 30, 4)
    assert abs(z) < 0.1 and abs(x - 30) < 0.1


def test_new_map_with_road(lv, templates, tmp_path):
    newlevel.write_skeleton(lv)
    bk = level.save(lv, tmp_path / "bk")
    R = [roads.new_road("droga_1", "dirt_road_dry", [(0, 0), (60, 20)])]
    assert roads.export(lv, R, templates, bk)["count"] == 1
    assert [r.pts for r in roads.load_state(level.load(lv.path))] == [((0, 0), (60, 20))]
    c = (lv.path / "CompiledRoads.con").read_text()
    assert "loadMesh Levels\\test_map\\Roads\\droga_1_compiled.mesh" in c


def test_layer_change_saved(fading, tmp_path):
    lv = level.load(fading)
    assert (lv.layers[0].top_tiling, lv.layers[0].plane_map, lv.layers[0].side_tiling) == (32, 1, (32, 16))
    old = (fading / "Editor" / "GroundProperties.con").read_bytes().split(b"\r\n")
    mud = lv.layers[2].material_id
    lv.set_layer(2, "Detail_Mud01", "Sand", 48)
    level.save(lv, tmp_path / "bk")
    new = (fading / "Editor" / "GroundProperties.con").read_bytes().split(b"\r\n")
    assert len(old) == len(new) and sum(a != b for a, b in zip(old, new)) == 3
    b = level.load(fading)
    assert (b.layers[2].detail_name, b.layers[2].material, b.layers[2].top_tiling) == ("Detail_Mud01", "Sand", 48)
    assert b.layers[1] == lv.layers[1] and mud == 8 and (b.mat == 2).any()


def test_slope_mask_paints_only_slopes(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2, 20, 200)
    x = np.arange(257) * 2.0
    lv.height[:] = 20 + np.clip(x - 200, 0, 60)             # płasko, zbocze 45°, płasko
    st = edit.Stroke(lv)
    pct = edit.paint_everywhere(st, edit.terrain_mask(lv, (30, 90)), layer=0)
    c = lambda m: lv.weights[500, int(m / lv.px), 0]
    assert c(230) == 255 and c(100) == 0 and c(350) == 0 and 8 <= pct <= 15
    edit.paint_everywhere(st, edit.terrain_mask(lv, None, (70, 200)), layer=3)
    assert lv.weights[500, int(350 / lv.px), 3] == 255 and lv.weights[500, int(230 / lv.px), 3] == 0


def test_mirrored_texture_folds_at_the_axis(lv, tmp_path):
    """Jak w siatkach z PR: u = 0 na brzegach i 1 na osi, a wierzchołki leżą na samej osi."""
    t = roads.Template("lustro", 8, .85, "Tarmac", ("a", "b"), ((1, 1), (1, .5)), (1, 0))
    r = roads.new_road("a", "lustro", [(-200, -150), (-40, 60), (90, -30), (210, 190)])
    m = roads.compile_mesh(lv, r, t)
    P, s = roads.curve(r.ctrl, .05)
    d = np.array([np.hypot(*(P - q).T).min() for q in m.verts[:, [0, 2]] + m.pos[[0, 2]]])
    assert np.abs(m.verts[:, 3] - (1 - d / 4)).max() < 0.03 and m.verts[:, 3].max() <= 1 + 1e-6
    u = m.verts[m.index][..., 3]
    f = m.verts[m.index][..., 5]                            # druga warstwa bez odbicia: 0..1 w poprzek
    assert ((f <= .5 + 1e-4).all(1) | (f >= .5 - 1e-4).all(1)).all() and u.min() >= -1e-6
    v = roads.preview(r, t)
    assert v[:, 2].max() == pytest.approx(1) and v[:, 2].min() == pytest.approx(0, abs=1e-6)
    # siatka ze starszej wersji edytora jest rozpoznawana, a nowa nie
    (lv.path / "Roads").mkdir(parents=True, exist_ok=True)
    f = lv.path / "Roads" / "a_compiled.mesh"
    f.write_bytes(m.dump())
    assert roads.smeared(lv, [r], {"lustro": t}) == set()
    old = m.verts.copy()
    old[:, 3] = old[:, 5] * 2
    f.write_bytes(roads.Mesh(m.pos, old, m.index, m.clusters).dump())
    assert roads.smeared(lv, [r], {"lustro": t}) == {"a"}


def test_points_with_heights(tmp_path):
    """Heights set by hand: the terrain waits, then it meets every point, evenly between them."""
    lv = level.blank(tmp_path / "test_map", 257, 2)
    X, Z = np.meshgrid(np.arange(257) * 2 - 256.0, np.arange(257) * 2 - 256.0)
    lv.height[:] = 40 + 3 * np.sin(X / 25) + 2 * np.cos(Z / 30)
    h0 = lv.height.copy()
    r = roads.new_road("road_1", T5.name, [(-150, 0), (-50, 30), (50, -10), (150, 20)])
    assert not r.raised and roads.preview(r, T5, lv).shape[1] == 7
    r = r.with_high(1, 48.0).with_high(2, 45.0)
    assert r.raised and r.high == (None, 48.0, 45.0, None) and (lv.height == h0).all()
    P, s, at = roads._curve(r.ctrl, 1.0)
    assert np.allclose(P[at], r.pts, atol=.02)
    y = roads.grade(lv, r, P, s, at, 12)
    assert np.allclose(y[at[1:3]], (48, 45)) and np.allclose(y[at[[0, 3]]], roads.profile(lv, P, s, 12)[at[[0, 3]]])
    assert (np.diff(y[at[1]:at[2] + 1]) < 1e-9).all() and np.abs(np.diff(y)).max() < .6      # straight down, no steps
    V = roads.preview(r, T5, lv)
    assert V.shape[1] == 8 and abs(V[:, 7].max() - y.max()) < .1
    st = edit.Stroke(lv)
    roads.conform(st, r, T5, 4, 12)
    assert abs(lv.height_at(-50, 30) - 48) < .25 and abs(lv.height_at(50, -10) - 45) < .25
    assert (lv.height[:60] == h0[:60]).all()
    # points added and removed keep the heights of the others
    q = r.with_pts(r.pts[:2] + ((0, 5),) + r.pts[2:], r.high[:2] + (None,) + r.high[2:])
    assert q.high == (None, 48.0, None, 45.0, None) and r.with_pts([(p[0] + 1, p[1]) for p in r.pts]).high == r.high
    assert r.with_high(1, None).with_high(2, None).high == ()


def test_heights_are_saved(tmp_path):
    lv = level.blank(tmp_path / "test_map", 257, 2)
    lv.height[:] = 40
    level.save(lv, tmp_path / "bk0")
    r = roads.new_road("road_1", T5.name, [(-50, 0), (0, 10), (50, 0)]).with_high(1, 44.5)
    bk = level.Backup(tmp_path / "bk", lv.path)
    roads.export(lv, [r], {T5.name.lower(): T5}, bk)
    (b,) = roads.load_state(lv)
    assert b.high == (None, 44.5, None) and not b.changed and "/44.5/" in (lv.path / roads.SPLINES).read_text("latin-1")
    b = roads.replace(b, high=())
    assert b.changed
    roads.export(lv, [b], {T5.name.lower(): T5}, bk)
    assert roads.load_state(lv)[0].high == ()


def test_points_can_be_taken_away():
    """Points along a straight piece and a gentle bend go, the shape stays, and those with a height of their own stay too."""
    t = np.linspace(0, 1, 60)
    P = [(float(x), float(z)) for x, z in zip(400 * t, 60 * np.sin(t * 5) * t)]
    r = roads.new_road("a", "dirtroad", P).with_high(30, 25.0)
    q = roads.thin(r, .4)
    old, new = roads.curve(r.ctrl, .25)[0], roads.curve(q.ctrl, .25)[0]
    far = np.hypot(new[:, None, 0] - old[None, :, 0], new[:, None, 1] - old[None, :, 1]).min(1).max()
    assert 5 < len(q.pts) < 25 and far < .5 and q.pts[0] == r.pts[0] and q.pts[-1] == r.pts[-1]
    assert [h for h in q.high if h is not None] == [25.0] and q.pts[q.high.index(25.0)] == r.pts[30]
    corner = roads.new_road("b", "dirtroad", [(0, 0), (50, 0), (50, 50)])
    assert roads.thin(corner).pts == corner.pts and roads.without(corner, 1).pts == ((0, 0), (50, 50))
    two = roads.without(corner, 1)
    assert roads.without(two, 0) is two and roads.thin(two) == two
