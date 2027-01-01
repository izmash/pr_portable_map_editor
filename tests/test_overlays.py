"""Pictures laid over the terrain: their files, settings and alignment."""
import io
import json

import numpy as np
import pytest
from PIL import Image

from bf2map import overlays as V, release


def png(w=40, h=20, mode="RGB"):
    b = io.BytesIO()
    Image.new(mode, (w, h), (200, 30, 30) + (128,) * (mode == "RGBA")).save(b, "PNG")
    return b.getvalue()


def spot(o, u, v):
    """Where the point u, v (0-1 from the left and from the bottom) of the picture lies on the map."""
    r, t = o.axes()
    return np.array([o.x, o.z]) + r * (u - .5) * o.width + t * (v - .5) * o.height


def test_settings_and_copies_last(tmp_path):
    s = V.Store(tmp_path)
    o = s.put(1, "Old map 1944.PNG", png(), 2048)
    o.turn, o.strength, o.on = 12.5, .8, False
    s.save()
    assert (tmp_path / "Editor/tmp/overlay_2.png").read_bytes() == png() and o.shape == .5 and o.height == 1024
    t = V.Store(tmp_path)
    assert t.slots[1] == o and not t.slots[0].file and t.data(o.file) == png()
    t.put(1, "b.bmp", png(), 100)                                                       # another picture takes the place of the old one
    assert sorted(p.name for p in (tmp_path / "Editor/tmp").iterdir()) == ["overlay_2.bmp"]
    t.drop(1)
    assert not list((tmp_path / "Editor/tmp").iterdir()) and not (tmp_path / V.STATE_FILE).exists()


def test_a_new_map_writes_them_with_the_first_save(tmp_path):
    p = tmp_path / "my_map"
    s = V.Store(p, True)
    a = np.zeros((64, 64, 3), np.uint8)
    a[:8] = 250                                                                         # bright in the south
    s.keep_photo(a, a, 1024)
    s.put(2, "x.png", png(), 1024)
    assert not p.exists() and s.data(V.PHOTO) and s.slots[0].width == 1024 and not s.slots[0].on
    s.new = False
    s.save()
    assert sorted(q.name for q in (p / "Editor/tmp").iterdir()) == ["overlay_3.png", V.PHOTO, V.FAR_PHOTO]
    im = V.open_picture((p / "Editor/tmp" / V.PHOTO).read_bytes())
    assert im[-4:].mean() > 240 and im[:40].mean() < 5                                  # north at the top
    s.drop(0)
    assert (p / "Editor/tmp" / V.PHOTO).exists()                                        # the backup stays


@pytest.mark.parametrize("turn", [0, 30, -100])
def test_two_points_align_a_picture(turn):
    o = V.Overlay("a", width=900, shape=.7, x=40, z=-70, turn=turn)
    true = V.Overlay("a", width=1500, shape=.7, x=-210, z=333, turn=72)
    A, B = (.2, .3), (.85, .6)
    o.align((spot(o, *A), spot(o, *B)), (spot(true, *A), spot(true, *B)))
    assert np.allclose([o.x, o.z, o.width], [-210, 333, 1500], atol=1e-6) and abs(o.turn - 72) < 1e-6
    with pytest.raises(ValueError):
        o.align(((0, 0), (0, .5)), ((0, 0), (9, 9)))


def test_pictures_of_many_kinds(monkeypatch):
    assert V.open_picture(png(mode="RGBA")).shape == (20, 40, 4)
    monkeypatch.setattr(V, "LARGEST", 16)
    assert V.open_picture(png()).shape == (8, 16, 3)


def test_damaged_settings_do_not_stop_a_map(tmp_path):
    (tmp_path / "Editor").mkdir()
    (tmp_path / V.STATE_FILE).write_text("[{]")
    assert V.Store(tmp_path).problem
    (tmp_path / V.STATE_FILE).write_text(json.dumps([{"file": "../../evil.png", "width": 5, "later": 1}]))
    s = V.Store(tmp_path)
    assert s.slots[0].width == 5 and s.data("../../evil.png") is None                   # only files of Editor/tmp


def test_players_do_not_get_them():
    assert release.place("Editor/tmp/satellite.jpg") is None and release.place(V.STATE_FILE) is None
