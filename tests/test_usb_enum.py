import pytest

from redmi_flasher import usb_enum as ue

APP_VID, APP_PID = 0x2717, 0x5086
BOOT_VID, BOOT_PID = 0x0000, 0x2244


def _usb(vid, pid, service, instance=r"USB\VID_2717&PID_5086\20190808", path=None):
    return {"path": path or r"\\?\usb#vid_%04x&pid_%04x#20190808#{a5dcbf10-6530-11d2-901f-00c04fb951ed}" % (vid, pid),
            "vid": vid, "pid": pid, "mi": None, "service": service, "instance": instance}


def _hid(vid, pid, mi, instance=r"USB\VID_2717&PID_5086&MI_04\7&abc&0&0004"):
    mi_part = f"&mi_{mi:02x}" if mi is not None else ""
    return {"path": rf"\\?\hid#vid_{vid:04x}&pid_{pid:04x}{mi_part}#7&abc&0&0004#{{4d1e55b2-f16f-11cf-88cb-001111000030}}",
            "vid": vid, "pid": pid, "mi": mi, "service": "HidUsb", "instance": instance}


def test_guid_structure():
    g = ue.guid("{4D1E55B2-F16F-11CF-88CB-001111000030}")
    assert g.Data1 == 0x4D1E55B2
    assert g.Data2 == 0xF16F
    assert g.Data3 == 0x11CF
    assert bytes(g.Data4) == bytes.fromhex("88CB001111000030")
    g2 = ue.guid("4d1e55b2-f16f-11cf-88cb-001111000030")
    assert bytes(g2.Data4) == bytes(g.Data4)


def test_serial():
    assert ue._serial(r"USB\VID_2717&PID_5086\20190808") == "20190808"
    assert ue._serial(r"USB\VID_0000&PID_2244\A&AB935FC&0&10") == "A&AB935FC&0&10"
    assert ue._serial("nope") is None
    assert ue._serial(None) is None


def test_find_usb_and_hid_filter_exactly(monkeypatch):
    usbs = [_usb(0x1234, 0x5678, "USB"), _usb(APP_VID, APP_PID, "USB")]
    hids = [_hid(APP_VID, APP_PID, 3), _hid(APP_VID, APP_PID, 4)]
    monkeypatch.setattr(ue, "enum_usb_interfaces", lambda: usbs)
    monkeypatch.setattr(ue, "enum_hid_interfaces", lambda: hids)
    assert ue.find_usb(APP_VID, APP_PID)["service"] == "USB"
    assert ue.find_usb(BOOT_VID, BOOT_PID) is None
    assert ue.find_hid(APP_VID, APP_PID, mi=4)["mi"] == 4
    assert ue.find_hid(APP_VID, APP_PID, mi=9) is None
    assert ue.find_hid(APP_VID, APP_PID)["mi"] == 3  # no mi filter: first match


def test_find_app_audio_mode(monkeypatch):
    usb = _usb(APP_VID, APP_PID, "USB")
    mi04 = _hid(APP_VID, APP_PID, 4)
    monkeypatch.setattr(ue, "find_usb", lambda v, p, items=None: usb if (v, p) == (APP_VID, APP_PID) else None)
    monkeypatch.setattr(ue, "find_hid", lambda v, p, mi=None, items=None: mi04 if (v, p, mi) == (APP_VID, APP_PID, 4) else None)
    st = ue.find_app()
    assert st["state"] == "app"
    assert st["usb_id"] == "2717:5086"
    assert st["serial"] == "20190808"
    assert st["hid_vendor_path"] == mi04["path"]
    assert st["driver"] == "USB"


def test_find_app_only_hid_interface(monkeypatch):
    mi04 = _hid(APP_VID, APP_PID, 4)
    monkeypatch.setattr(ue, "find_usb", lambda *a, **k: None)
    monkeypatch.setattr(ue, "find_hid", lambda *a, **k: mi04)
    st = ue.find_app()
    assert st["state"] == "app"
    assert st["hid_vendor_path"] == mi04["path"]
    assert st["serial"] is None and st["usb_path"] is None


def test_find_app_absent(monkeypatch):
    monkeypatch.setattr(ue, "find_usb", lambda *a, **k: None)
    monkeypatch.setattr(ue, "find_hid", lambda *a, **k: None)
    assert ue.find_app() is None


def _boot(monkeypatch, usb, hidp):
    monkeypatch.setattr(ue, "find_usb", lambda *a, **k: usb)
    monkeypatch.setattr(ue, "find_hid", lambda *a, **k: hidp)


def test_bootloader_default_hidusb(monkeypatch):
    usb = _usb(BOOT_VID, BOOT_PID, "HidUsb", instance=r"USB\VID_0000&PID_2244\A&AB935FC&0&10")
    hidp = _hid(BOOT_VID, BOOT_PID, None, instance=r"USB\VID_0000&PID_2244\A&AB935FC&0&10")
    _boot(monkeypatch, usb, hidp)
    st = ue.find_bootloader()
    assert st["state"] == "bootloader" and st["usb_id"] == "0000:2244"
    assert st["driver"] == "HidUsb" and st["transport"] == "hid"
    assert st["path"] == hidp["path"]
    assert st["hid_path"] == hidp["path"] and st["usb_path"] == usb["path"]


def test_bootloader_only_hid_interface(monkeypatch):
    hidp = _hid(BOOT_VID, BOOT_PID, None)
    _boot(monkeypatch, None, hidp)
    st = ue.find_bootloader()
    assert st["transport"] == "hid" and st["driver"] == "HidUsb" and st["path"] == hidp["path"]


def test_bootloader_winusb_zadig_bind(monkeypatch):
    usb = _usb(BOOT_VID, BOOT_PID, "WinUSB")
    _boot(monkeypatch, usb, None)
    st = ue.find_bootloader()
    assert st["driver"] == "WinUSB" and st["transport"] == "winusb" and st["path"] == usb["path"]


def test_bootloader_foreign_driver(monkeypatch):
    usb = _usb(BOOT_VID, BOOT_PID, "libusbK")
    _boot(monkeypatch, usb, None)
    st = ue.find_bootloader()
    assert st["driver"] == "libusbK" and st["transport"] is None and st["path"] == usb["path"]


def test_bootloader_no_service_treated_as_hidusb(monkeypatch):
    usb = _usb(BOOT_VID, BOOT_PID, "")
    hidp = _hid(BOOT_VID, BOOT_PID, None)
    _boot(monkeypatch, usb, hidp)
    st = ue.find_bootloader()
    assert st["transport"] == "hid" and st["driver"] == "HidUsb"


def test_bootloader_windows_never_touches_hid_without_matching_vid_pid(monkeypatch):
    # A HID device from someone else must never be picked up, even if find_usb returns None.
    calls = []

    def fake_hid(v, p, mi=None, items=None):
        calls.append((v, p, mi))
        return None

    monkeypatch.setattr(ue, "find_usb", lambda *a, **k: None)
    monkeypatch.setattr(ue, "find_hid", fake_hid)
    assert ue.find_bootloader() is None
    assert calls == [(BOOT_VID, BOOT_PID, None)]


def test_bootloader_absent(monkeypatch):
    _boot(monkeypatch, None, None)
    assert ue.find_bootloader() is None


def test_detect_prefers_bootloader_then_app_then_absent(monkeypatch):
    boot = {"state": "bootloader"}
    app = {"state": "app"}
    monkeypatch.setattr(ue, "find_bootloader", lambda: boot)
    monkeypatch.setattr(ue, "find_app", lambda: app)
    assert ue.detect() is boot
    monkeypatch.setattr(ue, "find_bootloader", lambda: None)
    assert ue.detect() is app
    monkeypatch.setattr(ue, "find_app", lambda: None)
    st = ue.detect()
    assert st == {"state": "absent", "vid": None, "pid": None, "usb_id": None, "driver": None, "transport": None,
                  "instance": None}


@pytest.mark.parametrize("v,p", [(0x2717, 0x5086), (0x0000, 0x2244)])
def test_regex_filter_values(v, p):
    assert ue._RE_VID_PID.search(r"\\?\hid#vid_%04x&pid_%04x#x" % (v, p)) is not None
