"""Textures of the six ground slots: a detail texture with the colour texture that belongs to it, with pictures."""
from __future__ import annotations

import functools
import json
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox

from . import dds
from .ui_roads import PictureBox

SIDE = 96                                                   # pixels of one picture of the preview
# the order advised by DICE and by the guide of Forgotten Hope 2
ORDER = ("rock", "grass", "sand or dirt", "tarmac", "anything", "anything")
SLOTS_TIP = ("The ground has six slots. Each one is a pair: the <b>detail texture</b> is the grey pattern seen up close, the <b>colour texture</b> gives the colour and is "
             "what you see from afar.<br><br>Advised order: 1 rock, 2 grass, 3 sand or dirt, 4 tarmac, 5 and 6 anything.<br><br>Another <b>detail</b> changes the slot on the "
             "whole map at once. Another <b>colour</b> only changes what you paint from now on, because the colour of the ground is a picture of its own.")


@functools.cache
def usual() -> dict[str, dict]:
    """How PR maps use the detail textures: with which colours (the most frequent first), surface, size in metres, type from afar."""
    return json.loads((Path(__file__).parent / "data" / "ground_pairs.json").read_text("utf-8"))


def advice(detail: str) -> dict:
    """Settings that fit a detail texture. For one that no PR map uses they follow from its name."""
    d = usual().get(detail.lower())
    if d:
        return d
    n = detail.lower()
    for words, kind, low in (("rock|cliff|stone", "rock", 2), ("grass|leaves", "grass", 1), ("sand|beach", "sand", 1), ("tarmac|asphalt|concrete|cobble", "tarmac", 0),
                             ("gravel|rubble", "gravel", 1)):
        if re.search(words, n):
            return {"colors": [], "material": kind, "metres": 8.0 if low == 2 else 4.0, "low": low}
    return {"colors": [], "material": "dirt", "metres": 4.0, "low": 1}


def tinted(img: np.ndarray) -> bool:
    """Whether a detail texture has a colour of its own. It then tints the colour texture."""
    m = img.reshape(-1, 3).astype(np.float32).mean(0)
    return float(np.ptp(m)) > 14


def _pixels(a: np.ndarray) -> QPixmap:
    a = np.ascontiguousarray(a.astype(np.uint8))
    return QPixmap.fromImage(QImage(a.tobytes(), a.shape[1], a.shape[0], 3 * a.shape[1], QImage.Format_RGB888).copy())


class GroundThumbs:
    """Pictures of ground textures, made when they are shown. Key: (detail or color, name)."""
    small, big = (34, 34), (256, 256)

    def __init__(self, win):
        self.win, self.done = win, {}

    def get(self, key, size) -> QPixmap | None:
        if not key:
            return None
        if (key, size) not in self.done:
            f = (self.win.details if key[0] == "detail" else self.win.textures).get(key[1])
            try:
                a = dds.read_small(f, 64 if size == self.small else 512)[..., :3]
            except (OSError, ValueError, TypeError):
                a = np.full((4, 4, 3), 128, np.uint8)
            self.done[key, size] = _pixels(a).scaled(*size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return self.done[key, size]

    def label(self, key) -> str:
        if not key:
            return ""
        if key[0] == "color" and key[1].lower() in usual().get(self.win.detail.currentText().lower(), {}).get("colors", ()):
            return f"{key[1]}\nPR maps use it with {self.win.detail.currentText()}"
        return key[1]


def box(tip: str) -> PictureBox:
    q = PictureBox()
    q.setIconSize(QSize(*GroundThumbs.small))
    q.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    q.setMinimumContentsLength(14)
    q.setToolTip(tip)
    return q


def fill(q: PictureBox, kind: str, names) -> None:
    now = q.currentText()
    q.blockSignals(True)
    q.clear()
    for n in names:
        q.addItem(n, (kind, n))
    q.blockSignals(False)
    q.setCurrentIndex(q.findText(now, Qt.MatchFixedString))


def together(detail: np.ndarray, color: np.ndarray | None, repeat: int = 2) -> QPixmap:
    """Three pictures side by side: detail, colour, and the two multiplied as the game does it."""
    at = (np.arange(SIDE) * detail.shape[0] // SIDE)
    d = detail[at][:, at, :3].astype(np.float32)
    if color is None:
        c = np.full((SIDE, SIDE, 3), 110, np.float32)
    else:
        i, j = np.arange(SIDE) * color.shape[0] // SIDE, np.arange(SIDE) * color.shape[1] // SIDE
        c = color[i][:, j, :3].astype(np.float32)
    k = np.arange(SIDE) * repeat % SIDE
    both = np.clip(c * d[k][:, k] / 127.5, 0, 255)
    gap = 8
    px = QPixmap(3 * SIDE + 2 * gap, SIDE + 18)
    px.fill(Qt.transparent)
    p = QPainter(px)
    p.setPen(QColor(128, 134, 142))
    for n, (a, t) in enumerate(((d, "detail"), (c, "colour"), (both, "on the map"))):
        x = n * (SIDE + gap)
        p.drawPixmap(x, 0, _pixels(a))
        p.drawText(x, SIDE, SIDE, 18, Qt.AlignCenter, t)
    p.end()
    return px
