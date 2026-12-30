"""Railway tracks: they join without gaps, pass the drawn points, keep the gradient, and the terrain fits under them."""
import numpy as np
import pytest

from bf2map import edit, level, tracks as T


def ground(tmp_path, kind="hills", n=513, scale=2):
    lv = level.blank(tmp_path / "m", n, scale, 60, 200)
    a = (np.arange(n) - n // 2) * scale
    X, Z = np.meshgrid(a, a)
    lv.height[:] = {"flat": 60 + 0 * X, "hills": 60 + 6 * np.sin(X / 90) + 5 * np.cos(Z / 70)}[kind]
    return lv


def ends(objs):
    """Sockets that nothing joins and the largest gap in the joined ones."""
    Q = [(i, e) for i, e in enumerate(T.sockets(T.existing(objs)))]
    free, gap = [e for _, e in Q if e[4]], 0.0
    for i, e in Q:
        if not e[4]:
            gap = max(gap, min(np.linalg.norm(e[0] - f[0]) for j, f in Q if j != i and f[3] != e[3]))
    return free, gap


def away(p, q):
    """How far the track passes from a point."""
    A = np.vstack([a for x in p.pieces for a in T.centre(x)])[:, [0, 2]]
    return float(np.hypot(*(A - q).T).min())


LINE = [(-400, -300), (-180, -260), (20, -40), (60, 200), (380, 330)]


@pytest.mark.parametrize("kind,radius", [("single", 150), ("single", 70), ("single", 40), ("double", 70), ("double", 150), ("game", 70)])
def test_track_follows_the_line(tmp_path, kind, radius):
    lv = ground(tmp_path)
    p = T.plan(lv, [], LINE, T.Options(kind=kind, radius=radius))
    free, gap = ends(p.objects())
    if kind != "double":
        assert not free and gap < .02, (len(free), gap)
    d = [away(p, np.array(q, float)) for q in LINE]
    assert d[0] < 3.5 and d[-1] < 8 and max(d) < (12 if radius == 40 else 25 if radius == 70 else 45), d
    steep = max(np.hypot(*q.slope) for q in p.pieces)
    assert steep < .028, steep
    assert all(o.name in T.kit() for o in p.objects())


def test_straight_line_has_only_straights(tmp_path):
    lv = ground(tmp_path, "flat")
    p = T.plan(lv, [], [(-100, 0), (100, 0)], T.Options(start="", end=""))
    n = [q.name for q in p.pieces]
    assert all("straight" in k for k in n) and abs(sum(T.kit()[k].length for k in n) - 200) <= 1.5
    assert np.allclose([q.pos[1] for q in p.pieces], 60 + T.SINK, atol=.01)
    assert T.plan(lv, [], [(0, 0), (4, 0)], T.Options()) is None


def test_every_angle_is_made_of_real_curves():
    for kind, r in (("single", 150), ("single", 70), ("single", 40), ("double", 150), ("double", 70), ("game", 70)):
        for t, names in T._turns(kind, r).items():
            P, h = np.zeros(2), 0.0
            for n in names:
                P, h = T._walk(P, h, n, 0, 1)
            assert abs((h - t + 180) % 360 - 180) < .01 and all(("double" in n) == (kind == "double") for n in names)


def test_continuing_and_turnout(tmp_path):
    lv = ground(tmp_path)
    a = T.plan(lv, [], [(-200, 0), (200, 0)], T.Options(end=""))
    objs = a.objects()
    (end,), _ = ends(objs)
    b = T.plan(lv, objs, [tuple(end[0][[0, 2]] + (2, 2)), (320, 60), (420, 200)], T.Options())
    free, gap = ends(objs + b.objects())
    assert not free and gap < .02
    # a turnout in the middle, and a branch from it
    for item in ("Turnout to the left", "Turnout to the right"):
        for flip in (False, True):
            q = T.add(objs, item, (10, 1), flip)
            new = [o for i, o in enumerate(objs) if i not in q.drop] + q.objects()
            f, gap = ends(new)
            assert len(f) == 2 and gap < .02, (item, flip, len(f), gap)
            s = min(f, key=lambda e: abs(e[0][0]))
            to = s[0][[0, 2]] + T._dir(s[1]) * 150
            c = T.plan(lv, new, [tuple(s[0][[0, 2]]), tuple(to)], T.Options())
            f, gap = ends(new + c.objects())
            assert len(f) == 1 and gap < .02


def test_double_from_single_gets_a_switch(tmp_path):
    lv = ground(tmp_path, "flat")
    for first, then in (("single", "double"), ("double", "single")):
        a = T.plan(lv, [], [(-200, 0), (0, 0)], T.Options(kind=first, end="", start=""))
        o = a.objects()
        e = max(ends(o)[0], key=lambda e: e[0][0])
        for z in (60, -60):
            b = T.plan(lv, o, [tuple(e[0][[0, 2]]), (150, z)], T.Options(kind=then, end=""))
            assert "switch_double" in b.pieces[0].name and np.sign(b.pieces[0].world((*b.pieces[0].part.sockets[1 if then == "double" else 0][:2], 0))[0][2]) == np.sign(z)
            free, gap = ends(o + b.objects())
            assert len(free) == 2 and gap < .02


def test_crossings_and_platforms(tmp_path):
    lv = ground(tmp_path)
    for kind in ("single", "double"):
        objs = T.plan(lv, [], [(-150, 20), (150, 20)], T.Options(kind=kind, start="", end="")).objects()
        for item, names in T.ITEMS.items():
            if item.startswith("Y "):
                continue
            q = T.add(objs, item, (13, 22))
            if not any(names[1:2] if kind == "double" else names):
                assert isinstance(q, str)
                continue
            new = [o for i, o in enumerate(objs) if i not in q.drop] + q.objects()
            free, gap = ends(new)
            assert len(free) == (3 if "Turnout" in item else 2) and gap < .02, item
            x = next(p for p in q.pieces if p.name in names)
            assert abs(x.pos[0] - 13) < (30 if item == "Platform" else 4)
        far = T.add(objs, "Platform", (13, 22), length=600)
        assert isinstance(far, str) and "straight" in far
        assert isinstance(T.add(objs, "Road crossing", (13, 90)), str)
        sides = [np.mean([p.world((*p.part.outline.mean(0), 0))[0][2] for p in T.add(objs, "Platform", (0, 20), f).pieces]) - 20 for f in (False, True)]
        assert sides[0] * sides[1] < 0 and min(map(abs, sides)) > (5 if kind == "double" else 3)


def test_terrain_carries_the_track(tmp_path):
    lv = ground(tmp_path)
    before = lv.height.copy()
    p = T.plan(lv, [], LINE, T.Options())
    st = edit.Stroke(lv)
    T.fit(st, p.pieces, [])
    for q in p.pieces:
        for A in T.centre(q):
            for off in (-2.2, 0, 2.2):
                B = T._offset(A[:, [0, 2]], off)
                d = A[:, 1] - T.SINK - lv.height_at(B[:, 0], B[:, 1])
                assert np.abs(d).max() < .12, (q.name, np.abs(d).max())
    ch = np.abs(lv.height - before) > .01
    assert ch.any() and ch.mean() < .25
    g = np.gradient(lv.height, lv.scale)
    assert np.hypot(*g)[ch].max() < 1.4


def test_stones_and_signals_stand_beside(tmp_path):
    lv = ground(tmp_path, "flat")
    p = T.plan(lv, [], [(-300, 0), (300, 0)], T.Options(stones=100, signal="rail_signal_light_green", every=200))
    n = [q.name for q in p.props]
    assert n.count("rail_marker_km") == 5 and n.count("rail_signal_light_green") == 3
    assert all(-4 < q.pos[2] < -3 and abs(q.pos[1] - 60) < .05 for q in p.props)      # on the right of the way to the east


GAME = {n for n in T.kit() if T.is_game(n)}


def test_tracks_of_the_game(tmp_path):
    lv = ground(tmp_path)
    p = T.plan(lv, [], LINE, T.Options(kind="game", start="", end=""))
    assert {q.name for q in p.pieces} <= GAME and not p.props
    free, gap = ends(p.objects())
    assert len(free) == 2 and gap < .02
    # both sets go on from each other
    for a, b in (("game", "single"), ("single", "game")):
        objs = T.plan(lv, [], [(-200, 0), (-60, 0)], T.Options(kind=a, start="", end="")).objects()
        end = max((e for e in T.sockets(T.existing(objs)) if e[4]), key=lambda e: e[0][0])[0]
        more = T.plan(lv, objs, [(end[0], end[2]), (150, 60)], T.Options(kind=b, start="", end=""))
        free, gap = ends(objs + more.objects())
        assert len(free) == 2 and gap < .02, (a, b)


def test_adding_to_tracks_of_the_game(tmp_path):
    lv = ground(tmp_path)
    objs = T.plan(lv, [], [(-150, 20), (150, 20)], T.Options(kind="game", start="", end="")).objects()
    for have in (GAME, None):
        for item, names in T.ITEMS.items():
            if item.startswith("Y "):
                continue
            q = T.add(objs, item, (13, 22), have=have)
            if have and not names[2]:
                assert isinstance(q, str), item
                continue
            assert not isinstance(q, str), (item, q)
            assert any(x.name == (names[2] or names[0]) for x in q.pieces) and (have is None or {x.name for x in q.pieces} <= have)
            free, gap = ends([o for i, o in enumerate(objs) if i not in q.drop] + q.objects())
            assert len(free) == (3 if "Turnout" in item else 2) and gap < .02, item
    item = next(k for k in T.ITEMS if k.startswith("Y "))
    end = max((e for e in T.sockets(T.existing(objs)) if e[4]), key=lambda e: e[0][0])[0]
    for flip in (False, True):
        q = T.add(objs, item, (end[0] + 5, end[2]), flip, have=GAME)
        free, gap = ends(objs + q.objects())
        assert len(free) == 3 and gap < .02
        branch = T.plan(lv, objs + q.objects(), [(f := max(free, key=lambda e: e[0][0])[0])[[0, 2]], f[[0, 2]] + (150, 30)], T.Options(kind="game", start="", end=""))
        assert ends(objs + q.objects() + branch.objects())[1] < .02
    assert isinstance(T.add(objs, item, (0, 20)), str)


def test_modules_of_the_game_are_as_measured():
    """The ends in track_kit.json against the models, where the game is installed."""
    from conftest import MOD
    from bf2map import staticmesh
    d = MOD / "objects/staticobjects/industry/ind_objects"
    if not d.exists():
        pytest.skip("no game")
    for n in sorted(GAME):
        f = next(d.rglob(n + ".staticmesh"))
        v = staticmesh.load(f).vertices[:, :3]
        low = v[v[:, 1] < -.2]
        for x, z, h, _ in ((*s, "") for s in T.kit()[n].sockets):
            side = np.array([-np.sin(np.radians(h)), np.cos(np.radians(h))]) * T.HALF
            for c in ((x, z) + side, (x, z) - side):
                assert np.hypot(*(low[:, [0, 2]] - c).T).min() < .03, (n, c)
