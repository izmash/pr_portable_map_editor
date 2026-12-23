"""Ostre cięcie, okopy i kratery."""
import numpy as np
import pytest

from bf2map import digging as D, edit, level


@pytest.fixture
def lv(tmp_path):
    return level.blank(tmp_path / "m", 257, 2, 30, 100)


def test_carve_exact_depth_and_steep(lv):
    st, base = edit.Stroke(lv), lv.height.copy()
    for _ in range(3):                                      # powtórzenia nie pogłębiają
        D.carve(st, base, 0, 0, 4, 2.0)
    assert lv.height.min() == 28 and lv.height[128, 128:131].tolist() == [28, 28, 28] and lv.height[128, 131] == 30
    D.carve(st, base, 50, 0, 4, 1.5, up=True)
    assert lv.height.max() == 31.5


@pytest.mark.parametrize("pattern", D.PATTERNS)
@pytest.mark.parametrize("snap", (True, False))
def test_trench_is_continuous(lv, pattern, snap):
    y, x = np.mgrid[0:257, 0:257]
    lv.height[:] = 30 + 3 * np.sin(x / 40) + 2 * np.cos(y / 30)
    h = lv.height.copy()
    t = D.Trench(pattern, 2, 1.8, 0.6, snap=snap)
    st, pts = edit.Stroke(lv), [(-90, -31), (10, 7), (95, 60)]
    rect, boxes = D.trench(st, pts, t, 2, None)
    P = D.trench_path(pts, t, lv.scale)
    q = np.concatenate([a + (b - a) * np.linspace(0, 1, 40)[:, None] for a, b in zip(P[:-1], P[1:])])
    far = np.minimum(np.hypot(*(q - P[0]).T), np.hypot(*(q - P[-1]).T)) > 7
    g = np.clip((q + lv.half) / lv.scale, 0, 255)
    before = level.Level.height_at
    now = lv.height_at(*q.T)
    lv.height, new = h, lv.height
    dug = before(lv, *q.T) - now
    lv.height = new
    assert dug[far].min() > (1.0 if snap else 0.8), dug[far].min()              # nigdzie nie ma przerwy w dnie
    assert dug.max() < 2.6 and (lv.height - h).max() > 0.3 and rect and boxes
    hist = edit.History()
    hist.push(st)
    hist.undo().apply(True)
    assert (lv.height == h).all()


def test_one_sided_parapet(lv):
    D.trench(edit.Stroke(lv), [(-60, 0), (60, 0)], D.Trench("straight", 2, 1.8, 1.0, "left", rough=0))
    d = lv.height - 30
    assert d[129:, :].max() > 0.7 and d[:127, :].max() < 0.01                   # idąc na wschód, lewo to północ


def test_crater(lv):
    st = edit.Stroke(lv)
    D.crater(st, 0, 0, 8, D.Crater(), 2, None, 5)
    d = lv.height - 30
    assert -3.6 < d.min() < -2 and 0.3 < d.max() < 1.5 and abs(d[128, 128] - d.min()) < 0.8
    assert (lv.weights[512, 512] == [0, 0, 255, 0, 0, 0]).all() or lv.weights[512, 512, 2] > 200
    lv.height[:] = 30
    D.crater(st, 0, 0, 0.8, D.Crater(), 2, None, 5)                            # za mały na siatkę 2 m
    assert np.abs(lv.height - 30).max() < 0.05


def test_crater_brush_spacing(lv):
    b, st = D.CraterBrush(D.Crater(2, 5), 1.1, 3), edit.Stroke(lv)
    for x in range(-60, 61, 10):
        b.dab(st, x, 0, 30)
    c = np.array(b.done)
    assert len(c) > 25
    gap = np.hypot(*(c[:, None, :2] - c[None, :, :2]).transpose(2, 0, 1)) - (c[:, None, 2] + c[None, :, 2]) * 1.1
    assert gap[~np.eye(len(c), dtype=bool)].min() >= -1e-9
