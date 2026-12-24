"""Ambient sounds and the sounds of ambStat effects, heard from where the camera is."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QProcess, QTimer
from PySide6.QtWidgets import QApplication

from . import objects as ob, sounds as sd


class Ambient(QObject):
    """Ten times a second decides what can be heard and tells the mixer. Off: no timer and no process."""

    def __init__(self, win, tools):
        super().__init__(win)
        v = win.cfg.get("ambient_volume")
        self.win, self.tools, self.on, self.volume = win, tools, False, min(max(v, 0), 100) / 100 if isinstance(v, int) else 0.7
        self.proc, self.sent, self._obj, self._fx, self._files = None, None, None, None, {}
        self.now: list = []
        self.timer = QTimer(self, interval=100, timeout=self._tick)

    def set_on(self, on: bool):
        if on != self.on:
            self.on = on
            self.timer.start() if on else self.stop()

    def stop(self):
        self.timer.stop()
        p, self.proc, self.sent, self.now = self.proc, None, None, []
        if p is not None:
            p.finished.disconnect(self._ended)
            p.closeWriteChannel()
            if not p.waitForFinished(400):
                p.kill()
                p.waitForFinished(1000)
            p.deleteLater()

    def _ended(self, code, status):
        self.proc.deleteLater()
        self.proc = None
        self.win.ambient_failed("There is no sound device" if code == 3 else "The sound player stopped working")

    def _file(self, f: str) -> str | None:
        """Path of the first file that exists. Several files: the game picks one at random, here always the first."""
        lv = self.win.lv.path
        if (f, lv) not in self._files:
            p = next((p for q in f.split(",") if (p := sd.locate(self.win.mod, lv, q))), None)
            self._files[f, lv] = str(p) if p else None
        return self._files[f, lv]

    def _effects(self):
        """(positions, [(file, volume, min, half, loop)]) of all sounds in effects on the map."""
        V = self.win.view
        key = V._obj, V._always, V._fx_source
        if self._obj is None or any(a is not b for a, b in zip(key, self._obj)):
            self._obj, P, S = key, [], []
            if V._fx_source is not None:
                for pose, kind, names in (V._obj[:3], V._always):
                    for i, n in enumerate(names):
                        L = V._fx_source.sounds(n)
                        for j in np.flatnonzero(np.asarray(kind) == i) if L else ():
                            R = ob.rotation(*pose[j, 3:6])
                            for p, *s in L:
                                P.append(pose[j, :3] + R @ p), S.append(tuple(s))
            self._fx = np.array(P).reshape(-1, 3), S
        return self._fx

    def heard(self) -> list:
        V = self.win.view
        return sd.heard(V.eye, V._axes()[0], self.tools.s, *(self._effects() if V.objects_on else (np.zeros((0, 3)), [])))

    def _tick(self):
        w, voices = self.win, {}
        self.now = []
        if w.lv is not None and QApplication.activeWindow() is not None and not w.isMinimized():
            self.now = self.heard()
            for k, f, l, r, loop in self.now:
                if p := self._file(f):
                    voices[k] = [p, round(l * self.volume, 3), round(r * self.volume, 3), loop]
        if self.tools.active:
            names = list(dict.fromkeys(Path(f.split(",")[0]).stem.replace("_", " ") for _, f, *_ in self.now))
            self.tools.near.setText("Heard now: " + ", ".join(names) if names else "Nothing can be heard here.")
        if voices == self.sent or not voices and self.proc is None:
            return
        if self.proc is None:
            self.proc = QProcess(self)
            self.proc.finished.connect(self._ended)
            self.proc.start(sys.executable, [str(Path(__file__).with_name("mixer.py"))])
        self.sent = voices
        self.proc.write((json.dumps({"voices": voices}) + "\n").encode())
