"""Baking of lightmaps: names, atlases, files, and light on a simple scene (needs a graphics card)."""
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from bf2map import bake, dds, level
from bf2map.level import Backup


def box(w, h, d):
    """A box standing on 0, every side in its own cell of the lightmap."""
    P, N, U, I = [], [], [], []
    for k, (n, a, b) in enumerate((((0, 1, 0), (1, 0, 0), (0, 0, 1)), ((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
                                   ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (1, 0, 0), (0, 1, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)))):
        n, a, b = map(np.array, (n, a, b))
        for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            P.append((n + s * a + t * b) * (w / 2, h / 2, d / 2) + (0, h / 2, 0)), N.append(n)
            U.append(((k % 3 + .5 + s * .4) / 3, (k // 3 + .5 + t * .4) / 2))
        I += [4 * k + q for q in (0, 1, 2, 0, 2, 3)]
    return np.float32(P), np.float32(N), np.float32(U), np.uint32(I)


def model(name, size, lm):
    p, n, u, i = box(*size)
    m = object.__new__(bake.Model)
    m.name, m.lit, m.geoms = name, True, [[bake.Lod((p, i), [], (p, n, u, i), (lm, lm))]]
    m.mid, m.radius = np.array([0, size[1] / 2, 0]), float(np.linalg.norm(size) / 2)
    return m


def ground(n=129, scale=2.0, sea=-100.0):
    h = np.full((n, n), 10.0, np.float32)
    half = (n - 1) * scale / 2
    return SimpleNamespace(name="Test", height=h, scale=scale, half=half, world=2 * half, n=n, secondary={}, sea_level=sea, color=np.zeros((512, 512, 3), np.uint8),
                           height_at=lambda x, z: np.full(np.broadcast(x, z).shape, 10.0))


def at(name, x, z, size=(10, 10, 10), lm=64):
    return bake.Thing(model(name, size, lm), np.float32([[1, 0, 0, x], [0, 1, 0, 10], [0, 0, 1, z]]))


def make(lv, stuff, sun=(1, 1, 0), **k):
    try:
        b = bake.Baker(lv, sun, None, bake.Options(size=512, sun_rays=4, sky_rays=48, ambient=0, **k), depth=2048)
    except Exception as e:
        pytest.skip(f"no graphics card: {e}")
    try:
        return b.run(stuff)
    finally:
        b.close()


def test_light_on_a_box():
    r = make(ground(), [at("house", 20.7, 0.0)])
    g, px = r.ground, lambda x, z: tuple(int((v + 128) * 2) for v in (z, x))
    assert r.ground.shape == (512, 512, 3) and abs(int(g[px(-60, 60)][1]) - 180) <= 2 and g[px(-60, 60)][2] > 245      # open ground: the sine of 45°, the whole sky
    assert g[px(10, 0)][1] == 0 and g[px(31, 0)][1] > 175                              # shadow away from the sun, light on the other side
    assert g[px(0, 0)][1] > 175 and 60 < g[px(14, 0)][2] < 200                         # the shadow is as long as the box is high; the sky is half hidden at the wall
    assert g[..., 0].max() == 0
    a = r.atlases[0]
    assert r.keys == ["house=00=20=10=0"] and r.sizes == [(64, 64)]
    side = lambda k: a[(32 * (k // 3) + 8):(32 * (k // 3) + 24), (64 * (k % 3) // 3 + 6):(64 * (k % 3) // 3 + 15)].reshape(-1, 3).mean(0)
    top, sunny, dark, across, under = side(0), side(1), side(2), side(3), side(5)
    assert top[1] > 250 and top[2] > 245 and sunny[1] > 250 and 100 < sunny[2] < 155 and dark[1] < 2 and across[1] < 5 and under.max() < 5


def test_shadow_of_a_neighbour_and_water():
    lv = ground(sea=11.5)
    r = make(lv, [at("low", 0.0, 0.0, (6, 4, 6)), at("tall", 12.0, 0.0, (4, 30, 20))])
    i = r.keys.index("low=00=0=10=0")
    s, x, y = r.at[i]
    assert r.atlases[s][y + 8:y + 24, x + 6:x + 15, 1].max() < 5                        # the roof lies in the shadow
    assert abs(int(r.ground[5, 5, 0]) - 127) <= 1 and abs(int(r.ground[5, 5, 1]) - 180) <= 2      # 1.5 m of water, light counted on its surface


def test_objects_of_one_mode():
    """They get shadows of what stands in all modes, but throw them only on objects of the same mode."""
    low, tall, wall = at("low", 0.0, 0.0, (6, 4, 6)), at("tall", 12.0, 0.0, (4, 30, 20)), at("wall", 0.0, 30.0, (4, 4, 4))
    near, big = at("near", 12.0, 30.0, (4, 30, 20)), at("mine", 0.0, 36.5, (3, 3, 3))
    near.only, big.only = "aas32", "aas32"
    r = make(ground(), [low, tall, wall, near, big])
    roof = lambda n: next(r.atlases[s][y + 8:y + 24, x + 6:x + 15, 1].mean() for k, (s, x, y) in zip(r.keys, r.at) if k.startswith(n + "="))
    assert roof("low") < 5 and roof("wall") > 250 and roof("mine") < 5 and roof("near") > 250
    assert r.ground[int((128 + 30) * 2), int((128 + 6) * 2), 1] > 175 and r.ground[256, int((128 + 6) * 2), 1] == 0


def test_two_in_one_place_share_a_picture_and_night():
    r = make(ground(), [at("a", 5.2, 5.2), at("a", 5.4, 5.3), at("a", -5.2, 5.2)], sun=(1, -.2, 0))
    assert r.keys == ["a=00=5=10=5", "a=00=-5=10=5"] and r.ground[..., 1].max() == 0 and r.ground[..., 2].max() > 245


def test_sizes_follow_the_surface():
    big, tiny, o = bake.Lod(None, [], None, (512, 512), 600.0), bake.Lod(None, [], None, (512, 512), 2.0), bake.Options(shrink=0, fine=.1)
    assert big.small(o, 0) == (256, 256) and tiny.small(o, 0) == (16, 16) and tiny.small(bake.Options(shrink=0, fine=.001), 0) == (512, 512)
    assert big.small(bake.Options(shrink=4), 0) == (128, 128) and bake.Lod(None, [], None, (64, 8), 1.0).small(bake.Options(shrink=4), 0) == (16, 8)
    T = [at(f"t{i}", i * 3., 0.) for i in range(9)] + [at("t0", .3, 0.)]
    assert bake.plan(T, bake.Options(shrink=1)) == 1 and [bake.plan(T * 1, bake.Options(shrink=0, fine=f)) for f in (.01, 1)] == [1, 1]


def test_very_small_pictures():
    r = make(ground(), [at("a", 0.5, 0.5, lm=4), at("b", 30.5, 0.5, lm=16)])
    s, x, y = r.at[r.keys.index("b=00=30=10=0")]
    assert sorted(r.sizes) == [(4, 4), (16, 16)] and r.atlases[s][y:y + 16, x:x + 16, 1].max() > 250


def test_pack():
    rng = np.random.default_rng(1)
    S = [(2 ** int(a), 2 ** int(b)) for a, b in rng.integers(3, 10, (700, 2))]
    at_, n = bake.pack(S)
    M = np.zeros((n, bake.ATLAS // 8, bake.ATLAS // 8), int)
    for (s, x, y), (w, h) in zip(at_, S):
        assert x % 8 == y % 8 == 0 and x + w <= bake.ATLAS and y + h <= bake.ATLAS
        M[s, y // 8:(y + h) // 8, x // 8:(x + w) // 8] += 1
    assert M.max() == 1 and n <= -(-sum(w * h for w, h in S) // bake.ATLAS ** 2) + 1 and bake.pack([]) == ([], 0)


def test_files(tmp_path):
    lv = tmp_path / "Test"
    d = lv / "Lightmaps" / "Objects"
    d.mkdir(parents=True)
    for n in ("LightmapAtlas0.dds", "LightmapAtlas7.dds", "house=00=1=2=-3.dds", "notes.txt"):
        (d / n).write_bytes(b"old")
    r = bake.Result("Test", 2, 64, np.zeros((128, 128, 3), np.uint8))
    r.ground[:48, 64:, 1] = 200                                                          # south-east tile
    r.keys, r.sizes = ["house=00=1=2=-3", "house=01=1=2=-3"], [(64, 32), (16, 16)]
    r.at, n = bake.pack(r.sizes)
    r.atlases = [np.zeros((bake.ATLAS, bake.ATLAS, 3), np.uint8) for _ in range(n)]
    r.atlases[0][:32, :64, 1:] = 255, 128
    bk = Backup(tmp_path / "backups", lv)
    assert bake.write(lv, bk, r.files()) == 4 + 1 + 1
    assert sorted(f.name for f in d.iterdir()) == ["LightmapAtlas.tai", "LightmapAtlas0.dds", "notes.txt"]
    assert sorted(f.name for f in bk.dir.rglob("*.dds")) == ["LightmapAtlas0.dds", "LightmapAtlas7.dds", "house=00=1=2=-3.dds"]
    assert not list(lv.rglob("*.new"))
    t = (lv / "Lightmaps" / "tx01x00.dds").read_bytes()
    assert t[84:88] == b"DXT1" and t[28] == 7 and abs(int(dds.read(lv / "Lightmaps" / "tx01x00.dds")[9, 9, 1]) - 200) < 5
    assert "levels/test/lightmaps/objects/house=00=1=2=-3.dds\t\tlevels/test/lightmaps/objects/LightmapAtlas0.dds, 0, 0, 0, 0.03125, 0.015625\r\n" in (d / "LightmapAtlas.tai").read_bytes().decode()
    q = bake.read(lv)
    assert set(q.where) == {("house", 0, 1, 2, -3), ("house", 1, 1, 2, -3)} and q.where == bake.shown(r).where
    k = q.ground.shape[0]
    assert q.ground[k // 4, k * 3 // 4, 0] > 190 and q.ground[k * 3 // 4, k // 4, 0] == 0 and abs(int(q.sheets[0, 9, 9, 1]) - 128) < 8
    r.keys, r.atlases = [], []                                                           # terrain alone leaves objects as they are
    assert bake.write(lv, bk, r.files()) == 4 and (d / "LightmapAtlas.tai").exists()
    assert bake.read(tmp_path) is None


def test_plain_water_makes_a_small_file(tmp_path):
    r = bake.Result("Sea", 2, 256, np.full((512, 512, 3), (255, 180, 250), np.uint8))
    r.ground[300, 300] = 0
    F = r.files()
    assert sorted(len(b) for b in F.values()) == [128 + 32 + 8 * 3] * 3 + [128 + 43704]      # 8 x 8 with four sizes, as in the guide
    lv = tmp_path / "Sea"
    bake.write(lv, Backup(tmp_path / "b", lv), F)
    g = bake.read(lv).ground
    assert np.abs(g[5, 5].astype(int) - (180, 250, 255)).max() < 6 and np.abs(g[-5, -5].astype(int) - (180, 250, 255)).max() < 6


def test_padding():
    a, on = np.zeros((64, 64, 2), np.float32), np.zeros((64, 64), bool)
    a[20:28, 20:28], on[20:28, 20:28] = (.5, .25), True
    b, full = bake.pad(a, on)
    assert np.allclose(b[full], (.5, .25)) and full[16:32, 16:32].all() and not full[48:].any()


def test_sun_and_water_settings():
    lv = ground(sea=11.5)
    r = make(lv, [], sun=(1, .5, 0), strength=2.0, clear=6.0)
    assert abs(int(r.ground[9, 9, 0]) - 64) <= 1 and abs(int(r.ground[9, 9, 1]) - 228) <= 2


def test_process_ends_with_the_editor(tmp_path):
    """The baking process stops when the program that started it is gone."""
    import pickle, subprocess, sys, time
    (tmp_path / "job").write_bytes(pickle.dumps({}))
    root = Path(bake.__file__).resolve().parents[1]
    code = "import sys, time; from pathlib import Path; from bf2map import bake; bake.work = lambda j, say: time.sleep(60); bake.main(Path(sys.argv[1]))"
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], cwd=root, stdin=subprocess.PIPE)
    time.sleep(2)
    assert p.poll() is None
    p.stdin.close()
    assert p.wait(10) == 1 and not (tmp_path / "job").exists()


def test_lamps(tmp_path):
    """A lamp lights what faces it, less with the square of the distance, not behind a wall. The channel is red."""
    from bf2map import lamps
    con = "ObjectTemplate.create Bundle post\r\nObjectTemplate.addTemplate bulb\r\nObjectTemplate.setPosition 0/3/0\r\nObjectTemplate.create LightSource bulb\r\n"
    (tmp_path / "post.con").write_text(con), (tmp_path / "post.tweak").write_text("ObjectTemplate.activeSafe LightSource bulb\nObjectTemplate.attenuationRange1 4\nObjectTemplate.attenuationRange2 5\nObjectTemplate.color 1/1/0.5\n")

    class Lib:
        templates = {"post": bake.ob.Tpl("post", "bundle", str(tmp_path / "post.con"), "")}
    L = lamps.Finder(Lib()).lamps([bake.ob.Obj("post", 10.0, 7.0, 5.0, yaw=90)])
    assert len(L) == 1 and np.allclose(L[0].at, (10, 10, 5)) and L[0].source.reach == (4, 5) and L[0].source.glow() == (2.0, 10.0)
    floor, far, wall = at("floor", 0.0, 0.0, (4, 1, 4)), at("far", 30.0, 0.0, (4, 1, 4)), at("wall", 2.6, 0.0, (.2, 9, 8))
    hid = at("hid", 6.0, 0.0, (4, 1, 4))

    def red(things, name, at_=(0.0, 15.0, 0.0)):
        lv = ground()
        b = bake.Baker(lv, (0, 1, 0), None, bake.Options(size=64, sun_rays=1, sky_rays=8, around=False))
        b.lamps = [lamps.Lamp(at_, lamps.Source((4, 5)))]
        r = b.run(things)
        s, x, y = next(p for k, p in zip(r.keys, r.at) if k.startswith(name + "="))
        w, h = r.sizes[0]
        return r.atlases[s][y:y + h, x:x + w, 0].astype(float), r
    a, r = red([floor, far, wall, hid], "floor")
    assert 200 > a.max() > 30 and (a < 1).any()                       # 4 m under the lamp: 255 / 4, sides away from it stay dark
    assert red([floor, far, wall, hid], "far")[0].max() < 1 and red([hid], "hid")[0].max() > 8 and red([wall, hid], "hid")[0].max() < 2
    assert r.ground[..., 0].max() == 0


def test_depth_under_an_object_of_water():
    t = at("pool", 0.5, 0.5, (20, 2, 20))                             # its top lies 2 m above the ground
    l = t.model.geoms[0][0]
    l.water = ((0, len(l.face[3])),)
    r = make(ground(), [t], clear=4.0, around=False)
    s, x, y = r.at[0]
    w, h = r.sizes[0]
    assert abs(int(r.atlases[s][y:y + h, x:x + w, 0].max()) - 128) <= 3


def test_surroundings(tmp_path):
    from bf2map import around
    lv = ground()
    n = 33
    lv.secondary = {k: np.full((n, n), 10.0, np.float32) for k in level.SECONDARY}
    lv.sec_height = None
    lv.secondary["R1"][:, 12:16] = 60                                 # a ridge east of the map, the sun low in the west
    r = make(lv, [], sun=(-1, 1, 0))
    m = r.around[bake.AROUND + 256]                                   # a row through the middle, from west to east
    k = bake.AROUND
    assert m.shape == (3 * k, 3) and m[k:2 * k].max() == 0 and abs(int(m[200, 1]) - 180) <= 2
    e = lambda x: 2 * k + int(x / lv.world * k)
    ridge = lv.world / 32 * 15
    assert m[e(ridge + lv.world / 32 + 25), 1] < 10 and m[e(lv.world - 5), 1] > 170
    F = r.files()
    assert sum(f.startswith("Editor/Lightmaps/tx_s") for f in F) == 8 and len(F["Editor/Lightmaps/tx_s0.dds"]) == 128 + k * k * 4
    bake.write(tmp_path / "M", Backup(tmp_path / "b", tmp_path / "M"), F)
    got = bake.read(tmp_path / "M").around
    assert np.abs(got[k + 256, :k].astype(int) - m[:k, 1:]).max() <= 1 and around.side(lv) == n


def test_directions():
    s = bake.dome(96)
    assert np.allclose(np.linalg.norm(s, axis=1), 1) and s[:, 1].min() > 0 and np.abs(s.mean(0)[[0, 2]]).max() < .03
    d = np.array([.6, .8, 0])
    c = bake.cone(d, 2, 16)
    assert np.degrees(np.arccos(np.clip(c @ d, -1, 1))).max() < 1.01 and np.linalg.norm(c.mean(0) - d) < .01


PR = Path(r"C:\Program Files (x86)\Project Reality\Project Reality BF2\mods\pr_repo\levels\muttrah_city_2\Lightmaps\Objects\LightmapAtlas.tai")


@pytest.mark.skipif(not PR.exists(), reason="no game")
def test_list_reads_like_the_one_from_bf2editor():
    line = re.compile(r"^levels/[\w]+/lightmaps/objects/[^\s/]+=\d\d=-?\d+=-?\d+=-?\d+\.dds\t\tlevels/\w+/lightmaps/objects/LightmapAtlas\d+\.dds, \d+(, [\d.e-]+){4}$", re.I)
    theirs = [q for q in PR.read_text("latin-1").splitlines() if q and not q.startswith("#")]
    ours = [q for q in bake.listing("Muttrah_City_2", ["a=00=1=2=3"], [(0, 128, 0)], [(64, 64)]).splitlines() if q and not q.startswith("#")]
    assert line.match(theirs[0]) and line.match(ours[0])


def askew(depth):
    """A bank or a ditch running askew to the grid, so that the cells on it are twisted."""
    lv = ground(65, 2.0)
    x = (np.arange(65) - 32) * 2.0
    X, Z = np.meshgrid(x, x)
    return lv, (10 + depth * np.clip(1 - np.abs(X * np.cos(.8) - Z * np.sin(.8)) / 4, 0, 1)).astype(np.float32)


@pytest.mark.parametrize("depth", [1.6, -1.6])
def test_twisted_ground_throws_no_spots_on_itself(depth):
    lv, h = askew(depth)
    lv.height = h
    g = make(lv, [], sun=(.5, .7, .3)).ground[150:-150, 150:-150]
    assert g[..., 1].min() > 90 and g[..., 2].min() > 225


def test_no_dark_line_beside_a_thin_wall():
    c, s = np.cos(.8), np.sin(.8)
    m = np.float32([[c, 0, s, 0], [0, 1, 0, 10], [-s, 0, c, 0]])
    b = make(ground(), [bake.Thing(model("wall", (.4, 3, 60), 64), m)], sun=(0, 1, .01)).ground[226:286, 226:286, 2]
    assert 75 < b.min() and b[30, 30] < 200                                             # half of the sky, but not black under the wall


def test_ground_deep_inside_stays_dark():
    a = np.full((20, 20, 3), 200, np.uint8)
    a[5:15, 5:15] = 0, 0, 100
    bake.unbury(a, .4)
    assert (a[5:7, 5:15, 1:] == 200).all() and (a[7:13, 7:13, 2] == 100).all() and (a[7:13, 7:13, 1] == 0).all() and (a[5:15, 5:15, 0] == 0).all()
