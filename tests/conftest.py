import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("BF2MAP_LANG", "pl")                 # testy porównują polskie teksty
MOD = Path(os.environ.get("BF2_MOD", r"C:\Program Files (x86)\Project Reality\Project Reality BF2\mods\pr_repo"))


@pytest.fixture(scope="session")
def crops():
    from bf2map import fields
    c = fields.load_crops(MOD / "objects")
    if not c:
        pytest.skip("brak plików Project Reality")
    return c


@pytest.fixture()
def fading(tmp_path):
    """Kopia Fading Reach. Oryginał nigdy nie jest modyfikowany."""
    src = MOD / "levels" / "operation_fading_reach"
    if not src.exists():
        pytest.skip("brak mapy operation_fading_reach")
    dst = tmp_path / "operation_fading_reach"
    dst.mkdir()
    for f in src.iterdir():
        if f.is_file() and f.suffix.lower() in (".con", ".raw", ".mat") and f.stat().st_size < 5_000_000:
            shutil.copy2(f, dst / f.name)
    shutil.copytree(src / "Editor", dst / "Editor")
    return dst
