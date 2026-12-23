"""Pusta mapa od zera i klucze obrazków roślin."""
import numpy as np

from bf2map import growth, level, newlevel
from bf2map.ui_plants import plant_key, plant_keys


def test_blank_ground_save_and_reload(tmp_path):
    lv = level.blank(tmp_path / "czysta", 257, 2.0, 50.0, 100.0)
    tex = np.zeros((8, 8, 3), np.uint8)
    tex[..., 0], tex[4:, :, 1] = 90, 200
    level.fill_ground(lv, 3, tex)
    lv.sea_level = 40
    assert (lv.weights[..., 3] == 255).all() and lv.weights.sum(-1).max() == 255
    assert (lv.mat == lv.layers[3].material_id).all()
    assert lv.color[4, 0].tolist() == [90, 200, 0] and lv.color[8, 5].tolist() == [90, 0, 0]
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "kopie")
    a = level.load(lv.path)
    assert np.abs(a.height - 50).max() < 0.01 and a.sea_level == 40
    assert (a.weights[..., 3] > 250).all()


def test_blank_without_texture(tmp_path):
    lv = level.blank(tmp_path / "czysta", 257, 1.0)
    level.fill_ground(lv, 2)
    assert (lv.color == lv.layers[2].color).all() and (lv.sec_color == lv.layers[2].color).all()


def test_plant_keys():
    m = growth.Mat("a", 1, [("x", {"geometry": "Fir"}), ("y", {"geometry": "fir"}), ("z", {"geometry": "birch"})])
    assert plant_keys("over", m) == [("over", "fir"), ("over", "birch")]
    a, b = ({"Mesh": "hexagon", "Texture": "t", "TerrainColorScale": s} for s in ("1", "0"))
    assert plant_key("under", a) != plant_key("under", b) and plant_key("under", a, "kassel") != plant_key("under", a)
