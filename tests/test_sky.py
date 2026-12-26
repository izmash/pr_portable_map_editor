"""Niebo i woda: podmiana wartości, słońce, ustawienia z innej mapy."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import dds, newlevel, sky as sk

LEVELS = MOD / "levels"


@pytest.mark.parametrize("az,h", ((0, 45), (90, 20), (200, 65), (315, 5)))
def test_sun_round_trip(az, h):
    t = sk.set_sun(newlevel._SKY, az, h)
    a, b = sk.sun_angles(t)
    assert abs((a - az + 180) % 360 - 180) < .01 and abs(b - h) < .01
    assert sk.get(t, "Skydome.flareDirection") == sk.get(t, "Lightmanager.sunDirection")


def test_evening_sun_is_in_the_west():
    d = sk.nums(sk.set_sun(newlevel._SKY, 270, 10), "Lightmanager.sunDirection")
    assert d[0] > .9 and d[1] < 0           # światło biegnie na wschód i w dół
    assert sk.env(sk.set_sun(newlevel._SKY, 270, 10), newlevel._WATER)["sun_dir"][0] < -.9


def test_put_changes_only_one_value():
    if not LEVELS.exists():
        pytest.skip()
    t = (LEVELS / "operation_fading_reach" / "Sky.con").read_bytes().decode("latin-1")
    u = sk.put(t, "terrain.sunColor", (.5, .4, .3))
    diff = [(a, b) for a, b in zip(t.split("\n"), u.split("\n")) if a != b]
    assert [b.strip() for _, b in diff] == ["LightSettings.TerrainSunColor 0.5/0.4/0.3", "terrain.sunColor 0.5/0.4/0.3"]
    assert sk.put(t, "Renderer.fogColor", sk.get(t, "Renderer.fogColor")) == t


def test_adopt_from_every_map():
    if not LEVELS.exists():
        pytest.skip()
    own = (LEVELS / "operation_fading_reach" / "Sky.con").read_bytes().decode("latin-1")
    for f in LEVELS.glob("*/Sky.con"):
        o = f.read_bytes().decode("latin-1")
        t = sk.adopt(own, o, "operation_fading_reach")
        assert sk.get(t, "Renderer.fogColor") == sk.get(o, "Renderer.fogColor")
        assert "levels" not in t.lower().replace("levels/operation_fading_reach", "").replace("levels\\operation_fading_reach", ""), f
        assert sk.sun_angles(t) == sk.sun_angles(o) and sk.env(t, "")["fog"][1] > 0


def painted_sun(f):
    """(strona świata bez obrotu, wysokość) najjaśniejszej plamy tekstury nieba albo None, gdy słońca nie widać wyraźnie."""
    im = dds.read(f)[..., :3].mean(-1)
    k = max(im.shape[1] // 256, 1)
    im = im[:im.shape[0] // k * k, :im.shape[1] // k * k].reshape(im.shape[0] // k, k, -1, k).mean((1, 3))
    y, x = np.nonzero(im >= im.max() - 6)
    c = np.exp(2j * np.pi * (x + .5) / im.shape[1]).mean()
    if abs(c) < .97 or len(x) > .02 * im.size or im.max() < 225:
        return None
    return (168.75 - np.degrees(np.angle(c))) % 360, 90 * (1 - (y.mean() + .5) / im.shape[0])


def test_painted_sun_matches_light():
    """Wzór z shadera nieba: na mapach PR światło pada z miejsca, w którym na niebie namalowano słońce."""
    if not LEVELS.exists():
        pytest.skip()
    off, seen = [], {}
    for f in LEVELS.glob("*/Sky.con"):
        t = f.read_bytes().decode("latin-1")
        d = sk.dome(t, MOD, f.parent)
        if d:
            if d["sky"] not in seen:
                seen[d["sky"]] = painted_sun(d["sky"])
            if seen[d["sky"]]:
                a, h = sk.sun_angles(t)
                off.append((abs((seen[d["sky"]][0] + d["rot"] - a + 180) % 360 - 180), abs(seen[d["sky"]][1] - h)))
    off = np.array(off)
    assert len(off) > 25 and np.median(off[:, 0]) < 5 and np.median(off[:, 1]) < 6 and (off[:, 0] < 25).mean() > .85


def test_dome_reads_clouds_and_level_textures(tmp_path):
    for n in ("mod/common/textures/sky/a.dds", "mod/common/textures/cloud/c.dds", "map/own.dds"):
        (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / n).write_bytes(b"")
    mod, lvl = tmp_path / "mod", tmp_path / "map"
    t = "Skydome.skyTexture common\\textures\\sky\\a\nSkydome.domeRotation 40\nSkydome.hasCloudLayer 1\nSkydome.cloudTexture common\\textures\\cloud\\c\n"
    d = sk.dome(t, mod, lvl)
    assert d["sky"].name == "a.dds" and d["rot"] == 40 and [(c.name, w) for c, w in d["clouds"]] == [("c.dds", 1.0)]
    t2 = t + "Skydome.hasCloudLayer2 1\nSkydome.cloudTexture2 common\\textures\\cloud\\c\nSkydome.cloudLerpFactors 0.7/0.2\n"
    assert [w for _, w in sk.dome(t2, mod, lvl)["clouds"]] == [.7, .2]
    assert sk.dome("Skydome.skyTexture levels/map/own\n", mod, lvl)["sky"] == lvl / "own.dds"
    assert sk.dome("Skydome.skyTexture \n", mod, lvl) is None and sk.dome("Skydome.skyTexture x\\y\n", mod, lvl) is None


def test_pictures_of_every_sky_and_cloud():
    if not (MOD / "common").exists():
        pytest.skip()
    for sub, size in (("sky", (480, 135)), ("cloud", (420, 210))):
        L = [sk.picture(sk.texture(MOD, None, f"common/textures/{sub}/{n}"), size, sub == "cloud") for n in sk.textures(MOD, sub)]
        assert L and all(a.shape == (size[1], size[0], 3) for a in L) and len({a.tobytes() for a in L}) > len(L) * 0.7


def test_suffixes(tmp_path):
    for i, s in enumerate(("Woodland", "", "none")):
        (tmp_path / "levels" / str(i)).mkdir(parents=True)
        (tmp_path / "levels" / str(i) / "Init.con").write_text(f'texturemanager.customTextureSuffix "{s}"\n')
    d = tmp_path / "objects" / "a" / "textures"
    d.mkdir(parents=True)
    for n in ("x_c", "x_c_woodland", "y_woodland", "z", "Z_Woodland"):
        (d / f"{n}.dds").write_bytes(b"")
    assert sk.suffixes(tmp_path) == {"woodland": 2}             # y has no plain version, nothing ends with _none


def test_wind():
    assert sk.wind("rem nothing\r\n") is None
    s, a = sk.wind("windmanager.globalWindSpeed 0.15\r\nwindmanager.globalWinddirection -20/0/0\r\n")          # as on Dovre Winter
    assert abs(s - 3) < 1e-6 and a == 270
    t = sk.set_wind("run snow.con\r\nwindmanager.globalWindSpeed 2\r\n", (2.5, 90.0))
    assert t.startswith("run snow.con\r\nwindmanager.globalWindSpeed 2.5\r\n") and "globalWindDirection 1/0/0" in t
    s, a = sk.wind(t)
    assert s == 2.5 and abs(a - 90) < .01
    assert sk.set_wind(t, None) == "run snow.con\r\n"
    i = sk.hook_tmp("run Sky.con v_arg2\r\n")
    assert i.endswith("run tmp.con v_arg1\r\n") and sk.hook_tmp(i) == i
