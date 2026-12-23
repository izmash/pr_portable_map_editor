"""Ikona ma wszystkie rozmiary Windows, a skrót działa też w folderze z apostrofem i polskimi literami."""
import os
import subprocess
import sys

import pytest
from PIL import Image

from bf2map import app as A


def test_icon_sizes():
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= Image.open(A.ICON).info["sizes"]


@pytest.mark.skipif(sys.platform != "win32", reason="skróty .lnk są tylko w Windows")
def test_shortcut(tmp_path):
    d = tmp_path / "źdźbło d'Arc $x"
    d.mkdir()
    link = A.make_shortcut(d)
    assert link.exists() and link.stat().st_size > 200
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L); $s.TargetPath; $s.Arguments; $s.IconLocation; $s.WorkingDirectory"],
                       env={**os.environ, "L": str(link)}, capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines()
    assert r[0].lower().endswith("pythonw.exe") and r[1] == f'"{A.ROOT / "main.py"}"' and r[2].startswith(str(A.ICON)) and r[3] == str(A.ROOT)
