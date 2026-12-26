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


@pytest.mark.parametrize("light", (False, True))
def test_icons_can_be_read_in_both_themes(light):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QColor, QIcon, QPalette
    from PySide6.QtWidgets import QApplication
    from bf2map import ui_shell
    q = QApplication.instance() or QApplication([])
    old = q.palette()
    back = QColor("#f0f0f0" if light else "#1e1e1e")
    p = QPalette(old)
    p.setColor(QPalette.Window, back)
    q.setPalette(p)

    def bright(c):
        v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

    def contrast(c, d):
        a, b = sorted((bright(c), bright(d)))
        return (b + 0.05) / (a + 0.05)
    try:
        assert ui_shell.dark() != light
        for color, on, state, least in (("", back, QIcon.Off, 7), (ui_shell.amber(), back, QIcon.Off, 4), ("", QColor(ui_shell.BLUE), QIcon.On, 4)):
            img = ui_shell.icon("siatka", color).pixmap(QSize(64, 64), QIcon.Normal, state).toImage()
            line = max((img.pixelColor(x, y) for x in range(64) for y in range(64)), key=lambda c: c.alpha())
            assert line.alpha() > 250 and contrast(line, on) >= least, (color, state, line.name())
    finally:
        q.setPalette(old)
