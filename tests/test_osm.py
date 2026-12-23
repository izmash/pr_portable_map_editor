"""Drogi z OpenStreetMap na sztucznych danych, bez sieci."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import edit, geo, level, osm, roads

FR = geo.Frame(49.5, 20.0)
KEYS = {k.key: k.template for k in osm.KINDS}


@pytest.fixture(scope="module")
def templates():
    t = roads.load_templates(MOD / "objects")
    if not t:
        pytest.skip("brak plików Project Reality")
    return t


def way(pts, **tags):
    lon, lat = FR.lonlat(np.array([p[0] for p in pts], float), np.array([p[1] for p in pts], float))
    return {"tags": tags, "geometry": [{"lat": round(float(a), 7), "lon": round(float(o), 7)} for a, o in zip(lat, lon)]}


def test_classify():
    c = osm.classify
    assert c({"highway": "primary"}) == "main" and c({"highway": "secondary_link"}) == "main"
    assert c({"highway": "residential", "surface": "sett"}) == "cobble" and c({"highway": "track"}) == "dirt"
    assert c({"highway": "track", "tracktype": "grade2"}) == "gravel" and c({"highway": "footway"}) == "path"
    assert c({"highway": "unclassified", "surface": "ground"}) == "dirt" and c({"highway": "service"}) == "street"
    assert c({"highway": "service", "service": "driveway"}) == "drive"
    assert c({"highway": "construction"}) is None and c({"highway": "primary", "tunnel": "yes"}) is None
    assert c({"highway": "steps"}) is None and c({"highway": "pedestrian", "area": "yes"}) is None


def test_join_clip_and_bridge():
    W = [way([(-900, 0), (0, 0)], highway="primary"), way([(0, 0), (900, 5)], highway="primary", name="x"),
         way([(0, 0), (0, 300)], highway="residential"),
         way([(100, 100), (160, 100)], highway="residential", bridge="yes"),
         way([(200, 100), (208, 100)], highway="residential", bridge="yes"),
         way([(600, 0), (700, 0)], highway="primary")]
    n = osm.build(W, FR, 512)
    main = [l for l in n.lines if l.kind == "main"]
    assert len(main) == 1 and abs(main[0].length - 1024) < 1          # dwa odcinki złączone i przycięte do mapy
    assert not main[0].open_start and not main[0].open_end
    assert np.abs(main[0].pts).max() <= 512 + 1e-6
    street = sorted((l for l in n.lines if l.kind == "street"), key=lambda l: l.length)
    assert [round(l.length) for l in street] == [8, 300] and street[1].open_start
    assert len(n.bridges) == 1 and np.allclose(n.bridges[0], (130, 100), atol=0.1)


def test_fork_keeps_straight_road():
    W = [way([(-200, 0), (0, 0)], highway="tertiary"), way([(0, 0), (200, 10)], highway="tertiary"),
         way([(0, 0), (10, 200)], highway="tertiary")]
    L = sorted(osm.build(W, FR, 512).lines, key=lambda l: -l.length)
    assert [round(l.length) for l in L] == [400, 200]


def test_long_road_split_seamless(templates):
    x = np.linspace(-2000, 2000, 80)
    n = osm.build([way(list(zip(x, 200 * np.sin(x / 500))), highway="track")], FR, 2048)
    assert len(n.lines) == 3 and max(l.length for l in n.lines) <= 1500
    R = osm.to_roads(n, KEYS, templates)
    ends = [p for r in R for p in (r.pts[0], r.pts[-1])]
    assert sum(np.hypot(a[0] - b[0], a[1] - b[1]) < 0.01 for i, a in enumerate(ends) for b in ends[:i]) == 2
    assert sorted(f for r in R for f in r.fade) == [0, 0, 0, 0, 3, 3]


def test_roundabout_is_closed_loop(templates):
    a = np.linspace(0, 2 * np.pi, 17)
    P = np.column_stack([15 * np.cos(a), 15 * np.sin(a)])
    P[-1] = P[0]
    R = osm.to_roads(osm.build([way(P, highway="primary", junction="roundabout")], FR, 512), KEYS, templates)
    C, s = roads.curve(R[0].ctrl, 0.5)
    r = np.hypot(*C.T)
    assert R[0].fade == (0, 0) and np.allclose(C[0], C[-1], atol=0.01) and 14 < r.min() and r.max() < 15.6
    d = np.gradient(C, s, axis=0)
    assert d[0] @ d[-1] > 0.95                                         # bez załamania na szwie


def test_curve_follows_osm(templates):
    P = np.array([(-300, 0), (-100, 0), (-100, 150), (50, 180), (60, 100), (300, 90)], float)
    r = osm.to_roads(osm.build([way(P, highway="residential")], FR, 512), KEYS, templates)[0]
    C = roads.curve(r.ctrl, 1)[0]
    a, d = P[:-1], np.diff(P, axis=0)
    q = C[:, None] - a[None]
    t = np.clip((q * d).sum(-1) / (d * d).sum(-1), 0, 1)
    assert np.hypot(*(q - t[..., None] * d).transpose(2, 0, 1)).min(1).max() < 2.5     # tylko zaokrąglone narożniki
    assert not roads.tight_turn(r, templates[r.template.lower()]) and len(r.pts) < 50


def test_crossing_is_level_and_undoable(tmp_path, templates):
    lv = level.blank(tmp_path / "m", 257, 2, 30, 100)
    y, x = np.mgrid[0:257, 0:257]
    lv.height[:] = 30 + 6 * np.sin(x / 8) * np.cos(y / 9)
    h, w, c = lv.height.copy(), lv.weights.copy(), lv.color.copy()
    W = [way([(-250, 10), (250, 0)], highway="primary"), way([(0, -250), (12, 250)], highway="track")]
    R = osm.to_roads(osm.build(W, FR, lv.half), KEYS, templates)
    assert [r.template for r in R] == ["paved1lane", "dirtroad"] and R[0].prio > R[1].prio
    hist, st = edit.History(), edit.Stroke(lv)
    osm.shape(st, R, templates, layers={"dirtroad": 2, "paved1lane": 3})
    L, Rr, s, _ = roads.ribbon(R[0], templates["paved1lane"])
    mid = (s > 5) & (s < s[-1] - 5)
    assert np.abs(lv.height_at(*L.T) - lv.height_at(*Rr.T))[mid].max() < 0.25     # polna droga nie psuje głównej
    P, s = roads.curve(R[1].ctrl, 1)
    assert np.abs(np.diff(lv.height_at(*P.T))).max() < 0.75                      # i nie ma progu na skrzyżowaniu
    assert (lv.color == c).all() and (lv.weights != w).any()
    hist.push(st)
    hist.undo().apply(True)
    assert (lv.height == h).all() and (lv.weights == w).all()


def test_negative_prio_and_geo_roundtrip(tmp_path, templates):
    from bf2map import newlevel
    lv = level.blank(tmp_path / "test_map", 257, 2)
    lv.geo = 49.5, 20.25
    lv.dirty.add("geo")
    newlevel.write_skeleton(lv)
    bk = level.save(lv, tmp_path / "bk")
    R = [roads.new_road("a", "dirtroad", [(0, 0), (50, 9)], prio=-3)]
    roads.export(lv, R, templates, bk)
    b = level.load(lv.path)
    assert b.geo == (49.5, 20.25) and not b.modified and roads.load_state(b)[0].prio == -3
    assert roads.parse_mesh((lv.path / "Roads" / "a_compiled.mesh").read_bytes()).prio == -3


def test_surface_kind(templates):
    k = lambda n: roads.surface_kind(templates[n])[0]
    assert (k("dirtroad"), k("paved1lane"), k("gravel_road_xpack"), k("stoneroad_qinling")) == (
        "dirt", "tarmac", "gravel", "rock")
    assert k("dirt_path_xpack") == "dirt" and k("tarmac_dirty_xp2") == "tarmac" and k("stoneroad_light_xp2") == "gravel"
