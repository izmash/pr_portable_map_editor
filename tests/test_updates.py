"""Aktualizator na sztucznym programie: podmiana, ochrona plików użytkownika i powrót po błędzie. Bez sieci."""
import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from bf2map import updates as U


def info(*versions):
    return json.dumps({"history": [{"version": v, "changes": [f"change {v}"]} for v in versions]})


def package(version="2.0", root="r-main/", app="X = 2\n", **more):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, t in {"main.py": "nowy", "version.json": info(version, "1.0"), "requirements.txt": "numpy\n", "bf2map/__init__.py": "", "bf2map/app.py": app,
                     "bf2map/nowy.py": "", "NOWE.md": "n", "settings.json": "obce", **more}.items():
            z.writestr(root + n, t)
    return b.getvalue()


@pytest.fixture
def prog(tmp_path, monkeypatch):
    r = tmp_path / "mój edytor"
    for n, t in {"main.py": "stary", "version.json": info("1.0"), "requirements.txt": "numpy\r\n", "bf2map/app.py": "X = 1\n", "bf2map/usuniety.py": "",
                 "settings.json": "moje", "groups/dom.json": "g", "backups/a/b.con": "k"}.items():
        (r / n).parent.mkdir(parents=True, exist_ok=True)
        (r / n).write_text(t, "utf-8", newline="")
    monkeypatch.setattr(U, "ROOT", r)
    net = {U.INFO: info("2.0", "1.0").encode(), U.ZIP: package()}
    monkeypatch.setattr(U, "_get", lambda url, limit: net[url])
    return r, net


def state(r):
    return {str(p.relative_to(r)): p.read_text("utf-8") for p in r.rglob("*") if p.is_file() and U.WORK not in p.parts and "__pycache__" not in p.parts}


def test_check(prog):
    r, net = prog
    net[U.INFO] = info("1.0", "1.10", "1.9.5", "0.9").encode()
    assert [h["version"] for h in U.check()] == ["1.10", "1.9.5"]
    net[U.INFO] = info("1.0.0").encode()
    assert U.check() == []
    for bad in (b"<html>", b"{}", info("abc").encode()):
        net[U.INFO] = bad
        with pytest.raises(ValueError):
            U.check()


def test_update(prog):
    r, _ = prog
    U.apply(U.prepare())
    s = state(r)
    assert s["main.py"] == "nowy" and s[str(Path("bf2map/app.py"))] == "X = 2\n" and "NOWE.md" in s and U.current() == "2.0"
    assert str(Path("bf2map/usuniety.py")) not in s                       # skasowany w nowej wersji
    assert s["settings.json"] == "moje" and s[str(Path("groups/dom.json"))] == "g" and s[str(Path("backups/a/b.con"))] == "k"
    assert (r / U.WORK / "old" / "main.py").read_text() == "stary" and not (r / U.WORK / "new").exists()


@pytest.mark.parametrize("data, err", [
    (b"to nie zip", ValueError), (package("1.0"), RuntimeError), (package(app="import nie_ma_takiej_biblioteki"), RuntimeError),
    (package(app="def ("), RuntimeError), (package(root=""), ValueError), (package(**{"../../zlo.txt": "x"}), ValueError)])
def test_bad_package_changes_nothing(prog, data, err):
    r, net = prog
    net[U.ZIP], before = data, state(r)
    with pytest.raises(err):
        U.prepare()
    assert state(r) == before and not (r.parent / "zlo.txt").exists()


@pytest.mark.parametrize("at", range(1, 9))
def test_rollback(prog, monkeypatch, at):
    """Błąd w dowolnym momencie podmiany przywraca dokładnie poprzedni stan."""
    r, _ = prog
    new, before, real, n = U.prepare(), state(r), U._move, [0]

    def move(a, b):
        n[0] += 1
        if n[0] == at:
            raise PermissionError("zajęty")
        real(a, b)
    monkeypatch.setattr(U, "_move", move)
    with pytest.raises(OSError):
        U.apply(new)
    assert state(r) == before


def test_git_folder_is_left_alone(prog):
    r, _ = prog
    (r / ".git").mkdir()
    with pytest.raises(RuntimeError):
        U.prepare()


def test_own_version_file():
    H = U.history((Path(__file__).resolve().parents[1] / "version.json").read_text("utf-8"))
    assert all(h["changes"] for h in H) and re.match(r"\d", H[0]["version"])


def test_old_versions_can_still_update():
    """Versions up to 1.5 read wersja.json and need these files in the package."""
    root = Path(U.__file__).resolve().parents[1]
    new, old = json.loads((root / "version.json").read_text("utf-8"))["history"], json.loads((root / "wersja.json").read_text("utf-8"))["historia"]
    assert [h["version"] for h in new] == [h["wersja"] for h in old]
    assert all(h["pl"] and h["en"] for h in old) and new[0]["changes"] == old[0]["en"]
    assert all((root / f).is_file() for f in ("main.py", "wersja.json", "requirements.txt", "bf2map/app.py"))


def test_old_names(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "ROOT", tmp_path)
    (tmp_path / "kopie_zapasowe").mkdir()
    (tmp_path / "grupy").mkdir()
    (tmp_path / "groups").mkdir()
    (tmp_path / "ustawienia.json").write_text(json.dumps({"jezyk": "pl", "ostatnie": ["x"], "gizmo": {"kat": 15}}), "utf-8")
    assert U.rename_old_files() and not U.rename_old_files()
    assert (tmp_path / "backups").is_dir() and (tmp_path / "grupy").is_dir()
    assert json.loads((tmp_path / "settings.json").read_text("utf-8")) == {"recent": ["x"], "gizmo": {"angle": 15}}
