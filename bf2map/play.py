"""Odtwarza jeden plik dźwiękowy: python play.py <plik> <głośność 0-1>. Osobny proces, bo odtwarzacz Qt potrafił zawiesić okno."""
import sys

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

if __name__ == "__main__":
    app = QCoreApplication(sys.argv)
    player, out = QMediaPlayer(), QAudioOutput()
    out.setVolume(float(sys.argv[2]))
    player.setAudioOutput(out)
    player.errorOccurred.connect(lambda *_: app.exit(3))
    player.mediaStatusChanged.connect(lambda s: s == QMediaPlayer.EndOfMedia and app.exit(0))
    player.setSource(QUrl.fromLocalFile(sys.argv[1]))
    player.play()
    sys.exit(app.exec())
