import json
import os

import pytest

from helpers import write_mvax
from redmi_flasher import __version__, cli, firmware_fetch as ff, rename as rename_mod, session, usb_enum
from redmi_flasher.errors import DeviceDidNotStart, DeviceNotFound, DriverProblem, FirmwareError
from redmi_flasher.i18n import set_lang
from redmi_flasher.mvax import Firmware
from redmi_flasher.protocol import FlashResult

ABSENT = {"state": "absent", "vid": None, "pid": None, "usb_id": None, "driver": None, "transport": None, "instance": None}
APP = {"state": "app", "vid": 0x2717, "pid": 0x5086, "usb_id": "2717:5086", "instance": "USB\\VID_2717&PID_5086\\20190808",
       "driver": "USB", "transport": None}
BOOT = {"state": "bootloader", "vid": 0, "pid": 0x2244, "usb_id": "0000:2244", "driver": "HidUsb", "transport": "hid",
        "instance": "USB\\VID_0000&PID_2244\\X", "path": "p"}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    set_lang("en")
    monkeypatch.setenv("REDMI_FLASHER_DATA_DIR", str(tmp_path / "data"))
    yield tmp_path
    set_lang("en")


@pytest.fixture
def fw_file(tmp_path):
    p = tmp_path / "fw.mvax"
    write_mvax(p, app_size=0x2000, const_size=0x1800, flashboot_len=0x12620, app_off=0x20000)
    return p


def _json_lines(text):
    out = []
    for line in text.strip().splitlines():
        out.append(json.loads(line))
    return out


def _log_file(result_obj):
    p = result_obj["log"]
    assert os.path.exists(p)
    return open(p, encoding="utf-8").read()


# --------------------------------------------------------------------------- detect


def test_detect_absent_json_is_flat_and_exit_0(monkeypatch, capsys):
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(ABSENT))
    rc = cli.main(["detect", "--json", "--lang", "en"])
    assert rc == 0
    cap = capsys.readouterr()
    lines = _json_lines(cap.out)
    assert len(lines) == 1  # detect prints exactly one flat JSON object, no event stream
    obj = lines[0]
    assert "event" not in obj
    assert obj["state"] == "absent" and obj["ok"] is True
    assert obj["tool"] == "redmi-flasher" and obj["version"] == __version__
    assert "Speaker is not connected" in cap.err  # log is echoed to stderr in JSON mode too
    assert "Speaker is not connected" in _log_file(obj)


def test_detect_accepts_json_after_subcommand(monkeypatch, capsys):
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    assert cli.main(["detect", "--json"]) == 0
    obj = _json_lines(capsys.readouterr().out)[0]
    assert obj["state"] == "app" and obj["usb_id"] == "2717:5086"


def test_detect_bootloader_in_russian(monkeypatch, capsys):
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(BOOT))
    assert cli.main(["--lang", "ru", "detect"]) == 0
    out = capsys.readouterr().out
    assert "режиме загрузчика" in out and "HidUsb" in out


def test_detect_winusb_log(monkeypatch, capsys):
    st = dict(BOOT, transport="winusb", driver="WinUSB")
    monkeypatch.setattr(usb_enum, "detect", lambda: st)
    assert cli.main(["--json", "detect", "--lang", "en"]) == 0
    cap = capsys.readouterr()
    lines = _json_lines(cap.out)
    assert len(lines) == 1 and lines[0]["transport"] == "winusb" and lines[0]["driver"] == "WinUSB"
    assert "transport: winusb" in cap.err  # the log line still goes to stderr and the log file
    assert "transport: winusb" in _log_file(lines[0])


# --------------------------------------------------------------------------- flash


def _mock_resolve(monkeypatch, path, kind="noremind", seen=None):
    def fake_resolve(kind=None, file=None, **kw):
        if seen is not None:
            seen.append({"kind": kind, "file": file})
        return (str(path), "file" if file else (kind or "noremind"))

    monkeypatch.setattr(ff, "resolve", fake_resolve)


def _mock_flash(monkeypatch, result, seen=None, progress=None, exc=None):
    def fake_flash(fw, **kw):
        if seen is not None:
            seen.append({"fw": fw, "allow_jump": kw["allow_jump"], "has_stop": kw["stop"] is not None,
                         "timing": kw["timing"]})
        if progress:
            for frac, text in progress:
                kw["progress"](frac, text)
        if exc:
            raise exc
        return result

    monkeypatch.setattr(session, "flash", fake_flash)


def test_flash_json_stream_and_exit_0(monkeypatch, capsys, fw_file):
    seen = []
    _mock_resolve(monkeypatch, fw_file, seen=seen)
    _mock_flash(monkeypatch, FlashResult(ok=True, started=True, parts=["Code", "Const"], blocks_written=4,
                                         seconds=12.5, unconfirmed=0),
                seen=seen, progress=[(0.25, "Code: block 1/2"), (1.0, "checking the speaker")])
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    rc = cli.main(["flash", "--firmware", "noremind", "--json", "--lang", "en"])
    assert rc == 0
    cap = capsys.readouterr()
    events = _json_lines(cap.out)
    kinds = [e["event"] for e in events]
    assert kinds[0] == "log" and kinds[-1] == "result"
    assert "progress" in kinds and kinds.count("result") == 1
    prog = [e for e in events if e["event"] == "progress"]
    assert prog[0] == {"event": "progress", "percent": 25.0, "text": "Code: block 1/2"}
    res = events[-1]
    assert res["command"] == "flash" and res["ok"] is True and res["started"] is True
    assert res["firmware"] == "noremind" and res["parts"] == ["Code", "Const"] and res["blocks_written"] == 4
    assert res["sha256"] == Firmware(fw_file).sha256 and res["path"] == os.path.abspath(str(fw_file))
    assert res["state"] == "app" and res["log"] and res["seconds"] == 12.5
    assert seen[0] == {"kind": "noremind", "file": None}
    assert seen[1]["fw"].path == str(fw_file) and seen[1]["allow_jump"] is True and seen[1]["has_stop"] is True
    log = _log_file(res)
    assert "Firmware: without startup voice" in log
    assert "SET_REPORT" not in cap.out  # packet-level debug output never goes to stdout


def test_flash_not_started_exit_6(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    _mock_flash(monkeypatch, FlashResult(ok=False, started=False, parts=["Code", "Const"], blocks_written=4, seconds=92.0))
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(BOOT))
    rc = cli.main(["flash", "--firmware", "noremind", "--json", "--lang", "en"])
    assert rc == 6
    events = _json_lines(capsys.readouterr().out)
    res = [e for e in events if e["event"] == "result"][0]
    assert res["ok"] is False and res["started"] is False and res["parts"] == ["Code", "Const"]
    err = events[-1]
    assert err["event"] == "error" and err["exit_code"] == 6 and err["error_type"] == "DeviceDidNotStart"
    assert "30 s" in err["message"]


def test_flash_no_jump_flag(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    seen = []
    _mock_flash(monkeypatch, FlashResult(ok=True, started=True), seen=seen)
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(BOOT))
    assert cli.main(["flash", "--file", str(fw_file), "--no-jump", "--json", "--lang", "en"]) == 0
    assert seen[0]["allow_jump"] is False
    res = _json_lines(capsys.readouterr().out)[-1]
    assert res["ok"] is True and res["firmware"] == "file"


def test_flash_default_language_is_russian_from_windows_or_env(monkeypatch, capsys, fw_file):
    monkeypatch.setenv("REDMI_FLASHER_LANG", "ru")
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(ABSENT))
    assert cli.main(["detect"]) == 0
    assert "не подключена" in capsys.readouterr().out


def test_flash_requires_firmware_or_file(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main(["flash"])
    assert ei.value.code == 2
    assert "--firmware" in capsys.readouterr().err


def test_flash_mutually_exclusive(capsys, fw_file):
    with pytest.raises(SystemExit) as ei:
        cli.main(["flash", "--firmware", "remind", "--file", str(fw_file)])
    assert ei.value.code == 2


def test_restore_voice_is_remind(monkeypatch, capsys, fw_file):
    seen = []
    _mock_resolve(monkeypatch, fw_file, seen=seen)
    _mock_flash(monkeypatch, FlashResult(ok=True, started=True, parts=["Code", "Const"], blocks_written=4))
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    rc = cli.main(["restore-voice", "--json", "--lang", "en"])
    assert rc == 0
    assert seen[0] == {"kind": "remind", "file": None}
    res = _json_lines(capsys.readouterr().out)[-1]
    assert res["command"] == "flash" and res["firmware"] == "remind" and res["ok"] is True


def test_restore_voice_accepts_no_jump(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    seen = []
    _mock_flash(monkeypatch, FlashResult(ok=True, started=True), seen=seen)
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    assert cli.main(["restore-voice", "--no-jump", "--json", "--lang", "en"]) == 0
    assert seen[0]["allow_jump"] is False
    capsys.readouterr()


# --------------------------------------------------------------------------- errors


def test_device_not_found_is_exit_2_json_error(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    _mock_flash(monkeypatch, None, exc=DeviceNotFound("Redmi PC Speaker not found."))
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(ABSENT))
    assert cli.main(["flash", "--firmware", "noremind", "--json", "--lang", "en"]) == 2
    cap = capsys.readouterr()
    events = _json_lines(cap.out)
    assert events[-1]["event"] == "error" and events[-1]["exit_code"] == 2
    assert events[-1]["error_type"] == "DeviceNotFound"
    assert "ERROR: Redmi PC Speaker not found." in cap.err
    assert not any(e["event"] == "result" for e in events)


def test_non_json_error_goes_to_stderr(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    _mock_flash(monkeypatch, None, exc=FirmwareError("Firmware error: bad"))
    assert cli.main(["flash", "--firmware", "noremind", "--lang", "en"]) == 4
    cap = capsys.readouterr()
    assert "ERROR: Firmware error: bad" in cap.err


def test_unexpected_exception_becomes_exit_1_and_traceback_in_log(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    _mock_flash(monkeypatch, None, exc=RuntimeError("boom"))
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    assert cli.main(["flash", "--firmware", "noremind", "--json", "--lang", "en"]) == 1
    cap = capsys.readouterr()
    events = _json_lines(cap.out)
    err = events[-1]
    assert err["exit_code"] == 1 and "RuntimeError: boom" in err["message"]
    assert "Traceback" not in cap.err  # no raw traceback on the console
    assert "Traceback" not in cap.out
    logs = [f for f in os.listdir(os.path.join(os.environ["REDMI_FLASHER_DATA_DIR"], "logs")) if f.startswith("flash_")]
    text = open(os.path.join(os.environ["REDMI_FLASHER_DATA_DIR"], "logs", logs[0]), encoding="utf-8").read()
    assert "Traceback" in text and "RuntimeError: boom" in text


def test_bad_local_firmware_file_exit_4(monkeypatch, capsys, tmp_path):
    bad = tmp_path / "bad.mvax"
    bad.write_bytes(b"not a firmware" * 40)
    # No mocks for resolve/Firmware: the real code path validates the file.
    assert cli.main(["fw-info", "--file", str(bad), "--json", "--lang", "en"]) == 4
    events = _json_lines(capsys.readouterr().out)
    assert events[-1]["exit_code"] == 4 and "not an .mvax" in events[-1]["message"]


# --------------------------------------------------------------------------- diag


def test_diag_in_app_mode_without_jump_exit_2(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(APP))
    called = []
    monkeypatch.setattr(session.bootjump, "jump_to_bootloader", lambda **kw: called.append(1))
    rc = cli.main(["diag", "--file", str(fw_file), "--json", "--lang", "en"])
    assert rc == 2
    assert called == []
    err = _json_lines(capsys.readouterr().out)[-1]
    assert err["exit_code"] == 2 and "diag --jump" in err["message"]


def test_diag_success(monkeypatch, capsys, fw_file):
    _mock_resolve(monkeypatch, fw_file)
    monkeypatch.setattr(usb_enum, "detect", lambda: dict(BOOT))
    seen = []

    def fake_diag(fw, *, jump, **kw):
        seen.append((fw.path, jump))
        return {"transport": "hid", "channel": "ctl", "plan_ok": True, "plan_answer": "63 78 78 78",
                "flags": "55 55 ff ff", "need": ["Code", "Const"], "would_write_flashboot": False}

    monkeypatch.setattr(session, "diagnose_device", fake_diag)
    rc = cli.main(["diag", "--jump", "--json", "--lang", "en"])
    assert rc == 0
    assert seen == [(str(fw_file), True)]
    res = _json_lines(capsys.readouterr().out)[-1]
    assert res["command"] == "diag" and res["ok"] is True and res["plan_ok"] is True
    assert res["need"] == ["Code", "Const"] and res["would_write_flashboot"] is False
    assert res["firmware"] == "noremind" and res["state"] == "bootloader"


# --------------------------------------------------------------------------- fw-info


def test_fw_info_local_file(monkeypatch, capsys, fw_file):
    rc = cli.main(["fw-info", "--file", str(fw_file), "--json", "--lang", "en"])
    assert rc == 0
    cap = capsys.readouterr()
    events = _json_lines(cap.out)
    res = events[-1]
    fw = Firmware(fw_file)
    assert res["event"] == "result" and res["command"] == "fw-info" and res["ok"] is True
    assert res["firmware"] == "file" and res["sha256"] == fw.sha256 and res["size"] == fw.size
    assert res["crc16"] == fw.file_crc and res["flashboot_len"] == 0x12620 and res["app_off"] == 0x20000
    assert res["app_bytes"] == len(fw.app) and res["const_bytes"] == len(fw.const)
    assert res["code_blocks"] == fw.blocks_code == 2 and res["const_blocks"] == fw.blocks_const == 2
    assert res["encrypted"] is True
    assert res["info_packet"] == fw.info_packet().hex()
    logs = [e["message"] for e in events if e["event"] == "log"]
    assert any("CRC16" in m for m in logs) and any("FlashBoot" in m for m in logs) and any("Const" in m for m in logs)


def test_fw_info_default_official_noremind(monkeypatch, capsys, fw_file):
    seen = []
    _mock_resolve(monkeypatch, fw_file, seen=seen)
    assert cli.main(["fw-info", "--json", "--lang", "en"]) == 0
    assert seen[0] == {"kind": "noremind", "file": None}
    assert _json_lines(capsys.readouterr().out)[-1]["firmware"] == "noremind"


# --------------------------------------------------------------------------- rename


def test_rename_cli(monkeypatch, capsys):
    calls = []

    def fake_rename(name, keyword=None, dry_run=False, log=None, debug=None):
        calls.append((name, keyword, dry_run))
        log("Found Windows audio endpoint: Render x = 'Redmi 电脑音箱'")
        return [{"side": "Render", "guid": "{g}", "old": "Redmi 电脑音箱", "new": name, "changed": True}]

    monkeypatch.setattr(rename_mod, "rename", fake_rename)
    rc = cli.main(["rename", "--name", "Desk Speaker", "--dry-run", "--json", "--lang", "en"])
    assert rc == 0
    assert calls == [("Desk Speaker", "Redmi", True)]
    events = _json_lines(capsys.readouterr().out)
    res = events[-1]
    assert res["command"] == "rename" and res["ok"] is True and res["dry_run"] is True
    assert res["name"] == "Desk Speaker" and res["endpoints"][0]["changed"] is True
    assert any(e["event"] == "log" and "audio endpoint" in e["message"] for e in events)


def test_rename_cli_errors(monkeypatch, capsys):
    def denied(*a, **k):
        raise DriverProblem("Windows denied access to the audio endpoint registry key (HKLM\\x).")

    monkeypatch.setattr(rename_mod, "rename", denied)
    assert cli.main(["rename", "--name", "X", "--json", "--lang", "en"]) == 3
    err = _json_lines(capsys.readouterr().out)[-1]
    assert err["exit_code"] == 3 and "denied access" in err["message"]

    def missing(*a, **k):
        raise DeviceNotFound("no Windows audio endpoint with 'Zzz' in its name was found.")

    monkeypatch.setattr(rename_mod, "rename", missing)
    assert cli.main(["rename", "--name", "X", "--keyword", "Zzz", "--json", "--lang", "en"]) == 2
    capsys.readouterr()

    monkeypatch.setattr(rename_mod, "rename", lambda *a, **k: pytest.fail("must not be called"))
    assert cli.main(["rename", "--name", "   ", "--json", "--lang", "en"]) == 1
    err = _json_lines(capsys.readouterr().out)[-1]
    assert "63" in err["message"]


def test_rename_requires_name(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main(["rename"])
    assert ei.value.code == 2


# --------------------------------------------------------------------------- misc


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main(["--version"])
    assert ei.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_package_main_and_gui_share_cli_contract():
    import redmi_flasher.__main__ as m
    assert m.main is cli.main


def test_no_command_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as ei:
        cli.main([])
    assert ei.value.code == 2


def test_force_utf8_stdio_reconfigures_text_streams():
    import sys

    calls = []

    class Stream:
        def reconfigure(self, **kw):
            calls.append(kw)

    class Legacy:
        pass  # no reconfigure attribute at all

    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout, sys.stderr = Stream(), Legacy()
        cli._force_utf8_stdio()  # the legacy stream must be skipped silently, not raise
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    assert calls == [{"encoding": "utf-8", "errors": "replace"}]
