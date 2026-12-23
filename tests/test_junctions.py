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
    assert t.index("else") < t.index("run Skrzyzowania.con") < t.index("endIf") and "\r\nrun Skrzyzowania.con\r\n" in t
    con = (lv.path / J.CON).read_text()
    assert "object.create paved1lane" in con and "Roads\\skrzyzowanie_1_compiled.mesh" in con
    init.write_bytes(t.replace("run Skrzyzowania.con\r\n", "").encode())             # tak robi BF2Editor
    assert J.hook_missing(lv) and J.hook(lv, bk) and not J.hook_missing(lv)
    J.export(lv, [], {}, looks, bk)
    assert not list((lv.path / "Roads").glob("skrz*")) and J.load_state(lv) == []
