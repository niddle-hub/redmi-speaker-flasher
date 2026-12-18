import hashlib
import json
import os
import zipfile

import pytest

from helpers import build_mvax
from redmi_flasher import firmware_fetch as ff
from redmi_flasher.errors import FirmwareError
from redmi_flasher.i18n import set_lang


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


def _sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def tiny(monkeypatch):
    """Replace the official firmware table with tiny synthetic ones matching tests/fixtures."""
    nore, meta = build_mvax(app_size=0x1800, const_size=0x1200, flashboot_len=0x12620, app_off=0x20000)
    rem, meta2 = build_mvax(app_size=0x1000, const_size=0x1000, flashboot_len=0x12620, app_off=0x20000, enc=False)
    table = {
        "noremind": {"sha256": _sha(nore), "crc16": meta["crc"], "size": len(nore),
                     "entry": "YM_BT983(N_REMIND)_E08_TEST.MVAX"},
        "remind": {"sha256": _sha(rem), "crc16": meta2["crc"], "size": len(rem),
                   "entry": "YM_BT983_E08_TEST.MVAX"},
    }
    monkeypatch.setattr(ff, "FIRMWARES", table)
    monkeypatch.setattr(ff, "OFFICIAL_ZIP_SHA256", "0" * 64)  # synthetic archive: SHA differs, extraction by member SHA
    return {"noremind": nore, "remind": rem, "meta": meta, "meta2": meta2}


def _make_zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)


def test_sha_helpers(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert ff.sha256_file(p) == ff.sha256_bytes(b"abc") == _sha(b"abc")
    assert ff._norm_sha(" AA BB ") == "aabb"


def test_metadata_shape_matches_official_release():
    assert ff.OFFICIAL_ZIP_URL == "https://ics-resources.xiaomi.com/ics-resources/others/668620d50fb9e85d4a50355f.zip"
    assert ff.OFFICIAL_ZIP_SHA256 == "5f75afd640a36aff10b04824e9241c896bd57cdb47e9b23a223c2fdde15775b6"
    n, r = ff.FIRMWARES["noremind"], ff.FIRMWARES["remind"]
    assert n["sha256"] == "06f8e6a1662f3c7c5940f1b2189067aa8ee8da6bc3668567d396e96afc7f9329"
    assert r["sha256"] == "cc553a19c02095950409de509b0806be24351052a827090eece6ad7a086de7d3"
    assert (n["crc16"], n["size"]) == (0x0141, 1263405)
    assert (r["crc16"], r["size"]) == (0x2A88, 1263341)
    assert n["entry"] == "YM_BT983(N_REMIND)_E08_20240628_V39_1048B2_0x7331.MVAX"
    assert r["entry"] == "YM_BT983_E08_20240621_V39_1048B2_0xD4E2.MVAX"


def test_cache_hit_skips_network(tmp_path, tiny, monkeypatch):
    cache = tmp_path / "fw"
    cache.mkdir()
    (cache / "noremind.mvax").write_bytes(tiny["noremind"])

    def boom(*a, **k):
        raise AssertionError("must not download on a cache hit")

    monkeypatch.setattr(ff, "_download", boom)
    logs = []
    path = ff.fetch("noremind", cache_dir=str(cache), log=logs.append)
    assert path == str(cache / "noremind.mvax")
    assert any("cached firmware" in line for line in logs)
    assert (cache / "noremind.mvax").read_bytes() == tiny["noremind"]


def test_corrupt_cache_is_replaced(tmp_path, tiny, monkeypatch):
    cache = tmp_path / "fw"
    cache.mkdir()
    (cache / "noremind.mvax").write_bytes(b"garbage")
    archive = cache / "official.zip"
    _make_zip(archive, {"readme.txt": b"hello", "other/YM_BT983_X.MVAX": tiny["remind"],
                        "sub/YM_BT983(N_REMIND)_X.MVAX": tiny["noremind"]})

    def fake_download(url, dst, log, timeout):
        assert url == ff.OFFICIAL_ZIP_URL
        with open(archive, "rb") as src, open(dst, "wb") as out:
            out.write(src.read())

    monkeypatch.setattr(ff, "_download", fake_download)
    logs, debugs = [], []
    path = ff.fetch("noremind", cache_dir=str(cache), log=logs.append, debug=debugs.append)
    assert path == str(cache / "noremind.mvax")
    assert (cache / "noremind.mvax").read_bytes() == tiny["noremind"]
    text = "\n".join(logs)
    assert "SHA-256" in text and "Extracted from the archive" in text
    assert any("has the wrong SHA-256" in d for d in debugs)
    assert any("is not noremind" in d for d in debugs)  # remind member skipped
    # the cached archive is reused next time (not downloaded again) once it is the expected archive
    monkeypatch.setattr(ff, "OFFICIAL_ZIP_SHA256", ff.sha256_file(archive))
    monkeypatch.setattr(ff, "_download", lambda *a, **k: pytest.fail("archive must be reused"))
    (cache / "noremind.mvax").unlink()
    assert ff.fetch("noremind", cache_dir=str(cache)) == str(cache / "noremind.mvax")


def test_exact_archive_sha_logs_verified(tmp_path, tiny, monkeypatch):
    cache = tmp_path / "fw"
    cache.mkdir()
    archive = cache / "official.zip"
    _make_zip(archive, {ff.FIRMWARES["remind"]["entry"]: tiny["remind"]})
    monkeypatch.setattr(ff, "OFFICIAL_ZIP_SHA256", ff.sha256_file(archive))
    logs = []
    path = ff.fetch("remind", cache_dir=str(cache), log=logs.append)
    assert path.endswith("remind.mvax")
    assert any("verified" in line for line in logs)
    assert not any("changed" in line for line in logs)


def test_fetch_unknown_kind(tmp_path):
    with pytest.raises(FirmwareError) as ei:
        ff.fetch("voice", cache_dir=str(tmp_path))
    assert ei.value.exit_code == 4


def test_missing_member_in_zip_raises_exit_4(tmp_path, tiny, monkeypatch):
    cache = tmp_path / "fw"
    cache.mkdir()
    archive = cache / "official.zip"
    _make_zip(archive, {"one.mvax": tiny["remind"]})

    def fake_download(url, dst, log, timeout):
        with open(archive, "rb") as src, open(dst, "wb") as out:
            out.write(src.read())

    monkeypatch.setattr(ff, "_download", fake_download)
    with pytest.raises(FirmwareError) as ei:
        ff.fetch("noremind", cache_dir=str(cache))
    assert ei.value.exit_code == 4
    assert not (cache / "noremind.mvax").exists()


def test_bad_zip_raises_exit_4(tmp_path, tiny, monkeypatch):
    cache = tmp_path / "fw"
    cache.mkdir()
    archive = cache / "official.zip"
    archive.write_bytes(b"this is not a zip archive")

    def fake_download(url, dst, log, timeout):
        with open(archive, "rb") as src, open(dst, "wb") as out:
            out.write(src.read())

    monkeypatch.setattr(ff, "_download", fake_download)
    with pytest.raises(FirmwareError) as ei:
        ff.fetch("noremind", cache_dir=str(cache))
    assert ei.value.exit_code == 4
    assert "bad zip" in ei.value.message


def test_download_network_error(tmp_path, monkeypatch):
    import urllib.error

    def fail(req, timeout):
        raise urllib.error.URLError("no network")

    monkeypatch.setattr(ff.urllib.request, "urlopen", fail)
    with pytest.raises(FirmwareError) as ei:
        ff.fetch("noremind", cache_dir=str(tmp_path / "fw"))
    assert ei.value.exit_code == 4
    assert "no network" in ei.value.message
    assert not list((tmp_path / "fw").glob("*.part"))


def test_resolve_file_and_kind(tmp_path, tiny):
    p = tmp_path / "my.mvax"
    p.write_bytes(tiny["noremind"])
    assert ff.resolve(file=str(p)) == (str(p), "file")
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "noremind.mvax").write_bytes(tiny["noremind"])  # cache hit: no network in this test
    path, kind = ff.resolve(kind="noremind", cache_dir=str(cache))
    assert kind == "noremind" and path == str(cache / "noremind.mvax")
    assert ff.resolve(kind=None, file=None, cache_dir=str(cache))[1] == "noremind"
    with pytest.raises(FirmwareError):
        ff.resolve(kind="bad", cache_dir=str(tmp_path / "cache"))
    assert ff.cached_path("remind", str(tmp_path)) == str(tmp_path / "remind.mvax")
    assert ff.cache_dir(str(tmp_path)) == str(tmp_path)


def test_verify_file_sha256(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"abc")
    assert ff.verify_file_sha256(p, "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD") == _sha(b"abc")
    with pytest.raises(FirmwareError) as ei:
        ff.verify_file_sha256(p, "0" * 64, name="f.bin")
    assert ei.value.exit_code == 4
    assert "f.bin" in ei.value.message


def test_download_progress_reports_percentages(tmp_path, monkeypatch):
    class Resp:
        headers = {"Content-Length": str(3 * ff._CHUNK)}

        def __init__(self):
            self.parts = [b"a" * ff._CHUNK, b"b" * ff._CHUNK, b"c" * ff._CHUNK]

        def read(self, n):
            return self.parts.pop(0) if self.parts else b""

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(ff.urllib.request, "urlopen", lambda req, timeout: Resp())
    logs = []
    dst = tmp_path / "a.bin"
    ff._download(ff.OFFICIAL_ZIP_URL, str(dst), logs.append, 5)
    assert dst.stat().st_size == 3 * ff._CHUNK
    assert any("Downloading" in line for line in logs)
    assert sum("downloaded" in line for line in logs) >= 2


# --------------------------------------------------------------------------- real archive (opt-in, local only)

ASSETS = os.environ.get("REDMI_TEST_FIRMWARE_DIR")


@pytest.mark.skipif(not ASSETS, reason="set REDMI_TEST_FIRMWARE_DIR to a folder with official.zip / *.mvax")
def test_real_official_archive_and_firmwares(tmp_path):
    from redmi_flasher.mvax import Firmware

    zip_path = os.path.join(ASSETS, "official.zip")
    assert ff.sha256_file(zip_path) == ff.OFFICIAL_ZIP_SHA256
    with zipfile.ZipFile(zip_path) as z:
        members = {os.path.basename(n): _sha(z.read(n)) for n in z.namelist() if n.lower().endswith(".mvax")}
    for kind, info in ff.FIRMWARES.items():
        assert info["entry"] in members, (kind, sorted(members))
        assert members[info["entry"]] == info["sha256"]
        path = ff.fetch(kind, cache_dir=str(tmp_path))
        fw = Firmware(path)
        assert fw.sha256 == info["sha256"] and fw.size == info["size"] and fw.file_crc == info["crc16"]
        assert fw.flashboot_len == 0x12620 and fw.app_off == 0x20000 and fw.enc is True
        assert (fw.blocks_code, fw.blocks_const, fw.const_addr) == (222, 55, 0x1C7000)
        p = fw.info_packet()
        assert p[:4] == b"cxxx" and len(p) == 256
        if kind == "noremind":
            assert p[:0x18].hex() == "6378787800000000c8d00d000070030000701c0055000000"
            assert p[0x38:0x3B] == bytes((3, 2, 0))
        assert len(fw.const) == 0x37000 and fw.app_off == 0x20000
        assert len(fw.app) in (0xDD0C8, 0xDD088)
