"""Updates from GitHub, without releases.

To release a version: add an entry at the top of `history` in version.json and push to main. Code pushed without a new number is
not offered to anybody. Put the same number and text at the top of wersja.json too: versions up to 1.5 read only that file, and
tests/test_updates.py checks that the two agree.

check() compares the numbers, prepare() downloads the ZIP to .update/new, installs missing libraries and checks that the new code
loads, and apply() replaces the files. Only apply() touches the program, and after an error it puts the previous files back.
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


ROOT = Path(__file__).resolve().parents[1]
REPO, BRANCH = "izmash/pr_portable_map_editor", "main"
INFO = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/version.json"
ZIP = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.zip"
WORK = ".update"
# rzeczy użytkownika: nigdy nie są ruszane, nawet gdyby były w pobranej paczce
KEEP = {".venv", ".git", "settings.json", "backups", "groups", "brushes", "cache", WORK}
OLD_NAMES = {"ustawienia.json": "settings.json", "kopie_zapasowe": "backups", "grupy": "groups", "pamiec": "cache"}
MAX_ZIP, MAX_FILES = 60 << 20, 200 << 20


def number(v: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+(\.\d+){1,3}", str(v)):
        raise ValueError("Unreadable version number: {0}".format(v))
    n = tuple(map(int, v.split(".")))
    return n + (0,) * (4 - len(n))


def history(text: str | bytes) -> list[dict]:
    try:
        H = json.loads(text)["history"]
        return sorted(H, key=lambda h: number(h["version"]), reverse=True)
    except (KeyError, TypeError) as e:
        raise ValueError("Unreadable version description") from e


def current(root: Path | None = None) -> str:
    return history(((root or ROOT) / "version.json").read_text("utf-8"))[0]["version"]


def _get(url: str, limit: int) -> bytes:
    try:
        with requests.get(url, headers={"User-Agent": "pr-portable-map-editor"}, timeout=(8, 30), stream=True) as r:
            r.raise_for_status()
            out = bytearray()
            for part in r.iter_content(1 << 16):
                out += part
                if len(out) > limit:
                    raise ValueError("The downloaded file is suspiciously large")
            return bytes(out)
    except requests.RequestException as e:
        raise RuntimeError("Could not connect to GitHub: {0}".format(e)) from e


def check() -> list[dict]:
    """Wersje nowsze od zainstalowanej, od najnowszej. Pusta lista = program jest aktualny."""
    have = number(current())
    return [h for h in history(_get(INFO, 1 << 20)) if number(h["version"]) > have]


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
            raise ValueError("The downloaded package has unexpected contents")
        z.extractall(to)
    return to / names[0].parts[0]


def prepare(progress=lambda s: None) -> Path:
    """Pobiera i sprawdza nową wersję. Działający program zostaje nietknięty."""
    if is_repo():
        raise RuntimeError("This folder is a git repository. Update it with git pull.")
    work = ROOT / WORK
    shutil.rmtree(work / "new", ignore_errors=True)
    (work / "new").mkdir(parents=True, exist_ok=True)
    progress("Downloading the new version…")
    try:
        new = _unpack(_get(ZIP, MAX_ZIP), work / "new")
    except zipfile.BadZipFile as e:
        raise ValueError("The downloaded package is damaged") from e
    if not all((new / f).is_file() for f in ("main.py", "version.json", "requirements.txt", "bf2map/app.py")):
        raise ValueError("The downloaded package has unexpected contents")
    if number(current(new)) <= number(current()):
        raise RuntimeError("GitHub has not published the new files yet. Try again in a few minutes.")
    if (new / "requirements.txt").read_text("utf-8").split() != (ROOT / "requirements.txt").read_text("utf-8").split():
        progress("Installing libraries…")
        _call([_python(), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(new / "requirements.txt")], new, 900)
    progress("Checking the new version…")
    try:
        _call([_python(), "-X", "utf8", "-B", "-c", "import bf2map.app"], new, 120)
    except RuntimeError as e:
        raise RuntimeError("The new version does not start on this computer, so the current one stays.\n\n{0}".format(e)) from e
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
    """Podmienia pliki programu. Poprzednia wersja zostaje w .update/old."""
    old = ROOT / WORK / "old"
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
    shutil.rmtree(ROOT / WORK / "new", ignore_errors=True)


def rename_old_files() -> bool:
    """Settings, backups and groups of versions up to 1.5 had Polish names. Nothing is overwritten."""
    done = False
    for old, new in OLD_NAMES.items():
        a, b = ROOT / old, ROOT / new
        try:
            if a.exists() and not b.exists():
                a.rename(b)
                done = True
        except OSError:                                 # e.g. open in another program: the next start tries again
            pass
    f = ROOT / "settings.json"
    try:
        s = json.loads(f.read_text("utf-8"))
        names = {"ostatnie": "recent", "aktualizacje": "updates", "kolor_z_palety": "palette_colour", "paleta": "palette", "rozwiniete": "unfolded"}
        gizmo = {"tryb": "mode", "osie": "axes", "siatka": "grid", "krok": "step", "kat": "angle", "obiekty": "objects"}
        new = {names.get(k, k): v for k, v in s.items() if k != "jezyk"}
        if isinstance(new.get("gizmo"), dict):
            new["gizmo"] = {gizmo.get(k, k): v for k, v in new["gizmo"].items()}
        if new != s:
            f.write_text(json.dumps(new, indent=1, ensure_ascii=False), "utf-8")
            done = True
    except (OSError, ValueError, AttributeError):
        pass
    if not is_repo() and (ROOT / "start.bat").exists():
        for n in ("uruchom.bat", "README.en.md"):       # replaced by start.bat and README.md
            (ROOT / n).unlink(missing_ok=True)
        shutil.rmtree(ROOT / ".aktualizacja", ignore_errors=True)
    return done
