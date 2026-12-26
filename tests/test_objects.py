"""Obiekty: plik, biblioteka, stawianie, budynki, kontrola."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import dds, edit, level, objects as O, staticmesh

LEVELS = MOD / "levels"


@pytest.fixture(scope="session")
def lib(tmp_path_factory):
    if not LEVELS.exists():
        pytest.skip("brak plików Project Reality")
    from pathlib import Path
    return O.Library(MOD).load(Path(__file__).resolve().parents[1] / "cache" / "objects.json")


@pytest.fixture
def lv(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2)
    y, x = np.mgrid[0:257, 0:257]
    lv.height[:] = 30 + 4 * np.sin(x / 30) + 3 * np.cos(y / 25)
    return lv


def test_rotation_inverse():
    rng = np.random.default_rng(1)
    for a in rng.uniform((-179, -80, -179), (179, 80, 179), (200, 3)):
        assert np.allclose(O.rotation(*O.angles(O.rotation(*a))), O.rotation(*a), atol=1e-9)


@pytest.mark.parametrize("m", ("operation_fading_reach", "fields_of_kassel", "adak"))
def test_file_is_kept_exactly(lib, m):
    f = LEVELS / m / "StaticObjects.con"
    if not f.exists():
        pytest.skip()
    t = f.read_bytes().decode("latin-1").replace("\r\n", "\n")
    d, objs = O.parse(t)
    assert len(objs) == t.lower().count("object.create ") and O.dump(d, objs, lib).rstrip() == t.rstrip()
    new = objs[1:]
    new[5] = new[5].moved(x=1.5, yaw=20)
    new.append(O.Obj("xp2_church_01", 1, 2, 3, 45))
    out = O.dump(d, new, lib)
    back = O.parse(out)[1]
    key = lambda o: (o.name, *o.pos, o.yaw, o.pitch, o.roll, o.layer)
    assert [key(o) for o in back] == [key(o) for o in new]
    assert out.lower().count("run /objects/staticobjects/america/buildings/xp2_church_01/xp2_church_01.con") == 1
    same = [l for l in t.split("\n") if l.startswith("Object.") and "osition" in l]
    assert len(set(same) - set(out.split("\n"))) <= 2            # zmienił się tylko usunięty i przesunięty


def test_library_knows_what_maps_use(lib):
    n = lib.by_level["operation_fading_reach"]
    lib.set_level(LEVELS / "operation_fading_reach")
    miss = [k for k in n if k not in lib.templates]
    assert len(miss) <= 6, miss
    nob = [k for k in n if k in lib.templates and lib.bounds(k) is None]
    assert len(nob) < 12, nob
    names = {t.name.lower() for t in lib.placeable()}
    assert len(names) > 3000 and sum(k in names for k in n) / len(n) > 0.97


def test_models_have_textures(lib):
    lib.set_level(LEVELS / "operation_fading_reach")
    M, bad = O.Models(lib, MOD, LEVELS / "operation_fading_reach"), []
    for k in list(lib.by_level["operation_fading_reach"])[:120]:
        for V, idx, names, _ in M.load(k)[0]:
            assert idx.max() < len(V) and np.isfinite(V).all()
            bad += [q for q in names if q and M.image(q) is None]
    assert len(set(bad)) < 8, set(bad)


def fence(lib):
    return next(k for k in ("bg_fence_wood_long", "mi_sandbags_12m_green", "xp2_church_01") if k in lib.templates)


@pytest.mark.parametrize("flip", (False, True))
def test_fence_touches_end_to_end(lib, lv, flip):
    n = "mi_sandbags_12m_green"
    lo, hi = lib.bounds(n)
    pts = [(-100, -80), (20, -30), (60, 90)]
    objs = O.along(lv, lib, n, pts, flip=flip)
    ends = []
    for o in objs:
        m = (lo + hi) / 2
        e = np.array([[lo[0], lib.base(n), m[2]], [hi[0], lib.base(n), m[2]]]) @ O.rotation(o.yaw, o.pitch, o.roll).T + o.pos
        assert np.abs(e[:, 1] - lv.height_at(e[:, 0], e[:, 2])).max() < 0.35
        ends.append(e[::-1] if flip else e)
    ends = np.array(ends)
    assert np.hypot(*(ends[1:, 0] - ends[:-1, 1])[:, [0, 2]].T).max() < 1.3
    assert np.hypot(ends[0, 0, 0] + 100, ends[0, 0, 2] + 80) < 1
    poles = O.along(lv, lib, n, pts, spacing=25)
    d = np.hypot(np.diff([o.x for o in poles]), np.diff([o.z for o in poles]))
    assert 20 < d.min() and d.max() < 28


def test_lean_follows_ground(lv):
    o = O.place(lv, "x", 33, 20, 70, lean=True, size=4)
    R = O.rotation(o.yaw, o.pitch, o.roll)
    for v in ((1.5, 0, 0), (0, 0, 1.5), (-1.5, 0, 0)):
        q = R @ v + o.pos
        assert abs(q[1] - lv.height_at(q[0], q[2])) < 0.06
    f = R @ (0, 0, 1)
    assert abs(np.degrees(np.arctan2(f[0], f[2])) - 70) < 0.5


def test_scatter_and_groups(lv):
    s = O.Scatter(np.zeros((0, 2)), 3)
    a = [o for x in (-20, 0, 20) for o in s.dab(lv, ["a", "b"], x, 0, 15, 3)]
    P = O.arrays(a)[:, [0, 2]]
    d = np.hypot(*(P[:, None] - P[None]).transpose(2, 0, 1)) + np.eye(len(P)) * 99
    assert len(a) > 30 and d.min() >= 3 and {o.name for o in a} == {"a", "b"}
    g = O.group_dump(lv, a[:5])
    c = (P[:5].min(0) + P[:5].max(0)) / 2
    b = O.group_place(lv, g, *c)
    assert np.allclose(O.arrays(b), O.arrays(a[:5]), atol=0.01)
    q = O.group_place(lv, g, 50, 50, 90)
    v0, v1 = P[1] - P[0], np.array([q[1].x - q[0].x, q[1].z - q[0].z])
    assert np.allclose(v1, [v0[1], -v0[0]], atol=0.01)           # 90 stopni zgodnie z zegarem: z -> x


def test_buildings_fit_outlines(lib, lv):
    pal = O.house_palette(lib, lib.by_level["fields_of_kassel"])
    assert len(pal) > 15, pal
    lo, hi = lib.bounds(pal[0])
    w, d, a = hi[0] - lo[0], hi[2] - lo[2], np.radians(33)
    R = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    P = np.array([[-w, -d], [w, -d], [w, d], [-w, d]]) / 2 @ R.T + (30, -40)
    out, skip = O.buildings(lv, lib, [P, np.array([[0, 0], [400, 0], [400, 3], [0, 3]])], pal)
    assert len(out) == 1 and skip == 1
    F = O.footprint(out[0], lib.bounds(out[0].name.lower()))
    assert np.allclose(F.mean(0), (30, -40), atol=0.1)
    dist = np.hypot(*(F[:, None] - P[None]).transpose(2, 0, 1)).min(1)
    assert dist.max() < max(w, d) * 0.25
    st = edit.Stroke(lv)
    O.flatten(st, out, lib)
    g = lv.height_at(*(F * 0.95 + F.mean(0) * 0.05).T)
    assert np.abs(g - out[0].y).max() < 0.25


def test_check_finds_planted_problems(lib, lv):
    n = "mi_sandbags_12m_green"
    good = O.place(lv, n, 0, 0, lean=True, size=10)
    objs = [good, good.moved(x=20, y=60), good.moved(x=-20, y=5), good.moved(), O.Obj("nie_ma", 0, 0, 0), good.moved(x=2000)]
    kinds = [(p.index, p.kind) for p in O.check(lv, lib, objs)]
    assert kinds == [(1, "Hangs in the air"), (2, "Buried"), (3, "Two in one place"), (4, "No template"), (5, "Outside the map")]


def test_dxt1(tmp_path):
    y, x = np.mgrid[0:256, 0:256]
    a = np.stack([x, y, 255 - x], -1).astype(np.uint8)
    a[100:140, 60:200] = (40, 90, 30)
    dds.write_dxt1(tmp_path / "a.dds", a)
    b = dds.read(tmp_path / "a.dds")
    assert (tmp_path / "a.dds").stat().st_size == 256 * 256 // 2 + 128
    assert np.abs(b[..., :3].astype(int) - a).mean() < 3


def test_library_load_can_be_stopped(tmp_path):
    """Przerwane wczytywanie nie zostawia niepełnej pamięci podręcznej."""
    (tmp_path / "objects" / "a").mkdir(parents=True)
    (tmp_path / "objects" / "a" / "a.con").write_text("ObjectTemplate.create SimpleObject a\n")
    (tmp_path / "levels").mkdir()
    cache = tmp_path / "c.json"
    with pytest.raises(InterruptedError):
        O.Library(tmp_path).load(cache, stop=lambda: True)
    assert not cache.exists()
    assert "a" in O.Library(tmp_path).load(cache).templates and cache.exists()


def test_object_stands_on_its_anchor(tmp_path, lv):
    (tmp_path / "wall.con").write_text("ObjectTemplate.create SimpleObject wall\nObjectTemplate.anchor 0/-2/0\ninclude wall.tweak\n"
                                       "ObjectTemplate.create SimpleObject wall_part\nObjectTemplate.anchor 0/-9/0\n")
    (tmp_path / "wall.tweak").write_text("ObjectTemplate.activeSafe SimpleObject wall\nObjectTemplate.anchorOffset 0/0.5/0\n")
    assert O.anchor(tmp_path / "wall.con", "Wall").tolist() == [0, -1.5, 0]
    assert O.anchor(tmp_path / "wall.con", "wall_part").tolist() == [0, -9, 0]
    lib = O.Library(tmp_path)
    lib.templates["wall"] = O.Tpl("wall", "simpleobject", str(tmp_path / "wall.con"), "/objects/staticobjects/wall")
    lib._bounds["wall"] = np.array([-5, -1.5, -0.2]), np.array([5, 1.5, 0.2])
    lv.height[:] = 30
    h = float(lv.height_at(3, 4))
    assert lib.base("WALL") == -1.5 and lib.base("nieznany") == 0
    assert abs(O.place(lv, "wall", 3, 4, base=lib.base("wall")).y - h - 1.5) < 1e-6
    row = O.along(lv, lib, "wall", [(-20, 0), (20, 0)])
    assert len(row) == 4 and all(abs(o.y - h - 1.5) < 1e-6 for o in row)
    lv.height += np.arange(lv.n, dtype=np.float32) * lv.scale * 0.2      # stok: dolna krawędź muru dalej leży na ziemi
    for o in O.along(lv, lib, "wall", [(-20, 0), (20, 0)]):
        q = o.pos + O.rotation(o.yaw, o.pitch, o.roll) @ np.array([0, -1.5, 0])
        assert abs(q[1] - float(lv.height_at(q[0], q[2]))) < 0.01 and abs(q[2]) < 0.01
    low = O.Obj("wall", 0, 0, 0).moved(x=3, z=4, y=float(lv.height_at(3, 4)))
    good = low.moved(y=O.rest(lv, low, lib.base("wall")))
    assert len(O.check(lv, lib, [low])) == 1 and not O.check(lv, lib, [good])
    for n, hangs in (("cables_v2_1x_40-0m", 0), ("cable100m_powerline", 0), ("cablepole", 1)):
        lib.templates[n], lib._bounds[n] = O.Tpl(n, "simpleobject", str(tmp_path / "x.con"), ""), lib._bounds["wall"]
        assert len(O.check(lv, lib, [O.Obj(n, 0, 0, 0).moved(x=3, z=4, y=90)])) == hangs, n


def test_vehicle_put_together(lib):
    """Seen from outside, with the turret, wheels and gun where the .con and .tweak place them."""
    tank = next(k for k in ("ru_tnk_t90", "us_tnk_m1a2") if k in lib.templates)
    (f, _, rig, _), *guns = lib.rig(tank)
    assert len(rig) > 15 and rig[0].tolist() == np.eye(4).tolist()
    m = staticmesh.load(f)
    assert len(m.geoms) == 3 and O.outside(m) is m.geoms[1]
    V = np.concatenate([v[i] for v, i, *_ in O.Models(lib, lib.mod).load(tank)[0]])
    lo, hi = V[:, :3].min(0), V[:, :3].max(0)
    assert 5.5 < hi[2] - lo[2] < 13 and 1.8 < hi[1] - lo[1] < 5 and abs(lo[0] + hi[0]) < 1, (lo, hi)      # symmetrical, nothing sticks out
    heli = "us_the_uh60"
    if heli in lib.templates:
        assert sum(r for *_, r in lib.rig(heli)) >= 2                            # both rotors, attached in the .tweak


def test_clipboard(lv, tmp_path):
    a = O.Obj("skrzynia", 10, float(lv.height_at(10, 5)) + 1.5, 5, 30, 10, -5, 2)
    b = O.Obj("plot", 16, float(lv.height_at(16, 9)), 9)
    t = O.clip_dump(lv, [a, b])
    objs, h = O.clip_load(t)
    assert objs == [a.moved(y=a.y), b.moved(y=b.y)] and len(h) == 3
    for follow in (True, False):
        p, q = O.clip_place(lv, objs, h, -40, 60, follow, lambda n: 0.0)
        assert np.allclose((q.x - p.x, q.z - p.z), (6, 4)) and np.allclose((p.x + q.x, p.z + q.z), (-80, 120), atol=2e-3)
        assert (p.yaw, p.pitch, p.roll, p.layer, p.src) == (30, 10, -5, 2, -1)
        if follow:
            assert abs(p.y - lv.height_at(p.x, p.z) - 1.5) < 3e-3 and abs(q.y - lv.height_at(q.x, q.z)) < 3e-3
        else:
            assert abs((q.y - p.y) - (b.y - a.y)) < 3e-3
    # na innej mapie wysokość nad ziemią zostaje
    hi = level.blank(tmp_path / "inna", 257, 2)
    hi.height[:] = 200
    assert np.allclose([o.y for o in O.clip_place(hi, objs, h, 0, 0, True, lambda n: 0.0)], (201.5, 200), atol=3e-3)
    # wprost z pliku .con: obiekt staje na ziemi
    raw, none = O.clip_load("Object.create dom\r\nObject.absolutePosition 1/900/2\r\nObject.layer 1\r\n")
    assert none is None and abs(O.clip_place(hi, raw, None, 5, 5, True, lambda n: -2.0)[0].y - 202) < 1e-3
    for junk in ("", "ala ma kota", "rem bf2map x y\n", "1.25"):
        assert O.clip_load(junk) == ([], None) or not O.clip_load(junk)[0]
        assert O.pose_load(junk) is None


def test_pose_from_clipboard(lv):
    assert O.pose_load("Object.absolutePosition 1.5/2/-3\nObject.rotation 45/0/-10\n") == ((1.5, 2, -3), (45, 0, -10))
    two = "Object.create a\nObject.absolutePosition 1/2/3\nObject.create b\nObject.absolutePosition 4/5/6\nObject.rotation 9/9/9\n"
    assert O.pose_load(two) == ((1, 2, 3), (0, 0, 0))
    assert O.pose_load("Object.absolutePosition abc") is None


def test_place_with_bank(lv):
    o = O.place(lv, "x", 3, 4, 20, 0.5, False, 2, -1.0, (90, 15))
    assert (o.yaw, o.pitch, o.roll) == (20, 90, 15) and abs(o.y - O.rest(lv, o, -1.0) - 0.5) < 2e-3
    flat, bank = O.place(lv, "x", 3, 4, 20, 0, True), O.place(lv, "x", 3, 4, 20, 0, True, bank=(0, 30))
    assert np.allclose(O.rotation(bank.yaw, bank.pitch, bank.roll), O.rotation(flat.yaw, flat.pitch, flat.roll) @ O.rotation(0, 0, 30), atol=1e-4)


def test_custom_texture_suffix(tmp_path):
    """Like the game: name_suffix.dds instead of name.dds, but only where it is there."""
    d = tmp_path / "objects" / "a" / "textures"
    d.mkdir(parents=True)
    for n in ("x_c", "x_c_snow", "y_c"):
        (d / f"{n}.dds").write_bytes(b"")
    m = O.Models(None, tmp_path)
    x, y = "Objects\\a\\textures\\X_c.dds", "objects/a/textures/y_c.dds"
    assert m.file(x).name.lower() == "x_c.dds" and m.file(x, "Snow").name == "x_c_snow.dds"
    assert m.file(y, "snow") == m.file(y) and m.file(x, "desert") == m.file(x) and m.file("objects/none.dds", "snow") is None
    from bf2map import roads
    assert roads.texture_file(tmp_path, "objects/a/textures/x_c", "snow").name == "x_c_snow.dds"
    assert roads.texture_file(tmp_path, "objects/a/textures/y_c", "snow").name == "y_c.dds"
