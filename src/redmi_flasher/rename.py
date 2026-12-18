"""Rename the speaker in Windows (no admin rights needed).

The name Windows shows for the speaker is stored in the registry, per audio endpoint:

    HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\MMDevices\\Audio\\{Render|Capture}\\{guid}\\Properties
        {b3f8fa53-0004-438e-9003-51a46e139bfc},6   REG_SZ   "Redmi 电脑音箱"

``reg add`` and PowerShell's ``Set-ItemProperty`` open the key with more rights than needed and get
"access denied" even for administrators; opening it with exactly ``KEY_SET_VALUE | KEY_QUERY_VALUE`` works
as a normal user. Windows picks up the new name after the speaker is reconnected (unplug/plug the USB cable).

This only changes the display name in Windows. The firmware itself still reports "Redmi 电脑音箱" in its
USB descriptor (the vendor firmware is encrypted, so its strings cannot be edited).
"""

import json
import os
import sys

from . import paths
from .errors import DeviceNotFound, DriverProblem, FlasherError
from .i18n import t

if sys.platform == "win32":
    import winreg
else:  # pragma: no cover - the flasher is Windows-only, this keeps imports testable elsewhere
    winreg = None

AUDIO_BASE = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio"
SIDES = ("Render", "Capture")
NAME_VALUE = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"
DESC_VALUE = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
DEFAULT_KEYWORD = "Redmi"
MAX_NAME_LEN = 63

_STATE_NAME = "renamed_endpoints.json"


def _state_path():
    return os.path.join(paths.data_dir(), _STATE_NAME)


def _load_renamed():
    try:
        with open(_state_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return {x for x in data if isinstance(x, str)}
    except (OSError, ValueError):
        return set()


def _save_renamed(keys):
    try:
        os.makedirs(paths.data_dir(), exist_ok=True)
        tmp = _state_path() + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(keys), f, ensure_ascii=False, indent=1)
        os.replace(tmp, _state_path())
    except OSError:
        pass  # remembering the renamed endpoints is a convenience, never a reason to fail


def validate_name(name):
    name = (name or "").strip()
    if not name or len(name) > MAX_NAME_LEN:
        raise FlasherError(t("err.rename_name"))
    return name


def list_endpoints(keyword=DEFAULT_KEYWORD, include_renamed=True):
    """All Windows audio endpoints whose name contains ``keyword`` (plus endpoints renamed by this tool)."""
    if winreg is None:
        raise FlasherError(t("err.platform"))
    kw = (keyword or "").lower()
    remembered = _load_renamed() if include_renamed else set()
    out = []
    for side in SIDES:
        side_key = AUDIO_BASE + "\\" + side
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, side_key, 0, winreg.KEY_READ)
        except OSError:
            continue
        try:
            i = 0
            while True:
                try:
                    guid = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                sub = side_key + "\\" + guid + "\\Properties"
                try:
                    pk = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub, 0, winreg.KEY_READ)
                except OSError:
                    continue
                try:
                    try:
                        val, typ = winreg.QueryValueEx(pk, NAME_VALUE)
                    except OSError:
                        continue
                    if not isinstance(val, str):
                        continue
                    desc = ""
                    try:
                        dval, _ = winreg.QueryValueEx(pk, DESC_VALUE)
                        if isinstance(dval, str):
                            desc = dval
                    except OSError:
                        pass
                finally:
                    winreg.CloseKey(pk)
                if (kw and kw in val.lower()) or (side + "\\" + guid) in remembered:
                    out.append({"side": side, "guid": guid, "key": sub, "name": val, "description": desc})
        finally:
            winreg.CloseKey(root)
    return out


def rename(new_name, keyword=DEFAULT_KEYWORD, dry_run=False, log=None, debug=None):
    """Rename every matching audio endpoint. Returns a list of dicts: side, guid, old, new, changed."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    name = validate_name(new_name)
    if winreg is None:
        raise FlasherError(t("err.platform"))
    targets = list_endpoints(keyword)
    if not targets:
        raise DeviceNotFound(t("err.rename_no_target", keyword=keyword))
    log(t("log.rename_note"))
    remembered = _load_renamed()
    results = []
    for ep in targets:
        log(t("log.rename_found", side=ep["side"], guid=ep["guid"], name=ep["name"]))
        changed = ep["name"] != name
        if dry_run:
            log(t("log.rename_dry", side=ep["side"], guid=ep["guid"], old=ep["name"], new=name))
        elif changed:
            try:
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ep["key"], 0,
                                   winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE)
            except PermissionError:
                raise DriverProblem(t("err.rename_access", key="HKLM\\" + ep["key"]))
            except OSError as ex:
                debug(f"  OpenKey {ep['key']}: {ex}")
                raise DriverProblem(t("err.rename_access", key="HKLM\\" + ep["key"]))
            try:
                winreg.SetValueEx(k, NAME_VALUE, 0, winreg.REG_SZ, name)
            finally:
                winreg.CloseKey(k)
            log(t("log.rename_done", side=ep["side"], guid=ep["guid"], old=ep["name"], new=name))
            remembered.add(ep["side"] + "\\" + ep["guid"])
        results.append({"side": ep["side"], "guid": ep["guid"], "old": ep["name"], "new": name, "changed": changed})
    if not dry_run:
        _save_renamed(remembered)
        if any(r["changed"] for r in results):
            log(t("log.rename_replug"))
    return results
