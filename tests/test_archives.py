"""Own objects of a map in the archives the game reads."""
import zipfile

from bf2map import archives, fields, level


def names(lv, z):
    with zipfile.ZipFile(lv.path / z) as f:
        assert f.testzip() is None
        return {n: f.read(n) for n in f.namelist()}


def test_fields_reach_the_archives(fading, crops, tmp_path):
    lv = level.load(fading)
    for z in fading.glob("*.zip"):
        z.unlink()
    (fading / level.state_file(fading, fields.STATE_FILE)).unlink(missing_ok=True)
    assert not archives.missing(lv) and archives.pack(lv, level.Backup(tmp_path / "bk", lv.path)) == []
    assert not list(fading.glob("*.zip"))                                   # nothing of ours: nothing is made
    F = []
    for i in range(2):
        F.append(fields.Field(f"field_{i}", next(iter(crops))))
        fields.paint(F[i], crops[F[i].crop], 100 * i, 0, 15, False, lv.half)
    with zipfile.ZipFile(fading / "objects_client.zip", "w") as z:           # an archive made by somebody else
        z.writestr("staticobjects/other/textures/a.dds", b"abc")
    bk = level.Backup(tmp_path / "bk", lv.path)
    fields.export(lv, F, crops, bk)
    assert archives.missing(lv)
    assert archives.pack(lv, bk) == [] and not archives.missing(lv)
    assert (bk.dir / "objects_client.zip").exists()
    c, s = names(lv, "objects_client.zip"), names(lv, "objects_server.zip")
    r = "staticobjects/fields/field_0/"
    assert c[r + "meshes/field_0.staticmesh"] == (fading / "objects" / r / "Meshes/field_0.staticmesh").read_bytes()
    assert b"Object" in s[r + "field_0.con"] and r + "field_0.tweak" in s
    assert c["staticobjects/other/textures/a.dds"] == b"abc" and not any(n.endswith((".con", ".tweak")) for n in c)
    t = (fading / "objects_client.zip").stat().st_mtime_ns
    archives.pack(lv, bk)
    assert (fading / "objects_client.zip").stat().st_mtime_ns == t           # no changes: not written again
    fields.export(lv, F[:1], crops, bk)
    archives.pack(lv, bk)
    c, s = names(lv, "objects_client.zip"), names(lv, "objects_server.zip")
    assert not any("field_1" in n for n in {**c, **s}) and r + "field_0.con" in s and "staticobjects/other/textures/a.dds" in c


def test_archive_in_use(fading, crops, tmp_path, monkeypatch):
    lv = level.load(fading)
    f = fields.Field("field_0", next(iter(crops)))
    fields.paint(f, crops[f.crop], 0, 0, 15, False, lv.half)
    bk = level.Backup(tmp_path / "bk", lv.path)
    fields.export(lv, [f], crops, bk)

    def busy(*_):
        raise PermissionError
    monkeypatch.setattr(archives.os, "replace", busy)
    notes = archives.pack(lv, bk)
    assert len(notes) == 2 and "Close the game" in notes[0]
    assert archives.missing(lv) and not list(fading.glob("*.tmp"))
