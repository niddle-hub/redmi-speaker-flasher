"""Put the speaker from audio mode (2717:5086) into the FlashBoot bootloader (0000:2244).

Reverse-engineered from pc_upgrade.exe (0x403f82 -> 0x405dd6 -> 0x4027e0):
the vendor tool opens the speaker's vendor-defined HID interface MI_04 (usage page 0xFF00, usage 0x55AA)
and sends a 9-byte HID **feature** report ``00 AA 00 00 00 00 00 00 00``. It then reads the feature report
back and expects byte 1 to be 0x55 ("chip reset OK"). The speaker re-enumerates as 0000:2244 within a few
seconds.

Verified on hardware (2026-12-19): SetFeature -> GetFeature = ``ee 55 01 00 03 04 00 08 00`` and the
bootloader appears after ~3.3 s.

Note: the bootloader does not wait forever. With no traffic it drops back to audio mode on its own, so the
flasher starts talking to it immediately after the jump (see docs/protocol.md).
"""

import ctypes as C
import ctypes.wintypes as W
import time

from . import usb_enum
from .errors import DeviceNotFound, FlasherError, ProtocolError
from .i18n import t

JUMP_FEATURE = bytes([0x00, 0xAA, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
JUMP_ACK_OFFSET = 1
JUMP_ACK_VALUE = 0x55
MI_VENDOR = 4
JUMP_TIMEOUT_S = 10.0

_k32 = C.WinDLL("kernel32", use_last_error=True)
_hid = C.WinDLL("hid", use_last_error=True)
_k32.CreateFileW.restype = C.c_void_p
_k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p]
_k32.CloseHandle.argtypes = [C.c_void_p]
_hid.HidD_SetFeature.argtypes = [C.c_void_p, C.c_void_p, C.c_ulong]
_hid.HidD_SetFeature.restype = C.c_bool
_hid.HidD_GetFeature.argtypes = [C.c_void_p, C.c_void_p, C.c_ulong]
_hid.HidD_GetFeature.restype = C.c_bool
INVALID_HANDLE = C.c_void_p(-1).value


def build_jump_report():
    """The exact feature report the vendor tool sends to MI_04."""
    return JUMP_FEATURE


def send_jump_report(path):
    """Send the jump feature report to the given HID interface path. Returns the raw 9-byte reply."""
    h = _k32.CreateFileW(path, 0, 3, None, 3, 0, None)
    if h in (None, INVALID_HANDLE):
        raise FlasherError(t("err.jump_open", detail=f"CreateFileW error {C.get_last_error()}"))
    try:
        buf = (C.c_ubyte * 9)(*JUMP_FEATURE)
        ok = bool(_hid.HidD_SetFeature(h, buf, 9))
        err = 0 if ok else C.get_last_error()
        if not ok:
            raise FlasherError(t("err.jump_open", detail=f"HidD_SetFeature error {err}"))
        resp = (C.c_ubyte * 9)(*([0xEE] * 9))
        _hid.HidD_GetFeature(h, resp, 9)
        return bytes(resp)
    finally:
        _k32.CloseHandle(h)


def jump_to_bootloader(log=None, debug=None, timeout_s=JUMP_TIMEOUT_S, device=usb_enum):
    """Restart the speaker into the bootloader. Returns a dict describing the bootloader.

    Keys: jumped (bool), already (bool), transport ("hid"|"winusb"|None), driver, seconds.
    """
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)

    app = device.find_app()
    if app is None:
        boot = device.find_bootloader()
        if boot is not None:
            log(t("log.jump_skip"))
            return {"jumped": False, "already": True, "transport": boot["transport"], "driver": boot["driver"], "seconds": 0.0}
        raise DeviceNotFound(t("err.device_not_found"))

    path = app.get("hid_vendor_path")
    if not path:
        raise FlasherError(t("err.jump_open", detail="vendor HID interface MI_04 not found"))

    log(t("log.jump_send"))
    resp = send_jump_report(path)
    debug(f"  jump feature reply: {resp.hex(' ')}")
    if len(resp) <= JUMP_ACK_OFFSET or resp[JUMP_ACK_OFFSET] != JUMP_ACK_VALUE:
        raise ProtocolError(t("err.jump_rejected", response=resp.hex(" ")))
    log(t("log.jump_ack", response=resp.hex(" ")))

    t0 = time.perf_counter()
    deadline = t0 + timeout_s
    while time.perf_counter() < deadline:
        boot = device.find_bootloader()
        if boot is not None:
            seconds = time.perf_counter() - t0
            log(t("log.jump_ok", seconds=seconds))
            return {"jumped": True, "already": False, "transport": boot["transport"], "driver": boot["driver"], "seconds": seconds}
        time.sleep(0.1)
    raise ProtocolError(t("err.jump_timeout", seconds=timeout_s))
