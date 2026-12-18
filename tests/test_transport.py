import pytest

from redmi_flasher import transport_hid as th
from redmi_flasher.errors import DriverProblem, FlasherError
from redmi_flasher.i18n import set_lang

EE = b"\xEE" * 256


def _ctl_code(device_type, function, method, access=0):
    """CTL_CODE macro from winioctl.h."""
    return (device_type << 16) | (access << 14) | (function << 2) | method


def test_hid_ioctl_constants_match_hidclass_h():
    # hidclass.h: FILE_DEVICE_KEYBOARD 0x0B, METHOD_IN_DIRECT 1, METHOD_OUT_DIRECT 2,
    # HID_IN_CTL_CODE(101) = SET_OUTPUT_REPORT, HID_OUT_CTL_CODE(104) = GET_INPUT_REPORT.
    assert th.IOCTL_HID_SET_OUTPUT_REPORT == _ctl_code(0x0B, 101, 1) == 0x000B0195
    assert th.IOCTL_HID_GET_INPUT_REPORT == _ctl_code(0x0B, 104, 2) == 0x000B01A2
    assert th.REPORT_LEN == 256 and th.REPORT_LEN_WITH_ID == 257


def test_normalize_with_report_id_zero_prefix():
    payload = b"cxxx" + bytes(range(252))
    raw = b"\x00" + payload
    out, got = th.HidTransport._normalize(raw, 0, False)
    assert out == payload and got is True  # data differs from the EE fill even though ok=False, n=0


def test_normalize_without_report_id_prefix():
    payload = b"cxxx" + bytes(range(252))
    out, got = th.HidTransport._normalize(payload + b"\x00", 0, False)
    assert out == payload and got is True


def test_non_cxxx_payload_is_read_from_offset_one():
    payload = b"data" + bytes(range(252))
    raw = b"\x00" + payload
    out, _ = th.HidTransport._normalize(raw, 257, True)
    assert out == payload


def test_normalize_ee_fill_means_no_data():
    raw = b"\xEE" * 257
    out, got = th.HidTransport._normalize(raw, 0, False)
    assert out == EE and got is False
    # short read of EE fill (n < 256) is still no data
    _, got2 = th.HidTransport._normalize(raw, 8, False)
    assert got2 is False


def test_normalize_ok_or_full_length_counts_as_data():
    _, got_ok = th.HidTransport._normalize(b"\xEE" * 257, 0, True)
    assert got_ok is True
    _, got_n = th.HidTransport._normalize(b"\xEE" * 257, 256, False)
    assert got_n is True


def test_normalize_short_buffer_is_padded():
    out, _ = th.HidTransport._normalize(b"\x00cxxx", 4, True)
    assert len(out) == 256 and out[:4] == b"cxxx" and out[4:] == b"\x00" * 252


def test_set_report_rejects_wrong_length():
    t = th.HidTransport("dummy")
    with pytest.raises(ValueError):
        t.set_report(b"x" * 10)


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


def test_open_transport_requires_bootloader(monkeypatch):
    monkeypatch.setattr(th, "find_bootloader", lambda: None)
    with pytest.raises(FlasherError) as ei:
        th.open_transport()
    assert ei.value.exit_code == 1


def test_open_transport_refuses_foreign_driver(monkeypatch):
    monkeypatch.setattr(th, "find_bootloader", lambda: {"transport": "winusb", "driver": "WinUSB", "path": "x"})
    with pytest.raises(DriverProblem) as ei:
        th.open_transport()
    assert ei.value.exit_code == 3
    assert "WinUSB" in ei.value.message


def test_open_transport_opens_the_hid_device(monkeypatch):
    calls = {}

    def fake_open(self):
        calls["path"] = self.path
        return {"usage_page": 0xFF00, "usage": 0xAA55, "write_mode": "ioctl"}

    monkeypatch.setattr(th, "find_bootloader", lambda: {"transport": "hid", "driver": "HidUsb", "path": "hidpath"})
    monkeypatch.setattr(th.HidTransport, "open", fake_open)
    t, info = th.open_transport()
    assert calls["path"] == "hidpath" and info["usage_page"] == 0xFF00
    assert t.name == "hid"
