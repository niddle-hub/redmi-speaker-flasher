"""Bootloader transport over the stock Windows HID driver (HidUsb) - no Zadig, no admin rights.

This is the transport that makes "download and click" possible: a clean Windows install binds HidUsb to
the bootloader's HID interface (0000:2244, usage page 0xFF00, usage 0xAA55), so there is nothing to install.

Reports
-------
* output report, 257 bytes = report id 0 + 256 payload bytes
  -> DeviceIoControl(IOCTL_HID_SET_OUTPUT_REPORT) on an overlapped handle (the same request the vendor
     tool makes with HidD_SetOutputReport)
* input report, 257 bytes = report id 0 + 256 payload bytes
  -> DeviceIoControl(IOCTL_HID_GET_INPUT_REPORT), falling back to ReadFile (interrupt IN) if the control
     request never carries data.

Both bootloader bugs are handled here as well:

* Bug #1 (GET_REPORT never finishes the status stage): every read is overlapped and cancelled after
  ``timeout_ms``; the answer bytes are already in the buffer, so we take whatever differs from the 0xEE
  fill pattern, even when the call reports a timeout.
* Bug #2 (watchdog after erase): reads take at most ``timeout_ms`` (200 ms), so the gap between the erase
  command and the last block never grows beyond the allowed ~0.5 s.

The transport remembers which read channel worked last (control GET_REPORT vs. interrupt IN) and tries it
first next time, so a whole flash costs at most one short probe on the unused channel.
"""

import ctypes as C
import ctypes.wintypes as W
import time

from .errors import DriverProblem, FlasherError
from .usb_enum import find_bootloader
from .winerr import errtext

REPORT_LEN = 256
REPORT_LEN_WITH_ID = 257
# hidclass.h: HID_OUT_CTL_CODE(104) and HID_IN_CTL_CODE(101), FILE_DEVICE_KEYBOARD = 0x0B
IOCTL_HID_GET_INPUT_REPORT = 0x000B01A2
IOCTL_HID_SET_OUTPUT_REPORT = 0x000B0195

_k32 = C.WinDLL("kernel32", use_last_error=True)
_hid = C.WinDLL("hid", use_last_error=True)


class HIDP_CAPS(C.Structure):
    _fields_ = [
        ("Usage", C.c_ushort), ("UsagePage", C.c_ushort),
        ("InputReportByteLength", C.c_ushort), ("OutputReportByteLength", C.c_ushort),
        ("FeatureReportByteLength", C.c_ushort), ("Reserved", C.c_ushort * 17),
        ("NumberLinkCollectionNodes", C.c_ushort), ("NumberInputButtonCaps", C.c_ushort),
        ("NumberInputValueCaps", C.c_ushort), ("NumberInputDataIndices", C.c_ushort),
        ("NumberOutputButtonCaps", C.c_ushort), ("NumberOutputValueCaps", C.c_ushort),
        ("NumberOutputDataIndices", C.c_ushort), ("NumberFeatureButtonCaps", C.c_ushort),
        ("NumberFeatureValueCaps", C.c_ushort), ("NumberFeatureDataIndices", C.c_ushort),
    ]


class HIDD_ATTRIBUTES(C.Structure):
    _fields_ = [("Size", C.c_ulong), ("VendorID", C.c_ushort), ("ProductID", C.c_ushort), ("VersionNumber", C.c_ushort)]


class OVERLAPPED(C.Structure):
    _fields_ = [("Internal", C.c_void_p), ("InternalHigh", C.c_void_p), ("Offset", W.DWORD),
                ("OffsetHigh", W.DWORD), ("hEvent", C.c_void_p)]


_k32.CreateFileW.restype = C.c_void_p
_k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p]
_k32.CloseHandle.argtypes = [C.c_void_p]
_k32.CreateEventW.restype = C.c_void_p
_k32.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
_k32.WaitForSingleObject.argtypes = [C.c_void_p, W.DWORD]
_k32.WaitForSingleObject.restype = W.DWORD
_k32.CancelIoEx.argtypes = [C.c_void_p, C.POINTER(OVERLAPPED)]
_k32.GetOverlappedResult.argtypes = [C.c_void_p, C.POINTER(OVERLAPPED), C.POINTER(W.DWORD), W.BOOL]
_k32.WriteFile.argtypes = [C.c_void_p, C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.POINTER(OVERLAPPED)]
_k32.ReadFile.argtypes = [C.c_void_p, C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.POINTER(OVERLAPPED)]
_k32.DeviceIoControl.argtypes = [C.c_void_p, W.DWORD, C.c_void_p, W.DWORD, C.c_void_p, W.DWORD,
                                 C.POINTER(W.DWORD), C.POINTER(OVERLAPPED)]
_hid.HidD_GetPreparsedData.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
_hid.HidD_FreePreparsedData.argtypes = [C.c_void_p]
_hid.HidP_GetCaps.argtypes = [C.c_void_p, C.POINTER(HIDP_CAPS)]
_hid.HidD_GetAttributes.argtypes = [C.c_void_p, C.POINTER(HIDD_ATTRIBUTES)]

INVALID_HANDLE = C.c_void_p(-1).value
ERROR_IO_PENDING = 997
ERROR_OPERATION_ABORTED = 995
WAIT_OBJECT_0 = 0
FILE_FLAG_OVERLAPPED = 0x40000000
GENERIC_READ_WRITE = 0xC0000000
EE_PAYLOAD = b"\xEE" * REPORT_LEN


class HidTransport:
    name = "hid"

    def __init__(self, path, debug=None):
        self.path = path
        self.debug = debug or (lambda msg: None)
        self.h = None
        self.in_len = REPORT_LEN_WITH_ID
        self.out_len = REPORT_LEN_WITH_ID
        self.feat_len = 0
        self._channel = None      # "ctl" | "int"
        self._caps = None

    # -- lifecycle ---------------------------------------------------------------------

    def open(self):
        h = _k32.CreateFileW(self.path, GENERIC_READ_WRITE, 3, None, 3, FILE_FLAG_OVERLAPPED, None)
        if h in (None, INVALID_HANDLE):
            raise FlasherError(f"CreateFileW({self.path}): {errtext(C.get_last_error())}")
        self.h = h
        self._caps = self._query_caps()
        if self._caps:
            self.in_len = self._caps["InputReportByteLength"] or REPORT_LEN_WITH_ID
            self.out_len = self._caps["OutputReportByteLength"] or REPORT_LEN_WITH_ID
            self.feat_len = self._caps["FeatureReportByteLength"]
        return dict(self._caps or {}, write_mode="ioctl", channel=self._channel)

    def close(self):
        if self.h:
            _k32.CloseHandle(self.h)
            self.h = None

    def _query_caps(self):
        pp = C.c_void_p()
        if not _hid.HidD_GetPreparsedData(self.h, C.byref(pp)):
            return None
        try:
            c = HIDP_CAPS()
            if not _hid.HidP_GetCaps(pp, C.byref(c)):
                return None
            at = HIDD_ATTRIBUTES()
            at.Size = C.sizeof(at)
            vid = pid = None
            if _hid.HidD_GetAttributes(self.h, C.byref(at)):
                vid, pid = at.VendorID, at.ProductID
            return {
                "usage_page": c.UsagePage, "usage": c.Usage,
                "InputReportByteLength": c.InputReportByteLength,
                "OutputReportByteLength": c.OutputReportByteLength,
                "FeatureReportByteLength": c.FeatureReportByteLength,
                "vid": vid, "pid": pid,
            }
        finally:
            _hid.HidD_FreePreparsedData(pp)

    # -- overlapped primitive ----------------------------------------------------------

    def _run_overlapped(self, start, timeout_ms):
        """Run an overlapped Win32 call. Returns (ok, err, n, ms).

        ``start(&n, &ov)`` performs the call. On timeout the I/O is cancelled, but ``n`` and the caller's
        buffer keep whatever the driver already transferred.
        """
        ev = _k32.CreateEventW(None, True, False, None)
        ov = OVERLAPPED()
        ov.hEvent = ev
        n = W.DWORD(0)
        t0 = time.perf_counter()
        ok = start(C.byref(n), C.byref(ov))
        if ok:
            ms = (time.perf_counter() - t0) * 1000
            _k32.CloseHandle(ev)
            return True, 0, n.value, ms
        e = C.get_last_error()
        if e != ERROR_IO_PENDING:
            ms = (time.perf_counter() - t0) * 1000
            _k32.CloseHandle(ev)
            return False, e, n.value, ms
        w = _k32.WaitForSingleObject(ev, timeout_ms)
        if w == WAIT_OBJECT_0:
            r = _k32.GetOverlappedResult(self.h, C.byref(ov), C.byref(n), False)
            e = 0 if r else C.get_last_error()
            ms = (time.perf_counter() - t0) * 1000
            _k32.CloseHandle(ev)
            return bool(r), e, n.value, ms
        _k32.CancelIoEx(self.h, C.byref(ov))
        _k32.GetOverlappedResult(self.h, C.byref(ov), C.byref(n), True)
        ms = (time.perf_counter() - t0) * 1000
        _k32.CloseHandle(ev)
        return False, ERROR_OPERATION_ABORTED, n.value, ms

    # -- output ------------------------------------------------------------------------

    def set_report(self, data, timeout_ms=5000):
        """Send one 256-byte report as a HID output report (report id 0 + 256 bytes)."""
        if len(data) != REPORT_LEN:
            raise ValueError("report must be 256 bytes")
        buf = (C.c_ubyte * REPORT_LEN_WITH_ID)(0, *data)

        def start(pn, pov):
            return _k32.DeviceIoControl(self.h, IOCTL_HID_SET_OUTPUT_REPORT, buf, REPORT_LEN_WITH_ID,
                                        None, 0, pn, pov)

        return self._run_overlapped(start, timeout_ms)

    # -- input -------------------------------------------------------------------------

    def _get_input_ctl(self, timeout_ms):
        buf = (C.c_ubyte * REPORT_LEN_WITH_ID)(*([0xEE] * REPORT_LEN_WITH_ID))

        def start(pn, pov):
            return _k32.DeviceIoControl(self.h, IOCTL_HID_GET_INPUT_REPORT, None, 0, buf, REPORT_LEN_WITH_ID,
                                        pn, pov)

        ok, e, n, ms = self._run_overlapped(start, timeout_ms)
        return ok, e, n, ms, bytes(buf)

    def _get_input_int(self, timeout_ms):
        buf = (C.c_ubyte * REPORT_LEN_WITH_ID)(*([0xEE] * REPORT_LEN_WITH_ID))

        def start(pn, pov):
            return _k32.ReadFile(self.h, buf, REPORT_LEN_WITH_ID, pn, pov)

        ok, e, n, ms = self._run_overlapped(start, timeout_ms)
        return ok, e, n, ms, bytes(buf)

    @staticmethod
    def _normalize(raw, n, ok):
        """257-byte HID buffer (report id 0 + 256 payload) -> (payload256, got_data)."""
        raw = raw[:REPORT_LEN_WITH_ID].ljust(REPORT_LEN_WITH_ID, b"\x00")
        if raw[:4] == b"cxxx":
            payload = raw[:REPORT_LEN]           # stack that returns the payload without the report id byte
        else:
            payload = raw[1:REPORT_LEN_WITH_ID]  # normal HID layout: [0] = report id
        got = bool(ok) or n >= REPORT_LEN or payload != EE_PAYLOAD
        return payload, got

    def get_report(self, timeout_ms=200):
        """Read one 256-byte answer. Returns (ok, err, n, ms, payload, got_data)."""
        t0 = time.perf_counter()
        order = ("int", "ctl") if self._channel == "int" else ("ctl", "int")
        first = None
        for ch in order:
            ok, e, n, ms, raw = self._get_input_int(timeout_ms) if ch == "int" else self._get_input_ctl(timeout_ms)
            payload, got = self._normalize(raw, n, ok)
            if first is None:
                first = (ok, e, n, ms, payload, False)
            if got:
                if self._channel != ch:
                    self.debug("  HID read channel: " + (
                        "control GET_REPORT (IOCTL_HID_GET_INPUT_REPORT)" if ch == "ctl"
                        else "interrupt IN (ReadFile)"))
                self._channel = ch
                return ok, e, n, (time.perf_counter() - t0) * 1000, payload, True
        ok, e, n, ms, payload, _ = first
        return ok, e, n, (time.perf_counter() - t0) * 1000, payload, False

    def read_int(self, timeout_ms=200):
        """Probe the interrupt IN channel (diagnostics). Returns (ok, err, payload)."""
        ok, e, n, ms, raw = self._get_input_int(timeout_ms)
        payload, got = self._normalize(raw, n, ok)
        return bool(ok or got), e, payload


def open_transport(path=None, debug=None):
    """Open the bootloader over HidUsb. Returns (transport, info)."""
    dev = find_bootloader()
    if dev is None:
        raise FlasherError("bootloader not present")
    if dev["transport"] != "hid":
        raise DriverProblem(f"driver is {dev['driver']}, not HidUsb")
    t = HidTransport(path or dev["path"], debug)
    info = t.open()
    return t, info
