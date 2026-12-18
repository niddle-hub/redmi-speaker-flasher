import os
import struct

import pytest

from helpers import build_mvax, write_mvax
from redmi_flasher.errors import FirmwareError
from redmi_flasher.i18n import set_lang, t
from redmi_flasher.mvax import BLOCK, Firmware, blocks, crc16_xmodem


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


def _bitwise_crc(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def test_crc16_xmodem_check_value_and_matches_bitwise():
    assert crc16_xmodem(b"123456789") == 0x31C3
    data = bytes(range(256)) * 3 + b"Redmi"
    assert crc16_xmodem(data) == _bitwise_crc(data)


def test_blocks_rounds_up():
    assert blocks(0) == 0
    assert blocks(1) == 1
    assert blocks(BLOCK) == 1
    assert blocks(BLOCK + 1) == 2
    assert blocks(0xDD0C8) == 222
    assert blocks(0x37000) == 55


def test_parse_synthetic(tmp_path):
    meta = write_mvax(tmp_path / "synthetic.mvax")
    fw = Firmware(tmp_path / "synthetic.mvax")
    assert fw.size == len(meta["blob"])
    assert fw.file_crc == fw.calc_crc == meta["crc"]
    assert fw.flashboot_len == 0x1000
    assert fw.app_off == 0x10000
    assert fw.app == meta["app"]
    assert fw.const == meta["const"]
    assert fw.const_addr == 0x1C7000
    assert fw.enc is True
    assert fw.blocks_code == 2
    assert fw.blocks_const == 2
    assert sorted(fw.packages) == [1, 2, 3, 4]


def test_info_packet_layout(tmp_path):
    meta = write_mvax(tmp_path / "synthetic.mvax", app_size=0x2000, const_size=0x1800,
                      flashboot_len=0x12620, app_off=0x20000)
    fw = Firmware(tmp_path / "synthetic.mvax")
    assert fw.app_off == 0x20000
    p = fw.info_packet()
    assert len(p) == 256
    ref = bytearray(256)
    ref[0:4] = b"cxxx"
    struct.pack_into("<I", ref, 0x08, len(fw.app))
    struct.pack_into("<II", ref, 0x0C, len(fw.const), fw.const_addr)
    ref[0x14] = 0x55
    ref[0x18:0x1C] = fw.app[0xB8:0xBC]
    ref[0x1C] = 0x6E
    struct.pack_into("<I", ref, 0x20, fw.flashboot_len)
    ref[0x24:0x28] = fw.code[0xBC:0xC0]
    ref[0x30:0x34] = fw.code[0xCC:0xD0]
    ref[0x34] = 2
    ref[0x35] = 4
    ref[0x38], ref[0x39], ref[0x3A] = 3, 2, 0
    assert p == bytes(ref)
    assert p[:4] == b"cxxx"
    assert p[0x34] == 2 and p[0x35] == 4 and p[0x38:0x3B] == bytes((3, 2, 0))
    assert p[0x18:0x1C] == b"\x29\x87\xd8\xe3"
    assert p[0x1C] == 0x6E
    assert p[0x3B:] == b"\x00" * (256 - 0x3B)


def test_parse_unencrypted_and_no_const(tmp_path):
    meta = write_mvax(tmp_path / "plain.mvax", with_const=False, enc=False)
    fw = Firmware(tmp_path / "plain.mvax")
    assert fw.enc is False
    assert fw.const == b""
    assert fw.const_addr == 0
    assert fw.blocks_const == 0
    p = fw.info_packet()
    assert p[0x14] == 0xFF
    assert p[0x35] == 0
    assert p[0x0C:0x14] == b"\x00" * 8
    assert meta["app"] == fw.app


def test_flashboot_length_rounds_up_to_64k(tmp_path):
    meta = write_mvax(tmp_path / "bigfb.mvax", flashboot_len=0x12620, app_off=0x20000, app_size=0x1000)
    fw = Firmware(tmp_path / "bigfb.mvax")
    assert fw.flashboot_len == 0x12620
    assert fw.app_off == 0x20000
    assert fw.app == meta["app"]
    assert fw.blocks_code == 1


@pytest.mark.parametrize("kwargs", [
    dict(magic=b"MV\x00\x00"),
    dict(with_code=False),
    dict(corrupt_crc=True),
    dict(flashboot_len=0),              # flashboot header bytes zero -> c[0xE0..] == 0
    dict(code_flashboot_override=0xFFFFFF),
    dict(flashboot_len=0x10000, app=b""),  # no application after FlashBoot
    dict(flashboot_len=0x40000, app_off=0x10000, app=b"\x01" * 0x1000),  # FlashBoot longer than Code
])
def test_invalid_files_raise_exit_code_4(tmp_path, kwargs):
    path = tmp_path / "bad.mvax"
    blob, _ = build_mvax(**kwargs)
    path.write_bytes(blob)
    with pytest.raises(FirmwareError) as ei:
        Firmware(path)
    assert ei.value.exit_code == 4


def test_too_small_and_missing_file(tmp_path):
    small = tmp_path / "small.mvax"
    small.write_bytes(b"MV\xb1\x58" + b"\x00" * 20)
    with pytest.raises(FirmwareError) as ei:
        Firmware(small)
    assert ei.value.exit_code == 4
    with pytest.raises(FirmwareError) as ei:
        Firmware(tmp_path / "missing.mvax")
    assert ei.value.exit_code == 4


def test_truncated_package_raises_firmware_error(tmp_path):
    blob, _ = build_mvax()
    path = tmp_path / "trunc.mvax"
    path.write_bytes(blob[:-100])
    with pytest.raises(FirmwareError) as ei:
        Firmware(path)
    assert ei.value.exit_code == 4


def test_summary_lines(tmp_path):
    write_mvax(tmp_path / "s.mvax")
    fw = Firmware(tmp_path / "s.mvax")
    lines = fw.summary()
    assert len(lines) == 5
    assert "s.mvax" in lines[0]
    assert "CRC16" in lines[0]
    assert t("fw.yes") in lines[3]


def test_shipped_metadata_hashes_have_expected_shape():
    from redmi_flasher import firmware_fetch as ff
    assert ff.OFFICIAL_ZIP_URL.startswith("https://ics-resources.xiaomi.com/")
    assert len(ff.OFFICIAL_ZIP_SHA256) == 64
    assert set(ff.FIRMWARES) == {"noremind", "remind"}
    for info in ff.FIRMWARES.values():
        assert len(info["sha256"]) == 64
        assert info["size"] > 1_000_000
    assert os.path.basename(ff.FIRMWARES["noremind"]["entry"]).startswith("YM_BT983(N_REMIND)")
