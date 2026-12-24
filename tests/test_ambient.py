"""Ambient sounds around the camera, the mixer, and sway settings."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from bf2map import effects, grass, growth, mixer, objects, sounds
from conftest import MOD

ROOT = Path(mixer.__file__).resolve().parents[1]


def test_heard():
    S = [sounds.Sound("a", "a.ogg", (0, 0, 0), 100, .5), sounds.Sound("bg", "b.ogg", None, 1000, .2), sounds.Sound("once", "c.ogg", (0, 0, 0), 100, .4, 1)]
    fx = [("fire.wav", .8, 2, 5, True)]
    at = lambda x, z=0.: {k: v for k, *v in sounds.heard((x, 0, z), (1, 0, 0), S, np.array([[200., 0, 0]]), fx)}
    a = at(10)
    assert a["a"] == ["a.ogg", .5, .5, True] and a["bg"][1] == .2 and a["once"][3] is False
    assert 0 < at(90)["a"][1] < .5 and "a" not in at(101)
    assert abs(sum(at(200, 5)["fx0"][1:3]) / 2 - .4) < .01                  # half volume at halfVolumeDistance
    l, r = at(195)["fx0"][1:3]
    assert r > 2 * l                                                        # the fire is on the right
    many = [sounds.Sound(str(i), "x", (0, 0, 0), 50, .1 + i / 100) for i in range(40)]
    assert len(sounds.heard((0, 0, 0), (1, 0, 0), many, np.zeros((0, 3)), [])) == 16


def test_mixer():
    m, bank = mixer.Mixer(1000), {"a": np.full(300, 16384, np.int16), "b": np.full(100, 16384, np.int16)}
    m.set({"1": ["a", 1.0, .5, True], "x": ["none", 1, 1, True]})
    assert m.missing(bank) == ["none"]
    a = np.concatenate([m.block(50, bank) for _ in range(8)])
    assert a[0, 0] == 0 and np.allclose(a[-1], (.5, .25)) and (np.diff(a[:, 0]) >= -1e-6).all()      # fades in, no gap at the loop
    m.set({})
    b = np.concatenate([m.block(50, bank) for _ in range(8)])
    assert b[0, 0] > .4 and not b[-1].any() and not m.voices                 # fades out and frees the voice
    m.set({"2": ["b", 1, 1, False]})
    c = np.concatenate([m.block(50, bank) for _ in range(6)])
    assert c[:100].any() and not c[100:].any()                               # plays once
    m.set({str(i): ["a", 1, 1, True] for i in range(20)})
    assert np.abs(np.concatenate([m.block(50, bank) for _ in range(8)])).max() <= 1


@pytest.mark.skipif(not MOD.exists(), reason="no Project Reality files")
def test_real_files():
    lib = objects.Library(MOD).load(ROOT / "cache" / "objects.json")
    src = effects.Source(lib)
    (p, f, vol, near, half, loop), = src.sounds("ambstat_fire")
    assert "firesmoke.wav" in f and (vol, near, half, loop) == (.83, 2, 5, True) and np.isfinite(p).all()
    assert src.sounds("ambstat_mist") == [] and src.emitters("ambstat_mist")
    F = [sounds.locate(MOD, MOD, q) for q in (f, "/common/sound/levelambients/dragon_valley/forest_2.ogg")]
    assert all(F) and sounds.locate(MOD, MOD, "common/nothing.ogg") is None and sounds.locate(MOD, MOD, "") is None
    # the real player, almost silent
    p = subprocess.Popen([sys.executable, mixer.__file__, "--report"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    p.stdin.write(json.dumps({"voices": {str(i): [str(q), .004, .004, True] for i, q in enumerate(F)}}) + "\n")
    p.stdin.flush()
    got, files = [], set()
    for line in p.stdout:
        got.append(json.loads(line))
        files |= {got[-1]["file"]} if got[-1].get("seconds", 0) > 1 else set()
        if len(files) == 2 and got[-1].get("level", 0) > 0 or len(got) > 40:
            break
    p.stdin.close()
    code = p.wait(10)
    if code == 3:
        pytest.skip("no sound device")
    assert code == 0 and len(files) == 2 and got[-1]["level"] > 0 and got[-1]["voices"] == 2, got


def test_sway_setting():
    g = growth.parse("under", "ViewDistance 150\nSwayScale 0.1\nAlphaRef 0.2\n\nMaterial a 1\n{\n}\n")
    grass.set_head(g, "SwayScale", "0.35")
    assert grass.head(g, "SwayScale", 0) == .35 and grass.head(g, "ViewDistance", 0) == 150 and growth.dump("under", g).count("SwayScale") == 1
    g.head = "ViewDistance 90\n"
    grass.set_head(g, "SwayScale", "0")
    assert grass.head(growth.parse("under", growth.dump("under", g)), "SwayScale", 9) == 0
