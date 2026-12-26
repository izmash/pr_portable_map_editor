"""The estimate of what a map costs."""
from pathlib import Path

import numpy as np
import pytest

from bf2map import objects as ob, profiler as P
from bf2map.app import DEFAULT_MOD as MOD


def cost(name, draws=(4, 2, 1), until=(50, 100, 200), reach=400, tex=(), radius=5., tris=None, soldier=0):
    return P.Cost(name, [P.Part(tuple(draws), tuple(tris or [100 * d for d in draws]), tuple(until))], radius, reach, {Path(f"m/objects/{t[0]}"): t[1] for t in tex}, soldier)


class Fake:
    def __init__(self, *c):
        self.c = {q.name: q for q in c}

    def get(self, n):
        return self.c.get(n, P.Cost(n))


def test_versions_for_distance():
    a = cost("a")
    p = P.Profile(Fake(a), [("a", (0, 0, 0))], view=1000)
    at = lambda d: tuple(float(v[0]) for v in p.here((0, 0, -d)))
    assert [at(d) for d in (10, 70, 150, 399, 401)] == [(4, 400, 1), (2, 200, 1), (1, 100, 1), (1, 100, 1), (0, 0, 0)]
    assert P.Profile(Fake(a), [("a", (0, 0, 0))], view=120).here((0, 0, -150))[0][0] == 0           # view distance of the map
    two = P.Cost("b", [P.Part((4, 1), (9, 9), (50, 80)), P.Part((3, 2), (9, 9), (20, 80))], 5, 400)      # two meshes switch separately
    p = P.Profile(Fake(two), [("b", (0, 0, 0))])
    assert [p.here((0, 0, d))[0][0] for d in (10, 30, 60)] == [7, 6, 3]


def test_direction_and_heavy_place():
    p = P.Profile(Fake(cost("a"), cost("b", (9,), (50,))), [("a", (0, 0, 30)), ("b", (30, 0, 0)), ("missing", (0, 0, 0))])
    see = lambda yaw: {r.cost.name: float(n) for r, n in zip(p.rows, p.here((0, 0, 0), yaw)[0])}
    assert see(0) == {"a": 4, "b": 0} and see(90) == {"a": 0, "b": 9} and see(180) == {"a": 0, "b": 0} and see(None) == {"a": 4, "b": 9}
    many = P.Profile(Fake(cost("a")), [("a", (300 + i, 0, -200)) for i in range(20)])
    h = many.heat(512, 32)
    i, j = np.unravel_index(h.argmax(), h.shape)
    x, z = ((k + .5) / 32 * 1024 - 512 for k in (j, i))
    assert h.max() == 80 and abs(x - 310) < 70 and abs(z + 200) < 70 and h[-1, 0] == 0


def test_memory_and_hints():
    big = [("x/textures/big.dds", 5_000_000)]
    shared = [("common/textures/c.dds", 1_000_000)]
    a, b, c = cost("a", tex=big + shared), cost("b", (12,), (50,), tex=shared, tris=(900,)), cost("car", tex=[("vehicles/t.dds", 7_000_000)] + shared)
    p = P.Profile(Fake(a, b, c), [("a", (0, 0, 0))] + [("b", (i, 0, 0)) for i in range(9)], vehicles=["CAR"])
    assert p.memory() == (6_000_000, 7_000_000)
    r = {q.cost.name: q for q in p.rows}
    assert r["a"].own == 5_000_000 and "nothing else uses" in r["a"].hints[0] and [s.split()[0] for s in r["b"].hints] == ["12", "No"]
    assert p.rows[0].cost.name == "b" and p.rows[0].total == 108
    Q = {q.folder: q for q in p.palettes()}
    assert set(Q) == {"x", "common"} and Q["x"].hint and not Q["common"].hint


@pytest.mark.skipif(not (MOD / "objects").exists(), reason="PR is not installed")
def test_real_model():
    """citybuilding_4a, the example of the PR guide: seven materials in geom0 lod0 and about 6.3 MB of textures."""
    d = MOD / "objects/staticobjects/pr/citybuildings/citybuilding_4a"
    lib = ob.Library(MOD)
    lib._add(d, "/objects/staticobjects/pr/citybuildings/citybuilding_4a", {})
    c = P.Costs(lib, ob.Models(lib, MOD)).get("citybuilding_4a")
    print(c.materials, c.tris, c.lods, c.memory, c.reach, c.soldier, c.vehicle, c.parts)
    assert c.materials == 7 and c.lods > 1 and 3e6 < c.memory < 12e6 and c.soldier > 0 and not any("null_" in f.name for f in c.textures)
