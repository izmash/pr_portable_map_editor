"""Fences: joints without gaps, posts, openings, shares of broken pieces, terrain."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bf2map import fences as F, objects as ob

ALL = {n: (a, b, k.axis) for k in F.KITS for n, (a, b) in {**k.whole, **k.broken}.items()}


class Lib:
    """All the pieces, with made-up models as long as they should be."""

    def __init__(self, without=()):
        names = {*ALL, *(n for k in F.KITS for n in (k.first, k.last, k.every) if n), *(n for k in F.KITS if k.gates for g in k.gates[1] for n in g)}
        self.templates = {n: SimpleNamespace(name=n) for n in names if n not in without}

    def bounds(self, n):
        return (np.array([-1.0, -.5, -1]), np.array([1.0, 1, 1])) if n in self.templates else None

    def base(self, n):
        return -.75 if "gate_wood" in n or "gate_metal" in n else -ob.MIDDLE.get(n, 0.0)


def ground(f):
    return SimpleNamespace(height_at=lambda x, z: f(np.asarray(x, float), np.asarray(z, float)))


FLAT = ground(lambda x, z: x * 0 + 10)
KITS = F.available(Lib())
kit = lambda t: next(k for k in KITS if k.title == t)


def ends(o):
    a, b, axis = ALL[o.name]
    R = ob.rotation(o.yaw, o.pitch, o.roll)[:, 0 if axis == "x" else 2]
    up = ob.rotation(o.yaw, o.pitch, o.roll)[:, 1] * -ob.MIDDLE.get(o.name, 0.0)
    return np.array(o.pos) + up + R * a, np.array(o.pos) + up + R * b


def pieces(p):
    return [o for o in p.objs if o.name in ALL]


@pytest.mark.parametrize("k", KITS, ids=lambda k: k.title)
def test_every_kit_joins(k):
    lv = ground(lambda x, z: 20 + .1 * x + 2 * np.sin(z / 30))
    p = F.plan(lv, Lib(), k, [(0, 0), (90, 10), (110, 90)], F.Style(broken=.3, uneven=.5), 3)
    E = [ends(o) for o in pieces(p)]
    assert len(E) > 5 and 150 < p.length < 195
    gaps = [np.linalg.norm(b[0] - a[1]) for a, b in zip(E, E[1:])]
    assert max(gaps) < (.5 if k.loose else .35), max(gaps)
    for a, b in E:                                      # they stand on the ground at both ends
        for q in (a, b):
            assert abs(q[1] - lv.height_at(q[0], q[2])) < .35
    if k.every:
        assert sum(o.name == k.every for o in p.objs) == len(E) + 1
    for n in (k.first, k.last):
        assert not n or sum(o.name == n for o in p.objs) == 1


def test_straight_fence_is_exact():
    p = F.plan(FLAT, Lib(), kit("Wooden fence"), [(0, 0), (64, 0)], F.Style(broken=0, uneven=0))
    assert [o.name for o in pieces(p)] == ["wooden_fence_020m"] * 3 + ["wooden_fence_004m"] and p.length == 64
    E = np.array([ends(o) for o in pieces(p)])
    assert np.allclose(E[:, 0, 0], [0, 20, 40, 60]) and np.allclose(E[..., 1], 10) and np.allclose(E[..., 2], 0)
    post = [o for o in p.objs if o.name == "wooden_fence_post"]
    assert len(post) == 1 and np.allclose(post[0].pos, (0, 10, 0))
    q = F.plan(FLAT, Lib(), kit("Wooden fence"), [(0, 0), (64, 0)], F.Style(broken=0, uneven=0, longest=8))
    assert {o.name for o in pieces(q)} == {"wooden_fence_008m"}
    r = F.plan(FLAT, Lib(), kit("Wooden fence"), [(0, 0), (64, 0)], F.Style(broken=0, uneven=0, flip=True))
    assert np.allclose(ends(pieces(r)[0])[0], (64, 10, 0))


def test_corners_stay_sharp_and_the_seed_repeats():
    P, s = [(0, 0), (50, 0), (50, 50)], F.Style(broken=.2, uneven=.4)
    a, b, c = (F.plan(FLAT, Lib(), kit("Village fence"), P, s, i) for i in (1, 1, 2))
    assert a.objs == b.objs != c.objs
    for o in pieces(F.plan(FLAT, Lib(), kit("Village fence"), P, F.Style(broken=0, uneven=0))):
        e = ends(o)
        assert abs(e[0][2]) < .01 and abs(e[1][2]) < .01 or min(q[0] for q in e) > 47.9            # no piece cuts the corner


def test_shares():
    n = lambda **k: F.plan(FLAT, Lib(), kit("Wooden fence"), [(-3000, 0), (3000, 0)], F.Style(uneven=0, **k), 5)
    size = lambda o: ALL[o.name][1] - ALL[o.name][0]
    p = n(broken=.3)
    assert .2 < sum(size(o) for o in pieces(p) if "bro" in o.name or "break" in o.name) / 6000 < .4
    p = n(broken=0, missing=.25)
    assert .65 < p.length / 6000 < .85 and p.broken == 0
    assert sum(o.name == "wooden_fence_post" for o in p.objs) > 20                                 # a post after every gap
    assert n(broken=1).length > 5900


def test_openings_and_roads():
    p = F.plan(FLAT, Lib(), kit("Wooden fence"), [(0, 0), (40, 0, True), (80, 0)], F.Style(broken=0, uneven=0))
    g = [o for o in p.objs if "gate" in o.name]
    assert p.gates == 1 and len(g) == 2 and "posts" in g[0].name and g[0].x == g[1].x and abs(g[0].x - 40) < 2.2 and g[1].y > 10.6
    E = [ends(o) for o in pieces(p)]
    assert not any(a[0] < g[0].x < b[0] for a, b in E) and min(abs(b[0] - g[0].x) for a, b in E) < 2.2
    p = F.plan(FLAT, Lib(), kit("Metal fence, Ukraine"), [(0, 0), (40, 0, True), (80, 0)], F.Style(broken=0, uneven=0))
    assert p.gates == 1 and sum("pole" in o.name for o in p.objs) == 2
    p = F.plan(FLAT, Lib(), kit("Wooden fence"), [(0, 0), (100, 0)], F.Style(broken=0, uneven=0), blocked=lambda x, z: 47 < x < 55)
    assert all(b[0] <= 47.1 or a[0] >= 54.9 for a, b in map(ends, pieces(p))) and p.length > 80


def test_long_pieces_only_on_straight_ground():
    lv = ground(lambda x, z: np.abs(x - 50) * .5)
    p = F.plan(lv, Lib(), kit("Wooden fence"), [(0, 0), (100, 0)], F.Style(broken=0, uneven=0))
    for o in pieces(p):
        a, b = ends(o)
        assert not (a[0] < 48 and b[0] > 52) or b[0] - a[0] < 5
    level = F.plan(lv, Lib(), kit("Wooden fence"), [(0, 0), (100, 0)], F.Style(broken=0, uneven=0, slope=False))
    assert all(o.pitch == 0 and abs(o.roll) < 1e-6 for o in level.objs)


def test_every_length_ends():
    for k in KITS:
        a, b = min(k.whole.values(), key=lambda v: v[1] - v[0])
        for n in (.4, .5, 1, 1.5, 2.5, 7.5):
            p = F.plan(FLAT, Lib(), k, [(0, 0), ((b - a) * n, 0)], F.Style(broken=0, uneven=0))
            assert abs(p.length - (b - a) * n) <= (b - a) / 2 + 1e-6


def test_missing_models():
    k = F.available(Lib({"wooden_fence_020m", "wooden_fence_post", "wooden_fence_gate_posts_4m", "fencenew"}))
    w = next(q for q in k if q.title == "Wooden fence")
    assert len(w.whole) == 2 and w.first == "" and w.gates == () and not any(q.title == "Tall plank fence" for q in k)
    assert F.plan(FLAT, Lib(), w, [(0, 0), (30, 0, True)], F.Style()).gates == 1
