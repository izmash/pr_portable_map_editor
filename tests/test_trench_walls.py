"""Trenches from single walls (PR, Ason, Ukrainian): two rows along a line and the floor dug between them."""
import numpy as np
import pytest
from test_trenches import CURVE, ground

from bf2map import edit, objects as ob, trench_walls as W, trenches as T

ZIGZAG = [(-90, -20), (-50, -20), (-50, 15), (-10, 15), (5, -15), (40, -15), (75, 10)]


def options(kit, **k):
    s = W.SETS[kit]
    return T.Options(**{"kit": kit, "style": "round", "start": "ramp", "end": "cap", "version": next(iter(s.versions)),
                        "width": s.width, "depth": s.depth} | k)


def fronts(p):
    """Straight walls: (from, to, direction of the bank)."""
    out = []
    for q in p.pieces:
        w = W._W.get(W.base_name(q.name)) if q.name else None
        if w and w.length:
            a = T._dir(w.back + 90) * w.length / 2
            f = q.flat(np.array([w.face - a, w.face + a]))
            back = q.flat(np.asarray(w.face) + T._dir(w.back))[0] - f.mean(0)
            out.append((f[0], f[1], back))
    return out


@pytest.mark.parametrize("kit", W.SETS)
@pytest.mark.parametrize("style, line", (("round", CURVE), ("angular", ZIGZAG)))
def test_two_rows_face_each_other(tmp_path, kit, style, line):
    lv = ground(tmp_path)
    p = T.plan(lv, [], line, options(kit, style=style))
    P = T.rounded(line) if style == "round" else np.array(line, float)
    t = np.arange(0, p.length, .25)
    s = W._lengths(P)
    mid = np.column_stack([np.interp(t, s, P[:, k]) for k in (0, 1)])
    d = np.gradient(mid, axis=0)
    d /= np.hypot(*d.T)[:, None]
    F = fronts(p)
    n = np.column_stack([-d[:, 1], d[:, 0]])
    ramp = W.SETS[kit].depth / W.RAMP
    half = W.SETS[kit].width / 2
    seen = 0
    for i in np.flatnonzero((t > ramp + 1) & (t < p.length - 1)):
        if min(np.hypot(*(mid[i] - v)) for v in line[1:-1]) < 8 and style == "angular":
            continue                                         # corner pieces are checked separately
        for side in (1, -1):                                 # looking sideways from the middle there is a wall with its face to us
            best = np.inf
            for a, b, back in F:
                M = np.column_stack([n[i] * side, a - b])
                if abs(np.linalg.det(M)) > 1e-6:
                    r, u = np.linalg.solve(M, a - mid[i])
                    if r > 0 and -.03 < u < 1.03 and r < best:
                        best, look = r, back @ n[i] * side
            assert half - .45 < best < half + .75 and look > .5, (t[i], side, best)
            seen += 1
    assert seen > 200


@pytest.mark.parametrize("kit", W.SETS)
@pytest.mark.parametrize("kind", ("flat", "hills", "slope"))
def test_ground_fits_walls(tmp_path, kit, kind):
    lv = ground(tmp_path, 2, kind)
    before, o = lv.height.copy(), options(kit)
    p = T.plan(lv, [], CURVE, o)
    st = edit.Stroke(lv)
    T.fit(st, p.pieces, [], o)
    through, gap, share = T.leaks(lv, p.pieces)
    assert through < .02 and gap < .8 and share < .015, (through, gap, share)
    d = lv.height - before
    assert d.min() > -3.2 and d.max() < 2 and (d != 0).mean() < .2
    for q in p.pieces:                                       # a soldier stands as deep as asked
        if not q.name and q.part.under[:, 2].max() < -o.depth + .01:
            c = q.world((q.outline is None or 1, 0, 0))[0]
            assert -o.depth - 1.3 < float(lv.height_at(c[0], c[2])) - c[1] < -o.depth + .02
    hist = edit.History()
    hist.push(st)
    hist.undo().apply(True)
    assert (lv.height == before).all()


def test_corner_pieces_only_at_right_angles(tmp_path):
    lv = ground(tmp_path, kind="flat")
    names = lambda pts, kit, **k: [W.base_name(q.name) for q in T.plan(lv, [], pts, options(kit, **k)).pieces if q.name]
    right, blunt = [(-40, 0), (0, 0), (0, 40)], [(-40, 0), (0, 0), (20, 35)]
    assert names(right, "pr", style="angular").count("trench_corner") == 1
    assert "trench_corner" not in names(blunt, "pr", style="angular") + names(right, "pr")
    a = names(right, "ason", style="angular")
    assert a.count("ason_trench_corner") == 1 and a.count("ason_trench_corner_inverted") == 1
    # the corner stands inside the bend with its tip at the trench
    q = next(q for q in T.plan(lv, [], right, options("pr", style="angular")).pieces if "corner" in q.name)
    assert np.allclose(q.flat(W._W["trench_corner"].face)[0], (-1.5, 1.5), atol=.02)
    c = q.outline.mean(0)
    assert c[0] < -2 and c[1] > 2


def test_ends_and_versions(tmp_path):
    lv = ground(tmp_path, kind="flat")
    line = [(-30, 0), (30, 0)]
    p = T.plan(lv, [], line, options("pr", version="_v1"))
    assert all(o.name.endswith("_v1") for o in p.objects()) and [q.name for q in p.pieces].count("trench_end_v1") == 1
    for kit, end, name in (("ason", "bunker", "ason_trench_bunker"), ("ukraine", "nest", "ukraine_mg_nest_sandbags")):
        q = next(q for q in T.plan(lv, [], line, options(kit, end=end)).pieces if q.name == name)
        assert np.allclose(q.flat(W._W[name].face)[0], (30, 0), atol=.01) and q.outline[:, 0].max() > 33
        assert end in W.ends(kit) and end not in W.ends("pr")
    assert T.plan(lv, [], [(0, 0), (7, 0)], options("pr", end="ramp")) is None       # no room for two ramps


def test_objects_come_back_and_are_left_alone(tmp_path):
    lv = ground(tmp_path)
    o = options("ason")
    p = T.plan(lv, [], CURVE, o)
    T.fit(edit.Stroke(lv), p.pieces, [], o)
    O = p.objects()
    assert len(O) == sum(bool(q.name) for q in p.pieces) and not T.existing(O)
    walls = [q for q in p.pieces if q.name]
    for a, b in zip(walls, T.existing(O, True).values()):
        assert a.name == b.name and np.allclose(a.R, b.R, atol=1e-3) and np.allclose(a.world((0, 0, -a.part.ground)), b.world((0, 0, -b.part.ground)), atol=1e-2)
    near, before = T.existing(O, True), lv.height.copy()
    q = T.plan(lv, O, [(-40, 20), (40, 28)], options("pr"))
    T.fit(edit.Stroke(lv), q.pieces, list(near.values()), options("pr"))
    X, Z = np.meshgrid(*[(np.arange(lv.n) - lv.n // 2) * lv.scale] * 2)
    inside = np.max([edit.polygon_distance(X, Z, k.outline) for k in near.values()], 0) > .1
    assert np.abs(lv.height - before)[inside].max() < .02 and (lv.height != before).any()
    assert any("existing" in t for t in T.plan(lv, O, [(0, -40), (0, 40)], options("pr")).notes)
    assert ob.Obj("trench_5m_v2", 0, 0, 0).name and W.base_name("Trench_15m_V1") == "trench_15m" and W.base_name("trench_house") is None
