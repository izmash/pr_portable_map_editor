"""The six ground slots: textures, what goes with them, and what is written to the map."""
import re

import pytest

from bf2map import level, newlevel, ui_ground


@pytest.fixture
def small(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2)
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "bk")
    return level.load(tmp_path / "m")


def con(lv):
    return (lv.path / "Editor/GroundProperties.con").read_text("latin-1")


def test_advice_follows_pr_maps_and_the_guides():
    assert len(ui_ground.usual()) > 90
    for name, d in ui_ground.usual().items():
        assert d["low"] in (0, 1, 2) and .5 < d["metres"] < 300 and (not d["material"] or d["material"] in level.MATERIALS), name
    assert ui_ground.advice("Detail_Rock09")["low"] == 2 and "mountains" in ui_ground.advice("detail_rock09")["colors"]
    assert ui_ground.advice("my_cliff_01")["material"] == "rock" and ui_ground.advice("new_tarmac")["low"] == 0 and ui_ground.advice("xyz")["material"] == "dirt"


def test_a_slot_gets_a_pair_of_textures(small, tmp_path):
    lv, before = small, con(small)
    lv.set_layer(4, "Detail_Rock06", "rock", 32, 2, "mountains", (32, 16))
    level.save(lv, tmp_path / "bk")
    t, new = con(lv), level.load(lv.path)
    l = new.layers[4]
    assert (l.detail_name, l.material, l.top_tiling, l.low_detail, l.plane_map, l.side_tiling) == ("Detail_Rock06", "rock", 32, 2, 1, (32.0, 16.0))
    assert l.color_texture.endswith("color\\mountains.dds") and new.layers[:4] == lv.layers[:4]
    same = lambda s: [q for q in s.splitlines() if not re.search(r"Set\w+ 4 ", q)]
    assert same(t) == same(before)


def test_only_the_colour_does_not_touch_the_game_files(small):
    small.dirty.clear()
    small.set_layer(1, color="grass01")
    assert small.dirty == {"slots"}
    small.set_layer(1, sides=False)
    assert "ground" in small.dirty and small.layers[1].plane_map == 0


def test_settings_a_map_does_not_name_are_added_only_to_the_changed_slot(small, tmp_path):
    f = small.path / "Editor/GroundProperties.con"
    f.write_text("\r\n".join(q for q in con(small).splitlines() if not re.search(r"SetPlaneMap|SetSideTiling|Set\w+ 5 ", q)), "latin-1", newline="")
    lv = level.load(small.path)
    lv.set_layer(0, sides=(20, 10))
    level.save(lv, tmp_path / "bk")
    t = con(lv)
    assert "SetSideTiling 0 20/10" in t and not re.search(r"Set(PlaneMap|SideTiling) [1-5] |Set\w+ 5 ", t) and level.load(lv.path).layers[0].side_tiling == (20.0, 10.0)
