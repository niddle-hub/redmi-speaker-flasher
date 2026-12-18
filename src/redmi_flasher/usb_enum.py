"""Windows device discovery through SetupAPI (ctypes only, no pywin32).

The speaker appears in two personalities:

* audio mode  2717:5086 - composite device: MI_00 audio, MI_03 HID consumer control,
  MI_04 vendor-defined HID (usage page 0xFF00, usage 0x55AA). The vendor interface is what receives the
  "jump to bootloader" feature report.
* bootloader  0000:2244 - single HID interface (usage page 0xFF00, usage 0xAA55, 257-byte input/output
  reports, 9-byte feature report). Windows binds HidUsb to it by default; if someone installed WinUSB
  (Zadig) we can still talk to it through WinUSB.
"""

import ctypes as C
import ctypes.wintypes as W
import re

BOOT_VID, BOOT_PID = 0x0000, 0x2244
APP_VID, APP_PID = 0x2717, 0x5086

GUID_DEVINTERFACE_USB_DEVICE = "{A5DCBF10-6530-11D2-901F-00C04FB951ED}"
GUID_DEVINTERFACE_HID = "{4D1E55B2-F16F-11CF-88CB-001111000030}"


class GUID(C.Structure):
    _fields_ = [("Data1", C.c_ulong), ("Data2", C.c_ushort), ("Data3", C.c_ushort), ("Data4", C.c_ubyte * 8)]


def guid(s):
    s = s.strip("{}")
    a, b, c, d, e = s.split("-")
    g = GUID(int(a, 16), int(b, 16), int(c, 16))
    tail = bytes.fromhex(d + e)
    for i in range(8):
        g.Data4[i] = tail[i]
    return g


GUID_USB_DEVICE = guid(GUID_DEVINTERFACE_USB_DEVICE)
GUID_HID = guid(GUID_DEVINTERFACE_HID)


class SP_DEVINFO_DATA(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("ClassGuid", GUID), ("DevInst", W.DWORD), ("Reserved", C.c_void_p)]


class SP_DEVICE_INTERFACE_DATA(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("InterfaceClassGuid", GUID), ("Flags", W.DWORD), ("Reserved", C.c_void_p)]


_sapi = C.WinDLL("setupapi", use_last_error=True)
_k32 = C.WinDLL("kernel32", use_last_error=True)

_sapi.SetupDiGetClassDevsW.restype = C.c_void_p
_sapi.SetupDiGetClassDevsW.argtypes = [C.POINTER(GUID), W.LPCWSTR, W.HWND, W.DWORD]
_sapi.SetupDiEnumDeviceInterfaces.argtypes = [C.c_void_p, C.POINTER(SP_DEVINFO_DATA), C.POINTER(GUID), W.DWORD, C.POINTER(SP_DEVICE_INTERFACE_DATA)]
_sapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [C.c_void_p, C.POINTER(SP_DEVICE_INTERFACE_DATA), C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.POINTER(SP_DEVINFO_DATA)]
_sapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [C.c_void_p, C.POINTER(SP_DEVINFO_DATA), W.DWORD, C.POINTER(W.DWORD), C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
_sapi.SetupDiGetDeviceInstanceIdW.argtypes = [C.c_void_p, C.POINTER(SP_DEVINFO_DATA), W.LPWSTR, W.DWORD, C.POINTER(W.DWORD)]
_sapi.SetupDiDestroyDeviceInfoList.argtypes = [C.c_void_p]
_k32.CreateFileW.restype = C.c_void_p
_k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p]
_k32.CloseHandle.argtypes = [C.c_void_p]

INVALID_HANDLE = C.c_void_p(-1).value
SPDRP_SERVICE = 0x04
DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10

_RE_VID_PID = re.compile(r"vid_([0-9a-f]{4})&pid_([0-9a-f]{4})", re.I)
_RE_MI = re.compile(r"&mi_([0-9a-f]{2})#", re.I)


def enumerate_interfaces(guid_obj, flags=DIGCF_PRESENT | DIGCF_DEVICEINTERFACE):
    """All present device interfaces of one class: dicts with path, vid, pid, mi, service, instance."""
    out = []
    h = _sapi.SetupDiGetClassDevsW(C.byref(guid_obj), None, None, flags)
    if h in (None, INVALID_HANDLE):
        return out
    try:
        i = 0
        while True:
            ifd = SP_DEVICE_INTERFACE_DATA()
            ifd.cbSize = C.sizeof(ifd)
            if not _sapi.SetupDiEnumDeviceInterfaces(h, None, C.byref(guid_obj), i, C.byref(ifd)):
                break
            i += 1
            need = W.DWORD()
            _sapi.SetupDiGetDeviceInterfaceDetailW(h, C.byref(ifd), None, 0, C.byref(need), None)
            if not need.value:
                continue
            buf = C.create_string_buffer(need.value)
            # sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W): 8 on 64-bit, 6 on 32-bit (DWORD + WCHAR + padding)
            C.cast(buf, C.POINTER(W.DWORD))[0] = 8 if C.sizeof(C.c_void_p) == 8 else 6
            dev = SP_DEVINFO_DATA()
            dev.cbSize = C.sizeof(dev)
            if not _sapi.SetupDiGetDeviceInterfaceDetailW(h, C.byref(ifd), buf, need.value, None, C.byref(dev)):
                continue
            path = C.wstring_at(C.addressof(buf) + 4)
            m = _RE_VID_PID.search(path)
            if not m:
                continue
            sbuf = C.create_unicode_buffer(256)
            svc = ""
            if _sapi.SetupDiGetDeviceRegistryPropertyW(h, C.byref(dev), SPDRP_SERVICE, None, sbuf, C.sizeof(sbuf), None):
                svc = sbuf.value
            ibuf = C.create_unicode_buffer(512)
            _sapi.SetupDiGetDeviceInstanceIdW(h, C.byref(dev), ibuf, 512, None)
            mi = _RE_MI.search(path)
            out.append({
                "path": path,
                "vid": int(m.group(1), 16),
                "pid": int(m.group(2), 16),
                "mi": int(mi.group(1), 16) if mi else None,
                "service": svc,
                "instance": ibuf.value,
            })
    finally:
        _sapi.SetupDiDestroyDeviceInfoList(h)
    return out


def enum_usb_interfaces():
    return enumerate_interfaces(GUID_USB_DEVICE)


def enum_hid_interfaces():
    return enumerate_interfaces(GUID_HID)


def find_usb(vid, pid, items=None):
    for d in (enum_usb_interfaces() if items is None else items):
        if d["vid"] == vid and d["pid"] == pid:
            return d
    return None


def find_hid(vid, pid, mi=None, items=None):
    for d in (enum_hid_interfaces() if items is None else items):
        if d["vid"] == vid and d["pid"] == pid and (mi is None or d["mi"] == mi):
            return d
    return None


def _serial(instance):
    if not instance:
        return None
    parts = instance.split("\\")
    return parts[-1] if len(parts) >= 3 else None


def find_app():
    """Audio mode (2717:5086). Returns None if the speaker is not in audio mode."""
    usb = find_usb(APP_VID, APP_PID)
    mi04 = find_hid(APP_VID, APP_PID, mi=4)
    if not usb and not mi04:
        return None
    return {
        "state": "app",
        "vid": APP_VID,
        "pid": APP_PID,
        "usb_id": f"{APP_VID:04x}:{APP_PID:04x}",
        "instance": usb["instance"] if usb else mi04["instance"],
        "serial": _serial(usb["instance"]) if usb else None,
        "usb_path": usb["path"] if usb else None,
        "driver": usb["service"] if usb else None,
        "hid_vendor_path": mi04["path"] if mi04 else None,
    }


def find_bootloader():
    """Bootloader mode (0000:2244). Returns None if it is not present.

    The ``transport`` field is "hid" (default HidUsb bind), "winusb" (Zadig/WinUSB bind) or None when the
    device is bound to some other driver we cannot use.
    """
    usb = find_usb(BOOT_VID, BOOT_PID)
    hidp = find_hid(BOOT_VID, BOOT_PID)
    if not usb and not hidp:
        return None
    svc = (usb["service"] if usb else "HidUsb") or ""
    low = svc.lower()
    if hidp is not None and (low in ("hidusb", "") or not usb):
        driver, transport, path = "HidUsb", "hid", hidp["path"]
    elif low == "winusb" and usb is not None:
        driver, transport, path = "WinUSB", "winusb", usb["path"]
    else:
        driver, transport, path = svc or "unknown", None, usb["path"] if usb else None
    return {
        "state": "bootloader",
        "vid": BOOT_VID,
        "pid": BOOT_PID,
        "usb_id": f"{BOOT_VID:04x}:{BOOT_PID:04x}",
        "driver": driver,
        "transport": transport,
        "path": path,
        "instance": usb["instance"] if usb else hidp["instance"],
        "usb_path": usb["path"] if usb else None,
        "hid_path": hidp["path"] if hidp else None,
    }


def detect():
    """One-call device state. state is "app", "bootloader" or "absent"."""
    boot = find_bootloader()
    if boot:
        return boot
    app = find_app()
    if app:
        return app
    return {"state": "absent", "vid": None, "pid": None, "usb_id": None, "driver": None, "transport": None,
            "instance": None}
