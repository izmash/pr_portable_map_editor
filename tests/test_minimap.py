"""Minimapa: orientacja, poziomnice, siatka i zapis."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication

from bf2map import dds, level, minimap as mm

app = QGuiApplication.instance() or QGuiApplication([])


@pytest.fixture
def lv(tmp_path):
    return level.blank(tmp_path / "m", 257, 4.0, base=20.0)


def near(px, c, tol=40):
    return np.abs(px.astype(int) - np.array(c)).max() < tol


def test_flat_ground_on_a_contour_is_clean(lv):
    a = mm.topo(lv, mm.Scene(), mm.Style(size=512))
    assert np.ptp(a.reshape(-1, 3), axis=0).max() < 4 and near(a[256, 256], mm.PAPER)


def test_everything_lands_in_the_right_corner(lv):
    g = np.stack(np.meshgrid(np.arange(-450, -350, 5.0), np.arange(350, 450, 5.0)), -1).reshape(-1, 2)     # płn.-zach.
    s = mm.Scene(trees=np.column_stack([g, np.full(len(g), 4.0)]), fields=[g * (-1, 1)],                      # płn.-wsch.
                 houses=[np.array([[-420, -420], [-380, -420], [-380, -380], [-420, -380.0]])],               # płd.-zach.
                 roads=[("main", np.array([[300.0, -400], [500, -400]]), 12.0)])                               # płd.-wsch.
    a = mm.topo(lv, s, mm.Style(size=1024))
    at = lambda x, z: a[int(512 - z), int(x + 512)]
    assert near(at(-400, 400), mm.FOREST) and near(at(400, 400), mm.FIELD)
    assert near(at(-400, -400), (138, 138, 142)) and near(at(400, -400), (240, 156, 92))
    assert near(at(0, 0), mm.PAPER)


def test_contour_count_on_a_cone(lv):
    x = np.linspace(-512, 512, 257)
    lv.height[:] = 20 + np.clip(60 - np.hypot(*np.meshgrid(x, x)) / 6, 0, None)
    a = mm.contour_lines(mm._up(lv.height, 1024), 10, 1.5)[512, 512:]
    rows = np.flatnonzero((a[1:] > .4) & (a[:-1] <= .4))
    assert 5 <= len(rows) <= 6 and np.allclose(np.diff(rows), 60, atol=3)


def test_water_and_no_contours_in_it(lv):
    lv.height[:, :100] = 5
    lv.sea_level = 15
    a = mm.topo(lv, mm.Scene(), mm.Style(size=512, shade=0))
    assert near(a[200, 50], mm.WATER, 12) and near(a[200, 400], mm.PAPER, 12)


def test_grid_matches_pr(lv):
    a = mm.grid(np.full((2048, 2048, 3), 200, np.uint8), 2048)
    row = a[2040, :, 0].astype(int)
    dark = np.flatnonzero(row < 120)
    assert set(dark[np.r_[True, np.diff(dark) > 1]]) == {51 + 150 * i for i in range(14)}
    assert mm.cell_m(2048) == 150 and mm.cell_m(4096) == 300


@pytest.mark.parametrize("size", (1024, 2048))
def test_save_sizes(lv, tmp_path, size):
    (lv.path / "Editor").mkdir(parents=True, exist_ok=True)
    a = np.random.default_rng(1).integers(90, 110, (size, size, 3), np.uint8)
    a[: size // 2] //= 2
    mm.save(lv, a, a, level.Backup(tmp_path / "bk", lv.path))
    f = lv.path / "Hud/Minimap/ingameMap.dds"
    assert f.stat().st_size == 128 + size * size // 2
    assert dds.read(lv.path / "Hud/Minimap/commanderMap.dds").shape[:2] == (512, 512)
    b = dds.read(f)[..., :3].astype(int)
    assert b[: size // 2 - 8].mean() < 60 < 90 < b[size // 2 + 8:].mean()


def test_only_real_peaks():
    x = np.linspace(-512, 512, 1024)
    h = 20 + 40 * np.exp(-((x[None] - 150) ** 2 + (x[:, None] + 100) ** 2) / 9000)
    h[:, 100:140] = 8
    p = mm.peaks(h, 73, 4)
    assert len(p) == 1 and abs(p[0][0] - 412) < 12 and abs(p[0][1] - 662) < 12
