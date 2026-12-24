"""Objects, factions and tickets of a single game mode, on copies of the settings of every PR map."""
import shutil
from dataclasses import replace

import pytest

from bf2map import gameplay as G, level, modelayers as M, newlevel
from conftest import MOD

MAPS = sorted(p.parent for p in (MOD / "levels").glob("*/Init.con")) if (MOD / "levels").exists() else []


@pytest.mark.skipif(not MAPS, reason="no Project Reality files")
def test_every_map(tmp_path):
    for d in MAPS:
        o = tmp_path / d.name
        o.mkdir()
        for f in d.glob("*.con"):
            shutil.copy2(f, o / f.name)
        bk, was = level.Backup(tmp_path / "bk", o), M.load(o)
        assert M.save(o, was, bk) == [] and bk.count == 0
        L, name = M.with_statics(was, "gpm_cq", "32")
        M.save(o, M.put(L, replace(M.get(L, "gpm_cq", "32"), faction=("ru", "ger"), tickets=(333, 444))), bk)
        now = M.load(o)
        l = M.get(now, "gpm_cq", "32")
        assert l.faction == ("ru", "ger") and l.tickets == (333, 444) and M.owners(now, name)[-1:] == [l], d.name
        rest = lambda q: [x for x in q if x.key != ("gpm_cq", "32")]
        assert rest(now) == rest(was), d.name
        assert M.save(o, now, bk) == []


def test_new_map_uses_pr_factions(tmp_path):
    lv = level.blank(tmp_path / "my_map", 257, 2.0)
    newlevel.write_skeleton(lv)
    s = G.read_setup((lv.path / "Init.con").read_text("latin-1"))
    assert s.faction == ("mec", "us") and s.manual == ("", "")
    assert "my_map/groundhemi" in (lv.path / "Sky.con").read_text("latin-1")
    assert (lv.path / "tmp.con").exists()
    bk = level.Backup(tmp_path / "bk", lv.path)
    L, name = M.with_statics(M.load(lv.path), "gpm_cq", "32")
    M.save(lv.path, M.put(L, replace(M.get(L, "gpm_cq", "32"), faction=("ru", "usa"))), bk)
    l = M.get(M.load(lv.path), "gpm_cq", "32")
    assert l.statics == (name,) and l.faction == ("ru", "usa")
    assert G.read_setup((lv.path / "Init.con").read_text("latin-1")).faction == ("mec", "us")
    old = G.read_setup('gameLogic.setTeamName 1 "MEC"\ngameLogic.setTeamName 2 "US"\n')
    assert old.faction == ("", "") and old.manual == ("MEC", "US")


def test_area_rules():
    g = G.Game()
    assert G.manager(g, "use", 0) == "1" and float(G.manager(g, "timeAllowedOutside", 0)) == 10
    g = G.set_manager(G.set_manager(g, "timeAllowedOutside", "30.000000"), "damage", "5")
    assert "CombatAreaManager.timeAllowedOutside 30.000000" in g.manager and G.manager(g, "damage", 0) == "5" and len(g.manager) == 3
