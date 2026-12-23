"""Tłumaczenia: każdy tekst z kodu ma wersję w każdym języku, a liczby w tekście trafiają na swoje miejsca."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from bf2map import i18n

ROOT = Path(__file__).resolve().parents[1]
FILES = [f for f in (ROOT / "bf2map").glob("*.py") if f.stem != "i18n"]
# polskie słowa, które celowo nie są tłumaczone: wyszukiwarka po polsku, wyrażenia, komentarze w shaderach, plik wyników
KEEP = {("sounds", None), ("ui_objects", None), ("view3d", "void main"), ("view3d", "uniform"), ("ui_shell", "Ctrl \\+"), ("gameplay", "ąćęłńóśźż"),
        ("app", "Język"), ("ui_shell", None)}
FIELDS = lambda s: sorted(re.findall(r"\{[^{}]*\}", s))


def used():
    """(moduł, wiersz, tekst, czy przez _t) dla każdego napisu z kodu"""
    for f in FILES:
        T = ast.parse(f.read_text("utf-8"))
        skip, wrapped = set(), set()
        for n in ast.walk(T):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_t" and isinstance(n.args[0], ast.Constant):
                wrapped.add(id(n.args[0]))
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                skip.add(id(n.value))
        for n in ast.walk(T):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
                yield f.stem, n.lineno, n.value, id(n) in wrapped


@pytest.mark.parametrize("lang", [k for k in i18n.LANGUAGES if k != "pl"])
def test_catalog(lang):
    D, seen = i18n.table(lang), {t for *_, t, on in used() if on}
    assert not seen - D.keys(), "brak tłumaczenia"
    from bf2map import app
    assert not D.keys() - seen - {app._LANG_ASK, app._LANG_NOW, app._LANG_LATER}, "zbędne tłumaczenia"
    for a, b in D.items():
        assert b and FIELDS(a) == FIELDS(b), a
        assert (a[0] == " ", a[-1] == " ", a.count("\n")) == (b[0] == " ", b[-1] == " ", b.count("\n")), a


def test_no_bare_polish_text():
    bad = [(m, l, t) for m, l, t, on in used() if not on and re.search("[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", t)
           and not any(m == k and (w is None and " " not in t and len(t) < 12 or w and w in t) for k, w in KEEP) and t not in ("Później",)]
    assert not bad, bad


def test_language_choice():
    code = "from bf2map import i18n, app, ui_mech, mechanisms as m; print(i18n.LANG, list(app.SECTIONS)[1], len(set(m.PRESETS)), len(set(m.HINGES)), len(set(m.SOUNDS)))"
    run = lambda k: subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=ROOT, env={**os.environ, "BF2MAP_LANG": k}, capture_output=True,
                                   text=True, encoding="utf-8", check=True).stdout.split()
    assert run("en") == ["en", "Ground", "6", "6", "7"] and run("pl") == ["pl", "Podłoże", "6", "6", "7"]
