"""Linie słupów z kablami i rurociągi: styki, długości, teren."""
import math

import numpy as np
import pytest
from conftest import MOD

from bf2map import level, objects as ob, pipes as P, wires as W


@pytest.fixture(scope="module")
def lib():
    if not (MOD / "objects").is_dir():
        pytest.skip("brak plików Project Reality")
    return ob.Library(MOD).load(level.ROOT / "pamiec" / "obiekty.json" if hasattr(level, "ROOT") else MOD.__class__(__file__).resolve().parents[1] / "pamiec" / "obiekty.json")


@pytest.fixture(scope="module")
def kit(lib):
    k = W.Kit(lib)
    if not k.cables("cables_v2"):
        pytest.skip("mod bez cables_v2")
    return k


def ground(tmp_path, kind):
    lv = level.blank(tmp_path / kind, 513, 2, 40, 160)
    a = (np.arange(513) - 256) * 2.0
    X, Z = np.meshgrid(a, a)
    lv.height[:] = {"flat": 40 + 0 * X, "slope": 60 + 0.12 * X, "hills": 60 + 6 * np.sin(X / 60) + 5 * np.cos(Z / 45)}[kind]
    return lv


def gaps(kit, poles, cables):
    """Dla każdego końca każdego drutu odległość do najbliższego mocowania."""
    M = np.concatenate([W.world(o, np.concatenate([kit.pole(o.name).mounts, kit.pole(o.name).side])) for o in poles])
    out = []
    for o in cables:
        c = kit._cable(o.name.lower())
        for e in (c.a, c.b):
            for w in c.wires:
                q = e.copy()
                q[2 if abs(c.b[0] - c.a[0]) > 1 else 0] += w
                out.append(np.linalg.norm(M - W.world(o, q)[0], axis=1).min())
    return np.array(out)


def test_cable_ends_and_lengths(kit):
    for f, n in (("cables_v2", 30), ("cable", 5)):
        for c in kit.cables(f):
            digits = c.name.split("_")[-1].replace("m", "").replace("-", ".") if f == "cables_v2" else c.name[5:-1]
            assert abs(c.length - float(digits)) < 0.15, c.name
        assert len(kit.cables(f)) >= n
    assert all(len(c.wires) == 3 for c in kit.cables("cables_v2_3x"))


@pytest.mark.parametrize("kind", ["flat", "slope", "hills"])
@pytest.mark.parametrize("pole", ["cablepole", "cablepole_v2", "cablepole_v2b_alt2"])
def test_new_line_hits_mounts(kit, tmp_path, kind, pole):
    lv = ground(tmp_path, kind)
    p = W.plan(kit, lv, [], [(-200, -40), (-60, -30), (60, 50), (200, 20)], pole)
    assert len(p.poles) >= 10 and not any("niedopasowane" in n for n in p.notes), p.notes
    assert gaps(kit, p.poles, p.cables).max() < 0.12
    for o in p.poles:                           # słupy stoją na ziemi
        assert abs(o.y - lv.height_at(o.x, o.z) - kit.pole(pole).lift) < 0.01


def test_straight_line_uses_triple_cable(kit, tmp_path):
    p = W.plan(kit, ground(tmp_path, "flat"), [], [(-200, 0), (-80, 0), (40, 0)], "cablepole_v2")
    assert len(p.poles) == 7 and {o.name for o in p.cables} == {"cables_v2_3x_40-0m_00deg"} and gaps(kit, p.poles, p.cables).max() < 0.08


def test_line_between_standing_poles(kit, tmp_path):
    lv = ground(tmp_path, "hills")
    objs = [ob.place(lv, "cablepole_v2", -150, 10, 90, 4.9), ob.place(lv, "cablepole_v2", 133, -20, 90, 4.9)]
    p = W.plan(kit, lv, objs, [(-148, 12), (131, -21)], "cablepole_v2")
    assert not p.moved and len(p.poles) >= 5 and gaps(kit, objs + p.poles, p.cables).max() < 0.13


def test_two_poles_without_matching_cable(kit, tmp_path):
    lv = ground(tmp_path, "flat")
    objs = [ob.place(lv, "cablepole", 0, 0, 0, 4.84), ob.place(lv, "cablepole", 0, 38, 0, 4.84)]
    p = W.plan(kit, lv, objs, [(0, 0), (0, 38)], "cablepole")
    assert not p.poles and list(p.moved) == [1] and p.notes and gaps(kit, [objs[0], p.moved[1]], p.cables).max() < 0.05
    busy = objs + [W.lay(kit.cables("cables_v2")[0], W.world(objs[1], kit.pole("cablepole").mounts)[0], np.array([0.44, 44.45, 50.0]))]
    p = W.plan(kit, lv, busy, [(0, 0), (0, 38)], "cablepole")
    assert not p.moved and "niedopasowane" in p.notes[0]      # na słupie wisi inny kabel, więc zostaje na miejscu


def test_insulators_found_in_unknown_pole(kit):
    for n in ("cablepole_v2", "cablepole_v2b"):               # zgadywanie zgadza się z tym, co wiadomo z map
        q = W.insulators(kit.lib, n)
        assert len(q) == 3 and np.abs(q - kit.pole(n).mounts).max() < 0.12
    assert all(kit.pole(n) for n in kit.names())


# ---------------------------------------------------------------- rury
def joints(key, objs):
    """Końce, do których nic nie dochodzi, i najgorszy styk pozostałych (odległość, załamanie)."""
    E = [(R @ np.array(q.pos, float) + o.pos, R @ np.array(q.dir, float), i) for i, o in enumerate(objs) for R in (ob.rotation(o.yaw, o.pitch, o.roll),)
         for q in P._ports(P.KINDS[key], o.name.lower()) or ()]
    free, gap, kink = 0, 0.0, 0.0
    for p, d, i in E:
        k = min(((np.linalg.norm(p - q), math.degrees(math.acos(np.clip(-d @ e, -1, 1)))) for q, e, j in E if j != i), default=(99, 0))
        if k[0] > 0.5:
            free += 1
        else:
            gap, kink = max(gap, k[0]), max(kink, k[1])
    return free, gap, kink


ROUTE = [(-210, -60), (-30, -50), (-40, 110), (150, 120), (240, 200)]


@pytest.mark.parametrize("kind", ["flat", "slope", "hills"])
@pytest.mark.parametrize("key", list(P.KINDS))
def test_pipes_join(lib, tmp_path, key, kind):
    if key not in P.available(lib):
        pytest.skip("mod bez tych rur")
    lv = ground(tmp_path, kind)
    p = P.plan(lib, lv, ROUTE, key)
    free, gap, kink = joints(key, p.pipes)
    assert free == 2 and gap < 0.02
    assert kink < P.KINDS[key].kink + (0.6 if kind != "hills" else 3), kink
    assert p.length > 500 and any("bend" in o.name or "curve" in o.name for o in p.pipes)
    A = np.array(p.axis)
    assert (A[:, 1] - lv.height_at(A[:, 0], A[:, 2]) > P.KINDS[key].height - 0.5).all()
    if key == "wpipe" and kind != "hills":
        assert len(p.supports) > 40
        for o in p.supports:
            assert abs(o.y - 0.42 - lv.height_at(o.x, o.z)) < 0.45


def test_turns_snap_to_available_bends():
    q = P.route("wpipe", [(0, 0), (50, 3), (60, 40)])
    assert [t for *_, t in q] == [0, -90] and abs(q[0][0] @ q[1][0]) < 1e-9
    assert [abs(t) for *_, t in P.route("pipeline", [(0, 0), (90, 0), (160, 80)])] == [0, 45]


def test_pipe_continues_from_open_end(lib, tmp_path):
    lv = ground(tmp_path, "slope")
    a = P.plan(lib, lv, [(-100, 0), (-20, 5)], "wpipe").pipes
    ends = P.open_ends(a, "wpipe")
    assert len(ends) == 2
    s = max(ends, key=lambda e: e[0][0])
    b = P.plan(lib, lv, [(-20, 5), (30, 9), (32, 60)], "wpipe", start=s)
    free, gap, kink = joints("wpipe", a + b.pipes)
    assert free == 2 and gap < 0.06 and kink < 6.5


def test_valve_and_level_pipe(lib, tmp_path):
    lv = ground(tmp_path, "slope")
    p = P.plan(lib, lv, [(-100, 0), (60, 0)], "wpipe", valve=40, follow=False)
    assert sum(o.name.lower() == "wpipe_valve" for o in p.pipes) >= 3 and joints("wpipe", p.pipes)[:2][0] == 2
    assert np.ptp([q[1] for q in p.axis]) < 1e-6 and joints("wpipe", p.pipes)[1] < 0.02
