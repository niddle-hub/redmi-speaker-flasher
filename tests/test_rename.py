import json

import pytest

from redmi_flasher import rename as rn
from redmi_flasher.errors import DeviceNotFound, DriverProblem, FlasherError
from redmi_flasher.i18n import set_lang

HKLM = "HKLM"
RENDER_GUID = "{9fb00ffe-7d82-4416-9a22-d36299a2ee4b}"
CAPTURE_GUID = "{c5a09d01-f462-4c8f-aa1b-0a09b8791737}"
NAME = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"
DESC = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
R_KEY = rn.AUDIO_BASE + "\\Render\\" + RENDER_GUID + "\\Properties"
C_KEY = rn.AUDIO_BASE + "\\Capture\\" + CAPTURE_GUID + "\\Properties"


class FakeWinreg:
    """In-memory HKLM registry with just the calls rename.py makes."""

    HKEY_LOCAL_MACHINE = HKLM
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002
    KEY_QUERY_VALUE = 0x0001
    REG_SZ = 1

    def __init__(self):
        self.values = {R_KEY: {NAME: "Redmi 电脑音箱", DESC: "Speakers"}, C_KEY: {NAME: "Redmi 电脑音箱", DESC: "Microphone"}}
        self.denied = set()
        self.open_calls = []
        self.fail_enum = False

    def _children(self, path):
        prefix = path + "\\"
        kids = sorted({k[len(prefix):].split("\\")[0] for k in self.values if k.startswith(prefix)})
        return kids

    def OpenKey(self, hive, sub, reserved, access):
        self.open_calls.append((sub, access))
        if sub in self.denied and (access & self.KEY_SET_VALUE):
            raise PermissionError(5, "Access is denied")
        if sub in self.values or sub in (rn.AUDIO_BASE, rn.AUDIO_BASE + "\\Render", rn.AUDIO_BASE + "\\Capture"):
            return sub
        raise FileNotFoundError(2, "not found", sub)

    def EnumKey(self, root, i):
        if self.fail_enum:
            raise OSError(259)
        kids = self._children(root) if root in self.values else [k[len(root) + 1:].split("\\")[0] for k in self.values
                                                                  if k.startswith(root + "\\")]
        kids = sorted(set(kids))
        if i >= len(kids):
            raise OSError(259, "No more data")
        return kids[i]

    def QueryValueEx(self, key, value):
        try:
            val = self.values[key][value]
        except KeyError:
            raise FileNotFoundError(2, "not found")
        return val, self.REG_SZ

    def SetValueEx(self, key, value, reserved, typ, data):
        self.values[key][value] = data

    def CloseKey(self, key):
        pass


@pytest.fixture(autouse=True)
def _en(monkeypatch, tmp_path):
    set_lang("en")
    monkeypatch.setenv("REDMI_FLASHER_DATA_DIR", str(tmp_path / "data"))
    yield
    set_lang("en")


@pytest.fixture
def fake_reg(monkeypatch):
    reg = FakeWinreg()
    monkeypatch.setattr(rn, "winreg", reg)
    return reg


def test_validate_name():
    assert rn.validate_name("  My Speaker  ") == "My Speaker"
    assert rn.validate_name("Я" * 63) == "Я" * 63
    for bad in ("", "   ", None, "x" * 64):
        with pytest.raises(FlasherError) as ei:
            rn.validate_name(bad)
        assert ei.value.exit_code == 1
        assert "63" in ei.value.message


def test_list_endpoints_finds_both_sides(fake_reg):
    eps = rn.list_endpoints()
    assert [(e["side"], e["guid"], e["name"], e["description"]) for e in eps] == [
        ("Render", RENDER_GUID, "Redmi 电脑音箱", "Speakers"),
        ("Capture", CAPTURE_GUID, "Redmi 电脑音箱", "Microphone"),
    ]
    assert eps[0]["key"] == R_KEY


def test_list_endpoints_keyword_and_missing_audio_key(fake_reg):
    assert rn.list_endpoints(keyword="nomatch") == []
    fake_reg.values.pop(R_KEY)
    eps = rn.list_endpoints()
    assert [e["side"] for e in eps] == ["Capture"]
    fake_reg.values.clear()
    assert rn.list_endpoints() == []


def test_rename_changes_both_endpoints_with_minimal_access(fake_reg, tmp_path):
    logs = []
    res = rn.rename("Living Room Speaker", log=logs.append)
    assert len(res) == 2
    assert all(r["changed"] and r["old"] == "Redmi 电脑音箱" and r["new"] == "Living Room Speaker" for r in res)
    for key in (R_KEY, C_KEY):
        assert fake_reg.values[key][NAME] == "Living Room Speaker"
        assert fake_reg.values[key][DESC] in ("Speakers", "Microphone")  # nothing else is touched
    set_calls = [a for _, a in fake_reg.open_calls if _ == R_KEY and a & fake_reg.KEY_SET_VALUE]
    assert set_calls and all(a == (fake_reg.KEY_SET_VALUE | fake_reg.KEY_QUERY_VALUE) for a in set_calls)
    text = "\n".join(logs)
    assert "does not change the device name reported by the firmware" in text
    assert "Renamed Render" in text and "Renamed Capture" in text
    assert "applied after the speaker reconnects" in text
    state = json.loads((tmp_path / "data" / "renamed_endpoints.json").read_text(encoding="utf-8"))
    assert len(state) == 2


def test_rename_is_remembered_and_idempotent(fake_reg):
    rn.rename("Studio")
    res = rn.rename("Studio")
    assert [r["changed"] for r in res] == [False, False]
    # The new name no longer contains "Redmi", but renamed endpoints are remembered by guid.
    assert rn.list_endpoints(keyword="redmi", include_renamed=False) == []
    assert len(rn.list_endpoints(keyword="redmi")) == 2
    assert [e["name"] for e in rn.list_endpoints()] == ["Studio", "Studio"]


def test_rename_dry_run_does_not_write(fake_reg, tmp_path):
    logs = []
    res = rn.rename("New Name", dry_run=True, log=logs.append)
    assert all(r["changed"] for r in res)
    assert fake_reg.values[R_KEY][NAME] == "Redmi 电脑音箱"
    assert not (tmp_path / "data" / "renamed_endpoints.json").exists()
    assert any("Dry run" in line for line in logs)
    assert not any("reconnects" in line for line in logs)


def test_rename_no_target(fake_reg):
    with pytest.raises(DeviceNotFound) as ei:
        rn.rename("X", keyword="Nothing like this")
    assert ei.value.exit_code == 2


def test_rename_access_denied(fake_reg):
    fake_reg.denied.add(R_KEY)
    with pytest.raises(DriverProblem) as ei:
        rn.rename("X")
    assert ei.value.exit_code == 3
    assert "Windows denied access" in ei.value.message
    assert fake_reg.values[R_KEY][NAME] == "Redmi 电脑音箱"


def test_corrupt_state_file_is_ignored(fake_reg, tmp_path):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "data" / "renamed_endpoints.json").write_text("{not json", encoding="utf-8")
    assert rn._load_renamed() == set()
    res = rn.rename("X")
    assert len(res) == 2


def test_rename_on_non_windows_raises(monkeypatch):
    monkeypatch.setattr(rn, "winreg", None)
    with pytest.raises(FlasherError) as ei:
        rn.rename("X")
    assert ei.value.exit_code == 1
    with pytest.raises(FlasherError):
        rn.list_endpoints()
