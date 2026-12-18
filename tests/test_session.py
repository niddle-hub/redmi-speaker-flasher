import threading

import pytest

from helpers import write_mvax
from redmi_flasher import bootjump, session, usb_enum
from redmi_flasher.errors import DeviceNotFound, DriverProblem
from redmi_flasher.i18n import set_lang
from redmi_flasher.protocol import FlashResult

APP = {"state": "app", "instance": "USB\\VID_2717&PID_5086\\20190808"}
BOOT = {"state": "bootloader", "driver": "HidUsb", "transport": "hid", "path": "hidpath", "instance": "USB\\VID_0000&PID_2244\\X"}
BOOT_NODRV = {"state": "bootloader", "driver": "libusbK", "transport": None, "path": "usbpath", "instance": "USB\\VID_0000&PID_2244\\X"}
ABSENT = {"state": "absent"}


class Dev:
    def __init__(self, detect_seq, boot_seq=None):
        self.detect_seq = list(detect_seq)
        self.boot_seq = list(boot_seq) if boot_seq is not None else None
        self.detect_calls = 0

    def detect(self):
        self.detect_calls += 1
        return self.detect_seq.pop(0) if len(self.detect_seq) > 1 else self.detect_seq[0]

    def find_bootloader(self):
        if self.boot_seq is None:
            return None
        if len(self.boot_seq) > 1:
            return self.boot_seq.pop(0)
        return self.boot_seq[0]


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


# --------------------------------------------------------------------------- prepare_bootloader


def test_prepare_absent_raises_exit_2():
    with pytest.raises(DeviceNotFound) as ei:
        session.prepare_bootloader(device=Dev([ABSENT]), log=lambda m: None)
    assert ei.value.exit_code == 2


def test_prepare_app_without_jump_raises_exit_2():
    with pytest.raises(DeviceNotFound) as ei:
        session.prepare_bootloader(allow_jump=False, device=Dev([APP]))
    assert ei.value.exit_code == 2


def test_prepare_app_jumps(monkeypatch):
    dev = Dev([APP, BOOT])
    sent = []

    def fake_jump(**kw):
        sent.append(kw)
        return {"jumped": True, "transport": "hid"}

    monkeypatch.setattr(bootjump, "jump_to_bootloader", fake_jump)
    logs = []
    st = session.prepare_bootloader(device=dev, log=logs.append)
    assert st is BOOT
    assert len(sent) == 1 and sent[0]["device"] is dev
    assert any("returns to audio mode on its own" in line for line in logs)


def test_prepare_bootloader_already_ready():
    st = session.prepare_bootloader(device=Dev([BOOT]))
    assert st is BOOT


def test_prepare_bootloader_foreign_driver_raises_exit_3():
    with pytest.raises(DriverProblem) as ei:
        session.prepare_bootloader(device=Dev([BOOT_NODRV]))
    assert ei.value.exit_code == 3
    assert "libusbK" in ei.value.message


def test_prepare_bootloader_waits_for_hid_interface(monkeypatch):
    pending = dict(BOOT, transport=None, driver="HidUsb")
    dev = Dev([pending], boot_seq=[pending, BOOT])
    monkeypatch.setattr(session.time, "sleep", lambda s: None)
    st = session.prepare_bootloader(device=dev)
    assert st["transport"] == "hid"


def test_wait_bootloader_ready_returns_immediately_for_non_hidusb():
    pending = dict(BOOT, transport=None, driver="libusbK")
    dev = Dev([pending], boot_seq=[pending, BOOT])
    assert session.wait_bootloader_ready(dev, timeout_s=0.01) is pending


# --------------------------------------------------------------------------- transport selection


def test_open_transport_without_device_raises_exit_2(monkeypatch):
    monkeypatch.setattr(session, "wait_bootloader_ready", lambda device=None: None)
    with pytest.raises(DeviceNotFound) as ei:
        session.open_bootloader_transport(device=Dev([ABSENT]))
    assert ei.value.exit_code == 2


def test_open_transport_unknown_driver_raises_exit_3():
    with pytest.raises(DriverProblem) as ei:
        session.open_bootloader_transport(dev=BOOT_NODRV)
    assert ei.value.exit_code == 3


def test_open_transport_picks_hid_class(monkeypatch):
    import redmi_flasher.transport_hid as th

    opened = {}

    class FakeHid:
        name = "hid"

        def __init__(self, path, debug=None):
            opened["path"] = path

        def open(self):
            return {"usage_page": 0xFF00}

    monkeypatch.setattr(th, "HidTransport", FakeHid)
    logs, debugs = [], []
    tr = session.open_bootloader_transport(dev=BOOT, log=logs.append, debug=debugs.append)
    assert tr.name == "hid" and opened["path"] == "hidpath"
    assert any("driver HidUsb, transport hid" in line for line in logs)
    assert any("transport info" in d for d in debugs)


def test_open_transport_picks_winusb_class(monkeypatch):
    import redmi_flasher.transport_winusb as tw

    opened = {}

    class FakeWinUsb:
        name = "winusb"

        def __init__(self, path, debug=None):
            opened["path"] = path

        def open(self):
            return {"interface": 0}

    monkeypatch.setattr(tw, "WinUsbTransport", FakeWinUsb)
    dev = dict(BOOT, transport="winusb", driver="WinUSB", path="usbpath")
    tr = session.open_bootloader_transport(dev=dev)
    assert tr.name == "winusb" and opened["path"] == "usbpath"


# --------------------------------------------------------------------------- flash / diagnose wrappers


def test_session_flash_prepares_then_runs(monkeypatch):
    events = []
    fw = object()
    dev = Dev([BOOT])

    class FakeFlasher:
        def __init__(self, fw_arg, open_transport, **kw):
            events.append(("init", fw_arg, kw["device"]))
            assert callable(open_transport)

        def run(self):
            events.append(("run",))
            return FlashResult(ok=True, started=True)

    monkeypatch.setattr(session, "Flasher", FakeFlasher)
    monkeypatch.setattr(session, "prepare_bootloader", lambda **kw: events.append(("prepare", kw.get("device"))) or BOOT)
    res = session.flash(fw, allow_jump=False, device=dev)
    assert res.ok
    assert events == [("prepare", dev), ("init", fw, dev), ("run",)]


def test_session_flash_uses_firmware_path(tmp_path, monkeypatch):
    write_mvax(tmp_path / "fw.mvax")
    from redmi_flasher.mvax import Firmware

    seen = {}

    class FakeFlasher:
        def __init__(self, fw, open_transport, **kw):
            seen["fw"] = fw
            seen["stop"] = kw.get("stop")

        def run(self):
            return FlashResult(ok=True, started=True)

    monkeypatch.setattr(session, "Flasher", FakeFlasher)
    monkeypatch.setattr(session, "prepare_bootloader", lambda **kw: BOOT)
    fw = Firmware(tmp_path / "fw.mvax")
    stop = threading.Event()
    res = session.flash(fw, device=Dev([BOOT]), stop=stop)
    assert res.ok and seen["fw"] is fw and seen["stop"] is stop


def test_diagnose_in_app_mode_without_jump_is_refused():
    with pytest.raises(DeviceNotFound) as ei:
        session.diagnose_device(object(), jump=False, device=Dev([APP]))
    assert ei.value.exit_code == 2
    assert "diag --jump" in ei.value.message


def test_diagnose_in_app_mode_with_jump(monkeypatch):
    calls = []
    monkeypatch.setattr(session, "prepare_bootloader", lambda **kw: calls.append(("prepare", kw["allow_jump"])) or BOOT)
    monkeypatch.setattr(session, "_diagnose", lambda fw, opener, **kw: calls.append(("diagnose", fw)) or {"plan_ok": True})
    res = session.diagnose_device("FW", jump=True, device=Dev([APP]), log=lambda m: None, debug=lambda m: None)
    assert res == {"plan_ok": True}
    assert calls == [("prepare", True), ("diagnose", "FW")]


def test_diagnose_absent_raises_exit_2(monkeypatch):
    with pytest.raises(DeviceNotFound):
        session.diagnose_device("FW", jump=False, device=Dev([ABSENT]))


def test_diagnose_bootloader_runs_directly(monkeypatch):
    calls = []
    monkeypatch.setattr(session, "prepare_bootloader", lambda **kw: calls.append("prepare") or BOOT)
    monkeypatch.setattr(session, "_diagnose", lambda fw, opener, **kw: {"plan_ok": True})
    assert session.diagnose_device("FW", jump=False, device=Dev([BOOT]))["plan_ok"] is True
    assert calls == ["prepare"]
