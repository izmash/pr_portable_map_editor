"""Dźwięki: zapis zmienia tylko to, co trzeba."""
import re

import numpy as np
import pytest
from conftest import MOD

from bf2map import level, sounds as sd

L = sorted((MOD / "levels").glob("*/AmbientObjects.con")) if (MOD / "levels").exists() else []


def lines(t):
    return t.replace("\r", "").split("\n")


@pytest.mark.skipif(not L, reason="brak PR")
def test_every_pr_map():
    total = 0
    for f in L:
        t = f.read_bytes().decode("latin-1")
        S = sd.parse(t)
        total += len(S)
        assert sd.dump(t, S) == t
        if len(S) < 2:
            continue
        i = next((i for i, s in enumerate(S) if s.pos), None)
        if i is None:
            continue
        # przesunięcie i nowa głośność
        n = sd.moved(S[i], pos=(1.0, 2.0, 3.0), volume=.123)
        u = sd.dump(t, S[:i] + [n] + S[i + 1:])
        d = [b for a, b in zip(lines(t), lines(u)) if a != b]
        assert len(lines(t)) == len(lines(u)) and len(d) <= 3 * t.count(f"create Sound {S[i].name}") and all("1.000/2.000/3.000" in q or "0.123" in q for q in d), (f, d)
        assert sd.parse(u) == S[:i] + [n] + S[i + 1:], f
        # usunięcie i dodanie
        u = sd.dump(t, S[:i] + S[i + 1:])
        assert sd.parse(u) == S[:i] + S[i + 1:] and not re.search(rf"(?i)\b{re.escape(S[i].name)}\b", u), f
        x = sd.Sound(sd.unique(S), "common/sound/a.ogg", (5.0, 6.0, 7.0), 33, .5)
        u = sd.dump(t, S + [x])
        assert sorted(sd.parse(u), key=lambda s: s.name) == sorted(S + [x], key=lambda s: s.name), f
        assert sd.dump(u, S).replace("\r", "").split() == t.replace("\r", "").split(), f
    assert total > 4500


def test_new_file_and_hook(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2.0)
    lv.path.mkdir(parents=True, exist_ok=True)
    (lv.path / "Init.con").write_text("run Sky.con\n")
    S = [sd.Sound("S_Ambient_1", "common/sound/a.ogg", (1.0, 2.0, 3.0), 40, .5), sd.Sound("S_Ambient_2", "common/sound/b.ogg", None, 1000, .2)]
    sd.save(lv, "", S, level.Backup(tmp_path / "b", lv.path))
    t, r = sd.load(lv)
    assert r == S and t.count("Object.create ") == 1 and t.rstrip().endswith("endIf") and not sd.hook_missing(lv)
    assert t.index("addTrigger S_Ambient_2") < t.index("if v_arg1") < t.index("Object.create ")


def test_auto_places_by_ground(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 4.0, base=20.0)
    lv.height[:, 120:136], lv.sea_level = 5, 10
    forest = np.zeros((64, 64), np.float32)
    forest[:, :20] = 1
    k = {"water": ("w.ogg", 40, .5), "forest": ("l.ogg", 100, .4), "open ground": ("t.ogg", 100, .3)}
    S = sd.auto(lv, forest, [], k)
    by = {f: np.array([s.pos for s in S if s.file == f]) for f in ("w.ogg", "l.ogg", "t.ogg")}
    assert np.abs(by["w.ogg"][:, 0]).max() < 40 and by["l.ogg"][:, 0].max() < -180 and len(by["t.ogg"])
    assert len({s.name for s in S}) == len(S)
    assert len(sd.auto(lv, forest, S, k)) <= len(S) * .1
