"""High-level operations shared by the CLI and the GUI: prepare the bootloader, pick a transport, flash, diagnose."""

import time

from . import bootjump, usb_enum
from .errors import DeviceNotFound, DriverProblem
from .i18n import t
from .protocol import Flasher, Timing
from .protocol import diagnose as _diagnose


def wait_bootloader_ready(device=usb_enum, timeout_s=3.0, poll_s=0.15):
    """Return the bootloader state, waiting a little if the USB device is up but its HID interface is not yet."""
    deadline = time.time() + timeout_s
    while True:
        dev = device.find_bootloader()
        if dev is None or dev.get("transport"):
            return dev
        if "hidusb" not in (dev.get("driver") or "").lower() or time.time() >= deadline:
            return dev
        time.sleep(poll_s)


def prepare_bootloader(*, allow_jump=True, log=None, debug=None, device=usb_enum):
    """Make sure the speaker is in bootloader mode and return its state dict with a usable transport."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    st = device.detect()
    if st["state"] == "absent":
        raise DeviceNotFound(t("err.device_not_found"))
    if st["state"] == "app":
        if not allow_jump:
            raise DeviceNotFound(t("err.bootloader_gone"))
        log(t("log.jump_idle_hint"))
        bootjump.jump_to_bootloader(log=log, debug=debug, device=device)
        dev = wait_bootloader_ready(device) or device.detect()
    else:
        dev = st
    if dev is None or dev.get("state") != "bootloader":
        raise DeviceNotFound(t("err.bootloader_gone"))
    if not dev.get("transport"):
        dev = wait_bootloader_ready(device) or dev
        if not dev.get("transport"):
            raise DriverProblem(t("err.bootloader_driver", driver=dev.get("driver") or "unknown"))
    return dev


def open_bootloader_transport(dev=None, *, log=None, debug=None, device=usb_enum):
    """Open the bootloader transport that matches the driver Windows has bound (HidUsb or WinUSB)."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    if dev is None:
        dev = wait_bootloader_ready(device)
    if dev is None:
        raise DeviceNotFound(t("err.bootloader_gone"))
    kind = dev.get("transport")
    if not kind:
        raise DriverProblem(t("err.bootloader_driver", driver=dev.get("driver") or "unknown"))
    if kind == "hid":
        from .transport_hid import HidTransport as cls
    elif kind == "winusb":
        from .transport_winusb import WinUsbTransport as cls
    else:
        raise DriverProblem(t("err.bootloader_driver", driver=str(kind)))
    tr = cls(dev["path"], debug=debug)
    info = tr.open()
    log(t("log.transport_open", instance=dev.get("instance") or "?", driver=dev.get("driver") or kind,
          transport=tr.name))
    debug(f"  transport info: {info}")
    return tr


def make_opener(device=usb_enum, log=None, debug=None):
    def open_transport():
        return open_bootloader_transport(log=log, debug=debug, device=device)

    return open_transport


def flash(fw, *, allow_jump=True, log=None, debug=None, progress=None, stop=None, timing=None, device=usb_enum):
    """Jump into the bootloader (unless allow_jump is False) and flash ``fw``. Returns FlashResult."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    prepare_bootloader(allow_jump=allow_jump, log=log, debug=debug, device=device)
    fl = Flasher(fw, make_opener(device, log, debug), log=log, debug=debug, progress=progress, stop=stop,
                 timing=timing or Timing(), device=device)
    return fl.run()


def diagnose_device(fw, *, jump=False, log=None, debug=None, timing=None, device=usb_enum):
    """Bootloader diagnostics that never write to flash. ``jump=True`` may restart the speaker into it."""
    log = log or (lambda msg: None)
    debug = debug or (lambda msg: None)
    st = device.detect()
    if st["state"] == "app" and not jump:
        raise DeviceNotFound(t("err.no_bootloader_for_diag"))
    prepare_bootloader(allow_jump=jump, log=log, debug=debug, device=device)
    return _diagnose(fw, make_opener(device, log, debug), log=log, debug=debug, timing=timing or Timing())
