"""MVAX firmware container (MV-Silicon BP10, used by the Redmi PC Speaker).

Layout (all little-endian)::

    "MV\\xB1\\x58" | u8 package_count | packages... | CRC16 (2 bytes) | 00 00

    package := u8 id | u32 len | u32 obj | data[len-4]

Known package ids: 1 info, 2 Code, 3 config, 4 Const (obj = flash address, data starts with "MVUB"),
6 MVSKeyFile.

Code (id 2) starts with the FlashBoot image; its length is ``u32 code[0xE0]``. Application code starts at
the FlashBoot length rounded up to 64 KiB. ``code[0xFF] == 0x55`` means the code is stored encrypted and is
decrypted on the chip (the bootloader streams it as-is; the chip decrypts while writing).
"""

import hashlib
import os
import struct

from .errors import FirmwareError
from .i18n import t

MAGIC = b"MV\xb1\x58"
REPORT_LEN = 256
BLOCK = 0x1000          # erase block / write granularity
PKTS_PER_BLOCK = BLOCK // REPORT_LEN  # 16 packets of 256 bytes per block


def _crc_table():
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
        table.append(crc)
    return table


_CRC_TABLE = _crc_table()


def crc16_xmodem(data):
    """CRC-16/XMODEM (poly 0x1021, init 0, no reflection). Same result as the bitwise version, ~8x faster."""
    crc = 0
    table = _CRC_TABLE
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ table[((crc >> 8) ^ b) & 0xFF]
    return crc


def blocks(n):
    """Number of 4 KiB blocks needed for n bytes."""
    return (n + BLOCK - 1) // BLOCK


class Firmware:
    """Parsed .mvax file. Raises FirmwareError (exit code 4) on any problem."""

    def __init__(self, path):
        self.path = os.fspath(path)
        try:
            with open(self.path, "rb") as f:
                d = f.read()
        except OSError as ex:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_read", path=self.path, detail=ex)))
        if len(d) < 256 or d[:2] != b"MV" or d[:4] != MAGIC:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_not_mvax")))
        self.size = len(d)
        self.sha256 = hashlib.sha256(d).hexdigest()
        # The trailer is 4 bytes: CRC16 of everything before it (little-endian), then two zero bytes.
        self.file_crc = d[-4] | d[-3] << 8
        self.calc_crc = crc16_xmodem(d[:-4])
        if self.file_crc != self.calc_crc:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_crc", file_crc=self.file_crc, calc_crc=self.calc_crc)))
        n = d[4]
        p = 5
        self.packages = {}
        for _ in range(n):
            if p + 9 > len(d) - 4:
                raise FirmwareError(t("err.firmware", detail=t("err.fw_not_mvax")))
            pid = d[p]
            ln, obj = struct.unpack_from("<II", d, p + 1)
            if ln < 4 or p + 5 + ln > len(d) - 4:
                raise FirmwareError(t("err.firmware", detail=t("err.fw_not_mvax")))
            self.packages[pid] = (obj, d[p + 9:p + 5 + ln])
            p += 5 + ln
        if 2 not in self.packages:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_no_code")))
        self.code = self.packages[2][1]
        self.const_addr, self.const = self.packages.get(4, (0, b""))
        c = self.code
        if len(c) < 0x100:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_no_flashboot")))
        self.flashboot_len = c[0xE0] | c[0xE1] << 8 | c[0xE2] << 16
        if self.flashboot_len in (0, 0xFFFFFF) or self.flashboot_len > len(c):
            raise FirmwareError(t("err.firmware", detail=t("err.fw_no_flashboot")))
        self.app_off = (self.flashboot_len + 0xFFFF) & ~0xFFFF
        if len(c) <= self.app_off:
            raise FirmwareError(t("err.firmware", detail=t("err.fw_no_app")))
        self.app = c[self.app_off:]
        self.enc = c[0xFF] == 0x55
        self.blocks_code = blocks(len(self.app))
        self.blocks_const = blocks(len(self.const))

    def info_packet(self):
        """256-byte "cxxx" plan packet. Matches the vendor tool byte for byte for official firmware."""
        c, off = self.code, self.app_off
        p = bytearray(REPORT_LEN)
        p[0:4] = b"cxxx"
        struct.pack_into("<I", p, 0x08, len(self.app))
        if self.const:
            struct.pack_into("<II", p, 0x0C, len(self.const), self.const_addr)
        p[0x14] = 0x55 if self.enc else 0xFF
        p[0x18:0x1C] = c[off + 0xB8:off + 0xBC]
        p[0x1C] = 0x6E
        struct.pack_into("<I", p, 0x20, self.flashboot_len)
        p[0x24:0x28] = c[0xBC:0xC0]
        p[0x30:0x34] = c[0xCC:0xD0]
        p[0x34] = 2
        if self.const:
            p[0x35] = 4
        p[0x38], p[0x39], p[0x3A] = 3, 2, 0
        return bytes(p)

    def summary(self):
        """Human readable description of the file, as a list of localized lines."""
        sections = ", ".join(f"id{k}: {len(v[1]):#x} @ {v[0]:#x}" for k, v in sorted(self.packages.items()))
        return [
            t("fw.summary_file", name=os.path.basename(self.path), size=self.size, crc=self.file_crc),
            t("fw.summary_sections", sections=sections),
            t("fw.summary_flashboot", length=self.flashboot_len, app_off=self.app_off),
            t("fw.summary_code", length=len(self.app), blocks=self.blocks_code, enc=t("fw.yes") if self.enc else t("fw.no")),
            t("fw.summary_const", length=len(self.const), blocks=self.blocks_const, addr=self.const_addr),
        ]
