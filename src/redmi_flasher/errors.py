"""Exception hierarchy. Every exception carries the process exit code from the CLI contract.

Exit codes
----------
0  ok
1  other error (usage, protocol, unexpected)
2  speaker not found
3  driver problem / access denied (driver or registry)
4  firmware file error (not MVAX, CRC, SHA-256)
5  speaker disappeared from USB during writing (safe, just run again)
6  firmware written, but the speaker did not start - replug the USB cable
"""


class FlasherError(Exception):
    exit_code = 1

    def __init__(self, message, *, detail=None):
        super().__init__(message)
        self.message = message
        self.detail = detail


class UsageError(FlasherError):
    exit_code = 1


class DeviceNotFound(FlasherError):
    exit_code = 2


class DriverProblem(FlasherError):
    exit_code = 3


class FirmwareError(FlasherError):
    exit_code = 4


class DeviceLost(FlasherError):
    """The device vanished from the USB bus mid-operation. Safe to retry."""
    exit_code = 5


class DeviceDidNotStart(FlasherError):
    exit_code = 6


class ProtocolError(FlasherError):
    exit_code = 1


class FlashBootProtected(ProtocolError):
    """The bootloader asked to rewrite FlashBoot. We never do that."""


class Stopped(ProtocolError):
    """Cancelled by the user."""
