"""Okopy z gotowych obiektów: ciągłość, dopasowanie terenu, skrzyżowania."""
import numpy as np
import pytest

from bf2map import edit, level, objects as ob, trenches as T


def ground(tmp_path, scale=2, kind="hills"):
    n = {1: 513, 2: 257, 4: 257}[scale]
    lv = level.blank(tmp_path / f"m{scale}", n, scale, 40, 120)
    a = (np.arange(n) - n // 2) * scale
    X, Z = np.meshgrid(a, a)
    lv.height[:] = {"flat": 40 + 0 * X, "hills": 40 + 4 * np.sin(X / 38) + 3 * np.cos(Z / 27) + .3 * np.sin(X / 5) * np.cos(Z / 6),
                    "slope": 40 + .16 * Z}[kind]
    return lv


CURVE = [(-90, -20), (-45, 5), (-5, -12), (40, 10), (95, 0)]


def dig(lv, objs, pts, o=None):
    """To samo, co robi narzędzie: zwraca (plan, nowe obiekty na mapie, pociągnięcie)."""
    o = o or T.Options()
    p = T.plan(lv, objs, pts, o)
    st = edit.Stroke(lv)
    old = T.existing(objs)
    T.fit(st, p.pieces, [q for i, q in old.items() if i not in p.drop], o)
    return p, [x for i, x in enumerate(objs) if i not in p.drop] + p.objects(o.winter), st


def loose(objs, limit=0.05):
    """Złącza, do których nic nie dochodzi, i największa szpara w połączonych."""
    Q = list(T.existing(objs).values())
    S = [(*q.socket(j), i) for i, q in enumerate(Q) for j in range(len(q.part.sockets))]
    free, gap = 0, 0.0
    for p, h, i in S:
        d = [(np.linalg.norm(p - a), abs(T._wrap(h - b - 180))) for a, b, j in S if j != i]
        e = min(d) if d else (99, 0)
        if e[0] > .5:
            free += 1
        else:
            gap = max(gap, e[0])
            assert e[1] < 1, "złącza patrzą w różne strony"
    return free, gap


def test_kit_is_complete():
    K = T.kit()
    names = {b[0] for b in T._BLOCKS} | set(T.ENDS) - {""} | {m for _, t in T._SWAP.values() for d in t.values() for m in d}
    assert names | {"okop_t", "okop_x"} <= set(K)
    for _, t in T._SWAP.values():                            # zamienniki mają te same złącza
        for a, d in t.items():
            for b in d:
                assert np.allclose(K[a].sockets, K[b].sockets), (a, b)


@pytest.mark.parametrize("style", T.STYLES)
@pytest.mark.parametrize("right", (False, True))
def test_follows_line(tmp_path, style, right):
    lv = ground(tmp_path)
    p, objs, _ = dig(lv, [], CURVE, T.Options(style, right))
    assert len(p.pieces) > 12 and p.pieces[0].name == "okop_koniec_rampa" and p.pieces[-1].name == "okop_koniec"
    free, gap = loose(objs)
    assert free == 0 and gap < .17, (free, gap)
    L = T.Line(CURVE)
    ax = np.array([q.socket(j)[0][[0, 2]] for q in p.pieces for j in range(len(q.part.sockets))])
    off = np.hypot(*(ax[:, None] - L.P[None]).transpose(2, 0, 1)).min(1)
    assert off.max() < 2.2, off.max()
    front = [q.R[[0, 2], 2] @ (0, 1) for q in p.pieces if "strzelecki" in q.name]
    assert all((f < 0) == right for f in front)              # linia biegnie na wschód, więc lewo to północ


@pytest.mark.parametrize("scale", (1, 2))
@pytest.mark.parametrize("kind", ("flat", "hills", "slope"))
def test_ground_hides_gaps(tmp_path, scale, kind):
    lv = ground(tmp_path, scale, kind)
    before = lv.height.copy()
    bare = T.leaks(lv, T.plan(lv, [], CURVE, T.Options()).pieces)
    assert bare[0] > 1.5 and (kind == "flat" or bare[2] > .1)         # bez dopasowania widać i ziemię w środku, i szpary
    p, _, st = dig(lv, [], CURVE)
    through, gap, share = T.leaks(lv, p.pieces)
    assert through < .02 and gap < 1 and share < (.001 if scale == 1 else .04)      # ściana nasypu ma 1,2 m, więc nigdzie nie widać pod spód
    d = np.abs(lv.height - before)
    assert d[:20].max() == 0 and (d > 0).mean() < .25        # reszta mapy bez zmian
    hist = edit.History()
    hist.push(st)
    hist.undo().apply(True)
    assert (lv.height == before).all()


def test_no_cracks_between_modules(tmp_path):
    """Przekroje sąsiednich modułów się stykają albo na siebie zachodzą, także na załamaniach terenu."""
    d = np.array([(-3.1, -.08), (-1, .42), (-.5, -1.6), (.5, -1.6), (1, .42), (3.1, -.08)])

    def cut(q, j, side):
        x, y, k = q.part.sockets[j]
        n = T._dir(k + 90) * side
        return q.world(np.column_stack([x + d[:, 0] * n[0], y + d[:, 0] * n[1], d[:, 1]]))
    for kind in ("hills", "slope"):
        Q = T.plan(ground(tmp_path, 2, kind), [], CURVE, T.Options()).pieces
        for a, b in zip(Q[:-1], Q[1:]):
            _, i, j = min((np.linalg.norm(a.socket(i)[0] - b.socket(j)[0]), i, j) for i in range(len(a.part.sockets)) for j in range(len(b.part.sockets)))
            e = cut(b, j, -1) - cut(a, i, 1)
            assert (e[:, [0, 2]] @ T._dir(a.socket(i)[1])).max() < .02 and np.abs(e[:, 1]).max() < .1


def test_branch_makes_junction(tmp_path):
    lv = ground(tmp_path)
    _, objs, _ = dig(lv, [], CURVE, T.Options("straight"))
    old = T.existing(objs)
    q = next(q for q in old.values() if q.name in ("okop_prosty_8m", "okop_prosty_16m") and abs(q.pos[0]) < 60)
    c = q.pos[[0, 2]]
    p, objs, _ = dig(lv, objs, [c + (2, 1), c + (8, 30), c + (0, 65)], T.Options("straight"))
    assert p.joined and len(p.drop) == 1 and [k.name for k in T.existing(objs).values()].count("okop_t") == 1
    free, gap = loose(objs)
    assert free == 0 and gap < .17
    Q = list(T.existing(objs).values())
    through, gap, share = T.leaks(lv, Q)                     # także stary okop dalej pasuje do terenu
    assert through < .03 and gap < 1 and share < .05, (through, gap, share)
    # odnoga w przeciwną stronę od tego samego miejsca: skrzyżowanie na cztery strony
    t = next(k for k in Q if k.name == "okop_t").pos[[0, 2]]
    p, objs, _ = dig(lv, objs, [t, t - (0, 30), t - (10, 50)], T.Options("straight"))
    names = [k.name for k in T.existing(objs).values()]
    assert "okop_x" in names and "okop_t" not in names and loose(objs)[0] == 0


def test_branch_drawn_towards_trench(tmp_path):
    """Linia kończąca się na okopie działa tak samo jak zaczynająca się na nim."""
    lv = ground(tmp_path, kind="flat")
    _, objs, _ = dig(lv, [], [(-60, 0), (60, 0)], T.Options("straight"))
    p, objs, _ = dig(lv, objs, [(0, -60), (4, -30), (3, 0)], T.Options("straight", start="okop_bunkier_mg", end="okop_koniec"))
    assert p.joined and p.pieces[-1].name == "okop_bunkier_mg" and p.pieces[-1].pos[2] < -40 and loose(objs)[0] == 0


def test_continue_open_end(tmp_path):
    lv = ground(tmp_path)
    _, objs, _ = dig(lv, [], CURVE[:3], T.Options("mixed", end=""))
    assert loose(objs)[0] == 1
    p, objs, _ = dig(lv, objs, [(-5, -12), (30, 0), (70, -20)])
    assert p.joined and not p.drop and loose(objs)[0] == 0


def test_drawing_on_keeps_the_beginning(tmp_path):
    lv = ground(tmp_path)
    a, b = (T.plan(lv, [], P, T.Options()) for P in (CURVE[:3] + [(30, 5)], CURVE))
    assert [q.name for q in a.pieces[:5]] == [q.name for q in b.pieces[:5]]


def test_objects_roundtrip_and_winter(tmp_path):
    lv = ground(tmp_path)
    p = T.plan(lv, [], CURVE, T.Options(winter=True))
    O = p.objects(True)
    assert all(o.name.endswith("_zima") for o in O)
    for q, r in zip(p.pieces, T.existing(O).values()):
        assert q.name == r.name and np.allclose(q.R, r.R, atol=1e-3) and np.allclose(q.pos, r.pos, atol=1e-2)
    y = np.array([ob.matrix(*o.pos, o.yaw, o.pitch, o.roll) @ (0, 1, 0, 0) for o in O])
    assert y[:, 1].min() > .85                               # nic nie leży na boku


def test_frames_where_the_slope_breaks(tmp_path):
    lv = ground(tmp_path, kind="flat")
    X = (np.arange(lv.n) - lv.n // 2) * lv.scale
    lv.height[:] = 40 + np.clip(X, 0, None) * .3
    p = T.plan(lv, [], [(-60, 0), (60, 0)], T.Options())
    assert p.joiners and [o.name for o in p.objects()].count(T.JOINER) == len(p.joiners)


def test_sparse_grid_stays_sane(tmp_path):
    lv = ground(tmp_path, 4)
    before = lv.height.copy()
    p = T.plan(lv, [], CURVE, T.Options())
    _, notes = T.fit(edit.Stroke(lv), p.pieces, [], T.Options())
    d = lv.height - before
    assert T.leaks(lv, p.pieces)[0] < .1 and d.min() > -8 and d.max() < 3 and len(notes) == 1


def test_too_short_and_low_ground(tmp_path):
    lv = ground(tmp_path, kind="flat")
    assert T.plan(lv, [], [(0, 0), (3, 0)], T.Options()) is None
    lv.height[:] = .5
    p = T.plan(lv, [], [(-30, 0), (30, 0)], T.Options())
    _, notes = T.fit(edit.Stroke(lv), p.pieces, [], T.Options())
    assert len(notes) == 1 and lv.height.min() == 0
