"""Chodzenie jako żołnierz: prędkości, przeszkody, prześwity i prawdziwy budynek."""
import time
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import MOD

from bf2map import objects as ob, walk as W


def box(x0, x1, y0, y1, z0, z1):
    v = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)
    q = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
    return np.array([[v[a], v[b], v[c]] for a, b, c, d in q] + [[v[a], v[c], v[d]] for a, b, c, d in q])


def soldier(*boxes, height=lambda x, z: 0.0, sea=-1e9):
    w = W.World(height, sea, 500.0)
    if boxes:
        w.add(np.zeros((1, 3)), np.eye(3)[None], np.zeros(1), ["a"], lambda n: np.concatenate(boxes))
    s = W.Soldier(w, np.zeros(3))
    s.place(0, 0)
    return s


def go(s, sec, way=(0, 1), sprint=False, jump_at=None):
    t = top = 0.0
    while t < sec:
        if jump_at is not None and s.ground and s.pos[2] > jump_at:
            s.jump(s.speed(sprint) if any(way) else 0)
            jump_at = 1e9
        s.step(1 / 60, way, sprint)
        t += 1 / 60
        top = max(top, s.pos[1])
    return top


def test_speeds_and_eyes():
    for pose, sprint, v in ((0, False, 3.9), (0, True, 7.0), (1, True, 2.0), (2, False, 0.8)):
        s = soldier()
        s.set_pose(pose)
        go(s, 2, sprint=sprint)
        assert abs(s.pos[2] - 2 * v) < 0.15 and abs(s.eye[1] - W.EYE[pose]) < 0.01


def test_wall_stops_and_slides():
    s = soldier(box(-5, 5, 0, 3, 2, 2.2))
    go(s, 3, sprint=True)
    assert 1.7 < s.pos[2] < 1.76
    go(s, 1, (0.7, 0.7))
    assert s.pos[0] > 2 and s.pos[2] < 1.76               # sunie wzdłuż ściany


@pytest.mark.parametrize("width,passes", [(0.45, False), (0.56, True), (1.0, True)])
def test_door_width(width, passes):
    s = soldier(box(-5, -width / 2, 0, 3, 2, 2.2), box(width / 2, 5, 0, 3, 2, 2.2))
    go(s, 2)
    assert (s.pos[2] > 3) == passes


def test_low_gap():
    for gap, need in ((1.75, 0), (1.45, 1), (0.6, 2)):
        for pose in (0, 1, 2):
            s = soldier(box(-5, 5, gap, 3, 2, 2.6))
            s.set_pose(pose)
            go(s, 6)
            assert (s.pos[2] > 2.7) == (pose >= need), (gap, pose)
    s = soldier(box(-5, 5, 1.45, 3, -1, 1))
    s.pose = 1
    assert not s.set_pose(0) and s.pose == 1              # pod niskim stropem nie wstanie


@pytest.mark.parametrize("h,run,ok", [(1.3, False, True), (1.55, False, False), (1.55, True, True), (1.8, True, False)])
def test_jump_heights(h, run, ok):
    s = soldier(box(-5, 5, 0, h, 3, 40))
    go(s, 2.5, sprint=run, jump_at=1.9 if not run else 1.2)
    assert (abs(s.pos[1] - h) < 0.01) == ok


def test_stairs_ledge_and_slope():
    s = soldier(*(box(-1, 1, 0, 0.18 * (i + 1), 1 + 0.28 * i, 12) for i in range(10)))
    go(s, 2)
    assert abs(s.pos[1] - 1.8) < 0.01
    s = soldier(box(-5, 5, -0.2, 0, -5, 2), height=lambda x, z: -4.0)
    s.place(0, 0, 0.0)
    assert s.pos[1] == 0
    go(s, 3)
    assert s.pos[1] == -4.0                                # schodzi z krawędzi i spada na ziemię
    for deg, ok in ((40, True), (55, False)):
        s = soldier(height=lambda x, z, k=np.tan(np.radians(deg)): max(z - 1, 0) * k)
        go(s, 2)
        assert (s.pos[2] > 2) == ok


def test_swims():
    s = soldier(height=lambda x, z: -max(z - 1, 0) * 0.5, sea=0.0)
    go(s, 6)
    assert s.swim and abs(s.eye[1] - 0.17) < 0.02


@pytest.mark.skipif(not (MOD / "objects").exists(), reason="brak PR")
def test_real_house():
    from bf2map.ui_objects import CACHE
    lib = ob.Library(MOD).load(CACHE)
    w = W.World(lambda x, z: 0.0)
    T = w.of_object(lib, "mvr_kapelle")
    assert len(T) > 20
    lo, hi = T.min((0, 1)), T.max((0, 1))
    w.add(np.zeros((1, 3)), np.eye(3)[None], np.zeros(1), ["k"], lambda n: T)
    s, t, n = W.Soldier(w, np.zeros(3)), time.perf_counter(), 0
    for a in np.linspace(0, 2 * np.pi, 8, endpoint=False):          # z każdej strony: nie przechodzi przez ściany na wylot
        d = np.array([np.cos(a), np.sin(a)])
        s.place(*(-d * (np.abs([lo[0], lo[2], hi[0], hi[2]]).max() + 3)))
        for _ in range(240):
            s.step(1 / 60, d)
            n += 1
        assert np.isfinite(s.pos).all() and s.pos[1] < hi[1]
    assert (time.perf_counter() - t) / n < 0.008                    # mieści się w klatce
