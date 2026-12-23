"""Przezroczystość liści: rozpoznanie materiału i pomniejszone tekstury."""
import numpy as np
import pytest
from conftest import MOD

from bf2map import dds, objects as ob


def test_mips_keep_density_and_color():
    r = np.random.default_rng(1)
    img = np.zeros((128, 128, 4), np.uint8)
    img[..., :3] = 255                                      # białe tło, zielone liście na 20% powierzchni
    for y, x in r.integers(0, 124, (260, 2)):
        img[y:y + 4, x:x + 4] = (40, 120, 30, 255)
    want = (img[..., 3] > 64).mean()
    M = dds.leaf_mips(img, 0.25)
    assert [m.shape[:2] for m in M] == [(64, 64), (32, 32), (16, 16), (8, 8), (4, 4), (2, 2), (1, 1)]
    for m in M[:4]:
        assert abs((m[..., 3] > 64).mean() - want) < 0.08
        vis = m[m[..., 3] > 64][:, :3].mean(0)
        assert vis[1] > vis[0] and vis[0] < 110             # liście zostają zielone, bez białych obwódek
    assert [m.shape for m in dds.leaf_mips(np.full((8, 32, 4), 255, np.uint8), 0.25)][-1] == (1, 1, 4)


@pytest.mark.skipif(not (MOD / "objects").exists(), reason="brak PR")
def test_leaf_materials_are_found():
    from bf2map.ui_objects import CACHE
    lib = ob.Library(MOD).load(CACHE)
    m = ob.Models(lib, MOD)
    kinds = lambda n: {a for lod in m.load(n) for *_, a in lod}
    assert kinds("hedgerow_20m") == {ob.LEAF} and ob.LEAF in kinds("fir_mixed01_lod")
    assert kinds("tree_deciduous_2") == {ob.LEAF, 0}         # liście i nieprzezroczysty pień
    assert ob.LEAF not in kinds("t55wreck1")                 # alfa w teksturze wraku to połysk, a nie dziury
