import pytest

from redmi_flasher import bootjump
from redmi_flasher.errors import DeviceNotFound, FlasherError, ProtocolError
from redmi_flasher.i18n import set_lang

BOOT = {"state": "bootloader", "transport": "hid", "driver": "HidUsb"}
APP = {"state": "app", "hid_vendor_path": r"\\?\hid#vid_2717&pid_5086&mi_04#x#{4d1e55b2-f16f-11cf-88cb-001111000030}"}
ACK = bytes([0xEE, 0x55, 0x01, 0x00, 0x03, 0x04, 0x00, 0x08, 0x00])


class FakeDev:
    def __init__(self, app=True, boot_after=1, boot=BOOT, vendor=APP["hid_vendor_path"]):
        self.app = APP if app else None
        if self.app and vendor is None:
            self.app = {"state": "app", "hid_vendor_path": None}
        self.boot_after = boot_after
        self.boot_val = boot
        self.calls = 0

    def find_app(self):
        return self.app

    def find_bootloader(self):
        self.calls += 1
        if self.boot_after is None or self.calls < self.boot_after:
            return None
        return self.boot_val


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


def test_build_jump_report_is_the_vendor_feature_report():
    assert bootjump.build_jump_report() == bytes.fromhex("00 AA 00 00 00 00 00 00 00")
    assert len(bootjump.build_jump_report()) == 9


def test_jump_happy_path(monkeypatch):
    dev = FakeDev(boot_after=3)
    sent = []
    monkeypatch.setattr(bootjump, "send_jump_report", lambda path: sent.append(path) or ACK)
    logs, debugs = [], []
    res = bootjump.jump_to_bootloader(log=logs.append, debug=debugs.append, timeout_s=2.0, device=dev)
    assert sent == [APP["hid_vendor_path"]]
    assert res["jumped"] is True and res["already"] is False
    assert res["transport"] == "hid" and res["driver"] == "HidUsb"
    assert res["seconds"] >= 0
    text = "\n".join(logs)
    assert "Sending the bootloader command" in text
    assert "Bootloader command acknowledged" in text
    assert "entered bootloader mode" in text
    assert any("jump feature reply" in d for d in debugs)


def test_jump_already_in_bootloader_does_not_send(monkeypatch):
    dev = FakeDev(app=False, boot_after=1)
    monkeypatch.setattr(bootjump, "send_jump_report", lambda path: pytest.fail("must not send"))
    logs = []
    res = bootjump.jump_to_bootloader(log=logs.append, device=dev)
    assert res == {"jumped": False, "already": True, "transport": "hid", "driver": "HidUsb", "seconds": 0.0}
    assert any("already in bootloader" in line for line in logs)


def test_jump_not_found():
    dev = FakeDev(app=False, boot_after=None)
    with pytest.raises(DeviceNotFound) as ei:
        bootjump.jump_to_bootloader(device=dev)
    assert ei.value.exit_code == 2


def test_jump_missing_vendor_interface():
    dev = FakeDev(vendor=None)
    with pytest.raises(FlasherError) as ei:
        bootjump.jump_to_bootloader(device=dev)
    assert "MI_04" in ei.value.message


def test_jump_rejected_ack(monkeypatch):
    dev = FakeDev()
    monkeypatch.setattr(bootjump, "send_jump_report", lambda path: bytes([0xEE, 0x00]) + b"\x00" * 7)
    with pytest.raises(ProtocolError) as ei:
        bootjump.jump_to_bootloader(device=dev, timeout_s=0.2)
    assert "feature response" in ei.value.message
    assert ei.value.exit_code == 1


def test_jump_rejected_short_ack(monkeypatch):
    dev = FakeDev()
    monkeypatch.setattr(bootjump, "send_jump_report", lambda path: b"\xee")
    with pytest.raises(ProtocolError):
        bootjump.jump_to_bootloader(device=dev, timeout_s=0.2)


def test_jump_timeout(monkeypatch):
    dev = FakeDev(boot_after=None)
    monkeypatch.setattr(bootjump, "send_jump_report", lambda path: ACK)
    with pytest.raises(ProtocolError) as ei:
        bootjump.jump_to_bootloader(device=dev, timeout_s=0.05)
    assert "within 0.1 s" in ei.value.message
    assert ei.value.exit_code == 1
