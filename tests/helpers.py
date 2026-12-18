"""Test helpers: build synthetic MVAX containers and fake devices/transports (no hardware, no proprietary files)."""

import struct

from redmi_flasher.mvax import MAGIC, crc16_xmodem


def _pkg(pid, payload, obj=0):
    return bytes([pid]) + struct.pack("<II", len(payload) + 4, obj) + payload


def build_mvax(*, app_size=0x2000, const_size=0x1800, flashboot_len=0x1000, app_off=0x10000,
               const_addr=0x1c7000, enc=True, with_const=True, with_code=True, with_info=True,
               code=None, corrupt_crc=False, magic=MAGIC, code_flashboot_override=None,
               app=None, const=None, extra_pkgs=None):
    """Build a synthetic .mvax. Returns (blob, meta) where meta["app"] is the exact application area."""
    if app is None:
        app = bytes(((i * 37 + 11) & 0xFF) for i in range(app_size))
    if const is None:
        const = bytes(((i * 13 + 7) & 0xFF) for i in range(const_size))
    if code is None:
        c = bytearray(app_off + len(app))
        fb = flashboot_len if code_flashboot_override is None else code_flashboot_override
        c[0xE0:0xE3] = int(fb & 0xFFFFFF).to_bytes(3, "little")
        c[0xFF] = 0x55 if enc else 0x00
        c[app_off:app_off + len(app)] = app
        # Deterministic values for the fields Firmware.info_packet() copies into the plan packet.
        if len(c) >= app_off + 0xD0:
            c[app_off + 0xB8:app_off + 0xBC] = b"\x29\x87\xd8\xe3"
            c[app_off + 0xBC:app_off + 0xC0] = b"\x6e\x00\x00\x00"
            c[app_off + 0xCC:app_off + 0xD0] = b"\x20\x26\x01\x00"
        code = bytes(c)
    app_final = code[app_off:] if app_off <= len(code) else b""
    const_final = const if with_const else b""
    pkgs = []
    if with_code:
        pkgs.append(_pkg(2, code, 0))
    if with_info:
        pkgs.append(_pkg(1, b"\x00" * 0xB, 0x69BA35))
    pkgs.append(_pkg(3, b"\x00" * 0x5EC, 0))
    if with_const:
        pkgs.append(_pkg(4, const, const_addr))
    pkgs.extend(extra_pkgs or [])
    body = bytearray(magic)
    body.append(len(pkgs))
    for p in pkgs:
        body += p
    crc = crc16_xmodem(bytes(body))
    if corrupt_crc:
        crc ^= 0xFFFF
    blob = bytes(body) + struct.pack("<HH", crc, 0)
    meta = {
        "app": app_final,
        "const": const_final,
        "flashboot_len": flashboot_len & 0xFFFFFF,
        "app_off": app_off,
        "const_addr": const_addr,
        "enc": enc,
        "crc": crc,
        "code": code,
    }
    return blob, meta


def write_mvax(path, **kw):
    blob, meta = build_mvax(**kw)
    with open(path, "wb") as f:
        f.write(blob)
    meta["blob"] = blob
    return meta
