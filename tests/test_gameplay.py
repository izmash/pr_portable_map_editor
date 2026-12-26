"""Rozgrywka: pliki trybów, kolejność flag, kontrola, frakcje."""
import re
from dataclasses import replace

import pytest
from conftest import MOD

from bf2map import factions, gameplay as G, level

LEVELS = MOD / "levels"
norm = G._plain_lines
MAPS = sorted(d.name for d in LEVELS.glob("*") if (d / G.FILE).exists()) if LEVELS.exists() else []


class Lv:                                   # tyle mapy, ile potrzebuje gameplay
    def __init__(self, path):
        self.path, self.name = path, path.name

    def height_at(self, x, z):
        return 10.0


def test_editor_files_are_rebuilt_line_for_line():
    if not MAPS:
        pytest.skip("brak plików Project Reality")
    bad = {}
    for m in MAPS:
        t = (LEVELS / m / G.FILE).read_bytes().decode("latin-1")
        a, b = norm(t), norm(G.dump(G.parse(t)))
        if a != b:
            i = next((i for i, (p, q) in enumerate(zip(a, b)) if p != q), min(len(a), len(b)))
            bad[m] = a[i - 1:i + 2], b[i - 1:i + 2]
    assert len(bad) <= 3, bad


def test_mode_files_match_bf2editor():
    ok, diff = 0, []
    for m in MAPS:
        g = G.load(Lv(LEVELS / m))
        for f in (LEVELS / m / "GameModes").glob("*/*/GamePlayObjects.con"):
            mode, size = f.parts[-3:-1]
            names = lambda t: sorted(re.findall(r"(?im)^\s*Object\.create (\S+)", t))
            mine = G.dump(g, {1} | {l.id for l in g.layers if l.fits(mode, size)})
            t = f.read_bytes().decode("latin-1")
            if names(t) == names(mine):
                ok += 1
            else:
                diff.append(f"{m} {mode} {size} gra {len(names(t))} ja {len(names(mine))}")
    own = [d for d in diff if "coop" not in d and "gungame" not in d]
    print(ok, len(own))
    if MAPS:
        assert ok / (ok + len(own)) > 0.6


def test_hand_made_mode_files_are_left_alone(tmp_path):
    """Pliki CO-OP robione poza edytorem nie mogą zniknąć przy zapisie flag."""
    src = LEVELS / "bamyan"
    if not src.exists():
        pytest.skip()
    dst = tmp_path / "bamyan"
    for n in ("Editor", "GameModes", "Info"):
        for f in (src / n).rglob("*"):
            if f.suffix in (".con", ".desc"):
                q = dst / f.relative_to(src)
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_bytes(f.read_bytes())
    read = lambda: {f: f.read_bytes() for f in (dst / "GameModes").rglob("*.con")}
    before, g = read(), G.load(Lv(dst))
    l = next(l for l in g.layers if l.fits("gpm_cq", "64") and l.modes)
    new = replace(g, items=g.items + (G.new_flag(g, Lv(dst), l, "probna", 1, 2, sgid=3),))
    n, skipped = G.save(Lv(dst), new, level.Backup(tmp_path / "k", dst), g)
    changed = [f for f, b in read().items() if b.replace(b"\r\n", b"\n") != before[f].replace(b"\r\n", b"\n")]
    print("zmienione", [str(f.relative_to(dst)) for f in changed], "pominięte", skipped)
    assert any("probna" in f.read_text("latin-1") for f in changed)
    assert not any("gpm_coop" in str(f) for f in changed)
    for f in changed:
        a, b = norm(before[f].decode("latin-1")), norm(f.read_text("latin-1"))
        assert not set(a) - set(b) and all("probna" in l for l in set(b) - set(a) if "reate " in l), f


def test_layer_file_round_trip():
    for m in MAPS:
        f = LEVELS / m / G.LAYER
        if f.exists():
            t = f.read_bytes().decode("latin-1")
            assert norm(G.dump_layers(G.parse_layers(t))) == norm(t), m


def test_sgid():
    assert [G.split(v) for v in (None, -1, 1, 7, 32, 213)] == [None, None, (1, 0, 0), (7, 0, 0), (3, 2, 0), (2, 1, 3)]
    assert [G.join(*G.split(v)) for v in (1, 7, 32, 213)] == [1, 7, 32, 213]
    # six digits, as on Fields of Kassel: the game sees 010002 as 10002
    assert [G.split(v) for v in (10002, 20001, 120000, 110203)] == [(1, 0, 2), (2, 0, 1), (12, 0, 0), (11, 2, 3)]
    assert [G.join(*v) for v in ((12, 0, 0), (11, 2, 3), (9, 2, 3))] == [120000, 110203, 923]


def test_rules_of_the_gpo_guide(tmp_path):
    lv, g, l = make(tmp_path)
    a = next(f for f in g.items if f.main and f.num("team") == 1)
    area = lambda p: sum(x0 * z1 - x1 * z0 for (x0, z0), (x1, z1) in zip(p, p[1:] + p[:1]))
    assert area(G.new_area(g, l, [(0, 0), (0, 9), (9, 9), (9, 0)]).pts) > 0 and area(G.new_area(g, l, [(0, 0), (9, 0), (9, 9), (0, 9)]).pts) > 0
    car, depot = G.new_spawner(g, lv, l, a, "us_jep_humvee", 0, 0), G.new_spawner(g, lv, l, a, "vehicle_depot_us", 0, 0)
    cache = G.new_spawner(g, lv, l, next(f for f in g.items if f.main and f.num("team") == 2), "ammocache", 0, 0)
    assert car.get("TimeToLive") == "99999" and depot.get("TimeToLive") is depot.get("minSpawnDelay") is None
    assert cache.get("team") == "1" and cache.get("minSpawnDelay") == cache.get("TimeToLive") == "99999" and cache.vehicles == {1: "ammocache"}
    g2, v = G.new_layer(g, "gpm_vehicles", "64")
    assert v.name == "vehicles64" and G.new_flag(g2, lv, v, "wieś", 0, 0).name == "cpname_bitwa_pod_mlynem_vehicles64_wies"
    assert G.new_layer(g, "gpm_gungame", "16")[1].name == "gungame16"
    # names and decay from older versions
    old = lambda i: replace(i, name=i.name.replace("bitwa_pod_mlynem", "bpm"))
    g3 = replace(g, items=tuple(q.put("TimeToLive", 12000) if q.kind == "O" else q for q in map(old, g.items)))
    t = " | ".join(p.text for p in G.check(g3, None, lv))
    assert "flags are not named" in t and "TimeToLive below 99999" in t
    g4 = G.fix(g3, lv, l)
    assert G.check(g4, None, lv) == [] and {i.name for i in g4.items} == {i.name for i in g.items}
    assert all(i.get("setControlPointName") == i.name for i in g4.items if i.kind == "C")
    bad = replace(g, items=tuple(i.put("supplyGroupId", -1) if "wies12" in i.name else i.put("setAllowSpawnCloseToVehicle", None) for i in g.items))
    t = " | ".join(p.text for p in G.check(bad))
    assert "will not show this flag" in t and "blocked by a parked vehicle" in t and G.check(G.fix(replace(bad, items=tuple(i for i in bad.items if "wies12" not in i.name)), lv, l))[0].text.count("parked") == 0


def test_parachute_drop(tmp_path):
    lv, g, l = make(tmp_path)
    base = next(f for f in g.items if f.main and f.num("team") == 2)
    one = G.new_drop(g, lv, l, base, (-400, -400), (300, 200))
    e = G.drop_end(one)
    assert abs(e[0] - 300) < 1 and abs(e[1] - 200) < 1 and one.vehicles == {2: "paradrop"} and "paradrop" in one.name and one.cp == base.id
    assert [one.get(k) for k in ("minSpawnDelay", "maxSpawnDelay", "TimeToLive", "maxNrOfObjectSpawned", "team")] == ["99999", "99999", "0", None, "2"]
    nine = G.planes_of(one, 9, 40)
    assert (nine.num("minSpawnDelay"), nine.num("maxNrOfObjectSpawned")) == (40, 9) and G.planes_of(nine, 1, 40) == one
    add = lambda i: G.check(replace(g, items=g.items + (i,)), None, lv)
    assert add(one) == [] and add(nine) == []
    for i, s in ((one.put("Distance", 5000), "leave the map"), (replace(one, pos=(one.pos[0], 20., one.pos[2])), "too low"), (one.put("TimeToLive", 99999), "has to be 0"),
                 (replace(one, rot=(0., 20., 0.)), "pitched"), (replace(one, name="x_drop"), "in lowercase"), (one.put("team", None), "team set"),
                 (one.put("minSpawnDelay", 10), "keeps coming"), (G.aim_drop(one, lv, (5, -450), (5, 300)), "next to a spawn point")):
        assert s in " | ".join(p.text for p in add(i)), s
    back = G.parse(G.dump(replace(g, items=(one,))))
    assert back.items[0] == one


@pytest.mark.skipif(not (LEVELS.parent.parent / "pr/levels/korbach_offensive/server.zip").exists(), reason="PR is not installed")
def test_drops_and_long_routes_of_pr():
    import zipfile
    z = zipfile.ZipFile(LEVELS.parent.parent / "pr/levels/korbach_offensive/server.zip")
    g = G.parse(z.read("gamemodes/gpm_cq/128/gameplayobjects.con").decode("latin-1"))
    D = [i for i in g.items if G.is_drop(i)]
    assert len(D) == 12 and all(max(map(abs, G.drop_end(i))) < 2048 for i in D)
    R = G.routes([i for i in g.items if i.kind == "C"])
    assert R and max(R) < 20 and all(len(s) < 30 for s in R.values()), {k: len(v) for k, v in R.items()}


def make(tmp_path):
    lv = level.blank(tmp_path / "bitwa_pod_mlynem", 257, 4)
    g, l = G.new_layer(G.Game(), "gpm_cq", "64")
    add = lambda g, i: replace(g, items=g.items + (i,))
    g = add(g, G.new_flag(g, lv, l, "Baza Północ", 0, 450, 1)); a = g.items[-1]
    g = add(g, G.new_flag(g, lv, l, "Baza Południe", 0, -450, 2)); b = g.items[-1]
    for r in (1, 2, 3):
        for k in (2, 3):
            g = add(g, G.new_flag(g, lv, l, f"wieś {r}{k}", r * 100 - 200, 400 - k * 150, sgid=G.join(k, 1, r)))
    for m in (a, b):
        g = add(g, G.new_spawn(g, lv, l, m, m.pos[0] + 5, m.pos[2]))
        g = add(g, G.new_spawner(g, lv, l, m, "us_jep_humvee", m.pos[0] + 15, m.pos[2], 90))
    g = replace(g, areas=(G.new_area(g, l, [(-500, -500), (500, -500), (500, 500), (-500, 500)]),
                          G.new_area(g, l, [(-100, 400), (100, 400), (100, 500), (-100, 500)], 1)))
    return lv, g, l


def test_new_layer_is_valid_and_saved(tmp_path):
    lv, g, l = make(tmp_path)
    assert G.check(g) == []
    assert g.items[0].name == "cpname_bitwa_pod_mlynem_aas64_bazapolnoc" and l.head == 'LayerManager.AddUserLayer "aas64" 4 2 1 1'
    (lv.path / "Info").mkdir(parents=True)
    d = lv.path / "Info" / "m.desc"
    d.write_text('<map>\n\t<modes>\n\t\t<mode type="gpm_cq">\n\t\t\t<maptype players="16" type="aasinfantry"></maptype>\n\t\t</mode>\n\t</modes>\n</map>\n')
    g2, s = G.new_layer(g, "gpm_skirmish", "16")
    g2 = G.copy_layer(g2, l, s)
    G.save(lv, g2, level.Backup(tmp_path / "k", lv.path))
    q = G.load(lv)
    assert set(q.items) == set(g2.items) and (q.areas, q.layers) == (g2.areas, g2.layers)
    def f(m, s):
        q = lv.path / "GameModes" / m / s / "GamePlayObjects.con"
        return q.read_text() if q.exists() else ""
    assert "aas64_wies11" not in f("gpm_cq", "16") and "aas64_wies12" in f("gpm_cq", "64") and "skirmish16_wies12" in f("gpm_skirmish", "16")
    t = d.read_text()
    assert t.count("<maptype") == 3 and 'players="64" type="aasfullassets"' in t and '<mode type="gpm_skirmish">' in t
    assert len(G.routes(g.of(l.id, "C"))) == 3 and [len(s) for s in G.routes(g.of(l.id, "C"))[2]] == [1, 1]


def test_check_finds_mistakes(tmp_path):
    lv, g, l = make(tmp_path)
    I = list(g.items)
    I[2] = I[2].put("supplyGroupId", 511)                           # dziura na trasie 1
    I[4] = I[4].put("supplyGroupId", 222)                           # losuje 2 z 1
    I[1] = I[1].put("supplyGroupId", 1)
    I[-1] = replace(I[-1], cp=77)
    t = " | ".join(p.text for p in G.check(replace(g, items=tuple(I), areas=()), lambda v: v != "us_jep_humvee"))
    for s in ("route 1: step", "pick 2 flags", "team 2 base should", "flag no. 77", "no map border", "has no vehicle us_jep_humvee"):
        assert s in t, (s, t)


def test_props_keep_editor_order():
    n = bad = 0
    for m in MAPS[:40]:
        for i in G.load(Lv(LEVELS / m)).items:
            for k in ("supplyGroupId", "radius", "timeToGetControl") if i.kind == "C" else ("setGroup",) if i.kind == "S" else ("maxSpawnDelay", "team"):
                v = i.get(k)
                if v is not None:
                    n += 1
                    bad += i.put(k, None).put(k, v).props != i.props
    assert bad <= n * 0.05, (bad, n)


@pytest.mark.parametrize("nl", ("\n", "\r\n"))
def test_texture_suffix_and_view_distance(nl):
    t = nl.join(('if v_arg1 == BF2Editor', 'LevelSettings.CustomTextureSuffix "Woodland"', 'else', 'texturemanager.customTextureSuffix "Woodland"', 'endIf',
                 'GameLogic.MaximumLevelViewDistance 800', 'if v_arg2 == x', 'texturemanager.customTextureSuffix "fsab"', 'endIf', ''))
    s = G.read_setup(t)
    assert s.suffix == "Woodland" and s.view == 800 and G.write_setup(t, s) == t
    assert G.write_setup(t, replace(s, suffix="woodland")) == t         # the game does not tell them apart
    u = G.write_setup(t, replace(s, suffix="snow", view=650))
    assert u == t.replace("Woodland", "snow").replace("800", "650")     # the line of a single mode stays
    v = G.write_setup(u, replace(s, suffix="", view=650))
    assert G.read_setup(v).suffix == "" and v.count('Suffix ""') == 2 and G.write_setup(v, replace(s, view=800)) == t
    bare = "GameLogic.MaximumLevelViewDistance 800" + nl
    w = G.write_setup(bare, G.Setup(view=800, suffix="snow"))
    assert G.read_setup(w).suffix == "snow" and w.endswith(bare) and "BF2Editor" in w and G.write_setup(bare, G.read_setup(bare)) == bare


def test_suffix_of_every_map():
    if not MAPS:
        pytest.skip()
    n = 0
    for f in LEVELS.glob("*/Init.con"):
        t = f.read_bytes().decode("latin-1")
        s, n = G.read_setup(t), n + 1
        new = "snow" if s.suffix.lower() != "snow" else "woodland"
        u = G.write_setup(t, replace(s, suffix=new))
        assert G.read_setup(u) == replace(s, suffix=new), f
        a, b = t.replace("\r\n", "\n").split("\n"), u.replace("\r\n", "\n").split("\n")
        assert len(a) == len(b) and all("texturesuffix" in q.lower() for p, q in zip(a, b) if p != q) or "texturesuffix" not in t.lower(), f
    assert n > 30


def test_setup():
    if not MAPS:
        pytest.skip()
    F = factions.table(MOD)
    assert len(F) > 100 and F["us"] == "United States Marine Corps" and F["usa"] == "United States Army" and F["mec_sp"].endswith("CO-OP")
    t = (LEVELS / "operation_fading_reach" / "Init.con").read_bytes().decode("latin-1")
    s = G.read_setup(t)
    assert G.write_setup(t, s) == t and s.view > 100
    q = replace(s, faction=("pl", "ru"), tickets={**s.tickets, ("64", 1): 450}, bleed=(20, 10), view=900)
    u = G.write_setup(t, q)
    assert G.read_setup(u) == q and "setKit" not in u and "setTeamFlag 0" in u and u.count("faction_init") == 2
    assert G.write_setup(u, q) == u
