"""Skrzyżowania: wykrywanie, kształt, siatki, teren i pliki."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import edit, junctions as J, level, newlevel, roads

N = roads.new_road


@pytest.fixture(scope="module")
def templates():
    t = roads.load_templates(MOD / "objects")
    if not t:
        pytest.skip("brak plików Project Reality")
    return t


def looks(name):
    return J.Look((0.2, 0.4), 0.5, 1.0)


def area(o):
    return (np.dot(o[:, 0], np.roll(o[:, 1], -1)) - np.dot(o[:, 1], np.roll(o[:, 0], -1))) / 2


CASES = {
    "T": [N("a", "paved1lane", [(-40, 0), (40, 0)], prio=6), N("b", "RR_Suburbs_XP2", [(0, 0), (3, -40)], prio=4)],
    "X": [N("a", "paved1lane", [(-40, 0), (40, 0)]), N("b", "paved1lane", [(-10, -40), (10, 40)])],
    "Y": [N("a", "RR_Suburbs_XP2", [(-40, 0), (0, 0)]), N("b", "RR_Suburbs_XP2", [(0, 0), (15, 5), (40, 20)]),
          N("c", "RR_Suburbs_XP2", [(0, 0), (15, -7), (40, -25)])],
    "polne": [N("a", "dirtroad", [(-40, 0), (40, 4)]), N("b", "dirtroad", [(0, 2), (0, 40)])],
}


@pytest.mark.parametrize("name", CASES)
def test_shape_and_mesh(tmp_path, templates, name):
    R = CASES[name]
    js, bad = J.find(R, templates)
    assert len(js) == 1 and bad == 0 and np.hypot(js[0].x, js[0].z) < 3
    sh, gone = J.shapes(js, R, templates, looks)
    s = sh[js[0]]
    assert not gone and s.prio > max(r.prio for r in R) and area(s.outline) > 0
    lv = level.blank(tmp_path / "m", 257, 2)
    y, x = np.mgrid[0:257, 0:257]
    lv.height[:] = 30 + 3 * np.sin(x / 9) * np.cos(y / 7)
    m = J.compile_mesh(lv, s, (0.2, 0.4))
    m = roads.parse_mesh(m.dump())
    w = m.verts[:, :3] + m.pos
    assert np.abs(w[:, 1] - roads.surface(lv, w[:, 0], w[:, 2])).max() < 0.01        # leży na terenie
    p = m.verts[m.index][..., [0, 2]]
    a = ((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 1, 1] - p[:, 0, 1]) * (p[:, 2, 0] - p[:, 0, 0])) / 2
    big = np.abs(a) > 1e-3
    a = a[big]
    full = (m.verts[m.index][..., 7].min(1) > 0.99)[big]
    assert np.sign(a).min() == np.sign(a).max()                                      # wszystko zwrócone w górę
    assert abs(np.abs(a[full]).sum() / area(s.outline) - 1) < 0.02                   # bez dziur i nakładek
    ref = roads.compile_mesh(lv, R[0], templates[R[0].template.lower()])
    q = ref.verts[ref.index][..., [0, 2]]
    b = (q[:, 1, 0] - q[:, 0, 0]) * (q[:, 2, 1] - q[:, 0, 1]) - (q[:, 1, 1] - q[:, 0, 1]) * (q[:, 2, 0] - q[:, 0, 0])
    assert np.sign(b[0]) == np.sign(a[0])                                            # tak samo jak drogi z gry
    assert m.verts[:, 3].min() > -0.3 and m.verts[:, 3].max() <= 0.41                # tylko brzeg i czysty pasek


def test_dirt_road_just_meets_tarmac(templates):
    R = [N("a", "paved1lane", [(-40, 0), (40, 0)]), N("b", "dirtroad", [(0, 0), (0, 40)])]
    assert J.find(R, templates) == ([], 0)


def test_only_new_road_and_no_duplicates(templates):
    R = CASES["X"] + [N("c", "paved1lane", [(-40, 100), (40, 100)]), N("d", "paved1lane", [(0, 60), (0, 140)])]
    js, _ = J.find(R, templates)
    assert len(js) == 2 and J.find(R, templates, have=js)[0] == []
    assert [round(j.z) for j in J.find(R, templates, only="d")[0]] == [100]


def test_too_tight_is_reported(templates):
    R = [N("a", "paved1lane", [(-60, 0), (60, 0)])] + [N(f"r{i}", "paved1lane", [(x, 0), (x, 60)]) for i, x in enumerate((-6, 6))]
    js, bad = J.find(R, templates)
    assert bad >= 1 and not js


def test_level_ground(tmp_path, templates):
    lv = level.blank(tmp_path / "m", 257, 2)
    y, x = np.mgrid[0:257, 0:257]
    lv.height[:] = 30 + (x - 128) * 0.1 + 0.8 * np.sin(x * 1.3) * np.cos(y * 1.1)
    R = CASES["X"]
    h = lv.height.copy()
    s = next(iter(J.shapes(J.find(R, templates)[0], R, templates, looks)[0].values()))
    st, hist = edit.Stroke(lv), edit.History()
    for r in R:
        roads.conform(st, r, templates[r.template.lower()])
    J.level_ground(st, s)
    q = np.array([(a, b) for a in np.arange(-9, 9.1, 1) for b in np.arange(-3, 3.1, 1)])
    z = lv.height_at(q[:, 0], q[:, 1])
    fit = np.c_[q, np.ones(len(q))]
    assert np.abs(z - fit @ np.linalg.lstsq(fit, z, rcond=None)[0]).max() < 0.25     # gładko, bez garbów
    hist.push(st)
    hist.undo().apply(True)
    assert (lv.height == h).all()


def test_files_survive_bf2editor(tmp_path, templates):
    lv = level.blank(tmp_path / "test_map", 257, 2)
    newlevel.write_skeleton(lv)
    bk = level.save(lv, tmp_path / "bk")
    R = [r.copy() for r in CASES["X"]]
    js, _ = J.find(R, templates)
    sh, _ = J.shapes(js, R, templates, looks)
    full = len(roads.compile_mesh(lv, R[0], templates["paved1lane"]).index)
    roads.export(lv, R, templates, bk, holes=J.holes(sh))
    assert len(roads.parse_mesh((lv.path / "Roads/a_compiled.mesh").read_bytes()).index) < full - 20   # pod łatą nic nie ma
    assert J.export(lv, js, sh, looks, bk) == 1 and J.load_state(lv) == js
    init = lv.path / "Init.con"
    t = init.read_bytes().decode()
    assert t.index("else") < t.index("run Junctions.con") < t.index("endIf") and "\r\nrun Junctions.con\r\n" in t
    con = (lv.path / J.CON).read_text()
    assert "object.create paved1lane" in con and "Roads\\junction_1_compiled.mesh" in con
    init.write_bytes(t.replace("run Junctions.con\r\n", "").encode())             # tak robi BF2Editor
    assert J.hook_missing(lv) and J.hook(lv, bk) and not J.hook_missing(lv)
    J.export(lv, [], {}, looks, bk)
    assert not list((lv.path / "Roads").glob("skrz*")) and J.load_state(lv) == []


def _uncovered(s, looks):
    """Ile metrów widocznej drogi zostaje na zewnątrz widocznego brzegu łaty."""
    T, I, mine, worst = s.tri, s.inner, looks(s.t.name.lower()).left, 0.0

    def inside(P, a, b, c):
        cr = lambda u, v, w: (v[:, 0] - u[:, 0]) * (w[1] - u[:, 1]) - (v[:, 1] - u[:, 1]) * (w[0] - u[:, 0])
        w = np.stack([cr(b, c, P), cr(c, a, P), cr(a, b, P)], 1)
        w = w / np.where(np.abs(w.sum(1)) < 1e-9, 1, w.sum(1))[:, None]
        return w, (w > -1e-6).all(1) & (np.abs(w.sum(1) - 1) < 1e-6)
    for a, e in zip(s.arms, s.ends):
        k = looks(a.t.name.lower())
        for side in (1, -1):
            m = k.left if (side > 0) == a.fwd else k.right
            for p in a.edge(np.linspace(0, e, 40), side, a.t.width / 2 - m - 0.02):
                if inside(p, I[:, 0], I[:, 1], I[:, 2])[1].any():
                    continue
                w, ok = inside(p, T[:, 0], T[:, 1], T[:, 2])
                worst = max(worst, mine - max((w[ok] * T[ok, :, 2]).sum(1)) if ok.any() else 9.0)
    return worst


@pytest.mark.parametrize("bend", (-1, 0, 1))
@pytest.mark.parametrize("dx", (-25, 0, 25))
def test_side_road_at_a_bend_leaves_no_wedges(templates, bend, dx):
    """Główna droga skręca na skrzyżowaniu; dawniej łuk ścinał wtedy róg do środka (zgłoszone na Fading Reach)."""
    R = [N("a", "paved1lane", [(-40, bend * 22), (-15, bend * 5), (0, 0), (15, bend * 5), (40, bend * 22)], prio=2),
         N("b", "RR_Suburbs_XP2", [(0, 0), (dx / 2, -20), (dx, -45)])]
    look = lambda n: J.Look((0.23, 0.44), 0.5, 1.5) if n == "paved1lane" else J.Look((0.28, 0.45), 0.04, 0.04)
    js, bad = J.find(R, templates, 2.0)
    assert len(js) == 1 and not bad
    sh, gone = J.shapes(js, R, templates, look)
    assert not gone and _uncovered(sh[js[0]], look) < 0.1


def test_two_in_one_place_and_old_meshes(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2.0)
    (lv.path / "Editor").mkdir(parents=True)
    (lv.path / J.STATE_FILE).write_text('[{"x": 1, "z": 2, "radius": 2}, {"x": 1, "z": 2, "radius": 6}, {"x": 50, "z": 2}]')
    assert [j.x for j in J.load_state(lv)] == [1, 50] and not J.outdated(lv)
    (lv.path / J.CON).write_text("rem *** Skrzyzowania z edytora map ***\nobject.geometry.loadMesh x\n")
    assert J.outdated(lv)


@pytest.mark.parametrize("deg", (25, 35, 60, 90))
def test_sharp_fork_is_not_paved_over(templates, deg):
    """The point between two roads starts about a radius after their edges part, however sharp the angle."""
    a = np.radians(deg / 2)
    ray = lambda s: [(d * np.cos(a), s * d * np.sin(a)) for d in (0, 20, 40, 60)]
    R = [N("a", "RR_Suburbs_XP2", [(-60, 0), *ray(1)]), N("b", "RR_Suburbs_XP2", ray(-1))]
    s = J.build(J.Junction(0, 0, 6), J.Network(R, templates), (), templates, looks)
    t = templates["rr_suburbs_xp2"]
    part = (t.width / 2 - 0.5) / np.tan(a)                                       # where the visible edges meet, along a road
    ends = [e for arm, e in zip(s.arms, s.ends) if arm.at(5)[0][0] > 0]
    assert len(ends) == 2 and max(ends) < part + 8
    assert min(ends) > part + 2


def test_junctions_never_load_in_bf2editor(tmp_path, templates):
    """In BF2Editor they would lie over the ground while the lightmaps are made."""
    lv = level.blank(tmp_path / "test_map", 257, 2)
    newlevel.write_skeleton(lv)
    bk = level.save(lv, tmp_path / "bk")
    R = CASES["X"]
    js, _ = J.find(R, templates)
    J.export(lv, js, J.shapes(js, R, templates, looks)[0], looks, bk)
    init = lv.path / "Init.con"
    good = init.read_bytes().decode()
    a, b = J._game_part(good)
    assert not J.hook_missing(lv) and a < good.index("run Junctions.con") < b
    clean = good.replace("run Junctions.con\r\n", "")
    for wrong in (clean.replace("run StaticObjects.con BF2Editor", "run StaticObjects.con BF2Editor\r\nrun Junctions.con", 1), "run Junctions.con\r\n" + good,
                  clean + "\r\nrun /Junctions.con\r\n"):
        assert wrong != good
        init.write_bytes(wrong.encode())
        assert J.hook_missing(lv) and J.hook(lv, bk) and not J.hook_missing(lv)
        assert init.read_bytes().decode().count("Junctions.con") == 1
    assert "unctions" not in (lv.path / "StaticObjects.con").read_text("latin-1")
