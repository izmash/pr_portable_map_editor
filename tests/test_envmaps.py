"""Places and pictures of reflections, compared with the ones BF2Editor made."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import envmaps as en, level, objects as ob

L = MOD / "levels" / "operation_fading_reach"


def test_file_like_bf2editor():
    f = L / "Envmaps" / "EnvMap0.dds"
    if not f.exists():
        pytest.skip("no map")
    a, b = en.cube([np.full((128, 128, 3), 40 * i, np.uint8) for i in range(6)]), f.read_bytes()
    assert len(a) == len(b) == en.BYTES
    h, g = (np.frombuffer(q[:128], "<u4") for q in (a, b))
    k = [i for i in range(32) if h[i] != g[i]]
    assert not k, [(i, hex(h[i]), hex(g[i])) for i in k]


def test_places(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2.0)
    P = np.array(en.places(lv, 100, 5))
    assert len(P) == 25 and np.abs(P[:, [0, 2]]).max() < lv.half
    assert np.allclose(P[:, 1] - np.maximum(lv.height_at(P[:, 0], P[:, 2]), lv.sea_level), 5, atol=.01)
    assert len(en.places(lv, 100, 5, [P[0], P[7]])) == 23                 # the places with one nearby stay as they are

    class Wall:                                                          # a big building in the middle of the map
        def inside(self, p):
            return abs(p[0]) < 5 and abs(p[2]) < 5
    Q = np.array(en.places(lv, 100, 5, (), Wall()))
    assert len(Q) == 25 and not any(Wall().inside(p) for p in Q) and (Q != P).any(1).sum() == 1


def test_objects_and_files(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2.0)
    lv.path.mkdir(exist_ok=True)
    pts = [(10.7, 5.2, -3.9), (-20.2, 6, 8)]
    new = [ob.Obj(en.NAME, *p) for p in pts]

    class Lib:
        templates = {}
    t = ob.dump(ob.Doc(), new, Lib())
    assert t.count("if v_arg1 == BF2Editor\nrem *** DefaultEnvMap") == 2 and t.lower().count("defaultenvmap.con") == 1
    d, objs = ob.parse(t)
    assert [o.pos for o in objs] == pts and en.missing(lv, objs) == 2
    assert ob.dump(d, objs, Lib()) == t
    assert "DefaultEnvMap ***" not in ob.dump(d, [], Lib()) and "BF2Editor\nendIf" not in ob.dump(d, [], Lib())
    bk = level.Backup(tmp_path / "bk", lv.path)
    en.write(lv, bk, pts, [b"a", b"b"])
    assert en.missing(lv, objs) == 0 and en.listed(lv).tolist() == [[10, 5, -4], [-21, 6, 8]]
    en.write(lv, bk, pts[:1], [b"c"])
    assert sorted(p.name for p in en.folder(lv).iterdir()) == ["EnvMap0.dds", "EnvironmentMapInfo.emi"] and en.missing(lv, objs) == 1
