"""Bootloader transport over WinUSB (only used when the device is bound to WinUSB, e.g. by Zadig).

The bootloader speaks HID report protocol. WinUSB lets us issue the same requests as raw control transfers:

    SET_REPORT output : bmRequestType 0x21, bRequest 0x09, wValue 0x0200, data = 256 bytes
    GET_REPORT input  : bmRequestType 0xA1, bRequest 0x01, wValue 0x0100, 256 bytes

Bug #1 of the bootloader: GET_REPORT never completes the status stage, so the control transfer always ends
with ERROR_SEM_TIMEOUT (121) - but the answer bytes are already in the buffer. We use a short timeout (200 ms)
and accept the buffer whenever it differs from the 0xEE fill pattern.
"""

import ctypes as C
import time

from .errors import DriverProblem, FlasherError
from .usb_enum import find_bootloader
from .winerr import errtext

REPORT_LEN = 256
PIPE_TRANSFER_TIMEOUT = 0x03

_k32 = C.WinDLL("kernel32", use_last_error=True)
_wusb = C.WinDLL("winusb", use_last_error=True)
INVALID_HANDLE = C.c_void_p(-1).value


class USB_INTERFACE_DESCRIPTOR(C.Structure):
    _pack_ = 1
    _fields_ = [(n, C.c_ubyte) for n in ("bLength", "bDescriptorType", "bInterfaceNumber", "bAlternateSetting",
                                          "bNumEndpoints", "bInterfaceClass", "bInterfaceSubClass",
                                          "bInterfaceProtocol", "iInterface")]


class WINUSB_PIPE_INFORMATION(C.Structure):
    _fields_ = [("PipeType", C.c_int), ("PipeId", C.c_ubyte), ("MaximumPacketSize", C.c_ushort), ("Interval", C.c_ubyte)]


class WINUSB_SETUP_PACKET(C.Structure):
    _pack_ = 1
    _fields_ = [("RequestType", C.c_ubyte), ("Request", C.c_ubyte), ("Value", C.c_ushort), ("Index", C.c_ushort), ("Length", C.c_ushort)]


_wusb.WinUsb_Initialize.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
_wusb.WinUsb_Free.argtypes = [C.c_void_p]
_wusb.WinUsb_QueryInterfaceSettings.argtypes = [C.c_void_p, C.c_ubyte, C.POINTER(USB_INTERFACE_DESCRIPTOR)]
_wusb.WinUsb_QueryPipe.argtypes = [C.c_void_p, C.c_ubyte, C.c_ubyte, C.POINTER(WINUSB_PIPE_INFORMATION)]
_wusb.WinUsb_SetPipePolicy.argtypes = [C.c_void_p, C.c_ubyte, C.c_ulong, C.c_ulong, C.c_void_p]
_wusb.WinUsb_ControlTransfer.argtypes = [C.c_void_p, WINUSB_SETUP_PACKET, C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.c_void_p]
_wusb.WinUsb_ReadPipe.argtypes = [C.c_void_p, C.c_ubyte, C.c_void_p, C.c_ulong, C.POINTER(C.c_ulong), C.c_void_p]
_wusb.WinUsb_ResetPipe.argtypes = [C.c_void_p, C.c_ubyte]
_k32.CreateFileW.restype = C.c_void_p
_k32.CreateFileW.argtypes = [C.c_wchar_p, C.c_ulong, C.c_ulong, C.c_void_p, C.c_ulong, C.c_ulong, C.c_void_p]
_k32.CloseHandle.argtypes = [C.c_void_p]


class WinUsbTransport:
    name = "winusb"

    def __init__(self, path, debug=None):
        self.path = path
        self.debug = debug or (lambda msg: None)
        self.h = None
        self.ih = C.c_void_p()
        self.iface = 0
        self.ep_in = None
        self.ctl_timeout = None

    def open(self):
        h = _k32.CreateFileW(self.path, 0xC0000000, 3, None, 3, 0x40000080, None)
        if h in (None, INVALID_HANDLE):
            raise FlasherError(f"CreateFileW: {errtext(C.get_last_error())}")
        self.h = h
        if not _wusb.WinUsb_Initialize(h, C.byref(self.ih)):
            e = C.get_last_error()
            self.close()
            raise FlasherError(f"WinUsb_Initialize: {errtext(e)}")
        desc = USB_INTERFACE_DESCRIPTOR()
        _wusb.WinUsb_QueryInterfaceSettings(self.ih, 0, C.byref(desc))
        self.iface = desc.bInterfaceNumber
        pipes = []
        for i in range(desc.bNumEndpoints):
            pi = WINUSB_PIPE_INFORMATION()
            if _wusb.WinUsb_QueryPipe(self.ih, 0, i, C.byref(pi)):
                pipes.append(pi)
                if pi.PipeId & 0x80 and pi.PipeType == 3:
                    self.ep_in = pi.PipeId
        self.ctl_timeout = None
        return {"interface": self.iface, "class": desc.bInterfaceClass, "pipes": [f"{p.PipeId:#04x}" for p in pipes]}

    def close(self):
        if self.ih:
            _wusb.WinUsb_Free(self.ih)
            self.ih = C.c_void_p()
        if self.h:
            _k32.CloseHandle(self.h)
            self.h = None

    def _timeout(self, ms):
        if self.ctl_timeout != ms:
            v = C.c_ulong(ms)
            _wusb.WinUsb_SetPipePolicy(self.ih, 0, PIPE_TRANSFER_TIMEOUT, 4, C.byref(v))
            self.ctl_timeout = ms

    def set_report(self, data, timeout_ms=5000):
        assert len(data) == REPORT_LEN
        self._timeout(timeout_ms)
        buf = (C.c_ubyte * REPORT_LEN).from_buffer_copy(data)
        sp = WINUSB_SETUP_PACKET(0x21, 0x09, 0x0200, self.iface, REPORT_LEN)
        n = C.c_ulong()
        t = time.perf_counter()
        ok = _wusb.WinUsb_ControlTransfer(self.ih, sp, buf, REPORT_LEN, C.byref(n), None)
        e = 0 if ok else C.get_last_error()
        return bool(ok), e, n.value, (time.perf_counter() - t) * 1000

    def get_report(self, timeout_ms=200):
        self._timeout(timeout_ms)
        buf = (C.c_ubyte * REPORT_LEN)(*([0xEE] * REPORT_LEN))
        sp = WINUSB_SETUP_PACKET(0xA1, 0x01, 0x0100, self.iface, REPORT_LEN)
        n = C.c_ulong()
        t = time.perf_counter()
        ok = _wusb.WinUsb_ControlTransfer(self.ih, sp, buf, REPORT_LEN, C.byref(n), None)
        e = 0 if ok else C.get_last_error()
        data = bytes(buf)
        got = bool(ok) or data != b"\xEE" * REPORT_LEN
        return bool(ok), e, n.value, (time.perf_counter() - t) * 1000, data, got

    def read_int(self, timeout_ms=200):
        if self.ep_in is None:
            return None
        v = C.c_ulong(timeout_ms)
        _wusb.WinUsb_SetPipePolicy(self.ih, self.ep_in, PIPE_TRANSFER_TIMEOUT, 4, C.byref(v))
        buf = (C.c_ubyte * 512)()
        n = C.c_ulong()
        ok = _wusb.WinUsb_ReadPipe(self.ih, self.ep_in, buf, 512, C.byref(n), None)
        e = 0 if ok else C.get_last_error()
        if not ok and e != 121:
            _wusb.WinUsb_ResetPipe(self.ih, self.ep_in)
        return bool(ok), e, bytes(buf[:n.value])


def open_transport(path=None, debug=None):
    """Open the bootloader over WinUSB. Returns (transport, info)."""
    dev = find_bootloader()
    if dev is None:
        raise FlasherError("bootloader not present")
    if dev["transport"] != "winusb":
        raise DriverProblem(f"driver is {dev['driver']}, not WinUSB")
    t = WinUsbTransport(path or dev["path"], debug)
    info = t.open()
    return t, info
