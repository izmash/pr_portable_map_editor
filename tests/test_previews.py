"""Podgląd tekstur dróg i podziałka primary / secondary."""
import numpy as np
import pytest

from bf2map import roads, ui_preview, ui_roads

RED, BLUE = (200, 0, 0, 255), (0, 0, 200, 255)


def road(mirror):
    return roads.Template("t", 8, 1.0, "Tarmac", ("a", "b"), ((1, 1), (1, 1)), (mirror, 0))


def test_strip_draws_the_road_like_the_game():
    tex = np.zeros((8, 8, 4), np.uint8)
    tex[:, :4], tex[:, 4:] = RED, BLUE                      # lewa połowa tekstury czerwona, prawa niebieska
    a = ui_roads.strip(road(0), (tex, None), 90, 30)
    assert a.shape == (30, 90, 3) and a[8, 40, 0] > 150 and a[22, 40, 2] > 150
    b = ui_roads.strip(road(1), (tex, None), 90, 30)        # lustrzana: czerwone brzegi, niebieski środek
    assert b[4, 40, 0] > 150 and b[25, 40, 0] > 150 and b[15, 40, 2] > 150
    assert np.abs(b.astype(int) - b[::-1]).max() <= 2
    tex[..., 3] = 0
    assert np.abs(ui_roads.strip(road(0), (tex, None), 30, 30) - ui_roads.GROUND).max() < 1      # przezroczysta: sama ziemia
    assert ui_roads.strip(road(0), (None, None), 30, 30).std() > 0                                # brak pliku tekstury


@pytest.mark.parametrize("w", [512, 1024, 2048, 4096])
def test_ruler_hits_the_borders(w):
    for span, most in ((w, 8), (3 * w, 6)):
        s = ui_preview.tick_step(span, most)
        assert (w / 2) % s == 0 and 2 <= span / s <= most
