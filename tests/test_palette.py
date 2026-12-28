"""Paleta: zapisane kolory i malowanie detalu razem z jednolitym kolorem."""
from types import SimpleNamespace

import numpy as np

from bf2map import edit, ui_palette as up


def fake_level(n=64):
    w = np.zeros((n, n, 6), np.uint8)
    w[..., 1] = 255
    return SimpleNamespace(px=1.0, half=n / 2, n=n + 1, weights=w, mat=np.zeros((n + 1, n + 1), np.uint8), color=np.full((n, n, 3), 100, np.uint8), mark_px=lambda *a: None, update_materials=lambda *a: None)


def test_bad_entries_are_skipped():
    assert up.colors({}) == up.START and up.colors({"palette": "x"}) == up.START
    assert up.colors({"palette": []}) == []                     # pusta paleta użytkownika zostaje pusta
    assert up.colors({"palette": [[1, 2, 3], [1, 2], [1, 2, 300], "abc", None, [1.5, 2, 3]]}) == [(1, 2, 3)]
    assert len(up.colors({"palette": [[i, 0, 0] for i in range(99)]})) == up.LIMIT


def test_everywhere_puts_detail_and_flat_color_together():
    lv = fake_level()
    st = edit.Stroke(lv)
    mask = lambda X, Z: np.broadcast_to((X >= 0).astype(np.float32), (len(Z), len(X)))
    assert edit.paint_everywhere(st, mask, 1.0, 3, None, (10, 200, 30), block=20) == 50
    assert (lv.color[:, 32:] == (10, 200, 30)).all() and (lv.weights[:, 32:, 3] == 255).all()
    assert (lv.color[:, :32] == 100).all() and (lv.weights[:, :32, 1] == 255).all()


def test_flat_color_is_exact_whatever_the_dice(monkeypatch):
    """Just below 1 the random number used to round up to the next shade."""
    monkeypatch.setattr(edit, "_rng", type("R", (), {"random": lambda self, n, t: np.full(n, np.nextafter(np.float32(1), np.float32(0)), t)})())
    lv = fake_level()
    edit.paint_everywhere(edit.Stroke(lv), lambda X, Z: np.ones((len(Z), len(X)), np.float32), 1.0, 3, None, (10, 200, 255))
    assert (lv.color == (10, 200, 255)).all()


def test_weak_brush_reaches_the_exact_color(monkeypatch):
    monkeypatch.setattr(edit, "_rng", np.random.default_rng(1))      # losowe rozpraszanie, ale zawsze takie samo
    lv = fake_level()
    st = edit.Stroke(lv)
    for _ in range(1200):
        edit.paint(st, 0, 0, 10, .033, .9, 3, None, (62, 150, 255))
    assert (lv.color[28:36, 28:36] == (62, 150, 255)).all() and (lv.color[:4] == 100).all()
