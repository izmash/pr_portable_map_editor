"""Niebo i woda: podmiana wartości, słońce, ustawienia z innej mapy."""
import pytest
from conftest import MOD

from bf2map import newlevel, sky as sk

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
