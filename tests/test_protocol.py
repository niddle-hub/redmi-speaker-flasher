import struct
import threading

import pytest

from helpers import write_mvax
from redmi_flasher.errors import DeviceLost, FlashBootProtected, ProtocolError, Stopped
from redmi_flasher.i18n import set_lang
from redmi_flasher.mvax import Firmware
from redmi_flasher.protocol import Flasher, Timing, code_erase_ms, const_erase_ms, diagnose

REPORT = 256
BLOCK = 0x1000


@pytest.fixture(autouse=True)
def _en():
    set_lang("en")
    yield
    set_lang("en")


def plan_answer(flags=(0x55, 0x55, 0xFF, 0xFF)):
    r = bytearray(256)
    r[0:4] = b"cxxx"
    r[8:12] = bytes(flags)
    return bytes(r)


class FakeDevice:
    def __init__(self, plans=None, *, lose_after_packets=None, unconfirmed_first=0, upinfo_gone=True,
                 disappear_on_upinfo=True, app_never=False, drop_first_read=0, transient_send_failures=0):
        self.plans = plans or [plan_answer()]
        self.plan_i = -1
        self.sent = []
        self.pending = []
        self.bootloader_present = True
        self.app_present = False
        self.lose_after_packets = lose_after_packets
        self.unconfirmed_first = unconfirmed_first
        self.upinfo_gone = upinfo_gone
        self.disappear_on_upinfo = disappear_on_upinfo
        self.app_never = app_never
        self.drop_first_read = drop_first_read
        self.transient_send_failures = transient_send_failures
        self.packets_in_block = 0
        self.block_first = None
        self.blocks_seen = 0
        self.upinfo_sent = False

    # transport callbacks
    def set_report(self, data, timeout_ms=5000):
        if self.transient_send_failures > 0 and data[:4] == b"cxxx" and self.plan_i < 0:
            self.transient_send_failures -= 1
            return False, 31, 0, 0.1
        self.sent.append(bytes(data))
        if self.lose_after_packets is not None and len(self.sent) > self.lose_after_packets:
            self.bootloader_present = False
            return False, 1167, 0, 0.1
        if not self.bootloader_present:
            return False, 1167, 0, 0.1
        if data[:4] == b"cxxx":
            self.plan_i += 1
            ans = self.plans[min(self.plan_i, len(self.plans) - 1)]
            self.pending.append((ans, False, 121))
            return True, 0, 256, 0.1
        if data[:6] == b"upinfo":
            self.upinfo_sent = True
            if self.disappear_on_upinfo:
                self.bootloader_present = False
                if not self.app_never:
                    self.app_present = True
            if self.upinfo_gone:
                return False, 31, 0, 0.1
            return True, 0, 256, 0.1
        if self.packets_in_block == 0:
            self.block_first = bytearray(data)
        self.packets_in_block += 1
        if self.packets_in_block == 16:
            ans = bytearray(self.block_first)
            ans[8] = 0x55
            if self.blocks_seen < self.unconfirmed_first:
                ans[8] = 0xFF
            self.blocks_seen += 1
            self.pending.append((bytes(ans), False, 121))
            self.packets_in_block = 0
        return True, 0, 256, 0.1

    def get_report(self, timeout_ms=200):
        if self.drop_first_read > 0:
            self.drop_first_read -= 1
            return False, 994, 0, float(timeout_ms), b"\xEE" * REPORT, False
        if self.pending:
            data, ok, err = self.pending.pop(0)
            return ok, err, REPORT if ok else 0, 0.2, data, True
        return False, 994, 0, float(timeout_ms), b"\xEE" * REPORT, False

    # device discovery
    def find_bootloader(self):
        if not self.bootloader_present:
            return None
        return {"state": "bootloader", "vid": 0, "pid": 0x2244, "usb_id": "0000:2244", "driver": "HidUsb",
                "transport": "hid", "path": "fake", "instance": "USB\\VID_0000&PID_2244\\FAKE",
                "usb_path": None, "hid_path": "fake"}

    def find_app(self):
        if not self.app_present:
            return None
        return {"state": "app", "vid": 0x2717, "pid": 0x5086, "usb_id": "2717:5086",
                "instance": "USB\\VID_2717&PID_5086\\20190808", "serial": "20190808", "usb_path": None,
                "driver": "USB", "hid_vendor_path": None}

    def detect(self):
        b = self.find_bootloader()
        if b:
            return b
        a = self.find_app()
        if a:
            return a
        return {"state": "absent", "vid": None, "pid": None, "usb_id": None, "driver": None, "transport": None,
                "instance": None}


class FakeTransport:
    name = "fake"

    def __init__(self, dev):
        self.dev = dev
        self._channel = None

    def set_report(self, data, timeout_ms=5000):
        return self.dev.set_report(data, timeout_ms)

    def get_report(self, timeout_ms=200):
        res = self.dev.get_report(timeout_ms)
        if res[5]:
            self._channel = "ctl"
        return res

    def close(self):
        pass


class FakeFirmware:
    def __init__(self, path):
        self.fw = Firmware(path)

    def __getattr__(self, name):
        return getattr(self.fw, name)


def make_flasher(dev, fw, timing=None, stop=None, logs=None, debugs=None, progress=None):
    opens = []
    logs = logs if logs is not None else []
    debugs = debugs if debugs is not None else []
    progress = progress if progress is not None else []

    def open_transport():
        opens.append(1)
        return FakeTransport(dev)

    fl = Flasher(fw, open_transport, log=logs.append, debug=debugs.append, progress=lambda f, t: progress.append((f, t)),
                 stop=stop, timing=timing or Timing.fast(), device=dev)
    return fl, opens, logs, debugs, progress


def _fw(tmp_path, **kw):
    kw.setdefault("app_size", 0x2000)
    kw.setdefault("const_size", 0x1800)
    meta = write_mvax(tmp_path / "fw.mvax", **kw)
    return Firmware(tmp_path / "fw.mvax"), meta


# --------------------------------------------------------------------------- timing contract


def test_timing_constants_match_hardware_verified_values():
    o = Timing()
    assert o.resp_timeout_ms == 200
    assert o.resp_retry_timeout_ms == 500
    assert o.code_pause_ms == 3500
    assert o.final_pause_ms == 100
    assert o.erase_margin_ms == 0          # never add a safety margin after erase
    assert o.max_bad_blocks == 3
    assert o.send_retries == 8
    assert o.boot_wait_s == 30.0


def test_erase_wait_formulas():
    assert code_erase_ms(222) == 444
    assert code_erase_ms(499) == 998
    assert code_erase_ms(500) == 1500
    assert code_erase_ms(501) == 1503
    assert const_erase_ms(55) == 165
    assert const_erase_ms(499) == 1497
    assert const_erase_ms(500) == 4000
    assert const_erase_ms(501) == 4008


# --------------------------------------------------------------------------- happy path


def test_full_flash_sequence(tmp_path):
    fw, meta = _fw(tmp_path)
    dev = FakeDevice()
    fl, opens, logs, debugs, progress = make_flasher(dev, fw)
    res = fl.run()
    assert res.ok and res.started
    assert res.parts == ["Code", "Const"]
    assert res.blocks_written == 4
    assert res.unconfirmed == 0
    assert res.app and res.app["instance"] == "USB\\VID_2717&PID_5086\\20190808"
    assert len(opens) == 2  # initial open + reopen after Code

    sent = dev.sent
    assert sent[0] == fw.info_packet()
    assert sent[1][:8] == b"codedata" and sent[1][8:] == b"\x00" * 248

    img = meta["app"] + b"\x00" * (2 * BLOCK - len(meta["app"]))
    for i in range(16):
        assert sent[2 + i] == img[BLOCK + i * REPORT:BLOCK + (i + 1) * REPORT]
    for i in range(16):
        assert sent[18 + i] == img[i * REPORT:(i + 1) * REPORT]

    assert sent[34] == fw.info_packet()
    assert sent[35][:8] == b"constdat"
    assert struct.unpack_from("<II", sent[35], 8) == (len(meta["const"]), meta["const_addr"])
    cimg = meta["const"] + b"\x00" * (2 * BLOCK - len(meta["const"]))
    for i in range(16):
        assert sent[36 + i] == cimg[BLOCK + i * REPORT:BLOCK + (i + 1) * REPORT]
    for i in range(16):
        assert sent[52 + i] == cimg[i * REPORT:(i + 1) * REPORT]

    assert sent[68][:6] == b"upinfo" and sent[68][8:10] == b"ok"
    assert len(sent) == 69
    assert dev.upinfo_sent
    assert progress[-1][0] == 1.0
    text = "\n".join(logs)
    assert "Part Code is written and confirmed" in text
    assert "Part Const is written and confirmed" in text
    assert "DONE" in text
    # every USB packet is in the debug log
    assert any("SET_REPORT Code block 1 packet 0" in d for d in debugs)
    assert any("GET_REPORT Code block 1" in d for d in debugs)


def test_erase_and_pause_waits_use_exact_formula(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice()
    timing = Timing.fast()
    timing.code_pause_ms = 7
    fl, _, logs, _, _ = make_flasher(dev, fw, timing=timing)
    assert fl.run().ok
    text = "\n".join(logs)
    assert "Code erase: waiting 4 ms" in text          # 2 blocks * 2 ms
    assert "Const erase: waiting 6 ms" in text         # 2 blocks * 3 ms
    assert "waiting 7 ms" in text                      # pause after Code (overridden in this test)


def test_const_only_plan(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(plans=[plan_answer((0xFF, 0x55, 0xFF, 0xFF))])
    fl, opens, logs, _, _ = make_flasher(dev, fw)
    res = fl.run()
    assert res.ok and res.parts == ["Const"] and res.blocks_written == 2
    assert len(opens) == 1
    assert dev.sent[0] == fw.info_packet()
    assert dev.sent[1][:8] == b"constdat"
    assert dev.sent[-1][:6] == b"upinfo"
    assert len(dev.sent) == 1 + 1 + 32 + 1


def test_plan_answer_is_parsed_and_logged(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice()
    fl, _, logs, _, _ = make_flasher(dev, fw)
    fl.run()
    text = "\n".join(logs)
    assert "the bootloader asks to write: Code, Const" in text


# --------------------------------------------------------------------------- safety


def test_flashboot_flag_aborts_before_erasing_anything(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(plans=[plan_answer((0x55, 0x55, 0xFF, 0x55))])
    fl, opens, _, _, _ = make_flasher(dev, fw)
    with pytest.raises(FlashBootProtected) as ei:
        fl.run()
    assert ei.value.exit_code == 1
    assert "FlashBoot" in ei.value.message
    assert dev.sent == [fw.info_packet()]  # only the plan packet; nothing erased
    assert fl.done_blocks == 0
    assert len(opens) == 1


def test_flashboot_flag_on_second_plan_aborts_before_const(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(plans=[plan_answer((0x55, 0x55, 0xFF, 0xFF)), plan_answer((0x55, 0x55, 0xFF, 0x55))])
    fl, _, _, _, _ = make_flasher(dev, fw)
    with pytest.raises(FlashBootProtected):
        fl.run()
    assert b"".join(dev.sent).count(b"constdat") == 0
    assert fl.parts == ["Code"]


# --------------------------------------------------------------------------- failure handling


def test_unconfirmed_block_fails_after_area(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(unconfirmed_first=1)
    fl, _, logs, _, _ = make_flasher(dev, fw)
    with pytest.raises(ProtocolError) as ei:
        fl.run()
    assert "not confirmed" in ei.value.message
    assert fl.unconfirmed == 1
    assert fl.done_blocks == 2          # both Code blocks were attempted
    assert fl.parts == []
    assert any("did NOT confirm" in line for line in logs)


def test_three_consecutive_bad_blocks_stop_the_flash(tmp_path):
    fw, _ = _fw(tmp_path, app_size=0x4000)  # 4 Code blocks + 2 Const blocks
    dev = FakeDevice(unconfirmed_first=10)
    fl, _, _, _, _ = make_flasher(dev, fw)
    with pytest.raises(ProtocolError) as ei:
        fl.run()
    assert "3 blocks in a row" in ei.value.message
    assert fl.done_blocks == 3
    # info + codedata + 3*16 packets, then stop
    assert len(dev.sent) == 2 + 48


def test_device_lost_during_write(tmp_path):
    fw, _ = _fw(tmp_path, app_size=0x4000)
    dev = FakeDevice(lose_after_packets=20)
    fl, _, _, _, _ = make_flasher(dev, fw)
    with pytest.raises(DeviceLost) as ei:
        fl.run()
    assert ei.value.exit_code == 5


def test_upinfo_stall_is_normal_reboot(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(upinfo_gone=True, disappear_on_upinfo=True)
    fl, _, logs, _, _ = make_flasher(dev, fw)
    res = fl.run()
    assert res.ok and res.started
    assert any("rebooted right after completion" in line for line in logs)


def test_firmware_written_but_speaker_did_not_start(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(upinfo_gone=True, disappear_on_upinfo=False, app_never=True)
    fl, _, logs, _, _ = make_flasher(dev, fw)
    res = fl.run()
    assert not res.ok and not res.started
    assert res.blocks_written == 4
    assert any("still in bootloader mode" in line for line in logs)
    assert not any("did not appear" in line for line in logs)


def test_firmware_written_speaker_vanished_without_starting(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(upinfo_gone=True, disappear_on_upinfo=True, app_never=True)
    fl, _, logs, _, _ = make_flasher(dev, fw)
    res = fl.run()
    assert not res.ok and not res.started
    assert any("did not appear" in line for line in logs)
    assert not any("still in bootloader mode" in line for line in logs)


def test_response_timeout_is_retried_without_resending(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(drop_first_read=1)
    fl, _, logs, debugs, _ = make_flasher(dev, fw)
    res = fl.run()
    assert res.ok
    assert any("reading again" in line for line in logs)
    assert any("data=no" in d for d in debugs)


def test_transient_send_failure_is_retried(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(transient_send_failures=1)
    fl, _, logs, _, _ = make_flasher(dev, fw)
    res = fl.run()
    assert res.ok
    assert any("resend cxxx" in line for line in logs)


def test_stop_event_aborts_flash(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice()
    stop = threading.Event()
    stop.set()
    fl, _, _, _, _ = make_flasher(dev, fw, stop=stop)
    with pytest.raises(Stopped) as ei:
        fl.run()
    assert ei.value.exit_code == 1
    assert dev.sent == []  # stopped before sending the plan


# --------------------------------------------------------------------------- diagnostics


def test_diagnose_reads_plan_without_writing(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice()
    tr = FakeTransport(dev)
    logs, debugs = [], []
    res = diagnose(fw, lambda: tr, log=logs.append, debug=debugs.append, timing=Timing.fast())
    assert res["plan_ok"] is True
    assert res["transport"] == "fake"
    assert res["channel"] == "ctl"
    assert res["flags"] == "55 55 ff ff"
    assert res["need"] == ["Code", "Const"]
    assert res["would_write_flashboot"] is False
    assert dev.sent == [fw.info_packet()]  # only the harmless plan packet, no erase, no data
    assert any("Diagnostics finished" in line for line in logs)


def test_diagnose_flashboot_flag_is_reported_not_executed(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(plans=[plan_answer((0xFF, 0xFF, 0xFF, 0x55))])
    res = diagnose(fw, lambda: FakeTransport(dev), timing=Timing.fast())
    assert res["would_write_flashboot"] is True
    assert res["need"] == ["FlashBoot"]


def test_diagnose_no_answer_raises(tmp_path):
    fw, _ = _fw(tmp_path)
    dev = FakeDevice(drop_first_read=100)
    with pytest.raises(ProtocolError) as ei:
        diagnose(fw, lambda: FakeTransport(dev), timing=Timing.fast())
    assert ei.value.exit_code == 1
    assert len(dev.sent) == 2  # plan + one resend
