"""Główne okno edytora."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QProcess, QSize, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QIcon, QImage, QKeySequence, QPainter, QPalette,
                           QPen, QPixmap, QPolygonF, QShortcut)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QTableWidget, QTableWidgetItem, QToolBar, QToolButton, QVBoxLayout, QWidget)

from .i18n import LANG, LANGUAGES, _t, table
from . import dds, digging, edit, fields, geo, grass, growth, junctions, level, newlevel, osm, roads, updates
from .ui_game import GameTools
from .ui_map import MapTools
from .ui_mech import MechTools
from .ui_objects import ObjectTools
from .ui_sky import SkyTools
from .ui_plants import PlantThumbs, plant_key, plant_keys
from .ui_preview import AreaPreview
from .ui_roads import BIG, PictureBox, RoadBox, Thumbs
from .ui_shell import STYLE, FinishTools, Fold, NoWheel, Pages, Search, StartPage, bold_keys, fit, group, icon
from .ui_palette import Palette
from .ui_sound import SoundTools
from .ui_trench import TrenchTools
from .ui_lines import LineTools
from .view3d import LAYER_COLORS, View3D

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / "ustawienia.json"
ICON = Path(__file__).parent / "ikona" / "koparka.ico"
APP_ID = "izmash.bf2map"                                 # osobna pozycja na pasku zadań, a nie wspólna z Pythonem
BACKUPS = ROOT / "kopie_zapasowe"
DEFAULT_MOD = Path(r"C:\Program Files (x86)\Project Reality\Project Reality BF2\mods\pr_repo")
SIZES = [(_t("512 × 512 m (siatka 2 m)"), 257, 2), (_t("1024 × 1024 m (siatka 2 m)"), 513, 2),
         (_t("2048 × 2048 m (siatka 2 m)"), 1025, 2), (_t("4096 × 4096 m (siatka 4 m)"), 1025, 4),
         (_t("1024 × 1024 m (siatka 1 m)"), 1025, 1)]

TOOLS = [("raise", _t("Podnieś / obniż"), _t("Lewy przycisk podnosi, z Ctrl obniża.")),
         ("smooth", _t("Wygładź"), _t("Usuwa nierówności. Użyj przed postawieniem pola.")),
         ("flatten", _t("Wyrównaj"), _t("Zrównuje teren do wysokości miejsca kliknięcia.")),
         ("noise", _t("Nierówności"), _t("Dodaje drobne, losowe nierówności.")),
         ("ramp", _t("Równy zjazd"), _t("Przeciągnij od punktu A do B, żeby zrobić równy zjazd.")),
         ("cut", _t("Ostre cięcie"), _t("Wycina rów o stałej głębokości i stromych ścianach. Z Ctrl usypuje wał.")),
         ("trench", _t("Okop"), _t("Klikaj kolejne punkty. Dwuklik lub Enter kopie okop, Backspace cofa punkt, Esc anuluje.")),
         ("crater", _t("Kratery"), _t("Kliknij albo przeciągnij, żeby rozrzucić leje po wybuchach w obrębie pędzla.")),
         ("layer", _t("Maluj detalem"), _t("Maluje teksturę detalu widoczną z bliska, razem z teksturą koloru albo kolorem z palety. Ctrl + klik wybiera detal spod kursora, a przy palecie także kolor.")),
         ("color", _t("Maluj kolorem"), _t("Barwi colormapę. Ctrl + klik pobiera kolor z terenu.")),
         ("road", _t("Rysuj drogę"), _t("Klikaj kolejne punkty. Dwuklik lub Enter kończy, Backspace cofa punkt, Esc anuluje.")),
         ("roadedit", _t("Popraw drogę"), _t("Kliknij drogę, żeby ją wybrać, i przeciągaj punkty. Ctrl + klik na drodze dodaje punkt, na punkcie "
                                         "go usuwa. Delete usuwa drogę.")),
         ("junction", _t("Skrzyżowanie"), _t("Kliknij miejsce, gdzie schodzą się drogi. Kliknij istniejące, żeby je zmienić. Delete usuwa.")),
         ("field", _t("Maluj pole kępami"), _t("Dodaje kępy do wybranego pola, z Ctrl usuwa.")),
         ("poly", _t("Obrysuj pole"), _t("Klikaj narożniki, dwuklik lub Enter wypełnia pole. Esc anuluje.")),
         ("over", _t("Drzewa (overgrowth)"), _t("Maluje wybranym zestawem drzew i krzaków, z Ctrl usuwa.")),
         ("under", _t("Trawa (undergrowth)"), _t("Maluje wybranym zestawem trawy, z Ctrl usuwa."))]

# pytanie o ponowne uruchomienie pojawia się już w nowym języku, więc tłumaczy je set_language()
_LANG_ASK = "Język zmieni się po ponownym uruchomieniu programu. Uruchomić go ponownie teraz?"
_LANG_NOW, _LANG_LATER = "Uruchom ponownie", "Później"

# Działy w kolejności pracy nad mapą. Puste uzupełniają moduły ui_*.
SECTIONS = {_t("Teren"): ("raise", "smooth", "flatten", "noise", "ramp", "cut", "trench", "crater"), _t("Podłoże"): ("layer", "color"),
            _t("Drogi"): ("road", "roadedit", "junction"), _t("Pola"): ("poly", "field"), _t("Rośliny"): ("over", "under"),
            _t("Obiekty"): (), _t("Ruchome"): (), _t("Rozgrywka"): (), _t("Dźwięki"): (), _t("Na koniec"): ()}
ABOUT = {_t("Teren"): _t("wysokości, okopy, kratery"), _t("Podłoże"): _t("detal i kolor ziemi"), _t("Drogi"): _t("drogi i skrzyżowania"), _t("Pola"): _t("uprawy"),
         _t("Rośliny"): _t("drzewa i trawa"), _t("Obiekty"): _t("budynki, płoty, drobiazgi"), _t("Ruchome"): _t("windy, bramy, przyciski"),
         _t("Rozgrywka"): _t("flagi, bazy, pojazdy, granice"), _t("Dźwięki"): _t("odgłosy otoczenia"), _t("Na koniec"): _t("niebo, kontrola, minimapa, zapis")}
# dodatkowe słowa dla wyszukiwarki
WORDS = {"raise": _t("góra dół wzgórze rzeźba"), "smooth": _t("gładki"), "flatten": _t("płasko plac"), "ramp": _t("rampa skarpa stok"), "cut": _t("rów wał"),
         "trench": _t("transzeja"), "crater": _t("lej wybuch dziura"), "layer": _t("tekstura malowanie detail"), "color": _t("barwa colormap"),
         "road": _t("ulica ścieżka spline"), "roadedit": _t("ulica punkty usuń"), "junction": _t("rondo zjazd"), "poly": _t("zboże pszenica kukurydza"),
         "field": _t("zboże pszenica kukurydza kępy"), "over": _t("las krzaki"), "under": _t("krzaki"), "obj": _t("statics budynek dom usuń obróć"),
         "objadd": _t("statics budynek dom biblioteka model dym ogień efekt"), "objline": _t("płot mur słupy żywopłot"), "objbrush": _t("kamienie gruz śmieci"), "objtrench": _t("transzeja bunkier ziemianka"), "objpoles": _t("kabel przewód prąd druty linia energetyczna słup"), "objpipes": _t("rura rury gazociąg kolano zawór"),
         "objgroup": _t("gospodarstwo zestaw"), "gp": _t("flaga pojazd spawn usuń"), "gpflag": _t("aas insurgency cp cap baza main"), "gpcar": _t("czołg skrzynia ciężarówka"),
         "gpspawn": "spawn respawn", "gparea": _t("combat area zakaz dome"), "snd": "ambient", "sndadd": _t("ambient las rzeka"), "mech": _t("winda brama"),
         "mechadd": _t("winda brama drzwi szlaban most"), "mechbtn": _t("winda brama włącznik trigger"), "finish": _t("bf2editor lightmapy kompilacja")}


class Worker(QThread):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except InterruptedError:                     # przerwane na życzenie, np. przy zamykaniu programu
            pass
        except Exception as e:                       # błąd trafia do okna komunikatu
            traceback.print_exc()
            self.failed.emit(str(e) or type(e).__name__)


def spin(v, lo, hi, step=1.0, dec=1, suffix="") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    s.setSingleStep(step)
    s.setValue(v)
    s.setSuffix(suffix)
    return s


def buttons(dlg: QDialog, ok: str) -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    b.button(QDialogButtonBox.Ok).setText(ok)
    b.button(QDialogButtonBox.Cancel).setText(_t("Anuluj"))
    b.accepted.connect(dlg.accept)
    b.rejected.connect(dlg.reject)
    return b


def pixmap(img: np.ndarray, side: int) -> QPixmap:
    a = np.ascontiguousarray(img[::-1])
    q = QImage(a.tobytes(), a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(q.copy()).scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def read_heightmap(path: Path) -> np.ndarray:
    """Wczytuje obraz lub .raw jako float32 0..1 (albo metry dla float TIFF), wiersz 0 na południu."""
    if path.suffix.lower() == ".raw":
        d = path.read_bytes()
        for dtype in ("<u2", "u1"):
            n = len(d) // np.dtype(dtype).itemsize
            s = int(round(n ** 0.5))
            if s * s * np.dtype(dtype).itemsize == len(d):
                return np.frombuffer(d, dtype).reshape(s, s).astype(np.float32) / np.iinfo(dtype).max
        raise ValueError(_t("Plik .raw musi być kwadratowy, 16- lub 8-bitowy, bez nagłówka"))
    im = Image.open(path)
    if im.mode.startswith("I;16") or im.mode == "I":
        a = np.asarray(im).astype(np.float32) / 65535
    elif im.mode == "F":
        a = np.asarray(im, np.float32)
        a = np.where(np.isfinite(a) & (a > -1000), a, np.nan)
        a = np.nan_to_num(a, nan=float(np.nanmin(a)))
    else:
        a = np.asarray(im.convert("L")).astype(np.float32) / 255
    return a[::-1].copy()


class BlankDialog(QDialog):
    """Pusta, płaska mapa do rzeźbienia od zera."""

    def __init__(self, win, levels: Path):
        super().__init__(win)
        self.win, self.levels = win, levels
        self.setWindowTitle(_t("Nowa pusta mapa"))
        f = QFormLayout(self)
        self.name = QLineEdit(_t("moja_mapa"))
        self.name.setMinimumWidth(240)
        f.addRow(_t("Nazwa mapy"), self.name)
        self.size = QComboBox()
        self.size.addItems([t for t, *_ in SIZES])
        self.size.setCurrentIndex(2)
        f.addRow(_t("Rozmiar"), self.size)
        self.base = spin(50, 0, 2000, 1, 1, " m")
        self.base.setToolTip(_t("Zapas w dół na doliny, rzeki i okopy. Teren nie może zejść poniżej 0 m."))
        f.addRow(_t("Wysokość terenu"), self.base)
        self.ground = QComboBox()
        for l in level.DEFAULT_LAYERS:
            px = QPixmap(16, 16)
            px.fill(QColor(*l.color))
            self.ground.addItem(QIcon(px), l.name)
        self.ground.setCurrentIndex(1)
        f.addRow(_t("Podłoże"), self.ground)
        self.sea_on, self.sea = QCheckBox(_t("Woda na poziomie")), spin(40, 0, 2000, 0.25, 2, " m")
        self.sea.setEnabled(False)
        self.sea_on.toggled.connect(self.sea.setEnabled)
        f.addRow(self.sea_on, self.sea)
        note = QLabel(_t("Powstanie równa płaszczyzna. Rzeźbę, drogi i resztę dodasz narzędziami."), wordWrap=True)
        note.setStyleSheet("color:gray")
        f.addRow(note)
        f.addRow(buttons(self, _t("Utwórz mapę")))
        self.name.selectAll()

    def accept(self):
        try:
            check_name(self.levels, self.name.text())
        except ValueError as e:
            QMessageBox.warning(self, _t("Sprawdź dane"), str(e))
            return
        super().accept()

    def job(self):
        _, n, s = SIZES[self.size.currentIndex()]
        path, base, i = self.levels / self.name.text(), self.base.value(), self.ground.currentIndex()
        sea = self.sea.value() if self.sea_on.isChecked() else None
        tex = self.win.texture(Path(level.DEFAULT_LAYERS[i].color_texture.replace("\\", "/")).stem)

        def run(progress):
            lv = level.blank(path, n, s, base, max(100.0, base * 2))
            level.fill_ground(lv, i, tex)
            if sea is not None:
                lv.sea_level = sea
            return lv, _t("pusta mapa")
        return run


def check_name(levels: Path, name: str):
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError(_t("Nazwa mapy może zawierać tylko małe litery a-z, cyfry i podkreślenia."))
    if (levels / name).exists():
        raise ValueError(_t("Folder {0} już istnieje. Wybierz inną nazwę.").format(name))


class LocationDialog(QDialog):
    """Nowa mapa z prawdziwego miejsca albo z pliku heightmapy."""

    def __init__(self, parent, levels: Path, from_file: bool):
        super().__init__(parent)
        self.from_file, self.levels, self.worker = from_file, levels, None
        self.setWindowTitle(_t("Nowa mapa z heightmapy") if from_file else _t("Nowa mapa z prawdziwego miejsca"))
        lay = QHBoxLayout(self)
        f = QFormLayout()
        lay.addLayout(f)
        self.name = QLineEdit(_t("moja_mapa"))
        f.addRow(_t("Nazwa mapy"), self.name)
        if from_file:
            self.file = QLineEdit()
            b = QPushButton(_t("Wybierz…"), clicked=self._browse)
            r = QHBoxLayout()
            r.addWidget(self.file), r.addWidget(b)
            f.addRow(_t("Plik (.raw .png .tif)"), r)
            self.flip = QCheckBox(_t("Odwróć północ z południem"))
            f.addRow("", self.flip)
        else:
            self.coords = QLineEdit(placeholderText=_t("52.2297, 21.0122 albo link z Map Google"))
            self.coords.setMinimumWidth(300)
            f.addRow(_t("Środek mapy"), self.coords)
        self.size = QComboBox()
        for t, *_ in SIZES:
            self.size.addItem(t)
        self.size.setCurrentIndex(2)
        f.addRow(_t("Rozmiar"), self.size)
        self.auto = QCheckBox(_t("Zachowaj prawdziwe różnice wysokości"))
        self.auto.setChecked(not from_file)
        self.auto.setVisible(not from_file)
        f.addRow("", self.auto)
        self.hmin = spin(20, 0, 5000, 1, 1, " m")
        self.hmax = spin(80, 1, 8000, 1, 1, " m")
        f.addRow(_t("Najniższy punkt"), self.hmin)
        f.addRow(_t("Najwyższy punkt"), self.hmax)
        self.auto.toggled.connect(lambda v: self.hmax.setEnabled(not v))
        self.hmax.setEnabled(from_file)
        self.photo = QCheckBox(_t("Pobierz zdjęcie jako kolor terenu"))
        self.classify = QCheckBox(_t("Rozpoznaj trawę, ziemię i skały ze zdjęcia"))
        self.osm = QCheckBox(_t("Potem wczytaj drogi z OpenStreetMap"))
        self.sat = spin(0.9, 0, 2, 0.05, 2)
        self.bri = spin(0.85, 0.2, 2, 0.05, 2)
        self.preview = AreaPreview()
        self.preview.clear(_t("Wpisz współrzędne\ni kliknij Podgląd"))
        self.shown = None                               # współrzędne i rozmiar, dla których pobrano podgląd
        if not from_file:
            for w in (self.photo, self.classify, self.osm):
                w.setChecked(True)
                f.addRow("", w)
            f.addRow(_t("Jasność zdjęcia"), self.bri)
            f.addRow(_t("Nasycenie zdjęcia"), self.sat)
            self.pv = QPushButton(_t("Podgląd"), clicked=self._preview)
            f.addRow("", self.pv)
            side = QVBoxLayout()
            lay.addLayout(side)
            side.addWidget(self.preview)
            self.far = QCheckBox(_t("Pokaż otoczenie (secondary)"), checked=True)
            self.far.toggled.connect(self.preview.set_far)
            side.addWidget(self.far)
            side.addStretch(1)
            self.size.currentIndexChanged.connect(self._resized)
            self._resized()
            note = QLabel(_t("Polska: teren 1 m i ortofotomapa z Geoportalu.\nReszta świata: ok. 10–30 m, zdjęcia Sentinel-2."))
            note.setStyleSheet("color:gray")
            f.addRow("", note)
        f.addRow(buttons(self, _t("Utwórz mapę")))

    def _browse(self):
        p, _ = QFileDialog.getOpenFileName(self, _t("Heightmapa"), "", _t("Heightmapy (*.raw *.png *.tif *.tiff *.bmp *.jpg)"))
        if p:
            self.file.setText(p)

    def _resized(self, *_):
        _, n, s = SIZES[self.size.currentIndex()]
        self.preview.set_world((n - 1) * s)
        if self.shown and self.pv.isEnabled():
            self._preview()

    def _preview(self):
        try:
            lat, lon = geo.parse_coords(self.coords.text())
        except ValueError as e:
            self.preview.clear(str(e))
            return
        _, n, s = SIZES[self.size.currentIndex()]
        w = (n - 1) * s
        self.pv.setEnabled(False)
        self.preview.clear(_t("Pobieram podgląd…"))
        key = self.coords.text(), self.size.currentIndex()

        def job(progress):
            fr = geo.Frame(lat, lon)
            with ThreadPoolExecutor(3) as ex:           # serwery odpowiadają wolno, więc wszystko naraz
                h = ex.submit(geo.elevation, fr, -1.5 * w, -1.5 * w, 3 * w, 289, progress, False)
                far = ex.submit(geo.photo, fr, -1.5 * w, -1.5 * w, 3 * w, 512, progress)
                near = ex.submit(geo.photo, fr, -w / 2, -w / 2, w, 512, progress)
                return near.result(), far.result()[0], h.result()[0]

        def ok(res):
            (img, src), far, h = res
            self.pv.setEnabled(True)
            if key[1] != self.size.currentIndex():      # rozmiar zmieniony w trakcie pobierania
                self._preview()
                return
            self.shown, near = key, h[96:193, 96:193]
            self.preview.show_data(img, far, near, h)
            self.preview.setToolTip(src)
            self.setWindowTitle(_t("{0}. Teren ok. {1:.0f}–{2:.0f} m n.p.m.").format(src, near.min(), near.max()))

        def bad(msg):
            self.preview.clear(msg)
            self.pv.setEnabled(True)
        self.worker = Worker(job, self)
        self.worker.done.connect(ok)
        self.worker.failed.connect(bad)
        self.worker.start()

    def done(self, r):
        if self.worker:
            self.worker.wait()
        super().done(r)

    def accept(self):
        try:
            check_name(self.levels, self.name.text())
            if self.from_file:
                if not Path(self.file.text()).is_file():
                    raise ValueError(_t("Wskaż plik heightmapy."))
            else:
                geo.parse_coords(self.coords.text())
            if not self.auto.isChecked() and self.hmax.value() <= self.hmin.value():
                raise ValueError(_t("Najwyższy punkt musi być wyżej niż najniższy."))
        except ValueError as e:
            QMessageBox.warning(self, _t("Sprawdź dane"), str(e))
            return
        super().accept()

    def job(self):
        """Funkcja dla wątku roboczego: zwraca gotowy Level (jeszcze niezapisany)."""
        _, n, s = SIZES[self.size.currentIndex()]
        path, lo, hi = self.levels / self.name.text(), self.hmin.value(), self.hmax.value()
        if self.from_file:
            src, flip = Path(self.file.text()), self.flip.isChecked()

            def run(progress):
                progress(_t("Wczytuję heightmapę"))
                a = read_heightmap(src)
                if flip:
                    a = a[::-1]
                lv = level.blank(path, n, s)
                if a.shape != (n, n):
                    a = np.asarray(Image.fromarray(np.ascontiguousarray(a)).resize((n, n), Image.BICUBIC))
                lv.height[:] = a
                if a.max() > a.min():
                    lv.remap_heights(lo, hi)
                else:
                    lv.height[:] = lo
                level.extend_secondary(lv)
                lv.fit_height_range()
                return lv, _t("plik ") + src.name
            return run
        lat, lon = geo.parse_coords(self.coords.text())
        auto, want_photo, want_cls = self.auto.isChecked(), self.photo.isChecked(), self.classify.isChecked()
        bri, sat = self.bri.value(), self.sat.value()

        def run(progress):
            return build_real(path, n, s, lat, lon, lo, None if auto else hi, want_photo, want_cls, bri, sat, progress)
        return run


def build_real(path, n, s, lat, lon, lo, hi, want_photo=True, want_cls=True, bri=0.85, sat=0.9,
               progress=lambda t: None):
    """Składa mapę z danych geograficznych. hi=None zachowuje prawdziwe przewyższenia."""
    lv, fr, w = level.blank(path, n, s), geo.Frame(lat, lon), (n - 1) * s
    h, src = geo.elevation(fr, -w / 2, -w / 2, w, n, progress)
    m = level.SEC_N
    big, _ = geo.elevation(fr, -1.5 * w, -1.5 * w, 3 * w, 3 * (m - 1) + 1, progress, detailed=False)
    idx = np.linspace(0, n - 1, m).round().astype(int)
    coarse = h[np.ix_(idx, idx)]
    mid = big[m - 1:2 * m - 1, m - 1:2 * m - 1]
    big += np.median(coarse - mid)            # wspólny poziom odniesienia obu źródeł
    r = np.arange(big.shape[0])
    edge = lambda a: np.clip(a - (m - 1), 0, m - 1)
    dist = np.maximum(np.maximum((m - 1) - r, r - 2 * (m - 1)), 0)
    D = np.maximum(dist[:, None], dist[None])
    fix = (coarse - big[m - 1:2 * m - 1, m - 1:2 * m - 1])[np.ix_(edge(r), edge(r))]
    big += fix * np.clip(1 - D / 40, 0, 1)    # dopasowuje otoczenie do krawędzi mapy
    lv.height[:] = h
    for k, (x, z) in level.SECONDARY.items():
        a, b = (z + 1) * (m - 1), (x + 1) * (m - 1)
        lv.secondary[k] = big[a:a + m, b:b + m].copy()
    lv.remap_heights(lo, lo + max(float(h.max() - h.min()), 1.0) if hi is None else hi)
    note = src
    if want_photo:
        c = lv.color.shape[0]
        img, psrc = geo.photo(fr, -w / 2, -w / 2, w, c, progress)
        note += ", " + psrc
        if want_cls:
            progress(_t("Rozpoznaję rodzaj podłoża"))
            lv.weights[:] = geo.classify(img, lv.height, lv.scale)
            lv.update_materials()
        lv.color[:] = geo.grade(img, bri, 1.0, sat)
        far, _ = geo.photo(fr, -1.5 * w, -1.5 * w, 3 * w, 1536, progress)
        far = geo.grade(far, bri, 1.0, sat)
        for i, (x, z) in enumerate(level.SEC_COLOR_ORDER):
            lv.sec_color[i] = far[(z + 1) * 512:(z + 2) * 512, (x + 1) * 512:(x + 2) * 512]
    lv.mark_all()
    lv.geo = lat, lon
    lv.dirty.add("geo")
    return lv, note


KIND_COLORS = {"main": "#ffffff", "local": "#ffe14d", "street": "#d0d4d8", "cobble": "#ff9b3d", "gravel": "#8fb7ff",
               "dirt": "#d98a4e", "drive": "#9aa0a6", "path": "#7fd07f"}


class OsmDialog(QDialog):
    """Pobiera drogi z OpenStreetMap i pozwala dobrać do nich rodzaje dróg z moda."""

    def __init__(self, win: "MainWindow", auto: bool):
        super().__init__(win)
        self.win, self.lv, self.net, self.worker = win, win.lv, None, None
        self.setWindowTitle(_t("Drogi z OpenStreetMap"))
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        lay.addLayout(left)
        f = QFormLayout()
        left.addLayout(f)
        self.coords = QLineEdit(placeholderText=_t("52.2297, 21.0122 albo link z Map Google"))
        if self.lv.geo:
            self.coords.setText("{:.6f}, {:.6f}".format(*self.lv.geo))
        f.addRow(_t("Środek mapy"), self.coords)
        self.get = QPushButton(_t("Pobierz drogi"), clicked=self.download)
        f.addRow("", self.get)
        self.info = QLabel(wordWrap=True)
        self.info.setText("" if self.lv.geo else _t("Ta mapa nie ma zapisanego położenia. Podaj środek prawdziwego miejsca. Północ mapy musi być "
                                                    "prawdziwą północą, a skala 1:1."))
        f.addRow(self.info)
        g = QGridLayout()
        left.addLayout(g)
        for c, t in enumerate((_t("Drogi w terenie"), _t("Znaleziono"), _t("Rodzaj drogi w grze"))):
            g.addWidget(QLabel(f"<b>{t}</b>"), 0, c)
        self.rows = {}
        for r, k in enumerate(osm.KINDS, 1):
            px = QPixmap(14, 14)
            px.fill(QColor(KIND_COLORS[k.key]))
            on, n, combo = QCheckBox(k.label), QLabel("–"), RoadBox()
            on.setIcon(QIcon(px))
            n.setMinimumWidth(n.fontMetrics().horizontalAdvance(_t("9999, razem 999.9 km")) + 8)
            on.setChecked(k.on)
            on.toggled.connect(self.redraw)
            for i in range(win.road_type.count()):
                combo.addItem(win.road_type.itemText(i), win.road_type.itemData(i))
            combo.setCurrentIndex(max(combo.findData(k.template.lower()), 0))
            combo.set_thumbs(win.thumbs)
            combo.setMinimumContentsLength(27)
            for c, w in enumerate((on, n, combo)):
                g.addWidget(w, r, c)
            self.rows[k.key] = on, n, combo
        self.level_on, self.paint_on = QCheckBox(_t("Wyrównaj teren pod drogami")), QCheckBox(
            _t("Maluj detal pod drogami (kolor terenu zostaje)"))
        self.junc_on = QCheckBox(_t("Zrób skrzyżowania"))
        for c in (self.level_on, self.paint_on, self.junc_on):
            c.setChecked(True)
            left.addWidget(c)
        self.old = [r for r in win.roads if r.name.lower().startswith(osm.PREFIX)]
        self.replace = QCheckBox(_t("Zastąp drogi wczytane wcześniej z OpenStreetMap ({0})").format(len(self.old)))
        self.replace.setChecked(True)
        self.replace.setVisible(bool(self.old))
        left.addWidget(self.replace)
        note = QLabel(osm.ATTRIBUTION + _t(". Podaj to źródło w opisie mapy."), wordWrap=True)
        note.setStyleSheet("color:gray")
        left.addWidget(note)
        left.addStretch(1)
        self.box = buttons(self, _t("Wczytaj drogi"))
        self.box.button(QDialogButtonBox.Ok).setEnabled(False)
        self.get.setAutoDefault(False)
        left.addWidget(self.box)
        side, n = 560, self.lv.color.shape[0]
        self.back = pixmap(self.lv.color[::max(n // 1024, 1), ::max(n // 1024, 1)], side)
        self.view = QLabel()
        self.view.setPixmap(self.back)
        lay.addWidget(self.view)
        if auto and self.lv.geo:
            self.download()

    def download(self):
        try:
            self.geo = geo.parse_coords(self.coords.text())
        except ValueError as e:
            self.info.setText(str(e))
            return
        self.get.setEnabled(False)
        self.info.setText(_t("Pobieram drogi…"))
        fr, half = geo.Frame(*self.geo), self.lv.half
        self.worker = Worker(lambda pr: osm.build(osm.fetch(fr, half, pr), fr, half), self)
        self.worker.progress.connect(self.info.setText)
        self.worker.done.connect(self.ready)
        self.worker.failed.connect(lambda m: (self.info.setText(m), self.get.setEnabled(True)))
        self.worker.start()

    def ready(self, net):
        self.net = net
        self.get.setEnabled(True)
        s = net.summary()
        for k, (_, n, _) in self.rows.items():
            c, d = s.get(k, (0, 0))
            n.setText(_t("{0}, razem {1:.1f} km").format(c, d / 1000) if c else "–")
        self.redraw()

    def redraw(self, *_):
        if self.net is None:
            return
        px = QPixmap(self.back)
        p, k, h = QPainter(px), px.width() / self.lv.world, self.lv.half
        p.setRenderHint(QPainter.Antialiasing)
        n = 0
        for l in self.net.lines:
            if self.rows[l.kind][0].isChecked():
                n += 1
                line = QPolygonF([QPointF((x + h) * k, (h - z) * k) for x, z in l.pts])
                for color, w in (("#101418", 4.0), (KIND_COLORS[l.kind], 2.2 if l.kind == "main" else 1.5)):
                    p.setPen(QPen(QColor(color), w))
                    p.drawPolyline(line)
        p.setPen(QPen(QColor("#ff3b3b"), 2))
        for x, z in self.net.bridges:
            p.drawEllipse(QPointF((x + h) * k, (h - z) * k), 6, 6)
        p.end()
        self.view.setPixmap(px)
        t = _t("Do wczytania: {0} dróg.").format(n) if self.net.lines else _t("W tym miejscu OpenStreetMap nie ma dróg.")
        if n > 380:
            t += _t(" To więcej niż na jakiejkolwiek mapie PR (najwięcej, 383, ma Muttrah). Wyłącz mniej ważne rodzaje.")
        if self.net.bridges:
            t += _t(" Pominięte mosty: {0} (czerwone kółka). Tam postaw obiekt mostu.").format(len(self.net.bridges))
        self.info.setText(t)
        self.box.button(QDialogButtonBox.Ok).setEnabled(n > 0)

    def done(self, r):
        if self.worker:
            self.worker.wait()
        super().done(r)

    def job(self):
        """Funkcja dla wątku roboczego: (drogi po zmianie, pociągnięcie terenu, ile nowych, skrzyżowania, ile za ciasnych)."""
        win, net, lv, T = self.win, self.net, self.lv, self.win.templates
        choice = {k: combo.currentData() for k, (on, _, combo) in self.rows.items() if on.isChecked()}
        drop = {id(r) for r in self.old} if self.replace.isChecked() else set()
        keep = [r for r in win.roads if id(r) not in drop]
        level_on = self.level_on.isChecked()
        layers = {k: win.layer_for(T[k]) for k in choice.values()} if self.paint_on.isChecked() else None
        junc_on, have, radius = self.junc_on.isChecked(), list(win.junctions), win.junc_radius.value()
        shoulder, smooth, band = win.shoulder.value(), win.road_smooth.value(), win.road_band.value() / 100

        def run(progress):
            progress(_t("Wyznaczam przebieg dróg"))
            new = osm.to_roads(net, choice, T, {r.name for r in keep})
            st = edit.Stroke(lv)
            osm.shape(st, new, T, level_on, shoulder, smooth, layers, band, progress)
            js, bad = have, 0
            if junc_on:
                progress(_t("Robię skrzyżowania"))
                js, bad = junctions.find(keep + new, T, radius)
                js = have + [j for j in js if all(np.hypot(j.x - h.x, j.z - h.z) > 9 for h in have)]
                sh, gone = junctions.shapes(js, keep + new, T, win.look)
                js = [j for j in js if j in sh]                 # po podmianie dróg część starych znika
                if level_on:
                    for j in js:
                        if j not in have:
                            junctions.level_ground(st, sh[j], shoulder)
            return keep + new, st, len(new), js, bad
        return run


class LibraryDialog(QDialog):
    """Zestawy roślin z innych map moda."""

    def __init__(self, parent, kind, items):
        super().__init__(parent)
        self.setWindowTitle(_t("{0}: zestawy z map PR").format(growth.NAMES[kind]))
        self.resize(1080, 620)
        self.items, self.kind, self.plants = items, kind, parent.plants
        lay = QVBoxLayout(self)
        self.find = QLineEdit(placeholderText=_t("Szukaj po mapie, nazwie albo roślinie, np. kassel, fir, birch"))
        self.find.textChanged.connect(self.filter)
        lay.addWidget(self.find)
        self.list = QListWidget()
        self.list.setIconSize(QSize(148, 44))
        self.list.setUniformItemSizes(True)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        r = QHBoxLayout()
        lay.addLayout(r, 1)
        r.addWidget(self.list, 1)
        self.view = QLabel(alignment=Qt.AlignTop | Qt.AlignLeft)
        self.view.setFixedWidth(420)
        r.addWidget(self.view)
        self.list.currentRowChanged.connect(self.show_plants)
        self.list.verticalScrollBar().valueChanged.connect(self.icons)
        self.plants.ready.connect(self.show_plants)
        lay.addWidget(buttons(self, _t("Dodaj")))
        self.filter()

    def filter(self):
        q = self.find.text().lower().split()
        self.list.clear()
        for i, (lvl, m) in enumerate(self.items):
            what = list(dict.fromkeys(d.get("geometry") or d.get("Texture", "?") for _, d in m.types))
            text = f"{lvl}  ·  {m.name}\n{', '.join(what)}"
            if all(w in text.lower() for w in q):
                it = QListWidgetItem(text)
                it.setData(Qt.UserRole, i)
                it.setSizeHint(QSize(200, 50))
                self.list.addItem(it)
        self.list.setCurrentRow(0)
        self.icons()

    def keys(self, it):
        lvl, m = self.items[it.data(Qt.UserRole)]
        return plant_keys(self.kind, m, lvl)

    def icons(self, *_):
        """Obrazki tylko dla widocznych wierszy."""
        a = self.list.indexAt(QPoint(5, 5)).row()
        for i in range(max(a, 0), min(max(a, 0) + self.list.height() // 50 + 2, self.list.count())):
            self.list.item(i).setIcon(self.plants.strip(self.keys(self.list.item(i))))

    def show_plants(self, *_):
        it = self.list.currentItem()
        self.view.setPixmap(self.plants.sheet(self.keys(it), 414, 3, 9) if it else QPixmap())
        self.icons()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.icons()

    def chosen(self):
        it = self.list.currentItem()
        return self.items[it.data(Qt.UserRole)][1] if it else None


class PlantsDialog(QDialog):
    """Tabela roślin jednego zestawu."""

    def __init__(self, parent, kind, mat, names):
        super().__init__(parent)
        self.setWindowTitle(_t("Rośliny w zestawie {0}").format(mat.name))
        self.resize(1060, 520)
        self.keys, self.kind, self.plants = list(growth.KEYS[kind]), kind, parent.plants
        lay = QVBoxLayout(self)
        self.table = QTableWidget(0, len(self.keys) + 1)
        self.table.setHorizontalHeaderLabels([_t("Nazwa")] + [growth.LABELS[k] for k in self.keys])
        self.extra = [{k: v for k, v in d.items() if k not in self.keys} for _, d in mat.types]
        self.names = names
        for n, d in mat.types:
            self.row(n, d)
        self.table.setIconSize(QSize(64, 64))
        self.table.verticalHeader().setDefaultSectionSize(70)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, 210)
        if kind == "over":
            self.table.setColumnWidth(1, 270)
        self.table.itemChanged.connect(self.pictures)
        self.plants.ready.connect(self.pictures)
        self.pictures()
        lay.addWidget(self.table)
        r = QHBoxLayout()
        r.addWidget(QPushButton(_t("Dodaj roślinę"), clicked=self.add, autoDefault=False))
        r.addWidget(QPushButton(_t("Usuń zaznaczoną"), clicked=self.remove, autoDefault=False))
        r.addStretch(1)
        lay.addLayout(r)
        if kind == "over":
            lay.addWidget(QLabel(_t("Gęstość 1 to ok. 10 roślin na hektar. Odstępy liczą się w promieniach modelu.")))
        lay.addWidget(buttons(self, _t("Zastosuj")))

    def row(self, name, d):
        i = self.table.rowCount()
        self.table.insertRow(i)
        self.table.setItem(i, 0, QTableWidgetItem(name))
        for c, k in enumerate(self.keys, 1):
            v = d.get(k, growth.KEYS[self.kind][k])
            if k == "geometry":
                w = PictureBox()
                w.setEditable(True)
                w.setIconSize(QSize(32, 32))
                for n in self.names:
                    w.addItem(n, n)
                w.setCurrentIndex(w.findText(v, Qt.MatchFixedString))
                w.setCurrentText(v)
                w.set_thumbs(self.plants)
                w.currentTextChanged.connect(self.pictures)
                self.table.setCellWidget(i, c, w)
            else:
                self.table.setItem(i, c, QTableWidgetItem(v))

    def pictures(self, *_):
        """Obrazek rośliny przy jej nazwie, także po zmianie modelu albo tekstury."""
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            d = dict(self.extra[r]) if r < len(self.extra) else {}
            for c, k in enumerate(self.keys, 1):
                w, it = self.table.cellWidget(r, c), self.table.item(r, c)
                d[k] = w.currentText() if w else it.text() if it else ""
            px = self.plants.get(plant_key(self.kind, d), (64, 64))
            if px and self.table.item(r, 0):
                self.table.item(r, 0).setIcon(QIcon(px))
        self.table.blockSignals(False)

    def add(self):
        used, i = {self.table.item(r, 0).text() for r in range(self.table.rowCount())}, 1
        while f"roslina_{i}" in used:
            i += 1
        self.extra.append({})
        self.row(f"roslina_{i}", {"geometry": self.names[0] if self.names else ""} if self.kind == "over" else {})

    def remove(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            del self.extra[r]

    def types(self):
        out = []
        for r in range(self.table.rowCount()):
            d = {}
            for c, k in enumerate(self.keys, 1):
                w = self.table.cellWidget(r, c)
                d[k] = (w.currentText() if w else self.table.item(r, c).text()).strip() or growth.KEYS[self.kind][k]
            name = re.sub(r"\W+", "_", self.table.item(r, 0).text().strip()) or f"roslina_{r + 1}"
            out.append((name, d | self.extra[r]))
        return out

    def accept(self):
        for n, d in self.types():
            for k, v in d.items():
                if k in growth.KEYS[self.kind] and k not in ("geometry", "Mesh", "Texture") and not re.fullmatch(
                        r"-?[\d.]+( -?[\d.]+)?", v):
                    QMessageBox.warning(self, _t("Zła wartość"), _t("{0}: „{1}” musi być liczbą, z kropką.").format(n, growth.LABELS[k]))
                    return
            if self.kind == "over" and not d["geometry"]:
                QMessageBox.warning(self, _t("Brak modelu"), _t("{0}: wybierz model.").format(n))
                return
        super().accept()


class HeightDialog(QDialog):
    def __init__(self, parent, lv):
        super().__init__(parent)
        self.setWindowTitle(_t("Zakres wysokości"))
        f = QFormLayout(self)
        lo, hi = float(lv.height.min()), float(lv.height.max())
        f.addRow(QLabel(_t("Teraz: od {0:.1f} m do {1:.1f} m").format(lo, hi)))
        self.lo, self.hi = spin(lo, 0, 5000, 1, 1, " m"), spin(hi, 1, 8000, 1, 1, " m")
        self.sea_on = QCheckBox(_t("Woda na poziomie"))
        self.sea_on.setChecked(lv.sea_level > -1000)
        self.sea = spin(max(lv.sea_level, 0), 0, 5000, 0.25, 2, " m")
        f.addRow(_t("Najniższy punkt"), self.lo)
        f.addRow(_t("Najwyższy punkt"), self.hi)
        f.addRow(self.sea_on, self.sea)
        f.addRow(buttons(self, _t("Zastosuj")))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        p = QApplication.palette()                       # barwa zaznaczeń taka sama jak reszty okna, a nie z ustawień Windows
        for role in (QPalette.Highlight, QPalette.Accent):
            p.setColor(role, QColor("#2f7dd1"))
        p.setColor(QPalette.HighlightedText, QColor("white"))
        QApplication.setPalette(p)
        self.cfg = json.loads(SETTINGS.read_text("utf-8")) if SETTINGS.exists() else {}
        self.mod = Path(self.cfg.get("mod", DEFAULT_MOD))
        self.lv, self.history, self.stroke = None, edit.History(), None
        self.fields: list[fields.Field] = []
        self.fields_dirty, self.new_level, self.worker = False, False, None
        self.crops, self.textures, self.details, self.templates = {}, {}, {}, {}
        self.roads: list[roads.Road] = []
        self.road_disk: dict[str, roads.Road] = {}
        self.road_pts, self.held, self._ribbons, self._filling = [], None, {}, False
        self.h_saved = None
        self.junctions: list[junctions.Junction] = []
        self.junc_disk, self._shapes, self._looks, self.junc_sel = {}, {}, {}, None
        self.growth: dict[str, growth.Growth] = {}
        self.scatter, self.meshes, self._block, self.trees_on = growth.Scatter(), None, {}, True
        self.trench_pts = []
        self.tool, self.tint, self.poly, self.ramp_a, self.target = "raise", (110, 95, 60), [], None, 0.0
        self.palettes: list[Palette] = []
        self.view = View3D()
        self.view.road_loader = self._road_images
        self.ext, self.owner = [], {}
        self.setCentralWidget(self.view)
        self.ext = [ObjectTools(self), GameTools(self), SkyTools(self), MapTools(self), SoundTools(self), MechTools(self), TrenchTools(self), LineTools(self)]
        self.ext.append(FinishTools(self))
        self.owner = {t[0]: e for e in self.ext for t in e.TOOLS}
        self._build_menu()
        self._build_panel()
        v = self.view
        v.hovered.connect(self._hover)
        v.pressed.connect(self._press)
        v.dragged.connect(self._drag)
        v.released.connect(self._release)
        v.double_clicked.connect(lambda x, z: self.owner[self.tool].double(x, z) if self.tool in self.owner else {
            "poly": self._finish_poly, "road": self._finish_road, "trench": self._finish_trench}.get(self.tool, lambda: None)())
        v.resize_brush.connect(lambda k: self.tool in self.owner and self.owner[self.tool].wheel(k)
                               or self.radius.setValue(self.radius.value() * k))
        self._load_mod()
        self.wheel = NoWheel(self)
        self.wheel.cover(self.dock)
        for q in self.dock.findChildren(QListWidget):
            q.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._select_tool("raise")
        self.start = StartPage(self)
        self._title()
        self.resize(1500, 900)

    # ---- budowa okna ----
    def whole_map(self) -> dict[str, list]:
        """Polecenia działające na całej mapie, według działów. Są w panelu, w menu Mapa i w wyszukiwarce."""
        O, S, M, D = self.ext[0], self.ext[2], self.ext[3], self.ext[4]
        return {_t("Teren"): [(_t("Zakres wysokości i poziom wody…"), self.heights), (_t("Wygładź całą mapę"), self.smooth_all)],
                _t("Podłoże"): [(_t("Nałóż obraz jako kolor ziemi…"), self.import_image)],
                _t("Drogi"): [(_t("Wczytaj drogi z OpenStreetMap…"), self.import_osm), (_t("Zrób brakujące skrzyżowania"), self.all_junctions)],
                _t("Pola"): [(_t("Scal pola w obiekty i zapisz"), self.export_fields)],
                _t("Rośliny"): [(_t("Usuń rośliny z dróg i pól"), self.clear_growth)],
                _t("Obiekty"): [(_t("Postaw budynki z OpenStreetMap…"), O.osm_buildings)],
                _t("Dźwięki"): [(_t("Rozstaw dźwięki automatycznie…"), D.auto)],
                _t("Na koniec"): [(_t("Niebo, słońce, mgła i woda…"), S.open), (_t("Sprawdź mapę…"), O.check), (_t("Minimapa…"), M.open)]}

    def _build_menu(self):
        def act(menu, text, fn, key=None, pic=None, on=None):
            """on: przełącznik z podanym stanem początkowym."""
            a = QAction(text, self)
            if on is None:
                a.triggered.connect(lambda *_: fn())
            else:
                a.setCheckable(True)
                a.setChecked(on)
                a.toggled.connect(fn)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setToolTip(f"{text.rstrip('…')} ({key})")
            if pic:
                a.setIcon(icon(pic))
            menu.addAction(a)
            return a
        S = self.ext[2]
        m = self.menuBar().addMenu(_t("Plik"))
        a_real = act(m, _t("Nowa mapa z prawdziwego miejsca…"), lambda: self.new_map(False), "Ctrl+N")
        a_file = act(m, _t("Nowa mapa z heightmapy…"), lambda: self.new_map(True))
        a_blank = act(m, _t("Nowa pusta mapa…"), self.new_blank)
        m.addSeparator()
        a_open = act(m, _t("Otwórz mapę…"), self.open_dialog, "Ctrl+O", "otworz")
        self.m_recent = m.addMenu(_t("Ostatnio otwierane"))
        self.m_recent.aboutToShow.connect(self._fill_recent)
        self.a_save = act(m, _t("Zapisz"), self.save, "Ctrl+S", "zapisz")
        m.addSeparator()
        act(m, _t("Pokaż kopie zapasowe"), lambda: (BACKUPS.mkdir(exist_ok=True), QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(BACKUPS)))))
        act(m, _t("Wybierz folder moda…"), self.choose_mod)
        m = self.menuBar().addMenu(_t("Edycja"))
        self.a_undo = act(m, _t("Cofnij"), lambda: self._undo(True), "Ctrl+Z", "cofnij")
        self.a_redo = act(m, _t("Ponów"), lambda: self._undo(False), "Ctrl+Y", "ponow")
        m = self.m_map = self.menuBar().addMenu(_t("Mapa"))
        keys = {_t("Sprawdź mapę…"): ("Ctrl+K", "sprawdz"), _t("Minimapa…"): ("Ctrl+M", "minimapa")}
        self.a_whole = {}
        for sec, A in self.whole_map().items():
            m.addSection(sec)
            for t, fn in A:
                self.a_whole[t] = act(m, t, fn, *keys.get(t, ()))
        m = self.menuBar().addMenu(_t("Widok"))
        g, modes = QActionGroup(self), []
        for k, (i, t) in enumerate(((0, _t("Kolor i detal")), (4, _t("Sam kolor")), (1, _t("Warstwy detalu")),
                                    (2, _t("Wysokości z warstwicami")), (3, _t("Sama rzeźba")))):
            a = act(m, t, lambda on, i=i: on and self._mode(i), f"F{k + 1}", on=i == 0)
            g.addAction(a)
            modes.append(a)
        m.addSeparator()
        self.toggles = []
        self.a_trees = act(m, _t("Drzewa"), self._trees_toggled, "F6", _t("Rośliny"), True)
        self.a_grass = act(m, _t("Trawa"), lambda on: (setattr(self.view, "grass_on", on), self.view.update()), "F9", "trawa", True)
        a_objs = act(m, _t("Obiekty"), lambda on: (setattr(self.view, "objects_on", on), self.view.update()), "F7", _t("Obiekty"), True)
        self.a_fx = act(m, _t("Dym i ogień"), lambda on: (setattr(self.view, "effects_on", on), self.view.update()), "Shift+F7", on=True)
        S.a_on = act(m, _t("Światło jak w grze"), S.show_env, "F8", "swiatlo", False)
        a_grid = act(m, _t("Siatka"), lambda on: (setattr(self.view, "grid", on), self.view.update()), "G", "siatka", True)
        m.addSeparator()
        a_top = act(m, _t("Widok z góry"), self.view.top_view, "T", "gora")
        self.a_walk = act(m, _t("Chodź jako żołnierz"), self._walk_toggled, "C", "zolnierz", False)
        self.a_walk.setIconText(_t("Żołnierz"))
        self.view.walking.connect(self.a_walk.setChecked)
        m = self.menuBar().addMenu(_t("Pomoc"))
        act(m, _t("Sterowanie i skróty"), self.help, "F12")
        act(m, _t("Utwórz skrót na pulpicie"), self.shortcut)
        m.addSeparator()
        act(m, _t("Sprawdź aktualizacje…"), self.check_updates)
        self.a_auto = act(m, _t("Sprawdzaj aktualizacje przy starcie"), self._auto_updates, on=self.cfg.get("aktualizacje", True))
        self.b_update = QPushButton(objectName="update", clicked=lambda: self.offer_update(self.news))
        self.b_update.hide()
        self.menuBar().setCornerWidget(self.b_update)
        self.news: list[dict] = []
        m.addSeparator()
        m = m.addMenu("Język / Language")
        g = QActionGroup(self)
        for k, name in LANGUAGES.items():
            g.addAction(act(m, name, lambda on, k=k: on and self.set_language(k), on=k == LANG))
        self.lang_menu = m

        bar = QToolBar(_t("Pasek"), self)
        bar.setMovable(False)
        bar.setIconSize(QSize(20, 20))
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        bar.toggleViewAction().setEnabled(False)
        self.addToolBar(Qt.TopToolBarArea, bar)

        def drop(text, pic, *acts, menu=None, main=None):
            b = QToolButton(text=text, icon=icon(pic), toolButtonStyle=Qt.ToolButtonTextBesideIcon)
            if main:
                b.setPopupMode(QToolButton.MenuButtonPopup)
                b.clicked.connect(main.trigger)
            else:
                b.setPopupMode(QToolButton.InstantPopup)
            q = menu or QMenu(b)
            for a in acts:
                q.addAction(a)
            b.setMenu(q)
            bar.addWidget(b)
            return b
        drop(_t("Nowa ▾"), "nowa", a_real, a_file, a_blank)
        drop(_t("Otwórz"), "otworz", menu=self.m_recent, main=a_open)
        bar.addAction(self.a_save)
        bar.addSeparator()
        for a in (self.a_undo, self.a_redo):
            bar.addAction(a)
            bar.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly)
        bar.addSeparator()
        self.b_mode = drop(_t("Podgląd ▾"), "widok", *modes)
        self.toggles = [self.a_trees, self.a_grass, a_objs, S.a_on, a_grid, a_top, self.a_walk]
        for a in self.toggles:
            bar.addAction(a)
        q = QWidget()
        q.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(q)
        self.map_only = [self.a_save, self.b_mode, self.a_trees, self.a_grass, a_objs, S.a_on, a_grid, a_top, self.a_walk, *modes, *self.a_whole.values()]
        self.bar = bar

    def _build_panel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.sections = {n: list(v) for n, v in SECTIONS.items()}
        self.tips = {t[0]: t for t in TOOLS}
        for e in filter(lambda e: e.TOOLS, self.ext):
            self.sections.setdefault(e.SECTION, []).extend(t[0] for t in e.TOOLS)
            self.tips.update({t[0]: t for t in e.TOOLS})
        self.last_tool: dict[str, str] = {}
        # działy: pasek po lewej
        rail = self.rail = QToolBar(_t("Działy"), self, objectName="rail")
        rail.setMovable(False)
        rail.setIconSize(QSize(24, 24))
        rail.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        rail.toggleViewAction().setEnabled(False)
        self.addToolBar(Qt.LeftToolBarArea, rail)
        grp, self.sec_btns = QActionGroup(self), {}
        for i, n in enumerate(self.sections):
            a = QAction(icon(n), n, self, checkable=True)
            a.setShortcut(QKeySequence(str((i + 1) % 10)))
            a.setToolTip(_t("{0}: {1} (klawisz {2})").format(n, ABOUT.get(n, ''), (i + 1) % 10))
            a.triggered.connect(lambda _=0, n=n: self._select_tool(self.last_tool.get(n, self.sections[n][0])))
            grp.addAction(a)
            rail.addAction(a)
            self.sec_btns[n] = a
        # narzędzia działu
        self.head = QLabel(objectName="head")
        lay.addWidget(self.head)
        self.tool_btns, self.tool_boxes = {}, {}
        for n, keys in self.sections.items():
            box, grp = QWidget(), QButtonGroup(self)
            g = QGridLayout(box)
            g.setContentsMargins(0, 2, 0, 2)
            g.setSpacing(4)
            for i, k in enumerate(keys):
                b = QToolButton(text=self.tips[k][1], checkable=True, toolTip=self.tips[k][2], objectName="tool")
                b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                b.clicked.connect(lambda _=0, k=k: self._select_tool(k))
                grp.addButton(b)
                self.tool_btns[k] = b
                g.addWidget(b, i // 2, i % 2, 1, 2 if i == len(keys) - 1 and i % 2 == 0 else 1)
            self.tool_boxes[n] = box
            lay.addWidget(box)
        self.hint = QLabel(wordWrap=True, objectName="hint", textFormat=Qt.RichText)
        lay.addWidget(self.hint)

        box = self.brush_box = QGroupBox(_t("Pędzel"))
        f = QFormLayout(box)
        self.radius = spin(20, 1, 400, 1, 1, " m")
        self.strength = QSlider(Qt.Horizontal, minimum=1, maximum=100, value=35)
        self.hard = QSlider(Qt.Horizontal, minimum=0, maximum=95, value=30)
        self.radius.valueChanged.connect(self._brush)
        self.hard.valueChanged.connect(self._brush)
        f.addRow(_t("Promień"), self.radius)
        f.addRow(_t("Siła"), self.strength)
        f.addRow(_t("Twardość"), self.hard)
        lay.addWidget(box)

        self.stack = Pages()
        self.stack.addWidget(QWidget())
        # --- detal
        p = QWidget()
        f = self.layer_form = QFormLayout(p)
        self.layer_list = QListWidget()
        self.layer_list.setIconSize(QSize(38, 30))
        self.layer_list.currentRowChanged.connect(self._layer_changed)
        f.addRow(self.layer_list)
        self.paint_what = QComboBox()
        self.paint_what.addItems([_t("Detal i kolor"), _t("Tylko detal"), _t("Tylko kolor")])
        f.addRow(_t("Maluj"), self.paint_what)
        self.color_from = QComboBox()
        self.color_from.addItems([_t("z tekstury"), _t("z palety")])
        self.color_from.setCurrentIndex(int(self.cfg.get("kolor_z_palety") is True))
        f.addRow(_t("Kolor"), self.color_from)
        self.palettes.append(Palette(self))
        f.addRow(self.palettes[0])
        self.paint_what.currentIndexChanged.connect(self._color_rows)
        self.color_from.currentIndexChanged.connect(self._color_rows)
        self.color_from.activated.connect(self._color_from_kept)
        self.tex = QComboBox()
        f.addRow(_t("Tekstura koloru"), self.tex)
        self.tex_view = QLabel(alignment=Qt.AlignCenter)
        f.addRow(self.tex_view)
        self.tex.currentTextChanged.connect(lambda n: self._show_tex(n, self.tex_view))
        self._color_rows()
        box = QWidget()
        self.where_box = Fold(self, _t("Tylko w wybranych miejscach"), box)
        g = QGridLayout(box)
        self.slope_on, self.height_on = QCheckBox(_t("nachylenie")), QCheckBox(_t("wysokość"))
        self.slope = spin(25, 0, 90, 1, 0, "°"), spin(90, 0, 90, 1, 0, "°")
        self.hband = spin(0, 0, 8000, 1, 1, " m"), spin(100, 0, 8000, 1, 1, " m")
        for i, (c, (lo, hi)) in enumerate(((self.slope_on, self.slope), (self.height_on, self.hband))):
            g.addWidget(c, i, 0), g.addWidget(lo, i, 1), g.addWidget(hi, i, 2)
        self.everywhere = QPushButton(_t("Nałóż na całą mapę według warunków"), clicked=self.paint_all)
        self.on_layer = QComboBox()
        self.on_layer.setToolTip(_t("Dla roślin: tylko w miejscach, gdzie przeważa wybrany detal"))
        self.on_layer_label = QLabel(_t("detal"))
        g.addWidget(self.on_layer_label, 2, 0), g.addWidget(self.on_layer, 2, 1, 1, 2)
        g.addWidget(self.everywhere, 3, 0, 1, 3)
        for q in (self.slope_on, self.height_on):
            q.toggled.connect(self._where_marked)
        self.on_layer.currentIndexChanged.connect(self._where_marked)
        box = QWidget()
        fold = Fold(self, _t("Zmień wybraną warstwę na całej mapie"), box)
        g = QFormLayout(box)
        self.detail = QComboBox()
        self.detail.setMaxVisibleItems(25)
        g.addRow(_t("Tekstura detalu"), self.detail)
        self.detail_view = QLabel(alignment=Qt.AlignCenter)
        g.addRow(self.detail_view)
        self.tiling = spin(4, 0.5, 256, 0.5, 2, " m")
        g.addRow(_t("Bok jednej tekstury"), self.tiling)
        self.material = QComboBox()
        self.material.addItems(list(level.MATERIAL_NAMES))
        g.addRow(_t("Powierzchnia w grze"), self.material)
        self.detail.currentTextChanged.connect(lambda n: self._layer_edit(detail=n))
        self.tiling.editingFinished.connect(lambda: self._layer_edit(tiling=self.tiling.value()))
        self.material.activated.connect(lambda _: self._layer_edit(material=self.material.currentText()))
        f.addRow(fold)
        self.stack.addWidget(p)
        # --- kolor
        p = QWidget()
        f = QFormLayout(p)
        self.palettes.append(Palette(self))
        f.addRow(self.palettes[1])
        self.stack.addWidget(p)
        # --- pola
        p = QWidget()
        f = QFormLayout(p)
        self.field_list = QListWidget()
        self.field_list.currentRowChanged.connect(lambda _: self._clumps())
        self.field_list.itemDoubleClicked.connect(self._goto_field)
        f.addRow(self.field_list)
        r = QHBoxLayout()
        r.addWidget(QPushButton(_t("Nowe pole"), clicked=self.add_field))
        r.addWidget(QPushButton(_t("Usuń pole"), clicked=self.del_field))
        f.addRow(r)
        self.crop = QComboBox()
        f.addRow(_t("Uprawa"), self.crop)
        self.margin = spin(4, 0, 20, 0.5, 1, " m")
        f.addRow(_t("Odstęp od obrysu"), self.margin)
        self.field_form = f
        box = QWidget()
        f.addRow(Fold(self, _t("Ziemia pod polem"), box))
        g = QFormLayout(box)
        self.ground = QCheckBox(_t("Maluj też ziemię pod polem"))
        self.ground.setChecked(True)
        g.addRow(self.ground)
        self.ground_tex = QComboBox()
        g.addRow(_t("Tekstura ziemi"), self.ground_tex)
        self.ground_view = QLabel(alignment=Qt.AlignCenter)
        g.addRow(self.ground_view)
        self.ground_tex.currentTextChanged.connect(lambda n: self._show_tex(n, self.ground_view))
        self.field_info = QLabel(wordWrap=True)
        f.addRow(self.field_info)
        self.stack.addWidget(p)
        # --- drogi
        p = QWidget()
        f = self.road_form = QFormLayout(p)
        self.road_list = QListWidget()
        self.road_list.currentRowChanged.connect(self._road_selected)
        self.road_list.itemDoubleClicked.connect(self._goto_road)
        f.addRow(self.road_list)
        self.road_type = RoadBox()
        self.road_type.currentIndexChanged.connect(self._road_type_changed)
        f.addRow(_t("Rodzaj drogi"), self.road_type)
        self.road_view = QLabel(alignment=Qt.AlignCenter)
        f.addRow(self.road_view)
        box = QWidget()
        self.road_new = Fold(self, _t("Co zrobić przy nowej drodze"), box)
        f.addRow(self.road_new)
        g = QFormLayout(box)
        extra = QWidget()
        f.addRow(Fold(self, _t("Końce drogi i kolejność"), extra))
        f = QFormLayout(extra)
        self.fade_a, self.fade_b = spin(3, 0, 50, 1, 1, " m"), spin(3, 0, 50, 1, 1, " m")
        self.road_prio = spin(0, 0, 20, 1, 0)
        self.road_prio.setToolTip(_t("Na skrzyżowaniu droga o wyższej wartości leży na wierzchu"))
        for w_, name in ((self.fade_a, _t("Zanikanie na początku")), (self.fade_b, _t("Zanikanie na końcu")),
                         (self.road_prio, _t("Kolejność na skrzyżowaniu"))):
            w_.valueChanged.connect(self._road_params)
            f.addRow(name, w_)
        self.road_snap = QCheckBox(_t("Przyciągaj punkty do innych dróg"))
        self.road_snap.setChecked(True)
        g.addRow(self.road_snap)
        self.road_junc = QCheckBox(_t("Zrób skrzyżowania z innymi drogami"))
        self.road_junc.setChecked(True)
        g.addRow(self.road_junc)
        self.road_clear = QCheckBox(_t("Usuń drzewa i trawę spod drogi"))
        self.road_clear.setChecked(True)
        g.addRow(self.road_clear)
        self.road_level = QCheckBox(_t("Wyrównaj teren pod drogą"))
        self.road_paint = QCheckBox(_t("Maluj pod drogą detal i kolor"))
        self.road_level.setChecked(True), self.road_paint.setChecked(True)
        self.shoulder, self.road_smooth = spin(4, 0, 50, 1, 1, " m"), spin(12, 0, 100, 1, 0, " m")
        self.road_layer = QComboBox()
        g.addRow(self.road_level)
        g.addRow(_t("Szerokość pobocza"), self.shoulder)
        g.addRow(_t("Wygładzenie wzdłuż"), self.road_smooth)
        g.addRow(self.road_paint)
        g.addRow(_t("Detal"), self.road_layer)
        self.road_band = spin(70, 10, 300, 5, 0, _t("% drogi"))
        g.addRow(_t("Szerokość malowania"), self.road_band)
        f = self.road_form
        self.b_fit = QPushButton(_t("Dopasuj teren do tej drogi"), clicked=self.road_terrain)
        self.b_fit.setToolTip(_t("Wyrównuje i maluje ziemię według ustawień z „Co zrobić przy nowej drodze”"))
        self.b_delroad = QPushButton(_t("Usuń tę drogę"), clicked=self.del_road)
        f.addRow(self.b_fit)
        f.addRow(self.b_delroad)
        self.stack.addWidget(p)
        # --- okopy i ostre cięcie
        p = QWidget()
        f = self.dig_form = QFormLayout(p)
        t = digging.Trench()
        box = QWidget()
        self.dig_more, self.dig_form2 = Fold(self, _t("Więcej o kształcie i ziemi"), box), QFormLayout(box)
        self.cut_depth = spin(1.8, 0.2, 20, 0.1, 1, " m")
        f.addRow(_t("Głębokość cięcia"), self.cut_depth)
        self.tr_pattern = QComboBox()
        for k, name in digging.PATTERNS.items():
            self.tr_pattern.addItem(name, k)
        self.tr_width, self.tr_depth = spin(t.width, 1, 12, 0.5, 1, " m"), spin(t.depth, 0.3, 8, 0.1, 1, " m")
        self.tr_par, self.tr_sides = spin(t.parapet, 0, 3, 0.1, 1, " m"), QComboBox()
        for k, name in (("both", _t("po obu stronach")), ("left", _t("po lewej")), ("right", _t("po prawej"))):
            self.tr_sides.addItem(name, k)
        self.tr_len, self.tr_amp = spin(t.length, 4, 60, 1, 0, " m"), spin(t.amp, 1, 30, 1, 0, " m")
        self.tr_ramp, self.tr_rough = spin(t.ramp, 0, 30, 1, 0, " m"), spin(15, 0, 100, 5, 0, "%")
        self.tr_snap = QCheckBox(_t("Dosuwaj załamania do siatki (ostrzejszy kształt)"))
        self.tr_snap.setChecked(True)
        for name, w_ in ((_t("Wzór"), self.tr_pattern), (_t("Szerokość dna"), self.tr_width), (_t("Głębokość"), self.tr_depth),
                         (_t("Wysokość wału"), self.tr_par), (_t("Wał"), self.tr_sides), (_t("Długość odcinka"), self.tr_len),
                         (_t("Wychylenie"), self.tr_amp), (_t("Wyjścia na końcach"), self.tr_ramp), (_t("Nierówność"), self.tr_rough)):
            (f if w_ in (self.tr_pattern, self.tr_width, self.tr_depth, self.tr_par) else self.dig_form2).addRow(name, w_)
        self.dig_form2.addRow(self.tr_snap)
        self.cr_min, self.cr_max = spin(2.5, 0.5, 40, 0.5, 1, " m"), spin(6, 0.5, 60, 0.5, 1, " m")
        self.cr_depth, self.cr_rim = spin(35, 5, 80, 5, 0, _t("% promienia")), spin(10, 0, 40, 1, 0, _t("% promienia"))
        self.cr_gap, self.cr_rough = spin(110, 40, 400, 10, 0, "%"), spin(25, 0, 100, 5, 0, "%")
        self.cr_scorch = spin(60, 0, 100, 5, 0, "%")
        for name, w_ in ((_t("Najmniejszy promień"), self.cr_min), (_t("Największy promień"), self.cr_max), (_t("Głębokość"), self.cr_depth),
                         (_t("Wał wokół"), self.cr_rim), (_t("Odstęp między lejami"), self.cr_gap), (_t("Nieregularność"), self.cr_rough),
                         (_t("Osmalenie"), self.cr_scorch)):
            (f if w_ in (self.cr_min, self.cr_max, self.cr_depth) else self.dig_form2).addRow(name, w_)
        self.dig_paint, self.dig_layer = QCheckBox(_t("Maluj ziemię")), QComboBox()
        self.dig_paint.setChecked(True)
        self.dig_form2.addRow(self.dig_paint)
        self.dig_form2.addRow(_t("Detal"), self.dig_layer)
        self.dig_clear = QCheckBox(_t("Usuń stąd drzewa i trawę"))
        self.dig_clear.setChecked(True)
        self.dig_form2.addRow(self.dig_clear)
        f.addRow(self.dig_more)
        self.dig_info = QLabel(wordWrap=True)
        self.dig_info.setObjectName("hint")
        f.addRow(self.dig_info)
        self.dig_rows = {"cut": [self.cut_depth],
                         "trench": [self.tr_pattern, self.tr_width, self.tr_depth, self.tr_par, self.tr_sides, self.tr_len,
                                    self.tr_amp, self.tr_ramp, self.tr_rough, self.tr_snap, self.dig_paint, self.dig_layer, self.dig_clear],
                         "crater": [self.cr_min, self.cr_max, self.cr_depth, self.cr_rim, self.cr_gap, self.cr_rough,
                                    self.cr_scorch, self.dig_paint, self.dig_layer, self.dig_clear]}
        self.tr_width.valueChanged.connect(self._dig_info)
        self.stack.addWidget(p)
        # --- skrzyżowania
        p = QWidget()
        f = QFormLayout(p)
        self.junc_info = QLabel(wordWrap=True)
        f.addRow(self.junc_info)
        self.junc_radius = spin(6, 0, 40, 1, 1, " m")
        self.junc_radius.valueChanged.connect(self._junc_params)
        f.addRow(_t("Promień łuków"), self.junc_radius)
        self.junc_type = RoadBox()
        self.junc_type.currentIndexChanged.connect(self._junc_params)
        f.addRow(_t("Nawierzchnia"), self.junc_type)
        self.junc_level = QCheckBox(_t("Wyrównuj teren na nowych skrzyżowaniach"))
        self.junc_level.setChecked(True)
        f.addRow(self.junc_level)
        f.addRow(QPushButton(_t("Usuń wybrane"), clicked=self.del_junction))
        f.addRow(QPushButton(_t("Usuń wszystkie"), clicked=lambda: self._set_junctions([])))
        self.stack.addWidget(p)
        # --- roślinność
        p = QWidget()
        f = QFormLayout(p)
        self.mat_list = QListWidget()
        self.mat_list.setIconSize(QSize(148, 44))
        self.mat_list.currentRowChanged.connect(self._plant_view)
        self.mat_list.itemDoubleClicked.connect(lambda _: self.edit_plants())
        f.addRow(self.mat_list)
        self.plant_view = QLabel(alignment=Qt.AlignLeft, wordWrap=True)
        f.addRow(self.plant_view)
        f.addRow(QPushButton(_t("Dodaj zestaw z innej mapy…"), clicked=self.add_plants))
        r = QHBoxLayout()
        r.addWidget(QPushButton(_t("Edytuj rośliny…"), clicked=self.edit_plants))
        r.addWidget(QPushButton(_t("Usuń zestaw"), clicked=self.del_plants))
        f.addRow(r)
        box = QWidget()
        f.addRow(Fold(self, _t("Omijanie dróg i pól"), box))
        g = QFormLayout(box)
        self.avoid = QCheckBox(_t("Omijaj drogi, skrzyżowania i pola"))
        self.avoid.setChecked(True)
        g.addRow(self.avoid)
        self.avoid_m = spin(1.5, 0, 30, 0.5, 1, " m")
        self.avoid_m.valueChanged.connect(lambda _: self._block.clear())
        g.addRow(_t("Odstęp od drogi"), self.avoid_m)
        self.growth_info = QLabel(wordWrap=True)
        self.growth_info.setObjectName("hint")
        f.addRow(self.growth_info)
        self.stack.addWidget(p)
        for e in filter(lambda e: e.TOOLS, self.ext):
            self.stack.addWidget(e.page)
        lay.addWidget(self.stack)
        lay.addWidget(self.where_box)
        self.whole_boxes = {n: group(_t("Na całej mapie"), A) for n, A in self.whole_map().items() if n != _t("Na koniec")}
        for b in self.whole_boxes.values():
            lay.addWidget(b)
        lay.addStretch(1)
        sc = QScrollArea(widgetResizable=True, frameShape=QScrollArea.NoFrame)
        sc.setWidget(w)
        sc.setMinimumWidth(365)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        d = self.dock = QDockWidget(_t("Narzędzia"), self)
        d.setFeatures(QDockWidget.NoDockWidgetFeatures)
        d.setTitleBarWidget(QWidget())
        d.setWidget(sc)
        self.addDockWidget(Qt.RightDockWidgetArea, d)
        self.scroll = sc
        self.pos = QLabel()
        self.statusBar().addPermanentWidget(self.pos)
        # wyszukiwarka i skróty na końcu górnego paska
        items = [(f"{n}: {self.tips[k][1]}", f"{self.tips[k][2]} {WORDS.get(k, '')}", lambda k=k: self._select_tool(k))
                 for n, v in self.sections.items() for k in v]
        items += [(_t("{0}, cała mapa: {1}").format(n, t.rstrip('…')), "osm minimap sky check", fn) for n, A in self.whole_map().items() for t, fn in A]
        self.search = Search([(t, words, lambda fn=fn: self._go(fn)) for t, words, fn in items])
        self.bar.addWidget(self.search)
        for t in (_t("Sprawdź mapę…"), _t("Minimapa…")):
            self.bar.addAction(self.a_whole[t])
        for i in range(1, 5):
            QShortcut(QKeySequence(f"Ctrl+{i}"), self, lambda i=i: self.ext[0].shortcut(i))
        QShortcut(QKeySequence("Ctrl+F"), self, lambda: (self.search.setFocus(), self.search.selectAll()))

    def _go(self, fn):
        """Polecenie z wyszukiwarki. Klawiatura wraca do widoku mapy."""
        self.view.setFocus()
        if self.lv:
            fn()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        short = self.width() < 1640                      # na wąskim ekranie przełączniki mają same ikony
        for a in self.toggles:
            self.bar.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly if short else Qt.ToolButtonTextBesideIcon)

    def _where_marked(self, *_):
        plants = self.tool in ("over", "under")
        self.where_box.mark(self.slope_on.isChecked() or self.height_on.isChecked() or plants and self.on_layer.currentIndex() > 0)

    def _load_mod(self):
        self._tex_cache: dict[str, np.ndarray] = {}
        self.crops = fields.load_crops(self.mod / "objects")
        tex = {}
        for k, c in self.crops.items():
            f = self.mod / c.texture
            try:
                tex[k] = dds.read(f)
            except (OSError, ValueError):
                pass
        self.view.set_crops(self.crops, tex)
        self.crop.clear()
        self.crop.addItems(list(self.crops))
        self.crop.setCurrentText("wheat_clump_01")
        d = self.mod / "common" / "Terrain" / "Textures" / "Color"
        self.textures = {f.stem: f for f in sorted(d.glob("*.dds"), key=lambda f: f.stem.lower())} if d.exists() else {}
        for c in (self.tex, self.ground_tex):
            c.clear()
            c.addItems(list(self.textures))
        self.ground_tex.setCurrentText("wheatfield")
        d = self.mod / "common" / "Terrain" / "Textures" / "Detail"
        self.details = {f.stem: f for f in sorted(d.glob("*.dds"), key=lambda f: f.stem.lower())} if d.exists() else {}
        self._filling = True
        self.detail.clear()
        self.detail.addItems(list(self.details))
        self._filling = False
        self.templates = roads.load_templates(self.mod / "objects")
        self.view._road_tex.clear()
        self.thumbs = Thumbs(self.mod, self.templates)
        self.road_type.set_thumbs(self.thumbs)
        self._fill_road_types()
        self._filling = True
        self.junc_type.clear()
        self.junc_type.addItem(_t("jak najważniejsza droga"), "")
        for k in sorted(self.templates):
            self.junc_type.addItem(self.templates[k].name, k)
        self.junc_type.set_thumbs(self.thumbs)
        self._filling = False
        self._looks.clear()
        self.meshes = growth.Meshes(self.mod / "objects")
        self.grass = grass.Grass(self.mod.parent.parent)
        self.plants = PlantThumbs(self)
        self.plants.ready.connect(self._plant_icons)
        self.view._trees = {}
        for e in self.ext:
            if hasattr(e, "load_library"):
                e.load_library()
        if not self.crops:
            self.statusBar().showMessage(_t("Nie znalazłem kęp pól. Wskaż folder moda w menu Plik."))

    def texture(self, name: str) -> np.ndarray | None:
        if name not in self.textures:
            return None
        if name not in self._tex_cache:
            try:
                self._tex_cache[name] = dds.read(self.textures[name])[..., :3]
            except (OSError, ValueError):
                return None
        return self._tex_cache[name]

    def _detail_image(self, name: str) -> np.ndarray:
        """Tekstura detalu 512 × 512; szara, gdy nie ma jej w modzie."""
        key = "detal/" + name.lower()
        if key not in self._tex_cache:
            f = next((v for k, v in self.details.items() if k.lower() == name.lower()), None)
            try:
                img = dds.read(f)[..., :3]
                self._tex_cache[key] = np.asarray(Image.fromarray(img).resize((512, 512), Image.BILINEAR))
            except (OSError, ValueError, TypeError):
                self._tex_cache[key] = np.full((512, 512, 3), 128, np.uint8)
        return self._tex_cache[key]

    def _road_images(self, name: str):
        t = self.templates.get(name)
        out = []
        for tex in t.tex if t else (None, None):
            try:
                out.append(dds.read(roads.texture_file(self.mod, tex)))
            except (OSError, ValueError, TypeError):
                out.append(None)
        return (*out, t.blend if t else 1.0)

    def look(self, name: str) -> junctions.Look:
        """Czysty pasek i marginesy tekstury drogi, liczone raz."""
        if name not in self._looks:
            self._looks[name] = junctions.look(self._road_images(name)[0], self.templates[name])
        return self._looks[name]

    def _show_tex(self, name, label):
        t = self.texture(name)
        label.setPixmap(pixmap(t, 120) if t is not None else QPixmap())

    # ---- ustawienia narzędzi ----
    def _select_tool(self, k):
        old, new = self.owner.get(self.tool), self.owner.get(k)
        if old and old is not new:
            old.leave()
        self.tool, self.poly, self.ramp_a, self.road_pts, self.held = k, [], None, [], None
        self.view.lines = []
        self.tool_btns[k].setChecked(True)
        self.view.brush_visible = k in new.BRUSH if new else k not in ("poly", "road", "roadedit", "trench", "junction")
        self.hint.setText(bold_keys(self.tips[k][2] + (_t(" Shift + kółko zmienia wielkość pędzla.") if self.view.brush_visible else "")))
        sec = next(n for n, v in self.sections.items() if k in v)
        if self.head.text() != sec:
            self.scroll.verticalScrollBar().setValue(0)
        self.last_tool[sec] = k
        self.sec_btns[sec].setChecked(True)
        self.head.setText(sec)
        for n, b in self.tool_boxes.items():
            b.setVisible(n == sec and len(self.sections[n]) > 1)
        for n, b in self.whole_boxes.items():
            b.setVisible(n == sec)
        self.stack.setCurrentIndex({"layer": 1, "color": 2, "field": 3, "poly": 3, "road": 4, "roadedit": 4, "cut": 5,
                                    "trench": 5, "crater": 5, "junction": 6, "over": 7, "under": 7}.get(k, 0)
                                   if not new else self.stack.indexOf(new.page))
        paints = k in ("raise", "smooth", "flatten", "noise", "layer", "color")
        self.brush_box.layout().setRowVisible(self.strength, paints)
        self.brush_box.layout().setRowVisible(self.hard, paints or k in ("ramp", "over", "under"))
        for q in (self.road_list, self.b_fit, self.b_delroad):
            self.road_form.setRowVisible(q, k == "roadedit")
        self.road_form.setRowVisible(self.road_new, k == "road")
        self.field_form.setRowVisible(self.margin, k == "poly")
        self.trench_pts, self.junc_sel = [], None
        self.where_box.setVisible(k in ("layer", "over", "under"))
        for w in (self.on_layer, self.on_layer_label):
            w.setVisible(k in ("over", "under"))
        self._where_marked()
        if k in self.dig_rows:
            for row in self.dig_rows.values():
                for w in row:
                    (self.dig_form if self.dig_form.indexOf(w) >= 0 else self.dig_form2).setRowVisible(w, w in self.dig_rows[k])
            self.dig_form.setRowVisible(self.dig_more, k != "cut")
            self._dig_info()
        self._show_growth()
        self.brush_box.setVisible(self.view.brush_visible)
        self._draw_roads()
        if new:
            new.select(k)
        self.view.update()

    def _brush(self, *_):
        self.view.brush_radius, self.view.brush_hard = self.radius.value(), self.hard.value() / 100
        self.view.update()

    def _mode(self, i):
        self.view.mode = i
        self.view.update()

    def _layer_changed(self, i):
        if self.lv and 0 <= i < 6:
            l = self.lv.layers[i]
            self._filling = True
            self.detail.setCurrentIndex(self.detail.findText(l.detail_name, Qt.MatchFixedString))
            self.detail_view.setPixmap(pixmap(self._detail_image(l.detail_name), 120))
            self.tiling.setValue(self.lv.patch_m / max(l.top_tiling, 1))
            self.material.setCurrentIndex(self.material.findText(l.material, Qt.MatchFixedString))
            self._filling = False
            stem = Path(self.lv.layers[i].color_texture.replace("\\", "/")).stem.lower()
            for name in self.textures:
                if name.lower() == stem:
                    self.tex.setCurrentText(name)

    def _layer_edit(self, detail=None, tiling=None, material=None):
        i = self.layer_list.currentRow()
        if self._filling or not self.lv or not 0 <= i < 6:
            return
        if tiling:
            tiling = max(round(self.lv.patch_m / tiling), 1)
            if tiling == self.lv.layers[i].top_tiling:
                return
        self.lv.set_layer(i, detail, material, tiling)
        self._refresh_layers(i)
        self._title()

    def _refresh_layers(self, row=1):
        lv = self.lv
        self.layer_list.blockSignals(True)
        self.layer_list.clear()
        self.road_layer.clear(), self.dig_layer.clear(), self.on_layer.clear()
        self.on_layer.addItem(_t("dowolny"))
        for i, l in enumerate(lv.layers):
            img = np.asarray(Image.fromarray(self._detail_image(l.detail_name)).resize((60, 60)).convert("RGB")).copy()
            img = np.concatenate([np.tile(LAYER_COLORS[i].astype(np.uint8), (60, 14, 1)), img], 1)
            text = f"{re.sub('(?i)^detail_', '', l.detail_name)}  ({l.material})"
            self.layer_list.addItem(QListWidgetItem(QIcon(pixmap(img, 38)), text))
            self.road_layer.addItem(text), self.dig_layer.addItem(text), self.on_layer.addItem(text)
        self.layer_list.blockSignals(False)
        fit(self.layer_list, 6, 6)
        self.layer_list.setCurrentRow(row)
        self._layer_changed(row)
        self.view.set_details([self._detail_image(l.detail_name) for l in lv.layers],
                              [l.top_tiling for l in lv.layers],
                              [(*l.side_tiling, float(l.plane_map > 0)) for l in lv.layers])
        self._road_layer_default()
        mats = [l.material.lower() for l in lv.layers]
        self.dig_layer.setCurrentIndex(next((mats.index(m) for m in ("dirt", "mud", "sand") if m in mats), 2))

    def _mask(self):
        s = tuple(v.value() for v in self.slope) if self.slope_on.isChecked() else None
        h = tuple(v.value() for v in self.hband) if self.height_on.isChecked() else None
        m = edit.terrain_mask(self.lv, s, h) if s or h else None
        i = self.on_layer.currentIndex() - 1
        if self.tool in ("over", "under") and i >= 0:
            q = growth.layer_mask(self.lv, i)
            return (lambda X, Z: m(X, Z) * q(X, Z)) if m else q
        return m

    def paint_all(self):
        if not self.lv:
            return
        mask = self._mask()
        if self.tool in ("over", "under"):
            self._fill_growth(mask)
            return
        if mask is None:
            self.statusBar().showMessage(_t("Zaznacz nachylenie albo wysokość, żeby określić, gdzie malować"))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        st = edit.Stroke(self.lv)
        done = edit.paint_everywhere(st, mask, 1.0, *self._paint_with())
        QApplication.restoreOverrideCursor()
        if st.before:
            self.history.push(st)
            c = self.lv.color.shape[0]
            self._inv("weights", (0, c, 0, c)), self._inv("color", (0, c, 0, c))
        self._title()
        self.statusBar().showMessage(_t("Pomalowano {0}% mapy").format(done))

    def _paint_with(self):
        """Czym maluje „Maluj detalem”: (warstwa, tekstura koloru, jednolity kolor)."""
        what, flat = self.paint_what.currentIndex(), self.color_from.currentIndex() == 1
        return (self.layer_list.currentRow() if what != 2 else None, self.texture(self.tex.currentText()) if what != 1 and not flat else None,
                self.tint if what != 1 and flat else None)

    def _color_rows(self, *_):
        on, flat = self.paint_what.currentIndex() != 1, self.color_from.currentIndex() == 1
        for q, show in ((self.color_from, on), (self.palettes[0], on and flat), (self.tex, on and not flat), (self.tex_view, on and not flat)):
            self.layer_form.setRowVisible(q, show)

    def _color_from_kept(self, i):
        self.cfg["kolor_z_palety"] = i == 1
        self._save_cfg()

    def _set_tint(self, rgb):
        self.tint = tuple(int(v) for v in rgb)
        for p in self.palettes:
            p.mark()

    def _title(self):
        star = "*" if self.dirty else ""
        self.setWindowTitle(_t("{0}{1} – edytor map BF2").format(self.lv.name, star) if self.lv else _t("Edytor map BF2 / Project Reality"))
        on = self.lv is not None
        for a in self.map_only:
            a.setEnabled(on)
        self.rail.setVisible(on), self.dock.setVisible(on), self.search.setEnabled(on)
        self.a_undo.setEnabled(bool(self.history.undo_stack)), self.a_redo.setEnabled(bool(self.history.redo_stack))
        if bool(star) != getattr(self, "_star", None):       # niezapisane zmiany widać też na pasku
            self._star = bool(star)
            self.a_save.setIcon(icon("zapisz", "#ffb347" if star else "#d5dae0"))
        self.start.setVisible(not on)

    @property
    def dirty(self) -> bool:
        return self.lv is not None and (self.lv.modified or self.fields_dirty or self.roads_dirty or self.junc_dirty
                                        or any(e.dirty for e in self.ext))

    @property
    def roads_dirty(self) -> bool:
        return {r.name: r for r in self.roads} != self.road_disk

    @property
    def junc_dirty(self) -> bool:
        return set(self.junctions) != set(self.junc_disk)

    # ---- mapy ----
    def _run(self, text, fn, ok):
        dlg = QProgressDialog(text, None, 0, 0, self)
        dlg.setWindowTitle(_t("Pracuję"))
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()
        w = self.worker = Worker(fn, self)
        w.progress.connect(dlg.setLabelText)
        w.done.connect(lambda r: (dlg.close(), ok(r)))
        w.failed.connect(lambda m: (dlg.close(), QMessageBox.critical(self, _t("Nie udało się"), m)))
        w.start()

    def _confirm_leave(self) -> bool:
        if not self.dirty:
            return True
        b = QMessageBox(QMessageBox.Question, _t("Niezapisane zmiany"), _t("Zapisać zmiany w mapie {0}?").format(self.lv.name),
                        parent=self)
        s = b.addButton(_t("Zapisz"), QMessageBox.AcceptRole)
        n = b.addButton(_t("Nie zapisuj"), QMessageBox.DestructiveRole)
        b.addButton(_t("Anuluj"), QMessageBox.RejectRole)
        b.exec()
        return self.save() if b.clickedButton() is s else b.clickedButton() is n

    def new_map(self, from_file):
        if not self._confirm_leave():
            return
        dlg = LocationDialog(self, Path(self.cfg.get("levels", self.mod / "levels")), from_file)
        if dlg.exec():
            then = dlg.osm.isChecked() and not from_file
            self._run(_t("Tworzę mapę…"), dlg.job(), lambda res: (self._created(res), then and self.import_osm(True)))

    def new_blank(self):
        if self._confirm_leave():
            dlg = BlankDialog(self, Path(self.cfg.get("levels", self.mod / "levels")))
            if dlg.exec():
                self._run(_t("Tworzę mapę…"), dlg.job(), self._created)

    def _created(self, res):
        lv, note = res
        self.set_level(lv, True)
        self.statusBar().showMessage(_t("Gotowe: {0}. Zapisz mapę (Ctrl+S), żeby powstały pliki.").format(note))

    def open_dialog(self):
        if not self._confirm_leave():
            return
        p = QFileDialog.getExistingDirectory(self, _t("Folder mapy"), str(self.cfg.get("last", self.mod / "levels")))
        if p:
            self.open_level(Path(p))

    def recent(self) -> list[Path]:
        R = self.cfg.get("ostatnie") or [self.cfg[k] for k in ("last",) if k in self.cfg]
        return [p for p in map(Path, R) if p.exists()][:6]

    def _remember(self, path: Path):
        self.cfg["last"] = str(path)
        self.cfg["ostatnie"] = [str(path)] + [str(p) for p in self.recent() if p != Path(path)][:5]
        self._save_cfg()

    def _fill_recent(self):
        self.m_recent.clear()
        for p in self.recent():
            self.m_recent.addAction(p.name).triggered.connect(lambda _=0, p=p: self.open_recent(p))
        self.m_recent.setToolTipsVisible(True)
        if self.m_recent.isEmpty():
            self.m_recent.addAction(_t("Jeszcze nic")).setEnabled(False)

    def open_recent(self, path: Path):
        if self._confirm_leave():
            self.open_level(path)

    def open_level(self, path: Path):
        def ok(lv):
            self.set_level(lv, False)
            self._remember(path)
            if lv.warnings:
                QMessageBox.information(self, _t("Uwagi do mapy"), "\n".join(lv.warnings))
        self._run(_t("Wczytuję {0}…").format(path.name), lambda pr: level.load(path), ok)

    def _save_cfg(self):
        SETTINGS.write_text(json.dumps(self.cfg, indent=1, ensure_ascii=False), "utf-8")

    def choose_mod(self):
        p = QFileDialog.getExistingDirectory(self, _t("Folder moda (np. mods/pr_repo)"), str(self.mod))
        if p:
            self.mod = Path(p)
            self.cfg["mod"] = p
            self._save_cfg()
            self._load_mod()
            self.start.fill()

    def set_level(self, lv, new):
        self.lv, self.new_level, self.history = lv, new, edit.History()
        self.poly, self.stroke = [], None
        self.fields = [] if new else fields.load_state(lv, self.crops)
        self.fields_dirty = False
        self.view.set_level(lv)
        self._refresh_layers()
        self.roads = [] if new else roads.load_state(lv)
        self.growth = growth.load(lv)
        self.grass.set_level(lv)
        self.view.set_grass(self.grass.bind(lv, self.growth))
        self.plants.forget_level()
        self._shapes, self._block, self.junc_sel = {}, {}, None
        self.junctions = [] if new else junctions.load_state(lv)
        self._road_sync()
        if not new and junctions.hook_missing(lv):
            lv.warnings.append(_t("BF2Editor usunął z Init.con wpis o skrzyżowaniach. Zapisz mapę tutaj jeszcze raz, żeby wrócił."))
            lv.dirty.add("junctions")
        if not new and junctions.outdated(lv):
            lv.warnings.append(_t("Skrzyżowania tej mapy mają siatki ze starszej wersji edytora, z klinami przy zakrętach. Zapisz mapę, żeby je poprawić."))
            lv.dirty.add("junctions")
        if not new and fields.hook_missing(lv):
            lv.warnings.append(_t("BF2Editor usunął z Init.con wpis o polach. Zapisz mapę tutaj jeszcze raz, żeby wrócił."))
            lv.dirty.add("fields_hook")
        self.hband[0].setValue(float(lv.height.min())), self.hband[1].setValue(float(lv.height.max()))
        self._ribbons = {}
        self._fill_road_types()
        self._refresh_roads(0)
        self._refresh_fields()
        self._refresh_growth()
        self._trees()
        for e in self.ext:
            e.set_level(lv, new)
        self._title()
        self.statusBar().showMessage(_t("{0}: {1:g} × {2:g} m, siatka {3:g} m, wysokości {4:.1f}–{5:.1f} m").format(lv.name, lv.world, lv.world, lv.scale, lv.height.min(), lv.height.max()))

    def _legacy(self) -> int:
        return sum(1 for f in self.fields for k in f.clumps if k[0] <= -10**6)

    def save(self) -> bool:
        lv = self.lv
        if lv is None:
            return False
        redrape = "height" in lv.dirty and (lv.path / fields.STATE_FILE).exists()
        if self.fields_dirty and self._legacy() and not (lv.path / fields.STATE_FILE).exists():
            n = self._legacy()
            if QMessageBox.question(self, _t("Scalić pola?"), _t("Fields.con tej mapy ma {0} pojedynczych kęp. Zostaną scalone w obiekty: {1}. Stary plik trafi do "
                                                             "kopii zapasowych. Kontynuować?").format(n, len(self.fields))) != QMessageBox.Yes:
                return False
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            if self.new_level:
                newlevel.write_skeleton(lv)
                self.new_level = False
            moved = roads.touched(lv, self.roads, self.h_saved, self.templates) if "height" in lv.dirty else set()
            shapes = self._junction_shapes()
            now = {j: self._shapes[j][0] for j in shapes}
            redo = {j for j in now.keys() | self.junc_disk.keys() if now.get(j) != self.junc_disk.get(j)}
            if junctions.outdated(lv):
                redo |= now.keys()
            under = {n for j in redo for k in (now.get(j), self.junc_disk.get(j)) if k for n in (q[0] for q in k[1])}
            moved |= under & {r.name for r in self.roads}       # pod skrzyżowaniem droga ma wyciętą siatkę
            moved |= roads.smeared(lv, self.roads, self.templates)
            road_work = self.roads_dirty or moved
            junc_work = redo or self.junc_dirty or "junctions" in lv.dirty or any(
                q[0] in moved for k in now.values() for q in k[1])
            lv.dirty -= {"junctions", "fields_hook"}
            bk = level.save(lv, BACKUPS)
            plants = growth.save(lv, self.growth, bk)
            msg = _t("Zapisano {0}.").format(lv.name)
            if road_work:
                roads.relink(self.roads, self.road_disk)
                r = roads.export(lv, self.roads, self.templates, bk, moved, set(self.road_disk),
                                 junctions.holes(shapes))
                msg += _t(" Drogi: {0} siatek.").format(r['count'])
                if r["skipped"]:
                    msg += _t(" Bez siatki (brak szablonu albo poza mapą): ") + ", ".join(r["skipped"]) + "."
            if junc_work:
                msg += _t(" Skrzyżowania: {0}.").format(junctions.export(lv, self.junctions, shapes, self.look, bk))
            if fields.hook_missing(lv):
                fields._hook_init(lv, bk)
            if plants:
                msg += _t(" Zapisano: ") + _t(" i ").join(plants) + "."
            for e in self.ext:
                msg += e.save(bk)
            self._road_sync()
            if self.fields_dirty or redrape:
                r = fields.export(lv, self.fields, self.crops, bk)
                self.fields_dirty = False
                msg += _t(" Pola: {0} obiektów z {1} kęp ({2:.1f} MB).").format(r['count'], r['clumps'], r['bytes'] / 1e6)
            if bk.count:
                msg += _t(" Kopia zapasowa: {0} plików.").format(bk.count)
            self.statusBar().showMessage(msg + _t(" Otwórz mapę w BF2Editorze i zapisz, żeby skompilować teren."))
        except (OSError, ValueError) as e:
            QApplication.restoreOverrideCursor()
            hint = _t("\n\nBrak uprawnień do zapisu w tym folderze.") if isinstance(e, PermissionError) else ""
            QMessageBox.critical(self, _t("Nie udało się zapisać"), f"{e}{hint}")
            return False
        QApplication.restoreOverrideCursor()
        self._remember(lv.path)
        self._title()
        return True

    def shortcut(self):
        try:
            p = make_shortcut(Path(QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)))
            self.statusBar().showMessage(_t("Na pulpicie jest skrót „{0}”.").format(p.stem))
        except (OSError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, _t("Utwórz skrót na pulpicie"), _t("Nie udało się utworzyć skrótu: {0}").format(e))

    def set_language(self, lang: str):
        """Zapisuje wybór. Teksty wczytują się przy starcie, więc proponuje ponowne uruchomienie."""
        self.cfg["jezyk"] = lang
        self._save_cfg()
        if lang == LANG:
            return
        new = table(lang)
        tr = lambda s: new.get(s, s)
        b = QMessageBox(QMessageBox.Question, "Język / Language", tr(_LANG_ASK), parent=self)
        now = b.addButton(tr(_LANG_NOW), QMessageBox.AcceptRole)
        b.addButton(tr(_LANG_LATER), QMessageBox.RejectRole)
        b.exec()
        if b.clickedButton() is now and self.close():
            self._restart()

    def _restart(self):
        path = [str(self.lv.path)] if self.lv and Path(self.lv.path).exists() else []
        QProcess.startDetached(sys.executable, [str(ROOT / "main.py"), *path], str(ROOT))

    # ---- aktualizacje ----
    def _auto_updates(self, on: bool):
        self.cfg["aktualizacje"] = bool(on)
        self._save_cfg()

    def watch_updates(self):
        """Ciche sprawdzenie przy starcie. Brak internetu nie przeszkadza, a zamknięcie okna na nic nie czeka."""
        if not self.a_auto.isChecked():
            return
        got = []

        def ask():
            try:
                got.append(updates.check())
            except Exception:                           # bez sieci po prostu nie ma wiadomości
                got.append([])

        def look():
            if got:
                t.stop()
                self._news(got[0])
        t = QTimer(self, interval=500, timeout=look)
        threading.Thread(target=ask, daemon=True).start()
        t.start()

    def _news(self, new: list[dict]):
        self.news = new
        self.b_update.setVisible(bool(new))
        if new:
            self.b_update.setText(_t("Nowa wersja {0}").format(new[0]["wersja"]))
            self.menuBar().setCornerWidget(self.b_update)     # bez tego pasek nie robi miejsca na ukryty dotąd przycisk
            self.b_update.show()

    def check_updates(self):
        def ok(new):
            self._news(new)
            if new:
                self.offer_update(new)
            else:
                QMessageBox.information(self, _t("Aktualizacja"), _t("Masz najnowszą wersję ({0}).").format(updates.current()))
        self._run(_t("Sprawdzam aktualizacje…"), lambda say: updates.check(), ok)

    def offer_update(self, new: list[dict]):
        b = QMessageBox(QMessageBox.Question, _t("Aktualizacja"), _t("Jest nowa wersja {0}. Masz {1}.").format(new[0]["wersja"], updates.current()), parent=self)
        b.setTextFormat(Qt.PlainText)
        b.setInformativeText("\n".join("• " + str(t) for h in new for t in h.get(LANG) or h.get("en") or [])
                             + "\n\n" + _t("Mapy, kopie zapasowe i ustawienia zostają. Program sam uruchomi się ponownie."))
        now = b.addButton(_t("Zaktualizuj"), QMessageBox.AcceptRole)
        b.addButton(_t("Później"), QMessageBox.RejectRole)
        b.exec()
        if b.clickedButton() is now:
            self._run(_t("Pobieram nową wersję…"), updates.prepare, self._install)

    def _install(self, new: Path):
        app = QApplication.instance()
        app.setQuitOnLastWindowClosed(False)            # po zamknięciu okna trzeba jeszcze podmienić pliki
        if not self.close():
            app.setQuitOnLastWindowClosed(True)
            self.statusBar().showMessage(_t("Aktualizacja przerwana. Możesz ją uruchomić później."))
            return
        try:
            updates.apply(new)
        except OSError as e:
            QMessageBox.critical(None, _t("Aktualizacja"), _t("Nie udało się podmienić plików, więc zostaje poprzednia wersja.\n\n{0}").format(e))
        self._restart()
        app.quit()

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.wait()
        if not self._confirm_leave():
            e.ignore()
            return
        for x in self.ext:
            if hasattr(x, "stop"):
                x.stop()
        e.accept()

    # ---- malowanie ----
    def _hover(self, p):
        if p and self.lv:
            i = np.rint((np.array(p) + self.lv.half) / self.lv.scale).astype(int)
            self.pos.setText(_t("x {0:.1f}   z {1:.1f}   wysokość {2:.2f} m   wierzchołek {3}, {4}   detal: {5}").format(p[0], p[1], float(self.lv.height_at(*p)), i[0], i[1], self._detail_at(*p)))
            if self.poly:
                self._poly_lines(p)
            if self.trench_pts:
                self._trench_lines(p)
            if self.road_pts:
                self._draw_roads(self._snapped(*p))
            if self.tool in self.owner:
                self.owner[self.tool].hover(p)

    def _px(self, x, z):
        n = self.lv.color.shape[0]
        return tuple(int(np.clip((v + self.lv.half) / self.lv.px, 0, n - 1)) for v in (z, x))

    def _detail_at(self, x, z) -> str:
        w = self.lv.weights[self._px(x, z)]
        i = int(w.argmax())
        return f"{re.sub('(?i)^detail_', '', self.lv.layers[i].detail_name)} {w[i] / 2.55:.0f}%"

    def _press(self, x, z, mods):
        self.invert = bool(mods & Qt.ControlModifier)
        if self.tool in self.owner:
            self.owner[self.tool].press(x, z, mods)
            return
        if self.tool == "road":
            if not self.templates:
                QMessageBox.warning(self, _t("Brak dróg"), _t("Nie znalazłem szablonów dróg. Wskaż folder moda w menu Plik."))
                return
            p = self._snapped(x, z)
            if not self.road_pts or np.hypot(p[0] - self.road_pts[-1][0], p[1] - self.road_pts[-1][1]) > 1:
                self.road_pts.append(p)
            self._draw_roads()
            return
        if self.tool == "roadedit":
            self._grab_road(x, z)
            return
        if self.tool == "junction":
            self._click_junction(x, z)
            return
        if self.tool == "trench":
            self.trench_pts.append((x, z))
            self._trench_lines()
            return
        if self.tool in ("over", "under") and not self.invert and self._mat() is None:
            self.statusBar().showMessage(_t("Najpierw dodaj albo wybierz zestaw roślin z listy"))
            return
        if self.tool == "layer" and self.invert:
            self.layer_list.setCurrentRow(int(self.lv.weights[self._px(x, z)].argmax()))
            if self._paint_with()[2]:
                self._set_tint(self.lv.color[self._px(x, z)])
            return
        if self.tool == "poly":
            self.poly.append((x, z))
            self._poly_lines(None)
            return
        if self.tool == "color" and self.invert:
            self._set_tint(self.lv.color[self._px(x, z)])
            return
        if self.tool == "field" and not self._need_field():
            return
        self.stroke = edit.Stroke(self.lv)
        self.target, self.ramp_a, self.last_dab = float(self.lv.height_at(x, z)), (x, z), (x, z)
        if self.tool == "field":
            self.before = self._snapshot()
        if self.tool == "cut":
            self.base = self.lv.height.copy()
        if self.tool == "crater":
            c = digging.Crater(min(self.cr_min.value(), self.cr_max.value()), max(self.cr_min.value(), self.cr_max.value()),
                               self.cr_depth.value() / 100, self.cr_rim.value() / 100, self.cr_rough.value() / 100,
                               self.cr_scorch.value() / 100)
            self.craters = digging.CraterBrush(c, self.cr_gap.value() / 100, int(time.time() * 1000) % (1 << 31))
            self.crater_at = None
        self._dab_now(x, z)

    def _dab_now(self, x, z):
        """Narzędzia, które działają już od samego kliknięcia."""
        if self.tool in ("cut", "crater", "over", "under"):
            self._dab(x, z, 1 / 60)

    def _drag(self, x, z, dt):
        if self.tool in self.owner:
            self.owner[self.tool].drag(x, z, dt)
            return
        if self.held:
            self._move_point(x, z)
            return
        if self.stroke is None:
            return
        if self.tool in ("layer", "color", "field", "cut", "over", "under"):          # szybki ruch myszy nie zostawia dziur
            a, b = np.array(self.last_dab), np.array([x, z])
            n = min(max(int(np.ceil(np.hypot(*(b - a)) / (self.radius.value() * 0.35))), 1), 60)
            for k in range(1, n + 1):
                self._dab(*map(float, a + (b - a) * k / n), dt)
        else:
            self._dab(x, z, dt)
        self.last_dab = x, z

    def _dab(self, x, z, dt):
        st = self.stroke
        r, s, h = self.radius.value(), self.strength.value() / 100, self.hard.value() / 100
        k = self.tool
        if k in ("raise", "smooth", "flatten", "noise"):
            mode = "lower" if k == "raise" and self.invert else k
            power = s * {"raise": max(r * 0.6, 6), "smooth": 14, "flatten": 14, "noise": 12}[k]
            self._inv("height", edit.sculpt(st, mode, x, z, r, power, h, self.target, dt, int(time.time() * 20)))
        elif k == "cut":
            self._inv("height", digging.carve(st, self.base, x, z, r, self.cut_depth.value(), self.invert))
        elif k == "crater":
            if self.crater_at is None or np.hypot(x - self.crater_at[0], z - self.crater_at[1]) > max(r * 0.5, 1):
                self.crater_at = x, z
                old = len(self.craters.done)
                for a, b in self.craters.dab(st, x, z, r, *self._dig_ground()):
                    self._inv("height", a), self._inv("weights", b), self._inv("color", b)
                if self.dig_clear.isChecked():
                    self._cleared([q for cx, cz, cr in self.craters.done[old:] for q in
                                   growth.clear_line(st, [(cx - .1, cz), (cx + .1, cz)], cr * 1.2)])
        elif k in ("over", "under"):
            m = self._mat()
            self._inv(k, growth.paint(st, k, x, z, r, 0 if self.invert else m.id, h, self._mask(), self._blocked(k)))
            if k == "over":
                self._trees()
        elif k == "ramp":
            self.view.lines = [(self._drape([self.ramp_a, (x, z)]), (1, .8, .2, 1), False)]
        elif k == "layer":
            rect = edit.paint(st, x, z, r, min(s * dt * 20, 1), h, *self._paint_with(), mask=self._mask())
            self._inv("weights", rect), self._inv("color", rect)
        elif k == "color":
            self._inv("color", edit.paint(st, x, z, r, min(s * dt * 12, 1), h, tint=self.tint))
        elif k == "field":
            f = self._field()
            if fields.paint(f, self.crops[f.crop], x, z, r, self.invert, self.lv.half):
                self._clumps()
            if self.ground.isChecked() and not self.invert:
                rect = edit.paint(st, x, z, r, 1, 0.85, 2, self.texture(self.ground_tex.currentText()))
                self._inv("weights", rect), self._inv("color", rect)

    def _inv(self, name, rect):
        if rect:
            self.view.invalidate(name, *rect)

    def _release(self):
        if self.tool in self.owner:
            self.owner[self.tool].release()
            return
        if self.held:
            before, self.held = self.held[2], None
            self._road_push(before)
            return
        st, self.stroke = self.stroke, None
        if st is None:
            return
        if self.tool == "ramp":
            self.view.lines = []
            if self.view.cursor3d:
                self._inv("height", edit.ramp(st, self.ramp_a, self.view.cursor3d, self.radius.value(),
                                              self.hard.value() / 100))
        if self.tool == "field":
            st.extra = {"fields": (self.before, self._snapshot())}
            self.fields_dirty = True
            self._refresh_fields()
        if st.before or st.extra:
            self.history.push(st)
        self._title()

    def _undo(self, undo):
        if self.stroke or self.held or not self.lv:
            return
        st = self.history.undo() if undo else self.history.redo()
        if st is None:
            return
        for name, *rect in st.apply(undo):
            if name in ("height", "color", "weights", "over", "under"):
                self.view.invalidate(name, *rect)
        if any(k[0] == "over" for k in st.before):
            self._trees()
        extra = st.extra or {}
        for e in self.ext:
            if e.KEY in extra:
                e.restore(extra[e.KEY][0 if undo else 1])
        if "fields" in extra:
            self.fields = [fields.Field(n, c, dict(k)) for n, c, k in extra["fields"][0 if undo else 1]]
            self.fields_dirty = True
            self._refresh_fields()
        if "junctions" in extra:
            self.junctions, self.junc_sel = list(extra["junctions"][0 if undo else 1]), None
            self._draw_roads()
        if "roads" in extra:
            self.roads = list(extra["roads"][0 if undo else 1])
            self._refresh_roads()
        if "growth" in extra:
            kind, *states = extra["growth"]
            self.growth[kind].mats = [m.copy() for m in states[0 if undo else 1]]
            self.lv.dirty.add(kind + "_def")
            self._refresh_growth()
            self._trees()
        self._title()

    # ---- drogi ----
    def _road_sync(self):
        """Zapamiętuje stan dróg i terenu zgodny z plikami."""
        self.road_disk = {r.name: r.copy() for r in self.roads}
        self.h_saved = self.lv.height.copy()
        self._junction_shapes()
        self.junc_disk = {j: self._shapes[j][0] if j in self._shapes else None for j in self.junctions}

    def _road(self) -> roads.Road | None:
        i = self.road_list.currentRow()
        return self.roads[i] if 0 <= i < len(self.roads) else None

    def _tpl(self, r=None) -> roads.Template | None:
        return self.templates.get(r.template.lower() if r else self.road_type.currentData())

    def _fill_road_types(self):
        """Najpierw rodzaje użyte już na mapie, potem reszta alfabetycznie."""
        used = {}
        for r in self.roads:
            used[r.template.lower()] = used.get(r.template.lower(), 0) + 1
        cur, self._filling = self.road_type.currentData(), True
        self.road_type.clear()
        for k in sorted(self.templates, key=lambda k: (-used.get(k, 0), k)):
            t = self.templates[k]
            self.road_type.addItem(f"{t.name}  ·  {t.width:g} m" + (_t("  ·  użyta {0}×").format(used[k]) if k in used else ""), k)
        i = self.road_type.findData(cur or ("dirt_road_dry" if not used else None))
        self.road_type.setCurrentIndex(max(i, 0))
        self._filling = False
        self._show_road_type()

    def _show_road_type(self):
        t = self._tpl()
        self.road_view.clear()
        if t:
            self.road_view.setPixmap(self.thumbs.get(t.name.lower(), BIG).scaledToWidth(300, Qt.SmoothTransformation))
        self._road_layer_default()

    def _road_layer_default(self):
        """Podpowiada detal o takiej samej powierzchni jak droga."""
        t = self._tpl()
        if t and self.lv:
            self.road_layer.setCurrentIndex(self.layer_for(t))

    def layer_for(self, t: roads.Template) -> int:
        """Warstwa detalu o powierzchni takiej jak droga."""
        want = roads.surface_kind(t)
        fit = [(want.index(l.material.lower()), "field" in l.detail_name.lower(), i)
               for i, l in enumerate(self.lv.layers) if l.material.lower() in want]
        return min(fit)[2] if fit else 2

    def _road_type_changed(self, *_):
        if self._filling:
            return
        self._show_road_type()
        r, k = self._road(), self.road_type.currentData()
        if self.tool == "roadedit" and r and k and r.template.lower() != k:
            before = list(self.roads)
            self._replace_road(r, roads.replace(r, template=self.templates[k].name))
            self._road_push(before)

    def _road_params(self, *_):
        r = self._road()
        if self._filling or self.tool != "roadedit" or r is None:
            return
        before = list(self.roads)
        self._replace_road(r, roads.replace(r, prio=int(self.road_prio.value()),
                                            fade=(self.fade_a.value(), self.fade_b.value())))
        self._road_push(before)

    def _replace_road(self, old, new):
        self.roads[next(i for i, r in enumerate(self.roads) if r is old)] = new
        self._draw_roads()

    def _road_push(self, before, st=None, row=None, before_j=None):
        self._block.clear()
        if before != self.roads or (st and st.before) or before_j not in (None, self.junctions):
            st = st or edit.Stroke(self.lv)
            st.extra = {"roads": (before, list(self.roads))}
            if before_j is not None:
                st.extra["junctions"] = before_j, list(self.junctions)
            self.history.push(st)
        self._refresh_roads(row)
        self._title()

    def _refresh_roads(self, row=None):
        row = self.road_list.currentRow() if row is None else row
        self.road_list.blockSignals(True)
        self.road_list.clear()
        for r in self.roads:
            n = roads.curve(r.ctrl, 4)[1][-1] if r.usable else 0
            self.road_list.addItem(f"{r.name}  ·  {r.template}  ·  {n:.0f} m")
        self.road_list.setCurrentRow(min(max(row, 0), len(self.roads) - 1))
        self.road_list.blockSignals(False)
        fit(self.road_list, 3, 9)
        self._road_selected()

    def _road_selected(self, *_):
        r = self._road()
        if r and self.tool == "roadedit":
            self._filling = True
            self.road_type.setCurrentIndex(self.road_type.findData(r.template.lower()))
            self.fade_a.setValue(r.fade[0]), self.fade_b.setValue(r.fade[1]), self.road_prio.setValue(r.prio)
            self._filling = False
            self._show_road_type()
        self._draw_roads()

    def _goto_road(self, *_):
        r = self._road()
        if r and r.usable:
            P = np.array(r.pts)
            self.view.look_at(*map(float, (P.min(0) + P.max(0)) / 2), float(np.ptp(P, 0).max()) + 60)

    def _snapped(self, x, z, skip=None):
        return roads.snap(self.roads, x, z, 6.0, skip) if self.road_snap.isChecked() else (x, z)

    def _draw_roads(self, cursor=None):
        """Odświeża wstęgi dróg i punkty kontrolne w podglądzie."""
        if self.lv is None:
            return
        cur = self._road() if self.tool == "roadedit" else None
        todo, data = [(r, r is cur) for r in self.roads], {}
        pts = self.road_pts + ([cursor] if cursor else [])
        P = [p for i, p in enumerate(pts) if i == 0 or np.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 0.5]
        t = self._tpl()
        if len(P) > 1 and t:
            todo.append((roads.new_road(_t(" nowa"), t.name, P, prio=99), False))
        for r, sel in todo:
            t, key = self._tpl(r), (r.ctrl, r.template, r.fade)
            if t and r.usable:
                old = self._ribbons.get(r.name)
                if old is None or old[0] != key:
                    self._ribbons[r.name] = old = key, roads.preview(r, t)
                data[r.name] = r.template.lower(), r.prio, old[1], sel
        for i, (j, sh) in enumerate(self._junction_shapes().items()):
            data[f"\0{i}"] = sh.t.name.lower(), sh.prio, self._shapes[j][2], j == self.junc_sel
        self.view.set_roads(data)
        if self.tool == "junction":
            ok = [j for j in self.junctions if self._shapes.get(j, (0, None))[1] is not None]
            at = lambda q: np.array([[j.x, float(self.lv.height_at(j.x, j.z)) + 0.3, j.z] for j in q]).reshape(-1, 3)
            self.view.lines = []
            self.view.marks = [(at(q), c, 11.0) for q, c in (
                (ok, (.3, .8, 1, 1)), ([j for j in self.junctions if j not in ok], (1, .25, .2, 1)),
                ([self.junc_sel] if self.junc_sel else [], (1, .8, .2, 1))) if q]
            self._junc_text()
        elif self.tool in ("road", "roadedit"):
            show = self.road_pts if self.tool == "road" else (list(cur.pts) if cur and cur.usable else [])
            at = lambda q: np.array([[x, float(self.lv.height_at(x, z)) + 0.3, z] for x, z in q]).reshape(-1, 3)
            self.view.marks = [(at(show), (1, .8, .2, 1), 11.0)] if show else []
            self.view.lines = []
            if cur and cur.usable:
                c = roads.curve(cur.ctrl, 3)[0]
                self.view.lines = [(np.stack([c[:, 0], self.lv.height_at(c[:, 0], c[:, 1]) + 0.3, c[:, 1]], 1),
                                    (1, .8, .2, 1), False)]
        elif self.tool not in self.owner:
            self.view.marks = []
        self.view.update()

    def _finish_road(self):
        pts, self.road_pts = self.road_pts, []
        t = self._tpl()
        if len(pts) < 2 or t is None:
            self._draw_roads()
            self.statusBar().showMessage(_t("Droga musi mieć co najmniej 2 punkty"))
            return
        r = roads.new_road(roads.unique_name(self.roads + list(self.road_disk.values())), t.name, pts,
                           prio=int(self.road_prio.value()), fade=(self.fade_a.value(), self.fade_b.value()))
        before, st = list(self.roads), edit.Stroke(self.lv)
        self.roads.append(r)
        self._shape_under(st, r, t, self.road_level.isChecked(), self.road_paint.isChecked())
        before_j = list(self.junctions)
        if self.road_junc.isChecked():
            self._add_junctions(st, r.name)
        if self.road_clear.isChecked():
            self._cleared(growth.clear_line(st, roads.curve(r.ctrl, 2.0)[0], t.width / 2 + self.avoid_m.value()))
        self._road_push(before, st, len(self.roads) - 1, before_j)
        warn = _t(" Zakręt jest ciaśniejszy niż szerokość drogi.") if roads.tight_turn(r, t) else ""
        self.statusBar().showMessage(f"{r.name}: {roads.curve(r.ctrl)[1][-1]:.0f} m, {t.name}.{warn}")

    def _shape_under(self, st, r, t, terrain, paint):
        if terrain:
            self._inv("height", roads.conform(st, r, t, self.shoulder.value(), self.road_smooth.value()))
        if paint:
            i = self.road_layer.currentIndex()
            band = t.width / 2 * (self.road_band.value() / 100 - 1)
            for q in roads.paint_under(st, r, t, i, self._layer_texture(i), band):
                self._inv("weights", q), self._inv("color", q)

    def _layer_texture(self, i):
        stem = Path(self.lv.layers[i].color_texture.replace("\\", "/")).stem.lower()
        return self.texture(next((n for n in self.textures if n.lower() == stem), ""))

    def import_osm(self, auto=False):
        if not self.lv:
            self.statusBar().showMessage(_t("Najpierw otwórz albo utwórz mapę"))
            return
        if not self.templates:
            QMessageBox.warning(self, _t("Brak dróg"), _t("Nie znalazłem szablonów dróg. Wskaż folder moda w menu Plik."))
            return
        dlg = OsmDialog(self, auto or self.lv.geo is not None)
        if not dlg.exec():
            return
        if dlg.geo != self.lv.geo:
            self.lv.geo = dlg.geo
            self.lv.dirty.add("geo")
        before = list(self.roads)

        def ok(res):
            self.roads, st, n, js, bad = res
            before_j, self.junctions = list(self.junctions), js
            for name in {k[0] for k in st.before}:
                c = getattr(self.lv, name).shape[0]
                self._inv(name, (0, c, 0, c))
            self._select_tool("roadedit")
            self._fill_road_types()
            self._road_push(before, st, len(self.roads) - n, before_j)
            tight = _t(" W {0} ciasnych miejscach skrzyżowania się nie mieszczą.").format(bad) if bad else ""
            self.statusBar().showMessage(_t("Wczytano {0} dróg z OpenStreetMap, skrzyżowań: {1}.{2} Ctrl+Z cofa całość.").format(n, len(js), tight))
        self._run(_t("Wczytuję drogi…"), dlg.job(), ok)

    def road_terrain(self):
        r = self._road() if self.lv else None
        t = self._tpl(r) if r else None
        if t is None or not r.usable:
            self.statusBar().showMessage(_t("Najpierw wybierz drogę z listy"))
            return
        st = edit.Stroke(self.lv)
        self._shape_under(st, r, t, True, self.road_paint.isChecked())
        self._road_push(list(self.roads), st)
        self.statusBar().showMessage(_t("Dopasowano teren do drogi {0}").format(r.name))

    def del_road(self):
        r = self._road() if self.lv else None
        if r:
            before = list(self.roads)
            self.roads = [q for q in self.roads if q is not r]
            self._road_push(before)

    def _grab_road(self, x, z):
        reach = max(float(np.linalg.norm(self.view.eye - [x, float(self.lv.height_at(x, z)), z])) * 0.018, 1.5)
        r, before = self._road(), list(self.roads)
        if r and r.usable:
            d = [np.hypot(p[0] - x, p[1] - z) for p in r.pts]
            i = int(np.argmin(d))
            if d[i] <= reach:
                if not self.invert:
                    self.held = [r, i, before]
                elif len(r.pts) > 2:
                    self._replace_road(r, r.with_pts(r.pts[:i] + r.pts[i + 1:]))
                    self._road_push(before)
                return
            dist, p, seg = roads.nearest(r, x, z)
            if self.invert:
                if dist <= reach + 5:
                    new = r.with_pts(r.pts[:seg + 1] + ((x, z),) + r.pts[seg + 1:])
                    self._replace_road(r, new)
                    self.held = [new, seg + 1, before]
                return
        found = [(roads.nearest(q, x, z)[0], i) for i, q in enumerate(self.roads) if q.usable]
        d, i = min(found, default=(1e9, 0))
        t = self._tpl(self.roads[i]) if found else None
        if d <= max((t.width if t else 5) / 2, reach):
            self.road_list.setCurrentRow(i)

    def _move_point(self, x, z):
        r, i, _ = self.held
        p = self._snapped(x, z, r) if i in (0, len(r.pts) - 1) else (x, z)
        others = r.pts[:i] + r.pts[i + 1:]
        if p != r.pts[i] and min(np.hypot(p[0] - q[0], p[1] - q[1]) for q in others) > 1:
            new = r.with_pts(r.pts[:i] + (p,) + r.pts[i + 1:])
            self._replace_road(r, new)
            self.held[0] = new

    # ---- skrzyżowania ----
    def _junction_shapes(self) -> dict:
        """Kształty skrzyżowań; liczy od nowa tylko te, wokół których zmieniły się drogi."""
        if not self.junctions:
            self._shapes = {}
            return {}
        net = junctions.Network(self.roads, self.templates)
        pos = np.array([(j.x, j.z) for j in self.junctions])
        out, cache = {}, {}
        for j in self.junctions:
            key, old = net.key(j, pos), self._shapes.get(j)
            if old is None or old[0] != key:
                try:
                    sh = junctions.build(j, net, pos, self.templates, self.look)
                    old = key, sh, junctions.preview(sh, self.look(sh.t.name.lower()).strip)
                except junctions.TooTight:
                    old = key, None, None
            cache[j] = old
            if old[1] is not None:
                out[j] = old[1]
        self._shapes = cache
        return out

    def _add_junctions(self, st, only=None) -> tuple[int, int]:
        """Dokłada brakujące skrzyżowania (wszędzie albo przy jednej drodze) i wyrównuje pod nimi teren."""
        new, bad = junctions.find(self.roads, self.templates, self.junc_radius.value(), self.junctions, only)
        self.junctions = self.junctions + new
        sh = self._junction_shapes()
        new = [j for j in new if j in sh]
        self.junctions = [j for j in self.junctions if j in sh or j in self.junc_disk]
        if self.junc_level.isChecked():
            for j in new:
                self._inv("height", junctions.level_ground(st, sh[j], self.shoulder.value()))
        return len(new), bad

    def all_junctions(self):
        if not self.lv or not self.roads:
            self.statusBar().showMessage(_t("Na mapie nie ma jeszcze dróg"))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        before, st = list(self.junctions), edit.Stroke(self.lv)
        n, bad = self._add_junctions(st)
        QApplication.restoreOverrideCursor()
        self._junc_push(before, st)
        self.statusBar().showMessage(_t("Nowe skrzyżowania: {0}.").format(n) + (
            _t(" W {0} miejscach się nie mieszczą, bo drogi są za blisko siebie.").format(bad) if bad else ""))

    def _junc_push(self, before, st=None):
        self._block.clear()
        if before != self.junctions or (st and st.before):
            st = st or edit.Stroke(self.lv)
            st.extra = {"junctions": (before, list(self.junctions))}
            self.history.push(st)
        self._draw_roads()
        self._title()

    def _set_junctions(self, js):
        if self.lv:
            before, self.junctions, self.junc_sel = list(self.junctions), js, None
            self._junc_push(before)

    def del_junction(self):
        if self.junc_sel:
            self._set_junctions([j for j in self.junctions if j != self.junc_sel])

    def _click_junction(self, x, z):
        near = min(self.junctions, key=lambda j: np.hypot(j.x - x, j.z - z), default=None)
        if near and np.hypot(near.x - x, near.z - z) < 12:
            self.junc_sel, self._filling = near, True
            self.junc_radius.setValue(near.radius)
            self.junc_type.setCurrentIndex(max(self.junc_type.findData(near.template), 0))
            self._filling = False
            self._draw_roads()
            return
        net = junctions.Network(self.roads, self.templates)
        spots = [p for p in net.nodes() if np.hypot(p[0] - x, p[1] - z) < 15]
        spots = [p for p in spots if len(net.arms(*p)) >= 3]
        if not spots:
            self.statusBar().showMessage(_t("Tu nie spotykają się co najmniej trzy ramiona dróg (polna droga po prostu dochodzi do asfaltu)"))
            return
        p = min(spots, key=lambda p: np.hypot(p[0] - x, p[1] - z))
        j = junctions.Junction(round(p[0], 2), round(p[1], 2), self.junc_radius.value(), self.junc_type.currentData() or "")
        before, st = list(self.junctions), edit.Stroke(self.lv)
        self.junctions = [k for k in self.junctions if np.hypot(k.x - j.x, k.z - j.z) >= 9] + [j]    # w tym miejscu może być tylko jedno
        sh = self._junction_shapes().get(j)
        if sh is None:
            self.junctions = before
            self.statusBar().showMessage(_t("Skrzyżowanie się tu nie mieści. Rozsuń drogi albo zmień kąt."))
            self._draw_roads()
            return
        if self.junc_level.isChecked():
            self._inv("height", junctions.level_ground(st, sh, self.shoulder.value()))
        self.junc_sel = j
        self._junc_push(before, st)

    def _junc_params(self, *_):
        old = self.junc_sel
        if self._filling or old is None or self.tool != "junction":
            return
        new = junctions.Junction(old.x, old.z, self.junc_radius.value(), self.junc_type.currentData() or "")
        if new != old:
            before = list(self.junctions)
            self.junctions, self.junc_sel = [new if j == old else j for j in self.junctions], new
            self._junc_push(before)

    def _junc_text(self):
        bad = sum(self._shapes.get(j, (0, None))[1] is None for j in self.junctions)
        self.junc_info.setText(_t("Skrzyżowania na mapie: {0}.").format(len(self.junctions)) + (
            _t("\nCzerwone punkty ({0}): drogi już się tu nie schodzą albo jest za ciasno.").format(bad) if bad else "")
            + (_t("\nZaznaczone: możesz zmienić promień i nawierzchnię.") if self.junc_sel else ""))

    # ---- okopy i kratery ----
    def _dig_ground(self):
        i = self.dig_layer.currentIndex()
        return (i, self._layer_texture(i)) if self.dig_paint.isChecked() else (None, None)

    def _dig_info(self, *_):
        s = self.lv.scale if self.lv else 2.0
        w = max(self.tr_width.value(), s)
        self.dig_info.setText({
            "cut": _t("Skarpa zajmuje jedno oczko siatki ({0:g} m). Ostrzejszej krawędzi teren BF2 nie pokaże.").format(s),
            "trench": _t("Na siatce {0:g} m ten okop ma {1:g} m dna i {2:g} m u góry. ").format(s, w, w + 2 * s)
                      + (_t("Do wąskich okopów lepsza jest siatka 2 m albo gotowe obiekty okopów.") if s > 2 else ""),
            "crater": _t("Leje mniejsze niż ok. {0:g} m promienia są tylko malowane, bo nie mieszczą się w siatce {1:g} m.").format(s, s),
        }.get(self.tool, ""))

    def _trench(self) -> digging.Trench:
        return digging.Trench(self.tr_pattern.currentData(), self.tr_width.value(), self.tr_depth.value(), self.tr_par.value(),
                              self.tr_sides.currentData(), self.tr_len.value(), self.tr_amp.value(), self.tr_ramp.value(),
                              self.tr_rough.value() / 100, self.tr_snap.isChecked())

    def _trench_lines(self, p=None):
        pts = self.trench_pts + ([p] if p else [])
        pts = [q for i, q in enumerate(pts) if i == 0 or np.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 0.5]
        self.view.lines = [(self._drape(digging.trench_path(pts, self._trench(), self.lv.scale).tolist()),
                            (1, .8, .2, 1), False)] if len(pts) > 1 else []
        self.view.update()

    def _finish_trench(self):
        pts, self.trench_pts, self.view.lines = self.trench_pts, [], []
        pts = [q for i, q in enumerate(pts) if i == 0 or np.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) > 0.5]
        self.view.update()
        if len(pts) < 2:
            self.statusBar().showMessage(_t("Okop musi mieć co najmniej 2 punkty"))
            return
        st = edit.Stroke(self.lv)
        rect, boxes = digging.trench(st, pts, self._trench(), *self._dig_ground(), int(time.time() * 1000) % (1 << 31))
        self._inv("height", rect)
        for q in boxes:
            self._inv("weights", q), self._inv("color", q)
        if self.dig_clear.isChecked():
            t = self._trench()
            self._cleared(growth.clear_line(st, digging.trench_path(pts, t, self.lv.scale), t.width / 2 + 2 * self.lv.scale))
        if st.before:
            self.history.push(st)
        self._title()
        self.statusBar().showMessage(_t("Okop: {0:.0f} m").format(float(np.hypot(*np.diff(np.array(pts), axis=0).T).sum())))

    # ---- roślinność ----
    def _kind(self) -> str:
        return "under" if self.tool == "under" else "over"

    def _mat(self) -> growth.Mat | None:
        g, i = self.growth.get(self._kind()), self.mat_list.currentRow()
        return g.mats[i] if g and 0 <= i < len(g.mats) else None

    def _show_growth(self):
        """Kolorowa nakładka tylko przy narzędziach roślinności."""
        on = self.lv is not None and self.tool in ("over", "under")
        self.view.set_growth(getattr(self.lv, self.tool) if on else None)
        if on:
            self._refresh_growth()

    def _refresh_growth(self, row=None):
        if self._kind() == "under":
            self.view.grass_changed()
        g = self.growth.get(self._kind())
        if g is None:
            return
        row = self.mat_list.currentRow() if row is None else row
        self.view.palette = growth.COLORS.astype(np.float32) / 255
        self.mat_list.clear()
        for m in g.mats:
            what = list(dict.fromkeys(d.get("geometry") or d.get("Texture", "?") for _, d in m.types))
            self.mat_list.addItem(QListWidgetItem(f"{m.name}\n{', '.join(what)}"))
            self.mat_list.item(self.mat_list.count() - 1).setToolTip(_t("Numer {0}: ").format(m.id) + ", ".join(what))
        self.mat_list.setCurrentRow(min(max(row, 0), len(g.mats) - 1))
        self._plant_icons()
        fit(self.mat_list, 2, 6)
        self.growth_info.setText(
            _t("Drzewa w podglądzie stoją w przybliżonych miejscach, ale tak gęsto jak w grze. Po zmianie "
               "overgrowth skompiluj go w BF2Editorze, bo inaczej kolizje drzew nie będą się zgadzać.") if self._kind() == "over" else
            _t("Kępy trawy widać z bliska, a z daleka sam kolor. Stoją w przybliżonych miejscach. Po dodaniu lub "
               "zmianie zestawu zapisz mapę w BF2Editorze, żeby powstały Undergrowth.dat i atlas tekstur."))

    def _plant_icons(self):
        g = self.growth.get(self._kind()) if self.lv else None
        for i, m in enumerate(g.mats if g else ()):
            if i < self.mat_list.count():
                self.mat_list.item(i).setIcon(self.plants.strip(plant_keys(self._kind(), m), QColor(*map(int, growth.COLORS[m.id & 15]))))
        self._plant_view()

    def _plant_view(self, *_):
        """Rośliny wybranego zestawu pod listą."""
        m = self._mat() if self.lv else None
        if m and m.types:
            px = self.plants.sheet(plant_keys(self._kind(), m), 312)
            self.plant_view.setPixmap(px)
            self.plant_view.setMinimumHeight(px.height())   # przy zawijaniu tekstu etykieta nie pilnuje wysokości obrazka
        else:
            self.plant_view.setMinimumHeight(0)
            self.plant_view.setText(_t("Ten zestaw jest pusty. Dodaj rośliny przyciskiem „Edytuj rośliny…”.") if m else
                                    _t("Ta mapa nie ma jeszcze zestawów roślin. Dodaj gotowy z innej mapy."))

    def _cleared(self, kinds):
        if kinds:
            self.view.set_growth(self.view.growth)
        if "over" in kinds:
            self._trees()

    def _walk_toggled(self, on):
        if not on:
            self.view.stop_walk()
            self.statusBar().clearMessage()
        elif not self.view.soldier:
            if self.lv is None:
                self.a_walk.setChecked(False)
                return
            self.view.start_walk(self.ext[0].lib, self.meshes.file, self.meshes.anchor)
            self.statusBar().showMessage(_t("Chodzisz jako żołnierz. Esc kończy") + (
                "" if self.ext[0].lib else _t(". Biblioteka obiektów jeszcze się wczytuje, więc na razie przechodzisz przez ściany")))

    def _trees_toggled(self, on):
        self.trees_on = on
        self._trees()

    def _trees(self):
        ok = self.lv is not None and self.trees_on and self.growth
        self.view.set_trees(self.scatter.place(self.lv, self.growth["over"], self.meshes.radius) if ok else {}, self.meshes.get)

    def _blocked(self, kind):
        if not self.avoid.isChecked():
            return None
        if kind not in self._block:
            c = [np.array(list(f.clumps.values()), float).reshape(len(f.clumps), -1)[:, :2] for f in self.fields if f.clumps]
            self._block[kind] = growth.road_block(
                self.lv, getattr(self.lv, kind), self.roads, self.templates, self.avoid_m.value(),
                [s.outline for s in self._junction_shapes().values()], np.concatenate(c) if c else ())
        return self._block[kind]

    def _fill_growth(self, mask):
        m = self._mat()
        if m is None or mask is None:
            self.statusBar().showMessage(_t("Wybierz zestaw roślin i zaznacz warunek: detal, nachylenie albo wysokość"))
            return
        k, st = self._kind(), edit.Stroke(self.lv)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        n = growth.fill(st, k, m.id, mask, self._blocked(k))
        QApplication.restoreOverrideCursor()
        self._growth_push(st, k)
        self.statusBar().showMessage(_t("{0}: {1:.1f}% mapy").format(m.name, 100 * n / getattr(self.lv, k).size))

    def _growth_push(self, st, kind):
        if st.before or st.extra:
            self.history.push(st)
        self._show_growth()
        if kind == "over":
            self._trees()
        self._title()

    def clear_growth(self):
        if self.lv:
            st, n, was = edit.Stroke(self.lv), {}, self.avoid.isChecked()
            self.avoid.setChecked(True)
            for k in ("over", "under"):
                n[k] = growth.clear(st, k, self._blocked(k))
            self.avoid.setChecked(was)
            self._growth_push(st, "over")
            self.statusBar().showMessage(_t("Wyczyszczono punktów siatki: overgrowth {0}, undergrowth {1}").format(n['over'], n['under']))

    def _change_plants(self, fn, row=None):
        """Zmiana definicji zestawów z cofaniem."""
        k, st = self._kind(), edit.Stroke(self.lv)
        g = self.growth[k]
        before = [m.copy() for m in g.mats]
        if fn(g, st) is False:
            return
        self.lv.dirty.add(k + "_def")
        st.extra = {"growth": (k, before, [m.copy() for m in g.mats])}
        self._refresh_growth(row)
        self._growth_push(st, k)

    def add_plants(self):
        if not self.lv:
            return
        k = self._kind()
        d = LibraryDialog(self, k, growth.library(self.mod / "levels", k))
        if d.exec() and d.chosen():
            def fn(g, st):
                if growth.add(g, d.chosen()) is None:
                    QMessageBox.information(self, _t("Brak miejsca"), _t("Mapa może mieć najwyżej 15 zestawów. Usuń któryś."))
                    return False
            self._change_plants(fn, 99)

    def del_plants(self):
        m = self._mat() if self.lv else None
        if m:
            def fn(g, st):
                g.mats.remove(m)
                a = getattr(self.lv, self._kind())
                growth.clear(st, self._kind(), a == m.id)
            self._change_plants(fn)

    def edit_plants(self):
        m = self._mat() if self.lv else None
        if m:
            d = PlantsDialog(self, self._kind(), m, self.meshes.names() if self._kind() == "over" else [])
            if d.exec():
                def fn(g, st):
                    m.types = d.types()
                self._change_plants(fn)

    # ---- pola ----
    def _snapshot(self):
        return [(f.name, f.crop, dict(f.clumps)) for f in self.fields]

    def _field(self):
        i = self.field_list.currentRow()
        return self.fields[i] if 0 <= i < len(self.fields) else None

    def _need_field(self) -> bool:
        if not self.crops:
            QMessageBox.warning(self, _t("Brak kęp"), _t("Nie znalazłem kęp pól. Wskaż folder moda w menu Plik."))
            return False
        if self._field() is None or (self._field().crop != self.crop.currentText() and not self.invert):
            self.add_field()
        return self._field() is not None

    def add_field(self):
        if self.lv is None or not self.crops:
            return
        self.fields.append(fields.Field(fields.unique_name(self.lv.name, self.fields), self.crop.currentText()))
        self._refresh_fields(len(self.fields) - 1)

    def del_field(self):
        f = self._field()
        if f:
            st, before = edit.Stroke(self.lv), self._snapshot()
            self.fields.remove(f)
            st.extra = {"fields": (before, self._snapshot())}
            self.history.push(st)
            self.fields_dirty = True
            self._refresh_fields()
            self._title()

    def _refresh_fields(self, row=None):
        row = self.field_list.currentRow() if row is None else row
        self.field_list.blockSignals(True)
        self.field_list.clear()
        for f in self.fields:
            self.field_list.addItem(_t("Pole {0}  ·  {1}  ·  {2} kęp").format(f.name.rsplit('_', 1)[-1], f.crop.replace('_clump', ''), len(f.clumps)))
            self.field_list.item(self.field_list.count() - 1).setToolTip(f.name)
        self.field_list.setCurrentRow(min(max(row, 0), len(self.fields) - 1))
        self.field_list.blockSignals(False)
        fit(self.field_list, 3, 9)
        self._clumps()

    def _clumps(self):
        cur, data = self._field(), {}
        for f in self.fields:
            a = f.array()
            data.setdefault(f.crop, []).append(np.concatenate([a, np.full((len(a), 1), float(f is cur), np.float32)], 1))
        self.view.set_clumps({k: np.concatenate(v) for k, v in data.items()} |
                             {k: np.zeros((0, 4), np.float32) for k in self.crops if k not in data})
        if cur and cur.clumps:
            c = self.crops[cur.crop]
            v = len(cur.clumps) * c.verts
            x, _, z = fields.pivot(self.lv, cur)
            t = (_t("{0} kęp, ok. {1:.2f} ha, {2:.0f} tys. wierzchołków, {3:.1f} MB.\nŚrodek na wierzchołku x {4:g}, z {5:g}.").format(len(cur.clumps), len(cur.clumps) * c.spacing**2 * .866 / 10000, v / 1000, v * 72 / 1e6, x, z))
            if v > 300_000:
                t += _t("\nDuże pole: podziel je albo wybierz uprawę o mniejszej liczbie wierzchołków.")
            self.field_info.setText(t)
        else:
            self.field_info.setText(_t("Wybierz uprawę i maluj albo obrysuj pole."))

    def _goto_field(self, *_):
        f = self._field()
        if f and f.clumps:
            x, _, z = fields.pivot(self.lv, f)
            self.view.look_at(x, z, float(np.ptp(f.array()[:, :2], 0).max()) + 60)

    def _drape(self, pts, loop=False):
        P = np.array(list(pts) + ([pts[0]] if loop else []), float)
        out = []
        for a, b in zip(P[:-1], P[1:]):
            k = max(int(np.hypot(*(b - a)) / 4), 1)
            out.append(a + (b - a) * (np.arange(k) / k)[:, None])
        q = np.concatenate(out + [P[-1:]])
        return np.stack([q[:, 0], self.lv.height_at(q[:, 0], q[:, 1]) + 0.5, q[:, 1]], 1)

    def _poly_lines(self, p):
        pts = self.poly + ([p] if p else [])
        self.view.lines = [(self._drape(pts, len(pts) > 2), (1, .8, .2, 1), False)] if len(pts) > 1 else []
        self.view.update()

    def _finish_poly(self):
        pts, self.poly = self.poly, []
        self.view.lines = []
        P = [p for i, p in enumerate(pts) if i == 0 or np.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]) > 0.5]
        self.view.update()
        if len(P) < 3:
            self.statusBar().showMessage(_t("Obrys pola musi mieć co najmniej 3 narożniki"))
            return
        self.invert, before = False, self._snapshot()
        if self._field() is None or self._field().clumps:
            self.add_field()                       # każdy obrys to osobne pole
        elif not self._need_field():
            return
        f = self._field()
        if f is None:
            return
        n = fields.fill_polygon(f, self.crops[f.crop], P, self.margin.value(), self.lv.half)
        st = edit.Stroke(self.lv)
        if self.ground.isChecked():
            r = edit.polygon_alpha(self.lv, P, 1.5)
            if r:
                edit.apply_alpha(st, *r, 2, self.texture(self.ground_tex.currentText()))
                self._inv("color", r[:4]), self._inv("weights", r[:4])
        st.extra = {"fields": (before, self._snapshot())}
        self.history.push(st)
        self.fields_dirty = True
        self._refresh_fields()
        self._title()
        self.statusBar().showMessage(_t("{0}: {1} kęp. Zapis scali je w jeden obiekt.").format(f.name, n))

    def export_fields(self):
        if self.lv and any(f.clumps for f in self.fields):
            self.fields_dirty = True
            self.save()

    def keyPressEvent(self, e):
        done = e.key() in (Qt.Key_Return, Qt.Key_Enter)
        if self.tool in self.owner and self.lv:
            if not self.owner[self.tool].key(e):
                super().keyPressEvent(e)
            return
        if self.tool == "poly" and done:
            self._finish_poly()
        elif self.tool == "trench" and done:
            self._finish_trench()
        elif self.tool == "trench" and e.key() == Qt.Key_Backspace:
            self.trench_pts = self.trench_pts[:-1]
            self._trench_lines()
        elif self.tool == "junction" and e.key() == Qt.Key_Delete:
            self.del_junction()
        elif self.tool == "road" and done:
            self._finish_road()
        elif self.tool == "road" and e.key() == Qt.Key_Backspace:
            self.road_pts = self.road_pts[:-1]
            self._draw_roads(self.view.cursor3d if self.road_pts else None)
        elif self.tool == "roadedit" and e.key() == Qt.Key_Delete:
            self.del_road()
        elif self.tool in ("road", "roadedit") and e.key() == Qt.Key_Escape:
            self.road_pts = []
            self._draw_roads()
        elif e.key() == Qt.Key_Escape:
            self.poly, self.trench_pts = [], []
            self.view.lines = []
            self.view.update()
        else:
            super().keyPressEvent(e)

    # ---- operacje na całej mapie ----
    def _whole_height(self, fn):
        st = edit.Stroke(self.lv)
        st.touch("height", 0, self.lv.n, 0, self.lv.n)
        fn(st)
        self.lv.dirty.add("height")
        self.history.push(st)
        self.view.invalidate("height", 0, self.lv.n, 0, self.lv.n)
        self._title()

    def smooth_all(self):
        if self.lv:
            r = self.lv.world * 2
            self._whole_height(lambda st: edit.sculpt(st, "smooth", 0, 0, r, 1, 0.95, dt=1))

    def heights(self):
        if not self.lv:
            return
        d = HeightDialog(self, self.lv)
        if not d.exec():
            return
        sea = d.sea.value() if d.sea_on.isChecked() else -10000.0
        if sea != self.lv.sea_level:
            self.lv.sea_level = sea
            self.lv.dirty.add("sea")
        lo, hi = float(self.lv.height.min()), float(self.lv.height.max())
        if abs(d.lo.value() - lo) > 0.05 or abs(d.hi.value() - hi) > 0.05:
            try:
                self.lv.remap_heights(d.lo.value(), d.hi.value())
            except ValueError as e:
                QMessageBox.warning(self, _t("Zakres wysokości"), str(e))
                return
            self.history = edit.History()          # otoczenie też się zmienia, więc cofanie zaczyna się od nowa
            self.view.invalidate_all()
        self.view.update()
        self._title()

    def import_image(self):
        if not self.lv:
            return
        p, _ = QFileDialog.getOpenFileName(self, _t("Obraz (północ u góry)"), "", _t("Obrazy (*.png *.jpg *.tif *.bmp)"))
        if not p:
            return
        Image.MAX_IMAGE_PIXELS = 20000 * 20000
        c = self.lv.color.shape[0]
        img = np.asarray(Image.open(p).convert("RGB").resize((c, c), Image.LANCZOS))[::-1]
        st = edit.Stroke(self.lv)
        st.touch("color", 0, c, 0, c)
        self.lv.color[:] = img
        self.lv.mark_px("color", 0, c, 0, c)
        self.history.push(st)
        self.view.invalidate("color", 0, c, 0, c)
        self._title()

    def help(self):
        QMessageBox.information(self, _t("Sterowanie"), (
            _t("Działy po lewej są ułożone w kolejności pracy nad mapą. Klawisze 1–9 i 0 przełączają działy, Ctrl+F "
               "szuka narzędzia\n\nPrawy przycisk + mysz: obracanie kamery\nŚrodkowy przycisk: przesuwanie\nKółko: "
               "przybliżanie\nW A S D, Q E: lot kamery\nShift + kółko: rozmiar pędzla\nLewy przycisk: użycie narzędzia\n"
               "Ctrl + lewy: odwrotne działanie (obniż, usyp wał, usuń kępy lub rośliny, pobierz kolor lub detal)\n"
               "Drogi i okopy: Enter kończy, Backspace cofa punkt, Ctrl + klik dodaje lub usuwa punkt, Delete usuwa "
               "drogę\nSkrzyżowanie: klik tworzy albo wybiera, Delete usuwa\nObiekty, rozgrywka, dźwięki: klik "
               "wybiera, przeciąganie przesuwa, Delete usuwa, przecinek i kropka obracają\nObiekty: Ctrl+1 przesuwanie, Ctrl+2 obracanie, "
               "Ctrl+3 przyciąganie do siatki, Ctrl+4 do obiektów, dwuklik dokładne wartości\nObiekty: Ctrl+C i Ctrl+V kopiują i wklejają, Ctrl+Shift+C i "
               "Ctrl+Shift+V położenie z obrotem, Ctrl przy obracaniu skacze co 45°\nStawianie obiektu: środkowy przycisk obraca, a kliknięty zmienia oś\nCtrl+K: sprawdź mapę, "
               "Ctrl+M: minimapa\nRuchome: „Zrób ruchomy” i klik w obiekt, potem „Dodaj przycisk”, spacja pokazuje "
               "ruch\nF1–F5: tryby widoku, F6: drzewa, F7: obiekty, F8: światło i mgła jak w grze, F9: trawa, G: "
               "siatka, T: widok z góry\nC: chodzenie jako żołnierz tam, gdzie patrzy środek widoku. W A S D, mysz, "
               "Shift sprint, Spacja skok, Ctrl kucnij, Z leż, Esc kończy\nCtrl+Z / Ctrl+Y: cofnij / ponów\n\nPo "
               "zapisie otwórz mapę w BF2Editorze i zapisz ją tam ponownie. To kompiluje teren (terraindata.raw).\n\n")
            + geo.ATTRIBUTION + "\n" + osm.ATTRIBUTION))


def make_shortcut(folder: Path) -> Path:
    """Skrót z ikoną koparki. Plik .bat nie może mieć własnej ikony."""
    link = Path(folder) / (_t("Edytor map BF2") + ".lnk")
    exe = Path(sys.executable)
    exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    # ścieżki idą przez zmienne środowiskowe, więc apostrofy i polskie litery w nich nie szkodzą
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:L_LINK); $s.TargetPath = $env:L_EXE; "
              "$s.Arguments = '\"' + $env:L_MAIN + '\"'; $s.WorkingDirectory = $env:L_DIR; $s.IconLocation = $env:L_ICON; $s.Save()")
    env = {**os.environ, "L_LINK": str(link), "L_EXE": str(exe), "L_MAIN": str(ROOT / "main.py"), "L_DIR": str(ROOT), "L_ICON": str(ICON)}
    subprocess.run(["powershell", "-NoProfile", "-Command", "$ErrorActionPreference = 'Stop'; " + script], env=env, check=True, timeout=30,
                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return link


def main():
    try:                                                # bez tego pasek zadań pokazuje ikonę Pythona
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON)))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    w = MainWindow()
    w.show()
    w.watch_updates()
    if len(sys.argv) > 1:
        w.open_level(Path(sys.argv[1]))
    return app.exec()
