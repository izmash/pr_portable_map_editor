"""Windy, bramy i przyciski: odczyt map PR, zapis bez szkód, zawiasy, siatki kolizji."""
import math
import re
from dataclasses import replace

import numpy as np
import pytest
from conftest import MOD

from bf2map import colmesh, level, mechanisms as me, objects as ob, staticmesh as sm

LEVELS = MOD / "levels"
pytestmark = pytest.mark.skipif(not LEVELS.exists(), reason="brak PR")
USED = "vadso_city", "fields_of_kassel", "op_barracuda", "omaha_beach", "battle_of_ia_drang", "korbach_offensive", "fallujah_west"


@pytest.fixture(scope="module")
def lib():
    from bf2map.ui_objects import CACHE
    return ob.Library(MOD).load(CACHE)


def read(n):
    return tuple((LEVELS / n / f).read_bytes().decode("latin-1") if (LEVELS / n / f).exists() else "" for f in (me.TEMPLATES, me.PLACES))


def test_vadso_lift_and_gate():
    g = me.parse(*read("vadso_city"))
    assert (len(g.movers), len(g.buttons)) == (17, 4)
    e = g.mover("TriggerableTarget_elevator")
    assert e.ride and abs(e.travel - 20.07) < .01 and abs(e.time - 20.07) < .01 and e.model == "xp1_controlbunker_elevator"
    # drzwi na dole ruszają dopiero, gdy winda stanie
    assert e.total < g.mover("TriggerableTarget_door1c").start < e.total + 1
    assert g.button("Triggerable_elevatorSwitch").targets == g.button("Triggerable_elevatorSwitch_0").targets
    assert g.need(g.button("Triggerable_gateOpner")) >= 14


def test_kassel_lever_turns():
    m = me.parse(*read("fields_of_kassel")).mover("TriggerableTarget_switch2")
    assert m.kind == me.TURN and abs(m.travel - 44.4) < .01 and abs(m.time - 2.96) < .01


@pytest.mark.parametrize("n", USED)
def test_changes_touch_only_what_changed(n):
    t = read(n)
    g = me.parse(*t)
    assert me.dump(*t, g, g) == t
    if not g.movers:
        return
    m = g.movers[-1]
    new = g.put(replace(m, pos=(1.0, 2.0, 3.0), speed=.77))
    u = me.dump(*t, g, new)
    for a, b in zip(t, u):
        d = [y for x, y in zip(a.split("\n"), b.split("\n")) if x != y]
        assert len(a.split("\n")) == len(b.split("\n")) and all("0.77" in q or "1/2/3" in q for q in d) and d, d
    # przycisk mniej, rzecz mniej: reszta bez zmian
    g2 = g.drop(m).drop(g.buttons[0])
    r = me.parse(*me.dump(*t, g, g2))
    assert r.movers == g2.movers and {b.name: b for b in r.buttons} == {b.name: b for b in g.drop(m).drop(g.buttons[0]).buttons}
    # nowe na końcu
    x = me.Mover("TriggerableTarget_nowa_1", "gate_boom", (5.0, 6.0, 7.0), pos2=(5.0, 9.0, 7.0), sound=me.SOUNDS["gate"])
    k = me.Button("Triggerable_nowy_1", (4.0, 6.0, 7.0), targets=(x.name, m.name), pause=5.0)
    u = me.dump(*t, g, g.put(x).put(k), run=lambda q: "run objects/gate_boom.con")
    r = me.parse(*u)
    assert r.mover(x.name) == x and r.button(k.name) == k and set(g.movers) < set(r.movers)
    T = u[0].replace("\r", "")
    assert T.index("run objects/gate_boom.con") < T.index("endIf") < T.index("create Triggerable Triggerable_nowy_1") < T.index("create TriggerableTarget ")


def test_shape_change_keeps_shared_sound():
    t = read("vadso_city")
    g = me.parse(*t)
    m = g.mover("TriggerableTarget_door1c")
    u = me.dump(*t, g, g.put(replace(m, ride=True)))
    assert "create Sound S_TriggerableTarget_door1c_Startup" in u[0] and me.parse(*u).mover(m.name).ride


@pytest.mark.parametrize("name,hinge,how,deg", (("bunker_door2", 0, 0, 90), ("bunker_door1", 1, 0, -90), ("gate_boom", 0, 1, 80), ("gate_boom", 1, 1, -70),
                                                ("bunker_door1", 2, 2, 60)))
@pytest.mark.parametrize("yaw", (0, 37, 170, -135))
def test_hinge_stays_put(lib, name, hinge, how, deg, yaw):
    b = lib.bounds(name)
    m = me.new_mover(me.Mech(), ob.Obj(name, 10, 20, 30, yaw), b)
    p = me.hinge(b, me.HINGES[hinge])
    m = me.turned(me.with_pivot(replace(m, kind=me.TURN, rot2=m.rot, pos2=m.pos), p), b, me.TURNS[how], deg)
    a, z = m.pose(0), m.pose(1)
    assert np.allclose(a.pos, (10, 20, 30), atol=.002) and abs(a.yaw - yaw) < 1e-6
    world = lambda o, q: np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ np.array(q)
    assert np.allclose(world(a, p), world(z, p), atol=.003) and abs(m.travel - abs(deg)) < .01
    mid = m.pose(.5)                                     # w połowie drogi połowa kąta, bez podskoków
    c = (np.trace(ob.rotation(a.yaw, a.pitch, a.roll).T @ ob.rotation(mid.yaw, mid.pitch, mid.roll)) - 1) / 2
    assert abs(math.degrees(math.acos(c)) - abs(deg) / 2) < .1
    h, d = me.turn_info(m, b)
    assert h == me.TURNS[how] and abs(d - deg) < .01 and me.hinge_name(b, m.pivot) == me.HINGES[hinge]


@pytest.mark.parametrize("name,want", (("gate_boom", "Barrier"), ("bunker_door1", "Sliding gate"), ("xp1_airtower_elevator", "Elevator"), ("w_gate_01", "Door or wicket gate")))
def test_presets(lib, name, want):
    b = lib.bounds(name)
    assert me.guess(b) == want
    for p in me.PRESETS:
        m = me.new_mover(me.Mech(), ob.Obj(name, 1, 2, 3, 25), b, p)
        assert m.travel > .5 and abs(m.time - me.PRESETS[p]["time"]) < .02 and np.allclose(m.pose(0).pos, (1, 2, 3), atol=.002)
        if p == "Barrier":                               # wolny koniec idzie w górę
            far = np.array(b[0]) + b[1] - np.array(m.pivot)
            y = lambda o: (np.array(o.pos) + ob.rotation(o.yaw, o.pitch, o.roll) @ far)[1]
            assert y(m.pose(1)) > y(m.pose(0)) + 1
        i, d = me.slide_info(m, b)
        if m.kind == me.MOVE:
            assert abs(d - m.travel) < .01 and i == me.PRESETS[p]["slide"]


def test_auto_close_timeline():
    m = me.Mover("a", "x", (0, 0, 0), pos2=(0, 4, 0), speed=2, start=1, wait=5, cycles=2)
    assert [m.at(t) for t in (0, 1, 2, 3, 8, 9, 10, 99)] == [0, 0, .5, 1, 1, .5, 0, 0] and m.total == 10


def test_collision_shift():
    f = next((MOD / "objects/staticobjects/common/com_objects/gate_boom").rglob("*.collisionmesh"))
    m = colmesh.load(f)
    assert colmesh.dump(m) == f.read_bytes()
    r = colmesh.parse(colmesh.dump(m.moved((1, 2, 3))))
    for a, b in zip((c for g in m.geoms for s in g for c in s), (c for g in r.geoms for s in g for c in s)):
        assert np.allclose(a.verts + (1, 2, 3), b.verts) and np.allclose(a.box + (1, 2, 3), b.box)
        if b.bsp:
            for n in b.bsp[1]:                           # płaszczyzny podziału dalej leżą na wierzchołkach
                assert np.abs(b.verts[:, n["flags"] & 3] - n["v"]).min() < 2e-3


def test_save_to_new_level(lib, tmp_path):
    lv = level.blank(tmp_path / "proba", 257, 2.0)
    (lv.path / "Editor").mkdir(parents=True)
    (lv.path / "Init.con").write_text("if v_arg1 == BF2Editor\nrun AmbientObjects.con BF2Editor\nelse\nrun AmbientObjects.con\nendIf\n")
    g = me.Mech()
    boom = me.new_mover(g, ob.Obj("gate_boom", 0, 21, 0, 30), lib.bounds("gate_boom"))
    g = g.put(boom)
    door = me.new_mover(g, ob.Obj("bunker_door1", 5, 22, 0), lib.bounds("bunker_door1"))
    g = g.put(replace(door, sound=me.SOUNDS["gate"]))
    g = g.put(me.new_button(g, (1, 21, 1), (boom.name, door.name), me.SOUNDS["button"]))
    text, new, notes = me.save(lv, lib, ("", ""), me.Mech(), g, level.Backup(tmp_path / "bk", lv.path))
    assert not notes, notes
    t, r = me.load(lv)
    assert t == text and r == new
    own = r.mover(boom.name).own
    assert own and not r.mover(door.name).own
    d = lv.path / me.FOLDER / own
    b = lib.bounds("gate_boom")
    s, c = sm.load(d / "Meshes" / f"{own}.staticmesh"), colmesh.load(d / "Meshes" / f"{own}.collisionmesh")
    assert np.allclose(s.geoms[0][0].bmin, np.array(b[0]) - boom.pivot, atol=1e-3)
    assert abs(s.geoms[0][0].bmin[2]) < .01 or abs(s.geoms[0][0].bmax[2]) < .01        # koniec szlabanu w punkcie obrotu
    l = s.geoms[0][0]                                    # kolizja leży tam, gdzie model
    assert all((q.verts.min(0) > l.bmin - .3).all() and (q.verts.max(0) < l.bmax + .3).all() for x in c.geoms for y in x for q in y)
    con = (d / f"{own}.con").read_text() + (d / f"{own}.tweak").read_text()
    assert "CollisionManager.createTemplate" in con and re.search(r"mapMaterial 0 metal 21", con) and "setCollisionMesh " + own in con
    assert (lv.path / "common/sound/gateOpening.ogg").exists() and "common_client.zip" in (lv.path / "ClientArchives.con").read_text()
    assert "objects_server.zip" in (lv.path / "serverarchives.con").read_text()
    i = (lv.path / "Init.con").read_text()
    assert i.count("run TriggerableTemplates.con") == 2 and i.count("TriggerableTemplates.con BF2Editor") == 1
    # po usunięciu szlabanu znika też kopia modelu, a drugi zapis niczego nie rusza
    text2, new2, _ = me.save(lv, lib, text, new, new.drop(new.mover(boom.name)), level.Backup(tmp_path / "bk", lv.path))
    assert not (d / f"{own}.con").exists() and me.load(lv)[1] == new2 and len(new2.buttons[0].targets) == 1
    assert me.save(lv, lib, text2, new2, new2, level.Backup(tmp_path / "bk", lv.path))[0] == text2


def test_check(lib):
    lv = level.blank(MOD / "x", 257, 2.0)
    g = me.Mech().put(me.new_mover(me.Mech(), ob.Obj("gate_boom", 0, 21, 0), lib.bounds("gate_boom"))).put(me.Button("Triggerable_a", (0, 0, 0)))
    T = " ".join(p.text for p in me.check(lv, lib, g))
    assert "no button triggers it" in T and "is not connected" in T
