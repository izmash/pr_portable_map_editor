"""Plays many looping sounds at once: python mixer.py. A separate process, so it cannot freeze the window, and it
takes no resources when the preview is off.

Every line on stdin is JSON {"voices": {key: [file, left, right, loop]}}: what should be heard now. A voice that is gone
fades out. The end of stdin (the editor was closed) ends the program. Exit code 3: no sound device.
"""
import json
import queue
import random
import sys
import threading
from collections import OrderedDict

import numpy as np

FADE = 0.25                                             # seconds from silence to full volume
KEEP = 160 << 20                                        # bytes of decoded sounds kept in memory


class Mixer:
    """Adds the voices together. Knows nothing about files or sound devices."""

    def __init__(self, rate: int):
        self.rate, self.voices, self.want = rate, {}, {}

    def set(self, want: dict):
        self.want = want

    def missing(self, bank) -> list[str]:
        return list(dict.fromkeys(v[0] for v in self.want.values() if v[0] not in bank))

    def block(self, n: int, bank) -> np.ndarray:
        """(n, 2) float32. bank: file -> int16 samples, one channel."""
        out, step = np.zeros((n, 2), np.float32), n / (FADE * self.rate)
        for k, (f, *_, loop) in self.want.items():
            a = bank.get(f)
            if a is not None and len(a) and (k not in self.voices or self.voices[k][0] != f):
                self.voices[k] = [f, random.randrange(len(a)) if loop else 0, np.zeros(2, np.float32)]
        for k in list(self.voices):
            f, at, now = v = self.voices[k]
            a, w = bank.get(f), self.want.get(k)
            goal = np.array(w[1:3] if w else (0, 0), np.float32)
            if a is None or not len(a):
                del self.voices[k]
                continue
            new = now + np.clip(goal - now, -step, step)
            loop = w[3] if w else True
            if loop:
                s = np.take(a, np.arange(at, at + n), mode="wrap")
                v[1] = (at + n) % len(a)
            else:                                       # played once, then silent until it is out of range
                s = np.zeros(n, np.int16)
                p = a[at:at + n]
                s[:len(p)] = p
                v[1] = min(at + n, len(a))
            if now.any() or new.any():
                out += (s / 32768.0).astype(np.float32)[:, None] * (now + (new - now) * np.linspace(0, 1, n, dtype=np.float32)[:, None])
            v[2] = new
            if w is None and not new.any():
                del self.voices[k]
        loud = np.abs(out) > 0.8                        # many sounds at once get squeezed instead of crackling
        out[loud] = np.sign(out[loud]) * (0.8 + 0.2 * np.tanh((np.abs(out[loud]) - 0.8) / 0.2))
        return out


def main(report: bool) -> int:
    from PySide6.QtCore import QCoreApplication, QTimer, QUrl
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat, QAudioSink, QMediaDevices
    app = QCoreApplication(sys.argv[:1])
    dev = QMediaDevices.defaultAudioOutput()
    if dev.isNull():
        return 3
    fmt = dev.preferredFormat()
    if fmt.sampleFormat() not in (QAudioFormat.Float, QAudioFormat.Int16):
        fmt.setSampleFormat(QAudioFormat.Int16)
    rate, chan, real = fmt.sampleRate(), fmt.channelCount(), fmt.sampleFormat() == QAudioFormat.Float
    sink = QAudioSink(dev, fmt)
    sink.setBufferSize(fmt.bytesForDuration(180_000))
    port = sink.start()
    if port is None:
        return 3
    lines, mix, bank, busy = queue.Queue(), Mixer(rate), OrderedDict(), {}

    def read():
        for line in sys.stdin:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=read, daemon=True).start()

    def tell(**k):
        if report:
            print(json.dumps(k), flush=True)

    def decode(f: str):
        d, parts = QAudioDecoder(), []
        busy[f] = d
        q = QAudioFormat()
        q.setSampleRate(rate), q.setChannelCount(1), q.setSampleFormat(QAudioFormat.Int16)
        d.setAudioFormat(q)

        def ready():
            b = d.read()
            if b.isValid():
                parts.append(np.frombuffer(bytes(b.constData()), np.int16))

        def done(*_):
            if f in busy:
                bank[f] = np.concatenate(parts) if parts else np.zeros(0, np.int16)       # empty: cannot be played
                tell(file=f, seconds=round(len(bank[f]) / rate, 2))
                QTimer.singleShot(0, lambda: busy.pop(f, None))
        d.bufferReady.connect(ready), d.finished.connect(done), d.error.connect(done)
        d.setSource(QUrl.fromLocalFile(f))
        d.start()

    level = [0.0, 0]

    def tick():
        while not lines.empty():
            l = lines.get()
            if l is None:
                return app.exit(0)
            try:
                mix.set(json.loads(l)["voices"])
            except (ValueError, KeyError, TypeError):
                pass
        for f in mix.missing(bank):
            if f not in busy and len(busy) < 2:
                decode(f)
        used = {v[0] for v in mix.want.values()} | {v[0] for v in mix.voices.values()}
        for f in [f for f in bank if f not in used]:
            if sum(a.nbytes for a in bank.values()) < KEEP:
                break
            del bank[f]
        n = min(sink.bytesFree() // fmt.bytesPerFrame(), rate // 5)
        if n < rate // 100:
            return
        a = mix.block(n, bank)
        level[0], level[1] = max(level[0], float(np.abs(a).max())), level[1] + n
        if level[1] > rate // 2:
            tell(level=round(level[0], 4), voices=len(mix.voices))
            level[:] = 0.0, 0
        b = np.zeros((n, chan), np.float32)
        if chan == 1:
            b[:, 0] = a.mean(1)
        else:
            b[:, :2] = a
        port.write(b.tobytes() if real else (b * 32767).astype(np.int16).tobytes())
    t = QTimer(interval=20, timeout=tick)
    t.start()
    code = app.exec()
    sink.stop()
    return code


if __name__ == "__main__":
    sys.exit(main("--report" in sys.argv))
