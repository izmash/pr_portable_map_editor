"""Aktualizacje z GitHuba, bez release'ów.

Wydanie nowej wersji: dopisz wpis na początku `historia` w wersja.json i wypchnij na main. Samo wypchnięcie kodu bez nowego
numeru niczego użytkownikom nie proponuje.

Przebieg: check() porównuje numery, prepare() pobiera ZIP do .aktualizacja/nowa, doinstalowuje biblioteki i sprawdza, czy nowy
kod się wczytuje, a apply() podmienia pliki. Dopiero apply() rusza program, a po błędzie przywraca poprzedni stan.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path, PurePosixPath

import requests

from .i18n import _t

ROOT = Path(__file__).resolve().parents[1]
REPO, BRANCH = "izmash/bf2_map_edytor", "main"
INFO = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/wersja.json"
ZIP = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.zip"
WORK = ".aktualizacja"
# rzeczy użytkownika: nigdy nie są ruszane, nawet gdyby były w pobranej paczce
KEEP = {".venv", ".git", "ustawienia.json", "kopie_zapasowe", "grupy", "pamiec", WORK}
MAX_ZIP, MAX_FILES = 60 << 20, 200 << 20


def number(v: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+(\.\d+){1,3}", str(v)):
        raise ValueError(_t("Nieczytelny numer wersji: {0}").format(v))
    n = tuple(map(int, v.split(".")))
    return n + (0,) * (4 - len(n))


def history(text: str | bytes) -> list[dict]:
    try:
        H = json.loads(text)["historia"]
        return sorted(H, key=lambda h: number(h["wersja"]), reverse=True)
    except (KeyError, TypeError) as e:
        raise ValueError(_t("Nieczytelny opis wersji")) from e


def current(root: Path | None = None) -> str:
    return history(((root or ROOT) / "wersja.json").read_text("utf-8"))[0]["wersja"]


def _get(url: str, limit: int) -> bytes:
    try:
        with requests.get(url, headers={"User-Agent": "bf2-map-editor"}, timeout=(8, 30), stream=True) as r:
            r.raise_for_status()
            out = bytearray()
            for part in r.iter_content(1 << 16):
                out += part
                if len(out) > limit:
                    raise ValueError(_t("Pobrany plik jest podejrzanie duży"))
            return bytes(out)
    except requests.RequestException as e:
        raise RuntimeError(_t("Nie udało się połączyć z GitHubem: {0}").format(e)) from e


def check() -> list[dict]:
    """Wersje nowsze od zainstalowanej, od najnowszej. Pusta lista = program jest aktualny."""
    have = number(current())
    return [h for h in history(_get(INFO, 1 << 20)) if number(h["wersja"]) > have]


def is_repo() -> bool:
    """Folder z gitem aktualizuje się przez git pull, bo podmiana plików zniszczyłaby niewysłane zmiany."""
    return (ROOT / ".git").exists()


def _python() -> str:
    p = Path(sys.executable)
    return str(p.with_name("python.exe") if p.name.lower() == "pythonw.exe" else p)


def _call(args, cwd, timeout):
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-600:])


def _unpack(data: bytes, to: Path) -> Path:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [PurePosixPath(n) for n in z.namelist()]
        if len({n.parts[0] for n in names if n.parts}) != 1 or any(n.is_absolute() or ".." in n.parts or ":" in str(n) or "\\" in str(n) for n in names) \
                or sum(i.file_size for i in z.infolist()) > MAX_FILES:
            raise ValueError(_t("Pobrana paczka ma nieoczekiwaną zawartość"))
        z.extractall(to)
    return to / names[0].parts[0]


def prepare(progress=lambda s: None) -> Path:
    """Pobiera i sprawdza nową wersję. Działający program zostaje nietknięty."""
    if is_repo():
        raise RuntimeError(_t("Ten folder jest repozytorium git. Zaktualizuj go poleceniem git pull."))
    work = ROOT / WORK
    shutil.rmtree(work / "nowa", ignore_errors=True)
    (work / "nowa").mkdir(parents=True, exist_ok=True)
    progress(_t("Pobieram nową wersję…"))
    try:
        new = _unpack(_get(ZIP, MAX_ZIP), work / "nowa")
    except zipfile.BadZipFile as e:
        raise ValueError(_t("Pobrana paczka jest uszkodzona")) from e
    if not all((new / f).is_file() for f in ("main.py", "wersja.json", "requirements.txt", "bf2map/app.py")):
        raise ValueError(_t("Pobrana paczka ma nieoczekiwaną zawartość"))
    if number(current(new)) <= number(current()):
        raise RuntimeError(_t("GitHub nie udostępnił jeszcze nowych plików. Spróbuj za kilka minut."))
    if (new / "requirements.txt").read_text("utf-8").split() != (ROOT / "requirements.txt").read_text("utf-8").split():
        progress(_t("Instaluję biblioteki…"))
        _call([_python(), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(new / "requirements.txt")], new, 900)
    progress(_t("Sprawdzam nową wersję…"))
    try:
        _call([_python(), "-X", "utf8", "-B", "-c", "import bf2map.app"], new, 120)
    except RuntimeError as e:
        raise RuntimeError(_t("Nowa wersja nie uruchamia się na tym komputerze, więc zostaje obecna.\n\n{0}").format(e)) from e
    return new


def _move(a: Path, b: Path):
    """Zmiana nazwy. Antywirus potrafi na chwilę zablokować świeże pliki, stąd kilka prób."""
    for i in range(6):
        try:
            return os.replace(a, b)
        except PermissionError:
            if i == 5:
                raise
            time.sleep(0.3)


def apply(new: Path) -> None:
    """Podmienia pliki programu. Poprzednia wersja zostaje w .aktualizacja/stara."""
    old = ROOT / WORK / "stara"
    shutil.rmtree(old, ignore_errors=True)
    old.mkdir(parents=True, exist_ok=True)
    done: list[tuple[Path, Path]] = []
    try:
        for f in sorted(new.iterdir()):
            if f.name.lower() in KEEP:
                continue
            for a, b in ((ROOT / f.name, old / f.name), (f, ROOT / f.name)):
                if a.exists():
                    _move(a, b)
                    done.append((a, b))
    except OSError:
        for a, b in reversed(done):
            _move(b, a)
        raise
    shutil.rmtree(ROOT / WORK / "nowa", ignore_errors=True)
