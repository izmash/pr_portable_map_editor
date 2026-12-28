"""Scale and rotation of a real place, GeoTIFF files with their coordinates, addresses of map servers. No internet needed."""
import numpy as np
import pytest
from PIL import Image, TiffImagePlugin

from bf2map import geo, georaster as gr, level, newlevel, osm


def tif(path, a, place, scale, code, geographic=False, nodata=None, point=False):
    t = TiffImagePlugin.ImageFileDirectory_v2()
    t[33550], t[33922] = (*scale, 0.0), (0.0, 0.0, 0.0, *place, 0.0)
    t.tagtype[33550] = t.tagtype[33922] = 12
    t[34735] = (1, 1, 0, 3, 1024, 0, 1, 2 if geographic else 1, 1025, 0, 1, 2 if point else 1, 2048 if geographic else 3072, 0, 1, code)
    t.tagtype[34735] = 3
    if nodata is not None:
        t[42113] = str(nodata)
        t.tagtype[42113] = 2
    Image.fromarray(a).save(path, tiffinfo=t)
    return path


def test_scale_and_rotation():
    a = geo.Frame(49.5, 20.0)
    for scale, turn in ((1, 0), (2, 0), (.5, 90), (3, 45), (1, 315)):
        b = geo.Frame(49.5, 20.0, scale, turn)
        lon, lat = b.lonlat(np.array([0.0, 100.0]), np.array([100.0, 0.0]))
        x, z = b.xz(lat, lon)
        assert np.allclose(x, (0, 100), atol=1e-3) and np.allclose(z, (100, 0), atol=1e-3)
        e, n = a.xz(lat, lon)                           # the top of the map points at `turn`, its right side 90° further
        assert np.allclose((e[0], n[0]), (100 * scale * np.sin(np.radians(turn)), 100 * scale * np.cos(np.radians(turn))), atol=1e-2)
        assert np.allclose((e[1], n[1]), (100 * scale * np.cos(np.radians(turn)), -100 * scale * np.sin(np.radians(turn))), atol=1e-2)


def test_roads_follow_the_scale_and_rotation():
    lon, lat = geo.Frame(49.5, 20.0).lonlat(np.array([0.0, 0.0]), np.array([-100.0, 300.0]))      # a road to the north
    way = {"tags": {"highway": "residential"}, "geometry": [{"lat": float(a), "lon": float(o)} for a, o in zip(lat, lon)]}
    net = osm.build([way], geo.Frame(49.5, 20.0, 2, 90), 500)       # east at the top: north is on the left
    assert np.allclose(net.lines[0].pts, [[50, 0], [-150, 0]], atol=.05)


def test_location_with_scale_is_kept(tmp_path):
    lv = level.blank(tmp_path / "m", 257, 2)
    lv.geo, lv.geo_fit = (49.5, 20.25), (2.5, 135.0)
    lv.dirty.add("geo")
    newlevel.write_skeleton(lv)
    level.save(lv, tmp_path / "b")
    b = level.load(lv.path)
    assert b.geo == (49.5, 20.25) and b.geo_fit == (2.5, 135.0)


def test_terrain_from_a_file(tmp_path):
    """A plane in EPSG:32634 with a hole; the heights have to come out at the right place, also turned and in another scale."""
    fr = geo.Frame(49.5, 20.0, 1.5, 45)
    e0, n0 = map(float, gr.crs(32634).fwd(49.5, 20.0))
    c, r = np.meshgrid(np.arange(1000) * 2 + 1 - 1000, 1000 - (np.arange(1000) * 2 + 1))
    a = (300 + c * .1 + r * .05).astype(np.float32)
    a[480:520, 480:520] = -9999
    f = gr.Raster(tif(tmp_path / "t.tif", a, (e0 - 1000, n0 + 1000), (2.0, 2.0), 32634, nodata=-9999))
    assert np.allclose(f.center, (49.5, 20.0), atol=1e-6)
    X, Z = np.meshgrid(np.linspace(-300, 300, 41), np.linspace(-300, 300, 41))
    lon, lat = fr.lonlat(X, Z)
    h, ok = f.heights(lat, lon)
    e, n = gr.crs(32634).fwd(lat, lon)
    hole = (np.abs(e - e0) < 41) & (np.abs(n - n0) < 41)
    hole |= (np.abs(e - e0) < 62) & (np.abs(n - n0) < 62)                    # pixels at its edge are averaged with it
    want = 300 + (e - e0) * .1 + (n - n0) * .05
    assert not ok[hole & (np.abs(e - e0) < 15) & (np.abs(n - n0) < 15)].any() and ok[~hole].all() and np.abs(h - want)[~hole].max() < .2
    assert np.abs(geo.Frame(49.5, 20.0).xz(lat, lon)[0] - (e - e0)).max() < 25       # the zone is turned a little against true north
    with pytest.raises(ValueError, match="terrain model"):
        f.colors(lat, lon)


def test_the_rest_comes_from_the_internet_and_is_fitted(tmp_path, monkeypatch):
    monkeypatch.setattr(geo, "_world_height", lambda lon, lat, step, p: np.full(lat.shape, 100.0, np.float32))
    a = np.full((100, 100), 250, np.int16)
    f = gr.Raster(tif(tmp_path / "t.tif", a, (10.0, 45.0), (1e-4, 1e-4), 4326, geographic=True))
    assert np.allclose(f.center, (44.995, 10.005))
    h, src = geo.elevation(geo.Frame(44.995, 10.0), -800, -800, 1600, 65, own=f)
    assert np.allclose(h, 250, atol=.01) and src.startswith("t.tif, the rest")
    with pytest.raises(geo.GeoError, match="does not cover"):
        geo.elevation(geo.Frame(10, 10), -800, -800, 1600, 65, own=f)
    assert np.allclose(geo.elevation(geo.Frame(10, 10), -800, -800, 1600, 65, detailed=False, own=f)[0], 100)


def test_imagery_from_files(tmp_path, monkeypatch):
    a = np.zeros((200, 200, 3), np.uint8)
    a[:100, 100:] = 255, 0, 0                            # north-east is red
    fr = geo.Frame(50.0, 14.0)
    x, y = gr.Mercator.fwd(50.0, 14.0)
    k = 1 / np.cos(np.radians(50))
    f = gr.Raster(tif(tmp_path / "p.tif", a, (x - 100 * k, y + 100 * k), (k, k), 3857))
    img, src = geo.photo(fr, -90, -90, 180, 90, own=f, strict=True)
    assert src == "p.tif" and img[70, 70, 0] > 250 and img[20, 70, 0] < 5 and img[70, 20, 0] < 5        # row 0 is the south
    img, _ = geo.photo(geo.Frame(50.0, 14.0, 1, 90), -90, -90, 180, 90, own=f)       # east at the top: the red corner moves to the left
    assert img[70, 20, 0] > 250 and img[70, 70, 0] < 5
    Image.fromarray(a).save(tmp_path / "w.png")
    (tmp_path / "w.pgw").write_text("0.0001\n0\n0\n-0.0001\n14.00005\n50.99995\n")
    assert np.allclose(gr.Raster(tmp_path / "w.png").center, (50.99, 14.01))
    Image.fromarray(a).save(tmp_path / "lost.png")
    with pytest.raises(ValueError, match="where in the world"):
        gr.Raster(tmp_path / "lost.png")
    with pytest.raises(ValueError, match="EPSG:4326"):
        gr.Raster(tif(tmp_path / "x.tif", a, (0, 0), (1, 1), 27700))


def test_addresses(monkeypatch):
    for bad in ("maps", "https://a.b/map", "https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}"):
        with pytest.raises(ValueError):
            gr.server(bad)
    s = gr.server("https://a.b/wms?key=1&LAYERS=photo&bbox=1,2&SERVICE=WMS")
    assert (s.url, s.layers, s.name) == ("https://a.b/wms?key=1", "photo", "a.b")
    got = []

    def one(url, params=None, tries=3):
        import io
        z, x, y = map(int, url.split("/")[-3:])
        got.append(z)
        q = np.zeros((256, 256, 3), np.uint8)
        q[...] = (x % 200) + 20, (y % 200) + 20, 90
        b = io.BytesIO()
        Image.fromarray(q).save(b, "PNG")
        return b.getvalue()
    monkeypatch.setattr(gr, "_get", one)
    img, src = geo.photo(geo.Frame(50, 14), -200, -200, 400, 100, own=gr.server("https://t.x/{z}/{x}/{y}"), strict=True)
    z = got[0]
    n = 2 ** z
    x = int((14 + 180) / 360 * n)
    y = int((1 - np.arcsinh(np.tan(np.radians(50))) / np.pi) / 2 * n)
    assert src == "t.x" and tuple(img[50, 50][:2]) == (x % 200 + 20, y % 200 + 20) and len(set(got)) == 1


def test_open_imagery_is_chosen_by_place(monkeypatch):
    calls = []

    def colors(self, lat, lon, res=1.0, progress=None):
        calls.append(self.name)
        on = np.ones(lat.shape, bool)
        on[:, :5] = False
        return np.full((*lat.shape, 3), 80.0), on if "Czech" in self.name else ~on
    monkeypatch.setattr(gr.Server, "colors", colors)
    monkeypatch.setattr(geo, "_world_photo", lambda lon, lat, p: np.full((*lat.shape, 3), 200.0))
    monkeypatch.setattr(geo, "_geoportal_photo", lambda lat, lon, res, p: (np.full((*lat.shape, 3), 255.0), np.zeros(lat.shape, bool)))       # Prague lies in the box of Poland
    img, src = geo.photo(geo.Frame(50.08, 14.42), -100, -100, 200, 64)
    assert src == "Czechia: ČÚZK + Sentinel-2" and img[5, 3, 0] == 200 and img[5, 40, 0] == 80
    img, src = geo.photo(geo.Frame(40.4, -3.7), -100, -100, 200, 64)          # hardly any picture there: the satellite instead
    assert src.startswith("Sentinel-2") and (img == 200).all() and calls[-1].startswith("Spain")


def test_rotation_slider():
    from PySide6.QtWidgets import QApplication, QFormLayout, QWidget

    from bf2map.ui_place import PlaceFit
    app = QApplication.instance() or QApplication([])
    w = QWidget()
    p, seen = PlaceFit(QFormLayout(w), (1.0, 300.0)), []
    assert app and p.bar.value() == p.deg.value() == -60 and p.value() == (1.0, 300.0)
    p.changed.connect(lambda: seen.append(p.turn))
    p.bar.setValue(-59)
    assert seen == [301.0] and p.deg.value() == -59 and "59° left" in p.way.text()
    p.deg.setValue(90)
    assert seen == [301.0, 90.0] and p.bar.value() == 90 and p.way.text().endswith("east")
    p.bar.setValue(-180)
    p.deg.setValue(180)
    assert p.turn == 180 and seen == [301.0, 90.0, 180.0]
    p.zero.click()
    assert p.value() == (1.0, 0.0) and p.bar.value() == 0


@pytest.mark.parametrize("n", (64, 65, 201))
def test_two_sources_of_terrain_join_without_a_step(n):
    x = np.linspace(0, 1, n)
    truth = (30 * x[None] + 20 * x[:, None]).astype(np.float32)             # how much one source lies above the other
    ok = np.ones((n, n), bool)
    ok[n // 2:, n // 3:] = False
    d = geo._spread(np.where(ok, truth, 0), ok)
    assert d.dtype == np.float32 and d.shape == ok.shape and (d[ok] == truth[ok]).all()
    slope = max(np.abs(np.diff(d, axis=i)).max() for i in (0, 1))
    assert slope < 8 * 30 / n and -1 < d.min() and d.max() < 51
    assert (geo._spread(truth, np.ones_like(ok)) == truth).all() and (geo._spread(truth, ~np.ones_like(ok)) == 0).all()
