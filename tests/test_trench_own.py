"""Trench sets of the user: measuring any model and laying it like the built-in ones."""

import numpy as np
import pytest
from test_trenches import CURVE, ground

from bf2map import edit, objects as ob, trench_own as own, trench_walls as W, trenches as T


def quad(a, b, c, d):
    return [[a, b, c], [a, c, d]]


def wall(length=6.0, x=0.0, ground=.5, skirt=0.0):
    """Boards looking towards -z at z = 1, with a bank behind them that ends at the ground (or goes on under it)."""
    h = length / 2
    P = lambda z, y: ((x - h, y, z), (x + h, y, z))
    (a, b), (c, d), (e, f), (g, i) = P(1, ground - 1.3), P(1, ground + .5), P(2, ground + .5), P(5, ground)
    T_ = quad(a, c, d, b) + quad(c, e, f, d) + quad(e, g, i, f)
    if skirt:
        (j, k) = P(5.6, ground - skirt)
        T_ += quad(g, j, k, i)
    return np.array(T_, float)


def trough(length=8.0, closed=False):
    """A whole section along z: floor 1.5 m deep and 2 m wide, banks on both sides. closed: a bank also at the far end."""
    h = length / 2
    e = h - 2 * closed
    prof = [(-4, 0), (-2, .5), (-1, .5), (-1, -1.5), (1, -1.5), (1, .5), (2, .5), (4, 0)]
    T_ = [t for (x1, y1), (x2, y2) in zip(prof, prof[1:]) for t in quad((x1, y1, -h), (x1, y1, e), (x2, y2, e), (x2, y2, -h))]
    if closed:
        T_ += quad((-1, -1.5, e), (-1, .5, e), (1, .5, e), (1, -1.5, e)) + quad((-4, .5, e), (-4, 0, h), (4, 0, h), (4, .5, e))
    return np.array(T_, float)


@pytest.mark.parametrize("skirt", (0, 2.5))
def test_a_wall_is_measured(skirt):
    m, depth = own._wall(wall(6, 2, .5, skirt), "w", "straight")
    assert m.back == 90 and np.allclose(m.face, (2, 1), atol=.02) and abs(m.length - 6) < .02
    assert abs(m.ground - .5) < .12 and abs(depth - 1.2) < .12


@pytest.mark.parametrize("deg", (0, 90, 180, 270))
def test_a_turned_wall(deg):
    c, s = np.cos(np.radians(deg)).round(), np.sin(np.radians(deg)).round()
    A = wall(6, 0, .5)
    A[..., [0, 2]] = A[..., [0, 2]] @ np.array([[c, s], [-s, c]])
    m, _ = own._wall(A, "w", "straight")
    assert T._wrap(m.back - 90 - deg) == 0 and np.allclose(m.face, T._dir(90 + deg), atol=.02)


def test_a_whole_section_is_measured():
    m, depth = own._whole(trough(), "s", "straight")
    assert m.back == 0 and abs(m.length - 8) < .01 and abs(m.ground) < .01 and abs(depth - 1.5) < .01 and np.allclose(m.face, 0)
    m, _ = own._whole(trough(6, True), "e", "cap")
    assert m.back == 90 and np.allclose(m.face, (0, -3))            # it opens at -z and goes on towards +z


def test_what_is_not_a_wall():
    with pytest.raises(ValueError):
        own._wall(np.array(quad((0, 0, 0), (0, 0, 1), (1, 0, 1), (1, 0, 0)), float), "floor", "straight")


def grid_of(tris, step=.5):
    """Like trench_data.top."""
    P = []
    for a, b, c in tris:
        n = np.cross(b - a, c - a)
        if abs(n[1]) < .45 * np.linalg.norm(n):
            continue
        k = max(int(np.ceil(max(np.linalg.norm(b - a), np.linalg.norm(c - a)) / step)), 1)
        P += [a + (b - a) * i / k + (c - a) * j / k for i in range(k + 1) for j in range(k + 1 - i)]
    return np.array(P)[:, [0, 2, 1]]


@pytest.fixture
def sets(monkeypatch, tmp_path):
    shapes = {"my_wall_6": wall(6), "my_wall_2": wall(2), "my_section_8": trough(8), "my_section_2": trough(2), "my_end": trough(5, True)}
    monkeypatch.setattr(own, "triangles", lambda f: shapes[f.stem])
    monkeypatch.setattr(own, "_surface", lambda f, t: grid_of(shapes[f.stem]))
    for n in shapes:
        (tmp_path / n).write_text("")

    def measured(label, kind, width, *names):
        s = own.OwnSet(label, kind, width)
        for n, role in names:
            m, d = own.measure(tmp_path / n, role, kind)
            s.models.append(m)
            s.depth = d if n == names[0][0] else s.depth
        return s
    A = [measured("Walls", "walls", 2.4, ("my_wall_6", "straight"), ("my_wall_2", "straight")),
         measured("Sections", "whole", 1.8, ("my_section_8", "straight"), ("my_section_2", "straight"), ("my_end", "cap"))]
    yield A, lambda n: tmp_path / n if n in shapes else None
    own.register([], None)
    assert not W.OWN and list(W.SETS) == ["pr", "ason", "ukraine"]


@pytest.mark.parametrize("which", (0, 1))
@pytest.mark.parametrize("kind", ("flat", "hills"))
def test_own_sets_are_laid(tmp_path, sets, which, kind):
    A, find = sets
    assert own.register(A, find) == []
    s = A[which]
    lv = ground(tmp_path, 1, kind)
    o = T.Options(kit=s.key, style="round", start="ramp", end="cap", width=s.width, depth=s.depth)
    p = T.plan(lv, [], CURVE, o)
    named = [q for q in p.pieces if q.name]
    assert {q.name for q in named} <= {m.name for m in s.models} and len(named) > 8
    assert sum(q.name == "my_end" for q in named) == which
    st = edit.Stroke(lv)
    T.fit(st, p.pieces, [], o)
    through, gap, share = T.leaks(lv, p.pieces)
    assert through < .03 and gap < 1, (through, gap, share)
    back = T.existing(p.objects(), True)                       # a later trench sees them
    assert len(back) == len(named) and all(np.allclose(back[i].pos, q.pos, atol=.01) for i, q in enumerate(named))


def test_sets_survive_the_settings_and_bad_ones_are_reported(sets):
    A, find = sets
    assert [own.OwnSet.from_json(s.to_json()) for s in A] == A
    assert own.OwnSet("x").problem() and own.OwnSet(" ", models=A[0].models).problem()
    A[0].models[0].name = "gone"
    bad = own.register(A, find)
    assert len(bad) == 1 and "gone" in bad[0] and own.KEY + "walls" not in W.SETS and own.KEY + "sections" in W.SETS
    with pytest.raises(KeyError):
        own.OwnSet.from_json({"label": "x"})


def test_a_built_in_model_may_be_measured_differently(sets, monkeypatch):
    A, find = sets
    A[0].models[0].name = "ason_trench_5m"
    monkeypatch.setattr(own, "triangles", lambda f: wall(6))
    monkeypatch.setattr(own, "_surface", lambda f, t: grid_of(wall(6)))
    own.register(A[:1], lambda n: find("my_wall_6"))
    assert W.SETS[A[0].key].wall("ason_trench_5m").back == 90 and W._W["ason_trench_5m"].back == 0
    assert W.part("ason_trench_5m", 1.0).ground == .68 and ob.Obj("ason_trench_5m", 0, 0, 0).name
