"""Dym i ogień: odczyt emiterów z moda i tor cząstek."""
from pathlib import Path

import numpy as np
import pytest
from conftest import MOD

from bf2map import effects as E, objects as ob


@pytest.fixture(scope="module")
def src():
    if not (MOD / "objects").is_dir():
        pytest.skip("brak plików Project Reality")
    return E.Source(ob.Library(MOD).load(Path(__file__).resolve().parents[1] / "pamiec" / "obiekty.json"))


def field(src, *names, pose=None):
    return E.Field(src, [(np.zeros((len(names), 6)) if pose is None else pose, np.arange(len(names)), list(names))])


NEAR = np.array([0.0, 5.0, -20.0])


def test_emitters_of_map_effects(src):
    for n in ("ambstat_chimneysmoke", "ambstat_onlysmoke", "ambstat_fire", "ambstat_mist", "ambstat_civwreck_burning"):
        assert src.emitters(n), n
    assert not src.emitters("cablepole") and not src.emitters("nie_ma_takiego")


def test_chimney_smoke_rises(src):
    a = field(src, "ambstat_chimneysmoke").frame(50.0, NEAR)
    assert 5 <= len(a) <= 14                               # 3 na sekundę, żyją 3-3,5 s
    assert 0 <= a["pos"][:, 1].min() and 2 < a["pos"][:, 1].max() < 9 and np.abs(a["pos"][:, [0, 2]]).max() < 3


def test_rotated_local_system_turns_gravity(src):
    """Słup dymu idzie w górę, a obrócone razem z emiterem ciążenie znosi go w bok zamiast ściągać na ziemię."""
    a = field(src, "ambstat_onlysmoke").frame(80.0, NEAR)
    p = a["pos"][np.argsort(a["pos"][:, 1])]
    assert p[0, 1] > -3 and p[-1, 1] > 15 and np.hypot(p[-1, 0], p[-1, 2]) > 8


def test_object_rotation_and_position(src):
    a = field(src, "ambstat_onlysmoke").frame(80.0, NEAR)["pos"]
    b = field(src, "ambstat_onlysmoke", pose=np.array([[100.0, 7, -30, 90, 0, 0]])).frame(80.0, NEAR + (100, 7, -30))["pos"]
    q = (b - (100, 7, -30)) @ ob.rotation(90, 0, 0)
    assert np.abs(np.sort(q, 0) - np.sort(a, 0)).max() < 0.01


def test_motion_is_smooth_and_repeatable(src):
    f = field(src, "ambstat_fire")
    a, b, c = f.frame(30.0, NEAR), f.frame(30.0, NEAR), f.frame(30.005, NEAR)
    assert (a == b).all() and abs(len(a) - len(c)) <= 4
    d = np.linalg.norm(a["pos"][:, None] - c["pos"][None], axis=2).min(1)
    assert np.median(d) < 0.1


def test_far_and_hidden_effects_are_skipped(src):
    f = field(src, "ambstat_chimneysmoke")
    assert not len(f.frame(1.0, np.array([0, 0, -9000.0])))
    back = np.array([[0, 0, -1.0, -20]])                    # płaszczyzna, za którą nic nie widać
    assert not len(f.visible(NEAR, back)) and len(f.visible(NEAR, -back))


def test_particle_limit_and_empty_map(src):
    n = 800
    f = E.Field(src, [(np.c_[np.arange(n) * 2.0, np.zeros((n, 5))], np.zeros(n, int), ["ambstat_fire"])])
    assert 1000 < len(f.frame(10.0, NEAR)) <= E.LIMIT
    e = field(src, "cablepole")
    assert e.n == 0 and not len(e.frame(1.0, NEAR))


def test_graph_and_distribution():
    assert E._poly(np.array([1.0, 2, 3, 4]), np.array([0.0])) == 1.0 and abs(E._poly(np.array([0, 0, -1.0, 0.5]), np.array([0.5]))[0]) < 1e-9
    assert E._span("CRD_UNIFORM/0.5/1") == (0.5, 1.0) and E._span("CRD_NONE/2/0/0") == (2.0, 2.0) and E._span(None) == (0.0, 0.0)
